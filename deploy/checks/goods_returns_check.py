"""Checks the goods-in, stock-comparison and returns features against the live ERP and Stokka, with a dedicated test item.
 1. A submitted Purchase Receipt reaches Stokka by itself, once, and Stokka's stock rises by exactly that amount
 2. The nightly comparison is quiet when the systems agree and names the item when they do not
 3. A sale is shipped by Stokka, the customer returns one unit in Stokka, the ERP gets a draft return note by itself,
    and submitting it creates a draft Credit Note (the delivery was invoiced)
Env: STOKKA_COMPANY_CODE, STOKKA_EMAIL, STOKKA_PASSWORD, STOKKA_MFA_CODE (if used), SITE, API_URL, CONNECTION (optional).
Leaves the goods receipt and the test item behind (a receipt that reached Stokka cannot be cancelled); everything else is cancelled.
"""
import os
import sys
import time
import uuid

import frappe
import requests
from frappe.utils import flt, nowdate

frappe.init(site=os.environ.get("SITE", "titecherp.localhost"), sites_path=".")
frappe.connect()
frappe.set_user("Administrator")
API = os.environ.get("API_URL", "https://wms.titechdigital.it/api").rstrip("/")
ITEM = "STOKKA-GOODS-TEST"
results = []
made = []  # (doctype, name) to cancel at the end, newest last


def note(ok, name, detail=""):
	results.append(bool(ok))
	print(("PASS  " if ok else "FAIL  ") + name + (f"  ({detail})" if detail else ""), flush=True)
	return ok


def stop(message):
	print("STOP  " + message)
	sys.exit(2)


def wait_until(fn, seconds=90, every=4):
	end = time.time() + seconds
	while time.time() < end:
		frappe.db.rollback()
		value = fn()
		if value:
			return value
		time.sleep(every)
	frappe.db.rollback()
	return fn()


class Stokka:
	def __init__(self):
		need = ["STOKKA_COMPANY_CODE", "STOKKA_EMAIL", "STOKKA_PASSWORD"]
		if any(not os.environ.get(k) for k in need):
			stop("Set " + ", ".join(need))
		self.s = requests.Session()
		r = self.s.post(API + "/auth/login", json={"tenant": os.environ["STOKKA_COMPANY_CODE"], "email": os.environ["STOKKA_EMAIL"], "password": os.environ["STOKKA_PASSWORD"]}, timeout=30)
		if r.status_code != 200:
			stop(f"Stokka sign-in refused (HTTP {r.status_code}).")
		if r.json().get("mfaRequired"):
			code = os.environ.get("STOKKA_MFA_CODE", "").strip()
			if not (code.isdigit() and len(code) == 6):
				stop("Set STOKKA_MFA_CODE to the current 6-digit code and run again right away.")
			if self.s.post(API + "/auth/mfa/verify", json={"code": code}, timeout=30).status_code != 200:
				stop("The authenticator code was refused. Get a fresh one.")
		sites = self.s.get(API + "/sites", timeout=30).json().get("sites", [])
		wanted = os.environ.get("STOKKA_SITE")
		self.site = next((x for x in sites if x["name"] == wanted), None) if wanted else (sites[0] if sites else None)
		if not self.site:
			stop("No Stokka warehouse for this account.")

	def get(self, path):
		return self.s.get(API + path, timeout=60)

	def post(self, path, body=None):
		return self.s.post(API + path, json=body, timeout=60)

	def sp(self, tail):
		return f"/sites/{self.site['id']}{tail}"


name = os.environ.get("CONNECTION") or frappe.db.get_value("Stokka Connection", {"enabled": 1}, "name")
if not name:
	stop("No enabled Stokka Connection.")
conn = frappe.get_doc("Stokka Connection", name)
original = {k: conn.get(k) for k in ("auto_send", "auto_receive", "auto_submit_delivery")}
from erpnext.erpnext_integrations import stokka as S

stokka = Stokka()


def refresh():
	frappe.db.rollback()
	c = frappe.get_doc("Stokka Connection", name)
	S._sync_catalog(c)
	frappe.db.commit()
	return frappe.get_doc("Stokka Connection", name)


def stokka_on_hand():
	c = refresh()
	return flt(next((r.on_hand for r in c.stock_items if r.item == ITEM), 0))


def erp_qty():
	return flt(frappe.db.get_value("Bin", {"item_code": ITEM, "warehouse": conn.warehouse}, "actual_qty"))


def reconcile(why):
	"""Brings the ERP quantity of the test item level with Stokka's, so each run starts and ends with no gap (cancelled test documents leave one)."""
	gap = stokka_on_hand() - erp_qty()
	if not gap:
		return
	row = {"item_code": ITEM, "qty": abs(gap), "basic_rate": 5, ("t_warehouse" if gap > 0 else "s_warehouse"): conn.warehouse}
	e = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt" if gap > 0 else "Material Issue", "company": conn.company, "posting_date": nowdate(), "items": [row]}).insert()
	e.submit()
	frappe.db.commit()
	print(f"      ({why}: levelled the ERP test stock by {gap:+g})")


try:
	print(f"Connection {name[:8]}, ERP warehouse {conn.warehouse}, Stokka warehouse {stokka.site['name']}\n")
	# ---- setup
	if not frappe.db.exists("Item", ITEM):
		frappe.get_doc({"doctype": "Item", "item_code": ITEM, "item_name": "Goods and returns test item", "item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
			"stock_uom": "Nos", "is_stock_item": 1, "valuation_rate": 5, "standard_rate": 50}).insert()
	if ITEM not in {r.item for r in conn.stock_items}:
		conn.append("stock_items", {"item": ITEM})
	conn.auto_send, conn.auto_receive, conn.auto_submit_delivery = 1, 1, 0
	conn.save()
	frappe.db.commit()
	conn = refresh()
	supplier = frappe.db.get_value("Supplier", {"supplier_name": "SIM Supplier"}, "name")
	if not supplier:
		supplier = frappe.get_doc({"doctype": "Supplier", "supplier_name": "SIM Supplier", "supplier_group": frappe.db.get_value("Supplier Group", {"is_group": 0}, "name")}).insert().name
		frappe.db.commit()

	# ---- 1. goods in
	print("\n[1] Goods in")
	before_s, before_e = stokka_on_hand(), erp_qty()
	pr = frappe.get_doc({"doctype": "Purchase Receipt", "supplier": supplier, "company": conn.company, "posting_date": nowdate(), "set_posting_time": 0,
		"items": [{"item_code": ITEM, "qty": 6, "rate": 5, "warehouse": conn.warehouse}]}).insert()
	pr.submit()
	frappe.db.commit()
	number = wait_until(lambda: frappe.db.get_value("Purchase Receipt", pr.name, "stokka_receipt_number"))
	note(number, "The receipt reached Stokka by itself", f"{pr.name} -> {number}")
	if not number:
		print("      problem recorded:", frappe.db.get_value("Purchase Receipt", pr.name, "stokka_receipt_error"))
	after_s = stokka_on_hand()
	note(after_s == before_s + 6, "Stokka stock rose by exactly the received amount", f"{before_s:g} -> {after_s:g}")
	note(erp_qty() == before_e + 6, "ERP stock rose by the same amount", f"{before_e:g} -> {erp_qty():g}")
	try:
		again = S.send_receipt(pr.name)
		frappe.db.commit()
		note(again.get("number") == number and stokka_on_hand() == after_s, "Sending the same receipt again changes nothing")
	except Exception as e:
		note(False, "Sending the same receipt again changes nothing", str(e)[:150])
	try:
		frappe.get_doc("Purchase Receipt", pr.name).cancel()
		note(False, "A receipt that reached Stokka cannot be cancelled in the ERP")
	except Exception as e:
		frappe.db.rollback()
		note("already received in Stokka" in str(e), "A receipt that reached Stokka cannot be cancelled in the ERP", str(e)[:60])

	# ---- 2. stock comparison
	print("\n[2] Stock comparison")
	reconcile("start of section 2")
	found = S.run_stock_check(name) or []
	note(not any(x.startswith(ITEM) for x in found), "Quiet when the systems agree for the test item", "; ".join(x for x in found if x.startswith(ITEM)))
	se = frappe.get_doc({"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "company": conn.company, "posting_date": nowdate(),
		"items": [{"item_code": ITEM, "qty": 2, "basic_rate": 5, "t_warehouse": conn.warehouse}]}).insert()
	se.submit()
	frappe.db.commit()
	found = S.run_stock_check(name) or []
	line = next((x for x in found if x.startswith(ITEM)), "")
	note("-2" in line, "An ERP-only stock change is named, with the size of the gap", line)
	se.reload()
	se.cancel()
	frappe.db.commit()
	found = S.run_stock_check(name) or []
	note(not any(x.startswith(ITEM) for x in found), "Quiet again once the gap is fixed")

	# ---- 3. returns
	print("\n[3] Sale, shipment, return")
	cust = "SIM Billing Customer"
	if not frappe.db.exists("Customer", cust):
		frappe.get_doc({"doctype": "Customer", "customer_name": cust, "customer_type": "Company", "tax_id": "09001234560",
			"customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}, "name"), "territory": frappe.db.get_value("Territory", {"is_group": 0}, "name")}).insert()
	if not frappe.db.sql("select 1 from `tabDynamic Link` where link_doctype='Customer' and link_name=%s and parenttype='Address'", cust):
		frappe.get_doc({"doctype": "Address", "address_title": cust, "address_type": "Billing", "address_line1": "Via Prova 1", "city": "Milano", "pincode": "20100",
			"country": "Italy", "is_primary_address": 1, "is_shipping_address": 1, "links": [{"link_doctype": "Customer", "link_name": cust}]}).insert()
	frappe.db.commit()
	so = frappe.get_doc({"doctype": "Sales Order", "customer": cust, "company": conn.company, "transaction_date": nowdate(), "delivery_date": nowdate(),
		"items": [{"item_code": ITEM, "qty": 2, "rate": 50, "warehouse": conn.warehouse, "delivery_date": nowdate()}]}).insert()
	so.submit()
	frappe.db.commit()
	made.append(("Sales Order", so.name))
	oid = wait_until(lambda: frappe.db.get_value("Sales Order", so.name, "stokka_order_id"))
	if not note(oid, "The Sales Order reached Stokka by itself", so.name):
		raise SystemExit(1)
	codes = [stokka.post(stokka.sp(f"/orders/{oid}/{a}")).status_code for a in ("allocate", "pick", "ship")]
	note(codes == [200, 200, 200], "Stokka allocates, picks and ships it", str(codes))
	dn_name = wait_until(lambda: frappe.db.get_value("Sales Order", so.name, "stokka_delivery_note"), seconds=120)
	if not note(dn_name, "A draft Delivery Note appeared by itself", dn_name or ""):
		raise SystemExit(1)
	dn = frappe.get_doc("Delivery Note", dn_name)
	dn.submit()
	frappe.db.commit()
	made.append(("Delivery Note", dn.name))
	# the delivery is invoiced, so the return will need a credit note
	from erpnext.stock.doctype.delivery_note.mapper import make_sales_invoice
	si = make_sales_invoice(dn.name)
	tpl = frappe.db.get_value("Sales Taxes and Charges Template", {"company": conn.company, "is_default": 1}, "name") or frappe.db.get_value("Sales Taxes and Charges Template", {"company": conn.company}, "name")
	if tpl and not si.get("taxes"):
		for t in frappe.get_doc("Sales Taxes and Charges Template", tpl).taxes:
			si.append("taxes", {k: t.get(k) for k in ("charge_type", "account_head", "description", "rate", "row_id", "cost_center") if t.get(k) not in (None, "")})
	si.insert()
	if frappe.db.get_value("Mode of Payment", "Cash", "mode_of_payment_code") != "MP01-Contanti":
		frappe.db.set_value("Mode of Payment", "Cash", "mode_of_payment_code", "MP01-Contanti")
	for row in si.get("payment_schedule") or []:
		row.mode_of_payment, row.mode_of_payment_code = "Cash", "MP01-Contanti"
	si.save()
	si.submit()
	frappe.db.commit()
	made.append(("Sales Invoice", si.name))

	products = {p["sku"]: p for p in stokka.get("/products").json().get("products", [])}
	locs = [l for l in stokka.get(stokka.sp("/locations")).json().get("locations", []) if l.get("status", "active") == "active" and l.get("type") != "dock"]
	key = "ret-" + uuid.uuid4().hex[:16]
	r = stokka.post(stokka.sp("/returns"), {"productId": products[ITEM]["id"], "locationId": locs[0]["id"], "quantity": 1, "disposition": "restock",
		"orderNumber": frappe.db.get_value("Sales Order", so.name, "stokka_order_number"), "idempotencyKey": key})
	note(r.status_code in (200, 201), "The customer returns one unit; Stokka books it", f"HTTP {r.status_code}")
	rn = wait_until(lambda: frappe.db.get_value("Delivery Note", {"stokka_return_id": key}, "name"), seconds=120)
	if not note(rn, "The ERP created a return note by itself", rn or ""):
		print("      sales order status:", frappe.db.get_value("Sales Order", so.name, "stokka_sync_status"))
		raise SystemExit(1)
	ret = frappe.get_doc("Delivery Note", rn)
	note(ret.docstatus == 0 and ret.is_return and ret.return_against == dn.name and flt(ret.items[0].qty) == -1,
		"It is a draft, for one unit, against the original delivery", f"docstatus {ret.docstatus}, qty {ret.items[0].qty}, against {ret.return_against}")
	ret.submit()
	frappe.db.commit()
	made.append(("Delivery Note", ret.name))
	credit = wait_until(lambda: frappe.db.get_value("Sales Invoice", {"name": ["in", [r[0] for r in frappe.db.sql("select parent from `tabSales Invoice Item` where delivery_note=%s", ret.name)] or [""]]}, ["name", "docstatus", "is_return", "return_against"], as_dict=True), seconds=20, every=2)
	note(credit and credit.docstatus == 0 and credit.is_return, "Submitting the return created a draft Credit Note", credit.name if credit else "")
	if credit:
		note(credit.return_against == si.name, "The Credit Note is linked to the invoice it reduces", str(credit.return_against))
	if not credit:
		err = frappe.db.get_value("Error Log", {"method": ["like", "Stokka: draft Credit Note%"]}, "error", order_by="creation desc")
		print("      logged error:", (err or "none")[-700:])
	if credit:
		frappe.delete_doc("Sales Invoice", credit.name, force=True)
		frappe.db.commit()
finally:
	frappe.db.rollback()
	c = frappe.get_doc("Stokka Connection", name)
	for k, v in original.items():
		c.set(k, v)
	c.save()
	frappe.db.commit()
	print("\nSettings restored.")
	for doctype, docname in reversed(made):
		try:
			d = frappe.get_doc(doctype, docname)
			if d.docstatus == 1:
				d.flags.ignore_links = True
				d.cancel()
				frappe.db.commit()
		except Exception as e:
			frappe.db.rollback()
			print(f"  could not cancel {doctype} {docname}: {str(e)[:120]}")
	try:
		reconcile("end of run")
	except Exception as e:
		frappe.db.rollback()
		print("  could not level the test stock:", str(e)[:120])
	frappe.destroy()

print(f"\nRESULT: {sum(results)}/{len(results)} checks passed" + ("  -  ALL PASSED" if results and all(results) else ""))
sys.exit(0 if results and all(results) else 1)

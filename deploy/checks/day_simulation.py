"""Simulate one working day of a logistics manager across TiTechERP and Stokka (no bank).

   07:30  start of day: connection, catalog, item list
   08:00  goods in: Purchase Order -> Purchase Receipt in the ERP, and the same goods received in Stokka
   09:00  sales rush: Sales Orders from several customers (urgent order, unknown item, impossible quantity)
   10:00  floor: Stokka allocates, picks and ships; one customer cancels; shortage stays open
   13:00  manager in the ERP: reviews and submits the Delivery Notes (one is submitted automatically)
   15:00  billing: Sales Invoices from the Delivery Notes, payments for some
   16:00  manager views in Stokka and the ERP
   17:30  end of day: stock in the ERP equals stock in Stokka, accounts balance, nothing left hanging

Every step is isolated: one failure is reported and the day goes on, so the report shows everything.
All records are tagged SIM (customers "SIM Customer n", items "SIM-ITEM-x"). CLEANUP=1 cancels them afterwards.
It writes real data. Take a backup first. It needs a Stokka admin sign-in (see deploy/checks/README.md).

Environment: STOKKA_COMPANY_CODE, STOKKA_EMAIL, STOKKA_PASSWORD, STOKKA_MFA_CODE (if two-step), SITE_URL,
  API_URL (default https://wms.titechdigital.it/api), SIM_ORDERS (default 12), STOKKA_LOCATION, CLEANUP, SEED.
"""
import os
import re
import random
import sys
import time
import traceback

import frappe
import requests
from frappe.utils import add_days, flt, nowdate

frappe.init(site=os.environ.get("SITE", "titecherp.localhost"), sites_path=".")
frappe.connect()
frappe.set_user("Administrator")

API = os.environ.get("API_URL", "https://wms.titechdigital.it/api").rstrip("/")
SITE_URL = os.environ.get("SITE_URL", "").rstrip("/")
ORDERS = int(os.environ.get("SIM_ORDERS", "12"))
rng = random.Random(int(os.environ.get("SEED", "7")))
ITEMS = ["SIM-ITEM-A", "SIM-ITEM-B", "SIM-ITEM-C", "SIM-ITEM-D"]
NOCATALOG = "SIM-NOCATALOG"
PER_ITEM = 60
report = []  # (section, ok, label, detail)
section = ["start"]
state = {"orders": [], "dns": {}, "customers": [], "created": {"po": [], "pr": [], "si": [], "pe": []}}


def log(time_label, text):
	section[0] = time_label
	print(f"\n[{time_label}] {text}", flush=True)


def note(ok, label, detail=""):
	report.append((section[0], bool(ok), label, detail))
	print(("  PASS  " if ok else "  FAIL  ") + label + (f"  ({detail})" if detail else ""), flush=True)
	return bool(ok)


def step(label, fn):
	"""Run one step. An exception is a failed step, never the end of the day."""
	try:
		result = fn()
		frappe.db.commit()
		return result
	except SystemExit:
		raise
	except Exception as error:
		frappe.db.rollback()
		frappe.clear_messages()
		note(False, label, (str(error) or error.__class__.__name__)[:220])
		if os.environ.get("TRACE"):
			traceback.print_exc()
		return None


# ------------------------------------------------------------------------------------------ Stokka
class Stokka:
	def __init__(self):
		need = ["STOKKA_COMPANY_CODE", "STOKKA_EMAIL", "STOKKA_PASSWORD"]
		if any(not os.environ.get(k) for k in need):
			print("STOP  Set " + ", ".join(need) + " (see deploy/checks/README.md).")
			sys.exit(2)
		self.s = requests.Session()
		r = self.s.post(API + "/auth/login", json={"tenant": os.environ["STOKKA_COMPANY_CODE"], "email": os.environ["STOKKA_EMAIL"],
			"password": os.environ["STOKKA_PASSWORD"]}, timeout=30)
		if r.status_code != 200:
			print(f"STOP  Stokka sign-in refused (HTTP {r.status_code}).")
			sys.exit(2)
		if r.json().get("mfaRequired"):
			code = os.environ.get("STOKKA_MFA_CODE", "").strip()
			if not (code.isdigit() and len(code) == 6):
				print("STOP  Set STOKKA_MFA_CODE to the current 6-digit authenticator code and run again right away.")
				sys.exit(2)
			v = self.s.post(API + "/auth/mfa/verify", json={"code": code}, timeout=30)
			if v.status_code != 200:
				print(f"STOP  The authenticator code was refused (HTTP {v.status_code}). Get a fresh one.")
				sys.exit(2)
		sites = self.s.get(API + "/sites", timeout=30).json().get("sites", [])
		wanted = os.environ.get("STOKKA_SITE")
		self.site = next((x for x in sites if x["name"] == wanted), None) if wanted else (sites[0] if sites else None)
		if not self.site:
			print("STOP  No Stokka warehouse for this account.")
			sys.exit(2)

	def get(self, path, **kw):
		return self.s.get(API + path, timeout=60, **kw)

	def post(self, path, body=None):
		return self.s.post(API + path, json=body, timeout=60)

	def site_path(self, tail):
		return f"/sites/{self.site['id']}{tail}"


def wait_until(fn, seconds=90, every=5):
	end = time.time() + seconds
	while time.time() < end:
		frappe.db.rollback()  # fresh view of the database
		value = fn()
		if value:
			return value
		time.sleep(every)
	frappe.db.rollback()
	return fn()


# ------------------------------------------------------------------------------------------ ERP helpers
def ensure_item(code, **extra):
	if not frappe.db.exists("Item", code):
		group = frappe.db.get_value("Item Group", {"is_group": 0}, "name")
		frappe.get_doc({"doctype": "Item", "item_code": code, "item_name": code, "item_group": group, "stock_uom": "Nos",
			"is_stock_item": 1, "valuation_rate": 10, "standard_rate": 25, **extra}).insert()


def ensure_party(doctype, name):
	field = "customer_name" if doctype == "Customer" else "supplier_name"
	found = frappe.db.get_value(doctype, {field: name}, "name")
	if found:
		if doctype == "Customer":
			ensure_invoicing_data(found)
		return found
	doc = {"doctype": doctype, field: name}
	if doctype == "Customer":
		doc["customer_group"] = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
		doc["territory"] = frappe.db.get_value("Territory", {"is_group": 0}, "name")
	else:
		doc["supplier_group"] = frappe.db.get_value("Supplier Group", {"is_group": 0}, "name")
	name_ = frappe.get_doc(doc).insert().name
	if doctype == "Customer":
		ensure_invoicing_data(name_)
	return name_


def test_vat(seed):
	"""A made-up but checksum-valid Italian VAT number (11 digits), different per customer."""
	d = [int(c) for c in f"{9000000 + seed:07d}000"[:10]]
	total = sum(d[i] if i % 2 == 0 else (d[i] * 2 - 9 if d[i] * 2 > 9 else d[i] * 2) for i in range(10))
	return "".join(map(str, d)) + str((10 - total % 10) % 10)


def ensure_invoicing_data(customer):
	"""Italian e-invoicing needs a tax ID and an address with postcode, city and country on every business customer."""
	doc = frappe.get_doc("Customer", customer)
	if not doc.tax_id:
		doc.tax_id = test_vat(sum(map(ord, customer)))
		doc.save()
	if not frappe.db.sql("select 1 from `tabDynamic Link` where link_doctype = 'Customer' and link_name = %s and parenttype = 'Address' limit 1", customer):
		frappe.get_doc({"doctype": "Address", "address_title": customer, "address_type": "Billing", "address_line1": "Via Prova 1", "city": "Milano",
			"pincode": "20100", "country": "Italy", "is_primary_address": 1, "is_shipping_address": 1, "links": [{"link_doctype": "Customer", "link_name": customer}]}).insert()
	frappe.db.commit()


def prepare_italian_invoice(si):
	"""What a real Italian invoice carries: a VAT row, and a payment method with its SDI code (MP01 cash) on the payment schedule."""
	if not si.get("taxes"):
		tpl = (frappe.db.get_value("Sales Taxes and Charges Template", {"company": si.company, "is_default": 1}, "name")
			or frappe.db.get_value("Sales Taxes and Charges Template", {"company": si.company}, "name"))
		if tpl:
			si.taxes_and_charges = tpl
			for t in frappe.get_doc("Sales Taxes and Charges Template", tpl).taxes:
				si.append("taxes", {k: t.get(k) for k in ("charge_type", "account_head", "description", "rate", "row_id", "cost_center", "included_in_print_rate") if t.get(k) not in (None, "")})
		if not si.get("taxes"):
			acc = frappe.db.get_value("Account", {"company": si.company, "account_type": "Tax", "is_group": 0}, "name")
			si.append("taxes", {"charge_type": "On Net Total", "account_head": acc, "rate": 22, "description": "IVA 22%"})
	if frappe.db.get_value("Mode of Payment", "Cash", "mode_of_payment_code") != "MP01-Contanti":
		frappe.db.set_value("Mode of Payment", "Cash", "mode_of_payment_code", "MP01-Contanti")
	for row in si.get("payment_schedule") or []:
		row.mode_of_payment = row.mode_of_payment or "Cash"


def make_so(conn, customer, lines):
	order = frappe.get_doc({"doctype": "Sales Order", "company": conn.company, "customer": customer, "transaction_date": nowdate(),
		"delivery_date": add_days(nowdate(), 2),
		"items": [{"item_code": i, "qty": q, "rate": 25, "warehouse": conn.warehouse, "delivery_date": add_days(nowdate(), 2)} for i, q in lines]})
	order.insert()
	order.submit()
	frappe.db.commit()
	return order.name


def so_row(name):
	return frappe.db.get_value("Sales Order", name, ["stokka_order_number", "stokka_order_id", "stokka_send_error",
		"stokka_sync_status", "stokka_delivery_note", "docstatus"], as_dict=True)


# ------------------------------------------------------------------------------------------ the day
stokka = Stokka()
from erpnext.erpnext_integrations.stokka import _sync_catalog, check_shipment, run_auto_send  # noqa: E402

conn_name = os.environ.get("CONNECTION") or frappe.db.get_value("Stokka Connection", {"enabled": 1}, "name")
if not conn_name:
	print("STOP  No enabled Stokka Connection. Run connect_and_test.py first.")
	sys.exit(2)
conn = frappe.get_doc("Stokka Connection", conn_name)
original = {"auto_send": conn.auto_send, "auto_submit_delivery": conn.auto_submit_delivery}
print(f"Simulating a day for company {conn.company}, warehouse {conn.warehouse}, Stokka warehouse {stokka.site['name']}, {ORDERS} orders.")

try:
	# -------------------------------------------------------------------------------- 07:30
	log("07:30", "Start of day")

	def morning():
		global conn
		for code in ITEMS + [NOCATALOG]:
			ensure_item(code)
		have = {r.item for r in conn.stock_items}
		for code in ITEMS:
			if code not in have:
				conn.append("stock_items", {"item": code})
		conn.auto_send = 1
		conn.auto_submit_delivery = 0
		conn.save()
		frappe.db.commit()
		conn = frappe.get_doc("Stokka Connection", conn.name)
		note(True, "Connection enabled, automatic sending on for the day", conn.name)
		r = _sync_catalog(conn)
		note(r.get("synced", 0) >= len(ITEMS), "Item list synced to Stokka", str(r))
		note(requests.get(API + "/ping", timeout=20).status_code == 200, "Stokka API answers")
		note(requests.get(SITE_URL + "/api/method/ping", timeout=20).status_code == 200 if SITE_URL else True, "ERP answers on its public address")
	step("start of day", morning)

	# -------------------------------------------------------------------------------- 08:00
	log("08:00", "Goods in: purchase order, receipt in the ERP, receipt in Stokka")

	def goods_in():
		supplier = ensure_party("Supplier", "SIM Supplier")
		# Opening balance: the ERP should start the day equal to Stokka, plus what earlier drafts will still take out.
		onhand0 = {r.item: flt(r.on_hand) for r in frappe.get_all("Stokka Stock Item", filters={"parent": conn.name}, fields=["item", "on_hand"])}
		drafts = frappe.db.sql(
			"select i.item_code, sum(i.qty) from `tabDelivery Note Item` i join `tabDelivery Note` d on d.name = i.parent "
			"where d.docstatus = 0 and d.customer like 'SIM Customer%%' group by i.item_code")
		draft_qty = {k: flt(v) for k, v in drafts}
		# An ERP-only stock count corrects the opening balance; it is never sent to Stokka.
		opening = {}
		for i in ITEMS:
			erp0 = flt(frappe.db.get_value("Bin", {"item_code": i, "warehouse": conn.warehouse}, "actual_qty"))
			target = onhand0.get(i, 0) + draft_qty.get(i, 0)
			if abs(target - erp0) > 0.001:
				opening[i] = target
		if opening:
			print(f"      Opening balance: the ERP stock is set to Stokka's figures: {opening}")
			count = frappe.get_doc({"doctype": "Stock Reconciliation", "company": conn.company, "purpose": "Stock Reconciliation",
				"items": [{"item_code": i, "warehouse": conn.warehouse, "qty": q, "valuation_rate": 10} for i, q in opening.items()]})
			count.insert()
			count.submit()
		before = {i: flt(frappe.db.get_value("Bin", {"item_code": i, "warehouse": conn.warehouse}, "actual_qty")) for i in ITEMS}
		po = frappe.get_doc({"doctype": "Purchase Order", "company": conn.company, "supplier": supplier, "transaction_date": nowdate(),
			"schedule_date": nowdate(),
			"items": [{"item_code": i, "qty": PER_ITEM, "rate": 10, "warehouse": conn.warehouse, "schedule_date": nowdate()} for i in ITEMS]})
		po.insert()
		po.submit()
		state["created"]["po"].append(po.name)
		from erpnext.buying.doctype.purchase_order.mapper import make_purchase_receipt

		pr = make_purchase_receipt(po.name)
		pr.insert()
		pr.submit()
		state["created"]["pr"].append(pr.name)
		frappe.db.commit()
		note(True, "Purchase Order received into the ERP warehouse", f"{po.name} -> {pr.name}")
		bins = {i: flt(frappe.db.get_value("Bin", {"item_code": i, "warehouse": conn.warehouse}, "actual_qty")) for i in ITEMS}
		note(all(abs(bins[i] - before[i] - PER_ITEM) < 0.001 for i in ITEMS), "ERP stock rose by the received quantity", str(bins))
	step("goods in (ERP)", goods_in)

	def goods_in_stokka():
		products = {p["sku"]: p for p in stokka.get("/products").json().get("products", [])}
		missing = [i for i in ITEMS if i not in products]
		note(not missing, "The items exist in Stokka after the catalog sync", ", ".join(missing))
		if conn.auto_receive:  # the ERP sends the receipt by itself; receiving it here as well would count the goods twice
			receipt = state["created"]["pr"][-1]
			number = wait_until(lambda: frappe.db.get_value("Purchase Receipt", receipt, "stokka_receipt_number"), seconds=60)
			note(bool(number), "The ERP receipt reached Stokka by itself", f"{receipt} -> {number}")
			_sync_catalog(conn)
			frappe.db.commit()
			onhand = {r.item: flt(r.on_hand) for r in frappe.get_all("Stokka Stock Item", filters={"parent": conn.name}, fields=["item", "on_hand"])}
			note(all(onhand.get(i, 0) >= PER_ITEM for i in ITEMS), "The ERP sees the stock in Stokka", str({i: onhand.get(i) for i in ITEMS}))
			return
		locations = stokka.get(stokka.site_path("/locations")).json().get("locations", [])
		wanted = os.environ.get("STOKKA_LOCATION")
		spot = next((l for l in locations if l["code"] == wanted), None) if wanted else next((l for l in locations if l["status"] == "active"), None)
		if not spot:
			note(False, "An active Stokka location to receive into")
			return
		number = "SIM-IN-" + str(int(time.time()))
		made = stokka.post(stokka.site_path("/inbound"), {"number": number, "supplier": "SIM Supplier",
			"lines": [{"productId": products[i]["id"], "quantity": PER_ITEM} for i in ITEMS if i in products]})
		if not note(made.status_code == 201, "Stokka inbound order created", f"HTTP {made.status_code}"):
			return
		inbound = next(o for o in stokka.get(stokka.site_path("/inbound")).json()["inbound"] if o["id"] == made.json()["id"])
		got = stokka.post(stokka.site_path(f"/inbound/{inbound['id']}/receive"), {"idempotencyKey": "sim-" + number,
			"lines": [{"lineId": l["id"], "locationId": spot["id"], "quantity": PER_ITEM} for l in inbound["lines"]]})
		note(got.status_code == 200, f"Goods received in Stokka into {spot['code']}", f"HTTP {got.status_code}")
		_sync_catalog(conn)
		frappe.db.commit()
		onhand = {r.item: flt(r.on_hand) for r in frappe.get_all("Stokka Stock Item", filters={"parent": conn.name}, fields=["item", "on_hand"])}
		note(all(onhand.get(i, 0) >= PER_ITEM for i in ITEMS), "The ERP sees the stock in Stokka", str({i: onhand.get(i) for i in ITEMS}))
	step("goods in (Stokka)", goods_in_stokka)

	# -------------------------------------------------------------------------------- 09:00
	log("09:00", "Sales rush")

	def rush():
		customers = [ensure_party("Customer", f"SIM Customer {n}") for n in range(1, 5)]
		state["customers"] = customers
		names = []
		for n in range(ORDERS):
			lines = [(i, rng.randint(1, 5)) for i in rng.sample(ITEMS, rng.randint(1, 3))]
			names.append(make_so(conn, customers[n % len(customers)], lines))
		state["orders"] = names
		state["urgent"] = names[0]
		state["cancel"] = names[1] if len(names) > 1 else None
		state["auto"] = names[-1] if len(names) > 2 else None
		state["short"] = make_so(conn, customers[0], [("SIM-ITEM-D", 500)])
		state["nocat"] = make_so(conn, customers[1], [(NOCATALOG, 1)])
		note(True, f"{len(names)} normal orders, 1 impossible quantity and 1 unknown-item order submitted", ", ".join(names[:3]) + " ...")
		everyone = names + [state["short"], state["nocat"]]

		sent = wait_until(lambda: all(so_row(n).stokka_order_number for n in names + [state["short"]]), seconds=60)
		by_worker = sum(1 for n in everyone if so_row(n).stokka_order_number)
		note(bool(sent), "Orders were sent to Stokka by themselves after submit", f"{by_worker} of {len(everyone)} sent by the worker within a minute")
		for n in everyone:  # whatever the worker has not done yet, run the same job directly
			if not so_row(n).stokka_order_number:
				run_auto_send(n)
				frappe.db.commit()
		frappe.db.rollback()
		sent_all = [n for n in names + [state["short"]] if so_row(n).stokka_order_number]
		note(len(sent_all) == len(names) + 1, "Every normal order is in Stokka", f"{len(sent_all)} of {len(names) + 1}")
		nocat = so_row(state["nocat"])
		note(not nocat.stokka_order_number and bool(nocat.stokka_send_error), "The unknown-item order is held back with a readable reason", (nocat.stokka_send_error or "")[:100])
		before = {n: so_row(n).stokka_order_number for n in sent_all}
		for n in sent_all:
			run_auto_send(n)
		frappe.db.commit()
		frappe.db.rollback()
		note(before == {n: so_row(n).stokka_order_number for n in sent_all}, "Running the send job again changes nothing (no duplicates)")
		pr = stokka.post(stokka.site_path(f"/orders/{so_row(state['urgent']).stokka_order_id}/priority"), {"priority": "urgent"})
		note(pr.status_code == 200, "One order marked urgent in Stokka", f"HTTP {pr.status_code}")
	step("sales rush", rush)

	# -------------------------------------------------------------------------------- 10:00
	log("10:00", "Warehouse floor")

	def floor():
		shipped = []
		order_list = [state["urgent"]] + [n for n in state["orders"] if n not in (state["urgent"], state.get("cancel"), state.get("auto"))]
		for name in order_list:
			oid = so_row(name).stokka_order_id
			if not oid:
				note(False, f"{name} has no Stokka order to work on")
				continue
			codes = [stokka.post(stokka.site_path(f"/orders/{oid}/{a}")).status_code for a in ("allocate", "pick", "ship")]
			if codes == [200, 200, 200]:
				shipped.append(name)
			else:
				note(False, f"{name}: allocate, pick, ship", str(codes))
		state["shipped"] = shipped
		note(len(shipped) == len(order_list), "Normal orders allocated, picked and shipped", f"{len(shipped)} of {len(order_list)}")
		if state.get("cancel"):
			c = stokka.post(stokka.site_path(f"/orders/{so_row(state['cancel']).stokka_order_id}/cancel"))
			note(c.status_code == 200, "A customer cancels: the order is cancelled in Stokka", f"HTTP {c.status_code}")
		short_id = so_row(state["short"]).stokka_order_id
		a = stokka.post(stokka.site_path(f"/orders/{short_id}/allocate"))
		note(a.status_code != 200, "The impossible order cannot be allocated and stays open", f"HTTP {a.status_code}")
	step("floor", floor)

	def deliveries():
		want = state.get("shipped", [])
		got = wait_until(lambda: sum(1 for n in want if so_row(n).stokka_delivery_note) == len(want), seconds=120)
		by_message = sum(1 for n in want if so_row(n).stokka_delivery_note)
		note(bool(got), "Shipment messages created the Delivery Notes by themselves", f"{by_message} of {len(want)} within two minutes")
		for n in want:  # the 15-minute safety net, run now for any that were missed
			if not so_row(n).stokka_delivery_note:
				check_shipment(n)
				frappe.db.commit()
		frappe.db.rollback()
		dns = {n: so_row(n).stokka_delivery_note for n in want}
		note(all(dns.values()), "Every shipped order has a draft Delivery Note", f"{sum(1 for v in dns.values() if v)} of {len(want)}")
		state["dns"] = {k: v for k, v in dns.items() if v}
		if state.get("cancel"):
			r = check_shipment(state["cancel"])
			frappe.db.commit()
			note(r.get("status") == "cancelled" and not r.get("delivery_note"), "The cancelled order produces no Delivery Note", str(r.get("status")))
	step("delivery notes", deliveries)

	# -------------------------------------------------------------------------------- 13:00
	log("13:00", "Manager in the ERP: review and submit Delivery Notes")

	def review():
		bad = 0
		for so_name, dn_name in state.get("dns", {}).items():
			so = frappe.get_doc("Sales Order", so_name)
			dn = frappe.get_doc("Delivery Note", dn_name)
			same = {(r.item_code, flt(r.qty), r.warehouse) for r in so.items} == {(r.item_code, flt(r.qty), r.warehouse) for r in dn.items}
			bad += 0 if same and dn.docstatus == 0 else 1
		note(bad == 0, "Every draft matches its order and is still a draft", f"{bad} mismatches")
		before = {i: flt(frappe.db.get_value("Bin", {"item_code": i, "warehouse": conn.warehouse}, "actual_qty")) for i in ITEMS}
		to_submit = frappe.get_all("Delivery Note", filters={"docstatus": 0, "customer": ["like", "SIM Customer%"]}, pluck="name")
		older = len(set(to_submit) - set(state.get("dns", {}).values()))
		if older:
			print(f"      {older} drafts from an earlier run are submitted too.")
		shipped_qty = {i: 0.0 for i in ITEMS}
		for dn_name in to_submit:
			dn = frappe.get_doc("Delivery Note", dn_name)
			for r in dn.items:
				shipped_qty[r.item_code] = shipped_qty.get(r.item_code, 0.0) + flt(r.qty)
			dn.submit()
		frappe.db.commit()
		after = {i: flt(frappe.db.get_value("Bin", {"item_code": i, "warehouse": conn.warehouse}, "actual_qty")) for i in ITEMS}
		note(all(abs(before[i] - after[i] - shipped_qty[i]) < 0.001 for i in ITEMS), "Submitting the notes moved stock by exactly the shipped quantities", str({i: before[i] - after[i] for i in ITEMS}))
	step("review and submit", review)

	def automatic():
		name = state.get("auto")
		if not name:
			return
		c = frappe.get_doc("Stokka Connection", conn.name)
		c.auto_submit_delivery = 1
		c.auto_submit_max_amount = 5000
		c.save()
		frappe.db.commit()
		oid = so_row(name).stokka_order_id
		codes = [stokka.post(stokka.site_path(f"/orders/{oid}/{a}")).status_code for a in ("allocate", "pick", "ship")]
		note(codes == [200, 200, 200], "Last order shipped with automatic submit switched on", str(codes))
		dn = wait_until(lambda: so_row(name).stokka_delivery_note, seconds=120)
		if not dn:
			check_shipment(name)
			frappe.db.commit()
			dn = so_row(name).stokka_delivery_note
		status = frappe.db.get_value("Delivery Note", dn, "docstatus") if dn else None
		note(status == 1, "Its Delivery Note was submitted automatically", f"docstatus {status}, note: {so_row(name).stokka_sync_status}")
		if dn:
			state["dns"][name] = dn
			state["shipped"].append(name)
	step("automatic submit", automatic)

	# -------------------------------------------------------------------------------- 15:00
	log("15:00", "Billing")

	def billing():
		from erpnext.stock.doctype.delivery_note.mapper import make_sales_invoice

		made = 0
		for dn_name in state.get("dns", {}).values():
			si = make_sales_invoice(dn_name)
			prepare_italian_invoice(si)
			si.insert()
			# The payment schedule only exists after insert (built from the payment terms), so its payment method is set now.
			for row in si.get("payment_schedule") or []:
				row.mode_of_payment = "Cash"
				row.mode_of_payment_code = frappe.db.get_value("Mode of Payment", "Cash", "mode_of_payment_code")
			si.save()
			si.submit()
			state["created"]["si"].append(si.name)
			made += 1
		frappe.db.commit()
		note(made == len(state.get("dns", {})) and made > 0, "A Sales Invoice for every delivered order", f"{made} invoices")
		total = sum(flt(frappe.db.get_value("Sales Invoice", n, "grand_total")) for n in state["created"]["si"])
		note(total > 0, "Invoiced total is positive", str(total))
	step("billing", billing)

	def payments():
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		cash = frappe.db.get_value("Company", conn.company, "default_cash_account")
		if not cash:
			note(True, "Payments skipped: the company has no default cash account (set one to include them)")
			return
		paid = 0
		for name in state["created"]["si"][::2]:
			pe = get_payment_entry("Sales Invoice", name)
			pe.paid_to = cash
			pe.reference_no = "SIM-" + name
			pe.reference_date = nowdate()
			pe.insert()
			pe.submit()
			state["created"]["pe"].append(pe.name)
			paid += 1
		frappe.db.commit()
		outstanding = [flt(frappe.db.get_value("Sales Invoice", n, "outstanding_amount")) for n in state["created"]["si"][::2]]
		note(paid > 0 and all(o == 0 for o in outstanding), "Every second invoice paid in cash and closed", f"{paid} payments")
	step("payments", payments)

	# -------------------------------------------------------------------------------- 16:00
	log("16:00", "Manager views")
	site = stokka.site["id"]
	views = ["/sites/{s}/orders?status=open", "/sites/{s}/orders?status=shipped", "/sites/{s}/inventory", "/sites/{s}/ledger?limit=50",
		"/sites/{s}/pick-tasks", "/sites/{s}/shipments", "/sites/{s}/reports/valuation", "/sites/{s}/reports/movements?from={d}&to={d}&groupBy=reason",
		"/reports/reconcile", "/sites/{s}/counts", "/sites/{s}/adjustments", "/clients", "/invoices", "/automation/deliveries", "/sites/{s}/dock-appointments"]
	for path in views:
		def view(path=path):
			r = stokka.get(path.format(s=site, d=nowdate()))
			note(r.status_code == 200, "Stokka " + path.split("?")[0].replace(site, "<site>"), f"HTTP {r.status_code}")
		step("view " + path, view)

	def erp_views():
		from erpnext.accounts.report.general_ledger.general_ledger import execute as gl

		columns, rows = gl(frappe._dict({"company": conn.company, "from_date": nowdate(), "to_date": nowdate(), "group_by": "Group by Voucher (Consolidated)"}))
		note(len(rows) > 0, "ERP General Ledger report runs and has today's entries", f"{len(rows)} rows")
		from erpnext.stock.report.stock_balance.stock_balance import execute as sb

		columns, rows = sb(frappe._dict({"company": conn.company, "from_date": nowdate(), "to_date": nowdate(), "warehouse": conn.warehouse}))[:2]
		note(len(rows) > 0, "ERP Stock Balance report runs", f"{len(rows)} rows")
	step("ERP reports", erp_views)

	# -------------------------------------------------------------------------------- 17:30
	log("17:30", "End of day")

	def closing():
		_sync_catalog(conn)
		frappe.db.commit()
		onhand = {r.item: flt(r.on_hand) for r in frappe.get_all("Stokka Stock Item", filters={"parent": conn.name}, fields=["item", "on_hand"])}
		erp = {i: flt(frappe.db.get_value("Bin", {"item_code": i, "warehouse": conn.warehouse}, "actual_qty")) for i in ITEMS}
		diffs = {i: (erp[i], onhand.get(i)) for i in ITEMS if abs(erp[i] - flt(onhand.get(i))) > 0.001}
		note(not diffs, "Stock in the ERP equals stock in Stokka for every item", str(diffs) if diffs else str({i: erp[i] for i in ITEMS}))
		sim_vouchers = state["created"]["pr"] + state["created"]["si"] + state["created"]["pe"] + list(state.get("dns", {}).values())
		if sim_vouchers:
			rows = frappe.db.sql("select sum(debit), sum(credit) from `tabGL Entry` where voucher_no in %s and is_cancelled = 0", (tuple(sim_vouchers),))
			debit, credit = flt(rows[0][0]), flt(rows[0][1])
			note(abs(debit - credit) < 0.01 and debit > 0, "Accounts balance: debits equal credits for today's vouchers", f"{debit} / {credit}")
		leftover = frappe.db.sql("select count(*) from `tabDelivery Note` where docstatus = 0 and customer like 'SIM Customer%%'")[0][0]
		note(leftover == 0, "No Delivery Note left as a draft", str(leftover))
		cancelled = so_row(state["cancel"]) if state.get("cancel") else None
		if cancelled:
			note(cancelled.stokka_sync_status == "cancelled", "The cancelled order is marked cancelled in the ERP", str(cancelled.stokka_sync_status))
		held = so_row(state["short"])
		note(bool(held.stokka_order_number) and not held.stokka_delivery_note, "The impossible order is still open, with no Delivery Note")
		if held.stokka_order_id:  # tidy the queue: the manager cancels what cannot be fulfilled
			c = stokka.post(stokka.site_path(f"/orders/{held.stokka_order_id}/cancel"))
			note(c.status_code == 200, "The manager cancels the order that cannot be fulfilled", f"HTTP {c.status_code}")
	step("closing", closing)
finally:
	try:
		c = frappe.get_doc("Stokka Connection", conn_name)
		c.auto_send = original["auto_send"]
		c.auto_submit_delivery = original["auto_submit_delivery"]
		c.save()
		frappe.db.commit()
		print(f"\nSettings restored: automatic sending {'on' if original['auto_send'] else 'off'}, automatic submit {'on' if original['auto_submit_delivery'] else 'off'}.")
	except Exception as error:
		print("WARNING  Could not restore the connection settings:", str(error)[:150])
	if os.environ.get("CLEANUP"):
		print("\nCleanup: cancelling today's SIM documents (newest first).")
		for doctype, names in (("Payment Entry", state["created"]["pe"]), ("Sales Invoice", state["created"]["si"]),
				("Delivery Note", list(state.get("dns", {}).values())), ("Sales Order", state.get("orders", []) + [state.get("short"), state.get("nocat")]),
				("Purchase Receipt", state["created"]["pr"]), ("Purchase Order", state["created"]["po"])):
			for name in reversed([n for n in names if n]):
				try:
					doc = frappe.get_doc(doctype, name)
					if doc.docstatus == 1:
						doc.flags.ignore_links = True  # a Delivery Note and its Sales Order point at each other; cancelling both is the intent
						doc.cancel()
						frappe.db.commit()
				except Exception as error:
					frappe.db.rollback()
					print(f"  could not cancel {doctype} {name}: {re.sub(chr(60) + '[^>]*' + chr(62), '', str(error))[:260]}")
	frappe.destroy()

total = len(report)
passed = sum(1 for r in report if r[1])
print("\n" + "=" * 70 + "\nDAY REPORT\n" + "=" * 70)
for sec in dict.fromkeys(r[0] for r in report):
	rows = [r for r in report if r[0] == sec]
	print(f"[{sec}] {sum(1 for r in rows if r[1])}/{len(rows)} passed")
for r in report:
	if not r[1]:
		print(f"  FAIL [{r[0]}] {r[2]}  ({r[3]})")
print(f"\nRESULT: {passed}/{total} checks passed" + ("  -  ALL PASSED" if passed == total and total else ""))
sys.exit(0 if passed == total and total else 1)

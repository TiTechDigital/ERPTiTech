"""Quick billing check, no Stokka needed: one Sales Invoice (with VAT, Italian payment method) paid in cash and closed.
Creates a SIM customer and item if missing, then cancels the invoice and payment (KEEP=1 keeps them). env: SITE, COMPANY, KEEP
"""
import os
import sys

import frappe
from frappe.utils import flt, nowdate

frappe.init(site=os.environ.get("SITE", "titecherp.localhost"), sites_path=".")
frappe.connect()
frappe.set_user("Administrator")
company = os.environ.get("COMPANY") or frappe.db.get_value("Company", {}, "name", order_by="creation asc")
c = frappe.get_doc("Company", company)
made = []


def step(name, fn):
	try:
		r = fn()
		print(f"PASS  {name}" + (f"  ({r})" if r else ""))
		return True
	except Exception as e:
		frappe.db.rollback()
		print(f"FAIL  {name}  ({str(e)[:300]})")
		return False


def customer():
	cust = "SIM Billing Customer"
	if not frappe.db.exists("Customer", cust):
		frappe.get_doc({"doctype": "Customer", "customer_name": cust, "customer_type": "Company", "tax_id": "09001234560",
			"customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}, "name"), "territory": frappe.db.get_value("Territory", {"is_group": 0}, "name")}).insert()
	if not frappe.db.sql("select 1 from `tabDynamic Link` where link_doctype='Customer' and link_name=%s and parenttype='Address'", cust):
		frappe.get_doc({"doctype": "Address", "address_title": cust, "address_type": "Billing", "address_line1": "Via Prova 1", "city": "Milano", "pincode": "20100",
			"country": "Italy", "is_primary_address": 1, "links": [{"link_doctype": "Customer", "link_name": cust}]}).insert()
	frappe.db.commit()
	return cust


state = {}
ok = step("Test customer with tax ID and address", lambda: state.setdefault("c", customer()))
if ok:
	def invoice():
		si = frappe.new_doc("Sales Invoice")
		si.update({"company": company, "customer": state["c"], "posting_date": nowdate(), "set_posting_time": 0, "update_stock": 0, "due_date": nowdate()})
		# a service-type line, so no stock is needed
		item = frappe.db.get_value("Item", {"is_stock_item": 0, "disabled": 0}, "name")
		if not item:
			item = frappe.get_doc({"doctype": "Item", "item_code": "SIM-SERVICE", "item_name": "SIM-SERVICE", "item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
				"stock_uom": "Nos", "is_stock_item": 0}).insert().name
		si.append("items", {"item_code": item, "qty": 2, "rate": 50})
		si.set_missing_values()
		tpl = (frappe.db.get_value("Sales Taxes and Charges Template", {"company": company, "is_default": 1}, "name")
			or frappe.db.get_value("Sales Taxes and Charges Template", {"company": company}, "name"))
		if tpl:
			si.taxes_and_charges = tpl
			for t in frappe.get_doc("Sales Taxes and Charges Template", tpl).taxes:
				si.append("taxes", {k: t.get(k) for k in ("charge_type", "account_head", "description", "rate", "row_id", "cost_center") if t.get(k) not in (None, "")})
		else:
			acc = frappe.db.get_value("Account", {"company": company, "account_type": "Tax", "is_group": 0}, "name")
			si.append("taxes", {"charge_type": "On Net Total", "account_head": acc, "rate": 22, "description": "IVA 22%"})
		si.insert()
		if frappe.db.get_value("Mode of Payment", "Cash", "mode_of_payment_code") != "MP01-Contanti":
			frappe.db.set_value("Mode of Payment", "Cash", "mode_of_payment_code", "MP01-Contanti")
		for row in si.get("payment_schedule") or []:
			row.mode_of_payment = "Cash"
			row.mode_of_payment_code = frappe.db.get_value("Mode of Payment", "Cash", "mode_of_payment_code")
		si.save()
		si.submit()
		frappe.db.commit()
		made.append(("Sales Invoice", si.name))
		state["si"] = si.name
		return f"{si.name}, total {si.grand_total}"

	if step("Sales Invoice created and submitted (VAT, e-invoice rules)", invoice):
		def pay():
			from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
			pe = get_payment_entry("Sales Invoice", state["si"])
			pe.mode_of_payment = "Cash"
			pe.reference_no, pe.reference_date = "SIM", nowdate()
			pe.insert()
			pe.submit()
			frappe.db.commit()
			made.insert(0, ("Payment Entry", pe.name))
			return pe.name

		step("Payment in cash recorded", pay)
		step("Invoice is closed (nothing outstanding)", lambda: flt(frappe.db.get_value("Sales Invoice", state["si"], "outstanding_amount")) == 0 or (_ for _ in ()).throw(Exception("outstanding is not 0")))

if not os.environ.get("KEEP"):
	for dt, n in made:
		try:
			d = frappe.get_doc(dt, n)
			if d.docstatus == 1:
				d.cancel()
				frappe.db.commit()
		except Exception as e:
			frappe.db.rollback()
			print(f"  could not cancel {dt} {n}: {str(e)[:150]}")
frappe.destroy()

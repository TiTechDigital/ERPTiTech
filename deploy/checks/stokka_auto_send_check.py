"""Live check: automatic sending of Sales Orders to Stokka, and the retry bookkeeping.

Creates two REAL Sales Orders (one that must fail cleanly, one that must be sent) and turns the
connection's automatic sending on for the duration of the test, then restores it.
It runs the background job function directly, so it does not wait for the worker.
"""
import os
import sys

import frappe
from frappe.utils import add_days, nowdate

frappe.init(site=os.environ.get("SITE", "titecherp.localhost"), sites_path=".")
frappe.connect()
frappe.set_user("Administrator")
results = []


def check(name, ok, detail=""):
	results.append(bool(ok))
	print(("PASS  " if ok else "FAIL  ") + name + (f"  ({detail})" if detail else ""))


def make_order(conn, item, customer):
	order = frappe.get_doc(
		{
			"doctype": "Sales Order",
			"company": conn.company,
			"customer": customer,
			"transaction_date": nowdate(),
			"delivery_date": add_days(nowdate(), 3),
			"items": [{"item_code": item, "qty": 1, "rate": 1, "warehouse": conn.warehouse, "delivery_date": add_days(nowdate(), 3)}],
		}
	)
	order.insert()
	order.submit()
	frappe.db.commit()
	return order.name


try:
	name = os.environ.get("CONNECTION") or frappe.db.get_value("Stokka Connection", {"enabled": 1}, "name")
	if not name:
		print("STOP  Create and enable a Stokka Connection first.")
		sys.exit(2)
	conn = frappe.get_doc("Stokka Connection", name)
	customer = frappe.db.get_value("Customer", {"customer_name": "Stokka Test Customer"}, "name")
	catalog_item = next((r.item for r in conn.stock_items), None)
	if not customer or not catalog_item:
		print("STOP  Run stokka_order_flow.py STEP=send once first (creates the test customer) and keep one item on the connection.")
		sys.exit(2)
	was_on = conn.auto_send
	conn.auto_send = 1
	conn.save()
	frappe.db.commit()
	check("Turning automatic sending on records a start time", bool(conn.auto_send_from), str(conn.auto_send_from))

	from erpnext.erpnext_integrations.stokka import MAX_SEND_ATTEMPTS, run_auto_send

	try:
		# 1. an item that is not in the Stokka catalog must fail cleanly, with a readable reason
		other = frappe.db.get_value(
			"Item",
			{"is_stock_item": 1, "disabled": 0, "has_serial_no": 0, "has_batch_no": 0, "name": ["not in", [r.item for r in conn.stock_items]]},
			"name",
		)
		if other:
			bad = make_order(conn, other, customer)
			run_auto_send(bad)
			row = frappe.db.get_value("Sales Order", bad, ["stokka_order_number", "stokka_send_error", "stokka_send_attempts"], as_dict=True)
			check("Order with an item missing from the catalog is not sent", not row.stokka_order_number)
			check("The reason is shown on the order", bool(row.stokka_send_error), (row.stokka_send_error or "")[:90])
			check("The failed attempt is counted", row.stokka_send_attempts == 1, str(row.stokka_send_attempts))
		else:
			print("SKIP  No second stock item exists, so the failure case was skipped.")

		# 2. a normal order is sent by the job and the error fields stay empty
		good = make_order(conn, catalog_item, customer)
		run_auto_send(good)
		row = frappe.db.get_value("Sales Order", good, ["stokka_order_number", "stokka_send_error", "stokka_send_attempts"], as_dict=True)
		check("Order with a catalog item is sent by the job", bool(row.stokka_order_number), row.stokka_order_number or "")
		check("No error is left on it", not row.stokka_send_error and not row.stokka_send_attempts)
		run_auto_send(good)
		same = frappe.db.get_value("Sales Order", good, "stokka_order_number")
		check("Running the job again does not create a duplicate", same == row.stokka_order_number)
		print(f"      Test orders: {good} (sent)" + (f", {bad} (failed on purpose)" if other else ""))
		print(f"      Retries stop after {MAX_SEND_ATTEMPTS} real failures; unreachable-Stokka errors retry without limit.")
	finally:
		conn.reload()
		conn.auto_send = was_on
		conn.save()
		frappe.db.commit()
		print(f"Automatic sending restored to {'on' if was_on else 'off'}.")
finally:
	frappe.destroy()

print("\nRESULT: " + ("ALL PASSED" if results and all(results) else "FAILURES - see FAIL lines above"))
sys.exit(0 if results and all(results) else 1)

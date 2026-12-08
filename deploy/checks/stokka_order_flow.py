"""Live end-to-end test of one order. This creates a REAL Sales Order and a REAL order in Stokka.

STEP=send     create a test Sales Order (1 unit of the first item with stock), send it to Stokka,
              then send a correctly signed shipment message to the webhook to prove that path.
              Prints the Sales Order name. Then ship the order in Stokka.
STEP=check    (SO=<name>) after shipping in Stokka: fetch the shipment and confirm a DRAFT Delivery Note
              exists with the right item, quantity and warehouse; run it twice to prove no duplicate.
Never prints the token or the webhook secret. It never submits the Delivery Note.
"""
import hashlib
import hmac
import json
import os
import sys
import time

import frappe
import requests
from frappe.utils import add_days, nowdate

frappe.init(site=os.environ.get("SITE", "titecherp.localhost"), sites_path=".")
frappe.connect()
frappe.set_user("Administrator")
results = []


def check(name, ok, detail=""):
	results.append(bool(ok))
	print(("PASS  " if ok else "FAIL  ") + name + (f"  ({detail})" if detail else ""))


def finish():
	frappe.destroy()
	print("\nRESULT: " + ("ALL PASSED" if results and all(results) else "FAILURES - see FAIL lines above"))
	sys.exit(0 if results and all(results) else 1)


step = os.environ.get("STEP", "send")
try:
	if step == "send":
		name = os.environ.get("CONNECTION") or frappe.db.get_value("Stokka Connection", {"enabled": 1}, "name")
		if not name:
			print("STOP  Create and enable a Stokka Connection first.")
			sys.exit(2)
		conn = frappe.get_doc("Stokka Connection", name)
		if not conn.get_password("webhook_secret", raise_exception=False):
			print("STOP  Save the Webhook Signing Secret on the Stokka Connection first.")
			sys.exit(2)
		item = next((r.item for r in conn.stock_items), None)
		if not item:
			print("STOP  Add at least one item to the Stokka Connection and sync it first.")
			sys.exit(2)
		customer = frappe.db.get_value("Customer", {"customer_name": "Stokka Test Customer"}, "name")
		if not customer:
			group = frappe.db.get_single_value("Selling Settings", "customer_group")
			if not group or frappe.db.get_value("Customer Group", group, "is_group"):
				group = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
			territory = frappe.db.get_single_value("Selling Settings", "territory")
			if not territory or frappe.db.get_value("Territory", territory, "is_group"):
				territory = frappe.db.get_value("Territory", {"is_group": 0}, "name")
			customer = frappe.get_doc(
				{
					"doctype": "Customer",
					"customer_name": "Stokka Test Customer",
					"customer_group": group,
					"territory": territory,
				}
			).insert().name
		order = frappe.get_doc(
			{
				"doctype": "Sales Order",
				"company": conn.company,
				"customer": customer,
				"transaction_date": nowdate(),
				"delivery_date": add_days(nowdate(), 3),
				"items": [
					{"item_code": item, "qty": 1, "rate": 1, "warehouse": conn.warehouse, "delivery_date": add_days(nowdate(), 3)}
				],
			}
		)
		order.insert()
		order.submit()
		frappe.db.commit()
		print(f"Created Sales Order {order.name} for item {item}")

		from erpnext.erpnext_integrations.stokka import send_order

		sent = send_order(order.name)
		frappe.db.commit()
		check("Order is accepted by Stokka", sent.get("number", "").startswith("TT-"), sent.get("number", ""))
		sent_again = send_order(order.name)
		check("Sending again returns the same order (no duplicate)", sent_again == sent)
		row = frappe.db.get_value(
			"Sales Order", order.name, ["stokka_order_number", "stokka_order_id", "stokka_connection"], as_dict=True
		)
		check("Sales Order stores the Stokka link", bool(row.stokka_order_number and row.stokka_order_id))

		# prove the signed webhook path end to end through the public address
		secret = conn.get_password("webhook_secret", raise_exception=False) or ""
		body = json.dumps(
			{
				"event": "order.shipped",
				"order": row.stokka_order_number,
				"orderId": row.stokka_order_id,
				"connectionId": row.stokka_connection,
			}
		).encode()
		ts = str(int(time.time()))
		signature = "sha256=" + hmac.new(secret.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()
		hook = (os.environ.get("SITE_URL") or frappe.utils.get_url()).rstrip("/") + (
			"/api/method/erpnext.erpnext_integrations.stokka.shipment_webhook"
		)
		response = requests.post(
			hook,
			data=body,
			headers={"Content-Type": "application/json", "X-Stokka-Timestamp": ts, "X-Stokka-Signature": signature},
			timeout=20,
		)
		check("Signed webhook is accepted and queued", response.status_code == 200 and "queued" in response.text, f"HTTP {response.status_code}")
		print(f"\nNEXT: in Stokka allocate, pick and ship order {row.stokka_order_number}. Then run STEP=check SO={order.name}")

	elif step == "check":
		so = os.environ.get("SO")
		if not so:
			print("STOP  Pass SO=<Sales Order name>.")
			sys.exit(2)
		from erpnext.erpnext_integrations.stokka import check_shipment

		first = check_shipment(so)
		frappe.db.commit()
		if first.get("status") != "shipped":
			print(f"WAIT  Stokka still reports the order as '{first.get('status')}'. Ship it in Stokka, then run this again.")
			frappe.destroy()
			sys.exit(3)
		check("Stokka reports the order as shipped", first.get("status") == "shipped", str(first.get("status")))
		note = first.get("delivery_note")
		check("A Delivery Note was prepared", bool(note), str(note))
		if note:
			dn = frappe.get_doc("Delivery Note", note)
			order = frappe.get_doc("Sales Order", so)
			auto = frappe.db.get_value("Stokka Connection", order.stokka_connection, "auto_submit_delivery")
			if auto:
				print(f"      Automatic submit is ON: Delivery Note docstatus {dn.docstatus}, review note: {first.get('review')}")
				check("Delivery Note is submitted or left as a reviewed draft", dn.docstatus in (0, 1) and (dn.docstatus == 1 or bool(first.get("review"))))
			else:
				check("Delivery Note is a DRAFT (stock not posted)", dn.docstatus == 0, f"docstatus {dn.docstatus}")
			want = {(r.item_code, float(r.qty), r.warehouse) for r in order.items}
			got = {(r.item_code, float(r.qty), r.warehouse) for r in dn.items}
			check("Item, quantity and warehouse match the order", want == got)
			again = check_shipment(so)
			check("Checking again returns the same Delivery Note", again.get("delivery_note") == note)
			print(f"\nNEXT: review Delivery Note {note} in TiTechERP and submit it to move stock.")
finally:
	pass

finish()

"""Live check: TiTechERP <-> Stokka connection, without creating any order.

1. Syncs the connection's item list to Stokka and reads stock back.
2. Sends a deliberately wrongly-signed shipment message to the public webhook address: it must be refused.
Never prints the token or the webhook secret.
"""
import os
import sys
import time

import frappe
import requests

frappe.init(site=os.environ.get("SITE", "titecherp.localhost"), sites_path=".")
frappe.connect()
frappe.set_user("Administrator")
results = []


def check(name, ok, detail=""):
	results.append(bool(ok))
	print(("PASS  " if ok else "FAIL  ") + name + (f"  ({detail})" if detail else ""))


try:
	name = os.environ.get("CONNECTION") or frappe.db.get_value("Stokka Connection", {"enabled": 1}, "name")
	if not name:
		print("STOP  Create and enable a Stokka Connection first.")
		sys.exit(2)
	doc = frappe.get_doc("Stokka Connection", name)
	print(f"Using Stokka Connection {name}, company {doc.company}, warehouse {doc.warehouse}")
	check("Connection has items to sync", len(doc.stock_items) > 0, f"{len(doc.stock_items)} items")
	check("Token is saved", bool(doc.get_password("token", raise_exception=False)))
	check("Webhook secret is saved", bool(doc.get_password("webhook_secret", raise_exception=False)))

	from erpnext.erpnext_integrations.stokka import _sync_catalog

	try:
		result = _sync_catalog(doc)
		frappe.db.commit()
		check("Catalog sync reaches Stokka and returns stock", result.get("synced") == len(doc.stock_items), str(result))
		for row in frappe.get_all(
			"Stokka Stock Item", filters={"parent": name}, fields=["item", "on_hand", "reserved", "available"]
		):
			print(f"      {row.item}: on hand {row.on_hand}, reserved {row.reserved}, available {row.available}")
	except Exception as error:
		frappe.db.rollback()
		check("Catalog sync reaches Stokka and returns stock", False, str(error)[:200])

	url = os.environ.get("SITE_URL") or frappe.utils.get_url()
	hook = url.rstrip("/") + "/api/method/erpnext.erpnext_integrations.stokka.shipment_webhook"
	body = b'{"event":"order.shipped","order":"TT-00000000000000000000000000000000","orderId":"x","connectionId":"' + name.encode() + b'"}'
	response = requests.post(
		hook,
		data=body,
		headers={
			"Content-Type": "application/json",
			"X-Stokka-Timestamp": str(int(time.time())),
			"X-Stokka-Signature": "sha256=" + "0" * 64,
		},
		timeout=20,
	)
	check("Webhook refuses a wrong signature", response.status_code in (401, 403), f"HTTP {response.status_code} from {url}")
finally:
	frappe.destroy()

print("\nRESULT: " + ("ALL PASSED" if results and all(results) else "FAILURES - see FAIL lines above"))
sys.exit(0 if results and all(results) else 1)

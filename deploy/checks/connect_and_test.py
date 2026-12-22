"""One script: pair TiTechERP with Stokka, put an item in the catalog, send a test order, ship it in Stokka and
confirm the draft Delivery Note. Run it with deploy/checks/README.md ("All in one").

Credentials are read from the environment, never printed and never sent anywhere except Stokka's own API:
  STOKKA_COMPANY_CODE, STOKKA_EMAIL, STOKKA_PASSWORD   (a Stokka admin; needed to pair and to ship)
  STOKKA_MFA_CODE   current 6-digit authenticator code, only when the account uses two-step sign-in
  SITE_URL     public address of this ERP, e.g. https://clouderp.titechdigital.it
  API_URL      default https://wms.titechdigital.it/api
  COMPANY, WAREHOUSE   optional; chosen automatically when there is an existing connection
  STOKKA_SITE  optional name of the Stokka warehouse to ship from (default: the first one)
  PHASE        all (default) | connect | send | ship
  SO           the Sales Order for PHASE=ship
Creates real records. Never submits the Delivery Note. Stock must already be received in Stokka for the shipping part.
"""
import hashlib
import hmac
import json
import os
import sys
import time
from urllib.parse import parse_qs, urlsplit

import frappe
import requests
from frappe.utils import add_days, nowdate

frappe.init(site=os.environ.get("SITE", "titecherp.localhost"), sites_path=".")
frappe.connect()
frappe.set_user("Administrator")
results = []
API = os.environ.get("API_URL", "https://wms.titechdigital.it/api").rstrip("/")
SITE_URL = os.environ.get("SITE_URL", "").rstrip("/")
PHASE = os.environ.get("PHASE", "all")
HOOK = "/api/method/erpnext.erpnext_integrations.stokka.shipment_webhook"


def check(name, ok, detail=""):
	results.append(bool(ok))
	print(("PASS  " if ok else "FAIL  ") + name + (f"  ({detail})" if detail else ""), flush=True)
	return ok


def stop(message, code=2):
	print("STOP  " + message, flush=True)
	frappe.db.rollback()
	sys.exit(code)


_session = []


def stokka_session():
	if _session:  # one sign-in per run: an authenticator code can only be used once
		return _session[0]
	needed = ["STOKKA_COMPANY_CODE", "STOKKA_EMAIL", "STOKKA_PASSWORD"]
	if any(not os.environ.get(key) for key in needed):
		stop("Set " + ", ".join(needed) + " (see deploy/checks/README.md).")
	session = requests.Session()
	response = session.post(
		API + "/auth/login",
		json={"tenant": os.environ["STOKKA_COMPANY_CODE"], "email": os.environ["STOKKA_EMAIL"], "password": os.environ["STOKKA_PASSWORD"]},
		timeout=30,
	)
	if response.status_code != 200:
		stop(f"Stokka sign-in was refused (HTTP {response.status_code}). Check the company code, email and password.")
	if response.json().get("mfaRequired"):
		code = os.environ.get("STOKKA_MFA_CODE", "").strip()
		if not code:
			stop("This account uses two-step sign-in. Set STOKKA_MFA_CODE to the current 6-digit authenticator code and run again right away.")
		if not code.isdigit() or len(code) != 6:
			stop("STOKKA_MFA_CODE must be the 6-digit code from your authenticator app (not a recovery code).")
		verified = session.post(API + "/auth/mfa/verify", json={"code": code}, timeout=30)
		if verified.status_code != 200:
			stop(f"The authenticator code was refused (HTTP {verified.status_code}). Codes last about 30 seconds; get a fresh one.")
	_session.append(session)
	return session


def stokka_site(session):
	sites = session.get(API + "/sites", timeout=30).json().get("sites", [])
	wanted = os.environ.get("STOKKA_SITE")
	site = next((s for s in sites if s["name"] == wanted), None) if wanted else (sites[0] if sites else None)
	if not site:
		stop("No Stokka warehouse found for this account.")
	return site


TEST_ITEM = "STOKKA-TEST-ITEM"


def ensure_test_item(conn):
	"""A dedicated item for this test, so real products and real stock are never touched."""
	if not frappe.db.exists("Item", TEST_ITEM):
		group = frappe.db.get_value("Item Group", {"is_group": 0}, "name")
		frappe.get_doc({"doctype": "Item", "item_code": TEST_ITEM, "item_name": "Stokka test item", "item_group": group,
			"stock_uom": "Nos", "is_stock_item": 1}).insert()
		print(f"Created test item {TEST_ITEM}")
	if TEST_ITEM not in {row.item for row in conn.stock_items}:
		conn.append("stock_items", {"item": TEST_ITEM})
		conn.save()
	frappe.db.commit()
	return frappe.get_doc("Stokka Connection", conn.name)


def connection():
	name = os.environ.get("CONNECTION") or frappe.db.get_value("Stokka Connection", {"enabled": 1}, "name")
	return frappe.get_doc("Stokka Connection", name) if name else None


try:
	# ---------------------------------------------------------------- 1. connect
	if PHASE in ("all", "connect"):
		conn = connection()
		has_secret = bool(conn and conn.get_password("webhook_secret", raise_exception=False))
		if conn and has_secret and not os.environ.get("REPAIR"):
			print(f"Already paired: {conn.name} (set REPAIR=1 to pair again).")
		else:
			if not SITE_URL.startswith("https://"):
				stop("Set SITE_URL to this ERP's public https address.")
			from erpnext.erpnext_integrations.stokka import finish_pairing, start_pairing

			company = os.environ.get("COMPANY") or (conn.company if conn else frappe.db.get_value("Company", {}, "name"))
			warehouse = os.environ.get("WAREHOUSE") or (conn.warehouse if conn else None)
			if not warehouse:
				warehouse = frappe.db.get_value("Warehouse", {"company": company, "is_group": 0}, "name")
			# A connection that never got its signing secret still owns the warehouse (one connection per warehouse).
			# Park it: disabled, warehouse cleared, history kept. One that has a secret is never touched.
			for old_name in frappe.get_all("Stokka Connection", filters={"warehouse": warehouse}, pluck="name"):
				old = frappe.get_doc("Stokka Connection", old_name)
				if old.get_password("webhook_secret", raise_exception=False):
					if os.environ.get("REPAIR") and old.enabled:
						print(f"Connection {old_name} will be paired again in place (new token, same warehouse).")
						continue
					stop(f"Connection {old_name} already has a signing secret and uses {warehouse}. Disable or delete it in the ERP first.")
				frappe.db.set_value("Stokka Connection", old_name, {"enabled": 0, "warehouse": None, "auto_send": 0})
				frappe.db.commit()
				print(f"Parked the unfinished connection {old_name} (disabled, warehouse cleared). Delete it in the ERP when you like.")
			print(f"Pairing company {company}, warehouse {warehouse}")
			start = start_pairing(API, company, warehouse, SITE_URL)
			query = parse_qs(urlsplit(start["url"]).query)
			session = stokka_session()
			site = stokka_site(session)
			approve = session.post(
				API + "/integrations/titecherp/pairings",
				json={
					"siteId": site["id"],
					"erpName": urlsplit(SITE_URL).netloc,
					"returnUrl": query["return"][0],
					"callbackUrl": query["callback"][0],
					"state": query["state"][0],
				},
				timeout=30,
			)
			if not check("Stokka approves the pairing request", approve.status_code == 201, f"HTTP {approve.status_code} {approve.text[:120] if approve.status_code != 201 else ''}"):
				stop("Pairing was not approved.", 1)
			back = parse_qs(urlsplit(approve.json()["redirectUrl"]).query)
			finish_pairing(code=back["code"][0], state=back["state"][0])
			frappe.db.commit()
			frappe.local.response.pop("type", None)
			conn = connection()
			check("ERP saved an enabled connection with token and signing secret",
				bool(conn and conn.enabled and conn.get_password("token", raise_exception=False) and conn.get_password("webhook_secret", raise_exception=False)),
				conn.name if conn else "")

		conn = connection()
		if conn:
			conn = ensure_test_item(conn)
		from erpnext.erpnext_integrations.stokka import _sync_catalog

		try:
			synced = _sync_catalog(conn)
			frappe.db.commit()
			check("Item list synced to Stokka", synced.get("synced") == len(conn.stock_items), str(synced))
			for row in frappe.get_all("Stokka Stock Item", filters={"parent": conn.name}, fields=["item", "on_hand", "available"]):
				print(f"      {row.item}: on hand {row.on_hand}, available {row.available} in Stokka")
		except Exception as error:
			frappe.db.rollback()
			check("Item list synced to Stokka", False, str(error)[:200])

	# ---------------------------------------------------------------- 2. send
	so_name = os.environ.get("SO")
	if PHASE in ("all", "send"):
		conn = connection()
		if not conn:
			stop("No enabled Stokka Connection. Run with PHASE=connect first.")
		conn = ensure_test_item(conn)
		item = TEST_ITEM
		if so_name:
			print(f"Using existing Sales Order {so_name}")
		else:
			customer = frappe.db.get_value("Customer", {"customer_name": "Stokka Test Customer"}, "name")
			if not customer:
				group = frappe.db.get_single_value("Selling Settings", "customer_group")
				if not group or frappe.db.get_value("Customer Group", group, "is_group"):
					group = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
				territory = frappe.db.get_single_value("Selling Settings", "territory")
				if not territory or frappe.db.get_value("Territory", territory, "is_group"):
					territory = frappe.db.get_value("Territory", {"is_group": 0}, "name")
				customer = frappe.get_doc({"doctype": "Customer", "customer_name": "Stokka Test Customer", "customer_group": group, "territory": territory}).insert().name
			order = frappe.get_doc({
				"doctype": "Sales Order", "company": conn.company, "customer": customer, "transaction_date": nowdate(),
				"delivery_date": add_days(nowdate(), 3),
				"items": [{"item_code": item, "qty": 1, "rate": 1, "warehouse": conn.warehouse, "delivery_date": add_days(nowdate(), 3)}],
			})
			order.insert()
			order.submit()
			frappe.db.commit()
			so_name = order.name
			print(f"Created Sales Order {so_name}")
		from erpnext.erpnext_integrations.stokka import send_order

		sent = None
		last = ""
		# automatic sending may already have queued it; send_order is safe to repeat
		for _ in range(2):
			try:
				sent = send_order(so_name)
				frappe.db.commit()
				break
			except Exception as error:
				frappe.db.rollback()
				frappe.clear_messages()
				last = str(error)[:200]
		if not check("Order is accepted by Stokka", bool(sent and sent.get("number", "").startswith("TT-")), (sent or {}).get("number", last)):
			stop("The order was not sent.", 1)
		check("Sending again returns the same order", send_order(so_name) == sent)
		row = frappe.db.get_value("Sales Order", so_name, ["stokka_order_number", "stokka_order_id", "stokka_connection"], as_dict=True)
		secret = conn.get_password("webhook_secret", raise_exception=False) or ""
		body = json.dumps({"event": "order.shipped", "order": row.stokka_order_number, "orderId": row.stokka_order_id, "connectionId": row.stokka_connection}).encode()
		stamp = str(int(time.time()))
		signature = "sha256=" + hmac.new(secret.encode(), stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
		reply = requests.post(SITE_URL + HOOK if SITE_URL else frappe.utils.get_url() + HOOK, data=body,
			headers={"Content-Type": "application/json", "X-Stokka-Timestamp": stamp, "X-Stokka-Signature": signature}, timeout=20)
		check("Signed webhook is accepted", reply.status_code == 200, f"HTTP {reply.status_code}")

	# ---------------------------------------------------------------- 3. ship in Stokka and confirm
	if PHASE in ("all", "ship"):
		if not so_name:
			stop("Pass SO=<Sales Order> for PHASE=ship.")
		order = frappe.get_doc("Sales Order", so_name)
		conn = frappe.get_doc("Stokka Connection", order.stokka_connection)
		from erpnext.erpnext_integrations.stokka import _sync_catalog, check_shipment

		_sync_catalog(conn)
		frappe.db.commit()
		item = order.items[0].item_code
		need = int(order.items[0].qty)
		available = frappe.db.get_value("Stokka Stock Item", {"parent": conn.name, "item": item}, "available") or 0
		session = stokka_session()
		site = stokka_site(session)
		if available < need:
			if item != TEST_ITEM:
				print(f"WAIT  Stokka has {available} of {item}, the order needs {need}. The script only receives stock for {TEST_ITEM}; "
					"receive it in Stokka yourself or use an order made by this script.")
				print("\nRESULT: PARTIAL - everything up to shipping passed")
				sys.exit(3)
			products = session.get(API + "/products", timeout=30).json().get("products", [])
			product = next((p for p in products if p["sku"] == item), None)
			if not product:
				stop("The test item is not in Stokka yet. Run PHASE=connect first.")
			locations = session.get(f"{API}/sites/{site['id']}/locations", timeout=30).json().get("locations", [])
			wanted = os.environ.get("STOKKA_LOCATION")
			spot = next((l for l in locations if l["code"] == wanted), None) if wanted else next((l for l in locations if l["status"] == "active"), None)
			if not spot:
				stop("No active Stokka location found to receive into. Set STOKKA_LOCATION to a location code.")
			number = "TT-TEST-" + str(int(time.time()))
			quantity = max(need, 5)
			created = session.post(f"{API}/sites/{site['id']}/inbound", timeout=30,
				json={"number": number, "supplier": "Stokka connector test", "lines": [{"productId": product["id"], "quantity": quantity}]})
			if not check("Stokka inbound order for the test item", created.status_code == 201, f"HTTP {created.status_code} {created.text[:150] if created.status_code != 201 else ''}"):
				stop("Could not create the inbound order.", 1)
			inbound = session.get(f"{API}/sites/{site['id']}/inbound", timeout=30).json().get("inbound", [])
			line = next(l for o in inbound if o["id"] == created.json()["id"] for l in o["lines"])
			received = session.post(f"{API}/sites/{site['id']}/inbound/{created.json()['id']}/receive", timeout=30,
				json={"idempotencyKey": "tt-test-" + number, "lines": [{"lineId": line["id"], "locationId": spot["id"], "quantity": quantity}]})
			if not check(f"Received {quantity} test units into {spot['code']}", received.status_code == 200, f"HTTP {received.status_code} {received.text[:150] if received.status_code != 200 else ''}"):
				stop("Could not receive the stock.", 1)
			_sync_catalog(conn)
			frappe.db.commit()
			available = frappe.db.get_value("Stokka Stock Item", {"parent": conn.name, "item": item}, "available") or 0
			check("ERP sees the new stock in Stokka", available >= need, f"available {available}")
		base = f"{API}/sites/{site['id']}/orders/{order.stokka_order_id}"
		for action in ("allocate", "pick", "ship"):
			response = session.post(f"{base}/{action}", timeout=60)
			if not check(f"Stokka {action}", response.status_code == 200, f"HTTP {response.status_code} {response.text[:150] if response.status_code != 200 else ''}"):
				break
		else:
			note = None
			for _ in range(12):  # the signed webhook should queue the check; wait up to a minute
				note = frappe.db.get_value("Sales Order", so_name, "stokka_delivery_note")
				if note:
					break
				time.sleep(5)
				frappe.db.rollback()
			check("The shipment message created a Delivery Note by itself", bool(note), note or "not yet")
			if not note:
				result = check_shipment(so_name)
				frappe.db.commit()
				note = result.get("delivery_note")
				check("Checking directly finds the shipment and prepares the Delivery Note", bool(note), str(result.get("status")))
			if note:
				dn = frappe.get_doc("Delivery Note", note)
				want = {(r.item_code, float(r.qty), r.warehouse) for r in order.items}
				got = {(r.item_code, float(r.qty), r.warehouse) for r in dn.items}
				check("Item, quantity and warehouse match the order", want == got)
				auto = bool(conn.auto_submit_delivery)
				check("Delivery Note status is as configured", auto or dn.docstatus == 0, f"docstatus {dn.docstatus}, automatic submit {'on' if auto else 'off'}")
				print(f"\nNEXT: review Delivery Note {note} in TiTechERP{'' if dn.docstatus else ' and submit it to move stock'}.")
finally:
	frappe.destroy()

print("\nRESULT: " + ("ALL PASSED" if results and all(results) else "FAILURES - see FAIL lines above"))
sys.exit(0 if results and all(results) else 1)

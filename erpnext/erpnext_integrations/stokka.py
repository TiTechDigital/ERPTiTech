"""Export Sales Orders and prepare Delivery Notes from confirmed Stokka shipments."""

import hashlib
import hmac
import json
import re
import time
from collections import Counter
from decimal import Decimal

import frappe
import frappe.utils
import requests
from frappe import _
from frappe.utils import now_datetime

from erpnext.selling.doctype.sales_order.mapper import make_delivery_note

ORDER_PATH = "/integrations/titecherp/orders"
MAX_SEND_ATTEMPTS = 5


class StokkaTokenRejected(frappe.ValidationError):
	pass


TOKEN_REJECTED_NOTE = "Stokka rejected this connection's token. Pair again: Stokka Connection > Connect to Stokka Automatically."


class StokkaUnavailable(frappe.ValidationError):
	"""Stokka could not be reached or is overloaded. Safe to retry later."""


def _connection(name):
	connection = frappe.get_doc("Stokka Connection", name)
	if not connection.enabled:
		frappe.throw(_("Enable this Stokka Connection first."))
	return connection


def _order(name):
	order = frappe.get_doc("Sales Order", name, for_update=True, check_permission="write")
	if order.docstatus != 1 or order.status in {"Closed", "On Hold"} or order.skip_delivery_note:
		frappe.throw(_("Select an open, submitted Sales Order that requires delivery."))
	return order


def _order_connection(order):
	if order.stokka_connection:
		connection = _connection(order.stokka_connection)
	else:
		warehouses = {line.warehouse for line in order.items}
		if len(warehouses) != 1:
			frappe.throw(_("Each Stokka Sales Order must use one warehouse."))
		name = frappe.db.get_value(
			"Stokka Connection",
			{"company": order.company, "warehouse": next(iter(warehouses)), "enabled": 1},
			"name",
		)
		if not name:
			frappe.throw(_("Configure a Stokka Connection for the company and warehouse on this order."))
		connection = _connection(name)
	if connection.company != order.company:
		frappe.throw(_("The Stokka Connection belongs to a different company."))
	return connection


def _order_number(connection, name):
	key = f"{connection.name}\0{name}"
	return "TT-" + hashlib.sha256(key.encode()).hexdigest()[:32]


def _order_quantities(order, warehouse):
	if order.get("packed_items") or not order.items:
		frappe.throw(_("Stokka supports Sales Orders with standard stock items only."))
	quantities = Counter()
	for line in order.items:
		if (
			line.warehouse != warehouse
			or line.delivered_by_supplier
			or line.closed
			or line.delivered_qty
			or line.get("skip_delivery")
		):
			frappe.throw(_("All items must be undelivered and use the configured Stokka warehouse."))
		item = frappe.get_cached_doc("Item", line.item_code)
		if not item.is_stock_item or item.has_serial_no or item.has_batch_no:
			frappe.throw(_("Use standard stock items without serial or batch tracking for this connector."))
		quantity = Decimal(str(line.stock_qty))
		if quantity <= 0 or quantity != quantity.to_integral_value():
			frappe.throw(_("Stokka requires positive, whole quantities in stock units."))
		quantities[line.item_code] += int(quantity)
	if len(quantities) > 500 or max(quantities.values()) > 1_000_000:
		frappe.throw(_("The Sales Order exceeds Stokka's order limits."))
	return quantities


def _stokka(connection, method, path, **kwargs):
	try:
		response = requests.request(
			method,
			connection.api_url.rstrip("/") + path,
			headers={
				"Authorization": f"Bearer {connection.get_password('token')}",
				"X-TiTechERP-Connection": connection.name,
			},
			timeout=15,
			allow_redirects=False,
			**kwargs,
		)
	except requests.RequestException:
		frappe.throw(_("Could not reach Stokka. Try again."), StokkaUnavailable)
	if response.status_code >= 500 or response.status_code == 429:
		frappe.throw(_("Stokka is unavailable (HTTP {0}). It will be retried.").format(response.status_code), StokkaUnavailable)
	if response.status_code in (401, 403):
		frappe.throw(
			_("Stokka no longer accepts this connection's token (HTTP {0}). Open the Stokka Connection list and use 'Connect to Stokka Automatically' for this warehouse to pair again.").format(response.status_code),
			StokkaTokenRejected,
		)
	if not 200 <= response.status_code < 300:
		frappe.throw(_("Stokka returned HTTP {0}. Check its order and SKU setup.").format(response.status_code))
	try:
		return response.json()
	except ValueError:
		frappe.throw(_("Stokka returned an invalid response."))


@frappe.whitelist(methods=["POST"])
def send_order(sales_order: str):
	order = _order(sales_order)
	connection = _order_connection(order)
	number = _order_number(connection, order.name)
	if order.stokka_order_number:
		if order.stokka_order_number != number:
			frappe.throw(_("The Stokka order belongs to a different connection. Review the existing link."))
		return {"number": number}
	quantities = _order_quantities(order, connection.warehouse)
	customer = (order.customer_name or order.customer).strip()
	if not customer or len(customer) > 120:
		frappe.throw(_("Stokka requires a customer name of at most 120 characters."))
	data = _stokka(
		connection,
		"POST",
		ORDER_PATH,
		json={
			"number": number,
			"customer": customer,
			"lines": [{"sku": sku, "quantity": qty} for sku, qty in sorted(quantities.items())],
		},
	)
	if data.get("number") != number or not data.get("id"):
		frappe.throw(_("Stokka returned an unexpected order identifier."))
	order.db_set(
		{
			"stokka_connection": connection.name,
			"stokka_order_number": number,
			"stokka_order_id": data["id"],
			"stokka_sync_status": data["status"],
			"stokka_send_error": None,
			"stokka_send_attempts": 0,
		}
	)
	return {"number": number}


def _auto_connection(order):
	"""The connection that should send this order by itself, or None. Never raises."""
	warehouses = {line.warehouse for line in order.items}
	if len(warehouses) != 1 or None in warehouses:
		return None
	name = frappe.db.get_value(
		"Stokka Connection",
		{"company": order.company, "warehouse": next(iter(warehouses)), "enabled": 1, "auto_send": 1},
		"name",
	)
	return name


def on_sales_order_submit(doc, method=None):
	# Must never block a Sales Order from being submitted.
	try:
		if doc.skip_delivery_note or doc.stokka_order_number or not _auto_connection(doc):
			return
		_enqueue_send(doc.name, after_commit=True)
	except Exception:
		frappe.logger("stokka").warning("Could not queue automatic Stokka send for %s", doc.name)


def _enqueue_send(order, after_commit=False):
	frappe.enqueue(
		run_auto_send,
		queue="long",
		job_id="stokka-send:" + hashlib.sha256(order.encode()).hexdigest(),
		deduplicate=True,
		enqueue_after_commit=after_commit,
		order_name=order,
	)


def run_auto_send(order_name):
	frappe.set_user("Administrator")
	try:
		order = frappe.get_doc("Sales Order", order_name)
		if order.docstatus != 1 or order.stokka_order_number:
			return
		connection = _connection(_auto_connection(order) or "")
		catalog = {row.item for row in connection.stock_items}
		missing = sorted({line.item_code for line in order.items} - catalog)
		if missing:
			frappe.throw(_("Add {0} to the Stokka Connection items and sync it, then send again.").format(", ".join(missing)))
		send_order(order_name)
		frappe.db.commit()
	except StokkaUnavailable as error:
		frappe.db.rollback()
		_record_send_problem(order_name, str(error), count=False)
	except Exception as error:
		frappe.db.rollback()
		if isinstance(error, frappe.ValidationError):
			message = str(error)
		else:
			message = _("Unexpected error while sending to Stokka. See the error log.")
			frappe.log_error(title="Stokka automatic send failed")
		_record_send_problem(order_name, message, count=True)
	finally:
		frappe.clear_messages()


def _record_send_problem(order_name, message, count):
	attempts = (frappe.db.get_value("Sales Order", order_name, "stokka_send_attempts") or 0) + (1 if count else 0)
	if count and attempts >= MAX_SEND_ATTEMPTS:
		message += " " + _("Stopped retrying. Fix the problem, then use Send to Stokka.")
	frappe.db.set_value(
		"Sales Order",
		order_name,
		{"stokka_send_error": message[:500], "stokka_send_attempts": attempts},
		update_modified=False,
	)
	frappe.db.commit()


def _retry_unsent_orders(connection):
	if not connection.auto_send or not connection.auto_send_from:
		return
	candidates = frappe.get_all(
		"Sales Order",
		filters={
			"docstatus": 1,
			"status": ["not in", ["Closed", "On Hold", "Cancelled", "Completed"]],
			"company": connection.company,
			"skip_delivery_note": 0,
			"stokka_order_number": ["is", "not set"],
			"stokka_send_attempts": ["<", MAX_SEND_ATTEMPTS],
			"modified": [">=", connection.auto_send_from],
		},
		order_by="creation asc",
		limit=50,
		pluck="name",
	)
	for name in candidates:
		warehouses = set(frappe.get_all("Sales Order Item", filters={"parent": name}, pluck="warehouse"))
		if warehouses == {connection.warehouse}:
			_enqueue_send(name)


def _shipped_quantities(rows):
	result = Counter()
	for row in rows:
		sku = row.get("sku")
		qty = row.get("quantity")
		if not isinstance(sku, str) or type(qty) is not int or qty <= 0:
			frappe.throw(_("Stokka returned an invalid shipment line."))
		result[sku] += qty
	return result


@frappe.whitelist(methods=["POST"])
def check_shipment(sales_order: str):
	order = _order(sales_order)
	return _check_shipment(order, _order_connection(order))


def _check_shipment(order, connection):
	number = _order_number(connection, order.name)
	if order.stokka_order_number != number or not order.stokka_order_id:
		frappe.throw(_("Send this Sales Order to Stokka before checking shipment."))
	if order.stokka_delivery_note:
		note = frappe.get_doc("Delivery Note", order.stokka_delivery_note)
		note.check_permission("read")
		return {"status": "shipped", "delivery_note": note.name}

	data = _stokka(connection, "GET", f"{ORDER_PATH}/{number}")
	if data.get("number") != number or data.get("id") != order.stokka_order_id:
		frappe.throw(_("Stokka returned a different order. Review the connection."))
	status = data.get("status")
	if status not in {"new", "allocated", "picked", "shipped", "cancelled"}:
		frappe.throw(_("Stokka returned an unknown order status."))
	values = {"stokka_sync_status": status, "stokka_checked_at": now_datetime()}
	minutes = data.get("pickMinutes")  # older Stokka versions do not send it
	if isinstance(minutes, int | float) and not isinstance(minutes, bool) and 0 < minutes <= 240:
		values["stokka_pick_minutes"] = minutes
	order.db_set(values, update_modified=False)
	if status != "shipped":
		return {"status": status}

	quantities = _order_quantities(order, connection.warehouse)
	if _shipped_quantities(data.get("shippedLines") or []) != quantities:
		frappe.throw(_("Shipped quantities differ from the Sales Order. Review before creating a Delivery Note."))
	if frappe.db.exists("Delivery Note Item", {"against_sales_order": order.name, "docstatus": ["<", 2]}):
		frappe.throw(_("A Delivery Note already exists for this order. Review it before importing the shipment."))

	note = make_delivery_note(order.name)
	expected = {line.name: (line.item_code, float(line.qty), line.warehouse) for line in order.items}
	mapped = {line.so_detail: (line.item_code, float(line.qty), line.warehouse) for line in note.items}
	if len(note.items) != len(expected) or mapped != expected:
		frappe.throw(_("The Delivery Note does not match the shipped order. Review it manually."))
	note.remarks = _("Confirmed shipment from Stokka order {0}.").format(number)
	note.insert()
	order.db_set("stokka_delivery_note", note.name)
	result = {"status": "shipped", "delivery_note": note.name}
	if connection.auto_submit_delivery:
		problem = _auto_submit(connection, note)
		result["auto_submitted"] = not problem
		if problem:
			result["review"] = problem
			order.db_set("stokka_sync_status", ("Draft needs review: " + problem)[:140], update_modified=False)
	return result


def _auto_submit_blocker(connection, note):
	"""Why this Delivery Note must stay a draft, or None when it is clean to submit."""
	limit = frappe.utils.flt(connection.auto_submit_max_amount)
	if limit and frappe.utils.flt(note.base_grand_total) > limit:
		return _("The value is above the automatic limit.")
	for line in note.items:
		available = frappe.db.get_value("Bin", {"item_code": line.item_code, "warehouse": line.warehouse}, "actual_qty") or 0
		if available < line.stock_qty:
			return _("Not enough stock in the ERP for {0}.").format(line.item_code)
	return None


def _auto_submit(connection, note):
	problem = _auto_submit_blocker(connection, note)
	if problem:
		return problem
	frappe.db.savepoint("stokka_auto_submit")
	try:
		note.submit()
	except Exception:
		frappe.db.rollback(save_point="stokka_auto_submit")
		frappe.clear_messages()
		return _("The ERP refused to submit it. Review the draft.")
	note.add_comment("Info", _("Submitted automatically after Stokka confirmed an exact shipment."))
	return None


@frappe.whitelist(allow_guest=True, methods=["POST"])
def shipment_webhook():
	body = frappe.request.get_data()
	timestamp = frappe.request.headers.get("X-Stokka-Timestamp", "")
	signature = frappe.request.headers.get("X-Stokka-Signature", "")
	if (
		len(body) > 16_384
		or not re.fullmatch(r"[0-9]{10}", timestamp)
		or abs(time.time() - int(timestamp)) > 300
		or not re.fullmatch(r"sha256=[a-f0-9]{64}", signature)
	):
		frappe.throw(_("Invalid Stokka shipment signature."), frappe.PermissionError)
	try:
		event = json.loads(body)
		connection_id = str(event["connectionId"])
		number = str(event["order"])
		order_id = str(event["orderId"])
	except (ValueError, KeyError, TypeError):
		frappe.throw(_("Invalid Stokka shipment event."))
	if not re.fullmatch(r"[0-9a-f-]{36}", connection_id) or not re.fullmatch(r"TT-[a-f0-9]{32}", number):
		frappe.throw(_("Invalid Stokka shipment event."))
	secret = None
	if frappe.db.get_value("Stokka Connection", connection_id, "enabled"):
		connection = frappe.get_doc("Stokka Connection", connection_id)
		secret = connection.get_password("webhook_secret", raise_exception=False)
	expected = hmac.new((secret or "").encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
	if not secret or not hmac.compare_digest(signature, "sha256=" + expected):
		frappe.throw(_("Invalid Stokka shipment signature."), frappe.PermissionError)
	kind = event.get("event")
	if kind not in ("order.shipped", "order.returned"):
		frappe.throw(_("Unsupported Stokka event."))
	order = frappe.db.get_value(
		"Sales Order",
		{
			"stokka_connection": connection_id,
			"stokka_order_number": number,
			"stokka_order_id": order_id,
			"docstatus": 1,
		},
		"name",
	)
	if not order:
		frappe.throw(_("The Stokka order has not been linked to a submitted Sales Order."))
	if kind == "order.returned":
		returned = _validated_return(event)
		frappe.enqueue(
			run_return_import, queue="long", job_id="stokka-return:" + hashlib.sha256(returned["return_id"].encode()).hexdigest(),
			deduplicate=True, order_name=order, **returned,
		)
		return {"queued": True}
	_enqueue_shipment(order)
	return {"queued": True}


def _enqueue_shipment(order):
	frappe.enqueue(
		run_shipment_check,
		queue="long",
		job_id="stokka-shipment:" + hashlib.sha256(order.encode()).hexdigest(),
		deduplicate=True,
		order_name=order,
	)


def run_shipment_check(order_name):
	# Signed events enter as Guest. The worker only checks an existing order and fetches shipment data
	# independently from the authenticated Stokka API before creating a draft.
	frappe.set_user("Administrator")
	try:
		order = _order(order_name)
		_check_shipment(order, _order_connection(order))
	except Exception:
		frappe.db.rollback()
		frappe.db.set_value(
			"Sales Order", order_name,
			{"stokka_sync_status": "Review required. Check Stokka Shipment for details.", "stokka_checked_at": now_datetime()},
			update_modified=False,
		)
		frappe.logger("stokka").warning("Shipment check needs review for %s", order_name)


@frappe.whitelist(methods=["POST"])
def sync_catalog(connection: str):
	doc = frappe.get_doc("Stokka Connection", connection, for_update=True, check_permission="write")
	if not doc.enabled:
		frappe.throw(_("Enable this Stokka Connection first."))
	return _sync_catalog(doc)


def _sync_catalog(connection):
	items = {row.item: row for row in connection.stock_items}
	payload = []
	for name in sorted(items):
		item = frappe.get_cached_doc("Item", name)
		if item.disabled or not item.is_stock_item or item.has_serial_no or item.has_batch_no:
			frappe.throw(_("Use active stock items without serial or batch tracking in the Stokka catalog."))
		payload.append({"sku": name, "name": item.item_name, "uom": item.stock_uom})
	for start in range(0, len(payload), 100):
		batch = payload[start : start + 100]
		result = _stokka(connection, "POST", "/integrations/titecherp/catalog", json={"items": batch})
		stock = result.get("stock") or []
		if len(stock) != len(batch) or {row["sku"]: row["uom"] for row in stock} != {
			row["sku"]: row["uom"] for row in batch
		}:
			frappe.throw(_("Stokka did not return stock for the requested SKUs and units."))
		for row in stock:
			values = {key: row.get(field) for key, field in (
				("on_hand", "onHand"), ("reserved", "reserved"), ("available", "available"),
			)}
			if any(type(value) is not int or value < 0 for value in values.values()):
				frappe.throw(_("Stokka returned an invalid stock level."))
			frappe.db.set_value("Stokka Stock Item", items[row["sku"]].name, values, update_modified=False)
	connection.db_set({"last_sync": now_datetime(), "last_error": None}, update_modified=False)
	return {"synced": len(payload)}


def _notify_system_managers(connection_name, subject):
	for user in frappe.get_all("Has Role", filters={"role": "System Manager", "parenttype": "User"}, pluck="parent"):
		if user in ("Administrator", "Guest") or not frappe.db.get_value("User", user, "enabled"):
			continue
		frappe.get_doc({
			"doctype": "Notification Log", "for_user": user, "type": "Alert", "subject": subject[:140],
			"document_type": "Stokka Connection", "document_name": connection_name,
		}).insert(ignore_permissions=True)


def _report_rejected_token(connection_name):
	"""Say so on the connection and tell the System Managers once, instead of failing silently at every sync."""
	already = frappe.db.get_value("Stokka Connection", connection_name, "last_error") == TOKEN_REJECTED_NOTE
	frappe.db.set_value("Stokka Connection", connection_name, "last_error", TOKEN_REJECTED_NOTE, update_modified=False)
	if not already:
		_notify_system_managers(
			connection_name,
			_("Stokka stopped accepting the connection for {0}. Pair it again.").format(
				frappe.db.get_value("Stokka Connection", connection_name, "warehouse") or connection_name),
		)
	frappe.db.commit()
	frappe.logger("stokka").warning("Stokka rejected the token of %s", connection_name)


def run_catalog_sync(connection_name):
	doc = frappe.get_doc("Stokka Connection", connection_name, for_update=True)
	if not doc.enabled:
		return
	try:
		_sync_catalog(doc)
	except StokkaTokenRejected:
		frappe.db.rollback()
		_report_rejected_token(connection_name)
	except Exception:
		frappe.db.rollback()
		frappe.db.set_value(
			"Stokka Connection", connection_name, "last_error", "Sync failed. Use Sync Items and Stock for details.",
			update_modified=False,
		)
		frappe.logger("stokka").warning("Catalog sync needs review for %s", connection_name)


def enqueue_recovery():
	"""Runs every 15 minutes. Unsent orders and receipts are retried every time; the stock refresh and the check for missed
	shipment messages run once an hour, so an idle ERP does not keep Stokka's database awake around the clock."""
	hourly = now_datetime().minute < 15
	for connection in frappe.get_all("Stokka Connection", filters={"enabled": 1}, pluck="name"):
		if hourly:
			frappe.enqueue(
				run_catalog_sync, queue="long", job_id=f"stokka-catalog:{connection}",
				deduplicate=True, connection_name=connection,
			)
		try:
			_retry_unsent_orders(frappe.get_doc("Stokka Connection", connection))
		except Exception:
			frappe.log_error(title="Stokka automatic send retry failed")
		try:
			_retry_unsent_receipts(frappe.get_doc("Stokka Connection", connection))
		except Exception:
			frappe.log_error(title="Stokka goods-in retry failed")
		if not hourly:
			continue
		orders = frappe.get_all(
			"Sales Order",
			filters={
				"docstatus": 1,
				"status": ["not in", ["Closed", "On Hold"]],
				"stokka_connection": connection,
				"stokka_delivery_note": ["is", "not set"],
				"stokka_sync_status": ["!=", "cancelled"],
			},
			order_by="stokka_checked_at asc, creation asc",
			limit=50,
			pluck="name",
		)
		for order in orders:
			_enqueue_shipment(order)


# ---------------------------------------------------------------------------------------------------
# One-click pairing. The browser goes ERP -> Stokka (approve) -> ERP with a one-time code; the ERP
# server then redeems the code directly with Stokka. The token and signing secret never reach the
# browser. See docs/stokka-pairing.md for the contract Stokka implements.
# ---------------------------------------------------------------------------------------------------

PAIR_REDEEM_PATH = "/integrations/titecherp/pair/redeem"
PAIR_STATE_TTL = 600


def _https_origin(url, label):
	from urllib.parse import urlsplit

	parts = urlsplit(url or "")
	if parts.scheme != "https" or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
		frappe.throw(_("{0} must be an https address without credentials, query or fragment.").format(label))
	return f"https://{parts.netloc}"


@frappe.whitelist(methods=["POST"])
def start_pairing(api_url: str, company: str, warehouse: str, erp_url: str):
	import secrets
	from urllib.parse import urlencode

	frappe.only_for("System Manager")
	api_url = api_url.strip().rstrip("/")
	web = _https_origin(api_url, _("Stokka API URL"))
	erp = _https_origin(erp_url, _("This site's address"))
	row = frappe.db.get_value("Warehouse", warehouse, ["company", "is_group"], as_dict=True)
	if not row or row.company != company or row.is_group:
		frappe.throw(_("Select a leaf warehouse that belongs to this company."))
	# Stokka keeps one connection per (Stokka warehouse, ERP name). Naming the ERP warehouse in it gives every ERP warehouse its own
	# connection, so pairing one can never replace another's token. A warehouse that already has a connection keeps the name it was
	# paired under (older connections have none), so pairing it again renews that same connection.
	existing = frappe.db.get_value("Stokka Connection", {"company": company, "warehouse": warehouse}, ["name", "pairing_label"], as_dict=True)
	label = (existing.pairing_label or "") if existing else warehouse
	state = secrets.token_urlsafe(32)
	frappe.cache.set_value(
		"stokka_pairing:" + state,
		{"user": frappe.session.user, "api_url": api_url, "company": company, "warehouse": warehouse, "erp": erp, "label": label},
		expires_in_sec=PAIR_STATE_TTL,
	)
	query = urlencode(
		{
			"state": state,
			**({"label": label} if label else {}),
			"return": erp + "/api/method/erpnext.erpnext_integrations.stokka.finish_pairing",
			"callback": erp + "/api/method/erpnext.erpnext_integrations.stokka.shipment_webhook",
		}
	)
	return {"url": f"{web}/connect/titecherp?{query}"}


@frappe.whitelist(methods=["GET"])
def finish_pairing(code: str = "", state: str = ""):
	frappe.only_for("System Manager")
	key = "stokka_pairing:" + state
	pending = frappe.cache.get_value(key)
	frappe.cache.delete_value(key)  # a state can be used once
	if not pending or pending.get("user") != frappe.session.user or not re.fullmatch(r"[A-Za-z0-9_-]{16,200}", code):
		frappe.throw(_("This connection attempt expired or is invalid. Start again from the Stokka Connection page."))
	try:
		response = requests.post(
			pending["api_url"] + PAIR_REDEEM_PATH,
			json={"code": code, "callback_origin": pending["erp"]},
			timeout=15,
			allow_redirects=False,
		)
	except requests.RequestException:
		frappe.throw(_("Could not reach Stokka. Start again."))
	if response.status_code != 200:
		frappe.throw(_("Stokka refused the connection code (HTTP {0}). Start again.").format(response.status_code))
	try:
		data = response.json()
		connection_id = str(data["connectionId"])
		token = str(data["token"])
		secret = str(data["webhookSecret"])
	except (ValueError, KeyError, TypeError):
		frappe.throw(_("Stokka returned an invalid pairing response."))
	if not token or not secret:
		frappe.throw(_("Stokka returned an invalid pairing response."))

	if frappe.db.exists("Stokka Connection", connection_id):
		doc = frappe.get_doc("Stokka Connection", connection_id)
		if doc.company != pending["company"] or doc.warehouse != pending["warehouse"]:
			# Stokka has already replaced this connection's token, so the new one must be kept or the connection would
			# be left with a dead token. Keep the connection where it is and say so.
			doc.api_url = pending["api_url"]
			doc.token = token
			doc.webhook_secret = secret
			doc.last_error = _("Paired again from warehouse {0}. This connection stays on {1}.").format(pending["warehouse"], doc.warehouse)[:140]
			doc.save()
			frappe.local.response["type"] = "redirect"
			frappe.local.response["location"] = f"/desk/stokka-connection/{doc.name}"
			return
	else:
		taken = frappe.db.get_value("Stokka Connection", {"warehouse": pending["warehouse"]}, "name")
		if taken:
			frappe.throw(_("Stokka Connection {0} already uses this warehouse. Delete or disable it, then connect again.").format(taken))
		doc = frappe.new_doc("Stokka Connection")
		doc.connection_id = connection_id
		doc.company = pending["company"]
		doc.warehouse = pending["warehouse"]
		doc.pairing_label = pending.get("label") or ""
	doc.api_url = pending["api_url"]
	doc.token = token
	doc.webhook_secret = secret
	doc.enabled = 1
	doc.save()
	frappe.local.response["type"] = "redirect"
	frappe.local.response["location"] = f"/desk/stokka-connection/{doc.name}"


# ---------------------------------------------------------------------------------------------------
# Goods in. A submitted Purchase Receipt is sent to Stokka as one received inbound order, so both systems
# agree on stock. Same pattern as orders: never blocks the document, retried by the recovery job.
# ---------------------------------------------------------------------------------------------------

RECEIPT_PATH = "/integrations/titecherp/receipts"


def _receipt_number(connection, name):
	return "TR-" + hashlib.sha256(f"{connection.name}\0{name}".encode()).hexdigest()[:32]


def _receipt_connection(receipt):
	"""The connection that should receive this Purchase Receipt by itself, or None. Never raises."""
	for warehouse in sorted({line.warehouse for line in receipt.items if line.warehouse}):
		name = frappe.db.get_value(
			"Stokka Connection", {"company": receipt.company, "warehouse": warehouse, "enabled": 1, "auto_receive": 1}, "name"
		)
		if name:
			return name
	return None


def _receipt_lines(receipt, connection):
	totals = {}
	for line in receipt.items:
		if line.warehouse != connection.warehouse:
			continue
		qty = frappe.utils.flt(line.stock_qty)
		if qty != int(qty) or qty <= 0:
			frappe.throw(_("Stokka receives whole units only. Check the quantity of {0}.").format(line.item_code))
		totals[line.item_code] = totals.get(line.item_code, 0) + int(qty)
	if not totals:
		frappe.throw(_("This receipt has no goods for the Stokka warehouse."))
	missing = sorted(set(totals) - {row.item for row in connection.stock_items})
	if missing:
		frappe.throw(_("Add {0} to the Stokka Connection items and sync it, then send again.").format(", ".join(missing)))
	return [{"sku": item, "quantity": qty} for item, qty in sorted(totals.items())]  # the SKU in Stokka is the item code


def _send_receipt(receipt, connection):
	number = _receipt_number(connection, receipt.name)
	data = _stokka(
		connection, "POST", RECEIPT_PATH,
		json={"number": number, "supplier": (receipt.supplier or "")[:120], "poNumber": receipt.name[:40], "lines": _receipt_lines(receipt, connection)},
	)
	if data.get("number") != number or data.get("status") != "received":
		frappe.throw(_("Stokka returned an unexpected answer for the receipt."))
	receipt.db_set(
		{"stokka_receipt_number": number, "stokka_receipt_error": None, "stokka_receipt_attempts": 0}, update_modified=False
	)
	return {"number": number}


@frappe.whitelist(methods=["POST"])
def send_receipt(purchase_receipt: str):
	receipt = frappe.get_doc("Purchase Receipt", purchase_receipt, for_update=True, check_permission="write")
	if receipt.docstatus != 1 or receipt.is_return:
		frappe.throw(_("Select a submitted Purchase Receipt that is not a return."))
	if receipt.stokka_receipt_number:
		return {"number": receipt.stokka_receipt_number}
	name = _receipt_connection(receipt) or frappe.db.get_value(
		"Stokka Connection", {"company": receipt.company, "warehouse": ["in", [line.warehouse for line in receipt.items]], "enabled": 1}, "name"
	)
	if not name:
		frappe.throw(_("Configure a Stokka Connection for the company and warehouse on this receipt."))
	return _send_receipt(receipt, _connection(name))


def on_purchase_receipt_submit(doc, method=None):
	# Must never block a Purchase Receipt from being submitted.
	try:
		if doc.is_return or doc.stokka_receipt_number or not _receipt_connection(doc):
			return
		frappe.enqueue(
			run_auto_receipt, queue="long", job_id="stokka-receipt:" + hashlib.sha256(doc.name.encode()).hexdigest(),
			deduplicate=True, enqueue_after_commit=True, receipt_name=doc.name,
		)
	except Exception:
		frappe.logger("stokka").warning("Could not queue the Stokka goods-in for %s", doc.name)


def on_purchase_receipt_cancel(doc, method=None):
	if doc.stokka_receipt_number:
		frappe.throw(_(
			"These goods are already received in Stokka ({0}). Cancelling here would leave the two stock levels different. "
			"Correct the stock in Stokka first, then ask your administrator."
		).format(doc.stokka_receipt_number))


def run_auto_receipt(receipt_name):
	frappe.set_user("Administrator")
	try:
		receipt = frappe.get_doc("Purchase Receipt", receipt_name)
		if receipt.docstatus != 1 or receipt.stokka_receipt_number:
			return
		_send_receipt(receipt, _connection(_receipt_connection(receipt) or ""))
		frappe.db.commit()
	except StokkaUnavailable as error:
		frappe.db.rollback()
		_record_receipt_problem(receipt_name, str(error), count=False)
	except Exception as error:
		frappe.db.rollback()
		if isinstance(error, frappe.ValidationError):
			message = str(error)
		else:
			message = _("Unexpected error while sending to Stokka. See the error log.")
			frappe.log_error(title="Stokka goods-in failed")
		_record_receipt_problem(receipt_name, message, count=True)
	finally:
		frappe.clear_messages()


def _record_receipt_problem(name, message, count):
	attempts = (frappe.db.get_value("Purchase Receipt", name, "stokka_receipt_attempts") or 0) + (1 if count else 0)
	if count and attempts >= MAX_SEND_ATTEMPTS:
		message += " " + _("Stopped retrying. Fix the problem, then use Send Receipt to Stokka.")
	frappe.db.set_value(
		"Purchase Receipt", name, {"stokka_receipt_error": message[:500], "stokka_receipt_attempts": attempts}, update_modified=False
	)
	frappe.db.commit()


def _retry_unsent_receipts(connection):
	if not connection.auto_receive or not connection.auto_receive_from:
		return
	for name in frappe.get_all(
		"Purchase Receipt",
		filters={
			"docstatus": 1, "is_return": 0, "company": connection.company, "stokka_receipt_number": ["is", "not set"],
			"stokka_receipt_attempts": ["<", MAX_SEND_ATTEMPTS], "modified": [">=", connection.auto_receive_from],
		},
		order_by="creation asc", limit=50, pluck="name",
	):
		if connection.warehouse in set(frappe.get_all("Purchase Receipt Item", filters={"parent": name}, pluck="warehouse")):
			frappe.enqueue(
				run_auto_receipt, queue="long", job_id="stokka-receipt:" + hashlib.sha256(name.encode()).hexdigest(),
				deduplicate=True, receipt_name=name,
			)


# ---------------------------------------------------------------------------------------------------
# Nightly stock comparison. ERP stock should equal Stokka stock, after allowing for the two things that are
# legitimately in transit: shipments Stokka has made whose Delivery Note is still a draft, and receipts not sent yet.
# ---------------------------------------------------------------------------------------------------


def _stock_differences(connection):
	pending_out = {}
	for row in frappe.db.sql(
		"""select dni.item_code, sum(dni.stock_qty) from `tabDelivery Note Item` dni join `tabDelivery Note` dn on dn.name = dni.parent
		join `tabSales Order` so on so.name = dni.against_sales_order
		where dn.docstatus = 0 and dn.is_return = 0 and dni.warehouse = %s and so.stokka_connection = %s group by dni.item_code""",
		(connection.warehouse, connection.name),
	):
		pending_out[row[0]] = frappe.utils.flt(row[1])
	unsent_in = {}
	if connection.auto_receive and connection.auto_receive_from:
		for row in frappe.db.sql(
			"""select pri.item_code, sum(pri.stock_qty) from `tabPurchase Receipt Item` pri join `tabPurchase Receipt` pr on pr.name = pri.parent
			where pr.docstatus = 1 and pr.is_return = 0 and ifnull(pr.stokka_receipt_number, '') = '' and pri.warehouse = %s
			and pr.modified >= %s group by pri.item_code""",
			(connection.warehouse, connection.auto_receive_from),
		):
			unsent_in[row[0]] = frappe.utils.flt(row[1])
	found = []
	for row in connection.stock_items:
		erp = frappe.utils.flt(frappe.db.get_value("Bin", {"item_code": row.item, "warehouse": connection.warehouse}, "actual_qty"))
		expected = erp - pending_out.get(row.item, 0) - unsent_in.get(row.item, 0)
		difference = frappe.utils.flt(row.on_hand) - expected
		if abs(difference) > 0.0001:
			found.append(f"{row.item}: ERP {erp:g}, Stokka {frappe.utils.flt(row.on_hand):g} (difference {difference:+g})")
	return found


def run_stock_check(connection_name):
	frappe.set_user("Administrator")
	try:
		connection = frappe.get_doc("Stokka Connection", connection_name)
		if not connection.enabled or not connection.stock_items:
			return None
		_sync_catalog(connection)  # fresh Stokka numbers first
		connection.reload()
		found = _stock_differences(connection)
		text = "\n".join(found)
		changed = text != (connection.stock_mismatch or "")
		frappe.db.set_value(
			"Stokka Connection", connection_name, {"stock_mismatch": text[:5000] or None, "stock_checked_at": now_datetime()}, update_modified=False
		)
		if found and changed:
			_notify_system_managers(
				connection_name,
				_("Stock differs between the ERP and Stokka for {0} item(s) in {1}. Open the connection to see which.").format(len(found), connection.warehouse),
			)
		frappe.db.commit()
		return found
	except StokkaTokenRejected:
		frappe.db.rollback()
		_report_rejected_token(connection_name)
	except Exception:
		frappe.db.rollback()
		frappe.log_error(title="Stokka stock comparison failed")
	finally:
		frappe.clear_messages()


@frappe.whitelist(methods=["POST"])
def check_stock(connection: str):
	frappe.has_permission("Stokka Connection", "write", connection, throw=True)
	found = run_stock_check(_connection(connection).name)
	return {"differences": found or []}


def enqueue_stock_check():
	for name in frappe.get_all("Stokka Connection", filters={"enabled": 1}, pluck="name"):
		frappe.enqueue(
			run_stock_check, queue="long", job_id=f"stokka-stock-check:{name}", deduplicate=True, connection_name=name
		)


# ---------------------------------------------------------------------------------------------------
# Returns. The goods arrive at the warehouse, where Stokka books them and reports them. The ERP then creates a
# DRAFT return Delivery Note against the original one; when a person submits it, a draft Credit Note follows
# if the original delivery had been invoiced. Each Stokka return creates exactly one note.
# ---------------------------------------------------------------------------------------------------


def _validated_return(event):
	try:
		returned = {
			"return_id": str(event["returnId"]), "sku": str(event["sku"]), "quantity": event["quantity"],
			"disposition": str(event["disposition"]),
		}
	except (KeyError, TypeError):
		frappe.throw(_("Invalid Stokka return event."))
	if (
		not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", returned["return_id"])
		or not 0 < len(returned["sku"]) <= 140
		or type(returned["quantity"]) is not int
		or not 0 < returned["quantity"] <= 1_000_000
		or returned["disposition"] not in {"restock", "damaged", "quarantine"}
	):
		frappe.throw(_("Invalid Stokka return event."))
	return returned


def run_return_import(order_name, return_id, sku, quantity, disposition):
	frappe.set_user("Administrator")
	try:
		_import_return(order_name, return_id, sku, quantity, disposition)
		frappe.db.commit()
	except Exception as error:
		frappe.db.rollback()
		message = str(error) if isinstance(error, frappe.ValidationError) else _("Unexpected error while importing the return. See the error log.")
		if not isinstance(error, frappe.ValidationError):
			frappe.log_error(title="Stokka return import failed")
		frappe.db.set_value("Sales Order", order_name, "stokka_sync_status", (_("Return needs review: ") + message)[:140], update_modified=False)
		frappe.db.commit()
	finally:
		frappe.clear_messages()


def _import_return(order_name, return_id, sku, quantity, disposition):
	from erpnext.controllers.sales_and_purchase_return import make_return_doc

	if frappe.db.exists("Delivery Note", {"stokka_return_id": return_id}):
		return  # already imported
	order = frappe.get_doc("Sales Order", order_name)
	connection = frappe.get_doc("Stokka Connection", order.stokka_connection)
	item_code = sku if sku in {row.item for row in connection.stock_items} else None  # the SKU in Stokka is the item code
	if not item_code or not order.stokka_delivery_note:
		frappe.throw(_("The return does not match a delivered item of this order."))
	original = frappe.get_doc("Delivery Note", order.stokka_delivery_note)
	if original.docstatus != 1:
		frappe.throw(_("Submit the Delivery Note {0} first, then ask Stokka to report the return again.").format(original.name))
	note = make_return_doc("Delivery Note", original.name)
	lines = [row for row in note.items if row.item_code == item_code]
	if not lines:
		frappe.throw(_("The return does not match a delivered item of this order."))
	sent = sum(frappe.utils.flt(row.qty) for row in original.items if row.item_code == item_code)
	back = -sum(frappe.utils.flt(row.qty) for row in frappe.get_all(
		"Delivery Note Item", filters={"item_code": item_code, "docstatus": ["<", 2], "parent": ["in", frappe.get_all(
			"Delivery Note", filters={"return_against": original.name, "docstatus": ["<", 2]}, pluck="name") or [""]]},
		fields=["qty"]))
	if quantity > sent + back:
		frappe.throw(_("More was returned than was delivered for {0}.").format(item_code))
	row = lines[0]
	row.qty = -quantity
	note.items = [row]
	for idx, line in enumerate(note.items, 1):
		line.idx = idx
	note.stokka_return_id = return_id
	note.remarks = _("Return reported by Stokka for order {0}: {1} x {2}, disposition {3}.").format(order.name, quantity, item_code, disposition)
	note.insert()


def on_delivery_note_submit(doc, method=None):
	"""A submitted return that came from Stokka gets a draft Credit Note, if the original delivery was invoiced. Never blocks."""
	try:
		if not (doc.is_return and doc.stokka_return_id and doc.return_against):
			return
		if not frappe.db.exists("Sales Invoice Item", {"delivery_note": doc.return_against, "docstatus": 1}):
			return
		from erpnext.stock.doctype.delivery_note.mapper import make_sales_invoice

		credit = make_sales_invoice(doc.name)
		original = frappe.db.get_value("Sales Invoice Item", {"delivery_note": doc.return_against, "docstatus": 1}, "parent")
		if original:
			source = frappe.get_doc("Sales Invoice", original)
			credit.return_against = original  # a credit note belongs to the invoice it reduces
			if not credit.get("taxes"):
				for t in source.get("taxes"):
					credit.append("taxes", {k: t.get(k) for k in ("charge_type", "account_head", "description", "rate", "row_id", "cost_center", "included_in_print_rate") if t.get(k) not in (None, "")})
			first = (source.get("payment_schedule") or [None])[0]
			if first:
				for row in credit.get("payment_schedule") or []:
					row.mode_of_payment = first.get("mode_of_payment")
					if first.get("mode_of_payment_code"):
						row.mode_of_payment_code = first.get("mode_of_payment_code")
		credit.insert()
		doc.add_comment("Info", _("Draft Credit Note {0} created. Review it, then submit.").format(credit.name))
	except Exception:
		frappe.log_error(title="Stokka: draft Credit Note failed for " + doc.name)
		frappe.logger("stokka").warning("Could not create a draft Credit Note for %s", doc.name)

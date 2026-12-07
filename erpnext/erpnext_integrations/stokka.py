"""Export Sales Orders and prepare Delivery Notes from confirmed Stokka shipments."""

import hashlib
import hmac
import json
import re
import time
from collections import Counter
from decimal import Decimal

import frappe
import requests
from frappe import _
from frappe.utils import now_datetime

from erpnext.selling.doctype.sales_order.mapper import make_delivery_note

ORDER_PATH = "/integrations/titecherp/orders"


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
		frappe.throw(_("Could not reach Stokka. Try again."))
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
		}
	)
	return {"number": number}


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
	order.db_set({"stokka_sync_status": status, "stokka_checked_at": now_datetime()}, update_modified=False)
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
	return {"status": "shipped", "delivery_note": note.name}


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
	if event.get("event") != "order.shipped":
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


def run_catalog_sync(connection_name):
	doc = frappe.get_doc("Stokka Connection", connection_name, for_update=True)
	if not doc.enabled:
		return
	try:
		_sync_catalog(doc)
	except Exception:
		frappe.db.rollback()
		frappe.db.set_value(
			"Stokka Connection", connection_name, "last_error", "Sync failed. Use Sync Items and Stock for details.",
			update_modified=False,
		)
		frappe.logger("stokka").warning("Catalog sync needs review for %s", connection_name)


def enqueue_recovery():
	for connection in frappe.get_all("Stokka Connection", filters={"enabled": 1}, pluck="name"):
		frappe.enqueue(
			run_catalog_sync, queue="long", job_id=f"stokka-catalog:{connection}",
			deduplicate=True, connection_name=connection,
		)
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

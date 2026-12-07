"""Export Sales Orders and prepare Delivery Notes from confirmed Stokka shipments."""

import hashlib
from collections import Counter
from decimal import Decimal
from urllib.parse import urlsplit

import frappe
import requests
from frappe import _

from erpnext.selling.doctype.sales_order.mapper import make_delivery_note

ORDER_PATH = "/integrations/titecherp/orders"


def _config():
	config = frappe.conf.get("stokka_wms") or {}
	if not all(config.get(key) for key in ("url", "token", "company", "warehouse", "order_namespace")):
		frappe.throw(_("Configure Stokka WMS for this site first."))
	url = urlsplit(config["url"])
	local_http = url.scheme == "http" and url.hostname in ("localhost", "127.0.0.1", "::1")
	if (
		(url.scheme != "https" and not local_http)
		or not url.hostname
		or url.username
		or url.password
		or url.query
		or url.fragment
	):
		frappe.throw(_("The Stokka API URL must use HTTPS."))
	return config


def _order(name, config):
	order = frappe.get_doc("Sales Order", name, for_update=True, check_permission="write")
	if order.company != config["company"]:
		frappe.throw(_("This company is not configured for Stokka WMS."))
	if order.docstatus != 1 or order.status in {"Closed", "On Hold"} or order.skip_delivery_note:
		frappe.throw(_("Select an open, submitted Sales Order that requires delivery."))
	return order


def _order_number(config, name):
	key = f"{config['order_namespace']}\0{name}"
	return "TT-" + hashlib.sha256(key.encode()).hexdigest()[:32]


def _order_quantities(order, warehouse):
	if order.get("packed_items") or not order.items:
		frappe.throw(_("Stokka supports Sales Orders with standard stock items only."))
	quantities = Counter()
	for line in order.items:
		if (
			line.warehouse != warehouse or line.delivered_by_supplier or line.closed
			or line.delivered_qty or line.get("skip_delivery")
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


def _stokka(config, method, path, **kwargs):
	try:
		response = requests.request(
			method,
			config["url"].rstrip("/") + path,
			headers={"Authorization": f"Bearer {config['token']}"},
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
	config = _config()
	order = _order(sales_order, config)
	number = _order_number(config, order.name)
	if order.stokka_order_number:
		if order.stokka_order_number != number:
			frappe.throw(_("The configured Stokka order namespace changed. Review the existing link."))
		return {"number": number}
	quantities = _order_quantities(order, config["warehouse"])
	customer = (order.customer_name or order.customer).strip()
	if not customer or len(customer) > 120:
		frappe.throw(_("Stokka requires a customer name of at most 120 characters."))
	data = _stokka(
		config,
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
	order.db_set({"stokka_order_number": number, "stokka_order_id": data["id"]})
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
	config = _config()
	order = _order(sales_order, config)
	number = _order_number(config, order.name)
	if order.stokka_order_number != number or not order.stokka_order_id:
		frappe.throw(_("Send this Sales Order to Stokka before checking shipment."))
	if order.stokka_delivery_note:
		note = frappe.get_doc("Delivery Note", order.stokka_delivery_note)
		note.check_permission("read")
		return {"status": "shipped", "delivery_note": note.name}

	data = _stokka(config, "GET", f"{ORDER_PATH}/{number}")
	if data.get("number") != number or data.get("id") != order.stokka_order_id:
		frappe.throw(_("Stokka returned a different order. Review the connection."))
	status = data.get("status")
	if status not in {"new", "allocated", "picked", "shipped", "cancelled"}:
		frappe.throw(_("Stokka returned an unknown order status."))
	if status != "shipped":
		return {"status": status}

	quantities = _order_quantities(order, config["warehouse"])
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

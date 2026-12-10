"""Colla Frappe: riceve i webhook del negozio, crea gli ordini di vendita, legge la giacenza condivisa.

NON ESEGUITO in un sito Frappe (qui non c'e' Frappe): la logica sta in availability/webshop/pos ed e'
coperta da test; queste funzioni vanno provate su un sito reale prima dell'uso.

Scelte per non aggiungere tabelle:
  * idempotenza: l'ordine di vendita porta `po_no = "<canale>:<id ordine negozio>"` e si cerca per quello;
  * giacenza condivisa = il MINORE tra giacenza Stokka e giacenza ERP (Bin), meno le quantita' degli
    ordini di vendita aperti non ancora consegnati. La vendita di cassa riduce subito il Bin, quindi il
    minore la tiene conto anche se Stokka non la conosce ancora;
  * segreti dei negozi in site_config: {"titech_webshops": {"woocommerce": {"secret": "...",
    "company": "...", "warehouse": "...", "customer_group": "..."}}}
"""
import frappe
from frappe import _
from frappe.utils import flt, nowdate

from erpnext.erpnext_integrations.omnichannel import webshop
from erpnext.erpnext_integrations.omnichannel.availability import Rules, StockLedger

SIGNATURE_HEADERS = {"woocommerce": "X-WC-Webhook-Signature", "shopify": "X-Shopify-Hmac-Sha256"}


def _config(channel):
	cfg = (frappe.conf.get("titech_webshops") or {}).get(channel)
	if not cfg or not cfg.get("secret") or not cfg.get("company") or not cfg.get("warehouse"):
		frappe.throw(_("Web shop {0} is not configured").format(channel), frappe.PermissionError)
	return cfg


def build_ledger(company, warehouse, rules=None):
	"""Giacenza condivisa dal database (vedi docstring del modulo)."""
	ledger = StockLedger(rules or Rules())
	snapshot = {}
	connection = frappe.db.get_value("Stokka Connection", {"company": company, "warehouse": warehouse, "enabled": 1}, "name")
	stokka = {}
	if connection:
		for row in frappe.get_doc("Stokka Connection", connection).stock_items:
			stokka[row.item] = flt(row.on_hand)
	for item_code, actual in frappe.db.sql("select item_code, actual_qty from `tabBin` where warehouse = %s", warehouse):
		actual = max(0, int(flt(actual)))
		snapshot[item_code] = min(actual, int(stokka[item_code])) if item_code in stokka else actual
	ledger.update_on_hand(snapshot)
	for item_code, qty, so in frappe.db.sql(
		"""select soi.item_code, soi.stock_qty - soi.delivered_qty * soi.conversion_factor, so.name
		from `tabSales Order Item` soi join `tabSales Order` so on so.name = soi.parent
		where so.docstatus = 1 and so.status not in ('Closed', 'Completed', 'Cancelled') and soi.warehouse = %s""",
		warehouse,
	):
		if flt(qty) > 0:
			ledger.reserve(f"so:{so}:{item_code}", item_code, int(flt(qty)), "erp", force=True)
	return ledger


def _customer(order, cfg):
	email = order.customer.get("email")
	if email:
		existing = frappe.db.get_value("Contact Email", {"email_id": email, "parenttype": "Contact"}, "parent")
		if existing:
			links = frappe.get_all("Dynamic Link", filters={"parent": existing, "link_doctype": "Customer"}, pluck="link_name")
			if links:
				return links[0]
	name = order.customer.get("company") or order.customer.get("name") or email
	customer = frappe.get_doc(
		{"doctype": "Customer", "customer_name": name, "customer_type": "Company" if order.customer.get("company") else "Individual",
		 "customer_group": cfg.get("customer_group") or "Individual", "territory": cfg.get("territory") or "All Territories"}
	).insert(ignore_permissions=True)
	return customer.name


def _create_sales_order(order, cfg):
	so = frappe.get_doc(
		{
			"doctype": "Sales Order", "company": cfg["company"], "customer": _customer(order, cfg),
			"po_no": order.key, "transaction_date": nowdate(), "delivery_date": nowdate(), "set_warehouse": cfg["warehouse"],
			"currency": order.currency,
			"items": [{"item_code": l.sku, "qty": l.qty, "rate": float(l.unit_net), "warehouse": cfg["warehouse"]} for l in order.lines],
		}
	)
	so.insert(ignore_permissions=True)
	so.submit()
	return so.name


@frappe.whitelist(allow_guest=True, methods=["POST"])
def shop_webhook(channel: str):
	if channel not in webshop.NORMALIZERS:
		frappe.throw(_("Unknown web shop"), frappe.DoesNotExistError)
	cfg = _config(channel)
	body = frappe.request.get_data()
	if len(body) > 1_000_000 or not webshop.verify_signature(body, frappe.request.headers.get(SIGNATURE_HEADERS[channel]), cfg["secret"]):
		frappe.throw(_("Invalid signature"), frappe.PermissionError)
	import json

	try:
		order = webshop.NORMALIZERS[channel](json.loads(body))
	except (ValueError, webshop.ShopError) as e:
		frappe.local.response["http_status_code"] = 422
		return {"error": str(e)}
	existing = frappe.db.get_value("Sales Order", {"po_no": order.key, "docstatus": ("<", 2)}, "name")
	if existing:
		return {"status": "duplicate", "sales_order": existing}
	ledger = build_ledger(cfg["company"], cfg["warehouse"])
	importer = webshop.Importer(ledger, lambda o: _create_sales_order(o, cfg), lambda sku: bool(frappe.db.exists("Item", sku)), import_unpaid=bool(cfg.get("import_unpaid")))
	rec = importer.handle(order)
	if rec.state == "failed":
		frappe.local.response["http_status_code"] = 503  # il negozio ripete la consegna piu' tardi
	elif rec.state == "dead":
		frappe.log_error(title="Web shop order rejected", message=f"{order.key}: {rec.error}")
		frappe.local.response["http_status_code"] = 422
	return {"status": rec.state, "sales_order": rec.erp_order, "error": rec.error}


@frappe.whitelist()
def stock_for_channel(company: str, warehouse: str, channel: str = "web"):
	"""Giacenza vendibile per canale, pronta da inviare al negozio."""
	frappe.has_permission("Stock Ledger Entry", "read", throw=True)
	return build_ledger(company, warehouse).snapshot(channel)

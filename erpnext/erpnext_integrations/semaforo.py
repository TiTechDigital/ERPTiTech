# Copyright (c) 2026, TiTech Digital and contributors
# For license information, please see license.txt

"""Connector to Semaforo, a separate program that says whether an order really earns money.

This side only sends facts (deliveries, item costs, when invoices were paid) and shows the answer. The calculation,
its settings and its pages live in Semaforo. Every call is signed with a key the two share; no ERP password or
API key ever leaves this site, and Semaforo cannot call back.
"""

import hashlib
import hmac
import json
import re
import time
from collections import defaultdict

import frappe
import requests
from frappe import _
from frappe.utils import add_months, add_to_date, cint, flt, get_datetime, getdate, now_datetime, nowdate
from frappe.utils.synchronization import filelock

from erpnext.selling.doctype.product_bundle.product_bundle import get_active_product_bundle

SETTINGS = "Semaforo Settings"
MANAGER_ROLE = "Semaforo Manager"
CHECKED = ("Quotation", "Sales Order")
PAGE = 400
# A fixed amount in the taxes table is transport only if it says so: in Italy stamp duty is written there too.
TRANSPORT = re.compile(r"trasport|spedizion|consegn|corriere|freight|shipping|delivery|transport", re.I)
TO_KG = {
	"kg": 1,
	"kilogram": 1,
	"gram": 0.001,
	"g": 0.001,
	"tonne": 1000,
	"pound": 0.45359237,
	"ounce": 0.028349523,
}


class SemaforoUnavailable(frappe.ValidationError):
	pass


# ---- Calls to Semaforo ---------------------------------------------------------------------------------------------


def _post(path: str, body: dict, timeout: int = 8) -> dict:
	settings = frappe.get_single(SETTINGS)
	key = settings.get_password("service_key", raise_exception=False) or ""
	payload = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
	stamp, route = str(int(time.time() * 1000)), "/erp" + path
	signature = hmac.new(
		key.encode(), f"{stamp}\nPOST\n{route}\n{payload}".encode(), hashlib.sha256
	).hexdigest()
	try:
		response = requests.post(
			settings.service_url + route,
			data=payload.encode(),
			headers={
				"Content-Type": "application/json",
				"X-Semaforo-Time": stamp,
				"X-Semaforo-Signature": signature,
			},
			timeout=timeout,
			allow_redirects=False,
		)
	except requests.RequestException:
		frappe.throw(_("Could not reach Semaforo. Try again."), SemaforoUnavailable)
	if response.status_code == 401:
		frappe.throw(_("Semaforo refused the shared key."), SemaforoUnavailable)
	if response.status_code != 200:
		frappe.throw(_("Semaforo answered with error {0}.").format(response.status_code), SemaforoUnavailable)
	try:
		return response.json()
	except ValueError:
		frappe.throw(_("Semaforo sent an answer in an unexpected format."), SemaforoUnavailable)


def sees_figures(user: str | None = None) -> bool:
	"""Who may see costs and margins. Everybody else gets the colour and the advice."""
	return bool({"System Manager", MANAGER_ROLE} & set(frappe.get_roles(user)))


# ---- What an order looks like to Semaforo --------------------------------------------------------------------------


def _cents(amount) -> int:
	return round(flt(amount) * 100)


def _label(name: str, title: str | None) -> str:
	"""The customer as a person reads it, and still one label for one customer."""
	return name if not title or title == name else f"{title} ({name})"


def _kilograms(weight, uom) -> float | None:
	factor = TO_KG.get((uom or "").strip().lower())
	return flt(weight) * factor if factor and flt(weight) else None


def _transport(rows) -> int:
	return _cents(
		sum(
			flt(r.get("base_tax_amount"))
			for r in rows
			if r.get("charge_type") == "Actual"
			and TRANSPORT.search(f"{r.get('description') or ''} {r.get('account_head') or ''}")
		)
	)


def _deliveries(doctype: str, names: list[str]) -> list[dict]:
	"""Submitted Delivery Notes, or invoices that ship the goods themselves, with their real cost."""
	docs = frappe.get_all(
		doctype,
		filters={"name": ["in", names]},
		fields=["name", "customer", "customer_name", "posting_date", "is_return"],
		limit_page_length=0,
	)
	items = frappe.db.sql(
		f"""select i.name, i.parent, i.item_code, i.item_name, i.qty, i.stock_qty, i.base_net_amount, i.incoming_rate,
			i.total_weight, i.weight_uom, it.is_stock_item, it.last_purchase_rate
		from `tab{doctype} Item` i left join `tabItem` it on it.name = i.item_code
		where i.parent in %(names)s order by i.parent, i.idx""",
		{"names": names},
		as_dict=True,
	)
	# The stock ledger holds what the goods really cost when they left. A bundle leaves as its components.
	bundle_line = dict(
		frappe.get_all(
			"Packed Item",
			filters={"parent": ["in", names], "parenttype": doctype},
			fields=["name", "parent_detail_docname"],
			limit_page_length=0,
			as_list=True,
		)
	)
	bundles, ledger = set(bundle_line.values()), defaultdict(float)
	for row in frappe.db.sql(
		"""select voucher_detail_no, sum(stock_value_difference) value from `tabStock Ledger Entry`
		where voucher_type = %(doctype)s and voucher_no in %(names)s and is_cancelled = 0 group by voucher_detail_no""",
		{"doctype": doctype, "names": names},
		as_dict=True,
	):
		ledger[bundle_line.get(row.voucher_detail_no, row.voucher_detail_no)] -= flt(row.value)

	taxes = defaultdict(list)
	for row in frappe.get_all(
		"Sales Taxes and Charges",
		filters={"parent": ["in", names], "parenttype": doctype, "charge_type": "Actual"},
		fields=["parent", "charge_type", "base_tax_amount", "description", "account_head"],
		limit_page_length=0,
	):
		taxes[row.parent].append(row)

	lines = defaultdict(list)
	for i in items:
		lines[i.parent].append(i)
	paid, open_since = _payments(doctype, docs)
	courier = _courier(names) if doctype == "Delivery Note" else {}
	minutes = _picking_minutes(names) if doctype == "Delivery Note" else {}

	out = []
	for d in docs:
		rows, weights, missing = [], [], False
		for i in lines[d.name]:
			cost = ledger.get(i.name) or flt(i.incoming_rate) * flt(i.stock_qty)
			if not cost and flt(i.last_purchase_rate):
				cost = flt(i.last_purchase_rate) * flt(i.stock_qty)
			if not cost and (i.is_stock_item or i.name in bundles) and flt(i.base_net_amount):
				missing = True
			rows.append(
				{
					"item": (i.item_code or i.item_name or "-")[:140],
					"qty": abs(flt(i.qty)),
					"revenueCents": _cents(i.base_net_amount),
					"costCents": _cents(cost),
				}
			)
			weights.append(
				_kilograms(abs(flt(i.total_weight)), i.weight_uom)
				if i.is_stock_item or i.name in bundles
				else 0
			)
		out.append(
			{
				"id": d.name,
				"customer": _label(d.customer, d.customer_name)[:300],
				"date": str(d.posting_date),
				"lines": rows,
				"weightKg": round(sum(weights), 3)
				if weights and None not in weights and sum(weights)
				else None,
				"chargedCents": _transport(taxes[d.name]),
				"courierCents": courier.get(d.name),
				"pickMinutes": minutes.get(d.name),
				"daysToPay": paid.get(d.name),
				"openSince": open_since.get(d.name),
				"costMissing": missing,
				"isReturn": bool(d.is_return),
			}
		)
	return out


def _payments(doctype: str, docs: list[dict]) -> tuple[dict, dict]:
	"""Days from the delivery to the last payment, or since when the money is still missing."""
	delivered = {d.name: getdate(d.posting_date) for d in docs if not d.is_return}
	if not delivered:
		return {}, {}
	if doctype == "Sales Invoice":
		pairs = [(name, name) for name in delivered]
	else:
		pairs = frappe.db.sql(
			"""select distinct i.delivery_note, i.parent from `tabSales Invoice Item` i
			join `tabSales Invoice` s on s.name = i.parent
			where s.docstatus = 1 and s.is_return = 0 and i.delivery_note in %(names)s""",
			{"names": list(delivered)},
		)
	invoices = {invoice for _dn, invoice in pairs}
	outstanding, last_paid = {}, {}
	if invoices:
		outstanding = dict(
			frappe.get_all(
				"Sales Invoice",
				filters={"name": ["in", list(invoices)]},
				fields=["name", "outstanding_amount"],
				limit_page_length=0,
				as_list=True,
			)
		)
		last_paid = dict(
			frappe.db.sql(
				"""select against_voucher_no, max(posting_date) from `tabPayment Ledger Entry`
				where delinked = 0 and amount < 0 and against_voucher_type = 'Sales Invoice' and against_voucher_no in %(names)s
				group by against_voucher_no""",
				{"names": list(invoices)},
			)
		)
	by_delivery = defaultdict(list)
	for name, invoice in pairs:
		by_delivery[name].append(invoice)
	paid, open_since = {}, {}
	for name, date in delivered.items():
		own = by_delivery.get(name)
		if own and all(flt(outstanding.get(i)) < 0.01 and last_paid.get(i) for i in own):
			paid[name] = max(0, max((getdate(last_paid[i]) - date).days for i in own))
		else:
			open_since[name] = str(date)
	return paid, open_since


def _picking_minutes(names: list[str]) -> dict[str, float]:
	"""How long the warehouse really took, where Stokka WMS measured it. The time of an order, never of a person."""
	return {
		note: flt(minutes)
		for note, minutes in frappe.get_all(
			"Sales Order",
			filters={"stokka_delivery_note": ["in", names], "stokka_pick_minutes": [">", 0]},
			fields=["stokka_delivery_note", "stokka_pick_minutes"],
			limit_page_length=0,
			as_list=True,
		)
	}


def _courier(names: list[str]) -> dict[str, int]:
	"""What the courier really cost, where a Shipment says it. One shipment for several deliveries is shared equally."""
	rows = frappe.db.sql(
		"""select n.delivery_note, s.name, s.shipment_amount,
			(select count(distinct x.delivery_note) from `tabShipment Delivery Note` x where x.parent = s.name) together
		from `tabShipment Delivery Note` n join `tabShipment` s on s.name = n.parent
		where s.docstatus = 1 and s.shipment_amount > 0 and n.delivery_note in %(names)s
		group by n.delivery_note, s.name""",
		{"names": names},
		as_dict=True,
	)
	out = defaultdict(int)
	for r in rows:
		out[r.delivery_note] += round(_cents(r.shipment_amount) / (r.together or 1))
	return dict(out)


# ---- Sending the deliveries ----------------------------------------------------------------------------------------


def _wanted(company: str, start: str, since=None) -> tuple[dict[str, list[str]], list[str]]:
	"""Names to send for each document type, and names to remove. `since` limits it to what changed after that moment."""
	args = {"company": company, "start": start, "since": since}
	send, removed = {}, []
	# Counter sales are left out: nobody picks, packs or ships them.
	for doctype, only in (
		("Delivery Note", ""),
		("Sales Invoice", "and d.update_stock = 1 and d.is_pos = 0 and d.is_consolidated = 0"),
	):
		base = f"from `tab{doctype}` d where d.company = %(company)s and d.posting_date >= %(start)s and d.is_internal_customer = 0 {only}"
		names = set(
			frappe.db.sql_list(
				f"select d.name {base} and d.docstatus = 1 {'and d.modified >= %(since)s' if since else ''}",
				args,
			)
		)
		if since:
			removed += frappe.db.sql_list(
				f"select d.name {base} and d.docstatus = 2 and d.modified >= %(since)s", args
			)
			paid = frappe.db.sql_list(
				"""select distinct against_voucher_no from `tabPayment Ledger Entry`
				where company = %(company)s and against_voucher_type = 'Sales Invoice' and modified >= %(since)s""",
				args,
			)
			if paid and doctype == "Sales Invoice":
				names |= set(
					frappe.db.sql_list(
						f"select d.name {base} and d.docstatus = 1 and d.name in %(paid)s",
						{**args, "paid": paid},
					)
				)
			elif paid:
				names |= set(
					frappe.db.sql_list(
						f"""select d.name {base} and d.docstatus = 1 and d.name in
						(select delivery_note from `tabSales Invoice Item` where parent in %(paid)s and ifnull(delivery_note, '') != '')""",
						{**args, "paid": paid},
					)
				)
			if doctype == "Delivery Note":
				names |= set(
					frappe.db.sql_list(
						f"""select d.name {base} and d.docstatus = 1 and d.name in (select n.delivery_note from `tabShipment Delivery Note` n
						join `tabShipment` s on s.name = n.parent where s.modified >= %(since)s)""",
						args,
					)
				)
		send[doctype] = sorted(names)
	return send, removed


def sync(full: bool = False) -> str:
	settings = frappe.get_single(SETTINGS)
	with filelock("semaforo_sync", timeout=5):
		started = now_datetime()
		full = full or not settings.synced_until or not settings.last_full_sync
		start = add_months(nowdate(), -cint(settings.history_months or 12))
		# Two minutes of overlap: a document saved while the last copy was running is sent again, never missed.
		since = None if full else add_to_date(get_datetime(settings.synced_until), minutes=-2)
		try:
			send, removed = _wanted(settings.company, start, since)
			pages = [
				(doctype, names[i : i + PAGE])
				for doctype, names in send.items()
				for i in range(0, len(names), PAGE)
			] or [(None, [])]
			run, total = int(time.time() * 1000), 0
			for n, (doctype, names) in enumerate(pages):
				orders = _deliveries(doctype, names) if doctype else []
				_post(
					"/orders",
					{
						"run": run,
						"full": full,
						"last": n == len(pages) - 1,
						"orders": orders,
						"removed": removed if n == 0 else [],
					},
					timeout=60,
				)
				total += len(orders)
		except Exception as e:
			frappe.db.rollback()
			settings.db_set(
				"last_result", _("Update failed: {0}").format(str(e)[:300]), update_modified=False
			)
			frappe.db.commit()
			raise
		result = (_("{0} deliveries sent, complete copy.") if full else _("{0} deliveries updated.")).format(
			total
		)
		values = {"last_sync": started, "last_result": result, "synced_until": started}
		if full:
			values["last_full_sync"] = started
		settings.db_set(values, update_modified=False)
		frappe.db.commit()
		return result


def _enabled() -> bool:
	return bool(cint(frappe.db.get_single_value(SETTINGS, "enabled")))


def sync_if_enabled(full: bool = False):
	"""Hourly job. Once a night it sends everything again: costs are sometimes corrected after the goods have left."""
	if not _enabled():
		return
	try:
		sync(full=full)
	except Exception:
		frappe.log_error(title="Semaforo update failed")
	try:
		send_money()
	except Exception:
		frappe.log_error(title="Semaforo cash figures failed")


def sync_all_if_enabled():
	sync_if_enabled(full=True)
	if _enabled():
		try:
			send_labour_cost()
		except Exception:
			frappe.log_error(title="Semaforo hourly cost failed")


@frappe.whitelist(methods=["POST"])
def sync_now() -> str:
	frappe.only_for("System Manager")
	result = sync(full=True)
	try:
		send_labour_cost()
	except Exception as e:
		result += " " + _("The hourly cost did not arrive from TiTech HR: {0}").format(str(e)[:200])
	try:
		send_money()
	except Exception as e:
		result += " " + _("Cash and due dates were not sent: {0}").format(str(e)[:200])
	return result


@frappe.whitelist(methods=["POST"])
def test_connection() -> str:
	frappe.only_for("System Manager")
	return _("Connected: Semaforo has {0} deliveries.").format(_post("/status", {})["orders"])


# ---- The light on an order that is being written -------------------------------------------------------------------


def _unit_cost(item_code: str, warehouse: str | None) -> float:
	"""What one unit costs today: the stock value in that warehouse, then anywhere, then the last purchase."""
	if warehouse:
		rate = frappe.db.get_value(
			"Bin", {"item_code": item_code, "warehouse": warehouse, "actual_qty": [">", 0]}, "valuation_rate"
		)
		if flt(rate):
			return flt(rate)
	value = frappe.db.sql(
		"select sum(stock_value), sum(actual_qty) from `tabBin` where item_code = %s and actual_qty > 0",
		item_code,
	)[0]
	if flt(value[0]) and flt(value[1]):
		return flt(value[0]) / flt(value[1])
	item = (
		frappe.db.get_value("Item", item_code, ["last_purchase_rate", "valuation_rate"], as_dict=True) or {}
	)
	return flt(item.get("last_purchase_rate")) or flt(item.get("valuation_rate"))


def _bundle(item_code: str, chosen: str | None = None) -> list[dict]:
	"""The parts of a kit: those of the version chosen on the row, or of the one in use."""
	if chosen and frappe.db.get_value("Product Bundle", chosen, ["new_item_code", "docstatus"]) == (
		item_code,
		1,
	):
		name = chosen
	else:
		name = get_active_product_bundle(item_code)
	return (
		frappe.get_all("Product Bundle Item", filters={"parent": name}, fields=["item_code", "qty"])
		if name
		else []
	)


def _draft(doc: dict) -> tuple[dict, list[str]]:
	lines, weights, missing = [], [], []
	for row in doc.get("items") or []:
		code = row.get("item_code")
		if not code or not flt(row.get("qty")):
			continue
		item = frappe.db.get_value(
			"Item", code, ["is_stock_item", "weight_per_unit", "weight_uom"], as_dict=True
		)
		if not item:
			continue
		qty = flt(row.get("stock_qty")) or flt(row.get("qty")) * (flt(row.get("conversion_factor")) or 1)
		parts = [] if item.is_stock_item else _bundle(code, row.get("product_bundle"))
		if parts:
			costs = [_unit_cost(p.item_code, row.get("warehouse")) for p in parts]
			unit = sum(flt(p.qty) * c for p, c in zip(parts, costs, strict=True))
			if not all(costs):
				missing.append(code)
		else:
			unit = _unit_cost(code, row.get("warehouse"))
			if not unit and item.is_stock_item:
				missing.append(code)
		amount = row.get("base_net_amount")
		if amount is None:
			amount = flt(row.get("base_amount") or row.get("amount"))
		lines.append(
			{
				"item": code[:140],
				"qty": flt(row.get("qty")),
				"revenueCents": _cents(amount),
				"costCents": _cents(unit * qty),
			}
		)
		weights.append(
			_kilograms(flt(item.weight_per_unit) * qty, item.weight_uom) if item.is_stock_item or parts else 0
		)

	customer = doc.get("customer")
	if doc.get("doctype") == "Quotation":
		customer = doc.get("party_name") if doc.get("quotation_to") == "Customer" else None
	title = frappe.db.get_value("Customer", customer, "customer_name") if customer else None
	order = {
		"customer": _label(customer, title)[:300] if customer else _("New customer"),
		"lines": lines,
		"weightKg": round(sum(weights), 3) if weights and None not in weights and sum(weights) else None,
		"chargedCents": _transport(doc.get("taxes") or []),
	}
	return order, sorted(set(missing))


@frappe.whitelist(methods=["POST"])
def check(doc: str | dict):
	"""The light for a Quotation or Sales Order, saved or not. Costs are read here, never taken from the browser."""
	doc = frappe.parse_json(doc)
	if not isinstance(doc, dict) or doc.get("doctype") not in CHECKED:
		frappe.throw(_("Only quotations and sales orders can be checked."))
	if not (
		frappe.has_permission(doc["doctype"], "create") or frappe.has_permission(doc["doctype"], "write")
	):
		raise frappe.PermissionError
	settings = frappe.get_cached_doc(SETTINGS)
	if not settings.enabled or doc.get("company") != settings.company:
		return None
	order, missing = _draft(doc)
	if not order["lines"]:
		return None
	try:
		return _post(
			"/check",
			{"order": order, "detail": sees_figures(), "missing": [m[:140] for m in missing]},
			timeout=4,
		)
	except SemaforoUnavailable:
		# Taking an order must never depend on this answer.
		frappe.clear_messages()
		return {"light": "unknown", "title": _("Semaforo is not answering"), "advice": []}


# ---- Which losses were avoided -------------------------------------------------------------------------------------
# Semaforo compares an order that was red with the one that was confirmed in the end. It only gets what `check` gets.


def _question(doc) -> dict:
	keys = (
		"item_code",
		"qty",
		"stock_qty",
		"conversion_factor",
		"warehouse",
		"product_bundle",
		"base_net_amount",
	)
	return {
		"doctype": doc.doctype,
		"customer": doc.get("customer"),
		"quotation_to": doc.get("quotation_to"),
		"party_name": doc.get("party_name"),
		"items": [{k: row.get(k) for k in keys} for row in doc.items],
		"taxes": [
			{k: row.get(k) for k in ("charge_type", "description", "account_head", "base_tax_amount")}
			for row in doc.get("taxes") or []
		],
	}


def _tell(doc, stage: str):
	if frappe.flags.in_import or frappe.flags.in_migrate or frappe.flags.in_install or not _enabled():
		return
	if doc.company != frappe.db.get_single_value(SETTINGS, "company"):
		return
	sources = (
		{row.get("prevdoc_docname") for row in doc.items} - {None, ""}
		if doc.doctype == "Sales Order"
		else set()
	)
	frappe.enqueue(
		run_decision,
		queue="short",
		enqueue_after_commit=True,
		ref=doc.name,
		sources=sorted(sources)[:50],
		stage=stage,
		question=None if stage == "cancelled" else _question(doc),
	)


def run_decision(ref: str, sources: list[str], stage: str, question: dict | None):
	"""Background job. If Semaforo is off the news is lost: it is a statistic, not worth a retry."""
	order = None
	if question:
		order, missing = _draft(question)
		if missing or not order["lines"]:
			stage, order = "cancelled", None  # without costs there is no result to compare
	try:
		_post("/decision", {"ref": ref, "from": sources, "stage": stage, "order": order})
	except SemaforoUnavailable:
		frappe.logger("semaforo").warning("Decision on %s was not recorded", ref)


def on_order_update(doc, method=None):
	if doc.docstatus == 0:
		_tell(doc, "written")


def on_order_submit(doc, method=None):
	_tell(doc, "accepted")


def on_order_cancel(doc, method=None):
	_tell(doc, "cancelled")


@frappe.whitelist(methods=["POST"])
def refused(doctype: str, name: str):
	"""Somebody was asked "accept it anyway?" about an order that loses money, and said no."""
	if doctype not in CHECKED:
		frappe.throw(_("Only quotations and sales orders can be checked."))
	doc = frappe.get_doc(doctype, name, check_permission="write")
	if doc.docstatus == 0:
		_tell(doc, "refused")


# ---- The cost of an hour of work, from TiTech HR -------------------------------------------------------------------


def send_labour_cost():
	"""Nightly. TiTech HR answers with one average for the warehouse, or nothing if it is not allowed to."""
	if not cint(frappe.db.get_single_value(SETTINGS, "labour_cost_from_hr")):
		return
	hr = frappe.get_single("HR Directory Settings")
	response = requests.get(
		(hr.hr_site_url or "").rstrip("/") + "/api/method/hrms.api.labour_cost.get_labour_cost",
		headers={
			"Authorization": f"token {hr.api_key}:{hr.get_password('api_secret', raise_exception=False) or ''}",
			"Accept": "application/json",
		},
		timeout=20,
		allow_redirects=False,
	)
	if response.status_code != 200:
		raise ValueError(_("TiTech HR answered with error {0}.").format(response.status_code))
	answer = response.json().get("message") or {}
	cost, hours = flt(answer.get("hour_cost")), flt(answer.get("week_hours"))
	facts = {"hourCents": _cents(cost) if 1 <= cost <= 500 else None}
	if "week_hours" in answer:  # older versions of TiTech HR do not send it
		facts["weekHours"] = hours if 0 < hours <= 100_000 else None
	_post("/facts", facts)


# ---- Cash and open bills, for "Posso?" -----------------------------------------------------------------------------
# Only totals by due date: no names, no bank details. Off until an administrator turns it on.


def _open_bills(doctype: str, party_type: str, company: str) -> list[dict]:
	"""What is still to be collected or paid, by due date, less the money already received or paid in advance."""
	by_day = defaultdict(int)
	bills = frappe.get_all(
		doctype,
		filters={"company": company, "docstatus": 1, "outstanding_amount": ["!=", 0]},
		fields=[
			"name",
			"due_date",
			"posting_date",
			"outstanding_amount",
			"conversion_rate",
			"party_account_currency",
		],
		limit_page_length=0,
	)
	currency = frappe.get_cached_value("Company", company, "default_currency")
	parts = defaultdict(list)
	if bills:
		for row in frappe.get_all(
			"Payment Schedule",
			filters={
				"parenttype": doctype,
				"parent": ["in", [b.name for b in bills]],
				"outstanding": [">", 0],
			},
			fields=["parent", "due_date", "outstanding"],
			limit_page_length=0,
		):
			parts[row.parent].append(row)
	for b in bills:
		rate = 1 if b.party_account_currency == currency else flt(b.conversion_rate) or 1
		rows = parts[b.name]
		# Instalments are used only when they still add up to what is open.
		if rows and abs(sum(flt(r.outstanding) for r in rows) - flt(b.outstanding_amount)) < 0.01:
			for r in rows:
				by_day[str(r.due_date or b.due_date or b.posting_date)] += _cents(flt(r.outstanding) * rate)
		else:
			by_day[str(b.due_date or b.posting_date)] += _cents(flt(b.outstanding_amount) * rate)

	customer = party_type == "Customer"
	advance = frappe.db.sql(
		"""select sum(unallocated_amount * if(payment_type = 'Receive', source_exchange_rate, target_exchange_rate))
		from `tabPayment Entry` where docstatus = 1 and company = %s and party_type = %s and payment_type = %s
			and unallocated_amount > 0""",
		(company, party_type, "Receive" if customer else "Pay"),
	)[0][0]
	left, out = _cents(advance), []
	for day in sorted(by_day):
		used = min(left, max(0, by_day[day]))
		left -= used
		if by_day[day] - used:
			out.append({"due": day, "cents": by_day[day] - used})
	return out


def _days_paid(doctype: str, company: str, start_field: str) -> float | None:
	"""Average days from the invoice (or from its due date) to the last payment, for invoices paid in the last year."""
	rows = frappe.db.sql(
		f"""select datediff(max(p.posting_date), i.{start_field}) days, i.base_grand_total amount
		from `tab{doctype}` i join `tabPayment Ledger Entry` p
			on p.against_voucher_type = %(doctype)s and p.against_voucher_no = i.name and p.voucher_no != i.name and p.delinked = 0
		where i.company = %(company)s and i.docstatus = 1 and i.is_return = 0 and i.outstanding_amount < 0.01
			and i.base_grand_total > 0 and i.{start_field} is not null and i.posting_date >= %(since)s
		group by i.name, i.{start_field}, i.base_grand_total""",
		{"doctype": doctype, "company": company, "since": add_months(nowdate(), -12)},
		as_dict=True,
	)
	total = sum(flt(r.amount) for r in rows)
	return round(sum(max(0, cint(r.days)) * flt(r.amount) for r in rows) / total, 1) if total else None


def _outgoings(company: str, accounts: list[str]) -> int | None:
	"""What leaves the bank in an average month besides suppliers: wages, rent, instalments, taxes. The last three whole months."""
	end = getdate(nowdate()).replace(day=1)
	start = add_months(end, -3)
	rows = frappe.db.sql(
		"""select g.voucher_type, g.voucher_no, sum(g.credit - g.debit) paid from `tabGL Entry` g
		where g.company = %(company)s and g.is_cancelled = 0 and g.posting_date >= %(start)s and g.posting_date < %(end)s
			and g.account in %(accounts)s and g.is_opening = 'No'
			and not exists (select 1 from `tabGL Entry` x where x.voucher_type = g.voucher_type and x.voucher_no = g.voucher_no
				and x.is_cancelled = 0 and x.party_type in ('Supplier', 'Customer'))
		group by g.voucher_type, g.voucher_no having paid > 0""",
		{"company": company, "accounts": accounts, "start": start, "end": end},
		as_dict=True,
	)  # moving money from one own account to another nets to zero, so it is not there
	return round(sum(_cents(r.paid) for r in rows) / 3) if rows else None


def _money(company: str) -> dict | None:
	accounts = frappe.get_all(
		"Account",
		filters={"company": company, "is_group": 0, "account_type": ["in", ["Bank", "Cash"]]},
		pluck="name",
		limit_page_length=0,
	)
	if not accounts:
		return None
	cash = frappe.db.sql(
		"""select sum(debit - credit), count(*) from `tabGL Entry`
		where company = %s and is_cancelled = 0 and posting_date <= %s and account in %s""",
		(company, nowdate(), accounts),
	)[0]
	if not cash[1]:
		return None  # nothing was ever written on the bank or the till: zero would be a lie
	stock = frappe.db.sql(
		"""select sum(b.stock_value) from `tabBin` b join `tabWarehouse` w on w.name = b.warehouse where w.company = %s""",
		company,
	)[0][0]
	return {
		"cashCents": _cents(cash[0]),
		"receivable": _open_bills("Sales Invoice", "Customer", company)[:5000],
		"payable": _open_bills("Purchase Invoice", "Supplier", company)[:5000],
		"lateDays": min(365, _days_paid("Sales Invoice", company, "due_date") or 0),
		"outgoingsCents": _outgoings(company, accounts),
		"supplierDays": min(365, days)
		if (days := _days_paid("Purchase Invoice", company, "posting_date")) is not None
		else None,
		"stockCents": max(0, _cents(stock)) or None,
	}


def send_money():
	"""Hourly, with the deliveries. Turned off, it also takes away what was sent before."""
	share = cint(frappe.db.get_single_value(SETTINGS, "share_money"))
	_post("/facts", {"money": _money(frappe.db.get_single_value(SETTINGS, "company")) if share else None})


# ---- The Monday message --------------------------------------------------------------------------------------------


def _owners() -> list[str]:
	"""Whoever holds the Semaforo Manager role; if nobody does, the administrators."""
	for role in (MANAGER_ROLE, "System Manager"):
		holders = frappe.get_all(
			"Has Role", filters={"role": role, "parenttype": "User"}, pluck="parent", limit_page_length=0
		)
		users = set(holders) - {"Administrator", "Guest"}
		emails = frappe.get_all(
			"User",
			filters={"name": ["in", list(users)], "enabled": 1, "user_type": "System User"},
			pluck="email",
		)
		if found := sorted({e for e in emails if e and "@" in e}):
			return found
	return []


def send_week():
	"""Monday morning: last week in a few lines, by e-mail to the owner. Semaforo writes in Italian, so the rest does too."""
	if not _enabled() or not cint(frappe.db.get_single_value(SETTINGS, "monday_message")):
		return
	try:
		summary = _post("/week", {}, timeout=30)["summary"]
		owners = _owners()
		if not summary or not owners:
			return
		esc = frappe.utils.escape_html
		body = "".join(f"<p>{esc(line)}</p>" for line in summary["lines"])
		if summary["customers"]:
			rows = "".join(
				f"<li><strong>{esc(c['name'])}</strong>: {esc(c['text'])}</li>" for c in summary["customers"]
			)
			body += f"<p>{esc(_('Where to start:', lang='it'))}</p><ul>{rows}</ul>"
		body += f'<p><a href="{frappe.utils.get_url("/app/semaforo")}">{esc(_("Open Semaforo", lang="it"))}</a></p>'
		# One message each: nobody needs to see who else receives it.
		for owner in owners:
			frappe.sendmail(recipients=[owner], subject=summary["subject"], message=body)
	except Exception:
		frappe.log_error(title="Semaforo weekly message failed")


@frappe.whitelist(methods=["POST"])
def open_page() -> str:
	"""A link that opens Semaforo for this person, valid once and for one minute."""
	frappe.only_for(("System Manager", MANAGER_ROLE))
	if not _enabled():
		frappe.throw(_("Semaforo is not connected yet. An administrator can do it in Semaforo Settings."))
	token = _post("/link", {"name": frappe.utils.get_fullname()[:140] or frappe.session.user})["token"]
	return f"{frappe.db.get_single_value(SETTINGS, 'service_url')}/enter?t={token}"


def add_to_boot(bootinfo):
	bootinfo.semaforo = None
	if frappe.db.exists("DocType", SETTINGS) and _enabled():
		settings = frappe.get_cached_doc(SETTINGS)
		bootinfo.semaforo = {
			"company": settings.company,
			"ask": settings.on_red == "Ask Before Submitting",
			"manager": sees_figures(),
		}

# Copyright (c) 2026, TiTech Digital and Contributors
# License: GNU General Public License v3. See license.txt
"""Colla Frappe del pannello "Risposte in parole semplici".

NON eseguita in un sito Frappe (qui Frappe non e' installato): le regole di calcolo sono in `answers.py`,
con test. Questo file legge fatture e righe dal database rispettando i permessi e chiama `answers`.
"""

import frappe
from frappe import _
from frappe.query_builder import DocType
from frappe.utils import add_days, getdate, nowdate

from erpnext.accounts.page.business_answers import answers

DEFAULT_DAYS = 30


def _check(company):
	if not company:
		frappe.throw(_("Please select a Company"))
	frappe.has_permission("Company", doc=company, throw=True)
	for dt in ("Sales Invoice", "Purchase Invoice"):
		frappe.has_permission(dt, "read", throw=True)


def _lang():
	return (frappe.local.lang or "en")[:2]


def _open_invoices(doctype, party_field, company):
	rows = frappe.get_list(
		doctype,
		filters={"company": company, "docstatus": 1, "outstanding_amount": ["!=", 0]},
		fields=["name", party_field, "due_date", "outstanding_amount", "conversion_rate"],
		limit_page_length=0,
	)
	names = [r["name"] for r in rows]
	schedules = []
	if names:
		schedules = frappe.get_all(
			"Payment Schedule",
			filters={"parenttype": doctype, "parent": ["in", names]},
			fields=["parent", "due_date", "outstanding"],
			limit_page_length=0,
		)
	return answers.build_open_rows(rows, schedules, party_field)


def _sales_lines(company, start, end):
	inv, item = DocType("Sales Invoice"), DocType("Sales Invoice Item")
	prev_start = add_days(start, -((getdate(end) - getdate(start)).days + 1))
	q = (
		frappe.qb.from_(item)
		.join(inv)
		.on(item.parent == inv.name)
		.select(item.item_code, item.item_name, item.qty, item.base_net_amount, inv.posting_date, inv.customer)
		.where((inv.docstatus == 1) & (inv.company == company))
		.where((inv.posting_date >= prev_start) & (inv.posting_date <= end))
	)
	return answers.build_sales_rows(q.run(as_dict=True))


def _data(company, start, end, need_sales=True):
	return {
		"receivables": _open_invoices("Sales Invoice", "customer", company),
		"payables": _open_invoices("Purchase Invoice", "supplier", company),
		"sales": _sales_lines(company, start, end) if need_sales else [],
	}


def _period(start, end):
	end = end or nowdate()
	start = start or add_days(end, -(DEFAULT_DAYS - 1))
	if getdate(start) > getdate(end):
		frappe.throw(_("From Date cannot be after To Date"))
	return str(getdate(start)), str(getdate(end))


def _symbol(company):
	return frappe.get_cached_value("Company", company, "default_currency") or ""


@frappe.whitelist()
def get_dashboard(company: str, from_date: str | None = None, to_date: str | None = None):
	"""Le cinque risposte principali per il pannello."""
	_check(company)
	start, end = _period(from_date, to_date)
	data = _data(company, start, end)
	cards = answers.dashboard(data, nowdate(), start, end, _lang(), _symbol(company))
	return {"cards": [_for_json(c) for c in cards], "period": [start, end], "currency": _symbol(company), "suggestions": answers.SUGGESTIONS.get(_lang(), answers.SUGGESTIONS["en"])}


@frappe.whitelist()
def ask(company: str, question: str, from_date: str | None = None, to_date: str | None = None):
	"""Una domanda scritta con parole normali ("cosa devo pagare?")."""
	_check(company)
	start, end = _period(from_date, to_date)
	if len(question or "") > 300:
		frappe.throw(_("The question is too long"))
	ids = answers.classify(question)
	data = _data(company, start, end, need_sales="selling" in ids)
	res = answers.ask(question, data, nowdate(), _lang(), _symbol(company), (start, end))
	res["answers"] = [_for_json(a) for a in res["answers"]]
	res["currency"] = _symbol(company)
	return res


def _for_json(answer):
	"""Decimali e date -> tipi serializzabili; si tengono solo i dati che servono al pannello."""
	return {"id": answer["id"], "title": answer["title"], "lines": answer["lines"], "details": _details(answer)}


def _details(answer):
	d = answer["data"]
	if answer["id"] in ("owe", "owed"):
		return {"parties": _parties(d["parties"]), "buckets": _buckets(d["buckets"])}
	if answer["id"] == "late":
		return {
			"receivable": {"parties": _parties([p for p in d["receivable"]["parties"] if p["overdue"] > 0]), "buckets": _buckets(d["receivable"]["buckets"])},
			"payable": {"parties": _parties([p for p in d["payable"]["parties"] if p["overdue"] > 0]), "buckets": _buckets(d["payable"]["buckets"])},
		}
	if answer["id"] == "upcoming":
		return {}
	return {
		"items": [_item(i) for i in d["top_items"]], "customers": [_item(i) for i in d["top_customers"]],
		"total": float(d["total"]), "previous_total": float(d["previous_total"]),
		"change_pct": None if d["change_pct"] is None else float(d["change_pct"]),
	}


def _parties(parties):
	return [{"party": p["party"], "total": float(p["total"]), "overdue": float(p["overdue"]), "docs": p["docs"], "max_days_late": p["max_days_late"]} for p in parties[:10]]


def _buckets(buckets):
	return [{"from": b["from"], "to": b["to"], "amount": float(b["amount"]), "docs": b["docs"]} for b in buckets]


def _item(i):
	return {"name": i["name"], "amount": float(i["amount"]), "qty": float(i["qty"]), "change_pct": None if i["change_pct"] is None else float(i["change_pct"]), "share_pct": None if i["share_pct"] is None else float(i["share_pct"])}

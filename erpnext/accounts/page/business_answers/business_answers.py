# Copyright (c) 2026, TiTech Digital and Contributors
# License: GNU General Public License v3. See license.txt
"""Colla Frappe del pannello "Risposte in parole semplici".

NON eseguita in un sito Frappe (qui Frappe non e' installato): le regole di calcolo sono in `answers.py`,
con test. Questo file legge fatture e righe dal database rispettando i permessi e chiama `answers`.
"""

import frappe
from frappe import _
from frappe.query_builder import DocType
from frappe.query_builder.functions import Sum
from frappe.utils import add_days, getdate, nowdate

from erpnext.accounts.page.business_answers import answers

DEFAULT_DAYS = 30


def _check(company):
	if not company:
		frappe.throw(_("Please select a Company"))
	if not frappe.db.exists("Company", company):
		frappe.throw(_("Company {0} does not exist").format(frappe.bold(company)), frappe.DoesNotExistError)
	frappe.has_permission("Company", doc=company, throw=True)
	for dt in ("Sales Invoice", "Purchase Invoice"):
		frappe.has_permission(dt, "read", throw=True)


def _lang():
	return (frappe.local.lang or "en")[:2]


def _open_invoices(doctype, party_field, company):
	fields = ["name", party_field, "due_date", "outstanding_amount", "conversion_rate"]
	if doctype == "Purchase Invoice":
		fields += ["on_hold", "release_date"]  # fatture bloccate: non si pagano finche' non si sbloccano
	rows = frappe.get_list(
		doctype,
		filters={"company": company, "docstatus": 1, "outstanding_amount": ["!=", 0]},
		fields=fields,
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


def _advances(party_type, company):
	"""Incassi/pagamenti registrati ma non assegnati a fatture (anticipi): riducono quanto si deve."""
	if not frappe.has_permission("Payment Entry", "read"):
		return []
	payment_type = "Receive" if party_type == "Customer" else "Pay"
	rows = frappe.get_list(
		"Payment Entry",
		filters={"company": company, "docstatus": 1, "party_type": party_type, "payment_type": payment_type, "unallocated_amount": [">", 0]},
		fields=["name", "party", "unallocated_amount", "source_exchange_rate", "target_exchange_rate"],
		limit_page_length=0,
	)
	# il campo "party" dei pagamenti e' un Dynamic Link: i permessi per cliente/fornitore non si applicano da soli
	visible = set(frappe.get_list(party_type, pluck="name", limit_page_length=0))
	rows = [r for r in rows if r["party"] in visible]
	for r in rows:  # l'importo non assegnato e' nella valuta del conto della controparte
		r["exchange_rate"] = r["source_exchange_rate"] if payment_type == "Receive" else r["target_exchange_rate"]
	return answers.build_advance_rows(rows)


def _ledger(party_type, company):
	"""Saldo per controparte dal libro mastro (tutto cio' che e' registrato, anche senza fattura)."""
	gle = DocType("GL Entry")
	rows = (
		frappe.qb.from_(gle)
		.select(gle.party, Sum(gle.debit).as_("debit"), Sum(gle.credit).as_("credit"))
		.where((gle.company == company) & (gle.party_type == party_type) & (gle.is_cancelled == 0))
		.groupby(gle.party)
		.run(as_dict=True)
	)
	return answers.gl_balances(rows, 1 if party_type == "Customer" else -1)


def _names(company, sales):
	"""Nomi per riconoscere "quanto devo a Rossi": solo cio' che l'utente puo' vedere."""
	def names(doctype):
		return frappe.get_list(doctype, pluck="name", limit_page_length=5000) if frappe.has_permission(doctype, "read") else []
	return {
		"suppliers": names("Supplier"), "customers": names("Customer"),
		"items": sorted({s["item_name"] for s in sales if s.get("item_name")} | {s["item"] for s in sales if s.get("item")}),
	}


def _sales_lines(company, start, end):
	"""Righe di vendita del periodo e del precedente. Si parte dalle fatture che l'utente puo' vedere
	(permessi e restrizioni per cliente applicati) e poi si leggono le loro righe."""
	prev_start = add_days(start, -((getdate(end) - getdate(start)).days + 1))
	invoices = frappe.get_list(
		"Sales Invoice",
		filters={"company": company, "docstatus": 1, "posting_date": ["between", [prev_start, end]]},
		fields=["name", "customer", "posting_date"],
		limit_page_length=0,
	)
	by_name = {i["name"]: i for i in invoices}
	rows = []
	names = list(by_name)
	for k in range(0, len(names), 500):
		for it in frappe.get_all(
			"Sales Invoice Item",
			filters={"parenttype": "Sales Invoice", "parent": ["in", names[k : k + 500]]},
			fields=["parent", "item_code", "item_name", "qty", "base_net_amount"],
			limit_page_length=0,
		):
			inv = by_name[it["parent"]]
			rows.append({**it, "customer": inv["customer"], "posting_date": inv["posting_date"]})
	return answers.build_sales_rows(rows)


def _data(company, start, end, need_sales=True):
	return {
		"receivables": _open_invoices("Sales Invoice", "customer", company) + _advances("Customer", company),
		"payables": _open_invoices("Purchase Invoice", "supplier", company) + _advances("Supplier", company),
		"sales": _sales_lines(company, start, end) if need_sales else [],
	}


def _gl(company):
	"""Confronto col libro mastro: solo per chi puo' leggerlo e non ha restrizioni su clienti/fornitori
	(il libro mastro si legge in blocco: darebbe saldi di controparti che l'utente non puo' vedere)."""
	if not frappe.has_permission("GL Entry", "read"):
		return None
	restricted = frappe.permissions.get_user_permissions(frappe.session.user) or {}
	if any(dt in restricted for dt in ("Customer", "Supplier", "Account", "Cost Center", "Project")):
		return None
	return {"receivables": _ledger("Customer", company), "payables": _ledger("Supplier", company)}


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
	cards = answers.dashboard(data, nowdate(), start, end, _lang(), _symbol(company), gl=_gl(company))
	return {"cards": [_for_json(c) for c in cards], "period": [start, end], "currency": _symbol(company), "suggestions": answers.SUGGESTIONS.get(_lang(), answers.SUGGESTIONS["en"])}


@frappe.whitelist()
def ask(company: str, question: str, from_date: str | None = None, to_date: str | None = None):
	"""Una domanda scritta con parole normali ("cosa devo pagare?")."""
	_check(company)
	start, end = _period(from_date, to_date)
	if len(question or "") > 300:
		frappe.throw(_("The question is too long"))
	# le vendite servono se la domanda parla di vendite o cita un periodo: si leggono sempre, e' una sola query
	asked = answers.parse_period(question, nowdate())
	if asked:
		start, end = str(asked[0]), str(asked[1])
	data = _data(company, start, end)
	res = answers.ask(question, data, nowdate(), _lang(), _symbol(company), (start, end), names=_names(company, data["sales"]), gl=_gl(company))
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
	if answer["id"] not in ("selling",):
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

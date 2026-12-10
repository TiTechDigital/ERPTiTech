# Copyright (c) 2026, TiTech Digital and Contributors
# License: GNU General Public License v3. See license.txt
"""Risposte in linguaggio semplice ("cosa devo pagare, cosa e' in ritardo, cosa si vende").

Modulo PURO (nessun import di Frappe): riceve righe gia' lette dal database e restituisce numeri
e frasi in italiano o inglese. Cosi' si prova senza un sito ERPNext e le stesse regole servono al
pannello, all'API e alla domanda in testo libero.

Righe attese (dizionari):
  debiti/crediti: {"party", "voucher", "due_date", "outstanding"}  (importi in valuta aziendale)
  vendite:        {"item", "item_name", "customer", "date", "qty", "amount"}
"""

import re
import unicodedata
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

BUCKETS = ((1, 30), (31, 60), (61, 90), (91, None))
TOP_N = 5


# ------------------------------------------------------------------ utilita'

def D(value):
	if value is None or value == "":
		return Decimal(0)
	return value if isinstance(value, Decimal) else Decimal(str(value))


def money(value):
	return D(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def to_date(value):
	if isinstance(value, datetime):
		return value.date()
	if isinstance(value, date):
		return value
	if isinstance(value, str) and value:
		return date.fromisoformat(value[:10])
	return None


def fmt_money(value, lang="en", symbol=""):
	q = money(value)
	neg = q < 0
	s = f"{abs(q):,.2f}"
	if lang == "it":
		s = s.replace(",", "§").replace(".", ",").replace("§", ".")
	s = f"-{s}" if neg else s
	return f"{s} {symbol}".strip()


def fmt_date(value, lang="en"):
	d = to_date(value)
	return d.strftime("%d/%m/%Y") if lang == "it" else d.isoformat()


def plural(n, one, many):
	return one if n == 1 else many


T = {
	"it": {
		"owe_none": "Non hai debiti aperti con i fornitori.",
		"owe_total": "Devi pagare {total} a {n} {suppliers}.",
		"owe_overdue": "{amount} sono già scaduti ({n} {docs}).",
		"owe_ontime": "Nessun pagamento è in ritardo.",
		"owe_soon": "Nei prossimi {days} giorni scadono {amount}.",
		"owed_none": "Nessun cliente ti deve soldi in questo momento.",
		"owed_total": "I clienti ti devono {total} ({n} {customers}).",
		"owed_overdue": "{amount} sono già scaduti ({n} {docs}).",
		"owed_ontime": "Nessun incasso è in ritardo.",
		"late_none": "Niente è in ritardo: né da incassare né da pagare.",
		"late_recv": "Da incassare in ritardo: {amount} da {n} {customers}.",
		"late_pay": "Da pagare in ritardo: {amount} a {n} {suppliers}.",
		"late_worst": "Il più vecchio: {party}, {amount}, scaduto da {days} giorni.",
		"sell_none": "Nessuna vendita nel periodo.",
		"sell_total": "Nel periodo hai venduto {total} ({n} {lines}).",
		"sell_vs": "Rispetto al periodo precedente: {pct}.",
		"sell_vs_new": "Il periodo precedente non aveva vendite.",
		"sell_top": "Si vende di più: {name} ({amount}).",
		"sell_falling": "In calo: {name} ({pct}).",
		"sell_stopped": "Non si è più venduto: {name}.",
		"sell_rising": "In crescita: {name} ({pct}).",
		"supplier": "fornitore", "suppliers": "fornitori", "customer": "cliente", "customers": "clienti",
		"doc": "documento", "docs": "documenti", "line": "riga", "lines": "righe",
		"bucket": "{a}-{b} giorni", "bucket_open": "oltre {a} giorni", "not_due": "non ancora scaduto",
		"credits": "Hai anche {amount} di note di credito non utilizzate.",
		"advances": "Ci sono anche {amount} di anticipi non assegnati a fatture.",
		"held": "{amount} sono bloccati (fatture in sospeso, {n} {docs}) e non risultano né in ritardo né in scadenza.",
		"gap": "Il libro mastro non torna con le fatture: differenza di {amount} ({parties}). Sono scritture non collegate a fatture, ad esempio di prima nota.",
		"gap_party": "{party} {amount}",
		"party_owe": "A {party} devi {total}.", "party_owe_late": "{amount} sono scaduti da {days} giorni (il più vecchio).",
		"party_owed": "{party} ti deve {total}.", "party_none_owe": "Non devi niente a {party}.", "party_none_owed": "{party} non ti deve niente.",
		"party_next": "Prossima scadenza: {amount} il {date}.",
		"period": "Periodo: dal {a} al {b}.",
		"sell_item": "Di {name} hai venduto {amount} ({qty} pezzi) nel periodo.",
		"sell_item_none": "Di {name} non hai venduto niente nel periodo.",
		"sell_cust": "A {name} hai venduto {amount} nel periodo.",
		"sell_cust_none": "A {name} non hai venduto niente nel periodo.",
		"title_owe": "Cosa devo pagare", "title_owed": "Cosa mi devono", "title_late": "Cosa è in ritardo",
		"title_selling": "Cosa si vende", "title_upcoming": "Cosa scade a breve",
		"up_none": "Nei prossimi {days} giorni non scade niente.",
		"up_pay": "Da pagare entro {days} giorni: {amount} ({n} {docs}).",
		"up_recv": "Da incassare entro {days} giorni: {amount} ({n} {docs}).",
		"unknown": "Non ho capito la domanda. Prova con una di queste:",
		"no_period": "Periodo non valido.",
	},
	"en": {
		"owe_none": "You have no open payables to suppliers.",
		"owe_total": "You owe {total} to {n} {suppliers}.",
		"owe_overdue": "{amount} is already overdue ({n} {docs}).",
		"owe_ontime": "Nothing you owe is late.",
		"owe_soon": "{amount} falls due in the next {days} days.",
		"owed_none": "No customer owes you money right now.",
		"owed_total": "Customers owe you {total} ({n} {customers}).",
		"owed_overdue": "{amount} is already overdue ({n} {docs}).",
		"owed_ontime": "Nothing owed to you is late.",
		"late_none": "Nothing is late, neither to collect nor to pay.",
		"late_recv": "Late to collect: {amount} from {n} {customers}.",
		"late_pay": "Late to pay: {amount} to {n} {suppliers}.",
		"late_worst": "Oldest: {party}, {amount}, {days} days overdue.",
		"sell_none": "No sales in this period.",
		"sell_total": "In this period you sold {total} ({n} {lines}).",
		"sell_vs": "Compared with the previous period: {pct}.",
		"sell_vs_new": "The previous period had no sales.",
		"sell_top": "Best seller: {name} ({amount}).",
		"sell_falling": "Falling: {name} ({pct}).",
		"sell_stopped": "Stopped selling: {name}.",
		"sell_rising": "Rising: {name} ({pct}).",
		"supplier": "supplier", "suppliers": "suppliers", "customer": "customer", "customers": "customers",
		"doc": "document", "docs": "documents", "line": "line", "lines": "lines",
		"bucket": "{a}-{b} days", "bucket_open": "over {a} days", "not_due": "not yet due",
		"credits": "You also have {amount} of unused credit notes.",
		"advances": "There are also {amount} of advances not allocated to invoices.",
		"held": "{amount} is on hold (invoices on hold, {n} {docs}) and is counted as neither late nor due.",
		"gap": "The ledger does not match the invoices: difference of {amount} ({parties}). These are entries not linked to invoices, such as journal entries.",
		"gap_party": "{party} {amount}",
		"party_owe": "You owe {party} {total}.", "party_owe_late": "{amount} has been overdue for {days} days (the oldest).",
		"party_owed": "{party} owes you {total}.", "party_none_owe": "You owe {party} nothing.", "party_none_owed": "{party} owes you nothing.",
		"party_next": "Next due: {amount} on {date}.",
		"period": "Period: {a} to {b}.",
		"sell_item": "You sold {amount} of {name} ({qty} units) in the period.",
		"sell_item_none": "You sold nothing of {name} in the period.",
		"sell_cust": "You sold {amount} to {name} in the period.",
		"sell_cust_none": "You sold nothing to {name} in the period.",
		"title_owe": "What I owe", "title_owed": "What I'm owed", "title_late": "What's late",
		"title_selling": "What's selling", "title_upcoming": "What's due soon",
		"up_none": "Nothing falls due in the next {days} days.",
		"up_pay": "To pay within {days} days: {amount} ({n} {docs}).",
		"up_recv": "To collect within {days} days: {amount} ({n} {docs}).",
		"unknown": "I didn't understand the question. Try one of these:",
		"no_period": "Invalid period.",
	},
}


def tx(lang, key, **kw):
	table = T.get(lang) or T["en"]
	return table[key].format(**kw)


def pct_text(pct, lang):
	sign = "+" if pct > 0 else ""
	s = f"{pct:.1f}".replace(".", ",") if lang == "it" else f"{pct:.1f}"
	return f"{sign}{s}%"


# ------------------------------------------------------------------ debiti e crediti

def _bucket_label(lo, hi, lang):
	return tx(lang, "bucket", a=lo, b=hi) if hi else tx(lang, "bucket_open", a=lo)


def open_items(rows, as_of):
	"""Normalizza le righe e calcola i giorni di ritardo (positivo = scaduto)."""
	as_of = to_date(as_of)
	out = []
	for r in rows:
		amount = money(r.get("outstanding"))
		if amount == 0:
			continue
		due = to_date(r.get("due_date"))
		days = (as_of - due).days if due else 0  # senza scadenza: non in ritardo
		release = to_date(r.get("release_date"))
		held = bool(r.get("on_hold")) and (release is None or release > as_of)
		out.append(
			{"party": r.get("party") or "?", "voucher": r.get("voucher"), "due_date": due,
			 "outstanding": amount, "days_late": days, "held": held, "advance": bool(r.get("advance"))}
		)
	return out


def position(rows, as_of, soon_days=30):
	"""Esposizione aperta: totale, scaduto, fasce di ritardo, per controparte, in scadenza."""
	items = open_items(rows, as_of)
	debts = [i for i in items if i["outstanding"] > 0]
	credits = [i for i in items if i["outstanding"] < 0 and not i["advance"]]
	advances = [i for i in items if i["outstanding"] < 0 and i["advance"]]
	total = sum((i["outstanding"] for i in debts), Decimal(0))
	held = [i for i in debts if i["held"]]
	active = [i for i in debts if not i["held"]]  # i bloccati non sono ne' in ritardo ne' in scadenza: non si pagano
	late = [i for i in active if i["days_late"] > 0]
	soon = [i for i in active if -soon_days <= i["days_late"] <= 0]

	by_party = {}
	for i in debts:
		p = by_party.setdefault(i["party"], {"party": i["party"], "total": Decimal(0), "overdue": Decimal(0), "docs": 0, "max_days_late": 0})
		p["total"] += i["outstanding"]
		p["docs"] += 1
		if i["days_late"] > 0 and not i["held"]:
			p["overdue"] += i["outstanding"]
			p["max_days_late"] = max(p["max_days_late"], i["days_late"])
	parties = sorted(by_party.values(), key=lambda p: (-p["total"], p["party"]))

	buckets = []
	for lo, hi in BUCKETS:
		sel = [i for i in late if i["days_late"] >= lo and (hi is None or i["days_late"] <= hi)]
		buckets.append({"from": lo, "to": hi, "amount": sum((i["outstanding"] for i in sel), Decimal(0)), "docs": len(sel)})

	late_sorted = sorted(late, key=lambda i: (-i["days_late"], -i["outstanding"], str(i["voucher"])))
	return {
		"total": total,
		"docs": len(debts),
		"parties": parties,
		"overdue_total": sum((i["outstanding"] for i in late), Decimal(0)),
		"overdue_docs": len(late),
		"overdue_parties": len({i["party"] for i in late}),
		"held_total": sum((i["outstanding"] for i in held), Decimal(0)),
		"held_docs": len(held),
		"not_due_total": total - sum((i["outstanding"] for i in late), Decimal(0)) - sum((i["outstanding"] for i in held), Decimal(0)),
		"buckets": buckets,
		"worst": late_sorted[0] if late_sorted else None,
		"late_items": late_sorted,
		"soon_total": sum((i["outstanding"] for i in soon), Decimal(0)),
		"soon_docs": len(soon),
		"soon_days": soon_days,
		"credits_total": -sum((i["outstanding"] for i in credits), Decimal(0)),
		"advances_total": -sum((i["outstanding"] for i in advances), Decimal(0)),
		"net_by_party": _net_by_party(items),
	}


def _net_by_party(items):
	out = {}
	for i in items:
		out[i["party"]] = out.get(i["party"], Decimal(0)) + i["outstanding"]
	return out


def gap_with_ledger(position_data, gl_by_party, tolerance=Decimal("0.01")):
	"""Confronta il saldo per controparte del libro mastro con quello delle fatture (e anticipi).

	`gl_by_party`: {controparte: saldo} con segno "positivo = e' un debito/credito aperto" (gia' girato).
	Restituisce le controparti con differenza, per importo decrescente.
	"""
	net = position_data["net_by_party"]
	gaps = []
	for party in sorted(set(net) | set(gl_by_party)):
		diff = money(D(gl_by_party.get(party)) - net.get(party, Decimal(0)))
		if abs(diff) >= tolerance:
			gaps.append({"party": party, "gl": money(D(gl_by_party.get(party))), "invoices": money(net.get(party, Decimal(0))), "difference": diff})
	return sorted(gaps, key=lambda g: (-abs(g["difference"]), g["party"]))


def _extra_lines(p, lang, symbol, gl):
	lines = []
	if p["held_docs"]:
		lines.append(tx(lang, "held", amount=fmt_money(p["held_total"], lang, symbol), n=p["held_docs"], docs=tx(lang, plural(p["held_docs"], "doc", "docs"))))
	if p["credits_total"]:
		lines.append(tx(lang, "credits", amount=fmt_money(p["credits_total"], lang, symbol)))
	if p["advances_total"]:
		lines.append(tx(lang, "advances", amount=fmt_money(p["advances_total"], lang, symbol)))
	if gl is not None:
		p["ledger_gaps"] = gap_with_ledger(p, gl)
		if p["ledger_gaps"]:
			total = sum((g["difference"] for g in p["ledger_gaps"]), Decimal(0))
			names = ", ".join(tx(lang, "gap_party", party=g["party"], amount=fmt_money(g["difference"], lang, symbol)) for g in p["ledger_gaps"][:3])
			lines.append(tx(lang, "gap", amount=fmt_money(total, lang, symbol), parties=names))
	return lines


def answer_owe(payables, as_of, lang="en", symbol="", soon_days=30, gl=None):
	p = position(payables, as_of, soon_days)
	lines = []
	if p["docs"] == 0:
		lines.append(tx(lang, "owe_none"))
	else:
		n = len(p["parties"])
		lines.append(tx(lang, "owe_total", total=fmt_money(p["total"], lang, symbol), n=n, suppliers=tx(lang, plural(n, "supplier", "suppliers"))))
		if p["overdue_docs"]:
			lines.append(tx(lang, "owe_overdue", amount=fmt_money(p["overdue_total"], lang, symbol), n=p["overdue_docs"], docs=tx(lang, plural(p["overdue_docs"], "doc", "docs"))))
		else:
			lines.append(tx(lang, "owe_ontime"))
		if p["soon_docs"]:
			lines.append(tx(lang, "owe_soon", amount=fmt_money(p["soon_total"], lang, symbol), days=soon_days))
	lines += _extra_lines(p, lang, symbol, gl)
	return {"id": "owe", "title": tx(lang, "title_owe"), "lines": lines, "data": p}


def answer_owed(receivables, as_of, lang="en", symbol="", soon_days=30, gl=None):
	p = position(receivables, as_of, soon_days)
	lines = []
	if p["docs"] == 0:
		lines.append(tx(lang, "owed_none"))
	else:
		n = len(p["parties"])
		lines.append(tx(lang, "owed_total", total=fmt_money(p["total"], lang, symbol), n=n, customers=tx(lang, plural(n, "customer", "customers"))))
		if p["overdue_docs"]:
			lines.append(tx(lang, "owed_overdue", amount=fmt_money(p["overdue_total"], lang, symbol), n=p["overdue_docs"], docs=tx(lang, plural(p["overdue_docs"], "doc", "docs"))))
		else:
			lines.append(tx(lang, "owed_ontime"))
	lines += _extra_lines(p, lang, symbol, gl)
	return {"id": "owed", "title": tx(lang, "title_owed"), "lines": lines, "data": p}


def answer_late(receivables, payables, as_of, lang="en", symbol=""):
	r, p = position(receivables, as_of), position(payables, as_of)
	lines = []
	if r["overdue_docs"]:
		lines.append(tx(lang, "late_recv", amount=fmt_money(r["overdue_total"], lang, symbol), n=r["overdue_parties"], customers=tx(lang, plural(r["overdue_parties"], "customer", "customers"))))
		w = r["worst"]
		lines.append(tx(lang, "late_worst", party=w["party"], amount=fmt_money(w["outstanding"], lang, symbol), days=w["days_late"]))
	if p["overdue_docs"]:
		lines.append(tx(lang, "late_pay", amount=fmt_money(p["overdue_total"], lang, symbol), n=p["overdue_parties"], suppliers=tx(lang, plural(p["overdue_parties"], "supplier", "suppliers"))))
		w = p["worst"]
		lines.append(tx(lang, "late_worst", party=w["party"], amount=fmt_money(w["outstanding"], lang, symbol), days=w["days_late"]))
	if not lines:
		lines.append(tx(lang, "late_none"))
	return {"id": "late", "title": tx(lang, "title_late"), "lines": lines, "data": {"receivable": r, "payable": p}}


def answer_upcoming(receivables, payables, as_of, lang="en", symbol="", days=7):
	r, p = position(receivables, as_of, days), position(payables, as_of, days)
	lines = []
	if p["soon_docs"]:
		lines.append(tx(lang, "up_pay", days=days, amount=fmt_money(p["soon_total"], lang, symbol), n=p["soon_docs"], docs=tx(lang, plural(p["soon_docs"], "doc", "docs"))))
	if r["soon_docs"]:
		lines.append(tx(lang, "up_recv", days=days, amount=fmt_money(r["soon_total"], lang, symbol), n=r["soon_docs"], docs=tx(lang, plural(r["soon_docs"], "doc", "docs"))))
	if not lines:
		lines.append(tx(lang, "up_none", days=days))
	return {"id": "upcoming", "title": tx(lang, "title_upcoming"), "lines": lines, "data": {"receivable": r, "payable": p, "days": days}}


# ------------------------------------------------------------------ vendite

def _prev_period(start, end):
	length = (end - start).days + 1
	prev_end = start - timedelta(days=1)
	prev_start = prev_end - timedelta(days=length - 1)
	return prev_start, prev_end


def _sum_by(rows, key, a, b, label=None):
	out = {}
	for r in rows:
		d = to_date(r.get("date"))
		if d is None or d < a or d > b:
			continue
		k = r.get(key) or "?"
		e = out.setdefault(k, {"key": k, "name": (r.get(label) if label else None) or k, "amount": Decimal(0), "qty": Decimal(0), "lines": 0})
		e["amount"] += money(r.get("amount"))
		e["qty"] += D(r.get("qty"))
		e["lines"] += 1
	return out


def _change(now, before):
	if before > 0:
		return ((now - before) / before * 100).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
	return None


def sales_view(rows, start, end, top=TOP_N):
	start, end = to_date(start), to_date(end)
	if not start or not end or start > end:
		raise ValueError("invalid period")
	ps, pe = _prev_period(start, end)
	items_now, items_prev = _sum_by(rows, "item", start, end, "item_name"), _sum_by(rows, "item", ps, pe, "item_name")
	cust_now, cust_prev = _sum_by(rows, "customer", start, end), _sum_by(rows, "customer", ps, pe)
	total = sum((e["amount"] for e in items_now.values()), Decimal(0))
	prev_total = sum((e["amount"] for e in items_prev.values()), Decimal(0))

	def ranked(now, prev):
		out = []
		for k, e in sorted(now.items(), key=lambda kv: (-kv[1]["amount"], kv[0])):
			before = prev.get(k, {}).get("amount", Decimal(0))
			out.append({**e, "previous": before, "change_pct": _change(e["amount"], before), "share_pct": (e["amount"] / total * 100).quantize(Decimal("0.1")) if total > 0 else None})
		return out

	items = ranked(items_now, items_prev)
	customers = ranked(cust_now, cust_prev)
	falling = [i for i in items if i["change_pct"] is not None and i["change_pct"] <= -20 and i["previous"] >= 0]
	falling.sort(key=lambda i: (i["amount"] - i["previous"], i["key"]))
	rising = [i for i in items if i["change_pct"] is not None and i["change_pct"] >= 20]
	rising.sort(key=lambda i: (-(i["amount"] - i["previous"]), i["key"]))
	stopped = sorted((e for k, e in items_prev.items() if k not in items_now and e["amount"] > 0), key=lambda e: (-e["amount"], e["key"]))
	return {
		"period": (start, end), "previous_period": (ps, pe),
		"total": total, "previous_total": prev_total, "change_pct": _change(total, prev_total),
		"lines": sum(e["lines"] for e in items_now.values()),
		"items": items, "top_items": items[:top], "customers": customers, "top_customers": customers[:top],
		"falling": falling[:top], "rising": rising[:top], "stopped": stopped[:top],
	}


def answer_selling(sales, start, end, lang="en", symbol=""):
	v = sales_view(sales, start, end)
	lines = []
	if v["lines"] == 0:
		lines.append(tx(lang, "sell_none"))
	else:
		lines.append(tx(lang, "sell_total", total=fmt_money(v["total"], lang, symbol), n=v["lines"], lines=tx(lang, plural(v["lines"], "line", "lines"))))
		if v["change_pct"] is not None:
			lines.append(tx(lang, "sell_vs", pct=pct_text(v["change_pct"], lang)))
		elif v["previous_total"] == 0:
			lines.append(tx(lang, "sell_vs_new"))
		t = v["top_items"][0]
		lines.append(tx(lang, "sell_top", name=t["name"], amount=fmt_money(t["amount"], lang, symbol)))
		if v["rising"]:
			r = v["rising"][0]
			lines.append(tx(lang, "sell_rising", name=r["name"], pct=pct_text(r["change_pct"], lang)))
		if v["falling"]:
			f = v["falling"][0]
			lines.append(tx(lang, "sell_falling", name=f["name"], pct=pct_text(f["change_pct"], lang)))
		if v["stopped"]:
			lines.append(tx(lang, "sell_stopped", name=v["stopped"][0]["name"]))
	return {"id": "selling", "title": tx(lang, "title_selling"), "lines": lines, "data": v}


# ------------------------------------------------------------------ dal database alle righe

def build_open_rows(invoices, schedules, party_field):
	"""Trasforma fatture aperte (e le loro rate) in righe per `position`.

	Se la fattura ha un piano di pagamento coerente con il residuo, ogni rata diventa una riga con la sua
	scadenza; altrimenti (note di credito, pagamenti non assegnati alle rate) si usa il residuo della
	fattura con la scadenza della fattura, cosi' i totali restano esatti. Importi in valuta aziendale.
	"""
	by_parent = {}
	for s in schedules or []:
		by_parent.setdefault(s.get("parent"), []).append(s)
	rows = []
	for inv in invoices:
		rate = D(inv.get("conversion_rate")) or Decimal(1)
		outstanding = D(inv.get("outstanding_amount"))
		if outstanding == 0:
			continue
		party = inv.get(party_field) or inv.get("party")
		hold = {"on_hold": bool(inv.get("on_hold")), "release_date": inv.get("release_date")}
		sched = [s for s in by_parent.get(inv.get("name"), []) if D(s.get("outstanding")) != 0]
		if sched and money(sum((D(s["outstanding"]) for s in sched), Decimal(0))) == money(outstanding):
			for s in sched:
				rows.append({"party": party, "voucher": inv.get("name"), "due_date": s.get("due_date") or inv.get("due_date"), "outstanding": money(D(s["outstanding"]) * rate), **hold})
		else:
			rows.append({"party": party, "voucher": inv.get("name"), "due_date": inv.get("due_date"), "outstanding": money(outstanding * rate), **hold})
	return rows


def build_advance_rows(payments, party_field="party"):
	"""Pagamenti/incassi registrati ma non assegnati a fatture -> righe negative (anticipi).

	`payments`: {name, party, unallocated_amount, exchange_rate}; l'importo e' nella valuta del conto della controparte.
	"""
	rows = []
	for p in payments:
		amount = D(p.get("unallocated_amount"))
		if amount <= 0:
			continue
		rate = D(p.get("exchange_rate")) or Decimal(1)
		rows.append({"party": p.get(party_field) or p.get("party"), "voucher": p.get("name"), "due_date": None, "outstanding": -money(amount * rate), "advance": True})
	return rows


def gl_balances(entries, sign=1):
	"""Voci di libro mastro {party, debit, credit} -> {controparte: saldo}; sign=1 crediti verso clienti, -1 debiti."""
	out = {}
	for e in entries:
		party = e.get("party")
		if not party:
			continue
		out[party] = out.get(party, Decimal(0)) + sign * (D(e.get("debit")) - D(e.get("credit")))
	return {k: money(v) for k, v in out.items()}


def build_sales_rows(items):
	"""Righe di fattura di vendita -> righe per `sales_view` (importo netto in valuta aziendale)."""
	return [
		{"item": i.get("item_code") or i.get("item_name") or "?", "item_name": i.get("item_name") or i.get("item_code"),
		 "customer": i.get("customer"), "date": i.get("posting_date"), "qty": i.get("qty"), "amount": i.get("base_net_amount")}
		for i in items
	]


# ------------------------------------------------------------------ domanda in testo libero

def _norm(text):
	text = unicodedata.normalize("NFKD", str(text or "").lower())
	text = "".join(c for c in text if not unicodedata.combining(c))
	return re.sub(r"[^a-z0-9' ]+", " ", text)


# (id, [(regex, peso)]) -- regex su testo normalizzato, con confini di parola
INTENTS = (
	("owed", [(r"\bmi devono\b", 5), (r"\bmi deve\b", 5), (r"\bdevo incassare\b", 5), (r"\bowes? me\b", 5), (r"\b(am i|i am|i'm) owed\b", 5), (r"\bowed\b", 4), (r"\bdevono (pagare|darmi)", 5), (r"\bowe me\b", 5), (r"\bowed to me\b", 5), (r"\b(mi )?deve(no)? (pagare )?(i )?(clienti|soldi)", 3),
		(r"\bcrediti\b", 3), (r"\bda incassare\b", 4), (r"\bincass", 3), (r"\breceivables?\b", 4), (r"\bcollect\b", 3), (r"\bcustomers? owe", 5), (r"\bclienti\b", 1), (r"\bcustomers?\b", 1)]),
	("owe", [(r"\bdevo\b", 4), (r"\bdovrei pagare\b", 5), (r"\bdobbiamo\b", 3), (r"\bdebit[oi]\b", 4), (r"\bda pagare\b", 4), (r"\bpagare\b", 2), (r"\bfornitor[ei]\b", 2),
		(r"\bi owe\b", 5), (r"\bwhat do i owe\b", 5), (r"\bpayables?\b", 4), (r"\bto pay\b", 3), (r"\bsuppliers?\b", 2), (r"\bbills?\b", 2), (r"\bdebts?\b", 4)]),
	("late", [(r"\britard", 5), (r"\bscadut[aeio]\b", 4), (r"\bsolleciti?\b", 3), (r"\boverdue\b", 5), (r"\blate\b", 5), (r"\bpast due\b", 5), (r"\bin arretrato\b", 4), (r"\barretrat", 3)]),
	("upcoming", [(r"\bscad(e|ono|enza|enze)\b", 4), (r"\bprossim[aeio]\b", 3), (r"\bquesta settimana\b", 4), (r"\bdomani\b", 2), (r"\bdue soon\b", 5), (r"\bthis week\b", 4), (r"\bnext (week|days?)\b", 4), (r"\bcoming due\b", 5), (r"\bupcoming\b", 4)]),
	("selling", [(r"\bvend[eoi]", 4), (r"\bvendut[aeio]\b", 4), (r"\bvendita\b", 3), (r"\bvendite\b", 4), (r"\bselling\b", 5), (r"\bsell\b", 4), (r"\bsold\b", 4), (r"\bsales\b", 4),
		(r"\bbest ?sellers?\b", 5), (r"\bpiu venduti?\b", 5), (r"\bincass[oi] (del|di)\b", 0), (r"\bfatturato\b", 4), (r"\brevenue\b", 4), (r"\btop (prodotti|articoli|items?|products?)\b", 4),
		(r"\bprodott[oi]\b", 1), (r"\barticol[oi]\b", 1), (r"\bproducts?\b", 1), (r"\bitems?\b", 1)]),
)

SUGGESTIONS = {
	"it": ["Cosa devo pagare?", "Cosa mi devono i clienti?", "Cosa è in ritardo?", "Cosa scade questa settimana?", "Cosa si vende di più?"],
	"en": ["What do I owe?", "What am I owed?", "What's late?", "What's due this week?", "What's selling?"],
}


# parole che il classificatore capisce: servono a correggere refusi ("fornitoi", "vendiet")
VOCAB = (
	"fornitori", "fornitore", "clienti", "cliente", "ritardo", "scadute", "scaduta", "scaduti", "scade", "scadenza", "scadenze", "scadono", "scorsa", "scorso", "mese", "devono", "pagato", "pagata", "pagare", "incassare", "vendite", "venduto",
	"vendiamo", "vendo", "fatturato", "debiti", "crediti", "prodotti", "articoli", "settimana", "prossimi", "prossime",
	"suppliers", "customers", "overdue", "payables", "receivables", "selling", "revenue", "products", "upcoming", "owed", "week",
)


def _fix_typos(text):
	import difflib

	out = []
	for tok in text.split():
		if len(tok) >= 5 and tok not in VOCAB:
			m = [c for c in difflib.get_close_matches(tok, VOCAB, n=3, cutoff=0.82) if c[0] == tok[0]]  # stessa iniziale: meno falsi positivi
			tok = m[0] if m else tok
		out.append(tok)
	return " ".join(out)


def classify(text):
	"""Restituisce gli id di domanda riconosciuti, dal piu' probabile; [] se nessuno."""
	return classify_detail(text)[0]


def classify_detail(text):
	"""(id riconosciuti, lato "owe"/"owed" se la domanda e' "in ritardo" su una parte sola, altrimenti None)."""
	t = _fix_typos(_norm(text))
	scores = {}
	for qid, patterns in INTENTS:
		s = sum(w for rx, w in patterns if re.search(rx, t))
		if s:
			scores[qid] = s
	# "mi devono" contiene "devo": non e' un debito mio
	if scores.get("owed", 0) >= 5:
		scores.pop("owe", None)
	if not scores:
		return [], None
	best = max(scores.values())
	if best < 3:
		return [], None
	if "late" in scores:
		sides = {q: s for q, s in scores.items() if q in ("owe", "owed")}
		if sides:  # "clienti in ritardo" / "fornitori scaduti": la parola di parte decide
			top = max(sides.values())
			chosen = sorted(q for q, s in sides.items() if s == top)
			return chosen, (chosen[0] if len(chosen) == 1 else None)
	ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
	return [q for q, s in ranked if s >= best * 0.6], None


MONTHS = {
	"gennaio": 1, "febbraio": 2, "marzo": 3, "aprile": 4, "maggio": 5, "giugno": 6, "luglio": 7, "agosto": 8, "settembre": 9, "ottobre": 10, "novembre": 11, "dicembre": 12,
	"january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}


def _month_range(year, month):
	first = date(year, month, 1)
	nxt = date(year + (month == 12), month % 12 + 1, 1)
	return first, nxt - timedelta(days=1)


def parse_period(text, today):
	"""Periodo citato nella domanda -> (inizio, fine) oppure None. Frasi in italiano e inglese."""
	t = _norm(text)
	today = to_date(today)
	if re.search(r"\b(oggi|today)\b", t):
		return today, today
	if re.search(r"\b(ieri|yesterday)\b", t):
		y = today - timedelta(days=1)
		return y, y
	m = re.search(r"\b(?:ultim[oiae]|last|past)\s+(\d{1,3})\s+(giorni|giorno|days?|settimane|weeks?|mesi|months?)\b", t)
	if m:
		n, unit = int(m.group(1)), m.group(2)
		days = n * (7 if unit.startswith(("settiman", "week")) else 30 if unit.startswith(("mes", "month")) else 1)
		if n > 0:
			return today - timedelta(days=days - 1), today
	if re.search(r"\b(settimana scorsa|last week)\b", t):
		monday = today - timedelta(days=today.weekday() + 7)
		return monday, monday + timedelta(days=6)
	if re.search(r"\b(questa settimana|this week)\b", t):
		monday = today - timedelta(days=today.weekday())
		return monday, today
	if re.search(r"\b(mese scorso|last month|scorso mese)\b", t):
		first = today.replace(day=1) - timedelta(days=1)
		return _month_range(first.year, first.month)
	if re.search(r"\b(questo mese|this month|mese corrente)\b", t):
		return today.replace(day=1), today
	if re.search(r"\b(anno scorso|last year|scorso anno)\b", t):
		return date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)
	if re.search(r"\b(quest anno|quest'anno|this year|anno corrente|da inizio anno|year to date|ytd)\b", t):
		return date(today.year, 1, 1), today
	if re.search(r"\b(trimestre scorso|last quarter)\b", t):
		q = (today.month - 1) // 3
		y, q = (today.year, q - 1) if q > 0 else (today.year - 1, 3)
		return date(y, q * 3 + 1, 1), _month_range(y, q * 3 + 3)[1]
	if re.search(r"\b(questo trimestre|this quarter)\b", t):
		q = (today.month - 1) // 3
		return date(today.year, q * 3 + 1, 1), today
	for name, num in MONTHS.items():  # "a dicembre", "in march", "dicembre 2025"
		m = re.search(rf"\b{name}\b(?:\s+(\d{{4}}))?", t)
		if m:
			year = int(m.group(1)) if m.group(1) else (today.year if num <= today.month else today.year - 1)
			return _month_range(year, num)
	return None


# parole che non bastano da sole a indicare una controparte o un articolo ("cliente" non e' il nome di nessuno)
GENERIC_NAME_WORDS = frozenset(
	{"srl", "spa", "snc", "sas", "ltd", "llc", "inc", "gmbh", "the", "and", "per", "con", "del", "della", "dei", "srls", "sa", "di", "la", "il",
	 "cliente", "clienti", "fornitore", "fornitori", "articolo", "articoli", "prodotto", "prodotti", "customer", "customers", "supplier", "suppliers",
	 "item", "items", "product", "products", "ditta", "societa", "azienda", "company", "group", "gruppo", "test", "demo"}
) | frozenset(VOCAB)


def find_entities(text, names):
	"""Nomi noti (clienti, fornitori, articoli) citati nel testo: il piu' lungo vince, niente sovrapposizioni.

	`names`: lista di stringhe. Si accetta il nome intero o, se unico fra i nomi noti, una sua parola distintiva
	di almeno 4 lettere ("Rossi" per "Rossi Srl").
	"""
	t = " " + _norm(text) + " "
	norm = {n: _norm(n).strip() for n in names if n and _norm(n).strip()}
	hits = []
	for n, nn in norm.items():
		if f" {nn} " in t:
			hits.append((len(nn), n))
	generic = GENERIC_NAME_WORDS
	tokens = {}
	for n, nn in norm.items():
		for w in set(nn.split()):
			if len(w) >= 4 and w not in generic:
				tokens.setdefault(w, set()).add(n)
	if not hits:
		for w, owners in tokens.items():
			if len(owners) == 1 and f" {w} " in t:
				hits.append((len(w), next(iter(owners))))
	hits.sort(key=lambda h: (-h[0], h[1]))
	return [n for _, n in hits[:3]]


def run(question_id, data, as_of, lang="en", symbol="", period=None):
	"""Esegue una domanda note l'id; `data` ha le chiavi receivables, payables, sales."""
	if question_id == "owe":
		return answer_owe(data.get("payables", []), as_of, lang, symbol)
	if question_id == "owed":
		return answer_owed(data.get("receivables", []), as_of, lang, symbol)
	if question_id == "late":
		return answer_late(data.get("receivables", []), data.get("payables", []), as_of, lang, symbol)
	if question_id == "upcoming":
		return answer_upcoming(data.get("receivables", []), data.get("payables", []), as_of, lang, symbol)
	if question_id == "selling":
		if not period:
			raise ValueError("period required")
		return answer_selling(data.get("sales", []), period[0], period[1], lang, symbol)
	raise ValueError(f"unknown question {question_id!r}")


def answer_late_side(rows, as_of, lang="en", symbol="", side="owe"):
	""""Fornitori in ritardo" / "clienti in ritardo": solo lo scaduto di una parte, con le fasce e le controparti."""
	p = position(rows, as_of)
	kind = "owe" if side == "owe" else "owed"
	lines = []
	if not p["overdue_docs"]:
		lines.append(tx(lang, "owe_ontime" if side == "owe" else "owed_ontime"))
	else:
		key, noun = ("late_pay", "suppliers") if side == "owe" else ("late_recv", "customers")
		n = p["overdue_parties"]
		lines.append(tx(lang, key, amount=fmt_money(p["overdue_total"], lang, symbol), n=n, **{noun: tx(lang, plural(n, noun[:-1], noun))}))
		w = p["worst"]
		lines.append(tx(lang, "late_worst", party=w["party"], amount=fmt_money(w["outstanding"], lang, symbol), days=w["days_late"]))
	return {"id": "late_" + kind, "title": tx(lang, "title_late"), "lines": lines, "data": p}


def answer_party(rows, party, as_of, lang="en", symbol="", side="owe"):
	"""Quanto devo a un fornitore / quanto mi deve un cliente: totale, scaduto, prossima scadenza."""
	own = [r for r in rows if (r.get("party") or "?") == party]
	p = position(own, as_of, 3650)
	kind = "owe" if side == "owe" else "owed"
	lines = []
	if p["docs"] == 0:
		lines.append(tx(lang, f"party_none_{kind}", party=party))
	else:
		lines.append(tx(lang, f"party_{kind}", party=party, total=fmt_money(p["total"], lang, symbol)))
		if p["overdue_docs"]:
			lines.append(tx(lang, "owe_overdue" if side == "owe" else "owed_overdue", amount=fmt_money(p["overdue_total"], lang, symbol), n=p["overdue_docs"], docs=tx(lang, plural(p["overdue_docs"], "doc", "docs"))))
			lines.append(tx(lang, "party_owe_late", amount=fmt_money(p["worst"]["outstanding"], lang, symbol), days=p["worst"]["days_late"]))
		upcoming = sorted((i for i in open_items(own, as_of) if i["outstanding"] > 0 and i["days_late"] <= 0 and not i["held"] and i["due_date"]), key=lambda i: (i["due_date"], str(i["voucher"])))
		if upcoming:
			lines.append(tx(lang, "party_next", amount=fmt_money(upcoming[0]["outstanding"], lang, symbol), date=fmt_date(upcoming[0]["due_date"], lang)))
		if p["held_docs"]:
			lines.append(tx(lang, "held", amount=fmt_money(p["held_total"], lang, symbol), n=p["held_docs"], docs=tx(lang, plural(p["held_docs"], "doc", "docs"))))
	return {"id": "party_" + kind, "title": party, "lines": lines, "data": p}


def answer_sales_entity(sales, kind, name, start, end, lang="en", symbol=""):
	"""Vendite di un articolo ("item") o a un cliente ("customer") nel periodo."""
	v = sales_view(sales, start, end)
	pool = v["items"] if kind == "item" else v["customers"]
	hit = next((e for e in pool if e["key"] == name or e["name"] == name), None)
	lines = [tx(lang, "period", a=fmt_date(start, lang), b=fmt_date(end, lang))]
	if not hit:
		lines.append(tx(lang, "sell_item_none" if kind == "item" else "sell_cust_none", name=name))
	else:
		if kind == "item":
			lines.append(tx(lang, "sell_item", name=hit["name"], amount=fmt_money(hit["amount"], lang, symbol), qty=f"{hit['qty'].normalize():f}"))
		else:
			lines.append(tx(lang, "sell_cust", name=hit["name"], amount=fmt_money(hit["amount"], lang, symbol)))
		if hit["change_pct"] is not None:
			lines.append(tx(lang, "sell_vs", pct=pct_text(hit["change_pct"], lang)))
	return {"id": "sales_" + kind, "title": name, "lines": lines, "data": {"hit": hit, "period": (to_date(start), to_date(end))}}


def ask(text, data, as_of, lang="en", symbol="", period=None, names=None, gl=None):
	"""Risponde a una domanda scritta.

	`names`: {"suppliers": [...], "customers": [...], "items": [...]} per riconoscere "quanto devo a Rossi".
	`period`: periodo predefinito per le vendite; se la domanda ne cita uno ("a novembre", "ultimi 7 giorni") vince quello.
	`gl`: {"receivables": {parte: saldo}, "payables": {parte: saldo}} per il confronto con il libro mastro.
	"""
	names = names or {}
	text = text if isinstance(text, str) else ""
	asked = parse_period(text, as_of)
	used = asked or (period and (to_date(period[0]), to_date(period[1])))
	ids, late_side = classify_detail(text)
	sup, cus, itm = (find_entities(text, names.get(k, [])) for k in ("suppliers", "customers", "items"))
	answers = []
	if "selling" in ids or (itm and not ids):
		if used:
			if itm:
				answers += [answer_sales_entity(data.get("sales", []), "item", i, used[0], used[1], lang, symbol) for i in itm[:1]]
			elif cus:
				answers += [answer_sales_entity(data.get("sales", []), "customer", c, used[0], used[1], lang, symbol) for c in cus[:1]]
			else:
				answers.append(answer_selling(data.get("sales", []), used[0], used[1], lang, symbol))
			ids = [i for i in ids if i != "selling"]
	if sup and (not ids or "owe" in ids or "late" in ids):
		answers += [answer_party(data.get("payables", []), n, as_of, lang, symbol, "owe") for n in sup[:1]]
		ids = [i for i in ids if i not in ("owe", "late")] if sup else ids
	if cus and not any(a["id"] == "sales_customer" for a in answers) and (not ids or "owed" in ids or "late" in ids):
		answers += [answer_party(data.get("receivables", []), n, as_of, lang, symbol, "owed") for n in cus[:1]]
		ids = [i for i in ids if i not in ("owed", "late")]
	gl = gl or {}
	if late_side and not answers:  # "fornitori in ritardo": solo lo scaduto di quella parte
		rows = data.get("payables" if late_side == "owe" else "receivables", [])
		return {"understood": True, "answers": [answer_late_side(rows, as_of, lang, symbol, late_side)], "period": None}
	for i in ids:
		if i == "owe":
			answers.append(answer_owe(data.get("payables", []), as_of, lang, symbol, gl=gl.get("payables")))
		elif i == "owed":
			answers.append(answer_owed(data.get("receivables", []), as_of, lang, symbol, gl=gl.get("receivables")))
		else:
			answers.append(run(i, data, as_of, lang, symbol, used or period))
	if not answers:
		return {"understood": False, "message": tx(lang, "unknown"), "suggestions": SUGGESTIONS.get(lang, SUGGESTIONS["en"]), "answers": []}
	return {"understood": True, "answers": answers, "period": [str(used[0]), str(used[1])] if used else None}


def dashboard(data, as_of, start, end, lang="en", symbol="", gl=None):
	"""Tutte le risposte principali, per il pannello."""
	period, gl = (start, end), gl or {}
	out = []
	for i in ("owe", "owed", "late", "upcoming", "selling"):
		if i == "owe":
			out.append(answer_owe(data.get("payables", []), as_of, lang, symbol, gl=gl.get("payables")))
		elif i == "owed":
			out.append(answer_owed(data.get("receivables", []), as_of, lang, symbol, gl=gl.get("receivables")))
		else:
			out.append(run(i, data, as_of, lang, symbol, period))
	return out

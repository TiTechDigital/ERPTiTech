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
		out.append(
			{"party": r.get("party") or "?", "voucher": r.get("voucher"), "due_date": due,
			 "outstanding": amount, "days_late": days}
		)
	return out


def position(rows, as_of, soon_days=30):
	"""Esposizione aperta: totale, scaduto, fasce di ritardo, per controparte, in scadenza."""
	items = open_items(rows, as_of)
	debts = [i for i in items if i["outstanding"] > 0]
	credits = [i for i in items if i["outstanding"] < 0]
	total = sum((i["outstanding"] for i in debts), Decimal(0))
	late = [i for i in debts if i["days_late"] > 0]
	soon = [i for i in debts if -soon_days <= i["days_late"] <= 0]

	by_party = {}
	for i in debts:
		p = by_party.setdefault(i["party"], {"party": i["party"], "total": Decimal(0), "overdue": Decimal(0), "docs": 0, "max_days_late": 0})
		p["total"] += i["outstanding"]
		p["docs"] += 1
		if i["days_late"] > 0:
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
		"not_due_total": total - sum((i["outstanding"] for i in late), Decimal(0)),
		"buckets": buckets,
		"worst": late_sorted[0] if late_sorted else None,
		"late_items": late_sorted,
		"soon_total": sum((i["outstanding"] for i in soon), Decimal(0)),
		"soon_docs": len(soon),
		"soon_days": soon_days,
		"credits_total": -sum((i["outstanding"] for i in credits), Decimal(0)),
	}


def answer_owe(payables, as_of, lang="en", symbol="", soon_days=30):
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
	if p["credits_total"]:
		lines.append(tx(lang, "credits", amount=fmt_money(p["credits_total"], lang, symbol)))
	return {"id": "owe", "title": tx(lang, "title_owe"), "lines": lines, "data": p}


def answer_owed(receivables, as_of, lang="en", symbol="", soon_days=30):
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
	if p["credits_total"]:
		lines.append(tx(lang, "credits", amount=fmt_money(p["credits_total"], lang, symbol)))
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
		sched = [s for s in by_parent.get(inv.get("name"), []) if D(s.get("outstanding")) != 0]
		if sched and money(sum((D(s["outstanding"]) for s in sched), Decimal(0))) == money(outstanding):
			for s in sched:
				rows.append({"party": party, "voucher": inv.get("name"), "due_date": s.get("due_date") or inv.get("due_date"), "outstanding": money(D(s["outstanding"]) * rate)})
		else:
			rows.append({"party": party, "voucher": inv.get("name"), "due_date": inv.get("due_date"), "outstanding": money(outstanding * rate)})
	return rows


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


def classify(text):
	"""Restituisce gli id di domanda riconosciuti, dal piu' probabile; [] se nessuno."""
	t = _norm(text)
	scores = {}
	for qid, patterns in INTENTS:
		s = sum(w for rx, w in patterns if re.search(rx, t))
		if s:
			scores[qid] = s
	# "mi devono" contiene "devo": non e' un debito mio
	if scores.get("owed", 0) >= 5:
		scores.pop("owe", None)
	if not scores:
		return []
	best = max(scores.values())
	if best < 3:
		return []
	# "in ritardo" da solo vale per entrambe le parti; "late" + owe/owed restringe la domanda
	if "late" in scores:
		sides = {q: s for q, s in scores.items() if q in ("owe", "owed")}
		if sides:  # "clienti in ritardo" / "fornitori scaduti": la parola di parte decide
			top = max(sides.values())
			return sorted(q for q, s in sides.items() if s == top)
	ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
	return [q for q, s in ranked if s >= best * 0.6]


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


def ask(text, data, as_of, lang="en", symbol="", period=None):
	ids = classify(text)
	if not ids:
		return {"understood": False, "message": tx(lang, "unknown"), "suggestions": SUGGESTIONS.get(lang, SUGGESTIONS["en"]), "answers": []}
	return {"understood": True, "answers": [run(i, data, as_of, lang, symbol, period) for i in ids]}


def dashboard(data, as_of, start, end, lang="en", symbol=""):
	"""Tutte le risposte principali, per il pannello."""
	period = (start, end)
	return [run(i, data, as_of, lang, symbol, period) for i in ("owe", "owed", "late", "upcoming", "selling")]

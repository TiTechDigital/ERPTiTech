"""Abbinamento dei movimenti bancari alle fatture aperte (clienti e fornitori), in Python puro.

Va oltre l'abbinamento per nome esatto gia' presente in ERPNext: riconosce i numeri scritti in modo diverso nella
causale ("FT 12/2025", "fatt. n. 12 del ..."), i pagamenti cumulativi di piu' fatture, gli acconti, e non assegna
mai la stessa fattura a due movimenti. Ogni abbinamento ha una fiducia e i motivi; solo quelli molto sicuri e
non ambigui sono marcati `auto`: il resto va a una persona.
"""
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from difflib import SequenceMatcher
from itertools import combinations

TWO = Decimal("0.01")
AUTO_MIN = Decimal("0.90")
SUGGEST_MIN = Decimal("0.50")
MAX_SUBSET_POOL = 14


def q(v) -> Decimal:
	return Decimal(str(v or 0)).quantize(TWO, rounding=ROUND_HALF_UP)


def norm(text) -> str:
	return re.sub(r"[^A-Z0-9]", "", (text or "").upper())


def _words(text):
	return re.sub(r"[^A-Z0-9 ]", " ", (text or "").upper().replace(".", "")).split()


STOP = {"SRL", "SPA", "SNC", "SAS", "DI", "E", "C", "DITTA", "SOCIETA", "SOC", "COOP", "LTD", "GMBH", "SA", "THE", "DEL", "DELLA"}


def name_similarity(a, b) -> float:
	wa = [w for w in _words(a) if w not in STOP]
	wb = [w for w in _words(b) if w not in STOP]
	if not wa or not wb:
		return 0.0
	ja, jb = " ".join(sorted(wa)), " ".join(sorted(wb))
	whole = SequenceMatcher(None, ja, jb).ratio()
	overlap = len(set(wa) & set(wb)) / max(len(set(wa)), len(set(wb)))
	return max(whole, overlap)


def _flex(ref):
	"""Regex che accetta il riferimento con qualunque separatore tra i blocchi (SINV-2025-00012 = SINV 2025 00012)."""
	chunks = re.findall(r"[A-Za-z]+|\d+", ref or "")
	if len(norm(ref)) < 5 or not chunks:
		return None
	return r"(?<![A-Z0-9])" + r"[\s\-_/.]*".join(re.escape(c.upper()) for c in chunks) + r"(?![A-Z0-9])"


def number_variants(name, bill_no=None):
	"""Espressioni regolari con cui il numero di una fattura puo' comparire nella causale (testo in maiuscolo)."""
	pats = []
	for ref in (name, bill_no):
		p = _flex(ref)
		if p:
			pats.append(p)
		nums = re.findall(r"\d+", ref or "")
		year = next((n for n in nums if len(n) == 4 and 1990 <= int(n) <= 2100), None)
		seq = [n for n in nums if n != year]
		if seq and year:
			s = str(int(seq[-1]))
			# serve l'anno accanto al numero: "12/2025", "12-2025", "2025/12"
			pats.append(rf"(?<!\d){s}\s*[/\-.]\s*{year}(?!\d)")
			pats.append(rf"(?<!\d){year}\s*[/\-.]\s*0*{s}(?!\d)")
	return pats


def references_in(text, inv):
	"""True se la causale cita questa fattura."""
	flat = " ".join((text or "").upper().split())
	return any(re.search(p, flat) for p in number_variants(inv["name"], inv.get("bill_no")))


@dataclass
class Match:
	tx: str
	allocations: list  # [(nome fattura, importo)]
	confidence: Decimal
	reasons: list = field(default_factory=list)
	auto: bool = False
	partial: bool = False


def _tx_amount(tx):
	return q(tx.get("deposit")) or q(tx.get("withdrawal"))


def _is_deposit(tx):
	return q(tx.get("deposit")) > 0


def _days(a, b):
	a = a if isinstance(a, date) else date.fromisoformat(str(a))
	b = b if isinstance(b, date) else date.fromisoformat(str(b))
	return (a - b).days


def _party_score(tx, inv):
	score, why = Decimal(0), []
	iban = norm(tx.get("bank_party_iban"))
	if iban and iban == norm(inv.get("party_iban")):
		score += Decimal("0.35")
		why.append("IBAN uguale a quello dell'anagrafica")
	sim = max(name_similarity(tx.get("bank_party_name"), inv.get("party_name")), name_similarity(tx.get("description"), inv.get("party_name")) * 0.9)
	if sim >= 0.85:
		score += Decimal("0.20")
		why.append(f"nome simile ({sim:.0%})")
	elif sim >= 0.6:
		score += Decimal("0.08")
		why.append(f"nome in parte simile ({sim:.0%})")
	return score, why


def score_single(tx, inv):
	amount = _tx_amount(tx)
	out = q(inv["outstanding"])
	score, why = Decimal(0), []
	ref = references_in(f"{tx.get('reference_number') or ''} {tx.get('description') or ''}", inv)
	if ref:
		score += Decimal("0.55")
		why.append("numero fattura citato nella causale")
	if amount == out:
		score += Decimal("0.30")
		why.append("importo uguale al residuo")
	elif ref and amount < out:
		why.append("importo inferiore al residuo: acconto/pagamento parziale")
	elif amount > out:
		return Decimal(0), ["importo superiore al residuo"]
	ps, pw = _party_score(tx, inv)
	score += ps
	why += pw
	if tx.get("date") and inv.get("due_date"):
		late = _days(tx["date"], inv["due_date"])
		if abs(late) <= 10:
			score += Decimal("0.05")
			why.append("data vicina alla scadenza")
	if not ref and amount != out and not pw:
		return Decimal(0), []
	return min(score, Decimal("1")), why


def _same_direction(tx, inv):
	return (inv["doctype"] == "Sales Invoice") == _is_deposit(tx) and (not tx.get("currency") or not inv.get("currency") or tx["currency"] == inv["currency"])


def _subset(tx, invs):
	"""Pagamento cumulativo: unico gruppo di fatture dello stesso soggetto la cui somma e' l'importo."""
	amount = _tx_amount(tx)
	by_party = {}
	for i in invs:
		by_party.setdefault(i["party"], []).append(i)
	found = []
	for party, items in by_party.items():
		items = sorted(items, key=lambda i: (i.get("due_date") or "", i["name"]))[:MAX_SUBSET_POOL]
		for n in range(2, len(items) + 1):
			for combo in combinations(items, n):
				if sum(q(i["outstanding"]) for i in combo) == amount:
					found.append(combo)
	return found[0] if len(found) == 1 else None, len(found)


def match_one(tx, invoices):
	"""Migliori abbinamenti per un movimento, dal piu' al meno probabile."""
	pool = [i for i in invoices if _same_direction(tx, i) and q(i["outstanding"]) > 0]
	text = f"{tx.get('reference_number') or ''} {tx.get('description') or ''}"
	results = []
	cited = [i for i in pool if references_in(text, i)]
	amount = _tx_amount(tx)
	if len(cited) >= 2:
		total = sum(q(i["outstanding"]) for i in cited)
		if total == amount:
			ps = max((_party_score(tx, i)[0] for i in cited), default=Decimal(0))
			results.append(Match(tx["name"], [(i["name"], q(i["outstanding"])) for i in cited], min(Decimal("0.95") + ps / 10, Decimal(1)), [f"{len(cited)} fatture citate, somma = importo"]))
	for inv in pool:
		s, why = score_single(tx, inv)
		if s >= SUGGEST_MIN:
			alloc = min(amount, q(inv["outstanding"]))
			results.append(Match(tx["name"], [(inv["name"], alloc)], s, why, partial=alloc < q(inv["outstanding"])))
	if not results:
		combo, n = _subset(tx, pool)
		if combo:
			ps = max(_party_score(tx, i)[0] for i in combo)
			conf = Decimal("0.6") + ps
			results.append(Match(tx["name"], [(i["name"], q(i["outstanding"])) for i in combo], min(conf, Decimal("0.89")), ["somma di piu' fatture dello stesso soggetto = importo (unica combinazione)"]))
	results.sort(key=lambda m: (-m.confidence, [a[0] for a in m.allocations]))
	return results


def match_all(txs, invoices):
	"""Abbina un lotto di movimenti senza mai usare due volte lo stesso residuo."""
	left = {i["name"]: q(i["outstanding"]) for i in invoices}
	work = {i["name"]: dict(i) for i in invoices}
	proposals = []
	for tx in txs:
		cur = [dict(work[n], outstanding=left[n]) for n in work if left[n] > 0]
		res = match_one(tx, cur)
		if res:
			best = res[0]
			runner = res[1].confidence if len(res) > 1 else Decimal(0)
			best.auto = best.confidence >= AUTO_MIN and best.confidence - runner >= Decimal("0.2") and not best.partial
			proposals.append((tx, best, res))
		else:
			proposals.append((tx, None, []))
	# assegna prima i piu' sicuri; un residuo preso non si riusa
	order = sorted(range(len(proposals)), key=lambda k: -(proposals[k][1].confidence if proposals[k][1] else Decimal(-1)))
	final = {}
	for k in order:
		tx, best, res = proposals[k]
		chosen = None
		for m in res:
			if all(left[n] >= a for n, a in m.allocations):
				chosen = m
				break
		if chosen is None:
			final[k] = None
			continue
		if chosen is not best:
			chosen.auto = False  # ripiego: mai automatico
		for n, a in chosen.allocations:
			left[n] -= a
		final[k] = chosen
	return [(proposals[k][0]["name"], final.get(k)) for k in range(len(proposals))]

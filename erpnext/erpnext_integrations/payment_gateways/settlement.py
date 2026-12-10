"""Accredito (payout) dei gateway: verifica che incassi, commissioni e rimborsi diano l'importo arrivato in
banca, prepara la scrittura contabile e individua il movimento bancario corrispondente.

Il gateway accredita l'importo NETTO di molti incassi in un unico bonifico: senza questo passaggio la
riconciliazione bancaria non riesce a collegarlo alle fatture.
"""
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

TWO = Decimal("0.01")
KEYWORDS = {"stripe": ("STRIPE",), "paypal": ("PAYPAL", "PP *"), "sumup": ("SUMUP", "SUM UP")}


def q(v) -> Decimal:
	return Decimal(str(v)).quantize(TWO, rounding=ROUND_HALF_UP)


@dataclass
class Check:
	ok: bool
	expected_net: Decimal
	payout: Decimal
	difference: Decimal
	gross: Decimal
	fees: Decimal
	problems: list = field(default_factory=list)


def verify_payout(payout_amount, txs, currency, reserve=0) -> Check:
	"""`txs`: GatewayTx accreditati in questo payout (incassi, rimborsi, contestazioni). `reserve`: trattenuta del gateway."""
	problems = []
	gross = fees = net = Decimal(0)
	for t in txs:
		if t.currency != currency:
			problems.append(f"{t.id}: valuta {t.currency} diversa da {currency}")
			continue
		if t.status == "failed":
			problems.append(f"{t.id}: incasso fallito incluso nel payout")
			continue
		gross += t.gross
		fees += t.fee
		net += t.net
	expected = q(net) - q(reserve)
	diff = q(payout_amount) - expected
	if diff:
		problems.append(f"differenza di {diff} tra payout e somma dei netti")
	return Check(not problems, expected, q(payout_amount), diff, q(gross), q(fees), problems)


def journal_plan(payout_amount, txs, accounts: dict, reserve=0):
	"""Scrittura contabile del payout, sempre in pareggio.

	accounts: bank, clearing (conto d'appoggio del gateway), fees (commissioni), reserve (trattenute, facoltativo).
	Dare banca = payout; dare commissioni = commissioni totali; avere clearing = lordo (incassi - rimborsi).
	"""
	chk = verify_payout(payout_amount, txs, txs[0].currency if txs else "EUR", reserve)
	if not chk.ok:
		raise ValueError("payout non quadra: " + "; ".join(chk.problems))
	lines = [(accounts["bank"], q(payout_amount), Decimal(0))]
	if chk.fees:
		lines.append((accounts["fees"], chk.fees, Decimal(0)))
	if q(reserve):
		lines.append((accounts["reserve"], q(reserve), Decimal(0)))
	lines.append((accounts["clearing"], Decimal(0), chk.gross))
	debit = sum(l[1] for l in lines)
	credit = sum(l[2] for l in lines)
	if debit != credit:
		raise ValueError(f"scrittura non in pareggio: dare {debit}, avere {credit}")
	return lines


def find_bank_deposit(gateway, payout_amount, arrival: date, bank_txs, window_days=5):
	"""Movimento bancario del payout: stesso importo, entro `window_days` dall'arrivo, con il nome del gateway nella
	causale se presente. Ritorna il movimento solo se e' uno solo."""
	amount = q(payout_amount)
	keys = KEYWORDS.get(gateway, ())
	cands = []
	for b in bank_txs:
		if q(b.get("deposit", 0)) != amount:
			continue
		d = b["date"] if isinstance(b["date"], date) else date.fromisoformat(b["date"])
		if not (arrival - timedelta(days=1) <= d <= arrival + timedelta(days=window_days)):
			continue
		text = f"{b.get('description', '')} {b.get('bank_party_name', '')}".upper()
		cands.append((any(k in text for k in keys), b))
	named = [b for named, b in cands if named]
	pool = named or [b for _, b in cands]
	return pool[0] if len(pool) == 1 else None

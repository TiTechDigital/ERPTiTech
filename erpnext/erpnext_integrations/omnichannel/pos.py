"""Cassa (POS) che condivide la giacenza con Stokka: vendite idempotenti anche dopo un periodo offline,
IVA scorporata, resi, chiusura di giornata.

Regola chiave: alla cassa il pezzo e' gia' in mano al cliente, quindi una vendita NON si rifiuta mai per
mancanza di giacenza: si registra, si impegna il pezzo (`force`) e la differenza finisce tra gli
scostamenti da riconciliare con un inventario/rettifica in Stokka.
Python puro; la parte Frappe (POS Invoice) e' un callback iniettato.
"""
import hashlib
import json
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

try:
	from erpnext.erpnext_integrations.omnichannel.availability import StockError
except ImportError:  # esecuzione standalone senza Frappe
	from availability import StockError

TWO = Decimal("0.01")
METHODS = {"cash", "card", "electronic", "voucher"}


def money(v) -> Decimal:
	return Decimal(str(v)).quantize(TWO, rounding=ROUND_HALF_UP)


@dataclass
class SaleLine:
	sku: str
	qty: int
	unit_gross: Decimal  # prezzo IVA inclusa
	vat_rate: Decimal  # %
	discount_pct: Decimal = Decimal(0)

	@property
	def gross(self):
		return money(Decimal(str(self.unit_gross)) * self.qty * (1 - Decimal(str(self.discount_pct)) / 100))


@dataclass
class Sale:
	id: str  # UUID generato dalla cassa: chiave di idempotenza
	till: str
	number: int  # progressivo della cassa, senza buchi
	timestamp: str
	lines: list
	payments: list  # [(metodo, importo)]
	cashier: str = ""
	refund_of: str | None = None  # id della vendita originale se e' un reso (le quantita' sono positive)
	restock: bool = True

	@property
	def total(self):
		return sum((l.gross for l in self.lines), Decimal(0))

	@property
	def paid(self):
		return sum((money(a) for _, a in self.payments), Decimal(0))

	def vat_breakdown(self):
		"""{aliquota: (imponibile, imposta)}: si scorpora sul totale per aliquota, non riga per riga."""
		by = {}
		for l in self.lines:
			by[Decimal(str(l.vat_rate))] = by.get(Decimal(str(l.vat_rate)), Decimal(0)) + l.gross
		out = {}
		for r, gross in sorted(by.items()):
			net = money(gross / (1 + r / 100))
			out[r] = (net, gross - net)
		return out

	def fingerprint(self):
		data = [self.till, self.number, [(l.sku, l.qty, str(l.unit_gross), str(l.vat_rate), str(l.discount_pct)) for l in self.lines], [(m, str(money(a))) for m, a in self.payments], self.refund_of]
		return hashlib.sha256(json.dumps(data).encode()).hexdigest()

	def validate(self):
		errs = []
		if not self.id:
			errs.append("vendita senza id")
		if not self.lines:
			errs.append("vendita senza righe")
		for i, l in enumerate(self.lines, 1):
			if not l.sku:
				errs.append(f"riga {i}: SKU mancante")
			if not isinstance(l.qty, int) or l.qty <= 0:
				errs.append(f"riga {i}: quantita' non valida")
			if Decimal(str(l.unit_gross)) < 0 or not 0 <= Decimal(str(l.discount_pct)) <= 100:
				errs.append(f"riga {i}: prezzo o sconto non validi")
			if not 0 <= Decimal(str(l.vat_rate)) <= 30:
				errs.append(f"riga {i}: aliquota IVA non valida")
		for m, a in self.payments:
			if m not in METHODS:
				errs.append(f"metodo di pagamento sconosciuto: {m}")
			if money(a) <= 0:
				errs.append("importo di pagamento non positivo")
		if self.lines and self.total > 0:
			if self.paid < self.total:
				errs.append(f"pagato {self.paid} inferiore al totale {self.total}")
			cash = sum((money(a) for m, a in self.payments if m == "cash"), Decimal(0))
			if self.paid - self.total > cash:
				errs.append("il resto eccede i contanti incassati")
		return errs


@dataclass
class Result:
	sale_id: str
	status: str  # applied | duplicate | rejected | conflict
	detail: str = ""
	erp_doc: str = ""


class PosServer:
	"""Riceve le vendite dalle casse (anche a gruppi, anche piu' volte) e le applica una sola volta."""

	def __init__(self, ledger, create_invoice, create_return=None, known_sku=lambda s: True):
		self.ledger, self.create_invoice, self.create_return, self.known_sku = ledger, create_invoice, create_return, known_sku
		self.applied = {}  # id -> (fingerprint, erp_doc, Sale)
		self.returned = {}  # id vendita originale -> {sku: qty gia' resa}

	def sync(self, sales):
		return [self._one(s) for s in sorted(sales, key=lambda s: (s.till, s.number))]

	def _one(self, sale: Sale) -> Result:
		prev = self.applied.get(sale.id)
		if prev:
			if prev[0] != sale.fingerprint():
				return Result(sale.id, "conflict", "stesso id con contenuto diverso", prev[1])
			return Result(sale.id, "duplicate", "", prev[1])
		errs = sale.validate()
		errs += [f"SKU sconosciuto: {l.sku}" for l in sale.lines if not self.known_sku(l.sku)]
		if sale.refund_of:
			errs += self._refund_errors(sale)
		if errs:
			return Result(sale.id, "rejected", "; ".join(errs))
		try:
			if sale.refund_of:
				if not self.create_return:
					return Result(sale.id, "rejected", "resi non configurati")
				doc = self.create_return(sale)
				done = self.returned.setdefault(sale.refund_of, {})
				for l in sale.lines:
					done[l.sku] = done.get(l.sku, 0) + l.qty
			else:
				doc = self.create_invoice(sale)
				for l in sale.lines:
					ref = f"pos:{sale.id}:{l.sku}"
					self.ledger.reserve(ref, l.sku, l.qty, "pos", force=True)
					self.ledger.confirm_out(ref, booked=False)
		except StockError as e:
			return Result(sale.id, "rejected", str(e))
		self.applied[sale.id] = (sale.fingerprint(), doc, sale)
		return Result(sale.id, "applied", "", doc)

	def _refund_errors(self, sale):
		orig = self.applied.get(sale.refund_of)
		if not orig:
			return [f"vendita originale {sale.refund_of} sconosciuta"]
		sold = {}
		for l in orig[2].lines:
			sold[l.sku] = sold.get(l.sku, 0) + l.qty
		out = []
		wanted = {}
		for l in sale.lines:
			wanted[l.sku] = wanted.get(l.sku, 0) + l.qty
		for sku, q in wanted.items():
			left = sold.get(sku, 0) - self.returned.get(sale.refund_of, {}).get(sku, 0)
			if q > left:
				out.append(f"{sku}: reso {q} ma restano {left} da rendere")
		return out

	def reconciliation(self):
		"""Vendite di cassa oltre la giacenza di Stokka: da sistemare con rettifica/inventario."""
		return self.ledger.shortfalls()


def check_numbering(sales):
	"""Buchi nella numerazione per cassa: {cassa: [numeri mancanti]}."""
	by = {}
	for s in sales:
		by.setdefault(s.till, set()).add(s.number)
	return {t: [n for n in range(min(ns), max(ns) + 1) if n not in ns] for t, ns in by.items() if any(n not in ns for n in range(min(ns), max(ns) + 1))}


def close_day(sales, opening_float=0, counted_cash=None):
	"""Chiusura di cassa. I resi sottraggono. Ritorna totali per metodo, IVA, contanti attesi e differenza."""
	by_method, vat = {}, {}
	for s in sales:
		sign = -1 if s.refund_of else 1
		# il resto non e' incasso: si toglie dai contanti
		change = max(Decimal(0), s.paid - s.total)
		for m, a in s.payments:
			v = money(a) - (change if m == "cash" else 0)
			by_method[m] = by_method.get(m, Decimal(0)) + sign * v
		for r, (net, tax) in s.vat_breakdown().items():
			cur = vat.get(r, (Decimal(0), Decimal(0)))
			vat[r] = (cur[0] + sign * net, cur[1] + sign * tax)
	expected = money(opening_float) + by_method.get("cash", Decimal(0))
	out = {
		"by_method": by_method, "vat": vat, "gross": sum(by_method.values(), Decimal(0)),
		"expected_cash": expected, "gaps": check_numbering(sales),
	}
	if counted_cash is not None:
		out["counted_cash"] = money(counted_cash)
		out["difference"] = money(counted_cash) - expected
	return out

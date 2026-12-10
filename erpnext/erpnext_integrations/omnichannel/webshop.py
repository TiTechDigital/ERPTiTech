"""Negozio online (WooCommerce / Shopify): firme dei webhook, normalizzazione ordini, importazione
idempotente con prenotazione della giacenza, ripetizione dei tentativi e invio delle giacenze.

Python puro. Le forme dei JSON seguono la documentazione pubblica delle due piattaforme, ma NON sono
state provate contro un negozio reale: vedi omnichannel/README.md.
"""
import base64
import hashlib
import hmac
import json
import re
import time
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

try:
	from erpnext.erpnext_integrations.omnichannel.availability import Insufficient, StockError
except ImportError:  # esecuzione standalone senza Frappe
	from availability import Insufficient, StockError

TWO = Decimal("0.01")


def money(v) -> Decimal:
	return Decimal(str(v if v not in (None, "") else 0)).quantize(TWO, rounding=ROUND_HALF_UP)


class ShopError(Exception):
	"""Ordine o richiesta non valida: ritentare non serve."""


# ---------------------------------------------------------------- firme


def sign(body: bytes, secret: str) -> str:
	return base64.b64encode(hmac.new(secret.encode(), body, hashlib.sha256).digest()).decode()


def verify_signature(body: bytes, header: str | None, secret: str) -> bool:
	"""Woo (`X-WC-Webhook-Signature`) e Shopify (`X-Shopify-Hmac-Sha256`): base64 di HMAC-SHA256 del corpo."""
	if not secret or not header:
		return False
	return hmac.compare_digest(sign(body, secret), header.strip())


# ---------------------------------------------------------------- modello


@dataclass
class Line:
	sku: str
	qty: int
	unit_net: Decimal  # prezzo unitario IVA esclusa, dopo gli sconti di riga
	tax_rate: Decimal | None = None
	name: str = ""

	@property
	def net(self):
		return money(self.unit_net * self.qty)


@dataclass
class ShopOrder:
	channel: str
	external_id: str
	number: str
	status: str  # paid | pending | cancelled | refunded
	currency: str
	lines: list
	shipping_net: Decimal = Decimal(0)
	total_gross: Decimal = Decimal(0)
	customer: dict = field(default_factory=dict)
	shipping_address: dict = field(default_factory=dict)
	created: str = ""
	note: str = ""
	payment_method: str = ""

	@property
	def key(self):
		return f"{self.channel}:{self.external_id}"

	def fingerprint(self):
		data = [self.status, self.currency, str(self.total_gross), sorted((l.sku, l.qty, str(l.unit_net)) for l in self.lines)]
		return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()

	def validate(self):
		errs = []
		if not self.external_id:
			errs.append("ordine senza identificativo")
		if not re.fullmatch(r"[A-Z]{3}", self.currency or ""):
			errs.append(f"valuta non valida: {self.currency!r}")
		if not self.lines:
			errs.append("ordine senza righe")
		for i, l in enumerate(self.lines, 1):
			if not l.sku:
				errs.append(f"riga {i}: SKU mancante")
			if not isinstance(l.qty, int) or l.qty <= 0:
				errs.append(f"riga {i}: quantita' non valida")
			if l.unit_net < 0:
				errs.append(f"riga {i}: prezzo negativo")
		if not (self.customer.get("email") or self.customer.get("name")):
			errs.append("cliente senza nome ne' email")
		return errs


def _int_qty(v):
	d = Decimal(str(v))
	if d != d.to_integral_value():
		raise ShopError(f"quantita' non intera: {v}")
	return int(d)


def normalize_woocommerce(p: dict) -> ShopOrder:
	try:
		status = {"processing": "paid", "completed": "paid", "pending": "pending", "on-hold": "pending", "cancelled": "cancelled", "failed": "cancelled", "refunded": "refunded"}.get(p["status"], "pending")
		lines = []
		for li in p.get("line_items", []):
			qty = _int_qty(li["quantity"])
			total = Decimal(str(li.get("total", 0)))  # IVA esclusa, dopo sconti
			rate = None
			taxes = li.get("taxes") or []
			if taxes and total:
				rate = None  # l'aliquota va letta dalla classe fiscale dell'articolo in ERP
			lines.append(Line((li.get("sku") or "").strip(), qty, (total / qty) if qty else Decimal(0), rate, li.get("name", "")))
		ship = sum((Decimal(str(s.get("total", 0))) for s in p.get("shipping_lines", [])), Decimal(0))
		b, s = p.get("billing", {}), p.get("shipping", {}) or {}
		cust = {"email": (b.get("email") or "").strip().lower(), "name": f"{b.get('first_name', '')} {b.get('last_name', '')}".strip() or b.get("company", ""), "phone": b.get("phone", ""), "company": b.get("company", ""), "billing": b}
		return ShopOrder("woocommerce", str(p["id"]), str(p.get("number") or p["id"]), status, (p.get("currency") or "").upper(), lines, ship, money(p.get("total")), cust, s or b, p.get("date_created_gmt", ""), p.get("customer_note", ""), p.get("payment_method", ""))
	except (KeyError, TypeError, ValueError, ArithmeticError) as e:
		raise ShopError(f"ordine WooCommerce non leggibile: {e!r}") from e


def normalize_shopify(p: dict) -> ShopOrder:
	try:
		if p.get("cancelled_at"):
			status = "cancelled"
		else:
			status = {"paid": "paid", "partially_paid": "pending", "pending": "pending", "authorized": "pending", "refunded": "refunded", "voided": "cancelled", "partially_refunded": "paid"}.get(p.get("financial_status"), "pending")
		incl = bool(p.get("taxes_included"))
		lines = []
		for li in p.get("line_items", []):
			qty = _int_qty(li["quantity"])
			price = Decimal(str(li["price"]))
			disc = Decimal(str(li.get("total_discount", 0))) / qty if qty else Decimal(0)
			rate = None
			tl = li.get("tax_lines") or []
			if tl:
				rate = (Decimal(str(tl[0]["rate"])) * 100).quantize(TWO)
			unit = price - disc
			if incl and rate is not None:
				unit = unit / (1 + rate / 100)
			lines.append(Line((li.get("sku") or "").strip(), qty, unit, rate, li.get("title", "")))
		ship = sum((Decimal(str(s.get("price", 0))) for s in p.get("shipping_lines", [])), Decimal(0))
		c, sa = p.get("customer") or {}, p.get("shipping_address") or {}
		cust = {"email": (p.get("email") or c.get("email") or "").strip().lower(), "name": f"{c.get('first_name', '')} {c.get('last_name', '')}".strip() or sa.get("name", ""), "phone": p.get("phone") or c.get("phone") or "", "company": (p.get("billing_address") or {}).get("company", ""), "billing": p.get("billing_address") or {}}
		return ShopOrder("shopify", str(p["id"]), str(p.get("name") or p["id"]), status, (p.get("currency") or "").upper(), lines, ship, money(p.get("total_price")), cust, sa, p.get("created_at", ""), p.get("note") or "", ",".join(p.get("payment_gateway_names") or []))
	except (KeyError, TypeError, ValueError, ArithmeticError) as e:
		raise ShopError(f"ordine Shopify non leggibile: {e!r}") from e


NORMALIZERS = {"woocommerce": normalize_woocommerce, "shopify": normalize_shopify}


# ---------------------------------------------------------------- importazione


@dataclass
class Record:
	key: str
	state: str = "received"  # received | imported | failed | dead | cancelled | ignored
	fingerprint: str = ""
	attempts: int = 0
	next_try: float = 0.0
	error: str = ""
	erp_order: str = ""


class Importer:
	"""Porta gli ordini del negozio in ERP una volta sola.

	`store`: dict key -> Record (in Frappe: un DocType). `create_order(order) -> nome ordine ERP`.
	`mapped(sku) -> bool` dice se lo SKU esiste in ERP/Stokka. Gli ordini non pagati non si importano
	(`import_unpaid=True` per bonifico/contrassegno).
	"""

	MAX_ATTEMPTS = 6

	def __init__(self, ledger, create_order, mapped, store=None, import_unpaid=False, clock=time.time, hold_ttl=3600):
		self.ledger, self.create_order, self.mapped = ledger, create_order, mapped
		self.store = {} if store is None else store
		self.import_unpaid, self.clock, self.hold_ttl = import_unpaid, clock, hold_ttl

	@staticmethod
	def backoff(attempts):
		return min(3600, 30 * 2 ** (attempts - 1))

	def handle(self, order: ShopOrder) -> Record:
		rec = self.store.setdefault(order.key, Record(order.key))
		fp = order.fingerprint()
		if rec.state in ("imported", "cancelled") and rec.fingerprint:
			if order.status == "cancelled" and rec.state == "imported":
				self._release(order)  # se ancora prenotato; l'ordine ERP va annullato a mano
				rec.state, rec.error = "cancelled", "ordine annullato nel negozio dopo l'importazione: annullare l'ordine ERP " + rec.erp_order
				return rec
			if fp != rec.fingerprint and order.status != "cancelled":
				rec.error = "l'ordine nel negozio e' cambiato dopo l'importazione: verificare a mano"
			return rec
		if order.status == "cancelled":
			self._release(order)
			rec.state, rec.fingerprint = "cancelled", fp
			return rec
		if order.status in ("pending", "refunded") and not (self.import_unpaid and order.status == "pending"):
			rec.state, rec.fingerprint, rec.error = "ignored", fp, f"stato '{order.status}': non importato"
			return rec
		if rec.state in ("failed", "dead") and rec.next_try > self.clock() and rec.state == "failed":
			return rec  # troppo presto per riprovare
		errs = order.validate()
		missing = [l.sku for l in order.lines if l.sku and not self.mapped(l.sku)]
		if missing:
			errs.append("SKU sconosciuti: " + ", ".join(missing))
		if errs:
			return self._fail(rec, "; ".join(errs), order, permanent=True)
		try:
			held = []
			for l in order.lines:
				ref = f"{order.key}:{l.sku}"
				self.ledger.reserve(ref, l.sku, l.qty, order.channel, ttl=self.hold_ttl, force=order.status == "paid")
				held.append(ref)
			name = self.create_order(order)
			for ref in held:
				self.ledger.pin(ref)
		except Insufficient as e:
			return self._fail(rec, f"giacenza insufficiente: {e}", order, keep_holds=False)
		except (StockError, ShopError) as e:
			return self._fail(rec, str(e), order, permanent=True)
		except Exception as e:  # errore temporaneo (database, rete): ritenta
			return self._fail(rec, f"errore temporaneo: {e!r}", order)
		rec.state, rec.fingerprint, rec.error, rec.erp_order = "imported", fp, "", name
		return rec

	def _release(self, order):
		for l in order.lines:
			self.ledger.release(f"{order.key}:{l.sku}")

	def _fail(self, rec, msg, order, permanent=False, keep_holds=False):
		for l in order.lines:
			self.ledger.release(f"{order.key}:{l.sku}")
		rec.attempts += 1
		rec.error, rec.fingerprint = msg, order.fingerprint()
		if permanent or rec.attempts >= self.MAX_ATTEMPTS:
			rec.state = "dead"
		else:
			rec.state, rec.next_try = "failed", self.clock() + self.backoff(rec.attempts)
		return rec

	def due(self):
		now = self.clock()
		return [r.key for r in self.store.values() if r.state == "failed" and r.next_try <= now]


# ---------------------------------------------------------------- giacenze verso il negozio


class StockPusher:
	"""Calcola cosa mandare al negozio: solo le giacenze cambiate, a blocchi."""

	def __init__(self, ledger, channel, batch=100):
		self.ledger, self.channel, self.batch = ledger, channel, batch
		self.last_pushed = {}

	def plan(self, skus=None, full=False):
		snap = self.ledger.snapshot(self.channel)
		if skus is not None:
			snap = {s: snap.get(s, 0) for s in skus}
		changes = [(s, q) for s, q in sorted(snap.items()) if full or self.last_pushed.get(s) != q]
		return [changes[i : i + self.batch] for i in range(0, len(changes), self.batch)]

	def mark_pushed(self, batch):
		for s, q in batch:
			self.last_pushed[s] = q

	def run(self, send, **kw):
		"""send(batch) -> None, solleva eccezione se fallisce. Ritorna (inviati, blocchi_falliti)."""
		sent, failed = 0, []
		for batch in self.plan(**kw):
			try:
				send(batch)
			except Exception as e:  # il blocco resta da rimandare
				failed.append((batch, repr(e)))
				continue
			self.mark_pushed(batch)
			sent += len(batch)
		return sent, failed

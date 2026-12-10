"""Normalizzazione degli eventi di Stripe, PayPal e SumUp in un'unica forma, con importi in Decimal.

Le forme dei JSON seguono la documentazione pubblica dei tre servizi; NON sono state provate contro eventi
reali. Gli importi sono sempre positivi per un incasso e negativi per un rimborso/contestazione.
"""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal

ZERO_DECIMAL = {"BIF", "CLP", "DJF", "GNF", "JPY", "KMF", "KRW", "MGA", "PYG", "RWF", "UGX", "VND", "VUV", "XAF", "XOF", "XPF"}
THREE_DECIMAL = {"BHD", "JOD", "KWD", "OMR", "TND"}


class EventError(Exception):
	pass


@dataclass
class GatewayTx:
	gateway: str
	id: str
	kind: str  # payment | refund | dispute | payout
	status: str  # succeeded | pending | failed
	gross: Decimal
	currency: str
	fee: Decimal = Decimal(0)
	reference: str = ""  # numero fattura/ordine che l'esercente ha passato al gateway
	email: str = ""
	created: str = ""
	payout_id: str = ""
	parent_id: str = ""  # per rimborsi/contestazioni: id dell'incasso originale
	extra: dict = field(default_factory=dict)

	@property
	def net(self):
		return self.gross - self.fee if self.gross >= 0 else self.gross + self.fee


def minor(amount, currency: str) -> Decimal:
	"""Importo in unita' minori (Stripe) -> Decimal in unita' maggiori."""
	cur = (currency or "").upper()
	if not isinstance(amount, int | str) or isinstance(amount, bool):
		raise EventError(f"importo non valido: {amount!r}")
	d = Decimal(str(amount))
	if d != d.to_integral_value():
		raise EventError(f"importo non intero: {amount!r}")
	places = 0 if cur in ZERO_DECIMAL else 3 if cur in THREE_DECIMAL else 2
	return d.scaleb(-places)


def _ts(v) -> str:
	return datetime.fromtimestamp(int(v), timezone.utc).isoformat() if v else ""


def _cur(v):
	c = (v or "").upper()
	if len(c) != 3 or not c.isalpha():
		raise EventError(f"valuta non valida: {v!r}")
	return c


# ---------------------------------------------------------------- Stripe


def stripe(event: dict) -> GatewayTx | None:
	"""Ritorna None per gli eventi che non ci interessano."""
	try:
		t, o = event["type"], event["data"]["object"]
		if t in ("payment_intent.succeeded", "payment_intent.payment_failed"):
			cur = _cur(o["currency"])
			ok = t.endswith("succeeded")
			amount = o.get("amount_received") if ok else o["amount"]
			meta = o.get("metadata") or {}
			bt = o.get("latest_charge")
			fee = Decimal(0)
			if isinstance(bt, dict) and isinstance(bt.get("balance_transaction"), dict):
				fee = minor(bt["balance_transaction"]["fee"], cur)
			return GatewayTx("stripe", o["id"], "payment", "succeeded" if ok else "failed", minor(amount, cur), cur, fee,
				meta.get("invoice") or meta.get("order") or meta.get("reference") or "", (o.get("receipt_email") or "").lower(), _ts(o.get("created")), extra={"charge": bt if isinstance(bt, str) else (bt or {}).get("id", "")})
		if t == "charge.refunded":
			cur = _cur(o["currency"])
			return GatewayTx("stripe", event["id"], "refund", "succeeded", -minor(o["amount_refunded"], cur), cur, parent_id=o.get("payment_intent") or o["id"], created=_ts(event.get("created")))
		if t == "charge.dispute.created":
			cur = _cur(o["currency"])
			return GatewayTx("stripe", o["id"], "dispute", "pending", -minor(o["amount"], cur), cur, parent_id=o.get("payment_intent") or o.get("charge", ""), created=_ts(o.get("created")))
		if t == "payout.paid":
			cur = _cur(o["currency"])
			return GatewayTx("stripe", o["id"], "payout", "succeeded", minor(o["amount"], cur), cur, created=_ts(o.get("arrival_date")))
		return None
	except (KeyError, TypeError) as e:
		raise EventError(f"evento Stripe non leggibile: {e!r}") from e


# ---------------------------------------------------------------- PayPal


def _money(node, key="value") -> Decimal:
	try:
		return Decimal(str(node[key]))
	except (KeyError, TypeError, ArithmeticError) as e:
		raise EventError(f"importo PayPal non valido: {node!r}") from e


def paypal(event: dict) -> GatewayTx | None:
	try:
		t, r = event["event_type"], event["resource"]
		if t in ("PAYMENT.CAPTURE.COMPLETED", "PAYMENT.CAPTURE.DENIED", "PAYMENT.CAPTURE.PENDING"):
			cur = _cur(r["amount"]["currency_code"])
			bd = r.get("seller_receivable_breakdown") or {}
			fee = _money(bd["paypal_fee"]) if bd.get("paypal_fee") else Decimal(0)
			status = {"COMPLETED": "succeeded", "DENIED": "failed"}.get(t.rsplit(".", 1)[1], "pending")
			return GatewayTx("paypal", r["id"], "payment", status, _money(r["amount"]), cur, fee, r.get("invoice_id") or r.get("custom_id") or "", "", r.get("create_time", ""))
		if t == "PAYMENT.CAPTURE.REFUNDED":
			cur = _cur(r["amount"]["currency_code"])
			parent = ""
			for link in r.get("links", []):
				if link.get("rel") == "up":
					parent = link["href"].rstrip("/").rsplit("/", 1)[-1]
			bd = r.get("seller_payable_breakdown") or {}
			fee = _money(bd["paypal_fee"]) if bd.get("paypal_fee") else Decimal(0)
			return GatewayTx("paypal", r["id"], "refund", "succeeded", -_money(r["amount"]), cur, fee, r.get("invoice_id", ""), parent_id=parent, created=r.get("create_time", ""))
		if t == "CUSTOMER.DISPUTE.CREATED":
			amt = r["dispute_amount"]
			ids = [x.get("seller_transaction_id", "") for x in r.get("disputed_transactions", [])]
			return GatewayTx("paypal", r["dispute_id"], "dispute", "pending", -_money(amt), _cur(amt["currency_code"]), parent_id=ids[0] if ids else "", created=r.get("create_time", ""))
		return None
	except (KeyError, TypeError) as e:
		raise EventError(f"evento PayPal non leggibile: {e!r}") from e


# ---------------------------------------------------------------- SumUp


def sumup_checkout(checkout: dict) -> GatewayTx:
	"""`checkout` e' la risposta dell'API (non l'avviso del webhook). Importi in unita' maggiori."""
	try:
		status = {"PAID": "succeeded", "PENDING": "pending", "FAILED": "failed"}.get(checkout["status"], "pending")
		tx = (checkout.get("transactions") or [{}])[0]
		fee = Decimal(str(tx["fee_amount"])) if tx.get("fee_amount") is not None else Decimal(0)
		return GatewayTx("sumup", str(tx.get("id") or checkout["id"]), "payment", status, Decimal(str(checkout["amount"])), _cur(checkout["currency"]), fee, checkout.get("checkout_reference", ""), "", checkout.get("date", ""), extra={"transaction_code": tx.get("transaction_code", "")})
	except (KeyError, TypeError, ArithmeticError) as e:
		raise EventError(f"checkout SumUp non leggibile: {e!r}") from e

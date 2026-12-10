"""Verifica dei webhook di Stripe e PayPal; SumUp si conferma richiedendo l'oggetto all'API.

Python puro (PayPal usa `cryptography` se installata). Verificato con coppie firma/messaggio costruite
nei test, NON contro eventi reali dei tre servizi.
"""
import base64
import hashlib
import hmac
import re
import time
import zlib
from urllib.parse import urlparse

STRIPE_TOLERANCE = 300  # secondi


class SignatureError(Exception):
	pass


# ---------------------------------------------------------------- Stripe


def stripe_sign(payload: bytes, secret: str, timestamp: int) -> str:
	mac = hmac.new(secret.encode(), str(timestamp).encode() + b"." + payload, hashlib.sha256).hexdigest()
	return f"t={timestamp},v1={mac}"


def verify_stripe(payload: bytes, header: str | None, secret: str, now: float | None = None, tolerance: int = STRIPE_TOLERANCE):
	"""Header `Stripe-Signature: t=...,v1=...[,v1=...]`. Solleva SignatureError se non valida o scaduta."""
	if not secret or not header:
		raise SignatureError("firma o segreto mancante")
	parts = [p.split("=", 1) for p in header.split(",") if "=" in p]
	ts = [v for k, v in parts if k.strip() == "t"]
	sigs = [v.strip() for k, v in parts if k.strip() == "v1"]
	if len(ts) != 1 or not re.fullmatch(r"\d{1,12}", ts[0]) or not sigs:
		raise SignatureError("intestazione firma malformata")
	t = int(ts[0])
	if abs((time.time() if now is None else now) - t) > tolerance:
		raise SignatureError("firma fuori tolleranza di tempo (possibile replay)")
	expected = hmac.new(secret.encode(), ts[0].encode() + b"." + payload, hashlib.sha256).hexdigest()
	if not any(hmac.compare_digest(expected, s) for s in sigs):
		raise SignatureError("firma non valida")
	return t


# ---------------------------------------------------------------- PayPal

PAYPAL_CERT_HOSTS = ("api.paypal.com", "api.sandbox.paypal.com", "api-m.paypal.com", "api-m.sandbox.paypal.com")


def paypal_message(transmission_id: str, timestamp: str, webhook_id: str, body: bytes) -> bytes:
	"""Stringa firmata da PayPal: id|ora|webhook_id|crc32 decimale del corpo."""
	crc = zlib.crc32(body) & 0xFFFFFFFF
	return f"{transmission_id}|{timestamp}|{webhook_id}|{crc}".encode()


def check_paypal_cert_url(url: str):
	"""Il certificato si scarica solo da host PayPal su https: altrimenti chiunque potrebbe indicare il proprio."""
	u = urlparse(url or "")
	if u.scheme != "https" or u.hostname not in PAYPAL_CERT_HOSTS or u.username or u.password or u.port not in (None, 443):
		raise SignatureError("URL del certificato PayPal non ammesso")
	if not u.path.startswith("/v1/notifications/certs/"):
		raise SignatureError("percorso del certificato PayPal non ammesso")


def verify_paypal(body: bytes, headers: dict, webhook_id: str, public_key_pem: bytes, now: float | None = None, max_age=3600):
	"""`public_key_pem`: chiave pubblica del certificato scaricato da `PAYPAL-CERT-URL` (da fare fuori da qui, dopo
	`check_paypal_cert_url`). Solo algoritmo SHA256withRSA."""
	h = {k.lower(): v for k, v in headers.items()}
	try:
		tid, ts, sig, alg = h["paypal-transmission-id"], h["paypal-transmission-time"], h["paypal-transmission-sig"], h.get("paypal-auth-algo", "SHA256withRSA")
	except KeyError as e:
		raise SignatureError(f"intestazione PayPal mancante: {e}") from e
	if alg != "SHA256withRSA":
		raise SignatureError("algoritmo PayPal non supportato")
	check_paypal_cert_url(h.get("paypal-cert-url", ""))
	try:
		from datetime import datetime

		sent = datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
	except ValueError as e:
		raise SignatureError("ora di trasmissione non valida") from e
	if abs((time.time() if now is None else now) - sent) > max_age:
		raise SignatureError("trasmissione PayPal troppo vecchia")
	try:
		from cryptography.exceptions import InvalidSignature
		from cryptography.hazmat.primitives import hashes, serialization
		from cryptography.hazmat.primitives.asymmetric import padding

		key = serialization.load_pem_public_key(public_key_pem)
		key.verify(base64.b64decode(sig, validate=True), paypal_message(tid, ts, webhook_id, body), padding.PKCS1v15(), hashes.SHA256())
	except ImportError as e:
		raise SignatureError("libreria cryptography non disponibile") from e
	except (InvalidSignature, ValueError, TypeError) as e:
		raise SignatureError("firma PayPal non valida") from e
	return True


# ---------------------------------------------------------------- SumUp


def sumup_confirm(event: dict, fetch_checkout, merchant_code: str):
	"""SumUp non firma i webhook: l'evento e' solo un avviso. Si rilegge il checkout dall'API (`fetch_checkout(id)`)
	e ci si fida soltanto di quella risposta."""
	if event.get("event_type") not in ("checkout.status.updated", "solo.transaction.updated"):
		raise SignatureError("evento SumUp non gestito")
	cid = str((event.get("payload") or {}).get("checkout_id") or (event.get("payload") or {}).get("id") or "")
	if not re.fullmatch(r"[A-Za-z0-9-]{8,64}", cid):
		raise SignatureError("identificativo checkout non valido")
	checkout = fetch_checkout(cid)
	if not isinstance(checkout, dict) or str(checkout.get("id")) != cid:
		raise SignatureError("il checkout restituito non corrisponde")
	if merchant_code and checkout.get("merchant_code") != merchant_code:
		raise SignatureError("il checkout appartiene a un altro esercente")
	return checkout

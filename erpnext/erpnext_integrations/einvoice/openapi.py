"""Client per l'API Invoice di OpenAPI: invio all'SdI del file FatturaPA e lettura dell'esito.

Python puro, senza Frappe: si prova con `python3 test_openapi.py` da questa cartella. Il token non compare mai
in `repr`, nei messaggi di errore né nei log. L'HTTP e' iniettabile, cosi' i test non fanno chiamate di rete.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

SANDBOX_URL = "https://test.invoice.openapi.com"
PRODUCTION_URL = "https://invoice.openapi.com"
TIMEOUT_SECONDS = 30
MAX_MESSAGE = 300

# Stati mostrati sulla fattura. "Unknown" = l'intermediario ha risposto con un valore che non conosciamo: lo
# mostriamo cosi' com'e', senza inventare un esito.
QUEUED, SENT, DELIVERED, REJECTED = "Queued", "Sent", "Delivered", "Rejected"
NOT_DELIVERED, ACCEPTED, REFUSED, ERROR, UNKNOWN = "Not Delivered", "Accepted", "Refused", "Error", "Unknown"
STATUSES = ["", QUEUED, SENT, DELIVERED, REJECTED, NOT_DELIVERED, ACCEPTED, REFUSED, ERROR, UNKNOWN]
PENDING = (QUEUED, SENT, UNKNOWN)  # da richiedere di nuovo all'intermediario
IN_FLIGHT = (
	QUEUED,
	SENT,
	DELIVERED,
	ACCEPTED,
	UNKNOWN,
)  # la fattura e' partita: non si rispedisce senza decisione


class EInvoiceError(Exception):
	"""Errore con un messaggio sicuro da mostrare (senza token e senza dati della fattura)."""


class AuthError(EInvoiceError):
	"""Token mancante, scaduto o senza permessi."""


class Rejected(EInvoiceError):
	"""L'intermediario ha rifiutato il file: va corretto, non ritentato."""

	def __init__(self, message, code=None):
		super().__init__(message)
		self.code = code


class Unavailable(EInvoiceError):
	"""Rete o servizio non raggiungibile, o troppe richieste: si puo' ritentare piu' tardi."""


@dataclass(frozen=True)
class SendResult:
	provider_id: str


@dataclass(frozen=True)
class StatusResult:
	provider_id: str
	status: str
	state: str = ""
	sdi_status: str = ""
	message: str = ""
	filename: str = ""
	updated: str = ""


# Valori ufficiali di `details.sdi_status` (specifica Invoice API 1.9.1 di OpenAPI): se il valore e' qui, vale questa
# tabella e non le parole chiave. ERROR = l'SdI ha scartato il file (errori formali); REJECTED, ACCEPTED e TERMS_EXPIRED
# riguardano solo le fatture alla Pubblica Amministrazione (rifiuto, accettazione, decorso dei 15 giorni = accettata).
OFFICIAL_SDI_STATUS = {
	"BOOKED": QUEUED,
	"SENT": SENT,
	"DELIVERED": DELIVERED,
	"NOT_DELIVERED": NOT_DELIVERED,
	"ERROR": REJECTED,
	"REJECTED": REFUSED,
	"ACCEPTED": ACCEPTED,
	"TERMS_EXPIRED": ACCEPTED,
}

# Parole chiave, in ordine: il primo gruppo che combacia vince. I codici sono le notifiche dell'SdI (RC, NS, MC, NE,
# DT, AT); i nomi per esteso sono quelli che usano gli intermediari. Il valore "BOOKED" e' l'unico osservato in prova.
_KEYWORDS = (
	(NOT_DELIVERED, ("NOT_DELIVERED", "NOTDELIVERED", "UNDELIVERABLE", "MANCATA", "MC")),
	(REJECTED, ("REJECT", "DISCARD", "SCART", "NS", "INVALID", "FAILED")),
	(REFUSED, ("REFUS", "EC02", "RIFIUT")),
	(ACCEPTED, ("ACCEPT", "EC01", "ACCETT")),
	(DELIVERED, ("DELIVER", "CONSEGN", "RC", "DT", "AT", "EXPIRED_TERMS", "TRANSMISSION_ATTESTATION")),
	(SENT, ("SENT", "TRANSMIT", "INVIAT", "SUBMIT", "PROCESS")),
	(QUEUED, ("BOOKED", "NEW", "QUEUE", "PENDING", "TO_SEND", "DRAFT", "WAITING")),
)


def normalize_status(sdi_status: str | None, state: str | None = None) -> str:
	"""Porta il valore dell'intermediario a uno degli stati sopra. Se non lo riconosce restituisce "Unknown"."""
	text = (sdi_status or "").strip().upper().replace("-", "_").replace(" ", "_")
	if not text:
		text = (state or "").strip().upper().replace("-", "_").replace(" ", "_")
	if not text:
		return UNKNOWN
	if text in OFFICIAL_SDI_STATUS:
		return OFFICIAL_SDI_STATUS[text]
	tokens = set(text.split("_"))
	for status, words in _KEYWORDS:
		for word in words:
			# i codici brevi (RC, NS, MC, DT, AT, NE) solo come parola intera, mai dentro un'altra parola
			if (len(word) <= 3 and word in tokens) or (len(word) > 3 and word in text):
				return status
	return UNKNOWN


def _clip(value, limit=MAX_MESSAGE):
	text = str(value or "").replace("\r", " ").replace("\n", " ").strip()
	return text if len(text) <= limit else text[: limit - 1] + "…"


class OpenapiInvoiceClient:
	def __init__(self, token: str, environment: str = "Sandbox", base_url: str | None = None, http=None):
		if not token:
			raise AuthError("Il token OpenAPI non e' impostato.")
		self._token = token
		self.environment = "Production" if str(environment).lower() == "production" else "Sandbox"
		default = PRODUCTION_URL if self.environment == "Production" else SANDBOX_URL
		self.base_url = (base_url or default).rstrip("/")
		self._http = http or _default_http

	def __repr__(self):
		return f"OpenapiInvoiceClient({self.environment}, {self.base_url})"

	__str__ = __repr__

	def _request(self, method, path, body=None, content_type=None, raw=False):
		headers = {"Authorization": f"Bearer {self._token}", "Accept": "application/xml" if raw else "application/json"}
		if content_type:
			headers["Content-Type"] = content_type
		try:
			status, text = self._http(method, self.base_url + path, headers, body, TIMEOUT_SECONDS)
		except Unavailable:
			raise
		except (
			Exception
		) as exc:  # rete, TLS, timeout: mai il testo dell'eccezione, potrebbe contenere l'URL o gli header
			raise Unavailable(f"Servizio non raggiungibile ({type(exc).__name__}).") from None
		if raw and status < 400:
			return text
		try:
			data = json.loads(text) if text else {}
		except ValueError:
			data = {}
		if not isinstance(data, dict):
			data = {}
		message = _clip(data.get("message"))
		if status in (401, 403):
			raise AuthError(message or "Token non valido o senza permessi.")
		if status == 429 or status >= 500:
			raise Unavailable(message or f"Servizio temporaneamente non disponibile (HTTP {status}).")
		if status == 404 and path.startswith("/IT-invoices/"):
			raise EInvoiceError("Fattura non trovata presso l'intermediario.")
		if status >= 400 or data.get("success") is False:
			raise Rejected(message or f"Richiesta rifiutata (HTTP {status}).", code=data.get("error"))
		return data

	def check_connection(self) -> list[dict]:
		"""Elenco delle configurazioni (aziende) del token: solo partita IVA, nome e opzioni, mai l'email."""
		data = self._request("GET", "/IT-configurations")
		return [
			{
				"fiscal_id": str(row.get("fiscal_id") or ""),
				"name": _clip(row.get("name"), 120),
				"active": bool(row.get("active")),
				"customer_invoice": bool(row.get("customer_invoice")),
				"legal_storage": bool(row.get("legal_storage")),
			}
			for row in (data.get("data") or [])
			if isinstance(row, dict)
		]

	def send_xml(self, xml: bytes) -> SendResult:
		if not xml or not xml.lstrip().startswith(b"<"):
			raise Rejected("Il file della fattura e' vuoto o non e' XML.")
		data = self._request("POST", "/IT-invoices", body=xml, content_type="application/xml")
		row = data.get("data")
		provider_id = row.get("id") if isinstance(row, dict) else None
		if not provider_id:
			raise EInvoiceError("L'intermediario non ha restituito l'identificativo della fattura.")
		return SendResult(provider_id=str(provider_id))

	def get_status(self, provider_id: str) -> StatusResult:
		if not provider_id:
			raise EInvoiceError("Identificativo della fattura mancante.")
		data = self._request("GET", f"/IT-invoices/{provider_id}")
		row = data.get("data") if isinstance(data.get("data"), dict) else {}
		details = row.get("details") if isinstance(row.get("details"), dict) else {}
		sdi_status = str(details.get("sdi_status") or "")
		state = str(row.get("state") or "")
		return StatusResult(
			provider_id=str(row.get("id") or provider_id),
			status=normalize_status(sdi_status, state),
			state=state,
			sdi_status=sdi_status,
			message=_clip(details.get("sdi_message")),
			filename=_clip(details.get("sdi_filename"), 140),
			updated=_clip(details.get("sdi_update_date"), 40),
		)


	# ---- registrazione dell'azienda presso l'intermediario (IT-configurations) ----

	def register_company(
		self, fiscal_id: str, name: str, email: str, customer_invoice: bool = True, supplier_invoice: bool = False
	) -> dict:
		"""Registra l'azienda che emette (e, se serve, riceve) fatture. L'email non si puo' cambiare dopo la creazione."""
		fiscal_id = str(fiscal_id or "").strip().upper()
		if not fiscal_id or not str(name or "").strip() or "@" not in str(email or ""):
			raise Rejected("Servono partita IVA (o codice fiscale), ragione sociale e un indirizzo email valido.")
		body = {
			"fiscal_id": fiscal_id,
			"name": _clip(name, 120),
			"email": str(email).strip(),
			"customer_invoice": bool(customer_invoice),
			"supplier_invoice": bool(supplier_invoice),
		}
		data = self._request("POST", "/IT-configurations", body=json.dumps(body).encode(), content_type="application/json")
		row = data.get("data") if isinstance(data.get("data"), dict) else {}
		return {
			"fiscal_id": str(row.get("fiscal_id") or fiscal_id),
			"active": bool(row.get("active")),
			"customer_invoice": bool(row.get("customer_invoice")),
			"supplier_invoice": bool(row.get("supplier_invoice")),
		}

	def update_company(self, fiscal_id: str, **flags) -> dict:
		"""Accende o spegne `customer_invoice` e `supplier_invoice` per una partita IVA gia' registrata."""
		allowed = {k: bool(v) for k, v in flags.items() if k in ("customer_invoice", "supplier_invoice") and v is not None}
		if not fiscal_id or not allowed:
			raise Rejected("Nessuna modifica da inviare.")
		data = self._request(
			"PATCH",
			f"/IT-configurations/{str(fiscal_id).strip().upper()}",
			body=json.dumps(allowed).encode(),
			content_type="application/json",
		)
		row = data.get("data") if isinstance(data.get("data"), dict) else {}
		return {"supplier_invoice": bool(row.get("supplier_invoice")), "customer_invoice": bool(row.get("customer_invoice"))}

	# ---- fatture dei fornitori (passive) ----

	def list_incoming(self, fiscal_id: str, skip: int = 0, limit: int = 100) -> list[dict]:
		"""Fatture ricevute per una partita IVA, dalla piu' vecchia in ordine di arrivo del servizio. Solo i dati di testata."""
		from urllib.parse import urlencode

		query = urlencode(
			{"fiscal_id": str(fiscal_id).strip().upper(), "direction": "incoming", "skip": int(skip), "limit": min(int(limit), 100)}
		)
		data = self._request("GET", f"/IT-invoices?{query}")
		rows = []
		for row in data.get("data") or []:
			if not isinstance(row, dict) or not row.get("id"):
				continue
			sender = row.get("sender") if isinstance(row.get("sender"), dict) else {}
			rows.append(
				{
					"id": str(row["id"]),
					"state": str(row.get("state") or ""),
					"type": str(row.get("type") or ""),
					"document_number": _clip(row.get("document_number"), 40),
					"issue_date": str(row.get("issue_date") or "")[:10],
					"total": row.get("total_amount_including_tax", row.get("total_gross_amount")),
					"supplier_name": _clip(sender.get("name"), 140),
					"supplier_vat": str(sender.get("vat_id") or ""),
					"supplier_tax_code": str(sender.get("tax_code") or ""),
				}
			)
		return rows

	def get_invoice_xml(self, provider_id: str) -> bytes:
		"""Il file FatturaPA originale di una fattura (ricevuta o inviata)."""
		if not provider_id:
			raise EInvoiceError("Identificativo della fattura mancante.")
		text = self._request("GET", f"/IT-invoices/{provider_id}", content_type="application/xml", raw=True)
		xml = text if isinstance(text, bytes) else str(text).encode("utf-8")
		if not xml.lstrip().startswith(b"<"):
			raise EInvoiceError("L'intermediario non ha restituito un file XML.")
		return xml


def _default_http(method, url, headers, body, timeout):
	import requests

	response = requests.request(method, url, headers=headers, data=body, timeout=timeout)
	return response.status_code, response.text

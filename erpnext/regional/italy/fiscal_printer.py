"""Adattatore per registratori telematici (RT) con interfaccia XML in stile Epson FpMate.

STATO DI VERIFICA - leggere prima dell'uso:
  * il costruttore XML, il parsing delle risposte, i controlli sui totali e il trasporto HTTP sono
    testati contro un SIMULATORE locale (test_fiscal_printer.py);
  * NON e' stato provato su un registratore telematico reale: nomi di elementi/attributi, codici di
    errore e tipi di pagamento vanno confrontati con il manuale del modello usato e collaudati con la
    stampante in modalita' di prova prima di emettere documenti commerciali veri;
  * il registratore telematico invia da solo i corrispettivi all'Agenzia delle Entrate: questo modulo
    non trasmette nulla all'AdE.
Python puro (solo libreria standard).
"""
import re
import urllib.request
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from xml.etree import ElementTree as ET
from xml.sax.saxutils import quoteattr

TWO = Decimal("0.01")
ENDPOINT = "/cgi-bin/fpmate.cgi"
# tipi di pagamento (attributo paymentType) usati dal protocollo: 0 contanti, 1 assegno, 2 carta/elettronico
PAYMENT_TYPES = {"cash": 0, "cheque": 1, "card": 2, "electronic": 2, "ticket": 3, "credit": 4}


def money(v) -> Decimal:
	return Decimal(str(v)).quantize(TWO, rounding=ROUND_HALF_UP)


class FiscalPrinterError(Exception):
	pass


@dataclass
class Item:
	description: str
	quantity: Decimal
	unit_price: Decimal  # IVA inclusa, come richiesto dallo scontrino
	department: int = 1  # reparto configurato sul registratore con la sua aliquota IVA

	@property
	def amount(self):
		return money(Decimal(str(self.quantity)) * money(self.unit_price))


@dataclass
class Payment:
	method: str
	amount: Decimal


@dataclass
class Receipt:
	items: list = field(default_factory=list)
	payments: list = field(default_factory=list)
	operator: int = 1
	refund: bool = False  # reso/annullo: stampa i righi come storno

	@property
	def total(self):
		return sum((i.amount for i in self.items), Decimal(0))

	@property
	def paid(self):
		return sum((money(p.amount) for p in self.payments), Decimal(0))

	def validate(self):
		errs = []
		if not self.items:
			errs.append("scontrino senza righe")
		for n, i in enumerate(self.items, 1):
			if not i.description.strip():
				errs.append(f"riga {n}: descrizione vuota")
			if Decimal(str(i.quantity)) <= 0:
				errs.append(f"riga {n}: quantita' non positiva")
			if money(i.unit_price) < 0:
				errs.append(f"riga {n}: prezzo negativo")
			if not 1 <= int(i.department) <= 99:
				errs.append(f"riga {n}: reparto fuori intervallo 1-99")
		if not self.payments:
			errs.append("nessun pagamento")
		for p in self.payments:
			if p.method not in PAYMENT_TYPES:
				errs.append(f"metodo di pagamento sconosciuto: {p.method}")
			if money(p.amount) <= 0:
				errs.append("importo pagamento non positivo")
		if self.items and self.payments and self.paid < self.total:
			errs.append(f"pagato {self.paid} inferiore al totale {self.total}")
		cash = sum((money(p.amount) for p in self.payments if p.method == "cash"), Decimal(0))
		if self.payments and self.paid - self.total > cash:
			errs.append("il resto eccede i contanti incassati")
		return errs


def _attr(**kw):
	return " ".join(f"{k}={quoteattr(str(v))}" for k, v in kw.items())


def build_receipt_xml(receipt: Receipt) -> str:
	errs = receipt.validate()
	if errs:
		raise FiscalPrinterError("; ".join(errs))
	op = receipt.operator
	parts = [f"<beginFiscalReceipt {_attr(operator=op)} />"]
	for i in receipt.items:
		tag = "printRecRefund" if receipt.refund else "printRecItem"
		parts.append(
			f"<{tag} "
			+ _attr(operator=op, description=i.description[:38], quantity=f"{Decimal(str(i.quantity)).normalize():f}", unitPrice=f"{money(i.unit_price):.2f}", department=int(i.department), justification=1)
			+ " />"
		)
	for idx, p in enumerate(receipt.payments, 1):
		parts.append(
			"<printRecTotal "
			+ _attr(operator=op, description=p.method, payment=f"{money(p.amount):.2f}", paymentType=PAYMENT_TYPES[p.method], index=idx, justification=1)
			+ " />"
		)
	parts.append(f"<endFiscalReceipt {_attr(operator=op)} />")
	return _envelope("<printerFiscalReceipt>" + "".join(parts) + "</printerFiscalReceipt>")


def build_report_xml(kind: str, operator: int = 1) -> str:
	"""Chiusura giornaliera ('z') o lettura ('x')."""
	if kind not in ("x", "z"):
		raise ValueError("kind: 'x' o 'z'")
	tag = "printZReport" if kind == "z" else "printXReport"
	return _envelope(f"<printerFiscalReport><{tag} {_attr(operator=operator)} /></printerFiscalReport>")


def _envelope(body: str) -> str:
	return (
		'<?xml version="1.0" encoding="utf-8"?>'
		'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>' + body + "</s:Body></s:Envelope>"
	)


@dataclass
class Response:
	success: bool
	code: str = ""
	status: str = ""
	receipt_number: str = ""
	z_report_number: str = ""
	raw: str = ""


def parse_response(xml_text: str) -> Response:
	try:
		root = ET.fromstring(xml_text)
	except ET.ParseError as e:
		raise FiscalPrinterError(f"risposta non XML: {e}") from e
	node = next((n for n in root.iter() if n.tag.split("}")[-1] == "response"), None)
	if node is None:
		raise FiscalPrinterError("risposta senza elemento <response>")
	ok = node.get("success", "").lower() == "true"

	def find(name):
		for n in node.iter():
			if n.tag.split("}")[-1] == name and n.text:
				return n.text.strip()
		return ""

	return Response(ok, node.get("code", ""), node.get("status", ""), find("fiscalReceiptNumber"), find("zRepNumber"), xml_text)


def http_send(host: str, xml: str, timeout: float = 10, scheme="http") -> str:
	if not re.fullmatch(r"[A-Za-z0-9.\-]+(:\d{1,5})?", host):
		raise FiscalPrinterError(f"indirizzo stampante non valido: {host}")
	req = urllib.request.Request(f"{scheme}://{host}{ENDPOINT}", data=xml.encode("utf-8"), headers={"Content-Type": "text/xml; charset=utf-8"}, method="POST")
	try:
		with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - host validato sopra
			return r.read().decode("utf-8", "replace")
	except OSError as e:
		raise FiscalPrinterError(f"stampante non raggiungibile: {e}") from e


class FiscalPrinter:
	"""send(xml) -> str e' iniettabile: nei test e' il simulatore, in produzione http_send."""

	def __init__(self, host: str | None = None, send=None, timeout: float = 10):
		if send is None:
			if not host:
				raise ValueError("serve host o send")
			send = lambda xml: http_send(host, xml, timeout)  # noqa: E731
		self._send = send

	def print_receipt(self, receipt: Receipt) -> Response:
		res = parse_response(self._send(build_receipt_xml(receipt)))
		if not res.success:
			raise FiscalPrinterError(f"stampa rifiutata (codice {res.code or '?'}, stato {res.status or '?'})")
		return res

	def daily_close(self) -> Response:
		res = parse_response(self._send(build_report_xml("z")))
		if not res.success:
			raise FiscalPrinterError(f"chiusura rifiutata (codice {res.code or '?'})")
		return res

	def x_report(self) -> Response:
		return parse_response(self._send(build_report_xml("x")))

"""Lettura dei dati utili di una fattura elettronica ricevuta (FatturaPA 1.2.x).

Python puro, senza Frappe: si prova con `python3 test_fatturapa.py`. Legge solo cio' che serve a registrare una bozza di
fattura d'acquisto; non valida la fattura e non e' un controllo fiscale. Rifiuta i file con DOCTYPE/ENTITY (XXE).
"""

from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET

MAX_BYTES = 10 * 1024 * 1024


class InvalidInvoice(Exception):
	"""Il file non e' una FatturaPA leggibile (o non e' sicuro leggerlo)."""


def sha256_of(data: bytes) -> str:
	return hashlib.sha256(data).hexdigest()


def _local(tag: str) -> str:
	return tag.rsplit("}", 1)[-1]


def _child(node, *path):
	for name in path:
		if node is None:
			return None
		node = next((c for c in node if _local(c.tag) == name), None)
	return node


def _children(node, name):
	return [c for c in (node if node is not None else []) if _local(c.tag) == name]


def _text(node, *path) -> str:
	found = _child(node, *path)
	return (found.text or "").strip() if found is not None else ""


def _num(value) -> float:
	try:
		return float(str(value).replace(",", ".")) if str(value).strip() else 0.0
	except ValueError:
		return 0.0


def parse(xml: bytes | str) -> dict:
	data = xml.encode("utf-8") if isinstance(xml, str) else bytes(xml or b"")
	if not data.strip():
		raise InvalidInvoice("File vuoto.")
	if len(data) > MAX_BYTES:
		raise InvalidInvoice("File troppo grande.")
	head = data[:4096].upper()
	if b"<!DOCTYPE" in head or b"<!ENTITY" in data[:20000].upper():
		raise InvalidInvoice("File non sicuro (DOCTYPE o ENTITY).")
	if not data.lstrip().startswith(b"<"):
		raise InvalidInvoice("Non e' un file XML (forse una fattura firmata .p7m).")
	try:
		root = ET.fromstring(data)
	except ET.ParseError:
		raise InvalidInvoice("XML non leggibile.") from None
	if _local(root.tag) != "FatturaElettronica":
		raise InvalidInvoice("Non e' una FatturaElettronica.")

	header = _child(root, "FatturaElettronicaHeader")
	body = _child(root, "FatturaElettronicaBody")
	if header is None or body is None:
		raise InvalidInvoice("Mancano intestazione o corpo della fattura.")

	seller = _child(header, "CedentePrestatore", "DatiAnagrafici")
	name = _text(seller, "Anagrafica", "Denominazione") or " ".join(
		x for x in (_text(seller, "Anagrafica", "Nome"), _text(seller, "Anagrafica", "Cognome")) if x
	)
	country = _text(seller, "IdFiscaleIVA", "IdPaese")
	vat = _text(seller, "IdFiscaleIVA", "IdCodice")
	general = _child(body, "DatiGenerali", "DatiGeneraliDocumento")

	lines = []
	for row in _children(_child(body, "DatiBeniServizi"), "DettaglioLinee"):
		codes = [
			{"type": _text(c, "CodiceTipo"), "value": _text(c, "CodiceValore")} for c in _children(row, "CodiceArticolo")
		]
		lines.append(
			{
				"number": int(_num(_text(row, "NumeroLinea")) or len(lines) + 1),
				"description": _text(row, "Descrizione"),
				"quantity": _num(_text(row, "Quantita")) or 1.0,
				"uom": _text(row, "UnitaMisura"),
				"unit_price": _num(_text(row, "PrezzoUnitario")),
				"net_total": _num(_text(row, "PrezzoTotale")),
				"vat_rate": _num(_text(row, "AliquotaIVA")),
				"nature": _text(row, "Natura"),
				"codes": [c for c in codes if c["value"]],
			}
		)
	summary = [
		{
			"vat_rate": _num(_text(r, "AliquotaIVA")),
			"nature": _text(r, "Natura"),
			"taxable": _num(_text(r, "ImponibileImporto")),
			"tax": _num(_text(r, "Imposta")),
		}
		for r in _children(_child(body, "DatiBeniServizi"), "DatiRiepilogo")
	]
	payments = [
		{
			"mode": _text(p, "ModalitaPagamento"),
			"due_date": _text(p, "DataScadenzaPagamento"),
			"amount": _num(_text(p, "ImportoPagamento")),
			"iban": _text(p, "IBAN"),
		}
		for dp in _children(_child(body, "DatiPagamento"), "DettaglioPagamento")
		for p in [dp]
	]
	return {
		"sha256": sha256_of(data),
		"transmission_format": root.attrib.get("versione", ""),
		"supplier": {
			"name": name,
			"country": country,
			"vat_id": vat,
			"tax_code": _text(seller, "CodiceFiscale"),
		},
		"document": {
			"type": _text(general, "TipoDocumento"),
			"currency": _text(general, "Divisa") or "EUR",
			"date": _text(general, "Data"),
			"number": _text(general, "Numero"),
			"total": _num(_text(general, "ImportoTotaleDocumento")),
			"causale": " ".join(c.text.strip() for c in _children(general, "Causale") if c.text)[:500],
		},
		"lines": lines,
		"vat_summary": summary,
		"payments": payments,
	}


def safe_filename(value: str, fallback: str = "fattura") -> str:
	cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value or "").strip("._")
	return (cleaned or fallback)[:80]

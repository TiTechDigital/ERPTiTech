# Prove del lettore FatturaPA senza Frappe: `python3 test_fatturapa.py` da questa cartella.
import unittest

import fatturapa as f

SAMPLE = """<?xml version="1.0" encoding="UTF-8"?>
<p:FatturaElettronica versione="FPR12" xmlns:p="http://ivaservizi.agenziaentrate.gov.it/docs/xsd/fatture/v1.2">
<FatturaElettronicaHeader>
 <CedentePrestatore><DatiAnagrafici>
  <IdFiscaleIVA><IdPaese>IT</IdPaese><IdCodice>01234567890</IdCodice></IdFiscaleIVA>
  <CodiceFiscale>01234567890</CodiceFiscale>
  <Anagrafica><Denominazione>Fornitore &amp; Figli Srl</Denominazione></Anagrafica>
 </DatiAnagrafici></CedentePrestatore>
</FatturaElettronicaHeader>
<FatturaElettronicaBody>
 <DatiGenerali><DatiGeneraliDocumento>
  <TipoDocumento>TD01</TipoDocumento><Divisa>EUR</Divisa><Data>2026-12-01</Data><Numero>12/A</Numero>
  <ImportoTotaleDocumento>122.00</ImportoTotaleDocumento><Causale>Servizi dicembre</Causale>
 </DatiGeneraliDocumento></DatiGenerali>
 <DatiBeniServizi>
  <DettaglioLinee><NumeroLinea>1</NumeroLinea><CodiceArticolo><CodiceTipo>INT</CodiceTipo><CodiceValore>A1</CodiceValore></CodiceArticolo>
   <Descrizione>Consulenza</Descrizione><Quantita>2.00</Quantita><PrezzoUnitario>50.00</PrezzoUnitario><PrezzoTotale>100.00</PrezzoTotale><AliquotaIVA>22.00</AliquotaIVA></DettaglioLinee>
  <DatiRiepilogo><AliquotaIVA>22.00</AliquotaIVA><ImponibileImporto>100.00</ImponibileImporto><Imposta>22.00</Imposta></DatiRiepilogo>
 </DatiBeniServizi>
 <DatiPagamento><DettaglioPagamento><ModalitaPagamento>MP05</ModalitaPagamento><DataScadenzaPagamento>2026-12-31</DataScadenzaPagamento><ImportoPagamento>122.00</ImportoPagamento><IBAN>IT60X0542811101000000123456</IBAN></DettaglioPagamento></DatiPagamento>
</FatturaElettronicaBody>
</p:FatturaElettronica>"""


class TestParse(unittest.TestCase):
	def test_reads_supplier_document_lines_and_payments(self):
		d = f.parse(SAMPLE)
		self.assertEqual((d["supplier"]["name"], d["supplier"]["vat_id"], d["supplier"]["country"]), ("Fornitore & Figli Srl", "01234567890", "IT"))
		self.assertEqual((d["document"]["type"], d["document"]["number"], d["document"]["date"], d["document"]["total"]), ("TD01", "12/A", "2026-12-01", 122.0))
		self.assertEqual(len(d["lines"]), 1)
		self.assertEqual((d["lines"][0]["description"], d["lines"][0]["quantity"], d["lines"][0]["net_total"], d["lines"][0]["vat_rate"]), ("Consulenza", 2.0, 100.0, 22.0))
		self.assertEqual(d["lines"][0]["codes"], [{"type": "INT", "value": "A1"}])
		self.assertEqual((d["vat_summary"][0]["taxable"], d["vat_summary"][0]["tax"]), (100.0, 22.0))
		self.assertEqual((d["payments"][0]["mode"], d["payments"][0]["amount"], d["payments"][0]["iban"]), ("MP05", 122.0, "IT60X0542811101000000123456"))
		self.assertEqual(d["transmission_format"], "FPR12")

	def test_hash_is_stable_and_depends_on_content(self):
		self.assertEqual(f.parse(SAMPLE)["sha256"], f.parse(SAMPLE.encode())["sha256"])
		self.assertNotEqual(f.parse(SAMPLE)["sha256"], f.parse(SAMPLE.replace("12/A", "13"))["sha256"])

	def test_person_supplier_uses_name_and_surname(self):
		x = SAMPLE.replace("<Denominazione>Fornitore &amp; Figli Srl</Denominazione>", "<Nome>Mario</Nome><Cognome>Rossi</Cognome>")
		self.assertEqual(f.parse(x)["supplier"]["name"], "Mario Rossi")

	def test_unsafe_or_wrong_files_are_refused(self):
		bad = [
			b"",
			b"   ",
			b"not xml",
			b"<a/>",
			b"<!DOCTYPE x [<!ENTITY e SYSTEM 'file:///etc/passwd'>]><p:FatturaElettronica xmlns:p='x'/>",
			b'<?xml version="1.0"?><p:FatturaElettronica xmlns:p="x"><!ENTITY a "b"></p:FatturaElettronica>',
			b"\x30\x82\x01\x02 p7m",
		]
		for data in bad:
			with self.assertRaises(f.InvalidInvoice):
				f.parse(data)

	def test_missing_body_is_refused(self):
		with self.assertRaises(f.InvalidInvoice):
			f.parse(b'<p:FatturaElettronica xmlns:p="x"><FatturaElettronicaHeader/></p:FatturaElettronica>')

	def test_filename_is_made_safe(self):
		self.assertEqual(f.safe_filename("../a b/c.xml"), "a_b_c.xml")
		self.assertEqual(f.safe_filename(""), "fattura")


if __name__ == "__main__":
	unittest.main()

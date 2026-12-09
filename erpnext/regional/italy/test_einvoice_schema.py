# Checks the e-invoice template against the official FatturaPA schema. It needs no Frappe site: only Jinja2 and lxml.
import os
import re
import types
import unittest

try:
	from jinja2 import Environment, FileSystemLoader
	from lxml import etree
except ImportError:  # pragma: no cover
	etree = None

HERE = os.path.dirname(__file__)


class D(dict):
	__getattr__ = dict.get

	def __setattr__(self, key, value):
		self[key] = value


def _flt(x, *a):
	try:
		return float(x)
	except (TypeError, ValueError):
		return 0.0


def _cint(x):
	try:
		return int(x)
	except (TypeError, ValueError):
		return 0


def _env():
	frappe = types.SimpleNamespace(
		utils=types.SimpleNamespace(cint=_cint, flt=_flt),
		db=types.SimpleNamespace(get_value=lambda *a, **k: "2025-01-10"),
	)
	env = Environment(loader=FileSystemLoader(HERE), autoescape=False)
	env.filters["flt"] = _flt
	env.globals.update(frappe=frappe, html2text=lambda s: re.sub(r"<[^>]+>", "", s or ""))
	return env


class _Meta:
	def get_field(self, name):
		return types.SimpleNamespace(precision=2)


def _item(**over):
	item = D(
		idx=1, item_code="ART-1", item_name="Articolo", description="Articolo <b>uno</b> & co", qty=2.0,
		stock_uom="Nos", price_list_rate=50.0, rate=50.0, net_rate=50.0, net_amount=100.0, tax_rate=22.0,
		tax_amount=22.0, discount_percentage=0, margin_rate_or_amount=0, delivery_note=None, tax_exemption_reason="",
	)
	item.update(over)
	return item


def _pay(**over):
	p = D(
		mode_of_payment_code="MP05-Bonifico", due_date="2025-02-10", payment_amount=61.0, bank_account_name="Banca",
		bank_account_iban="IT60X0542811101000000123456", bank_account_swift_number=None,
	)
	p.update(over)
	return p


def _doc(**over):
	doc = D(
		company="Acme S.r.l.", company_fiscal_code="01234567890", company_tax_id="IT01234567890",
		company_fiscal_regime="RF01-Ordinario",
		company_address_data=D(address_line1="Via Roma 1", pincode="00100", city="Roma", state_code="RM", country_code="IT"),
		company_data=D(phone="0612345", email="a@acme.it", registration_number=None),
		customer_data=D(customer_type="Company", fiscal_code="", is_public_administration=0),
		tax_id="IT09876543210", customer_name="Cliente SPA",
		customer_address_data=D(address_line1="Via Milano 2", pincode="20100", city="Milano", state_code="MI", country_code="IT"),
		progressive_number="00001", transmission_format_code="FPR12", type_of_document="TD01", currency="EUR",
		posting_date="2025-01-10", unamended_name="SINV-2025-00001", stamp_duty=0, discount_amount=0,
		additional_discount_percentage=0, rounded_total=122.0, grand_total=122.0, customer_po_data={}, is_return=0,
		return_against_unamended=None, e_invoice_items=[_item()], taxes=[], recipient_code="ABCDEFG", recipient_pec=None,
		causale_parts=["VENDITA"], vat_collectability="I-Immediata", shipping_address_data=None,
		tax_data={"22.0": D(taxable_amount=100.0, tax_amount=22.0, tax_exemption_reason="", tax_exemption_law="")},
		payment_schedule=[_pay(), _pay(due_date="2025-03-10")],
	)
	doc.update(over)
	return doc


def _cases():
	exempt = {"0.0": D(taxable_amount=100.0, tax_amount=0.0, tax_exemption_reason="N4-Esenti", tax_exemption_law="Art. 10 DPR 633/72")}
	return {
		"standard invoice": _doc(),
		"public administration": _doc(transmission_format_code="FPA12", recipient_code="UF1234"),
		"private individual reached by PEC": _doc(
			customer_data=D(customer_type="Individual", fiscal_code="RSSMRA80A01H501U", italy_customer_first_name="Mario", italy_customer_last_name="Rossi"),
			recipient_code="0000000", recipient_pec="mario@pec.it"),
		"customer outside Italy": _doc(
			customer_address_data=D(address_line1="Hauptstr 1", pincode="10115", city="Berlin", state_code=None, country_code="DE"),
			tax_id="DE123456789", recipient_code="XXXXXXX"),
		"credit note": _doc(type_of_document="TD04", is_return=1, return_against_unamended="SINV-2025-00001"),
		"exempt line": _doc(e_invoice_items=[_item(tax_rate=0.0, tax_amount=0.0, tax_exemption_reason="N4-Esenti")], tax_data=exempt, rounded_total=100.0),
		"stamp duty": _doc(stamp_duty=2.0, rounded_total=124.0),
		"line discount": _doc(
			e_invoice_items=[_item(discount_percentage=10.0, net_amount=90.0, tax_amount=19.8)], rounded_total=109.8,
			tax_data={"22.0": D(taxable_amount=90.0, tax_amount=19.8, tax_exemption_reason="", tax_exemption_law="")}),
		"split payment": _doc(vat_collectability="S-Scissione dei Pagamenti"),
		"long reason": _doc(causale_parts=["a" * 200, "b" * 50]),
		"names with & < > quotes": _doc(customer_name="Rossi & Figli <S.p.A.> \"x\" 'y'", e_invoice_items=[_item(description="a < b & c > d")]),
		"one payment": _doc(payment_schedule=[_pay(mode_of_payment_code="MP01-Contanti", payment_amount=122.0, bank_account_iban=None, bank_account_name=None)]),
	}


@unittest.skipIf(etree is None, "needs jinja2 and lxml")
class TestEInvoiceSchema(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.template = _env().get_template("e-invoice.xml")
		cls.schema = etree.XMLSchema(etree.parse(os.path.join(HERE, "schema", "Schema_del_file_xml_FatturaPA_v1.2.2.xsd")))

	def render(self, doc):
		return self.template.render(doc=doc, item_meta=_Meta())

	def test_every_kind_of_invoice_is_valid_against_the_official_schema(self):
		for name, doc in _cases().items():
			with self.subTest(name):
				tree = etree.fromstring(self.render(doc).encode())
				self.schema.validate(tree)
				self.assertEqual([str(e.message) for e in self.schema.error_log], [])

	def test_special_characters_are_escaped_once(self):
		xml = self.render(_cases()["names with & < > quotes"])
		self.assertIn("Rossi &amp; Figli &lt;S.p.A.&gt;", xml)
		self.assertNotIn("&amp;amp;", xml)

	def test_installments_use_the_right_payment_condition(self):
		self.assertIn("<CondizioniPagamento>TP01</CondizioniPagamento>", self.render(_cases()["standard invoice"]))
		self.assertIn("<CondizioniPagamento>TP02</CondizioniPagamento>", self.render(_cases()["one payment"]))

	def test_vat_collectability_and_recipient(self):
		self.assertIn("<EsigibilitaIVA>S</EsigibilitaIVA>", self.render(_cases()["split payment"]))
		pec = self.render(_cases()["private individual reached by PEC"])
		self.assertIn("<CodiceDestinatario>0000000</CodiceDestinatario>", pec)
		self.assertIn("<PECDestinatario>mario@pec.it</PECDestinatario>", pec)
		self.assertIn("<CodiceDestinatario>XXXXXXX</CodiceDestinatario>", self.render(_cases()["customer outside Italy"]))


if __name__ == "__main__":
	unittest.main()

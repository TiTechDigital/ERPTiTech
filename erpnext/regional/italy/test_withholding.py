# Test standalone della ritenuta d'acconto e della cassa previdenziale (solo Jinja2 e lxml).
import os
import unittest
from decimal import Decimal as Dec

try:
	from erpnext.regional.italy import withholding as w
	from erpnext.regional.italy.test_einvoice_schema import D, _doc, _env, _item, _Meta, etree
except ImportError:  # esecuzione standalone senza Frappe
	import withholding as w
	from test_einvoice_schema import D, _doc, _env, _item, _Meta, etree

HERE = os.path.dirname(__file__)


def professional_case():
	rule = w.RULES["autonomo"]
	casse = [
		w.Cassa("TC22", Dec(4), Dec(22), in_withholding_base=True),  # rivalsa INPS 4%
		w.Cassa("TC04", Dec(4), Dec(22), in_withholding_base=False),  # contributo integrativo cassa
	]
	return w.compute(1000, rule, casse)


class TestCalculations(unittest.TestCase):
	def test_professional_with_rivalsa_and_cassa(self):
		r = professional_case()
		self.assertEqual(r["totale_contributi"], Dec("80.00"))
		self.assertEqual(r["base_ritenuta"], Dec("1040.00"))  # compenso + rivalsa INPS, NON la cassa
		self.assertEqual(r["importo_ritenuta"], Dec("208.00"))
		vat = w.vat_summary({"22": 1000}, r)
		self.assertEqual(vat[Dec(22)], (Dec("1080.00"), Dec("237.60")))
		total, payable = w.document_total(r, vat[Dec(22)][1])
		self.assertEqual((total, payable), (Dec("1317.60"), Dec("1109.60")))

	def test_agent_partial_base(self):
		mono = w.compute(1000, w.RULES["agente_mono"])
		self.assertEqual(mono["imponibile_ritenuta"], Dec("200.00"))
		self.assertEqual(mono["importo_ritenuta"], Dec("46.00"))
		pluri = w.compute(1000, w.RULES["agente_pluri"])
		self.assertEqual(pluri["importo_ritenuta"], Dec("115.00"))

	def test_condominium_four_percent(self):
		self.assertEqual(w.compute(5000, w.RULES["appalto_condominio"])["importo_ritenuta"], Dec("200.00"))

	def test_rounding_half_up(self):
		self.assertEqual(w.money("0.005"), Dec("0.01"))
		self.assertEqual(w.compute("33.33", w.RULES["autonomo"])["importo_ritenuta"], Dec("6.67"))

	def test_zero_and_no_withholding(self):
		r = w.compute(0, w.RULES["autonomo"])
		self.assertEqual(w.to_template_data(r), {"ritenute": [], "casse": []})

	def test_rules_use_valid_codes(self):
		for rule in w.RULES.values():
			self.assertIn(rule.tipo_ritenuta, w.TIPO_RITENUTA)
			self.assertIn(rule.causale_pagamento, w.CAUSALI_PAGAMENTO)
			self.assertRegex(rule.codice_tributo, r"^\d{4}$")

	def test_invalid_codes_rejected(self):
		bad = w.WithholdingRule("x", "x", Dec(20), Dec(100), "K", "1040")
		with self.assertRaises(ValueError):
			w.to_template_data(w.compute(100, bad))


@unittest.skipIf(etree is None, "serve lxml")
class TestXml(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.template = _env().get_template("e-invoice.xml")
		cls.schema = etree.XMLSchema(etree.parse(os.path.join(HERE, "schema", "Schema_del_file_xml_FatturaPA_v1.2.2.xsd")))

	def render(self, doc):
		return self.template.render(doc=doc, item_meta=_Meta())

	def validate(self, xml):
		tree = etree.fromstring(xml.encode())
		self.schema.validate(tree)
		self.assertEqual([str(e.message) for e in self.schema.error_log], [])
		return tree

	def test_professional_invoice_is_valid_and_consistent(self):
		r = professional_case()
		vat = w.vat_summary({"22": 1000}, r)
		total, payable = w.document_total(r, vat[Dec(22)][1])
		doc = _doc(
			e_invoice_items=[_item(qty=1, net_amount=1000.0, price_list_rate=1000.0, rate=1000.0, net_rate=1000.0, tax_amount=220.0)],
			tax_data={"22.0": D(taxable_amount=float(vat[Dec(22)][0]), tax_amount=float(vat[Dec(22)][1]), tax_exemption_reason="", tax_exemption_law="")},
			rounded_total=float(total), grand_total=float(total), withholding_data=w.to_template_data(r),
			payment_schedule=[],
		)
		xml = self.render(doc)
		tree = self.validate(xml)
		ns = {}
		self.assertEqual(tree.xpath("//DatiRitenuta/ImportoRitenuta/text()", namespaces=ns), ["208.00"])
		self.assertEqual(tree.xpath("//DatiRitenuta/CausalePagamento/text()", namespaces=ns), ["A"])
		self.assertEqual(tree.xpath("//DatiCassaPrevidenziale/TipoCassa/text()", namespaces=ns), ["TC22", "TC04"])
		# solo la rivalsa INPS e' soggetta a ritenuta
		self.assertEqual(len(tree.xpath("//DatiCassaPrevidenziale/Ritenuta", namespaces=ns)), 1)
		self.assertEqual(tree.xpath("//DatiRiepilogo/ImponibileImporto/text()", namespaces=ns), ["1080.00"])
		self.assertEqual(tree.xpath("//ImportoTotaleDocumento/text()", namespaces=ns), ["1317.60"])

	def test_agent_invoice_is_valid(self):
		r = w.compute(1000, w.RULES["agente_pluri"])
		doc = _doc(withholding_data=w.to_template_data(r))
		self.validate(self.render(doc))

	def test_invoice_without_withholding_unchanged(self):
		xml = self.render(_doc())
		self.assertNotIn("DatiRitenuta", xml)
		self.assertNotIn("DatiCassaPrevidenziale", xml)
		self.validate(xml)


if __name__ == "__main__":
	unittest.main(verbosity=2)

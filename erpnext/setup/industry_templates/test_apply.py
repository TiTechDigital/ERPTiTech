# Copyright (c) 2026, TiTech Digital and Contributors
# License: GNU General Public License v3. See license.txt
"""Test di integrazione (richiedono un sito Frappe con almeno un'azienda): applicano davvero i modelli di settore.

bench --site <sito> run-tests --module erpnext.setup.industry_templates.test_apply
"""

import frappe
from frappe.tests import IntegrationTestCase

from erpnext.setup.industry_templates import apply, engine


class TestApplyTemplates(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.company = frappe.db.get_value("Company", {}, "name")

	def test_every_template_applies_in_both_languages_without_failures(self):
		for template in engine.available():
			for lang in ("en", "it"):
				with self.subTest(template=template, lang=lang):
					first = apply.apply_template(template, self.company, lang)
					self.assertEqual(first["failed"], [], first["failed"])
					again = apply.apply_template(template, self.company, lang)  # idempotente
					self.assertEqual((again["created"], again["failed"]), ([], []))

	def test_first_run_applies_settings_over_wizard_values(self):
		frappe.db.set_single_value("Stock Settings", "valuation_method", "FIFO")  # lo scrive il wizard
		res = apply.apply_template("wholesale", self.company, "en", fresh=True)
		self.assertEqual(frappe.db.get_single_value("Stock Settings", "valuation_method"), "Moving Average")
		self.assertIn(("Stock Settings", "valuation_method", "Moving Average"), res["settings"])

	def test_settings_of_a_site_in_use_are_not_overridden(self):
		frappe.db.set_single_value("Stock Settings", "valuation_method", "FIFO")
		res = apply.apply_template("wholesale", self.company, "en")  # non e' il primo avvio
		self.assertNotIn("valuation_method", [s[1] for s in res["settings"]])
		self.assertEqual(frappe.db.get_single_value("Stock Settings", "valuation_method"), "FIFO")

	def test_italian_payment_codes_are_set(self):
		frappe.db.delete("Mode of Payment", {"name": ["in", ["Bank transfer", "Ri.Ba. (bank collection)"]]})
		apply.apply_template("wholesale", self.company, "en")
		if frappe.get_meta("Mode of Payment").has_field("mode_of_payment_code"):
			self.assertEqual(frappe.db.get_value("Mode of Payment", "Bank transfer", "mode_of_payment_code"), "MP05-Bonifico")
			self.assertEqual(frappe.db.get_value("Mode of Payment", "Ri.Ba. (bank collection)", "mode_of_payment_code"), "MP12-RIBA")

	def test_unknown_template_is_refused(self):
		with self.assertRaises(Exception):
			apply.apply_template("../etc/passwd", self.company, "en")

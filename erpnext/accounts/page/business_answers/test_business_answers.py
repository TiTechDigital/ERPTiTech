# Copyright (c) 2026, TiTech Digital and Contributors
# License: GNU General Public License v3. See license.txt
"""Test di integrazione (richiedono un sito Frappe): leggono fatture e pagamenti veri e controllano numeri e permessi.

Si esegue con: bench --site <sito> run-tests --module erpnext.accounts.page.business_answers.test_business_answers
"""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import add_days, nowdate

from erpnext.accounts.page.business_answers import business_answers as ba

TODAY = nowdate()


def _company():
	return frappe.db.get_value("Company", {}, "name")


def _party(doctype, name):
	if frappe.db.exists(doctype, name):
		return name
	group_dt = f"{doctype} Group"
	group = frappe.get_all(group_dt, filters={"is_group": 0}, pluck="name", limit=1)[0]
	values = {"doctype": doctype, f"{doctype.lower()}_name": name, f"{doctype.lower()}_group": group}
	if doctype == "Customer":
		values["territory"] = frappe.get_all("Territory", filters={"is_group": 0}, pluck="name", limit=1)[0]
	frappe.get_doc(values).insert(ignore_permissions=True)
	return name


def _item():
	code = "TEST-BA-ITEM"
	if not frappe.db.exists("Item", code):
		frappe.get_doc(
			doctype="Item", item_code=code, item_name=code, is_stock_item=0, stock_uom="Nos",
			item_group=frappe.get_all("Item Group", filters={"is_group": 0}, pluck="name", limit=1)[0],
		).insert(ignore_permissions=True)
	return code


def _settings_no():
	for dt, f in (("Buying Settings", "po_required"), ("Buying Settings", "pr_required")):
		frappe.db.set_single_value(dt, f, "No")


def _bill(supplier, days_ago, due_in, rate, hold=False):
	company = _company()
	doc = frappe.get_doc(
		doctype="Purchase Invoice", company=company, supplier=supplier, set_posting_time=1,
		posting_date=add_days(TODAY, -days_ago), bill_no=f"BA-{supplier}-{days_ago}-{rate}", bill_date=add_days(TODAY, -days_ago),
		due_date=add_days(TODAY, due_in), items=[{"item_code": _item(), "qty": 1, "rate": rate}],
	).insert(ignore_permissions=True)
	doc.submit()
	if hold:
		frappe.db.set_value("Purchase Invoice", doc.name, "on_hold", 1)
	return doc


class TestBusinessAnswers(IntegrationTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		_settings_no()
		self.company = _company()
		self.supplier = _party("Supplier", f"TEST BA {self._testMethodName}")  # uno per test: i dati non si mescolano

	def card(self, cards, cid):
		return next(c for c in cards if c["id"] == cid)

	def test_payables_numbers_hold_and_credit(self):
		before = ba.get_dashboard(self.company)
		_bill(self.supplier, 40, -10, 1000)               # scaduta
		_bill(self.supplier, 5, 5, 400)                   # in scadenza
		_bill(self.supplier, 90, -60, 250, hold=True)     # bloccata: non e' ne' in ritardo ne' in scadenza
		after = ba.get_dashboard(self.company)
		d0, d1 = self.card(before["cards"], "owe")["details"], self.card(after["cards"], "owe")["details"]
		mine = next(p for p in d1["parties"] if p["party"] == self.supplier)
		self.assertEqual((mine["total"], mine["overdue"]), (1650.0, 1000.0))
		self.assertEqual(mine["max_days_late"], 10)
		self.assertEqual(sum(b["amount"] for b in d1["buckets"]) - sum(b["amount"] for b in d0["buckets"]), 1000.0)
		# la fattura bloccata e' contata nel totale ma non come scaduta/in scadenza
		self.assertTrue(any("on hold" in l or "bloccat" in l for l in self.card(after["cards"], "owe")["lines"]))

	def test_question_about_a_supplier(self):
		_bill(self.supplier, 20, -3, 300)
		res = ba.ask(self.company, f"quanto devo a {self.supplier}?")
		self.assertTrue(res["understood"])
		ans = res["answers"][0]
		self.assertEqual(ans["id"], "party_owe")
		self.assertEqual(ans["lines"][0], f"You owe {self.supplier} 300.00 EUR.")
		self.assertIn("overdue for 3 days", ans["lines"][2])

	def test_unknown_question_gets_suggestions(self):
		res = ba.ask(self.company, "che tempo fa a Roma")
		self.assertFalse(res["understood"])
		self.assertEqual(len(res["suggestions"]), 5)

	def test_validation(self):
		with self.assertRaises(frappe.ValidationError):
			ba.get_dashboard("")
		with self.assertRaises(frappe.DoesNotExistError):
			ba.get_dashboard("Azienda che non esiste")
		with self.assertRaises(frappe.ValidationError):
			ba.get_dashboard(self.company, "2030-02-01", "2030-01-01")
		with self.assertRaises(frappe.ValidationError):
			ba.ask(self.company, "x" * 301)

	def test_permissions(self):
		for user in ("Guest",):
			frappe.set_user(user)
			with self.assertRaises(frappe.PermissionError):
				ba.get_dashboard(self.company)
			with self.assertRaises(frappe.PermissionError):
				ba.ask(self.company, "cosa devo pagare")
		frappe.set_user("Administrator")

	def test_sql_injection_text_is_harmless(self):
		res = ba.ask(self.company, "'; DROP TABLE `tabCompany`; --")
		self.assertFalse(res["understood"])
		self.assertTrue(frappe.db.count("Company") >= 1)

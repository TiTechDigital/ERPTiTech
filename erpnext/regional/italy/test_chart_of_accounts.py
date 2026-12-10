"""Test standalone (senza Frappe) del Piano dei Conti standard italiano.

Esecuzione:  python3 test_chart_of_accounts.py   (da erpnext/regional/italy)
"""
import json
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
CHART = os.path.join(
	HERE, "..", "..", "accounts", "doctype", "account", "chart_of_accounts", "verified",
	"it_piano_dei_conti_standard.json",
)

VALID_TYPES = {
	"Accumulated Depreciation", "Asset Received But Not Billed", "Bank", "Cash", "Chargeable",
	"Capital Work in Progress", "Cost of Goods Sold", "Current Asset", "Current Liability",
	"Depreciation", "Direct Expense", "Direct Income", "Equity", "Expense Account",
	"Expenses Included In Asset Valuation", "Expenses Included In Valuation", "Fixed Asset",
	"Income Account", "Indirect Expense", "Indirect Income", "Liability", "Payable", "Receivable",
	"Round Off", "Round Off for Opening", "Stock", "Stock Adjustment", "Stock Received But Not Billed",
	"Stock Delivered But Not Billed", "Service Received But Not Billed", "Tax", "Temporary",
}
ROOTS = {"Asset", "Liability", "Equity", "Income", "Expense"}
META = {"account_number", "account_type", "is_group", "root_type", "tax_rate"}

# Nomi cercati da Company.set_default_accounts con lingua "it" (erpnext/locale/it.po)
DEFAULT_NAMES = [
	"Stralcio", "Addebiti bancari", "Utile/perdita su cambi", "Utile su cambi", "Perdita su cambi",
	"Utile/perdita da dismissione cespite", "Vendite", "Debitori", "Creditori", "Arrotondamento",
	"Merce in magazzino", "Costo delle merci vendute", "Rettifica magazzino",
	"Merce ricevuta non fatturata", "Costi inclusi nella valorizzazione", "Ammortamento",
	"Fondo ammortamento", "Immobilizzazioni in corso", "Apertura temporanea",
]


def walk(tree, root_type=None, depth=0, path=()):
	for name, node in tree.items():
		if name in META:
			continue
		rt = node.get("root_type", root_type)
		yield name, node, rt, depth, path
		yield from walk(node, rt, depth + 1, path + (name,))


class TestPianoDeiConti(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		with open(CHART, encoding="utf-8") as f:
			cls.data = json.load(f)
		cls.nodes = list(walk(cls.data["tree"]))

	def test_header(self):
		self.assertEqual(self.data["country_code"], "it")
		self.assertTrue(self.data["name"])

	def test_five_roots_with_types(self):
		roots = {n["root_type"] for n in self.data["tree"].values()}
		self.assertEqual(roots, ROOTS)
		self.assertEqual(len(self.data["tree"]), 5)

	def test_account_numbers_unique_and_present(self):
		nums = []
		for name, node, rt, depth, path in self.nodes:
			self.assertTrue(node.get("account_number"), name)
			nums.append(node["account_number"])
		self.assertEqual(len(nums), len(set(nums)), "numeri conto duplicati")

	def test_names_unique(self):
		names = [n[0] for n in self.nodes]
		dup = {x for x in names if names.count(x) > 1}
		self.assertFalse(dup, f"nomi duplicati: {dup}")

	def test_number_hierarchy_and_prefix(self):
		first_digits = {"Asset": "123", "Liability": "4", "Equity": "5", "Income": "6", "Expense": "7"}
		for name, node, rt, depth, path in self.nodes:
			num = node["account_number"]
			self.assertRegex(num, r"^\d{1,3}(\.\d{2})?$", name)
			if depth >= 1:
				self.assertIn(num[0], first_digits[rt], f"{name}: cifra iniziale incoerente con {rt}")
			if depth >= 2:
				parent = self.data["tree"]
				for p in path:
					parent = parent[p]
				self.assertEqual(num.split(".")[0], parent["account_number"], f"{name}: non figlio del mastro")

	def test_leaf_types_valid(self):
		for name, node, rt, depth, path in self.nodes:
			children = [k for k in node if k not in META]
			if not children:
				self.assertIn(node.get("account_type"), VALID_TYPES, name)
				self.assertFalse(node.get("is_group"), name)
			else:
				self.assertEqual(node.get("is_group"), 1, name)
				if node.get("account_type"):
					self.assertIn(node["account_type"], VALID_TYPES)

	def test_type_matches_root(self):
		allowed = {
			"Asset": {"Bank", "Cash", "Current Asset", "Fixed Asset", "Receivable", "Stock", "Tax",
				"Accumulated Depreciation", "Capital Work in Progress", "Temporary",
				"Stock Received But Not Billed", "Service Received But Not Billed",
				"Stock Delivered But Not Billed", "Asset Received But Not Billed"},
			"Liability": {"Payable", "Tax", "Current Liability", "Liability"},
			"Equity": {"Equity"},
			"Income": {"Income Account", "Direct Income", "Indirect Income"},
			"Expense": {"Direct Expense", "Indirect Expense", "Cost of Goods Sold", "Depreciation",
				"Stock Adjustment", "Expenses Included In Valuation", "Expenses Included In Asset Valuation",
				"Round Off", "Round Off for Opening", "Expense Account"},
		}
		for name, node, rt, depth, path in self.nodes:
			t = node.get("account_type")
			if t and not node.get("is_group"):
				self.assertIn(t, allowed[rt], f"{name}: {t} non ammesso in {rt}")

	def test_default_account_names_present(self):
		names = {n[0]: n for n in self.nodes}
		for expected in DEFAULT_NAMES:
			self.assertIn(expected, names, f"manca il conto di default '{expected}'")
			self.assertFalse(names[expected][1].get("is_group"), expected)

	def test_required_account_types_exist(self):
		types = {n[1].get("account_type") for n in self.nodes}
		for t in ("Bank", "Cash", "Receivable", "Payable", "Stock", "Tax", "Round Off", "Depreciation",
				"Accumulated Depreciation", "Stock Adjustment", "Cost of Goods Sold", "Fixed Asset",
				"Temporary", "Expenses Included In Valuation", "Stock Received But Not Billed",
				"Capital Work in Progress"):
			self.assertIn(t, types)

	def test_italian_specifics(self):
		names = " | ".join(n[0] for n in self.nodes)
		for kw in ("IVA a credito", "IVA a debito", "ritenute", "TFR", "Imposta di bollo", "Rivalsa INPS",
				"IRES", "IRAP", "reverse charge", "Erario c/F24", "Corrispettivi", "cessioni intracomunitarie"):
			self.assertIn(kw.lower(), names.lower(), kw)

	def test_single_stock_and_exchange_defaults_unambiguous(self):
		# i lookup per nome devono individuare un solo conto
		for nm in ("Vendite", "Utile/perdita su cambi", "Stralcio", "Addebiti bancari"):
			self.assertEqual([n[0] for n in self.nodes].count(nm), 1, nm)

	def test_size(self):
		self.assertGreater(len(self.nodes), 150)


if __name__ == "__main__":
	unittest.main(verbosity=2)

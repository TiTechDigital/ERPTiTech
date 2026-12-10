import unittest
from decimal import Decimal as D

try:
	from erpnext.erpnext_integrations.payment_gateways import bank_matcher as bm
except ImportError:  # esecuzione standalone senza Frappe
	import bank_matcher as bm


def inv(name, out, party="CUST-1", party_name="Rossi Mario Srl", dt="Sales Invoice", **kw):
	d = dict(doctype=dt, name=name, party=party, party_name=party_name, outstanding=D(str(out)), due_date="2025-03-31", currency="EUR")
	d.update(kw)
	return d


def tx(name, amount, desc="", deposit=True, **kw):
	d = {"name": name, "date": "2025-03-30", "description": desc, "currency": "EUR"}
	d["deposit" if deposit else "withdrawal"] = amount
	d.update(kw)
	return d


class TestReferences(unittest.TestCase):
	def test_variants_found(self):
		i = inv("SINV-2025-00012", 100)
		for text in ("PAGAMENTO SINV-2025-00012", "sinv 2025 00012 saldo", "FT 12/2025", "fattura n.12-2025 rossi", "FATT 2025/12", "SINV202500012"):
			with self.subTest(text):
				self.assertTrue(bm.references_in(text, i), text)

	def test_no_false_positives(self):
		i = inv("SINV-2025-00012", 100)
		for text in ("SINV-2025-000123", "FT 112/2025", "FT 12/2024", "RIF 12", "BONIFICO 2025 12 MARZO"):
			with self.subTest(text):
				self.assertFalse(bm.references_in(text, i), text)

	def test_supplier_bill_number(self):
		i = inv("PINV-2025-00007", 100, dt="Purchase Invoice", bill_no="FE/345/2025")
		self.assertTrue(bm.references_in("PAGAMENTO FATT FE/345/2025", i))
		self.assertTrue(bm.references_in("FE 345 2025", i))


class TestNames(unittest.TestCase):
	def test_similarity(self):
		self.assertGreaterEqual(bm.name_similarity("ROSSI MARIO SRL", "Mario Rossi"), 0.85)
		self.assertGreaterEqual(bm.name_similarity("Rossi Mario S.r.l.", "ROSSI MARIO"), 0.85)
		self.assertLess(bm.name_similarity("Bianchi SpA", "Rossi Mario Srl"), 0.5)
		self.assertEqual(bm.name_similarity("", "x"), 0)


class TestMatchOne(unittest.TestCase):
	def test_reference_and_amount_is_auto(self):
		res = bm.match_all([tx("BT1", 122, "BONIFICO FT 12/2025 ROSSI MARIO")], [inv("SINV-2025-00012", 122), inv("SINV-2025-00013", 50)])
		name, m = res[0]
		self.assertEqual(m.allocations, [("SINV-2025-00012", D("122.00"))])
		self.assertTrue(m.auto)
		self.assertGreaterEqual(m.confidence, D("0.85"))

	def test_amount_only_is_suggestion_never_auto(self):
		_, m = bm.match_all([tx("BT1", 122, "BONIFICO")], [inv("SINV-2025-00012", 122)])[0]
		self.assertIsNotNone(m) if m else None
		if m:
			self.assertFalse(m.auto)

	def test_two_invoices_same_amount_is_ambiguous(self):
		res = bm.match_all([tx("BT1", 100, "BONIFICO ROSSI MARIO")], [inv("A-2025-00001", 100, "C1"), inv("A-2025-00002", 100, "C2", party_name="Altro Cliente")])
		_, m = res[0]
		self.assertTrue(m is None or not m.auto)

	def test_cumulative_payment_by_citation(self):
		_, m = bm.match_all([tx("BT1", 300, "SALDO FT 12/2025 E FT 13/2025")], [inv("SINV-2025-00012", 100), inv("SINV-2025-00013", 200), inv("SINV-2025-00014", 50)])[0]
		self.assertEqual(sorted(a[0] for a in m.allocations), ["SINV-2025-00012", "SINV-2025-00013"])
		self.assertTrue(m.auto)

	def test_cumulative_payment_by_amount_unique_combo(self):
		invs = [inv("S-2025-00001", 100), inv("S-2025-00002", 250), inv("S-2025-00003", 7)]
		_, m = bm.match_all([tx("BT1", 350, "BONIFICO ROSSI MARIO SRL")], invs)[0]
		self.assertEqual(sorted(a[0] for a in m.allocations), ["S-2025-00001", "S-2025-00002"])
		self.assertFalse(m.auto)

	def test_ambiguous_combinations_give_nothing(self):
		invs = [inv("S-1", 100), inv("S-2", 100), inv("S-3", 100), inv("S-4", 100)]
		_, m = bm.match_all([tx("BT1", 200, "BONIFICO")], invs)[0]
		self.assertIsNone(m)

	def test_partial_payment_with_reference(self):
		_, m = bm.match_all([tx("BT1", 40, "ACCONTO FT 12/2025")], [inv("SINV-2025-00012", 122)])[0]
		self.assertEqual(m.allocations, [("SINV-2025-00012", D("40.00"))])
		self.assertTrue(m.partial)
		self.assertFalse(m.auto)

	def test_overpayment_is_not_matched_to_smaller_invoice(self):
		_, m = bm.match_all([tx("BT1", 500, "FT 12/2025")], [inv("SINV-2025-00012", 122)])[0]
		self.assertIsNone(m)

	def test_direction_and_currency(self):
		purchase = inv("PINV-2025-00001", 80, dt="Purchase Invoice", party="SUP-1", party_name="Fornitore Uno", bill_no="77/2025")
		_, out = bm.match_all([tx("BT1", 80, "PAGAMENTO FATT 77/2025", deposit=False)], [purchase])[0]
		self.assertEqual(out.allocations[0][0], "PINV-2025-00001")
		_, wrong = bm.match_all([tx("BT2", 80, "FATT 77/2025", deposit=True)], [purchase])[0]
		self.assertIsNone(wrong)
		_, cur = bm.match_all([tx("BT3", 80, "FATT 77/2025", deposit=False, currency="USD")], [purchase])[0]
		self.assertIsNone(cur)

	def test_iban_boosts_confidence(self):
		i = inv("SINV-2025-00012", 122, party_iban="IT60X0542811101000000123456")
		_, a = bm.match_all([tx("BT1", 122, "BONIFICO", bank_party_iban="IT60 X054 2811 1010 0000 0123 456")], [i])[0]
		_, b = bm.match_all([tx("BT1", 122, "BONIFICO")], [i])[0]
		self.assertGreater(a.confidence, b.confidence if b else 0)

	def test_batch_never_double_allocates(self):
		invs = [inv("SINV-2025-00012", 122)]
		res = bm.match_all([tx("BT1", 122, "FT 12/2025"), tx("BT2", 122, "FT 12/2025")], invs)
		got = [m for _, m in res if m]
		self.assertEqual(len(got), 1)

	def test_second_transaction_uses_remaining_amount(self):
		invs = [inv("SINV-2025-00012", 100)]
		res = dict(bm.match_all([tx("BT1", 40, "ACCONTO FT 12/2025"), tx("BT2", 60, "SALDO FT 12/2025")], invs))
		self.assertEqual(res["BT1"].allocations[0][1], D("40.00"))
		self.assertEqual(res["BT2"].allocations[0][1], D("60.00"))

	def test_nothing_to_match(self):
		self.assertEqual(bm.match_all([tx("BT1", 5, "COMMISSIONI")], []), [("BT1", None)])
		self.assertEqual(bm.match_all([], [inv("A", 1)]), [])

	def test_zero_outstanding_ignored(self):
		self.assertIsNone(bm.match_all([tx("BT1", 10, "FT 12/2025")], [inv("SINV-2025-00012", 0)])[0][1])


if __name__ == "__main__":
	unittest.main()

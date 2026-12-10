import unittest

try:
	from erpnext.erpnext_integrations.omnichannel import stokka_port as sp
	from erpnext.erpnext_integrations.omnichannel.availability import Rules, StockLedger
except ImportError:  # esecuzione standalone senza Frappe
	import stokka_port as sp
	from availability import Rules, StockLedger


class T(unittest.TestCase):
	def test_number_is_stable_and_scoped(self):
		a = sp.sale_number("conn1", "s1")
		self.assertEqual(a, sp.sale_number("conn1", "s1"))
		self.assertNotEqual(a, sp.sale_number("conn2", "s1"))
		self.assertRegex(a, r"^TP-[a-f0-9]{32}$")

	def test_body_merges_and_validates(self):
		b = sp.build_body("c", "s", [("B", 1), ("A", 2), ("A", 1)])
		self.assertEqual(b["lines"], [{"sku": "A", "quantity": 3}, {"sku": "B", "quantity": 1}])
		for bad in ([], [("A", 0)], [("A", 1.5)], [("", 1)]):
			with self.assertRaises(sp.CounterSaleError):
				sp.build_body("c", "s", bad)

	def test_send_marks_ledger_booked(self):
		led = StockLedger(Rules())
		led.update_on_hand({"A": 5})
		led.reserve("pos:s1:A", "A", 2, "pos", force=True)
		led.confirm_out("pos:s1:A", booked=False)
		self.assertEqual(led.pending_booking(), {"A": 2})
		sent = []
		def post(path, body):
			sent.append((path, body))
			return {"number": body["number"], "status": "booked", "shortfall": [{"sku": "A", "missing": 1}]}
		out = sp.send(post, "c", "s1", [("A", 2)], led)
		self.assertEqual(out, {"shortfall": [{"sku": "A", "missing": 1}]})
		self.assertEqual(sent[0][0], "/integrations/titecherp/counter-sales")
		self.assertEqual(led.pending_booking(), {})

	def test_bad_answer_leaves_ledger_untouched(self):
		led = StockLedger(Rules()); led.update_on_hand({"A": 5})
		led.reserve("pos:s1:A", "A", 1, "pos", force=True); led.confirm_out("pos:s1:A", booked=False)
		with self.assertRaises(sp.CounterSaleError):
			sp.send(lambda p, b: {"number": "TP-x", "status": "booked"}, "c", "s1", [("A", 1)], led)
		self.assertEqual(led.pending_booking(), {"A": 1})

	def test_transport_error_propagates_and_keeps_pending(self):
		led = StockLedger(Rules()); led.update_on_hand({"A": 5})
		led.reserve("pos:s1:A", "A", 1, "pos", force=True); led.confirm_out("pos:s1:A", booked=False)
		def down(p, b): raise ConnectionError("stokka down")
		with self.assertRaises(ConnectionError):
			sp.send(down, "c", "s1", [("A", 1)], led)
		self.assertEqual(led.pending_booking(), {"A": 1})


if __name__ == "__main__":
	unittest.main()

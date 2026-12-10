import unittest
from decimal import Decimal as Dec

try:
	from erpnext.erpnext_integrations.omnichannel import pos
	from erpnext.erpnext_integrations.omnichannel.availability import Rules, StockLedger
except ImportError:  # esecuzione standalone senza Frappe
	import pos
	from availability import Rules, StockLedger


def sale(id="s1", number=1, till="T1", lines=None, payments=None, **kw):
	lines = lines if lines is not None else [pos.SaleLine("A", 2, Dec("12.20"), Dec(22))]
	payments = payments if payments is not None else [("cash", Dec("24.40"))]
	return pos.Sale(id, till, number, "2025-03-01T10:00:00", lines, payments, **kw)


def server(stock=None):
	led = StockLedger(Rules())
	led.update_on_hand(stock or {"A": 10, "B": 1})
	docs = []
	srv = pos.PosServer(led, lambda s: docs.append(s.id) or f"POS-{len(docs):04d}", lambda s: "RET-" + s.id, known_sku=lambda k: k in ("A", "B"))
	return srv, led, docs


class TestTotals(unittest.TestCase):
	def test_vat_breakdown(self):
		s = sale()
		self.assertEqual(s.total, Dec("24.40"))
		self.assertEqual(s.vat_breakdown(), {Dec(22): (Dec("20.00"), Dec("4.40"))})

	def test_mixed_rates_and_discount(self):
		s = sale(lines=[pos.SaleLine("A", 1, Dec("122.00"), Dec(22), Dec(10)), pos.SaleLine("B", 1, Dec("10.00"), Dec(4))], payments=[("card", Dec("119.80"))])
		self.assertEqual(s.total, Dec("119.80"))
		bd = s.vat_breakdown()
		self.assertEqual(bd[Dec(22)], (Dec("90.00"), Dec("19.80")))
		self.assertEqual(sum(n + t for n, t in bd.values()), s.total)

	def test_validation(self):
		bad = {
			"righe": sale(lines=[]),
			"quantita": sale(lines=[pos.SaleLine("A", 0, Dec(1), Dec(22))]),
			"aliquota": sale(lines=[pos.SaleLine("A", 1, Dec(1), Dec(99))], payments=[("cash", Dec(1))]),
			"metodo": sale(payments=[("bitcoin", Dec("24.40"))]),
			"inferiore": sale(payments=[("cash", Dec(10))]),
			"resto": sale(payments=[("card", Dec(30))]),
		}
		for frag, s in bad.items():
			with self.subTest(frag):
				self.assertTrue(any(frag in e for e in s.validate()), s.validate())

	def test_change_from_cash_ok(self):
		self.assertEqual(sale(payments=[("cash", Dec(50))]).validate(), [])


class TestServer(unittest.TestCase):
	def test_apply_once_and_reserve_stock(self):
		srv, led, docs = server()
		r1 = srv.sync([sale()])[0]
		r2 = srv.sync([sale()])[0]
		self.assertEqual((r1.status, r2.status, r2.erp_doc), ("applied", "duplicate", "POS-0001"))
		self.assertEqual(len(docs), 1)
		self.assertEqual(led.available("A", "web"), 8)

	def test_same_id_different_content_conflicts(self):
		srv, _, _ = server()
		srv.sync([sale()])
		r = srv.sync([sale(lines=[pos.SaleLine("A", 3, Dec("12.20"), Dec(22))], payments=[("cash", Dec("40"))])])[0]
		self.assertEqual(r.status, "conflict")

	def test_sale_beyond_stock_is_accepted_and_reported(self):
		srv, led, _ = server({"A": 1})
		r = srv.sync([sale()])[0]
		self.assertEqual(r.status, "applied")
		self.assertEqual(srv.reconciliation(), {"A": 1})
		self.assertEqual(led.available("A", "web"), 0)

	def test_unknown_sku_rejected_without_touching_stock(self):
		srv, led, docs = server()
		r = srv.sync([sale(lines=[pos.SaleLine("ZZZ", 1, Dec(1), Dec(22))], payments=[("cash", Dec(1))])])[0]
		self.assertEqual(r.status, "rejected")
		self.assertEqual(docs, [])

	def test_offline_batch_processed_in_till_order(self):
		srv, _, docs = server({"A": 100})
		batch = [sale(id=f"s{n}", number=n) for n in (3, 1, 2)]
		self.assertEqual([r.sale_id for r in srv.sync(batch)], ["s1", "s2", "s3"])
		self.assertEqual(docs, ["s1", "s2", "s3"])

	def test_one_bad_sale_does_not_block_the_batch(self):
		srv, _, _ = server()
		res = srv.sync([sale(id="ok1", number=1), sale(id="bad", number=2, payments=[("cash", Dec(1))]), sale(id="ok2", number=3)])
		self.assertEqual([r.status for r in res], ["applied", "rejected", "applied"])

	def test_failed_invoice_creation_leaves_no_hold(self):
		led = StockLedger(Rules()); led.update_on_hand({"A": 5})
		def boom(s): raise pos.StockError("db")
		srv = pos.PosServer(led, boom)
		self.assertEqual(srv.sync([sale()])[0].status, "rejected")
		self.assertEqual(led.held("A"), 0)

	def test_refund_limits(self):
		srv, _, _ = server()
		srv.sync([sale()])
		ref = lambda i, q, n: sale(id=i, number=n, lines=[pos.SaleLine("A", q, Dec("12.20"), Dec(22))], payments=[("cash", Dec("12.20") * q)], refund_of="s1")
		self.assertEqual(srv.sync([ref("r1", 1, 2)])[0].status, "applied")
		self.assertEqual(srv.sync([ref("r2", 2, 3)])[0].status, "rejected")  # ne resta 1
		self.assertEqual(srv.sync([ref("r3", 1, 4)])[0].status, "applied")
		self.assertEqual(srv.sync([ref("r4", 1, 5)])[0].status, "rejected")
		orphan = sale(id="r9", number=9, refund_of="nope")
		self.assertIn("sconosciuta", srv.sync([orphan])[0].detail)


class TestClose(unittest.TestCase):
	def test_numbering_gaps(self):
		self.assertEqual(pos.check_numbering([sale(id="a", number=1), sale(id="b", number=4), sale(id="c", number=1, till="T2")]), {"T1": [2, 3]})
		self.assertEqual(pos.check_numbering([]), {})

	def test_close_day(self):
		sales = [
			sale(id="a", number=1, payments=[("cash", Dec(50))]),  # resto 25.60 -> incasso 24.40
			sale(id="b", number=2, lines=[pos.SaleLine("B", 1, Dec("10.00"), Dec(22))], payments=[("card", Dec("10.00"))]),
			sale(id="r", number=3, lines=[pos.SaleLine("A", 1, Dec("12.20"), Dec(22))], payments=[("cash", Dec("12.20"))], refund_of="a"),
		]
		c = pos.close_day(sales, opening_float=100, counted_cash=111.80)
		self.assertEqual(c["by_method"], {"cash": Dec("12.20"), "card": Dec("10.00")})
		self.assertEqual(c["expected_cash"], Dec("112.20"))
		self.assertEqual(c["difference"], Dec("-0.40"))
		self.assertEqual(c["gross"], Dec("22.20"))
		self.assertEqual(c["vat"][Dec(22)][0] + c["vat"][Dec(22)][1], Dec("22.20"))
		self.assertEqual(c["gaps"], {})


if __name__ == "__main__":
	unittest.main()

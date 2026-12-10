import threading
import unittest

try:
	from erpnext.erpnext_integrations.omnichannel.availability import Insufficient, Rules, StockError, StockLedger
except ImportError:  # esecuzione standalone senza Frappe
	from availability import Insufficient, Rules, StockError, StockLedger


class Clock:
	def __init__(self):
		self.t = 1000.0

	def __call__(self):
		return self.t


def make(on_hand=None, **rules):
	c = Clock()
	led = StockLedger(Rules(**rules), clock=c)
	led.update_on_hand(on_hand or {"A": 10}, fetched_at=c.t)
	return led, c


class T(unittest.TestCase):
	def test_basic_reserve_and_available(self):
		led, _ = make()
		self.assertEqual(led.available("A", "web"), 10)
		led.reserve("o1", "A", 4, "web")
		self.assertEqual(led.available("A", "web"), 6)
		self.assertEqual(led.available("A", "pos"), 6)

	def test_cannot_oversell(self):
		led, _ = make()
		led.reserve("o1", "A", 10, "web")
		with self.assertRaises(Insufficient):
			led.reserve("o2", "A", 1, "pos")
		self.assertEqual(led.available("A", "web"), 0)

	def test_idempotent_and_conflict(self):
		led, _ = make()
		led.reserve("o1", "A", 4, "web")
		led.reserve("o1", "A", 4, "web")
		self.assertEqual(led.held("A"), 4)
		with self.assertRaises(StockError):
			led.reserve("o1", "A", 5, "web")

	def test_invalid_qty(self):
		led, _ = make()
		for q in (0, -1):
			with self.assertRaises(StockError):
				led.reserve("x", "A", q, "web")

	def test_safety_stock_hides_from_web_not_from_till(self):
		led, _ = make(safety=3)
		self.assertEqual(led.available("A", "web"), 7)
		self.assertEqual(led.available("A", "pos"), 10)
		with self.assertRaises(Insufficient):
			led.reserve("o1", "A", 8, "web")
		led.reserve("p1", "A", 10, "pos")

	def test_channel_shares(self):
		led, _ = make({"A": 100}, shares={"web": 60, "marketplace": 30})
		self.assertEqual(led.available("A", "web"), 60)
		self.assertEqual(led.available("A", "marketplace"), 30)
		led.reserve("w1", "A", 60, "web")
		self.assertEqual(led.available("A", "web"), 0)
		self.assertEqual(led.available("A", "marketplace"), 30)
		self.assertEqual(led.available("A", "pos"), 40)
		with self.assertRaises(Insufficient):
			led.reserve("w2", "A", 1, "web")

	def test_shares_over_100_rejected(self):
		with self.assertRaises(ValueError):
			StockLedger(Rules(shares={"a": 70, "b": 40}))

	def test_pos_force_creates_shortfall(self):
		led, _ = make({"A": 2})
		led.reserve("p1", "A", 5, "pos", force=True)
		self.assertEqual(led.shortfalls(), {"A": 3})
		self.assertEqual(led.available("A", "web"), 0)

	def test_ttl_expiry_frees_stock(self):
		led, c = make()
		led.reserve("o1", "A", 10, "web", ttl=600)
		self.assertEqual(led.available("A", "web"), 0)
		c.t += 601
		self.assertEqual(led.available("A", "web"), 10)
		self.assertEqual(led.purge_expired(), ["o1"])

	def test_confirmed_hold_does_not_expire_and_survives_stale_snapshot(self):
		led, c = make()
		led.reserve("o1", "A", 4, "web", ttl=600)
		c.t += 10
		led.confirm_out("o1")  # spedito a t=1010
		c.t += 2000
		self.assertEqual(led.available("A", "web"), 6)  # non e' scaduta
		# lettura Stokka scattata PRIMA della spedizione: giacenza ancora 10 -> la prenotazione resta
		led.update_on_hand({"A": 10}, fetched_at=1005)
		self.assertEqual(led.available("A", "web"), 6)
		# lettura successiva: Stokka mostra 6 -> prenotazione chiusa, nessun doppio conteggio
		led.update_on_hand({"A": 6}, fetched_at=c.t)
		self.assertEqual(led.held("A"), 0)
		self.assertEqual(led.available("A", "web"), 6)

	def test_till_sale_stays_held_until_booked_in_stokka(self):
		led, c = make()
		led.reserve("p1", "A", 3, "pos", force=True)
		led.confirm_out("p1", booked=False)
		c.t += 5
		led.update_on_hand({"A": 10}, fetched_at=c.t)  # Stokka non sa della vendita: resta impegnata
		self.assertEqual(led.available("A", "web"), 7)
		self.assertEqual(led.pending_booking(), {"A": 3})
		c.t += 5
		led.mark_booked("p1")
		led.update_on_hand({"A": 10}, fetched_at=c.t - 1)  # lettura prima della registrazione: resta
		self.assertEqual(led.available("A", "web"), 7)
		c.t += 5
		led.update_on_hand({"A": 7}, fetched_at=c.t)
		self.assertEqual(led.held("A"), 0)
		self.assertEqual(led.pending_booking(), {})

	def test_mark_booked_needs_confirmation(self):
		led, _ = make()
		led.reserve("o1", "A", 1, "web")
		with self.assertRaises(StockError):
			led.mark_booked("o1")

	def test_release_gives_stock_back(self):
		led, _ = make()
		led.reserve("o1", "A", 4, "web")
		self.assertTrue(led.release("o1"))
		self.assertFalse(led.release("o1"))
		self.assertEqual(led.available("A", "web"), 10)

	def test_confirm_unknown(self):
		led, _ = make()
		with self.assertRaises(StockError):
			led.confirm_out("nope")

	def test_negative_snapshot_rejected(self):
		led, _ = make()
		with self.assertRaises(StockError):
			led.update_on_hand({"A": -1})

	def test_unknown_sku_has_zero(self):
		led, _ = make()
		self.assertEqual(led.available("Z", "web"), 0)

	def test_concurrent_reservations_never_oversell(self):
		led, _ = make({"A": 50})
		ok, fail = [], []

		def worker(i):
			try:
				led.reserve(f"r{i}", "A", 1, "web" if i % 2 else "pos")
				ok.append(i)
			except Insufficient:
				fail.append(i)

		threads = [threading.Thread(target=worker, args=(i,)) for i in range(200)]
		[t.start() for t in threads]
		[t.join() for t in threads]
		self.assertEqual((len(ok), len(fail)), (50, 150))
		self.assertEqual(led.available("A", "pos"), 0)

	def test_snapshot_view(self):
		led, _ = make({"A": 10, "B": 0}, safety=2)
		self.assertEqual(led.snapshot("web"), {"A": 8, "B": 0})


if __name__ == "__main__":
	unittest.main()

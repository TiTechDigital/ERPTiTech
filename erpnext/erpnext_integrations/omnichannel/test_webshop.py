import json
import unittest
from decimal import Decimal as Dec

try:
	from erpnext.erpnext_integrations.omnichannel import webshop as ws
	from erpnext.erpnext_integrations.omnichannel.availability import Rules, StockLedger
except ImportError:  # esecuzione standalone senza Frappe
	import webshop as ws
	from availability import Rules, StockLedger

WOO = {
	"id": 727, "number": "727", "status": "processing", "currency": "EUR", "total": "73.20", "date_created_gmt": "2025-03-01T10:00:00",
	"payment_method": "stripe", "customer_note": "Citofono 3",
	"billing": {"first_name": "Mario", "last_name": "Rossi", "email": "Mario@Example.it", "phone": "333", "address_1": "Via Roma 1", "city": "Novara", "postcode": "28100", "country": "IT", "company": ""},
	"shipping": {"first_name": "Mario", "last_name": "Rossi", "address_1": "Via Roma 1", "city": "Novara", "postcode": "28100", "country": "IT"},
	"line_items": [{"sku": "TSHIRT-M", "quantity": 2, "total": "40.00", "name": "Maglietta"}, {"sku": "CAP-1", "quantity": 1, "total": "15.00", "name": "Cappello"}],
	"shipping_lines": [{"total": "5.00"}],
}
SHOP = {
	"id": 820982911946154508, "name": "#1001", "email": "anna@example.com", "financial_status": "paid", "currency": "EUR", "total_price": "122.00", "taxes_included": False,
	"created_at": "2025-03-01T10:00:00+01:00", "note": None, "payment_gateway_names": ["shopify_payments"],
	"customer": {"first_name": "Anna", "last_name": "Bianchi"},
	"shipping_address": {"name": "Anna Bianchi", "address1": "Via Milano 2", "city": "Torino", "zip": "10100", "country_code": "IT"},
	"line_items": [{"sku": "TSHIRT-M", "quantity": 2, "price": "50.00", "total_discount": "0.00", "title": "Maglietta", "tax_lines": [{"rate": 0.22, "price": "22.00"}]}],
	"shipping_lines": [],
}


def ledger(**stock):
	led = StockLedger(Rules())
	led.update_on_hand(stock or {"TSHIRT-M": 10, "CAP-1": 5})
	return led


class TestSignatures(unittest.TestCase):
	def test_roundtrip_and_tamper(self):
		body = json.dumps(WOO).encode()
		sig = ws.sign(body, "segreto")
		self.assertTrue(ws.verify_signature(body, sig, "segreto"))
		self.assertFalse(ws.verify_signature(body + b" ", sig, "segreto"))
		self.assertFalse(ws.verify_signature(body, sig, "altro"))
		self.assertFalse(ws.verify_signature(body, None, "segreto"))
		self.assertFalse(ws.verify_signature(body, sig, ""))

	def test_known_vector(self):
		# HMAC-SHA256("key", "The quick brown fox jumps over the lazy dog") in base64
		self.assertEqual(ws.sign(b"The quick brown fox jumps over the lazy dog", "key"), "97yD9DBThCSxMpjmqm+xQ+9NWaFJRhdZl0edvC0aPNg=")


class TestNormalize(unittest.TestCase):
	def test_woocommerce(self):
		o = ws.normalize_woocommerce(WOO)
		self.assertEqual((o.channel, o.external_id, o.status, o.currency), ("woocommerce", "727", "paid", "EUR"))
		self.assertEqual([(l.sku, l.qty, l.unit_net) for l in o.lines], [("TSHIRT-M", 2, Dec(20)), ("CAP-1", 1, Dec(15))])
		self.assertEqual(o.shipping_net, Dec(5))
		self.assertEqual(o.customer["email"], "mario@example.it")
		self.assertEqual(o.validate(), [])

	def test_shopify(self):
		o = ws.normalize_shopify(SHOP)
		self.assertEqual((o.key, o.status), ("shopify:820982911946154508", "paid"))
		self.assertEqual(o.lines[0].unit_net, Dec(50))
		self.assertEqual(o.lines[0].tax_rate, Dec("22.00"))
		self.assertEqual(o.validate(), [])

	def test_shopify_tax_included_and_discount(self):
		p = json.loads(json.dumps(SHOP))
		p["taxes_included"] = True
		p["line_items"][0].update(price="61.00", total_discount="0.00")
		self.assertEqual(ws.money(ws.normalize_shopify(p).lines[0].unit_net), Dec("50.00"))

	def test_shopify_cancelled(self):
		p = dict(SHOP, cancelled_at="2025-03-02T00:00:00Z")
		self.assertEqual(ws.normalize_shopify(p).status, "cancelled")

	def test_bad_payloads(self):
		for fn, p in ((ws.normalize_woocommerce, {}), (ws.normalize_shopify, {"id": 1, "line_items": [{"quantity": "1.5", "price": "1"}]}), (ws.normalize_woocommerce, dict(WOO, line_items=[{"sku": "A", "quantity": 0.5, "total": 1}]))):
			with self.assertRaises(ws.ShopError):
				fn(p)

	def test_validation(self):
		o = ws.normalize_woocommerce(dict(WOO, currency="", line_items=[{"sku": "", "quantity": 1, "total": "1"}], billing={}))
		errs = " | ".join(o.validate())
		for frag in ("valuta", "SKU mancante", "cliente"):
			self.assertIn(frag, errs)

	def test_fingerprint_changes_with_content(self):
		a, b = ws.normalize_woocommerce(WOO), ws.normalize_woocommerce(dict(WOO, line_items=[WOO["line_items"][0]]))
		self.assertNotEqual(a.fingerprint(), b.fingerprint())
		self.assertEqual(a.fingerprint(), ws.normalize_woocommerce(WOO).fingerprint())


class Env:
	def __init__(self, **kw):
		self.created = []
		self.t = 1000.0
		self.fail_create = None
		self.led = ledger()
		self.imp = ws.Importer(self.led, self.create, lambda s: s in ("TSHIRT-M", "CAP-1"), clock=lambda: self.t, **kw)

	def create(self, order):
		if self.fail_create:
			raise self.fail_create
		self.created.append(order.key)
		return f"SO-{len(self.created):04d}"


class TestImporter(unittest.TestCase):
	def test_imports_once_even_if_webhook_repeats(self):
		e = Env()
		o = ws.normalize_woocommerce(WOO)
		r1 = e.imp.handle(o)
		r2 = e.imp.handle(o)
		self.assertEqual((r1.state, r1.erp_order, r2.erp_order), ("imported", "SO-0001", "SO-0001"))
		self.assertEqual(len(e.created), 1)
		self.assertEqual(e.led.held("TSHIRT-M"), 2)
		e.t += 10_000  # la prenotazione non scade dopo l'importazione
		self.assertEqual(e.led.available("TSHIRT-M", "web"), 8)

	def test_unpaid_ignored_unless_enabled(self):
		pending = ws.normalize_woocommerce(dict(WOO, status="pending"))
		e = Env()
		self.assertEqual(e.imp.handle(pending).state, "ignored")
		self.assertEqual(e.created, [])
		e2 = Env(import_unpaid=True)
		self.assertEqual(e2.imp.handle(pending).state, "imported")

	def test_unknown_sku_is_dead_with_reason(self):
		e = Env()
		o = ws.normalize_woocommerce(dict(WOO, line_items=[{"sku": "NOPE", "quantity": 1, "total": "1"}]))
		r = e.imp.handle(o)
		self.assertEqual(r.state, "dead")
		self.assertIn("NOPE", r.error)
		self.assertEqual(e.led.held("NOPE"), 0)

	def test_temporary_error_retries_with_backoff_then_succeeds(self):
		e = Env()
		e.fail_create = RuntimeError("db down")
		o = ws.normalize_woocommerce(WOO)
		r = e.imp.handle(o)
		self.assertEqual((r.state, r.attempts), ("failed", 1))
		self.assertEqual(e.led.held("TSHIRT-M"), 0)  # nessuna prenotazione orfana
		self.assertEqual(e.imp.handle(o).attempts, 1)  # troppo presto: non riprova
		e.t += 31
		self.assertEqual(e.imp.due(), [o.key])
		e.fail_create = None
		self.assertEqual(e.imp.handle(o).state, "imported")
		self.assertEqual(len(e.created), 1)

	def test_gives_up_after_max_attempts(self):
		e = Env()
		e.fail_create = RuntimeError("x")
		o = ws.normalize_woocommerce(WOO)
		for _ in range(ws.Importer.MAX_ATTEMPTS):
			e.t += 4000
			r = e.imp.handle(o)
		self.assertEqual(r.state, "dead")

	def test_backoff_growth_is_capped(self):
		self.assertEqual([ws.Importer.backoff(n) for n in (1, 2, 3)], [30, 60, 120])
		self.assertEqual(ws.Importer.backoff(30), 3600)

	def test_paid_order_beyond_stock_is_still_imported_and_flagged(self):
		e = Env()
		o = ws.normalize_woocommerce(dict(WOO, line_items=[{"sku": "CAP-1", "quantity": 9, "total": "90"}]))
		self.assertEqual(e.imp.handle(o).state, "imported")
		self.assertEqual(e.led.shortfalls(), {"CAP-1": 4})

	def test_unpaid_beyond_stock_fails_without_hold(self):
		e = Env(import_unpaid=True)
		o = ws.normalize_woocommerce(dict(WOO, status="pending", line_items=[{"sku": "CAP-1", "quantity": 9, "total": "90"}]))
		r = e.imp.handle(o)
		self.assertEqual(r.state, "failed")
		self.assertIn("insufficiente", r.error)
		self.assertEqual(e.led.held("CAP-1"), 0)

	def test_cancellation_after_import_flags_for_manual_erp_cancel(self):
		e = Env()
		e.imp.handle(ws.normalize_woocommerce(WOO))
		r = e.imp.handle(ws.normalize_woocommerce(dict(WOO, status="cancelled")))
		self.assertEqual(r.state, "cancelled")
		self.assertIn("SO-0001", r.error)
		self.assertEqual(e.led.held("TSHIRT-M"), 0)

	def test_change_after_import_is_flagged_not_duplicated(self):
		e = Env()
		e.imp.handle(ws.normalize_woocommerce(WOO))
		r = e.imp.handle(ws.normalize_woocommerce(dict(WOO, line_items=[WOO["line_items"][0]])))
		self.assertEqual(r.state, "imported")
		self.assertIn("cambiato", r.error)
		self.assertEqual(len(e.created), 1)

	def test_two_shops_same_id_do_not_collide(self):
		e = Env()
		a = ws.normalize_woocommerce(WOO)
		b = ws.normalize_shopify(dict(SHOP, id=727))
		e.imp.handle(a)
		e.imp.handle(b)
		self.assertEqual(len(e.created), 2)


class TestStockPush(unittest.TestCase):
	def test_only_changes_are_sent_in_batches(self):
		led = ledger(**{f"S{i:03d}": 5 for i in range(250)})
		p = ws.StockPusher(led, "web", batch=100)
		sent_batches = []
		self.assertEqual(p.run(sent_batches.append), (250, []))
		self.assertEqual([len(b) for b in sent_batches], [100, 100, 50])
		self.assertEqual(p.plan(), [])
		led.reserve("o1", "S003", 2, "web")
		plan = p.plan()
		self.assertEqual(plan, [[("S003", 3)]])

	def test_failed_batch_is_retried_next_time(self):
		led = ledger(A=4, B=6)
		p = ws.StockPusher(led, "web")
		def boom(batch):
			raise ConnectionError("shop down")
		sent, failed = p.run(boom)
		self.assertEqual(sent, 0)
		self.assertEqual(len(failed), 1)
		self.assertEqual(p.run(lambda b: None)[0], 2)

	def test_full_resync_and_subset(self):
		led = ledger(A=1, B=2)
		p = ws.StockPusher(led, "web")
		p.run(lambda b: None)
		self.assertEqual(p.plan(), [])
		self.assertEqual(p.plan(full=True), [[("A", 1), ("B", 2)]])
		self.assertEqual(p.plan(skus=["B", "ZZ"], full=True), [[("B", 2), ("ZZ", 0)]])


if __name__ == "__main__":
	unittest.main()

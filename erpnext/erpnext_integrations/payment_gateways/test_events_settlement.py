import unittest
from datetime import date
from decimal import Decimal as D

try:
	from erpnext.erpnext_integrations.payment_gateways import events as ev, settlement as st
except ImportError:  # esecuzione standalone senza Frappe
	import events as ev
	import settlement as st


class TestMinor(unittest.TestCase):
	def test_currencies(self):
		self.assertEqual(ev.minor(12345, "eur"), D("123.45"))
		self.assertEqual(ev.minor(1000, "JPY"), D(1000))
		self.assertEqual(ev.minor(1234, "KWD"), D("1.234"))
		for bad in (1.5, True, None, "1.5"):
			with self.assertRaises(ev.EventError):
				ev.minor(bad, "EUR")


class TestStripe(unittest.TestCase):
	def pi(self, **o):
		obj = {"id": "pi_1", "amount": 12200, "amount_received": 12200, "currency": "eur", "metadata": {"invoice": "SINV-2025-00012"}, "receipt_email": "A@B.it", "created": 1740823200, "latest_charge": "ch_1"}
		obj.update(o)
		return {"id": "evt_1", "type": "payment_intent.succeeded", "data": {"object": obj}}

	def test_payment(self):
		t = ev.stripe(self.pi())
		self.assertEqual((t.gateway, t.kind, t.status, t.gross, t.currency, t.reference, t.email), ("stripe", "payment", "succeeded", D("122.00"), "EUR", "SINV-2025-00012", "a@b.it"))
		self.assertEqual(t.extra["charge"], "ch_1")

	def test_fee_from_expanded_balance_transaction(self):
		t = ev.stripe(self.pi(latest_charge={"id": "ch_1", "balance_transaction": {"fee": 215}}))
		self.assertEqual((t.fee, t.net), (D("2.15"), D("119.85")))

	def test_refund_dispute_payout_and_ignored(self):
		r = ev.stripe({"id": "evt_2", "type": "charge.refunded", "created": 1740823200, "data": {"object": {"id": "ch_1", "amount_refunded": 5000, "currency": "eur", "payment_intent": "pi_1"}}})
		self.assertEqual((r.kind, r.gross, r.parent_id), ("refund", D("-50.00"), "pi_1"))
		d = ev.stripe({"id": "e", "type": "charge.dispute.created", "data": {"object": {"id": "dp_1", "amount": 12200, "currency": "eur", "payment_intent": "pi_1"}}})
		self.assertEqual((d.kind, d.gross, d.status), ("dispute", D("-122.00"), "pending"))
		p = ev.stripe({"id": "e", "type": "payout.paid", "data": {"object": {"id": "po_1", "amount": 9800, "currency": "eur", "arrival_date": 1740823200}}})
		self.assertEqual((p.kind, p.gross), ("payout", D("98.00")))
		self.assertIsNone(ev.stripe({"id": "e", "type": "customer.created", "data": {"object": {}}}))

	def test_failed_and_garbage(self):
		self.assertEqual(ev.stripe({"id": "e", "type": "payment_intent.payment_failed", "data": {"object": {"id": "pi", "amount": 100, "currency": "eur"}}}).status, "failed")
		for bad in ({}, {"type": "payment_intent.succeeded", "data": {}}, self.pi(currency="eu")):
			with self.assertRaises(ev.EventError):
				ev.stripe(bad)


class TestPayPal(unittest.TestCase):
	CAP = {"event_type": "PAYMENT.CAPTURE.COMPLETED", "resource": {"id": "CAP1", "status": "COMPLETED", "amount": {"value": "122.00", "currency_code": "EUR"}, "invoice_id": "SINV-2025-00012", "create_time": "2025-03-01T10:00:00Z", "seller_receivable_breakdown": {"gross_amount": {"value": "122.00"}, "paypal_fee": {"value": "4.43", "currency_code": "EUR"}, "net_amount": {"value": "117.57"}}}}

	def test_capture_with_fee(self):
		t = ev.paypal(self.CAP)
		self.assertEqual((t.gross, t.fee, t.net, t.reference, t.status), (D("122.00"), D("4.43"), D("117.57"), "SINV-2025-00012", "succeeded"))

	def test_refund_dispute_and_ignored(self):
		r = ev.paypal({"event_type": "PAYMENT.CAPTURE.REFUNDED", "resource": {"id": "R1", "amount": {"value": "10.00", "currency_code": "EUR"}, "links": [{"rel": "up", "href": "https://api.paypal.com/v2/payments/captures/CAP1"}]}})
		self.assertEqual((r.gross, r.parent_id), (D("-10.00"), "CAP1"))
		d = ev.paypal({"event_type": "CUSTOMER.DISPUTE.CREATED", "resource": {"dispute_id": "PP-D-1", "dispute_amount": {"value": "122.00", "currency_code": "EUR"}, "disputed_transactions": [{"seller_transaction_id": "CAP1"}]}})
		self.assertEqual((d.kind, d.gross, d.parent_id), ("dispute", D("-122.00"), "CAP1"))
		self.assertIsNone(ev.paypal({"event_type": "BILLING.PLAN.CREATED", "resource": {}}))

	def test_denied_and_garbage(self):
		cap = dict(self.CAP, event_type="PAYMENT.CAPTURE.DENIED")
		self.assertEqual(ev.paypal(cap).status, "failed")
		with self.assertRaises(ev.EventError):
			ev.paypal({"event_type": "PAYMENT.CAPTURE.COMPLETED", "resource": {}})


class TestSumUp(unittest.TestCase):
	def test_paid_checkout(self):
		t = ev.sumup_checkout({"id": "c1", "status": "PAID", "amount": 122.0, "currency": "EUR", "checkout_reference": "SINV-1", "date": "2025-03-01T10:00:00Z", "transactions": [{"id": "t1", "transaction_code": "TAAA", "fee_amount": 1.75}]})
		self.assertEqual((t.id, t.gross, t.fee, t.reference, t.status), ("t1", D("122.0"), D("1.75"), "SINV-1", "succeeded"))

	def test_pending_without_tx_and_garbage(self):
		self.assertEqual(ev.sumup_checkout({"id": "c1", "status": "PENDING", "amount": 5, "currency": "EUR"}).status, "pending")
		with self.assertRaises(ev.EventError):
			ev.sumup_checkout({"status": "PAID"})


def tx(id, gross, fee, kind="payment", cur="EUR", status="succeeded"):
	return ev.GatewayTx("stripe", id, kind, status, D(gross), cur, D(fee))


class TestSettlement(unittest.TestCase):
	ACC = {"bank": "Banca", "clearing": "Stripe c/transito", "fees": "Commissioni", "reserve": "Riserva"}

	def test_net_and_refund_math(self):
		self.assertEqual(tx("a", "100", "3").net, D(97))
		self.assertEqual(tx("r", "-20", "0").net, D(-20))

	def test_payout_ok_and_plan_balances(self):
		txs = [tx("a", "100.00", "3.20"), tx("b", "50.00", "1.75"), tx("r", "-20.00", "0")]
		chk = st.verify_payout("125.05", txs, "EUR")
		self.assertTrue(chk.ok, chk.problems)
		self.assertEqual((chk.gross, chk.fees), (D("130.00"), D("4.95")))
		plan = st.journal_plan("125.05", txs, self.ACC)
		self.assertEqual(plan[0], ("Banca", D("125.05"), D(0)))
		self.assertEqual(sum(l[1] for l in plan), sum(l[2] for l in plan))

	def test_mismatch_is_reported_and_blocks_plan(self):
		txs = [tx("a", "100.00", "3.20")]
		chk = st.verify_payout("90.00", txs, "EUR")
		self.assertFalse(chk.ok)
		self.assertEqual(chk.difference, D("-6.80"))
		with self.assertRaises(ValueError):
			st.journal_plan("90.00", txs, self.ACC)

	def test_reserve_and_foreign_currency_and_failed(self):
		txs = [tx("a", "100.00", "3.00")]
		self.assertTrue(st.verify_payout("87.00", txs, "EUR", reserve="10").ok)
		plan = st.journal_plan("87.00", txs, self.ACC, reserve="10")
		self.assertEqual(sum(l[1] for l in plan), sum(l[2] for l in plan))
		self.assertFalse(st.verify_payout("97", [tx("a", "100", "3", cur="USD")], "EUR").ok)
		self.assertFalse(st.verify_payout("97", [tx("a", "100", "3", status="failed")], "EUR").ok)

	def test_find_bank_deposit(self):
		bank = [
			{"name": "BT1", "date": "2025-03-04", "deposit": 125.05, "description": "ACCREDITO STRIPE PAYOUT"},
			{"name": "BT2", "date": "2025-03-04", "deposit": 125.05, "description": "BONIFICO ROSSI"},
			{"name": "BT3", "date": "2025-04-30", "deposit": 125.05, "description": "STRIPE"},
		]
		self.assertEqual(st.find_bank_deposit("stripe", "125.05", date(2025, 3, 3), bank)["name"], "BT1")
		# due candidati senza nome: ambiguo -> nessuna scelta
		self.assertIsNone(st.find_bank_deposit("sumup", "125.05", date(2025, 3, 3), bank[1:2] + [dict(bank[1], name="BT9")]))
		self.assertIsNone(st.find_bank_deposit("stripe", "99", date(2025, 3, 3), bank))
		self.assertIsNone(st.find_bank_deposit("stripe", "125.05", date(2025, 3, 20), bank))


if __name__ == "__main__":
	unittest.main()

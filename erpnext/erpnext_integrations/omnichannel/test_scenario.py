"""Scenario completo: negozio online + cassa + Stokka sulla stessa giacenza."""
import unittest
from decimal import Decimal as Dec

try:
	from erpnext.erpnext_integrations.omnichannel import pos, webshop as ws
	from erpnext.erpnext_integrations.omnichannel.availability import Rules, StockLedger
	from erpnext.erpnext_integrations.omnichannel.test_webshop import WOO
except ImportError:  # esecuzione standalone senza Frappe
	import pos
	import webshop as ws
	from availability import Rules, StockLedger
	from test_webshop import WOO


class TestShared(unittest.TestCase):
	def test_day_in_the_life(self):
		t = [1000.0]
		led = StockLedger(Rules(safety=1), clock=lambda: t[0])
		led.update_on_hand({"TSHIRT-M": 10, "CAP-1": 5}, fetched_at=t[0])  # Stokka
		orders = []
		imp = ws.Importer(led, lambda o: orders.append(o.key) or f"SO-{len(orders)}", lambda s: s in ("TSHIRT-M", "CAP-1"), clock=lambda: t[0])
		till = pos.PosServer(led, lambda s: "POS-" + s.id)
		pusher = ws.StockPusher(led, "web")
		pushed = {}

		def push(batch):
			pushed.update(dict(batch))

		pusher.run(push)
		self.assertEqual(pushed, {"CAP-1": 4, "TSHIRT-M": 9})  # scorta di sicurezza 1 nascosta al web

		# ordine web: 2 magliette + 1 cappello
		self.assertEqual(imp.handle(ws.normalize_woocommerce(WOO)).state, "imported")
		# la cassa vende 3 magliette
		line = pos.SaleLine("TSHIRT-M", 3, Dec("20.00"), Dec(22))
		self.assertEqual(till.sync([pos.Sale("p1", "T1", 1, "x", [line], [("card", Dec("60.00"))])])[0].status, "applied")
		pusher.run(push)
		self.assertEqual(pushed["TSHIRT-M"], 4)  # 10 - 2 web - 3 cassa - 1 scorta
		self.assertEqual(pushed["CAP-1"], 3)

		# Stokka spedisce l'ordine web: la prenotazione resta finche' la giacenza non cala
		for sku in ("TSHIRT-M", "CAP-1"):
			led.confirm_out(f"{WOO and 'woocommerce:727'}:{sku}")
		t[0] += 5
		led.update_on_hand({"TSHIRT-M": 10, "CAP-1": 5}, fetched_at=t[0] - 10)  # lettura vecchia: nessun doppio conteggio
		self.assertEqual(led.available("TSHIRT-M", "web"), 4)
		t[0] += 5
		led.update_on_hand({"TSHIRT-M": 8, "CAP-1": 4}, fetched_at=t[0])  # Stokka dopo la spedizione
		self.assertEqual(led.available("TSHIRT-M", "web"), 4)  # 8 - 3 cassa - 1 scorta
		self.assertEqual(led.available("CAP-1", "web"), 3)

		# la cassa e' ancora da registrare in Stokka
		self.assertEqual(led.pending_booking(), {"TSHIRT-M": 3})
		for ref in [r for r in list(led._holds) if r.startswith("pos:")]:
			led.mark_booked(ref)
		t[0] += 5
		led.update_on_hand({"TSHIRT-M": 5, "CAP-1": 4}, fetched_at=t[0])
		self.assertEqual(led.held("TSHIRT-M"), 0)
		self.assertEqual(led.available("TSHIRT-M", "web"), 4)
		self.assertEqual(till.reconciliation(), {})

	def test_last_piece_race_between_web_and_till(self):
		led = StockLedger(Rules())
		led.update_on_hand({"A": 1})
		imp = ws.Importer(led, lambda o: "SO-1", lambda s: True, import_unpaid=True)
		till = pos.PosServer(led, lambda s: "POS-1")
		till.sync([pos.Sale("p1", "T1", 1, "x", [pos.SaleLine("A", 1, Dec("10"), Dec(22))], [("cash", Dec("10"))])])
		o = ws.normalize_woocommerce(dict(WOO, status="pending", line_items=[{"sku": "A", "quantity": 1, "total": "8"}]))
		r = imp.handle(o)
		self.assertEqual(r.state, "failed")  # il web non vende il pezzo gia' passato in cassa
		self.assertEqual(led.available("A", "web"), 0)


if __name__ == "__main__":
	unittest.main()

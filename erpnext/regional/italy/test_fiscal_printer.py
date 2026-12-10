# Test standalone dell'adattatore registratore telematico, contro un simulatore HTTP locale.
import threading
import unittest
from decimal import Decimal as Dec
from http.server import BaseHTTPRequestHandler, HTTPServer
from xml.etree import ElementTree as ET

try:
	from erpnext.regional.italy import fiscal_printer as fp
except ImportError:  # esecuzione standalone senza Frappe
	import fiscal_printer as fp


class Simulator(BaseHTTPRequestHandler):
	"""Imita un registratore: numera gli scontrini e rifiuta con un errore se una riga e' a zero."""

	received = []
	counter = 0
	fail_next = False

	def log_message(self, *a):
		pass

	def do_POST(self):
		body = self.rfile.read(int(self.headers["Content-Length"])).decode()
		Simulator.received.append((self.path, body))
		if self.path != fp.ENDPOINT:
			self.send_response(404); self.end_headers(); return
		ET.fromstring(body)  # deve essere XML ben formato
		if Simulator.fail_next:
			Simulator.fail_next = False
			out = '<response success="false" code="EPTR_REC_EMPTY" status="00000"/>'
		elif "printZReport" in body:
			out = '<response success="true" code="" status="00000"><addInfo><zRepNumber>12</zRepNumber></addInfo></response>'
		else:
			Simulator.counter += 1
			out = f'<response success="true" code="" status="00000"><addInfo><fiscalReceiptNumber>{Simulator.counter}</fiscalReceiptNumber></addInfo></response>'
		xml = f'<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body>{out}</s:Body></s:Envelope>'
		self.send_response(200)
		self.send_header("Content-Type", "text/xml")
		self.end_headers()
		self.wfile.write(xml.encode())


def sample(**kw):
	r = fp.Receipt(items=[fp.Item("Caffe'", Dec(2), Dec("1.20")), fp.Item("Pane & burro <bio>", Dec(1), Dec("3.50"), department=2)], payments=[fp.Payment("cash", Dec("10.00"))])
	for k, v in kw.items():
		setattr(r, k, v)
	return r


class TestBuild(unittest.TestCase):
	def test_totals(self):
		r = sample()
		self.assertEqual(r.total, Dec("5.90"))
		self.assertEqual(r.paid, Dec("10.00"))
		self.assertEqual(r.validate(), [])

	def test_xml_is_well_formed_and_escaped(self):
		xml = fp.build_receipt_xml(sample())
		root = ET.fromstring(xml)
		tags = [e.tag for e in root.iter()]
		self.assertEqual([t for t in tags if t.startswith("begin") or t.startswith("end")], ["beginFiscalReceipt", "endFiscalReceipt"])
		items = [e for e in root.iter() if e.tag == "printRecItem"]
		self.assertEqual(items[1].get("description"), "Pane & burro <bio>")  # l'escape e' corretto e reversibile
		self.assertEqual(items[0].get("unitPrice"), "1.20")
		self.assertEqual(items[0].get("quantity"), "2")
		self.assertEqual(items[1].get("department"), "2")
		self.assertEqual([e for e in root.iter() if e.tag == "printRecTotal"][0].get("payment"), "10.00")

	def test_description_truncated(self):
		r = sample()
		r.items[0].description = "x" * 100
		root = ET.fromstring(fp.build_receipt_xml(r))
		self.assertEqual(len(next(e for e in root.iter() if e.tag == "printRecItem").get("description")), 38)

	def test_refund_uses_refund_tag(self):
		self.assertIn("printRecRefund", fp.build_receipt_xml(sample(refund=True)))

	def test_validation(self):
		bad = [
			fp.Receipt(),
			fp.Receipt(items=[fp.Item("", Dec(1), Dec(1))], payments=[fp.Payment("cash", Dec(1))]),
			fp.Receipt(items=[fp.Item("a", Dec(0), Dec(1))], payments=[fp.Payment("cash", Dec(1))]),
			fp.Receipt(items=[fp.Item("a", Dec(1), Dec(1), department=100)], payments=[fp.Payment("cash", Dec(1))]),
			fp.Receipt(items=[fp.Item("a", Dec(1), Dec(5))], payments=[fp.Payment("cash", Dec(1))]),
			fp.Receipt(items=[fp.Item("a", Dec(1), Dec(5))], payments=[fp.Payment("bitcoin", Dec(5))]),
			fp.Receipt(items=[fp.Item("a", Dec(1), Dec(5))], payments=[fp.Payment("card", Dec(8))]),  # resto su carta
		]
		for r in bad:
			with self.subTest(r):
				self.assertTrue(r.validate())
				with self.assertRaises(fp.FiscalPrinterError):
					fp.build_receipt_xml(r)

	def test_card_exact_and_cash_change(self):
		r = fp.Receipt(items=[fp.Item("a", Dec(1), Dec("5.00"))], payments=[fp.Payment("card", Dec("5.00"))])
		self.assertEqual(r.validate(), [])
		r = fp.Receipt(items=[fp.Item("a", Dec(1), Dec("5.00"))], payments=[fp.Payment("card", Dec("2.00")), fp.Payment("cash", Dec("10.00"))])
		self.assertEqual(r.validate(), [])

	def test_reports(self):
		self.assertIn("printZReport", fp.build_report_xml("z"))
		self.assertIn("printXReport", fp.build_report_xml("x"))
		with self.assertRaises(ValueError):
			fp.build_report_xml("y")


class TestParse(unittest.TestCase):
	def test_ok_and_error(self):
		r = fp.parse_response('<response success="true" code="" status="1"><addInfo><fiscalReceiptNumber> 7 </fiscalReceiptNumber></addInfo></response>')
		self.assertTrue(r.success)
		self.assertEqual(r.receipt_number, "7")
		self.assertFalse(fp.parse_response('<response success="false" code="E1"/>').success)

	def test_garbage(self):
		for bad in ("", "<a>", "<x/>"):
			with self.assertRaises(fp.FiscalPrinterError):
				fp.parse_response(bad)


class TestHttpAgainstSimulator(unittest.TestCase):
	@classmethod
	def setUpClass(cls):
		cls.srv = HTTPServer(("127.0.0.1", 0), Simulator)
		cls.host = f"127.0.0.1:{cls.srv.server_address[1]}"
		threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

	@classmethod
	def tearDownClass(cls):
		cls.srv.shutdown()

	def setUp(self):
		Simulator.received.clear()
		Simulator.fail_next = False

	def test_print_receipt_roundtrip(self):
		res = fp.FiscalPrinter(self.host).print_receipt(sample())
		self.assertTrue(res.success)
		self.assertEqual(res.receipt_number, str(Simulator.counter))
		self.assertEqual(Simulator.received[0][0], fp.ENDPOINT)
		self.assertIn("beginFiscalReceipt", Simulator.received[0][1])

	def test_printer_rejection_raises(self):
		Simulator.fail_next = True
		with self.assertRaisesRegex(fp.FiscalPrinterError, "EPTR_REC_EMPTY"):
			fp.FiscalPrinter(self.host).print_receipt(sample())

	def test_daily_close(self):
		self.assertEqual(fp.FiscalPrinter(self.host).daily_close().z_report_number, "12")

	def test_invalid_receipt_never_reaches_printer(self):
		with self.assertRaises(fp.FiscalPrinterError):
			fp.FiscalPrinter(self.host).print_receipt(fp.Receipt())
		self.assertEqual(Simulator.received, [])

	def test_unreachable_printer(self):
		with self.assertRaisesRegex(fp.FiscalPrinterError, "non raggiungibile"):
			fp.FiscalPrinter("127.0.0.1:1", timeout=1).print_receipt(sample())

	def test_bad_host_rejected(self):
		with self.assertRaises(fp.FiscalPrinterError):
			fp.http_send("evil.com/../x?", "<a/>")

	def test_injected_transport(self):
		sent = []
		def fake(xml):
			sent.append(xml)
			return '<response success="true" status="0"><addInfo><fiscalReceiptNumber>1</fiscalReceiptNumber></addInfo></response>'
		self.assertEqual(fp.FiscalPrinter(send=fake).print_receipt(sample()).receipt_number, "1")
		self.assertEqual(len(sent), 1)

	def test_needs_host_or_send(self):
		with self.assertRaises(ValueError):
			fp.FiscalPrinter()


if __name__ == "__main__":
	unittest.main()

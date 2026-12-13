# Prove del client OpenAPI Invoice senza rete e senza Frappe: `python3 test_openapi.py` da questa cartella.
import json
import unittest

import openapi as o

TOKEN = "tok_SEGRETO_1234567890"


class Fake:
	"""HTTP finto: registra le richieste e risponde con quanto programmato."""

	def __init__(self, *replies):
		self.replies = list(replies)
		self.calls = []

	def __call__(self, method, url, headers, body, timeout):
		self.calls.append((method, url, dict(headers), body, timeout))
		reply = self.replies.pop(0)
		if isinstance(reply, Exception):
			raise reply
		status, payload = reply
		return status, payload if isinstance(payload, str) else json.dumps(payload)


def client(*replies, env="Sandbox"):
	http = Fake(*replies)
	return o.OpenapiInvoiceClient(TOKEN, env, http=http), http


class TestSend(unittest.TestCase):
	def test_sends_the_xml_with_bearer_token_to_the_sandbox(self):
		c, http = client((200, {"data": {"id": "abc123"}, "success": True}))
		result = c.send_xml(b'<?xml version="1.0"?><p:FatturaElettronica/>')
		self.assertEqual(result.provider_id, "abc123")
		method, url, headers, body, timeout = http.calls[0]
		self.assertEqual((method, url), ("POST", "https://test.invoice.openapi.com/IT-invoices"))
		self.assertEqual(headers["Authorization"], f"Bearer {TOKEN}")
		self.assertEqual(headers["Content-Type"], "application/xml")
		self.assertEqual(body, b'<?xml version="1.0"?><p:FatturaElettronica/>')
		self.assertEqual(timeout, o.TIMEOUT_SECONDS)

	def test_production_uses_the_production_address(self):
		c, http = client((200, {"data": {"id": "x"}}), env="production")
		c.send_xml(b"<a/>")
		self.assertTrue(http.calls[0][1].startswith("https://invoice.openapi.com/"))
		self.assertEqual(c.environment, "Production")

	def test_an_empty_or_non_xml_file_never_leaves(self):
		c, http = client()
		for bad in (b"", b"   ", b"{}", None):
			with self.assertRaises(o.Rejected):
				c.send_xml(bad)
		self.assertEqual(http.calls, [])

	def test_provider_refusal_is_a_rejection_with_its_message_and_code(self):
		c, _ = client((422, {"success": False, "message": "Unknown XML Root tag: a", "error": 804}))
		with self.assertRaises(o.Rejected) as raised:
			c.send_xml(b"<a/>")
		self.assertEqual(raised.exception.code, 804)
		self.assertIn("Unknown XML Root tag", str(raised.exception))

	def test_a_success_false_with_http_200_is_still_a_refusal(self):
		c, _ = client((200, {"success": False, "message": "No", "error": 1}))
		with self.assertRaises(o.Rejected):
			c.send_xml(b"<a/>")

	def test_missing_id_in_the_answer_is_an_error_not_a_success(self):
		c, _ = client((200, {"success": True, "data": {}}))
		with self.assertRaises(o.EInvoiceError):
			c.send_xml(b"<a/>")

	def test_wrong_token_is_an_auth_error(self):
		for status in (401, 403):
			c, _ = client((status, {"success": False, "message": "Wrong Token", "error": 125.22}))
			with self.assertRaises(o.AuthError):
				c.send_xml(b"<a/>")

	def test_server_errors_and_rate_limit_can_be_retried_later(self):
		for status in (429, 500, 502, 503):
			c, _ = client((status, "not json"))
			with self.assertRaises(o.Unavailable):
				c.send_xml(b"<a/>")

	def test_network_errors_become_unavailable_without_leaking_the_url_or_token(self):
		c, _ = client(ConnectionError(f"failed https://x?token={TOKEN}"))
		with self.assertRaises(o.Unavailable) as raised:
			c.send_xml(b"<a/>")
		self.assertNotIn(TOKEN, str(raised.exception))
		self.assertNotIn("https", str(raised.exception))

	def test_the_token_is_never_in_repr_or_str(self):
		c, _ = client()
		self.assertNotIn(TOKEN, repr(c))
		self.assertNotIn(TOKEN, str(c))
		self.assertNotIn(TOKEN, str(vars(c).get("environment")))

	def test_no_token_no_client(self):
		for empty in ("", None):
			with self.assertRaises(o.AuthError):
				o.OpenapiInvoiceClient(empty)

	def test_long_messages_are_clipped_and_stay_on_one_line(self):
		c, _ = client((422, {"success": False, "message": "x\n" * 500}))
		with self.assertRaises(o.Rejected) as raised:
			c.send_xml(b"<a/>")
		self.assertLessEqual(len(str(raised.exception)), o.MAX_MESSAGE)
		self.assertNotIn("\n", str(raised.exception))


class TestStatus(unittest.TestCase):
	def test_reads_the_sdi_status_and_message(self):
		row = {
			"id": "i1",
			"state": "NEW",
			"details": {
				"sdi_status": "BOOKED",
				"sdi_message": "",
				"sdi_filename": "IT1_X.xml",
				"sdi_update_date": "2026-12-10 22:29:21",
			},
		}
		c, http = client((200, {"success": True, "data": row}))
		s = c.get_status("i1")
		self.assertEqual(
			(s.status, s.state, s.sdi_status, s.filename), (o.QUEUED, "NEW", "BOOKED", "IT1_X.xml")
		)
		self.assertEqual(http.calls[0][1], "https://test.invoice.openapi.com/IT-invoices/i1")

	def test_missing_invoice_is_a_clear_error(self):
		c, _ = client((404, {"success": False, "message": "not found"}))
		with self.assertRaises(o.EInvoiceError) as raised:
			c.get_status("zzz")
		self.assertIn("non trovata", str(raised.exception))

	def test_normalise_known_values_and_sdi_codes(self):
		cases = {
			"BOOKED": o.QUEUED,
			"NEW": o.QUEUED,
			"SENT": o.SENT,
			"DELIVERED": o.DELIVERED,
			"RC": o.DELIVERED,
			"DT": o.DELIVERED,
			"AT": o.DELIVERED,
			"REJECTED": o.REFUSED,  # solo PA: rifiutata dal destinatario
			"ERROR": o.REJECTED,  # scartata dall'SdI
			"TERMS_EXPIRED": o.ACCEPTED,  # PA: decorsi i 15 giorni
			"NS": o.REJECTED,
			"DISCARDED": o.REJECTED,
			"NOT_DELIVERED": o.NOT_DELIVERED,
			"MC": o.NOT_DELIVERED,
			"ACCEPTED": o.ACCEPTED,
			"REFUSED": o.REFUSED,
			"Delivery receipt": o.DELIVERED,
			"invoice-rejected": o.REJECTED,
		}
		for raw, expected in cases.items():
			self.assertEqual(o.normalize_status(raw), expected, raw)

	def test_unknown_values_stay_unknown_instead_of_being_guessed(self):
		for raw in ("", None, "XYZZY", "BRANDNEW42", "ATTENTION"):
			self.assertEqual(o.normalize_status(raw), o.UNKNOWN, raw)

	def test_short_codes_do_not_match_inside_other_words(self):
		self.assertEqual(o.normalize_status("ATTENDING"), o.UNKNOWN)
		self.assertEqual(o.normalize_status("DATAMART"), o.UNKNOWN)

	def test_falls_back_to_state_when_sdi_status_is_empty(self):
		self.assertEqual(o.normalize_status("", "NEW"), o.QUEUED)

	def test_pending_and_in_flight_sets_are_consistent(self):
		self.assertTrue(set(o.PENDING) <= set(o.IN_FLIGHT))
		self.assertNotIn(o.REJECTED, o.IN_FLIGHT)  # una fattura scartata si puo' rispedire corretta
		self.assertNotIn(o.ERROR, o.IN_FLIGHT)
		self.assertTrue(set(o.IN_FLIGHT) <= set(o.STATUSES))


class TestOfficialStatuses(unittest.TestCase):
	def test_every_value_in_the_providers_specification_maps_as_documented(self):
		spec = {
			"BOOKED": o.QUEUED,
			"SENT": o.SENT,
			"DELIVERED": o.DELIVERED,
			"NOT_DELIVERED": o.NOT_DELIVERED,
			"ERROR": o.REJECTED,
			"REJECTED": o.REFUSED,
			"ACCEPTED": o.ACCEPTED,
			"TERMS_EXPIRED": o.ACCEPTED,
		}
		for raw, expected in spec.items():
			self.assertEqual(o.normalize_status(raw), expected, raw)
			self.assertEqual(o.normalize_status(raw.lower()), expected, raw)

	def test_an_sdi_discard_can_be_sent_again_and_is_not_polled_forever(self):
		self.assertNotIn(o.REJECTED, o.IN_FLIGHT)
		self.assertNotIn(o.REJECTED, o.PENDING)


class TestRegisterCompany(unittest.TestCase):
	def test_registers_a_company_for_sending(self):
		c, http = client((200, {"data": {"fiscal_id": "02829190038", "active": True, "customer_invoice": True, "supplier_invoice": False}}))
		out = c.register_company("02829190038", "TiTech Digital", "info@example.it")
		self.assertTrue(out["customer_invoice"] and not out["supplier_invoice"])
		method, url, headers, body, _ = http.calls[0]
		self.assertEqual((method, url), ("POST", "https://test.invoice.openapi.com/IT-configurations"))
		self.assertEqual(headers["Content-Type"], "application/json")
		sent = json.loads(body)
		self.assertEqual(sent["fiscal_id"], "02829190038")
		self.assertEqual(sent["customer_invoice"], True)
		self.assertNotIn(TOKEN, url + body.decode())  # il token resta solo nell'intestazione

	def test_incomplete_data_never_leaves(self):
		c, http = client()
		for args in (("", "N", "a@b.it"), ("123", "", "a@b.it"), ("123", "N", "no-email")):
			with self.assertRaises(o.Rejected):
				c.register_company(*args)
		self.assertEqual(http.calls, [])

	def test_update_sends_only_known_flags(self):
		c, http = client((200, {"data": {"supplier_invoice": True, "customer_invoice": True}}))
		c.update_company("02829190038", supplier_invoice=True, evil=True)
		method, url, _, body, _ = http.calls[0]
		self.assertEqual((method, url), ("PATCH", "https://test.invoice.openapi.com/IT-configurations/02829190038"))
		self.assertEqual(json.loads(body), {"supplier_invoice": True})
		with self.assertRaises(o.Rejected):
			c.update_company("02829190038", evil=True)


class TestIncoming(unittest.TestCase):
	ROW = {
		"id": "in1", "state": "RECEIVED", "direction": "incoming", "type": "TD01", "document_number": "12",
		"issue_date": "2026-12-01", "total_amount_including_tax": 122.0,
		"sender": {"name": "Fornitore Srl", "vat_id": "IT01234567890", "tax_code": "01234567890"},
	}

	def test_lists_incoming_invoices_with_only_header_data(self):
		c, http = client((200, {"data": [self.ROW, {"nothing": 1}]}))
		rows = c.list_incoming("02829190038", skip=100, limit=500)
		self.assertEqual(len(rows), 1)
		self.assertEqual((rows[0]["id"], rows[0]["supplier_vat"], rows[0]["total"]), ("in1", "IT01234567890", 122.0))
		url = http.calls[0][1]
		for part in ("direction=incoming", "fiscal_id=02829190038", "skip=100", "limit=100"):
			self.assertIn(part, url)

	def test_downloads_the_original_xml(self):
		c, http = client((200, '<?xml version="1.0"?><p:FatturaElettronica/>'))
		xml = c.get_invoice_xml("in1")
		self.assertTrue(xml.startswith(b"<?xml"))
		_, url, headers, _, _ = http.calls[0]
		self.assertTrue(url.endswith("/IT-invoices/in1"))
		self.assertEqual(headers["Content-Type"], "application/xml")

	def test_a_json_answer_instead_of_xml_is_an_error(self):
		c, _ = client((200, '{"data": {}}'))
		with self.assertRaises(o.EInvoiceError):
			c.get_invoice_xml("in1")


class TestConnection(unittest.TestCase):
	def test_check_connection_returns_only_non_personal_fields(self):
		rows = [
			{
				"id": "1",
				"fiscal_id": "01234567890",
				"name": "Acme",
				"email": "segreta@example.com",
				"active": True,
				"customer_invoice": True,
				"legal_storage": False,
			}
		]
		c, _ = client((200, {"success": True, "data": rows}))
		out = c.check_connection()
		self.assertEqual(
			out,
			[
				{
					"fiscal_id": "01234567890",
					"name": "Acme",
					"active": True,
					"customer_invoice": True,
					"legal_storage": False,
				}
			],
		)
		self.assertNotIn("segreta@example.com", json.dumps(out))


if __name__ == "__main__":
	unittest.main()

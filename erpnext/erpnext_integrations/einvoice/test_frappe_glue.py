"""Prove dentro Frappe del collegamento con l'intermediario: il client e' simulato, nessuna chiamata di rete."""

import unittest
from typing import ClassVar
from unittest.mock import patch

import frappe
from frappe.utils import add_days, now_datetime
from frappe.utils.password import delete_all_passwords_for

from erpnext.erpnext_integrations.einvoice import frappe_glue as glue
from erpnext.erpnext_integrations.einvoice import openapi as provider

TOKEN = "tok_TEST_NON_STAMPARE_9876"
XML = b'<?xml version="1.0"?><p:FatturaElettronica xmlns:p="http://ivaservizi.agenziaentrate.gov.it/docs/xsd/fatture/v1.2"/>'


class FakeClient:
	"""Sostituisce OpenapiInvoiceClient. `behaviour` decide la risposta; `calls` registra cosa e' partito."""

	behaviour: ClassVar = None
	calls: ClassVar[list] = []

	def __init__(self, token, environment="Sandbox", base_url=None, http=None):
		FakeClient.calls.append(("init", token, environment, base_url))
		self.environment = environment

	def send_xml(self, xml):
		FakeClient.calls.append(("send", xml))
		result = FakeClient.behaviour
		if isinstance(result, Exception):
			raise result
		return result or provider.SendResult("prov-1")

	def get_status(self, provider_id):
		FakeClient.calls.append(("status", provider_id))
		result = FakeClient.behaviour
		if isinstance(result, Exception):
			raise result
		return result or provider.StatusResult(provider_id, provider.DELIVERED, "SENT", "DELIVERED", "ok")

	def check_connection(self):
		return [
			{
				"fiscal_id": "01234567890",
				"name": "Acme",
				"active": True,
				"customer_invoice": True,
				"legal_storage": False,
			}
		]


class TestEInvoiceGlue(unittest.TestCase):
	def setUp(self):
		FakeClient.behaviour = None
		FakeClient.calls = []
		self.italian = frappe.db.get_value("Company", {"country": "Italy"}, "name")
		self.foreign = frappe.db.get_value("Company", {"country": ("not in", list(glue.ITALY))}, "name")
		if not self.italian:
			self.skipTest("the test site has no Italian company")
		self._patch = patch.object(glue.provider, "OpenapiInvoiceClient", FakeClient)
		self._patch.start()
		self.addCleanup(self._patch.stop)
		self.addCleanup(self._cleanup)
		self._cleanup_leftovers()
		self.configure(enabled=1, environment="Sandbox", auto_send=0)

	def _cleanup_leftovers(self):
		frappe.db.sql("delete from `tabSales Invoice` where name like 'TEST-EINV-%'")
		frappe.db.commit()

	def _cleanup(self):
		frappe.db.rollback()
		frappe.db.sql("delete from `tabSales Invoice` where name like 'TEST-EINV-%'")
		for name in frappe.get_all(
			"File", filters={"attached_to_name": ("like", "TEST-EINV-%")}, pluck="name"
		):
			frappe.delete_doc("File", name, force=True)
		delete_all_passwords_for(glue.SETTINGS, glue.SETTINGS)
		settings = frappe.get_doc(glue.SETTINGS)
		settings.update(
			{"enabled": 0, "environment": "Sandbox", "confirm_production": 0, "auto_send": 0, "token": ""}
		)
		settings.save(ignore_permissions=True)
		frappe.clear_document_cache(glue.SETTINGS, glue.SETTINGS)
		frappe.db.commit()

	def configure(self, **values):
		settings = frappe.get_doc(glue.SETTINGS)
		settings.token = TOKEN
		settings.update(values)
		if values.get("environment") == "Production":
			settings.confirm_production = 1
		settings.save(ignore_permissions=True)
		frappe.clear_document_cache(glue.SETTINGS, glue.SETTINGS)
		frappe.clear_cache(doctype=glue.SETTINGS)

	def invoice(self, company=None, docstatus=1, with_xml=True, **fields):
		name = "TEST-EINV-" + frappe.generate_hash(length=6)
		doc = frappe.new_doc("Sales Invoice")
		doc.update(
			{
				"name": name,
				"company": company or self.italian,
				"customer": "Prova",
				"docstatus": docstatus,
				"posting_date": frappe.utils.today(),
				"company_tax_id": "IT00000000000",
			}
		)
		doc.update(fields)
		doc.db_insert()
		frappe.db.commit()
		if with_xml:
			file_doc = frappe.get_doc(
				{
					"doctype": "File",
					"file_name": f"IT00000000000_{name[-5:]}.xml",
					"attached_to_doctype": "Sales Invoice",
					"attached_to_name": name,
					"is_private": 1,
					"content": XML,
				}
			).save(ignore_permissions=True)
			assert file_doc.name
		return name

	def value(self, name, field):
		return frappe.db.get_value("Sales Invoice", name, field)

	# ---- impostazioni
	def test_cannot_enable_without_token(self):
		delete_all_passwords_for(glue.SETTINGS, glue.SETTINGS)
		settings = frappe.get_doc(glue.SETTINGS)
		settings.update({"enabled": 1, "token": ""})
		with self.assertRaises(frappe.ValidationError):
			settings.validate()

	def test_production_needs_an_explicit_confirmation(self):
		settings = frappe.get_doc(glue.SETTINGS)
		settings.token = TOKEN
		settings.update({"enabled": 1, "environment": "Production", "confirm_production": 0})
		with self.assertRaises(frappe.ValidationError):
			settings.validate()

	def test_custom_address_must_be_https(self):
		settings = frappe.get_doc(glue.SETTINGS)
		settings.token = TOKEN
		settings.update({"enabled": 1, "environment": "Sandbox", "base_url": "http://example.com"})
		with self.assertRaises(frappe.ValidationError):
			settings.validate()

	# ---- invio
	def test_sends_the_attached_xml_and_records_the_provider_id(self):
		name = self.invoice()
		self.assertEqual(glue.send_sales_invoice(name), provider.QUEUED)
		sent = [c for c in FakeClient.calls if c[0] == "send"]
		self.assertEqual(sent, [("send", XML)])
		self.assertEqual(FakeClient.calls[0][1], TOKEN)  # il token decifrato arriva al client, non altrove
		self.assertEqual(self.value(name, "einvoice_status"), provider.QUEUED)
		self.assertEqual(self.value(name, "einvoice_provider_id"), "prov-1")
		self.assertEqual(self.value(name, "einvoice_environment"), "Sandbox")
		self.assertTrue(self.value(name, "einvoice_sent_on"))

	def test_an_invoice_already_in_flight_is_not_sent_twice(self):
		name = self.invoice()
		glue.send_sales_invoice(name)
		FakeClient.calls = []
		with self.assertRaises(frappe.ValidationError):
			glue.send_sales_invoice(name)
		with self.assertRaises(frappe.ValidationError):
			glue.send_sales_invoice(name, 1)  # nemmeno "rispedisci" se e' gia' partita nello stesso ambiente
		self.assertEqual([c for c in FakeClient.calls if c[0] == "send"], [])

	def test_a_rejected_invoice_needs_an_explicit_resend(self):
		name = self.invoice(
			einvoice_status=provider.REJECTED, einvoice_environment="Sandbox", einvoice_provider_id="old"
		)
		with self.assertRaises(frappe.ValidationError):
			glue.send_sales_invoice(name)
		self.assertEqual(glue.send_sales_invoice(name, 1), provider.QUEUED)
		self.assertEqual(self.value(name, "einvoice_provider_id"), "prov-1")

	def test_sandbox_delivery_does_not_block_the_first_production_send(self):
		name = self.invoice(
			einvoice_status=provider.QUEUED, einvoice_environment="Sandbox", einvoice_provider_id="sbx"
		)
		self.configure(environment="Production")
		self.assertEqual(glue.send_sales_invoice(name), provider.QUEUED)
		self.assertEqual(self.value(name, "einvoice_environment"), "Production")

	def test_refuses_what_must_not_be_sent(self):
		draft = self.invoice(docstatus=0)
		with self.assertRaises(frappe.ValidationError):
			glue.send_sales_invoice(draft)
		if self.foreign:
			with self.assertRaises(frappe.ValidationError):
				glue.send_sales_invoice(self.invoice(company=self.foreign))
		self.configure(enabled=0)
		with self.assertRaises(frappe.ValidationError):
			glue.send_sales_invoice(self.invoice())
		self.assertEqual([c for c in FakeClient.calls if c[0] == "send"], [])

	def test_a_provider_refusal_is_stored_as_an_error_with_its_message(self):
		name = self.invoice()
		FakeClient.behaviour = provider.Rejected("Unknown XML Root tag: a", code=804)
		with self.assertRaises(frappe.ValidationError):
			glue.send_sales_invoice(name)
		self.assertEqual(self.value(name, "einvoice_status"), provider.ERROR)
		self.assertIn("Unknown XML Root tag", self.value(name, "einvoice_message"))
		self.assertFalse(self.value(name, "einvoice_provider_id"))

	def test_a_rejected_token_is_stored_as_an_error_without_the_token(self):
		name = self.invoice()
		FakeClient.behaviour = provider.AuthError("Wrong Token")
		with self.assertRaises(frappe.ValidationError) as raised:
			glue.send_sales_invoice(name)
		self.assertEqual(self.value(name, "einvoice_status"), provider.ERROR)
		self.assertNotIn(TOKEN, str(raised.exception))
		self.assertNotIn(TOKEN, self.value(name, "einvoice_message") or "")

	def test_an_unreachable_provider_leaves_the_invoice_ready_to_retry(self):
		name = self.invoice()
		FakeClient.behaviour = provider.Unavailable("Servizio non raggiungibile (ConnectionError).")
		with self.assertRaises(frappe.ValidationError):
			glue.send_sales_invoice(name)
		self.assertFalse(self.value(name, "einvoice_status"))
		FakeClient.behaviour = None
		self.assertEqual(glue.send_sales_invoice(name), provider.QUEUED)

	# ---- esiti
	def test_refresh_updates_status_and_message(self):
		name = self.invoice(
			einvoice_status=provider.QUEUED, einvoice_provider_id="p9", einvoice_environment="Sandbox"
		)
		self.assertEqual(glue.refresh_sales_invoice(name), provider.DELIVERED)
		self.assertEqual(self.value(name, "einvoice_status"), provider.DELIVERED)
		self.assertEqual(self.value(name, "einvoice_message"), "ok")

	def test_refresh_needs_a_sent_invoice(self):
		with self.assertRaises(frappe.ValidationError):
			glue.refresh_sales_invoice(self.invoice())

	def test_sync_asks_only_for_pending_recent_invoices_and_survives_a_failure(self):
		pending = self.invoice(
			einvoice_status=provider.QUEUED, einvoice_provider_id="a1", einvoice_sent_on=now_datetime()
		)
		done = self.invoice(
			einvoice_status=provider.DELIVERED, einvoice_provider_id="b2", einvoice_sent_on=now_datetime()
		)
		old = self.invoice(
			einvoice_status=provider.QUEUED,
			einvoice_provider_id="c3",
			einvoice_sent_on=add_days(now_datetime(), -40),
		)
		glue.sync_pending()
		asked = {c[1] for c in FakeClient.calls if c[0] == "status"}
		self.assertEqual(asked, {"a1"})
		self.assertEqual(self.value(pending, "einvoice_status"), provider.DELIVERED)
		self.assertEqual(self.value(done, "einvoice_status"), provider.DELIVERED)
		self.assertEqual(self.value(old, "einvoice_status"), provider.QUEUED)

	def test_sync_does_nothing_when_disabled(self):
		self.invoice(
			einvoice_status=provider.QUEUED, einvoice_provider_id="z", einvoice_sent_on=now_datetime()
		)
		self.configure(enabled=0)
		glue.sync_pending()
		self.assertEqual([c for c in FakeClient.calls if c[0] == "status"], [])

	# ---- annullamento e invio automatico
	def test_a_production_invoice_in_flight_cannot_be_cancelled(self):
		doc = frappe.get_doc(
			"Sales Invoice", self.invoice(einvoice_status=provider.QUEUED, einvoice_environment="Production")
		)
		with self.assertRaises(frappe.ValidationError):
			glue.on_sales_invoice_before_cancel(doc)

	def test_sandbox_or_rejected_invoices_can_be_cancelled(self):
		for status, env in (
			(provider.QUEUED, "Sandbox"),
			(provider.REJECTED, "Production"),
			(provider.ERROR, "Production"),
			("", ""),
		):
			doc = frappe.get_doc(
				"Sales Invoice", self.invoice(einvoice_status=status, einvoice_environment=env)
			)
			glue.on_sales_invoice_before_cancel(doc)  # non solleva

	def test_automatic_send_is_off_by_default_and_only_for_italian_companies(self):
		doc = frappe.get_doc("Sales Invoice", self.invoice())
		with patch.object(glue.frappe, "enqueue") as enqueue:
			glue.on_sales_invoice_submit(doc)
			enqueue.assert_not_called()
			self.configure(auto_send=1)
			glue.on_sales_invoice_submit(doc)
			enqueue.assert_called_once()
			self.assertTrue(enqueue.call_args.kwargs["enqueue_after_commit"])
			enqueue.reset_mock()
			if self.foreign:
				glue.on_sales_invoice_submit(
					frappe.get_doc("Sales Invoice", self.invoice(company=self.foreign))
				)
				enqueue.assert_not_called()

	def test_a_failed_automatic_send_is_marked_without_raising(self):
		name = self.invoice()
		FakeClient.behaviour = provider.Rejected("boom")
		glue.send_in_background(name)
		self.assertEqual(self.value(name, "einvoice_status"), provider.ERROR)

	def test_connection_test_returns_only_safe_fields(self):
		rows = glue.test_connection()
		self.assertEqual(rows[0]["fiscal_id"], "01234567890")
		self.assertNotIn("email", rows[0])

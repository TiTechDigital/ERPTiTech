"""Invio all'SdI delle fatture di vendita italiane tramite l'intermediario e aggiornamento dell'esito.

Il file XML e' quello gia' generato e allegato alla fattura da `erpnext.regional.italy.utils`. Qui non si scrive,
non si registra e non si stampa nulla del suo contenuto: solo stato, identificativo dell'intermediario e un messaggio.
"""

import frappe
from frappe import _
from frappe.utils import add_days, getdate, now_datetime, nowdate, date_diff

from erpnext.erpnext_integrations.einvoice import openapi as provider

SETTINGS = "E-Invoice Settings"
ITALY = ("Italy", "Italia", "Italian Republic", "Repubblica Italiana")
MAX_SYNC_AGE_DAYS = 15
SYNC_BATCH = 50
RESEND_DAYS = 5  # termine indicativo per rinviare la fattura corretta dopo lo scarto: da confermare col commercialista
ARCHIVE_STATUSES = (provider.DELIVERED, provider.NOT_DELIVERED, provider.ACCEPTED)
REVIEW_ROLES = ("Accounts Manager", "System Manager")


def _settings(require_enabled=True):
	settings = frappe.get_cached_doc(SETTINGS) if frappe.db.exists("DocType", SETTINGS) else None
	if not settings or (require_enabled and not settings.enabled):
		frappe.throw(_("E-invoicing is not enabled. Open E-Invoice Settings."))
	return settings


def _client(settings):
	token = settings.get_password("token", raise_exception=False)
	try:
		return provider.OpenapiInvoiceClient(
			token, settings.environment, base_url=(settings.base_url or None)
		)
	except provider.EInvoiceError as exc:
		frappe.throw(str(exc))


def _is_italian(company):
	return frappe.get_cached_value("Company", company, "country") in ITALY


def _set(name, **values):
	frappe.db.set_value("Sales Invoice", name, values, update_modified=False)


def _xml_of(doc):
	"""Content of the latest e-invoice XML attached to the invoice; generated now if it is missing."""
	files = frappe.get_all(
		"File",
		filters={
			"attached_to_doctype": "Sales Invoice",
			"attached_to_name": doc.name,
			"file_name": ("like", "%.xml"),
		},
		fields=["name"],
		order_by="creation desc",
		limit=1,
	)
	if not files:
		from erpnext.regional.italy.utils import prepare_and_attach_invoice

		file_doc = prepare_and_attach_invoice(doc)
	else:
		file_doc = frappe.get_doc("File", files[0].name)
	content = file_doc.get_content()
	return content.encode("utf-8") if isinstance(content, str) else content


@frappe.whitelist()
def send_sales_invoice(docname: str, resend: int | str = 0):
	doc = frappe.get_doc("Sales Invoice", docname)
	frappe.has_permission("Sales Invoice", "submit", doc=doc, throw=True)
	if doc.docstatus != 1:
		frappe.throw(_("Submit the invoice before sending it."))
	if not _is_italian(doc.company):
		frappe.throw(_("Only invoices of Italian companies are sent to the SdI."))
	settings = _settings()

	status = doc.get("einvoice_status") or ""
	if status in provider.IN_FLIGHT and doc.get("einvoice_environment") == settings.environment:
		frappe.throw(_("This invoice was already sent ({0}).").format(_(status)))
	if status and status not in provider.IN_FLIGHT and not int(resend):
		frappe.throw(
			_("The previous delivery ended as {0}. Regenerate the XML if needed, then send again.").format(
				_(status)
			)
		)

	client = _client(settings)
	try:
		result = client.send_xml(_xml_of(doc))
	except provider.Unavailable as exc:
		frappe.throw(_("The provider is not reachable now, try again later. ({0})").format(str(exc)))
	except provider.AuthError:
		_set(doc.name, einvoice_status=provider.ERROR, einvoice_message=_("The provider rejected the token."))
		frappe.throw(_("The provider rejected the token. Check E-Invoice Settings."))
	except provider.EInvoiceError as exc:
		_set(doc.name, einvoice_status=provider.ERROR, einvoice_message=str(exc)[:300])
		frappe.throw(_("The invoice was not accepted: {0}").format(str(exc)))

	_set(
		doc.name,
		einvoice_status=provider.QUEUED,
		einvoice_provider_id=result.provider_id,
		einvoice_environment=settings.environment,
		einvoice_sent_on=now_datetime(),
		einvoice_message="",
		einvoice_rejected_on=None,
		einvoice_resend_by=None,
	)
	frappe.db.commit()
	return provider.QUEUED


@frappe.whitelist()
def refresh_sales_invoice(docname: str):
	doc = frappe.get_doc("Sales Invoice", docname)
	frappe.has_permission("Sales Invoice", "read", doc=doc, throw=True)
	if not doc.get("einvoice_provider_id"):
		frappe.throw(_("This invoice has not been sent yet."))
	return _refresh(doc.name, doc.einvoice_provider_id)


def _refresh(name, provider_id):
	client = _client(_settings(require_enabled=False))
	try:
		result = client.get_status(provider_id)
	except provider.Unavailable as exc:
		frappe.throw(_("The provider is not reachable now, try again later. ({0})").format(str(exc)))
	except provider.EInvoiceError as exc:
		frappe.throw(str(exc))
	previous = frappe.db.get_value("Sales Invoice", name, "einvoice_status")
	_set(name, einvoice_status=result.status, einvoice_message=result.message)
	if result.status != previous:
		_after_status_change(name, previous, result)
	frappe.db.commit()
	return result.status


def _after_status_change(name, previous, result):
	"""Avvisi e copia di sicurezza quando l'esito cambia. Non deve mai far fallire l'aggiornamento dello stato."""
	try:
		if result.status == provider.REJECTED:
			rejected_on = nowdate()
			_set(name, einvoice_rejected_on=rejected_on, einvoice_resend_by=add_days(rejected_on, RESEND_DAYS))
			_notify(
				_("E-invoice {0} was discarded by the SdI").format(name),
				_(
					"The SdI discarded the invoice: {0}. It counts as not issued. Correct it and send it again; indicative deadline {1} (confirm it with your accountant)."
				).format(result.message or _("see the invoice"), add_days(rejected_on, RESEND_DAYS)),
				name,
			)
		elif result.status in (provider.DELIVERED, provider.ACCEPTED, provider.NOT_DELIVERED, provider.REFUSED):
			_set(name, einvoice_rejected_on=None, einvoice_resend_by=None)
			if result.status == provider.REFUSED:
				_notify(
					_("E-invoice {0} was refused by the recipient").format(name),
					result.message or _("See the invoice."),
					name,
				)
		if result.status in ARCHIVE_STATUSES:
			archive_sent_invoice(name, result.status)
	except Exception:
		frappe.log_error(title="E-invoice status follow-up", message=f"Invoice {name}: follow-up failed")


def review_users():
	rows = frappe.get_all(
		"Has Role", filters={"role": ("in", REVIEW_ROLES), "parenttype": "User"}, pluck="parent", distinct=True
	)
	if not rows:
		return []
	return frappe.get_all(
		"User",
		filters={"name": ("in", rows), "enabled": 1, "user_type": "System User"},
		pluck="name",
	)


def _notify(subject, message, docname, doctype="Sales Invoice"):
	"""Notifica nell'app (campanella) per chi gestisce la contabilita'. Nessun dato della fattura nel testo oltre al numero."""
	for user in review_users():
		if user in ("Administrator", "Guest"):
			continue
		frappe.get_doc(
			{
				"doctype": "Notification Log",
				"subject": subject[:140],
				"email_content": message,
				"for_user": user,
				"type": "Alert",
				"document_type": doctype,
				"document_name": docname,
			}
		).insert(ignore_permissions=True)


def archive_sent_invoice(name, status):
	"""Copia di sicurezza immutabile del file inviato, con la sua impronta SHA-256. NON e' conservazione a norma."""
	if frappe.db.exists("E-Invoice Archive", {"sales_invoice": name}):
		return
	doc = frappe.get_doc("Sales Invoice", name)
	content = _xml_of(doc)
	from erpnext.erpnext_integrations.einvoice.fatturapa import safe_filename, sha256_of

	archive = frappe.get_doc(
		{
			"doctype": "E-Invoice Archive",
			"sales_invoice": name,
			"company": doc.company,
			"document_number": name,
			"issue_date": doc.posting_date,
			"delivery_status": status,
			"archived_on": now_datetime(),
			"xml_sha256": sha256_of(content),
		}
	)
	archive.insert(ignore_permissions=True)
	file_doc = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": safe_filename(f"{name}.xml"),
			"attached_to_doctype": "E-Invoice Archive",
			"attached_to_name": archive.name,
			"attached_to_field": "xml_file",
			"is_private": 1,
			"content": content,
		}
	)
	file_doc.save(ignore_permissions=True)
	frappe.db.set_value("E-Invoice Archive", archive.name, "xml_file", file_doc.file_url, update_modified=False)


def remind_rejected():
	"""Ogni giorno: ricorda le fatture scartate dall'SdI e ancora da correggere, con i giorni che restano."""
	if not frappe.db.exists("DocType", SETTINGS) or not frappe.db.get_single_value(SETTINGS, "enabled"):
		return
	if not frappe.db.has_column("Sales Invoice", "einvoice_resend_by"):
		return
	rows = frappe.get_all(
		"Sales Invoice",
		filters={"einvoice_status": provider.REJECTED, "docstatus": 1, "einvoice_resend_by": ("is", "set")},
		fields=["name", "einvoice_resend_by"],
		order_by="einvoice_resend_by asc",
		limit=200,
	)
	for row in rows:
		left = date_diff(getdate(row.einvoice_resend_by), getdate(nowdate()))
		if left < 0:
			text = _("The indicative deadline passed {0} days ago. Check with your accountant what to do.").format(-left)
		elif left == 0:
			text = _("Today is the indicative deadline to send the corrected invoice.")
		else:
			text = _("{0} days left to send the corrected invoice (indicative deadline).").format(left)
		_notify(_("E-invoice {0} is still discarded").format(row.name), text, row.name)


@frappe.whitelist()
def test_connection():
	frappe.only_for(("System Manager", "Accounts Manager"))
	client = _client(_settings(require_enabled=False))
	try:
		return client.check_connection()
	except provider.EInvoiceError as exc:
		frappe.throw(str(exc))


def sync_pending():
	"""Ogni 15 minuti: chiede all'intermediario l'esito delle fatture ancora in attesa. Un errore non ferma le altre."""
	if not frappe.db.exists("DocType", SETTINGS) or not frappe.db.get_single_value(SETTINGS, "enabled"):
		return
	if not frappe.db.has_column("Sales Invoice", "einvoice_status"):
		return
	rows = frappe.get_all(
		"Sales Invoice",
		filters={
			"einvoice_status": ("in", list(provider.PENDING)),
			"einvoice_provider_id": ("!=", ""),
			"einvoice_sent_on": (">=", add_days(now_datetime(), -MAX_SYNC_AGE_DAYS)),
			"docstatus": 1,
		},
		fields=["name", "einvoice_provider_id"],
		order_by="einvoice_sent_on asc",
		limit=SYNC_BATCH,
	)
	for row in rows:
		try:
			_refresh(row.name, row.einvoice_provider_id)
		except Exception:
			frappe.db.rollback()
			frappe.log_error(
				title="E-invoice status sync", message=f"Invoice {row.name}: status request failed"
			)


def on_sales_invoice_submit(doc, method=None):
	"""Se l'invio automatico e' acceso, la fattura italiana parte dopo il salvataggio, in coda: mai nella transazione."""
	if doc.get("is_opening") == "Yes" or not _is_italian(doc.company):
		return
	if not frappe.db.exists("DocType", SETTINGS):
		return
	settings = frappe.get_cached_doc(SETTINGS)
	if not (settings.enabled and settings.auto_send):
		return
	frappe.enqueue(
		"erpnext.erpnext_integrations.einvoice.frappe_glue.send_in_background",
		docname=doc.name,
		enqueue_after_commit=True,
		queue="short",
	)


def send_in_background(docname):
	try:
		send_sales_invoice(docname)
	except Exception:
		frappe.db.rollback()
		_set(
			docname,
			einvoice_status=provider.ERROR,
			einvoice_message=_("Automatic sending failed. Use Send to SdI."),
		)
		frappe.db.commit()
		frappe.log_error(
			title="E-invoice automatic send", message=f"Invoice {docname}: automatic send failed"
		)


def on_sales_invoice_before_cancel(doc, method=None):
	"""Una fattura gia' inviata davvero all'SdI non si annulla: si corregge con una nota di credito."""
	if doc.get("einvoice_environment") == "Production" and doc.get("einvoice_status") in provider.IN_FLIGHT:
		frappe.throw(
			_(
				"This invoice was sent to the SdI ({0}). Do not cancel it: issue a credit note instead."
			).format(_(doc.einvoice_status)),
			title=_("E-Invoice Already Sent"),
		)


PROTECTED_ATTACHMENTS = ("E-Invoice Archive", "Received E-Invoice")


def on_file_trash(doc, method=None):
	"""Il file della copia di sicurezza e quello di una fattura ricevuta non si cancellano dall'interfaccia."""
	if doc.attached_to_doctype in PROTECTED_ATTACHMENTS and not frappe.flags.in_uninstall:
		frappe.throw(_("This file belongs to an e-invoice record and cannot be deleted."))

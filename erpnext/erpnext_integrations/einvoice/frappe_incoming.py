"""Fatture dei fornitori (passive), registrazione dell'azienda presso l'intermediario ed esportazione delle copie di sicurezza.

Le fatture ricevute arrivano dall'intermediario ogni 15 minuti, si salvano come "Received E-Invoice" con il file XML
originale e da li' si crea una BOZZA di fattura d'acquisto da controllare: non si registra nulla in contabilita' da soli.
"""

import csv
import io
import zipfile

import frappe
from frappe import _
from frappe.utils import add_days, getdate, now_datetime

from erpnext.erpnext_integrations.einvoice import fatturapa
from erpnext.erpnext_integrations.einvoice import openapi as provider
from erpnext.erpnext_integrations.einvoice.frappe_glue import (
	ITALY,
	SETTINGS,
	_client,
	REVIEW_ROLES,
	_notify,
	_settings,
)

RECEIVED = "Received E-Invoice"
MAX_PAGES = 20
PAGE = 100


def _fiscal_id(company):
	"""Partita IVA dell'azienda come la conosce l'intermediario: senza il prefisso del paese."""
	tax_id = (frappe.get_cached_value("Company", company, "tax_id") or "").strip().upper().replace(" ", "")
	return tax_id[2:] if tax_id.startswith("IT") and len(tax_id) > 11 else tax_id


def _italian_companies():
	rows = frappe.get_all("Company", fields=["name", "country", "tax_id"])
	return [r.name for r in rows if r.country in ITALY and (r.tax_id or "").strip()]


# ------------------------------------------------------------------ registrazione presso l'intermediario


@frappe.whitelist()
def register_company(company: str, receive_supplier_invoices: int | str = 0):
	"""Registra l'azienda presso l'intermediario per inviare (e, a richiesta, ricevere) le fatture."""
	frappe.only_for(REVIEW_ROLES)
	if frappe.get_cached_value("Company", company, "country") not in ITALY:
		frappe.throw(_("Only Italian companies are registered for e-invoicing."))
	fiscal_id = _fiscal_id(company)
	if not fiscal_id:
		frappe.throw(_("Set the Tax ID (VAT number) of the company first."))
	email = frappe.db.get_value("Company", company, "email") or frappe.db.get_value(
		"User", frappe.session.user, "email"
	)
	client = _client(_settings(require_enabled=False))
	try:
		return client.register_company(
			fiscal_id,
			frappe.db.get_value("Company", company, "company_name") or company,
			email,
			customer_invoice=True,
			supplier_invoice=bool(int(receive_supplier_invoices)),
		)
	except provider.Unavailable as exc:
		frappe.throw(_("The provider is not reachable now, try again later. ({0})").format(str(exc)))
	except provider.EInvoiceError as exc:
		frappe.throw(str(exc))




@frappe.whitelist()
def set_supplier_invoice(company: str, enabled: int | str = 1):
	"""Accende o spegne la ricezione delle fatture dei fornitori presso l'intermediario."""
	frappe.only_for(REVIEW_ROLES)
	client = _client(_settings(require_enabled=False))
	try:
		return client.update_company(_fiscal_id(company), supplier_invoice=bool(int(enabled)))
	except provider.Unavailable as exc:
		frappe.throw(_("The provider is not reachable now, try again later. ({0})").format(str(exc)))
	except provider.EInvoiceError as exc:
		frappe.throw(str(exc))


# ------------------------------------------------------------------ fatture ricevute


def sync_incoming():
	"""Ogni 15 minuti: scarica le fatture dei fornitori nuove. Un errore su una non ferma le altre."""
	if not frappe.db.exists("DocType", SETTINGS) or not frappe.db.exists("DocType", RECEIVED):
		return
	settings = frappe.get_cached_doc(SETTINGS)
	if not (settings.enabled and settings.receive_supplier_invoices):
		return
	client = _client(settings)
	new_count = 0
	for company in _italian_companies():
		try:
			new_count += _sync_company(client, company)
		except provider.AuthError:
			frappe.log_error(title="E-invoice incoming", message="The provider rejected the token.")
			return
		except Exception:
			frappe.db.rollback()
			frappe.log_error(title="E-invoice incoming", message=f"Company {company}: check failed")
	frappe.db.set_single_value(SETTINGS, "last_incoming_sync", now_datetime())
	frappe.db.commit()
	if new_count:
		_notify(
			_("{0} new supplier e-invoice(s) received").format(new_count),
			_("Open Received E-Invoice to check them and create the draft Purchase Invoices."),
			"",
			doctype=RECEIVED,
		)


def _sync_company(client, company):
	fiscal_id = _fiscal_id(company)
	created = 0
	for page in range(MAX_PAGES):
		rows = client.list_incoming(fiscal_id, skip=page * PAGE, limit=PAGE)
		for row in rows:
			if frappe.db.exists(RECEIVED, {"provider_id": row["id"]}):
				continue
			try:
				_store_received(client, company, row)
				frappe.db.commit()
				created += 1
			except fatturapa.InvalidInvoice as exc:
				frappe.db.rollback()
				frappe.log_error(
					title="E-invoice incoming", message=f"Received invoice {row['id']} not readable: {exc}"
				)
		if len(rows) < PAGE:
			break
	return created


def _store_received(client, company, row):
	xml = client.get_invoice_xml(row["id"])
	data = fatturapa.parse(xml)
	supplier, document = data["supplier"], data["document"]
	doc = frappe.get_doc(
		{
			"doctype": RECEIVED,
			"provider_id": row["id"],
			"status": "New",
			"company": company,
			"received_on": now_datetime(),
			"supplier_name": supplier["name"] or row.get("supplier_name"),
			"supplier_vat": supplier["vat_id"] or row.get("supplier_vat"),
			"supplier_tax_code": supplier["tax_code"] or row.get("supplier_tax_code"),
			"document_type": document["type"] or row.get("type"),
			"document_number": document["number"] or row.get("document_number"),
			"issue_date": document["date"] or row.get("issue_date") or None,
			"currency": document["currency"],
			"total": document["total"],
			"causale": document["causale"],
			"vat_summary": "\n".join(
				f"{r['vat_rate']:g}% {r['nature']}: imponibile {r['taxable']:.2f}, imposta {r['tax']:.2f}".replace("  ", " ")
				for r in data["vat_summary"]
			),
			"xml_sha256": data["sha256"],
		}
	)
	doc.insert(ignore_permissions=True)
	file_doc = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": fatturapa.safe_filename(f"{supplier['vat_id']}_{document['number']}.xml"),
			"attached_to_doctype": RECEIVED,
			"attached_to_name": doc.name,
			"attached_to_field": "file",
			"is_private": 1,
			"content": xml,
		}
	)
	file_doc.save(ignore_permissions=True)
	frappe.db.set_value(RECEIVED, doc.name, "file", file_doc.file_url, update_modified=False)
	return doc.name


@frappe.whitelist()
def create_purchase_invoice(received: str):
	"""Crea una BOZZA di fattura d'acquisto dalla fattura ricevuta. Non registra nulla: la controlla una persona."""
	frappe.only_for(REVIEW_ROLES)
	rec = frappe.get_doc(RECEIVED, received)
	if rec.purchase_invoice:
		frappe.throw(_("A draft Purchase Invoice already exists: {0}").format(rec.purchase_invoice))
	data = fatturapa.parse(_read_xml(rec))
	supplier = _supplier_for(data["supplier"])
	document = data["document"]

	pi = frappe.new_doc("Purchase Invoice")
	pi.company = rec.company
	pi.supplier = supplier
	pi.bill_no = document["number"]
	pi.bill_date = document["date"] or None
	pi.currency = document["currency"]
	pi.is_return = 1 if document["type"] == "TD04" else 0
	sign = -1 if pi.is_return else 1
	expense_account = _expense_account(rec.company)
	for line in data["lines"]:
		qty = abs(line["quantity"]) or 1.0
		pi.append(
			"items",
			{
				"item_name": (line["description"] or _("Line {0}").format(line["number"]))[:140],
				"description": line["description"],
				"qty": sign * qty,
				"rate": abs(line["unit_price"]) if line["unit_price"] else abs(line["net_total"]) / qty,
				"expense_account": expense_account,
			},
		)
	tax_total = sum(r["tax"] for r in data["vat_summary"])
	pi.remarks = _(
		"Draft created from the received e-invoice {0}. Document total {1}, VAT {2}: add the VAT lines and check every amount before submitting."
	).format(rec.name, document["total"], round(tax_total, 2))
	pi.insert()
	frappe.db.set_value(RECEIVED, rec.name, {"status": "Imported", "purchase_invoice": pi.name}, update_modified=True)
	return pi.name


def _expense_account(company):
	"""Conto di costo di partenza per le righe della bozza: quello predefinito dell'azienda, altrimenti il primo conto di
	costo foglia. La persona che controlla la bozza lo cambia riga per riga."""
	account = frappe.get_cached_value("Company", company, "default_expense_account")
	if account:
		return account
	return frappe.db.get_value(
		"Account",
		{"company": company, "root_type": "Expense", "is_group": 0, "disabled": 0, "account_type": ("in", ["Expense Account", ""])},
		"name",
		order_by="name asc",
	)


def _read_xml(rec):
	file_doc = frappe.get_doc("File", {"file_url": rec.file})
	content = file_doc.get_content()
	return content.encode("utf-8") if isinstance(content, str) else content


def _supplier_for(info):
	vat = (info.get("vat_id") or "").strip()
	candidates = [vat, f"{info.get('country') or 'IT'}{vat}"] if vat else []
	if candidates:
		found = frappe.db.get_value("Supplier", {"tax_id": ("in", candidates)}, "name")
		if found:
			return found
	group = frappe.db.get_single_value("Buying Settings", "supplier_group") or frappe.db.get_value(
		"Supplier Group", {"is_group": 0}, "name"
	)
	supplier = frappe.get_doc(
		{
			"doctype": "Supplier",
			"supplier_name": (info.get("name") or vat or _("Unknown supplier"))[:140],
			"supplier_group": group,
			"supplier_type": "Company",
			"tax_id": vat or None,
			"country": "Italy" if (info.get("country") or "IT") == "IT" else None,
		}
	)
	supplier.insert(ignore_permissions=True)
	return supplier.name


@frappe.whitelist()
def ignore_received(received: str):
	frappe.only_for(REVIEW_ROLES)
	frappe.db.set_value(RECEIVED, received, "status", "Ignored")
	return "Ignored"


# ------------------------------------------------------------------ esportazione delle copie di sicurezza


@frappe.whitelist()
def export_archive(company: str, from_date: str, to_date: str):
	"""ZIP con i file inviati nel periodo e un elenco con le impronte SHA-256, per tenerne una copia fuori dal sistema."""
	frappe.only_for(REVIEW_ROLES)
	start, end = getdate(from_date), getdate(to_date)
	if end < start or (end - start).days > 400:
		frappe.throw(_("Choose a period of at most 400 days."))
	rows = frappe.get_all(
		"E-Invoice Archive",
		filters={"company": company, "issue_date": ("between", [start, end])},
		fields=["name", "sales_invoice", "document_number", "issue_date", "delivery_status", "xml_sha256", "xml_file"],
		order_by="issue_date asc, name asc",
		limit=5000,
	)
	buffer = io.BytesIO()
	manifest = io.StringIO()
	writer = csv.writer(manifest)
	writer.writerow(["document", "issue_date", "status", "sha256", "file"])
	with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
		for row in rows:
			file_doc = frappe.get_doc("File", {"file_url": row.xml_file}) if row.xml_file else None
			if not file_doc:
				continue
			content = file_doc.get_content()
			content = content.encode("utf-8") if isinstance(content, str) else content
			name = fatturapa.safe_filename(f"{row.sales_invoice}.xml")
			zf.writestr(name, content)
			ok = fatturapa.sha256_of(content) == row.xml_sha256
			writer.writerow([row.document_number, row.issue_date, row.delivery_status, row.xml_sha256 + ("" if ok else " (MISMATCH)"), name])
		zf.writestr("manifest.csv", manifest.getvalue())
	out = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": f"e-invoice-archive-{start}-{end}.zip",
			"is_private": 1,
			"content": buffer.getvalue(),
		}
	)
	out.save(ignore_permissions=True)
	return {"file_url": out.file_url, "count": len(rows)}

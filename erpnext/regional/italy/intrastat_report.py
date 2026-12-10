"""Colla Frappe per l'Intrastat: estrae le righe fattura verso/da partner UE.

NON ESEGUITO in un sito Frappe (ambiente di sviluppo senza Frappe): le query usano campi standard di
ERPNext (customs_tariff_number sull'Articolo, total_weight sulle righe) ma vanno provate su un sito
reale. La logica di validazione/raggruppamento e' in intrastat.py ed e' coperta da test.
"""
import frappe
from frappe import _

from erpnext.regional.italy.intrastat import EU_COUNTRIES, Report, line_from_row

_QUERY = """
	select inv.name as invoice, party.tax_id as tax_id,
		country.code as country_code, item.customs_tariff_number, row.base_net_amount,
		row.total_weight, row.qty
	from `tab{doctype} Item` row
	join `tab{doctype}` inv on inv.name = row.parent
	join `tab{party_doctype}` party on party.name = inv.{party}
	left join `tabAddress` addr on addr.name = inv.{address_field}
	left join `tabCountry` country on country.name = addr.country
	join `tabItem` item on item.name = row.item_code
	where inv.docstatus = 1 and inv.company = %(company)s
		and inv.posting_date between %(from_date)s and %(to_date)s
		and item.is_stock_item = 1
"""


@frappe.whitelist()
def get_intrastat_report(company: str, kind: str, year: int, period: int, from_date: str, to_date: str):
	"""Ritorna {csv, errors, total} per il periodo. kind: 'cessioni' (vendite) o 'acquisti'."""
	frappe.only_for(("Accounts Manager", "Accounts User", "System Manager"))
	if kind == "cessioni":
		sql = _QUERY.format(doctype="Sales Invoice", party="customer", party_doctype="Customer", address_field="customer_address")
	elif kind == "acquisti":
		sql = _QUERY.format(doctype="Purchase Invoice", party="supplier", party_doctype="Supplier", address_field="supplier_address")
	else:
		frappe.throw(_("kind must be 'cessioni' or 'acquisti'"))
	rows = frappe.db.sql(sql, {"company": company, "from_date": from_date, "to_date": to_date}, as_dict=True)
	rows = [r for r in rows if (r.get("country_code") or "").upper() in EU_COUNTRIES]
	report = Report(kind, int(year), int(period), [line_from_row(r, kind) for r in rows])
	return {"csv": report.to_csv(), "errors": report.validate(), "total": str(report.total_value)}

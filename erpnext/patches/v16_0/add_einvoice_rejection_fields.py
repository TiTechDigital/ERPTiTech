import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
	"""Add the SdI discard date and the indicative resend deadline to Sales Invoice on every site."""
	from erpnext.regional.italy.setup import get_custom_fields

	ours = {"einvoice_rejected_on", "einvoice_resend_by"}
	fields = [f for f in get_custom_fields()["Sales Invoice"] if f["fieldname"] in ours]
	create_custom_fields({"Sales Invoice": fields}, ignore_validate=True, update=True)
	frappe.clear_cache(doctype="Sales Invoice")
	frappe.db.updatedb("Sales Invoice")

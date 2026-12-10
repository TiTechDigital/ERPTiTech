import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def execute():
	"""Add the e-invoice delivery fields (status, provider id, message) to Sales Invoice on every site.

	Only these fields, not the whole Italy set: the delivery module can be switched on later on any site."""
	from erpnext.regional.italy.setup import get_custom_fields

	ours = {"sb_einvoice_delivery", "cb_einvoice_delivery"}
	fields = [
		f
		for f in get_custom_fields()["Sales Invoice"]
		if f["fieldname"] in ours or f["fieldname"].startswith("einvoice_")
	]
	create_custom_fields({"Sales Invoice": fields}, ignore_validate=True, update=True)
	frappe.clear_cache(doctype="Sales Invoice")
	frappe.db.updatedb("Sales Invoice")

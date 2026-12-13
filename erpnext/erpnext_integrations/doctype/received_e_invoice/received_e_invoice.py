import frappe
from frappe import _
from frappe.model.document import Document


class ReceivedEInvoice(Document):
	def validate(self):
		# The record of a tax document received from the SdI is not edited by hand: only status and notes change.
		if not self.is_new():
			locked = (
				"provider_id", "company", "supplier_name", "supplier_vat", "supplier_tax_code", "document_type",
				"document_number", "issue_date", "currency", "total", "vat_summary", "causale", "file", "xml_sha256",
				"received_on",
			)
			for field in locked:
				if self.has_value_changed(field):
					frappe.throw(_("{0} cannot be changed.").format(_(self.meta.get_label(field))))

	def on_trash(self):
		frappe.throw(_("A received e-invoice cannot be deleted. Set it to Ignored instead."))

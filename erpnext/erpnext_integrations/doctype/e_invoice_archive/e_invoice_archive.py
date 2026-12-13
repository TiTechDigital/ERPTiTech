import frappe
from frappe import _
from frappe.model.document import Document


class EInvoiceArchive(Document):
	def validate(self):
		if not self.is_new():
			frappe.throw(_("An archived e-invoice cannot be changed."))

	def on_trash(self):
		frappe.throw(_("An archived e-invoice cannot be deleted."))

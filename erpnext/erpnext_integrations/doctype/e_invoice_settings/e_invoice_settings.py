import frappe
from frappe import _
from frappe.model.document import Document


class EInvoiceSettings(Document):
	def validate(self):
		if not self.enabled:
			return
		if not self.get_password("token", raise_exception=False):
			frappe.throw(_("Enter the provider token before enabling e-invoicing."))
		if self.environment == "Production" and not self.confirm_production:
			frappe.throw(_("Tick Confirm Production to send real invoices."))
		if self.base_url and not str(self.base_url).lower().startswith("https://"):
			frappe.throw(_("The custom address must start with https://"))

	@frappe.whitelist()
	def test_connection(self):
		frappe.only_for(("System Manager", "Accounts Manager"))
		from erpnext.erpnext_integrations.einvoice.frappe_glue import test_connection

		return test_connection()

from urllib.parse import urlsplit
from uuid import UUID

import frappe
from frappe import _
from frappe.model.document import Document


class StokkaConnection(Document):
	def validate(self):
		try:
			self.connection_id = str(UUID(self.connection_id))
		except (ValueError, TypeError, AttributeError):
			frappe.throw(_("Enter the Connection ID shown by Stokka."))
		url = urlsplit(self.api_url)
		if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
			frappe.throw(_("Enter a Stokka HTTPS API URL without credentials, query, or fragment."))
		warehouse = frappe.db.get_value("Warehouse", self.warehouse, ["company", "is_group"], as_dict=True)
		if not warehouse or warehouse.company != self.company or warehouse.is_group:
			frappe.throw(_("Select a leaf warehouse that belongs to this company."))
		items = [row.item for row in self.stock_items]
		if len(items) != len(set(items)) or len(items) > 500:
			frappe.throw(_("List each item once, with at most 500 items per connection."))

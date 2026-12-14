# Copyright (c) 2026, TiTech Digital and contributors
# For license information, please see license.txt

from frappe.model.document import Document


class HRDirectoryEntry(Document):
	"""A read-only copy of one TiTech HR employee: name, role, department. Written only by the copy job."""

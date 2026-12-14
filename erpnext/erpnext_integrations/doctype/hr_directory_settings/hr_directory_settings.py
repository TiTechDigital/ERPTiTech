# Copyright (c) 2026, TiTech Digital and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class HRDirectorySettings(Document):
	def validate(self):
		url = (self.hr_site_url or "").strip().rstrip("/")
		self.hr_site_url = url
		if self.enabled:
			if not url:
				frappe.throw(_("Enter the address of the TiTech HR site."))
			if not url.startswith("https://") and not frappe.conf.get("allow_insecure_hr_directory"):
				frappe.throw(_("The TiTech HR address must start with https://"))
			if not self.api_key or not self.get_password("api_secret", raise_exception=False):
				frappe.throw(_("Enter the API key and the API secret of the directory user."))

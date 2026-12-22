# Copyright (c) 2026, TiTech Digital and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class SemaforoSettings(Document):
	def validate(self):
		self.service_url = (self.service_url or "").strip().rstrip("/")
		self.history_months = min(24, max(1, self.history_months or 12))
		if self.has_value_changed("company") or self.has_value_changed("service_url"):
			# Another company or another Semaforo starts from nothing: send everything again.
			self.synced_until = self.last_full_sync = None
		if not self.enabled:
			return
		if not self.company:
			frappe.throw(_("Choose the company."))
		if not self.service_url:
			frappe.throw(_("Enter the address of Semaforo."))
		if not self.service_url.startswith("https://") and not frappe.conf.get("allow_insecure_semaforo"):
			frappe.throw(_("The Semaforo address must start with https://"))
		if len(self.get_password("service_key", raise_exception=False) or "") < 32:
			frappe.throw(_("The shared key must be at least 32 characters long."))

	def on_update(self):
		frappe.clear_cache()  # the browser learns from the boot data whether to show the light

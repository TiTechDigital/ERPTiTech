import frappe

from erpnext.hooks import app_favicon_url, app_logo_url


def execute():
	if frappe.db.get_single_value("Website Settings", "favicon") == app_logo_url:
		frappe.db.set_single_value("Website Settings", "favicon", app_favicon_url)

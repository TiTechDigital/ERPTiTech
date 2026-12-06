import frappe

from erpnext.hooks import app_title


def execute():
	if frappe.db.get_single_value("System Settings", "app_name") == "ERPNext":
		frappe.db.set_single_value("System Settings", "app_name", app_title)

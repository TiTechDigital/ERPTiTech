import frappe

from erpnext.hooks import app_logo_url, app_title


def execute():
	settings = {
		"Website Settings": {
			"app_name": ("ERPNext", app_title),
			"app_logo": ("/assets/erpnext/images/erpnext-logo.svg", app_logo_url),
			"favicon": ("/assets/erpnext/images/erpnext-favicon.svg", app_logo_url),
			"brand_html": ("ERPNext", app_title),
		},
		"Navbar Settings": {
			"app_logo": ("/assets/erpnext/images/erpnext-logo.svg", app_logo_url),
		},
	}

	for doctype, fields in settings.items():
		for field, (previous, replacement) in fields.items():
			if frappe.db.get_single_value(doctype, field) == previous:
				frappe.db.set_single_value(doctype, field, replacement)

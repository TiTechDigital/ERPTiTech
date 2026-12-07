from urllib.parse import quote

import frappe

from erpnext.erpnext_integrations.enable_banking import complete_consent

no_cache = 1


def get_context(context):
	name = complete_consent(frappe.form_dict.state, frappe.form_dict.code, frappe.form_dict.error)
	frappe.local.flags.redirect_location = "/desk/bank-account/" + quote(name, safe="")
	raise frappe.Redirect

import frappe

no_cache = 1


def get_context(context):
	if frappe.session.user == "Guest":
		frappe.local.flags.redirect_location = "/login?redirect-to=/cloud"
		raise frappe.Redirect
	context.title = "TiTech Cloud"
	context.full_name = frappe.utils.get_fullname(frappe.session.user)
	context.apps = [
		{
			"name": "TiTechERP",
			"text": frappe._("Accounting, sales, purchasing and stock"),
			"url": "https://clouderp.titechdigital.it",
			"logo": "/assets/erpnext/images/titecherp.svg",
		},
		{
			"name": "TiTech HR",
			"text": frappe._("People, attendance and payroll"),
			"url": "https://cloudhr.titechdigital.it",
			"logo": "/assets/hrms/images/titech-hr-logo.svg",
		},
		{
			"name": "Stokka WMS",
			"text": frappe._("Locations, movements and shipping"),
			"url": "https://wms.titechdigital.it",
			"logo": "/assets/erpnext/images/stokka.svg",
		},
	]

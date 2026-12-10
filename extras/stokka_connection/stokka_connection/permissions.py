import frappe


def check_app_permission():
	"""Same rule as TiTechERP: desk users yes, website users and guests no."""
	if frappe.session.user == "Administrator":
		return True
	from frappe.utils.user import is_website_user

	return not is_website_user()

"""Second tile for the apps screen: Stokka WMS.

Frappe shows one tile per app (the first entry of `add_to_apps_screen`), so a second tile has to be
added to the boot data. It opens the Stokka WMS web app, which stays a separate site with its own login.
"""

import frappe

WMS_URL = "https://wms.titechdigital.it"


def boot_session(bootinfo):
	from stokka_connection.permissions import check_app_permission

	if frappe.session.user == "Guest" or not check_app_permission():
		return
	app_data = bootinfo.get("app_data")
	if app_data is None or any(a.get("app_name") == "stokka_wms" for a in app_data):
		return
	app_data.append(
		dict(
			on_apps_screen=True,
			sequence_id=3,
			app_name="stokka_wms",
			app_title="Stokka WMS",
			app_route=WMS_URL,
			desk_route="",
			module_icons=[],
			app_logo_url="/assets/erpnext/images/stokka.svg",
			dock=[],
		)
	)

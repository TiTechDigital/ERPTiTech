app_name = "stokka_connection"
app_title = "Stokka Connection"
app_publisher = "TiTech Digital"
app_description = "Stokka Connection as its own app next to TiTechERP"
app_email = "info@titechdigital.it"
app_license = "gpl-3.0"
required_apps = ["frappe/erpnext"]

app_logo_url = "/assets/erpnext/images/stokka_connection.svg"

# One tile on the apps screen, like TiTechERP and Framework. The connection (settings, pairing, stock
# comparison) is part of TiTechERP; this app only gives it its own place on the screen.
add_to_apps_screen = [
	{
		"name": "stokka_connection",
		"logo": "/assets/erpnext/images/stokka_connection.svg",
		"title": "Stokka Connection",
		"route": "/desk/stokka-connection",
		"has_permission": "stokka_connection.permissions.check_app_permission",
		"sequence_id": 2,
	},
]

# Second tile (Stokka WMS) on the apps screen, added to the boot data: see boot.py
boot_session = "stokka_connection.boot.boot_session"

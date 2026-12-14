app_name = "titech_cloud"
app_title = "TiTech Cloud"
app_publisher = "TiTech Digital"
app_description = "Entry site for TiTechERP, TiTech HR and Stokka WMS"
app_email = "info@titechdigital.it"
app_license = "gpl-3.0"

app_logo_url = "/assets/erpnext/images/stokka_connection.svg"

# After sign-in the desk opens on /cloud, the page that lists the products.
add_to_apps_screen = [
	{
		"name": "titech_cloud",
		"logo": "/assets/erpnext/images/stokka_connection.svg",
		"title": "TiTech Cloud",
		"route": "/cloud",
		"sequence_id": 1,
	}
]

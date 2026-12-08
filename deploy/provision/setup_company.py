"""Create the customer's company, fiscal year, address, tax data and warehouse on a NEW, empty ERP site.
Runs inside the backend container (see provision_customer.sh). Refuses a site that already has a company.

env: SITE*, COMPANY_NAME*, COMPANY_ABBR*, ADMIN_EMAIL*, ADMIN_NAME, COUNTRY (Italy), CURRENCY (EUR), TIMEZONE (Europe/Rome),
     CHART (Standard), TAX_ID*, FISCAL_REGIME (RF01-Ordinario, Italy only), ADDRESS_LINE1*, CITY*, PINCODE*, PROVINCE, WAREHOUSE_NAME (Main Warehouse)
"""
import os
import sys

import frappe
from frappe.utils import getdate, nowdate

e = os.environ
missing = [k for k in ("SITE", "COMPANY_NAME", "COMPANY_ABBR", "ADMIN_EMAIL", "TAX_ID", "ADDRESS_LINE1", "CITY", "PINCODE") if not e.get(k)]
if missing:
	sys.exit("Missing: " + ", ".join(missing))
frappe.init(site=e["SITE"], sites_path=".")
frappe.connect()
frappe.set_user("Administrator")
if frappe.db.count("Company"):
	sys.exit("This site already has a company; refusing to set up again.")

country, year = e.get("COUNTRY", "Italy"), getdate(nowdate()).year
args = frappe._dict(
	language="en", country=country, timezone=e.get("TIMEZONE", "Europe/Rome"), currency=e.get("CURRENCY", "EUR"),
	full_name=e.get("ADMIN_NAME", "Administrator"), email=e["ADMIN_EMAIL"], company_name=e["COMPANY_NAME"], company_abbr=e["COMPANY_ABBR"],
	chart_of_accounts=e.get("CHART", "Standard"), fy_start_date=f"{year}-01-01", fy_end_date=f"{year}-12-31", domain="Distribution",
)
from frappe.desk.page.setup_wizard.setup_wizard import setup_complete

setup_complete(args)
frappe.db.commit()
frappe.init(site=e["SITE"], sites_path=".")  # fresh state after the wizard
frappe.connect()
frappe.set_user("Administrator")

c = frappe.get_doc("Company", e["COMPANY_NAME"])
c.tax_id = e["TAX_ID"]
if country == "Italy" and c.meta.has_field("fiscal_regime"):
	c.fiscal_regime = e.get("FISCAL_REGIME", "RF01-Ordinario")
c.save()

addr = frappe.get_doc({"doctype": "Address", "address_title": c.name, "address_type": "Billing", "address_line1": e["ADDRESS_LINE1"], "city": e["CITY"],
	"pincode": e["PINCODE"], "state": e.get("PROVINCE", ""), "country": country, "links": [{"link_doctype": "Company", "link_name": c.name}]}).insert()

wh_title = e.get("WAREHOUSE_NAME", "Main Warehouse")
wh = f"{wh_title} - {c.abbr}"
if not frappe.db.exists("Warehouse", wh):
	frappe.get_doc({"doctype": "Warehouse", "warehouse_name": wh_title, "company": c.name}).insert()
frappe.db.commit()
print(f"OK company={c.name} abbr={c.abbr} warehouse={wh} address={addr.name}")
print(f"WAREHOUSE={wh}")

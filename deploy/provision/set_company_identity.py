"""Set an existing company's tax ID, fiscal regime and address (the three things Italian invoicing needs). Safe to re-run.
env: SITE, COMPANY (default: first), TAX_ID*, ADDRESS_LINE1*, CITY*, PINCODE*, PROVINCE, FISCAL_REGIME (RF01-Ordinario), FISCAL_CODE
"""
import os
import sys

import frappe

e = os.environ
miss = [k for k in ("TAX_ID", "ADDRESS_LINE1", "CITY", "PINCODE") if not e.get(k)]
if miss:
	sys.exit("Missing: " + ", ".join(miss))
frappe.init(site=e.get("SITE", "titecherp.localhost"), sites_path=".")
frappe.connect()
frappe.set_user("Administrator")
name = e.get("COMPANY") or frappe.db.get_value("Company", {}, "name", order_by="creation asc")
c = frappe.get_doc("Company", name)
c.tax_id = e["TAX_ID"]
if c.meta.has_field("fiscal_regime"):
	c.fiscal_regime = e.get("FISCAL_REGIME", "RF01-Ordinario")
if e.get("FISCAL_CODE") and c.meta.has_field("fiscal_code"):
	c.fiscal_code = e["FISCAL_CODE"]
c.save()
vals = {"address_line1": e["ADDRESS_LINE1"], "city": e["CITY"], "pincode": e["PINCODE"], "state": e.get("PROVINCE", ""), "country": c.country}
ex = frappe.db.sql("select a.name from `tabAddress` a join `tabDynamic Link` d on d.parent=a.name where d.link_doctype='Company' and d.link_name=%s limit 1", name)
if ex:
	a = frappe.get_doc("Address", ex[0][0]); a.update(vals); a.save()
else:
	a = frappe.get_doc({"doctype": "Address", "address_title": name, "address_type": "Billing", **vals, "links": [{"link_doctype": "Company", "link_name": name}]}).insert()
frappe.db.commit()
print(f"OK {name}: tax ID, fiscal regime and address {a.name} saved")

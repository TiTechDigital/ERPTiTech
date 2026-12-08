"""Setup checklist: is this ERP site ready to invoice, receive stock and ship through Stokka?
Read-only. Prints PASS / FAIL / WARN with the exact fix for each. Exit code 1 if anything FAILs.

  env: SITE (default titecherp.localhost), COMPANY (default: the only/first company), WAREHOUSE (optional)
Run: see deploy/provision/README.md
"""
import os
import sys

import frappe
from frappe.utils import nowdate

frappe.init(site=os.environ.get("SITE", "titecherp.localhost"), sites_path=".")
frappe.connect()
frappe.set_user("Administrator")
fails = warns = 0


def out(level, name, fix=""):
	global fails, warns
	fails += level == "FAIL"
	warns += level == "WARN"
	print(f"{level:5} {name}" + (f"\n        -> {fix}" if fix and level != "PASS" else ""), flush=True)


def need(ok, name, fix, level="FAIL"):
	out("PASS" if ok else level, name, fix)
	return ok


company = os.environ.get("COMPANY") or frappe.db.get_value("Company", {}, "name", order_by="creation asc")
if not need(bool(company), "A company exists", "Create it in Setup Wizard or Company list"):
	sys.exit(1)
c = frappe.get_doc("Company", company)
print(f"Company: {c.name}  (country {c.country}, currency {c.default_currency})\n")

# Identity and invoicing
need(bool(c.country), "Company country set", "Company > Country")
need(bool(c.get("tax_id")), "Company tax ID (VAT / Partita IVA) set", "Company > Tax ID")
link = frappe.db.sql(
	"""select a.name from `tabAddress` a join `tabDynamic Link` d on d.parent = a.name
	where d.link_doctype = 'Company' and d.link_name = %s and ifnull(a.disabled,0) = 0 limit 1""", company)
need(bool(link), "Company has an address (required by Italian e-invoicing)",
	f"Create an Address (Address Line 1, City, Pincode, Country) and link it to Company '{company}' in its Links table")
if link:
	a = frappe.get_doc("Address", link[0][0])
	need(bool(a.address_line1 and a.city and a.country), "Company address is complete (line, city, country)", f"Edit Address {a.name}")
	if c.country == "Italy":
		need(bool(a.get("pincode")), "Company address has a postal code (CAP)", f"Edit Address {a.name}")
		need(bool(a.get("state") or a.get("county")), "Company address has a province", f"Edit Address {a.name}", "WARN")
if c.country == "Italy" and c.meta.has_field("fiscal_regime"):
	need(bool(c.get("fiscal_regime")), "Fiscal regime set (e.g. RF01 ordinary)", "Company > Fiscal Regime (Italy)")
	if c.meta.has_field("fiscal_code"):
		need(bool(c.get("fiscal_code")), "Company fiscal code (codice fiscale) set (invoices need it with the tax ID)", "Company > Fiscal Code, or set FISCAL_CODE with set_company_identity.py")

# Chart of accounts and defaults
n_acc = frappe.db.count("Account", {"company": company})
need(n_acc > 20, f"Chart of accounts loaded ({n_acc} accounts)", "Delete the empty company and recreate it with a standard chart")
for f, label in [("default_receivable_account", "receivable"), ("default_payable_account", "payable"),
		("default_income_account", "income"), ("default_expense_account", "expense"),
		("stock_adjustment_account", "stock adjustment"), ("default_inventory_account", "inventory"),
		("cost_center", "cost center"), ("round_off_account", "round-off"), ("default_cash_account", "cash")]:
	if c.meta.has_field(f):
		need(bool(c.get(f)), f"Default {label} account/field set", f"Company > {f.replace('_', ' ').title()}",
			"WARN" if f in ("default_cash_account", "round_off_account") else "FAIL")
need(bool(frappe.db.exists("Account", {"company": company, "account_type": "Bank", "is_group": 0})),
	"A bank account exists in the chart", "Add a Bank account under Bank Accounts", "WARN")

# Fiscal year and tax
need(bool(frappe.db.sql("select name from `tabFiscal Year` where %s between year_start_date and year_end_date and disabled = 0", nowdate())),
	"A fiscal year covers today", "Accounting > Fiscal Year > New")
need(bool(frappe.db.count("Item Tax Template", {"company": company})) or bool(frappe.db.count("Sales Taxes and Charges Template", {"company": company})),
	"A sales tax / VAT template exists for the company", "Accounting > Sales Taxes and Charges Template", "WARN")

# Masters used by orders
need(bool(frappe.db.exists("Customer Group", {"is_group": 0})), "A non-group Customer Group exists", "Create one (e.g. Commercial)")
need(bool(frappe.db.exists("Territory", {"is_group": 0})), "A non-group Territory exists", "Create one (e.g. Italy)")
need(bool(frappe.db.exists("Item Group", {"is_group": 0})), "A non-group Item Group exists", "Create one (e.g. Products)")
need(bool(frappe.db.exists("Price List", {"selling": 1, "enabled": 1})), "A selling Price List exists", "Create 'Standard Selling'")
mop = frappe.db.get_value("Mode of Payment Account", {"company": company, "parent": "Cash"}, "default_account")
need(bool(mop), "Mode of Payment 'Cash' has an account for this company", "Accounting > Mode of Payment > Cash > Accounts", "WARN")

# Warehouse and Stokka
wh_name = os.environ.get("WAREHOUSE")
whs = frappe.get_all("Warehouse", filters={"company": company, "is_group": 0, "disabled": 0}, pluck="name")
need(bool(whs), "At least one stock warehouse for the company", "Stock > Warehouse > New")
if wh_name:
	need(wh_name in whs, f"Warehouse '{wh_name}' exists for this company", "Create it or fix WAREHOUSE")
if frappe.db.exists("DocType", "Stokka Connection"):
	conns = frappe.get_all("Stokka Connection", filters={"company": company}, fields=["name", "enabled", "warehouse", "api_url", "auto_send", "webhook_secret"])
	live = [x for x in conns if x.enabled]
	need(bool(live), "An enabled Stokka connection exists", "Stokka Connection > 'Connect to Stokka Automatically'")
	for x in live:
		need(bool(x.warehouse), f"Connection {x.name[:8]}: warehouse set", "Set the warehouse on the connection")
		need(bool(x.auto_send), f"Connection {x.name[:8]}: orders send automatically", "Tick 'Auto Send' on the connection", "WARN")
		need(bool(frappe.db.count("Stokka Stock Item", {"parent": x.name})), f"Connection {x.name[:8]}: catalog has items", "Run 'Sync Catalog' or import items first", "WARN")
else:
	out("WARN", "Stokka integration not installed in this image", "Rebuild the image from the production branch")

# Housekeeping
need(bool(frappe.db.get_single_value("System Settings", "country")), "System country set", "System Settings > Country", "WARN")
need(bool(frappe.db.exists("Email Account", {"enable_outgoing": 1})), "Outgoing email is configured", "Email Account > enable Outgoing", "WARN")
need(frappe.db.get_value("User", "Administrator", "enabled") == 1 and bool(frappe.db.count("User", {"enabled": 1, "user_type": "System User"}) > 1),
	"A named admin user exists besides 'Administrator'", "Create a personal System Manager user for the customer", "WARN")

print(f"\n{'READY' if not fails else 'NOT READY'}: {fails} fail, {warns} warning")
frappe.destroy()
sys.exit(1 if fails else 0)

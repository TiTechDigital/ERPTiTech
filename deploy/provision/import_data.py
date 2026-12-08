"""Import a customer's items, customers, suppliers and opening stock from spreadsheets, with checks.

Files (CSV or XLSX, first row = headers) in IMPORT_DIR (default /tmp/import), all optional:
  items.csv          item_code*, item_name*, item_group, stock_uom, barcode, standard_rate
  customers.csv      customer_name*, customer_group, territory, tax_id, email, phone, address_line1, city, pincode, country
  suppliers.csv      supplier_name*, supplier_group, tax_id, email, phone, address_line1, city, pincode, country
  opening_stock.csv  item_code*, warehouse*, qty*, valuation_rate*
  (* required)  Templates: deploy/provision/templates/

env: SITE, COMPANY, IMPORT_DIR, APPLY=1 to really write (default is a DRY RUN that validates and rolls everything back).
Existing records are skipped, never overwritten. Any validation error stops the run before anything is written.
"""
import csv
import os
import re
import sys

import frappe
from frappe.utils import cint, flt, nowdate

frappe.init(site=os.environ.get("SITE", "titecherp.localhost"), sites_path=".")
frappe.connect()
frappe.set_user("Administrator")
APPLY = os.environ.get("APPLY") == "1"
DIR = os.environ.get("IMPORT_DIR", "/tmp/import")
company = os.environ.get("COMPANY") or frappe.db.get_value("Company", {}, "name", order_by="creation asc")
country = frappe.db.get_value("Company", company, "country")
errors, warnings, stats = [], [], {}


def rows(base):
	for ext in ("csv", "xlsx"):
		p = os.path.join(DIR, f"{base}.{ext}")
		if not os.path.exists(p):
			continue
		if ext == "csv":
			with open(p, newline="", encoding="utf-8-sig") as f:
				data = list(csv.DictReader(f))
		else:
			import openpyxl
			ws = openpyxl.load_workbook(p, read_only=True, data_only=True).active
			it = ws.iter_rows(values_only=True)
			head = [str(h or "").strip() for h in next(it, [])]
			data = [dict(zip(head, ["" if v is None else v for v in r])) for r in it]
		return [{(k or "").strip(): (str(v).strip() if v is not None else "") for k, v in r.items()} for r in data if any(str(v).strip() for v in r.values())]
	return None


def err(f, n, msg):
	errors.append(f"{f} row {n}: {msg}")


def pick(doctype, filters, label):
	v = frappe.db.get_value(doctype, filters, "name")
	if not v:
		errors.append(f"No usable {label} found in the system; create one first")
	return v


def check_vat(f, n, r):
	t = r.get("tax_id", "")
	if t and country == "Italy" and not re.fullmatch(r"(IT)?\d{11}", t.replace(" ", "")):
		warnings.append(f"{f} row {n}: tax_id '{t}' is not an Italian Partita IVA (11 digits)")


def make_address(title, link_dt, link_name, r):
	if not r.get("address_line1"):
		return
	a = frappe.get_doc({"doctype": "Address", "address_title": title, "address_type": "Billing", "address_line1": r["address_line1"],
		"city": r.get("city", ""), "pincode": r.get("pincode", ""), "country": r.get("country") or country,
		"email_id": r.get("email", ""), "phone": r.get("phone", ""), "links": [{"link_doctype": link_dt, "link_name": link_name}]})
	a.insert()


def seen_check(f, data, key):
	s = {}
	for n, r in enumerate(data, 2):
		k = r.get(key, "").lower()
		if k in s:
			err(f, n, f"duplicate {key} '{r.get(key)}' (also row {s[k]})")
		s[k] = n


data = {k: rows(k) for k in ("items", "customers", "suppliers", "opening_stock")}
if not any(v is not None for v in data.values()):
	sys.exit(f"No files found in {DIR}. Expected items/customers/suppliers/opening_stock .csv or .xlsx")
print(f"Company {company} | folder {DIR} | {'APPLY (writes)' if APPLY else 'DRY RUN (nothing is kept)'}\n")

# ---- validate everything first ----
item_codes = set(frappe.get_all("Item", pluck="name"))
new_items = set()
if data["items"]:
	seen_check("items", data["items"], "item_code")
	grp_default = pick("Item Group", {"is_group": 0}, "Item Group")
	for n, r in enumerate(data["items"], 2):
		for k in ("item_code", "item_name"):
			if not r.get(k):
				err("items", n, f"{k} is required")
		if r.get("item_group") and not frappe.db.exists("Item Group", r["item_group"]):
			err("items", n, f"item_group '{r['item_group']}' does not exist")
		if r.get("stock_uom") and not frappe.db.exists("UOM", r["stock_uom"]):
			err("items", n, f"stock_uom '{r['stock_uom']}' does not exist (e.g. Nos, Kg, Box)")
		if r.get("standard_rate") and flt(r["standard_rate"]) < 0:
			err("items", n, "standard_rate cannot be negative")
		if r.get("item_code") in item_codes:
			warnings.append(f"items row {n}: {r['item_code']} already exists, skipped")
		else:
			new_items.add(r.get("item_code"))
for f, dt, nm, gdt, gk in (("customers", "Customer", "customer_name", "Customer Group", "customer_group"), ("suppliers", "Supplier", "supplier_name", "Supplier Group", "supplier_group")):
	if not data[f]:
		continue
	seen_check(f, data[f], nm)
	for n, r in enumerate(data[f], 2):
		if not r.get(nm):
			err(f, n, f"{nm} is required")
		if r.get(gk) and not frappe.db.exists(gdt, r[gk]):
			err(f, n, f"{gk} '{r[gk]}' does not exist")
		if r.get("email") and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", r["email"]):
			err(f, n, f"email '{r['email']}' is not valid")
		if r.get("address_line1") and not (r.get("city") and (r.get("country") or country)):
			err(f, n, "address needs city (and country)")
		check_vat(f, n, r)
		if r.get(nm) and frappe.db.exists(dt, r[nm]):
			warnings.append(f"{f} row {n}: {r[nm]} already exists, skipped")
if data["opening_stock"]:
	whs = set(frappe.get_all("Warehouse", filters={"company": company, "is_group": 0}, pluck="name"))
	seen = set()
	for n, r in enumerate(data["opening_stock"], 2):
		ic, wh = r.get("item_code", ""), r.get("warehouse", "")
		if ic not in item_codes and ic not in new_items:
			err("opening_stock", n, f"item_code '{ic}' is not in the system or in items file")
		if wh not in whs:
			err("opening_stock", n, f"warehouse '{wh}' is not a stock warehouse of {company} (known: {', '.join(sorted(whs)) or 'none'})")
		try:
			if flt(r.get("qty")) <= 0:
				err("opening_stock", n, "qty must be greater than 0")
			if flt(r.get("valuation_rate")) <= 0:
				err("opening_stock", n, "valuation_rate must be greater than 0 (unit cost)")
		except Exception:
			err("opening_stock", n, "qty / valuation_rate must be numbers")
		if (ic, wh) in seen:
			err("opening_stock", n, f"{ic} in {wh} appears twice; combine into one row")
		seen.add((ic, wh))
		if frappe.db.get_value("Item", ic, "has_batch_no") or frappe.db.get_value("Item", ic, "has_serial_no"):
			err("opening_stock", n, f"{ic} uses batches/serials; import it by hand")
	if not frappe.db.exists("Account", {"company": company, "account_name": ["like", "Temporary Opening%"]}):
		errors.append("No 'Temporary Opening' account in the chart (needed for opening stock)")

for w in warnings:
	print("WARN  " + w)
if errors:
	for e in errors:
		print("ERROR " + e)
	print(f"\n{len(errors)} error(s). Fix the files and run again. Nothing was written.")
	sys.exit(1)

# ---- write (rolled back unless APPLY=1) ----
frappe.db.savepoint("import_data")
try:
	for r in data["items"] or []:
		if r["item_code"] in item_codes:
			continue
		frappe.get_doc({"doctype": "Item", "item_code": r["item_code"], "item_name": r["item_name"], "item_group": r.get("item_group") or grp_default,
			"stock_uom": r.get("stock_uom") or "Nos", "is_stock_item": 1, "standard_rate": flt(r.get("standard_rate")),
			"barcodes": [{"barcode": r["barcode"]}] if r.get("barcode") else []}).insert()
		stats["items"] = stats.get("items", 0) + 1
	cg = pick("Customer Group", {"is_group": 0}, "Customer Group") if data["customers"] else None
	tr = pick("Territory", {"is_group": 0}, "Territory") if data["customers"] else None
	sg = pick("Supplier Group", {"is_group": 0}, "Supplier Group") if data["suppliers"] else None
	if errors:
		raise Exception("; ".join(errors))
	for r in data["customers"] or []:
		if frappe.db.exists("Customer", r["customer_name"]):
			continue
		c = frappe.get_doc({"doctype": "Customer", "customer_name": r["customer_name"], "customer_type": "Company", "customer_group": r.get("customer_group") or cg,
			"territory": r.get("territory") or tr, "tax_id": r.get("tax_id", "")}).insert()
		make_address(c.name, "Customer", c.name, r)
		stats["customers"] = stats.get("customers", 0) + 1
	for r in data["suppliers"] or []:
		if frappe.db.exists("Supplier", r["supplier_name"]):
			continue
		s = frappe.get_doc({"doctype": "Supplier", "supplier_name": r["supplier_name"], "supplier_group": r.get("supplier_group") or sg, "tax_id": r.get("tax_id", "")}).insert()
		make_address(s.name, "Supplier", s.name, r)
		stats["suppliers"] = stats.get("suppliers", 0) + 1
	if data["opening_stock"]:
		diff = frappe.db.get_value("Account", {"company": company, "account_name": ["like", "Temporary Opening%"]}, "name")
		sr = frappe.get_doc({"doctype": "Stock Reconciliation", "purpose": "Opening Stock", "company": company, "posting_date": nowdate(), "expense_account": diff,
			"items": [{"item_code": r["item_code"], "warehouse": r["warehouse"], "qty": flt(r["qty"]), "valuation_rate": flt(r["valuation_rate"])} for r in data["opening_stock"]]})
		sr.insert()
		sr.submit()
		stats["opening_stock_lines"] = len(data["opening_stock"])
		stats["stock_reconciliation"] = sr.name
	if not APPLY:
		frappe.db.rollback(save_point="import_data")
	else:
		frappe.db.commit()
except Exception as e:
	frappe.db.rollback()
	print(f"\nFAILED while writing, everything rolled back: {e}")
	sys.exit(1)

print(f"\n{'IMPORTED' if APPLY else 'DRY RUN OK (nothing kept). Re-run with APPLY=1 to write'}: {stats or 'nothing new'}")
if APPLY and data["opening_stock"]:
	print("Next: Stokka does not see this stock yet. Receive it there (Inbound) so both systems agree, or use deploy/checks/connect_and_test.py style receipts.")
frappe.destroy()

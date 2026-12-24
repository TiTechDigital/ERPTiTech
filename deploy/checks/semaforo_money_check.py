"""Checks the cash totals sent to Semaforo for "Posso?" on a company made for the purpose. Nothing is kept: everything is rolled back.

cd sites && SITE=test.localhost ../env/bin/python ../apps/erpnext/deploy/checks/semaforo_money_check.py
"""

import os
import sys
from unittest.mock import patch

import frappe
from frappe.utils import add_days, add_months, getdate, nowdate

frappe.init(site=os.environ["SITE"], sites_path=".")
if not frappe.conf.get("allow_tests"):
	sys.exit("This site does not allow tests (allow_tests in site_config.json).")
frappe.connect()
frappe.flags.mute_emails = True

from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from erpnext.erpnext_integrations import semaforo

results, tag, today = [], frappe.generate_hash(length=5), nowdate()


def ok(label, value, expected):
	results.append(value == expected)
	print(
		("ok    " if results[-1] else "FAIL  ")
		+ label
		+ ("" if results[-1] else f": got {value!r}, expected {expected!r}")
	)


def day(n):
	return add_days(today, n)


def new(**values):
	return frappe.get_doc(values).insert(ignore_permissions=True, ignore_mandatory=True)


def run():
	abbr = tag.upper()
	company = new(
		doctype="Company", company_name=f"Prova Cassa {tag}", abbr=abbr, default_currency="EUR", country="Italy",
		create_chart_of_accounts_based_on="Standard Template",
	).name  # fmt: skip
	first = getdate(today).replace(day=1)
	for year in {getdate(day(-120)).year, getdate(today).year, getdate(day(60)).year}:
		if not frappe.db.exists(
			"Fiscal Year", {"year_start_date": f"{year}-01-01", "year_end_date": f"{year}-12-31"}
		):
			new(
				doctype="Fiscal Year",
				year=f"{year} {tag}",
				year_start_date=f"{year}-01-01",
				year_end_date=f"{year}-12-31",
			)
	ok("nothing written on the bank: no figure instead of zero", semaforo._money(company), None)

	def find(**filters):
		return frappe.db.get_value("Account", {"company": company, "is_group": 0, **filters})

	center = frappe.db.get_value("Cost Center", {"company": company, "is_group": 0})
	parent = frappe.db.get_value(
		"Account", {"company": company, "is_group": 1, "account_type": "Bank"}
	) or frappe.db.get_value(
		"Account", {"company": company, "is_group": 1, "root_type": "Asset", "parent_account": ["is", "set"]}
	)
	bank = new(
		doctype="Account",
		account_name="Banca Prova",
		company=company,
		parent_account=parent,
		account_type="Bank",
	).name
	till = (
		find(account_type="Cash")
		or new(
			doctype="Account",
			account_name="Cassa Prova",
			company=company,
			parent_account=parent,
			account_type="Cash",
		).name
	)
	equity, expense, income = (
		find(root_type="Equity"),
		find(root_type="Expense", account_type=""),
		find(root_type="Income"),
	)
	expense = expense or find(root_type="Expense")

	def journal(date, take, give, amount):
		doc = new(
			doctype="Journal Entry", company=company, posting_date=date, voucher_type="Journal Entry", cheque_no="1", cheque_date=date,
			accounts=[
				{"account": give, "debit_in_account_currency": amount, "cost_center": center},
				{"account": take, "credit_in_account_currency": amount, "cost_center": center},
			],
		)  # fmt: skip
		doc.submit()
		return doc

	journal(add_months(first, -3), equity, bank, 10000)
	journal(add_months(first, -1), bank, till, 500)  # from one pocket to the other: not an outgoing
	journal(add_months(first, -2), bank, expense, 3000)
	journal(add_months(first, -1), bank, expense, 3000)
	journal(add_months(first, -1), bank, expense, 900).cancel()

	service = new(
		doctype="Item",
		item_code=f"SERV-{tag}",
		item_name="Servizio",
		item_group=frappe.db.get_value("Item Group", {"is_group": 0}),
		stock_uom="Nos",
		is_stock_item=0,
	).name
	who = new(doctype="Customer", customer_name=f"Cliente {tag}", customer_type="Company").name
	supplier = new(
		doctype="Supplier",
		supplier_name=f"Fornitore {tag}",
		supplier_type="Company",
		supplier_group=frappe.db.get_value("Supplier Group", {"is_group": 0}),
	).name

	def invoice(doctype, amount, posted, due, submit=True):
		sale = doctype == "Sales Invoice"
		doc = frappe.get_doc(
			{
				"doctype": doctype, "company": company, "customer" if sale else "supplier": who if sale else supplier, "set_posting_time": 1,
				"posting_date": posted, "due_date": due, "bill_no": frappe.generate_hash(length=6), "bill_date": posted, "currency": "EUR", "conversion_rate": 1,
				"items": [{"item_code": service, "qty": 1, "rate": amount, "income_account": income, "expense_account": expense, "cost_center": center}],
			}
		)  # fmt: skip
		doc.insert()
		doc.submit()
		return doc

	def pay(doc, date):
		entry = get_payment_entry(doc.doctype, doc.name, bank_account=bank)
		entry.posting_date = entry.reference_date = date
		entry.reference_no = "1"
		entry.insert()
		entry.submit()

	pay(invoice("Sales Invoice", 400, day(-70), day(-40)), day(-30))
	pay(invoice("Purchase Invoice", 700, day(-60), day(-20)), day(-12))
	invoice("Sales Invoice", 600, day(-35), day(-5))
	invoice("Sales Invoice", 800, day(-20), day(10))
	invoice("Sales Invoice", 5000, day(-20), day(10)).cancel()
	invoice("Purchase Invoice", 1000, day(-10), day(20))
	advance = frappe.get_doc(
		{
			"doctype": "Payment Entry", "payment_type": "Receive", "company": company, "posting_date": today, "party_type": "Customer", "party": who,
			"paid_from": frappe.db.get_value("Company", company, "default_receivable_account"), "paid_to": bank, "paid_amount": 200, "received_amount": 200,
			"source_exchange_rate": 1, "target_exchange_rate": 1, "reference_no": "1", "reference_date": today,
		}
	)  # fmt: skip
	advance.insert()
	advance.submit()

	money = semaforo._money(company)
	ok("cash is bank plus till", money["cashCents"], (10000 - 6000 + 400 - 700 + 200) * 100)
	ok(
		"to collect: by due date, less the 200 received in advance, without the cancelled one",
		money["receivable"], [{"due": str(day(-5)), "cents": 40000}, {"due": str(day(10)), "cents": 80000}],
	)  # fmt: skip
	ok("to pay", money["payable"], [{"due": str(day(20)), "cents": 100000}])
	ok("customers pay ten days late", money["lateDays"], 10)
	ok("suppliers are paid after 48 days", money["supplierDays"], 48)
	ok("6.000 of wages in three months, neither suppliers nor transfers", money["outgoingsCents"], 200000)
	ok("no stock, no figure", money["stockCents"], None)
	ok("only totals leave the ERP", who in str(money) or supplier in str(money), False)

	sent = []
	with patch.object(
		semaforo, "_post", lambda path, body, timeout=8: sent.append((path, body)) or {"ok": True}
	):
		for share in (1, 0):
			frappe.db.set_single_value("Semaforo Settings", {"company": company, "share_money": share})
			semaforo.send_money()
	ok(
		"sent when allowed, taken away when not",
		sent,
		[("/facts", {"money": money}), ("/facts", {"money": None})],
	)


def quiet(*args, **kwargs):
	pass


try:
	with (
		patch("erpnext.regional.italy.utils.sales_invoice_validate", quiet),
		patch("erpnext.regional.italy.utils.sales_invoice_on_submit", quiet),
		patch.object(frappe.db, "commit", quiet),
	):
		run()
finally:
	frappe.db.rollback()
	frappe.clear_cache()
print(f"\n{sum(results)}/{len(results)}")
sys.exit(0 if results and all(results) else 1)

"""Live check: bank auto-reconcile of exact matches.

Runs against the real site but creates its test records inside ONE database transaction and rolls it
back at the end, so nothing is left behind. Needs one active company Bank Account linked to a ledger
account and one income account in the same currency. Run it with deploy/checks/README.md.
"""
import os
import sys

import frappe
from frappe.utils import flt, nowdate

frappe.init(site=os.environ.get("SITE", "titecherp.localhost"), sites_path=".")
frappe.connect()
frappe.set_user("Administrator")

results = []


def check(name, ok, detail=""):
	results.append(bool(ok))
	print(("PASS  " if ok else "FAIL  ") + name + (f"  ({detail})" if detail else ""))


def stop(message):
	print("STOP  " + message)
	frappe.db.rollback()
	frappe.destroy()
	sys.exit(2)


try:
	banks = frappe.get_all(
		"Bank Account",
		filters={"is_company_account": 1, "disabled": 0, "account": ["is", "set"]},
		fields=["name", "account"],
		limit=1,
	)
	if not banks:
		stop("Create an active company Bank Account linked to a ledger account first.")
	bank = banks[0]
	ledger = frappe.db.get_value("Account", bank.account, ["company", "account_currency"], as_dict=True)
	company, currency = ledger.company, ledger.account_currency
	cost_center = frappe.db.get_value("Company", company, "cost_center")
	income = frappe.db.get_value(
		"Account",
		{"company": company, "is_group": 0, "root_type": "Income", "account_currency": currency, "disabled": 0},
		"name",
	)
	if not income:
		stop(f"No income account in {currency} found for company {company}.")
	print(f"Using Bank Account {bank.name}, company {company}, currency {currency}")

	def make_voucher(ref, amount):
		doc = frappe.get_doc(
			{
				"doctype": "Journal Entry",
				"voucher_type": "Bank Entry",
				"company": company,
				"posting_date": nowdate(),
				"cheque_no": ref,
				"cheque_date": nowdate(),
				"accounts": [
					{"account": bank.account, "debit_in_account_currency": amount},
					{"account": income, "credit_in_account_currency": amount, "cost_center": cost_center},
				],
			}
		)
		doc.insert()
		doc.submit()
		return doc.name

	def make_transaction(tag, ref, amount):
		doc = frappe.get_doc(
			{
				"doctype": "Bank Transaction",
				"company": company,
				"bank_account": bank.name,
				"date": nowdate(),
				"currency": currency,
				"deposit": amount,
				"withdrawal": 0,
				"transaction_id": "enable-banking-sandbox:selftest-" + tag,
				"reference_number": ref,
				"description": "SELF-TEST " + tag,
			}
		)
		doc.insert()
		doc.submit()
		return doc.name

	# A: exactly one matching voucher -> must reconcile
	make_voucher("SELFTEST-A", 12.34)
	bt_a = make_transaction("a", "SELFTEST-A", 12.34)
	# B: two vouchers with the same reference and amount -> ambiguous, must stay for a person
	make_voucher("SELFTEST-B", 20.00)
	make_voucher("SELFTEST-B", 20.00)
	bt_b = make_transaction("b", "SELFTEST-B", 20.00)
	# C: voucher amount differs by one cent -> must not match
	make_voucher("SELFTEST-C", 7.77)
	bt_c = make_transaction("c", "SELFTEST-C", 7.78)
	# D: no reference -> never auto-matched
	make_voucher("SELFTEST-D", 5.55)
	bt_d = make_transaction("d", "", 5.55)

	from erpnext.erpnext_integrations.enable_banking import auto_reconcile_exact_matches

	count = auto_reconcile_exact_matches(bank.name)
	print(f"auto_reconcile_exact_matches reported {count} reconciled (other pending mock transactions may count too)")

	status = lambda name: frappe.db.get_value("Bank Transaction", name, "status")  # noqa: E731
	check("A  one exact match is reconciled", status(bt_a) == "Reconciled", status(bt_a))
	check("B  two candidates are left for a person", status(bt_b) == "Unreconciled", status(bt_b))
	check("C  amount off by a cent is left alone", status(bt_c) == "Unreconciled", status(bt_c))
	check("D  no reference is left alone", status(bt_d) == "Unreconciled", status(bt_d))
	allocated = flt(frappe.db.get_value("Bank Transaction", bt_a, "allocated_amount"))
	check("A  allocated amount equals the deposit", abs(allocated - 12.34) < 0.005, str(allocated))
finally:
	frappe.db.rollback()  # nothing from this test is kept
	frappe.destroy()

print("\nRESULT: " + ("ALL PASSED" if results and all(results) else "FAILURES - see FAIL lines above"))
sys.exit(0 if results and all(results) else 1)

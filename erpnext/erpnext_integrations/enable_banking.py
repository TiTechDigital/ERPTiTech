"""Read-only Enable Banking integration (production and sandbox) for company bank accounts."""

import hashlib
import json
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import quote, urlsplit

import frappe
import jwt
import requests
from frappe import _
from frappe.utils import add_days, flt, getdate, now_datetime, nowdate
from frappe.utils.password import get_decrypted_password, set_encrypted_password

API = "https://api.enablebanking.com"
CALLBACK_PATH = "/banking/enable-banking/callback"
SANDBOX_HOST = "tilisy-sandbox.enablebanking.com"
RECONNECT_REQUIRED = "Reconnect required"
DEFAULT_CONSENT_DAYS = 90
MAX_CONSENT_DAYS = 180
REMINDER_DAYS = 7
INITIAL_IMPORT_DAYS = 90
SYNC_OVERLAP_DAYS = 7
MATCH_DAYS_BEFORE = 180  # how far back a voucher may be dated, relative to the bank transaction
MATCH_DAYS_AFTER = 30
DEFAULT_AUTO_POST_MAX = 5000  # larger amounts are always left for a person

# Production and sandbox are kept apart: separate config keys, stored connections and transaction IDs.
CONFIG_KEYS = {"production": "enable_banking", "sandbox": "enable_banking_sandbox"}
CONNECTION_FIELDS = {"production": "enable_banking_connection", "sandbox": "enable_banking_sandbox_connection"}
ID_PREFIXES = {"production": "enable-banking:", "sandbox": "enable-banking-sandbox:"}


def banking_mode():
	"""Return "production" when the site has live credentials, "sandbox" for test credentials, else None."""
	if frappe.conf.get("enable_banking"):
		return "production"
	if frappe.conf.get("enable_banking_sandbox"):
		return "sandbox"
	return None


class ReconnectRequired(frappe.ValidationError):
	pass


def _bank_account(name):
	frappe.only_for("System Manager")
	account = frappe.get_doc("Bank Account", name)
	account.check_permission("write")
	if not account.is_company_account or not account.account or account.disabled:
		frappe.throw(_("Select an active company bank account linked to a ledger account."))
	return account


def _settings():
	mode = banking_mode()
	if not mode:
		frappe.throw(_("Enable Banking is not configured for this site."))
	settings = frappe.conf.get(CONFIG_KEYS[mode]) or {}
	if not all(settings.get(field) for field in ("app_id", "private_key_path", "redirect_url")):
		frappe.throw(_("Enable Banking is not configured for this site."))
	redirect = urlsplit(settings["redirect_url"])
	allowed_schemes = {"https"} if mode == "production" else {"http", "https"}
	if (
		redirect.scheme not in allowed_schemes
		or not redirect.hostname
		or redirect.path != CALLBACK_PATH
		or redirect.query
		or redirect.fragment
	):
		frappe.throw(_("Configure the exact Enable Banking callback URL registered for this site."))
	return {**settings, "mode": mode}


def _request(settings, method, path, **kwargs):
	now = int(time.time())
	try:
		key = Path(settings["private_key_path"]).read_bytes()
		token = jwt.encode(
			{"iss": "enablebanking.com", "aud": "api.enablebanking.com", "iat": now, "exp": now + 300},
			key,
			algorithm="RS256",
			headers={"kid": settings["app_id"]},
		)
	except (OSError, ValueError, jwt.PyJWTError):
		frappe.throw(_("Cannot read or use the Enable Banking private key."))
	try:
		response = requests.request(
			method,
			API + path,
			headers={"Authorization": f"Bearer {token}"},
			timeout=15,
			allow_redirects=False,
			**kwargs,
		)
		if response.status_code in {404, 410} and path.startswith("/accounts/"):
			frappe.throw(_("Reconnect the bank account to renew access."), ReconnectRequired)
		if not 200 <= response.status_code < 300:
			frappe.throw(_("Enable Banking returned HTTP {0}.").format(response.status_code))
		return response.json()
	except (requests.RequestException, ValueError):
		frappe.throw(_("Could not read the Enable Banking response. Try again."))


def _connection(name, mode):
	value = get_decrypted_password("Bank Account", name, CONNECTION_FIELDS[mode], raise_exception=False)
	return json.loads(value) if value else None


def _country(value):
	value = (value or "").strip().upper()
	if len(value) != 2 or not value.isalpha():
		frappe.throw(_("Enter a two-letter country code, for example IT."))
	return value


def _psu_type(value):
	if value not in {"business", "personal"}:
		frappe.throw(_("Choose Business or Personal."))
	return value


def _banks(settings, country, psu_type):
	key = f"enable_banking_banks:{settings['mode']}:{country}:{psu_type}"
	cached = frappe.cache.get_value(key)
	if cached is not None:
		return cached
	data = _request(settings, "GET", "/aspsps", params={"country": country})
	banks = {}
	for row in data.get("aspsps") or []:
		name = row.get("name")
		if not name or (row.get("country") and row["country"] != country):
			continue
		types = row.get("psu_types") or ([row["psu_type"]] if row.get("psu_type") else [])
		if types and psu_type not in types:
			continue
		banks[name] = {"name": name, "country": country, "max_validity": row.get("maximum_consent_validity")}
	result = sorted(banks.values(), key=lambda bank: bank["name"].lower())
	frappe.cache.set_value(key, result, expires_in_sec=3600)
	return result


def _consent_valid_until(max_validity_seconds):
	"""Ask for the longest consent the bank allows, never more than MAX_CONSENT_DAYS."""
	try:
		seconds = int(max_validity_seconds)
	except (TypeError, ValueError):
		seconds = DEFAULT_CONSENT_DAYS * 86400
	seconds = min(max(seconds, 3600), MAX_CONSENT_DAYS * 86400) - 60
	return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()


def _account_iban(row):
	account_id = row.get("account_id") or {}
	iban = account_id.get("iban") or row.get("iban") or ""
	return iban.replace(" ", "").upper()


def _pick_account(accounts, bank_account_iban):
	"""Choose which authorized bank account belongs to this Bank Account, never guessing between several."""
	usable = [row for row in accounts if row.get("uid")]
	iban = (bank_account_iban or "").replace(" ", "").upper()
	if iban:
		matches = [row for row in usable if _account_iban(row) == iban]
		if len(matches) == 1:
			return matches[0]
		if any(_account_iban(row) for row in usable):
			frappe.throw(_("None of the authorized accounts matches the IBAN on this Bank Account."))
	if len(usable) == 1:
		return usable[0]
	frappe.throw(
		_("The bank returned several accounts. Enter this account's IBAN on the Bank Account, then connect again.")
	)


@frappe.whitelist()
def list_banks(country: str = "IT", psu_type: str = "business"):
	frappe.only_for("System Manager")
	return _banks(_settings(), _country(country), _psu_type(psu_type))


@frappe.whitelist(methods=["POST"])
def start_consent(bank_account: str, bank: str | None = None, country: str = "IT", psu_type: str = "business"):
	account = _bank_account(bank_account)
	settings = _settings()
	mode = settings["mode"]
	country, psu_type = _country(country), _psu_type(psu_type)
	if mode == "sandbox" and bank in {None, "Mock ASPSP"}:
		choice = {"name": "Mock ASPSP", "max_validity": None}
	else:
		choice = next((row for row in _banks(settings, country, psu_type) if row["name"] == bank), None)
	if not choice:
		frappe.throw(_("Choose a bank from the list."))
	state = secrets.token_urlsafe(32)
	valid_until = _consent_valid_until(choice["max_validity"])
	data = _request(
		settings,
		"POST",
		"/auth",
		json={
			"access": {"valid_until": valid_until},
			"aspsp": {"name": choice["name"], "country": country},
			"state": state,
			"redirect_url": settings["redirect_url"],
			"psu_type": psu_type,
		},
	)
	link = urlsplit(data.get("url") or "")
	if link.scheme != "https" or not link.netloc or (mode == "sandbox" and link.netloc != SANDBOX_HOST):
		frappe.throw(_("Enable Banking did not return a valid consent link. Check your application."))
	frappe.cache.set_value(
		f"enable_banking_{mode}:{state}",
		{
			"account": account.name,
			"user": frappe.session.user,
			"sid": frappe.session.sid,
			"valid_until": valid_until,
			"bank": choice["name"],
			"country": country,
		},
		expires_in_sec=600,
	)
	return data["url"]


def complete_consent(state, code, error=None):
	frappe.only_for("System Manager")
	if not state or len(state) > 100:
		frappe.throw(_("Missing or invalid bank consent. Start again from the Bank Account."))
	settings = _settings()
	mode = settings["mode"]
	key = f"enable_banking_{mode}:{state}"
	with frappe.cache.lock(frappe.cache.make_key(key + ":lock"), timeout=30, blocking_timeout=3):
		pending = frappe.cache.get_value(key, use_local_cache=False)
		if not pending or pending["user"] != frappe.session.user or pending["sid"] != frappe.session.sid:
			frappe.throw(_("This bank consent has expired. Start again from the Bank Account."))
		account = _bank_account(pending["account"])
		frappe.cache.delete_value(key)
		if error or not code:
			frappe.throw(_("Bank consent was not completed. Start again from the Bank Account."))
		session = _request(settings, "POST", "/sessions", json={"code": code})
		chosen = _pick_account(session.get("accounts") or [], account.iban)
		frappe.db.get_value("Bank Account", account.name, "name", for_update=True)
		set_encrypted_password(
			"Bank Account",
			account.name,
			json.dumps(
				{
					"uid": chosen["uid"],
					"app_id": settings["app_id"],
					"valid_until": pending.get("valid_until"),
					"bank": pending.get("bank"),
				}
			),
			CONNECTION_FIELDS[mode],
		)
		# A connected account syncs on its own from now on; the user can still switch it off.
		frappe.db.set_value(
			"Bank Account",
			account.name,
			{"enable_banking_auto_sync": 1, "enable_banking_auto_reconcile": 1},
			update_modified=False,
		)
		_set_sync_status(account.name, "Connected")
		# The consent return is a browser GET, so Frappe does not commit it automatically.
		frappe.db.commit()
		return account.name


def _transaction_values(account, row, currency, mode):
	raw_amount = row.get("transaction_amount") or {}
	reference = row.get("entry_reference") or row.get("transaction_id")
	direction = row.get("credit_debit_indicator")
	if (
		row.get("status") != "BOOK"
		or not reference
		or not row.get("booking_date")
		or direction not in {"CRDT", "DBIT"}
		or raw_amount.get("currency") != currency
	):
		return None
	try:
		amount = abs(Decimal(str(raw_amount.get("amount"))))
	except InvalidOperation:
		return None
	if not amount.is_finite() or not amount:
		return None
	identifier = hashlib.sha256(f"{account}\0{reference}".encode()).hexdigest()
	return {
		"doctype": "Bank Transaction",
		"bank_account": account,
		"date": getdate(row["booking_date"]),
		"currency": currency,
		"deposit": amount if direction == "CRDT" else 0,
		"withdrawal": amount if direction == "DBIT" else 0,
		"transaction_id": ID_PREFIXES[mode] + identifier,
		"reference_number": str(reference)[:140],
		"description": " ".join(row.get("remittance_information") or []),
	}


@frappe.whitelist(methods=["POST"])
def sync_transactions(bank_account: str):
	return _sync_account(_bank_account(bank_account))


@frappe.whitelist(methods=["POST"])
def set_scheduled_sync(bank_account: str, enabled: bool):
	account = _bank_account(bank_account)
	settings = _settings()
	frappe.db.get_value("Bank Account", account.name, "name", for_update=True)
	if enabled:
		_require_connection(account.name, settings)
	frappe.db.set_value("Bank Account", account.name, "enable_banking_auto_sync", int(enabled))


def enqueue_scheduled_syncs():
	mode = banking_mode()
	if not mode:
		return
	for name in frappe.get_all(
		"Bank Account",
		filters={"enable_banking_auto_sync": 1, "disabled": 0, "is_company_account": 1},
		pluck="name",
	):
		job_id = hashlib.sha256(name.encode()).hexdigest()
		frappe.enqueue(
			run_scheduled_sync,
			queue="long",
			job_id=f"enable-banking-{mode}:{job_id}",
			deduplicate=True,
			bank_account=name,
		)


def run_scheduled_sync(bank_account: str):
	if not banking_mode():
		return
	if not frappe.db.get_value("Bank Account", bank_account, "name", for_update=True):
		return
	frappe.db.savepoint("enable_banking_sync")
	try:
		_sync_account(frappe.get_doc("Bank Account", bank_account), scheduled=True)
	except ReconnectRequired:
		frappe.db.rollback(save_point="enable_banking_sync")
		_set_sync_status(bank_account, RECONNECT_REQUIRED)
	except Exception:
		frappe.db.rollback(save_point="enable_banking_sync")
		_set_sync_status(bank_account, "Sync failed. Try a manual sync for details.")
		frappe.logger("enable_banking").warning("Scheduled bank sync failed for %s", bank_account)


def _require_connection(name, settings):
	connection = _connection(name, settings["mode"])
	if not connection or connection["app_id"] != settings["app_id"]:
		frappe.throw(_("Connect a bank account first."), ReconnectRequired)
	if connection.get("valid_until") and datetime.now(timezone.utc) >= datetime.fromisoformat(
		connection["valid_until"]
	):
		frappe.throw(_("Reconnect the bank account to renew access."), ReconnectRequired)
	return connection


def _set_sync_status(name, status, *, success=False):
	values = {"enable_banking_sync_status": status}
	if success:
		values["enable_banking_last_sync"] = now_datetime()
	frappe.db.set_value("Bank Account", name, values, update_modified=False)


def _sync_account(account, *, scheduled=False):
	settings = _settings()
	# Serialize writes for this Bank Account, including overlapping syncs and reconnects.
	current = frappe.db.get_value(
		"Bank Account",
		account.name,
		[
			"account",
			"disabled",
			"is_company_account",
			"enable_banking_auto_sync",
			"enable_banking_sync_status",
			"enable_banking_last_sync",
			"enable_banking_sync_from",
			"enable_banking_auto_reconcile",
			"enable_banking_auto_invoice",
		],
		as_dict=True,
		for_update=True,
	)
	if not current or current.disabled or not current.is_company_account or not current.account:
		frappe.throw(_("Select an active company bank account linked to a ledger account."))
	if scheduled and (
		not current.enable_banking_auto_sync or current.enable_banking_sync_status == RECONNECT_REQUIRED
	):
		return
	connection = _require_connection(account.name, settings)
	currency = frappe.db.get_value("Account", current.account, "account_currency")
	path = "/accounts/" + quote(connection["uid"], safe="") + "/transactions"
	params = {"date_from": str(_sync_start(current))}
	result = {"imported": 0, "duplicates": 0, "skipped": 0}
	seen_pages = set()

	for _page in range(25):
		data = _request(settings, "GET", path, params=params)
		for row in data["transactions"]:
			values = _transaction_values(account.name, row, currency, settings["mode"])
			if not values:
				result["skipped"] += 1
			elif frappe.db.get_value(
				"Bank Transaction", {"transaction_id": values["transaction_id"]}, "name", for_update=True
			):
				result["duplicates"] += 1
			else:
				transaction = frappe.get_doc(values).insert()
				transaction.submit()
				result["imported"] += 1
		next_page = data.get("continuation_key")
		if not next_page:
			status = "Imported: {imported}. Duplicates: {duplicates}. Skipped: {skipped}.".format(**result)
			if current.enable_banking_auto_reconcile:
				result["matched"] = auto_reconcile_exact_matches(account.name)
				status += f" Auto-matched: {result['matched']}."
				result["posted"] = auto_post_rule_entries(account.name)
				status += f" Posted by rules: {result['posted']}."
			if current.enable_banking_auto_invoice:
				result["invoices"] = auto_pay_matching_invoices(account.name)
				status += f" Invoices paid: {result['invoices']}."
			_set_sync_status(account.name, status, success=True)
			return result
		if next_page in seen_pages:
			break
		seen_pages.add(next_page)
		params["continuation_key"] = next_page
	frappe.throw(
		_("The bank returned too many transaction pages or repeated a page. No transactions were saved.")
	)


def _sync_start(current):
	"""First sync imports from the chosen date (default 90 days back); later syncs re-read a short overlap."""
	start = getdate(current.enable_banking_sync_from) if current.enable_banking_sync_from else None
	start = start or getdate(add_days(nowdate(), -INITIAL_IMPORT_DAYS))
	if current.enable_banking_last_sync:
		start = max(start, getdate(add_days(getdate(current.enable_banking_last_sync), -SYNC_OVERLAP_DAYS)))
	return start


def send_consent_expiry_reminders():
	"""Daily: tell System Managers which bank connections expire soon. Renewal itself needs the account owner at their bank."""
	mode = banking_mode()
	if not mode:
		return
	managers = frappe.get_all(
		"Has Role", filters={"role": "System Manager", "parenttype": "User"}, pluck="parent"
	)
	managers = frappe.get_all("User", filters={"name": ["in", managers], "enabled": 1}, pluck="name")
	for name in frappe.get_all(
		"Bank Account",
		filters={"enable_banking_auto_sync": 1, "disabled": 0, "is_company_account": 1},
		pluck="name",
	):
		connection = _connection(name, mode)
		if not connection or not connection.get("valid_until"):
			continue
		days_left = (datetime.fromisoformat(connection["valid_until"]) - datetime.now(timezone.utc)).days
		if days_left >= REMINDER_DAYS:
			continue
		if days_left < 0:
			_set_sync_status(name, RECONNECT_REQUIRED)
			subject = _("Bank connection for {0} has expired. Reconnect it to resume syncing.").format(name)
		else:
			_set_sync_status(name, f"Reconnect within {days_left + 1} day(s)")
			subject = _("Bank connection for {0} expires in {1} day(s). Reconnect it from the Bank Account.").format(
				name, days_left + 1
			)
		for user in managers:
			frappe.get_doc(
				{
					"doctype": "Notification Log",
					"for_user": user,
					"type": "Alert",
					"subject": subject,
					"document_type": "Bank Account",
					"document_name": name,
				}
			).insert(ignore_permissions=True)


def find_exact_match(transaction, vouchers):
	"""Return the single Payment Entry, Journal Entry or POS Sales Invoice payment with the same bank reference, currency and
	amount, or None when there is no match or more than one. Anything ambiguous is left to a person."""
	if not transaction.get("reference_number"):
		return None
	matches = [
		row
		for row in vouchers
		if row.get("doctype") in {"Payment Entry", "Journal Entry", "Sales Invoice"}
		and row.get("reference_no") == transaction["reference_number"]
		and row.get("currency") == transaction["currency"]
		and flt(row.get("paid_amount")) == flt(transaction["unallocated_amount"])
	]
	return matches[0] if len(matches) == 1 else None


def auto_reconcile_exact_matches(bank_account):
	"""Reconcile unreconciled imported transactions that have exactly one exact voucher match.
	Opt-in per Bank Account. Never creates vouchers; a failure on one transaction skips only that one."""
	from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
		_get_linked_payments,
		_reconcile_vouchers,
	)

	matched = 0
	frappe.flags.auto_reconcile_vouchers = True
	try:
		for name in frappe.get_all(
			"Bank Transaction",
			filters={
				"bank_account": bank_account,
				"docstatus": 1,
				"status": "Unreconciled",
				"transaction_id": ["like", "enable-banking%"],
				"unallocated_amount": [">", 0],
			},
			pluck="name",
			order_by="date asc, name asc",
			limit=200,
		):
			frappe.db.savepoint("enable_banking_match")
			try:
				transaction = frappe.db.get_value(
					"Bank Transaction",
					name,
					["reference_number", "currency", "unallocated_amount", "date"],
					as_dict=True,
				)
				# The matching queries filter by posting date; without a range they match nothing.
				vouchers = _get_linked_payments(
					name,
					["payment_entry", "journal_entry", "sales_invoice"],
					from_date=add_days(transaction.date, -MATCH_DAYS_BEFORE),
					to_date=add_days(transaction.date, MATCH_DAYS_AFTER),
				)
				voucher = find_exact_match(transaction, vouchers)
				if not voucher:
					continue
				_reconcile_vouchers(
					name,
					[
						{
							"payment_doctype": voucher["doctype"],
							"payment_name": voucher["name"],
							"amount": voucher.get("paid_amount"),
						}
					],
				)
				matched += 1
			except Exception:
				frappe.db.rollback(save_point="enable_banking_match")
				frappe.logger("enable_banking").warning("Auto-match skipped for %s", name, exc_info=True)
	finally:
		frappe.flags.auto_reconcile_vouchers = False
	return matched


def _max_post_amount():
	settings = frappe.conf.get("enable_banking") or {}
	try:
		return float(settings.get("auto_post_max_amount", DEFAULT_AUTO_POST_MAX))
	except (TypeError, ValueError):
		return DEFAULT_AUTO_POST_MAX


def _postable_transactions(bank_account):
	"""Unreconciled connector transactions small enough to post without a person looking first."""
	limit = _max_post_amount()
	rows = frappe.get_all(
		"Bank Transaction",
		filters={
			"bank_account": bank_account,
			"docstatus": 1,
			"status": "Unreconciled",
			"transaction_id": ["like", "enable-banking%"],
			"unallocated_amount": [">", 0],
		},
		fields=[
			"name",
			"date",
			"company",
			"currency",
			"deposit",
			"withdrawal",
			"unallocated_amount",
			"reference_number",
			"description",
			"matched_transaction_rule",
		],
		order_by="date asc, name asc",
		limit=200,
	)
	return [row for row in rows if flt(row.unallocated_amount) == flt(row.deposit or row.withdrawal) <= limit]


def _same_currency(company, *currencies):
	"""Auto-posting is limited to single-currency entries in the company's own currency."""
	company_currency = frappe.get_cached_value("Company", company, "default_currency")
	return all(currency == company_currency for currency in currencies)


def find_invoice_by_reference(transaction, invoices):
	"""Return the one invoice whose number appears in the bank reference or description, else None."""
	text = f"{transaction.get('reference_number') or ''} {transaction.get('description') or ''}"
	found = [
		invoice
		for invoice in invoices
		if re.search(rf"(?<![\w-]){re.escape(invoice['name'])}(?![\w-])", text, re.IGNORECASE)
	]
	return found[0] if len(found) == 1 else None


def auto_pay_matching_invoices(bank_account):
	"""Opt-in. A deposit that names exactly one open Sales Invoice (or a withdrawal one Purchase Invoice)
	for exactly its outstanding amount becomes a submitted Payment Entry, reconciled to the transaction."""
	from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
		_reconcile_vouchers,
	)
	from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

	bank_gl = frappe.db.get_value("Bank Account", bank_account, "account")
	paid = 0
	for transaction in _postable_transactions(bank_account):
		amount = flt(transaction.deposit or transaction.withdrawal)
		if not _same_currency(transaction.company, transaction.currency):
			continue
		doctype = "Sales Invoice" if flt(transaction.deposit) else "Purchase Invoice"
		invoices = frappe.get_all(
			doctype,
			filters={
				"docstatus": 1,
				"is_return": 0,
				"company": transaction.company,
				"currency": transaction.currency,
				"outstanding_amount": ["between", [amount - 0.005, amount + 0.005]],
			},
			fields=["name"],
			limit=500,
		)
		invoice = find_invoice_by_reference(transaction, invoices)
		if not invoice:
			continue
		frappe.db.savepoint("enable_banking_invoice")
		try:
			payment = get_payment_entry(doctype, invoice["name"], bank_account=bank_gl)
			payment.reference_no = transaction.reference_number or transaction.name
			payment.reference_date = transaction.date
			payment.insert()
			payment.submit()
			_reconcile_vouchers(
				transaction.name,
				json.dumps(
					[{"payment_doctype": "Payment Entry", "payment_name": payment.name, "amount": amount}]
				),
				is_new_voucher=True,
			)
			paid += 1
		except Exception:
			frappe.db.rollback(save_point="enable_banking_invoice")
			frappe.logger("enable_banking").warning(
				"Invoice auto-payment skipped for %s", transaction.name, exc_info=True
			)
	return paid


def auto_post_rule_entries(bank_account):
	"""Post entries for transactions tagged by a Bank Transaction Rule that is marked
	"Post automatically". Handles Single Account Bank Entries and Payment Entries in the company currency;
	multi-line rules and transfers stay manual."""
	from erpnext.accounts.doctype.bank_reconciliation_tool.bank_reconciliation_tool import (
		create_bank_entry_and_reconcile,
		create_payment_entry_and_reconcile,
	)

	bank_gl = frappe.db.get_value("Bank Account", bank_account, "account")
	posted, rules = 0, {}
	for transaction in _postable_transactions(bank_account):
		name = transaction.matched_transaction_rule
		if not name:
			continue
		if name not in rules:
			rules[name] = frappe.get_doc("Bank Transaction Rule", name)
		rule = rules[name]
		if not rule.post_automatically or rule.company != transaction.company:
			continue
		if not rule.account or not _same_currency(
			transaction.company,
			transaction.currency,
			frappe.get_cached_value("Account", bank_gl, "account_currency"),
			frappe.get_cached_value("Account", rule.account, "account_currency"),
		):
			continue
		amount = flt(transaction.deposit or transaction.withdrawal)
		deposit = bool(flt(transaction.deposit))
		frappe.db.savepoint("enable_banking_rule")
		try:
			if rule.classify_as == "Bank Entry" and rule.bank_entry_type == "Single Account":
				party = {"party_type": rule.party_type, "party": rule.party} if rule.party else {}
				create_bank_entry_and_reconcile(
					transaction.name,
					cheque_date=transaction.date,
					posting_date=transaction.date,
					cheque_no=transaction.reference_number or transaction.name,
					entries=[
						{"account": bank_gl, "debit": amount if deposit else 0, "credit": 0 if deposit else amount},
						{
							"account": rule.account,
							"debit": 0 if deposit else amount,
							"credit": amount if deposit else 0,
							**party,
						},
					],
					user_remark=f"Auto-posted by rule {rule.name}",
				)
			elif rule.classify_as == "Payment Entry" and rule.party_type and rule.party:
				currency = transaction.currency
				create_payment_entry_and_reconcile(
					transaction.name,
					{
						"payment_type": "Receive" if deposit else "Pay",
						"company": transaction.company,
						"posting_date": transaction.date,
						"party_type": rule.party_type,
						"party": rule.party,
						"paid_from": rule.account if deposit else bank_gl,
						"paid_to": bank_gl if deposit else rule.account,
						"paid_from_account_currency": currency,
						"paid_to_account_currency": currency,
						"paid_amount": amount,
						"received_amount": amount,
						"source_exchange_rate": 1,
						"target_exchange_rate": 1,
						"reference_no": transaction.reference_number or transaction.name,
						"reference_date": transaction.date,
						"remarks": f"Auto-posted by rule {rule.name}",
					},
				)
			else:
				continue
			posted += 1
		except Exception:
			frappe.db.rollback(save_point="enable_banking_rule")
			frappe.logger("enable_banking").warning("Rule posting skipped for %s", transaction.name, exc_info=True)
	return posted

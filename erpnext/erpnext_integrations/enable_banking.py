"""Read-only Enable Banking sandbox integration for company bank accounts."""

import hashlib
import json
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
from frappe.utils import getdate, now_datetime
from frappe.utils.password import get_decrypted_password, set_encrypted_password

API = "https://api.enablebanking.com"
CALLBACK_PATH = "/banking/enable-banking/callback"
CONNECTION_FIELD = "enable_banking_sandbox_connection"
STATE_PREFIX = "enable_banking_sandbox:"
SANDBOX_HOST = "tilisy-sandbox.enablebanking.com"
RECONNECT_REQUIRED = "Reconnect required"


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
	settings = frappe.conf.get("enable_banking_sandbox") or {}
	if not all(settings.get(field) for field in ("app_id", "private_key_path", "redirect_url")):
		frappe.throw(_("Enable Banking sandbox is not configured for this site."))
	redirect = urlsplit(settings["redirect_url"])
	if (
		redirect.scheme not in {"http", "https"}
		or not redirect.hostname
		or redirect.path != CALLBACK_PATH
		or redirect.query
		or redirect.fragment
	):
		frappe.throw(_("Configure the exact Enable Banking callback URL registered for this site."))
	return settings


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
			frappe.throw(_("Reconnect the mock bank account to renew access."), ReconnectRequired)
		if not 200 <= response.status_code < 300:
			frappe.throw(_("Enable Banking returned HTTP {0}.").format(response.status_code))
		return response.json()
	except (requests.RequestException, ValueError):
		frappe.throw(_("Could not read the Enable Banking response. Try again."))


def _connection(name):
	value = get_decrypted_password("Bank Account", name, CONNECTION_FIELD, raise_exception=False)
	return json.loads(value) if value else None


@frappe.whitelist(methods=["POST"])
def start_consent(bank_account: str):
	account = _bank_account(bank_account)
	settings = _settings()
	state = secrets.token_urlsafe(32)
	valid_until = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
	data = _request(
		settings,
		"POST",
		"/auth",
		json={
			"access": {"valid_until": valid_until},
			"aspsp": {"name": "Mock ASPSP", "country": "IT"},
			"state": state,
			"redirect_url": settings["redirect_url"],
			"psu_type": "personal",
		},
	)
	link = urlsplit(data.get("url") or "")
	if link.scheme != "https" or link.netloc != SANDBOX_HOST:
		frappe.throw(_("Enable Banking did not return a sandbox consent link. Check your application."))
	frappe.cache.set_value(
		STATE_PREFIX + state,
		{
			"account": account.name,
			"user": frappe.session.user,
			"sid": frappe.session.sid,
			"valid_until": valid_until,
		},
		expires_in_sec=600,
	)
	return data["url"]


def complete_consent(state, code, error=None):
	frappe.only_for("System Manager")
	if not state or len(state) > 100:
		frappe.throw(_("Missing or invalid bank consent. Start again from the Bank Account."))
	key = STATE_PREFIX + state
	with frappe.cache.lock(frappe.cache.make_key(key + ":lock"), timeout=30, blocking_timeout=3):
		pending = frappe.cache.get_value(key, use_local_cache=False)
		if not pending or pending["user"] != frappe.session.user or pending["sid"] != frappe.session.sid:
			frappe.throw(_("This bank consent has expired. Start again from the Bank Account."))
		account = _bank_account(pending["account"])
		frappe.cache.delete_value(key)
		if error or not code:
			frappe.throw(_("Bank consent was not completed. Start again from the Bank Account."))
		settings = _settings()
		session = _request(settings, "POST", "/sessions", json={"code": code})
		accounts = session.get("accounts") or []
		if len(accounts) != 1 or not accounts[0].get("uid"):
			frappe.throw(_("Authorize exactly one mock account for this Bank Account."))
		frappe.db.get_value("Bank Account", account.name, "name", for_update=True)
		set_encrypted_password(
			"Bank Account",
			account.name,
			json.dumps(
				{
					"uid": accounts[0]["uid"],
					"app_id": settings["app_id"],
					"valid_until": pending.get("valid_until"),
				}
			),
			CONNECTION_FIELD,
		)
		_set_sync_status(account.name, "Connected")
		# The consent return is a browser GET, so Frappe does not commit it automatically.
		frappe.db.commit()
		return account.name


def _transaction_values(account, row, currency):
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
		"transaction_id": "enable-banking-sandbox:" + identifier,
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
	if not frappe.conf.get("enable_banking_sandbox"):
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
			job_id=f"enable-banking-sandbox:{job_id}",
			deduplicate=True,
			bank_account=name,
		)


def run_scheduled_sync(bank_account: str):
	if not frappe.conf.get("enable_banking_sandbox"):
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
		frappe.logger("enable_banking").warning("Scheduled sandbox sync failed for %s", bank_account)


def _require_connection(name, settings):
	connection = _connection(name)
	if not connection or connection["app_id"] != settings["app_id"]:
		frappe.throw(_("Connect a mock bank account first."), ReconnectRequired)
	if connection.get("valid_until") and datetime.now(timezone.utc) >= datetime.fromisoformat(
		connection["valid_until"]
	):
		frappe.throw(_("Reconnect the mock bank account to renew access."), ReconnectRequired)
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
		["account", "disabled", "is_company_account", "enable_banking_auto_sync", "enable_banking_sync_status"],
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
	params = {}
	result = {"imported": 0, "duplicates": 0, "skipped": 0}
	seen_pages = set()

	for _page in range(25):
		data = _request(settings, "GET", path, params=params)
		for row in data["transactions"]:
			values = _transaction_values(account.name, row, currency)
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
			_set_sync_status(
				account.name,
				"Imported: {imported}. Duplicates: {duplicates}. Skipped: {skipped}.".format(**result),
				success=True,
			)
			return result
		if next_page in seen_pages:
			break
		seen_pages.add(next_page)
		params["continuation_key"] = next_page
	frappe.throw(
		_("The sandbox returned too many transaction pages or repeated a page. No transactions were saved.")
	)

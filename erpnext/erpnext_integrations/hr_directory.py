# Copyright (c) 2026, TiTech Digital and contributors
# For license information, please see license.txt

"""Copy the employee directory (name, role, department) from TiTech HR into this ERP, read-only.

TiTech HR is a separate site with its own database and its own users. It exposes one method that returns only
those three fields for active employees, and only to a dedicated user. This module asks for the list every hour
and keeps a mirror in "HR Directory Entry". Payroll, pay, tax code, bank details and every other personal field
are not requested, so they never reach the ERP.
"""

import frappe
import requests
from frappe import _
from frappe.utils import now_datetime

METHOD = "/api/method/hrms.api.directory.get_employee_directory"
FIELDS = ("name", "employee_name", "designation", "department", "company")
MAX_ROWS = 20000


def _clean(value, limit=140):
	return (str(value).strip()[:limit]) if value not in (None, "") else ""


def fetch_directory(url: str, key: str, secret: str) -> list[dict]:
	response = requests.get(
		url.rstrip("/") + METHOD,
		headers={"Authorization": f"token {key}:{secret}", "Accept": "application/json"},
		timeout=25,
		allow_redirects=False,
	)
	if response.status_code in (401, 403):
		raise ValueError(_("TiTech HR refused the API key or the API secret."))
	if response.status_code != 200:
		raise ValueError(_("TiTech HR answered with error {0}.").format(response.status_code))
	rows = response.json().get("message")
	if not isinstance(rows, list) or len(rows) > MAX_ROWS:
		raise ValueError(_("TiTech HR sent an answer in an unexpected format."))
	out = []
	for row in rows:
		if not isinstance(row, dict) or not row.get("name"):
			continue
		out.append({f: _clean(row.get(f)) for f in FIELDS})
	return out


def apply_directory(rows: list[dict]) -> tuple[int, int, int]:
	"""Make "HR Directory Entry" mirror `rows`. Returns (added, updated, removed)."""
	now = now_datetime()
	existing = {d.name: d for d in frappe.get_all("HR Directory Entry", fields=["name", *FIELDS[1:]])}
	seen, added, updated = set(), 0, 0
	for row in rows:
		hr_id = row["name"]
		seen.add(hr_id)
		values = {f: row[f] for f in FIELDS[1:]}
		if hr_id in existing:
			current = existing[hr_id]
			if any((current.get(f) or "") != values[f] for f in values):
				frappe.db.set_value("HR Directory Entry", hr_id, {**values, "synced_on": now}, update_modified=False)
				updated += 1
		else:
			doc = frappe.get_doc({"doctype": "HR Directory Entry", "hr_employee_id": hr_id, **values, "synced_on": now})
			doc.insert(ignore_permissions=True)
			added += 1
	removed = 0
	for hr_id in set(existing) - seen:
		frappe.delete_doc("HR Directory Entry", hr_id, ignore_permissions=True, force=True)
		removed += 1
	return added, updated, removed


def sync() -> str:
	settings = frappe.get_single("HR Directory Settings")
	try:
		rows = fetch_directory(
			settings.hr_site_url, settings.api_key, settings.get_password("api_secret", raise_exception=False) or ""
		)
		added, updated, removed = apply_directory(rows)
		result = _("{0} employees copied: {1} new, {2} updated, {3} removed.").format(len(rows), added, updated, removed)
		settings.db_set({"last_sync": now_datetime(), "employee_count": len(rows), "last_result": result}, update_modified=False)
		frappe.db.commit()
		return result
	except Exception as e:
		message = _("Copy failed: {0}").format(str(e)[:300])
		settings.db_set({"last_result": message}, update_modified=False)
		frappe.db.commit()
		frappe.log_error(title="HR Directory copy failed")
		raise


@frappe.whitelist()
def sync_now() -> str:
	frappe.only_for("System Manager")
	try:
		return sync()
	except Exception as e:
		frappe.throw(str(e))


def sync_if_enabled():
	"""Hourly job."""
	if frappe.db.get_single_value("HR Directory Settings", "enabled"):
		try:
			sync()
		except Exception:
			pass  # already logged and stored in "Result"

"""Checks that a second ERP warehouse can be paired to the same Stokka account without disturbing the first one.
Pairs a temporary ERP warehouse, checks the first connection's token is unchanged and still accepted, checks the temporary connection
works, pairs it again (a renewal), then removes the temporary connection (in Stokka and in the ERP) and the temporary warehouse.
Env: STOKKA_COMPANY_CODE, STOKKA_EMAIL, STOKKA_PASSWORD, STOKKA_MFA_CODE, SITE_URL (public https address of this ERP), API_URL, STOKKA_SITE (optional).
"""
import os
import re
import sys
from urllib.parse import parse_qs, urlsplit

import frappe
import requests

frappe.init(site=os.environ.get("SITE", "titecherp.localhost"), sites_path=".")
frappe.connect()
frappe.set_user("Administrator")
API = os.environ.get("API_URL", "https://wms.titechdigital.it/api").rstrip("/")
SITE_URL = os.environ.get("SITE_URL", "").rstrip("/")
TEMP_WH = "Second Pairing Test"
results = []


def note(ok, name, detail=""):
	results.append(bool(ok))
	print(("PASS  " if ok else "FAIL  ") + name + (f"  ({detail})" if detail else ""), flush=True)
	return ok


def stop(message):
	print("STOP  " + message)
	sys.exit(2)


if not SITE_URL.startswith("https://"):
	stop("Set SITE_URL to this ERP's public https address.")
need = ["STOKKA_COMPANY_CODE", "STOKKA_EMAIL", "STOKKA_PASSWORD"]
if any(not os.environ.get(k) for k in need):
	stop("Set " + ", ".join(need))
http = requests.Session()
r = http.post(API + "/auth/login", json={"tenant": os.environ["STOKKA_COMPANY_CODE"], "email": os.environ["STOKKA_EMAIL"], "password": os.environ["STOKKA_PASSWORD"]}, timeout=30)
if r.status_code != 200:
	stop(f"Stokka sign-in refused (HTTP {r.status_code}).")
if r.json().get("mfaRequired"):
	code = os.environ.get("STOKKA_MFA_CODE", "").strip()
	if not (code.isdigit() and len(code) == 6):
		stop("Set STOKKA_MFA_CODE to the current 6-digit code and run again right away.")
	if http.post(API + "/auth/mfa/verify", json={"code": code}, timeout=30).status_code != 200:
		stop("The authenticator code was refused. Get a fresh one.")
sites = http.get(API + "/sites", timeout=30).json().get("sites", [])
wanted = os.environ.get("STOKKA_SITE")
site = next((x for x in sites if x["name"] == wanted), None) if wanted else (sites[0] if sites else None)
if not site:
	stop("No Stokka warehouse for this account.")

from erpnext.erpnext_integrations import stokka as S

first = frappe.db.get_value("Stokka Connection", {"enabled": 1, "pairing_label": ["in", ["", None]]}, "name") or frappe.db.get_value("Stokka Connection", {"enabled": 1}, "name")
if not first:
	stop("No enabled Stokka Connection to protect.")
c1 = frappe.get_doc("Stokka Connection", first)
company = c1.company
temp_conn = None
wh2 = None


def pair(warehouse):
	"""One pairing round trip, exactly as the browser does it. Returns the (new or renewed) connection name."""
	start = S.start_pairing(API, company, warehouse, SITE_URL)
	q = parse_qs(urlsplit(start["url"]).query)
	label = re.sub(r"[^\w .\-/&()]", "", (q.get("label") or [""])[0])[:60]
	host = urlsplit(SITE_URL).netloc
	ap = http.post(API + "/integrations/titecherp/pairings", json={"siteId": site["id"], "erpName": f"{host} ({label})" if label else host,
		"returnUrl": q["return"][0], "callbackUrl": q["callback"][0], "state": q["state"][0]}, timeout=30)
	if ap.status_code != 201:
		stop(f"Stokka did not approve the pairing (HTTP {ap.status_code} {ap.text[:150]}).")
	back = parse_qs(urlsplit(ap.json()["redirectUrl"]).query)
	S.finish_pairing(code=back["code"][0], state=back["state"][0])
	frappe.db.commit()
	frappe.local.response.pop("type", None)
	frappe.local.response.pop("location", None)
	return frappe.db.get_value("Stokka Connection", {"warehouse": warehouse}, "name")


def accepted(conn_name):
	"""Does Stokka still accept this connection's token? (the catalogue sync is the cheapest call that needs it)"""
	try:
		S._sync_catalog(frappe.get_doc("Stokka Connection", conn_name))
		frappe.db.commit()
		return True, ""
	except Exception as e:
		frappe.db.rollback()
		return False, str(e)[:140]


try:
	print(f"First connection {first[:8]} on {c1.warehouse}\n")
	token_before = c1.get_password("token")
	ok, why = accepted(first)
	note(ok, "The first connection is accepted before the test", why)

	if not frappe.db.exists("Warehouse", {"warehouse_name": TEMP_WH, "company": company}):
		frappe.get_doc({"doctype": "Warehouse", "warehouse_name": TEMP_WH, "company": company}).insert()
		frappe.db.commit()
	wh2 = frappe.db.get_value("Warehouse", {"warehouse_name": TEMP_WH, "company": company}, "name")
	for stale in frappe.get_all("Stokka Connection", filters={"warehouse": wh2}, pluck="name"):  # leftovers of an aborted run
		frappe.delete_doc("Stokka Connection", stale, force=True)
	frappe.db.commit()

	temp_conn = pair(wh2)
	note(temp_conn and temp_conn != first, "The second warehouse got its own connection", f"{(temp_conn or '')[:8]} vs {first[:8]}")
	c2 = frappe.get_doc("Stokka Connection", temp_conn)
	note(c2.enabled and c2.warehouse == wh2 and (c2.pairing_label or "") == wh2, "It is enabled, on the second warehouse, and named after it", f"label {c2.pairing_label}")
	c1.reload()
	note(c1.get_password("token") == token_before, "The first connection's token was not replaced")
	ok, why = accepted(first)
	note(ok, "Stokka still accepts the first connection", why)
	ok, why = accepted(temp_conn)
	note(ok, "Stokka accepts the second connection", why)
	listed = http.get(API + "/integrations/titecherp/connections", timeout=30).json()
	rows = listed.get("connections", listed) if isinstance(listed, dict) else listed
	ids = {str(x.get("id")) for x in rows if isinstance(x, dict)}
	sid = lambda n: frappe.db.get_value("Stokka Connection", n, "connection_id") or n  # the id Stokka knows the connection by
	note({sid(first), sid(temp_conn)} <= ids, "Stokka lists both connections", f"{len(ids)} listed")

	again = pair(wh2)
	note(again == temp_conn, "Pairing the second warehouse again renews the same connection", (again or "")[:8])
	c1.reload()
	note(c1.get_password("token") == token_before, "The first connection's token is still untouched after the renewal")
	ok, why = accepted(first)
	note(ok, "Stokka still accepts the first connection after the renewal", why)
	ok, why = accepted(temp_conn)
	note(ok, "Stokka accepts the renewed second connection", why)
finally:
	frappe.db.rollback()
	if temp_conn:
		d = http.delete(f"{API}/integrations/titecherp/connections/{frappe.db.get_value('Stokka Connection', temp_conn, 'connection_id') or temp_conn}", timeout=30)
		print(f"\nRemoved the temporary connection in Stokka (HTTP {d.status_code}).")
		try:
			frappe.delete_doc("Stokka Connection", temp_conn, force=True)
			frappe.db.commit()
			print("Removed the temporary connection in the ERP.")
		except Exception as e:
			frappe.db.rollback()
			print("  could not remove it in the ERP:", str(e)[:120])
	if wh2:
		try:
			frappe.delete_doc("Warehouse", wh2, force=True)
			frappe.db.commit()
			print("Removed the temporary warehouse.")
		except Exception as e:
			frappe.db.rollback()
			print("  could not remove the temporary warehouse:", str(e)[:120])
	ok, why = accepted(first)
	print("The first connection is still accepted at the end:", "yes" if ok else "NO " + why)
	frappe.destroy()

print(f"\nRESULT: {sum(results)}/{len(results)} checks passed" + ("  -  ALL PASSED" if results and all(results) else ""))
sys.exit(0 if results and all(results) else 1)

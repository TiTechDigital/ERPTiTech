"""Read-only: list every Stokka Connection and test its token against Stokka. Never prints a token or secret.
Changes nothing. env: SITE
"""
import os

import frappe
import requests

frappe.init(site=os.environ.get("SITE", "titecherp.localhost"), sites_path=".")
frappe.connect()
frappe.set_user("Administrator")
rows = frappe.get_all("Stokka Connection", fields=["name", "enabled", "company", "warehouse", "api_url", "auto_send", "last_sync", "last_error", "modified"], order_by="modified desc")
if not rows:
	print("No Stokka Connection exists.")
for r in rows:
	d = frappe.get_doc("Stokka Connection", r.name)
	token = d.get_password("token", raise_exception=False)
	secret = bool(d.get_password("webhook_secret", raise_exception=False))
	print(f"\nConnection {r.name}\n  enabled={r.enabled} warehouse={r.warehouse} api={r.api_url}\n  token_saved={bool(token)} signing_secret_saved={secret} items={len(d.stock_items)}\n  modified={r.modified} last_sync={r.last_sync}\n  last_error={r.last_error}")
	if token and r.api_url:
		try:
			x = requests.post(r.api_url.rstrip("/") + "/integrations/titecherp/catalog", json={"items": []}, headers={"Authorization": f"Bearer {token}", "X-TiTechERP-Connection": r.name}, timeout=20)
			print(f"  Stokka answers an empty catalog sync with HTTP {x.status_code}  ({'TOKEN REJECTED: pair again' if x.status_code in (401, 403) else 'token accepted' + (' (400 is expected: the test list is empty on purpose)' if x.status_code == 400 else '') if x.status_code < 500 else 'Stokka error ' + x.text[:80]})")
		except Exception as e:
			print("  could not reach Stokka:", str(e)[:120])
frappe.destroy()

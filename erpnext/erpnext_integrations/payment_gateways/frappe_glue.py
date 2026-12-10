"""Colla Frappe per Stripe / PayPal / SumUp e per l'abbinamento bancario.

NON ESEGUITO in un sito Frappe (qui non c'e' Frappe) e mai provato con i servizi reali: la logica e' in
webhooks/events/settlement/bank_matcher ed e' coperta da test. Prima dell'uso: provare in modalita' di prova
dei tre servizi e controllare i conti contabili.

Configurazione (site_config.json), segreti compresi, mai nel database:
  "titech_gateways": {
    "stripe": {"webhook_secret": "whsec_...", "company": "...", "clearing_account": "...", "fees_account": "...", "bank_account": "..."},
    "paypal": {"webhook_id": "...", "client_id": "...", "client_secret": "...", "sandbox": 0, <stessi conti>},
    "sumup":  {"api_key": "...", "merchant_code": "...", <stessi conti>}
  }
"""
import json

import frappe
from frappe import _
from frappe.utils import flt

from erpnext.erpnext_integrations.payment_gateways import bank_matcher, events, settlement, webhooks


def _cfg(gateway):
	cfg = (frappe.conf.get("titech_gateways") or {}).get(gateway)
	if not cfg or not cfg.get("company"):
		frappe.throw(_("Payment gateway {0} is not configured").format(gateway), frappe.PermissionError)
	return cfg


def _verify(gateway, body, cfg):
	h = frappe.request.headers
	try:
		if gateway == "stripe":
			webhooks.verify_stripe(body, h.get("Stripe-Signature"), cfg.get("webhook_secret", ""))
			return events.stripe(json.loads(body))
		if gateway == "paypal":
			import requests

			url = h.get("PAYPAL-CERT-URL", "")
			webhooks.check_paypal_cert_url(url)
			cert = requests.get(url, timeout=10, allow_redirects=False)
			cert.raise_for_status()
			from cryptography import x509
			from cryptography.hazmat.primitives import serialization

			pem = x509.load_pem_x509_certificate(cert.content).public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
			webhooks.verify_paypal(body, dict(h), cfg.get("webhook_id", ""), pem)
			return events.paypal(json.loads(body))
		if gateway == "sumup":
			import requests

			def fetch(cid):
				r = requests.get(f"https://api.sumup.com/v0.1/checkouts/{cid}", headers={"Authorization": f"Bearer {cfg['api_key']}"}, timeout=10, allow_redirects=False)
				r.raise_for_status()
				return r.json()

			return events.sumup_checkout(webhooks.sumup_confirm(json.loads(body), fetch, cfg.get("merchant_code", "")))
	except (webhooks.SignatureError, events.EventError, ValueError) as e:
		frappe.throw(_("Rejected webhook: {0}").format(e), frappe.PermissionError)
	frappe.throw(_("Unknown gateway"), frappe.DoesNotExistError)


@frappe.whitelist(allow_guest=True, methods=["POST"])
def gateway_webhook(gateway: str):
	if gateway not in ("stripe", "paypal", "sumup"):
		frappe.throw(_("Unknown gateway"), frappe.DoesNotExistError)
	cfg = _cfg(gateway)
	body = frappe.request.get_data()
	if len(body) > 1_000_000:
		frappe.throw(_("Payload too large"))
	tx = _verify(gateway, body, cfg)
	if tx is None or tx.kind != "payment" or tx.status != "succeeded":
		return {"status": "ignored"}
	return book_payment(tx, cfg)


def book_payment(tx, cfg):
	"""Incasso riuscito -> Payment Entry sul conto d'appoggio del gateway, sulla fattura citata. Una sola volta."""
	ref_no = f"{tx.gateway}:{tx.id}"
	if frappe.db.exists("Payment Entry", {"reference_no": ref_no, "docstatus": ("<", 2)}):
		return {"status": "duplicate"}
	invoice = frappe.db.get_value("Sales Invoice", {"name": tx.reference, "docstatus": 1, "company": cfg["company"]}, ["name", "outstanding_amount", "currency"], as_dict=True) if tx.reference else None
	if not invoice or invoice.currency != tx.currency or flt(invoice.outstanding_amount) < float(tx.gross):
		frappe.log_error(title="Gateway payment not booked", message=f"{ref_no} reference={tx.reference!r}: nessuna fattura aperta corrispondente")
		return {"status": "unmatched"}
	from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

	pe = get_payment_entry("Sales Invoice", invoice.name, party_amount=float(tx.gross), bank_account=None)
	pe.paid_to = cfg["clearing_account"]
	pe.reference_no, pe.reference_date = ref_no, (tx.created or "")[:10] or frappe.utils.nowdate()
	pe.flags.ignore_permissions = True
	pe.insert()
	pe.submit()
	return {"status": "booked", "payment_entry": pe.name}


@frappe.whitelist()
def book_payout(gateway: str, amount: float, arrival_date: str, transactions: str, reserve: float = 0):
	"""Registra l'accredito: scrittura Dare banca + commissioni / Avere conto d'appoggio. `transactions` e' una lista
	JSON di {id, gross, fee, currency}. Si ferma se i numeri non quadrano."""
	frappe.only_for(("Accounts Manager", "System Manager"))
	cfg = _cfg(gateway)
	txs = [events.GatewayTx(gateway, t["id"], "payment" if flt(t["gross"]) >= 0 else "refund", "succeeded", settlement.q(t["gross"]), t["currency"], settlement.q(t.get("fee", 0))) for t in json.loads(transactions)]
	plan = settlement.journal_plan(amount, txs, {"bank": cfg["bank_account"], "clearing": cfg["clearing_account"], "fees": cfg["fees_account"], "reserve": cfg.get("reserve_account", cfg["fees_account"])}, reserve)
	ref = f"{gateway}-payout:{arrival_date}:{settlement.q(amount)}"
	if frappe.db.exists("Journal Entry", {"cheque_no": ref, "docstatus": ("<", 2)}):
		return {"status": "duplicate"}
	je = frappe.get_doc({"doctype": "Journal Entry", "voucher_type": "Bank Entry", "company": cfg["company"], "posting_date": arrival_date, "cheque_no": ref, "cheque_date": arrival_date,
		"accounts": [{"account": a, "debit_in_account_currency": float(d), "credit_in_account_currency": float(c)} for a, d, c in plan]})
	je.insert(ignore_permissions=True)
	je.submit()
	return {"status": "booked", "journal_entry": je.name}


@frappe.whitelist()
def suggest_bank_matches(bank_account: str, limit: int = 200):
	"""Proposte di abbinamento per i movimenti non riconciliati. Non scrive nulla."""
	frappe.has_permission("Bank Transaction", "read", throw=True)
	company = frappe.db.get_value("Bank Account", bank_account, "company")
	txs = frappe.get_all("Bank Transaction", filters={"bank_account": bank_account, "docstatus": 1, "status": "Unreconciled"},
		fields=["name", "date", "deposit", "withdrawal", "description", "reference_number", "bank_party_name", "bank_party_iban", "currency", "unallocated_amount"], limit=int(limit), order_by="date")
	invoices = []
	for dt, party_f, name_f, extra in (("Sales Invoice", "customer", "customer_name", "po_no as bill_no"), ("Purchase Invoice", "supplier", "supplier_name", "bill_no")):
		for r in frappe.get_all(dt, filters={"docstatus": 1, "company": company, "outstanding_amount": [">", 0]}, fields=["name", f"{party_f} as party", f"{name_f} as party_name", "outstanding_amount as outstanding", "due_date", "currency", extra]):
			r["doctype"] = dt
			invoices.append(r)
	out = []
	for name, m in bank_matcher.match_all(txs, invoices):
		if m:
			out.append({"bank_transaction": name, "allocations": [[n, str(a)] for n, a in m.allocations], "confidence": str(m.confidence), "auto": m.auto, "partial": m.partial, "reasons": m.reasons})
	return out

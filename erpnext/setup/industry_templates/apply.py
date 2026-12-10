"""Applica un modello di settore a un'azienda: crea i record mancanti e imposta le preferenze ancora predefinite.

NON ESEGUITO in un sito Frappe (qui non c'e' Frappe). La logica (validazione, ordine, idempotenza, impostazioni)
e' in engine.py ed e' coperta da test; l'inserimento reale va provato su un sito di prova prima dell'uso.
Non cancella e non modifica mai record esistenti: se un nome c'e' gia', lo salta.
"""
import frappe
from frappe import _

from erpnext.setup.industry_templates import engine

ROOTS = {"Item Group": "All Item Groups", "Customer Group": "All Customer Groups", "Supplier Group": "All Supplier Groups", "Territory": "All Territories"}


def _doc_name(doctype, name, abbr):
	return f"{name} - {abbr}" if doctype == "Warehouse" else name


def apply_template(template_id: str, company: str, language: str | None = None, fresh: bool = False) -> dict:
	"""Ritorna {'created': [...], 'skipped': [...], 'failed': [(doctype, nome, errore)], 'settings': [...]}."""
	template = engine.load(template_id)
	errors = engine.validate(template)
	if errors:  # un modello rotto non si applica
		frappe.throw(_("Industry template {0} is invalid: {1}").format(template_id, "; ".join(errors[:3])))
	lang = engine.pick_language(language or frappe.local.lang)
	abbr, currency = frappe.db.get_value("Company", company, ["abbr", "default_currency"])
	root_wh = frappe.db.get_value("Warehouse", {"company": company, "is_group": 1, "parent_warehouse": ["is", "not set"]}, "name")
	result = {"created": [], "skipped": [], "failed": [], "settings": []}
	todo = engine.plan(template, lang, lambda dt, n: bool(frappe.db.exists(dt, _doc_name(dt, n, abbr))))
	for action, dt, name, rec in todo:
		if action == "skip":
			result["skipped"].append((dt, name))
			continue
		values = dict(rec["fields"], doctype=dt)
		if dt in ROOTS and engine.TREE_PARENT[dt] not in values:
			values[engine.TREE_PARENT[dt]] = ROOTS[dt]
		if dt == "Warehouse":
			values["company"] = company
			values.setdefault("parent_warehouse", root_wh)
		if dt == "Price List":
			values["currency"] = currency
		meta = frappe.get_meta(dt)
		for fname, value in (rec.get("italy") or {}).items():
			if meta.has_field(fname):  # campo personalizzato dei siti italiani: altrove non esiste
				values[fname] = value
		if dt == "Operation":
			values["__newname"] = name
		for table, rows in rec["children"].items():
			values[table] = rows
		savepoint = "industry_template_row"
		frappe.db.savepoint(savepoint)
		try:
			frappe.get_doc(values).insert(ignore_permissions=True)
			result["created"].append((dt, name))
		except Exception as e:  # un record sbagliato non ferma gli altri
			frappe.db.rollback(save_point=savepoint)
			result["failed"].append((dt, name, str(e)[:200]))
	changes = engine.plan_settings(
		template, lang,
		current=lambda dt, f: frappe.db.get_single_value(dt, f),
		defaults=lambda dt, f: engine.meta(dt)["fields"][f].get("default"),
		fresh=fresh,
	)
	for dt, field, value in changes:
		frappe.db.set_single_value(dt, field, value)
		result["settings"].append((dt, field, value))
	frappe.defaults.set_global_default("titech_industry_template", template_id)
	return result


@frappe.whitelist()
def apply(template_id: str, company: str):
	frappe.only_for(("System Manager", "Accounts Manager"))
	frappe.has_permission("Company", "read", company, throw=True)
	return apply_template(template_id, company)


@frappe.whitelist()
def list_templates(language: str | None = None):
	lang = engine.pick_language(language or frappe.local.lang)
	return [
		{"id": t, "title": engine.tr(engine.load(t)["title"], lang), "description": engine.tr(engine.load(t)["description"], lang)}
		for t in engine.available()
	]


def setup_wizard_stage(args):  # nosemgrep
	"""Passo del wizard: sceglie il modello dall'attivita' indicata e lo applica. Non deve mai far fallire il wizard."""
	try:
		template_id = engine.template_for_industry((args or {}).get("persona_industry")) or (args or {}).get("industry_template")
		if not template_id or template_id not in engine.available():
			return
		apply_template(template_id, args.get("company_name"), args.get("language"), fresh=True)
	except Exception:
		frappe.log_error(title="Industry template could not be applied")

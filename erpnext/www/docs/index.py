import frappe

from erpnext import titecherp_docs as docs


def get_context(context):
	context.no_cache = 1
	lang = docs.pick_lang(frappe.form_dict.get("lang"), getattr(frappe.local, "lang", None))
	context.lang = lang
	context.areas = docs.grouped(lang)
	context.is_it = lang == "it"
	context.title = "Documentazione TiTechERP" if lang == "it" else "TiTechERP documentation"
	context.other_lang = "en" if lang == "it" else "it"
	context.suffix = "?lang=" + lang if frappe.form_dict.get("lang") else ""

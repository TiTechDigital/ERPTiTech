import frappe
from frappe.utils import md_to_html

from erpnext import titecherp_docs as docs


def get_context(context):
	context.no_cache = 1
	page = docs.get_page(frappe.form_dict.get("slug") or "")
	if not page:
		raise frappe.DoesNotExistError
	lang = docs.pick_lang(frappe.form_dict.get("lang"), getattr(frappe.local, "lang", None))
	prev_page, next_page = docs.neighbours(page["slug"])
	context.lang = lang
	context.is_it = lang == "it"
	context.other_lang = "en" if lang == "it" else "it"
	context.page = page
	context.title = page["title"][lang]
	context.body_html = md_to_html(page["body"].get(lang) or page["body"].get(docs.DEFAULT_LANG, ""))
	context.areas = docs.grouped(lang)
	context.prev_page = prev_page
	context.next_page = next_page
	context.suffix = "?lang=" + lang if frappe.form_dict.get("lang") else ""

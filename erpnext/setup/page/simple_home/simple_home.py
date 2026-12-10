# Copyright (c) 2026, TiTech Digital and Contributors
# License: GNU General Public License v3. See license.txt
"""Modalita' semplice: una schermata con poche azioni grandi, sopra al sistema completo (che resta intatto).

La pagina non toglie nulla: ogni scorciatoia apre le stesse schermate di sempre, e solo se la persona ha il
permesso. I numeri in alto vengono dal pannello "Business Answers" se la persona puo' vederlo.
"""

import frappe

# (gruppo, [(etichetta, tipo di rotta, DocType/pagina/report, permesso richiesto)])
# tipi: "new" = nuovo documento, "list" = elenco, "report" = rapporto, "page" = pagina
SHORTCUTS = (
	("Sell", (
		("New sales invoice", "new", "Sales Invoice"),
		("New quotation", "new", "Quotation"),
		("Customers", "list", "Customer"),
	)),
	("Buy", (
		("New purchase invoice", "new", "Purchase Invoice"),
		("Suppliers", "list", "Supplier"),
	)),
	("Money", (
		("Record a payment or receipt", "new", "Payment Entry"),
		("What I owe, what's late, what's selling", "page", "business-answers"),
	)),
	("Stock", (
		("Items", "list", "Item"),
		("Stock levels", "report", "Stock Balance"),
	)),
)


@frappe.whitelist()
def get_shortcuts():
	"""Scorciatoie che questa persona puo' davvero usare (le altre non si mostrano)."""
	out = []
	for group, items in SHORTCUTS:
		rows = []
		for label, kind, target in items:
			if kind == "page":
				if not frappe.db.exists("Page", target) or not _can_open_page(target):
					continue
			elif kind == "report":
				if not frappe.db.exists("Report", target) or not frappe.has_permission("Report", "read", target):
					continue
			elif not frappe.has_permission(target, "create" if kind == "new" else "read"):
				continue
			rows.append({"label": label, "kind": kind, "target": target})
		if rows:
			out.append({"group": group, "items": rows})
	return out


def _can_open_page(page):
	roles = {r.role for r in frappe.get_doc("Page", page).roles}
	return not roles or bool(roles & set(frappe.get_roles()))

# Copyright (c) 2026, TiTech Digital and Contributors
# License: GNU General Public License v3. See license.txt
"""Documentazione di TiTechERP, scritta da noi (italiano e inglese).

Ogni pagina e' un file in ``pages/`` con una testata e le due lingue::

    ---
    slug: users-and-permissions
    area: start
    order: 2
    title_it: Utenti e permessi
    title_en: Users and permissions
    summary_it: Una riga.
    summary_en: One line.
    old: adding-users, change-password
    ---
    === it
    testo in markdown
    === en
    text in markdown

``old`` elenca le vecchie pagine della documentazione di ERPNext che questa pagina sostituisce: serve a
puntare i pulsanti di aiuto della scheda ai nostri testi (vedi ``help_links.js``).
Il modulo non dipende da Frappe, cosi' si prova da solo.
"""

import re
from functools import lru_cache
from pathlib import Path

PAGES_DIR = Path(__file__).parent / "pages"
LANGS = ("it", "en")
DEFAULT_LANG = "en"

AREAS = (
	("start", {"it": "Per cominciare", "en": "Getting started"}),
	("sales", {"it": "Vendite", "en": "Sales"}),
	("buying", {"it": "Acquisti", "en": "Purchasing"}),
	("stock", {"it": "Magazzino", "en": "Stock"}),
	("manufacturing", {"it": "Produzione", "en": "Manufacturing"}),
	("accounting", {"it": "Contabilità", "en": "Accounting"}),
	("italy", {"it": "Italia", "en": "Italy"}),
	("customize", {"it": "Personalizzare", "en": "Customizing"}),
	("integrations", {"it": "Collegamenti", "en": "Integrations"}),
)
AREA_IDS = tuple(a for a, _ in AREAS)


def pick_lang(requested=None, user_lang=None):
	"""Lingua della pagina: quella chiesta nell'indirizzo, altrimenti quella dell'utente, altrimenti inglese."""
	for value in (requested, user_lang):
		code = (value or "").lower().replace("_", "-").split("-")[0]
		if code in LANGS:
			return code
	return DEFAULT_LANG


def _split_head(text):
	m = re.match(r"\A---\n(.*?)\n---\n(.*)\Z", text, re.S)
	if not m:
		raise ValueError("missing front matter")
	meta = {}
	for line in m.group(1).splitlines():
		if line.strip():
			key, _, value = line.partition(":")
			meta[key.strip()] = value.strip()
	return meta, m.group(2)


def _split_langs(body):
	parts = re.split(r"^=== (\w+)\s*$", body, flags=re.M)
	# parts = [prima, lingua, testo, lingua, testo, ...]
	return {parts[i]: parts[i + 1].strip() for i in range(1, len(parts) - 1, 2)}


@lru_cache(maxsize=1)
def load_pages():
	pages = []
	for path in sorted(PAGES_DIR.glob("*.md")):
		meta, body = _split_head(path.read_text(encoding="utf-8"))
		texts = _split_langs(body)
		page = {
			"slug": meta["slug"],
			"area": meta["area"],
			"order": int(meta.get("order", 50)),
			"old": [s.strip() for s in meta.get("old", "").split(",") if s.strip()],
			"title": {l: meta.get(f"title_{l}", "") for l in LANGS},
			"summary": {l: meta.get(f"summary_{l}", "") for l in LANGS},
			"body": texts,
			"file": path.name,
		}
		pages.append(page)
	pages.sort(
		key=lambda p: (AREA_IDS.index(p["area"]) if p["area"] in AREA_IDS else 99, p["order"], p["slug"])
	)
	return tuple(pages)


def get_page(slug):
	for page in load_pages():
		if page["slug"] == slug:
			return page
	return None


def grouped(lang):
	"""[(id area, nome area, [pagine])] solo per le aree che hanno pagine."""
	out = []
	for area, names in AREAS:
		rows = [p for p in load_pages() if p["area"] == area]
		if rows:
			out.append((area, names[lang], rows))
	return out


def neighbours(slug):
	pages = load_pages()
	for i, page in enumerate(pages):
		if page["slug"] == slug:
			return (pages[i - 1] if i else None, pages[i + 1] if i + 1 < len(pages) else None)
	return (None, None)


def old_slug_map():
	"""vecchia pagina di ERPNext -> pagina nostra."""
	return {old: page["slug"] for page in load_pages() for old in page["old"]}

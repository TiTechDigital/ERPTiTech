# Copyright (c) 2026, TiTech Digital and Contributors
# License: GNU General Public License v3. See license.txt

import re
import unittest
from pathlib import Path

from erpnext import titecherp_docs as docs

HELP_LINKS = Path(__file__).parent.parent / "public" / "js" / "help_links.js"


class TestDocs(unittest.TestCase):
	def test_pages_load_and_are_complete(self):
		pages = docs.load_pages()
		self.assertGreaterEqual(len(pages), 30)
		slugs = [p["slug"] for p in pages]
		self.assertEqual(len(slugs), len(set(slugs)), "duplicate slug")
		for p in pages:
			self.assertEqual(p["file"], p["slug"] + ".md")
			self.assertIn(p["area"], docs.AREA_IDS, p["slug"])
			for lang in docs.LANGS:
				self.assertTrue(p["title"][lang], f"{p['slug']}: title {lang}")
				self.assertTrue(p["summary"][lang], f"{p['slug']}: summary {lang}")
				self.assertGreater(len(p["body"].get(lang, "")), 200, f"{p['slug']}: body {lang}")

	def test_internal_links_point_to_real_pages(self):
		slugs = {p["slug"] for p in docs.load_pages()}
		for p in docs.load_pages():
			for lang in docs.LANGS:
				for target in re.findall(r"\]\(/docs/([\w-]+)\)", p["body"][lang]):
					self.assertIn(target, slugs, f"{p['slug']} ({lang}) links to missing {target}")

	def test_both_languages_have_the_same_structure(self):
		for p in docs.load_pages():
			it, en = p["body"]["it"], p["body"]["en"]
			self.assertEqual(it.count("\n## "), en.count("\n## "), f"{p['slug']}: sections differ")
			self.assertEqual(
				re.findall(r"\]\(/docs/([\w-]+)\)", it), re.findall(r"\]\(/docs/([\w-]+)\)", en), p["slug"]
			)

	def test_every_old_erpnext_page_in_the_help_menu_has_one_of_our_pages(self):
		old = set(re.findall(r'docsUrl \+ "user/manual/en/([\w_-]+)"', HELP_LINKS.read_text()))
		if not old:  # the help links already point to our pages
			return
		missing = old - set(docs.old_slug_map())
		self.assertFalse(missing, f"no page replaces: {sorted(missing)}")

	def test_language_choice(self):
		self.assertEqual(docs.pick_lang("it", "en"), "it")
		self.assertEqual(docs.pick_lang(None, "it_IT"), "it")
		self.assertEqual(docs.pick_lang(None, "it-IT"), "it")
		self.assertEqual(docs.pick_lang("xx", "de"), "en")
		self.assertEqual(docs.pick_lang(None, None), "en")

	def test_neighbours_walk_the_whole_list(self):
		pages = docs.load_pages()
		self.assertIsNone(docs.neighbours(pages[0]["slug"])[0])
		self.assertIsNone(docs.neighbours(pages[-1]["slug"])[1])
		self.assertEqual(docs.neighbours(pages[1]["slug"])[0]["slug"], pages[0]["slug"])

	def test_help_menus_use_our_own_docs_only(self):
		text = HELP_LINKS.read_text()
		self.assertNotIn("docs.erpnext.com", text)
		slugs = {p["slug"] for p in docs.load_pages()}
		targets = set(re.findall(r'docsUrl \+ "([\w-]+)"', text))
		self.assertTrue(targets)
		self.assertFalse(targets - slugs, f"help link to a missing guide: {sorted(targets - slugs)}")

# Copyright (c) 2026, TiTech Digital and Contributors
# License: GNU General Public License v3. See license.txt

import re
import unittest
from pathlib import Path

from erpnext.setup.page.simple_home.simple_home import SHORTCUTS

KINDS = {"new", "list", "report", "page", "url"}


class TestSimpleHomeShortcuts(unittest.TestCase):
	def test_every_shortcut_has_a_known_kind_and_an_icon(self):
		icons = set(
			re.findall(r"^\t\t\"?([\w-]+)\"?:", (Path(__file__).parent / "simple_home.js").read_text(), re.M)
		)
		self.assertTrue(icons)
		for group, items in SHORTCUTS:
			self.assertTrue(group)
			for label, kind, target, icon in items:
				self.assertIn(kind, KINDS, label)
				self.assertTrue(target, label)
				self.assertIn(icon, icons, f"{label}: icon {icon} is not drawn in simple_home.js")

	def test_url_shortcuts_stay_inside_the_site(self):
		for _group, items in SHORTCUTS:
			for _label, kind, target, _icon in items:
				if kind == "url":
					self.assertTrue(target.startswith("/") and not target.startswith("//"), target)

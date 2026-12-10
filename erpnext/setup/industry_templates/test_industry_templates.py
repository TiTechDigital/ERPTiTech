"""Test standalone dei modelli di settore (senza Frappe): validano ogni modello contro i DocType del repository."""
import copy
import json
import unittest

try:
	from erpnext.setup.industry_templates import engine
except ImportError:  # esecuzione standalone senza Frappe
	import engine

EXPECTED = {"wholesale", "retail", "manufacturing", "services", "contractor", "food", "ecommerce"}


class TestShipped(unittest.TestCase):
	def test_all_expected_templates_exist(self):
		self.assertEqual(set(engine.available()), EXPECTED)

	def test_every_template_is_valid_in_both_languages(self):
		for t in engine.available():
			with self.subTest(t):
				self.assertEqual(engine.validate(engine.load(t)), [])

	def test_ids_match_file_names_and_versions(self):
		for t in engine.available():
			tpl = engine.load(t)
			self.assertEqual(tpl["id"], t)
			self.assertIsInstance(tpl["version"], int)

	def test_italian_and_english_have_same_shape(self):
		for t in engine.available():
			tpl = engine.load(t)
			it, en = engine.ordered_records(tpl, "it"), engine.ordered_records(tpl, "en")
			self.assertEqual([(r["doctype"], len(r["children"])) for r in it], [(r["doctype"], len(r["children"])) for r in en], t)
			self.assertNotEqual(engine.tr(tpl["title"], "it"), engine.tr(tpl["title"], "en"))

	def test_no_template_is_empty(self):
		for t in engine.available():
			tpl = engine.load(t)
			dts = {r["doctype"] for r in tpl["records"]}
			needed = ("Item Group", "Mode of Payment") if t == "services" else ("Item Group", "Warehouse", "Mode of Payment")
			for n in needed:  # i servizi non hanno magazzino: per scelta
				self.assertIn(n, dts, f"{t}: manca {n}")

	def test_payment_templates_sum_to_100(self):
		found = 0
		for t in engine.available():
			for r in engine.load(t)["records"]:
				if r["doctype"] == "Payment Terms Template":
					found += 1
					self.assertAlmostEqual(sum(x["invoice_portion"] for x in r["children"]["terms"]), 100, places=6)
		self.assertGreater(found, 10)

	def test_payment_template_rows_reference_defined_terms(self):
		for t in engine.available():
			tpl = engine.load(t)
			terms = {engine.tr(r["fields"]["payment_term_name"], "it") for r in tpl["records"] if r["doctype"] == "Payment Term"}
			for r in tpl["records"]:
				if r["doctype"] == "Payment Terms Template":
					for row in r["children"]["terms"]:
						self.assertIn(engine.tr(row["payment_term"], "it"), terms, t)

	def test_wizard_industries_map_to_existing_templates(self):
		for ind, tid in engine.WIZARD_INDUSTRY.items():
			self.assertIn(tid, engine.available(), ind)
		self.assertIsNone(engine.template_for_industry("Other"))
		self.assertIsNone(engine.template_for_industry(None))
		# ogni attivita' del wizard o ha un modello o e' esplicitamente senza
		import re
		with open(engine.os.path.join(engine.APP_ROOT, "public", "js", "setup_wizard.js"), encoding="utf-8") as fh:
			src = fh.read()
		options = re.search(r'fieldname: "persona_industry".*?options: \[(.*?)\]\.join', src, re.S).group(1)
		offered = set(re.findall(r'"([^"\n]+)"', options.replace('""', "")))
		self.assertTrue(set(engine.WIZARD_INDUSTRY) <= offered, set(engine.WIZARD_INDUSTRY) - offered)


class TestItalianCodes(unittest.TestCase):
	def test_every_mode_of_payment_has_a_valid_sdi_code(self):
		valid = set(engine.italian_payment_codes())
		for t in engine.available():
			for r in engine.load(t)["records"]:
				if r["doctype"] == "Mode of Payment":
					code = r["italy"]["mode_of_payment_code"]
					self.assertIn(code, valid, f"{t}: {r['fields']['mode_of_payment']}")
	def test_codes_make_sense(self):
		want = {"Bank transfer": "MP05", "Cash payment": "MP01", "Ri.Ba. (bank collection)": "MP12", "Bank cheque": "MP02", "SEPA direct debit": "MP19", "Debit or credit card": "MP08"}
		for r in engine.load("wholesale")["records"]:
			if r["doctype"] == "Mode of Payment":
				self.assertTrue(r["italy"]["mode_of_payment_code"].startswith(want[r["fields"]["mode_of_payment"]["en"]]))
	def test_validator_rejects_bad_italian_data(self):
		t = copy.deepcopy(engine.load("wholesale"))
		m = next(r for r in t["records"] if r["doctype"] == "Mode of Payment")
		m["italy"]["mode_of_payment_code"] = "MP99-Inventato"
		self.assertIn("non e' un codice valido", " | ".join(engine.validate(t)))
		m["italy"] = {"altro_campo": "x"}
		self.assertIn("non previsto", " | ".join(engine.validate(t)))
	def test_plan_carries_italian_fields(self):
		plan = engine.plan(engine.load("retail"), "it", lambda *a: False)
		self.assertTrue(all(rec["italy"] for _, dt, _, rec in plan if dt == "Mode of Payment"))


class TestValidatorCatchesMistakes(unittest.TestCase):
	"""Il validatore deve davvero scoprire gli errori: si introducono apposta."""

	def base(self):
		return copy.deepcopy(engine.load("wholesale"))

	def errors_after(self, mutate):
		t = self.base()
		mutate(t)
		return " | ".join(engine.validate(t))

	def first(self, t, dt):
		return next(r for r in t["records"] if r["doctype"] == dt)

	def test_unknown_field(self):
		self.assertIn("inesistente", self.errors_after(lambda t: self.first(t, "Warehouse")["fields"].update(campo_finto=1)))

	def test_bad_select_value(self):
		self.assertIn("non e' tra le opzioni", self.errors_after(lambda t: t["settings"]["Stock Settings"].update(valuation_method="Casuale")))

	def test_unknown_settings_field_and_doctype(self):
		self.assertIn("inesistente", self.errors_after(lambda t: t["settings"]["Stock Settings"].update(non_esiste=1)))
		self.assertIn("non gestito", self.errors_after(lambda t: t["settings"].update({"Company": {"x": 1}})))

	def test_bad_check_and_number_types(self):
		self.assertIn("Check deve essere", self.errors_after(lambda t: t["settings"]["Stock Settings"].update(allow_negative_stock=2)))
		self.assertIn("numero atteso", self.errors_after(lambda t: self.first(t, "Payment Term")["fields"].update(invoice_portion="cento")))

	def test_missing_language(self):
		def m(t):
			self.first(t, "Warehouse")["fields"]["warehouse_name"] = "Solo italiano"
		# una stringa semplice vale per entrambe le lingue: non e' errore; manca invece la lingua nel titolo
		self.assertIn("manca la lingua 'en'", self.errors_after(lambda t: t["title"].pop("en")))

	def test_duplicate_names(self):
		def m(t):
			t["records"].append(copy.deepcopy(self.first(t, "Warehouse")))
		self.assertIn("duplicato", self.errors_after(m))

	def test_payment_template_not_100(self):
		def m(t):
			self.first(t, "Payment Terms Template")["children"]["terms"][0]["invoice_portion"] = 90
		self.assertIn("somma al", self.errors_after(m))

	def test_parent_must_be_defined_first(self):
		def m(t):
			t["records"].insert(0, {"doctype": "Item Group", "fields": {"item_group_name": "Figlio", "parent_item_group": "Padre che non c'e'"}})
		self.assertIn("padre", self.errors_after(m))

	def test_unknown_link_target(self):
		self.assertIn("non e' definito", self.errors_after(lambda t: self.first(t, "Warehouse")["fields"].update(warehouse_type="Tipo inventato")))

	def test_missing_required_field(self):
		def m(t):
			del self.first(t, "Payment Terms Template")["children"]["terms"][0]["due_date_based_on"]
		self.assertIn("obbligatorio", self.errors_after(m))

	def test_unsupported_doctype_and_bad_child_table(self):
		self.assertIn("non supportato", self.errors_after(lambda t: t["records"].append({"doctype": "Customer", "fields": {"customer_name": "x"}})))
		self.assertIn("non e' una tabella", self.errors_after(lambda t: self.first(t, "Warehouse").update(children={"nessuna": [{"a": 1}]})))

	def test_bad_name_characters_and_length(self):
		self.assertIn("nome non ammesso", self.errors_after(lambda t: self.first(t, "Warehouse")["fields"].update(warehouse_name='Magazzino "X"')))
		self.assertIn("nome non ammesso", self.errors_after(lambda t: self.first(t, "Warehouse")["fields"].update(warehouse_name="x" * 141)))

	def test_load_rejects_path_tricks(self):
		for bad in ("../x", "wholesale.json", "", None, "WHOLESALE", "a" * 40):
			with self.assertRaises(engine.TemplateError):
				engine.load(bad)


class TestPlanning(unittest.TestCase):
	def test_plan_order_and_idempotence(self):
		tpl = engine.load("manufacturing")
		first = engine.plan(tpl, "it", lambda dt, n: False)
		order = [engine.ORDER.index(dt) for _, dt, _, _ in first]
		self.assertEqual(order, sorted(order))
		self.assertTrue(all(a == "insert" for a, *_ in first))
		existing = {(dt, n) for _, dt, n, _ in first}
		second = engine.plan(tpl, "it", lambda dt, n: (dt, n) in existing)
		self.assertTrue(all(a == "skip" for a, *_ in second))

	def test_partial_existing_only_missing_are_inserted(self):
		tpl = engine.load("retail")
		plan = engine.plan(tpl, "en", lambda dt, n: dt == "UOM")
		self.assertTrue(all(a == "skip" for a, dt, *_ in plan if dt == "UOM"))
		self.assertTrue(any(a == "insert" for a, dt, *_ in plan if dt == "Warehouse"))

	def test_parents_come_before_children_within_a_doctype(self):
		for t in engine.available():
			plan = engine.plan(engine.load(t), "it", lambda *a: False)
			seen = {"Item Group": set(engine.STANDARD["Item Group"])}
			for _, dt, name, rec in plan:
				if dt == "Item Group":
					self.assertIn(rec["fields"].get("parent_item_group", "All Item Groups"), seen["Item Group"], f"{t}: {name}")
					seen["Item Group"].add(name)

	def test_settings_never_override_a_person_choice(self):
		tpl = engine.load("wholesale")
		defaults = lambda dt, f: engine.meta(dt)["fields"][f].get("default")
		# valori ancora predefiniti: si applicano
		changes = engine.plan_settings(tpl, "it", lambda dt, f: defaults(dt, f), defaults)
		self.assertIn(("Stock Settings", "valuation_method", "Moving Average"), changes)
		# la persona ha scelto FIFO: non si tocca
		person = lambda dt, f: "FIFO" if f == "valuation_method" else defaults(dt, f)
		changes = engine.plan_settings(tpl, "it", person, defaults)
		self.assertNotIn("valuation_method", [c[1] for c in changes])
		# valore gia' uguale a quello del modello: nessuna modifica
		same = lambda dt, f: tpl["settings"][dt][f] if f in tpl["settings"].get(dt, {}) else defaults(dt, f)
		self.assertEqual(engine.plan_settings(tpl, "it", same, defaults), [])

	def test_first_run_applies_everything_even_over_wizard_values(self):
		tpl = engine.load("wholesale")
		defaults = lambda dt, f: None
		# stato dopo il wizard reale (FIFO, "No" scritti dal wizard): al primo avvio il modello li cambia
		after_wizard = lambda dt, f: {"valuation_method": "FIFO", "so_required": "No", "dn_required": "No"}.get(f)
		got = {(c[0], c[1]): c[2] for c in engine.plan_settings(tpl, "it", after_wizard, defaults, fresh=True)}
		self.assertEqual(got[("Stock Settings", "valuation_method")], "Moving Average")
		self.assertEqual(got[("Selling Settings", "so_required")], "Yes")
		# su un sito in uso gli stessi valori NON si toccano (non si distingue la scelta dal default del wizard)
		kept = [c[1] for c in engine.plan_settings(tpl, "it", after_wizard, defaults)]
		self.assertNotIn("valuation_method", kept)
		self.assertNotIn("so_required", kept)

	def test_language_pick(self):
		self.assertEqual(engine.pick_language("it"), "it")
		self.assertEqual(engine.pick_language("it-IT"), "it")
		self.assertEqual(engine.pick_language("de"), "en")
		self.assertEqual(engine.pick_language(None), "en")


class TestContentSanity(unittest.TestCase):
	def test_no_prices_or_invented_figures(self):
		raw = " ".join(json.dumps(engine.load(t), ensure_ascii=False) for t in engine.available())
		for banned in ("hour_rate", "valuation_rate", "standard_rate", "€"):
			self.assertNotIn(banned, raw)

	def test_terms_are_flagged_as_samples(self):
		for t in engine.available():
			for r in engine.load(t)["records"]:
				if r["doctype"] == "Terms and Conditions":
					self.assertIn("(esempio)", r["fields"]["title"]["it"])
					self.assertIn("sample", r["fields"]["title"]["en"])
					self.assertIn("verificare", r["fields"]["terms"]["it"])


if __name__ == "__main__":
	unittest.main()

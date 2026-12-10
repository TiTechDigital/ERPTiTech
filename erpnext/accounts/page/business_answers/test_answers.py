"""Test standalone delle risposte in linguaggio semplice. I valori attesi sono calcolati a mano."""
import unittest
from datetime import date
from decimal import Decimal as Dec

try:
	from erpnext.accounts.page.business_answers import answers as a
except ImportError:
	import answers as a

TODAY = date(2026, 12, 10)


def row(party, voucher, due, amount):
	return {"party": party, "voucher": voucher, "due_date": due, "outstanding": amount}


# Debiti: 3 fornitori
PAY = [
	row("Rossi Srl", "PINV-1", "2026-11-01", "1000.00"),   # 39 giorni di ritardo -> fascia 31-60
	row("Rossi Srl", "PINV-2", "2026-12-05", "500.50"),    # 5 gg -> 1-30
	row("Bianchi SpA", "PINV-3", "2026-12-15", "2000"),    # fra 5 giorni
	row("Verdi", "PINV-4", "2026-08-01", "300"),           # 131 gg -> oltre 90
	row("Verdi", "PINV-5", "2027-03-01", "700"),           # lontano
	row("Neri", "PINV-6", "2026-12-12", "-250"),           # nota di credito
	row("Zero", "PINV-7", "2026-12-01", "0"),              # ignorato
]
REC = [
	row("Cliente A", "SINV-1", "2026-12-09", "100"),       # 1 giorno
	row("Cliente A", "SINV-2", "2026-12-10", "50"),        # scade oggi: NON in ritardo
	row("Cliente B", "SINV-3", "2026-10-10", "900.00"),    # 61 gg -> 61-90
]


def sale(item, customer, d, amount, qty=1, name=None):
	return {"item": item, "item_name": name or item, "customer": customer, "date": d, "qty": qty, "amount": amount}


SALES = [
	sale("A", "C1", "2026-12-02", "100", 2, "Articolo A"),
	sale("A", "C2", "2026-12-05", "100", 2, "Articolo A"),
	sale("B", "C1", "2026-12-06", "50", 1, "Articolo B"),
	sale("D", "C3", "2026-12-08", "400", 4, "Articolo D"),
	# periodo precedente (stessa durata, 01-10/11 -> 21-30/11)
	sale("A", "C1", "2026-11-25", "100", 2, "Articolo A"),
	sale("B", "C1", "2026-11-22", "300", 6, "Articolo B"),
	sale("E", "C9", "2026-11-23", "80", 1, "Articolo E"),
	# fuori da entrambi i periodi
	sale("A", "C1", "2026-09-01", "9999"),
]
START, END = "2026-12-01", "2026-12-10"   # 10 giorni; precedente 21/11-30/11


class TestPosition(unittest.TestCase):
	def test_payables(self):
		p = a.position(PAY, TODAY)
		self.assertEqual(p["total"], Dec("4500.50"))          # 1000+500.50+2000+300+700 (senza credito)
		self.assertEqual(p["docs"], 5)
		self.assertEqual(p["overdue_total"], Dec("1800.50"))  # 1000+500.50+300
		self.assertEqual(p["overdue_docs"], 3)
		self.assertEqual(p["not_due_total"], Dec("2700.00"))
		self.assertEqual(p["credits_total"], Dec("250.00"))
		self.assertEqual(p["soon_total"], Dec("2000.00"))     # entro 30 giorni: solo Bianchi
		self.assertEqual([x["party"] for x in p["parties"]], ["Bianchi SpA", "Rossi Srl", "Verdi"])
		self.assertEqual(p["parties"][1]["total"], Dec("1500.50"))
		self.assertEqual(p["parties"][1]["overdue"], Dec("1500.50"))
		self.assertEqual(p["worst"]["voucher"], "PINV-4")
		self.assertEqual(p["worst"]["days_late"], 131)

	def test_buckets(self):
		b = {(x["from"], x["to"]): (x["amount"], x["docs"]) for x in a.position(PAY, TODAY)["buckets"]}
		self.assertEqual(b[(1, 30)], (Dec("500.50"), 1))
		self.assertEqual(b[(31, 60)], (Dec("1000.00"), 1))
		self.assertEqual(b[(61, 90)], (Dec("0"), 0))
		self.assertEqual(b[(91, None)], (Dec("300"), 1))
		self.assertEqual(sum(x[0] for x in b.values()), a.position(PAY, TODAY)["overdue_total"])

	def test_due_today_is_not_late_and_boundaries(self):
		p = a.position(REC, TODAY)
		self.assertEqual(p["overdue_total"], Dec("1000.00"))   # 100 (1 gg) + 900; i 50 di oggi no
		b = {(x["from"], x["to"]): x["amount"] for x in p["buckets"]}
		self.assertEqual(b[(1, 30)], Dec("100"))
		self.assertEqual(b[(61, 90)], Dec("900.00"))
		# confini esatti 30/31 e 90/91
		rows = [row("X", "1", "2026-11-10", "1"), row("X", "2", "2026-11-09", "2"), row("X", "3", "2026-09-11", "4"), row("X", "4", "2026-09-10", "8")]
		bb = {(x["from"], x["to"]): x["amount"] for x in a.position(rows, TODAY)["buckets"]}
		self.assertEqual((bb[(1, 30)], bb[(31, 60)], bb[(61, 90)], bb[(91, None)]), (1, 2, 4, 8))

	def test_empty_and_no_due_date(self):
		p = a.position([], TODAY)
		self.assertEqual((p["total"], p["docs"], p["worst"], p["parties"]), (0, 0, None, []))
		p = a.position([row("Y", "1", None, "10")], TODAY)
		self.assertEqual((p["total"], p["overdue_total"]), (10, 0))

	def test_accepts_dates_and_floats_and_decimals(self):
		rows = [{"party": "Z", "voucher": "1", "due_date": date(2026, 12, 1), "outstanding": 10.10}, {"party": "Z", "voucher": "2", "due_date": "2026-12-01T00:00:00", "outstanding": Dec("0.2")}]
		self.assertEqual(a.position(rows, TODAY)["total"], Dec("10.30"))

	def test_money_is_exact(self):
		rows = [row("Z", str(i), "2026-12-01", "0.10") for i in range(10)]
		self.assertEqual(a.position(rows, TODAY)["total"], Dec("1.00"))

	def test_input_not_mutated(self):
		import copy
		before = copy.deepcopy(PAY)
		a.position(PAY, TODAY)
		self.assertEqual(PAY, before)


class TestSales(unittest.TestCase):
	def test_totals_and_trend(self):
		v = a.sales_view(SALES, START, END)
		self.assertEqual(v["total"], Dec("650"))
		self.assertEqual(v["previous_total"], Dec("480"))
		self.assertEqual(v["change_pct"], Dec("35.4"))
		self.assertEqual(v["previous_period"], (date(2026, 11, 21), date(2026, 11, 30)))
		self.assertEqual([i["key"] for i in v["top_items"]], ["D", "A", "B"])
		self.assertEqual(v["top_items"][1]["amount"], Dec("200"))
		self.assertEqual(v["top_items"][1]["change_pct"], Dec("100.0"))
		self.assertEqual(v["top_items"][0]["change_pct"], None)         # D e' nuovo
		self.assertEqual(v["top_items"][0]["share_pct"], Dec("61.5"))
		self.assertEqual([i["key"] for i in v["falling"]], ["B"])
		self.assertEqual(v["falling"][0]["change_pct"], Dec("-83.3"))
		self.assertEqual([i["key"] for i in v["rising"]], ["A"])
		self.assertEqual([i["key"] for i in v["stopped"]], ["E"])
		self.assertEqual([c["key"] for c in v["top_customers"]], ["C3", "C1", "C2"])

	def test_out_of_period_ignored(self):
		self.assertEqual(a.sales_view(SALES, START, END)["total"], Dec("650"))   # i 9999 non contano

	def test_invalid_period(self):
		for s, e in (("2026-12-10", "2026-12-01"), (None, "2026-12-01"), ("", "")):
			with self.assertRaises(ValueError):
				a.sales_view(SALES, s, e)

	def test_no_sales_and_no_previous(self):
		v = a.sales_view([], START, END)
		self.assertEqual((v["total"], v["change_pct"], v["top_items"]), (0, None, []))
		only_now = [sale("A", "C", "2026-12-02", "10")]
		ans = a.answer_selling(only_now, START, END, "it")
		self.assertIn("Il periodo precedente non aveva vendite.", ans["lines"])

	def test_top_limited(self):
		rows = [sale(f"I{i}", "C", "2026-12-02", str(i + 1)) for i in range(9)]
		self.assertEqual(len(a.sales_view(rows, START, END)["top_items"]), a.TOP_N)

	def test_returns_negative_amounts_net(self):
		rows = [sale("A", "C", "2026-12-02", "100"), sale("A", "C", "2026-12-03", "-30")]
		self.assertEqual(a.sales_view(rows, START, END)["total"], Dec("70"))


class TestTexts(unittest.TestCase):
	def test_money_format(self):
		self.assertEqual(a.fmt_money("1234567.5", "it", "EUR"), "1.234.567,50 EUR")
		self.assertEqual(a.fmt_money("1234567.5", "en", "EUR"), "1,234,567.50 EUR")
		self.assertEqual(a.fmt_money("-5", "it"), "-5,00")
		self.assertEqual(a.fmt_money("0.005", "en"), "0.01")

	def test_owe_italian_text(self):
		r = a.answer_owe(PAY, TODAY, "it", "€")
		self.assertEqual(r["lines"][0], "Devi pagare 4.500,50 € a 3 fornitori.")
		self.assertEqual(r["lines"][1], "1.800,50 € sono già scaduti (3 documenti).")
		self.assertEqual(r["lines"][2], "Nei prossimi 30 giorni scadono 2.000,00 €.")
		self.assertIn("250,00 € di note di credito", r["lines"][3])

	def test_owe_english_and_singular(self):
		r = a.answer_owe([row("Solo", "1", "2026-12-20", "10")], TODAY, "en", "$")
		self.assertEqual(r["lines"][0], "You owe 10.00 $ to 1 supplier.")
		self.assertEqual(r["lines"][1], "Nothing you owe is late.")

	def test_empty_answers(self):
		self.assertEqual(a.answer_owe([], TODAY, "it")["lines"], ["Non hai debiti aperti con i fornitori."])
		self.assertEqual(a.answer_owed([], TODAY, "en")["lines"], ["No customer owes you money right now."])
		self.assertEqual(a.answer_late([], [], TODAY, "it")["lines"], ["Niente è in ritardo: né da incassare né da pagare."])
		self.assertEqual(a.answer_upcoming([], [], TODAY, "en")["lines"], ["Nothing falls due in the next 7 days."])
		self.assertEqual(a.answer_selling([], START, END, "en")["lines"], ["No sales in this period."])

	def test_late(self):
		r = a.answer_late(REC, PAY, TODAY, "it", "€")
		self.assertEqual(r["lines"][0], "Da incassare in ritardo: 1.000,00 € da 2 clienti.")
		self.assertEqual(r["lines"][1], "Il più vecchio: Cliente B, 900,00 €, scaduto da 61 giorni.")
		self.assertEqual(r["lines"][2], "Da pagare in ritardo: 1.800,50 € a 2 fornitori.")
		self.assertIn("Verdi", r["lines"][3])

	def test_upcoming_window(self):
		r = a.answer_upcoming(REC, PAY, TODAY, "en", days=7)
		# oggi (scade il 10/12) rientra nella finestra: 50 da incassare
		self.assertEqual(r["lines"], ["To pay within 7 days: 2,000.00 (1 document).", "To collect within 7 days: 50.00 (1 document)."])
		r30 = a.answer_upcoming(REC, PAY, TODAY, "en", days=90)
		self.assertIn("2,700.00", r30["lines"][0])  # 2000 + 700 (entro 90 giorni, 01/03/2027 e' a 81)

	def test_selling_text(self):
		r = a.answer_selling(SALES, START, END, "it", "€")
		self.assertEqual(r["lines"][0], "Nel periodo hai venduto 650,00 € (4 righe).")
		self.assertEqual(r["lines"][1], "Rispetto al periodo precedente: +35,4%.")
		self.assertEqual(r["lines"][2], "Si vende di più: Articolo D (400,00 €).")
		self.assertIn("In crescita: Articolo A (+100,0%).", r["lines"])
		self.assertIn("In calo: Articolo B (-83,3%).", r["lines"])
		self.assertIn("Non si è più venduto: Articolo E.", r["lines"])


class TestAsk(unittest.TestCase):
	DATA = {"payables": PAY, "receivables": REC, "sales": SALES}

	def ids(self, text):
		return a.classify(text)

	def test_italian_questions(self):
		cases = {
			"Cosa devo pagare?": ["owe"], "quanto devo ai fornitori": ["owe"], "i miei debiti": ["owe"],
			"Cosa mi devono i clienti?": ["owed"], "chi mi deve dei soldi": ["owed"], "quanto devo incassare": ["owed"], "crediti verso clienti": ["owed"],
			"cosa è in ritardo?": ["late"], "fatture scadute": ["late"], "chi non ha pagato in ritardo": ["late"],
			"cosa scade questa settimana": ["upcoming"], "scadenze prossime": ["upcoming"],
			"cosa si vende di più?": ["selling"], "prodotti più venduti": ["selling"], "come vanno le vendite": ["selling"], "fatturato": ["selling"],
		}
		for q, want in cases.items():
			with self.subTest(q):
				self.assertEqual(self.ids(q)[:len(want)], want)

	def test_english_questions(self):
		cases = {
			"What do I owe?": ["owe"], "my payables": ["owe"], "what bills do I have to pay": ["owe"],
			"who owes me money": ["owed"], "what am I owed": ["owed"], "receivables": ["owed"],
			"what's late?": ["late"], "overdue invoices": ["late"],
			"what's due this week": ["upcoming"], "upcoming payments": ["upcoming"],
			"what's selling?": ["selling"], "best sellers": ["selling"], "top products": ["selling"], "revenue": ["selling"],
		}
		for q, want in cases.items():
			with self.subTest(q):
				self.assertEqual(self.ids(q)[:len(want)], want)

	def test_owe_vs_owed_not_confused(self):
		self.assertNotIn("owe", self.ids("mi devono dei soldi"))
		self.assertNotIn("owed", self.ids("cosa devo pagare"))
		self.assertNotIn("owed", self.ids("what do I owe"))

	def test_late_narrowed_by_side(self):
		self.assertEqual(self.ids("quali clienti sono in ritardo")[0], "owed")
		self.assertEqual(self.ids("fornitori scaduti")[0], "owe")

	def test_unknown(self):
		for q in ("", "   ", "ciao", "meteo domani a roma?", "asdf", None):
			r = a.ask(q, self.DATA, TODAY, "it", period=(START, END))
			self.assertFalse(r["understood"], q)
			self.assertEqual(len(r["suggestions"]), 5)

	def test_suggestions_all_understood(self):
		for lang in ("it", "en"):
			for q in a.SUGGESTIONS[lang]:
				self.assertTrue(a.classify(q), q)

	def test_ask_runs(self):
		r = a.ask("Cosa devo pagare?", self.DATA, TODAY, "it", "€", (START, END))
		self.assertTrue(r["understood"])
		self.assertEqual(r["answers"][0]["id"], "owe")
		self.assertTrue(r["answers"][0]["lines"][0].startswith("Devi pagare 4.500,50"))

	def test_accents_and_case(self):
		self.assertEqual(self.ids("COSA È IN RITARDO"), self.ids("cosa e in ritardo"))

	def test_selling_needs_period(self):
		with self.assertRaises(ValueError):
			a.ask("cosa si vende", self.DATA, TODAY, "it")


class TestBuildRows(unittest.TestCase):
	def test_installments_used_when_consistent(self):
		inv = [{"name": "I1", "supplier": "S", "due_date": "2026-12-31", "outstanding_amount": "300", "conversion_rate": "1"}]
		sch = [{"parent": "I1", "due_date": "2026-11-30", "outstanding": "100"}, {"parent": "I1", "due_date": "2026-12-31", "outstanding": "200"}, {"parent": "I1", "due_date": "2026-10-31", "outstanding": "0"}]
		rows = a.build_open_rows(inv, sch, "supplier")
		self.assertEqual([(r["due_date"], r["outstanding"]) for r in rows], [("2026-11-30", Dec("100")), ("2026-12-31", Dec("200"))])
		p = a.position(rows, TODAY)
		self.assertEqual((p["total"], p["overdue_total"]), (Dec("300"), Dec("100")))

	def test_fallback_when_schedule_disagrees_or_missing(self):
		inv = [{"name": "I1", "supplier": "S", "due_date": "2026-12-31", "outstanding_amount": "250", "conversion_rate": "1"},
			{"name": "I2", "supplier": "S", "due_date": "2026-12-01", "outstanding_amount": "-40", "conversion_rate": "1"}]
		sch = [{"parent": "I1", "due_date": "2026-11-30", "outstanding": "100"}, {"parent": "I1", "due_date": "2026-12-31", "outstanding": "200"}]
		rows = a.build_open_rows(inv, sch, "supplier")
		self.assertEqual([(r["voucher"], r["due_date"], r["outstanding"]) for r in rows], [("I1", "2026-12-31", Dec("250")), ("I2", "2026-12-01", Dec("-40"))])

	def test_currency_conversion_and_zero_skipped(self):
		inv = [{"name": "I1", "customer": "C", "due_date": "2026-12-01", "outstanding_amount": "100", "conversion_rate": "0.9234"},
			{"name": "I2", "customer": "C", "due_date": "2026-12-01", "outstanding_amount": "0", "conversion_rate": "1"}]
		rows = a.build_open_rows(inv, [], "customer")
		self.assertEqual([(r["voucher"], r["outstanding"]) for r in rows], [("I1", Dec("92.34"))])
		inv[0]["conversion_rate"] = None   # senza cambio: 1
		self.assertEqual(a.build_open_rows(inv, [], "customer")[0]["outstanding"], Dec("100"))

	def test_sales_rows(self):
		rows = a.build_sales_rows([{"item_code": "A", "item_name": "Art A", "customer": "C", "posting_date": "2026-12-02", "qty": 2, "base_net_amount": "10"}, {"item_name": "Solo nome", "posting_date": "2026-12-02", "base_net_amount": "5"}])
		v = a.sales_view(rows, START, END)
		self.assertEqual(v["total"], Dec("15"))
		self.assertEqual({i["name"] for i in v["items"]}, {"Art A", "Solo nome"})


class TestHoldAdvancesLedger(unittest.TestCase):
	def test_held_invoices_are_not_late_or_due(self):
		rows = [dict(row("S", "H1", "2026-11-01", "100"), on_hold=True), dict(row("S", "H2", "2026-11-01", "50"), on_hold=True, release_date="2026-12-01"),
			dict(row("S", "H3", "2026-11-01", "10"), on_hold=True, release_date="2026-12-31"), row("S", "N1", "2026-12-01", "7")]
		p = a.position(rows, TODAY)
		# H2: sblocco gia' passato -> non e' piu' bloccata; H1 e H3 lo sono
		self.assertEqual((p["held_total"], p["held_docs"]), (Dec("110"), 2))
		self.assertEqual(p["overdue_total"], Dec("57"))        # H2 (50) + N1 (7)
		self.assertEqual(p["total"], Dec("167"))
		self.assertEqual(p["not_due_total"], Dec("0"))
		self.assertEqual(p["parties"][0]["overdue"], Dec("57"))
		self.assertEqual(p["worst"]["voucher"], "H2")
		line = a.answer_owe(rows, TODAY, "it", "€")["lines"]
		self.assertTrue(any("bloccati" in l and "110,00 €" in l for l in line))

	def test_hold_flags_travel_from_invoices(self):
		inv = [{"name": "I1", "supplier": "S", "due_date": "2026-11-01", "outstanding_amount": "5", "conversion_rate": 1, "on_hold": 1, "release_date": None}]
		self.assertEqual(a.position(a.build_open_rows(inv, [], "supplier"), TODAY)["held_total"], Dec("5"))

	def test_advances_separate_from_credit_notes(self):
		rows = PAY + a.build_advance_rows([{"name": "PE1", "supplier": "Verdi", "unallocated_amount": "120", "exchange_rate": "0.5"}, {"name": "PE2", "supplier": "X", "unallocated_amount": "0"}], "supplier")
		p = a.position(rows, TODAY)
		self.assertEqual((p["advances_total"], p["credits_total"]), (Dec("60.00"), Dec("250.00")))
		self.assertEqual(p["total"], Dec("4500.50"))
		self.assertEqual(p["net_by_party"]["Verdi"], Dec("940.00"))      # 300+700-60
		self.assertTrue(any("anticipi" in l for l in a.answer_owe(rows, TODAY, "it")["lines"]))

	def test_ledger_gap(self):
		p = a.position(PAY, TODAY)
		gl = {"Rossi Srl": Dec("1500.50"), "Bianchi SpA": Dec("2000"), "Verdi": Dec("1000"), "Neri": Dec("-250"), "Solo mastro": Dec("40")}
		gaps = a.gap_with_ledger(p, gl)
		self.assertEqual([(g["party"], g["difference"]) for g in gaps], [("Solo mastro", Dec("40.00"))])   # Verdi: 1000 = 300+700
		line = a.answer_owe(PAY, TODAY, "it", "€", gl=gl)["lines"][-1]
		self.assertIn("libro mastro", line)
		self.assertIn("Solo mastro 40,00 €", line)
		self.assertFalse(any("libro mastro" in l for l in a.answer_owe(PAY, TODAY, "it", gl={"Rossi Srl": Dec("1500.50"), "Bianchi SpA": Dec("2000"), "Verdi": Dec("1000"), "Neri": Dec("-250")})["lines"]))
		self.assertEqual(a.gap_with_ledger(p, {})[0]["difference"], Dec("-2000.00"))  # senza mastro: tutte le fatture "non tornano"

	def test_gl_balances_sign(self):
		entries = [{"party": "C", "debit": "100", "credit": "0"}, {"party": "C", "debit": "0", "credit": "30"}, {"party": None, "debit": "5", "credit": "0"}]
		self.assertEqual(a.gl_balances(entries, 1), {"C": Dec("70.00")})
		self.assertEqual(a.gl_balances(entries, -1), {"C": Dec("-70.00")})


class TestPeriodsEntitiesTypos(unittest.TestCase):
	def test_periods(self):
		d = date
		cases = {
			"vendite di novembre": (d(2026, 11, 1), d(2026, 11, 30)), "in marzo": (d(2026, 3, 1), d(2026, 3, 31)), "a dicembre": (d(2026, 12, 1), d(2026, 12, 31)),
			"novembre 2025": (d(2025, 11, 1), d(2025, 11, 30)), "sales in february": (d(2026, 2, 1), d(2026, 2, 28)),
			"ieri": (d(2026, 12, 9), d(2026, 12, 9)), "oggi": (TODAY, TODAY), "last 7 days": (d(2026, 12, 4), TODAY), "ultimi 30 giorni": (d(2026, 11, 11), TODAY),
			"ultime 2 settimane": (d(2026, 11, 27), TODAY), "questa settimana": (d(2026, 12, 7), TODAY), "settimana scorsa": (d(2026, 11, 30), d(2026, 12, 6)),
			"questo mese": (d(2026, 12, 1), TODAY), "mese scorso": (d(2026, 11, 1), d(2026, 11, 30)), "last month": (d(2026, 11, 1), d(2026, 11, 30)),
			"quest'anno": (d(2026, 1, 1), TODAY), "this year": (d(2026, 1, 1), TODAY), "anno scorso": (d(2025, 1, 1), d(2025, 12, 31)),
			"trimestre scorso": (d(2026, 7, 1), d(2026, 9, 30)), "this quarter": (d(2026, 10, 1), TODAY),
		}
		for q, want in cases.items():
			with self.subTest(q):
				self.assertEqual(a.parse_period(q, TODAY), want)
		self.assertIsNone(a.parse_period("cosa devo pagare", TODAY))
		self.assertIsNone(a.parse_period("ultimi 0 giorni", TODAY))

	def test_future_month_means_last_year(self):
		self.assertEqual(a.parse_period("vendite a gennaio", date(2026, 2, 1))[0], date(2026, 1, 1))
		self.assertEqual(a.parse_period("vendite a dicembre", date(2026, 2, 1))[0], date(2025, 12, 1))   # dicembre non e' ancora arrivato
		self.assertEqual(a.parse_period("febbraio 2024", TODAY), (date(2024, 2, 1), date(2024, 2, 29)))  # bisestile

	def test_entities(self):
		names = ["Rossi Srl", "Bianchi SpA", "Rossi Mario"]
		self.assertEqual(a.find_entities("quanto devo a Bianchi?", names), ["Bianchi SpA"])
		self.assertEqual(a.find_entities("quanto devo a Rossi Srl", names), ["Rossi Srl"])
		self.assertEqual(a.find_entities("quanto devo a Rossi", names), [])           # ambiguo: due Rossi
		self.assertEqual(a.find_entities("quanto devo a srl", names), [])             # parola generica
		self.assertEqual(a.find_entities("cosa devo pagare", names), [])
		self.assertEqual(a.find_entities("ROSSI MARIO??", names), ["Rossi Mario"])

	def test_generic_words_never_identify_someone(self):
		# "Cliente B" non esiste fra i nomi visibili: non si deve rispondere con "Cliente A"
		self.assertEqual(a.find_entities("cosa mi deve Cliente B", ["Cliente A"]), [])
		self.assertEqual(a.find_entities("cosa mi deve Cliente A", ["Cliente A"]), ["Cliente A"])   # nome intero: si
		self.assertEqual(a.find_entities("vendite articolo", ["Articolo A"]), [])
		self.assertEqual(a.find_entities("quanto devo ai fornitori", ["Fornitori Riuniti Srl"]), [])
		self.assertEqual(a.find_entities("quanto devo a Riuniti", ["Fornitori Riuniti Srl"]), ["Fornitori Riuniti Srl"])

	def test_typos(self):
		for q, want in {"cosa devo pagre ai fornitoi": "owe", "chi e in ritrado": "late", "cosa si vendiet di piu": "selling", "cosa e in ritrdo": "late", "i clinti mi devono": "owed"}.items():
			with self.subTest(q):
				self.assertEqual(a.classify(q)[:1], [want])
		self.assertEqual(a.classify("meteo domani a roma"), [])

	def test_typo_fix_does_not_break_correct_words(self):
		self.assertEqual(a._fix_typos("scade questa settimana"), "scade questa settimana")
		self.assertEqual(a._fix_typos("rossi bianchi verdi"), "rossi bianchi verdi")


class TestAskWithContext(unittest.TestCase):
	DATA = {"payables": PAY, "receivables": REC, "sales": SALES}
	NAMES = {"suppliers": ["Rossi Srl", "Bianchi SpA", "Verdi", "Neri"], "customers": ["Cliente A", "Cliente B", "C1", "C3"], "items": ["Articolo A", "Articolo D"]}

	def ask(self, q, lang="it", **kw):
		return a.ask(q, self.DATA, TODAY, lang, "€", (START, END), self.NAMES, **kw)

	def test_how_much_do_i_owe_a_supplier(self):
		r = self.ask("quanto devo a Rossi Srl?")
		self.assertEqual(r["answers"][0]["id"], "party_owe")
		self.assertEqual(r["answers"][0]["lines"][0], "A Rossi Srl devi 1.500,50 €.")
		self.assertIn("1.500,50 € sono già scaduti (2 documenti).", r["answers"][0]["lines"])
		self.assertIn("scaduti da 39 giorni", " ".join(r["answers"][0]["lines"]))
		self.assertEqual(len(r["answers"]), 1)

	def test_supplier_with_upcoming_due_date(self):
		r = self.ask("cosa devo a Bianchi")
		self.assertEqual(r["answers"][0]["lines"][-1], "Prossima scadenza: 2.000,00 € il 15/12/2026.")

	def test_customer_owes(self):
		r = self.ask("cosa mi deve Cliente B?")
		self.assertEqual(r["answers"][0]["id"], "party_owed")
		self.assertEqual(r["answers"][0]["lines"][0], "Cliente B ti deve 900,00 €.")

	def test_party_with_nothing(self):
		self.assertEqual(self.ask("quanto devo a Neri")["answers"][0]["lines"], ["Non devi niente a Neri."])

	def test_sales_of_item_in_named_period(self):
		r = self.ask("quanto ho venduto di Articolo A a novembre", )
		ans = r["answers"][0]
		self.assertEqual(ans["id"], "sales_item")
		self.assertEqual(ans["lines"][0], "Periodo: dal 01/11/2026 al 30/11/2026.")
		self.assertIn("hai venduto 100,00 € (2 pezzi)", ans["lines"][1])
		self.assertEqual(r["period"], ["2026-11-01", "2026-11-30"])

	def test_sales_to_customer_and_general_with_period(self):
		self.assertEqual(self.ask("vendite a C3 questo mese")["answers"][0]["id"], "sales_customer")
		g = self.ask("cosa si vende ultimi 30 giorni")["answers"][0]
		self.assertEqual(g["id"], "selling")
		self.assertTrue(g["lines"][0].startswith("Nel periodo hai venduto"))

	def test_item_without_sales_in_period(self):
		self.assertEqual(self.ask("vendite Articolo D a ottobre")["answers"][0]["lines"][1], "Di Articolo D non hai venduto niente nel periodo.")

	def test_period_overrides_default_for_dashboard_style_question(self):
		r = self.ask("cosa si vende a novembre")
		self.assertEqual(r["period"], ["2026-11-01", "2026-11-30"])
		self.assertIn("480,00 €", r["answers"][0]["lines"][0])

	def test_english(self):
		r = self.ask("how much do I owe Rossi Srl", "en")
		self.assertEqual(r["answers"][0]["lines"][0], "You owe Rossi Srl 1,500.50 €.")

	def test_still_general_questions_and_unknown(self):
		self.assertEqual(self.ask("cosa devo pagare")["answers"][0]["id"], "owe")
		self.assertFalse(self.ask("che tempo fa")["understood"])
		self.assertFalse(self.ask("")["understood"])
		self.assertFalse(a.ask(None, {}, TODAY)["understood"])

	def test_late_on_one_side_only(self):
		r = self.ask("quali fornitori sono in ritardo?")
		self.assertEqual([x["id"] for x in r["answers"]], ["late_owe"])
		self.assertEqual(r["answers"][0]["lines"][0], "Da pagare in ritardo: 1.800,50 € a 2 fornitori.")
		r = self.ask("clienti in ritardo")
		self.assertEqual(r["answers"][0]["id"], "late_owed")
		self.assertEqual(r["answers"][0]["lines"][0], "Da incassare in ritardo: 1.000,00 € da 2 clienti.")
		r = a.ask("clienti in ritardo", {"receivables": []}, TODAY, "it")
		self.assertEqual(r["answers"][0]["lines"], ["Nessun incasso è in ritardo."])
		self.assertEqual(self.ask("cosa è in ritardo")["answers"][0]["id"], "late")   # senza parte: tutte e due

	def test_ledger_passed_through(self):
		r = self.ask("cosa devo pagare", gl={"payables": {"Rossi Srl": Dec("1500.50"), "Bianchi SpA": Dec("2000"), "Verdi": Dec("1000"), "Neri": Dec("-250"), "Fantasma": Dec("10")}})
		self.assertTrue(any("libro mastro" in l for l in r["answers"][0]["lines"]))


class TestDashboard(unittest.TestCase):
	def test_all_cards(self):
		d = a.dashboard({"payables": PAY, "receivables": REC, "sales": SALES}, TODAY, START, END, "it", "€")
		self.assertEqual([x["id"] for x in d], ["owe", "owed", "late", "upcoming", "selling"])
		for x in d:
			self.assertTrue(x["title"] and x["lines"])

	def test_empty_company_dashboard(self):
		d = a.dashboard({}, TODAY, START, END, "en")
		self.assertEqual(len(d), 5)

	def test_unknown_question(self):
		with self.assertRaises(ValueError):
			a.run("boh", {}, TODAY)

	def test_languages_have_same_keys(self):
		self.assertEqual(set(a.T["it"]), set(a.T["en"]))


if __name__ == "__main__":
	unittest.main()

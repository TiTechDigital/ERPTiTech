# Test standalone del modello F24 (solo libreria standard).
import unittest
from datetime import date
from decimal import Decimal as Dec

try:
	from erpnext.regional.italy import f24
except ImportError:  # esecuzione standalone senza Frappe
	import f24


class TestDates(unittest.TestCase):
	def test_easter(self):
		self.assertEqual(f24.easter(2024), date(2024, 3, 31))
		self.assertEqual(f24.easter(2025), date(2025, 4, 20))
		self.assertEqual(f24.easter(2026), date(2026, 4, 5))

	def test_holidays_include_easter_monday(self):
		self.assertIn(date(2025, 4, 21), f24.italian_holidays(2025))
		self.assertIn(date(2025, 6, 2), f24.italian_holidays(2025))

	def test_monthly_due_date(self):
		self.assertEqual(f24.monthly_due_date(1, 2025), date(2025, 2, 17))  # 16 febbraio 2025 = domenica
		self.assertEqual(f24.monthly_due_date(3, 2025), date(2025, 4, 16))  # mercoledi'
		self.assertEqual(f24.monthly_due_date(12, 2025), date(2026, 1, 16))  # venerdi'
		self.assertEqual(f24.monthly_due_date(5, 2025), date(2025, 6, 16))  # lunedi'

	def test_due_date_shifts_over_holiday_and_weekend(self):
		# 16 aprile 2023 era domenica, 17 lunedi'
		self.assertEqual(f24.monthly_due_date(3, 2023), date(2023, 4, 17))
		# 16 settembre 2023 sabato -> lunedi' 18
		self.assertEqual(f24.monthly_due_date(8, 2023), date(2023, 9, 18))

	def test_quarterly(self):
		self.assertEqual(f24.quarterly_due_date(1, 2025), date(2025, 5, 16))
		self.assertEqual(f24.quarterly_due_date(2, 2025), date(2025, 8, 20))
		self.assertEqual(f24.quarterly_due_date(3, 2025), date(2025, 11, 17))  # 16/11/2025 domenica
		self.assertEqual(f24.quarterly_due_date(4, 2025), date(2026, 3, 16))
		with self.assertRaises(ValueError):
			f24.quarterly_due_date(5, 2025)


class TestRows(unittest.TestCase):
	def test_refs(self):
		self.assertEqual(f24.month_ref(3), "0003")
		self.assertEqual(f24.rate_ref(2, 6), "0206")
		for bad in (0, 13):
			with self.assertRaises(ValueError):
				f24.month_ref(bad)
		with self.assertRaises(ValueError):
			f24.rate_ref(3, 2)

	def test_withholding_f24(self):
		f = f24.f24_withholding({"1040": "208.00", "1038": 46, "1019": 0}, 3, 2025, "01234567890")
		self.assertEqual(len(f.rows), 2)  # 1019 a zero non produce riga
		self.assertEqual(f.total_debit, Dec("254.00"))
		self.assertEqual(f.balance, Dec("254.00"))
		self.assertEqual(f.payment_date, date(2025, 4, 16))
		self.assertEqual(f.validate(), [])
		self.assertEqual(f.unknown_tributes(), [])

	def test_validation_errors(self):
		f = f24.F24()
		self.assertIn("F24 senza righe", f.validate())
		f.add("10", "0003", 2025, debit=10)
		f.add("1040", "3", 1800, debit=-1)
		f.add("1040", "0003", 2025, debit=5, credit=5)
		f.add("1040", "0003", 2025)
		errs = " | ".join(f.validate())
		for frag in ("servono 4 cifre", "anno di riferimento", "negativi", "debito e credito", "riga a zero"):
			self.assertIn(frag, errs)

	def test_credit_compensation(self):
		f = f24.F24().add("6001", "0001", 2025, debit=300).add("6099", "0000", 2024, credit=120)
		self.assertEqual(f.balance, Dec("180.00"))
		self.assertEqual(f.validate(), [])
		g = f24.F24().add("6001", "0001", 2025, debit=100).add("6099", "0000", 2024, credit=120)
		self.assertTrue(any("non presentabile" in e for e in g.validate()))

	def test_zero_balance_ok(self):
		f = f24.F24().add("6001", "0001", 2025, debit=100).add("6099", "0000", 2024, credit=100)
		self.assertEqual(f.balance, 0)
		self.assertEqual(f.validate(), [])

	def test_decimals_rounded_on_input(self):
		f = f24.F24().add("1040", "0003", 2025, debit="10.005")
		self.assertEqual(f.rows[0].debit, Dec("10.01"))

	def test_csv(self):
		f = f24.f24_withholding({"1040": "208.00"}, 3, 2025)
		lines = f.to_csv().strip().split("\n")
		self.assertEqual(lines[0].split(";")[0], "sezione")
		self.assertEqual(lines[1].split(";")[:6], ["ERARIO", "1040", "0003", "2025", "208.00", "0.00"])
		self.assertTrue(lines[-1].startswith("TOTALE;"))
		self.assertIn("saldo da versare 208.00", lines[-1])

	def test_unknown_tribute_flagged(self):
		f = f24.F24().add("9999", "0000", 2025, debit=1)
		self.assertEqual(f.unknown_tributes(), ["9999"])

	def test_tributi_table_is_well_formed(self):
		for code, desc in f24.TRIBUTI.items():
			self.assertRegex(code, r"^\d{4}$")
			self.assertTrue(desc)
		self.assertEqual(f24.IVA_MONTHLY[1], "6001")
		self.assertEqual(f24.IVA_MONTHLY[12], "6012")


class TestVat(unittest.TestCase):
	def test_payable(self):
		r = f24.vat_liquidation(1220, 400, 0)
		self.assertEqual((r["pay"], r["credit_to_carry"]), (Dec("820.00"), 0))

	def test_credit(self):
		r = f24.vat_liquidation(100, 400, 50)
		self.assertEqual(r["credit_to_carry"], Dec("350.00"))
		self.assertEqual(r["pay"], 0)
		self.assertEqual(f24.f24_vat(3, 2025, r).rows, [])

	def test_below_minimum_is_carried(self):
		r = f24.vat_liquidation("25.81", 0)
		self.assertEqual((r["pay"], r["debt_to_carry"]), (0, Dec("25.81")))
		r = f24.vat_liquidation("25.82", 0)
		self.assertEqual(r["pay"], Dec("25.82"))

	def test_quarterly_surcharge_and_f24(self):
		r = f24.vat_liquidation(1000, 0, quarterly=True)
		self.assertEqual((r["surcharge"], r["pay"]), (Dec("10.00"), Dec("1010.00")))
		f = f24.f24_vat(2, 2025, r, quarterly=True)
		self.assertEqual(f.rows[0].tributo, "6032")
		self.assertEqual(f.payment_date, date(2025, 8, 20))
		self.assertEqual(f.validate(), [])

	def test_monthly_f24(self):
		f = f24.f24_vat(6, 2025, f24.vat_liquidation(500, 100))
		self.assertEqual((f.rows[0].tributo, f.rows[0].period, f.rows[0].debit), ("6006", "0006", Dec("400.00")))
		self.assertEqual(f.payment_date, date(2025, 7, 16))


if __name__ == "__main__":
	unittest.main(verbosity=1)

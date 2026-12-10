# Test standalone dell'Intrastat (solo libreria standard).
import csv
import io
import unittest
from decimal import Decimal as Dec

try:
	from erpnext.regional.italy.intrastat import Line, Report, line_from_row, money
except ImportError:  # esecuzione standalone senza Frappe
	from intrastat import Line, Report, line_from_row, money


def L(**o):
	d = dict(invoice="FT-1", partner_vat="DE123456789", partner_country="DE", cn8="84713000", value=Dec("1000"), net_mass_kg=Dec("2.5"), supplementary_qty=Dec(10), nature="11", delivery_terms="EXW", transport_mode="3", province="NO")
	d.update(o)
	return Line(**d)


class TestLine(unittest.TestCase):
	def test_valid(self):
		self.assertEqual(L().errors(), [])

	def test_errors(self):
		cases = {
			"nazione": L(partner_country="IT", partner_vat="IT01234567890"),
			"CN8": L(cn8="8471"),
			"partita IVA": L(partner_vat="123"),
			"incoerente": L(partner_vat="FR12345678901"),
			"valore": L(value=Dec(0)),
			"natura": L(nature="1"),
			"consegna": L(delivery_terms="ZZZ"),
			"trasporto": L(transport_mode="6"),
			"negative": L(net_mass_kg=Dec(-1)),
		}
		for frag, line in cases.items():
			with self.subTest(frag):
				self.assertTrue(any(frag.lower() in e.lower() for e in line.errors()), line.errors())

	def test_greece_vat_prefix_is_el(self):
		self.assertEqual(L(partner_country="GR", partner_vat="EL123456789").errors(), [])

	def test_northern_ireland_goods(self):
		self.assertEqual(L(partner_country="XI", partner_vat="XI123456789").errors(), [])


class TestReport(unittest.TestCase):
	def test_grouping_sums_same_key(self):
		r = Report("cessioni", 2025, 3, [L(invoice="A", value=Dec("100.10")), L(invoice="B", value=Dec("200.20"), net_mass_kg=Dec("1.5")), L(invoice="C", cn8="85171300")])
		g = r.grouped()
		self.assertEqual(len(g), 2)
		merged = [x for k, x in g if k[3] == "84713000"][0]
		self.assertEqual((merged["value"], merged["mass"], merged["invoices"]), (Dec("300.30"), Dec("4.0"), ["A", "B"]))
		self.assertEqual(r.total_value, Dec("1300.30"))

	def test_threshold(self):
		r = Report("acquisti", 2025, 1, [L(value=Dec("50000.01"))])
		self.assertTrue(r.exceeds(50000))
		self.assertFalse(r.exceeds("50000.01"))

	def test_csv_columns_and_rows(self):
		r = Report("cessioni", 2025, 3, [L(invoice="A"), L(invoice="B", partner_vat="FR12345678901", partner_country="FR")])
		rows = list(csv.reader(io.StringIO(r.to_csv()), delimiter=";"))
		self.assertEqual(rows[0][0], "modello")
		self.assertEqual(len(rows), 3)
		self.assertTrue(all(len(x) == len(rows[0]) for x in rows))
		self.assertEqual(rows[1][:4], ["INTRA-1", "2025", "3", "1"])
		self.assertEqual(rows[1][8], "1000.00")
		self.assertEqual(rows[1][9], "2.500")

	def test_kind_and_empty(self):
		with self.assertRaises(ValueError):
			Report("x", 2025, 1)
		self.assertEqual(Report("acquisti", 2025, 1).validate(), ["nessuna riga"])
		self.assertEqual(Report("acquisti", 2025, 1, [L()]).to_csv().count("\n"), 2)
		self.assertEqual(Report("acquisti", 2025, 1, [L()]).to_csv().split(";")[0], "modello")

	def test_money(self):
		self.assertEqual(money("1.005"), Dec("1.01"))


class TestRowMapping(unittest.TestCase):
	def test_row_to_line(self):
		ln = line_from_row({"invoice": "SI-1", "tax_id": "de 123456789", "country_code": "de", "customs_tariff_number": "8471.30.00", "base_net_amount": 1234.567, "total_weight": 3, "qty": 4})
		self.assertEqual((ln.partner_vat, ln.partner_country, ln.cn8, ln.value), ("DE123456789", "DE", "84713000", Dec("1234.57")))
		self.assertEqual(ln.errors(), [])

	def test_missing_data_is_reported_not_hidden(self):
		ln = line_from_row({"invoice": "SI-2", "tax_id": "", "country_code": "FR", "customs_tariff_number": "", "base_net_amount": 10})
		self.assertGreaterEqual(len(ln.errors()), 2)


if __name__ == "__main__":
	unittest.main()

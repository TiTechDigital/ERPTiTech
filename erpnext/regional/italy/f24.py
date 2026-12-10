"""Modello F24 (Sezione Erario) in Python puro: righe, compensazione, scadenze, prospetto CSV.

IMPORTANTE - cosa NON e' questo modulo:
  * non genera il file telematico dell'Agenzia delle Entrate (tracciato Entratel/F24 web): produce un
    prospetto di controllo con gli stessi dati, da riportare nel proprio home banking / Fisconline;
  * la tabella dei codici tributo e' un sottoinsieme dei piu' comuni e va verificata con le tabelle
    ufficiali in vigore: i codici cambiano con le risoluzioni dell'Agenzia delle Entrate.
"""
import csv
import io
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

TWO = Decimal("0.01")
IVA_MIN_VERSAMENTO = Decimal("25.82")  # sotto questa soglia l'IVA periodica si riporta al periodo dopo

_MESI = ["gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre", "ottobre", "novembre", "dicembre"]

TRIBUTI = {
	# ritenute alla fonte
	"1001": "Ritenute su retribuzioni, pensioni, trasferte, mensilita' aggiuntive e relativo conguaglio",
	"1040": "Ritenute su redditi di lavoro autonomo (arti e professioni)",
	"1038": "Ritenute su provvigioni (agenti, mediatori, rappresentanti, procacciatori)",
	"1019": "Ritenute su corrispettivi dal condominio per appalti e servizi",
	# IVA periodica mensile
	**{f"60{m:02d}": f"IVA mensile {_MESI[m - 1]}" for m in range(1, 13)},
	"6013": "IVA - acconto (versamento di dicembre)",
	# IVA trimestrale
	"6031": "IVA trimestrale - primo trimestre",
	"6032": "IVA trimestrale - secondo trimestre",
	"6033": "IVA trimestrale - terzo trimestre",
	"6099": "IVA - saldo annuale / quarto trimestre",
	"6035": "IVA trimestrale - acconto",
	# imposte sui redditi / IRAP
	"2001": "IRES - saldo",
	"2002": "IRES - primo acconto",
	"2003": "IRES - secondo acconto",
	"3800": "IRAP - saldo",
	"3812": "IRAP - primo acconto",
	"3813": "IRAP - secondo acconto",
	# bollo sulle fatture elettroniche
	"2521": "Imposta di bollo e-fatture - primo trimestre",
	"2522": "Imposta di bollo e-fatture - secondo trimestre",
	"2523": "Imposta di bollo e-fatture - terzo trimestre",
	"2524": "Imposta di bollo e-fatture - quarto trimestre",
	# camere di commercio
	"3850": "Diritto annuale CCIAA",
}

IVA_MONTHLY = {m: f"60{m:02d}" for m in range(1, 13)}
IVA_QUARTERLY = {1: "6031", 2: "6032", 3: "6033", 4: "6099"}
BOLLO_QUARTERLY = {1: "2521", 2: "2522", 3: "2523", 4: "2524"}


def money(v) -> Decimal:
	return Decimal(str(v or 0)).quantize(TWO, rounding=ROUND_HALF_UP)


def month_ref(month: int) -> str:
	"""Campo rateazione/mese di riferimento per un tributo mensile (formato '00MM')."""
	if not 1 <= int(month) <= 12:
		raise ValueError(f"mese non valido: {month}")
	return f"00{int(month):02d}"


def rate_ref(rata: int, totale: int) -> str:
	"""Rateazione 'NNRR' (rata n. NN di RR)."""
	if not (1 <= int(rata) <= int(totale) <= 99):
		raise ValueError(f"rateazione non valida: {rata}/{totale}")
	return f"{int(rata):02d}{int(totale):02d}"


@dataclass
class Row:
	tributo: str
	period: str  # rateazione / mese di riferimento, 4 cifre
	year: int
	debit: Decimal = Decimal(0)
	credit: Decimal = Decimal(0)

	def errors(self):
		out = []
		if not (isinstance(self.tributo, str) and self.tributo.isdigit() and len(self.tributo) == 4):
			out.append(f"codice tributo '{self.tributo}': servono 4 cifre")
		if not (isinstance(self.period, str) and self.period.isdigit() and len(self.period) == 4):
			out.append(f"rateazione/mese '{self.period}': servono 4 cifre")
		if not (isinstance(self.year, int) and 1990 <= self.year <= 2100):
			out.append(f"anno di riferimento non valido: {self.year}")
		if self.debit < 0 or self.credit < 0:
			out.append("importi negativi non ammessi")
		if self.debit and self.credit:
			out.append("una riga non puo' avere insieme debito e credito")
		if not self.debit and not self.credit:
			out.append("riga a zero")
		if self.debit != money(self.debit) or self.credit != money(self.credit):
			out.append("importi con piu' di 2 decimali")
		return out


@dataclass
class F24:
	rows: list = field(default_factory=list)
	taxpayer_tax_code: str = ""
	payment_date: date | None = None

	def add(self, tributo, period, year, debit=0, credit=0):
		self.rows.append(Row(str(tributo), str(period), int(year), money(debit), money(credit)))
		return self

	@property
	def total_debit(self):
		return sum((r.debit for r in self.rows), Decimal(0))

	@property
	def total_credit(self):
		return sum((r.credit for r in self.rows), Decimal(0))

	@property
	def balance(self):
		"""Saldo da versare: debiti meno crediti compensati."""
		return self.total_debit - self.total_credit

	def validate(self):
		errs = []
		if not self.rows:
			errs.append("F24 senza righe")
		for i, r in enumerate(self.rows, 1):
			errs += [f"riga {i}: {e}" for e in r.errors()]
		if self.balance < 0:
			errs.append(f"i crediti ({self.total_credit}) superano i debiti ({self.total_debit}): F24 non presentabile")
		if self.taxpayer_tax_code and not (
			len(self.taxpayer_tax_code) in (11, 16) and self.taxpayer_tax_code.isalnum()
		):
			errs.append("codice fiscale contribuente: 11 o 16 caratteri alfanumerici")
		return errs

	def unknown_tributes(self):
		return sorted({r.tributo for r in self.rows if r.tributo not in TRIBUTI})

	def to_csv(self) -> str:
		buf = io.StringIO()
		w = csv.writer(buf, delimiter=";", lineterminator="\n")
		w.writerow(["sezione", "codice_tributo", "rateazione_mese", "anno", "importi_a_debito", "importi_a_credito", "descrizione"])
		for r in self.rows:
			w.writerow(["ERARIO", r.tributo, r.period, r.year, f"{r.debit:.2f}", f"{r.credit:.2f}", TRIBUTI.get(r.tributo, "")])
		w.writerow(["TOTALE", "", "", "", f"{self.total_debit:.2f}", f"{self.total_credit:.2f}", f"saldo da versare {self.balance:.2f}"])
		return buf.getvalue()


# ---------------------------------------------------------------- scadenze


def easter(year: int) -> date:
	"""Pasqua (algoritmo gregoriano anonimo)."""
	a, b, c = year % 19, year // 100, year % 100
	d, e = divmod(b, 4)
	f = (b + 8) // 25
	g = (b - f + 1) // 3
	h = (19 * a + b - d - g + 15) % 30
	i, k = divmod(c, 4)
	l = (32 + 2 * e + 2 * i - h - k) % 7
	m = (a + 11 * h + 22 * l) // 451
	month, day = divmod(h + l - 7 * m + 114, 31)
	return date(year, month, day + 1)


def italian_holidays(year: int) -> set:
	fixed = [(1, 1), (1, 6), (4, 25), (5, 1), (6, 2), (8, 15), (11, 1), (12, 8), (12, 25), (12, 26)]
	days = {date(year, m, d) for m, d in fixed}
	days.add(easter(year) + timedelta(days=1))  # Lunedi' dell'Angelo
	return days


def next_business_day(d: date) -> date:
	while d.weekday() >= 5 or d in italian_holidays(d.year):
		d += timedelta(days=1)
	return d


def monthly_due_date(month: int, year: int) -> date:
	"""Scadenza del versamento di ritenute/IVA mensile: il 16 del mese successivo, prorogata al giorno lavorativo."""
	y, m = (year + 1, 1) if month == 12 else (year, month + 1)
	return next_business_day(date(y, m, 16))


def quarterly_due_date(quarter: int, year: int) -> date:
	"""16 maggio, 20 agosto (proroga di legge), 16 novembre; il 4o trimestre confluisce nel saldo annuale (16 marzo)."""
	if quarter not in (1, 2, 3, 4):
		raise ValueError("trimestre non valido")
	if quarter == 4:
		return next_business_day(date(year + 1, 3, 16))
	return next_business_day(date(year, {1: 5, 2: 8, 3: 11}[quarter], 20 if quarter == 2 else 16))


# ---------------------------------------------------------------- costruttori


def f24_withholding(amounts_by_tributo: dict, month: int, year: int, taxpayer_tax_code: str = "") -> F24:
	"""F24 con le ritenute del mese: {codice_tributo: importo}. `year` e' l'anno di competenza."""
	f = F24(taxpayer_tax_code=taxpayer_tax_code, payment_date=monthly_due_date(month, year))
	for tributo, amount in sorted(amounts_by_tributo.items()):
		if money(amount):
			f.add(tributo, month_ref(month), year, debit=amount)
	return f


def vat_liquidation(vat_sales, vat_purchases, credit_brought_forward=0, quarterly=False, quarter_surcharge=Decimal("1")):
	"""Liquidazione IVA periodica.

	Ritorna dict: debito/credito del periodo, importo da versare, credito da riportare.
	Sotto 25,82 euro non si versa: l'importo si riporta come debito del periodo successivo.
	Per i trimestrali si aggiunge la maggiorazione dell'1%.
	"""
	vs, vp, cf = money(vat_sales), money(vat_purchases), money(credit_brought_forward)
	net = vs - vp - cf
	out = {"net": net, "pay": Decimal(0), "credit_to_carry": Decimal(0), "debt_to_carry": Decimal(0), "surcharge": Decimal(0)}
	if net <= 0:
		out["credit_to_carry"] = -net
	elif net < IVA_MIN_VERSAMENTO:
		out["debt_to_carry"] = net
	else:
		out["surcharge"] = money(net * Decimal(quarter_surcharge) / 100) if quarterly else Decimal(0)
		out["pay"] = net + out["surcharge"]
	return out


def f24_vat(period: int, year: int, liquidation: dict, quarterly=False, taxpayer_tax_code="") -> F24:
	"""F24 per l'IVA di un mese (1-12) o trimestre (1-4) a partire da `vat_liquidation`."""
	f = F24(taxpayer_tax_code=taxpayer_tax_code)
	if liquidation["pay"] > 0:
		if quarterly:
			if period not in IVA_QUARTERLY:
				raise ValueError("trimestre non valido")
			f.add(IVA_QUARTERLY[period], "0000", year, debit=liquidation["pay"])
			f.payment_date = quarterly_due_date(period, year)
		else:
			f.add(IVA_MONTHLY[period], month_ref(period), year, debit=liquidation["pay"])
			f.payment_date = monthly_due_date(period, year)
	return f

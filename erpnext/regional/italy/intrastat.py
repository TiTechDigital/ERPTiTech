"""Elenchi Intrastat (INTRA-1 cessioni / INTRA-2 acquisti di beni) in Python puro.

Cosa fa: valida le righe, le raggruppa come richiede l'elenco riepilogativo e produce un prospetto CSV
con le stesse colonne dei modelli.
Cosa NON fa: non genera il file telematico per il portale delle Dogane/Agenzia (tracciato ufficiale) e
non decide l'obbligo: soglie e periodicita' cambiano ogni anno, quindi sono parametri, non valori fissi.
Le tabelle (nazioni UE, modi di trasporto, Incoterms, nature della transazione) vanno riverificate con
quelle in vigore.
"""
import csv
import io
import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

TWO = Decimal("0.01")
EU_COUNTRIES = {
	"AT", "BE", "BG", "CY", "CZ", "DE", "DK", "EE", "ES", "FI", "FR", "GR", "HR", "HU", "IE", "LT", "LU",
	"LV", "MT", "NL", "PL", "PT", "RO", "SE", "SI", "SK",
}  # senza IT; XI (Irlanda del Nord) e' ammesso solo per le merci
GOODS_ONLY_COUNTRIES = {"XI"}
TRANSPORT_MODES = {"1": "Marittimo", "2": "Ferroviario", "3": "Stradale", "4": "Aereo", "5": "Postale", "7": "Installazioni fisse", "8": "Navigazione interna", "9": "Propulsione propria"}
INCOTERMS = {"EXW", "FCA", "FAS", "FOB", "CFR", "CIF", "CPT", "CIP", "DAP", "DPU", "DAT", "DDP"}
KINDS = {"cessioni": "INTRA-1", "acquisti": "INTRA-2"}


def money(v) -> Decimal:
	return Decimal(str(v or 0)).quantize(TWO, rounding=ROUND_HALF_UP)


@dataclass
class Line:
	invoice: str
	partner_vat: str  # partita IVA con prefisso paese, es. DE123456789
	partner_country: str  # ISO2
	cn8: str  # nomenclatura combinata, 8 cifre
	value: Decimal  # valore fatturato in EUR
	net_mass_kg: Decimal = Decimal(0)
	supplementary_qty: Decimal = Decimal(0)  # nell'unita' supplementare della voce, se richiesta
	nature: str = "11"  # natura della transazione (2 cifre)
	delivery_terms: str = ""  # Incoterms
	transport_mode: str = ""
	origin_country: str = ""  # paese di origine (acquisti) - ISO2
	province: str = ""  # provincia di origine (cessioni) o destinazione (acquisti)
	statistical_value: Decimal = Decimal(0)

	def errors(self, kind="cessioni"):
		out = []
		if self.partner_country == "IT" or not (
			self.partner_country in EU_COUNTRIES or self.partner_country in GOODS_ONLY_COUNTRIES
		):
			out.append(f"{self.invoice}: nazione partner '{self.partner_country}' non UE")
		if not re.fullmatch(r"\d{8}", self.cn8 or ""):
			out.append(f"{self.invoice}: codice CN8 '{self.cn8}' non valido (servono 8 cifre)")
		if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{2,12}", (self.partner_vat or "").replace(" ", "")):
			out.append(f"{self.invoice}: partita IVA partner '{self.partner_vat}' non valida")
		elif not self.partner_vat.upper().startswith(self.partner_country.replace("GR", "EL")):
			out.append(f"{self.invoice}: partita IVA {self.partner_vat} incoerente con la nazione {self.partner_country}")
		if self.value <= 0:
			out.append(f"{self.invoice}: valore non positivo")
		if self.net_mass_kg < 0 or self.supplementary_qty < 0:
			out.append(f"{self.invoice}: massa o quantita' negative")
		if not re.fullmatch(r"[1-9]\d", self.nature or ""):
			out.append(f"{self.invoice}: natura transazione '{self.nature}' non valida")
		if self.delivery_terms and self.delivery_terms.upper() not in INCOTERMS:
			out.append(f"{self.invoice}: condizioni di consegna '{self.delivery_terms}' sconosciute")
		if self.transport_mode and self.transport_mode not in TRANSPORT_MODES:
			out.append(f"{self.invoice}: modo di trasporto '{self.transport_mode}' non valido")
		if kind == "acquisti" and self.origin_country and not re.fullmatch(r"[A-Z]{2}", self.origin_country):
			out.append(f"{self.invoice}: paese di origine non valido")
		return out


@dataclass
class Report:
	kind: str  # "cessioni" | "acquisti"
	year: int
	period: int  # mese 1-12 (o trimestre se si usa periodicita' trimestrale)
	lines: list = field(default_factory=list)

	def __post_init__(self):
		if self.kind not in KINDS:
			raise ValueError("kind deve essere 'cessioni' o 'acquisti'")

	def validate(self):
		errs = []
		if not self.lines:
			errs.append("nessuna riga")
		for ln in self.lines:
			errs += ln.errors(self.kind)
		return errs

	def grouped(self):
		"""Una riga per (partner, nazione, natura, CN8, trasporto, consegna, origine, provincia)."""
		groups = {}
		for ln in self.lines:
			key = (ln.partner_vat.upper().replace(" ", ""), ln.partner_country, ln.nature, ln.cn8, ln.transport_mode, ln.delivery_terms.upper(), ln.origin_country, ln.province)
			g = groups.setdefault(key, {"value": Decimal(0), "mass": Decimal(0), "qty": Decimal(0), "stat": Decimal(0), "invoices": []})
			g["value"] += money(ln.value)
			g["mass"] += ln.net_mass_kg
			g["qty"] += ln.supplementary_qty
			g["stat"] += money(ln.statistical_value or ln.value)
			if ln.invoice not in g["invoices"]:
				g["invoices"].append(ln.invoice)
		return [(k, groups[k]) for k in sorted(groups)]

	@property
	def total_value(self):
		return sum((money(ln.value) for ln in self.lines), Decimal(0))

	def exceeds(self, threshold) -> bool:
		"""True se il totale del periodo supera la soglia (da leggere dalle disposizioni dell'anno)."""
		return self.total_value > money(threshold)

	def to_csv(self) -> str:
		head = ["modello", "anno", "periodo", "progressivo", "partita_iva_partner", "nazione", "natura_transazione", "cn8", "valore_eur", "massa_netta_kg", "unita_supplementari", "valore_statistico_eur", "modo_trasporto", "condizioni_consegna", "paese_origine", "provincia", "fatture"]
		buf = io.StringIO()
		w = csv.writer(buf, delimiter=";", lineterminator="\n")
		w.writerow(head)
		for i, (k, g) in enumerate(self.grouped(), 1):
			vat, country, nature, cn8, trans, terms, origin, prov = k
			w.writerow([KINDS[self.kind], self.year, self.period, i, vat, country, nature, cn8, f"{g['value']:.2f}", f"{g['mass'].quantize(Decimal('0.001')):.3f}", f"{g['qty'].quantize(Decimal('0.001')):.3f}", f"{g['stat']:.2f}", trans, terms, origin, prov, ",".join(g["invoices"])])
		return buf.getvalue()


def line_from_row(row: dict, kind: str = "cessioni") -> Line:
	"""Converte una riga estratta dal database (dict) in Line. Pura: non usa Frappe.

	Chiavi attese: invoice, tax_id, country_code, customs_tariff_number, base_net_amount,
	total_weight, qty, intrastat_nature, delivery_terms, transport_mode, origin_country, province.
	"""
	country = (row.get("country_code") or "").upper()
	return Line(
		invoice=row.get("invoice") or "",
		partner_vat=(row.get("tax_id") or "").replace(" ", "").upper(),
		partner_country=country,
		cn8=re.sub(r"\D", "", row.get("customs_tariff_number") or "")[:8],
		value=money(row.get("base_net_amount")),
		net_mass_kg=Decimal(str(row.get("total_weight") or 0)),
		supplementary_qty=Decimal(str(row.get("qty") or 0)),
		nature=str(row.get("intrastat_nature") or "11"),
		delivery_terms=(row.get("delivery_terms") or "").upper(),
		transport_mode=str(row.get("transport_mode") or ""),
		origin_country=(row.get("origin_country") or "").upper(),
		province=(row.get("province") or "").upper(),
	)

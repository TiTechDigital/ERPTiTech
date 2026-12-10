"""Ritenuta d'acconto e cassa previdenziale per la fattura elettronica italiana.

Modulo in Python puro (nessuna dipendenza da Frappe) cosi' si puo' testare da solo.

ATTENZIONE: le aliquote e le percentuali di imponibile delle regole qui sotto sono valori di
partenza indicativi. Vanno confermate col commercialista prima dell'uso, perche' cambiano con la
normativa. Le regole si possono sostituire passando una WithholdingRule propria.
"""
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

TWO = Decimal("0.01")
TIPO_RITENUTA = {"RT01", "RT02", "RT03", "RT04", "RT05", "RT06"}
CAUSALI_PAGAMENTO = set("ABCDEGHILMNOPQRSTUVWXY") | {"ZO"}


def money(value) -> Decimal:
	"""Arrotonda a 2 decimali, mezzo verso l'alto (come le fatture)."""
	return Decimal(str(value or 0)).quantize(TWO, rounding=ROUND_HALF_UP)


def rate_str(value) -> str:
	return f"{Decimal(str(value)).quantize(TWO, rounding=ROUND_HALF_UP):.2f}"


@dataclass(frozen=True)
class WithholdingRule:
	code: str  # identificativo interno
	label: str
	rate: Decimal  # aliquota della ritenuta, in %
	taxable_pct: Decimal  # % del compenso su cui si applica l'aliquota
	causale_pagamento: str  # codice CU / FatturaPA
	codice_tributo: str  # codice F24 per il versamento
	tipo_ritenuta: str = "RT01"  # RT01 persone fisiche, RT02 persone giuridiche


RULES = {
	r.code: r
	for r in (
		WithholdingRule("autonomo", "Lavoro autonomo professionale abituale", Decimal("20"), Decimal("100"), "A", "1040"),
		WithholdingRule("occasionale", "Prestazione di lavoro autonomo occasionale", Decimal("20"), Decimal("100"), "M", "1040"),
		WithholdingRule("agente_mono", "Provvigioni agente monomandatario", Decimal("23"), Decimal("20"), "Q", "1038"),
		WithholdingRule("agente_pluri", "Provvigioni agente plurimandatario", Decimal("23"), Decimal("50"), "R", "1038"),
		WithholdingRule("procacciatore", "Provvigioni procacciatore d'affari", Decimal("23"), Decimal("50"), "U", "1038"),
		WithholdingRule("appalto_condominio", "Corrispettivi da condominio per appalti e servizi", Decimal("4"), Decimal("100"), "ZO", "1019"),
	)
}


@dataclass(frozen=True)
class Cassa:
	"""Contributo previdenziale in fattura (cassa professionale, rivalsa INPS = TC22)."""

	tipo_cassa: str  # TC01..TC22
	rate: Decimal  # in %
	vat_rate: Decimal  # aliquota IVA applicata al contributo
	in_withholding_base: bool  # True: rientra nella base della ritenuta (es. rivalsa INPS 4%)
	natura: str = ""  # per IVA 0
	taxable_base: Decimal | None = None  # se None si usa l'imponibile della fattura


def compute(net_total, rule: WithholdingRule, casse=()):
	"""Calcola contributi, base e importo della ritenuta, totale da incassare.

	Ritorna un dizionario con tutti gli importi gia' arrotondati; vedi test per l'uso.
	"""
	net = money(net_total)
	contributi = []
	for c in casse:
		base = money(c.taxable_base if c.taxable_base is not None else net)
		importo = money(base * Decimal(str(c.rate)) / 100)
		iva = money(importo * Decimal(str(c.vat_rate)) / 100)
		contributi.append(
			{
				"tipo_cassa": c.tipo_cassa, "rate": Decimal(str(c.rate)), "base": base, "importo": importo,
				"vat_rate": Decimal(str(c.vat_rate)), "iva": iva, "ritenuta": c.in_withholding_base,
				"natura": c.natura,
			}
		)
	base_ritenuta = net + sum((c["importo"] for c in contributi if c["ritenuta"]), Decimal(0))
	imponibile_ritenuta = money(base_ritenuta * rule.taxable_pct / 100)
	importo_ritenuta = money(imponibile_ritenuta * rule.rate / 100)
	return {
		"net": net, "contributi": contributi, "base_ritenuta": base_ritenuta,
		"imponibile_ritenuta": imponibile_ritenuta, "importo_ritenuta": importo_ritenuta,
		"rule": rule, "totale_contributi": sum((c["importo"] for c in contributi), Decimal(0)),
	}


def vat_summary(net_by_rate, result):
	"""Aggiunge l'imponibile dei contributi alle righe riepilogo IVA con la stessa aliquota.

	`net_by_rate`: {aliquota(str|Decimal): imponibile}. Ritorna {aliquota: (imponibile, imposta)}.
	"""
	acc = {}
	for rate, base in net_by_rate.items():
		acc[Decimal(str(rate))] = money(base)
	for c in result["contributi"]:
		acc[c["vat_rate"]] = acc.get(c["vat_rate"], Decimal(0)) + c["importo"]
	return {r: (b, money(b * r / 100)) for r, b in sorted(acc.items())}


def document_total(result, vat_total, stamp=0):
	"""Totale documento (prima della ritenuta) e netto a pagare."""
	totale = result["net"] + result["totale_contributi"] + money(vat_total) + money(stamp)
	return totale, totale - result["importo_ritenuta"]


def to_template_data(result):
	"""Dati pronti per il template e-invoice.xml (stringhe gia' formattate)."""
	rule = result["rule"]
	if rule.tipo_ritenuta not in TIPO_RITENUTA:
		raise ValueError(f"TipoRitenuta non valido: {rule.tipo_ritenuta}")
	if rule.causale_pagamento not in CAUSALI_PAGAMENTO:
		raise ValueError(f"CausalePagamento non valida: {rule.causale_pagamento}")
	ritenute = []
	if result["importo_ritenuta"] > 0:
		ritenute.append(
			{
				"tipo": rule.tipo_ritenuta, "importo": f"{result['importo_ritenuta']:.2f}",
				"aliquota": rate_str(rule.rate), "causale": rule.causale_pagamento,
			}
		)
	casse = [
		{
			"tipo": c["tipo_cassa"], "al_cassa": rate_str(c["rate"]), "importo": f"{c['importo']:.2f}",
			"imponibile": f"{c['base']:.2f}", "aliquota_iva": rate_str(c["vat_rate"]),
			"ritenuta": c["ritenuta"], "natura": c["natura"],
		}
		for c in result["contributi"]
	]
	return {"ritenute": ritenute, "casse": casse}

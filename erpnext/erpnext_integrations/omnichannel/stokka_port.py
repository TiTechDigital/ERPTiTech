"""Invio delle vendite di cassa a Stokka (POST /integrations/titecherp/counter-sales).

Python puro: `post(path, body) -> dict` e' iniettato (in Frappe e' stokka._stokka). Il numero e'
deterministico, quindi rimandare la stessa vendita non la registra due volte in Stokka.
"""
import hashlib
import re

PATH = "/integrations/titecherp/counter-sales"


class CounterSaleError(Exception):
	pass


def sale_number(connection: str, sale_id: str) -> str:
	return "TP-" + hashlib.sha256(f"{connection}\0{sale_id}".encode()).hexdigest()[:32]


def build_body(connection, sale_id, lines):
	"""lines: [(sku, qty)] anche con SKU ripetuti: si sommano. Stokka vuole quantita' intere positive."""
	totals = {}
	for sku, qty in lines:
		if not sku or int(qty) != qty or qty <= 0:
			raise CounterSaleError(f"riga non valida: {sku!r} x {qty!r}")
		totals[sku] = totals.get(sku, 0) + int(qty)
	if not totals or len(totals) > 500:
		raise CounterSaleError("vendita vuota o con piu' di 500 articoli")
	return {"number": sale_number(connection, sale_id), "lines": [{"sku": s, "quantity": q} for s, q in sorted(totals.items())]}


def send(post, connection, sale_id, lines, ledger=None):
	"""Registra la vendita in Stokka. Ritorna {'shortfall': [...]}: pezzi che Stokka non aveva liberi.
	Se si passa il registro, chiude la prenotazione di cassa (`mark_booked`) dopo la risposta positiva."""
	body = build_body(connection, sale_id, lines)
	res = post(PATH, body)
	if res.get("number") != body["number"] or res.get("status") != "booked" or not re.fullmatch(r"TP-[a-f0-9]{32}", body["number"]):
		raise CounterSaleError("risposta inattesa da Stokka")
	if ledger is not None:
		for l in body["lines"]:
			ledger.mark_booked(f"pos:{sale_id}:{l['sku']}")
	return {"shortfall": res.get("shortfall", [])}

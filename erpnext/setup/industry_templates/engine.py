"""Modelli di settore (ingrosso, negozio, produzione, ...): validazione, pianificazione, localizzazione.

Python puro. La validazione confronta ogni modello con i file JSON dei DocType presenti in questo repository
(campi esistenti, valori Select ammessi, campi obbligatori, collegamenti), cosi' un modello sbagliato si scopre
nei test e non al primo cliente. Quello che NON si puo' provare qui e' l'inserimento reale nel database
(vedi apply.py).
"""
import glob
import json
import os
import re
from functools import lru_cache

HERE = os.path.dirname(os.path.abspath(__file__))
APP_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))  # .../erpnext
TEMPLATES_DIR = os.path.join(HERE, "templates")
LANGUAGES = ("it", "en")
LAYOUT = {"Section Break", "Column Break", "Tab Break", "HTML", "Button", "Heading", "Fold", "Image"}
NUMERIC = {"Int", "Float", "Currency", "Percent"}

# doctype -> campo che ne e' il nome; ordine di creazione (le dipendenze prima)
NAME_FIELD = {
	"UOM": "uom_name", "Item Group": "item_group_name", "Customer Group": "customer_group_name",
	"Supplier Group": "supplier_group_name", "Territory": "territory_name", "Price List": "price_list_name",
	"Mode of Payment": "mode_of_payment", "Payment Term": "payment_term_name", "Payment Terms Template": "template_name",
	"Item Attribute": "attribute_name", "Warehouse": "warehouse_name", "Workstation": "workstation_name",
	"Operation": "name", "Terms and Conditions": "title",
}
ORDER = list(NAME_FIELD)
TREE_PARENT = {"Item Group": "parent_item_group", "Customer Group": "parent_customer_group", "Supplier Group": "parent_supplier_group", "Territory": "parent_territory", "Warehouse": "parent_warehouse"}
# record che il wizard crea gia': i modelli possono riferirsi a loro
STANDARD = {
	"Item Group": {"All Item Groups", "Products", "Raw Material", "Services", "Sub Assemblies", "Consumable"},
	"Customer Group": {"All Customer Groups", "Individual", "Commercial", "Non Profit", "Government"},
	"Supplier Group": {"All Supplier Groups", "Services", "Local", "Raw Material", "Electrical", "Hardware", "Pharmaceutical", "Distributor"},
	"Territory": {"All Territories", "Rest Of The World"},
	"Warehouse Type": {"Transit"},
	"Currency": {"EUR"},
	"UOM": {"Nos", "Kg", "Unit", "Meter", "Litre", "Box", "Pair", "Set", "Hour", "Gram", "Pallet"},
}
# campi valorizzati da apply.py, quindi non obbligatori nel modello
APPLIER_FILLS = {"Warehouse": {"company", "parent_warehouse"}, "Price List": {"currency"}, "Item Group": {"parent_item_group"}, "Customer Group": {"parent_customer_group"}, "Supplier Group": {"parent_supplier_group"}, "Territory": {"parent_territory"}}
SETTINGS = {"Stock Settings", "Selling Settings", "Buying Settings", "Accounts Settings", "Manufacturing Settings"}
MAX_NAME = 140


class TemplateError(Exception):
	pass


def snake(doctype):
	return re.sub(r"[^a-z0-9]+", "_", doctype.lower()).strip("_")


@lru_cache(maxsize=None)
def meta(doctype):
	s = snake(doctype)
	paths = glob.glob(os.path.join(APP_ROOT, "*", "doctype", s, f"{s}.json"))
	if not paths:
		raise TemplateError(f"DocType '{doctype}' non trovato nel repository")
	j = json.load(open(paths[0], encoding="utf-8"))
	return {"raw": j, "fields": {f["fieldname"]: f for f in j["fields"] if f["fieldtype"] not in LAYOUT}, "single": bool(j.get("issingle"))}


# ---------------------------------------------------------------- localizzazione


def tr(value, lang):
	"""Stringa semplice o {'it': ..., 'en': ...}: risolve per lingua (ripiego: inglese)."""
	if isinstance(value, dict):
		return value.get(lang) or value.get("en")
	return value


def resolve(obj, lang):
	if isinstance(obj, dict) and set(obj) <= set(LANGUAGES) and obj:
		return tr(obj, lang)
	if isinstance(obj, dict):
		return {k: resolve(v, lang) for k, v in obj.items()}
	if isinstance(obj, list):
		return [resolve(v, lang) for v in obj]
	return obj


def pick_language(code):
	return "it" if (code or "").lower().startswith("it") else "en"


# ---------------------------------------------------------------- caricamento


@lru_cache(maxsize=None)
def load(template_id):
	if not re.fullmatch(r"[a-z_]{3,30}", template_id or ""):
		raise TemplateError("identificativo modello non valido")
	path = os.path.join(TEMPLATES_DIR, f"{template_id}.json")
	if not os.path.exists(path):
		raise TemplateError(f"modello '{template_id}' inesistente")
	return json.load(open(path, encoding="utf-8"))


def available():
	return sorted(os.path.splitext(f)[0] for f in os.listdir(TEMPLATES_DIR) if f.endswith(".json"))


# mappa dell'attivita' scelta nel wizard (persona_industry) -> modello
WIZARD_INDUSTRY = {
	"Manufacturing": "manufacturing", "Retail": "retail", "Wholesale / Distribution": "wholesale", "E-commerce": "ecommerce",
	"Services / Consulting": "services", "Technology / Software": "services", "Construction / Real Estate": "contractor",
	"Food & Beverage": "food",
}


def template_for_industry(industry):
	return WIZARD_INDUSTRY.get(industry)


# ---------------------------------------------------------------- validazione


def _all_values(rec, lang):
	return resolve(rec, lang)


def _check_value(doctype, fname, field, value, where, known, errs):
	ft = field["fieldtype"]
	if value is None:
		return
	if ft == "Check":
		if value not in (0, 1):
			errs.append(f"{where}.{fname}: Check deve essere 0 o 1")
	elif ft in NUMERIC:
		if isinstance(value, bool) or not isinstance(value, int | float):
			errs.append(f"{where}.{fname}: numero atteso, trovato {value!r}")
		elif ft == "Int" and int(value) != value:
			errs.append(f"{where}.{fname}: intero atteso")
	elif ft == "Select":
		opts = [o for o in (field.get("options") or "").split("\n")]
		if str(value) not in opts:
			errs.append(f"{where}.{fname}: '{value}' non e' tra le opzioni {opts}")
	elif ft == "Link":
		target = field.get("options")
		if not isinstance(value, str) or not value:
			errs.append(f"{where}.{fname}: collegamento vuoto")
		elif value not in known.get(target, set()) and value not in STANDARD.get(target, set()):
			errs.append(f"{where}.{fname}: '{value}' ({target}) non e' definito nel modello ne' standard")
	elif ft in ("Data", "Small Text", "Text", "Long Text", "Text Editor", "Select", "Code"):
		if not isinstance(value, str):
			errs.append(f"{where}.{fname}: testo atteso")
		elif ft == "Data" and len(value) > MAX_NAME:
			errs.append(f"{where}.{fname}: oltre {MAX_NAME} caratteri")


def _names(template, lang):
	known = {}
	for r in template.get("records", []):
		nf = NAME_FIELD.get(r["doctype"])
		if nf and nf in r.get("fields", {}):
			known.setdefault(r["doctype"], set()).add(tr(r["fields"][nf], lang))
	return known


def italian_payment_codes():
	"""Codici SDI dei metodi di pagamento, letti da regional/italy/__init__.py (unica fonte)."""
	import ast

	with open(os.path.join(APP_ROOT, "regional", "italy", "__init__.py"), encoding="utf-8") as fh:
		for node in ast.parse(fh.read()).body:
			if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "mode_of_payment_codes":
				return ast.literal_eval(node.value)
	raise TemplateError("mode_of_payment_codes non trovato in regional/italy")


# campi presenti solo sui siti italiani (campi personalizzati): DocType -> campo -> funzione che elenca i valori ammessi
ITALY_FIELDS = {"Mode of Payment": {"mode_of_payment_code": italian_payment_codes}}


def validate(template) -> list:
	"""Elenco di errori (vuoto = modello valido). Controlla entrambe le lingue."""
	errs = []
	tid = template.get("id", "?")
	for key in ("id", "version", "title", "description", "records"):
		if key not in template:
			errs.append(f"{tid}: manca '{key}'")
	for key in ("title", "description"):
		for lang in LANGUAGES:
			if not tr(template.get(key), lang) or not isinstance(template.get(key), dict) or lang not in template[key]:
				errs.append(f"{tid}.{key}: manca la lingua '{lang}'")
	for lang in LANGUAGES:
		known = _names(template, lang)
		seen = set()
		for i, rec in enumerate(template.get("records", [])):
			dt = rec.get("doctype")
			where = f"{tid}[{lang}].records[{i}] {dt}"
			if dt not in NAME_FIELD:
				errs.append(f"{where}: DocType non supportato")
				continue
			try:
				m = meta(dt)
			except TemplateError as e:
				errs.append(f"{where}: {e}")
				continue
			for fname, value in (rec.get("italy") or {}).items():
				allowed = ITALY_FIELDS.get(dt, {}).get(fname)
				if allowed is None:
					errs.append(f"{where}: campo italiano '{fname}' non previsto")
				elif value not in allowed():
					errs.append(f"{where}: {fname}={value!r} non e' un codice valido")
			fields = resolve(rec.get("fields", {}), lang)
			nf = NAME_FIELD[dt]
			name = fields.get(nf)
			if not name or not isinstance(name, str):
				errs.append(f"{where}: nome mancante ({nf})")
				continue
			where = f"{tid}[{lang}] {dt} '{name}'"
			if len(name) > MAX_NAME or re.search(r"[\\<>\"']|^\s|\s$", name):
				errs.append(f"{where}: nome non ammesso")
			if (dt, name.lower()) in seen:
				errs.append(f"{where}: duplicato")
			seen.add((dt, name.lower()))
			for fname, value in fields.items():
				if fname == nf and nf == "name":
					continue
				f = m["fields"].get(fname)
				if not f:
					errs.append(f"{where}: campo '{fname}' inesistente in {dt}")
					continue
				_check_value(dt, fname, f, value, where, known, errs)
			for fname, f in m["fields"].items():
				if f.get("reqd") and fname not in fields and f.get("default") in (None, "") and fname not in APPLIER_FILLS.get(dt, set()) and fname != nf and f["fieldtype"] not in ("Table",):
					errs.append(f"{where}: campo obbligatorio '{fname}' mancante")
			# tabelle figlie
			for tfield, rows in resolve(rec.get("children", {}), lang).items():
				tf = m["fields"].get(tfield)
				if not tf or tf["fieldtype"] not in ("Table", "Table MultiSelect"):
					errs.append(f"{where}: '{tfield}' non e' una tabella di {dt}")
					continue
				cm = meta(tf["options"])
				for j, row in enumerate(rows):
					for fname, value in row.items():
						cf = cm["fields"].get(fname)
						if not cf:
							errs.append(f"{where}.{tfield}[{j}]: campo '{fname}' inesistente in {tf['options']}")
						else:
							_check_value(tf["options"], fname, cf, value, f"{where}.{tfield}[{j}]", known, errs)
					for fname, cf in cm["fields"].items():
						if cf.get("reqd") and fname not in row and cf.get("default") in (None, ""):
							errs.append(f"{where}.{tfield}[{j}]: campo obbligatorio '{fname}' mancante")
			# gerarchia: il padre deve essere definito prima
			pf = TREE_PARENT.get(dt)
			if pf and fields.get(pf):
				before = {tr(r["fields"].get(NAME_FIELD[dt]), lang) for r in template["records"][:i] if r["doctype"] == dt}
				if fields[pf] not in STANDARD.get(dt, set()) and fields[pf] not in before:
					errs.append(f"{where}: il padre '{fields[pf]}' non e' definito prima")
		errs += _template_rules(template, lang)
	# impostazioni
	for dt, values in template.get("settings", {}).items():
		if dt not in SETTINGS:
			errs.append(f"{tid}.settings: '{dt}' non gestito")
			continue
		m = meta(dt)
		for fname, value in resolve(values, "en").items():
			f = m["fields"].get(fname)
			if not f:
				errs.append(f"{tid}.settings.{dt}: campo '{fname}' inesistente")
			else:
				_check_value(dt, fname, f, value, f"{tid}.settings.{dt}", {}, errs)
	return errs


def _template_rules(template, lang):
	errs = []
	for rec in template.get("records", []):
		if rec["doctype"] == "Payment Terms Template":
			rows = rec.get("children", {}).get("terms", [])
			total = sum(r.get("invoice_portion", 0) for r in rows)
			if abs(total - 100) > 0.001:
				errs.append(f"{template['id']}: '{tr(rec['fields']['template_name'], lang)}' somma al {total}% invece di 100%")
	return errs


# ---------------------------------------------------------------- pianificazione


def ordered_records(template, lang):
	"""Record risolti nella lingua, ordinati per dipendenza di DocType (stabile all'interno)."""
	recs = [dict(doctype=r["doctype"], fields=resolve(r.get("fields", {}), lang), children=resolve(r.get("children", {}), lang), italy=dict(r.get("italy", {}))) for r in template["records"]]
	return sorted(recs, key=lambda r: ORDER.index(r["doctype"]))


def plan(template, lang, exists):
	"""Cosa fare: [('insert'|'skip', doctype, nome, record)]. `exists(doctype, nome) -> bool`. Idempotente."""
	out = []
	for r in ordered_records(template, lang):
		name = r["fields"][NAME_FIELD[r["doctype"]]]
		out.append(("skip" if exists(r["doctype"], name) else "insert", r["doctype"], name, r))
	return out


def plan_settings(template, lang, current, defaults, fresh=False):
	"""Impostazioni da applicare. Su un sito in uso: solo dove il valore e' ancora quello predefinito del sistema
	(non si sovrascrive la scelta di una persona). Con `fresh=True` (wizard di primo avvio) si applica tutto: il wizard
	scrive di suo alcuni valori (FIFO, ordine cliente "No") che non sono una scelta; provato su un sito reale.
	`current(doctype, field)`, `defaults(doctype, field)`."""
	changes = []
	for dt, values in template.get("settings", {}).items():
		for fname, value in resolve(values, lang).items():
			cur, dflt = current(dt, fname), defaults(dt, fname)
			untouched = cur in (None, "") or str(cur) == str(dflt if dflt is not None else "")
			if fresh or untouched:
				if str(cur) != str(value):
					changes.append((dt, fname, value))
	return changes

# Modelli di settore (Industry templates)

Configurazioni di partenza per un nuovo cliente, in italiano e inglese:
`wholesale`, `retail`, `manufacturing`, `services`, `contractor`, `food`, `ecommerce`.

Ogni modello (`templates/*.json`) contiene gruppi articoli/clienti/fornitori, listini, UM, magazzini,
modalita' di pagamento, termini e modelli di pagamento, (retail) attributi, (manifattura) postazioni e
operazioni, testi di "Termini e condizioni" di esempio e le impostazioni consigliate.

## Come si applica
- Dal wizard di installazione: la scelta "attivita'" (`persona_industry`) e' mappata su un modello
  (`engine.WIZARD_INDUSTRY`); Healthcare, Education, Agriculture, Non Profit, Other: nessun modello.
- A mano: `erpnext.setup.industry_templates.apply.apply(template_id, company, language)`.
- Idempotente: salta cio' che esiste, non modifica ne' cancella nulla. Le impostazioni cambiano solo se il
  valore e' ancora quello predefinito (mai sopra una scelta della persona).

## Verifica
- `python3 test_industry_templates.py` (33 test, senza Frappe): ogni modello e' validato contro i JSON reali dei DocType
  (campi, opzioni Select, obbligatori, link, genitori, termini al 100%, codici SDI), con test che introducono errori
  apposta per provare che il validatore li trova.
- `bench --site <sito> run-tests --module erpnext.setup.industry_templates.test_apply` (5 test su un sito reale): tutti e 7
  i modelli, in italiano e inglese, si inseriscono senza errori e una seconda applicazione non crea nulla.
- Provato anche dal wizard di installazione su un sito ERPNext 17 (MariaDB): ha trovato e fatto correggere due difetti
  (le impostazioni non si applicavano perche' il wizard scrive FIFO/"No" prima del modello; i metodi di pagamento
  ricevevano tutti il codice e-fattura MP01-Contanti invece di MP05/MP12/MP08...).

## Comportamento
- Primo avvio (wizard): tutte le impostazioni del modello si applicano. Su un sito gia' in uso: solo quelle ancora al
  valore predefinito del sistema (non si distingue FIFO scelto da FIFO scritto dal wizard, quindi non si tocca).
- Applicare lo stesso modello in un'altra lingua crea anche i nomi nell'altra lingua (sono record diversi).
- I codici e-fattura dei metodi di pagamento si impostano solo se il sito ha il campo (localizzazione italiana).

## NON verificato
- I testi "Termini e condizioni" sono di esempio: vanno rivisti da un legale.
- Lotti/scadenze (food) vanno abilitati per singolo articolo.
- Il codice PayPal come MP08 (carta) e' una scelta ragionevole da confermare col commercialista.

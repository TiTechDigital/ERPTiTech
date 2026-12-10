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
`python3 test_industry_templates.py` (28 test, senza Frappe): ogni modello e' validato contro i JSON reali dei
DocType (campi, opzioni Select, obbligatori, link, genitori, termini al 100%), con test che introducono errori
apposta per provare che il validatore li trova.

## NON verificato
- `apply.py` e l'aggancio nel wizard non sono stati eseguiti in un sito Frappe (solo compilati): nessun
  inserimento reale su DB, comportamento di `Operation` con nome personalizzato da confermare.
- I testi "Termini e condizioni" sono di esempio: vanno rivisti da un legale.
- Lotti/scadenze (food) vanno abilitati per singolo articolo.

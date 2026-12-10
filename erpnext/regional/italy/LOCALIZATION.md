# Localizzazione italiana - stato di verifica

Test: `python3 test_<modulo>.py` da questa cartella (nessun Frappe richiesto).

| Area | File | Verificato qui | NON verificato |
|---|---|---|---|
| Piano dei conti standard (art. 2424/2425 c.c.) | `chart_of_accounts/verified/it_piano_dei_conti_standard.json`, `test_chart_of_accounts.py` | struttura, numerazione, tipi conto validi, nomi dei conti di default in italiano, unicita' | import reale in un sito Frappe; adeguamento al piano del proprio commercialista |
| Ritenuta d'acconto e cassa | `withholding.py`, `e-invoice.xml`, `test_withholding.py` | calcoli (autonomo, rivalsa INPS, cassa, agenti, condominio), XML valido contro lo schema FatturaPA 1.2.2 | aliquote/basi imponibili (indicative, da confermare), campi custom e `get_withholding_data` dentro Frappe |
| F24 | `f24.py`, `test_f24.py` | righe, compensazione, scadenze con festivita', liquidazione IVA, prospetto CSV | tracciato telematico AdE (non generato); tabella codici tributo (sottoinsieme, da riverificare) |
| Intrastat | `intrastat.py`, `intrastat_report.py`, `test_intrastat.py` | validazione righe, raggruppamento, CSV | tracciato di trasmissione ufficiale; query SQL in `intrastat_report.py` (mai eseguita su Frappe); soglie e periodicita' (parametri) |
| Registratore telematico | `fiscal_printer.py`, `test_fiscal_printer.py` | XML, parsing, HTTP contro un simulatore locale | nessun registratore reale: protocollo e codici vanno collaudati sul modello in uso |
| Invio all'SdI tramite intermediario (OpenAPI Invoice) | `../../erpnext_integrations/einvoice/`, `EINVOICE_COMPLIANCE.md` | client e logica con test senza rete; 12 tipi di fattura accettati dalla **sandbox**; token cifrato e fuori dai registri | esiti reali dell'SdI (solo `BOOKED` visto), conservazione 10 anni, fatture passive, registrazione/delega delle aziende, contratto art. 28 con l'intermediario |

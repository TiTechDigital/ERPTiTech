---
slug: italy-compliance
area: italy
order: 1
title_it: Fatturazione elettronica e adempimenti italiani
title_en: E-invoicing and Italian compliance
summary_it: Cosa include TiTechERP per l'Italia e, con onestà, cosa va ancora verificato.
summary_en: What TiTechERP includes for Italy and, honestly, what still needs checking.
old:
---
=== it
TiTechERP include strumenti per le regole italiane. Alcune parti sono state provate a fondo, altre vanno **verificate con il tuo commercialista** prima di affidarti a loro. Qui sotto è scritto chiaro.

## Piano dei conti standard
Un piano dei conti italiano con la struttura degli articoli 2424 e 2425 del codice civile, con i nomi dei conti in italiano. Si sceglie alla creazione dell'azienda. **Va adeguato al piano del tuo commercialista.**

## Fattura elettronica (FatturaPA)
Il modello XML genera il file della fattura secondo lo **schema ufficiale FatturaPA 1.2.2** (il file generato è controllato contro lo schema). Supporta codice destinatario e PEC, causale, rate di pagamento ed esigibilità IVA. **L'invio al Sistema di Interscambio** può partire da TiTechERP tramite un intermediario (vedi la guida *Inviare le fatture all'SdI*), oppure con il canale che usi (portale): in ogni caso TiTechERP prepara il file. L'invio con l'intermediario è provato solo in prova (sandbox).

## Ritenuta d'acconto e cassa previdenziale
Calcolo per professionisti, rivalsa INPS, cassa, agenti e condomini, riportato nel file XML. **Aliquote e basi imponibili sono indicative**: confermale con il commercialista.

## F24
Prospetto con righe, compensazioni, scadenze (con le festività) e liquidazione IVA, esportabile in CSV. **Non genera il file telematico** per l'Agenzia delle Entrate e la tabella dei codici tributo è un sottoinsieme.

## Intrastat
Controllo delle righe, raggruppamento ed esportazione CSV. **Non genera il tracciato ufficiale di trasmissione**; soglie e periodicità vanno impostate.

## Registratore telematico
Adattatore per inviare i corrispettivi al registratore. È stato provato solo con un **simulatore**: va **collaudato sul modello reale** che usi prima di affidarti.

## Da sapere
- Il progetto tiene l'elenco di cosa è verificato e cosa no in `erpnext/regional/italy/LOCALIZATION.md`.
- Non è consulenza fiscale: per ogni adempimento decide il tuo commercialista.
=== en
TiTechERP includes tools for Italian rules. Some parts have been thoroughly tested, others must be **checked with your accountant** before you rely on them. It is written plainly below.

## Standard chart of accounts
An Italian chart of accounts with the structure of articles 2424 and 2425 of the civil code, with account names in Italian. It is chosen when the company is created. **It must be adapted to your accountant's chart.**

## E-invoicing (FatturaPA)
The XML template generates the invoice file according to the **official FatturaPA 1.2.2 schema** (the generated file is checked against the schema). It supports recipient code and PEC, reason, payment instalments and VAT chargeability. **Sending to the Sistema di Interscambio** can start from TiTechERP through a provider (see the guide *Sending invoices to the SdI*), or through the channel you use (portal): either way TiTechERP prepares the file. Sending through the provider has been tried in the sandbox only.

## Withholding tax and pension fund
Calculation for professionals, INPS surcharge, pension fund, agents and condominiums, carried into the XML file. **Rates and taxable bases are indicative**: confirm them with your accountant.

## F24
A statement with lines, offsets, due dates (with holidays) and the VAT settlement, exportable to CSV. **It does not generate the electronic file** for the Revenue Agency and the tax-code table is a subset.

## Intrastat
Line checks, grouping and CSV export. **It does not generate the official transmission format**; thresholds and periodicity must be set.

## Fiscal printer
An adapter to send daily takings to the printer. It has only been tested with a **simulator**: it must be **tested on the real model** you use before you rely on it.

## Good to know
- The project keeps the list of what is verified and what is not in `erpnext/regional/italy/LOCALIZATION.md`.
- This is not tax advice: your accountant decides for every obligation.

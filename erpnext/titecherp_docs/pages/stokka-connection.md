---
slug: stokka-connection
area: integrations
order: 1
title_it: Stokka Connection (magazzino collegato)
title_en: Stokka Connection (linked warehouse)
summary_it: Collegare TiTechERP a Stokka WMS: articoli, giacenze e spedizioni.
summary_en: Link TiTechERP to Stokka WMS: items, stock and shipments.
old:
---
=== it
**Stokka** è il software di magazzino di TiTech Digital. **Stokka Connection** lo collega a TiTechERP.

## Chi fa cosa
- **TiTechERP** possiede codici, nomi e unità degli articoli che scegli di sincronizzare.
- **Stokka** riporta le quantità in magazzino e prepara gli ordini.
- I saldi di Stokka in TiTechERP sono **dati di riferimento**: solo la conferma di un normale *Documento di trasporto* scala la giacenza nella contabilità di magazzino.

## Come si collega
1. In **Stokka**, da amministratore: *Impostazioni → Integrazioni → Collega TiTechERP*. Scegli il magazzino e dai un nome stabile al sito ERP.
2. Copia **ID connessione**, **token API** e **segreto del webhook** (si vedono una volta sola) in **Stokka Connection → Nuovo** in TiTechERP.
3. Inserisci l'indirizzo HTTPS dell'API di Stokka, scegli azienda e magazzino ERP, attiva e salva.
4. Per un ERP senza indirizzo raggiungibile da internet, lascia vuoto il webhook: il recupero programmato controlla da solo le spedizioni.

## Cosa si fa
- **Articoli e giacenze:** aggiungi gli articoli da sincronizzare e usa *Sincronizza articoli e giacenze*. Si ripete ogni 15 minuti.
- **Ordini:** da un ordine di vendita confermato, *Stokka WMS → Invia a Stokka*. Quando Stokka spedisce, TiTechERP prepara una **bozza di Documento di trasporto** che controlli e confermi.

## Limiti attuali
Sono coperte le **spedizioni complete da un solo magazzino per ordine** e gli articoli **senza lotti o serie**. Spedizioni parziali, articoli con lotti o serie, resi e annullamento automatico hanno bisogno di flussi propri. Per annullare un ordine prima della spedizione, annulla prima l'evasione in Stokka.
=== en
**Stokka** is TiTech Digital's warehouse software. **Stokka Connection** links it to TiTechERP.

## Who does what
- **TiTechERP** owns the codes, names and units of the items you choose to sync.
- **Stokka** reports warehouse quantities and prepares orders.
- Stokka's balances in TiTechERP are **reference data**: only submitting a regular *Delivery Note* deducts stock in the stock ledger.

## How to link
1. In **Stokka**, as an admin: *Settings → Integrations → Connect TiTechERP*. Choose the warehouse and give the ERP site a stable name.
2. Copy the **connection ID**, **API token** and **webhook signing secret** (shown only once) into **Stokka Connection → New** in TiTechERP.
3. Enter the HTTPS address of the Stokka API, choose the ERP company and warehouse, enable and save.
4. For an ERP with no address reachable from the internet, leave the webhook blank: scheduled recovery checks shipments by itself.

## What you do
- **Items and stock:** add the items to sync and use *Sync Items and Stock*. It repeats every 15 minutes.
- **Orders:** from a submitted sales order, *Stokka WMS → Send to Stokka*. When Stokka ships, TiTechERP prepares a **draft Delivery Note** that you check and submit.

## Current limits
**Full shipments from one warehouse per order** and items **without batches or serials** are covered. Partial shipments, batch or serial items, returns and automatic cancellation need their own workflows. To cancel an order before shipment, cancel the fulfilment in Stokka first.

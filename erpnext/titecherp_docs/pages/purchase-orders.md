---
slug: purchase-orders
area: buying
order: 2
title_it: Richieste, offerte e ordini d'acquisto
title_en: Requests, quotations and purchase orders
summary_it: Dalla necessità di un materiale all'ordine al fornitore.
summary_en: From needing a material to ordering it from the supplier.
old: material-request, auto-creation-of-material-request, request-for-quotation, supplier-quotation, purchase-order
---
=== it
## Il percorso
**Richiesta di materiale → Richiesta di offerta → Offerta del fornitore → Ordine d'acquisto.** Non servono tutti i passi: se sai già a chi ordinare, parti direttamente dall'ordine.

## Richiesta di materiale (Material Request)
Dice «mi serve questo». Si crea a mano oppure in automatico (vedi sotto). Dalla richiesta crei la richiesta di offerta o l'ordine d'acquisto.

## Riordino automatico
Su un articolo puoi indicare, per magazzino, un **livello di riordino** e una quantità: quando la giacenza scende sotto il livello, il sistema crea da solo una richiesta di materiale (serve lo scheduler attivo).

## Richiesta di offerta (RFQ) e offerta del fornitore
Con la **richiesta di offerta** chiedi il prezzo a più fornitori. Le risposte si registrano come **offerta del fornitore (Supplier Quotation)**; confrontale e crea l'ordine dalla migliore.

## Ordine d'acquisto (Purchase Order)
Conferma al fornitore cosa compri, a che prezzo e per quando. Da qui crei la ricevuta di merce e la fattura d'acquisto.

## Da sapere
- Controlla la data di consegna richiesta: è quella che usa il sistema per la pianificazione.
- Un ordine confermato non si modifica: si annulla e si corregge.
=== en
## The path
**Material Request → Request for Quotation → Supplier Quotation → Purchase Order.** You do not need every step: if you already know who to order from, start straight from the order.

## Material Request
Says "I need this". It is created by hand or automatically (see below). From the request you create the request for quotation or the purchase order.

## Automatic reordering
On an item you can set, per warehouse, a **reorder level** and a quantity: when stock drops below the level, the system creates a material request by itself (the scheduler must be on).

## Request for Quotation (RFQ) and Supplier Quotation
With the **RFQ** you ask several suppliers for a price. Their answers are recorded as **Supplier Quotations**; compare them and create the order from the best one.

## Purchase Order
Confirms to the supplier what you buy, at what price and by when. From here you create the goods receipt and the purchase invoice.

## Good to know
- Check the required delivery date: it is what the system uses for planning.
- A submitted order is not edited: cancel it and fix it.

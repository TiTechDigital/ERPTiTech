---
slug: bill-of-materials
area: manufacturing
order: 1
title_it: Distinta base
title_en: Bill of materials
summary_it: Di cosa è fatto un prodotto: materiali, operazioni e distinte a più livelli.
summary_en: What a product is made of: materials, operations and multi-level BOMs.
old: bill-of-materials, managing-multi-level-bom, bom-update-tool
---
=== it
La **distinta base (BOM)** dice di cosa è fatto un prodotto finito: materiali, quantità e, se vuoi, operazioni e tempi.

## Come si fa
1. Crea gli articoli: materie prime e prodotto finito.
2. Cerca «BOM», scegli *Nuova* e seleziona il **prodotto finito** e la quantità prodotta.
3. Aggiungi i materiali con la quantità per unità prodotta.
4. Se vuoi il costo del lavoro, aggiungi le **operazioni** e la postazione (vedi [ordini di lavoro](/docs/work-orders)).
5. Conferma. Una distinta può essere quella **predefinita** dell'articolo.

## Distinte a più livelli
Un componente può avere a sua volta una distinta (un semilavorato). Nella riga del materiale puoi scegliere la sua distinta: così si costruisce un albero.

## Aggiornare i costi
Se i prezzi dei materiali cambiano, lo **strumento di aggiornamento distinte (BOM Update Tool)** ricalcola il costo; per sostituire un componente in tutte le distinte indica il vecchio e il nuovo.

## Da sapere
- Una distinta confermata non si modifica: se ne crea una nuova versione.
- Il costo della distinta è una stima: il costo vero lo fanno gli acquisti e la produzione.
=== en
The **Bill of Materials (BOM)** says what a finished product is made of: materials, quantities and, if you want, operations and times.

## How to
1. Create the items: raw materials and finished product.
2. Search for "BOM", choose *New* and select the **finished product** and the quantity produced.
3. Add the materials with the quantity per unit produced.
4. If you want labour cost, add the **operations** and the workstation (see [work orders](/docs/work-orders)).
5. Submit. A BOM can be the item's **default** one.

## Multi-level BOMs
A component can have its own BOM (a semi-finished item). On the material row you can choose its BOM: that builds a tree.

## Updating costs
If material prices change, the **BOM Update Tool** recalculates the cost; to replace a component in all BOMs, enter the old and the new one.

## Good to know
- A submitted BOM is not edited: create a new version.
- The BOM cost is an estimate: the real cost comes from purchases and production.

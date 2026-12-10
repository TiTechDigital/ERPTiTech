---
slug: stock-valuation
area: stock
order: 5
title_it: Valutazione delle scorte
title_en: Stock valuation
summary_it: Quanto vale il magazzino: FIFO, costo medio e cosa fa cambiare il valore.
summary_en: What the stock is worth: FIFO, moving average and what changes the value.
old: item-valuation-transactions, calculation-of-valuation-rate-in-fifo-and-moving-average
---
=== it
Il sistema tiene il **valore** di ogni articolo, oltre alla quantità. Il metodo si sceglie nelle impostazioni di magazzino e sull'articolo.

## FIFO
Il primo che entra è il primo che esce: la merce si scarica al costo dei carichi più vecchi. Il valore del magazzino segue i prezzi più recenti.

## Costo medio (Moving Average)
Ad ogni carico il costo unitario diventa la media tra il vecchio valore e quello nuovo. Si scarica sempre al costo medio del momento.

## Cosa fa cambiare il valore
- Acquisti, e le spese accessorie ripartite con il *Landed Cost Voucher*.
- Resi e correzioni di inventario.
- La produzione, che porta il costo dei materiali sul prodotto finito.

## Da sapere
- Se registri un documento con una data passata, il sistema **ricalcola** i valori dei movimenti successivi: può richiedere qualche minuto.
- Se una merce esce prima di entrare nel sistema (giacenza negativa), il valore è provvisorio: registra il carico mancante con la data giusta.
- Il valore del magazzino deve coincidere con il conto di magazzino in contabilità.
=== en
The system keeps the **value** of every item, as well as the quantity. The method is chosen in the stock settings and on the item.

## FIFO
First in, first out: goods are issued at the cost of the oldest receipts. The value of the stock follows the most recent prices.

## Moving Average
At every receipt the unit cost becomes the average of the old and new value. Goods are always issued at the current average cost.

## What changes the value
- Purchases, and extra costs spread with the *Landed Cost Voucher*.
- Returns and stock corrections.
- Manufacturing, which carries the cost of materials onto the finished product.

## Good to know
- If you record a document with a past date, the system **recalculates** the values of later movements: it can take a few minutes.
- If goods are issued before they enter the system (negative stock), the value is provisional: record the missing receipt with the right date.
- The stock value must match the inventory account in the books.

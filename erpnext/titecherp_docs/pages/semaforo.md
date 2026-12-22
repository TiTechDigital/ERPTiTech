---
slug: semaforo
area: sales
order: 7
title_it: Semaforo: quali ordini fanno guadagnare
title_en: Semaforo: which orders earn money
summary_it: Una luce rossa, gialla o verde sopra l'ordine, e una pagina che mostra quali clienti rendono davvero.
summary_en: A red, yellow or green light above the order, and a page that shows which customers really pay off.
old:
---
=== it
**Semaforo** è un programma separato che si collega all'ERP. Conta tutto quello che un ordine costa davvero: merce, lavoro in magazzino, corriere, resi e attesa del pagamento.

## Sull'ordine
Quando scrivi un preventivo o un ordine di vendita, in alto compare una luce:
- **verde**: l'ordine fa guadagnare;
- **giallo**: è al limite;
- **rosso**: è in perdita, con il consiglio per sistemarlo (per esempio l'ordine minimo).

Se un ordine è rosso, prima della conferma l'ERP chiede se vuoi accettarlo lo stesso. Puoi togliere la domanda nelle impostazioni.
Chi vende vede il colore e il consiglio, **mai i costi o i margini**. Le cifre le vede solo chi ha il ruolo **Semaforo Manager** o è amministratore.

## La pagina
Cerca «Semaforo» nella barra di ricerca e premi **Apri Semaforo**. Il collegamento vale una volta sola e per un minuto.

## Come si collega
1. Apri **Impostazioni Semaforo**.
2. Scegli l'azienda, scrivi l'indirizzo di Semaforo e la chiave condivisa.
3. Attiva, salva, premi **Prova il collegamento** e poi **Manda tutto adesso**.

Dopo, l'ERP manda le novità ogni ora e una copia completa ogni notte.

## Numeri più precisi
- **Tempi di magazzino**: se l'ordine passa da Stokka WMS, Semaforo usa i minuti di prelievo misurati, senza le pause. Il tempo è dell'ordine, mai di una persona.
- **Costo orario**: con **Prendi il costo orario da TiTech HR** arriva una sola media del reparto scelto in TiTech HR, arrotondata a 50 centesimi e solo se le persone sono almeno tre. Il titolare decide nella pagina se usarla.

## Il lunedì
Ogni lunedì mattina il titolare riceve per e-mail la settimana scorsa in poche righe: quanti ordini in perdita, quanto sono costati, da quali clienti iniziare.

## Perdite evitate
Semaforo conta una perdita evitata solo quando un ordine rosso è stato fermato alla conferma, o è rimasto rosso almeno 15 minuti, e poi è stato corretto e confermato. Conta la perdita fino a zero, non il guadagno in più.

## Da sapere
- Vengono mandati: consegne e fatture che scaricano il magazzino, con cliente, articoli, quantità, importi, costi, peso, trasporto e date di pagamento. Nient'altro.
- Il costo della merce è quello del registro di magazzino. Se un articolo non ha un costo, Semaforo lo dice e non inventa.
- Il trasporto pagato dal cliente si riconosce dalla descrizione o dal conto della riga (trasporto, spedizione, corriere…). L'imposta di bollo non viene contata.
- Il costo del corriere è quello della **Spedizione**, se c'è; altrimenti Semaforo lo stima dal peso e dalle tariffe che scrivi tu.
- Le vendite al banco (POS) e i clienti interni sono esclusi.
- Se Semaforo è spento, gli ordini si confermano come sempre.
=== en
**Semaforo** is a separate program connected to the ERP. It counts everything an order really costs: goods, warehouse work, courier, returns and the wait to be paid.

## On the order
While you write a quotation or a sales order, a light appears at the top:
- **green**: the order earns money;
- **yellow**: it is at the limit;
- **red**: it loses money, with advice on how to fix it (for example a minimum order).

If an order is red, the ERP asks whether you want to accept it anyway before submitting. You can turn the question off in the settings.
Salespeople see the colour and the advice, **never costs or margins**. Only the **Semaforo Manager** role and administrators see figures.

## The page
Search for "Semaforo" in the search bar and press **Open Semaforo**. The link works once and for one minute.

## How to connect it
1. Open **Semaforo Settings**.
2. Choose the company, enter the address of Semaforo and the shared key.
3. Enable it, save, press **Test The Connection** and then **Send Everything Now**.

Afterwards the ERP sends what is new every hour and a complete copy every night.

## More precise figures
- **Warehouse times**: if the order goes through Stokka WMS, Semaforo uses the measured picking minutes, without the pauses. The time belongs to the order, never to a person.
- **Hourly cost**: with **Take The Hourly Cost From TiTech HR** one average arrives for the department chosen in TiTech HR, rounded to 50 cents and only for three or more people. The owner decides on the page whether to use it.

## On Mondays
Every Monday morning the owner gets last week in a few lines by e-mail: how many orders lost money, how much they cost, which customers to start from.

## Losses avoided
Semaforo counts a loss as avoided only when a red order was stopped at confirmation, or stayed red for at least 15 minutes, and was then corrected and submitted. It counts the loss up to zero, not the profit on top.

## Good to know
- What is sent: deliveries and invoices that update stock, with customer, items, quantities, amounts, costs, weight, transport and payment dates. Nothing else.
- The cost of goods comes from the stock ledger. If an item has no cost, Semaforo says so and does not guess.
- Transport paid by the customer is recognised by the description or account of the row (transport, shipping, delivery…). Stamp duty is not counted.
- The courier's cost comes from the **Shipment**, if there is one; otherwise Semaforo estimates it from the weight and the rates you enter.
- Counter sales (POS) and internal customers are left out.
- If Semaforo is off, orders are submitted as usual.

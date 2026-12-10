---
slug: bank-feeds
area: integrations
order: 2
title_it: Collegamento bancario (in prova)
title_en: Bank connection (in testing)
summary_it: Importare i movimenti della banca per la riconciliazione. Per ora solo in prova.
summary_en: Import bank movements for reconciliation. For now in testing only.
old:
---
=== it
Il collegamento bancario importa i **movimenti** del conto per la **riconciliazione bancaria**, così non li ricopi a mano.

## A che punto è
> **Per ora è solo in prova.** Il collegamento funziona con una **banca simulata** (sandbox) e in sola lettura. L'accesso ai conti reali richiede una domanda di produzione al fornitore del servizio, che **non è ancora stata fatta**. Non usarlo ancora per i conti veri.

## Come funziona la prova
1. Su un **conto bancario (Bank Account)** attivo, collegato a un conto contabile, scegli *Collega banca simulata*.
2. Approva l'accesso a un conto simulato con movimenti registrati.
3. *Sincronizza movimenti*: vedi quanti movimenti sono arrivati, quanti sono doppioni e quanti scartati.
4. Se sincronizzi di nuovo, i movimenti già importati sono segnalati come doppioni e non si duplicano.
5. Quando il consenso scade, ricollega dalla stessa scheda.

## Da sapere
- Importa solo i movimenti **registrati** (accrediti e addebiti) con valuta uguale a quella del conto.
- **Non riconcilia da solo**: l'abbinamento ai documenti lo confermi tu nella *Riconciliazione bancaria*.
=== en
The bank connection imports the account's **movements** for **bank reconciliation**, so you do not copy them by hand.

## Where it stands
> **For now it is in testing only.** The connection works with a **simulated bank** (sandbox) and read-only. Access to real accounts requires a production application to the service provider, which **has not been made yet**. Do not use it for real accounts yet.

## How the test works
1. On an active **Bank Account** linked to a ledger account, choose *Connect Mock Bank*.
2. Approve access to a simulated account with booked movements.
3. *Sync movements*: you see how many movements arrived, how many are duplicates and how many were skipped.
4. If you sync again, movements already imported are flagged as duplicates and not repeated.
5. When consent expires, reconnect from the same page.

## Good to know
- It imports only **booked** movements (credits and debits) with the same currency as the account.
- It **does not reconcile by itself**: you confirm the match to documents in *Bank Reconciliation*.

---
slug: e-invoice-sdi
area: italy
order: 2
title_it: Inviare le fatture all'SdI
title_en: Sending invoices to the SdI
summary_it: Come collegare TiTechERP a un intermediario per inviare le fatture elettroniche e vedere l'esito.
summary_en: How to link TiTechERP to a provider to send e-invoices and see the delivery result.
old:
---
=== it
TiTechERP crea il file della fattura elettronica quando confermi una fattura di vendita italiana. Con questo collegamento il file può partire da solo verso il **Sistema di Interscambio (SdI)** passando da un intermediario, e sulla fattura vedi come è andata.

## Prima di cominciare
- Serve un account con l'intermediario (oggi: **OpenAPI Invoice**) e un **token** creato nella sua console.
- L'azienda che emette deve essere **registrata presso l'intermediario** con la sua partita IVA. Una fattura di un'azienda non registrata viene rifiutata con il messaggio dell'intermediario.
- Parti sempre dalla **prova (Sandbox)**: non invia nulla all'Agenzia delle Entrate. Per la prova usa dati inventati, non dati veri dei clienti.

## Impostazioni
Apri **Impostazioni fattura elettronica**:
1. Scegli l'ambiente **Sandbox**.
2. Incolla il **token**: viene salvato cifrato e non si rivede più.
3. Attiva la casella **Attivo** e salva.
4. Premi **Prova la connessione**: vedi le aziende registrate (partita IVA e nome).

## Inviare una fattura
- Apri una fattura di vendita confermata e usa **Fattura elettronica > Invia all'SdI**.
- Se attivi **Invia automaticamente alla conferma**, la fattura italiana parte da sola, in secondo piano.
- Lo stato compare sulla fattura: *Queued* (in coda), *Sent*, *Delivered* (consegnata), *Rejected* (scartata), *Not Delivered*, *Accepted*, *Refused*, *Error*. **Aggiorna stato di consegna** chiede l'esito all'intermediario; ogni 15 minuti lo fa anche il sistema per le fatture in attesa.

## Passare alla produzione
1. Fai registrare la tua azienda presso l'intermediario e crea un token di **produzione**.
2. Nelle impostazioni scegli **Production**, incolla il token, spunta **Conferma produzione** e salva.
3. Prima di usarla con clienti veri, fai controllare una fattura per ogni caso al tuo commercialista.

## Cosa succede se qualcosa non va
- **Scartata o errore:** la fattura mostra il messaggio ricevuto. Correggi i dati, rigenera il file e usa **Reinvia all'SdI**. Una fattura scartata dall'SdI si considera non emessa: va rinviata corretta nei termini di legge, che decide il tuo commercialista.
- **Intermediario non raggiungibile:** la fattura resta pronta, riprova più tardi.
- **Annullamento:** una fattura inviata davvero in produzione **non si annulla**: si emette una nota di credito.

## Privacy e limiti
- Il file della fattura contiene dati personali dei clienti. Questo collegamento non li scrive nei registri e non li invia ad altri che all'intermediario scelto.
- Non sono ancora gestiti: fatture dei fornitori, conservazione per 10 anni, registrazione automatica delle aziende presso l'intermediario, notifiche in tempo reale (si chiedono ogni 15 minuti).
- Gli stati che l'intermediario può restituire sono stati provati in prova solo per l'accodamento (*BOOKED*): il resto è interpretato dai nomi e va verificato con un invio reale.
- Non è consulenza fiscale: decide il tuo commercialista.
=== en
TiTechERP builds the e-invoice file when you submit an Italian sales invoice. With this link the file can go on its own to the **Sistema di Interscambio (SdI)** through a provider, and you see on the invoice how it went.

## Before you start
- You need an account with the provider (today: **OpenAPI Invoice**) and a **token** created in its console.
- The issuing company must be **registered with the provider** with its VAT number. An invoice of an unregistered company is refused with the provider's message.
- Always start with **Sandbox**: it sends nothing to the Agenzia delle Entrate. Use made-up data in the sandbox, not real customer data.

## Settings
Open **E-Invoice Settings**:
1. Choose the **Sandbox** environment.
2. Paste the **token**: it is stored encrypted and is never shown again.
3. Tick **Enabled** and save.
4. Press **Test Connection**: you see the registered companies (VAT number and name).

## Sending an invoice
- Open a submitted sales invoice and use **E-Invoice > Send to SdI**.
- If you switch on **Send Automatically on Submit**, Italian invoices go on their own, in the background.
- The status shows on the invoice: *Queued*, *Sent*, *Delivered*, *Rejected*, *Not Delivered*, *Accepted*, *Refused*, *Error*. **Refresh Delivery Status** asks the provider for the result; the system also does it every 15 minutes for pending invoices.

## Going to production
1. Get your company registered with the provider and create a **production** token.
2. In the settings choose **Production**, paste the token, tick **Confirm Production** and save.
3. Before using it with real customers, have your accountant check one invoice for each case.

## What if something goes wrong
- **Rejected or error:** the invoice shows the message received. Fix the data, regenerate the file and use **Send to SdI Again**. An invoice rejected by the SdI is treated as not issued: it must be sent again, corrected, within the legal deadlines, which your accountant decides.
- **Provider not reachable:** the invoice stays ready, try again later.
- **Cancelling:** an invoice really sent in production **cannot be cancelled**: issue a credit note.

## Privacy and limits
- The invoice file holds customers' personal data. This link does not write it in logs and sends it to nobody but the chosen provider.
- Not handled yet: supplier invoices, 10-year storage, automatic registration of companies with the provider, real-time notifications (asked every 15 minutes).
- The statuses the provider can return were seen in the sandbox only for queuing (*BOOKED*): the rest is read from the names and must be checked with a real submission.
- This is not tax advice: your accountant decides.

---
slug: backup-and-access
area: customize
order: 5
title_it: Backup, accesso aziendale e pulizia dei dati
title_en: Backups, company sign-in and data cleanup
summary_it: Dove stanno i backup, l'accesso con LDAP e come cancellare i dati di prova di un'azienda.
summary_en: Where backups are, LDAP sign-in and how to delete a company's test data.
old: dropbox-backup, ldap-integration, delete_company_transactions
---
=== it
## Backup
Il sistema fa un **backup** del database e dei file. Ripristinare un backup è un'operazione tecnica: chiedi a chi gestisce il server. Un backup che non si è mai provato a ripristinare non è un backup: chiedi una prova di ripristino su una copia. Puoi anche mandare una copia dei backup su **Dropbox** dalle sue impostazioni.

## Accesso aziendale (LDAP)
Se la tua azienda usa un elenco utenti centrale (Active Directory), l'**integrazione LDAP** permette di entrare con le stesse credenziali. Le impostazioni vanno fatte da chi conosce il server LDAP.

## Cancellare le transazioni di un'azienda
Se hai usato un'azienda per fare prove, lo strumento **Cancella le transazioni di un'azienda (Delete Company Transactions)** elimina tutti i documenti di quell'azienda, lasciando anagrafiche e impostazioni.

> **Attenzione:** l'operazione è definitiva. Falla **solo** su un'azienda di prova, e **solo dopo un backup**. Non usarla su dati veri.

## Da sapere
- Il backup contiene dati personali: custodiscilo con cura.
- Prima di operazioni grosse, fai sempre un backup.
=== en
## Backups
The system makes a **backup** of the database and files. Restoring a backup is a technical operation: ask whoever manages the server. A backup that has never been tested for restore is not a backup: ask for a restore test on a copy. You can also send a copy of the backups to **Dropbox** from its settings.

## Company sign-in (LDAP)
If your company uses a central user directory (Active Directory), the **LDAP integration** lets people sign in with the same credentials. The settings must be made by someone who knows the LDAP server.

## Deleting a company's transactions
If you used a company for tests, the **Delete Company Transactions** tool removes all documents of that company, leaving masters and settings.

> **Warning:** the operation is permanent. Do it **only** on a test company, and **only after a backup**. Do not use it on real data.

## Good to know
- A backup contains personal data: keep it safe.
- Before big operations, always make a backup.

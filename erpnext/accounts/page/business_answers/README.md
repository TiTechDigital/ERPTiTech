# Risposte in parole semplici (Business Answers)

Pannello `Accounts > Business Answers` (`/app/business-answers`) che risponde, senza costruire query, a:
**cosa devo pagare**, **cosa mi devono**, **cosa e' in ritardo**, **cosa scade a breve**, **cosa si vende**.
Si puo' anche scrivere la domanda con parole normali (italiano o inglese): "cosa devo pagare?",
"chi mi deve dei soldi", "fatture scadute", "what's selling?". Lingua = lingua dell'utente.

- `answers.py`: regole di calcolo e frasi, PURE (niente Frappe). Importi `Decimal`, mai float.
- `business_answers.py`: colla Frappe (legge fatture aperte, rate, righe di vendita rispettando i permessi).
- `business_answers.js/.json`: pagina.

## Come calcola
- **Debiti/crediti**: fatture registrate (docstatus 1) con residuo diverso da zero, importi in valuta aziendale
  (residuo x cambio). Usa le scadenze delle rate se coerenti con il residuo, altrimenti quella della fattura.
  Scade oggi = non in ritardo. Fasce 1-30, 31-60, 61-90, oltre 90.
- **Fatture bloccate (on hold)**: contate nel totale ma non come scadute ne' in scadenza (non si pagano finche' non si
  sbloccano); se la data di sblocco e' passata tornano normali. Compaiono in una riga a parte.
- **Note di credito e anticipi**: non si sottraggono ai debiti, hanno righe a parte. Gli anticipi sono i pagamenti/incassi
  non assegnati a fatture (Payment Entry con importo non allocato).
- **Libro mastro**: per chi puo' leggerlo e vede tutte le controparti, il saldo per controparte dal libro mastro e'
  confrontato con quello delle fatture e degli anticipi; le differenze (scritture di prima nota senza fattura)
  sono dette in chiaro, con le controparti coinvolte.
- **Cosa si vende**: righe di fatture di vendita, importo netto; confronto col periodo precedente di pari durata;
  in crescita/in calo (+-20%), non piu' venduti, quota sul totale, migliori clienti.
- **Domanda libera**: parole chiave, deterministico, senza servizi esterni. Riconosce refusi (es. "fornitoi"),
  periodi ("a novembre", "ultimi 7 giorni", "mese scorso", "quest'anno"...) e nomi ("quanto devo a Rossi Srl",
  "vendite di Articolo A questo mese", "clienti in ritardo"). Una parola generica ("cliente") non identifica nessuno.

## Permessi
Serve il permesso di lettura su Company, Sales Invoice e Purchase Invoice (ruoli Accounts User/Manager). Si applicano
i permessi per utente: chi e' limitato a certi clienti vede solo quelli (anche per anticipi e vendite) e non vede il
confronto col libro mastro. Provato su un sito reale con utenti Guest, Sales User, Accounts User, limitato per azienda
e limitato per cliente.

## Verifica
- `python3 test_answers.py` (60 test, valori calcolati a mano) e `node test_render.js` (grafica, con prova di escape HTML).
- `bench --site <sito> run-tests --module erpnext.accounts.page.business_answers.test_business_answers` (6 test su un
  sito Frappe reale: numeri, fatture bloccate, domanda su un fornitore, validazioni, permessi, testo con SQL).
- Provato su un sito ERPNext 17 (MariaDB) con fatture, rate, nota di debito, anticipi, scrittura senza fattura; pagina
  aperta in Chromium (login, pannello, domanda libera, suggerimenti, voce di menu "Business Answers" in Accounts).

## Limiti noti
- Legge fatture, pagamenti non assegnati e libro mastro per controparte; non e' un bilancio.
- Gli anticipi in valuta estera usano il cambio del pagamento: il caso e' coperto dal codice ma non da un test in valuta.
- La domanda libera non e' un modello linguistico: frasi molto diverse dagli esempi possono non essere capite (in quel caso
  mostra le domande possibili).
- Con molti migliaia di clienti/fornitori la lista nomi per il riconoscimento e' limitata ai primi 5000 per tipo.

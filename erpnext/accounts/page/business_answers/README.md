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
  Scade oggi = non in ritardo. Fasce 1-30, 31-60, 61-90, oltre 90. Note di credito non sommate ai debiti: riga a parte.
- **Cosa si vende**: righe di fatture di vendita, importo netto; confronto col periodo precedente di pari durata;
  in crescita/in calo (+-20%), non piu' venduti, quota sul totale, migliori clienti.
- **Domanda libera**: riconoscimento a parole chiave, deterministico, senza servizi esterni. Se non capisce, propone
  le domande possibili.

## Verifica
`python3 test_answers.py` (37 test, valori calcolati a mano) e `node test_render.js` (grafica, con prova di
escape dell'HTML).

## NON verificato
- `business_answers.py` e la pagina non sono stati eseguiti in un sito Frappe/browser reale (solo compilati e
  provati con stub); query e permessi vanno provati su un sito.
- Il pannello legge le fatture, non il libro mastro: non include anticipi o scritture contabili non collegate a fatture.
- Fatture "in sospeso" (on hold) sono incluse come debiti.
- La domanda libera e' a parole chiave, non un modello linguistico: frasi insolite possono non essere capite.

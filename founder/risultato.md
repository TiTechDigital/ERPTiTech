# Risultato del test da zero: Stokka WMS per piccola logistica e distribuzione (Nord-Ovest)

Mercato scelto da Claude in base a ciò che c'è: piccola logistica, 3PL e distributori con magazzino, 5-30 addetti, zona Novara/Nord-Ovest. Ingresso: Stokka WMS (79 EUR/mese per azienda, 600 EUR di avvio, palmari esclusi). ERP come secondo modulo.

## Verdetto: INCOMPLETO (non "Profittevole")
Mancano i costi reali (ore per cliente, costo del WMS su Vercel) e nessuna prova con clienti veri. Non lo dichiaro profittevole.

## Consiglio (3 lenti): 3 FUND IF, media 5,0/10
Offerta 5, Monopolio 4, Prodotto 6. Era 3,3 con "chiunque". Dettagli: `board.md`, `board/`.

## Panel di 20 compratori simulati: 0 comprano, 20 passano
- Motivi: fiducia 12 (nessun cliente di riferimento), abitudine 7 (Excel/gestionale attuale, paura della migrazione), bisogno 1.
- Cosa farebbe cambiare idea (ripetuto in quasi tutti): 2-3 clienti simili che si possono chiamare o visitare, prova gratuita sui propri dati senza i 600 EUR di avvio, assistenza telefonica, garanzia scritta sull'export dei dati se il fornitore sparisce, conferma scritta su DDT e fattura elettronica.
- Limite: compratori simulati, di solito troppo gentili. 0 su 20 è un segnale forte sulla mancanza di fiducia, non una previsione di vendite. Nel pitch ho scritto apertamente "non ci sono ancora clienti di riferimento".

## Prezzo (Van Westendorp sui 20): range accettabile circa 30-140 EUR/mese
- Troppo economico sotto circa 30, punto neutro circa 60, troppo caro sopra circa 140 (mediane: 25 / 50 / 120 / 200). 79 EUR sta dentro il range, sopra il punto neutro.
- Vedi `pricing-curve.md`. Il simbolo $ nel file è solo un'etichetta dello strumento: le risposte erano in euro al mese.
- Il test copre il WMS da solo; il prezzo ERP+WMS (149) non è stato misurato.

## Costi (unico dato verificato)
- Server ERP su AWS: istanza `m7i-flex.large` in eu-north-1, tariffa on-demand 0,10175 USD all'ora, circa 74 USD al mese (730 ore), più disco da 100 GB (non calcolato). Un server può ospitare più clienti, quindi il costo per cliente scende con il numero di clienti.
- NON noti: costo del WMS su Vercel, ore del fondatore per migrazione e assistenza di ogni cliente, costo di acquisizione. Servono per `/founder-cfo`.

## Cosa fare prima di spendere altro tempo (in ordine)
1. Trovare 3 piloti reali nel Nord-Ovest, anche gratis o scontati, in cambio di un caso scritto e una telefonata di referenza: è ciò che i compratori hanno chiesto più di tutto.
2. Offrire prova gratuita sui loro dati con migrazione inclusa e pagamento solo a migrazione riuscita, invece di 600 EUR subito.
3. Scrivere una garanzia: esportazione dei dati sempre possibile, prezzo bloccato per 3 anni, continuità se il fondatore non c'è.
4. Confermare per iscritto che DDT e fattura elettronica sono a norma (oggi non verificato: task #10 ancora aperto).
5. Misurare le ore reali per cliente e rifare `/founder-cfo`.

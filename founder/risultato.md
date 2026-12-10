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

---
# Aggiornamento: secondo panel con pitch "da vendita" (stessi 20 compratori, stesso seed)
Pitch (`pitch2.md`): prova gratuita sui dati del cliente, migrazione inclusa, nessun costo di avvio, paga solo se convince, 79 EUR/mese per azienda con prezzo bloccato 3 anni, export dati, assistenza diretta telefono ed email. Nessun cliente di riferimento inventato, nessuna promessa non verificata (fattura elettronica non dichiarata a norma).

- **Risultato: 6 comprano, 14 passano (30%)**, contro 0 su 20 del primo test. Limite: compratori simulati, di solito più gentili del vero; il 30% è un limite alto, non una previsione.
- Chi compra: soprattutto chi aveva già avuto preventivi WMS cari o vaghi (3 su 3), gli innovatori (2 su 2), responsabili di magazzino (43%) e 3PL (33%). I distributori con un gestionale già in uso comprano poco (14%).
- Chi non compra: abitudine (7: Excel/gestionale, paura di fermare il lavoro), fiducia (6: fornitore piccolo, preferiscono un nome grande), 1 non ne ha bisogno.
- Anche chi compra chiede: referenze, chiarezza su fattura elettronica e DDT, costo dei palmari, che i vecchi telefoni leggano i codici, e come riavere i dati se il fornitore chiude.
- Prezzo (`pricing-curve2.md`): range accettabile circa 26-150 EUR/mese, punto neutro circa 60; mediane 25 / 50 / 110 / 180. 79 EUR resta dentro.
- Conclusione: il modo di presentare conta molto (0% → 30%), ma la fiducia resta il tema. Servono 3 piloti reali con referenza, la conferma scritta su fattura elettronica/DDT e il prezzo dei palmari chiaro.

---
# Terzo test: pitch con Stokka Connection e le cose uniche (`pitch3.md`, stessi 20 compratori)
- Risultato: **4 comprano, 16 passano (20%)**, contro 6 su 20 del pitch senza Connection e 0 su 20 del primo. Con 20 compratori simulati la differenza tra 6 e 4 e' rumore: aggiungere funzioni non ha alzato la quota di chi compra.
- Comprano gli stessi del test precedente meno due (restano Ava, Selin, Priya, Isla): chi aveva preventivi cari e chi vuole la prova gratuita.
- Cio' che frena non e' la mancanza di funzioni: sono fiducia (fornitore di una sola persona, nessuna referenza), abitudine (Excel/gestionale) e paura della migrazione.
- Nuovo dato utile: **Stokka Connection funziona solo con TiTechERP.** Chi ha TeamSystem o Zucchetti (es. P009, P015, P002) non ci vede un vantaggio e chiede un collegamento con il proprio gestionale. Per loro Connection e' irrilevante o e' un punto debole.
- Conclusione: le cose uniche vanno usate come prove di serieta' (copertura completa, palmare offline, sicurezza documentata), ma non sostituiscono referenze, garanzia sui dati e conferma scritta su fattura elettronica e DDT.

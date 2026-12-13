# Invio fattura elettronica: verifica privacy (GDPR) e adempimenti

**Stato:** analisi tecnica scritta da uno sviluppatore con fonti pubbliche, del 10 dicembre 2026. **Non e' consulenza legale o fiscale e non sostituisce il parere del commercialista e di chi cura la privacy**: serve a sapere cosa chiedere. Le fonti sono in gran parte articoli di approfondimento, non la norma: ogni punto "da verificare" va confermato sulle pagine ufficiali dell'Agenzia delle Entrate e del Garante.

## 1. Chi fa cosa con i dati (GDPR)
| Soggetto | Ruolo probabile | Cosa serve |
|---|---|---|
| L'azienda che emette la fattura | titolare del trattamento | informativa ai clienti che cita l'invio all'SdI e l'intermediario; registro dei trattamenti (art. 30) |
| TiTech Digital (ERP in hosting) | responsabile del trattamento per i clienti dell'ERP | contratto o clausole art. 28 con ogni cliente |
| Intermediario (oggi OpenAPI Invoice) | responsabile / sub-responsabile | **accordo art. 28** firmato con l'intermediario e autorizzazione del titolare; verificare dove stanno i server e se i dati escono dallo Spazio economico europeo |
| Agenzia delle Entrate (SdI) | titolare per il proprio trattamento | nulla da firmare: va pero' citata nell'informativa |

**Da verificare:** il contratto di OpenAPI (accordo art. 28, sede dei server, sub-responsabili, tempi di conservazione dei file inviati, cancellazione alla chiusura). Non l'ho letto: le pagine non sono raggiungibili dall'ambiente di lavoro.

## 2. Cosa fa il software, cosa resta alle persone
| Tema | Nel software | Resta a voi |
|---|---|---|
| Token dell'intermediario | campo Password cifrato, mai mostrato, mai nei registri o negli errori (testato); solo System Manager e Accounts Manager | ruotare il token se esce da una persona o da un posto sbagliato; non incollarlo in chat o in email |
| Contenuto della fattura | non e' scritto nei registri; sul documento restano solo stato, identificativo dell'intermediario e messaggio (max 300 caratteri) | non inserire dati che non servono (art. 5 GDPR, minimizzazione) |
| Dati particolari (salute, ecc.) | nessun controllo | il Garante (provvedimento del 20 dicembre 2018) ha segnalato rischi sul trattamento di dati particolari nelle fatture e ha esteso l'esonero a tutti gli operatori sanitari: **chi tratta dati sanitari non deve usare questo invio senza parere specifico** |
| Prove | solo ambiente di prova per le verifiche; l'ambiente vero richiede una conferma esplicita | non usare dati veri di clienti nella sandbox |
| Cancellazione dei dati (art. 17) | non si cancellano le fatture nei termini di conservazione | la conservazione per obbligo di legge prevale sulla richiesta di cancellazione (art. 17.3.b): va scritto nell'informativa |
| Chi puo' inviare | permesso di conferma sulla fattura; impostazioni solo ai ruoli sopra | rivedere i ruoli assegnati |

## 3. Adempimenti fiscali: cosa copre il collegamento
| Tema | Stato | Fonte / nota |
|---|---|---|
| File FatturaPA 1.2.2 valido | si', controllato contro lo schema ufficiale su 12 tipi di fattura | test del progetto |
| Invio all'SdI tramite intermediario | provato **solo in sandbox**: 12 fatture accettate, stato "prenotata" | gli esiti reali (consegna, scarto) non sono stati visti |
| Fattura scartata | si considera non emessa: va rinviata corretta; si indica **5 giorni** dalla notifica di scarto e **12 giorni** dall'emissione per la trasmissione ordinaria | articoli di approfondimento e risposta dell'Agenzia n. 103/2024; **da verificare** con il commercialista come si combinano. Il software mostra lo scarto e permette il reinvio, **ma non calcola ne' avvisa le scadenze** |
| Annullamento | una fattura inviata davvero (produzione) non si annulla: nota di credito (bloccato nel software) | prassi |
| Conservazione per 10 anni | **non gestita a norma**: c'e' una copia di sicurezza non modificabile con impronta SHA-256 (non e' conservazione sostitutiva); la conservazione dell'intermediario, secondo la sua specifica, non e' ancora disponibile. nella configurazione di prova la conservazione dell'intermediario e' spenta | art. 2220 c.c. e art. 39 DPR 633/72; l'Agenzia offre un servizio gratuito di conservazione (15 anni secondo alcune fonti), **da controllare lo stato di adesione** nell'area riservata |
| Registrazione dell'azienda presso l'intermediario | **dal software** (pulsante Registra azienda); senza registrazione l'invio e' rifiutato | per conto di terzi puo' servire una **delega** del cliente all'intermediario: da verificare |
| Fatture dei fornitori (passive) | **gestite** (importazione ogni 15 minuti, bozza di fattura d'acquisto da controllare); richiedono il codice destinatario dell'intermediario registrato presso l'Agenzia e credito sul conto dell'intermediario | specifica Invoice API 1.9.1 |
| Copia al cliente privato (B2C) | non gestita | **da verificare** |
| Autofatture, bollo, split payment, esenzioni | il file e' prodotto e valido; la correttezza fiscale dei casi non e' verificata | commercialista |

## 4. Rischi aperti, in ordine
1. Accordo art. 28 con l'intermediario non verificato.
2. Nessuna prova con l'SdI vero: gli esiti reali sono interpretati dai nomi (`BOOKED` e' l'unico visto).
3. Conservazione a norma non coperta dal software.
4. Scadenze di reinvio non automatiche.
5. Registrazione e delega per le aziende clienti non automatizzate.

## 5. Prima di dire "fattura elettronica a norma" sul sito
- [ ] Accordo art. 28 con l'intermediario e verifica sede dei server.
- [ ] Una fattura per ogni caso (ordinaria, nota di credito, esente, bollo, split payment, estero) inviata in produzione per un'azienda registrata, con esito reale controllato dal commercialista.
- [ ] Decisione su conservazione (servizio dell'Agenzia o dell'intermediario).
- [ ] Informativa e registro dei trattamenti aggiornati.
- [ ] Procedura per scarto e reinvio nei termini.

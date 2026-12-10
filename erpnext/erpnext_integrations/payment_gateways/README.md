# Gateway di pagamento (Stripe, PayPal, SumUp) e abbinamento bancario

Moduli in Python puro, con test standalone (`python3 test_<modulo>.py` da questa cartella):

| Modulo | Cosa fa | Verificato |
|---|---|---|
| `webhooks.py` | firma Stripe (HMAC + tolleranza), firma PayPal (RSA, host del certificato, eta'), conferma SumUp via API | con firme costruite nei test, non con eventi reali |
| `events.py` | eventi Stripe/PayPal/SumUp -> `GatewayTx` (lordo, commissione, netto, riferimento fattura) | su JSON scritti dalla documentazione pubblica |
| `settlement.py` | quadratura del payout (netti = bonifico), scrittura in pareggio, ricerca del movimento bancario | numerica, testata |
| `bank_matcher.py` | abbinamento movimenti bancari / fatture: numeri scritti in modi diversi, pagamenti cumulativi, acconti, IBAN, mai due volte lo stesso residuo | testato su casi italiani |
| `frappe_glue.py` | webhook, Payment Entry, Journal Entry del payout, proposte di abbinamento | NON eseguito in Frappe |

## Limiti dichiarati
- Mai provato contro Stripe, PayPal o SumUp reali, nemmeno in sandbox; i campi seguono la documentazione pubblica.
  SumUp: il campo `fee_amount` delle transazioni e il formato degli avvisi vanno controllati sul proprio conto.
- La commissione Stripe non e' nell'evento di pagamento (sta nella balance transaction): arriva col payout.
- Nessuna chiamata automatica per scaricare i payout: `book_payout` riceve l'elenco delle transazioni da chi lo chiama.
- L'abbinamento bancario propone, non scrive; solo i casi `auto` (fiducia >= 0,90, unici, non parziali) sono pronti per essere
  riconciliati senza controllo, e il collegamento al Bank Reconciliation Tool non e' cablato.
- Fatturazione delle commissioni (IVA/reverse charge) non gestita: il conto commissioni e' un unico conto.

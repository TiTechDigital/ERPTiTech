---
slug: payment-gateways
area: accounting
order: 4
title_it: Pagamenti online (Stripe, PayPal e altri)
title_en: Online payments (Stripe, PayPal and others)
summary_it: Far pagare le fatture online e registrare l'incasso in automatico.
summary_en: Let customers pay invoices online and record the receipt automatically.
old: paypal-integration, razorpay-integration, stripe-integration
---
=== it
Un **gateway di pagamento** permette al cliente di pagare con carta o altri metodi da un link, e di far arrivare l'incasso nel sistema.

## Come si fa
1. Apri le impostazioni del gateway (per esempio *Stripe Settings* o *PayPal Settings*) e inserisci le chiavi che ti dà il fornitore del servizio. **Non condividere mai le chiavi segrete** in email o chat.
2. Crea un **conto gateway (Payment Gateway Account)** che lo collega al conto bancario dove arrivano i soldi.
3. Dalla fattura, *Crea → Richiesta di pagamento*: il cliente riceve il link.
4. Quando paga, il fornitore del servizio avvisa il sistema (**webhook**) e si registra il pagamento.

## Da sapere
- TiTechERP **verifica la firma** dei messaggi di Stripe, PayPal e SumUp prima di fidarsi di un avviso di pagamento.
- Prova prima con le chiavi di prova del fornitore del servizio.
- Alcuni gateway (per esempio Razorpay) sono pensati per mercati specifici: controlla che coprano il tuo paese.
- Le commissioni del gateway vanno registrate come spesa: chiedi al commercialista il conto da usare.
=== en
A **payment gateway** lets the customer pay by card or other methods from a link, and brings the receipt into the system.

## How to
1. Open the gateway settings (for example *Stripe Settings* or *PayPal Settings*) and enter the keys the service provider gives you. **Never share secret keys** in email or chat.
2. Create a **Payment Gateway Account** that links it to the bank account where the money arrives.
3. From the invoice, *Create → Payment Request*: the customer receives the link.
4. When they pay, the service provider notifies the system (**webhook**) and the payment is recorded.

## Good to know
- TiTechERP **verifies the signature** of Stripe, PayPal and SumUp messages before trusting a payment notice.
- Try first with the provider's test keys.
- Some gateways (for example Razorpay) are made for specific markets: check that they cover your country.
- Gateway fees should be recorded as an expense: ask your accountant which account to use.

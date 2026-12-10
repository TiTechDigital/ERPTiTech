# Negozio online e cassa sulla giacenza di Stokka

Moduli (Python puro, test standalone: `python3 test_<modulo>.py` da questa cartella):

- `availability.py` - registro delle disponibilita' con prenotazioni (niente vendite doppie tra web e cassa).
- `webshop.py` - firme webhook, ordini WooCommerce/Shopify, importazione idempotente con tentativi, invio giacenze.
- `pos.py` - vendite di cassa idempotenti (anche offline), IVA, resi, chiusura di giornata.
- `frappe_glue.py` - collegamento a Frappe: NON provato su un sito.

## Cosa NON e' fatto / non verificato
- Stokka non ha oggi un'API per registrare una vendita al banco: le uscite di cassa restano "da registrare"
  (`StockLedger.pending_booking()`) e vanno riportate in Stokka con una rettifica o un nuovo endpoint.
  Nel frattempo la giacenza condivisa usa il minore tra Stokka e Bin ERP, cosi' il web non vende il pezzo.
- Le forme dei JSON WooCommerce/Shopify seguono la documentazione pubblica, mai provate su un negozio reale.
- Nessuna chiamata verso le API dei negozi per spingere le giacenze: `StockPusher` calcola i blocchi, l'invio
  (`send`) e' da collegare al client del negozio.
- Nessun doctype: lo stato si ricava dal database (vedi `frappe_glue.py`).

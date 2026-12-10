# Negozio online e cassa sulla giacenza di Stokka

Moduli (Python puro, test standalone: `python3 test_<modulo>.py` da questa cartella):

- `availability.py` - registro delle disponibilita' con prenotazioni (niente vendite doppie tra web e cassa).
- `webshop.py` - firme webhook, ordini WooCommerce/Shopify, importazione idempotente con tentativi, invio giacenze.
- `pos.py` - vendite di cassa idempotenti (anche offline), IVA, resi, chiusura di giornata.
- `frappe_glue.py` - collegamento a Frappe: NON provato su un sito.

## Cosa NON e' fatto / non verificato
- Cassa -> Stokka: `stokka_port.py` usa il nuovo endpoint `POST /integrations/titecherp/counter-sales` del WMS,
  che esiste SOLO sul branch `claude/stokka-counter-sales` del repo WMS (testato con Postgres locale, non
  pubblicato su `main`). Finche' non e' in produzione, le uscite di cassa restano in `pending_booking()`.
  Il collegamento all'invio reale (`stokka._stokka`) e il richiamo dopo ogni vendita non sono ancora cablati in Frappe.
  La giacenza condivisa usa il minore tra Stokka e Bin ERP, cosi' il web non vende il pezzo nel frattempo.
- Le forme dei JSON WooCommerce/Shopify seguono la documentazione pubblica, mai provate su un negozio reale.
- Nessuna chiamata verso le API dei negozi per spingere le giacenze: `StockPusher` calcola i blocchi, l'invio
  (`send`) e' da collegare al client del negozio.
- Nessun doctype: lo stato si ricava dal database (vedi `frappe_glue.py`).

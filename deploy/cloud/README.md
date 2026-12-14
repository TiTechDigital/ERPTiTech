# TiTech Cloud: pagina d'ingresso

`cloud.titechdigital.it` mostra un modulo di accesso (nome utente e password) e, dopo l'accesso,
i pulsanti verso TiTechERP, TiTech HR e Stokka WMS. Ogni applicazione ha il suo login.

- `portal_server.py`: il servizio (solo libreria standard, porta 9091 su 127.0.0.1).
- `make_config.py`: crea `/etc/titech-portal/config.json` (hash PBKDF2 della password, chiave dei cookie) da un file di accessi. Non stampa segreti.
- `logo_*.b64`: i loghi incorporati nella pagina.
- `Caddyfile.erp`: il server web davanti (HTTPS automatico).
- Servizio systemd `titech-portal`, sul server ERP in `/opt/titech-portal`.
Dopo 5 tentativi sbagliati dallo stesso indirizzo l'accesso resta chiuso 15 minuti.

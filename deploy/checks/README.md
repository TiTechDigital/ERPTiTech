# Live checks

Run on the EC2 server. They read the scripts straight from GitHub, so no rebuild is needed.
Never paste tokens or secrets into chat.

Probe (confirms the python path):

    sudo docker exec titecherp-backend-1 bash -c 'ls /home/frappe/frappe-bench/env/bin/python'

Set `SITE` if your site is not `titecherp.localhost`, and `SITE_URL` to the public address
(e.g. https://clouderp.titechdigital.it) because the webhook test calls it from inside the container.

1. Bank auto-reconcile (rolls everything back):

    curl -fsSL https://raw.githubusercontent.com/TiTechDigital/ERPTiTech/production/deploy/checks/bank_auto_reconcile_check.py | sudo docker exec -i titecherp-backend-1 bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python -'

2. Stokka contract (no order created):

    curl -fsSL https://raw.githubusercontent.com/TiTechDigital/ERPTiTech/production/deploy/checks/stokka_contract_check.py | sudo docker exec -i -e SITE_URL=https://clouderp.titechdigital.it titecherp-backend-1 bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python -'

3. Order flow (creates a real Sales Order): send, ship it in Stokka, then check.

    curl -fsSL https://raw.githubusercontent.com/TiTechDigital/ERPTiTech/production/deploy/checks/stokka_order_flow.py | sudo docker exec -i -e STEP=send -e SITE_URL=https://clouderp.titechdigital.it titecherp-backend-1 bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python -'

    curl -fsSL https://raw.githubusercontent.com/TiTechDigital/ERPTiTech/production/deploy/checks/stokka_order_flow.py | sudo docker exec -i -e STEP=check -e SO=SAL-ORD-XXXX-00001 titecherp-backend-1 bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python -'

4. Automatic sending (creates two real test Sales Orders, turns automatic sending on for the test and restores it):

    curl -fsSL https://raw.githubusercontent.com/TiTechDigital/ERPTiTech/production/deploy/checks/stokka_auto_send_check.py | sudo docker exec -i titecherp-backend-1 bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python -'

    Run `stokka_order_flow.py` with `STEP=send` once first: it creates the test customer.

## All in one: pair, sync, send, ship, confirm

`connect_and_test.py` does the whole flow by script. It signs in to Stokka as an admin to approve the pairing
and to allocate, pick and ship the test order, so it needs that admin's sign-in. Type them into your own
terminal. They are never written to a file, never printed and never go anywhere except Stokka's own API.
If the account uses two-step sign-in, also set `STOKKA_MFA_CODE` to the current 6-digit authenticator code (pass it with `-e STOKKA_MFA_CODE` and `--preserve-env`) and run straight away: the code lasts about 30 seconds and can be used once.

    read -rp "Stokka company code: " STOKKA_COMPANY_CODE; read -rp "Stokka admin email: " STOKKA_EMAIL; read -rsp "Stokka password: " STOKKA_PASSWORD; echo
    export STOKKA_COMPANY_CODE STOKKA_EMAIL STOKKA_PASSWORD

    curl -fsSL https://raw.githubusercontent.com/TiTechDigital/ERPTiTech/production/deploy/checks/connect_and_test.py | sudo -E docker exec -i -e STOKKA_COMPANY_CODE -e STOKKA_EMAIL -e STOKKA_PASSWORD -e SITE_URL=https://clouderp.titechdigital.it titecherp-backend-1 bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python -'

It pairs (skipped if already paired), puts an item in the catalog and syncs, sends a test Sales Order, then
ships it in Stokka and confirms the draft Delivery Note. Receiving stock in Stokka is the one manual step: if
Stokka has no stock yet it stops with WAIT. After receiving stock, run it again with `-e PHASE=ship -e SO=<Sales Order>`.
Use `-e PHASE=connect` to only pair and sync. Clear the password afterwards with `unset STOKKA_PASSWORD`.

## A whole working day: `day_simulation.py`

Simulates one day of a logistics manager across the ERP and Stokka (no bank): goods in (Purchase Order,
Purchase Receipt, Stokka inbound), a sales rush (urgent order, unknown item, impossible quantity), the
warehouse floor (allocate, pick, ship, a cancellation), the manager's Delivery Note review and automatic
submit, invoices and cash payments, dashboards and reports, and an end-of-day check that ERP stock equals
Stokka stock and the accounts balance. Every step is isolated, so one failure never hides the rest.

Everything is tagged SIM (customers "SIM Customer n", items "SIM-ITEM-x"). It writes real data: take a backup
first. `-e SIM_ORDERS=30` for a busier day, `-e CLEANUP=1` to cancel the SIM documents afterwards,
`-e TRACE=1` to print a stack trace for any failed step. Sign-in variables as in the section above.

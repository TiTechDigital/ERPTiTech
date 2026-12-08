# Live checks

Run on the EC2 server. They read the scripts straight from GitHub, so no rebuild is needed.
Never paste tokens or secrets into chat.

Probe (confirms the python path):

    sudo docker exec titecherp-backend-1 bash -c 'ls /home/frappe/frappe-bench/env/bin/python'

Set `SITE` if your site is not `titecherp.localhost`, and `SITE_URL` to the public address
(e.g. https://13-51-168-179.sslip.io) because the webhook test calls it from inside the container.

1. Bank auto-reconcile (rolls everything back):

    curl -fsSL https://raw.githubusercontent.com/TiTechDigital/ERPTiTech/production/deploy/checks/bank_auto_reconcile_check.py | sudo docker exec -i titecherp-backend-1 bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python -'

2. Stokka contract (no order created):

    curl -fsSL https://raw.githubusercontent.com/TiTechDigital/ERPTiTech/production/deploy/checks/stokka_contract_check.py | sudo docker exec -i -e SITE_URL=https://13-51-168-179.sslip.io titecherp-backend-1 bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python -'

3. Order flow (creates a real Sales Order): send, ship it in Stokka, then check.

    curl -fsSL https://raw.githubusercontent.com/TiTechDigital/ERPTiTech/production/deploy/checks/stokka_order_flow.py | sudo docker exec -i -e STEP=send -e SITE_URL=https://13-51-168-179.sslip.io titecherp-backend-1 bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python -'

    curl -fsSL https://raw.githubusercontent.com/TiTechDigital/ERPTiTech/production/deploy/checks/stokka_order_flow.py | sudo docker exec -i -e STEP=check -e SO=SAL-ORD-XXXX-00001 titecherp-backend-1 bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python -'

4. Automatic sending (creates two real test Sales Orders, turns automatic sending on for the test and restores it):

    curl -fsSL https://raw.githubusercontent.com/TiTechDigital/ERPTiTech/production/deploy/checks/stokka_auto_send_check.py | sudo docker exec -i titecherp-backend-1 bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python -'

    Run `stokka_order_flow.py` with `STEP=send` once first: it creates the test customer.

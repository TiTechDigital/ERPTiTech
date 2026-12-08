# Customer provisioning

Three scripts, each safe to re-run. None of them prints a password.

| Script | What it does |
|---|---|
| `provision_customer.sh` | One command: backup, ERP site, company (tax ID, fiscal regime, address, fiscal year, chart of accounts), warehouse, Stokka account, pairing, smoke test, checklist. |
| `readiness_check.py` | Read-only checklist (PASS/FAIL/WARN with the fix). Run it any time on any site. |
| `import_data.py` | Items, customers, suppliers, opening stock from CSV/XLSX. Dry run by default; any error stops before writing. Templates in `templates/`. |
| `setup_company.py` | Used by the provisioner (empty site only). |

Stokka side (WMS repo): `cd apps/api && npm run onboard` (env `ONBOARD_SLUG, ONBOARD_NAME, ONBOARD_ADMIN_EMAIL, ONBOARD_PASSWORD`, owner DB url in `MIGRATION_DATABASE_URL`).

## 1. Check the current site (no changes)
```bash
curl -fsSL https://raw.githubusercontent.com/TiTechDigital/ERPTiTech/production/deploy/provision/readiness_check.py | sudo docker exec -i titecherp-backend-1 bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python -'
```

## 2. Import data
Copy the CSVs into the container (`sudo docker cp ./import titecherp-backend-1:/tmp/import`), then run `import_data.py` the same way with
`-e SITE=titecherp.localhost` (dry run), and again with `-e APPLY=1` to write.

## 3. New customer
```bash
export CUSTOMER=acme COMPANY_NAME="Acme Srl" ABBR=ACM TAX_ID=IT01234567890 ADDRESS_LINE1="Via Roma 1" CITY=Milano PINCODE=20100 \
  ADMIN_EMAIL=owner@acme.it SITE_NAME=acme.titecherp.it DB_ROOT_PASSWORD=...   # typed in your terminal
./provision_customer.sh
```
Credentials land in `./credentials/acme.txt` (mode 600). Opening stock imported into the ERP must also be received in Stokka (Inbound) so both agree.

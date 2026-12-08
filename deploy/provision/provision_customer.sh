#!/usr/bin/env bash
# One command to set up a new customer: ERP site + company + warehouse + Stokka account + pairing + smoke test.
# Run on the ERP server as a user that can use sudo/docker. Safe to re-run: finished steps are detected and skipped.
# Passwords are generated here, saved to ./credentials/<CUSTOMER>.txt (mode 600) and NEVER printed or sent anywhere else.
#
# Required env:  CUSTOMER (slug, a-z0-9-)  COMPANY_NAME  ABBR  TAX_ID  ADDRESS_LINE1  CITY  PINCODE  ADMIN_EMAIL  SITE_NAME (ERP site, e.g. acme.titecherp.it)
# Optional env:  PROVINCE  FISCAL_REGIME  COUNTRY(Italy) CURRENCY(EUR) CHART(Standard) WAREHOUSE_NAME  SITE_URL (public https address)
#                DB_ROOT_PASSWORD  MariaDB root password (needed to create a new site)
#                EXISTING_SITE=1  use SITE_NAME as is, skip site+company creation (first customer on the current server)
#                MIGRATION_DATABASE_URL + WMS_DIR  create the Stokka account here (WMS_DIR = checkout of the WMS repo with npm ci done)
#                STOKKA_MFA_CODE  only if the new Stokka admin has two-step sign-in
#                REF  git ref of the scripts (default production)  CONTAINER (titecherp-backend-1)
set -euo pipefail
: "${CUSTOMER:?}" "${COMPANY_NAME:?}" "${ABBR:?}" "${TAX_ID:?}" "${ADDRESS_LINE1:?}" "${CITY:?}" "${PINCODE:?}" "${ADMIN_EMAIL:?}" "${SITE_NAME:?}"
[[ "$CUSTOMER" =~ ^[a-z0-9-]{2,40}$ ]] || { echo "CUSTOMER must be 2-40 of a-z 0-9 -"; exit 1; }
CONTAINER=${CONTAINER:-titecherp-backend-1}
REF=${REF:-production}
RAW="https://raw.githubusercontent.com/TiTechDigital/ERPTiTech/$REF/deploy"
API_URL=${API_URL:-https://wms.titechdigital.it/api}
CRED="$(pwd)/credentials/$CUSTOMER.txt"
mkdir -p "$(dirname "$CRED")"; chmod 700 "$(dirname "$CRED")"
step() { printf '\n=== %s\n' "$*"; }
gen() { openssl rand -base64 24 | tr -d '/+=' | cut -c1-20; }
getcred() { [ -f "$CRED" ] && sed -n "s/^$1=//p" "$CRED" | head -1 || true; }
setcred() { grep -q "^$1=" "$CRED" 2>/dev/null || { umask 077; echo "$1=$2" >> "$CRED"; }; }
dexec() { sudo docker exec -i "$@"; }
pyrun() { # run a script from the repo inside the container with given env: pyrun URL VAR=val ...
  local url=$1; shift; local ea=(); for kv in "$@"; do ea+=(-e "$kv"); done
  curl -fsSL "$url" | dexec "${ea[@]}" "$CONTAINER" bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python -'
}

step "0/6 Backup (before anything is written)"
dexec "$CONTAINER" bash -c 'cd /home/frappe/frappe-bench && bench --site all backup' >/dev/null && echo "backup done"

ERP_ADMIN_PW=$(getcred ERP_ADMIN_PASSWORD); [ -n "$ERP_ADMIN_PW" ] || { ERP_ADMIN_PW=$(gen); setcred ERP_ADMIN_PASSWORD "$ERP_ADMIN_PW"; }
STOKKA_PW=$(getcred STOKKA_ADMIN_PASSWORD); [ -n "$STOKKA_PW" ] || { STOKKA_PW=$(gen)Aa1; setcred STOKKA_ADMIN_PASSWORD "$STOKKA_PW"; }
setcred ERP_SITE "$SITE_NAME"; setcred ADMIN_EMAIL "$ADMIN_EMAIL"; setcred STOKKA_COMPANY_CODE "$CUSTOMER"

if [ "${EXISTING_SITE:-0}" != 1 ]; then
  step "1/6 Create ERP site $SITE_NAME"
  if dexec "$CONTAINER" test -d "/home/frappe/frappe-bench/sites/$SITE_NAME"; then echo "site exists, skipping"; else
    : "${DB_ROOT_PASSWORD:?Set DB_ROOT_PASSWORD (the MariaDB root password from ~/frappe_docker/.env.titecherp: DB_PASSWORD)}"
    dexec -e PW="$ERP_ADMIN_PW" -e DBPW="$DB_ROOT_PASSWORD" "$CONTAINER" bash -c "cd /home/frappe/frappe-bench && bench new-site '$SITE_NAME' --admin-password \"\$PW\" --db-root-password \"\$DBPW\" --install-app erpnext --mariadb-user-host-login-scope='%'"
  fi
  step "2/6 Create company, fiscal year, address, tax data and warehouse"
  OUT=$(pyrun "$RAW/provision/setup_company.py" SITE="$SITE_NAME" COMPANY_NAME="$COMPANY_NAME" COMPANY_ABBR="$ABBR" ADMIN_EMAIL="$ADMIN_EMAIL" TAX_ID="$TAX_ID" \
    ADDRESS_LINE1="$ADDRESS_LINE1" CITY="$CITY" PINCODE="$PINCODE" PROVINCE="${PROVINCE:-}" FISCAL_REGIME="${FISCAL_REGIME:-RF01-Ordinario}" COUNTRY="${COUNTRY:-Italy}" \
    CURRENCY="${CURRENCY:-EUR}" CHART="${CHART:-Standard}" WAREHOUSE_NAME="${WAREHOUSE_NAME:-Main Warehouse}" || true)
  echo "$OUT" | grep -v '^WAREHOUSE=' || true
  if echo "$OUT" | grep -q "already has a company"; then echo "(company already set up, continuing)"; elif ! echo "$OUT" | grep -q '^OK '; then echo "Company setup failed"; exit 1; fi
else echo "(existing site: skipping site and company creation)"; fi
WAREHOUSE="${WAREHOUSE:-${WAREHOUSE_NAME:-Main Warehouse} - $ABBR}"

step "3/6 Create the Stokka account"
if [ -n "${MIGRATION_DATABASE_URL:-}" ] && [ -n "${WMS_DIR:-}" ]; then
  if [ "$(getcred STOKKA_ONBOARDED)" = 1 ]; then echo "already onboarded, skipping"; else
    ( cd "$WMS_DIR/apps/api" && ONBOARD_SLUG="$CUSTOMER" ONBOARD_NAME="$COMPANY_NAME" ONBOARD_ADMIN_EMAIL="$ADMIN_EMAIL" ONBOARD_PASSWORD="$STOKKA_PW" npm run -s onboard ) \
      && setcred STOKKA_ONBOARDED 1 || { echo "Stokka onboarding failed (see above)"; exit 1; }
  fi
else
  echo "SKIPPED: set MIGRATION_DATABASE_URL and WMS_DIR to create it here, or run on the Stokka side:"
  echo "  cd apps/api && ONBOARD_SLUG=$CUSTOMER ONBOARD_NAME='$COMPANY_NAME' ONBOARD_ADMIN_EMAIL=$ADMIN_EMAIL ONBOARD_PASSWORD=<12+ chars> npm run onboard"
  echo "Use the STOKKA_ADMIN_PASSWORD value from $CRED as ONBOARD_PASSWORD, then add the line STOKKA_ONBOARDED=1 to that file and run this script again."
  [ "$(getcred STOKKA_ONBOARDED)" = 1 ] || SKIP_STOKKA=1
fi

if [ "${SKIP_STOKKA:-0}" != 1 ]; then
  step "4/6 Pair ERP with Stokka and smoke test (catalog sync, order, ship, delivery note)"
  curl -fsSL "$RAW/checks/connect_and_test.py" | dexec -e SITE="$SITE_NAME" -e COMPANY="$COMPANY_NAME" -e WAREHOUSE="$WAREHOUSE" -e API_URL="$API_URL" \
    -e SITE_URL="${SITE_URL:-https://$SITE_NAME}" -e STOKKA_COMPANY_CODE="$CUSTOMER" -e STOKKA_EMAIL="$ADMIN_EMAIL" -e STOKKA_PASSWORD="$STOKKA_PW" \
    -e STOKKA_MFA_CODE="${STOKKA_MFA_CODE:-}" "$CONTAINER" bash -c 'cd /home/frappe/frappe-bench/sites && ../env/bin/python -' || { echo "Smoke test had failures (see above)"; SMOKE_FAIL=1; }
else step "4/6 Pairing and smoke test skipped (no Stokka account yet)"; fi

step "5/6 Setup checklist"
pyrun "$RAW/provision/readiness_check.py" SITE="$SITE_NAME" COMPANY="$COMPANY_NAME" WAREHOUSE="$WAREHOUSE" || READY_FAIL=1

step "6/6 Summary"
echo "Customer:     $CUSTOMER   Site: $SITE_NAME   Company: $COMPANY_NAME"
echo "Credentials:  $CRED  (keep private; hand over, then change on first login)"
[ "${SMOKE_FAIL:-0}" = 1 ] && echo "RESULT: smoke test FAILED"
[ "${READY_FAIL:-0}" = 1 ] && echo "RESULT: checklist has FAILs: fix them, then re-run the same command"
[ "${SKIP_STOKKA:-0}" = 1 ] && echo "RESULT: Stokka part still to do"
if [ "${SMOKE_FAIL:-0}" != 1 ] && [ "${READY_FAIL:-0}" != 1 ] && [ "${SKIP_STOKKA:-0}" != 1 ]; then echo "RESULT: customer is READY"; else exit 1; fi
[ "${EXISTING_SITE:-0}" = 1 ] || echo "Reminder: point DNS for $SITE_NAME to this server and add a Caddy host block for it (see deploy/Caddyfile)."

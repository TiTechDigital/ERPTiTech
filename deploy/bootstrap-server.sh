#!/usr/bin/env bash
# Runs ONCE ON THE NEW PRODUCTION EC2 SERVER (Ubuntu, as root). First publish only; later updates use deploy.sh.
# Usage:  FRAPPE_DOCKER_REF=<commit> ./bootstrap-server.sh <public-hostname>
# <public-hostname> must be a name Let's Encrypt accepts, e.g. 13-51-168-179.sslip.io. AWS hostnames (*.compute.amazonaws.com) are REFUSED.
# Ports 80 and 443 must already be open in the security group.
# You will be asked for the admin password. It is never written to Git or sent anywhere.
set -euo pipefail
DOMAIN="${1:?usage: bootstrap-server.sh <public-hostname>}"
: "${FRAPPE_DOCKER_REF:?set FRAPPE_DOCKER_REF to the frappe_docker commit that built your staging image}"
BRANCH="${BRANCH:-titecherp-staging}"
read -rsp "Choose the admin password for the new site: " ADMIN_PW; echo

apt-get update -y
apt-get install -y docker.io docker-compose-v2 git jq curl unzip
systemctl enable --now docker

mkdir -p /opt/titecherp-secrets /opt/titecherp-src
chmod 700 /opt/titecherp-secrets
[ -e /opt/titecherp-secrets/enable-banking.pem ] || { : > /opt/titecherp-secrets/enable-banking.pem; chmod 600 /opt/titecherp-secrets/enable-banking.pem; }

[ -d /opt/titecherp-src/ERPTiTech ] || git clone --branch "$BRANCH" https://github.com/TiTechDigital/ERPTiTech.git /opt/titecherp-src/ERPTiTech
[ -d /opt/titecherp ] || git clone https://github.com/frappe/frappe_docker.git /opt/titecherp
cd /opt/titecherp
git checkout "$FRAPPE_DOCKER_REF"
cp /opt/titecherp-src/ERPTiTech/deploy/{compose.override.yml,Caddyfile,deploy.sh} .

SHA="$(git -C /opt/titecherp-src/ERPTiTech rev-parse HEAD)"
jq --arg sha "$SHA" '.[0].branch = $sha' /opt/titecherp-src/ERPTiTech/deploy/apps.json > /tmp/apps.json
# Same build settings as the GitHub workflow. Compare with how you built staging.
docker build \
  --build-arg FRAPPE_BRANCH=develop --build-arg PYTHON_VERSION=3.14 --build-arg NODE_VERSION=24 \
  --build-arg APPS_JSON_BASE64="$(base64 -w0 /tmp/apps.json)" --build-arg CACHE_BUST="$SHA" \
  -f images/custom/Containerfile -t titecherp:"${SHA::12}" .

DB_PW="$(openssl rand -hex 16)"
cat > .env <<ENV
CUSTOM_IMAGE=titecherp
CUSTOM_TAG=${SHA::12}
PULL_POLICY=never
DB_PASSWORD=$DB_PW
SITE_DOMAIN=$DOMAIN
FRAPPE_SITE_NAME_HEADER=$DOMAIN
ENV
chmod 600 .env

COMPOSE="docker compose -p titecherp -f compose.yaml -f compose.mariadb.yaml -f compose.redis.yaml -f compose.override.yml --env-file .env"
$COMPOSE up -d
sleep 20
$COMPOSE exec -T backend bench new-site "$DOMAIN" \
  --mariadb-user-host-login-scope='%' \
  --db-root-password "$DB_PW" --admin-password "$ADMIN_PW" \
  --install-app erpnext --set-default
echo "Waiting for HTTPS (Caddy requests the certificate)..."
for i in $(seq 1 30); do curl -fsS "https://$DOMAIN/api/method/ping" && { echo; echo "LIVE: https://$DOMAIN"; exit 0; }; sleep 6; done
echo "Not reachable yet. Check: docker compose logs caddy"; exit 1

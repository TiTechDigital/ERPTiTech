#!/usr/bin/env bash
# Runs ON THE EC2 SERVER (as root, via AWS SSM). Usage: deploy.sh <image-tag> <site-name> <public-domain> <backup-bucket>
# Order: back up -> switch image -> migrate -> health check -> revert image on failure.
set -euo pipefail
TAG="$1"; SITE="$2"; DOMAIN="$3"; BUCKET="$4"
cd /opt/titecherp
COMPOSE="docker compose -p titecherp -f compose.yaml -f compose.mariadb.yaml -f compose.redis.yaml -f compose.override.yml --env-file .env"

PREV_TAG="$(grep '^CUSTOM_TAG=' .env | cut -d= -f2)"
echo "Current tag: $PREV_TAG -> new tag: $TAG"

echo "== 1. Backup (database and files) =="
$COMPOSE exec -T backend bench --site "$SITE" backup --with-files
LATEST="$($COMPOSE exec -T backend bash -c "ls -t sites/$SITE/private/backups | head -4" | tr -d '\r')"
$COMPOSE exec -T backend bash -c "cd sites/$SITE/private/backups && tar cf - $(echo $LATEST | tr '\n' ' ')" \
  | aws s3 cp - "s3://$BUCKET/$SITE/$(date -u +%Y%m%dT%H%M%SZ)-before-$TAG.tar"

echo "== 2. Switch image =="
REGISTRY="$(grep '^CUSTOM_IMAGE=' .env | cut -d= -f2 | cut -d/ -f1)"
aws ecr get-login-password | docker login --username AWS --password-stdin "$REGISTRY"
sed -i "s/^CUSTOM_TAG=.*/CUSTOM_TAG=$TAG/" .env
$COMPOSE pull
$COMPOSE up -d

echo "== 3. Migrate =="
if ! $COMPOSE exec -T backend bench --site "$SITE" migrate; then
  echo "MIGRATE FAILED. Reverting code to $PREV_TAG. The database is NOT auto-restored: restore the S3 backup if data looks wrong (see RUNBOOK.md)."
  sed -i "s/^CUSTOM_TAG=.*/CUSTOM_TAG=$PREV_TAG/" .env; $COMPOSE up -d; exit 1
fi

echo "== 4. Health check =="
for i in $(seq 1 20); do
  if curl -fsS "https://$DOMAIN/api/method/ping" | grep -q pong; then echo "Healthy. Deployed $TAG."; exit 0; fi
  sleep 6
done
echo "HEALTH CHECK FAILED. Reverting code to $PREV_TAG."
sed -i "s/^CUSTOM_TAG=.*/CUSTOM_TAG=$PREV_TAG/" .env; $COMPOSE up -d
exit 1

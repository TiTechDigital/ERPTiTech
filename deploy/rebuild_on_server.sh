#!/usr/bin/env bash
# Rebuild and switch the running ERP image, safely, in ONE command. Run on the ERP server, in ~/frappe_docker.
# Order: disk check -> database backup -> build -> switch -> migrate -> health check -> automatic rollback of the CODE if anything fails.
# Usage: ./rebuild_on_server.sh <commit-hash> [new-tag]       e.g. ./rebuild_on_server.sh a77471ac75 production-6
# Stops BEFORE touching the running ERP if the disk is too small or the build fails. The database is never restored automatically.
set -euo pipefail
COMMIT=${1:?Usage: $0 <commit-hash> [new-tag]}
TAG=${2:-production-$(date +%Y%m%d%H%M)}
SITE=${SITE:-titecherp.localhost}
CONTAINER=${CONTAINER:-titecherp-backend-1}
ENVF=.env.titecherp
MIN_GB=${MIN_GB:-12}
DC=(sudo docker compose -p titecherp --env-file "$ENVF" -f compose.yaml -f overrides/compose.mariadb.yaml -f overrides/compose.redis.yaml -f overrides/compose.noproxy.yaml -f compose.banking.yaml)
SERVICES=(backend frontend queue-short queue-long scheduler websocket)
cd "$(dirname "$(readlink -f "$0")")" 2>/dev/null || true
[ -f "$ENVF" ] || cd ~/frappe_docker
[ -f "$ENVF" ] || { echo "Run this in ~/frappe_docker"; exit 1; }
PREV=$(sed -n 's/^CUSTOM_TAG=//p' "$ENVF")
echo "Running now: titecherp:$PREV   New: titecherp:$TAG   Commit: $COMMIT"

echo "== 1/6 Disk space =="
avail() { df -BG --output=avail / | tail -1 | tr -dc 0-9; }
if [ "$(avail)" -lt "$MIN_GB" ]; then
  echo "Only $(avail)G free; cleaning build leftovers and unused images (the running image is kept)"
  sudo docker builder prune -af >/dev/null; sudo docker image prune -af >/dev/null
fi
[ "$(avail)" -ge "$MIN_GB" ] || { echo "STOP: still only $(avail)G free, need $MIN_GB G. Grow the disk (AWS console > Volumes > Modify, then growpart + resize2fs). Nothing was changed."; exit 1; }
echo "OK: $(avail)G free"

echo "== 2/6 Database backup =="
sudo docker exec "$CONTAINER" bash -c "cd /home/frappe/frappe-bench && bench --site '$SITE' backup" >/dev/null && echo "backup done"

echo "== 3/6 Build titecherp:$TAG (several minutes) =="
sudo docker buildx build --load --file images/custom/Containerfile --build-arg FRAPPE_BRANCH=develop --build-arg PYTHON_VERSION=3.14 --build-arg NODE_VERSION=24 \
  --build-arg CACHE_BUST="$COMMIT" --secret id=apps_json,src=apps.production.json --tag "titecherp:$TAG" . \
  || { echo "STOP: build failed. The running ERP was not touched."; exit 1; }

rollback() { echo "ROLLING BACK to titecherp:$PREV"; sed -i "s/^CUSTOM_TAG=.*/CUSTOM_TAG=$PREV/" "$ENVF"
  "${DC[@]}" up -d --no-deps --pull never "${SERVICES[@]}"; echo "Code rolled back. The database was NOT restored; check data before deciding to restore the backup."; }

echo "== 4/6 Switch =="
sed -i "s/^CUSTOM_TAG=.*/CUSTOM_TAG=$TAG/" "$ENVF"
"${DC[@]}" up -d --no-deps --pull never "${SERVICES[@]}" || { rollback; exit 1; }
sleep 15

echo "== 5/6 Migrate and clear cache =="
sudo docker exec "$CONTAINER" bench --site "$SITE" migrate || { rollback; exit 1; }
sudo docker exec "$CONTAINER" bench --site "$SITE" clear-cache >/dev/null

echo "== 6/6 Health check =="
for i in $(seq 1 20); do
  if sudo docker exec "$CONTAINER" curl -fsS -H "Host: $SITE" http://localhost:8000/api/method/ping 2>/dev/null | grep -q pong; then
    echo "HEALTHY. Now running titecherp:$TAG (previous image titecherp:$PREV kept for rollback)."; docker builder prune -f --max-used-space 6gb >/dev/null 2>&1 || true; exit 0
  fi
  sleep 6
done
echo "Health check failed."; rollback; exit 1

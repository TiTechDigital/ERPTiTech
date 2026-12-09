#!/usr/bin/env bash
# Nightly ERP backup: database + uploaded files, copied OFF the server to S3, verified, old ones pruned.
# Runs on the ERP server. Safe to run by hand any time. Needs: docker, the aws CLI, and an S3 bucket the server may write to.
#
# env:  BUCKET (required, e.g. titecherp-backups-123)   PREFIX (default titecherp)   SITE (titecherp.localhost)
#       CONTAINER (titecherp-backend-1)   KEEP_LOCAL (default 7)   HC_URL (optional healthchecks.io-style ping URL: alerts you if no backup arrives)
set -euo pipefail
: "${BUCKET:?Set BUCKET to your S3 bucket name}"
SITE=${SITE:-titecherp.localhost}; CONTAINER=${CONTAINER:-titecherp-backend-1}; PREFIX=${PREFIX:-titecherp}; KEEP_LOCAL=${KEEP_LOCAL:-7}
DEST="$HOME/backups/$(date +%Y-%m-%d_%H%M)"
fail() { echo "BACKUP FAILED: $*" >&2; [ -n "${HC_URL:-}" ] && curl -fsS -m 10 --retry 3 "$HC_URL/fail" >/dev/null 2>&1 || true; exit 1; }
trap 'fail "line $LINENO"' ERR
command -v aws >/dev/null || fail "aws CLI not installed (sudo apt-get install -y awscli, or see AWS docs)"
mkdir -p "$DEST"

echo "1/4 Creating backup inside the ERP"
sudo docker exec "$CONTAINER" bash -c "cd /home/frappe/frappe-bench && bench --site '$SITE' backup --with-files" >/dev/null
LATEST=$(sudo docker exec "$CONTAINER" bash -c "ls -1t /home/frappe/frappe-bench/sites/$SITE/private/backups/*-database.sql.gz | head -1")
STAMP=$(basename "$LATEST" | sed 's/-database.sql.gz$//')
echo "2/4 Copying $STAMP to $DEST"
for f in database.sql.gz site_config_backup.json files.tar private-files.tar; do
  sudo docker cp "$CONTAINER:/home/frappe/frappe-bench/sites/$SITE/private/backups/$STAMP-$f" "$DEST/" 2>/dev/null || true
done
sudo chown -R "$(id -u):$(id -g)" "$DEST"
[ -s "$DEST/$STAMP-database.sql.gz" ] || fail "database dump missing or empty"
gzip -t "$DEST/$STAMP-database.sql.gz" || fail "database dump is corrupt"
# (count instead of grep -q: an early-exit grep makes the pipe fail under pipefail even when the dump is fine)
TABLES=$(zcat "$DEST/$STAMP-database.sql.gz" | head -c 2000000 | grep -c "CREATE TABLE" || true)
[ "${TABLES:-0}" -gt 0 ] || fail "database dump has no tables"

echo "3/4 Uploading to s3://$BUCKET/$PREFIX/$(basename "$DEST")/ (encrypted at rest)"
aws s3 cp "$DEST" "s3://$BUCKET/$PREFIX/$(basename "$DEST")/" --recursive --sse AES256 --only-show-errors
LOCAL=$(du -sb "$DEST" | cut -f1)
REMOTE=$(aws s3 ls "s3://$BUCKET/$PREFIX/$(basename "$DEST")/" --recursive | awk '{s+=$3} END{print s+0}')
[ "$LOCAL" -ge "$REMOTE" ] && [ "$REMOTE" -gt 0 ] || fail "upload size mismatch (local $LOCAL, remote $REMOTE)"

echo "4/4 Pruning local copies older than the last $KEEP_LOCAL"
ls -1dt "$HOME"/backups/*/ 2>/dev/null | tail -n +$((KEEP_LOCAL + 1)) | xargs -r rm -rf
[ -n "${HC_URL:-}" ] && curl -fsS -m 10 --retry 3 "$HC_URL" >/dev/null 2>&1 || true
echo "OK: backup $STAMP stored off-server ($REMOTE bytes)."

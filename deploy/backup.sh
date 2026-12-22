#!/usr/bin/env bash
# Nightly backup: PostgreSQL (custom-format dump) + uploaded/stored files, optionally encrypted.
# Run on the server from the repo root (e.g. cron: 30 2 * * * cd /opt/ndr && deploy/backup.sh >> /var/log/ndr-backup.log 2>&1)
set -euo pipefail
ENV_FILE="${ENV_FILE:-deploy/.env.production}"
COMPOSE=(docker compose -f deploy/docker-compose.prod.yml --env-file "$ENV_FILE")
# shellcheck disable=SC1090
set -a; [ -f "$ENV_FILE" ] && . "$ENV_FILE"; set +a
BACKUP_DIR="${BACKUP_DIR:-/var/backups/ndr}"
KEEP_DAYS="${BACKUP_KEEP_DAYS:-14}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$BACKUP_DIR"

echo "[$STAMP] dumping database"
"${COMPOSE[@]}" exec -T postgres pg_dump -U ndr -d ndr -Fc --no-owner > "$WORK/db.dump"
echo "[$STAMP] archiving stored files"
"${COMPOSE[@]}" exec -T backend tar -C /app/storage -cf - . > "$WORK/blobs.tar"
sha256sum "$WORK/db.dump" "$WORK/blobs.tar" | sed "s|$WORK/||" > "$WORK/SHA256SUMS"

OUT="$BACKUP_DIR/ndr-$STAMP.tar.gz"
tar -C "$WORK" -czf "$OUT" db.dump blobs.tar SHA256SUMS
if [ -n "${BACKUP_PASSPHRASE:-}" ]; then
  gpg --batch --yes --pinentry-mode loopback --passphrase-fd 3 --symmetric --cipher-algo AES256 \
      -o "$OUT.gpg" "$OUT" 3<<<"$BACKUP_PASSPHRASE"
  rm -f "$OUT"
  OUT="$OUT.gpg"
fi
chmod 600 "$OUT"
echo "[$STAMP] wrote $OUT ($(du -h "$OUT" | cut -f1))"
find "$BACKUP_DIR" -name 'ndr-*.tar.gz*' -mtime "+$KEEP_DAYS" -print -delete
echo "Copy backups OFF this server too (another region/provider): a backup on the same disk is not a backup."

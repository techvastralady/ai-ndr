#!/usr/bin/env bash
# Restore a backup made by deploy/backup.sh. DESTROYS the current database and stored files: asks for confirmation.
#   deploy/restore.sh /var/backups/ndr/ndr-20270101T023000Z.tar.gz[.gpg]
set -euo pipefail
FILE="${1:?usage: deploy/restore.sh <backup file>}"
ENV_FILE="${ENV_FILE:-deploy/.env.production}"
COMPOSE=(docker compose -f deploy/docker-compose.prod.yml --env-file "$ENV_FILE")
# shellcheck disable=SC1090
set -a; [ -f "$ENV_FILE" ] && . "$ENV_FILE"; set +a
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

if [[ "$FILE" == *.gpg ]]; then
  gpg --batch --pinentry-mode loopback --passphrase-fd 3 -o "$WORK/backup.tar.gz" -d "$FILE" 3<<<"${BACKUP_PASSPHRASE:?BACKUP_PASSPHRASE needed}"
else
  cp "$FILE" "$WORK/backup.tar.gz"
fi
tar -C "$WORK" -xzf "$WORK/backup.tar.gz"
(cd "$WORK" && sha256sum -c SHA256SUMS)

if [ "${RESTORE_CONFIRM:-}" != "yes" ]; then
  read -r -p "This replaces the database and stored files with $FILE. Type 'restore' to continue: " ok
  [ "$ok" = "restore" ] || { echo "Cancelled."; exit 1; }
fi
RUNNING="$("${COMPOSE[@]}" ps --services --status running | grep -E '^(backend|worker|frontend)$' || true)"
[ -n "$RUNNING" ] && "${COMPOSE[@]}" stop $RUNNING
"${COMPOSE[@]}" exec -T postgres pg_restore -U ndr -d ndr --clean --if-exists --no-owner --exit-on-error < "$WORK/db.dump"
"${COMPOSE[@]}" run --rm --no-deps -T --entrypoint sh backend -c 'rm -rf /app/storage/* && tar -C /app/storage -xf -' < "$WORK/blobs.tar"
[ -n "$RUNNING" ] && "${COMPOSE[@]}" up -d $RUNNING
echo "Restored $FILE. Check https://\$API_DOMAIN/health/ready and log in."

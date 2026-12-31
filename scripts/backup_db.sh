#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKUP_DIR="${ROOT_DIR}/backups"
KEEP_COUNT="${1:-5}"

mkdir -p "$BACKUP_DIR"

BACKUP_FILE="${BACKUP_DIR}/radio_backup_$(date +%Y%m%d_%H%M%S).sql.gz"
cd "$ROOT_DIR"
docker compose exec -T postgres pg_dump -U radio_user -d radio_db | gzip > "$BACKUP_FILE"
gzip -t "$BACKUP_FILE"

# Conserve uniquement les KEEP_COUNT sauvegardes les plus récentes
mapfile -t old_backups < <(ls -1t "${BACKUP_DIR}"/radio_backup_*.sql.gz 2>/dev/null | tail -n +"$((KEEP_COUNT + 1))")
if [ "${#old_backups[@]}" -gt 0 ]; then
  rm -f "${old_backups[@]}"
fi

ls -lh "$BACKUP_FILE"
echo "Backups conservés (max ${KEEP_COUNT}): $(ls -1 "${BACKUP_DIR}"/radio_backup_*.sql.gz | wc -l)"

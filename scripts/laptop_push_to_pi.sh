#!/usr/bin/env bash
set -euo pipefail

# Étape 2 (sur le laptop, après review) : rsync audio + migration BDD + sync à chaud + /carte + backup sur le Pi.
PI_HOST="${PI_HOST:-irigate-cits-rpi@100.91.136.62}"
PI_DIR="${PI_DIR:-/home/irigate-cits-rpi/radio}"
PI_MUSIC_DIR="${PI_MUSIC_DIR:-/media/irigate-cits-rpi/+33652561140/RADIOZERO/music/}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_DIR}"

EXPORT_FILE="$(mktemp /tmp/tracks_export_XXXXXX.sql)"
trap 'rm -f "${EXPORT_FILE}"' EXIT

echo "▶ [1/4] Synchronisation des fichiers audio vers le Pi..."
rsync -av --ignore-existing --progress \
  media/music/ "${PI_HOST}:${PI_MUSIC_DIR}"

echo "▶ [2/4] Export et import des pistes dans PostgreSQL sur le Pi..."
docker compose exec -T postgres pg_dump -U radio_user -d radio_db \
  --data-only --column-inserts --on-conflict-do-nothing --table=tracks > "${EXPORT_FILE}"

ssh "${PI_HOST}" \
  "cd ${PI_DIR} && docker compose exec -T postgres psql -U radio_user -d radio_db -v ON_ERROR_STOP=1" < "${EXPORT_FILE}"

echo "▶ [3/4] Rattrapage descripteurs, sync à chaud MatchMatrix, /carte & backup sur le Pi..."
ssh "${PI_HOST}" "bash -s" <<EOF
set -euo pipefail
cd "${PI_DIR}"
docker compose exec -T postgres psql -U radio_user -d radio_db -c \
  "SELECT setval('tracks_id_seq', COALESCE((SELECT MAX(id) FROM tracks), 1));"
python3 scripts/catchup_descriptors.py
docker compose exec -T backend python3 -c "
import urllib.request
from app.core.config import settings
req = urllib.request.Request(
    'http://localhost:8080/api/v1/catalog/sync',
    method='POST',
    headers={'X-API-Token': settings.LIQUIDSOAP_API_TOKEN or ''},
)
with urllib.request.urlopen(req, timeout=30) as resp:
    print(resp.read().decode())
"
docker compose exec -T backend python3 - --stdout < scripts/export_catalog_graph.py > catalog_graph.html
bash scripts/backup_db.sh
EOF

echo "▶ [4/4] Vérification santé Pi :"
ssh "${PI_HOST}" "curl -sS http://127.0.0.1:8080/health && echo ''"
echo "✔ Migration complète terminée sans coupure."

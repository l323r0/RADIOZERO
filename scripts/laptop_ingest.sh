#!/usr/bin/env bash
set -euo pipefail

# Étape 1 (sur le laptop) : mise à jour, alignement ID sur le Pi, téléchargement + préparation + review.
PI_HOST="${PI_HOST:-irigate-cits-rpi@100.91.136.62}"
PI_DIR="${PI_DIR:-/home/irigate-cits-rpi/radio}"
URLS_FILE="${URLS_FILE:-urls.txt}"
WORKERS="${WORKERS:-4}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_DIR}"

echo "▶ [1/5] Mise à jour Git & démarrage BDD locale..."
git pull origin main
docker compose up -d postgres backend

echo "▶ [2/5] Alignement de tracks_id_seq sur le Raspberry Pi (${PI_HOST})..."
MAX_PI=$(ssh "${PI_HOST}" "cd ${PI_DIR} && docker compose exec -T postgres psql -U radio_user -d radio_db -Atc 'SELECT COALESCE(MAX(id), 0) FROM tracks;'")
docker compose exec -T postgres psql -U radio_user -d radio_db -c \
  "SELECT setval('tracks_id_seq', GREATEST((SELECT COALESCE(MAX(id), 0) FROM tracks), ${MAX_PI}));"

echo "▶ [3/5] Téléchargement YouTube (${URLS_FILE} + propositions approved du Pi)..."
DL_ARGS=(--include-approved --clear-approved --pi-host "${PI_HOST}" --pi-dir "${PI_DIR}")
if [[ -f "${URLS_FILE}" ]]; then
  DL_ARGS=(--batch-file "${URLS_FILE}" "${DL_ARGS[@]}")
fi
python3 ingestion/youtube_downloader.py "${DL_ARGS[@]}"

echo "▶ [4/5] Préparation & analyse audio (-w ${WORKERS} --skip-api)..."
python3 ingestion/prepare_batch.py prepare -w "${WORKERS}" --skip-api

echo "▶ [5/5] Ouverture de la review interactive..."
python3 ingestion/prepare_batch.py review

echo "✔ Session prête. Lance maintenant : bash scripts/laptop_push_to_pi.sh"

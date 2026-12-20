#!/usr/bin/env bash
set -euo pipefail

MSG="update"
FAST=false
SYNC_MEDIA=false
DO_COMMIT=false
REMOTE="${RADIO_REMOTE:-radio-rpi}"
REMOTE_DIR="${RADIO_REMOTE_DIR:-~/radio}"

for arg in "$@"; do
  case "$arg" in
    --fast) FAST=true ;;
    --sync-media) SYNC_MEDIA=true ;;
    --commit) DO_COMMIT=true ;;
    --*)
      echo "Option inconnue : $arg" >&2
      echo "Usage : $0 [message] [--commit] [--fast] [--sync-media]" >&2
      exit 1
      ;;
    *)
      MSG="$arg"
      ;;
  esac
done

# 1. Commit/Push optionnel et sécurisé (fini le 'git add -A' aveugle)
if [ "$DO_COMMIT" = true ]; then
  if [ -n "$(git status --porcelain)" ]; then
    echo "▶ Fichiers modifiés détectés :"
    git status --short
    git add -u
    git diff --cached --quiet || git commit -m "$MSG"
  fi
  git push
else
  if [ -n "$(git status --porcelain)" ]; then
    echo "⚠ Changements locaux non commités (ajoute --commit pour commiter les fichiers suivis)." >&2
  fi
  git push
fi

if [ "$SYNC_MEDIA" = true ]; then
  REMOTE_MEDIA=$(ssh "$REMOTE" "cd ${REMOTE_DIR} && grep -E '^MEDIA_HOST_PATH=' .env | cut -d= -f2- | tr -d '\"' || true")
  REMOTE_MEDIA="${REMOTE_MEDIA:-${REMOTE_DIR}/media}"
  echo "▶ Synchronisation des médias (music, jingles, fx) vers ${REMOTE}:${REMOTE_MEDIA}/..."
  for sub in music jingles fx; do
    if [ -d "media/${sub}" ]; then
      rsync -avz --partial --ignore-existing \
        --exclude='*.source.json' \
        --exclude='.*' \
        "media/${sub}/" "${REMOTE}:${REMOTE_MEDIA}/${sub}/"
    fi
  done
fi

# 3. Pull & redéploiement sur le RPi
if [ "$FAST" = true ]; then
  ssh "$REMOTE" "cd ${REMOTE_DIR} && git pull && docker compose restart backend liquidsoap"
elif [ "$SYNC_MEDIA" = true ]; then
  ssh "$REMOTE" "cd ${REMOTE_DIR} && git pull && docker compose up -d"
  # Re-audit catalogue + reconstruction de match_matrix sans redémarrer tout le stack
  ssh "$REMOTE" "cd ${REMOTE_DIR} && TOKEN=\$(grep -E '^LIQUIDSOAP_API_TOKEN=' .env | cut -d= -f2- | tr -d '\"' || true) && curl -sf -X POST -H \"X-Api-Token: \${TOKEN}\" http://127.0.0.1:8080/api/v1/catalog/sync || docker compose restart backend"
else
  ssh "$REMOTE" "cd ${REMOTE_DIR} && git pull && docker compose up -d --build"
fi

echo "Déploiement terminé -> http://radio-zero-rpi:3000"
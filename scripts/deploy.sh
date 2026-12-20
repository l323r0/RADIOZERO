#!/usr/bin/env bash
set -e

MSG="${1:-update}"
FAST="${2:-}"

# 1. Push local (ignore le commit si rien n'a changé)
git add -A
git diff --cached --quiet || git commit -m "$MSG"
git push

# 2. Pull & redéploiement sur le RPi
if [ "$FAST" = "--fast" ]; then
  ssh radio-rpi 'cd ~/radio && git pull && docker compose restart backend liquidsoap'
else
  ssh radio-rpi 'cd ~/radio && git pull && docker compose up -d --build'
fi

echo "Déploiement terminé -> http://radio-zero-rpi:3000"
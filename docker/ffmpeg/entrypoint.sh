#!/bin/sh
set -e

echo "[FFmpeg-Stream] Démarrage du pipeline de streaming YouTube..."

ICECAST_STREAM_URL="http://${ICECAST_HOST:-icecast}:${ICECAST_PORT:-8000}${ICECAST_MOUNT:-/live.opus}"
IMAGE_BACKGROUND="${MEDIA_ROOT:-/media}/visuals/stream_bg.jpg"

if [ -z "$YOUTUBE_STREAM_KEY" ] || [ "$YOUTUBE_STREAM_KEY" = "xxxx-xxxx-xxxx-xxxx-xxxx" ]; then
    echo "[FFmpeg-Stream] YOUTUBE_STREAM_KEY n'est pas configuré. Le conteneur reste en attente sans consommer de CPU."
    while true; do sleep 3600; done
fi

# Attente que le flux Icecast devienne disponible
echo "[FFmpeg-Stream] En attente du flux Icecast sur ${ICECAST_STREAM_URL}..."
until wget -q --spider "${ICECAST_STREAM_URL}"; do
    sleep 2
done

echo "[FFmpeg-Stream] Flux audio détecté. Démarrage de l'encodage et push RTMP vers YouTube..."

# Boucle de reprise automatique en cas de déconnexion réseau
while true; do
    ffmpeg -loglevel warning \
        -re \
        -loop 1 -framerate 2 -i "${IMAGE_BACKGROUND}" \
        -i "${ICECAST_STREAM_URL}" \
        -c:v libx264 -preset ultrafast -tune stillimage -b:v 1500k -maxrate 2000k -bufsize 4000k -pix_fmt yuv420p -g 4 \
        -c:a aac -b:a 192k -ar 44100 \
        -shortest \
        -f flv "${YOUTUBE_RTMP_URL}/${YOUTUBE_STREAM_KEY}" || true

    echo "[FFmpeg-Stream] Coupure détectée. Tentative de reconnexion dans 5 secondes..."
    sleep 5
done


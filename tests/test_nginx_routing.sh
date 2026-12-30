#!/bin/sh
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
image=$(docker inspect --format '{{.Image}}' radio-frontend)

docker run --rm --network radio-network \
  -v "$root/frontend/nginx.conf:/etc/nginx/conf.d/default.conf:ro" \
  --entrypoint sh "$image" -c '
    set -eu
    nginx -t
    nginx
    trap "nginx -s quit" EXIT

    check() {
      status=$(wget -S --spider "http://127.0.0.1$1" 2>&1 |
        awk "/^  HTTP\\// {code=\$2} END {print code}")
      if [ "$status" != "$2" ]; then
        echo "$1: expected $2, got $status" >&2
        exit 1
      fi
    }

    check /.env 404
    check /.git/config 404
    check /admin/.env 404
    check /assets/.env 404
    check /api/.env 404
    check /admin 200
    check /api/v1/beta/status 200
    check /live.opus 200
    check /live.mp3 200
    wget -q -O /tmp/spa-index http://127.0.0.1/une-route-inconnue
    cmp /usr/share/nginx/html/index.html /tmp/spa-index
  '

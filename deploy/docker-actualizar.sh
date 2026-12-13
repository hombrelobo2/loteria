#!/usr/bin/env bash
# Actualiza Lotería en Docker: baja la última versión, reconstruye y reinicia sin tocar los datos.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f .env ] || { echo "Falta .env (cp .env.example .env y rellénalo)"; exit 1; }
git pull --ff-only
export GIT_COMMIT="$(git rev-parse --short HEAD)"
docker compose up -d --build
docker image prune -f >/dev/null 2>&1 || true
echo "✅ Lotería $(cat VERSION) ($GIT_COMMIT) en marcha:"
docker compose ps

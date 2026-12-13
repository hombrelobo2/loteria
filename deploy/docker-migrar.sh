#!/usr/bin/env bash
# Pasa una instalación de Lotería con systemd (install.sh) a Docker en la MISMA máquina,
# usando los mismos datos (/var/lib/loteria) y el mismo puerto (8003): el NPM no cambia.
# Vuelta atrás: docker compose down && systemctl enable --now loteria loteria-copia.timer
set -euo pipefail
cd "$(dirname "$0")/.."
ENV_VIEJO=/etc/loteria/loteria.env
[ "$(id -u)" -eq 0 ] || { echo "Ejecuta como root"; exit 1; }
command -v docker >/dev/null || { echo "Instala Docker primero: curl -fsSL https://get.docker.com | sh"; exit 1; }
[ -f "$ENV_VIEJO" ] || { echo "No encuentro $ENV_VIEJO: ¿está instalada con systemd?"; exit 1; }

# Mismo puerto que usaba systemd (lo lee del servicio instalado; 8003 si no lo encuentra)
PUERTO_VIEJO=$(command grep -oE '0\.0\.0\.0:[0-9]+' /etc/systemd/system/loteria.service 2>/dev/null | cut -d: -f2 || true)
PUERTO_VIEJO=${PUERTO_VIEJO:-8003}

if [ ! -f .env ]; then
  echo "==> Creando .env a partir de $ENV_VIEJO"
  {
    echo "PUERTO=$PUERTO_VIEJO"
    echo "DATOS=/var/lib/loteria"
    echo "PUID=$(id -u loteria)"
    echo "PGID=$(id -g loteria)"
    echo "TZ=Europe/Madrid"
    echo "LOTERIA_COPIA_HORA=03:20"
    command grep -E '^LOTERIA_(ADMIN_PASSWORD|SECRET_KEY|BASE_URL|COOKIE_SECURE)=' "$ENV_VIEJO"
  } > .env
  chmod 600 .env
fi

echo "==> Copia de seguridad antes de migrar"
bash deploy/copia.sh || true

echo "==> Parando el servicio de systemd"
systemctl disable --now loteria loteria-copia.timer 2>/dev/null || true

echo "==> Construyendo y arrancando en Docker"
export GIT_COMMIT="$(git rev-parse --short HEAD)"
docker compose up -d --build
sleep 5
if docker compose exec -T web python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/', timeout=5)"; then
  echo
  echo "  ✅ Lotería ya funciona en Docker en el puerto $PUERTO_VIEJO con los mismos datos."
  echo "     Para actualizar a partir de ahora: bash deploy/docker-actualizar.sh"
else
  echo "  ⚠ No responde. Mira: docker compose logs web"
  echo "    Para volver a systemd: docker compose down && systemctl enable --now loteria loteria-copia.timer"
  exit 1
fi

#!/usr/bin/env bash
# Instalación de Lotería en un LXC Debian 12/13 (como root).
# Puede convivir en el mismo LXC con CestaOLA (8000), Amigo Invidente (8001) y Home Dojo (8080/8443):
# usa su propio puerto (8003), usuario, servicio y carpetas.
#
#   apt update && apt install -y git
#   git clone https://github.com/hombrelobo2/loteria /opt/loteria
#   bash /opt/loteria/deploy/install.sh
set -euo pipefail
export LC_ALL=C.UTF-8 LANG=C.UTF-8 LANGUAGE=

APP=/opt/loteria
DATA=/var/lib/loteria
ENVF=/etc/loteria/loteria.env
PUERTO="${PUERTO:-8003}"

[ "$(id -u)" -eq 0 ] || { echo "Ejecuta como root"; exit 1; }
[ -f "$APP/wsgi.py" ] || { echo "No encuentro $APP/wsgi.py. Clona el repo en $APP primero."; exit 1; }

if ss -ltn 2>/dev/null | awk '{print $4}' | grep -qE ":$PUERTO\$" && ! systemctl is-active --quiet loteria; then
  echo "⚠ El puerto $PUERTO ya lo usa otro programa. Elige otro:  PUERTO=8003 bash $0"; exit 1
fi

echo "==> Paquetes del sistema"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip ca-certificates tzdata >/dev/null
ln -sf /usr/share/zoneinfo/Europe/Madrid /etc/localtime

echo "==> Usuario y carpetas"
id loteria >/dev/null 2>&1 || useradd --system --home "$DATA" --shell /usr/sbin/nologin loteria
mkdir -p "$DATA" /etc/loteria
chown -R loteria:loteria "$DATA"
chmod 750 "$DATA"

echo "==> Entorno Python"
python3 -m venv "$APP/.venv"
"$APP/.venv/bin/pip" install -q --upgrade pip
"$APP/.venv/bin/pip" install -q -r "$APP/requirements.txt"

if [ ! -f "$ENVF" ]; then
  echo "==> Configuración ($ENVF)"
  CLAVE=$(python3 -c "import secrets;print(secrets.token_urlsafe(9))")
  cat > "$ENVF" <<FIN
# Contraseña para entrar en la app
LOTERIA_ADMIN_PASSWORD=$CLAVE
# Clave interna para firmar sesiones (no la compartas)
LOTERIA_SECRET_KEY=$(python3 -c "import secrets;print(secrets.token_hex(32))")
# 0 = se entra por http://IP:$PUERTO en la red local. 1 solo si pones HTTPS delante.
LOTERIA_COOKIE_SECURE=0
LOTERIA_DATA=$DATA
FIN
  chmod 640 "$ENVF"; chown root:loteria "$ENVF"
  NUEVA=1
fi

echo "==> Servicio systemd"
sed "s/__PUERTO__/$PUERTO/" "$APP/deploy/loteria.service" > /etc/systemd/system/loteria.service
systemctl daemon-reload
systemctl enable --now loteria >/dev/null
systemctl restart loteria
bash "$APP/deploy/instalar-servicios.sh"
sleep 2

IP=$(hostname -I | awk '{print $1}')
if python3 -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:$PUERTO/')" 2>/dev/null; then
  echo
  echo "  ✅ Lotería funcionando en  http://$IP:$PUERTO"
  [ "${NUEVA:-0}" = 1 ] && echo "     Contraseña:                     $CLAVE   (cámbiala en $ENVF)"
else
  echo "  ⚠ El servicio no responde. Mira:  journalctl -u loteria -n 50"
  exit 1
fi

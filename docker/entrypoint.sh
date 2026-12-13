#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Prepara la carpeta de datos y arranca la app con el usuario PUID:PGID (no como root).
set -e
DATA="${LOTERIA_DATA:-/data}"
PUID="${PUID:-1000}"
PGID="${PGID:-1000}"
mkdir -p "$DATA/copias" "$DATA/resguardos"

# Lee DATA/<archivo> o, si no existe, lo crea con un valor al azar. Atómico: los contenedores «web» y
# «copia» arrancan a la vez y los dos tienen que acabar con el MISMO valor (se crea aparte y se enlaza;
# si el otro llegó antes, gana el suyo).
leer_o_crear() {
  python - "$DATA/$1" "$2" <<'PY'
import os, secrets, sys
ruta, tipo = sys.argv[1], sys.argv[2]
if not os.path.isfile(ruta) or os.path.getsize(ruta) == 0:
    valor = secrets.token_hex(32) if tipo == "hex" else secrets.token_urlsafe(9)
    tmp = f"{ruta}.{secrets.token_hex(6)}"      # no el PID: en cada contenedor el proceso suele ser el mismo número
    viejo = os.umask(0o077)
    with open(tmp, "w") as f:
        f.write(valor + "\n")
    os.umask(viejo)
    try:
        if os.path.isfile(ruta):          # vacío (restos de otra versión): se sustituye
            os.replace(tmp, ruta)
        else:
            os.link(tmp, ruta)            # falla si el otro contenedor ya lo creó
    except FileExistsError:
        pass
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
print(open(ruta).read().strip())
PY
}

# Clave de sesiones: si no viene en las variables, se crea una y se guarda con los datos
# (si cada arranque inventara otra, se cerrarían las sesiones al reiniciar)
if [ -z "$LOTERIA_SECRET_KEY" ]; then
  LOTERIA_SECRET_KEY="$(leer_o_crear .secret_key hex)"
  export LOTERIA_SECRET_KEY
fi

# Contraseña de admin: si no viene en las variables, se crea una y se enseña en el registro
if [ -z "$LOTERIA_ADMIN_PASSWORD" ]; then
  LOTERIA_ADMIN_PASSWORD="$(leer_o_crear .admin_password clave)"
  export LOTERIA_ADMIN_PASSWORD
  echo "Lotería: contraseña: $LOTERIA_ADMIN_PASSWORD (para cambiarla, pon LOTERIA_ADMIN_PASSWORD en las variables)"
fi

if [ "$(id -u)" = "0" ]; then
  # Que los datos sean del usuario que ejecuta la app (solo se recorre todo si el dueño no cuadra)
  if [ "$(stat -c %u "$DATA")" != "$PUID" ]; then
    chown -R "$PUID:$PGID" "$DATA"
  else
    chown "$PUID:$PGID" "$DATA/copias" "$DATA/resguardos" "$DATA"/.secret_key "$DATA"/.admin_password 2>/dev/null || true
  fi
  export HOME=/tmp   # gunicorn guarda su socket de control en $HOME
  exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups "$@"
fi
exec "$@"

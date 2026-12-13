# SPDX-License-Identifier: GPL-3.0-or-later
# Lotería · Code por Hombrelobo
"""Copia nocturna en Docker (servicio «copia» de docker-compose.yml).

Hace lo mismo que el temporizador de systemd: cada día a la hora LOTERIA_COPIA_HORA
(03:20 por defecto) manda la copia por Telegram, si está activada en Ajustes y hay cambios.
"""
import os
import sys
import time
from datetime import datetime, timedelta


def hora_programada(texto):
    try:
        h, m = (int(x) for x in (texto or "03:20").split(":"))
        if 0 <= h < 24 and 0 <= m < 60:
            return h, m
    except ValueError:
        pass
    return 3, 20


def siguiente(ahora, h, m):
    objetivo = ahora.replace(hour=h, minute=m, second=0, microsecond=0)
    return objetivo if objetivo > ahora else objetivo + timedelta(days=1)


def main():
    from . import create_app
    from .nocturna import enviar_copia
    h, m = hora_programada(os.environ.get("LOTERIA_COPIA_HORA"))
    app = create_app()
    print(f"Copia nocturna: cada día a las {h:02d}:{m:02d} ({os.environ.get('TZ', 'hora local')})", flush=True)
    while True:
        cuando = siguiente(datetime.now(), h, m)
        print(f"Próxima copia: {cuando:%d/%m/%Y %H:%M}", flush=True)
        while datetime.now() < cuando:            # a trozos, por si el reloj del sistema cambia
            time.sleep(min(300, max(1, (cuando - datetime.now()).total_seconds())))
        try:
            with app.app_context():
                _, msgs = enviar_copia(app.config["DATA_DIR"])
            for linea in msgs:
                print(linea, flush=True)
        except Exception as e:                    # que un fallo no pare el servicio
            print(f"Error en la copia nocturna: {e}", file=sys.stderr, flush=True)
        time.sleep(61)


if __name__ == "__main__":
    main()

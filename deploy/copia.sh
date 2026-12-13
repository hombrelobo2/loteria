#!/usr/bin/env bash
# Copia de seguridad de la base de datos en /root/loteria-AAAAMMDD-HHMM.tar.gz
set -euo pipefail
F=/root/loteria-$(date +%Y%m%d-%H%M).tar.gz
/opt/loteria/.venv/bin/python - <<'FIN'
import sqlite3
src = sqlite3.connect("/var/lib/loteria/loteria.db")
dst = sqlite3.connect("/var/lib/loteria/copia.db")
src.backup(dst); dst.close(); src.close()
FIN
tar -czf "$F" -C /var/lib/loteria copia.db
rm -f /var/lib/loteria/copia.db
chmod 600 "$F"
echo "✅ Copia guardada en $F"

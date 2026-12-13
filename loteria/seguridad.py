# SPDX-License-Identifier: GPL-3.0-or-later
# Lotería · Code por Hombrelobo
"""Acceso seguro: 2FA con TOTP (RFC 6238, compatible con Google Authenticator), códigos de recuperación,
límite de intentos fallidos y código de la configuración inicial. Solo biblioteca estándar (y segno para el QR)."""
import base64
import hashlib
import hmac
import os
import secrets
import struct
import time
from urllib.parse import quote

INTENTOS_MAX = 5              # fallos seguidos desde una IP…
VENTANA_SEG = 15 * 60         # …en 15 minutos bloquean esa IP 15 minutos
ARCHIVO_CODIGO = ".codigo_inicial"


# ---------------------------------------------------------------- TOTP

def nuevo_secreto():
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _codigo(secreto, paso):
    clave = base64.b32decode(secreto + "=" * (-len(secreto) % 8))
    h = hmac.new(clave, struct.pack(">Q", paso), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    return f"{(struct.unpack('>I', h[o:o + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def totp_ahora(secreto, cuando=None):
    return _codigo(secreto, int((cuando or time.time()) // 30))


def totp_valido(secreto, codigo, cuando=None):
    """Acepta el código de ahora y el de 30 s antes o después (relojes del móvil un poco desfasados)."""
    codigo = "".join(ch for ch in (codigo or "") if ch.isdigit())
    if not secreto or len(codigo) != 6:
        return False
    paso = int((cuando or time.time()) // 30)
    return any(hmac.compare_digest(_codigo(secreto, paso + d), codigo) for d in (-1, 0, 1))


def secreto_legible(secreto):
    """«ABCD EFGH …» para meterlo a mano."""
    return " ".join(secreto[i:i + 4] for i in range(0, len(secreto), 4))


def uri_otpauth(secreto, usuario, emisor="Loteria"):
    # Emisor sin tildes: algunas apps de autenticación rechazan el QR con caracteres no ASCII
    return (f"otpauth://totp/{quote(emisor)}:{quote(usuario)}?secret={secreto}"
            f"&issuer={quote(emisor)}&algorithm=SHA1&digits=6&period=30")


def qr_svg(texto):
    """QR en SVG para incrustar en la página (sin servicios externos)."""
    import io
    import segno
    buf = io.BytesIO()
    # omitsize: solo viewBox, para que el SVG se escale entero (con width/height fijos el CSS lo recortaba
    # y el QR quedaba cortado: «no válido»). Borde de 4 módulos y negro sobre blanco, como pide el estándar.
    segno.make(texto, error="m").save(buf, kind="svg", scale=1, border=4, xmldecl=False, svgns=True,
                                       omitsize=True, dark="#000000", light="#ffffff")
    return buf.getvalue().decode()


# ---------------------------------------------------------------- códigos de recuperación

def _hash_rec(codigo):
    return hashlib.sha256(codigo.replace("-", "").replace(" ", "").lower().encode()).hexdigest()


def nuevos_codigos_recuperacion(n=8):
    """Devuelve (códigos en claro para enseñar una vez, hashes para guardar)."""
    codigos = [f"{secrets.token_hex(3)}-{secrets.token_hex(3)}" for _ in range(n)]
    return codigos, ",".join(_hash_rec(c) for c in codigos)


def usar_codigo_recuperacion(guardados, codigo):
    """Si el código vale, devuelve los hashes que quedan (se gasta); si no, None."""
    hs = [h for h in (guardados or "").split(",") if h]
    h = _hash_rec(codigo or "")
    if len(h) and h in hs:
        hs.remove(h)
        return ",".join(hs)
    return None


# ---------------------------------------------------------------- límite de intentos

def bloqueada(db, ip):
    db.execute("DELETE FROM intentos WHERE cuando < ?", (time.time() - VENTANA_SEG,))
    return db.execute("SELECT COUNT(*) FROM intentos WHERE ip=?", (ip,)).fetchone()[0] >= INTENTOS_MAX


def fallo(db, ip):
    db.execute("INSERT INTO intentos (ip, cuando) VALUES (?, ?)", (ip, time.time()))
    db.commit()


def acierto(db, ip):
    db.execute("DELETE FROM intentos WHERE ip=?", (ip,))
    db.commit()


# ---------------------------------------------------------------- configuración inicial

def codigo_inicial(data_dir):
    """Código de un solo uso para crear el usuario la primera vez (sale en el registro del contenedor).
    Así nadie que llegue antes que tú desde internet puede quedarse con la app."""
    ruta = os.path.join(data_dir, ARCHIVO_CODIGO)
    try:
        with open(ruta) as f:
            c = f.read().strip()
        if c:
            return c
    except OSError:
        pass
    c = f"{secrets.randbelow(10**8):08d}"
    try:
        fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(c)
        return c
    except FileExistsError:          # otro worker lo acaba de crear
        with open(ruta) as f:
            return f.read().strip()


def borrar_codigo_inicial(data_dir):
    try:
        os.unlink(os.path.join(data_dir, ARCHIVO_CODIGO))
    except OSError:
        pass

# SPDX-License-Identifier: GPL-3.0-or-later
# Lotería · Code por Hombrelobo
"""Acceso a SQLite: esquema, ajustes, consultas y cuentas (importes siempre en céntimos)."""
import json
import os
import sqlite3
from datetime import date

from flask import current_app, g

from . import lista_oficial as LO

ARCHIVO_BD = "loteria.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS ajustes (
    clave TEXT PRIMARY KEY,
    valor TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sorteos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,                       -- «Navidad 2026», «El Niño 2027»
    fecha TEXT NOT NULL DEFAULT '',             -- AAAA-MM-DD
    precio_decimo_cent INTEGER NOT NULL DEFAULT 2000,
    archivado INTEGER NOT NULL DEFAULT 0        -- 1.3.1: terminado; se guarda pero sale aparte
);

-- Agenda común: a quién le comparto y quién me comparte
CREATE TABLE IF NOT EXISTS personas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,
    telefono TEXT NOT NULL DEFAULT '',
    notas TEXT NOT NULL DEFAULT '',
    token TEXT                                  -- enlace personal para confirmar sus participaciones
);

-- A) Mis números: lo que he comprado yo
CREATE TABLE IF NOT EXISTS billetes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sorteo_id INTEGER NOT NULL REFERENCES sorteos(id) ON DELETE CASCADE,
    numero TEXT NOT NULL,                       -- 5 cifras: «07345»
    alias TEXT NOT NULL DEFAULT '',             -- pseudónimo que se ve junto al número: «oficina»
    origen TEXT NOT NULL DEFAULT '',            -- administración, bar, peña...
    importe_cent INTEGER NOT NULL DEFAULT 0,    -- lo que he pagado por este número
    foto TEXT,                                  -- foto del décimo, en DATA_DIR/resguardos
    premio_extra TEXT NOT NULL DEFAULT '',      -- «entra en el sorteo de la cesta del bar»
    premio_extra_estado TEXT NOT NULL DEFAULT 'pendiente'
        CHECK (premio_extra_estado IN ('pendiente', 'tocado', 'no')),
    notas TEXT NOT NULL DEFAULT '',
    creado TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- Con quién comparto cada número mío y cuánto juega cada uno
CREATE TABLE IF NOT EXISTS repartos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    billete_id INTEGER NOT NULL REFERENCES billetes(id) ON DELETE CASCADE,
    persona_id INTEGER NOT NULL REFERENCES personas(id),
    importe_cent INTEGER NOT NULL CHECK (importe_cent > 0),
    tipo TEXT NOT NULL DEFAULT 'vendido',       -- vendido / cambiado / regalado (ver TIPOS)
    pagado INTEGER NOT NULL DEFAULT 0,          -- 1 = ya me ha pagado su parte (en un cambio: saldado)
    premio_pagado INTEGER NOT NULL DEFAULT 0,   -- 1 = ya le he pagado su parte del premio
    enviado TEXT,                               -- cuándo le mandé el resguardo por WhatsApp
    confirmado INTEGER,                         -- lo que contesta la persona en su enlace: 1 sí, 0 no, NULL sin responder
    confirmado_en TEXT,
    notas TEXT NOT NULL DEFAULT '',
    creado TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- B) Me comparten a mí
CREATE TABLE IF NOT EXISTS compartidos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sorteo_id INTEGER NOT NULL REFERENCES sorteos(id) ON DELETE CASCADE,
    numero TEXT NOT NULL,
    alias TEXT NOT NULL DEFAULT '',             -- pseudónimo que se ve junto al número
    persona_id INTEGER NOT NULL REFERENCES personas(id),
    origen TEXT NOT NULL DEFAULT '',
    importe_cent INTEGER NOT NULL CHECK (importe_cent > 0),   -- lo que juego yo
    tipo TEXT NOT NULL DEFAULT 'vendido',       -- vendido / cambiado / regalado (ver TIPOS)
    pagado INTEGER NOT NULL DEFAULT 0,          -- 1 = ya le he pagado mi parte (en un cambio: saldado)
    foto TEXT,                                  -- resguardo de que me lo comparte
    premio_extra TEXT NOT NULL DEFAULT '',
    premio_extra_estado TEXT NOT NULL DEFAULT 'pendiente'
        CHECK (premio_extra_estado IN ('pendiente', 'tocado', 'no')),
    cobrado INTEGER NOT NULL DEFAULT 0,         -- 1 = ya he cobrado mi parte del premio
    confirmado INTEGER,                         -- lo que contesta la persona en su enlace: 1 sí, 0 no, NULL sin responder
    confirmado_en TEXT,
    notas TEXT NOT NULL DEFAULT '',
    creado TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- Pagos en metálico y condonaciones del balance con una persona.
-- importe_cent > 0: baja lo que la persona me debe; < 0: baja lo que le debo yo.
-- sorteo_id NULL: se apuntó desde «todos los sorteos» y solo cuenta ahí.
CREATE TABLE IF NOT EXISTS liquidaciones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    persona_id INTEGER NOT NULL REFERENCES personas(id),
    sorteo_id INTEGER REFERENCES sorteos(id) ON DELETE CASCADE,
    tipo TEXT NOT NULL CHECK (tipo IN ('pago', 'condonacion')),
    importe_cent INTEGER NOT NULL CHECK (importe_cent != 0),
    fecha TEXT NOT NULL,                        -- AAAA-MM-DD
    notas TEXT NOT NULL DEFAULT '',
    creado TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- Intentos fallidos de entrar (para frenar a quien prueba contraseñas desde internet)
CREATE TABLE IF NOT EXISTS intentos (
    ip TEXT NOT NULL,
    cuando REAL NOT NULL
);

-- Premio de cada número en cada sorteo, por décimo (lo mete el usuario a mano)
CREATE TABLE IF NOT EXISTS premiados (
    sorteo_id INTEGER NOT NULL REFERENCES sorteos(id) ON DELETE CASCADE,
    numero TEXT NOT NULL,
    premio_decimo_cent INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (sorteo_id, numero)
);

-- 1.3.0 · Números ya comprobados en la lista del sorteo (cuándo); el premio sigue en «premiados»
CREATE TABLE IF NOT EXISTS comprobados (
    sorteo_id INTEGER NOT NULL REFERENCES sorteos(id) ON DELETE CASCADE,
    numero TEXT NOT NULL,
    comprobado_en TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    PRIMARY KEY (sorteo_id, numero)
);

-- 1.4.0 · Lista oficial leída del PDF (JSON de lista_oficial.leer_lista); solo propone, no pone premios
CREATE TABLE IF NOT EXISTS listas_oficiales (
    sorteo_id INTEGER PRIMARY KEY REFERENCES sorteos(id) ON DELETE CASCADE,
    datos TEXT NOT NULL,
    subida_en TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
"""

# Cómo se comparte una participación. Solo «vendido» genera deuda por sí solo; un cambio se compensa
# con lo que la otra persona me da a mí (la diferencia queda en el balance); un regalo no se paga.
TIPOS = ("vendido", "cambiado", "regalado")


def migrar(con):
    """Cambios de esquema sobre bases de datos ya existentes, sin perder datos (solo se añaden columnas)."""
    def columnas(tabla):
        return {r[1] for r in con.execute(f"PRAGMA table_info({tabla})")}
    for tabla in ("repartos", "compartidos"):
        cols = columnas(tabla)
        if "tipo" not in cols:      # 1.1.0: lo que ya había se queda como «vendido», que es como funcionaba
            con.execute(f"ALTER TABLE {tabla} ADD COLUMN tipo TEXT NOT NULL DEFAULT 'vendido'")
        if "confirmado" not in cols:
            con.execute(f"ALTER TABLE {tabla} ADD COLUMN confirmado INTEGER")
            con.execute(f"ALTER TABLE {tabla} ADD COLUMN confirmado_en TEXT")
    for tabla in ("billetes", "compartidos"):
        if "alias" not in columnas(tabla):
            con.execute(f"ALTER TABLE {tabla} ADD COLUMN alias TEXT NOT NULL DEFAULT ''")
    if "archivado" not in columnas("sorteos"):
        con.execute("ALTER TABLE sorteos ADD COLUMN archivado INTEGER NOT NULL DEFAULT 0")
    if "token" not in columnas("personas"):
        con.execute("ALTER TABLE personas ADD COLUMN token TEXT")
    con.execute("CREATE UNIQUE INDEX IF NOT EXISTS personas_token ON personas(token)")


DEFAULTS = {
    "titulo": "Lotería de Navidad",
    "sorteo_id": "",
    "telegram_token": "",
    "telegram_chats": "",
    "telegram_copia": "0",
    "telegram_copia_hash": "",
    # Acceso: usuario y hash de la contraseña (se crean en la primera pantalla, nunca en el compose)
    "admin_usuario": "",
    "admin_hash": "",
    # 2FA: secreto TOTP (vacío = desactivado) y hashes de los códigos de recuperación separados por comas
    "totp_secreto": "",
    "totp_recuperacion": "",
}


def ruta_bd(data_dir):
    return os.path.join(data_dir, ARCHIVO_BD)


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(ruta_bd(current_app.config["DATA_DIR"]), timeout=15)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def sorteo_por_defecto(hoy=None):
    """Navidad del año en curso (en enero todavía cuenta la del año anterior)."""
    hoy = hoy or date.today()
    anio = hoy.year - 1 if hoy.month == 1 else hoy.year
    return f"Navidad {anio}", f"{anio}-12-22"


def init_db(app):
    os.makedirs(app.config["DATA_DIR"], exist_ok=True)
    os.makedirs(os.path.join(app.config["DATA_DIR"], "resguardos"), exist_ok=True)
    # timeout: en Docker «web» y «copia» arrancan a la vez y los dos preparan la base de datos
    con = sqlite3.connect(ruta_bd(app.config["DATA_DIR"]), timeout=15)
    con.execute("PRAGMA journal_mode = WAL")
    con.executescript(SCHEMA)
    migrar(con)
    for k, v in DEFAULTS.items():
        con.execute("INSERT OR IGNORE INTO ajustes (clave, valor) VALUES (?, ?)", (k, v))
    if not con.execute("SELECT 1 FROM sorteos LIMIT 1").fetchone():
        nombre, fecha = sorteo_por_defecto()
        sid = con.execute("INSERT INTO sorteos (nombre, fecha) VALUES (?, ?)", (nombre, fecha)).lastrowid
        con.execute("UPDATE ajustes SET valor=? WHERE clave='sorteo_id'", (str(sid),))
    con.commit()
    con.close()


def ajustes():
    rows = get_db().execute("SELECT clave, valor FROM ajustes").fetchall()
    a = dict(DEFAULTS)
    a.update({r["clave"]: r["valor"] for r in rows})
    return a


def guardar_ajuste(clave, valor):
    get_db().execute(
        "INSERT INTO ajustes (clave, valor) VALUES (?, ?) "
        "ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor",
        (clave, str(valor)),
    )


# ---------------------------------------------------------------- sorteos

def sorteos():
    return get_db().execute("SELECT * FROM sorteos ORDER BY fecha DESC, id DESC").fetchall()


def sorteo_activo():
    db = get_db()
    sid = ajustes().get("sorteo_id")
    s = db.execute("SELECT * FROM sorteos WHERE id=?", (sid,)).fetchone() if sid else None
    return s or db.execute("SELECT * FROM sorteos ORDER BY archivado, fecha DESC, id DESC").fetchone()


# ---------------------------------------------------------------- personas

def personas():
    return get_db().execute("SELECT * FROM personas ORDER BY nombre COLLATE NOCASE").fetchall()


def persona_por_nombre(nombre, telefono=""):
    """Busca la persona por nombre (sin distinguir mayúsculas) o la crea. Si viene móvil y no tenía, se lo pone.
    Devuelve el id o None si no hay nombre."""
    nombre = " ".join((nombre or "").split())[:60]
    if not nombre:
        return None
    db = get_db()
    p = db.execute("SELECT * FROM personas WHERE nombre = ? COLLATE NOCASE", (nombre,)).fetchone()
    if p:
        if telefono and telefono != p["telefono"]:
            db.execute("UPDATE personas SET telefono=? WHERE id=?", (telefono, p["id"]))
        return p["id"]
    return db.execute("INSERT INTO personas (nombre, telefono) VALUES (?, ?)", (nombre, telefono)).lastrowid


def token_persona(pid, nuevo=False):
    """Token del enlace personal (se crea la primera vez; `nuevo` lo cambia y el enlace anterior deja de valer)."""
    import secrets
    db = get_db()
    t = None if nuevo else db.execute("SELECT token FROM personas WHERE id=?", (pid,)).fetchone()["token"]
    if not t:
        t = secrets.token_urlsafe(32)          # 256 bits: imposible de adivinar
        db.execute("UPDATE personas SET token=? WHERE id=?", (t, pid))
        db.commit()
    return t


def persona_por_token(token):
    if not token or len(token) < 20:
        return None
    return get_db().execute("SELECT * FROM personas WHERE token=?", (token,)).fetchone()


def origenes(sorteo_id):
    """Orígenes ya usados (para sugerirlos al escribir)."""
    return [r[0] for r in get_db().execute(
        "SELECT origen FROM billetes WHERE origen!='' UNION SELECT origen FROM compartidos WHERE origen!='' "
        "ORDER BY 1 COLLATE NOCASE")]


# ---------------------------------------------------------------- premios

def parte_premio(premio_decimo_cent, importe_cent, precio_decimo_cent):
    """Lo que corresponde de un premio por décimo a quien juega `importe_cent`. Redondeo al céntimo."""
    if not premio_decimo_cent or not importe_cent or not precio_decimo_cent:
        return 0
    return (premio_decimo_cent * importe_cent * 2 + precio_decimo_cent) // (precio_decimo_cent * 2)


EXENTO_CENT = 4_000_000      # 40.000 € por décimo exentos; del resto Hacienda retiene el 20 %


def neto_decimo(premio_decimo_cent):
    """Premio por décimo después de la retención de Hacienda."""
    p = premio_decimo_cent or 0
    return p - max(0, p - EXENTO_CENT) * 20 // 100


def premios(sorteo_id):
    """{numero: premio_decimo_cent} de los números con premio del sorteo."""
    return {r["numero"]: r["premio_decimo_cent"] for r in get_db().execute(
        "SELECT numero, premio_decimo_cent FROM premiados WHERE sorteo_id=? AND premio_decimo_cent>0", (sorteo_id,))}


# ---------------------------------------------------------------- consultas con cuentas

def debe_dinero(x):
    """Una participación vendida y sin pagar (los cambios y regalos van aparte en el balance)."""
    return x["tipo"] == "vendido" and not x["pagado"]


def billetes(sorteo):
    """Mis números con sus repartos y todas las cuentas hechas."""
    db = get_db()
    prem = premios(sorteo["id"])
    precio = sorteo["precio_decimo_cent"]
    filas = db.execute("SELECT * FROM billetes WHERE sorteo_id=? ORDER BY numero", (sorteo["id"],)).fetchall()
    reps = db.execute(
        "SELECT r.*, p.nombre, p.telefono FROM repartos r JOIN personas p ON p.id=r.persona_id "
        "JOIN billetes b ON b.id=r.billete_id WHERE b.sorteo_id=? ORDER BY r.id", (sorteo["id"],)).fetchall()
    numero_de = {b["id"]: b["numero"] for b in filas}
    por_billete = {}
    for r in reps:
        d = dict(r)
        pd = prem.get(numero_de[r["billete_id"]], 0)
        d["premio_cent"] = parte_premio(pd, r["importe_cent"], precio)
        d["premio_neto_cent"] = parte_premio(neto_decimo(pd), r["importe_cent"], precio)
        por_billete.setdefault(r["billete_id"], []).append(d)
    res = []
    for b in filas:
        d = dict(b)
        d["repartos"] = por_billete.get(b["id"], [])
        d["repartido_cent"] = sum(r["importe_cent"] for r in d["repartos"])
        d["mio_cent"] = d["importe_cent"] - d["repartido_cent"]
        d["por_cobrar_cent"] = sum(r["importe_cent"] for r in d["repartos"] if debe_dinero(r))
        d["premio_decimo_cent"] = prem.get(b["numero"], 0)
        d["premio_cent"] = parte_premio(d["premio_decimo_cent"], d["importe_cent"], precio)
        d["premio_repartir_cent"] = sum(r["premio_cent"] for r in d["repartos"])
        d["premio_por_pagar_cent"] = sum(r["premio_cent"] for r in d["repartos"] if not r["premio_pagado"])
        d["premio_mio_cent"] = d["premio_cent"] - d["premio_repartir_cent"]
        d["premio_neto_cent"] = parte_premio(neto_decimo(d["premio_decimo_cent"]), d["importe_cent"], precio)
        d["premio_mio_neto_cent"] = d["premio_neto_cent"] - sum(r["premio_neto_cent"] for r in d["repartos"])
        d["decimos"] = d["importe_cent"] / precio if precio else 0
        res.append(d)
    return res


def compartidos(sorteo):
    db = get_db()
    prem = premios(sorteo["id"])
    res = []
    for c in db.execute(
            "SELECT c.*, p.nombre, p.telefono FROM compartidos c JOIN personas p ON p.id=c.persona_id "
            "WHERE c.sorteo_id=? ORDER BY c.numero, p.nombre", (sorteo["id"],)):
        d = dict(c)
        d["premio_decimo_cent"] = prem.get(c["numero"], 0)
        d["premio_cent"] = parte_premio(d["premio_decimo_cent"], c["importe_cent"], sorteo["precio_decimo_cent"])
        d["premio_neto_cent"] = parte_premio(neto_decimo(d["premio_decimo_cent"]), c["importe_cent"],
                                             sorteo["precio_decimo_cent"])
        res.append(d)
    return res


def resumen(sorteo):
    """Totales del sorteo para la pantalla de inicio."""
    bs, cs = billetes(sorteo), compartidos(sorteo)
    r = {
        "n_billetes": len(bs),
        "comprado_cent": sum(b["importe_cent"] for b in bs),
        "repartido_cent": sum(b["repartido_cent"] for b in bs),
        "mio_en_mios_cent": sum(b["mio_cent"] for b in bs),
        "por_cobrar_cent": sum(b["por_cobrar_cent"] for b in bs),
        "n_por_cobrar": sum(1 for b in bs for x in b["repartos"] if debe_dinero(x)),
        "n_sin_enviar": sum(1 for b in bs for x in b["repartos"] if not x["enviado"]),
        "n_compartidos": len(cs),
        "juego_en_otros_cent": sum(c["importe_cent"] for c in cs),
        "por_pagar_cent": sum(c["importe_cent"] for c in cs if debe_dinero(c)),
        "n_por_pagar": sum(1 for c in cs if debe_dinero(c)),
        "sin_resguardo": sum(1 for c in cs if not c["foto"]),
        "premio_mio_cent": sum(b["premio_mio_cent"] for b in bs) + sum(c["premio_cent"] for c in cs),
        "premio_mio_neto_cent": sum(b["premio_mio_neto_cent"] for b in bs) + sum(c["premio_neto_cent"] for c in cs),
        "premio_por_pagar_cent": sum(b["premio_por_pagar_cent"] for b in bs),
        "premio_por_cobrar_cent": sum(c["premio_cent"] for c in cs if not c["cobrado"]),
        "extras": [x for x in bs + cs if x["premio_extra"]],
    }
    r["juego_total_cent"] = r["mio_en_mios_cent"] + r["juego_en_otros_cent"]
    r["premiados"] = [b for b in bs if b["premio_cent"]] + [c for c in cs if c["premio_cent"]]
    return r


def numeros_jugados(sorteo_id):
    """Todos los números que juego en el sorteo (míos y compartidos), sin repetir, con lo que juego en cada uno."""
    return get_db().execute(
        "SELECT numero, MAX(alias) AS alias, SUM(importe) AS importe_cent, GROUP_CONCAT(de, ' · ') AS de FROM ("
        " SELECT numero, alias, importe_cent AS importe, 'mío' AS de FROM billetes WHERE sorteo_id=?"
        " UNION ALL SELECT c.numero, c.alias, c.importe_cent, p.nombre FROM compartidos c JOIN personas p ON p.id=c.persona_id"
        " WHERE c.sorteo_id=?) GROUP BY numero ORDER BY numero", (sorteo_id, sorteo_id)).fetchall()


def liquidaciones(persona_id=None, lista_sorteos=(), todos=False):
    """Pagos y condonaciones que cuentan en la vista: los de esos sorteos y, en «todos», también los generales."""
    ids = [s["id"] for s in lista_sorteos]
    donde = f"(sorteo_id IN ({','.join('?' * len(ids))})" + (" OR sorteo_id IS NULL)" if todos else ")")
    args = list(ids)
    if persona_id is not None:
        donde += " AND persona_id=?"
        args.append(persona_id)
    return get_db().execute(f"SELECT * FROM liquidaciones WHERE {donde} ORDER BY fecha DESC, id DESC", args).fetchall()


def balance_personas(lista_sorteos, todos=False):
    """Balance con cada persona en los sorteos dados. {persona_id: {...}}.

    Signo del neto: positivo = me debe, negativo = le debo. Entra:
      · vendido sin pagar: lo que me deben / lo que debo;
      · cambiado sin saldar: lo que le doy cuenta a mi favor y lo que me da, en contra,
        así un cambio igualado queda en 0 y solo pesa la diferencia;
      · regalado: no cuenta dinero (se enseña aparte);
      · premios: lo que me toca cobrar y no he cobrado, y lo que tengo que pagar y no he pagado.
    """
    c = {}

    def de(pid):
        return c.setdefault(pid, {
            "me_debe": 0, "le_debo": 0, "cambio_doy": 0, "cambio_recibo": 0,
            "regalo_doy": 0, "regalo_recibo": 0, "premio_le_debo": 0, "premio_me_debe": 0,
            "repartos": [], "compartidos": []})

    for s in lista_sorteos:
        for b in billetes(s):
            for r in b["repartos"]:
                x = de(r["persona_id"])
                x["repartos"].append((b, r, s))
                if debe_dinero(r):
                    x["me_debe"] += r["importe_cent"]
                elif r["tipo"] == "cambiado" and not r["pagado"]:
                    x["cambio_doy"] += r["importe_cent"]
                elif r["tipo"] == "regalado":
                    x["regalo_doy"] += r["importe_cent"]
                if not r["premio_pagado"]:
                    x["premio_le_debo"] += r["premio_cent"]
        for cc in compartidos(s):
            x = de(cc["persona_id"])
            x["compartidos"].append((cc, s))
            if debe_dinero(cc):
                x["le_debo"] += cc["importe_cent"]
            elif cc["tipo"] == "cambiado" and not cc["pagado"]:
                x["cambio_recibo"] += cc["importe_cent"]
            elif cc["tipo"] == "regalado":
                x["regalo_recibo"] += cc["importe_cent"]
            if not cc["cobrado"]:
                x["premio_me_debe"] += cc["premio_cent"]
    for li in liquidaciones(None, lista_sorteos, todos):
        x = de(li["persona_id"])
        x.setdefault("liquidaciones", []).append(li)
    for x in c.values():
        x.setdefault("liquidaciones", [])
        x["cambio_dif"] = x["cambio_doy"] - x["cambio_recibo"]
        x["dinero"] = x["me_debe"] - x["le_debo"] + x["cambio_dif"]
        x["premios"] = x["premio_me_debe"] - x["premio_le_debo"]
        x["liquidado"] = sum(li["importe_cent"] for li in x["liquidaciones"])
        x["bruto"] = x["dinero"] + x["premios"]
        x["neto"] = x["bruto"] - x["liquidado"]
    return c


# ---------------------------------------------------------------- 1.3.0 · comprobación y resumen total

def comprobados(sorteo_id):
    """{numero: comprobado_en} de los números ya comprobados en el sorteo."""
    return {r["numero"]: r["comprobado_en"] for r in get_db().execute(
        "SELECT numero, comprobado_en FROM comprobados WHERE sorteo_id=?", (sorteo_id,))}


def marcar_comprobado(sorteo_id, numero, si=True):
    db = get_db()
    if si:
        db.execute("INSERT INTO comprobados (sorteo_id, numero) VALUES (?, ?) "
                   "ON CONFLICT(sorteo_id, numero) DO UPDATE SET comprobado_en=datetime('now','localtime')",
                   (sorteo_id, numero))
    else:
        db.execute("DELETE FROM comprobados WHERE sorteo_id=? AND numero=?", (sorteo_id, numero))


def lista_oficial(sorteo):
    """La lista subida para este sorteo, o None. Si después cambian su fecha o el precio, deja de valer."""
    r = get_db().execute("SELECT datos FROM listas_oficiales WHERE sorteo_id=?", (sorteo["id"],)).fetchone()
    lista = json.loads(r["datos"]) if r else None
    if lista and lista["fecha"] == sorteo["fecha"] and sorteo["precio_decimo_cent"] == LO.PRECIO_DECIMO_CENT:
        return lista
    return None


def guardar_lista_oficial(sorteo_id, lista):
    get_db().execute(
        "INSERT INTO listas_oficiales (sorteo_id, datos) VALUES (?, ?) ON CONFLICT(sorteo_id) "
        "DO UPDATE SET datos=excluded.datos, subida_en=datetime('now','localtime')", (sorteo_id, json.dumps(lista)))


def lista_comprobacion(sorteo):
    """Cada número que juego (mío y/o compartido), una vez, con su estado de comprobación y las cuentas del premio.

    premio_cent / premio_neto_cent: mi parte (lo mío de mis números menos lo repartido, más lo que me comparten).
    premio_llevo_cent: premio de todo lo que llevo en ese número (incluye lo que es de otros).
    detectado / detectado_cent: lo que dice la lista oficial por décimo (None si no hay lista cargada).
    difiere: ya hay un premio puesto o está comprobado, y la lista dice otra cosa."""
    hechos = comprobados(sorteo["id"])
    oficial = lista_oficial(sorteo)
    nums = {}

    def de(x):
        return nums.setdefault(x["numero"], {
            "numero": x["numero"], "alias": "", "mios": [], "compartidos": [], "importe_cent": 0, "mio_cent": 0,
            "premio_decimo_cent": x["premio_decimo_cent"], "premio_cent": 0, "premio_neto_cent": 0,
            "premio_llevo_cent": 0, "premio_otros_cent": 0})

    for b in billetes(sorteo):
        n = de(b)
        n["mios"].append(b)
        n["alias"] = n["alias"] or b["alias"]
        n["importe_cent"] += b["importe_cent"]
        n["mio_cent"] += b["mio_cent"]
        n["premio_cent"] += b["premio_mio_cent"]
        n["premio_neto_cent"] += b["premio_mio_neto_cent"]
        n["premio_llevo_cent"] += b["premio_cent"]
        n["premio_otros_cent"] += b["premio_repartir_cent"]
    for c in compartidos(sorteo):
        n = de(c)
        n["compartidos"].append(c)
        n["alias"] = n["alias"] or c["alias"]
        n["importe_cent"] += c["importe_cent"]
        n["mio_cent"] += c["importe_cent"]
        n["premio_cent"] += c["premio_cent"]
        n["premio_neto_cent"] += c["premio_neto_cent"]
        n["premio_llevo_cent"] += c["premio_cent"]
    res = []
    for numero in sorted(nums):
        n = nums[numero]
        n["comprobado_en"] = hechos.get(numero)
        n["detectado"] = LO.premio_de(oficial, numero) if oficial else None
        n["detectado_cent"] = sum(cent for _, cent in n["detectado"] or [])
        n["difiere"] = bool(oficial and n["detectado_cent"] != n["premio_decimo_cent"]
                            and (n["comprobado_en"] or n["premio_decimo_cent"]))
        res.append(n)
    return res


def resumen_total(sorteo):
    """Todo el sorteo en una cuenta: lo gastado, lo que cuesta de verdad, lo pendiente con las personas
    (igual que el balance por persona), el premio y el beneficio neto. Importes en céntimos."""
    bs, cs = billetes(sorteo), compartidos(sorteo)
    reps = [x for b in bs for x in b["repartos"]]
    r = resumen(sorteo)

    def suma(filas, tipo):
        return sum(x["importe_cent"] for x in filas if x["tipo"] == tipo)

    t = {
        "comprado_cent": r["comprado_cent"],
        "pago_otros_cent": suma(cs, "vendido"),
        "vendo_cent": suma(reps, "vendido"),
        "cambio_doy_cent": suma(reps, "cambiado"),
        "cambio_recibo_cent": suma(cs, "cambiado"),
        "regalo_doy_cent": suma(reps, "regalado"),
        "regalo_recibo_cent": suma(cs, "regalado"),
        "juego_cent": r["juego_total_cent"],
        "premio_cent": r["premio_mio_cent"],
        "premio_neto_cent": r["premio_mio_neto_cent"],
        "premio_llevo_cent": sum(b["premio_cent"] for b in bs) + sum(c["premio_cent"] for c in cs),
        "premio_otros_cent": sum(b["premio_repartir_cent"] for b in bs),
    }
    t["gastado_cent"] = t["comprado_cent"] + t["pago_otros_cent"]
    t["cambio_dif_cent"] = t["cambio_doy_cent"] - t["cambio_recibo_cent"]
    # Condonar es dinero que no vuelve (o que me ahorro): cambia lo que me cuesta. Un pago en metálico no.
    t["condonado_cent"] = sum(li["importe_cent"] for li in liquidaciones(None, [sorteo]) if li["tipo"] == "condonacion")
    # Lo que me cuesta jugar cuando todo el mundo haya pagado: lo gastado menos lo que vendo y la diferencia de cambios
    t["coste_cent"] = t["gastado_cent"] - t["vendo_cent"] - t["cambio_dif_cent"] + t["condonado_cent"]
    t["beneficio_cent"] = t["premio_cent"] - t["coste_cent"]
    t["beneficio_neto_cent"] = t["premio_neto_cent"] - t["coste_cent"]

    # Cuentas pendientes con las personas: las mismas cifras que el balance por persona
    cuentas = balance_personas([sorteo]).values()
    for k in ("me_debe", "le_debo", "cambio_dif", "premio_me_debe", "premio_le_debo", "liquidado", "neto"):
        t["p_" + k] = sum(x[k] for x in cuentas)
    t["cambio_pend_cent"] = t.pop("p_cambio_dif")
    t["me_deben_cent"] = sum(x["neto"] for x in cuentas if x["neto"] > 0)
    t["debo_cent"] = -sum(x["neto"] for x in cuentas if x["neto"] < 0)
    t["n_me_deben"] = sum(1 for x in cuentas if x["neto"] > 0)
    t["n_debo"] = sum(1 for x in cuentas if x["neto"] < 0)

    lista = lista_comprobacion(sorteo)
    t["n_numeros"] = len(lista)
    t["n_comprobados"] = sum(1 for n in lista if n["comprobado_en"])
    t["n_premiados"] = sum(1 for n in lista if n["premio_decimo_cent"])
    return t

# SPDX-License-Identifier: GPL-3.0-or-later
# Lotería · Code por Hombrelobo
"""Acceso a SQLite: esquema, ajustes, consultas y cuentas (importes siempre en céntimos)."""
import os
import sqlite3
from datetime import date

from flask import current_app, g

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
    precio_decimo_cent INTEGER NOT NULL DEFAULT 2000
);

-- Agenda común: a quién le comparto y quién me comparte
CREATE TABLE IF NOT EXISTS personas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nombre TEXT NOT NULL,
    telefono TEXT NOT NULL DEFAULT '',
    notas TEXT NOT NULL DEFAULT ''
);

-- A) Mis números: lo que he comprado yo
CREATE TABLE IF NOT EXISTS billetes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sorteo_id INTEGER NOT NULL REFERENCES sorteos(id) ON DELETE CASCADE,
    numero TEXT NOT NULL,                       -- 5 cifras: «07345»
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
    pagado INTEGER NOT NULL DEFAULT 0,          -- 1 = ya me ha pagado su parte
    premio_pagado INTEGER NOT NULL DEFAULT 0,   -- 1 = ya le he pagado su parte del premio
    enviado TEXT,                               -- cuándo le mandé el resguardo por WhatsApp
    notas TEXT NOT NULL DEFAULT '',
    creado TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- B) Me comparten a mí
CREATE TABLE IF NOT EXISTS compartidos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    sorteo_id INTEGER NOT NULL REFERENCES sorteos(id) ON DELETE CASCADE,
    numero TEXT NOT NULL,
    persona_id INTEGER NOT NULL REFERENCES personas(id),
    origen TEXT NOT NULL DEFAULT '',
    importe_cent INTEGER NOT NULL CHECK (importe_cent > 0),   -- lo que juego yo
    pagado INTEGER NOT NULL DEFAULT 0,          -- 1 = ya le he pagado mi parte
    foto TEXT,                                  -- resguardo de que me lo comparte
    premio_extra TEXT NOT NULL DEFAULT '',
    premio_extra_estado TEXT NOT NULL DEFAULT 'pendiente'
        CHECK (premio_extra_estado IN ('pendiente', 'tocado', 'no')),
    cobrado INTEGER NOT NULL DEFAULT 0,         -- 1 = ya he cobrado mi parte del premio
    notas TEXT NOT NULL DEFAULT '',
    creado TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- Premio de cada número en cada sorteo, por décimo (lo mete el usuario a mano)
CREATE TABLE IF NOT EXISTS premiados (
    sorteo_id INTEGER NOT NULL REFERENCES sorteos(id) ON DELETE CASCADE,
    numero TEXT NOT NULL,
    premio_decimo_cent INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (sorteo_id, numero)
);
"""

DEFAULTS = {
    "titulo": "Lotería de Navidad",
    "sorteo_id": "",
    "telegram_token": "",
    "telegram_chats": "",
    "telegram_copia": "0",
    "telegram_copia_hash": "",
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
    return s or db.execute("SELECT * FROM sorteos ORDER BY fecha DESC, id DESC").fetchone()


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
        d["por_cobrar_cent"] = sum(r["importe_cent"] for r in d["repartos"] if not r["pagado"])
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
        "n_por_cobrar": sum(1 for b in bs for x in b["repartos"] if not x["pagado"]),
        "n_sin_enviar": sum(1 for b in bs for x in b["repartos"] if not x["enviado"]),
        "n_compartidos": len(cs),
        "juego_en_otros_cent": sum(c["importe_cent"] for c in cs),
        "por_pagar_cent": sum(c["importe_cent"] for c in cs if not c["pagado"]),
        "n_por_pagar": sum(1 for c in cs if not c["pagado"]),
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
        "SELECT numero, SUM(importe) AS importe_cent, GROUP_CONCAT(de, ' · ') AS de FROM ("
        " SELECT numero, importe_cent AS importe, 'mío' AS de FROM billetes WHERE sorteo_id=?"
        " UNION ALL SELECT c.numero, c.importe_cent, p.nombre FROM compartidos c JOIN personas p ON p.id=c.persona_id"
        " WHERE c.sorteo_id=?) GROUP BY numero ORDER BY numero", (sorteo_id, sorteo_id)).fetchall()

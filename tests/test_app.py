# SPDX-License-Identifier: GPL-3.0-or-later
# Lotería · Code por Hombrelobo
"""Prueba de extremo a extremo:  python3 tests/test_app.py   (o  python -m pytest -q)"""
import io
import os
import re
import sys
import tempfile
import zipfile
from urllib.parse import unquote

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from loteria import a_cent, create_app, decimos_txt, euros, numero_valido, telefono_wa  # noqa: E402
from loteria import db as D  # noqa: E402
from loteria import lista_oficial as LO  # noqa: E402


def _csrf(html):
    return re.search(r'name="_csrf" value="([^"]+)"', html).group(1)


def _png():
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), (200, 30, 30)).save(buf, "PNG")
    buf.seek(0)
    return buf


def test_utilidades():
    assert euros(2000) == "20 €" and euros(250) == "2,50 €" and euros(40000000) == "400.000 €"
    assert a_cent("5") == 500 and a_cent("2,5") == 250 and a_cent("1.000") == 100000 and a_cent("x") is None
    assert numero_valido("7345") == "07345" and numero_valido("123456") is None and numero_valido("12a") is None
    assert telefono_wa("600 11 22 33") == "34600112233" and telefono_wa("123") == ""
    assert decimos_txt(4000, 2000) == "2 décimos" and decimos_txt(1000, 2000) == "medio décimo"
    assert D.parte_premio(40000000, 500, 2000) == 10000000           # 5 € del gordo = 100.000 €
    assert D.neto_decimo(40000000) == 32800000                         # 400.000 − 20 % de 360.000
    assert D.neto_decimo(10000) == 10000                               # pedrea: sin retención


def test_flujo_completo():
    tmp = tempfile.mkdtemp()
    app = create_app({"DATA_DIR": tmp, "PASSWORD": "secreta", "SECRET_KEY": "x", "TESTING": True})
    from loteria import telegram as tg
    avisos = []
    tg.enviar_en_segundo_plano = lambda token, chats, texto: avisos.append(texto)

    c = app.test_client()
    # Todo pide contraseña
    r = c.get("/")
    assert r.status_code == 302 and "/entrar" in r.headers["Location"]
    r = c.get("/entrar")
    tok = _csrf(r.text)
    assert "Usuario o contraseña incorrectos" in c.post("/entrar", data={"_csrf": tok, "usuario": "admin", "clave": "mala"}).text
    assert c.post("/entrar", data={"_csrf": tok, "usuario": "admin", "clave": "secreta"}).status_code == 302
    r = c.get("/")
    assert r.status_code == 200 and "Navidad" in r.text
    assert "Versión " + open(os.path.join(RAIZ, "VERSION")).read().strip() in r.text
    tok = _csrf(c.get("/ajustes").text)

    # A) Mis números: un décimo con foto y premio asociado
    r = c.post("/mios/nuevo", data={"_csrf": tok, "numero": "7345", "importe": "40", "origen": "Bar Manolo",
                                   "premio_extra": "Sorteo de la cesta del bar", "foto": (_png(), "decimo.png")},
               content_type="multipart/form-data")
    assert r.status_code == 302
    bid = int(r.headers["Location"].rstrip("/").split("/")[-1])
    r = c.get(f"/mios/{bid}")
    assert "07345" in r.text and "Bar Manolo" in r.text and "2 décimos" in r.text
    foto = re.search(r"/resguardos/([0-9a-f]{32}\.jpg)", r.text).group(1)
    assert c.get(f"/resguardos/{foto}").status_code == 200
    assert c.get("/resguardos/..%2Floteria.db").status_code == 404
    # Repetido: no
    r = c.post("/mios/nuevo", data={"_csrf": tok, "numero": "07345", "importe": "20"})
    assert "ya está en tus números" in r.text

    # Repartos
    r = c.post(f"/mios/{bid}/repartir", data={"_csrf": tok, "persona": "Ana García", "telefono": "600 11 22 33",
                                              "importe": "5"})
    assert r.status_code == 302
    c.post(f"/mios/{bid}/repartir", data={"_csrf": tok, "persona": "luis", "importe": "10", "pagado": "1"})
    r = c.post(f"/mios/{bid}/repartir", data={"_csrf": tok, "persona": "Pepe", "importe": "30"}, follow_redirects=True)
    assert "No llega" in r.text
    with app.app_context():
        b = D.billetes(D.sorteo_activo())[0]
    assert b["repartido_cent"] == 1500 and b["mio_cent"] == 2500 and b["por_cobrar_cent"] == 500
    ana = next(x for x in b["repartos"] if x["nombre"] == "Ana García")
    luis = next(x for x in b["repartos"] if x["nombre"] == "luis")

    # WhatsApp con el mensaje escrito; marca «enviado»
    r = c.post(f"/reparto/{ana['id']}/whatsapp", data={"_csrf": tok})
    assert r.status_code == 302 and r.headers["Location"].startswith("https://wa.me/34600112233?text=")
    texto = unquote(r.headers["Location"])
    assert "07345" in texto and "5 €" in texto and "Pendiente de pago" in texto and "cesta del bar" in texto
    r = c.post(f"/reparto/{luis['id']}/whatsapp", data={"_csrf": tok}, follow_redirects=True)
    assert "no tiene un móvil válido" in r.text
    c.post(f"/reparto/{ana['id']}/pagado", data={"_csrf": tok})
    with app.app_context():
        b = D.billetes(D.sorteo_activo())[0]
    assert b["por_cobrar_cent"] == 0
    assert next(x for x in b["repartos"] if x["id"] == ana["id"])["enviado"]

    # B) Me comparten
    r = c.post("/conmigo/nuevo", data={"_csrf": tok, "numero": "11111", "persona": "ana garcía", "importe": "5",
                                      "foto": (io.BytesIO(b"%PDF-1.4 prueba"), "resguardo.pdf")},
               content_type="multipart/form-data")
    assert r.status_code == 302
    cid = int(r.headers["Location"].rstrip("/").split("/")[-1])
    r = c.get(f"/conmigo/{cid}")
    assert "11111" in r.text and "Ana García" in r.text and "Le debo 5 €" in r.text and "Ver PDF" in r.text
    with app.app_context():
        assert len(D.personas()) == 2                      # «ana garcía» es la misma Ana
    c.post("/conmigo/nuevo", data={"_csrf": tok, "numero": "22222", "persona": "Marta", "telefono": "699 00 00 00",
                                  "importe": "10", "pagado": "1"})

    r = c.get("/")
    assert "Me deben" not in r.text and "Debo yo" in r.text
    r = c.get("/personas")
    assert "le debes 5 €" in r.text

    # Premios: el gordo al 07345 y la pedrea al 11111
    r = c.get("/premios")
    assert "07345" in r.text and "11111" in r.text and "22222" in r.text
    tg_tok = None
    with app.app_context():
        D.guardar_ajuste("telegram_token", "123:abc"); D.guardar_ajuste("telegram_chats", "1"); D.get_db().commit()
    r = c.post("/premios", data={"_csrf": tok, "premio_07345": "400.000", "premio_11111": "100", "premio_22222": "",
                                "extra_billetes_%d" % bid: "tocado"})
    assert r.status_code == 302 and avisos and "07345" in avisos[-1]
    with app.app_context():
        s = D.sorteo_activo()
        b = D.billetes(s)[0]
        cs = D.compartidos(s)
        res = D.resumen(s)
    assert b["premio_cent"] == 80000000 and b["premio_extra_estado"] == "tocado"
    assert next(x for x in b["repartos"] if x["id"] == ana["id"])["premio_cent"] == 10000000
    assert b["premio_mio_cent"] == 80000000 - 10000000 - 20000000
    assert next(x for x in cs if x["numero"] == "11111")["premio_cent"] == 2500
    assert res["premio_mio_cent"] == 50000000 + 2500
    assert res["premio_mio_neto_cent"] < res["premio_mio_cent"]
    r = c.post(f"/reparto/{ana['id']}/whatsapp_premio", data={"_csrf": tok})
    texto = unquote(r.headers["Location"])
    assert "tiene premio" in texto and "100.000 €" in texto and "después de Hacienda" in texto
    assert "Te ha tocado" in c.get("/").text

    # CSV y copia .zip con las fotos; importar la copia
    r = c.get("/loteria.csv")
    assert r.status_code == 200 and "07345" in r.text and "me comparten" in r.text
    r = c.get("/copia.zip")
    z = zipfile.ZipFile(io.BytesIO(r.data))
    assert "loteria.db" in z.namelist() and any(n.startswith("resguardos/") for n in z.namelist())
    r = c.post("/importar", data={"_csrf": tok, "confirmo": "1", "copia": (io.BytesIO(r.data), "copia.zip")},
               content_type="multipart/form-data", follow_redirects=True)
    assert "Copia importada" in r.text
    assert c.get(f"/resguardos/{foto}").status_code == 200

    # Otro sorteo: empieza vacío y el anterior se conserva
    r = c.post("/ajustes", data={"_csrf": tok, "accion": "sorteo_nuevo", "nombre": "El Niño 2027",
                                "fecha": "2027-01-06", "precio": "20"}, follow_redirects=True)
    assert "El Niño 2027" in r.text
    assert "Aún no has apuntado" in c.get("/mios").text
    r = c.post("/ajustes", data={"_csrf": tok, "accion": "sorteo_borrar", "frase": "borrar sorteo"}, follow_redirects=True)
    assert "borrado" in r.text
    assert "07345" in c.get("/mios").text

    # Sin CSRF no se puede tocar nada
    assert c.post(f"/mios/{bid}/borrar", data={}).status_code == 400
    assert c.get("/salir").status_code == 302 and c.get("/mios").status_code == 302


def test_balance_tipos_y_enlace():
    tmp = tempfile.mkdtemp()
    app = create_app({"DATA_DIR": tmp, "PASSWORD": "s", "SECRET_KEY": "x", "TESTING": True,
                      "URL_BASE": "http://192.168.1.5:8530"})
    c = app.test_client()
    tok = _csrf(c.get("/entrar").text)
    c.post("/entrar", data={"_csrf": tok, "usuario": "admin", "clave": "s"})
    tok = _csrf(c.get("/ajustes").text)
    r = c.post("/mios/nuevo", data={"_csrf": tok, "numero": "12345", "importe": "60", "premio_extra": "Cesta",
                                   "alias": "Oficina"})
    bid = int(r.headers["Location"].rstrip("/").split("/")[-1])
    assert "premio asociado" in c.get("/mios").text and ">🧺 pendiente<" not in c.get("/mios").text
    # A Eva: 10 € vendidos, 10 € cambiados (ella me cambia 5 €) y 5 € regalados
    for imp, tipo in (("10", "vendido"), ("10", "cambiado"), ("5", "regalado")):
        c.post(f"/mios/{bid}/repartir", data={"_csrf": tok, "persona": "Eva", "telefono": "600 00 00 01",
                                              "importe": imp, "tipo": tipo, "pagado": "1" if tipo == "regalado" else ""})
    c.post("/conmigo/nuevo", data={"_csrf": tok, "numero": "54321", "persona": "eva", "importe": "5", "tipo": "cambiado"})
    with app.app_context():
        s = D.sorteo_activo()
        x = next(iter(D.balance_personas([s]).values()))
        res = D.resumen(s)
    assert x["me_debe"] == 1000 and x["cambio_dif"] == 500 and x["regalo_doy"] == 500 and x["neto"] == 1500
    assert res["por_cobrar_cent"] == 1000 and res["por_pagar_cent"] == 0      # cambios y regalos no son deuda
    assert all(r["pagado"] == 0 for r in D_repartos(app))                    # un regalo nunca queda «pagado»
    r = c.get("/personas")
    assert "te debe 15 €" in r.text
    pid = x["repartos"][0][1]["persona_id"]
    r = c.get(f"/personas/{pid}")
    assert "Te debe 15 €" in r.text and "Regalos" in r.text and "192.168.1.5:8530/p/" in r.text
    # Un solo WhatsApp con todo y el enlace
    r = c.post(f"/personas/{pid}/whatsapp", data={"_csrf": tok})
    texto = unquote(r.headers["Location"])
    assert texto.count("*12345 oficina*") == 3 and "*54321*" in texto and "me debes 15 €" in texto and "/p/" in texto
    assert "🎁 Es un regalo" in texto
    assert "*12345 oficina*" in texto
    assert '12345 <span class="alias">Oficina</span>' in c.get("/mios").text
    assert all(r["enviado"] for r in D_repartos(app))
    # Enlace personal: sin contraseña, solo lo suyo
    enlace = re.search(r"/p/[A-Za-z0-9_-]+", texto).group(0)
    p = app.test_client()
    r = p.get(enlace)
    assert r.status_code == 200 and "12345" in r.text and "Mis números" not in r.text
    assert p.get("/personas").status_code == 302 and p.get("/p/" + "x" * 24).status_code == 404
    rid = D_repartos(app)[0]["id"]
    ptok = _csrf(r.text)
    assert p.post(f"{enlace}/r/{rid}/si", data={"_csrf": ptok}).status_code == 302
    assert p.post(f"{enlace}/r/9999/si", data={"_csrf": ptok}).status_code == 404
    assert D_repartos(app)[0]["confirmado"] == 1
    assert "confirmado" in c.get(f"/personas/{pid}").text
    # Cambiar el importe deshace la confirmación; cambiar el enlace invalida el viejo
    c.post(f"/reparto/{rid}/editar", data={"_csrf": tok, "importe": "15", "tipo": "vendido"})
    assert D_repartos(app)[0]["confirmado"] is None
    c.post(f"/personas/{pid}", data={"_csrf": tok, "accion": "enlace_nuevo"})
    assert p.get(enlace).status_code == 404


def D_repartos(app):
    with app.app_context():
        return [dict(r) for r in D.get_db().execute("SELECT * FROM repartos ORDER BY id")]


def test_migracion_sin_perder_datos():
    """Una base de datos de la 1.0.0 (sin tipo, confirmado ni token) se actualiza sola y conserva todo."""
    import sqlite3
    tmp = tempfile.mkdtemp()
    viejo = D.SCHEMA.replace("    tipo TEXT NOT NULL DEFAULT 'vendido',       -- vendido / cambiado / regalado (ver TIPOS)\n", "")
    viejo = re.sub(r"    confirmado INTEGER,.*\n    confirmado_en TEXT,\n", "", viejo)
    viejo = viejo.replace("    notas TEXT NOT NULL DEFAULT '',\n    token TEXT", "    notas TEXT NOT NULL DEFAULT ''")
    viejo = re.sub(r"    alias TEXT NOT NULL DEFAULT '',.*\n", "", viejo)
    viejo = viejo.split("-- 1.3.0")[0]           # sin la tabla de comprobados
    con = sqlite3.connect(os.path.join(tmp, D.ARCHIVO_BD))
    con.executescript(viejo)
    con.executescript("INSERT INTO sorteos (nombre, fecha) VALUES ('Navidad 2026', '2026-12-22');"
                      "INSERT INTO personas (nombre) VALUES ('Ana');"
                      "INSERT INTO billetes (sorteo_id, numero, importe_cent) VALUES (1, '00001', 2000);"
                      "INSERT INTO repartos (billete_id, persona_id, importe_cent) VALUES (1, 1, 500);"
                      "INSERT INTO compartidos (sorteo_id, numero, persona_id, importe_cent) VALUES (1, '00002', 1, 300);")
    con.commit()
    assert "tipo" not in {r[1] for r in con.execute("PRAGMA table_info(repartos)")}
    con.close()
    app = create_app({"DATA_DIR": tmp, "PASSWORD": "s", "SECRET_KEY": "x", "TESTING": True})
    with app.app_context():
        r = dict(D.get_db().execute("SELECT * FROM repartos").fetchone())
        b = D.balance_personas([D.sorteo_activo()])[1]
    assert "alias" not in viejo
    assert r["tipo"] == "vendido" and r["importe_cent"] == 500 and r["confirmado"] is None
    assert b["neto"] == 200
    with app.app_context():      # 1.3.0: la tabla de comprobados se crea sola
        assert D.comprobados(1) == {}


def _entrar(c, usuario="admin", clave="s"):
    tok = _csrf(c.get("/entrar").text)
    return c.post("/entrar", data={"_csrf": tok, "usuario": usuario, "clave": clave})


def test_totp_compatible():
    """El URI y los códigos son los que espera una app de autenticación (vector RFC 6238 y pyotp si está)."""
    import base64
    from urllib.parse import urlparse, parse_qs
    from loteria import seguridad as SEG
    assert SEG.totp_ahora(base64.b32encode(b"12345678901234567890").decode(), 59) == "287082"
    sec = SEG.nuevo_secreto()
    assert len(sec) == 32 and set(sec) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZ234567")
    u = urlparse(SEG.uri_otpauth(sec, "lobo"))
    q = parse_qs(u.query)
    assert u.scheme == "otpauth" and u.netloc == "totp" and u.path == "/Loteria:lobo"
    assert q == {"secret": [sec], "issuer": ["Loteria"], "algorithm": ["SHA1"], "digits": ["6"], "period": ["30"]}
    try:
        import pyotp
    except ImportError:
        return
    t = pyotp.parse_uri(SEG.uri_otpauth(sec, "lobo"))
    assert t.now() == SEG.totp_ahora(sec) and SEG.totp_valido(sec, t.now())


def test_primera_vez_2fa_y_limite():
    from loteria import seguridad as SEG
    tmp = tempfile.mkdtemp()
    app = create_app({"DATA_DIR": tmp, "PASSWORD": "", "SECRET_KEY": "x", "TESTING": True})
    c = app.test_client()
    # Sin usuario: todo lleva a /configurar, que pide el código del registro
    assert "/configurar" in c.get("/mios").headers["Location"]
    tok = _csrf(c.get("/configurar").text)
    r = c.post("/configurar", data={"_csrf": tok, "codigo": "00000000", "usuario": "lobo", "clave": "x" * 12, "clave2": "x" * 12})
    assert "no es el del registro" in r.text
    codigo = open(os.path.join(tmp, SEG.ARCHIVO_CODIGO)).read().strip()
    r = c.post("/configurar", data={"_csrf": tok, "codigo": codigo, "usuario": "lobo", "clave": "contraseña-larga",
                                   "clave2": "contraseña-larga"})
    assert r.status_code == 302 and not os.path.exists(os.path.join(tmp, SEG.ARCHIVO_CODIGO))
    with app.app_context():
        a = D.ajustes()
    assert a["admin_usuario"] == "lobo" and a["admin_hash"].startswith(("scrypt:", "pbkdf2:")) and "contraseña" not in a["admin_hash"]
    assert c.get("/configurar").status_code == 302                       # ya no se puede volver a configurar
    # Cabeceras de seguridad
    r = c.get("/")
    assert r.headers["X-Frame-Options"] == "DENY" and "default-src 'self'" in r.headers["Content-Security-Policy"]
    # Activar 2FA
    tok = _csrf(c.get("/ajustes").text)
    c.post("/ajustes/acceso", data={"_csrf": tok, "accion": "totp_empezar"})
    with c.session_transaction() as ses:
        secreto = ses["totp_nuevo"]
    html = c.get("/ajustes").text
    assert "<svg" in html and "viewBox" in html and 'width="' not in html.split("<svg")[1].split(">")[0]
    assert SEG.secreto_legible(secreto) in html
    mal = "000000" if SEG.totp_ahora(secreto) != "000000" else "111111"
    assert "no cuadra" in c.post("/ajustes/acceso", data={"_csrf": tok, "accion": "totp_activar", "codigo": mal},
                                 follow_redirects=True).text
    r = c.post("/ajustes/acceso", data={"_csrf": tok, "accion": "totp_activar", "codigo": SEG.totp_ahora(secreto)},
               follow_redirects=True)
    rec = re.search(r"([0-9a-f]{6}-[0-9a-f]{6})", r.text).group(1)
    c.get("/salir")
    # Entrar: contraseña y luego código
    r = _entrar(c, "Lobo", "contraseña-larga")
    assert "/entrar/codigo" in r.headers["Location"] and c.get("/mios").status_code == 302
    tok = _csrf(c.get("/entrar/codigo").text)
    assert "Código incorrecto" in c.post("/entrar/codigo", data={"_csrf": tok, "codigo": "123456"}).text
    assert c.post("/entrar/codigo", data={"_csrf": tok, "codigo": SEG.totp_ahora(secreto)}).status_code == 302
    assert c.get("/mios").status_code == 200
    c.get("/salir")
    # Código de recuperación: vale una vez
    _entrar(c, "lobo", "contraseña-larga")
    tok = _csrf(c.get("/entrar/codigo").text)
    assert c.post("/entrar/codigo", data={"_csrf": tok, "codigo": rec}).status_code == 302
    c.get("/salir")
    _entrar(c, "lobo", "contraseña-larga")
    tok = _csrf(c.get("/entrar/codigo").text)
    assert "Código incorrecto" in c.post("/entrar/codigo", data={"_csrf": tok, "codigo": rec}).text
    # Límite de intentos: tras 5 fallos, bloqueado aunque la contraseña sea buena
    c2 = app.test_client()
    for _ in range(4):
        _entrar(c2, "lobo", "mala")
    r = _entrar(c2, "lobo", "contraseña-larga")
    assert r.status_code == 429


def test_saldar_y_pseudonimo_minuscula():
    tmp = tempfile.mkdtemp()
    app = create_app({"DATA_DIR": tmp, "PASSWORD": "s", "SECRET_KEY": "x", "TESTING": True})
    c = app.test_client()
    _entrar(c)
    tok = _csrf(c.get("/ajustes").text)
    r = c.post("/mios/nuevo", data={"_csrf": tok, "numero": "12423", "importe": "20", "alias": "Oficina"})
    bid = int(r.headers["Location"].rstrip("/").split("/")[-1])
    assert '12423 <span class="alias">Oficina</span>' in c.get("/mios").text
    assert "text-transform: lowercase" in c.get("/static/estilo.css").text.split(".alias {")[1][:40]
    c.post(f"/mios/{bid}/repartir", data={"_csrf": tok, "persona": "Eva", "telefono": "600000001", "importe": "10"})
    with app.app_context():
        pid = D.personas()[0]["id"]
    # Pago parcial de 4 €, luego condonar lo que queda
    r = c.post(f"/personas/{pid}/saldar", data={"_csrf": tok, "accion": "pago", "importe": "4", "fecha": "2026-12-20"},
               follow_redirects=True)
    assert "Te debe 6 €" in r.text and "te pagó 4 €" in r.text
    r = c.post(f"/personas/{pid}/saldar", data={"_csrf": tok, "accion": "pago", "importe": "50"}, follow_redirects=True)
    assert "Importe no válido" in r.text
    r = c.post(f"/personas/{pid}/saldar", data={"_csrf": tok, "accion": "condonacion"}, follow_redirects=True)
    assert "En paz" in r.text and "le perdonaste 6 €" in r.text
    r = c.post(f"/personas/{pid}/whatsapp", data={"_csrf": tok})
    texto = unquote(r.headers["Location"])
    assert "*12423 oficina*" in texto and "Estamos en paz" in texto
    # Deshacer la condonación
    with app.app_context():
        lid = D.get_db().execute("SELECT id FROM liquidaciones WHERE tipo='condonacion'").fetchone()[0]
    r = c.post(f"/liquidacion/{lid}/deshacer", data={"_csrf": tok}, follow_redirects=True)
    assert "Te debe 6 €" in r.text


def _texto_lista(gordo="11076", segundo="41078", tercero="65539",
                 cuartos=("83256", "48712"), quintos=("91256", "02468", "13579", "24680", "35791", "46802", "57913", "68024")):
    """Texto con la forma del PDF oficial y el programa de premios completo (números inventados)."""
    out = ["SORTEO EXTRAORDINARIO DE NAVIDAD", "CELEBRADO EN MADRID EL DÍA 22 DE DICIEMBRE DE 2026"]
    for numero, euros_ in [(gordo, "4.000.000"), (segundo, "1.250.000"), (tercero, "500.000")] + \
            [(n, "200.000") for n in cuartos] + [(n, "60.000") for n in quintos]:
        out += [numero, euros_, "DE EUROS"]
    lineas = []
    for n, aprox in ((gordo, 20000), (segundo, 12500), (tercero, 9600)):
        lineas += [(int(n) - 1, "a", aprox), (int(n) + 1, "a", aprox)]
        lineas += [(x, "t", 1000) for x in range(int(n[-2:]), 100000, 100) if x != int(n)]
    for n in (gordo, segundo, tercero) + cuartos:
        base = int(n) // 100 * 100
        lineas += [(x, "c", 1000) for x in range(base, base + 100) if x != int(n)]
    pedreas = [13, 76] + [x for x in range(100, 100000, 53) if x != 12345][:1792]
    lineas += [(x, ".", 1000) for x in pedreas]
    out += [f"{n:05d} . . {c} . . . {e}" for n, c, e in lineas]
    out.append("Tienen reintegro de 200 euros todos los billetes que terminen en 6, salvo el primero.")
    return "\n".join(out)


def test_lista_oficial_lectura():
    import pytest
    texto = _texto_lista()
    lista = LO.leer_lista(texto)
    assert lista["fecha"] == "2026-12-22" and lista["gordo"] == "11076" and lista["reintegro"] == "6"

    def total(n):
        return sum(cent for _, cent in LO.premio_de(lista, n))
    esperado = {"11076": 40000000, "41078": 12500000, "65539": 5000000, "83256": 2002000, "91256": 602000,
                "11075": 210000, "00076": 22000, "00013": 10000, "12346": 2000, "12345": 0}
    assert {n: total(n) for n in esperado} == esperado
    lineas = texto.split("\n")
    primera = next(i for i, x in enumerate(lineas) if x.startswith("00013"))
    malas = [lineas[:primera] + lineas[primera + 1:],                      # falta una línea
             lineas[:len(lineas) // 2] + lineas[-1:],                      # falta la segunda página
             [x.replace("1000", "2000") if i == primera else x for i, x in enumerate(lineas)],
             [x.replace("terminen en 6", "terminen en 5") for x in lineas],
             ["OTRA COSA"]]
    for mala in malas:
        with pytest.raises(LO.ListaNoValida):
            LO.leer_lista("\n".join(mala))
    for datos in (b"hola", b"%PDF-1.4 roto"):
        with pytest.raises(LO.ListaNoValida):
            LO.texto_de_pdf(datos)


def test_lista_oficial_en_comprobar():
    """Subir la lista solo propone; confirmar guarda, respeta lo que no coincide y avisa una sola vez."""
    tmp = tempfile.mkdtemp()
    app = create_app({"DATA_DIR": tmp, "PASSWORD": "s", "SECRET_KEY": "x", "TESTING": True})
    from loteria import telegram as tg
    avisos = []
    tg.enviar_en_segundo_plano = lambda token, chats, t: avisos.append(t)
    c = app.test_client()
    _entrar(c)
    tok = _csrf(c.get("/ajustes").text)
    with app.app_context():
        db = D.get_db()
        db.execute("UPDATE sorteos SET fecha='2026-12-22'")
        D.guardar_ajuste("telegram_token", "1:x")
        D.guardar_ajuste("telegram_chats", "1")
        db.commit()
        sid = D.sorteo_activo()["id"]
    for numero in ("11076", "00013", "12345", "00076"):
        c.post("/mios/nuevo", data={"_csrf": tok, "numero": numero, "importe": "20"})
    c.post("/comprobar/00076", data={"_csrf": tok, "premio": "100"})     # a mano y mal: son 220 €
    avisos.clear()

    def estado():
        with app.app_context():
            return D.premios(sid), set(D.comprobados(sid))

    def subir(datos=b"%PDF-prueba"):
        return c.post("/comprobar/lista", data={"_csrf": tok, "lista": (io.BytesIO(datos), "lista.pdf")},
                      content_type="multipart/form-data", follow_redirects=True).text

    assert "No hay ninguna lista" in c.post("/comprobar/lista/confirmar", data={"_csrf": tok}, follow_redirects=True).text
    assert "no es un PDF" in subir(b"hola")
    assert "no se puede leer" in subir(b"%PDF-1.4 roto")
    assert "pasa de 5 MB" in subir(b"%PDF" + b"0" * (5 * 1024 * 1024))
    real = LO.texto_de_pdf
    LO.texto_de_pdf = lambda datos: _texto_lista()
    try:
        antes = estado()
        r = subir()
        assert "Lista oficial cargada" in r and estado() == antes and not avisos
        assert "La lista dice <b>400.000 €" in r and "No sale en la lista" in r
        assert "1 no coincide con lo que pusiste" in r and "No coinciden (1)" in r
        dif = c.get("/comprobar?ver=difieren").text
        assert "Tú pusiste 100 €, la lista dice 220 €" in dif and "Usar lo de la lista" in dif
        assert "✓ Confirmar los 3 pendientes" in r                      # 00076 ya estaba comprobado a mano
        # Un número añadido después también sale detectado
        c.post("/conmigo/nuevo", data={"_csrf": tok, "numero": "41078", "importe": "5", "persona": "Luis"})
        assert "La lista dice <b>125.000 €" in c.get("/comprobar").text
        c.post("/comprobar/lista/confirmar", data={"_csrf": tok})
        premios, hechos = estado()
        assert premios == {"11076": 40000000, "41078": 12500000, "00013": 10000, "00076": 10000}
        assert hechos == {"11076", "41078", "00013", "12345", "00076"} and len(avisos) == 1
        c.post("/comprobar/00076", data={"_csrf": tok, "premio": "220"})
        assert "No coinciden" not in c.get("/comprobar").text
        # Otra fecha, sin fecha o décimo que no es de 20 €: se rechaza
        for cambio, mensaje in (("fecha='2025-12-22'", "La lista es del 22/12/2026"), ("fecha=''", "no tiene fecha"),
                                ("precio_decimo_cent=300", "décimos de 20 €")):
            with app.app_context():
                D.get_db().execute(f"UPDATE sorteos SET {cambio}")
                D.get_db().commit()
            assert mensaje in subir()
            assert "La lista dice" not in c.get("/comprobar?ver=todos").text
            with app.app_context():
                D.get_db().execute("UPDATE sorteos SET fecha='2026-12-22', precio_decimo_cent=2000")
                D.get_db().commit()
        premios = estado()[0]
        c.post("/comprobar/lista/quitar", data={"_csrf": tok})
        assert estado()[0] == premios and "Elegir el PDF" in c.get("/comprobar").text
        subir()
        with app.app_context():
            D.get_db().execute("DELETE FROM sorteos WHERE id=?", (sid,))
            D.get_db().commit()
            assert not D.get_db().execute("SELECT 1 FROM listas_oficiales").fetchone()
    finally:
        LO.texto_de_pdf = real


def test_comprobar_y_resumen_total():
    """Lista de comprobación (premio a mano, filtros, uno a uno) y resumen total coherente con el balance."""
    tmp = tempfile.mkdtemp()
    app = create_app({"DATA_DIR": tmp, "PASSWORD": "s", "SECRET_KEY": "x", "TESTING": True})
    from loteria import telegram as tg
    tg.enviar_en_segundo_plano = lambda *a: None
    c = app.test_client()
    _entrar(c)
    tok = _csrf(c.get("/ajustes").text)
    # Mío: 00007 (40 €), vendo 10 € a Ana (sin pagar) y regalo 5 € a Eva. Me comparten: 00008, 5 € de Luis (lo debo)
    r = c.post("/mios/nuevo", data={"_csrf": tok, "numero": "7", "importe": "40", "alias": "Bar"})
    bid = int(r.headers["Location"].rstrip("/").split("/")[-1])
    c.post(f"/mios/{bid}/repartir", data={"_csrf": tok, "persona": "Ana", "importe": "10"})
    c.post(f"/mios/{bid}/repartir", data={"_csrf": tok, "persona": "Eva", "importe": "5", "tipo": "regalado"})
    c.post("/conmigo/nuevo", data={"_csrf": tok, "numero": "8", "importe": "5", "persona": "Luis"})
    c.post("/conmigo/nuevo", data={"_csrf": tok, "numero": "9", "importe": "20", "persona": "Luis"})

    r = c.get("/comprobar")
    assert r.status_code == 200 and "0 de 3 números comprobados" in r.text
    assert "00007" in r.text and "00008" in r.text and "Pendientes (3)" in r.text
    # Uno a uno: enseña el primero pendiente y al guardar pasa al siguiente
    r = c.get("/comprobar?uno=1")
    assert "00007" in r.text and "00008" not in r.text
    r = c.post("/comprobar/00007", data={"_csrf": tok, "accion": "comprobar", "premio": "100",
                                         "volver": "/comprobar?uno=1"}, follow_redirects=True)
    assert "00007 comprobado" in r.text and "00008" in r.text
    # 40 € de 00007 a 100 €/décimo = 200 €; para otros 75 € (Ana 50, Eva 25); mío 125 €
    with app.app_context():
        assert D.premios(D.sorteo_activo()["id"]) == {"00007": 10000}
    r = c.post("/comprobar/8", data={"_csrf": tok, "accion": "sin_premio", "premio": "999"}, follow_redirects=True)
    assert "sin premio" in r.text
    assert c.post("/comprobar/9", data={"_csrf": tok, "premio": "abc"}, follow_redirects=True).text.count("No se ha entendido") == 1
    assert c.post("/comprobar/12345", data={"_csrf": tok}).status_code == 404
    r = c.get("/comprobar?ver=comprobados")
    assert "Comprobados (2)" in r.text and "Con premio (1)" in r.text and "00009" not in r.text
    r = c.get("/comprobar?ver=premio")
    assert "00007" in r.text and "00008" not in r.text and "me tocan 125 €" in r.text and "para otros 75 €" in r.text
    # Desmarcar conserva el premio
    c.post("/comprobar/00007", data={"_csrf": tok, "accion": "desmarcar"})
    assert "Pendientes (2)" in c.get("/comprobar").text
    with app.app_context():
        assert D.premios(D.sorteo_activo()["id"]) == {"00007": 10000}
    c.post("/comprobar/00007", data={"_csrf": tok, "premio": "100"})
    c.post("/comprobar/00009", data={"_csrf": tok, "accion": "sin_premio"})
    assert "Todos comprobados" in c.get("/comprobar?uno=1").text

    # Resumen total
    with app.app_context():
        t = D.resumen_total(D.sorteo_activo())
        cuentas = D.balance_personas([D.sorteo_activo()])
    assert t["gastado_cent"] == 6500                     # 40 comprados + 5 + 20 que pago a Luis
    assert t["vendo_cent"] == 1000 and t["regalo_doy_cent"] == 500
    assert t["coste_cent"] == 5500                       # 65 − 10 que me paga Ana
    assert t["premio_cent"] == 12500 and t["premio_neto_cent"] == 12500
    assert t["beneficio_neto_cent"] == 7000
    # Mismas cifras que el balance por persona: Ana me debe 10 + nada de premio cobrado (le debo 50 de premio)
    assert t["me_deben_cent"] == sum(x["neto"] for x in cuentas.values() if x["neto"] > 0)
    assert t["debo_cent"] == -sum(x["neto"] for x in cuentas.values() if x["neto"] < 0)
    assert t["me_deben_cent"] - t["debo_cent"] == t["p_neto"]
    assert t["debo_cent"] == 4000 + 2500 + 2500        # Ana: 50 − 10; Eva: 25; Luis: 25
    r = c.get("/total")
    assert r.status_code == 200 and "Beneficio neto" in r.text and "+70 €" in r.text and "65 €" in r.text
    assert "Resumen total" in c.get("/").text and "Comprobar el sorteo" in c.get("/").text


def test_archivar_y_eliminar_sorteo_con_copia():
    tmp = tempfile.mkdtemp()
    app = create_app({"DATA_DIR": tmp, "PASSWORD": "s", "SECRET_KEY": "x", "TESTING": True})
    c = app.test_client()
    tok = _csrf(c.get("/entrar").text)
    c.post("/entrar", data={"_csrf": tok, "usuario": "admin", "clave": "s"})
    tok = _csrf(c.get("/ajustes").text)
    # Sin pestaña «Resumen»: al resumen se llega desde el título
    r = c.get("/mios")
    assert "</span>Resumen</a>" not in r.text and 'class="marca" href="/"' in r.text
    assert 'class="marca activo"' in c.get("/").text
    c.post("/mios/nuevo", data={"_csrf": tok, "numero": "11111", "importe": "20"})
    with app.app_context():
        viejo = D.sorteo_activo()["id"]
    c.post("/ajustes", data={"_csrf": tok, "accion": "sorteo_nuevo", "nombre": "El Niño 2027", "precio": "20"})
    c.post("/ajustes", data={"_csrf": tok, "accion": "general", "sorteo_id": str(viejo)})
    # Archivar: copia antes, se conserva todo y pasa al otro sorteo
    r = c.post("/ajustes", data={"_csrf": tok, "accion": "sorteo_archivar"}, follow_redirects=True)
    assert "archivado" in r.text and "Archivados" in r.text
    previa = re.search(r'href="/copias/(antes-de-archivar-sorteo-[^"]+\.zip)"', r.text).group(1)
    z = c.get(f"/copias/{previa}")
    assert z.status_code == 200 and zipfile.ZipFile(io.BytesIO(z.data)).namelist()
    assert c.get("/copias/..%2Floteria.db").status_code == 404
    with app.app_context():
        assert D.sorteo_activo()["nombre"] == "El Niño 2027"
    c.post("/ajustes", data={"_csrf": tok, "accion": "general", "sorteo_id": str(viejo)})
    assert "11111" in c.get("/mios").text                   # los datos siguen ahí
    c.post("/ajustes", data={"_csrf": tok, "accion": "sorteo_desarchivar"})
    with app.app_context():
        assert not D.get_db().execute("SELECT archivado FROM sorteos WHERE id=?", (viejo,)).fetchone()[0]
    # Eliminar: también deja copia descargable
    r = c.post("/ajustes", data={"_csrf": tok, "accion": "sorteo_borrar", "frase": "borrar sorteo"}, follow_redirects=True)
    assert "borrado" in r.text and "/copias/antes-de-borrar-sorteo-" in r.text


def test_buscador_en_mis_numeros_y_me_comparten():
    tmp = tempfile.mkdtemp()
    app = create_app({"DATA_DIR": tmp, "PASSWORD": "s", "SECRET_KEY": "x", "TESTING": True})
    c = app.test_client()
    tok = _csrf(c.get("/entrar").text)
    c.post("/entrar", data={"_csrf": tok, "usuario": "admin", "clave": "s"})
    tok = _csrf(c.get("/ajustes").text)
    # Sin números no hay caja; con uno ya sale (antes hacían falta más de 4)
    assert 'class="buscador"' not in c.get("/mios").text and 'class="buscador"' not in c.get("/conmigo").text
    c.post("/mios/nuevo", data={"_csrf": tok, "numero": "11111", "importe": "20", "origen": "Doña Manolita"})
    c.post("/conmigo/nuevo", data={"_csrf": tok, "numero": "22222", "persona": "Marta", "importe": "5"})
    for url, num in (("/mios", "11111"), ("/conmigo", "22222")):
        r = c.get(url)
        assert 'class="buscador"' in r.text and 'data-buscar=".lista-numeros > li[data-texto]"' in r.text
        assert re.search(r'<li data-texto="[^"]*' + num, r.text) and 'id="sin-resultados" hidden' in r.text
    assert re.search(r'<li data-texto="[^"]*Marta', c.get("/conmigo").text)
    # El atributo hidden debe ganar a display:flex de las tarjetas (era el fallo)
    css = c.get("/static/estilo.css").text
    assert "[hidden] { display: none !important; }" in css


def test_desplegable_de_contactos():
    """El desplegable lo monta app.js con las opciones de la página: tienen que ir todas, también con nombre puesto."""
    app = create_app({"DATA_DIR": tempfile.mkdtemp(), "PASSWORD": "s", "SECRET_KEY": "x", "TESTING": True})
    c = app.test_client()
    tok = _csrf(c.get("/entrar").text)
    c.post("/entrar", data={"_csrf": tok, "usuario": "admin", "clave": "s"})
    tok = _csrf(c.get("/ajustes").text)
    c.post("/conmigo/nuevo", data={"_csrf": tok, "numero": "1", "persona": "Ana", "telefono": "600111222", "importe": "5"})
    r = c.post("/conmigo/nuevo", data={"_csrf": tok, "numero": "2", "persona": "Luis", "importe": "5"})
    c.post("/mios/nuevo", data={"_csrf": tok, "numero": "3", "importe": "20"})
    for url in ("/conmigo/nuevo", r.headers["Location"] + "/editar", "/mios/1"):
        html = c.get(url).text
        assert "data-persona" in html and '<option value="Luis" data-tel="">' in html
        assert '<option value="Ana" data-tel="600111222">' in html


if __name__ == "__main__":
    test_utilidades()
    test_flujo_completo()
    test_balance_tipos_y_enlace()
    test_migracion_sin_perder_datos()
    test_totp_compatible()
    test_primera_vez_2fa_y_limite()
    test_saldar_y_pseudonimo_minuscula()
    test_lista_oficial_lectura()
    test_lista_oficial_en_comprobar()
    test_comprobar_y_resumen_total()
    test_archivar_y_eliminar_sorteo_con_copia()
    test_buscador_en_mis_numeros_y_me_comparten()
    test_desplegable_de_contactos()
    print("✅ Todo bien")

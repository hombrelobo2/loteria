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
    assert "Contraseña incorrecta" in c.post("/entrar", data={"_csrf": tok, "clave": "mala"}).text
    assert c.post("/entrar", data={"_csrf": tok, "clave": "secreta"}).status_code == 302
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
    assert "le debo 5 €" in r.text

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


if __name__ == "__main__":
    test_utilidades()
    test_flujo_completo()
    print("✅ Todo bien")

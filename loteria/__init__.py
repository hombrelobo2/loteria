# SPDX-License-Identifier: GPL-3.0-or-later
# Lotería · Code por Hombrelobo
"""Lotería: mis números de la lotería de Navidad, con quién los comparto y lo que me comparten a mí."""
import csv
import hmac
import io
import os
import re
import secrets
import time
import uuid
from datetime import date, datetime
from functools import wraps
from urllib.parse import quote

from flask import (Flask, Response, abort, flash, g, redirect, render_template, request,
                   send_from_directory, session, url_for)

from . import copias
from . import seguridad as SEG
from . import db as D
from . import lista_oficial as LO
from . import telegram

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = "https://github.com/hombrelobo2/loteria"
FOTO_EXT = {"jpg", "jpeg", "png", "webp", "gif", "heic", "heif"}
FRASE_BORRAR = "BORRAR SORTEO"
MAX_PDF_LISTA = 5 * 1024 * 1024
ESTADOS_EXTRA = {"pendiente": "pendiente", "tocado": "¡tocado!", "no": "no tocó"}
# En las listas el chip 🧺 dice «premio asociado» mientras no se sabe si ha tocado
CHIP_EXTRA = {"pendiente": "premio asociado", "tocado": "premio asociado: ¡tocado!", "no": "premio asociado: no tocó"}
# Tipo de participación visto desde cada lado: lo que yo comparto / lo que me comparten
TIPO_DOY = {"vendido": "💶 Vendido", "cambiado": "🔁 Cambiado", "regalado": "🎁 Regalado"}
TIPO_RECIBO = {"vendido": "💶 Lo pago", "cambiado": "🔁 Cambio", "regalado": "🎁 Me lo regala"}


def num(x):
    """Número con su pseudónimo, para textos: «12423 oficina»."""
    a = (x["alias"] if "alias" in x.keys() else "") or ""
    return f"{x['numero']} {a.lower()}" if a else x["numero"]


def tipo_valido(texto):
    return texto if texto in D.TIPOS else "vendido"


def version():
    """('1.0.0', '04241ac'). Lee VERSION y el commit desde .git sin ejecutar git."""
    try:
        num = open(os.path.join(RAIZ, "VERSION")).read().strip()
    except OSError:
        num = "?"
    commit = ""
    try:
        git = os.path.join(RAIZ, ".git")
        head = open(os.path.join(git, "HEAD")).read().strip()
        if head.startswith("ref: "):
            ref = head[5:]
            ruta = os.path.join(git, ref)
            if os.path.exists(ruta):
                commit = open(ruta).read().strip()
            else:
                for linea in open(os.path.join(git, "packed-refs")):
                    if linea.strip().endswith(" " + ref):
                        commit = linea.split()[0]
        else:
            commit = head
    except OSError:
        commit = os.environ.get("LOTERIA_COMMIT", "")   # en Docker no hay .git: lo pasa la imagen
    return num, commit[:7]


def euros(cent, signo=False):
    """1234 -> '12,34 €'; 2000 -> '20 €' (sin decimales si son redondos)."""
    cent = int(cent or 0)
    s = "-" if cent < 0 else ("+" if signo and cent > 0 else "")
    e, c = divmod(abs(cent), 100)
    miles = f"{e:,}".replace(",", ".")
    return f"{s}{miles} €" if c == 0 else f"{s}{miles},{c:02d} €"


def a_cent(texto):
    """'12,5' / '12.50' / '12' / '1.000' -> céntimos. None si no es válido."""
    t = (texto or "").strip().replace("€", "").replace(" ", "")
    if not t:
        return 0
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", t):      # «1.000» = mil
        t = t.replace(".", "")
    try:
        v = round(float(t) * 100)
    except ValueError:
        return None
    return v if v >= 0 else None


def numero_valido(texto):
    """'7345' -> '07345'. None si no son de 1 a 5 cifras."""
    t = re.sub(r"\s", "", texto or "")
    return t.zfill(5) if re.fullmatch(r"\d{1,5}", t) else None


def telefono_wa(tel):
    """'600 11 22 33' / '+34 600...' / '0034...' -> '34600112233' (formato de wa.me). '' si no vale."""
    d = re.sub(r"\D", "", tel or "")
    if d.startswith("00"):
        d = d[2:]
    if len(d) == 9 and d[0] in "6789":      # número español sin prefijo
        d = "34" + d
    return d if 10 <= len(d) <= 15 else ""


def limpiar_telefono(tel):
    return " ".join((tel or "").split())[:20]


def limpiar(texto, limite=120):
    return " ".join((texto or "").split())[:limite]


def limpiar_texto(texto, limite=400):
    lineas = [" ".join(l.split()) for l in (texto or "").replace("\r", "").split("\n")]
    return "\n".join(l for l in lineas if l)[:limite]


def nombre_corto(nombre):
    return (nombre or "").split(" ")[0]


def decimos_txt(importe_cent, precio_cent):
    """Cuántos décimos son, en palabras: '1 décimo', '2 décimos', 'medio décimo', '¼ de décimo'."""
    if not precio_cent or not importe_cent:
        return ""
    if importe_cent % precio_cent == 0:
        n = importe_cent // precio_cent
        return f"{n} décimo" + ("s" if n != 1 else "")
    for frac, txt in ((2, "medio décimo"), (4, "¼ de décimo")):
        if importe_cent * frac == precio_cent:
            return txt
    return f"{importe_cent / precio_cent:.2f}".replace(".", ",") + " décimos"


def html_alias(x):
    """<span class="alias">oficina</span> para poner dentro del número (hereda su tamaño)."""
    from markupsafe import Markup, escape
    a = (x.get("alias") if hasattr(x, "get") else x["alias"]) or ""
    return Markup(f' <span class="alias">{escape(a)}</span>') if a else ""


def preparar_acceso(app):
    """Usuario de admin guardado en la base de datos con hash.
    Instalaciones de antes: la contraseña de LOTERIA_ADMIN_PASSWORD o de /data/.admin_password se pasa una vez
    a la base de datos como usuario «admin» (después ya no hace falta y se puede quitar).
    Instalación nueva: se crea en /configurar con el código que sale en el registro."""
    import sqlite3
    from werkzeug.security import generate_password_hash
    con = sqlite3.connect(D.ruta_bd(app.config["DATA_DIR"]), timeout=15)
    try:
        if con.execute("SELECT valor FROM ajustes WHERE clave='admin_hash'").fetchone()[0]:
            return
        vieja = app.config.get("PASSWORD") or ""
        ruta = os.path.join(app.config["DATA_DIR"], ".admin_password")
        if not vieja and os.path.exists(ruta):
            vieja = open(ruta).read().strip()
        if vieja:
            con.execute("UPDATE ajustes SET valor='admin' WHERE clave='admin_usuario'")
            con.execute("UPDATE ajustes SET valor=? WHERE clave='admin_hash'", (generate_password_hash(vieja),))
            con.commit()
            print("Lotería: contraseña anterior pasada a la base de datos (usuario «admin»). "
                  "Ya puedes quitar LOTERIA_ADMIN_PASSWORD y cambiarla en Ajustes.", flush=True)
        else:
            print(f"Lotería: primera vez. Entra en la web y crea tu usuario con este código: "
                  f"{SEG.codigo_inicial(app.config['DATA_DIR'])}", flush=True)
    finally:
        con.close()


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.update(
        DATA_DIR=os.environ.get("LOTERIA_DATA", os.path.join(os.getcwd(), "data")),
        SECRET_KEY=os.environ.get("LOTERIA_SECRET_KEY") or secrets.token_hex(32),
        PASSWORD=os.environ.get("LOTERIA_ADMIN_PASSWORD", ""),
        # Dirección con la que se abren los enlaces personales (p. ej. http://192.168.1.5:8530). Vacía: la del navegador
        URL_BASE=os.environ.get("LOTERIA_URL_BASE", "").strip().rstrip("/"),
        MAX_CONTENT_LENGTH=25 * 1024 * 1024,
        SESSION_COOKIE_NAME="loteria_sesion",
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("LOTERIA_COOKIE_SECURE", "0") == "1",
        # 1 = detrás de un proxy inverso (Nginx Proxy Manager…): se fía de X-Forwarded-For/Proto/Host
        PROXY=os.environ.get("LOTERIA_PROXY", "0") == "1",
        PERMANENT_SESSION_LIFETIME=60 * 60 * 24 * 90,      # el móvil se queda dentro tres meses
    )
    if test_config:
        app.config.update(test_config)

    if app.config["PROXY"]:
        # Solo detrás de un proxy: si no, cualquiera podría inventarse la IP y saltarse el límite de intentos
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    D.init_db(app)
    preparar_acceso(app)
    app.teardown_appcontext(D.close_db)
    app.config["VERSION"], app.config["COMMIT"] = version()
    app.jinja_env.globals.update(version=app.config["VERSION"], commit=app.config["COMMIT"], repo=REPO,
                                 telefono_wa=telefono_wa, nombre_corto=nombre_corto, ESTADOS_EXTRA=ESTADOS_EXTRA,
                                 CHIP_EXTRA=CHIP_EXTRA, alias=html_alias, TIPO_DOY=TIPO_DOY, TIPO_RECIBO=TIPO_RECIBO,
                                 decimos_txt=decimos_txt)
    app.jinja_env.filters["euros"] = euros
    app.jinja_env.filters["euros_input"] = lambda c: (euros(c)[:-2] if c else "")
    app.jinja_env.filters["fecha"] = lambda t: (f"{t[8:10]}/{t[5:7]}/{t[:4]}" if t and len(t) >= 10 and t[4] == "-"
                                                else (t or ""))

    # ---------------------------------------------------------------- utilidades
    def csrf_token():
        if "_csrf" not in session:
            session["_csrf"] = secrets.token_urlsafe(24)
        return session["_csrf"]

    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.before_request
    def comprobar():
        if request.method == "POST":
            enviado = request.form.get("_csrf", "")
            if not enviado or not hmac.compare_digest(enviado, session.get("_csrf", "")):
                abort(400, "La sesión ha caducado. Vuelve atrás, recarga la página e inténtalo de nuevo.")
        libres = ("login", "login_codigo", "configurar", "static", "publica", "publica_responder")
        if request.endpoint not in libres and not session.get("dentro"):
            if not aj().get("admin_hash"):
                return redirect(url_for("configurar"))
            return redirect(url_for("login", siguiente=request.path))

    @app.after_request
    def sin_cache(resp):
        if request.endpoint != "static":
            resp.headers["Cache-Control"] = "no-store, max-age=0"
            resp.headers["Referrer-Policy"] = "no-referrer"
        # Cabeceras básicas para estar en internet
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self' https://wa.me https://api.whatsapp.com")
        if request.is_secure:
            resp.headers["Strict-Transport-Security"] = "max-age=31536000"
        return resp

    def aj():
        if "aj" not in g:
            g.aj = D.ajustes()
        return g.aj

    def sorteo():
        if "sorteo" not in g:
            g.sorteo = D.sorteo_activo()
        return g.sorteo

    @app.context_processor
    def comunes():
        if not session.get("dentro"):
            return {"aj": aj(), "dentro": False}
        return {"aj": aj(), "dentro": True, "sorteo": sorteo()}

    def volver(defecto):
        """Redirección a la página de la que venía el formulario (solo rutas locales)."""
        v = request.form.get("volver", "")
        return redirect(v if v.startswith("/") and not v.startswith("//") else defecto)

    # ---------------------------------------------------------------- fotos de resguardos
    def carpeta():
        return os.path.join(app.config["DATA_DIR"], "resguardos")

    def guardar_foto(fichero):
        """Guarda la foto reducida a 1600 px en JPEG (o el PDF tal cual). Devuelve el nombre, None si no hay
        archivo o False si no vale."""
        if not fichero or not fichero.filename:
            return None
        ext = fichero.filename.rsplit(".", 1)[-1].lower() if "." in fichero.filename else ""
        if ext == "pdf":
            datos = fichero.read()
            if not datos.startswith(b"%PDF"):
                flash("Ese PDF no se puede leer.", "error")
                return False
            nombre = f"{uuid.uuid4().hex}.pdf"
            with open(os.path.join(carpeta(), nombre), "wb") as f:
                f.write(datos)
            return nombre
        if ext and ext not in FOTO_EXT:
            flash("Formato no admitido: usa una foto (JPG, PNG, WEBP) o un PDF.", "error")
            return False
        from PIL import Image, ImageOps
        try:
            img = Image.open(fichero.stream)
            img = ImageOps.exif_transpose(img)
            img.thumbnail((1600, 1600))
            if img.mode not in ("RGB", "L"):
                fondo = Image.new("RGB", img.size, (255, 255, 255))
                fondo.paste(img, mask=img.convert("RGBA").split()[-1])
                img = fondo
            nombre = f"{uuid.uuid4().hex}.jpg"
            img.convert("RGB").save(os.path.join(carpeta(), nombre), "JPEG", quality=85, optimize=True)
            return nombre
        except Exception:
            flash("No se pudo leer la foto. Prueba con otra en JPG o PNG (en el iPhone: «Más compatible» "
                  "en Ajustes > Cámara > Formatos).", "error")
            return False

    def borrar_foto(nombre):
        if nombre:
            ruta = os.path.join(carpeta(), os.path.basename(nombre))
            if os.path.exists(ruta):
                os.remove(ruta)

    @app.get("/resguardos/<nombre>")
    def foto(nombre):
        if not copias.NOMBRE_FOTO.match(nombre):
            abort(404)
        return send_from_directory(carpeta(), nombre, download_name=request.args.get("como") or None,
                                   as_attachment=bool(request.args.get("como")))

    def nombre_descarga(numero, quien, foto_):
        ext = foto_.rsplit(".", 1)[-1]
        base = re.sub(r"[^A-Za-z0-9]+", "-", f"loteria-{numero}-{quien}").strip("-").lower()
        return f"{base}.{ext}"

    app.jinja_env.globals["nombre_descarga"] = nombre_descarga

    # ---------------------------------------------------------------- WhatsApp
    def wa(telefono, texto):
        num = telefono_wa(telefono)
        return f"https://wa.me/{num}?text={quote(texto)}" if num else ""

    def texto_reparto(b, r, premio=False):
        s = sorteo()
        lineas = [f"🎄 *{aj()['titulo']} · {s['nombre']}*", ""]
        if premio:
            lineas += [f"🎉 Hola {nombre_corto(r['nombre'])}, ¡el *{num(b)}* tiene premio!",
                       f"Ha salido con {euros(b['premio_decimo_cent'])} por décimo.",
                       f"Tú juegas {euros(r['importe_cent'])}, así que te corresponden *{euros(r['premio_cent'])}*"
                       + (f" ({euros(r['premio_neto_cent'])} después de Hacienda)." if r["premio_neto_cent"] != r["premio_cent"] else ".")]
            if r["premio_pagado"]:
                lineas.append("✅ Ya te lo he pagado.")
        else:
            dec = decimos_txt(r["importe_cent"], s["precio_decimo_cent"])
            lineas += [f"Hola {nombre_corto(r['nombre'])}, te confirmo tu participación:",
                       f"🎟️ Número *{num(b)}*",
                       f"💶 Juegas *{euros(r['importe_cent'])}*" + (f" ({dec})" if dec and "," not in dec else "")]
            if b["origen"]:
                lineas.append(f"🏪 {b['origen']}")
            if b["premio_extra"]:
                lineas.append(f"🧺 Además entra en: {b['premio_extra']}")
            lineas.append(linea_pago(r))
            if b["foto"]:
                lineas.append("📷 Te mando la foto del décimo.")
            lineas += ["", "¡Mucha suerte! 🍀"]
        return "\n".join(lineas)

    def linea_pago(r):
        """Cómo está el pago de una participación que comparto, para el WhatsApp."""
        if r["tipo"] == "regalado":
            return "🎁 Es un regalo."
        if r["tipo"] == "cambiado":
            return "🔁 Es un cambio por tu número."
        return "✅ Pagado. ¡Gracias!" if r["pagado"] else f"⏳ Pendiente de pago: {euros(r['importe_cent'])}"

    def enlace_persona(pid):
        base = app.config["URL_BASE"] or request.host_url.rstrip("/")
        return base + url_for("publica", token=D.token_persona(pid))

    def texto_persona(p, c):
        """Un único mensaje con todo lo de una persona en el sorteo activo: lo que le comparto,
        lo que me comparte y cómo queda el balance."""
        s = sorteo()
        lineas = [f"🎄 *{aj()['titulo']} · {s['nombre']}*", "",
                  f"Hola {nombre_corto(p['nombre'])}, te paso el resumen de lo que jugamos juntos:"]
        if c["repartos"]:
            lineas += ["", "🎟️ *Mis números en los que juegas*"]
            for b, r, _s in c["repartos"]:
                extra = f" · 🧺 {b['premio_extra']}" if b["premio_extra"] else ""
                lineas.append(f"• *{num(b)}*: {euros(r['importe_cent'])}"
                              + (f" ({b['origen']})" if b["origen"] else "") + extra)
                lineas.append("   " + linea_pago(r))
                if r["premio_cent"]:
                    lineas.append(f"   🏆 Premio: {euros(r['premio_cent'])}" + (" ✅ pagado" if r["premio_pagado"] else ""))
        if c["compartidos"]:
            lineas += ["", "🤝 *Tus números en los que juego yo*"]
            for x, _s in c["compartidos"]:
                estado = {"regalado": "🎁 me lo regalas", "cambiado": "🔁 cambio"}.get(
                    x["tipo"], "✅ pagado" if x["pagado"] else "⏳ te lo debo")
                lineas.append(f"• *{num(x)}*: {euros(x['importe_cent'])} · {estado}")
                if x["premio_cent"]:
                    lineas.append(f"   🏆 Premio: {euros(x['premio_cent'])}" + (" ✅ cobrado" if x["cobrado"] else ""))
        lineas.append("")
        if c.get("liquidado"):
            lineas.append(f"💵 Ya saldado (pagos o perdonado): {euros(abs(c['liquidado']))}.")
        if c["cambio_doy"] or c["cambio_recibo"]:
            lineas.append(f"🔁 Cambios: te doy {euros(c['cambio_doy'])} y me das {euros(c['cambio_recibo'])}.")
        if c["neto"] > 0:
            lineas.append(f"💶 *En total me debes {euros(c['neto'])}.*")
        elif c["neto"] < 0:
            lineas.append(f"💶 *En total te debo {euros(-c['neto'])}.*")
        else:
            lineas.append("✅ Estamos en paz.")
        if any(b["foto"] for b, _r, _s in c["repartos"]):
            lineas.append("📷 Te mando las fotos de los décimos.")
        lineas += ["", "👉 Confírmame cada número aquí (solo funciona desde casa / la wifi de casa):",
                   enlace_persona(p["id"])]
        lineas += ["", "¡Mucha suerte! 🍀"]
        return "\n".join(lineas)

    def texto_compartido(c):
        s = sorteo()
        hola = f"Hola {nombre_corto(c['nombre'])}"
        if c["premio_cent"] and not c["cobrado"]:
            return (f"🎉 {hola}, ¡el *{num(c)}* tiene premio! ({s['nombre']})\n"
                    f"Yo juego {euros(c['importe_cent'])}, así que me corresponden *{euros(c['premio_cent'])}*"
                    + (f" ({euros(c['premio_neto_cent'])} después de Hacienda). " if c["premio_neto_cent"] != c["premio_cent"] else ". ")
                    + 
                    f"¿Cuándo nos vemos para cobrarlo?")
        if c["tipo"] == "vendido" and not c["pagado"]:
            return (f"{hola}, te debo {euros(c['importe_cent'])} del *{num(c)}* ({s['nombre']}). "
                    f"¿Cómo te lo paso?" + ("" if c["foto"] else " Y si puedes, mándame foto del resguardo. ¡Gracias!"))
        if not c["foto"]:
            return (f"{hola}, ¿me mandas foto del resguardo del *{num(c)}* ({s['nombre']})? "
                    f"Juego {euros(c['importe_cent'])}. ¡Gracias!")
        return f"{hola}, sobre el *{num(c)}* ({s['nombre']}): "

    # ---------------------------------------------------------------- entrar
    def ip():
        return request.remote_addr or "?"

    def destino():
        sig = request.args.get("siguiente", "")
        return sig if sig.startswith("/") and not sig.startswith("//") else url_for("inicio")

    def dejar_entrar():
        session.clear()
        session["dentro"] = True
        session.permanent = True

    @app.route("/entrar", methods=["GET", "POST"])
    def login():
        from werkzeug.security import check_password_hash
        a = aj()
        if not a.get("admin_hash"):
            return redirect(url_for("configurar"))
        db = D.get_db()
        if request.method == "POST":
            if SEG.bloqueada(db, ip()):
                flash("Demasiados intentos fallidos. Espera 15 minutos.", "error")
                return render_template("login.html"), 429
            usuario = (request.form.get("usuario") or "").strip()
            ok = (hmac.compare_digest(usuario.lower().encode(), a["admin_usuario"].lower().encode())
                  & check_password_hash(a["admin_hash"], request.form.get("clave", "")))
            if ok:
                if a.get("totp_secreto"):
                    session.clear()
                    session["paso2"] = time.time()          # contraseña bien: falta el código
                    return redirect(url_for("login_codigo", siguiente=request.args.get("siguiente", "")))
                SEG.acierto(db, ip())
                dejar_entrar()
                return redirect(destino())
            SEG.fallo(db, ip())
            flash("Usuario o contraseña incorrectos.", "error")
        return render_template("login.html")

    @app.route("/entrar/codigo", methods=["GET", "POST"])
    def login_codigo():
        """Segundo paso: código de la app de autenticación o uno de recuperación."""
        a = aj()
        if not session.get("paso2") or time.time() - session["paso2"] > 300:
            session.pop("paso2", None)
            return redirect(url_for("login"))
        db = D.get_db()
        if request.method == "POST":
            if SEG.bloqueada(db, ip()):
                flash("Demasiados intentos fallidos. Espera 15 minutos.", "error")
                return render_template("login_codigo.html"), 429
            codigo = request.form.get("codigo", "")
            if SEG.totp_valido(a["totp_secreto"], codigo):
                SEG.acierto(db, ip())
                dejar_entrar()
                return redirect(destino())
            quedan = SEG.usar_codigo_recuperacion(a["totp_recuperacion"], codigo)
            if quedan is not None:
                D.guardar_ajuste("totp_recuperacion", quedan)
                SEG.acierto(db, ip())
                dejar_entrar()
                flash(f"Has usado un código de recuperación. Te quedan {len([x for x in quedan.split(',') if x])}.", "info")
                return redirect(destino())
            SEG.fallo(db, ip())
            flash("Código incorrecto.", "error")
        return render_template("login_codigo.html")

    @app.route("/configurar", methods=["GET", "POST"])
    def configurar():
        """Primera vez: crear usuario y contraseña (con el código del registro del contenedor)."""
        from werkzeug.security import generate_password_hash
        if aj().get("admin_hash"):
            return redirect(url_for("login"))
        db = D.get_db()
        if request.method == "POST":
            if SEG.bloqueada(db, ip()):
                flash("Demasiados intentos fallidos. Espera 15 minutos.", "error")
                return render_template("configurar.html"), 429
            usuario = limpiar(request.form.get("usuario"), 40)
            clave = request.form.get("clave", "")
            if not hmac.compare_digest(request.form.get("codigo", "").strip(),
                                       SEG.codigo_inicial(app.config["DATA_DIR"])):
                SEG.fallo(db, ip())
                flash("El código no es el del registro del contenedor.", "error")
            elif not usuario or len(clave) < 10:
                flash("Pon un usuario y una contraseña de al menos 10 caracteres.", "error")
            elif clave != request.form.get("clave2", ""):
                flash("Las dos contraseñas no coinciden.", "error")
            else:
                D.guardar_ajuste("admin_usuario", usuario)
                D.guardar_ajuste("admin_hash", generate_password_hash(clave))
                db.commit()
                SEG.borrar_codigo_inicial(app.config["DATA_DIR"])
                dejar_entrar()
                flash("✅ Usuario creado. Te recomiendo activar la verificación en dos pasos aquí abajo.", "ok")
                return redirect(url_for("ajustes") + "#acceso")
        return render_template("configurar.html")

    @app.get("/salir")
    def salir():
        session.clear()
        return redirect(url_for("login"))

    # ---------------------------------------------------------------- resumen
    @app.get("/")
    def inicio():
        s = sorteo()
        r = D.resumen(s)
        dias = None
        try:
            dias = (date.fromisoformat(s["fecha"]) - date.today()).days
        except (TypeError, ValueError):
            pass
        bs = D.billetes(s)
        cs = D.compartidos(s)
        return render_template("inicio.html", r=r, dias=dias,
                               me_deben=[(b, x) for b in bs for x in b["repartos"] if D.debe_dinero(x)],
                               sin_enviar=[(b, x) for b in bs for x in b["repartos"] if not x["enviado"]],
                               debo=[c for c in cs if D.debe_dinero(c)])

    # ---------------------------------------------------------------- A) mis números
    def billete_o_404(bid):
        for b in D.billetes(sorteo()):
            if b["id"] == bid:
                return b
        abort(404, "Ese número no existe (o es de otro sorteo).")

    @app.get("/mios")
    def mios():
        return render_template("mios/lista.html", billetes=D.billetes(sorteo()))

    def leer_billete(form):
        datos = {"numero": numero_valido(form.get("numero")), "origen": limpiar(form.get("origen")),
                 "importe_cent": a_cent(form.get("importe")), "premio_extra": limpiar(form.get("premio_extra"), 200),
                 "notas": limpiar_texto(form.get("notas")), "alias": limpiar(form.get("alias"), 20)}
        estado = form.get("premio_extra_estado", "pendiente")
        datos["premio_extra_estado"] = estado if estado in ESTADOS_EXTRA else "pendiente"
        errores = []
        if not datos["numero"]:
            errores.append("El número tiene que tener 5 cifras (o menos: se completan con ceros).")
        if not datos["importe_cent"]:
            errores.append("Pon cuánto has pagado por el número (por ejemplo 20 o 40).")
        return datos, errores

    @app.route("/mios/nuevo", methods=["GET", "POST"])
    @app.route("/mios/<int:bid>/editar", methods=["GET", "POST"])
    def mio_editar(bid=None):
        b = billete_o_404(bid) if bid else None
        if request.method == "POST":
            datos, errores = leer_billete(request.form)
            if b and datos["importe_cent"] and datos["importe_cent"] < b["repartido_cent"]:
                errores.append(f"Ya has repartido {euros(b['repartido_cent'])}: el importe no puede ser menor.")
            db = D.get_db()
            if datos["numero"] and db.execute("SELECT 1 FROM billetes WHERE sorteo_id=? AND numero=? AND id!=?",
                                              (sorteo()["id"], datos["numero"], bid or 0)).fetchone():
                errores.append(f"El {datos['numero']} ya está en tus números: súmale el importe en su ficha.")
            if errores:
                for e in errores:
                    flash(e, "error")
                return render_template("mios/formulario.html", b=b, f=request.form, origenes=D.origenes(sorteo()["id"]))
            foto_ = guardar_foto(request.files.get("foto"))
            if foto_ is False:
                return render_template("mios/formulario.html", b=b, f=request.form, origenes=D.origenes(sorteo()["id"]))
            campos = ("numero", "alias", "origen", "importe_cent", "premio_extra", "premio_extra_estado", "notas")
            if b:
                db.execute(f"UPDATE billetes SET {', '.join(c + '=?' for c in campos)} WHERE id=?",
                           [datos[c] for c in campos] + [bid])
                if foto_ or request.form.get("quitar_foto"):
                    borrar_foto(b["foto"])
                    db.execute("UPDATE billetes SET foto=? WHERE id=?", (foto_ or None, bid))
            else:
                bid = db.execute(f"INSERT INTO billetes (sorteo_id, foto, {', '.join(campos)}) VALUES (?, ?, "
                                 f"{', '.join('?' * len(campos))})",
                                 [sorteo()["id"], foto_ or None] + [datos[c] for c in campos]).lastrowid
            db.commit()
            flash(f"🎟️ {datos['numero']} guardado.", "ok")
            return redirect(url_for("mio", bid=bid))
        f = {}
        if b:
            f = dict(b, importe=euros(b["importe_cent"])[:-2])
        else:
            f = {"importe": euros(sorteo()["precio_decimo_cent"])[:-2]}
        return render_template("mios/formulario.html", b=b, f=f, origenes=D.origenes(sorteo()["id"]))

    @app.get("/mios/<int:bid>")
    def mio(bid):
        b = billete_o_404(bid)
        for r in b["repartos"]:
            r["wa"] = wa(r["telefono"], texto_reparto(b, r))
            r["wa_premio"] = wa(r["telefono"], texto_reparto(b, r, premio=True)) if r["premio_cent"] else ""
        return render_template("mios/ficha.html", b=b, personas=D.personas())

    @app.post("/mios/<int:bid>/borrar")
    def mio_borrar(bid):
        b = billete_o_404(bid)
        db = D.get_db()
        db.execute("DELETE FROM billetes WHERE id=?", (bid,))
        db.commit()
        borrar_foto(b["foto"])
        flash(f"🗑️ {b['numero']} borrado, con sus {len(b['repartos'])} repartos.", "ok")
        return redirect(url_for("mios"))

    @app.post("/mios/<int:bid>/repartir")
    def repartir(bid):
        b = billete_o_404(bid)
        importe = a_cent(request.form.get("importe"))
        tel = limpiar_telefono(request.form.get("telefono"))
        if not limpiar(request.form.get("persona")):
            flash("Pon con quién lo compartes.", "error")
        elif not importe:
            flash("Pon cuánto juega (por ejemplo 5 o 10).", "error")
        elif importe > b["mio_cent"]:
            flash(f"No llega: del {b['numero']} solo te quedan {euros(b['mio_cent'])} sin repartir. "
                  f"Si has comprado más, súbelo en «Editar».", "error")
        else:
            pid = D.persona_por_nombre(request.form.get("persona"), tel)
            db = D.get_db()
            tipo = tipo_valido(request.form.get("tipo"))
            db.execute("INSERT INTO repartos (billete_id, persona_id, importe_cent, tipo, pagado) VALUES (?, ?, ?, ?, ?)",
                       (bid, pid, importe, tipo, 1 if tipo == "vendido" and request.form.get("pagado") else 0))
            db.commit()
            flash(f"🤝 Añadido: {limpiar(request.form.get('persona'))} juega {euros(importe)} en el {b['numero']}.", "ok")
        return redirect(url_for("mio", bid=bid) + "#repartos")

    def reparto_o_404(rid):
        r = D.get_db().execute("SELECT r.billete_id FROM repartos r JOIN billetes b ON b.id=r.billete_id "
                               "WHERE r.id=? AND b.sorteo_id=?", (rid, sorteo()["id"])).fetchone()
        if not r:
            abort(404)
        b = billete_o_404(r["billete_id"])
        return b, next(x for x in b["repartos"] if x["id"] == rid)

    @app.post("/reparto/<int:rid>/<accion>")
    def reparto_accion(rid, accion):
        b, r = reparto_o_404(rid)
        db = D.get_db()
        ir = url_for("mio", bid=b["id"]) + f"#r-{rid}"
        if accion in ("pagado", "premio_pagado"):
            db.execute(f"UPDATE repartos SET {accion} = 1 - {accion} WHERE id=?", (rid,))
        elif accion in ("whatsapp", "whatsapp_premio"):
            enlace = wa(r["telefono"], texto_reparto(b, r, premio=accion == "whatsapp_premio"))
            if not enlace:
                flash(f"{r['nombre']} no tiene un móvil válido. Pónselo en Personas.", "error")
                return redirect(ir)
            if accion == "whatsapp":
                db.execute("UPDATE repartos SET enviado=datetime('now','localtime') WHERE id=?", (rid,))
                db.commit()
            return redirect(enlace)
        elif accion == "editar":
            importe = a_cent(request.form.get("importe"))
            if not importe or importe > b["mio_cent"] + r["importe_cent"]:
                flash(f"Importe no válido: como mucho {euros(b['mio_cent'] + r['importe_cent'])}.", "error")
                return redirect(ir)
            tipo = tipo_valido(request.form.get("tipo", r["tipo"]))
            db.execute("UPDATE repartos SET importe_cent=?, notas=?, tipo=?, pagado=? WHERE id=?",
                       (importe, limpiar(request.form.get("notas"), 200), tipo,
                        r["pagado"] if tipo == r["tipo"] else 0, rid))
            if importe != r["importe_cent"] or tipo != r["tipo"]:    # lo confirmado ya no vale
                db.execute("UPDATE repartos SET confirmado=NULL, confirmado_en=NULL WHERE id=?", (rid,))
            flash("Reparto actualizado.", "ok")
        elif accion == "borrar":
            db.execute("DELETE FROM repartos WHERE id=?", (rid,))
            flash(f"Quitado {r['nombre']} del {b['numero']}.", "ok")
            ir = url_for("mio", bid=b["id"]) + "#repartos"
        else:
            abort(404)
        db.commit()
        return volver(ir)

    # ---------------------------------------------------------------- B) me comparten
    def compartido_o_404(cid):
        for c in D.compartidos(sorteo()):
            if c["id"] == cid:
                return c
        abort(404, "Esa participación no existe (o es de otro sorteo).")

    @app.get("/conmigo")
    def conmigo():
        return render_template("conmigo/lista.html", compartidos=D.compartidos(sorteo()))

    @app.route("/conmigo/nuevo", methods=["GET", "POST"])
    @app.route("/conmigo/<int:cid>/editar", methods=["GET", "POST"])
    def conmigo_editar(cid=None):
        c = compartido_o_404(cid) if cid else None
        ctx = {"c": c, "origenes": D.origenes(sorteo()["id"]), "personas": D.personas()}
        if request.method == "POST":
            fm = request.form
            datos = {"numero": numero_valido(fm.get("numero")), "origen": limpiar(fm.get("origen")),
                     "importe_cent": a_cent(fm.get("importe")), "premio_extra": limpiar(fm.get("premio_extra"), 200),
                     "notas": limpiar_texto(fm.get("notas")), "pagado": 1 if fm.get("pagado") else 0,
                     "cobrado": 1 if fm.get("cobrado") else 0, "tipo": tipo_valido(fm.get("tipo")),
                     "alias": limpiar(fm.get("alias"), 20)}
            if datos["tipo"] == "regalado":
                datos["pagado"] = 0
            estado = fm.get("premio_extra_estado", "pendiente")
            datos["premio_extra_estado"] = estado if estado in ESTADOS_EXTRA else "pendiente"
            errores = []
            if not datos["numero"]:
                errores.append("El número tiene que tener 5 cifras (o menos: se completan con ceros).")
            if not limpiar(fm.get("persona")):
                errores.append("Pon quién te lo comparte.")
            if not datos["importe_cent"]:
                errores.append("Pon cuánto juegas (por ejemplo 5 o 10).")
            foto_ = None if errores else guardar_foto(request.files.get("foto"))
            if errores or foto_ is False:
                for e in errores:
                    flash(e, "error")
                return render_template("conmigo/formulario.html", f=fm, **ctx)
            datos["persona_id"] = D.persona_por_nombre(fm.get("persona"), limpiar_telefono(fm.get("telefono")))
            campos = ("numero", "persona_id", "origen", "importe_cent", "premio_extra", "premio_extra_estado",
                      "notas", "pagado", "cobrado", "tipo", "alias")
            db = D.get_db()
            if c:
                db.execute(f"UPDATE compartidos SET {', '.join(k + '=?' for k in campos)} WHERE id=?",
                           [datos[k] for k in campos] + [cid])
                if any(datos[k] != c[k] for k in ("numero", "persona_id", "importe_cent", "tipo")):
                    db.execute("UPDATE compartidos SET confirmado=NULL, confirmado_en=NULL WHERE id=?", (cid,))
                if foto_ or fm.get("quitar_foto"):
                    borrar_foto(c["foto"])
                    db.execute("UPDATE compartidos SET foto=? WHERE id=?", (foto_ or None, cid))
            else:
                cid = db.execute(f"INSERT INTO compartidos (sorteo_id, foto, {', '.join(campos)}) VALUES (?, ?, "
                                 f"{', '.join('?' * len(campos))})",
                                 [sorteo()["id"], foto_ or None] + [datos[k] for k in campos]).lastrowid
            db.commit()
            flash(f"🎟️ {datos['numero']} guardado.", "ok")
            return redirect(url_for("conmigo_ficha", cid=cid))
        if c:
            f = dict(c, persona=c["nombre"], importe=euros(c["importe_cent"])[:-2])
        else:
            f = {"importe": "", "persona": request.args.get("persona", "")}
        return render_template("conmigo/formulario.html", f=f, **ctx)

    @app.get("/conmigo/<int:cid>")
    def conmigo_ficha(cid):
        c = compartido_o_404(cid)
        c["wa"] = wa(c["telefono"], texto_compartido(c))
        return render_template("conmigo/ficha.html", c=c)

    @app.post("/conmigo/<int:cid>/<accion>")
    def conmigo_accion(cid, accion):
        c = compartido_o_404(cid)
        db = D.get_db()
        if accion in ("pagado", "cobrado"):
            db.execute(f"UPDATE compartidos SET {accion} = 1 - {accion} WHERE id=?", (cid,))
        elif accion == "foto":
            foto_ = guardar_foto(request.files.get("foto"))
            if foto_:
                borrar_foto(c["foto"])
                db.execute("UPDATE compartidos SET foto=? WHERE id=?", (foto_, cid))
                flash("📷 Resguardo guardado.", "ok")
            elif foto_ is None:
                flash("Elige una foto o un PDF.", "error")
        elif accion == "borrar":
            db.execute("DELETE FROM compartidos WHERE id=?", (cid,))
            db.commit()
            borrar_foto(c["foto"])
            flash(f"🗑️ Borrado el {c['numero']} de {c['nombre']}.", "ok")
            return redirect(url_for("conmigo"))
        else:
            abort(404)
        db.commit()
        return volver(url_for("conmigo_ficha", cid=cid))

    @app.post("/mios/<int:bid>/foto")
    def mio_foto(bid):
        b = billete_o_404(bid)
        foto_ = guardar_foto(request.files.get("foto"))
        if foto_:
            db = D.get_db()
            borrar_foto(b["foto"])
            db.execute("UPDATE billetes SET foto=? WHERE id=?", (foto_, bid))
            db.commit()
            flash("📷 Foto del décimo guardada.", "ok")
        elif foto_ is None:
            flash("Elige una foto o un PDF.", "error")
        return redirect(url_for("mio", bid=bid))

    # ---------------------------------------------------------------- personas
    def sorteos_balance():
        """Sorteo activo o, con ?todos=1, todos los sorteos (para arrastrar lo pendiente de otros años)."""
        return D.sorteos() if request.args.get("todos") else [sorteo()]

    def cuentas_personas():
        return D.balance_personas(sorteos_balance(), todos=bool(request.args.get("todos")))

    @app.route("/personas", methods=["GET", "POST"])
    def personas():
        if request.method == "POST":
            nombre = limpiar(request.form.get("nombre"), 60)
            if not nombre:
                flash("Pon el nombre.", "error")
            elif D.get_db().execute("SELECT 1 FROM personas WHERE nombre=? COLLATE NOCASE", (nombre,)).fetchone():
                flash(f"{nombre} ya está en la agenda.", "error")
            else:
                D.persona_por_nombre(nombre, limpiar_telefono(request.form.get("telefono")))
                D.get_db().commit()
                flash(f"👤 {nombre} añadido.", "ok")
            return redirect(url_for("personas"))
        cuentas = cuentas_personas()
        total = {"me_deben": sum(x["neto"] for x in cuentas.values() if x["neto"] > 0),
                 "debo": -sum(x["neto"] for x in cuentas.values() if x["neto"] < 0)}
        # Primero con quien hay cuentas pendientes (las más grandes arriba), luego el resto por nombre
        lista = sorted(D.personas(), key=lambda p: -abs(cuentas.get(p["id"], {}).get("neto", 0)))
        return render_template("personas.html", personas=lista, cuentas=cuentas, total=total,
                               todos=bool(request.args.get("todos")))

    @app.route("/personas/<int:pid>", methods=["GET", "POST"])
    def persona(pid):
        db = D.get_db()
        p = db.execute("SELECT * FROM personas WHERE id=?", (pid,)).fetchone()
        if not p:
            abort(404)
        if request.method == "POST":
            if request.form.get("accion") == "enlace_nuevo":
                D.token_persona(pid, nuevo=True)
                flash("🔗 Enlace nuevo creado: el anterior ya no funciona.", "ok")
                return redirect(url_for("persona", pid=pid) + "#enlace")
            if request.form.get("accion") == "borrar":
                usos = db.execute("SELECT (SELECT COUNT(*) FROM repartos WHERE persona_id=?) + "
                                  "(SELECT COUNT(*) FROM compartidos WHERE persona_id=?)", (pid, pid)).fetchone()[0]
                if usos:
                    flash(f"{p['nombre']} tiene {usos} participaciones (en este u otros sorteos): quítalas antes.", "error")
                    return redirect(url_for("persona", pid=pid))
                db.execute("DELETE FROM personas WHERE id=?", (pid,))
                db.commit()
                flash(f"{p['nombre']} borrado de la agenda.", "ok")
                return redirect(url_for("personas"))
            nombre = limpiar(request.form.get("nombre"), 60)
            otro = db.execute("SELECT 1 FROM personas WHERE nombre=? COLLATE NOCASE AND id!=?", (nombre, pid)).fetchone()
            if not nombre or otro:
                flash("Ese nombre está vacío o ya lo tiene otra persona.", "error")
            else:
                db.execute("UPDATE personas SET nombre=?, telefono=?, notas=? WHERE id=?",
                           (nombre, limpiar_telefono(request.form.get("telefono")),
                            limpiar_texto(request.form.get("notas")), pid))
                db.commit()
                flash("Guardado.", "ok")
            return redirect(url_for("persona", pid=pid))
        c = cuentas_personas().get(pid)
        wa_resumen = ""
        if c and not request.args.get("todos"):
            wa_resumen = wa(p["telefono"], texto_persona(p, c))
        return render_template("persona.html", p=p, c=c, wa_resumen=wa_resumen, todos=bool(request.args.get("todos")),
                               enlace=enlace_persona(pid), url_base=app.config["URL_BASE"],
                               hoy=date.today().isoformat())

    # ---------------------------------------------------------------- enlace personal (sin contraseña)
    def de_la_persona(p):
        """Lo de la persona en el sorteo activo, para su página."""
        return D.balance_personas([sorteo()]).get(p["id"]) or {"repartos": [], "compartidos": [], "neto": 0}

    @app.get("/p/<token>")
    def publica(token):
        p = D.persona_por_token(token)
        if not p:
            abort(404, "Este enlace no existe o ya no vale. Pide uno nuevo.")
        return render_template("publica.html", p=p, c=de_la_persona(p), token=token, s=sorteo())

    @app.post("/p/<token>/<area>/<int:iid>/<respuesta>")
    def publica_responder(token, area, iid, respuesta):
        p = D.persona_por_token(token)
        if not p or area not in ("r", "c") or respuesta not in ("si", "no", "borrar"):
            abort(404)
        c = de_la_persona(p)
        ids = {r["id"] for _b, r, _s in c["repartos"]} if area == "r" else {x["id"] for x, _s in c["compartidos"]}
        if iid not in ids:           # solo lo suyo y del sorteo activo
            abort(404)
        tabla = "repartos" if area == "r" else "compartidos"
        valor = {"si": 1, "no": 0, "borrar": None}[respuesta]
        db = D.get_db()
        db.execute(f"UPDATE {tabla} SET confirmado=?, confirmado_en=CASE WHEN ? IS NULL THEN NULL "
                   f"ELSE datetime('now','localtime') END WHERE id=?", (valor, valor, iid))
        db.commit()
        return redirect(url_for("publica", token=token) + f"#{area}-{iid}")

    @app.post("/personas/<int:pid>/saldar")
    def persona_saldar(pid):
        """Pago en metálico (total o parcial) o condonación de lo que queda, en la vista que se está mirando."""
        todos = bool(request.form.get("todos"))
        ir = url_for("persona", pid=pid, todos=1 if todos else None) + "#saldar"
        lista = D.sorteos() if todos else [sorteo()]
        c = D.balance_personas(lista, todos=todos).get(pid)
        if not c or not c["neto"]:
            flash("No hay nada que saldar.", "error")
            return redirect(ir)
        tipo = request.form.get("accion")
        if tipo not in ("pago", "condonacion"):
            abort(404)
        importe = a_cent(request.form.get("importe")) if tipo == "pago" else abs(c["neto"])
        if not importe or importe > abs(c["neto"]):
            flash(f"Importe no válido: como mucho {euros(abs(c['neto']))}.", "error")
            return redirect(ir)
        fecha = request.form.get("fecha") or date.today().isoformat()
        try:
            date.fromisoformat(fecha)
        except ValueError:
            fecha = date.today().isoformat()
        signo = 1 if c["neto"] > 0 else -1
        db = D.get_db()
        db.execute("INSERT INTO liquidaciones (persona_id, sorteo_id, tipo, importe_cent, fecha, notas) VALUES (?, ?, ?, ?, ?, ?)",
                   (pid, None if todos else sorteo()["id"], tipo, signo * importe, fecha, limpiar(request.form.get("notas"), 200)))
        db.commit()
        quien = "te paga" if signo > 0 else "le pagas"
        flash(f"💶 Apuntado: {quien} {euros(importe)}." if tipo == "pago" else f"🤝 Condonados {euros(importe)}.", "ok")
        return redirect(ir)

    @app.post("/liquidacion/<int:lid>/deshacer")
    def liquidacion_deshacer(lid):
        db = D.get_db()
        li = db.execute("SELECT * FROM liquidaciones WHERE id=?", (lid,)).fetchone()
        if not li:
            abort(404)
        db.execute("DELETE FROM liquidaciones WHERE id=?", (lid,))
        db.commit()
        flash("Deshecho.", "ok")
        return volver(url_for("persona", pid=li["persona_id"]) + "#saldar")

    @app.post("/personas/<int:pid>/whatsapp")
    def persona_whatsapp(pid):
        """Un único WhatsApp con todo lo de la persona en el sorteo activo; marca sus repartos como enviados."""
        p = D.get_db().execute("SELECT * FROM personas WHERE id=?", (pid,)).fetchone()
        if not p:
            abort(404)
        c = D.balance_personas([sorteo()]).get(pid)
        if not c:
            flash(f"{p['nombre']} no tiene nada en {sorteo()['nombre']}.", "error")
            return redirect(url_for("persona", pid=pid))
        enlace = wa(p["telefono"], texto_persona(p, c))
        if not enlace:
            flash(f"{p['nombre']} no tiene un móvil válido. Pónselo abajo.", "error")
            return redirect(url_for("persona", pid=pid))
        ids = [r["id"] for _b, r, _s in c["repartos"]]
        if ids:
            db = D.get_db()
            db.execute(f"UPDATE repartos SET enviado=datetime('now','localtime') WHERE id IN ({','.join('?' * len(ids))})", ids)
            db.commit()
        return redirect(enlace)

    # ---------------------------------------------------------------- premios
    @app.route("/premios", methods=["GET", "POST"])
    def premios():
        s = sorteo()
        db = D.get_db()
        if request.method == "POST":
            antes = D.premios(s["id"])
            malos = []
            for clave, valor in request.form.items():
                if not clave.startswith("premio_"):
                    continue
                numero = numero_valido(clave[7:])
                cent = a_cent(valor)
                if not numero:
                    continue
                if cent is None:
                    malos.append(numero)
                    continue
                if cent:
                    db.execute("INSERT INTO premiados (sorteo_id, numero, premio_decimo_cent) VALUES (?, ?, ?) "
                               "ON CONFLICT(sorteo_id, numero) DO UPDATE SET premio_decimo_cent=excluded.premio_decimo_cent",
                               (s["id"], numero, cent))
                else:
                    db.execute("DELETE FROM premiados WHERE sorteo_id=? AND numero=?", (s["id"], numero))
            for clave, valor in request.form.items():
                m = re.fullmatch(r"extra_(billetes|compartidos)_(\d+)", clave)
                if m and valor in ESTADOS_EXTRA:
                    db.execute(f"UPDATE {m[1]} SET premio_extra_estado=? WHERE id=? AND sorteo_id=?",
                               (valor, int(m[2]), s["id"]))
            db.commit()
            avisar_premios(s, antes)
            if malos:
                flash("No se ha entendido el premio de: " + ", ".join(malos) + ". Escribe solo la cantidad, p. ej. 100.", "error")
            else:
                flash("🏆 Premios guardados.", "ok")
            return redirect(url_for("premios"))
        prem = D.premios(s["id"])
        numeros = [dict(n, premio_decimo_cent=prem.get(n["numero"], 0),
                        premio_cent=D.parte_premio(prem.get(n["numero"], 0), n["importe_cent"], s["precio_decimo_cent"]),
                        premio_neto_cent=D.parte_premio(D.neto_decimo(prem.get(n["numero"], 0)), n["importe_cent"],
                                                        s["precio_decimo_cent"]))
                   for n in D.numeros_jugados(s["id"])]
        extras = ([("billetes", b) for b in D.billetes(s) if b["premio_extra"]]
                  + [("compartidos", c) for c in D.compartidos(s) if c["premio_extra"]])
        return render_template("premios.html", numeros=numeros, extras=extras,
                               total=sum(n["premio_cent"] for n in numeros),
                               total_neto=sum(n["premio_neto_cent"] for n in numeros))

    def avisar_premios(s, antes):
        """Telegram: un mensaje con los números que acaban de tener premio (o cambian de premio)."""
        a = aj()
        if not a["telegram_token"] or not telegram.chats_de(a["telegram_chats"]):
            return
        ahora = D.premios(s["id"])
        nuevos = {n: p for n, p in ahora.items() if antes.get(n) != p}
        if not nuevos:
            return
        jugados = {n["numero"]: n for n in D.numeros_jugados(s["id"])}
        e = telegram.html.escape
        lineas = [f"🏆 <b>{e(a['titulo'])} · {e(s['nombre'])}</b>"]
        for n, p in sorted(nuevos.items()):
            j = jugados.get(n)
            parte = D.parte_premio(p, j["importe_cent"], s["precio_decimo_cent"]) if j else 0
            lineas.append(f"<b>{e(num(j)) if j else n}</b>: {euros(p)} por décimo" + (f" · juegas {euros(j['importe_cent'])} → {euros(parte)}" if j else ""))
        r = D.resumen(s)
        lineas.append(f"\nMi parte en total: <b>{euros(r['premio_mio_cent'])}</b> ({euros(r['premio_mio_neto_cent'])} neto)")
        telegram.enviar_en_segundo_plano(a["telegram_token"], a["telegram_chats"], "\n".join(lineas))

    # ---------------------------------------------------------------- 1.3.0 · comprobar el sorteo
    FILTROS_COMPROBAR = {"pendientes": "Pendientes", "comprobados": "Comprobados", "premio": "Con premio",
                         "difieren": "No coinciden", "todos": "Todos"}

    @app.get("/comprobar")
    def comprobar_sorteo():
        s = sorteo()
        lista = D.lista_comprobacion(s)
        ver = request.args.get("ver", "pendientes")
        ver = ver if ver in FILTROS_COMPROBAR else "pendientes"
        cuantos = {"pendientes": sum(1 for n in lista if not n["comprobado_en"]),
                   "comprobados": sum(1 for n in lista if n["comprobado_en"]),
                   "premio": sum(1 for n in lista if n["premio_decimo_cent"]),
                   "difieren": sum(1 for n in lista if n["difiere"]),
                   "todos": len(lista)}
        filtro = {"pendientes": lambda n: not n["comprobado_en"], "comprobados": lambda n: n["comprobado_en"],
                  "premio": lambda n: n["premio_decimo_cent"], "difieren": lambda n: n["difiere"],
                  "todos": lambda n: True}[ver]
        uno = bool(request.args.get("uno"))
        pendientes = [n for n in lista if not n["comprobado_en"]]
        a_confirmar = [n for n in pendientes if not n["difiere"]]
        return render_template("comprobar.html", lista=[n for n in lista if filtro(n)], ver=ver, cuantos=cuantos,
                               oficial=D.lista_oficial(s), a_confirmar=len(a_confirmar),
                               a_confirmar_premio=sum(1 for n in a_confirmar if n["detectado_cent"]),
                               filtros=FILTROS_COMPROBAR, uno=uno, actual=pendientes[0] if pendientes else None,
                               total_premio=sum(n["premio_cent"] for n in lista),
                               total_premio_neto=sum(n["premio_neto_cent"] for n in lista))

    # ---------------------------------------------------------------- 1.4.0 · lista oficial en PDF
    @app.post("/comprobar/lista")
    def subir_lista():
        s = sorteo()
        defecto = url_for("comprobar_sorteo")
        fichero = request.files.get("lista")
        try:
            if not fichero or not fichero.filename:
                raise LO.ListaNoValida("Elige el PDF de la lista oficial.")
            if s["precio_decimo_cent"] != LO.PRECIO_DECIMO_CENT:
                raise LO.ListaNoValida("La lista oficial es para décimos de 20 € y en este sorteo el décimo es de "
                                       f"{euros(s['precio_decimo_cent'])}. Apunta los premios a mano.")
            datos = fichero.read(MAX_PDF_LISTA + 1)
            if len(datos) > MAX_PDF_LISTA:
                raise LO.ListaNoValida("Ese archivo pasa de 5 MB: no es la lista oficial.")
            lista = LO.leer_lista(LO.texto_de_pdf(datos))
            fecha = app.jinja_env.filters["fecha"]
            if not s["fecha"]:
                raise LO.ListaNoValida(f"La lista es del {fecha(lista['fecha'])} y este sorteo no tiene fecha. "
                                       "Ponla en Ajustes y vuelve a subir el PDF.")
            if lista["fecha"] != s["fecha"]:
                raise LO.ListaNoValida(f"La lista es del {fecha(lista['fecha'])} y el sorteo «{s['nombre']}» es del "
                                       f"{fecha(s['fecha'])}. Si la fecha del sorteo está mal, cámbiala en Ajustes.")
        except LO.ListaNoValida as e:
            flash(str(e), "error")
            return volver(defecto)
        D.guardar_lista_oficial(s["id"], lista)
        D.get_db().commit()
        flash("📄 Lista oficial cargada. Revisa lo detectado y confirma.", "ok")
        return volver(defecto)

    @app.post("/comprobar/lista/confirmar")
    def confirmar_lista():
        s = sorteo()
        defecto = url_for("comprobar_sorteo")
        if not D.lista_oficial(s):
            flash("No hay ninguna lista oficial cargada.", "error")
            return volver(defecto)
        db = D.get_db()
        antes = D.premios(s["id"])
        hechos = [n for n in D.lista_comprobacion(s) if not n["comprobado_en"] and not n["difiere"]]
        for n in hechos:
            if n["detectado_cent"]:
                db.execute("INSERT INTO premiados (sorteo_id, numero, premio_decimo_cent) VALUES (?, ?, ?) "
                           "ON CONFLICT(sorteo_id, numero) DO UPDATE SET premio_decimo_cent=excluded.premio_decimo_cent",
                           (s["id"], n["numero"], n["detectado_cent"]))
            D.marcar_comprobado(s["id"], n["numero"])
        db.commit()
        avisar_premios(s, antes)
        flash(f"✅ {len(hechos)} número{'s' if len(hechos) != 1 else ''} comprobado{'s' if len(hechos) != 1 else ''} "
              "con la lista oficial.", "ok")
        return volver(defecto)

    @app.post("/comprobar/lista/quitar")
    def quitar_lista():
        db = D.get_db()
        db.execute("DELETE FROM listas_oficiales WHERE sorteo_id=?", (sorteo()["id"],))
        db.commit()
        flash("Lista oficial quitada. Los premios confirmados se quedan.", "info")
        return volver(url_for("comprobar_sorteo"))

    @app.post("/comprobar/<numero>")
    def comprobar_numero(numero):
        s = sorteo()
        numero = numero_valido(numero)
        if not numero or not any(n["numero"] == numero for n in D.numeros_jugados(s["id"])):
            abort(404, "No juegas ese número en este sorteo.")
        db = D.get_db()
        accion = request.form.get("accion", "comprobar")
        defecto = url_for("comprobar_sorteo")
        if accion == "desmarcar":
            D.marcar_comprobado(s["id"], numero, False)
            db.commit()
            flash(f"{numero} vuelve a pendientes.", "info")
            return volver(defecto)
        cent = 0 if accion == "sin_premio" else a_cent(request.form.get("premio"))
        if cent is None:
            flash(f"No se ha entendido el premio del {numero}. Escribe solo la cantidad por décimo, p. ej. 100.", "error")
            return volver(defecto)
        antes = D.premios(s["id"])
        if cent:
            db.execute("INSERT INTO premiados (sorteo_id, numero, premio_decimo_cent) VALUES (?, ?, ?) "
                       "ON CONFLICT(sorteo_id, numero) DO UPDATE SET premio_decimo_cent=excluded.premio_decimo_cent",
                       (s["id"], numero, cent))
        else:
            db.execute("DELETE FROM premiados WHERE sorteo_id=? AND numero=?", (s["id"], numero))
        D.marcar_comprobado(s["id"], numero)
        db.commit()
        avisar_premios(s, antes)
        flash(f"✅ {numero} comprobado: " + (f"🏆 {euros(cent)} por décimo." if cent else "sin premio."), "ok")
        return volver(defecto)

    # ---------------------------------------------------------------- 1.3.0 · resumen total del sorteo
    @app.get("/total")
    def total():
        return render_template("total.html", t=D.resumen_total(sorteo()))

    # ---------------------------------------------------------------- ajustes
    @app.route("/ajustes", methods=["GET", "POST"])
    def ajustes():
        db = D.get_db()
        if request.method == "POST":
            accion = request.form.get("accion") or ""
            if accion.startswith("tg_"):
                session["tg_msgs"] = acciones_telegram(accion)
                return redirect(url_for("ajustes") + "#telegram")
            if accion == "general":
                D.guardar_ajuste("titulo", limpiar(request.form.get("titulo"), 80) or D.DEFAULTS["titulo"])
                sid = request.form.get("sorteo_id", "")
                if db.execute("SELECT 1 FROM sorteos WHERE id=?", (sid,)).fetchone():
                    D.guardar_ajuste("sorteo_id", sid)
                flash("Guardado.", "ok")
            elif accion in ("sorteo_nuevo", "sorteo_editar"):
                nombre = limpiar(request.form.get("nombre"), 60)
                fecha = (request.form.get("fecha") or "").strip()[:10]
                precio = a_cent(request.form.get("precio"))
                try:
                    date.fromisoformat(fecha)
                except ValueError:
                    fecha = ""
                if not nombre or not precio:
                    flash("El sorteo necesita nombre y precio del décimo.", "error")
                elif accion == "sorteo_nuevo":
                    sid = db.execute("INSERT INTO sorteos (nombre, fecha, precio_decimo_cent) VALUES (?, ?, ?)",
                                     (nombre, fecha, precio)).lastrowid
                    D.guardar_ajuste("sorteo_id", sid)
                    flash(f"🎄 {nombre} creado y elegido. Los sorteos anteriores siguen guardados.", "ok")
                else:
                    db.execute("UPDATE sorteos SET nombre=?, fecha=?, precio_decimo_cent=? WHERE id=?",
                               (nombre, fecha, precio, sorteo()["id"]))
                    flash("Sorteo guardado.", "ok")
            elif accion in ("sorteo_archivar", "sorteo_desarchivar"):
                s = sorteo()
                if accion == "sorteo_archivar":
                    previa = copias.guardar_previa(app.config["DATA_DIR"], "archivar-sorteo")
                    session["copia_previa"] = previa
                    db.execute("UPDATE sorteos SET archivado=1 WHERE id=?", (s["id"],))
                    otro = db.execute("SELECT id FROM sorteos WHERE archivado=0 ORDER BY fecha DESC, id DESC").fetchone()
                    if otro:
                        D.guardar_ajuste("sorteo_id", otro["id"])
                    flash(f"📦 {s['nombre']} archivado, con todos sus datos. Antes se ha guardado una copia "
                          "(puedes descargarla aquí abajo). Para volver a verlo, elígelo en «Archivados».", "ok")
                else:
                    db.execute("UPDATE sorteos SET archivado=0 WHERE id=?", (s["id"],))
                    flash(f"{s['nombre']} vuelve a la lista de sorteos.", "ok")
            elif accion == "sorteo_borrar":
                escrito = " ".join((request.form.get("frase") or "").split()).upper()
                if escrito != FRASE_BORRAR:
                    flash(f"Para borrar el sorteo escribe exactamente «{FRASE_BORRAR}». No se ha borrado nada.", "error")
                elif len(D.sorteos()) < 2:
                    flash("Es el único sorteo: crea antes el siguiente.", "error")
                else:
                    s = sorteo()
                    previa = copias.guardar_previa(app.config["DATA_DIR"], "borrar-sorteo")
                    session["copia_previa"] = previa
                    fotos = [r[0] for r in db.execute(
                        "SELECT foto FROM billetes WHERE sorteo_id=? AND foto IS NOT NULL UNION ALL "
                        "SELECT foto FROM compartidos WHERE sorteo_id=? AND foto IS NOT NULL", (s["id"], s["id"]))]
                    db.execute("DELETE FROM sorteos WHERE id=?", (s["id"],))
                    D.guardar_ajuste("sorteo_id", "")
                    db.commit()
                    for f_ in fotos:
                        borrar_foto(f_)
                    flash(f"🗑️ {s['nombre']} borrado. Antes se ha guardado una copia en el servidor "
                          f"(copias/{previa}); puedes descargarla aquí abajo.", "ok")
            db.commit()
            return redirect(url_for("ajustes"))
        totp_nuevo = session.get("totp_nuevo")
        qr = SEG.qr_svg(SEG.uri_otpauth(totp_nuevo, aj()["admin_usuario"] or "admin")) if totp_nuevo else ""
        return render_template("ajustes.html", sorteos=D.sorteos(), tg_msgs=session.pop("tg_msgs", []),
                               copia_previa=session.pop("copia_previa", None),
                               frase=FRASE_BORRAR, totp_nuevo=totp_nuevo, qr=qr, secreto_legible=SEG.secreto_legible,
                               codigos_rec=session.pop("codigos_rec", None),
                               n_rec=len([x for x in aj()["totp_recuperacion"].split(",") if x]))

    @app.post("/ajustes/acceso")
    def ajustes_acceso():
        """Usuario, contraseña y verificación en dos pasos. Todo pide la contraseña actual (o el código)."""
        from werkzeug.security import check_password_hash, generate_password_hash
        a = aj()
        f = request.form
        accion = f.get("accion", "")
        ir = redirect(url_for("ajustes") + "#acceso")
        if accion == "totp_empezar":
            session["totp_nuevo"] = SEG.nuevo_secreto()
            return ir
        if accion == "totp_cancelar":
            session.pop("totp_nuevo", None)
            return ir
        if accion == "totp_activar":
            secreto = session.get("totp_nuevo")
            if not secreto or not SEG.totp_valido(secreto, f.get("codigo")):
                flash("El código no cuadra. Mira que la hora del móvil esté bien y prueba con el siguiente.", "error")
                return ir
            codigos, hashes = SEG.nuevos_codigos_recuperacion()
            D.guardar_ajuste("totp_secreto", secreto)
            D.guardar_ajuste("totp_recuperacion", hashes)
            D.get_db().commit()
            session.pop("totp_nuevo", None)
            session["codigos_rec"] = codigos
            flash("🔐 Verificación en dos pasos activada. Guarda los códigos de recuperación.", "ok")
            return ir
        # El resto pide la contraseña actual
        if not check_password_hash(a["admin_hash"], f.get("clave_actual", "")):
            SEG.fallo(D.get_db(), ip())
            flash("La contraseña actual no es correcta.", "error")
            return ir
        if accion == "totp_desactivar":
            D.guardar_ajuste("totp_secreto", "")
            D.guardar_ajuste("totp_recuperacion", "")
            flash("Verificación en dos pasos desactivada.", "ok")
        elif accion == "totp_codigos" and a["totp_secreto"]:
            codigos, hashes = SEG.nuevos_codigos_recuperacion()
            D.guardar_ajuste("totp_recuperacion", hashes)
            session["codigos_rec"] = codigos
            flash("Códigos de recuperación nuevos. Los anteriores ya no valen.", "ok")
        elif accion == "cuenta":
            usuario = limpiar(f.get("usuario"), 40)
            nueva = f.get("clave_nueva", "")
            if not usuario:
                flash("Pon un usuario.", "error")
                return ir
            if nueva and (len(nueva) < 10 or nueva != f.get("clave_nueva2", "")):
                flash("La contraseña nueva tiene que tener al menos 10 caracteres y repetirse igual.", "error")
                return ir
            D.guardar_ajuste("admin_usuario", usuario)
            if nueva:
                D.guardar_ajuste("admin_hash", generate_password_hash(nueva))
            flash("Guardado.", "ok")
        D.get_db().commit()
        return ir

    def acciones_telegram(accion):
        """Guarda los datos de Telegram del formulario y hace la acción pedida. [(tipo, texto)]"""
        f = request.form
        nuevo = (f.get("telegram_token") or "").strip().replace(" ", "")
        if f.get("telegram_quitar"):
            D.guardar_ajuste("telegram_token", "")
        elif nuevo:
            D.guardar_ajuste("telegram_token", nuevo[:100])
        D.guardar_ajuste("telegram_chats", ", ".join(telegram.chats_de(f.get("telegram_chats")))[:300])
        D.guardar_ajuste("telegram_copia", "1" if f.get("telegram_copia") else "0")
        D.get_db().commit()
        g.pop("aj", None)
        a = D.ajustes()
        msgs = []
        if accion == "tg_guardar":
            msgs.append(("ok", "Ajustes de Telegram guardados."))
        elif not a["telegram_token"]:
            msgs.append(("error", "Falta el token del bot. Pégalo arriba (te lo da @BotFather)."))
        elif accion == "tg_detectar":
            ok, res = telegram.detectar_chats(a["telegram_token"])
            if not ok:
                msgs.append(("error", res))
            elif not res["chats"]:
                msgs.append(("info", f"El bot {res['bot']} funciona, pero no le ha llegado ningún mensaje todavía. "
                                     f"En Telegram abre {res['bot']}, pulsa Iniciar y vuelve a pulsar Detectar chats."))
            else:
                actuales = telegram.chats_de(a["telegram_chats"])
                nuevos = [c for c in res["chats"] if c not in actuales]
                if nuevos:
                    D.guardar_ajuste("telegram_chats", ", ".join(actuales + nuevos))
                    D.get_db().commit()
                for cid, nombre in res["chats"].items():
                    msgs.append(("ok", f"{nombre} → {cid}" + (" (añadido)" if cid in nuevos else " (ya estaba)")))
        elif not telegram.chats_de(a["telegram_chats"]):
            msgs.append(("error", "No hay ningún chat. Pulsa «Detectar chats» primero."))
        elif accion == "tg_prueba":
            for chat, ok, det in telegram.enviar(a["telegram_token"], a["telegram_chats"],
                                                 f"✅ <b>{telegram.html.escape(a['titulo'])}</b>\nAquí llegarán los avisos de premios y la copia nocturna."):
                msgs.append(("ok" if ok else "error", f"Chat {chat}: " + ("mensaje enviado ✓" if ok else f"error: {det}")))
        elif accion == "tg_copia":
            from .nocturna import enviar_copia
            _, res = enviar_copia(app.config["DATA_DIR"], forzar=True)
            msgs += [("ok" if "✓" in m else "error", m) for m in res]
        return msgs

    @app.get("/copia.zip")
    def copia():
        nombre = f"loteria-copia-{datetime.now().strftime('%Y%m%d-%H%M')}.zip"
        return Response(copias.exportar(app.config["DATA_DIR"]), mimetype="application/zip",
                        headers={"Content-Disposition": f"attachment; filename={nombre}"})

    @app.get("/copias/<nombre>")
    def copia_guardada(nombre):
        """Descarga una de las copias automáticas que se guardan antes de importar, archivar o borrar."""
        if not re.fullmatch(r"antes-de-[a-z-]+-\d{8}-\d{6}\.zip", nombre):
            abort(404)
        return send_from_directory(os.path.join(app.config["DATA_DIR"], "copias"), nombre, as_attachment=True)

    @app.post("/importar")
    def importar():
        f = request.files.get("copia")
        if not f or not f.filename:
            flash("Elige el archivo .zip de la copia.", "error")
        elif request.form.get("confirmo") != "1":
            flash("Marca la casilla para confirmar que quieres sustituir todos los datos.", "error")
        else:
            ok, msg = copias.importar(app.config["DATA_DIR"], f.stream)
            if ok:
                D.init_db(app)
                g.pop("aj", None)
            flash(msg, "ok" if ok else "error")
        return redirect(url_for("ajustes") + "#copias")

    @app.get("/loteria.csv")
    def exportar_csv():
        s = sorteo()
        out = io.StringIO()
        w = csv.writer(out, delimiter=";")
        w.writerow(["área", "número", "persona", "móvil", "origen", "importe", "tipo", "pagado", "premio",
                    "premio pagado/cobrado", "premio extra", "notas"])
        si_no = lambda v: "sí" if v else "no"
        for b in D.billetes(s):
            w.writerow(["mío (total)", b["numero"], "", "", b["origen"], euros(b["importe_cent"]), "", "",
                        euros(b["premio_cent"]) if b["premio_cent"] else "", "",
                        b["premio_extra"], b["notas"].replace("\n", " · ")])
            for r in b["repartos"]:
                w.writerow(["comparto", b["numero"], r["nombre"], r["telefono"], b["origen"], euros(r["importe_cent"]),
                            r["tipo"], si_no(r["pagado"]), euros(r["premio_cent"]) if r["premio_cent"] else "",
                            si_no(r["premio_pagado"]) if r["premio_cent"] else "", "", r["notas"]])
        for c in D.compartidos(s):
            w.writerow(["me comparten", c["numero"], c["nombre"], c["telefono"], c["origen"], euros(c["importe_cent"]),
                        c["tipo"], si_no(c["pagado"]), euros(c["premio_cent"]) if c["premio_cent"] else "",
                        si_no(c["cobrado"]) if c["premio_cent"] else "", c["premio_extra"],
                        c["notas"].replace("\n", " · ")])
        nombre = re.sub(r"[^A-Za-z0-9]+", "-", s["nombre"]).strip("-").lower()
        return Response("﻿" + out.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": f"attachment; filename=loteria-{nombre}.csv"})

    @app.errorhandler(400)
    @app.errorhandler(404)
    @app.errorhandler(413)
    def error(e):
        msg = getattr(e, "description", "") or "Algo ha ido mal."
        if e.code == 413:
            msg = "El archivo es demasiado grande (máximo 25 MB)."
        return render_template("error.html", codigo=e.code, mensaje=msg), e.code

    return app

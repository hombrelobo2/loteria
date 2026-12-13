# 🎟️ Lotería · Planificación

> Propuesta inicial, aprobada con las respuestas de abajo (§8). Lo implementado está en [`docs/ESTADO.md`](docs/ESTADO.md).

Web para el móvil que lleva **la lotería de Navidad de una persona**: los décimos que juego yo y con quién los comparto, y las participaciones que otros comparten conmigo. Cuarta app de la familia de [CestaOLA](https://github.com/hombrelobo2/CestaOLA), [Amigo Invidente](https://github.com/hombrelobo2/amigo_invidente) y [Gestión Menú](https://github.com/hombrelobo2/gestion_menu): mismo stack, mismo estilo, mismo despliegue en Portainer. **Solo red local.**

---

## 1. Lo que se hereda de la familia

| Tema | Cómo es en las hermanas | En Lotería |
|---|---|---|
| Stack | Python 3.12 + Flask 3 + SQLite, plantillas Jinja, `estilo.css` + `app.js` propios, sin JS de terceros ni fuentes externas | Igual. Pillow para las fotos (como CestaOLA) |
| Paquete | `cestaola/`, `amigo/`, `menu/` con `__init__.py` (`create_app()` y rutas), `db.py`, `telegram.py`, `copias.py`, `nocturna.py`, `programador.py` | `loteria/` con la misma forma |
| Docker | `Dockerfile` python:3.12-slim + tzdata, gunicorn en :8000, volumen `/data`, usuario `PUID:PGID`, `docker/entrypoint.sh` que genera clave y contraseña | Igual |
| Portainer | `docker-compose.portainer.yml` que construye desde GitHub (`pull_policy: build`), servicios `web` + `copia`, volumen con nombre | Igual: contenedores `loteria` y `loteria-copia`, imagen `loteria:local`, volumen `loteria-datos` |
| Puerto | 8500 CestaOLA · 8510 Amigo · 8520 Menú (host 192.168.1.5) | **8530** (systemd en el LXC 114: **8003**) |
| Variables | Prefijo propio (`MENU_…`) | `LOTERIA_ADMIN_PASSWORD`, `LOTERIA_SECRET_KEY`, `LOTERIA_COOKIE_SECURE`, `LOTERIA_COPIA_HORA`, `LOTERIA_DATA` |
| Seguridad | Contraseña de `/admin`, CSRF en formularios, cookie de sesión | Toda la app tras **una contraseña** (es personal). `LOTERIA_COOKIE_SECURE=0` por defecto, porque se entra por IP |
| Copias | `.zip` descargable, copia previa antes de borrar, copia nocturna opcional por Telegram | Igual, y el `.zip` incluye las fotos de resguardos |
| Estética | Crema, oro, serif en títulos; cada app su color: vino (Cesta), verde (Amigo), terracota (Menú) | Misma base con **azul lotería** de protagonista (`--vino: #1d3f6e`), oro para los premios |
| WhatsApp | Enlaces `wa.me` con el texto escrito, y en CestaOLA compartir el PDF con `navigator.share({files})` | Igual (ver §5) |
| Otros | `VERSION`, `docs/ESTADO.md`, `tests/test_app.py` de extremo a extremo, GPL-3.0, «Code por Hombrelobo» | Igual |

## 2. Árbol de carpetas

```
loteria/
├── loteria/
│   ├── __init__.py        create_app(): rutas, login, euros(), telefono_wa(), enlaces de WhatsApp
│   ├── db.py              esquema, migraciones, ajustes(), consultas y totales
│   ├── fotos.py           guardar resguardo (reducido a 1600 px JPEG), borrar, servir
│   ├── resguardo.py       genera el resguardo de participación (imagen/PDF) para mandar por WhatsApp
│   ├── premios.py         cálculo de premios por importe jugado (y comprobación, ver §7)
│   ├── telegram.py        copia nocturna por Telegram (como las hermanas)
│   ├── copias.py          exportar/importar .zip (BD + fotos)
│   ├── nocturna.py / programador.py
│   ├── templates/
│   │   ├── base.html, _cabecera.html, _pestanas.html, error.html, login.html
│   │   ├── inicio.html                resumen y totales
│   │   ├── mios/lista.html, mios/ficha.html, mios/formulario.html
│   │   ├── conmigo/lista.html, conmigo/ficha.html, conmigo/formulario.html
│   │   ├── personas.html              contactos (nombre + móvil)
│   │   ├── resultados.html            números premiados del sorteo
│   │   └── ajustes.html
│   └── static/ estilo.css, app.js
├── docker/entrypoint.sh
├── deploy/                install.sh, actualizar.sh, docker-actualizar.sh, docker-migrar.sh, copia.sh, servicios systemd
├── tests/test_app.py
├── docs/ESTADO.md
├── Dockerfile, docker-compose.yml, docker-compose.portainer.yml, .env.example, .dockerignore
├── requirements.txt       Flask, gunicorn, Pillow (+ reportlab si el resguardo va en PDF)
├── VERSION, README.md, LICENSE, wsgi.py
```

Datos en el volumen: `/data/loteria.db`, `/data/resguardos/` (fotos), `/data/copias/`.

## 3. Modelo de datos (SQLite, importes en céntimos)

- **`ajustes`** (clave, valor): título, sorteo/año activo, precio del décimo (20 €), Telegram, hora de copia.
- **`sorteos`** (id, nombre, fecha): «Navidad 2026», «El Niño 2027»… Todo cuelga de un sorteo, así el año que viene se empieza limpio sin borrar el anterior.
- **`personas`** (id, nombre, telefono, notas): agenda común a las dos áreas.

**A) Mis números**
- **`billetes`** (id, sorteo_id, numero «00000», origen, importe_cent, decimos, foto, premio_extra, premio_extra_estado, notas, creado)
  - `origen`: administración, peña, bar, trabajo… (texto libre con sugerencias de lo ya usado)
  - `importe_cent`: lo que he pagado por ese número (p. ej. 2 décimos = 40 €)
  - `premio_extra`: «entra en el sorteo de la cesta del bar», con estado pendiente / no tocó / tocó
- **`repartos`** (id, billete_id, persona_id, importe_cent, pagado 0/1, enviado (fecha del WhatsApp), notas)
  - Lo que juega cada persona en mi número. Lo que juego yo = importe − suma de repartos.

**B) Me comparten a mí**
- **`compartidos`** (id, sorteo_id, numero, persona_id (quién me lo comparte), origen, importe_cent (lo que juego), pagado 0/1, foto (resguardo), premio_cent (a cobrar, calculado o a mano), cobrado 0/1, cobrado_fecha, notas)

**Resultados**
- **`premiados`** (sorteo_id, numero, premio_decimo_cent, tipo): los números con premio y cuánto da cada décimo de 20 €. El premio de cada línea = premio_decimo × importe / precio del décimo.

## 4. Pantallas (móvil primero, pestañas abajo)

1. **Inicio · Resumen**: jugado en total, lo que he repartido, lo que me deben (repartos sin pagar), lo que juego en números de otros, premios a cobrar y a pagar, cestas pendientes. Tras el sorteo: «te ha tocado…» arriba.
2. **Mis números**: tarjetas con el número grande, origen, importe y chips de con quién lo comparto (✔ pagado / ⏳ pendiente / 💬 enviado). Buscar y filtrar.
3. **Ficha de un número**: foto del décimo, repartos con su botón **💬 Enviar resguardo**, marcar pagado, premio extra. Añadir/editar.
4. **Me comparten**: tarjetas con número, quién, cuánto, pagado, premio y **cobrado**. Ficha con la foto del resguardo (subir desde cámara o galería).
5. **Personas**: agenda; por persona, todo lo que comparte conmigo y yo con ella (útil para ajustar cuentas de una vez).
6. **Resultados**: meter los números premiados (o comprobarlos, §7) y ver qué ha tocado en cada área.
7. **Ajustes**: sorteo activo, precio del décimo, copia `.zip`, Telegram, nuevo sorteo.

## 5. Resguardos y WhatsApp

- **Subir**: `<input type="file" accept="image/*" capture>` abre la cámara del móvil; se guarda reducida a 1600 px en JPEG (como las fotos de CestaOLA). Una foto por billete y por compartido (ampliable a varias si hace falta).
- **Mandar el resguardo**: la app genera un **resguardo de participación** (número, sorteo, importe que juega, de quién, fecha, y la foto del décimo si se quiere) y el botón 💬:
  - con HTTPS, usa la hoja de compartir del móvil con el archivo adjunto (como el PDF de CestaOLA) → se elige WhatsApp y el contacto;
  - sin HTTPS (entrando por `http://IP:8530`), el móvil no deja compartir archivos: se abre `wa.me/<móvil>` con el texto escrito y el resguardo se descarga para adjuntarlo a mano.
- Como la app es solo local, **el mensaje no lleva enlaces** a la app (quien lo recibe no podría abrirlos): todo va en el texto y en el archivo.

## 6. Despliegue

Portainer → *Stacks → Add stack*, pegar `docker-compose.portainer.yml`, poner la contraseña en *Environment variables* y desplegar. Web en `http://192.168.1.5:8530`. Sin dominio público ni NPM, salvo que se quiera HTTPS local para compartir archivos (ver duda 2).

## 7. Dudas abiertas

1. **«Dinero a cobrar» en lo que me comparten**: ¿es el premio que me tocaría cobrar si sale, o lo que yo tengo que pagar a quien me comparte? Propongo guardar las dos cosas: *pagado* (mi parte) y *premio a cobrar / cobrado*.
2. **Resguardo por WhatsApp**: ¿vale la hoja de compartir del móvil (requiere entrar con HTTPS, por ejemplo con el NPM y un dominio local) o basta con `wa.me` + texto y adjuntar la foto a mano?
3. **Formato del resguardo**: ¿imagen (se ve directamente en WhatsApp) o PDF como en CestaOLA? Propongo imagen.
4. **Comprobar premios**: ¿a mano (meto los números premiados) o automático? Lo automático necesita internet y una fuente fiable (la web de Loterías o la API de prensa, que han cambiado varias veces). Propongo a mano en la primera versión y el gordo/segundo/tercero… como lista rápida.
5. **Retención de Hacienda** (20 % por encima de 40.000 € por décimo): ¿mostrar el premio bruto, el neto o ambos?
6. **¿Solo Navidad** o también El Niño y otros sorteos? El modelo ya lo admite.
7. **Exportar**: ¿CSV/Excel de todo, o basta con la copia `.zip`?
8. **Contraseña**: ¿la quieres aunque sea solo red local? (propuesta: sí, una sola).
9. **Telegram**: ¿copia nocturna y aviso de premios como en las hermanas, o fuera?

## 8. Respuestas (13/12/2026)

1. **Dinero en los dos sentidos:** dinero pendiente de cobrar/pagar por compartir el número, y premio pendiente de pagar (si comparto) o de cobrar (si me comparten).
2. **WhatsApp:** `wa.me` con el texto y la foto adjunta a mano.
3. **Premios:** a mano, el dinero por décimo; la app calcula la parte de cada uno según lo que juega.
5. Premio **bruto y neto**. 6. **Varios sorteos**. 7. Copia **.zip** (y CSV). 8. **Contraseña** básica en el compose, como en las otras. 9. **Telegram** con bot.

---

Code por Hombrelobo · Software libre bajo GPL-3.0.

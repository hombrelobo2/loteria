# 🎟️ Lotería

**Tu lotería de Navidad en el móvil**: los números que juegas, con quién los compartes y lo que otros te comparten, con las cuentas claras y los premios calculados. De la familia de [CestaOLA](https://github.com/hombrelobo2/CestaOLA), [Amigo Invidente](https://github.com/hombrelobo2/amigo_invidente) y [Gestión Menú](https://github.com/hombrelobo2/gestion_menu) (mismo estilo, mismo despliegue). Pensada para **la red local**: una sola persona, una contraseña.

<p align="center"><img src="docs/movil-resumen.png" width="220"> <img src="docs/movil-mis-numeros.png" width="220"> <img src="docs/movil-numero.png" width="220"></p>

- **🎟️ Mis números:** número con **pseudónimo** opcional que se ve igual de grande (`12423 OFICINA`), dinero que has pagado, de dónde es (administración, bar, peña…), **foto del décimo** y, si lo tiene, **premio asociado** (el sorteo de una cesta…). En cada número, **con quién lo compartes y cuánto juega**, si **te ha pagado** y un botón **💬 Enviar resguardo** que abre WhatsApp con el mensaje escrito (número, lo que juega, de dónde es, si está pagado). La foto se adjunta a mano (botón «Guardar foto»).
- **🤝 Me comparten:** número, **quién te lo comparte**, cuánto juegas, si **ya le has pagado**, el **resguardo** (foto o PDF), el premio que te corresponde y si **está cobrado**. Botón 💬 para reclamar el resguardo, pagar o cobrar.
- **🏆 Premios:** pones lo que da **cada décimo** en los números que han salido y la app calcula la parte de cada uno según lo que juega, en **bruto y neto** (Hacienda retiene el 20 % de lo que pase de 40.000 € por décimo): lo que te toca, lo que tienes que pagar a quien compartes y lo que te tienen que pagar a ti. 💬 para avisar a cada uno de su premio.
- **✅ Comprobar el sorteo:** lista con cada número que juegas (tuyos y los que te comparten) para ir marcándolos como comprobados con filtros (pendientes / comprobados / con premio) y un modo **uno a uno**. Puedes **subir el PDF de la lista oficial de Navidad**: la app detecta el premio de cada número y tú lo confirmas (o lo escribes a mano). El PDF no se guarda. Solo vale para Navidad con décimos de 20 €.
- **📊 Resumen total:** en una pantalla, lo gastado, lo que te cuesta de verdad, lo que te deben y lo que debes (igual que el balance por persona), el premio bruto y neto y el **beneficio neto**.
- **🏠 Resumen:** lo que juegas en total, quién te debe, a quién debes, resguardos sin enviar, premios asociados y premios.
- **👥 Personas (balance):** agenda común (se rellena sola) con el **balance neto** de cada persona: «te debe X» o «le debes X», sumando lo **vendido** sin pagar, la diferencia de los **cambios**, los **regalos** (visibles, sin deuda) y los premios por pagar o cobrar. Del sorteo activo o de todos. En su ficha, **💬 un solo WhatsApp** con todos sus números y el balance, y un **🔗 enlace personal** donde la persona confirma cada participación (👍/👎) sin contraseña; la respuesta queda apuntada en la app. El enlace solo abre desde la red de casa (o con VPN).
- **⚙️ Ajustes:** **varios sorteos** (Navidad 2026, El Niño 2027…; cada uno con su precio de décimo, los anteriores se conservan), copia de seguridad **.zip** (con las fotos) e importarla, exportar a **CSV**, y **Telegram**: aviso al apuntar premios y copia nocturna.

> **Sobre WhatsApp:** una web no puede mandar mensajes sola. Los botones 💬 abren el chat de esa persona con el texto escrito; adjuntas la foto y pulsas enviar.

---

## 🐳 Instalación con Portainer (recomendada)

*Stacks → Add stack → Web editor*, pega [`docker-compose.portainer.yml`](docker-compose.portainer.yml) y *Deploy the stack*. La imagen se construye directamente desde GitHub (`pull_policy: build`), los datos van al volumen `loteria-datos` y la web queda en el puerto **8530**. **El compose no lleva usuario ni contraseña:** la primera vez que abres la web te pide crearlos, con un código de 8 cifras que sale en el registro del contenedor `loteria` (*Containers → loteria → Logs*). Se guardan con hash en la base de datos del volumen y se cambian en *Ajustes → Acceso*, donde también se activa la verificación en dos pasos. Para actualizar, si Portainer no coge lo nuevo: borra la imagen `loteria:local` y vuelve a desplegar el stack.

**Con `git clone` + `.env`:**
```bash
git clone https://github.com/hombrelobo2/loteria && cd loteria
cp .env.example .env && nano .env               # puerto, dirección pública…
bash deploy/docker-actualizar.sh                # construye y arranca
docker compose logs web | grep código          # código para crear el usuario la primera vez
```

Dos contenedores con la misma imagen: **`web`** (la app, gunicorn) y **`copia`** (la copia nocturna por Telegram).

## 🚀 Instalación con systemd (alternativa)

En un LXC Debian 12/13 (puede ser el mismo que las hermanas: usa el puerto **8003**). Como root:

```bash
apt update && apt install -y git
git clone https://github.com/hombrelobo2/loteria /opt/loteria
bash /opt/loteria/deploy/install.sh
```

Actualizar: `bash /opt/loteria/deploy/actualizar.sh`.

## Puertos y variables

| Variable | Dónde | Por defecto | Para qué |
|---|---|---|---|
| `PUERTO` | `.env` | `8530` | Puerto de la máquina → 8000 del contenedor (Portainer: el `8530:8000` del compose). Con systemd: **8003** |
| `DATOS` | `.env` | `./datos` | Carpeta montada en `/data` (Portainer: volumen `loteria-datos`): `loteria.db`, `resguardos/`, `copias/` |
| `PUID` / `PGID` | `.env` / compose | `1000` | Usuario con el que corre la app (no corre como root) |
| `TZ` | `.env` / compose | `Europe/Madrid` | Zona horaria |
| `LOTERIA_ADMIN_PASSWORD` | (ya no se usa) | — | Solo para instalaciones antiguas: si existe, se pasa **una vez** a la base de datos como usuario `admin`. Después quítala |
| `LOTERIA_SECRET_KEY` | `.env` | se genera | Firma de sesiones; la generada se guarda en `/data/.secret_key` |
| `LOTERIA_URL_BASE` | `.env` / compose | vacío | Dirección pública de los enlaces personales (p. ej. `https://loteria.tudominio.es`) |
| `LOTERIA_COOKIE_SECURE` | `.env` / compose | `1` | `1` con HTTPS delante (lo normal en internet); `0` solo para entrar por `http://IP:puerto` en casa |
| `LOTERIA_PROXY` | `.env` / compose | `1` | `1` si hay un proxy inverso delante: la app se fía de `X-Forwarded-*` para la IP real y el HTTPS. `0` si se entra directo |
| `LOTERIA_COPIA_HORA` | `.env` / compose | `03:20` | Hora de la copia nocturna por Telegram (si está activada en Ajustes) |

## 🌍 En internet (HTTPS con proxy inverso)

La app **no debe abrirse a internet sin HTTPS**. Con Nginx Proxy Manager (o Caddy, Traefik…):

1. Crea un *Proxy Host*: dominio `loteria.tudominio.es` → `http://IP-del-host:8530`. En *SSL*: certificado Let's Encrypt, **Force SSL** y **HTTP/2**.
2. En el stack: `LOTERIA_COOKIE_SECURE=1`, `LOTERIA_PROXY=1` y `LOTERIA_URL_BASE=https://loteria.tudominio.es`.
3. No abras el puerto 8530 en el router: solo el 443 del proxy.
4. Entra, crea tu usuario y activa en *Ajustes → Acceso* la **verificación en dos pasos** (Google Authenticator, Authy…). Guarda los códigos de recuperación.

Qué queda público: solo `/entrar`, `/configurar` (únicamente mientras no hay usuario, y con el código del registro) y los **enlaces personales** `/p/<token>` (43 caracteres aleatorios, se pueden cambiar en la ficha de la persona; enseñan solo lo de esa persona en el sorteo activo). Todo lo demás pide usuario, contraseña y, si está activado, el código.

Protecciones: contraseña con hash (scrypt), 2FA TOTP con códigos de recuperación de un solo uso, 5 intentos fallidos por IP bloquean 15 minutos (también el código), CSRF en todos los formularios, cookies `HttpOnly` + `SameSite=Lax` + `Secure`, y cabeceras `Content-Security-Policy`, `X-Frame-Options`, `X-Content-Type-Options`, `Referrer-Policy` y `Strict-Transport-Security` (con HTTPS).

> ⚠️ La copia `.zip` y la copia por Telegram llevan la base de datos, que incluye el hash de la contraseña y el secreto del 2FA. Guárdalas como algo privado.

**¿Se me ha olvidado la contraseña o he perdido el móvil y los códigos?** En el servidor: `docker exec -it loteria python -c "import sqlite3; c=sqlite3.connect('/data/loteria.db'); c.execute(\"UPDATE ajustes SET valor='' WHERE clave IN ('admin_hash','totp_secreto','totp_recuperacion')\"); c.commit()"`, reinicia el contenedor y vuelve a crear el usuario con el código del registro.

## 🧪 Desarrollo

```bash
pip install -r requirements.txt
python3 wsgi.py                                 # http://127.0.0.1:8003 (la primera vez pide crear el usuario)
python3 tests/test_app.py                       # prueba de extremo a extremo
```

Python 3 + Flask + SQLite + Pillow. Sin JS de terceros ni fuentes externas.

---

Code por Hombrelobo · Software libre bajo [GPL-3.0](LICENSE).

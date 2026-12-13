# 🎟️ Lotería

**Tu lotería de Navidad en el móvil**: los números que juegas, con quién los compartes y lo que otros te comparten, con las cuentas claras y los premios calculados. De la familia de [CestaOLA](https://github.com/hombrelobo2/CestaOLA), [Amigo Invidente](https://github.com/hombrelobo2/amigo_invidente) y [Gestión Menú](https://github.com/hombrelobo2/gestion_menu) (mismo estilo, mismo despliegue). Pensada para **la red local**: una sola persona, una contraseña.

<p align="center"><img src="docs/movil-resumen.png" width="220"> <img src="docs/movil-mis-numeros.png" width="220"> <img src="docs/movil-numero.png" width="220"></p>

- **🎟️ Mis números:** número con **pseudónimo** opcional que se ve igual de grande (`12423 OFICINA`), dinero que has pagado, de dónde es (administración, bar, peña…), **foto del décimo** y, si lo tiene, **premio asociado** (el sorteo de una cesta…). En cada número, **con quién lo compartes y cuánto juega**, si **te ha pagado** y un botón **💬 Enviar resguardo** que abre WhatsApp con el mensaje escrito (número, lo que juega, de dónde es, si está pagado). La foto se adjunta a mano (botón «Guardar foto»).
- **🤝 Me comparten:** número, **quién te lo comparte**, cuánto juegas, si **ya le has pagado**, el **resguardo** (foto o PDF), el premio que te corresponde y si **está cobrado**. Botón 💬 para reclamar el resguardo, pagar o cobrar.
- **🏆 Premios:** pones lo que da **cada décimo** en los números que han salido y la app calcula la parte de cada uno según lo que juega, en **bruto y neto** (Hacienda retiene el 20 % de lo que pase de 40.000 € por décimo): lo que te toca, lo que tienes que pagar a quien compartes y lo que te tienen que pagar a ti. 💬 para avisar a cada uno de su premio.
- **🏠 Resumen:** lo que juegas en total, quién te debe, a quién debes, resguardos sin enviar, premios asociados y premios.
- **👥 Personas (balance):** agenda común (se rellena sola) con el **balance neto** de cada persona: «te debe X» o «le debes X», sumando lo **vendido** sin pagar, la diferencia de los **cambios**, los **regalos** (visibles, sin deuda) y los premios por pagar o cobrar. Del sorteo activo o de todos. En su ficha, **💬 un solo WhatsApp** con todos sus números y el balance, y un **🔗 enlace personal** donde la persona confirma cada participación (👍/👎) sin contraseña; la respuesta queda apuntada en la app. El enlace solo abre desde la red de casa (o con VPN).
- **⚙️ Ajustes:** **varios sorteos** (Navidad 2026, El Niño 2027…; cada uno con su precio de décimo, los anteriores se conservan), copia de seguridad **.zip** (con las fotos) e importarla, exportar a **CSV**, y **Telegram**: aviso al apuntar premios y copia nocturna.

> **Sobre WhatsApp:** una web no puede mandar mensajes sola. Los botones 💬 abren el chat de esa persona con el texto escrito; adjuntas la foto y pulsas enviar.

---

## 🐳 Instalación con Portainer (recomendada)

*Stacks → Add stack → Web editor*, pega [`docker-compose.portainer.yml`](docker-compose.portainer.yml), pon la contraseña en *Environment variables* (`LOTERIA_ADMIN_PASSWORD`) y *Deploy the stack*. La imagen se construye directamente desde GitHub (`pull_policy: build`), los datos van al volumen `loteria-datos` y la web queda en **`http://IP-del-host:8530`**. Si no pones contraseña, se genera y sale en el registro del contenedor `loteria`. Para actualizar, si Portainer no coge lo nuevo: borra la imagen `loteria:local` y vuelve a desplegar el stack.

**Con `git clone` + `.env`:**
```bash
git clone https://github.com/hombrelobo2/loteria && cd loteria
cp .env.example .env && nano .env               # puerto, contraseña…
bash deploy/docker-actualizar.sh                # construye y arranca
docker compose logs web | grep contraseña      # si no pusiste contraseña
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
| `LOTERIA_ADMIN_PASSWORD` | `.env` / variables de Portainer | se genera | Contraseña para entrar; la generada se guarda en `/data/.admin_password` |
| `LOTERIA_SECRET_KEY` | `.env` | se genera | Firma de sesiones; la generada se guarda en `/data/.secret_key` |
| `LOTERIA_URL_BASE` | `.env` / compose | vacío | Dirección de los enlaces personales (p. ej. `http://192.168.1.5:8530`). Solo abren desde la red local o con VPN |
| `LOTERIA_COOKIE_SECURE` | `.env` / compose | `0` | `0` para entrar por `http://IP:puerto`; `1` solo si hay HTTPS delante |
| `LOTERIA_COPIA_HORA` | `.env` / compose | `03:20` | Hora de la copia nocturna por Telegram (si está activada en Ajustes) |

## 🧪 Desarrollo

```bash
pip install -r requirements.txt
LOTERIA_ADMIN_PASSWORD=algo python3 wsgi.py     # http://127.0.0.1:8003
python3 tests/test_app.py                       # prueba de extremo a extremo
```

Python 3 + Flask + SQLite + Pillow. Sin JS de terceros ni fuentes externas.

---

Code por Hombrelobo · Software libre bajo [GPL-3.0](LICENSE).

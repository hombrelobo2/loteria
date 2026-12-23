# Lotería · Estado del proyecto

Lotería de Navidad de una persona, desde el móvil y en la red local: mis números y con quién los comparto, lo que me comparten, resguardos con foto, WhatsApp y premios.

- **Repo:** https://github.com/hombrelobo2/loteria (GPL-3.0, «Code por Hombrelobo»)
- **Origen:** infraestructura de Gestión Menú 1.1.1 (Docker, Portainer, entrypoint, copias, Telegram, deploy/); la app es nueva.
- **Versión actual:** 1.4.0 · planificación inicial en [`PLANIFICACION.md`](../PLANIFICACION.md)

## Despliegue

Portainer en el host Docker 192.168.1.5, puerto **8530** (8500 CestaOLA, 8510 Amigo, 8520 Menú). systemd en el LXC 114: **8003**. Sin dominio ni proxy: `LOTERIA_COOKIE_SECURE=0` por defecto.

Nombres propios: paquete `loteria`, contenedores `loteria` y `loteria-copia`, imagen `loteria:local`, volumen `loteria-datos`, cookie `loteria_sesion`, `/opt/loteria`, `/var/lib/loteria`, `/etc/loteria/loteria.env`.

## Estructura

```
loteria/__init__.py   create_app(): login, rutas, euros(), a_cent(), WhatsApp, fotos, premios, ajustes, copia, CSV
loteria/db.py         esquema, sorteo activo, agenda, cuentas (billetes(), compartidos(), resumen()), parte_premio(), neto_decimo()
loteria/lista_oficial.py  lee el PDF de la lista de Navidad (pypdf) y dice qué premio tiene cada número
loteria/copias.py     .zip con la BD y resguardos/ (exportar/importar), copia previa, huella
loteria/telegram.py, nocturna.py, programador.py    como en las hermanas
loteria/templates/    base, _macros, login, error, inicio, mios/{lista, ficha, formulario}, conmigo/{lista, ficha, formulario},
                      personas, persona, premios, ajustes, comprobar + _comprobar (1.3.0), total (1.3.0)
loteria/static/       estilo.css (familia CestaOLA, azul lotería #1d3f6e), app.js
```

## Modelo de datos (importes en céntimos)
- `ajustes` (título, sorteo activo, Telegram), `sorteos(id, nombre, fecha, precio_decimo_cent, archivado)`.
- `personas(id, nombre, telefono, notas, token)`: agenda común; se crea sola al escribir un nombre nuevo (sin distinguir mayúsculas).
- `billetes(sorteo, numero, alias, origen, importe_cent, foto, premio_extra, premio_extra_estado, notas)` + `repartos(billete, persona, importe_cent, tipo, pagado, premio_pagado, enviado, confirmado, confirmado_en, notas)`.
- `compartidos(sorteo, numero, alias, persona, origen, importe_cent, tipo, pagado, confirmado, confirmado_en, foto, premio_extra, premio_extra_estado, cobrado, notas)`.
- `premiados(sorteo, numero, premio_decimo_cent)`.
- `comprobados(sorteo, numero, comprobado_en)` (1.3.0): números ya mirados en la lista oficial.
- `listas_oficiales(sorteo, datos, subida_en)` (1.4.0): la lista leída del PDF, en JSON.

## Decisiones
- **Premio por décimo y número**, a mano o confirmando lo que dice la lista oficial; la parte de cada línea = premio por décimo × importe ÷ precio del décimo, redondeada al céntimo. Se muestra bruto y neto (exentos 40.000 € por décimo, 20 % del resto).
- **Dinero en dos sentidos:** en mis números, `pagado` = me ha pagado su parte y `premio_pagado` = le he pagado su premio; en lo que me comparten, `pagado` = le he pagado mi parte y `cobrado` = he cobrado mi premio.
- **WhatsApp:** `wa.me` con el texto; la foto se adjunta a mano (sin HTTPS el móvil no deja compartir archivos). Como es local, los mensajes no llevan enlaces a la app. Pulsar 💬 marca el reparto como «enviado».
- **Repartos:** no se puede repartir más de lo comprado; un número no se repite en el mismo sorteo (se suma el importe).
- **Fotos:** reducidas a 1600 px en JPEG (o PDF tal cual) en `/data/resguardos`, nombres `<uuid>.jpg|pdf` y solo se sirven esos.
- **Sorteos:** varios; todo cuelga del sorteo activo. En Ajustes, «Archivar o eliminar»: primero botón de descargar copia; archivar (1.3.1) guarda copia previa, marca `archivado=1` (sale en «📦 Archivados» del selector, datos intactos, se puede desarchivar) y pasa al sorteo más reciente; eliminar exige escribir «BORRAR SORTEO» y guarda copia previa. Las copias previas de `/data/copias` se descargan en `/copias/<nombre>` (solo nombres `antes-de-…zip`).
- **Navegación (1.3.1):** sin pestaña «Resumen»: el título de la barra lleva al resumen (subrayado cuando estás en él). 5 pestañas.
- **Tipos de participación (1.1.0):** `vendido` (deuda si no está pagado), `cambiado` (lo que doy cuenta a favor y lo que me dan en contra: un cambio igualado da 0; `pagado` = saldado) y `regalado` (sin deuda). Lo de antes de la 1.1.0 queda como vendido.
- **Balance por persona:** neto = vendido sin pagar (me deben − debo) + diferencia de cambios sin saldar + premios por cobrar − premios por pagar. Sorteo activo o todos.
- **Enlace personal:** `/p/<token>` (aleatorio, se puede cambiar) es lo único accesible sin contraseña; enseña solo lo de esa persona en el sorteo activo y guarda 👍/👎 con fecha. Cambiar importe o tipo borra la confirmación. La URL sale de `LOTERIA_URL_BASE`; al ser solo red local, el enlace solo abre desde casa o con VPN.
- **Saldar (1.2.0):** `liquidaciones(persona, sorteo|NULL, tipo pago/condonacion, importe_cent con signo, fecha, notas)`. Positivo baja lo que me deben y negativo lo que debo. Se restan del neto. Con `sorteo_id` NULL (apuntado en «todos los sorteos») solo cuentan en esa vista. Deshacer = borrar el apunte.
- **Acceso (1.2.0):** usuario y hash (werkzeug/scrypt) en `ajustes`, creados en `/configurar` con un código de un solo uso que sale en el registro (`/data/.codigo_inicial`). Nada de secretos en el compose. Las instalaciones antiguas pasan `LOTERIA_ADMIN_PASSWORD` o `/data/.admin_password` a la base de datos (usuario `admin`). 2FA TOTP propio (RFC 6238, ±30 s), QR con `segno`, 8 códigos de recuperación guardados con hash. Límite: 5 fallos por IP en 15 min (tabla `intentos`, vale con varios workers). `LOTERIA_PROXY=1` activa ProxyFix. CSP sin JS en línea.
- **Comprobar el sorteo (1.3.0):** `/comprobar` lista una vez cada número que juego (mío y/o compartido) con filtros pendientes / comprobados / con premio / todos y un modo «uno a uno» que salta al siguiente pendiente. Se pone a mano el premio por décimo (el mismo dato que en Premios, con aviso de Telegram) o «Sin premio»; marca `comprobados`. Volver a pendiente conserva el premio.
- **Lista oficial en PDF (1.4.0):** se sube en `/comprobar`; la app solo propone y nada es premio hasta confirmarlo (uno a uno o todos los pendientes). Los que ya tenían otro premio puesto salen como «No coinciden» y confirmar todos no los toca. Se guarda la lista leída (una por sorteo), no el PDF. Se rechaza entera si no suma 15.304 premios y 14.000.000 € por serie, si la fecha no es la del sorteo o si el décimo no es de 20 €; si después cambian la fecha o el precio, deja de usarse. Los importes del PDF son por billete (÷10), los premios de un número se suman y el reintegro se añade aparte. `pdftotext` no sirve con este PDF (pierde líneas). Solo Navidad.
- **Resumen total (1.3.0):** `/total`. Gastado = comprado + lo que pago en lo que me comparten (vendido). Me cuesta = gastado − lo vendido − diferencia de cambios + condonaciones (lo que pongo cuando todos hayan pagado; = lo que juego + regalos dados − recibidos). Premio = mi parte bruto/neto. Beneficio neto = premio neto − me cuesta. «Me deben» / «Debo» salen de `balance_personas()` y coinciden con Personas.
- **Migraciones:** `db.migrar()` añade columnas al arrancar (y tras importar una copia) sin tocar los datos.
- **Telegram:** aviso al guardar premios nuevos o cambiados y copia nocturna (opcional).

## Historial

| Versión | Cambios |
|---|---|
| 1.4.0 | Subir el PDF de la lista oficial de Navidad en «Comprobar»: detecta el premio de cada número y se confirma |
| 1.3.3 | Desplegable de contactos propio en «Quién me lo comparte» y «Con quién»: al pulsar sale toda la agenda (también con un nombre ya puesto) y al escribir filtra sin tildes; antes dependía del `datalist` del navegador. Al cambiar de persona cambia también el móvil (antes se quedaba el de la anterior y al guardar se le ponía a la nueva) |
| 1.3.2 | El buscador de «Mis números» vuelve a filtrar (la tarjeta con `display:flex` de 1.3.1 anulaba `hidden`; ahora `[hidden]` gana siempre). La misma caja en «Me comparten», visible desde el primer número (antes solo con más de 4); busca sin tildes ni mayúsculas, varias palabras a la vez, y avisa si no hay coincidencias |
| 1.3.1 | Fuera la pestaña «Resumen» (se llega pulsando el título), 5 pestañas con más sitio en el móvil; tarjetas de «Mis números» más compactas (pseudónimo debajo del número, sin «—» vacío, chip «Yo» a la derecha); archivar sorteo y eliminar sorteo con copia previa descargable |
| 1.3.0 | Lista para comprobar el sorteo número a número (filtros y modo uno a uno, premio a mano) y resumen total: gastado, lo que me cuesta, me deben / debo (igual que el balance por persona), premio bruto/neto y beneficio neto |
| 1.2.1 | QR del 2FA: el SVG ya se escala entero (antes el CSS lo recortaba y las apps decían «no válido»), negro sobre blanco con borde de 4 módulos, emisor «Loteria» sin tilde y clave en grupos de 4 para meterla a mano |
| 1.2.0 | Pseudónimo en minúscula; saldar el balance con pago en metálico o condonación (con historial y deshacer); usuario y contraseña en la base de datos (fuera del compose) con 2FA TOTP, límite de intentos, cabeceras y guía de HTTPS |
| 1.1.0 | Balance por persona (vendido / cambiado / regalado + premios), un solo WhatsApp por persona, enlace personal para confirmar cada participación, pseudónimo de cada número (p. ej. «12423 OFICINA»), chip «premio asociado» |
| 1.0.0 | Primera versión: mis números con repartos y WhatsApp, me comparten con resguardo, premios bruto/neto, personas, varios sorteos, .zip/CSV, Telegram, Docker (8530) y systemd (8003) |

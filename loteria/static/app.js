/* SPDX-License-Identifier: GPL-3.0-or-later · Lotería · Code por Hombrelobo */
// Lotería — pequeños detalles de interfaz (sin dependencias)
(function () {
  // Confirmación para acciones peligrosas (formulario entero o un botón concreto)
  document.querySelectorAll('[data-confirmar]').forEach(function (f) {
    f.addEventListener('submit', function (e) { if (!window.confirm(f.dataset.confirmar)) e.preventDefault(); });
  });
  document.querySelectorAll('[data-confirmar-boton]').forEach(function (b) {
    b.addEventListener('click', function (e) { if (!window.confirm(b.dataset.confirmarBoton)) e.preventDefault(); });
  });

  // Nombre del archivo elegido (copia .zip y fotos en los formularios)
  [['copia', 'copia-nombre']].forEach(function (p) {
    var i = document.getElementById(p[0]), n = document.getElementById(p[1]);
    if (i && n) i.addEventListener('change', function () { if (i.files[0]) n.textContent = '✓ ' + i.files[0].name; });
  });
  document.querySelectorAll('input[data-foto]').forEach(function (i) {
    var n = i.parentNode.querySelector('[data-foto-nombre]');
    i.addEventListener('change', function () { if (n && i.files[0]) n.textContent = '✓ ' + i.files[0].name; });
  });

  // Subir la foto en cuanto se elige (fichas)
  document.querySelectorAll('form[data-autoenvio]').forEach(function (f) {
    var i = f.querySelector('input[type=file]'), l = f.querySelector('label');
    i.addEventListener('change', function () {
      if (!i.files[0]) return;
      if (l) l.textContent = '⏳ Subiendo…';
      f.submit();
    });
  });

  // Al elegir una persona de la agenda se rellena su móvil
  document.querySelectorAll('[data-persona]').forEach(function (c) {
    var nombre = c.querySelector('input[name=persona]'), tel = c.querySelector('input[name=telefono]');
    var opciones = c.querySelectorAll('datalist option');
    nombre.addEventListener('input', function () {
      var v = nombre.value.trim().toLowerCase();
      opciones.forEach(function (o) {
        if (o.value.toLowerCase() === v && o.dataset.tel && !tel.value) tel.value = o.dataset.tel;
      });
    });
  });

  // Botones de importe rápido (5 €, 10 €, 20 €)
  document.querySelectorAll('[data-rapidos]').forEach(function (g) {
    var campo = document.getElementById(g.dataset.rapidos);
    g.querySelectorAll('[data-valor]').forEach(function (b) {
      b.addEventListener('click', function () { campo.value = b.dataset.valor; campo.focus(); });
    });
  });

  // Tipo de participación: la casilla «pagado» solo tiene sentido si es vendido
  document.querySelectorAll('[data-tipo]').forEach(function (g) {
    var form = g.closest('form'), pago = form && form.querySelector('[data-solo-vendido]');
    if (!pago) return;
    function ver() { var m = g.querySelector('input:checked'); pago.hidden = m && m.value !== 'vendido'; }
    g.querySelectorAll('input').forEach(function (i) { i.addEventListener('change', ver); });
    ver();
  });

  // Seleccionar el enlace personal al pulsarlo (sin onclick: la CSP no deja JS en línea)
  document.querySelectorAll('[data-seleccionar]').forEach(function (i) {
    i.addEventListener('focus', function () { i.select(); });
  });

  // Buscar en las listas de números (sin tildes ni mayúsculas; varias palabras = todas deben estar)
  function plano(t) { return (t || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase(); }
  document.querySelectorAll('[data-buscar]').forEach(function (inp) {
    var filas = document.querySelectorAll(inp.dataset.buscar);
    var nada = inp.dataset.sinResultados && document.getElementById(inp.dataset.sinResultados);
    function filtrar() {
      var palabras = plano(inp.value).split(/\s+/).filter(Boolean), vistas = 0;
      filas.forEach(function (li) {
        var texto = plano(li.dataset.texto);
        var ver = palabras.every(function (p) { return texto.indexOf(p) >= 0; });
        li.hidden = !ver;
        if (ver) vistas++;
      });
      if (nada) nada.hidden = vistas > 0;
    }
    inp.addEventListener('input', filtrar);
    filtrar();  // por si el navegador recuerda lo escrito al volver atrás
  });

  // WhatsApp: se abre en otra pestaña; al volver, la página se recarga para ver «enviado»
  document.querySelectorAll('form[data-enviado]').forEach(function (f) {
    f.addEventListener('submit', function () {
      var b = f.querySelector('button');
      setTimeout(function () { if (b) b.textContent = '💬 Reenviar'; }, 300);
      document.addEventListener('visibilitychange', function v() {
        if (document.visibilityState === 'visible') { document.removeEventListener('visibilitychange', v); location.reload(); }
      });
    });
  });

  // Borrar sorteo: el botón solo se activa al escribir la frase exacta
  document.querySelectorAll('input[data-frase]').forEach(function (inp) {
    var btn = inp.form.querySelector('[data-boton-frase]');
    function normal(t) { return t.trim().replace(/\s+/g, ' ').toUpperCase(); }
    function pintar() { btn.disabled = normal(inp.value) !== inp.dataset.frase; }
    inp.addEventListener('input', pintar); pintar();
  });
})();

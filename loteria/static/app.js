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

  function plano(t) { return (t || '').normalize('NFD').replace(/[\u0300-\u036f]/g, '').toLowerCase(); }

  // Elegir persona de la agenda: desplegable propio. El nativo (datalist) cambia con cada navegador: en el móvil
  // casi no se ve y, con un nombre ya escrito, solo enseña ese. Sin JavaScript sigue funcionando el nativo.
  document.querySelectorAll('[data-persona]').forEach(function (c) {
    var nombre = c.querySelector('input[name=persona]'), tel = c.querySelector('input[name=telefono]');
    var agenda = Array.prototype.map.call(c.querySelectorAll('datalist option'), function (o) {
      return { nombre: o.value, tel: o.dataset.tel || '' };
    }).sort(function (a, b) { return a.nombre.localeCompare(b.nombre, 'es'); });  // Íñigo tras Eva, no al final
    if (!agenda.length) return;

    // El móvil acompaña a la persona; el que se ha escrito a mano no se toca
    function esDeAgenda(t) { return agenda.some(function (p) { return p.tel === t; }); }
    function ponerMovil() {
      var v = nombre.value.trim().toLowerCase();
      var p = agenda.filter(function (x) { return x.nombre.toLowerCase() === v; })[0];
      if (!tel.value || esDeAgenda(tel.value)) tel.value = p ? p.tel : '';
    }

    var caja = document.createElement('div'), boton = document.createElement('button'), lista = document.createElement('ul');
    var activa = -1;
    caja.className = 'combo';
    nombre.parentNode.insertBefore(caja, nombre);
    nombre.removeAttribute('list');
    boton.type = 'button'; boton.className = 'combo-boton'; boton.tabIndex = -1; boton.textContent = '▾';
    boton.setAttribute('aria-label', 'Ver los contactos');
    lista.id = nombre.id + '-opciones'; lista.className = 'combo-lista'; lista.hidden = true;
    lista.setAttribute('role', 'listbox'); lista.setAttribute('aria-label', 'Contactos');
    nombre.setAttribute('role', 'combobox'); nombre.setAttribute('aria-autocomplete', 'list');
    nombre.setAttribute('aria-controls', lista.id); nombre.setAttribute('aria-expanded', 'false');
    caja.append(nombre, boton, lista);

    function cerrar() {
      lista.hidden = true; activa = -1;
      nombre.setAttribute('aria-expanded', 'false'); nombre.removeAttribute('aria-activedescendant');
    }
    // Que la lista no quede tapada por el teclado del móvil ni por el final de la pantalla
    function aLaVista() {
      if (lista.hidden) return;
      var vv = window.visualViewport, alto = vv ? vv.offsetTop + vv.height : window.innerHeight;
      var sobra = lista.getBoundingClientRect().bottom + 12 - alto;
      var barra = document.querySelector('.barra');
      var hueco = nombre.getBoundingClientRect().top - (barra ? barra.offsetHeight : 0) - 12;
      if (sobra > 0 && hueco > 0) window.scrollBy(0, Math.min(sobra, hueco));
    }
    function abrir(filtro) {
      var palabras = plano(filtro).split(/\s+/).filter(Boolean);
      var ahora = nombre.value.trim().toLowerCase();
      lista.textContent = ''; activa = -1; nombre.removeAttribute('aria-activedescendant');
      agenda.forEach(function (p) {
        var texto = plano(p.nombre);
        if (!palabras.every(function (x) { return texto.indexOf(x) >= 0; })) return;
        var li = document.createElement('li'), n = document.createElement('span');
        li.id = lista.id + '-' + lista.children.length;
        li.setAttribute('role', 'option');
        li.setAttribute('aria-selected', p.nombre.toLowerCase() === ahora ? 'true' : 'false');
        n.textContent = p.nombre; li.append(n);
        if (p.tel) { var t = document.createElement('small'); t.textContent = p.tel; li.append(t); }
        li.addEventListener('click', function () { nombre.value = p.nombre; ponerMovil(); cerrar(); });
        lista.append(li);
      });
      if (!lista.children.length) return cerrar();
      lista.hidden = false; lista.scrollTop = 0;
      nombre.setAttribute('aria-expanded', 'true');
      aLaVista();
    }
    function mover(paso) {
      var filas = lista.children;
      if (activa >= 0) filas[activa].classList.remove('activa');
      activa = activa < 0 ? (paso > 0 ? 0 : filas.length - 1) : (activa + paso + filas.length) % filas.length;
      filas[activa].classList.add('activa');
      filas[activa].scrollIntoView({ block: 'nearest' });
      nombre.setAttribute('aria-activedescendant', filas[activa].id);
    }

    nombre.addEventListener('click', function () { if (lista.hidden) abrir(''); });  // al pulsar, la agenda entera
    nombre.addEventListener('input', function () { ponerMovil(); abrir(nombre.value); });
    nombre.addEventListener('keydown', function (e) {
      if (e.isComposing) return;
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        if (lista.hidden) abrir('');
        mover(e.key === 'ArrowDown' ? 1 : -1);
      } else if (e.key === 'Enter' && activa >= 0) { e.preventDefault(); lista.children[activa].click(); }
      else if (e.key === 'Escape' && !lista.hidden) { e.preventDefault(); cerrar(); }
    });
    nombre.addEventListener('blur', cerrar);
    // Pulsar la flecha o la lista no quita el foco del campo (ni saca el teclado si no estaba)
    [boton, lista].forEach(function (el) { el.addEventListener('mousedown', function (e) { e.preventDefault(); }); });
    boton.addEventListener('click', function () { if (lista.hidden) abrir(''); else cerrar(); });
    document.addEventListener('click', function (e) { if (!caja.contains(e.target) && !c.querySelector('label[for=persona]').contains(e.target)) cerrar(); });
    if (window.visualViewport) window.visualViewport.addEventListener('resize', aLaVista);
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

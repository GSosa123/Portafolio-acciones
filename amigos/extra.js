/* ============================================================
   Versión para compartir: cartera vacía al inicio, carga propia.
   ============================================================ */
function sinCred() { return !(num(S.credito.saldo) > 0); }
function htmlBienvenida() {
  return '<div class="dash"><div class="w" style="padding:22px 18px">' +
    '<h3 style="margin:0 0 6px">Bienvenido</h3>' +
    '<p class="i" style="margin:0 0 14px">Carga tu cartera para ver cuánto vale, cuánto ganas, tus dividendos y si le ganas al mercado chileno.</p>' +
    '<button type="button" class="btn" data-tab="cartola" style="width:100%">Cargar mi cartera</button>' +
    '<p class="i" style="margin:12px 0 0;font-size:12px">Tus datos quedan guardados solo en este teléfono. Nadie más los ve.</p>' +
    '</div>' + htmlVivo() + htmlInd() + '</div>';
}
function htmlAgregar() {
  var hoy = hoyLocal(), h = '<div class="sec"><h2>Agregar acción a mano</h2>' +
    '<p class="i">Usa el código de la Bolsa de Santiago (ej. CHILE, SQM-B, FALABELLA). El precio se actualiza solo.</p>' +
    '<div class="fr" style="grid-template-columns:1fr 1fr">' +
    '<label>Acción<input type="text" id="npTk" autocapitalize="characters" autocomplete="off" placeholder="CHILE"></label>' +
    '<label>Cantidad<input type="number" id="npQ" inputmode="decimal" step="any" placeholder="1000"></label>' +
    '<label>Precio de compra<input type="number" id="npP" inputmode="decimal" step="any" placeholder="150,5"></label>' +
    '<label>Fecha de compra<input type="date" id="npF" value="' + hoy + '"></label>' +
    '</div><button type="button" class="btn" id="npAdd">Agregar</button>' +
    (S.npMsg ? '<p class="i" style="margin-top:8px">' + esc(S.npMsg) + '</p>' : '');
  if (S.posiciones.length) {
    h += '<div class="lbl" style="margin-top:14px">Mis acciones</div>';
    S.posiciones.forEach(function (p, i) {
      h += '<div class="item" style="display:flex;justify-content:space-between;align-items:center;gap:10px">' +
        '<span class="num">' + dotTk(p.ticker) + '<b>' + esc(p.ticker) + '</b> · ' + miles(p.acciones) + ' acc. · ' + precioTxt(num(p.ppc)) + '</span>' +
        '<button type="button" class="acc" style="font-size:11px;font-weight:800;text-transform:uppercase" data-delpos="' + i + '">Quitar</button></div>';
    });
  }
  return h + '</div>';
}
function agregarPosicion() {
  var tk = String((document.getElementById('npTk') || {}).value || '').trim().toUpperCase().replace(/\.SN$/, '').replace(/\s+/g, '');
  var q = num((document.getElementById('npQ') || {}).value), p = num((document.getElementById('npP') || {}).value);
  var f = String((document.getElementById('npF') || {}).value || hoyLocal());
  if (!/^[A-Z0-9][A-Z0-9-]{0,14}$/.test(tk)) { S.npMsg = 'Escribe el código de la acción (ej. CHILE).'; render(); return; }
  if (!(q > 0) || !(p > 0)) { S.npMsg = 'Falta la cantidad o el precio de compra.'; render(); return; }
  var ya = null;
  S.posiciones.forEach(function (x) { if (x.ticker === tk) ya = x; });
  if (ya) {
    var tot = num(ya.acciones) + q;
    ya.ppc = (num(ya.ppc) * num(ya.acciones) + p * q) / tot;
    ya.pcb = ya.ppc;
    ya.acciones = tot;
  } else {
    S.posiciones.push({
      ticker: tk, nombre: tk, acciones: q, ppc: p, pcb: p, precio: p, beta: 1, tipo: 'Core', desde: f, est: false,
      dy: 0, dyTipo: 'recurrente', divAcum: 0, min52: 0, criterio: ''
    });
  }
  S.operaciones = S.operaciones || [];
  S.operaciones.push({ f: f, tk: tk, q: q, m: -Math.round(q * p) });
  S.npMsg = tk + ' agregada.';
  guardar(); render();
  actualizarPrecios(true);
}
document.addEventListener('click', function (e) {
  var t = e.target && e.target.closest ? e.target.closest('#npAdd,[data-delpos]') : null;
  if (!t) return;
  e.preventDefault(); e.stopPropagation();
  if (t.id === 'npAdd') { agregarPosicion(); return; }
  var i = +t.getAttribute('data-delpos'), p = S.posiciones[i];
  if (!p) return;
  S.posiciones.splice(i, 1);
  S.operaciones = (S.operaciones || []).filter(function (o) { return o.tk !== p.ticker; });
  S.npMsg = p.ticker + ' quitada.';
  guardar(); render();
}, true);

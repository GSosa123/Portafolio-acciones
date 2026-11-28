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
      ticker: tk, nombre: nombreEmpresa(tk), acciones: q, ppc: p, pcb: p, precio: p, beta: 1, tipo: 'Core', desde: f, est: false,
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

/* ---------- Nombres de empresas chilenas (IPSA y otras frecuentes) ---------- */
var EMPRESAS_CL = {
  'AGUAS-A': 'Aguas Andinas', 'ANDINA-B': 'Embotelladora Andina', 'ANDINA-A': 'Embotelladora Andina', 'BCI': 'Banco BCI', 'BSANTANDER': 'Banco Santander Chile',
  'CAP': 'CAP', 'CCU': 'CCU', 'CENCOMALLS': 'Cencosud Shopping', 'CENCOSUD': 'Cencosud', 'CHILE': 'Banco de Chile', 'CMPC': 'Empresas CMPC',
  'COLBUN': 'Colbún', 'CONCHATORO': 'Viña Concha y Toro', 'COPEC': 'Empresas Copec', 'ECL': 'Engie Energía Chile', 'ENELAM': 'Enel Américas',
  'ENELCHILE': 'Enel Chile', 'ENTEL': 'Entel', 'FALABELLA': 'Falabella', 'IAM': 'Inversiones Aguas Metropolitanas', 'ITAUCL': 'Banco Itaú Chile',
  'LTM': 'LATAM Airlines', 'MALLPLAZA': 'Mallplaza', 'PARAUCO': 'Parque Arauco', 'QUINENCO': 'Quiñenco', 'RIPLEY': 'Ripley', 'SALFACORP': 'SalfaCorp',
  'SECURITY': 'Grupo Security', 'SMU': 'SMU Unimarc', 'SONDA': 'Sonda', 'SQM-B': 'SQM', 'SQM-A': 'SQM', 'VAPORES': 'Sudamericana de Vapores',
  'ORO BLANCO': 'Oro Blanco', 'BESALCO': 'Besalco', 'HITES': 'Hites', 'FORUS': 'Forus', 'ZOFRI': 'Zofri', 'MASISA': 'Masisa', 'ILC': 'Inversiones La Construcción',
  'AESANDES': 'AES Andes', 'SCHWAGER': 'Schwager', 'BICECORP': 'Bicecorp', 'SOQUICOM': 'Soquimich Comercial', 'MULTIFOODS': 'Multiexport Foods',
  'CAMANCHACA': 'Camanchaca', 'BLUMAR': 'Blumar', 'SALMOCAM': 'Salmones Camanchaca', 'ENJOY': 'Enjoy', 'NUEVAPOLAR': 'Nueva Polar', 'WATTS': 'Watts',
  'EMBONOR-B': 'Coca-Cola Embonor', 'INGEVEC': 'Ingevec', 'MANQUEHUE': 'Inmobiliaria Manquehue', 'PAZ': 'Paz Corp', 'SOCOVESA': 'Socovesa', 'TRICOT': 'Tricot',
  'VAPORES': 'Sudamericana de Vapores', 'ENELGXCH': 'Enel Generación Chile', 'CINTAC': 'Cintac', 'ANTARCHILE': 'AntarChile', 'ALMENDRAL': 'Almendral'
};
function nombreEmpresa(tk) { return EMPRESAS_CL[tk] || tk; }

/* ---------- Pegar varias acciones de una vez (cualquier corredora) ---------- */
function htmlPegar() {
  return '<details class="tech"><summary>Pegar varias acciones de una vez ▾</summary><div class="sec">' +
    '<p class="i">Una acción por línea: código, cantidad y precio de compra. La fecha es opcional. Sirve con cualquier corredora.</p>' +
    '<textarea id="npLista" rows="5" placeholder="CHILE 5000 150\nSQM-B 100 40000 01/06/2026\nFALABELLA 300 2900"></textarea>' +
    '<button type="button" class="btn" id="npPegar">Agregar todas</button></div></details>';
}
function parseLista(txt) {
  var out = [], malas = [];
  String(txt || '').split(/\n/).forEach(function (L) {
    L = L.trim(); if (!L) return;
    var f = '', mf = L.match(/(\d{1,2})[\/-](\d{1,2})[\/-](\d{4})/) || L.match(/(\d{4})-(\d{2})-(\d{2})/);
    if (mf) { f = mf[1].length === 4 ? mf[1] + '-' + mf[2] + '-' + mf[3] : mf[3] + '-' + ('0' + mf[2]).slice(-2) + '-' + ('0' + mf[1]).slice(-2); L = L.replace(mf[0], ' '); }
    var mt = L.match(/^\s*([A-Za-z][A-Za-z0-9]*(?:-[A-Za-z])?)(?:\.SN)?\b/);
    var nums = (L.replace(mt ? mt[0] : '', ' ').match(/\$?\s?[\d.,]+/g) || []).map(function (s) { return parseCL(s.replace(/[$\s]/g, '')); }).filter(function (x) { return x > 0; });
    if (!mt || nums.length < 2) { malas.push(L); return; }
    out.push({ tk: mt[1].toUpperCase(), q: nums[0], p: nums[1], f: f || hoyLocal() });
  });
  return { ok: out, malas: malas };
}
function sumarPosicion(tk, q, p, f) {
  var ya = null;
  S.posiciones.forEach(function (x) { if (x.ticker === tk) ya = x; });
  if (ya) {
    var tot = num(ya.acciones) + q;
    ya.ppc = (num(ya.ppc) * num(ya.acciones) + p * q) / tot; ya.pcb = ya.ppc; ya.acciones = tot;
    if (f < String(ya.desde)) ya.desde = f;
  } else {
    S.posiciones.push({ ticker: tk, nombre: nombreEmpresa(tk), acciones: q, ppc: p, pcb: p, precio: p, beta: 1, tipo: 'Core', desde: f, est: false,
      dy: 0, dyTipo: 'recurrente', divAcum: 0, min52: 0, criterio: '' });
  }
  S.operaciones = S.operaciones || [];
  S.operaciones.push({ f: f, tk: tk, q: q, m: -Math.round(q * p) });
}
document.addEventListener('click', function (e) {
  var t = e.target && e.target.closest ? e.target.closest('#npPegar') : null;
  if (!t) return;
  e.preventDefault(); e.stopPropagation();
  var r = parseLista((document.getElementById('npLista') || {}).value);
  r.ok.forEach(function (x) { sumarPosicion(x.tk, x.q, x.p, x.f); });
  S.npMsg = r.ok.length ? 'Agregué ' + r.ok.length + (r.ok.length === 1 ? ' acción.' : ' acciones.') : 'No encontré acciones en el texto.';
  if (r.malas.length) S.npMsg += ' No entendí: ' + r.malas.slice(0, 3).join(' | ') + '.';
  guardar(); render();
  if (r.ok.length) { NOT.dirPedidas = {}; noticiasDirectas(); actualizarPrecios(true); }
}, true);

/* ---------- Noticias directo desde el teléfono (Google Noticias) ---------- */
NOT.dir = []; NOT.dirPedidas = {};
function noticiasDirectas() {
  if (!window.Capacitor || !window.DOMParser) return;
  var tienen = {};
  (NOT.items || []).forEach(function (it) { if (it.fuente !== 'Google Noticias') tienen[it.ticker] = 1; });
  S.posiciones.forEach(function (p) {
    var tk = p.ticker;
    if (tienen[tk] || NOT.dirPedidas[tk]) return;
    NOT.dirPedidas[tk] = 1;
    var q = '"' + nombreEmpresa(tk) + '"' + (EMPRESAS_CL[tk] ? '' : ' acción');
    var url = 'https://news.google.com/rss/search?q=' + encodeURIComponent(q + ' when:30d') + '&hl=es-419&gl=CL&ceid=CL:es-419';
    fetch(url).then(function (r) { return r.text(); }).then(function (x) {
      var d = new DOMParser().parseFromString(x, 'text/xml'), its = d.getElementsByTagName('item'), i, lim = Date.now() - 3 * 864e5;
      for (i = 0; i < its.length && i < 15; i++) {
        var g = function (n) { var e = its[i].getElementsByTagName(n)[0]; return e ? e.textContent : ''; };
        var t = Date.parse(g('pubDate')) || Date.now(), src = g('source') || 'Prensa';
        var it = { ticker: tk, fuente: src, tipo: 'Noticia', fecha: new Date(t - 3 * 3600000).toISOString().slice(0, 10),
          titulo: g('title').replace(/\s+-\s+[^-]+$/, ''), url: g('link'), importante: t > lim, dir: true };
        NOT.dir.push(it); NOT.items.push(it);
      }
      NOT.items.sort(function (a, b) { return String(b.fecha).localeCompare(String(a.fecha)); });
      if (S.tab === 'noticias') renderNoticias();
    }).catch(function () { NOT.dirPedidas[tk] = 0; });
  });
}

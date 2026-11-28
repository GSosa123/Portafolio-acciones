#!/usr/bin/env python3
"""Genera la versión "para amigos" de la app: mismo diseño, SIN datos personales.

Lee ../index.html (la app personal) y escribe amigos/www/index.html:
- Cartera, operaciones, dividendos, crédito y cartolas: vacíos.
- Cada persona carga su cartola o agrega acciones a mano; todo queda solo en su teléfono.
- Sin saludo personal, sin canal de avisos ntfy, sin El Mercurio (suscripción personal).
Si algún reemplazo no encuentra su texto, el script falla (así no se cuela nada personal).
"""
import json
import pathlib
import re
import sys

AQUI = pathlib.Path(__file__).resolve().parent
SRC = AQUI.parent / 'index.html'
OUT = AQUI / 'www' / 'index.html'

h = SRC.read_text(encoding='utf-8')


def rep(viejo, nuevo, n=1):
    global h
    c = h.count(viejo)
    if c != n:
        sys.exit('No encontré (o hay %d veces) el texto: %r' % (c, viejo[:80]))
    h = h.replace(viejo, nuevo)


def rep_re(patron, nuevo, flags=re.S):
    global h
    h2, c = re.subn(patron, nuevo, h, count=1, flags=flags)
    if c != 1:
        sys.exit('No encontré el patrón: %r' % patron[:80])
    h = h2


# 1) Datos maestros vacíos
MAESTRO = {
    'version': '2026-11-28',
    'cfg': {
        'hoy': '2026-11-28', 'costoCredito': 0, 'tasaMensual': 0, 'wacc': 10,
        'rf': 5.6, 'erp': 6, 'capmUmbral': 9.38, 'spreadMin': 2, 'comision': 0.7,
        'tpm': 4.5, 'inflacion': 4.0, 'topeConc': 45, 'dpMax': 75, 'caja': 0, 'twrBroker12M': 0,
        'cartolaCorte': '', 'comFija': 0, 'limPerdida': 0, 'limVaR': 0, 'limDD': 15, 'ltvMax': 60
    },
    'credito': {
        'pagare': '', 'montoOriginal': 0, 'saldo': 0, 'cuotas': 0, 'pagadas': 0, 'cuotaMensual': 0,
        'interesesPagados': 0, 'capitalAmortizado': 0, 'costoTotalIntereses': 0, 'fondo': 0,
        'fondoCuotas': 0, 'cursado': '', 'primeraCuota': '', 'vencimiento': '', 'diaDebito': 0, 'prepagoMinPct': 0
    },
    'posiciones': [], 'eventos': [], 'rotaciones': [], 'dividendos': [], 'operaciones': [], 'decisiones': []
}
rep_re(r"var MAESTRO = \{.*?\n\};\n", 'var MAESTRO = ' + json.dumps(MAESTRO, ensure_ascii=False) + ';\n')
rep("var KEY = 'cartera_apalancada';", "var KEY = 'cartera_amigo';")
rep("Datos maestros: cartolas Banchile oct–nov 2026, corte 26/11/2026", "Datos maestros: vacíos (versión para compartir)")

rep_re(r"<title>[^<]*</title>", "<title>Mi Cartera</title>")

# 2) Vista estática (traía la cartera personal) -> vacía
rep_re(r'<div id="estatico">.*?\n</div>\n\n<div class="pane on" id="p-panel">',
       '<div id="estatico"></div>\n\n<div class="pane on" id="p-panel">')

# 3) Saludo y recarga automática del sitio publicado
rep('<span>Hola, Guillermo</span>', '<span>Tu cartera, en tu teléfono</span>')
rep_re(r'<script>\n/\* Si hay una versión nueva publicada.*?</script>\n', '')

# 4) Noticias: sin ntfy personal ni El Mercurio
rep("var NTFY_TOPIC = 'cartera-gsosa-7k3q9xw2';", "var NTFY_TOPIC = '';")
rep("""    '<p class="i" style="margin:6px 0 0;font-size:12px">Avisos al celular: instala la app <b>ntfy</b> y suscríbete a <b>' + NTFY_TOPIC + '</b>.</p></div>';""",
    """    '</div>';""")
rep("var NOTF_OPC = [['todo', 'Todo'], ['cmf', 'Hechos CMF'], ['prensa', 'Prensa'], ['merc', 'Mercurio'], ['reco', 'Recomendaciones']];",
    "var NOTF_OPC = [['todo', 'Todo'], ['cmf', 'Hechos CMF'], ['prensa', 'Prensa']];")
rep("  if (NOTF === 'todo' || NOTF === 'merc') h += seccionMercurio(mias);\n  if (NOTF === 'reco') h += seccionPrivada(mias) + seccionRecos(mias);\n", "")
rep("  getJSON(MERC_URL + '?t=' + Date.now(), 10000)", "  if (MERC_URL) getJSON(MERC_URL + '?t=' + Date.now(), 10000)")
rep("var MERC_URL = 'https://raw.githubusercontent.com/GSosa123/Portafolio-acciones/main/mercurio.json';", "var MERC_URL = '';")

# 5) pdf.js incluido dentro de la app (no depende de un CDN)
rep("var PDFJS_URL = 'https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.min.js';", "var PDFJS_URL = 'pdf.min.js';")
rep("var PDFJS_WORKER = 'https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js';", "var PDFJS_WORKER = 'pdf.worker.min.js';")

# 6) Dentro del APK, Yahoo se consulta directo (sin proxies públicos)
rep("var PRECIOS_MAX_EDAD = 60 * 60 * 1000;", "var PRECIOS_MAX_EDAD = 60 * 60 * 1000;\nif (window.Capacitor) PROXIES.unshift(function (u) { return u; });")

# 7) Sin crédito: se ocultan indicadores, alertas y pestaña del préstamo
rep("  var C = {\n    cred: ['Retorno vs crédito'",
    "  if (sinCred()) L = L.filter(function (x) { return ['cred', 'dp', 'fondo'].indexOf(x.id) < 0; });\n"
    "  var C = {\n    cred: ['Retorno vs crédito'")
rep("  return out;\n}\n\n/* ============================================================\n   Render\n",
    "  if (sinCred()) out = out.filter(function (a) { return !/Fondo de contingencia|Deuda sobre patrimonio|Intereses acumulados/.test(a.t); });\n"
    "  if (!S.posiciones.length) out = [];\n"
    "  return out;\n}\n\n/* ============================================================\n   Render\n")
rep(".filter(function (o) { return D[o[0]]; }", ".filter(function (o) { return D[o[0]] && !(sinCred() && (o[0] === 'credito' || o[0] === 'prestamo')); }")
rep("  var sc = seccDe(S.tab), nv = '', bb = '';",
    "  SECC[1].tabs = sinCred() ? ['papeles', 'cartera', 'cartola'] : ['papeles', 'cartera', 'credito', 'cartola'];\n"
    "  if (S.tab === 'credito' && sinCred()) S.tab = 'papeles';\n"
    "  var sc = seccDe(S.tab), nv = '', bb = '';")
rep("'cartola'], sub: { papeles: 'Acciones', cartera: 'Ratios', credito: 'Crédito', cartola: 'Cartola' }",
    "'cartola'], sub: { papeles: 'Acciones', cartera: 'Ratios', credito: 'Crédito', cartola: 'Cargar' }")

# 8) Inicio vacío: bienvenida en vez de indicadores en cero
rep("function renderPanel(k) {\n  renderDash(k);",
    "function renderPanel(k) {\n"
    "  if (!S.posiciones.length) { document.getElementById('dash').innerHTML = htmlBienvenida(); document.getElementById('cards').innerHTML = ''; document.getElementById('cosmetico').innerHTML = ''; return; }\n"
    "  renderDash(k);")

# 9) Cargar cartera: además de la cartola, agregar acciones a mano
rep("  document.getElementById('cartola').innerHTML = h;\n}",
    "  if (!S.cfg.cartolaCorte) { var ib = h.indexOf('<div class=\"sec\"><div class=\"lbl\">Lo que el broker'); if (ib >= 0) h = h.slice(0, ib); }\n  h = htmlAgregar() + h;\n  document.getElementById('cartola').innerHTML = h;\n}")
rep("'<button type=\"button\" class=\"acc\" style=\"margin-top:12px;font-size:12px;font-weight:800;text-transform:uppercase\" data-act=\"reset\">Restaurar datos maestros</button></div>';",
    "'<button type=\"button\" class=\"acc\" style=\"margin-top:12px;font-size:12px;font-weight:800;text-transform:uppercase\" data-act=\"reset\">Borrar toda mi cartera</button></div>';")

# 9b) Guardar también las operaciones (aquí las crea cada usuario) y "borrar todo" limpio
rep("hist: S.hist || {}, dividendos: S.dividendos, eeff:", "hist: S.hist || {}, dividendos: S.dividendos, operaciones: S.operaciones || [], eeff:")
rep("    S.estudio = d.estudio || [];\n", "    S.estudio = d.estudio || [];\n    S.operaciones = d.operaciones || [];\n")
rep("confirm('Restaurar los datos maestros al 26/11/2026? Se pierde lo editado.')", "confirm('¿Borrar toda tu cartera de este teléfono?')")
rep("      S.rotaciones = clon(MAESTRO.rotaciones); S.decisiones = [];\n", "      S.rotaciones = []; S.decisiones = []; S.dividendos = []; S.operaciones = []; S.hist = {}; S.cartolaDiff = []; S.cartolaMsg = '';\n")

# 11) Independiente de la cuenta del dueño: en el APK todo se pide directo desde el teléfono
rep("    for (i = 0; i < tks.length; i++) if (viejo || !q[tks[i]]) pedir.push(tks[i]);",
    "    for (i = 0; i < tks.length; i++) if (!q[tks[i]] || (tks[i].charAt(0) !== '^' && (viejo || window.Capacitor))) pedir.push(tks[i]);")
rep("  if (tk === '^IPSA') return Promise.reject(new Error('IPSA viene de precios.json'));",
    "  if (tk === '^IPSA' && !window.Capacitor) return Promise.reject(new Error('IPSA viene de precios.json'));")
rep("    NOT.items = j.items || []; NOT.usdclp = num(j.usdclp);", "    NOT.items = (j.items || []).concat(NOT.dir || []); NOT.usdclp = num(j.usdclp);")
rep("    calcCache = null; render();\n  }, function () { NOT.estado = 'No pude cargar las noticias ahora. Reintenta más tarde.'; if (S.tab === 'noticias') render(); });",
    "    calcCache = null; render(); noticiasDirectas();\n  }, function () { NOT.estado = ''; noticiasDirectas(); if (S.tab === 'noticias') render(); });")
rep("'. Se revisa la CMF y la prensa cada 2 horas.'", "'. Hechos CMF y prensa; las noticias de tus acciones se buscan al abrir la app.'")
rep("  h = htmlAgregar() + h;", "  h = htmlAgregar() + htmlPegar() + h;")
rep("comparable con Banchile", "comparable con tu cartola")

EXTRA = (AQUI / 'extra.js').read_text(encoding='utf-8')
rep("\ncargar();\n", "\n" + EXTRA + "\ncargar();\nif (String(S.cfg.hoy) < hoyLocal()) S.cfg.hoy = hoyLocal();\n")

# 10) Control final: que no quede nada personal
PROHIBIDO = ['Guillermo', 'gsosa-7k3q9xw2', '495192033896053178', '7092889', '24268', '16730', '219047', '32497', 'cartera_apalancada']
for p in PROHIBIDO:
    if p in h:
        i = h.index(p)
        sys.exit('Quedó un dato personal: %r … %r' % (p, h[max(0, i - 60):i + 60]))

OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(h, encoding='utf-8')
print('OK ->', OUT, len(h), 'bytes')

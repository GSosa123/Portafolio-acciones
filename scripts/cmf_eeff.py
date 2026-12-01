# -*- coding: utf-8 -*-
"""
EEFF de TODAS las empresas de la CMF, listos para el buscador de la app.

Usa la misma fuente y la misma lógica que el programa del magíster (descargar_eeff.py):
la CMF publica cada trimestre UN archivo con los estados financieros IFRS de todas
las sociedades. Este script baja esos archivos, saca las cifras clave de cada empresa
y deja, en la carpeta cmf/:

  cmf/indice.json         lista de empresas (RUT, nombre, último trimestre)
  cmf/e/<RUT>.json        sus cifras en el mismo formato que eeff.json (anual, trim, ytd, bal)

La app solo lee estos archivos: no corre Python ni usa Claude por cada búsqueda.
Montos en millones (MM) de la moneda en que reporta la empresa.
"""

import csv
import datetime as dt
import io
import json
import re
import sys
import time
import unicodedata
import zipfile
from pathlib import Path

import requests

RAIZ = Path(__file__).resolve().parent.parent
SALIDA = RAIZ / "cmf"
CACHE = RAIZ / ".cache_cmf"
URL_CMF = "https://www.cmfchile.cl/institucional/estadisticas/ver_archivo.php"
FUENTE = "https://www.cmfchile.cl/institucional/estadisticas/estadisticas_ifrs.php"
ANIOS = 5          # cierres anuales hacia atrás
ANIOS_TRIM = 3     # años con trimestres (incluye el actual)


def norm(t):
    t = str(t).lower()
    return "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c)).strip()


def rut_n(r):
    r = str(r).strip().upper()
    if "-" in r:
        r = r.split("-")[0]
    return re.sub(r"\D", "", r)


def estado_std(e):
    e = str(e).strip().upper()
    if e.startswith("ESF"):
        return "ESF"
    if e == "ERI":
        return "ERI"
    if e.startswith("ER"):
        return "ER"
    if e.startswith("EFM") or e.startswith("EFE"):
        return "EFE"
    return "OTRO"


# ------------------------------------------------------------------ descarga
def leer(contenido):
    b = io.BytesIO(contenido)
    if zipfile.is_zipfile(b):
        z = zipfile.ZipFile(b)
        arch = [x for x in z.namelist() if not x.endswith("/")]
        if not arch:
            return ""
        contenido = z.read(arch[0])
    for enc in ("utf-8", "latin1"):
        try:
            return contenido.decode(enc)
        except UnicodeDecodeError:
            continue
    return contenido.decode("latin1", "replace")


def descargar(periodo, reciente):
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"cmf_{periodo}.bin"
    if f.exists() and f.stat().st_size > 1000:
        edad = (time.time() - f.stat().st_mtime) / 86400
        if not reciente or edad < 0.5:
            return leer(f.read_bytes())
    for i in range(1, 4):
        try:
            r = requests.get(URL_CMF, params={"inicio": periodo, "termino": periodo},
                             headers={"User-Agent": "Mozilla/5.0"}, timeout=(30, 300))
            r.raise_for_status()
            texto = leer(r.content)
            if texto.count("\n") > 100:
                f.write_bytes(r.content)
            elif f.exists():
                return leer(f.read_bytes())
            return texto
        except requests.RequestException as exc:
            print(f"  CMF no respondió ({i}/3) {periodo}: {exc.__class__.__name__}")
            time.sleep(5 * i)
    if f.exists():
        return leer(f.read_bytes())
    return ""


def parsear(texto, periodo):
    """{rut: {'nombre', 'moneda', 'filas': [(estado, cuenta_norm, valor)]}} solo del período pedido."""
    emp = {}
    for p in csv.reader(io.StringIO(texto), delimiter=";"):
        if len(p) < 9 or p[0].strip() != periodo:
            continue
        rut, nombre, tipo, moneda, cuenta, valor, estado = p[1], p[2], p[3].strip().upper(), p[4], p[5], p[6], p[8]
        try:
            v = float(valor.strip())
        except ValueError:
            continue
        r = rut_n(rut)
        if not r:
            continue
        d = emp.get((r, tipo))
        if d is None:
            d = emp[(r, tipo)] = {"nombre": nombre.strip(), "moneda": moneda.strip().upper(), "filas": []}
        d["filas"].append((estado_std(estado), norm(cuenta), v))
    # Consolidado si existe; si no, individual.
    salida = {}
    for (r, tipo), d in emp.items():
        if tipo == "C" or r not in salida:
            salida[r] = d
    return salida


# ------------------------------------------------------------------ cifras
def buscar(filas, est, incluir, excluir=()):
    inc = [norm(x) for x in incluir]
    exc = [norm(x) for x in excluir]
    sub = [(c, v) for e, c, v in filas if e == est]
    if len(inc) == 1:
        ex = [v for c, v in sub if c == inc[0]]
        if ex and len(set(ex)) == 1:
            return ex[0]
    cand = [v for c, v in sub if all(t in c for t in inc) and not any(t in c for t in exc)]
    if len(set(cand)) == 1:
        return cand[0]
    return None


def cifras(filas):
    b = lambda *a, **k: buscar(filas, *a, **k)
    c = {
        "actCorr": b("ESF", ["activos corrientes totales"]),
        "activos": b("ESF", ["total de activos"], ["no corrientes"]),
        "pasCorr": b("ESF", ["pasivos corrientes totales"]),
        "pasivos": b("ESF", ["total de pasivos"], ["no corrientes"]),
        "patrimonio": b("ESF", ["patrimonio total"]),
        "patCtrl": b("ESF", ["patrimonio atribuible a los propietarios de la controladora"]),
        "caja": b("ESF", ["efectivo y equivalentes al efectivo"]),
        "dfC": b("ESF", ["otros pasivos financieros corrientes"]),
        "dfNC": b("ESF", ["otros pasivos financieros no corrientes"]),
        "ing": b("ER", ["ingresos de actividades ordinarias"]),
        "costo": b("ER", ["costo de ventas"]),
        "bruta": b("ER", ["ganancia bruta"]),
        "antesImp": b("ER", ["ganancia (perdida), antes de impuestos"]),
        "utilTot": b("ER", ["ganancia (perdida)"]),
        "util": b("ER", ["ganancia (perdida), atribuible a los propietarios de la controladora"]),
        "gFin": b("ER", ["costos financieros"]),
        "iFin": b("ER", ["ingresos financieros"]),
        "ebitOp": b("ER", ["ganancias (perdidas) de actividades operacionales"]),
        "da": b("ER", ["gasto por depreciacion y amortizacion"]) or b("EFE", ["ajustes por gastos de depreciacion y amortizacion"]),
        "cfo": b("EFE", ["flujos de efectivo netos", "actividades de operacion"]),
        "capex": b("EFE", ["compras de propiedades, planta y equipo"]),
        "div": b("EFE", ["dividendos pagados"], ["recibidos"]),
    }
    if c["util"] is None:
        c["util"] = c["utilTot"]
    if c["patCtrl"] is None:
        c["patCtrl"] = c["patrimonio"]
    if c["bruta"] is None and c["ing"] is not None and c["costo"] is not None:
        c["bruta"] = c["ing"] - abs(c["costo"])
    c["ebitAprox"] = False
    if c["ebitOp"] is not None:
        c["ebit"] = c["ebitOp"]
    elif c["antesImp"] is not None:
        # Sin resultado operacional informado: antes de impuestos + costos financieros − ingresos financieros.
        c["ebit"] = c["antesImp"] + abs(c["gFin"] or 0) - abs(c["iFin"] or 0)
        c["ebitAprox"] = True
    else:
        c["ebit"] = None
    c["ebitda"] = c["ebit"] + abs(c["da"]) if c["ebit"] is not None and c["da"] is not None else None
    c["deuda"] = (abs(c["dfC"] or 0) + abs(c["dfNC"] or 0)) if (c["dfC"] is not None or c["dfNC"] is not None) else 0.0
    for k in ("gFin", "capex", "div", "costo"):
        if c[k] is not None:
            c[k] = abs(c[k])
    for k in ("capex", "div"):
        if c[k] is None:
            c[k] = 0.0
    return c


def mm(v):
    if v is None:
        return None
    x = v / 1e6
    return round(x, 1) if abs(x) < 1e5 else round(x)


FLUJOS = ("ing", "bruta", "ebit", "ebitda", "util", "gFin", "cfo", "capex", "div")
BAL = ("caja", "deuda", "activos", "pasivos", "patrimonio", "patCtrl", "actCorr", "pasCorr")


def etq(periodo):
    q = int(periodo[4:6]) // 3
    return f"{q}T{periodo[2:4]}"


def corto(nombre):
    t = re.sub(r"\b(S\.?A\.?A?|SOCIEDAD ANONIMA|Y FILIALES|S\.?P\.?A\.?)\b\.?", "", nombre.upper())
    t = re.sub(r"[^A-Z0-9ÁÉÍÓÚÑ\- ]", " ", t)
    pal = [p for p in t.split() if p]
    if not pal:
        return nombre[:14]
    dos = " ".join(pal[:2])
    return dos if len(dos) <= 14 else pal[0][:14]


def armar(rut, por_periodo, periodos):
    """por_periodo: {periodo: {'nombre','moneda','c': cifras}} de una empresa."""
    ps = sorted(por_periodo)
    ult = ps[-1]
    info = por_periodo[ult]
    if not info["c"].get("ing") or not info["c"].get("activos"):
        return None
    anual = []
    for p in ps:
        if p.endswith("12"):
            c = por_periodo[p]["c"]
            if c.get("ing") is None or c.get("activos") is None:
                continue
            o = {"p": p[:4]}
            for k in FLUJOS + BAL:
                o[k] = mm(c.get(k))
            o["recompra"] = 0
            anual.append(o)
    anual = anual[-ANIOS:]
    if not anual:
        return None
    # Trimestres sueltos (la CMF publica el resultado acumulado del año).
    trim = []
    for p in ps:
        y, m = p[:4], p[4:6]
        if int(y) < int(ult[:4]) - (ANIOS_TRIM - 1):
            continue
        c = por_periodo[p]["c"]
        prev = por_periodo.get(f"{y}{int(m) - 3:02d}") if m != "03" else None
        if m != "03" and prev is None:
            continue
        o = {"p": etq(p)}
        ok = True
        for k in ("ing", "bruta", "ebit", "ebitda", "util"):
            a = c.get(k)
            b0 = prev["c"].get(k) if prev else 0
            if a is None or (prev and b0 is None):
                if k in ("ing", "util"):
                    ok = False
                o[k] = None
            else:
                o[k] = mm(a - (b0 or 0))
        if ok:
            trim.append({k: v for k, v in o.items() if v is not None or k in ("bruta", "ebit")})
    ytd = None
    if not ult.endswith("12"):
        ant = f"{int(ult[:4]) - 1}{ult[4:6]}"
        if ant in por_periodo:
            meses = int(ult[4:6])
            ytd = {"p": f"{meses}M{ult[2:4]}", "pAnt": f"{meses}M{ant[2:4]}",
                   "act": {k: mm(info["c"].get(k)) for k in FLUJOS},
                   "ant": {k: mm(por_periodo[ant]["c"].get(k)) for k in FLUJOS}}
            ytd["act"]["recompra"] = 0
            ytd["ant"]["recompra"] = 0
            if ytd["act"]["ing"] is None or ytd["ant"]["ing"] is None:
                ytd = None
    fin = {"03": "03-31", "06": "06-30", "09": "09-30", "12": "12-31"}[ult[4:6]]
    bal = {"fecha": f"{ult[:4]}-{fin}"}
    for k in BAL:
        bal[k] = mm(info["c"].get(k))
    mon = info["moneda"]
    notas = {}
    if info["c"].get("ebitAprox"):
        notas["ebit"] = "No informa resultado operacional: se usa utilidad antes de impuestos + costos financieros − ingresos financieros."
    if anual[-1].get("bruta") is None:
        notas["bruta"] = "Presenta sus resultados por naturaleza: no informa margen bruto."
    notas["deuda"] = "Deuda financiera = otros pasivos financieros corrientes y no corrientes (CMF)."
    if anual[-1].get("ebitda") is not None:
        notas["ebitda"] = "EBITDA = resultado operacional + depreciación y amortización (cálculo propio; puede diferir del que publica la empresa)."
    return {
        "nombre": info["nombre"].title(),
        "corto": corto(info["nombre"]),
        "rut": rut,
        "tipo": "empresa",
        "moneda": "US$" if mon.startswith("USD") or mon == "US$" else ("€" if mon.startswith("EUR") else "$"),
        "unidad": "MM",
        "ultimo": etq(ult),
        "auto": 1,
        "anual": anual,
        "trim": trim,
        "ytd": ytd,
        "bal": bal,
        "notas": notas,
        "fuentes": [["CMF · estadísticas IFRS", FUENTE]],
        "contraste": "Cálculo automático con los EEFF publicados en la CMF (misma lógica del programa de descarga). Sin revisión manual: confirmar cifras clave antes de invertir.",
    }


def trimestres(hasta, n):
    y, m = hasta.year, hasta.month
    out = []
    q = (m - 1) // 3  # trimestres cerrados del año actual
    while len(out) < n:
        if q == 0:
            y -= 1
            q = 4
        out.append(f"{y}{q * 3:02d}")
        q -= 1
    return out


def main():
    hoy = dt.date.today()
    cand = trimestres(hoy, 3)  # el último cerrado puede no estar publicado todavía
    textos = {}
    ultimo = None
    for p in cand:
        print(f"Probando {p}...")
        t = descargar(p, reciente=True)
        if t.count("\n") > 1000:
            textos[p] = t
            ultimo = p
            break
        print("  aún sin publicar")
    if not ultimo:
        print("No se pudo leer la CMF.")
        sys.exit(1)
    y = int(ultimo[:4])
    periodos = set(f"{a}12" for a in range(y - ANIOS, y))
    for a in range(y - ANIOS_TRIM + 1, y + 1):
        for m in ("03", "06", "09", "12"):
            p = f"{a}{m}"
            if p <= ultimo:
                periodos.add(p)
    # El trimestre anterior al último también puede estar recién publicado por empresas atrasadas.
    recientes = set(trimestres(hoy, 3))
    datos = {}
    for p in sorted(periodos):
        print(f"Descargando {p}...")
        t = textos.get(p) or descargar(p, reciente=p in recientes)
        emp = parsear(t, p)
        print(f"  {len(emp)} empresas")
        import os
        for dr in os.environ.get("CMF_DEBUG", "").split():
            if dr in emp:
                for e, cta, v in emp[dr]["filas"]:
                    if any(w in cta for w in ("depreci", "amortiz", "ingresos de actividades", "ebitda")):
                        print(f"DBG {dr} {p} {e} | {cta} | {v}")
        for r, d in emp.items():
            datos.setdefault(r, {})[p] = {"nombre": d["nombre"], "moneda": d["moneda"], "c": cifras(d["filas"])}
        del t
    (SALIDA / "e").mkdir(parents=True, exist_ok=True)
    indice, vistos = [], set()
    for r, pp in datos.items():
        try:
            o = armar(r, pp, periodos)
        except Exception as exc:  # una empresa con datos raros no detiene el resto
            print(f"  {r}: {exc}")
            o = None
        if not o:
            continue
        nuevo = json.dumps(o, ensure_ascii=False, separators=(",", ":"))
        f = SALIDA / "e" / f"{r}.json"
        if not f.exists() or f.read_text(encoding="utf-8") != nuevo:
            f.write_text(nuevo, encoding="utf-8")
        indice.append({"r": r, "n": o["nombre"], "u": o["ultimo"]})
        vistos.add(f.name)
    for f in (SALIDA / "e").glob("*.json"):
        if f.name not in vistos:
            f.unlink()
    indice.sort(key=lambda x: x["n"])
    ind = {"fuente": FUENTE, "ultimo": etq(ultimo), "empresas": indice}
    ant = SALIDA / "indice.json"
    previo = json.loads(ant.read_text(encoding="utf-8")) if ant.exists() else {}
    if previo.get("empresas") != indice or previo.get("ultimo") != ind["ultimo"]:
        ind["actualizado"] = hoy.isoformat()
        ant.write_text(json.dumps(ind, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Listo: {len(indice)} empresas, último trimestre {etq(ultimo)}")


if __name__ == "__main__":
    main()

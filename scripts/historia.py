# -*- coding: utf-8 -*-
"""
Historia para las tarjetas de la pestaña EEFF: "Utilidad por acción" (trimestral) y
"Precio / Valor libro" (semanal), de las 5 acciones de la cartera.

Entradas:
  - Yahoo Finance (cierre semanal, sin ajustar) desde 2021 + dólar observado (mindicador.cl / Banco Central; CLP=X solo de respaldo).
  - Archivos IFRS trimestrales de la CMF (mismas funciones de scripts/cmf_eeff.py).
  - Banco de Chile no está en la CMF: sus cifras salen de eeff.json (empresas.CHILE).
Salida: historia.json en la raíz del repo.
"""

import bisect
import datetime as dt
import json
import statistics
import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cmf_eeff as cmf  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
SALIDA = RAIZ / "historia.json"
UA = {"User-Agent": "Mozilla/5.0 (historia-cartera)"}
DESDE = dt.datetime(2021, 1, 1, tzinfo=dt.timezone.utc)
PRIMER_PERIODO = "202103"

SIMBOLOS = {"ANDINA-B": "ANDINA-B.SN", "CHILE": "CHILE.SN", "LTM": "LTM.SN",
            "COLBUN": "COLBUN.SN", "SCHWAGER": "SCHWAGER.SN"}
RUTS = {"ANDINA-B": "91144000", "LTM": "89862200", "COLBUN": "96505760", "SCHWAGER": "96766600"}
# Andina: serie A y serie B (la B recibe 10% más). Banco de Chile: acciones fijas.
ANDINA_A, ANDINA_B = 473_289_301, 473_281_303
CHILE_ACC = 101_017_081_114
SCHWAGER_ACC = 26_480_000_000  # tras la fusión de 2026
SCHWAGER_VL_DESDE = "2026-06-30"
SCHWAGER_UPA_DESDE = "2024-01-01"
FUENTE_USD_OK = "dólar observado (mindicador.cl / Banco Central)"
FUENTE_USD_RESP = "CLP=X de Yahoo Finance (respaldo: mindicador.cl no respondió)"
NOTA_SCHWAGER = ("Schwager cambió su número de acciones con la fusión de 2026; su historia anterior no permite calcular "
                 "el valor libro por acción con rigor, por eso parte en jun-26. Utilidad por acción: la que informa Schwager.")
# Desde cuándo sirve la serie de cada empresa (LATAM: patrimonio negativo o casi cero antes de 2024).
DESDE_EMP = {"LTM": "2024-01-01", "COLBUN": "2022-01-01"}


# ------------------------------------------------------------------ fechas
def fin_periodo(p):
    """'202309' -> '2023-09-30'."""
    y, m = int(p[:4]), int(p[4:6])
    d = {3: 31, 6: 30, 9: 30, 12: 31}[m]
    return f"{y}-{m:02d}-{d:02d}"


def etiqueta(p):
    return f"{int(p[4:6]) // 3}T{p[2:4]}"


def periodo_de_etq(e):
    """'3T26' -> '202609'."""
    return f"20{e[2:4]}{int(e[0]) * 3:02d}"


def lista_periodos(ultimo):
    out, y, m = [], int(PRIMER_PERIODO[:4]), int(PRIMER_PERIODO[4:])
    while f"{y}{m:02d}" <= ultimo:
        out.append(f"{y}{m:02d}")
        m += 3
        if m > 12:
            m, y = 3, y + 1
    return out


# ------------------------------------------------------------------ Yahoo
def semanal(sym):
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{requests.utils.quote(sym)}"
           f"?period1={int(DESDE.timestamp())}&period2={int(time.time())}&interval=1wk")
    ultimo_err = None
    for i in range(1, 4):
        try:
            r = requests.get(url, headers=UA, timeout=30)
            r.raise_for_status()
            res = r.json()["chart"]["result"][0]
            ts = res.get("timestamp") or []
            cl = res["indicators"]["quote"][0].get("close") or []
            tz = dt.timezone(dt.timedelta(hours=-3))
            out = []
            for t, c in zip(ts, cl):
                if c is None:
                    continue
                out.append([dt.datetime.fromtimestamp(t, tz).strftime("%Y-%m-%d"), round(float(c), 4)])
            return out
        except Exception as exc:  # noqa: BLE001
            ultimo_err = exc
            time.sleep(3 * i)
    raise RuntimeError(f"{sym}: {ultimo_err}")


def previo(serie, fecha):
    """Valor de la serie [(fecha, v)] en la última fecha <= fecha (o None)."""
    fs = [f for f, _ in serie]
    i = bisect.bisect_right(fs, fecha) - 1
    return serie[i][1] if i >= 0 else None


# ------------------------------------------------------------------ dólar observado
def dolar_observado(fechas):
    """Dólar observado oficial (mindicador.cl) muestreado en `fechas` (último valor conocido <= fecha).
    Devuelve (serie [[fecha, valor]], fuente). Si mindicador falla, usa CLP=X de Yahoo como respaldo."""
    diaria = {}
    try:
        for anio in range(DESDE.year, dt.date.today().year + 1):
            r = requests.get(f"https://mindicador.cl/api/dolar/{anio}", headers=UA, timeout=30)
            r.raise_for_status()
            for x in r.json().get("serie", []):
                v = x.get("valor")
                if v and v > 0:
                    diaria[str(x["fecha"])[:10]] = float(v)
        if not diaria:
            raise RuntimeError("serie vacía")
        ordenada = sorted(diaria.items())
        out = []
        for f in fechas:
            v = previo(ordenada, f)
            if v:
                out.append([f, round(v, 4)])
        if not out:
            raise RuntimeError("sin valores en las fechas de precio")
        print(f"Dólar: dólar observado (mindicador.cl), {len(diaria)} días, {len(out)} puntos semanales")
        return out, FUENTE_USD_OK
    except Exception as exc:  # noqa: BLE001
        print(f"Dólar: mindicador.cl falló ({exc}); respaldo CLP=X de Yahoo (puede traer saltos falsos)")
        return semanal("CLP=X"), FUENTE_USD_RESP


# ------------------------------------------------------------------ CMF
def candidatos_eps(filas):
    """Filas del estado de resultados con 'por acción básica' (en cualquiera de sus dos órdenes)."""
    out = []
    for e, c, v in filas:
        if e != "ER" or "accion" not in c or "basica" not in c or "diluida" in c:
            continue
        if "por accion basica" in c or "basica por accion" in c:
            out.append((c, v))
    return out


def elegir_eps(cands):
    """Prefiere la ganancia por acción básica total (no 'operaciones continuadas'/'discontinuadas')."""
    if not cands:
        return None
    total = [x for x in cands if "continuada" not in x[0] and "discontinuada" not in x[0]]
    pool = total or cands
    exactos = [x for x in pool if x[0] in ("ganancia (perdida) por accion basica", "ganancia (perdida) basica por accion",
                                           "ganancias (perdidas) por accion basica", "ganancia (perdida) por accion basica")]
    pool = exactos or pool
    return min(pool, key=lambda x: len(x[0]))[1]


def extraer(filas):
    """patCtrl, util YTD (atribuible a controladora) y EPS básico YTD de un período."""
    c = cmf.cifras(filas)
    cands = candidatos_eps(filas)
    return {"pat": c.get("patCtrl"), "util": c.get("util"), "eps": elegir_eps(cands), "cands": cands}


def acciones_implicitas(per):
    """{periodo: acciones} con util_YTD / eps_YTD; mediana por año para suavizar el redondeo del EPS."""
    por_anio = {}
    for p, d in per.items():
        u, e = d.get("util"), d.get("eps")
        if u and e and abs(e) > 0 and u / e > 0:
            por_anio.setdefault(p[:4], []).append(u / e)
    med = {a: statistics.median(v) for a, v in por_anio.items()}
    out, ult = {}, None
    for p in sorted(per):
        a = p[:4]
        if a in med:
            ult = med[a]
        out[p] = ult  # sin dato del año: arrastra el anterior (None si aún no hay ninguno)
    return out, med


def util_trimestral(per, p):
    """Utilidad del trimestre = YTD − YTD anterior del mismo año (T1 = YTD)."""
    u = (per.get(p) or {}).get("util")
    if u is None:
        return None
    if p[4:] == "03":
        return u
    prev = f"{p[:4]}{int(p[4:]) - 3:02d}"
    up = (per.get(prev) or {}).get("util")
    return None if up is None else u - up


# ------------------------------------------------------------------ construcción por empresa
def pvl_semanal(px, vl, usd, usd_rep, desde):
    """Serie [fecha, precio/valor libro]; vl es escalón por fecha de cierre; si reporta en US$ se convierte el precio."""
    out = []
    if not vl:
        return out
    for f, p in px:
        if f < desde:
            continue
        v = previo(vl, f)
        if not v or v <= 0:
            continue
        precio = p
        if usd_rep:
            d = previo(usd, f)
            if not d:
                continue
            precio = p / d
        out.append([f, round(precio / v, 3)])
    return out


def redondea(x):
    return float(f"{x:.6g}")


def armar_empresa(tk, moneda, px, usd, filas_vl, filas_upa, acciones, notas):
    """filas_vl: [(fecha_fin, vl)]; filas_upa: [(etq, eps, fecha_fin)] (en moneda de reporte)."""
    desde = DESDE_EMP.get(tk, "2021-01-01")
    vl = [[f, redondea(v)] for f, v in sorted(filas_vl) if f >= desde]
    upa = [[e, redondea(v), f] for e, v, f in sorted(filas_upa, key=lambda x: x[2]) if f >= desde]
    pvl = pvl_semanal(px, vl, usd, moneda == "US$", desde)
    return {"moneda": moneda, "acciones": acciones, "px": px, "vl": vl, "upa": upa, "pvl": pvl, "notas": notas}


def eeff_trim(tk):
    """{periodo 'YYYYMM': util en unidades} de los trimestres curados en eeff.json (MM -> unidades)."""
    try:
        ee = json.loads((RAIZ / "eeff.json").read_text(encoding="utf-8"))["empresas"][tk]
    except Exception:  # noqa: BLE001
        return {}
    return {periodo_de_etq(t["p"]): t["util"] * 1e6 for t in ee.get("trim", []) if t.get("util") is not None}


def eps_trimestral(per, p):
    e = (per.get(p) or {}).get("eps")
    if e is None:
        return None
    if p[4:] == "03":
        return e
    ep = (per.get(f"{p[:4]}{int(p[4:]) - 3:02d}") or {}).get("eps")
    return None if ep is None else e - ep


def empresa_cmf(tk, per, px, usd, notas):
    mon = "US$" if (per[max(per)].get("moneda", "$").startswith("USD") or per[max(per)].get("moneda") == "US$") else "$"
    imp, med = acciones_implicitas(per)
    for a, v in sorted(med.items()):
        print(f"  {tk} acciones implícitas {a}: {v:,.0f}")
    for p in sorted(per):
        d = per[p]
        print(f"  {tk} {p}: patCtrl={d.get('pat')} utilYTD={d.get('util')} epsYTD={d.get('eps')} candidatos={d.get('cands')}")
    vl, upa, acc_out = [], [], []
    curado = eeff_trim(tk)
    for p in sorted(per):
        d = per[p]
        if tk == "SCHWAGER":
            if fin_periodo(p) >= SCHWAGER_VL_DESDE and d.get("pat") is not None and d["pat"] > 0:
                vl.append((fin_periodo(p), d["pat"] / SCHWAGER_ACC))
            e = eps_trimestral(per, p)
            if e is not None and fin_periodo(p) >= SCHWAGER_UPA_DESDE:
                upa.append((etiqueta(p), e, fin_periodo(p)))
            continue
        if tk == "ANDINA-B":
            f = 1.1 / (ANDINA_A + 1.1 * ANDINA_B)  # por acción Serie B
        else:
            n = imp.get(p)
            if not n:
                continue
            f = 1.0 / n
            acc_out.append([fin_periodo(p), round(n)])
        if d.get("pat") is not None and d["pat"] > 0:
            vl.append((fin_periodo(p), d["pat"] * f))
        q = curado.get(p)  # utilidad curada de eeff.json; la diferencia CMF solo para trimestres más antiguos
        if q is None:
            q = util_trimestral(per, p)
        if q is not None:
            upa.append((etiqueta(p), q * f, fin_periodo(p)))
    if tk == "LTM":
        notas.append("Desde 2024: hasta 2022 el patrimonio era negativo y en 2023 casi cero, lo que deforma el múltiplo.")
    if tk == "COLBUN":
        notas.append("Desde 2022: en oct-21 pagó un dividendo extraordinario muy grande que deforma el múltiplo de ese año.")
    if tk == "SCHWAGER":
        acciones = SCHWAGER_ACC
        notas.append(NOTA_SCHWAGER)
    elif tk == "ANDINA-B":
        acciones = {"A": ANDINA_A, "B": ANDINA_B}
    else:
        acciones = [a for a in acc_out if a[0] >= DESDE_EMP.get(tk, "2021-01-01")]
    if not vl and not upa:
        return None
    return armar_empresa(tk, mon, px, usd, vl, upa, acciones, notas)


def empresa_chile(px, usd, notas):
    ee = json.loads((RAIZ / "eeff.json").read_text(encoding="utf-8"))["empresas"]["CHILE"]
    f = 1e6 / CHILE_ACC
    vl, upa = {}, []
    for a in ee.get("anual", []):
        if a.get("pat") is not None:
            vl[f"{a['p']}-12-31"] = a["pat"] * f
    for t in ee.get("trim", []):
        p = periodo_de_etq(t["p"])
        fecha = fin_periodo(p)
        if t.get("pat") is not None:
            vl[fecha] = t["pat"] * f
        if t.get("util") is not None:
            upa.append((t["p"], t["util"] * f, fecha))
    notas.append("Banco de Chile: cifras de sus estados financieros (no están en la base de la CMF).")
    return armar_empresa("CHILE", "$", px, usd, list(vl.items()), upa, CHILE_ACC, notas)


def notas_base(tk, mon, desde_txt):
    n = [f"Fuente: {'estados financieros del Banco de Chile' if tk == 'CHILE' else 'estados financieros en la CMF'}; precios Yahoo Finance.",
         "Valor libro = patrimonio de los dueños ÷ acciones.", f"Desde {desde_txt}."]
    if tk == "ANDINA-B":
        n.append("Por acción Serie B (recibe 10% más que la A).")
    if mon == "US$":
        n.append("Utilidad convertida a pesos con el dólar observado (mindicador.cl / Banco Central) al cierre de cada trimestre.")
    return n


# ------------------------------------------------------------------ principal
def detectar_ultimo():
    hoy = dt.date.today()
    textos = {}
    for p in cmf.trimestres(hoy, 3):
        print(f"Probando {p}...")
        t = cmf.descargar(p, reciente=True)
        if t.count("\n") > 1000:
            textos[p] = t
            return p, textos
        print("  aún sin publicar")
    return None, textos


def main():
    ultimo, textos = detectar_ultimo()
    if not ultimo:
        print("No se pudo leer la CMF.")
        sys.exit(1)
    recientes = set(cmf.trimestres(dt.date.today(), 3))
    datos = {tk: {} for tk in RUTS}
    for p in lista_periodos(ultimo):
        t = textos.get(p) or cmf.descargar(p, reciente=p in recientes)
        emp = cmf.parsear(t, p)
        del t
        print(f"{p}: {len(emp)} empresas")
        for tk, rut in RUTS.items():
            d = emp.get(rut)
            if d:
                x = extraer(d["filas"])
                x["moneda"] = d["moneda"]
                datos[tk][p] = x
            else:
                print(f"  {tk} sin datos en {p}")
        del emp
    pxs = {}
    for tk, sym in SIMBOLOS.items():
        try:
            pxs[tk] = semanal(sym)
        except Exception as exc:  # noqa: BLE001
            print(f"{tk}: {exc}")
    fechas = sorted({f for serie in pxs.values() for f, _ in serie})
    usd, fuente_usd = dolar_observado(fechas)
    out = {"actualizado": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
           "fuentes": {"precios": "Yahoo Finance (cierre semanal, sin ajustar)",
                       "eeff": "CMF Chile, estadísticas IFRS; Banco de Chile: eeff.json",
                       "usd": fuente_usd,
                       "acciones": "Andina 20-F / koandina.com; Banco de Chile junta 2026 / CMF; resto: UPA publicada en la CMF"},
           "usd": usd, "empresas": {}}
    for tk, sym in SIMBOLOS.items():
        try:
            px = pxs.get(tk)
            if not px:
                raise RuntimeError("sin precios")
            notas = []
            if tk == "CHILE":
                e = empresa_chile(px, usd, notas)
            elif datos.get(tk):
                e = empresa_cmf(tk, datos[tk], px, usd, notas)
            else:
                e = None
            if not e:
                print(f"{tk}: sin datos suficientes, se omite")
                continue
            desde_txt = DESDE_EMP.get(tk, "2021")[:4] if tk != "SCHWAGER" else "jun-26"
            e["notas"] = notas_base(tk, e["moneda"], desde_txt) + notas
            out["empresas"][tk] = e
            print(f"{tk}: {len(e['px'])} semanas, {len(e['vl'])} valores libro, {len(e['upa'])} trimestres, {len(e['pvl'])} puntos P/VL")
        except Exception as exc:  # noqa: BLE001
            print(f"{tk}: {exc}")
    if not out["empresas"]:
        print("Nada que guardar.")
        sys.exit(1)
    SALIDA.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Listo: {len(out['empresas'])} empresas")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Genera semanal.json con las cifras de las tarjetas "Acciones" y "La semana en números" del
Resumen semanal. Datos: Yahoo Finance (gráfico diario). Solo biblioteca estándar.

La lógica de cálculo está en funciones puras (sin red) para poder probarla offline:
  python scripts/semanal.py --test
"""
import json, sys, time, urllib.request, urllib.parse
from datetime import datetime, timezone, timedelta, date
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
UA = {"User-Agent": "Mozilla/5.0 (precios-cartera)"}

UNIVERSO = ("AGUAS-A ANDINA-B BCI BSANTANDER CAP CCU CENCOMALL CENCOSUD CHILE CMPC COLBUN CONCHATORO COPEC ECL "
            "ENELAM ENELCHILE ENTEL FALABELLA IAM ILC ITAUCL LTM MALLPLAZA PARAUCO QUINENCO RIPLEY SMU SONDA "
            "SQM-B VAPORES SALFACORP").split()

# (nombre, símbolo Yahoo, tipo): "pct" normal, "cripto" (cierre UTC del domingo), "bono" (tasa, variación en pb)
NUMEROS = [
    ("S&P 500", "^GSPC", "pct"), ("Nasdaq 100", "^NDX", "pct"), ("Dow Jones", "^DJI", "pct"),
    ("Russell 2000", "^RUT", "pct"), ("Semiconductores", "SMH", "pct"),
    ("Bitcoin", "BTC-USD", "cripto"), ("Ethereum", "ETH-USD", "cripto"),
    ("Dólar (DXY)", "DX-Y.NYB", "pct"), ("VIX", "^VIX", "pct"),
    ("Bono del Tesoro 10 años", "^TNX", "bono"),
]


# ---------------------------------------------------------------- funciones puras
def iso(d):
    return d.strftime("%Y-%m-%d")


def parse(f):
    return date.fromisoformat(f)


def semana_objetivo(hoy):
    """(lunes, viernes) de la última semana lun–vie completa. Entre semana se usa la anterior;
    sábado y domingo, la que acaba de terminar."""
    lun = hoy - timedelta(days=hoy.weekday())
    if hoy.weekday() <= 4:
        lun -= timedelta(days=7)
    return lun, lun + timedelta(days=4)


def mes_atras(f):
    """Misma fecha un mes calendario antes (ajustada al fin de mes si hace falta)."""
    d = parse(f)
    y, m = (d.year, d.month - 1) if d.month > 1 else (d.year - 1, 12)
    for dia in (d.day, 30, 29, 28):
        try:
            return iso(date(y, m, min(dia, d.day)))
        except ValueError:
            continue
    return iso(date(y, m, 28))


def cierre(s, f, estricto=False):
    """Último cierre de la serie {fecha: valor} en fecha <= f (o < f si estricto). None si no hay."""
    ks = [k for k in s if (k < f if estricto else k <= f)]
    return (max(ks), s[max(ks)]) if ks else (None, None)


def var_pct(a, b):
    return (a / b - 1) * 100 if a and b and a > 0 and b > 0 else None


def fila_numeros(nom, sim, tipo, s, viernes, hoy=None):
    """Cifras de una fila. s = {fecha: cierre}. viernes = 'YYYY-MM-DD'. hoy = fecha UTC de hoy (cripto)."""
    vacio = {"nom": nom, "sim": sim, "cierre": None, "semana": None, "mes": None, "anio": None,
             "vsmax": None, "unidad": "pb" if tipo == "bono" else "pct"}
    if not s:
        return vacio
    ref = viernes
    if tipo == "cripto":
        dom = iso(parse(viernes) + timedelta(days=2))
        # el domingo solo cuenta si ya terminó (UTC); si no, el domingo anterior
        ref = dom if (hoy is None or hoy > dom) else iso(parse(viernes) - timedelta(days=5))
    fe, c = cierre(s, ref)
    if c is None or parse(ref) - parse(fe) > timedelta(days=7):
        return vacio
    _, prev = cierre(s, iso(parse(ref) - timedelta(days=7)))
    tm = mes_atras(ref)
    _, m = cierre(s, tm) if min(s) <= tm else (None, None)
    _, a = cierre(s, "%d-12-31" % (parse(ref).year - 1))
    if tipo == "bono":
        ini = iso(parse(ref) - timedelta(days=364))
        cs = [v for k, v in s.items() if ini < k <= ref] if min(s) <= ini else []
        mx = max(cs) if cs else None
        pb = lambda b: (c - b) * 100 if b is not None else None
        vals = (pb(prev), pb(m), pb(a), pb(mx))
    else:
        mx = max(v for k, v in s.items() if k <= ref)
        vals = (var_pct(c, prev), var_pct(c, m), var_pct(c, a), var_pct(c, mx))
    r = lambda v, d: None if v is None else round(v, d)
    return {"nom": nom, "sim": sim, "cierre": r(c, 4), "semana": r(vals[0], 2), "mes": r(vals[1], 2),
            "anio": r(vals[2], 2), "vsmax": r(vals[3], 2), "unidad": vacio["unidad"]}


def fila_accion(tk, s, vol, lunes, viernes):
    """s = {fecha: cierre}, vol = {fecha: volumen}. Devuelve {tk, mm, pct} o None si no transó en la semana."""
    dias = [k for k in s if lunes <= k <= viernes and vol.get(k)]
    if not dias:
        return None
    mm = sum(s[k] * vol[k] for k in dias) / 1e6
    _, ini = cierre(s, iso(parse(lunes) - timedelta(days=3)))  # viernes anterior
    _, fin = cierre(s, viernes)
    return {"tk": tk, "mm": mm, "pct": var_pct(fin, ini)}


def ranking(filas):
    f = [x for x in filas if x]
    tr = sorted(f, key=lambda x: -x["mm"])[:5]
    cp = [x for x in f if x["pct"] is not None]
    mj = sorted(cp, key=lambda x: -x["pct"])[:5]
    pe = sorted(cp, key=lambda x: x["pct"])[:5]
    return {"transadas": [{"tk": x["tk"], "mm": int(round(x["mm"]))} for x in tr],
            "mejor": [{"tk": x["tk"], "pct": round(x["pct"], 2)} for x in mj],
            "peor": [{"tk": x["tk"], "pct": round(x["pct"], 2)} for x in pe], "n": len(f)}


def armar(acciones, numeros, hoy):
    """acciones: {tk: (cierres, volúmenes)}; numeros: [(nom, sim, tipo, cierres)]; hoy: date (UTC)."""
    lun, vie = semana_objetivo(hoy)
    L, V = iso(lun), iso(vie)
    filas = [fila_accion(tk, s, v, L, V) for tk, (s, v) in acciones.items()]
    return {"semana": {"desde": L, "hasta": V}, "acciones": ranking(filas),
            "numeros": {"fecha": V, "mes_desde": mes_atras(V),
                        "filas": [fila_numeros(n, sim, t, s, V, iso(hoy)) for n, sim, t, s in numeros]}}


# ---------------------------------------------------------------- red
def bajar(sym, rango):
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(sym)
           + f"?range={rango}&interval=1d")
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=40) as r:
        res = json.load(r)["chart"]["result"][0]
    tz = timezone(timedelta(seconds=int(res["meta"].get("gmtoffset") or 0)))
    q = res.get("indicators", {}).get("quote", [{}])[0]
    cl, vo = q.get("close") or [], q.get("volume") or []
    s, v = {}, {}
    for i, x in enumerate(res.get("timestamp") or []):
        if i < len(cl) and cl[i]:
            f = datetime.fromtimestamp(x, tz).strftime("%Y-%m-%d")
            s[f] = float(cl[i])
            if i < len(vo) and vo[i]:
                v[f] = float(vo[i])
    if not s:
        raise ValueError("sin datos")
    return s, v


def corregir(serie, tk):
    """Yahoo a veces repite un cierre viejo en su serie diaria (ej. 27-nov = 25-nov). precios.json
    ya trae esos cierres corregidos con el cierre oficial: se usan para los papeles que tiene."""
    try:
        px = json.loads((RAIZ / "precios.json").read_text(encoding="utf-8"))["precios"].get(tk) or {}
    except (OSError, ValueError):
        return
    for f, c in zip(px.get("t") or [], px.get("c") or []):
        if isinstance(f, str) and c and f in serie:
            serie[f] = float(c)


def main():
    hoy = datetime.now(timezone.utc).date()
    acc, num, err = {}, [], []
    for tk in UNIVERSO:
        try:
            acc[tk] = bajar(tk + ".SN", "2y")
            corregir(acc[tk][0], tk)
        except Exception as e:  # noqa: BLE001
            err.append(f"{tk}: {e}")
        time.sleep(0.5)
    for nom, sym, tipo in NUMEROS:
        try:
            num.append((nom, sym, tipo, bajar(sym, "10y")[0]))
        except Exception as e:  # noqa: BLE001
            err.append(f"{sym}: {e}")
            num.append((nom, sym, tipo, {}))
        time.sleep(0.5)
    for e in err:
        print("Aviso:", e)
    if not acc and not any(n[3] for n in num):
        print("No se obtuvo ningún dato:", *err, sep="\n", file=sys.stderr)
        return 1
    out = armar(acc, num, hoy)
    ruta = RAIZ / "semanal.json"
    if ruta.exists():
        try:
            if {k: v for k, v in json.loads(ruta.read_text(encoding="utf-8")).items() if k != "actualizado"} == out:
                print("Sin cambios.")
                return 0
        except ValueError:
            pass
    out = {"actualizado": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), **out}
    ruta.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"semanal.json escrito ({out['acciones']['n']} acciones).", *err, sep="\n")
    return 0


# ---------------------------------------------------------------- prueba offline
def _test():
    # semana objetivo
    assert semana_objetivo(date(2026, 12, 8)) == (date(2026, 11, 30), date(2026, 12, 4))
    assert semana_objetivo(date(2026, 12, 5)) == (date(2026, 11, 30), date(2026, 12, 4))   # sábado
    assert semana_objetivo(date(2026, 12, 6)) == (date(2026, 11, 30), date(2026, 12, 4))   # domingo
    assert semana_objetivo(date(2026, 12, 4)) == (date(2026, 11, 23), date(2026, 11, 27))  # viernes: semana en curso no cuenta
    assert mes_atras("2026-12-04") == "2026-11-04" and mes_atras("2026-03-31") == "2026-02-28"
    assert mes_atras("2026-01-15") == "2025-12-15"
    # serie diaria sintética (todos los días hábiles desde 2025-01-01): cierre = 100 + 0.1*n
    s, d, n = {}, date(2025, 1, 1), 0
    while d <= date(2026, 12, 11):
        if d.weekday() < 5:
            s[iso(d)] = 100 + 0.1 * n; n += 1
        d += timedelta(days=1)
    f = fila_numeros("X", "X", "pct", s, "2026-12-04")
    c = s["2026-12-04"]
    assert f["cierre"] == round(c, 4)
    assert f["semana"] == round((c / s["2026-11-27"] - 1) * 100, 2)
    assert f["mes"] == round((c / s["2026-11-04"] - 1) * 100, 2)
    assert f["anio"] == round((c / s["2025-12-31"] - 1) * 100, 2)
    assert f["vsmax"] == 0.0  # serie creciente: el cierre es el máximo
    # máximo anterior más alto: vs máx negativo
    s2 = dict(s); s2["2026-03-02"] = 500.0
    assert fila_numeros("X", "X", "pct", s2, "2026-12-04")["vsmax"] == round((c / 500 - 1) * 100, 2)
    # el dato posterior al viernes no cuenta
    s3 = dict(s); s3["2026-12-10"] = 9999.0
    assert fila_numeros("X", "X", "pct", s3, "2026-12-04")["vsmax"] == 0.0
    # viernes feriado: usa el jueves; sin historia de un mes: mes None
    s4 = {k: v for k, v in s.items() if k != "2026-12-04"}
    assert fila_numeros("X", "X", "pct", s4, "2026-12-04")["cierre"] == round(s["2026-12-03"], 4)
    assert fila_numeros("X", "X", "pct", {k: v for k, v in s.items() if k >= "2026-11-20"}, "2026-12-04")["mes"] is None
    assert fila_numeros("X", "X", "pct", {}, "2026-12-04")["cierre"] is None
    # cripto: domingo UTC (7 días corridos, incluye fines de semana)
    cr, d, n = {}, date(2025, 1, 1), 0
    while d <= date(2026, 12, 8):
        cr[iso(d)] = 1000 + n; n += 1; d += timedelta(days=1)
    k = fila_numeros("BTC", "BTC-USD", "cripto", cr, "2026-12-04", "2026-12-08")
    assert k["cierre"] == cr["2026-12-06"] and k["semana"] == round((cr["2026-12-06"] / cr["2026-11-29"] - 1) * 100, 2)
    k = fila_numeros("BTC", "BTC-USD", "cripto", cr, "2026-12-04", "2026-12-05")  # sábado: domingo aún no cierra
    assert k["cierre"] == cr["2026-11-29"] and k["semana"] == round((cr["2026-11-29"] / cr["2026-11-22"] - 1) * 100, 2)
    # bono: tasa en %, variación en pb; vs máx 52 semanas
    b = {k: 4.0 for k in s}
    b["2026-12-04"] = 4.5; b["2026-11-27"] = 4.4; b["2026-11-04"] = 4.0; b["2025-12-31"] = 4.1; b["2026-06-01"] = 5.0
    b["2025-12-01"] = 9.0  # fuera de las 52 semanas: no cuenta
    fb = fila_numeros("T", "^TNX", "bono", b, "2026-12-04")
    assert fb["unidad"] == "pb" and fb["cierre"] == 4.5
    assert (fb["semana"], fb["mes"], fb["anio"], fb["vsmax"]) == (10.0, 50.0, 40.0, -50.0), fb
    # acciones: monto semanal y ranking
    ac = {}
    for i, tk in enumerate("ABCDEFGH"):
        cs = {"2026-11-27": 100.0, "2026-11-30": 100.0, "2026-12-01": 100.0, "2026-12-02": 100.0,
              "2026-12-03": 100.0, "2026-12-04": 100.0 + (i - 3) * 2.5}
        ac[tk] = (cs, {k: 1e5 * (i + 1) for k in cs if k >= "2026-11-30"})
    ac["Z"] = ({"2026-11-27": 10.0, "2026-12-04": 11.0}, {})  # sin volumen: se omite
    out = armar(ac, [("S&P", "^GSPC", "pct", s)], date(2026, 12, 8))
    r = out["acciones"]
    assert r["n"] == 8 and [x["tk"] for x in r["transadas"]] == list("HGFED")
    assert r["transadas"][0]["mm"] == round((4 * 100 + 110) * 8e5 / 1e6)  # 408
    assert [x["tk"] for x in r["mejor"]] == list("HGFED") and r["mejor"][0]["pct"] == 10.0
    assert [x["tk"] for x in r["peor"]] == list("ABCDE") and r["peor"][0]["pct"] == -7.5
    assert out["semana"] == {"desde": "2026-11-30", "hasta": "2026-12-04"} and out["numeros"]["mes_desde"] == "2026-11-04"
    json.dumps(out)
    print("OK: pruebas offline")
    return 0


if __name__ == "__main__":
    sys.exit(_test() if "--test" in sys.argv else main())

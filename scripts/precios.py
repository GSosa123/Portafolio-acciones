#!/usr/bin/env python3
"""Baja precios de cierre/último de acciones chilenas desde Yahoo Finance (sufijo .SN)
y los escribe en precios.json para que index.html los lea.

Tickers: los de MAESTRO en index.html + los que agregues en tickers.txt (uno por línea).
Solo usa la biblioteca estándar.
"""
import json, re, sys, time, urllib.request, urllib.parse
from datetime import datetime, timezone, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
UA = {"User-Agent": "Mozilla/5.0 (precios-cartera)"}
# Historia desde antes de la primera compra (06/10/2025) para comparar contra el IPSA desde el inicio real.
DESDE = datetime(2025, 9, 1, tzinfo=timezone.utc)
SIMBOLOS = {}


def tickers():
    html = (RAIZ / "index.html").read_text(encoding="utf-8")
    bloque = html.split("posiciones: [", 1)[1].split("]", 1)[0]  # solo las posiciones de MAESTRO
    tk = re.findall(r"\{\s*ticker:\s*'([A-Z0-9.\-]+)'", bloque)
    extra = RAIZ / "tickers.txt"
    if extra.exists():
        for l in extra.read_text(encoding="utf-8").splitlines():
            l = l.split("#")[0].strip().upper()
            if l:
                tk.append(l)
    return sorted(set(tk)) + ["^IPSA"]  # IPSA como referencia


def cotizar(tk):
    sym = {"ECH_": "ECH", "CLP_": "CLP=X"}.get(tk) or (tk if tk.startswith("^") else tk + ".SN")
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           + urllib.parse.quote(sym) + f"?period1={int(DESDE.timestamp())}&period2={int(time.time())}&interval=1d")
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
        d = json.load(r)
    res = d["chart"]["result"][0]
    m = res["meta"]
    precio = m.get("regularMarketPrice")
    if not precio:
        raise ValueError("sin precio")
    lows = [x for x in (res.get("indicators", {}).get("quote", [{}])[0].get("low") or []) if x]
    min52 = m.get("fiftyTwoWeekLow") or (min(lows) if lows else 0)
    ts = m.get("regularMarketTime") or int(time.time())
    fecha = datetime.fromtimestamp(ts, timezone(timedelta(hours=-3))).strftime("%Y-%m-%d")
    closes = [x for x in (res.get("indicators", {}).get("quote", [{}])[0].get("close") or []) if x]
    hoy_bar = res.get("timestamp") and datetime.fromtimestamp(res["timestamp"][-1], timezone(timedelta(hours=-3))).strftime("%Y-%m-%d") == fecha
    ant = closes[-2] if hoy_bar and len(closes) > 1 else (closes[-1] if closes else 0)
    r2 = lambda v: round(float(v or 0), 4)
    out = {"precio": r2(precio), "min52": r2(min52), "fecha": fecha, "ts": int(ts),
           "ant": r2(ant), "max": r2(m.get("regularMarketDayHigh")), "min": r2(m.get("regularMarketDayLow")),
           "vol": int(m.get("regularMarketVolume") or 0), **historia(res, fecha, precio)}
    if not tk.startswith("^"):
        try:
            intradia(sym, out)
        except Exception as e:  # noqa: BLE001
            print(f"{tk}: intradía no disponible ({e})", file=sys.stderr)
    return out


def intradia(sym, out):
    """Precio del día (5 min) y cierre anterior oficial. La serie diaria de Yahoo a veces repite
    un cierre viejo (ej. 27-nov = 25-nov); el cierre anterior del intradía sí viene bien.
    Corrige ese cierre en la historia y guarda la curva del día en "i" para el gráfico."""
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(sym)
           + "?range=1d&interval=5m")
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
        res = json.load(r)["chart"]["result"][0]
    m = res["meta"]
    p, ts = m.get("regularMarketPrice"), m.get("regularMarketTime")
    if p and ts and ts >= out["ts"]:
        out["precio"], out["ts"] = round(float(p), 4), int(ts)
        out["fecha"] = datetime.fromtimestamp(ts, timezone(timedelta(hours=-3))).strftime("%Y-%m-%d")
        for k, mk in (("max", "regularMarketDayHigh"), ("min", "regularMarketDayLow")):
            if m.get(mk):
                out[k] = round(float(m[mk]), 4)
        if m.get("regularMarketVolume"):
            out["vol"] = int(m["regularMarketVolume"])
    ant = m.get("previousClose") or m.get("chartPreviousClose")
    t, c = out["t"], out["c"]
    if t and t[-1] < out["fecha"]:
        t.append(out["fecha"]); c.append(out["precio"])
    elif t and t[-1] == out["fecha"]:
        c[-1] = out["precio"]
    hoy = datetime.now(timezone(timedelta(hours=-3))).strftime("%Y-%m-%d")
    # Solo si el papel ya transó hoy: si no, el "cierre anterior" de Yahoo es el mismo último precio.
    if ant and len(t) > 1 and t[-1] == out["fecha"] == hoy:
        out["ant"] = round(float(ant), 4)
        c[-2] = out["ant"]  # cierre anterior oficial (corrige días repetidos por Yahoo)
    dia = datetime.fromtimestamp(ts or time.time(), timezone(timedelta(hours=-3))).strftime("%Y-%m-%d")
    cl = (res.get("indicators", {}).get("quote", [{}])[0].get("close") or [])
    tsi = res.get("timestamp") or []
    out["i"] = [round(float(v), 4) for x, v in zip(tsi, cl)
                if v and datetime.fromtimestamp(x, timezone(timedelta(hours=-3))).strftime("%Y-%m-%d") == dia]


def conservar_cierres(nuevo, viejo):
    """Yahoo a veces "borra" un cierre ya corregido y vuelve a repetir el del día anterior
    (ej. 27-nov = 25-nov). Si en la serie nueva un día repite el cierre previo y en el archivo
    anterior ese día tenía otro valor (ya corregido), se conserva el guardado. El cierre
    anterior ("ant") se toma de la serie así corregida, aunque el papel aún no transe hoy."""
    t, c = nuevo.get("t") or [], nuevo.get("c") or []
    guardado = dict(zip(viejo.get("t") or [], viejo.get("c") or []))
    orig = list(c)
    for i in range(1, len(t) - 1):  # el último es el precio vivo: no se toca
        g = guardado.get(t[i])
        if g and orig[i] == orig[i - 1] and abs(g - orig[i]) > 1e-9:
            c[i] = g
    f = nuevo.get("fecha")
    if f in t and t.index(f) > 0:
        nuevo["ant"] = c[t.index(f) - 1]
    return nuevo


def historia(res, fecha=None, precio=None):
    """Cierres diarios desde DESDE: {"t": [fechas], "c": [cierres]} (para IPSA, Sharpe, caída máxima)."""
    ts = res.get("timestamp") or []
    cl = (res.get("indicators", {}).get("quote", [{}])[0].get("close") or [])
    t, c = [], []
    for x, v in zip(ts, cl):
        if v:
            t.append(datetime.fromtimestamp(x, timezone(timedelta(hours=-3))).strftime("%Y-%m-%d"))
            c.append(round(float(v), 4))
    # Yahoo a veces omite el último cierre (sobre todo fines de semana): se agrega el precio del día.
    if fecha and precio:
        if not t or fecha > t[-1]:
            t.append(fecha)
            c.append(round(float(precio), 4))
        elif fecha == t[-1]:
            c[-1] = round(float(precio), 4)
    return {"t": t, "c": c}


# Referencias para el comparador de la app (índices de precio, sin dividendos, igual que la línea de la cartera).
REFERENCIAS = {
    "^GSPC": ("^GSPC", "S&P 500 (EE.UU., USD)"),
    "^IXIC": ("^IXIC", "Nasdaq Composite (EE.UU., USD)"),
    "^USDCLP": ("CLP=X", "Dólar observado (Banco Central de Chile, vía mindicador.cl)"),
    "^COBRE": ("HG=F", "Cobre COMEX (USD/libra)"),
}


def referencia(tk):
    """Cierres diarios de un índice/moneda de Yahoo. Las fechas se calculan con la zona horaria
    del propio mercado (gmtoffset): el dólar cierra a medianoche de Londres y con la hora de Chile
    quedaría corrido un día."""
    sym, nombre = REFERENCIAS[tk]
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(sym)
           + f"?period1={int(DESDE.timestamp())}&period2={int(time.time())}&interval=1d")
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
        res = json.load(r)["chart"]["result"][0]
    m = res["meta"]
    tz = timezone(timedelta(seconds=int(m.get("gmtoffset") or 0)))
    cl = (res.get("indicators", {}).get("quote", [{}])[0].get("close") or [])
    serie = {}
    for x, v in zip(res.get("timestamp") or [], cl):
        if v:
            serie[datetime.fromtimestamp(x, tz).strftime("%Y-%m-%d")] = round(float(v), 4)
    p, ts = m.get("regularMarketPrice"), m.get("regularMarketTime")
    if p and ts:
        serie[datetime.fromtimestamp(ts, tz).strftime("%Y-%m-%d")] = round(float(p), 4)
    t = sorted(serie)
    if len(t) < 50:
        raise ValueError("muy pocos datos")
    c = [serie[f] for f in t]
    return {"precio": c[-1], "ant": c[-2], "min52": min(c[-250:]), "fecha": t[-1],
            "ts": int(ts or time.time()), "max": 0, "min": 0, "vol": 0, "t": t, "c": c,
            "nombre": ("Dólar USD/CLP" if tk == "^USDCLP" else nombre) + " · Yahoo Finance"}


def dolar_observado():
    """Dólar observado oficial del Banco Central (mindicador.cl). El USD/CLP de Yahoo trae saltos falsos
    (ej. 23-nov-2026: 990 vs 1.017 oficial), por eso solo se usa si este falla."""
    hoy = datetime.now(timezone(timedelta(hours=-3)))
    serie = {}
    for anio in range(DESDE.year, hoy.year + 1):
        with urllib.request.urlopen(urllib.request.Request(f"https://mindicador.cl/api/dolar/{anio}", headers=UA),
                                    timeout=30) as r:
            for x in json.load(r).get("serie", []):
                v = float(x.get("valor") or 0)
                if v > 0 and str(x["fecha"])[:10] >= DESDE.strftime("%Y-%m-%d"):
                    serie[str(x["fecha"])[:10]] = round(v, 2)
        time.sleep(1)
    t = sorted(serie)
    if len(t) < 50:
        raise ValueError("dólar: muy pocos datos")
    c = [serie[f] for f in t]
    return {"precio": c[-1], "ant": c[-2], "min52": min(c[-250:]), "fecha": t[-1], "ts": int(time.time()),
            "max": 0, "min": 0, "vol": 0, "t": t, "c": c, "nombre": REFERENCIAS["^USDCLP"][1]}


def mercado_chile():
    """Referencia de mercado: S&P IPSA, cierre oficial diario de la Bolsa de Santiago, desde findic.cl
    (gratis, sin clave). Se piden todos los años desde DESDE (primera compra) hasta hoy.
    Si falla, main() conserva el último dato válido de precios.json."""
    hoy = datetime.now(timezone(timedelta(hours=-3)))
    serie = {}
    for anio in range(min(DESDE.year, hoy.year - 1), hoy.year + 1):
        url = f"https://findic.cl/api/ipsa/{anio}"
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
            d = json.load(r)
        for x in d.get("serie", []):
            v = float(x.get("valor") or 0)
            if v > 0:
                serie[str(x["fecha"])[:10]] = round(v, 2)
        time.sleep(1)
    t = sorted(serie)
    if len(t) < 50:
        raise ValueError("IPSA: muy pocos datos")
    c = [serie[f] for f in t]
    return {"precio": c[-1], "ant": c[-2], "min52": min(c[-250:]), "fecha": t[-1],
            "ts": int(time.time()), "max": 0, "min": 0, "vol": 0, "t": t, "c": c,
            "nombre": "S&P IPSA (Bolsa de Santiago, vía findic.cl)"}


def main():
    out, err = {}, []
    lista = tickers() + list(REFERENCIAS)
    for tk in lista:
        try:
            if tk == "^USDCLP":
                try:
                    out[tk] = dolar_observado()
                except Exception as e:  # noqa: BLE001
                    print(f"dólar observado no disponible ({e}); se usa Yahoo", file=sys.stderr)
                    out[tk] = referencia(tk)
            else:
                out[tk] = (mercado_chile() if tk == "^IPSA" else referencia(tk) if tk in REFERENCIAS
                           else cotizar(tk))
        except Exception as e:  # noqa: BLE001
            err.append(f"{tk}: {e}")
        time.sleep(1)
    if not out:
        print("No se obtuvo ningún precio:", *err, sep="\n", file=sys.stderr)
        return 1
    ruta = RAIZ / "precios.json"
    previo = {}
    if ruta.exists():
        try:
            previo = json.loads(ruta.read_text(encoding="utf-8")).get("precios", {})
        except ValueError:
            pass
    # conserva los cierres ya corregidos que Yahoo volvió a dañar (solo acciones)
    for tk, v in out.items():
        if not tk.startswith("^") and isinstance(previo.get(tk), dict):
            conservar_cierres(v, previo[tk])
    # conserva el último precio conocido de los que fallaron
    for tk, v in previo.items():
        if tk in lista:
            out.setdefault(tk, v)
    if out == previo:
        print("Sin cambios.")
        return 0
    ruta.write_text(json.dumps({
        "actualizado": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "fuente": "Yahoo Finance",
        "precios": out,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(out)} precios escritos.", *err, sep="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Liquidez y macro -> macro.json (lo lee index.html, Inicio > "Liquidez y macro").

Indicadores semanales (cierre del viernes) con media de 20 semanas, niveles de José Luis Cava,
alertas y un semáforo de "suelo probable".
Fuentes gratuitas: FRED (fredgraph.csv, sin llave) y Yahoo Finance (v8 chart), contrastadas entre sí donde existen.
Solo usa la biblioteca estándar. Si una fuente falla, conserva el dato anterior.
Avisos al teléfono (ntfy) solo con la variable NTFY_TOPIC; si falta, no se envía nada.
"""
import csv, io, json, os, re, subprocess, sys, time, urllib.request, urllib.parse
from datetime import datetime, timezone, timedelta, date
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
UA = {"User-Agent": "Mozilla/5.0 (macro-cartera)"}
SEMANAS = 156
NOMBRES = {"dxy": "Dólar global (DXY)", "hy": "Riesgo de crédito (HY)", "vix": "Miedo (VIX)", "curva": "Curva 10a-5a",
           "repo": "Tensión repo", "btc": "Bitcoin", "sp": "S&P 500", "ndx": "Nasdaq 100", "oro": "Oro",
           "gdxOro": "Mineras / oro", "brent": "Petróleo Brent", "walcl": "Balance de la Fed", "tga": "Caja del Tesoro"}

# Niveles de José Luis Cava (por defecto). niveles_cava.json los reemplaza activo por activo.
NIVELES_DEF = {
    "dxy": [{"tipo": "resistencia", "desde": 107, "hasta": 107.7}],
    "btc": [{"tipo": "soporte", "desde": 40780, "hasta": 41950}],
    "sp": [{"tipo": "objetivo", "desde": 6700, "hasta": None}, {"tipo": "objetivo", "desde": 6400, "hasta": None}],
    "ndx": [{"tipo": "objetivo", "desde": 23300, "hasta": None}],
    "oro": [{"tipo": "soporte", "desde": 3280, "hasta": None}],
    "brent": [{"tipo": "objetivo", "desde": 98, "hasta": 99}],
    "hy": [{"tipo": "nota", "nota": "suelo cuando gire a la baja"}],
}


def abrir(url, t=30):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=t) as r:
        return r.read()


def _desde(dias):
    return (datetime.now(timezone.utc) - timedelta(days=dias)).strftime("%Y-%m-%d")


def _fred_csv(txt, desde):
    d = {}
    for row in csv.reader(io.StringIO(txt)):
        if len(row) >= 2 and re.match(r"\d{4}-\d\d-\d\d$", row[0]) and row[0] >= desde:
            try:
                d[row[0]] = float(row[1])  # los días sin dato vienen como "." o vacío y se saltan
            except ValueError:
                pass
    return d


def _fred_curl(sid, desde):
    # En los runners de GitHub urllib se queda colgado con FRED; curl por HTTP/1.1 sí responde.
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}"
    r = subprocess.run(["curl", "-sS", "-g", "--http1.1", "--retry", "2", "-m", "60", url],
                       capture_output=True, timeout=240)
    if r.returncode != 0:
        raise RuntimeError("curl: " + r.stderr.decode("utf-8", "replace").strip()[:150])
    return _fred_csv(r.stdout.decode("utf-8", "replace"), desde)


def _fred_api(sid, desde, llave):
    url = ("https://api.stlouisfed.org/fred/series/observations?" +
           urllib.parse.urlencode({"series_id": sid, "api_key": llave, "file_type": "json", "observation_start": desde}))
    d = {}
    for o in json.loads(abrir(url, 60)).get("observations", []):
        try:
            d[o["date"]] = float(o["value"])
        except (ValueError, KeyError):
            pass
    return d


def _fred_urllib(sid, desde):
    req = urllib.request.Request(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}",
                                 headers={"User-Agent": "curl/8.5.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return _fred_csv(r.read().decode("utf-8", "replace"), desde)


def fred(sid, dias=1300):
    """Orden: curl -> API de FRED (si hay FRED_API_KEY) -> urllib. Nunca se imprime la llave."""
    desde = _desde(dias)
    llave = os.environ.get("FRED_API_KEY", "").strip()
    metodos = [("curl", lambda: _fred_curl(sid, desde))]
    if llave:
        metodos.append(("API", lambda: _fred_api(sid, desde, llave)))
    metodos.append(("urllib", lambda: _fred_urllib(sid, desde)))
    errs = []
    for nombre, fn in metodos:
        try:
            d = fn()
            if len(d) >= 10:
                return d
            errs.append(f"{nombre}: serie corta")
        except Exception as e:  # noqa: BLE001
            errs.append(f"{nombre}: {e}".replace(llave, "***") if llave else f"{nombre}: {e}")
    raise ValueError(" | ".join(errs))


def yahoo(sym, rango="5y", intervalo="1d", p1=None, p2=None, ultimo=True):
    q = f"period1={p1}&period2={p2}" if p1 else f"range={rango}"
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(sym) + f"?{q}&interval={intervalo}")
    res = json.loads(abrir(url))["chart"]["result"][0]
    ts = res.get("timestamp") or []
    cl = (res.get("indicators", {}).get("quote") or [{}])[0].get("close") or []
    d = {}
    for x, c in zip(ts, cl):
        if c:
            # +12 h: las barras semanales/futuros pueden venir marcadas el domingo en la noche (UTC)
            d[datetime.fromtimestamp(x + (43200 if intervalo != "1d" else 0), timezone.utc).strftime("%Y-%m-%d")] = round(float(c), 4)
    p = (res.get("meta") or {}).get("regularMarketPrice")
    if ultimo and p and d:  # último precio (si el mercado está abierto reemplaza el cierre de hoy)
        d[max(d)] = round(float(p), 4)
    if len(d) < (2 if intervalo != "1d" else 10):
        raise ValueError("serie corta")
    return d


# ---------- respaldos oficiales sin llave (se usan si la serie de FRED llega vacía) ----------

def _anios(dias):
    hoy = datetime.now(timezone.utc).date()
    ini = hoy - timedelta(days=dias)
    for a in range(ini.year, hoy.year + 1):
        yield max(ini, date(a, 1, 1)).isoformat(), min(hoy, date(a, 12, 31)).isoformat()


def _ny(ruta, a, b):
    url = f"https://markets.newyorkfed.org/api/{ruta}/search.json?startDate={a}&endDate={b}"
    return json.loads(abrir(url, 60))


def fb_tasa(ruta, dias=1300):
    """SOFR o EFFR de la Fed de Nueva York (en trozos anuales). Devuelve (tasa, techo_objetivo)."""
    tasa, techo = {}, {}
    for a, b in _anios(dias):
        for r in _ny(ruta, a, b).get("refRates", []):
            f = r.get("effectiveDate")
            if r.get("percentRate") is not None:
                tasa[f] = float(r["percentRate"])
            if r.get("targetRateTo") is not None:
                techo[f] = float(r["targetRateTo"])
    return tasa, techo


def fb_rrp(dias=1300):
    """Repo inverso (RRPONTSYD, miles de millones) desde la Fed de Nueva York."""
    d = {}
    for a, b in _anios(dias):
        for o in _ny("rp/reverserepo/propositions", a, b).get("repo", {}).get("operations", []):
            if o.get("termCalenderDays") not in (None, 1):
                continue
            try:
                d[o["operationDate"]] = d.get(o["operationDate"], 0) + float(o["totalAmtAccepted"]) / 1e9
            except (KeyError, TypeError, ValueError):
                pass
    return d


def fb_tesoro(dias=1300):
    """DGS5 y DGS10 desde el CSV diario del Tesoro (últimos 4 años)."""
    d5, d10 = {}, {}
    for y in range(datetime.now(timezone.utc).year - 3, datetime.now(timezone.utc).year + 1):
        url = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/"
               f"{y}/all?type=daily_treasury_yield_curve&field_tdr_date_value={y}&page&_format=csv")
        for row in csv.DictReader(io.StringIO(abrir(url, 60).decode("utf-8-sig", "replace"))):
            try:
                m, dd, aa = row["Date"].split("/")
                f = f"{aa}-{m}-{dd}"
                for dic, col in ((d5, "5 Yr"), (d10, "10 Yr")):
                    if (row.get(col) or "").strip():
                        dic[f] = float(row[col])
            except (KeyError, ValueError):
                pass
    return d5, d10


def fb_tga(dias=1300):
    """Caja del Tesoro (TGA), millones, saldo de cierre diario (FiscalData)."""
    desde = (datetime.now(timezone.utc) - timedelta(days=dias)).strftime("%Y-%m-%d")
    filtro = urllib.parse.quote(f"account_type:eq:Treasury General Account (TGA) Closing Balance,record_date:gte:{desde}", safe=":,")
    url = ("https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/operating_cash_balance"
           f"?sort=-record_date&page[size]=1000&filter={filtro}")
    d = {}
    for o in json.loads(abrir(url, 60)).get("data", []):
        try:
            d[o["record_date"]] = float(o["open_today_bal"])
        except (KeyError, ValueError, TypeError):
            pass
    return d


def respaldos(F, FUENTE, err):
    """Completa en F lo que FRED no entregó, con fuentes oficiales sin llave. HY y WALCL no tienen respaldo."""
    NY, TE = "Fed de Nueva York", "Tesoro EE.UU."

    def poner(claves, fuente, fn):
        if all(k in F for k in claves):
            return
        try:
            res = fn()
            for k, v in zip(claves, res if isinstance(res, tuple) else (res,)):
                if len(v) < 10:
                    raise ValueError(f"{k} serie corta")
                F[k] = v
                FUENTE[k] = fuente
        except Exception as e:  # noqa: BLE001
            err.append(f"respaldo {fuente} {'/'.join(claves)}: {e}")
    if not all(k in F for k in ("sofr",)):
        poner(("sofr",), NY, lambda: fb_tasa("rates/secured/sofr")[0])
    if not all(k in F for k in ("effr", "fedtgt")):
        try:
            tasa, techo = fb_tasa("rates/unsecured/effr")
            for k, v in (("effr", tasa), ("fedtgt", techo)):
                if k not in F and len(v) >= 10:
                    F[k], FUENTE[k] = v, NY
        except Exception as e:  # noqa: BLE001
            err.append(f"respaldo {NY} effr: {e}")
    poner(("rrp",), NY, fb_rrp)
    poner(("d5", "d10"), TE, fb_tesoro)
    poner(("tga",), TE, fb_tga)


# ---------- lógica pura (se prueba sin red) ----------

def viernes(f):
    """Viernes de la semana ISO de la fecha f (texto AAAA-MM-DD)."""
    d = date.fromisoformat(f)
    return (d + timedelta(days=4 - d.weekday())).isoformat()


def semanal(d, n=SEMANAS):
    """{fecha: valor} diario -> (fechas, cierres): último dato de cada semana ISO, rotulado con su viernes."""
    w = {}
    for f in sorted(d):
        w[viernes(f)] = d[f]
    t = sorted(w)[-n:]
    return t, [w[k] for k in t]


def asof(d, f):
    """Último valor de la serie d en o antes de la fecha f."""
    ks = [k for k in d if k <= f]
    return d[max(ks)] if ks else None


def prom(c, i, n=20):
    return sum(c[i - n + 1:i + 1]) / n if i >= n - 1 else None


def ma_serie(c, n=20):
    return [prom(c, i, n) for i in range(len(c))]


def resumen_tecnico(c):
    """Media de 20 semanas, tendencia, cruce y cambio semanal a partir de los cierres semanales."""
    out = {"ma20": None, "tendencia": None, "cruce": {"hubo": False, "direccion": None}, "cambio": None, "cambioPct": None}
    n = len(c)
    if n >= 2:
        out["cambio"] = round(c[-1] - c[-2], 4)
        out["cambioPct"] = round((c[-1] / c[-2] - 1) * 100, 2) if c[-2] else None
    m = prom(c, n - 1)
    if m is None:
        return out
    out["ma20"] = round(m, 4)
    out["tendencia"] = "alcista" if c[-1] > m else "bajista"
    mp = prom(c, n - 2) if n >= 21 else None
    if mp is not None:
        antes, ahora = c[-2] > mp, c[-1] > m
        if antes != ahora:
            out["cruce"] = {"hubo": True, "direccion": "arriba" if ahora else "abajo"}
    return out


def restar(a, b):
    return {f: a[f] - b[f] for f in a if f in b}


def contrastar(y, f, nombre):
    """Compara el último dato común de dos fuentes. Avisa si difieren más de 2%."""
    com = sorted(set(y) & set(f))
    if not com:
        return None
    k = com[-1]
    dif = (y[k] / f[k] - 1) * 100 if f[k] else 0
    return {"fuente": nombre, "valor": round(f[k], 4), "fecha": k, "difPct": round(dif, 2), "alerta": abs(dif) > 2}


def tocado(nivel, p, p_prev=None):
    """¿El precio toca el nivel? Dentro de la banda, a ±0,5% de un nivel puntual, o lo cruzó desde la última corrida."""
    if p is None or nivel.get("desde") is None:
        return False
    lo = nivel["desde"]
    hi = nivel.get("hasta") if nivel.get("hasta") is not None else lo
    if hi == lo:
        dentro = abs(p - lo) <= abs(lo) * 0.005
    else:
        dentro = lo <= p <= hi
    cruzo = False
    if p_prev is not None:
        for borde in {lo, hi}:
            if (p_prev - borde) * (p - borde) < 0:
                cruzo = True
    return dentro or cruzo


def etiqueta_nivel(nv):
    if nv.get("hasta") is not None and nv["hasta"] != nv["desde"]:
        return f"{nv['desde']:g}-{nv['hasta']:g}"
    return f"{nv['desde']:g}"


def semaforo(dxy, hy, walcl, fedtgt, liqn):
    """dxy, hy, walcl, liqn = cierres semanales (listas); fedtgt = {fecha: valor} diario de DFEDTARU."""
    S = {}
    # 1. Techo del dólar
    ok, det, conf = False, "Sin datos", False
    if dxy and len(dxy) >= 24:
        ma = ma_serie(dxy)
        i = len(dxy) - 1
        bajo = dxy[i] < ma[i]
        estuvo = any(dxy[j] > ma[j] for j in range(i - 4, i))
        cae = ma[i] < ma[i - 2]
        ok = bajo and (estuvo or cae)
        conf = max(dxy[-8:]) >= 107
        if ok and estuvo:
            det = "El dólar cerró bajo su media de 20 semanas tras estar sobre ella"
        elif ok:
            det = "El dólar está bajo su media de 20 semanas y esa media baja"
        elif bajo:
            det = "El dólar está bajo su media, pero sin giro claro"
        else:
            det = "El dólar sigue sobre su media de 20 semanas"
    S["dxyTecho"] = {"ok": ok, "detalle": det, "techoConfirmado": conf}
    # 2. Spread de crédito a la baja
    ok, det = False, "Sin datos"
    if hy and len(hy) >= 24:
        ma = ma_serie(hy)
        i = len(hy) - 1
        bajo = hy[i] < ma[i]
        cae = hy[i] < hy[i - 4]
        ok = bajo and cae
        det = ("El riesgo de crédito baja y cerró bajo su media" if ok else
               "El riesgo de crédito está bajo su media, pero no cae" if bajo else
               "El riesgo de crédito sigue sobre su media")
    S["hyBaja"] = {"ok": ok, "detalle": det}
    # 3. Fed expansiva
    razones = []
    if walcl and len(walcl) >= 5 and all(walcl[-k] > walcl[-k - 1] for k in range(1, 5)):
        razones.append("balance de la Fed subiendo 4 semanas")
    if fedtgt:
        f = max(fedtgt)
        antes = asof(fedtgt, (date.fromisoformat(f) - timedelta(days=56)).isoformat())
        if antes is not None and fedtgt[f] < antes:
            razones.append("tasa de la Fed más baja que hace 8 semanas")
    if liqn and len(liqn) >= 20:
        m = prom(liqn, len(liqn) - 1)
        if m is not None and liqn[-1] > m:
            razones.append("liquidez neta sobre su media")
    ok = bool(razones)
    S["fedExpansiva"] = {"ok": ok, "detalle": ("; ".join(razones)[0].upper() + "; ".join(razones)[1:] if ok else "La Fed no está inyectando liquidez")}
    n = sum(1 for k in ("dxyTecho", "hyBaja", "fedExpansiva") if S[k]["ok"])
    S["cuenta"] = n
    S["estado"], S["etiqueta"] = (("verde", "Suelo probable") if n == 3 else ("ambar", "Señales mixtas") if n == 2
                                  else ("gris", "Sin suelo todavía"))
    return S


# ---------- armado ----------

def leer_niveles():
    niv = {k: [dict(x, fuente="José Luis Cava") for x in v] for k, v in NIVELES_DEF.items()}
    ruta = RAIZ / "niveles_cava.json"
    if ruta.exists():
        try:
            ext = (json.loads(ruta.read_text(encoding="utf-8")).get("niveles")) or {}
            for k, v in ext.items():
                if isinstance(v, list) and v:
                    niv[k] = [x for x in v if isinstance(x, dict) and isinstance(x.get("desde"), (int, float))]
        except ValueError:
            pass
    return niv


def ntfy(titulo, cuerpo):
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        return
    req = urllib.request.Request("https://ntfy.sh/" + topic, data=cuerpo.encode("utf-8"), headers={
        "Title": titulo.encode("utf-8").decode("latin-1", "replace"),
        "Click": "https://gsosa123.github.io/Portafolio-acciones/",
        "Tags": "warning", "Priority": "default"})
    try:
        urllib.request.urlopen(req, timeout=20).read()
        print("  aviso enviado")
    except Exception as e:  # noqa: BLE001
        print("  aviso falló:", type(e).__name__)


def ficha(daily, fuente, escala=1.0, extra=None):
    t, c = semanal(daily)
    if escala != 1.0:
        c = [round(x * escala, 5) for x in c]
    uf = max(daily)
    u = daily[uf] * escala
    out = {"fuente": fuente, "ultimo": {"fecha": uf, "valor": round(u, 5)}, "semanal": {"t": t, "c": [round(x, 5) for x in c]}}
    out.update(resumen_tecnico(c))
    if extra:
        out.update(extra)
    return out


def main():
    ruta = RAIZ / "macro.json"
    previo = {}
    if ruta.exists():
        try:
            previo = json.loads(ruta.read_text(encoding="utf-8"))
        except ValueError:
            pass
    err = []
    F, Y, errF = {}, {}, {}
    for k, sid in {"hy": "BAMLH0A0HYM2", "vixF": "VIXCLS", "d10": "DGS10", "d5": "DGS5", "sofr": "SOFR", "effr": "EFFR",
                   "spF": "SP500", "ndxF": "NASDAQ100", "brentF": "DCOILBRENTEU", "walcl": "WALCL", "tga": "WTREGEN",
                   "rrp": "RRPONTSYD", "fedtgt": "DFEDTARU"}.items():
        try:
            F[k] = fred(sid)
        except Exception as e:  # noqa: BLE001
            errF[k] = f"FRED {sid}: {e}"
        time.sleep(0.4)
    FUENTE = {k: "FRED" for k in F}
    respaldos(F, FUENTE, err)
    err[:0] = [m for k, m in errF.items() if k not in F]  # si un respaldo la cubrió, no se deja el error

    def lab(txt, *claves):
        return " / ".join(dict.fromkeys(FUENTE.get(k, "FRED") for k in claves)) + f" ({txt})"
    for k, sym in {"dxy": "DX-Y.NYB", "vix": "^VIX", "btc": "BTC-USD", "sp": "^GSPC", "ndx": "^NDX", "oro": "GC=F",
                   "gdx": "GDX", "brent": "BZ=F"}.items():
        try:
            Y[k] = yahoo(sym)
        except Exception as e:  # noqa: BLE001
            err.append(f"Yahoo {sym}: {e}")
        time.sleep(0.4)
    if not F and not Y:
        print("Sin datos:", *err, sep="\n", file=sys.stderr)
        return 1

    prev_ind = previo.get("indicadores") or {}
    ind = {}

    def poner(k, fn):
        try:
            ind[k] = fn()
        except Exception as e:  # noqa: BLE001
            err.append(f"{k}: {e}")
            if k in prev_ind:
                ind[k] = prev_ind[k]

    def con_contraste(k, daily, fkey, nombre):
        if fkey in F and daily:
            c = contrastar(daily, F[fkey], nombre)
            if c:
                return {"contraste": c}
        return None

    poner("dxy", lambda: ficha(Y["dxy"], "Yahoo Finance (DX-Y.NYB)"))
    poner("hy", lambda: ficha(F["hy"], lab("BAMLH0A0HYM2", "hy")))
    poner("vix", lambda: ficha(Y["vix"], "Yahoo Finance (^VIX)", extra=con_contraste("vix", Y.get("vix"), "vixF", "FRED VIXCLS")))
    poner("curva", lambda: ficha(restar(F["d10"], F["d5"]), lab("DGS10 menos DGS5", "d10", "d5")))
    poner("repo", lambda: ficha(restar(F["sofr"], F["effr"]), lab("SOFR menos EFFR", "sofr", "effr"), escala=100))
    poner("btc", lambda: ficha(Y["btc"], "Yahoo Finance (BTC-USD)"))
    poner("sp", lambda: ficha(Y["sp"], "Yahoo Finance (^GSPC)", extra=con_contraste("sp", Y.get("sp"), "spF", "FRED SP500")))
    poner("ndx", lambda: ficha(Y["ndx"], "Yahoo Finance (^NDX)", extra=con_contraste("ndx", Y.get("ndx"), "ndxF", "FRED NASDAQ100")))
    poner("oro", lambda: ficha(Y["oro"], "Yahoo Finance (GC=F)"))
    poner("brent", lambda: ficha(Y["brent"], "Yahoo Finance (BZ=F)",
                                 extra=con_contraste("brent", Y.get("brent"), "brentF", "FRED DCOILBRENTEU")))
    poner("walcl", lambda: ficha({k: v / 1000 for k, v in F["walcl"].items()}, lab("WALCL", "walcl")))
    poner("tga", lambda: ficha({k: v / 1000 for k, v in F["tga"].items()}, lab("WTREGEN", "tga")))

    def gdx_oro():
        razon = {f: Y["gdx"][f] / g for f in Y["gdx"] for g in [asof(Y["oro"], f)] if g}
        # Máximo semanal de 2013 (GDX / oro), barras semanales
        a = int(datetime(2013, 1, 1, tzinfo=timezone.utc).timestamp())
        b = int(datetime(2013, 12, 31, 23, tzinfo=timezone.utc).timestamp())
        g1 = yahoo("GDX", intervalo="1wk", p1=a, p2=b, ultimo=False)
        o1 = yahoo("GC=F", intervalo="1wk", p1=a, p2=b, ultimo=False)
        r13 = {}
        for f in g1:
            wk = viernes(f)
            for f2 in o1:
                if viernes(f2) == wk and o1[f2]:
                    r13[f] = g1[f] / o1[f2]
        if not r13:
            raise ValueError("sin datos 2013")
        fm = max(r13, key=r13.get)
        return ficha(razon, "Yahoo Finance (GDX / GC=F)", extra={"ref2013": {"valor": round(r13[fm], 5), "fecha": fm}})
    poner("gdxOro", gdx_oro)

    # Liquidez neta = balance Fed - caja del Tesoro - repo inverso (miles de millones US$), cada viernes
    liq = None
    try:
        w = {}
        for f in sorted(F["walcl"]):
            fr = viernes(f)
            tga, rrp = asof(F["tga"], fr), asof(F["rrp"], fr)
            if tga is not None and rrp is not None:
                w[fr] = F["walcl"][f] / 1000 - tga / 1000 - rrp
        t = sorted(w)[-SEMANAS:]
        c = [round(w[k], 2) for k in t]
        liq = {"fuente": lab("WALCL - WTREGEN - RRPONTSYD", "walcl", "tga", "rrp"), "ultimo": {"fecha": t[-1], "valor": c[-1]},
               "semanal": {"t": t, "c": c}, **resumen_tecnico(c)}
    except Exception as e:  # noqa: BLE001
        err.append(f"liquidez: {e}")
        liq = previo.get("liquidezNeta")

    def cierres(k):
        return (ind.get(k) or {}).get("semanal", {}).get("c")
    sem = semaforo(cierres("dxy"), cierres("hy"), cierres("walcl"), F.get("fedtgt"), (liq or {}).get("semanal", {}).get("c"))

    # Niveles y alertas
    niveles = leer_niveles()
    prev_ult = previo.get("ultimos") or {}
    ultimos = {k: v["ultimo"]["valor"] for k, v in ind.items() if v.get("ultimo")}
    alertas = []
    for k, lista in niveles.items():
        if k not in ind:
            continue
        p, fecha = ind[k]["ultimo"]["valor"], ind[k]["ultimo"]["fecha"]
        for nv in lista:
            if nv.get("tipo") != "nota" and tocado(nv, p, prev_ult.get(k)):
                alertas.append({"activo": k, "nivel": etiqueta_nivel(nv), "tipo": nv.get("tipo"), "precio": p, "fecha": fecha,
                                "clave": f"{k}|{etiqueta_nivel(nv)}|{viernes(date.today().isoformat())}"})
    enviadas = list(previo.get("alertasEnviadas") or [])
    for a in alertas:
        if a["clave"] not in enviadas:
            ntfy(f"Alerta macro: {NOMBRES.get(a['activo'], a['activo'])}",
                 f"Tocó el nivel {a['nivel']} ({a['tipo']}). Precio {a['precio']:g}.")
            enviadas.append(a["clave"])

    out = {"indicadores": ind, "liquidezNeta": liq, "semaforo": sem, "niveles": niveles, "alertas": alertas,
           "alertasEnviadas": enviadas[-200:], "ultimos": ultimos, "errores": err}
    pc = {k: v for k, v in previo.items() if k != "actualizado"}
    if out == pc:
        print("Sin cambios.")
        return 0
    out = {"actualizado": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), **out}
    ruta.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"Semáforo: {sem['estado']} ({sem['cuenta']}/3). Alertas: {len(alertas)}", *err, sep="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

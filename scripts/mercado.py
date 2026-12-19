#!/usr/bin/env python3
"""Lectura del mercado -> mercado.json (lo lee index.html, Inicio).

Pregunta: ¿la bolsa sube por la economía o por flujos? ¿Qué dice el crédito (bonos) frente a la bolsa?
Datos gratuitos y automáticos:
  - Crédito y tasas: FRED (Reserva Federal de St. Louis): spreads ICE BofA high yield, grado de inversión y CCC,
    tasas del Tesoro 2 y 10 años, curva 10a-2a, VIX, S&P 500, índice de condiciones financieras (NFCI, Fed de Chicago).
  - Bolsa y volatilidad: Yahoo Finance (^GSPC, ^IXIC, ^VIX, ^VIX3M, NVDA), contrastado con FRED donde existe.
  - Titulares sobre seguros de impago (CDS) de tecnológicas: Google News. Los CDS de empresas no son dato gratuito.
Solo usa la biblioteca estándar. Si una fuente falla, conserva el dato anterior.
"""
import csv, io, json, os, re, subprocess, sys, time, urllib.request, urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta, date
from email.utils import parsedate_to_datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
UA = {"User-Agent": "Mozilla/5.0 (lectura-mercado-cartera)"}
FRED = {"hy": "BAMLH0A0HYM2", "ig": "BAMLC0A0CM", "ccc": "BAMLH0A3HYC", "t2": "DGS2", "t10": "DGS10",
        "curva": "T10Y2Y", "vixF": "VIXCLS", "spF": "SP500", "nfci": "NFCI"}
YAHOO = {"sp": "^GSPC", "nasdaq": "^IXIC", "vix": "^VIX", "vix3m": "^VIX3M", "nvda": "NVDA", "tnx": "^TNX"}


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


def fred(sid, dias=1200):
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


def yahoo(sym, rango="1y"):
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(sym)
           + f"?range={rango}&interval=1d")
    res = json.loads(abrir(url))["chart"]["result"][0]
    ts = res.get("timestamp") or []
    cl = (res.get("indicators", {}).get("quote") or [{}])[0].get("close") or []
    d = {}
    for x, c in zip(ts, cl):
        if c:
            # Índices de EE.UU.: la marca de tiempo es la apertura (9:30 NY); en UTC cae el mismo día
            d[datetime.fromtimestamp(x, timezone.utc).strftime("%Y-%m-%d")] = round(float(c), 4)
    p = (res.get("meta") or {}).get("regularMarketPrice")
    if p and d:  # último precio (si el mercado está abierto reemplaza el cierre de hoy)
        d[max(d)] = round(float(p), 4)
    if len(d) < 10:
        raise ValueError("serie corta")
    return d


def serie(d, n=None):
    t = sorted(d)
    if n:
        t = t[-n:]
    return {"t": t, "c": [d[k] for k in t]}


def ult(d):
    k = max(d)
    return k, d[k]


def hace(d, dias):
    """Valor de hace ~dias corridos (último dato en o antes de esa fecha)."""
    f = (date.fromisoformat(max(d)) - timedelta(days=dias)).isoformat()
    ks = [k for k in sorted(d) if k <= f]
    return d[ks[-1]] if ks else None


def percentil(d, v):
    vals = list(d.values())
    return round(100 * sum(1 for x in vals if x <= v) / len(vals))


def contraste(a, b, escala=1.0):
    com = sorted(set(a) & set(b))[-60:]
    if not com:
        return {"n": 0}
    difs = [abs(a[f] - b[f] * escala) / abs(b[f] * escala) * 100 for f in com if b[f]]
    difs.sort()
    return {"n": len(difs), "medDifPct": round(difs[len(difs) // 2], 3), "maxDifPct": round(difs[-1], 3)}


def tercer_viernes(y, m):
    d = date(y, m, 1)
    d += timedelta(days=(4 - d.weekday()) % 7)
    return d + timedelta(days=14)


def vencimientos(hoy):
    """Próximo vencimiento mensual de opciones y el próximo trimestral grande (3er viernes de mar/jun/sep/dic)."""
    men = tri = None
    y, m = hoy.year, hoy.month
    for i in range(15):
        yy, mm = y + (m - 1 + i) // 12, (m - 1 + i) % 12 + 1
        f = tercer_viernes(yy, mm)
        if f < hoy:
            continue
        men = men or f
        if mm in (3, 6, 9, 12):
            tri = f
            break
    return {"mensual": men.isoformat(), "trimestral": tri.isoformat()}


TEMA = re.compile(r"\bCDS\b|impago|default swap|cr[eé]dit|deuda|debt|bono|bond|spread|rating|calificaci", re.I)
EMPRESA = re.compile(r"nvidia|oracle|meta\b|microsoft|alphabet|google|amazon|softbank|coreweave|hyperscal|hiperescal|\bAI\b|\bIA\b|inteligencia artificial|tecnol", re.I)


def titulares():
    """Prensa reciente sobre seguros de impago (CDS) y crédito de tecnológicas / IA."""
    qs = [('("seguros de impago" OR "credit default swaps" OR "CDS de" OR "riesgo crediticio") (Nvidia OR Oracle OR Meta OR Microsoft OR SoftBank OR CoreWeave OR "inteligencia artificial") when:14d', "es-419", "CL", "CL:es-419"),
          ('"credit default swaps" (Nvidia OR Oracle OR Meta OR hyperscalers OR AI) when:14d', "en-US", "US", "US:en")]
    out, vistos = [], set()
    for q, hl, gl, ceid in qs:
        try:
            raiz = ET.fromstring(abrir("https://news.google.com/rss/search?q=" + urllib.parse.quote(q)
                                       + f"&hl={hl}&gl={gl}&ceid={ceid}"))
        except Exception:  # noqa: BLE001
            continue
        for it in raiz.iter("item"):
            tit = re.sub(r"\s+", " ", it.findtext("title") or "").strip()
            k = re.sub(r"\W", "", tit.lower())[:60]
            if not tit or k in vistos or not TEMA.search(tit) or not EMPRESA.search(tit):
                continue
            vistos.add(k)
            try:
                f = parsedate_to_datetime(it.findtext("pubDate")).strftime("%Y-%m-%d")
            except Exception:  # noqa: BLE001
                continue
            out.append({"titulo": tit, "fuente": (it.findtext("source") or "Prensa").strip(), "fecha": f,
                        "url": it.findtext("link") or "", "idioma": hl[:2]})
        time.sleep(0.5)
    out.sort(key=lambda x: x["fecha"], reverse=True)
    return out[:8]


def senales(F, Y):
    """Semáforo de cada señal: ok (verde), md (ámbar), ko (rojo). Umbrales en puntos porcentuales."""
    S = {}

    def put(k, est, **kw):
        S[k] = dict(est=est, **kw)

    if "hy" in F:
        f, v = ult(F["hy"]); a = hace(F["hy"], 30)
        ch = round(v - a, 2) if a is not None else 0
        pc = percentil(F["hy"], v)
        # Umbral absoluto (historia larga) o relativo: más alto que el 90% de los días de los últimos 3 años
        est = "ko" if v >= 5 or ch >= 0.75 else "md" if v >= 4 or ch >= 0.35 or pc >= 90 else "ok"
        put("hy", est, v=v, ch1m=ch, fecha=f, pct=percentil(F["hy"], v), min=min(F["hy"].values()), max=max(F["hy"].values()))
    if "ig" in F:
        f, v = ult(F["ig"]); a = hace(F["ig"], 30)
        ch = round(v - a, 2) if a is not None else 0
        est = "ko" if v >= 1.6 or ch >= 0.3 else "md" if v >= 1.2 or ch >= 0.15 else "ok"
        put("ig", est, v=v, ch1m=ch, fecha=f, pct=percentil(F["ig"], v))
    if "ccc" in F:
        f, v = ult(F["ccc"]); a = hace(F["ccc"], 30)
        ch = round(v - a, 2) if a is not None else 0
        est = "ko" if v >= 13 or ch >= 1.5 else "md" if v >= 10 or ch >= 0.75 else "ok"
        put("ccc", est, v=v, ch1m=ch, fecha=f, pct=percentil(F["ccc"], v))
    vx = Y.get("vix") or F.get("vixF")
    if vx:
        f, v = ult(vx)
        est = "ko" if v >= 30 else "md" if v >= 20 else "ok"
        ts = None
        if Y.get("vix3m"):
            f3, v3 = ult(Y["vix3m"])
            ts = round(v - v3, 2)
            if ts > 0 and est == "ok":
                est = "md"  # miedo de corto plazo mayor que el de 3 meses: tensión inmediata
        put("vix", est, v=v, fecha=f, vix3m_dif=ts, pct=percentil(vx, v))
    if "curva" in F:
        f, v = ult(F["curva"])
        put("curva", "md" if v < 0 else "ok", v=v, fecha=f, ch3m=round(v - (hace(F["curva"], 91) or v), 2))
    if "t2" in F and "t10" in F:
        f2, v2 = ult(F["t2"]); f10, v10 = ult(F["t10"])
        S["tasas"] = {"est": "info", "t2": v2, "t10": v10, "fecha": max(f2, f10),
                      "t10ch1m": round(v10 - (hace(F["t10"], 30) or v10), 2), "t2ch1m": round(v2 - (hace(F["t2"], 30) or v2), 2)}
    if "nfci" in F:
        f, v = ult(F["nfci"])
        put("nfci", "ko" if v > 0.5 else "md" if v > 0 else "ok", v=v, fecha=f, ch1m=round(v - (hace(F["nfci"], 30) or v), 3))
    sp = Y.get("sp") or F.get("spF")
    if sp:
        f, v = ult(sp)
        ult1y = {k: x for k, x in sp.items() if k >= (date.fromisoformat(f) - timedelta(days=365)).isoformat()}
        fm = max(ult1y, key=ult1y.get); mx = ult1y[fm]
        dd = round((v / mx - 1) * 100, 2)
        a1 = hace(sp, 30)
        S["sp"] = {"est": "info", "v": v, "fecha": f, "max": mx, "fechaMax": fm, "ddPct": dd,
                   "ch1mPct": round((v / a1 - 1) * 100, 2) if a1 else None}
        # Divergencia: la bolsa cerca de máximos mientras el crédito se encarece (o al revés)
        hy = S.get("hy"); ig = S.get("ig")
        cr = max((hy or {}).get("ch1m", 0) / 0.35 if hy else 0, (ig or {}).get("ch1m", 0) / 0.15 if ig else 0)
        if dd >= -5 and cr >= 2.1:
            put("div", "ko", tipo="bolsa_ignora", dd=dd)
        elif dd >= -5 and cr >= 1:
            put("div", "md", tipo="bolsa_ignora", dd=dd)
        elif dd <= -10 and cr < 1 and hy and hy["est"] == "ok":
            put("div", "ok", tipo="bolsa_exagera", dd=dd)
        else:
            put("div", "ok", tipo="alineados", dd=dd)
    for k in ("nasdaq", "nvda"):
        if Y.get(k):
            f, v = ult(Y[k])
            u1 = {kk: x for kk, x in Y[k].items() if kk >= (date.fromisoformat(f) - timedelta(days=365)).isoformat()}
            mx = max(u1.values())
            a1 = hace(Y[k], 30)
            S[k] = {"est": "info", "v": v, "fecha": f, "ddPct": round((v / mx - 1) * 100, 2),
                    "ch1mPct": round((v / a1 - 1) * 100, 2) if a1 else None}
    return S


def veredicto(S):
    peso = {"hy": 2, "ig": 2, "vix": 2, "div": 2, "ccc": 1, "nfci": 1, "curva": 1}
    pts = sum(peso[k] * (2 if S[k]["est"] == "ko" else 1) for k in peso if k in S and S[k]["est"] in ("md", "ko"))
    duro = any(S[k]["est"] == "ko" for k in ("hy", "ig", "vix", "div") if k in S)
    if duro or pts >= 6:
        return "alerta", pts
    if pts >= 2:
        return "precaucion", pts
    return "calma", pts


def main():
    ruta = RAIZ / "mercado.json"
    previo = {}
    if ruta.exists():
        try:
            previo = json.loads(ruta.read_text(encoding="utf-8"))
        except ValueError:
            pass
    F, Y, err = {}, {}, []
    for k, sid in FRED.items():
        try:
            F[k] = fred(sid)
        except Exception as e:  # noqa: BLE001
            err.append(f"FRED {sid}: {e}")
        time.sleep(0.4)
    for k, sym in YAHOO.items():
        try:
            Y[k] = yahoo(sym, "3mo" if k == "vix3m" else "2y")
        except Exception as e:  # noqa: BLE001
            err.append(f"Yahoo {sym}: {e}")
        time.sleep(0.4)
    if not F and not Y:
        print("Sin datos:", *err, sep="\n", file=sys.stderr)
        return 1
    S = senales(F, Y)
    ver, pts = veredicto(S)
    con = {}
    if Y.get("sp") and F.get("spF"):
        con["sp"] = contraste(Y["sp"], F["spF"])
    if Y.get("vix") and F.get("vixF"):
        con["vix"] = contraste(Y["vix"], F["vixF"])
    if Y.get("tnx") and F.get("t10"):
        con["t10"] = contraste(Y["tnx"], F["t10"])
    hist = {}
    for k in ("hy", "ig", "ccc", "curva", "t10", "t2"):
        if k in F:
            hist[k] = serie({a: b for a, b in F[k].items() if a >= (date.today() - timedelta(days=370)).isoformat()})
    for k in ("sp", "vix", "nvda", "nasdaq"):
        if k in Y:
            hist[k] = serie({a: b for a, b in Y[k].items() if a >= (date.today() - timedelta(days=370)).isoformat()})
    try:
        news = titulares() or previo.get("cds") or []
    except Exception as e:  # noqa: BLE001
        err.append(f"titulares: {e}")
        news = previo.get("cds") or []
    out = {"senales": S, "veredicto": ver, "puntos": pts, "contraste": con, "hist": hist,
           "venc": vencimientos(date.today()), "cds": news, "errores": err}
    comp = {k: v for k, v in out.items()}
    pc = {k: v for k, v in previo.items() if k != "actualizado"}
    if comp == pc:
        print("Sin cambios.")
        return 0
    out = {"actualizado": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), **out}
    ruta.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"Veredicto: {ver} ({pts} pts). Señales: " + ", ".join(f"{k}={v['est']}" for k, v in S.items()), *err, sep="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

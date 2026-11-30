#!/usr/bin/env python3
"""Dólar, euro, UF, UTM y otras monedas -> indicadores.json (lo lee index.html).

Valores oficiales (Banco Central de Chile) vía mindicador.cl, contrastados con findic.cl.
Valores de mercado (cambian durante el día) vía Yahoo Finance.
Solo usa la biblioteca estándar.
"""
import csv, io, json, re, sys, time, urllib.request, urllib.parse
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
UA = {"User-Agent": "Mozilla/5.0 (indicadores-cartera)"}
OFICIALES = ["dolar", "euro", "uf", "utm", "libra_cobre"]
# código interno -> símbolo Yahoo
MERCADO = {"dolar": "CLP=X", "euro": "EURCLP=X", "libra": "GBPCLP=X", "real": "BRLCLP=X",
           "yuan": "CNYCLP=X", "yen": "JPYCLP=X", "cobre": "HG=F", "bitcoin": "BTC-USD",
           "brent": "BZ=F", "wti": "CL=F", "diesel": "HO=F"}
# Economía chilena (mensual o por reunión), Banco Central / INE vía mindicador.cl, contraste findic.cl
MACRO = ["ipc", "imacec", "tasa_desempleo", "tpm"]
# Histórico diario de mercado (Yahoo) y su contraste con una fuente independiente
HIST_MER = {"cobre": ("HG=F", "cobre"), "ipsa": ("^IPSA", "ipsa"), "brent": ("BZ=F", "fred:DCOILBRENTEU"),
            "wti": ("CL=F", "fred:DCOILWTICO"), "diesel": ("HO=F", "fred:DDFUELNYH")}
# Combustible de aviación oficial (EIA, Golfo de EE.UU.), referencia para LATAM
JET = "DJFUELUSGULF"


def leer(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=25) as r:
        return json.load(r)


def serie(base, cod):
    d = leer(f"{base}/{cod}")
    s = [(str(x["fecha"])[:10], float(x["valor"])) for x in d.get("serie", []) if x.get("valor") is not None]
    s.sort()
    return s


def contrastar(s1, s2):
    """Compara dos series {fecha: valor} en las fechas comunes."""
    com = [f for f in s1 if f in s2 and s1[f]]
    if not com:
        return {"n": 0}
    dif = max(abs(s2[f] / s1[f] - 1) * 100 for f in com)
    return {"n": len(com), "maxDifPct": round(dif, 4), "desde": min(com), "hasta": max(com)}


def historia(cod, dias=100):
    """Serie diaria del último ~3 meses (año anterior + actual) desde mindicador, contrastada con findic."""
    a = datetime.now(timezone.utc).year
    hoy = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    m = {}
    for y in (a - 1, a):
        m.update(dict(serie(f"https://mindicador.cl/api/{cod}", str(y))))
        time.sleep(0.5)
    t = [f for f in sorted(m) if f <= hoy][-dias:]
    if len(t) < 20:
        raise ValueError("historia corta")
    out = {"t": t, "c": [m[f] for f in t]}
    s2 = {}
    for y in (a - 1, a):  # findic por año; si no lo soporta, sus últimos 30 valores
        try:
            s2.update(dict(serie(f"https://findic.cl/api/{cod}", str(y))))
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.5)
    if not s2:
        try:
            s2 = dict(serie("https://findic.cl/api", cod))
        except Exception:  # noqa: BLE001
            s2 = {}
    out["contraste"] = dict(contrastar({f: m[f] for f in t}, s2), fuente="findic.cl")
    return out


def oficial(cod):
    s = serie("https://mindicador.cl/api", cod)
    if not s:
        raise ValueError("sin datos")
    f, v = s[-1]
    out = {"valor": v, "fecha": f, "ant": s[-2][1] if len(s) > 1 else 0, "fechaAnt": s[-2][0] if len(s) > 1 else "",
           "fuente": "Banco Central de Chile (vía mindicador.cl)", "t": [x[0] for x in s], "c": [x[1] for x in s]}
    try:  # contraste con una segunda fuente independiente
        s2 = dict(serie("https://findic.cl/api", cod))
        if f in s2:
            out["contraste"] = {"fuente": "findic.cl", "valor": s2[f], "difPct": round((s2[f] / v - 1) * 100, 4)}
            out["contraste"]["serie"] = contrastar(dict(s), s2)
    except Exception as e:  # noqa: BLE001
        out["contraste"] = {"fuente": "findic.cl", "error": str(e)[:80]}
    return out


def mercado(sym):
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(sym)
           + "?range=1d&interval=5m")
    res = leer(url)["chart"]["result"][0]
    m = res["meta"]
    p = m.get("regularMarketPrice")
    if not p:
        raise ValueError("sin precio")
    cl = [x for x in ((res.get("indicators", {}).get("quote") or [{}])[0].get("close") or []) if x]
    return {"valor": round(float(p), 6), "ant": round(float(m.get("chartPreviousClose") or m.get("previousClose") or 0), 6),
            "ts": int(m.get("regularMarketTime") or time.time()), "c": [round(x, 6) for x in cl[-80:]], "simbolo": sym}


def macro(cod):
    """Serie mensual (o diaria, la TPM) de los últimos ~3 años, con contraste findic.cl."""
    a = datetime.now(timezone.utc).year
    hoy = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    m = {}
    for y in (a - 3, a - 2, a - 1, a):
        try:
            m.update(dict(serie(f"https://mindicador.cl/api/{cod}", str(y))))
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.4)
    try:  # el endpoint general a veces trae meses más nuevos que el anual
        m.update(dict(serie("https://mindicador.cl/api", cod)))
    except Exception:  # noqa: BLE001
        pass
    s_orig = {k[:7] for k in m}
    deriv = {}
    if cod == "ipc":
        # La UF del día 10 del mes m+1 al 9 del m+2 crece exactamente el IPC del mes m (Banco Central).
        # Sirve para llenar meses que mindicador aún no publica y para contrastar.
        uf = {}
        for y in (a - 2, a - 1, a):
            try:
                uf.update(dict(serie("https://mindicador.cl/api/uf", str(y))))
            except Exception:  # noqa: BLE001
                pass
            time.sleep(0.4)
        for f9 in sorted(k for k in uf if k.endswith("-09")):
            y, mo = int(f9[:4]), int(f9[5:7])
            ym, mm_ = (y, mo - 1) if mo > 1 else (y - 1, 12)
            prev = f"{ym}-{mm_:02d}-09"
            if prev in uf:
                y2, m2 = (ym, mm_ - 1) if mm_ > 1 else (ym - 1, 12)
                deriv[f"{y2}-{m2:02d}-01"] = round((uf[f9] / uf[prev] - 1) * 100, 1)
        for f, v in deriv.items():
            if f[:7] not in {k[:7] for k in m} and f <= hoy:
                m[f] = v
    t = [f for f in sorted(m) if f <= hoy]
    if len(t) < 6:
        raise ValueError("pocos datos")
    if cod == "tpm":  # diaria: un punto por cambio (más el último día)
        tt = [f for i, f in enumerate(t) if i == 0 or m[f] != m[t[i - 1]]]
        if tt[-1] != t[-1]:
            tt.append(t[-1])
        t = tt
    out = {"valor": m[t[-1]], "fecha": t[-1], "ant": m[t[-2]], "fechaAnt": t[-2], "t": t, "c": [m[f] for f in t],
           "fuente": ("INE (meses recientes calculados desde la UF oficial)" if cod == "ipc" and any(f in deriv and f[:7] not in s_orig for f in t[-3:]) else "INE" if cod in ("ipc", "tasa_desempleo") else "Banco Central de Chile") + " (vía mindicador.cl)"}
    if cod == "ipc" and len(t) >= 12:
        # Inflación 12 meses: el INE la calcula con el índice; componer los IPC mensuales (redondeados)
        # puede diferir unas décimas. Se toma la cifra del INE informada en prensa y se exige que cuadre.
        v = 1.0
        for f in t[-12:]:
            v *= 1 + m[f] / 100
        comp = round((v - 1) * 100, 2)
        out["anual"] = {"mes": t[-1], "compuesto": comp}
        try:
            r = ipc12_prensa(t[-1], comp)
            if r:
                out["anual"].update(r)
        except Exception as e:  # noqa: BLE001
            out["anual"]["error"] = str(e)[:100]
    s2 = {}
    for y in (a - 1, a):
        try:
            s2.update(dict(serie(f"https://findic.cl/api/{cod}", str(y))))
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.4)
    if not s2:
        try:
            s2 = dict(serie("https://findic.cl/api", cod))
        except Exception:  # noqa: BLE001
            s2 = {}
    # por mes (las fechas pueden venir con distinto día)
    mm = {f[:7]: m[f] for f in t}
    s2m = {f[:7]: v for f, v in s2.items()} if cod != "tpm" else s2
    base = mm if cod != "tpm" else {f: m[f] for f in m}
    com = [k for k in base if k in s2m]
    if com:
        dif = max(abs(s2m[k] - base[k]) for k in com)  # puntos (son tasas en %)
        out["contraste"] = {"fuente": "findic.cl", "n": len(com), "maxDifPts": round(dif, 4), "hasta": max(com)}
    else:
        out["contraste"] = {"fuente": "findic.cl", "n": 0}
    if deriv:
        com = [f for f in t if f[:7] in s_orig and f in deriv]
        if com:
            out["contrasteUF"] = {"n": len(com), "maxDifPts": round(max(abs(deriv[f] - m[f]) for f in com), 2)}
    return out


MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]


def ipc12_prensa(mes, comp):
    """Busca en prensa (Google News) la inflación 12 meses que informó el INE para `mes` (AAAA-MM-01)."""
    nom = MESES[int(mes[5:7]) - 1]
    q = f'IPC {nom} INE "12 meses" when:45d'
    url = "https://news.google.com/rss/search?q=" + urllib.parse.quote(q) + "&hl=es-419&gl=CL&ceid=CL:es-419"
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        raiz = ET.fromstring(r.read())
    votos = {}
    pat = re.compile(r"(\d{1,2}[,.]\d)\s*%[^.]{0,40}?(?:12|doce) meses|(?:12|doce) meses[^.]{0,30}?(\d{1,2}[,.]\d)\s*%", re.I)
    for it in raiz.iter("item"):
        tit = it.findtext("title") or ""
        if nom not in tit.lower():
            continue
        mt = pat.search(tit)
        if not mt:
            continue
        v = float((mt.group(1) or mt.group(2)).replace(",", "."))
        if abs(v - comp) > 0.5:  # no cuadra con los IPC mensuales: se descarta
            continue
        x = votos.setdefault(v, {"n": 0, "titular": re.sub(r"\s+", " ", tit).strip(), "url": it.findtext("link") or "",
                                  "medio": (it.findtext("source") or "").strip()})
        x["n"] += 1
    if not votos:
        return None
    v, x = max(votos.items(), key=lambda kv: kv[1]["n"])
    return {"valor": v, "fuente": "INE (informado en prensa)", "titular": x["titular"], "url": x["url"],
            "medio": x["medio"], "nTitulares": x["n"]}


def yahoo_hist(sym, rango="6mo"):
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(sym)
           + f"?range={rango}&interval=1d")
    res = leer(url)["chart"]["result"][0]
    ts = res.get("timestamp") or []
    cl = (res.get("indicators", {}).get("quote") or [{}])[0].get("close") or []
    d = {}
    for x, c in zip(ts, cl):
        if c:
            # +8 h: la sesión de futuros abre la tarde anterior (hora de Nueva York)
            d[datetime.fromtimestamp(x + 8 * 3600, timezone.utc).strftime("%Y-%m-%d")] = round(float(c), 4)
    return d


def fred(sid, dias=200):
    desde = (datetime.now(timezone.utc) - timedelta(days=dias)).strftime("%Y-%m-%d")
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={sid}&cosd={desde}"
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        txt = r.read().decode("utf-8", "replace")
    d = {}
    for row in csv.reader(io.StringIO(txt)):
        if len(row) >= 2 and re.match(r"\d{4}-\d\d-\d\d$", row[0]):
            try:
                d[row[0]] = float(row[1])
            except ValueError:
                pass
    return d


def findic_ipsa():
    a = datetime.now(timezone.utc).year
    d = {}
    for y in (a - 1, a):
        try:
            d.update(dict(serie("https://findic.cl/api/ipsa", str(y))))
        except Exception:  # noqa: BLE001
            pass
    return d


def hist_mercado(sym, ref):
    if ref == "ipsa":  # cierre oficial de la Bolsa (findic); Yahoo como contraste si responde
        f = findic_ipsa()
        t = sorted(f)[-130:]
        if len(t) < 20:
            raise ValueError("IPSA corto")
        out = {"t": t, "c": [f[k] for k in t], "fuente": "findic.cl (cierre Bolsa de Santiago)"}
        try:
            y = yahoo_hist(sym)
            com = [k for k in t if k in y]
            difs = sorted(abs(y[k] / f[k] - 1) * 100 for k in com)
            out["contraste"] = {"fuente": "Yahoo Finance", "n": len(com), "maxDifPct": round(difs[-1], 3),
                                "medDifPct": round(difs[len(difs) // 2], 3), "hasta": max(com)}
        except Exception as e:  # noqa: BLE001
            out["contraste"] = {"fuente": "Yahoo Finance", "n": 0, "error": str(e)[:80]}
        return out
    y = yahoo_hist(sym)
    t = sorted(y)
    if len(t) < 20:
        raise ValueError("historia corta")
    out = {"t": t, "c": [y[f] for f in t], "simbolo": sym}
    try:
        if ref == "ipsa":
            s2, nom = findic_ipsa(), "findic.cl (cierre Bolsa de Santiago)"
        elif ref == "cobre":
            s2, nom = dict(serie("https://mindicador.cl/api", "libra_cobre")), "Banco Central (precio Bolsa de Metales de Londres)"
        else:
            s2, nom = fred(ref[5:]), "EIA, gobierno de EE.UU. (vía FRED)"
        com = [f for f in t if f in s2 and s2[f]]
        if com:
            difs = sorted(abs(y[f] / s2[f] - 1) * 100 for f in com)
            out["contraste"] = {"fuente": nom, "n": len(com), "maxDifPct": round(difs[-1], 3),
                                "medDifPct": round(difs[len(difs) // 2], 3), "hasta": max(com)}
        else:
            out["contraste"] = {"fuente": nom, "n": 0}
    except Exception as e:  # noqa: BLE001
        out["contraste"] = {"fuente": ref, "n": 0, "error": str(e)[:80]}
    return out


def ormuz(dias=10):
    """Titulares recientes sobre el estrecho de Ormuz y el petróleo (Google News, prensa en español)."""
    q = f'(Ormuz OR "estrecho de Ormuz") petróleo when:{dias}d'
    url = "https://news.google.com/rss/search?q=" + urllib.parse.quote(q) + "&hl=es-419&gl=CL&ceid=CL:es-419"
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        raiz = ET.fromstring(r.read())
    out, vistos = [], set()
    for it in raiz.iter("item"):
        tit = re.sub(r"\s+", " ", it.findtext("title") or "").strip()
        k = re.sub(r"\W", "", tit.lower())[:60]
        if not tit or k in vistos:
            continue
        vistos.add(k)
        try:
            f = parsedate_to_datetime(it.findtext("pubDate")).strftime("%Y-%m-%d")
        except Exception:  # noqa: BLE001
            continue
        out.append({"titulo": tit, "fuente": (it.findtext("source") or "Prensa").strip(), "fecha": f,
                    "url": it.findtext("link") or ""})
    out.sort(key=lambda x: x["fecha"], reverse=True)
    return out[:6]


def main():
    ruta = RAIZ / "indicadores.json"
    previo = {}
    if ruta.exists():
        try:
            previo = json.loads(ruta.read_text(encoding="utf-8"))
        except ValueError:
            pass
    of, me, err = {}, {}, []
    for c in OFICIALES:
        try:
            of[c] = oficial(c)
        except Exception as e:  # noqa: BLE001
            err.append(f"{c}: {e}")
            if c in previo.get("oficial", {}):
                of[c] = previo["oficial"][c]
        time.sleep(0.5)
    for c, sym in MERCADO.items():
        try:
            me[c] = mercado(sym)
        except Exception as e:  # noqa: BLE001
            err.append(f"{sym}: {e}")
            if c in previo.get("mercado", {}):
                me[c] = previo["mercado"][c]
        time.sleep(0.5)
    uh = previo.get("ufHist")
    try:  # historia de la UF (año anterior y actual) para la rentabilidad real
        a = datetime.now(timezone.utc).year
        m = {}
        for y in (a - 1, a):
            m.update(dict(serie("https://mindicador.cl/api/uf", str(y))))
            time.sleep(0.5)
        if len(m) > 30:
            t = sorted(m)
            uh = {"t": t, "c": [m[k] for k in t]}
    except Exception as e:  # noqa: BLE001
        err.append(f"ufHist: {e}")
    hi = dict(previo.get("hist") or {})
    for c in ("dolar", "euro"):  # histórico diario para el detalle de cada tarjeta
        try:
            hi[c] = historia(c)
        except Exception as e:  # noqa: BLE001
            err.append(f"hist {c}: {e}")
    ma = dict(previo.get("macro") or {})
    for c in MACRO:
        try:
            ma[c] = macro(c)
            pa = ((previo.get("macro") or {}).get(c) or {}).get("anual") or {}
            na = ma[c].get("anual")
            if na and "valor" not in na and pa.get("valor") is not None and pa.get("mes") == na.get("mes"):
                ma[c]["anual"] = pa  # conserva la cifra del INE ya encontrada para ese mes
        except Exception as e:  # noqa: BLE001
            err.append(f"macro {c}: {e}")
    hm = dict(previo.get("histMer") or {})
    for c, (sym, ref) in HIST_MER.items():
        try:
            hm[c] = hist_mercado(sym, ref)
        except Exception as e:  # noqa: BLE001
            err.append(f"histMer {c}: {e}")
        time.sleep(0.4)
    try:
        j = fred(JET)
        if len(j) > 10:
            t = sorted(j)
            hm["jet"] = {"t": t, "c": [j[f] for f in t], "fuente": "EIA, gobierno de EE.UU. (vía FRED)"}
    except Exception as e:  # noqa: BLE001
        err.append(f"jet: {e}")
    oz = previo.get("ormuz") or []
    try:
        oz = ormuz() or oz
    except Exception as e:  # noqa: BLE001
        err.append(f"ormuz: {e}")
    if not of and not me:
        print("Sin datos:", *err, sep="\n", file=sys.stderr)
        return 1
    if (of == previo.get("oficial") and me == previo.get("mercado") and uh == previo.get("ufHist") and hi == previo.get("hist")
            and ma == previo.get("macro") and hm == previo.get("histMer") and oz == previo.get("ormuz")):
        print("Sin cambios.")
        return 0
    ruta.write_text(json.dumps({
        "actualizado": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "oficial": of, "mercado": me, "ufHist": uh, "hist": hi,
        "macro": ma, "histMer": hm, "ormuz": oz,
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(of)} oficiales, {len(me)} de mercado.", *err, sep="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

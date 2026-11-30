#!/usr/bin/env python3
"""Dividendos de TODA la bolsa chilena -> dividendos.json (lo usa la app para cualquier acción).

Fuente: registro de dividendos de la Bolsa de Santiago, leído desde findata.cl (que lo publica completo
y en una sola página; la consulta directa a la Bolsa rechaza a los servidores automáticos).
- Página de mercado: todos los dividendos anunciados por pagar + los últimos pagados, de todas las empresas.
- Página por empresa: historia completa, solo para las acciones de la cartera (EMPRESAS de noticias.py + tickers.txt).
Lo nuevo se suma a lo que ya había (nunca se borra), así se arma la historia de 12 meses de cualquier acción.
Solo biblioteca estándar + curl.
"""
import html as H
import json, re, subprocess, sys, time
from datetime import datetime, timedelta, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SALIDA = RAIZ / "dividendos.json"
CL = timezone(timedelta(hours=-3))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
BASE = "https://findata.cl/calendario/dividendos"
# Nombre en findata -> nemotécnico de la Bolsa, cuando no coinciden (findata no siempre lo informa).
ALIAS = {"aguas": "AGUAS-A", "latam": "LTM", "enel": "ENELCHILE", "enelgx": "ENELGXCH", "enelam": "ENELAM",
         "conchaytoro": "CONCHATORO", "naturgy": "NTGCLGAS", "afphabitat": "HABITAT", "afpcapital": "CAPITAL",
         "afpcuprum": "CUPRUM", "afpprovida": "PROVIDA", "afpplanvital": "PLANVITAL", "embonor": "EMBONOR-B",
         "andina": "ANDINA-B", "andina_a": "ANDINA-A", "sqm": "SQM-B", "sqm_a": "SQM-A", "copec": "COPEC",
         "cencosud": "CENCOSUD", "cencomall": "CENCOMALL", "parauco": "PARAUCO", "quinenco": "QUINENCO",
         "santander": "BSANTANDER", "itau": "ITAUCL", "bci": "BCI", "bancochile": "CHILE", "smu": "SMU",
         "salfacorp": "SALFACORP", "hites": "HITES", "ripley": "RIPLEY", "socovesa": "SOCOVESA", "sk": "SK",
         "vapores": "VAPORES", "cmpc": "CMPC", "colbun": "COLBUN", "ecl": "ECL", "engie": "ECL", "iansa": "IANSA",
         "concha": "CONCHATORO", "camanchaca": "CAMANCHACA", "masisa": "MASISA"}
MESES = {m: i + 1 for i, m in enumerate(["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"])}


def get(url):
    r = subprocess.run(["curl", "-sSL", "--compressed", "-m", "40", "-A", UA, "-w", "\n%{http_code}", url],
                       capture_output=True, text=True)
    cuerpo, _, cod = r.stdout.rpartition("\n")
    return int(cod or 0), cuerpo


def num(s):
    s = s.replace("US$", "").replace("$", "").replace(".", "").replace(",", ".").strip()
    try:
        return float(s)
    except ValueError:
        return 0.0


def mes(txt):
    t = txt.lower().strip()[:3]
    return MESES.get(t, 0)


def empresas(html):
    """slug -> nemo, desde la lista de empresas que trae la página."""
    out = {}
    for m in re.finditer(r'\\"symbol\\":\\"([^"\\]+)\\",\\"name\\":\\"[^"\\]*\\",\\"nemo\\":(null|\\"([^"\\]+)\\")', html):
        out[m.group(1)] = ALIAS.get(m.group(1)) or (m.group(3) or m.group(1)).upper()
    for k, v in ALIAS.items():
        out.setdefault(k, v)
    return out


def leer(html, nemo_fijo=None, slugs=None):
    """Recorre títulos (mes/año) y filas <li> en orden y devuelve [(nemo, dividendo)]."""
    slugs = slugs or {}
    anio, mes_tit, out = 0, 0, []
    for m in re.finditer(r"<h[23][^>]*>(.*?)</h[23]>|<li>(.*?)</li>", html, re.S):
        if m.group(1) is not None:
            t = H.unescape(re.sub(r"<[^>]+>", " ", m.group(1)))
            y = re.search(r"(20\d\d)", t)
            if y:
                anio, mes_tit = int(y.group(1)), mes(t.split()[0]) if not t.strip().startswith("20") else 0
            continue
        li = m.group(2)
        if anio == 0:
            continue
        partes = [H.unescape(p).strip() for p in re.split(r"<[^>]+>", li.replace("<!-- -->", ""))]
        partes = [p for p in partes if p]
        if not partes or not partes[0].isdigit():
            continue
        dia = int(partes[0])
        mm = mes(partes[1]) if len(partes) > 1 and mes(partes[1]) and len(partes[1]) <= 4 else mes_tit
        if not mm:
            continue
        cls = next((p for p in partes if re.match(r"(Provisorio|Definitivo|Adicional|Eventual)", p)), "")
        lim = next((p for p in partes if re.match(r"(compra hasta el|había que tenerla al)", p)), "")
        usd = next((p for p in partes if p.startswith("US$")), "")
        clp = next((p for p in partes if p.startswith("$")), "")
        por_fijar = any("por fijar" in p for p in partes)
        if clp and not por_fijar:
            monto, mon = num(clp), "CLP"
        elif usd:
            monto, mon = num(usd), "USD"
        else:
            continue
        if monto <= 0:
            continue
        pago = f"{anio}-{mm:02d}-{dia:02d}"
        limite = ""
        ml = re.search(r"(\d{1,2})\s+([a-z]{3,4})", lim)
        if ml and mes(ml.group(2)):
            lm = mes(ml.group(2))
            limite = f"{anio - (1 if lm > mm else 0)}-{lm:02d}-{int(ml.group(1)):02d}"
        nemo = nemo_fijo
        ns = re.search(r'title="Nemotécnico[^"]*"[^>]*>([^<]+)<', li)
        if ns:
            nemo = ns.group(1).strip().upper()
        elif not nemo:
            sl = re.search(r'href="/calendario/dividendos/([^"]+)"', li)
            if not sl:
                continue
            nemo = slugs.get(sl.group(1)) or ALIAS.get(sl.group(1)) or sl.group(1).upper()
        c = cls.lower().split("/")[0]
        out.append((nemo, {"pago": pago, "limite": limite, "monto": round(monto, 6), "moneda": mon, "clase": c}))
    return out


def sumar(tickers, nemo, d):
    L = tickers.setdefault(nemo, [])
    for i, x in enumerate(L):
        if x["pago"] == d["pago"] and x["clase"] == d["clase"]:
            dif = abs(x["monto"] - d["monto"])
            if x["moneda"] == d["moneda"] and dif > 0.006 and dif / d["monto"] > 0.02:  # findata redondea a 2 decimales
                continue  # dos dividendos distintos el mismo día
            if x["moneda"] == "USD" and d["moneda"] == "CLP":
                L[i] = dict(d, usd=x["monto"])  # ya pagado: queda el monto en pesos que llegó a la cuenta
            return False
    L.append(d)
    return True


def cartera():
    tks = set()
    try:
        txt = (RAIZ / "scripts" / "noticias.py").read_text(encoding="utf-8")
        tks |= set(re.findall(r'^\s+"([A-Z0-9\-]+)":\s+\{"rut"', txt, re.M))
    except Exception:
        pass
    try:
        for l in (RAIZ / "tickers.txt").read_text(encoding="utf-8").splitlines():
            l = l.strip()
            if l and not l.startswith("#"):
                tks.add(l.upper())
    except Exception:
        pass
    return tks


def main():
    hoy = datetime.now(CL)
    prev = {}
    if SALIDA.exists():
        try:
            prev = json.loads(SALIDA.read_text(encoding="utf-8"))
        except Exception:
            prev = {}
    tickers = prev.get("tickers", {})
    for slug, nemo in ALIAS.items():  # corrige claves guardadas con el nombre de findata
        if slug.upper() in tickers and slug.upper() != nemo:
            for d in tickers.pop(slug.upper()):
                sumar(tickers, nemo, d)
    cod, html = get(BASE)
    print("Mercado: HTTP", cod, len(html), "bytes")
    if cod != 200:
        print("! No pude leer el registro de dividendos; se conserva el archivo anterior.")
        return
    slugs = empresas(html)
    filas = leer(html, slugs=slugs)
    nuevos = sum(sumar(tickers, n, d) for n, d in filas)
    print(f"Mercado: {len(filas)} dividendos leídos, {nuevos} nuevos, {len(slugs)} empresas en la lista")
    inv = {}
    for s, n in slugs.items():
        inv.setdefault(n, s)
    for tk in sorted(cartera()):
        slug = inv.get(tk) or tk.lower()
        cod, h = get(f"{BASE}/{slug}")
        if cod != 200:
            print(f"  {tk}: sin página ({cod})")
            continue
        f = leer(h, nemo_fijo=tk)
        n = sum(sumar(tickers, tk, d) for _, d in f)
        print(f"  {tk} ({slug}): {len(f)} pagos en su historia, {n} nuevos")
        time.sleep(1)
    corte = (hoy - timedelta(days=3 * 366)).strftime("%Y-%m-%d")
    for k in list(tickers):
        tickers[k] = sorted([d for d in tickers[k] if d["pago"] >= corte], key=lambda d: d["pago"], reverse=True)
        if not tickers[k]:
            del tickers[k]
    if len(tickers) < 5:
        print("! Muy pocos datos; se conserva el archivo anterior.")
        return
    SALIDA.write_text(json.dumps({
        "actualizado": hoy.strftime("%Y-%m-%d %H:%M"),
        "fuente": "Registro de dividendos de la Bolsa de Santiago (vía findata.cl) + hechos esenciales CMF",
        "tickers": dict(sorted(tickers.items()))}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(tickers)} acciones con dividendos")


if __name__ == "__main__":
    main()

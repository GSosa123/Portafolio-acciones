#!/usr/bin/env python3
"""Dividendos de TODA la bolsa chilena (registro oficial de la Bolsa de Santiago) -> dividendos.json.

La app usa este archivo para cualquier acción (cartera o "En estudio"):
- dividendo de los últimos 12 meses (incluye los ya anunciados con pago futuro),
- rentabilidad por dividendo y valoración,
- lista de pagos con fecha en la nota de valoración y en la Agenda.

Ventana: pagos desde hace ~15 meses hasta 1 año hacia adelante.
Si la Bolsa no responde, se conserva el archivo anterior (nunca se borra lo que había).
Solo biblioteca estándar + curl.
"""
import json, re, subprocess, sys, tempfile, os
from datetime import datetime, timedelta, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SALIDA = RAIZ / "dividendos.json"
CL = timezone(timedelta(hours=-3))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
BASE = "https://www.bolsadesantiago.com"


def curl(url, data=None, cookies=None, extra=()):
    cmd = ["curl", "-sSL", "--compressed", "-m", "40", "-A", UA, "-w", "\n%{http_code}",
           "-H", "Accept: application/json, text/plain, */*", "-H", "Accept-Language: es-CL,es;q=0.9",
           "-H", "Origin: " + BASE, "-H", "Referer: " + BASE + "/dividendos"]
    if cookies:
        cmd += ["-b", cookies, "-c", cookies]
    for h in extra:
        cmd += ["-H", h]
    if data is not None:
        cmd += ["-H", "Content-Type: application/json;charset=UTF-8", "--data-binary", json.dumps(data)]
    cmd.append(url)
    r = subprocess.run(cmd, capture_output=True, text=True)
    cuerpo, _, cod = r.stdout.rpartition("\n")
    return int(cod or 0), cuerpo


def csrf(cookies):
    """La web de la Bolsa pide un token anti-falsificación para sus consultas internas."""
    curl(BASE + "/dividendos", cookies=cookies)
    cod, txt = curl(BASE + "/api/Securities/csrfToken", cookies=cookies)
    try:
        return json.loads(txt).get("csrf") or ""
    except Exception:
        m = re.search(r"_csrf\s+(\S+)", open(cookies).read()) if os.path.exists(cookies) else None
        return m.group(1) if m else ""


def num(v):
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v or "").strip()
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return 0.0


def fecha(v):
    s = str(v or "")[:19]
    for f in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y%m%d"):
        try:
            return datetime.strptime(s[:len(datetime.now().strftime(f))], f).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return ""


def campo(r, *claves):
    """Busca un campo por nombre aproximado (la Bolsa ha cambiado nombres de columnas)."""
    low = {k.lower(): v for k, v in r.items()}
    for c in claves:
        if c in low and low[c] not in (None, ""):
            return low[c]
    for c in claves:
        for k, v in low.items():
            if c in k and v not in (None, ""):
                return v
    return None


def clase(txt):
    t = str(txt or "").lower()
    for k in ("provisorio", "definitivo", "adicional", "eventual"):
        if k in t:
            return k
    return t[:20]


def bajar(desde, hasta):
    with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as f:
        cookies = f.name
    tok = csrf(cookies)
    extra = ["X-CSRF-Token: " + tok] if tok else []
    cuerpo = {"fec_pagoini": desde, "fec_pagofin": hasta}
    for intento in (dict(cuerpo, nemo=""), cuerpo):
        cod, txt = curl(BASE + "/api/RV_ResumenMercado/getDividendos", data=intento, cookies=cookies, extra=extra)
        print(f"Bolsa getDividendos {intento} -> HTTP {cod}, {len(txt)} bytes")
        if cod != 200:
            print("  respuesta:", txt[:300])
            continue
        try:
            j = json.loads(txt)
        except Exception:
            print("  no es JSON:", txt[:300])
            continue
        filas = j if isinstance(j, list) else next((v for v in j.values() if isinstance(v, list)), [])
        if filas:
            print("  campos:", sorted(filas[0].keys()))
            print("  ejemplo:", json.dumps(filas[0], ensure_ascii=False)[:400])
            return filas
    return []


def main():
    hoy = datetime.now(CL)
    desde = (hoy - timedelta(days=460)).strftime("%Y-%m-%d")
    hasta = (hoy + timedelta(days=366)).strftime("%Y-%m-%d")
    prev = {}
    if SALIDA.exists():
        try:
            prev = json.loads(SALIDA.read_text(encoding="utf-8"))
        except Exception:
            prev = {}
    filas = []
    try:
        filas = bajar(desde, hasta)
    except Exception as e:
        print("! Bolsa:", e)
    tickers = {}
    for r in filas:
        nemo = str(campo(r, "nemo", "nemotecnico") or "").strip().upper()
        pago = fecha(campo(r, "fec_pago", "fecha_pago", "pago"))
        monto = num(campo(r, "val_acc", "valor_accion", "pago_accion", "monto", "valor"))
        if not nemo or not pago or monto <= 0:
            continue
        mon = str(campo(r, "moneda", "mon") or "$").upper()
        d = {"pago": pago, "limite": fecha(campo(r, "fec_lim", "fecha_limite", "limite")),
             "monto": round(monto, 6), "moneda": "USD" if ("US" in mon or "DOL" in mon) else "CLP",
             "clase": clase(campo(r, "descrip_vc", "tipo", "descripcion", "clase"))}
        tickers.setdefault(nemo, [])
        if d not in tickers[nemo]:
            tickers[nemo].append(d)
    if len(tickers) < 5:
        print(f"! La Bolsa entregó {len(tickers)} acciones: se conserva el archivo anterior.")
        sys.exit(0)
    for v in tickers.values():
        v.sort(key=lambda d: d["pago"], reverse=True)
    SALIDA.write_text(json.dumps({
        "actualizado": hoy.strftime("%Y-%m-%d %H:%M"),
        "fuente": "Bolsa de Santiago (registro oficial de dividendos)",
        "tickers": dict(sorted(tickers.items()))}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(tickers)} acciones con dividendos entre {desde} y {hasta}")




def sonda():
    cod, txt = curl("https://findata.cl/calendario/dividendos")
    print("findata HTTP", cod, len(txt))
    for pat in ['"nemo', 'nemo\\"', 'ANDINA-B', 'colbun', '__NEXT_DATA__', 'self.__next_f']:
        i = txt.find(pat)
        print("==", pat, i, txt[max(0, i - 200):i + 400].replace("\n", " ") if i >= 0 else "")
    cod, txt = curl("https://findata.cl/calendario/dividendos/colbun")
    i = txt.find("0,00781"); j = txt.find("00781")
    print("colbun HTTP", cod, i, j, txt[max(0, j - 600):j + 300].replace("\n", " ") if j >= 0 else "")


if __name__ == "__main__":
    sonda() if "--sonda" in sys.argv else main()

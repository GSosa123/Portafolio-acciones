#!/usr/bin/env python3
"""Revisa hechos esenciales (CMF) y noticias de prensa de las acciones de la cartera
y los deja en noticias.json para que index.html los muestre.

- Hechos esenciales: consulta pública de la CMF por RUT del emisor (últimos 30 días).
- Dividendos: si un hecho esencial habla de dividendo, lee su PDF (texto u OCR) y
  extrae monto por acción, fecha límite de registro y fecha de pago.
- Noticias: Google Noticias (RSS) por empresa, últimos 7 días, filtradas a lo relevante.
- Avisos: lo importante y nuevo se envía al celular por ntfy (variable NTFY_TOPIC).

Solo biblioteca estándar. pdftotext / tesseract se usan si están instalados.
"""
import html as H
import json, os, re, subprocess, sys, tempfile, time, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SALIDA = RAIZ / "noticias.json"
CL = timezone(timedelta(hours=-3))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}

# RUT (sin DV) y cómo buscarla en prensa. Agrega aquí nuevas acciones de la cartera.
EMPRESAS = {
    "CHILE":    {"rut": "97004000", "nemo": "CHILE", "nombre": "Banco de Chile", "q": '"Banco de Chile"'},
    "ANDINA-B": {"rut": "91144000", "nemo": "ANDINA", "nombre": "Embotelladora Andina", "q": '"Embotelladora Andina" OR "Coca-Cola Andina"'},
    "COLBUN":   {"rut": "96505760", "nemo": "COLBUN", "nombre": "Colbún", "q": 'Colbún'},
    "LTM":      {"rut": "89862200", "nemo": "LTM", "nombre": "LATAM Airlines", "q": '"LATAM Airlines"'},
    "SCHWAGER": {"rut": "96766600", "nemo": "SCHWAGER", "nombre": "Schwager", "q": 'Schwager'},
    "AGUAS-A":  {"rut": "61808000", "nemo": "AGUAS-A", "nombre": "Aguas Andinas", "q": '"Aguas Andinas"'},
}

# Palabras que hacen "importante" una noticia de prensa (los hechos esenciales siempre lo son).
CLAVE = re.compile(
    r"dividend|utilidad|resultado|ganancia|p[ée]rdida|ebitda|fusi[óo]n|adquisici|compra de|venta de|"
    r"\bopa\b|aumento de capital|colocaci|emisi[óo]n de|bono|renuncia|gerente general|directorio|"
    r"junta de accionistas|clasificaci|rating|multa|sanci[óo]n|cmf|quiebra|reorganizaci|chapter|"
    r"huelga|licitaci|contrato|deterioro|provisi[óo]n|guidance|proyecci", re.I)
DESCARTE = re.compile(r"tradingview|investing\.com|precio objetivo|cotizaci[óo]n|gr[áa]fico", re.I)

MESES = {m: i + 1 for i, m in enumerate(
    "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split())}
MESES["setiembre"] = 9


def get(url, data=None, timeout=40, intentos=3):
    """Descarga con curl (la CMF rechaza clientes que no parecen navegador); reintenta si hay 429/5xx."""
    cmd = ["curl", "-sSL", "--compressed", "-m", str(timeout), "-A", UA["User-Agent"],
           "-H", "Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
           "-H", "Accept-Language: es-CL,es;q=0.9", "-w", "\n%{http_code}", url]
    if data is not None:
        cmd[1:1] = ["--data-binary", data.decode("latin-1"), "-H", "Referer: " + url]
    for k in range(intentos):
        r = subprocess.run(cmd, capture_output=True, timeout=timeout + 10)
        cuerpo, _, cod = r.stdout.rpartition(b"\n")
        if r.returncode == 0 and cod.strip() == b"200":
            return cuerpo
        err = f"HTTP {cod.decode().strip() or r.stderr.decode()[:80]}"
        if cod.strip() not in (b"429", b"500", b"502", b"503", b"504"):
            break
        time.sleep(8 * (k + 1))
    raise RuntimeError(err)


def limpio(s):
    s = re.sub(r"<[^>]+>", " ", s or "")
    return re.sub(r"\s+", " ", H.unescape(s)).strip()


def decodificar(b):
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return b.decode("latin-1", "replace")


# ---------------------------------------------------------------- CMF
CMF_URL = ("https://www.cmfchile.cl/institucional/mercados/entidad.php?mercado=V&rut={rut}"
           "&grupo=&tipoentidad=RVEMI&row=&vig=VI&control=svs&pestania=25")


def hechos_cmf(tk, emp, dias=30):
    url = CMF_URL.format(rut=emp["rut"])
    if not emp.get("razon"):
        g = decodificar(get(url))
        m = re.search(r'name=\s*"entidad"\s+value="([^"]*)"', g)
        emp["razon"] = m.group(1) if m else ""
    datos = urllib.parse.urlencode({
        "dd": "###", "mm": "###", "aa": "###", "dd2": "###", "mm2": "###", "aa2": "###",
        "dias": str(dias), "entidad": emp.get("razon", ""), "rut": emp["rut"] + " ", "formulario": "1"}).encode()
    h = decodificar(get(url, datos))
    fin = h.find("end inc/hechos_e.php")
    ini = h.rfind("<table", 0, fin) if fin > 0 else -1
    if ini < 0:
        return []  # sin hechos en el período
    cuerpo = h[ini:fin]
    out = []
    for fila in re.findall(r"<tr[^>]*>(.*?)</tr>", cuerpo, re.S | re.I):
        celdas = re.findall(r"<td[^>]*>(.*?)</td>", fila, re.S | re.I)
        if len(celdas) < 2:
            continue
        txt = [limpio(c) for c in celdas]
        m = next((re.search(r"(\d{2})/(\d{2})/(\d{4})", t) for t in txt if re.search(r"\d{2}/\d{2}/\d{4}", t)), None)
        if not m:
            continue
        fecha = f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
        link = re.search(r'href="([^"]+)"', fila)
        href = H.unescape(link.group(1)) if link else url
        if href.startswith("/"):
            href = "https://www.cmfchile.cl" + href
        materia = txt[-1] if txt[-1] and not re.fullmatch(r"[\d/ :\-]+", txt[-1]) else "Hecho esencial"
        out.append({"ticker": tk, "fuente": "CMF", "tipo": "Hecho esencial", "fecha": fecha,
                    "titulo": materia, "url": href, "importante": True})
    return out


# ---------------------------------------------------------------- PDF -> texto
PAGES = "https://gsosa123.github.io/Portafolio-acciones/"
CARPETA_HECHOS = RAIZ / "hechos"


def bajar_pdf(url):
    """Descarga el documento del hecho esencial. Devuelve bytes del PDF o None."""
    try:
        pdf = get(url, timeout=60)
    except Exception as e:
        print("  pdf no disponible:", e)
        return None
    if not pdf.startswith(b"%PDF"):
        # La CMF a veces entrega una página intermedia con el link real al PDF
        m = re.search(rb'href="([^"]+\.pdf[^"]*)"', pdf, re.I) or re.search(rb'(?:href|src)="([^"]*(?:ver_sgd|serdoc)[^"]*)"', pdf, re.I)
        if not m:
            return None
        u2 = urllib.parse.urljoin(url, H.unescape(m.group(1).decode("latin-1")))
        try:
            pdf = get(u2, timeout=60)
        except Exception:
            return None
    return pdf if pdf.startswith(b"%PDF") else None


def archivar(it, pdf):
    """Guarda una copia del PDF en el sitio de la app: el link de la CMF no abre fuera de su página."""
    import hashlib
    CARPETA_HECHOS.mkdir(exist_ok=True)
    nombre = f"{it['ticker']}_{it['fecha']}_{hashlib.sha1(pdf).hexdigest()[:8]}.pdf"
    (CARPETA_HECHOS / nombre).write_bytes(pdf)
    it["url_cmf"] = it.get("url_cmf") or it["url"]
    it["url"] = PAGES + "hechos/" + nombre
    it["archivo"] = nombre


def texto_pdf(pdf):
    if not pdf:
        return ""
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "doc.pdf"
        p.write_bytes(pdf)
        txt = ""
        try:
            txt = subprocess.run(["pdftotext", "-layout", str(p), "-"], capture_output=True, text=True, timeout=60).stdout
        except Exception:
            pass
        if len(txt.strip()) < 80:  # escaneado: OCR
            try:
                subprocess.run(["pdftoppm", "-r", "200", "-png", str(p), str(Path(d) / "pg")], timeout=120, check=True)
                for img in sorted(Path(d).glob("pg*.png")):
                    txt += subprocess.run(["tesseract", str(img), "-", "-l", "spa"], capture_output=True,
                                          text=True, timeout=120).stdout
            except Exception as e:
                print("  sin OCR:", e)
        return re.sub(r"-\s*\n\s*", "", txt)  # une palabras cortadas con guion


def fecha_es(s):
    m = re.search(r"(\d{1,2})\s+de\s+([a-záéíóú]+)\s+(?:de|del)\s+(\d{4})", s, re.I)
    if m and m.group(2).lower() in MESES:
        return f"{m.group(3)}-{MESES[m.group(2).lower()]:02d}-{int(m.group(1)):02d}"
    return ""


def num_es(s):
    return float(s.replace(".", "").replace(",", "."))


FERIADOS_FIJOS = {"01-01", "05-01", "05-21", "06-29", "08-15", "09-18", "09-19", "10-12", "10-31", "11-01", "12-08", "12-25"}


def habiles_antes(fecha, n):
    d = datetime.strptime(fecha, "%Y-%m-%d")
    while n:
        d -= timedelta(days=1)
        if d.weekday() < 5 and d.strftime("%m-%d") not in FERIADOS_FIJOS:
            n -= 1
    return d.strftime("%Y-%m-%d")


def leer_dividendo(texto, serie=""):
    """Extrae monto por acción, moneda, fecha de registro y de pago desde el texto del hecho esencial."""
    t = re.sub(r"\s+", " ", texto)
    d = {}
    pat = r"(US\$|USD|\$)\s*([\d.]+,\d+|\d+)\s*(?:\([^)]{0,60}\)\s*)?(?:por|por cada)\s+acci[óo]n(?:es)?(?:\s+de\s+la\s+serie\s+([AB]))?"
    cands = list(re.finditer(pat, t, re.I))
    m = next((c for c in cands if serie and (c.group(3) or "").upper() == serie), cands[0] if cands else None)
    if m:
        d["moneda"] = "USD" if "US" in m.group(1).upper() else "CLP"
        d["por_accion"] = num_es(m.group(2))
    m = re.search(r"(provisorio|definitivo|eventual|adicional)", t, re.I)
    if m:
        d["clase"] = m.group(1).lower()
    m = re.search(r"a partir del?\s*(?:d[íi]a\s*)?(.{0,40}?\d{4})", t, re.I)
    if m:
        d["pago"] = fecha_es(m.group(1))
    m = re.search(r"(?:inscritos|registrad)[^.]{0,120}?(?:medianoche|cierre)[^.]{0,30}?(\d{1,2}\s+de\s+[a-záéíóú]+\s+de\s+\d{4})", t, re.I)
    if m:
        d["registro"] = fecha_es(m.group(1))
    m = re.search(r"(quinto|5[°º]?)\s+d[íi]a\s+h[áa]bil\s+anterior", t, re.I)
    if m and d.get("pago") and not d.get("registro"):
        d["registro"] = habiles_antes(d["pago"], 5)
    return d if d.get("por_accion") else {}


# ---------------------------------------------------------------- Bolsa de Santiago
# Los BANCOS (Banco de Chile) no aparecen en la consulta de emisores de la CMF: informan sus hechos
# esenciales a la Bolsa. La Bolsa además los publica para todas las demás acciones, así que se usa
# como segunda fuente para todas.
BOLSA = "https://www.bolsadesantiago.com"
BOLSA_DOCS = "https://cibe.bolsadesantiago.com/Documentos"
# Trámites de rutina que no dicen nada al inversionista
RUTINA = re.compile(r"remite informes? para inversi|circular 1375|circular 995|bonos vigentes|ncg 277|"
                    r"recomendaciones a emisores|publicaci[óo]n de prensa", re.I)
GENERICO = re.compile(r"^hecho esencial de la sociedad\s*", re.I)
_cookies = None


def bolsa_post(ruta, cuerpo):
    """POST a la API pública de la Bolsa (la misma que usa su página): pide primero el token anti-CSRF."""
    global _cookies
    if _cookies is None:
        _cookies = tempfile.NamedTemporaryFile(delete=False, suffix=".txt").name
        subprocess.run(["curl", "-sSL", "--compressed", "-m", "40", "-A", UA["User-Agent"], "-c", _cookies, "-o", os.devnull,
                        BOLSA + "/resumen_instrumento/CHILE"], capture_output=True, timeout=50)
    base = ["curl", "-sSL", "--compressed", "-m", "40", "-A", UA["User-Agent"], "-b", _cookies, "-c", _cookies,
            "-H", "Referer: " + BOLSA + "/resumen_instrumento/CHILE", "-H", "Origin: " + BOLSA,
            "-H", "Accept: application/json, text/plain, */*", "-H", "Accept-Language: es-CL,es;q=0.9",
            "-w", "\n%{http_code}"]

    def correr(args):
        r = subprocess.run(base + args, capture_output=True, timeout=50)
        cuerpo_, _, cod = r.stdout.rpartition(b"\n")
        try:
            return json.loads(cuerpo_.decode("utf-8", "replace"))
        except ValueError:
            raise RuntimeError(f"Bolsa HTTP {cod.decode().strip()} {cuerpo_[:120]!r} {r.stderr[:80]!r}")

    tok = correr([BOLSA + "/api/Securities/csrfToken"]).get("csrf", "")
    return correr(["-H", "Content-Type: application/json;charset=UTF-8", "-H", "X-CSRF-Token: " + tok,
                   "--data-binary", json.dumps(cuerpo), BOLSA + "/api/" + ruta])


def limpiar_titulo_bolsa(t, nemo):
    t = re.sub(r"^\s*" + re.escape(nemo) + r"\s*:\s*", "", limpio(t))
    t = GENERICO.sub("", t).strip()
    t = re.sub(r"\s*Formulario N°\s*1 Pago de Dividendos, Circular N°\s*660 de la CMF\.?-?\s*$", "", t)
    if re.search(r"transacci[óo]n de sus acciones", t, re.I):
        art = re.search(r"Art[íi]culo (\d+)", t)
        t = "Relacionado informa compra o venta de acciones" + (f" (Art. {art.group(1)})" if art else "")
    return t or "Hecho esencial"


def hechos_bolsa(tk, emp, dias=120):
    nemo = emp.get("nemo") or tk
    d = bolsa_post("RV_ResumenMercado/getNoticiasNemo", {"Nemo": nemo, "Limit": 0, "OffSet": 0, "Texto": ""})
    corte = (datetime.now(CL) - timedelta(days=dias)).strftime("%Y-%m-%d")
    out = []
    for x in d.get("listaResult") or []:
        fecha = str(x.get("Fecha", ""))[:10]
        titulo = limpio(x.get("Titulo", ""))
        if not re.fullmatch(r"\d{4}-\d\d-\d\d", fecha) or fecha < corte or RUTINA.search(titulo):
            continue
        m = re.search(r'href="([^"]+)"', H.unescape(x.get("Url") or ""))
        if not m:
            continue
        doc = m.group(1)
        url = doc if doc.startswith("http") else BOLSA_DOCS + doc
        tit = limpiar_titulo_bolsa(titulo, nemo)
        out.append({"ticker": tk, "fuente": "Bolsa", "tipo": "Hecho esencial", "fecha": fecha, "titulo": tit,
                    "generico": tit == "Hecho esencial", "url": url, "doc": doc.rsplit("/", 1)[-1], "importante": True})
    return out


def duplicado_bolsa(it, existentes):
    """El mismo hecho ya llegó por la CMF (o el aviso de dividendo repite el hecho esencial de esos días)."""
    d0 = datetime.strptime(it["fecha"], "%Y-%m-%d")
    for e in existentes:
        if e.get("ticker") != it["ticker"] or e.get("tipo") != "Hecho esencial" or e is it:
            continue
        try:
            dd = abs((datetime.strptime(e["fecha"], "%Y-%m-%d") - d0).days)
        except Exception:
            continue
        if e.get("fuente") == "CMF" and dd <= 1 and (e["titulo"].lower() in it["titulo"].lower() or it.get("generico")):
            return True
        if it.get("generico") and dd == 0 and not e.get("generico"):
            return True  # la Bolsa sube el mismo hecho dos veces: con título genérico y con el texto
        if dd <= 3 and re.search(r"dividend", it["titulo"], re.I) and re.search(r"dividend", e["titulo"], re.I):
            return True
    return False


def resumir(texto):
    """Una línea con lo que dice realmente el hecho esencial (para títulos genéricos)."""
    t = re.sub(r"\s+", " ", texto or "")
    m = re.search(r"(?:lo siguiente|Hecho Esencial(?: respecto de esta institución)?(?: lo siguiente)?)\s*[:,]?\s*(?:que\s+)?(.+?)(?:Saluda|Sin otro particular|Atentamente|$)", t, re.I)
    cuerpo = (m.group(1) if m else t).strip()
    b = re.search(r"Bonos? Serie ([A-Z0-9]+).{0,120}?monto total de (UF|US\$|\$)\s*([\d.]+(?:,\d+)?).{0,120}?tasa promedio de colocaci[óo]n de ([\d,]+%)", cuerpo, re.I)
    if b:
        series = re.findall(r"Bonos? Serie ([A-Z0-9]+)", cuerpo, re.I)
        montos = re.findall(r"monto total de (UF|US\$|\$)\s*([\d.]+(?:,\d+)?)", cuerpo, re.I)
        if len(series) > 1 and len(montos) == len(series):
            return "Colocó bonos: " + "; ".join(f"Serie {s} por {mo} {v}" for s, (mo, v) in zip(series, montos))
        return f"Colocó bonos Serie {b.group(1)} por {b.group(2)} {b.group(3)} a una tasa de {b.group(4)}"
    cuerpo = re.sub(r"^(?:con fecha (?:de )?hoy,?\s*)?(?:\d{1,2} de [a-záéíóú]+ de \d{4},?\s*)?", "", cuerpo, flags=re.I)
    frase = re.split(r"(?<=[a-záéíóú0-9)])\.\s", cuerpo)[0].strip()
    if len(frase) > 220:
        frase = frase[:217].rsplit(" ", 1)[0] + "…"
    return frase[:1].upper() + frase[1:] if frase else ""


# ---------------------------------------------------------------- Prensa
def noticias_google(tk, emp, dias=7):
    q = f"{emp['q']} when:{dias}d"
    url = ("https://news.google.com/rss/search?q=" + urllib.parse.quote(q) + "&hl=es-419&gl=CL&ceid=CL:es-419")
    raiz = ET.fromstring(get(url, timeout=30))
    out = []
    for it in raiz.iter("item"):
        titulo = limpio(it.findtext("title"))
        if not titulo or DESCARTE.search(titulo):
            continue
        try:
            f = parsedate_to_datetime(it.findtext("pubDate")).astimezone(CL)
        except Exception:
            continue
        out.append({"ticker": tk, "fuente": limpio(it.findtext("source")) or "Prensa", "tipo": "Noticia",
                    "fecha": f.strftime("%Y-%m-%d"), "titulo": titulo, "url": it.findtext("link") or "",
                    "importante": bool(CLAVE.search(titulo))})
    return out[:12]


# ---------------------------------------------------------------- Aviso ntfy
def avisar(item, topic):
    titulo = f"{item['ticker']}: {item['tipo']}"
    cuerpo = item.get("resumen") or item["titulo"]
    dv = item.get("dividendo")
    if dv:
        mon = "US$" if dv.get("moneda") == "USD" else "$"
        cuerpo = (f"Dividendo {dv.get('clase', '')} {mon} {dv['por_accion']:g} por acción. "
                  f"Fecha límite {dv.get('registro', '?')}, pago {dv.get('pago', '?')}.").replace("  ", " ")
    req = urllib.request.Request("https://ntfy.sh/" + topic, data=cuerpo.encode("utf-8"), headers={
        "Title": titulo.encode("utf-8").decode("latin-1", "replace"),
        "Click": item.get("url") or "https://gsosa123.github.io/Portafolio-acciones/",
        "Tags": "moneybag" if dv else ("loudspeaker" if item["tipo"] == "Hecho esencial" else "newspaper"),
        "Priority": "high" if (dv or item["tipo"] == "Hecho esencial") else "default"})
    try:
        urllib.request.urlopen(req, timeout=20).read()
        print("  aviso enviado:", titulo)
    except Exception as e:
        print("  aviso falló:", e)


def arreglar(t):
    """Corrige tildes rotas (texto UTF-8 leído como Latin-1)."""
    if "Ã" in t or "Â" in t:
        try:
            return t.encode("latin-1").decode("utf-8")
        except Exception:
            pass
    return t


def tickers_cartera():
    """Acciones que hoy están en la cartera (posiciones de MAESTRO en index.html)."""
    html = (RAIZ / "index.html").read_text(encoding="utf-8")
    bloque = html.split("posiciones: [", 1)[1].split("]", 1)[0]
    return re.findall(r"\{\s*ticker:\s*'([A-Z0-9.\-]+)'", bloque)


def util(it, emp):
    """Descarta avisos sin contenido (p. ej. la materia es solo el nombre de la empresa)."""
    t = re.sub(r"[\W_]+", " ", (it.get("resumen") or it["titulo"]).lower()).strip()
    nom = re.sub(r"[\W_]+", " ", (emp.get("razon") or emp["nombre"]).lower()).strip()
    return len(t) > 8 and t not in (nom, nom.replace(" s a", "").strip(), "hecho esencial")


def clave(it):
    if it.get("fuente") == "Bolsa" and it.get("doc"):
        return it["ticker"] + "|Bolsa|" + it["doc"]
    return it["ticker"] + "|" + it["fuente"] + "|" + re.sub(r"\W+", "", it["titulo"].lower())[:80]


def main():
    prev = json.loads(SALIDA.read_text(encoding="utf-8")) if SALIDA.exists() else {}
    vistos = {}
    for it in prev.get("items", []):
        it["titulo"] = arreglar(it["titulo"])
        it["id"] = clave(it)  # recalcula con el título corregido para no repetir avisos
        vistos[it["id"]] = it
    vigentes = tickers_cartera()
    print("Acciones vigentes:", ", ".join(vigentes))
    primera = not prev
    nuevos, errores = [], []

    # Hechos ya guardados sin copia propia: bajar su PDF (los links de la CMF no abren directo)
    for it in vistos.values():
        if it["fuente"] == "CMF" and not it.get("archivo") and it["ticker"] in vigentes and "ver_sgd" in it["url"]:
            pdf = bajar_pdf(it["url"])
            if pdf:
                archivar(it, pdf)
            else:
                it["url_cmf"] = it["url"]
                it["url"] = CMF_URL.format(rut=EMPRESAS[it["ticker"]]["rut"])

    for tk, emp in EMPRESAS.items():
        if tk not in vigentes:
            continue
        for fn in (hechos_cmf, hechos_bolsa, noticias_google):
            try:
                lista = fn(tk, emp)
            except Exception as e:
                errores.append(f"{tk} {fn.__name__}: {e}")
                continue
            for it in lista:
                it["id"] = clave(it)
                if it["id"] in vistos:
                    continue
                if it["fuente"] == "Bolsa" and duplicado_bolsa(it, vistos.values()):
                    continue
                if it["fuente"] == "Bolsa" and (it.get("generico") or re.search(r"dividend", it["titulo"], re.I)) \
                        and it["url"].lower().endswith(".pdf"):
                    try:
                        pdf = get(it["url"], timeout=60)
                        txt = texto_pdf(pdf) if pdf.startswith(b"%PDF") else ""
                    except Exception as e:
                        txt = ""
                        print("  pdf bolsa no disponible:", e)
                    if it.get("generico") and txt:
                        it["resumen"] = resumir(txt)
                    if txt and re.search(r"dividend", it["titulo"], re.I):
                        dv = leer_dividendo(txt, tk.split("-")[1] if "-" in tk else "")
                        if dv:
                            it["dividendo"] = dv
                if it["fuente"] == "CMF":
                    pdf = bajar_pdf(it["url"])
                    if pdf:
                        archivar(it, pdf)
                    else:
                        it["url"] = CMF_URL.format(rut=emp["rut"])  # respaldo: listado de hechos de la empresa
                    if pdf and re.search(r"dividend", it["titulo"], re.I):
                        dv = leer_dividendo(texto_pdf(pdf), tk.split("-")[1] if "-" in tk else "")
                        if dv:
                            it["dividendo"] = dv
                vistos[it["id"]] = it
                nuevos.append(it)
            time.sleep(3)

    # Dividendos anunciados que se cargan a mano (respaldo si la CMF no responde)
    extra = RAIZ / "dividendos_anunciados.json"
    if extra.exists():
        for it in json.loads(extra.read_text(encoding="utf-8")):
            it.setdefault("importante", True)
            it["id"] = clave(it)
            if it["id"] not in vistos:
                vistos[it["id"]] = it
                nuevos.append(it)

    usdclp = prev.get("usdclp", 0)
    try:
        d = json.load(urllib.request.urlopen(urllib.request.Request(
            "https://query1.finance.yahoo.com/v8/finance/chart/CLP=X?range=5d&interval=1d", headers=UA), timeout=20))
        usdclp = round(float(d["chart"]["result"][0]["meta"]["regularMarketPrice"]), 2)
    except Exception as e:
        errores.append(f"dólar: {e}")

    corte = (datetime.now(CL) - timedelta(days=120)).strftime("%Y-%m-%d")
    items = sorted((i for i in vistos.values()
                    if i["ticker"] in vigentes and (i["fecha"] >= corte or i.get("dividendo"))),
                   key=lambda i: (i["fecha"], i["fuente"] == "CMF"), reverse=True)[:300]
    SALIDA.write_text(json.dumps({
        "actualizado": datetime.now(CL).strftime("%Y-%m-%d %H:%M"), "usdclp": usdclp,
        "items": items, "errores": errores}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(nuevos)} nuevos, {len(items)} en total, {len(errores)} errores")
    for e in errores:
        print("  !", e)

    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if topic and not primera:
        enviados = set()
        for it in nuevos:
            emp = EMPRESAS.get(it["ticker"], {"nombre": ""})
            k = it["ticker"] + "|" + it["fecha"] + "|" + it["titulo"].lower()
            reciente = it["fuente"] != "Bolsa" or it["fecha"] >= (datetime.now(CL) - timedelta(days=3)).strftime("%Y-%m-%d")
            if it.get("importante") and reciente and it["ticker"] in vigentes and util(it, emp) and k not in enviados:
                enviados.add(k)
                avisar(it, topic)
    elif topic and primera:
        print("Primera corrida: se guardan sin avisar para no llenar el celular.")


if __name__ == "__main__":
    main()

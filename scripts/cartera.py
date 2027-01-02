#!/usr/bin/env python3
"""Cartera privada cifrada: el bloque MAESTRO real vive en cartera.cifrada; index.html solo lleva ceros.

Uso (siempre con python3 -I y la llave en el entorno, nunca en el repo):
    CARTERA_LLAVE=... python3 -I scripts/cartera.py extraer    # una sola vez
    CARTERA_LLAVE=... python3 -I scripts/cartera.py mostrar    # imprime el bloque MAESTRO privado
    CARTERA_LLAVE=... python3 -I scripts/cartera.py verificar  # comprueba la llave (sin montos)

Formato de cartera.cifrada (idéntico al que lee index.html con Web Crypto):
  {"v":1,"it":200000,"sal":b64,"nonce":b64,"ct":b64,"mac":b64}
  K = PBKDF2-HMAC-SHA256(llave, sal, it, 64 bytes); kEnc = K[:32]; kMac = K[32:]
  flujo[i] = HMAC-SHA256(kEnc, nonce || uint32_be(i)); ct = texto XOR flujo
  mac = HMAC-SHA256(kMac, b"cartera-v1" || sal || nonce || ct), se verifica antes de descifrar.
Solo biblioteca estándar (y node para convertir el bloque a JSON).
"""
import base64, hashlib, hmac, json, os, re, struct, subprocess, sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
HTML = RAIZ / "index.html"
CIFRADA = RAIZ / "cartera.cifrada"
ITER = 200000
ETIQUETA = b"cartera-v1"


class LlaveIncorrecta(Exception):
    pass


def _b64(b):
    return base64.b64encode(b).decode("ascii")


def _claves(llave, sal, it):
    k = hashlib.pbkdf2_hmac("sha256", llave.encode("utf-8"), sal, it, 64)
    return k[:32], k[32:]


def _flujo(k_enc, nonce, n):
    out = b""
    i = 0
    while len(out) < n:
        out += hmac.new(k_enc, nonce + struct.pack(">I", i), hashlib.sha256).digest()
        i += 1
    return out[:n]


def _xor(a, b):
    return bytes(x ^ y for x, y in zip(a, b))


def cifrar(texto, llave):
    sal, nonce = os.urandom(16), os.urandom(16)
    k_enc, k_mac = _claves(llave, sal, ITER)
    ct = _xor(texto, _flujo(k_enc, nonce, len(texto)))
    mac = hmac.new(k_mac, ETIQUETA + sal + nonce + ct, hashlib.sha256).digest()
    return {"v": 1, "it": ITER, "sal": _b64(sal), "nonce": _b64(nonce), "ct": _b64(ct), "mac": _b64(mac)}


def descifrar(d, llave):
    sal, nonce = base64.b64decode(d["sal"]), base64.b64decode(d["nonce"])
    ct, mac = base64.b64decode(d["ct"]), base64.b64decode(d["mac"])
    k_enc, k_mac = _claves(llave, sal, int(d["it"]))
    esperado = hmac.new(k_mac, ETIQUETA + sal + nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(esperado, mac):
        raise LlaveIncorrecta("llave incorrecta")
    return _xor(ct, _flujo(k_enc, nonce, len(ct)))


def bloque_de(html):
    """Texto exacto desde 'var MAESTRO = {' hasta la línea '};' inclusive."""
    i = html.index("var MAESTRO = {")
    m = re.compile(r"^\};[ \t]*$", re.M).search(html, i)
    if not m:
        raise ValueError("no encuentro el cierre '};' del bloque MAESTRO")
    return html[i:m.end()]


def a_json(bloque):
    src = ("const src = require('fs').readFileSync(0, 'utf8');"
           "const o = (new Function(src.replace(/^var MAESTRO = /, 'return ').replace(/;\\s*$/, '')))();"
           "console.log(JSON.stringify(o));")
    r = subprocess.run(["node", "-e", src], input=bloque, capture_output=True, text=True)
    if r.returncode != 0:
        raise ValueError("node no pudo leer el bloque: " + r.stderr.strip()[:200])
    return json.loads(r.stdout)


def publico(bloque):
    """Misma estructura, pero con cantidades, costos, caja y montos en cero."""
    out, seccion, saltando = [], "", False
    for L in bloque.split("\n"):
        if saltando:
            if re.match(r"^  \],?\s*$", L):
                saltando = False
            continue
        m = re.match(r"^  ([A-Za-z_]\w*):", L)
        if m:
            seccion = m.group(1)
            if seccion in ("rotaciones", "dividendos", "operaciones") and re.match(r"^  \w+: \[", L):
                out.append("  %s: []," % seccion)
                if not re.search(r"\]\s*,?\s*$", L):
                    saltando = True
                continue
            if seccion == "version":
                out.append("  version: '0000-publica',")
                out.append("  publica: true,")
                continue
        campos = ()
        if seccion == "posiciones":
            campos = ("acciones", "ppc", "pcb", "divAcum", "gpPer")
        elif seccion == "cfg":
            campos = ("caja", "twrBroker12M", "limPerdida", "limVaR", "comFija", "fondo")
        elif seccion == "eventos":
            campos = ("monto",)
        for c in campos:
            L = re.sub(r"(\b%s:\s*)-?[\d.]+" % c, lambda mm: mm.group(1) + "0", L)
        out.append(L)
    return "\n".join(out)


def _llave():
    k = os.environ.get("CARTERA_LLAVE", "")
    if not k:
        sys.exit("Falta la variable de entorno CARTERA_LLAVE (la llave de la cartera cifrada).")
    return k


def leer_privado(llave):
    d = json.loads(CIFRADA.read_text(encoding="utf-8"))
    try:
        p = json.loads(descifrar(d, llave).decode("utf-8"))
    except LlaveIncorrecta:
        sys.exit("Llave incorrecta: no puedo abrir cartera.cifrada.")
    return p["js"]


def guardar_privado(bloque, llave):
    p = {"js": bloque, "datos": a_json(bloque)}
    texto = json.dumps(p, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    CIFRADA.write_text(json.dumps(cifrar(texto, llave)) + "\n", encoding="utf-8")


def reemplazar_bloque(html, nuevo):
    i = html.index("var MAESTRO = {")
    return html[:i] + nuevo + html[i + len(bloque_de(html)):]


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in ("extraer", "mostrar", "verificar"):
        sys.exit(__doc__)
    cmd, llave = sys.argv[1], _llave()
    if cmd == "extraer":
        html = HTML.read_text(encoding="utf-8")
        b = bloque_de(html)
        if re.search(r"^  publica:\s*true", b, re.M):
            sys.exit("index.html ya tiene el bloque público (publica: true); no hay nada que extraer.")
        guardar_privado(b, llave)
        HTML.write_text(reemplazar_bloque(html, publico(b)), encoding="utf-8")
        print("Listo: cartera.cifrada creada y bloque público de index.html en ceros.")
    elif cmd == "mostrar":
        print(leer_privado(llave))
    else:
        d = a_json(leer_privado(llave))
        print("Llave correcta. %d posiciones: %s" % (
            len(d["posiciones"]), ", ".join(p["ticker"] for p in d["posiciones"])))


if __name__ == "__main__":
    main()

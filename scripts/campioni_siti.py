"""TEMPORANEO: scarica alcune pagine di siti d'agenzia e le stampa compresse nel log (per studiarle)."""
import base64, gzip, re, sys, time
import requests
from urllib.parse import urljoin
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
s = requests.Session(); s.headers.update({"User-Agent": UA, "Accept-Language": "it-IT,it;q=0.9"})
def dump(nome, url):
    try:
        r = s.get(url, timeout=30)
    except Exception as e:
        print(f"===PAGINA {nome} ERRORE {e}"); return None
    print(f"===PAGINA {nome} {r.status_code} {r.url}")
    print(base64.b64encode(gzip.compress(r.content)).decode())
    print(f"===FINE {nome}")
    time.sleep(2)
    return r
for nome, url in [l.split(" ", 1) for l in open(sys.argv[1]) if l.strip()]:
    r = dump(nome, url.strip())
    if r is not None and nome.endswith("_lista"):
        # prima scheda trovata
        m = [urljoin(r.url, h) for h in re.findall(r'href="([^"]+)"', r.text)
             if re.search(r"/(vendita|immobile|immobili|annunci|property|properties|scheda)/[^\"]*\d{3,}", h)]
        if m:
            dump(nome.replace("_lista", "_scheda"), m[0])

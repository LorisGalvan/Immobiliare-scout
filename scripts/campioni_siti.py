"""TEMPORANEO: scarica pagine campione (stampa base64 gzip nel log)."""
import base64, gzip, sys, time, requests
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
     "Accept-Language": "it-IT,it;q=0.9"}
for riga in open(sys.argv[1]):
    if not riga.strip():
        continue
    nome, url = riga.split(None, 1)
    url = url.strip()
    try:
        r = requests.get(url, headers=H, timeout=40)
        print(f"===PAGINA {nome} {r.status_code} {len(r.text)} {r.url} server={r.headers.get('server')}")
        print(base64.b64encode(gzip.compress(r.content)).decode())
    except Exception as e:
        print(f"===PAGINA {nome} ERRORE {e}")
    time.sleep(2)

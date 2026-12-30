"""TEMPORANEO: legge pagine pubbliche con il client del bot (nome dichiarato, robots.txt, pause) e le stampa nel log."""
import base64, gzip, re, sys
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit
sys.path.insert(0, ".")
from scout.config import load_config
from scout.scrapers.base import PoliteClient
cfg = load_config()
cfg["scraping"].update(pausa_min_s=2, pausa_max_s=4, max_tentativi=1, backoff_base_s=1)
gruppi = {}
for u in (r.strip() for r in open(sys.argv[1])):
    if u and not u.startswith("#"): gruppi.setdefault(urlsplit(u).netloc, []).append(u)
def sito(us):
    c, out = PoliteClient(cfg), []
    for u in us:
        try:
            r = c.get(u)
            t = re.search(r"<title[^>]*>(.*?)</title>", r.text, re.S | re.I)
            out.append((u, r.status_code, f"{r.url} | {(t[1].strip()[:80] if t else '')} | {len(r.content)}", r.content))
        except Exception as e:
            out.append((u, "ERR", f"{type(e).__name__} {str(e)[:160]}", b""))
    return out
n = 0
with ThreadPoolExecutor(12) as ex:
    for res in ex.map(sito, gruppi.values()):
        for u, st, info, corpo in res:
            print("PAGINA", n, st, u, "=>", re.sub(r"\s+", " ", info))
            if corpo and st == 200:
                c = re.sub(rb"<style.*?</style>|<svg.*?</svg>|data:image/[^\"')]+", b"", corpo, flags=re.S)[:900000]
                b = base64.b64encode(gzip.compress(c)).decode()
                for k in range(0, len(b), 4000): print(f"D{n}:", b[k:k+4000])
            n += 1

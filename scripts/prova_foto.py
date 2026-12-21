"""Solo lettura: scarica l'archivio, prende le foto non ancora controllate e prova a scaricarle."""
import collections, io, sys
from urllib.parse import urlparse
import requests
from PIL import Image
sys.path.insert(0, ".")
from scout.config import load_config, resolve
from scout.archivio_cloud import ArchivioCloud
from scout.storage import Storage
cfg = load_config("config.yaml")
db = resolve(cfg, cfg["database"])
ArchivioCloud(cfg, db).scarica(modifica=False)
st = Storage(db)
righe = st.conn.execute("SELECT uid, foto FROM annunci WHERE attivo=1 AND foto IS NOT NULL AND foto!='' "
                        "AND (foto_controllata IS NULL OR foto_controllata != foto)").fetchall()
print("da controllare", len(righe))
per_host = collections.defaultdict(list)
for r in righe:
    per_host[urlparse(r["foto"]).netloc].append(r)
UA = {"bot": cfg["scraping"]["user_agent"],
      "browser": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"}
UA = {"bot": cfg["scraping"]["user_agent"], "browser": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"}
sb = [r for r in righe if "sbito" in r["foto"]][:2]
for r in sb:
    for rule in ("gallery-desktop-1x-auto", "card-mobile-new-small-1x-auto", "fullscreen-1x-auto", "gallery-mobile-1x-auto", "detail-desktop-1x-auto"):
        u = r["foto"] + "?rule=" + rule
        resp = requests.get(u, headers={"User-Agent": UA["browser"]}, timeout=20)
        ok = ""
        try:
            im = Image.open(io.BytesIO(resp.content)); ok = f"PIL ok {im.format} {im.size}"
        except Exception as e:
            ok = f"PIL ERR {type(e).__name__}"
        print("SBITO", rule, resp.status_code, resp.headers.get("content-type"), len(resp.content), ok)
for host, rr in sorted(per_host.items(), key=lambda x: -len(x[1])):
    print(f"\n== {host}: {len(rr)}  es. {rr[0]['uid']} {rr[0]['foto'][:200]!r}")
    for r in rr[:2]:
        for nome, ua in UA.items():
            try:
                resp = requests.get(r["foto"], headers={"User-Agent": ua, "Accept": "image/avif,image/webp,image/*,*/*"}, timeout=20)
                info = f"HTTP {resp.status_code} {resp.headers.get('content-type')} {len(resp.content)}B"
                try:
                    im = Image.open(io.BytesIO(resp.content)); info += f" PIL ok {im.format} {im.size}"
                except Exception as e:
                    info += f" PIL ERR {type(e).__name__}: {str(e)[:80]}"
            except Exception as e:
                info = f"REQ ERR {type(e).__name__}: {str(e)[:150]}"
            print(f"   {nome}: {info}")

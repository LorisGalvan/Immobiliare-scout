"""TEMPORANEO: prova vera di Gabetti, Dove.it, iad (nessuna scrittura)."""
import collections, json, logging
from scout.config import load_config
from scout.scrapers import agenzie as A
from scout.scrapers.base import PoliteClient
logging.basicConfig(level=logging.INFO, format="%(message)s")
cfg = load_config(); cfg["scraping"]["pausa_min_s"], cfg["scraping"]["pausa_max_s"] = 2, 4
cl = PoliteClient(cfg)
for nome in ("gabetti", "dove", "iad"):
    leggi, _, et = A.LETTORI[nome]
    res, ok = leggi(cfg, cl)
    print(f"RISULTATO {et}: {len(res)} annunci, completo={ok}, {dict(collections.Counter(l.comune for l in res))}")
    for l in res[:2]:
        A.arricchisci(cl, l)
        print("SCHEDA", json.dumps({k: getattr(l, k) for k in ("uid", "prezzo", "mq", "comune", "indirizzo", "lat", "lon", "coord_precise")}, ensure_ascii=False), (l.descrizione or "")[:80])
print("RICHIESTE", cl.richieste, "BLOCCHI", cl.blocchi)

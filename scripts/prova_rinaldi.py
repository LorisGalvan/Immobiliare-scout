"""TEMPORANEO: punti della mappa di tutte le schede Rinaldi."""
import collections, logging
from scout.config import load_config
from scout.scrapers import agenzie as A
from scout.scrapers.base import PoliteClient
logging.basicConfig(level=logging.WARNING)
cfg = load_config(); cfg["scraping"]["pausa_min_s"], cfg["scraping"]["pausa_max_s"] = 2, 4
cl = PoliteClient(cfg)
res, ok = A.rinaldi(cfg, cl)
punti = collections.Counter()
for l in res:
    A.arricchisci(cl, l)
    punti[(round(l.lat, 5) if l.lat else None, round(l.lon, 5) if l.lon else None)] += 1
    print("R", l.source_id, l.indirizzo, l.lat, l.lon, l.mq, l.prezzo)
print("TOT", len(res), "con punto", sum(1 for l in res if l.lat), "punti diversi", len(punti), "ripetuti", [p for p in punti.items() if p[1] > 1])

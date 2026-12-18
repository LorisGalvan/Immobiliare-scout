"""TEMPORANEO: prova vera dei lettori dei siti d'agenzia (nessuna scrittura nell'archivio)."""
import collections, json, logging
from scout.config import load_config
from scout.scrapers import agenzie as A
from scout.scrapers.base import PoliteClient
logging.basicConfig(level=logging.INFO, format="%(message)s")
cfg = load_config()
cfg["scraping"]["pausa_min_s"], cfg["scraping"]["pausa_max_s"] = 2, 4
cl = PoliteClient(cfg)
for nome, (leggi, _, et) in A.LETTORI.items():
    res, ok = leggi(cfg, cl)
    print(f"RISULTATO {et}: {len(res)} annunci nei comuni seguiti, completo={ok}, per comune {dict(collections.Counter(l.comune for l in res))}")
    print("SENZA PREZZO", sum(1 for l in res if not l.prezzo), "SENZA MQ", sum(1 for l in res if not l.mq))
    for l in res[:3]:
        A.arricchisci(cl, l)
        print("SCHEDA", json.dumps({k: getattr(l, k) for k in ("uid", "prezzo", "mq", "bagni", "comune", "indirizzo", "lat", "lon", "tipologia", "stato")}, ensure_ascii=False), (l.descrizione or "")[:90])
print("RICHIESTE", cl.richieste)

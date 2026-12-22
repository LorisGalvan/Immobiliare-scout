"""TEMPORANEO: lettori nuovi dal vivo, col client vero (pause e robots.txt), nessun archivio."""
import logging, sys
sys.path.insert(0, ".")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
from collections import Counter
from scout.config import load_config
from scout.scrapers.base import PoliteClient
from scout.scrapers import agenzie as A
cfg = load_config()
cl = PoliteClient(cfg)
for nome in sys.argv[1:]:
    res, ok = A.LETTORI[nome][0](cfg, cl)
    print(f"RISULTATO {nome}: {len(res)} annunci, completo={ok}, comuni={dict(Counter(x.comune for x in res))}, con foto={sum(1 for x in res if x.foto)}", flush=True)
    for l in res[:2]:
        l = A.arricchisci(cl, l)
        print(f"  SCHEDA {l.uid} {l.prezzo} {l.mq} {l.comune} {l.indirizzo} lat={l.lat} prec={l.coord_precise} desc={len(l.descrizione or '')} {l.url}", flush=True)
print("BLOCCHI", dict(cl.blocchi))

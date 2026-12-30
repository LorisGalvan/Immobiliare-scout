"""TEMPORANEO: legge dal vivo i siti di Vicenza con i lettori del bot e scrive i conteggi nel log."""
import sys, logging
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0, ".")
from scout.config import load_config
from scout.scrapers.base import PoliteClient
from scout.scrapers import agenzie as A, agenzie_vicenza  # noqa: F401
logging.basicConfig(level=logging.INFO, format="%(message)s")
cfg = load_config()
cfg["scraping"].update(pausa_min_s=1.5, pausa_max_s=3, max_tentativi=2, backoff_base_s=2)
cfg["agenzie"]["primacasa_agenzie"] = cfg["agenzie"]["primacasa_agenzie"][-2:]
nomi = open("scripts/campioni.txt").read().split()[1:] or cfg["agenzie"]["siti"][15:] + ["engel", "primacasa"]
def uno(n):
    try:
        c = PoliteClient(cfg)
        res, ok = A.LETTORI[n][0](cfg, c)
        q = c.richieste
        for l in res[:3]: A.arricchisci(c, l)
        return n, res, ok, q
    except Exception as e:
        return n, [], repr(e), 0
with ThreadPoolExecutor(18) as ex:
    for n, res, ok, q in ex.map(uno, nomi):
        print(f"ESITO {n}: {len(res)} annunci, completo={ok}, richieste={q}, senza prezzo {sum(not l.prezzo for l in res)}, mq {sum(not l.mq for l in res)}, foto {sum(not l.foto for l in res)}, via {sum(not l.indirizzo for l in res)}", dict(Counter(l.comune for l in res)))
        if n == "risorse": print("ESITO  AGENZIE", Counter(l.agenzia for l in res).most_common())
        for l in res[:4]: print("ESITO  R", l.source_id[:30], "|", l.titolo[:60], "|", l.tipologia, l.comune, l.prezzo, l.mq, l.piano, l.indirizzo, l.lat, l.lon, l.coord_precise, len(l.descrizione or ""), l.url)

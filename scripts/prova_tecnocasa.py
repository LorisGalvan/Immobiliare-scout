"""TEMPORANEO: prova vera del lettore Tecnocasa (nessuna scrittura nell'archivio)."""
import collections, json, logging, sys
from scout.config import load_config
from scout.scrapers import tecnocasa
from scout.scrapers.base import PoliteClient
from scout.territori import tutti_i_comuni, variante
logging.basicConfig(level=logging.INFO, format="%(message)s")
cfg = load_config()
cfg["scraping"]["pausa_min_s"], cfg["scraping"]["pausa_max_s"] = 2, 4
cl = PoliteClient(cfg)
tot = []
for nome in tutti_i_comuni(cfg):
    res, ok = tecnocasa.scrape(variante(cfg, nome), cl)
    print(f"RISULTATO {nome}: {len(res)} annunci, completo={ok}")
    tot += res
print("TOTALE", len(tot), "con indirizzo", sum(1 for l in tot if l.indirizzo), "ribassati", sum(1 for l in tot if l.prezzo_ribassato_da))
print("TIPOLOGIE", collections.Counter(l.tipologia for l in tot).most_common(12))
for l in tot[:6]:
    tecnocasa.arricchisci(cl, l)
    print("SCHEDA", json.dumps({k: getattr(l, k) for k in ("uid", "agenzia", "prezzo", "mq", "piano", "ascensore", "lat", "lon", "indirizzo", "data_pubblicazione")}, ensure_ascii=False), (l.descrizione or "")[:80])
# Tecnorete: stesso elenco?
import re
r = cl.get("https://www.tecnorete.it/annunci/immobili/veneto/verona/verona.html")
a, p, t = tecnocasa.parse_search_page(r.text, "Verona")
ids = {l.source_id for l in tot}
print("TECNORETE pagina 1:", len(a), "annunci, totale", t, "- già nell'elenco Tecnocasa:", sum(1 for l in a if l.source_id in ids))
print("RICHIESTE", cl.richieste)

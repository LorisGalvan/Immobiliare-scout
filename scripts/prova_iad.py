"""TEMPORANEO: dove stanno le coordinate nella scheda iad, e Dove.it per Castel d'Azzano."""
import sys, json, re, requests
sys.path.insert(0, ".")
from scout.scrapers.agenzie import nuxt_dati, nuxt_risolvi, iad_scheda, dove_elenco
from scout.models import Listing
H = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
for ref, slug in [("170945", "appartamento-vendita-4-locali-san-giovanni-lupatoto-87m2"),
                  ("119343", "appartamento-vendita-2-locali-verona-80m2"),
                  ("97628", "casa-indipendente-villa-vendita-6-locali-verona-156m2")]:
    h = requests.get(f"https://www.iad-italia.it/annuncio/{slug}/r{ref}", headers=H, timeout=30).text
    d = nuxt_dati(h)
    for i, v in enumerate(d):
        if isinstance(v, dict) and any(k in v for k in ("latitude", "lat")):
            r = nuxt_risolvi(d, i)
            print("COORD", ref, i, json.dumps(r, ensure_ascii=False, default=str)[:300])
    for i, v in enumerate(d):
        if isinstance(v, dict) and "propertyListingRef" in v:
            r = nuxt_risolvi(d, i)
            print("PROP", ref, r.get("propertyListingRef"), sorted(r.keys())[:40], json.dumps(r.get("location"), default=str)[:300])
    l = Listing(source="iad", source_id=ref, url="")
    iad_scheda(h, l)
    print("NUOVO", ref, l.lat, l.lon)
for sl, nome in [("castel-d-azzano", "Castel d'Azzano"), ("verona", "Verona")]:
    h = requests.get(f"https://www.dove.it/vendita-case/{sl}", headers=H, timeout=30).text
    a, tp = dove_elenco(h, nome, sl)
    a0, _ = dove_elenco(h, nome)
    print("DOVE", sl, len(a), "di", len(a0), tp)

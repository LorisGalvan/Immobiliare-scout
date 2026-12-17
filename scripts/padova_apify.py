"""Giro una tantum (approvato da Loris, tetto 1 $ in totale): negozi e uffici di privati,
provincia di Padova, su Idealista e Immobiliare.it. Ogni esecuzione ha il suo tetto di spesa su Apify."""
import json, os, time, requests
API = "https://api.apify.com/v2"
s = requests.Session(); s.headers["Authorization"] = "Bearer " + os.environ["APIFY_TOKEN"]
RES = {"useApifyProxy": True, "apifyProxyGroups": ["RESIDENTIAL"], "apifyProxyCountry": "IT"}
GIRI = [
    ("idealista-locali", "epicscrapers/idealista-scraper", 0.35,
     {"startUrls": [{"url": "https://www.idealista.it/vendita-locali/padova-provincia/con-privati/"}],
      "maxResults": 300, "includeDetails": True, "proxyConfiguration": RES}),
    ("idealista-uffici", "epicscrapers/idealista-scraper", 0.30,
     {"startUrls": [{"url": "https://www.idealista.it/vendita-uffici/padova-provincia/con-privati/"}],
      "maxResults": 200, "includeDetails": True, "proxyConfiguration": RES}),
    ("immobiliare-negozi", "crawloop/immobiliare-it-scraper", 0.20,
     {"startUrls": [{"url": "https://www.immobiliare.it/vendita-negozi/padova-provincia/"}],
      "maxItems": 150, "onlyPrivate": True, "includeDetails": True, "includePhones": False, "proxyConfiguration": RES}),
    ("immobiliare-uffici", "crawloop/immobiliare-it-scraper", 0.15,
     {"startUrls": [{"url": "https://www.immobiliare.it/vendita-uffici/padova-provincia/"}],
      "maxItems": 100, "onlyPrivate": True, "includeDetails": True, "includePhones": False, "proxyConfiguration": RES}),
]
assert sum(g[2] for g in GIRI) <= 1.0
avviati = []
for nome, attore, tetto, inp in GIRI:
    r = s.post(f"{API}/acts/{attore.replace('/', '~')}/runs", json=inp,
               params={"maxTotalChargeUsd": tetto, "timeout": 1500}, timeout=60)
    print(nome, r.status_code, r.text[:200] if not r.ok else "")
    if r.ok:
        avviati.append((nome, r.json()["data"]["id"]))
out = {}
for nome, rid in avviati:
    while True:
        run = s.get(f"{API}/actor-runs/{rid}", timeout=60).json()["data"]
        if run["status"] not in ("READY", "RUNNING"):
            break
        time.sleep(15)
    righe = s.get(f"{API}/datasets/{run['defaultDatasetId']}/items", params={"clean": "true", "format": "json"}, timeout=120).json()
    out[nome] = {"run": rid, "stato": run["status"], "costo": run.get("usageTotalUsd"), "righe": righe}
    print(nome, run["status"], run.get("usageTotalUsd"), len(righe))
print("totale $", sum((v["costo"] or 0) for v in out.values()))
json.dump(out, open("risultati.json", "w"))

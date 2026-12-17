"""Fase 1 (gratis): legge lo schema di input degli actor, non avvia nulla."""
import json, os, requests
API = "https://api.apify.com/v2"
s = requests.Session(); s.headers["Authorization"] = "Bearer " + os.environ["APIFY_TOKEN"]
out = {}
for a in ["epicscrapers/idealista-scraper", "crawloop/immobiliare-it-scraper", "memo23/immobiliare-scraper"]:
    r = s.get(f"{API}/acts/{a.replace('/', '~')}", timeout=60)
    info = r.json().get("data", {}) if r.ok else {"err": r.status_code}
    b = (info.get("taggedBuilds") or {}).get("latest", {}).get("buildId")
    schema = None
    if b:
        rb = s.get(f"{API}/actor-builds/{b}", timeout=60)
        if rb.ok:
            d = rb.json()["data"]
            schema = d.get("inputSchema") or (d.get("actorDefinition") or {}).get("input")
    out[a] = {"pricing": info.get("pricingInfos", [])[-1:] if isinstance(info, dict) else None, "schema": schema}
u = s.get(f"{API}/users/me/limits", timeout=60)
out["limiti"] = u.json() if u.ok else u.status_code
json.dump(out, open("risultati.json", "w"))
print("ok", {k: bool(v.get("schema")) for k, v in out.items() if isinstance(v, dict) and "schema" in v})

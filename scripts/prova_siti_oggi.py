import re, gzip, requests
H = {"User-Agent": "Mozilla/5.0 scout-immobili"}
r = requests.get("https://www.engelvoelkers.com/it/sitemap.xml", headers=H, timeout=30)
print("=== indice", r.status_code, len(r.text)); print(r.text[:1500])
for u in re.findall(r"<loc>([^<]+)</loc>", r.text)[:40]:
    print("LOC", u)
for u in re.findall(r"<loc>([^<]+)</loc>", r.text):
    if re.search(r"expos|listing|propert|immobil", u, re.I):
        s = requests.get(u, headers=H, timeout=60)
        t = gzip.decompress(s.content).decode() if s.content[:2] == b"\x1f\x8b" else s.text
        locs = re.findall(r"<loc>([^<]+)</loc>", t)
        vr = [x for x in locs if "verona" in x.lower()]
        print("=== SUB", u, s.status_code, len(locs), "verona:", len(vr)); print("\n".join(locs[:3] + vr[:10]))

import requests
H = {"User-Agent": "Mozilla/5.0 scout-immobili"}
for u in ["https://immobilplace.com/", "https://immobilplace.com/robots.txt", "https://immobilplace.com/sitemap-immobili.xml",
          "https://immobilplace.com/sitemap.xml", "https://immobilplace.com/sitemap_index.xml", "https://immobilplace.com/immobili/",
          "https://www.engelvoelkers.com/it/it/", "https://www.engelvoelkers.com/robots.txt"]:
    try:
        r = requests.get(u, headers=H, timeout=30)
        print("===", r.status_code, len(r.text), r.url, r.headers.get("server"), r.headers.get("retry-after"))
        print(r.text[:700].replace("\n", " "))
    except Exception as e:
        print("===", u, e)

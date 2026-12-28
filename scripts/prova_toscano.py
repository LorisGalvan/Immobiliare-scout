import requests
from bs4 import BeautifulSoup
print("=== PAGINA")
h = requests.get("https://www.toscano.it/comune-verona/agenzia-immobiliare-centro-verona", headers={"User-Agent": "Mozilla/5.0 scout-immobili"}, timeout=30)
print(h.status_code, len(h.text))
for c in BeautifulSoup(h.text, "lxml").select("div.plp_card"):
    a = c.select_one("a[href]")
    print("---", a["href"] if a else None)
    print(c.get_text(" | ", strip=True)[:600])

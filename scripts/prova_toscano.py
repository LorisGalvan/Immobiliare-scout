import requests
from bs4 import BeautifulSoup
db = sqlite3.connect(sys.argv[1])
print("=== STORIA PREZZI")
for r in db.execute("select a.uid, a.prezzo, a.mq, a.stato, p.data, p.prezzo from annunci a join prezzi p on p.uid=a.uid where a.source='toscano' order by a.uid, p.data"):
    print(r)
print("=== PAGINA")
h = requests.get("https://www.toscano.it/comune-verona/agenzia-immobiliare-centro-verona", headers={"User-Agent": "Mozilla/5.0 scout-immobili"}, timeout=30)
print(h.status_code, len(h.text))
for c in BeautifulSoup(h.text, "lxml").select("div.plp_card"):
    a = c.select_one("a[href]")
    print("---", a["href"] if a else None)
    print(c.get_text(" | ", strip=True)[:600])

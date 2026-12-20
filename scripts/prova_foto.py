import json, os, sys, requests, pytesseract
from io import BytesIO
from PIL import Image
from bs4 import BeautifulSoup
os.makedirs("prova_foto", exist_ok=True)
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36"}
r = requests.get("https://www.tecnocasa.it/vendita/rustici-cascine-case/verona/villafranca-di-verona/61243735.html", headers=H, timeout=30)
print("scheda", r.status_code)
e = json.loads(BeautifulSoup(r.text, "lxml").find("estate-show-v1").attrs[":estate"])
for k, v in e.items():
    s = json.dumps(v, ensure_ascii=False)
    if any(w in k for w in ("im", "pho", "pic", "stat", "tag", "media", "gall")) or "jpg" in s or "vend" in s.lower():
        print("KEY", k, s[:1500])
print("ALL KEYS", list(e.keys()))
r2 = requests.get("https://www.tecnocasa.it/annunci/immobili/veneto/verona/villafranca-di-verona.html", headers=H, timeout=30)
el = BeautifulSoup(r2.text, "lxml").find("estates-index")
ests = json.loads(el.attrs[":estates"])
for x in ests[:3]:
    print("LISTA", x["id"], json.dumps(x.get("images"), ensure_ascii=False)[:800])
for x in ests:
    if str(x["id"]) == "61243735":
        print("LISTA TARGET", json.dumps(x, ensure_ascii=False)[:2000])
# html grezzo: url immagini
import re
urls = sorted(set(re.findall(r'https?:[^"\s\']+?\.(?:jpe?g|webp|png)', r.text.replace("\\/", "/"))))
print("URL IMG SCHEDA", len(urls)); [print(" ", u) for u in urls[:40]]
for i, u in enumerate(urls[:6]):
    try:
        b = requests.get(u, headers=H, timeout=30).content
        im = Image.open(BytesIO(b)); im.save(f"prova_foto/{i}.png")
        g = im.convert("L")
        for psm in (3, 11):
            t = pytesseract.image_to_string(g, lang="ita+eng", config=f"--psm {psm}")
            print("OCR", i, psm, im.size, repr(" ".join(t.split())[:300]))
    except Exception as ex:
        print("ERR", u, ex)

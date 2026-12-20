import base64, json, os, re, time, requests, pytesseract, easyocr
import numpy as np
READER = easyocr.Reader(["it", "en"], gpu=False, verbose=False)
from io import BytesIO
from PIL import Image, ImageOps
from bs4 import BeautifulSoup
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36"}
def ocr(im):
    g = ImageOps.grayscale(im)
    out = []
    for var, img in (("g", g), ("inv", ImageOps.invert(g)), ("x2", g.resize((g.width*2, g.height*2)))):
        for psm in (6, 11):
            t = pytesseract.image_to_string(img, lang="ita+eng", config=f"--psm {psm}")
            out.append(f"{var}/{psm}: " + " ".join(t.split())[:200])
    return out
os.makedirs("prova_foto", exist_ok=True)
r = requests.get("https://www.tecnocasa.it/vendita/rustici-cascine-case/verona/villafranca-di-verona/61243735.html", headers=H, timeout=30)
e = json.loads(BeautifulSoup(r.text, "lxml").find("estate-show-v1").attrs[":estate"])
print("TITOLO", e.get("title"), e.get("subtitle"), e.get("price"), e.get("surface"))
imgs = sorted(e["media"].get("images") or [], key=lambda x: x.get("order") or 0)
print("MEDIA KEYS", list(e["media"].keys()), "n img", len(imgs))
print("IMG0", json.dumps(imgs[0], ensure_ascii=False)[:1200])
for i, im in enumerate(imgs[:2]):
    for size in ("card", "detail"):
        u = im["url"][size]
        b = requests.get(u, headers=H, timeout=30).content
        pic = Image.open(BytesIO(b)).convert("RGB")
        print("FOTO", i, size, pic.size)
        for line in ocr(pic):
            print("  OCR", line)
        t0 = time.time()
        res = READER.readtext(np.array(pic), detail=1)
        print("  EASY", round(time.time() - t0, 1), "s", [(t, round(c, 2)) for _, t, c in res][:30])
# pagine elenco: trova il target
for p in range(1, 9):
    url = "https://www.tecnocasa.it/annunci/immobili/veneto/verona/villafranca-di-verona.html" + ("" if p == 1 else f"/pag-{p}")
    el = BeautifulSoup(requests.get(url, headers=H, timeout=30).text, "lxml").find("estates-index")
    if el is None: break
    ests = json.loads(el.attrs[":estates"])
    if not ests: break
    for x in ests:
        if str(x["id"]) == "61243735" or "corte" in (x.get("title") or "").lower():
            print("LISTA", p, x["id"], x.get("title"), x.get("price"), json.dumps((x.get("images") or [None])[0])[:300])

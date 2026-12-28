"""Prova temporanea (da togliere): pagine campione dei siti di agenzie per negozi e uffici a Padova."""
import gzip, re, sys, time
from pathlib import Path
import requests
URLS = {
 "tc_immobili": "https://www.tecnocasa.it/annunci/immobili/veneto/padova/padova.html",
 "tc_negozi": "https://www.tecnocasa.it/annunci/negozi/veneto/padova/padova.html",
 "tc_uffici": "https://www.tecnocasa.it/annunci/uffici/veneto/padova/padova.html",
 "tc_commerciali": "https://www.tecnocasa.it/annunci/immobili-commerciali/veneto/padova/padova.html",
 "tc_negozio": "https://www.tecnocasa.it/vendita/negozio/padova/padova.html",
 "gab": "https://www.gabetti.it/vendita/padova",
 "gab_neg": "https://www.gabetti.it/vendita/negozi/padova",
 "gab_comm": "https://www.gabetti.it/vendita/commerciale/padova",
 "remax_neg": "https://www.remax.it/vendita-negozi/padova",
 "remax_uff": "https://www.remax.it/vendita-uffici/padova",
 "remax_comm": "https://www.remax.it/vendita-commerciale/padova",
 "tempo": "https://tempocasa.it/it/vendita/padova",
 "dove_neg": "https://www.dove.it/vendita-negozi/padova",
 "dove": "https://www.dove.it/vendita-case/padova",
 "iad": "https://www.iad-italia.it/annunci/padova-028/vendita",
 "gastaldi": "https://www.gastaldiefogarin.it/",
 "casapercasa": "https://www.casapercasa.it/",
 "ruzza": "https://www.studioruzza.it/",
 "agedicase": "https://www.agedicase.it/",
 "fenix": "https://www.fenixgroup.it/",
 "masiero": "https://www.masieroimmobiliare.it/",
 "euganea": "https://www.euganeacase.it/",
 "piazzaffari": "https://www.piazzaffari.it/",
}
out = Path("data/prova_padova"); out.mkdir(parents=True, exist_ok=True)
H = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
     "Accept-Language": "it-IT,it;q=0.9"}
for k, u in URLS.items():
    try:
        r = requests.get(u, headers=H, timeout=30)
        t = r.text; st = r.status_code; fin = r.url
    except Exception as e:
        t, st, fin = "", str(e)[:80], u
    tit = re.search(r"<title[^>]*>(.*?)</title>", t, re.S)
    marks = {m: t.count(m) for m in ("estates-index", "/vendita/negozio", "/vendita/ufficio", "__NEXT_DATA__", "__NUXT", "next_f", "negozi", "uffic")}
    print(f"{k}\t{st}\t{len(t)}\t{fin}\t{(tit.group(1).strip()[:80] if tit else '')}\t{marks}", flush=True)
    (out / f"{k}.html.gz").write_bytes(gzip.compress(t.encode()))
    time.sleep(2)

"""Prova temporanea (da togliere): pagine campione dei siti di agenzie per negozi e uffici a Padova."""
import gzip, re, sys, time
from pathlib import Path
import requests
URLS = {
 "tr_immobili": "https://www.tecnorete.it/annunci/immobili/veneto/padova/padova.html",
 "tr_negozi": "https://www.tecnorete.it/annunci/negozi/veneto/padova/padova.html",
 "tr_vend_neg": "https://www.tecnorete.it/vendita/negozio/padova/padova.html",
 "tr_scheda": "https://www.tecnorete.it/vendita/negozio/padova/padova/60659727.html",
 "tc_impresa": "https://www.tecnocasa.it/annunci/immobili-impresa/veneto/padova/padova.html",
 "tc_scheda_neg": "https://www.tecnocasa.it/vendita/negozio/padova/padova/60659727.html",
 "iad_comm": "https://www.iad-italia.it/annunci/padova-028/vendita/immobile-ad-uso-commerciale",
 "iad_comm2": "https://www.iad-italia.it/annunci/padova-028/vendita/immobile-ad-uso-commerciale?page=2",
 "aged_neg": "https://agedicase.it/tipo-di-immobile/negozio/",
 "aged_uff": "https://agedicase.it/tipo-di-immobile/ufficio/",
 "aged_comm": "https://agedicase.it/tipo-di-immobile/commerciale/",
 "aged_scheda": "https://agedicase.it/propriet%C3%A0/padova-centro-storico-vendesi-muri-di-negozio/",
 "gab_q": "https://www.gabetti.it/vendita/padova?typology=negozio",
 "gab_q2": "https://www.gabetti.it/vendita/padova?tipologia=negozi",
 "remax_neg_alb": "https://www.remax.it/vendita-negozi/albignasego",
 "remax_neg_abano": "https://www.remax.it/vendita-negozi/abano-terme",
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

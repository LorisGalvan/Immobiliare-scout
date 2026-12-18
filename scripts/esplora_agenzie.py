"""ESPLORAZIONE (temporanea): agenzie attive nell'archivio e com'è fatto il loro sito.

1. dall'archivio: agenzie con annunci attivi, quanti, in quali comuni
2. dalle descrizioni: i siti web/email delle agenzie (www.xxx.it, info@xxx.it)
3. per ogni sito: risponde? blocca? che gestionale usa? c'è una pagina con gli annunci? robots.txt?

Uso: python scripts/esplora_agenzie.py archivio.sqlite [siti_extra.txt]
"""
from __future__ import annotations

import collections
import json
import re
import sqlite3
import sys
import time
import urllib.robotparser
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
ESCLUSI = ("gmail.", "libero.", "hotmail.", "yahoo.", "alice.", "tiscali.", "virgilio.", "outlook.",
           "live.", "icloud.", "pec.", "legalmail", "immobiliare.it", "idealista.", "casa.it", "subito.",
           "wikicasa", "facebook.", "instagram.", "google.", "youtube.", "whatsapp", "fastweb", "tin.it",
           "email.it", "aruba", "teletu", "inwind", "matterport", "kuula", "bit.ly", "linkedin", "tiktok")
FIRME = {
    "gestionaleimmobiliare (GI)": ["gestionaleimmobiliare", "gestim"],
    "getrix (Immobiliare.it)": ["getrix", "immobiliare.it/agenzie-siti", "siti.immobiliare.it", "imm.re"],
    "miogest": ["miogest"],
    "realsmart": ["realsmart"],
    "cometa": ["cometaimmobiliare", "cometa.it"],
    "ecoimmobiliare/ecosoft": ["ecosoft", "ecoimmobiliare"],
    "idealista tools": ["idealista.com/pro", "idealistatools"],
    "casafari/kyero": ["casafari", "kyero"],
    "wordpress": ["wp-content"],
    "wp houzez": ["houzez"],
    "wp realhomes": ["realhomes", "inspiry"],
    "wp estatik": ["estatik"],
    "wp easy real estate": ["easy-real-estate", "es_property"],
    "wix": ["wix.com", "wixstatic"],
    "joomla": ["/media/jui/", "joomla"],
    "tecnocasa": ["tecnocasa"],
    "tempocasa": ["tempocasa"],
    "gabetti": ["gabetti"],
    "remax": ["remax"],
    "toscano": ["toscano"],
    "frimm": ["frimm"],
    "medialab/agimm": ["agimm"],
    "immobilsoft": ["immobilsoft"],
    "fullcasa": ["fullcasa"],
    "cloudflare": ["cf-ray", "__cf_bm", "challenge-platform"],
    "datadome": ["datadome"],
    "next.js": ["__next_data__"],
    "json-ld RealEstate": ['"@type":"realestatelisting"', '"@type": "realestatelisting"', '"offers"'],
}
PAROLE_LISTA = ("vendita", "immobili", "annunci", "proprieta", "proprietà", "ricerca", "compra", "case")


def norm_agenzia(s: str) -> str:
    s = (s or "").lower()
    s = re.sub(r"[^a-z0-9àèéìòù ]+", " ", s)
    s = re.sub(r"\b(s\.?r\.?l\.?s?|s\.?a\.?s|s\.?n\.?c|di|srl|sas|snc|immobiliare|agenzia|immobili)\b", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def dominio(s: str) -> str | None:
    s = s.lower().strip(".,;:)(/ ")
    s = re.sub(r"^https?://", "", s).split("/")[0]
    s = re.sub(r"^www\d?\.", "", s)
    if not re.match(r"^[a-z0-9\-]+(\.[a-z0-9\-]+)*\.(it|com|net|eu|biz|info|org|casa|house|immo|immobiliare)$", s):
        return None
    if any(e in s for e in ESCLUSI):
        return None
    return s


def agenzie(db: str) -> list[dict]:
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    righe = con.execute("""SELECT agenzia, comune, source, descrizione FROM annunci
                           WHERE attivo=1 AND COALESCE(privato,0)=0 AND COALESCE(agenzia,'')<>''""").fetchall()
    gruppi: dict[str, dict] = {}
    for r in righe:
        k = norm_agenzia(r["agenzia"])
        if not k:
            continue
        g = gruppi.setdefault(k, {"nome": r["agenzia"], "annunci": 0, "comuni": collections.Counter(),
                                  "fonti": collections.Counter(), "domini": collections.Counter()})
        g["annunci"] += 1
        g["comuni"][r["comune"] or "Verona"] += 1
        g["fonti"][r["source"]] += 1
        testo = r["descrizione"] or ""
        for m in re.findall(r"(?:https?://|www\.)[^\s<>\"']+", testo, re.I):
            d = dominio(m)
            if d:
                g["domini"][d] += 1
        for m in re.findall(r"[\w.\-]+@([\w\-]+(?:\.[\w\-]+)+)", testo):
            d = dominio(m)
            if d:
                g["domini"][d] += 1
    out = []
    for k, g in gruppi.items():
        out.append({"chiave": k, "nome": g["nome"], "annunci": g["annunci"],
                    "comuni": dict(g["comuni"].most_common(4)), "fonti": dict(g["fonti"]),
                    "domini": [d for d, n in g["domini"].most_common(3)]})
    out.sort(key=lambda x: -x["annunci"])
    return out


def prova_sito(dom: str, s: requests.Session) -> dict:
    res: dict = {"dominio": dom}
    for base in (f"https://www.{dom}/", f"https://{dom}/", f"http://www.{dom}/"):
        try:
            r = s.get(base, timeout=20, allow_redirects=True)
        except Exception as e:  # noqa: BLE001
            res["errore"] = type(e).__name__
            continue
        res.update({"url": r.url, "stato": r.status_code, "server": r.headers.get("server", ""),
                    "byte": len(r.content)})
        res.pop("errore", None)
        break
    else:
        return res
    testo = r.text
    basso = testo.lower() + " " + " ".join(f"{k}: {v}" for k, v in r.headers.items()).lower()
    res["piattaforma"] = [n for n, ff in FIRME.items() if any(f in basso for f in ff)]
    soup = BeautifulSoup(testo, "lxml")
    res["titolo"] = (soup.title.string or "").strip()[:80] if soup.title else ""
    link = []
    for a in soup.find_all("a", href=True):
        h = urljoin(r.url, a["href"])
        if urlparse(h).netloc.replace("www.", "") != urlparse(r.url).netloc.replace("www.", ""):
            continue
        t = (a.get_text(" ", strip=True) + " " + h).lower()
        if any(p in t for p in PAROLE_LISTA):
            link.append(h)
    link = list(dict.fromkeys(link))
    res["link_lista"] = link[:6]
    # robots.txt
    try:
        rp = urllib.robotparser.RobotFileParser()
        rr = s.get(urljoin(r.url, "/robots.txt"), timeout=10)
        rp.parse(rr.text.splitlines() if rr.status_code == 200 else [])
        res["robots_ok"] = rp.can_fetch(UA, link[0] if link else r.url)
    except Exception:  # noqa: BLE001
        res["robots_ok"] = None
    # prova la prima pagina-lista: quante schede-annuncio ci sono?
    if link and r.status_code == 200:
        time.sleep(2)
        try:
            l = s.get(link[0], timeout=20)
            ls = BeautifulSoup(l.text, "lxml")
            prezzi = re.findall(r"€\s?\d{1,3}(?:\.\d{3})+|\d{1,3}(?:\.\d{3})+\s?€", l.text)
            schede = {urljoin(l.url, a["href"]) for a in ls.find_all("a", href=True)
                      if re.search(r"(immobile|annuncio|scheda|dettaglio|property|rif|/\d{3,})", a["href"], re.I)}
            res["lista"] = {"url": l.url, "stato": l.status_code, "prezzi_visti": len(prezzi),
                            "link_schede": len(schede), "esempi": sorted(schede)[:3],
                            "piattaforma": [n for n, ff in FIRME.items() if any(f in l.text.lower() for f in ff)]}
        except Exception as e:  # noqa: BLE001
            res["lista"] = {"errore": type(e).__name__}
    return res


def main():
    db = sys.argv[1]
    extra = []
    if len(sys.argv) > 2:
        extra = [x.strip() for x in open(sys.argv[2], encoding="utf-8") if x.strip() and not x.startswith("#")]
    ag = agenzie(db)
    print(f"AGENZIE ATTIVE: {len(ag)}, annunci d'agenzia: {sum(a['annunci'] for a in ag)}")
    print("===AGENZIE_JSON_INIZIO===")
    print(json.dumps(ag[:250], ensure_ascii=False))
    print("===AGENZIE_JSON_FINE===")
    domini = []
    for a in ag:
        for d in a["domini"][:1]:
            if d not in domini:
                domini.append(d)
    for d in extra:
        d2 = dominio(d)
        if d2 and d2 not in domini:
            domini.append(d2)
    print(f"SITI DA PROVARE: {len(domini)}")
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept-Language": "it-IT,it;q=0.9"})
    risultati = []
    for d in domini[:200]:
        r = prova_sito(d, s)
        print(json.dumps(r, ensure_ascii=False))
        risultati.append(r)
        time.sleep(1)
    print("===SITI_JSON_INIZIO===")
    print(json.dumps(risultati, ensure_ascii=False))
    print("===SITI_JSON_FINE===")


if __name__ == "__main__":
    main()

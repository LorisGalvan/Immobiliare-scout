"""Padova: negozi e uffici in vendita letti direttamente dai siti delle agenzie (non dai portali).

Servono a dare il quadro del mercato (e più annunci per le medie di zona), NON alla lista dei privati:
nella pagina ``padova/`` stanno in un elenco a parte ("Agenzie").

Siti che a Padova pubblicano negozi e uffici e rispondono ai computer di GitHub (prova del 28/12/2026):
- RE/MAX: ``/vendita-negozi/{comune}`` e ``/vendita-uffici/{comune}`` (stesso formato dei lettori di Verona);
- iad: ``/annunci/padova-028/vendita/immobile-ad-uso-commerciale`` (tutta la provincia, pochi annunci);
- Agedicase (agenzia di Padova specializzata in commerciale, sito WordPress Houzez): pagine per tipo.
Tecnocasa/Tecnorete, Tempocasa e Dove.it sul loro sito mostrano solo case; Gabetti ignora il filtro per tipo.
"""
from __future__ import annotations

import json
import logging
import re

from bs4 import BeautifulSoup

from .scrapers.agenzie import IAD, REMAX, _prima, next_flight, nuxt_dati, nuxt_risolvi
from .scrapers.base import BloccatoError
from .territori import slug

log = logging.getLogger(__name__)
AGEDICASE = "https://agedicase.it"
NON_NEGOZI = re.compile(r"capannon|magazzin|laborator|deposito|terreno|garage|box auto|posto auto", re.I)


def _tipo(t: str) -> str:
    return "Ufficio" if re.search(r"uffic|studio", t or "", re.I) else "Negozio"


def _voce(fonte, sid, url, titolo, comune, prezzo, mq, agenzia, lat=None, lon=None, img=None, desc="", data=None,
          tipo="Negozio"):
    return dict(id=f"{fonte.lower().replace('/', '')}:{sid}", fonte=fonte, url=url, titolo=titolo.strip(),
                desc=re.sub(r"\s+", " ", desc or "")[:700], comune=comune, tipo=tipo, prezzo=prezzo, mq=mq, data=data,
                inserz=agenzia or fonte, noag=False, lat=lat, lon=lon, img=img, indirizzo=None, cat="ag")


def _get(client, url):
    try:
        return client.get(url)
    except (BloccatoError, PermissionError, RuntimeError) as e:
        log.warning("Padova agenzie: %s (%s)", url, e)
        return None


# ------------------------------------------------------------------ RE/MAX
def remax_commerciali(html: str, comune: str) -> list[dict]:
    f = next_flight(html)
    if not f:
        return []
    url_per_codice = {}
    for u in re.findall(r'https://[a-z0-9-]+\.remax\.it/vendita-[^"\\\s]+', html + f):
        m = re.search(r"-(\d+-\d+)$", u)
        if m:
            url_per_codice.setdefault(m.group(1), u)
    dec, out, visti = json.JSONDecoder(), [], set()
    for m in re.finditer(r'\{"property":\{"id"', f):
        try:
            p = dec.raw_decode(f[m.start():])[0]["property"]
        except (ValueError, KeyError):
            continue
        if p.get("id") in visti:
            continue
        visti.add(p.get("id"))
        tipo = str(p.get("propertyType") or "")
        if p.get("contractType") != "vendita" or p.get("macroCategory") != "commerciale" or p.get("isSold") \
                or tipo not in ("negozio", "ufficio") or (p.get("city") or "").lower() != comune.lower():
            continue
        code = str(p.get("code"))
        via = (p.get("address") or "").strip()
        out.append(_voce("RE/MAX", code, url_per_codice.get(code) or f"{REMAX}/vendita-{tipo}i/{slug(comune)}",
                         f"{tipo.capitalize()}{' in ' + via if via else ''} - {p.get('neighborhood') or comune}", comune,
                         p.get("price"), p.get("totalArea"), p.get("agencyName") or "RE/MAX",
                         p.get("latitude"), p.get("longitude"), p.get("mainPhotoUrl"),
                         data=str(p.get("publishedAt") or "")[:10] or None, tipo=_tipo(tipo)))
    return out


def remax(client, comuni) -> list[dict]:
    out = {}
    for c in comuni:
        for tipo in ("negozi", "uffici"):
            r = _get(client, f"{REMAX}/vendita-{tipo}/{slug(c)}")
            if r is not None and r.status_code == 200:
                for v in remax_commerciali(r.text, c):
                    out[v["id"]] = v
    return list(out.values())


# ------------------------------------------------------------------ iad
def iad_commerciali(html: str, comuni) -> tuple[list[dict], int]:
    """(annunci dei comuni seguiti, quante schede c'erano nella pagina)."""
    data, out, n = nuxt_dati(html), [], 0
    nomi = {c.lower(): c for c in comuni}
    for i, v in enumerate(data):
        if not (isinstance(v, dict) and "propertyListingRef" in v):
            continue
        r = nuxt_risolvi(data, i) or {}
        n += 1
        comune = nomi.get(str((r.get("location") or {}).get("place") or "").lower())
        titolo = r.get("title") or ""
        if r.get("transactionType") != "sale" or comune is None or NON_NEGOZI.search(titolo):
            continue
        ref = str(r.get("propertyListingRef"))
        sup = next((x.get("value") for x in r.get("surfaceList") or []
                    if isinstance(x, dict) and x.get("type") == "living-area"), None)
        out.append(_voce("iad", ref, f"{IAD}/annuncio/{(r.get('slugs') or {}).get('it') or 'annuncio'}/r{ref}", titolo,
                         comune, (r.get("price") or {}).get("main"), sup, "iad Italia", img=_prima(r.get("photos")),
                         desc=r.get("description") or "", tipo=_tipo(titolo)))
    return out, n


def iad(client, comuni) -> list[dict]:
    out = {}
    for page in range(1, 6):
        r = _get(client, f"{IAD}/annunci/padova-028/vendita/immobile-ad-uso-commerciale" + (f"?page={page}" if page > 1 else ""))
        if r is None:
            break
        voci, n = iad_commerciali(r.text, comuni)
        if n == 0:
            break
        for v in voci:
            out[v["id"]] = v
    return list(out.values())


# ------------------------------------------------------------------ Agedicase (Houzez)
def _euro(t: str):
    m = re.search(r"([\d.]+)(?:,\d+)?", (t or "").replace("€", ""))
    return float(m.group(1).replace(".", "")) if m else None


def agedicase_elenco(html: str, comuni) -> list[dict]:
    s, out, visti = BeautifulSoup(html, "lxml"), [], set()
    for c in s.select("div.item-listing-wrap"):
        a = c.select_one("h2.item-title a")
        etichette = " ".join(x.get_text(" ", strip=True) for x in c.select(".hz-label, .label"))
        if a is None or not etichette or a["href"] in visti:   # i doppioni delle colonne laterali non hanno etichette
            continue
        visti.add(a["href"])
        tipo = (c.select_one("li.h-type") or c).get_text(" ", strip=True)
        prezzo = _euro((c.select_one(".item-price .price") or c).get_text(" ", strip=True))
        if "In vendita" not in etichette or "Commerciale" not in tipo or not prezzo or prezzo < 10000:
            continue
        titolo = a.get_text(" ", strip=True)
        if NON_NEGOZI.search(titolo):
            continue
        luogo = f"{titolo} {(c.select_one('address') or c).get_text(' ', strip=True)}".lower()
        comune = next((x for x in sorted(comuni, key=len, reverse=True)
                       if re.search(r"\b" + re.escape(x.lower()) + r"\b", luogo)), None)
        if comune is None:          # fuori da Padova e hinterland (Vicenza, Venezia...)
            continue
        mq = re.search(r"(\d+)", (c.select_one("li.h-area") or c).get_text(" ", strip=True))
        img = c.select_one("img")
        out.append(_voce("Agedicase", a["href"].rstrip("/").rsplit("/", 1)[-1], a["href"], titolo.title(), comune, prezzo,
                         float(mq.group(1)) if mq else None, "Agedicase",
                         img=img["src"] if img is not None and "placeholder" not in img.get("src", "") else None,
                         tipo=_tipo(tipo.split(",")[0])))
    return out


def agedicase(client, comuni) -> list[dict]:
    out = {}
    for tipo in ("negozio", "ufficio", "commerciale"):
        r = _get(client, f"{AGEDICASE}/tipo-di-immobile/{tipo}/")
        if r is not None and r.status_code == 200:
            for v in agedicase_elenco(r.text, comuni):
                out[v["id"]] = v
    return list(out.values())


LETTORI = {"RE/MAX": remax, "iad": iad, "Agedicase": agedicase}


def leggi(client, comuni) -> tuple[list[dict], dict[str, int]]:
    """-> (annunci delle agenzie, quanti per sito)."""
    tutti, conta = [], {}
    for nome, f in LETTORI.items():
        try:
            voci = f(client, comuni)
        except Exception as e:  # noqa: BLE001 - un sito che cambia non deve fermare gli altri
            log.error("Padova agenzie, %s: %s", nome, e)
            voci = []
        conta[nome] = len(voci)
        log.info("Padova agenzie, %s: %d negozi e uffici", nome, len(voci))
        tutti += voci
    return tutti, conta

"""Subito.it tramite Apify.

Subito rifiuta i computer di GitHub (rete Akamai, HTTP 403 "Access Denied" dal 23/11/2026), quindi
nei giri nel cloud si legge tramite un actor Apify, lanciato SOLO a mano (giro a pagamento).
L'actor riceve gli stessi URL di ricerca che usava il bot (una ricerca per fascia di prezzo).

Gli annunci restano ``subito:<id>``: sono gli stessi della lettura diretta, nessun doppione.
L'actor si sceglie in config (``subito_apify.attore``). La conversione accetta sia gli oggetti
originali di Subito (``urn`` + ``features``, gli stessi della pagina) sia righe "piatte".
Stesso token di Apify (``apify.token`` in config.local.yaml o SCOUT_APIFY_TOKEN).
"""
from __future__ import annotations

import logging
import os
import re
from collections import Counter

import requests

from ..geo.geocode import estrai_indirizzo
from ..models import Listing
from ..normalize import num, piano, si_no, stato
from . import subito
from .apify_immobiliare import ApifyErrore, _g, esegui_actor, token
from .base import fasce_prezzo

log = logging.getLogger(__name__)
SOURCE = subito.SOURCE
ATTORE = "memo23/subito-real-estate-scraper"
PROXY = {"useApifyProxy": True, "apifyProxyGroups": ["RESIDENTIAL"], "apifyProxyCountry": "IT"}


def url_ricerca(cfg: dict) -> list[str]:
    cats = cfg.get("scraping", {}).get("subito_categorie", ["appartamenti"])
    return [subito.search_url(cfg, 1, c, fz) for c in cats for fz in fasce_prezzo(cfg)]


def input_actor(cfg: dict) -> dict:
    """Input con i nomi di campo più comuni degli actor Subito (startUrls / urls, maxItems)."""
    p = cfg.get("subito_apify") or {}
    urls = url_ricerca(cfg)
    max_ = int(p.get("max_annunci", 1500))
    # memo23/subito-real-estate-scraper (dicembre 2026) vuole "searchUrls" (elenco di indirizzi, obbligatorio)
    return {"searchUrls": urls, "startUrls": [{"url": u} for u in urls], "urls": urls,
            "maxItems": max_, "maxResults": max_, "includeDetails": bool(p.get("descrizione", True)),
            "proxyConfiguration": PROXY, **(p.get("input_extra") or {})}


_PRIVATO = re.compile(r"privat|private|user|owner", re.I)
_AGENZIA = re.compile(r"agenz|azienda|company|professional|business|shop|pro\b", re.I)


def _privato(r: dict) -> bool | None:
    for k in ("isCompany", "company", "advertiser.company", "seller.isCompany", "isProfessional"):
        v = _g(r, k)
        if isinstance(v, bool):
            return not v
    for k in ("isPrivate", "private", "seller.isPrivate", "advertiser.isPrivate"):
        v = _g(r, k)
        if isinstance(v, bool):
            return v
    t = _g(r, "advertiserType", "sellerType", "advertiser.type", "seller.type", "userType")
    if isinstance(t, str):
        if _AGENZIA.search(t):
            return False
        if _PRIVATO.search(t):
            return True
    if isinstance(t, int):
        return t != 1          # Subito: type 1 = azienda
    return None


def a_listing(r: dict) -> Listing | None:
    if not isinstance(r, dict):
        return None
    # 1) oggetto originale di Subito (come nella pagina): stessa conversione della lettura diretta
    if isinstance(r.get("urn"), str) and "features" in r:
        return subito.parse_item(r)
    for k in ("item", "ad", "raw"):
        if isinstance(r.get(k), dict) and isinstance(r[k].get("urn"), str) and "features" in r[k]:
            return subito.parse_item(r[k])
    # 2) riga piatta
    url = str(_g(r, "url", "link", "urls.default") or "")
    m = re.search(r"(\d{6,})\.htm", url)
    urn = str(_g(r, "urn") or "")
    m2 = re.search(r"(\d+)$", urn)
    sid = (m2.group(1) if m2 else None) or (m.group(1) if m else None) or _g(r, "id", "adId", "listingId")
    prezzo = _g(r, "price.value", "price.amount", "priceValue", "price")
    prezzo = prezzo if isinstance(prezzo, (int, float)) else num(prezzo)
    if not sid or not prezzo:
        return None
    titolo = str(_g(r, "title", "subject", "name") or "")
    body = str(_g(r, "description", "body", "text") or "")
    privato = _privato(r)
    ag = _g(r, "advertiser.name", "seller.name", "agencyName", "agency.name", "shopName", "companyName")
    asc = _g(r, "elevator", "features.elevator")
    data = str(_g(r, "date", "publishedAt", "publicationDate", "createdAt") or "")
    return Listing(
        source=SOURCE, source_id=str(sid), url=url, titolo=titolo, descrizione=body,
        prezzo=prezzo, mq=num(_g(r, "size", "surface", "sqm", "mq", "features.size", "area")),
        piano=piano(_g(r, "floor", "features.floor")),
        ascensore=si_no(asc) if isinstance(asc, str) else (asc if isinstance(asc, bool) else None),
        bagni=int(num(_g(r, "bathrooms", "features.bathrooms")) or 0) or None,
        locali=int(num(_g(r, "rooms", "features.rooms", "room")) or 0) or None,
        stato=stato(_g(r, "condition", "buildingCondition", "features.building_condition")),
        stato_raw=_g(r, "condition", "buildingCondition", "features.building_condition"),
        privato=privato, agenzia=ag if privato is False else None,
        data_pubblicazione=data[:10] if re.match(r"\d{4}-\d{2}-\d{2}", data) else None,
        indirizzo=_g(r, "address") or estrai_indirizzo(titolo) or estrai_indirizzo(body),
        lat=num(_g(r, "latitude", "lat", "geo.map.latitude", "location.latitude", "coordinates.lat")),
        lon=num(_g(r, "longitude", "lon", "lng", "geo.map.longitude", "location.longitude", "coordinates.lng")),
        coord_precise=bool(_g(r, "latitude", "lat", "geo.map.latitude", "location.latitude")),
        tipologia=_g(r, "category", "category.friendlyName", "propertyType"),
    )


def scrape(cfg: dict) -> tuple[list[Listing], bool]:
    """(annunci, completa). Completa solo se l'esecuzione è finita e non ha toccato il limite
    di annunci: altrimenti gli annunci non visti non vengono segnati come rimossi."""
    tok = token(cfg)
    if not tok:
        log.error("Subito (Apify): manca il token Apify (SCOUT_APIFY_TOKEN)")
        return [], False
    p = cfg.get("subito_apify") or {}
    inp = input_actor(cfg)
    try:
        righe = esegui_actor(tok, p.get("attore", ATTORE), inp, int(p.get("attesa_max_min", 45)) * 60,
                             run_id=os.environ.get("SCOUT_APIFY_RUN"))
    except (ApifyErrore, requests.RequestException) as e:
        log.error("Subito (Apify): %s", e)
        return [], False
    res = {l.uid: l for l in map(a_listing, righe) if l}
    # campi dell'actor: servono a sistemare la conversione dopo il primo giro
    chiavi = Counter(k for x in righe if isinstance(x, dict) for k in x)
    log.info("Subito (Apify): campi delle righe: %s", ", ".join(k for k, _ in chiavi.most_common(40)))
    if righe and not res:
        log.error("Subito (Apify): %d righe ma nessun annuncio riconosciuto: va adattata la conversione", len(righe))
    log.info("Subito (Apify): %d righe, %d annunci (privati: %d, con coordinate: %d)", len(righe), len(res),
             sum(l.privato is True for l in res.values()), sum(bool(l.lat) for l in res.values()))
    completa = bool(res) and not getattr(righe, "parziale", False) and len(righe) < int(inp["maxItems"])
    return list(res.values()), completa

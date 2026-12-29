"""Wikicasa.it tramite Apify: portale con molti annunci di privati (inserimento gratuito).

Wikicasa blocca le richieste dirette del bot, quindi si usa l'actor
``stealth_mode/wikicasa-property-search-scraper`` (circa 3 $ ogni 1.000 annunci).
L'actor legge le pagine di elenco (``https://www.wikicasa.it/vendita-case/verona/?p=N``).
Un annuncio senza agenzia è di un privato. Stesso token di Apify (``apify.token``).
"""
from __future__ import annotations

import logging
import os
import re

import requests

from ..models import Listing
from .foto import prima_foto
from ..normalize import coord, num
from .apify_immobiliare import ApifyErrore, _g, esegui_actor, token

log = logging.getLogger(__name__)
SOURCE = "wikicasa"
BASE = "https://www.wikicasa.it"
ATTORE = "stealth_mode/wikicasa-property-search-scraper"


def url_pagine(cfg: dict) -> list[str]:
    w = cfg.get("wikicasa") or {}
    slug = w.get("slug") or (cfg.get("territorio") or {}).get("slug_immobiliare", "verona")
    base = f"{BASE}/vendita-case/{slug}/"
    return [base if p == 1 else f"{base}?p={p}" for p in range(1, int(w.get("pagine", 8)) + 1)]


def input_actor(cfg: dict) -> dict:
    w = cfg.get("wikicasa") or {}
    return {"urls": url_pagine(cfg), "ignore_url_failures": True,
            "max_items_per_url": int(w.get("annunci_per_pagina", 30)),
            "proxy": {"useApifyProxy": True, "apifyProxyGroups": ["RESIDENTIAL"], "apifyProxyCountry": "IT"}}


_PRIVATO_TXT = re.compile(r"\b(da privato|privato vende|vendo privatamente|vende privato|no agenzi\w*|"
                          r"astenersi agenzi\w*|senza agenzi\w*|no intermediari|niente agenzi\w*)\b", re.I)
_TIPO_PRIVATO = re.compile(r"privat|private|user|owner", re.I)


def privato_wikicasa(r: dict, ag: dict | None, testo: str) -> bool:
    """Privato se: niente agenzia, oppure l'inserzionista è indicato come privato, oppure lo dice il testo."""
    if not ag or not ag.get("name"):
        return True
    for k in ("advertiser_type", "user_typology", "user_type", "typology_name"):
        for d in (r, ag):
            v = d.get(k)
            if isinstance(v, str) and _TIPO_PRIVATO.search(v):
                return True
    if r.get("private") is True or ag.get("private") is True or r.get("is_private") is True:
        return True
    return bool(_PRIVATO_TXT.search(testo or ""))


def a_listing(r: dict) -> Listing | None:
    url = str(_g(r, "url") or "")
    m = re.search(r"/annuncio/(\d+)", url)
    rid = _g(r, "real_estate_id", "realestate_id", "id") or (m.group(1) if m else None)
    prezzo = _g(r, "price_sale", "price")
    prezzo = prezzo if isinstance(prezzo, (int, float)) else num(prezzo)
    if rid is None or not prezzo or _g(r, "rent") is True:
        return None
    if url.startswith("/"):
        url = BASE + url
    ag = r.get("agency") if isinstance(r.get("agency"), dict) else None
    nome_ag = (ag or {}).get("name")
    testo = f"{_g(r, 'title') or ''} {_g(r, 'description') or ''}"
    privato = privato_wikicasa(r, ag, testo)
    if privato:
        nome_ag = None
    return Listing(
        foto=prima_foto(r),
        source=SOURCE, source_id=str(rid), url=url or f"{BASE}/annuncio/{rid}",
        titolo=str(_g(r, "title") or " ".join(str(x) for x in (_g(r, "typology_name", "typology"), _g(r, "zone_name")) if x)),
        descrizione=str(_g(r, "description") or ""), prezzo=prezzo,
        mq=num(_g(r, "sqm", "surface")),
        bagni=int(num(_g(r, "bathrooms")) or 0) or None,
        locali=int(num(_g(r, "rooms")) or 0) or None,
        privato=privato, agenzia=nome_ag,
        indirizzo=_g(r, "address"),
        lat=coord(_g(r, "place_dto.latitude", "latitude")),
        lon=coord(_g(r, "place_dto.longitude", "longitude")),
        tipologia=_g(r, "typology_name", "typology"),
    )


def scrape(cfg: dict) -> tuple[list[Listing], bool]:
    """(annunci, completa). Si leggono solo le prime pagine: ``completa`` è False,
    così gli annunci non visti in questo giro non vengono segnati come rimossi."""
    tok = token(cfg)
    if not tok:
        log.error("Wikicasa: manca il token Apify (apify.token in config.local.yaml)")
        return [], False
    w = cfg.get("wikicasa") or {}
    try:
        righe = esegui_actor(tok, w.get("attore", ATTORE), input_actor(cfg), int(w.get("attesa_max_min", 30)) * 60,
                             run_id=os.environ.get("SCOUT_APIFY_RUN"))
    except (ApifyErrore, requests.RequestException) as e:
        log.error("Wikicasa: %s", e)
        return [], False
    res = {l.uid: l for l in map(a_listing, righe) if l}
    # riepilogo dei campi dell'inserzionista: serve a capire come Wikicasa distingue privati e agenzie
    from collections import Counter
    tipi = Counter(str((x.get("agency") or {}).get("user_typology_id")) for x in righe if isinstance(x, dict))
    chiavi = sorted({k for x in righe if isinstance(x, dict) and isinstance(x.get("agency"), dict) for k in x["agency"]})
    log.info("Wikicasa: user_typology_id %s; campi agency: %s", dict(tipi), ", ".join(chiavi))
    log.info("Wikicasa: %d righe, %d annunci in vendita (privati: %d)",
             len(righe), len(res), sum(l.privato is True for l in res.values()))
    return list(res.values()), False

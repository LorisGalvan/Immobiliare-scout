"""Casa.it (pagine salvate dal browser).

Gli annunci sono nello stato iniziale della pagina:
``window.__INITIAL_STATE__ = JSON.parse("...")`` -> ``search.list`` (venti per pagina).
Ogni annuncio ha prezzo, mq, piano, bagni, inserzionista e coordinate (``geoInfos``).
``search.surroundingsList`` contiene annunci dei comuni vicini: ignorati.
"""
from __future__ import annotations

import json
import logging
import re

from ..models import Listing
from .foto import prima_foto
from ..normalize import coord, num, piano

log = logging.getLogger(__name__)
SOURCE = "casa"
BASE = "https://www.casa.it"

_STATE_RE = re.compile(r'__INITIAL_STATE__\s*=\s*JSON\.parse\(("(?:[^"\\]|\\.)*")\)', re.S)


def stato_iniziale(html: str) -> dict | None:
    m = _STATE_RE.search(html)
    if not m:
        return None
    try:
        return json.loads(json.loads(m.group(1)))
    except ValueError:
        return None


def parse_item(it: dict) -> Listing | None:
    sid = it.get("id")
    if sid is None:
        return None
    f = it.get("features") or {}
    price = f.get("price") or {}
    prezzo = num((price.get("marker") or {}).get("originalPrice")) or num(price.get("value"))
    if price.get("show") is False:
        prezzo = None
    geo = it.get("geoInfos") or {}
    pub = it.get("publisher") or {}
    tipo_pub = (pub.get("publisherType") or "").lower()
    privato = True if tipo_pub.startswith("priv") else False if tipo_pub else None
    titolo = (it.get("title") or {}).get("main") or it.get("highlight") or ""
    if it.get("isAuction"):
        tipologia = "Asta"
    elif it.get("isProjectProfile") or it.get("projectData"):
        tipologia = "Progetto"
    else:
        tipologia = (it.get("propertyType") or "").capitalize() or None
    if (price.get("marker") or {}).get("hasPriceRange"):
        tipologia = "Progetto"
    indirizzo = geo.get("street") if geo.get("has_street") else None
    return Listing(
        foto=prima_foto(it),
        source=SOURCE, source_id=str(sid),
        url=BASE + it["uri"] if str(it.get("uri", "")).startswith("/") else it.get("uri", ""),
        titolo=titolo, descrizione=it.get("description") or "",
        prezzo=prezzo, mq=num(f.get("mq")),
        piano=piano(f.get("level")),
        bagni=int(f["bathrooms"]) if isinstance(f.get("bathrooms"), (int, float)) else None,
        locali=int(f["rooms"]) if isinstance(f.get("rooms"), (int, float)) else None,
        agenzia=None if privato else pub.get("publisherName"),
        privato=privato,
        indirizzo=indirizzo,
        lat=coord(geo.get("lat")), lon=coord(geo.get("lon")),
        coord_precise=bool(geo.get("has_street") and geo.get("show_address")),
        tipologia=tipologia,
    )


def parse_search_page(html: str) -> tuple[list[Listing], int | None]:
    st = stato_iniziale(html)
    if not st:
        return [], None
    search = st.get("search") or {}
    out = [l for l in (parse_item(it) for it in search.get("list") or []) if l]
    tot = (search.get("paginator") or {}).get("totalPages")
    return out, tot if isinstance(tot, int) else None


# ------------------------------------------------------------------ lettura diretta (dal telefono del negozio)
def search_url(cfg: dict, page: int = 1) -> str:
    """Ricerca per comune, annunci più recenti per primi. Modello in ``telefono.casa_url``."""
    t = cfg.get("territorio", {})
    slug = ((cfg.get("portali_apify") or {}).get("casa") or {}).get("slug") \
        or t.get("slug_immobiliare") or t.get("comune", "verona").lower()
    modello = (cfg.get("telefono") or {}).get("casa_url") or BASE + "/vendita/residenziale/{slug}/"
    url = modello.format(slug=slug)
    return url if page == 1 else url + ("&" if "?" in url else "?") + f"page={page}"


def scrape(cfg: dict, client) -> tuple[list[Listing], bool]:
    """Restituisce (annunci, completo). Completo solo se sono state lette tutte le pagine dichiarate:
    Casa.it mostra al massimo circa 19 pagine per ricerca, quindi a Verona l'elenco resta parziale
    e nessun annuncio viene segnato come sparito."""
    from .base import BloccatoError
    max_pag = int(cfg.get("scraping", {}).get("max_pagine", 40))
    tutti: dict[str, Listing] = {}
    page, tot = 1, None
    while page <= max_pag and (tot is None or page <= tot):
        try:
            r = client.get(search_url(cfg, page))
        except (BloccatoError, PermissionError, RuntimeError) as e:
            log.error("Casa.it: %s", e)
            return list(tutti.values()), False
        if r.status_code == 404:
            break
        annunci, tot_pag = parse_search_page(r.text)
        tot = tot_pag or tot
        log.info("Casa.it %s pag %d/%s: %d annunci", cfg.get("territorio", {}).get("comune", ""), page, tot, len(annunci))
        if not annunci:
            break
        for a in annunci:
            tutti[a.source_id] = a
        page += 1
    completo = tot is not None and page > tot
    return list(tutti.values()), completo and bool(tutti)

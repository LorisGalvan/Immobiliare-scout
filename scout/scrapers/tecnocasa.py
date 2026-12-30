"""Tecnocasa e Tecnorete (sito della rete, tecnocasa.it): annunci di tutte le agenzie affiliate.

Non è un portale con filtri anti-bot: il sito risponde normalmente anche dai computer di GitHub
(prova del 18/12/2026) e robots.txt non vieta nulla. Il gruppo pubblica sullo stesso elenco
gli annunci delle agenzie Tecnocasa e Tecnorete (a Verona circa 44 agenzie).

Pagina elenco: ``/annunci/immobili/{regione}/{provincia}/{comune}.html`` e ``.../pag-N``.
Gli annunci sono nell'attributo ``:estates`` del componente ``<estates-index>`` (JSON),
le pagine in ``:pagination`` (15 annunci per pagina). L'elenco ha prezzo, prezzo precedente
(ribasso), superficie, tipologia e via; NON ha coordinate, nome dell'agenzia e descrizione:
quelli arrivano dalla scheda (``<estate-show-v1 :estate=...>``), che si scarica solo per gli
annunci nuovi (con un tetto per giro, gli altri al giro dopo).
"""
from __future__ import annotations

import json
import logging
import re

from bs4 import BeautifulSoup

from ..models import Listing
from ..normalize import coord, num, piano, si_no

log = logging.getLogger(__name__)
SOURCE = "tecnocasa"
BASE = "https://www.tecnocasa.it"
# tipologie dell'indirizzo della scheda che non sono case
TIPI_NO = ("box-posti-auto", "terreni", "terreno")


def _attr_json(html: str, tag: str, attr: str):
    el = BeautifulSoup(html, "lxml").find(tag)
    if el is None or attr not in el.attrs:
        return None
    try:
        return json.loads(el.attrs[attr])
    except ValueError:
        return None


def _tipo_da_url(url: str) -> str | None:
    m = re.search(r"/vendita/([^/]+)/", url or "")
    return m.group(1) if m else None


def _indirizzo(subtitle: str, comune: str | None) -> str | None:
    """"Verona, Via tamburino sardo - Santa Lucia" -> "Via tamburino sardo" (la zona dopo il trattino
    è il quartiere secondo l'agenzia). Senza "via/piazza/..." niente indirizzo."""
    parti = (subtitle or "").split(",", 1)
    via = parti[1] if len(parti) > 1 else ""
    via = via.split(" - ")[0].strip()
    if not re.search(r"\b(via|viale|v\.le|piazza|p\.zza|piazzale|corso|vicolo|largo|lungadige|stradone|strada|"
                     r"contrada|localit[aà]|loc\.|borgo|circonvallazione|lungo|regaste|interrato)\b", via, re.I):
        return None
    return via


def prima_foto(e: dict) -> str | None:
    """La foto principale (quella che si vede nell'elenco): nell'elenco ``images``, nella scheda
    ``media.images``; di solito si prende il formato piccolo ``card`` (332x332, basta per leggere
    una scritta grande come "VENDUTO")."""
    imgs = e.get("images") or (e.get("media") or {}).get("images") or []
    imgs = [i for i in imgs if isinstance(i, dict) and isinstance(i.get("url"), dict)]
    if not imgs:
        return None
    u = min(imgs, key=lambda i: i.get("order") or 0)["url"]
    return u.get("card") or u.get("detail_preview") or u.get("detail") or next(iter(u.values()), None)


def parse_estate(e: dict, comune: str | None = None) -> Listing | None:
    """Un annuncio dell'elenco (o della scheda: stessi campi principali)."""
    sid = e.get("id")
    url = e.get("detail_url") or ""
    if sid is None or not url:
        return None
    tipo = _tipo_da_url(url)
    if tipo in TIPI_NO:
        return None
    prezzo = num(e.get("numeric_price")) or num(e.get("price"))
    prezzo_prima = num(e.get("previous_price")) if e.get("is_discounted") or e.get("previous_price") else None
    titolo = (e.get("title") or "").strip()
    sub = (e.get("subtitle") or "").strip()
    return Listing(
        source=SOURCE, source_id=str(sid), url=url,
        titolo=f"{titolo} - {sub}" if sub else titolo,
        prezzo=prezzo,
        mq=num(e.get("numeric_surface")) or num(e.get("surface")),
        bagni=int(num(e.get("bathrooms"))) if num(e.get("bathrooms")) else None,
        locali=int(num(e.get("rooms"))) if num(e.get("rooms")) else None,
        privato=False,
        indirizzo=_indirizzo(sub, comune),
        coord_precise=False,
        tipologia=re.sub(r"\s+in vendita$", "", titolo, flags=re.I) or tipo,
        comune=comune,
        prezzo_ribassato_da=prezzo_prima if prezzo_prima and prezzo and prezzo_prima > prezzo else None,
        foto=prima_foto(e),
    )


def parse_search_page(html: str, comune: str | None = None) -> tuple[list[Listing], int | None, int | None]:
    """Restituisce (annunci, pagine totali, annunci totali)."""
    el = BeautifulSoup(html, "lxml").find("estates-index")
    if el is None:
        return [], None, None
    try:
        estates = json.loads(el.attrs.get(":estates") or "[]")
        pag = json.loads(el.attrs.get(":pagination") or "{}")
    except ValueError:
        return [], None, None
    out = [l for l in (parse_estate(e, comune) for e in estates if isinstance(e, dict)) if l]
    tot_pag = pag.get("total_pages") if isinstance(pag.get("total_pages"), int) else None
    tot = pag.get("total_items") if isinstance(pag.get("total_items"), int) else None
    return out, tot_pag, tot


def _dato(e: dict, etichetta: str):
    for d in e.get("data") or []:
        if str(d.get("label", "")).lower() == etichetta.lower():
            return d.get("valore")
    return None


def parse_detail_page(html: str, l: Listing) -> Listing:
    """Completa l'annuncio con la scheda: coordinate, agenzia, descrizione, piano, ascensore."""
    e = _attr_json(html, "estate-show-v1", ":estate")
    if not isinstance(e, dict):
        return l
    desc = BeautifulSoup(e.get("description") or "", "lxml").get_text(" ", strip=True)
    if desc:
        l.descrizione = desc
    l.foto = prima_foto(e) or l.foto
    lat, lon = coord(e.get("latitude")), coord(e.get("longitude"))
    if lat and lon and e.get("show_map", 1) and e.get("publish_map", 1):
        l.lat, l.lon, l.coord_precise = lat, lon, True
    via = _dato(e, "Indirizzo") or e.get("address")
    if via:
        l.indirizzo = str(via)
    ag = e.get("agency") or {}
    rete = {"tec": "Tecnocasa", "tcr": "Tecnorete"}.get(str(ag.get("network") or e.get("network") or ""), "Tecnocasa")
    if ag.get("name"):
        l.agenzia = f"Affiliato {rete}: {ag['name']}"
    f = e.get("features") or {}
    l.piano = piano(f.get("floor")) or l.piano
    l.ascensore = si_no(f.get("elevator_immo"))
    if f.get("bathrooms"):
        l.bagni = int(num(f.get("bathrooms")) or 0) or l.bagni
    if (pub := e.get("last_published_at")):
        l.data_pubblicazione = str(pub)[:10]
    prop = str(f.get("property_type") or _dato(e, "Tipo proprieta") or "")
    if prop and "intera" not in prop.lower():
        # es. nuda proprietà: lo riconosce la pulizia dal testo
        l.descrizione = f"{prop}. {l.descrizione or ''}".strip()
    if f.get("renovation_year") or f.get("inside_renovation_year"):
        l.stato_raw = f"ristrutturato {f.get('inside_renovation_year') or f.get('renovation_year')}"
    return l


def search_url(cfg: dict, page: int = 1) -> str:
    t = cfg.get("territorio", {})
    tc = cfg.get("tecnocasa") or {}
    regione = tc.get("regione", "veneto")
    provincia = tc.get("provincia", t.get("subito_provincia") or "verona")
    slug = t.get("tecnocasa_slug") or t.get("slug_immobiliare") or str(t.get("comune", "verona")).lower()
    url = f"{BASE}/annunci/immobili/{regione}/{provincia}/{slug}.html"
    return url if page == 1 else f"{url}/pag-{page}"


def scrape(cfg: dict, client) -> tuple[list[Listing], bool]:
    """Restituisce (annunci, completo): completo se sono state lette tutte le pagine dell'elenco."""
    from .base import BloccatoError
    comune = cfg.get("territorio", {}).get("comune")
    max_pag = int((cfg.get("tecnocasa") or {}).get("max_pagine", 60))
    tutti: dict[str, Listing] = {}
    page, tot_pag, tot = 1, None, None
    while page <= max_pag and (tot_pag is None or page <= tot_pag):
        try:
            r = client.get(search_url(cfg, page))
        except (BloccatoError, PermissionError, RuntimeError) as e:
            log.error("Tecnocasa: %s", e)
            return list(tutti.values()), False
        if r.status_code == 404:
            log.warning("Tecnocasa: pagina inesistente %s (nome del comune diverso? imposta tecnocasa_slug)",
                        search_url(cfg, page))
            return list(tutti.values()), False
        annunci, tp, tt = parse_search_page(r.text, comune)
        tot_pag, tot = tp or tot_pag, tt or tot
        log.info("Tecnocasa %s pag %d/%s: %d annunci", comune or "", page, tot_pag, len(annunci))
        if not tp:        # nessun elenco, oppure 0 pagine: in quel comune non ci sono annunci
            break
        for a in annunci:
            tutti[a.source_id] = a
        page += 1
    completo = tot_pag is not None and page > tot_pag
    return list(tutti.values()), completo


def arricchisci(client, l: Listing) -> Listing:
    try:
        r = client.get(l.url)
        return parse_detail_page(r.text, l)
    except Exception as e:  # noqa: BLE001
        log.warning("Tecnocasa: scheda non scaricata %s: %s", l.url, e)
        return l

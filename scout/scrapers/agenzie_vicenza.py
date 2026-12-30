"""Siti delle agenzie di Vicenza e dintorni (prova del 30/12/2026: rispondono alle richieste semplici).

Come per Verona ogni sito ha il suo lettore: legge tutto l'elenco una volta e tiene solo gli annunci
dei comuni seguiti; la scheda si scarica solo per gli annunci nuovi. Qui restano anche negozi e uffici
(possibili cambi d'uso, li smista poi ``commerciali.py``).
"""
from __future__ import annotations

import logging
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..models import Listing
from ..normalize import coord, num, piano
from .agenzie import _pagina_vuota, _piano, euro, get_agenzie

log = logging.getLogger(__name__)

_NO = re.compile(r"terren|lott[oi]\b|garage|\bbox\b|post[oi] auto|capannon|attivit|azienda|affitt|locazion")


def tipo_no(tipo: str | None) -> bool:
    """Cose che non sono case né locali trasformabili. "Trilocale con garage" resta: conta il tipo."""
    return bool(_NO.search(re.split(r"\b(?:con|e|più|piu)\b|\+", (tipo or "").lower())[0]))


def comune_scritto(luogo: str | None, cfg: dict) -> str | None:
    """Comune seguito scritto per intero nel campo del luogo ("Torri di Quartesolo (VI) Marola").
    Niente nomi di quartiere: "Centro" o "San Giacomo" ci sono in ogni comune."""
    from ..territori import tutti_i_comuni
    p = " " + _piano(re.sub(r"\((?:VI|vi)\)", " ", luogo or "")) + " "
    for n in sorted(tutti_i_comuni(cfg), key=len, reverse=True):
        if f" {_piano(n)} " in p:
            return n
    return None


def _testo(el) -> str:
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)) if el is not None else ""


def _int(v) -> int | None:
    n = num(v)
    return int(n) if n else None


def _cerca(regola: str, testo: str):
    m = re.search(regola, testo, re.I)
    return m.group(1) if m else None


def _pagine(nome: str, client, indirizzo, elenco, cfg: dict) -> tuple[list[Listing], bool]:
    """Legge le pagine finché ce ne sono. ``elenco(html, cfg)`` -> (annunci dei comuni seguiti, chiavi di
    tutte le schede della pagina): se una pagina non porta schede nuove l'elenco è finito."""
    from .base import BloccatoError
    tutti: dict[str, Listing] = {}
    viste: set[str] = set()
    for page in range(1, int(get_agenzie(cfg, "max_pagine", 40)) + 1):
        try:
            r = client.get(indirizzo(page))
        except (BloccatoError, PermissionError, RuntimeError) as e:
            log.error("%s: %s", nome, e)
            return list(tutti.values()), False
        if r.status_code == 404 and page > 1:
            break
        annunci, chiavi = elenco(r.text, cfg)
        if page == 1 and not chiavi:
            _pagina_vuota(nome, r)
            return [], False
        if not set(chiavi) - viste:
            break
        viste |= set(chiavi)
        tutti.update({a.source_id: a for a in annunci})
    else:
        log.info("%s: %d schede, %d nei comuni seguiti (elenco tagliato)", nome, len(viste), len(tutti))
        return list(tutti.values()), False
    log.info("%s: %d schede, %d nei comuni seguiti", nome, len(viste), len(tutti))
    return list(tutti.values()), True

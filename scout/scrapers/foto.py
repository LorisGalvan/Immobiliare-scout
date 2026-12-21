"""Foto principale di un annuncio letto come JSON (portali, Apify): serve al controllo della
scritta "VENDUTO" (``scout/foto_venduto.py``).

Ogni portale e ogni actor Apify chiama i campi a modo suo (``images``, ``photos``, ``media.images``,
``multimedia.photos[].urls``, ``thumbnail``, ``coverImage``...): invece di un elenco fisso si cerca
la prima foto nei campi che parlano di immagini, nell'ordine in cui arrivano (la prima è quella
che il portale mostra nell'elenco). Le planimetrie e i loghi delle agenzie si saltano.
"""
from __future__ import annotations

import re

_CHIAVI = re.compile(r"image|img|photo|foto|picture|thumb|cover|media|gallery|immagin", re.I)
_SALTA = re.compile(r"logo|avatar|floor|plan|planimetr|agency|agent|agenzi|advertiser|user|map|video|virtual", re.I)
_URL_IMG = re.compile(r"^https?://\S+?(?:\.(?:jpe?g|png|webp)(?:[?#]\S*)?$|/image|/images/|/img|/photo|/foto)", re.I)
# formati più piccoli prima: per leggere una scritta grande bastano e si scaricano in fretta
_FORMATI = ("card", "medium", "small", "thumbnail", "thumb", "m", "md", "large", "hd", "default", "url", "src",
            "uri", "href", "original")


def url_scaricabile(url: str) -> str:
    """Le foto di Subito senza formato rispondono "400": serve ``?rule=`` (prova del 21/12/2026:
    gallery-mobile-1x-auto = 388 px, abbastanza per leggere la scritta)."""
    if "images.sbito.it" in url and "rule=" not in url:
        return url.split("?")[0] + "?rule=gallery-mobile-1x-auto"
    return url


def _url(v) -> str | None:
    if isinstance(v, str):
        s = v.strip()
        if s.startswith("//"):
            s = "https:" + s
        return url_scaricabile(s) if _URL_IMG.search(s) and not _SALTA.search(s.rsplit("/", 1)[-1]) else None
    return None


def _cerca(v, prof: int, dentro: bool) -> str | None:
    if prof > 10:
        return None
    if isinstance(v, list):
        for x in v[:5]:
            if (u := _cerca(x, prof + 1, dentro)):
                return u
        return None
    if isinstance(v, dict):
        if dentro:
            # dentro una foto: prima i formati piccoli, poi qualsiasi indirizzo d'immagine
            for k in _FORMATI:
                if (u := _url(v.get(k))):
                    return u
            if isinstance(v.get("cdn_base_url"), str):        # Subito
                return url_scaricabile(v["cdn_base_url"])
        for k, x in v.items():
            if _SALTA.search(str(k)):
                continue
            img = dentro or bool(_CHIAVI.search(str(k)))
            if img and (u := _url(x)):
                return u
            if isinstance(x, (dict, list)) and (u := _cerca(x, prof + 1, img)):
                return u
        return None
    return _url(v) if dentro else None


def prima_foto(item) -> str | None:
    """Indirizzo della foto principale nell'annuncio (JSON), o None."""
    try:
        return _cerca(item, 0, False)
    except RecursionError:
        return None

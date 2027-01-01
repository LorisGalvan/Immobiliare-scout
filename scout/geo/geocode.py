"""Geocoding degli indirizzi con Nominatim (OpenStreetMap) e cache su SQLite."""
from __future__ import annotations

import json
import logging
import re
import sqlite3
import time

import requests

log = logging.getLogger(__name__)

NOMINATIM = "https://nominatim.openstreetmap.org/search"

_PREFISSI = (r"(?:via|viale|v\.le|piazza|p\.zza|piazzale|corso|c\.so|vicolo|lungadige|largo|stradone|"
             r"strada|circonvallazione|contr[àa]|contrada|salita|vicoletto|interrato|stradella)")
_NOME = r"[A-ZÀ-Üa-zà-ü'\.]+(?:\s+[A-ZÀ-Üa-zà-ü'\.]+){0,4}?"
# 1) "via Mameli 12" (con numero civico)  2) "via Mameli," (senza numero, chiuso da punteggiatura/parola)
_VIA_NUM_RE = re.compile(rf"\b({_PREFISSI}\s+{_NOME}),?\s+(\d{{1,4}}(?:/?[a-zA-Z])?)\b", re.IGNORECASE)
_VIA_RE = re.compile(rf"\b({_PREFISSI}\s+{_NOME})(?=\s*[,.;:\n(]|\s+(?:a|in|di|zona|vicino|con|al|nel|nei|presso)\b|\s*$)",
                     re.IGNORECASE)


# dove sta l'agenzia, non la casa: "Agenzia di Castel d'Azzano - Via P. Mascagni, 102", "www.... - Via Donizetti 3 - Tel"
_RECAPITO_PRIMA = re.compile(
    r"\b(?:agenzi[ae]|agenti|studio\s+immobiliare|affiliato|filiale|(?:nostr[aoie]|la)\s+(?:sede|uffici?o?)|negozio\s+vendite"
    r"|uffici[o]?\s+vendite|s\.?r\.?l|e-?mail|tel|cell|telefon\w+|contatt\w+|chiam\w+|vieni\s+a\s+trovarci"
    r"|(?:ti|vi)\s+aspettiamo)\b|www\.|@", re.I)
_RECAPITO_DOPO = re.compile(r"^[^\n]{0,40}?(?:\b(?:tel|cell|whatsapp|e-?mail|contattare)\b|www\.|@)", re.I)
# parole che riportano il discorso sulla casa: "l'agenzia X propone in via Mameli 12"
_CASA = re.compile(r"\b(?:propon\w*|vend(?:e|iamo|esi)|present\w+|offr\w+|disponibil\w+|appartament\w+|attic\w+|\w*local[ei]|vill\w+"
                   r"|cas[ae]|rustic\w+|immobil[ei]|palazzin\w+|residenz[ae]|unit[aà]|porzion\w+|situat[oi]|ubicat[oi])\b", re.I)
# "al piano interrato garage", "in una strada riservata", "nel corso degli anni", "una piazza e mezza": non sono vie
_NON_VIA = re.compile(r"^(?:interrato\s+(?!dell)|corso\s+(?:d['’]opera|degli\s+anni|del\s+tempo|di\s+(?:costruzione|ristrutturazione))\b"
                      r"|piazza\s+e\s+mezza|\S+\s+(?:e|ed|è|di\s+fronte|chius[ao]|privat[ao]|riservat[ao]|tranquill[ao]|alberat[ao]"
                      r"|intern[ao]|residenzial[ei]|senza|principal[ei]|poco|molto|silenzios[ao])\b)", re.I)


def recapito(testo: str, inizio: int, fine: int) -> bool:
    """La via in ``testo[inizio:fine]`` è quella dell'agenzia (recapiti, sede), non quella della casa?"""
    prima = testo[max(0, inizio - 90):inizio]
    casa = [m.end() for m in _CASA.finditer(prima)]
    sede = [m.end() for m in _RECAPITO_PRIMA.finditer(prima)]
    if sede and (not casa or sede[-1] > casa[-1]):
        return True
    return not casa and inizio > 300 and bool(_RECAPITO_DOPO.match(testo[fine:fine + 60]))


def estrai_indirizzo(testo: str) -> str | None:
    """Prova a trovare 'via X 12' nel titolo/descrizione di un annuncio (non la via dell'agenzia)."""
    if not testo:
        return None
    for regola in (_VIA_NUM_RE, _VIA_RE):
        for m in regola.finditer(testo):
            via = re.sub(r"\s+", " ", " ".join(g for g in m.groups() if g)).strip(" .")
            if len(via.split()) >= 2 and not _NON_VIA.match(via) and not recapito(testo, m.start(), m.end()):
                return via
    return None


class Geocoder:
    def __init__(self, db_path: str, user_agent: str, pausa_s: float = 1.1, attivo: bool = True):
        self.conn = sqlite3.connect(db_path)
        self.conn.execute("CREATE TABLE IF NOT EXISTS geocache (q TEXT PRIMARY KEY, res TEXT, ts REAL)")
        self.ua = user_agent
        self.pausa = pausa_s
        self.attivo = attivo
        self._last = 0.0

    def geocode(self, indirizzo: str, comune: str, provincia: str = "") -> tuple[float, float] | None:
        q = f"{indirizzo}, {comune} {provincia}, Italia".strip()
        row = self.conn.execute("SELECT res FROM geocache WHERE q=?", (q.lower(),)).fetchone()
        if row:
            res = json.loads(row[0])
            return tuple(res) if res else None
        if not self.attivo:
            return None
        wait = self.pausa - (time.time() - self._last)
        if wait > 0:
            time.sleep(wait)
        self._last = time.time()
        try:
            r = requests.get(NOMINATIM, params={"q": q, "format": "json", "limit": 1,
                                                "countrycodes": "it"},
                             headers={"User-Agent": self.ua}, timeout=20)
            r.raise_for_status()
            data = r.json()
        except (requests.RequestException, ValueError) as e:
            log.warning("geocoding fallito per %r: %s", q, e)
            return None
        res = None
        if data:
            # scarta risultati che sono solo il comune (indirizzo non trovato)
            if data[0].get("addresstype") not in ("city", "town", "village", "municipality", "county"):
                res = (float(data[0]["lat"]), float(data[0]["lon"]))
        self.conn.execute("INSERT OR REPLACE INTO geocache VALUES (?,?,?)",
                          (q.lower(), json.dumps(res), time.time()))
        self.conn.commit()
        return res

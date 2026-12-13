"""Contesto dell'immobile nei comuni vicini: centro, frazione o campagna.

La zona dice già dove sta il punto (vedi ``geo/abitati.py``). In più si legge l'annuncio: un rustico,
un casale o una casa "in aperta campagna" non si confronta con gli appartamenti del paese anche se
il punto sulla mappa cade dentro l'abitato (spesso è il centro del paese, messo dal portale quando
manca l'indirizzo). Questi annunci passano nella zona "campagna" del loro comune.
Vale solo per i comuni con le zone divise per contesto (non per Verona).
"""
from __future__ import annotations

import re

from .models import Listing

# tipo di immobile: nella tipologia o nel titolo (non "villa con rustico", che è una casa con annesso)
_TIPO = re.compile(r"(?<!con )(?<!e )(?<!più )\b(rustic[oi]|casal[ei]|cascin[ae]|casolar[ei]|casa colonica|"
                   r"fienil[ei]|barchess[ae]|corte (?:rurale|agricola|colonica)|podere|azienda agricola)\b", re.I)
# posizione: frasi della descrizione
_POSIZIONE = re.compile(r"\b(aperta campagna|piena campagna|immers[oa] (?:nella|in) campagna|"
                        r"in mezzo (?:alla campagna|ai campi|ai vigneti)|(?:casa|posizione|abitazione|immobile|"
                        r"proprietà) isolat[ao]|contesto (?:rurale|agricolo)|zona agricola|corte (?:rurale|agricola))\b",
                        re.I)


def motivo_campagna(l: Listing) -> str | None:
    """Perché l'annuncio è da campagna (testo trovato), oppure None."""
    for testo in (l.tipologia or "", l.titolo or ""):
        m = _TIPO.search(testo)
        if m:
            return m.group(1).lower()
    m = _POSIZIONE.search(l.descrizione or "")
    return m.group(1).lower() if m else None


def applica(listings: list[Listing], zone) -> dict[str, dict]:
    """Sposta nella zona campagna del comune gli annunci da campagna secondo il testo.
    Restituisce {uid: {"contesto", "abitato"}} per tutti gli annunci in zone con contesto."""
    if zone is None:
        return {}
    props = {z.nome: z.props for z in zone.zone}
    campagna = {z.props.get("comune"): z.nome for z in zone.zone if z.props.get("contesto") == "campagna"}
    out = {}
    for l in listings:
        p = props.get(l.microzona)
        if not p or not p.get("contesto"):
            continue
        if p["contesto"] != "campagna":
            perche = motivo_campagna(l)
            dest = campagna.get(p.get("comune"))
            if perche and dest:
                l.microzona = dest
                l.flags = [f for f in l.flags if not f.startswith("in campagna")] + \
                    [f"in campagna (dall'annuncio: \"{perche}\"): confrontato con la campagna del comune"]
                p = props[dest]
        out[l.uid] = {"contesto": p["contesto"], "abitato": p.get("abitato") or l.microzona}
    return out

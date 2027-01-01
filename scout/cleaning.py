"""Pulizia: validazione, segnalazione dati dubbi, unione dei doppioni."""
from __future__ import annotations

import math
import re

from . import commerciali, doppioni
from .models import Listing
from .tipo_vendita import classifica_listing

TIPOLOGIE_NO = ("progetto", "box", "garage", "posto auto", "terreno", "ufficio", "negozio", "capannone",
                "magazzino", "laboratorio", "locale commerciale")


# vendita della sola nuda proprietà (l'usufrutto resta al venditore o a un terzo): non è un immobile
# che si può comprare e usare, quindi va scartato sempre, anche se è un'asta
_NUDA = re.compile(
    r"(?<!non\s)(?<!no\s)\bnud[ao]\s*-?\s*propr?(?:iet[aà]|ieta['’]|\.)"
    r"|\busufrutto\s+(?:riservato|vitalizio|a\s+favore|in\s+capo)\b"
    r"|\briserva\s+(?:di|d['’])\s?usufrutto\b|\bcon\s+(?:diritto\s+di\s+)?usufrutto\s+(?:al|alla|ai|del|della)\b"
    r"|\busufruttuari[oae]\b", re.I)


# vendita del solo usufrutto (tipico delle aste: "Diritto di usufrutto per la quota di 1/1"): stesso discorso,
# l'immobile non diventa mai davvero nostro. Non basta la parola "usufrutto" da sola
# ("verificare se ci sono problemi: usufrutto, abusi...", "libero da usufrutto").
_SOLO_USUFRUTTO = re.compile(
    r"\bdiritto\s+(?:di\s+|d['’]\s?)?usufrutto\s+(?:per\s+(?:la\s+)?quota|pari\s+a|(?:di|per)\s+1\s*/\s*1)"
    r"|\b(?:vendita|cessione)\s+(?:del(?:l['’])?\s?|di\s+)usufrutto\b", re.I)


MOTIVO_VENDUTO_FOTO = "venduto (scritta sulla foto)"


def nuda_proprieta(testo: str | None) -> bool:
    return bool(_NUDA.search(testo or ""))


def solo_usufrutto(testo: str | None) -> bool:
    return bool(_SOLO_USUFRUTTO.search(testo or ""))


def fuori_territorio(l: Listing, cfg: dict) -> str | None:
    """Comune scritto nel link di Dove.it, se non è uno dei nostri: quando in un comune ha pochi annunci,
    Dove.it ne aggiunge di altre città ("/vendita-case/sarnico/...")."""
    m = re.match(r"https?://www\.dove\.it/vendita-case/([^/]+)/", l.url or "") if l.source == "dove" else None
    if not m or l.microzona or l.lat is not None:
        return None
    from .territori import slug, tutti_i_comuni
    nostri = {slug(c) for c in tutti_i_comuni(cfg)} | {
        slug(f) for ff in ((cfg.get("controllo_zona") or {}).get("frazioni") or {}).values() for f in ff or []}
    return None if m.group(1) in nostri else m.group(1).replace("-", " ").title()


def valida(l: Listing, cfg: dict) -> tuple[bool, str | None]:
    """Restituisce (tenere, motivo_scarto). Aggiunge flag di dubbio a l.flags.

    Le aste (lette dal testo con ``tipo_vendita``) non entrano nella valutazione del territorio:
    il motivo di scarto inizia con "asta" e ``l.tipo_vendita`` dice di che tipo sono.
    Il controllo è l'ultimo, così "asta" vuol dire "annuncio altrimenti valido".
    """
    p = cfg.get("pulizia", {})
    esito = classifica_listing(l)
    l.tipo_vendita, l.indizi_vendita = esito.tipo, esito.indizi
    testo = f"{l.titolo} {l.descrizione}".lower()
    if l.venduto_foto:
        # l'agenzia ha messo "VENDUTO" sulla foto ma l'annuncio è ancora online: va nei Trend vendite
        return False, MOTIVO_VENDUTO_FOTO
    if altrove := fuori_territorio(l, cfg):
        return False, f"fuori dai comuni seguiti: {altrove}"
    if nuda_proprieta(f"{l.titolo or ''} {l.descrizione or ''} {l.tipologia or ''}"):
        return False, "nuda proprietà"
    if solo_usufrutto(f"{l.titolo or ''} {l.descrizione or ''}"):
        return False, "solo usufrutto"
    if not l.prezzo or l.prezzo <= 1000:
        return False, "prezzo mancante"
    # negozi, uffici, laboratori: fuori dalle case, ma tenuti a parte come possibili cambi d'uso
    tipo_comm = commerciali.tipo_commerciale(l, cfg)
    if tipo_comm:
        return _valida_commerciale(l, cfg, tipo_comm, esito)
    if escluso := commerciali.titolo_escluso(l):
        return False, f"tipologia {escluso} (dal titolo)"
    if l.tipologia and any(t in l.tipologia.lower() for t in TIPOLOGIE_NO):
        return False, f"tipologia {l.tipologia}"
    if not l.mq:
        mq_txt = mq_dal_testo(f"{l.titolo or ''} {l.descrizione or ''}")
        if mq_txt and p.get("mq_dal_testo", True):
            l.mq = mq_txt
            l.flags = sorted(set(l.flags) | {"mq letti dal testo"})
        elif esito.tipo in ("asta", "possibile_asta"):
            # un lotto all'asta senza mq resta nella lista Aste (senza confronto €/mq)
            l.flags = sorted(set(l.flags) | {"mq mancanti"})
            return False, ("asta: " if esito.tipo == "asta" else "possibile asta (da verificare): ") + \
                ", ".join(esito.indizi[:3])
        else:
            return False, "mq mancanti"
    if l.mq < p.get("mq_min", 18) or l.mq > p.get("mq_max", 1000):
        return False, f"mq fuori range ({l.mq:g})"
    for w in p.get("parole_escludi", []):
        if "asta" in w.lower():   # le aste le riconosce tipo_vendita e finiscono nella lista Aste
            continue
        if w.lower() in testo:
            return False, f"esclusione: '{w}'"
    # parole che escludono solo se sono nel titolo o nella tipologia: "box auto" nella descrizione
    # di un appartamento ("con box auto") non deve farlo scartare
    titolo_tip = f"{l.titolo} {l.tipologia or ''}".lower()
    for w in p.get("parole_escludi_titolo", []):
        if w.lower() in titolo_tip:
            return False, f"esclusione: '{w}'"
    ppm = l.prezzo / l.mq
    flags = set(l.flags)
    if ppm < p.get("prezzo_mq_min", 300):
        flags.add(f"€/mq molto basso ({ppm:.0f})")
    if ppm > p.get("prezzo_mq_max", 15000):
        return False, f"€/mq assurdo ({ppm:.0f})"
    for w in p.get("parole_dubbie", []):
        if "asta" in w.lower():
            continue
        if re.search(r"\b" + re.escape(w.lower()) + r"\b", testo):
            flags.add(f"testo: '{w}'")
    # mq nel testo diversi da quelli dichiarati
    mq_testo = [float(x.replace(",", ".")) for x in re.findall(r"(\d{2,4}(?:,\d)?)\s*(?:mq|m2|m²|metri quadr)", testo)]
    if mq_testo and all(abs(x - l.mq) / l.mq > 0.25 for x in mq_testo):
        flags.add(f"mq nel testo diversi ({', '.join(f'{x:g}' for x in mq_testo[:3])})")
    if l.lat is None and not l.microzona:
        flags.add("senza coordinate")
    elif not l.coord_precise:
        flags.add("posizione approssimativa")
    l.flags = sorted(flags)
    if esito.tipo == "asta":
        return False, "asta: " + ", ".join(esito.indizi[:3])
    if esito.tipo == "possibile_asta":
        return False, "possibile asta (da verificare): " + ", ".join(esito.indizi[:3])
    return True, None


def _valida_commerciale(l: Listing, cfg: dict, tipo: str, esito) -> tuple[bool, str]:
    """Negozio/ufficio da valutare come cambio d'uso: servono i mq; il motivo inizia con "commerciale"."""
    p = cfg.get("pulizia", {})
    if not l.mq:
        mq_txt = mq_dal_testo(f"{l.titolo or ''} {l.descrizione or ''}")
        if not mq_txt:
            return False, "mq mancanti"
        l.mq = mq_txt
        l.flags = sorted(set(l.flags) | {"mq letti dal testo"})
    if l.mq < p.get("mq_min", 18) or l.mq > p.get("mq_max", 1000):
        return False, f"mq fuori range ({l.mq:g})"
    if commerciali.solo_attivita(l):
        return False, "solo attività, senza immobile"
    if l.prezzo / l.mq > p.get("prezzo_mq_max", 15000):
        return False, f"€/mq assurdo ({l.prezzo / l.mq:.0f})"
    flags = set(l.flags)
    if esito.tipo in ("asta", "possibile_asta"):
        flags.add("all'asta" if esito.tipo == "asta" else "forse all'asta")
    if l.lat is None and not l.microzona:
        flags.add("senza coordinate")
    l.flags = sorted(flags)
    return False, f"commerciale: {tipo}"


_MQ_TXT = re.compile(r"(\d{2,4}(?:[.,]\d+)?)\s*(?:mq|m2|m²|metri\s+quadr)", re.I)


def mq_dal_testo(testo: str) -> float | None:
    """Superficie scritta nel testo (molti privati non compilano il campo). Prende la più grande
    tra 25 e 600 mq, per evitare cantine, balconi e giardini."""
    vals = []
    for m in _MQ_TXT.finditer(testo or ""):
        try:
            v = float(m.group(1).replace(".", "").replace(",", ".")) if "," in m.group(1) else float(m.group(1).replace(".", ""))
        except ValueError:
            continue
        prima = testo[max(0, m.start() - 22):m.start()].lower()   # "giardino di 200 mq", "cantina 8 mq"
        if any(w in prima for w in ("giardino", "terrazz", "cantina", "garage", "box", "balcon", "corte", "terreno",
                                    "lotto", "soffitta", "taverna", "magazzino")):
            continue
        if 25 <= v <= 600:
            vals.append(v)
    return max(vals) if vals else None


def _dist_m(a: Listing, b: Listing) -> float:
    if None in (a.lat, a.lon, b.lat, b.lon):
        return math.inf
    kx = 111_320 * math.cos(math.radians(a.lat))
    return math.hypot((a.lon - b.lon) * kx, (a.lat - b.lat) * 110_540)


def _stessa_via(a: Listing, b: Listing) -> bool:
    if not a.indirizzo or not b.indirizzo:
        return False
    norm = lambda s: re.sub(r"[^a-z]", "", s.lower().split(",")[0])  # noqa: E731
    return norm(a.indirizzo) == norm(b.indirizzo)


def soglia_doppioni(cfg: dict) -> int:
    return int(cfg.get("pulizia", {}).get("doppioni", {}).get("soglia_punti", doppioni.SOGLIA))


def sono_doppioni(a: Listing, b: Listing, cfg: dict, asta: bool = False) -> bool:
    """Stesso immobile? Decide il punteggio di ``doppioni.confronta`` (mq, prezzo, indirizzo,
    piano, testo, numero di procedura)."""
    return doppioni.stesso_immobile(a, b, asta, soglia_doppioni(cfg))


PRIORITA = {"pvp": -1, "immobiliare": 0, "idealista": 1, "tecnocasa": 1, "rinaldi": 1, "piasente": 1, "okcasa": 1, "gabetti": 1, "dove": 1, "iad": 1, "tempocasa": 1, "engel": 1, "remax": 1, "borgotrento": 1, "infinity": 1, "toscano": 1, "primacasa": 1, "latuacasa": 1, "immobilplace": 1,
             "risorse": 1, "retecasa": 1, "stabilia": 1, "cost": 1, "canova": 1, "maisondavid": 1, "duevi": 1, "abitare": 1,
             "europa": 1, "vicentina": 1, "tosetto": 1, "dotticasa": 1, "giuliato": 1, "dam": 1, "iconacasa": 1, "vonpoll": 1,
             "casa": 2, "wikicasa": 2, "subito": 3, "facebook": 4, "excel": 9}


def unisci_doppioni(listings: list[Listing], cfg: dict) -> list[Listing]:
    """Raggruppa i doppioni (stesso immobile su più siti/agenzie).

    Tiene un rappresentante per gruppo (il prezzo più basso; a parità la fonte
    con dati più ricchi) e gli altri link finiscono in ``doppioni``.
    Restituisce la lista dei rappresentanti.
    """
    gruppi = doppioni.raggruppa(listings, soglia=soglia_doppioni(cfg))
    out = []
    for g in gruppi:
        g.sort(key=lambda l: (l.prezzo or 1e12, PRIORITA.get(l.source, 5)))
        rep = g[0]
        rep.doppioni = [doppioni.descrivi(x) for x in g[1:]]
        doppioni.segnala_gruppo(rep, g)
        # completa campi mancanti dal gruppo
        for x in g[1:]:
            for k in ("piano", "ascensore", "bagni", "stato", "lat", "lon", "indirizzo", "data_pubblicazione"):
                if getattr(rep, k) in (None, "") and getattr(x, k) not in (None, ""):
                    setattr(rep, k, getattr(x, k))
            if len(x.descrizione or "") > len(rep.descrizione or ""):
                rep.descrizione = x.descrizione
        out.append(rep)
    return out

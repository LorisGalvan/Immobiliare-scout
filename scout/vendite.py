"""Trend di vendita: immobili spariti da TUTTI i portali (probabilmente venduti o ritirati).

Si parte dall'archivio del bot (SQLite), che non cancella mai nulla: ogni annuncio ha
``first_seen`` (prima volta visto o data di pubblicazione), ``last_seen`` (ultimo giro in cui
c'era) e ``removed_at`` (il giro, letto per intero, in cui non c'era più).

Regole per non contare come "venduti" annunci che non lo sono:

- un annuncio si segna rimosso solo se il giro di quella fonte era completo (vedi
  ``Storage.segna_rimossi``): se Subito blocca o Apify si ferma al limite, nessuno sparisce;
- un giro che farebbe sparire troppi annunci in un colpo viene ignorato (filtri cambiati, sito
  che risponde a metà...);
- l'immobile conta solo se è sparito da tutti i portali: se lo stesso immobile è ancora online
  altrove (o è stato ripubblicato con un altro codice) non è venduto;
- aste, nuda proprietà e gli altri annunci che il bot scarta restano fuori;
- gli annunci storici importati dagli Excel non sono rimozioni vere e restano fuori.

Eccezione: gli annunci ancora online ma con la scritta "VENDUTO" sulla foto principale (vedi
``foto_venduto.py``) contano come venduti dal giorno in cui il bot l'ha letta, e con loro tutto
l'immobile (anche le copie dello stesso immobile ancora online su altri portali).

Gli annunci che il team ha segnato "Scartato" sul sito non c'entrano: sono ancora online,
quindi qui non compaiono finché non spariscono davvero dai portali.
"""
from __future__ import annotations

import datetime as dt
import json
import logging

import pandas as pd

from .analysis import fascia
from .cleaning import PRIORITA, soglia_doppioni, valida
from .doppioni import descrivi, raggruppa
from .models import Listing
from .storage import CAMPI, Storage

log = logging.getLogger(__name__)

COLONNE = ["uid", "comune", "microzona", "tipologia", "fascia", "mq", "locali", "piano", "stato", "privato",
           "agenzia", "titolo", "indirizzo", "url", "source", "fonti", "lat", "lon", "prezzo_iniziale",
           "prezzo_finale", "prezzo_mq_finale", "ribasso_pct", "n_ribassi", "first_seen", "last_seen",
           "removed_at", "giorni_online", "doppioni", "venduto_foto"]


def _listing(r) -> Listing:
    l = Listing(**{c: r[c] for c in CAMPI})
    l.ascensore = None if r["ascensore"] is None else bool(r["ascensore"])
    l.privato = None if r["privato"] is None else bool(r["privato"])
    l.coord_precise = bool(r["coord_precise"])
    l.flags = json.loads(r["flags"] or "[]")
    l.doppioni = []
    return l


def _venduto_foto(r) -> str | None:
    try:
        return r["venduto_foto"] or None
    except (IndexError, KeyError):
        return None


def _giorni(da: str | None, a: str | None) -> int | None:
    try:
        return max(0, (dt.date.fromisoformat(str(a)[:10]) - dt.date.fromisoformat(str(da)[:10])).days)
    except (TypeError, ValueError):
        return None


def calcola(storage: Storage, cfg: dict) -> pd.DataFrame:
    """Un rigo per immobile sparito da tutti i portali (doppioni uniti)."""
    rows = storage.conn.execute(
        "SELECT * FROM annunci WHERE source != 'excel' AND (attivo = 1 OR "
        "(removed_at IS NOT NULL AND (last_seen IS NULL OR removed_at > last_seen)))").fetchall()
    if not rows:
        return pd.DataFrame(columns=COLONNE)
    meta = {r["uid"]: r for r in rows}
    validi = []
    for r in rows:
        l = _listing(r)
        # la scritta "VENDUTO" non deve scartarlo qui: è proprio una vendita (valida guarda le altre regole)
        ok, _ = valida(l, cfg)
        if ok:
            validi.append(l)
    # ribassi registrati per annuncio (quante volte il prezzo è sceso)
    ribassi: dict[str, int] = {}
    ultimo: dict[str, float] = {}
    for p in storage.conn.execute("SELECT uid, prezzo FROM prezzi ORDER BY uid, data").fetchall():
        if p["prezzo"] is None:
            continue
        prima = ultimo.get(p["uid"])
        if prima is not None and p["prezzo"] < prima - 1:
            ribassi[p["uid"]] = ribassi.get(p["uid"], 0) + 1
        ultimo[p["uid"]] = p["prezzo"]

    # doppioni su attivi e rimossi INSIEME: se un gemello è ancora online, l'immobile non è venduto
    gruppi = raggruppa(validi, soglia=soglia_doppioni(cfg))
    fasce = cfg.get("analisi", {}).get("fasce_mq", [[30, 50, "30/50"], [50, 70, "50/70"],
                                                    [70, 100, "70/100"], [100, 10000, "100+"]])
    out, ancora_online = [], 0
    for g in gruppi:
        venduto = sorted(v for l in g if (v := _venduto_foto(meta[l.uid])))
        if not venduto and any(meta[l.uid]["attivo"] == 1 for l in g):
            if len(g) > 1 and any(meta[l.uid]["attivo"] != 1 for l in g):
                ancora_online += 1
            continue
        # rappresentante come sul sito: il prezzo più basso, a parità la fonte più ricca
        g = sorted(g, key=lambda l: (l.prezzo or 1e12, PRIORITA.get(l.source, 5)))
        rep = g[0]
        rep.doppioni = [descrivi(x) for x in g[1:]]
        m = [meta[l.uid] for l in g]
        first = min((x["first_seen"] for x in m if x["first_seen"]), default=None)
        last = max((x["last_seen"] for x in m if x["last_seen"]), default=None)
        # venduto in foto: conta dal giorno in cui il bot ha letto la scritta
        tolto = venduto[0] if venduto else max(x["removed_at"] for x in m)
        if venduto:
            last = min(last, venduto[0]) if last else venduto[0]
        # prezzo iniziale: quello dell'annuncio visto per primo; finale: l'ultimo prezzo più basso
        primo = min(m, key=lambda x: x["first_seen"] or "9999")
        iniziale = primo["prezzo_iniziale"] or primo["prezzo"]
        finale = min((x["prezzo"] for x in m if x["prezzo"]), default=None)
        rib = round((finale / iniziale - 1) * 100, 1) if finale and iniziale else None
        out.append({
            "uid": rep.uid, "comune": rep.comune, "microzona": rep.microzona, "tipologia": rep.tipologia,
            "fascia": fascia(rep.mq, fasce) if rep.mq else None, "mq": rep.mq, "locali": rep.locali,
            "piano": rep.piano, "stato": rep.stato, "privato": rep.privato, "agenzia": rep.agenzia,
            "titolo": rep.titolo, "indirizzo": rep.indirizzo, "url": rep.url, "source": rep.source,
            "fonti": sorted({l.source for l in g}), "lat": rep.lat, "lon": rep.lon,
            "prezzo_iniziale": iniziale, "prezzo_finale": finale,
            "prezzo_mq_finale": round(finale / rep.mq, 1) if finale and rep.mq else None,
            "ribasso_pct": rib, "n_ribassi": sum(ribassi.get(l.uid, 0) for l in g),
            "first_seen": first, "last_seen": last, "removed_at": tolto,
            "giorni_online": _giorni(first, last), "doppioni": rep.doppioni,
            "venduto_foto": bool(venduto),
        })
    log.info("trend vendite: %d immobili spariti da tutti i portali (%d tolti da un sito ma ancora online altrove)",
             len(out), ancora_online)
    df = pd.DataFrame(out, columns=COLONNE)
    return df.sort_values("removed_at", ascending=False) if not df.empty else df


def controlli_fonti(storage: Storage) -> list[dict]:
    """Per ogni fonte: ultimo giro e ultimo giro completo (solo quelli completi segnano i rimossi)."""
    rows = storage.conn.execute(
        "SELECT fonte, MAX(substr(ts,1,10)) ultimo_giro, "
        "MAX(CASE WHEN completa = 1 THEN substr(ts,1,10) END) ultimo_completo, "
        "SUM(CASE WHEN completa = 1 THEN rimossi ELSE 0 END) rimossi_totali "
        "FROM esecuzioni GROUP BY fonte").fetchall()
    return [dict(r) for r in rows]

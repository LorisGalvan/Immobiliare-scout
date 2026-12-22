"""Controllo degli annunci "spariti" aprendo la loro pagina, prima di segnarli come rimossi.

Un annuncio che manca dalla ricerca non è per forza tolto: il portale può mostrare per un giorno
meno risultati (il 22/12/2026 Subito ha mostrato circa il 30% di annunci in meno in ogni fascia di
prezzo, ma le pagine degli annunci erano ancora online). Segnarli come rimossi li farebbe contare
come vendite nei Trend vendite.

Regola: la pagina dell'annuncio risponde 404/410 -> tolto davvero; risponde 200 -> ancora online,
resta attivo; altro (errore, blocco) -> non si sa, resta attivo e si riprova al giro dopo.
Se gli spariti sono tanti se ne controlla un campione: se molti sono ancora online la lettura della
ricerca era incompleta e non si segna nessuno.
"""
from __future__ import annotations

import logging
import random
from typing import Callable

log = logging.getLogger(__name__)

ONLINE, SPARITO = "online", "sparito"


def stato_pagina(client, url: str) -> str | None:
    """'online', 'sparito' o None (non si sa)."""
    if not url:
        return None
    try:
        r = client.get(url)
    except Exception as e:  # noqa: BLE001 - blocco, rete, robots: risposta incerta
        log.debug("controllo %s non riuscito: %s", url, e)
        return None
    if r.status_code in (404, 410):
        return SPARITO
    if r.status_code == 200:
        return ONLINE
    return None


def da_tenere(candidati: dict[str, str], controlla: Callable[[str], str | None],
              max_tutti: int = 40, campione: int = 15, min_spariti_pct: float = 80) -> tuple[set[str], str]:
    """``candidati``: {uid: url} degli annunci non visti in questa lettura.
    Restituisce (uid da lasciare attivi, spiegazione per il log)."""
    if not candidati:
        return set(), ""
    uids = list(candidati)
    if len(uids) <= max_tutti:
        esiti = {u: controlla(candidati[u]) for u in uids}
        tenere = {u for u, s in esiti.items() if s != SPARITO}
        on = sum(s == ONLINE for s in esiti.values())
        return tenere, (f"controllate {len(uids)} pagine: {len(uids) - len(tenere)} tolte davvero, "
                        f"{on} ancora online, {len(tenere) - on} senza risposta (restano attive)")
    scelti = random.sample(uids, campione)
    esiti = {u: controlla(candidati[u]) for u in scelti}
    noti = [s for s in esiti.values() if s is not None]
    spariti = sum(s == SPARITO for s in noti)
    if not noti or spariti * 100 < len(noti) * min_spariti_pct:
        return set(uids), (f"{len(uids)} annunci mancano dalla ricerca ma su {len(scelti)} controllati solo "
                           f"{spariti} sono tolti davvero: lettura incompleta, nessuno segnato come rimosso")
    tenere = {u for u, s in esiti.items() if s == ONLINE}
    return tenere, (f"{len(uids)} spariti, campione di {len(scelti)}: {spariti} tolti davvero; "
                    f"segnati come rimossi tranne {len(tenere)} ancora online")


def ripristina(storage, client, fonte: str, dal: str) -> dict[str, int]:
    """Riapre la pagina degli annunci di ``fonte`` segnati come rimossi dal giorno ``dal`` (AAAA-MM-GG):
    quelli ancora online tornano attivi (erano stati tolti per una lettura incompleta)."""
    righe = storage.conn.execute(
        "SELECT uid, url FROM annunci WHERE source=? AND attivo=0 AND removed_at>=?", (fonte, dal)).fetchall()
    conta = {ONLINE: 0, SPARITO: 0, "incerti": 0}
    for r in righe:
        s = stato_pagina(client, r["url"])
        conta[s or "incerti"] += 1
        if s == ONLINE:
            storage.conn.execute("UPDATE annunci SET attivo=1, removed_at=NULL WHERE uid=?", (r["uid"],))
    storage.conn.commit()
    log.info("%s: %d annunci rimossi dal %s ricontrollati: %d ancora online (tornano attivi), %d tolti davvero, "
             "%d senza risposta (restano rimossi)", fonte, len(righe), dal, conta[ONLINE], conta[SPARITO],
             conta["incerti"])
    return conta

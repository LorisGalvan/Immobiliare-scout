"""Telefono del negozio come "uscita" verso internet per i portali che bloccano i computer di GitHub.

Il telefono (Android, sempre acceso sul Wi-Fi del negozio) fa da *exit node* Tailscale. Il giro su
GitHub entra nella rete Tailscale e apre un piccolo proxy locale (``SCOUT_PROXY_TELEFONO``, es.
``http://localhost:1056``): solo le pagine di Immobiliare, Idealista e Casa.it passano da lì, tutto il
resto (archivio, Subito, aste, sito) resta sulla rete di GitHub, così la linea del negozio lavora poco.

Se il proxy non c'è (telefono spento, chiave scaduta, prova non riuscita) quei portali si saltano con
un avviso nel riepilogo del giro: il resto del giro va avanti normalmente.
Nessun trucco anti-bot: stesso ritmo lento, stessi controlli di blocco e robots.txt degli altri siti.
"""
from __future__ import annotations

import copy
import logging
import os

from .config import get

log = logging.getLogger(__name__)

SITI_DEFAULT = ["immobiliare", "idealista", "casa"]


def siti(cfg: dict) -> list[str]:
    if not get(cfg, "telefono.attivo", True):
        return []
    return list(get(cfg, "telefono.siti", SITI_DEFAULT) or [])


def proxy() -> str | None:
    return (os.environ.get("SCOUT_PROXY_TELEFONO") or "").strip() or None


def max_pagine(cfg: dict) -> int:
    """Tetto di pagine per sito in un giro (la prova manuale lo porta a 1)."""
    env = (os.environ.get("SCOUT_TELEFONO_MAX_PAGINE") or "").strip()
    return int(env) if env.isdigit() else int(get(cfg, "telefono.max_pagine_sito", 80))


def limita_pagine(c: dict) -> tuple[dict, bool]:
    """Nel giro di ogni giorno dal telefono si leggono solo le prime pagine di ogni ricerca (le più
    recenti: bastano per le novità). ``telefono.pagine_per_ricerca: 0`` = tutte le pagine."""
    n = int(get(c, "telefono.pagine_per_ricerca", 3) or 0)
    if n <= 0:
        return c, False
    c = copy.deepcopy(c)
    c.setdefault("scraping", {})["max_pagine"] = n
    return c, True


def crea_client(cfg: dict):
    """Browser che passa dal telefono, con le pause più lunghe della sezione ``telefono``."""
    from .scrapers.base import PoliteClient
    from .scrapers.browser import BrowserClient
    c = copy.deepcopy(cfg)
    s = c.setdefault("scraping", {})
    s["pausa_min_s"] = get(cfg, "telefono.pausa_min_s", 10)
    s["pausa_max_s"] = get(cfg, "telefono.pausa_max_s", 20)
    p = proxy()
    polite = PoliteClient(c, proxy=p)
    return BrowserClient(c, polite, proxy=p, max_pagine=max_pagine(cfg), leggero=True)


def riepilogo(righe: list[str]):
    """Scrive il riquadro "Telefono del negozio" nella pagina del giro su GitHub (se c'è)."""
    dest = os.environ.get("GITHUB_STEP_SUMMARY")
    if not dest or not righe:
        return
    with open(dest, "a", encoding="utf-8") as f:
        f.write("### Telefono del negozio\n\n" + "\n".join(f"- {r}" for r in righe) + "\n\n")

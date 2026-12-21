"""Annunci con la scritta "VENDUTO" sulla foto principale.

Molte agenzie, quando vendono, non tolgono l'annuncio: ci mettono sopra un cartello "VENDUTO"
(o "SOLD", "COMPROMESSO") e lo lasciano online come pubblicità. Per il bot sembrerebbe ancora in
vendita e finirebbe nelle mediane e nelle occasioni.

Qui si legge la scritta sulla foto principale con EasyOCR, un lettore di testo nelle immagini
gratuito che gira sul computer di GitHub (niente API a pagamento). Prova del 20/12/2026 sulla
"Casa di corte" Tecnocasa di Villafranca (61243735): "VENDUTO" letto con sicurezza 0,99 in mezzo
secondo sulla foto piccola (332x332); Tesseract, il lettore classico, non lo vedeva.

Ogni foto si legge una volta sola (colonna ``foto_controllata``): se l'agenzia cambia la foto
principale si rilegge. Con un tetto di foto per giro (``foto_venduto.max_per_giro``) il primo giro
non si allunga troppo: le altre al giro dopo.

Gli annunci trovati prendono ``venduto_foto`` = data del controllo: la pulizia li scarta
("venduto (scritta sulla foto)") e la pagina Trend vendite li conta come venduti in quella data.
"""
from __future__ import annotations

import logging
import re
import time

from .config import get
from .storage import Storage, oggi

log = logging.getLogger(__name__)

# parole che vogliono dire "non è più in vendita"; "trattativa" no: spesso salta e torna libero
PAROLE = re.compile(r"\b(?:VENDUT[OAIE]|SOLD|COMPROMESSO)\b", re.I)


def scritta_venduto(testi: list[tuple[str, float]], conf_min: float = 0.5) -> str | None:
    """Dai pezzi di testo letti sulla foto (testo, sicurezza) la parola che dice "venduto", se c'è."""
    for t, c in testi:
        if c >= conf_min and (m := PAROLE.search(t or "")):
            return m.group(0).upper()
    # la scritta a volte arriva spezzata ("VEN DUTO"): si riprova sul testo unito
    unito = re.sub(r"\s+", "", " ".join(t for t, c in testi if c >= conf_min)).upper()
    m = re.search(r"VENDUT[OAIE]|COMPROMESSO", unito)
    return m.group(0) if m else None


class Lettore:
    """EasyOCR caricato una volta sola (il modello pesa ~100 MB, si scarica al primo uso)."""

    def __init__(self):
        import easyocr  # noqa: PLC0415 - dipendenza facoltativa, solo nel giro su GitHub
        self.reader = easyocr.Reader(["it", "en"], gpu=False, verbose=False)

    def leggi(self, dati: bytes) -> list[tuple[str, float]]:
        from io import BytesIO

        import numpy as np
        from PIL import Image
        img = Image.open(BytesIO(dati)).convert("RGB")
        if max(img.size) > 800:          # la scritta è grande: non serve la foto intera
            img.thumbnail((800, 800))
        return [(t, float(c)) for _, t, c in self.reader.readtext(np.array(img), detail=1)]


def da_controllare(storage: Storage, limite: int) -> list:
    return storage.conn.execute(
        "SELECT uid, foto FROM annunci WHERE attivo=1 AND foto IS NOT NULL AND foto != '' "
        "AND (foto_controllata IS NULL OR foto_controllata != foto) "
        "ORDER BY last_seen DESC LIMIT ?", (limite,)).fetchall()


def controlla(cfg: dict, storage: Storage, lettore=None, scarica=None) -> dict:
    """Legge le foto principali non ancora controllate. ``lettore`` e ``scarica`` servono ai test."""
    esito = {"controllate": 0, "vendute": [], "errori": 0}
    if not get(cfg, "foto_venduto.attivo", True):
        return esito
    limite = int(get(cfg, "foto_venduto.max_per_giro", 1500))
    righe = da_controllare(storage, limite)
    if not righe:
        return esito
    if lettore is None:
        try:
            lettore = Lettore()
        except ImportError:
            log.info("foto 'VENDUTO': EasyOCR non installato, controllo saltato (%d foto in attesa)", len(righe))
            return esito
    if scarica is None:
        import requests
        sess = requests.Session()
        sess.headers["User-Agent"] = get(cfg, "scraping.user_agent", "Mozilla/5.0")

        def scarica(url: str) -> bytes:
            r = sess.get(url, timeout=20)
            r.raise_for_status()
            return r.content
    from collections import Counter
    from urllib.parse import urlparse

    from .scrapers.foto import url_scaricabile
    errori_host: Counter = Counter()
    esempio: dict[str, str] = {}
    conf = float(get(cfg, "foto_venduto.sicurezza_min", 0.5))
    minuti = float(get(cfg, "foto_venduto.minuti_max", 25))
    inizio = time.time()
    for r in righe:
        if time.time() - inizio > minuti * 60:
            log.info("foto 'VENDUTO': tempo finito, le altre foto al prossimo giro")
            break
        try:
            testi = lettore.leggi(scarica(url_scaricabile(r["foto"])))
        except Exception as e:  # noqa: BLE001 - una foto che non si scarica non ferma il giro
            esito["errori"] += 1
            host = urlparse(r["foto"]).netloc
            errori_host[host] += 1
            esempio.setdefault(host, f"{type(e).__name__}: {str(e)[:120]}")
            continue
        parola = scritta_venduto(testi, conf)
        prima = storage.conn.execute("SELECT venduto_foto FROM annunci WHERE uid=?", (r["uid"],)).fetchone()
        data = (prima["venduto_foto"] or oggi()) if parola else None
        storage.conn.execute(
            "UPDATE annunci SET foto_controllata=?, venduto_foto=?, testo_foto=? WHERE uid=?",
            (r["foto"], data, " | ".join(t for t, _ in testi)[:300] or None, r["uid"]))
        esito["controllate"] += 1
        if parola:
            esito["vendute"].append((r["uid"], parola))
    storage.commit()
    for host, n in errori_host.most_common(8):
        log.warning("foto 'VENDUTO': %d foto non scaricate da %s (es. %s)", n, host, esempio[host])
    log.info("foto 'VENDUTO': controllate %d foto (%d non scaricate), trovate %d con la scritta: %s",
             esito["controllate"], esito["errori"], len(esito["vendute"]),
             ", ".join(f"{u} ({p})" for u, p in esito["vendute"][:20]))
    return esito

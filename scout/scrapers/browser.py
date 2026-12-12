"""Client con un browser vero (Chromium headless tramite Playwright), stesso ritmo lento del
``PoliteClient``.

Serve per Subito: dai computer di GitHub le richieste semplici ricevono 403 dalla rete Akamai,
mentre una normale pagina aperta da un browser viene servita (prova dell'11/12/2026).
Nessun trucco anti-bot (niente plugin "stealth", captcha o proxy): se il sito blocca anche il
browser, ci si ferma come con il client normale.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from urllib.parse import urlparse

from .base import BLOCK_MARKERS, BloccatoError, PoliteClient

log = logging.getLogger(__name__)


def disponibile() -> bool:
    try:
        import playwright.sync_api  # noqa: F401
        return True
    except ImportError:
        return False


@dataclass
class Risposta:
    """Quel che serve agli scraper di una ``requests.Response``."""
    status_code: int
    text: str
    headers: dict = field(default_factory=dict)


class BrowserClient:
    def __init__(self, cfg: dict, polite: PoliteClient | None = None):
        # pause, robots.txt e soglia di blocchi sono quelli del client normale
        self.polite = polite or PoliteClient(cfg)
        self.stop_blocchi = self.polite.stop_blocchi
        self.attesa_ms = int(float((cfg.get("scraping") or {}).get("browser_attesa_s", 3)) * 1000)
        self.blocchi: dict[str, int] = {}
        self.richieste = 0
        self._pw = self._browser = self._ctx = None

    def _apri(self):
        if self._ctx is None:
            from playwright.sync_api import sync_playwright
            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch()
            self._ctx = self._browser.new_context(locale="it-IT", timezone_id="Europe/Rome",
                                                  viewport={"width": 1366, "height": 900})
        return self._ctx

    def chiudi(self):
        for chiusura in (lambda: self._browser and self._browser.close(),
                         lambda: self._pw and self._pw.stop()):
            try:
                chiusura()
            except Exception:  # noqa: BLE001 - chiusura a fine giro, non deve far fallire nulla
                pass
        self._pw = self._browser = self._ctx = None

    @staticmethod
    def is_block(r: Risposta) -> bool:
        if r.status_code in (403, 429, 451):
            return True
        return r.status_code == 200 and len(r.text) < 20000 and any(m in r.text for m in BLOCK_MARKERS)

    def _scarica(self, url: str) -> Risposta:
        page = self._apri().new_page()
        try:
            resp = page.goto(url, wait_until="domcontentloaded", timeout=int(self.polite.timeout * 1000) + 15000)
            page.wait_for_timeout(self.attesa_ms)
            return Risposta(resp.status if resp else 0, page.content(), dict(resp.headers) if resp else {})
        finally:
            page.close()

    def get(self, url: str, **_kw) -> Risposta:
        host = urlparse(url).netloc
        if self.blocchi.get(host, 0) >= self.stop_blocchi:
            raise BloccatoError(f"{host}: troppi blocchi, sito sospeso per questa esecuzione")
        if not self.polite._robots_ok(url):
            raise PermissionError(f"robots.txt non consente {url}")
        err = None
        for i in range(self.polite.tentativi):
            self.polite._wait(host)
            self.richieste += 1
            try:
                r = self._scarica(url)
            except Exception as e:  # noqa: BLE001 - timeout/errore di rete del browser
                err = e
                log.warning("browser: errore su %s (tentativo %d): %s", url, i + 1, str(e)[:200])
                continue
            if self.is_block(r):
                self.blocchi[host] = self.blocchi.get(host, 0) + 1
                log.warning("BLOCCO (browser) da %s (HTTP %s), n.%d: %s", host, r.status_code,
                            self.blocchi[host], PoliteClient.descrivi_blocco(r))
                if self.blocchi[host] >= self.stop_blocchi or PoliteClient.blocco_ip(r):
                    raise BloccatoError(f"{host} blocca le richieste (HTTP {r.status_code})")
                continue
            if r.status_code >= 500 or r.status_code == 0:
                err = RuntimeError(f"HTTP {r.status_code}")
                continue
            self.blocchi[host] = 0
            return r
        raise RuntimeError(f"richiesta fallita dopo {self.polite.tentativi} tentativi: {url} ({err})")

"""Client HTTP "educato": ritmo lento, retry con backoff, rilevamento blocchi, robots.txt.

Il bot si identifica con lo user-agent configurato e NON tenta di aggirare
protezioni anti-bot: se un sito blocca, lo scraping di quel sito si interrompe
e si può usare l'importazione di pagine salvate dal browser (`scout importa-html`).
"""
from __future__ import annotations

import copy
import json
import logging
import random
import re
import time
import urllib.robotparser
from urllib.parse import urlparse

import requests

log = logging.getLogger(__name__)


class BloccatoError(Exception):
    """Il sito ha risposto con un blocco (403/429/captcha)."""


BLOCK_MARKERS = ("captcha-delivery", "datadome", "px-captcha", "cf-chl", "Access Denied",
                 "geo.captcha", "Sei un robot", "unusual traffic")


class PoliteClient:
    def __init__(self, cfg: dict, proxy: str | None = None):
        s = cfg.get("scraping", {})
        self.ua = s.get("user_agent", "scout-immobili/1.0")
        self.pmin = float(s.get("pausa_min_s", 6))
        self.pmax = float(s.get("pausa_max_s", 14))
        self.tentativi = int(s.get("max_tentativi", 4))
        self.backoff = float(s.get("backoff_base_s", 20))
        self.timeout = float(s.get("timeout_s", 30))
        self.stop_blocchi = int(s.get("stop_dopo_blocchi", 3))
        self.robots = bool(s.get("rispetta_robots_txt", True))
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": self.ua,
            "Accept-Language": "it-IT,it;q=0.9",
        })
        if proxy:      # es. il telefono del negozio: anche robots.txt passa da lì
            self.session.proxies = {"http": proxy, "https": proxy}
        self._last: dict[str, float] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self.blocchi: dict[str, int] = {}
        self.richieste = 0

    # ------------------------------------------------------------------
    def _robots_ok(self, url: str) -> bool:
        if not self.robots:
            return True
        host = urlparse(url).scheme + "://" + urlparse(url).netloc
        if host not in self._robots:
            rp = urllib.robotparser.RobotFileParser()
            try:
                r = self.session.get(host + "/robots.txt", timeout=self.timeout)
                rp.parse(r.text.splitlines() if r.status_code == 200 else [])
                self._robots[host] = rp
            except requests.RequestException:
                self._robots[host] = None
        rp = self._robots[host]
        return True if rp is None else rp.can_fetch(self.ua, url)

    def _wait(self, host: str):
        last = self._last.get(host)
        if last is not None:
            target = random.uniform(self.pmin, self.pmax)
            wait = target - (time.time() - last)
            if wait > 0:
                time.sleep(wait)
        self._last[host] = time.time()

    @staticmethod
    def is_block(resp: requests.Response) -> bool:
        if resp.status_code in (403, 429, 451):
            return True
        if resp.status_code == 200 and len(resp.text) < 20000:
            return any(m in resp.text for m in BLOCK_MARKERS)
        return False

    @staticmethod
    def blocco_ip(resp: requests.Response) -> bool:
        """Rifiuto netto della rete del sito (Akamai "Access Denied"): dipende dall'indirizzo del
        computer, non dal ritmo, quindi riprovare non serve e si smette subito."""
        server = (resp.headers or {}).get("Server", "") or ""
        return resp.status_code == 403 and "akamai" in server.lower() and "Access Denied" in (resp.text or "")

    @staticmethod
    def descrivi_blocco(resp: requests.Response) -> str:
        """Chi blocca e come, per capire dal log se è un filtro anti-bot sugli IP (es. DataDome)."""
        h = {k.lower(): v for k, v in (resp.headers or {}).items()}
        parti = [f"{k}={h[k]}" for k in ("server", "x-datadome", "x-dd-b", "cf-ray", "x-cache", "via")
                 if k in h]
        testo = resp.text or ""
        marker = [m for m in BLOCK_MARKERS if m in testo]
        if marker:
            parti.append("segni=" + ",".join(marker))
        parti.append(f"pagina={len(testo)} caratteri")
        return "; ".join(parti)

    def get(self, url: str, **kw) -> requests.Response:
        return self._richiesta("GET", url, **kw)

    def post_json(self, url: str, corpo: dict, **kw) -> requests.Response:
        """POST con corpo JSON (servizi di ricerca come quello del PVP), stesse regole di GET."""
        return self._richiesta("POST", url, json=corpo, headers={"Accept": "application/json"}, **kw)

    def post_form(self, url: str, campi: dict, **kw) -> requests.Response:
        """POST di un modulo della pagina (elenchi ASP.NET con il pulsante "avanti"), stesse regole di GET."""
        return self._richiesta("POST", url, data=campi, **kw)

    @staticmethod
    def _codifica(r) -> None:
        """Pagine senza codifica dichiarata: requests le legge in latino-1 e "€" o "ì" si rovinano (il prezzo
        non si trova più). Se il contenuto è UTF-8 valido si legge così."""
        h = {k.lower(): v for k, v in (getattr(r, "headers", None) or {}).items()}
        tipo = h.get("content-type", "").lower()
        if "text/html" in tipo and "charset" not in tipo and isinstance(getattr(r, "content", None), bytes):
            try:
                r.content.decode("utf-8")
                r.encoding = "utf-8"
            except UnicodeDecodeError:
                pass

    def gemello(self) -> "PoliteClient":
        """Un altro client uguale, per leggere un altro sito nello stesso momento (il ritmo resta
        lento per ogni sito). I conteggi dei due si sommano con ``somma``."""
        c = copy.copy(self)
        c.session = requests.Session()
        c.session.headers.update(self.session.headers)
        c.session.proxies = dict(self.session.proxies)
        c._last, c._robots, c.blocchi, c.richieste = {}, {}, {}, 0
        return c

    def somma(self, altro: "PoliteClient") -> None:
        self.richieste += altro.richieste
        for host, n in altro.blocchi.items():
            self.blocchi[host] = max(self.blocchi.get(host, 0), n)

    def _richiesta(self, metodo: str, url: str, **kw) -> requests.Response:
        host = urlparse(url).netloc
        if self.blocchi.get(host, 0) >= self.stop_blocchi:
            raise BloccatoError(f"{host}: troppi blocchi, sito sospeso per questa esecuzione")
        if not self._robots_ok(url):
            raise PermissionError(f"robots.txt non consente {url}")
        err = None
        for i in range(self.tentativi):
            self._wait(host)
            try:
                self.richieste += 1
                r = self.session.request(metodo, url, timeout=self.timeout, **kw)
            except requests.RequestException as e:
                err = e
                log.warning("errore rete %s (tentativo %d): %s", url, i + 1, e)
                time.sleep(self.backoff * (2 ** i) * random.uniform(0.8, 1.2))
                continue
            if self.is_block(r):
                self.blocchi[host] = self.blocchi.get(host, 0) + 1
                log.warning("BLOCCO da %s (HTTP %s), n.%d: %s", host, r.status_code, self.blocchi[host],
                            self.descrivi_blocco(r))
                if self.blocchi[host] >= self.stop_blocchi or self.blocco_ip(r):
                    # un rifiuto della rete Akamai per l'indirizzo del computer non cambia riprovando
                    raise BloccatoError(f"{host} blocca le richieste (HTTP {r.status_code})")
                time.sleep(self.backoff * (2 ** (i + 1)) * random.uniform(0.8, 1.2))
                continue
            if r.status_code >= 500:
                err = RuntimeError(f"HTTP {r.status_code}")
                time.sleep(self.backoff * (2 ** i))
                continue
            self.blocchi[host] = 0
            self._codifica(r)
            return r
        raise RuntimeError(f"richiesta fallita dopo {self.tentativi} tentativi: {url} ({err})")


# ---------------------------------------------------------------------- helpers HTML
def fasce_prezzo(cfg: dict) -> list[tuple[float | None, float | None]]:
    """Fasce di prezzo in cui spezzare una ricerca: i portali mostrano solo un numero massimo
    di pagine, quindi su un comune grande una ricerca unica perde gli annunci oltre il limite.
    Con ``scraping.fasce_prezzo`` (lista di soglie) ogni fascia è una ricerca a sé."""
    s = cfg.get("scraping", {}) or {}
    soglie = s.get("fasce_prezzo") or []
    f = s.get("filtri", {}) or {}
    if not soglie:
        return [(f.get("prezzo_min"), f.get("prezzo_max"))]
    soglie = sorted(float(x) for x in soglie)
    lo, hi = f.get("prezzo_min"), f.get("prezzo_max")
    punti = [lo] + [x for x in soglie if (lo is None or x > lo) and (hi is None or x < hi)] + [hi]
    return [(punti[i], punti[i + 1]) for i in range(len(punti) - 1)]


def next_data(html: str) -> dict | None:
    """Estrae il JSON __NEXT_DATA__ delle pagine Next.js (Immobiliare, Subito)."""
    m = re.search(r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError:
        return None


def walk(obj):
    """Itera ricorsivamente su tutti i dict contenuti in obj."""
    stack = [obj]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            yield cur
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)

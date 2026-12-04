"""Immobiliare.it tramite Apify (servizio a pagamento, pochi euro al mese).

Immobiliare blocca le richieste automatiche del bot (403). Apify fa girare uno "scraper" già pronto
(un *actor*) sui suoi server e restituisce gli annunci. Il bot lancia l'actor, aspetta che finisca e
converte i risultati negli stessi annunci ``immobiliare:<id>`` delle pagine salvate, così storico,
ribassi e doppioni continuano a funzionare.

Actor supportati (``apify.attore`` in config):
- ``memo23/immobiliare-scraper`` (in uso dal 3/12/2026): ricerca per comune, formato uguale a quello del
  sito (topology, geography, analytics), descrizione completa; circa 0,7 $ ogni 1.000 annunci;
- ``crawloop/immobiliare-it-scraper`` (consigliato): coordinate, mq, piano, descrizione completa,
  contratto "auction" per le aste; spezza da solo le ricerche oltre i 2.000 risultati.
- ``igolaizola/immobiliare-it-scraper``: più collaudato, ma senza descrizione.

Serve un token Apify: in ``config.local.yaml`` (``apify: {token: ...}``) o nella variabile
d'ambiente ``SCOUT_APIFY_TOKEN``. Mai in config.yaml, che è su GitHub.
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

import requests

from ..models import Listing
from ..normalize import num, piano, si_no, stato
from . import immobiliare

log = logging.getLogger(__name__)
API = "https://api.apify.com/v2"
FINITI = {"SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"}


class ApifyErrore(RuntimeError):
    pass


# righe del log dell'actor che dicono che la ricerca si è fermata prima della fine (es. Immobiliare
# che blocca le pagine successive): gli annunci letti valgono, ma l'elenco non è completo
FERMATO_PRESTO = ("Stopping this search", "Search request failed", "Search URL failed", "[ZERO-DIAG] This run produced 0")


# sotto questa cifra non si avvia nulla (un avvio costa da 0,0001 a 0,005 $)
MINIMO = 0.005


class Budget:
    """Spesa massima di tutto il giro, fatta rispettare da Apify (``maxTotalChargeUsd`` di ogni esecuzione).
    Le esecuzioni in parallelo si dividono il residuo: ognuna prenota la sua parte all'avvio e
    restituisce quello che non ha speso alla fine. Così il giro non supera mai il tetto."""

    def __init__(self, massimo: float | None):
        import threading
        self.massimo = massimo
        self.speso = 0.0
        self.prenotato = 0.0
        self.cond = threading.Condition()

    def prenota(self, attesa_max_s: float = 3600) -> float | None:
        if self.massimo is None:
            return None
        with self.cond:
            fine = time.time() + attesa_max_s
            while self.massimo - self.speso - self.prenotato < MINIMO and self.prenotato > 0 and time.time() < fine:
                self.cond.wait(timeout=30)
            quota = round(self.massimo - self.speso - self.prenotato, 4)
            if quota < MINIMO:
                raise ApifyErrore(f"spesa massima del giro raggiunta ({self.speso:.2f} $ su {self.massimo:.2f} $): "
                                  "esecuzione non avviata")
            self.prenotato += quota
            return quota

    def chiudi(self, quota: float | None, costo: float | None):
        if quota is None:
            return
        with self.cond:
            self.prenotato -= quota
            self.speso += costo if isinstance(costo, (int, float)) else quota
            self.cond.notify_all()


def _budget_da_env() -> Budget:
    v = os.environ.get("SCOUT_APIFY_SPESA_MAX")
    try:
        return Budget(float(v.replace(",", "."))) if v else Budget(None)
    except ValueError:
        return Budget(None)


BUDGET = _budget_da_env()


def token(cfg: dict) -> str | None:
    return os.environ.get("SCOUT_APIFY_TOKEN") or (cfg.get("apify") or {}).get("token") or None


# ---------------------------------------------------------------- chiamate Apify
def esegui_actor(tok: str, attore: str, input_, attesa_max_s: int = 3600,
                 sessione: requests.Session | None = None, pausa_s: float = 15,
                 run_id: str | None = None) -> list[dict]:
    """Avvia l'actor, aspetta la fine e restituisce tutte le righe del dataset.
    Con ``run_id`` non avvia nulla: recupera i risultati di un'esecuzione già fatta (già pagata)."""
    s = sessione or requests.Session()
    s.headers["Authorization"] = f"Bearer {tok}"
    if run_id:
        r = s.get(f"{API}/actor-runs/{run_id}", timeout=60)
        if r.status_code == 404:
            raise ApifyErrore(f"esecuzione {run_id} non trovata")
        r.raise_for_status()
        run = r.json()["data"]
        log.info("Apify: recupero l'esecuzione %s (stato %s)", run_id, run["status"])
        quota = None
    else:
        # timeout dell'esecuzione su Apify: senza, vale quello predefinito dell'actor (spesso 5 minuti),
        # troppo poco per un giro completo
        params = {"timeout": int(attesa_max_s)}
        quota = BUDGET.prenota()
        if quota is not None:
            params["maxTotalChargeUsd"] = quota      # tetto di spesa fatto rispettare da Apify
            log.info("Apify: %s con spesa massima %.2f $", attore, quota)
        try:
            r = s.post(f"{API}/acts/{attore.replace('/', '~')}/runs", json=input_, timeout=60, params=params)
        except requests.RequestException:
            BUDGET.chiudi(quota, 0.0)
            raise
        if r.status_code >= 400:
            BUDGET.chiudi(quota, 0.0)             # non partita: nessuna spesa
        if r.status_code == 401:
            raise ApifyErrore("token Apify non valido")
        if r.status_code == 402:
            raise ApifyErrore("credito Apify esaurito")
        if r.status_code >= 400:
            raise ApifyErrore(f"avvio non riuscito (HTTP {r.status_code}): {r.text[:300]}")
        run = r.json()["data"]
        log.info("Apify: avviato %s (run %s)", attore, run["id"])
    inizio, errori = time.time(), 0
    while run["status"] not in FINITI:
        if time.time() - inizio > attesa_max_s:
            raise ApifyErrore(f"l'esecuzione supera {attesa_max_s // 60} minuti: controlla su console.apify.com "
                              f"(per recuperarla: run {run['id']})")
        time.sleep(pausa_s)
        try:
            run = s.get(f"{API}/actor-runs/{run['id']}", timeout=60).json()["data"]
            errori = 0
        except (requests.RequestException, ValueError, KeyError) as e:
            # la rete di casa può sparire per qualche secondo: l'esecuzione su Apify continua, riprovo
            errori += 1
            if errori >= 20:
                raise ApifyErrore(f"rete assente da troppo tempo ({e}). L'esecuzione su Apify è salva: "
                                  f"recuperala con RECUPERA_APIFY.bat, run {run['id']}") from e
            log.warning("Apify: rete non raggiungibile, riprovo (%d/20)", errori)
    costo = run.get("usageTotalUsd")
    BUDGET.chiudi(quota, costo)
    parziale = run["status"] != "SUCCEEDED"
    if quota is not None and isinstance(costo, (int, float)) and costo >= quota * 0.95:
        log.warning("Apify: %s fermato dal tetto di spesa (%.2f $): elenco parziale", attore, quota)
        parziale = True
    if not parziale and _fermato_presto(s, run["id"]):
        log.warning("Apify: %s dice che la ricerca si è fermata prima della fine (pagine bloccate dal portale): "
                    "tengo gli annunci letti ma l'elenco è parziale, nessuno viene segnato come sparito", attore)
        parziale = True
    if run["status"] == "FAILED" or (parziale and not run.get("defaultDatasetId")):
        raise ApifyErrore(f"esecuzione terminata con stato {run['status']}")
    if parziale:
        # TIMED-OUT / ABORTED: gli annunci raccolti fino a quel momento sono già pagati, li tengo
        log.warning("Apify: esecuzione terminata con stato %s: tengo gli annunci raccolti fin lì", run["status"])
    righe, offset = Righe(), 0
    while True:
        for n in range(5):
            try:
                r = s.get(f"{API}/datasets/{run['defaultDatasetId']}/items",
                          params={"clean": "true", "format": "json", "offset": offset, "limit": 1000}, timeout=120)
                r.raise_for_status()
                break
            except requests.RequestException:
                if n == 4:
                    raise
                time.sleep(pausa_s)
        blocco = r.json()
        righe += blocco
        if len(blocco) < 1000:
            break
        offset += 1000
    righe.parziale = parziale
    _salva_grezzi(run.get("id", "run"), righe)
    log.info("Apify: %d risultati%s", len(righe), f", costo {costo:.2f} $" if isinstance(costo, (int, float)) else "")
    return righe


def _fermato_presto(s: requests.Session, run_id: str) -> bool:
    try:
        r = s.get(f"{API}/actor-runs/{run_id}/log", timeout=60)
        r.raise_for_status()
        coda = r.text[-20000:]
    except (requests.RequestException, AttributeError, TypeError):
        return False
    return isinstance(coda, str) and any(x in coda for x in FERMATO_PRESTO)


class Righe(list):
    """Righe del dataset; ``parziale`` è True se l'esecuzione non è arrivata in fondo (timeout, interrotta)."""
    parziale = False


def _salva_grezzi(run_id: str, righe: list[dict]) -> None:
    """Copia dei risultati in data/log/apify/<run>.json: serve a capire i campi di un actor nuovo."""
    try:
        cartella = Path(os.environ.get("SCOUT_LOG_APIFY", "data/log/apify"))
        cartella.mkdir(parents=True, exist_ok=True)
        (cartella / f"{run_id}.json").write_text(json.dumps(righe, ensure_ascii=False, indent=1)[:20_000_000],
                                               encoding="utf-8")
    except OSError as e:
        log.debug("Apify: risultati non salvati (%s)", e)


# ---------------------------------------------------------------- input per actor
def input_actor(cfg: dict, attore: str) -> list[dict]:
    """Una o più esecuzioni (compravendite e, se attivo, aste) nel formato dell'actor scelto."""
    t, a = cfg["territorio"], cfg.get("apify") or {}
    f = cfg.get("scraping", {}).get("filtri", {})
    max_ = int(a.get("max_annunci", 200))
    aste = a.get("includi_aste", True)
    if attore.startswith("memo23/"):
        # memo23/immobiliare-scraper: ricerca per comune (gli URL con parametri sono stati rifiutati da Immobiliare)
        base = {"municipality": t["comune"], "province": t.get("provincia", ""), "maxItems": max_,
                "minPrice": int(f.get("prezzo_min") or 0) or None, "maxPrice": int(f.get("prezzo_max") or 0) or None,
                "minSize": int(f.get("mq_min") or 0) or None, "sortBy": "mostRecent", "descriptionFormat": "text"}
        base = {k: v for k, v in base.items() if v is not None}
        out = [{**base, "operation": "buy", "excludeAuctions": True}]
        if aste:
            out.append({**base, "operation": "auction", "maxItems": int(a.get("max_aste", 300))})
        return out
    if attore.startswith("igolaizola/"):
        base = {"maxItems": max_, "municipality": t["comune"], "province": t.get("provincia", ""),
                "sortType": "mostRecent", "minPrice": int(f.get("prezzo_min") or 0),
                "maxPrice": int(f.get("prezzo_max") or 0), "minSize": int(f.get("mq_min") or 0)}
        out = [{**base, "operation": "buy", "excludeAuctions": True}]
        if aste:
            out.append({**base, "operation": "auction"})
        return out
    # crawloop (e actor simili che accettano gli URL di ricerca di Immobiliare)
    # aste in un'esecuzione separata: con un solo limite maxItems le compravendite (prima URL)
    # lo esaurirebbero e le aste non verrebbero mai lette
    def run(url: str, n: int) -> dict:
        return {"startUrls": [{"url": url}], "maxItems": n, "includeDetails": bool(a.get("descrizione", True)),
                "includePhones": False, "monitorMode": False,
                "proxyConfiguration": {"useApifyProxy": True, "apifyProxyGroups": ["RESIDENTIAL"],
                                       "apifyProxyCountry": "IT"}}
    out = [run(immobiliare.search_url(cfg, 1), max_)]
    if aste:
        out.append(run(f"{immobiliare.BASE}/aste-immobiliari/{t.get('slug_immobiliare', 'verona')}/",
                       int(a.get("max_aste", 300))))
    return out


# ---------------------------------------------------------------- conversione
def _g(d, *percorsi):
    """Primo valore non vuoto tra i percorsi ("a.b.c") di un dizionario annidato."""
    for p in percorsi:
        cur = d
        for k in p.split("."):
            cur = cur.get(k) if isinstance(cur, dict) else None
        if cur not in (None, "", [], {}):
            return cur
    return None


def _descrizione(r: dict) -> str:
    d = _g(r, "description.content", "description")
    return d if isinstance(d, str) else ""


def _data(v) -> str | None:
    """Data di pubblicazione: secondi dal 1970 (memo23) o testo ISO."""
    import datetime as dt
    if isinstance(v, (int, float)) and v > 1e9:
        return dt.datetime.fromtimestamp(v / 1000 if v > 1e11 else v, dt.timezone.utc).date().isoformat()
    if isinstance(v, str) and len(v) >= 10 and v[4] == "-":
        return v[:10]
    return None


def a_listing(r: dict) -> Listing | None:
    """Riga di un actor (crawloop piatto o igolaizola annidato) -> Listing ``immobiliare:<id>``."""
    rid = _g(r, "id", "listingId")
    if rid is None:
        return None
    url = _g(r, "url", "seo.url") or f"{immobiliare.BASE}/annunci/{rid}/"
    contratto = _g(r, "contract.name", "contract", "analytics.contract")
    contratto = str(contratto if not isinstance(contratto, dict) else "").lower()
    tipologia = _g(r, "typology", "analytics.typology", "topology.typology.name")
    agenzia = _g(r, "agencyName", "analytics.agencyName")
    privato = _g(r, "isPrivate")
    if privato is None:
        adv = str(_g(r, "advertiserType", "analytics.advertiser") or "").lower()
        privato = adv in ("privato", "private", "user") if adv else None
    prezzo = _g(r, "price.raw", "priceValue", "price")
    asta = contratto in ("auction", "asta") or "asta" in contratto or _g(r, "rty") == "as"   # memo23: rty "as" = asta
    flags = ["portale: asta"] if asta else []
    return Listing(
        source=immobiliare.SOURCE, source_id=str(rid), url=str(url),
        titolo=str(_g(r, "title") or ""), descrizione=_descrizione(r),
        prezzo=prezzo if isinstance(prezzo, (int, float)) else num(prezzo),
        mq=num(_g(r, "surfaceValue", "surface", "topology.surface.size")),
        piano=piano(_g(r, "floor", "topology.floor", "analytics.floor")),
        ascensore=si_no(_g(r, "elevator", "topology.lift", "analytics.elevator")),
        bagni=int(num(_g(r, "bathroomsValue", "topology.bathrooms")) or 0) or None,
        locali=int(num(_g(r, "roomsValue", "topology.rooms")) or 0) or None,
        stato=stato(_g(r, "condition", "analytics.propertyStatus")),
        stato_raw=_g(r, "condition", "analytics.propertyStatus"),
        data_pubblicazione=_data(_g(r, "creationDate", "publishedAt")),
        agenzia=None if privato else agenzia, privato=privato,
        indirizzo=_g(r, "address", "geography.street"),
        lat=num(_g(r, "latitude", "geography.geolocation.latitude")),
        lon=num(_g(r, "longitude", "geography.geolocation.longitude")),
        tipologia=str(tipologia) if tipologia else None,
        flags=flags,
    )


def scrape(cfg: dict) -> tuple[list[Listing], bool]:
    """Restituisce (annunci, completa). ``completa`` è False se il limite max_annunci è stato raggiunto
    o un'esecuzione è fallita: in quel caso il bot non segna come rimossi gli annunci non visti."""
    tok = token(cfg)
    if not tok:
        log.error("Apify: manca il token (apify.token in config.local.yaml o SCOUT_APIFY_TOKEN)")
        return [], False
    a = cfg.get("apify") or {}
    attore = a.get("attore", "crawloop/immobiliare-it-scraper")
    max_ = int(a.get("max_annunci", 200))
    tutti: dict[str, Listing] = {}
    completa = True
    run_id = os.environ.get("SCOUT_APIFY_RUN")          # recupero di un'esecuzione già fatta
    for inp in input_actor(cfg, attore)[:1 if run_id else None]:
        try:
            righe = esegui_actor(tok, attore, inp, int(a.get("attesa_max_min", 60)) * 60, run_id=run_id)
        except (ApifyErrore, requests.RequestException) as e:
            log.error("Apify: %s", e)
            completa = False
            continue
        if getattr(righe, "parziale", False) or run_id:
            # un recupero riguarda una sola esecuzione (es. solo le aste): non basta per dire chi è sparito
            completa = False
        if len(righe) >= inp.get("maxItems", max_):
            completa = False
            log.info("Apify: raggiunto il limite di %d annunci (apify.max_annunci / max_aste): elenco parziale",
                     inp.get("maxItems", max_))
        for r in righe:
            l = a_listing(r)
            if l and l.prezzo:
                tutti[l.uid] = l
    res = list(tutti.values())
    log.info("Apify: %d annunci Immobiliare (di cui aste segnalate dal portale: %d)",
             len(res), sum("portale: asta" in l.flags for l in res))
    return res, completa and bool(res)

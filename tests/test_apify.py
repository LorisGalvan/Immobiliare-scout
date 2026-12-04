"""Immobiliare tramite Apify: conversione dei risultati dei due actor e gestione dell'esecuzione."""
from scout.cleaning import valida
from scout.config import load_config
from scout.scrapers import apify_immobiliare as ap

CRAWLOOP = {"id": "123456789", "url": "https://www.immobiliare.it/annunci/123456789/", "title": "Trilocale via Mazzini",
            "contract": "sale", "typology": "Appartamento", "price": 245000, "surfaceValue": 92, "floor": "2",
            "elevator": True, "bathroomsValue": 2, "roomsValue": 3, "condition": "Buono / Abitabile",
            "isPrivate": False, "agencyName": "Agenzia Centro", "address": "Via Mazzini 10", "latitude": 45.4410,
            "longitude": 10.9975, "description": "Luminoso trilocale con cantina."}
IGOLAIZOLA = {"id": 120063188, "title": "Apartment",
              "analytics": {"contract": "vendita", "floor": "5", "elevator": True, "advertiser": "agenzia",
                            "agencyName": "Ius Brenta Aste", "typology": "Appartamento"},
              "topology": {"surface": {"size": 86}, "rooms": "5+", "bathrooms": "1", "floor": "5", "lift": True},
              "price": {"value": "€ 202.500", "raw": 202500},
              "geography": {"geolocation": {"latitude": 45.43, "longitude": 10.99}}}


def test_conversione_crawloop():
    l = ap.a_listing(CRAWLOOP)
    assert l.uid == "immobiliare:123456789" and l.prezzo == 245000 and l.mq == 92 and l.piano == "2"
    assert l.lat == 45.441 and l.agenzia == "Agenzia Centro" and l.privato is False and l.bagni == 2
    assert l.descrizione.startswith("Luminoso") and not l.flags


def test_conversione_igolaizola_e_asta():
    l = ap.a_listing(IGOLAIZOLA)
    assert l.uid == "immobiliare:120063188" and l.prezzo == 202500 and l.mq == 86 and l.lon == 10.99
    asta = ap.a_listing({**CRAWLOOP, "id": "9", "contract": "auction"})
    assert asta.flags == ["portale: asta"]
    ok, motivo = valida(asta, load_config())
    assert not ok and motivo.startswith("asta")            # va nella sezione Aste


def test_input_per_actor():
    cfg = load_config()
    c = ap.input_actor(cfg, "crawloop/immobiliare-it-scraper")
    assert len(c) == 2 and "aste-immobiliari/verona" in c[1]["startUrls"][0]["url"] and c[1]["maxItems"] == 300
    i = ap.input_actor(cfg, "igolaizola/immobiliare-it-scraper")
    assert [x["operation"] for x in i] == ["buy", "auction"] and i[0]["municipality"] == "Verona"


class _R:
    def __init__(self, d, code=200):
        self.d, self.status_code, self.text = d, code, ""

    def json(self):
        return self.d

    def raise_for_status(self):
        pass


class _Sessione:
    def __init__(self, righe, stati=("RUNNING", "SUCCEEDED"), log_actor="Finished. Total listings saved: 3",
                 costo=0.2):
        self.headers, self.righe, self.stati, self.log_actor, self.costo = {}, righe, list(stati), log_actor, costo
        self.params = []

    def post(self, url, json, timeout, params=None):
        assert params and params["timeout"] > 300          # timeout della run passato ad Apify
        assert "/acts/crawloop~immobiliare-it-scraper/runs" in url
        self.params.append(params)
        return _R({"data": {"id": "r1", "status": "READY", "defaultDatasetId": "d1"}})

    def get(self, url, params=None, timeout=None):
        if url.endswith("/log"):
            r = _R(None)
            r.text = self.log_actor
            return r
        if "/actor-runs/" in url:
            return _R({"data": {"id": "r1", "status": self.stati.pop(0), "defaultDatasetId": "d1",
                                "usageTotalUsd": self.costo}})
        return _R(self.righe[params["offset"]:params["offset"] + params["limit"]])


def test_esecuzione_e_dataset_paginato():
    righe = [{**CRAWLOOP, "id": str(i)} for i in range(1500)]
    out = ap.esegui_actor("tok", "crawloop/immobiliare-it-scraper", {}, sessione=_Sessione(righe), pausa_s=0)
    assert len(out) == 1500


def test_scrape_parziale_se_raggiunge_il_limite(monkeypatch):
    cfg = load_config()
    cfg["apify"] = {**cfg["apify"], "token": "x", "max_annunci": 2, "includi_aste": False}
    monkeypatch.setattr(ap, "esegui_actor", lambda *a, **k: [{**CRAWLOOP, "id": "1"}, {**CRAWLOOP, "id": "2"}])
    res, completa = ap.scrape(cfg)
    assert len(res) == 2 and completa is False             # limite raggiunto: non segna rimossi
    cfg["apify"]["max_annunci"] = 100
    assert ap.scrape(cfg)[1] is True
    cfg["apify"]["token"] = ""
    monkeypatch.delenv("SCOUT_APIFY_TOKEN", raising=False)
    assert ap.scrape(cfg) == ([], False)


class _Sess:
    """Finta sessione: la seconda lettura dello stato fallisce (rete assente), poi va."""
    def __init__(self):
        self.headers, self.n, self.post_fatti = {}, 0, 0

    def post(self, *a, **k):
        self.post_fatti += 1

    def get(self, url, **k):
        import requests
        if url.endswith("/log"):
            return _R(None)
        self.n += 1
        if "actor-runs" in url:
            if self.n == 2:
                raise requests.ConnectionError("getaddrinfo failed")
            return _R({"data": {"id": "R1", "status": "RUNNING" if self.n == 1 else "SUCCEEDED",
                                "defaultDatasetId": "D1"}})
        return _R([{"id": "1"}])


def test_recupero_run_e_rete_che_cade():
    s = _Sess()
    righe = ap.esegui_actor("tok", "x/y", {}, sessione=s, pausa_s=0, run_id="R1")
    assert righe == [{"id": "1"}] and s.post_fatti == 0       # niente nuovo avvio (non si paga di nuovo)


def test_run_in_timeout_tiene_gli_annunci():
    s = _Sessione([{"id": "1"}, {"id": "2"}], stati=("RUNNING", "TIMED-OUT"))
    righe = ap.esegui_actor("tok", "crawloop/immobiliare-it-scraper", {}, sessione=s, pausa_s=0)
    assert len(righe) == 2 and righe.parziale is True


def test_ricerca_fermata_dal_portale_e_parziale():
    """Immobiliare blocca le pagine dopo la prima: l'actor finisce "SUCCEEDED" ma il suo log dice che si è
    fermato. Gli annunci letti restano, ma il giro non deve far sparire gli altri."""
    log_actor = "Search reports 212 listings across 9 pages\nSearch request failed at page 2. Stopping this search."
    s = _Sessione([{"id": "1"}], log_actor=log_actor)
    righe = ap.esegui_actor("tok", "crawloop/immobiliare-it-scraper", {}, sessione=s, pausa_s=0)
    assert len(righe) == 1 and righe.parziale is True
    s = _Sessione([{"id": "1"}])
    assert ap.esegui_actor("tok", "crawloop/immobiliare-it-scraper", {}, sessione=s, pausa_s=0).parziale is False


def test_spesa_massima_passata_ad_apify(monkeypatch):
    budget = ap.Budget(1.0)
    monkeypatch.setattr(ap, "BUDGET", budget)
    s = _Sessione([{"id": "1"}], costo=0.3)
    ap.esegui_actor("tok", "crawloop/immobiliare-it-scraper", {}, sessione=s, pausa_s=0)
    assert s.params[0]["maxTotalChargeUsd"] == 1.0
    assert budget.speso == 0.3 and budget.prenotato == 0
    # la seconda esecuzione ha solo il residuo; se arriva al tetto l'elenco è parziale
    s = _Sessione([{"id": "1"}], costo=0.7)
    righe = ap.esegui_actor("tok", "crawloop/immobiliare-it-scraper", {}, sessione=s, pausa_s=0)
    assert s.params[0]["maxTotalChargeUsd"] == 0.7 and righe.parziale is True
    # finito il budget non parte più nulla (nessuna spesa)
    import pytest
    with pytest.raises(ap.ApifyErrore):
        ap.esegui_actor("tok", "crawloop/immobiliare-it-scraper", {}, sessione=_Sessione([]), pausa_s=0)


def test_spesa_divisa_tra_esecuzioni_in_parallelo():
    b = ap.Budget(1.0)
    q1 = b.prenota()
    assert q1 == 1.0
    import threading
    quote = []
    t = threading.Thread(target=lambda: quote.append(b.prenota()))
    t.start()
    t.join(0.2)
    assert not quote                                   # aspetta che la prima restituisca il non speso
    b.chiudi(q1, 0.4)
    t.join(5)
    assert quote == [0.6]


MEMO23 = {"id": 131508786, "title": "Attico - Mansarda", "creationDate": 1785775509,
          "analytics": {"price": "590000", "typology": "Attico - Mansarda", "contract": "vendita", "floor": "T, 2",
                        "elevator": True, "advertiser": "agenzia", "propertyStatus": "Ottimo / Ristrutturato",
                        "agencyName": "Sede di Villafranca di Verona"},
          "contract": {"id": 1, "name": "Vendita", "isHidden": False},
          "topology": {"typology": {"id": 5, "name": "Attico - Mansarda"}, "surface": {"size": 163, "unitOfMeasure": "m²"},
                       "rooms": "4", "bathrooms": "3", "floor": "T, 2", "lift": True},
          "price": {"value": "€ 590.000", "raw": 590000, "currency": "EUR"},
          "geography": {"municipality": {"id": 12588, "name": "Villafranca di Verona"},
                        "geolocation": {"latitude": 45.3502, "longitude": 10.843}, "street": None},
          "description": {"reference": "V-48", "content": "Nel cuore di Villafranca, attico con terrazza"}}


def test_riga_memo23_formato_reale():
    """Formato reale di memo23/immobiliare-scraper (prova del 3/12/2026)."""
    l = ap.a_listing(MEMO23)
    assert l.uid == "immobiliare:131508786" and l.prezzo == 590000 and l.mq == 163
    assert l.locali == 4 and l.bagni == 3 and l.ascensore is True and l.privato is False
    assert l.agenzia == "Sede di Villafranca di Verona" and l.lat == 45.3502
    assert l.descrizione.startswith("Nel cuore") and l.data_pubblicazione == "2026-08-03"
    assert l.stato_raw == "Ottimo / Ristrutturato" and l.flags == []
    asta = {**MEMO23, "contract": {"id": 14, "name": "Asta"}}
    assert ap.a_listing(asta).flags == ["portale: asta"]
    # le aste di memo23 hanno contratto "Vendita" ma rty "as" (giro del 4/12/2026)
    assert ap.a_listing({**MEMO23, "rty": "as"}).flags == ["portale: asta"]
    assert ap.a_listing({**MEMO23, "rty": "ad"}).flags == []


def test_input_memo23_per_comune():
    cfg = load_config()
    i = ap.input_actor(cfg, "memo23/immobiliare-scraper")
    assert [x["operation"] for x in i] == ["buy", "auction"]
    assert i[0]["municipality"] == "Verona" and i[0]["excludeAuctions"] is True and i[0]["minPrice"] == 30000
    assert i[1]["maxItems"] == cfg["apify"]["max_aste"]


def test_log_memo23_ok_non_e_parziale():
    ok = "[MAIN] maxItems per startUrl: 600\n[ZERO-DIAG] ok — 175 row(s) produced (site total seen: 175)"
    s = _Sessione([{"id": "1"}], log_actor=ok)
    assert ap.esegui_actor("tok", "crawloop/immobiliare-it-scraper", {}, sessione=s, pausa_s=0).parziale is False
    ko = "[ZERO-DIAG] This run produced 0 rows. reason=client_rejected"
    s = _Sessione([{"id": "1"}], log_actor=ko)
    assert ap.esegui_actor("tok", "crawloop/immobiliare-it-scraper", {}, sessione=s, pausa_s=0).parziale is True


def test_recupero_mai_completo(monkeypatch):
    cfg = load_config()
    cfg["apify"] = {**cfg["apify"], "token": "x", "max_annunci": 100}
    monkeypatch.setenv("SCOUT_APIFY_RUN", "R1")
    monkeypatch.setattr(ap, "esegui_actor", lambda *a, **k: [{**CRAWLOOP, "id": "1"}])
    assert ap.scrape(cfg)[1] is False

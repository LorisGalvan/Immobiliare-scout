"""Telefono del negozio: portali letti passando dal proxy, saltati con avviso se il telefono non c'è."""
import pytest

from scout import pipeline, telefono
from scout.scrapers import browser, casa, idealista
from scout.scrapers.base import BloccatoError
from scout.scrapers.browser import BrowserClient, Risposta

CFG = {"territorio": {"comune": "Verona", "idealista_slug": "verona-verona", "slug_immobiliare": "verona"},
       "scraping": {"pausa_min_s": 0, "pausa_max_s": 0, "backoff_base_s": 0, "rispetta_robots_txt": False,
                    "siti": {}},
       "telefono": {"pausa_min_s": 0, "pausa_max_s": 0}}


def test_tetto_di_pagine_ferma_il_sito(monkeypatch):
    c = BrowserClient(CFG, max_pagine=2)
    monkeypatch.setattr(c, "_scarica", lambda url: Risposta(200, "x" * 30000))
    c.get("https://www.casa.it/a")
    c.get("https://www.casa.it/b")
    with pytest.raises(BloccatoError):
        c.get("https://www.casa.it/c")
    assert "www.casa.it" in c.limite and c.pagine["www.casa.it"] == 2


def test_proxy_dal_ambiente(monkeypatch):
    monkeypatch.delenv("SCOUT_PROXY_TELEFONO", raising=False)
    assert telefono.proxy() is None
    monkeypatch.setenv("SCOUT_PROXY_TELEFONO", "http://localhost:1056")
    assert telefono.proxy() == "http://localhost:1056"
    monkeypatch.setenv("SCOUT_TELEFONO_MAX_PAGINE", "1")
    cli = telefono.crea_client(CFG)
    assert cli.proxy == "http://localhost:1056" and cli.max_pagine == 1 and cli.leggero
    assert cli.polite.session.proxies["https"] == "http://localhost:1056"


def test_url_casa_e_idealista():
    assert casa.search_url(CFG) == "https://www.casa.it/vendita/residenziale/verona/"
    assert casa.search_url(CFG, 3).endswith("/verona/?page=3")
    cfg = {**CFG, "telefono": {"casa_url": "https://www.casa.it/vendita/residenziale/{slug}/?sortType=date_desc"}}
    assert casa.search_url(cfg, 2).endswith("?sortType=date_desc&page=2")
    assert idealista.comune_url(CFG, 2) == \
        "https://www.idealista.it/vendita-case/verona-verona/lista-2.htm?ordine=pubblicazione-desc"


def test_idealista_comune_pagina_reale():
    html = open("tests/fixtures/idealista_reale_2026-11.html", encoding="utf-8").read()

    class Finto:
        blocchi = {}

        def get(self, url):
            return Risposta(200, html)

    cfg = {**CFG, "scraping": {**CFG["scraping"], "max_pagine": 2}}
    res, completo = idealista.scrape_comune(cfg, Finto())
    assert res and completo is False      # c'è una pagina successiva oltre il tetto


def test_casa_parziale_se_non_legge_tutte_le_pagine(monkeypatch):
    monkeypatch.setattr(casa, "parse_search_page", lambda html: ([casa.Listing(source="casa", source_id=html, url="")], 5))
    pagine = iter("abcdef")

    class Finto:
        def get(self, url):
            return Risposta(200, next(pagine))

    cfg = {**CFG, "scraping": {**CFG["scraping"], "max_pagine": 2}}
    res, completo = casa.scrape(cfg, Finto())
    assert len(res) == 2 and completo is False
    cfg["scraping"]["max_pagine"] = 10
    pagine = iter("abcdef")
    res, completo = casa.scrape(cfg, Finto())
    assert len(res) == 5 and completo is True


def test_senza_telefono_salta_con_avviso(monkeypatch, tmp_path):
    monkeypatch.delenv("SCOUT_PROXY_TELEFONO", raising=False)
    monkeypatch.setenv("SCOUT_TELEFONO_MOTIVO", "chiave scaduta")
    riepilogo = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(riepilogo))
    chiamati = []
    monkeypatch.setattr(pipeline, "_scrape_comune", lambda sito, *a: chiamati.append(sito))
    pipeline.scrape_tutto(CFG, None, pipeline.MicrozoneSet([]), siti=["immobiliare", "casa"], comuni=["Verona"])
    assert chiamati == []
    testo = riepilogo.read_text(encoding="utf-8")
    assert "Telefono non raggiungibile (chiave scaduta)" in testo and "immobiliare, casa" in testo


def test_con_telefono_usa_il_browser_e_segna_parziale(monkeypatch, tmp_path):
    monkeypatch.setenv("SCOUT_PROXY_TELEFONO", "http://localhost:1056")
    riepilogo = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(riepilogo))
    monkeypatch.setattr(browser, "disponibile", lambda: True)
    visti, completi = [], {}

    def finto_scrape(sito, c, cli, *a):
        visti.append((sito, cli.proxy, c["scraping"]["max_pagine"]))
        return [casa.Listing(source=sito, source_id="1", url="")], True

    def finto_ingest(cfg, storage, res, zone, fonte, per_comune, verifica=None):
        completi[fonte] = per_comune
        return {}

    monkeypatch.setattr(pipeline, "_scrape_comune", finto_scrape)
    monkeypatch.setattr(pipeline, "ingest", finto_ingest)
    monkeypatch.setattr(BrowserClient, "chiudi", lambda self: None)
    pipeline.scrape_tutto(CFG, None, pipeline.MicrozoneSet([]), siti=["idealista"], comuni=["Verona"])
    assert visti == [("idealista", "http://localhost:1056", 3)]
    assert completi["idealista"] == {"Verona": False}     # solo le prime pagine: nessun annuncio "sparito"
    assert "Telefono raggiungibile" in riepilogo.read_text(encoding="utf-8")

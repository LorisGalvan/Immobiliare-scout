import pytest

from scout.scrapers import browser
from scout.scrapers.base import BloccatoError
from scout.scrapers.browser import BrowserClient, Risposta

CFG = {"scraping": {"pausa_min_s": 0, "pausa_max_s": 0, "backoff_base_s": 0, "rispetta_robots_txt": False}}
URL = "https://www.subito.it/annunci-veneto/vendita/appartamenti/verona/verona/"


def _client(monkeypatch, risposte):
    c = BrowserClient(CFG)
    chiamate = []

    def finto(url):
        chiamate.append(url)
        return risposte.pop(0)

    monkeypatch.setattr(c, "_scarica", finto)
    return c, chiamate


def test_pagina_normale(monkeypatch):
    c, chiamate = _client(monkeypatch, [Risposta(200, "<html>" + "x" * 30000 + "</html>")])
    assert c.get(URL).status_code == 200
    assert len(chiamate) == 1 and c.blocchi["www.subito.it"] == 0


def test_akamai_si_ferma_subito(monkeypatch):
    c, chiamate = _client(monkeypatch, [Risposta(403, "<TITLE>Access Denied</TITLE>", {"Server": "AkamaiGHost"})])
    with pytest.raises(BloccatoError):
        c.get(URL)
    assert len(chiamate) == 1


def test_errore_poi_ok(monkeypatch):
    c = BrowserClient(CFG)
    esiti = [RuntimeError("timeout"), Risposta(200, "x" * 30000)]

    def finto(url):
        e = esiti.pop(0)
        if isinstance(e, Exception):
            raise e
        return e

    monkeypatch.setattr(c, "_scarica", finto)
    assert c.get(URL).status_code == 200


def test_subito_usa_il_browser(monkeypatch, tmp_path):
    from scout import pipeline
    usati = []

    class Finto(BrowserClient):
        def get(self, url, **kw):
            usati.append(url)
            return Risposta(200, "<html></html>")

    monkeypatch.setattr(browser, "disponibile", lambda: True)
    monkeypatch.setattr(browser, "BrowserClient", Finto)
    monkeypatch.setattr(pipeline, "ingest", lambda *a, **k: {})
    cfg = {**CFG, "territorio": {"comune": "Verona"}, "scraping": {**CFG["scraping"], "siti": {"subito": True}}}
    pipeline.scrape_tutto(cfg, None, pipeline.MicrozoneSet([]),
                          siti=["subito"], comuni=["Verona"])
    assert usati and "subito.it" in usati[0]

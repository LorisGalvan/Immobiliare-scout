"""Sito della rete Tecnocasa/Tecnorete: elenco per comune e scheda (pagine vere del 18/12/2026, ridotte)."""
from pathlib import Path

from scout.config import load_config
from scout.scrapers import tecnocasa
from scout.territori import variante

FIX = Path(__file__).parent / "fixtures"


def test_elenco():
    html = (FIX / "tecnocasa_lista.html").read_text(encoding="utf-8")
    annunci, pagine, totale = tecnocasa.parse_search_page(html, "Villafranca di Verona")
    assert (pagine, totale) == (3, 44)
    assert len(annunci) == 15
    a = annunci[0]
    assert a.uid == "tecnocasa:61124402"
    assert a.prezzo == 570000 and a.mq == 310
    assert a.privato is False and a.agenzia is None
    assert a.comune == "Villafranca di Verona"
    assert a.indirizzo == "Via Caluri"
    assert a.tipologia == "Villa singola"
    assert a.url.startswith("https://www.tecnocasa.it/vendita/ville/")


def test_indirizzo_senza_via():
    assert tecnocasa._indirizzo("Verona, Appartamento XXIV Maggio", "Verona") is None
    assert tecnocasa._indirizzo("Verona, Via cernisone - San Michele Extra", "Verona") == "Via cernisone"


def test_box_scartati():
    e = {"id": 1, "detail_url": "https://www.tecnocasa.it/vendita/box-posti-auto/verona/verona/1.html",
         "price": "€ 32.000", "surface": "20 Mq"}
    assert tecnocasa.parse_estate(e) is None


def test_ribasso():
    e = {"id": 2, "detail_url": "https://www.tecnocasa.it/vendita/appartamenti/verona/verona/2.html",
         "price": "€ 215.000", "previous_price": "€ 228.000", "is_discounted": True, "surface": "115 Mq",
         "subtitle": "Verona, Via tamburino sardo - Santa Lucia", "title": "5 locali in vendita"}
    l = tecnocasa.parse_estate(e, "Verona")
    assert l.prezzo == 215000 and l.prezzo_ribassato_da == 228000 and l.tipologia == "5 locali"


def test_scheda():
    html = (FIX / "tecnocasa_scheda.html").read_text(encoding="utf-8")
    e = {"id": 61300715, "detail_url": "https://www.tecnocasa.it/vendita/appartamenti/verona/verona/61300715.html",
         "price": "€ 215.000", "surface": "115 Mq", "subtitle": "Verona, Via tamburino sardo - Santa Lucia",
         "title": "5 locali in vendita"}
    l = tecnocasa.parse_detail_page(html, tecnocasa.parse_estate(e, "Verona"))
    assert l.agenzia == "Affiliato Tecnocasa: Studio Santa Lucia Sas"
    assert abs(l.lat - 45.4215) < 1e-6 and abs(l.lon - 10.9596) < 1e-6 and l.coord_precise
    assert l.piano == "R" and l.ascensore is False
    assert l.indirizzo == "Via tamburino sardo, 8"
    assert "Santa Lucia" in l.descrizione and "<" not in l.descrizione
    assert l.data_pubblicazione == "2026-11-19"


def test_url_per_comune():
    cfg = load_config()
    assert tecnocasa.search_url(cfg) == "https://www.tecnocasa.it/annunci/immobili/veneto/verona/verona.html"
    v = variante(cfg, "Castel d'Azzano")
    assert tecnocasa.search_url(v, 2) == \
        "https://www.tecnocasa.it/annunci/immobili/veneto/verona/castel-d-azzano.html/pag-2"


class _Risposta:
    def __init__(self, text, status_code=200):
        self.text, self.status_code = text, status_code


class _Client:
    def __init__(self, pagine):
        self.pagine, self.url = pagine, []

    def get(self, url):
        self.url.append(url)
        return self.pagine.pop(0)


def test_scrape_completo_e_404():
    html = (FIX / "tecnocasa_lista.html").read_text(encoding="utf-8")
    cfg = variante(load_config(), "Villafranca di Verona")
    c = _Client([_Risposta(html)] * 3)
    annunci, completo = tecnocasa.scrape(cfg, c)
    assert completo and len(c.url) == 3 and c.url[2].endswith("/pag-3")
    annunci, completo = tecnocasa.scrape(cfg, _Client([_Risposta("", 404)]))
    assert annunci == [] and completo is False


def test_schede_solo_per_i_nuovi(tmp_path):
    from scout.models import Listing
    from scout.pipeline import _schede_tecnocasa
    from scout.storage import Storage
    st = Storage(tmp_path / "a.sqlite")
    noto = Listing(source="tecnocasa", source_id="1", url="u1", prezzo=100000, mq=80, lat=45.4, lon=10.9,
                   agenzia="Affiliato Tecnocasa: X", descrizione="già letta", comune="Verona")
    st.upsert([noto])
    scheda = (FIX / "tecnocasa_scheda.html").read_text(encoding="utf-8")
    c = _Client([_Risposta(scheda)])
    a = Listing(source="tecnocasa", source_id="1", url="u1", prezzo=95000, mq=80, coord_precise=False)
    b = Listing(source="tecnocasa", source_id="2", url="u2", prezzo=200000, mq=90, coord_precise=False)
    _schede_tecnocasa(load_config(), st, c, [a, b])
    assert c.url == ["u2"]                       # la scheda solo per quello nuovo
    assert a.lat == 45.4 and a.coord_precise and a.agenzia == "Affiliato Tecnocasa: X"
    assert b.agenzia == "Affiliato Tecnocasa: Studio Santa Lucia Sas" and b.lat


def test_comune_senza_annunci_si_ferma_alla_prima_pagina():
    vuota = """<estates-index :estates="[]" :pagination='{"total_pages": 0, "total_items": 0}'></estates-index>"""
    c = _Client([_Risposta(vuota) for _ in range(5)])
    annunci, _ = tecnocasa.scrape({"territorio": {"comune": "Monteviale"}}, c)
    assert annunci == [] and len(c.url) == 1

"""Siti delle agenzie di Vicenza (schede vere del 30/12/2026, poche per sito, senza telefoni)."""
import gzip
import json
from pathlib import Path

import pytest

from scout.config import load_config
from scout.models import Listing
from scout.scrapers import agenzie as A
from scout.scrapers import agenzie_vicenza as V

PAGINE = json.loads(gzip.decompress((Path(__file__).parent / "fixtures" / "agenzie_vicenza.json.gz").read_bytes()))


@pytest.fixture(scope="module")
def cfg():
    return load_config()


class _R:
    status_code, url = 200, "x"

    def __init__(self, text):
        self.text = text


class _Client:
    """Risponde con le pagine date, in ordine; poi ripete l'ultima."""
    def __init__(self, pagine):
        self.pagine, self.url, self.moduli = list(pagine), [], []

    def get(self, url, **kw):
        self.url.append(url)
        return _R(self.pagine.pop(0) if len(self.pagine) > 1 else self.pagine[0])

    def post_form(self, url, campi, **kw):
        self.moduli.append(campi)
        return self.get(url)


@pytest.mark.parametrize("sito,elenco,schede,primo", [
    ("risorse", V.risorse_elenco, 6, ("5151627", "Costabissara", 280000, 100, "Via Santa Caterina")),
    ("retecasa", V.retecasa_elenco, 6, ("157306", "Vicenza", 105000, None, None)),
    ("stabilia", V.stabilia_elenco, 4, ("30367", "Vicenza", 150000, 170, "Ponte Alto")),
    ("cost", V.cost_elenco, 5, ("2223", "Vicenza", 215000, 132, "Viale Trieste")),
    ("canova", V.canova_elenco, 5, ("04PNH", "Vicenza", None, 662, "via Gorizia")),
    ("maisondavid", V.maison_elenco, 4, ("3796", "Quinto Vicentino", 230000, 140, None)),
    ("abitare", V.abitare_elenco, 4, ("tricamere-terrazzato-con-doppi-servizi-e-garage-doppio", "Vicenza", 258000, 151, "Via Quadri")),
    ("dotticasa", V.dotticasa_elenco, 8, ("330674", "Vicenza", 149000, 136, None)),
    ("giuliato", V.giuliato_elenco, 5, ("81", "Vicenza", 130000, None, None)),
    ("dam", V.dam_elenco, 4, None),
    ("iconacasa", V.iconacasa_elenco, 4, ("47599", "Vicenza", 124000, 89, "Via Valerio Belli")),
    ("tosetto", V.tosetto_elenco, 6, ("ST545", "Vicenza", 290000, 136, "Viale Dal Verme")),
    ("vonpoll", V.vonpoll_elenco, 6, ("330009815", "Vicenza", 870000, None, None)),
])
def test_elenco(cfg, sito, elenco, schede, primo):
    annunci, chiavi = elenco(PAGINE[sito], cfg)
    assert len(set(chiavi)) == schede and 0 < len(annunci) <= schede
    if primo:
        a = annunci[0]
        assert (a.source_id, a.comune, a.prezzo, a.mq, a.indirizzo) == primo
    for a in annunci:
        assert a.source == sito and a.privato is False and a.agenzia and a.foto.startswith("http")
        assert a.url.startswith("http") or sito == "tosetto"


def test_solo_vendite_nei_comuni_seguiti(cfg):
    # Posina, Gallio, Montecchio Maggiore fuori; "Marostica Vicenza" non è in città; gli affitti no
    assert {a.comune for a in V.risorse_elenco(PAGINE["risorse"], cfg)[0]} == {"Costabissara", "Dueville"}
    assert {a.comune for a in V.retecasa_elenco(PAGINE["retecasa"], cfg)[0]} == {"Vicenza", "Caldogno"}
    assert not any("Affitto" in a.titolo for a in V.dotticasa_elenco(PAGINE["dotticasa"], cfg)[0])
    # Von Poll mette insieme vendite e affitti: 3.000 € è un canone
    assert "3300010463" not in {a.source_id for a in V.vonpoll_elenco(PAGINE["vonpoll"], cfg)[0]}
    # Tosetto: Brendola e Sarego sono fuori, "Zona: Costabissara" è un comune seguito
    t = {a.source_id: a.comune for a in V.tosetto_elenco(PAGINE["tosetto"], cfg)[0]}
    assert t["Cs160"] == "Costabissara" and "688" not in t and "CZ010" not in t


@pytest.mark.parametrize("testo,no", [
    ("Trilocale con garage", False), ("Garage", True), ("Terreno edificabile", True), ("Casa con terreno", False),
    ("Appartamento in affitto", True), ("Appartamento affittato, ottima rendita", False), ("Negozio", False),
    ("Capannone con uffici", True), ("Ufficio - Studio", False),
])
def test_tipo_no(testo, no):
    assert V.tipo_no(testo) is no


@pytest.mark.parametrize("luogo,comune", [
    ("Torri di Quartesolo (VI) Marola", "Torri di Quartesolo"), ("Isola Vicentina", None), ("San Giacomo", None),
    ("Nella provincia di Verona spettacolare villa", None), ("Quinto Vicentino", "Quinto Vicentino"),
])
def test_comune_scritto(cfg, luogo, comune):
    assert V.comune_scritto(luogo, cfg) == comune


def test_via_nella_descrizione():
    assert V._via_pulita("Zona Viale Trieste In posizione interna") == "Viale Trieste"
    assert V._via_pulita("Attico in Contrà San Paolo, luminoso") == "Contrà San Paolo"
    assert V._via_pulita("bella contrada") is None


def test_schede():
    l = A.LETTORI["dotticasa"][1](PAGINE["scheda_dotticasa"], Listing(source="dotticasa", source_id="1"))
    assert (round(l.lat, 3), round(l.lon, 3), l.coord_precise) == (45.549, 11.573, True)
    assert l.indirizzo == "via Giorgione 132" and len(l.descrizione) > 200
    l = A.LETTORI["dam"][1](PAGINE["scheda_dam"], Listing(source="dam", source_id="1"))
    assert l.indirizzo == "Via Domenico Cariolato" and l.lat == 45.5501 and l.piano == "2" and l.ascensore is False
    # Iconacasa: la via della casa, non quella dell'agenzia
    l = A.LETTORI["iconacasa"][1](PAGINE["scheda_iconacasa"], Listing(source="iconacasa", source_id="1"))
    assert l.indirizzo == "Via Valerio Belli 22" and "SAN PIO X" in l.descrizione


def test_punto_di_zona_non_e_preciso():
    html = '<div class="listing_single_description">Tricamere luminoso</div><div id="map-canvas" data-lat="45,5501" data-lon="11,5253"></div>'
    l = A.LETTORI["stabilia"][1](html, Listing(source="stabilia", source_id="1", indirizzo="Ponte Alto"))
    assert l.lat == 45.5501 and l.coord_precise is False


def test_vicentina_prende_il_comune_dalla_scheda(cfg):
    c = _Client([PAGINE["vicentina"], PAGINE["vicentina"], PAGINE["scheda_vicentina"]])
    res, ok = A.LETTORI["vicentina"][0](cfg, c)
    assert ok and len(res) == 3 and {a.comune for a in res} == {"Vicenza"}
    assert res[0].tipologia == "Appartamento" and res[0].prezzo == 150000 and res[0].mq == 90


def test_pagina_dopo_con_il_modulo(cfg):
    modulo = '<form id="aspnetForm"><input type="hidden" name="__VIEWSTATE" value="abc"><a href="#">lnkNext</a></form>'
    altra = PAGINE["stabilia"].replace("/immobile/", "/immobile/9")
    c = _Client([PAGINE["stabilia"] + modulo, altra])
    res, ok = V.stabilia(cfg, c)
    assert ok and len(c.moduli) == 1 and c.moduli[0]["__VIEWSTATE"] == "abc"
    assert c.moduli[0]["__EVENTTARGET"].endswith("lnkNext") and len(res) == 2 * len(V.stabilia_elenco(PAGINE["stabilia"], cfg)[0])


def test_blocco_a_meta_non_fa_sparire_gli_annunci(cfg):
    class Rotto(_Client):
        def get(self, url, **kw):
            if self.url:
                raise RuntimeError("giù")
            return super().get(url)
    res, ok = V.maison(cfg, Rotto([PAGINE["maisondavid"]]))
    assert res and not ok


def test_ogni_sito_ha_lettore_e_nome(cfg):
    from scout.cleaning import PRIORITA
    nomi = (Path(__file__).parent.parent / "web/src/lib/format.ts").read_text(encoding="utf-8")
    for s in cfg["agenzie"]["siti"]:
        assert s in A.LETTORI and s in PRIORITA and f"  {s}: " in nomi


def test_pagina_utf8_senza_codifica_dichiarata():
    import requests
    from scout.scrapers.base import PoliteClient
    r = requests.Response()
    r.status_code, r._content, r.headers["Content-Type"] = 200, "Sì, € 79.000".encode(), "text/html"
    r.encoding = "ISO-8859-1"                 # quello che fa requests se il sito non dice niente
    PoliteClient._codifica(r)
    assert r.text == "Sì, € 79.000" and A.euro(r.text) == 79000
    r._content = "Sì".encode("latin-1")
    r.encoding = "ISO-8859-1"
    PoliteClient._codifica(r)
    assert r.text == "Sì"


def test_siti_insieme_e_uno_rotto_non_ferma_gli_altri(cfg, tmp_path, monkeypatch):
    from scout.geo.microzones import MicrozoneSet
    from scout.pipeline import leggi_siti_agenzie
    from scout.scrapers.base import PoliteClient
    from scout.storage import Storage

    def sito(nome):
        def leggi(cfg, client):
            client.richieste += 1
            return [Listing(source=nome, source_id="1", url="u", titolo="Casa", descrizione="bella casa", prezzo=1e5,
                            mq=90, comune=c) for c in ("Vicenza", "Schio")][:1], True
        return leggi

    def rotto(cfg, client):
        raise KeyError("sito cambiato")
    monkeypatch.setitem(A.LETTORI, "uno", (sito("uno"), None, "Uno"))
    monkeypatch.setitem(A.LETTORI, "due", (sito("due"), None, "Due"))
    monkeypatch.setitem(A.LETTORI, "rotto", (rotto, None, "Rotto"))
    cfg = {**cfg, "agenzie": {"siti": ["uno", "rotto", "due"]}, "geocoding": {"attivo": False}}
    c = PoliteClient(cfg)
    ris = leggi_siti_agenzie(cfg, Storage(tmp_path / "a.sqlite"), MicrozoneSet([]), c, ["Vicenza"])
    assert [len(ris[n]["nuovi"]) for n in ("uno", "rotto", "due")] == [1, 0, 1]
    assert c.richieste == 2


def test_verifica_a_meta_elenco_non_e_la_fine(cfg):
    """Retecasa a volte risponde con una pagina di controllo: gli annunci non letti non sono spariti."""
    controllo = "<p>Un momento, per favore… Attendi che la tua richiesta venga verificata</p>"
    res, ok = V.retecasa(cfg, _Client([PAGINE["retecasa"], controllo]))
    assert res and not ok
    res, ok = V.retecasa(cfg, _Client([PAGINE["retecasa"], "<p>fine</p>", PAGINE["retecasa"], "<p>fine</p>"]))
    assert res and ok

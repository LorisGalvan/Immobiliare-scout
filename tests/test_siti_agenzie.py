"""Siti delle singole agenzie (pagine vere del 18/12/2026, senza script e immagini)."""
import re
from pathlib import Path

import pytest

from scout.config import load_config
from scout.models import Listing
from scout.scrapers import agenzie as A

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def cfg():
    return load_config()


def _html(nome):
    if (FIX / (nome + ".gz")).exists():        # pagine grandi salvate compresse
        import gzip
        return gzip.decompress((FIX / (nome + ".gz")).read_bytes()).decode("utf-8")
    return (FIX / nome).read_text(encoding="utf-8")


@pytest.mark.parametrize("luogo,comune", [
    ("Montorio", "Verona"), ("Borgo Venezia", "Verona"), ("Quinto di Valpantena", "Verona"),
    ("Lugagnano", "Sona"), ("Villafranca", "Villafranca di Verona"), ("Grezzana", "Grezzana"),
    ("San Giovanni Lupatoto", "San Giovanni Lupatoto"), ("Bosco Chiesanuova", None), ("San Bonifacio", None),
])
def test_comune_del_luogo(cfg, luogo, comune):
    assert A.comune_del_luogo(luogo, cfg) == comune


def test_rinaldi(cfg):
    annunci, n = A.rinaldi_elenco(_html("rinaldi_lista.html"), cfg)
    assert n == 9 and len(annunci) == 9
    a = annunci[0]
    assert a.uid == "rinaldi:villa-singola" and a.prezzo == 490000 and a.comune == "Verona"
    assert a.indirizzo == "Montorio" and a.agenzia == "Rinaldi Case" and a.privato is False
    assert {x.indirizzo for x in annunci} == {"Montorio", "Borgo Venezia", "Mizzole"}
    l = A.rinaldi_scheda(_html("rinaldi_scheda.html"), a)
    assert l.mq == 280 and l.bagni == 3 and l.descrizione.startswith("Montorio:")


def test_piasente_solo_vendite_dei_comuni_seguiti(cfg):
    annunci, n = A.piasente_elenco(_html("piasente_lista.html"), cfg)
    assert n == 4                                    # 2 affitti esclusi
    assert [x.uid for x in annunci] == ["piasente:5097602", "piasente:4645749"]   # San Bonifacio fuori
    a = annunci[0]
    assert a.prezzo == 750000 and a.mq == 197 and a.locali == 4 and a.bagni == 2 and a.comune == "Verona"
    assert a.url == "https://www.piasente.it/immobili/5097602"
    l = A.piasente_scheda(_html("piasente_scheda.html"), a)
    assert "San Bonifacio" in l.descrizione and l.stato == "nuovo"


def test_okcasa(cfg):
    annunci, ids = A.okcasa_elenco(_html("okcasa_lista.html"), cfg)
    assert len(ids) == 10                            # anche Gorizia e Monfalcone, scartati
    assert [(x.source_id, x.comune) for x in annunci] == [
        ("3385", "Verona"), ("3382", "Buttapietra"), ("3379", "Sona")]
    a = annunci[0]
    assert a.prezzo == 205000 and a.mq == 85 and a.tipologia == "Appartamento"
    l = A.okcasa_scheda(_html("okcasa_scheda.html"), Listing(source="okcasa", source_id="3385"))
    assert (round(l.lat, 4), round(l.lon, 4)) == (45.4178, 10.9696) and l.coord_precise
    assert l.indirizzo == "via carlo alberto"
    assert l.descrizione.startswith("GOLOSINE") and "Le informazioni contenute" not in l.descrizione


class _R:
    def __init__(self, text, status_code=200):
        self.text, self.status_code = text, status_code


class _Client:
    def __init__(self, pagine):
        self.pagine, self.url, self.blocchi = list(pagine), [], {}

    def get(self, url):
        self.url.append(url)
        return self.pagine.pop(0)


def test_rinaldi_pagine_fino_al_404(cfg):
    c = _Client([_R(_html("rinaldi_lista.html")), _R(_html("rinaldi_lista.html")), _R("", 404)])
    annunci, completo = A.rinaldi(cfg, c)
    assert completo and len(c.url) == 3 and c.url[1].endswith("/page/2/") and len(annunci) == 9


def test_okcasa_si_ferma_se_la_pagina_si_ripete(cfg):
    p = _R(_html("okcasa_lista.html"))
    c = _Client([p, p])
    annunci, completo = A.okcasa(cfg, c)
    assert completo and len(c.url) == 2 and "page=2" in c.url[1]


def test_lettura_completa_con_schede_solo_nuove(cfg, tmp_path):
    from scout.pipeline import leggi_siti_agenzie
    from scout.storage import Storage
    from scout.geo.microzones import MicrozoneSet
    cfg = {**cfg, "agenzie": {"siti": ["okcasa"], "max_schede_per_giro": 5},
           "geocoding": {"attivo": False}}
    st = Storage(tmp_path / "a.sqlite")
    st.upsert([Listing(source="okcasa", source_id="3382", url="x", prezzo=350000, lat=45.3, lon=11.0,
                       descrizione="già letta " * 30, comune="Buttapietra", agenzia="OK CASA web Italia")])
    lista, scheda = _R(_html("okcasa_lista.html")), _R(_html("okcasa_scheda.html"))
    c = _Client([lista, lista, scheda, scheda])
    ris = leggi_siti_agenzie(cfg, st, MicrozoneSet([]), c, ["Verona", "Sona"])   # Buttapietra non seguito oggi
    assert sum(1 for u in c.url if "/ricerca/33" in u) == 2       # schede di Verona e Sona, non di Buttapietra
    assert len(ris["okcasa"]["nuovi"]) == 2


def test_doppione_rinaldi_con_portale():
    """Stesso immobile su Immobiliare (via precisa) e sul sito Rinaldi (solo la località, geocodificata
    al centro della frazione a 2 km): stesso testo, mq e prezzo -> un solo immobile."""
    from scout.doppioni import stesso_immobile
    testo = ("MONTORIO: Nella primissima collina sopra Montorio proponiamo Villino indipendente contornato "
             "da oltre 4000 mq di terreno esclusivo. L'abitazione al piano terra è dotata di soggiorno, "
             "cucina e pranzo in unico ambiente, tre camere e due bagni, con garage doppio e cantina.")
    portale = Listing(source="immobiliare", source_id="1", prezzo=490000, mq=180, lat=45.4560, lon=11.0560,
                      coord_precise=True, indirizzo="Via Olivè 10", descrizione=testo, agenzia="RINALDI CASE")
    sito = Listing(source="rinaldi", source_id="villa-singola", prezzo=490000, mq=180, lat=45.4440, lon=11.0400,
                   coord_precise=False, indirizzo="Montorio", descrizione=testo, agenzia="Rinaldi Case")
    assert stesso_immobile(portale, sito)
    sito.coord_precise = True                 # com'era prima: il centro della frazione contava come preciso
    assert not stesso_immobile(portale, sito)


def test_localita_gia_in_archivio_non_diventa_precisa(cfg, tmp_path):
    from scout.pipeline import _schede_nuove
    from scout.storage import Storage
    st = Storage(tmp_path / "a.sqlite")
    st.upsert([Listing(source="rinaldi", source_id="x", url="u", prezzo=1, mq=90, lat=45.4, lon=11.0,
                       coord_precise=True, descrizione="d" * 200, indirizzo="Montorio")])
    l = Listing(source="rinaldi", source_id="x", url="u", prezzo=1, indirizzo="Montorio", coord_precise=False)
    _schede_nuove(cfg, st, None, [l], "rinaldi", None, 5, serve_agenzia=False)
    assert l.lat == 45.4 and l.coord_precise is False


def test_rinaldi_punto_mappa_e_via_dal_testo():
    html = _html("rinaldi_scheda.html")
    l = A.rinaldi_scheda(html, Listing(source="rinaldi", source_id="a", indirizzo="Montorio"))
    assert l.lat is None                          # fixture senza script: niente mappa
    vero = html + '<script>var p = new google.maps.LatLng(45.46213030983584,11.06082842622917);</script>'
    l = A.rinaldi_scheda(vero, Listing(source="rinaldi", source_id="a", indirizzo="Montorio"))
    assert round(l.lat, 4) == 45.4621 and l.coord_precise
    finto = html.replace("Montorio: In zona", "Montorio: In Via Mattarana in zona") + \
        '<script>var p = new google.maps.LatLng(26.011812,-80.14524499999999);</script>'
    l = A.rinaldi_scheda(finto, Listing(source="rinaldi", source_id="a", indirizzo="Montorio"))
    assert l.lat is None and l.indirizzo == "Via Mattarana"


def test_via_nel_testo():
    assert A.via_nel_testo("in Piazza della Pieve a Montorio") == "Piazza della Pieve"
    assert A.via_nel_testo("comodo a via roma") is None


def test_gabetti():
    annunci, pagine = A.gabetti_elenco(_html("gabetti_lista.html"), "Verona")
    assert pagine == 2 and len(annunci) == 4                   # uffici e negozi esclusi
    a = annunci[1]
    assert a.uid == "gabetti:3287310" and a.prezzo == 540000 and a.mq == 130 and a.coord_precise
    assert a.url == "https://www.gabetti.it/vendita/verona/appartamento/3287310"
    assert annunci[0].descrizione and not annunci[0].coord_precise      # "SNC": senza civico


def test_dove():
    annunci, pagine = A.dove_elenco(_html("dove_lista.html"), "Verona")
    assert pagine == 1 and len(annunci) == 9
    a = annunci[0]
    assert a.uid == "dove:15029" and a.prezzo == 182000 and a.mq == 110 and a.piano == "5"
    assert a.indirizzo == "Piazza dei Caduti, 38"
    l = A.dove_scheda(_html("dove_scheda.html"), a)
    assert round(l.lat, 3) == 45.42 and l.coord_precise and l.descrizione.startswith("In palazzina")


def test_iad(cfg):
    annunci, n = A.iad_elenco(_html("iad_lista.html"), cfg)
    assert n == 30 and len(annunci) == 10                     # gli altri sono fuori dai comuni seguiti
    a = annunci[0]
    assert a.uid == "iad:176325" and a.prezzo == 820000 and a.mq == 200 and a.comune == "Verona"
    assert a.url == "https://www.iad-italia.it/annuncio/appartamento-vendita-5-locali-verona-200m2/r176325"
    assert a.tipologia == "Appartamento"


def test_dove_solo_del_comune():
    # la stessa pagina chiesta per un altro comune: Dove.it mostrerebbe case di Verona, vanno scartate
    annunci, _ = A.dove_elenco(_html("dove_lista.html"), "Castel d'Azzano", "castel-d-azzano")
    assert annunci == []
    annunci, _ = A.dove_elenco(_html("dove_lista.html"), "Verona", "verona")
    assert len(annunci) == 9


def test_iad_comune_esatto(cfg):
    assert A.comune_del_luogo("San Zeno di Montagna", cfg, esatto=True) is None
    assert A.comune_del_luogo("San Giovanni Lupatoto", cfg, esatto=True) == "San Giovanni Lupatoto"
    assert A.comune_del_luogo("Verona", cfg, esatto=True) == "Verona"


def test_foto_principale(cfg):
    """La prima foto di ogni annuncio serve al controllo della scritta VENDUTO."""
    casi = [A.rinaldi_elenco(_html("rinaldi_lista.html"), cfg)[0], A.piasente_elenco(_html("piasente_lista.html"), cfg)[0],
            A.okcasa_elenco(_html("okcasa_lista.html"), cfg)[0], A.gabetti_elenco(_html("gabetti_lista.html"), "Verona")[0],
            A.dove_elenco(_html("dove_lista.html"), "Verona")[0], A.iad_elenco(_html("iad_lista.html"), cfg)[0]]
    for annunci in casi:
        assert annunci and all(a.foto and a.foto.startswith("https://") for a in annunci)
    assert casi[1][0].foto.endswith("/5097602/000__2-11.jpg")


def test_tempocasa(cfg):
    annunci, n = A.tempocasa_elenco(_html("tempocasa_lista.html"), cfg)
    assert n == 12 and len(annunci) == 9                       # gli altri fuori dai comuni seguiti
    a = annunci[0]
    assert a.uid == "tempocasa:14636524" and a.comune == "Verona" and a.prezzo == 185000 and a.mq == 115
    assert a.locali == 3 and a.bagni == 1 and a.indirizzo == "Via san marco, 90" and a.foto.startswith("https://cdn.tempocasa.com/")
    assert a.url == "https://tempocasa.it/it/vendita/verona/verona/trilocale/14636524"
    l = A.tempocasa_scheda(_html("tempocasa_scheda.html"), a)
    assert round(l.lat, 3) == 45.441 and l.coord_precise and l.descrizione.startswith("Nella zona di Borgo Milano")


def test_engel(cfg):
    annunci, tot, n = A.engel_elenco(_html("engel_lista.html"), cfg)
    assert tot == 48 and n == 23 and len(annunci) == 14        # commerciali e fuori zona esclusi
    a = annunci[0]
    assert a.uid == "engel:W-04CGHS" and a.comune == "Verona" and a.prezzo == 580000 and a.mq == 259
    assert a.indirizzo == "Borgo Milano" and not a.coord_precise and a.foto.startswith("https://uploadcare.engelvoelkers.com/")
    assert not any("commerciale" in x.titolo.lower() for x in annunci)
    l = A.engel_scheda(_html("engel_scheda.html"), a)
    assert l.descrizione.startswith("Villa Baietta")


def test_remax():
    annunci, pagine = A.remax_elenco(_html("remax_lista.html"), "Villafranca di Verona")
    assert pagine == 1 and len(annunci) == 5
    a = annunci[0]
    assert a.uid == "remax:39181049-65" and a.prezzo == 830000 and a.mq == 277 and a.lat
    assert a.url == "https://class.remax.it/vendita-attico-mansarda/villafranca-di-verona/villafranca-di-verona-39181049-65"
    assert a.foto and a.agenzia.startswith("REMAX")
    assert A.remax_elenco(_html("remax_lista.html"), "Verona")[0] == []    # altro comune: niente


def test_borgotrento(cfg):
    annunci, n = A.borgotrento_elenco(_html("borgotrento_lista.html"), cfg)
    assert n == 6 and len(annunci) == 3          # garage e Gazzo Veronese esclusi; "trilocale con garage" resta
    a = next(x for x in annunci if x.source_id == "3-camere-av-06")
    assert a.prezzo == 388000 and a.mq == 145 and a.locali == 3 and a.indirizzo == "via Generale Gaetano Giardino 6"
    assert a.comune == "Verona" and a.foto
    assert next(x for x in annunci if x.source_id == "1-camera-av1b").indirizzo is None   # "Come nuovo: ..." non è una via
    assert A.borgotrento_scheda(_html("borgotrento_scheda.html"), a).descrizione.startswith("In un elegante palazzo")


def test_tipo_con_garage():
    assert not A._tipo_no("Come nuovo: trilocale ristrutturato con garage")
    assert A._tipo_no("Garage doppio") and A._tipo_no("Locale commerciale con corte")


def test_infinity(cfg):
    annunci, n = A.infinity_elenco(_html("infinity_lista.html"), cfg)
    assert n == 12 and len(annunci) == 4
    a = annunci[0]
    assert a.comune == "Sona" and a.prezzo == 248000 and a.mq == 112 and a.locali == 3 and a.bagni == 2
    assert a.foto.endswith(".webp") and a.url.startswith("https://www.infinitycasa.net/it/")
    assert A.infinity_scheda(_html("infinity_scheda.html"), a).descrizione.startswith("E se il fascino")


def test_toscano(cfg):
    annunci = A.toscano_elenco(_html("toscano_lista.html"), cfg)
    assert len(annunci) == 8 and all(a.comune == "Verona" and a.foto for a in annunci)
    a = next(x for x in annunci if x.source_id == "1205247")
    assert a.prezzo == 535000 and a.mq == 105 and a.indirizzo == "Via del Fante" and a.descrizione.startswith("CITTADELLA")
    # dal 28/12/2026 il sito scrive i prezzi all'inglese ("€ 535,000"): prima si leggeva 535 €
    inglese = A.toscano_elenco(re.sub(r"€ (\d+)\.(\d{3})", r"€ \1,\2", _html("toscano_lista.html")), cfg)
    assert {x.source_id: x.prezzo for x in inglese} == {x.source_id: x.prezzo for x in annunci}


def test_euro():
    assert A.euro("€ 280,000") == A.euro("€ 280.000") == A.euro("Prezzo € 280000 |") == 280000
    assert A.euro("€ 1,250,000") == 1250000 and A.euro("senza prezzo") is None


def test_prezzo_letto_male(tmp_path):
    from scout.storage import Storage
    st = Storage(tmp_path / "a.sqlite")
    l = Listing(source="toscano", source_id="1", url="u", titolo="t", prezzo=280000, comune="Verona")
    st.upsert([l], giorno="2026-12-27")
    st.upsert([Listing(source="toscano", source_id="1", url="u", titolo="t", prezzo=280, comune="Verona")],
              giorno="2026-12-28")
    assert st.conn.execute("SELECT prezzo FROM annunci").fetchone()[0] == 280000
    assert [r[0] for r in st.conn.execute("SELECT prezzo FROM prezzi ORDER BY data")] == [280000]
    # archivio già sporcato dal giro del 28/12: la riparazione all'apertura lo rimette a posto
    st.conn.execute("INSERT INTO prezzi VALUES ('toscano:1','2026-12-28',280)")
    st.conn.execute("UPDATE annunci SET prezzo=280")
    st.conn.execute("INSERT INTO alert_inviati VALUES ('toscano:1','occasione','2026-12-28')")
    st.conn.commit()
    st2 = Storage(tmp_path / "a.sqlite")
    assert st2.conn.execute("SELECT prezzo FROM annunci").fetchone()[0] == 280000
    assert st2.conn.execute("SELECT count(*) FROM prezzi").fetchone()[0] == 1
    assert not st2.gia_avvisato("toscano:1", "occasione")
    # un ribasso vero resta
    st2.upsert([Listing(source="toscano", source_id="1", url="u", titolo="t", prezzo=260000, comune="Verona")],
               giorno="2026-12-29")
    assert Storage(tmp_path / "a.sqlite").conn.execute("SELECT prezzo FROM annunci").fetchone()[0] == 260000


def test_primacasa(cfg):
    annunci = A.primacasa_elenco(_html("primacasa_lista.html"), cfg)
    assert len(annunci) == 9 and all(a.foto for a in annunci)                 # Vigasio, Villa Bartolomea fuori
    a = annunci[0]
    assert a.uid == "primacasa:526773" and a.comune == "Verona" and a.prezzo == 175000 and a.mq == 76 and a.bagni == 1
    assert a.agenzia == "Primacasa Castello Case di B.C."
    l = A.primacasa_scheda(_html("primacasa_scheda.html"), a)
    assert round(l.lat, 3) == 45.433 and l.indirizzo == "Via XXVI Aprile" and not l.coord_precise
    assert l.descrizione.startswith("Centro Lugagnano di Sona")


def test_latuacasa():
    annunci, n = A.latuacasa_elenco(_html("latuacasa_lista.html"))
    assert n == 10 and len(annunci) == 9                                      # il garage è escluso
    a = annunci[0]
    assert a.uid == "latuacasa:10786" and a.prezzo == 110000 and a.mq == 54 and a.bagni == 1 and a.foto
    l = A.latuacasa_scheda(_html("latuacasa_scheda.html"), a)
    assert l.comune == "Valeggio sul Mincio" and l.descrizione.startswith("A Valeggio sul Mincio")


def test_immobilplace(cfg):
    cand = A.immobilplace_candidati(_html("immobilplace_sitemap.xml"), cfg)
    assert len(cand) == 20 and all(c.startswith("https://immobilplace.com/immobili/") for c in cand)
    u = "https://immobilplace.com/immobili/splendida-villetta-a-schiera-in-vendita-a-lugagnano-di-sona"
    l = A.immobilplace_scheda(_html("immobilplace_scheda.html"), u, cfg)
    assert l.comune == "Sona" and l.prezzo == 329000 and l.mq == 166 and l.bagni == 3
    assert l.indirizzo == "Via Scurtoli 15/C" and l.foto and l.descrizione.startswith("In esclusiva")


def test_fonte_ferma(tmp_path, cfg):
    from scout.analysis import fonti_ferme
    from scout.storage import Storage
    st = Storage(tmp_path / "a.sqlite")
    oggi = __import__("datetime").date.today()
    giorno = lambda n: (oggi - __import__("datetime").timedelta(days=n)).isoformat()
    for src in ("engel", "toscano", "immobiliare"):
        st.upsert([Listing(source=src, source_id="1", url="u", titolo="t", prezzo=200000, comune="Verona")], giorno=giorno(9))
    st.conn.execute("INSERT INTO esecuzioni (ts,fonte,annunci,nuovi,ribassi,rimossi,completa) VALUES (?, 'engel', 5, 0, 0, 0, 1)",
                    (giorno(8) + "T05:00:00",))
    st.conn.execute("INSERT INTO esecuzioni (ts,fonte,annunci,nuovi,ribassi,rimossi,completa) VALUES (?, 'engel', 0, 0, 0, 0, 0)",
                    (giorno(1) + "T05:00:00",))
    st.conn.execute("INSERT INTO esecuzioni (ts,fonte,annunci,nuovi,ribassi,rimossi,completa) VALUES (?, 'toscano', 5, 0, 0, 0, 1)",
                    (giorno(1) + "T05:00:00",))
    st.commit()
    # engel non si legge per intero da 8 giorni; immobiliare (portale letto a mano con Apify) non conta
    assert fonti_ferme(st, cfg) == {"engel": giorno(8)}
    assert st.conn.execute("SELECT count(*) FROM annunci WHERE attivo=1").fetchone()[0] == 3   # nessuno segnato venduto

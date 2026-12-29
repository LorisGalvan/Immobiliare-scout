"""Vicenza e hinterland: seconda città nello stesso archivio, con mercato separato da Verona."""
import copy
import json

import pandas as pd
import pytest
from shapely.geometry import box, mapping

from scout import controllo_zona, pipeline, territori
from scout.analysis import analizza
from scout.cleaning import valida
from scout.commerciali import AreeProduttive, analizza_commerciali, indizi, piano_dal_testo, solo_attivita
from scout.config import load_config
from scout.email_avvisi import _comune
from scout.geo.microzones import Microzona, MicrozoneSet
from scout.models import Listing
from scout.scrapers import agenzie, subito, tecnocasa

CFG = load_config()


def test_comuni_e_scelta():
    vi = territori.scegli(CFG, "vicenza e hinterland")
    assert vi[0] == "Vicenza" and "Creazzo" in vi and len(vi) == 13
    vr = territori.scegli(CFG, "verona e hinterland")
    assert vr[0] == "Verona" and "Sona" in vr and not set(vr) & set(vi)
    assert territori.scegli(CFG, "tutti") == vr + vi
    assert "Vicenza" not in territori.scegli(CFG, "hinterland")
    assert territori.citta_di(CFG)["creazzo"] == "Vicenza" and territori.citta_di(CFG)["sona"] == "Verona"
    assert territori.provincia_di(CFG, "Creazzo") == "VI" and territori.provincia_di(CFG, "Sona") == "VR"


def test_indirizzi_dei_siti():
    c = territori.variante(CFG, "Torri di Quartesolo")
    assert "/vicenza/torri-di-quartesolo/" in subito.search_url(c)
    assert tecnocasa.search_url(c).endswith("/veneto/vicenza/torri-di-quartesolo.html")
    assert tecnocasa.search_url(territori.variante(CFG, "Sona")).endswith("/veneto/verona/sona.html")
    assert c["territorio"]["idealista_slug"] == "torri-di-quartesolo-vicenza"


def test_aste_un_tribunale_per_citta():
    gruppi = pipeline._per_tribunale(CFG, ["Verona", "Sona", "Vicenza", "Creazzo"])
    from scout.scrapers import pvp
    assert [(pvp.tribunale(c), n) for c, n in gruppi] == [
        ("Tribunale di VERONA", ["Verona", "Sona"]), ("Tribunale di VICENZA", ["Vicenza", "Creazzo"])]
    assert [n for _, n in pipeline._per_tribunale(CFG, ["Creazzo"])] == [["Creazzo"]]


def test_province_delle_reti():
    class R:
        def __init__(self, t):
            self.text = t

    class C:
        url = []

        def get(self, u):
            self.url.append(u)
            return R("vuota" if "page=2" in u else "piena")

    def elenco(html, cfg):
        return ([Listing("iad", str(len(C.url)))], 1) if html == "piena" else ([], 0)
    res, ok = agenzie._per_provincia(CFG, C(), "x", ["verona", "vicenza"],
                                     lambda p, n: f"{p}?page={n}", elenco)
    assert len(res) == 2 and ok and C.url[-1] == "vicenza?page=2"
    assert agenzie.comune_del_luogo("Montecchio Maggiore", CFG) is None
    assert agenzie.comune_del_luogo("Vicenza", CFG, esatto=True) == "Vicenza"
    assert agenzie.comune_del_luogo("Quinto Vicentino", CFG) == "Quinto Vicentino"


@pytest.mark.parametrize("testo,atteso", [
    ("Trilocale via Vicenza 12, Verona", "Verona"), ("Bilocale corso Verona, Vicenza", "Vicenza"),
    ("Appartamento a Creazzo, provincia di Vicenza", "Creazzo"), ("Attico in centro, Vicenza", "Vicenza")])
def test_comune_nelle_email(testo, atteso):
    assert _comune(testo, territori.tutti_i_comuni(CFG)) == atteso


def test_zona_citata_solo_della_stessa_citta():
    zone = MicrozoneSet([Microzona("S Michele Extra", box(11.03, 45.43, 11.06, 45.45), {"comune": "Verona"}),
                         Microzona("Sona 1", box(10.8, 45.43, 10.85, 45.45), {"comune": "Sona"}),
                         Microzona("Vicenza 1", box(11.53, 45.54, 11.56, 45.56), {"comune": "Vicenza"}),
                         Microzona("Creazzo", box(11.46, 45.52, 11.50, 45.55), {"comune": "Creazzo"})])
    def L(i, zona, testo):
        return Listing("subito", i, titolo="Trilocale", descrizione=testo, microzona=zona, lat=45.55, lon=11.54)
    ls = [L("1", "Vicenza 1", "Luminoso, zona San Michele."),            # San Michele di Vicenza, non di Verona
          L("2", "Creazzo", "Bella casa a Vicenza ovest, zona Creazzo."),
          L("3", "Vicenza 1", "Appartamento a Creazzo, centro paese."),  # davvero fuori posto
          L("4", "Sona 1", "Appartamento a San Michele Extra.")]         # Verona resta come prima
    assert set(controllo_zona.controlla(ls, zone, CFG)) == {"subito:3", "subito:4"}


def test_campagna_di_vicenza_separata():
    def r(uid, comune, zona, ppm):
        return dict(uid=uid, comune=comune, microzona=zona, mq=80, prezzo=ppm * 80, prezzo_mq=ppm, piano="1", ascensore=None,
                    stato=None, attivo=1, contesto="campagna", abitato=zona, first_seen="2026-12-01", removed_at=None,
                    prezzo_iniziale=ppm * 80, last_seen="2026-12-29", flags=[], n_prezzi=1, pmin=1, pmax=1)
    df = pd.DataFrame([r(f"v{i}", "Sona", "Sona campagna", 1000) for i in range(4)]
                      + [r(f"c{i}", "Creazzo", "Creazzo campagna", 2000) for i in range(4)]
                      + [r("x", "Longare", "Longare campagna", 1000), r("y", "Lavagno", "Lavagno campagna", 1000)])
    out, _ = analizza(df, CFG)
    out = out.set_index("uid")
    assert out.at["x", "riferimento_mq"] > 1800 and "a Vicenza" in out.at["x", "base_confronto"]
    assert out.at["y", "riferimento_mq"] == 1000
    assert "mercato" not in out.columns


# ------------------------------------------------------------------ negozi e uffici
def _subito(tipo):
    return {"urn": "id:ad:1:list:2", "subject": "Immobile di 90 m²", "category": {"friendlyName": "uffici-locali-commerciali"},
            "features": {"/office_type": {"values": [{"key": "1", "value": tipo}]}}}


def test_subito_tipo_di_locale():
    assert [subito.parse_item(_subito(t)).tipologia for t in ("Negozio", "Ufficio", "Altro")] == [
        "Negozio", "Ufficio", "Locale commerciale"]
    cat = subito.categorie_ricerca(territori.variante(CFG, "Creazzo"))
    assert [c for c, _ in cat] == ["appartamenti", "uffici-locali-commerciali"]


@pytest.mark.parametrize("titolo,testo,atteso", [
    ("Pizzeria d'asporto - 14 anni di gestione", "", True),
    ("28R - AziendaSi - bar ZONA ROSSA", "", True),
    ("Bar bistrot ben avviato", "Vendita di attività e muri", False),
    ("Negozio in centro", "Cedesi attività di abbigliamento per pensionamento", True),
    ("33R - bar con cucina", "Locazione muri € 950 al mese", True),
    ("Ferramenta", "Vendesi attività con un contratto d'affitto delle mura duraturo", True),
    ("Negozio in centro", "Ideale per qualsiasi attività, doppia vetrina", False),
    ("Negozio ex bar", "Libero subito", False),
    ("Locale commerciale uso ristorante", "Vendesi immobile", False),
])
def test_cessioni_di_attivita(titolo, testo, atteso):
    l = Listing("subito", "1", titolo=titolo, descrizione=testo, tipologia="Negozio", prezzo=90000, mq=80)
    assert solo_attivita(l) is atteso
    assert (valida(l, CFG)[1] == "solo attività, senza immobile") is atteso


@pytest.mark.parametrize("testo,atteso", [
    ("Negozio al piano terra con interrato", "T"), ("Ampie vetrine fronte strada", "T"),
    ("Ufficio al secondo piano", "2"), ("ufficio posto al piano primo", "1"), ("Ufficio luminoso", None)])
def test_piano_dal_testo(testo, atteso):
    assert piano_dal_testo(Listing("x", "1", descrizione=testo)) == atteso


def test_zona_industriale_dalla_mappa(tmp_path):
    cfg = copy.deepcopy(CFG)
    cfg["_root"] = str(tmp_path)
    (tmp_path / "data/zone/osm").mkdir(parents=True)
    (tmp_path / "data/zone/osm/vicenza.geojson").write_text(json.dumps({"produttivo": [mapping(box(11.50, 45.53, 11.52, 45.54))]}))
    aree = AreeProduttive(cfg)
    def L(lon, precise=True):
        return Listing("subito", str(lon), prezzo=90000, mq=80, tipologia="Negozio", lat=45.535, lon=lon, coord_precise=precise)
    assert [any("dalla mappa" in c for c in indizi(l, cfg, aree)[1]) for l in (L(11.51), L(11.55), L(11.51, False))] == [
        True, False, False]
    out = analizza_commerciali([(L(11.51), {})], pd.DataFrame(), cfg)
    assert any(x.startswith("− zona industriale") for x in out.iloc[0]["indizi_conversione"])


def test_microzone_vere_di_vicenza():
    """Le microzone salvate: quartieri riconoscibili, niente nomi doppi con Verona, punti noti al posto giusto."""
    zone = pipeline.carica_zone(CFG)
    nomi = [z.nome for z in zone.zone]
    assert len(nomi) == len(set(nomi))
    comuni = {z.props["comune"] for z in zone.zone if z.props["citta"] == "Vicenza"}
    assert comuni == set(territori.scegli(CFG, "vicenza e hinterland"))
    assert zone.assign(45.5470, 11.5464, 0).startswith("Vicenza Centro storico")      # Piazza dei Signori
    assert zone.assign(45.5625, 11.5432, 0).startswith("Vicenza San Bortolo")
    luoghi = controllo_zona.luoghi(zone, CFG)
    s_lucia = [l for l in luoghi if l.nome == "Santa Lucia"]
    assert {l.citta for l in s_lucia} == {"Verona", "Vicenza"}


def test_coordinate_con_tre_decimali_non_diventano_migliaia():
    from scout.normalize import coord
    assert coord("45.535") == 45.535 and coord("11,507") == 11.507 and coord(45.4) == 45.4
    assert coord("0") is None and coord("") is None and coord(None) is None and coord("45535") is None


def test_schede_si_fermano_quando_il_tempo_e_finito(tmp_path, monkeypatch):
    import time
    from scout import pipeline
    from scout.storage import Storage
    from scout.models import Listing
    st = Storage(str(tmp_path / "a.sqlite"))
    res = [Listing(source="tecnocasa", source_id=str(i), url=f"u{i}", titolo="t", prezzo=1e5, mq=80) for i in range(3)]
    aperte = []
    cfg = {"scraping": {"minuti_max_schede": 120}}
    monkeypatch.setattr(pipeline, "_INIZIO_RACCOLTA", time.monotonic() - 121 * 60)
    pipeline._schede_nuove(cfg, st, None, res, "tecnocasa", lambda c, l: aperte.append(l.uid), 1000)
    assert aperte == []
    monkeypatch.setattr(pipeline, "_INIZIO_RACCOLTA", time.monotonic() - 60)
    pipeline._schede_nuove(cfg, st, None, res, "tecnocasa", lambda c, l: aperte.append(l.uid), 1000)
    assert len(aperte) == 3

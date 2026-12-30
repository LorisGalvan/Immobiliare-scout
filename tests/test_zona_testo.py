"""Zona ricavata dal testo per gli annunci senza posizione (scout/zona_testo.py)."""
import pytest

from scout import zona_testo as Z
from scout.config import load_config
from scout.models import Listing
from scout.pipeline import carica_zone


@pytest.fixture(scope="module")
def cfg():
    return load_config()


@pytest.fixture(scope="module")
def zone(cfg):
    return carica_zone(cfg)


@pytest.mark.parametrize("comune,titolo,descrizione,attesa", [
    ("Vicenza", "Bicamere", "SANTA BERTILLA: luminoso appartamento", "Vicenza Santa Bertilla"),
    ("Vicenza", "Tricamere zona S. Bortolo", "", "Vicenza San Bortolo"),
    ("Vicenza", "Attico in centro storico", "", "Vicenza Centro storico"),
    ("Vicenza", "Bicamere", "Appartamento a 5 minuti da San Bortolo", None),       # vicinanza
    ("Vicenza", "Bicamere", "In via San Bortolo proponiamo", None),                # nome di una via
    ("Vicenza", "Bicamere", "San Lazzaro. Oppure a Laghetto.", None),             # due quartieri
    ("Vicenza", "Casa a Laghetto", "Altra soluzione a San Lazzaro", "Vicenza Laghetto"),   # il titolo conta di più
    ("Vicenza", "Rifinitura stadio finale", "", None),                             # parola comune
    ("Vicenza", "Elegante attico - Borgo Casale", "", None),                       # non è Casale
    ("Vicenza", "Bicamere", "ADIACENZE CENTRO STORICO: con giardino", None),
    ("Vicenza", "Casa a Cavazzale", "", None),                                      # frazione di un altro comune
    ("Monticello Conte Otto", "Villetta a schiera", "CAVAZZALE - in zona residenziale", "Cavazzale"),
    ("Dueville", "Casa a Dueville", "Dueville: vicino alla piazza", None),          # il comune non dice dove
])
def test_quartiere(cfg, zone, comune, titolo, descrizione, attesa):
    l = Listing(source="retecasa", source_id="1", titolo=titolo, descrizione=descrizione, comune=comune)
    Z.assegna([l], zone, cfg)
    assert (l.microzona or "").startswith(attesa) if attesa else l.microzona is None
    assert bool(l.flags) == bool(attesa)


def test_zona_gia_nota_non_si_tocca(cfg, zone):
    l = Listing(source="x", source_id="1", titolo="Casa a Laghetto", comune="Vicenza", microzona="Vicenza Anconetta 1")
    assert Z.assegna([l], zone, cfg) == 0 and l.microzona == "Vicenza Anconetta 1"


@pytest.mark.parametrize("titolo,descrizione,via", [
    ("Bicamere", "VICENZA-INTERNO V.LE DELLA PACE: Appartamento ristrutturato", "viale DELLA PACE"),
    ("Casa in via Riello 12", "", "via Riello 12"),
    ("Casa", "A due passi da viale Trieste, casa singola", None),
    ("Casa", "luminosa e comoda", None),
])
def test_via_scritta(titolo, descrizione, via):
    assert Z.via_scritta(titolo, descrizione) == via


def test_vie_dal_testo_solo_nel_comune_giusto(cfg, zone, tmp_path):
    from scout.storage import Storage
    st = Storage(tmp_path / "a.sqlite")
    base = dict(source="retecasa", url="u", prezzo=1e5, mq=90, comune="Vicenza")
    st.upsert([Listing(source_id="1", titolo="Casa in via Giusta 3", **base),
               Listing(source_id="2", titolo="Casa in via Sbagliata 3", **base)])
    dentro = zone.get("Vicenza San Bortolo 1").geom.representative_point()
    fuori = zone.get("Cavazzale 1").geom.representative_point()

    class Geo:
        def geocode(self, via, comune, prov):
            p = dentro if "Giusta" in via else fuori
            return p.y, p.x
    assert Z.vie_dal_testo(st, zone, cfg, Geo(), {"retecasa"}) == 1
    r = {x["source_id"]: x for x in st.conn.execute("SELECT * FROM annunci")}
    assert r["1"]["microzona"] == "Vicenza San Bortolo 1" and r["1"]["lat"] and r["2"]["lat"] is None


def test_vie_dal_testo_con_il_geocoder_vero(cfg, zone, tmp_path, monkeypatch):
    """Archivio e geocoder scrivono nello stesso file: due vie trovate di fila non devono bloccarsi."""
    from scout.geo import geocode as G
    from scout.storage import Storage
    st = Storage(tmp_path / "a.sqlite")
    base = dict(source="retecasa", url="u", prezzo=1e5, mq=90, comune="Vicenza")
    st.upsert([Listing(source_id=str(i), titolo=f"Casa in via Giusta {i}", **base) for i in (1, 2, 3)])
    st.commit()
    p = zone.get("Vicenza San Bortolo 1").geom.representative_point()

    class Risposta:
        def raise_for_status(self):
            pass

        def json(self):
            return [{"addresstype": "road", "lat": p.y, "lon": p.x}]
    monkeypatch.setattr(G.requests, "get", lambda *a, **k: Risposta())
    geo = G.Geocoder(st.path, "prova", pausa_s=0)
    assert Z.vie_dal_testo(st, zone, cfg, geo, {"retecasa"}) == 3


def test_errore_nelle_vie_non_ferma_il_sito(cfg, monkeypatch, tmp_path):
    from scout import pipeline as P
    from scout.storage import Storage

    class Dopo(Exception):
        pass

    def rotto(*a, **k):
        raise RuntimeError("database is locked")

    def arrivato(*a, **k):
        raise Dopo
    monkeypatch.setattr(P, "riassegna_zone", lambda *a: 0)
    monkeypatch.setattr(P.zona_testo, "vie_dal_testo", rotto)
    monkeypatch.setattr("scout.foto_venduto.controlla", lambda *a: None)
    monkeypatch.setattr(P, "prepara", arrivato)
    with pytest.raises(Dopo):
        P.analizza_e_esporta(cfg, Storage(tmp_path / "a.sqlite"), None)

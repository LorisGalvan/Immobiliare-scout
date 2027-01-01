import pandas as pd
import pytest

from scout.analysis import analizza
from scout.controllo_zona import FLAG, citazioni, controlla, luoghi, segnalato
from scout.geo.microzones import Microzona, MicrozoneSet
from scout.models import Listing
from shapely.geometry import box


def _zona(nome, lon, lat, comune="Verona", lato=0.01):
    return Microzona(nome, box(lon, lat, lon + lato, lat + lato), {"comune": comune})


ZONE = MicrozoneSet([
    _zona("Centro storico m1", 10.99, 45.43),
    _zona("17 Città antica m1", 11.00, 45.43),
    _zona("44 S Michele Extra", 11.04, 45.43),
    _zona("40 Borgo Venezia m1", 11.02, 45.44),
    _zona("Sona m1", 10.83, 45.43, comune="Sona"),
])
CFG = {"territorio": {"comune": "Verona"},
       "controllo_zona": {"frazioni": {"Sona": ["Lugagnano"]},
                          "luoghi": [{"nome": "Borgo Roma", "lat": 45.405, "lon": 10.995, "raggio_m": 1500}]}}
CENTRO = (45.435, 10.995)          # dentro "Centro storico m1"


def L(sid, descrizione="", titolo="", lat=CENTRO[0], lon=CENTRO[1], zona="Centro storico m1", **kw):
    kw.setdefault("prezzo", 200000)
    kw.setdefault("mq", 80)
    return Listing(source="wikicasa", source_id=sid, titolo=titolo, descrizione=descrizione, lat=lat, lon=lon,
                   microzona=zona, agenzia=kw.pop("agenzia", "Agenzia Uno"), **kw)


def test_annuncio_a_san_michele_messo_in_centro():
    """Il caso di Loris: la descrizione dice San Michele Extra, il punto è in Centro storico."""
    l = L("31363581", "Proponiamo in vendita a San Michele Extra, in zona servita, trilocale al primo piano.")
    trovati = controlla([l], ZONE, CFG)
    assert "San Michele Extra" in trovati[l.uid] and "Centro storico m1" in trovati[l.uid]
    assert segnalato(l.flags)


def test_luogo_giusto_non_segnalato():
    l = L("1", "Appartamento in zona San Michele Extra", lat=45.435, lon=11.045, zona="44 S Michele Extra")
    assert controlla([l], ZONE, CFG) == {}


def test_vicinanze_e_nomi_di_vie_non_contano():
    for testo in ["A pochi minuti da San Michele Extra, bilocale luminoso.",
                  "Comodo a Borgo Venezia e ai servizi.",
                  "Appartamento in Via San Michele 12.",
                  "A due passi dalla basilica di San Zeno.",
                  "Vicino all'ospedale di Borgo Roma."]:
        assert controlla([L("x", testo)], ZONE, CFG) == {}, testo


def test_se_un_luogo_citato_e_vicino_va_bene():
    l = L("2", "Nel centro storico, a metà strada. Ottimo anche per chi lavora a Borgo Venezia o San Michele Extra.")
    l2 = L("3", "Situato nella Città antica. Proposto anche a San Michele Extra")
    assert controlla([l, l2], ZONE, CFG) == {}


def test_frazione_e_comune_dell_hinterland():
    assert controlla([L("4", "Bilocale a Lugagnano con giardino.")], ZONE, CFG)
    assert controlla([L("5", titolo="Trilocale in vendita a Sona")], ZONE, CFG)
    assert controlla([L("6", "A 10 km da Sona.")], ZONE, CFG) == {}


def test_quartiere_da_config_con_raggio():
    assert controlla([L("7", "Quartiere Borgo Roma, appartamento da ristrutturare.")], ZONE, CFG)
    vicino = L("8", "Quartiere Borgo Roma, appartamento.", lat=45.407, lon=10.996, zona=None)
    assert controlla([vicino], ZONE, CFG) == {}          # senza zona: niente da controllare


def test_riconosce_le_abbreviazioni():
    sanmi = [p for p in luoghi(ZONE, CFG) if p.nome == "San Michele Extra"][0]
    assert citazioni("Trilocale a S. Michele Extra", sanmi) == 1
    assert citazioni("zona S.Michele", sanmi) == 1


def test_punto_generico_di_tanti_inserzionisti():
    ls = [L(f"g{i}", lat=45.4351, lon=10.9951, agenzia=f"Agenzia {'ABCDEFG'[i % 4]}", indirizzo="Verona",
            prezzo=100000 + i * 30000, mq=50 + i * 12) for i in range(7)]
    trovati = controlla(ls, ZONE, CFG)
    assert set(trovati) == {l.uid for l in ls}
    assert all("posizione generica" in m for m in trovati.values())


def test_condominio_con_civico_non_e_un_punto_generico():
    ls = [L(f"c{i}", lat=45.4351, lon=10.9951, agenzia=f"Agenzia {'ABCDEFG'[i % 4]}", indirizzo="Via Roma 5",
            prezzo=100000 + i * 30000, mq=50 + i * 12) for i in range(7)]
    assert controlla(ls, ZONE, CFG) == {}


def test_correzione_a_mano_e_ignora():
    l = L("31363581", "Proponiamo in vendita a San Michele Extra un trilocale.")
    l.flags = [f"{FLAG}: vecchio"]
    cfg = {**CFG, "controllo_zona": {**CFG["controllo_zona"],
                                     "correzioni": {"wikicasa:31363581": "44 S Michele Extra"}}}
    assert controlla([l], ZONE, cfg) == {}
    assert l.microzona == "44 S Michele Extra" and not segnalato(l.flags)
    l2 = L("9", "Proponiamo in vendita a San Michele Extra un trilocale.")
    cfg2 = {**CFG, "controllo_zona": {**CFG["controllo_zona"], "ignora": ["wikicasa:9"]}}
    assert controlla([l2], ZONE, cfg2) == {}


def test_spento():
    l = L("1", "Proponiamo in vendita a San Michele Extra un trilocale.")
    assert controlla([l], ZONE, {"controllo_zona": {"attivo": False}}) == {}


def test_fuori_dalle_mediane():
    righe = []
    for i in range(5):
        righe.append({"uid": f"a{i}", "microzona": "Z", "mq": 60, "prezzo": 120000, "piano": "2", "stato": "buono",
                      "attivo": 1, "first_seen": "2026-11-01", "removed_at": None, "prezzo_iniziale": 120000,
                      "indirizzo_agenzia": False, "zona_dubbia": False})
    righe.append({**righe[0], "uid": "dubbio", "prezzo": 60000, "zona_dubbia": True})
    df, med = analizza(pd.DataFrame(righe), {"analisi": {"min_campione": 3}})
    assert med.loc[med["microzona"] == "Z", "n"].iloc[0] == 5
    d = df[df["uid"] == "dubbio"].iloc[0]
    assert pd.isna(d["scostamento_pct"]) and not d["occasione"]
    assert "zona da verificare" in d["base_confronto"]


def test_centro_storico_generico_nell_hinterland():
    l = L("10", "In pieno centro storico, appartamento.", lat=45.435, lon=10.835, zona="Sona m1")
    assert controlla([l], ZONE, CFG) == {}
    lontano = L("11", "In pieno centro storico, appartamento.", lat=45.435, lon=11.045, zona="44 S Michele Extra")
    assert controlla([lontano], ZONE, CFG)


def test_con_civico_la_posizione_e_affidabile():
    """Immobiliare scrive nel titolo la sua zona larga ("Chievo" anche per via Gardesane 148)."""
    l = L("12", titolo="Trilocale via Gardesane 148, Chievo, Verona", indirizzo="Via Gardesane")
    l2 = L("13", "Nel cuore di San Michele Extra, terra-cielo.", indirizzo="Via Unità d'Italia 120")
    assert controlla([l, l2], ZONE, CFG) == {}


def test_zona_scritta_dal_portale_non_conta():
    l = Listing(source="idealista", source_id="1", indirizzo="Appartamento a Borgo Roma, Verona",
                descrizione="Corte di pregio a 5 km dal centro.", lat=CENTRO[0], lon=CENTRO[1],
                microzona="Centro storico m1", agenzia="X", prezzo=1, mq=1)
    assert controlla([l], ZONE, CFG) == {}
    l.descrizione = "Nel cuore di San Michele Extra, bilocale."
    assert controlla([l], ZONE, CFG)


@pytest.mark.parametrize("testo, comune", [
    ("Mozzecane: in zona residenziale proponiamo villa con giardino.", "Mozzecane"),
    ("La villa si trova nel centro di Mozzecane, vicino alle scuole.", "Mozzecane"),
    ("Nel comune di Garda, trilocale vista lago.", "Garda"),
    ("Villette indipendenti a Campagnola di Zevio, in classe A4.", "Zevio"),
    ("Dalla terrazza lo sguardo spazia sul Castello di Illasi e sui vigneti. Casa nella splendida Val d'Illasi.", None),
    ("Bagno in marmo rosa di Asiago.", None),
    ("L'agenzia opera sui comuni di Vicenza, Trissino, Brogliano, Arzignano, Sovizzo.", None),
    ("Opera sui comuni di Creazzo, Altavilla V. na, Costabissara, Brendola, Montebello Vicentino, Sarego.", None),
    ("A cinque minuti da Mozzecane, villa a schiera.", None),
    ("Comoda la strada per Mozzecane.", None),
    ("Appartamento in via Mozzecane 3.", None),
    ("Agenzia di Mozzecane - tel 045 000000", None),
    ("Trilocale a 15 minuti dal Lago di Garda. Terrazzo abitabile.", None),
])
def test_comune_che_non_seguiamo(testo, comune):
    """Il caso di Loris: villa a Mozzecane pubblicata sotto Villafranca."""
    l = L("9", testo)
    trovati = controlla([l], ZONE, CFG)
    assert (comune in trovati[l.uid] and segnalato(l.flags)) if comune else trovati == {}


def test_comune_fuori_detto_solo_dal_doppione_e_con_civico():
    l = L("10", "Villa con giardino.", titolo="Villa in via Salvo D'Acquisto 4",
          doppioni=["casa: https://casa.it/1 (Agenzia, 790.000€)"])
    assert "Mozzecane" in controlla([l], ZONE, CFG, {"https://casa.it/1": "Villa a Mozzecane con giardino"})[l.uid]

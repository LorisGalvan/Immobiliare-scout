"""Negozi e uffici da trasformare in casa: riconosciuti, tenuti fuori dalle mediane, confrontati con le case."""
import json
import random

import pytest

from scout.cleaning import valida
from scout.commerciali import indizi, tipo_commerciale
from scout.config import load_config
from scout.geo.microzones import MicrozoneSet
from scout.models import Listing
from scout.pipeline import analizza_e_esporta, ingest
from scout.storage import Storage
from scout.supabase_sync import costruisci_payload

from test_e2e import _annunci, _cfg, _punto_in

CFG = load_config()


def L(sid="1", prezzo=90000, mq=80, **kw):
    return Listing(source="casa", source_id=sid, prezzo=prezzo, mq=mq, lat=45.44, lon=10.98, **kw)


@pytest.mark.parametrize("tipologia,titolo,atteso", [
    ("Negozio", "", "negozio"),
    ("Locale commerciale", "", "locale commerciale"),
    ("Uffici e Locali commerciali", "", "ufficio"),
    ("Ufficio", "", "ufficio"),
    ("Laboratorio", "", "laboratorio"),
    ("Magazzino", "", "magazzino"),
    ("Asta giudiziaria - Negozio", "", "negozio"),
    ("premise", "", "locale commerciale"),        # Idealista
    ("Direzionale", "Uffici Longare", "ufficio"),    # Retecasa
    ("business-asset", "Attività locale in Vicenza", "locale commerciale"),   # iad
    ("Capannone", "", None),
    ("Box", "", None),
    ("Appartamento", "Appartamento sopra negozio", None),
    ("Bilocale", "", None),
    (None, "Negozio in vendita in via Mazzini", "negozio"),
    (None, "Vendesi ufficio 90 mq", "ufficio"),
    (None, "Trilocale con negozio sotto casa", None),
    (None, "Appartamento ex ufficio", None),
])
def test_tipo_commerciale(tipologia, titolo, atteso):
    assert tipo_commerciale(L(tipologia=tipologia, titolo=titolo), CFG) == atteso


def test_spento_come_prima():
    cfg = {**CFG, "commerciali": {"attivo": False}}
    ok, motivo = valida(L(tipologia="Negozio"), cfg)
    assert not ok and motivo.startswith("tipologia")


def test_valida_commerciale():
    assert valida(L(tipologia="Negozio"), CFG) == (False, "commerciale: negozio")
    assert valida(L(tipologia="Capannone"), CFG)[1].startswith("tipologia")
    assert valida(L(tipologia="Ufficio", mq=None), CFG) == (False, "mq mancanti")
    l = L(tipologia="Ufficio", mq=None, descrizione="Ufficio di 95 mq al primo piano")
    assert valida(l, CFG) == (False, "commerciale: ufficio") and l.mq == 95
    l = L(tipologia="Asta giudiziaria - Negozio", descrizione="R.G.E. 12/2025, prezzo base € 50.000. Asta il 10/02/2027")
    assert valida(l, CFG)[1] == "commerciale: negozio" and "all'asta" in l.flags


def test_indizi():
    pro, contro = indizi(L(descrizione="Ex negozio con bagno, altezza 3,10 m, possibilità di cambio di destinazione "
                                       "d'uso in abitativo. Attualmente affittato.", piano="T"), CFG)
    assert "cambio d'uso citato nell'annuncio" in pro and "bagno già presente" in pro
    assert "altezza adatta (≥ 2,70 m)" in pro
    assert "affittato: va liberato" in contro and any("piano terra" in c for c in contro)
    _, contro = indizi(L(mq=22, descrizione="Negozio in centro commerciale, seminterrato"), CFG)
    assert {"dentro un centro commerciale", "seminterrato o interrato"} <= set(contro)
    assert any("troppo piccolo" in c for c in contro)


def test_fuori_dalle_mediane_e_confrontati_con_le_case(tmp_path):
    cfg = _cfg(tmp_path)
    zone = MicrozoneSet.load(cfg["microzone"]["file"])
    st = Storage(cfg["database"])
    rnd = random.Random(7)
    case = _annunci(zone, rnd)
    z0 = zone.zone[0].nome
    for i, c in enumerate(case[:13]):          # prima microzona: metà delle case ristrutturate
        c.stato = "ottimo" if i % 2 else "buono"
    lat, lon = _punto_in(zone.zone[0], rnd)
    negozio = Listing(source="casa", source_id="NEG1", url="https://example/neg", prezzo=40000, mq=80,
                      lat=lat, lon=lon, tipologia="Negozio", piano="T", titolo="Negozio",
                      descrizione="Negozio con bagno, altezza 3 m, trasformabile in abitazione.")
    ingest(cfg, st, case, zone, "immobiliare", True)
    ingest(cfg, st, [negozio], zone, "casa", True)
    r = analizza_e_esporta(cfg, st, zone, alert=False)
    assert "casa:NEG1" not in set(r["df"]["uid"])          # niente mediane, niente occasioni
    comm = r["commerciali"]
    assert len(comm) == 1
    c = comm.iloc[0]
    assert c["microzona"] == z0 and c["categoria"] == "negozio"
    assert "nuove/ottime" in c["base_confronto"]
    ottime = r["df"][(r["df"]["microzona"] == z0) & (r["df"]["stato"] == "ottimo")]
    assert c["riferimento_mq"] > 0 and abs(c["riferimento_mq"] - ottime["prezzo_mq"].median()) < 1e-6 or \
        "fascia" in c["base_confronto"]
    assert c["scostamento_pct"] < 0 and c["costo_conversione"] > 80 * 650
    assert c["valore_mercato"] == pytest.approx(c["riferimento_mq"] * 80)
    assert "+ cambio d'uso citato nell'annuncio" in c["indizi_conversione"]

    p = costruisci_payload(cfg, st, r, zone, "run1")
    json.dumps(p, allow_nan=False)
    a = next(x for x in p["annunci"] if x["uid"] == "casa:NEG1")
    assert a["tipo_vendita"] == "commerciale" and a["occasione"] is False and a["categoria"] == "negozio"
    assert isinstance(a["indizi_conversione"], list) and a["margine_stimato"] is not None
    assert sum(x["tipo_vendita"] == "commerciale" for x in p["annunci"]) == 1


def _con_portali(cfg, si=True):
    return {**cfg, "commerciali": {**cfg["commerciali"], "cerca_sui_portali": si}}


def test_ricerche_sui_portali_solo_se_accese(monkeypatch):
    from scout.scrapers import apify_portali, apify_subito
    assert CFG["commerciali"]["cerca_sui_portali"] is True        # accese da Loris (8/12/2026)
    assert not any("locali-commerciali" in u for u in apify_subito.url_ricerca(_con_portali(CFG, False)))
    assert any("uffici-locali-commerciali" in u for u in apify_subito.url_ricerca(_con_portali(CFG)))

    tipi = []
    monkeypatch.setattr(apify_portali, "token", lambda cfg: "t")
    monkeypatch.setattr(apify_portali, "esegui_actor", lambda tok, att, inp, *a, **k: tipi.append(inp["propertyType"]) or [])
    apify_portali.scrape(_con_portali(CFG, False), "idealista")
    assert tipi == ["homes"]
    tipi.clear()
    apify_portali.scrape(_con_portali(CFG), "idealista")
    assert tipi == ["homes", "premises", "offices"]


def test_negozio_idealista_riconosciuto():
    from scout.scrapers.apify_portali import a_listing
    l = a_listing({"propertyCode": "9", "price": 120000, "size": 90, "propertyType": "premises"}, "idealista")
    assert tipo_commerciale(l, CFG) == "locale commerciale"
    l = a_listing({"propertyCode": "8", "price": 120000, "size": 90, "propertyType": "office"}, "idealista")
    assert tipo_commerciale(l, CFG) == "ufficio"


def test_stima_costo_con_negozi(tmp_path):
    from scout.stima_costo import stima, testo
    from test_stima_costo import _archivio, _cfg as cfg_stima
    cfg = cfg_stima(tmp_path)
    st = _archivio(tmp_path)
    prima = {v.portale: v for v in stima(cfg, st, ["idealista_apify", "subito_apify"], ["Villafranca di Verona"])}
    cfg["commerciali"] = {**CFG["commerciali"], "cerca_sui_portali": True}
    dopo = {v.portale: v for v in stima(cfg, st, ["idealista_apify", "subito_apify"], ["Villafranca di Verona"])}
    assert dopo["idealista"].annunci > prima["idealista"].annunci and dopo["idealista"].commerciali
    assert dopo["idealista"].massimo == prima["idealista"].massimo * 3
    assert "negozi e uffici" in testo(list(dopo.values()))


@pytest.mark.parametrize("tipologia,titolo,motivo", [
    # visti tra le case il 1/1/2027: la tipologia manca o è sbagliata, il titolo no
    (None, "Capannone in Via Pitagora s.n.c, San Martino Buon Albergo", "tipologia capannone (dal titolo)"),
    ("Casa indipendente", "Capannone in Via Villa, Villafranca di Verona", "tipologia capannone (dal titolo)"),
    (None, "Locale in Via Cavour, 23, Villafranca di Verona", "commerciale: locale commerciale"),
    (None, "Negozio in Via Roma, Villafranca di Verona", "commerciale: negozio"),
    (None, "Bar / Tabacchi", "solo attività, senza immobile"),
    (None, "Ristorante mura e licenze avviamento", "commerciale: locale commerciale"),
    # case: restano
    (None, "Casa con capannone in Via Roma", None),
    (None, "Ristorante con appartamento in vendita", None),
    (None, "Locale caldaia, box e trilocale", None),
    ("Trilocale", "Trilocale in Via del Capannone, Verona", None),
    (None, "Villa in Via Locale, Verona", None),
])
def test_il_titolo_dice_che_non_e_una_casa(tipologia, titolo, motivo):
    assert valida(L(tipologia=tipologia, titolo=titolo), CFG) == (motivo is None, motivo)


def test_idealista_scrive_il_genere_nell_indirizzo():
    l = Listing(source="idealista", source_id="1", prezzo=90000, mq=300, titolo="Ottima posizione", tipologia=None,
                indirizzo="Capannone in Via Pitagora s.n.c, San Martino Buon Albergo")
    assert valida(l, CFG) == (False, "tipologia capannone (dal titolo)")
    l.tipologia = "premise"
    assert valida(l, CFG)[1] == "tipologia capannone (dal titolo)"
    l.indirizzo = "Locale in Via Cavour, 23, Castel d'Azzano"
    assert valida(l, CFG) == (False, "commerciale: locale commerciale")
    l.tipologia = None
    l.indirizzo = "Villa in Via Roma, Verona"
    assert valida(l, CFG)[0]

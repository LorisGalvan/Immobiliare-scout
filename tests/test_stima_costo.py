"""Stima del costo dei giri Apify su comuni scelti (prima di spendere)."""
import pytest

from scout import territori
from scout.cli import TUTTI_APIFY, main
from scout.models import Listing
from scout import stima_costo
from scout.stima_costo import stima, totale
from scout.storage import Storage
from test_hinterland import cfg_base


def _cfg(tmp_path):
    cfg = cfg_base(tmp_path)
    cfg["hinterland"]["max_annunci"] = 600
    cfg["hinterland"]["max_aste"] = 100
    cfg["stima_costi"] = {"abitanti": {"Verona": 250000, "Villafranca di Verona": 25000,
                                       "San Giovanni Lupatoto": 25000}}
    return cfg


def _archivio(tmp_path, n_verona=2000, n_sgl=0):
    st = Storage(tmp_path / "s.sqlite")
    st.upsert([Listing("immobiliare", str(i), prezzo=1e5, mq=50) for i in range(n_verona)]
              + [Listing("immobiliare", f"s{i}", prezzo=1e5, mq=50, comune="San Giovanni Lupatoto")
                 for i in range(n_sgl)])
    return st


def test_stima_da_archivio_e_da_abitanti(tmp_path):
    cfg = _cfg(tmp_path)
    st = _archivio(tmp_path, n_sgl=150)
    voci = {(v.portale, v.comune): v for v in stima(cfg, st, ["immobiliare_apify"],
                                                       ["Villafranca di Verona", "San Giovanni Lupatoto"])}
    vf, sgl = voci[("immobiliare", "Villafranca di Verona")], voci[("immobiliare", "San Giovanni Lupatoto")]
    assert (vf.annunci, vf.base) == (200, "abitanti")           # 2000 annunci a Verona / 10
    assert (sgl.annunci, sgl.base) == (150, "archivio")          # già letto: si usano i suoi annunci
    assert vf.massimo == 700                                     # 600 annunci + 100 aste
    assert vf.usd == pytest.approx(0.5) and sgl.usd == pytest.approx(0.38)
    assert "Verona" not in {v.comune for v in voci.values()}


def test_stima_tetto_e_portali_non_usati(tmp_path):
    cfg = _cfg(tmp_path)
    cfg["stima_costi"]["abitanti"]["Villafranca di Verona"] = 1_000_000   # più di Verona: si ferma al tetto
    st = _archivio(tmp_path)
    voci = stima(cfg, st, TUTTI_APIFY.split(",") + ["pvp"], ["Villafranca di Verona"])
    portali = {v.portale for v in voci}
    assert portali == {"immobiliare", "idealista", "casa", "subito"}     # Wikicasa solo a Verona, PVP gratis
    assert all(v.annunci <= v.massimo for v in voci)
    assert next(v for v in voci if v.portale == "subito").massimo == 600
    tot, tot_max = totale(voci)
    assert 0 < tot <= tot_max
    assert "Costo stimato del giro" in stima_costo.testo(voci) and "| **Totale**" in stima_costo.testo(voci, markdown=True)


def test_scelta_comuni_scritti_a_mano(tmp_path):
    cfg = _cfg(tmp_path)
    assert territori.scegli(cfg, "Villafranca, San Giovanni Lupatoto") == ["Villafranca di Verona",
                                                                           "San Giovanni Lupatoto"]
    assert territori.variante(cfg, "Villafranca di Verona")["subito_apify"]["max_annunci"] == 600


def test_spesa_massima_ferma_il_giro_senza_spendere(tmp_path, monkeypatch):
    import scout.pipeline as pipeline
    chiamato = []
    monkeypatch.setattr(pipeline, "scrape_tutto", lambda *a, **k: chiamato.append(a))
    cfg_file = tmp_path / "c.yaml"
    cfg_file.write_text(
        "territorio: {nome: Verona, comune: Verona, provincia: VR}\n"
        "microzone: {file: data/zone/verona.geojson}\n"
        "database: data/s.sqlite\n"
        "hinterland: {comuni: [Villafranca di Verona], max_annunci: 600}\n"
        "stima_costi: {abitanti: {Verona: 250000, Villafranca di Verona: 25000}}\n", encoding="utf-8")
    (tmp_path / "data/zone").mkdir(parents=True)
    (tmp_path / "data/zone/verona.geojson").write_text('{"type":"FeatureCollection","features":[]}')
    (tmp_path / "data/zone/villafranca_di_verona.geojson").write_text('{"type":"FeatureCollection","features":[]}')
    with pytest.raises(SystemExit) as e:
        main(["-c", str(cfg_file), "scrape", "--siti", "immobiliare_apify", "--comuni", "villafranca",
              "--spesa-max", "0.01"])
    assert "NON lanciato" in str(e.value) and not chiamato
    main(["-c", str(cfg_file), "scrape", "--siti", "immobiliare_apify", "--comuni", "villafranca",
          "--spesa-max", "5"])
    assert chiamato and chiamato[0][4] == ["Villafranca di Verona"]

"""Trend vendite: immobili spariti da tutti i portali, senza falsi "venduti"."""
import json
import random

from scout.geo.microzones import MicrozoneSet
from scout.models import Listing
from scout.pipeline import analizza_e_esporta, ingest
from scout.storage import Storage
from scout.supabase_sync import costruisci_payload
from scout.vendite import calcola, controlli_fonti

from test_e2e import _annunci, _cfg


def _base(tmp_path):
    cfg = _cfg(tmp_path)
    zone = MicrozoneSet.load(cfg["microzone"]["file"])
    st = Storage(cfg["database"])
    ann = _annunci(zone, random.Random(7))
    return cfg, zone, st, ann


def test_sparito_in_giro_completo(tmp_path):
    cfg, zone, st, ann = _base(tmp_path)
    st.upsert(ann, giorno="2026-10-01")
    ann[3].prezzo -= 10000
    st.upsert(ann, giorno="2026-10-20")                    # ribasso
    venduto = ann.pop(3)
    st.upsert(ann, giorno="2026-11-10")
    assert st.segna_rimossi("immobiliare", {l.uid for l in ann}, giorno="2026-11-10") == [venduto.uid]
    df = calcola(st, cfg)
    assert list(df["uid"]) == [venduto.uid]
    r = df.iloc[0]
    assert r["removed_at"] == "2026-11-10" and r["last_seen"] == "2026-10-20"
    assert r["first_seen"] == "2026-10-01" and r["giorni_online"] == 19
    assert r["prezzo_finale"] == venduto.prezzo and r["prezzo_iniziale"] == venduto.prezzo + 10000
    assert r["ribasso_pct"] < 0 and r["n_ribassi"] == 1 and r["fonti"] == ["immobiliare"]


def test_giro_incompleto_non_toglie_nulla(tmp_path):
    cfg, zone, st, ann = _base(tmp_path)
    ingest(cfg, st, ann, zone, "immobiliare", True)
    ingest(cfg, st, ann[:5], zone, "immobiliare", False)   # fonte bloccata / limite raggiunto
    assert calcola(st, cfg).empty


def test_ancora_online_su_un_altro_portale(tmp_path):
    cfg, zone, st, ann = _base(tmp_path)
    aff = next(a for a in ann if a.source_id == "AFFARE")
    gemello = Listing(source="subito", source_id="S1", url="https://subito/S1", mq=aff.mq, prezzo=aff.prezzo + 1000,
                      lat=aff.lat + 0.0002, lon=aff.lon, piano="2", agenzia="AgX")
    st.upsert(ann + [gemello], giorno="2026-10-01")
    resto = [a for a in ann if a is not aff]
    st.upsert(resto, giorno="2026-11-01")
    st.segna_rimossi("immobiliare", {l.uid for l in resto}, giorno="2026-11-01")
    # sparito da Immobiliare ma ancora su Subito: non è venduto
    assert aff.uid not in set(calcola(st, cfg)["uid"])
    # poi sparisce anche da Subito: ora sì, una volta sola, con tutte e due le fonti
    st.segna_rimossi("subito", set(), giorno="2026-11-05")
    df = calcola(st, cfg)
    assert len(df) == 1 and df.iloc[0]["fonti"] == ["immobiliare", "subito"]
    assert df.iloc[0]["removed_at"] == "2026-11-05"


def test_giro_sospetto_non_toglie_nulla(tmp_path):
    cfg, zone, st, ann = _base(tmp_path)
    ingest(cfg, st, ann, zone, "immobiliare", True)
    stats = ingest(cfg, st, ann[:10], zone, "immobiliare", True)   # spariti 70 su 80: filtri cambiati?
    assert stats["rimossi"] == [] and calcola(st, cfg).empty
    assert st.conn.execute("SELECT COUNT(*) FROM annunci WHERE attivo=0").fetchone()[0] == 0


def test_storici_excel_e_aste_fuori(tmp_path):
    cfg, zone, st, ann = _base(tmp_path)
    vecchio = Listing(source="excel", source_id="X1", url="", prezzo=150000, mq=70, lat=ann[0].lat, lon=ann[0].lon)
    asta = Listing(source="immobiliare", source_id="ASTA", url="https://example/asta", prezzo=60000, mq=60,
                   lat=ann[0].lat, lon=ann[0].lon, titolo="Appartamento all'asta",
                   descrizione="R.G.E. 45/2025. Prezzo base € 80.000, offerta minima € 60.000. Vendita telematica.")
    st.upsert(ann + [vecchio, asta], giorno="2026-10-01")
    st.aggiorna_campi(vecchio.uid, attivo=0, removed_at="2019-05-01", first_seen="2019-05-01")
    st.commit()
    st.segna_rimossi("immobiliare", {l.uid for l in ann}, giorno="2026-11-01")
    assert calcola(st, cfg).empty


def test_payload_con_vendite(tmp_path):
    cfg, zone, st, ann = _base(tmp_path)
    ingest(cfg, st, ann, zone, "immobiliare", True)
    st.conn.execute("UPDATE annunci SET first_seen='2026-09-01', last_seen='2026-09-30'")
    venduto = ann.pop(0)
    ingest(cfg, st, ann, zone, "immobiliare", True)
    r = analizza_e_esporta(cfg, st, zone, alert=False)
    p = costruisci_payload(cfg, st, r, zone, "run1")
    json.dumps(p, allow_nan=False)
    v = p["vendite"]
    assert [x["uid"] for x in v] == [venduto.uid]
    assert v[0]["territorio"] == cfg["territorio"]["nome"] and v[0]["run_id"] == "run1"
    assert isinstance(v[0]["fonti"], list) and isinstance(v[0]["n_ribassi"], int)
    c = {x["fonte"]: x for x in p["controlli_fonti"]}
    assert c["immobiliare"]["ultimo_completo"] and c["immobiliare"]["rimossi_totali"] == 1
    assert controlli_fonti(st)[0]["fonte"] == "immobiliare"

import json
import random

from scout.pipeline import analizza_e_esporta, ingest
from scout.geo.microzones import MicrozoneSet
from scout.storage import Storage
from scout.supabase_sync import costruisci_payload

from test_e2e import _annunci, _cfg


def test_payload_serializzabile(tmp_path):
    cfg = _cfg(tmp_path)
    zone = MicrozoneSet.load(cfg["microzone"]["file"])
    st = Storage(cfg["database"])
    ingest(cfg, st, _annunci(zone, random.Random(42)), zone, "immobiliare", True)
    r = analizza_e_esporta(cfg, st, zone, alert=False)
    p = costruisci_payload(cfg, st, r, zone, "run1")
    txt = json.dumps(p, allow_nan=False)          # niente NaN: PostgREST li rifiuterebbe
    assert len(p["zone"]) == len(zone) > 0 and p["annunci"] and p["mediane"] and p["frazionabili"]
    a = next(x for x in p["annunci"] if x["uid"] == "immobiliare:AFFARE")
    assert a["occasione"] is True and isinstance(a["flags"], list) and a["run_id"] == "run1"
    assert isinstance(p["zone"][0]["geojson"]["coordinates"], (list, tuple))
    assert "NaN" not in txt


def test_payload_con_aste(tmp_path):
    from scout.models import Listing
    from test_e2e import _punto_in
    cfg = _cfg(tmp_path)
    zone = MicrozoneSet.load(cfg["microzone"]["file"])
    st = Storage(cfg["database"])
    rnd = random.Random(3)
    lat, lon = _punto_in(zone.zone[0], rnd)
    asta = Listing(source="immobiliare", source_id="ASTA1", url="https://example/asta", mq=60, lat=lat, lon=lon,
                   prezzo=60000, titolo="Appartamento all'asta",
                   descrizione="R.G.E. 45/2025. Prezzo base € 80.000, offerta minima € 60.000. Data asta 15/01/2027.")
    ingest(cfg, st, _annunci(zone, rnd) + [asta], zone, "immobiliare", True)
    r = analizza_e_esporta(cfg, st, zone, alert=False)
    p = costruisci_payload(cfg, st, r, zone, "run1")
    json.dumps(p, allow_nan=False)
    a = next(x for x in p["annunci"] if x["uid"] == "immobiliare:ASTA1")
    assert a["tipo_vendita"] == "asta" and a["occasione"] is False and a["data_asta"] == "2027-01-15"
    assert isinstance(a["indizi_vendita"], list) and a["indizi_vendita"]
    assert all(x["tipo_vendita"] == "compravendita" for x in p["annunci"] if x["uid"] != "immobiliare:ASTA1")


def test_upsert_riprova_se_la_connessione_cade(monkeypatch):
    import requests
    from scout.supabase_sync import Supabase

    sb = Supabase("https://x.supabase.co", "sb_secret_prova")
    sb.pausa_s = 0
    chiamate = []

    class R:
        status_code = 201
        text = ""

    def finta(metodo, url, **kw):
        chiamate.append(len(kw["json"]))
        if len(chiamate) == 1:
            raise requests.ConnectionError("Remote end closed connection without response")
        return R()

    monkeypatch.setattr(sb.s, "request", finta)
    sb.upsert("annunci", [{"uid": i} for i in range(450)], "uid")
    assert chiamate == [200, 200, 200, 50]      # primo blocco ripetuto, poi a blocchi da 200


def test_payload_ha_il_comune(tmp_path):
    cfg = _cfg(tmp_path)
    zone = MicrozoneSet.load(cfg["microzone"]["file"])
    st = Storage(cfg["database"])
    ann = _annunci(zone, random.Random(42))
    ann[0].comune = "Villafranca di Verona"
    ingest(cfg, st, ann, zone, "immobiliare", True)
    r = analizza_e_esporta(cfg, st, zone, alert=False)
    p = costruisci_payload(cfg, st, r, zone, "run1")
    assert all("comune" in a for a in p["annunci"])
    assert "Villafranca di Verona" in {a["comune"] for a in p["annunci"]}


def test_pubblica_senza_colonna_comune(tmp_path, monkeypatch):
    """Database senza la migrazione 006: si pubblica lo stesso, senza la colonna comune."""
    from scout import supabase_sync as ss
    cfg = _cfg(tmp_path)
    cfg["supabase"] = {"attivo": True, "url": "https://x.supabase.co", "service_key": "k"}
    zone = MicrozoneSet.load(cfg["microzone"]["file"])
    st = Storage(cfg["database"])
    ingest(cfg, st, _annunci(zone, random.Random(42)), zone, "immobiliare", True)
    r = analizza_e_esporta(cfg, st, zone, alert=False)
    inviati = []

    def upsert(self, table, rows, on_conflict, batch=200):
        if table == "annunci" and any("comune" in a for a in rows):
            raise RuntimeError("Supabase upsert annunci: HTTP 400 Could not find the 'comune' column of 'annunci'")
        if table == "annunci":
            inviati.extend(rows)

    monkeypatch.setattr(ss.Supabase, "upsert", upsert)
    for m in ("delete", "insert", "upload"):
        monkeypatch.setattr(ss.Supabase, m, lambda self, *a, **k: None)
    ss.pubblica(cfg, st, r, zone)
    assert inviati and not any("comune" in a for a in inviati)


def test_upsert_separa_righe_con_colonne_diverse(monkeypatch):
    """PGRST102 del 9/12/2026: negozi/uffici hanno colonne in più delle case, vanno in invii separati."""
    from scout.supabase_sync import Supabase

    sb = Supabase("https://x.supabase.co", "sb_secret_prova")
    invii = []

    class R:
        status_code = 201
        text = ""

    def finta(metodo, url, **kw):
        chiavi = {tuple(sorted(r)) for r in kw["json"]}
        assert len(chiavi) == 1                  # stesse chiavi in tutto l'invio
        invii.append(len(kw["json"]))
        return R()

    monkeypatch.setattr(sb.s, "request", finta)
    case = [{"uid": f"c{i}", "prezzo": 1} for i in range(3)]
    negozi = [{"uid": f"n{i}", "prezzo": 1, "costo_conversione": 5} for i in range(2)]
    sb.upsert("annunci", [case[0], negozi[0], case[1], negozi[1], case[2]], "uid")
    assert sorted(invii) == [2, 3]


def test_conta_i_ribassi_ripetuti(tmp_path):
    """n_ribassi: quante volte il prezzo è sceso; sceso e poi risalito (es. letto male) non conta."""
    cfg = _cfg(tmp_path)
    zone = MicrozoneSet.load(cfg["microzone"]["file"])
    st = Storage(cfg["database"])
    ann = _annunci(zone, random.Random(42))
    ingest(cfg, st, ann, zone, "immobiliare", True)
    due, risalito = ann[0].uid, ann[1].uid
    for uid, prezzi in ((due, (1.2, 1.1)), (risalito, (1.0, 0.9))):
        p = st.conn.execute("SELECT prezzo FROM annunci WHERE uid=?", (uid,)).fetchone()[0]
        for giorno, k in zip(("2026-01-01", "2026-02-01"), prezzi):
            st.conn.execute("INSERT INTO prezzi (uid, data, prezzo) VALUES (?,?,?)", (uid, giorno, p * k))
        st.aggiorna_campi(uid, prezzo_iniziale=p * prezzi[0])
    st.commit()
    r = analizza_e_esporta(cfg, st, zone, alert=False)
    n = {a["uid"]: a.get("n_ribassi") for a in costruisci_payload(cfg, st, r, zone, "x")["annunci"]}
    assert (n[due], n[risalito]) == (2, 0)

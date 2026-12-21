"""Annunci con la scritta "VENDUTO" sulla foto principale: fuori dalle mediane, dentro i Trend vendite."""
import random

from scout.cleaning import MOTIVO_VENDUTO_FOTO, valida
from scout.foto_venduto import controlla, scritta_venduto
from scout.geo.microzones import MicrozoneSet
from scout.models import Listing
from scout.pipeline import analizza_e_esporta
from scout.scrapers.tecnocasa import parse_estate, prima_foto
from scout.storage import Storage
from scout.supabase_sync import costruisci_payload
from scout.vendite import calcola

from test_e2e import _annunci, _cfg


class LettoreFinto:
    """Al posto di EasyOCR: restituisce il testo scritto nei byte della 'foto'."""
    def __init__(self):
        self.lette = []

    def leggi(self, dati: bytes):
        self.lette.append(dati)
        return [(t, 0.99) for t in dati.decode().split("|") if t]


def test_parole():
    assert scritta_venduto([("VENDUTO", 0.99)]) == "VENDUTO"
    assert scritta_venduto([("Venduta", 0.8)]) == "VENDUTA"
    assert scritta_venduto([("SOLD", 0.9)]) == "SOLD"
    assert scritta_venduto([("compromesso", 0.7)]) == "COMPROMESSO"
    assert scritta_venduto([("VEN", 0.9), ("DUTO", 0.9)]) == "VENDUTO"     # scritta spezzata
    assert scritta_venduto([("VENDUTO", 0.2)]) is None                     # lettura incerta
    assert scritta_venduto([("SOGGIORNO", 0.9), ("PIANO PRIMO", 0.9)]) is None
    assert scritta_venduto([("in vendita", 0.9), ("VENDESI", 0.9)]) is None
    assert scritta_venduto([]) is None


def test_foto_tecnocasa():
    e = {"id": 61243735, "detail_url": "https://www.tecnocasa.it/vendita/rustici-cascine-case/verona/x/61243735.html",
         "title": "Casa di corte in vendita", "price": "€ 155.000", "surface": "370 Mq",
         "images": [{"order": 2, "url": {"card": "https://cdn/2/card.jpeg"}},
                    {"order": 1, "url": {"card": "https://cdn/1/card.jpeg", "detail": "https://cdn/1/detail.jpeg"}}]}
    assert parse_estate(e).foto == "https://cdn/1/card.jpeg"
    assert prima_foto({"media": {"images": [{"order": 1, "url": {"detail": "https://cdn/d.jpeg"}}]}}) == "https://cdn/d.jpeg"
    assert prima_foto({"images": []}) is None


def test_valida_scarta():
    l = Listing(source="tecnocasa", source_id="1", prezzo=155000, mq=370, venduto_foto="2026-12-20")
    assert valida(l, {}) == (False, MOTIVO_VENDUTO_FOTO)


def _base(tmp_path):
    cfg = _cfg(tmp_path)
    zone = MicrozoneSet.load(cfg["microzone"]["file"])
    st = Storage(cfg["database"])
    ann = _annunci(zone, random.Random(7))
    return cfg, zone, st, ann


def test_controllo_una_volta_per_foto(tmp_path):
    cfg, zone, st, ann = _base(tmp_path)
    ann[0].foto, ann[1].foto, ann[2].foto = "VENDUTO", "SOGGIORNO|CUCINA", "x"
    st.upsert(ann, giorno="2026-12-01")
    lett = LettoreFinto()

    def scarica(url):
        if url == "x":
            raise OSError("foto sparita")
        return url.encode()
    e = controlla(cfg, st, lett, scarica)
    assert e["vendute"] == [(ann[0].uid, "VENDUTO")] and e["controllate"] == 2 and e["errori"] == 1
    r = st.conn.execute("SELECT venduto_foto, foto_controllata FROM annunci WHERE uid=?", (ann[0].uid,)).fetchone()
    assert r["venduto_foto"] and r["foto_controllata"] == "VENDUTO"
    # al giro dopo si rilegge solo la foto non scaricata
    lett.lette.clear()
    controlla(cfg, st, lett, scarica)
    assert lett.lette == []
    # l'agenzia cambia la foto: si rilegge; il nuovo giro del portale non cancella il controllo
    ann[1].foto = "SOLD"
    st.upsert(ann, giorno="2026-12-02")
    assert st.conn.execute("SELECT venduto_foto FROM annunci WHERE uid=?", (ann[0].uid,)).fetchone()[0]
    e = controlla(cfg, st, lett, scarica)
    assert e["vendute"] == [(ann[1].uid, "SOLD")]


def test_senza_easyocr_si_salta(tmp_path, monkeypatch):
    cfg, zone, st, ann = _base(tmp_path)
    ann[0].foto = "VENDUTO"
    st.upsert(ann)
    import builtins
    vero = builtins.__import__

    def finto(nome, *a, **k):
        if nome == "easyocr":
            raise ImportError(nome)
        return vero(nome, *a, **k)
    monkeypatch.setattr(builtins, "__import__", finto)
    assert controlla(cfg, st)["controllate"] == 0


def test_fuori_dalle_mediane_e_dentro_i_trend(tmp_path):
    cfg, zone, st, ann = _base(tmp_path)
    aff = next(a for a in ann if a.source_id == "AFFARE")
    aff.foto = "VENDUTO"
    st.upsert(ann, giorno="2026-12-01")
    controlla(cfg, st, LettoreFinto(), lambda u: u.encode())
    # ancora online, ma fuori dalle case in vendita
    r = analizza_e_esporta(cfg, st, zone, alert=False)
    assert aff.uid not in set(r["df"]["uid"])
    motivo = st.conn.execute("SELECT motivo_scarto FROM annunci WHERE uid=?", (aff.uid,)).fetchone()[0]
    assert motivo == MOTIVO_VENDUTO_FOTO
    # e dentro i Trend vendite, venduto il giorno del controllo
    df = calcola(st, cfg)
    riga = df[df["uid"] == aff.uid].iloc[0]
    assert bool(riga["venduto_foto"]) and riga["removed_at"] == st.conn.execute(
        "SELECT venduto_foto FROM annunci WHERE uid=?", (aff.uid,)).fetchone()[0]
    assert df["venduto_foto"].sum() == 1
    p = costruisci_payload(cfg, st, r, zone, "x")
    assert [v["uid"] for v in p["vendite"] if v["venduto_foto"]] == [aff.uid]


def test_gemello_su_altro_portale_conta_venduto(tmp_path):
    cfg, zone, st, ann = _base(tmp_path)
    aff = next(a for a in ann if a.source_id == "AFFARE")
    aff.foto = "VENDUTO"
    gemello = Listing(source="subito", source_id="S1", url="https://subito/S1", mq=aff.mq, prezzo=aff.prezzo + 1000,
                      lat=aff.lat + 0.0002, lon=aff.lon, piano="2", agenzia="AgX")
    st.upsert(ann + [gemello], giorno="2026-12-01")
    controlla(cfg, st, LettoreFinto(), lambda u: u.encode())
    df = calcola(st, cfg)
    riga = df[df["venduto_foto"]]
    assert len(riga) == 1 and set(riga.iloc[0]["fonti"]) == {aff.source, "subito"}


def test_foto_dai_json_dei_portali():
    from scout.scrapers.foto import prima_foto as pf
    # Immobiliare (multimedia/photos con più formati: si prende il più piccolo utile)
    imm = {"realEstate": {"id": 1, "properties": [{"multimedia": {"floorplans": [{"urls": {"small": "https://pwm.im-cdn.it/image/9/plan.jpg"}}],
           "photos": [{"id": 5, "urls": {"large": "https://pwm.im-cdn.it/image/5/xxl.jpg", "small": "https://pwm.im-cdn.it/image/5/m-c.jpg"}}]}}]}}
    assert pf(imm) == "https://pwm.im-cdn.it/image/5/m-c.jpg"
    # Idealista / Casa.it: elenco di indirizzi
    assert pf({"propertyCode": "9", "thumbnail": "https://img3.idealista.it/blur/WEB_LISTING/0/id.pro.it.image.master/aa/bb.jpg"}) \
        == "https://img3.idealista.it/blur/WEB_LISTING/0/id.pro.it.image.master/aa/bb.jpg"
    assert pf({"id": 3, "images": ["//images-1.casa.it/360x265/listing/abc.jpg"]}) == "https://images-1.casa.it/360x265/listing/abc.jpg"
    # Subito: cdn_base_url senza estensione
    assert pf({"urn": "x:1", "images": [{"cdn_base_url": "https://images.sbito.it/api/v1/sbt-ads-images-pro/images/a1"}]}) \
        .startswith("https://images.sbito.it/api/v1/sbt-ads-images-pro/images/a1")
    # loghi dell'agenzia e testi non sono foto
    assert pf({"agency": {"logo": "https://x/logo.png"}, "title": "Casa", "url": "https://www.immobiliare.it/annunci/1/"}) is None
    assert pf({"images": []}) is None


def test_subito_senza_formato(tmp_path):
    from scout.scrapers.foto import url_scaricabile
    base = "https://images.sbito.it/api/v1/sbt-ads-images-pro/images/ef/ef3164d2"
    assert url_scaricabile(base) == base + "?rule=gallery-mobile-1x-auto"
    assert url_scaricabile(base + "?rule=fullscreen-1x-auto") == base + "?rule=fullscreen-1x-auto"
    assert url_scaricabile("https://cdn/x.jpg") == "https://cdn/x.jpg"
    # le foto già in archivio senza formato si scaricano col formato giusto
    cfg, zone, st, ann = _base(tmp_path)
    ann[0].foto = base
    st.upsert(ann)
    chiesti = []
    controlla(cfg, st, LettoreFinto(), lambda u: chiesti.append(u) or b"CUCINA")
    assert chiesti == [base + "?rule=gallery-mobile-1x-auto"]

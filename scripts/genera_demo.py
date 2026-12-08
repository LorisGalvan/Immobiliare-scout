"""Genera web/public/demo.json: annunci SIMULATI nelle microzone reali, per provare il sito
senza Supabase. I livelli di prezzo partono dalle mediane dei tuoi Excel storici (se il DB
locale le contiene) rivalutate del 25%, altrimenti da valori plausibili per Verona.

    python scripts/genera_demo.py
"""
from __future__ import annotations

import datetime as dt
import random
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from shapely.geometry import Point  # noqa: E402

from scout.config import load_config, resolve  # noqa: E402
from scout.geo.microzones import MicrozoneSet  # noqa: E402
from scout.models import Listing  # noqa: E402
from scout.pipeline import analizza_e_esporta, ingest  # noqa: E402
from scout.storage import Storage  # noqa: E402
from scout.supabase_sync import costruisci_payload, esporta_json  # noqa: E402

VIE = ["via Mameli", "via Cesare Abba", "via Ca' di Cozzi", "corso Milano", "via Albere", "via Roma",
       "via XX Settembre", "via San Nazaro", "via Giolfino", "via Torbido", "via Scuderlando",
       "via Tombetta", "viale Venezia", "via Trento", "via Mantovana", "via Fincato", "via Valpolicella"]
AGENZIE = ["Tecnocasa", "Gabetti", "Tempocasa", "Remax", "Immobiliare Adige", "Studio Arena", "Engel & Völkers"]
STATI = ["buono", "buono", "ottimo", "da_ristrutturare", "nuovo"]


def livelli(cfg, zone) -> dict[str, float]:
    base = {}
    db = resolve(cfg, cfg["database"])
    if db.exists():
        st = Storage(db)
        for r in st.conn.execute("SELECT microzona, prezzo/mq AS ppm FROM annunci WHERE source='excel' AND mq>0"):
            base.setdefault(r["microzona"], []).append(r["ppm"])
    out = {}
    for z in zone.zone:
        v = sorted(base.get(z.nome, []))
        out[z.nome] = (v[len(v) // 2] * 1.25) if len(v) >= 5 else random.uniform(2300, 3600)
    return out


def punto(z, rnd):
    minx, miny, maxx, maxy = z.geom.bounds
    while True:
        x, y = rnd.uniform(minx, maxx), rnd.uniform(miny, maxy)
        if z.geom.contains(Point(x, y)):
            return y, x


def main():
    rnd = random.Random(7)
    cfg = load_config()
    zone = MicrozoneSet.load(resolve(cfg, cfg["microzone"]["file"]))
    lv = livelli(cfg, zone)
    tmp = Path(tempfile.mkdtemp())
    cfg["database"] = str(tmp / "demo.sqlite")
    cfg["cartella_output"] = str(tmp / "out")
    cfg["geocoding"]["attivo"] = False
    st = Storage(cfg["database"])
    oggi = dt.date.today()
    ann, k = [], 0
    for z in zone.zone:
        for _ in range(rnd.randint(8, 22)):
            k += 1
            mq = rnd.choice([rnd.randint(32, 49), rnd.randint(50, 69), rnd.randint(70, 99), rnd.randint(100, 180)])
            stato = rnd.choice(STATI)
            ppm = lv[z.nome] * rnd.gauss(1, 0.07) * (1.08 if mq < 50 else 1) * \
                {"nuovo": 1.15, "ottimo": 1.05, "buono": 1, "da_ristrutturare": 0.8}[stato]
            if rnd.random() < 0.05:
                ppm *= rnd.uniform(0.62, 0.8)      # qualche vera occasione
            lat, lon = punto(z, rnd)
            src = rnd.choice(["immobiliare", "immobiliare", "subito"])
            priv = rnd.random() < (0.35 if src == "subito" else 0.08)
            via = f"{rnd.choice(VIE)} {rnd.randint(1, 90)}"
            desc = "Appartamento luminoso, cantina, riscaldamento autonomo."
            if mq >= 100 and rnd.random() < 0.12:
                desc += rnd.choice([" Doppio ingresso, due bagni.", " Facilmente frazionabile in due unità.",
                                    " Forma regolare, predisposto per doppie utenze."])
                ppm *= rnd.uniform(0.5, 0.75)      # grandi da sistemare: potenziale frazionamento
            ann.append(Listing(
                source=src, source_id=f"demo{k}", url=f"https://www.{src}.it/", titolo=f"[DEMO] {mq} mq {via}",
                descrizione=desc, prezzo=round(ppm * mq, -3), mq=mq, piano=rnd.choice(["T", "R", "1", "2", "3", "4", "A"]),
                ascensore=rnd.random() < 0.6, bagni=2 if mq > 95 else 1, locali=max(1, mq // 30), stato=stato,
                agenzia=None if priv else rnd.choice(AGENZIE), privato=priv,
                data_pubblicazione=(oggi - dt.timedelta(days=rnd.randint(1, 150))).isoformat(),
                indirizzo=via, lat=lat, lon=lon, tipologia="Appartamento"))
    # qualche asta giudiziaria (il bot le riconosce dal testo e le tiene fuori dalle mediane)
    ra, aste = random.Random(11), []   # generatore a parte: il resto della demo non cambia
    for i, z in enumerate(ra.sample(zone.zone, 8)):
        k += 1
        mq = ra.randint(45, 130)
        base = round(lv[z.nome] * ra.uniform(0.55, 0.85) * mq, -3)
        lat, lon = punto(z, rnd)
        via = f"{ra.choice(VIE)} {ra.randint(1, 90)}"
        data_asta = (oggi + dt.timedelta(days=ra.randint(10, 90))).strftime("%d/%m/%Y")
        if i < 6:
            diritto_txt = "Quota di 1/2 della piena proprietà." if i == 4 else "Piena proprietà 1/1."
            occ_txt = ra.choice(["Immobile libero.", "Immobile occupato dal debitore esecutato.", ""])
            desc = (f"Tribunale di Verona, R.G.E. {ra.randint(10, 400)}/2025. {diritto_txt} {occ_txt} "
                    f"Prezzo base € {base:,.0f}, offerta minima € {base * 0.75:,.0f}. Data asta {data_asta}.").replace(",", ".")
            tit = f"[DEMO] Appartamento all'asta {mq} mq {via}"
        else:
            desc = "Appartamento da sistemare, possibile acquisto anche tramite asta. Chiedere info."
            tit = f"[DEMO] {mq} mq {via}"
        src = "pvp" if i < 3 else "immobiliare"
        aste.append(Listing(source=src, source_id=f"demo{k}",
                           url="https://pvp.giustizia.it/pvp/" if src == "pvp" else "https://www.immobiliare.it/", titolo=tit,
                           descrizione=desc, prezzo=round(base * (0.75 if i < 6 else 1), -3), mq=mq, piano="2",
                           stato="da_ristrutturare", agenzia=("Tribunale di Verona" if src == "pvp" else "Aste Verona (demo)") if i < 6 else ra.choice(AGENZIE),
                           flags=["portale: asta"] if src == "pvp" else [],
                           data_pubblicazione=(oggi - dt.timedelta(days=ra.randint(1, 40))).isoformat(),
                           indirizzo=via, lat=lat, lon=lon, tipologia="Appartamento"))
    # qualche negozio/ufficio da trasformare in casa (pagina "Negozi"): fuori dalle mediane
    rc = random.Random(23)
    testi = ["Negozio con vetrina su strada, bagno, altezza 3,20 m. Possibilità di cambio di destinazione d'uso in abitativo.",
             "Ufficio A/10 al primo piano, luminoso, due bagni, riscaldamento autonomo.",
             "Laboratorio artigianale con corte privata, altezza 3 m, ex falegnameria.",
             "Negozio in centro commerciale, attualmente affittato con contratto fino al 2028.",
             "Locale commerciale al piano terra, ampie finestre, bagno. Trasformabile in abitazione.",
             "Magazzino seminterrato con accesso carraio."]
    tipi = ["Negozio", "Ufficio", "Laboratorio", "Negozio", "Locale commerciale", "Magazzino"]
    for i, z in enumerate(rc.sample(zone.zone, 6)):
        k += 1
        mq = rc.randint(45, 140)
        lat, lon = punto(z, rc)
        via = f"{rc.choice(VIE)} {rc.randint(1, 90)}"
        aste.append(Listing(source=rc.choice(["casa", "idealista"]), source_id=f"demo{k}", url="https://www.casa.it/",
                            titolo=f"[DEMO] {tipi[i]} {mq} mq {via}", descrizione=testi[i],
                            prezzo=round(lv[z.nome] * rc.uniform(0.35, 0.6) * mq, -3), mq=mq,
                            piano="1" if i == 1 else ("S" if i == 5 else "T"), agenzia=rc.choice(AGENZIE),
                            data_pubblicazione=(oggi - dt.timedelta(days=rc.randint(1, 60))).isoformat(),
                            indirizzo=via, lat=lat, lon=lon, tipologia=tipi[i]))
    # primo passaggio "60 giorni fa", poi ribassi e rimozioni
    ingest(cfg, st, ann + aste, zone, "immobiliare", False)  # la fonte qui serve solo per il registro
    st.conn.execute("UPDATE prezzi SET data=?", ((oggi - dt.timedelta(days=60)).isoformat(),))
    st.conn.execute("UPDATE annunci SET first_seen=data_pubblicazione")
    st.commit()
    for a in ann:
        if rnd.random() < 0.15:
            a.prezzo = round(a.prezzo * rnd.uniform(0.88, 0.97), -3)
    rimossi = set(rnd.sample(range(len(ann)), len(ann) // 12))
    vivi = [a for i, a in enumerate(ann) if i not in rimossi]
    ingest(cfg, st, vivi + aste, zone, "immobiliare", False)
    for i in rimossi:
        st.aggiorna_campi(ann[i].uid, attivo=0, removed_at=(oggi - dt.timedelta(days=rnd.randint(1, 50))).isoformat())
    st.commit()
    r = analizza_e_esporta(cfg, st, zone, alert=False)
    p = costruisci_payload(cfg, st, r, zone, "demo")
    p["demo"] = True
    out = esporta_json(ROOT / "web/public/demo.json", p)
    print(out, len(p["annunci"]), "annunci,", sum(a["occasione"] for a in p["annunci"]), "occasioni,",
          sum(a.get("tipo_vendita") != "compravendita" for a in p["annunci"]), "aste,",
          len(p["frazionabili"]), "frazionabili")


if __name__ == "__main__":
    main()

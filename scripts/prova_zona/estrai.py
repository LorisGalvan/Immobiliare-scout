"""Prova "zona dalla descrizione": prepara il campione. Legge l'archivio senza modificarlo né ricaricarlo.

Nel log escono solo conteggi: il progetto è pubblico, i testi si salvano cifrati (vedi il workflow).
"""
import json
import random
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scout.analysis import prepara  # noqa: E402
from scout.archivio_cloud import ArchivioCloud  # noqa: E402
from scout.config import load_config, resolve  # noqa: E402
from scout.doppioni import via_civico  # noqa: E402
from scout.pipeline import carica_zone, riassegna_zone  # noqa: E402
from scout.scrapers import agenzie  # noqa: E402
from scout.storage import Storage  # noqa: E402
from scout.zona_testo import FLAG  # noqa: E402

cfg = load_config("config.yaml")
db = resolve(cfg, cfg["database"])
if not ArchivioCloud(cfg, db).scarica(modifica=False):
    sys.exit("archivio online non disponibile")
st = Storage(db)
zone = carica_zone(cfg)
riassegna_zone(st, zone, cfg)
df = prepara(st, cfg, [], zone)
df = df[df["attivo"] == 1]
d = [{k: (None if isinstance(v, float) and v != v else v) for k, v in r.items()} for r in df.to_dict("records")]
print("annunci attivi senza doppioni:", len(d))


def vuoto(v):
    return v is None or v != v or v == ""


def dal_testo(r):
    return any(str(f).startswith(FLAG) for f in r["flags"])


senza = [r for r in d if vuoto(r["microzona"])]
testo = [r for r in d if dal_testo(r)]
dubbi = [r for r in d if r["zona_dubbia"]]
lung = sorted(len(r["descrizione"] or "") for r in d)
print("senza zona:", len(senza), "| zona ricavata dal testo:", len(testo), "| zona da verificare:", len(dubbi),
      "| indirizzo agenzia:", sum(bool(r["indirizzo_agenzia"]) for r in d))
print("caratteri descrizione: totale", sum(lung), "mediana", lung[len(lung) // 2], "| senza descrizione:",
      sum(x < 40 for x in lung))
tutti = st.conn.execute("SELECT count(*), sum(length(coalesce(descrizione,''))) FROM annunci WHERE attivo=1").fetchone()
print("tutti gli attivi nell'archivio, doppioni compresi:", tuple(tutti))

lettori = set(agenzie.LETTORI)
# posizione certa: mappa del portale + via e civico; fuori i siti delle agenzie, dove il punto può venire
# dalla via letta nel testo (sarebbe una verifica circolare), e gli annunci già segnalati
certi = [r for r in d if not vuoto(r["lat"]) and r["coord_precise"] and not vuoto(r["microzona"])
         and via_civico(r["indirizzo"])[1] and not r["zona_dubbia"] and not r["indirizzo_agenzia"]
         and not dal_testo(r) and r["source"] not in lettori and r["source"] != "pvp"]
print("posizione certa:", len(certi), Counter(r["source"] for r in certi).most_common(),
      Counter(r["comune"] for r in certi).most_common(30), "con descrizione:",
      sum(len(r["descrizione"] or "") >= 40 for r in certi))
random.seed(20270101)
campione = random.sample(certi, min(150, len(certi)))
extra = random.sample([r for r in senza if len(r["descrizione"] or "") >= 40],
                      min(25, sum(len(r["descrizione"] or "") >= 40 for r in senza)))
dub = random.sample(dubbi, min(15, len(dubbi)))

righe = [("C", r) for r in campione] + [("S", r) for r in extra] + [("D", r) for r in dub]
random.shuffle(righe)
ciechi, verita = [], []
for i, (g, r) in enumerate(righe, 1):
    ciechi.append({"id": i, "comune": r["comune"] or "Verona", "descrizione": r["descrizione"] or ""})
    verita.append({"id": i, "gruppo": g, **{k: (None if vuoto(r[k]) else r[k]) for k in (
        "uid", "source", "url", "titolo", "indirizzo", "lat", "lon", "microzona", "comune", "agenzia", "mq", "prezzo")},
        "flags": list(r["flags"])})
Path("ciechi.json").write_text(json.dumps(ciechi, ensure_ascii=False), encoding="utf-8")
Path("verita.json").write_text(json.dumps(verita, ensure_ascii=False, default=str), encoding="utf-8")
print("campione:", Counter(g for g, _ in righe))

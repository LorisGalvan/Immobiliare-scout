"""TEMPORANEO: quanti annunci dei siti d'agenzia sono doppioni dei portali (copia locale, nessun caricamento)."""
import collections, json, sys
from scout.config import load_config
from scout.storage import Storage
from scout.cleaning import valida, soglia_doppioni
from scout import doppioni
from scout.analysis import _row_to_listing
from scout.doppioni import _TIPO_VIA
SITI = {"tecnocasa", "rinaldi", "piasente", "okcasa", "gabetti", "dove", "iad"}
cfg = load_config()
st = Storage(sys.argv[1])
df = st.dataframe()
df = df[df["attivo"] == 1]
tenuti, scarti = [], collections.Counter()
for _, r in df.iterrows():
    l = _row_to_listing(r)
    if l.source in SITI and l.indirizzo and not _TIPO_VIA.match(l.indirizzo.strip()):
        l.coord_precise = False          # come col PR 70
    ok, motivo = valida(l, cfg)
    if ok:
        tenuti.append(l)
    elif l.source in SITI:
        scarti[(l.source, (motivo or "").split(":")[0][:40])] += 1
print("SCARTATI", dict(scarti))
gruppi = doppioni.raggruppa(tenuti, soglia=soglia_doppioni(cfg))
stat = collections.defaultdict(collections.Counter)
nuovi = collections.defaultdict(list)
for g in gruppi:
    fonti = {x.source for x in g}
    for x in g:
        if x.source not in SITI:
            continue
        altri = fonti - {x.source}
        portali = altri - SITI
        if portali:
            stat[x.source]["con portali"] += 1
        elif altri:
            stat[x.source]["solo con altri siti agenzia"] += 1
        else:
            stat[x.source]["solo sul sito"] += 1
            nuovi[x.source].append(x)
        stat[x.source]["validi"] += 1
for s in SITI:
    print("STAT", s, dict(stat[s]))
    for x in sorted(nuovi[s], key=lambda x: (x.prezzo / x.mq) if x.prezzo and x.mq else 1e9)[:6]:
        print("NUOVO", s, json.dumps({"uid": x.uid, "prezzo": x.prezzo, "mq": x.mq, "eurmq": round(x.prezzo / x.mq) if x.prezzo and x.mq else None,
                                     "zona": x.microzona, "comune": x.comune, "titolo": (x.titolo or "")[:70], "url": x.url}, ensure_ascii=False))

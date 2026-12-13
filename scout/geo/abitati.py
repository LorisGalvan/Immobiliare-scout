"""Zone dei comuni dell'hinterland divise per contesto: centro, frazioni, campagna.

Le prime zone dei comuni vicini erano tagliate solo da strade, ferrovie e fiumi: fuori dai centri
venivano grandi (fino a 30 km²) e mettevano insieme case di paese e case isolate in mezzo ai campi,
che non si possono confrontare. Qui ogni comune si divide così:

- **abitati**: le aree costruite segnate su OpenStreetMap (landuse residenziale/commerciale),
  ognuna col nome del paese o della frazione che contiene (place=town/village/hamlet...).
  Il capoluogo, che è grande, resta diviso con le zone di prima (solo la parte costruita);
  una frazione grande si divide allo stesso modo, una piccola è una zona sola.
- **campagna**: tutto il resto del comune (case sparse, corti, rustici), una zona per comune.

Le zone disegnate a mano (es. quelle di San Giovanni Lupatoto dall'Excel) non si toccano.
Ogni zona porta nelle proprietà ``contesto`` (centro / frazione / campagna) e ``abitato``:
servono alle mediane per ripiegare su un gruppo più largo quando una zona ha pochi annunci.
"""
from __future__ import annotations

import logging
import math
import time

from shapely.geometry import MultiPolygon, Point, Polygon
import shapely
from shapely.ops import unary_union, voronoi_diagram

from .microzones import Microzona, MicrozoneSet

log = logging.getLogger(__name__)

FONTE = "osm_abitati"
# importanza dei luoghi OSM: il nome di un abitato è quello del luogo più importante che contiene
RANGO = {"city": 0, "town": 1, "village": 2, "suburb": 3, "quarter": 4, "hamlet": 5,
         "neighbourhood": 6, "locality": 7, "isolated_dwelling": 8}
PARAMETRI = {
    "chiusura_m": 40,          # due aree costruite separate da una strada sono lo stesso abitato
    "abitato_min_m2": 60_000,  # sotto: case sparse / corte isolata -> campagna (anche se ha un nome)
    "frazione_grande_m2": 1_500_000,   # sopra: la frazione si divide con le zone di prima
    "pezzo_min_m2": 80_000,    # pezzi più piccoli si uniscono al vicino dello stesso abitato
    "raggio_senza_landuse_m": {"town": 500, "village": 300, "hamlet": 150},
}


class _Proiezione:
    """Metri attorno a un punto (precisione più che sufficiente per un comune)."""

    def __init__(self, lat: float):
        self.kx = 111_320 * math.cos(math.radians(lat))
        self.ky = 110_540

    def m(self, g):
        return shapely.transform(g, lambda c: c * [self.kx, self.ky])

    def deg(self, g):
        return shapely.transform(g, lambda c: c / [self.kx, self.ky])


def _poligoni(g) -> list[Polygon]:
    if g.is_empty:
        return []
    if isinstance(g, Polygon):
        return [g]
    if isinstance(g, MultiPolygon):
        return list(g.geoms)
    return [p for p in getattr(g, "geoms", []) if isinstance(p, Polygon)]


def _unisci_piccoli(pezzi: list[tuple[str, Polygon]], area_min: float) -> list[tuple[str, Polygon]]:
    """Fonde i pezzi sotto ``area_min`` (m², geometrie già in metri) col vicino di confine più lungo;
    un pezzo senza vicini resta com'è."""
    pezzi = [(n, p) for n, p in pezzi if not p.is_empty]
    soli: set[str] = set()
    while len(pezzi) > 1:
        pezzi.sort(key=lambda t: t[1].area)
        i = next((k for k, (n, p) in enumerate(pezzi) if p.area < area_min and n not in soli), None)
        if i is None:
            break
        nome, p = pezzi[i]
        best, lung = None, 0.0
        for j, (_, q) in enumerate(pezzi):
            if j != i:
                l = p.buffer(2).intersection(q.buffer(2)).area
                if l > lung:
                    best, lung = j, l
        if best is None:
            soli.add(nome)
            continue
        n2, q = pezzi[best]
        pezzi = [t for k, t in enumerate(pezzi) if k not in (i, best)] + [(n2, unary_union([p, q]).buffer(0))]
    return pezzi


def dividi_comune(confine: Polygon, zone_prima: list[Microzona], costruito: list[Polygon],
                  luoghi: list[dict], comune: str, breve: str, parametri: dict | None = None) -> list[Microzona]:
    """Nuove zone del comune. ``confine`` e ``costruito`` in lon/lat; ``luoghi`` = [{nome, tipo, lat, lon}];
    ``zone_prima`` = le zone automatiche di prima (danno i tagli dentro gli abitati grandi).
    Le zone disegnate a mano vanno tolte prima dal confine."""
    par = {**PARAMETRI, **(parametri or {})}
    pr = _Proiezione(confine.centroid.y)
    terr = pr.m(confine).buffer(0)
    chiusura = float(par["chiusura_m"])

    # luoghi dentro il comune, il più importante prima
    pts = []
    for l in luoghi:
        if l.get("tipo") not in RANGO or not l.get("nome"):
            continue
        p = pr.m(Point(l["lon"], l["lat"]))
        if terr.contains(p):
            pts.append({**l, "p": p, "rango": RANGO[l["tipo"]]})
    pts.sort(key=lambda l: (l["rango"], l["nome"]))

    # aree costruite (+ un cerchio attorno ai paesi senza landuse disegnato su OSM)
    aree = [pr.m(a).buffer(0) for a in costruito]
    gia = unary_union(aree) if aree else Polygon()
    for l in pts:
        r = par["raggio_senza_landuse_m"].get(l["tipo"])
        if r and gia.distance(l["p"]) > r:
            aree.append(l["p"].buffer(r))
    if not aree:
        return []
    abitato = unary_union(aree).buffer(chiusura).buffer(-chiusura).intersection(terr)

    # un pezzo per ogni area costruita abbastanza grande, col nome del luogo che contiene
    capoluogo = _norm(comune)
    gruppi: dict[str, list[Polygon]] = {}
    for comp in _poligoni(abitato):
        if comp.area < par["abitato_min_m2"]:
            continue
        dentro = [l for l in pts if comp.buffer(150).contains(l["p"])]
        principali = [l for l in dentro if l["rango"] <= RANGO["village"]]
        if len(principali) >= 2:
            # due paesi attaccati (es. capoluogo e frazione cresciuti insieme): si divide a metà strada
            centri = unary_union([l["p"] for l in principali])
            celle = voronoi_diagram(centri, envelope=comp.envelope.buffer(1000))
            for l in principali:
                cella = next((c for c in celle.geoms if c.contains(l["p"])), None)
                if cella is not None:
                    gruppi.setdefault(l["nome"], []).append(comp.intersection(cella))
            continue
        if dentro:
            nome = dentro[0]["nome"]
        else:
            vicino = min(pts, key=lambda l: l["p"].distance(comp), default=None)
            nome = vicino["nome"] if vicino is not None and vicino["p"].distance(comp) < 800 else None
            nome = nome or f"{breve} abitato"
        gruppi.setdefault(nome, []).append(comp)

    zone: list[Microzona] = []
    prima = [(z.nome, pr.m(z.geom).buffer(0)) for z in zone_prima]
    usati: set[str] = set()
    for nome, pezzi in sorted(gruppi.items(), key=lambda t: -sum(p.area for p in t[1])):
        geom = unary_union(pezzi).buffer(0)
        if geom.area < par["abitato_min_m2"]:
            continue
        centro = _norm(nome) == capoluogo or _norm(nome) == _norm(breve)
        contesto = "centro" if centro else "frazione"
        etichetta = breve if centro else nome
        if (centro or geom.area > par["frazione_grande_m2"]) and prima:
            # abitato grande: tagliato con le zone di prima, ognuna ridotta alla parte costruita
            tagli = [(n, geom.intersection(g)) for n, g in prima]
            tagli = [(n, unary_union(_poligoni(g))) for n, g in tagli if not g.is_empty]
            tagli = _unisci_piccoli(tagli, par["pezzo_min_m2"])
            if centro:
                nomi = [n for n, _ in tagli]
            else:
                nomi = [f"{etichetta} {k}" for k in range(1, len(tagli) + 1)] if len(tagli) > 1 else [etichetta]
            pezzi_z = list(zip(nomi, [g for _, g in tagli]))
        else:
            pezzi_z = [(etichetta if not centro else f"{breve} centro", geom)]
        for n, g in pezzi_z:
            while n in usati:
                n += "b"
            usati.add(n)
            zone.append(Microzona(n, pr.deg(g).simplify(0.00003), {
                "fonte": FONTE, "comune": comune, "contesto": contesto, "abitato": etichetta,
                "area_m2": round(g.area)}))

    # campagna: tutto quello che resta del comune
    resto = terr.difference(unary_union([pr.m(z.geom) for z in zone]).buffer(1)) if zone else terr
    resto = unary_union([p for p in _poligoni(resto.buffer(0)) if p.area > 5_000])
    if not resto.is_empty:
        zone.append(Microzona(f"{breve} campagna", pr.deg(resto).simplify(0.00005), {
            "fonte": FONTE, "comune": comune, "contesto": "campagna", "abitato": f"{breve} campagna",
            "area_m2": round(resto.area)}))
    return zone


def _norm(s: str) -> str:
    from ..territori import norm
    return norm(s)


# ----------------------------------------------------------------- OpenStreetMap
def scarica_costruito(confine: Polygon) -> tuple[list[Polygon], list[dict]]:
    """Aree costruite (landuse residenziale/commerciale) e luoghi con nome nel riquadro del comune."""
    from .osm_zoning import _relation_polygon, overpass
    minx, miny, maxx, maxy = confine.bounds
    bbox = f"{miny},{minx},{maxy},{maxx}"
    q = f"""[out:json][timeout:150];
    (
      way["landuse"~"^(residential|commercial|retail)$"]({bbox});
      rel["landuse"~"^(residential|commercial|retail)$"]({bbox});
    );
    out geom;
    node["place"~"^(town|village|suburb|quarter|hamlet|neighbourhood|locality)$"]({bbox});
    out;"""
    data = overpass(q, tentativi=4)
    aree, luoghi = [], []
    for el in data.get("elements", []):
        tags = el.get("tags", {})
        if el["type"] == "node":
            luoghi.append({"nome": tags.get("name"), "tipo": tags.get("place"), "lat": el["lat"], "lon": el["lon"]})
        elif el["type"] == "way":
            coords = [(g["lon"], g["lat"]) for g in el.get("geometry") or [] if g]
            if len(coords) >= 4:
                p = Polygon(coords).buffer(0)
                if not p.is_empty:
                    aree.append(p)
        elif el["type"] == "relation":
            p = _relation_polygon(el)
            if p is not None and not p.is_empty:
                aree.append(p.buffer(0))
    return aree, luoghi


def abitati_hinterland(cfg: dict, rifai: bool = False, minuti: float = 30) -> list[str]:
    """Divide in centro / frazioni / campagna i comuni dell'hinterland che non lo sono ancora."""
    from ..config import resolve
    from ..territori import RIQUADRO_VR, comuni_hinterland, file_zone, nome_breve
    from .osm_zoning import fetch_comune_boundary
    righe, fine = [], time.time() + float(minuti) * 60
    for c in comuni_hinterland(cfg):
        if c.get("abitati") is False:
            continue
        if time.time() > fine:
            righe.append("tempo finito: i comuni rimasti si dividono al prossimo giro")
            break
        path = resolve(cfg, file_zone(c))
        zs = MicrozoneSet.load(path)
        if not len(zs):
            continue                      # prima servono le zone di base (zone-hinterland)
        if any(z.props.get("fonte") == FONTE for z in zs.zone) and not rifai:
            righe.append(f"{c['nome']}: già diviso per centro/frazioni/campagna")
            continue
        mie = [z for z in zs.zone if z.props.get("fonte") not in ("osm_auto", FONTE)]
        # le zone automatiche di prima si tengono da parte: servono per ridividere e per tornare indietro
        copia = resolve(cfg, file_zone(c).replace("data/zone/", "data/zone/prima/"))
        if copia.exists():
            auto = MicrozoneSet.load(copia).zone
        else:
            auto = [z for z in zs.zone if z.props.get("fonte") == "osm_auto"]
            if not auto:
                continue
            MicrozoneSet(auto).save(copia)
        try:
            confine = fetch_comune_boundary(c.get("nome_osm", c["nome"]), None, RIQUADRO_VR)
            if mie:
                confine = confine.difference(unary_union([z.geom for z in mie])).buffer(0)
            costruito, luoghi = scarica_costruito(confine)
        except Exception as e:  # noqa: BLE001 - un comune che non riesce non ferma gli altri
            righe.append(f"{c['nome']}: non diviso ({e}); si riprova al prossimo giro")
            if "non raggiungibile" in str(e):
                break
            continue
        nuove = dividi_comune(confine, auto, costruito, luoghi, c["nome"], nome_breve(c), c.get("abitati_parametri"))
        if not nuove:
            righe.append(f"{c['nome']}: nessuna area costruita trovata su OpenStreetMap, zone lasciate com'erano")
            continue
        for z in mie:
            z.props.setdefault("contesto", "centro")
            z.props.setdefault("abitato", nome_breve(c))
        MicrozoneSet(mie + nuove).save(path)
        conta = {k: sum(1 for z in nuove if z.props["contesto"] == k) for k in ("centro", "frazione", "campagna")}
        righe.append(f"{c['nome']}: {len(auto)} zone di prima -> {conta['centro'] + len(mie)} nel centro, "
                     f"{conta['frazione']} nelle frazioni, campagna a parte ("
                     + ", ".join(sorted({z.props['abitato'] for z in nuove if z.props['contesto'] == 'frazione'}))
                     + ")")
        time.sleep(5)
    return righe


# ----------------------------------------------------------------- confronto prima / dopo
def confronto(cfg: dict, storage, zone: MicrozoneSet) -> str:
    """Tabella per comune: annunci attivi e mediana €/mq con le zone di prima e con quelle nuove.
    Non salva nulla (solo numeri riassuntivi: niente indirizzi né link)."""
    from ..analysis import analizza, prepara
    from ..config import get, resolve
    from ..territori import comuni_hinterland, file_zone, norm
    tol = float(get(cfg, "microzone.tolleranza_confine_m", 0))
    righe = storage.conn.execute("SELECT uid, lat, lon FROM annunci").fetchall()
    prima_set = []
    for c in comuni_hinterland(cfg):
        copia = resolve(cfg, file_zone(c).replace("data/zone/", "data/zone/prima/"))
        prima_set += MicrozoneSet.load(copia).zone if copia.exists() else []
    prima = MicrozoneSet(prima_set)
    vecchia = {uid: prima.assign(lat, lon, tol) for uid, lat, lon in righe if lat is not None}
    for uid, lat, lon in righe:                 # zone nuove, solo in memoria (l'archivio non si ricarica)
        storage.aggiorna_campi(uid, microzona=zone.assign(lat, lon, tol) if lat is not None else None)
    df = prepara(storage, cfg, [], zone)
    if df.empty:
        return "nessun annuncio"
    df, _ = analizza(df, cfg)
    df = df[(df["attivo"] == 1)]
    df["prima"] = df["uid"].map(vecchia)
    area = {z.nome: z.props.get("area_m2") for z in zone.zone}
    out = []
    for c in comuni_hinterland(cfg):
        d = df[df["comune"].fillna("").map(norm) == norm(c["nome"])]
        if d.empty:
            continue
        out.append(f"\n=== {c['nome']}: {len(d)} annunci attivi ===")
        out.append("PRIMA  zona | annunci | mediana €/mq")
        for z, g in d.groupby("prima"):
            out.append(f"  {z} | {len(g)} | {g['prezzo_mq'].median():.0f}")
        out.append("DOPO   zona (contesto, km²) | annunci | mediana €/mq | confronto usato più spesso")
        for z, g in d.groupby("microzona"):
            ctx = g["contesto"].dropna().iloc[0] if g["contesto"].notna().any() else "-"
            km2 = (area.get(z) or 0) / 1e6
            base = g["base_confronto"].fillna("").str.replace(r"\(.*", "", regex=True).str.strip().mode()
            out.append(f"  {z} ({ctx}, {km2:.2f}) | {len(g)} | {g['prezzo_mq'].median():.0f} | "
                       f"{base.iloc[0] if len(base) else ''}")
        testo = d["flags"].map(lambda f: any(str(x).startswith("in campagna") for x in (f or [])))
        if testo.any():
            parole = d.loc[testo, "flags"].map(lambda f: next(str(x) for x in f if str(x).startswith("in campagna"))
                                               .split('"')[1]).value_counts()
            out.append(f"  spostati in campagna per il testo: {int(testo.sum())} ("
                       + ", ".join(f"{k} {v}" for k, v in parole.items()) + ")")
        scarsi = d["base_confronto"].fillna("").str.startswith("campione scarso").sum()
        out.append(f"  senza confronto (campione scarso): {int(scarsi)}")
    return "\n".join(out)

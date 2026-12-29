"""Zone dei comuni dell'hinterland divise per contesto: centro, frazioni, campagna.

Le prime zone dei comuni vicini erano tagliate solo da strade principali, ferrovie e fiumi: fuori dai
centri venivano grandi (fino a 30 km²) e mettevano insieme case di paese e case isolate in mezzo ai
campi, che non si possono confrontare. Qui ogni comune si divide così:

- **abitati**: le aree residenziali segnate su OpenStreetMap (landuse=residential), ognuna col nome
  del paese o della frazione che contiene (place=town/village...). Un abitato grande (il capoluogo,
  una frazione grande) si taglia ancora con le strade di quartiere, in zone da circa 0,3 km²
  come quelle disegnate a mano a San Giovanni Lupatoto.
- **campagna**: tutto il resto del comune (case sparse, corti, piccoli borghi), una zona per comune.

Le zone disegnate a mano (es. quelle di San Giovanni Lupatoto dall'Excel) non si toccano.
Ogni zona porta nelle proprietà ``contesto`` (centro / frazione / campagna) e ``abitato``:
servono alle mediane per ripiegare su un gruppo più largo quando una zona ha pochi annunci.
I dati scaricati da OpenStreetMap si salvano in ``data/zone/osm/``: per ridividere con altre
regole non serve interrogare di nuovo i server (che sono spesso lenti).
"""
from __future__ import annotations

import json
import logging
import math
import time
from pathlib import Path

import shapely
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, mapping, shape
from shapely.ops import polygonize, unary_union, voronoi_diagram

from .microzones import Microzona, MicrozoneSet

log = logging.getLogger(__name__)

FONTE = "osm_abitati"
# importanza dei luoghi OSM: il nome di un abitato è quello del luogo più importante che contiene
RANGO = {"city": 0, "town": 1, "village": 2, "suburb": 3, "quarter": 4, "hamlet": 5,
         "neighbourhood": 6, "locality": 7, "isolated_dwelling": 8}
PARAMETRI = {
    "chiusura_m": 40,           # due aree costruite separate da una strada sono lo stesso abitato
    "abitato_min_m2": 60_000,   # paese/frazione (place=village/town) più piccolo di così -> campagna
    "nucleo_min_m2": 150_000,   # gruppo di case con solo un nome di località: sotto è campagna (borgo, corte)
    "dividi_oltre_m2": 900_000,  # abitato più grande di così: tagliato con le strade di quartiere
    "zona_min_m2": 300_000,     # dimensione delle zone dentro gli abitati grandi
    "raggio_senza_landuse_m": {"town": 500, "village": 250},
    "edificio_m": 45,           # ogni edificio in zona fitta conta come un cerchio di questo raggio
    "fitto_raggio_m": 150,      # zona fitta: almeno ``fitto_min`` edifici entro questo raggio
    "fitto_min": 12,            # (villette con giardino sì; file di case lungo una strada e corti no)
    "striscia_m": 25,           # strisce più strette di 2x questo: via
    "buco_max_m2": 200_000,     # parchi, piazze, lotti vuoti dentro un paese restano del paese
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


def _taglia(geom, strade_m: list, area_min: float) -> list:
    """Taglia un abitato (in metri) con le strade e fonde i pezzi sotto ``area_min`` col vicino di
    confine più lungo. Restituisce i pezzi (in metri), che coprono tutto l'abitato."""
    linee = [geom.boundary] + [l.intersection(geom) for l in strade_m if l.intersects(geom)]
    facce = [f for f in polygonize(unary_union([l for l in linee if not l.is_empty]))
             if geom.contains(f.representative_point())]
    # quello che il taglio non copre (bordi irregolari) si aggiunge al pezzo vicino
    resto = geom.difference(unary_union(facce)) if facce else geom
    facce += [p for p in _poligoni(resto.buffer(0)) if p.area > 1]
    pezzi = [f.buffer(0) for f in facce]
    while len(pezzi) > 1:
        pezzi.sort(key=lambda p: p.area)
        if pezzi[0].area >= area_min:
            break
        p = pezzi[0]
        # tra i vicini (confine comune di almeno 30 m) si sceglie il più piccolo: zone di misura simile,
        # invece di un pezzo enorme che si mangia tutti i piccoli
        vicini = [j for j in range(1, len(pezzi)) if p.buffer(1).intersection(pezzi[j].buffer(1)).area > 60]
        if vicini:
            best = min(vicini, key=lambda j: pezzi[j].area)
        else:                                  # isolato: si unisce al più vicino
            best = min(range(1, len(pezzi)), key=lambda j: pezzi[j].distance(p))
        unito = unary_union([p, pezzi[best]]).buffer(0)
        pezzi = [q for k, q in enumerate(pezzi) if k not in (0, best)] + [unito]
    return pezzi


def _spezza(geom, punti_m: list, area_min: float) -> list:
    """Divide un pezzo troppo grande che le strade non tagliano: gruppi di case vicine (k-medie)
    e confini a metà strada tra un gruppo e l'altro."""
    import numpy as np
    k = int(geom.area // area_min)
    pts = np.array([(p.x, p.y) for p in punti_m if geom.contains(p)]) if punti_m else np.empty((0, 2))
    if k < 2 or len(pts) < 4 * k:
        # poche case note: punti a griglia dentro il pezzo
        minx, miny, maxx, maxy = geom.bounds
        passo = math.sqrt(area_min) / 3
        pts = np.array([(x, y) for x in np.arange(minx, maxx, passo) for y in np.arange(miny, maxy, passo)
                        if geom.contains(Point(x, y))])
        if k < 2 or len(pts) < 2 * k:
            return [geom]
    rng = np.random.default_rng(0)
    centri = pts[rng.choice(len(pts), k, replace=False)]
    for _ in range(30):
        gruppo = ((pts[:, None, :] - centri[None, :, :]) ** 2).sum(-1).argmin(1)
        nuovi = np.array([pts[gruppo == i].mean(0) if (gruppo == i).any() else centri[i] for i in range(k)])
        if np.allclose(nuovi, centri):
            break
        centri = nuovi
    celle = voronoi_diagram(unary_union([Point(*c) for c in centri]), envelope=geom.envelope.buffer(500))
    pezzi = [geom.intersection(c).buffer(0) for c in celle.geoms]
    return [unary_union(_poligoni(p)) for p in pezzi if p.area > 1]


def _quartieri(pezzi: list, pts: list[dict], uniti: dict) -> list[str | None]:
    """Quartiere di ogni pezzo di una città: quello col punto OSM (place=quarter/suburb) più vicino al
    centro del pezzo. ``uniti`` = {luogo piccolo: quartiere a cui appartiene} (es. Barche: Centro storico)."""
    noti = [(uniti.get(l["nome"], l["nome"]), l["p"]) for l in pts
            if l["tipo"] in ("quarter", "suburb") or l["nome"] in uniti]
    if not noti:
        return [None] * len(pezzi)
    return [min(noti, key=lambda q: q[1].distance(p.centroid))[0] for p in pezzi]


def dividi_comune(confine: Polygon, costruito: list[Polygon], luoghi: list[dict], strade: list[LineString],
                  comune: str, breve: str, parametri: dict | None = None,
                  zone_mie: list[Microzona] | None = None, edifici: list | None = None,
                  produttivo: list[Polygon] | None = None) -> list[Microzona]:
    """Nuove zone del comune. Geometrie in lon/lat; ``luoghi`` = [{nome, tipo, lat, lon}];
    ``edifici`` = [(lon, lat)] dei fabbricati (non capannoni né stalle): dove OSM non ha il landuse
    residenziale disegnato, l'abitato si ricava dalle case fitte; ``produttivo`` = aree industriali.
    ``zone_mie`` = zone disegnate a mano (già tolte dal confine): gli abitati attaccati sono il centro."""
    par = {**PARAMETRI, **(parametri or {})}
    pr = _Proiezione(confine.centroid.y)
    terr = pr.m(confine).buffer(0)
    chiusura = float(par["chiusura_m"])
    mie = unary_union([pr.m(z.geom) for z in zone_mie]) if zone_mie else None

    pts = []
    for l in luoghi:
        if l.get("tipo") not in RANGO or not l.get("nome"):
            continue
        p = pr.m(Point(l["lon"], l["lat"]))
        if terr.contains(p):
            pts.append({**l, "p": p, "rango": RANGO[l["tipo"]]})
    pts.sort(key=lambda l: (l["rango"], l["nome"]))
    paesi = [l for l in pts if l["rango"] <= RANGO["village"]]

    aree = [pr.m(a).buffer(0) for a in costruito]
    if edifici:
        import numpy as np
        r, st = float(par["edificio_m"]), float(par["striscia_m"])
        punti = [pr.m(Point(x, y)) for x, y in edifici]
        coppie = shapely.STRtree(punti).query(punti, predicate="dwithin", distance=float(par["fitto_raggio_m"]))
        vicini = np.bincount(coppie[0], minlength=len(punti))
        case = unary_union([p.buffer(r, 4) for p, n in zip(punti, vicini) if n >= par["fitto_min"]])
        case = case.buffer(-st).buffer(st)          # via le file di case lungo le strade di campagna
        if produttivo:
            case = case.difference(unary_union([pr.m(a).buffer(0) for a in produttivo]))
        aree += _poligoni(case.buffer(0))
    gia = unary_union(aree) if aree else Polygon()
    for l in paesi:                    # paese senza landuse disegnato su OSM: un cerchio attorno al punto
        r = par["raggio_senza_landuse_m"].get(l["tipo"])
        if r and gia.distance(l["p"]) > r:
            aree.append(l["p"].buffer(r))
    if not aree:
        return []
    abitato = unary_union(aree).buffer(chiusura).buffer(-chiusura).intersection(terr)
    # buchi piccoli (parchi, lotti vuoti) restano del paese
    abitato = unary_union([Polygon(p.exterior, [h for h in p.interiors if Polygon(h).area > par["buco_max_m2"]])
                           for p in _poligoni(abitato)])

    capoluogo = {_norm(comune), _norm(breve)}
    gruppi: dict[str, dict] = {}

    def aggiungi(nome, geom, centro):
        g = gruppi.setdefault(nome, {"pezzi": [], "centro": centro})
        g["pezzi"].append(geom)
        g["centro"] = g["centro"] or centro

    for comp in _poligoni(abitato):
        if comp.area < par["abitato_min_m2"]:
            continue
        vicino_mie = mie is not None and comp.distance(mie) < 100
        dentro = [l for l in paesi if comp.buffer(150).contains(l["p"])]
        if len(dentro) >= 2:
            # due paesi cresciuti insieme (es. capoluogo e frazione): si divide a metà strada
            celle = voronoi_diagram(unary_union([l["p"] for l in dentro]), envelope=comp.envelope.buffer(2000))
            for l in dentro:
                cella = next((c for c in celle.geoms if c.contains(l["p"])), None)
                if cella is not None:
                    aggiungi(l["nome"], comp.intersection(cella), _norm(l["nome"]) in capoluogo)
            continue
        if dentro:
            aggiungi(dentro[0]["nome"], comp, _norm(dentro[0]["nome"]) in capoluogo or vicino_mie)
            continue
        if vicino_mie:
            aggiungi(breve, comp, True)
            continue
        if comp.area < par["nucleo_min_m2"]:
            continue                   # borgo o gruppo di case senza un paese: campagna
        altri = [l for l in pts if comp.buffer(150).contains(l["p"])]
        if altri:
            nome = altri[0]["nome"]
        else:
            v = min(pts, key=lambda l: l["p"].distance(comp), default=None)
            nome = v["nome"] if v is not None and v["p"].distance(comp) < 1000 else f"{breve} abitato"
        aggiungi(nome, comp, _norm(nome) in capoluogo)

    strade_m = [pr.m(s) for s in strade]
    case_pt = [pr.m(Point(x, y)) for x, y in edifici or []]
    zone: list[Microzona] = []
    usati: set[str] = {z.nome for z in zone_mie or []}
    for nome, g in sorted(gruppi.items(), key=lambda t: -sum(p.area for p in t[1]["pezzi"])):
        geom = unary_union(g["pezzi"]).buffer(0)
        if geom.area < par["abitato_min_m2"]:
            continue
        contesto = "centro" if g["centro"] else "frazione"
        quart: list[str | None] = []
        etichetta = breve if g["centro"] else nome
        if geom.area > par["dividi_oltre_m2"]:
            pezzi = []
            for p in _taglia(geom, strade_m, par["zona_min_m2"]):
                # dove le strade non bastano (paesi con poche strade su OSM) si divide per gruppi di case
                pezzi += _spezza(p, case_pt, par["zona_min_m2"]) if p.area > 2.5 * par["zona_min_m2"] else [p]
            # da nord a sud, da ovest a est
            pezzi.sort(key=lambda p: (-round(p.centroid.y / 500), p.centroid.x))
            nomi = [f"{etichetta} {k}" for k in range(1, len(pezzi) + 1)] if len(pezzi) > 1 else [etichetta]
            if g["centro"] and par.get("quartieri") is not None:
                quart = _quartieri(pezzi, pts, par["quartieri"])
        else:
            pezzi, nomi = [geom], [etichetta]
        gruppo = [etichetta] * len(pezzi)
        if any(quart):
            # città grande: ogni zona porta il nome del suo quartiere, e il quartiere intero è il primo ripiego
            gruppo = [f"{breve} {q}" if q else etichetta for q in quart]
            quanti = {x: gruppo.count(x) for x in gruppo}
            conta: dict[str, int] = {}
            nomi = []
            for x in gruppo:
                conta[x] = conta.get(x, 0) + 1
                nomi.append(f"{x} {conta[x]}" if quanti[x] > 1 else x)
        for i, (n, p) in enumerate(zip(nomi, pezzi)):
            while n in usati:
                n += "b"
            usati.add(n)
            zone.append(Microzona(n, pr.deg(p).simplify(0.00003), {
                "fonte": FONTE, "comune": comune, "contesto": contesto, "abitato": gruppo[i],
                "area_m2": round(p.area), **({"quartiere": quart[i]} if i < len(quart) and quart[i] else {})}))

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
def scarica_osm(confine: Polygon) -> dict:
    """Aree residenziali, luoghi con nome e strade di quartiere nel riquadro del comune."""
    from .osm_zoning import ROAD_LEVELS, _relation_polygon, _ways_to_lines, overpass
    minx, miny, maxx, maxy = confine.bounds
    bbox = f"{miny},{minx},{maxy},{maxx}"
    q = f"""[out:json][timeout:170];
    (
      way["landuse"="residential"]({bbox});
      rel["landuse"="residential"]({bbox});
    );
    out geom;
    node["place"~"^(city|town|village|suburb|quarter|hamlet|neighbourhood|locality)$"]({bbox});
    out;
    (
      way["highway"~"^({ROAD_LEVELS['fine']}|residential)$"]({bbox});
      way["railway"="rail"]["service"!~"."]({bbox});
      way["waterway"~"^(river|canal)$"]({bbox});
    );
    out geom({bbox});"""
    data = overpass(q, tentativi=4)
    aree, luoghi, strade = [], [], []
    for el in data.get("elements", []):
        tags = el.get("tags", {})
        if el["type"] == "node":
            luoghi.append({"nome": tags.get("name"), "tipo": tags.get("place"),
                           "lat": round(el["lat"], 6), "lon": round(el["lon"], 6)})
        elif tags.get("landuse") == "residential":
            if el["type"] == "way":
                coords = [(g["lon"], g["lat"]) for g in el.get("geometry") or [] if g]
                p = Polygon(coords).buffer(0) if len(coords) >= 4 else None
            else:
                p = _relation_polygon(el)
            if p is not None and not p.is_empty:
                aree.append(p.buffer(0))
        else:
            # strade residenziali solo per tagliare: si tengono quelle lunghe (assi di quartiere)
            for l in _ways_to_lines([el]):
                if tags.get("highway") != "residential" or l.length > 0.004:
                    strade.append(l)
    return {"costruito": [mapping(shapely.set_precision(a, 1e-6)) for a in aree], "luoghi": luoghi,
            "strade": [mapping(shapely.set_precision(s, 1e-6)) for s in strade]}


ESCLUSI = ("industrial|warehouse|commercial|retail|office|barn|farm_auxiliary|greenhouse|shed|roof|hangar|"
           "garages|garage|carport|service|construction|ruins|stable|cowshed|sty|silo|storage_tank|"
           "transformer_tower|church|chapel|school|hospital|sports_hall|parking")


def scarica_edifici(confine: Polygon) -> dict:
    """Centro di ogni edificio (escluse costruzioni non abitative) e aree industriali."""
    from .osm_zoning import _relation_polygon, overpass
    minx, miny, maxx, maxy = confine.bounds
    bbox = f"{miny},{minx},{maxy},{maxx}"
    q = f"""[out:json][timeout:170];
    way["building"]["building"!~"^({ESCLUSI})$"]({bbox});
    out center;
    (
      way["landuse"="industrial"]({bbox});
      rel["landuse"="industrial"]({bbox});
    );
    out geom;"""
    data = overpass(q, tentativi=4)
    edifici, prod = [], []
    for el in data.get("elements", []):
        if "center" in el:
            edifici.append([round(el["center"]["lon"], 5), round(el["center"]["lat"], 5)])
        elif el["type"] == "way":
            coords = [(g["lon"], g["lat"]) for g in el.get("geometry") or [] if g]
            if len(coords) >= 4:
                prod.append(mapping(shapely.set_precision(Polygon(coords).buffer(0), 1e-6)))
        elif el["type"] == "relation":
            p = _relation_polygon(el)
            if p is not None:
                prod.append(mapping(shapely.set_precision(p.buffer(0), 1e-6)))
    return {"edifici": edifici, "produttivo": prod}


def abitati_hinterland(cfg: dict, rifai: bool = False, minuti: float = 30) -> list[str]:
    """Divide in centro / frazioni / campagna i comuni dell'hinterland che non lo sono ancora.
    Con ``rifai`` ridivide anche quelli già divisi, coi dati OSM salvati (senza scaricarli di nuovo)."""
    from ..config import resolve
    from ..territori import comuni_hinterland, file_zone, nome_breve, riquadro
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
        # le zone automatiche di prima si tengono da parte (per tornare indietro e per il confronto)
        copia = resolve(cfg, file_zone(c).replace("data/zone/", "data/zone/prima/"))
        if not copia.exists():
            MicrozoneSet([z for z in zs.zone if z.props.get("fonte") == "osm_auto"]).save(copia)
        dati_osm = Path(resolve(cfg, file_zone(c).replace("data/zone/", "data/zone/osm/")))
        scaricati = not dati_osm.exists()
        try:
            if not scaricati:
                d = json.loads(dati_osm.read_text(encoding="utf-8"))
            else:
                confine = fetch_comune_boundary(c.get("nome_osm", c["nome"]), None, riquadro(c))
                d = {"confine": mapping(shapely.set_precision(confine, 1e-6)), **scarica_osm(confine)}
                dati_osm.parent.mkdir(parents=True, exist_ok=True)
                dati_osm.write_text(json.dumps(d, separators=(",", ":")), encoding="utf-8")
            if "edifici" not in d:
                d.update(scarica_edifici(shape(d["confine"]).buffer(0)))
                dati_osm.write_text(json.dumps(d, separators=(",", ":")), encoding="utf-8")
                scaricati = True
        except Exception as e:  # noqa: BLE001 - un comune che non riesce non ferma gli altri
            righe.append(f"{c['nome']}: non diviso ({e}); si riprova al prossimo giro")
            if "non raggiungibile" in str(e):
                break
            continue
        # le frazioni scritte in config (controllo_zona.frazioni) contano come paesi anche se su OSM
        # sono segnate come semplici località (es. Marcellise)
        note = {_norm(n) for n in ((cfg.get("controllo_zona") or {}).get("frazioni") or {}).get(c["nome"], [])}
        luoghi = [{**l, "tipo": "village"} if _norm(l.get("nome") or "") in note and
                  RANGO.get(l.get("tipo"), 9) > RANGO["village"] else l for l in d["luoghi"]]
        confine = shape(d["confine"]).buffer(0)
        if mie:
            confine = confine.difference(unary_union([z.geom for z in mie])).buffer(0)
        nuove = dividi_comune(confine, [shape(a) for a in d["costruito"]], luoghi,
                              [shape(s) for s in d["strade"]], c["nome"], nome_breve(c),
                              c.get("abitati_parametri"), mie, d.get("edifici"),
                              [shape(a) for a in d.get("produttivo", [])])
        if not nuove:
            righe.append(f"{c['nome']}: nessuna area costruita trovata su OpenStreetMap, zone lasciate com'erano")
            continue
        for z in mie:
            z.props.setdefault("contesto", "centro")
            z.props.setdefault("abitato", nome_breve(c))
        MicrozoneSet(mie + nuove).save(path)
        n_centro = sum(1 for z in nuove if z.props["contesto"] == "centro") + len(mie)
        fraz = sorted({z.props["abitato"] for z in nuove if z.props["contesto"] == "frazione"})
        righe.append(f"{c['nome']}: {n_centro} zone nel centro, {len(fraz)} frazioni ({', '.join(fraz)}), "
                     f"campagna a parte")
        if scaricati:
            time.sleep(5)                 # gentilezza verso i server Overpass
    return righe


def file_produttive(cfg: dict) -> Path:
    """Aree industriali del comune principale (gli altri comuni le hanno nei loro dati OSM)."""
    from ..config import resolve
    from ..territori import principale, slug
    return Path(resolve(cfg, f"data/zone/osm/{slug(principale(cfg), '_')}_produttive.geojson"))


def scarica_produttive(cfg: dict) -> str:
    """Una volta sola: aree industriali (landuse=industrial) attorno alle microzone del comune principale.
    Servono a riconoscere negozi e uffici in zona industriale, dove il cambio d'uso in casa non si fa."""
    from ..config import resolve
    from .osm_zoning import _relation_polygon, overpass
    dest = file_produttive(cfg)
    if dest.exists():
        return "aree industriali del comune principale: già presenti"
    zone = MicrozoneSet.load(resolve(cfg, cfg["microzone"]["file"])).zone
    if not zone:
        return "aree industriali: mancano le microzone del comune principale"
    minx, miny, maxx, maxy = unary_union([z.geom for z in zone]).bounds
    bbox = f"{miny},{minx},{maxy},{maxx}"
    try:
        data = overpass(f"""[out:json][timeout:170];
    (
      way["landuse"="industrial"]({bbox});
      rel["landuse"="industrial"]({bbox});
    );
    out geom;""", tentativi=4)
    except RuntimeError as e:
        return f"aree industriali non scaricate ({e}); si riprova al prossimo giro"
    prod = []
    for el in data.get("elements", []):
        if el["type"] == "relation":
            p = _relation_polygon(el)
        else:
            coords = [(g["lon"], g["lat"]) for g in el.get("geometry") or [] if g]
            p = Polygon(coords) if len(coords) >= 4 else None
        if p is not None and not p.is_empty:
            prod.append(mapping(shapely.set_precision(p.buffer(0), 1e-6)))
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps({"produttivo": prod}, separators=(",", ":")), encoding="utf-8")
    return f"aree industriali del comune principale: {len(prod)}"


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

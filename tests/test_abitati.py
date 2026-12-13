"""Zone dei comuni vicini divise per contesto: centro, frazioni, campagna."""
from shapely.geometry import LineString, box

from scout.geo.abitati import dividi_comune
from scout.geo.microzones import Microzona, MicrozoneSet

# un grado di lon a 45,4° ~ 78 km, di lat ~ 110,5 km: 0,01° lon ~ 780 m, 0,01° lat ~ 1,1 km
CONFINE = box(10.90, 45.40, 10.97, 45.45)                     # ~5,5 x 5,5 km
_PRIMA = [Microzona("Paese m1", box(10.90, 45.40, 10.935, 45.425)),
         Microzona("Paese m2", box(10.935, 45.40, 10.97, 45.425)),
         Microzona("Paese m3", box(10.90, 45.425, 10.935, 45.45)),
         Microzona("Paese m4", box(10.935, 45.425, 10.97, 45.45))]
CENTRO = box(10.925, 45.415, 10.945, 45.432)                 # ~1,5 x 1,9 km, a cavallo delle 4 zone
FRAZIONE = box(10.952, 45.440, 10.962, 45.446)                # ~780 x 660 m nell'angolo
CORTE = box(10.905, 45.405, 10.906, 45.4058)                  # una corte isolata di ~80 x 90 m
LUOGHI = [{"nome": "Paese", "tipo": "town", "lat": 45.424, "lon": 10.934},
          {"nome": "Frazionetta", "tipo": "village", "lat": 45.443, "lon": 10.957},
          {"nome": "Corte Bassa", "tipo": "hamlet", "lat": 45.4054, "lon": 10.9055},
          {"nome": "Fuori", "tipo": "village", "lat": 45.50, "lon": 11.20}]


# strade di quartiere che tagliano il centro in 4
STRADE = [LineString([(10.935, 45.40), (10.935, 45.45)]), LineString([(10.90, 45.424), (10.97, 45.424)])]


def _zone(**kw):
    return dividi_comune(CONFINE, kw.pop("costruito", [CENTRO, FRAZIONE, CORTE]), kw.pop("luoghi", LUOGHI),
                         STRADE, "Paese", "Paese", **kw)


def test_centro_frazione_campagna():
    zone = _zone()
    per = {z.nome: z for z in zone}
    centro = [z for z in zone if z.props["contesto"] == "centro"]
    # il centro (2,8 km²) si taglia con le strade di quartiere, solo nella parte costruita
    assert len(centro) >= 4 and all(z.nome.startswith("Paese ") for z in centro)
    assert all(z.props["area_m2"] < 900_000 for z in centro)
    assert all(z.props["abitato"] == "Paese" for z in centro)
    assert abs(sum(z.geom.area for z in centro) - CENTRO.area) / CENTRO.area < 0.02
    # la frazione piccola è una zona sola col suo nome
    assert per["Frazionetta"].props["contesto"] == "frazione"
    # tutto il resto (anche la corte isolata) è campagna, una zona per comune
    camp = per["Paese campagna"]
    assert camp.props["contesto"] == "campagna"
    assert camp.geom.contains(CORTE.centroid)
    tot = sum(z.geom.area for z in zone)
    assert abs(tot - CONFINE.area) / CONFINE.area < 0.02
    ms = MicrozoneSet(zone)
    assert ms.assign(45.430, 10.930) != ms.assign(45.418, 10.940)
    assert {ms.assign(45.430, 10.930), ms.assign(45.418, 10.940)} <= {z.nome for z in centro}
    assert ms.assign(45.443, 10.957) == "Frazionetta"
    assert ms.assign(45.4054, 10.9055) == "Paese campagna"
    assert ms.assign(45.445, 10.91) == "Paese campagna"


def test_due_paesi_attaccati_si_dividono():
    attaccati = [CENTRO, box(10.945, 45.415, 10.960, 45.432)]   # la frazione è cresciuta fino al centro
    luoghi = LUOGHI + [{"nome": "Borgonuovo", "tipo": "village", "lat": 45.424, "lon": 10.955}]
    ms = MicrozoneSet(_zone(costruito=attaccati, luoghi=luoghi))
    assert ms.assign(45.424, 10.957).startswith("Borgonuovo")
    assert ms.assign(45.424, 10.930).startswith("Paese ") and "campagna" not in ms.assign(45.424, 10.930)


def test_paese_senza_aree_disegnate():
    # su OSM manca il landuse della frazione: si usa un cerchio attorno al punto del paese
    assert MicrozoneSet(_zone(costruito=[CENTRO])).assign(45.443, 10.957) == "Frazionetta"


def test_gruppo_di_case_senza_paese_e_campagna():
    # 10 ettari di case con solo un nome di località (hamlet): borgo in campagna, non frazione
    borgo = box(10.91, 45.441, 10.914, 45.4435)
    luoghi = LUOGHI + [{"nome": "Corte Alta", "tipo": "hamlet", "lat": 45.442, "lon": 10.912}]
    assert MicrozoneSet(_zone(costruito=[CENTRO, borgo], luoghi=luoghi)).assign(45.442, 10.912) == "Paese campagna"


def test_attaccato_alle_zone_disegnate_a_mano_e_centro():
    mia = Microzona("1 SGL", box(10.92, 45.41, 10.925, 45.432), {})
    zone = _zone(costruito=[CENTRO], luoghi=[], zone_mie=[mia])
    assert all(z.props["contesto"] in ("centro", "campagna") for z in zone)


def test_salva_e_ricarica(tmp_path):
    MicrozoneSet(_zone()).save(tmp_path / "z.geojson")
    zs = MicrozoneSet.load(tmp_path / "z.geojson")
    assert {z.props["contesto"] for z in zs.zone} == {"centro", "frazione", "campagna"}


def test_paese_ricavato_dalle_case_e_file_lungo_la_strada():
    # su OSM manca il landuse: 20 x 20 case ogni 30 m (paese) e 30 case in fila lungo una strada
    paese = [(10.950 + i * 0.0004, 45.405 + j * 0.00027) for i in range(20) for j in range(20)]
    fila = [(10.905 + i * 0.0006, 45.445) for i in range(30)]
    luoghi = LUOGHI + [{"nome": "Casette", "tipo": "hamlet", "lat": 45.4076, "lon": 10.954}]
    ms = MicrozoneSet(_zone(costruito=[CENTRO], luoghi=luoghi, edifici=paese + fila))
    assert ms.assign(45.4076, 10.954) == "Casette"                  # 24 ettari di case fitte: frazione
    assert ms.assign(45.445, 10.911) == "Paese campagna"            # case in fila: campagna

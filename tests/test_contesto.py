"""Rustici e case isolate dei comuni vicini: confrontati con la campagna, non col centro del paese."""
import pandas as pd
from shapely.geometry import box

from scout.analysis import analizza
from scout.contesto import applica, motivo_campagna
from scout.geo.microzones import Microzona, MicrozoneSet
from scout.models import Listing


def L(i, **kw):
    return Listing(source="t", source_id=str(i), **kw)


def test_parole_da_campagna():
    assert motivo_campagna(L(1, tipologia="Rustico, casale, corte")) == "rustico"
    assert motivo_campagna(L(2, titolo="Casale da ristrutturare a Stallavena")) == "casale"
    assert motivo_campagna(L(3, descrizione="Casa singola in aperta campagna con 2000 mq di terreno")) == "aperta campagna"
    assert motivo_campagna(L(4, titolo="Villa con rustico adiacente")) is None
    assert motivo_campagna(L(5, titolo="Trilocale in centro", descrizione="vicino ai servizi")) is None


ZONE = MicrozoneSet([
    Microzona("Paese m1", box(0, 0, 1, 1), {"comune": "Paese", "contesto": "centro", "abitato": "Paese"}),
    Microzona("Frazionetta", box(1, 0, 2, 1), {"comune": "Paese", "contesto": "frazione", "abitato": "Frazionetta"}),
    Microzona("Paese campagna", box(2, 0, 3, 1), {"comune": "Paese", "contesto": "campagna", "abitato": "Paese campagna"}),
    Microzona("Verona m1", box(5, 5, 6, 6), {"comune": "Verona"}),
])


def test_rustico_spostato_in_campagna():
    ls = [L(1, microzona="Paese m1", tipologia="Rustico"), L(2, microzona="Paese m1", titolo="Trilocale"),
          L(3, microzona="Verona m1", tipologia="Rustico")]
    ctx = applica(ls, ZONE)
    assert ls[0].microzona == "Paese campagna" and ctx["t:1"]["contesto"] == "campagna"
    assert any(f.startswith("in campagna") for f in ls[0].flags)
    assert ls[1].microzona == "Paese m1" and ctx["t:2"] == {"contesto": "centro", "abitato": "Paese"}
    assert ls[2].microzona == "Verona m1" and "t:3" not in ctx         # Verona: zone senza contesto


def test_mediana_di_ripiego_mai_centro_con_campagna():
    righe = []
    for i, (zona, ctx, ab, pmq) in enumerate([("Paese m1", "centro", "Paese", 3000)] * 4 +
                                             [("Paese m2", "centro", "Paese", 2800)] * 1 +
                                             [("Paese campagna", "campagna", "Paese campagna", 1200)] * 2 +
                                             [("Altro campagna", "campagna", "Altro campagna", 1400)] * 2):
        righe.append({"uid": f"t:{i}", "microzona": zona, "contesto": ctx, "abitato": ab, "comune": "Paese",
                      "prezzo": pmq * 80, "mq": 80, "first_seen": "2026-12-01", "removed_at": None,
                      "prezzo_iniziale": pmq * 80, "attivo": 1, "stato": None, "piano": None, "ascensore": None})
    df, _ = analizza(pd.DataFrame(righe), {"analisi": {"min_campione": 3}})
    r = df.set_index("uid")
    # zona del centro con 1 annuncio: si usa tutto il capoluogo, non la campagna
    assert r.loc["t:4", "base_confronto"].startswith("Paese intero")
    assert abs(r.loc["t:4", "riferimento_mq"] - 3000) < 1
    # campagna con 2 annunci: si usa la campagna di tutti i comuni vicini
    assert r.loc["t:5", "base_confronto"].startswith("campagna dei comuni vicini")
    assert 1200 <= r.loc["t:5", "riferimento_mq"] <= 1400

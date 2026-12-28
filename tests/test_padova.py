import json

from scout import padova


def _ad(sid, **kw):
    a = {"urn": f"id:ad:{sid}:list:1", "subject": kw.get("titolo", "Negozio in centro"), "body": kw.get("body", ""),
         "date": "2026-12-01 10:00:00", "urls": {"default": f"https://www.subito.it/{sid}.htm"},
         "advertiser": {"company": kw.get("company", False), "type": kw.get("type", 0), "name": kw.get("nome", "")},
         "geo": {"town": {"value": kw.get("comune", "Padova")}},
         "features": {"/office_type": {"values": [{"value": kw.get("tipo", "Negozio")}]},
                      "/price": {"values": [{"key": str(kw.get("prezzo", 100000))}]},
                      "/size": {"values": [{"key": str(kw.get("mq", 80))}]}}}
    return a


def test_comune_accenti():
    assert padova.comune("Ponte San Nicolo'") == "Ponte San Nicolò"
    assert padova.comune("Masera' di Padova") == "Maserà di Padova"


def test_classifica_filtri():
    ads = {"1": _ad("1"), "2": _ad("2", company=True, type=1, nome="Agenzia Immobiliare X"),
           "3": _ad("3", tipo="Capannone"), "4": _ad("4", comune="Este"), "5": _ad("5", prezzo=600),
           "6": _ad("6", titolo="Cedesi bar avviato", body="ottimo fatturato"),
           "7": _ad("7", titolo="Bar con muri", body="cedesi attività, vendita compresi i muri")}
    imm, att, scarti = padova.classifica(ads)
    assert {v["id"] for v in imm} == {"s1", "s7"}
    assert [v["id"] for v in att] == ["s6"]
    assert scarti["agenzia"] == 1 and scarti["fuori Padova e hinterland"] == 1


def test_stato_nuovi_ribassi_usciti():
    v = lambda sid, prezzo: {"id": sid, "titolo": "t", "comune": "Padova", "url": "u", "cat": "imm",  # noqa: E731
                             "prezzo": prezzo, "data": "2026-12-01"}
    stato = {}
    padova.aggiorna_stato(stato, [v("s1", 100000), v("s2", 50000)], {"1", "2"}, True, "2026-12-20")
    oggi = [v("s1", 90000), v("s3", 70000)]
    padova.aggiorna_stato(stato, oggi, {"1", "3"}, True, "2026-12-21")
    assert oggi[0]["ribasso"] == 10 and oggi[0]["prezzo_prima"] == 100000 and oggi[0]["ribasso_dal"] == "2026-12-21"
    assert oggi[1]["nuovo"] and not oggi[0].get("nuovo")
    assert oggi[0]["giorni"] == 20
    assert stato["annunci"]["s2"]["uscito"] == "2026-12-21"
    assert [u["url"] for u in padova.usciti(stato, "2026-12-21")] == ["u"]
    # lettura incompleta: nessuno risulta uscito
    padova.aggiorna_stato(stato, [v("s1", 90000)], {"1"}, False, "2026-12-22")
    assert "uscito" not in stato["annunci"]["s3"]


def test_cifra_e_pagina(tmp_path):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = priv.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    b = padova.cifra({"items": [1]}, pem)
    assert set(b) == {"k", "i", "c"}
    p = tmp_path / "index.html"
    p.write_text('<script>\nconst DATI = {};\nconst PORTALI = {"x":1};\n</script>', encoding="utf-8")
    padova.scrivi_pagina(p, b)
    padova.scrivi_pagina(p, b)          # il segnaposto resta sostituibile
    t = p.read_text(encoding="utf-8")
    assert json.dumps(b) in t and 'const PORTALI = {"x":1};' in t


def test_agedicase_solo_vendita_nei_comuni():
    from scout import padova_agenzie
    card = ('<div class="item-listing-wrap"><a class="hz-label">{lab}</a><span class="price">{p}</span>'
            '<h2 class="item-title"><a href="https://agedicase.it/proprieta/{s}/">{t}</a></h2><address>{a}</address>'
            '<li class="h-type">{ty}</li><li class="h-area">80 m²</li></div>')
    html = "".join(card.format(**c) for c in [
        dict(lab="In vendita", p="€680.000,00", s="a", t="PADOVA – VENDESI MURI DI NEGOZIO", a="Centro Storico, Padova", ty="Negozio, Commerciale"),
        dict(lab="In affitto", p="€850,00", s="b", t="PADOVA – NEGOZIO", a="Padova", ty="Negozio, Commerciale"),
        dict(lab="In vendita", p="€650.000,00", s="c", t="USCITA AUTOSTRADALE VICENZA OVEST", a="Vicenza", ty="Negozio, Commerciale"),
        dict(lab="In vendita", p="€150.000,00", s="d", t="PADOVA – GARAGE PER 5 AUTO", a="Padova", ty="Commerciale"),
        dict(lab="In vendita", p="€210.000,00", s="e", t="ALBIGNASEGO – UFFICIO", a="Albignasego", ty="Ufficio, Commerciale"),
    ])
    v = padova_agenzie.agedicase_elenco(html, padova.COMUNI)
    assert [(x["id"], x["comune"], x["tipo"], x["prezzo"]) for x in v] == [
        ("agedicase:a", "Padova", "Negozio", 680000.0), ("agedicase:e", "Albignasego", "Ufficio", 210000.0)]

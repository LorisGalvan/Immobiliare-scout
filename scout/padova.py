"""Negozi e uffici in vendita da privati a Padova e hinterland: pagina ``padova/`` del sito.

Elenco per un cliente di Loris che cerca venditori privati a cui proporre un mandato di vendita.
Ogni giorno, nel giro gratuito, si legge Subito (categoria Uffici e locali commerciali, provincia
di Padova) e si tengono solo privati e società che non sono agenzie, solo negozi e uffici (niente
capannoni, laboratori, magazzini), solo Padova e i comuni vicini. Le cessioni di attività senza
muri vanno in un elenco a parte.

La pagina è pubblica ma i dati sono cifrati: il bot cifra con una chiave pubblica
(``data/padova/chiave_pubblica.pem``), la chiave privata sta nella pagina cifrata con la password
scelta da Loris. Il bot quindi non conosce la password e non serve nessun segreto.

Nel progetto (pubblico) restano solo dati già pubblici degli annunci: ``data/padova/stato.json``
(quando un annuncio è comparso, prezzi visti, usciti) e ``geocache.json`` (indirizzi -> coordinate).
Gli annunci di Idealista e Immobiliare.it del giro Apify del 17/12/2026 sono un blocco cifrato fisso
dentro la pagina (``PORTALI``): il giro gratuito non li aggiorna.
"""
from __future__ import annotations

import base64
import collections
import datetime as dt
import json
import logging
import math
import os
import re
import statistics
import time
from pathlib import Path

import requests

from .geo.geocode import NOMINATIM, estrai_indirizzo
from .scrapers.base import BloccatoError, next_data, walk

log = logging.getLogger(__name__)

URL = "https://www.subito.it/annunci-veneto/vendita/uffici-locali-commerciali/padova/"
CARTELLA = Path("data/padova")
PAGINA = Path("web/extra/padova/index.html")
GIORNI_USCITI = 30          # gli usciti restano visibili nella pagina per un mese

# Padova e comuni della prima e seconda cintura (nomi come li scrive Subito, con l'accento)
COMUNI = {
    "Padova", "Abano Terme", "Albignasego", "Cadoneghe", "Vigonza", "Noventa Padovana", "Ponte San Nicolò",
    "Rubano", "Selvazzano Dentro", "Limena", "Saonara", "Casalserugo", "Maserà di Padova", "Legnaro",
    "Vigodarzere", "Mestrino", "Villafranca Padovana", "Teolo", "Montegrotto Terme", "Due Carrare",
    "Curtarolo", "Campodarsego", "Saccolongo", "Cervarese Santa Croce", "Veggiano", "Polverara", "Torreglia",
    "Brugine", "Sant'Angelo di Piove di Sacco", "Piove di Sacco", "Camposampiero",
    "Villanova di Camposampiero", "San Giorgio delle Pertiche", "Stra",
}
TIPI_NO = {"Capannone", "Laboratorio", "Magazzino"}

AG_NOME = re.compile(
    r"immobil|agenzi|intermediaz|remax|re/max|gabetti|tecnocasa|tecnorete|broker|industriale|aste|asta|gobid|"
    r"piazzaffari|mediocasa|consulenze|casa per casa|bar casa|soluzioni commerciali|studio tre|epos casa|"
    r"nova domus|veneto case|abitare|la tua casa|internamente|kira|sviluppo rete|accord|fenixgroup|ms immobili|"
    r"4c |sole srl|^(conselve|monselice|albignasego|rubano|padova centro|selvazzano dentro|villatora|"
    r"piove di sacco|abano terme|este|montagnana|bassano del grappa)$", re.I)
AG_TESTO = re.compile(
    r"nostra agenzia|la nostra (proposta|offerta)|provvigion|compenso (di|per la) mediazione|mediazione|"
    r"vi proponiamo|proponiamo in vendita|offriamo in vendita|rif\.?\s*(n|annuncio|imm)|codice annuncio|"
    r"classe energetica .{0,40}ape in fase|per info.{0,30}(agenzia|ufficio)|agenzia immobiliare|riferimento:\s*\w+",
    re.I)
NO_AG = re.compile(r"no agenzi|astenersi agenzi|no perditempo e agenzi|agenzie astenersi|no intermediari", re.I)
ATTIVITA = re.compile(
    r"cessione|ced(e|o)si|avviat|avviament|licenza|tabacc|fatturato|subentro|\bbar\b|caffetteria|pizzeria|"
    r"ristorante|gelateria|estetic|parrucch|take ?a?way|gastronomia|in gestione|arredamento|attivit[aà]|"
    r"macelleria|ottica|edicola|lavanderia|pizza|kebab|ristor|trattoria|osteria|paninoteca|piadineria|sushi", re.I)
CESSIONE = re.compile(r"cessione|ced(e|o)si|avviament|fatturato|licenza|subentro", re.I)
MURI = re.compile(r"\bmuri\b|compres[oa] (l'|l )?immobile|con immobile|immobile di propriet", re.I)
POSTO = re.compile(r"postazione|stanza in studio|scrivania|coworking", re.I)
TEL = re.compile(r"(?<!\d)(3\d{2}[\s.\-/]?\d{3}[\s.\-/]?\d{3,4}|0\d{1,3}[\s.\-/]?\d{5,8})(?!\d)")
SOCIETA = re.compile(r"s\.?r\.?l|s\.?n\.?c|s\.?a\.?s|s\.?p\.?a|srls|costruzion", re.I)


def comune(nome: str) -> str:
    """Subito scrive gli accenti con l'apostrofo: Ponte San Nicolo' -> Ponte San Nicolò."""
    return re.sub(r"([aeiou])'$", lambda m: {"a": "à", "e": "è", "i": "ì", "o": "ò", "u": "ù"}[m.group(1)],
                  re.sub(r"([aeiou])' ", lambda m: {"a": "à ", "e": "è ", "i": "ì ", "o": "ò ", "u": "ù "}[m.group(1)],
                         (nome or "").strip()))


def _num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _feat(a: dict, chiave: str, campo: str = "key"):
    v = ((a.get("features") or {}).get(chiave) or {}).get("values") or [{}]
    return v[0].get(campo)


# ------------------------------------------------------------------ lettura
def annunci_pagina(html: str) -> tuple[list[dict], int | None]:
    data = next_data(html)
    if not data:
        return [], None
    out, tot = [], None
    for d in walk(data):
        if isinstance(d.get("totalPages"), int):
            tot = d["totalPages"]
        if isinstance(d.get("urn"), str) and "features" in d and "subject" in d:
            out.append(d)
    return out, tot


def leggi_subito(client, max_pagine: int = 60) -> tuple[dict[str, dict], bool]:
    """Tutti gli annunci della provincia: ({id: annuncio grezzo}, lettura completa?)."""
    ads, pag, tot = {}, 1, None
    while pag <= max_pagine and (tot is None or pag <= tot):
        try:
            r = client.get(URL + (f"?o={pag}" if pag > 1 else ""))
        except (BloccatoError, PermissionError, RuntimeError) as e:
            log.error("Padova, Subito pagina %d: %s", pag, e)
            return ads, False
        righe, t = annunci_pagina(r.text)
        tot = t or tot
        log.info("Padova, Subito pagina %d/%s: %d annunci", pag, tot, len(righe))
        if not righe:
            return ads, pag > (tot or 0)
        for a in righe:
            ads[a["urn"].split(":")[2]] = a
        pag += 1
    return ads, tot is not None and pag > tot


# ------------------------------------------------------------------ classificazione
def classifica(ads: dict[str, dict]) -> tuple[list[dict], list[dict], collections.Counter]:
    """-> (immobili, cessioni di attività, motivi di scarto)."""
    righe = []
    tel_n, tel_ag = collections.Counter(), set()
    for sid, a in ads.items():
        adv = a.get("advertiser") or {}
        nome = (adv.get("name") or adv.get("shopName") or "").strip()
        body, tit = a.get("body") or "", (a.get("subject") or "").strip()
        tels = {re.sub(r"\D", "", t) for t in TEL.findall(body + " " + tit)}
        azienda = bool(adv.get("company"))
        agenzia = azienda and bool((adv.get("type") == 1 and (not nome or AG_NOME.search(nome))) or AG_NOME.search(nome)
                                   or (AG_TESTO.search(body) and not NO_AG.search(body)))
        for t in tels:
            tel_n[t] += 1
            if agenzia:
                tel_ag.add(t)
        righe.append((sid, a, nome, body, tit, tels, azienda, agenzia))
    imm, att, scarti = [], [], collections.Counter()
    for sid, a, nome, body, tit, tels, azienda, agenzia in righe:
        com = comune(((a.get("geo") or {}).get("town") or {}).get("value", ""))
        tipo = _feat(a, "/office_type", "value")
        if com not in COMUNI:
            scarti["fuori Padova e hinterland"] += 1
            continue
        if tipo in TIPI_NO:
            scarti["capannone, laboratorio o magazzino"] += 1
            continue
        if agenzia:
            scarti["agenzia"] += 1
            continue
        prezzo, mq = _num(_feat(a, "/price")), _num(_feat(a, "/size"))
        testo = tit + " " + body
        if POSTO.search(testo) or (prezzo and prezzo < 10000):
            scarti["affitto, postazione o prezzo da affitto"] += 1
            continue
        inserz = ("Società" if SOCIETA.search(nome) else "Privato") if azienda else "Privato"
        if any(t in tel_ag or tel_n[t] >= 3 for t in tels) or (AG_TESTO.search(body) and not NO_AG.search(body)):
            inserz += " (da verificare)"
        mp = (a.get("geo") or {}).get("map") or {}
        imgs = a.get("images") or []
        voce = dict(
            id="s" + sid, fonte="Subito", url=(a.get("urls") or {}).get("default", ""), titolo=tit,
            desc=re.sub(r"\s+", " ", body)[:700], comune=com,
            tipo="Ufficio" if tipo == "Ufficio" else "Negozio", prezzo=prezzo, mq=mq,
            data=(a.get("date") or "")[:10] or None, inserz=inserz,
            noag=bool(NO_AG.search(testo)) or _feat(a, "/nosalesman") == "1",
            lat=_num(mp.get("latitude")), lon=_num(mp.get("longitude")),
            img=imgs[0]["cdnBaseUrl"] + "?rule=gallery-desktop-1x-auto" if imgs and imgs[0].get("cdnBaseUrl") else None,
            indirizzo=estrai_indirizzo(tit) or estrai_indirizzo(body),
        )
        cessione = ATTIVITA.search(tit) or (ATTIVITA.search(body) and CESSIONE.search(body))
        (att if cessione and not MURI.search(testo) else imm).append(voce)
    return imm, att, scarti


# ------------------------------------------------------------------ posizione
class Geo:
    """Nominatim con una cache JSON nel progetto (indirizzi pubblici degli annunci)."""

    def __init__(self, file: Path):
        self.file = file
        self.cache = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
        self._ultimo = 0.0

    def cerca(self, q: str, comune_ok: bool = False):
        k = q.lower()
        if k in self.cache:
            return self.cache[k]
        attesa = 1.2 - (time.time() - self._ultimo)
        if attesa > 0:
            time.sleep(attesa)
        self._ultimo = time.time()
        try:
            r = requests.get(NOMINATIM, params={"q": q, "format": "json", "limit": 1, "countrycodes": "it"},
                             headers={"User-Agent": "immobiliare-scout/1.0 (github)"}, timeout=20)
            r.raise_for_status()
            d = r.json()
        except (requests.RequestException, ValueError) as e:
            log.warning("Padova: indirizzo non trovato per %r (%s)", q, e)
            return None                      # errore di rete: non si salva, si riprova domani
        res = None
        if d and (comune_ok or d[0].get("addresstype") not in ("city", "town", "village", "municipality", "county")):
            res = [round(float(d[0]["lat"]), 6), round(float(d[0]["lon"]), 6)]
        self.cache[k] = res
        return res

    def salva(self):
        self.file.write_text(json.dumps(self.cache, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")


def posiziona(voci: list[dict], geo: Geo):
    """Coordinate di Subito, altrimenti indirizzo nel testo, altrimenti il centro del comune (spostato di poco,
    sempre uguale per lo stesso annuncio, così i punti dello stesso comune non si sovrappongono)."""
    for v in voci:
        if v["lat"]:
            v["pos"] = "indirizzo"
            continue
        p = geo.cerca(f"{v['indirizzo']}, {v['comune']}, Padova") if v.get("indirizzo") else None
        if p:
            v["lat"], v["lon"], v["pos"] = p[0], p[1], "indirizzo"
            continue
        c = geo.cerca(f"{v['comune']}, Padova, Veneto", comune_ok=True)
        if c:
            h = sum(map(ord, v["id"]))
            v["lat"], v["lon"], v["pos"] = c[0] + (h % 9 - 4) * 0.001, c[1] + (h // 9 % 11 - 5) * 0.001, "comune"


# ------------------------------------------------------------------ medie di zona
def pool_medie(ads: dict[str, dict]) -> list[dict]:
    """€/mq di tutti gli annunci di vendita (anche agenzie) di Padova e hinterland, più quelli dei portali
    del giro Apify (``data/padova/pool_portali.json``)."""
    pool = []
    for sid, a in ads.items():
        tipo = _feat(a, "/office_type", "value")
        com = comune(((a.get("geo") or {}).get("town") or {}).get("value", ""))
        prezzo, mq = _num(_feat(a, "/price")), _num(_feat(a, "/size"))
        if tipo in TIPI_NO or com not in COMUNI or not prezzo or not mq or prezzo < 15000 or mq < 10:
            continue
        mp = (a.get("geo") or {}).get("map") or {}
        pool.append(dict(k="s" + sid, c=com, g="Ufficio" if tipo == "Ufficio" else "Negozio", e=prezzo / mq,
                         lat=_num(mp.get("latitude")), lon=_num(mp.get("longitude"))))
    f = CARTELLA / "pool_portali.json"
    if f.exists():
        pool += json.loads(f.read_text(encoding="utf-8"))
    return pool


def _dist_km(a, b, c, d):
    return math.hypot((a - c) * 111, (b - d) * 111 * math.cos(math.radians(45.4)))


def media_zona(v: dict, pool: list[dict]):
    """Mediana €/mq dello stesso tipo: entro 1,2 km se la posizione è precisa, poi il comune, poi Padova o
    hinterland. -> (mediana, etichetta, numero di annunci)."""
    g, k = v["tipo"], v["id"]
    if v.get("pos") == "indirizzo" and v.get("lat"):
        e = [p["e"] for p in pool if p["g"] == g and p["k"] != k and p.get("lat")
             and _dist_km(v["lat"], v["lon"], p["lat"], p["lon"]) <= 1.2]
        if len(e) >= 6:
            return statistics.median(e), "entro 1,2 km", len(e)
    e = [p["e"] for p in pool if p["g"] == g and p["c"] == v["comune"] and p["k"] != k]
    if len(e) >= 5:
        return statistics.median(e), f"comune di {v['comune']}", len(e)
    pd = v["comune"] == "Padova"
    e = [p["e"] for p in pool if p["g"] == g and (p["c"] == "Padova") == pd]
    return (statistics.median(e), "Padova" if pd else "hinterland", len(e)) if e else (None, None, 0)


# ------------------------------------------------------------------ storico (nuovi, ribassi, usciti)
def aggiorna_stato(stato: dict, voci: list[dict], visti: set[str], completa: bool, oggi: str) -> dict:
    """Aggiorna ``stato`` e aggiunge a ogni voce primo giorno visto, ribasso e se è nuova di oggi.
    ``visti``: tutti gli id letti oggi su Subito (anche quelli scartati), per non dare per uscito un annuncio
    che è solo cambiato di categoria. Gli usciti si segnano solo dopo una lettura completa."""
    ann = stato.setdefault("annunci", {})
    prima_volta = not ann
    for v in voci:
        s = ann.setdefault(v["id"], {"primo": oggi, "prezzi": []})
        s.pop("uscito", None)
        s["ultimo"] = oggi
        s.update(t=v["titolo"][:120], c=v["comune"], u=v["url"], cat=v["cat"])
        if v.get("prezzo") and (not s["prezzi"] or s["prezzi"][-1][1] != v["prezzo"]):
            s["prezzi"].append([oggi, v["prezzo"]])
        primo = min(filter(None, [s["primo"], v.get("data")]))
        v["giorni"] = (dt.date.fromisoformat(oggi) - dt.date.fromisoformat(primo)).days
        v["nuovo"] = s["primo"] == oggi and not prima_volta
        massimo = max((p for _, p in s["prezzi"]), default=None)
        if v.get("prezzo") and massimo and v["prezzo"] < massimo:
            v["prezzo_prima"] = massimo
            v["ribasso"] = round((1 - v["prezzo"] / massimo) * 100)
            v["ribasso_dal"] = next(d for d, p in reversed(s["prezzi"]) if p == v["prezzo"])
    if completa:
        oggi_ids = {v["id"] for v in voci}
        for k, s in ann.items():
            if k not in oggi_ids and "uscito" not in s and k.removeprefix("s") not in visti:
                s["uscito"] = oggi
    limite = (dt.date.fromisoformat(oggi) - dt.timedelta(days=GIORNI_USCITI * 3)).isoformat()
    stato["annunci"] = {k: s for k, s in ann.items() if s.get("uscito", "9999") >= limite}
    return stato


def usciti(stato: dict, oggi: str) -> list[dict]:
    dal = (dt.date.fromisoformat(oggi) - dt.timedelta(days=GIORNI_USCITI)).isoformat()
    return sorted(({"titolo": s["t"], "comune": s["c"], "url": s["u"], "prezzo": (s["prezzi"] or [[0, None]])[-1][1],
                    "uscito": s["uscito"], "primo": s["primo"], "cat": s.get("cat", "imm")}
                   for s in stato.get("annunci", {}).values() if s.get("uscito", "") >= dal),
                  key=lambda x: x["uscito"], reverse=True)


def priorita(v: dict) -> int:
    """Più alta se l'annuncio è online da tanto, se il prezzo al mq è sopra la media di zona (venditore fermo),
    se è ribassato e se è un privato; più bassa se scrive "no agenzie" o va verificato."""
    sc = v["vs"] / 100 if v.get("vs") is not None else None
    g = v.get("giorni")
    return round((min(g, 365) / 365 * 50 if g is not None else 20) + (min(max(sc, 0), 1) * 30 if sc is not None else 10)
                 + (10 if v["inserz"].startswith("Privato") else 5) - (15 if v.get("noag") else 0)
                 - (10 if "verificare" in v["inserz"] else 0) + (8 if v.get("ribasso") else 0))


# ------------------------------------------------------------------ cifratura e pagina
def cifra(dati: dict, chiave_pem: bytes) -> dict:
    """AES-GCM con una chiave nuova a ogni giro, chiave cifrata RSA-OAEP (SHA-256) con la chiave pubblica.
    La pagina la apre con la chiave privata, che a sua volta si apre solo con la password."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    pub = serialization.load_pem_public_key(chiave_pem)
    k, iv = AESGCM.generate_key(256), os.urandom(12)
    ct = AESGCM(k).encrypt(iv, json.dumps(dati, ensure_ascii=False, separators=(",", ":")).encode(), None)
    kk = pub.encrypt(k, padding.OAEP(mgf=padding.MGF1(hashes.SHA256()), algorithm=hashes.SHA256(), label=None))
    b = lambda x: base64.b64encode(x).decode()  # noqa: E731
    return {"k": b(kk), "i": b(iv), "c": b(ct)}


def scrivi_pagina(pagina: Path, blocco: dict):
    html = pagina.read_text(encoding="utf-8")
    nuovo, n = re.subn(r"const DATI = \{.*?\};\n", lambda _: "const DATI = " + json.dumps(blocco) + ";\n", html,
                       count=1, flags=re.S)
    if n != 1:
        raise RuntimeError(f"{pagina}: segnaposto 'const DATI = ...;' non trovato")
    pagina.write_text(nuovo, encoding="utf-8")


def _arrotonda(v: dict) -> dict:
    tieni = ("id", "cat", "fonte", "url", "titolo", "desc", "comune", "tipo", "prezzo", "mq", "data", "inserz", "noag",
             "lat", "lon", "pos", "img", "eurmq", "media", "zona_lab", "zona_n", "vs", "giorni", "nuovo", "prio",
             "ribasso", "prezzo_prima", "ribasso_dal", "in_agenzia")
    out = {k: v[k] for k in tieni if v.get(k) not in (None, "", False)}
    for k in ("lat", "lon"):
        if k in out:
            out[k] = round(out[k], 5)
    return out


# ------------------------------------------------------------------ comando
def _stesso_immobile(a: dict, b: dict) -> bool:
    return a["comune"] == b["comune"] and bool(a.get("prezzo") and b.get("prezzo")) \
        and abs(a["prezzo"] - b["prezzo"]) <= 0.02 * b["prezzo"] \
        and (not a.get("mq") or not b.get("mq") or abs(a["mq"] - b["mq"]) <= 0.12 * b["mq"])


def esegui(client, cartella: Path = CARTELLA, pagina: Path = PAGINA, oggi: str | None = None,
           client_agenzie=None) -> dict:
    """Giro completo: lettura, filtri, posizioni, medie, storico, pagina. Restituisce il riepilogo.
    ``client_agenzie``: se dato, si leggono anche i siti delle agenzie (elenco a parte nella pagina)."""
    oggi = oggi or dt.date.today().isoformat()
    ads, completa = leggi_subito(client)
    if not ads:
        raise RuntimeError("Padova: nessun annuncio letto da Subito, pagina lasciata com'era")
    imm, att, scarti = classifica(ads)
    for v in imm:
        v["cat"] = "imm"
    for v in att:
        v["cat"] = "att"
    ag, per_sito = [], {}
    if client_agenzie is not None:
        from . import padova_agenzie
        ag, per_sito = padova_agenzie.leggi(client_agenzie, sorted(COMUNI))
        # un "privato" che ha lo stesso immobile in agenzia va verificato: forse ha già dato il mandato
        for v in imm:
            g = next((a for a in ag if _stesso_immobile(a, v)), None)
            if g:
                v["in_agenzia"] = g["fonte"]
    voci = imm + att + ag
    geo = Geo(cartella / "geocache.json")
    posiziona(voci, geo)
    geo.salva()
    voci = [v for v in voci if v.get("lat")]
    pool = pool_medie(ads) + [dict(k=v["id"], c=v["comune"], g=v["tipo"], e=v["prezzo"] / v["mq"], lat=v.get("lat"),
                                   lon=v.get("lon")) for v in ag
                              if v.get("prezzo") and v.get("mq") and v["prezzo"] >= 15000 and v["mq"] >= 10]
    for v in voci:
        em = v["prezzo"] / v["mq"] if v.get("prezzo") and v.get("mq") and v["prezzo"] >= 15000 and v["mq"] >= 10 else None
        m, lab, n = media_zona(v, pool)
        v.update(eurmq=round(em) if em else None, media=round(m) if m else None, zona_lab=lab, zona_n=n,
                 vs=round((em / m - 1) * 100) if em and m else None)
    f_stato = cartella / "stato.json"
    stato = json.loads(f_stato.read_text(encoding="utf-8")) if f_stato.exists() else {}
    visti = set(ads)
    for nome, n in per_sito.items():         # sito agenzia che oggi non ha risposto: i suoi annunci non sono usciti
        if n == 0:
            pref = nome.lower().replace("/", "") + ":"
            visti |= {k for k in stato.get("annunci", {}) if k.startswith(pref)}
    aggiorna_stato(stato, voci, visti, completa, oggi)
    for v in voci:
        if v["cat"] == "imm":
            v["prio"] = priorita(v) - (10 if v.get("in_agenzia") else 0)
    stato.setdefault("giri", []).append({"data": oggi, "letti": len(ads), "completa": completa,
                                         "immobili": len(imm), "cessioni": len(att)})
    stato["giri"] = stato["giri"][-60:]
    f_stato.write_text(json.dumps(stato, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    usc = usciti(stato, oggi)
    giorno = dt.date.fromisoformat(oggi).strftime("%d/%m/%Y")
    dati = {"aggiornato": giorno, "completa": completa, "items": [_arrotonda(v) for v in voci], "usciti": usc}
    scrivi_pagina(pagina, cifra(dati, (cartella / "chiave_pubblica.pem").read_bytes()))
    riep = {"letti": len(ads), "completa": completa, "immobili": len(imm), "cessioni": len(att),
            "nuovi": sum(1 for v in voci if v.get("nuovo") and v["cat"] == "imm"),
            "ribassi_oggi": sum(1 for v in voci if v.get("ribasso_dal") == oggi and v["cat"] == "imm"),
            "usciti_oggi": sum(1 for u in usc if u["uscito"] == oggi and u["cat"] == "imm"),
            "agenzie": per_sito,
            "scarti": dict(scarti)}
    log.info("Padova: %s", riep)
    return riep

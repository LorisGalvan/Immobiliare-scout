"""Siti delle singole agenzie di Verona (non portali): nessun filtro anti-bot (prova del 18/12/2026).

Ogni sito è fatto a modo suo, quindi ogni agenzia ha il suo lettore. Ognuno legge TUTTO il sito
una volta (non comune per comune) e restituisce gli annunci già divisi per comune; quelli fuori
dai comuni seguiti si scartano. La scheda si scarica solo per gli annunci nuovi (vedi pipeline).

- Rinaldi Case (rinaldicase.it, WordPress "RealHomes"): elenco ``/property-status/case-e-appartamenti-in-vendita/page/N/``
  (9 per pagina) con prezzo, tipologia, località; mq e descrizione nella scheda. Niente coordinate:
  si geocodifica la località (es. "Montorio").
- Piasente (piasente.it): tutti gli annunci in una pagina ``/immobili``, con i dati in un oggetto
  JavaScript (``prezzo:...,mq:...,comune:"..."``). La maggior parte è a San Bonifacio: si tengono
  solo quelli dei comuni seguiti.
- OK Casa (okcasaweb.it): ``/ricerca/?s_sellrent=sell&...&page=N`` (10 per pagina, anche Friuli);
  il titolo della scheda è "Comune Tipologia"; la scheda ha coordinate (mappa) e via.
"""
from __future__ import annotations

import json
import logging
import re
import unicodedata

from bs4 import BeautifulSoup

from ..models import Listing
from ..normalize import num, piano, si_no

log = logging.getLogger(__name__)

# frazioni e quartieri di Verona senza una microzona col loro nome (per riconoscere il comune
# dalla località scritta dall'agenzia, es. "Montorio")
LUOGHI_VERONA = [
    "Verona", "Montorio", "Mizzole", "Quinto", "Poiano", "Marzana", "Parona", "Avesa", "Quinzano", "Trezzolano",
    "Pigozzo", "Moruri", "Montecchio", "San Felice Extra", "Marchesino", "Palazzina", "Porto San Pancrazio",
    "San Pancrazio", "Santa Croce", "Saval", "Golosine", "Cadidavid", "Ca' di David", "Madonna di Campagna",
    "Santa Maria in Stelle", "Borgo Roma", "Borgo Trento", "Borgo Milano", "Borgo Venezia", "Borgo Nuovo",
    "Borgo Trieste", "Borgo Santa Croce", "Ponte Crencano", "Valdonega", "San Zeno", "Cittadella", "Veronetta",
    "San Michele", "San Michele Extra", "Chievo", "Stadio", "San Massimo", "Santa Lucia", "Centro storico",
    "Centro", "Ponte Florio", "Sezano", "Mizzole", "Bassona", "Navigatori", "Pindemonte", "Biondella",
    "Spianà", "Croce Bianca", "San Giacomo", "Tomba", "Zai", "Porta Nuova", "Porta Palio", "Torricelle",
    "Novaglie", "Corte Molon", "Le Golosine", "San Rocchetto",
]


def _piano(s: str | None) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b(?:san|santa|santo|sant|s)\b\.?\s*", "s ", s.replace("'", " ").replace("’", " "))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", s)).strip()


def comune_del_luogo(luogo: str | None, cfg: dict) -> str | None:
    """Comune seguito a cui appartiene una località ("Montorio" -> Verona, "Lugagnano" -> Sona,
    "Villafranca" -> Villafranca di Verona). None se non è uno dei comuni seguiti."""
    from ..territori import comuni_hinterland, principale
    p = _piano(luogo)
    if not p:
        return None
    nomi: list[tuple[str, str]] = []           # (nome piano, comune)
    for c in comuni_hinterland(cfg):
        n = c["nome"]
        nomi.append((_piano(n), n))
        breve = re.sub(r"\s+di\s+(Verona|Valpolicella)$", "", n)
        if breve != n:
            nomi.append((_piano(breve), n))
    for comune, fr in ((cfg.get("controllo_zona") or {}).get("frazioni") or {}).items():
        for f in fr or []:
            nomi.append((_piano(f), comune))
    princ = principale(cfg)
    for x in ((cfg.get("controllo_zona") or {}).get("luoghi") or []):
        for n in [x.get("nome"), *(x.get("alias") or [])]:
            if n:
                nomi.append((_piano(n), princ))
    nomi += [(_piano(n), princ) for n in LUOGHI_VERONA]
    # prima i nomi lunghi: "San Giovanni Lupatoto" prima di "San Giovanni"
    for n, comune in sorted(nomi, key=lambda x: -len(x[0])):
        if p == n or p.startswith(n + " ") or p.endswith(" " + n):
            return comune
    return None


# ------------------------------------------------------------------ Rinaldi Case
RINALDI = "https://www.rinaldicase.it"
RINALDI_ELENCO = RINALDI + "/property-status/case-e-appartamenti-in-vendita/"
RINALDI_NO = ("terreno", "box", "garage", "posto auto", "negozio", "ufficio", "capannone", "commerciale")


def rinaldi_elenco(html: str, cfg: dict) -> tuple[list[Listing], int]:
    """(annunci dei comuni seguiti, quante schede c'erano nella pagina)."""
    s = BeautifulSoup(html, "lxml")
    out, n = [], 0
    for art in s.select("article.property-item"):
        a = art.select_one("h4 a[href]")
        if a is None:
            continue
        n += 1
        url = a["href"]
        sid = url.rstrip("/").rsplit("/", 1)[-1]
        # la didascalia ha più link (località, "Vendite"...): la località è il primo
        cap = art.select_one("figcaption")
        luogo = (cap.get_text("|", strip=True).split("|")[0] if cap else "") or a.get_text(" ", strip=True)
        luogo = re.sub(r"(?<=[a-zà-ù])(?=[A-Z])", "|", luogo).split("|")[0].strip()   # "MontorioVendite"
        prezzo_el = art.select_one(".price")
        tipo = ""
        if prezzo_el is not None and prezzo_el.small is not None:
            tipo_raw = re.sub(r"(?<=[a-zà-ù])(?=[A-Z])", "|", prezzo_el.small.get_text("|", strip=True))
            tipo = ", ".join(x.strip(" -") for x in tipo_raw.split("|")
                             if x.strip(" -") and x.strip(" -").lower() != "residenziale")
            prezzo_el.small.extract()
        prezzo = num(prezzo_el.get_text(" ", strip=True)) if prezzo_el is not None else None
        if any(x in tipo.lower() for x in RINALDI_NO):
            continue
        comune = comune_del_luogo(luogo, cfg)
        if comune is None:
            log.debug("Rinaldi: %s fuori dai comuni seguiti (%s)", sid, luogo)
            continue
        meta = art.select_one(".property-meta")
        testo_meta = meta.get_text(" ", strip=True) if meta else ""
        bagni = re.search(r"(\d+)\s*Bagn", testo_meta)
        out.append(Listing(
            source="rinaldi", source_id=sid, url=url,
            titolo=f"{a.get_text(' ', strip=True).title()} - {luogo}",
            descrizione=(art.select_one(".detail p").get_text(" ", strip=True) if art.select_one(".detail p") else ""),
            prezzo=prezzo, bagni=int(bagni.group(1)) if bagni else None,
            agenzia="Rinaldi Case", privato=False, indirizzo=luogo, coord_precise=False,
            tipologia=tipo or None, comune=comune,
        ))
    return out, n


_RINALDI_MAPPA = re.compile(r"google\.maps\.LatLng\(\s*(-?\d+\.\d+)\s*,\s*(-?\d+\.\d+)\s*\)")


def rinaldi_scheda(html: str, l: Listing) -> Listing:
    """Scheda: mq, bagni, descrizione e il punto della mappa (nello script della pagina, ``google.maps.LatLng``)."""
    m = _RINALDI_MAPPA.search(html)
    if m and 36 < float(m.group(1)) < 48 and 6 < float(m.group(2)) < 19:
        # senza punto il sito mette una posizione fissa fuori dall'Italia (Florida): ignorata
        l.lat, l.lon = float(m.group(1)), float(m.group(2))
        l.coord_precise = True
    s = BeautifulSoup(html, "lxml")
    meta = s.select_one(".property-meta")
    if meta is not None:
        t = meta.get_text(" ", strip=True)
        m = re.search(r"([\d.,]+)\s*mq", t)
        if m:
            l.mq = num(m.group(1))
        b = re.search(r"(\d+)\s*Bagn", t)
        if b:
            l.bagni = int(b.group(1))
    desc = s.select_one(".content")
    if desc is not None:
        l.descrizione = desc.get_text(" ", strip=True)
    if l.lat is None and (via := via_nel_testo(l.descrizione)):
        l.indirizzo = via            # da geocodificare (posizione precisa se la via esiste)
    return l


_VIA_TESTO = re.compile(r"\b((?:[Vv]ia|[Vv]iale|[Pp]iazza|[Vv]icolo|[Cc]orso|[Ss]trada|[Ll]ungadige|[Ss]tradone)"
                        r"\s+(?:[A-ZÀ-Ù][\w'’.]*|(?:della|dello|delle|degli|del|dei|di)\b)"
                        r"(?:\s+(?:[A-ZÀ-Ù][\w'’.]*|(?:della|dello|delle|degli|del|dei|di)\b|\d{1,4}\b))*)")


def via_nel_testo(testo: str | None) -> str | None:
    """La prima via con nome proprio scritta nella descrizione ("in Via Mattarana proponiamo...")."""
    for m in _VIA_TESTO.finditer(testo or ""):
        via = re.sub(r"(?:\s+(?:della|dello|delle|degli|del|dei|di))+$", "", m.group(1).strip(" .,"))
        if len(via.split()) >= 2:
            return via
    return None


def rinaldi(cfg: dict, client) -> tuple[list[Listing], bool]:
    from .base import BloccatoError
    tutti: dict[str, Listing] = {}
    for page in range(1, int(get_agenzie(cfg, "max_pagine", 40)) + 1):
        url = RINALDI_ELENCO if page == 1 else f"{RINALDI_ELENCO}page/{page}/"
        try:
            r = client.get(url)
        except (BloccatoError, PermissionError, RuntimeError) as e:
            log.error("Rinaldi Case: %s", e)
            return list(tutti.values()), False
        if r.status_code == 404:          # pagina dopo l'ultima
            return list(tutti.values()), page > 1
        annunci, n = rinaldi_elenco(r.text, cfg)
        log.info("Rinaldi Case pag %d: %d schede, %d nei comuni seguiti", page, n, len(annunci))
        if n == 0:
            return list(tutti.values()), page > 1
        for a in annunci:
            tutti[a.source_id] = a
    return list(tutti.values()), False


# ------------------------------------------------------------------ Piasente
PIASENTE = "https://www.piasente.it"
_PIASENTE_RE = re.compile(r'\{id:"[^"]*",external_id:"(?P<id>\d+)".*?(?=,immagini:)', re.S)


def _campo_js(blocco: str, nome: str):
    m = re.search(r"\b" + nome + r':(?:"((?:[^"\\]|\\.)*)"|(null|!0|!1|-?[\d.]+))', blocco)
    if not m:
        return None
    if m.group(1) is not None:
        return json.loads(f'"{m.group(1)}"')
    v = m.group(2)
    return None if v == "null" else True if v == "!0" else False if v == "!1" else float(v)


def piasente_elenco(html: str, cfg: dict) -> tuple[list[Listing], int]:
    out, n, visti = [], 0, set()
    for m in _PIASENTE_RE.finditer(html):
        sid = m.group("id")
        if sid in visti:
            continue
        visti.add(sid)
        b = m.group(0)
        if str(_campo_js(b, "contratto") or "").lower() != "vendita":
            continue
        n += 1
        comune = comune_del_luogo(_campo_js(b, "comune"), cfg)
        tipo = str(_campo_js(b, "tipologia") or "")
        if comune is None or any(x in tipo.lower() for x in RINALDI_NO):
            continue
        rif = _campo_js(b, "codice_agenzia")
        lat, lon = _campo_js(b, "lat"), _campo_js(b, "lng")
        ind = _campo_js(b, "indirizzo")
        out.append(Listing(
            source="piasente", source_id=sid, url=f"{PIASENTE}/immobili/{sid}",
            titolo=f"{_campo_js(b, 'titolo') or tipo}" + (f" (rif. {rif})" if rif else ""),
            prezzo=_campo_js(b, "prezzo"), mq=_campo_js(b, "mq"),
            locali=int(_campo_js(b, "locali")) if _campo_js(b, "locali") else None,
            bagni=int(_campo_js(b, "bagni")) if _campo_js(b, "bagni") else None,
            agenzia="Immobiliare Piasente", privato=False, indirizzo=ind,
            lat=lat, lon=lon, coord_precise=bool(lat and lon and ind),
            tipologia=tipo.capitalize() or None, comune=comune,
        ))
    return out, n


def piasente_scheda(html: str, l: Listing) -> Listing:
    """Scheda: descrizione sotto il titolo "Descrizione", poi riquadri "Piano", "Stato"..."""
    from ..normalize import stato
    s = BeautifulSoup(html, "lxml")

    def dopo(etichetta: str):
        t = next((x for x in s.find_all(string=True) if x.strip() == etichetta), None)
        n = t.parent.find_next_sibling() if t is not None else None
        v = n.get_text(" ", strip=True) if n is not None else ""
        return None if v in ("", "—", "-") else v

    d = dopo("Descrizione")
    if d:
        l.descrizione = d
    l.piano = piano(dopo("Piano")) or l.piano
    if (a := dopo("Ascensore")) is not None:
        l.ascensore = si_no(a)
    if (st := dopo("Stato")):
        l.stato_raw, l.stato = st, stato(st)
    return l


def piasente(cfg: dict, client) -> tuple[list[Listing], bool]:
    from .base import BloccatoError
    try:
        r = client.get(f"{PIASENTE}/immobili")
    except (BloccatoError, PermissionError, RuntimeError) as e:
        log.error("Piasente: %s", e)
        return [], False
    annunci, n = piasente_elenco(r.text, cfg)
    log.info("Piasente: %d annunci in vendita, %d nei comuni seguiti", n, len(annunci))
    return annunci, n > 0


# ------------------------------------------------------------------ OK Casa
OKCASA = "https://www.okcasaweb.it"
OKCASA_ELENCO = (OKCASA + "/ricerca/?s_sellrent=sell&s_category=0&s_orderby=price_up&s_price_min=0"
                 "&s_price_max=100000000&page={page}")
OKCASA_NO = ("box", "garage", "posto auto", "terreno", "negozio", "ufficio", "capannone", "magazzino",
             "laboratorio", "attivit", "locale commerciale")


def _comune_titolo(titolo: str, cfg: dict) -> str | None:
    """"Verona Appartamento" / "Sona Villette a schiera" -> comune seguito (o None)."""
    parole = titolo.split()
    for k in range(min(5, len(parole)), 0, -1):
        c = comune_del_luogo(" ".join(parole[:k]), cfg)
        if c is not None and _piano(" ".join(parole[:k])) in (_piano(c), _piano(re.sub(r"\s+di\s+\w+$", "", c))):
            return c
    return None


def okcasa_elenco(html: str, cfg: dict) -> tuple[list[Listing], list[str]]:
    """(annunci dei comuni seguiti, id di tutte le schede della pagina)."""
    s = BeautifulSoup(html, "lxml")
    out, ids = [], []
    for art in s.select("article.ric-card"):
        a = art.select_one("a[href]")
        m = re.search(r"/ricerca/(\d+)/", a["href"] if a else "")
        if not m:
            continue
        sid = m.group(1)
        ids.append(sid)
        titolo = (art.select_one(".ric-title") or a).get_text(" ", strip=True)
        comune = _comune_titolo(titolo, cfg)
        if comune is None or any(x in titolo.lower() for x in OKCASA_NO):
            continue
        feat = [x.get_text(" ", strip=True) for x in art.select(".ric-features span")]
        mq = next((num(x) for x in feat if "m²" in x or "mq" in x.lower()), None)
        resto = [x for x in feat if "m²" not in x]
        rif = (art.select_one(".ric-ref").get_text(" ", strip=True) if art.select_one(".ric-ref") else "")
        tipo = titolo
        for pz in comune.split() + ["di"]:
            tipo = re.sub(r"^" + re.escape(pz) + r"\s+", "", tipo, flags=re.I)
        out.append(Listing(
            source="okcasa", source_id=sid, url=f"{OKCASA}/ricerca/{sid}/",
            titolo=f"{titolo} ({rif})" if rif else titolo,
            prezzo=num((art.select_one(".ric-price-badge") or a).get_text(" ", strip=True)),
            mq=mq if mq and mq > 5 else None,
            bagni=int(num(resto[1])) if len(resto) > 1 and num(resto[1]) else None,
            agenzia="OK CASA web Italia", privato=False, coord_precise=False,
            tipologia=tipo or None, comune=comune,
        ))
    return out, ids


def okcasa_scheda(html: str, l: Listing) -> Listing:
    s = BeautifulSoup(html, "lxml")
    m = re.search(r"maps\?q=(-?[\d.]+),(-?[\d.]+)", html)
    if m:
        l.lat, l.lon = float(m.group(1)), float(m.group(2))
    # titolo pagina: "Appartamento | Verona, Verona, via carlo alberto"
    tit = s.title.get_text(" ", strip=True) if s.title else ""
    parti = [p.strip() for p in tit.split("|", 1)[-1].split(",")]
    if len(parti) >= 3 and parti[2]:
        l.indirizzo = parti[2]
        l.coord_precise = bool(m)
    h2 = next((h for h in s.find_all("h2") if h.get_text(strip=True).lower().startswith("descrizione")), None)
    if h2 is not None:
        pezzi = []
        for el in h2.find_all_next(["p", "div", "h2"]):
            if el.name == "h2":
                break
            if el.name == "p" or not el.find(["p", "div"]):
                t = el.get_text(" ", strip=True)
                if t.startswith("Le informazioni contenute"):
                    break
                if t and t not in pezzi:
                    pezzi.append(t)
        if pezzi:
            l.descrizione = " ".join(pezzi).split("Le informazioni contenute nel sito")[0].strip()
    return l


def okcasa(cfg: dict, client) -> tuple[list[Listing], bool]:
    from .base import BloccatoError
    tutti: dict[str, Listing] = {}
    prima: list[str] | None = None
    for page in range(1, int(get_agenzie(cfg, "max_pagine", 40)) + 1):
        try:
            r = client.get(OKCASA_ELENCO.format(page=page))
        except (BloccatoError, PermissionError, RuntimeError) as e:
            log.error("OK Casa: %s", e)
            return list(tutti.values()), False
        annunci, ids = okcasa_elenco(r.text, cfg)
        log.info("OK Casa pag %d: %d schede, %d nei comuni seguiti", page, len(ids), len(annunci))
        if not ids or ids == prima:          # finite le pagine (o il sito ripete l'ultima)
            return list(tutti.values()), page > 1
        prima = ids
        for a in annunci:
            tutti[a.source_id] = a
    return list(tutti.values()), False


# ------------------------------------------------------------------ elenco dei lettori
def get_agenzie(cfg: dict, chiave: str, default=None):
    return (cfg.get("agenzie") or {}).get(chiave, default)


LETTORI = {
    "rinaldi": (rinaldi, rinaldi_scheda, "Rinaldi Case"),
    "piasente": (piasente, piasente_scheda, "Piasente"),
    "okcasa": (okcasa, okcasa_scheda, "OK Casa"),
}


# siti con il punto della mappa nella scheda: si rilegge la scheda finché la posizione non è precisa
CON_MAPPA = {"rinaldi", "okcasa"}


def arricchisci(client, l: Listing) -> Listing:
    _, scheda, nome = LETTORI[l.source]
    try:
        r = client.get(l.url)
        return scheda(r.text, l)
    except Exception as e:  # noqa: BLE001
        log.warning("%s: scheda non scaricata %s: %s", nome, l.url, e)
        return l

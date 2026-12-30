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
from ..normalize import coord, num, piano, si_no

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


def comune_del_luogo(luogo: str | None, cfg: dict, esatto: bool = False) -> str | None:
    """Comune seguito a cui appartiene una località ("Montorio" -> Verona, "Lugagnano" -> Sona,
    "Villafranca" -> Villafranca di Verona). None se non è uno dei comuni seguiti."""
    from ..territori import comuni_hinterland, principale
    p = _piano(luogo)
    if not p or p.startswith("montecchio ") and not p.startswith("montecchio verona"):
        return None                            # Montecchio Maggiore (VI) non è Montecchio di Verona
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
        if p == n or not esatto and (p.startswith(n + " ") or p.endswith(" " + n)):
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
            tipologia=tipo or None, comune=comune, foto=_img(art.select_one("figure") or art),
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
        if n == 0 and page == 1:
            _pagina_vuota("Rinaldi Case", r)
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


def euro(testo: str | None) -> float | None:
    """Prezzo in euro scritto "280.000" all'italiana o "280,000" all'inglese (Toscano dal 28/12/2026)."""
    m = re.search(r"€\s*(\d{1,3}(?:[.,]\d{3})+|\d+)(?![.,]?\d)", testo or "")
    return float(re.sub(r"[.,]", "", m.group(1))) if m else None


def _img(el) -> str | None:
    """Indirizzo della prima foto dentro una scheda dell'elenco (per il controllo "VENDUTO")."""
    i = el.find("img") if el is not None else None
    if i is None:
        return None
    u = i.get("data-src") or i.get("data-lazy-src") or i.get("src") or ""
    return u if u.startswith("http") else None


def _prima(lista) -> str | None:
    if isinstance(lista, list):
        for x in lista:
            if isinstance(x, str) and x.startswith("http"):
                return x
            if isinstance(x, dict):
                u = x.get("url") or x.get("src") or x.get("medium") or x.get("large")
                if isinstance(u, str) and u.startswith("http"):
                    return u
    return None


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
        fm = re.match(r',immagini:(?:\$R\[\d+\]=)?\["([^"]+)"', html[m.end():m.end() + 400])
        out.append(Listing(
            source="piasente", source_id=sid, url=f"{PIASENTE}/immobili/{sid}",
            titolo=f"{_campo_js(b, 'titolo') or tipo}" + (f" (rif. {rif})" if rif else ""),
            prezzo=_campo_js(b, "prezzo"), mq=_campo_js(b, "mq"),
            locali=int(_campo_js(b, "locali")) if _campo_js(b, "locali") else None,
            bagni=int(_campo_js(b, "bagni")) if _campo_js(b, "bagni") else None,
            agenzia="Immobiliare Piasente", privato=False, indirizzo=ind,
            lat=lat, lon=lon, coord_precise=bool(lat and lon and ind),
            tipologia=tipo.capitalize() or None, comune=comune, foto=fm.group(1) if fm else None,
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
            tipologia=tipo or None, comune=comune, foto=_img(art),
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


# ------------------------------------------------------------------ reti nazionali (comune per comune)
def _slug_comuni(cfg: dict) -> list[tuple[str, str]]:
    from ..territori import slug, tutti_i_comuni
    return [(n, slug(n)) for n in tutti_i_comuni(cfg)]


def _pagina_vuota(nome: str, r) -> None:
    """Prima pagina senza annunci: si scrive cosa ha risposto il sito, per capire il perché il giorno dopo.
    Il giro resta "incompleto", quindi nessun annuncio viene segnato come sparito."""
    testo = re.sub(r"\s+", " ", BeautifulSoup(r.text or "", "lxml").get_text(" ", strip=True))[:200]
    log.warning("%s: prima pagina senza annunci (HTTP %s, %d caratteri, indirizzo finale %s): %s",
                nome, r.status_code, len(r.text or ""), getattr(r, "url", "?"), testo)


def _tipo_no(tipo: str | None) -> bool:
    # "trilocale con garage", "villa con posto auto": conta il tipo, non quello che c'è insieme
    t = re.split(r"\b(?:con|e|più|piu|\+)\b", (tipo or "").lower())[0]
    return any(x in t for x in OKCASA_NO + ("attivit", "ufficio", "terreno", "box"))


GABETTI = "https://www.gabetti.it"


def next_flight(html: str) -> str:
    """Dati delle pagine Next.js recenti: i pezzi ``self.__next_f.push([1,"..."])`` uniti."""
    out = []
    for m in re.finditer(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', html):
        try:
            out.append(json.loads(m.group(1)))
        except ValueError:
            pass
    return "".join(out)


def _json_dopo(testo: str, chiave: str):
    i = testo.find(f'"{chiave}":')
    if i < 0:
        return None
    try:
        return json.JSONDecoder().raw_decode(testo[i + len(chiave) + 3:])[0]
    except ValueError:
        return None


def gabetti_elenco(html: str, comune: str) -> tuple[list[Listing], int | None]:
    """(annunci residenziali, pagine totali). Elenco ricco: descrizione, coordinate, via."""
    f = next_flight(html)
    righe = _json_dopo(f, "initialData") or []
    pagine = _json_dopo(f, "totalPages")
    out = []
    for r in righe:
        if not isinstance(r, dict) or str(r.get("category", "")).lower() != "vendita" or _tipo_no(r.get("type")):
            continue
        lat, lon = coord(r.get("lat")), coord(r.get("lon"))
        via = (r.get("address") or "").replace(" SNC", "").strip() or None
        out.append(Listing(
            source="gabetti", source_id=str(r.get("id")),
            url=f"{GABETTI}/vendita/{r.get('citySlug')}/{r.get('typeSlug')}/{r.get('id')}",
            titolo=f"{r.get('type') or ''} in {via or ''}, {r.get('city') or comune}".strip(),
            descrizione=r.get("description") or "", prezzo=num(r.get("price")), mq=num(r.get("squareMeters")),
            locali=int(r["rooms"]) if isinstance(r.get("rooms"), (int, float)) else None,
            bagni=int(r["bathrooms"]) if isinstance(r.get("bathrooms"), (int, float)) else None,
            agenzia="Gabetti", privato=False, indirizzo=via, lat=lat, lon=lon,
            coord_precise=bool(lat and lon and via and re.search(r"\d", via or "")),
            tipologia=r.get("type"), comune=comune, foto=_prima(r.get("images")),
        ))
    return out, pagine if isinstance(pagine, int) else None


def gabetti(cfg: dict, client) -> tuple[list[Listing], bool]:
    from .base import BloccatoError
    tutti, ok = {}, True
    for nome, sl in _slug_comuni(cfg):
        page, tot = 1, 1
        while page <= tot and page <= 30:
            url = f"{GABETTI}/vendita/{sl}" + (f"?page={page}" if page > 1 else "")
            try:
                r = client.get(url)
            except (BloccatoError, PermissionError, RuntimeError) as e:
                log.error("Gabetti: %s", e)
                return list(tutti.values()), False
            if r.status_code == 404:
                break
            annunci, tp = gabetti_elenco(r.text, nome)
            if tp is None:
                ok = False
                break
            if not annunci:          # comune senza annunci: Dove.it mostrerebbe case di altre città
                break
            tot = tp
            for a in annunci:
                tutti[a.source_id] = a
            page += 1
    log.info("Gabetti: %d annunci", len(tutti))
    return list(tutti.values()), ok


DOVE = "https://www.dove.it"


def dove_elenco(html: str, comune: str, slug_comune: str | None = None) -> tuple[list[Listing], int | None]:
    el = BeautifulSoup(html, "lxml").find("script", id="__NEXT_DATA__")
    try:
        pp = json.loads(el.string)["props"]["pageProps"]
    except (AttributeError, TypeError, ValueError, KeyError):
        return [], None
    p = pp.get("properties") or {}
    out = []
    for r in p.get("content") or []:
        if str(r.get("status", "LIVE")) != "LIVE" or _tipo_no(r.get("title")):
            continue
        # se il comune non ha annunci Dove.it mostra case di tutta Italia: tengo solo quelle del comune
        if slug_comune and not _dove_del_comune(r, comune, slug_comune):
            continue
        hl = {h.get("label"): h.get("value") for h in r.get("highlights") or [] if isinstance(h, dict)}
        via = r.get("route")
        out.append(Listing(
            source="dove", source_id=str(r.get("id")), url=DOVE + str(r.get("relativePath") or ""),
            titolo=r.get("title") or "", descrizione=r.get("abstract") or "",
            prezzo=num(r.get("price")), mq=num(hl.get("superficie")),
            locali=int(num(hl.get("locali"))) if num(hl.get("locali")) else None,
            piano=piano(hl.get("piano")), agenzia="Dove.it", privato=False,
            indirizzo=via, coord_precise=False, comune=comune,
            tipologia=(r.get("title") or "").split(" ")[0] or None,
            foto=(r.get("coverImageSet") or {}).get("medium") or (r.get("coverImageSet") or {}).get("large"),
            data_pubblicazione=str(r.get("publishedAt") or "")[:10] or None,
        ))
    return out, p.get("totalPages") if isinstance(p.get("totalPages"), int) else None


def _dove_del_comune(r: dict, comune: str, slug_comune: str) -> bool:
    m = re.match(r"/vendita-case/([^/]+)/", str(r.get("relativePath") or ""))
    if m and m.group(1) == slug_comune:
        return True
    return _piano(str(r.get("locality") or "")) == _piano(comune)


def dove_scheda(html: str, l: Listing) -> Listing:
    el = BeautifulSoup(html, "lxml").find("script", id="__NEXT_DATA__")
    try:
        pr = json.loads(el.string)["props"]["pageProps"]["property"]
    except (AttributeError, TypeError, ValueError, KeyError):
        return l
    t = json.dumps(pr)
    lat, lon = re.search(r'"latitude": (-?[\d.]+)', t), re.search(r'"longitude": (-?[\d.]+)', t)
    if lat and lon:
        l.lat, l.lon, l.coord_precise = float(lat.group(1)), float(lon.group(1)), True
    d = re.search(r'"description": ("(?:[^"\\]|\\.)*")', t)
    if d:
        l.descrizione = BeautifulSoup(json.loads(d.group(1)), "lxml").get_text(" ", strip=True)
    return l


def dove(cfg: dict, client) -> tuple[list[Listing], bool]:
    from .base import BloccatoError
    tutti, ok = {}, True
    for nome, sl in _slug_comuni(cfg):
        page, tot = 1, 1
        while page <= tot and page <= 30:
            url = f"{DOVE}/vendita-case/{sl}" + (f"?page={page}" if page > 1 else "")
            try:
                r = client.get(url)
            except (BloccatoError, PermissionError, RuntimeError) as e:
                log.error("Dove.it: %s", e)
                return list(tutti.values()), False
            if r.status_code == 404:
                break
            annunci, tp = dove_elenco(r.text, nome, sl)
            if tp is None:
                ok = False
                break
            if not annunci:          # comune senza annunci: Dove.it mostrerebbe case di altre città
                break
            tot = tp
            for a in annunci:
                tutti[a.source_id] = a
            page += 1
    log.info("Dove.it: %d annunci", len(tutti))
    return list(tutti.values()), ok


IAD = "https://www.iad-italia.it"


def nuxt_dati(html: str) -> list:
    el = BeautifulSoup(html, "lxml").find("script", id="__NUXT_DATA__")
    try:
        return json.loads(el.string)
    except (AttributeError, TypeError, ValueError):
        return []


def nuxt_risolvi(data: list, i: int, prof: int = 0):
    """Formato "devalue" di Nuxt: oggetti e liste contengono gli indici degli altri valori."""
    if prof > 12 or not (0 <= i < len(data)):
        return None
    v = data[i]
    if isinstance(v, dict):
        return {k: nuxt_risolvi(data, j, prof + 1) if isinstance(j, int) else j for k, j in v.items()}
    if isinstance(v, list):
        if len(v) == 2 and v[0] in ("Reactive", "ShallowReactive", "Ref", "ShallowRef") and isinstance(v[1], int):
            return nuxt_risolvi(data, v[1], prof + 1)
        return [nuxt_risolvi(data, j, prof + 1) if isinstance(j, int) else j for j in v]
    return v


def iad_elenco(html: str, cfg: dict) -> tuple[list[Listing], int]:
    data = nuxt_dati(html)
    out, n = [], 0
    for i, v in enumerate(data):
        if not (isinstance(v, dict) and "propertyListingRef" in v):
            continue
        r = nuxt_risolvi(data, i) or {}
        n += 1
        if r.get("transactionType") != "sale" or _tipo_no(r.get("propertyType")) or \
                str(r.get("propertyType")) in ("land", "parking", "commercial", "office", "business"):
            continue
        # iad dà il nome del comune: confronto esatto ("San Zeno di Montagna" non è il quartiere San Zeno)
        comune = comune_del_luogo((r.get("location") or {}).get("place"), cfg, esatto=True)
        if comune is None:
            continue
        ref = str(r.get("propertyListingRef"))
        slug_it = (r.get("slugs") or {}).get("it") or "annuncio"
        stanze = {x.get("type"): x.get("value") for x in r.get("rooms") or [] if isinstance(x, dict)}
        sup = next((x.get("value") for x in r.get("surfaceList") or []
                    if isinstance(x, dict) and x.get("type") == "living-area"), None)
        out.append(Listing(
            source="iad", source_id=ref, url=f"{IAD}/annuncio/{slug_it}/r{ref}",
            titolo=r.get("title") or "", descrizione=r.get("description") or "",
            prezzo=num((r.get("price") or {}).get("main")), mq=num(sup),
            locali=int(stanze["rooms"]) if isinstance(stanze.get("rooms"), (int, float)) else None,
            bagni=int(stanze["bathrooms"]) if isinstance(stanze.get("bathrooms"), (int, float)) else None,
            agenzia="iad Italia", privato=False, coord_precise=False, comune=comune,
            tipologia={"apartment": "Appartamento", "house": "Casa indipendente", "villa": "Villa"}.get(
                str(r.get("propertyType")), str(r.get("propertyType") or "") or None),
            foto=_prima(r.get("photos")),
        ))
    return out, n


def _cerca_coordinate(x, prof: int = 0):
    if prof > 6:
        return None
    if isinstance(x, dict):
        lat = coord(x.get("latitude", x.get("lat")))
        lon = coord(x.get("longitude", x.get("lng", x.get("lon"))))
        if lat and lon and 36 < lat < 48 and 6 < lon < 19:
            return lat, lon
        vals = x.values()
    elif isinstance(x, list):
        vals = x
    else:
        return None
    for v in vals:
        c = _cerca_coordinate(v, prof + 1)
        if c:
            return c
    return None


def iad_scheda(html: str, l: Listing) -> Listing:
    """Scheda: coordinate e descrizione completa, prese solo dai dati di QUESTO annuncio
    (la pagina contiene anche altri immobili e punti che non c'entrano)."""
    data = nuxt_dati(html)
    for i, v in enumerate(data):
        if not (isinstance(v, dict) and "propertyListingRef" in v):
            continue
        r = nuxt_risolvi(data, i) or {}
        if str(r.get("propertyListingRef")) != str(l.source_id):
            continue
        c = _cerca_coordinate(r)
        if c:
            l.lat, l.lon = c
            l.coord_precise = False       # iad di solito mostra una zona, non il civico
        d = r.get("description")
        if isinstance(d, str) and len(d) > len(l.descrizione or ""):
            l.descrizione = d
        break
    return l


def _elenco_province(cfg: dict, chiave: str, default: str) -> list[str]:
    """Province da leggere: una sola o un elenco (Verona, Vicenza)."""
    v = get_agenzie(cfg, chiave, default)
    return [v] if isinstance(v, str) else list(v or [])


def _per_provincia(cfg: dict, client, nome: str, province: list[str], indirizzo, elenco) -> tuple[list[Listing], bool]:
    """Elenchi provinciali a pagine: ``indirizzo(provincia, pagina)``, ``elenco(html, cfg)`` -> (annunci, schede).
    Completo solo se ogni provincia è stata letta fino in fondo."""
    from .base import BloccatoError
    tutti: dict[str, Listing] = {}
    completo = bool(province)
    for prov in province:
        finita = False
        for page in range(1, int(get_agenzie(cfg, "max_pagine", 40)) + 1):
            try:
                r = client.get(indirizzo(prov, page))
            except (BloccatoError, PermissionError, RuntimeError) as e:
                log.error("%s: %s", nome, e)
                return list(tutti.values()), False
            annunci, n = elenco(r.text, cfg)
            log.info("%s %s pag %d: %d annunci, %d nei comuni seguiti", nome, prov, page, n, len(annunci))
            if n == 0:
                finita = page > 1
                break
            for a in annunci:
                tutti[a.source_id] = a
        completo = completo and finita
    return list(tutti.values()), completo


def iad(cfg: dict, client) -> tuple[list[Listing], bool]:
    return _per_provincia(cfg, client, "iad", _elenco_province(cfg, "iad_provincia", "verona-023"),
                          lambda p, n: f"{IAD}/annunci/{p}/vendita" + (f"?page={n}" if n > 1 else ""), iad_elenco)


# ------------------------------------------------------------------ Tempocasa
TEMPOCASA = "https://tempocasa.it"


def _comuni_per_slug(cfg: dict) -> dict[str, str]:
    return {sl: n for n, sl in _slug_comuni(cfg)}


def tempocasa_elenco(html: str, cfg: dict) -> tuple[list[Listing], int]:
    """(annunci dei comuni seguiti, schede nella pagina). Elenco della provincia, 12 per pagina."""
    s = BeautifulSoup(html, "lxml")
    per_slug = _comuni_per_slug(cfg)
    out, n = [], 0
    for c in s.select("div.card.immobile-card"):
        a = c.select_one("h5 a[href]") or c.select_one("a[href]")
        m = re.search(r"/vendita/[a-z-]+/([a-z0-9-]+)/([a-z0-9-]+)/(\d+)", a["href"] if a else "")
        if not m:
            continue
        n += 1
        titolo = a.get_text(" ", strip=True)
        comune = per_slug.get(m.group(1))
        if comune is None or _tipo_no(titolo) or _tipo_no(m.group(2)):
            continue
        sk = {}
        for x in c.select(".skill"):
            alt = (x.find("img") or {}).get("alt", "") if x.find("img") else ""
            sk[alt] = x.get_text(" ", strip=True)
        via = c.select_one(".address-span")
        via = via.get_text(" ", strip=True) if via else None
        loc = c.select_one(".localita")
        img = c.select_one("img.foto-card")
        out.append(Listing(
            source="tempocasa", source_id=m.group(3), url=TEMPOCASA + a["href"] if a["href"].startswith("/") else a["href"],
            titolo=titolo + (f" - {loc.get_text(' ', strip=True)}" if loc else ""),
            prezzo=num((c.select_one(".immobile-price") or a).get_text(" ", strip=True)),
            mq=num(sk.get("superficie")), locali=int(num(sk["locali"])) if num(sk.get("locali")) else None,
            bagni=int(num(sk["bagni"])) if num(sk.get("bagni")) else None, piano=piano(sk.get("piani")),
            agenzia="Tempocasa", privato=False, indirizzo=via, coord_precise=False, comune=comune,
            tipologia=m.group(2).replace("-", " ").capitalize(), foto=img.get("src") if img else None,
        ))
    return out, n


def tempocasa_scheda(html: str, l: Listing) -> Listing:
    """Scheda: punto della mappa (marker) e descrizione completa (dati strutturati)."""
    m = re.search(r"Marker\(\{\s*position:\s*\{\s*lat:\s*(-?[\d.]+),\s*lng:\s*(-?[\d.]+)", html)
    if m and 36 < float(m.group(1)) < 48:
        l.lat, l.lon = float(m.group(1)), float(m.group(2))
        l.coord_precise = bool(l.indirizzo and re.search(r"\d", l.indirizzo))
    for sc in BeautifulSoup(html, "lxml").find_all("script", type="application/ld+json"):
        try:
            d = json.loads(sc.string or "")
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("@type") == "RealEstateListing" and d.get("description"):
            l.descrizione = d["description"]
    return l


def tempocasa(cfg: dict, client) -> tuple[list[Listing], bool]:
    return _per_provincia(cfg, client, "Tempocasa", _elenco_province(cfg, "tempocasa_provincia", "verona"),
                          lambda p, n: f"{TEMPOCASA}/it/vendita/{p}" + (f"?page={n}" if n > 1 else ""), tempocasa_elenco)


# ------------------------------------------------------------------ Engel & Völkers
ENGEL = "https://www.engelvoelkers.com"
ENGEL_RICERCA = (ENGEL + "/it/it/propertysearch?businessArea[]=residential&currency=EUR&marketCountryCode=it"
                 "&masterDataShopIds[]={shop}&measurementSystem=metric&normalizedStatuses[]=ACTIVE"
                 "&propertyMarketingType[]=sale&sortingOptions[]=PUBLISHED_AT_DESC")


def _next_data(html: str) -> dict:
    el = BeautifulSoup(html, "lxml").find("script", id="__NEXT_DATA__")
    try:
        return json.loads(el.string)
    except (AttributeError, TypeError, ValueError):
        return {}


def engel_elenco(html: str, cfg: dict) -> tuple[list[Listing], int | None, int]:
    """(annunci dei comuni seguiti, annunci totali della ricerca, schede nella pagina)."""
    qs = (((_next_data(html).get("props") or {}).get("pageProps") or {}).get("dehydratedState") or {}).get("queries") or []
    dati = next((q["state"]["data"] for q in qs if isinstance((q.get("state") or {}).get("data"), dict)
                 and "listings" in q["state"]["data"]), None)
    if dati is None:
        return [], None, 0
    out = []
    righe = dati.get("listings") or []
    for x in righe:
        r = (x or {}).get("listing") or {}
        titolo = ((r.get("profile") or {}).get("title") or "").strip()
        if r.get("businessArea") != "residential" or r.get("propertyMarketingType") != "sale" or _tipo_no(titolo) \
                or "commercial" in titolo.lower():
            continue
        comp = {c.get("placeType"): c.get("text") for c in r.get("addressComponents") or [] if isinstance(c, dict)}
        comune = comune_del_luogo(comp.get("locality"), cfg, esatto=True)
        if comune is None:
            continue
        rng = lambda d: (d or {}).get("min") if isinstance(d, dict) else None
        img = (r.get("uploadCareImageIds") or [None])[0]
        out.append(Listing(
            source="engel", source_id=str(r.get("displayId") or r.get("id")), url=f"{ENGEL}/it/it/exposes/{r.get('id')}",
            titolo=titolo + (f" - {comp['neighborhood']}" if comp.get("neighborhood") else ""),
            prezzo=num(rng((r.get("price") or {}).get("salesPrice"))), mq=num(rng((r.get("area") or {}).get("totalSurface"))),
            locali=int(rng(r.get("rooms"))) if rng(r.get("rooms")) else None,
            bagni=int(rng(r.get("bathrooms"))) if rng(r.get("bathrooms")) else None,
            agenzia=f"Engel & Völkers ({r.get('shopName')})" if r.get("shopName") else "Engel & Völkers",
            privato=False, indirizzo=comp.get("neighborhood"), coord_precise=False, comune=comune,
            tipologia={"apartment": "Appartamento", "house": "Casa indipendente"}.get(str(r.get("propertyType")),
                                                                                    r.get("propertyType")),
            foto=f"https://uploadcare.engelvoelkers.com/{img}/" if img else None,
        ))
    tot = dati.get("listingsTotal")
    return out, tot if isinstance(tot, int) else None, len(righe)


def engel_scheda(html: str, l: Listing) -> Listing:
    t = json.dumps(_next_data(html))
    d = re.search(r'"description": ("(?:[^"\\]|\\.)*")', t)
    if d:
        testo = BeautifulSoup(json.loads(d.group(1)), "lxml").get_text(" ", strip=True)
        if len(testo) > len(l.descrizione or ""):
            l.descrizione = testo
    return l


def engel(cfg: dict, client) -> tuple[list[Listing], bool]:
    from .base import BloccatoError
    tutti: dict[str, Listing] = {}
    ok = True
    for shop in get_agenzie(cfg, "engel_negozi", ["eb5d9af4"]) or []:
        visti = 0
        for page in range(1, 30):
            url = ENGEL_RICERCA.format(shop=shop) + (f"&page={page}" if page > 1 else "")
            try:
                r = client.get(url)
            except (BloccatoError, PermissionError, RuntimeError) as e:
                log.error("Engel & Völkers: %s", e)
                return list(tutti.values()), False
            annunci, tot, n = engel_elenco(r.text, cfg)
            if tot is None:
                ok = False
                break
            visti += n
            for a in annunci:
                tutti[a.source_id] = a
            if n == 0 or visti >= tot:
                break
    log.info("Engel & Völkers: %d annunci nei comuni seguiti", len(tutti))
    return list(tutti.values()), ok


# ------------------------------------------------------------------ RE/MAX
REMAX = "https://www.remax.it"


def remax_elenco(html: str, comune: str) -> tuple[list[Listing], int | None]:
    """(annunci residenziali in vendita del comune, pagine totali)."""
    f = next_flight(html)
    if not f:
        return [], None
    url_per_codice = {}
    for u in re.findall(r'https://[a-z0-9-]+\.remax\.it/vendita-[^"\\\s]+', html + f):
        m = re.search(r"-(\d+-\d+)$", u)
        if m:
            url_per_codice.setdefault(m.group(1), u)
    dec = json.JSONDecoder()
    out, visti = [], set()
    for m in re.finditer(r'\{"property":\{"id"', f):
        try:
            p = dec.raw_decode(f[m.start():])[0]["property"]
        except (ValueError, KeyError):
            continue
        if p.get("id") in visti:
            continue
        visti.add(p.get("id"))
        if p.get("contractType") != "vendita" or p.get("macroCategory") != "residenziale" or p.get("isSold") \
                or _tipo_no(p.get("propertyType")) or _piano(p.get("city")) != _piano(comune):
            continue
        via = (p.get("address") or "").strip() or None
        lat, lon = coord(p.get("latitude")), coord(p.get("longitude"))
        code = str(p.get("code"))
        out.append(Listing(
            source="remax", source_id=code, url=url_per_codice.get(code) or f"{REMAX}/vendita-case/{slug_semplice(comune)}",
            titolo=f"{str(p.get('propertyType') or '').replace('_', ' ').capitalize()} - {p.get('neighborhood') or comune}",
            prezzo=num(p.get("price")), mq=num(p.get("totalArea")),
            locali=int(p["rooms"]) if isinstance(p.get("rooms"), (int, float)) else None,
            bagni=int(p["bathrooms"]) if isinstance(p.get("bathrooms"), (int, float)) else None,
            piano=piano(p.get("floor")), agenzia=p.get("agencyName") or "RE/MAX", privato=False,
            indirizzo=via, lat=lat, lon=lon, coord_precise=bool(lat and lon and via and re.search(r"\d", via)),
            comune=comune, tipologia=str(p.get("propertyType") or "").replace("_", " ").capitalize() or None,
            foto=p.get("mainPhotoUrl"), data_pubblicazione=str(p.get("publishedAt") or "")[:10] or None,
        ))
    pag = re.search(r'"totalPages":(\d+)', f)
    return out, int(pag.group(1)) if pag else 1


def slug_semplice(nome: str) -> str:
    from ..territori import slug
    return slug(nome)


def remax(cfg: dict, client) -> tuple[list[Listing], bool]:
    from .base import BloccatoError
    tutti, ok = {}, True
    for nome, sl in _slug_comuni(cfg):
        page, tot = 1, 1
        while page <= tot and page <= 20:
            try:
                r = client.get(f"{REMAX}/vendita-case/{sl}" + (f"?page={page}" if page > 1 else ""))
            except (BloccatoError, PermissionError, RuntimeError) as e:
                log.error("RE/MAX: %s", e)
                return list(tutti.values()), False
            if r.status_code == 404:
                break
            annunci, tp = remax_elenco(r.text, nome)
            if tp is None:
                ok = False
                break
            tot = tp
            for a in annunci:
                tutti[a.source_id] = a
            page += 1
    log.info("RE/MAX: %d annunci", len(tutti))
    return list(tutti.values()), ok


# ------------------------------------------------------------------ Borgo Trento Case
BORGOTRENTO = "https://www.borgotrentoimmobiliare.it"


def borgotrento_elenco(html: str, cfg: dict) -> tuple[list[Listing], int]:
    """Elenco unico "residenziali in vendita": il comune è nell'indirizzo della scheda."""
    per_slug = _comuni_per_slug(cfg)
    out, n = [], 0
    for art in BeautifulSoup(html, "lxml").select("article.property-item"):
        a = art.select_one("h5 a[href]")
        m = re.search(r"/residenziali-in-vendita/[a-z-]+/([a-z0-9-]+)/([a-z0-9-]+)/", a["href"] if a else "")
        if not m:
            continue
        n += 1
        titolo = a.get_text(" ", strip=True)
        comune = per_slug.get(m.group(1))
        if comune is None or _tipo_no(titolo) or _tipo_no(m.group(2)):
            continue
        meta = art.select_one(".content-meta")
        mt = meta.get_text(" ", strip=True) if meta else ""
        loc, bag = re.search(r"(\d+)\s*Local", mt), re.search(r"(\d+)\s*Bagn", mt)
        img = re.search(r"url\(([^)]+)\)", (art.select_one(".content-image") or {}).get("style", "") if art.select_one(".content-image") else "")
        via = re.sub(r"^(Appartamento|Villa|Casa|Attico|Bilocale|Trilocale|Quadrilocale|Monolocale|Rustico)\w*\s+", "", titolo, flags=re.I)
        out.append(Listing(
            source="borgotrento", source_id=m.group(2), url=a["href"], titolo=titolo,
            prezzo=num((art.select_one(".content-price") or a).get_text(" ", strip=True).replace(",00", "")),
            mq=num(re.search(r"([\d.]+)\s*m", mt).group(1)) if re.search(r"([\d.]+)\s*m", mt) else None,
            locali=int(loc.group(1)) if loc else None, bagni=int(bag.group(1)) if bag else None,
            agenzia="Borgo Trento Case", privato=False, indirizzo=_via_se_strada(via.split(",")[0].strip()),
            coord_precise=False, comune=comune, tipologia=titolo.split(" ")[0].capitalize(),
            foto=img.group(1) if img else None,
        ))
    return out, n


def _via_se_strada(testo: str | None) -> str | None:
    from ..doppioni import _TIPO_VIA
    return testo if testo and _TIPO_VIA.match(testo) else None


def borgotrento_scheda(html: str, l: Listing) -> Listing:
    el = BeautifulSoup(html, "lxml").select_one("[class*=in-readAll]")
    if el is not None and len(el.get_text(" ", strip=True)) > len(l.descrizione or ""):
        l.descrizione = el.get_text(" ", strip=True)
    return l


def borgotrento(cfg: dict, client) -> tuple[list[Listing], bool]:
    from .base import BloccatoError
    try:
        r = client.get(f"{BORGOTRENTO}/immobili/residenziali-in-vendita/")
    except (BloccatoError, PermissionError, RuntimeError) as e:
        log.error("Borgo Trento Case: %s", e)
        return [], False
    annunci, n = borgotrento_elenco(r.text, cfg)
    log.info("Borgo Trento Case: %d in vendita, %d nei comuni seguiti", n, len(annunci))
    return annunci, n > 0


# ------------------------------------------------------------------ InfinityCasa
INFINITY = "https://www.infinitycasa.net"


def infinity_elenco(html: str, cfg: dict) -> tuple[list[Listing], int]:
    out, n = [], 0
    for it in BeautifulSoup(html, "lxml").select("div.immobili-item"):
        a = it.select_one("a[href]")
        tit = it.select_one(".title")
        if a is None or tit is None:
            continue
        n += 1
        contratto = tit.big.get_text(" ", strip=True) if tit.big else ""
        luogo = tit.small.get_text(" ", strip=True) if tit.small else ""
        for x in tit.find_all(["big", "small"]):
            x.extract()
        titolo = tit.get_text(" ", strip=True)
        comune = comune_del_luogo(luogo, cfg)
        if "vendita" not in contratto.lower() or comune is None or _tipo_no(titolo):
            continue
        info = it.select_one(".info")
        t = info.get_text(" ", strip=True) if info else ""
        loc, bag = re.search(r"(\d+)\s*Local", t), re.search(r"(\d+)\s*Bagn", t)
        mq = re.search(r"([\d.]+)\s*m²", t)
        rif = it.select_one(".codeid")
        img = it.find("data-img")
        out.append(Listing(
            source="infinity", source_id=a["href"].rstrip("/").rsplit("/", 1)[-1], url=a["href"],
            titolo=titolo.capitalize() + (f" - {luogo}" if luogo else "") + (f" ({rif.get_text(' ', strip=True)})" if rif else ""),
            prezzo=num((it.select_one(".price") or a).get_text(" ", strip=True)),
            mq=float(mq.group(1)) if mq else None, locali=int(loc.group(1)) if loc else None,
            bagni=int(bag.group(1)) if bag else None, agenzia="InfinityCasa", privato=False,
            indirizzo=luogo or None, coord_precise=False, comune=comune,
            foto=(img.get("src") if img is not None else None) or _img(it),
        ))
    return out, n


def infinity_scheda(html: str, l: Listing) -> Listing:
    el = BeautifulSoup(html, "lxml").select_one(".immobili-description")
    if el is not None:
        if el.p and "descrizione" in el.p.get_text().lower():
            el.p.extract()
        t = el.get_text(" ", strip=True)
        if len(t) > len(l.descrizione or ""):
            l.descrizione = t
    return l


def infinity(cfg: dict, client) -> tuple[list[Listing], bool]:
    from .base import BloccatoError
    tutti: dict[str, Listing] = {}
    for page in range(1, int(get_agenzie(cfg, "max_pagine", 40)) + 1):
        url = f"{INFINITY}/it/risultati-della-ricerca" + (f"/search/page/{page}" if page > 1 else "")
        try:
            r = client.get(url)
        except (BloccatoError, PermissionError, RuntimeError) as e:
            log.error("InfinityCasa: %s", e)
            return list(tutti.values()), False
        annunci, n = infinity_elenco(r.text, cfg)
        log.info("InfinityCasa pag %d: %d annunci, %d nei comuni seguiti", page, n, len(annunci))
        if n == 0 and page == 1:
            _pagina_vuota("InfinityCasa", r)
        nuovi = [a for a in annunci if a.source_id not in tutti]
        if n == 0 or (annunci and not nuovi):     # finite le pagine (o il sito ripete l'ultima)
            return list(tutti.values()), page > 1
        for a in annunci:
            tutti[a.source_id] = a
    return list(tutti.values()), False


# ------------------------------------------------------------------ Toscano
TOSCANO = "https://www.toscano.it"


def toscano_elenco(html: str, cfg: dict) -> list[Listing]:
    """Pagina di un'agenzia Toscano: schede "Casa in vendita, Via X, Comune"."""
    out, visti = [], set()
    for c in BeautifulSoup(html, "lxml").select("div.plp_card"):
        a = c.select_one("a.plp_card-content-info[href]") or c.select_one("a[href]")
        m = re.search(r"/comune-[a-z0-9-]+/(\d+)-([a-z0-9-]+)", a["href"] if a else "")
        h2 = c.select_one("h2")
        if not m or h2 is None or m.group(1) in visti:
            continue
        visti.add(m.group(1))
        titolo = h2.get_text(" ", strip=True)
        parti = [x.strip() for x in titolo.split(",")]
        if "vendita" not in parti[0].lower() or _tipo_no(m.group(2)) or _tipo_no(parti[0]):
            continue
        comune = comune_del_luogo(parti[-1], cfg, esatto=True) if len(parti) > 1 else None
        if comune is None:
            continue
        testo = c.get_text(" | ", strip=True)
        mq = re.search(r"([\d.,]+)\s*m²", testo)
        prezzo = euro(testo)
        img = c.select_one("img[src]")
        d = c.select_one(".description")
        desc = d.get_text(" ", strip=True) if d else ""
        via = _via_se_strada(parti[1]) if len(parti) > 2 else None
        out.append(Listing(
            source="toscano", source_id=m.group(1), url=TOSCANO + a["href"] if a["href"].startswith("/") else a["href"],
            titolo=titolo, descrizione=desc,
            prezzo=prezzo, mq=num(mq.group(1).replace(",", "")) if mq else None,
            agenzia="Toscano", privato=False, indirizzo=via, coord_precise=False, comune=comune,
            tipologia=m.group(2).split("-")[0].capitalize(), foto=img["src"] if img else None,
        ))
    return out


def toscano(cfg: dict, client) -> tuple[list[Listing], bool]:
    from .base import BloccatoError
    tutti: dict[str, Listing] = {}
    for pagina in get_agenzie(cfg, "toscano_agenzie", ["comune-verona/agenzia-immobiliare-centro-verona"]) or []:
        try:
            r = client.get(f"{TOSCANO}/{pagina}")
        except (BloccatoError, PermissionError, RuntimeError) as e:
            log.error("Toscano: %s", e)
            return list(tutti.values()), False
        for a in toscano_elenco(r.text, cfg):
            tutti[a.source_id] = a
    log.info("Toscano: %d annunci", len(tutti))
    return list(tutti.values()), bool(tutti)


# ------------------------------------------------------------------ Primacasa
PRIMACASA = "https://www.primacasa.it"


def primacasa_elenco(html: str, cfg: dict) -> list[Listing]:
    """Pagina di un'agenzia Primacasa: schede con indirizzo /immobili/{id}/residenziale-vendita/{prov}/{comune}/..."""
    per_slug = _comuni_per_slug(cfg)
    out, visti = [], set()
    for c in BeautifulSoup(html, "lxml").select("div.property-grid-item"):
        a = c.select_one("a.title-link[href]") or c.select_one("a[href*='/immobili/']")
        m = re.search(r"/immobili/(\d+)/residenziale-vendita/[a-z-]+/([a-z0-9-]+)/([a-z0-9-]+)(?:/([a-z0-9-]+))?\.html",
                      a["href"] if a else "")
        if not m or m.group(1) in visti:
            continue
        visti.add(m.group(1))
        comune = per_slug.get(m.group(2))
        tipo = m.group(4) or m.group(3)
        if comune is None or _tipo_no(tipo):
            continue
        li = [x.get_text(" ", strip=True) for x in c.select(".post-meta li")]
        mq = next((num(x) for x in li if "MQ" in x.upper()), None)
        prezzo = next((num(x) for x in li if "€" in x), None)
        nums = [x for x in li if re.fullmatch(r"\d+", x)]
        img = c.select_one("img[src]")
        ag = c.select_one(".admin-link")
        testo = (c.select_one(".property-content > div:not(.post-meta)") or c).get_text(" ", strip=True)
        out.append(Listing(
            source="primacasa", source_id=m.group(1), url=a["href"],
            titolo=f"{tipo.replace('-', ' ').capitalize()} - {a.get_text(' ', strip=True)}",
            descrizione=testo if len(testo) > 40 else "", prezzo=prezzo, mq=mq,
            bagni=int(nums[1]) if len(nums) > 1 else None,
            agenzia=f"Primacasa {ag.get_text(' ', strip=True)}" if ag else "Primacasa", privato=False,
            coord_precise=False, comune=comune, tipologia=tipo.replace("-", " ").capitalize(),
            foto=img["src"] if img else None,
        ))
    return out


def primacasa_scheda(html: str, l: Listing) -> Listing:
    m = re.search(r"maps\?q=(-?[\d.]+),(-?[\d.]+)", html)
    if m and 36 < float(m.group(1)) < 48:
        l.lat, l.lon = float(m.group(1)), float(m.group(2))
    s = BeautifulSoup(html, "lxml")
    t = s.find(string=re.compile(r"Indirizzo e mappa"))
    riga = t.find_next(string=lambda x: x.strip() and "Indirizzo" not in x) if t is not None else None
    if riga is not None:
        via = _via_se_strada(re.sub(r"\s+", " ", riga).strip().split(" - ")[0].strip())
        if via:
            l.indirizzo = via
    l.coord_precise = bool(l.lat and l.indirizzo and re.search(r"\d", l.indirizzo))
    d = s.select_one(".mb-60 p") or s.select_one("p.mb-60")
    if d is not None and len(d.get_text(" ", strip=True)) > len(l.descrizione or ""):
        l.descrizione = d.get_text(" ", strip=True)
    return l


def primacasa(cfg: dict, client) -> tuple[list[Listing], bool]:
    from .base import BloccatoError
    tutti: dict[str, Listing] = {}
    for pagina in get_agenzie(cfg, "primacasa_agenzie", []) or []:
        try:
            r = client.get(f"{PRIMACASA}/{pagina}")
        except (BloccatoError, PermissionError, RuntimeError) as e:
            log.error("Primacasa: %s", e)
            return list(tutti.values()), False
        for a in primacasa_elenco(r.text, cfg):
            tutti[a.source_id] = a
    log.info("Primacasa: %d annunci", len(tutti))
    return list(tutti.values()), bool(tutti)


# ------------------------------------------------------------------ La Tua Casa (Villafranca)
LATUACASA = "https://www.latuacasaverona.it"


def latuacasa_elenco(html: str) -> tuple[list[Listing], int]:
    """Elenco senza comune (si legge nella scheda): (annunci, schede nella pagina)."""
    out = []
    for box in BeautifulSoup(html, "lxml").select("div.box-annuncio"):
        a = box.select_one("a[href]")
        m = re.search(r"/it/([a-z0-9-]+)-(\d+)$", a["href"] if a else "")
        if not m:
            continue
        titolo = (box.select_one("h5") or a).get_text(" ", strip=True)
        if _tipo_no(titolo) or _tipo_no(m.group(1)):
            out.append(None)
            continue
        info = {}
        for x in box.select("p.list-inline-item"):
            i = x.find("i")
            k = " ".join(i.get("class", [])) if i else ""
            info[k] = num(x.get_text(" ", strip=True).split(":")[-1])
        img = re.search(r"url\(([^)]+)\)", (box.select_one(".listing-box-image") or {}).get("style", "")
                        if box.select_one(".listing-box-image") else "")
        mq = next((v for k, v in info.items() if "ruler" in k), None)
        bagni = next((v for k, v in info.items() if "bath" in k), None)
        out.append(Listing(
            source="latuacasa", source_id=m.group(2), url=LATUACASA + a["href"], titolo=titolo.capitalize(),
            prezzo=num((box.select_one(".price-box") or a).get_text(" ", strip=True)), mq=mq,
            bagni=int(bagni) if bagni else None, agenzia="La Tua Casa", privato=False, coord_precise=False,
            foto=img.group(1) if img else None,
        ))
    return [x for x in out if x is not None], len(out)


def latuacasa_scheda(html: str, l: Listing) -> Listing:
    s = BeautifulSoup(html, "lxml")
    info = {}
    for ul in s.select("ul.info-extra"):
        v = [x.get_text(" ", strip=True) for x in ul.find_all(["li", "span", "strong"]) if x.get_text(strip=True)]
        t = ul.get_text(" | ", strip=True).split(" | ")
        if len(t) >= 2:
            info[t[0]] = t[1]
    l.comune = info.get("Comune") or l.comune
    if info.get("Zona") and info.get("Zona") != l.comune:
        l.indirizzo = info.get("Zona")
    og = s.find("meta", property="og:description")
    d = max((p.get_text(" ", strip=True) for p in s.select("p.col-12")), key=len, default="")
    if len(d) > len(l.descrizione or ""):
        l.descrizione = d
    elif og is not None and len(og.get("content") or "") > len(l.descrizione or ""):
        l.descrizione = og["content"]
    return l


def latuacasa(cfg: dict, client) -> tuple[list[Listing], bool]:
    """L'elenco non dice il comune: si legge ogni scheda (una trentina) e si tengono i comuni seguiti."""
    from .base import BloccatoError
    tutti: dict[str, Listing] = {}
    try:
        for page in range(1, int(get_agenzie(cfg, "max_pagine", 40)) + 1):
            r = client.get(f"{LATUACASA}/it/immobili-in-vendita" + (f"?=&page={page}" if page > 1 else ""))
            annunci, n = latuacasa_elenco(r.text)
            nuovi = [a for a in annunci if a.source_id not in tutti]
            if n == 0 or (annunci and not nuovi):
                break
            for a in nuovi:
                tutti[a.source_id] = a
        for a in tutti.values():
            latuacasa_scheda(client.get(a.url).text, a)
            a.comune = comune_del_luogo(a.comune, cfg, esatto=True) if a.comune else None
    except (BloccatoError, PermissionError, RuntimeError) as e:
        log.error("La Tua Casa: %s", e)
        return [a for a in tutti.values() if a.comune], False
    res = [a for a in tutti.values() if a.comune]
    log.info("La Tua Casa: %d in vendita, %d nei comuni seguiti", len(tutti), len(res))
    return res, bool(tutti)


# ------------------------------------------------------------------ Immobilplace
IMMOBILPLACE = "https://immobilplace.com"


def immobilplace_candidati(xml: str, cfg: dict) -> list[str]:
    """Dalla mappa del sito, le schede con il nome di un comune seguito nell'indirizzo."""
    pezzi = set()
    for n, sl in _slug_comuni(cfg):
        pezzi.add(sl)
        pezzi.add(re.sub(r"-di-(verona|valpolicella)$", "", sl))
    pezzi |= {"lugagnano"}
    out = []
    for u in re.findall(r"<loc>(https://immobilplace\.com/immobili/[^<]+)</loc>", xml):
        sl = u.rsplit("/", 1)[-1]
        if any(re.search(r"(^|-)" + re.escape(p) + r"(-|$)", sl) for p in pezzi):
            out.append(u)
    return out


def immobilplace_scheda(html: str, url: str, cfg: dict) -> Listing | None:
    s = BeautifulSoup(html, "lxml")
    og = s.find("meta", property="og:title")
    m = re.search(r"—\s*In vendita a (.+?)\s*\|", og.get("content", "") if og else "")
    if not m:
        return None                                    # affitto o pagina diversa
    comune = comune_del_luogo(m.group(1), cfg, esatto=True)
    dati = {}
    for li in s.select("ul.scheda-dati li"):
        t = li.get_text(" | ", strip=True).split(" | ", 1)
        if len(t) == 2:
            dati[t[0]] = t[1]
    tipo = dati.get("Tipologia") or ""
    if comune is None or _tipo_no(tipo):
        return None
    rel = {}
    for sc in s.find_all("script", type="application/ld+json"):
        try:
            for g in json.loads(sc.string or "").get("@graph", []):
                if g.get("@type") == "RealEstateListing":
                    rel = g
        except (ValueError, AttributeError):
            continue
    sez = s.select_one("section.scheda-desc")
    desc = sez.get_text(" ", strip=True).removeprefix("Descrizione").strip() if sez else (rel.get("description") or "")
    img = rel.get("image") or []
    via = re.search(r"Indirizzo:\s*([^,\n]+)", desc)
    from ..cleaning import mq_dal_testo
    return Listing(
        source="immobilplace", source_id=url.rsplit("/", 1)[-1], url=url,
        titolo=rel.get("name") or url.rsplit("/", 1)[-1].replace("-", " ").capitalize(),
        descrizione=desc, prezzo=num((rel.get("offers") or {}).get("price")),
        mq=num(re.split(r"mq", dati.get("Superficie", ""))[0]) or mq_dal_testo(desc),
        bagni=int(num(dati["Bagni"])) if num(dati.get("Bagni")) else None,
        piano=piano(dati.get("Piano")), agenzia="Immobilplace", privato=False, coord_precise=False,
        indirizzo=_via_se_strada(via.group(1).strip()) if via else None,
        comune=comune, tipologia=tipo or None, foto=img[0] if isinstance(img, list) and img else None,
    )


def immobilplace(cfg: dict, client) -> tuple[list[Listing], bool]:
    """La mappa del sito elenca tutte le schede (Trentino, Brescia, Verona...): si leggono quelle dei comuni seguiti."""
    from .base import BloccatoError
    try:
        candidati = immobilplace_candidati(client.get(f"{IMMOBILPLACE}/sitemap-immobili.xml").text, cfg)
        out = []
        for u in candidati:
            l = immobilplace_scheda(client.get(u).text, u, cfg)
            if l is not None:
                out.append(l)
    except (BloccatoError, PermissionError, RuntimeError) as e:
        log.error("Immobilplace: %s", e)
        return [], False
    log.info("Immobilplace: %d schede guardate, %d in vendita nei comuni seguiti", len(candidati), len(out))
    return out, bool(candidati)


# ------------------------------------------------------------------ elenco dei lettori
def get_agenzie(cfg: dict, chiave: str, default=None):
    return (cfg.get("agenzie") or {}).get(chiave, default)


# sito -> (lettore dell'elenco, lettore della scheda o None se l'elenco basta, nome)
LETTORI = {
    "rinaldi": (rinaldi, rinaldi_scheda, "Rinaldi Case"),
    "piasente": (piasente, piasente_scheda, "Piasente"),
    "okcasa": (okcasa, okcasa_scheda, "OK Casa"),
    "gabetti": (gabetti, None, "Gabetti"),
    "dove": (dove, dove_scheda, "Dove.it"),
    "iad": (iad, iad_scheda, "iad"),
    "tempocasa": (tempocasa, tempocasa_scheda, "Tempocasa"),
    "engel": (engel, engel_scheda, "Engel & Völkers"),
    "remax": (remax, None, "RE/MAX"),
    "borgotrento": (borgotrento, borgotrento_scheda, "Borgo Trento Case"),
    "infinity": (infinity, infinity_scheda, "InfinityCasa"),
    "toscano": (toscano, None, "Toscano"),
    "primacasa": (primacasa, primacasa_scheda, "Primacasa"),
    "latuacasa": (latuacasa, None, "La Tua Casa"),     # schede già lette nell'elenco
    "immobilplace": (immobilplace, None, "Immobilplace"),  # idem
}


# siti con il punto della mappa nella scheda: si rilegge la scheda finché la posizione non è precisa
CON_MAPPA = {"rinaldi", "okcasa", "dove", "tempocasa", "primacasa"}


def arricchisci(client, l: Listing) -> Listing:
    _, scheda, nome = LETTORI[l.source]
    if scheda is None:               # l'elenco dà già tutto
        return l
    try:
        r = client.get(l.url)
        return scheda(r.text, l)
    except Exception as e:  # noqa: BLE001
        log.warning("%s: scheda non scaricata %s: %s", nome, l.url, e)
        return l

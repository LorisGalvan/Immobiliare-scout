"""Siti delle agenzie di Vicenza e dintorni (prova del 30/12/2026: rispondono alle richieste semplici).

Come per Verona ogni sito ha il suo lettore: legge tutto l'elenco una volta e tiene solo gli annunci
dei comuni seguiti; la scheda si scarica solo per gli annunci nuovi. Qui restano anche negozi e uffici
(possibili cambi d'uso, li smista poi ``commerciali.py``).
"""
from __future__ import annotations

import json
import logging
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..models import Listing
from ..cleaning import mq_dal_testo
from ..normalize import coord, num, piano, si_no
from .agenzie import (LETTORI, CON_MAPPA, _pagina_vuota, _piano, _via_se_strada, euro, get_agenzie, slug_semplice,
                      via_nel_testo)

log = logging.getLogger(__name__)

_NO = re.compile(r"terren|lott[oi]\b|garage|\bbox\b|post[oi] auto|capannon|attivit|azienda")
_AFFITTO = re.compile(r"\baffitt(?!at)|locazion")
_TIPI = ("appartament", "miniappartament", "mini", "monolocal", "bilocal", "trilocal", "quadrilocal", "monocamer", "bicamer",
         "tricamer", "quadricamer", "attic", "mansard", "loft", "duplex", "villett", "vill", "bifamiliar", "trifamiliar",
         "schiera", "rustic", "casal", "casolar", "cas[ae]", "palazz", "porzion", "stabil", "residenz", "abitazion",
         "negozi", "uffici", "locale commercial", "local[ei] commercial", "laborator", "magazzin", "albergo", "hotel")
_TIPO = re.compile(r"\b(?:" + "|".join(_TIPI) + r")\w*", re.I)


def tipo_no(tipo: str | None) -> bool:
    """Cose che non sono case né locali trasformabili. "Trilocale con garage" resta, "Garage con
    appartamento" no: conta quello che è scritto per primo."""
    t = (tipo or "").lower()
    if _AFFITTO.search(t):
        return True
    no, si = _NO.search(t), _TIPO.search(t)
    return bool(no and not (si and si.start() < no.start()))


def tipo_da(titolo: str | None) -> str | None:
    """"LONGARE - Casa singola con giardino" -> "Casa"."""
    m = _TIPO.search(titolo or "")
    return m.group(0).capitalize() if m else None


# gli altri comuni della provincia, per non prendere come "in città" un annuncio di fuori
ALTRI_VICENTINI = """Agugliaro|Albettone|Alonte|Arcugnano|Arsiero|Arzignano|Asiago|Asigliano|Barbarano|Bassano|Breganze|Brendola|
Bressanvido|Brogliano|Caltrano|Calvene|Camisano|Campiglia dei Berici|Carrè|Cartigliano|Cassola|Castegnero|Castelgomberto|
Chiampo|Chiuppano|Cogollo|Cornedo|Costabissara|Creazzo|Enego|Fara Vicentino|Gallio|Gambellara|Gambugliano|Grisignano|
Grumolo|Isola Vicentina|Laghi|Lonigo|Lugo di Vicenza|Malo|Marano|Marostica|Mason|Montebello|Montecchio|Monte di Malo|
Montegalda|Montegaldella|Monteviale|Montorso|Mossano|Mussolente|Nanto|Nogarole|Nove|Noventa|Orgiano|Piovene|
Pojana|Posina|Pove|Pozzoleone|Recoaro|Roana|Romano d'Ezzelino|Rosà|Rossano|Rotzo|Salcedo|San Vito di Leguzzano|
Sandrigo|Santorso|Sarcedo|Sarego|Schiavon|Schio|Sossano|Sovizzo|Tezze|Thiene|Tonezza|Torrebelvicino|Trissino|
Val Liona|Valdagno|Valdastico|Valli del Pasubio|Velo d'Astico|Villaga|Villaverla|Zanè|Zermeghedo|Zovencedo|Zugliano"""
_FUORI = re.compile(r"\((?!VI\))[A-Z]{2}\)|\b[Pp]rovincia di (?!Vicenza)|\b(?:"
                    + re.sub(r"\s*\|\s*", "|", ALTRI_VICENTINI) + r")\b", re.I)


def comune_scritto(luogo: str | None, cfg: dict) -> str | None:
    """Comune seguito scritto per intero nel campo del luogo ("Torri di Quartesolo (VI) Marola").
    Niente nomi di quartiere: "Centro" o "San Giacomo" ci sono in ogni comune."""
    from ..territori import tutti_i_comuni
    p = " " + _piano(re.sub(r"\((?:VI|vi)\)|\b[Pp]rovincia di \w+", " ", luogo or "")) + " "
    for n in sorted(tutti_i_comuni(cfg), key=len, reverse=True):
        if f" {_piano(n)} " in p:
            return n
    return None


def _testo(el) -> str:
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)) if el is not None else ""


def _int(v) -> int | None:
    n = num(v)
    return int(n) if n else None


def _cerca(regola: str, testo: str):
    m = re.search(regola, testo, re.I)
    return m.group(1) if m else None


def _pagine(nome: str, client, indirizzo, elenco, cfg: dict) -> tuple[list[Listing], bool]:
    """Legge le pagine finché ce ne sono. ``elenco(html, cfg)`` -> (annunci dei comuni seguiti, chiavi di
    tutte le schede della pagina): se una pagina non porta schede nuove l'elenco è finito."""
    from .base import BloccatoError
    tutti: dict[str, Listing] = {}
    viste: set[str] = set()
    for page in range(1, int(get_agenzie(cfg, "max_pagine", 40)) + 1):
        try:
            r = client.get(indirizzo(page))
        except (BloccatoError, PermissionError, RuntimeError) as e:
            log.error("%s: %s", nome, e)
            return list(tutti.values()), False
        if r.status_code == 404 and page > 1:
            break
        annunci, chiavi = elenco(r.text, cfg)
        if page == 1 and not chiavi:
            _pagina_vuota(nome, r)
            return [], False
        if not set(chiavi) - viste:
            break
        viste |= set(chiavi)
        tutti.update({a.source_id: a for a in annunci})
    else:
        log.info("%s: %d schede, %d nei comuni seguiti (elenco tagliato)", nome, len(viste), len(tutti))
        return list(tutti.values()), False
    log.info("%s: %d schede, %d nei comuni seguiti", nome, len(viste), len(tutti))
    return list(tutti.values()), True


def _soldi(testo: str | None) -> float | None:
    """"€ 280.000", "265'000 €", "Euro 470.000", "€ 238.000,00", "118000"."""
    m = re.search(r"\d{1,3}(?:[.'’]\d{3})+|\d{4,}", testo or "")
    p = float(re.sub(r"\D", "", m.group(0))) if m else 0
    return p if p >= 5000 else None


def _foto(u: str | None, base: str) -> str | None:
    return urljoin(base, u) if u and not u.startswith("data:") else None


def _nuovo(fonte: str, sid: str, url: str, titolo: str, comune: str | None, agenzia: str, **kw) -> Listing:
    kw.setdefault("coord_precise", False)
    if not kw.get("mq"):
        kw["mq"] = mq_dal_testo(kw.get("descrizione") or "")
    return Listing(source=fonte, source_id=str(sid), url=url, titolo=titolo, comune=comune,
                   agenzia=agenzia, privato=False, **kw)


def _riga(testo: str, voce: str) -> str | None:
    """Valore di una voce della scheda: "...|Piano|2|..." o "...|Piano|: 2|..."."""
    m = re.search(rf"\|{voce}:?\|:?\s*([^|]+)", testo, re.I)
    return m.group(1).strip() if m else None


def _scheda(descrizione: str, mappa: str | None = None, precisa: bool = True, via: str | None = None,
            attico: bool = True):
    """Lettore di scheda: descrizione intera (``descrizione`` = dove sta nella pagina), piano, ascensore,
    via e, se il sito la dà, la posizione (``mappa`` = regola con latitudine e longitudine).
    ``via`` = dove è scritto "Vicenza Est, Via Valerio Belli 22"; ``attico=False`` se il sito scrive
    "Attico" anche per le case singole."""
    dove_via = via

    def leggi(html: str, l: Listing) -> Listing:
        s = BeautifulSoup(html, "lxml")
        for x in s(["script", "style", "noscript"]):
            x.extract()
        for x in s.select("header, footer, nav, select"):
            x.extract()
        d = max((_testo(e) for e in s.select(descrizione)), key=len, default="")
        if len(d) > len(l.descrizione or ""):
            l.descrizione = d
        t = "|" + re.sub(r"\s+", " ", s.get_text("|", strip=True)) + "|"
        p = _riga(t, "Piano")
        if l.piano is None and p and len(p) < 20 and (attico or p.lower() != "attico"):
            l.piano = _piano_scritto(p)
        if l.ascensore is None:
            l.ascensore = si_no(_riga(t, "Ascensore"))
        if l.mq is None:
            l.mq = num(_riga(t, r"(?:Superficie|Metratura|Mq)") or "") or mq_dal_testo(l.descrizione)
        via = _via_se_strada(_riga(t, "Indirizzo")) or _via_se_strada(l.indirizzo) or _via_pulita(l.descrizione)
        if dove_via and (v := _via_se_strada(_testo(s.select_one(dove_via)).rsplit(",", 1)[-1].strip())):
            via = v
        if via:
            l.indirizzo = via
        m = re.search(mappa, html, re.S) if mappa else None
        if m:
            c = m.groupdict()
            lat, lon = coord(c["lat"]), coord(c["lon"])
            if lat and lon and 45 < lat < 46.2 and 10.8 < lon < 12.2:
                if precisa:
                    l.lat, l.lon, l.coord_precise = lat, lon, True
                elif not via:                 # centro della zona: meglio della via solo se la via manca
                    l.lat, l.lon, l.coord_precise = lat, lon, False
        return l
    return leggi


def _via_pulita(testo: str | None) -> str | None:
    """Come ``via_nel_testo`` ma "Viale Trieste In posizione interna" -> "Viale Trieste"."""
    v = via_nel_testo(testo)
    return re.split(r" (?:In|A|Al|Alla|Nel|Nella|Il|La|Proponiamo|Vendesi|Vicenza)\b", v)[0] if v else None


_ORDINALI = ["terra", "primo", "secondo", "terzo", "quarto", "quinto", "sesto", "settimo", "ottavo", "nono"]


def _piano_scritto(p: str | None) -> str | None:
    t = (p or "").strip().lower()
    if t.startswith("t,"):                      # "T, 1": parte dal piano terra
        return "T"
    return str(_ORDINALI.index(t)) if t in _ORDINALI[1:] else piano(p)


# ------------------------------------------------------------------ RisorseImmobiliari (molte piccole agenzie)
RISORSE = "https://www.risorseimmobiliari.it"


def risorse_elenco(html: str, cfg: dict):
    s = BeautifulSoup(html, "lxml")
    out, chiavi = [], []
    for el in s.select(".property-item.elemento[data-codann]"):
        sid, link = el["data-codann"], el.get("data-permalink") or ""
        chiavi.append(sid)
        titolo = _testo(el.select_one("h2"))
        luogo = titolo.rsplit(" a ", 1)[-1]
        c = comune_scritto(luogo, cfg)
        if c is None or tipo_no(titolo):
            continue
        img = el.select_one("a.oc-item img")
        via = re.search(r" in ((?:via|viale|piazza|strada|contr\S+|corso|borgo|vicolo)\b.+?)(?: in zona .+)? a ", titolo, re.I)
        zona = re.search(r" in zona (.+?) a ", titolo)
        out.append(_nuovo("risorse", sid, urljoin(RISORSE, link), titolo, c,
                          _testo(el.select_one(".logo_age")) or "RisorseImmobiliari",
                          prezzo=euro(_testo(el.select_one("li.prezzo"))), mq=num(_testo(el.select_one("li.mq b"))),
                          locali=_int(_testo(el.select_one("li.vani b"))), bagni=_int(_testo(el.select_one("li.bagni b"))),
                          indirizzo=via.group(1) if via else zona.group(1) if zona else None,
                          tipologia=re.split(r" in | a |/", titolo)[0],
                          descrizione=_testo(el.select_one(".testo")),
                          foto=_foto(img.get("src"), RISORSE) if img is not None else None))
    return out, chiavi


def risorse(cfg: dict, client):
    tutti, ok = [], True
    for cat in ("R", "C"):                    # residenziale e commerciale
        a, c = _pagine(f"RisorseImmobiliari {cat}", client,
                       lambda p, cat=cat: f"{RISORSE}/Vicenza/immobili_in-vendita_Vicenza"
                                          f"{f'_pag{p}' if p > 1 else ''}.html?cod_categoria={cat}", risorse_elenco, cfg)
        tutti += a
        ok = ok and c
    return tutti, ok


# ------------------------------------------------------------------ Retecasa
RETECASA = "https://www.retecasa.it"


def retecasa_elenco(html: str, cfg: dict):
    s = BeautifulSoup(html, "lxml")
    out, chiavi = [], []
    for el in s.select(".items .item"):
        a = el.select_one("a.title[href]")
        m = re.search(r"/annuncio/.*-(\d+)$", a["href"]) if a is not None else None
        if not m:
            continue
        chiavi.append(m.group(1))
        # h3 "rif. X Bicamere Caldogno Vicenza" (Vicenza è la provincia), h4 "Appartamento in vendita Caldogno"
        titolo = re.sub(r"^rif\. \S+ | Vicenza$", "", _testo(a))
        tipo, _, luogo = _testo(el.select_one("h4")).partition(" in vendita ")
        c = comune_scritto(luogo, cfg)
        if c is None or tipo_no(tipo) or tipo_no(tipo_slug(a["href"])):
            continue
        fig = [_testo(f) for f in el.select(".meta figure")]
        img = el.find("img")
        out.append(_nuovo("retecasa", m.group(1), a["href"], titolo, c, "Retecasa",
                          prezzo=_soldi(_testo(el.select_one(".price, .price-grid"))),
                          mq=num(fig[0].replace("m 2", "").replace("m2", "")) if fig else None,
                          bagni=_int(fig[2]) if len(fig) > 2 else None,
                          tipologia=(tipo_da(titolo) or tipo) if tipo == "Commerciale" else tipo,
                          descrizione=_testo(el.select_one(".description p")),
                          foto=_foto(img.get("data-lazy") or img.get("src"), RETECASA) if img is not None else None))
    return out, chiavi


def tipo_slug(url: str) -> str:
    return url.rstrip("/").rsplit("/", 1)[-1].replace("-", " ")


def retecasa(cfg: dict, client):
    """Per comune (l'elenco della provincia ha oltre 40 pagine); un comune senza annunci dà una pagina vuota."""
    from ..territori import provincia_di, tutti_i_comuni
    from .base import BloccatoError
    tutti: dict[str, Listing] = {}
    ok = True
    for cat in ("residenziale", "commerciale"):
        for n in [x for x in tutti_i_comuni(cfg) if provincia_di(cfg, x).lower() in ("vi", "vicenza")]:
            viste: set[str] = set()
            for page in range(1, int(get_agenzie(cfg, "max_pagine", 40)) + 1):
                url = f"{RETECASA}/it/{cat}/vendita/vicenza/{slug_semplice(n)}" + (f"/p/{page}" if page > 1 else "")
                try:
                    r = client.get(url)
                except (BloccatoError, PermissionError, RuntimeError) as e:
                    log.error("Retecasa %s: %s", n, e)
                    ok = False
                    break
                annunci, chiavi = retecasa_elenco(r.text, cfg)
                if r.status_code >= 400 or not set(chiavi) - viste:
                    break
                viste |= set(chiavi)
                tutti.update({a.source_id: a for a in annunci if a.comune == n})
                if not any(a.comune == n for a in annunci):
                    break                     # comune senza annunci: il sito mostra il resto della provincia
    log.info("Retecasa: %d annunci nei comuni seguiti", len(tutti))
    return list(tutti.values()), ok and bool(tutti)


# ------------------------------------------------------------------ Stabilia e Cost (stesso gestionale, pulsante "avanti")
def _pagine_modulo(nome: str, client, url: str, elenco, cfg: dict):
    """Elenchi dove la pagina dopo si chiede con il modulo della pagina (ASP.NET, ``lnkNext``)."""
    from .base import BloccatoError
    tutti: dict[str, Listing] = {}
    viste: set[str] = set()
    try:
        r = client.get(url)
        for page in range(1, int(get_agenzie(cfg, "max_pagine", 40)) + 1):
            annunci, chiavi = elenco(r.text, cfg)
            if not chiavi and page == 1:
                _pagina_vuota(nome, r)
                return [], False
            if not set(chiavi) - viste:
                break
            viste |= set(chiavi)
            tutti.update({a.source_id: a for a in annunci})
            if "lnkNext" not in r.text:
                break
            campi = {i["name"]: i.get("value", "") for i in
                     BeautifulSoup(r.text, "lxml").select("form#aspnetForm input[type=hidden][name]")}
            campi["__EVENTTARGET"] = "ctl00$ContentPlaceHolderMain$lnkNext"
            r = client.post_form(url, campi)
    except (BloccatoError, PermissionError, RuntimeError) as e:
        log.error("%s: %s", nome, e)
        return list(tutti.values()), False
    log.info("%s: %d schede, %d nei comuni seguiti", nome, len(viste), len(tutti))
    return list(tutti.values()), True


def _zona_dopo(luogo: str) -> str | None:
    """"Vicenza (VI) PONTE ALTO" -> "Ponte Alto"."""
    z = re.split(r"\(VI\)", luogo, flags=re.I)[-1].strip(" -") if "(" in luogo else ""
    return z.title() or None


STABILIA = "https://www.stabilia.it"


def stabilia_elenco(html: str, cfg: dict):
    s = BeautifulSoup(html, "lxml")
    out, chiavi = [], []
    for el in s.select(".link-immobile[data-link]"):
        link = el["data-link"]
        sid = _cerca(r"/immobile/(\d+)", link)
        if not sid:
            continue
        chiavi.append(sid)
        tipo, t = _testo(el.select_one("h4")), _testo(el)
        luogo = next((_testo(p) for p in el.select("p") if "(VI)" in _testo(p)), "")
        c = comune_scritto(luogo.split("(")[0], cfg)
        if c is None or tipo_no(tipo):
            continue
        img = el.find("img")
        out.append(_nuovo("stabilia", sid, STABILIA + link, img.get("alt") or tipo, c, "Stabilia",
                          prezzo=_soldi(_testo(el.select_one(".fp_price"))), mq=num(_cerca(r"Mq: ?([\d.]+)", t)),
                          bagni=_int(_cerca(r"Bagni: ?(\d+)", t)), tipologia=tipo, indirizzo=_zona_dopo(luogo),
                          foto=_foto(img.get("src"), STABILIA)))
    return out, chiavi


def stabilia(cfg, client):
    return _pagine_modulo("Stabilia", client, f"{STABILIA}/immobili.html?contratto=vendita", stabilia_elenco, cfg)


COST = "https://www.costimmobiliare.it"


def cost_elenco(html: str, cfg: dict):
    s = BeautifulSoup(html, "lxml")
    out, chiavi = [], []
    for el in s.select(".property"):
        a = el.select_one("h4 a[href^='/immobile/']")
        sid = _cerca(r"/(\d+)/?$", a["href"]) if a is not None else None
        if not sid:
            continue
        chiavi.append(sid)
        titolo, t = _testo(a), _testo(el.select_one(".property-details"))
        c = comune_scritto(titolo.rsplit(" a ", 1)[-1], cfg)
        if c is None or tipo_no(titolo):
            continue
        img = el.find("img")
        out.append(_nuovo("cost", sid, COST + a["href"], titolo, c, "Cost Immobiliare",
                          prezzo=_soldi(_testo(el.select_one(".property-price"))), mq=num(_cerca(r"([\d.]+) mq", t)),
                          tipologia=titolo.rsplit(" a ", 1)[0], descrizione=_testo(el.select_one(".property-text")),
                          indirizzo=(_testo(el.select_one(".property-address strong")) or "").title() or None,
                          foto=_foto(img.get("src"), COST) if img is not None else None))
    return out, chiavi


def cost(cfg, client):
    return _pagine_modulo("Cost Immobiliare", client, f"{COST}/immobili/?contratto=VENDITA", cost_elenco, cfg)


# ------------------------------------------------------------------ Canova Real Estate (una pagina)
CANOVA = "https://www.canovarealestate.it"


def canova_elenco(html: str, cfg: dict):
    s = BeautifulSoup(html, "lxml")
    out, chiavi = [], []
    for el in s.select("a.scheda-immobile[href]"):
        sid = _cerca(r"c=([\w-]+)", el["href"])
        if not sid:
            continue
        chiavi.append(sid)
        luogo, _, tipo = _testo(el.select_one(".scheda-immobile__comune")).partition(",")
        c = comune_scritto(luogo, cfg)
        if c is None or "vendita" not in tipo.lower() or tipo_no(tipo):
            continue
        t, img = _testo(el.select_one(".scheda-immobile__dati")), el.find("img")
        titolo = _testo(el.find("h3"))
        out.append(_nuovo("canova", sid, f"{CANOVA}/{el['href'].lstrip('/')}", titolo, c, "Canova Real Estate",
                          prezzo=_soldi(_testo(el.select_one(".sch-cifra, [class*=prezzo]"))), mq=num(_cerca(r"([\d.]+) m", t)),
                          locali=_int(_cerca(r"(\d+) local", t)), bagni=_int(_cerca(r"(\d+) bagn", t)),
                          tipologia=tipo.replace("in vendita", "").strip(), indirizzo=_via_pulita(titolo),
                          foto=_foto(img.get("src"), CANOVA + "/") if img is not None else None))
    return out, chiavi


def canova(cfg, client):
    return _pagine("Canova", client, lambda p: f"{CANOVA}/immobili?contratto[]=vendita&pagina={p}", canova_elenco, cfg)


# ------------------------------------------------------------------ Maison David
MAISON = "https://www.maisondavid.com"


def maison_elenco(html: str, cfg: dict):
    s = BeautifulSoup(html, "lxml")
    out, chiavi = [], []
    for el in s.select("article.card[data-reference]"):
        a = el.find("a", href=re.compile("/immobili/"))
        if a is None:
            continue
        sid = el["data-reference"]
        chiavi.append(sid)
        titolo, t = _testo(el.find("h3")), _testo(el)
        c = comune_scritto((el.get("data-location") or "").split("·")[0], cfg)
        if c is None or tipo_no(el.get("data-type")) or re.search(r"/ ?mese|affitt", t, re.I):
            continue
        img = el.find("img")
        zona = (el.get("data-location") or "").partition("·")[2].strip()
        out.append(_nuovo("maisondavid", sid, a["href"], titolo, c, "Maison David",
                          prezzo=_soldi(el.get("data-price")), mq=num(_cerca(r"([\d.]+) ?m[q²]", t)),
                          bagni=_int(_cerca(r"(\d+) bagn", t)), tipologia=el.get("data-type"),
                          indirizzo=_via_pulita(titolo) or zona or None,
                          foto=_foto(img.get("src"), MAISON) if img is not None else None))
    return out, chiavi


def maison(cfg, client):
    return _pagine("Maison David", client, lambda p: f"{MAISON}/immobili/" + (f"page/{p}/" if p > 1 else ""),
                   maison_elenco, cfg)


# ------------------------------------------------------------------ Immobiliare DueVi
DUEVI = "https://www.immobiliareduevi.it"


def duevi_elenco(html: str, cfg: dict):
    s = BeautifulSoup(html, "lxml")
    out, chiavi = [], []
    for box in s.select(".elementor-image-box-wrapper"):
        a = box.select_one(".elementor-image-box-title a[href*='/immobile/']")
        if a is None:
            continue
        sid = a["href"].rstrip("/").rsplit("/", 1)[-1]
        chiavi.append(sid)
        titolo = _testo(a)
        c = comune_scritto(titolo, cfg)
        if c is None or tipo_no(titolo):
            continue
        el = box
        for _ in range(4):
            el = el.parent
        t = [x.strip() for x in el.get_text("|", strip=True).split("|")]
        prezzo = next((x for x in reversed(t) if re.fullmatch(r"[\d.]{4,}(?: ?€)?", x)), None)
        img = box.find("img")
        out.append(_nuovo("duevi", sid, a["href"], titolo, c, "Immobiliare DueVi", prezzo=_soldi(prezzo),
                          mq=num(_cerca(r"([\d.]+) mq", " ".join(t))), tipologia=tipo_da(titolo),
                          foto=_foto(img.get("src"), DUEVI) if img is not None else None))
    return out, chiavi


def duevi(cfg, client):
    return _pagine("Immobiliare DueVi", client, lambda p: f"{DUEVI}/immobili-in-vendita/" + (f"page/{p}/" if p > 1 else ""),
                   duevi_elenco, cfg)


# ------------------------------------------------------------------ Abitare a Vicenza (una pagina)
ABITARE = "https://abitareavicenza.it"


def abitare_elenco(html: str, cfg: dict):
    s = BeautifulSoup(html, "lxml")
    out, chiavi = [], []
    for el in s.select(".e-loop-item"):
        a = el.find("a", href=re.compile(r"/property/"))
        if a is None:
            continue
        sid = a["href"].rstrip("/").rsplit("/", 1)[-1]
        chiavi.append(sid)
        t, h2 = _testo(el), [_testo(x) for x in el.find_all("h2")]
        titolo = _testo(el.find("h3"))
        c = comune_scritto(h2[0] if h2 else "", cfg)
        if c is None or "Prezzo di vendita" not in t or tipo_no(titolo):
            continue
        img, li = el.find("img"), [_testo(x) for x in el.select("li")]
        out.append(_nuovo("abitare", sid, a["href"], titolo, c, "Abitare a Vicenza",
                          prezzo=next((euro(x) for x in h2 if euro(x)), None), mq=num(_cerca(r"([\d.]+) m²", t)),
                          bagni=_int(li[1]) if len(li) > 1 else None, locali=_int(li[2]) if len(li) > 2 else None,
                          descrizione=max((_testo(p) for p in el.find_all("p")), key=len, default=""),
                          tipologia=tipo_da(titolo),
                          indirizzo=_via_pulita(" ".join(_testo(p) for p in el.find_all("p"))),
                          foto=_foto(img.get("data-src") or img.get("src"), ABITARE) if img is not None else None))
    return out, chiavi


def abitare(cfg, client):
    return _pagine("Abitare a Vicenza", client, lambda p: f"{ABITARE}/immobili/" + (f"page/{p}/" if p > 1 else ""),
                   abitare_elenco, cfg)


# ------------------------------------------------------------------ Europa e Vicentina (stesso gestionale)
def _gestionale_elenco(fonte: str, base: str, agenzia: str):
    def elenco(html: str, cfg: dict):
        s = BeautifulSoup(html, "lxml")
        out, chiavi = [], []
        for el in s.select(".property, .property-container"):
            a = el.select_one("h4 a[href], h3 a[href]")
            sid = _cerca(r"/it/[\w-]+-(\d+)$", a["href"]) if a is not None else None
            if not sid:
                continue
            chiavi.append(sid)
            titolo = _testo(a)
            if tipo_no(titolo) or tipo_no(tipo_slug(a["href"])):
                continue
            icone = [_testo(x) for x in el.select(".property_footer span, .property-features span")]   # mq, camere, bagni
            st = _cerca(r"url\(['\"]?([^'\")]+)", str(el))
            out.append(_nuovo(fonte, sid, base + a["href"], titolo, None, agenzia,
                              prezzo=_soldi(_testo(el.select_one(".property_price, h4 span"))),
                              mq=num(icone[0]) if icone else None, bagni=_int(icone[2]) if len(icone) > 2 else None,
                              descrizione=_testo(el.select_one(".property_description p, p.line-clamp")),
                              foto=_foto(st, base)))
        return out, chiavi
    return elenco


def _gestionale_scheda(html: str, l: Listing, cfg: dict) -> None:
    """Il comune (e il tipo: può essere un terreno) c'è solo nella scheda."""
    t = "|" + re.sub(r"\s+", " ", BeautifulSoup(html, "lxml").get_text("|", strip=True)) + "|"
    l.tipologia = _riga(t, "Tipologia")
    l.comune = None if tipo_no(l.tipologia) else comune_scritto(_riga(t, "Comune"), cfg)
    l.indirizzo = _riga(t, "Zona")
    _SCHEDA_EUROPA(html, l)


def _gestionale(fonte: str, base: str, agenzia: str):
    def leggi(cfg, client):
        from .base import BloccatoError
        tutti, ok = _pagine(agenzia, client, lambda p: f"{base}/it/immobili-in-vendita?page={p}",
                            _gestionale_elenco(fonte, base, agenzia), cfg)
        try:
            for l in tutti:
                _gestionale_scheda(client.get(l.url).text, l, cfg)
        except (BloccatoError, PermissionError, RuntimeError) as e:
            log.error("%s: %s", agenzia, e)
            ok = False
        res = [l for l in tutti if l.comune]
        log.info("%s: %d case nei comuni seguiti", agenzia, len(res))
        return res, ok
    return leggi


# ------------------------------------------------------------------ Tosetto (tutto nell'elenco, diviso per tipo)
TOSETTO = "https://www.tosettoimmobiliare.com"


def tosetto_elenco(html: str, cfg: dict, tipo_pagina: str = ""):
    """Non c'è una scheda: il collegamento porta al punto della pagina. Il comune è scritto in "Zona" o
    "Località"; se non c'è l'immobile è in città (l'agenzia lavora a Vicenza)."""
    s = BeautifulSoup(html, "lxml")
    out, chiavi = [], []
    for el in s.select(".blocco"):
        p = el.select_one(".dx p")
        if p is None:
            continue
        righe = [r.strip() for r in p.get_text("\n", strip=True).split("\n") if r.strip()]
        dati = dict(re.split(r":\s*", r, maxsplit=1) for r in righe if ":" in r)
        rif = _cerca(r"Rif\.?\s*(.+)", righe[0]) if righe else None
        if not rif:
            continue
        sid = re.sub(r"\W+", "", rif)
        chiavi.append(sid)
        tipo = righe[1] if len(righe) > 1 and ":" not in righe[1] else tipo_pagina
        luogo = f"{dati.get('Zona', '')} {dati.get('Località', '')}"
        desc = _testo(max(el.select(".sx p"), key=lambda x: len(_testo(x)), default=None))
        c = comune_scritto(luogo, cfg)
        if c is None:
            if _FUORI.search(luogo):
                continue
            c = "Vicenza"
        if tipo_no(tipo) or "vendut" in " ".join(righe).lower():
            continue
        img = el.select_one("img[src*=fotoimm]")
        ancora = el.select_one(".sx a[id]")
        out.append(_nuovo("tosetto", sid, "", f"{tipo.capitalize()} {dati.get('Località', '')}".strip(), c,
                          "Tosetto Immobiliare", prezzo=_soldi(dati.get("Prezzo")),
                          mq=num(_cerca(r"(\d[\d.]*)", dati.get("Superficie", ""))), tipologia=tipo.capitalize() or None,
                          descrizione=desc, indirizzo=(_via_pulita(dati.get("Località")) or _via_pulita(desc)
                                     or dati.get("Zona") or dati.get("Località")),
                          foto=_foto(img.get("src"), TOSETTO) if img is not None else None))
        out[-1].url = "#" + ancora["id"].replace(" ", "%20") if ancora is not None else ""
    return out, chiavi


def tosetto(cfg, client):
    from .base import BloccatoError
    tutti: dict[str, Listing] = {}
    viste = 0
    try:
        for scat in get_agenzie(cfg, "tosetto_tipi", [1, 2, 3, 4, 5, 6, 7, 8, 9, 14]):
            url = f"{TOSETTO}/immobili.php?cat=1&scat={scat}"
            annunci, chiavi = tosetto_elenco(client.get(url).text, cfg)
            viste += len(chiavi)
            for a in annunci:
                a.url = url + a.url
                tutti.setdefault(a.source_id, a)
    except (BloccatoError, PermissionError, RuntimeError) as e:
        log.error("Tosetto: %s", e)
        return list(tutti.values()), False
    log.info("Tosetto: %d schede, %d nei comuni seguiti", viste, len(tutti))
    return list(tutti.values()), viste > 0


# ------------------------------------------------------------------ Dotti Casa (una pagina)
DOTTI = "https://www.dotticasa.it"


def dotticasa_elenco(html: str, cfg: dict):
    s = BeautifulSoup(html, "lxml")
    out, chiavi = [], []
    for a in s.select("a.tease[href*='/immobile/']"):
        sid = _cerca(r"/immobile/(\d+)", a["href"])
        if not sid:
            continue
        chiavi.append(sid)
        titolo = _testo(a.select_one(".tease-price p"))
        tipo, _, luogo = titolo.partition(" in Vendita a ")
        c = comune_scritto(luogo, cfg)
        if not luogo or c is None or tipo_no(tipo):
            continue
        li, img = [_testo(x) for x in a.select("li")], a.find("img")
        desc = _testo(a.select_one(".tease-description"))
        out.append(_nuovo("dotticasa", sid, a["href"], titolo, c, "Dotti Casa",
                          prezzo=euro(_testo(a.select_one(".tease-info"))),
                          mq=next((num(_cerca(r"([\d.]+) ?m", x)) for x in li if re.search(r"\d ?m", x)), None),
                          bagni=_int(li[1]) if len(li) > 1 else None, tipologia=tipo, descrizione=desc,
                          foto=_foto(img.get("src"), DOTTI) if img is not None else None))
    return out, chiavi


def dotticasa(cfg, client):
    return _pagine("Dotti Casa", client, lambda p: f"{DOTTI}/annunci" + (f"?page={p}" if p > 1 else ""), dotticasa_elenco, cfg)


# ------------------------------------------------------------------ Giuliato e Battistin
GIULIATO = "https://giuliatobattistin.it"


def giuliato_elenco(html: str, cfg: dict):
    s = BeautifulSoup(html, "lxml")
    out, chiavi = [], []
    for a in s.select("a.el-item[href]"):
        m = re.search(r"/ad/([\w-]+),\d+/[^/]*,(\d+)$", a["href"])
        if not m:
            continue
        chiavi.append(m.group(2))
        titolo, tipo = _testo(a.find("h3")), m.group(1).replace("-", " ")
        c = comune_scritto(titolo, cfg)
        if c is None or tipo_no(tipo):
            continue
        img = a.find("img")
        out.append(_nuovo("giuliato", m.group(2), GIULIATO + a["href"], titolo, c, "Giuliato e Battistin",
                          prezzo=_soldi(_testo(a.select_one(".price_val"))), tipologia=tipo.capitalize(),
                          foto=_foto(img.get("src"), GIULIATO) if img is not None else None))
    return out, chiavi


def giuliato(cfg, client):
    return _pagine("Giuliato e Battistin", client,
                   lambda p: f"{GIULIATO}/it/vendita" + (f"?start={8 * (p - 1)}" if p > 1 else ""), giuliato_elenco, cfg)


# ------------------------------------------------------------------ Immobiliare DAM (una pagina)
DAM = "https://www.immobiliaredam.it"


def dam_elenco(html: str, cfg: dict):
    s = BeautifulSoup(html, "lxml")
    out, chiavi = [], []
    for el in s.select(".property-item"):
        a = el.select_one("h4 a[href*='cod_annuncio']")
        if a is None:
            continue
        sid = _cerca(r"cod_annuncio=(\d+)", a["href"])
        chiavi.append(sid)
        titolo = _testo(a)
        c = comune_scritto(_testo(el.select_one(".nomecomune")), cfg)
        if c is None or tipo_no(titolo):
            continue
        img, t = el.find("img"), _testo(el.select_one(".area"))
        out.append(_nuovo("dam", sid, urljoin(DAM, a["href"]), titolo, c, "Immobiliare DAM",
                          prezzo=euro(_testo(el.select_one(".price"))), mq=num(_cerca(r"([\d.]+) Mq", t)),
                          locali=_int(_cerca(r"(\d+) Vani", t)), descrizione=_testo(el.select_one(".testo")),
                          tipologia=tipo_da(titolo),
                          foto=_foto(img.get("data-original") or img.get("src"), DAM) if img is not None else None))
    return out, chiavi


def dam(cfg, client):
    return _pagine("Immobiliare DAM", client,
                   lambda p: f"{DAM}/web/immobili.asp?tipo_contratto=V&language=ita&pagref=109127"
                             + (f"&num_page={p}" if p > 1 else ""), dam_elenco, cfg)


# ------------------------------------------------------------------ Iconacasa (agenzia di Vicenza Est)
ICONACASA = "https://www.iconacasa.com"


def iconacasa_elenco(html: str, cfg: dict):
    s = BeautifulSoup(html, "lxml")
    out, chiavi = [], []
    for el in s.select(".ip-overview-row[data-rel]"):
        a = el.select_one("a[href*='/property/']")
        if a is None:
            continue
        chiavi.append(el["data-rel"])
        box = el.select_one(".property-text")
        tipo, t = _testo(el.select_one(".span-lot-type")), _testo(box)
        c = comune_scritto(_testo(el.select_one(".span-lot-type + span")), cfg)
        if c is None or "vendita" not in _testo(el.select_one(".sale_btn")).lower() or tipo_no(tipo):
            continue
        via = _cerca(r"-((?:via|viale|piazza|strada|contra|corso|borgo|vicolo)-[a-z-]+?)(?:-\d+)?$", a["href"])
        img = _cerca(r"url\(['\"]?([^'\")]+)", str(el.select_one(".img_area") or ""))
        out.append(_nuovo("iconacasa", el["data-rel"], ICONACASA + a["href"], _testo(el.find("h6")), c, "Iconacasa Vicenza",
                          prezzo=euro(_testo(el.select_one(".sale_amount"))), mq=num(_cerca(r"Area M ?2 ([\d.]+)", t)),
                          locali=_int(_cerca(r"Locali (\d+)", t)), bagni=_int(_cerca(r"Bagni (\d+)", t)), tipologia=tipo,
                          indirizzo=via.replace("-", " ").title() if via else None,
                          descrizione=_testo(el.select_one(".ip-overview-short-desc")), foto=_foto(img, ICONACASA)))
    return out, chiavi


def iconacasa(cfg, client):
    tutti, ok = [], True
    for ag in get_agenzie(cfg, "iconacasa_agenzie", ["127-iconacasa-vicenza-est"]):
        a, c = _pagine("Iconacasa", client, lambda p, ag=ag: f"{ICONACASA}/index.php/agenzie/companyproperties/{ag}"
                                                            f"?start={20 * (p - 1)}", iconacasa_elenco, cfg)
        tutti += a
        ok = ok and c
    return tutti, ok


# ------------------------------------------------------------------ Von Poll
VONPOLL = "https://www.von-poll.com"


def vonpoll_elenco(html: str, cfg: dict):
    m = re.search(r'(\{"@context":"https://schema.org","@type":"ItemList".*?)\s*</script>', html, re.S)
    voci = json.loads(m.group(1)).get("itemListElement") or [] if m else []
    out, chiavi = [], []
    for v in voci:
        url, x = v.get("url") or "", v.get("item") or {}
        sid = _cerca(r"-(\d{6,})$", url)
        if not sid:
            continue
        chiavi.append(sid)
        ind, titolo = x.get("address") or {}, x.get("name") or ""
        c = comune_scritto(ind.get("addressLocality"), cfg)
        prezzo = float((x.get("offers") or {}).get("price") or 0) or None
        if c is None or tipo_no(titolo) or (prezzo and prezzo < 10000):       # sotto 10.000 € sono affitti
            continue
        zona = ind.get("addressRegion")
        out.append(_nuovo("vonpoll", sid, url, titolo, c, "Von Poll", prezzo=prezzo,
                          mq=num((x.get("floorSize") or {}).get("value")), 
                          indirizzo=None if zona and re.search(r"\(VI\)|^Veneto$", zona) else zona,
                          tipologia=tipo_da(titolo),
                          foto=_foto(x.get("image"), VONPOLL)))
    return out, chiavi


def vonpoll(cfg, client):
    return _pagine("Von Poll", client, lambda p: f"{VONPOLL}/it/case-in-vendita/vicenza" + (f"?page={p}" if p > 1 else ""),
                   vonpoll_elenco, cfg)


# ------------------------------------------------------------------ elenco dei lettori
_SCHEDA_EUROPA = _scheda(".property_text, .description-wrapper")
_LATLON = r'data-lat="(?P<lat>[\d.,]+)"[^>]*data-l(?:on|ng)="(?P<lon>[\d.,]+)"'

LETTORI.update({
    "risorse": (risorse, _scheda("[itemprop=description], .descrizione, .testo"), "RisorseImmobiliari"),
    "retecasa": (retecasa, _scheda(".details .box p, .box p.py-5"), "Retecasa"),
    "stabilia": (stabilia, _scheda(".listing_single_description", _LATLON, precisa=False), "Stabilia"),
    "cost": (cost, _scheda(".property-description > p", attico=False), "Cost Immobiliare"),
    "canova": (canova, _scheda("#descrizione, .im-descr p"), "Canova Real Estate"),
    "maisondavid": (maison, _scheda(".detail-copy"), "Maison David"),
    "duevi": (duevi, _scheda(".elementor-widget-theme-post-content, .elementor-widget-text-editor"), "Immobiliare DueVi"),
    "abitare": (abitare, _scheda(".elementor-widget-theme-post-content, .elementor-widget-text-editor"), "Abitare a Vicenza"),
    "europa": (_gestionale("europa", "https://immeuropa.it", "Immobiliare Europa"), lambda html, l: l, "Immobiliare Europa"),
    "vicentina": (_gestionale("vicentina", "https://www.vicentinaimmobiliare.it", "Vicentina Immobiliare"),
                  lambda html, l: l, "Vicentina Immobiliare"),      # schede già lette nell'elenco
    "tosetto": (tosetto, lambda html, l: l, "Tosetto Immobiliare"),  # non ha schede
    "dotticasa": (dotticasa, _scheda(".single-immobile__description",
                                     r"coords\s*=\s*\[\s*(?P<lon>[\d.]+)\s*,\s*(?P<lat>[\d.]+)"), "Dotti Casa"),
    "giuliato": (giuliato, _scheda(".uk-width-2-3\\@m", r'"lat":\s*"?(?P<lat>[\d.]+)"?\s*,\s*"lng":\s*"?(?P<lon>[\d.]+)'),
                 "Giuliato e Battistin"),
    "dam": (dam, _scheda(".imm-det-des", _LATLON), "Immobiliare DAM"),
    "iconacasa": (iconacasa, _scheda(".detail_text p", via=".detail_text .fleft"), "Iconacasa Vicenza"),
    "vonpoll": (vonpoll, _scheda("[class*=description]"), "Von Poll"),
})
CON_MAPPA.update({"dotticasa", "giuliato", "dam"})

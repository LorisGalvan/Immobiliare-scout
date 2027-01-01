"""Doppio controllo della zona: la posizione sulla mappa è coerente con quello che dice l'annuncio?

Capita che un annuncio finisca nella microzona sbagliata: l'indirizzo manca e il portale mette il
punto in centro città, oppure le coordinate sono sbagliate. Esempio vero: un appartamento a San
Michele Extra messo in Centro storico. Così la mediana €/mq del centro si abbassa e l'annuncio
sembra un affare che non è.

Tre controlli:

1. **Luogo scritto nell'annuncio** (titolo, indirizzo, descrizione): se l'annuncio dice che
   l'immobile è a San Michele Extra (o a Borgo Roma, a Lugagnano, a San Giovanni Lupatoto…) e la
   microzona assegnata è lontana da lì, la zona è da verificare. Si guarda la microzona e non il
   punto preciso: una zona grande che comprende il luogo citato va bene. Non contano i luoghi citati come
   vicinanza ("a 5 minuti da Borgo Venezia", "comodo a San Zeno") né i nomi di vie, chiese e
   ospedali ("via San Zeno", "ospedale di Borgo Trento"). Se l'annuncio cita più luoghi e almeno
   uno è vicino alla zona, va bene così. Gli annunci con via e numero civico non si controllano:
   la loro posizione è affidabile (il caso tipico da segnalare è l'indirizzo senza civico, che il
   portale mette nel centro del comune).
   I luoghi vengono da: i nomi delle tue microzone (Borgo Trento, S Michele Extra…), i comuni
   dell'hinterland con le loro frazioni (``controllo_zona.frazioni``) e i quartieri senza una zona
   col loro nome (``controllo_zona.luoghi``, con un punto e un raggio).
2. **Punto generico**: tanti immobili diversi, di inserzionisti diversi, quasi tutti senza numero
   civico, tutti nello stesso identico punto. È il centro del comune (o della via) dove il portale
   mette gli annunci senza indirizzo, non la posizione vera.

3. **Comune che non seguiamo** (``comuni_fuori``): l'annuncio dice che la casa è in un altro comune della
   provincia (``data/comuni_province.json``), ma il portale l'ha messa in uno dei nostri. Esempio vero: una
   villa a Mozzecane pubblicata sotto Villafranca. Vale anche se c'è il numero civico, perché la via si cerca
   nel comune sbagliato, e anche se lo dice solo il doppione di un altro portale.

Gli annunci segnalati restano sul sito con un avviso, ma non entrano nella valutazione della
microzona (niente mediane, scostamento, occasione, frazionabili) finché la zona non è corretta.
Correzione a mano: ``controllo_zona.correzioni`` (uid -> microzona giusta); falsi allarmi:
``controllo_zona.ignora``.
"""
from __future__ import annotations

import json
import logging
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass

from shapely.geometry import Point
from shapely.ops import unary_union

from .config import ROOT
from .doppioni import distanza_m, via_civico
from .geo.geocode import recapito
from .geo.microzones import MicrozoneSet
from .indirizzo_agenzia import nome_agenzia
from .models import Listing

log = logging.getLogger(__name__)

FLAG = "zona da verificare"

# Quartieri di Verona che danno il nome alle tue microzone: (nome, come si scrive nel testo,
# pezzi del nome della microzona separati da |, serve "zona/quartiere" davanti perché è una parola
# comune). I nomi generici (centro storico, stadio, cittadella) valgono solo per gli annunci del
# comune principale: "in pieno centro storico" a Bussolengo è il centro di Bussolengo.
_SAN = r"s(?:an(?:ta|to)?|ant['’]|\.)?"
_S = _SAN + r"\s*"
QUARTIERI = [
    ("Centro storico", r"centro\s+storico(?!\s+(?:di|del|della|dello)\b)|citt[aà]\s+antica",
     "centro storico|citta antica", False),
    ("Borgo Trento", r"borgo\s+trento", "borgo trento", False),
    ("Ponte Crencano", r"(?:ponte\s+)?crencano", "crencano", False),
    ("Valdonega", r"valdonega", "valdonega", False),
    ("Borgo Nuovo", r"borgo\s+nuovo", "borgo nuovo", False),
    ("San Zeno", r"(?:borgo\s+)?" + _S + r"zeno", "s zeno", False),
    ("Cittadella", r"cittadella", "cittadella", True),
    ("Veronetta", r"veronetta", "veronetta", False),
    ("Borgo Venezia", r"borgo\s+venezia", "borgo venezia", False),
    ("Borgo Trieste", r"borgo\s+trieste", "borgo trieste", False),
    ("San Michele Extra", _S + r"michele(?:\s+extra)?", "s michele extra", False),
    ("Chievo", r"chievo", "chievo", False),
    ("Borgo Milano", r"borgo\s+milano", "borgo milano", False),
    ("Stadio", r"stadio", "stadio", True),
    ("San Massimo", _S + r"massimo", "s massimo", False),
    ("Santa Lucia", _S + r"lucia", "s lucia", False),
]

# quartieri con un nome che è anche una parola comune: serve "zona/quartiere" davanti
_PAROLE_COMUNI = {"Stadio", "Casale", "Gogna", "Ferrovieri"}
_GENERICI = {"Centro storico", "Stadio", "Cittadella"}

# il luogo è citato come vicinanza, non come posizione dell'immobile
_VICINO = re.compile(
    r"vicin|pochi\s+(?:minuti|passi|metri|km|chilometri)|minut|passi\s+da|distan|comod|raggiung|direzione"
    r"|verso|confin|collegat|adiacen[tz]|limitrof|prossimit|accanto|di\s+fronte|\bkm\b|chilometri|metri\s+da"
    r"|servit|tra\s|fra\s|oltre|rispetto|come\s|tipo\s|anche\s+(?:a|in|per)\b|altr[ie]\s|nostr[aie]\s+(?:sede|uffic)",
    re.I)
# il nome fa parte di una via, una chiesa, un ospedale… ("via San Zeno", "ospedale di Borgo Trento")
_NOME_DI = re.compile(
    r"(?:\bvia|viale|v\.le|corso|c\.so|piazza|p\.zza|p\.za|piazzale|vicolo|strada|stradone|lungadige|largo|porta"
    r"|chiesa|basilica|parrocchia|ospedale|policlinico|stazione|scuol[ae]|istituto|liceo|polo|cimitero|parco"
    r"|santuario|abbazia|ponte|circonvallazione|tangenziale|uscita|casello)\s+(?:di\s+|del\s+|della\s+)?$", re.I)
_ZONA_DAVANTI = re.compile(r"(?:zona|quartiere|rione|borgo|localit[aà]|loc\.)\s*$", re.I)
_FINE_FRASE = re.compile(r"[.;!?\n]")


def _piano(s: str | None) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\b(?:san|santa|santo|sant|s)\b\.?\s*", "s ", s.replace("'", " ").replace("’", " "))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", s)).strip()


def _regex_nome(nome: str) -> str:
    """"San Giovanni Lupatoto" -> regex che accetta anche "S. Giovanni Lupatoto", "Castel d'Azzano"
    anche senza apostrofo."""
    parole = re.findall(r"[A-Za-zÀ-ÿ]+", nome)
    pezzi = []
    for p in parole:
        if p.lower() in ("san", "santa", "santo", "sant"):
            pezzi.append(_SAN)
        else:
            pezzi.append(re.escape(p))
    return r"[\s'’.-]*".join(pezzi)


@dataclass
class Luogo:
    nome: str
    regex: re.Pattern
    geom: object                 # shapely in metri (poligoni) o punto
    tolleranza_m: float
    serve_zona: bool = False
    citta: str = ""                  # mercato: un luogo di Verona non vale per gli annunci di Vicenza
    solo_principale: bool = False    # nome generico: vale solo per gli annunci del comune principale


def luoghi(zone: MicrozoneSet, cfg: dict) -> list[Luogo]:
    """Tutti i luoghi riconoscibili nel testo, con la loro forma sulla mappa."""
    c = cfg.get("controllo_zona", {}) or {}
    tol_q = float(c.get("tolleranza_quartiere_m", 800))
    tol_c = float(c.get("tolleranza_comune_m", 500))
    out: list[Luogo] = []
    if not len(zone):
        return out
    to_m = zone._to_m
    from .territori import capoluoghi, citta_di, norm, principale
    citta, citta_grandi, verona = citta_di(cfg), capoluoghi(cfg), principale(cfg)
    # QUARTIERI sono di Verona: "Vicenza Santa Lucia" non c'entra
    nomi_piani = [(_piano(z.nome), z) for z in zone.zone
                  if citta.get(norm(z.props.get("comune") or verona), verona) == verona]
    for nome, rx, pezzi, serve in QUARTIERI:
        geoms = [to_m(z.geom) for n, z in nomi_piani if any(p in n for p in pezzi.split("|"))]
        if geoms:
            out.append(Luogo(nome, re.compile(r"\b(?:" + rx + r")\b", re.I), unary_union(geoms), tol_q, serve,
                             solo_principale=nome in _GENERICI))
    # comuni (tranne il principale: "a 10 km da Verona" lo scrivono tutti) e loro frazioni
    for l in out:
        l.citta = verona
    # quartieri delle altre città: dal nome scritto nelle microzone (geo/abitati.py)
    quartieri: dict[tuple, list] = defaultdict(list)
    for z in zone.zone:
        if z.props.get("quartiere") and z.props["quartiere"] != "Centro storico":
            quartieri[(z.props["quartiere"], citta.get(norm(z.props.get("comune") or ""), verona))].append(to_m(z.geom))
    for (nome, c_citta), geoms in quartieri.items():
        out.append(Luogo(nome, re.compile(r"\b" + _regex_nome(nome) + r"\b", re.I), unary_union(geoms), tol_q,
                         serve_zona=nome in _PAROLE_COMUNI, citta=c_citta))
    per_comune: dict[str, list] = defaultdict(list)
    for z in zone.zone:
        per_comune[str(z.props.get("comune") or "")].append(to_m(z.geom))
    frazioni = {_piano(k): v or [] for k, v in (c.get("frazioni") or {}).items()}
    for comune, geoms in per_comune.items():
        if not comune:
            continue
        forma = unary_union(geoms)
        c_citta = citta.get(norm(comune), verona)
        nomi = [] if norm(comune) in citta_grandi else [comune]
        nomi += [re.sub(r"\s+di\s+(Verona|Valpolicella)$", "", comune)] if " di " in comune and nomi else []
        for n in dict.fromkeys(nomi):
            out.append(Luogo(comune, re.compile(r"\b" + _regex_nome(n) + r"\b", re.I), forma, tol_c, citta=c_citta))
        for f in frazioni.get(_piano(comune), []):
            out.append(Luogo(f"{f} ({comune})", re.compile(r"\b" + _regex_nome(f) + r"\b", re.I), forma, tol_c,
                             citta=c_citta))
    # quartieri senza una microzona col loro nome: un punto e un raggio
    for x in c.get("luoghi", []) or []:
        try:
            p = to_m(Point(float(x["lon"]), float(x["lat"])))
        except (KeyError, TypeError, ValueError):
            continue
        rx = "|".join(_regex_nome(n) for n in [x["nome"], *(x.get("alias") or [])])
        out.append(Luogo(x["nome"], re.compile(r"\b(?:" + rx + r")\b", re.I), p, float(x.get("raggio_m", 1500)),
                         bool(x.get("serve_zona", False)), citta=x.get("citta") or verona))
    return out


def citazioni(testo: str, luogo: Luogo) -> int:
    """Quante volte il testo dice che l'immobile è in quel luogo (escluse vicinanze e nomi di vie)."""
    n = 0
    for m in luogo.regex.finditer(testo or ""):
        prima = testo[max(0, m.start() - 70):m.start()]
        fine = [x.end() for x in _FINE_FRASE.finditer(prima)]
        frase = prima[fine[-1]:] if fine else prima
        if _NOME_DI.search(prima[-30:]) or _VICINO.search(frase[-45:]):
            continue
        if luogo.serve_zona and not _ZONA_DAVANTI.search(prima[-15:]):
            continue
        n += 1
    return n


# nomi di comuni che sono anche parole comuni, laghi, vini o frazioni nostre: serve "comune di" davanti
_COMUNI_AMBIGUI = {"Garda", "Terrazzo", "Nove", "Malo", "Soave", "Laghi", "Palù", "Rosà", "Posina", "Pedemonte", "Pianezze",
                   "Foza", "Nanto", "Belfiore"}
_AGENZIA_DAVANTI = re.compile(r"\b(?:agenzia|studio|affiliato|filiale|sede|uffici?o?|tecnocasa|tempocasa|tecnorete|gabetti"
                              r"|iconacasa|re/?max|grimaldi|immobiliare)\s+(?:[\w&'.]+\s+){0,2}(?:di\s+|a\s+|-\s*)?$", re.I)
_PER = re.compile(r"\b(?:per|da|dal|e|o)\s+$", re.I)       # "strada per Mozzecane", "Villafranca e Mozzecane"
# "di Mozzecane" dice dov'è la casa solo dopo comune/centro/frazione o un posto ("a Campagnola di Zevio"), non in
# "castello di Illasi", "marmo rosa di Asiago", "Bortolo Montemezzi di Vigasio"
_DI = re.compile(r"\b(?:di\s+|d['’]\s?)$", re.I)
_DI_LUOGO = re.compile(r"\b(?:comune|centro(?:\s+storico)?|cuore|paese|frazione|localit[aà]|territorio|zona|campagn[ae]|piazza)\s+di\s+$"
                       r"|\b(?:[Aa]|[Ii]n|[Ll]oc\.|[Ll]ocalit[aà]|[Ff]razione)\s+[A-ZÀ-Ù][\w'’]+(?:\s+[A-ZÀ-Ù][\w'’]+)?\s+di\s+$")
_ELENCO = re.compile(r"\bcomuni\b", re.I)             # "l'agenzia opera sui comuni di Vicenza, Trissino, Arzignano..."


def comuni_fuori(cfg: dict) -> list[tuple[str, re.Pattern]]:
    """Comuni delle nostre province che il bot non segue: (nome, come si scrive, con la maiuscola)."""
    from .territori import norm, tutti_i_comuni
    try:
        province = json.loads((ROOT / "data" / "comuni_province.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    seguiti = {norm(c) for c in tutti_i_comuni(cfg)}
    out = []
    for nome in (n for nn in province.values() for n in nn):
        if norm(nome) in seguiti:
            continue
        rx = rf"\b(?:{_regex_nome(nome)}|{_regex_nome(nome.upper())})\b"
        if nome in _COMUNI_AMBIGUI:
            rx = r"(?<=[Cc]omune di )" + rx
        out.append((nome, re.compile(rx)))
    return out


def comune_fuori(testo: str, fuori: list[tuple[str, re.Pattern]]) -> tuple[str, int] | None:
    """(comune non seguito, posizione nel testo) se il testo dice che la casa è lì."""
    testo = testo or ""
    for nome, rx in fuori:
        for m in rx.finditer(testo):
            prima = testo[max(0, m.start() - 70):m.start()]
            frase = _FINE_FRASE.split(prima)[-1]
            if re.search(r"(?:,\s*[A-ZÀ-Ù][^,.;:\d]{2,30}){2},\s*$", prima) \
                    or re.search(r",\s*$", prima) and re.match(r"\s*,", testo[m.end():]):
                continue                            # un nome in mezzo a un elenco di comuni
            if _NOME_DI.search(prima[-30:]) or _VICINO.search(frase) or _AGENZIA_DAVANTI.search(prima) \
                    or _PER.search(prima) or _ELENCO.search(frase) \
                    or _DI.search(prima) and not _DI_LUOGO.search(prima) or recapito(testo, m.start(), m.end()):
                continue
            return nome, m.start()
    return None


def _km(m: float) -> str:
    return f"{m / 1000:.1f} km".replace(".", ",") if m >= 1000 else f"{m:.0f} m"


def _segna(l: Listing, motivo: str) -> None:
    l.flags = sorted({f for f in l.flags if not f.startswith(FLAG)} | {f"{FLAG}: {motivo}"})


def segnalato(flags) -> bool:
    return any(isinstance(f, str) and f.startswith(FLAG) for f in (flags or []))


_CIVICO_TITOLO = re.compile(r"\b(?:via|viale|corso|piazza|piazzale|vicolo|strada|stradone|lungadige|largo|contr[aà]"
                            r")\s+[^,\d]{3,40}?\s(\d{1,4})\s?[a-z]?\b", re.I)


_ZONE_DEL_PORTALE = ("immobiliare", "idealista")


def ha_civico(l: Listing) -> bool:
    """Indirizzo con numero civico (nell'indirizzo o nel titolo): la posizione è quella vera."""
    return bool(via_civico(l.indirizzo)[1] or _CIVICO_TITOLO.search(l.titolo or ""))


def _testo(l: Listing) -> str:
    # Immobiliare e Idealista aggiungono a titolo e indirizzo il nome di una loro zona larga
    # ("Chievo" anche per via Gardesane, "Borgo Roma" fino a Cadidavid): conta solo la descrizione
    if l.source.startswith(_ZONE_DEL_PORTALE):
        return l.descrizione or ""
    return f"{l.titolo or ''}. {l.indirizzo or ''}. {l.descrizione or ''}"


def _link_doppioni(l: Listing) -> list[str]:
    """Dalle righe "fonte: url (inserzionista, prezzo€)" di ``doppioni.descrivi``."""
    return [m.group(0) for d in l.doppioni or [] if (m := re.search(r"https?://\S+", str(d)))]


def _luogo_nel_testo(l: Listing, posti: list[Luogo], forma_zona, principale: bool,
                     citta: str | None = None) -> str | None:
    """Si confronta il luogo con la MICROZONA assegnata, non col punto preciso: se la microzona
    tocca il luogo citato (es. una zona grande che contiene Montorio) la valutazione è giusta."""
    testo = _testo(l)
    citati = []
    for luogo in posti:
        if luogo.solo_principale and not principale or citta and luogo.citta and luogo.citta != citta:
            continue
        if citazioni(testo, luogo):
            citati.append((luogo, luogo.geom.distance(forma_zona)))
    if not citati or any(d <= luogo.tolleranza_m for luogo, d in citati):
        return None
    luogo, d = min(citati, key=lambda x: x[1])
    return f"l'annuncio dice {luogo.nome}, ma sulla mappa è in {l.microzona}, a {_km(d)} da lì"


def _punti_generici(listings: list[Listing], cfg: dict) -> dict[str, str]:
    c = cfg.get("controllo_zona", {}) or {}
    raggio = float(c.get("punto_generico_raggio_m", 15))
    min_imm = int(c.get("punto_generico_min_immobili", 6))
    min_ins = int(c.get("punto_generico_min_inserzionisti", 3))
    con = [l for l in listings if l.lat is not None and l.lon is not None and l.microzona]
    celle: dict[tuple, list[Listing]] = defaultdict(list)
    for l in con:
        celle[(round(l.lat, 4), round(l.lon, 4))].append(l)
    trovati: dict[str, str] = {}
    visti: set[tuple] = set()
    for chiave, gruppo in sorted(celle.items(), key=lambda kv: -len(kv[1])):
        if chiave in visti or len(gruppo) < 2:
            continue
        l0 = gruppo[0]
        vicini = [x for k in ((chiave[0] + a / 1e4, chiave[1] + b / 1e4) for a in (-1, 0, 1) for b in (-1, 0, 1))
                  for x in celle.get((round(k[0], 4), round(k[1], 4)), []) if distanza_m(l0, x) <= raggio]
        immobili = {(round((x.mq or 0) / 5), round((x.prezzo or 0) / 5000)) for x in vicini}
        inserzionisti = {"privato" if x.privato else (nome_agenzia(x.agenzia) or x.source) for x in vicini}
        senza_civico = [x for x in vicini if not ha_civico(x)]
        if len(immobili) < min_imm or len(inserzionisti) < min_ins or len(senza_civico) * 2 < len(vicini):
            continue
        visti.add(chiave)
        for x in senza_civico:      # chi ha via e civico è davvero lì
            trovati.setdefault(x.uid, f"posizione generica: {len(immobili)} immobili di {len(inserzionisti)} "
                                      f"inserzionisti diversi nello stesso punto ({x.microzona}), senza indirizzo preciso")
    return trovati


def controlla(listings: list[Listing], zone: MicrozoneSet | None, cfg: dict,
              testi: dict[str, str] | None = None) -> dict[str, str]:
    """Segna (flag ``zona da verificare: …``) gli annunci la cui posizione non torna.
    ``testi``: descrizioni di tutti gli annunci per link, per leggere anche quelle dei doppioni.
    Applica prima le correzioni a mano. Restituisce {uid: motivo}."""
    c = cfg.get("controllo_zona", {}) or {}
    if not c.get("attivo", True):
        return {}
    correzioni = c.get("correzioni") or {}
    ignora = set(c.get("ignora", []) or []) | set(correzioni)
    for l in listings:
        if l.uid in correzioni:
            l.microzona = correzioni[l.uid]
            l.flags = [f for f in l.flags if not f.startswith(FLAG)]
    trovati: dict[str, str] = {}
    if zone is not None and len(zone):
        from .territori import citta_di, norm, principale
        posti = luoghi(zone, cfg)
        princ = _piano((cfg.get("territorio") or {}).get("comune") or "Verona")
        comune_zona = {z.nome: _piano(z.props.get("comune") or princ) for z in zone.zone}
        citta_zona = {z.nome: citta_di(cfg).get(norm(z.props.get("comune") or ""), principale(cfg)) for z in zone.zone}
        forme = {z.nome: zone._to_m(z.geom) for z in zone.zone}
        for l in listings:
            if l.uid in ignora or not l.microzona or l.microzona not in forme or l.source == "pvp":
                continue
            # con via e civico la posizione è affidabile; il nome del quartiere nel titolo dei portali
            # è spesso una zona larga ("Chievo" anche per via Gardesane): si controllano gli altri
            if l.coord_precise and ha_civico(l):
                continue
            motivo = _luogo_nel_testo(l, posti, forme[l.microzona], comune_zona.get(l.microzona, princ) == princ,
                                       citta_zona.get(l.microzona))
            if motivo:
                trovati[l.uid] = motivo
    fuori = comuni_fuori(cfg)
    for l in listings:
        if l.uid in ignora or l.source == "pvp":
            continue
        altri = [(testi or {}).get(u) or "" for u in _link_doppioni(l)]
        for testo in [_testo(l), *altri]:
            if trovato := comune_fuori(testo, fuori):
                trovati[l.uid] = f"l'annuncio dice {trovato[0]}, un comune che non seguiamo" + \
                    (f", ma è pubblicato in {l.microzona}" if l.microzona else "")
                break
    for uid, motivo in _punti_generici([l for l in listings if l.uid not in ignora], cfg).items():
        trovati.setdefault(uid, motivo)

    for l in listings:
        if l.uid in trovati:
            _segna(l, trovati[l.uid])
    if trovati:
        log.warning("annunci con la zona da verificare (fuori dalle mediane): %d", len(trovati))
        per_zona: dict[str, int] = defaultdict(int)
        for l in listings:
            if l.uid in trovati:
                per_zona[l.microzona or "senza zona"] += 1
                log.info("  zona da verificare | %s | %s | %s", l.uid, trovati[l.uid], l.url)
        log.info("  zona da verificare per microzona: %s",
                 ", ".join(f"{z} {n}" for z, n in sorted(per_zona.items(), key=lambda x: -x[1])))
    return trovati


__all__ = ["FLAG", "controlla", "citazioni", "luoghi", "segnalato"]

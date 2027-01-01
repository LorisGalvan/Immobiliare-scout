"""Negozi, uffici e laboratori da trasformare in casa (cambio di destinazione d'uso).

Prima il bot li scartava come "tipologia". Ora, se ``commerciali.attivo`` è vero, li tiene da parte:
- NON entrano nelle mediane delle case (come le aste);
- si confrontano con il prezzo delle case **nuove o ottime** della stessa microzona (quanto varrebbe
  da appartamento finito), con una stima grezza dei costi della trasformazione;
- dal testo si leggono gli indizi a favore (cambio d'uso già citato, altezza, bagno...) e contro
  (centro commerciale, zona industriale, seminterrato, troppo piccolo...).

I capannoni restano scartati: il cambio d'uso in residenziale è quasi sempre impossibile.
"""
from __future__ import annotations

import datetime as dt
import re

import numpy as np
import pandas as pd

from .models import Listing

TIPI_DEFAULT = ["negozio", "locale commerciale", "ufficio", "laboratorio", "magazzino"]

# tipologia scritta dal portale -> tipo commerciale (il primo che corrisponde)
_DA_TIPOLOGIA = [
    (re.compile(r"capannon|industrial|albergh|hotel|terren|box|garage|posto auto", re.I), None),
    (re.compile(r"negoz|bottega|vetrin|\bshops?\b|\bretail", re.I), "negozio"),
    (re.compile(r"uffic|studio\s+professional|direzional|\boffices?\b", re.I), "ufficio"),
    (re.compile(r"laborator|workshop", re.I), "laboratorio"),
    (re.compile(r"magazzin|deposit|storage|warehouse", re.I), "magazzino"),
    (re.compile(r"commercial|locale\b|locali\b|attivit[aà]|premises?|business-asset", re.I), "locale commerciale"),
]
# parole che dicono che è (anche) una casa: allora la tipologia non è commerciale
_RESIDENZIALE = re.compile(r"appartament|bilocal|trilocal|quadrilocal|monolocal|plurilocal|attico|mansard|"
                           r"villa|villett|casa|loft|rustic|residenzial|abitazion|porzione|indipendente", re.I)
# titolo che inizia con il tipo, quando la tipologia manca (es. "Negozio in vendita, via ...")
_TITOLO = re.compile(r"^\W*(?:vendesi|vendo|in\s+vendita|vendita)?\s*(negozio|locale\s+commerciale|ufficio|"
                     r"laboratorio|magazzino)\b", re.I)

# titolo che dice da solo cos'è, anche se il portale non dà la tipologia o la sbaglia
# ("Capannone in Via Pitagora", "Locale in Via Cavour, 23", "Bar / Tabacchi")
_INIZIO = r"^\W*(?:vendesi|vendo|in\s+vendita|vendita)?\s*"
_TITOLO_ESCLUSO = re.compile(_INIZIO + r"(capannon[ei]|(?:edificio|immobile|area|locale)\s+(?:industriale|produttiv[oa])|"
                             r"albergo|hotel|terreno)\b", re.I)
_TITOLO_LOCALE = re.compile(_INIZIO + r"(?:local[ei]\s+(?:in|a|commercial[ei])\b|(?:bar|pub|ristorante|pizzeria|tabacch\w+|"
                            r"gelateria|pasticceria|trattoria|osteria|edicola)\b)", re.I)


def _testa(titolo: str) -> str:
    """Il titolo senza il luogo: in "Capannone in Via Villa, Villafranca" la parola "villa" non è una casa."""
    return re.split(r"\s+(?:in\s+(?!vendita)|a\s+)|,", titolo.strip(), maxsplit=1)[0]


def _titoli(l: Listing) -> list[str]:
    """Dove sta scritto cos'è: il titolo e, per Idealista via Apify, l'indirizzo ("Capannone in Via Pitagora")."""
    if l.source == "pvp":            # le aste hanno la loro categoria
        return []
    return [t for t in (l.titolo, l.indirizzo if l.source == "idealista" else None) if t]


def titolo_escluso(l: Listing) -> str | None:
    """"capannone", "hotel"...: il titolo dice che non è una casa e non può diventarlo."""
    for t in _titoli(l):
        m = _TITOLO_ESCLUSO.search(t)
        if m and not _RESIDENZIALE.search(_testa(t)):
            return m.group(1).lower()
    return None


def titolo_locale(l: Listing) -> bool:
    return any(_TITOLO_LOCALE.search(t) and not _RESIDENZIALE.search(_testa(t)) for t in _titoli(l))


def attivo(cfg: dict) -> bool:
    return bool((cfg.get("commerciali") or {}).get("attivo", False))


def cerca_sui_portali(cfg: dict) -> bool:
    """Ricerche in più (a pagamento) per negozi e uffici su Idealista e Subito."""
    c = cfg.get("commerciali") or {}
    return bool(c.get("attivo", False) and c.get("cerca_sui_portali", False))


def tipo_commerciale(l: Listing, cfg: dict) -> str | None:
    """Tipo commerciale da tenere ("negozio", "ufficio"...) o None se è una casa o un tipo escluso."""
    if not attivo(cfg) or titolo_escluso(l):
        return None
    tipi = [t.lower() for t in (cfg.get("commerciali") or {}).get("tipologie", TIPI_DEFAULT)]
    tip = (l.tipologia or "").strip()
    # le aste del PVP hanno "Asta giudiziaria - <categoria>"
    tip = re.sub(r"^asta giudiziaria\s*-?\s*", "", tip, flags=re.I)
    trovato = None
    if tip and not _RESIDENZIALE.search(tip):
        for rx, tipo in _DA_TIPOLOGIA:
            if rx.search(tip):
                trovato = tipo or "escluso"
                break
    if trovato is None and not (tip and _RESIDENZIALE.search(tip)):
        m = _TITOLO.search(l.titolo or "")
        if m and not _RESIDENZIALE.search(_testa(l.titolo or "")):
            trovato = re.sub(r"\s+", " ", m.group(1).lower())
    if trovato is None and titolo_locale(l):
        trovato = "locale commerciale"
    if not trovato or trovato == "escluso":
        return None
    return trovato if trovato in tipi else None


# annunci che vendono l'attività (bar avviato, licenza, avviamento) e non i muri: non si trasformano in casa
_ATTIVITA_TITOLO = re.compile(
    r"(?<!ex )(?<!ex-)\b(?:bar|pub|birreria|caffetteria|pizzeria|ristorant\w*|gelateria|pasticceria|panificio|osteria|"
    r"trattoria|tabacch\w*|edicola|alimentari|estetica|parrucchier\w*|barbiere|lavanderia|palestra|hamburgheria|"
    r"attivit[aà]|cessione|cedesi|licenza|avviament\w*|avviat\w*|aziendasi|tecnoazienda)\b", re.I)
_IMMOBILE_TITOLO = re.compile(r"\b(?:negozio|locale\s+commerciale|immobile|ufficio|laboratorio|magazzino|fondo)\b", re.I)
_CESSIONE = re.compile(r"cessione\s+(?:di\s+|d['’]\s*|dell['’]\s*)?(?:attivit|licenza|azienda|quote)|"
                       r"(?:cedesi|si\s+cede|cediamo|vendesi|vendo)\s+(?:avviat\w+\s+)?(?:attivit|licenza|azienda)|"
                       r"attivit[aà]\s+(?:ben\s+|già\s+)?avviat|buonuscita", re.I)
_MURI = re.compile(r"\bmur[ia]\b|compres[oa]\s+(?:l['’]\s?)?immobile|con\s+immobile|immobile\s+di\s+propriet|"
                   r"vendita\s+dell['’]\s?immobile|proprietà\s+dell['’]\s?immobile", re.I)


# "affitto muri 950 € al mese" (i muri restano di un altro), "vicino alle mura del centro storico"
_NON_I_MURI = re.compile(r"(?:affitt\w*|locazion\w*|canone)\s+(?:\w+\s+){0,2}mur[ia]\b|"
                         r"\bmura\s+(?:del|della|di|antiche|storiche|cittadin\w+|scalig\w+|medievali|veneziane|magistrali)\b", re.I)


def solo_attivita(l: Listing) -> bool:
    """Si vende l'attività senza l'immobile (le aste vendono sempre l'immobile)."""
    testo = f"{l.titolo or ''}. {l.descrizione or ''}"
    if l.source == "pvp" or _MURI.search(_NON_I_MURI.sub(" ", testo)):
        return False
    titolo = l.titolo or ""
    if _ATTIVITA_TITOLO.search(titolo) and not _IMMOBILE_TITOLO.search(titolo):
        return True
    return bool( _CESSIONE.search(testo))


# piano scritto solo nel testo: il piano terra vince ("piano terra e primo piano" è un negozio su strada)
_TERRA = re.compile(r"piano\s+terra|pian\s*terreno|piano\s+strada|(?:fronte|su|sulla)\s+strada|vetrin", re.I)
_ALTRO_PIANO = re.compile(r"\b(?:(primo)|(secondo)|(terzo)|(quarto)|(quinto))\s+(?:e\s+ultimo\s+)?piano\b|"
                          r"\bpiano\s+(?:(primo)|(secondo)|(terzo)|(quarto)|(quinto))\b", re.I)


def piano_dal_testo(l: Listing) -> str | None:
    testo = f"{l.titolo or ''}. {l.descrizione or ''}"
    if _TERRA.search(testo):
        return "T"
    m = _ALTRO_PIANO.search(testo)
    if m:
        return str(next(i for i, g in enumerate(m.groups()) if g) % 5 + 1)
    return "S" if re.search(r"seminterrat|piano\s+interrato", testo, re.I) else None


class AreeProduttive:
    """Zone industriali di OpenStreetMap (landuse=industrial) dei comuni seguiti."""

    def __init__(self, cfg: dict):
        import json

        from shapely.geometry import shape
        from shapely.strtree import STRtree

        from .config import resolve
        from .geo.abitati import file_produttive
        from .territori import comuni_hinterland, file_zone
        file = [file_produttive(cfg)] + [resolve(cfg, file_zone(c).replace("data/zone/", "data/zone/osm/"))
                                         for c in comuni_hinterland(cfg)]
        aree = []
        for f in file:
            try:
                aree += [shape(a) for a in json.loads(open(f, encoding="utf-8").read()).get("produttivo", [])]
            except (OSError, ValueError):
                continue                 # comune non ancora scaricato da OpenStreetMap
        self.aree = aree
        self.indice = STRtree(aree) if aree else None

    def contiene(self, l: Listing) -> bool:
        """Solo con una posizione precisa: il punto generico del comune non dice nulla."""
        if self.indice is None or l.lat is None or l.lon is None or not l.coord_precise:
            return False
        from shapely.geometry import Point
        return len(self.indice.query(Point(l.lon, l.lat), predicate="within")) > 0


# ------------------------------------------------------------------ indizi dal testo
INDUSTRIALE = "zona industriale o artigianale"      # il sito nasconde questi annunci (conversione.ts)
_PRO = [
    (r"cambi[oa]\s+(?:di\s+|della\s+)?destinazione|cambio\s+d['’]\s?uso|trasformabil|convertibil|"
     r"(?:possibilit[aà]|possibile)\s+(?:di\s+)?(?:trasformar|ricavar|realizzar|cambiar|convertir)|"
     r"(?:uso|destinazione)\s+(?:abitativ|residenzial)|ad\s+uso\s+abitativo", "cambio d'uso citato nell'annuncio"),
    (r"ex\s+(?:negozio|ufficio|laboratorio|bottega)", "\"ex\" negozio/ufficio: attività già chiusa"),
    (r"\bA\s*/\s*10\b", "ufficio A/10 (spesso più semplice da passare ad A/2)"),
    (r"(?:altezz[ae][^.\d]{0,20}|\bh\.?\s*)(?:[3-5](?:[,.]\d+)?|2[,.][789]\d*)\s*(?:m\b|metri)", "altezza adatta (≥ 2,70 m)"),
    (r"\bbagn[oi]\b|\bservizi\s+igienic|\bwc\b", "bagno già presente"),
    (r"giardin|cortil|\bcorte\b|terrazz", "giardino, corte o terrazzo"),
    (r"finestr|luminos|doppia\s+esposizione|due\s+affacci", "finestre / luminoso"),
    (r"piano\s+(?:primo|rialzato|1°)|primo\s+piano|piano\s+rialzato", "piano primo o rialzato"),
]
_CONTRO = [
    (r"centro\s+commercial|galleria\s+commercial|outlet|ipermercato", "dentro un centro commerciale"),
    (r"zona\s+industrial|\bzai\b|zona\s+artigianal|area\s+produttiv|\bd\s*/\s*[178]\b", INDUSTRIALE),
    (r"seminterrat|interrat|sotterrane|piano\s+-\s*1", "seminterrato o interrato"),
    (r"senza\s+finestr|\bcieco\b|privo\s+di\s+finestr", "senza finestre"),
    (r"(?:altezz[ae][^.\d]{0,20}|\bh\.?\s*)2(?:[,.][0-6]\d*)?\s*(?:m\b|metri)", "altezza bassa (< 2,70 m)"),
    (r"\baffittat|\blocat[oa]\b|\breddito\b|contratto\s+di\s+locazione|rendita\s+garantita|inquilin",
     "affittato: va liberato"),
    (r"cessione\s+(?:di\s+)?(?:attivit|licenza|azienda)|avviament|\blicenza\b", "vendita dell'attività, non solo del muro"),
]
_PRO_RX = [(re.compile(p, re.I), t) for p, t in _PRO]
_CONTRO_RX = [(re.compile(p, re.I), t) for p, t in _CONTRO]


def indizi(l: Listing, cfg: dict, produttive: AreeProduttive | None = None) -> tuple[list[str], list[str]]:
    """(a favore, contro) la trasformazione in casa, letti da testo, piano e superficie."""
    testo = f"{l.titolo or ''} {l.descrizione or ''}"
    pro = [t for rx, t in _PRO_RX if rx.search(testo)]
    contro = [t for rx, t in _CONTRO_RX if rx.search(testo)]
    if produttive is not None and produttive.contiene(l) and INDUSTRIALE not in contro:
        contro.insert(0, f"{INDUSTRIALE} (dalla mappa)")
    if l.piano == "S" and "seminterrato o interrato" not in contro:
        contro.append("seminterrato o interrato")
    mq_min = float((cfg.get("commerciali") or {}).get("mq_min_casa", 28))
    if l.mq and l.mq < mq_min:
        contro.append(f"meno di {mq_min:g} mq: troppo piccolo per una casa")
    if l.piano in ("T", "R") and "piano primo o rialzato" not in pro:
        contro.append("piano terra: verificare che il Comune ammetta il cambio d'uso su strada")
    return pro, contro


# ------------------------------------------------------------------ confronto con le case
def _riferimento(df: pd.DataFrame, microzona, fascia_: str, min_n: int) -> tuple[float, str]:
    """€/mq di una casa nuova o ottima nella microzona (come la scheda Calcolo operazione del sito)."""
    if not microzona or not isinstance(microzona, str):
        return np.nan, "senza zona"
    if df is None or df.empty:
        return np.nan, "nessuna casa nel campione"
    fuori = pd.Series(False, index=df.index)
    for col in ("indirizzo_agenzia", "zona_dubbia"):
        if col in df.columns:
            fuori |= df[col].fillna(False).astype(bool)
    zona = df[(df["microzona"] == microzona) & ~fuori]
    top = zona[zona["stato"].isin(["nuovo", "ottimo"])]
    for sotto, base in ((top[top["fascia"] == fascia_], f"case nuove/ottime, fascia {fascia_}"),
                        (top, "case nuove/ottime, tutte le metrature"),
                        (zona[zona["fascia"] == fascia_], f"case di ogni stato, fascia {fascia_} (prudente)")):
        if len(sotto) >= min_n:
            return float(sotto["prezzo_mq"].median()), f"{base} (n={len(sotto)})"
    return np.nan, f"campione scarso ({len(top)} case nuove/ottime)"


def analizza_commerciali(grezzi: list, df: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Un rigo per negozio/ufficio attivo (doppioni uniti), con il valore da casa finita e la stima
    grezza della trasformazione. ``grezzi`` = coppie (Listing, riga dell'archivio)."""
    if not grezzi:
        return pd.DataFrame()
    from .analysis import fascia
    from .cleaning import unisci_doppioni
    c = cfg.get("commerciali") or {}
    a = cfg.get("analisi", {})
    fr = (cfg.get("frazionamento") or {}).get("costi", {})
    fasce = a.get("fasce_mq", [[30, 50, "30/50"], [50, 70, "50/70"], [70, 100, "70/100"], [100, 10000, "100+"]])
    min_n = int(a.get("min_campione", 3))
    lavori_mq = float(c.get("lavori_mq", fr.get("lavori_mq", 650)))
    oneri_mq = float(c.get("oneri_mq", 50))
    pratiche = float(c.get("pratiche", 6000))
    adeguamenti = float(c.get("adeguamenti", 5000))
    tecnico = float(fr.get("spese_tecniche_pct", 8)) / 100
    acquisto = float(fr.get("acquisto_pct", 4)) / 100
    vendita = float(fr.get("vendita_pct", 3)) / 100
    riga = {id(l): r for l, r in grezzi}
    righe = []
    produttive = AreeProduttive(cfg)
    for l in unisci_doppioni([l for l, _ in grezzi], cfg):
        r = riga.get(id(l), {})
        testo_piano = piano_dal_testo(l)
        if not l.piano or testo_piano == "T" and tipo_commerciale(l, cfg) in ("negozio", "locale commerciale"):
            l.piano = testo_piano or l.piano      # un negozio "al piano 1" con le vetrine è su strada
        d = {**l.to_dict(), "flags": l.flags, "doppioni": l.doppioni,
             "first_seen": r.get("first_seen"), "last_seen": r.get("last_seen"), "attivo": 1,
             "prezzo_iniziale": r.get("prezzo_iniziale"), "tipo_vendita": "commerciale"}
        d["categoria"] = tipo_commerciale(l, cfg)
        d["fascia"] = fascia(l.mq, fasce)
        rif, base = _riferimento(df, l.microzona, d["fascia"], min_n)
        d["riferimento_mq"], d["base_confronto"] = rif, base
        d["scostamento_pct"] = (l.prezzo / l.mq / rif - 1) * 100 if rif == rif else np.nan
        pro, contro = indizi(l, cfg, produttive)
        d["indizi_conversione"] = [f"+ {x}" for x in pro] + [f"− {x}" for x in contro]
        costo = l.mq * (lavori_mq * (1 + tecnico) + oneri_mq) + pratiche + adeguamenti
        d["costo_conversione"] = costo
        if rif == rif:
            valore = rif * l.mq
            invest = l.prezzo * (1 + acquisto) + costo
            d["valore_mercato"] = valore
            d["margine_stimato"] = valore * (1 - vendita) - invest
            d["margine_pct"] = d["margine_stimato"] / invest * 100 if invest else np.nan
        else:
            d["valore_mercato"] = d["margine_stimato"] = d["margine_pct"] = np.nan
        try:
            d["giorni_online"] = (dt.date.today() - dt.date.fromisoformat(str(r.get("first_seen"))[:10])).days
        except ValueError:
            d["giorni_online"] = None
        p_iniz = r.get("prezzo_iniziale")
        d["ribasso_pct"] = (l.prezzo / p_iniz - 1) * 100 if p_iniz and p_iniz > l.prezzo else 0.0
        righe.append(d)
    out = pd.DataFrame(righe)
    return out.sort_values("margine_pct", ascending=False, na_position="last").reset_index(drop=True)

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
    (re.compile(r"uffic|studio\s+professional|\boffices?\b", re.I), "ufficio"),
    (re.compile(r"laborator|workshop", re.I), "laboratorio"),
    (re.compile(r"magazzin|deposit|storage|warehouse", re.I), "magazzino"),
    (re.compile(r"commercial|locale\b|locali\b|attivit[aà]|premises", re.I), "locale commerciale"),
]
# parole che dicono che è (anche) una casa: allora la tipologia non è commerciale
_RESIDENZIALE = re.compile(r"appartament|bilocal|trilocal|quadrilocal|monolocal|plurilocal|attico|mansard|"
                           r"villa|villett|casa|loft|rustic|residenzial|abitazion|porzione|indipendente", re.I)
# titolo che inizia con il tipo, quando la tipologia manca (es. "Negozio in vendita, via ...")
_TITOLO = re.compile(r"^\W*(?:vendesi|vendo|in\s+vendita|vendita)?\s*(negozio|locale\s+commerciale|ufficio|"
                     r"laboratorio|magazzino)\b", re.I)


def attivo(cfg: dict) -> bool:
    return bool((cfg.get("commerciali") or {}).get("attivo", False))


def cerca_sui_portali(cfg: dict) -> bool:
    """Ricerche in più (a pagamento) per negozi e uffici su Idealista e Subito."""
    c = cfg.get("commerciali") or {}
    return bool(c.get("attivo", False) and c.get("cerca_sui_portali", False))


def tipo_commerciale(l: Listing, cfg: dict) -> str | None:
    """Tipo commerciale da tenere ("negozio", "ufficio"...) o None se è una casa o un tipo escluso."""
    if not attivo(cfg):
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
        if m and not _RESIDENZIALE.search(l.titolo or ""):
            trovato = re.sub(r"\s+", " ", m.group(1).lower())
    if not trovato or trovato == "escluso":
        return None
    return trovato if trovato in tipi else None


# ------------------------------------------------------------------ indizi dal testo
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
    (r"zona\s+industrial|\bzai\b|zona\s+artigianal|area\s+produttiv|\bd\s*/\s*[178]\b", "zona industriale o artigianale"),
    (r"seminterrat|interrat|sotterrane|piano\s+-\s*1", "seminterrato o interrato"),
    (r"senza\s+finestr|\bcieco\b|privo\s+di\s+finestr", "senza finestre"),
    (r"(?:altezz[ae][^.\d]{0,20}|\bh\.?\s*)2(?:[,.][0-6]\d*)?\s*(?:m\b|metri)", "altezza bassa (< 2,70 m)"),
    (r"\baffittat|\blocat[oa]\b|\breddito\b|contratto\s+di\s+locazione|rendita\s+garantita|inquilin",
     "affittato: va liberato"),
    (r"cessione\s+(?:di\s+)?(?:attivit|licenza|azienda)|avviament|\blicenza\b", "vendita dell'attività, non solo del muro"),
]
_PRO_RX = [(re.compile(p, re.I), t) for p, t in _PRO]
_CONTRO_RX = [(re.compile(p, re.I), t) for p, t in _CONTRO]


def indizi(l: Listing, cfg: dict) -> tuple[list[str], list[str]]:
    """(a favore, contro) la trasformazione in casa, letti da testo, piano e superficie."""
    testo = f"{l.titolo or ''} {l.descrizione or ''}"
    pro = [t for rx, t in _PRO_RX if rx.search(testo)]
    contro = [t for rx, t in _CONTRO_RX if rx.search(testo)]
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
    for l in unisci_doppioni([l for l, _ in grezzi], cfg):
        r = riga.get(id(l), {})
        d = {**l.to_dict(), "flags": l.flags, "doppioni": l.doppioni,
             "first_seen": r.get("first_seen"), "last_seen": r.get("last_seen"), "attivo": 1,
             "prezzo_iniziale": r.get("prezzo_iniziale"), "tipo_vendita": "commerciale"}
        d["categoria"] = tipo_commerciale(l, cfg)
        d["fascia"] = fascia(l.mq, fasce)
        rif, base = _riferimento(df, l.microzona, d["fascia"], min_n)
        d["riferimento_mq"], d["base_confronto"] = rif, base
        d["scostamento_pct"] = (l.prezzo / l.mq / rif - 1) * 100 if rif == rif else np.nan
        pro, contro = indizi(l, cfg)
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

"""Analisi: mediana €/mq per microzona e fascia, scostamento, correzioni, OMI."""
from __future__ import annotations

import datetime as dt
import json
import logging
import re

import numpy as np
import pandas as pd

from . import contesto as contesto_mod, controllo_zona, doppioni, indirizzo_agenzia, zona_testo
from .cleaning import PRIORITA, _dist_m, _stessa_via, soglia_doppioni, unisci_doppioni, valida
from .models import Listing
from .normalize import piano_num
from .storage import CAMPI, Storage
from .tipo_vendita import diritto, occupazione

log = logging.getLogger(__name__)


def fascia(mq: float, fasce: list) -> str:
    for lo, hi, lab in fasce:
        if lo <= mq < hi:
            return lab
    return f"<{fasce[0][0]}" if mq < fasce[0][0] else "altro"


def coefficiente(row, corr: dict) -> float:
    if not corr.get("attive", False):
        return 1.0
    c = 1.0
    p = row.get("piano")
    pn = piano_num(p)
    if p in ("T", "S"):
        c *= corr.get("piano_terra", 1.0)
    elif p == "A":
        c *= corr.get("attico", 1.0)
    elif pn is not None and pn >= 3 and row.get("ascensore") is False:
        c *= corr.get("piano_alto_senza_ascensore", 1.0)
    st = row.get("stato")
    if st:
        c *= (corr.get("stato") or {}).get(st, 1.0)
    return c


def _row_to_listing(r) -> Listing:
    l = Listing(**{c: (None if (isinstance(r[c], float) and np.isnan(r[c])) else r[c]) for c in CAMPI})
    l.flags = json.loads(r["flags"] or "[]") if isinstance(r["flags"], str) else []
    l.ascensore = r["ascensore"] if isinstance(r["ascensore"], bool) else None
    l.privato = r["privato"] if isinstance(r["privato"], bool) else None
    l.coord_precise = bool(r["coord_precise"]) if r["coord_precise"] is not None else False
    v = r.get("venduto_foto") if hasattr(r, "get") else None
    l.venduto_foto = v if isinstance(v, str) and v else None
    return l


def fonti_ferme(storage: Storage, cfg: dict) -> dict[str, str | None]:
    """Siti delle agenzie (e Tecnocasa) letti ogni mattina che non hanno un giro completo da
    ``analisi.fonte_ferma_giorni`` giorni (5). I portali letti a mano con Apify non contano."""
    from .scrapers import agenzie, agenzie_vicenza, tecnocasa  # noqa: F401 - Vicenza aggiunge i suoi lettori
    giorni = int(cfg.get("analisi", {}).get("fonte_ferma_giorni", 5))
    return storage.fonti_ferme(set(agenzie.LETTORI) | {tecnocasa.SOURCE}, giorni)


def prepara(storage: Storage, cfg: dict, aste: list | None = None, zone=None,
            commerciali: list | None = None) -> pd.DataFrame:
    """Annunci validi e deduplicati (attivi + rimossi di recente) con metadati storici.

    Se ``aste`` è una lista, ci finiscono gli annunci attivi riconosciuti come aste
    (esclusi dalla valutazione del territorio). ``zone`` (le microzone) serve al doppio controllo
    della zona: senza, si fa solo il controllo dei punti generici. Se ``commerciali`` è una lista,
    ci finiscono i negozi/uffici attivi da valutare come cambio d'uso (fuori dalle mediane delle case)."""
    df = storage.dataframe()
    if df.empty:
        return df
    giorni = int(cfg.get("analisi", {}).get("includi_storico_giorni", 180))
    limite = (dt.date.today() - dt.timedelta(days=giorni)).isoformat()
    df = df[(df["attivo"] == 1) | (df["removed_at"].fillna("") >= limite)].copy()
    # fonti ferme: siti delle agenzie che da giorni non si leggono per intero (chiusi, bloccati, tolti
    # dal giro). I loro annunci attivi non si sa se ci sono ancora: si nascondono, senza segnarli
    # venduti né cancellarli, e tornano da soli quando il sito torna leggibile.
    ferme = fonti_ferme(storage, cfg)
    if ferme:
        via = (df["attivo"] == 1) & df["source"].isin(ferme)
        for f, ultimo in sorted(ferme.items()):
            log.warning("Fonte ferma: %s (ultimo giro completo %s), %d annunci nascosti", f, ultimo or "mai",
                        int((via & (df["source"] == f)).sum()))
        df = df[~via]

    tenuti, scarti = [], {}
    for _, r in df.iterrows():
        l = _row_to_listing(r)
        ok, motivo = valida(l, cfg)
        storage.aggiorna_campi(l.uid, scartato=int(not ok), motivo_scarto=motivo, flags=l.flags,
                               tipo_vendita=l.tipo_vendita, indizi_vendita=l.indizi_vendita, mq=l.mq)
        if ok:
            tenuti.append(l)
        else:
            scarti[l.uid] = motivo
            if aste is not None and motivo and motivo.startswith(("asta", "possibile asta")) and r["attivo"] == 1:
                aste.append((l, r))
            if commerciali is not None and motivo and motivo.startswith("commerciale") and r["attivo"] == 1:
                commerciali.append((l, r))
    storage.commit()
    n_aste = sum(1 for m in scarti.values() if m and m.startswith(("asta", "possibile asta")))
    log.info("annunci validi %d, scartati %d (di cui aste o possibili aste: %d)", len(tenuti), len(scarti), n_aste)

    zona_testo.assegna(tenuti + [l for l, _ in (aste or [])] + [l for l, _ in (commerciali or [])], zone, cfg)

    # i doppioni si uniscono separatamente tra attivi e rimossi
    attivi_uid = set(df.loc[df["attivo"] == 1, "uid"])
    reps = unisci_doppioni([l for l in tenuti if l.uid in attivi_uid], cfg) + \
        unisci_doppioni([l for l in tenuti if l.uid not in attivi_uid], cfg)
    if not reps:      # es. tutti gli annunci sono aste
        return pd.DataFrame()
    # annunci messi all'indirizzo dell'agenzia: restano visibili ma fuori dalle mediane
    # (si controlla su attivi e rimossi insieme: gli annunci vecchi aiutano a riconoscere l'ufficio)
    sede = indirizzo_agenzia.controlla(reps, cfg)
    # doppio controllo della zona: luogo scritto nell'annuncio e punti generici (stesse regole)
    dubbia = controllo_zona.controlla(reps, zone, cfg, {l.url: l.descrizione for l in tenuti if l.url})
    # comuni vicini: centro / frazione / campagna (rustici e case isolate vanno nella campagna del comune)
    ctx = contesto_mod.applica(reps, zone)
    rep_df = pd.DataFrame([{**l.to_dict(), "flags": l.flags, "doppioni": l.doppioni,
                            "indirizzo_agenzia": l.uid in sede, "zona_dubbia": l.uid in dubbia,
                            "contesto": (ctx.get(l.uid) or {}).get("contesto"),
                            "abitato": (ctx.get(l.uid) or {}).get("abitato")} for l in reps])
    meta = df.set_index("uid")[["first_seen", "last_seen", "attivo", "removed_at", "prezzo_iniziale",
                                "n_prezzi", "pmin", "pmax", "n_ribassi"]]
    rep_df = rep_df.join(meta, on="uid")
    return rep_df


def _log_effetto_sede_agenzia(df: pd.DataFrame) -> None:
    """Nel log: di quanto cambia la mediana €/mq delle microzone togliendo gli annunci
    all'indirizzo dell'agenzia (per controllare che il controllo faccia cose sensate)."""
    for col, cosa in (("indirizzo_agenzia", "sede agenzia"), ("zona_dubbia", "zona da verificare")):
        sede = df[df[col] & df["microzona"].notna()]
        if sede.empty:
            continue
        tutte = df[df["microzona"].notna()]
        for zona in sorted(sede["microzona"].unique()):
            con = tutte[tutte["microzona"] == zona]["prezzo_mq"]
            senza = con[~tutte.loc[con.index, col]]
            m_con, m_senza = con.median(), senza.median() if len(senza) else float("nan")
            log.info("  mediana %s: %.0f €/mq con gli annunci %s (n=%d), %.0f senza (n=%d)",
                     zona, m_con, cosa, len(con), m_senza, len(senza))


def analizza(df: pd.DataFrame, cfg: dict, omi: "OMI | None" = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Restituisce (annunci con scostamenti, tabella mediane per zona/fascia)."""
    a = cfg.get("analisi", {})
    fasce = a.get("fasce_mq", [[30, 50, "30/50"], [50, 70, "50/70"], [70, 100, "70/100"], [100, 10000, "100+"]])
    corr = a.get("correzioni", {})
    min_n = int(a.get("min_campione", 3))
    if df.empty:
        return df, pd.DataFrame()
    df = df.copy()
    df["fascia"] = df["mq"].apply(lambda m: fascia(m, fasce))
    df["prezzo_mq"] = df["prezzo"] / df["mq"]
    df["coeff"] = df.apply(lambda r: coefficiente(r, corr), axis=1)
    df["prezzo_mq_norm"] = df["prezzo_mq"] / df["coeff"]
    today = dt.date.today()

    def giorni(r):
        try:
            start = dt.date.fromisoformat(str(r["first_seen"])[:10])
            rem = r.get("removed_at")
            end = dt.date.fromisoformat(str(rem)[:10]) if isinstance(rem, str) and rem else today
            return (end - start).days
        except (ValueError, TypeError):
            return None
    df["giorni_online"] = df.apply(giorni, axis=1)
    df["ribasso_pct"] = np.where(df["prezzo_iniziale"].fillna(0) > df["prezzo"],
                                 (df["prezzo"] / df["prezzo_iniziale"] - 1) * 100, 0.0)
    if "n_ribassi" in df.columns:      # un prezzo sceso e poi risalito (es. letto male) non è un ribasso
        df["n_ribassi"] = np.where(df["ribasso_pct"] < 0, df["n_ribassi"].fillna(0).clip(lower=1), 0)

    if "indirizzo_agenzia" not in df.columns:
        df["indirizzo_agenzia"] = False
    df["indirizzo_agenzia"] = df["indirizzo_agenzia"].fillna(False).astype(bool)
    if "zona_dubbia" not in df.columns:
        df["zona_dubbia"] = False
    df["zona_dubbia"] = df["zona_dubbia"].fillna(False).astype(bool)
    # la posizione degli annunci all'indirizzo dell'agenzia, o con la zona da verificare, non è
    # quella (sicura) dell'immobile: non entrano nelle mediane della microzona
    fuori = df["indirizzo_agenzia"] | df["zona_dubbia"]
    for c in ("contesto", "abitato"):
        if c not in df.columns:
            df[c] = None
    com = df["comune"] if "comune" in df.columns else pd.Series([None] * len(df), index=df.index)
    # ogni città è un mercato a sé (Verona, Vicenza): campagna e fattore fascia non si mescolano
    from .territori import citta_di, norm, principale
    princ, citta = principale(cfg), citta_di(cfg)
    df["mercato"] = com.map(lambda c: citta.get(norm(c), princ) if isinstance(c, str) else princ)
    campagna = "campagna dei comuni vicini" + df["mercato"].map(lambda m: "" if m == princ else f" a {m}")
    df["gruppo_largo"] = np.where(df["contesto"] == "campagna", campagna,
                                  np.where(df["contesto"].notna(), com.fillna("") + " (centro e frazioni)", None))
    zonate = df[df["microzona"].notna() & ~fuori]
    _log_effetto_sede_agenzia(df)
    g = zonate.groupby(["microzona", "fascia"])
    med = g.agg(n=("uid", "count"), mediana_mq=("prezzo_mq", "median"),
                mediana_mq_norm=("prezzo_mq_norm", "median"), media_mq=("prezzo_mq", "mean")).reset_index()
    zona_tot = zonate.groupby("microzona").agg(n_zona=("uid", "count"), mediana_zona=("prezzo_mq", "median"),
                                               mediana_zona_norm=("prezzo_mq_norm", "median")).reset_index()
    med = med.merge(zona_tot, on="microzona", how="left")

    df = df.merge(med, on=["microzona", "fascia"], how="left").merge(
        zona_tot.rename(columns=lambda c: c if c == "microzona" else c + "_z"), on="microzona", how="left")

    # comuni vicini: se la zona ha pochi annunci si guarda tutto l'abitato (es. la frazione intera,
    # o il capoluogo), e per la campagna tutta la campagna dei comuni vicini. Mai centro con campagna.
    gruppi = {col: zonate[zonate[col].notna()].groupby(col).agg(
        n=("uid", "count"), med=("prezzo_mq", "median"), med_norm=("prezzo_mq_norm", "median"))
        for col in ("abitato", "gruppo_largo")}

    usa_norm = corr.get("attive", False)
    fallback = a.get("fallback_mediana_zona", True)
    # fattore fascia: quanto il €/mq della fascia si discosta dal totale, misurato su tutto il
    # territorio (le unità piccole costano di più al mq). Serve a riscalare la mediana di zona
    # quando la fascia ha pochi annunci, altrimenti i grandi sembrerebbero tutti sottoprezzo.
    col = "prezzo_mq_norm" if corr.get("attive", False) else "prezzo_mq"
    tot = zonate[col].median() if len(zonate) else np.nan
    fattore_fascia = (zonate.groupby("fascia")[col].median() / tot).to_dict() if len(zonate) else {}
    tutti_fattori, fattori = fattore_fascia, {}
    for m, z in zonate.groupby("mercato"):
        if len(z) >= 100:               # con pochi annunci vale il fattore di tutto il territorio
            f = z.groupby("fascia")[col].agg(["median", "count"])
            fattori[m] = {**fattore_fascia, **(f[f["count"] >= 10]["median"] / z[col].median()).to_dict()}

    def riferimento(r):
        fattore_fascia = fattori.get(r.get("mercato"), tutti_fattori)
        if pd.isna(r.get("microzona")):
            return np.nan, "senza zona"
        if r.get("indirizzo_agenzia"):
            return np.nan, "posizione non attendibile: indirizzo dell'agenzia"
        if r.get("zona_dubbia"):
            return np.nan, "posizione non attendibile: zona da verificare"
        n = r.get("n") or 0
        if n >= min_n:
            return (r["mediana_mq_norm"] if usa_norm else r["mediana_mq"]), f"fascia (n={int(n)})"
        if fallback and (r.get("n_zona_z") or 0) >= min_n:
            f = fattore_fascia.get(r.get("fascia"), 1.0)
            f = 1.0 if pd.isna(f) else f
            base = r["mediana_zona_norm_z"] if usa_norm else r["mediana_zona_z"]
            return base * f, f"zona intera x fattore fascia {f:.2f} (fascia n={int(n)})"
        if fallback:
            for col in ("abitato", "gruppo_largo"):
                k = r.get(col)
                if isinstance(k, str) and k in gruppi[col].index and gruppi[col].at[k, "n"] >= min_n:
                    f = fattore_fascia.get(r.get("fascia"), 1.0)
                    f = 1.0 if pd.isna(f) else f
                    g = gruppi[col].loc[k]
                    return (g["med_norm"] if usa_norm else g["med"]) * f, \
                        f"{k} intero x fattore fascia {f:.2f} (zona n={int(r.get('n_zona_z') or 0)}, gruppo n={int(g['n'])})"
        return np.nan, f"campione scarso (n={int(n)})"

    ref = df.apply(riferimento, axis=1, result_type="expand")
    df["riferimento_mq"], df["base_confronto"] = ref[0], ref[1]
    valore = df["prezzo_mq_norm"] if usa_norm else df["prezzo_mq"]
    df["scostamento_pct"] = (valore / df["riferimento_mq"] - 1) * 100
    df["scostamento_grezzo_pct"] = (df["prezzo_mq"] / df["mediana_mq"] - 1) * 100
    df.loc[fuori, "scostamento_grezzo_pct"] = np.nan

    if omi is not None:
        df = omi.arricchisci(df)
    soglia = float(a.get("soglia_occasione_pct", -15))
    df["occasione"] = (df["scostamento_pct"] <= soglia) & (df["attivo"] == 1)
    df = df.drop(columns=[c for c in df.columns if c.endswith("_z")] + ["gruppo_largo", "mercato"])
    return df, med


# ---------------------------------------------------------------------- Aste
_EURO = r"(?:€|euro|eur)?\s*([\d.]{4,}(?:,\d{1,2})?)\s*(?:€|euro)?"
_RX_BASE = re.compile(r"prezzo\s+(?:base|d['’]asta)[^\d€]{0,25}" + _EURO, re.I)
_RX_MIN = re.compile(r"offerta\s+minima[^\d€]{0,25}" + _EURO, re.I)
_RX_DATA = re.compile(r"(?:data\s+(?:dell['’]\s*)?(?:asta|vendita)|asta\s+(?:il|del)|vendita\s+(?:il|del))[^\d]{0,15}(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})", re.I)


def dati_asta(testo: str) -> dict:
    """Prezzo base, offerta minima e data dell'asta, se scritti nell'annuncio."""
    from .normalize import num
    out = {"prezzo_base": None, "offerta_minima": None, "data_asta": None}
    m = _RX_BASE.search(testo or "")
    if m:
        out["prezzo_base"] = num(m.group(1).rstrip("."))
    m = _RX_MIN.search(testo or "")
    if m:
        out["offerta_minima"] = num(m.group(1).rstrip("."))
    m = _RX_DATA.search(testo or "")
    if m:
        g, me, a = (int(x) for x in m.groups())
        a = a + 2000 if a < 100 else a
        try:
            out["data_asta"] = dt.date(a, me, g).isoformat()
        except ValueError:
            pass
    return out


def analizza_aste(aste: list, df: pd.DataFrame, med: pd.DataFrame, cfg: dict) -> pd.DataFrame:
    """Confronta ogni asta con il mercato libero della sua microzona e fascia (le mediane
    calcolate SENZA le aste). Lo sconto è sul prezzo dell'annuncio e, se c'è, sull'offerta minima."""
    if not aste:
        return pd.DataFrame()
    a = cfg.get("analisi", {})
    fasce = a.get("fasce_mq", [[30, 50, "30/50"], [50, 70, "50/70"], [70, 100, "70/100"], [100, 10000, "100+"]])
    corr = a.get("correzioni", {})
    min_n = int(a.get("min_campione", 3))
    usa_norm = corr.get("attive", False)
    righe = []
    for l, r in _unisci_aste(aste, cfg):
        d = {**l.to_dict(), "flags": l.flags, "indizi_vendita": l.indizi_vendita, "doppioni": l.doppioni,
             "first_seen": r.get("first_seen"), "last_seen": r.get("last_seen"), "attivo": 1}
        d["fascia"] = fascia(l.mq, fasce) if l.mq else "mq mancanti"
        d["coeff"] = coefficiente(d, corr)
        testo = f"{l.titolo or ''} {l.descrizione or ''}"
        d.update(dati_asta(testo))
        d["diritto"] = diritto(testo) or "da verificare"
        d["occupazione"] = occupazione(testo)
        rif, base = np.nan, "senza zona"
        if l.microzona and not med.empty:
            m = med[(med["microzona"] == l.microzona) & (med["fascia"] == d["fascia"])]
            mz = med[med["microzona"] == l.microzona]
            if len(m) and m.iloc[0]["n"] >= min_n:
                rif = m.iloc[0]["mediana_mq_norm" if usa_norm else "mediana_mq"]
                base = f"fascia (n={int(m.iloc[0]['n'])})"
            elif len(mz) and (mz.iloc[0]["n_zona"] or 0) >= min_n:
                rif = mz.iloc[0]["mediana_zona_norm" if usa_norm else "mediana_zona"]
                base = f"zona intera (n={int(mz.iloc[0]['n_zona'])})"
            else:
                base = "campione scarso"
        d["riferimento_mq"], d["base_confronto"] = rif, base
        if not l.mq:
            rif, base = np.nan, "mq mancanti"
            d["riferimento_mq"], d["base_confronto"] = rif, base
        valore = (d["prezzo_mq"] / d["coeff"] if usa_norm else d["prezzo_mq"]) if l.mq else np.nan
        d["scostamento_pct"] = (valore / rif - 1) * 100 if rif == rif else np.nan
        if d["offerta_minima"] and l.mq and rif == rif:
            d["scostamento_minima_pct"] = (d["offerta_minima"] / l.mq / d["coeff"] / rif - 1) * 100 if usa_norm \
                else (d["offerta_minima"] / l.mq / rif - 1) * 100
        else:
            d["scostamento_minima_pct"] = np.nan
        d["valore_mercato"] = rif * l.mq * d["coeff"] if usa_norm and rif == rif else (rif * l.mq if rif == rif else np.nan)
        righe.append(d)
    out = pd.DataFrame(righe)
    return out.sort_values(["tipo_vendita", "scostamento_pct"], na_position="last").reset_index(drop=True)


def _unisci_aste(aste: list, cfg: dict) -> list:
    """Lo stesso lotto può comparire sul PVP e su uno o più portali: si tiene una riga sola,
    preferendo il PVP (fonte ufficiale) e completando i dati mancanti dagli altri.
    La tolleranza sul prezzo è larga perché un portale mostra il prezzo base e un altro l'offerta minima."""
    if len(aste) < 2:
        return [(l, r) for l, r in aste]
    riga = {id(l): r for l, r in aste}
    basi = {id(l): dati_asta(f"{l.titolo or ''} {l.descrizione or ''}")["prezzo_base"] for l, _ in aste}

    def puo_unire(a, b):
        return not (a.source == b.source == "pvp")      # sul PVP ogni lotto è già unico

    gruppi_l = doppioni.raggruppa([l for l, _ in aste], asta=True, puo_unire=puo_unire,
                                  soglia=soglia_doppioni(cfg))
    # stesso prezzo base e stesso posto (i lotti del PVP spesso non hanno né mq né procedura)
    gruppi_l = _unisci_per_prezzo_base(gruppi_l, basi)
    gruppi = [[(l, riga[id(l)]) for l in g] for g in gruppi_l]
    out = []
    for g in gruppi:
        g.sort(key=lambda x: (PRIORITA.get(x[0].source, 5), -len(x[0].descrizione or "")))
        rep, rr = g[0]
        rep.doppioni = [doppioni.descrivi(x) for x, _ in g[1:]]
        doppioni.segnala_gruppo(rep, [x for x, _ in g])
        for x, _ in g[1:]:
            for k in ("mq", "piano", "ascensore", "bagni", "stato", "lat", "lon", "indirizzo", "microzona"):
                if getattr(rep, k) in (None, "") and getattr(x, k) not in (None, ""):
                    setattr(rep, k, getattr(x, k))
            rep.descrizione = f"{rep.descrizione or ''} {x.descrizione or ''}".strip()
        out.append((rep, rr))
    return out


def _unisci_per_prezzo_base(gruppi: list[list[Listing]], basi: dict) -> list[list[Listing]]:
    """Unisce due gruppi di aste con lo stesso prezzo base scritto nel testo e nello stesso posto,
    se non si contraddicono (procedure, lotti, piani o mq diversi)."""
    out: list[list[Listing]] = []
    for g in gruppi:
        for h in out:
            if any(a.source == b.source == "pvp" for a in g for b in h):
                continue
            stessa_base = any(basi.get(id(a)) and basi.get(id(a)) == basi.get(id(b)) for a in g for b in h)
            vicini = any(_stessa_via(a, b) or _dist_m(a, b) <= 150 or
                         (a.microzona is not None and a.microzona == b.microzona) for a in g for b in h)
            schede_g = [doppioni.Scheda.da(a) for a in g]
            schede_h = [doppioni.Scheda.da(b) for b in h]
            ok = all(doppioni.confronta(x, y, asta=True)[0] > -100 for x in schede_g for y in schede_h)
            if stessa_base and vicini and ok:
                h.extend(g)
                break
        else:
            out.append(list(g))
    return out


# ---------------------------------------------------------------------- OMI
class OMI:
    """Quotazioni OMI (Agenzia delle Entrate) - file CSV 'QI_..._VALORI.csv'.

    Il file si scarica gratuitamente (previa registrazione) da
    https://www.agenziaentrate.gov.it -> Banche dati -> Quotazioni immobiliari.
    """

    def __init__(self, cfg: dict, zone_set=None):
        from .config import resolve
        o = cfg.get("analisi", {}).get("omi", {})
        self.mappa = o.get("mappa_microzone") or {}
        self.tipologia = o.get("tipologia", "Abitazioni civili").lower()
        path = resolve(cfg, o.get("file_valori", "data/omi/QI_VALORI.csv"))
        raw = pd.read_csv(path, sep=";", skiprows=1, dtype=str, encoding="latin-1")
        raw.columns = [c.strip() for c in raw.columns]
        comune = cfg["territorio"]["comune"].upper()
        raw = raw[raw["Comune_descrizione"].str.upper().str.strip() == comune]
        raw = raw[raw["Descr_Tipologia"].str.lower().str.strip() == self.tipologia]
        for c in ("Compr_min", "Compr_max"):
            raw[c] = raw[c].str.replace(",", ".").astype(float)
        normale = raw[raw["Stato"].str.upper().str.strip() == "NORMALE"]
        self.valori = (normale if not normale.empty else raw).groupby("Zona")[["Compr_min", "Compr_max"]].mean()
        self.zone_poly = None
        zf = o.get("file_zone")
        if zf and resolve(cfg, zf).exists():
            from .geo.microzones import MicrozoneSet
            self.zone_poly = MicrozoneSet.load(resolve(cfg, zf))
        self.zone_set = zone_set

    def zona_omi(self, microzona: str) -> str | None:
        if microzona in self.mappa:
            return self.mappa[microzona]
        if self.zone_poly is not None and self.zone_set is not None:
            z = self.zone_set.get(microzona)
            if z is not None:
                c = z.geom.representative_point()
                return self.zone_poly.assign(c.y, c.x)
        return None

    def arricchisci(self, df: pd.DataFrame) -> pd.DataFrame:
        zone = {m: self.zona_omi(m) for m in df["microzona"].dropna().unique()}
        df["zona_omi"] = df["microzona"].map(zone)
        df["omi_min"] = df["zona_omi"].map(self.valori["Compr_min"])
        df["omi_max"] = df["zona_omi"].map(self.valori["Compr_max"])
        mid = (df["omi_min"] + df["omi_max"]) / 2
        df["scostamento_omi_pct"] = (df["prezzo_mq"] / mid - 1) * 100
        return df

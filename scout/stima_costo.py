"""Stima del costo di un giro Apify PRIMA di lanciarlo (non spende nulla).

Apify si paga a risultato: ogni annuncio letto costa, anche se era già in archivio. Per ogni portale
e ogni comune scelto la stima prende quanti annunci ci si aspetta:

- se quel portale ha già letto quel comune (almeno ``min_letti`` annunci in archivio), il numero
  di annunci di quel portale ancora attivi nel comune;
- altrimenti in proporzione agli abitanti, con il rapporto annunci/abitanti di Verona su quel portale
  (oppure ``annunci_ogni_1000_abitanti`` se manca anche quello);

sempre entro il limite del giro (``max_annunci`` del portale per quel comune), che è anche il
costo massimo possibile. Il prezzo per 1.000 annunci di ogni actor sta in config (``stima_costi``).
"""
from __future__ import annotations

from dataclasses import dataclass

from .commerciali import cerca_sui_portali
from .config import get
from .territori import norm, principale, variante

# prezzi indicativi degli actor (dollari ogni 1.000 risultati, dettagli compresi)
USD_1000 = {"immobiliare": 1.0, "idealista": 1.0, "casa": 1.5, "subito": 2.5, "wikicasa": 3.5, "facebook": 15.0}
# annunci per 1.000 abitanti se non c'è nessun dato (valori di Verona a fine novembre 2026)
OGNI_1000_AB = {"immobiliare": 7.8, "idealista": 6.2, "casa": 5.8, "subito": 1.5, "wikicasa": 2.3}

NOMI = {"immobiliare": "Immobiliare", "idealista": "Idealista", "casa": "Casa.it", "subito": "Subito",
        "wikicasa": "Wikicasa", "facebook": "Facebook"}


@dataclass
class Voce:
    portale: str
    comune: str
    annunci: int        # stimati
    massimo: int        # limite del giro
    usd: float
    usd_max: float
    base: str           # "archivio" | "abitanti" | "fisso"
    commerciali: bool = False   # comprende le ricerche in più di negozi e uffici


def _limite(c: dict, portale: str, princ: bool) -> int | None:
    """Annunci massimi letti in un giro (None = portale non usato per quel comune)."""
    if portale == "immobiliare":
        a = c.get("apify") or {}
        aste = int(a.get("max_aste", 300)) if a.get("includi_aste", True) else 0
        return int(a.get("max_annunci", 200)) + aste
    if portale in ("idealista", "casa"):
        return int(((c.get("portali_apify") or {}).get(portale) or {}).get("max_annunci", 3000))
    if portale == "subito":
        return int((c.get("subito_apify") or {}).get("max_annunci", 1500))
    if portale == "wikicasa":
        pagine = int(get(c, "wikicasa.pagine", 8))
        return pagine * int(get(c, "wikicasa.annunci_per_pagina", 30)) if pagine > 0 else None
    if portale == "facebook":
        return int(get(c, "facebook.max_annunci", 100)) if princ else None
    return None


def _attivi(storage, princ: str) -> dict[tuple[str, str], int]:
    if storage is None:
        return {}
    out: dict[tuple[str, str], int] = {}
    for r in storage.conn.execute("SELECT source, coalesce(comune, ?) comune, SUM(attivo) n FROM annunci "
                                  "WHERE source != 'excel' GROUP BY 1, 2", (princ,)).fetchall():
        k = (r["source"], norm(r["comune"]))
        out[k] = out.get(k, 0) + int(r["n"] or 0)
    return out


def stima(cfg: dict, storage, siti: list[str], comuni: list[str]) -> list[Voce]:
    from .pipeline import SITI_APIFY
    sc = cfg.get("stima_costi") or {}
    prezzi = {**USD_1000, **(sc.get("usd_ogni_1000") or {})}
    ogni_1000 = {**OGNI_1000_AB, **(sc.get("annunci_ogni_1000_abitanti") or {})}
    abitanti = {norm(k): float(v) for k, v in (sc.get("abitanti") or {}).items()}
    min_letti = int(sc.get("min_letti", 20))
    princ = principale(cfg)
    attivi = _attivi(storage, princ)
    voci = []
    for sito in siti:
        portale = SITI_APIFY.get(sito)
        if not portale:
            continue
        for nome in comuni:
            c = variante(cfg, nome)
            e_princ = norm(nome) == norm(princ)
            massimo = _limite(c, portale, e_princ)
            if not massimo:
                continue
            gia = attivi.get((portale, norm(nome)), 0)
            if gia >= min_letti:
                n, base = gia, "archivio"
            elif portale == "facebook":
                n, base = massimo, "fisso"
            else:
                rif = attivi.get((portale, norm(princ)), 0)
                ab, ab_princ = abitanti.get(norm(nome)), abitanti.get(norm(princ))
                if ab and ab_princ and rif >= min_letti:
                    n = rif / ab_princ * ab
                else:
                    n = (ab or 20000) / 1000 * ogni_1000.get(portale, 5)
                n, base = round(n), "abitanti"
            comm = portale in ("idealista", "subito") and cerca_sui_portali(c)
            if comm:
                # ricerche in più per negozi e uffici: circa un quarto degli annunci di case
                n = round(n * (1 + float(c["commerciali"].get("quota_stima", 0.25))))
                if portale == "idealista":
                    massimo *= 1 + len([t for t in (c["commerciali"].get("idealista_tipi") or []) if t != "homes"])
            n = min(max(n, 1), massimo)
            p = float(prezzi.get(portale, 3.0)) / 1000
            voci.append(Voce(portale, nome, n, massimo, round(n * p, 2), round(massimo * p, 2), base, comm))
    return voci


def totale(voci: list[Voce]) -> tuple[float, float]:
    return round(sum(v.usd for v in voci), 2), round(sum(v.usd_max for v in voci), 2)


def _usd(x: float) -> str:
    return f"{x:.2f} $".replace(".", ",")


def testo(voci: list[Voce], markdown: bool = False) -> str:
    """Riepilogo leggibile (nel log o, con ``markdown``, nella pagina del giro su GitHub)."""
    if not voci:
        return "Nessun portale a pagamento in questo giro: costo 0 $."
    tot, tot_max = totale(voci)
    base = {"archivio": "annunci già in archivio", "abitanti": "stimati dagli abitanti", "fisso": "limite del giro"}
    righe = []
    if markdown:
        righe += ["### Stima del costo Apify", "",
                  "| Portale | Comune | Annunci stimati | Costo stimato | Costo massimo | Come |",
                  "|---|---|---:|---:|---:|---|"]
        for v in voci:
            righe.append(f"| {NOMI.get(v.portale, v.portale)} | {v.comune} | {v.annunci} (max {v.massimo}) | "
                         f"{_usd(v.usd)} | {_usd(v.usd_max)} | {base[v.base]} |")
        righe += [f"| **Totale** | | **{sum(v.annunci for v in voci)}** | **{_usd(tot)}** | {_usd(tot_max)} | |", ""]
    else:
        for v in voci:
            righe.append(f"  {NOMI.get(v.portale, v.portale):12s} {v.comune:28s} ~{v.annunci:5d} annunci  "
                         f"~{_usd(v.usd):>8s}  (max {_usd(v.usd_max)}, {base[v.base]})")
    if any(v.commerciali for v in voci):
        righe.append("Idealista e Subito comprendono anche le ricerche di negozi e uffici (commerciali.cerca_sui_portali).")
    righe.append(f"Costo stimato del giro: circa {_usd(tot)} (prezzi indicativi degli actor; "
                 f"il costo vero lo dice Apify a fine giro).")
    return "\n".join(righe)

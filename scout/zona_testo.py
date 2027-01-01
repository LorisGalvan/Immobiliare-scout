"""Zona ricavata dal testo, per gli annunci senza posizione.

Molte agenzie non mettono né la mappa né la via, ma scrivono il quartiere o la frazione ("Zona Santa
Bertilla", "Cavazzale: villetta..."). Senza zona l'annuncio non si confronta con i prezzi del posto.

1. **Via nel testo** (``vie_dal_testo``, sull'archivio): la via scritta nel titolo o nella descrizione si cerca
   su OpenStreetMap; vale solo se cade in una microzona dello stesso comune.
2. **Quartiere nel testo** (``assegna``, a ogni analisi, non si salva): se l'annuncio nomina un solo
   quartiere o frazione del suo comune prende quella microzona (la più grande, se sono più d'una).
   Non contano le vicinanze ("a 5 minuti da...") né i nomi di vie e chiese: stesse regole di
   ``controllo_zona``. Il punto sulla mappa resta vuoto.
   A Verona i quartieri sono quelli di ``controllo_zona`` (nomi delle microzone e ``luoghi`` in config): se il
   quartiere ha una sola microzona l'annuncio la prende; se ne ha più d'una i prezzi cambiano troppo da una
   all'altra, quindi la microzona resta vuota e l'avviso dice solo il quartiere.
"""
from __future__ import annotations

import logging
import re
from collections import Counter, defaultdict

from .controllo_zona import _PAROLE_COMUNI, _VICINO, QUARTIERI, Luogo, _piano, _regex_nome, citazioni
from .geo.geocode import estrai_indirizzo
from .geo.microzones import MicrozoneSet
from .models import Listing
from .territori import norm, principale, provincia_di

log = logging.getLogger(__name__)

FLAG = "zona ricavata dal testo"
FLAG_QUARTIERE = "quartiere scritto nell'annuncio"
# parole comuni anche come nomi di frazioni: serve "zona/quartiere/località" davanti
_SERVE_ZONA = _PAROLE_COMUNI | {"Torri", "Motta", "Olmo", "Crosara", "Pianezze", "Canova", "Settimo", "Fontana"}


def quartieri(zone: MicrozoneSet) -> dict[str, list[tuple[Luogo, str]]]:
    """comune -> [(quartiere o frazione, microzona da usare)], dai nomi scritti nelle microzone."""
    gruppi: dict[tuple[str, str], list] = defaultdict(list)
    for z in zone.zone:
        comune, nome = str(z.props.get("comune") or ""), z.props.get("quartiere") or z.props.get("abitato")
        if not nome or not comune or z.props.get("contesto") == "campagna" or nome.endswith((" campagna", " abitato")):
            continue
        if _piano(nome) == _piano(comune) or _piano(comune).startswith(_piano(nome) + " di "):
            continue                       # il capoluogo del comune: lo scrivono tutti, non dice dove
        gruppi[(comune, nome)].append(z)
    out: dict[str, list[tuple[Luogo, str]]] = defaultdict(list)
    for (comune, nome), zz in gruppi.items():
        grande = max(zz, key=lambda z: z.geom.area)
        regola = r"centro\s+storico(?!\s+(?:di|del|della|dello)\s+(?!" + _regex_nome(comune) + r"))" \
            if nome == "Centro storico" else _regex_nome(nome)
        if nome == "Casale":
            regola = r"(?<!borgo )casale"       # Borgo Casale è un altro quartiere, vicino allo stadio
        out[norm(comune)].append((Luogo(nome, re.compile(r"\b" + regola + r"\b", re.I), grande.geom, 0,
                                        serve_zona=nome in _SERVE_ZONA), grande.nome))
    return out


def quartieri_verona(zone: MicrozoneSet, cfg: dict) -> list[tuple[Luogo, str | None]]:
    """[(quartiere, microzona)] del comune principale; microzona None se il quartiere ne ha più d'una."""
    princ = principale(cfg)
    nomi = {z.nome: _piano(z.nome) for z in zone.zone if norm(z.props.get("comune") or princ) == norm(princ)}
    out: list[tuple[Luogo, str | None]] = []
    for nome, rx, pezzi, serve in QUARTIERI:
        zz = [z for z, n in nomi.items() if any(p in n for p in pezzi.split("|"))]
        if zz:
            out.append((Luogo(nome, re.compile(r"\b(?:" + rx + r")\b", re.I), None, 0, serve),
                        zz[0] if len(zz) == 1 else None))
    for x in (cfg.get("controllo_zona") or {}).get("luoghi") or []:
        if norm(x.get("citta") or princ) != norm(princ):
            continue
        rx = "|".join(_regex_nome(n) for n in [x["nome"], *(x.get("alias") or [])])
        zona = x.get("microzona")
        out.append((Luogo(x["nome"], re.compile(r"\b(?:" + rx + r")\b", re.I), None, 0, bool(x.get("serve_zona"))),
                    zona if zona in nomi else None))
    return out


def dal_testo(l: Listing, posti: list[tuple[Luogo, str | None]]) -> tuple[str, str | None] | None:
    """(quartiere, microzona) se titolo e indirizzo, o altrimenti la descrizione, ne nominano uno solo."""
    for testo in (f"{l.titolo or ''}. {l.indirizzo or ''}", l.descrizione or ""):
        trovati = [(q.nome, z) for q, z in posti if citazioni(testo, q)]
        if len(trovati) == 1:
            return trovati[0]
        if trovati:
            return None                    # più quartieri: non si sceglie a caso
    return None


def assegna(listings: list[Listing], zone: MicrozoneSet | None, cfg: dict) -> int:
    if zone is None or not len(zone) or not (cfg.get("controllo_zona") or {}).get("zona_dal_testo", True):
        return 0
    posti, princ = quartieri(zone), principale(cfg)
    posti[norm(princ)] = quartieri_verona(zone, cfg) + posti.get(norm(princ), [])
    conta: Counter = Counter()
    solo_quartiere: Counter = Counter()
    senza = 0
    for l in listings:
        if l.microzona:
            continue
        senza += 1
        trovata = dal_testo(l, posti.get(norm(l.comune or princ), []))
        if trovata and not trovata[1]:
            l.flags = sorted({*l.flags, f"{FLAG_QUARTIERE}: {trovata[0]}"})
            solo_quartiere[trovata[0]] += 1
        elif trovata:
            l.microzona = trovata[1]
            l.flags = sorted({*l.flags, f"{FLAG}: {trovata[0]}"})
            conta[(l.comune or princ, trovata[0])] += 1
    if senza:
        log.info("annunci senza zona: %d, zona ricavata dal testo per %d: %s", senza, sum(conta.values()),
                 ", ".join(f"{c} {q} {n}" for (c, q), n in conta.most_common(60)))
    if solo_quartiere:
        log.info("solo il quartiere (ha più microzone): %s", ", ".join(f"{q} {n}" for q, n in solo_quartiere.most_common()))
    return sum(conta.values())


def via_scritta(titolo: str | None, descrizione: str | None) -> str | None:
    """La via dove sta la casa: "a due passi da viale Trieste" non lo è."""
    for testo in (titolo or "", descrizione or ""):
        testo = re.sub(r"\bV\.?LE\b", "viale", testo, flags=re.I)
        via = estrai_indirizzo(testo)
        if not via:
            continue
        i = testo.lower().find(via.split()[0].lower() + " " + via.split()[1].lower())
        frase = re.split(r"[.;!?\n]", testo[max(0, i - 60):i])[-1] if i >= 0 else ""
        if not _VICINO.search(re.sub(r"\bintern[oa]\b", "", frase, flags=re.I)):
            return via
    return None


def vie_dal_testo(storage, zone: MicrozoneSet, cfg: dict, geocoder, fonti: set[str], massimo: int = 400) -> int:
    """Annunci attivi delle agenzie senza posizione: cerca la via scritta nel testo e salva il punto."""
    if geocoder is None or not len(zone):
        return 0
    comune_di = {z.nome: norm(z.props.get("comune") or principale(cfg)) for z in zone.zone}
    righe = storage.conn.execute("SELECT uid, source, titolo, descrizione, comune FROM annunci "
                                 "WHERE attivo=1 AND lat IS NULL AND microzona IS NULL").fetchall()
    provati = trovati = 0
    for r in righe:
        via = via_scritta(r["titolo"], r["descrizione"]) if r["source"] in fonti else None
        if not via or provati >= massimo:
            continue
        provati += 1
        comune = r["comune"] or principale(cfg)
        punto = geocoder.geocode(via, comune, provincia_di(cfg, comune))
        zona = zone.assign(*punto) if punto else None
        if zona and comune_di.get(zona) == norm(comune):
            storage.aggiorna_campi(r["uid"], lat=punto[0], lon=punto[1], coord_precise=1, indirizzo=via, microzona=zona)
            storage.commit()               # subito: il geocoder scrive nello stesso file con un'altra connessione
            trovati += 1
    log.info("vie scritte nel testo: %d cercate, %d trovate nel comune giusto (annunci senza zona: %d)",
             provati, trovati, len(righe))
    return trovati

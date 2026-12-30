"""Orchestrazione: acquisizione -> microzona -> storico -> analisi -> output -> alert."""
from __future__ import annotations

import datetime as dt
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .alerts import notifica
from .analysis import OMI, analizza, prepara
from .config import get, resolve
from .export_excel import esporta
from .frazionamento import analizza_frazionamento
from .geo.geocode import Geocoder
from .geo.microzones import MicrozoneSet
from .mappa import mappa_analisi
from .models import Listing
from .doppioni import _TIPO_VIA
from . import telefono
from . import verifica_rimossi
from . import zona_testo
from .scrapers import browser, apify_facebook, apify_immobiliare, apify_portali, apify_subito, apify_wikicasa, agenzie, casa, idealista, immobiliare, pvp, subito, tecnocasa
from .scrapers import agenzie_vicenza  # noqa: F401 - aggiunge i lettori di Vicenza a agenzie.LETTORI
from .scrapers.base import PoliteClient
from .storage import Storage
from .territori import (altre_citta, citta_di, comuni_citta, comuni_hinterland, file_zone, nome_breve, norm, principale,
                        provincia_di, tutti_i_comuni, variante)

log = logging.getLogger(__name__)


def carica_zone(cfg) -> MicrozoneSet:
    """Microzone del comune principale + quelle di ogni comune dell'hinterland (un file ciascuno).
    Un nome già usato prende davanti il nome del comune, così due zone non si confondono mai."""
    zone = MicrozoneSet.load(resolve(cfg, cfg["microzone"]["file"])).zone
    for z in zone:
        z.props.setdefault("comune", principale(cfg))
        z.props["citta"] = principale(cfg)
    nomi = {z.nome for z in zone}
    citta = citta_di(cfg)
    for c in comuni_hinterland(cfg):
        for z in MicrozoneSet.load(resolve(cfg, file_zone(c))).zone:
            z.props["comune"] = c["nome"]
            z.props["citta"] = citta[norm(c["nome"])]     # mercato: il menu del sito raggruppa così i comuni
            if z.nome in nomi:
                z.nome = f"{nome_breve(c)} {z.nome}"
            nomi.add(z.nome)
            zone.append(z)
    return MicrozoneSet(zone)


def assegna_zone(listings: list[Listing], zone: MicrozoneSet, cfg: dict, geocoder: Geocoder | None):
    tol = float(get(cfg, "microzone.tolleranza_confine_m", 0))
    comune = cfg["territorio"]["comune"]
    geocodificati = 0
    for l in listings:
        if (l.lat is None or not l.coord_precise) and l.indirizzo and geocoder is not None:
            res = geocoder.geocode(l.indirizzo, l.comune or comune, provincia_di(cfg, l.comune or comune))
            if res:
                l.lat, l.lon = res
                # solo una via è una posizione precisa: una località ("Montorio", sito Rinaldi Case) è
                # il centro della frazione e non deve far escludere i doppioni "troppo lontani"
                l.coord_precise = bool(_TIPO_VIA.match(l.indirizzo.strip()))
                geocodificati += 1
        if l.microzona is None:
            l.microzona = zone.assign(l.lat, l.lon, tol)
    log.info("geocodificati %d annunci; senza zona %d/%d", geocodificati,
             sum(1 for l in listings if l.microzona is None), len(listings))


def _geocoder(cfg, storage: Storage) -> Geocoder:
    return Geocoder(storage.path, get(cfg, "scraping.user_agent", "scout-immobili"),
                    float(get(cfg, "geocoding.pausa_s", 1.1)))


def ingest(cfg, storage: Storage, listings: list[Listing], zone: MicrozoneSet,
           fonte: str, completa: bool | dict[str, bool], verifica=None) -> dict:
    """``completa``: vero/falso per il comune principale, oppure {comune: completa} quando la ricerca
    ha toccato più comuni. Gli annunci non più visti si segnano come rimossi solo nei comuni
    letti per intero, così un giro su un solo comune non tocca gli altri."""
    princ = principale(cfg)
    for l in listings:
        l.comune = l.comune or princ
    per_comune = completa if isinstance(completa, dict) else {princ: bool(completa)}
    geo = None
    if get(cfg, "geocoding.attivo", True):
        geo = _geocoder(cfg, storage)
    assegna_zone(listings, zone, cfg, geo)
    stats = storage.upsert(listings)
    rimossi = []
    for comune, ok in per_comune.items():
        visti = {l.uid for l in listings if norm(l.comune) == norm(comune)}
        if ok and visti:
            rimossi += storage.segna_rimossi(fonte, visti, comune=comune, principale=princ,
                                             max_pct=float(get(cfg, "rimossi.max_pct", 40)),
                                             verifica=verifica)
    tutto = bool(per_comune) and all(per_comune.values())
    storage.log_esecuzione(fonte, len(listings), len(stats["nuovi"]), len(stats["ribassi"]),
                           len(rimossi), tutto)
    log.info("%s: %d annunci, %d nuovi, %d ribassi, %d rimossi", fonte, len(listings),
             len(stats["nuovi"]), len(stats["ribassi"]), len(rimossi))
    return {**stats, "rimossi": rimossi}


# siti letti tramite Apify: i comuni partono in parallelo (ognuno è un'esecuzione separata su Apify)
SITI_APIFY = {"immobiliare_apify": "immobiliare", "idealista_apify": "idealista", "casa_apify": "casa",
              "wikicasa_apify": "wikicasa", "facebook_apify": "facebook", "subito_apify": "subito"}


def _scrape_comune(sito: str, c: dict, client: PoliteClient, zone: MicrozoneSet,
                   poligoni, principale_: bool) -> tuple[list[Listing], bool] | None:
    """Un sito su un comune (``c`` è la configurazione con territorio = quel comune).
    None = sito non usato per quel comune."""
    if sito == "immobiliare_apify":
        return apify_immobiliare.scrape(c)
    if sito in ("idealista_apify", "casa_apify"):
        return apify_portali.scrape(c, sito.removesuffix("_apify"))
    if sito == "wikicasa_apify":
        if int(get(c, "wikicasa.pagine", 8)) <= 0:
            return None
        return apify_wikicasa.scrape(c)
    if sito == "facebook_apify":
        return apify_facebook.scrape(c) if principale_ else None
    if sito == "subito_apify":
        return apify_subito.scrape(c)
    blocchi_prima = sum(client.blocchi.values())
    if sito == "immobiliare":
        res = immobiliare.scrape(c, client, poligoni if principale_ else None)
    elif sito == "subito":
        res = subito.scrape(c, client)
    elif sito == "idealista":
        if get(c, "scraping.modalita", "comune") == "comune":
            # ricerca su tutto il comune (anche per l'hinterland): poche pagine, elenco completo
            res, completo = idealista.scrape_comune(c, client)
            return res, completo and sum(client.blocchi.values()) == blocchi_prima
        if not principale_:
            return None
        res = idealista.scrape(c, client, {z.nome: z.latlon for z in zone.zone})
    elif sito == "tecnocasa":
        res, completo = tecnocasa.scrape(c, client)
        return res, completo and sum(client.blocchi.values()) == blocchi_prima
    elif sito == "casa":
        res, completo = casa.scrape(c, client)
        return res, completo and sum(client.blocchi.values()) == blocchi_prima
    else:
        log.warning("sito sconosciuto: %s", sito)
        return None
    return res, sum(client.blocchi.values()) == blocchi_prima and len(res) > 0


def _verificatore(cfg, sito: str, cli):
    """Per i siti in cui la pagina di un annuncio tolto risponde 404/410 (Subito): prima di segnare
    come rimossi gli annunci spariti dalla ricerca se ne apre la pagina (vedi verifica_rimossi)."""
    if sito != "subito" or not get(cfg, "rimossi.verifica_pagine", True):
        return None

    def verifica(candidati: dict[str, str]) -> set[str]:
        tenere, spiega = verifica_rimossi.da_tenere(
            candidati, lambda url: verifica_rimossi.stato_pagina(cli, url),
            max_tutti=int(get(cfg, "rimossi.verifica_max", 40)), campione=int(get(cfg, "rimossi.campione", 15)))
        (log.warning if len(tenere) > len(candidati) / 2 else log.info)("%s: %s", sito, spiega)
        return tenere
    return verifica


def _per_tribunale(cfg, comuni: list[str]) -> list[tuple[dict, list[str]]]:
    """Comuni del giro divisi per tribunale: (configurazione per il PVP, comuni). Verona e il suo hinterland
    insieme, poi ogni altra città coi suoi comuni."""
    di = citta_di(cfg)
    out = []
    princ = principale(cfg)
    suoi = [n for n in comuni if di.get(norm(n), princ) == princ]
    if suoi:
        out.append((cfg, suoi))
    for citta in altre_citta(cfg):
        nomi = {norm(c["nome"]) for c in comuni_citta(citta)}
        suoi = [n for n in comuni if norm(n) in nomi]
        if suoi:
            c = variante(cfg, citta["nome"])
            c["aste_pvp"] = {**(c.get("aste_pvp") or {}), "tribunale": citta.get("tribunale") or citta["nome"]}
            out.append((c, suoi))
    return out


def scrape_tutto(cfg, storage: Storage, zone: MicrozoneSet, siti: list[str] | None = None,
                 comuni: list[str] | None = None) -> dict:
    """``comuni``: quali comuni leggere (default: il principale e tutto l'hinterland)."""
    global _INIZIO_RACCOLTA
    _INIZIO_RACCOLTA = time.monotonic()
    client = PoliteClient(cfg)
    browser_client = None
    attivi = siti or [s for s, on in (get(cfg, "scraping.siti", {}) or {}).items() if on]
    comuni = comuni or tutti_i_comuni(cfg)
    if os.environ.get("SCOUT_APIFY_RUN") and len(comuni) > 1:
        # recupero di un'esecuzione Apify già pagata: riguarda un solo comune
        log.warning("recupero di un'esecuzione Apify: uso solo il comune %s (scegline un altro con --comuni)", comuni[0])
        comuni = comuni[:1]
    princ = principale(cfg)
    per_zona = get(cfg, "scraping.modalita", "comune") == "microzone"
    poligoni = {z.nome: z.latlon for z in zone.zone if z.props.get("comune", princ) == princ} if per_zona else None
    if len(comuni) > 1 or comuni[0] != princ:
        log.info("comuni di questo giro: %s", ", ".join(comuni))
    risultati = {}
    sul_telefono = set(telefono.siti(cfg))
    tel_client = None
    tel_righe: list[str] = []
    tel_saltati = [s for s in attivi if s in sul_telefono] if not telefono.proxy() else []
    if tel_saltati:
        motivo = os.environ.get("SCOUT_TELEFONO_MOTIVO") or "il collegamento al telefono non è attivo"
        log.warning("TELEFONO del negozio non raggiungibile (%s): salto %s", motivo, ", ".join(tel_saltati))
        tel_righe.append(f"⚠️ Telefono non raggiungibile ({motivo}): oggi saltati {', '.join(tel_saltati)}. "
                         "Subito e aste lette normalmente.")
    for sito in attivi:
        if sito in tel_saltati:
            continue
        if sito == "email":
            risultati.update(leggi_avvisi_email(cfg, storage, zone))
            continue
        if sito == "agenzie":
            risultati.update(leggi_siti_agenzie(cfg, storage, zone, client, comuni))
            continue
        if sito == "pvp":
            # il PVP si interroga una volta sola per tribunale: i lotti si dividono poi per comune
            res, esiti_pvp = [], {}
            for c, suoi in _per_tribunale(cfg, comuni):
                blocchi_prima = sum(client.blocchi.values())
                lotti = pvp.scrape(c, client, suoi)
                ok = sum(client.blocchi.values()) == blocchi_prima and len(lotti) > 0
                res += lotti
                esiti_pvp.update({n: ok for n in suoi})
            risultati[sito] = ingest(cfg, storage, res, zone, "pvp", esiti_pvp)
            continue

        cli = client
        if sito == "subito" and get(cfg, "scraping.subito_browser", True):
            # dai computer di GitHub Subito rifiuta le richieste semplici ma serve un browser vero
            if browser.disponibile():
                browser_client = browser_client or browser.BrowserClient(cfg, client)
                cli = browser_client
                log.info("Subito: lettura con il browser (Chromium)")
            else:
                log.warning("Subito: Playwright non installato, uso le richieste semplici")
        comuni_sito = comuni
        if sito in sul_telefono:
            if not browser.disponibile():
                log.warning("%s: Playwright non installato, impossibile passare dal telefono: salto", sito)
                tel_righe.append(f"⚠️ {sito}: browser non installato, saltato")
                continue
            tel_client = tel_client or telefono.crea_client(cfg)
            cli = tel_client
            # prima i comuni piccoli: se si arriva al tetto di pagine resta fuori solo una parte del principale
            comuni_sito = [n for n in comuni if norm(n) != norm(princ)] + [n for n in comuni if norm(n) == norm(princ)]
            log.info("%s: lettura dal telefono del negozio (tetto %d pagine)", sito, tel_client.max_pagine)

        def uno(nome: str, cli=cli):
            c = variante(cfg, nome)
            limitato = False
            if sito in sul_telefono:
                c, limitato = telefono.limita_pagine(c)
            r = _scrape_comune(sito, c, cli, zone, poligoni, norm(nome) == norm(princ))
            if r is not None and limitato:
                # lette solo le prime pagine (le novità): elenco parziale, nessun annuncio segnato come sparito
                r = (r[0], False)
            if r is not None:
                for l in r[0]:
                    l.comune = nome
            return nome, r

        if sito in SITI_APIFY and len(comuni) > 1:
            with ThreadPoolExecutor(max_workers=int(get(cfg, "hinterland.apify_in_parallelo", 3))) as ex:
                esiti = list(ex.map(uno, comuni))
        else:
            esiti = [uno(n) for n in comuni_sito]
        res_tutti: list[Listing] = []
        per_comune: dict[str, bool] = {}
        for nome, r in esiti:
            if r is None:
                continue
            res_tutti += r[0]
            per_comune[nome] = r[1]
            if len(comuni) > 1:
                log.info("%s - %s: %d annunci%s", sito, nome, len(r[0]), "" if r[1] else " (elenco parziale)")
        if sito in sul_telefono:
            host = {"immobiliare": "www.immobiliare.it", "idealista": "www.idealista.it",
                    "casa": "www.casa.it"}.get(sito, sito)
            stato = ("fermato: il portale blocca anche dal telefono" if host in tel_client.blocchi
                     and tel_client.blocchi[host] >= tel_client.stop_blocchi and host not in tel_client.limite
                     else "tetto di pagine raggiunto, elenco parziale" if host in tel_client.limite
                     else "letto per intero" if per_comune and all(per_comune.values()) else "elenco parziale")
            tel_righe.append(f"{sito}: {len(res_tutti)} annunci da {tel_client.pagine.get(host, 0)} pagine ({stato})")
        if not per_comune:
            continue
        if sito == "tecnocasa":
            _schede_tecnocasa(cfg, storage, cli, res_tutti)
        risultati[sito] = ingest(cfg, storage, res_tutti, zone, SITI_APIFY.get(sito, sito), per_comune,
                                 verifica=_verificatore(cfg, sito, cli))
        if sito == "immobiliare" and get(cfg, "scraping.scarica_dettaglio", True):
            _dettagli_immobiliare(cfg, storage, cli, res_tutti)
    if tel_client:
        log.info("pagine aperte dal telefono del negozio: %d", tel_client.richieste)
        tel_client.chiudi()
        tel_righe.insert(0, f"✅ Telefono raggiungibile: {tel_client.richieste} pagine aperte passando dal negozio")
    telefono.riepilogo(tel_righe)
    if browser_client:
        log.info("pagine aperte con il browser: %d", browser_client.richieste)
        browser_client.chiudi()
    log.info("richieste HTTP totali: %d", client.richieste)
    return risultati


def leggi_avvisi_email(cfg, storage: Storage, zone: MicrozoneSet, cartella: str | None = None) -> dict:
    """Novità di Immobiliare, Idealista e Casa.it dalle email di avviso delle ricerche salvate.
    Elenco sempre parziale: nessun annuncio viene segnato come sparito."""
    from . import email_avvisi
    esito = email_avvisi.leggi_cartella(cartella, cfg) if cartella else email_avvisi.leggi_casella(cfg, storage)
    if esito.errore:
        (log.info if esito.errore.startswith("casella non impostata") else log.warning)("avvisi email: %s", esito.errore)
    per_portale = email_avvisi.prepara(esito, cfg, storage)
    log.info("avvisi email: %d email nuove (%d con annunci), %d annunci, %d di comuni non seguiti",
             esito.email_lette, esito.email_con_annunci, sum(len(v) for v in per_portale.values()), esito.fuori_zona)
    risultati, nuovi = {}, 0
    for portale, res in per_portale.items():
        r = ingest(cfg, storage, res, zone, portale, False)
        nuovi += len(r["nuovi"])
        risultati[f"email_{portale}"] = r
    email_avvisi.riepilogo(esito, nuovi)
    return risultati


def _dettagli_immobiliare(cfg, storage, client, res: list[Listing]):
    """Scarica la scheda solo dei candidati interessanti (grandi o con €/mq basso)."""
    maxn = int(get(cfg, "scraping.max_dettagli_per_run", 40))
    mq_fr = float(get(cfg, "frazionamento.mq_min", 100))
    gia = {r["uid"] for r in storage.conn.execute(
        "SELECT uid FROM annunci WHERE length(coalesce(descrizione,''))>400").fetchall()}
    cand = [l for l in res if l.uid not in gia and l.mq and l.prezzo]
    # priorità: grandi (frazionamento) e €/mq più bassi
    cand.sort(key=lambda l: (0 if l.mq >= mq_fr else 1, l.prezzo / l.mq))
    for l in cand[:maxn]:
        immobiliare.arricchisci(client, l)
    if cand:
        storage.upsert(cand[:maxn])


_INIZIO_RACCOLTA: float | None = None      # impostato da scrape_tutto


def _tempo_schede_finito(cfg) -> bool:
    """Oltre ``scraping.minuti_max_schede`` dall'inizio della raccolta non si aprono altre schede: GitHub
    ferma il giro dopo 235 minuti e, fermato a metà, l'archivio non viene salvato."""
    minuti = float(get(cfg, "scraping.minuti_max_schede", 0) or 0)
    return bool(minuti and _INIZIO_RACCOLTA is not None and time.monotonic() - _INIZIO_RACCOLTA > minuti * 60)


def _schede_nuove(cfg, storage, client, res: list[Listing], fonte: str, arricchisci, maxn: int,
                  serve_agenzia: bool = True, rileggi_senza_posizione: bool = False):
    da_scaricare = _schede_da_aprire(cfg, storage, res, fonte, serve_agenzia, rileggi_senza_posizione)
    _apri_schede(cfg, client, da_scaricare, fonte, arricchisci, maxn)


def _schede_da_aprire(cfg, storage, res: list[Listing], fonte: str, serve_agenzia: bool = True,
                      rileggi_senza_posizione: bool = False) -> list[Listing]:
    """Siti con un elenco povero (senza coordinate, agenzia o descrizione): per gli annunci già in
    archivio questi dati si riprendono da lì, per quelli nuovi si scarica la scheda (al massimo
    ``maxn`` per giro, i più interessanti prima; gli altri al giro dopo, intanto con l'indirizzo
    dell'elenco)."""
    noti = {r["uid"]: r for r in storage.conn.execute(
        "SELECT uid, lat, lon, coord_precise, agenzia, microzona, mq, length(coalesce(descrizione,'')) AS nd "
        "FROM annunci WHERE source=?", (fonte,)).fetchall()}
    da_scaricare = []
    for l in res:
        r = noti.get(l.uid)
        if r is not None and r["lat"] is not None:
            l.lat, l.lon, l.coord_precise = r["lat"], r["lon"], bool(r["coord_precise"])
            if l.indirizzo and not _TIPO_VIA.match(l.indirizzo.strip()):
                l.coord_precise = False      # solo la località (Rinaldi): il punto è il centro della frazione
            l.microzona = r["microzona"]
        if r is not None and r["agenzia"] and not l.agenzia:
            l.agenzia = r["agenzia"]
        if r is not None and r["nd"] > len(l.descrizione or ""):
            l.descrizione = ""        # l'estratto dell'elenco non sostituisce la descrizione completa già letta
        if r is None or (serve_agenzia and not r["agenzia"]) or not r["nd"] or r["mq"] is None \
                or (rileggi_senza_posizione and not l.coord_precise):
            da_scaricare.append(l)
    mq_fr = float(get(cfg, "frazionamento.mq_min", 100))
    da_scaricare.sort(key=lambda l: (0 if (l.mq or 0) >= mq_fr else 1,
                                     (l.prezzo / l.mq) if l.prezzo and l.mq else 1e9))
    return da_scaricare


def _apri_schede(cfg, client, da_scaricare: list[Listing], fonte: str, arricchisci, maxn: int):
    fatte = 0
    for l in da_scaricare[:maxn]:
        if _tempo_schede_finito(cfg):
            log.warning("%s: tempo per le schede finito, le altre al prossimo giro", fonte)
            break
        arricchisci(client, l)
        fatte += 1
    log.info("%s: %d schede scaricate, %d rimandate al prossimo giro", fonte, fatte, len(da_scaricare) - fatte)


def _schede_tecnocasa(cfg, storage, client, res: list[Listing]):
    _schede_nuove(cfg, storage, client, res, "tecnocasa", tecnocasa.arricchisci,
                  int(get(cfg, "tecnocasa.max_schede_per_giro", 1000)))


def leggi_siti_agenzie(cfg, storage: Storage, zone: MicrozoneSet, client: PoliteClient,
                       comuni: list[str]) -> dict:
    """Siti delle singole agenzie (``agenzie.siti``): ognuno si legge una volta per intero e gli
    annunci si dividono poi per comune, come per il PVP."""
    risultati = {}
    seguiti = {norm(n): n for n in comuni}
    nomi = []
    for nome in get(cfg, "agenzie.siti", list(agenzie.LETTORI)) or []:
        if nome in agenzie.LETTORI:
            nomi.append(nome)
        else:
            log.warning("sito d'agenzia sconosciuto: %s", nome)
    # Siti diversi si leggono insieme (ognuno col suo ritmo lento); l'archivio si tocca solo da qui
    insieme = int(get(cfg, "agenzie.siti_insieme", 8)) if hasattr(client, "gemello") else 1
    clienti = {n: client.gemello() if hasattr(client, "gemello") else client for n in nomi}

    def elenco(nome):
        c = clienti[nome]
        prima = sum(c.blocchi.values())
        try:
            res, completo = agenzie.LETTORI[nome][0](cfg, c)
        except Exception:  # noqa: BLE001 - un sito cambiato non deve fermare gli altri
            log.exception("%s: lettura non riuscita", nome)
            return [], False
        return res, completo and sum(c.blocchi.values()) == prima

    with ThreadPoolExecutor(max(insieme, 1)) as ex:
        letti = dict(zip(nomi, ex.map(elenco, nomi)))
        lavori = []
        for nome in nomi:
            res, ok = letti[nome]
            res = [l for l in res if norm(l.comune) in seguiti]
            for l in res:
                l.comune = seguiti[norm(l.comune)]
            letti[nome] = res, ok
            da_aprire = _schede_da_aprire(cfg, storage, res, nome, serve_agenzia=False,
                                          rileggi_senza_posizione=nome in agenzie.CON_MAPPA)
            lavori.append(ex.submit(_apri_schede, cfg, clienti[nome], da_aprire, nome, agenzie.arricchisci,
                                    int(get(cfg, "agenzie.max_schede_per_giro", 1000))))
        for x in lavori:
            x.result()
    for nome in nomi:
        if clienti[nome] is not client:
            client.somma(clienti[nome])
        res, ok = letti[nome]
        risultati[nome] = ingest(cfg, storage, res, zone, nome, {n: ok for n in comuni})
    return risultati


def riassegna_zone(storage: Storage, zone: MicrozoneSet, cfg: dict) -> int:
    """Ricalcola la microzona di tutti gli annunci con coordinate in base alle zone attuali,
    così le zone nuove (o annullate) valgono subito anche per gli annunci già in archivio.
    Restituisce quanti annunci attivi restano senza zona."""
    tol = float(get(cfg, "microzone.tolleranza_confine_m", 0))
    righe = storage.conn.execute("SELECT uid, lat, lon, microzona, attivo FROM annunci").fetchall()
    cambiati = senza = 0
    for uid, lat, lon, vecchia, attivo in righe:
        nuova = zone.assign(lat, lon, tol) if lat is not None and lon is not None else vecchia
        if nuova != vecchia:
            storage.aggiorna_campi(uid, microzona=nuova)
            cambiati += 1
        if attivo == 1 and nuova is None:
            senza += 1
    storage.commit()
    attivi = sum(1 for r in righe if r[4] == 1)
    log.info("microzone ricalcolate: %d annunci cambiati di zona; attivi senza zona %d/%d", cambiati, senza, attivi)
    return senza


def analizza_e_esporta(cfg, storage: Storage, zone: MicrozoneSet, alert: bool = True,
                       dry_run_alert: bool = False) -> dict:
    riassegna_zone(storage, zone, cfg)
    if get(cfg, "geocoding.attivo", True):
        try:
            zona_testo.vie_dal_testo(storage, zone, cfg, _geocoder(cfg, storage), set(agenzie.LETTORI),
                                     int(get(cfg, "geocoding.vie_dal_testo_max", 400)))
        except Exception as e:  # noqa: BLE001 - le vie nel testo sono un di più: il sito si aggiorna lo stesso
            storage.conn.rollback()
            log.warning("ricerca delle vie nel testo saltata: %s", e)
    # foto principali con la scritta "VENDUTO": fuori dalle mediane, dentro i Trend vendite
    from .foto_venduto import controlla as controlla_foto
    try:
        controlla_foto(cfg, storage)
    except Exception as e:  # noqa: BLE001 - il controllo delle foto non deve fermare il giro
        log.warning("controllo foto 'VENDUTO' saltato: %s", e)
    aste_grezze: list = []
    comm_grezzi: list = []
    df = prepara(storage, cfg, aste_grezze, zone, comm_grezzi)
    omi = None
    if get(cfg, "analisi.omi.attivo", False):
        try:
            omi = OMI(cfg, zone)
        except (OSError, KeyError, ValueError) as e:
            log.warning("OMI non disponibile: %s", e)
    df, med = analizza(df, cfg, omi)
    from .analysis import analizza_aste
    aste = analizza_aste(aste_grezze, df, med, cfg)
    fraz = analizza_frazionamento(df, med, cfg)
    from .commerciali import analizza_commerciali
    comm = analizza_commerciali(comm_grezzi, df, cfg)
    out = resolve(cfg, cfg.get("cartella_output", "output"))
    out.mkdir(parents=True, exist_ok=True)
    stamp = dt.date.today().isoformat()
    nome = cfg["territorio"]["nome"].replace(" ", "_")
    xlsx = esporta(out / f"scouting_{nome}_{stamp}.xlsx", df, med, fraz, zone, cfg, aste=aste)
    html = mappa_analisi(out / f"mappa_{nome}_{stamp}.html", zone, df, med, fraz,
                         f"Scout immobili {cfg['territorio']['nome']} - {stamp}")
    testi = notifica(cfg, storage, df, fraz, dry_run=dry_run_alert) if alert else []
    risultato = {"excel": xlsx, "df": df, "med": med, "fraz": fraz, "aste": aste, "commerciali": comm}
    pubblicato = False
    if get(cfg, "supabase.attivo", False):
        from .supabase_sync import pubblica
        try:
            pubblicato = pubblica(cfg, storage, risultato, zone)
        except Exception as e:  # noqa: BLE001 - il report locale resta valido
            log.error("pubblicazione su Supabase fallita: %s", e)
    n_occ = int(df["occasione"].sum()) if not df.empty else 0
    log.info("Excel: %s | Mappa: %s | occasioni: %d | frazionabili: %d | aste: %d | negozi/uffici: %d | segnalazioni: %d",
             xlsx, html, n_occ, len(fraz), len(aste), len(comm), len(testi))
    return {"excel": xlsx, "mappa": html, "occasioni": n_occ, "frazionabili": len(fraz),
            "segnalazioni": testi, "df": df, "med": med, "fraz": fraz, "aste": aste, "commerciali": comm, "pubblicato": pubblicato}


__all__ = ["Path", "carica_zone", "ingest", "scrape_tutto", "analizza_e_esporta"]

"""Interfaccia a riga di comando: ``python -m scout <comando>``."""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .config import get, load_config, resolve

# i portali del giro Apify completo (Wikicasa si legge solo dove è attivo, Facebook a parte)
TUTTI_APIFY = "immobiliare_apify,idealista_apify,casa_apify,subito_apify,wikicasa_apify"


def _setup_log(cfg, verbose: bool):
    logdir = resolve(cfg, "data/log")
    logdir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        handlers=[logging.StreamHandler(sys.stdout),
                  logging.FileHandler(logdir / "scout.log", encoding="utf-8")],
    )


def main(argv=None):
    ap = argparse.ArgumentParser(prog="scout", description="Scouting immobili sottoprezzo per microzona")
    ap.add_argument("-c", "--config", default=None, help="file YAML (default: config.yaml)")
    ap.add_argument("-v", "--verbose", action="store_true")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("zone-importa-excel", help="importa i poligoni (e gli annunci storici) dai tuoi Excel")
    p.add_argument("files", nargs="+")
    p.add_argument("--aggiungi", action="store_true", help="aggiunge alle zone esistenti invece di sostituirle")
    p.add_argument("--no-annunci", action="store_true", help="non importare le righe annuncio storiche")

    p = sub.add_parser("zone-auto", help="propone microzone da OpenStreetMap")
    p.add_argument("--livello", choices=["base", "medio", "fine"], default="medio",
                   help="quali strade usare come confine")
    p.add_argument("--area-min", type=float, default=150_000, help="area minima zona in m² (default 150000)")
    p.add_argument("--solo-scoperto", action="store_true",
                   help="genera solo nelle parti del comune non coperte dalle tue zone")
    p.add_argument("--output", help="file GeoJSON di destinazione (default: quello in config)")

    p = sub.add_parser("zone-importa-geojson", help="sostituisce le zone con un GeoJSON (es. export dell'editor)")
    p.add_argument("file")

    p = sub.add_parser("zone-rinomina", help="rinomina una microzona")
    p.add_argument("vecchio")
    p.add_argument("nuovo")

    sub.add_parser("zone-elenco", help="elenca le microzone")
    sub.add_parser("editor", help="crea la mappa HTML per modificare le microzone")

    p = sub.add_parser("zone-hinterland", help="disegna da OpenStreetMap le microzone dei comuni dell'hinterland che non le hanno")
    p.add_argument("--livello", choices=["base", "medio", "fine"], default="medio")
    p.add_argument("--area-min", type=float, default=150_000, help="area minima zona in m² (default 150000)")
    p.add_argument("--rifai", action="store_true", help="ridisegna anche le zone automatiche già fatte (le tue restano)")
    p.add_argument("--minuti", type=float, default=20, help="tempo massimo: i comuni rimasti si fanno la volta dopo")

    p = sub.add_parser("abitati-hinterland", help="divide i comuni dell'hinterland in centro / frazioni / campagna (OSM)")
    p.add_argument("--rifai", action="store_true", help="ridivide anche i comuni già divisi (dalle zone di prima)")
    p.add_argument("--minuti", type=float, default=30, help="tempo massimo: i comuni rimasti si fanno la volta dopo")
    p = sub.add_parser("confronto-zone", help="mediane dei comuni vicini con le zone di prima e con quelle nuove "
                                              "(non modifica nulla)")

    p = sub.add_parser("scrape", help="scarica gli annunci dai siti attivi")
    p.add_argument("--siti", help="es. immobiliare,subito")
    p.add_argument("--comuni", help="tutti (default), verona, hinterland, vicenza e hinterland, oppure nomi separati da virgola")
    p.add_argument("--spesa-max", type=float, default=None,
                   help="dollari: se la stima del costo Apify li supera il giro non parte (non si spende nulla)")

    p = sub.add_parser("stima-costo", help="stima quanto costerebbe un giro Apify (non spende nulla)")
    p.add_argument("--siti", default=TUTTI_APIFY, help=f"default: {TUTTI_APIFY}")
    p.add_argument("--comuni", help="tutti (default), verona, hinterland, vicenza e hinterland, oppure nomi separati da virgola")
    p.add_argument("--riepilogo", help="file in cui aggiungere la tabella in Markdown (pagina del giro su GitHub)")

    p = sub.add_parser("apify-diagnosi", help="legge da Apify log e input di esecuzioni già fatte o lo schema "
                                              "di input di un actor (gratis, non avvia nulla)")
    p.add_argument("voci", nargs="*", help="id di esecuzioni Apify e/o actor (utente/nome)")

    p = sub.add_parser("importa-html", help="importa pagine di ricerca salvate dal browser")
    p.add_argument("cartella")
    p.add_argument("--archivia", action="store_true",
                   help="sposta i file letti in importate/<data>/ (usato da AVVIA.bat)")
    p.add_argument("--fonte-completa", action="store_true",
                   help="le pagine coprono tutta la ricerca: segna come rimossi gli annunci non presenti")

    p = sub.add_parser("avvisi-email", help="legge gli avvisi email dei portali (casella dei segreti SCOUT_EMAIL_*)")
    p.add_argument("--cartella", help="leggi invece le email salvate come file .eml in questa cartella")

    p = sub.add_parser("importa-csv", help="importa annunci da CSV (es. Facebook Marketplace)")
    p.add_argument("file")
    p.add_argument("--fonte", default="facebook")

    p = sub.add_parser("analizza", help="calcola mediane/scostamenti e genera Excel + mappa")
    p.add_argument("--no-alert", action="store_true")
    p.add_argument("--prova-alert", action="store_true", help="mostra gli alert senza inviarli")

    p = sub.add_parser("run", help="esecuzione giornaliera completa: scrape + analisi + alert")
    p.add_argument("--siti")
    p.add_argument("--comuni", help="tutti (default), verona, hinterland, vicenza e hinterland, oppure nomi separati da virgola")

    p = sub.add_parser("esporta-json", help="esporta i risultati in JSON (dati demo per il sito web)")
    p.add_argument("file", nargs="?", default="web/public/demo.json")

    sub.add_parser("stato", help="statistiche del database")
    p = sub.add_parser("padova", help="negozi e uffici di privati a Padova e hinterland: aggiorna la pagina padova/ "
                       "(Subito, gratis)")
    p.add_argument("--riepilogo", default=None, help="file in cui aggiungere il riepilogo (es. $GITHUB_STEP_SUMMARY)")
    p = sub.add_parser("ricontrolla-rimossi", help="riapre la pagina degli annunci rimossi di recente: "
                       "quelli ancora online tornano attivi")
    p.add_argument("--fonte", default="subito")
    p.add_argument("--giorni", type=int, default=7, help="rimossi negli ultimi N giorni")
    p = sub.add_parser("controllo-zone", help="elenca gli annunci con la zona da verificare (non modifica nulla)")
    p.add_argument("--uid", nargs="*", default=[], help="mostra i dettagli di questi annunci (es. wikicasa:31363581)")
    p = sub.add_parser("test-alert", help="invia un messaggio di prova su Telegram/email")

    p = sub.add_parser("archivio-carica", help="mette online (Supabase, spazio privato) l'archivio di questo PC")
    p.add_argument("--forza", action="store_true", help="sostituisce l'archivio online con quello locale")

    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    _setup_log(cfg, a.verbose)
    log = logging.getLogger("scout")

    from .archivio_cloud import COMANDI_LETTURA, COMANDI_MODIFICA, ArchivioCloud, ArchivioError
    db_path = resolve(cfg, cfg["database"])
    if a.cmd == "archivio-carica":
        try:
            ArchivioCloud(cfg, db_path).prima_volta(forza=a.forza)
        except ArchivioError as e:
            sys.exit(f"ERRORE: {e}")
        print("Archivio caricato online. Da ora i .bat e GitHub usano questa copia condivisa.")
        return
    archivio = None
    if a.cmd in COMANDI_LETTURA | COMANDI_MODIFICA:
        archivio = ArchivioCloud(cfg, db_path)
        try:
            archivio.scarica(modifica=a.cmd in COMANDI_MODIFICA)
        except ArchivioError as e:
            sys.exit(f"ERRORE: {e}")
    try:
        _esegui(a, cfg, log)
    finally:
        if archivio is not None:
            try:
                archivio.carica()
            except ArchivioError as e:
                sys.exit(f"ERRORE: {e}")
            finally:
                archivio.rilascia()


def _esegui(a, cfg, log):

    from .geo.microzones import MicrozoneSet
    from .pipeline import analizza_e_esporta, carica_zone, ingest, scrape_tutto
    from .storage import Storage

    zone_path = resolve(cfg, cfg["microzone"]["file"])

    if a.cmd == "zone-importa-excel":
        from .excel_import import importa_annunci_storici, importa_poligoni
        nuove, avvisi = importa_poligoni(a.files, cfg["territorio"]["comune"])
        for w in avvisi:
            log.warning(w)
        zone = nuove
        if a.aggiungi:
            vecchie = carica_zone(cfg)
            zone = MicrozoneSet(vecchie.zone + [z for z in nuove.zone if z.nome not in vecchie.names()])
        zone.save(zone_path)
        log.info("salvate %d microzone in %s", len(zone), zone_path)
        if not a.no_annunci:
            mappa = {(z.props.get("file"), z.props.get("foglio")): z.nome for z in nuove.zone}
            storici = importa_annunci_storici(a.files, mappa)
            st = Storage(resolve(cfg, cfg["database"]))
            st.upsert(storici)
            for l in storici:   # dati storici: non attivi, "rimossi" alla data dell'annuncio
                st.aggiorna_campi(l.uid, attivo=0, removed_at=l.data_pubblicazione or "2000-01-01",
                                  first_seen=l.data_pubblicazione or "2000-01-01")
            st.commit()
            log.info("importati %d annunci storici dagli Excel (non attivi, solo consultazione)", len(storici))

    elif a.cmd == "zone-auto":
        from .geo.osm_zoning import proponi_microzone
        esistenti = carica_zone(cfg) if a.solo_scoperto else None
        zs = proponi_microzone(cfg["territorio"]["comune"], get(cfg, "scraping.user_agent"),
                               a.livello, a.area_min, esistenti=esistenti)
        out = Path(a.output) if a.output else zone_path
        if out.exists() and not a.output:
            backup = out.with_suffix(".backup.geojson")
            out.replace(backup)
            log.info("zone precedenti salvate in %s", backup)
        zs.save(out)
        log.info("proposte %d microzone -> %s (rivedile con 'scout editor')", len(zs), out)

    elif a.cmd == "zone-importa-geojson":
        zs = MicrozoneSet.load(a.file)
        nomi = set()
        for i, z in enumerate(zs.zone, 1):
            if not z.props.get("nome") or z.nome in nomi:
                z.nome = f"Nuova zona {i}"
            nomi.add(z.nome)
        zs.save(zone_path)
        log.info("salvate %d microzone", len(zs))

    elif a.cmd == "zone-rinomina":
        zs = carica_zone(cfg)
        z = zs.get(a.vecchio)
        if not z:
            sys.exit(f"zona '{a.vecchio}' non trovata")
        z.nome = a.nuovo
        zs.save(zone_path)
        st = Storage(resolve(cfg, cfg["database"]))
        st.conn.execute("UPDATE annunci SET microzona=? WHERE microzona=?", (a.nuovo, a.vecchio))
        st.commit()

    elif a.cmd == "zone-elenco":
        zs = carica_zone(cfg)
        for z in zs.zone:
            print(f"{z.nome:40s} {zs.area_m2(z.nome) / 1e6:6.2f} km²  {z.props.get('fonte', '')}")
        for x, y, pct in zs.overlaps_report():
            print(f"ATTENZIONE sovrapposizione {pct}%: {x} / {y}")

    elif a.cmd == "editor":
        from .mappa import editor_microzone
        out = resolve(cfg, cfg.get("cartella_output", "output")) / "editor_microzone.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        print(editor_microzone(out, carica_zone(cfg)))

    elif a.cmd == "zone-hinterland":
        from .geo.osm_zoning import disegna_hinterland
        for riga in disegna_hinterland(cfg, a.livello, a.area_min, a.rifai, a.minuti):
            log.info(riga)

    elif a.cmd == "abitati-hinterland":
        from .geo.abitati import abitati_hinterland, scarica_produttive
        for riga in abitati_hinterland(cfg, a.rifai, a.minuti):
            log.info(riga)
        log.info(scarica_produttive(cfg))

    elif a.cmd == "confronto-zone":
        from .geo.abitati import confronto
        st = Storage(resolve(cfg, cfg["database"]))
        print(confronto(cfg, st, carica_zone(cfg)))

    elif a.cmd == "scrape":
        st = Storage(resolve(cfg, cfg["database"]))
        siti = a.siti.split(",") if a.siti else None
        comuni = _comuni(cfg, a.comuni)
        if siti and any(s.endswith("_apify") for s in siti):
            from .stima_costo import stima, testo, totale
            voci = stima(cfg, st, siti, comuni)
            log.info("stima del costo prima di partire:\n%s", testo(voci))
            if a.spesa_max is not None and totale(voci)[0] > a.spesa_max:
                sys.exit(f"ERRORE: costo stimato {totale(voci)[0]:.2f} $ oltre la spesa massima scelta "
                         f"({a.spesa_max:.2f} $): giro NON lanciato, nessuna spesa. Scegli meno comuni o "
                         f"meno portali, oppure alza la spesa massima.")
            if a.spesa_max is not None:
                # tetto vero, fatto rispettare da Apify: il giro intero non può spendere di più
                from .scrapers import apify_immobiliare
                apify_immobiliare.BUDGET = apify_immobiliare.Budget(a.spesa_max)
        scrape_tutto(cfg, st, carica_zone(cfg), siti, comuni)
        if siti and any(s.endswith("_apify") for s in siti):
            from .scrapers.apify_immobiliare import BUDGET
            if BUDGET.massimo is not None:
                log.info("spesa Apify di questo giro: %.2f $ (massimo %.2f $)", BUDGET.speso, BUDGET.massimo)

    elif a.cmd == "apify-diagnosi":
        from .apify_diagnosi import diagnosi
        from .scrapers.apify_immobiliare import token
        tok = token(cfg)
        if not tok:
            sys.exit("ERRORE: manca il token Apify (SCOUT_APIFY_TOKEN)")
        voci = a.voci or [get(cfg, "apify.attore", "crawloop/immobiliare-it-scraper"),
                          get(cfg, "subito_apify.attore", "memo23/subito-real-estate-scraper")]
        print("\n".join(diagnosi(tok, voci)))

    elif a.cmd == "stima-costo":
        from .stima_costo import stima, testo
        st = Storage(resolve(cfg, cfg["database"]))
        voci = stima(cfg, st, a.siti.split(","), _comuni(cfg, a.comuni))
        print(testo(voci))
        if a.riepilogo:
            with open(a.riepilogo, "a", encoding="utf-8") as f:
                f.write(testo(voci, markdown=True) + "\n")

    elif a.cmd == "importa-html":
        from .importa import importa_html
        st = Storage(resolve(cfg, cfg["database"]))
        if not Path(a.cartella).exists():
            Path(a.cartella).mkdir(parents=True)
        res = importa_html(a.cartella, archivia=a.archivia, comune=cfg["territorio"].get("comune"))
        log.info("pagine salvate: %d annunci importati", len(res))
        per_fonte = {}
        for l in res:
            per_fonte.setdefault(l.source, []).append(l)
        for fonte, ls in per_fonte.items():
            ingest(cfg, st, ls, carica_zone(cfg), fonte, a.fonte_completa)

    elif a.cmd == "avvisi-email":
        from .pipeline import leggi_avvisi_email
        st = Storage(resolve(cfg, cfg["database"]))
        leggi_avvisi_email(cfg, st, carica_zone(cfg), a.cartella)

    elif a.cmd == "importa-csv":
        from .importa import importa_csv
        st = Storage(resolve(cfg, cfg["database"]))
        ingest(cfg, st, importa_csv(a.file, a.fonte), carica_zone(cfg), a.fonte, False)

    elif a.cmd == "analizza":
        st = Storage(resolve(cfg, cfg["database"]))
        r = analizza_e_esporta(cfg, st, carica_zone(cfg), alert=not a.no_alert, dry_run_alert=a.prova_alert)
        if r.get("pubblicato"):
            print("Risultati pubblicati sul sito (Supabase).")
        if a.prova_alert:
            print("\n\n".join(r["segnalazioni"]) or "nessuna nuova segnalazione")
        print(f"Excel: {r['excel']}\nMappa: {r['mappa']}\nOccasioni: {r['occasioni']} - Frazionabili: {r['frazionabili']}")

    elif a.cmd == "run":
        st = Storage(resolve(cfg, cfg["database"]))
        zone = carica_zone(cfg)
        scrape_tutto(cfg, st, zone, a.siti.split(",") if a.siti else None, _comuni(cfg, a.comuni))
        r = analizza_e_esporta(cfg, st, zone)
        print(f"Excel: {r['excel']}\nMappa: {r['mappa']}\nOccasioni: {r['occasioni']} - Frazionabili: {r['frazionabili']}")

    elif a.cmd == "esporta-json":
        from .supabase_sync import costruisci_payload, esporta_json
        st = Storage(resolve(cfg, cfg["database"]))
        zone = carica_zone(cfg)
        r = analizza_e_esporta(cfg, st, zone, alert=False)
        print(esporta_json(a.file, costruisci_payload(cfg, st, r, zone, "demo")))

    elif a.cmd == "ricontrolla-rimossi":
        import datetime as dt
        from .scrapers import browser
        from .scrapers.base import PoliteClient
        from .verifica_rimossi import ripristina
        client = PoliteClient(cfg)
        if a.fonte == "subito" and browser.disponibile():
            client = browser.BrowserClient(cfg, client)   # Subito rifiuta le richieste semplici da GitHub
        dal = (dt.date.today() - dt.timedelta(days=a.giorni)).isoformat()
        try:
            ripristina(Storage(resolve(cfg, cfg["database"])), client, a.fonte, dal)
        finally:
            getattr(client, "chiudi", lambda: None)()
    elif a.cmd == "padova":
        from . import padova
        from .scrapers import browser
        from .scrapers.base import PoliteClient
        client = PoliteClient(cfg)
        if browser.disponibile():
            client = browser.BrowserClient(cfg, client)   # Subito rifiuta le richieste semplici da GitHub
        try:
            r = padova.esegui(client, client_agenzie=PoliteClient(cfg))
        finally:
            getattr(client, "chiudi", lambda: None)()
        testo = (f"**Padova, negozi e uffici di privati:** {r['immobili']} immobili ({r['nuovi']} nuovi, "
                 f"{r['ribassi_oggi']} ribassati, {r['usciti_oggi']} usciti), {r['cessioni']} cessioni di attività; "
                 f"letti {r['letti']} annunci Subito" + ("" if r["completa"] else " (lettura incompleta)")
                 + (f"; siti agenzie: " + ", ".join(f"{k} {n}" for k, n in r["agenzie"].items()) if r["agenzie"] else ""))
        print(testo)
        if a.riepilogo:
            with open(a.riepilogo, "a", encoding="utf-8") as fh:
                fh.write(testo + "\n")
    elif a.cmd == "stato":
        st = Storage(resolve(cfg, cfg["database"]))
        for row in st.conn.execute("SELECT source, SUM(attivo) attivi, COUNT(*) totali, "
                                   "SUM(microzona IS NULL) senza_zona FROM annunci GROUP BY source"):
            print(dict(row))
        for row in st.conn.execute("SELECT coalesce(comune, ?) comune, SUM(attivo) attivi, "
                                   "SUM(attivo=1 AND microzona IS NULL) attivi_senza_zona FROM annunci "
                                   "GROUP BY 1 ORDER BY 2 DESC", (cfg["territorio"]["comune"],)):
            print(dict(row))
        for row in st.conn.execute("SELECT * FROM esecuzioni ORDER BY id DESC LIMIT 10"):
            print(dict(row))

    elif a.cmd == "controllo-zone":
        from .analysis import prepara
        from .pipeline import riassegna_zone
        st = Storage(resolve(cfg, cfg["database"]))
        zone = carica_zone(cfg)
        riassegna_zone(st, zone, cfg)
        df = prepara(st, cfg, [], zone)
        att = df[df["attivo"] == 1] if not df.empty else df
        print(f"annunci attivi valutati: {len(att)}; zona da verificare: {int(att['zona_dubbia'].sum()) if len(att) else 0}"
              f"; indirizzo dell'agenzia: {int(att['indirizzo_agenzia'].sum()) if len(att) else 0}")
        _comuni_fuori(att, st, cfg)
        _controllo_non_case(st, cfg)
        _controllo_nuda(st)
        for uid in a.uid:
            r = st.conn.execute("SELECT * FROM annunci WHERE uid = ?", (uid,)).fetchone()
            if r is None:
                print(f"{uid}: non trovato nell'archivio")
                continue
            d = dict(r)
            riga = df[df["uid"] == uid] if not df.empty else df
            print(f"\n{uid} | {d.get('url')}\n  zona {d.get('microzona')} | lat {d.get('lat')} lon {d.get('lon')} "
                  f"precise {d.get('coord_precise')} | indirizzo {d.get('indirizzo')!r} | comune {d.get('comune')}"
                  f"\n  agenzia {d.get('agenzia')} | {d.get('prezzo')} € {d.get('mq')} mq | scartato {d.get('scartato')} "
                  f"{d.get('motivo_scarto') or ''}\n  titolo: {d.get('titolo')}\n  descrizione: {(d.get('descrizione') or '')[:900]}"
                  f"\n  segnalazioni: {list(riga['flags'].iloc[0]) if len(riga) else 'rappresentato da un doppione'}")

    elif a.cmd == "test-alert":
        from .alerts import invia_email, invia_telegram
        t = invia_telegram(cfg, ["✅ Scout immobili: test alert Telegram"])
        e = invia_email(cfg, "Scout immobili: test", ["Test alert email"])
        print(f"Telegram inviati: {t} - Email: {'ok' if e else 'non inviata/non attiva'}")


def _comuni(cfg, quali):
    from .territori import scegli
    try:
        return scegli(cfg, quali)
    except ValueError as e:
        sys.exit(f"ERRORE: {e}")


if __name__ == "__main__":
    main()


def _comuni_fuori(att, st, cfg) -> None:
    """Nel log: annunci che dicono di essere in un comune non seguito (per vedere gli eventuali sbagli)."""
    import re
    from .controllo_zona import _link_doppioni, comune_fuori, comuni_fuori
    from .models import Listing
    fuori = comuni_fuori(cfg)
    testi = {r["url"]: r["descrizione"] or "" for r in st.conn.execute("SELECT url, descrizione FROM annunci")}
    for _, r in att.iterrows():
        for f in (f for f in r["flags"] if "un comune che non seguiamo" in f):
            l = Listing(source=r["source"], source_id=str(r["source_id"]), doppioni=r["doppioni"])
            pezzi = [f"{t[max(0, c[1] - 70):c[1] + 40]}" for t in (testi.get(u, "") for u in [r["url"], *_link_doppioni(l)])
                     if (c := comune_fuori(t, fuori))]
            estratto = re.sub(r"\d{4,}", "#", re.sub(r"\s+", " ", pezzi[0] if pezzi else "(titolo o indirizzo)"))
            print(f"  comune non seguito | {r['uid']} | {f} | {r['url']} | ...{estratto}...")


def _controllo_non_case(st, cfg) -> None:
    """Nel log: annunci attivi che il titolo dice non essere case, e quelli tenuti come case da guardare."""
    import re
    from collections import Counter
    from . import commerciali
    tenuti = {r["uid"] for r in st.conn.execute("SELECT uid FROM annunci WHERE attivo=1 AND scartato=0")}
    motivi = Counter(r["motivo_scarto"] for r in st.conn.execute(
        "SELECT motivo_scarto FROM annunci WHERE attivo=1 AND motivo_scarto LIKE '%(dal titolo)'"))
    print(f"\nscartati dal titolo: {dict(motivi)}")
    altro = re.compile(r"capannon|\blocale\b(?! caldaia| lavanderia)|negozi|\bbar\b|tabacch|ristorant|licenz|avviament|"
                       r"albergh|hotel|uffici|palazz|edificio|stabile", re.I)
    righe, generi = [], Counter()
    for l in st.listings():
        testo = f"{l.titolo or ''} / {l.indirizzo or ''}"
        if l.source == "idealista":
            generi[((l.indirizzo or "").split(" in ")[0][:30], l.tipologia, l.uid in tenuti)] += 1
            if commerciali.titolo_escluso(l) or commerciali.titolo_locale(l):
                righe.append(f"ORA FUORI {l.uid} | {l.tipologia} | {testo}")
        if l.uid in tenuti and altro.search(testo):
            righe.append(f"ANCORA CASA {l.uid} | {l.tipologia} | {testo}")
    print("Idealista, genere:", [(k, n) for k, n in generi.most_common(40)])
    for r in sorted(righe)[:200]:
        print("   ", r[:190])


def _controllo_nuda(st) -> None:
    """Nel log: annunci scartati come nuda proprietà e annunci che ne parlano ma non sono stati
    scartati (per controllare che il riconoscimento non perda casi né scarti per sbaglio)."""
    import re
    rows = st.conn.execute("SELECT uid, attivo, scartato, motivo_scarto, titolo, descrizione, tipologia, prezzo, mq "
                           "FROM annunci").fetchall()
    motivi = ("nuda proprietà", "solo usufrutto")
    scartati = [r for r in rows if r["motivo_scarto"] in motivi]
    print(f"\nnuda proprietà / solo usufrutto scartati: {len(scartati)} "
          f"(attivi {sum(1 for r in scartati if r['attivo'] == 1)})")
    largo = re.compile(r"nud[ao]|usufrutt|vitalizi", re.I)
    for r in scartati + [r for r in rows if r["motivo_scarto"] not in motivi
                         and largo.search(f"{r['titolo']} {r['descrizione']} {r['tipologia']}")]:
        testo = f"{r['titolo'] or ''} | {r['tipologia'] or ''} | {r['descrizione'] or ''}"
        pezzi = ["..." + testo[max(0, m.start() - 80):m.end() + 80].replace("\n", " ") + "..."
                 for m in list(largo.finditer(testo))[:2]]
        print(f"  [{'SCARTATO ' + r['motivo_scarto'] if r['motivo_scarto'] in motivi else 'tenuto: ' + str(r['motivo_scarto'])}]"
              f" {r['uid']} attivo={r['attivo']} {r['prezzo']} € {r['mq']} mq :: {' // '.join(pezzi)}")

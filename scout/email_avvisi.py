"""Avvisi email dei portali: le novità di Immobiliare, Idealista e Casa.it lette dalla posta.

I portali bloccano il bot (DataDome, Cloudflare), ma mandano volentieri le email "nuovi annunci per la tua
ricerca" a chi salva una ricerca. Il bot legge quelle email da una casella dedicata (IMAP, es. Gmail con
una "password per le app") e mette gli annunci nell'archivio come una fonte qualsiasi.

Cosa c'è in un'email di avviso: per ogni annuncio il link (da cui si ricava il codice del portale, lo
stesso usato da Apify, quindi niente doppioni), di solito prezzo, mq, locali e la zona o la via.
Mancano descrizione, piano, foto e coordinate: la scheda completa arriva col giro Apify. Un annuncio
già in archivio si aggiorna solo nei campi presenti nell'email (prezzo, ribassi, "ancora online").

Il progetto è pubblico: nel log non finiscono mai indirizzo della casella, oggetti o testi delle email.
"""
from __future__ import annotations

import datetime as dt
import email
import email.policy
import email.utils
import imaplib
import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from bs4 import BeautifulSoup

from .config import get
from .geo.geocode import estrai_indirizzo
from .models import Listing
from .normalize import num
from .territori import norm, principale, tutti_i_comuni

log = logging.getLogger(__name__)

# codice dell'annuncio nel link della scheda, per portale (stessi codici degli altri scraper e di Apify)
PORTALI = {
    "immobiliare": (re.compile(r"immobiliare\.it/(?:[a-z]{2}/)?annunci/(\d{5,})", re.I), "https://www.immobiliare.it/annunci/{}/"),
    "idealista": (re.compile(r"idealista\.it/(?:[a-z]{2}/)?immobile/(\d{5,})", re.I), "https://www.idealista.it/immobile/{}/"),
    "casa": (re.compile(r"casa\.it/immobili/(\d{5,})", re.I), "https://www.casa.it/immobili/{}/"),
}
FLAG = "dati dall'avviso email (scheda incompleta)"
CAMPI_COMUNE = 400        # caratteri di testo attorno al link in cui cercare il comune

_CIFRA = r"(\d{1,3}(?:[.  ']\d{3})+(?:,\d+)?|\d{4,}(?:,\d+)?)"
_EURO = re.compile(r"(?:€\s*" + _CIFRA + r"|" + _CIFRA + r"\s*(?:€|euro\b))", re.I)
_MQ = re.compile(r"(\d{2,4}(?:[.,]\d+)?)\s*(?:m²|m2|mq|metri quadr)", re.I)
_LOCALI = re.compile(r"(\d{1,2})\s*local[ei]", re.I)
_BAGNI = re.compile(r"(\d)\s*bagn[io]", re.I)
_RIBASSO = re.compile(r"(?:prezzo\s+)?(?:ribassat|ridott|abbassat|sceso)", re.I)
_TIPI_RES = re.compile(r"\b(monolocale|bilocale|trilocale|quadrilocale|pentalocale|appartamento|attico|mansarda|"
                       r"villa|villetta|casa|rustico|loft|plurilocale|porzione|terratetto|terra-tetto|duplex)\b", re.I)


@dataclass
class Esito:
    email_lette: int = 0
    email_con_annunci: int = 0
    annunci: list[Listing] = field(default_factory=list)
    fuori_zona: int = 0          # annunci di comuni che il bot non segue
    per_portale: dict[str, int] = field(default_factory=dict)
    errore: str | None = None


# ---------------------------------------------------------------------------------------- link
def _link_diretto(href: str) -> str:
    """I link delle newsletter passano spesso da un "contatore di clic" che ha l'indirizzo vero in un
    parametro (url=, u=, target=...), a volte codificato due volte: lo si tira fuori senza aprirlo."""
    h = href or ""
    for _ in range(3):
        if any(p.search(h) for p, _ in PORTALI.values()):
            return h
        try:
            q = parse_qs(urlparse(h).query)
        except ValueError:
            return h
        dentro = [v for vs in q.values() for v in vs if "http" in v or "%2F" in v]
        if not dentro:
            dec = unquote(h)
            if dec == h:
                return h
            h = dec
        else:
            h = unquote(dentro[0])
    return h


def riconosci(href: str) -> tuple[str, str] | None:
    """(portale, codice) da un link, o None."""
    h = _link_diretto(href)
    for portale, (pat, _) in PORTALI.items():
        m = pat.search(h)
        if m:
            return portale, m.group(1)
    return None


def segui_redirect(href: str, sessione=None, max_salti: int = 5) -> str:
    """Per i contatori di clic che non dicono dove portano: si chiede solo al contatore (mai al portale)
    dove rimanda, fermandosi appena l'indirizzo è quello di una scheda."""
    import requests
    s = sessione or requests.Session()
    url = href
    for _ in range(max_salti):
        if riconosci(url) or not url.startswith("http"):
            return url
        host = urlparse(url).netloc.lower()
        if any(p in host for p in ("immobiliare.it", "idealista.it", "casa.it")):
            return url     # mai aprire le pagine dei portali
        try:
            r = s.head(url, allow_redirects=False, timeout=15)
            if r.status_code in (405, 400):
                r = s.get(url, allow_redirects=False, timeout=15, stream=True)
        except requests.RequestException:
            return url
        dove = r.headers.get("Location")
        if not dove or r.status_code not in (301, 302, 303, 307, 308):
            return url
        url = requests.compat.urljoin(url, dove)
    return url


# ---------------------------------------------------------------------------------------- testo
def _prezzo(testo: str) -> tuple[float | None, float | None]:
    """(prezzo, prezzo di prima se l'email segnala un ribasso). Si scartano cifre da rata/mutuo."""
    valori = []
    for m in _EURO.finditer(testo):
        dopo = testo[m.end():m.end() + 12].lower()
        prima = testo[max(0, m.start() - 25):m.start()].lower()
        if "/mes" in dopo or "al mese" in dopo or "rata" in prima or "mutuo" in prima or "/m²" in dopo or "/mq" in dopo:
            continue
        v = num(m.group(1) or m.group(2))
        if v and 10000 <= v <= 20_000_000:
            valori.append(v)
    if not valori:
        return None, None
    if len(valori) >= 2 and _RIBASSO.search(testo) and valori[1] != valori[0]:
        nuovo, vecchio = min(valori[:2]), max(valori[:2])
        return nuovo, vecchio
    return valori[0], None


def _comune(testo: str, comuni: list[str]) -> str | None:
    """Il comune seguito citato nel testo; a parità vince il nome più lungo
    ("Villafranca di Verona" prima di "Verona")."""
    t = f" {norm(testo)} "
    # "provincia di Verona" non dice il comune
    t = re.sub(r" provincia (di )?(verona|vicenza) ", " ", t)
    # "via Vicenza, Verona" è a Verona: il nome di una via non è il comune
    senza_vie = re.sub(r" (via|viale|corso|piazza|piazzale|strada|statale) (verona|vicenza) ", " ", t)
    t = senza_vie if any(f" {norm(c)} " in senza_vie for c in comuni) else t
    for c in sorted(comuni, key=lambda n: -len(norm(n))):
        n = norm(c)
        if n and f" {n} " in t:
            return c
    # nomi corti usati dai portali: "Villafranca", "Negrar", "San Giovanni L."
    for c in comuni:
        corto = norm(re.sub(r"\s+di\s+\w+$", "", c))
        if corto != norm(c) and f" {corto} " in t:
            return c
    return None


def _da_testo(portale: str, sid: str, titolo: str, testo: str, comuni: list[str], data: str | None) -> Listing:
    prezzo, prima = _prezzo(testo)
    m_mq = _MQ.search(testo)
    m_loc = _LOCALI.search(testo)
    m_bagni = _BAGNI.search(testo)
    titolo = re.sub(r"\s+", " ", titolo or "").strip()
    if not titolo or len(titolo) < 6:
        titolo = re.sub(r"\s+", " ", testo).strip()[:120]
    tipo = _TIPI_RES.search(f"{titolo} {testo}")
    indirizzo = estrai_indirizzo(titolo) or estrai_indirizzo(testo)
    return Listing(
        source=portale, source_id=sid, url=PORTALI[portale][1].format(sid),
        titolo=titolo[:200], descrizione="",
        prezzo=prezzo, mq=num(m_mq.group(1)) if m_mq else None,
        locali=int(m_loc.group(1)) if m_loc else None,
        bagni=int(m_bagni.group(1)) if m_bagni else None,
        prezzo_ribassato_da=prima,
        data_pubblicazione=data,
        indirizzo=indirizzo, coord_precise=False,
        tipologia=tipo.group(1).capitalize() if tipo else None,
        comune=_comune(testo, comuni),
        flags=[FLAG],
    )


def _blocco(a, chiave: tuple[str, str]):
    """Il riquadro dell'annuncio attorno al link: il contenitore più grande che parla solo di lui."""
    best = a
    nodo = a.parent
    while nodo is not None and nodo.name not in ("body", "[document]", "html"):
        altri = {riconosci(x.get("href", "")) for x in nodo.find_all("a", href=True)} - {None, chiave}
        if altri:
            break
        best = nodo
        if len(nodo.get_text(" ", strip=True)) > 1500:
            break
        nodo = nodo.parent
    return best


def annunci_da_html(html: str, comuni: list[str], data: str | None = None,
                    risolvi=None) -> list[Listing]:
    """Annunci di un'email HTML di avviso. ``risolvi``: funzione per i link-contatore opachi (o None)."""
    soup = BeautifulSoup(html, "lxml")
    for t in soup(["style", "script", "head"]):
        t.decompose()
    gruppi: dict[tuple[str, str], list] = {}
    for a in soup.find_all("a", href=True):
        k = riconosci(a["href"])
        if k is None and risolvi is not None and a["href"].startswith("http") and \
                not re.search(r"unsubscri|disiscri|cancella|privacy|preferenz|app(?:store|le)|play\.google|"
                              r"facebook|instagram|twitter|linkedin|youtube", a["href"], re.I):
            k = riconosci(risolvi(a["href"]))
            if k:
                a["href"] = PORTALI[k[0]][1].format(k[1])
        if k:
            gruppi.setdefault(k, []).append(a)
    out = []
    for (portale, sid), links in gruppi.items():
        blocco = _blocco(links[0], (portale, sid))
        testo = blocco.get_text(" ", strip=True)
        titoli = [x.get_text(" ", strip=True) for x in links]
        titoli += [i.get("alt", "") for x in links for i in x.find_all("img")]
        titolo = max(titoli, key=lambda s: (bool(_TIPI_RES.search(s)), len(s) < 200, len(s)), default="")
        out.append(_da_testo(portale, sid, titolo, testo, comuni, data))
    return out


def annunci_da_testo(testo: str, comuni: list[str], data: str | None = None) -> list[Listing]:
    """Email solo testo: ogni link a una scheda con le righe che lo precedono."""
    out, visti = [], set()
    righe = testo.splitlines()
    inizio = 0
    for i, r in enumerate(righe):
        for href in re.findall(r"https?://\S+", r):
            k = riconosci(href.strip("<>()[]\"'"))
            if not k or k in visti:
                continue
            visti.add(k)
            pezzo = " ".join(x.strip() for x in righe[inizio:i + 1] if not x.strip().startswith("http"))
            titolo = next((x.strip() for x in righe[inizio:i + 1] if _TIPI_RES.search(x)), "")
            out.append(_da_testo(k[0], k[1], titolo, re.sub(r"https?://\S+", " ", pezzo), comuni, data))
            inizio = i + 1
    return out


def annunci_da_email(msg: email.message.Message, comuni: list[str], risolvi=None) -> list[Listing]:
    data = None
    try:
        d = email.utils.parsedate_to_datetime(msg.get("Date", ""))
        data = d.date().isoformat() if d else None
    except (TypeError, ValueError):
        pass
    html = testo = None
    for parte in msg.walk():
        tipo = parte.get_content_type()
        if parte.get_content_maintype() == "multipart" or parte.get_filename():
            continue
        if tipo in ("text/html", "text/plain"):
            try:
                contenuto = parte.get_content() if hasattr(parte, "get_content") else \
                    parte.get_payload(decode=True).decode(parte.get_content_charset() or "utf-8", "ignore")
            except (LookupError, KeyError, AttributeError):
                contenuto = (parte.get_payload(decode=True) or b"").decode("utf-8", "ignore")
            if tipo == "text/html" and html is None:
                html = contenuto
            elif tipo == "text/plain" and testo is None:
                testo = contenuto
        elif tipo == "message/rfc822":       # avviso inoltrato come allegato
            for sub in parte.get_payload() or []:
                return annunci_da_email(sub, comuni, risolvi)
    if html:
        res = annunci_da_html(html, comuni, data, risolvi)
        if res:
            return res
    return annunci_da_testo(testo or "", comuni, data)


# ---------------------------------------------------------------------------------------- casella
def credenziali() -> tuple[str, str, str] | None:
    utente = os.environ.get("SCOUT_EMAIL_UTENTE", "").strip()
    pw = os.environ.get("SCOUT_EMAIL_PASSWORD", "").replace(" ", "").strip()
    server = os.environ.get("SCOUT_EMAIL_SERVER", "").strip()
    if not utente or not pw:
        return None
    if not server:
        dominio = utente.rsplit("@", 1)[-1].lower()
        server = {"gmail.com": "imap.gmail.com", "googlemail.com": "imap.gmail.com",
                  "outlook.com": "outlook.office365.com", "hotmail.com": "outlook.office365.com",
                  "hotmail.it": "outlook.office365.com", "libero.it": "imapmail.libero.it",
                  "yahoo.com": "imap.mail.yahoo.com", "yahoo.it": "imap.mail.yahoo.com"}.get(dominio, "imap." + dominio)
    return utente, pw, server


MITTENTI = ("immobiliare.it", "idealista", "casa.it")


def _criteri(dal: str, tutta_la_cartella: bool) -> list[str]:
    """Ricerca IMAP: solo le email dei portali (così nella casella di tutti i giorni il bot non scarica
    nient'altro); in una cartella/etichetta dedicata si leggono tutte (anche gli avvisi inoltrati a mano)."""
    if tutta_la_cartella:
        return ["SINCE", dal]
    crit = [f'FROM "{m}"' for m in MITTENTI]
    while len(crit) > 1:
        crit = [f"(OR {crit[0]} {crit[1]})"] + crit[2:]
    return ["SINCE", dal, crit[0]]


def _cartelle(imap) -> list[str]:
    """Posta in arrivo + spam (gli avvisi a volte finiscono lì); su Gmail "Tutti i messaggi" al posto
    della posta in arrivo, così si leggono anche le email archiviate."""
    tutte = posta = spam = None
    try:
        typ, righe = imap.list()
    except imaplib.IMAP4.error:
        righe = []
    for r in righe or []:
        s = r.decode("utf-8", "ignore") if isinstance(r, bytes) else str(r)
        m = re.search(r'"([^"]+)"\s*$|\s(\S+)\s*$', s)
        nome = (m.group(1) or m.group(2)) if m else None
        if not nome:
            continue
        if "\\All" in s:
            tutte = nome
        elif "\\Junk" in s:
            spam = nome
    posta = tutte or "INBOX"
    return [c for c in (posta, spam) if c]


def _gia_lette(storage) -> set[str]:
    storage.conn.execute("CREATE TABLE IF NOT EXISTS email_lette (msgid TEXT PRIMARY KEY, data TEXT, annunci INTEGER)")
    return {r[0] for r in storage.conn.execute("SELECT msgid FROM email_lette")}


def _segna_letta(storage, msgid: str, n: int):
    storage.conn.execute("INSERT OR REPLACE INTO email_lette VALUES (?,?,?)",
                         (msgid, dt.date.today().isoformat(), n))


def leggi_casella(cfg: dict, storage) -> Esito:
    """Scarica le email degli ultimi giorni non ancora lette dal bot (le riconosce dal Message-ID,
    quindi aprirle a mano non cambia nulla) e ne ricava gli annunci. Non cancella né sposta email."""
    esito = Esito()
    cred = credenziali()
    if cred is None:
        esito.errore = "casella non impostata (mancano i segreti SCOUT_EMAIL_UTENTE e SCOUT_EMAIL_PASSWORD)"
        return esito
    utente, pw, server = cred
    giorni = int(get(cfg, "email_avvisi.giorni", 7))
    dal = (dt.date.today() - dt.timedelta(days=giorni)).strftime("%d-%b-%Y")
    comuni = tutti_i_comuni(cfg)
    gia = _gia_lette(storage)
    risolvi = segui_redirect if get(cfg, "email_avvisi.segui_link_contatore", True) else None
    try:
        imap = imaplib.IMAP4_SSL(server, timeout=60)
        imap.login(utente, pw)
    except (imaplib.IMAP4.error, OSError) as e:
        msg = str(e)
        if utente in msg:
            msg = msg.replace(utente, "<casella>")
        esito.errore = ("accesso alla casella rifiutato: controlla la password per le app"
                        if isinstance(e, imaplib.IMAP4.error) else f"server della posta non raggiungibile ({msg[:80]})")
        return esito
    try:
        scelta = os.environ.get("SCOUT_EMAIL_CARTELLA", "").strip() or get(cfg, "email_avvisi.cartella", "")
        for cartella in ([scelta] if scelta else _cartelle(imap)):
            typ, _ = imap.select(f'"{cartella}"', readonly=True)
            if typ != "OK":
                if scelta:
                    esito.errore = "cartella/etichetta degli avvisi non trovata nella casella"
                continue
            typ, dati = imap.search(None, *_criteri(dal, bool(scelta)))
            if typ != "OK" or not dati or not dati[0]:
                continue
            for num_msg in dati[0].split():
                typ, intest = imap.fetch(num_msg, "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID FROM)])")
                if typ != "OK" or not intest or not isinstance(intest[0], tuple):
                    continue
                h = email.message_from_bytes(intest[0][1])
                msgid = (h.get("Message-ID") or "").strip() or f"{cartella}:{num_msg.decode()}"
                if msgid in gia:
                    continue
                gia.add(msgid)
                typ, corpo = imap.fetch(num_msg, "(BODY.PEEK[])")
                if typ != "OK" or not corpo or not isinstance(corpo[0], tuple):
                    continue
                msg = email.message_from_bytes(corpo[0][1], policy=email.policy.default)
                esito.email_lette += 1
                try:
                    res = annunci_da_email(msg, comuni, risolvi)
                except Exception as e:  # noqa: BLE001 - un'email strana non deve fermare le altre
                    log.warning("avvisi email: un'email non si legge (%s)", type(e).__name__)
                    res = []
                _segna_letta(storage, msgid, len(res))
                if res:
                    esito.email_con_annunci += 1
                    esito.annunci += res
    finally:
        try:
            imap.logout()
        except (imaplib.IMAP4.error, OSError):
            pass
        storage.commit()
    return esito


def leggi_cartella(cartella: str | Path, cfg: dict) -> Esito:
    """Email salvate come file .eml (prove, o email scaricate a mano dal programma di posta)."""
    esito = Esito()
    comuni = tutti_i_comuni(cfg)
    for p in sorted(Path(cartella).glob("**/*.eml")):
        msg = email.message_from_bytes(p.read_bytes(), policy=email.policy.default)
        esito.email_lette += 1
        res = annunci_da_email(msg, comuni)
        if res:
            esito.email_con_annunci += 1
            esito.annunci += res
    return esito


# ---------------------------------------------------------------------------------------- archivio
def prepara(esito: Esito, cfg: dict, storage) -> dict[str, list[Listing]]:
    """Annunci pronti per l'archivio, divisi per portale. Uno stesso annuncio in più email conta una
    volta (vale l'email più recente). Per gli annunci già in archivio si tiene il comune già noto; quelli
    nuovi di comuni che il bot non segue si lasciano fuori (le zone e le medie sono solo dei comuni seguiti)."""
    unici: dict[str, Listing] = {}
    for l in esito.annunci:
        prima = unici.get(l.uid)
        if prima is None or (l.data_pubblicazione or "") >= (prima.data_pubblicazione or ""):
            unici[l.uid] = l
    noti = {}
    if unici:
        segni = ",".join("?" * len(unici))
        noti = {r[0]: (r[1], r[2]) for r in storage.conn.execute(
            f"SELECT uid, comune, first_seen FROM annunci WHERE uid IN ({segni})", list(unici))}
    predef = get(cfg, "email_avvisi.comune_se_manca", "") or None
    per_portale: dict[str, list[Listing]] = {}
    for uid, l in unici.items():
        if uid in noti:
            l.comune = noti[uid][0] or principale(cfg)
            l.flags = []          # la scheda completa c'è già: niente avviso di dati incompleti
            l.data_pubblicazione = None
            l.titolo = ""         # si tiene il titolo completo già in archivio
        elif not l.comune:
            if predef:
                l.comune = predef
            else:
                esito.fuori_zona += 1
                continue
        per_portale.setdefault(l.source, []).append(l)
    esito.per_portale = {k: len(v) for k, v in per_portale.items()}
    return per_portale


def riepilogo(esito: Esito, nuovi: int):
    """Riquadro "Avvisi email" nella pagina del giro su GitHub (se c'è)."""
    dest = os.environ.get("GITHUB_STEP_SUMMARY")
    if not dest:
        return
    righe = []
    if esito.errore:
        righe.append(f"⚠️ {esito.errore}")
    else:
        righe.append(f"Email nuove lette: {esito.email_lette} (con annunci: {esito.email_con_annunci})")
        nomi = {"immobiliare": "Immobiliare", "idealista": "Idealista", "casa": "Casa.it"}
        if esito.per_portale:
            righe.append("Annunci: " + ", ".join(f"{nomi.get(k, k)} {v}" for k, v in sorted(esito.per_portale.items()))
                         + f" (nuovi in archivio: {nuovi})")
        if esito.fuori_zona:
            righe.append(f"Lasciati fuori {esito.fuori_zona} annunci di comuni che il bot non segue")
    with open(dest, "a", encoding="utf-8") as f:
        f.write("### Avvisi email dei portali\n\n" + "\n".join(f"- {r}" for r in righe) + "\n\n")

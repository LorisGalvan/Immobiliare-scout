"""Avvisi email dei portali: annunci letti dalle email "nuovi annunci per la tua ricerca".

Le email di prova sono inventate (stessa forma delle newsletter: riquadri con link, contatori di clic,
versione solo testo); nessun dato personale."""
import email
import email.policy
from email.message import EmailMessage

from scout import email_avvisi as ea
from scout.models import Listing
from scout.storage import Storage

COMUNI = ["Verona", "San Giovanni Lupatoto", "Villafranca di Verona", "Castel d'Azzano"]

HTML_IMMOBILIARE = """<html><head><style>.x{color:red}</style></head><body>
<table><tr><td><h1>3 nuovi annunci per la tua ricerca</h1></td></tr>
<tr><td><table class="card"><tr><td>
  <a href="https://www.immobiliare.it/annunci/123456789/?utm_source=alert&amp;utm_medium=email"><img alt="foto" src="x.jpg"></a>
  <a href="https://www.immobiliare.it/annunci/123456789/?utm_source=alert">Trilocale via Mazzini 12, Centro storico, Verona</a>
  <p>€ 189.000</p><p>3 locali · 85 m² · 1 bagno</p>
</td></tr></table></td></tr>
<tr><td><table class="card"><tr><td>
  <a href="https://www.immobiliare.it/annunci/987654321/?utm_source=alert">Appartamento in vendita a Villafranca di Verona</a>
  <p>Prezzo ribassato: <s>€ 250.000</s> € 229.000</p><p>4 locali | 120 m²</p><p>Rata mutuo da € 1.020/mese</p>
</td></tr></table></td></tr>
<tr><td><table class="card"><tr><td>
  <a href="https://www.immobiliare.it/annunci/555555555/">Bilocale piazza Garibaldi, Zevio</a><p>€ 99.000 · 55 m²</p>
</td></tr></table></td></tr>
<tr><td><a href="https://www.immobiliare.it/utente/ricerche-salvate/">Gestisci le ricerche</a>
<a href="https://www.immobiliare.it/unsubscribe?t=abc">Disiscriviti</a></td></tr></table></body></html>"""

HTML_IDEALISTA = """<html><body><div>
<div class="ad"><a href="https://click.esempio-tracker.com/c?u=https%3A%2F%2Fwww.idealista.it%2Fimmobile%2F31234567%2F%3Fxts%3D1">
  Quadrilocale in via Garibaldi, San Giovanni Lupatoto</a><span>210.000 €</span><span>110 m²</span><span>3 bagni</span></div>
<div class="ad"><a href="https://click.esempio-tracker.com/c?u=https%253A%252F%252Fwww.idealista.it%252Fimmobile%252F31234999%252F">
  Attico, Borgo Trento, Verona</a><span>450.000 €</span><span>140 m²</span></div>
</div></body></html>"""

TESTO_CASA = """Nuovi immobili per la tua ricerca

Appartamento in vendita - Castel d'Azzano
€ 145.000 - 95 mq - 3 locali
https://www.casa.it/immobili/48123456/?utm_source=alert

Villa in vendita - Verona, Quinzano
€ 690.000 - 260 mq
https://www.casa.it/immobili/48123999/

Per non ricevere più queste email: https://www.casa.it/preferenze
"""


def _email(html=None, testo=None, data="Sat, 12 Dec 2026 07:10:00 +0100"):
    m = EmailMessage()
    m["From"] = "Portale <avvisi@example.com>"
    m["To"] = "casella@example.com"
    m["Subject"] = "Nuovi annunci"
    m["Date"] = data
    m["Message-ID"] = "<prova@example.com>"
    if testo:
        m.set_content(testo)
    if html:
        if testo:
            m.add_alternative(html, subtype="html")
        else:
            m.set_content(html, subtype="html")
    return email.message_from_bytes(m.as_bytes(), policy=email.policy.default)


def test_immobiliare_html():
    res = {l.source_id: l for l in ea.annunci_da_email(_email(HTML_IMMOBILIARE), COMUNI)}
    assert set(res) == {"123456789", "987654321", "555555555"}
    a = res["123456789"]
    assert a.uid == "immobiliare:123456789" and a.url == "https://www.immobiliare.it/annunci/123456789/"
    assert (a.prezzo, a.mq, a.locali, a.bagni) == (189000, 85, 3, 1)
    assert a.comune == "Verona" and a.indirizzo and "Mazzini" in a.indirizzo
    assert a.titolo.startswith("Trilocale") and a.data_pubblicazione == "2026-12-12"
    assert ea.FLAG in a.flags and a.lat is None
    b = res["987654321"]
    assert b.comune == "Villafranca di Verona"           # non "Verona"
    assert (b.prezzo, b.prezzo_ribassato_da, b.mq) == (229000, 250000, 120)   # la rata del mutuo non conta
    assert res["555555555"].comune is None               # Zevio: comune non seguito


def test_idealista_con_contatore_di_clic():
    res = {l.source_id: l for l in ea.annunci_da_html(HTML_IDEALISTA, COMUNI)}
    assert set(res) == {"31234567", "31234999"}
    q = res["31234567"]
    assert q.source == "idealista" and q.url == "https://www.idealista.it/immobile/31234567/"
    assert (q.prezzo, q.mq, q.bagni, q.comune) == (210000, 110, 3, "San Giovanni Lupatoto")
    assert res["31234999"].comune == "Verona" and res["31234999"].tipologia == "Attico"


def test_casa_solo_testo():
    res = {l.source_id: l for l in ea.annunci_da_email(_email(testo=TESTO_CASA), COMUNI)}
    assert set(res) == {"48123456", "48123999"}
    assert (res["48123456"].prezzo, res["48123456"].mq, res["48123456"].comune) == (145000, 95, "Castel d'Azzano")
    assert (res["48123999"].prezzo, res["48123999"].comune) == (690000, "Verona")


def test_contatore_opaco_si_chiede_solo_al_contatore():
    html = '<a href="https://t.esempio.com/abc123">Bilocale, Verona</a><span>€ 120.000</span><span>50 m²</span>'
    chiesti = []

    def risolvi(u):
        chiesti.append(u)
        return "https://www.idealista.it/immobile/44444444/?xts=1"
    res = ea.annunci_da_html(html, COMUNI, risolvi=risolvi)
    assert [l.uid for l in res] == ["idealista:44444444"] and chiesti == ["https://t.esempio.com/abc123"]
    # mai aprire le pagine dei portali
    assert ea.segui_redirect("https://www.immobiliare.it/qualcosa/") == "https://www.immobiliare.it/qualcosa/"


def test_inoltrata_come_allegato():
    interna = _email(HTML_IMMOBILIARE)
    m = EmailMessage()
    m["Subject"] = "Fwd"
    m.set_content("vedi sotto")
    m.add_attachment(interna)
    m = email.message_from_bytes(m.as_bytes(), policy=email.policy.default)
    assert len(ea.annunci_da_email(m, COMUNI)) == 3


def test_prepara_per_archivio(tmp_path):
    st = Storage(tmp_path / "s.sqlite")
    # già in archivio da Apify, con comune e titolo completi
    st.upsert([Listing(source="immobiliare", source_id="123456789", titolo="Trilocale completo", prezzo=195000,
                       mq=85, comune="Verona", descrizione="x" * 500, lat=45.4, lon=11.0)])
    esito = ea.Esito(annunci=ea.annunci_da_email(_email(HTML_IMMOBILIARE), COMUNI)
                     + ea.annunci_da_html(HTML_IDEALISTA, COMUNI))
    per = ea.prepara(esito, {"territorio": {"comune": "Verona"}}, st)
    assert esito.fuori_zona == 1                               # Zevio lasciato fuori
    assert esito.per_portale == {"immobiliare": 2, "idealista": 2}
    noto = next(l for l in per["immobiliare"] if l.source_id == "123456789")
    assert noto.flags == [] and noto.titolo == "" and noto.comune == "Verona"
    stats = st.upsert(per["immobiliare"])
    riga = st.conn.execute("SELECT titolo, prezzo, descrizione, lat FROM annunci WHERE uid='immobiliare:123456789'").fetchone()
    assert riga["titolo"] == "Trilocale completo" and riga["prezzo"] == 189000 and riga["lat"] == 45.4
    assert riga["descrizione"] == "x" * 500
    assert stats["ribassi"] and stats["nuovi"] == ["immobiliare:987654321"]


def test_doppione_tra_email_vale_la_piu_recente(tmp_path):
    st = Storage(tmp_path / "s.sqlite")
    vecchia = ea.annunci_da_email(_email(testo=TESTO_CASA, data="Thu, 10 Dec 2026 07:00:00 +0100"), COMUNI)
    nuova = ea.annunci_da_email(_email(testo=TESTO_CASA.replace("145.000", "139.000")), COMUNI)
    per = ea.prepara(ea.Esito(annunci=vecchia + nuova), {"territorio": {"comune": "Verona"}}, st)
    prezzi = {l.source_id: l.prezzo for l in per["casa"]}
    assert len(per["casa"]) == 2 and prezzi["48123456"] == 139000


def test_credenziali(monkeypatch):
    monkeypatch.delenv("SCOUT_EMAIL_UTENTE", raising=False)
    assert ea.credenziali() is None
    monkeypatch.setenv("SCOUT_EMAIL_UTENTE", "bot@gmail.com")
    monkeypatch.setenv("SCOUT_EMAIL_PASSWORD", "abcd efgh ijkl mnop")
    monkeypatch.delenv("SCOUT_EMAIL_SERVER", raising=False)
    assert ea.credenziali() == ("bot@gmail.com", "abcdefghijklmnop", "imap.gmail.com")


def test_senza_casella_si_salta(tmp_path, monkeypatch):
    monkeypatch.delenv("SCOUT_EMAIL_UTENTE", raising=False)
    esito = ea.leggi_casella({}, Storage(tmp_path / "s.sqlite"))
    assert esito.errore and not esito.annunci


def test_casella_finta(tmp_path, monkeypatch):
    """Lettura IMAP con un server finto: email già lette saltate, nessuna email modificata."""
    grezza = _email(HTML_IMMOBILIARE).as_bytes()
    cercati = []

    class Finto:
        def __init__(self, *a, **k):
            self.comandi = []

        def login(self, u, p):
            pass

        def list(self):
            return "OK", [b'(\\HasNoChildren) "/" "INBOX"', b'(\\All \\HasNoChildren) "/" "[Gmail]/Tutti i messaggi"',
                          b'(\\Junk \\HasNoChildren) "/" "[Gmail]/Spam"']

        def select(self, c, readonly=False):
            assert readonly
            self.cartella = c
            return "OK", [b"1"]

        def search(self, _, *crit):
            cercati.append(crit)
            return "OK", [b"1" if ("Tutti" in self.cartella or "Avvisi" in self.cartella) else b""]

        def fetch(self, n, cosa):
            assert "PEEK" in cosa
            if "HEADER" in cosa:
                return "OK", [(b"1", b"Message-ID: <prova@example.com>\r\n\r\n")]
            return "OK", [(b"1", grezza)]

        def logout(self):
            pass

    monkeypatch.setattr(ea.imaplib, "IMAP4_SSL", Finto)
    monkeypatch.setenv("SCOUT_EMAIL_UTENTE", "bot@gmail.com")
    monkeypatch.setenv("SCOUT_EMAIL_PASSWORD", "x")
    st = Storage(tmp_path / "s.sqlite")
    cfg = {"territorio": {"comune": "Verona"}, "hinterland": {"comuni": COMUNI[1:]},
           "email_avvisi": {"segui_link_contatore": False}}
    e1 = ea.leggi_casella(cfg, st)
    assert e1.email_lette == 1 and len(e1.annunci) == 3 and e1.errore is None
    e2 = ea.leggi_casella(cfg, st)
    assert e2.email_lette == 0 and not e2.annunci          # già letta: non si rilegge
    # casella di tutti i giorni: si cercano solo le email dei portali
    assert all('FROM "immobiliare.it"' in c[-1] and 'FROM "casa.it"' in c[-1] for c in cercati)
    cercati.clear()
    monkeypatch.setenv("SCOUT_EMAIL_CARTELLA", "Avvisi portali")
    e3 = ea.leggi_casella(cfg, Storage(tmp_path / "t.sqlite"))
    assert e3.errore is None and cercati and all(len(c) == 2 for c in cercati)   # etichetta dedicata: tutte

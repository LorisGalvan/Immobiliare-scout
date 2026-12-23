from scout import verifica_rimossi as vr
from scout.models import Listing
from scout.storage import Storage


class FintoClient:
    def __init__(self, online):
        self.online = online
        self.aperte = []

    def get(self, url):
        self.aperte.append(url)
        stato = 200 if url in self.online else 410

        class R:
            status_code = stato
        return R()


def _arch(tmp_path, n):
    st = Storage(tmp_path / "a.sqlite")
    st.upsert([Listing(source="subito", source_id=str(i), url=f"https://www.subito.it/x-{i}.htm", titolo="t",
                       prezzo=100000 + i, mq=80) for i in range(n)])
    return st


def test_pochi_spariti_si_controllano_tutti(tmp_path):
    st = _arch(tmp_path, 30)
    cli = FintoClient(online={"https://www.subito.it/x-1.htm"})    # 1 ancora online, 2 tolto davvero
    ver = lambda c: vr.da_tenere(c, lambda u: vr.stato_pagina(cli, u))[0]
    visti = {f"subito:{i}" for i in range(3, 30)}
    tolti = st.segna_rimossi("subito", visti, max_pct=40, verifica=ver)
    assert tolti == ["subito:0", "subito:2"] or sorted(tolti) == ["subito:0", "subito:2"]
    assert len(cli.aperte) == 3


def test_lettura_incompleta_non_toglie_nulla(tmp_path):
    st = _arch(tmp_path, 300)
    online = {f"https://www.subito.it/x-{i}.htm" for i in range(300)}   # tutti ancora online
    cli = FintoClient(online)
    ver = lambda c: vr.da_tenere(c, lambda u: vr.stato_pagina(cli, u))[0]
    visti = {f"subito:{i}" for i in range(80, 300)}        # 80 spariti dalla ricerca (27%)
    assert st.segna_rimossi("subito", visti, max_pct=40, verifica=ver) == []
    assert len(cli.aperte) == 15                           # solo un campione


def test_spariti_veri_in_massa(tmp_path):
    tenere, _ = vr.da_tenere({f"u{i}": f"x{i}" for i in range(100)}, lambda u: vr.SPARITO)
    assert tenere == set()


def test_ripristina(tmp_path):
    st = _arch(tmp_path, 5)
    st.segna_rimossi("subito", {"subito:4"}, giorno="2026-12-22")
    cli = FintoClient(online={"https://www.subito.it/x-0.htm", "https://www.subito.it/x-1.htm"})
    conta = vr.ripristina(st, cli, "subito", "2026-12-20")
    assert conta == {"online": 2, "sparito": 2, "incerti": 0}
    attivi = {r["uid"] for r in st.conn.execute("SELECT uid FROM annunci WHERE attivo=1")}
    assert attivi == {"subito:0", "subito:1", "subito:4"}


def test_oltre_soglia_con_verifica_si_aprono_le_pagine(tmp_path):
    st = _arch(tmp_path, 35)
    cli = FintoClient(online=set())                         # 24 spariti su 35 (69%), tutti tolti davvero
    ver = lambda c: vr.da_tenere(c, lambda u: vr.stato_pagina(cli, u))[0]
    visti = {f"subito:{i}" for i in range(24, 35)}
    assert len(st.segna_rimossi("subito", visti, max_pct=40, verifica=ver)) == 24


def test_oltre_soglia_senza_verifica_resta_la_soglia(tmp_path):
    st = _arch(tmp_path, 35)
    assert st.segna_rimossi("subito", {f"subito:{i}" for i in range(24, 35)}, max_pct=40) == []

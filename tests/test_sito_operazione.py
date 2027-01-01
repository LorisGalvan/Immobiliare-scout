"""Lancia i test dei conti della scheda "Calcolo operazione" del sito (TypeScript) con Node, se c'è."""
import shutil
import subprocess
from pathlib import Path

import pytest

TEST = Path(__file__).parent / "sito" / "operazione.test.ts"


def _node_con_typescript() -> str | None:
    node = shutil.which("node")
    if not node:
        return None
    v = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip().lstrip("v")
    try:
        major, minor = (int(x) for x in v.split(".")[:2])
    except ValueError:
        return None
    return node if (major, minor) >= (22, 6) else None   # --experimental-strip-types da Node 22.6


def test_conti_operazione():
    node = _node_con_typescript()
    if not node:
        pytest.skip("serve Node 22.6 o più recente")
    r = subprocess.run([node, "--experimental-strip-types", "--no-warnings", "--test", str(TEST)],
                       capture_output=True, text=True, cwd=TEST.parents[2])
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]


def test_conti_cambio_uso():
    node = _node_con_typescript()
    if not node:
        pytest.skip("serve Node 22.6 o più recente")
    test = TEST.parent / "conversione.test.ts"
    r = subprocess.run([node, "--experimental-strip-types", "--no-warnings", "--test", str(test)],
                       capture_output=True, text=True, cwd=TEST.parents[2])
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]


def test_default_cambio_uso_come_config():
    """I costi del cambio d'uso del sito sono quelli del bot (config.yaml -> commerciali)."""
    import yaml
    cfg = yaml.safe_load((TEST.parents[2] / "config.yaml").read_text(encoding="utf-8"))["commerciali"]
    src = (TEST.parents[2] / "web" / "src" / "lib" / "conversione.ts").read_text(encoding="utf-8")
    for k in ("oneri_mq", "pratiche", "adeguamenti", "mq_min_casa"):
        assert f"{k}: {cfg[k]}," in src, k


def test_default_lavori_come_config():
    """Il default €/mq dei lavori della scheda è lo stesso del bot (config.yaml -> frazionamento.costi)."""
    import yaml
    cfg = yaml.safe_load((TEST.parents[2] / "config.yaml").read_text(encoding="utf-8"))
    src = (TEST.parents[2] / "web" / "src" / "lib" / "operazione.ts").read_text(encoding="utf-8")
    c = cfg["frazionamento"]["costi"]
    assert f"lavori_mq: {c['lavori_mq']}," in src
    assert f"impianti_unita: {c['impianti_per_unita']}," in src
    assert f"pratiche_unita: {c['oneri_per_unita']}," in src


def test_vendute_segnate_a_mano():
    node = _node_con_typescript()
    if not node:
        pytest.skip("serve Node 22.6 o più recente")
    test = TEST.parent / "vendute.test.ts"
    r = subprocess.run([node, "--experimental-strip-types", "--no-warnings", "--test", str(test)],
                       capture_output=True, text=True, cwd=TEST.parents[2])
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]


def test_nascondi_scartati():
    node = _node_con_typescript()
    if not node:
        pytest.skip("serve Node 22.6 o più recente")
    test = TEST.parent / "scartati.test.ts"
    r = subprocess.run([node, "--experimental-strip-types", "--no-warnings", "--test", str(test)],
                       capture_output=True, text=True, cwd=TEST.parents[2])
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]

def test_menu_comuni_per_citta():
    node = _node_con_typescript()
    if not node:
        pytest.skip("serve Node 22.6 o più recente")
    test = TEST.parent / "comuni.test.ts"
    r = subprocess.run([node, "--experimental-strip-types", "--no-warnings", "--test", str(test)],
                       capture_output=True, text=True, cwd=TEST.parents[2])
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]


def test_trattabilita():
    node = _node_con_typescript()
    if not node:
        pytest.skip("serve Node 22.6 o più recente")
    for nome in ("trattabilita.test.ts", "affari.test.ts"):
        r = subprocess.run([node, "--experimental-strip-types", "--no-warnings", "--test", str(TEST.parent / nome)],
                           capture_output=True, text=True, cwd=TEST.parents[2])
        assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]

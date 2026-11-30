"""Lancia i test dei calcoli della chat del sito (TypeScript) con Node, se c'è."""
import shutil
import subprocess
from pathlib import Path

import pytest

TEST = Path(__file__).parent / "chat" / "calcoli.test.ts"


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


def test_calcoli_chat():
    node = _node_con_typescript()
    if not node:
        pytest.skip("serve Node 22.6 o più recente")
    r = subprocess.run([node, "--experimental-strip-types", "--no-warnings", "--test", str(TEST)],
                       capture_output=True, text=True, cwd=TEST.parents[2])
    assert r.returncode == 0, r.stdout[-4000:] + r.stderr[-2000:]


def test_strumenti_chat_entro_limite_campi_nullabili():
    """Claude rifiuta gli strumenti 'strict' con più di 16 campi nullabili in tutto (errore 400)."""
    src = (TEST.parents[2] / "supabase" / "functions" / "chiedi" / "index.ts").read_text(encoding="utf-8")
    n = src.count('"null"]') + src.count("anyOf")
    assert n <= 16, f"{n} campi nullabili negli strumenti della chat: il massimo è 16"

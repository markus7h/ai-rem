"""Tests für lastUsage() aus clients/opencode/ai-rem.ts: Grundlage der Idle-Compaction.

Der Test zieht die Funktion aus dem Plugin und führt sie mit node aus (TypeScript
per Type-Stripping, ab node 23; sonst übersprungen).
"""
import json
import os
import re
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _node_major():
    if not shutil.which("node"):
        return 0
    out = subprocess.run(["node", "--version"], capture_output=True, text=True).stdout
    return int(out.lstrip("v").split(".")[0])


pytestmark = pytest.mark.skipif(_node_major() < 23, reason="node >= 23 (Type-Stripping) fehlt")


def _usage(raw, tmp_path):
    ts = open(os.path.join(ROOT, "clients", "opencode", "ai-rem.ts"), encoding="utf-8").read()
    fn = re.search(r"function lastUsage\(.*?\n}\n", ts, re.S).group(0)
    f = tmp_path / "t.ts"
    f.write_text(fn + f"console.log(JSON.stringify(lastUsage({json.dumps(raw)})))\n")
    return json.loads(subprocess.run(["node", str(f)], capture_output=True, text=True, check=True).stdout)


TOK = {"input": 100, "output": 10, "cache": {"read": 1000, "write": 50}}


def test_v2_completed_assistant(tmp_path):
    raw = [{"type": "user", "text": "hi"},
           {"type": "assistant", "time": {"completed": 1}, "tokens": TOK,
            "model": {"id": "m", "providerID": "p"}},
           {"type": "compaction"}]
    assert _usage(raw, tmp_path) == {"used": 1160, "providerID": "p", "modelID": "m"}


def test_v1_completed_assistant(tmp_path):
    raw = [{"info": {"role": "assistant", "time": {"completed": 1}, "tokens": TOK,
                     "providerID": "p", "modelID": "m"}, "parts": []}]
    assert _usage(raw, tmp_path) == {"used": 1160, "providerID": "p", "modelID": "m"}


def test_running_turn_is_skipped(tmp_path):
    done = {"type": "assistant", "time": {"completed": 1}, "tokens": TOK, "model": {"id": "m", "providerID": "p"}}
    assert _usage([done, {"type": "user", "text": "weiter"}], tmp_path) is None  # neuer Prompt läuft
    assert _usage([{"type": "assistant", "time": {}, "tokens": TOK}], tmp_path) is None  # Antwort läuft noch

"""Extraktor: Denkblock-Schalter und Geheimnis-Regel im Prompt (#241).

Maskiert wird nicht per Muster, sondern per Anweisung ans Modell — die Richtung
aus #241, weil der Router im eigenen Haus läuft und kein Muster Passwörter aus
nur Buchstaben kennt. Geprüft wird deshalb zweierlei: die Regel steht in dem
Prompt, den der Extraktor baut, und Denkblöcke gehen auf `AI_REM_EXTRACT_THINKING=0`
weg (Claude `thinking`, opencode `reasoning`).

Dass der Dummy-Token im gesendeten Text stehen bleibt, ist damit dokumentiert:
Der Schutz ist die Promptregel, keine Maskierung.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from lib.extractor import _build_system_prompt, flatten_transcript  # noqa: E402

# kein echtes Geheimnis, nur ein Muster-Testwert
DUMMY = "ghp_" + "DUMMYWERT1234567890"


def _write(records):
    fd, name = tempfile.mkstemp(suffix=".jsonl", prefix="ai-rem-secret-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")
    return Path(name)


def _claude_doc():
    return _write([
        {"type": "user", "message": {"role": "user", "content": f"token ist {DUMMY}"}},
        {"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "thinking", "thinking": "DENKBLOCK"},
            {"type": "text", "text": "antwortet"},
        ]}},
    ])


def _opencode_doc():
    fd, name = tempfile.mkstemp(suffix=".json", prefix="ai-rem-secret-oc-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"format": "opencode", "messages": [
            {"info": {"role": "user"},
             "parts": [{"type": "text", "text": f"token ist {DUMMY}"}]},
            {"info": {"role": "assistant"},
             "parts": [{"type": "reasoning", "text": "DENKBLOCK"},
                       {"type": "text", "text": "antwortet"}]},
        ]}, f)
    return Path(name)


def test_geheimnis_regel_steht_im_prompt():
    prompt = _build_system_prompt([])
    assert "NIEMALS" in prompt
    for wort in ("Passw", "Tokens", "private Schluessel", "IBAN"):
        assert wort in prompt, wort


def test_denkblock_standard_maesst_mit():
    p = _claude_doc()
    try:
        out = flatten_transcript(p)
        assert "[thinking] DENKBLOCK" in out, out
        assert DUMMY in out  # bewusst unmaskiert, Schutz ist die Promptregel
    finally:
        p.unlink()


def test_denkblock_ai_rem_extract_thinking_0(monkeypatch):
    monkeypatch.setenv("AI_REM_EXTRACT_THINKING", "0")
    p = _claude_doc()
    try:
        out = flatten_transcript(p)
        assert "DENKBLOCK" not in out, out
        assert "antwortet" in out, out
    finally:
        p.unlink()


def test_reasoningblock_opencode_ai_rem_extract_thinking_0(monkeypatch):
    monkeypatch.setenv("AI_REM_EXTRACT_THINKING", "0")
    p = _opencode_doc()
    try:
        out = flatten_transcript(p)
        assert "DENKBLOCK" not in out, out
        assert "antwortet" in out, out
    finally:
        p.unlink()

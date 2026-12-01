"""Geheimnisse verlassen den Rechner nicht (#241): lib/redact.py und der Aufruf im Extraktor."""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from lib.extractor import flatten_transcript  # noqa: E402
from lib.redact import MASK, find, redact  # noqa: E402

# Erfundene Werte, bewusst zusammengesetzt, damit kein Secret-Scanner am Repo anschlaegt.
GH = "ghp_" + "a1B2c3D4e5" * 4
JWT = "eyJ" + "hbGciOiJIUzI1NiJ9" + "." + "eyJzdWIiOiIxMjM0NTY3ODkwIn0" + "." + "abcDEF123456_-xyz"
IBAN = "DE89 3704 0044 0532 0130 00"  # Beispiel-IBAN aus der Norm, Pruefsumme gueltig
PEM = "-----BEGIN " + "PRIVATE KEY-----\nMIIEvQIBADANBg\n-----END " + "PRIVATE KEY-----"


def test_redact_patterns():
    cases = {
        f"mein Token ist {GH} ok": GH,
        f"Authorization: Bearer {'x9' * 12}": "x9" * 12,
        "password = 'Sommer2026!x'": "Sommer2026!x",
        'API_KEY="abc123def456"': "abc123def456",
        f"jwt {JWT}": JWT,
        f"Konto {IBAN} bitte": IBAN,
        f"Konto {IBAN.replace(' ', '')}.": IBAN.replace(" ", ""),
        PEM: "MIIEvQIBADANBg",
    }
    for text, secret in cases.items():
        out = redact(text)
        assert secret not in out and MASK in out, out
        assert find(text), text
    # Schluesselwort bleibt lesbar, nur der Wert faellt weg
    assert redact("password = 'Sommer2026!x'").startswith("password = '" + MASK)


def test_redact_keeps_prose():
    for text in ("Das Passwort: vergessen wir nicht.", "Der Token: bekommen wir morgen.",
                 "AB12 TEST CODE HERE", "Commit ce62906 behebt PR #241, Version v1.15.2.",
                 "DE89 3704 0044 0532 0130 01"):  # Pruefsumme falsch -> keine IBAN
        assert redact(text) == text, redact(text)
        assert find(text) == [], find(text)


def _write(records):
    fd, name = tempfile.mkstemp(suffix=".jsonl", prefix="ai-rem-redact-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")
    return Path(name)


RECORDS = [
    {"type": "user", "message": {"role": "user", "content": f"nimm {GH}"}},
    {"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "thinking", "thinking": f"GEDANKE mit {GH}"},
        {"type": "text", "text": "Erledigt."}]}},
]


def test_flatten_masks_secrets_and_keeps_thinking_by_default(monkeypatch):
    monkeypatch.delenv("AI_REM_EXTRACT_THINKING", raising=False)
    p = _write(RECORDS)
    try:
        out = flatten_transcript(p)
    finally:
        p.unlink()
    assert GH not in out and MASK in out, out
    assert "[thinking] GEDANKE" in out, out


def test_flatten_drops_thinking_when_switched_off(monkeypatch):
    monkeypatch.setenv("AI_REM_EXTRACT_THINKING", "0")
    p = _write(RECORDS)
    try:
        out = flatten_transcript(p)
    finally:
        p.unlink()
    assert "GEDANKE" not in out and GH not in out, out
    assert out.endswith("ASSISTANT: Erledigt."), out


def test_flatten_opencode_drops_reasoning_when_switched_off(monkeypatch):
    monkeypatch.setenv("AI_REM_EXTRACT_THINKING", "0")
    fd, name = tempfile.mkstemp(suffix=".json", prefix="ai-rem-redact-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"format": "opencode", "messages": [{"info": {"role": "assistant"}, "parts": [
            {"type": "reasoning", "text": "GEDANKE"}, {"type": "text", "text": f"token={GH}"}]}]}, f)
    p = Path(name)
    try:
        out = flatten_transcript(p)
    finally:
        p.unlink()
    assert "GEDANKE" not in out and GH not in out and MASK in out, out

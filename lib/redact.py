"""Geheimnisse in Freitext erkennen und maskieren.

Eine Mustertabelle fuer Client (Extraktor: bevor das Gespraech den Rechner Richtung
LLM verlaesst, #241) und Server (Eintraege beim Speichern pruefen, #217).
Nur stdlib, damit die Datei unveraendert an die Clients verteilt werden kann.
"""
import re

MASK = "[REDACTED]"

# (Name, Muster). Hat ein Muster eine Gruppe 1, bleibt sie stehen (Schluesselwort,
# "Bearer "), nur der Wert dahinter wird maskiert.
PATTERNS = [
    ("private_key", re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.S)),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}")),
    ("vendor_token", re.compile(
        r"\b(?:sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}"
        r"|glpat-[A-Za-z0-9_-]{20,}|xox[abprs]-[A-Za-z0-9-]{10,}|AKIA[0-9A-Z]{16})")),
    ("bearer", re.compile(r"(Bearer\s+)[A-Za-z0-9_\-.=+/]{16,}", re.I)),
    # shortcut: der Wert muss eine Ziffer enthalten, sonst wuerde Prosa wie
    # "Passwort: vergessen" maskiert; reine Buchstaben-Passwoerter rutschen durch.
    # Aufruesten (Entropie-Pruefung), wenn das in der Praxis vorkommt.
    ("assignment", re.compile(
        r"""((?:passwor[dt]|passwd|pwd|secret|token|api[_-]?key)\w*["']?\s*[=:]\s*["']?)"""
        r"""(?=[^\s"',;]*\d)[^\s"',;]{8,}""", re.I)),
    ("iban", re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b")),
]


def _iban_ok(candidate: str) -> bool:
    s = candidate.replace(" ", "")
    if not 15 <= len(s) <= 34:
        return False
    return int("".join(str(int(c, 36)) for c in s[4:] + s[:4])) % 97 == 1


def find(text: str) -> list:
    """Namen der Muster, die im Text treffen (fuer #217: Eintrag ablehnen)."""
    return [name for name, rx in PATTERNS
            if any(name != "iban" or _iban_ok(m.group(0)) for m in rx.finditer(text or ""))]


def redact(text: str) -> str:
    """Text mit maskierten Geheimnissen."""
    for name, rx in PATTERNS:
        def _sub(m, name=name):
            if name == "iban" and not _iban_ok(m.group(0)):
                return m.group(0)
            return (m.group(1) if m.lastindex else "") + MASK
        text = rx.sub(_sub, text)
    return text

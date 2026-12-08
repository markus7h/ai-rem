#!/usr/bin/env python3
"""Abschnitte aus CHANGELOG.md ziehen — für GitHub Release und Docker-Hub-Beschreibung.

Der Publish-Workflow ruft das zweimal auf:

    changelog.py section v0.8.21     → Notizen genau dieser Version (Release-Body)
    changelog.py latest 3            → die jüngsten 3 Versionen (Docker-Hub-Block)
    changelog.py verify v0.8.22 v0.8.21 [bis]
                                     → fehlt ein gemergter PR im Abschnitt? (rc=1)
    changelog.py release 1.15.2 [YYYY-MM-DD]
                                     → [Unreleased] wird zu 1.15.2: Überschrift,
                                       Compare-Links, VERSION in server.py und
                                       README-Anker in einem Rutsch (rc=1 bei Fehler)

Ohne passenden Abschnitt bleibt die Ausgabe leer und der Workflow fällt auf
`gh release --generate-notes` zurück — ein vergessener Eintrag darf das Release
nicht blockieren.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHANGELOG = ROOT / "CHANGELOG.md"

# "## [0.8.21] – 2026-08-15" (Gedankenstrich oder Bindestrich, Datum optional)
_HEADING = re.compile(r"^## \[(?P<version>[^\]]+)\](?:\s*[–-]\s*(?P<date>\S+))?\s*$")


def _sections(text: str) -> list[tuple[str, str, str]]:
    """(Version, Datum, Rumpf) je Abschnitt, in Dateireihenfolge."""
    out: list[tuple[str, str, str]] = []
    version = date = None
    body: list[str] = []
    for line in text.splitlines():
        m = _HEADING.match(line)
        if m:
            if version:
                out.append((version, date or "", "\n".join(body).strip()))
            version, date, body = m.group("version"), m.group("date"), []
            continue
        if version is not None:
            # Die Link-Definitionen am Dateiende gehören zu keinem Abschnitt.
            if re.match(r"^\[[^\]]+\]:\s*http", line):
                continue
            body.append(line)
    if version:
        out.append((version, date or "", "\n".join(body).strip()))
    return out


def section(version: str) -> str:
    wanted = version.lstrip("v")
    for v, _date, body in _sections(CHANGELOG.read_text(encoding="utf-8")):
        if v.lstrip("v") == wanted:
            return body
    return ""


def latest(count: int) -> str:
    out = []
    for v, date, body in _sections(CHANGELOG.read_text(encoding="utf-8")):
        if v.lower() == "unreleased" or not body:
            continue
        # Die Rubriken ("### Fixed") eine Ebene tiefer, damit die Version die
        # Überschrift bleibt und nicht gleichrangig neben ihren Rubriken steht.
        body = re.sub(r"^### ", "#### ", body, flags=re.M)
        out.append(f"### v{v.lstrip('v')}" + (f" — {date}" if date else "") + f"\n\n{body}")
        if len(out) >= count:
            break
    return "\n\n".join(out)


def _merged_prs(seit: str, bis: str = "HEAD") -> list[str]:
    """PR-Nummern der Commits zwischen zwei Refs — bei Squash-Merges steht die
    Nummer im Titel ('feat: … (#83)')."""
    import subprocess
    log = subprocess.run(["git", "log", "--format=%s", f"{seit}..{bis}"],
                         capture_output=True, text=True, cwd=ROOT).stdout
    out: list[str] = []
    for zeile in log.splitlines():
        if zeile.startswith("chore: Release "):
            continue  # der Release-Commit selbst ist kein Inhalt
        for nr in re.findall(r"\(#(\d+)\)", zeile):
            if nr not in out:
                out.append(nr)
    return out


def verify(version: str, seit: str, bis: str = "HEAD") -> list[str]:
    """PR-Nummern, die seit `seit` gemergt wurden, aber im Abschnitt fehlen.

    Das ist die eigentliche Garantie fuer 'jeder PR steht im Changelog': der
    Datei-geaenderte-Check im PR faengt nur, DASS jemand etwas geschrieben hat,
    nicht ob am Ende alles Gemergte drinsteht (Dependabot schreibt z.B. nie).
    """
    body = section(version) or ""
    genannt = set(re.findall(r"#(\d+)", body))
    return [nr for nr in _merged_prs(seit, bis) if nr not in genannt]


def release(neu: str, datum: str, root: Path = ROOT) -> None:
    """Setzt alle Stellen, die tests/test_changelog.py pro Release prüft — von Hand
    ging beim Release regelmäßig eine davon verloren (v1.15.1: Link-Definition).
    Schreibt erst, wenn jede Ersetzung getroffen hat; sonst ValueError."""
    neu = neu.lstrip("v")
    pfad = root / "CHANGELOG.md"
    text = pfad.read_text(encoding="utf-8")
    link = re.search(r"^\[Unreleased\]:\s*(\S+)/compare/v(\S+?)\.\.\.HEAD\s*$", text, re.M)
    if not link:
        raise ValueError("[Unreleased]-Link fehlt oder hat ein fremdes Format")
    repo, alt = link.group(1), link.group(2)
    if tuple(map(int, neu.split("."))) <= tuple(map(int, alt.split("."))):
        raise ValueError(f"{neu} ist nicht größer als {alt}")
    if f"## [{neu}]" in text:
        raise ValueError(f"Abschnitt {neu} gibt es schon")
    abschnitte = _sections(text)
    if not abschnitte or abschnitte[0][0] != "Unreleased" or not abschnitte[0][2]:
        raise ValueError("unter [Unreleased] steht nichts")

    text = text.replace("## [Unreleased]\n", f"## [Unreleased]\n\n## [{neu}] – {datum}\n", 1)
    text = text.replace(link.group(0), f"[Unreleased]: {repo}/compare/v{neu}...HEAD\n"
                        f"[{neu}]: {repo}/compare/v{alt}...v{neu}", 1)
    dateien = {pfad: text}

    server = root / "server.py"
    src, n = re.subn(r'^VERSION\s*=\s*["\'][^"\']+["\']', f'VERSION = "{neu}"',
                     server.read_text(encoding="utf-8"), count=1, flags=re.M)
    if not n:
        raise ValueError("VERSION-Zeile in server.py nicht gefunden")
    dateien[server] = src

    for name in ("README.md", "README.de.md"):
        readme = root / name
        inhalt = readme.read_text(encoding="utf-8")
        kopf, n = re.subn(rf"\bv{re.escape(alt)}\b", f"v{neu}", inhalt[:600])
        if f"releases/tag/v{neu}" not in kopf:
            raise ValueError(f"Versionsanker v{alt} im Kopf von {name} nicht gefunden")
        dateien[readme] = kopf + inhalt[600:]

    for datei, inhalt in dateien.items():
        datei.write_text(inhalt, encoding="utf-8")


def main() -> int:
    if len(sys.argv) < 2 or sys.argv[1] not in ("section", "latest", "verify", "release"):
        print(__doc__, file=sys.stderr)
        return 2
    if sys.argv[1] == "release":
        if len(sys.argv) < 3:
            print("release braucht eine Version", file=sys.stderr)
            return 2
        import datetime
        try:
            release(sys.argv[2], sys.argv[3] if len(sys.argv) > 3
                    else datetime.date.today().isoformat())
        except ValueError as e:
            print(f"release abgebrochen, nichts geschrieben: {e}", file=sys.stderr)
            return 1
        neu = sys.argv[2].lstrip("v")
        print(f"v{neu} gesetzt.")
        # Dieselbe Prüfung wie der changelog-entry-Job im Release-PR — hier statt erst in CI.
        letzter = re.search(r"compare/v(\S+?)\.\.\.v" + re.escape(neu),
                            CHANGELOG.read_text(encoding="utf-8")).group(1)
        fehlend = verify(neu, f"v{letzter}")
        if fehlend:
            print("Noch nicht im Abschnitt (der Release-PR wird rot): "
                  + ", ".join("#" + n for n in fehlend), file=sys.stderr)
            return 1
        return 0
    if not CHANGELOG.exists():
        return 0  # kein Changelog → leere Ausgabe, Workflow nutzt den Fallback
    if sys.argv[1] == "section":
        if len(sys.argv) < 3:
            print("section braucht eine Version", file=sys.stderr)
            return 2
        print(section(sys.argv[2]))
    elif sys.argv[1] == "verify":
        if len(sys.argv) < 4:
            print("verify braucht Version und Vergleichs-Ref", file=sys.stderr)
            return 2
        fehlend = verify(sys.argv[2], sys.argv[3],
                         sys.argv[4] if len(sys.argv) > 4 else "HEAD")
        if fehlend:
            print("Nicht im CHANGELOG-Abschnitt %s: %s"
                  % (sys.argv[2], ", ".join("#" + n for n in fehlend)), file=sys.stderr)
            return 1
        print(f"Alle gemergten PRs seit {sys.argv[3]} stehen in {sys.argv[2]}.")
    else:
        print(latest(int(sys.argv[2]) if len(sys.argv) > 2 else 3))
    return 0


def _demo() -> None:
    """Selbstcheck gegen das echte CHANGELOG.md — kein Framework nötig."""
    beispiel = """# Changelog

## [Unreleased]

### Added
- nothing released yet

## [0.9.0] – 2026-09-01

### Changed
- second line

## [0.8.21] – 2026-08-15

### Fixed
- something repaired

[0.9.0]: https://example.invalid/compare/v0.8.21...v0.9.0
"""
    global CHANGELOG
    echt, tmp = CHANGELOG, ROOT / "_changelog_demo.md"
    tmp.write_text(beispiel, encoding="utf-8")
    CHANGELOG = tmp
    try:
        assert "second line" in section("v0.9.0"), section("v0.9.0")
        assert "something repaired" in section("0.8.21")  # auch ohne v-Präfix
        assert section("v1.2.3") == "", "unbekannte Version muss leer bleiben"
        neu = latest(2)
        assert "Unreleased" not in neu, neu
        assert neu.startswith("### v0.9.0"), neu
        assert "v0.8.21" in neu and "example.invalid" not in neu, neu
        assert latest(1).count("\n### v") + latest(1).startswith("### v") == 1
        # Rubriken eine Ebene tiefer als die Version, sonst stehen sie gleichrangig
        assert "#### Changed" in neu and "\n### Changed" not in neu, neu
    finally:
        CHANGELOG = echt
        tmp.unlink()
    print("OK")


if __name__ == "__main__":
    if "--demo" in sys.argv:
        _demo()
    else:
        sys.exit(main())

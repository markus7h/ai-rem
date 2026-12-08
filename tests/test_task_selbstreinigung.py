"""Tests für die beiden Bremsen gegen wachsende Task-Karteileichen.

1. Cleanup schlägt Tasks, deren Beschreibung mit einem Erledigt-Marker beginnt, zur
   Archivierung vor (Review-Queue) — archiviert wird nur, was am Status erledigt ist.
2. Der Extraktor legt gar keine Tasks mehr an (Tasks nur on-demand), schließt aber
   bestehende — und macht aus einer bestehenden Entity keinen Task.
"""
import os
import sys
import tempfile
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

_TMPDIR = tempfile.mkdtemp(prefix="ai-rem-selbstreinigung-")
os.environ["LADYBUG_DB_PATH"] = os.path.join(_TMPDIR, "kg.db")
os.environ["EMBED_ENABLED"] = "0"
os.environ.setdefault("AI_REM_API_TOKEN", "test-token")

import server  # noqa: E402
from lib.extractor import upsert_entity  # noqa: E402


def _alt(name: str) -> None:
    """updated_at und done_at über die Retention-Frist zurückdatieren.

    done_at muss mit: die Karenzzeit hängt daran, updated_at ist nur der Fallback
    für Bestand, der vor der Einführung des Ankers geschlossen wurde."""
    alt = (datetime.now() - timedelta(days=server.CLEANUP_TASK_RETENTION_DAYS + 5)
           ).strftime("%Y-%m-%dT%H:%M:%S")
    server.db_exec("MATCH (e:Entity {id: $id}) SET e.updated_at = $ts",
                   {"id": server._id(name), "ts": alt})
    server._mark_extra(name, "done_at", alt)


def test_body_marker_wird_vorgeschlagen_nicht_archiviert():
    server.memory_add("BodyErledigt", "Task",
                      description="ERLEDIGT 2026-09-01: Release deployed und verifiziert.")
    server.memory_add("BodyOffen", "Task",
                      description="OFFEN: Retry für gescheiterte Dokumente fehlt noch.")
    _alt("BodyErledigt")
    _alt("BodyOffen")

    cands = server._cleanup_candidates()
    # Fließtext ist als Archivierungsgrund zu unzuverlässig — nur Vorschlag.
    assert "BodyErledigt" not in {a["name"] for a in cands["auto_archive"]}
    ziele = {a["target"] for a in cands["archive_review"]}
    assert "BodyErledigt" in ziele
    assert "BodyOffen" not in ziele


def test_vorschlag_kommt_nach_dismiss_nicht_wieder():
    server.memory_add("BodyDismissed", "Task",
                      description="ERLEDIGT 2026-09-02: nichts mehr zu tun.")
    assert "BodyDismissed" in {a["target"] for a in
                               server._cleanup_candidates()["archive_review"]}
    server._mark_extra("BodyDismissed", "done_marker_dismissed", server._now())
    assert "BodyDismissed" not in {a["target"] for a in
                                   server._cleanup_candidates()["archive_review"]}


def test_expliziter_status_verhindert_auto_archiv():
    server.memory_add("StatusOffenTrotzMarker", "Task",
                      description="ERLEDIGT bis auf Punkt 3.", extra={"status": "offen"})
    _alt("StatusOffenTrotzMarker")
    cands = server._cleanup_candidates()
    assert "StatusOffenTrotzMarker" not in {a["name"] for a in cands["auto_archive"]}
    # Der Widerspruch Status/Text ist trotzdem meldenswert.
    assert "StatusOffenTrotzMarker" in {a["target"] for a in cands["archive_review"]}


def test_nur_tasks_betroffen():
    server.memory_add("ErledigteEntscheidung", "Decision",
                      description="ERLEDIGT 2026-09-01: so entschieden.")
    _alt("ErledigteEntscheidung")
    namen = {a["name"] for a in server._cleanup_candidates()["auto_archive"]}
    assert "ErledigteEntscheidung" not in namen


class _KeinTreffer:
    """memory_search liefert nichts → der Extraktor würde anlegen, wenn er dürfte."""

    def __init__(self):
        self.adds = []

    def call(self, tool, args):
        if tool == "memory_search":
            return ""
        self.adds.append(args)
        return f"Angelegt: [{args['type']}] {args['name']}"


def test_extractor_legt_keinen_task_an():
    c = _KeinTreffer()
    for name in ("PR #262", "Reisekostenabrechnung erstellen",
                 "Silbersee #463: Beziehungsschluessel auf int64"):
        out = upsert_entity(c, {"type": "Task", "name": name, "description": "offene Arbeit"})
        assert out.startswith("[skip]") and "on-demand" in out, name
    assert c.adds == []


def test_extractor_andere_typen_bleiben_erlaubt():
    c = _KeinTreffer()
    upsert_entity(c, {"type": "Decision", "name": "PR #262", "description": "Squash-Merge"})
    assert [a["type"] for a in c.adds] == ["Decision"], c.adds



class _PrefTreffer(_KeinTreffer):
    """memory_search findet eine bestehende Preference gleichen Namens."""

    def call(self, tool, args):
        if tool == "memory_search":
            return "[Preference] **Regeln: Git & GitHub**: nie direkt auf main"
        return super().call(tool, args)


def test_extractor_legt_keine_preference_an_und_ueberschreibt_keine():
    c = _KeinTreffer()
    out = upsert_entity(c, {"type": "Preference", "name": "Regel: immer X", "description": "…"})
    assert out.startswith("[skip]") and "Freigabe" in out
    c = _PrefTreffer()
    # Auch unter anderem Typ darf die bestehende Regel nicht ueberschrieben werden.
    out = upsert_entity(c, {"type": "Topic", "name": "Regeln: Git & GitHub", "description": "…"})
    assert out.startswith("[skip]") and "Freigabe" in out
    assert c.adds == []

if __name__ == "__main__":
    for fn in list(globals().values()):
        if callable(fn) and getattr(fn, "__name__", "").startswith("test_"):
            fn(); print("ok:", fn.__name__)

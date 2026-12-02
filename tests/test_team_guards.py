"""Teambetrieb: weitere Admins (#214), gesperrte Kontexte (#215) und Typen (#216),
erkennbare Secrets (#217) — bei memory_add, Kontextwechsel und Import.

Laeuft im SUBPROZESS: die Schalter werden beim Import von server.py gelesen.
"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _scenario() -> None:
    tmp = tempfile.mkdtemp(prefix="ai-rem-team-")
    os.environ.update(
        LADYBUG_DB_PATH=os.path.join(tmp, "kg.db"), BACKUP_DIR=os.path.join(tmp, "backups"),
        EMBED_ENABLED="0", AI_REM_API_TOKEN="t", AI_REM_ADMIN_USER="chef",
        AI_REM_ADMIN_USERS="anna, Chef", AI_REM_DENY_CONTEXTS="private",
        AI_REM_DENY_TYPES="Person", AI_REM_DENY_SECRETS="1")
    sys.path.insert(0, ROOT)
    import server

    def as_user(u, fn, *a, **kw):
        tok = server._REQUEST_USER.set(u)
        try:
            return fn(*a, **kw)
        finally:
            server._REQUEST_USER.reset(tok)

    assert server.AI_REM_ADMIN_USERS == {"chef", "anna"}
    assert as_user("anna", server._is_admin) and as_user("chef", server._is_admin)
    assert not as_user("bob", server._is_admin)

    add = server.memory_add
    assert add("Privat", "Topic", description="x", context="private").startswith("⚠ Nicht gespeichert")
    assert add("Kollege", "Person", description="x").startswith("⚠ Nicht gespeichert")
    assert add("Leak", "Topic", description="curl -H 'Authorization: Bearer abc123def456'").startswith("⚠")
    # Prosa ohne Ziffer im Wert bleibt erlaubt.
    assert not add("Prosa", "Topic", description="Token verification über ai-rem").startswith("⚠")
    assert not add("Firma", "Topic", description="ok", context="work").startswith("⚠")
    assert server.memory_preference_update("Firma", context="private").startswith("⚠ Nicht geändert")

    res = server._apply_import({"entities": [
        {"name": "Imp ok", "type": "Topic", "description": "a"},
        {"name": "Imp privat", "type": "Topic", "description": "b", "context": "private"},
        {"name": "Imp Person", "type": "Person", "description": "c"},
    ], "relations": []}, "merge")
    names = {r[0] for r in server._rows(server.db_exec("MATCH (e:Entity) RETURN e.name"))}
    assert "Imp ok" in names and not names & {"Imp privat", "Imp Person", "Privat", "Kollege", "Leak"}, names
    assert res.get("entities_skipped", 0) >= 2, res
    print("OK")


def test_team_guards():
    r = subprocess.run([sys.executable, __file__], capture_output=True, text=True)
    assert r.returncode == 0, f"Szenario fehlgeschlagen:\nSTDOUT:\n{r.stdout}\nSTDERR:\n{r.stderr}"
    assert "OK" in r.stdout


if __name__ == "__main__":
    _scenario()

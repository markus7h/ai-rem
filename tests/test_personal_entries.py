"""personal=True: Eintrag nur für den Anlegenden sichtbar, unabhängig vom context
(Stundenabrechnung im work-Kontext). Geteiltes darf nur der Admin persönlich machen.

Laeuft im SUBPROZESS mit eigener Temp-DB.
"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _scenario() -> None:
    t = tempfile.mkdtemp(prefix="ai-rem-personal-")
    os.environ.update(LADYBUG_DB_PATH=os.path.join(t, "kg.db"), BACKUP_DIR=os.path.join(t, "b"),
                      EMBED_ENABLED="0", AI_REM_API_TOKEN="t", AI_REM_ADMIN_USER="chef")
    sys.path.insert(0, ROOT)
    import server

    def as_user(u, fn, *a, **kw):
        tok = server._REQUEST_USER.set(u)
        try:
            return fn(*a, **kw)
        finally:
            server._REQUEST_USER.reset(tok)

    def owner(name):
        return server._rows(server.db_exec(
            "MATCH (e:Entity {id: $id}) RETURN e.owner", {"id": server._id(name)}))[0][0] or ""

    def sees(u, name):
        return name in as_user(u, server.memory_search, name)

    as_user("anna", server.memory_add, "Stunden Dezember", "Topic",
            description="Abrechnung Kunde X", context="work", personal=True)
    as_user("anna", server.memory_add, "Teamwissen", "Topic", description="geteilt", context="work")
    assert owner("Stunden Dezember") == "anna" and owner("Teamwissen") == ""
    assert sees("anna", "Stunden Dezember") and not sees("bob", "Stunden Dezember")
    assert sees("bob", "Teamwissen")

    # Update ohne personal lässt die Sichtbarkeit stehen.
    as_user("anna", server.memory_add, "Stunden Dezember", "Topic", description="neu")
    assert owner("Stunden Dezember") == "anna"
    # Geteiltes kann ein Nutzer nicht persönlich machen, der Admin schon.
    r = as_user("bob", server.memory_add, "Teamwissen", "Topic", personal=True)
    assert r.startswith("⚠") and owner("Teamwissen") == ""
    as_user("chef", server.memory_add, "Teamwissen", "Topic", personal=True)
    assert owner("Teamwissen") == "chef"
    # Eigener Eintrag wieder teilen.
    as_user("anna", server.memory_add, "Stunden Dezember", "Topic", personal=False)
    assert owner("Stunden Dezember") == "" and sees("bob", "Stunden Dezember")
    # Task bleibt persönlich, auch mit personal=False.
    as_user("anna", server.memory_add, "Anna Task", "Task", description="x")
    as_user("anna", server.memory_add, "Anna Task", "Task", personal=False)
    assert owner("Anna Task") == "anna"
    print("OK")


def test_personal_entries():
    r = subprocess.run([sys.executable, __file__], capture_output=True, text=True)
    assert r.returncode == 0, f"Szenario fehlgeschlagen:\nSTDOUT:\n{r.stdout}\nSTDERR:\n{r.stderr}"
    assert "OK" in r.stdout


if __name__ == "__main__":
    _scenario()

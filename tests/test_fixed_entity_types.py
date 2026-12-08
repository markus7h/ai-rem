"""Feste Typliste: memory_add lehnt unbekannte Typen ab (Issue/PR/Repository
kamen sonst frei aus dem Extraktor); Task/Preference sind im Graph versteckt.

Laeuft im SUBPROZESS mit Temp-DB.
"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _scenario() -> None:
    tmp = tempfile.mkdtemp(prefix="ai-rem-types-")
    os.environ.update(
        LADYBUG_DB_PATH=os.path.join(tmp, "kg.db"), BACKUP_DIR=os.path.join(tmp, "backups"),
        EMBED_ENABLED="0", AI_REM_API_TOKEN="t")
    sys.path.insert(0, ROOT)
    import server

    add = server.memory_add
    for bad in ("Issue", "PR", "Repository", ""):
        assert add("#42", bad, description="x").startswith(f"⚠ Typ '{bad}' gibt es nicht"), bad
    # Groß/Klein wird auf den kanonischen Typ normalisiert.
    assert not add("Fabric Mirroring", "topic", description="x").startswith("⚠")
    rows = server._rows(server.db_exec("MATCH (e:Entity) RETURN e.name, e.type"))
    assert rows == [["Fabric Mirroring", "Topic"]] or rows == [("Fabric Mirroring", "Topic")], rows

    assert '["Task", "Preference"]' in server._GRAPH_HTML
    assert "__HIDDEN_TYPES__" not in server._GRAPH_HTML
    print("OK")


def test_fixed_entity_types():
    r = subprocess.run([sys.executable, __file__], capture_output=True, text=True)
    assert r.returncode == 0, f"Szenario fehlgeschlagen:\nSTDOUT:\n{r.stdout}\nSTDERR:\n{r.stderr}"
    assert "OK" in r.stdout


if __name__ == "__main__":
    _scenario()

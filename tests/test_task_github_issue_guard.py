"""memory_add legt keinen neuen Task an, der nur ein GitHub-Issue spiegelt.

Läuft im Subprozess mit eigener Temp-DB (wie test_invariants), damit der geteilte
server-Modulcache anderer Tests unberührt bleibt.
"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _scenario() -> None:
    tmp = tempfile.mkdtemp(prefix="ai-rem-ghtask-")
    os.environ["LADYBUG_DB_PATH"] = os.path.join(tmp, "kg.db")
    os.environ["BACKUP_DIR"] = os.path.join(tmp, "backups")
    os.environ["EMBED_ENABLED"] = "0"
    os.environ.setdefault("AI_REM_API_TOKEN", "test-token")
    sys.path.insert(0, ROOT)

    import server

    url = "https://github.com/org/repo/issues/1136"
    # Issue-URL in extra oder description -> nicht angelegt.
    res = server.memory_add("Spiegel A", "Task", description="x", extra={"url": url})
    assert res.startswith("⚠") and "GitHub-Issue" in res, res
    res = server.memory_add("Spiegel B", "Task", description=f"siehe {url}")
    assert res.startswith("⚠"), res
    assert not server._rows(server.db_exec("MATCH (e:Entity) WHERE e.type = 'Task' RETURN e.id"))

    # Task ohne Issue-URL, und Issue-URL an anderen Typen: weiter erlaubt.
    assert not server.memory_add("Eigener Task", "Task", description="Brief schreiben").startswith("⚠")
    assert not server.memory_add("Entscheidung", "Decision", description=url).startswith("⚠")
    # Bestehender Task bleibt änderbar, auch mit Issue-Bezug (z. B. Abschluss).
    res = server.memory_add("Eigener Task", "Task", extra={"status": "erledigt", "url": url})
    assert not res.startswith("⚠"), res


def test_task_github_issue_guard():
    r = subprocess.run([sys.executable, __file__], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr


if __name__ == "__main__":
    _scenario()

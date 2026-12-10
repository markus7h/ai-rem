"""browse/graph fuer alle Nutzer: /api/graph filtert fremde persoenliche Eintraege.

Geteiltes Wissen sieht jeder, Task/Preference/personal-Eintraege anderer nicht.
Laeuft im SUBPROZESS mit eigener Temp-DB (wie test_multi_user)."""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _scenario() -> None:
    tmp = tempfile.mkdtemp(prefix="ai-rem-visgraph-")
    os.environ["LADYBUG_DB_PATH"] = os.path.join(tmp, "kg.db")
    os.environ["BACKUP_DIR"] = os.path.join(tmp, "backups")
    os.environ["EMBED_ENABLED"] = "0"
    os.environ["AI_REM_API_TOKEN"] = "admin-token"
    os.environ["AI_REM_ADMIN_USER"] = "markus"
    sys.path.insert(0, ROOT)

    import server
    from starlette.testclient import TestClient

    app = server.AuthMiddleware(server.mcp.http_app())
    xff = {"X-Forwarded-For": "10.0.0.9"}
    admin = TestClient(app, base_url="https://testserver",
                       headers={**xff, "Authorization": "Bearer admin-token"})
    anon = TestClient(app, base_url="https://testserver", headers=xff)

    # anna koppeln und mit eigenem Token schreiben
    s = anon.post("/api/pair/start", json={"device": "annas-laptop"}).json()
    admin.post("/api/pair/approve", json={"code": s["code"], "approve": True,
                                          "user": "anna", "create_user": True})
    tok = server._issue_token("anna", "anna-cli")
    anna = TestClient(app, base_url="https://testserver",
                      headers={**xff, "Authorization": f"Bearer {tok}"})

    # Daten: geteiltes Wissen (Admin per Request, damit owner leer bleibt),
    # annas Task, persoenlicher Topic von anna
    admin.post("/api/tool", json={"name": "memory_add",
                                  "arguments": {"name": "Geteilte Architektur",
                                                "type": "Decision",
                                                "description": "Team-Wissen"}})
    anna.post("/api/tool", json={"name": "memory_add",
                                 "arguments": {"name": "Annas Task", "type": "Task",
                                               "description": "Geheim"}})
    anna.post("/api/tool", json={"name": "memory_add",
                                 "arguments": {"name": "Annas private Notiz", "type": "Topic",
                                               "personal": True, "description": "privat"}})

    names = lambda r: sorted(e["name"] for e in r.json()["entities"])
    # anna sieht geteiltes Wissen und ihre eigenen Eintraege
    assert names(anna.get("/api/graph")) == ["Annas Task", "Annas private Notiz",
                                             "Geteilte Architektur"]
    # /browse und /graph sind fuer jeden eingeloggten Nutzer offen (vorher Admin-only)
    assert anna.get("/browse").status_code == 200
    assert anna.get("/graph").status_code == 200

    # Admin sieht alles, anonym kein Zugriff
    assert "Geteilte Architektur" in names(admin.get("/api/graph"))
    assert anon.get("/api/graph").status_code == 401

    # /client-config sagt dem Frontend, ob es Admin ist (OKF-Link in /browse)
    assert admin.get("/api/client-config").json()["admin"] is True
    assert anna.get("/api/client-config").json()["admin"] is False

    # Voll-Export bleibt Admin-only
    assert anna.get("/export").status_code == 403
    print("OK")


def test_visible_graph():
    r = subprocess.run([sys.executable, __file__], capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, f"Szenario fehlgeschlagen:\nSTDOUT:\n{r.stdout}\nSTDERR:\n{r.stderr}"
    assert "OK" in r.stdout


if __name__ == "__main__":
    _scenario()

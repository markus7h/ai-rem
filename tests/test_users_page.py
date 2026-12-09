"""Nutzer-Seite /users: Token-Liste, Widerruf, Admin-Schutz.

Laeuft im SUBPROZESS mit eigener Temp-DB (wie test_multi_user)."""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _scenario() -> None:
    tmp = tempfile.mkdtemp(prefix="ai-rem-users-")
    os.environ["LADYBUG_DB_PATH"] = os.path.join(tmp, "kg.db")
    os.environ["BACKUP_DIR"] = os.path.join(tmp, "backups")
    os.environ["EMBED_ENABLED"] = "0"
    os.environ["AI_REM_API_TOKEN"] = "admin-token"
    os.environ["AI_REM_ADMIN_USER"] = "markus"
    sys.path.insert(0, ROOT)

    import server
    from starlette.testclient import TestClient

    app = server.AuthMiddleware(server.mcp.http_app())
    xff = {"X-Forwarded-For": "10.0.0.9"}  # kein Loopback-Bypass
    admin = TestClient(app, base_url="https://testserver",
                       headers={**xff, "Authorization": "Bearer admin-token"})
    anon = TestClient(app, base_url="https://testserver", headers=xff)

    # Gekoppeltes Geraet anlegen (Token im Klartext nur einmal)
    tok = server._issue_token("anna", "annas-laptop")
    rows = admin.get("/api/users").json()
    anna = [r for r in rows if r["user"] == "anna"]
    assert len(anna) == 1 and anna[0]["device"] == "annas-laptop", anna
    assert anna[0]["token_id"] and len(anna[0]["token_id"]) == 12, anna
    admin_row = [r for r in rows if r["user"] == "markus" and r["admin"]]
    assert len(admin_row) == 1, rows  # Admin aus dem Env, separat ausgewiesen

    # Seite selbst: HTML fuer Admin; anonym 401, Nicht-Admin 403 (wie /logs)
    assert "Nutzer" in admin.get("/users").text
    assert anon.get("/users").status_code == 401
    assert admin.get("/api/users").status_code == 200
    r = TestClient(app, base_url="https://testserver",
                   headers={**xff, "Authorization": f"Bearer {tok}"})
    assert r.get("/users").status_code == 403 and r.get("/api/users").status_code == 403

    # Widerruf per token_id: Geraet fliegt, der Nutzer-Tokens-Rest bleibt
    r = admin.post("/api/users/revoke", json={"token_id": anna[0]["token_id"]}).json()
    assert "widerrufen" in r["result"], r
    assert admin.get("/api/users").json() == [x for x in rows if x["user"] != "anna"]
    assert server._user_for_token(tok) == ""  # Token ist tot

    # Widerruf per user: alle Tokens des Nutzers
    server._issue_token("ben", "desktop")
    server._issue_token("ben", "laptop")
    r = admin.post("/api/users/revoke", json={"user": "ben"}).json()
    assert r["result"] == "2 Token widerrufen.", r
    assert not [x for x in admin.get("/api/users").json() if x["user"] == "ben"]

    # Widerruf ohne gueltige Anmeldung wird nicht ausgefuehrt (401)
    assert anon.post("/api/users/revoke", json={"user": "markus"}).status_code == 401
    assert admin.get("/api/users").json()  # Admin-Tokens noch da
    print("OK")


def test_users_page():
    r = subprocess.run([sys.executable, __file__], capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, f"Szenario fehlgeschlagen:\nSTDOUT:\n{r.stdout}\nSTDERR:\n{r.stderr}"
    assert "OK" in r.stdout


if __name__ == "__main__":
    _scenario()

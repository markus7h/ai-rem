"""Mehrbenutzer: Task + Preference gehören ihrem owner, Wissen bleibt geteilt.
Ein zweiter Nutzer kommt per Kopplung (Admin gibt für "anna" frei) und sieht nur
seine eigenen Tasks/Preferences. Läuft im SUBPROZESS mit eigener Temp-DB."""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _scenario() -> None:
    tmp = tempfile.mkdtemp(prefix="ai-rem-mu-")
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

    # UI-Login-Cookie: Lax, sonst fehlt es bei Links von fremden Seiten (ständig /login)
    r = TestClient(app, base_url="https://testserver", headers=xff).post(
        "/login", data={"token": "admin-token"}, follow_redirects=False)
    assert r.status_code == 302 and "samesite=lax" in r.headers["set-cookie"].lower(), r.headers

    # Geraet gemerkt: der erfolgreiche Login setzt den Marker, damit die Login-Seite
    # beim naechsten Mal den Nutzernamen nennt (kein "Falscher Token." ins Leere).
    devs = [v for v in r.headers.get_list("set-cookie") if v.startswith(f"{server._KNOWN_DEVICE_COOKIE}=")]
    assert len(devs) == 1 and f"Max-Age={server._KNOWN_DEVICE_TTL}" in devs[0], r.headers
    assert "httponly" not in devs[0].lower(), "Marker muss im Browser lesbar sein"
    who, _, _ = devs[0].partition("=")[2].partition(";")
    r = TestClient(app, base_url="https://testserver", headers=xff,
                   cookies={server._KNOWN_DEVICE_COOKIE: who}).post(
        "/login", data={"token": "vertippt"}, follow_redirects=False)
    assert r.status_code == 401 and who in r.text, "Marker nennt den passenden Nutzer"

    # anna koppeln: nur der Admin darf für einen anderen Nutzer freigeben
    s = anon.post("/api/pair/start", json={"device": "annas-laptop"}).json()
    # Unbekannter Name: erst Rückfrage (409), angelegt wird erst mit create_user
    r = admin.post("/api/pair/approve", json={"code": s["code"], "approve": True, "user": "anna"})
    assert r.status_code == 409 and r.json()["new_user"] == "anna", r.text
    assert admin.post("/api/pair/approve", json={"code": s["code"], "approve": True, "user": "anna",
                                                 "create_user": True}).status_code == 200
    anna_tok = anon.post("/api/pair/poll", json={"pair_id": s["pair_id"]}).json()["ai_rem_token"]
    assert server._user_for_token(anna_tok) == "anna"
    anna = TestClient(app, base_url="https://testserver",
                      headers={**xff, "Authorization": f"Bearer {anna_tok}"})
    s2 = anon.post("/api/pair/start", json={"device": "annas-desktop"}).json()
    assert admin.post("/api/pair/approve",
                      json={"code": s2["code"], "approve": True, "user": "anna"}).status_code == 200

    def tool(c, _tool, **args):
        r = c.post("/api/tool", json={"name": _tool, "arguments": args})
        assert r.status_code == 200, r.text
        return r.json()["result"]

    tool(admin, "memory_add", name="Gemeinsames Projekt", type="Project", description="geteilt")
    tool(admin, "memory_add", name="Markus Steuer", type="Task", description="Steuererklärung")
    # Bereiche entstehen nur ueber die Web-Route — genau die prueft hier mit.
    assert admin.post("/api/preferences/create",
                      json={"name": "Markus Stil", "wish": "kurz antworten"}).status_code == 200
    tool(anna, "memory_add", name="Anna Einkauf", type="Task", description="Milch holen")
    tool(anna, "memory_relate", from_name="Anna Einkauf", relation="TEIL_VON",
         to_name="Gemeinsames Projekt")

    ctx_m = tool(admin, "memory_get_context")
    ctx_a = tool(anna, "memory_get_context")
    assert "Gemeinsames Projekt" in ctx_m and "Gemeinsames Projekt" in ctx_a
    assert "Markus Steuer" in ctx_m and "Markus Steuer" not in ctx_a
    assert "kurz antworten" in ctx_m and "kurz antworten" not in ctx_a
    assert "Anna Einkauf" not in ctx_m

    assert "Markus Steuer" not in tool(anna, "memory_search", query="Steuer")
    assert "Anna Einkauf" not in tool(admin, "memory_search", query="Milch")
    assert "Anna Einkauf" in tool(anna, "memory_search", query="Milch")
    assert "Anna Einkauf" not in tool(admin, "memory_get_relations", name="Gemeinsames Projekt")
    assert "Anna Einkauf" in tool(anna, "memory_get_relations", name="Gemeinsames Projekt")
    assert [t["name"] for t in anna.get("/api/tasks").json()] == ["Anna Einkauf"]
    assert [p["name"] for p in anna.get("/api/preferences").json()] == []

    # Fremde Einträge: weder überschreiben noch löschen noch verlinken
    assert "anderen Nutzer" in tool(anna, "memory_add", name="Markus Steuer", type="Task",
                                    description="gekapert")
    assert "anderen Nutzer" in tool(anna, "memory_delete", name="Markus Steuer")
    assert "anderen Nutzer" in tool(anna, "memory_relate", from_name="Markus Steuer",
                                    relation="TEIL_VON", to_name="Gemeinsames Projekt")
    assert "Steuererklärung" in tool(admin, "memory_search_full", query="Markus Steuer")

    # Admin-Bereiche
    assert anna.get("/export").status_code == 403
    assert anna.post("/api/backup/now").status_code == 403
    assert anna.post("/api/models/config", json={"extract": "x", "cleanup": "x", "embed": "x"}).status_code == 403
    assert "Nur für den Admin" in tool(anna, "memory_user_list")
    cfg_a = anna.get("/api/client-config").json()
    assert cfg_a["vault_token"] == ""
    # Die URL bekommt jeder Gekoppelte: ohne geteilten Token geht er mit seinem
    # eigenen Geraetetoken zum Vault (mykeyvault#23).
    assert cfg_a["vault_url"] and cfg_a["user"] == "anna"
    assert admin.get("/export").status_code == 200
    assert "anna" in tool(admin, "memory_user_list")

    # Cleanup faltet nie Einträge zweier Nutzer zusammen
    tool(anna, "memory_add", name="Steuer Markus", type="Task", description="annas eigene")
    merges = server._cleanup_candidates()["auto_merge"]
    assert not any({"Markus Steuer", "Steuer Markus"} == set(m) for m in merges), merges

    # Backup/Restore behält den owner
    dump = server._dump_graph()
    owners = {e["name"]: e["owner"] for e in dump["entities"]}
    assert owners["Anna Einkauf"] == "anna" and owners["Markus Steuer"] == "markus"
    assert owners["Gemeinsames Projekt"] == ""

    # Neukoppeln desselben Geräts ersetzt den alten Token; last_used ist gesetzt
    old = server._token_hash(anna_tok)
    assert server._load_users()[old]["last_used"] == server._now()[:10]
    s3 = anon.post("/api/pair/start", json={"device": "annas-laptop"}).json()
    admin.post("/api/pair/approve", json={"code": s3["code"], "approve": True, "user": "anna"})
    new_tok = anon.post("/api/pair/poll", json={"pair_id": s3["pair_id"]}).json()["ai_rem_token"]
    assert server._user_for_token(anna_tok) == "" and server._user_for_token(new_tok) == "anna"
    assert sum(e["user"] == "anna" for e in server._load_users().values()) == 2  # laptop + desktop

    # Revoke: Token und UI-Cookie sofort ungültig, Daten bleiben
    anna = TestClient(app, base_url="https://testserver",
                      headers={**xff, "Authorization": f"Bearer {new_tok}"})
    assert "Anna Einkauf" in tool(anna, "memory_search", query="Milch")
    tool(admin, "memory_token_revoke", user="anna")
    assert anna.post("/api/tool", json={"name": "memory_get_context", "arguments": {}}).status_code == 401
    assert "Anna Einkauf" in server.memory_search("Milch")
    print("OK")


def test_multi_user():
    r = subprocess.run([sys.executable, __file__], capture_output=True, text=True,
                       env={**os.environ, "EMBED_ENABLED": "0"})
    assert r.returncode == 0, f"Szenario fehlgeschlagen:\nSTDOUT:\n{r.stdout}\nSTDERR:\n{r.stderr}"
    assert "OK" in r.stdout


if __name__ == "__main__":
    _scenario()

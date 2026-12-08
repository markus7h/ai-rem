"""/api/client-config liefert Secrets nur mit Token; /setup-config liefert keine mehr.

Hintergrund: Clients sollen nur noch den ai-rem-Token speichern (OS-Keychain) und
LLM-Key/Vault-Token pro Lauf abholen. Dafuer muss der neue Endpoint hinter der Auth
liegen — und die oeffentliche /setup-config darf den llm_api_key nicht mehr
mitliefern, sonst waere der Keychain-Umbau wirkungslos.

Laeuft im SUBPROZESS mit eigener Temp-DB und eigenem Env (pytest-Modulcache teilt
server.py sonst zwischen Tests, und AI_REM_LLM_API_KEY muss VOR dem Import stehen).
"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

LLM_KEY = "cfg-test-key"  # pragma: allowlist secret
TOKEN = "ci-dummy-token"  # pragma: allowlist secret


def _scenario() -> None:
    tmp = tempfile.mkdtemp(prefix="ai-rem-client-config-")
    os.environ["LADYBUG_DB_PATH"] = os.path.join(tmp, "kg.db")
    os.environ["BACKUP_DIR"] = os.path.join(tmp, "backups")
    os.environ["EMBED_ENABLED"] = "0"
    os.environ["AI_REM_API_TOKEN"] = TOKEN
    os.environ["AI_REM_LLM_API_KEY"] = LLM_KEY
    os.environ.pop("AI_REM_PAIR_VAULT_TOKEN", None)
    sys.path.insert(0, ROOT)

    import server
    from starlette.testclient import TestClient

    # Fixture statt Datei auf Platte: auf einer Dev-Maschine liegt evtl. eine echte
    # setup-config.json neben server.py, deren Inhalt der Test nicht kennen darf.
    fixture = {
        "ollama_url": "http://router.test:11437",
        "_comment_llm_api_key": "Doku zum Key — kein Secret, darf public bleiben",  # pragma: allowlist secret
        "llm_api_key": "leak-me-not",  # pragma: allowlist secret
        "foo_token": "leak-me-neither",  # pragma: allowlist secret
        "mcp_register": {"mykeyvault": {"vault_url": "http://vault.test:8223"}},
    }
    server._load_setup_cfg = lambda: dict(fixture)

    # _public_setup_cfg direkt: nur Secret-Suffixe fliegen raus, _comment_* bleibt.
    original = dict(fixture)
    public = server._public_setup_cfg()
    assert set(public) == {"ollama_url", "_comment_llm_api_key", "mcp_register"}, public
    assert fixture == original, "Original-dict wurde mutiert"

    app = server.AuthMiddleware(server.mcp.http_app())
    # X-Forwarded-For entzieht den Loopback-Trust — sonst waere der TestClient
    # (127.0.0.1) tokenfrei und der 401-Fall gar nicht pruefbar.
    anon = TestClient(app, base_url="https://testserver", headers={"X-Forwarded-For": "10.0.0.9"})
    auth = TestClient(app, base_url="https://testserver",
                      headers={"X-Forwarded-For": "10.0.0.9", "Authorization": "Bearer " + TOKEN})

    assert anon.get("/api/client-config").status_code == 401, "client-config ohne Token abrufbar"
    assert anon.get("/api/client-config", headers={"Authorization": "Bearer falsch"}).status_code == 401

    r = auth.get("/api/client-config")
    assert r.status_code == 200, (r.status_code, r.text)
    body = r.json()
    assert set(body) >= {"version", "llm_url", "llm_api_key", "vault_url", "vault_token"}, body
    assert body["version"] == server.VERSION
    assert body["llm_api_key"] == LLM_KEY, body
    assert body["llm_url"] == server.AI_REM_OLLAMA_URL
    assert body["vault_url"] == "http://vault.test:8223"
    assert body["vault_token"] == "", "Vault-Token ohne AI_REM_PAIR_VAULT_TOKEN nicht leer"
    # Ohne git_accounts in der setup-config: Default-Kontextregeln fuer lib/origin.py.
    assert body["context_rules"] == server._DEFAULT_GIT_ACCOUNTS, body
    # Ohne models-Block: Defaults, Env hat Vorrang (hier nur AI_REM_LLM_API_KEY gesetzt).
    assert body["models"] == {"extract": "private-general", "cleanup": "private-general",
                              "embed": "embed"}, body
    fixture["models"] = {"extract": "ds4", "cleanup": "private-general", "embed": "embed"}
    assert auth.get("/api/client-config").json()["models"]["extract"] == "ds4"
    del fixture["models"]
    # Web-UI speichert ins Datenverzeichnis (setup-config ist im Container read-only)
    # und schlaegt den setup-config-Block; Cleanup/Embeddings lesen es ohne Neustart.
    want = {"extract": "a", "cleanup": "b", "embed": "c"}
    assert auth.post("/api/models/config", json={**want, "extract": " "}).status_code == 400
    # embed darf leer sein (eingebautes Modell ohne EMBED_URL) → Default "embed".
    assert auth.post("/api/models/config", json={**want, "embed": " "}).status_code == 200
    assert auth.get("/api/models/config").json()["embed"] == "embed"
    r = auth.post("/api/models/config", json=want)
    assert r.status_code == 200, (r.status_code, r.text)
    assert os.path.isfile(os.path.join(os.environ["BACKUP_DIR"], "models.config.json"))
    # Nicht-Admin darf die serverweite Modellwahl nicht ändern.
    is_admin = server._is_admin
    server._is_admin = lambda: False
    assert auth.post("/api/models/config", json={**want, "extract": "x"}).status_code == 403
    server._is_admin = is_admin
    fixture["models"] = {"extract": "ds4", "cleanup": "ds4", "embed": "ds4"}
    assert auth.get("/api/models/config").json() == want
    assert auth.get("/api/client-config").json()["models"] == want
    del fixture["models"]
    fixture["git_accounts"] = [{"owner": "acme", "emails": ["a@acme.example"], "context": "work"}]
    assert auth.get("/api/client-config").json()["context_rules"] == fixture["git_accounts"]
    del fixture["git_accounts"]

    # #234: LLM-Zugang fuer Clients einschraenkbar, eigener Client-Key moeglich.
    def llm():
        b = auth.get("/api/client-config").json()
        return b["llm_url"], b["llm_api_key"]
    server.AI_REM_CLIENT_LLM = "off"
    assert llm() == ("", ""), "off liefert trotzdem LLM-Zugang"
    server.AI_REM_CLIENT_LLM = "admin"
    assert llm() == (server.AI_REM_OLLAMA_URL, LLM_KEY), "admin bekommt keinen Key"
    is_admin = server._is_admin
    server._is_admin = lambda: False
    assert llm() == ("", ""), "Nicht-Admin bekommt Key trotz admin-Modus"
    server._is_admin = is_admin
    server.AI_REM_CLIENT_LLM = "all"
    server.AI_REM_CLIENT_LLM_API_KEY = "client-only-key"  # pragma: allowlist secret
    assert llm() == (server.AI_REM_OLLAMA_URL, "client-only-key"), "Client-Key nicht bevorzugt"
    server.AI_REM_CLIENT_LLM_API_KEY = ""

    # Oeffentliche /setup-config: erreichbar, aber ohne Secrets.
    r = anon.get("/setup-config")
    assert r.status_code == 200, r.status_code
    cfg = r.json()
    assert "llm_api_key" not in cfg, cfg
    assert "foo_token" not in cfg, cfg
    assert "_comment_llm_api_key" in cfg, cfg
    assert cfg["ollama_url"] == "http://router.test:11437"
    assert "leak-me" not in r.text

    # #236: Loopback ohne X-Forwarded-For ist Admin ohne Token — ausser mit
    # AI_REM_TRUST_LOOPBACK=false. /health bleibt in beiden Faellen public.
    local = TestClient(app, base_url="https://testserver", client=("127.0.0.1", 50000))
    assert local.get("/api/client-config").status_code == 200, "Loopback-Trust fehlt"
    server.AI_REM_TRUST_LOOPBACK = False
    assert local.get("/api/client-config").status_code == 401, "Loopback trotz false vertraut"
    assert local.get("/health").status_code == 200, "/health ohne Loopback-Trust gesperrt"
    server.AI_REM_TRUST_LOOPBACK = True

    # /api/token/verify: nur das Bearer-Token zählt, Loopback-Trust bestätigt nichts.
    r = auth.get("/api/token/verify")
    assert r.status_code == 200 and r.json() == {"user": server.AI_REM_ADMIN_USER, "admin": True}, r.text
    assert anon.get("/api/token/verify").status_code == 401
    assert local.get("/api/token/verify").status_code == 401, "Loopback ohne Token bestätigt"
    assert local.get("/api/token/verify", headers={"Authorization": "Bearer falsch"}).status_code == 401
    assert "llm_api_key" not in r.text
    print("OK")


def test_client_config():
    r = subprocess.run([sys.executable, __file__], capture_output=True, text=True,
                       env={**os.environ, "EMBED_ENABLED": "0"})
    assert r.returncode == 0, f"Szenario fehlgeschlagen:\nSTDOUT:\n{r.stdout}\nSTDERR:\n{r.stderr}"
    assert "OK" in r.stdout


if __name__ == "__main__":
    _scenario()

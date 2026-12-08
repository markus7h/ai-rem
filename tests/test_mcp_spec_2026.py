"""#182: MCP-Spec 2026-07-28 (zustandslos) und alter initialize-Handshake laufen
beide; der Clientname landet in extra.client (mcp 2.x: client_info).

Laeuft im SUBPROZESS mit eigener Temp-DB.
"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _scenario() -> None:
    t = tempfile.mkdtemp(prefix="ai-rem-spec-")
    os.environ.update(LADYBUG_DB_PATH=os.path.join(t, "kg.db"), BACKUP_DIR=os.path.join(t, "b"),
                      EMBED_ENABLED="0", AI_REM_API_TOKEN="tok")
    sys.path.insert(0, ROOT)
    import json
    import server
    from starlette.testclient import TestClient

    app = server.AuthMiddleware(server.mcp.http_app())
    h = {"Authorization": "Bearer tok", "Accept": "application/json, text/event-stream",
         "Content-Type": "application/json", "X-Forwarded-For": "10.0.0.1"}
    meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
            "io.modelcontextprotocol/clientInfo": {"name": "spec-client", "version": "1"},
            "io.modelcontextprotocol/clientCapabilities": {}}
    with TestClient(app, base_url="http://testserver") as c:
        r = c.post("/mcp", headers={**h, "MCP-Protocol-Version": "2026-07-28",
                                    "Mcp-Method": "tools/call", "Mcp-Name": "memory_add"},
                   json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
                       "_meta": meta, "name": "memory_add",
                       "arguments": {"name": "Spec", "type": "Topic", "description": "x"}}})
        assert r.status_code == 200, r.text
        r = c.post("/mcp", headers=h, json={"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "t", "version": "1"}}})
        assert r.status_code == 200 and r.headers.get("mcp-session-id"), r.text
    extra = server._rows(server.db_exec("MATCH (e:Entity {name:'Spec'}) RETURN e.extra"))[0][0]
    assert json.loads(extra).get("client") == "spec-client", extra
    print("OK")


def test_mcp_spec_2026():
    r = subprocess.run([sys.executable, __file__], capture_output=True, text=True)
    assert r.returncode == 0, f"Szenario fehlgeschlagen:\nSTDOUT:\n{r.stdout}\nSTDERR:\n{r.stderr}"
    assert "OK" in r.stdout


if __name__ == "__main__":
    _scenario()

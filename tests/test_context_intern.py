"""Kontext 'private' heißt jetzt 'intern': Alias beim Schreiben/Lesen, Migration im Bestand."""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

_TMPDIR = tempfile.mkdtemp(prefix="ai-rem-intern-")
os.environ["LADYBUG_DB_PATH"] = os.path.join(_TMPDIR, "kg.db")
os.environ["EMBED_ENABLED"] = "0"
os.environ.setdefault("AI_REM_API_TOKEN", "test-token")

import server  # noqa: E402


def _ctx(name):
    return server._rows(server.db_exec(
        "MATCH (e:Entity {id: $id}) RETURN e.context, e.extra", {"id": server._id(name)}))[0]


def test_alias_beim_schreiben_und_filtern():
    server.memory_add("CI_Alias", "Topic", description="Heimnetz", context="private")
    assert _ctx("CI_Alias")[0] == "intern"
    assert "CI_Alias" in server.memory_list(type="Topic", context="private")
    assert "CI_Alias" in server.memory_list(type="Topic", context="intern")
    assert "CI_Alias" not in server.memory_list(type="Topic", context="work")


def test_migration_altbestand():
    server.memory_add("CI_Alt", "Topic", description="alt", context="work")
    # Altbestand simulieren: Spalte und extra.context tragen noch 'private'.
    server.db_exec("MATCH (e:Entity {id: $id}) SET e.context = 'private', e.extra = $x",
                   {"id": server._id("CI_Alt"), "x": json.dumps({"context": "private", "k": 1})})
    server._migrate_private_context()
    ctx, extra = _ctx("CI_Alt")
    assert ctx == "intern"
    assert json.loads(extra) == {"context": "intern", "k": 1}


def test_context_rules_aus_alter_config():
    rules = server._context_rules()
    assert all(r.get("context") != "private" for r in rules)

"""`ai-rem update` baut den mykeyvault-MCP neu, wenn package-lock.json neuer ist
als node_modules (git pull ohne npm install -> ERR_MODULE_NOT_FOUND beim Start)."""
import importlib.machinery
import importlib.util
import os
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _setup():
    loader = importlib.machinery.SourceFileLoader("ai_rem_setup_vault_deps", str(ROOT / "scripts" / "setup.py"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _cfg(tmp_path):
    return {'mcp_register': {'mykeyvault': {'stdio': {'repo': 'x', 'install_dir': str(tmp_path)}}}}


def test_deps_stale(tmp_path):
    mod = _setup()
    cfg = _cfg(tmp_path)
    mcp = tmp_path / 'mcp'
    mcp.mkdir()
    # Ohne Lock-Datei nichts zu vergleichen, ohne stdio-Block nie stale.
    assert mod.mykeyvault_deps_stale(cfg) is False
    assert mod.mykeyvault_deps_stale({}) is False

    lock = mcp / 'package-lock.json'
    lock.write_text('{}')
    # Lock da, node_modules nie installiert -> stale.
    assert mod.mykeyvault_deps_stale(cfg) is True

    installed = mcp / 'node_modules' / '.package-lock.json'
    installed.parent.mkdir()
    installed.write_text('{}')
    os.utime(lock, (1000, 1000))
    os.utime(installed, (2000, 2000))
    assert mod.mykeyvault_deps_stale(cfg) is False

    # git pull schreibt die Lock-Datei neu -> wieder stale.
    os.utime(lock, (3000, 3000))
    assert mod.mykeyvault_deps_stale(cfg) is True

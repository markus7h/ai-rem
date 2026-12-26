"""Windows-Konsole mit cp1252 (#291): Ausgaben mit ✓/✗ und Subprozess-Bytes, die
cp1252 nicht kennt (0x9d), duerfen weder CLI noch Setup abbrechen."""
import importlib.machinery
import importlib.util
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_doctor_auf_cp1252_konsole(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("AI_REM_")}
    env.update(PYTHONIOENCODING="cp1252", PYTHONUTF8="0", HOME=str(tmp_path), USERPROFILE=str(tmp_path),
               XDG_CONFIG_HOME=str(tmp_path), AI_REM_ENDPOINT="http://127.0.0.1:9/mcp",
               AI_REM_TOKEN="dummy", AI_REM_KEYCHAIN_BACKEND="file")
    p = subprocess.run([sys.executable, str(ROOT / "bin" / "ai-rem"), "doctor"],
                       capture_output=True, env=env, timeout=60)
    assert b"UnicodeEncodeError" not in p.stderr, p.stderr.decode(errors="replace")
    out = p.stdout.decode("utf-8")
    assert "Server:    ✗" in out and "Dateien:   ✗" in out


def test_setup_run_dekodiert_utf8():
    loader = importlib.machinery.SourceFileLoader("ai_rem_setup_utf8", str(ROOT / "scripts" / "setup.py"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    # 0x9d allein ist in UTF-8 wie in cp1252 ungueltig; "✓" muss heil ankommen.
    p = mod.run([sys.executable, "-c",
                 "import sys; sys.stdout.buffer.write(b'\\xe2\\x9c\\x93 \\x9d')"])
    assert p.stdout == "✓ \ufffd"

"""#198: Stabile Prompt-Teile vor den wechselnden, damit der LLM-Server den Präfix cacht."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from lib.extractor import _build_system_prompt  # noqa: E402


def test_stabiles_vor_wechselndem():
    kw = dict(known_names=["X"], projects=["ai-rem"], preferences=["Regel A"])
    a = _build_system_prompt(tasks=["T1"], origin={"project": "ai-rem"}, **kw)
    b = _build_system_prompt(tasks=["T2"], origin={"project": "paula"}, **kw)
    stable = a[:a.index("\n\nSession:")]
    assert b.startswith(stable), "Session/Tasks muessen hinter Projekten und Preferences stehen"
    assert "Aktive Projekte" in stable and "Regel A" in stable
    tasks_hdr = "Bekannte Tasks " + "(neueste"
    assert a.index("Session:") < a.index(tasks_hdr)

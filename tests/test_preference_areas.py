"""Preferences sind Bereiche: Wünsche hängen sich an, neue Bereiche nur per Freigabe.

Vorher legte jeder Agent nach Belieben neue Bereiche an und schrieb den Regeltext neu —
dabei gingen Wünsche verloren. 2026-12-07 standen 9 Bereiche im Graph, und jeder einzelne
lädt in jeden Sessionstart. Seither: memory_add schreibt keinen neuen Bereich (Vorschlag +
Freigabe in /prefs), extra.add_wish hängt an, und der Extraktor gibt keine Preferences aus.

In-process gegen Temp-DB, Embedding aus. Namen mit PREA_ — alle Testmodule teilen sich die
DB des zuerst importierenden Moduls.
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

_TMPDIR = tempfile.mkdtemp(prefix="ai-rem-prea-")
os.environ["LADYBUG_DB_PATH"] = os.path.join(_TMPDIR, "kg.db")
os.environ["EMBED_ENABLED"] = "0"
os.environ.setdefault("AI_REM_API_TOKEN", "test-token")

import server  # noqa: E402
from lib.extractor import SYSTEM_PROMPT_BASE, _build_system_prompt, upsert_entity  # noqa: E402


def _stored(name: str) -> tuple:
    """(extra, descr) einer gespeicherten Entity, (None, None) wenn keine existiert."""
    rows = server._rows(server.db_exec(
        "MATCH (e:Entity {id: $id}) RETURN e.extra, e.descr", {"id": server._id(name)}))
    return (rows[0][0] or "", rows[0][1] or "") if rows else (None, None)


def test_wunsch_haengt_sich_an_statt_den_text_zu_ersetzen():
    server._preference_create("PREA_Git", "Regeln: nie direkt auf main")
    server.memory_add("PREA_Git", "Preference",
                      extra={"add_wish": "README in allen Sprachen"})
    extra, descr = _stored("PREA_Git")
    assert "nie direkt auf main" in descr, "alter Wunsch überschrieben"
    assert descr.endswith("(2) README in allen Sprachen"), descr
    assert "add_wish" not in extra, "add_wish darf nicht als extra-Feld landen"


def test_derselbe_wunsch_wird_nicht_zweimal_gehoengt():
    server._preference_create("PREA_Knapp", "Regeln: knapp antworten")
    for _ in range(2):
        server.memory_add("PREA_Knapp", "Preference", extra={"add_wish": "knapp antworten"})
    _extra, descr = _stored("PREA_Knapp")
    assert descr.count("knapp antworten") == 1


def test_nummerierung_zaehlt_hoechste_wunsch_nr_weiter():
    server._preference_create("PREA_Nummern", "kern (1) erster wunsch (2) zweiter wunsch")
    server.memory_add("PREA_Nummern", "Preference", extra={"add_wish": "dritter wunsch"})
    _extra, descr = _stored("PREA_Nummern")
    assert "(3) dritter wunsch" in descr


def test_neuer_name_wird_nur_vorgeschlagen():
    msg = server.memory_add("PREA_Frisch", "Preference", description="Regeln: neuer Wunsch")
    assert "Vorschlag" in msg and "/prefs" in msg
    extra, descr = _stored("PREA_Frisch")
    assert "pending" in extra
    # Der Wunsch des Aufrufers geht dabei nicht verloren.
    assert "neuer Wunsch" in descr
    assert "PREA_Frisch" not in server.memory_get_context(), "Vorschlag lädt in den Kontext"


def test_wunsch_an_vorgeschlagenem_bereich_waechst_den_vorschlag():
    server.memory_add("PREA_Wachsend", "Preference", description="Regeln: erster wunsch")
    msg = server.memory_add("PREA_Wachsend", "Preference", extra={"add_wish": "zweiter wunsch"})
    assert "⚠" not in msg, msg
    extra, descr = _stored("PREA_Wachsend")
    assert "pending" in extra, "ein Vorschlag darf durch einen weiteren Wunsch nicht freigegeben sein"
    assert "erster wunsch" in descr and "(1) zweiter wunsch" in descr


def test_obergrenze_blockt_auch_den_vorschlag(monkeypatch):
    monkeypatch.setattr(server, "AI_REM_PREF_MAX", len(server._pref_areas()))
    msg = server.memory_add("PREA_Zusaetzlich", "Preference", description="Regeln: x")
    assert "AI_REM_PREF_MAX" in msg
    assert _stored("PREA_Zusaetzlich") == (None, None)


def test_preference_create_gibt_vorschlag_frei():
    server.memory_add("PREA_Freigabe", "Preference", description="Regeln: Wunsch mit L")
    out = server._preference_create("PREA_Freigabe")
    assert "freigegeben" in out
    extra, _descr = _stored("PREA_Freigabe")
    assert "pending" not in extra and "suggested_by" not in extra
    assert "PREA_Freigabe" in server.memory_get_context()


def test_preference_create_legt_neuen_bereich_an():
    out = server._preference_create("PREA_Angelegt", "Regeln: erster Wunsch", "private")
    assert "freigegeben" in out
    extra, descr = _stored("PREA_Angelegt")
    assert "erster Wunsch" in descr and "pending" not in extra
    assert '"context": "private"' in extra


def test_preference_create_respektiert_obergrenze(monkeypatch):
    monkeypatch.setattr(server, "AI_REM_PREF_MAX", len(server._pref_areas()))
    out = server._preference_create("PREA_UeberLimit", "Regeln: x")
    assert "AI_REM_PREF_MAX" in out
    assert _stored("PREA_UeberLimit") == (None, None)


def test_archivierter_bereich_passt_nicht_als_ziel():
    server._preference_create("PREA_Archiv", "Regeln: alter wunsch")
    server.db_exec("MATCH (e:Entity {id: $id}) SET e.archived = 'true'",
                   {"id": server._id("PREA_Archiv")})
    msg = server.memory_add("PREA_Archiv", "Preference", extra={"add_wish": "neu"})
    assert "archiviert" in msg
    # Alle Testmodule teilen die DB: ein archivierter Eintrag mit frischem Timestamp
    # wuerde den Purge-Test (keep_days) um einen gezaehlten Treffer verschieben.
    server.db_exec("MATCH (e:Entity {id: $id}) SET e.archived = NULL",
                   {"id": server._id("PREA_Archiv")})


def test_kontext_kuerzt_pro_bereich_bei_context_pref_chars(monkeypatch):
    # Alle Testmodule teilen die DB — ohne hohes Limit fiele der Bereich unter die
    # CONTEXT_PREF_LIMIT-Kappe und der Test prüfte die Kürzung nicht.
    monkeypatch.setattr(server, "CONTEXT_PREF_LIMIT", 500)
    server._preference_create("PREA_Lang", "Regeln: kern")
    for i in range(40):
        server.memory_add("PREA_Lang", "Preference", extra={"add_wish": f"wunsch {i:02d}"})
    zeile = next(l for l in server.memory_get_context().splitlines() if "PREA_Lang" in l)
    shown = zeile.split("**PREA_Lang**: ", 1)[1]
    assert len(shown) <= server.CONTEXT_PREF_CHARS
    # Mehr als die frühere 120-Zeichen-Kappe: sonst wäre nur der erste Wunsch sichtbar.
    assert len(shown) > 120
    assert "wunsch 00" in shown


class _KeinClient:
    def __init__(self):
        self.adds = []

    def call(self, tool, args):
        self.adds.append(args)
        return f"Angelegt: [{args['type']}] {args['name']}"


def test_extraktor_gibt_keine_preference_mehr_aus():
    assert "Preference|" not in SYSTEM_PROMPT_BASE, "Preference muss aus dem Typ-Enum raus"
    assert "Bekannte Preferences" not in _build_system_prompt(["irgendein name"], [], [], {})


def test_extraktor_skippt_ausgegebene_preference():
    c = _KeinClient()
    out = upsert_entity(c, {"type": "Preference", "name": "PREA_Extraktor",
                           "description": "Regeln: nie X"})
    assert out.startswith("[skip]")
    assert c.adds == []

"""Transcript → Ollama-Extraktion → bulk-upsert in ai-rem.

Liest eine Claude-Code-Session-JSONL, flattened sie auf eine Konversation
(User-Texte + Assistant-Texte, ohne Tool-Calls/Results), schickt sie an
Ollama (lokal oder auf einem GPU-Host) mit format=json und bulk-upsert per MCPClient.

Backend-Wahl: Ollama statt `claude -p`, weil
- deterministisches `format: json` (kein Skill/Agent-Override-Risiko)
- kein Rate-Limit / kein API-Stress
- ein lokaler/Remote-Ollama-Container (GPU) ist oft ohnehin vorhanden

Anti-Rekursion:
- MIN_TRANSCRIPT_CHARS: kleine Sessions skippen (verhindert dass der
  Hook für triviale Subprocess-Sessions feuert).
- Lock-File /tmp/ai-rem-ingest.lock: parallele/verschachtelte ingest
  beißen sich gegenseitig ab.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, List, Optional

from . import origin as origin_mod
from .mcp_client import MCPClient

# Muss demselben Config-Dir folgen wie hooks/auto-memory.py und hooks/system-check.py:
# der Hook schreibt errors.log nach $CLAUDE_CONFIG_DIR/auto-memory, der Extraktor
# schrieb last-run.json hart nach ~/.claude — in einer Session mit eigenem Config-Dir
# sah der Sessionstart-Check dort nur Fehler und nie einen Erfolg ("Auto-Memory gestört").
# Ohne Claude Code (nur opencode o.a.) gibt es kein ~/.claude — dann liegt der State
# client-neutral unter ~/.local/share/ai-rem/state. AI_REM_STATE_DIR uebersteuert;
# scripts/setup.py rechnet denselben Pfad fuer opencodes instructions[] aus.
_CC = os.environ.get("CLAUDE_CONFIG_DIR", "").split(os.pathsep)[0].strip()
_CLAUDE_HOME = Path(_CC or os.path.expanduser("~/.claude"))
LOG_DIR = Path(os.environ.get("AI_REM_STATE_DIR") or (
    _CLAUDE_HOME / "auto-memory" if _CLAUDE_HOME.is_dir()
    else Path.home() / ".local" / "share" / "ai-rem" / "state"))
LOCK_FILE = Path("/tmp/ai-rem-ingest.lock")
FALLBACK_MD = LOG_DIR / "fallback.md"        # klassisches md-Auto-Memory wenn Ollama down
PENDING_JSONL = LOG_DIR / "pending.jsonl"    # verpasste Sessions → vom catchup nachgezogen
LAST_RUN = LOG_DIR / "last-run.json"         # Sichtbarkeit: was zuletzt gespeichert wurde
MAX_CHARS_PER_MSG = 4000
# Muss in den Context des llama-servers passen (n_ctx=32768 beim 24b-Mistral).
# 80k Zeichen sind ~29k Token — zusammen mit System-Prompt und Antwort sprengte
# das den Context: jeder Ingest lief in den 300s-Timeout. 45k ~ 16k Token passt
# mit Reserve. ponytail: fester Wert statt /props-Abfrage, anpassen wenn das
# Modell wechselt.
MAX_TOTAL_CHARS = 45_000
MIN_TRANSCRIPT_CHARS = 500
# LLM-Endpoint (OpenAI-kompatibel). AI_REM_OLLAMA_URL bleibt als Alt-Name gültig,
# damit bestehende .env weiter funktionieren; /v1 wird in den Calls angehängt.
#
# Default ist der LiteLLM-Router auf mystorage. Dieser Hook läuft auf jeder
# Workstation, und myai schläft 23:00-06:00 — direkt adressiert fiel die
# Extraktion nachts stumm auf die Markdown-Notiz zurück. Der Router hat für
# genau den Fall den Kimi-Fallback.
#
# URL und Key sind hier nur noch Defaults (Env, sonst fest). Den Rest liefert der
# Server pro Lauf ueber /api/client-config — siehe configure_llm(): so liegt der
# Router-Key nicht mehr im Klartext in settings.json/client.json jeder Workstation.
LLAMA_URL = (os.environ.get("AI_REM_LLAMA_URL") or os.environ.get("AI_REM_OLLAMA_URL")
             or "http://mystorage.lan:11437")
# Der Router verlangt einen Key. Leer = kein Authorization-Header, dann geht es
# weiter direkt gegen einen llama-server ohne --api-key.
LLM_API_KEY = (os.environ.get("AI_REM_LLM_API_KEY") or "").strip()
# Wirksame Werte; call_llm/_llama_up lesen nur hier. Ohne configure_llm gelten die Defaults.
_LLM = {"url": LLAMA_URL, "key": LLM_API_KEY, "model": None}
_old_server_warned = False


def configure_llm(client) -> dict:
    """LLM-URL/-Key fuer diesen Lauf festlegen: Env > /api/client-config > Default.

    Nur wenn Env nicht schon beides liefert, wird der Server gefragt — spart den
    Roundtrip und laesst Installationen mit settings.json-env unveraendert laufen.
    Server < 1.7 (kein /api/client-config) ohne Key: einmaliger Hinweis; der
    Ingest laeuft weiter und landet ueber den llm_down-Fallback im Markdown."""
    global _old_server_warned
    url = os.environ.get("AI_REM_LLAMA_URL") or os.environ.get("AI_REM_OLLAMA_URL") or ""
    key = (os.environ.get("AI_REM_LLM_API_KEY") or "").strip()
    cfg: dict = {}
    if not (url and key):
        fetch = getattr(client, "client_config", None)
        if callable(fetch):
            try:
                cfg = fetch() or {}
            except Exception:
                cfg = {}
    url = url or cfg.get("llm_url") or "http://mystorage.lan:11437"
    key = key or (cfg.get("llm_api_key") or "").strip()
    # Extraktions-Modell: Env hat Vorrang, sonst models.extract aus client-config.
    model = (os.environ.get("AI_REM_LLM_MODEL") or "").strip()
    if not model:
        model = ((cfg.get("models") or {}).get("extract") or "").strip()
    _LLM["url"] = url.rstrip("/")
    _LLM["key"] = key
    _LLM["model"] = model or None
    if not key and getattr(client, "server_too_old", False) and not _old_server_warned:
        _old_server_warned = True
        print("Server < 1.7: LLM-Key nicht abrufbar — Server aktualisieren oder "
              "AI_REM_LLM_API_KEY setzen", file=sys.stderr)
    return dict(_LLM)
# Modellgruppe am Router (local-ai auf mystudio, qwen3-14b als Ersatz,
# Cloud-Fallback), nicht ein Host.
LLM_MODEL = os.environ.get("AI_REM_LLM_MODEL", "private-general").strip()
# Ein 45k-Transcript braucht auf dem 24b-Q4 real ~5 min. Der Hook laeuft detached,
# die Wartezeit stoert also niemanden — lieber grosszuegig als abgeschnitten.
LLM_TIMEOUT_S = 900

SYSTEM_PROMPT_BASE = """OUTPUT: JSON nur. Kein Text.

{"entities":[{"type":"Decision|Problem|Solution|Tool|Preference|Project|Topic|Task|Person","name":"<60 Zeichen","description":"1-3 Sätze","context":"private|work|","personal":false}],"relations":[{"from_name":"...","relation":"NUTZT|LÄUFT_AUF|GELÖST_DURCH|HÄNGT_AB_VON|INTEGRIERT_MIT|BEVORZUGT|ARBEITET_AN|GETROFFEN_VON|TEIL_VON","to_name":"..."}]}

Leer: {"entities":[],"relations":[]}

SPEICHERN NUR wenn wörtlich im Transcript + (neuer Insight oder Muster). Types: Decision (mit Why+How), Problem→Solution, neue Tools/Infra, Feedback (Präfix "Feedback: "), Projekte, externe Topic-Pointer.

Preference NUR fuer FORCIERTE Verhaltensregeln (Imperativ: "immer X", "nie Y", "erst Z dann W"), Format "Regel: … Why: … How to apply: …". Fakten, Konfig, Env-Vars, DNS, Entscheidungen, Lösungen, PR-/Issue-Referenzen sind NIE Preference — Decision/Solution/Topic.

Vor NEUANLAGE einer Preference pruefen, ob eine thematisch gleiche unter den bekannten Preferences (Block oben) steht — wenn ja, denselben Namen verwenden (Update), nie einen neuen Namen erfinden.

context="private" für: persönliche/Heim-Infrastruktur — eigene Hosts, selbst-gehostete Dienste/Container, Home-Lab, Heimautomation, private Tools/Repos, ~/.claude
context="work" nur: berufliche Beratung/Kunden

personal=true (nur der Nutzer selbst sieht den Eintrag, Kollegen nicht — unabhängig von context): Stundenabrechnung/Zeiterfassung, Gehalt/Vertrag, Urlaub/Krankheit, Bewertungen über Kollegen, Bewerbungen. Sonst weglassen.

NICHT speichern: Code-Pfade, git-log, Funktionsnamen, Rezepte, Smalltalk, triviale sofort-behobene Fehler.

NIEMALS in name oder description: Passwoerter, Tokens, API-Keys, private Schluessel, IBANs, Zugangsdaten in URLs — auch nicht auszugsweise. Das Transcript kommt aus dem Chat und kann sie enthalten. Nur als Vermerk speichern (\"Token in mykeyvault hinterlegt\"), nie den Wert.

Task NUR fuer Arbeit, die nach der Session offen bleibt. KEIN Task fuer Schritte, die in der Session erledigt wurden ("PR #262", "task_556", "T1: …", "Phase 0", "Deploy beobachten"). Erledigtes gehoert als Decision/Solution gespeichert, nicht als Task. Task-Beschreibung, die einen Abschluss meldet, mit "ERLEDIGT" beginnen.
Ist ein Task aus "Bekannte Tasks" unten laut Transcript erledigt (gesendet, eingetragen, gemergt …): unter EXAKT diesem Namen als type "Task" ausgeben, Beschreibung beginnt mit "ERLEDIGT". Nie denselben Task unter neuem Namen wieder anlegen. Tasks mit [erledigt] nicht erneut als offen ausgeben.
Jeder Task gehoert zu einem Projekt: Relation Task TEIL_VON <Projektname>, wenn eines der aktiven Projekte unten passt.

DEDUP: Name aus Liste unten? Exakt verwenden. Sonst neu.

JSON sofort."""


def _keep_thinking() -> bool:
    """AI_REM_EXTRACT_THINKING=0 laesst Denkbloecke weg (Default: mitschicken)."""
    return os.environ.get("AI_REM_EXTRACT_THINKING", "1").strip().lower() not in ("0", "false", "no", "off")


def _content_to_text(content: Any) -> str:
    """Extract semantic text from a message content block.

    Drops tool_use / tool_result entirely (pure noise for extraction).
    Keeps text and thinking blocks (thinking often reveals reasoning
    that didn't make it into the visible reply); AI_REM_EXTRACT_THINKING=0
    drops the thinking blocks.
    """
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if not isinstance(block, dict):
                continue
            t = block.get("type")
            if t == "text":
                parts.append(block.get("text", ""))
            elif t == "thinking" and _keep_thinking():
                txt = block.get("thinking", "")
                if txt:
                    parts.append(f"[thinking] {txt}")
        return "\n".join(p for p in parts if p)
    return ""


def _opencode_chunks(doc: dict) -> List[tuple]:
    """opencode-Export des ai-rem-Plugins: {"format": "opencode", "messages": [
    {"info": {"role": ...}, "parts": [{"type": "text", "text": ...}, ...]}]}.
    Tool-Aufrufe und vom Client eingeschobene (synthetic) Texte fliegen raus —
    wie tool_result im Claude-Format."""
    chunks = []
    for m in doc.get("messages", []):
        if not isinstance(m, dict):
            continue
        role = (m.get("info") or {}).get("role")
        if role not in ("user", "assistant"):
            continue
        parts = []
        for p in m.get("parts") or []:
            if not isinstance(p, dict) or p.get("synthetic") or p.get("ignored"):
                continue
            if p.get("type") == "text":
                parts.append(p.get("text", ""))
            elif p.get("type") == "reasoning" and p.get("text") and _keep_thinking():
                parts.append(f"[thinking] {p['text']}")
        chunks.append(("USER" if role == "user" else "ASSISTANT", "\n".join(x for x in parts if x)))
    return chunks


def _claude_chunks(f) -> List[tuple]:
    chunks = []
    for raw in f:
        try:
            rec = json.loads(raw)
        except json.JSONDecodeError:
            continue
        t = rec.get("type")
        msg = rec.get("message")
        if t == "user" and isinstance(msg, dict):
            content = msg.get("content", "")
            if isinstance(content, list) and any(
                isinstance(b, dict) and b.get("type") == "tool_result" for b in content
            ):
                continue
            chunks.append(("USER", _content_to_text(content)))
        elif t in ("assistant", "message") and isinstance(msg, dict):
            chunks.append(("ASSISTANT", _content_to_text(msg.get("content", ""))))
    return chunks


def _load_opencode(path: Path) -> Optional[dict]:
    """Ganzes JSON-Dokument im opencode-Format, sonst None (= Claude-JSONL)."""
    try:
        with path.open(encoding="utf-8") as f:
            if f.read(1) != "{":
                return None
            f.seek(0)
            doc = json.load(f)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return doc if isinstance(doc, dict) and doc.get("format") == "opencode" else None


def transcript_cwd(path: Path) -> str:
    """Arbeitsverzeichnis der Session aus dem Transcript: Claude schreibt es in jeden
    JSONL-Record, das opencode-Plugin als Top-Level-Feld. Wichtig fuer catchup —
    dort gibt es keinen Hook-Input mehr, der das cwd mitliefert."""
    doc = _load_opencode(path)
    if doc is not None:
        return str(doc.get("cwd") or "")
    try:
        with path.open(encoding="utf-8") as f:
            for raw in f:
                try:
                    rec = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if isinstance(rec, dict) and rec.get("cwd"):
                    return str(rec["cwd"])
    except (OSError, UnicodeDecodeError):
        pass
    return ""


def flatten_transcript(path: Path) -> str:
    """Reduce a session (Claude-JSONL oder opencode-Export) to a USER/ASSISTANT
    text dialogue.

    Passt das Ergebnis nicht in MAX_TOTAL_CHARS, wird die MITTE verworfen, nicht
    das Ende: Entscheidungen, Loesungen und Erkenntnisse stehen am Session-Ende.
    Die erste USER-Message bleibt immer erhalten — sie ist die Aufgabenstellung
    und erklaert den Rest.
    """
    doc = _load_opencode(path)
    if doc is not None:
        raw_chunks = _opencode_chunks(doc)
    else:
        with path.open(encoding="utf-8") as f:
            raw_chunks = _claude_chunks(f)
    chunks = []
    for role, text in raw_chunks:
        text = text.strip()
        if not text:
            continue
        if len(text) > MAX_CHARS_PER_MSG:
            text = text[:MAX_CHARS_PER_MSG] + "…[truncated]"
        chunks.append(f"{role}: {text}")

    if sum(len(c) for c in chunks) <= MAX_TOTAL_CHARS:
        return "\n\n".join(chunks)

    head = chunks[:1]  # Aufgabenstellung
    budget = MAX_TOTAL_CHARS - len(head[0]) if head else MAX_TOTAL_CHARS
    tail = []
    for chunk in reversed(chunks[1:]):
        budget -= len(chunk)
        if budget < 0:
            break
        tail.append(chunk)
    tail.reverse()
    return "\n\n".join(head + ["…[Mitte gekürzt]"] + tail)


_JSON_FENCE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)


def _strip_json_envelope(text: str) -> str:
    text = text.strip()
    m = _JSON_FENCE.search(text)
    if m:
        return m.group(1).strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        return text.strip()
    return text


_NAME_LINE = re.compile(r"^-\s+\*\*(.+?)\*\*", re.MULTILINE)


def _fetch_known_entity_names(client: MCPClient) -> List[str]:
    """Pull all entity names from ai-rem so the prompt can encourage reuse.

    Format from memory_list is "### <Type>\\n- **<name>** ...".
    """
    try:
        listing = client.call("memory_list", {})
    except Exception:
        return []
    return [m.group(1).strip() for m in _NAME_LINE.finditer(listing)]


def _fetch_project_names(client: MCPClient) -> List[str]:
    """Aktive Projects — fuer TEIL_VON muss das Modell sie alle kennen, nicht nur
    die zufaellig unter den 50 bekannten Namen gelandeten."""
    try:
        listing = client.call("memory_list", {"type": "Project"})
    except Exception:
        return []
    return [m.group(1).strip() for m in _NAME_LINE.finditer(listing)]


def _fetch_preference_names(client: MCPClient) -> List[str]:
    """Aktive Preferences vollstaendig — Duplikat-Pravention: fallen sie unter das
    50er-Limit der bekannten Namen, legt das Modell thematisch gleiche Regeln unter
    neuem Namen an (Git-Account-Auswahl vs. GitHub-Account auf Arbeitsmaschine)."""
    try:
        listing = client.call("memory_list", {"type": "Preference"})
    except Exception:
        return []
    return [m.group(1).strip() for m in _NAME_LINE.finditer(listing)]


_TASK_LINE = re.compile(r"^-\s+\*\*(.+?)\*\*(?:\s+\[(\w+)\])?.*_\((\d{4}-\d{2}-\d{2})\)_\s*$",
                        re.MULTILINE)
_STATUS_SUFFIX = re.compile(r"\s+\[\w+\]$")


def _fetch_recent_tasks(client: MCPClient, limit: int = 40) -> List[str]:
    """Zuletzt geaenderte Tasks, neueste zuerst. opencode extrahiert eine Session nach
    jedem Turn erneut — kennt das Modell den eben angelegten Task nicht, erfindet es
    einen neuen Namen und die Arbeit taucht nach dem Abschluss wieder als offen auf."""
    try:
        listing = client.call("memory_list", {"type": "Task"})
    except Exception:
        return []
    rows = sorted(_TASK_LINE.findall(listing), key=lambda r: r[2], reverse=True)
    # Status mitgeben ("Name [erledigt]"): ohne ihn hielt das Modell erledigte Tasks
    # fuer offen und legte sie neu an.
    return [f"{name.strip()} [{st}]" if st else name.strip() for name, st, _ in rows[:limit]]


def _session_line(origin: Optional[dict]) -> str:
    """Vorgegebene Herkunft fuer den Prompt — Projekt/Kontext soll das Modell nicht raten."""
    if not origin or not (origin.get("project") or origin.get("context")):
        return ""
    parts = []
    if origin.get("project"):
        parts.append(f"Projekt {origin['project']}")
    if origin.get("context"):
        parts.append(f"Kontext {origin['context']}")
    return ("\n\nSession: " + ", ".join(parts) + " (aus Arbeitsverzeichnis/git, fest vorgegeben — "
            "nicht raten, keine Project-Entities anlegen).")


def _build_system_prompt(known_names: List[str], projects: Optional[List[str]] = None,
                         tasks: Optional[List[str]] = None, preferences: Optional[List[str]] = None,
                         origin: Optional[dict] = None) -> str:
    # Stabiles zuerst, Wechselndes ans Ende: der LLM-Server cached nur einen
    # byte-gleichen Präfix (#198). Session-Zeile wechselt je Session, Tasks fast immer.
    proj_block = ""
    if projects:
        proj_block = "\n\nAktive Projekte (fuer TEIL_VON):\n" + "\n".join(f"- {p}" for p in projects)
    task_block = _session_line(origin)
    if tasks:
        task_block += "\n\nBekannte Tasks (neueste zuerst):\n" + "\n".join(f"- {t}" for t in tasks)
    pref_block = ""
    if preferences:
        pref_block = ("\n\nBekannte Preferences (ALLE — Duplikate vermeiden: existierende "
                      "Regel gleichen Themas aktualisieren, nie neuen Namen erfinden):\n"
                      + "\n".join(f"- {p}" for p in preferences))
    if not known_names:
        return SYSTEM_PROMPT_BASE + proj_block + pref_block + task_block + "\n\nBekannte Entities: (keine)"
    seen = {_STATUS_SUFFIX.sub("", t) for t in tasks or []}
    # Preferences sind vollständig oben gelistet → aus dem 50er-Limit herausfiltern.
    others = [n for n in known_names if n not in (preferences or [])]
    limited = sorted(n for n in others if n not in seen)[-50:]
    block = "\n".join(f"- {n}" for n in limited)
    return (
        SYSTEM_PROMPT_BASE
        + proj_block
        + pref_block
        + task_block
        + f"\n\n({len(limited)}/{len(others)} weitere bekannte — bevorzuge diese Namen):\n"
        + block
    )


def _llm_headers() -> dict:
    h = {"Content-Type": "application/json"}
    if _LLM["key"]:
        h["Authorization"] = f"Bearer {_LLM['key']}"
    return h


def _llama_up() -> bool:
    """Quick reachability probe so we can fall back to md before a slow timeout.

    /v1/models statt /health: am LiteLLM-Router ist /health der Admin-Endpoint,
    der bei jedem Aufruf echte Testcalls gegen alle Modelle feuert — Kimi und
    damit bezahlten OpenRouter-Traffic eingeschlossen. Bei jedem Session-Ende.
    """
    try:
        req = urllib.request.Request(f"{_LLM['url']}/v1/models", headers=_llm_headers())
        with urllib.request.urlopen(req, timeout=3) as r:
            return getattr(r, "status", 200) == 200
    except Exception:
        return False


def call_llm(transcript: str, model: str, system_prompt: str) -> dict:
    """POST /v1/chat/completions (llama-server, OpenAI-kompatibel) mit
    response_format=json_object für deterministische JSON-Ausgabe."""
    body = json.dumps(
        {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": transcript},
            ],
            "response_format": {"type": "json_object"},
            "stream": False,
            "temperature": 0.2,
        }
    ).encode()
    req = urllib.request.Request(
        f"{_LLM['url']}/v1/chat/completions",
        data=body,
        headers=_llm_headers(),
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=LLM_TIMEOUT_S) as resp:
            envelope = json.loads(resp.read().decode())
    except urllib.error.URLError as e:
        raise RuntimeError(f"llama-server unreachable ({_LLM['url']}): {e}") from e

    content = (envelope.get("choices", [{}])[0]
               .get("message", {}).get("content", "") or "").strip()
    if not content:
        raise RuntimeError(f"llama-server returned empty content: {envelope}")
    # llama-server umschließt json_object-Antworten teils mit ```json-Fences —
    # anders als Ollamas grammatik-erzwungenes format=json. Vor dem Parsen abstreifen.
    #
    # raw_decode statt loads: json_object ist bei llama.cpp keine harte Grammatik,
    # das Modell hängt hinter das Objekt gelegentlich noch Prosa oder ein zweites
    # Fragment ("Extra data: line 1 column 817"). Das erste vollständige Objekt ist
    # die Antwort; alles dahinter zu verwerfen rettet den Lauf, statt das ganze
    # Transcript in die Fallback-Queue zu schieben.
    try:
        return json.JSONDecoder().raw_decode(_strip_json_envelope(content))[0]
    except json.JSONDecodeError as e:
        raise RuntimeError(
            f"llama-server lieferte kein gültiges JSON trotz json_object: {e}\n---\n{content[:500]}"
        ) from e


# Arbeitsschritte einer Session, die das Modell gern als Task ausgibt: "PR #262",
# "task_556", "T1: CLI-Strings auf Englisch", "Implementierer A0", "status".
# Sie sind mit der Session erledigt, aber niemand schliesst sie je — 97 solcher
# Karteileichen standen im Backlog. Nur Tasks werden gefiltert; ein Project oder
# Decision mit demselben Namen bleibt erlaubt.
_STEP_TASK_NAME = re.compile(
    r"^(?:"
    r"(?:PR|MR|Review|Issue|Ticket)[\s#-]*(?:PR[\s#-]*)?\d+"  # PR #262, Review PR 329, PR-287
    r"|#\d+"                                            # #607
    r"|task[_ -]?\d+"                                   # task_556
    r"|T\d+[:.]"                                        # T1: CLI-Strings…
    r"|Phase \d+"                                       # Phase 0 - Rollenwrapper
    r"|Implementierer [A-Z]\d*"                         # Implementierer A0
    r"|status\s*$"                                      # nackt; "Statusbericht" bleibt
    r")", re.I)


def is_step_task(name: str, typ: str) -> bool:
    """True, wenn der Eintrag ein Arbeitsschritt statt einer eigenstaendigen Aufgabe ist."""
    return typ.strip().lower() == "task" and bool(_STEP_TASK_NAME.match(name.strip()))


# Abschlussmeldung statt offener Arbeit: "PR #225 gemergt", "wurde geprueft",
# "ERLEDIGT …". Das Modell legt solche Schritte trotz Prompt-Regel als Task an;
# ohne Status zaehlen sie dann ewig als offen. Spiegelt server._done_hint — der
# Extractor laeuft clientseitig und kann das Server-Modul nicht importieren.
_DONE_VERB = (r"(?:gemergt|gemerged|merged|erstellt|angelegt|gelöscht|geloescht|entfernt"
              r"|durchgeführt|durchgefuehrt|deployt|deployed|geprüft|geprueft|getaggt"
              r"|behoben|umgesetzt|erledigt|abgeschlossen|veröffentlicht|commit(?:t)?et|commited"
              r"|gesendet|versendet|verschickt|eingetragen|übertragen|uebertragen|vereinbart"
              r"|gebucht|bezahlt|überwiesen|ueberwiesen|zugestellt|beantwortet)")
_DONE_MARK = re.compile(r"^\s*(?:ERLEDIGT|GELÖST|GELOEST|ABGESCHLOSSEN|FERTIG|DONE)\b", re.I)
# Fliesstext-Abschluss: "wurde … gesendet", "PR #12 gemergt" — und das nackte Partizip
# am Satz-/Teilsatzende ("Mail an Bob gesendet.", "Angebot verschickt am 12.10."),
# so schreibt das Modell Abschluesse meistens. Davor ein "wird/soll/muss" heisst
# Zukunft, nicht Abschluss.
_DONE_FLOW = re.compile(
    r"\b(?:wurden?|ist|sind)\s+(?:\S+\s+){0,6}?" + _DONE_VERB + r"\b"
    r"|\bPRs?\s*#?\d+(?:\s*(?:,|und|\+)\s*#?\d+)*\s+(?:wurden?\s+)?(?:gemergt|gemerged|merged)\b"
    r"|\b(?P<bare>" + _DONE_VERB + r")"
    r"(?:\s+(?:am\s+)?(?:\d{1,2}\.\d{1,2}\.(?:\d{2,4})?|\d{4}-\d{2}-\d{2})|\s+(?:heute|gestern))?"
    r"(?=\s*(?:[,;:!?\n]|\.(?!\d)|$))",
    re.I)
# Verneinung im selben Teilsatz blockt: "noch nicht bezahlt", "Versand steht aus",
# "Freigabe ausstehend" sind offene Arbeit — das schloss vorher den Task.
_DONE_NEG = re.compile(r"\b(?:nicht|steht\s+(?:\S+\s+){0,2}?aus|ausstehend\w*|offen|fehlt|fehlen)\b",
                       re.I)
_CLAUSE_END = re.compile(r"[,;:!?\n]|\.(?!\d)")
_NOT_YET = {"wird", "werden", "soll", "sollen", "muss", "müssen", "muessen", "bitte"}


def _done_text(text: str) -> bool:
    """True, wenn der Text einen Abschluss meldet — unabhaengig vom Entity-Typ."""
    text = text or ""
    if _DONE_MARK.search(text):
        return True
    for m in _DONE_FLOW.finditer(text):
        a = max((x.end() for x in _CLAUSE_END.finditer(text, 0, m.start())), default=0)
        e = _CLAUSE_END.search(text, m.end())
        clause = text[a:e.start() if e else len(text)]
        if _DONE_NEG.search(clause):
            continue
        if m.group("bare"):
            before = text[a:m.start("bare")].split()
            if before and before[-1].lower() in _NOT_YET:
                continue
        return True
    return False


def is_done_report(typ: str, descr: str) -> bool:
    """True, wenn ein Task-Text einen Abschluss meldet statt offene Arbeit zu beschreiben."""
    return typ.strip().lower() == "task" and _done_text(descr)


# memory_search-Zeile: "[Task] **Name** `[ctx]`: …" (aeltere Server/Tests: "- **Name**: …").
_SEARCH_LINE = re.compile(r"^(?:\[([^\]]+)\]\s+|-\s+)\*\*(.+?)\*\*", re.MULTILINE)
# Kontext gehoert der Person bzw. Regel selbst, nicht der Session, in der sie auftaucht.
_ORIGIN_CTX_EXEMPT = {"preference", "person"}


def _name_norm(name: str) -> str:
    return " ".join(name.split()).lower()


def _find_exact(search_text: str, name: str) -> Optional[tuple]:
    """(gespeicherter Name, gespeicherter Typ) des exakt gleichnamigen Treffers.

    Exakt statt Teilstring: "Deploy" galt vorher als Treffer fuer "Deploy auf
    mystorage" — und eine Abschlussmeldung schloss damit den falschen Task."""
    want = _name_norm(name)
    for m in _SEARCH_LINE.finditer(search_text or ""):
        if _name_norm(m.group(2)) == want:
            return m.group(2).strip(), (m.group(1) or "").strip()
    return None


def upsert_entity(client: MCPClient, ent: dict, origin: Optional[dict] = None,
                  tasks: Optional[set] = None) -> str:
    """Eine LLM-Entity schreiben. origin (Session-Herkunft) gibt Kontext und Projekt vor.
    tasks sammelt die Namen geschriebener Tasks (fuer die TEIL_VON-Bereinigung)."""
    name = ent.get("name", "").strip()
    typ = ent.get("type", "").strip()
    if not name or not typ:
        return f"skip (incomplete): {ent}"
    if is_step_task(name, typ):
        return f"[skip]   Arbeitsschritt, kein Task: {name}"
    if typ.lower() == "project":
        # Projekte entstehen nur noch ueber die Herkunft (Repo), map-dir oder den User.
        # Das LLM machte aus Release-Notizen Pseudo-Projekte ("KaiGuard-Release
        # v0.23.15") und ueberschrieb die Beschreibung bestehender Projekte.
        return f"[skip]   Project nur ueber Herkunft/map-dir: {name}"
    descr = ent.get("description", "").strip()
    found = _find_exact(client.call("memory_search", {"query": name, "limit": 5}), name)
    stored_name, stored_type = found if found else ("", "")
    if found and not stored_type:
        stored_type = typ  # Zeile ohne Typ-Praefix (aeltere Server): LLM-Typ annehmen
    done = _done_text(descr)

    # Abschluss greift am GESPEICHERTEN Typ: das Modell meldet Erledigtes gern als
    # Decision/Solution — der Task blieb dann offen und daneben entstand eine Decision.
    if stored_type == "Task" and done:
        if tasks is not None:
            tasks.add(_name_norm(stored_name))
        res = client.call("memory_add", {"name": stored_name, "type": "Task",
                                         "description": descr, "extra": {"status": "erledigt"}})
        return f"[done]   {res}"
    if typ.lower() == "task" and done:
        return f"[skip]   Abschlussmeldung, kein Task: {name}"

    args = {"name": stored_name or name, "type": typ, "description": descr}
    ctx = ent.get("context", "").strip()
    o_ctx = (origin or {}).get("context", "")
    if o_ctx and typ.lower() not in _ORIGIN_CTX_EXEMPT:
        # Herkunft schlaegt LLM-Raten. Bestehende Eintraege behalten ihren Kontext:
        # ein globales Tool wird nicht privat, nur weil es in einer privaten Session vorkommt.
        if not found:
            args["context"] = o_ctx
    elif ctx and not (origin or {}).get("ask"):
        # Herkunft offen (Rückfrage beim SessionStart steht noch aus): lieber global
        # als geraten — sonst landeten KaiGuard-Tasks vor dem map-dir als [work].
        args["context"] = ctx
    if ent.get("personal") is True:
        args["personal"] = True
    res = client.call("memory_add", args)
    is_task = (stored_type or typ).lower() == "task"
    if is_task and tasks is not None:
        tasks.add(_name_norm(args["name"]))
    prefix = "[exists]" if found else "[new]   "
    out = f"{prefix} {res}"
    proj = (origin or {}).get("project", "")
    # "→ TEIL_VON" in der Antwort: der Server hat per Projekt-Keywords schon eindeutig
    # zugeordnet — das ist spezifischer als das Session-Verzeichnis.
    if is_task and proj and "TEIL_VON" not in res and not (found and _has_project(client, args["name"])):
        out += f"\n[rel]    {client.call('memory_relate', {'from_name': args['name'], 'relation': 'TEIL_VON', 'to_name': proj})}"
    return out


def _has_project(client: MCPClient, name: str) -> bool:
    """Hat der (bestehende) Task schon eine Projekt-Kante? Dann nicht umhaengen: ein
    Task aus einem anderen Projekt, der hier nebenbei erledigt wird, bleibt dort."""
    try:
        rels = client.call("memory_get_relations", {"name": name})
    except Exception:
        return False
    return bool(re.search(r"^\s*→ \[Project\] .+via \[TEIL_VON\]", rels or "", re.MULTILINE))


def upsert_relation(client: MCPClient, rel: dict, origin: Optional[dict] = None,
                    tasks: Optional[set] = None) -> str:
    args = {
        "from_name": rel.get("from_name", "").strip(),
        "relation": rel.get("relation", "").strip(),
        "to_name": rel.get("to_name", "").strip(),
    }
    if not all(args.values()):
        return f"skip (incomplete rel): {rel}"
    if ((origin or {}).get("project") and args["relation"].upper() == "TEIL_VON"
            and _name_norm(args["from_name"]) in (tasks or set())):
        # Projekt des Tasks steht durch die Herkunft fest; LLM-Zuordnungen liefen
        # auf Pseudo-Projekte ("#244") oder das falsche Repo.
        return f"[skip]   TEIL_VON vom LLM, Projekt kommt aus der Herkunft: {args['from_name']}"
    return f"[rel]   {client.call('memory_relate', args)}"


def _acquire_lock() -> bool:
    """Return True if we got the lock, False if someone else has it.

    Stale locks (file older than 10 minutes) are stolen.
    """
    if LOCK_FILE.exists():
        try:
            age = time.time() - LOCK_FILE.stat().st_mtime
        except FileNotFoundError:
            age = 999
        if age < 600:
            return False
    try:
        LOCK_FILE.write_text(str(os.getpid()))
    except OSError:
        return False
    return True


def _release_lock() -> None:
    try:
        LOCK_FILE.unlink()
    except FileNotFoundError:
        pass


def _write_last_run(session: str, extracted: dict, applied: list, mode: str) -> None:
    """Sichtbarkeit: kompakte Notiz was zuletzt gespeichert wurde (vom SessionStart-Hook gelesen)."""
    try:
        ents = [e.get("name") for e in extracted.get("entities", []) if e.get("name")]
        LAST_RUN.write_text(json.dumps({
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "session": session, "mode": mode,
            "entities": ents, "entity_count": len(ents),
            "relations": len(extracted.get("relations", [])), "applied": len(applied),
        }, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def _fallback_to_md(transcript_path: Path, flat: str, log_dir: Path, dry_run: bool) -> dict:
    """Ollama nicht erreichbar → klassisches Auto-Memory ins md schreiben + Session für
    späteren Catch-up vormerken. Inhalt aus dem Offline-Heuristik-Extraktor."""
    from .extractor_heuristic import extract_heuristic

    extracted = extract_heuristic(flat)
    session = transcript_path.stem
    ts = time.strftime("%Y-%m-%dT%H:%M:%S")
    ents = extracted.get("entities", [])

    if not dry_run:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        block = [f"\n## {ts} — session {session} (provisorisch, Ollama offline)"]
        block += [f"- **[{e.get('type', '?')}] {e.get('name', '')}**: {e.get('description', '')}"
                  for e in ents] or ["- (keine heuristischen Treffer)"]
        with FALLBACK_MD.open("a", encoding="utf-8") as f:
            f.write("\n".join(block) + "\n")
        with PENDING_JSONL.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"session_id": session, "transcript_path": str(transcript_path),
                                "ts": ts}, ensure_ascii=False) + "\n")
        _write_last_run(session, extracted, [], mode="md")

    print(f"Ollama offline → md-Fallback ({len(ents)} heuristische Einträge) + gequeued",
          file=sys.stderr)
    stamp = time.strftime("%Y%m%dT%H%M%S")
    log_path = log_dir / f"{stamp}-{session[:12]}.json"
    log_path.write_text(json.dumps(
        {"transcript": str(transcript_path), "fallback": "md",
         "extracted": extracted, "applied": []}, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"extracted": extracted, "applied": [], "fallback": "md", "log": str(log_path)}


def _clear_fallback() -> None:
    """md leeren (Datei bleibt für den @import in CLAUDE.md erhalten)."""
    try:
        if FALLBACK_MD.exists():
            FALLBACK_MD.write_text("", encoding="utf-8")
    except Exception:
        pass


def catchup(client: MCPClient, log_dir: Optional[Path] = None) -> dict:
    """Verpasste (md-fallback) Sessions sauber nach ai-rem nachziehen, sobald der
    llama-server wieder erreichbar ist — danach das md leeren. No-op wenn nichts ansteht."""
    if not PENDING_JSONL.exists():
        return {"skipped": "empty"}
    configure_llm(client)
    if not _llama_up():
        return {"skipped": "llm_down"}
    log_dir = log_dir or LOG_DIR

    entries = []
    for line in PENDING_JSONL.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    if not entries:
        PENDING_JSONL.unlink(missing_ok=True)
        _clear_fallback()
        return {"skipped": "empty"}

    processed, remaining = [], []
    for e in entries:
        tp = Path(e.get("transcript_path", ""))
        if not tp.exists():
            continue  # verwaist → still verwerfen
        try:
            ingest_transcript(client, tp, dry_run=False, log_dir=log_dir)
            processed.append(e.get("session_id"))
        except Exception as ex:
            print(f"catchup: {tp} failed: {ex}", file=sys.stderr)
            remaining.append(e)

    if remaining:
        PENDING_JSONL.write_text(
            "\n".join(json.dumps(r, ensure_ascii=False) for r in remaining) + "\n",
            encoding="utf-8")
    else:
        PENDING_JSONL.unlink(missing_ok=True)
        _clear_fallback()

    result = {"processed": processed, "processed_count": len(processed),
              "remaining": len(remaining)}
    stamp = time.strftime("%Y%m%dT%H%M%S")
    (log_dir / f"{stamp}-catchup.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"catchup: {len(processed)} nachgezogen, {len(remaining)} offen", file=sys.stderr)
    return result


def ingest_transcript(
    client: MCPClient,
    transcript_path: Path,
    dry_run: bool = False,
    model: Optional[str] = None,
    log_dir: Optional[Path] = None,
    cwd: Optional[str] = None,
) -> dict:
    if not transcript_path.exists():
        raise FileNotFoundError(transcript_path)

    configure_llm(client)
    # wirksames Extraktions-Modell: explizit > client-config (models.extract) > Default
    model = model or _LLM["model"] or LLM_MODEL

    log_dir = log_dir or LOG_DIR
    log_dir.mkdir(parents=True, exist_ok=True)

    flat = flatten_transcript(transcript_path)
    if len(flat) < MIN_TRANSCRIPT_CHARS:
        print(
            f"transcript zu klein ({len(flat)} < {MIN_TRANSCRIPT_CHARS} chars) — skip",
            file=sys.stderr,
        )
        return {"entities": [], "relations": [], "applied": [], "skipped": "too_small"}

    if not _acquire_lock():
        print(f"ingest läuft bereits (lock {LOCK_FILE}) — skip", file=sys.stderr)
        return {"entities": [], "relations": [], "applied": [], "skipped": "locked"}

    try:
        # Herkunft einmal pro Lauf: --cwd (Hook) > cwd im Transcript (catchup, opencode).
        origin: dict = {}
        cwd = cwd or transcript_cwd(transcript_path)
        if cwd:
            try:
                origin = origin_mod.resolve_for(client, cwd)
            except Exception as e:
                print(f"[warn] Herkunft nicht bestimmbar ({cwd}): {e}", file=sys.stderr)
        if origin.get("project") or origin.get("context"):
            print(f"herkunft: Projekt={origin.get('project') or '-'} "
                  f"Kontext={origin.get('context') or '-'} ({origin.get('repo') or cwd})",
                  file=sys.stderr)
        known = _fetch_known_entity_names(client)
        prompt = _build_system_prompt(known, _fetch_project_names(client),
                                      _fetch_recent_tasks(client),
                                      _fetch_preference_names(client), origin)
        print(
            f"transcript: {transcript_path} ({len(flat):,} Zeichen, "
            f"Modell={model}, bekannte Entities: {len(known)})",
            file=sys.stderr,
        )
        try:
            extracted = call_llm(flat, model=model, system_prompt=prompt)
        except RuntimeError as e:
            # llama-server nicht erreichbar → klassisches md-Auto-Memory + Catch-up-Queue.
            # Andere Fehler (z.B. ungültiges JSON) bleiben echte Fehler.
            if "unreachable" in str(e).lower() or not _llama_up():
                return _fallback_to_md(transcript_path, flat, log_dir, dry_run)
            raise

        if "entities" not in extracted:
            # Fremdes Schema = fehlgeschlagener Ingest, nicht "nichts gefunden". Passiert,
            # wenn das Transcript selbst einen Extraktions-Prompt enthält und das Modell
            # diesem statt dem Systemprompt folgt.
            print(f"[warn] Modell lieferte fremdes Schema (keys={list(extracted)}) — "
                  f"Transcript-Inhalt hat den Systemprompt überschrieben", file=sys.stderr)

        applied = []
        if dry_run:
            if origin:
                print("--- DRY-RUN: Herkunft ---")
                print(json.dumps(origin, ensure_ascii=False, indent=2))
            print("--- DRY-RUN: extrahiert ---")
            print(json.dumps(extracted, ensure_ascii=False, indent=2))
        else:
            if origin.get("repo"):
                try:
                    msg = origin_mod.ensure_project(client, origin)
                    if msg:
                        applied.append(f"[origin] {msg}")
                except Exception as e:
                    applied.append(f"[err]   origin {origin.get('project')}: {e}")
            tasks: set = set()
            for ent in extracted.get("entities", []):
                try:
                    applied.append(upsert_entity(client, ent, origin, tasks))
                except Exception as e:
                    applied.append(f"[err]   entity {ent.get('name','?')}: {e}")
            for rel in extracted.get("relations", []):
                try:
                    applied.append(upsert_relation(client, rel, origin, tasks))
                except Exception as e:
                    applied.append(f"[err]   rel {rel}: {e}")
            for line in applied:
                print(line)

        stamp = time.strftime("%Y%m%dT%H%M%S")
        log_path = log_dir / f"{stamp}-{transcript_path.stem[:12]}.json"
        log_path.write_text(
            json.dumps(
                {
                    "transcript": str(transcript_path),
                    "model": model,
                    "dry_run": dry_run,
                    "origin": origin,
                    "extracted": extracted,
                    "applied": applied,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"log: {log_path}", file=sys.stderr)
        if not dry_run:
            _write_last_run(transcript_path.stem, extracted, applied, mode="ollama")
        return {"extracted": extracted, "applied": applied, "log": str(log_path)}
    finally:
        _release_lock()

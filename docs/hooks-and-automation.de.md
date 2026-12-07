# Hooks & Automatisierung

[← Zurück zur README](../README.de.md)

ai-rem bringt vier Claude-Code-Hooks mit, die den Graph ohne Handarbeit befüllen und sauber
halten: **Auto-Memory** (Session → Graph), **Nightly-Cleanup** (Dedup/Archivieren),
**Plan-Speicherung** (Pläne → offene Tasks) und **Vault-Secret-Erinnerung** (Auth-Fehler →
Vault). Alle vier werden vom Client-Setup-Skript deployt.

> **Wo die Hook-Quellen liegen:** `hooks/*.py` in diesem Repo — normale, lintbare Python-Dateien.
> `server.py` liest sie beim Import und liefert sie unverändert unter `/hooks/<name>.py` aus;
> das Client-Setup holt sie von dort. Immer die Dateien bearbeiten, nie eine Kopie in `server.py`.
> Dasselbe gilt für `scripts/setup.py` (ausgeliefert als `/setup.py`) und die Web-UI unter
> `templates/*.html`.

> **SessionStart-Check (`system-check.py`):** alle Checks (ai-rem, Token, SMB, MCP, Settings,
> Tools, LLM, Embed, Auto-Memory, Client-Dateien, Session-Herkunft, Cleanup) laufen
> **parallel** mit einer Gesamt-Deadline von 6 s. Ein Check, der dann noch läuft, erscheint
> als `<check> ⏱` in der Statuszeile; deren Reihenfolge bleibt fest. So treibt ein hängender
> Server oder ein hängendes Netz den Hook nie ins Hook-Timeout von Claude Code.
> Der SMB-Check nutzt einen installierten `smb_automount`-Wächter (tools-registry): hängt
> oder fehlt die Freigabe, wird er sofort angestoßen (`SMB ↻`), und Claude bekommt den
> Hinweis, bei Dateifehlern `smb_automount mode=reconnect` aufzurufen. Das opencode-Plugin
> stößt ihn beim Laden an.

---

## Auto-Memory (PreCompact + SessionEnd → ai-rem)

Das eingebaute Markdown-Auto-Memory von Claude Code wird durch einen Transcript-Extraktor ersetzt, der **strukturierte Entities und Relations** in ai-rem schreibt.

**Ablauf:** `PreCompact`/`SessionEnd`-Hook → `ai-rem ingest --transcript <pfad>` → LLM (Modell `private-general` auf `AI_REM_LLAMA_URL`, OpenAI-kompatibel `/v1/chat/completions`, default `http://mystorage.lan:11437` = LiteLLM-Router) extrahiert JSON → Bulk-Upsert via MCP → Log nach `~/.claude/auto-memory/<timestamp>.json`.

**CLI** (`bin/ai-rem`, reine stdlib — kein venv nötig, läuft auf jedem `python3 ≥3.8` unter Windows/Linux/macOS):

```bash
ai-rem status
ai-rem search "auto-memory"
ai-rem show "<name>"   # vollständige, ungekürzte description + extra + relations (via /export)
ai-rem list --type Decision
ai-rem ingest --transcript <session.jsonl> [--cwd <dir>] [--dry-run] [--model qwen]
ai-rem origin --cwd <dir> [--json]
ai-rem map-dir --dir <dir> --project <Project> [--context work|private]
```

**Anti-Rekursion:** Transcripts unter 500 Zeichen werden übersprungen, `/tmp/ai-rem-ingest.lock` verhindert verschachtelte Läufe.

**Detached-Ausführung:** Der Hook startet sich selbst per `start_new_session=True` neu und kehrt in Millisekunden zurück — die Extraktion auf einem lokalen 24b-Modell dauert Minuten, länger als jedes vernünftige Hook-Timeout. Ohne das würde entweder das Session-Ende blockieren oder der Ingest mittendrin abgeschossen. Jeder Lauf wird in `.processed` unter `<session_id>:<transcript_size>` vermerkt, damit `PreCompact` und das spätere `SessionEnd` derselben Session beide verarbeitet werden (mit der session_id allein als Schlüssel ging alles nach der ersten Compaction still verloren).

**Context-Budget:** `MAX_TOTAL_CHARS` (45k) muss in den Context des llama-servers passen (`n_ctx=32768` beim 24b-Mistral, 45k Zeichen ≈ 16k Token) — zusammen mit System-Prompt und Antwort. Zu grosse Transcripts verlieren ihre **Mitte**, nie das Ende: Entscheidungen und Erkenntnisse stehen am Session-Ende; die erste USER-Message (die Aufgabenstellung) bleibt immer erhalten. Vor dem Hochsetzen `/props` am llama-server prüfen.

**Failure-Mode (md-Fallback + Catch-up):** Ist llama-server nicht erreichbar, geht die Session nicht verloren — eine heuristische Extraktion wird an `~/.claude/auto-memory/fallback.md` angehängt (via `@`-Import in `CLAUDE.md`, bleibt also im Kontext) und das Transcript in `pending.jsonl` vorgemerkt. Sobald llama-server wieder erreichbar ist, zieht `ai-rem catchup` (von den SessionStart- und PreCompact/SessionEnd-Hooks ausgeführt) die vorgemerkten Sessions sauber nach ai-rem nach und **leert das md**. Der Hook bricht nie `/compact` oder das Session-Ende; harte Fehler gehen nach `~/.claude/auto-memory/errors.log`.

**Config-Dir:** Alle Dateien in diesem Abschnitt liegen unter `$CLAUDE_CONFIG_DIR/auto-memory`, sonst `~/.claude/auto-memory` — Hook, Extraktor und SessionStart-Check leiten den Pfad identisch ab. Wer mit mehreren Profilen arbeitet (`CLAUDE_CONFIG_DIR=~/.claude-<profil>`), bekommt pro Profil ein eigenes Log-Verzeichnis; der `@`-Import der `fallback.md` in der jeweiligen `CLAUDE.md` muss dann auf dasselbe Profil zeigen.

**Sichtbarkeit:** Jeder erfolgreiche Lauf schreibt `~/.claude/auto-memory/last-run.json`; der SessionStart-Check zeigt daraus nur den Status `Auto-Memory ✓` — was zuletzt gespeichert wurde, steht in der Datei, nicht in der Statuszeile.

**Ausfallerkennung:** Weil der Hook bewusst still scheitert (rc=0, damit er weder `/compact` noch das Session-Ende bricht), blieb ein kaputtes Auto-Memory bisher unsichtbar — es lief hier einmal 7 Wochen lang tot. Der SessionStart-Check vergleicht jetzt die mtime von `last-run.json` gegen `errors.log` und meldet auf zwei Kanälen: `Auto-Memory ❌ gestört` in der Statuszeile plus die volle Diagnose (letzter Fehler, wahrscheinliche Ursache, Log-Pfad) als `additionalContext`, damit auch der Assistent es sieht und ansprechen kann. Drei Auslöser: **mehr als ein** Fehler seit dem letzten Erfolg, gar kein `last-run.json`, oder seit über 7 Tagen nichts gespeichert. Ein einzelner Fehlschlag wird nicht gemeldet: ein Router-Neustart oder Container-Rebuild erzeugt genau einen transienten Fehler, den der nächste Ingest wegräumt — eine Warnung, die bis zum nächsten zufällig erfolgreichen Session-Ende stehen bleibt, erzieht nur dazu, sie zu ignorieren.

**Konfigurations-Env:**
- `AI_REM_ENDPOINT` — MCP-URL (default `http://localhost:3456/mcp`)
- `AI_REM_LLAMA_URL` (Alt-Name: `AI_REM_OLLAMA_URL`) — **optionaler Override** der LLM-Basis-URL. Seit Server 1.7 holen Hook und CLI `llm_url` pro Lauf von `GET /api/client-config` (authentifiziert mit dem Geräte-Token); gesetztes Env hat Vorrang, dabei `AI_REM_LLAMA_URL` vor `AI_REM_OLLAMA_URL`; `ollama_url` aus `settings-template.json` ist nur noch der letzte Fallback für einen Server < 1.7 (OpenAI-kompatibel, `/v1` wird intern angehängt; default `http://mystorage.lan:11437` = LiteLLM-Router, der schlafende GPU-Hosts per Fallback abfängt); Modell via `AI_REM_LLM_MODEL` (default `private-general` = Modellgruppe am Router)
- `AI_REM_EXTRACT_THINKING` — `0` lässt Denkblöcke (Claude `thinking`, opencode `reasoning`) aus dem Text weg, der ans LLM geht (Default `1`). Geheimnisse werden nicht mechanisch maskiert, sondern per Promptregel im Extraktionssystem unterbunden: Werte für Passwörter, Token, Keys, private Schlüssel, IBANs und URL-Zugänge dürfen nicht ins JSON. Das ist eine Anweisung ans Modell, keine Garantie; der Router läuft im eigenen Haus, das Transcript verlässt es nicht
- `AI_REM_LLM_API_KEY` — **optionaler Override** des Router-Bearer-Tokens. Quelle ist `llm_api_key` aus `/api/client-config`, das der Server aus seinem eigenen Env `AI_REM_LLM_API_KEY` (bevorzugt) oder der setup-config nimmt; auf eine Workstation schreibt ihn nichts mehr (vor 1.7 legte das Setup ihn in `~/.claude/settings.json` → `env` ab — `ai-rem update` entfernt den Eintrag). Beidseitig leer = kein `Authorization`-Header (direkter llama-server ohne `--api-key`). Bitte einen Virtual Key mit Budget, **nicht** den Master-Key: der ist zugleich das Admin-UI-Passwort. Gegen einen Server < 1.7 läuft der SessionStart-Check ohne Key und sagt das auch (`Server < 1.7`), statt einen Router-Ausfall zu melden.
- Erreichbarkeits-Probe geht auf `/v1/models`, nicht `/health`: am LiteLLM-Router ist `/health` der Admin-Endpoint und feuert bei jedem Aufruf echte Testcalls gegen *alle* Modelle inklusive Kimi — bei jedem SessionStart bezahlter Traffic
- `AI_REM_CLI` — expliziter CLI-Pfad (sonst Discovery über bekannte Mount-Pfade und `$PATH`). Das Setup trägt hier `~/.local/share/ai-rem/bin/ai-rem` ein, die lokal installierte Kopie. Zeigt der Wert stattdessen in einen Clone auf einem Netzlaufwerk, bricht der Hook bei jedem Session-Ende still mit `ai-rem CLI not found` ab, sobald der Mount hängt — dann `/setup` erneut laufen lassen. Gehört in den `env`-Block von `~/.claude/settings.json`, damit Hooks ihn erben.

**Task-Abschluss:** Eine Erledigt-Meldung im Transcript schließt den gespeicherten `Task` über seinen exakten Namen, auch wenn das LLM die Meldung als `Decision`/`Solution` einordnet. Die Erledigt-Erkennung beachtet Verneinungen („noch nicht gemergt“ schließt nichts), und ein Merge öffnet einen `erledigt`-Task nie wieder.

---

## Session-Herkunft (cwd → Projekt + Kontext)

Projekt und Kontext einer Session werden **aus Arbeitsverzeichnis und git abgeleitet**, nicht vom LLM geraten (`lib/origin.py`, gemeinsam genutzt von CLI, Extraktor und SessionStart-Hook).

**Kontext**, der erste Treffer gewinnt:
1. Remote-Owner des Repos gegen die `git_accounts`-Regeln (`[{owner, emails[], context}]` in der [setup-config](configuration.de.md), ausgeliefert als `context_rules` über `/api/client-config`; Defaults `markusth-bi` → work, `markus7h` und `kaiguard` → private).
2. Die im Repo wirksame `git user.email` gegen `emails` einer Regel (Org-Repos).
3. Eine mit `ai-rem map-dir` gespeicherte Verzeichnis-Zuordnung (`Project` `extra.dirs`).
4. Sonst: nachfragen.

**Projekt:** der Repo-Name aus dem Remote (ein Worktree gehört zum Haupt-Repo), abgeglichen gegen `Project` `extra.repos`, dann `extra.dirs`-Präfixe, dann ein gleichnamiges Projekt. Ohne Repo und Zuordnung bleibt das Projekt offen.

**SessionStart:** `system-check.py` ermittelt die Herkunft in-process über `lib/origin.py` (Fallback: `ai-rem origin --cwd <cwd> --json`) und ergänzt `additionalContext` um einen Abschnitt `## Session-Herkunft` (welcher `context` bei `memory_add` zu setzen ist, zu welchem Projekt Tasks gehören). Ist die Herkunft unbekannt, fragt Claude **einmal** per `AskUserQuestion` mit Vorschlägen und legt die Antwort mit `ai-rem map-dir` ab. Das Home-Verzeichnis selbst und Temp-/Scratchpad-Verzeichnisse fragen nie.

**Extraktion:** Der Auto-Memory-Hook übergibt `--cwd`, das opencode-Plugin schreibt `cwd` in seinen Export, und `catchup` liest `cwd` aus dem Transcript. Der Extraktor taggt Entities dann mit dem abgeleiteten Kontext und hängt neue `Task`s per `TEIL_VON` an das Herkunftsprojekt. `Project`s aus der LLM-Ausgabe legt er nicht mehr an und überschreibt keine Projekt-Beschreibungen; nur das Herkunftsprojekt eines erkannten Repos wird bei Bedarf angelegt (mit `extra.repos`) bzw. um das Repo ergänzt.

---

## Nightly-Cleanup (nicht-destruktiv: archivieren statt löschen)

Ein Daemon-Thread im Container fährt täglich einen Wartungslauf innerhalb eines Zeitfensters (default 06:15–22:30 in `AI_REM_TZ`, default `Europe/Berlin`; konfigurierbar in der `/cleanup`-Web-UI). Er startet zu Fensterbeginn; ein durch Neustart verpasster Lauf wird später im selben Fenster nachgeholt. Er erkennt Dubletten und überholte Einträge (Heuristiken + llama-server, wenn erreichbar) und **archiviert** sie, statt zu löschen: Der Eintrag wird `archived` getaggt, optional komprimiert (Original in `extra.original_descr` gesichert) und via `DUPLIKAT_VON` / `VERALTET_DURCH` verlinkt. Archivierte Einträge sind aus `memory_get_context`/`search`/`list` standardmäßig ausgeblendet (Opt-in mit `include_archived=true`), bleiben aber für die Historie via `memory_get_relations` erreichbar. **`Preference`, gepinnte und bereits archivierte Einträge werden nie angefasst.** Jeder Lauf sichert zuerst; das Log ist in der `/cleanup`-Web-UI einsehbar.

**Task-Lebenszyklus.** `extra.status` wird beim Schreiben gegen das Enum `offen | laufend | blockiert | erledigt` normalisiert (Synonyme wie `done`, `abgeschlossen`, `merged`, `deployed` werden gemappt; nicht mappbarer Freitext landet in `extra.status_note`, der Task bleibt dann auf `laufend` sichtbar). Beim Wechsel nach `erledigt` merkt sich der Server `extra.done_at` - die Karenzzeit hängt daran und nicht an `updated_at`, das jedes `memory_add` neu setzt. Nach `CLEANUP_TASK_RETENTION_DAYS` (Default 14) archiviert der Nightly-Lauf den Task. Ein Erledigt-Marker, der nur im Beschreibungstext steht („ERLEDIGT: …"), archiviert **nie** von selbst, sondern erzeugt ein Pending-Item vom Typ `archive` in der Review-Queue; ein `Verwerfen` setzt `extra.done_marker_dismissed` und der Vorschlag kommt nicht wieder. Umgekehrt setzt `memory_archive` auf einem Task den Status auf `erledigt` mit, damit beide Achsen nicht auseinanderlaufen.

Mehrdeutige Fälle (und alles, wenn llama-server nachts down war) landen in einer Review-Queue. Eine nicht-leere Queue wird beim Session-Start nur als informativer Hinweis angezeigt (keine Auto-Ausführung). Abarbeiten auf zwei Wegen: **(a)** in der `/cleanup`-Web-UI, wo jedes Pending-Item beide Beschreibungen mit **Mergen/Archivieren** (anwenden) und **Verwerfen** (beide behalten) zeigt (`POST /api/cleanup/resolve`); oder **(b)** der Slash-Command `/memory-cleanup`, der die Einträge von Claude mit Urteil abarbeiten lässt. Beide nutzen dieselben nicht-destruktiven `memory_merge` / `memory_archive`-Operationen — nichts wird gelöscht.

### Veraltungs-Check (Infrastruktur-Fakten)

Derselbe Lauf sucht zusätzlich nach Einträgen, deren **Inhalt** verrottet ist — Netzwerk-Setup, Dienste, Geräte: IP-Adressen, `host:port`, Container- und Portlisten, Versionen. Drei Stufen, billig nach teuer: ein Regex-Vorfilter auf verderbliche Fakten im `descr`, dann das Prüf-Alter, dann ein llama-server-Urteil, ob der Eintrag überhaupt real veränderliche Fakten behauptet (Konzept- und Konventionswissen fällt raus).

**Nie automatisch:** Verdachtsfälle landen ausschließlich als Pending-Item vom Typ `verify` in der Review-Queue — mit den Buttons **Passt noch** (geprüft, alles aktuell) und **Verwerfen**. Über `/memory-cleanup` gilt: live prüfen (`ssh`, `docker ps`, Port-Check) und bei Abweichung korrigieren; was nicht geprüft werden kann, bleibt in der Queue und wird dem User vorgelegt.

Das Prüf-Alter ist bewusst **nicht** `updated_at`: jedes `memory_add` setzt das neu, auch wenn nur ein Nebensatz ergänzt wurde — „zuletzt geschrieben" ist nicht „zuletzt gegen die Realität geprüft". Gezählt wird ab dem jüngsten Datum aus `extra`: `verify_checked` (setzt der Check selbst), sonst den gewachsenen Bestands-Markern `geprueft_am`, `verifiziert_am`, `korrigiert_am`, `erhoben_am`, `gemessen_am`; erst wenn keiner davon existiert, zählt `updated_at`. `verify_checked` wird bei jedem Ausgang gesetzt (LLM sagt „aktuell", User klickt „Passt noch" oder verwirft) und wirkt als Cooldown — ohne ihn stünde derselbe Eintrag jede Nacht wieder in der Queue. Einträge, deren `descr` mit `VERALTET` beginnt, werden übersprungen.

- `CLEANUP_VERIFY_AFTER_DAYS` — Prüf-Alter, ab dem ein Eintrag vorgeschlagen wird (Default `90`)
- `CLEANUP_VERIFY_MAX_PER_RUN` — Kandidaten pro Nacht, ältester zuerst (Default `5`; hält Queue und LLM-Last klein)

> **LLM-Erreichbarkeit:** Der nächtliche Judge braucht einen erreichbaren Endpoint unter `AI_REM_OLLAMA_URL`; das beurteilende Modell kommt aus `CLEANUP_LLM_MODEL` (default `private-general`). In der mitgelieferten `docker-compose.yml` ist der Default `http://mystorage.lan:11437` (pro Deployment via `.env` überschreibbar). Ist es nicht gesetzt/erreichbar, läuft der Cleanup trotzdem, schiebt aber jedes mehrdeutige Paar in die Review-Queue statt es automatisch zu beurteilen (`ollama_used=false` im Lauf-Log).
>
> **Cleanup-Fenster und Schlafzeitplan:** Der Lauf zieht am Ende auch die fehlenden Embedding-Vektoren nach (`EMBED_URL`). Liegen llama-server oder Embedding-Dienst auf einem Host, der nachts schläft, muss das Fenster in dessen Wachzeit liegen — sonst laufen beide ins Leere: der Judge stumm (`ollama_used=false`), der Backfill mit `No route to host`. Als Sicherheitsnetz wartet der Lauf, solange das LLM nicht erreichbar ist (Retry alle 15 min), und startet ohne es erst in den letzten 30 Minuten des Fensters. `embed_pending` in `/api/status` holt der stündliche Reconcile (`EMBED_RECONCILE_SEC`) zwar ohnehin wieder ein, der Judge aber läuft nur einmal am Tag.

---

## Plan-Speicherung (ExitPlanMode → ai-rem)

Ein `PostToolUse`-Hook auf `ExitPlanMode` (`hooks/save-plan.py`) speichert jeden finalisierten Plan als **offenen `Task`** in ai-rem — so werden Pläne eine zentrale, maschinenübergreifende Liste statt nur Slug-Dateien unter `~/.claude/plans/`. Der SessionStart-Hook `system-check.py` zeigt diese offenen `Task`s (inkl. Pläne) automatisch an — eine neue Session startet direkt mit der Liste; alternativ *„gibt es offene Pläne?"* fragen und auswählen.

**Felder** kommen aus einem kleinen Frontmatter-Block, den Claude oben in jede Plan-Datei schreibt (kein Raten aus dem Fließtext):

```
---
name: "Plan: <Titel>"
description: "<ein kurzer Satz>"
status: offen
---
```

Der Hook liest das Frontmatter der zuletzt geänderten Plan-Datei und upsertet via `memory_add` (`type: Task`, `extra.kind=plan`, `extra.plan_file`, `extra.status`). Upsert über `name` → keine Dubletten; `status` und `created` werden nur beim Anlegen gesetzt, eine Plan-Revision öffnet einen erledigten Plan-Task also nicht wieder (ein explizites `status` im Frontmatter gilt weiterhin). Erledigt wird ein Plan über den Status - `memory_add(name, "Task", extra={"status": "erledigt"})`, in der CLI `ai-rem close <name>`, in der `/tasks`-UI der Erledigt-Knopf; archiviert wird er danach vom Nightly-Lauf. Der Status liegt zentral in ai-rem (cross-machine). Fail-silent: blockiert nie `ExitPlanMode`.

**Installation:** wird vom Client-Setup automatisch deployt — `install_hooks()` holt `save-plan.py` nach `~/.claude/hooks/` (chmod +x) und registriert den `PostToolUse: ExitPlanMode`-Hook in `~/.claude/settings.json`. Kein manueller Schritt (der Datei-Header dokumentiert die Standalone-Installation als Referenz).

---

## Vault-Secret-Erinnerung (Auth-Fehler → Vault)

Ein `PostToolUse`-Hook auf `Bash` (`hooks/vault-secret-reminder.py`, Timeout 5) prüft die Ausgabe jedes Bash-Befehls auf Auth-/Credential-Fehler, damit der Agent zu mykeyvault greift, statt den User um ein interaktives Login zu bitten. Anlass war ein abgelaufenes GitHub-PAT, das den Agenten dazu brachte, den User um `gh auth login` zu bitten — obwohl das passende PAT im Vault lag und sofort funktioniert hätte.

**Patterns:** Ein Regex prüft die Befehlsausgabe auf Anzeichen eines Auth-Fehlers — u. a. `HTTP 401`, `401 Unauthorized`, `403 Forbidden`, `gh auth login`, `Permission denied (publickey)`, `Bad credentials`, `invalid token`, `token expired`, `could not read Username`. Der Ausgabetext wird defensiv aus `tool_response`/`tool_output` gelesen (Feldname und Form variieren je Version: reiner String, Dict mit `stdout`/`stderr`, oder Liste).

**Bei einem Treffer** injiziert er per `additionalContext` eine Erinnerung: das Secret aus dem Vault holen (mykeyvault — `vault_list_items` zum Finden, `vault_run_with_secret` injiziert es wertblind als Env-Var, `vault_run_with_secret_file` für SSH-Keys/PEM-Dateien) statt den User um Token, Passwort oder interaktives Login zu bitten. Erst wenn im Vault nichts Passendes liegt, den User fragen.

**Anzeige-Befehle** (`git diff/log/show/blame`, `gh … view/diff/list`, `grep`, `cat`, …) sind ausgenommen — dort ist ein Auth-Muster fast immer zitierter Text, kein echter Fehler. Nur der *führende* Befehl zählt: `gh api … | tail -2` ist ein echter Aufruf, dessen Ausgabe bloß gekürzt wird, und darf die Erinnerung nicht verlieren.

**Fail-silent:** blockiert nie einen Bash-Aufruf. Ein False Positive kostet eine überflüssige Kontextzeile, ein verpasster Vault-Griff kostet eine vermeidbare Rückfrage an den User. Ein eingebauter Selbsttest ist über `python3 hooks/vault-secret-reminder.py --selftest` verfügbar.

**Installation:** wird vom Client-Setup automatisch deployt wie die anderen Hooks — `install_hooks()` holt `vault-secret-reminder.py` nach `~/.claude/hooks/` (chmod +x) und registriert den `PostToolUse: Bash`-Hook in `~/.claude/settings.json` — aber nur, wenn mykeyvault in `~/.claude.json` registriert oder als Plugin aktiv ist. In einem Nur-ai-rem-Setup wird der Hook nicht deployt und ein Eintrag aus einem früheren Lauf ausgetragen, weil sein Rat auf einen Vault zeigen würde, den es nicht gibt.

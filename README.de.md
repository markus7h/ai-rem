# ai-rem — Knowledge Graph Memory für KI-Coding-Agenten

> Diese Dokumentation bezieht sich auf **[v1.24.2](https://github.com/markus7h/ai-rem/releases/tag/v1.24.2)**.
> Die englische [README.md](README.md) ist die kanonische, ausführlichste Referenz.
> **v1.0.0 ersetzt das archivierte [Kuzu](https://github.com/kuzudb/kuzu) durch
> [LadybugDB](https://github.com/LadybugDB/ladybug).** Die Dateiformate sind **nicht**
> kompatibel: ein Upgrade von v0.8.x läuft über `scripts/migrate.py` — siehe
> [Upgrade von v0.8.x (Kuzu)](#upgrade-von-v08x-kuzu). Neuinstallationen sind nicht betroffen.

> Release-Notes werden im [CHANGELOG.md](CHANGELOG.md) gepflegt und bei jedem Tag in die [GitHub Releases](https://github.com/markus7h/ai-rem/releases) und die Docker-Hub-Beschreibung veröffentlicht; frühe Versionen (≤ v0.1.5) sind in [docs/release-history.md](docs/release-history.md) archiviert.
>
> `main` ist geschützt: Änderungen nur per PR mit grünen Pflicht-Checks (`lint-compile`, `tests`, `image-smoke`), mergen darf nur der Repo-Admin. Dependabot-Updates werden deshalb von Hand gemergt.

**ai-rem** ist ein persistentes Langzeit-Gedächtnis für KI-Coding-Agenten — **Claude Code**, **opencode** und jedes andere MCP-fähige Frontend (Codex, Gemini CLI, Cursor …) —, das als MCP-Server auf dem Heimserver läuft. Alle Frontends teilen sich denselben Graph: Was ein Agent lernt, weiß der nächste.
Statische Memory-Dateien wie `CLAUDE.md` liegen vollständig im Kontext und sind an einzelne Projekte und Rechner gebunden. ai-rem geht effizienter vor: relevante Informationen – offene Tasks, getroffene Entscheidungen, gelöste Probleme, Projekte, genutzte Tools – liegen in einem Knowledge Graph auf dem Heimserver, werden gezielt statt komplett geladen und sind rechnerunabhängig von jeder Maschine aus verfügbar.

Docker Hub: `docker pull magic3arkus/ai-rem`

---

## Was ist ai-rem?

**ai-rem** ist der MCP-Server, der den Knowledge Graph bereitstellt. Er läuft als Docker Container auf dem Heimserver (`<SERVER_IP>`, Port konfigurierbar, Standard `3456`) und ist damit immer verfügbar, solange der Server läuft.

Technisch:
- **[FastMCP](https://gofastmcp.com)** — Python MCP-Server-Framework, HTTP-Transport (Streamable HTTP)
- **[LadybugDB](https://github.com/LadybugDB/ladybug)** — embedded Graph-Datenbank (kein separater DB-Container nötig)
- Daten liegen persistent in `./data/kg.db` (konfigurierbar via `KG_DATA_PATH`)
- Backups werden in `./backups/` gespeichert (konfigurierbar via `KG_BACKUP_PATH`)

---

## Wie es funktioniert

Der Agent lädt beim Sitzungsstart via `memory_get_context()` den relevanten Kontext aus dem Graph und speichert neue Erkenntnisse proaktiv mit `memory_add` / `memory_relate`. Der Graph hält typisierte **Entities** — `Person · Project · Task · Tool · Problem · Solution · Decision · Preference · Topic` — und **Relations** dazwischen. Die Typliste ist fest: `memory_add` lehnt jeden anderen Typ ab. `Task` und `Preference` haben eigene Ansichten (Kontext, `/prefs`) und erscheinen nie im Graph. Jede Entity kann ein `context`-Tag tragen (`work` / `intern` / global; der frühere Name `private` wird weiter angenommen), sodass Arbeits- und internes Wissen pro Repo getrennt bleiben.

**Projektkontext.** Der Arbeitskontext eines Projekts — lokales Dev-Verzeichnis, Deploy-Verzeichnis/-Host, relevante Skills und projektspezifische Regeln — liegt im `extra` einer `Project`-Entity. Schreiben mit `memory_set_project_context(...)` (feldweises Merge, d. h. `skills` später ergänzen ohne `dev_dir`/`rules` zu verlieren), in einem Aufruf vollständig laden mit `memory_project_context(name)` — ungekürzter Record plus alle verknüpften Entities. Damit lässt sich eine Sitzung „im Kontext von Projekt X" starten.

```jsonc
// extra-Schema (alle Felder optional)
{ "status": "aktiv", "dev_dir": "...", "repo": "...", "deploy_dir": "...",
  "deploy_host": "...", "deploy_cmd": "...", "skills": [...], "rules": [...] }
```

→ **[MCP-Funktionsreferenz](docs/mcp-functions.md)** — alle `memory_*`-Tools (und die Begleit-MCPs) mit Signaturen und Workflows.

---

## Token-Ersparnis

ai-rem **lädt bedarfsweise** nur den relevanten Subgraph, statt alles über die ganze Session in der `CLAUDE.md` mitzuschleppen. Die Last pro Session bleibt nahezu konstant (~1–3k Token), egal wie stark der Graph wächst. Bei ~4,3 Sessions/Tag ergibt das **~0,7 Mio Token/Monat gespart** — grob **3 volle 200k-Kontextfenster** —, und die Ersparnis *steigt*, je größer der Graph wird, weil ai-rems Kosten flach bleiben, während ein „alles in der `CLAUDE.md`"-Ansatz linear skaliert.

→ **[Vollständige Methodik, Messungen und Bandbreiten](docs/token-savings.de.md)**

---

## Web UI

| URL | Funktion |
|---|---|
| `/` | Leitet auf `/ui` weiter — das Logo in der Navigation verlinkt hierher, und im Browser ist es der natürliche Einstieg |
| `/ui` | Dashboard: Entity-/Relationen-Zähler, kg.db-Größe beim Start, Backup-Verwaltung: manuell, Schedule, Download, Restore (Export v2 erhält `pinned`/`sort_order`/`archived`); zusätzlich OKF-Bundle-Import |
| `/browse` | Interaktiver Inhalts-Browser: Suche und Typ-Filter, archivierte ein-/ausblenden, Eintrag aufklappen für Beschreibung, Extra und Relationen; importierte Einträge sind gebadged; die Liste lädt 20 Einträge auf einmal. Jeder eingeloggte Nutzer sieht geteiltes Wissen plus die eigenen Einträge — persönliche Einträge anderer Nutzer (Task, Preference, `personal: true`) filtert `/api/graph` heraus; den OKF-Export-Link gibt es nur für Admins |
| `/tasks` | Task-Liste: Status und Projekt pro Zeile, Filter „nur offene" (default an), archivierte ein-/ausblenden, Suche über Name, Beschreibung und Projekt; Task direkt archivieren — er verlässt den Session-Kontext, bleibt aber in der DB. Seitenweise in 20er-Schritten. |
| `/graph` | Node-Link-Visualisierung (vis-network): Knoten nach Typ eingefärbt, Kanten mit Relationsnamen; Filter nach Kontext (work / intern / global) und Typ-Toggle über die Legende; Physik- und Archiv-Toggle; „Fokus auf Auswahl" fixiert den angeklickten Knoten samt Nachbarn bis zur einstellbaren Distanz (1, 2 … n; Einfachklick zeigt Info, Doppelklick setzt den Anker um); Stichwort-Feld wählt einen Kontext: Treffer in Name/Beschreibung samt Nachbarn bis zur selben Distanz; zeigt standardmäßig 500 Knoten (Treffer zuerst), über „max. Knoten" in 500er-Schritten erhöhbar; Knoten ohne Verbindung sind standardmäßig ausgeblendet, auch Stichwort-Treffer (Schalter „ohne Verbindung zeigen“). Für jeden eingeloggten Nutzer auf dem gefilterten `/api/graph` — ohne persönliche Einträge anderer Nutzer |
| `/prefs` | Preferences-Manager: pin, Context, Reihenfolge, löschen. Eine Preference ist ein **Bereich**, der ihre nummerierten Wünsche sammelt; neue Bereiche entstehen nur hier (ein Vorschlag des Agenten braucht deine Freigabe), archivierte sind gedimmt, gebadged und stehen unter einer Trennzeile. |
| `/users` | Nutzer und Gerätetokens (nur Admin): Karten für Nutzer, Tokens und Admins, Suche über Nutzer und Gerät, einzelne Tokens oder alle Tokens eines Nutzers direkt widerrufen |
| `/cleanup` | Nightly-Cleanup: Konfiguration, manueller Lauf, Pending-Reviews, Lauf-Log; plus Archiv-Purge (archivierte Einträge endgültig löschen, optional die letzten *X* Tage behalten) |
| `/logs` | Server-Log ohne Shell-Zugang: Level-Filter, Substring-Suche, optionales Auto-Refresh alle 5s, Download als Text. Gespeist aus einem In-Memory-Ringpuffer (letzte `AI_REM_LOG_RING` Zeilen, Default 500) — reicht also nur bis zum letzten Container-Neustart. Bearer-Tokens werden maskiert. |
| `/install` | Client-Setup-Befehle pro Plattform (bash / PowerShell) mit Kopier-Buttons, inkl. Schritt-für-Schritt-SSH-Key-Anleitung — public, fürs Onboarding neuer Maschinen |

Jede Seite zeigt die laufende Server-Version in der Navigation. Alle Seiten teilen die linke Seitenspalte mit allen Bereichen; `/users` ist wie `/logs` nur für den Admin.

**Interop (OKF).** ai-rem spricht das [Open Knowledge Format](https://cloud.google.com/blog/products/data-analytics/how-the-open-knowledge-format-can-improve-data-sharing/) v0.1: `/export/okf` lädt den ganzen Graph als Markdown+YAML-Bundle (ZIP), `/api/import/okf` liest eines wieder ein. Eigene Exporte tragen `source: ai-rem` (Round-Trip bleibt ungetaggt), Fremd-Einträge werden als `imported` markiert und beim Import für die semantische Suche indexiert.

---

## Unterstützte Frontends

| | Claude Code | opencode | Andere MCP-Frontends (Codex, Gemini CLI, Cursor …) |
|---|---|---|---|
| MCP-Tools + Server-Instruktionen | ✓ | ✓ | ✓ |
| Kontext beim Sitzungsstart | SessionStart-Hook | `AGENTS.md`-Pointer | `AGENTS.md`/`GEMINI.md`-Pointer (Snippet) |
| Auto-Memory aus Transcripts | `PreCompact`/`SessionEnd`-Hook | Plugin (`session.idle`/`session.compacted`) | — |
| Slash-Commands | ✓ | ✓ (ohne `/migrate-claude-md`) | — |
| Eingerichtet von | `ai-rem install --client claude` | `ai-rem install --client opencode` | `ai-rem install --client generic` (nur Snippets) |

Jeder neue Eintrag hält in `extra.client` fest, welches Frontend ihn angelegt hat (`claude-code`, `opencode`, `ai-rem-cli`, …).

## Automatisierung (Hooks)

Vier Claude-Code-Hooks — alle vom Client-Setup deployt — halten den Graph befüllt und sauber (opencode bekommt den Auto-Memory-Teil als Plugin):

- **Auto-Memory** — ein `PreCompact`/`SessionEnd`-Hook extrahiert strukturierte Entities/Relations aus jedem Transcript via OpenAI-kompatiblem LLM-Endpoint (`AI_REM_LLAMA_URL`, per Default ein LiteLLM-Router statt eines einzelnen GPU-Hosts), mit md-Fallback + Catch-up, wenn er down ist. Er läuft detached (die Extraktion dauert Minuten) und meldet beim nächsten Sessionstart, wenn er gestört ist. Der Extraktions-Prompt verbietet Geheimnis-Werte (Passwörter, Token, Keys, private Schlüssel, IBANs, URL-Zugänge) in dem, was gespeichert wird; `AI_REM_EXTRACT_THINKING=0` hält Denkblocke aus dem Text heraus, der ans Modell geht. Das Setup legt die CLI nach `~/.local/share/ai-rem/bin/ai-rem` und richtet `AI_REM_CLI` darauf aus — der Hook hängt damit nicht daran, wohin das Repo geklont wurde. `~/.local/bin/ai-rem` verlinkt auf dieselbe Kopie, damit `ai-rem` in der Shell als normaler Befehl verfügbar ist.
- **Nightly-Cleanup** — ein Daemon dedupliziert/archiviert überholte Einträge **nicht-destruktiv** (archivieren statt löschen; `Preference`/gepinnt unangetastet) und schiebt Mehrdeutiges in eine Review-Queue. Erledigte Tasks werden 14 Tage, nachdem `extra.status` auf `erledigt` stand, archiviert (der Status wird gegen das Enum `offen | laufend | blockiert | erledigt` normalisiert, gängige Synonyme gemappt, nicht mappbarer Freitext bleibt in `extra.status_note`). Ein Erledigt-Marker, der nur im Beschreibungstext steht („ERLEDIGT: …", „PR #225 gemergt", „wurde geprüft"), archiviert nie von selbst - er landet in der Review-Queue, ebenso jeder offene Task, der 30 Tage unverändert blieb (`CLEANUP_TASK_STALE_DAYS`). Dazu ein **Veraltungs-Check**, der Einträge mit verderblichen Infrastruktur-Fakten (IPs, Ports, Dienste, Geräte) zur Realitäts-Prüfung vorlegt — nie automatisch.
- **Task → Projekt** — ein neuer Task ohne Projekt-Kante wird einem Projekt zugeordnet (`TEIL_VON`), wenn genau ein aktives Projekt per Keyword passt (`extra.keywords`; Projekte ohne Keywords nehmen nicht teil). Mehrere Treffer → keine Zuordnung. `ai-rem project-keywords <Projekt> "kw1,kw2"` setzt die Keywords, `ai-rem link-projects [--dry-run]` ordnet Bestands-Tasks nach. Angelegt werden Tasks nur on-demand (siehe unten), das Verknüpfen passiert bei diesen Schreibvorgängen.
- **Session-Herkunft** — Kontext und Projekt kommen aus cwd/git der Session statt vom Modell geraten: Remote-Owner (`git_accounts` in `setup-config.json`) → `git user.email` des Repos → gespeicherte Verzeichnis-Zuordnung; Projekt = Repo-Name (Worktrees → Haupt-Repo). Ohne Treffer fragt der SessionStart-Hook einmal nach und speichert die Antwort per `ai-rem map-dir`; `ai-rem origin --cwd <dir>` zeigt, was gilt. Der Extractor nutzt diesen Kontext für neue Einträge und hängt jeden Task per `TEIL_VON` an das Herkunftsprojekt.
- **Preference-Bereiche** — eine Preference ist ein Bereich (`Regeln: Git & GitHub`) und sammelt ihre Wünsche als nummerierte Punkte. Ein Agent hängt einen Wunsch an (`memory_add(name='<bestehender Bereich>', type='Preference', extra={'add_wish': '…'})`) und schreibt den Text nie um; ein Name, der kein aktiver Bereich ist, landet als Vorschlag und sonst nichts — freigeben (oder einen Bereich anlegen) ist ein Klick in `/prefs`, gedeckelt von `AI_REM_PREF_MAX`. Der Transcript-Extraktor gibt gar keine Preferences mehr aus.
- **Tasks nur on-demand** — nichts legt Tasks von selbst an: weder der Transcript-Extraktor noch ein Plan-Hook. Pläne bleiben Dateien, ein Task entsteht nur, wenn du es sagst (`memory_add`, `ai-rem add`, `/tasks`-UI). Bestehende Tasks schließt der Extraktor weiterhin, wenn das Transcript den Abschluss meldet. Ein neuer Task mit GitHub-Issue-URL wird abgelehnt: das Issue ist die einzige Quelle.
- **Vault-Secret-Erinnerung** — ein `PostToolUse`-Hook durchsucht die Bash-Ausgabe nach Auth-/Credential-Fehlern und injiziert eine Erinnerung, das passende Secret via mykeyvault aus dem Vault zu holen, statt den User nach Token oder Passwort zu fragen — fail-silent, blockiert also nie einen Befehl.

→ **[Hooks & Automatisierung im Detail](docs/hooks-and-automation.de.md)**

> **Hinweis:** Tasks und Preferences werden nur noch manuell angelegt. Installationen, in denen der Extraktor vorher lief, tragen meist automatisch erzeugte Tasks und Regeln mit sich: einmal aufräumen (`/memory-cleanup`, `/tasks`- und `/prefs`-UI) und Preferences zu wenigen Bereichen zusammenfassen. Ein bereinigtes Beispiel eines solchen Sets, mit Import-Anleitung für eine andere ai-rem-Instanz, liegt unter [docs/ai-rem-preferences-export-sample.md](docs/ai-rem-preferences-export-sample.md).

---

## Voraussetzungen

- Docker auf dem Zielserver
- **Python 3** auf dem Client-Rechner (Setup, CLI und Hooks laufen auf Python), dazu mindestens ein Frontend: Claude Code, opencode oder ein anderer MCP-Client
- Netzwerkzugang zu `<SERVER_IP>:<PORT>`
- Optional (nur für den tools-Begleit-MCP): git, Node.js ≥ 18 inkl. npm

Das Image enthält weder einen Compiler noch `pip` — jede Abhängigkeit kommt als fertiges
Wheel, zur Laufzeit wird nichts nachinstalliert. Das entfernt rund 460 CVEs, die der
Toolchain-Layer mitschleppte. Falls doch mal `pip` im Container gebraucht wird:
`python -m ensurepip`.

---

## Konfiguration

Umgebungsvariablen werden aus einer `.env`-Datei im Compose-Verzeichnis geladen:

```env
AI_REM_API_TOKEN=...                     # PFLICHT — API-Token (fail-closed, siehe Authentifizierung)
AI_REM_ADMIN_USER=markus                 # Nutzername des AI_REM_API_TOKEN-Inhabers (Admin); siehe Mehrere Nutzer
KG_PUBLIC_URL=http://<SERVER_IP>:3456   # Öffentliche URL des Servers
AI_REM_OAUTH_ISSUER=                     # optional: OIDC-Issuer eines externen IdP → OAuth (siehe Authentifizierung)
PORT=3456                                # TCP-Port (Standard: 3456)
HOST=::                                  # Bind-Adresse (Standard: ::) — dual-stack Socket, IPv6 und der published IPv4-Port funktionieren beide; 0.0.0.0 für reines IPv4
LADYBUG_DB_PATH=/data/kg.db                 # Pfad zur Datenbank
BACKUP_DIR=/backups                      # Pfad für Backup-Dateien
MAX_BACKUPS=10                           # Maximale Anzahl aufbewahrter Backups
AI_REM_BACKUP_KEY=...                     # Optional — Backups verschlüsseln (AES-256-GCM); leer = Klartext
LADYBUG_POOL_SIZE=4                         # Connection-Pool-Größe
LADYBUG_BUFFER_POOL_SIZE_MB=256          # Buffer-Pool in MiB (0 = Default: 80% Host-RAM)
LADYBUG_WAL_CHECKPOINT_MB=2              # WAL selbst mergen ab dieser Größe (0/leer = aus)
AI_REM_WAL_CHECKPOINT_IDLE_S=300         # ...und sobald sie so lange ruht (0 = aus)
KG_REBUILD_MB=2048                       # kg.db beim nächsten Start kompaktieren ab dieser Größe (es gibt kein VACUUM)
EMBED_BACKFILL_PORTION=300               # Vektoren je Datenbank-Session
EMBED_RECONCILE_SEC=3600                 # so oft zieht der Server fehlende Vektoren nach (0 = nur Start/Nightly)
KG_MAX_MB=4096                           # darüber schreibt der Embedding-Backfill gar nicht mehr
KG_MIN_FREE_MB=1024                      # so viel Plattenplatz muss für einen Backfill frei sein
AI_REM_LOG_RING=500                      # Zeilen Server-Log, die für /logs im RAM gehalten werden
EMBED_URL=                               # Leer = Embeddings im Container; gesetzt = OpenAI-kompatible /v1/embeddings-URL eines externen Dienstes
EMBED_HTTP_MODEL=embed                   # Modellname, der an EMBED_URL geschickt wird
# Modellwahl der drei KI-Einsatzpunkte (Extraktion / Nightly-Cleanup / Embeddings):
# über den "models"-Block in setup-config.json (Web-UI /models) oder die Env-Variablen
# AI_REM_LLM_MODEL / CLEANUP_LLM_MODEL / EMBED_HTTP_MODEL — Env gewinnt; an Clients via /api/client-config verteilt.
EMBED_THRESHOLD=                         # Cosine-Schwelle; leer = Default je Backend (0.45 in-process, 0.50 extern)
EMBED_QUERY_PREFIX=                      # Präfix vor Suchanfragen ("\n" = Zeilenumbruch), z. B. für harrier
EMBED_PASSAGE_PREFIX=                    # Präfix vor gespeicherten Texten; bei den meisten Modellen leer
EMBED_MAX_CHARS=2000                     # Text vor dem Embedden kappen (llama.cpp lehnt zu lange Eingaben ab, statt zu kürzen)
AI_REM_TAG=latest-slim                   # Default: latest-slim vom Docker Hub (deploy.sh = `compose pull`). Andere Tags sind die manuelle Ausnahme fuer lokale Builds (DEPLOY_BUILD=1)
EMBED_BACKEND=local                      # Nur beim lokalen Bauen (deploy.sh mit DEPLOY_BUILD=1): muss zum Tag passen (external = -slim)
MEM_LIMIT=1536m                          # Speicherlimit des Containers; ohne Modell genügen 512m
```

### Embeddings: im Container oder extern

Die semantische Suche braucht Vektoren. Standardmäßig entstehen sie **im Container**
(fastembed/MiniLM, Modell ist ins Image gebacken) — es muss nichts weiter laufen. Wird
`EMBED_URL` auf einen OpenAI-kompatiblen Endpoint gesetzt (z. B. ein llama.cpp-Server
mit `bge-m3`), wandert die Rechenarbeit nach außen und das `-slim`-Image wird nutzbar,
das ohne fastembed und Modell kommt (413 MB → 162 MB).

In beiden Fällen sucht ai-rem **hybrid**: Substring-Treffer (lokal berechnet) und
semantische Treffer werden per Reciprocal-Rank-Fusion verschmolzen — Einträge, die
mehrere Signale bestätigen, stehen vorn, Name-Treffer schlagen Beschreibungs-Treffer.
Ist der externe Endpoint nicht erreichbar, werden Einträge ohne Vektor gespeichert und
die Suche funktioniert lexikalisch weiter — der Backfill holt die fehlenden Vektoren
nach, beim Start, stündlich (`EMBED_RECONCILE_SEC`) und am Ende des Nightly-Laufs.

Vektoren zweier Modelle sind nicht vergleichbar. ai-rem merkt sich, welches Modell sie
gerechnet hat (`kg.db.embed-model.json` neben der Datenbank), und rechnet beim nächsten
Backfill **alle** Vektoren neu, sobald sich die Dimension oder dieses Modell ändert, ohne
manuelle Migration, in beide Richtungen. Als Modell gilt, was der Endpoint im
Antwort-Header `x-litellm-model-name` meldet (LiteLLM-Router). So fällt ein Modellwechsel
hinter einem neutralen Gruppennamen auch bei gleicher Dimension auf; ohne diesen Header
zählt der konfigurierte Modellname (`EMBED_HTTP_MODEL`, in-process `EMBED_MODEL`).

**Beispiel `harrier-oss-v1-270m`** (640 Dimensionen, z. B. per llama.cpp hinter einem
Router): Suchanfragen brauchen eine Anweisung, gespeicherte Texte keine.

```bash
EMBED_HTTP_MODEL=<Gruppe oder Modellname>
EMBED_QUERY_PREFIX="Instruct: Given a question, retrieve memory entries (notes, decisions, solutions, references) that answer it\nQuery: "
EMBED_THRESHOLD=0.58
```

Die Anführungszeichen schützen das Leerzeichen am Ende. `\n` wird beim Start zum echten Zeilenumbruch. Die Kosinuswerte verteilen sich anders
als bei `bge-m3`; 0,58 ist an einem echten Bestand kalibriert (umformulierte Fragen:
richtige Treffer ab 0,56, je Anfrage etwa so viele semantische Kandidaten wie `bge-m3`
bei 0,50), am eigenen Bestand nachprüfen. Der Präfix zählt in `EMBED_MAX_CHARS` mit, sehr
lange Anfragen werden also etwas früher gekappt. Plan und Messwerte:
[`docs/superpowers/plans/2026-12-09-embed-harrier.md`](docs/superpowers/plans/2026-12-09-embed-harrier.md).

> **Hinweis (Speicher):** Ohne `LADYBUG_BUFFER_POOL_SIZE_MB` dimensioniert die Datenbank
> ihren Buffer-Pool auf ~80 % des **Host**-RAMs und ignoriert das Container-`mem_limit`.
> Der Normalbetrieb braucht bei dieser DB nur ~32 MB, daher genügen 256 MiB — auch mit
> den 1024-dimensionalen Vektoren eines externen Backends. `LADYBUG_WAL_CHECKPOINT_MB`
> hält die WAL klein (periodisch + beim Shutdown), damit das Öffnen der Datenbank nie
> eine teure Recovery auslöst.

### Upgrade von v0.8.x (Kuzu)

Die Dateiformate sind nicht kompatibel — LadybugDB weist eine Kuzu-`kg.db` ab.
`scripts/migrate.py` liegt im Image und zieht den Graphen über einen JSON-Dump um, der
nebenbei den angesammelten Kuzu-Ballast abwirft. Embeddings stecken nicht im Dump; die
neue Instanz rechnet sie beim Import neu.

```bash
docker run --rm --entrypoint cat magic3arkus/ai-rem:latest /app/scripts/migrate.py > migrate.py
export AI_REM_API_TOKEN=$(ai-rem token)

python3 migrate.py export --url http://localhost:3456 --out dump.json   # alte Instanz läuft noch
docker compose down && mv /pfad/zum/volume/kg.db /pfad/zum/volume/kg.db.kuzu-alt
docker compose up -d                                                    # neues Image
python3 migrate.py import --url http://localhost:3456 --in dump.json
```

`kg.db.kuzu-alt` erst löschen, wenn `/api/status` die erwartete Zahl an Entities zeigt —
diese Datei ist der einzige Rückweg.

### Datenbankgröße: warum kg.db klein bleibt

Bis v0.8.32 lief ai-rem auf Kuzu, das beim Überschreiben von Properties **keinen Speicher
zurückgab**: ein Checkpoint schrieb die betroffene Spalte neu und ließ die alte Fassung in
der Datei liegen, ein `VACUUM` gab es nicht. Am härtesten traf das den Embedding-Backfill,
und ein Crash-Loop machte daraus eine Katastrophe — am 03.09.2026 wuchs kg.db über
264 Neustarts von ~680 MB auf 27 GB und füllte die Partition samt Nachbar-Containern.

[LadybugDB](https://github.com/LadybugDB/ladybug), der gepflegte Fork, auf den ai-rem mit
v0.9.0 gewechselt ist, verhält sich anders. Dieselbe Messung, 1342 Vektoren mit
1024 Dimensionen:

| | Kuzu 0.11.3 | LadybugDB 0.20.2 |
|---|---|---|
| überlebende Vektoren | **0 / 1342** (`buffer pool is full`) | **1342 / 1342** |
| Dateigröße | 771 MB | **40 MB** |

Auch wiederholtes Überschreiben derselben Property lässt die Datei nicht mehr wachsen.
Die Schutzmaßnahmen aus der Kuzu-Zeit bleiben vorerst bestehen — sie greifen nur nicht
mehr:

- **`KG_MAX_MB` / `KG_MIN_FREE_MB`**: der Backfill schreibt nicht mehr, sobald die DB zu
  groß oder die Platte zu voll ist. Vektoren sind abgeleitete Daten — die Suche läuft mit
  dem weiter, was gespeichert ist, notfalls lexikalisch.
- **`KG_REBUILD_MB`**: überschreitet kg.db diese Größe beim Start, kompaktiert der Server
  selbst (Dump → frische DB → Import). Der Dump landet vorher als reguläres Backup im
  `BACKUP_DIR`; schlägt er fehl, bleibt die alte DB unangetastet.

Die aktuelle Größe steht als `db_mb` in `/api/status`, zusammen mit beiden Schwellen und
`db_start_mb` — der Größe, mit der der Dienst hochkam. Das Dashboard zeigt die
Start-Größe, und sobald die aktuelle abweicht, beide (`40 → 41.2 MB`): eine Größe allein
sagt nichts darüber, ob die DB im *laufenden Betrieb* wächst — genau das Symptom, das in
der Kuzu-Zeit tagelang unbemerkt blieb.

Die einzige Maßnahme, die *nicht* geblieben ist, ist `restart: on-failure:5`. Sie wich am
12.09.2026 dem **`restart: unless-stopped`**: ein Reboot stoppt den Container geordnet
(Exit 0), das ist kein "failure" — ai-rem blieb dadurch als einziger Dienst nach einem
Host-Neustart unten, während alle Nachbar-Container wieder hochkamen.

Daneben gehört **`stop_grace_period: 180s`**. Der Server merged bei SIGTERM die WAL in
die kg.db, damit der nächste Start ohne teure Recovery öffnet — und `docker stop` (also
jedes `compose up -d`) schickt per Default 10 Sekunden später SIGKILL. Am 13.09.2026 traf
dieser SIGKILL mitten in den Checkpoint: `kg.db.wal.checkpoint` und die Lock-Dateien
blieben liegen, der nächste Start scheiterte an `Checksum verification failed, the WAL
file is corrupted` — in einer Crash-Schleife, weil `unless-stopped` es immer wieder
versuchte. Drei Minuten Gnadenfrist reichen für einen Checkpoint dieser Größe locker und
kosten nichts, wenn er früher fertig ist.

Gegen den geordneten `docker stop` hilft das — gegen einen Absturz nicht. LadybugDB
segfaultete am 16.09.2026 mitten im Checkpoint und am 18.09.2026 noch einmal (Exit 139);
ein Segfault fragt nicht nach SIGTERM, und die Crash-Schleife lief 20 bzw. 22 Runden, bis
jemand von Hand eingriff. v1.2.5 räumte auf, wenn LadybugDB eine beschädigte WAL *meldete*
— am 18.09.2026 meldete es nichts, weil schon der Konstruktor per Signal starb, und ein
SIGSEGV sieht kein `except`.

Seit v1.2.6 fällt die Entscheidung dort, wo dieser Tod überhaupt sichtbar ist. Liegen neben
der kg.db WAL- oder Checkpoint-Reste, öffnet der Server die Datenbank zuerst in einem
Wegwerf-Subprozess. Überlebt der, läuft der echte Open unverändert; stirbt er, wandern
vorher `kg.db.wal*`, `kg.db.shadow` und die Checkpoint-Locks als `*.corrupt-<Zeitstempel>`
zur Seite. Verschoben statt gelöscht — falls jemand forensisch drankommen will. Verloren
ist damit nur, was seit dem letzten Checkpoint noch nicht gemerged war; eine **intakte** WAL
übersteht den Probe-Open und wird normal recovert. Ein per SIGKILL beendeter Probe zählt als
überlebt: das ist der OOM-Killer, und Speicherdruck darf keine gesunden Transaktionen
kosten. Der Probe kostet einen zweiten Open, deshalb läuft er nur, wenn wirklich Reste da
sind — nach einem sauberen Stop also nie. Scheitert der Open trotzdem, bleibt es beim
Fehler: dann hilft nur ein Restore aus `/backups`.

### Warum der Embedding-Backfill in Portionen schreibt

Unter Kuzu schrieb jeder `CHECKPOINT` die komplette Spalte neu. Die Datei wuchs also mit
der **Zahl der Checkpoints** statt mit den Daten — und sobald sie den Buffer-Pool
überstieg, scheiterte der nächste Checkpoint und nahm mit, was frühere schon persistiert
hatten. Und zwar lautlos: der Lauf meldete „Backfill fertig (1251)", während
`embed_pending` bei 1210 stehen blieb. `EMBED_BACKFILL_PORTION` Vektoren je
Datenbank-Session waren der Workaround.

Unter LadybugDB überleben beim selben Schreibmuster alle 1342 Vektoren in einer 40-MB-Datei,
mit dem Default-Buffer-Pool von 256 MB. Die Portionierung trägt also nichts mehr — sie
bleibt vorerst, weil sie auch den Speicher-Peak bei einem Restore deckelt und weil die
Kontrolle nach jeder Portion (eine Entity wird stichprobenartig geprüft; fehlt ihr Vektor,
bricht der Lauf mit `ERROR` ab) billige Absicherung ist. Ein späteres Release vereinfacht
diesen Pfad.

## Authentifizierung

Alle sensiblen Routen (`/mcp`, `/api/*`, `/export`, `/import`, `/ui`) verlangen einen Token. Der Server ist **fail-closed** — ohne `AI_REM_API_TOKEN` startet er nicht. MCP-Clients authentifizieren sich mit `Authorization: Bearer <token>`; die Browser-Web-UI nutzt ein abgeleitetes, HttpOnly-Cookie, das `/login` setzt. Der Token liegt einmalig in [mykeyvault](https://github.com/markus7h/mykeyvault) (`ai-rem-api-token`) und wird von `deploy.sh` / dem Client-Hook bezogen.

**Mehrere Nutzer:** Tasks und Preferences sind persönlich (owner = Anleger), alles andere Wissen ist geteilt. Weitere Nutzer bekommen per `/pair` einen eigenen Gerätetoken → [Mehrere Nutzer](docs/authentication.de.md#mehrere-nutzer).

→ **[Auth-Modell, Web-UI-Login & Token-Quelle](docs/authentication.de.md)**

---

## Installation / Deployment

### Server (einmalig)

```bash
# Verzeichnis anlegen
mkdir -p ~/mydocker/compose-files/ai-rem
cd ~/mydocker/compose-files/ai-rem

# docker-compose.yml und .env.example herunterladen
curl -O https://raw.githubusercontent.com/markus7h/ai-rem/main/docker-compose.yml
curl -O https://raw.githubusercontent.com/markus7h/ai-rem/main/.env.example

# .env anlegen und konfigurieren
cp .env.example .env
# → KG_PUBLIC_URL auf die echte Server-IP setzen
# → AI_REM_API_TOKEN setzen (Pflicht) — z. B. `openssl rand -hex 32`, oder via
#   deploy.sh automatisch aus mykeyvault ziehen (siehe Authentifizierung)

# Image pullen und Container starten
docker compose pull && docker compose up -d
```

### Client — neuer Rechner einrichten

**Auf jeder neuen Maschine**, in der eigenen Shell:

```
bash <(curl -s http://<SERVER_IP>:3456/setup)
```

Auf **nativem Windows** (PowerShell, kein WSL nötig): `irm http://<SERVER_IP>:3456/setup.ps1 | iex`.

Das Setup installiert die `ai-rem`-CLI und richtet danach jedes gefundene Frontend ein (`claude`, `opencode`; keins von beiden → `generic`-Snippets). Es ist idempotent und braucht auf dem Rechner keine Vorbereitung:

- **Kein SSH-Key nötig.** Ohne ihn zeigt das Setup einen Code und öffnet `/pair` im Browser; dort freigeben (eingeloggt in der Web-UI, geht auch am Handy), und das Setup läuft mit dem ai-rem-Token weiter. ([So funktioniert die Kopplung](docs/authentication.de.md#neuen-rechner-koppeln-ohne-ssh))
- **Ein Secret pro Gerät.** Der ai-rem-Token landet im OS-Keychain (macOS Keychain, Linux libsecret, Windows Credential Manager) — sonst wird auf dem Rechner nichts gespeichert. LLM-Router-Key und mykeyvault-Zugang holen sich die Clients pro Lauf vom Server (`/api/client-config`); eine Rotation ist damit nur noch eine Änderung am Server. `AI_REM_CLIENT_LLM=admin|off` hält den LLM-Key von den Geräten anderer Nutzer fern. Der Vault akzeptiert seit mykeyvault v1.6.0 auch das eigene Gerätetoken — gesperrt wird der Zugang also an einer Stelle (`memory_token_revoke`), und `eval "$(ai-rem vault-env)"` gibt ihn an Skripte weiter.
- **Fehlende node/npm/git** (nur nötig, wenn mykeyvault oder tools aus `mcp_register` gebaut werden) installiert es nach einer Rückfrage per brew, apt (NodeSource) oder winget; `--yes` überspringt die Rückfrage.
- Am Ende steht eine ✓/✗-Übersicht mit genau einem Befehl je ✗, danach läuft `ai-rem doctor`.

Ziele explizit wählen oder später nachrüsten:

```bash
ai-rem install --client opencode     # opencode zu einem bestehenden Setup hinzufügen
ai-rem install --client generic      # Snippets für Codex, Gemini CLI, Cursor in ~/.config/ai-rem/snippets
ai-rem uninstall --client opencode   # ein Frontend wieder entfernen
ai-rem doctor [--fix]                # Server-Version, installierte Ziele, Drift, Token-Quelle
ai-rem pair                          # nur den Token erneuern (Freigabe im Browser)
ai-rem token [--store|--forget]      # Token ausgeben / von stdin im Keychain ablegen / entfernen
ai-rem token list                    # Nutzer + Gerätetokens (nur Admin)
ai-rem token revoke <id>|--user <n>  # Gerätetoken widerrufen (nur Admin)
ai-rem origin [--cwd <dir>]          # Projekt/Kontext einer Session in <dir> (git-Remote, git-Mail, Zuordnung)
ai-rem map-dir --dir <d> --project <P> [--context work|intern]   # Verzeichnis ohne Repo einem Projekt zuordnen
ai-rem unrelate <from> <REL> <to>                               # eine einzelne Relation löschen
```

- **Claude Code:** mit aktiven Plugins `ai-rem` / `mykeyvault` (empfohlen, siehe [unten](#claude-code-plugins-statt-mcpservers)) bringen die Plugins die MCP-Server mit, und das Setup registriert nichts in `~/.claude.json`. Nur ohne Plugins (Fallback) registriert es `ai-rem` (und `mykeyvault`, falls gebaut) als **stdio**-MCP-Server in `~/.claude.json` — `ai-rem mcp-proxy` brückt mit dem Keychain-Token zum HTTP-Endpoint, `ai-rem vault-mcp` startet den Vault-MCP mit dem vom Server geholten Zugang —, sodass `~/.claude.json` weder Header noch `env`-Secret enthält; deployt die Hooks, schreibt den minimalen `CLAUDE.md`-Pointer und installiert die Slash-Commands.
- **opencode:** mergt `ai-rem` (plus `mykeyvault`/`tools`, falls konfiguriert) als `local`-Server über dieselben Wrapper `ai-rem mcp-proxy` / `ai-rem vault-mcp` in den `mcp`-Block von `~/.config/opencode/opencode.json` (opencode 2.x: `mcp.servers` mit `"disabled": false`; jeder Eintrag bekommt ein lokales `cwd`) — Provider und fremde Server bleiben unberührt, eine JSONC-Datei mit Kommentaren wird nicht angefasst, stattdessen liegt ein Snippet bereit —, ergänzt einen `AGENTS.md`-Pointer, das Plugin und die Commands. In die Config wird kein Token geschrieben, auch nicht als `{file:…}`-Referenz.

→ **[Was das Setup tut, Repo-Layout & CLAUDE.md-Strategie](docs/installation.de.md)**

### Claude Code: Plugins statt mcpServers

Seit 1.9.0 bekommt Claude Code seine MCP-Server aus den Plugins **`ai-rem`** und
**`mykeyvault` (2.x)** des Marketplace [tools-registry](https://github.com/markus7h/tools-registry)
statt aus `mcpServers`-Einträgen in `~/.claude.json`. Die Plugins tragen keine Secrets in
ihrer Config: sie starten die Server per stdio über `ai-rem mcp-proxy` und `ai-rem vault-mcp`,
die den Token aus dem OS-Keychain nehmen. Das Setup (auch `ai-rem update`) installiert beide
Plugins selbst (`claude plugin install …@tools-registry`) und entfernt danach die doppelten
`ai-rem`-/`mykeyvault`-Einträge aus `mcpServers` in `~/.claude.json` (`drop_plugin_duplicates`)
— es gibt nie zwei Server gleichen Namens. Danach Claude Code neu starten. Nur wenn die
Plugin-Installation scheitert (alte CLI, kein Netz), bleibt die stdio-Registrierung in
`~/.claude.json` als Fallback. Jedes install/update zieht außerdem den tools-registry-Marketplace
nach und aktualisiert alle installierten `…@tools-registry`-Plugins (user-Scope,
`claude plugin update`) — Plugins und CLI kommen so gemeinsam an.

### Neue Authentifizierung: ein Secret pro Gerät im OS-Keychain

Seit 1.7.0 ist das einzige Secret auf einem Client der ai-rem-Geräte-Token im OS-Keychain
(`ai-rem token [--store|--forget]` gibt ihn aus, speichert oder entfernt ihn). Jeder
MCP-Eintrag startet den stdio-Proxy (`ai-rem mcp-proxy`) statt HTTP mit Bearer-Header, und der
Server-Endpoint `/api/client-config` liefert `vault_url`/`vault_token` und den
LLM-Router-Key zur Laufzeit — keine Tokens in `~/.claude.json`, `opencode.json` oder anderen
Client-Configs.
→ **[Authentifizierung](docs/authentication.de.md)**

### Update auf neue Version

Server:

```bash
ssh your-server "cd ~/mydocker/compose-files/ai-rem && docker compose pull && docker compose up -d"
```

Client — Hooks, CLI, lib und Slash-Commands liefert der Server aus und sie veralten
mit jedem Release, das eine davon anfasst:

```bash
ai-rem update --check   # nur berichten, Exit 1 wenn etwas hinterherhinkt
ai-rem update           # Dateien aller installierten Frontends nachziehen, danach neu starten
ai-rem update --force   # Setup auch dann erneut laufen lassen, wenn alle Dateien aktuell sind (z. B. übersprungener mykeyvault-Build)
```

`ai-rem update` baut den lokalen mykeyvault-MCP außerdem neu, wenn dessen `mcp/package-lock.json`
neuer ist als `mcp/node_modules` (z. B. nach einem `git pull` ohne `npm install`).

Der Claude-SessionStart-Hook und das opencode-Plugin vergleichen die lokalen Kopien
gegen `/manifest` und melden den Rückstand von selbst — man erfährt es also normalerweise, bevor man fragen muss. Die
`settings.json` wird dabei nur ergänzt, nie beschnitten; das Template, aus dem sie
mergt, gehört dem Server und wird komplett neu geschrieben.

---

## Verwandte Projekte

- [tools-registry](https://github.com/markus7h/tools-registry) — MCP-Server, der kleine Scripts via zentrale Registry als Tools bereitstellt. ai-rem führt pro Script eine `Tool`-Entity (Konvention `ai_rem_entity`), damit der Katalog auffindbar bleibt.
- [mykeyvault](https://github.com/markus7h/mykeyvault) — self-hosted Secrets-Vault (Vaultwarden + REST/MCP). ai-rem speichert bewusst **keine Secrets**; Credentials liegen stattdessen in mykeyvault.

## Lizenz

[MIT](LICENSE)

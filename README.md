# ai-rem — Knowledge Graph Memory for AI coding agents

> This documentation describes **[v1.24.3](https://github.com/markus7h/ai-rem/releases/tag/v1.24.3)**.
> **v1.0.0 replaces the archived [Kuzu](https://github.com/kuzudb/kuzu) with
> [LadybugDB](https://github.com/LadybugDB/ladybug).** The database file formats are **not**
> compatible: upgrading from v0.8.x runs through `scripts/migrate.py` — see
> [Upgrade from v0.8.x (Kuzu)](#upgrade-from-v08x-kuzu). Fresh installs are unaffected.

> Release notes are kept in [CHANGELOG.md](CHANGELOG.md) and published to the [GitHub Releases](https://github.com/markus7h/ai-rem/releases) and the Docker Hub description on every tag; notes for early versions (≤ v0.1.5) are archived in [docs/release-history.md](docs/release-history.md).

**ai-rem** is a persistent long-term memory for AI coding agents — **Claude Code**, **opencode** and any other MCP-capable frontend (Codex, Gemini CLI, Cursor …) — running as an MCP server on your home server. All frontends share the same graph, so what one agent learns the next one knows.
Static memory files like `CLAUDE.md` sit in context in full and are tied to individual projects and machines. ai-rem takes a more efficient approach: relevant information — open tasks, decisions made, solved problems, projects, tools used — lives in a knowledge graph on your home server, is loaded selectively instead of wholesale, and is available from any machine, independent of where you work.

Docker Hub: `docker pull magic3arkus/ai-rem`

---

## What is ai-rem?

**ai-rem** is the MCP server that provides the knowledge graph. It runs as a Docker container on your home server (`<SERVER_IP>`, configurable port, default `3456`) and is always available as long as the server is running.

Technically:
- **[FastMCP](https://gofastmcp.com)** — Python MCP server framework, HTTP transport (Streamable HTTP)
- **[LadybugDB](https://github.com/LadybugDB/ladybug)** — embedded graph database (no separate DB container needed)
- Data is stored persistently in `./data/kg.db` (configurable via `KG_DATA_PATH`)
- Backups are saved to `./backups/` (configurable via `KG_BACKUP_PATH`)

---

## How it works

At the start of each session, the agent loads the relevant context from the graph via `memory_get_context()` and saves new insights proactively with `memory_add` / `memory_relate`. The graph holds typed **entities** — `Person · Project · Task · Tool · Problem · Solution · Decision · Preference · Topic` — and **relations** between them. The type list is fixed: `memory_add` rejects any other type. `Task` and `Preference` have their own views (context, `/prefs`) and never show up in the graph. Each entity can carry a `context` tag (`work` / `intern` / global) so work and internal knowledge stay separated per repo (`private`, the former name of `intern`, is still accepted).

**Project context.** A project's working context — local dev dir, deployment dir/host, relevant skills and project-specific rules — lives in a `Project` entity's `extra`. Write it with `memory_set_project_context(...)` (field-wise merge, so you can add `skills` later without wiping `dev_dir`/`rules`) and load it whole in one call with `memory_project_context(name)` — the untruncated record plus every related entity. Use it to start a session "in the context of project X".

```jsonc
// extra schema (all fields optional)
{ "status": "aktiv", "dev_dir": "...", "repo": "...", "deploy_dir": "...",
  "deploy_host": "...", "deploy_cmd": "...", "skills": [...], "rules": [...] }
```

**Lean tool surface.** Only **4 always-on MCP tools** (`memory_get_context`, `memory_search`, `memory_add`, `memory_relate`) sit in `tools/list` and cost per-session context; the other 18 admin ops (list, merge, archive, project-context, …) are reachable over HTTP via `POST /api/tool` or the [`ai-rem` CLI](bin/ai-rem), keeping the session footprint small. `AI_REM_ADMIN_TOOLS=1` re-exposes all of them as MCP tools.

→ **[MCP tool reference](docs/mcp-tools.md)** — the full `memory_*` set (4 always-on + 15 admin) with signatures, entity types and context separation.

---

## Token savings

ai-rem **lazy-loads** only the relevant subgraph on demand instead of carrying everything in `CLAUDE.md` all session long. The per-session footprint stays roughly constant (~1–3k tokens) no matter how large the graph grows. At ~4.3 sessions/day this works out to **~0.7 million tokens/month saved** — roughly **3 full 200k context windows** — and the savings *grow* as the graph grows, because ai-rem's cost stays flat while a `CLAUDE.md`-everything approach scales linearly.

→ **[Full methodology, measurements and ranges](docs/token-savings.md)**

---

## Web UI

| URL | Function |
|---|---|
| `/` | Redirects to `/ui` — the logo in the navigation links here, and it is the natural entry point in a browser |
| `/ui` | Dashboard: entity/relation counts, kg.db size at startup, backup management: manual, schedule, download, restore (export v2 round-trips `pinned`/`sort_order`/`archived`); also OKF bundle import |
| `/browse` | Interactive content browser: search and filter by type, toggle archived, expand an entry for description, extra and relations; imported entries are badged; the list loads 20 entries at a time. Every logged-in user sees shared knowledge plus their own entries — other users' personal entries (Task, Preference, `personal: true`) are filtered out via `/api/graph`; the OKF export link is admin-only |
| `/tasks` | Task list: status and project per row, "open only" filter (default on), toggle archived, search across name, description and project; archive a task in place — it leaves the session context but stays in the DB. Paginated in steps of 20. |
| `/graph` | Node-link visualization (vis-network): nodes colored by type, edges labeled by relation; filter by context (work / intern / global) and toggle entity types via the legend; physics and archived toggles; "focus on selection" pins the clicked node plus its neighbors up to an adjustable distance (1, 2 … n; single-click shows info, double-click re-anchors); keyword field selects a context: matches in name/description plus their neighbors up to the same distance; shows 500 nodes by default (matches first), raise in steps of 500 via "max. nodes"; nodes without connections are hidden by default, keyword matches included ("show unconnected" toggles them back). Available to every logged-in user on the filtered `/api/graph` — no other users' personal entries |
| `/prefs` | Preferences manager: pin, context, sort order, delete. One preference is one **area** that collects its numbered wishes; new areas are created here only (an agent's suggestion needs your approval), archived ones are dimmed, badged and listed below a separator. |
| `/users` | Users and device tokens (admin only): cards for users, tokens and admins, search across user and device, revoke a single token or all tokens of a user in place |
| `/cleanup` | Nightly cleanup: config, manual run, pending reviews, run log; plus archive purge (permanently delete archived entries, optionally keeping the last *X* days) |
| `/logs` | Server log without shell access: level filter, substring search, optional 5s auto-refresh, download as text. Fed by an in-memory ring buffer (last `AI_REM_LOG_RING`, default 500 lines) — so it only covers the time since the last container restart. Bearer tokens are redacted. |
| `/install` | Client setup commands per platform (bash / PowerShell) with copy buttons, incl. step-by-step SSH key guide — public, for onboarding new machines |

Every page shows the running server version in the navigation. All pages share the left sidebar with every area; `/users` is admin-only like `/logs`.

**Interop (OKF).** ai-rem speaks the [Open Knowledge Format](https://cloud.google.com/blog/products/data-analytics/how-the-open-knowledge-format-can-improve-data-sharing/) v0.1: `/export/okf` downloads the whole graph as a Markdown+YAML bundle (ZIP), `/api/import/okf` reads one back in. Own exports carry `source: ai-rem` so a round-trip stays untagged, while foreign entries are marked `imported` and indexed for semantic search on import.

---

## Supported frontends

| | Claude Code | opencode | Other MCP frontends (Codex, Gemini CLI, Cursor …) |
|---|---|---|---|
| MCP tools + server instructions | ✓ | ✓ | ✓ |
| Context at session start | SessionStart hook | `AGENTS.md` pointer | `AGENTS.md`/`GEMINI.md` pointer (snippet) |
| Auto-memory from transcripts | `PreCompact`/`SessionEnd` hook | plugin (`session.idle`/`session.compacted`) | — |
| Slash commands | ✓ | ✓ (without `/migrate-claude-md`) | — |
| Set up by | `ai-rem install --client claude` | `ai-rem install --client opencode` | `ai-rem install --client generic` (writes snippets only) |

Every new entry records which frontend created it in `extra.client` (`claude-code`, `opencode`, `ai-rem-cli`, …).

## Automation (hooks)

Four Claude Code hooks — all deployed by the client setup — keep the graph fed and tidy (opencode gets the auto-memory part as a plugin):

- **Auto-Memory** — a `PreCompact`/`SessionEnd` hook extracts structured entities/relations from each transcript via an OpenAI-compatible LLM endpoint (`AI_REM_LLAMA_URL`, by default a LiteLLM router rather than a single GPU host), with an md-fallback + catch-up when it is down. It runs detached (extraction takes minutes) and reports at the next session start when it is broken. The extraction prompt forbids secret values (passwords, tokens, keys, private keys, IBANs, URL credentials) in what it stores, and `AI_REM_EXTRACT_THINKING=0` keeps thinking blocks out of the text sent to the model. The setup installs the CLI to `~/.local/share/ai-rem/bin/ai-rem` and points `AI_REM_CLI` at it, so the hook does not depend on where the repo was cloned; `~/.local/bin/ai-rem` links to the same copy, which is what makes `ai-rem` a plain shell command.
- **Nightly cleanup** — a daemon dedups/archives outdated entries **non-destructively** (archive, never delete; preferences/pinned untouched), pushing ambiguous cases to a review queue. Finished tasks are archived 14 days after `extra.status` reached `erledigt` (the status is normalised against the enum `offen | laufend | blockiert | erledigt`, common synonyms mapped, free text kept in `extra.status_note`). A completion marker that only shows up in the description text ("ERLEDIGT: …", "PR #225 gemergt", "wurde geprüft") never archives on its own - it lands in the review queue, as does any open task untouched for 30 days (`CLEANUP_TASK_STALE_DAYS`). Plus a **staleness check** that flags entries with perishable infrastructure facts (IPs, ports, services, devices) for a reality check — never automatically.
- **Task → project linking** — a new task without a project edge is linked to a project (`TEIL_VON`) when exactly one active project matches by keyword (`extra.keywords`; projects without keywords never match). Several matches link nothing. `ai-rem project-keywords <project> "kw1,kw2"` sets the keywords, `ai-rem link-projects [--dry-run]` back-fills existing tasks. Tasks are created on demand only (see below), so this linking happens on those writes.
- **Session origin** — context and project are derived from the session's cwd/git instead of guessed by the model: remote owner (`git_accounts` in `setup-config.json`) → repo `git user.email` → stored directory mapping; project = repo name (worktrees → main repo). Without a match the SessionStart hook asks once and stores the answer via `ai-rem map-dir`; `ai-rem origin --cwd <dir>` shows what applies. The extractor uses this context for new entries and links every task `TEIL_VON` the origin project.
- **Preference areas** — one preference is one area (`Regeln: Git & GitHub`) and holds its wishes as numbered points. An agent appends a wish with `memory_add(name='<existing area>', type='Preference', extra={'add_wish': '…'})` and never rewrites the text; a name that is not an active area is stored as a suggestion and nothing else — approving it (or adding an area) is a click in `/prefs`, capped at `AI_REM_PREF_MAX`. The transcript extractor emits no preferences at all.
- **Tasks on demand** — nothing creates tasks by itself: not the transcript extractor, not a plan hook. Plans stay files, and a task appears only when you ask (`memory_add`, `ai-rem add`, the `/tasks` UI). The extractor still closes tasks it sees finished in a transcript. A new task that points to a GitHub issue URL is refused: the issue is the single source.
- **Vault secret reminder** — a `PostToolUse` hook scans Bash output for auth/credential failures and injects a reminder to pull the matching secret from the vault via mykeyvault instead of asking the user for a token or password, failing silently so it never blocks a command.

→ **[Hooks & automation in detail](docs/hooks-and-automation.md)**

> **Note:** tasks and preferences are created manually only. Installations that ran the extractor before this change usually carry auto-generated tasks and rules: clean them up once (`/memory-cleanup`, the `/tasks` and `/prefs` UI) and merge preferences into a few areas. A sanitized example of such a set, with import instructions for another ai-rem instance, is in [docs/ai-rem-preferences-export-sample.md](docs/ai-rem-preferences-export-sample.md) (German).

---

## Requirements

- Docker on the target server
- **Python 3** on the client machine (the setup, the CLI and the hooks run on Python), plus at least one frontend: Claude Code, opencode or another MCP client
- Network access to `<SERVER_IP>:<PORT>`
- Optional (only for the `tools` companion MCP): git, Node.js ≥ 18 incl. npm

The image ships without a compiler and without `pip` — every dependency installs from a
prebuilt wheel, and nothing is installed at runtime. That removes ~460 CVEs the toolchain
layer used to drag in. If you ever need `pip` inside the container: `python -m ensurepip`.

---

## Configuration

Environment variables are loaded from a `.env` file in the Compose directory:

```env
AI_REM_API_TOKEN=...                     # REQUIRED — API token (fail-closed, see Authentication)
AI_REM_ADMIN_USER=markus                 # User name of the AI_REM_API_TOKEN holder (admin); see Multiple users
KG_PUBLIC_URL=http://<SERVER_IP>:3456   # Public URL of the server
AI_REM_OAUTH_ISSUER=                     # optional: OIDC issuer of an external IdP → OAuth (see Authentication)
PORT=3456                                # TCP port (default: 3456)
HOST=::                                  # Bind address (default: ::) — dual-stack socket, so IPv6 and the published IPv4 port both work; 0.0.0.0 for IPv4 only
LADYBUG_DB_PATH=/data/kg.db                 # Path to the database
BACKUP_DIR=/backups                      # Path for backup files
MAX_BACKUPS=10                           # Maximum number of backups to keep
AI_REM_BACKUP_KEY=...                     # Optional — encrypt backups (AES-256-GCM); empty = plaintext
LADYBUG_POOL_SIZE=4                         # Connection pool size
DISCOVER_ROUTINES_LIMIT=10               # Pinned routines injected per prompt via /discover (curated by sort_order)
CONTEXT_PREF_LIMIT=15                    # Preferences loaded into memory_get_context; also the cut-off line drawn in the /prefs web UI
CONTEXT_PREF_CHARS=400                   # Characters per preference area in memory_get_context (its numbered wishes)
AI_REM_PREF_MAX=12                       # Hard cap on active areas; memory_add never creates one
LADYBUG_BUFFER_POOL_SIZE_MB=256           # buffer pool in MiB (0 = default: 80% of host RAM)
LADYBUG_WAL_CHECKPOINT_MB=2               # self-checkpoint the WAL above this size (0/empty = off)
AI_REM_WAL_CHECKPOINT_IDLE_S=300          # ...and once it has been idle this long (0 = off)
KG_REBUILD_MB=2048                        # compact kg.db on the next start above this size (there is no VACUUM)
EMBED_BACKFILL_PORTION=300                # vectors written per database session
EMBED_RECONCILE_SEC=3600                  # how often the server backfills missing vectors (0 = startup/nightly only)
KG_MAX_MB=4096                            # above this the embedding backfill stops writing entirely
KG_MIN_FREE_MB=1024                       # free disk space the backfill requires before it writes
AI_REM_ADMIN_TOOLS=0                      # 1 = re-expose the 18 admin ops as MCP tools
AI_REM_LOG_RING=500                       # Lines of server log kept in memory for /logs
EMBED_URL=                                # Empty = in-process embeddings; set to an OpenAI-compatible /v1/embeddings URL for an external service
EMBED_HTTP_MODEL=embed                    # Model name sent to EMBED_URL
# Model choice for the three AI use points (extraction / nightly cleanup / embeddings):
# set via setup-config.json "models" block (Web-UI /models) or the Env vars
# AI_REM_LLM_MODEL / CLEANUP_LLM_MODEL / EMBED_HTTP_MODEL — Env wins; distributed to clients via /api/client-config.
EMBED_THRESHOLD=                          # Cosine cut-off; empty = per-backend default (0.45 in-process, 0.50 external)
EMBED_QUERY_PREFIX=                       # Prefix before search queries ("\n" = line break), e.g. for harrier
EMBED_PASSAGE_PREFIX=                     # Prefix before stored texts; empty for most models
EMBED_MAX_CHARS=2000                      # Truncate input before embedding (llama.cpp rejects oversized input instead of truncating)
AI_REM_TAG=latest-slim                    # Default: pull latest-slim from Docker Hub (deploy.sh runs `compose pull`). Other tags are the manual exception for local builds (DEPLOY_BUILD=1)
EMBED_BACKEND=external                    # Only for manual local builds (deploy.sh with DEPLOY_BUILD=1): must match the tag (external = -slim)
MEM_LIMIT=1536m                           # Container memory limit; 512m is enough without the bundled model
```

### Embeddings: in-process or external

Semantic search needs vectors. By default they are computed **inside the container**
(fastembed/MiniLM, model baked into the image) — nothing else has to run. Setting
`EMBED_URL` to an OpenAI-compatible endpoint (e.g. a llama.cpp server serving `bge-m3`)
moves that work out of the container and allows the `-slim` image, which ships without
fastembed and the model (413 MB → 162 MB).

Either way the search is **hybrid**: substring hits (computed locally) and semantic
hits are merged by reciprocal-rank fusion — entries corroborated by several signals rank
first, name matches beat description matches. If the external endpoint is unreachable,
entries are stored without a vector and search keeps working lexically — the backfill
fills the gaps once the service is back, at startup, hourly (`EMBED_RECONCILE_SEC`) and
at the end of the nightly run.

Vectors of two different models are not comparable. ai-rem stores which model produced
them (`kg.db.embed-model.json` next to the database) and recomputes **all** vectors on
the next backfill when either the dimension or that model changes, no manual migration,
in both directions. The model counts as what the endpoint reports in the response header
`x-litellm-model-name` (LiteLLM router), so a model swap behind a neutral group name is
caught even at the same dimension; without that header the configured model name counts
(`EMBED_HTTP_MODEL`, in-process `EMBED_MODEL`).

**Example `harrier-oss-v1-270m`** (640 dimensions, served e.g. by llama.cpp behind a
router): queries need an instruction, stored texts none.

```bash
EMBED_HTTP_MODEL=<group or model name>
EMBED_QUERY_PREFIX="Instruct: Given a question, retrieve memory entries (notes, decisions, solutions, references) that answer it\nQuery: "
EMBED_THRESHOLD=0.58
```

Keep the quotes: they protect the trailing space. `\n` becomes a real line break at startup. Cosine scores spread differently than with
`bge-m3`; 0.58 was calibrated on one real store (paraphrased questions: right hits from
0.56, about as many semantic candidates per query as `bge-m3` at 0.50); check it against
your own data. The prefix counts towards `EMBED_MAX_CHARS`, so very long queries are cut
a little earlier. Plan and measurements:
[`docs/superpowers/plans/2026-12-09-embed-harrier.md`](docs/superpowers/plans/2026-12-09-embed-harrier.md) (German).

> **Note (memory):** Without `LADYBUG_BUFFER_POOL_SIZE_MB` the database sizes its buffer
> pool to ~80 % of **host** RAM and ignores the container `mem_limit`. Normal operation on
> this DB needs only ~32 MB, so 256 MiB is plenty — including with 1024-dimensional
> vectors from an external backend. `LADYBUG_WAL_CHECKPOINT_MB` keeps the WAL small
> (periodically + on shutdown) so opening the database never triggers an expensive
> recovery.

### Upgrade from v0.8.x (Kuzu)

The file formats are not compatible — LadybugDB refuses a Kuzu `kg.db`. `scripts/migrate.py`
ships inside the image and moves the graph through a JSON dump, which also sheds the
accumulated Kuzu bloat. Embeddings are not part of the dump; the new instance recomputes
them on import.

```bash
docker run --rm --entrypoint cat magic3arkus/ai-rem:latest /app/scripts/migrate.py > migrate.py
export AI_REM_API_TOKEN=$(ai-rem token)

python3 migrate.py export --url http://localhost:3456 --out dump.json   # old instance still running
docker compose down && mv /path/to/volume/kg.db /path/to/volume/kg.db.kuzu-old
docker compose up -d                                                    # new image
python3 migrate.py import --url http://localhost:3456 --in dump.json
```

Keep `kg.db.kuzu-old` until `/api/status` shows the expected entity count — that file is
the only way back.

### Database size: why kg.db stays small

Up to v0.8.32 ai-rem ran on Kuzu, which **never returned space** when a property was
overwritten: a checkpoint rewrote the affected column and left the old version in the
file, with no `VACUUM` to reclaim it. The embedding backfill hit that hardest, and a
crash loop turned it into a disaster — on 2026-09-03 kg.db went from ~680 MB to 27 GB
across 264 restarts and filled the partition, taking neighbouring containers with it.

[LadybugDB](https://github.com/LadybugDB/ladybug), the maintained fork ai-rem moved to in
v0.9.0, does not behave that way. Same measurement, 1342 vectors at 1024 dimensions:

| | Kuzu 0.11.3 | LadybugDB 0.20.2 |
|---|---|---|
| vectors surviving | **0 / 1342** (`buffer pool is full`) | **1342 / 1342** |
| file size | 771 MB | **40 MB** |

Overwriting the same property repeatedly no longer grows the file either. The guards
built for the Kuzu era stay in place for now — they simply never trigger:

- **`KG_MAX_MB` / `KG_MIN_FREE_MB`**: the backfill stops writing once the DB is too large
  or the disk too full. Vectors are derived data — search keeps working with whatever is
  stored, lexically if need be.
- **`KG_REBUILD_MB`**: if kg.db exceeds this at startup, the server compacts it itself
  (dump → fresh DB → import). The dump is written to `BACKUP_DIR` as a regular backup
  first; if that fails, the old DB is left untouched.

The current size is exposed as `db_mb` in `/api/status`, along with both thresholds and
`db_start_mb` — the size the service came up with. The dashboard shows the startup size,
and as soon as the current one drifts from it, both (`40 → 41.2 MB`): on its own a size
tells you nothing about whether the DB is growing *while running*, which is the symptom
that went unnoticed for days in the Kuzu era.

The one guard that did *not* stay is `restart: on-failure:5`. It was dropped on
2026-09-12 for **`restart: unless-stopped`**: a reboot stops the container gracefully
(exit 0), which is not a failure, so the container was the only service that stayed
down after a host restart while every neighbour came back up.

**`stop_grace_period: 180s`** belongs next to it. On SIGTERM the server merges the WAL
into kg.db so the next start opens without an expensive recovery — and `docker stop`
(so every `compose up -d`) sends SIGKILL 10 seconds later by default. On 2026-09-13 that
SIGKILL landed in the middle of the checkpoint: `kg.db.wal.checkpoint` and the lock files
stayed behind, and the next start failed on `Checksum verification failed, the WAL file
is corrupted` — in a crash loop, because `unless-stopped` kept retrying. Three minutes of
grace are plenty for a checkpoint of this size and cost nothing when it finishes earlier.

That covers an orderly `docker stop` — not a crash. LadybugDB segfaulted mid-checkpoint on
2026-09-16 and again on 2026-09-18 (exit 139); a segfault does not ask for SIGTERM, and the
crash loop ran 20 and 22 rounds until someone intervened by hand. v1.2.5 cleaned up when
LadybugDB *reported* a damaged WAL — on 2026-09-18 it reported nothing, because the
constructor itself died by signal, and no `except` ever sees a SIGSEGV.

Since v1.2.6 the decision is made where that death is visible at all. If any WAL or
checkpoint leftovers sit next to kg.db, the server first opens the database in a throwaway
subprocess. Survives it, the real open proceeds untouched; dies it, `kg.db.wal*`,
`kg.db.shadow` and the checkpoint locks are moved aside as `*.corrupt-<timestamp>` first.
Moved, not deleted — in case anyone wants to look at them. All that is lost is whatever had
not been merged since the last checkpoint; an **intact** WAL survives the probe and recovers
normally. A probe killed by SIGKILL counts as survived: that is the OOM killer, and memory
pressure must not cost healthy transactions. The probe costs a second open, so it only runs
when leftovers are actually there — never after a clean stop. If the open fails anyway, the
error stands: then only a restore from `/backups` helps.

### Why the embedding backfill writes in portions

Under Kuzu every `CHECKPOINT` rewrote the whole column, so the file grew with the
**number of checkpoints** rather than with the data — and once it outgrew the buffer
pool, the next checkpoint failed and discarded what earlier ones had persisted, silently:
the run logged "backfill finished (1251)" while `embed_pending` stayed at 1210. Writing
`EMBED_BACKFILL_PORTION` vectors per database session was the workaround.

On LadybugDB the same write pattern keeps all 1342 vectors in a 40 MB file, with the
default 256 MB buffer pool. The portioning is therefore no longer load-bearing; it is
kept for now because it also caps peak memory during a restore, and because the
verification after each portion (one entity is sampled — if its vector is gone the run
stops with an `ERROR`) is cheap insurance. A later release will simplify this path.

## Authentication

All sensitive routes (`/mcp`, `/api/*`, `/export`, `/import`, `/ui`) require a token. The server is **fail-closed** — without `AI_REM_API_TOKEN` it refuses to start. MCP clients authenticate with `Authorization: Bearer <token>`; the browser Web UI uses a derived, HttpOnly cookie set at `/login`. The token is kept once in [mykeyvault](https://github.com/markus7h/mykeyvault) (`ai-rem-api-token`) and pulled in by `deploy.sh` / the client hook.

**Multiple users:** Tasks and Preferences are personal (owner = creator), all other knowledge is shared. Additional users get their own device token via `/pair` → [Multiple users](docs/authentication.md#multiple-users).

→ **[Authentication model, Web UI login & token source](docs/authentication.md)**

---

## Installation / Deployment

### Server (one-time setup)

```bash
# Create directory
mkdir -p ~/mydocker/compose-files/ai-rem
cd ~/mydocker/compose-files/ai-rem

# Download docker-compose.yml and .env.example
curl -O https://raw.githubusercontent.com/markus7h/ai-rem/main/docker-compose.yml
curl -O https://raw.githubusercontent.com/markus7h/ai-rem/main/.env.example

# Create .env and configure
cp .env.example .env
# → set KG_PUBLIC_URL to your actual server IP
# → set AI_REM_API_TOKEN (required) — e.g. `openssl rand -hex 32`, or use deploy.sh
#   to pull it from mykeyvault automatically (see Authentication)

# Pull image and start container
docker compose pull && docker compose up -d
```

### Client — setting up a new machine

**On every new machine**, in your own shell:

```
bash <(curl -s http://<SERVER_IP>:3456/setup)
```

On **native Windows** (PowerShell, no WSL needed): `irm http://<SERVER_IP>:3456/setup.ps1 | iex`.

The setup installs the `ai-rem` CLI and then sets up every frontend it finds (`claude`, `opencode`; neither → `generic` snippets). It is idempotent and needs no preparation on the machine:

- **No SSH key needed.** Without one the setup shows a code and opens `/pair` in the browser; approve it there (logged into the web UI, works from your phone too) and the setup continues with the ai-rem token. ([How pairing works](docs/authentication.md#pairing-a-new-machine-no-ssh-needed))
- **One secret per device.** The ai-rem token goes into the OS keychain (macOS Keychain, Linux libsecret, Windows Credential Manager) — nothing else is stored on the machine. The LLM-router key and the mykeyvault access are fetched per run from the server (`/api/client-config`), so rotating them is a server-side change only. `AI_REM_CLIENT_LLM=admin|off` keeps the LLM key away from other users' devices. Since mykeyvault v1.6.0 the vault also accepts the caller's own device token, so access is revoked in one place (`memory_token_revoke`) and `eval "$(ai-rem vault-env)"` hands it to scripts.
- **Missing node/npm/git** (only needed when mykeyvault or tools are built from `mcp_register`) are installed after one prompt via brew, apt (NodeSource) or winget; `--yes` skips the prompt.
- It ends with a ✓/✗ summary, one fix command per ✗, and runs `ai-rem doctor`.

To pick targets explicitly or add one later:

```bash
ai-rem install --client opencode     # add opencode to an existing setup
ai-rem install --client generic      # snippets for Codex, Gemini CLI, Cursor in ~/.config/ai-rem/snippets
ai-rem uninstall --client opencode   # remove one frontend again
ai-rem doctor [--fix]                # server version, installed targets, drift, token source
ai-rem pair                          # renew just the token (browser approval)
ai-rem token [--store|--forget]      # print the token / store it from stdin in the keychain / remove it
ai-rem token list                    # users + device tokens (admin only)
ai-rem token revoke <id>|--user <n>  # revoke a device token (admin only)
ai-rem origin [--cwd <dir>]          # project/context a session in <dir> gets (git remote, git email, mapping)
ai-rem map-dir --dir <d> --project <P> [--context work|intern]   # map a non-repo dir to a project
ai-rem unrelate <from> <REL> <to>                               # delete a single relation
```

- **Claude Code:** with the `ai-rem` / `mykeyvault` plugins enabled (recommended, see [below](#claude-code-plugins-instead-of-mcpservers)) the plugins ship the MCP servers and the setup registers nothing in `~/.claude.json`. Only without plugins (fallback) it registers `ai-rem` (and `mykeyvault`, if built) as **stdio** MCP servers in `~/.claude.json` — `ai-rem mcp-proxy` bridges to the HTTP endpoint with the keychain token, `ai-rem vault-mcp` starts the vault MCP with access fetched from the server — so `~/.claude.json` holds no header and no `env` secret; deploys the hooks, writes the minimal `CLAUDE.md` pointer and installs the slash commands.
- **opencode:** merges `ai-rem` (plus `mykeyvault`/`tools` if configured) into the `mcp` block of `~/.config/opencode/opencode.json` (opencode 2.x: `mcp.servers` with `"disabled": false`; each entry gets a local `cwd`) as `local` servers through the same `ai-rem mcp-proxy` / `ai-rem vault-mcp` wrappers — providers and other servers stay untouched, a JSONC file with comments is left alone and a snippet is written instead — adds an `AGENTS.md` pointer, the plugin and the commands. No token is written into the config, not even as a `{file:…}` reference.
- **Other local MCP servers:** `ai-rem run --secret "<vault item>=<ENV>" -- node …` starts them with secrets fetched from mykeyvault per run (admin token required, see [authentication](docs/authentication.md#one-secret-per-device--the-os-keychain)).

→ **[What the setup does, repo layout & CLAUDE.md strategy](docs/installation.md)**

### Claude Code: plugins instead of mcpServers

Since 1.9.0 Claude Code gets its MCP servers from the plugins **`ai-rem`** and
**`mykeyvault` (2.x)** of the [tools-registry](https://github.com/markus7h/tools-registry)
marketplace instead of `mcpServers` entries in `~/.claude.json`. The plugins carry no
secrets in their config: they start the servers via stdio through `ai-rem mcp-proxy` and
`ai-rem vault-mcp`, which take the token from the OS keychain. The setup (and `ai-rem update`)
installs both plugins itself (`claude plugin install …@tools-registry`), then removes the
now duplicate `ai-rem` / `mykeyvault` entries from `mcpServers` in `~/.claude.json`
(`drop_plugin_duplicates`), so there are never two servers of the same name. Restart Claude
Code afterwards. Only if the plugin install fails (old CLI, no network) does the stdio
registration in `~/.claude.json` remain as a fallback. Every install/update also refreshes the
tools-registry marketplace and updates all installed `…@tools-registry` plugins (user scope,
`claude plugin update`), so plugins and CLI arrive together.

### New authentication: one secret per device in the OS keychain

Since 1.7.0 the only secret on a client is the ai-rem device token, stored in the OS keychain
(`ai-rem token [--store|--forget]` prints, stores or removes it). Every MCP entry runs the
stdio proxy (`ai-rem mcp-proxy`) instead of HTTP with a bearer header, and the server endpoint
`/api/client-config` supplies `vault_url`/`vault_token` and the LLM-router key at runtime — no
tokens in `~/.claude.json`, `opencode.json` or other client configs.
→ **[Authentication](docs/authentication.md)**

### Update to a new version

Server:

```bash
ssh your-server "cd ~/mydocker/compose-files/ai-rem && docker compose pull && docker compose up -d"
```

Client — hooks, CLI, lib and slash commands are shipped by the server and go stale
with every release that touches one of them:

```bash
ai-rem update --check   # report only, exit 1 if anything is behind
ai-rem update           # pull the new files for every installed frontend and update Claude Code plugins, then restart them
ai-rem update --force   # rerun the setup even when every file is current (e.g. a skipped mykeyvault build)
```

`ai-rem update` also rebuilds the local mykeyvault MCP when its `mcp/package-lock.json` is
newer than `mcp/node_modules` (e.g. after a `git pull` without `npm install`).

The Claude session-start hook and the opencode plugin compare the local copies
against `/manifest` and say so on their own, so you normally learn about it before
you have to ask. `settings.json` is
only ever added to, never trimmed; the template it merges from belongs to the server
and is rewritten wholesale.

---

## Development

CI runs on every push and pull request (`.github/workflows/ci.yml`): a `ruff` check for
critical error classes (syntax, undefined names), a `compileall` smoke, an import smoke
against a throwaway env, the `pytest` suite under `tests/`, and an image-smoke that builds
the Docker image, polls `/health` and runs Trivy as a gate on fixable CRITICAL/HIGH CVEs.
`main` is protected — changes land via PR with green CI (required checks: `lint-compile`,
`tests`, `image-smoke`), and only the repo admin can merge. Dependabot bumps are
therefore merged by hand.

The image build cache is scoped per day on purpose. A fixed cache pins the
`apt-get update && apt-get upgrade` layer — the one that picks up Debian patches — so the
Trivy gate starts blocking on CVEs a real build would already have fixed, and a re-run
changes nothing because it pulls the same cache. Daily rotation costs one full build a day
and keeps the gate at most that far behind.

Local hygiene hooks mirror the CI ruff gate and add whitespace/EOF fixes plus a
`detect-secrets` scan (baseline: `.secrets.baseline`). One-time setup:
`pipx install pre-commit && pre-commit install`.

Releases are tag-triggered (`.github/workflows/docker-publish.yml`); a `VERSION ↔ Tag`
step fails the build if `VERSION` in `server.py` does not match the pushed tag (`v1.2.3` → `1.2.3`).
The same run creates the GitHub release from the matching `CHANGELOG.md` section and
refreshes the "What's new" block in the Docker Hub description — so add the entry
before tagging.

See [CONTRIBUTING.md](CONTRIBUTING.md) for how to contribute.

---

## Related Projects

- [tools-registry](https://github.com/markus7h/tools-registry) — MCP server exposing small scripts as tools via a central registry. ai-rem tracks a `Tool` entity per script (the `ai_rem_entity` convention) so the catalog stays discoverable.
- [mykeyvault](https://github.com/markus7h/mykeyvault) — self-hosted secrets vault (Vaultwarden + REST/MCP). ai-rem deliberately stores **no secrets**; credentials live in mykeyvault instead.

## License

[MIT](LICENSE)

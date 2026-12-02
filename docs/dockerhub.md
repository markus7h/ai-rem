# ai-rem — Knowledge Graph Memory for AI coding agents

**Persistent knowledge-graph memory for Claude Code, opencode & any MCP agent — self-hosted MCP server.**

ai-rem gives your AI coding agents — **Claude Code**, **opencode**, and any other MCP
frontend (Codex, Gemini CLI, Cursor …) — one shared long-term memory that lives on **your**
home server: open tasks, decisions, solved problems, projects and tools are stored in a
knowledge graph and loaded *selectively* per session, instead of stuffing everything into
`CLAUDE.md`/`AGENTS.md` on every machine. Available from any machine and any frontend.

```bash
docker pull magic3arkus/ai-rem
```

> **v1.0.0 replaces the archived Kuzu with [LadybugDB](https://github.com/LadybugDB/ladybug).**
> The database file formats are **not** compatible — upgrading from v0.8.x runs through
> `scripts/migrate.py`, which ships inside the image
> ([how to](https://github.com/markus7h/ai-rem#upgrade-from-v08x-kuzu)). Fresh installs are
> unaffected.

- **Source & full docs:** https://github.com/markus7h/ai-rem
- **Supported tags:** `latest`, `vX.Y.Z` — full image, embeddings run in-process, no external service needed.
  `latest-slim`, `vX.Y.Z-slim` — same code without the bundled embedding model (~250 MB smaller, 413 → 162 MB); needs `EMBED_URL` pointing at an OpenAI-compatible `/v1/embeddings` endpoint, otherwise search stays purely lexical. One pair per release — see [GitHub Releases](https://github.com/markus7h/ai-rem/releases)
- **Platforms:** `linux/amd64`, `linux/arm64`

---

## Why ai-rem?

Static memory files like `CLAUDE.md` sit in context in full and are tied to individual
projects and machines. ai-rem **lazy-loads** only the relevant subgraph on demand, so the
per-session footprint stays roughly constant (~1–3k tokens) no matter how large the graph
grows — working out to **~0.7 million tokens/month saved** at ~4.3 sessions/day, with the
savings growing as the graph grows.
([Methodology](https://github.com/markus7h/ai-rem/blob/main/docs/token-savings.md))

**Built on:** [FastMCP](https://gofastmcp.com) (HTTP MCP server) + [LadybugDB](https://github.com/LadybugDB/ladybug)
(embedded graph DB — no separate DB container). Data persists in `/data`, backups in `/backups`.

---

## Quick start

### 1. Server (one-time setup)

```bash
mkdir -p ~/mydocker/compose-files/ai-rem && cd ~/mydocker/compose-files/ai-rem
curl -O https://raw.githubusercontent.com/markus7h/ai-rem/main/docker-compose.yml
curl -O https://raw.githubusercontent.com/markus7h/ai-rem/main/.env.example
cp .env.example .env
# → set KG_PUBLIC_URL to your server IP
# → set AI_REM_API_TOKEN (required, fail-closed) — e.g. `openssl rand -hex 32`
docker compose pull && docker compose up -d
```

The server is **fail-closed**: without `AI_REM_API_TOKEN` it refuses to start. MCP clients
authenticate with `Authorization: Bearer <token>`; the browser Web UI uses a derived,
HttpOnly cookie set at `/login`.
([Auth model](https://github.com/markus7h/ai-rem/blob/main/docs/authentication.md))

### 2. Client (each machine)

```
bash <(curl -s http://<SERVER_IP>:3456/setup)
```

On native Windows (PowerShell, no WSL): `irm http://<SERVER_IP>:3456/setup.ps1 | iex`.
The idempotent setup installs the `ai-rem` CLI and sets up every frontend it finds:
Claude Code (MCP, hooks, `CLAUDE.md` pointer, slash commands) and opencode (`opencode.json`
MCP block, `AGENTS.md` pointer, auto-memory plugin, commands). Other MCP frontends get
ready-to-paste snippets (`--client generic`). No SSH key or preinstalled Node needed:
the installer pairs the machine via a browser approval and installs missing packages
after one prompt. Later: `ai-rem install --client …`, `ai-rem update`, `ai-rem doctor --fix`.
([Setup details](https://github.com/markus7h/ai-rem/blob/main/docs/installation.md))

---

## Upgrading from v0.8.x (Kuzu)

v0.9.0 replaced the archived Kuzu with [LadybugDB](https://github.com/LadybugDB/ladybug);
the file formats are not compatible. `scripts/migrate.py` ships inside the image and moves
the graph through a JSON dump:

```bash
docker run --rm --entrypoint cat magic3arkus/ai-rem:latest /app/scripts/migrate.py > migrate.py
export AI_REM_API_TOKEN=$(ai-rem token)
python3 migrate.py export --url http://localhost:3456 --out dump.json   # old instance still running
docker compose down && mv /path/to/volume/kg.db /path/to/volume/kg.db.kuzu-old && docker compose up -d
python3 migrate.py import --url http://localhost:3456 --in dump.json
```

---

## Key features

- **Knowledge-graph memory** — typed entities (`Project · Task · Decision · Preference · …`) and relations; hybrid lexical + semantic search. ([Tool reference](https://github.com/markus7h/ai-rem/blob/main/docs/mcp-tools.md))
- **Lazy-loaded context** — only the relevant subgraph is loaded per session; cost stays flat as the graph grows.
- **Cross-machine** — one server, available from every client; no per-repo `CLAUDE.md` ballast.
- **Web UI** — `/ui` backups (manual/scheduled/restore), `/browse` interactive content browser, `/tasks` task list with archive action, `/graph` node-link visualization, `/prefs` preferences manager, `/cleanup` maintenance + archive purge, `/install` onboarding.
- **OKF interop** — export/import the whole graph as an [Open Knowledge Format](https://cloud.google.com/blog/products/data-analytics/how-the-open-knowledge-format-can-improve-data-sharing/) v0.1 bundle (`/export/okf`, `/api/import/okf`); imported entries are indexed for semantic search.
- **Multi-frontend** — Claude Code and opencode set up by one command, any other MCP client via snippets; `extra.client` records which frontend created an entry.
- **Auto-Memory** — a Claude Code hook or the opencode plugin extracts structured entities/relations from each session transcript via an OpenAI-compatible LLM (with an offline md-fallback + catch-up).
- **Nightly cleanup** — non-destructive dedup/archive (never deletes; preferences & pinned untouched) inside a configurable time window that matches your LLM host's waking hours; ambiguous cases go to a review queue.
- **Plan saving** — finalized plans become open `Task`s, a central cross-machine to-do list.
- **Slim attack surface** — no compiler and no `pip` in the image (wheels only, nothing installed at runtime); rebuilt weekly against the current base image.

([Hooks & automation](https://github.com/markus7h/ai-rem/blob/main/docs/hooks-and-automation.md))

---

## Configuration (env)

Set in the Compose `.env`:

| Variable | Default | Purpose |
|---|---|---|
| `AI_REM_API_TOKEN` | — (**required**) | API token; server is fail-closed without it |
| `KG_PUBLIC_URL` | — | Public URL of the server |
| `PORT` | `3456` | TCP port |
| `HOST` | `::` | Bind address. The socket is dual-stack (`IPV6_V6ONLY=0`), so the container is reachable over IPv6 *and* the published IPv4 port. `0.0.0.0` for IPv4 only |
| `LADYBUG_DB_PATH` | `/data/kg.db` | Database path |
| `BACKUP_DIR` | `/backups` | Backup files |
| `MAX_BACKUPS` | `10` | Backups to keep |
| `AI_REM_OLLAMA_URL` | `http://mystorage.lan:11437` | LLM endpoint (OpenAI-compatible) for nightly cleanup / extraction. Defaults to the LiteLLM router rather than a GPU host directly, so a sleeping backend falls back instead of failing |
| `AI_REM_LLM_API_KEY` | — | Bearer token for that endpoint. Empty = no `Authorization` header. Also served to paired clients via `GET /api/client-config` (preferred over `llm_api_key` in the setup-config), so workstations store no LLM key |
| `AI_REM_TRUST_LOOPBACK` | `true` | `false` = loopback requests without `X-Forwarded-For` are no longer tokenless admin; in-container processes need a token too. Public paths like `/health` stay open |
| `AI_REM_CLIENT_LLM` | `all` | Who receives `llm_url`/`llm_api_key` via `/api/client-config`: `all`, `admin` or `off`. The server keeps using both for the cleanup. Unknown value = `off` |
| `AI_REM_UPDATE_CHECK` | `1` | `0` = don't look up the newest release on Docker Hub for `/manifest` (session-start update hint) |
| `AI_REM_ADMIN_USERS` | — | Further admin users (comma-separated), each with their own device token |
| `AI_REM_DENY_CONTEXTS` | — | Contexts the instance refuses to store, e.g. `private` |
| `AI_REM_DENY_TYPES` | — | Entity types the instance refuses to store, e.g. `Person` |
| `AI_REM_DENY_SECRETS` | `0` | `1` = reject entries with a recognisable secret (`Bearer …`, `token=…`) |
| `AI_REM_CLIENT_LLM_API_KEY` | — | Separate key served to clients instead of `AI_REM_LLM_API_KEY` |
| `AI_REM_PAIR_VAULT_TOKEN` | — | mykeyvault API token handed to paired clients via `/api/client-config` (with the vault URL from the setup-config). Empty = clients run mykeyvault over HTTP without the exec/file tools |
| `CLEANUP_LLM_MODEL` | `private-general` | Model name sent to `AI_REM_OLLAMA_URL` |
| `CLEANUP_TASK_RETENTION_DAYS` | `14` | Grace period before a task on `status=erledigt` is archived, counted from `extra.done_at` |
| `EMBED_API_KEY` | — | Bearer token for `EMBED_URL`. Empty = no `Authorization` header |
| `EMBED_URL` | — | Embedding backend. Empty = in-process (fastembed/MiniLM, bundled in `latest`). Set to an OpenAI-compatible `/v1/embeddings` URL to use an external service — required for `-slim` images. Switching backends re-computes all vectors on the next start; if the endpoint is down, entries are stored without a vector and the backfill catches up later |
| `EMBED_HTTP_MODEL` | `embed` | Model name sent to `EMBED_URL` |
| `EMBED_THRESHOLD` | `0.45` / `0.50` | Cosine cut-off for semantic hits. Default depends on the backend (in-process / `EMBED_URL`) |
| `EMBED_MAX_CHARS` | `2000` | Input is truncated to this length before embedding. fastembed truncates silently at the model limit; llama.cpp rejects oversized input with HTTP 500 instead |
| `LADYBUG_BUFFER_POOL_SIZE_MB` | `256` | Buffer pool in MiB. `0` sizes it to ~80 % of **host** RAM, ignoring the container `mem_limit`. 256 MiB is plenty for this database, including 1024-dim vectors from an external backend |
| `EMBED_ENABLED` | `1` | `0` disables semantic search entirely (lexical only) |
| `KG_REBUILD_MB` | `2048` | If kg.db exceeds this at startup, the server compacts it (dump → fresh DB → import) — there is no `VACUUM`. A guard from the Kuzu era, kept as a safety net |
| `EMBED_BACKFILL_PORTION` | `300` | Vectors written per database session. A Kuzu-era workaround for checkpoints that silently discarded writes; on LadybugDB the same pattern keeps all 1342 vectors in a 40 MB file. Kept for now because it also caps the memory peak during a restore |
| `EMBED_RECONCILE_SEC` | `3600` | How often the server backfills entities left without a vector, e.g. after a failed embedding call. `0` falls back to startup and nightly cleanup only |
| `KG_MAX_MB` | `4096` | Above this size the embedding backfill stops writing altogether — vectors are derived data and must not fill the disk |
| `KG_MIN_FREE_MB` | `1024` | Free disk space the backfill requires before it writes |

---

## What's new

The three most recent releases; the block is regenerated from
[CHANGELOG.md](https://github.com/markus7h/ai-rem/blob/main/CHANGELOG.md) on every
tagged build. Full history: [GitHub Releases](https://github.com/markus7h/ai-rem/releases).

<!-- CHANGELOG:START -->
<!-- CHANGELOG:END -->

---

## Documentation

Full documentation lives on GitHub:

- **[README](https://github.com/markus7h/ai-rem/blob/main/README.md)** (English) · **[README.de](https://github.com/markus7h/ai-rem/blob/main/README.de.md)** (Deutsch)
- [Architecture](https://github.com/markus7h/ai-rem/blob/main/docs/architecture.md) · [MCP tool reference](https://github.com/markus7h/ai-rem/blob/main/docs/mcp-tools.md)
- [Token savings](https://github.com/markus7h/ai-rem/blob/main/docs/token-savings.md) · [Authentication](https://github.com/markus7h/ai-rem/blob/main/docs/authentication.md)
- [Hooks & automation](https://github.com/markus7h/ai-rem/blob/main/docs/hooks-and-automation.md) · [Configuration](https://github.com/markus7h/ai-rem/blob/main/docs/configuration.md) · [Installation details](https://github.com/markus7h/ai-rem/blob/main/docs/installation.md)

## Related projects

- [tools-registry](https://github.com/markus7h/tools-registry) — MCP server exposing small scripts as tools via a central registry.
- [mykeyvault](https://github.com/markus7h/mykeyvault) — self-hosted secrets vault. ai-rem deliberately stores **no secrets**; credentials live in mykeyvault instead.

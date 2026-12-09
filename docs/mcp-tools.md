# MCP Tool Reference (ai-rem)

[← Back to README](../README.md) · German workflow reference: [`mcp-functions.md`](./mcp-functions.md)

The ai-rem MCP server keeps a **deliberately small MCP surface** (Issue #32): only the
four always-on tools below are listed in `tools/list`, so they cost very little
per-session context. At the start of each session Claude loads the relevant context via
`memory_get_context()` and saves new insights proactively with `memory_add` / `memory_relate`.

The remaining sixteen operations are **admin ops** — they stay full Python functions but are
no longer MCP tools. Reach them over HTTP via the generic dispatch route
`POST /api/tool` (body `{"name": "<tool>", "arguments": {…}}`, same Bearer auth as every
`/api/*` route) or, more conveniently, via the [`ai-rem` CLI](../bin/ai-rem) which wraps that
route. Setting `AI_REM_ADMIN_TOOLS=1` on the server re-registers all sixteen as MCP tools
(escape hatch).

## Always-on MCP tools (4)

| Tool | Description |
|---|---|
| `memory_get_context(topic, context, include_archived)` | Load relevant subgraph (tasks, projects, decisions, preferences) |
| `memory_search(query, context, include_archived, limit)` | Hybrid search over name + description: full-query and per-token lexical matching fused with semantic vector recall via reciprocal-rank fusion — corroborated entries rank first, name matches beat description matches |
| `memory_add(name, type, description, extra, context, pinned, supersedes)` | Create or update an entity. `pinned=True` → preference always appears at the top in `get_context`. Updating a changed `description` snapshots the previous state into `extra.history[]` (last 10, newest first). `supersedes="<old name>"` archives that entry and links it via `VERALTET_DURCH`. `extra` is **merged** into the stored dict, so keys you omit survive. On a `Task` the `status` is normalised to `offen | laufend | blockiert | erledigt` (synonyms mapped, unmappable free text kept in `extra.status_note`) — closing a task is `extra={"status": "erledigt"}`, archiving happens automatically after the grace period. For a `Preference` the name is an **area**: `extra={"add_wish": "…"}` appends the wish as a numbered point instead of replacing the description. A name that is not an active area is never created — it is stored as a suggestion (`extra.pending`) and approved in `/prefs`, at most `AI_REM_PREF_MAX` areas |
| `memory_relate(from, relation, to, extra)` | Create a relationship between two entities |

## Admin ops — via `ai-rem <cmd>` / `POST /api/tool` (16)

| Tool / CLI subcommand | Description |
|---|---|
| `memory_search_full` · `search-full` | Like `memory_search`, but returns the full description without the 400-char truncation |
| `memory_list` · `list` | List all entities |
| `memory_get_relations` · `relations` | Show all relationships of an entity |
| `memory_preference_update` · `preference-update` | Update preference fields without overwriting the description |
| `memory_project_context` · `project-context` | Load a project's full working context in one call: untruncated record incl. `extra` (paths/skills/rules) **plus** all directly related entities |
| `memory_set_project_context` · `set-project-context` | Create/update a project's working context as a `Project` entity — **field-wise merge** (omitted fields are kept; `""`/`[]` clears one) |
| `memory_archive` · `archive` | Archive an entry instead of deleting it (on a `Task` this also sets `status=erledigt`) — hidden from context/search/list by default, optionally compressed and linked via `VERALTET_DURCH` |
| `memory_unrelate` · `unrelate` | Delete a single relation (`from` `REL` `to`, directed) without touching either entity |
| `memory_merge` · `merge` | Fold a duplicate into the canonical entry: relations moved (removed from the duplicate), unique info appended, duplicate archived and linked via `DUPLIKAT_VON` |
| `memory_delete` · `delete --yes` | Remove an entity and its relationships |
| `memory_purge_archived` · `purge-archived --yes` | Permanently delete archived entries (destructive); `--keep-days N` spares recent ones |
| `memory_status` · `status` | Quick status: number of entities and relations |
| `memory_check_update` · `check-update` | Show the installed version and check Docker Hub for a newer one |
| `memory_project_index` · `POST /api/tool` only | Active projects as a JSON list `[{name, context, repos, dirs, keywords}]` — used by `ai-rem origin` to map a working directory / repo to a project |
| `memory_link_projects` · `link-projects` | Backfill: link open tasks without a project via the projects' `extra.keywords` (`TEIL_VON`, exactly one match). `dry_run=True` by default |
| `memory_normalize_task_status` · `POST /api/tool` only | One-off migration: rewrite legacy `extra.status` values of all tasks to the enum and backfill `extra.done_at`, without touching `updated_at`. `dry_run=True` by default |

`memory_get_context`, `memory_search` and `memory_list` hide archived entries by
default — opt in with `include_archived=true`.

## Entity Types

`Person` · `Project` · `Task` · `Tool` · `Problem` · `Solution` · `Decision` · `Preference` · `Topic`

## Context Separation

Each entity can be tagged with a `context`:
- `context="work"` — only visible in work sessions
- `context="intern"` — only visible in internal sessions (`"private"`, the former name, is still accepted and stored as `intern`)
- no tag — global, appears in all queries

The context is not guessed: auto-extraction and the SessionStart hook derive it (and the project) from the session's working directory and git remote/email — see [Session origin](hooks-and-automation.md#session-origin-cwd--project--context). For manual `memory_add` calls the SessionStart hook tells Claude which `context` to set.

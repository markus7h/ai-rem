# Hooks & automation

[← Back to README](../README.md)

ai-rem ships four Claude Code hooks that keep the graph fed and tidy without manual work:
**Auto-Memory** (session → graph), **Nightly cleanup** (dedup/archive), **Plan saving**
(plans → open tasks), and **Vault secret reminder** (auth failure → vault). All four are
deployed by the client setup script.

> **Where the hook sources live:** `hooks/*.py` in this repo — plain, lintable Python files.
> `server.py` reads them at import time and serves them unchanged under `/hooks/<name>.py`;
> the client setup fetches them from there. Edit the files, never a copy in `server.py`.
> The same applies to `scripts/setup.py` (served as `/setup.py`) and the web UI under
> `templates/*.html`.

> **SessionStart check (`system-check.py`):** all checks (ai-rem, token, SMB, MCP, settings,
> tools, LLM, embed, Auto-Memory, client files, session origin, cleanup) run **in parallel**
> under an overall deadline of 6 s. A check still running at the deadline appears as
> `<check> ⏱` in the status line; the order of the status line stays fixed. That way a
> hanging server or network never pushes the hook into Claude Code's hook timeout.
> The SMB check uses an installed `smb_automount` watchdog (tools-registry): a hanging or
> missing share kicks it immediately (`SMB ↻`), and Claude is told to call
> `smb_automount mode=reconnect` on file errors. The opencode plugin kicks it on load.

---

## Auto-Memory (PreCompact + SessionEnd → ai-rem)

The built-in Claude Code auto-memory (markdown file) is replaced by a transcript extractor that writes **structured entities and relations** into ai-rem.

**Flow:** `PreCompact` / `SessionEnd` hook → `ai-rem ingest --transcript <path>` → LLM (model `private-general` on `AI_REM_LLAMA_URL`, OpenAI-compatible `/v1/chat/completions`, default `http://mystorage.lan:11437` = LiteLLM router) extracts JSON → bulk-upsert via MCP → log to `~/.claude/auto-memory/<timestamp>.json`.

**CLI** (`bin/ai-rem`, pure stdlib — no venv needed, runs on any `python3 ≥3.8` on Windows/Linux/macOS):

```bash
ai-rem status
ai-rem search "auto-memory"
ai-rem show "<name>"   # full, untruncated description + extra + relations (via /export)
ai-rem list --type Decision
ai-rem ingest --transcript <session.jsonl> [--cwd <dir>] [--dry-run] [--model qwen]
ai-rem origin --cwd <dir> [--json]
ai-rem map-dir --dir <dir> --project <Project> [--context work|private]
```

**Anti-recursion:** transcripts under 500 chars are skipped, `/tmp/ai-rem-ingest.lock` prevents nested runs.

**Detached execution:** the hook re-spawns itself with `start_new_session=True` and returns within milliseconds — extraction on a local 24b model takes minutes, far longer than any sane hook timeout. Without this, session end would either block or the ingest would be killed mid-run. Each run is keyed by `<session_id>:<transcript_size>` in `.processed`, so `PreCompact` and the later `SessionEnd` of the same session are both ingested (keying by session id alone meant everything after the first compaction was silently dropped).

**Context budget:** `MAX_TOTAL_CHARS` (45k) must fit the llama-server context (`n_ctx=32768` for the 24b Mistral, ~16k tokens at 45k chars) alongside system prompt and answer. Oversized transcripts drop their **middle**, never the end — decisions and insights live at the end of a session; the first user message (the task) is always kept. Raise this only after checking `/props` on the llama-server.

**Failure-mode (md-fallback + catch-up):** if llama-server is unreachable, the session is not lost — a heuristic extraction is appended to `~/.claude/auto-memory/fallback.md` (imported into `CLAUDE.md` via `@`-import, so it stays in context) and the transcript is queued in `pending.jsonl`. As soon as llama-server is reachable again, `ai-rem catchup` (run by the SessionStart and PreCompact/SessionEnd hooks) re-ingests the queued sessions properly into ai-rem and **empties the md**. The hook never breaks `/compact` or session end; hard errors go to `~/.claude/auto-memory/errors.log`.

**Config dir:** every file in this section lives under `$CLAUDE_CONFIG_DIR/auto-memory`, else `~/.claude/auto-memory` — hook, extractor and SessionStart check all derive the path the same way. With multiple profiles (`CLAUDE_CONFIG_DIR=~/.claude-<profile>`) each profile gets its own log directory; the `@`-import of `fallback.md` in that profile's `CLAUDE.md` has to point at the same profile.

**Visibility:** each successful run writes `~/.claude/auto-memory/last-run.json`; the SessionStart check only surfaces the status `Auto-Memory ✓` — what was stored last stays in that file, not in the status line.

**Fault detection:** because the hook deliberately fails silently (rc=0, so it never breaks `/compact` or session end), a broken auto-memory used to stay invisible — it once ran dead for 7 weeks. The SessionStart check now compares the mtime of `last-run.json` against `errors.log` and reports on two channels: `Auto-Memory ❌ gestört` in the status line, plus the full diagnosis (last error, likely cause, log path) as `additionalContext` so the assistant sees it too and can raise it. Three conditions trigger it: **more than one** error since the last success, no `last-run.json` at all, or nothing stored for more than 7 days. A single failure is not reported: a router restart or a container rebuild produces one transient error that the next ingest clears, and a warning that stays up until some session happens to end successfully trains you to ignore it.

**Configuration env:**
- `AI_REM_ENDPOINT` — MCP URL (default `http://localhost:3456/mcp`)
- `AI_REM_LLAMA_URL` (alt name: `AI_REM_OLLAMA_URL`) — **optional override** of the LLM base URL. Since server 1.7 the hook and the CLI fetch `llm_url` per run from `GET /api/client-config` (authenticated with the device token); the env wins if set, `AI_REM_LLAMA_URL` taking precedence over `AI_REM_OLLAMA_URL`; `ollama_url` from `settings-template.json` is only the last fallback for a server < 1.7 (OpenAI-compatible, `/v1` appended internally; default `http://mystorage.lan:11437` = LiteLLM router, which covers sleeping GPU hosts with a fallback); model via `AI_REM_LLM_MODEL` (default `private-general` = model group on the router)
- `AI_REM_EXTRACT_THINKING` — `0` keeps thinking blocks (Claude `thinking`, opencode `reasoning`) out of the text sent to the LLM (default `1`). Secrets are not masked mechanically but blocked by a rule in the extraction system prompt: values for passwords, tokens, keys, private keys, IBANs and URL credentials must not reach the JSON. That is an instruction to the model, not a guarantee; the router runs in-house, so the transcript does not leave the building
- `AI_REM_LLM_API_KEY` — **optional override** of the router bearer token. The source is `llm_api_key` from `/api/client-config`, which the server takes from its own env `AI_REM_LLM_API_KEY` (preferred) or the setup-config; nothing writes it to a workstation any more (before 1.7 the setup put it into `~/.claude/settings.json` → `env` — `ai-rem update` removes that entry). Empty on both sides = no `Authorization` header (direct llama-server without `--api-key`). Use a virtual key with a budget, **not** the master key: it doubles as the admin UI password. Against a server < 1.7 the SessionStart check runs without a key and says so (`Server < 1.7`) instead of reporting a router failure.
- The reachability probe hits `/v1/models`, not `/health`: on the LiteLLM router `/health` is the admin endpoint and fires real test calls against *every* model including Kimi — paid traffic on every SessionStart
- `AI_REM_CLI` — explicit CLI path override (otherwise discovery via known mount paths and `$PATH`). The setup points this at `~/.local/share/ai-rem/bin/ai-rem`, the locally installed copy. If it points into a clone on a network share instead, the hook aborts silently with `ai-rem CLI not found` on every session end as soon as the mount stalls — rerun `/setup` in that case. Put it in the `env` block of `~/.claude/settings.json` so hooks inherit it.

**Task closing:** a done report in the transcript closes the stored `Task` by its exact name, even when the LLM labels the report a `Decision`/`Solution`. Done detection is negation-aware ("not merged yet" does not close anything), and a merge never reopens an `erledigt` task.

---

## Session origin (cwd → project + context)

Project and context of a session are **derived from the working directory and git**, not guessed by the LLM (`lib/origin.py`, shared by the CLI, the extractor and the SessionStart hook).

**Context**, first match wins:
1. Remote owner of the repo against the `git_accounts` rules (`[{owner, emails[], context}]` in the [setup-config](configuration.md), served as `context_rules` via `/api/client-config`; defaults `markusth-bi` → work, `markus7h` and `kaiguard` → private).
2. The repo's effective `git user.email` against `emails` of a rule (org repos).
3. A directory mapping stored with `ai-rem map-dir` (`Project` `extra.dirs`).
4. Otherwise: ask.

**Project:** the repo name from the remote (a worktree resolves to its main repo), matched against `Project` `extra.repos`, then `extra.dirs` prefixes, then a project of the same name. Without a repo or mapping the project stays open.

**SessionStart:** `system-check.py` resolves the origin in-process via `lib/origin.py` (falling back to `ai-rem origin --cwd <cwd> --json`) and adds a `## Session-Herkunft` section to `additionalContext` (which `context` to set on `memory_add`, which project tasks belong to). If the origin is unknown, Claude asks **once** via `AskUserQuestion` with suggestions and stores the answer with `ai-rem map-dir`. The home directory itself and temp/scratchpad directories never ask.

**Extraction:** the auto-memory hook passes `--cwd`, the opencode plugin writes `cwd` into its export, and `catchup` reads `cwd` from the transcript. The extractor then tags entities with the derived context and links new `Task`s `TEIL_VON` the origin project. It no longer creates `Project`s from the LLM output or overwrites project descriptions; only the origin project of a recognised repo is created if missing (with `extra.repos`), or gets the repo added.

---

## Nightly cleanup (non-destructive: archive, don't delete)

A daemon thread in the container runs a daily maintenance pass inside a time window (default 06:15–22:30 in `AI_REM_TZ`, default `Europe/Berlin`; configurable in the `/cleanup` web UI). It starts at the beginning of the window; a run missed because of a restart is caught up later in the same window. It detects duplicate and outdated entries (heuristics + llama-server when reachable) and **archives** them instead of deleting: the entry is tagged `archived`, optionally compressed (with the original preserved in `extra.original_descr`), and linked via `DUPLIKAT_VON` / `VERALTET_DURCH`. Archived entries are hidden from `memory_get_context`/`search`/`list` by default (opt in with `include_archived=true`) but remain reachable for history via `memory_get_relations`. **Preferences, pinned and already-archived entries are never touched.** Every run backs up first; the log is viewable in the `/cleanup` web UI.

**Task lifecycle.** `extra.status` is normalised on write against the enum `offen | laufend | blockiert | erledigt` (synonyms such as `done`, `abgeschlossen`, `merged`, `deployed` are mapped; free text that maps to nothing goes to `extra.status_note` and the task stays visible as `laufend`). On the transition to `erledigt` the server records `extra.done_at` - the grace period hangs off that, not off `updated_at`, which every `memory_add` rewrites. After `CLEANUP_TASK_RETENTION_DAYS` (default 14) the nightly run archives the task. A completion marker that only appears in the description text ("ERLEDIGT: …") **never** archives on its own; it creates a pending item of kind `archive` in the review queue, and dismissing it sets `extra.done_marker_dismissed` so the suggestion does not come back. Conversely, `memory_archive` on a task also sets the status to `erledigt`, so the two axes cannot drift apart.

Ambiguous cases (and everything when llama-server was down at night) land in a review queue. A non-empty queue is surfaced at session start as an informational hint only (no auto-execution). You can resolve it two ways: **(a)** in the `/cleanup` web UI, where each pending item shows both descriptions with **Mergen/Archivieren** (apply) and **Verwerfen** (keep both) buttons (`POST /api/cleanup/resolve`); or **(b)** the `/memory-cleanup` slash command, which has Claude resolve the entries with judgment. Both use the same non-destructive `memory_merge` / `memory_archive` operations — nothing is deleted.

### Staleness check (infrastructure facts)

The same pass also looks for entries whose **content** has rotted — network setup, services, devices: IP addresses, `host:port`, container and port lists, versions. Three stages, cheap to expensive: a regex prefilter for perishable facts in `descr`, then the verification age, then a llama-server judgment on whether the entry actually asserts facts that can change in reality (conceptual and conventional knowledge is filtered out).

**Never automatic:** suspects only ever land in the review queue as a `verify` pending item — with **Passt noch** (checked, still current) and **Verwerfen** buttons. Via `/memory-cleanup` the rule is: verify live (`ssh`, `docker ps`, port check) and correct on mismatch; anything that cannot be verified stays in the queue for the user.

The verification age deliberately is **not** `updated_at`: every `memory_add` resets it, even for a one-clause addition — "last written" is not "last checked against reality". It counts from the most recent date in `extra`: `verify_checked` (set by the check itself), otherwise the organically grown markers `geprueft_am`, `verifiziert_am`, `korrigiert_am`, `erhoben_am`, `gemessen_am`; only if none exist does `updated_at` count. `verify_checked` is set on every outcome (LLM says "current", user clicks "Passt noch" or dismisses) and acts as a cooldown — without it the same entry would be back in the queue every night. Entries whose `descr` starts with `VERALTET` are skipped.

- `CLEANUP_VERIFY_AFTER_DAYS` — verification age at which an entry is proposed (default `90`)
- `CLEANUP_VERIFY_MAX_PER_RUN` — candidates per night, oldest first (default `5`; keeps queue and LLM load small)

> **LLM reachability:** the nightly judge needs `AI_REM_OLLAMA_URL` to point at a reachable endpoint; the judged model comes from `CLEANUP_LLM_MODEL` (default `private-general`). In the bundled `docker-compose.yml` it defaults to `http://mystorage.lan:11437` (override per deployment via `.env`). If unset/unreachable, the cleanup still runs but every ambiguous pair is pushed to the review queue instead of being auto-judged (`ollama_used=false` in the run log).
>
> **Cleanup window vs. host sleep schedule:** the run also backfills missing embedding vectors at the end (`EMBED_URL`). If the llama-server or the embedding service lives on a host that sleeps at night, the window must lie inside its waking hours — otherwise both go nowhere: the judge stays silent (`ollama_used=false`), the backfill fails with `No route to host`. As a safety net the run waits while the LLM is unreachable (retry every 15 min) and only starts without it in the last 30 minutes of the window. The hourly reconcile (`EMBED_RECONCILE_SEC`) catches `embed_pending` up again anyway, but the judge only runs once a day.

---

## Plan saving (ExitPlanMode → ai-rem)

A `PostToolUse` hook on `ExitPlanMode` (`hooks/save-plan.py`) stores every finalized plan as an **open `Task`** in ai-rem, so plans become a central, cross-machine list instead of just slug files under `~/.claude/plans/`. The `system-check.py` SessionStart hook surfaces these open `Task`s (plans included) automatically, so a new session opens with the list right there — or ask *"any open plans?"* to pick one.

**Fields** come from a small frontmatter block Claude writes at the top of each plan file (no prose guessing):

```
---
name: "Plan: <title>"
description: "<one short sentence>"
status: offen
---
```

The hook reads the newest plan file's frontmatter and upserts via `memory_add` (`type: Task`, `extra.kind=plan`, `extra.plan_file`, `extra.status`). Upsert is keyed by `name`, so re-finalizing a plan never duplicates; `status` and `created` are only set on creation, so a revision never reopens a closed plan task (an explicit `status` in the frontmatter still applies). A plan is closed via its status - `memory_add(name, "Task", extra={"status": "erledigt"})`, `ai-rem close <name>` on the CLI, or the done button in the `/tasks` UI; the nightly run archives it afterwards. The status lives in ai-rem, so it stays consistent across machines. Fail-silent: never blocks `ExitPlanMode`.

**Install:** deployed automatically by the client setup — `install_hooks()` fetches `save-plan.py` to `~/.claude/hooks/` (chmod +x) and registers the `PostToolUse: ExitPlanMode` hook in `~/.claude/settings.json`. No manual step (the file header documents the standalone install for reference).

---

## Vault secret reminder (auth failure → vault)

A `PostToolUse` hook on `Bash` (`hooks/vault-secret-reminder.py`, timeout 5) scans the output of every Bash command for auth/credential failures, so the agent reaches for mykeyvault instead of asking the user to log in interactively. The trigger: an expired GitHub PAT once made the agent ask the user to run `gh auth login`, even though a matching PAT was sitting right there in the vault and would have worked immediately.

**Patterns:** a regex checks the command output for signs of an auth failure — `HTTP 401`, `401 Unauthorized`, `403 Forbidden`, `gh auth login`, `Permission denied (publickey)`, `Bad credentials`, `invalid token`, `token expired`, `could not read Username`, among others. It reads the output defensively from `tool_response`/`tool_output` (the field name and shape vary by version: a plain string, a dict with `stdout`/`stderr`, or a list).

**On a hit**, it injects a reminder via `additionalContext`: fetch the secret from the vault (mykeyvault — `vault_list_items` to find it, `vault_run_with_secret` injects it value-blind as an env var, `vault_run_with_secret_file` for SSH keys/PEM files) instead of asking the user for a token, password, or interactive login. Only ask the user once nothing matching is found in the vault.

**Display commands** (`git diff/log/show/blame`, `gh … view/diff/list`, `grep`, `cat`, …) are exempt — there an auth pattern is almost always quoted text, not a real failure. Only the *leading* command counts: `gh api … | tail -2` is a real call whose output merely gets truncated, and must not lose the reminder.

**Fail-silent:** it never blocks a Bash call. A false positive costs one superfluous context line; a missed vault lookup costs one avoidable question back to the user. A built-in self-test is available via `python3 hooks/vault-secret-reminder.py --selftest`.

**Install:** deployed automatically by the client setup like the other hooks — `install_hooks()` fetches `vault-secret-reminder.py` to `~/.claude/hooks/` (chmod +x) and registers the `PostToolUse: Bash` hook in `~/.claude/settings.json` — but only when mykeyvault is registered in `~/.claude.json` or enabled as a plugin. In an ai-rem-only setup the hook is not deployed and an entry from an earlier run is removed, since its advice would point at a vault that does not exist.

# Authentication

[← Back to README](../README.md)

All sensitive routes (`/mcp`, `/api/*`, `/export`, `/import`, `/ui`) require
authentication. The server is **fail-closed**: without `AI_REM_API_TOKEN` it
refuses to start. A request is authorized if **any** of these holds:

1. the path is public — `/health`, `/setup`, `/setup.py`, `/setup.ps1`, `/install`, `/setup-config` (secret fields filtered out), `/hooks/*`, `/bin/*`, `/lib/*`, `/cmd*`, `/login` (onboarding/login only, no private data);
2. it originates from **loopback** *and the request is not proxied* (no `X-Forwarded-For`). In a bridge-network container this effectively only covers in-container traffic (e.g. the healthcheck): tunneled/proxied requests arrive as the Docker gateway IP, not loopback. Behind a same-host reverse proxy (e.g. Caddy) the peer is `127.0.0.1` but `X-Forwarded-For` is set, so the token is still required. `AI_REM_TRUST_LOOPBACK=false` switches this rule off entirely: then in-container processes need a token too (public paths such as `/health` stay open);
3. it carries `Authorization: Bearer <AI_REM_API_TOKEN>` (constant-time compared) — used by MCP clients (Claude's `/mcp` channel);
4. it carries a valid `ai_rem_session` cookie — used by the browser Web UI (see below).

## Web UI login

A browser cannot set an `Authorization` header when navigating, so the Web UI
uses a cookie. Open `/login`, enter the API token once, and the server sets an
**HttpOnly, Secure, SameSite=Lax** cookie that authorizes `/ui` and its
`/api/*` calls; `/logout` clears it. The cookie value is **not** the raw token
but a derived, UI-scoped value (`HMAC-SHA256(token, "ai-rem-ui-session")`), so the
`/mcp` Bearer never reaches the browser and the session auto-invalidates when the
token rotates. Because the cookie is `Secure`, the UI must be reached over HTTPS
(e.g. a Caddy `tls internal` vhost). Lifetime defaults to 30 days
(`AI_REM_UI_SESSION_TTL`, in seconds).

## Pairing a new machine (no SSH needed)

The installer gets its token the way `gh auth login` does: it starts a pairing
(`POST /api/pair/start`), shows a code like `K7QF-2M9X` and opens
`https://<server>/pair?code=…` (over SSH no browser is opened — open the URL on another
device instead). You approve it in the web UI — logged in, from any
device including your phone — and the installer collects the token exactly once
(`POST /api/pair/poll`). A pairing expires after 10 minutes, starts are rate-limited per
IP, approval needs the UI login, and every decision is logged in `/pair` ("recently
paired devices", `backups/paired-devices.json`).

What it hands over: a fresh device token for the approving user (or, as admin, for the user named in the dialog; see [Multiple users](#multiple-users)) — and nothing else is stored on the machine. The
installer puts it into the OS keychain; everything else a client needs (LLM-router key,
mykeyvault URL) comes per run from `GET /api/client-config`, authenticated with
that token (see [Configuration](configuration.md)). `/api/pair/poll` still returns
`vault_token`/`vault_url` when `AI_REM_PAIR_VAULT_TOKEN` is set and the token belongs to the admin — deprecated, only for
installers older than 1.7; the current installer ignores them and takes its own device token to the vault.

Order the installer tries: `AI_REM_TOKEN` env → SSH pull from `ssh_host` (silent, if an SSH
key is set up) → token already in the keychain → pairing → paste prompt. `ai-rem pair`
skips the keychain step and renews just the token on an installed machine — that is also
how you rotate a device token.

### Pairing without the installer (MCP entry only)

For clients deliberately run without `setup.py` and without hooks. mykeyvault is not
needed: the device token comes from pairing alone.

```bash
S=https://<server>
curl -s -XPOST $S/api/pair/start -H 'Content-Type: application/json' \
     -d '{"device":"laptop-anna","platform":"manual"}'
# → {"pair_id":"…","code":"K7QF-2M9X","verify_url":"…/pair?code=K7QF-2M9X"}
```

An admin approves `verify_url` in the web UI, entering the person's name in the "Nutzer"
field. The person then collects the token exactly once (within 10 minutes):

```bash
curl -s -XPOST $S/api/pair/poll -H 'Content-Type: application/json' -d '{"pair_id":"…"}'
# → {"state":"approved","ai_rem_token":"…"}   before that: {"state":"pending"}
```

Where the token lives is up to you: without the installer there is no keychain entry. The
simplest option is an environment variable referenced by the MCP config rather than the
token written into it in plain text:

- Claude Code (`.mcp.json`): `{"mcpServers": {"ai-rem": {"type": "http", "url": "https://<server>/mcp", "headers": {"Authorization": "Bearer ${AI_REM_TOKEN}"}}}}`
- OpenCode (`opencode.json`): `{"mcp": {"ai-rem": {"type": "remote", "url": "https://<server>/mcp", "headers": {"Authorization": "Bearer {env:AI_REM_TOKEN}"}}}}`

Check: `curl -s $S/api/token/verify -H "Authorization: Bearer $AI_REM_TOKEN"` →
`{"user": "anna", "admin": false}`. Without hooks there is no automatic extraction and no
context at session start; per the server instructions the model calls
`memory_get_context` itself. Revoke as usual with `ai-rem token revoke`.

### Other services: `GET /api/token/verify`

Services such as tools-registry accept the person's ai-rem device token instead of a
shared service token and check it here: `200 {"user": "…", "admin": true|false}` or
`401`. Only the `Authorization: Bearer` header counts — loopback trust and the UI cookie
confirm nothing, and the response contains no secrets. `ai-rem token revoke` thereby locks
these services too (after their cache, e.g. 60 s).

## Multiple users

One server, one shared graph, several people. **Tasks and Preferences belong to the user
who created them** and are visible only to that user, in `memory_get_context`, search,
relations, `/tasks` and `/prefs`. Everything else (Project, Tool, Solution, Decision,
Problem, Topic, Person) stays shared. Every entity has an `owner` column: `''` = shared,
otherwise the user name.

- **Admin** is whoever holds `AI_REM_API_TOKEN`; the name comes from `AI_REM_ADMIN_USER`
  (default `markus`). Loopback without `X-Forwarded-For` also counts as admin. On upgrade,
  all existing Tasks and Preferences are assigned to the admin, so nothing changes for them.
- **Personal instead of shared:** `context` (work/private/global) says *what* an entry is
  about and steers what a session gets to see. *Who may see it* is `owner`. With
  `memory_add(..., personal=True)` a Topic, Decision etc. belongs to you alone, e.g. your
  time sheet in the work context: colleagues find it neither in search nor in context.
  The extractor sets it for time sheets, salary, leave/sickness, applications and
  assessments of colleagues. `personal=False` shares your own entry again; only an admin
  may make a shared entry personal.
- **More admins:** `AI_REM_ADMIN_USERS=anna,ben` makes these users admins with their own
  device token (export, backups, cleanup, approvals at `/pair`). Their Tasks and
  Preferences stay their own, and the log shows the right name.
- **What the instance does not store** (team setups): `AI_REM_DENY_CONTEXTS=intern` rejects
  entries with that context, `AI_REM_DENY_TYPES=Person` whole types, `AI_REM_DENY_SECRETS=1`
  entries with a recognisable secret (`Bearer …`, `token=…` with a digit in the value). This
  applies to `memory_add`, context changes and imports (matches are skipped); every
  rejection is logged. Secrets in free text are caught primarily by the extraction prompt;
  the server check is the safety net below it.
- **Adding a user:** run the installer on their machine and approve the code at `/pair`
  as admin, entering the user name in the "Nutzer" field. The server mints a new
  **device token** for that user. Only its SHA-256 is stored, in `backups/users.json`, and
  pairing never hands out `AI_REM_API_TOKEN` any more. Non-admins can pair further devices
  for themselves only. The page states whose data the device will get, and a name that does
  not exist yet needs an extra confirmation ("create new user …?"), so a typo does not
  silently create a user. ai-rem cannot verify who is at the new device: comparing the code
  and knowing the person is up to whoever approves.
- **Names stay globally unique.** If a user writes to a name that belongs to someone else,
  `memory_add` refuses with a hint to pick another name. The same goes for relate, delete,
  archive and merge on another user's entity. The nightly cleanup never merges entries of
  two different users.
- **Admin only:** `/export`, `/import`, backups/restore, `/cleanup`, `/logs`, `/users`,
  `memory_purge_archived`, `memory_normalize_task_status` and `memory_link_projects`.
  `/api/client-config` returns the vault access only to the admin. `/browse` and `/graph`
  are open to every logged-in user and read `/api/graph`, which hides other users'
  personal entries (Task, Preference, `personal: true`); the full export stays with the admin.
- **Managing users:** `ai-rem token list` / `ai-rem token revoke <id>` (or `--user <name>`), `POST /api/tool` with `memory_user_list` (users and
  devices) and `memory_token_revoke` (`token_id` = hash prefix from the list, or `user` =
  all of that user's tokens), or in the Web UI under `/users` (table of all tokens with a
  revoke button per token). A revoked token and its Web UI cookie stop working at once;
  the data stays. The list shows when each token was last used (updated at most once a day),
  so a lost device stands out.
- **Re-pairing replaces:** pairing a device again (same user, same device name = hostname)
  removes its old token, so no dead tokens pile up. Tokens never expire on their own.

## OAuth (optional)

For remote MCP clients that only speak OAuth (e.g. a claude.ai connector), ai-rem can act
as an **OAuth 2.1 resource server**: it validates JWTs from an external identity provider
(Authelia, Authentik, Keycloak, Pocket ID, Entra ID …). ai-rem is *not* an authorization
server — login, consent and client registration stay with the IdP. Static tokens, pairing
and loopback keep working unchanged.

| Variable | Default | Meaning |
|---|---|---|
| `AI_REM_OAUTH_ISSUER` | empty = off | OIDC issuer; keys come from its `/.well-known/openid-configuration` (`jwks_uri`) |
| `AI_REM_OAUTH_AUDIENCE` | `KG_PUBLIC_URL` + `/mcp` | required `aud` of the token |
| `AI_REM_OAUTH_USER_CLAIM` | `preferred_username` | claim that names the ai-rem user (a-z 0-9 _ -) |
| `AI_REM_OAUTH_USERS` | empty = any | comma-separated allowlist |

- Checked: signature (RS256/ES256/EdDSA only — no `none`, no HS*), `iss`, `aud`, `exp`/`nbf`
  (60 s skew). Unknown `kid` reloads the JWKS (key rotation).
- The claim value is the ai-rem user: `markus` from the IdP sees the same private
  tasks/preferences as the paired devices of `markus`; admins are `AI_REM_ADMIN_USER` and `AI_REM_ADMIN_USERS`.
- Discovery: `/.well-known/oauth-protected-resource` (RFC 9728); a 401 carries
  `WWW-Authenticate: Bearer resource_metadata="…"`.
- IdP requirements: authorization code + PKCE and a configurable audience (resource
  indicator). Without dynamic client registration (e.g. Authelia) create the client
  manually and enter client ID/secret in the connector's advanced settings.
- Publicly reachable? Expose only `/mcp` and `/.well-known/*` through the reverse proxy;
  keep `/setup`, `/pair`, `/install` and the web UI LAN-only.

## One secret per device — the OS keychain

Since 1.7 the ai-rem token is the only secret on a workstation, and it lives in the
platform keychain (`lib/keychain.py`, shipped with the CLI): service `ai-rem`, account
`device-token` (`AI_REM_KEYCHAIN_ACCOUNT` overrides the account, e.g. for tests).

| Platform | Backend | Notes |
|---|---|---|
| macOS | Keychain (`security`) | The command goes to `security -i` over stdin, so the token never appears in `ps`. Items created this way are readable later without a GUI prompt. If the login keychain is locked (SSH session without GUI login, rc 36) or `security` times out, the backend falls back to the file — visible in `ai-rem doctor`; `token --forget` stays strict |
| Linux | libsecret (`secret-tool`) | GNOME Keyring, KWallet via portal. Without a D-Bus session or an unlocked keyring the store falls back to the file backend and says so |
| Linux fallback | File `$XDG_CONFIG_HOME/ai-rem/keyring/<account>` (0600 in a 0700 dir) | Used when `secret-tool` is missing or has no session. `ai-rem doctor` and `client.json` → `keychain` show `Datei (0600) …` so the degradation stays visible |
| Opt-in file (any OS) | Same file as the Linux fallback | `AI_REM_KEYCHAIN_BACKEND=file` or `"keychain_backend": "file"` in `client.json` — for machines used only over SSH, where the macOS login keychain stays locked without a GUI login. Precedence: env > `client.json` > OS default; `install`/`update`/`pair` persist a set env into `client.json`, after which the choice also applies to proxies started without that env. The token never sits in the shell environment; only ai-rem reads the file |
| Windows | Credential Manager (`advapi32`) | Target `ai-rem/<account>`, UTF-16LE blob — what `cmdkey`/PowerShell expect |

Every consumer resolves the token in the same order:
1. `AI_REM_TOKEN` in the environment — a deliberate override (CI, one-off scripts);
2. the keychain;
3. legacy plain text, **read only**: `token_file` from an old `client.json`, then
   `mcpServers.ai-rem.headers.Authorization` in `~/.claude.json`. Both print a hint that
   `ai-rem update` migrates them; nothing writes there any more.

`ai-rem token` prints the resolved token (for `/login` or `curl`), `echo <token> | ai-rem
token --store` writes it to the keychain (stdin, never argv), `ai-rem token --forget`
removes it. The SessionStart hook reports the source as `token ✓ (Keychain)`,
`token ✓ (Env)`, `token ⚠ Klartext-Legacy → ai-rem update` or `token ❌ fehlt → ai-rem pair`.

The MCP frontends never see the token either: Claude Code and opencode start `ai-rem
mcp-proxy`, a stdio MCP server that reads the keychain and bridges to the HTTP endpoint,
and `ai-rem vault-mcp`, which fetches the vault access from `/api/client-config` and
`exec`s the mykeyvault MCP with it in its environment. A `401` from the server surfaces as
a JSON-RPC error with the hint `ai-rem pair`.

**Vault access per person:** since mykeyvault v1.6.0 the vault also accepts the caller's
own device token — `vault-api` asks ai-rem's verifier route (`GET /api/token/verify` via
`VAULT_VERIFY_URL`) about any bearer it does not know. A non-admin therefore needs no
shared vault token: `/api/client-config` gives them the `vault_url` and their own device
token is the access, revoked in one place (`memory_token_revoke`). The shared
`AI_REM_PAIR_VAULT_TOKEN` stays an admin matter — it is the master key, not the access.
Scripts that need an environment pull the same access with `eval "$(ai-rem vault-env)"`
instead of a hand-maintained env file: it prints the two lines `VAULT_API_URL` and
`VAULT_API_TOKEN` that `llm-stack/deploy.sh` and `rotate-keys.py` already read. Keep the
`eval` inside the subshell — evaluating it in your current shell would leave the token
overridden for good. Whoever gets in sees the whole vault: an
item allow-list per person is deliberately not part of this.

Following the same pattern, `ai-rem run` supplies any local stdio MCP server with secrets
from mykeyvault without them ever sitting on the workstation:

```bash
ai-rem run --secret "tools-registry api token=TOOLS_REGISTRY_TOKEN" -- node server/index.mjs
```

For each `--secret ITEM=ENV` (repeatable, split at the last `=`) the CLI fetches the
item's password field via `GET <vault_url>/secret/<item>` and `exec`s the command with the
variable in its environment. A missing item or an unreachable vault aborts with exit 1
(the message names the item, never the secret) — Claude Code then shows
`CONNECTION_CLOSED` instead of a server silently running without a token. Limitation:
`/api/client-config` returns vault data only for admin tokens, so `run` works for the
vault owner only.

## Headless operation (SSH only)

A Mac used only over SSH has no unlocked login keychain — and the proxies Claude Code or
opencode start via `/bin/sh` never see variables from `~/.zshenv`. So, once, in a shell
with the variable set:

```bash
AI_REM_KEYCHAIN_BACKEND=file ai-rem update   # persists keychain_backend=file in client.json
```

Pairing without a browser: `ai-rem pair` prints code and URL but does not open a browser
over SSH — open the URL on another device. Or hand over the token directly:
`AI_REM_TOKEN=<token> ai-rem pair` or `echo <token> | ai-rem token --store`, for further
services `echo <token> | ai-rem svc token <name> --store`. Then restart Claude Code/opencode:
running proxies keep the old lib and the old backend choice. `ai-rem doctor` shows the
active backend (`Keychain: …`) with the `client.json` value and warns when the macOS
keychain and the file hold different tokens.

## Token source on the server — [mykeyvault](https://github.com/markus7h/mykeyvault)

The token is stored once in the vault as item `ai-rem-api-token` (single source of truth).
`deploy.sh` pulls it from the vault at deploy time and writes it into the remote `.env` —
server startup stays independent of the vault's runtime state. Clients no longer talk to
the vault for the ai-rem token at all; they get it through pairing (or SSH) once and keep
it in the keychain.

Generate a token manually (if not using the vault): `openssl rand -hex 32`.

## Other services — `svc_auth` and `ai-rem svc`

Other MCP services can use the same model through `lib/svc_auth.py` (vendored into
each service; `scripts/sync-svc-auth.sh <dir>…` copies it, `--check` reports drift). Each
instance reads `<PREFIX>_API_TOKEN` (fail-closed), optionally `<PREFIX>_PUBLIC_URL`
(base for the pairing link) and `<PREFIX>_UI_SESSION_TTL`. Rules are those listed
above: public login/pairing paths, loopback without `X-Forwarded-For`, Bearer, and the
UI cookie `<name>_session` = `HMAC(token, "<name>-ui-session")`.

On the client, the ai-rem CLI handles these services too:

| Command | Purpose |
|---|---|
| `ai-rem svc pair <name> --url https://<dienst>` | pairing in the browser; token → keychain account `svc-<name>`, URL → `client.json` `services` |
| `ai-rem svc proxy <name>` | stdio MCP server for Claude Code/opencode (`<url>/mcp`) |
| `ai-rem svc token <name> [--header\|--store\|--forget]` | print or maintain the token (`--store` reads stdin) |
| `ai-rem svc list` | paired services and token status (also in `ai-rem doctor`) |

Token order: env `<NAME>_TOKEN` (e.g. `MY_SVC_TOKEN` for `my-svc`) → keychain. Credentials are
checked through a verifier interface (`StaticTokenVerifier` today), so a later OIDC/JWT
verifier plugs in without changing the gate.

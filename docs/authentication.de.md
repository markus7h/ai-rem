# Authentifizierung

[← Zurück zur README](../README.de.md)

Alle sensiblen Routen (`/mcp`, `/api/*`, `/export`, `/import`, `/ui`) verlangen
Authentifizierung. Der Server ist **fail-closed**: ohne `AI_REM_API_TOKEN` startet
er nicht. Ein Request ist autorisiert, wenn **eine** Bedingung gilt:

1. Der Pfad ist public — `/health`, `/setup`, `/setup.py`, `/setup.ps1`, `/install`, `/setup-config` (Secret-Felder herausgefiltert), `/hooks/*`, `/bin/*`, `/lib/*`, `/cmd*`, `/login` (nur Onboarding/Login, keine privaten Daten);
2. die Herkunft ist **Loopback** *und der Request ist nicht proxied* (kein `X-Forwarded-For`). Im Bridge-Netz deckt das faktisch nur containerinternen Verkehr ab (z. B. den Healthcheck): getunnelte/proxied Requests kommen als Docker-Gateway-IP an, nicht als Loopback. Hinter einem Same-Host-Reverse-Proxy (z. B. Caddy) ist die Peer-IP zwar `127.0.0.1`, aber `X-Forwarded-For` ist gesetzt → der Token wird trotzdem verlangt. `AI_REM_TRUST_LOOPBACK=false` schaltet diese Regel ganz ab: dann brauchen auch Prozesse im Container einen Token (public Pfade wie `/health` bleiben offen);
3. er trägt `Authorization: Bearer <AI_REM_API_TOKEN>` (konstant-zeitlicher Vergleich) — von MCP-Clients (Claudes `/mcp`-Kanal);
4. er trägt ein gültiges `ai_rem_session`-Cookie — von der Browser-Web-UI (siehe unten).

## Web-UI-Login

Ein Browser kann beim Navigieren keinen `Authorization`-Header setzen, daher nutzt
die Web-UI ein Cookie. `/login` öffnen, den API-Token einmal eingeben — der Server
setzt ein **HttpOnly-, Secure-, SameSite=Lax-**Cookie, das `/ui` und dessen
`/api/*`-Calls autorisiert; `/logout` löscht es. Der Cookie-Wert ist **nicht** der
rohe Token, sondern ein abgeleiteter, UI-gescopeter Wert
(`HMAC-SHA256(token, "ai-rem-ui-session")`) — so liegt der `/mcp`-Bearer nie im
Browser, und bei Token-Rotation wird die Session automatisch ungültig. Da das
Cookie `Secure` ist, muss die UI über HTTPS erreicht werden (z. B. ein Caddy-`tls
internal`-vHost). Lebensdauer standardmäßig 30 Tage (`AI_REM_UI_SESSION_TTL`, in
Sekunden).

## Neuen Rechner koppeln (ohne SSH)

Der Installer holt seinen Token wie `gh auth login`: Er startet eine Kopplung
(`POST /api/pair/start`), zeigt einen Code wie `K7QF-2M9X` und öffnet
`https://<server>/pair?code=…` (über SSH wird kein Browser geöffnet — die URL dann an einem
anderen Gerät aufrufen). Du gibst sie in der Web-UI frei — eingeloggt, von jedem
Gerät, auch vom Handy — und der Installer holt den Token genau einmal ab
(`POST /api/pair/poll`). Eine Kopplung läuft nach 10 Minuten ab, Starts sind je IP
begrenzt, die Freigabe verlangt den UI-Login, und jede Entscheidung wird protokolliert
(`/pair` „Zuletzt gekoppelte Geräte“, `backups/paired-devices.json`).

Was übergeben wird: ein frischer Gerätetoken für den freigebenden Nutzer (oder, als Admin, für den im Dialog eingetragenen Nutzer; siehe [Mehrere Nutzer](#mehrere-nutzer)) — und mehr wird auf dem Rechner nicht gespeichert.
Der Installer legt ihn im OS-Keychain ab; alles Weitere, was ein Client braucht
(LLM-Router-Key, mykeyvault-URL), kommt pro Lauf von `GET /api/client-config`,
authentifiziert mit genau diesem Token (siehe [Konfiguration](configuration.de.md)).
`/api/pair/poll` liefert bei gesetztem `AI_REM_PAIR_VAULT_TOKEN` und Admin-Token weiterhin
`vault_token`/`vault_url` — deprecated, nur für Installer vor 1.7; der aktuelle Installer
ignoriert die Felder und geht ohne geteilten Token mit dem eigenen Gerätetoken zum Vault.

Reihenfolge im Installer: Env `AI_REM_TOKEN` → SSH-Pull von `ssh_host` (still, wenn ein
SSH-Key eingerichtet ist) → Token bereits im Keychain → Kopplung → Eingabe. `ai-rem pair`
überspringt die Keychain-Stufe und erneuert auf einem eingerichteten Rechner nur den
Token — so rotiert man auch einen Geräte-Token.

### Ohne Installer koppeln (nur MCP-Eintrag)

Für Clients, die bewusst ohne `setup.py` und ohne Hooks laufen. mykeyvault ist dafür nicht
nötig: Der Gerätetoken kommt allein aus der Kopplung.

```bash
S=https://<server>
curl -s -XPOST $S/api/pair/start -H 'Content-Type: application/json' \
     -d '{"device":"laptop-anna","platform":"manuell"}'
# → {"pair_id":"…","code":"K7QF-2M9X","verify_url":"…/pair?code=K7QF-2M9X"}
```

Ein Admin gibt `verify_url` in der Web-UI frei und trägt dabei im Feld „Nutzer“ den Namen
der Person ein. Danach holt die Person den Token genau einmal ab (innerhalb von 10 Minuten):

```bash
curl -s -XPOST $S/api/pair/poll -H 'Content-Type: application/json' -d '{"pair_id":"…"}'
# → {"state":"approved","ai_rem_token":"…"}   vorher: {"state":"pending"}
```

Wo der Token landet, entscheidet ihr: Ohne Installer gibt es keinen Keychain-Eintrag. Am
einfachsten als Env-Variable, die die MCP-Konfiguration referenziert, statt ihn im
Klartext hineinzuschreiben:

- Claude Code (`.mcp.json`): `{"mcpServers": {"ai-rem": {"type": "http", "url": "https://<server>/mcp", "headers": {"Authorization": "Bearer ${AI_REM_TOKEN}"}}}}`
- OpenCode (`opencode.json`): `{"mcp": {"ai-rem": {"type": "remote", "url": "https://<server>/mcp", "headers": {"Authorization": "Bearer {env:AI_REM_TOKEN}"}}}}`

Prüfen: `curl -s $S/api/token/verify -H "Authorization: Bearer $AI_REM_TOKEN"` →
`{"user": "anna", "admin": false}`. Ohne Hooks gibt es keine automatische Extraktion und
keinen Kontext beim Sitzungsstart; `memory_get_context` ruft das Modell dann laut
Server-Instructions selbst auf. Widerrufen geht wie immer mit `ai-rem token revoke`.

### Andere Dienste: `GET /api/token/verify`

Dienste wie tools-registry akzeptieren den ai-rem-Gerätetoken der Person statt eines
geteilten Dienst-Tokens und prüfen ihn hier: `200 {"user": "…", "admin": true|false}` oder
`401`. Es zählt nur der Header `Authorization: Bearer` — Loopback-Trust und UI-Cookie
bestätigen nichts, die Antwort enthält keine Secrets. `ai-rem token revoke` sperrt damit
auch diese Dienste (nach deren Cache, z. B. 60 s).

## Mehrere Nutzer

Ein Server, ein gemeinsamer Graph, mehrere Personen. **Tasks und Preferences gehören dem
Nutzer, der sie anlegt**, und nur er sieht sie: in `memory_get_context`, in der Suche, in
den Relationen sowie unter `/tasks` und `/prefs`. Alles andere (Project, Tool, Solution,
Decision, Problem, Topic, Person) bleibt geteilt. Jede Entity hat eine Spalte `owner`:
`''` = geteilt, sonst der Nutzername.

- **Admin** ist, wer `AI_REM_API_TOKEN` hat; den Namen liefert `AI_REM_ADMIN_USER`
  (Default `markus`). Loopback ohne `X-Forwarded-For` zählt ebenfalls als Admin. Beim
  Update gehen alle bestehenden Tasks und Preferences an den Admin, für ihn ändert sich
  also nichts.
- **Persönlich statt geteilt:** `context` (work/private/global) sagt, *worum* es geht, und
  steuert, was eine Session zu sehen bekommt. Wer etwas *sehen darf*, regelt `owner`. Mit
  `memory_add(..., personal=True)` gehört auch ein Topic, eine Decision usw. nur dir,
  z. B. die Stundenabrechnung im work-Kontext: Kollegen finden sie weder in der Suche
  noch im Kontext. Der Extractor setzt das bei Abrechnung, Gehalt, Urlaub/Krankheit,
  Bewerbungen und Bewertungen über Kollegen selbst. `personal=False` teilt einen eigenen
  Eintrag wieder; einen geteilten Eintrag persönlich machen darf nur ein Admin.
- **Weitere Admins:** `AI_REM_ADMIN_USERS=anna,ben` macht diese Nutzer mit ihrem eigenen
  Gerätetoken zu Admins (Export, Backups, Cleanup, Freigaben unter `/pair`). Ihre Tasks und
  Preferences bleiben ihre eigenen, im Log steht der richtige Name.
- **Was die Instanz nicht speichert** (Teambetrieb): `AI_REM_DENY_CONTEXTS=intern` lehnt
  Einträge mit diesem Kontext ab, `AI_REM_DENY_TYPES=Person` ganze Typen,
  `AI_REM_DENY_SECRETS=1` Einträge mit erkennbarem Secret (`Bearer …`, `token=…` mit Ziffer
  im Wert). Das gilt für `memory_add`, Kontextwechsel und Import (Treffer werden
  übersprungen); jede Ablehnung steht im Log. Secrets in Freitext fängt in erster Linie der
  Extraktions-Prompt ab, der Server-Check ist das Netz darunter.
- **Nutzer anlegen:** Den Installer auf dem Rechner der Person starten und den Code als
  Admin unter `/pair` freigeben, dabei im Feld „Nutzer“ den Namen eintragen. Der Server
  erzeugt einen neuen **Gerätetoken** für diesen Nutzer. Gespeichert wird nur dessen
  SHA-256, in `backups/users.json`; `AI_REM_API_TOKEN` gibt die Kopplung nicht mehr heraus.
  Nicht-Admins können weitere Geräte nur für sich selbst koppeln. Die Seite nennt, auf
  wessen Daten das Gerät Zugriff bekommt. Ein noch unbekannter Name braucht eine
  Bestätigung („Neuen Nutzer … anlegen?“), damit ein Tippfehler nicht still einen Nutzer
  anlegt. Wer am neuen Gerät sitzt, kann ai-rem nicht prüfen: Code-Vergleich und Kenntnis
  der Person liegen beim Freigebenden.
- **Namen bleiben global eindeutig.** Schreibt ein Nutzer auf einen Namen, der einem
  anderen gehört, lehnt `memory_add` ab und bittet um einen anderen Namen. Dasselbe gilt
  für relate, delete, archive und merge auf fremden Entities. Der Nightly-Cleanup mergt nie
  Einträge zweier verschiedener Nutzer.
- **Nur Admin:** `/export`, `/import`, Backups/Restore, `/cleanup`, `/logs`, `/users`,
  `memory_purge_archived`, `memory_normalize_task_status` und `memory_link_projects`.
  `/api/client-config` liefert den Vault-Zugang nur an den Admin. `/browse` und `/graph`
  sind für jeden eingeloggten Nutzer offen und lesen `/api/graph`, das persönliche
  Einträge anderer Nutzer (Task, Preference, `personal: true`) ausblendet; der
  Vollexport bleibt beim Admin.
- **Verwaltung:** mit `ai-rem token list` / `ai-rem token revoke <id>` (oder `--user <name>`), per `POST /api/tool` mit `memory_user_list`
  (Nutzer und Geräte) und `memory_token_revoke` (`token_id` = Hash-Präfix aus der Liste,
  oder `user` = alle Tokens des Nutzers) oder bequem in der Web-UI unter `/users`
  (Tabelle mit allen Tokens, Widerruf-Button pro Token). Ein widerrufener Token und sein Web-UI-Cookie
  sind sofort ungültig; die Daten bleiben erhalten. Die Liste zeigt, wann jeder Token
  zuletzt benutzt wurde (höchstens einmal am Tag aktualisiert), damit ein verlorenes
  Gerät auffällt.
- **Neukoppeln ersetzt:** Wird ein Gerät erneut gekoppelt (gleicher Nutzer, gleicher
  Gerätename = Hostname), entfernt der Server dessen alten Token; tote Tokens sammeln sich
  so nicht an. Von selbst laufen Tokens nicht ab.

## OAuth (optional)

Für entfernte MCP-Clients, die nur OAuth können (z. B. ein claude.ai-Connector), arbeitet
ai-rem als **OAuth-2.1-Resource-Server**: Es prüft JWTs eines externen Identity Providers
(Authelia, Authentik, Keycloak, Pocket ID, Entra ID …). ai-rem ist *kein* Authorization
Server — Login, Consent und Client-Registrierung bleiben beim IdP. Static-Tokens, Kopplung
und Loopback funktionieren unverändert weiter.

| Variable | Default | Bedeutung |
|---|---|---|
| `AI_REM_OAUTH_ISSUER` | leer = aus | OIDC-Issuer; Schlüssel aus dessen `/.well-known/openid-configuration` (`jwks_uri`) |
| `AI_REM_OAUTH_AUDIENCE` | `KG_PUBLIC_URL` + `/mcp` | geforderte `aud` des Tokens |
| `AI_REM_OAUTH_USER_CLAIM` | `preferred_username` | Claim mit dem ai-rem-Nutzernamen (a-z 0-9 _ -) |
| `AI_REM_OAUTH_USERS` | leer = alle | kommagetrennte Allowlist |

- Geprüft werden Signatur (nur RS256/ES256/EdDSA — kein `none`, kein HS*), `iss`, `aud`,
  `exp`/`nbf` (60 s Toleranz). Unbekannte `kid` lädt den JWKS neu (Key-Rotation).
- Der Claim-Wert ist der ai-rem-Nutzer: `markus` aus dem IdP sieht dieselben privaten
  Tasks/Preferences wie die gekoppelten Geräte von `markus`; Admins sind `AI_REM_ADMIN_USER` und `AI_REM_ADMIN_USERS`.
- Discovery: `/.well-known/oauth-protected-resource` (RFC 9728); ein 401 trägt
  `WWW-Authenticate: Bearer resource_metadata="…"`.
- Anforderungen an den IdP: Authorization Code + PKCE und konfigurierbare Audience
  (Resource Indicator). Ohne Dynamic Client Registration (z. B. Authelia) den Client von
  Hand anlegen und Client-ID/Secret in den erweiterten Einstellungen des Connectors eintragen.
- Öffentlich erreichbar? Über den Reverse-Proxy nur `/mcp` und `/.well-known/*`
  freigeben; `/setup`, `/pair`, `/install` und die Web-UI bleiben im LAN.

## Ein Secret pro Gerät — der OS-Keychain

Seit 1.7 ist der ai-rem-Token das einzige Secret auf einer Workstation, und er liegt im
Keychain der Plattform (`lib/keychain.py`, wird mit der CLI ausgeliefert): Service
`ai-rem`, Account `device-token` (`AI_REM_KEYCHAIN_ACCOUNT` überschreibt den Account,
z. B. für Tests).

| Plattform | Backend | Hinweise |
|---|---|---|
| macOS | Keychain (`security`) | Das Kommando geht per stdin an `security -i`, der Token taucht nie in `ps` auf. So angelegte Items liest `security` später ohne GUI-Prompt. Ist der Login-Keychain gesperrt (SSH-Session ohne GUI-Login, rc 36) oder antwortet `security` nicht (Timeout), fällt das Backend auf die Datei zurück — sichtbar in `ai-rem doctor`; `token --forget` bleibt strikt |
| Linux | libsecret (`secret-tool`) | GNOME Keyring, KWallet via Portal. Ohne D-Bus-Session oder entsperrten Keyring fällt das Speichern auf das Datei-Backend zurück und sagt das auch |
| Linux-Fallback | Datei `$XDG_CONFIG_HOME/ai-rem/keyring/<account>` (0600 in einem 0700-Verzeichnis) | Greift, wenn `secret-tool` fehlt oder keine Session hat. `ai-rem doctor` und `client.json` → `keychain` zeigen `Datei (0600) …`, damit die Degradierung sichtbar bleibt |
| Opt-in-Datei (alle OS) | Dieselbe Datei wie beim Linux-Fallback | `AI_REM_KEYCHAIN_BACKEND=file` oder `"keychain_backend": "file"` in `client.json` — für Rechner, die nur per SSH genutzt werden; dort bleibt der macOS-Login-Keychain ohne GUI-Login gesperrt. Vorrang: Env > `client.json` > OS-Default; `install`/`update`/`pair` persistieren eine gesetzte Env in `client.json`, danach gilt die Wahl auch für Proxys, die ohne diese Env starten. Der Token steht nie in der Shell-Umgebung, nur ai-rem liest die Datei |
| Windows | Credential Manager (`advapi32`) | Target `ai-rem/<account>`, UTF-16LE-Blob — wie `cmdkey`/PowerShell es erwarten |

Jeder Verbraucher löst den Token in derselben Reihenfolge auf:
1. `AI_REM_TOKEN` im Env — bewusster Override (CI, Einmal-Skripte);
2. der Keychain;
3. Klartext-Altlasten, **nur lesend**: `token_file` aus einer alten `client.json`, dann
   `mcpServers.ai-rem.headers.Authorization` in `~/.claude.json`. Beide geben den Hinweis
   aus, dass `ai-rem update` migriert; geschrieben wird dort nichts mehr.

`ai-rem token` gibt den aufgelösten Token aus (für `/login` oder `curl`), `echo <token> |
ai-rem token --store` legt ihn im Keychain ab (stdin, nie argv), `ai-rem token --forget`
entfernt ihn. Der SessionStart-Hook meldet die Quelle als `token ✓ (Keychain)`,
`token ✓ (Env)`, `token ⚠ Klartext-Legacy → ai-rem update` oder `token ❌ fehlt → ai-rem pair`.

Auch die MCP-Frontends sehen den Token nie: Claude Code und opencode starten `ai-rem
mcp-proxy`, einen stdio-MCP-Server, der den Keychain liest und zum HTTP-Endpoint brückt,
und `ai-rem vault-mcp`, das den Vault-Zugang von `/api/client-config` holt und den
mykeyvault-MCP damit im Env per `exec` startet. Ein `401` vom Server kommt als
JSON-RPC-Fehler mit dem Hinweis `ai-rem pair` an.

**Zugang zum Vault je Person:** der Vault akzeptiert seit mykeyvault v1.6.0 auch das
eigene Gerätetoken — `vault-api` fragt unbekannte Bearer über `VAULT_VERIFY_URL` bei der
ai-rem-Verifier-Route (`GET /api/token/verify`) ab. Ein Nicht-Admin braucht deshalb keinen
geteilten Vault-Token: `/api/client-config` liefert ihm die `vault_url`, der Token ist das
eigene Gerätetoken, und gesperrt wird er an einer Stelle (`memory_token_revoke`). Der
geteilte `AI_REM_PAIR_VAULT_TOKEN` bleibt Admin-Sache — er ist die Vollmacht, nicht der
Zugang. Skripte, die eine Env brauchen, ziehen sich den Zugang mit `eval "$(ai-rem
vault-env)"` statt mit einer von Hand gepflegten env-Datei: die Ausgabe sind die zwei
Zeilen `VAULT_API_URL` und `VAULT_API_TOKEN`, die `llm-stack/deploy.sh` und
`rotate-keys.py` ohnehin lesen. In der eigenen Shell gilt das nur für die Subshell —
ein `eval` in der aktuellen Shell würde den Token dauerhaft überschreiben.
Wer durch ist, sieht den gesamten Vault — eine Item-Freigabe je Person gibt es bewusst
nicht.

Nach demselben Muster versorgt `ai-rem run` beliebige lokale stdio-MCP-Server mit Secrets
aus mykeyvault, ohne dass diese je auf der Workstation liegen:

```bash
ai-rem run --secret "tools-registry api token=TOOLS_REGISTRY_TOKEN" -- node server/index.mjs
```

Pro `--secret ITEM=ENV` (mehrfach erlaubt, Trennung am letzten `=`) holt die CLI das
Passwort-Feld des Vault-Items per `GET <vault_url>/secret/<item>` und startet das Kommando
per `exec` mit der Variable im Env. Fehlt ein Item oder ist der Vault nicht erreichbar,
bricht der Start mit Exit 1 ab (Meldung nennt das Item, nie das Secret) — Claude Code zeigt
dann `CONNECTION_CLOSED` statt eines Servers, der still ohne Token läuft. Einschränkung:
`/api/client-config` liefert die Vault-Daten nur für Admin-Tokens, `run` ist also nur für
den Vault-Besitzer nutzbar.

## Betrieb ohne GUI (nur SSH)

Ein Mac, der nur per SSH genutzt wird, hat keinen entsperrten Login-Keychain — und die
Proxys, die Claude Code oder opencode über `/bin/sh` starten, sehen keine Variablen aus
`~/.zshenv`. Deshalb einmalig in einer Shell mit gesetzter Variable:

```bash
AI_REM_KEYCHAIN_BACKEND=file ai-rem update   # persistiert keychain_backend=file in client.json
```

Kopplung ohne Browser: `ai-rem pair` zeigt Code und URL, öffnet über SSH aber keinen
Browser — die URL an einem anderen Gerät aufrufen. Oder den Token direkt übergeben:
`AI_REM_TOKEN=<token> ai-rem pair` bzw. `echo <token> | ai-rem token --store`, für weitere
Dienste `echo <token> | ai-rem svc token <name> --store`. Danach Claude Code/opencode neu
starten: laufende Proxys behalten die alte lib und die alte Backend-Wahl. `ai-rem doctor`
zeigt das aktive Backend (`Keychain: …`) samt Wert aus `client.json` und warnt, wenn
macOS-Keychain und Datei verschiedene Tokens halten.

## Token-Quelle am Server — [mykeyvault](https://github.com/markus7h/mykeyvault)

Der Token liegt einmalig im Vault als Item `ai-rem-api-token` (Single Source of Truth).
`deploy.sh` zieht ihn beim Deploy aus dem Vault und schreibt ihn in die Remote-`.env` — der
Serverstart bleibt unabhängig vom Laufzeitzustand des Vaults. Clients reden für den
ai-rem-Token gar nicht mehr mit dem Vault; sie bekommen ihn einmal per Kopplung (oder SSH)
und halten ihn im Keychain.

Token manuell erzeugen (ohne Vault): `openssl rand -hex 32`.

## Weitere Dienste — `svc_auth` und `ai-rem svc`

Weitere MCP-Dienste können dasselbe Modell nutzen über `lib/svc_auth.py`. Jeder Dienst
hat eine eigene Kopie; `scripts/sync-svc-auth.sh <verzeichnis>…` kopiert sie, `--check` meldet Abweichungen.
Jede Instanz liest `<PREFIX>_API_TOKEN` (fail-closed), optional `<PREFIX>_PUBLIC_URL`
(Basis für den Kopplungslink) und `<PREFIX>_UI_SESSION_TTL`. Es gelten die Regeln von
oben: öffentliche Login-/Kopplungspfade, Loopback ohne `X-Forwarded-For`, Bearer und das
UI-Cookie `<name>_session` = `HMAC(token, "<name>-ui-session")`.

Auf dem Client übernimmt die ai-rem-CLI diese Dienste mit:

| Befehl | Zweck |
|---|---|
| `ai-rem svc pair <name> --url https://<dienst>` | Kopplung im Browser; Token → Keychain-Konto `svc-<name>`, URL → `client.json` `services` |
| `ai-rem svc proxy <name>` | stdio-MCP-Server für Claude Code/opencode (`<url>/mcp`) |
| `ai-rem svc token <name> [--header\|--store\|--forget]` | Token ausgeben oder pflegen (`--store` liest von stdin) |
| `ai-rem svc list` | gekoppelte Dienste und Token-Status (auch in `ai-rem doctor`) |

Token-Reihenfolge: Env `<NAME>_TOKEN` (z. B. `MY_SVC_TOKEN` für `my-svc`) → Keychain. Geprüft wird
über eine Verifier-Schnittstelle (heute `StaticTokenVerifier`). Ein späterer OIDC/JWT-Verifier
lässt sich einstecken, ohne das Gate zu ändern.

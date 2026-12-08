# Architektur: ai-rem · mykeyvault · tools-registry

Drei zusammengehörige MCP-Systeme für den Claude-Code-Betrieb im LAN:

- **ai-rem** — persistentes Langzeit-Gedächtnis (Knowledge Graph) als FastMCP-Server mit eingebetteter LadybugDB.
- **mykeyvault** — Secrets-Verbund: Vaultwarden als Store, `vault-api` als Token-authentifiziertes REST-Gateway, `mykeyvault-mcp` als MCP-Frontend.
- **tools-registry** — lokaler MCP-Server, der Scripts als Tools registriert und sie live von einem zentralen HTTP-`tools-registry` bezieht.

Sie spielen so zusammen: Alle HTTP-MCP-Kanäle laufen über **Caddy** (TLS internal, `*.lan`) auf **mystorage**; authentifiziert wird mit **einem gemeinsamen Bearer-Token** (`ai-rem-api-token`), das ursprünglich aus Vaultwarden stammt und über `vault-api` verteilt wird. Die LLM-Aufrufe (Transcript-Extraktion, nächtliche Cleanup-Urteile, Embeddings) gehen an den **LiteLLM-Router** auf mystorage, der auf die GPU-Hosts myai/myubuntu verteilt und auf Kimi zurückfällt, wenn beide schlafen. **tools-registry** läuft als stdio-Prozess lokal auf dem Mac und synchronisiert seine Scripts per HTTP vom `tools-registry`.

```mermaid
flowchart TB
  subgraph MAC["Mac - Claude Code Client"]
    CC["Claude Code"]
    HOOKS["Hooks: system-check / auto-memory<br/>claude-md-guard<br/>vault-secret-reminder"]
    CLI["bin/ai-rem CLI"]
    TMCP["tools-registry (MCP stdio, lokal)"]
    CACHE[("~/.cache/tools-registry/scripts")]
  end

  subgraph UBU["myubuntu - 192.168.2.11"]
    OLLAMA["LiteLLM-Router :11437<br/>qwen (myai/myubuntu) + Kimi-Fallback"]
  end

  subgraph STORAGE["mystorage - 192.168.2.15 (Docker)"]
    CADDY["Caddy - Reverse-Proxy<br/>TLS internal, *.lan"]
    subgraph AIREM_C["Container: ai-rem :3456"]
      AIREM["FastMCP-Server<br/>/mcp · /ui · /api · /health"]
      LADYBUG[("LadybugDB<br/>/data/kg.db + /backups")]
    end
    subgraph KV["mykeyvault-Verbund"]
      KVMCP["mykeyvault-mcp :3458<br/>(MCP http)"]
      VAPI["vault-api :8223 to 8000<br/>FastAPI + bw serve :8087"]
      VW[("Vaultwarden :8222 to 80<br/>Secrets-Store")]
    end
    REG["tools-registry :3457<br/>HTTP Script-Verteiler<br/>/registry · /registry/file"]
  end

  %% MCP-Kanaele (Bearer-Token ai-rem-api-token)
  CC -- "MCP https://airem.lan/mcp" --> CADDY
  CC -- "MCP https://mykeyvault.lan/mcp" --> CADDY
  CADDY -- "Bearer-Token" --> AIREM
  CADDY -- "Bearer-Token" --> KVMCP
  CADDY -. "https://mykeyvault.lan/secret/* u. a. (pfadbasiert)" .-> VAPI
  CADDY -. "https://mykeyvault.lan (Rest)" .-> VW

  %% tools-registry lokal
  CC --> TMCP
  TMCP -- "Poll /registry (HTTP :3457)" --> REG
  TMCP --> CACHE
  TMCP -. "ai_rem_token: liest ~/.claude.json" .-> CC

  %% Hooks und CLI
  HOOKS -- "auto-memory to ai-rem ingest" --> CADDY
  CLI --> CADDY

  %% ai-rem Abhaengigkeiten
  AIREM --> LADYBUG
  AIREM -- "Extraktion + Nightly-Cleanup" --> OLLAMA

  %% Secrets-Fluss
  KVMCP -- "http://vault-api:8000 (intern)" --> VAPI
  VAPI -- "bw serve :8087" --> VW
  AIREM -. "Token-Quelle: Item ai-rem-api-token" .-> VAPI
```

## Repo-Struktur (ai-rem)

Was der Server ausliefert, liegt als echte Datei daneben — `server.py` liest es beim Import.
Fehlt eines der Verzeichnisse im Image (`COPY` im Dockerfile), startet der Container gar nicht
erst, statt später einzelne Routen zu verlieren.

| Pfad | Inhalt | Ausgeliefert als |
|---|---|---|
| `server.py` | MCP-Tools, HTTP-Routen, DB, Embeddings, Cleanup | — |
| `hooks/*.py` | die vier Claude-Code-Hooks | `/hooks/<name>.py` |
| `scripts/setup.py` | plattformneutrales Client-Setup | `/setup.py` |
| `templates/*.html` | Web-UI (ui, prefs, graph, browse, cleanup, install, login) | `/ui`, `/install`, … |
| `lib/` | CLI-Hilfen: MCP-Client, Transcript-Extraktor, Backup-Krypto | — |
| `bin/ai-rem` | CLI (reine stdlib) | — |

Diese Inhalte waren bis v0.8.7 String-Literale in `server.py` — knapp 2700 Zeilen, die weder
ruff noch ein Test je gesehen hat. Als Dateien werden sie normal geprüft.

## Komponenten

| Komponente | Host | Port | Protokoll / Zugang | Zweck |
|---|---|---|---|---|
| ai-rem | mystorage | 3456 | HTTP-MCP via `https://airem.lan/mcp` (Caddy), Bearer | Knowledge-Graph-Gedächtnis (FastMCP + LadybugDB), Web-UI, Backup/Cleanup |
| LadybugDB | mystorage | — | eingebettet in ai-rem | Entities/Relations (`/data/kg.db`), Backups (`/backups`) |
| mykeyvault-mcp | mystorage | 3458 | HTTP-MCP via `https://mykeyvault.lan/mcp` (Caddy, pfadbasiert), Bearer | MCP-Frontend für die Vault-Tools (kein Secret-Leak in den Kontext) |
| vault-api | mystorage | 8223→8000 | REST via `https://mykeyvault.lan` (Caddy, pfadbasiert: `/secret/*`, `/items*`, `/item/*`, `/ssh-key/*`, `/ssh-keys`, `/health`), Bearer | Token-Gateway um die Bitwarden-CLI; hält `bw serve` (`:8087`) entsperrt |
| Vaultwarden | mystorage | 8222→80 | `https://mykeyvault.lan` (Caddy, alle übrigen Pfade) | Eigentlicher Secrets-Store |
| tools-registry | mystorage | 3457 | reines HTTP (LAN-only, keine Auth) | Verteilt die Scripts (`/registry`, `/registry/file`) |
| tools-registry | Mac (lokal) | — | MCP stdio (Node-Prozess) | Registriert Scripts als Tools; pollt den Registry alle 5 s |
| LiteLLM-Router | mystorage | 11437 | HTTP (OpenAI-kompatibel) | Transcript-Extraktion + Nightly-Cleanup-Urteile für ai-rem. Routet auf die GPU-Hosts myai/myubuntu und fällt auf Kimi zurück, wenn beide schlafen (Container `llm-gateway`, geteilt mit weiteren Diensten/paperless-ai) |
| Caddy | mystorage | — | Reverse-Proxy, `tls internal` | Terminiert TLS für alle `*.lan`-Endpunkte |

**Auth:** ai-rem und mykeyvault-mcp teilen sich denselben Bearer-Token (`ai-rem-api-token`, als `MCP_AUTH_TOKEN`); `vault-api` verwendet ihn als `VAULT_API_TOKEN`. Der Token stammt aus Vaultwarden; der Server bekommt ihn per `deploy.sh` in die `.env`, Clients einmal per Geräte-Kopplung (oder SSH) in den OS-Keychain. Vault-Zugang und LLM-Router-Key holen Clients seit 1.7 pro Lauf über `GET /api/client-config`, gespeichert wird davon nichts.

Seit mykeyvault v1.6.0 hängt der Vault-Zugang nicht an diesem einen Token: `vault-api` fragt unbekannte Bearer über `VAULT_VERIFY_URL` an der ai-rem-Verifier-Route (`GET /api/token/verify`) ab und akzeptiert damit Gerätetoken je Person. Der MCP-Proxy reicht den Bearer seines Aufrufers durch, `vault-api` führt ein Access-Log (`access user=… aktion item=…`, niemals ein Secret-Wert). Der geteilte Token bleibt die Vollmacht des Admins. Zugang ist Inhalt — eine Item-Freigabeliste je Person gibt es bewusst nicht.

> **Hinweis:** `mykeyvault-mcp` läuft produktiv als HTTP-MCP-Container (`:3458`, `https://mykeyvault.lan/mcp`). Der Repo-Code (`mcp/src/index.ts`) zeigt noch die ältere stdio-Variante — das Repo hängt hier hinter der Produktion. Dieses Diagramm bildet die deployte Realität ab.
>
> **Hostnamen-Konvention (seit 2026-06-11):** Alles, was zu mykeyvault gehört, läuft unter dem einen Hostnamen `mykeyvault.lan` mit pfadbasiertem Caddy-Routing (`/mcp*` → mykeyvault-mcp, vault-api-Pfade → vault-api, Rest → Vaultwarden). Die früheren Spezial-Hostnamen `keyvault-mcp.lan` und `keyvault-api.lan` sind abgeschafft.

---
status: Phase 3 umgesetzt (2026-12-11), Phase 4 offen
erstellt: 2026-12-09
---

# Plan: Externes Embedding-Modell von bge-m3 auf harrier-oss-v1-270m umstellen

Betrifft nur Installationen mit `EMBED_URL` (externer, OpenAI-kompatibler Embedder). Der
Default ohne `EMBED_URL` (fastembed/MiniLM im Image) bleibt unverändert.

Der Betreiber stellt Harrier über seinen Router als eigenes Modell bereit (in der Referenz-
Installation die modellneutrale Gruppe `embedder`, parallel zur bisherigen `embed` = bge-m3;
frühere Fassungen dieses Plans nannten sie `embed-v2`). Welches Modell hinter der Gruppe
rechnet, meldet der Router (LiteLLM) in jeder Antwort im Header `x-litellm-model-name`. Leitplan,
Messwerte und die Modell-Fakten stehen im privaten Repo llm-stack (`EMBED-HARRIER-PLAN.md`).
Kurzfassung der Messung: auf einem deutschen Dokumentenkorpus fand Harrier-270m das richtige
Dokument unter den ersten 5 Treffern in 82 % statt 68 % der Fälle, bei 640 statt 1024
Dimensionen.

## Was ai-rem schon kann

- `EMBED_HTTP_MODEL` bzw. die Modellwahl in `/models` bestimmt das Modell.
- `EMBED_QUERY_PREFIX` / `EMBED_PASSAGE_PREFIX` setzen Präfixe (`_embed_texts`).
- `_embed_reset_on_dim_change()` (vor jedem Backfill) verwirft alle Vektoren, wenn sich die
  Dimension ändert; der Backfill rechnet sie neu. 1024 → 640 löst das also automatisch aus.
- Größen-Guards (`KG_REBUILD_MB`, `KG_MAX_MB`, `KG_MIN_FREE_MB`) und `EMBED_BACKFILL_PORTION`
  begrenzen das Wachstum von kg.db beim kompletten Neuschreiben der Spalte.

## Lücken

1. **Modellwechsel bei gleicher Dimension bleibt unbemerkt.** Der Docstring von
   `_embed_reset_on_dim_change` sagt, die Dimension decke auch einen Modellwechsel ab. Das
   stimmt nur, wenn sich die Dimension ändert (z. B. bge-m3 1024 → harrier-0.6b 1024 nicht).
2. **Präfix mit Zeilenumbruch.** Harrier verlangt `Instruct: <Aufgabe>\nQuery: ` mit echtem
   Zeilenumbruch. Ob der aus `.env`/Compose als Umbruch ankommt, ist nicht geprüft.
3. **Schwelle.** `EMBED_THRESHOLD` (Default 0,50 extern) ist an bge-m3 kalibriert. Harrier
   verteilt Kosinuswerte anders.
4. **Präfix frisst `EMBED_MAX_CHARS`.** `_embed_texts` kappt `prefix + text` auf
   `EMBED_MAX_CHARS`; ein Präfix von ~90 Zeichen kürzt lange Suchanfragen entsprechend. Für
   Anfragen unkritisch, aber in der Doku erwähnen.

## Phasen

### Phase 1: Code (ein PR)

1. **Modellkennung zu den Vektoren speichern.** Umgesetzt als `kg.db.embed-model.json` neben
   kg.db (Vektoren sind nicht Teil von Backups, sie leben und sterben mit kg.db). Kennung =
   Modell + Passagen-Präfix. Modell = Header `x-litellm-model-name` der Antwort; fehlt er
   (anderer Betreiber, llama-server direkt), der konfigurierte Name (`_models_cfg()["embed"]`,
   in-process `EMBED_MODEL`). So bleibt der Client bei einem neutralen Gruppennamen und
   erkennt trotzdem einen Modellwechsel dahinter. Bestand ohne Kennung übernimmt die aktuelle. `_embed_reset_on_dim_change` in `_embed_reset_on_model_change` umbauen:
   Reset, wenn Dimension **oder** gespeicherte Modellkennung abweicht. Reihenfolge wie heute
   beibehalten: erst Probe-Embedding erfolgreich, dann löschen (sonst räumt ein Ausfall des
   Dienstes die Vektoren ab, ohne neue rechnen zu können).
2. **`\n` in Präfixen.** `EMBED_QUERY_PREFIX`/`EMBED_PASSAGE_PREFIX` beim Lesen
   `replace("\\n", "\n")`. Test, der genau den Harrier-Präfix aus einer Env-Variable liest.
3. Tests: `tests/test_embed_backend.py` um Modellwechsel bei gleicher Dimension und den
   Präfix-Test erweitern; vorhandene Tests mit „bge-m3, 1024“ bleiben gültig.
4. Doku in README.md **und** README.de.md (Abschnitt „Embeddings: in-process or external“):
   Harrier als Beispiel mit Pflicht-Präfix, Hinweis auf Schwelle und automatisches
   Neu-Embedding; `.env.example` um auskommentiertes Beispiel ergänzen. CHANGELOG-Eintrag.

### Phase 2: Schwelle kalibrieren (vor dem Umschalten, ohne Produktivänderung)

Vorgehen wie bei der ersten Kalibrierung (Kommentar bei `EMBED_THRESHOLD`): Paraphrasen, wie
Nutzer wirklich fragen, gegen die Entities, die sie meinen.

1. 40 Paare (Frage → erwartete Entity) aus dem eigenen Bestand zusammenstellen. **Die Paare sind
   persönliche Daten und gehören nicht in dieses Repo**; als Datei außerhalb ablegen.
2. Mit einer Kopie des Bestands (Export) beide Modelle rechnen: Kosinus der richtigen Paare und
   der fremden Paare (p95). Schwelle so wählen, dass die Suche wie heute „lexik-first,
   semantisch auffüllen“ bleibt; bisher: richtige Treffer 0,43–0,66, fremde p95 0,48 → 0,50.
3. Präfix entscheiden. Vorab gemessen auf einem Aktenkorpus: ein fachspezifischer Präfix schlug
   den allgemeinen der Modellkarte deutlich (Top-5 82 % gegen 77 %). Darum zwei Kandidaten
   messen: den allgemeinen
   `Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery: `
   und einen eigenen, z. B.
   `Instruct: Given a question, retrieve memory entries (notes, decisions, solutions, references) that answer it\nQuery: `.
4. Ergebnis (Zahlen, gewählte Schwelle, Präfix) hier in Abschnitt „Messwerte“ eintragen und den
   Kommentar bei `EMBED_THRESHOLD` in server.py ergänzen.

### Phase 3: Umschalten (Betrieb)

1. `POST /api/backup/now`, Backup-Datei bestätigen.
2. Konfiguration: `EMBED_HTTP_MODEL=embedder` (oder Wahl in `/models`),
   `EMBED_QUERY_PREFIX="<Präfix aus Phase 2>"` (in Anführungszeichen, sonst geht das
   Leerzeichen am Ende verloren), `EMBED_THRESHOLD=<Wert aus Phase 2>`.
   `EMBED_PASSAGE_PREFIX` bleibt leer. Der Router-Key muss `embedder` erlauben
   (llm-stack Phase 1).
3. Neustart. Der Backfill erkennt die neue Dimension, verwirft alle Vektoren und rechnet sie neu.
   Beobachten: `embed_pending` in `memory_status` geht auf 0, kg.db-Größe (Rebuild greift ab
   `KG_REBUILD_MB`), keine `Embedding-Backfill übersprungen`-Meldung.
4. Abnahme: die 40 Paare aus Phase 2 über `memory_search` laufen lassen; Treffer unter den ersten
   5 mindestens so oft wie vorher mit bge-m3. Session-Hook-Kontext (relevante Einträge) stichprobenartig
   prüfen.

### Phase 4: Aufräumen

- Nach 14 Tagen ohne Auffälligkeiten im Leitplan (llm-stack) abhaken; erst danach darf die
  Gruppe `embed` dort entfernt werden.

## Rückweg

Konfiguration zurück auf `embed`, Präfix leer, alte Schwelle (`EMBED_HTTP_MODEL`,
`EMBED_QUERY_PREFIX`, `EMBED_THRESHOLD` aus der `.env` nehmen). Der Dimensionswechsel 640 → 1024
löst erneut ein komplettes Neu-Embedding aus; alternativ Restore des Backups aus Phase 3.

## Messwerte

Kalibriert am 2026-12-11 auf dem eigenen Bestand (rund 2900 aktive Einträge). 40 Paare:
Einträge zufällig gezogen (Typen Decision/Problem/Solution/Tool/Topic), je eine
umformulierte Frage von einem **lokalen** LLM erzeugt, Name nicht wörtlich. Paare und
Skripte liegen außerhalb des Repos. Fremde Paare: je Frage 200 zufällige andere Einträge.

Rein semantisch (Kosinus über alle Einträge):

| Messung | bge-m3 | harrier, ohne Präfix | harrier, Web-Präfix | harrier, Memory-Präfix |
|---|---|---|---|---|
| richtige Paare: Kosinus min / median | 0,49 / 0,67 | 0,49 / 0,69 | 0,50 / 0,68 | 0,56 / 0,70 |
| fremde Paare: p95 / p99 | 0,45 / 0,50 | 0,54 / 0,59 | 0,52 / 0,56 | 0,54 / 0,58 |
| Treffer Top 1 / Top 5 / Top 10 | 80 / 95 / 100 % | 68 / 75 / 80 % | 75 / 85 / 85 % | 65 / 93 / 95 % |

Drei weitere Präfixe (Wissensdatenbank englisch, deutsch, Memory-Variante) lagen bei Top 5
zwischen 88 und 90 %. Gewählt: der Memory-Präfix
`Instruct: Given a question, retrieve memory entries (notes, decisions, solutions, references) that answer it\nQuery: `.

Schwelle: bge-m3 bei 0,50 behält 39 von 40 richtigen Paaren und lässt im Mittel 33
semantische Kandidaten je Anfrage durch. Harrier mit Memory-Präfix erreicht dasselbe bei
**0,58** (39 von 40, 36 Kandidaten); 0,56 hätte 73, 0,60 nur 19 Kandidaten.

Abnahme über die echte `memory_search` (hybrid, Rang des gesuchten Eintrags):

| Messung | bge-m3 (0,50) | harrier-270m (0,58, Memory-Präfix) |
|---|---|---|
| gewählte Schwelle | 0,50 | 0,58 |
| Treffer unter Top 1 / 5 / 10 (40 Paare) | 55 / 80 / 90 % | 50 / 82,5 / 87,5 % |
| kg.db vor / nach Neu-Embedding (MB) | 207,9 | 207,9 |
| Dauer Neu-Embedding beim Start | | rund 2,5 min |

Die Abnahme lief vorher mit einer lokalen Kopie des Bestands (gleiche Zahlen) und danach
live. Bewertung: Top 5 knapp besser, Top 1 und Top 10 je ein Paar schlechter; Kriterium
„Top 5 mindestens so oft wie vorher“ erfüllt. Anders als im Aktenkorpus des Leitplans ist
Harrier hier rein semantisch nicht besser als bge-m3; die kurzen, stichwortartigen Einträge
lassen dem Modell wenig Vorsprung. Die Größe von kg.db blieb gleich (die Datenbank nutzt den
frei gewordenen Platz der alten Spalte).

## Status

- [x] Phase 1: Modellkennung (Header, Fallback Konfig-Name), `\n` in Präfixen, Tests, Doku (beide READMEs)
- [x] Phase 2: Schwelle 0,58 und Memory-Präfix kalibriert
- [x] Phase 3: umgeschaltet am 2026-12-11, Backfill fertig (`embed_pending` 0), Abnahme grün
- [ ] Phase 4: 14 Tage stabil, im Leitplan abgehakt

Offen: Wechselt das Modell hinter der Gruppe im laufenden Betrieb, erkennt das der nächste
Reconcile (stündlich) und verwirft alle Vektoren; nachgerechnet wird dann eine Portion
(`EMBED_BACKFILL_PORTION`) je Lauf, komplett erst beim nächsten Neustart. Bis dahin trägt
die lexikalische Suche. Nach einem Modellwechsel im Router darum ai-rem neu starten.

---
status: offen
erstellt: 2026-12-09
---

# Plan: Externes Embedding-Modell von bge-m3 auf harrier-oss-v1-270m umstellen

Betrifft nur Installationen mit `EMBED_URL` (externer, OpenAI-kompatibler Embedder). Der
Default ohne `EMBED_URL` (fastembed/MiniLM im Image) bleibt unverändert.

Der Betreiber stellt Harrier über seinen Router als eigenes Modell bereit (in der Referenz-
Installation die Gruppe `embed-v2`, parallel zur bisherigen `embed` = bge-m3). Leitplan,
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

1. **Modellkennung zu den Vektoren speichern.** Beim Backfill das verwendete Modell
   (`_models_cfg()["embed"]` bzw. `EMBED_MODEL` in-process, plus Präfixe) persistent ablegen,
   z. B. in derselben Meta, die schon `context` cacht, oder als Eintrag in einer kleinen
   Settings-Tabelle. `_embed_reset_on_dim_change` in `_embed_reset_on_model_change` umbauen:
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
2. Konfiguration: `EMBED_HTTP_MODEL=embed-v2` (oder Wahl in `/models`),
   `EMBED_QUERY_PREFIX=<Präfix aus Phase 2>`, `EMBED_THRESHOLD=<Wert aus Phase 2>`.
   `EMBED_PASSAGE_PREFIX` bleibt leer. Der Router-Key muss `embed-v2` erlauben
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

Konfiguration zurück auf `embed`, Präfix leer, alte Schwelle. Der Dimensionswechsel 640 → 1024
löst erneut ein komplettes Neu-Embedding aus; alternativ Restore des Backups aus Phase 3.

## Messwerte (Phase 2 befüllen)

| Messung | bge-m3 | harrier-270m |
|---|---|---|
| richtige Paare: Kosinus min / median | | |
| fremde Paare: p95 | | |
| gewählte Schwelle | 0,50 | |
| Treffer unter Top 5 (40 Paare) | | |
| kg.db vor / nach Neu-Embedding (MB) | | |

## Status

- [ ] Phase 1: Modellkennung, `\n` in Präfixen, Tests, Doku (beide READMEs)
- [ ] Phase 2: Schwelle und Präfix kalibriert
- [ ] Phase 3: umgeschaltet, Backfill fertig, Abnahme grün
- [ ] Phase 4: 14 Tage stabil, im Leitplan abgehakt

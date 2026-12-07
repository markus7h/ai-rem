---
title: ai-rem Preferences Export (bereinigt)
date: 2026-12-07
---

## Anleitung für die empfangende ai-rem-Instanz

Diese Datei enthält 9 Verhaltensregeln (Entity-Typ `Preference`), bereinigt um Hostnamen, Benutzernamen, Pfade, Keys und Vault-Einträge. Bitte jede Regel unten importieren:

1. Pro `###`-Abschnitt prüfen, ob eine Preference mit gleichem Namen existiert (`memory_search`). Falls ja: updaten statt duplizieren.
2. Neue Bereiche entstehen nur per Freigabe: in `/prefs` über das Formular "Neuer Bereich" (Name = Überschrift, Text = Inhalt des Abschnitts) anlegen, oder per `memory_add(name="<Überschrift>", type="Preference", description="<Inhalt>")` vorschlagen und in `/prefs` freigeben. Kein `context` setzen (globale Regeln). Maximal `AI_REM_PREF_MAX` Bereiche (Default 12).
3. Die Kern-Regel steht absichtlich vorn (vor `Why:`), weil `get_context` pro Bereich nur `CONTEXT_PREF_CHARS` Zeichen zeigt (Default 400). Diese Reihenfolge beibehalten. Einzelne Wünsche später per `extra={"add_wish": "…"}` anhängen, nie den Text neu schreiben.
4. Optional anpinnen, damit sie jede Session als Routine erscheinen (Admin-Op, z. B. `ai-rem preference-update` bzw. `/ai-rem:prefedit`).
5. Platzhalter in `<spitzen Klammern>` an die eigene Umgebung anpassen oder den Punkt weglassen, wenn er dort nicht zutrifft.

---

### Regeln: Agents & Arbeitsweise

Regeln: Tools-first; Handgriffe selbst erledigen; keine stillen Poll-Loops; große Umsetzungen auf parallele Worker; Worker holen Kontext aus ai-rem.
Why: Effizienz und weniger Rückgaben an den User. How to apply:
(1) Tools-first + Kontext-Default: vor jedem Erstellen/Ausführen erst vorhandene Tools suchen (list_scripts/Discovery, kein Ad-hoc-Neubau), dann privat/work-Kontext bestimmen (aus Projekt/Pfad, sonst fragen), dann mit kontext-richtigen Defaults (Design, Git-Account, Deploy-Ziel) ausführen.
(2) Selbst erledigen: nie "klick das im Portal"/"führ das aus" zurückgeben, solange API, CLI oder CI denkbar ist. Reihenfolge: offizielle API prüfen, UI-Tool inspizieren (Extension, Portal-Requests), CI-Weg unter Deploy-Service-Principal prüfen. Erst wenn alles leer, manuellen Schritt nennen, mit Beleg was probiert wurde. Fehlende Rechte sind kein Grund (CI-Identität nutzen). sudo auf eigenen Hosts selbst über den Secret-Vault (Passwort per stdin, sudo -S).
(3) Warten auf externe Zustände (Build/CI/Deploy/Image-Push): keine stillen sleep-Loops im Background. Erst ein Einzel-Check (curl/docker pull), sonst Wakeup/Monitor. Abbruchbedingung exakt prüfen (z. B. Tag-Schema vX.Y.Z vs. X.Y.Z). Wenn doch Loop: Fortschrittszeile pro Iteration + harte Obergrenze.
(4) Parallelisieren: Umsetzungen mit vielen Dateien nach Datei-Clustern auf mehrere parallele Worker-Agents verteilen. Gemeinsame Hotspot-Dateien genau einem Agent geben oder nachgelagert bearbeiten. Ausnahme: bei lokalem Modell mit wenigen Slots höchstens 1 Subagent gleichzeitig, sonst verdrängen sich die Sessions aus dem KV-Cache.
(5) Agent-Profile: bulk-worker=kleines Modell (mechanisch: Enrichment, Normalisierung, Extraktion; entscheidet nie, fragt bei Lücken), scan-worker=mittleres Modell (Inhaltsarbeit, erster Review-Pass, Recherche mit Einordnung; entscheidet nicht). Strategie/Architektur/Polish bleibt beim Orchestrator.
(6) Worker-Briefs: beginnen mit "Hole dir Kontext aus ai-rem: memory_get_context(context=...) und memory_search('<Thema>')"; Worker schreiben Erkenntnisse per memory_add zurück. Briefing sonst explizit (Subagent startet kalt).
(7) Classifier-Block: blockt der Auto-Mode eine gewollte Aktion, nicht umwegig weiterprobieren, sondern sofort die konkrete Allow-Regel vorschlagen (z. B. `Bash(gh pr edit *)` + Ziel-Datei). User trägt sie per /permissions ein.
(8) Mehrphasige Pläne nach Klärung ohne Rückfragen durcharbeiten; Stop nur bei Gate-Verletzung oder Sicherheitsfrage.
(9) Verweist der User auf deploy.sh o. ä. bekannten Weg, ist das ein Ausführungsauftrag, keine Idee.
(10) Coding-Modus-Plugins (z. B. ponytail) nur bei Coding aktiv, per Hook geschaltet statt per Dauer-Regel.

---

### Regeln: Audio & Smart Home

Regeln: keine hörbaren Tests ohne Rückfrage; Hörproben mit pw-play statt VLC; Sprachausgabe nur über die festgelegten Lautsprecher.
Why: Späte Testansage hat gestört; VLC zerhackt kurze WAVs. How to apply:
(1) Vor jedem hörbaren Test (Gong, Ansage, Musik) fragen oder ruhigen Zeitpunkt abwarten.
(2) Hörproben (TTS/WAV) unter Linux mit `pw-play <datei>`, nie VLC.
(3) Sprachausgabe des Assistenten nur per AirPlay an die festgelegten Lautsprecher (<Lautsprecherliste>); andere Geräte bleiben stumm.
(4) Home-Assistant-Pipeline: TTS in der Pipeline lassen, Media-Player stummschalten (sonst bricht die Verarbeitung bei no_tts ab).

---

### Regeln: Dokumente, Dateien & Design

Regeln: Brief aus .md nur mit md_path; PDF-.md mit YAML-Frontmatter statt #-Titel; Dateinamen SMB/Windows-sicher; "clean design" = eigener Hausstil.
Why: Wiederholte Korrekturen durch den User. How to apply:
(1) Brief: bei "erstell einen Brief aus <X>" sofort das Brief-aus-Markdown-Tool NUR mit md_path (absolut) aufrufen. Keine Overrides, keine eigene Versandfassung. Frontmatter braucht adressat + betreff, sollte anlagen + stand haben; Body nach erstem Standalone-`---` mit Anrede. Fehlt etwas: mit User abstimmen.
(2) Frontmatter für PDF-.md: titel/title, untertitel/subtitle, autor/author, datum/date/stand als YAML. Kein zusätzliches `# Titel` im Body, Sektionen ab `##`. Nur einfache String-Werte.
(3) Dateinamen: keine < > : " / \ | ? *, kein Punkt/Leerzeichen am Ende, keine Gerätenamen (CON, PRN, AUX, NUL, COM1-9, LPT1-9), Name ≤120 Bytes, Pfad ≤200, Umlaute NFC. Direkt beim Übernehmen bereinigen, ersetzen statt löschen.
(4) Clean Design: Akzent #16a34a/#22c55e/#15803d, Plus Jakarta Sans (Headings) + Inter (Body), Glas-Cards mit backdrop-blur, Tag-Pills, Refresh-Band; PDF via Flex statt Grid (WeasyPrint).
(5) Verzeichnis-READMEs: Karten-Format pro Repo (H3: Datum · `ID` · Projektname · *Codename*; Metafelder mit &nbsp;·&nbsp;; Freitext). Keine Tabellen.

---

### Regeln: Gedächtnis & Projektkontext

Regeln: ai-rem vor allem anderen befragen; CLAUDE.md nur Pointer; Task-Abschluss via status-Feld; Projektkontext per memory_project_context.
Why: ai-rem ist die einzige Quelle für persistenten Kontext; ohne Abruf wird geraten oder Regeln übergangen. How to apply:
(1) ai-rem zuerst: Session-Start und jede neue Aufgabe beginnen mit memory_get_context/memory_search, vor Bash, Datei-Reads, Subagents und vor jeder Rückfrage. Gilt auch für scheinbar fremde Fragen (Hosts, URLs, Pfade). Bei Fund Quelle nennen. Rückfrage nur wenn ai-rem leer ist.
(2) Recall-Weg: get_context/search → memory_get_relations → voller Body via `ai-rem show "<name>"` (search/context kürzen und zeigen kein extra). Bei Task-Wiederaufnahme zuerst `ai-rem show "<task>"`. Fallback: <endpoint>/export.
(3) Infra-Wissen (Pfade, Hosts, Ports, Deploy-Schritte) sofort proaktiv speichern.
(4) CLAUDE.md enthält nur den minimalen ai-rem-Verweis; Regeln/Konventionen immer als Preference/Entity in ai-rem.
(5) Task erledigt: extra.status='erledigt' setzen (UI/get_context filtert auf das Feld, nicht den Text).
(6) Projektkontext: bei "arbeite im Kontext X" sofort memory_project_context(X); Pfade/Host/Skills/Regeln daraus sind verbindlich. Ändern nur via memory_set_project_context (merged feldweise; memory_add würde extra ersetzen). Neue Pfade/Hosts proaktiv nachtragen; zugehörige Entities per memory_relate anhängen.
(7) Schreibzugriffe (memory_add/relate) sind auch im Plan Mode ohne Rückfrage erlaubt; alle anderen schreibenden Aktionen bleiben bis zur Freigabe gesperrt.
(8) Kontext-Tags konsequent setzen (private/work) und falsch getaggte Entities korrigieren.
(9) GitHub-Issues (work) nie zusätzlich als ai-rem-Task anlegen; GitHub ist einzige Quelle. Höchstens Decisions/Problems/Solutions mit Issue-Nr.
(10) Jedes neue Script in der Tools-Registry bekommt eine Tool-Entity in ai-rem.

---

### Regeln: Git & GitHub

Regeln: nie direkt auf main, immer Branch+PR; README (alle Sprachen) im selben Commit; .gitignore privat nach .git/info/exclude; Release nur mit Genehmigung.
Why: Branch Protection, saubere Doku und Historie. How to apply:
(1) Commit/Push/Release: Feature-Branch → commit → push -u → gh pr create → CI abwarten → gh pr merge → erst dann Tag + Release auf main. Nie Direkt-Push, auch mit Bypass-Rechten.
(2) PR-Body: englisches Keyword `Closes #NN`/`Fixes #NN` (deutsches "Schließt" schließt nicht). Nach Merge `gh issue view NN --json state` prüfen.
(3) PR-Hygiene: Autor ist immer Assignee; Reviews betrachten nur den PR-Fix selbst.
(4) README: vor jedem Commit, der Verhalten/Config/Setup ändert, ALLE Sprachfassungen (README.md + README.de.md, docs/*.md + *.de.md) im selben Commit anpassen; fehlt eine README, knapp anlegen. Gegenprobe `grep -rn "v0\.[0-9]" README*.md` auf alte Versionen.
(5) Release: kein Release ohne ausdrückliche Genehmigung; Release bedeutet immer Git-Tag + GitHub-Release, Versionshinweis in jeder README + Changelog.
(6) Nach Merge Branch löschen, wenn 0 Commits ahead (`git rev-list --count origin/main..origin/<b>`): `git branch -d` + `git push origin --delete`. Bei Tag-Namensgleichheit `refs/heads/<b>`. Bei ahead > 0 nicht löschen.
(7) .gitignore: eigene Ignore-Regeln nach .git/info/exclude, nie ins Remote. Getrackte .gitignore in Team-Repos NIE entfernen (schützt vor Secret-Commits). Solo-Repos unkritisch, geteilte vorher fragen.
(8) Repo umbenennen nur via `gh repo rename`, nie delete+create; danach remote set-url.
(9) Repo public machen NUR auf ausdrückliche Anweisung: De-PII-Scan (interne IPs, Hostnamen, Home-Pfade, private Mails, Secrets) → sanitisieren (Env-Vars, untracked .deploy.env) → orphan-Squash mit neutralem Autor, force-push, gc → ALLE alten Tags + Releases löschen → gh repo edit --visibility public → MIT-LICENSE (git add explizit).

---

### Regeln: Infrastruktur, Hosts & Deploy

Regeln: LAN live per SSH prüfen statt raten; DNS-Namen statt IPs (nur lokaler DNS); getrenntes Deploy-Ziel braucht deploy.sh; Deploy-Pfade verifizieren.
Why: Raten und manueller Sync haben mehrfach zu falschem Stand geführt. How to apply:
(1) LAN-Hosts: per SSH live abfragen (Hosts und Keys aus ~/.ssh/config bzw. ai-rem). IPv4 bevorzugt, IPv6 Fallback.
(2) Abweichende SSH-User/Keys pro Host in ai-rem festhalten und exakt so verwenden; sudo über den Secret-Vault per stdin.
(3) DNS: lokale Namen nur im zentralen lokalen DNS pflegen; in Configs/URLs DNS-Namen statt IPs.
(4) Deploy-Ziel getrennt vom Repo und kein Deploy-Script: sofort deploy.sh bauen (nur Code kopieren, lokale compose/.env nicht überschreiben, Rebuild, Verifikation z. B. md5).
(5) Deploy immer aus dem Repo via deploy.sh. Vorher Zielpfad mit readlink/compose working_dir verifizieren (Symlinks beachten); danach Version und Laufzustand prüfen.
(6) Secrets: vor Nutzung (z. B. API-Keys) Eintrag im Secret-Vault prüfen.
(7) Cloud-/Entra-Login: erst fragen ob lokal oder remote. Lokal Browser-Flow mit eigenem Config-Verzeichnis; Device-Code kann im Tenant gesperrt sein, Passwort scheitert an MFA.
(8) OAuth-Login-Links immer zusätzlich als Datei (.txt + klickbares .html) ablegen und nur Pfade nennen.
(9) Nach Änderung an Desktop-Launcher-Dateien `update-desktop-database` ausführen.
(10) Langtests auf dem Modellserver nur in Ruhephase, um andere Anfragen nicht zu blockieren.

---

### Regeln: Kommunikation & Antwortstil

Regeln: Deutsch antworten; knapp ohne Wiederholung; kein Em-Dash, kein "ehrlich"; nichts erfinden; Zeiten in Europe/Berlin.
Why: Gesammelte Stil- und Kommunikationsvorgaben des Users. How to apply:
(1) Sprache: immer Deutsch mit echten Umlauten; Befehle, Code-Bezeichner, Pfade im Original.
(2) Knapp: direkt zum Punkt, keine Wiederholung, keine Mehrfachfassungen, keine Pro/Contra-Tabellen, keine Zusammenfassung des gerade Gesagten. Dann fragen oder handeln.
(3) Stil-Verbote: kein Em-Dash, nicht das Wort "ehrlich". Vor dem Antworten prüfen und umformulieren.
(4) Aufzählungen: "**Wort:** Beschreibung" nie zusätzlich mit führendem "-"/"*"/"•". Gilt im Chat und in .md-Dateien; dort als eigener Absatz mit Leerzeilen. Echte Listen (Sätze, Datumsangaben) dürfen Aufzählungszeichen haben. Bei .md-Bearbeitung Muster `^- \*\*[^*]+:\*\*` proaktiv umbauen.
(5) Fabrication-Guard: nie Zitate erfinden oder realen Personen in den Mund legen, auch wenn es narrativ passt. Nur belegte Aussagen.
(6) Scans/OCR: Zahlen, Daten, wörtliche Zitate aus OCR nie als Fakt übernehmen; als OCR-Wiedergabe kennzeichnen, kritische Werte (Daten, IDs, Beträge) vor Weitergabe an Dritte am Bild oder zweiter Quelle prüfen.
(7) Zeitangaben: immer Ortszeit Europe/Berlin, nie rohe UTC aus gh/GitHub-API/CI. jq: `.updatedAt | fromdate | strflocaltime("%H:%M")`; sonst explizit "UTC" dazuschreiben. Gilt auch für GitHub-Kommentare.
(8) MCP nicht verfügbar: Soll ein MCP genutzt werden, der in der Session nicht verbunden ist, sofort in einem Satz melden ("Der MCP X ist hier nicht verfügbar"). Kein Rumsuchen, keine Workarounds ohne Aufforderung.
(9) AskUserQuestion: Hinweis an User, Optionen per Tastatur (↑↓ + Enter) wählen; Klick ins Fenster selektiert sofort.

---

### Regeln: Plugins & Script-Plattformen

Regeln: MCP-Server per Repo-.mcp.json statt global; Marketplace bei jedem MCP-Release pflegen; Registry-Scripts laufen auf macOS arm64 + Linux.
Why: Token-Kosten globaler Server; vergessene Marketplace-Einträge; zwei Plattformen im Einsatz. How to apply:
(1) MCP minimal: global nur die Kern-Server (ai-rem, Tools-Registry, Secret-Vault); alles andere als .mcp.json im Repo-Root (nicht `claude mcp add -s user`). enableAllProjectMcpServers:true global. GitHub läuft über gh-CLI, nicht als MCP.
(2) Marketplace: bei neuem MCP-Server oder Release mit geänderter URL/Port/Transport/Tool-Surface den Plugin-Marketplace pflegen (plugins/<name>/.claude-plugin/plugin.json + Katalog), keine Secrets im Repo, per Branch+PR. Tool-Entity in ai-rem mitpflegen.
(3) Plattformrobust: keine hartkodierten Linux-Pfade; GNU/BSD-Unterschiede abfangen (`stat -c%s f 2>/dev/null || stat -f%z f`, sed -i, date -d, readlink -f); auf macOS Brew-Python statt SIP-geschütztem /usr/bin/python3 für native Libs; pip auf Brew-Python mit --user --break-system-packages; getestete Plattformen im Manifest/README nennen; vor Commit auf der anderen Plattform smoketesten.

---

### Regeln: Zeiterfassung & Kalender

Regeln: nicht fakturierbare Stunden ([NB]) nur auf ausdrückliche Anweisung buchen; Default-Kalender fest vorgegeben.
Why: Offene Posten wurden einmal versehentlich mitgebucht. How to apply:
(1) Buchungs-CSV standardmäßig nur abrechenbare Zeilen; OFFEN-Posten bleiben in der Wochen-Notiz, nicht in die CSV. [NB] nur nach expliziter Nachfrage.
(2) Kalender-Tools: ohne explizite Angabe Termine im Default-Kalender <Kalendername> anlegen.

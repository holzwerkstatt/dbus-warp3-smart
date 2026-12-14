# Hinweise für Agenten

Treiber, der die WARP3-Wallbox im Victron-System (Venus OS, D-Bus) bereitstellt. Öffentliches Repo: nichts aus
privaten Repos übernehmen. Wallbox und Cerbo GX sind produktiv: keine automatisierten Tests und keine
Schreibzugriffe darauf, getestet wird mit den Tests in `tests/` und auf dem Prüfstand (maintainer-cockpit).

## Prüfen statt raten

- Aussagen wie „geht“, „behoben“, „gilt überall“ nur mit Beleg: Befehl und Ergebnis, Test oder Datei:Zeile.
  Was nicht geprüft ist, ausdrücklich „nicht geprüft“ nennen. PRs füllen „Geprüft“ und „Nicht geprüft“ aus
  (`.github/pull_request_template.md`).
- Fehlendes nachschlagen (Code, Git-Historie, Doku) oder fragen, nie erfinden: keine geratenen Werte, keine
  erfundenen Texte, keine Behauptungen in Commit-Nachrichten oder PRs, die der Diff nicht belegt.
- Ein Fehlermuster überall beheben: alle Fundstellen suchen, nicht nur die offensichtliche, und die Regel mit einem
  Test festhalten.
- Vor jedem Merge `/code-review` anbieten und nur mit grünen Prüfungen mergen (Branch-Schutz auf `main`).
- **Auf die Wallbox wird nur geschrieben, was das Victron-System oder der Nutzer geändert hat**, auf Grundlage
  dessen, was die Wallbox gemeldet hat. Fehlt der gemeldete Zustand, wird nicht geschrieben – nie mit Standardwerten
  auffüllen.
- Vor jedem Commit laufen die Tests (Git-Hook `.githooks/pre-commit`). Einmal je Klon einrichten:
  `git config core.hooksPath .githooks`. Kein `--no-verify`. Releases nur nach Freigabe durch den Nutzer.

## Kontext sparen

Alles, was ein Agent liest oder ausgibt, wird bei jedem weiteren Schritt des Chats erneut bezahlt.

- **Große Dateien nie ganz lesen.** Erst suchen (`grep -n '<Kennung>' <datei>`, Überschriften: `grep -n '^#' <datei>`),
  dann nur den Treffer mit Umgebung lesen. Dokumente über 12 KB blockt der Token-Wächter.
- **Suchen mit `rg` oder `git grep`** (beachten `.gitignore`) – nicht `grep -r` oder `find` über das ganze Repo.
- **Ausgaben begrenzen:** nur Fehlschläge, sonst `| tail -40`; Logs und Diffs nie vollständig ausgeben.
- **Ein Chat = ein Repo und eine Aufgabe.** Danach Übergabe und neuer Chat; das andere Repo bekommt einen eigenen Chat.
- **Nicht warten und nicht pollen.** Wartezeiten übernimmt ein Skript in einem einzigen Aufruf.
- **Erkundung an Subagenten:** Sie melden Pfade und Zeilennummern, keine Dateiinhalte.
- **Sagt der Mensch „Limit“ oder „Übergabe“: sofort stoppen.** Die Aufgabe nicht mehr abschließen, nur die Übergabe
  schreiben (erledigt, offen, eigene Branches/Worktrees, wartet auf den Menschen – höchstens 40 Zeilen) und enden.

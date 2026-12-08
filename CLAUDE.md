# Hinweise für Claude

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

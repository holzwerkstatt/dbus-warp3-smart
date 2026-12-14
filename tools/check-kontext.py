#!/usr/bin/env python3
"""Prüft, ob ein Repo sparsam mit dem Kontext der Agenten umgeht (lokal und in der CI, ohne Netz).

  scripts/check-kontext.py [--agenten-kb 8] [--doku-kb 12] [--wurzel <repo>]

Fehler (Exit 1):
  - Keine AGENTS.md. (Codex liest AGENTS.md, Claude Code CLAUDE.md – CLAUDE.md verweist auf AGENTS.md.)
  - AGENTS.md oder CLAUDE.md größer als --agenten-kb: Die Datei wird bei jedem Schritt jedes Chats mitgeschickt.
  - AGENTS.md ohne den Abschnitt „## Kontext sparen“ (Vorlage: AGENTS-Abschnitt-Kontext-sparen.md).
  - Schwere Verzeichnisse (.venv, node_modules, .build, DerivedData, .claude/worktrees …) sind eingecheckt oder
    liegen im Arbeitsbaum, ohne ignoriert zu sein: Suchen laufen sonst hinein und liefern doppelte Treffer.
Hinweis (kein Fehler):
  - Eingecheckte Dokumente über --doku-kb. Der Token-Wächter verhindert das vollständige Lesen; ab etwa der
    dreifachen Grenze lohnt Teilen (Index + eine Datei je Eintrag).
"""
import argparse, os, subprocess, sys

ABSCHNITT = "## Kontext sparen"
SCHWER = [".venv", "venv", "node_modules", ".build", "DerivedData", "__pycache__",
          ".claude/worktrees", ".terraform"]
DOKU = (".md", ".markdown", ".txt", ".rst", ".adoc")


def git(wurzel, *a, ok=(0,)):
    r = subprocess.run(["git", "-C", wurzel, *a], capture_output=True, text=True)
    if r.returncode not in ok:
        raise RuntimeError(f"git {' '.join(a)}: {r.stderr.strip()}")
    return r


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--agenten-kb", type=float, default=8, help="Obergrenze für AGENTS.md und CLAUDE.md")
    ap.add_argument("--doku-kb", type=float, default=12, help="ab hier Hinweis für Dokumente")
    ap.add_argument("--wurzel", default=None)
    a = ap.parse_args()
    wurzel = a.wurzel or git(os.getcwd(), "rev-parse", "--show-toplevel").stdout.strip()
    dateien = git(wurzel, "ls-files", "-z").stdout.split("\0")
    dateien = [d for d in dateien if d]
    fehler, hinweise = [], []

    # 1. Regeldateien
    if "AGENTS.md" not in dateien:
        fehler.append("AGENTS.md fehlt – Codex bekommt in diesem Repo keine Regeln")
    for name in ("AGENTS.md", "CLAUDE.md"):
        pfad = os.path.join(wurzel, name)
        if name in dateien and os.path.isfile(pfad):
            groesse = os.path.getsize(pfad)
            if groesse > a.agenten_kb * 1000:
                fehler.append(f"{name}: {groesse / 1000:.1f} KB, Grenze {a.agenten_kb:g} KB – wird bei jedem Schritt "
                              "mitgeschickt; Anlässe und Geschichte in die Doku verschieben")
    pfad = os.path.join(wurzel, "AGENTS.md")
    if os.path.isfile(pfad) and ABSCHNITT not in open(pfad, encoding="utf-8").read():
        fehler.append(f"AGENTS.md: Abschnitt „{ABSCHNITT}“ fehlt")

    # 2. Schwere Verzeichnisse
    for s in SCHWER:
        drin = [d for d in dateien if d == s or d.startswith(s + "/") or f"/{s}/" in "/" + d]
        if drin:
            fehler.append(f"{s}/ ist eingecheckt ({len(drin)} Dateien, z. B. {drin[0]})")
    for verz, unter, _ in os.walk(wurzel):
        rel = os.path.relpath(verz, wurzel)
        tiefe = 0 if rel == "." else rel.count(os.sep) + 1
        for u in list(unter):
            relu = u if rel == "." else os.path.join(rel, u)
            if u == ".git":
                unter.remove(u)
            elif any(relu == s or relu.endswith("/" + s) for s in SCHWER):
                unter.remove(u)
                if git(wurzel, "check-ignore", "-q", relu, ok=(0, 1)).returncode == 1 and \
                        not any(d.startswith(relu + "/") for d in dateien):
                    fehler.append(f"{relu}/ liegt im Arbeitsbaum und ist nicht ignoriert – in .gitignore aufnehmen")
        if tiefe >= 3:
            unter[:] = []

    # 3. Große Dokumente
    for d in dateien:
        p = os.path.join(wurzel, d)
        if d.lower().endswith(DOKU) and os.path.isfile(p) and os.path.basename(d) not in ("AGENTS.md", "CLAUDE.md"):
            groesse = os.path.getsize(p)
            if groesse > a.doku_kb * 1000:
                hinweise.append((groesse, d))
    for groesse, d in sorted(hinweise, reverse=True):
        teilen = " – teilen erwägen" if groesse > 3 * a.doku_kb * 1000 else ""
        print(f"⚠ {d}: {groesse / 1000:.0f} KB – nur durchsuchen, nie ganz lesen{teilen}")
    for f in fehler:
        print(f"✗ {f}")
    print(f"{'✓' if not fehler else '✗'} Kontext: {len(fehler)} Fehler, {len(hinweise)} Hinweise")
    return 1 if fehler else 0


if __name__ == "__main__":
    sys.exit(main())

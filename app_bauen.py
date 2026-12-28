#!/usr/bin/env python3
"""Setzt webapp/app.js aus den Dateien in app-quelle/ zusammen.

Bearbeitet wird app-quelle/, ausgeliefert die eine zusammengesetzte Datei:
einzeln geladen könnten nach einem Update alte und neue Teile aufeinandertreffen.
Alle Teile laufen in derselben Funktion und sehen einander ohne Importe. Die
Reihenfolge in TEILE zählt für alles, was schon beim Laden ausgeführt wird.

    python3 app_bauen.py            # schreibt webapp/app.js
    python3 app_bauen.py --pruefen  # meldet nur, ob sie aktuell ist (CI)
"""
import sys
from pathlib import Path

HIER = Path(__file__).resolve().parent
QUELLE, ZIEL = HIER / "app-quelle", HIER / "webapp" / "app.js"
TEILE = ["grundlagen", "sprache_land", "texte_logos", "einstellungen_speicher",
         "hilfen", "daten", "startseite", "suche_trend", "karte",
         "plattformseite", "suche_ueberall", "einstellungen",
         "benachrichtigungen", "profil_sicherung", "assistent", "navigation",
         "runde", "start"]


def bauen() -> str:
    da = {p.stem for p in QUELLE.glob("*.js")}
    if da != set(TEILE):
        sys.exit(f"app_bauen: app-quelle/ und TEILE passen nicht zusammen: "
                 f"{sorted(da ^ set(TEILE))}")
    return "\n".join((QUELLE / f"{t}.js").read_text(encoding="utf-8")
                     for t in TEILE)


def main() -> int:
    neu = bauen()
    aktuell = ZIEL.exists() and ZIEL.read_text(encoding="utf-8") == neu
    if "--pruefen" in sys.argv[1:]:
        if not aktuell:
            print("::error::webapp/app.js passt nicht zu app-quelle/. Änderungen "
                  "gehören nach app-quelle/, danach python3 app_bauen.py.")
            return 1
        print("app_bauen: webapp/app.js ist aktuell")
    elif aktuell:
        print("app_bauen: nichts zu tun")
    else:
        ZIEL.write_text(neu, encoding="utf-8")
        print(f"app_bauen: webapp/app.js aus {len(TEILE)} Teilen geschrieben")
    return 0


if __name__ == "__main__":
    sys.exit(main())

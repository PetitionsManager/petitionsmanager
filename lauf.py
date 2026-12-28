"""Gemeinsame Abschnitte der Laufroutinen in den *_scraper.py.

Ein Lauf besteht überall aus denselben Teilen: bekannte Sätze nachprüfen, neue
abrufen, abschließen. Hier steht nur, was wirklich gleich ist; Abruf, Einordnung
und Speichern je Satz bleiben im Scraper. Wer von der Regel abweicht (eigener
Abbruch, andere Protokollzeile), schreibt die Schleife selbst.

core.felder_melden(…) ruft jeder Scraper selbst auf, und zwar VOR abschluss():
danach fehlte der Befund im _meta und damit im Dashboard.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator

import dashboard
import petitions_core as core
from petitions_core import Platform, log, prog


def faellige(store: dict, schluessel: list[str], args, was: str, anzeige: str,
             nicht_dran: Callable[[str], bool] | None = None) -> Iterator[str]:
    """Liefert aus `schluessel` nacheinander, was nachgeprüft werden soll.

    Bei --no-recheck und --limit nichts. `was` steht im Protokoll („bekannte
    Petition(en)"), `anzeige` in der Fortschrittsanzeige. `nicht_dran(slug)`
    ersetzt die übliche Frage core.skip_recent. Gefragt wird erst, wenn der
    Schlüssel an der Reihe ist: das Zeitbudget kann unterwegs ablaufen."""
    if not schluessel or args.no_recheck or args.limit:
        return
    log(f"Prüfe {len(schluessel)} {was} …")
    prog(phase="check-known", current=0, total=len(schluessel), message=anzeige)
    for k, slug in enumerate(schluessel, 1):
        prog(current=k, total=len(schluessel), message=slug)
        if (nicht_dran(slug) if nicht_dran
                else core.skip_recent(store.get(slug), args)):
            continue
        yield slug


def neue(store: dict, schluessel: list[str], args, was: str) -> Iterator[str]:
    """Liefert die neuen Schlüssel nacheinander, bei --limit nur die ersten."""
    if args.limit:
        schluessel = schluessel[:args.limit]
    log(f"{len(schluessel)} neue {was} zum Scrapen "
        f"(Gesamt im Store: {len(store)}).")
    prog(phase="scrape", current=0, total=len(schluessel),
         message="Beginne Scrape …")
    for i, slug in enumerate(schluessel, 1):
        log(f"({i}/{len(schluessel)}) {slug}")
        prog(current=i, total=len(schluessel), message=slug)
        yield slug


def neue_melden(store: dict, ts: str, was: str,
                beispiele: bool = False) -> list[str]:
    """Schlüssel der in diesem Lauf angelegten Sätze; schreibt sie ins Protokoll."""
    slugs = [s for s, r in store.items() if r.get("first_seen") == ts]
    if slugs:
        log(f"NEU: {len(slugs)} neue {was} in diesem Lauf"
            + (f": {', '.join(slugs[:10])}{' …' if len(slugs) > 10 else ''}"
               if beispiele else "."))
    return slugs


def abschluss(platform: Platform, save, neu: list[str], available: int,
              name: str, **meta) -> None:
    """Abschluss-Save, Listen-HTML und Schlusszeile. `meta` sind weitere Felder
    für das _meta."""
    prog(message="Speichere & baue HTML …")
    save(quiet=False, new_petitions_last_run=neu, **meta, available=available)
    dashboard.write_list_html(platform)
    log(f"Fertig ({name}).")

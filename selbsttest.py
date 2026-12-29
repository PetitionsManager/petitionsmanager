#!/usr/bin/env python3
"""Selbsttest der Wächter — läuft in `Checks` bei jedem Push.

Warum es diese Datei gibt (29.8.2026): Am 29.8. wurde durchgezählt, welche der
eingebauten Melder in den letzten vier Nachtläufen überhaupt angeschlagen
haben. Sieben hatten es — `entferne_skip()` nicht, ein einziges Mal nicht.
Das ist ausgerechnet der Wächter mit dem höchsten Einsatz: er verhindert, dass
ein geänderter Seitenaufbau einen ganzen Bestand löscht. Ein Melder, der nie
gefeuert hat, ist von einem kaputten Melder aber nicht zu unterscheiden.

Geprüft wird deshalb mit KUNSTDATEN, was im Betrieb hoffentlich nie vorkommt.
Jede Prüfung hat eine Gegenprobe: zu jedem „muss greifen" gehört ein „darf
NICHT greifen" dicht an der Schwelle. Ohne das bewiese ein bestandener Test
nur, dass die Funktion immer dasselbe tut.

Bewusst ohne Testrahmen (kein pytest): das Projekt hat keinen, und für zwei
Dutzend Fälle ist eine Abhängigkeit mehr der schlechtere Tausch. Aufruf:
    python3 selbsttest.py        # Exit 0 = alles gut, 1 = mindestens ein Fall
"""
from __future__ import annotations

import ast
import contextlib
import glob
import inspect
import io
import json
import os
import sys
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

import bundestag_scraper as bundestag
import changeorg_scraper as changeorg
import ci_stores_uebernehmen as ci_stores
import eko_scraper as _eko
import europarl_scraper as europarl
import hole_live_daten as hld
import monitor
import openpetition_scraper as openpetition
import dashboard
import petitions_core as core

fehler: list[str] = []


def pruefe(name: str, ist, soll) -> None:
    if ist == soll:
        print(f"  ok    {name}")
    else:
        print(f"  FEHLT {name}: erwartet {soll!r}, war {ist!r}")
        fehler.append(name)


# ---------------------------------------------------------------------------
# 1. entferne_skip() — die Massen-Lösch-Bremse
# ---------------------------------------------------------------------------
def bestand(n: int) -> dict:
    return {f"s{i}": {"slug": f"s{i}", "url": f"https://x.test/s{i}",
                      "title": f"T{i}", "status": "online"} for i in range(n)}


def skip_lauf(anzahl_skip: int, geprueft: int, bestandsgroesse: int = 200):
    """Ruft die Bremse und liefert (Rückgabe, verbliebene Sätze, Warnung?)."""
    core._TLS.platform = "selbsttest"
    core.BEFUNDE.pop("selbsttest", None)
    store = bestand(bestandsgroesse)
    weg = [f"s{i}" for i in range(anzahl_skip)]
    n = core.entferne_skip(store, weg, geprueft, "Testplattform",
                           "Seite nicht gefunden", "page not found")
    warnungen = [b for b in core.BEFUNDE.get("selbsttest", [])
                 if b.get("stufe") == "warnung"]
    return n, len(store), bool(warnungen)


print("entferne_skip() — Massen-Lösch-Bremse")
# Greift: 31 von 100 sind 31 % und damit über SKIP_LOESCH_ANTEIL_MAX (30 %).
n, rest, warnt = skip_lauf(31, 100)
pruefe("31 % → nichts gelöscht", n, 0)
pruefe("31 % → Bestand unangetastet", rest, 200)
pruefe("31 % → und es wird GEMELDET", warnt, True)

# Gegenprobe dicht an der Schwelle: 29 % müssen durchgehen, sonst bewiese der
# Fall oben nur, dass die Funktion nie löscht.
n, rest, warnt = skip_lauf(29, 100)
pruefe("29 % → gelöscht", n, 29)
pruefe("29 % → Bestand geschrumpft", rest, 171)
pruefe("29 % → keine Warnung", warnt, False)

# Die Grenze ist AUSSCHLIESSEND formuliert (> 30 %), genau 30 % läuft durch.
n, _, _ = skip_lauf(30, 100)
pruefe("genau 30 % → gelöscht", n, 30)

# Unter SKIP_LOESCH_MIN_ABS greift die Bremse bewusst nicht: in einem kleinen
# Bestand ist ein hoher Anteil normal (foodwatch hat 16 Sätze).
n, _, warnt = skip_lauf(9, 10)
pruefe("9 Sätze (unter der absoluten Grenze) → gelöscht", n, 9)
pruefe("9 Sätze → keine Warnung", warnt, False)

# Ab genau SKIP_LOESCH_MIN_ABS zusammen mit hohem Anteil greift sie wieder.
n, _, warnt = skip_lauf(10, 11)
pruefe("10 Sätze bei 91 % → nichts gelöscht", n, 0)
pruefe("10 Sätze bei 91 % → gemeldet", warnt, True)

# Leere Liste ist kein Ausfall, sondern der Normalfall.
n, rest, warnt = skip_lauf(0, 100)
pruefe("nichts zu löschen → 0 zurück", n, 0)
pruefe("nichts zu löschen → keine Warnung", warnt, False)

# Der save-Rückruf darf NUR laufen, wenn wirklich gelöscht wurde — sonst
# schriebe die Bremse den unveränderten Bestand ohne Not neu.
gerufen = []
core._TLS.platform = "selbsttest"
core.BEFUNDE.pop("selbsttest", None)
st = bestand(200)
core.entferne_skip(st, [f"s{i}" for i in range(31)], 100, "T", "g", "g",
                   save=lambda: gerufen.append(1))
pruefe("Bremse greift → save() NICHT gerufen", gerufen, [])
core.entferne_skip(st, [f"s{i}" for i in range(29)], 100, "T", "g", "g",
                   save=lambda: gerufen.append(1))
pruefe("Löschung → save() gerufen", gerufen, [1])


# ---------------------------------------------------------------------------
# 2. _bestandspruefung(), Prüfung (e): „Startdatum rückt nicht nach"
# ---------------------------------------------------------------------------
HEUTE = date.today()
TAG = lambda n: (HEUTE - timedelta(days=n)).isoformat()   # noqa: E731


def datums_bestand(mit: int, ohne: int, datum: str) -> dict:
    s = {}
    for i in range(mit):
        s[f"a{i}"] = {"slug": f"a{i}", "url": f"https://x.test/a{i}",
                      "title": f"T{i}", "status": "online", "start_date": datum}
    for i in range(ohne):
        s[f"b{i}"] = {"slug": f"b{i}", "url": f"https://x.test/b{i}",
                      "title": f"Tb{i}", "status": "online"}
    return s


def datums_lauf(mit: int, ohne: int, datum: str, neue: int,
                available=2000) -> bool:
    """True, wenn Stufe 1 („Startdatum rückt nicht nach") meldet."""
    return _datums_lauf(mit, ohne, datum, neue, available)[0]


def _datums_lauf(mit, ohne, datum, neue, available):
    """(Stufe 1, Stufe 2) — beide Meldungen der Prüfung (e)."""
    core._TLS.platform = "selbsttest"
    core._TLS.lauf_meta = {"new_petitions_last_run": [f"n{i}"
                                                      for i in range(neue)]}
    if available is not None:
        core._TLS.lauf_meta["available"] = available
    core.BEFUNDE.pop("selbsttest", None)
    befunde, _ = core._bestandspruefung(datums_bestand(mit, ohne, datum), {})
    themen = [b["thema"] for b in befunde]
    return ("Startdatum rückt nicht nach" in themen,
            "Bestand altert" in themen)


def altert(mit, ohne, datum, neue=0, available=2000) -> bool:
    """True, wenn Stufe 2 („Bestand altert") meldet."""
    return _datums_lauf(mit, ohne, datum, neue, available)[1]


print()
print("_bestandspruefung() (e) — Startdatum rückt nicht nach")
grenze = core.STARTDATUM_MAX_ALTER
pruefe(f"{grenze + 1} Tage alt, neue Sätze → meldet",
       datums_lauf(100, 0, TAG(grenze + 1), 3), True)
pruefe(f"{grenze - 1} Tage alt → still",
       datums_lauf(100, 0, TAG(grenze - 1), 3), False)
pruefe("Datum von heute (Change.org-Fall) → still",
       datums_lauf(100, 0, TAG(0), 3), False)
pruefe("keine neuen Sätze → still",
       datums_lauf(100, 0, TAG(200), 0), False)
# Deckung: WeAct trägt 2 von 1907 Startdaten (0,1 %) — dort fehlt das Feld im
# Schema der Quelle, das ist kein Ausfall.
pruefe("Deckung 0,1 % (WeAct-Fall) → still",
       datums_lauf(2, 1905, TAG(200), 3), False)
pruefe("Deckung 19 % → still", datums_lauf(19, 81, TAG(200), 3), False)
pruefe("Deckung 21 % → meldet", datums_lauf(21, 79, TAG(200), 3), True)
pruefe("gar kein Datum → still", datums_lauf(0, 100, "", 3), False)
pruefe("unbekanntes Datumsformat → still",
       datums_lauf(100, 0, "01.05.2026", 3), False)

# ⚠️ Die zwei Fälle an der Grenze leiten ihr Prüfdatum AUS der Konstante ab —
# sie prüfen also das Verhalten an der Schwelle, nicht deren Höhe, und blieben
# grün, wenn jemand STARTDATUM_MAX_ALTER auf 9999 setzte (beim Mutationstest
# am 29.8.2026 genau so beobachtet). Deshalb zusätzlich eine Spanne statt
# eines festen Werts: sie lässt eine begründete Nachjustierung zu und fängt
# trotzdem das versehentliche Stilllegen.

# ---------------------------------------------------------------------------
# Prüfung (e), STUFE 2: „Bestand altert" — ohne Neuzugänge, dafür älter
# ---------------------------------------------------------------------------
# Die erste Stufe hatte eine Lücke an genau dem Fall, für den sie gebaut wurde:
# im Lauf vom 30.8.2026 meldete sie für eko und schwieg für openPetition, weil
# dort nichts Neues dazukam (Bedingung `neu > 0`). Stufe 2 schließt das —
# gemessene Grundpegel am 30.8.: 41 (bundestag), 60 (wemove), 76 (avaaz),
# 121 (openpetition), 225 (eko), 241 (europarl) Tage.
print()
print("_bestandspruefung() (e) Stufe 2 — Bestand altert")
alt = core.STARTDATUM_ALT_TAGE
pruefe(f"{alt + 1} Tage, keine Neuzugänge, Plattform läuft → meldet",
       altert(56, 44, TAG(alt + 1)), True)
pruefe(f"{alt - 1} Tage → still",
       altert(100, 0, TAG(alt - 1)), False)
# 76 Tage ist der echte Avaaz-Wert: er darf NICHT melden, sonst blinkt jede
# Plattform, die eine Weile nichts veröffentlicht hat.
pruefe("76 Tage (echter Avaaz-Wert) → still", altert(79, 21, TAG(76)), False)
pruefe("41 Tage (echter Bundestag-Wert) → still", altert(100, 0, TAG(41)), False)
# Gesperrter Host: available == 0. Der bekommt schon zwei andere Meldungen,
# eine dritte wäre Lärm.
pruefe("Host gesperrt (available 0) → still",
       altert(56, 44, TAG(200), available=0), False)
pruefe("available unbekannt → still",
       altert(56, 44, TAG(200), available=None), False)
pruefe("Deckung 0,1 % (WeAct) → still", altert(2, 1905, TAG(200)), False)
# Kommen Neuzugänge dazu, ist Stufe 1 die schärfere Aussage — dann darf NUR
# sie melden, sonst stünde zweimal dasselbe am Lauf.
s1, s2 = _datums_lauf(56, 44, TAG(200), 3, 2000)
pruefe("mit Neuzugängen → Stufe 1 meldet", s1, True)
pruefe("mit Neuzugängen → Stufe 2 schweigt", s2, False)

pruefe("zweite Schwelle liegt über der ersten",
       core.STARTDATUM_ALT_TAGE > core.STARTDATUM_MAX_ALTER, True)
pruefe("zweite Schwelle in vernünftiger Spanne (60–180 Tage)",
       60 <= core.STARTDATUM_ALT_TAGE <= 180, True)

pruefe("Schwelle liegt in vernünftiger Spanne (14–60 Tage)",
       14 <= core.STARTDATUM_MAX_ALTER <= 60, True)
pruefe("Lösch-Bremse zwischen 10 % und 50 %",
       0.10 <= core.SKIP_LOESCH_ANTEIL_MAX <= 0.50, True)
pruefe("absolute Untergrenze der Bremse zwischen 5 und 50",
       5 <= core.SKIP_LOESCH_MIN_ABS <= 50, True)


# ---------------------------------------------------------------------------
# 3. openpetition._startdatum() — die drei Genauigkeiten der Statusleiste
#
# Warum das hier steht (29.8.2026): Der Ausdruck kannte vier Monate lang NUR
# die monatsgenaue Form. Weil openPetition frische Petitionen TAGESGENAU
# auszeichnet, fiel dabei ausgerechnet das Neueste heraus — das jüngste
# start_date im Bestand stand seit dem 1.5.2026 still, während der Lauf weiter
# neue Petitionen fand. Kein Melder schlug an, denn der Abruf klappte ja.
#
# ⚠️ Die Fälle decken bewusst ALLE DREI Formen ab. Ein Test, der nur die
# monatsgenaue prüft, wäre die ganzen vier Monate über grün geblieben — er
# hätte die Lücke nicht bloß übersehen, sondern beglaubigt.
# ⚠️ Die Textbausteine sind ABGELESEN, nicht erfunden: alle drei stammen von
# echten Detailseiten (29.8.2026 abgerufen).
# ---------------------------------------------------------------------------
print()
print("openpetition._startdatum() — drei Datumsformate der Statusleiste")

for text, soll, was in [
    # muss greifen
    ("Gestartet 28.08.2026 Sammlung noch > 5 Monate Einreichung",
     "2026-08-28", "tagesgenau (frische Petition)"),
    ("Gestartet Mai 2026 Sammlung noch > 9 Wochen Einreichung",
     "2026-05-01", "monatsgenau → Tag 01"),
    ("Gestartet März 2025 Sammlung", "2025-03-01", "Monat mit Umlaut"),
    ("Gestartet 01.01.2020 Sammlung", "2020-01-01", "einstellige Tage/Monate"),
    # darf NICHT greifen — die Gegenproben
    ("Gestartet 2024 Sammlung noch > 4 Monate", None,
     "nur Jahr → bewusst kein Datum statt erfundenem Monat"),
    ("Gestartet 31.02.2026 Sammlung", None, "unmöglicher Tag → nichts"),
    ("Gestartet 28.13.2026 Sammlung", None, "Monat 13 → nichts"),
    ("Gestartet Frühling 2026", None, "kein Monatsname → nichts"),
    ("Sammlung noch > 5 Monate Einreichung", None,
     "ohne das Wort Gestartet → nichts"),
    ("", None, "leerer Text → nichts"),
]:
    pruefe(was, openpetition._startdatum(text), soll)

# Die Reihenfolge im Ausdruck ist keine Geschmacksfrage: stünde die
# monatsgenaue Form zuerst und wäre sie etwas großzügiger geschnitten, griffe
# sie in „Gestartet 28.08.2026" nach der falschen Zahl.
pruefe("tagesgenau schlägt monatsgenau (Reihenfolge)",
       openpetition._startdatum("Gestartet 28.08.2026"), "2026-08-28")


# ---------------------------------------------------------------------------
# openpetition: Land aus dem KATEGORIE-Link (4.9.2026)
#
# Die Petitionsadresse trägt nie ein Länderstück (/petition/online/<slug>) —
# daran ist die frühere Einschätzung „nicht ableitbar" hängen geblieben. Der
# Kategorie-Link trägt es. Am Bestand gemessen: AT 181, CH 76, IT 3, BE 2,
# HR/ES/LU/US/AU je 1, ohne Stück 1.636 (Summe 1.903, kein Satz verloren).
_LAND_RE = openpetition.LAND_IM_KATEGORIELINK_RE


def _land_aus(link):
    m = _LAND_RE.search(link or "")
    return m.group(1).upper() if m else "DE"


for link, soll, was in [
    ("https://www.openpetition.de/at/petitionen?category=5", "AT",
     "Länderstück /at/ wird gelesen"),
    ("https://www.openpetition.de/ch/petitionen?category=12", "CH",
     "… ebenso /ch/"),
    ("https://openpetition.de/it/petitionen?category=1", "IT",
     "… auch ohne www"),
    ("https://www.openpetition.de/petitionen?category=5", "DE",
     "ohne Länderstück ⇒ Deutschland"),
    ("", "DE", "ohne Kategorie-Link ⇒ Deutschland"),
    # ⚠️ Negativkontrolle: ein fremder Host darf KEIN Land setzen können.
    # Ohne die Verankerung stünde hier AT, und ein beliebiger Fremdlink im
    # Seitentext könnte die Landzuordnung einer Petition bestimmen.
    ("https://boese.de/at/petitionen?category=5", "DE",
     "fremder Host setzt kein Land"),
    ("https://openpetition.de.boese.de/at/petitionen?category=5", "DE",
     "… auch nicht als Sub-Domain-Trick"),
]:
    pruefe(was, _land_aus(link), soll)


# ---------------------------------------------------------------------------
# foodwatch: der österreichische Baum (4.9.2026)
#
# /at/ ist DEUTSCHsprachig wie /de/, aber ein anderes Land. Die Adressstruktur
# musste gemessen werden — Österreich liegt eine Ebene tiefer:
#   DE  /de/mitmachen/<slug>            AT  /at/mitmachen/petitionen/<slug>
import foodwatch_scraper as _fw                                  # noqa: E402

pruefe("foodwatch: deutscher Schlüssel → deutsche Adresse",
       _fw._url_fuer("aspartam-verbieten"),
       "https://www.foodwatch.org/de/mitmachen/aspartam-verbieten")
pruefe("foodwatch: at-Präfix → österreichische Adresse",
       _fw._url_fuer("at/aspartam-verbieten"),
       "https://www.foodwatch.org/at/mitmachen/petitionen/aspartam-verbieten")
pruefe("foodwatch: Land am Schlüssel ablesbar",
       [_fw._land_fuer("aspartam-verbieten"), _fw._land_fuer("at/x")],
       ["DE", "AT"])
# ⚠️⚠️ Der Kern der Sache: `aspartam-verbieten` gibt es in BEIDEN Ländern, und
# beide teilen sich EINE Bestandsdatei. Ohne den Präfix überschriebe ein Satz
# den anderen lautlos — ein verlorener Datensatz, den keine Zählung meldet.
pruefe("foodwatch: gleicher Slug, verschiedene Länder ⇒ verschiedene Adressen",
       _fw._url_fuer("aspartam-verbieten") != _fw._url_fuer("at/aspartam-verbieten"),
       True)
# Jeder Länderbaum braucht seinen eigenen Maßstab, sonst greift der Riegel
# core.eigene_adresse im anderen Baum nie.
pruefe("foodwatch: je Baum ein eigenes Prüfmuster",
       [_fw._muster_fuer("x") is _fw.DETAILADRESSE_RE,
        _fw._muster_fuer("at/x") is _fw.AT_DETAILADRESSE_RE], [True, True])
for u, soll, was in [
    ("https://www.foodwatch.org/at/mitmachen/petitionen/echt", True,
     "AT-Muster nimmt die echte Adresse"),
    ("https://boese.de/at/mitmachen/petitionen/x", False,
     "… und keinen fremden Host"),
    ("https://foodwatch.org.boese.de/at/mitmachen/petitionen/x", False,
     "… auch nicht als Sub-Domain-Trick"),
    ("https://www.foodwatch.org/de/mitmachen/x", False,
     "… und nicht den deutschen Baum"),
]:
    pruefe(was, bool(_fw.AT_DETAILADRESSE_RE.match(u)), soll)


# ---------------------------------------------------------------------------
# 4. sanitize_fragment() — <style>/<script> müssen GANZ weg
#
# Warum das hier steht (30.8.2026): Nutzermeldung, die Avaaz-Petition „Welt an
# Trump" zeige mitten im Text ihr Seiten-CSS („#sign_the_letter_disclaimer {
# margin-top: 40px; … }"). Ursache war unwrap() für alles Unerlaubte — richtig
# für <div>/<span>, falsch für Elemente, deren INHALT Quelltext ist. Über alle
# 19.919 ausgelieferten Volltexte gemessen: 25 betroffen (0,13 %).
#
# ⚠️ Der dritte Fall ist die eigentliche Falle: find_all() liefert eine
# MOMENTAUFNAHME. Wird ein <svg> entfernt, hängt sein <path> noch in dieser
# Liste, aber nicht mehr im Baum — ein unwrap() darauf wirft. Ohne die
# decomposed-Sperre stirbt hier die ganze Beschreibung, nicht nur das CSS.
# ---------------------------------------------------------------------------
print()
print("sanitize_fragment() — Quelltext-Elemente")


def sanitiert(html: str) -> str:
    node = BeautifulSoup(html, "html.parser").div
    return core.sanitize_fragment(node, "https://x.test")


pruefe("<style> verschwindet samt Inhalt",
       sanitiert("<div><p>Hallo</p><style>#a { color: red; }</style></div>"),
       "<p>Hallo</p>")
pruefe("<script> verschwindet samt Inhalt",
       sanitiert("<div><p>Hi</p><script>var x = 1;</script></div>"),
       "<p>Hi</p>")
pruefe("<svg> mit Kind reisst nichts mit (decomposed-Sperre)",
       sanitiert("<div><svg><path d='M0 0'/></svg><p>X</p></div>"), "<p>X</p>")
pruefe("<iframe> verschwindet",
       sanitiert("<div><iframe src='https://y.test'></iframe><p>Y</p></div>"),
       "<p>Y</p>")
# Gegenprobe: ein GEWÖHNLICHER unerlaubter Tag wird weiterhin AUSGEPACKT, sein
# Text bleibt. Ohne diesen Fall bewiese das Obige nur, dass die Funktion
# irgendetwas wegwirft.
pruefe("<div>/<span> werden weiter ausgepackt, Text bleibt",
       sanitiert("<div><span>Text bleibt</span></div>"), "<p>Text bleibt</p>")
pruefe("erlaubte Tags bleiben unangetastet",
       sanitiert("<div><p>A</p><ul><li>B</li></ul></div>"),
       "<p>A</p><ul><li>B</li></ul>")


# ---------------------------------------------------------------------------
# 4b. _sichere_url() — eine unzerlegbare Adresse darf nicht WERFEN
#
# Anlass (29.11.2026): `urljoin("https://…", "//[")` wirft
# ValueError('Invalid IPv6 URL'), und der Aufruf stand in _sichere_url
# ungeschützt. Folge am Change.org-Sprachsweep: 62 von 95 Läufen
# (13.10.–29.11.) abgebrochen, je bis zu 1.500 Abrufe verworfen — und nicht
# ein Datensatz fiel aus, sondern der ganze Plattformlauf. Reproduziert an
# einer echten Petitionsseite mit EINEM eingefügten href="//[".
#
# ⚠️ Die Gegenproben sind hier der Kern: „gibt None zurück" allein wäre auch
# bei einer Funktion erfüllt, die ALLES verwirft — dann hätte die App keine
# Links mehr. Deshalb steht neben jedem Wurffall ein Fall, der durchkommen
# MUSS, und einer, der weiter fallen muss (javascript:).
# ---------------------------------------------------------------------------
print()
print("_sichere_url() — unzerlegbare Adressen")

_BASIS = "https://x.test/p/irgendeine-petition"

pruefe("unbalanciertes '[' im Host wirft nicht, sondern verwirft",
       (core._sichere_url("//[", _BASIS),
        core._sichere_url("//[::1", _BASIS),
        core._sichere_url("http://[::1/x", _BASIS)),
       (None, None, None))
# Gegenproben: die Funktion darf nicht einfach immer None sagen.
pruefe("absolute http-Adresse kommt weiter durch",
       core._sichere_url("https://y.test/z", _BASIS), "https://y.test/z")
pruefe("relative Adresse wird weiter absolut gemacht",
       core._sichere_url("/rel", _BASIS), "https://x.test/rel")
pruefe("javascript: fällt weiter durch die Schemaprüfung",
       (core._sichere_url("javascript:alert(1)", _BASIS),
        core._sichere_url("data:text/html,x", _BASIS)),
       (None, None))
# Und dasselbe eine Schicht höher, am echten Aufrufweg des Scrapers.
pruefe("kaputter href: der Link wird ausgepackt, der Text bleibt",
       sanitiert("<div><p>A <a href='//['>Link</a></p></div>"), "<p>A Link</p>")
pruefe("kaputtes img-src: das Bild fliegt ganz raus",
       sanitiert("<div><p>A</p><img src='//['/></div>"), "<p>A</p>")
pruefe("heiler Link übersteht sanitize_fragment mit href und rel",
       ('href="https://y.test/z"' in sanitiert(
            "<div><p><a href='https://y.test/z'>L</a></p></div>"),
        'rel="noopener"' in sanitiert(
            "<div><p><a href='https://y.test/z'>L</a></p></div>")),
       (True, True))


# ---------------------------------------------------------------------------
# 4c. sprachsweep() — das Fenster muss auch bei einem Absturz vermerkt werden
#
# Strukturprüfung statt Lauf: der echte Sweep braucht Netz, Bestände und
# Stunden. Geprüft wird deshalb die EINE Eigenschaft, deren Fehlen den Schaden
# erzeugt hat — `archiv_mergen` lag hinter der Schleife, also nahm ein
# Absturz in der Schleife das ganze Fenster mit. Nicht vermerkt heißt beim
# nächsten Lauf „noch nie angesehen": derselbe Vorrat, derselbe Absturz.
#
# ⚠️ Eine Strukturprüfung belegt NICHT, dass das Archiv geschrieben wird —
# nur, dass der Aufruf im finally-Zweig steht. Die Wirkung belegt der Lauf
# im Protokoll („Sweep: N von 1500 Kandidaten ohne Archiveintrag").
# ---------------------------------------------------------------------------
print()
print("sprachsweep() — Archivieren liegt im finally")


def _archiv_mergen_im_finally() -> bool:
    quelle = Path(changeorg.__file__).read_text(encoding="utf-8")
    for knoten in ast.walk(ast.parse(quelle, changeorg.__file__)):
        if not (isinstance(knoten, ast.FunctionDef)
                and knoten.name == "sprachsweep"):
            continue
        for versuch in ast.walk(knoten):
            if not isinstance(versuch, ast.Try):
                continue
            for zweig in versuch.finalbody:
                if "archiv_mergen" in ast.unparse(zweig):
                    return True
    return False


pruefe("archiv_mergen() steht im finally-Zweig von sprachsweep()",
       _archiv_mergen_im_finally(), True)
# Negativkontrolle der Prüfung selbst: sie darf nicht für jede Funktion
# „True" sagen — sonst belegte sie nichts.
pruefe("Strukturprüfung unterscheidet (run_en hat kein solches finally)",
       "archiv_mergen" in inspect.getsource(changeorg.run_en), False)


# ---------------------------------------------------------------------------
# 5. CODE_IM_TEXT_RE — Prüfung (f): Quelltext im Petitionstext
#
# Die Textbausteine sind ABGELESEN, nicht erfunden: alle „muss greifen"-Fälle
# stammen wörtlich aus den am 30.8.2026 gemessenen 25 echten Fundstellen.
#
# ⚠️ Die Gegenproben sind hier wichtiger als die Treffer. Das Muster läuft über
# JEDE Beschreibung im Bestand; ein Fehlalarm bedeutet eine Warnung, die täglich
# blinkt und niemandem gehört. Deshalb steht zu jedem „muss greifen" ein
# Fließtext-Fall dicht daneben, der NICHT greifen darf.
# ---------------------------------------------------------------------------
print()
print("CODE_IM_TEXT_RE — Quelltext im Petitionstext")

for text, soll, was in [
    # muss greifen — alle wörtlich aus dem echten Bestand
    ("<p>Bitte unterschreiben</p>{\nmargin-top: 40px;\nmargin-left: 20px;\n}",
     True, "CSS-Block (der Anlassfall „Welt an Trump“)"),
    ('{mso-style-name:"Table Normal"; mso-tstyle-rowband-size:0;}', True,
     "Word-Einfügerest mso-style-name"),
    ("<p>Text</p>function(){ etwas(); }", True, "function(){ …"),
    ("<p>A</p>{ display:none; }", True, "einzeilige CSS-Regel"),
    ("<p>A</p><style>#x{color:red}</style>", True,
     "übrig gebliebenes <style>-Tag"),
    ("<p>A</p>document.getElementById('x')", True, "DOM-Zugriff"),
    # darf NICHT greifen — Fließtext, der nur so AUSSIEHT
    ("<p>Wir fordern: {Platzhalter} einsetzen</p>", False,
     "geschweifte Klammer im Fließtext"),
    ("<p>Erstens: mehr Geld; zweitens: mehr Zeit</p>", False,
     "Doppelpunkt und Semikolon ohne Klammern"),
    ("<p>Die Funktion der Verwaltung ist unklar</p>", False,
     "das Wort Funktion im Fließtext"),
    ("<p>Öffnungszeiten: 9:00 bis 17:00 Uhr</p>", False, "Uhrzeiten"),
    ("<p>A</p><ul><li>B</li></ul>", False, "gewöhnliches Listen-HTML"),
    ("", False, "leerer Text"),
]:
    pruefe(was, bool(core.CODE_IM_TEXT_RE.search(text)), soll)


# Das Muster zu prüfen genügt NICHT: es beweist nicht, dass der Melder auch
# feuert. Deshalb derselbe Weg wie bei (e) — über _bestandspruefung.
def code_lauf(mit_code: int, sauber: int) -> bool:
    """True, wenn Prüfung (f) meldet."""
    core._TLS.platform = "selbsttest"
    core._TLS.lauf_meta = {"new_petitions_last_run": [], "available": 100}
    core.BEFUNDE.pop("selbsttest", None)
    store = {}
    for i in range(mit_code):
        store[f"c{i}"] = {"slug": f"c{i}", "url": f"https://x.test/c{i}",
                          "title": f"C{i}", "status": "online",
                          "description_full": "<p>Text</p>{ margin-top: 40px; }"}
    for i in range(sauber):
        store[f"s{i}"] = {"slug": f"s{i}", "url": f"https://x.test/s{i}",
                          "title": f"S{i}", "status": "online",
                          "description_full": "<p>Ganz gewöhnlicher Text</p>"}
    befunde, _ = core._bestandspruefung(store, {})
    return "Quelltext im Petitionstext" in [b["thema"] for b in befunde]


pruefe("ein einziger Satz mit Quelltext → meldet", code_lauf(1, 99), True)
pruefe("Bestand ganz ohne Quelltext → still", code_lauf(0, 100), False)
pruefe("leerer Bestand → still", code_lauf(0, 0), False)


# ---------------------------------------------------------------------------
# 5b. BALLAST_IN_KURZFASSUNG_RE — Prüfung (g): Ballast in der Kurzfassung
#
# ⚠️⚠️ Der TRAGENDE Fall ist das Paar weiter unten: dieselbe echte Kurzfassung,
# bei der (f) schweigt und (g) meldet. Ohne ihn wäre nicht zu unterscheiden, ob
# (g) etwas Neues bewacht oder nur (f) verdoppelt — und „verdoppelt" wäre ein
# Melder, der nichts bewacht, aber zweimal blinkt.
# ⚠️ Die Gegenproben sind auch hier wichtiger als die Treffer: das Muster läuft
# über JEDE Kurzfassung im Bestand, und englische Petitionstexte schreiben
# tatsächlich „[if you agree]".
# ---------------------------------------------------------------------------
print()
print("BALLAST_IN_KURZFASSUNG_RE — Ballast in der Kurzfassung")

# Wörtlich die am 12.10.2026 ausgelieferte Kurzfassung (201 Zeichen, bei „<s…"
# abgeschnitten) — NICHT nachgebaut.
_ECHTE_KURZFASSUNG = (
    "<!--[if gte mso 9]><xml> </xml><![endif]--> <!--[if gte mso 9]><xml> "
    "Normal 0 false false false EN-US X-NONE X-NONE </xml><![endif]-->"
    "<!--[if gte mso 9]><xml> </xml><![endif]--><!--[if gte mso 10]> <s…")

for text, soll, was in [
    (_ECHTE_KURZFASSUNG, True, "die ECHTE abgeschnittene Kurzfassung"),
    ("<!--[if gte mso 9]><xml>x</xml><![endif]-->", True, "unmaskierte Form"),
    ("&lt;!--[if gte mso 9]&gt;&lt;xml&gt;", True, "maskierte Form"),
    ('{mso-style-name:"Table Normal";}', True, "Word-Rest OHNE bedingten Block"),
    # darf NICHT greifen
    ("If you agree, please sign [if you agree]", False,
     "englischer Fließtext mit „[if you agree]“"),
    ("Wir fordern: if (x) dann y", False, "das Wort if im Fließtext"),
    ("<p>Ein ganz gewöhnlicher Petitionstext</p>", False, "gewöhnlicher Text"),
    ("<!-- ein normaler Kommentar -->", False, "gewöhnlicher HTML-Kommentar"),
    ("Die Firma heißt Mso-Tech und baut Zäune", False,
     "mso ohne Doppelpunkt-Eigenschaft"),
    ("", False, "leere Kurzfassung"),
]:
    pruefe(was, bool(core.BALLAST_IN_KURZFASSUNG_RE.search(text)), soll)

# ⚠️⚠️ DAS PAAR — die Begründung für einen eigenen Melder, in zwei Zeilen.
# Über alle 41 Bestände gemessen (48.973 Sätze): CODE_IM_TEXT_RE trifft diese
# Kurzfassung 0×, weil der <style>-Teil beim Kürzen auf 200 Zeichen wegfiel.
pruefe("Blindstelle: (f) sieht die echte Kurzfassung NICHT",
       bool(core.CODE_IM_TEXT_RE.search(_ECHTE_KURZFASSUNG)), False)
pruefe("…und (g) sieht sie",
       bool(core.BALLAST_IN_KURZFASSUNG_RE.search(_ECHTE_KURZFASSUNG)), True)


def ballast_lauf(mit_ballast: int, sauber: int, kurz: str | None = None) -> bool:
    """True, wenn Prüfung (g) meldet. Gleicher Weg wie code_lauf: über
    _bestandspruefung, nicht nur am Muster — ein Muster beweist nicht, dass der
    Melder auch feuert."""
    core._TLS.platform = "selbsttest"
    core._TLS.lauf_meta = {"new_petitions_last_run": [], "available": 100}
    core.BEFUNDE.pop("selbsttest", None)
    store = {}
    for i in range(mit_ballast):
        store[f"b{i}"] = {"slug": f"b{i}", "url": f"https://x.test/b{i}",
                          "title": f"B{i}", "status": "online",
                          "summary": kurz or _ECHTE_KURZFASSUNG,
                          "description_full": "<p>Sauberer Text</p>"}
    for i in range(sauber):
        store[f"s{i}"] = {"slug": f"s{i}", "url": f"https://x.test/s{i}",
                          "title": f"S{i}", "status": "online",
                          "summary": "Ganz gewöhnliche Kurzfassung",
                          "description_full": "<p>Sauberer Text</p>"}
    befunde, _ = core._bestandspruefung(store, {})
    return "Ballast in der Kurzfassung" in [b["thema"] for b in befunde]


pruefe("eine einzige Kurzfassung mit Ballast → meldet",
       ballast_lauf(1, 99), True)
pruefe("Bestand ganz ohne Ballast → still", ballast_lauf(0, 100), False)
pruefe("leerer Bestand → still", ballast_lauf(0, 0), False)
# ⚠️⚠️ Die wichtigste Gegenprobe des GANZEN Blocks: der Melder darf nicht an
# `description_full` hängen. Wäre (g) versehentlich auf dieselbe Spalte wie (f)
# verdrahtet, bliebe er hier still — die Sätze oben tragen ja eine SAUBERE
# Beschreibung. Genau diesen Fall soll er fangen.
pruefe("description_full sauber, Kurzfassung nicht → (g) meldet trotzdem",
       ballast_lauf(1, 50), True)
pruefe("Gegenprobe: englischer Fließtext stiftet KEINE Meldung",
       ballast_lauf(3, 50, kurz="If you agree [if you agree] please sign"),
       False)
pruefe("der Melder zählt in die Kennzahlen",
       "mit_ballast_in_kurzfassung"
       in inspect.getsource(core._bestandspruefung), True)


# ---------------------------------------------------------------------------
# 5. host_gesperrt() — Folgemeldungen bei ausgelassenem Host
# ---------------------------------------------------------------------------
# Anlass (30.8.2026): Das Dashboard zählte eine Ursache mehrfach — Europarl mit
# „Host ausgelassen" UND „Entdeckung 0 Treffer", Ekō mit „Host ausgelassen" UND
# „Startdatum rückt nicht nach". Die zweiten Zeilen sind garantierte Folgen der
# ersten. ⚠️ Der Riegel-Befund selbst darf NIE stumm werden; genau das prüft
# der letzte Fall unten, sonst hätte man die Sperre statt des Lärms entfernt.
def gesperrt_lauf(mit, ohne, datum, neue, available, gesperrt):
    core._TLS.platform = "selbsttest"
    core.BEFUNDE.pop("selbsttest", None)
    if gesperrt:
        core.befund("warnung", core.THEMA_HOST_AUSGELASSEN, "x.test: HTTP 429")
    core._TLS.lauf_meta = {"new_petitions_last_run": [f"n{i}" for i in range(neue)],
                           "available": available}
    befunde, _ = core._bestandspruefung(datums_bestand(mit, ohne, datum), {})
    return {b["thema"] for b in befunde}


def entdeckung_meldet(gesperrt) -> bool:
    core._TLS.platform = "selbsttest"
    core.BEFUNDE.pop("selbsttest", None)
    if gesperrt:
        core.befund("warnung", core.THEMA_HOST_AUSGELASSEN, "x.test: HTTP 202")
    core.entdeckung("Testzweig", 0, erwartet_min=10)
    return any(b["thema"].startswith("Entdeckung")
               for b in core.BEFUNDE.get("selbsttest", []))


print()
print("host_gesperrt() — Folgemeldungen unterdrücken")
# ⚠️ Ekō hat available = 39 TROTZ Sperre (der Riegel greift erst nach der
# Entdeckung). Ein Test, der available == 0 als Kennzeichen unterstellt, ginge
# an genau diesem Fall vorbei — deshalb steht hier überall available > 0.
pruefe("gesperrt + neue Sätze (Ekō-Fall) → Stufe 1 still",
       "Startdatum rückt nicht nach" in gesperrt_lauf(100, 0, TAG(225), 1, 39, True),
       False)
pruefe("gesperrt + keine neuen Sätze → auch Stufe 2 still",
       "Bestand altert" in gesperrt_lauf(100, 0, TAG(225), 0, 39, True), False)
pruefe("NICHT gesperrt + neue Sätze (openPetition-Fall) → meldet",
       "Startdatum rückt nicht nach" in gesperrt_lauf(100, 0, TAG(121), 12, 2000, False),
       True)
pruefe("NICHT gesperrt, nichts Neues, sehr alt → Stufe 2 meldet",
       "Bestand altert" in gesperrt_lauf(100, 0, TAG(121), 0, 2000, False), True)
pruefe("gesperrt + 0 Treffer (Europarl-Fall) → Entdeckung still",
       entdeckung_meldet(True), False)
pruefe("NICHT gesperrt + 0 Treffer → Entdeckung meldet",
       entdeckung_meldet(False), True)
# Die Sperrmeldung selbst muss überleben — sonst wäre das Aufräumen ein
# Zudecken.
core._TLS.platform = "selbsttest"
core.BEFUNDE.pop("selbsttest", None)
core.befund("warnung", core.THEMA_HOST_AUSGELASSEN, "x.test: HTTP 429")
core.entdeckung("Testzweig", 0, erwartet_min=10)
pruefe("die Sperrmeldung selbst bleibt stehen",
       any(b["thema"] == core.THEMA_HOST_AUSGELASSEN
           for b in core.BEFUNDE.get("selbsttest", [])), True)


# ---------------------------------------------------------------------------
# 5b. entdeckung(abrufe=…) — „Seitenumbau" von „gar nicht angekommen" trennen
# ---------------------------------------------------------------------------
# Anlass (30.11.2026): der Wochenbericht meldete für europarl „0 Treffer – Zweig
# vermutlich ausgefallen (Seitenumbau?)", während dieselbe Adresse von hier
# HTTP 200 mit 89 DE-Slugs lieferte — am Laufort antwortet die AWS-WAF mit 202.
# Dieselbe Fehldeutung schon am 16.11.2026 bei foodwatch (vier Zweige, Ursache
# HTTP 403 auf die Browser-Kennung). Der Melder hatte in beiden Fällen RECHT,
# nur sein Text zeigte in die falsche Richtung.
# ⚠️⚠️ Der zweite Fall unten ist der eigentliche Test: dass „Seitenumbau?" in
# der neuen Lage VERSCHWINDET. Ohne ihn würde ein Text, der beide Sätze trägt,
# als Erfolg durchgehen — und genau der wäre keine Unterscheidung.
def entdeckung_befund(gesperrt=False, abrufe=0, abrufe_ok=0, treffer=0):
    core._TLS.platform = "selbsttest"
    core.BEFUNDE.pop("selbsttest", None)
    if gesperrt:
        core.befund("warnung", core.THEMA_HOST_AUSGELASSEN, "x.test: HTTP 202")
    core.entdeckung("Testzweig", treffer, erwartet_min=10, name_en="test branch",
                    abrufe=abrufe, abrufe_ok=abrufe_ok)
    for b in core.BEFUNDE.get("selbsttest", []):
        if b["thema"].startswith("Entdeckung"):
            return b
    return {"text": "", "text_en": ""}


print()
print("entdeckung(abrufe=…) — unerreichbar ist kein Seitenumbau")
unerreichbar = entdeckung_befund(abrufe=27, abrufe_ok=0)
teilweise = entdeckung_befund(abrufe=27, abrufe_ok=3)
ohne_angabe = entdeckung_befund()
pruefe("kein Abruf mit 200 → nennt die Quelle unerreichbar",
       "Quelle unerreichbar, KEIN Seitenumbau" in unerreichbar["text"], True)
pruefe("kein Abruf mit 200 → die Umbau-VERMUTUNG ist weg",
       "Seitenumbau?" in unerreichbar["text"], False)
pruefe("teilweise durchgekommen → Umbau-Vermutung bleibt",
       "Seitenumbau?" in teilweise["text"], True)
pruefe("teilweise durchgekommen → Quote steht dabei",
       "HTTP 200 bei 3 von 27 Abrufen" in teilweise["text"], True)
# ⚠️ Einzahl: foodwatch hat Zweige mit genau EINEM Abruf. „0 von 1 Abrufen"
# wäre falsches Deutsch in einer Zeile, die der User im Bericht liest.
einzeln = entdeckung_befund(abrufe=1, abrufe_ok=0)
pruefe("ein einzelner Abruf → Einzahl im Text",
       "0 von 1 Abruf mit HTTP 200" in einzeln["text"], True)
pruefe("ein einzelner Abruf → keine Mehrzahl stehengeblieben",
       "1 Abrufen" in einzeln["text"], False)
pruefe("ein einzelner Abruf → Einzahl auch englisch",
       "0 of 1 request returned" in einzeln["text_en"], True)
# Rückwärtskompatibilität: die 20 nicht verdrahteten Aufrufe (eko, avaaz,
# foodwatch, wemove, changeorg, …) müssen wörtlich dieselbe Meldung behalten.
pruefe("ohne Angabe → Text wörtlich der alte",
       ohne_angabe["text"],
       "0 Treffer – erwartet mindestens 10. Zweig vermutlich ausgefallen "
       "(Seitenumbau?).")
pruefe("gesperrter Host bleibt still, auch mit Abruf-Angabe",
       entdeckung_befund(gesperrt=True, abrufe=27)["text"], "")
pruefe("genug Treffer → still, auch wenn kein Abruf 200 war",
       entdeckung_befund(abrufe=27, abrufe_ok=0, treffer=50)["text"], "")
# ⚠️⚠️ Schnittstellen-Rechnung, nicht Geschmack: der Wochenbericht schneidet
# den Text bei 140 Zeichen (wochenbericht.py, _meldungen), Dashboard und
# CI-Anmerkung bei 200, befund() selbst bei 300. Die UNTERSCHEIDUNG muss vor
# dem ersten Schnitt stehen — am 8.11.2026 hatte eine Begründung voran die
# eigentliche Folge aus beiden Vorschauen gedrängt.
pruefe("die Unterscheidung steht vor dem 140-Zeichen-Schnitt",
       "KEIN Seitenumbau" in unerreichbar["text"][:140], True)
pruefe("englische Fassung ebenso",
       "NOT a page redesign" in unerreichbar["text_en"][:140], True)
pruefe("Text bleibt unter dem 300-Zeichen-Schnitt von befund()",
       max(len(unerreichbar["text"]), len(unerreichbar["text_en"])) < 300, True)

# ⚠️⚠️ Und die VERDRAHTUNG, nicht nur der Melder: ohne diesen Fall bliebe die
# Datei grün, wenn jemand `abrufe=` am Aufruf wegnimmt oder `_suche_jahr` wieder
# ein nacktes int zurückgeben lässt. Der Zustand (WAF-202) ist von hier nicht
# herstellbar — die Challenge kommt nur am Laufort —, deshalb ein Stub.
class _EntdeckungsFetcher:
    """Liefert jedem Abruf dieselbe Antwort. ⚠️ 202 ist `ok` (status < 400),
    aber keine Nutzseite — genau diese Unterscheidung wird hier geprüft."""

    def __init__(self, status: int, text: str):
        self._a = SimpleNamespace(status_code=status, text=text,
                                  ok=200 <= status < 400)

    def get(self, url, timeout=None):
        return self._a


def europarl_entdeckung(status, text):
    core._TLS.platform = "selbsttest"
    core.BEFUNDE.pop("selbsttest", None)
    gefunden = europarl.discover_slugs(_EntdeckungsFetcher(status, text))
    for b in core.BEFUNDE.get("selbsttest", []):
        if b["thema"].startswith("Entdeckung"):
            return len(gefunden), b["text"]
    return len(gefunden), ""


_SLUGS = "".join(f'<a href="?petitionNumber={i:04d}%252F2026">x</a>'
                 for i in range(60))
waf_n, waf_text = europarl_entdeckung(202, "<html>awswaf challenge</html>")
gut_n, gut_text = europarl_entdeckung(200, _SLUGS)
umbau_n, umbau_text = europarl_entdeckung(200, "<html>neu gebaut</html>")
pruefe("europarl verdrahtet: WAF-202 → 0 gefunden", waf_n, 0)
pruefe("europarl verdrahtet: WAF-202 → Quelle unerreichbar",
       "Quelle unerreichbar, KEIN Seitenumbau" in waf_text, True)
pruefe("europarl verdrahtet: WAF-202 → keine Umbau-Vermutung",
       "Seitenumbau?" in waf_text, False)
pruefe("europarl verdrahtet: 200 mit Treffern → Zweig still", (gut_n, gut_text), (60, ""))
_EU_ABRUFE = date.today().year - europarl.JAHR_AB + 2      # Jahrgänge + Zähler
pruefe("europarl verdrahtet: 200 ohne Treffer → Umbau-Vermutung mit Quote",
       "Seitenumbau?" in umbau_text
       and f"{_EU_ABRUFE} von {_EU_ABRUFE} Abrufen"
       in umbau_text, True)

# Dieselbe Verdrahtung bei den zwei anderen Plattformen, deren Quellen am
# Laufort wegbrechen. ⚠️ Die Zahlen sind hier KLEIN (foodwatch 1 Abruf je
# Zweig, wemove 2) — genau deshalb stehen sie dabei: die Einzahl-Fassung des
# Textes greift nur hier, und ein vertauschtes `abrufe=` fiele sonst nicht auf.
import wemove_scraper as _wm                                      # noqa: E402


def befunde_von(fn, status, text, *a, **kw):
    core._TLS.platform = "selbsttest"
    core.BEFUNDE.pop("selbsttest", None)
    fn(_EntdeckungsFetcher(status, text), *a, **kw)
    return {b["thema"]: b["text"] for b in core.BEFUNDE.get("selbsttest", [])
            if b["thema"].startswith("Entdeckung")}


# foodwatch, 403 — der echte Fall vom 16.11.2026: beide Länderzweige melden,
# jeder mit genau EINEM Abruf.
fw = befunde_von(_fw.discover_slugs, 403, "<html>nginx</html>")
pruefe("foodwatch verdrahtet: beide Zweige melden",
       sorted(fw), ["Entdeckung „Mitmachen-Übersicht“",
                    "Entdeckung „Österreich-Petitionsliste“"])
pruefe("foodwatch verdrahtet: 403 → unerreichbar, Einzahl",
       all("0 von 1 Abruf mit HTTP 200" in t and "Seitenumbau?" not in t
           for t in fw.values()), True)
# Gegenprobe: 200 ohne Treffer ist bei foodwatch WIRKLICH ein Umbau-Verdacht.
fw200 = befunde_von(_fw.discover_slugs, 200, "<html>neu gebaut</html>")
pruefe("foodwatch: 200 ohne Treffer → Umbau-Vermutung mit Quote",
       all("Seitenumbau?" in t and "HTTP 200 bei 1 von 1 Abruf" in t
           for t in fw200.values()), True)

# wemove, 202 — die Bot-Challenge von action.wemove.eu, zwei Quellen je Zweig.
wm = befunde_von(_wm.discover_slugs, 202, "<html>challenge</html>")
pruefe("wemove verdrahtet: 202 → unerreichbar, 0 von 2",
       "0 von 2 Abrufen mit HTTP 200"
       in wm.get("Entdeckung „Startseite + Kampagnen-Übersicht“", ""), True)
wm_lang = befunde_von(_wm.discover_sprache_slugs, 202, "<html>challenge</html>",
                      "it")
pruefe("wemove verdrahtet: auch der Sprachzweig",
       "0 von 2 Abrufen mit HTTP 200"
       in wm_lang.get("Entdeckung „Startseite + Kampagnen-Übersicht (it)“", ""),
       True)

# Der dritte foodwatch-Zweig (run_zweig für fr/nl) braucht Store und args und
# ist hier nicht fahrbar. Statt ihn auszulassen, die zwei Eigenschaften, an
# denen er scheitern würde: die Angabe steht am Aufruf, und `abrufe` kann nicht
# 0 werden — bei `abrufe=0` fiele er stumm auf den alten Text zurück.
pruefe("foodwatch run_zweig: Angabe steht am Aufruf",
       "abrufe=len(z[\"liste\"])" in inspect.getsource(_fw.run_zweig), True)
pruefe("foodwatch run_zweig: jeder Zweig hat mindestens eine Listenadresse",
       sorted(k for k, z in _fw.ZWEIGE.items() if not z["liste"]), [])


# ---------------------------------------------------------------------------
# 5c. Die Verdrahtung in ALLEN Scrapern — statisch über den Syntaxbaum
# ---------------------------------------------------------------------------
# ⚠️⚠️ Diese eine Prüfung ersetzt 21 einzelne: sie findet auch einen NEUEN
# Entdeckungszweig, den jemand morgen ohne die Angabe anlegt — und genau der
# bekäme dann wieder „Seitenumbau?" für eine Quelle, die gar nicht antwortet.
# Die Ausnahme ist nicht gelistet, sondern ABGELEITET: bei `aufgegeben=True`
# kehrt core.entdeckung zurück, bevor sie `abrufe` liest (die Null ist dort der
# gewollte Normalfall) — eine Angabe wäre toter Code. Eine Namensliste würde
# dagegen veralten, sobald ein Zweig umbenannt wird.
def entdeckungs_aufrufe():
    for pfad in sorted(glob.glob("*_scraper.py")):
        baum = ast.parse(Path(pfad).read_text(encoding="utf-8"))
        for knoten in ast.walk(baum):
            if (isinstance(knoten, ast.Call)
                    and isinstance(knoten.func, ast.Attribute)
                    and knoten.func.attr == "entdeckung"):
                erstes = knoten.args[0] if knoten.args else None
                # ⚠️⚠️ Nicht „trägt den Namen aufgegeben", sondern „trägt dort
                # die LITERALE True": avaaz übergibt
                # `aufgegeben=sprache in KEINE_PETITIONEN`, also einen Wert,
                # der zur Laufzeit meist False ist — dort WIRD `abrufe`
                # gelesen, und eine Ausnahme über den Namen hätte zwei echte
                # Zweige stillschweigend freigestellt. Gefunden hat das diese
                # Prüfung selbst, beim ersten Lauf.
                aufg = next((k.value for k in knoten.keywords
                             if k.arg == "aufgegeben"), None)
                yield {
                    "ort": f"{pfad}:{knoten.lineno}",
                    "name": (erstes.value
                             if isinstance(erstes, ast.Constant) else "<f-string>"),
                    "kw": {k.arg for k in knoten.keywords},
                    "immer_aufgegeben": (isinstance(aufg, ast.Constant)
                                         and aufg.value is True),
                }


alle_aufrufe = list(entdeckungs_aufrufe())
ohne_angabe = [a for a in alle_aufrufe
               if not a["immer_aufgegeben"]
               and not {"abrufe", "abrufe_ok"} <= a["kw"]]
print()
print("entdeckung(abrufe=…) — Verdrahtung über alle Scraper")
# Positivkontrolle: findet der Syntaxbaum-Lauf zu wenige Aufrufe, ist ER kaputt
# und nicht der Code — dann wäre „0 unverdrahtete" eine Aussage über nichts.
pruefe("der Syntaxbaum findet die Aufrufe überhaupt (Sollwert ≥ 21)",
       len(alle_aufrufe) >= 21, True)
pruefe("jeder Aufruf trägt abrufe= UND abrufe_ok=",
       [a["ort"] for a in ohne_angabe], [])
pruefe("die Ausnahme ist genau der dauerhaft aufgegebene Zweig",
       sorted(a["name"] for a in alle_aufrufe if a["immer_aufgegeben"]),
       ["Themenseiten (trendingTopics)"])
# Gegenprobe zur Ausnahme: ein `aufgegeben=`, das erst zur Laufzeit entschieden
# wird, darf NICHT freistellen — sonst wäre die Prüfung oben zahnlos.
pruefe("bedingtes aufgegeben= stellt nicht frei",
       sorted(a["name"] for a in alle_aufrufe
              if "aufgegeben" in a["kw"] and not a["immer_aufgegeben"]),
       ["Avaaz-eigene Kampagnen", "Petitions-Quellen"])
# Negativkontrolle des Musters: ein erfundener Attributname darf NICHTS treffen.
pruefe("Negativkontrolle: Muster trifft nicht alles",
       len([k for p in sorted(glob.glob("*_scraper.py"))
            for k in ast.walk(ast.parse(Path(p).read_text(encoding="utf-8")))
            if isinstance(k, ast.Call) and isinstance(k.func, ast.Attribute)
            and k.func.attr == "entdeckunx"]), 0)

# …und im LAUF, mit Stub: acht der verdrahteten Zweige über alle vier
# Zählarten (feste Quellenliste, hochgezählt, Paginierung, zwei Zähler in einer
# Schleife). ⚠️ Der Stub antwortet mit 202 — `ok` ist dann True, `status_code`
# aber nicht 200: fiele ein Zweig auf `resp.ok` zurück, stünde hier „HTTP 200
# bei n von n" statt „unerreichbar".
import avaaz_scraper as _av                                      # noqa: E402
import bundestag_scraper as _bt                                  # noqa: E402
import openpetition_scraper as _op                               # noqa: E402
import threefifty_scraper as _tf                                 # noqa: E402
import weact_scraper as _wa                                      # noqa: E402

for marke, fn, args, soll in (
        ("openpetition (Paginierung)", _op.discover_slugs, (), "0 von 1 Abruf"),
        ("eko de (Paginierung)", _eko.discover_slugs, (), "0 von 1 Abruf"),
        ("eko en (Paginierung)", _eko.discover_en_slugs, (), "0 von 1 Abruf"),
        ("bundestag (Fragment)", _bt.discover_slugs, (), "0 von 1 Abruf"),
        ("threefifty (Region × Zeit)", _tf.discover, (), "0 von 6 Abrufen"),
        ("weact (Sitemap + Seiten)", _wa.discover_slugs, ([],), "0 von 3 Abrufen"),
):
    core._TLS.platform = "selbsttest"
    core.BEFUNDE.pop("selbsttest", None)
    fn(_EntdeckungsFetcher(202, "<html>challenge</html>"), *args)
    texte = [b["text"] for b in core.BEFUNDE.get("selbsttest", [])
             if b["thema"].startswith("Entdeckung")]
    pruefe(f"{marke} → unerreichbar, {soll}",
           bool(texte) and all(soll in t and "Seitenumbau?" not in t
                               for t in texte), True)

# avaaz ist der Fall mit ZWEI Zählern in EINER Schleife: alle vier Quellen für
# die Petitionen, nur die zwei HTML-Seiten für die Kampagnen. Eine gemeinsame
# Zahl würde den Kampagnen-Zweig als „teilweise durchgekommen" ausweisen,
# obwohl er nichts gesehen hat.
core._TLS.platform = "selbsttest"
core.BEFUNDE.pop("selbsttest", None)
_av.discover_slugs(_EntdeckungsFetcher(202, '{"data":[]}'))
avaaz_texte = {b["thema"]: b["text"] for b in core.BEFUNDE.get("selbsttest", [])
               if b["thema"].startswith("Entdeckung")}
pruefe("avaaz: Petitionen zählen alle vier Quellen",
       "0 von 4 Abrufen"
       in avaaz_texte.get("Entdeckung „Petitions-Quellen“", ""), True)
pruefe("avaaz: Kampagnen zählen nur die zwei HTML-Seiten",
       "0 von 2 Abrufen"
       in avaaz_texte.get("Entdeckung „Avaaz-eigene Kampagnen“", ""), True)


# ---------------------------------------------------------------------------
# 6. felder_gesehen()/felder_melden() — „Neues Feld auf der Quellseite"
#
# Warum es das gibt (30.8.2026): ALLE anderen Melder fragen „fehlt etwas?".
# Keiner fragte „ist etwas NEU da?" — deshalb stand bei europarl seit jeher ein
# ungenutztes Feld `Country` auf jeder Detailseite, und aufgefallen ist es erst
# auf Nachfrage des Users.
#
# ⚠️ Der wichtigste Fall ist der DRITTE: die Menge muss nach dem Melden leer
# sein. Bliebe sie stehen, meldete der nächste Lauf dieselben Felder erneut —
# und weil `monitor.py --all` mehrere Plattformen nebenläufig scrapt, stünden
# fremde Felder in der Meldung der falschen Plattform.
# ---------------------------------------------------------------------------
print()
print("felder_melden() — Neues Feld auf der Quellseite")


def feld_lauf(gesehen, bekannt):
    """(unbekannte Felder, Zahl der Befunde)."""
    core._TLS.platform = "selbsttest"
    core.felder_zuruecksetzen()
    core.BEFUNDE.pop("selbsttest", None)
    core.felder_gesehen(gesehen)
    neu = core.felder_melden(bekannt)
    return neu, len(core.BEFUNDE.get("selbsttest", []))


BEKANNT = {"Topics", "Country", "Name"}
neu, n = feld_lauf(["Topics", "Country", "Name"], BEKANNT)
pruefe("alles bekannt → keine unbekannten Felder", neu, set())
pruefe("alles bekannt → still", n, 0)

neu, n = feld_lauf(["Topics", "Country", "Name", "Date of admissibility"], BEKANNT)
pruefe("neues Feld → wird benannt", neu, {"Date of admissibility"})
pruefe("neues Feld → wird gemeldet", n, 1)

# Ein bewusst VERWORFENES Feld steht in der Liste und darf nicht mehr melden —
# sonst blinkt der Hinweis täglich für etwas, das längst entschieden ist.
neu, n = feld_lauf(["Topics", "Country"], BEKANNT)
pruefe("verworfenes Feld steht in der Liste → still", n, 0)

# Leere Ernte ist kein Ausfall, sondern der Normalfall bei Seiten ohne Tabelle.
neu, n = feld_lauf([], BEKANNT)
pruefe("nichts geerntet → still", n, 0)

# Leerraum und leere Einträge dürfen die Menge nicht aufblähen.
neu, n = feld_lauf(["  Topics  ", "", "   "], BEKANNT)
pruefe("Leerraum wird abgeschnitten, Leeres verworfen", n, 0)

# ⚠️ Der Nachhall-Fall, s. o.
core._TLS.platform = "selbsttest"
core.felder_zuruecksetzen()
core.BEFUNDE.pop("selbsttest", None)
core.felder_gesehen(["Neues Feld"])
core.felder_melden(BEKANNT)
zweiter = core.felder_melden(BEKANNT)
pruefe("zweiter Lauf ohne neue Ernte → still (Menge wurde geleert)",
       zweiter, set())

# ⚠️ Die HÄUFIGKEIT ist die Entscheidungshilfe im Bericht: an innn.it gemessen
# standen über acht Seiten 31 Schlüssel, aber nur 22 auf allen — darunter
# `gclid` und `mtm_campaign`, also Tracking-Parameter statt Inhalte. Ohne die
# Zahl im Text ist ein Ausreißer von einem echten neuen Feld nicht zu
# unterscheiden. Deshalb zählt jede geerntete Seite mit, auch eine LEERE.
core._TLS.platform = "selbsttest"
core.felder_zuruecksetzen()
core.BEFUNDE.pop("selbsttest", None)
for i in range(5):
    core.felder_gesehen(["Immer"] + (["Selten"] if i < 2 else []))
core.felder_melden({"Immer"})
text = (core.BEFUNDE.get("selbsttest") or [{}])[0].get("text", "")
pruefe("Bericht nennt die Häufigkeit (2 von 5 Seiten)", "Selten (2/5)" in text, True)

core._TLS.platform = "selbsttest"
core.felder_zuruecksetzen()
core.BEFUNDE.pop("selbsttest", None)
core.felder_gesehen(["A"])
core.felder_gesehen([])            # leere Ernte MUSS als Seite zählen
core.felder_melden(set())
text = (core.BEFUNDE.get("selbsttest") or [{}])[0].get("text", "")
pruefe("leere Ernte zählt als geprüfte Seite (1/2, nicht 1/1)",
       "A (1/2)" in text, True)


# ---------------------------------------------------------------------------
# 8. Register verworfener Kandidaten (Change.org) und seine Notbremse
# ---------------------------------------------------------------------------
# Der Einsatz ist hier ein anderer als bei entferne_skip: das Register LÖSCHT
# nichts. Bricht es, bleibt der Bestand unversehrt und es kommen nur nie wieder
# neue Petitionen dazu — ein Ausfall, den niemand sieht. Deshalb wird jeder
# Zweig einzeln nachgewiesen, samt Gegenprobe dicht an der Schwelle.
print("\nRegister verworfener Kandidaten (merke_verworfene)")


def register_lauf(bekannt, neu, belegt, max_gesamt=core.VERWORFEN_MAX):
    core._TLS.platform = "selbsttest"
    core.BEFUNDE.pop("selbsttest", None)
    ergebnis = core.merke_verworfene(bekannt, neu, belegt, "Testplattform",
                                     "nicht DE", "not DE",
                                     max_gesamt=max_gesamt)
    warnungen = [b for b in core.BEFUNDE.get("selbsttest", [])
                 if b.get("stufe") == "warnung"]
    return ergebnis, bool(warnungen)


erg, warn = register_lauf({"a": ""}, {"b": "tr/TR", "c": "de/AT"}, belegt=200)
pruefe("normaler Lauf erweitert das Register", sorted(erg), ["a", "b", "c"])
pruefe("normaler Lauf warnt nicht", warn, False)
# ⚠️ Das ist die ERHEBUNG: der Befund muss den Lauf überleben, sonst ist das
# Register nur eine Sperrliste und die Frage „was steckt da drin?" bleibt offen.
pruefe("der Befund wandert mit ins Register", erg.get("c"), "de/AT")

# Der Ernstfall: die Sprachprüfung ist gebrochen, alles gilt als „nicht DE".
erg, warn = register_lauf({"a": ""}, {"b": "", "c": ""}, belegt=0)
pruefe("Bremse greift ohne Positivkontrolle", sorted(erg), ["a"])
pruefe("Bremse meldet sich", warn, True)

# Gegenprobe DICHT AN DER SCHWELLE — ohne sie bewiese der Fall oben nur, dass
# die Funktion manchmal nichts tut.
erg, _ = register_lauf({"a": ""}, {"b": ""},
                       belegt=core.VERWORFEN_BELEG_MIN - 1)
pruefe("Bremse greift eins unter der Schwelle", sorted(erg), ["a"])
erg, warn = register_lauf({"a": ""}, {"b": ""},
                          belegt=core.VERWORFEN_BELEG_MIN)
pruefe("Bremse lässt AUF der Schwelle durch", sorted(erg), ["a", "b"])
pruefe("… und warnt dabei nicht", warn, False)

# Nichts zu vermerken ist kein Ausfall: hier darf die Bremse nicht schreien,
# sonst stünde bei jedem ereignislosen Lauf eine Warnung im Dashboard.
erg, warn = register_lauf({"a": ""}, {}, belegt=0)
pruefe("leere Verwerfungsliste warnt nicht", warn, False)
pruefe("leere Verwerfungsliste lässt das Register unberührt", sorted(erg),
       ["a"])

erg, _ = register_lauf({"a": "", "b": "x"}, {"b": "NEU", "c": ""}, belegt=200)
pruefe("keine Dubletten im Register", sorted(erg), ["a", "b", "c"])
pruefe("ein vorhandener Befund wird NICHT überschrieben", erg.get("b"), "x")

# Deckel: was herausfällt, wird wieder abgerufen — es darf nur nicht STILL
# herausfallen, und es müssen die ÄLTESTEN sein.
erg, _ = register_lauf({"a": "", "b": "", "c": ""}, {"d": ""}, belegt=200,
                       max_gesamt=2)
pruefe("Deckel wirft die ältesten heraus", sorted(erg), ["c", "d"])

# ⚠️ Rückfall auf die frühere reine LISTE (Bestände aus `2b49f13`). Ohne ihn
# verlöre ein solcher Bestand sein ganzes Register, lautlos.
erg, _ = register_lauf(["a", "b"], {"c": "de/AT"}, belegt=200)
pruefe("altes Listen-Register wird übernommen", sorted(erg),
       ["a", "b", "c"])
pruefe("… und ist danach eine Tabelle", erg.get("c"), "de/AT")

# sprachbefund(): die Erhebung selbst
pruefe("sprachbefund liest Sprache UND Land",
       changeorg.sprachbefund('"originalLocale":{"localeCode":"de-AT"}'
                              '"country":{"countryCode":"AT"}'), "de/AT")
pruefe("sprachbefund ohne Felder bleibt leer",
       changeorg.sprachbefund("nichts davon"), "")

# ⚠️⚠️ Sprachkürzel MIT ZIFFER (4.10.2026). `es-419` ist Lateinamerika-Spanisch
# — eine UN-M49-Regionsnummer statt eines Länderkürzels. Daran scheiterte die
# alte Zeichenklasse `[A-Za-z\-]+` still: kein Treffer heißt für
# falsche_sprache() „nicht belegt", und der Aufrufer bekommt „unklar" statt
# „skip". 141 der 142 offenen Change.org-Kandidaten hingen genau deshalb
# dauerhaft im Vorrat und wurden in jedem Durchgang neu abgerufen.
_ES419 = ('"originalLocale":{"localeCode":"es-419"}'
          '"country":{"countryCode":"MX"}"ask":"Un título"')
# ⚠️ Erwartet wird „es/MX", nicht „es-419/MX": sprachbefund kürzt bewusst auf
# das Primärkürzel (Zeile 400, `split("-")[0]`) — das Register soll die
# SPRACHE führen, nicht die Region. Der Fall prüft also, dass das Kürzel
# überhaupt ankommt; vor der Änderung stand hier „/MX" ohne Sprache.
pruefe("sprachbefund: Kürzel mit Ziffer (es-419) wird gelesen",
       changeorg.sprachbefund(_ES419), "es/MX")
pruefe("es-419 ist BELEGT eine andere Sprache – also skip, nicht unklar",
       changeorg.falsche_sprache(_ES419, "de"), True)
# Gegenprobe 1: der Test darf nicht einfach für jede Seite True sagen.
pruefe("Gegenprobe – de-DE bleibt die richtige Sprache",
       changeorg.falsche_sprache('"originalLocale":{"localeCode":"de-DE"}',
                                 "de"), False)
# Gegenprobe 2: ein FEHLENDES Feld muss weiterhin „keine Aussage" ergeben,
# sonst würde ein Seitenumbau wieder Bestände löschen statt zu melden.
pruefe("Gegenprobe – ohne Sprachfeld bleibt es unbelegt",
       changeorg.falsche_sprache("nichts davon", "de"), False)
# Und die Aufnahmeentscheidung selbst: eine es-419-Seite darf NICHT in den
# deutschen Bestand, aber im englischen Zweig auch nicht als Englisch gelten.
pruefe("es-419 wird vom deutschen Zweig nicht übernommen",
       changeorg.parse_detail(_ES419, "https://x.test/p/a", "de"), None)
pruefe("es-419 wird auch vom englischen Zweig nicht übernommen",
       changeorg.parse_detail(_ES419, "https://x.test/p/a", "en"), None)

# Das Land am Datensatz — bei beiden Plattformen. Heute ist es überall dasselbe
# (die Auswahl lässt ja nur Deutschland durch); erst wenn das Feld verschwindet,
# wird die spätere Erweiterung wieder teuer.
#
# ⚠️ 4.9.2026 UMGEKEHRT. Hier stand bis eben das Gegenteil: „… liefert es aber
# NICHT an die App aus", mit der Begründung „die App soll unverändert nur
# deutsche Petitionen zeigen". Das war der Stand vom 30.8. (mitschreiben, nicht
# anzeigen). Seit der Länderauswahl im Assistenten ist die Auslieferung der
# ganze Zweck — ohne den Eintrag in SLIM_FIELDS erreicht rec["country"] die App
# nie, und der Selektor hätte nichts zu filtern.
# ⚠️ Seit 4.9.2026 braucht der Kunstfall ein SPRACHfeld: über die Aufnahme
# entscheidet die Sprache, das Land steht nur noch daneben.
_rec = changeorg.parse_detail(
    '"originalLocale":{"localeCode":"de-AT"}"country":{"countryCode":"AT"}'
    '"ask":"Ein Titel"', "https://x.test/p/a")
pruefe("Change.org schreibt das Land mit", (_rec or {}).get("country"), "AT")
import publish as _publish                                       # noqa: E402
pruefe("… und liefert es jetzt auch an die App aus",
       "country" in _publish.SLIM_FIELDS, True)
# ---------------------------------------------------------------------------
# Change.org: Aufnahme nach SPRACHE statt nach Land (4.9.2026)
#
# Bis dahin prüfte der deutsche Zweig `country == DE`, der englische die
# Sprache. Am 30.8. gemessen: 11 von 60 Kandidaten waren deutschSPRACHIG aus
# AT/CL/IT/UA/IN und fielen durch — das Elffache der EINEN angenommenen
# DE-Petition. Jetzt entscheidet die Sprache über die AUFNAHME, das Land steht
# als rec["country"] daneben und entscheidet über die ANZEIGE.
for _html, _soll, _was in [
    ('"originalLocale":{"localeCode":"de-DE"}"country":{"countryCode":"DE"}"ask":"T"',
     True, "Change.org: deutsch aus Deutschland (wie bisher)"),
    ('"originalLocale":{"localeCode":"de-AT"}"country":{"countryCode":"AT"}"ask":"T"',
     True, "… deutsch aus Österreich — NEU aufgenommen"),
    ('"originalLocale":{"localeCode":"de-CH"}"country":{"countryCode":"CH"}"ask":"T"',
     True, "… deutsch aus der Schweiz — NEU aufgenommen"),
    # ⚠️⚠️ Der wichtigste Fall: der ALTE Landfilter hätte diese Petition
    # ANGENOMMEN, weil sie in Deutschland eingereicht wurde. Ein deutscher
    # Leser versteht sie trotzdem nicht.
    ('"originalLocale":{"localeCode":"tr-TR"}"country":{"countryCode":"DE"}"ask":"T"',
     False, "… türkisch aus Deutschland bleibt draußen"),
    ('"originalLocale":{"localeCode":"en-US"}"country":{"countryCode":"US"}"ask":"T"',
     False, "… englisch nicht in den deutschen Zweig"),
    # Fehlt das Sprachfeld, wird NICHT aufgenommen und NICHT verworfen — der
    # Satz bleibt „unklar" im Vorrat. Sonst löschte ein Umbenennen des Feldes
    # bei Change.org lautlos den ganzen Bestand.
    ('"country":{"countryCode":"DE"}"ask":"T"',
     False, "… ohne Sprachfeld keine Aufnahme"),
]:
    pruefe(_was,
           changeorg.parse_detail(_html, "https://www.change.org/p/x") is not None,
           _soll)
# Und die Kehrseite: ohne Sprachfeld darf auch nichts als „falsche Sprache"
# VERWORFEN werden, sonst wandert der ganze Bestand ins Register.
pruefe("… und wird auch nicht als falsche Sprache verworfen",
       changeorg.falsche_sprache('"country":{"countryCode":"DE"}', "de"), False)

pruefe("europarl kennt die Feldbeschriftung in beiden Sprachen",
       [europarl.SPRACHE[s]["land"] for s in ("de", "en")],
       ["Land", "Country"])

# ---- Landachse: Vereinheitlichung und Dreizustand (4.9.2026) ----------------
# ⚠️ Der Kern der Sache: europarl liefert den WORTLAUT der Seite, Change.org das
# ISO-Kürzel. Ohne Vereinheitlichung stünden „Deutschland" und „DE" als zwei
# Länder nebeneinander im Manifest.
pruefe("land_code: Wortlaut deutsch → Kürzel", core.land_code("Deutschland"), "DE")
pruefe("land_code: Wortlaut englisch → dasselbe Kürzel",
       core.land_code("Germany"), "DE")
pruefe("land_code: Kürzel bleibt Kürzel", core.land_code("de"), "DE")
pruefe("land_code: Unfug wird nicht zu einem Land", core.land_code("Absurdistan"),
       None)
# ⚠️ Und er wird auch nicht STILL verworfen — sonst fiele beim Lockern des
# Länderfilters der halbe Kontinent lautlos heraus.
pruefe("… sondern gemeldet", "Absurdistan" in core.land_unbekannt(), True)
pruefe("land_code verträgt Nichtstrings", core.land_code(None), None)

# Der Dreizustand über ALLE Einträge.
# ⚠️ 4.9.2026 von 3/8/6 auf 3/9/5 geändert, und das ist eine KORREKTUR, keine
# Anpassung an neuen Code: `foodwatch_en` stand auf "mehrere" mit leerer
# Länderliste und landete dadurch unter „Noch nicht zugeordnet". Das behauptete
# eine Wissenslücke, die es nicht gibt — `/en/` ist der internationale
# englischsprachige Baum, kein Land; foodwatch hat keine britische Organisation.
# Der deutsche foodwatch-Eintrag bleibt "mehrere" und führt seit heute DE + AT.
import monitor as _monitor                                       # noqa: E402
# ⚠️ 4.9.2026 von einer blossen ZÄHLUNG (3/9/5) auf eine Tabelle je Eintrag
# umgestellt. Die Zählung brach bei jeder neuen Plattform, ohne zu sagen
# welche — und sie hätte eine falsch eingestufte Plattform durchgelassen,
# solange nur die Summen stimmten. Jetzt zwingt jeder neue Eintrag zu einer
# ausdrücklichen Entscheidung, und genau das ist der Zweck.
_SOLL_SCOPE = {
    # einländrig von Natur aus
    "bundestag": "fest", "weact": "fest", "innnit": "fest",
    # Quelle kennt Länder, wir werten sie aus
    "openpetition": "mehrere", "foodwatch": "mehrere",
    "changeorg": "mehrere", "changeorg_en": "mehrere", "europarl": "mehrere",
    # Quelle kennt die Größe Land nicht
    "avaaz": "keine", "avaaz_en": "keine",
    "eko": "keine", "eko_en": "keine",
    "threefifty": "keine", "threefifty_en": "keine",
    "foodwatch_en": "keine",          # /en/ ist international, kein Land
    # ⚠️ … die Landesorganisationen dagegen SIND je ein Land:
    "foodwatch_fr": "fest", "foodwatch_nl": "fest",
    "wemove": "keine",
}
# ⚠️ Die drei Sprachfamilien kommen aus Fabriken — dort fällt die Entscheidung
# EINMAL je Familie, nicht je Eintrag. Sie hier einzeln abzutippen hieße, eine
# Fabrik von Hand nachzurechnen; stattdessen wird die Regel geprüft.
# Was NICHT aus einer Fabrik kommt, steht oben und muss dort einzeln stehen.
import wemove_scraper as _wm                                     # noqa: E402
import avaaz_scraper as _av                                      # noqa: E402
for _l in _wm.FREMDZWEIGE:
    _SOLL_SCOPE[f"wemove_{_l}"] = "keine"      # WeMove kennt kein Land
for _l in _av.AVAAZ_SPRACHEN:
    _SOLL_SCOPE[f"avaaz_{_l}"] = "keine"       # Avaaz ebenso
# ⚠️⚠️ Und die Gegenprobe zur RTL-Entscheidung: Arabisch und Hebräisch dürfen
# NICHT dabei sein, solange die App keine RTL-Unterstützung hat. Ohne diese
# Zeile käme eine spätere Ergänzung von AVAAZ_SPRACHEN lautlos durch.
pruefe("Avaaz: kein RTL, solange die App keins kann",
       sorted(set(_av.AVAAZ_SPRACHEN) & {"ar", "he"}), [])
_ist_scope = {p.key: p.country_scope for p in _monitor.PLATFORMS}
pruefe("Landachse: jeder Eintrag hat die erwartete Art", _ist_scope, _SOLL_SCOPE)
# ⚠️ Ein „fest" ohne Land wäre ein stiller Fehler: die Plattform fiele aus jeder
# Länderauswahl heraus, ohne je als landneutral zu gelten.
pruefe("Landachse: fest ⇔ country gesetzt",
       [p.key for p in _monitor.PLATFORMS
        if (p.country_scope == "fest") != bool(p.country)], [])

print("\nAvaaz check_sprache: Übersichts-Rückgriff (6.10.2026)")
# ⚠️ Anlass: avaaz.org/sw/ leitet seit Herbst 2026 auf secure.avaaz.org um —
# die Startseite trägt dann 0 sw-Links, obwohl die Übersicht weiter 5
# Petitionen führt (Bilanz 5/5). Der alte Check maß NUR die Startseite und
# meldete den gesunden Zweig als FAIL. Die vier Fälle hier unterscheiden:
# gesund über Startseite / gesund nur über Übersicht (sw) / echt leer (ms) /
# nur Navigations- und Spenden-Links (dürfen keinen PASS stiften).


class _SprachAntwort:
    def __init__(self, text):
        self.text, self.ok, self.status_code = text, True, 200


class _SprachCheckFetcher:
    """Erste Antwort = Startseite, zweite = Übersicht; zählt die Abrufe."""

    def __init__(self, home_text, liste_text=""):
        self._antworten = [home_text, liste_text]
        self.abrufe = 0

    def get(self, url):
        text = self._antworten[min(self.abrufe, 1)]
        self.abrufe += 1
        return _SprachAntwort(text)


_sw_pet = "/community_petitions/sw/kenia_marufuku_ya_gmo"
_nur_nav = ("/community_petitions/sw/about "
            "/community_petitions/sw/my_account /campaign/sw/donate")
_f = _SprachCheckFetcher(f"irgendwas {_sw_pet}")
pruefe("Startseite mit Petition → PASS ohne zweiten Abruf",
       (_av.check_sprache(_f, "sw")[0], _f.abrufe), (True, 1))
pruefe("Startseite leer, Übersicht trägt → PASS (der sw-Fall)",
       _av.check_sprache(_SprachCheckFetcher("", f"nav {_sw_pet}"), "sw")[0],
       True)
pruefe("Startseite UND Übersicht leer → FAIL (der ms-Fall)",
       _av.check_sprache(_SprachCheckFetcher("", _nur_nav), "sw")[0], False)
# Gegenprobe für den Filter: ein Check, der Navigations-Slugs mitzählte,
# gäbe hier PASS schon auf der Startseite.
pruefe("nur about/my_account/donate stiften keinen PASS",
       _av.check_sprache(_SprachCheckFetcher(_nur_nav, _nur_nav), "sw")[0],
       False)

print("\nUnlesbare Seiten (melde_unklare)")


def unklar_lauf(unklar, gelesen):
    core._TLS.platform = "selbsttest"
    core.BEFUNDE.pop("selbsttest", None)
    core.melde_unklare(unklar, gelesen, "Testplattform")
    return bool([b for b in core.BEFUNDE.get("selbsttest", [])
                 if b.get("stufe") == "warnung"])


pruefe("Seitenumbau wird gemeldet", unklar_lauf(90, 100), True)
pruefe("wenige Einzelfälle bleiben still", unklar_lauf(9, 10), False)
pruefe("viele absolut, aber kleiner Anteil bleibt still",
       unklar_lauf(20, 200), False)

print("\nTrennung skip/unklar (scrape_petition)")
# ⚠️ Der Kern der Sache: NUR eine belegte Fremdsprache darf einen Kandidaten
# dauerhaft aus dem Vorrat nehmen. Jede andere Art von „kein Datensatz" muss
# folgenlos bleiben, sonst schreibt ein Parser-Fehler den Vorrat unwiderruflich
# leer.
class FakeAntwort:
    def __init__(self, text, status_code=200):
        self.text, self.status_code = text, status_code
        self.ok = 200 <= status_code < 300


class FakeFetcher:
    def __init__(self, text, status_code=200):
        self._a = FakeAntwort(text, status_code)

    def get(self, url):
        return self._a


core._TLS.platform = "selbsttest"
LAND = '"country":{"countryCode":"%s"}'
# ⚠️ 4.9.2026: Über die Aufnahme entscheidet seither die SPRACHE, nicht das
# Land. Die Kunstfälle brauchen deshalb ein Sprachfeld — vorher trugen sie nur
# ein Länderfeld, und genau daran sind sie beim Umbau gefallen. Das Länderfeld
# bleibt daneben stehen: es entscheidet jetzt über die Anzeige, nicht über die
# Aufnahme, und die Fälle prüfen beides zusammen.
SPRACHE = '"originalLocale":{"localeCode":"%s"}'
TITEL = '"ask":"Ein Titel"'
faelle = [
    ("vollständige DE-Seite → online",
     f'{SPRACHE % "de-DE"}{LAND % "DE"}{TITEL}', "online"),
    # NEU aufgenommen statt verworfen — deutschsprachig, nur nicht aus DE.
    ("deutschsprachig aus Österreich → online",
     f'{SPRACHE % "de-AT"}{LAND % "AT"}{TITEL}', "online"),
    # ⚠️⚠️ Hier stand „belegt anderes LAND → skip" mit tr-Land-Feld. Der Fall
    # kehrt sich um: ein anderes Land ist kein Grund mehr, eine andere SPRACHE
    # schon. Der alte Filter hätte diese türkische Petition aus Deutschland
    # sogar angenommen.
    ("belegt andere Sprache → skip",
     f'{SPRACHE % "tr-TR"}{LAND % "DE"}{TITEL}', "skip"),
    ("deutsch, aber kein Titel → unklar (NICHT skip)",
     f'{SPRACHE % "de-DE"}{LAND % "DE"}', "unklar"),
    ("Sprachfeld fehlt ganz → unklar (NICHT skip)", f'{LAND % "DE"}{TITEL}',
     "unklar"),
]
for name, html, soll in faelle:
    status, _ = changeorg.scrape_petition(FakeFetcher(html), "x")
    pruefe(name, status, soll)

pruefe("404 bleibt offline",
       changeorg.scrape_petition(FakeFetcher("", 404), "x")[0], "offline")
pruefe("500 bleibt error",
       changeorg.scrape_petition(FakeFetcher("", 500), "x")[0], "error")

print("\nDas Fenster wandert (offene_kandidaten)")
entdeckt = ["a", "b", "c", "d", "e"]
pruefe("Bestand und Register fallen heraus",
       changeorg.offene_kandidaten(entdeckt, {"a": {}}, ["b", "c"]), ["d", "e"])
pruefe("ohne Register bleibt alles Ungespeicherte stehen",
       changeorg.offene_kandidaten(entdeckt, {"a": {}}, []),
       ["b", "c", "d", "e"])
# Die eigentliche Aussage: mit Register kommt der Lauf an ANDERE Kandidaten als
# ohne. Genau das stand vorher still.
pruefe("mit Register kommen andere Kandidaten dran",
       changeorg.offene_kandidaten(entdeckt, {}, [])[:2]
       != changeorg.offene_kandidaten(entdeckt, {}, ["a", "b"])[:2], True)

print("\nDas Register übersteht eine Speicherung")
# ⚠️ Die Falle, die den ganzen Mechanismus lautlos aushebeln würde: save_store
# baut das _meta bei JEDEM Schreiben neu auf. Wer das Register nicht bei jeder
# Speicherung durchreicht, setzt den Vorrat nach einem Lauf auf null zurück —
# ohne dass irgendetwas kaputtginge.
core._TLS.platform = "selbsttest"
core._TLS.lauf_meta = None
with tempfile.TemporaryDirectory() as ordner:
    pfad = Path(ordner) / "test_petitions.json"
    inhalt = {"a": {"slug": "a", "title": "T", "status": "online"}}
    core.save_store(inhalt, pfad, extra_meta={"verworfen": ["x", "y"]},
                    quiet=True)
    pruefe("mit extra_meta überlebt es", core.load_meta(pfad).get("verworfen"),
           ["x", "y"])
    core.save_store(inhalt, pfad, quiet=True)
    pruefe("ohne extra_meta ist es WEG (deshalb die Zeile in run())",
           core.load_meta(pfad).get("verworfen"), None)


# ---------------------------------------------------------------------------
# 9. Drei echte run()-Durchläufe mit erfundener Quelle
# ---------------------------------------------------------------------------
# ⚠️⚠️ Warum es diesen Abschnitt zusätzlich zu den Einzelfällen braucht: Die
# Einzelfälle prüfen Bausteine. Ob das Register den WEG durch einen ganzen Lauf
# übersteht, prüfen sie nicht — und genau dort liegt die stille Falle. Nimmt
# jemand die frühe Zeile `lauf_meta["verworfen"] = verworfen` heraus, bestehen
# alle Einzelfälle weiter; erst ein Lauf, der MITTENDRIN abbricht (die CI-Frist
# schickt SIGINT, so geschehen am 30.8.2026), verliert dann das Register. Ohne
# Fehlermeldung, ohne Datenverlust — es kämen nur nie wieder neue Petitionen
# dazu. Am Original nachgewiesen: ohne diesen Abschnitt bleibt das Entfernen
# der Zeile von allen anderen Fällen unbemerkt.
print("\nDrei run()-Durchläufe an einer erfundenen Quelle")

LAND, TITEL = '"country":{"countryCode":"%s"}', '"ask":"Titel %s"'
LOCALE = '"originalLocale":{"localeCode":"%s"}'


def _seite(slug: str) -> str:
    """Kunstseite; das Sprachkürzel steckt in den ersten zwei Zeichen des Slugs."""
    k = slug[:2]
    return (LOCALE % f"{k}-{k.upper()}") + (LAND % k.upper()) + (TITEL % slug)


SEITEN = {s: _seite(s)
          for s in ("de1", "de2", "tr1", "tr2", "hu1", "tr3", "tr4", "hu2")}
# 12 bekannte deutsche Sätze: sie liefern die Positivkontrolle des Registers
# (core.VERWORFEN_BELEG_MIN = 10), ohne die es nicht wachsen darf.
SEITEN.update({f"alt{i}": (LOCALE % "de-DE") + (LAND % "DE")
                          + (TITEL % f"alt{i}") for i in range(12)})
ERSTE = ["de1", "de2", "tr1", "tr2", "hu1"]
SPAETER = ERSTE + ["tr3", "tr4", "hu2"]
abgerufen: list[str] = []
grenze = [10 ** 9]


class _Antwort:
    def __init__(self, text):
        self.text, self.status_code, self.ok = text, 200, True


class _Fetcher:
    def __init__(self, *a, **k):
        pass

    def get(self, url):
        abgerufen.append(url.rsplit("/", 1)[-1])
        if len(abgerufen) > grenze[0]:
            raise KeyboardInterrupt("CI-Frist erreicht")
        return _Antwort(SEITEN.get(abgerufen[-1], ""))


_echte = (core.Fetcher, changeorg.discover_slugs, changeorg.heile_abgeschnittene,
          changeorg.DATA_FILE, dashboard.write_list_html)
runde = [0]
core.Fetcher = _Fetcher
dashboard.write_list_html = lambda *a, **k: None
changeorg.heile_abgeschnittene = lambda store, discovered, save: []


def _entdecke(fetcher):
    runde[0] += 1
    return {s: {} for s in (ERSTE if runde[0] == 1 else SPAETER)}


changeorg.discover_slugs = _entdecke
# ⚠️ 99 Stunden: skip_recent hält damit JEDEN bekannten Satz zurück – die Lage
# beim zweiten Lauf eines Tages. Genau dort darf die Notbremse nicht grundlos
# anschlagen, dafür ist die Mindeststichprobe in run() da.
_args = SimpleNamespace(delay=0, limit=0, no_recheck=False,
                        min_interval_hours=99)
try:
    with tempfile.TemporaryDirectory() as ordner:
        changeorg.DATA_FILE = Path(ordner) / "changeorg_petitions.json"
        # Sonst liest der Lauf Kandidaten aus dem echten Archiv im Repo.
        _archiv_echt, core.ARCHIV_DIR = core.ARCHIV_DIR, Path(ordner) / "archiv"
        # ⚠️ Zwei Fremdfelder im _meta mitgeben (5.10.2026): BEIDE müssen nach
        # dem Lauf weg sein. `nur_zum_test` belegt, dass save_store das _meta
        # überhaupt neu aufbaut (sonst prüften die Register-Fälle oben nichts);
        # `sweep_offset` ist die Altlast des abgeschafften Versatzes, die kein
        # Lauf mehr mitschleppen darf.
        core.save_store({s: {"slug": s, "title": f"Titel {s}",
                             "status": "online"}
                         for s in SEITEN if s.startswith("alt")},
                        changeorg.DATA_FILE, quiet=True,
                        extra_meta={"sweep_offset": 4711,
                                    "nur_zum_test": "wegwerfen"})
        changeorg.run(_args)
        meta1 = core.load_meta(changeorg.DATA_FILE)

        abgerufen.clear()
        changeorg.run(_args)
        kand2 = sorted({s for s in abgerufen if s in SPAETER})
        meta2 = core.load_meta(changeorg.DATA_FILE)

        runde[0] = 0                    # Lauf 3 entdeckt wieder von vorn
        abgerufen.clear()
        grenze[0] = 4                   # Abbruch nach vier Abrufen
        try:
            changeorg.run(_args)
        except KeyboardInterrupt:
            pass
        grenze[0] = 10 ** 9
        meta3 = core.load_meta(changeorg.DATA_FILE)
finally:
    core.ARCHIV_DIR = _archiv_echt
    (core.Fetcher, changeorg.discover_slugs, changeorg.heile_abgeschnittene,
     changeorg.DATA_FILE, dashboard.write_list_html) = _echte

soll1 = ["hu1", "tr1", "tr2"]
soll2 = sorted(soll1 + ["hu2", "tr3", "tr4"])
pruefe("Lauf 1 merkt sich die drei fremdsprachigen",
       sorted(meta1.get("verworfen") or []), soll1)
pruefe("Lauf 2 rührt die verworfenen nicht mehr an",
       sorted(s for s in kand2 if s in soll1), [])
pruefe("Lauf 2 arbeitet genau die NEUEN Kandidaten ab", kand2,
       ["hu2", "tr3", "tr4"])
pruefe("Lauf 2 warnt nicht, obwohl skip_recent alles sperrt",
       [b["thema"] for b in (meta2.get("befunde") or [])
        if b.get("stufe") == "warnung"], [])
pruefe("Register wächst über die Läufe",
       sorted(meta2.get("verworfen") or []), soll2)
# ⚠️ Ohne diesen Fall bliebe unbemerkt, wenn die ERHEBUNG still leer liefe: das
# Register spränge weiter richtig an, nur wüsste hinterher niemand, WAS in den
# verworfenen Kandidaten steckte. Am Mutationstest aufgefallen, nicht erdacht.
pruefe("Register hält den Befund je Kandidat fest",
       [(meta2.get("verworfen") or {}).get(s) for s in ("tr1", "hu2")],
       ["tr/TR", "hu/HU"])
pruefe("Register übersteht einen ABGEBROCHENEN Lauf",
       sorted(meta3.get("verworfen") or []), soll2)
# ---- Der abgeschaffte Sweep-Versatz bleibt abgeschafft (5.10.2026) --------
# ⚠️⚠️ Dieser Fall ist eine SPERRE gegen meinen eigenen Reparaturversuch von
# heute: ich hatte `sweep_offset` hier durchgereicht, weil er „beim Speichern
# verlorengeht". Das war falsch — der Versatz trug den Fortschritt ein zweites
# Mal neben `bekannt` und übersprang dauerhaft den Anfang der Kandidatenliste
# (am laufenden Betrieb gemessen: 1.500 Kandidaten). Wer die Durchreiche wieder
# einbaut, lässt diesen Fall fallen.
pruefe("Versatz wird NICHT mitgeschleppt (Lauf 1, 2 und abgebrochen)",
       [("sweep_offset" in m) for m in (meta1, meta2, meta3)],
       [False, False, False])
# ⚠️⚠️ DIE Gegenprobe: ohne sie wäre der Fall oben auch grün, wenn save_store
# das _meta gar nicht neu aufbaute — dann prüfte er nichts, und auch die
# Register-Fälle davor wären bedeutungslos.
pruefe("Gegenprobe: save_store baut das _meta wirklich neu auf",
       [m.get("nur_zum_test") for m in (meta1, meta2, meta3)],
       [None, None, None])


# ---------------------------------------------------------------------------
# 10. hole_live_daten — die Sprachpakete und die Prüfung, die sie sehen muss
# ---------------------------------------------------------------------------
# Warum es diesen Abschnitt gibt (17.9.2026): `dateiliste()` baute die
# Downloadliste allein aus dem Manifest-Feld `tv` und ließ damit die
# fremdsprachigen Pakete `<key>.<lg>.t<n>.json` (Feld `tvl`) weg — 15 Dateien,
# 3,0 MB, 1.922 Datensätze fehlten in JEDER gebauten APK, während auf Pages
# alles bereitlag. Aufgefallen ist es monatelang nicht, weil `pruefe()` die
# tc-Verweise gegen `tv` hielt: gegen dieselbe Quelle, aus der `dateiliste()`
# ihre Auswahl bildet. Das Prüfwerkzeug maß seine eigene Auswahl und meldete
# „alle Listen und Volltext-Verweise stimmig".
#
# Deshalb prüfen die Fälle unten BEIDE Hälften: dass die Sprachpakete in der
# Downloadliste stehen, und dass ihr Fehlen auffällt. Gegen das Netz läuft
# nichts — `dateiliste()` und `pruefe()` sind reine Rechnung auf einem
# Kunstbestand im Temp-Ordner.
KUNST_MANIFEST = {
    "generated_at": "2026-09-17T00:00:00+00:00", "format": 2,
    "platforms": [{"key": "kunst", "count": 2,
                   "tv": {"0": "aaaaaaaa"},
                   "tvl": {"en": {"0": "bbbbbbbb"}}}],
}
KUNST_SAETZE = [{"url": "https://x.test/a", "tc": 0, "i18n": {"en": {"tc": 0}}},
                {"url": "https://x.test/b", "tc": 0, "i18n": {"en": {"tc": 0}}}]


def kunst_bestand(ordner: Path) -> None:
    """Heiler Mini-Datenstand: Liste, deutsches Paket, englisches Paket."""
    (ordner / "kunst.json").write_text(json.dumps(KUNST_SAETZE))
    texte = json.dumps({r["url"]: f"<p>{r['url']}</p>" for r in KUNST_SAETZE})
    (ordner / "kunst.t0.json").write_text(texte)
    (ordner / "kunst.en.t0.json").write_text(texte)


def _ohne_ausgabe(arbeit):
    """hld.log stilllegen und einsammeln – sonst redet die Prüfung dazwischen."""
    gesagt: list[str] = []
    echtes = hld.log
    hld.log = gesagt.append
    try:
        arbeit()
    finally:
        hld.log = echtes
    return gesagt


def hld_grund(beschaedigen=None) -> str:
    """Ein Wort für das, WORAN die Prüfung sich stört. "gruen" = keine Klage.

    Nicht bloß grün/rot: eine Prüfung, die aus dem FALSCHEN Grund rot wird,
    ist von einer richtigen nicht zu unterscheiden. Ein leeres Paket muss über
    die Stichprobe auffallen, nicht über die Existenzprüfung.
    """
    def lauf():
        with tempfile.TemporaryDirectory() as tmp:
            ordner = Path(tmp)
            kunst_bestand(ordner)
            if beschaedigen:
                beschaedigen(ordner)
            try:
                hld.pruefe(KUNST_MANIFEST, ordner)
            except SystemExit:
                pass
    text = " ".join(z for z in _ohne_ausgabe(lauf) if "PROBLEM" in z)
    if not text:
        return "gruen"
    for kennwort, klasse in (("unsichere Paketnamen", "unsicher"),
                             ("nicht geladen", "fehlt"),
                             ("keinem Manifest-Feld", "ungenannt"),
                             ("Volltext von", "leer")):
        if kennwort in text:
            return klasse
    return f"unerwartet: {text[:60]}"


def _verweis_auf_paket_1(ordner: Path) -> None:
    """Satz zeigt auf t1; die Datei gibt es, das Manifest nennt sie nicht."""
    saetze = json.loads((ordner / "kunst.json").read_text())
    saetze[0]["tc"] = 1
    (ordner / "kunst.json").write_text(json.dumps(saetze))
    (ordner / "kunst.t1.json").write_text(
        json.dumps({saetze[0]["url"]: "<p>x</p>"}))


def _boeses_sprachkuerzel(ordner: Path) -> None:
    """Das Kürzel kommt aus fremden Daten und landet in einem Dateinamen."""
    saetze = json.loads((ordner / "kunst.json").read_text())
    saetze[0]["i18n"] = {"../../heimlich": {"tc": 0}}
    (ordner / "kunst.json").write_text(json.dumps(saetze))


pruefe("hld: dateiliste nimmt die Sprachpakete mit",
       sorted(hld.dateiliste(KUNST_MANIFEST)),
       ["kunst.en.t0.json", "kunst.json", "kunst.t0.json"])
# Gegenprobe: ohne `tvl` darf NICHTS dazukommen – sonst bewiese der Fall
# darüber nur, dass irgendein zweiter Name entsteht.
pruefe("hld: ohne tvl bleibt es bei der Basissprache",
       sorted(hld.dateiliste(
           {"platforms": [{k: v for k, v in KUNST_MANIFEST["platforms"][0].items()
                           if k != "tvl"}]})),
       ["kunst.json", "kunst.t0.json"])
def _dateiliste_bricht_ab(tvl: dict) -> bool:
    """Bricht dateiliste() bei diesem `tvl` ab, statt den Namen zu bauen?"""
    manifest = {"platforms": [{"key": "kunst", "tv": {}, "tvl": tvl}]}
    ergebnis: list[bool] = []

    def lauf():
        try:
            hld.dateiliste(manifest)
            ergebnis.append(False)
        except SystemExit:
            ergebnis.append(True)
    _ohne_ausgabe(lauf)
    return ergebnis[0]


# Das Kürzel steht im Manifest, das Manifest kommt über das Netz: ein Name mit
# "/" oder ".." schriebe beim Laden aus webapp/data heraus – unmittelbar bevor
# der Ordner in die APK gebündelt wird.
pruefe("hld: unsicheres Sprachkürzel im Manifest bricht den Download ab",
       _dateiliste_bricht_ab({"../../weg": {"0": "x"}}), True)
pruefe("hld: harmloses Sprachkürzel bricht NICHT ab",
       _dateiliste_bricht_ab({"pt-br": {"0": "x"}}), False)
pruefe("hld: heiler Kunstbestand ist grün", hld_grund(), "gruen")
# DER Fall, der den Befund vom 17.9.2026 gefangen hätte.
pruefe("hld: fehlendes SPRACHpaket fällt auf",
       hld_grund(lambda o: (o / "kunst.en.t0.json").unlink()), "fehlt")
# Gegenprobe dazu: die alte Fehlerklasse muss weiter greifen. Ohne sie wäre
# „Sprachpaket fehlt = rot" auch damit erklärbar, dass jetzt alles rot ist.
pruefe("hld: fehlendes BASISpaket fällt weiter auf",
       hld_grund(lambda o: (o / "kunst.t0.json").unlink()), "fehlt")
pruefe("hld: LEERES Sprachpaket fällt auf (Stichprobe je Paketreihe)",
       hld_grund(lambda o: (o / "kunst.en.t0.json").write_text("{}")), "leer")
pruefe("hld: benutztes Paket, das kein Manifest-Feld nennt",
       hld_grund(_verweis_auf_paket_1), "ungenannt")
pruefe("hld: Sprachkürzel aus fremden Daten kommt nicht in einen Pfad",
       hld_grund(_boeses_sprachkuerzel), "unsicher")


# ---------------------------------------------------------------------------
# Bilanz eines Laufs — core._bilanz (19.9.2026)
#
# Anlass: das Dashboard meldete für alle fünf lokal gepflegten WeMove-Zweige
# dauerhaft „Rückstand" (76–86 %), obwohl nichts offen war. Die fehlenden
# Kandidaten waren das Register `unbrauchbare` — geprüfte Test- und
# Entwurfsseiten. Die alte Rechnung kannte nur `verworfen` und zählte alles
# andere als Rückstand; der Vorlauf-Planer bestellte daraufhin täglich Abrufe,
# die nie einen Satz brachten.
# ---------------------------------------------------------------------------
def bil(store_keys, entdeckt, meta=None, zusatz=None):
    store = {k: {"status": "online"} for k in store_keys}
    return core._bilanz(store, entdeckt, meta or {}, "2026-09-19T00:00:00+00:00",
                        zusatz)


# Die Kernaussage: die Gleichung geht auf, in jedem Fall.
_b = bil("ab", {"a", "b", "c", "d", "e"},
         {"unbrauchbare": {"c": "t"}, "verworfen": {"d": ""}})
pruefe("bilanz: Summe der Töpfe ist die Zahl der gefundenen Kandidaten",
       _b["im_bestand"] + _b["unbrauchbar"] + _b["verworfen"] + _b["dublette"]
       + _b["zurueckgestellt"] + _b["offen"], _b["gefunden"])
pruefe("bilanz: geprüft-und-unbrauchbar ist kein Rückstand", _b["offen"], 1)

# Der WeMove-Fall, der den Anlass gab: alles entdeckte ist entweder im Bestand
# oder als unbrauchbar abgelegt → nichts offen.
_w = bil([f"p{i}" for i in range(606)],
         {f"p{i}" for i in range(606)} | {f"u{i}" for i in range(102)},
         {"unbrauchbare": {f"u{i}": "t" for i in range(102)}})
pruefe("bilanz: WeMove-Fall (606 im Bestand + 102 unbrauchbar) ist vollständig",
       (_w["gefunden"], _w["offen"]), (708, 0))
# GEGENPROBE: ohne das Register muss derselbe Bestand 102 offene melden —
# sonst wäre „0 offen" auch mit einer Rechnung erklärbar, die nie etwas findet.
_wo = bil([f"p{i}" for i in range(606)],
          {f"p{i}" for i in range(606)} | {f"u{i}" for i in range(102)}, {})
pruefe("bilanz: Gegenprobe — ohne Register sind es wieder 102 offene",
       _wo["offen"], 102)

# Ein Kandidat darf nie in zwei Töpfen zählen (sonst ginge es über 100 %).
_d = bil("a", {"a"}, {"unbrauchbare": {"a": "t"}, "verworfen": {"a": ""}})
pruefe("bilanz: Kandidat in mehreren Registern zählt genau einmal",
       (_d["im_bestand"], _d["unbrauchbar"], _d["verworfen"]), (1, 0, 0))

# Bestand größer als der Lauf (bundestag --backfill, avaaz-Archiv): kein
# Überlauf, sondern eine eigene Angabe. Früher ergab das „1906 von ~1871".
_g = bil("abz", {"a", "b"})
pruefe("bilanz: Bestand größer als der Lauf läuft nicht über",
       (_g["gefunden"], _g["offen"], _g["bestand_ausserhalb"]), (2, 0, 1))

# Ohne entdeckte Menge gibt es keine Bilanz — und ganz sicher keine 100 %.
pruefe("bilanz: Altbestand ohne entdeckte Menge liefert None",
       bil("ab", None), None)

# ⚠️⚠️ Die Falle, die am teuersten gewesen wäre: die Entdeckung liefert PFADE,
# der Bestand ist nach Slugs geschlüsselt. Der Schnitt ist dann leer und die
# Kachel meldete „alles offen" — vollkommen plausibel aussehend.
_p = bil(["petition-x", "petition-y"],
         {"/kampagnen/a/petition-x", "/kampagnen/b/petition-y"})
pruefe("bilanz: verschiedene Schlüsselräume werden als Fehler ausgewiesen",
       bool(_p.get("fehler")), True)
# Gegenprobe: bei passendem Schlüsselraum darf die Sperre NICHT anschlagen.
pruefe("bilanz: Gegenprobe — gleicher Schlüsselraum meldet keinen Fehler",
       bool(bil(["petition-x"], {"petition-x"}).get("fehler")), False)
# Und ein Erstlauf mit leerem Bestand ist kein Schlüsselraum-Fehler.
pruefe("bilanz: Erstlauf mit leerem Bestand löst keinen Fehlalarm aus",
       bool(bil([], {"a", "b"}).get("fehler")), False)

# Der Zusatz aus dem laufenden Lauf (foodwatch ordnet Kategorieseiten und
# Zweitpfade erst beim Abruf ein) zählt wie ein Register.
_z = bil("a", {"a", "b", "c"}, {}, {"unbrauchbar": {"b"}, "dublette": {"c"}})
pruefe("bilanz: Einordnung aus dem laufenden Lauf zählt mit",
       (_z["unbrauchbar"], _z["dublette"], _z["offen"]), (1, 1, 0))

# ⚠️⚠️ Eine WARTESCHLANGE steht nicht auf der Listenseite. Ohne Sonderregel
# fiele sie aus dem Nenner und die Kachel zeigte 100 %, obwohl avaaz noch 40
# Archiv-Kandidaten zu prüfen hat. Der Fall, den ich beim Bauen selbst gebaut
# und erst beim Nachlesen des avaaz-Scrapers gefunden habe.
_q = bil("ab", {"a", "b"}, {"archive_todo": ["x", "y", "z"]})
pruefe("bilanz: Archiv-Warteschlange zählt in den Nenner",
       (_q["gefunden"], _q["zurueckgestellt"]), (5, 3))
pruefe("bilanz: Warteschlange offen ⇒ nicht 100 %",
       _q["im_bestand"] == _q["gefunden"], False)
# Gegenprobe: ohne Warteschlange derselbe Bestand -> vollständig.
pruefe("bilanz: Gegenprobe — ohne Warteschlange ist es vollständig",
       bil("ab", {"a", "b"})["gefunden"], 2)
# Geprüft-und-weg (404/410) bleibt im Nenner, zählt aber als erledigt.
_v = bil("ab", {"a", "b"}, {"archive_dead": ["tot1"]})
pruefe("bilanz: verschwundene Archiv-Kandidaten sind erledigt, nicht offen",
       (_v["gefunden"], _v["verschwunden"], _v["offen"]), (3, 1, 0))


# ---------------------------------------------------------------------------
# avaaz run(): „skip" einordnen, „error" offen lassen (8.11.2026)
# ---------------------------------------------------------------------------
# ⚠️⚠️ Der Fall, der die Lücke erzeugte: ein Kandidat, den der Lauf per „skip"
# aussortiert (Fußzeilenseite wie `imprint`), steht über entdeckt_setzen() im
# Nenner, landet nie im Bestand und in keinem Topf — `_bilanz()` zählte ihn
# bei JEDEM Lauf neu als offen, die Kachel wies dauerhaft Rückstand aus
# (avaaz_en `offen = 3` am ausgelieferten Manifest, s. pm_bilanz_vollstaendigkeit).
# ⚠️⚠️ Und die Gegenrichtung ist die wichtigere: `error` heißt „nicht erreicht"
# und MUSS offen bleiben. Würde er mit eingeordnet, verschwände ein echter
# Ausfall in der Unbrauchbar-Spalte und die Kachel sähe gesund aus.
# Geprüft wird am ECHTEN run() samt save_store, nicht an einer Nachbildung:
# nur so deckt der Fall auch die Reihenfolge ab (entdeckt_klassifizieren nach
# entdeckt_setzen — davor kehrt es still zurück, petitions_core.py:2029-2031).
def _avaaz_folge(laeufe: list[dict], vorbestand: dict | None = None) -> list:
    """Mehrere avaaz-Läufe auf DEMSELBEN Wegwerf-Bestand. Rückgabe: je Lauf ein
    Paar (_meta, Bestand) danach — der Bestand gehört dazu, weil die Bilanz
    allein den Fall „leerer Ersatzsatz statt Löschung" nicht sichtbar macht."""
    echt = (core.Fetcher, _av.discover_slugs, _av._scrape_any, _av.DATA_FILE,
            dashboard.write_list_html)
    core.Fetcher = lambda *a, **k: None
    dashboard.write_list_html = lambda *a, **k: None
    jetzt: dict = {}
    _av.discover_slugs = lambda f, *a, **k: ({s: {} for s in jetzt}, set())

    def _scrape(fetcher, slug, kind):
        st = jetzt[slug]
        rec = {"title": f"Titel {slug}", "signatures": 5} if st == "online" \
            else None
        return st, rec, f"https://example.invalid/{slug}/"

    _av._scrape_any = _scrape
    args = SimpleNamespace(delay=0, limit=0, no_recheck=False,
                           min_interval_hours=0, archive=False,
                           archive_batch=0)
    metas = []
    try:
        with tempfile.TemporaryDirectory() as ordner:
            _av.DATA_FILE = Path(ordner) / "avaaz_petitions.json"
            if vorbestand:
                core.save_store(dict(vorbestand), _av.DATA_FILE, quiet=True)
            for lauf in laeufe:
                jetzt.clear()
                jetzt.update(lauf)
                core._TLS.meta_vorher = core._UNGELESEN   # neuer Lauf
                _av.run(args)
                metas.append((core.load_meta(_av.DATA_FILE),
                              core.load_store(_av.DATA_FILE)))
    finally:
        (core.Fetcher, _av.discover_slugs, _av._scrape_any, _av.DATA_FILE,
         dashboard.write_list_html) = echt
    return metas


def _avaaz_bilanz(status_je_slug: dict[str, str]) -> dict:
    return _avaaz_folge([status_je_slug])[0][0].get("bilanz") or {}


_ab = _avaaz_bilanz({"gute_petition": "online", "imprint": "skip",
                     "netzfehler": "error"})
pruefe("avaaz run(): übersprungene Seite ist eingeordnet, kein Rückstand",
       (_ab.get("gefunden"), _ab.get("im_bestand"), _ab.get("unbrauchbar")),
       (3, 1, 1))
# ⚠️⚠️ DIE Negativkontrolle: der nicht erreichte Kandidat bleibt offen — und
# zwar namentlich, sonst wäre „offen = 1" nicht von „der falsche ist offen"
# zu unterscheiden.
pruefe("avaaz run(): Negativkontrolle – `error` bleibt offen",
       (_ab.get("offen"), _ab.get("offene_beispiele")), (1, ["netzfehler"]))
# Gegenprobe, dass der Fall ÜBERHAUPT unterscheidet: ist derselbe Kandidat ein
# `skip`, geht der Rückstand auf 0. Ohne sie könnte „offen = 1" auch daran
# liegen, dass die Einordnung gar nicht greift.
_ab2 = _avaaz_bilanz({"gute_petition": "online", "imprint": "skip",
                      "netzfehler": "skip"})
pruefe("avaaz run(): Gegenprobe – als `skip` wäre derselbe Fall erledigt",
       (_ab2.get("unbrauchbar"), _ab2.get("offen")), (2, 0))
# Und die Mengengleichung muss in beiden Läufen aufgehen — eine Bilanz, die
# nicht aufgeht, ist keine Bilanz (core._bilanz setzt dann `fehler`).
pruefe("avaaz run(): Mengengleichung geht in beiden Läufen auf",
       [b.get("fehler") for b in (_ab, _ab2)], [None, None])


# ---------------------------------------------------------------------------
# Register „einmal im Bestand" — der Verlust darf NICHT eingeordnet werden
# ---------------------------------------------------------------------------
# ⚠️⚠️ Der Fall, der die Einordnung oben überhaupt begrenzt (8.11.2026,
# Anlass foodwatch): zwei beendete Aktionen verloren ihr Unterschriften-
# Formular, lieferten „skip", entferne_skip löschte sie samt
# signatures_history, die Löschbremse griff bei 2 Fällen nicht — und
# `bilanz.offen = 2` war die EINZIGE Spur. Würde die Neu-Schleife solche
# Slugs einordnen, ginge die Kachel auf „0 offen" und sähe gesund aus.
print()
print("Register „einmal im Bestand“ (core.PER_SKIP_ENTFERNT)")

# ---- Zuerst die Mechanik in core: nur WIRKLICH Gelöschtes wird vermerkt.
core._TLS.platform = "selbsttest"
core.BEFUNDE.pop("selbsttest", None)
_reg: dict = {}
_st = bestand(200)
core.entferne_skip(_st, ["s1", "s2"], 100, "T", "kein Formular mehr",
                   register=_reg)
pruefe("Register: gelöschte Slugs stehen mit ihrem Grund drin",
       _reg, {"s1": "kein Formular mehr", "s2": "kein Formular mehr"})
# ⚠️⚠️ Gegenprobe, und sie ist die wichtigere: greift die Massen-Lösch-Bremse,
# bleiben die Sätze im Bestand — dann hat das Register nichts zu vermerken.
# Täte es das doch, würde ein Markup-Bruch pauschal alle Slugs als
# „einmal verloren" markieren und die Einordnung dauerhaft lahmlegen.
core.BEFUNDE.pop("selbsttest", None)
_reg2: dict = {}
core.entferne_skip(bestand(200), [f"s{i}" for i in range(31)], 100, "T", "g",
                   register=_reg2)
pruefe("Register: Gegenprobe – bei greifender Bremse bleibt es leer",
       _reg2, {})
# Ohne `register=` verhält sich die Funktion unverändert (die drei anderen
# Scraper rufen sie so auf) — sonst wäre die Erweiterung ein stiller Umbau.
core.BEFUNDE.pop("selbsttest", None)
_st3 = bestand(20)
pruefe("Register: ohne Parameter unverändertes Verhalten",
       (core.entferne_skip(_st3, ["s1"], 20, "T", "g"), len(_st3)), (1, 19))

# ---- Und jetzt der ganze Weg über mehrere Läufe der echten run()-Funktionen.
# ⚠️⚠️ Mehrere Läufe sind hier UNVERZICHTBAR: ein per „skip" gelöschter Satz
# ist im nächsten Lauf kein „bekannter" mehr, sondern läuft als „neu" durch die
# Scrape-Schleife. Genau dort entscheidet sich, ob der Verlust offen bleibt
# oder in der Unbrauchbar-Spalte verschwindet — ein Einzellauf kann das per
# Bauart nicht prüfen. Genau dieser Aufbau hat am 8.11.2026 auch den Altfehler
# in avaaz_scraper.run() aufgedeckt (leerer Ersatzsatz statt Löschung); eine
# Nachbildung der Schleife hätte ihn nie gezeigt.
def _foodwatch_folge(laeufe: list[dict],
                     vorbestand: dict | None = None) -> list:
    """Mehrere foodwatch-Läufe auf DEMSELBEN Wegwerf-Bestand; Rückgabe: je Lauf
    das _meta danach (Bilanz UND Register)."""
    echt = (core.Fetcher, _fw.discover_slugs, _fw.scrape_petition,
            _fw.DATA_FILE, dashboard.write_list_html, _fw._fremdsprachen_holen)
    core.Fetcher = lambda *a, **k: None
    dashboard.write_list_html = lambda *a, **k: None
    _fw._fremdsprachen_holen = lambda *a, **k: None
    jetzt: dict = {}
    _fw.discover_slugs = lambda f, *a, **k: {s: {} for s in jetzt}

    def _scrape(fetcher, slug):
        st = jetzt[slug]
        return st, ({"title": slug, "signatures": 5} if st == "online"
                    else None)

    _fw.scrape_petition = _scrape
    args = SimpleNamespace(delay=0, limit=0, no_recheck=False,
                           min_interval_hours=0)
    metas = []
    try:
        with tempfile.TemporaryDirectory() as ordner:
            _fw.DATA_FILE = Path(ordner) / "foodwatch_petitions.json"
            if vorbestand:
                core.save_store(dict(vorbestand), _fw.DATA_FILE, quiet=True)
            for lauf in laeufe:
                jetzt.clear()
                jetzt.update(lauf)
                core._TLS.meta_vorher = core._UNGELESEN   # neuer Lauf
                _fw.run(args)
                metas.append(core.load_meta(_fw.DATA_FILE))
    finally:
        (core.Fetcher, _fw.discover_slugs, _fw.scrape_petition, _fw.DATA_FILE,
         dashboard.write_list_html, _fw._fremdsprachen_holen) = echt
    return metas


_VERLUST = {"verlorene_aktion": {
    "slug": "verlorene_aktion", "title": "Verlorene Aktion",
    "url": "https://example.invalid/verlorene_aktion",
    "status": "online", "signatures": 26557}}
# Lauf 1 löscht `verlorene_aktion` (skip), Lauf 2 trifft denselben Slug als
# „neu" wieder — die Stelle, an der ein Einzeiler den Verlust stumm gestellt
# hätte. `ueber-uns` stand nie im Bestand und ist die Inhaltsseite daneben.
_fl = {"gute_aktion": "online", "verlorene_aktion": "skip",
       "ueber-uns": "skip"}
_f1, _f2, _f3 = _foodwatch_folge([_fl, _fl, _fl], vorbestand=_VERLUST)
pruefe("Register: Lauf 1 merkt den gelöschten Satz",
       sorted(core.als_register(_f1.get(core.PER_SKIP_ENTFERNT))),
       ["verlorene_aktion"])
# ⚠️⚠️ DER entscheidende Fall — namentlich, nicht als Zahl: „offen = 1" allein
# wäre nicht von „der falsche ist offen" zu unterscheiden.
_b2 = _f2.get("bilanz") or {}
pruefe("Register: Lauf 2 – der Verlust bleibt OFFEN, die Inhaltsseite nicht",
       (_b2.get("offen"), _b2.get("offene_beispiele"), _b2.get("unbrauchbar")),
       (1, ["verlorene_aktion"], 1))
# Und er bleibt es: ein Melder, der beim dritten Lauf verstummt, ist keiner.
_b3 = _f3.get("bilanz") or {}
pruefe("Register: auch Lauf 3 meldet den Verlust noch",
       (_b3.get("offen"), _b3.get("offene_beispiele")),
       (1, ["verlorene_aktion"]))
# Gegenprobe: ohne Vorbestand war derselbe Slug nie im Register — dann wird er
# eingeordnet und der Rückstand ist 0. Ohne sie bewiese der Fall oben nur, dass
# überhaupt nie eingeordnet wird.
_b4 = (_foodwatch_folge([_fl, _fl])[1].get("bilanz") or {})
pruefe("Register: Gegenprobe – nie im Bestand ⇒ eingeordnet, 0 offen",
       (_b4.get("unbrauchbar"), _b4.get("offen")), (2, 0))
# Selbstheilung: liefert der Slug wieder einen Satz, ist der Verdacht erledigt
# und das Register gibt ihn frei — sonst meldete die Bilanz den Rückstand für
# immer, auch wenn die Aktion längst zurück ist.
_f5 = _foodwatch_folge([_fl, {**_fl, "verlorene_aktion": "online"}],
                       vorbestand=_VERLUST)[1]
pruefe("Register: Selbstheilung – wieder im Bestand ⇒ Eintrag weg",
       sorted(core.als_register(_f5.get(core.PER_SKIP_ENTFERNT))), [])
pruefe("Register: Selbstheilung – und die Bilanz ist wieder vollständig",
       ((_f5.get("bilanz") or {}).get("offen"),
        (_f5.get("bilanz") or {}).get("im_bestand")), (0, 2))

# ---- Dasselbe durch avaaz_scraper.run(). ⚠️⚠️ Hier hing bis 9.11.2026 ein
# ALTFEHLER davor: die Auffrisch-Schleife prüfte `known_set` (aufgenommen VOR
# der Recheck-Schleife) statt den lebenden Bestand und legte den gerade
# gelöschten Satz als LEEREN „online"-Datensatz wieder an — entferne_skip war
# in diesem Zweig wirkungslos, die Lösch-Bremse lief ins Leere und der Verlust
# war unsichtbar (`im_bestand` statt `offen`).
_AV_VERLUST = {"verlorene_aktion": {
    "slug": "verlorene_aktion", "title": "Verlorene Aktion",
    "url": "https://example.invalid/verlorene_aktion/",
    "status": "online", "signatures": 26557}}
_al = {"gute_petition": "online", "verlorene_aktion": "skip",
       "imprint": "skip"}
(_am1, _as1), (_am2, _as2) = _avaaz_folge([_al, _al], vorbestand=_AV_VERLUST)
# ⚠️⚠️ Am BESTAND geprüft, nicht an der Bilanz: der Altfehler hätte eine
# unverdächtige „offen"-Zahl geliefert, aber einen hohlen Satz hinterlassen.
# „weg" heisst weg — nicht „als leere Hülle wieder da".
pruefe("avaaz Altfehler: der gelöschte Satz ist WEG, keine leere Hülle",
       sorted(_as1), ["gute_petition"])
pruefe("avaaz Altfehler: Gegenprobe – der gesunde Satz ist vollständig da",
       ((_as1.get("gute_petition") or {}).get("status"),
        (_as1.get("gute_petition") or {}).get("signatures")),
       ("online", 5))
_ab5 = _am1.get("bilanz") or {}
pruefe("avaaz Altfehler: der Verlust steht als offen, nicht als im_bestand",
       (_ab5.get("im_bestand"), _ab5.get("offen"),
        _ab5.get("offene_beispiele"), _ab5.get("unbrauchbar")),
       (1, 1, ["verlorene_aktion"], 1))
# Und über den Lauf hinaus: ab hier greift `per_skip` auch in avaaz.
_ab6 = _am2.get("bilanz") or {}
pruefe("avaaz: Lauf 2 – Verlust weiter offen, Fußzeile eingeordnet",
       (sorted(_as2), _ab6.get("offen"), _ab6.get("offene_beispiele"),
        _ab6.get("unbrauchbar")),
       (["gute_petition"], 1, ["verlorene_aktion"], 1))


# ---- Und derselbe Weg durch run_sprache() (avaaz_en + 17 Sprachzweige).
# ⚠️⚠️ Dort wirkt das Register noch unmittelbarer: `neu_pet` wird gegen den
# LEBENDEN Bestand gebildet, der gerade gelöschte Slug ist also schon im
# SELBEN Lauf wieder neue Arbeit. Ohne Register wäre er ohne jede Verzögerung
# als unbrauchbar eingeordnet worden — die Spur hätte nie existiert, auch
# nicht für einen Lauf. Deshalb prüft der Fall LAUF 1, nicht erst Lauf 2.
def _sprache_folge(laeufe: list[dict], vorbestand: dict | None = None) -> list:
    """Mehrere run_sprache('en')-Läufe auf DEMSELBEN Wegwerf-Bestand;
    Rückgabe: je Lauf ein Paar (_meta, Bestand)."""
    echt = (core.Fetcher, _av.discover_slugs, _av.scrape_petition,
            _av.scrape_campaign, _av._sprach_dateien, dashboard.write_list_html)
    core.Fetcher = lambda *a, **k: None
    dashboard.write_list_html = lambda *a, **k: None
    jetzt: dict = {}
    _av.discover_slugs = lambda f, *a, **k: ({s: {} for s in jetzt}, set())

    def _scrape(fetcher, slug, sprache):
        st = jetzt[slug]
        return st, ({"title": slug, "signatures": 5} if st == "online"
                    else None)

    _av.scrape_petition = _scrape
    _av.scrape_campaign = _scrape
    args = SimpleNamespace(delay=0, limit=0, no_recheck=False,
                           min_interval_hours=0)
    metas = []
    try:
        with tempfile.TemporaryDirectory() as ordner:
            datei = Path(ordner) / "avaaz_en_petitions.json"
            _av._sprach_dateien = lambda spr: (datei,
                                               Path(ordner) / "avaaz_en.html")
            if vorbestand:
                core.save_store(dict(vorbestand), datei, quiet=True)
            for lauf in laeufe:
                jetzt.clear()
                jetzt.update(lauf)
                core._TLS.meta_vorher = core._UNGELESEN   # neuer Lauf
                # Befunde eines Vorlaufs wegräumen: save_store schreibt sie ins
                # _meta, ein Rest aus einem früheren Fall sähe hier wie ein
                # Befund DIESES Laufs aus.
                core.BEFUNDE.pop(getattr(core._TLS, "platform", None)
                                 or "_cli", None)
                _av.run_sprache(args, "en")
                metas.append((core.load_meta(datei), core.load_store(datei)))
    finally:
        (core.Fetcher, _av.discover_slugs, _av.scrape_petition,
         _av.scrape_campaign, _av._sprach_dateien,
         dashboard.write_list_html) = echt
    return metas


(_sm1, _ss1), (_sm2, _ss2) = _sprache_folge([_al, _al],
                                            vorbestand=_AV_VERLUST)
_sb1 = _sm1.get("bilanz") or {}
pruefe("run_sprache: SCHON Lauf 1 hält den Verlust offen",
       (sorted(_ss1), _sb1.get("offen"), _sb1.get("offene_beispiele"),
        _sb1.get("unbrauchbar")),
       (["gute_petition"], 1, ["verlorene_aktion"], 1))
pruefe("run_sprache: Register trägt den Grund",
       core.als_register(_sm1.get(core.PER_SKIP_ENTFERNT)),
       {"verlorene_aktion": "keine Petition mehr an der Adresse"})
_sb2 = _sm2.get("bilanz") or {}
pruefe("run_sprache: Lauf 2 meldet ihn immer noch",
       (_sb2.get("offen"), _sb2.get("offene_beispiele")),
       (1, ["verlorene_aktion"]))
# ⚠️⚠️ Gegenprobe – ohne sie bewiesen die Fälle oben nur, dass run_sprache nie
# einordnet: ein Slug, der NIE im Bestand stand, muss eingeordnet werden.
_sb3 = (_sprache_folge([_al])[0][0].get("bilanz") or {})
pruefe("run_sprache: Gegenprobe – nie im Bestand ⇒ eingeordnet, 0 offen",
       (_sb3.get("unbrauchbar"), _sb3.get("offen")), (2, 0))
# Selbstheilung auch hier.
_sm4 = _sprache_folge([_al, {**_al, "verlorene_aktion": "online"}],
                      vorbestand=_AV_VERLUST)[1][0]
pruefe("run_sprache: Selbstheilung – wieder im Bestand ⇒ Eintrag weg",
       (sorted(core.als_register(_sm4.get(core.PER_SKIP_ENTFERNT))),
        (_sm4.get("bilanz") or {}).get("offen")), ([], 0))


# ---- Massen-Lösch-Bremse in run_sprache (9.11.2026)
# ⚠️⚠️ Bis dahin löschte diese Funktion BEDINGUNGSLOS (eigene store.pop()-
# Schleife statt core.entferne_skip). Bräche das Markup eines Sprachbaums,
# liefert JEDE Seite „skip" — ein einziger Lauf hätte den ganzen Zweig geleert,
# und zwar ohne Warnung. Geprüft wird am echten run_sprache(), nicht an
# core.entferne_skip allein: dass die Funktion bremst, war oben schon belegt;
# offen war, ob dieser Zweig sie überhaupt ERREICHT.
def _sprache_bremse(gesamt: int, skips: int) -> tuple:
    """(Bestandsgröße danach, Register, warnt?) für `skips` von `gesamt`
    bekannten Sätzen, die in EINEM Lauf „skip" liefern."""
    slugs = [f"s{i}" for i in range(gesamt)]
    vorbestand = {s: {"slug": s, "title": f"T{s}", "status": "online",
                      "signatures": 100,
                      "url": f"https://secure.avaaz.org/community_petitions/"
                             f"en/{s}/"} for s in slugs}
    lauf = {s: ("skip" if i < skips else "online")
            for i, s in enumerate(slugs)}
    meta, store = _sprache_folge([lauf], vorbestand=vorbestand)[0]
    warnt = any(b.get("stufe") == "warnung"
                and "Massen-Löschung" in (b.get("thema") or "")
                for b in (meta.get("befunde") or []))
    return len(store), core.als_register(meta.get(core.PER_SKIP_ENTFERNT)), warnt


# 11 von 20 sind 55 % und damit über SKIP_LOESCH_ANTEIL_MAX (30 %).
_rest, _reg3, _warnt = _sprache_bremse(20, 11)
pruefe("run_sprache Bremse: 55 % → nichts gelöscht, Bestand vollständig",
       _rest, 20)
pruefe("run_sprache Bremse: 55 % → und es wird GEMELDET", _warnt, True)
# ⚠️⚠️ Wichtig: greift die Bremse, darf auch das Register LEER bleiben. Sonst
# wären nach einem Markup-Bruch alle Slugs dauerhaft als „einmal verloren"
# markiert und die Einordnung des Zweigs läge für immer lahm.
pruefe("run_sprache Bremse: 55 % → Register bleibt leer", _reg3, {})
# ⚠️⚠️ Gegenprobe bei GLEICHER absoluter Menge (10), nur der Anteil ist
# unauffällig (10 von 40 = 25 %): hier MUSS gelöscht werden. Ohne diesen Fall
# bewiese der obige nur, dass run_sprache nie löscht.
_rest2, _reg4, _warnt2 = _sprache_bremse(40, 10)
pruefe("run_sprache Bremse: Gegenprobe 25 % bei 10 Sätzen → gelöscht",
       (_rest2, len(_reg4), _warnt2), (30, 10, False))


# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Die Bilanz darf beim Zwischenspeichern nicht verlorengehen (20.9.2026).
# save_store baut _meta komplett neu; was nicht in meta_extra steht, faellt
# weg. Die Bilanz entsteht aber erst beim Abschluss-Save — dazwischen war sie
# weg, und ein Lauf, der vorher stirbt, nahm sie ganz mit.
# ---------------------------------------------------------------------------
def _zwischenspeichern(mit_bilanz: bool) -> dict:
    datei = Path(tempfile.mkdtemp()) / "kunst_petitions.json"
    vor = {"a": {"status": "online", "title": "A", "url": "https://x/a"}}
    if mit_bilanz:
        datei.write_text(json.dumps({**vor, "_meta": {
            "bilanz": {"gefunden": 9, "offen": 0, "stand": "gestern"}}}))
    else:
        datei.write_text(json.dumps({**vor, "_meta": {}}))
    core.set_progress_platform("kunst")
    core.save_store(vor, datei, quiet=True)      # Zwischenspeicherung
    return json.loads(datei.read_text())["_meta"]


pruefe("bilanz: überlebt eine Zwischenspeicherung",
       (_zwischenspeichern(True).get("bilanz") or {}).get("gefunden"), 9)
# Gegenprobe: ohne Vorstand darf nichts erfunden werden.
pruefe("bilanz: Gegenprobe – ohne Vorstand bleibt sie abwesend",
       "bilanz" in _zwischenspeichern(False), False)


# ---------------------------------------------------------------------------
# Abgefangener Absturz — ein Scraper, der stirbt, darf nicht grün aussehen
#
# Anlass 19.9.2026: Change.org stürzte bei JEDEM Lauf in der Nachprüfung ab
# (ValueError('Invalid IPv6 URL') aus einem Weiterleitungsziel). monitor.py
# fing das ab, damit der Sammellauf weiterläuft, schrieb den Fehler aber nur
# ins Protokoll — in der CI ohne Token nicht lesbar. Kachel grün, Lauf Exit 0,
# ~470 geprüfte Kandidaten je Lauf verloren, wochenlang unbemerkt.
# ---------------------------------------------------------------------------
def absturz_meta(mit_bestand: bool = True) -> dict:
    """Vermerkt einen Absturz in einem Kunstbestand, liefert dessen _meta."""
    datei = Path(tempfile.mkdtemp()) / "kunst_petitions.json"
    if mit_bestand:
        datei.write_text(json.dumps({"a": {"status": "online"},
                                     "_meta": {"befunde": []}}))
    core.absturz_vermerken(datei, "Kunst", ValueError("Invalid IPv6 URL"))
    if not datei.exists():
        return {}
    return json.loads(datei.read_text()).get("_meta", {})


_am = absturz_meta()
pruefe("absturz: Befund landet im Bestand",
       [b["thema"] for b in _am.get("befunde", [])], ["Scraper abgestürzt"])
pruefe("absturz: Stufe warnung – die Kachel wird rot",
       [b["stufe"] for b in _am.get("befunde", [])], ["warnung"])
pruefe("absturz: health_warning gesetzt (ältere Leser sehen ihn auch)",
       bool(_am.get("health_warning")), True)
pruefe("absturz: die echte Fehlermeldung steht drin, nicht nur „Fehler“",
       "Invalid IPv6 URL" in str(_am.get("befunde")), True)
# Gegenprobe: der Vermerk darf KEINE Daten kosten – sonst wäre die Heilung
# schlimmer als die Krankheit.
_ad = Path(tempfile.mkdtemp()) / "kunst_petitions.json"
_ad.write_text(json.dumps({"a": {"status": "online"}, "b": {"status": "online"},
                           "_meta": {}}))
core.absturz_vermerken(_ad, "Kunst", RuntimeError("x"))
pruefe("absturz: Datensätze bleiben unangetastet",
       len([k for k in json.loads(_ad.read_text()) if k != "_meta"]), 2)
pruefe("absturz: fehlende Bestandsdatei wirft nicht",
       absturz_meta(mit_bestand=False), {})
core.absturz_vermerken(_ad, "Kunst", RuntimeError("y"))
core.absturz_vermerken(_ad, "Kunst", RuntimeError("z"))
pruefe("absturz: mehrfaches Vermerken häuft sich nicht an",
       len(json.loads(_ad.read_text())["_meta"]["befunde"]), 1)

# Und die Stelle, an der es knallte: eine unzerlegbare Adresse kostet EINEN
# Satz, nicht den Lauf. Fetcher, der wirft — genau wie urllib bei „[“.
class _WerfenderFetcher:
    def get(self, url, timeout=None):
        raise ValueError("Invalid IPv6 URL")


pruefe("absturz: kaputte Adresse ergibt error statt Ausnahme",
       changeorg.scrape_petition(_WerfenderFetcher(), "egal")[0], "error")
# Gegenprobe: ein gesunder Fetcher darf NICHT „error“ liefern, sonst wäre der
# Test auch bei einer Funktion bestanden, die immer error sagt.
class _ToterFetcher:
    def get(self, url, timeout=None):
        return None


pruefe("absturz: Gegenprobe – error kommt nicht aus dem Nichts",
       changeorg.scrape_petition(_ToterFetcher(), "egal")[1], None)


# ---------------------------------------------------------------------------
# Zeitbudget je Plattform — und die Falle, die dabei zuschnappen könnte
#
# Anlass 4.10.2026: CI-Lauf #118 lief 303 min und bearbeitete NUR changeorg;
# die anderen 40 Plattformen blieben auf dem Stand des Vorlaufs. Python kannte
# die Frist nicht, es gab keine Obergrenze je Plattform, und die Nachprüfung
# ist je Lauf nicht gedeckelt — bei 13.209 Sätzen × 1,5 s sind das 5,5 h.
#
# ⚠️⚠️ Die eigentliche Gefahr des Umbaus ist NICHT, dass das Budget zu früh
# greift, sondern dass eine gedeckelte Plattform ihren Abschluss-Save verliert:
# `kennzahlen` schreibt nur save_store(quiet=False), und ihr FEHLEN ist für
# monitor._abschlussmarke() der Beleg „nicht fertig geworden". Eine Plattform,
# die in JEDEM Lauf künstlich gekürzt wird, gälte dann dauerhaft als chronisch
# offen (CHRONISCH_OFFEN_TAGE = 2) und verlöre ihren Rundlauf-Vorrang für
# immer. Genau das prüft der Fall „Abschluss-Save läuft trotzdem" unten; er ist
# der Grund, warum der Riegel in skip_recent sitzt und nicht in Fetcher.get.
# ---------------------------------------------------------------------------
def budget_sperrt(frist, force: bool = False) -> bool:
    """Was sagt skip_recent unter dieser Frist über einen 30 TAGE alten Satz?

    ⚠️ Der Satz muss ALT sein, sonst ist der Test wertlos: einen frisch
    geprüften hält skip_recent ohnehin zurück, und „True" wäre dann kein Beleg
    für das Budget, sondern für den Mindestabstand."""
    core.budget_start(1, frist)
    args = SimpleNamespace(force=force,
                           min_interval_hours=core.DEFAULT_MIN_INTERVAL_HOURS)
    alt = {"last_checked": (date.today() - timedelta(days=30)).isoformat()}
    try:
        return core.skip_recent(alt, args)
    finally:
        core.budget_start(0, None)          # Rücksetzung in den Grundzustand


# ---------------------------------------------------------------------------
# Archiv je Plattform, nach Monaten (4.10.2026)
#
# Anlass: Der Change.org-Sitemap-Index führt 453.168 Petitionen, im Bestand
# stehen 4,8 % davon. In die Bestände passt der Rest nicht (4.644 B je Satz,
# GitHub-Grenze 100 MB, changeorg_petitions.json liegt bei 55 MB), ins
# Verworfenen-Register auch nicht (VERWORFEN_MAX = 25.000). Ein schlanker
# Eintrag wiegt 402 B; nach Monaten geteilt bleibt jede Datei klein.
# ---------------------------------------------------------------------------
_ARCHIV_ALT = core.ARCHIV_DIR
core.ARCHIV_DIR = Path(tempfile.mkdtemp())

pruefe("archiv: Monat kommt aus start_date",
       core.archiv_monat({"start_date": "2026-10-04", "first_seen": "2024-01-01"}),
       "2026-10")
pruefe("archiv: ohne start_date zählt first_seen",
       core.archiv_monat({"first_seen": "2026-08-01T10:00:00-06:00"}), "2026-08")
# ⚠️ Kein erfundener Monat: europarl trägt bei 931 von 1.912 Sätzen kein
# Startdatum. Ein geratener Monat wäre später nicht mehr von einem gemessenen
# zu unterscheiden.
pruefe("archiv: ohne jedes Datum ein eigener Topf",
       core.archiv_monat({}), core.ARCHIV_OHNE_DATUM)
pruefe("archiv: unbrauchbares Datum landet ebenfalls dort",
       core.archiv_monat({"start_date": "demnächst"}), core.ARCHIV_OHNE_DATUM)

pruefe("archiv: der Eintrag trägt nur die Archivfelder",
       set(core.archiv_eintrag({"slug": "a", "title": "T", "signatures": 5,
                                "description_full": "x" * 4000})),
       {"slug", "title", "signatures"})

_A1 = {"slug": "a", "title": "Alt", "start_date": "2026-10-01", "signatures": 1}
_A2 = {"slug": "b", "title": "B", "start_date": "2026-09-30", "signatures": 2}
core.archiv_mergen("kunst", [_A1, _A2])
pruefe("archiv: zwei Monate ergeben zwei Dateien",
       sorted(p.name for p in core.ARCHIV_DIR.glob("kunst_*.json")),
       ["kunst_2026-09.json", "kunst_2026-10.json"])
# Fortschreiben heisst AKTUALISIEREN, nie löschen — ein Archiv, aus dem etwas
# verschwindet, ist keines.
core.archiv_mergen("kunst", [{**_A1, "title": "Neu", "signatures": 99}])
_gelesen = core.archiv_lesen("kunst")
pruefe("archiv: vorhandener Eintrag wird aufgefrischt",
       (_gelesen["a"]["title"], _gelesen["a"]["signatures"]), ("Neu", 99))
pruefe("archiv: der andere Monat bleibt unangetastet",
       "b" in _gelesen, True)
pruefe("archiv: Schlüssel kommen aus allen Monatsdateien",
       core.archiv_schluessel("kunst"), {"a", "b"})
# Gegenprobe: ohne sie bestünde der Test auch bei „gib immer alles zurück".
pruefe("archiv: Gegenprobe – fremde Plattform liefert nichts",
       core.archiv_schluessel("gibtsnicht"), set())
# Ein Satz ohne slug hat keinen Schlüssel und darf nicht stillschweigend
# unter einem erfundenen landen.
core.archiv_mergen("kunst", [{"title": "ohne slug", "start_date": "2026-10-01"}])
pruefe("archiv: Satz ohne slug wird übergangen",
       core.archiv_schluessel("kunst"), {"a", "b"})
core.ARCHIV_DIR = _ARCHIV_ALT


# ---------------------------------------------------------------------------
# Sprach-Sweep: die Weiche für nie angesehene Sitemap-Kandidaten (4.10.2026)
#
# Gemessen: von 1.168 Slugs einer Sitemap passieren 43 die DE-Heuristik, 1.125
# wurden nie angesehen. Stichprobe aus diesem Rest (25): englisch 13, pt 4,
# fr 4, it 3, es 1. Der Sweep holt jede Seite EINMAL und hält sie gegen beide
# Sprachen — deshalb eine eigene Weiche statt scrape_petition, das genau eine
# Sprache beantwortet.
# ---------------------------------------------------------------------------
def _sweep_seite(locale: str, land: str = "DE") -> str:
    return (f'"originalLocale":{{"localeCode":"{locale}"}}'
            f'"country":{{"countryCode":"{land}"}}"ask":"Ein Titel"')


pruefe("sweep: deutsche Seite geht in den deutschen Bestand",
       changeorg.sweep_urteil(_sweep_seite("de-DE"))[0], "de")
pruefe("sweep: englische Seite wird als en erkannt",
       changeorg.sweep_urteil(_sweep_seite("en-US", "US"))[0], "en")
pruefe("sweep: andere Sprache wird verworfen (mit Befund)",
       changeorg.sweep_urteil(_sweep_seite("es-419", "MX")), ("fremd", "es/MX"))
# ⚠️ Die wichtigste Unterscheidung: eine unlesbare Seite ist KEIN Urteil über
# die Petition und darf nicht ins Register — sonst sperrt ein Seitenumbau den
# ganzen Vorrat dauerhaft (dieselbe Trennung wie in scrape_petition).
pruefe("sweep: unlesbare Seite bleibt unklar, nicht verworfen",
       changeorg.sweep_urteil("nichts davon")[0], "unklar")
# Gegenprobe zur Reihenfolge: eine englische Seite darf nicht als „fremd"
# durchrutschen, nur weil sie aus deutscher Sicht fremdsprachig IST.
pruefe("sweep: Gegenprobe – englisch sticht „fremd“",
       changeorg.sweep_urteil(_sweep_seite("en-GB", "GB"))[0] != "fremd", True)


# ---------------------------------------------------------------------------
# Brücke: englische Kandidaten aus dem Register des deutschen Zweigs
#
# Gemessen 4.10.2026: Die englische Entdeckung läuft nur über
# sitemap-location_pages.xml, und alle 4.579 Ortsseiten dort enden auf `--us`.
# Englische Petitionen ausserhalb der USA sind darüber strukturell unsichtbar.
# Der deutsche Zweig holt sie längst und verwirft sie als „nicht DE" — mit
# Sprachbefund im Register. Dort lagen 600 englische Kandidaten, 499 davon
# ausserhalb der USA.
# ---------------------------------------------------------------------------
def en_aus_register(reg):
    echt = core.load_meta
    core.load_meta = lambda pfad: {"verworfen": reg}
    try:
        return changeorg.en_kandidaten_aus_de_register()
    finally:
        core.load_meta = echt


_REG = {"a-slug": "en/US", "b-slug": "en/SE", "c-slug": "de/AT",
        "d-slug": "es/MX", "e-slug": "EN-GB", "f-slug": ""}
pruefe("brücke: nur englische Kandidaten kommen heraus",
       sorted(en_aus_register(_REG)), ["a-slug", "b-slug", "e-slug"])
# Gegenprobe: ohne sie bestünde der Test auch bei „gib alles zurück".
pruefe("brücke: Gegenprobe – deutsche und spanische bleiben draussen",
       any(s in en_aus_register(_REG) for s in ("c-slug", "d-slug")), False)
# ⚠️ Das Register gab es am 30.8.2026 einen Abend lang als reine LISTE, ohne
# Sprache. Daraus darf kein englischer Kandidat abgeleitet werden.
pruefe("brücke: altes Listen-Register liefert nichts (keine Sprache darin)",
       en_aus_register(["a-slug", "b-slug"]), {})
pruefe("brücke: fehlendes Register wirft nicht",
       en_aus_register(None), {})


# ---------------------------------------------------------------------------
# Gestaffelter Nachprüfungsabstand (4.10.2026)
#
# Ein einheitlicher Abstand löst das Grundproblem nicht: 40.711 Sätze × 1,5 s
# sind 17 h reine Abrufzeit, die CI hat 2 × 5 h am Tag. Gemessen an 16.947
# Sätzen mit Zeitreihe stehen 66 % der Zahlen seit 7–30 Tagen still, 7,5 %
# seit über 30. Die Staffel fragt genau dort seltener.
# ---------------------------------------------------------------------------
def satz_mit_stillstand(tage, geprueft_vor: int = 0) -> dict:
    """Ein Satz, dessen Zahl sich zuletzt vor `tage` Tagen geändert hat.
    `tage=None` = gar keine Zeitreihe (frisch angelegt)."""
    rec = {"last_checked": (date.today() - timedelta(days=geprueft_vor)).isoformat()}
    if tage is not None:
        rec["signatures_history"] = [
            {"checked_at": (date.today() - timedelta(days=tage)).isoformat(),
             "count": 5}]
    return rec


pruefe("staffel: lebhafte Zahl bleibt bei der Grundstufe",
       core.min_interval_fuer(satz_mit_stillstand(1)),
       core.DEFAULT_MIN_INTERVAL_HOURS)
pruefe("staffel: 10 Tage Stillstand → 7 Tage Abstand",
       core.min_interval_fuer(satz_mit_stillstand(10)), 7 * 24)
pruefe("staffel: 40 Tage Stillstand → 14 Tage Abstand",
       core.min_interval_fuer(satz_mit_stillstand(40)), 14 * 24)
# ⚠️ Die sichere Richtung: ohne Beleg lieber öfter fragen als seltener.
pruefe("staffel: ohne Zeitreihe bleibt es bei der Grundstufe",
       core.min_interval_fuer(satz_mit_stillstand(None)),
       core.DEFAULT_MIN_INTERVAL_HOURS)
pruefe("staffel: unlesbarer Zeitstempel bleibt bei der Grundstufe",
       core.min_interval_fuer({"signatures_history": [{"checked_at": "kaputt"}]}),
       core.DEFAULT_MIN_INTERVAL_HOURS)

# Das entscheidende Paar: GLEICHES last_checked, nur der Stillstand
# unterscheidet sich. Ohne diese Gegenprobe bewiese der Test nur, dass
# skip_recent irgendetwas zurückhält.
_args72 = SimpleNamespace(force=False,
                          min_interval_hours=core.DEFAULT_MIN_INTERVAL_HOURS)
pruefe("staffel: Satz mit stillstehender Zahl wird nach 5 Tagen übersprungen",
       core.skip_recent(satz_mit_stillstand(40, geprueft_vor=5), _args72), True)
pruefe("staffel: Gegenprobe – lebhafter Satz wird nach 5 Tagen geprüft",
       core.skip_recent(satz_mit_stillstand(1, geprueft_vor=5), _args72), False)
# Eine ausdrückliche Ansage des Aufrufers darf die Staffel NICHT verlängern.
pruefe("staffel: --min-interval-hours 1 sticht die Staffel",
       core.skip_recent(satz_mit_stillstand(40, geprueft_vor=5),
                        SimpleNamespace(force=False, min_interval_hours=1)), False)
pruefe("staffel: --force sticht sie ebenfalls",
       core.skip_recent(satz_mit_stillstand(40, geprueft_vor=5),
                        SimpleNamespace(force=True, min_interval_hours=72)), False)


pruefe("budget: ohne Frist bleibt ein alter Satz fällig",
       budget_sperrt(None), False)
pruefe("budget: erschöpfte Frist hält die Nachprüfung zurück",
       budget_sperrt(time.time() - 1), True)
pruefe("budget: --force sticht das Budget (sonst stirbt die Nacharbeit)",
       budget_sperrt(time.time() - 1, force=True), False)
# Die Richtung des Rückfalls ist Absicht: ein kaputter Fristwert darf nie ALLE
# Abrufe sperren. FRIST="" kommt aus der Shell als "0" an.
pruefe("budget: unlesbare Frist schaltet AUS statt alles zu sperren",
       budget_sperrt("abc"), False)
pruefe("budget: leere Frist (\"0\") sperrt nichts",
       budget_sperrt("0"), False)
pruefe("budget: Frist in der Zukunft sperrt nichts",
       budget_sperrt(time.time() + 600), False)


def budget_anteil(plattformen: int, restsekunden: float) -> bool:
    """Erschöpft, nachdem eine Plattform mit diesem Zuschnitt begonnen hat?"""
    core.budget_start(plattformen, time.time() + restsekunden)
    core.budget_plattform_beginnt()
    try:
        return core.budget_erschoepft()
    finally:
        core.budget_start(0, None)


# 70 s / 100 Plattformen wären 0,7 s — darunter bricht die ENTDECKUNG mitten
# in der Seitenliste ab, und die halbe Kandidatenmenge sähe in der Bilanz wie
# ein Einbruch der Quelle aus. Deshalb der Mindestanteil von 60 s.
pruefe("budget: Mindestanteil greift bei vielen Plattformen",
       budget_anteil(100, 70), False)
pruefe("budget: Gegenprobe – abgelaufene Gesamtfrist wird nicht verlängert",
       budget_anteil(100, -5), True)
# Nachzügler: beginnen mehr Plattformen als angekündigt, darf nichts durch 0
# teilen und niemand grundlos gesperrt werden.
core.budget_start(1, time.time() + 600)
core.budget_plattform_beginnt()
core.budget_plattform_beginnt()
pruefe("budget: mehr Plattformen als angekündigt sperren nicht",
       core.budget_erschoepft(), False)
core.budget_start(0, None)


def budget_abschluss(quiet: bool) -> tuple:
    """Speichert unter ERSCHÖPFTEM Budget und liefert
    (kennzahlen geschrieben?, Abschlussmarke)."""
    datei = Path(tempfile.mkdtemp()) / "kunst_petitions.json"
    satz = {"slug": "a", "url": "https://x.test/a", "title": "A",
            "status": "online"}
    datei.write_text(json.dumps({"a": satz, "_meta": {}}))
    core.set_progress_platform("kunst")
    core.BEFUNDE.pop("kunst", None)
    core.budget_start(1, time.time() - 1)
    try:
        core.save_store({"a": satz}, datei, quiet=quiet)
    finally:
        core.budget_start(0, None)
    meta = json.loads(datei.read_text())["_meta"]
    marke = monitor._abschlussmarke(SimpleNamespace(data_file=datei))
    return ("kennzahlen" in meta, marke[0])


pruefe("budget: Abschluss-Save läuft trotzdem – Plattform bleibt abgeschlossen",
       budget_abschluss(quiet=False), (True, 1))
# Gegenprobe: ohne sie bewiese der Fall oben nur, dass _abschlussmarke immer 1
# sagt. Eine Zwischenspeicherung darf NICHT als Abschluss durchgehen.
pruefe("budget: Gegenprobe – Zwischenspeicherung ist kein Abschluss",
       budget_abschluss(quiet=True), (False, 0))


# ---------------------------------------------------------------------------
# Alters-Melder: WO sagt eine Warnung etwas aus? (4.10.2026)
#
# Gemessen an einem echten Pflege-Lauf: 96 Warnzeilen, davon 90 aus
# melde_veraltete_unterschriften und 18 aus melde_eingefrorene — alle über
# Store-Kopien, die dieser Rechner absichtlich nie auffrischt (der lebende
# Stand liegt im Actions-Cache). In der CI sind dieselben Warnungen echt.
# Beide Melder fragen deshalb DIESELBE Quelle: monitor.hier_gepflegt().
# ---------------------------------------------------------------------------
def gepflegt_bei(in_ci: bool):
    echt = core.in_github_actions
    core.in_github_actions = lambda: in_ci
    try:
        return monitor.hier_gepflegt()
    finally:
        core.in_github_actions = echt


pruefe("melder: in der CI wird NICHT gefiltert (None = alles zählt)",
       gepflegt_bei(True), None)
# Lokal: genau die Bestände, die dieser Rechner wirklich pflegt …
pruefe("melder: lokal gelten die lokal gepflegten Bestände",
       gepflegt_bei(False), {"europarl", "openpetition"})
# … und eben NICHT die, deren Kopie hier absichtlich alt ist. Ohne diese
# Gegenprobe bestünde der Test auch bei einer Funktion, die alles zurückgibt.
pruefe("melder: Gegenprobe – CI-gepflegte Bestände stehen nicht drin",
       any(k in (gepflegt_bei(False) or set())
           for k in ("avaaz", "bundestag", "innnit")), False)


# ---------------------------------------------------------------------------
# Store-Übernahme Repo → Cache: die Schrumpf-Sperre (4.10.2026)
#
# Anlass: changeorg steht seit heute in BEFRISTET_LOKAL, der Rechner pflegt den
# Bestand also mit Wirkung auf die Auslieferung. Damit wird die Gegenrichtung
# gefährlich: ein abgebrochener CI-Lauf kostet dem Cache-Stand seinen
# lauf_verlauf, und nach der reinen Zeitregel gewänne ein ÄLTERER, kleinerer
# Repo-Stand. Die Satzzahl ist der robustere Beleg — sie kann nicht fehlen.
# ---------------------------------------------------------------------------
def kunst_store(n: int, zeit: str | None) -> dict:
    store = {f"s{i}": {"status": "online"} for i in range(n)}
    store["_meta"] = {"lauf_verlauf": [{"zeit": zeit}]} if zeit else {}
    return store


_JUENGER = "2026-10-04T08:00:00+00:00"
_AELTER = "2026-10-01T08:00:00+00:00"

pruefe("übernahme: jüngerer, gleich großer Repo-Stand gewinnt",
       ci_stores.entscheide(kunst_store(100, _JUENGER),
                            kunst_store(100, _AELTER)), "repo")
pruefe("übernahme: kleinerer Repo-Stand wird abgelehnt, obwohl jünger",
       ci_stores.entscheide(kunst_store(50, _JUENGER),
                            kunst_store(100, _AELTER)), "cache")
pruefe("übernahme: kleinerer Repo-Stand gegen Cache OHNE Verlauf – Cache bleibt",
       ci_stores.entscheide(kunst_store(50, _JUENGER),
                            kunst_store(100, None)), "cache")
# Gegenprobe zur Sperre: sie darf nicht einfach immer „cache" sagen.
pruefe("übernahme: größerer, jüngerer Repo-Stand kommt weiterhin durch",
       ci_stores.entscheide(kunst_store(120, _JUENGER),
                            kunst_store(100, None)), "repo")
pruefe("übernahme: älterer Repo-Stand verliert wie bisher",
       ci_stores.entscheide(kunst_store(100, _AELTER),
                            kunst_store(100, _JUENGER)), "cache")
pruefe("übernahme: schrumpft() ohne Gegenstück urteilt nicht",
       (ci_stores.schrumpft(None, kunst_store(9, None)),
        ci_stores.schrumpft(kunst_store(9, None), None)), (False, False))
# Die beiden Bestände, die lokal gepflegt werden, müssen in
# der Übernahmemenge stehen — sonst läuft der PC-Timer ins Leere.
pruefe("übernahme: genau die lokal gepflegten Bestände sind übernahmefähig",
       ci_stores.uebernahme_menge(), {"europarl", "openpetition"})

# Je Petition zählt der jüngere Stand (28.12.2026): openPetition pflegen CI und
# Rechner, und mit der ganzen Datei gingen 252 „beendet"-Vermerke verloren.
_ms = {"_meta": {"lauf_verlauf": [{"zeit": "2026-12-27T20:00:00-06:00"}]},
       "alt": {"last_checked": "2026-12-17T14:00:00-06:00"},
       "neu": {"last_checked": "2026-12-27T20:00:00-06:00"},
       "gleich": {"last_checked": "2026-12-27T08:00:00-06:00"}}
_ma = {"_meta": {"lauf_verlauf": [{"zeit": "2026-12-27T20:00:00+00:00"}]},
       "alt": {"last_checked": "2026-12-27T20:00:00+00:00", "closed": True},
       # als Text jünger, als Zeitpunkt älter
       "neu": {"last_checked": "2026-12-27T23:00:00+00:00", "closed": True},
       "gleich": {"last_checked": "2026-12-27T14:00:00+00:00", "closed": True},
       "entfernt": {"last_checked": "2026-12-27T20:00:00+00:00"},
       "dazu": {"last_checked": "2026-12-28T03:00:00+00:00"},
       "ohne_zeit": {"closed": True}}
pruefe("übernahme: nur jüngere Sätze der anderen Seite kommen dazu",
       (ci_stores.mische(_ms, _ma), sorted(k for k in _ms if k != "_meta"),
        [k for k in _ms if _ms[k].get("closed")],
        _ms["_meta"]["lauf_verlauf"][0]["zeit"]),
       (2, ["alt", "dazu", "gleich", "neu"], ["alt"],
        "2026-12-27T20:00:00-06:00"))


# ---------------------------------------------------------------------------
# 22. Ein ECHTER sprachsweep()-Lauf (5.10.2026)
# ---------------------------------------------------------------------------
# ⚠️⚠️ Warum ein ganzer Lauf und nicht nur `sweep_urteil`: die beiden Fehler
# vom 4.10.2026 saßen NEBEN der Urteilsfunktion — ein Fortschrittsversatz, der
# doppelt vorrückte, und ein `available`, das beim Speichern verlorenging. Eine
# einzeln geprüfte Formel in einem ungeprüften Aufruf ist kein Beleg: der
# doppelte Vorlauf war arithmetisch korrekt und stand nur an der falschen
# Stelle.
#
# ⚠️⚠️ Geprüft wird deshalb der FORTSCHRITT über ZWEI Läufe, nicht ein
# Zwischenwert. Seit dem 5.10.2026 gibt es keinen Versatz mehr; einzige Quelle
# der Wahrheit ist `bekannt` (Archiv + beide Bestände). Vier Kandidaten, einer
# unlesbar — Lauf 1 muss drei archivieren, und Lauf 2 darf **genau den
# unlesbaren** erneut abrufen und keinen der drei anderen. Das ist die Aussage,
# auf die es ankommt: nichts bleibt dauerhaft liegen, und nichts wird doppelt
# geholt.
# ---------------------------------------------------------------------------
_SWEEP_SEITEN = {"sde": _sweep_seite("de-DE"),
                 "sen": _sweep_seite("en-US", "US"),
                 "ses": _sweep_seite("es-419", "MX"),
                 "skaputt": "kein Feld, das wir kennen"}
_sweep_geholt: list[str] = []


class _SweepFetcher:
    def __init__(self, *a, **k):
        pass

    def get(self, url):
        slug = url.rsplit("/", 1)[-1]
        _sweep_geholt.append(slug)
        return _Antwort(_SWEEP_SEITEN.get(slug, ""))


_echt_sweep = (core.Fetcher, changeorg.alle_sitemap_slugs, changeorg.DATA_FILE,
               changeorg.EN_DATA_FILE, core.ARCHIV_DIR)
try:
    with tempfile.TemporaryDirectory() as ordner:
        o = Path(ordner)
        core.Fetcher = _SweepFetcher
        changeorg.alle_sitemap_slugs = lambda f: list(_SWEEP_SEITEN)
        changeorg.DATA_FILE = o / "changeorg_petitions.json"
        changeorg.EN_DATA_FILE = o / "changeorg_en_petitions.json"
        core.ARCHIV_DIR = o / "archiv"
        # Ausgangsbestand mit drei Feldern: zwei, die der Sweep NICHT erheben
        # kann und deshalb auch nicht einkassieren darf.
        core.save_store({}, changeorg.DATA_FILE, quiet=True,
                        extra_meta={"available": 16081,
                                    "verworfen": {"frueher": "tr/TR"},
                                    "sweep_offset": 1500})
        core.save_store({}, changeorg.EN_DATA_FILE, quiet=True)
        _args_sweep = SimpleNamespace(sprachsweep=4, delay=0)
        sweep_vorher = changeorg.DATA_FILE.read_bytes()
        changeorg.sprachsweep(_args_sweep)
        archiv_keys = core.archiv_schluessel(changeorg.PLATFORM.key)
        geholt1 = list(_sweep_geholt)
        _sweep_geholt.clear()
        changeorg.sprachsweep(_args_sweep)          # zweiter Durchgang
        geholt2 = list(_sweep_geholt)
        sweep_gleich = changeorg.DATA_FILE.read_bytes() == sweep_vorher
        sweep_meta = core.load_meta(changeorg.DATA_FILE)
        sweep_bestand = len(core.load_store(changeorg.DATA_FILE))
finally:
    (core.Fetcher, changeorg.alle_sitemap_slugs, changeorg.DATA_FILE,
     changeorg.EN_DATA_FILE, core.ARCHIV_DIR) = _echt_sweep

pruefe("sweep-lauf: die drei lesbaren Kandidaten stehen im Archiv",
       sorted(archiv_keys), ["sde", "sen", "ses"])
pruefe("sweep-lauf: Lauf 1 sieht alle vier an",
       sorted(geholt1), ["sde", "sen", "ses", "skaputt"])
# ⚠️⚠️ DER Fall. Beim alten Versatz-Code hätte Lauf 2 beim Index 4 angesetzt und
# damit NICHTS mehr gefunden — der unlesbare Kandidat wäre dauerhaft liegen
# geblieben. Zugleich die Gegenprobe gegen „holt einfach immer alles nochmal":
# die drei archivierten dürfen NICHT dabei sein.
pruefe("sweep-lauf: Lauf 2 holt NUR den unlesbaren erneut",
       geholt2, ["skaputt"])
# Bis 28.12.2026 schrieb er ihn neu und legte so täglich 55 MB ins Repo.
pruefe("sweep-lauf: der deutsche Bestand bleibt byte-gleich",
       sweep_gleich, True)
pruefe("sweep-lauf: `available` übersteht das Speichern",
       sweep_meta.get("available"), 16081)
pruefe("sweep-lauf: das Verwerfungs-Register übersteht das Speichern",
       sweep_meta.get("verworfen"), {"frueher": "tr/TR"})
# ⚠️⚠️ Gegenprobe: der Sweep darf den DEUTSCHEN Bestand nicht anfassen – seine
# Funde gehören ins Archiv, und was davon in die App kommt, ist eine offene
# Entscheidung des Nutzers (4.10.2026).
pruefe("sweep-lauf: Gegenprobe – der Bestand bleibt leer",
       sweep_bestand, 0)


# ---------------------------------------------------------------------------
# europarl: der Status-Stempel wird nur bei einer ECHTEN Änderung neu gesetzt
#
# ⚠️⚠️ Gemessen am 6.10.2026 über fünf aufeinanderfolgende Pflege-Läufe:
# `parse_detail` baute `updates` bei jedem Abruf neu, mit frischem Zeitstempel
# und fast immer demselben Text — **3.789** Satzänderungen über vier Übergänge,
# die keine Änderung waren. Gegen dieselben Läufe nachgerechnet lässt der
# Eingriff genau die **22** echten Statuswechsel durch, die eine unabhängige
# Gegenprobe dort findet (22 = 22, Rechenkontrolle).
print()
_alt_u = [{"timestamp": "2026-10-01T10:00:00", "text": "Status: Available"}]
_neu_u = [{"timestamp": "2026-10-06T07:00:00", "text": "Status: Available"}]
_and_u = [{"timestamp": "2026-10-06T07:00:00", "text": "Status: Closed"}]

_r = {"updates": list(_neu_u), "title": "T"}
europarl._status_stempel_behalten({"updates": _alt_u}, _r)
pruefe("europarl-Stempel: gleicher Text wird nicht neu gestempelt",
       "updates" in _r, False)
pruefe("europarl-Stempel: andere Felder bleiben unberührt", _r.get("title"), "T")

_r = {"updates": list(_and_u)}
europarl._status_stempel_behalten({"updates": _alt_u}, _r)
pruefe("europarl-Stempel: echter Statuswechsel kommt DURCH",
       _r.get("updates"), _and_u)

_r = {"updates": list(_neu_u)}
europarl._status_stempel_behalten(None, _r)
pruefe("europarl-Stempel: neuer Satz behält seinen Eintrag",
       _r.get("updates"), _neu_u)

# ⚠️ Ein Bestand in fremder Form darf nicht zum Absturz führen und auch nicht
# zum Weglassen — sonst verlöre ein Formwechsel still die Einträge.
_r = {"updates": list(_neu_u)}
europarl._status_stempel_behalten({"updates": ["roher string"]}, _r)
pruefe("europarl-Stempel: fremde Bestandsform lässt den Eintrag stehen",
       _r.get("updates"), _neu_u)

# ⚠️⚠️ DER TRAGENDE FALL: geprüft wird nicht die Funktion, sondern die ANNAHME
# über core.upsert — ein weggelassenes Feld behält seinen Bestandswert. Träfe
# das nicht zu, LÖSCHTE dieser Eingriff die Einträge.
_store_u = {"0603-2018": {"slug": "0603-2018", "updates": list(_alt_u),
                          "signatures_history": []}}
_r = {"updates": list(_neu_u), "title": "Petition 0603/2018"}
europarl._status_stempel_behalten(_store_u["0603-2018"], _r)
core.upsert(_store_u, "0603-2018", _r, {}, "online", "2026-10-06T07:30:00",
            "https://x/p")
pruefe("europarl-Stempel: upsert behält den Bestandswert (ALTER Stempel)",
       _store_u["0603-2018"].get("updates"), _alt_u)
pruefe("europarl-Stempel: der Titel kommt trotzdem an",
       _store_u["0603-2018"].get("title"), "Petition 0603/2018")
# Gegenprobe, damit der Fall oben nicht trivial besteht: OHNE den Eingriff
# überschreibt upsert den Stempel (= Zustand bis zum 6.10.2026).
_store_u2 = {"x": {"slug": "x", "updates": list(_alt_u),
                   "signatures_history": []}}
core.upsert(_store_u2, "x", {"updates": list(_neu_u)}, {}, "online", "t", "u")
pruefe("europarl-Stempel: Gegenprobe – ohne Eingriff wird überschrieben",
       _store_u2["x"].get("updates"), _neu_u)


# ---------------------------------------------------------------------------
# WÄCHTER: jeder Plattform-Einstiegspunkt muss felder_melden() erreichen
#
# ⚠️⚠️ Anlass (6.10.2026): **29 von 41** Einträgen riefen es nicht — nur 12
# taten es. Ohne den Aufruf bleibt die Feldernte in `_TLS.felder` stehen;
# monitor.py arbeitet alle Plattformen im SELBEN Thread ab und leert erst beim
# Melden, also erschien die Ernte beim nächsten Zweig, der überhaupt meldet.
# Das war `threefifty_en` (über das gemeinsame `_lauf` beider Sprachen), und
# dort standen dann eko-Champaign-Felder wie `csrf-param` als SEIN Befund —
# drei Wochenberichte lang, mit wachsender Zahl (3 → 6 Beschriftungen).
# Der Fehler war unsichtbar, weil nichts fehlschlug: die Meldung erschien ja,
# nur beim falschen Zweig. Genau dafür ist dieser Wächter da.
print()


def _melder_graph():
    """(direkt, graph) über alle *_scraper.py — wer ruft felder_melden?"""
    graph, direkt = {}, set()
    for datei in sorted(glob.glob(str(Path(__file__).parent / "*_scraper.py"))):
        mod = Path(datei).stem
        baum = ast.parse(Path(datei).read_text(encoding="utf-8"), datei)

        class V(ast.NodeVisitor):
            def __init__(self):
                self.stack = []

            def _n(self, n):
                if isinstance(n, ast.Attribute):
                    return n.attr
                return n.id if isinstance(n, ast.Name) else None

            def visit_FunctionDef(self, node):
                self.stack.append(f"{mod}.{node.name}")
                self.generic_visit(node)
                self.stack.pop()

            def visit_Lambda(self, node):
                self.stack.append(f"{mod}.<lambda@{node.lineno}>")
                self.generic_visit(node)
                self.stack.pop()

            def visit_Call(self, node):
                ziel = self._n(node.func)
                if self.stack:
                    graph.setdefault(self.stack[-1], set()).add(ziel)
                    if ziel == "felder_melden":
                        direkt.add(self.stack[-1])
                self.generic_visit(node)

        V().visit(baum)
    return direkt, graph


def _ohne_melder(direkt, graph):
    """Die Plattform-Schlüssel, deren Einstiegspunkt felder_melden NICHT erreicht."""
    def erreicht(start, tiefe=0, gesehen=None):
        gesehen = gesehen or set()
        if start in gesehen or tiefe > 6:
            return False
        gesehen.add(start)
        if start in direkt:
            return True
        modul = start.split(".")[0]
        return any(erreicht(f"{modul}.{z}", tiefe + 1, gesehen)
                   for z in graph.get(start, ()))

    offen = []
    for p in monitor.PLATFORMS:
        fn = p.run
        # ⚠️ Die Sprachzweige sind LAMBDAS aus einer Factory; ihr __qualname__
        # ist „…<locals>.<lambda>" und über den Namen nicht auffindbar. Erst
        # die Zeilennummer aus dem Code-Objekt macht sie adressierbar — ein
        # Prüfer, der nur nach `def <name>` sucht, meldet sie ALLE als defekt
        # (so ist mir die erste Messung um 2 Zweige entglitten).
        if "<lambda>" in fn.__qualname__:
            name = f"{fn.__module__}.<lambda@{fn.__code__.co_firstlineno}>"
        else:
            name = f"{fn.__module__}.{fn.__qualname__}"
        if not erreicht(name):
            offen.append(p.key)
    return offen


# ---------------------------------------------------------------------------
# Bedingter Ballast (Word/IE) und die monatsgenaue Startdatum-Ausnahme
#
# ⚠️⚠️ Der Ballast-Fall ist der, den CODE_DESC_TAGS per BAUART nicht fassen
# kann: die Quelle liefert `&lt;style&gt;` als TEXT, es gibt also kein
# <style>-Element zum decompose(). Drei Wochenberichte lang stand deshalb
# dieselbe Petition als Warnung „Quelltext im Petitionstext".
_roh_ballast = (
    '<div><p>&lt;!--[if gte mso 9]&gt;&lt;xml&gt; Normal 0 false '
    '&lt;/xml&gt;&lt;![endif]--&gt;&lt;!--[if gte mso 10]&gt; &lt;style&gt; '
    'table.MsoNormalTable {mso-style-name:"Table Normal";} &lt;/style&gt; '
    '&lt;![endif]--&gt;</p>'
    '<p>Remove obstructions from the 210 East Del Rosa exit.</p>'
    '<p><a href="https://example.org/x">Quelle</a></p></div>')
_sauber = core.sanitize_fragment(
    BeautifulSoup(_roh_ballast, "html.parser").div, "https://www.change.org/")
pruefe("Ballast: keine mso-Spuren mehr im Text", "mso-" in _sauber, False)
pruefe("Ballast: der Melder schlägt nicht mehr an",
       bool(core.CODE_IM_TEXT_RE.search(_sauber)), False)
# ⚠️⚠️ Die beiden tragenden Gegenproben: ein Fix, der den Inhalt mitnimmt,
# wäre schlimmer als der Befund.
pruefe("Ballast: der echte Petitionstext bleibt",
       "Remove obstructions from the 210 East Del Rosa exit." in _sauber, True)
pruefe("Ballast: der Link bleibt", "example.org/x" in _sauber, True)
pruefe("Ballast: keine leeren Absatzhüllen zurück", _sauber.count("<p></p>"), 0)
# ⚠️ BEIDE Formen: maskiert (im fertigen HTML) und unmaskiert (im aufgelösten
# Text). Dieselbe Petition trägt sie in Volltext bzw. summary verschieden —
# ein Muster für nur eine Form verfehlt die Hälfte.
pruefe("Ballast: unmaskierte Form wird auch erkannt",
       core.entferne_bedingten_ballast("<p><!--[if gte mso 9]><xml>x</xml>"
                                       "<![endif]-->Text</p>"),
       "<p>Text</p>")
for _unberuehrt in ("<p>Wenn if dann endif</p>", "<p>Bedingung: if (x) { y; }</p>",
                    "<p>Ganz normaler Text</p>", "", "<!-- Kommentar -->"):
    pruefe(f"Ballast: unberührt – {_unberuehrt[:28]!r}",
           core.entferne_bedingten_ballast(_unberuehrt), _unberuehrt)

# ---------------------------------------------------------------------------
# Die ZWEITE Schicht desselben Befunds: die Kurzfassung (12.10.2026)
#
# ⚠️⚠️ Der Fix oben machte `description_full` sauber — und genau DAS war die
# Falle. Der Melder liest description_full, die Liste in der App zeigt
# `summary`. Solange summary aus dem BAUM kam (frag.get_text()), wäre der
# Wächter verstummt, während der Nutzer den Word-Ballast weiter liest:
# entferne_bedingten_ballast() wirkt auf die serialisierte Zeichenkette, nicht
# auf den Baum. Geprüft wird am ECHTEN Pfad (changeorg.parse_detail), nicht an
# einer Nachbildung — die Nachbildung war ja nie das Problem.
_seite_ballast = (
    '{"originalLocale":{"localeCode":"en-US"},'
    '"ask":"Keeping kids safe",'
    '"signatureCount":{"displayed":107},'
    '"signatureGoal":{"displayed":200},'
    '"createdAt":"2014-07-03",'
    '"description":' + json.dumps(
        '<p>&lt;!--[if gte mso 9]&gt;&lt;xml&gt; Normal 0 false false false '
        'EN-US X-NONE X-NONE &lt;/xml&gt;&lt;![endif]--&gt;'
        '&lt;!--[if gte mso 10]&gt; &lt;style&gt; /* Style Definitions */ '
        'table.MsoNormalTable {mso-style-name:"Table Normal"; '
        'mso-tstyle-rowband-size:0;} &lt;/style&gt; &lt;![endif]--&gt;</p>'
        '<p>Remove obstructions from the 210 East Del Rosa exit.</p>'
        '<p><a href="https://example.org/x">Quelle</a></p>') + '}')
_rec_ballast = changeorg.parse_detail(
    _seite_ballast, "https://www.change.org/p/keeping-kids-safe-san-bernardino",
    "en") or {}
pruefe("Kurzfassung: der Satz wird überhaupt angenommen",
       bool(_rec_ballast.get("title")), True)
pruefe("Kurzfassung: kein Ballast mehr in summary",
       "[if" in (_rec_ballast.get("summary") or ""), False)
pruefe("Kurzfassung: keine mso-Spuren in summary",
       "mso-" in (_rec_ballast.get("summary") or ""), False)
# ⚠️⚠️ Die tragende Gegenprobe: ein Fix, der die Kurzfassung LEERT, wäre
# schlimmer als der Befund — dann stünde in der Liste gar nichts mehr.
pruefe("Kurzfassung: der echte Petitionstext steht drin",
       "Remove obstructions from the 210 East Del Rosa exit."
       in (_rec_ballast.get("summary") or ""), True)
pruefe("Kurzfassung: description_full bleibt ebenfalls sauber",
       "[if" in (_rec_ballast.get("description_full") or ""), False)
# ⚠️⚠️ MUTATIONSPROBE — ohne sie ist nicht zu unterscheiden, ob die Fälle oben
# etwas prüfen oder nur die Nachbildung bestätigen. Hier steht der ALTE Weg
# (Text aus dem Baum): er MUSS den Ballast noch tragen, sonst wären die drei
# Fälle darüber blind. Und er muss ihn als VOLLE 201 Zeichen tragen — so lang
# ist der Block, der in der App drei Wochen lang die Liste füllte.
_frag_alt = BeautifulSoup(
    changeorg._junescape(changeorg.DESC_RE.search(_seite_ballast).group(1)),
    "html.parser")
core.sanitize_fragment(_frag_alt, "https://www.change.org")
_alt_text = _frag_alt.get_text(" ", strip=True)
pruefe("Kurzfassung/Mutationsprobe: der alte Weg trug den Ballast",
       "[if" in _alt_text, True)
pruefe("Kurzfassung/Mutationsprobe: und zwar statt des Petitionstextes",
       _alt_text[:200].find("Remove obstructions"), -1)
# ⚠️ Gereinigt wird VOR dem Kürzen. Auf 200 Zeichen abgeschnitten verliert der
# letzte Block sein `<![endif]-->`, und _BALLAST_RE findet ihn dann nie mehr —
# ein Fix in der falschen Reihenfolge ließe genau diesen Rest stehen.
pruefe("Kurzfassung: Reinigen vor dem Kürzen (abgeschnittener Rest)",
       "[if" in core.entferne_bedingten_ballast(_alt_text[:200] + "…"), True)
pruefe("Kurzfassung: der Scraper leitet sie aus description_full ab",
       "description_full" in inspect.getsource(changeorg.parse_detail)
       .split('rec["summary"]')[0].rsplit("text =", 1)[-1], True)

# ⚠️⚠️ Der Vergleich „Quelle vs. Bestand", der die bundestag-Warnung einordnet.
# Gebaut am 6.10.2026, NACHDEM die Messung den Auftrag „Schwelle anheben"
# widerlegt hat: die Quelle bot als jüngstes ebenfalls 2026-08-17, der Melder
# hatte also RECHT — der Bundestag veröffentlicht seit dem 17.8. nichts Neues.
# Eine höhere Schwelle hätte diesen Befund verdeckt; stattdessen wird die
# EINORDNUNG genauer. Der Fall „Quelle ist neuer als unser Bestand" muss
# deshalb WARNUNG bleiben — das ist der einzige, der Arbeit am Code bedeutet.
def _stagniert(quelle, bestand):
    return bool(quelle and bestand and str(quelle) <= str(bestand))


pruefe("Quellvergleich: Quelle gleich alt → Quelle stagniert",
       _stagniert("2026-08-17", "2026-08-17"), True)
pruefe("Quellvergleich: Quelle älter → stagniert ebenfalls",
       _stagniert("2026-08-10", "2026-08-17"), True)
pruefe("Quellvergleich: Quelle NEUER → Warnung muss bleiben",
       _stagniert("2026-09-30", "2026-08-17"), False)
# ⚠️ Ohne das Feld (alle anderen Scraper) bleibt es beim alten Verhalten —
# ein stiller Rückfall auf „Hinweis" wäre hier das eigentliche Risiko.
pruefe("Quellvergleich: ohne Quellangabe altes Verhalten",
       [_stagniert(None, "2026-08-17"), _stagniert("2026-08-17", None)],
       [False, False])
pruefe("Quellvergleich: der Melder kennt den Zweig",
       "quell_startdatum" in inspect.getsource(core._bestandspruefung), True)
pruefe("Quellvergleich: bundestag meldet sein Quelldatum",
       "quell_startdatum" in inspect.getsource(bundestag), True)

# ---------------------------------------------------------------------------
# eko: Quelldatum über die GELISTETEN Slugs (11.11.2026)
# ⚠️⚠️ Der Kern ist die zweite Prüfung. Bei bundestag trägt die Listenseite das
# Datum, bei eko NICHT — dort heißt „kein Datum" = „die Quelle hat keins", hier
# = „wir haben es nicht gelesen". Ein aus Lücken gerechnetes Maximum wäre eine
# Untergrenze und würde die Warnung genau dann abstufen, wenn sie recht hat.
# ---------------------------------------------------------------------------
_eko_store = {
    "neu": {"start_date": "2026-10-05"},
    "alt": {"start_date": "2024-06-24"},
    "karte": {"title": "nur aus der Kampagnenkarte"},   # kein start_date
    "weg": {"start_date": "2026-11-09"},                # nicht mehr gelistet
}
pruefe("eko-Quelldatum: jüngstes der gelisteten Slugs",
       _eko._quell_startdatum(_eko_store, ["neu", "alt"]), "2026-10-05")
pruefe("eko-Quelldatum: EIN Slug ohne Datum → keine Auskunft",
       _eko._quell_startdatum(_eko_store, ["neu", "alt", "karte"]), None)
pruefe("eko-Quelldatum: gelisteter Slug fehlt im Store → keine Auskunft",
       _eko._quell_startdatum(_eko_store, ["neu", "unbekannt"]), None)
# Gegenprobe zur Blickrichtung: der Bestand ist NICHT das Angebot. Ein Satz mit
# jüngerem Datum, den die Quelle nicht mehr listet, darf nicht mitzählen —
# sonst behauptete die Auskunft ein Angebot, das es nicht gibt.
pruefe("eko-Quelldatum: nicht gelistete Sätze zählen nicht mit",
       [_eko._quell_startdatum(_eko_store, ["neu", "alt"]),
        _eko._quell_startdatum(_eko_store, ["weg"])],
       ["2026-10-05", "2026-11-09"])
pruefe("eko-Quelldatum: leere Liste → keine Auskunft",
       _eko._quell_startdatum(_eko_store, []), None)
# Und beide Zweige müssen es auch MELDEN — eine Funktion, die niemand aufruft,
# ist die Fehlerart aus dem Melder-Leck vom 6.10.2026.
pruefe("eko-Quelldatum: beide Zweige melden es",
       [inspect.getsource(_eko.run).count("lauf_meta_setzen("),
        inspect.getsource(_eko.run_en).count("lauf_meta_setzen(")], [1, 1])

_wm_wahl = ('<p>\n<!-- popins -->\n English\n</p><ul>\n<li><a href="'
            'https://action.wemove.eu/sign/x-petition-FR">Français</a></li>\n</ul>')
_wm_text = "<p>To the Commission</p><h3>Why is this important?</h3><p>Because</p>"
_wm_store = {k: {"description_full": v, "summary": "alt"} for k, v in {
    "mit": _wm_wahl + _wm_text, "ohne": _wm_text,
    "liste": "<p>Demands</p><ul><li>One</li></ul>",
    "quellen": '<p>See</p><ul><li><a href="https://example.org/a">A</a></li></ul>',
    "leer": None}.items()}
_wm_vorher = {k: dict(v) for k, v in _wm_store.items()}
pruefe("wemove: Sprachauswahl geht aus gespeicherten Texten heraus, nur dort",
       [_wm.sprachauswahl_entfernen(_wm_store), _wm_store["mit"],
        [k for k in _wm_store if _wm_store[k] != _wm_vorher[k]],
        _wm.sprachauswahl_entfernen(_wm_store)],
       [1, {"description_full": _wm_text, "summary": "To the Commission"},
        ["mit"], 0])
pruefe("wemove: beide Zweige bereinigen ihren Bestand",
       [inspect.getsource(f).count("sprachauswahl_entfernen(store)")
        for f in (_wm.run, _wm.run_sprache)], [1, 1])
pruefe("Startdatum: wemove-Zweige gelten als monatsgenau",
       [core.startdatum_monatsgenau(k)
        for k in ("wemove", "wemove_en", "wemove_pl", "wemove_es")],
       [True, True, True, True])
# ⚠️⚠️ Gegenprobe, ohne die „wemove ist ausgenommen" nichts wert wäre: die
# Ausnahme darf NICHT auf andere Plattformen übergreifen, sonst schaltet sie
# den Altersmelder breit stumm.
pruefe("Startdatum: Gegenprobe – andere Plattformen NICHT ausgenommen",
       [core.startdatum_monatsgenau(k)
        for k in ("europarl", "openpetition", "changeorg", "weact", "", None)],
       [False, False, False, False, False, False])
pruefe("Startdatum: die beiden Ausnahmearten bleiben getrennt",
       core.startdatum_monatsgenau("europarl")
       or "wemove" in core.STARTDATUM_VERFAHRENSDATUM, False)

# DRITTE Ausnahmeart (20.10.2026): Avaaz veröffentlicht kuratiert — an der
# Quelle gemessen, alle 8 angebotenen Petitionen standen schon im Bestand, und
# der „Neu"-Feed ist nicht chronologisch (Einträge von 2020–2024).
pruefe("Startdatum: avaaz-Zweige gelten als kuratiert",
       [core.startdatum_kuratiert(k)
        for k in ("avaaz", "avaaz_en", "avaaz_it", "avaaz_ja")],
       [True, True, True, True])
# ⚠️⚠️ Die tragende Gegenprobe: greift die Ausnahme über, ist der Altersmelder
# für ALLE Plattformen stumm — und das wäre schlimmer als die acht Warnungen.
pruefe("Startdatum: Gegenprobe – andere Plattformen NICHT kuratiert",
       [core.startdatum_kuratiert(k)
        for k in ("wemove", "europarl", "openpetition", "changeorg",
                  "bundestag", "weact", "", None)],
       [False] * 8)
# ⚠️ Die drei Ausnahmearten dürfen sich nicht vermischen: europarl liefert ein
# fachlich ANDERES Datum, wemove dasselbe zu GROB, avaaz ein richtiges Datum zu
# einem kuratierten Bestand. Gleiche Wirkung, verschiedene Begründung — und die
# Kachel behauptet jeweils etwas anderes.
pruefe("Startdatum: alle drei Ausnahmearten bleiben getrennt",
       [core.startdatum_kuratiert("wemove"),
        core.startdatum_monatsgenau("avaaz"),
        "avaaz" in core.STARTDATUM_VERFAHRENSDATUM],
       [False, False, False])
# ⚠️⚠️ Der Kern des Entwurfs: der neue Zweig ist eine reine UMSTUFUNG. Seine
# Bedingung MUSS die Vereinigung der beiden Warnbedingungen sein, sonst
# erfindet er Hinweise zwischen 30 und 90 Tagen, wo vorher nichts stand.
_bp = inspect.getsource(core._bestandspruefung)
pruefe("Startdatum/kuratiert: Umstufung, keine neue Meldung",
       [_bp.count("startdatum_kuratiert("),
        "neu_dazu > 0 and alter > STARTDATUM_MAX_ALTER" in _bp,
        "alter > STARTDATUM_ALT_TAGE" in _bp], [1, True, True])
pruefe("Startdatum/kuratiert: der Melder meldet als Hinweis, nicht als Warnung",
       _bp.split("startdatum_kuratiert(")[1].split("merke(")[1][:9],
       '"hinweis"')


import avaaz_scraper as _av                                       # noqa: E402

# KEINE_KAMPAGNEN schaltet die Entdeckungs-Warnung für eine Sprache ab
# (avaaz_scraper: aufgegeben=sprache in KEINE_KAMPAGNEN). 19.10.2026 kamen
# es/it/pl/pt dazu, womit 16 der 17 Sprachen stumm sind.
pruefe("Avaaz: die vier am 19.10.2026 gemessenen Sprachen sind eingetragen",
       sorted({"es", "it", "pl", "pt"} - _av.KEINE_KAMPAGNEN), [])
# ⚠️⚠️ Die eigentliche Gegenprobe: de und fr tragen nachweislich noch eigene
# Kampagnen (3 bzw. 2, gemessen 19.10.2026). Rutschen sie mit auf die Liste,
# ist der Melder für ALLE Sprachen stumm und der Ausfall des Zweigs fällt
# nirgends mehr auf — das ist der schlechteste Zustand, nicht der ruhigste.
pruefe("Avaaz: Gegenprobe – de und fr sind NICHT stummgeschaltet",
       [s in _av.KEINE_KAMPAGNEN for s in ("de", "fr")], [False, False])
# ⚠️ Ein Tippfehler („ptt") schaltet nicht stumm, sondern bleibt stille
# Totlast: die Warnung käme weiter und niemand sucht in dieser Liste.
pruefe("Avaaz: jeder Eintrag ist ein geführtes Sprachkürzel",
       sorted(_av.KEINE_KAMPAGNEN - set(_av.AVAAZ_SPRACHEN)), [])


import datetime as _wmdt                                          # noqa: E402


def _wm_stempel(tage_her: int) -> str:
    return (_wmdt.datetime.now(_wmdt.timezone.utc)
            - _wmdt.timedelta(days=tage_her)).isoformat()


def _wm_slug(stempel_iso: str, monate_zurueck: int = 0) -> str:
    """Slug, dessen Datumspräfix N Monate VOR dem Stempel liegt. Relativ
    gebaut, damit die Fälle nicht in einem späteren Monat umkippen."""
    d = _wmdt.datetime.fromisoformat(stempel_iso)
    jahr, monat = d.year, d.month - monate_zurueck
    while monat <= 0:
        jahr -= 1
        monat += 12
    return f"{jahr}-{monat:02d}-handsoffnature-petition-DE"


_wm_st = _wm_stempel(6)
# WeMove sperrte frisch angelegte Seiten 30 Tage weg und hat damit echte
# Petitionen verschluckt (19.10.2026, drei an der Quelle belegt). Kurze Frist
# nur für Seiten, die KURZ NACH IHRER ANLAGE eingeordnet wurden.
pruefe("WeMove: frisch eingeordnete Seite kommt nach 2 Tagen wieder dran",
       _wm._merk_abgelaufen(_wm_st, _wm_slug(_wm_st)), True)
# ⚠️⚠️ Die tragende Gegenprobe: ohne sie wäre die Ausnahme nicht von
# „Merkzettel abgeschaltet" zu unterscheiden — 366 der 385 Einträge sind
# dauerhaft tote Testseiten und MÜSSEN die langen 30 Tage behalten, sonst
# frisst der Zweig genau das Abrufbudget, das der Merkzettel schützen soll.
pruefe("WeMove: Gegenprobe – tote Testseite behält die 30 Tage",
       _wm._merk_abgelaufen(_wm_st, "2023-09-michal-test1-DE"), False)
pruefe("WeMove: frisch, aber Stempel erst 1 Tag alt → bleibt gesperrt",
       (lambda s: _wm._merk_abgelaufen(s, _wm_slug(s)))(_wm_stempel(1)), False)
# Blinder Fleck, bewusst in Kauf genommen: 34 der 385 Einträge haben gar kein
# Datum im Slug. Sie dürfen nicht versehentlich in die kurze Frist rutschen.
pruefe("WeMove: Slug ohne Datum behält die 30 Tage",
       [_wm._merk_abgelaufen(_wm_st, "galen-tweet-test-petition-DE"),
        _wm._merk_abgelaufen(_wm_st, "")], [False, False])
# Selbstheilung: eine Seite, die auch beim kurzen Nachschauen Platzhalter
# bleibt, wird neu gestempelt und fällt dadurch aus der kurzen Frist heraus.
pruefe("WeMove: Selbstheilung – 3 Monate nach Anlage ist nichts mehr frisch",
       _wm._frisch_eingeordnet(_wm_slug(_wm_st, 3), _wm_st), False)
pruefe("WeMove: unlesbarer Stempel gilt weiter als abgelaufen",
       [_wm._merk_abgelaufen("kaputt", "x"), _wm._merk_abgelaufen(None, "x")],
       [True, True])
pruefe("WeMove: Aufruf ohne Seitenname = altes Verhalten",
       _wm._merk_abgelaufen(_wm_st), False)

# Budget- und Abbruchwächter: seit dem 26.12.2026 gibt es nur noch EINE
# Abrufschleife (_abarbeiten) für alle sieben Zweige; geprüft wird sie unten
# im Block „WeMove: ein Zähler je Kampagne" an echten Läufen.
pruefe("WeMove: beide Einstiege nutzen dieselbe Abrufschleife",
       ["_abarbeiten(" in inspect.getsource(f) and "scrape_petition(" not in
        inspect.getsource(f) for f in (_wm.run, _wm.run_sprache)],
       [True, True])


# `core.in_github_actions()` hat am 17.9.2026 vier rohe Umgebungsabfragen
# ersetzt — und trotzdem griff eine SPÄTER hinzugekommene fünfte Fundstelle
# (monitor.vorlauf_schluessel, ::notice title=Vorlauf::) wieder am Helfer
# vorbei. Das ist still passiert: nichts wurde rot, der Helfer wurde nur
# ausgehöhlt. Nach der Umstellung am 19.10.2026 darf die Zeichenfolge genau
# EINMAL vorkommen, nämlich in der Definition selbst.
# ⚠️ Die Nadel wird ZUSAMMENGESETZT, damit diese Datei nicht ihren eigenen
# Treffer mitzählt — sonst müsste man selbsttest.py ausnehmen, und eine
# Ausnahme ist ein blinder Fleck.
# ⚠️ Der Fall ist selbstkontrollierend: findet das Muster 0 statt 1, ist es
# kaputt und nicht der Code. Deshalb steht hier die Fundstelle MIT Datei,
# nicht nur eine Summe.
_gha_nadel = 'os.environ.get("GITHUB' + '_ACTIONS")'
_gha_fund = {Path(d).name: open(d, encoding="utf-8").read().count(_gha_nadel)
             for d in sorted(glob.glob(str(Path(__file__).parent / "*.py")))}
pruefe("GITHUB_ACTIONS: genau eine rohe Abfrage, und zwar die Definition",
       {k: v for k, v in _gha_fund.items() if v},
       {"petitions_core.py": 1})
pruefe("GITHUB_ACTIONS: die Definition ist in_github_actions() selbst",
       _gha_nadel in inspect.getsource(core.in_github_actions), True)
# Gegenprobe, ohne die „1 Treffer" nichts aussagt: der Helfer wird auch
# wirklich benutzt — sonst wäre die Umstellung eine stille Abschaffung und
# „0 rohe Abfragen" hätte man auch durch Löschen des Codes erreicht.
# Untergrenze statt Festzahl: am 19.10.2026 waren es 9 in monitor.py, und
# neue Fundstellen sollen den Fall nicht rot machen — weniger als 4 wäre
# dagegen ein Rückbau.
_gha_ruf = "core.in_github" + "_actions()"
pruefe("GITHUB_ACTIONS: der Helfer wird benutzt, nicht nur definiert",
       (Path(__file__).parent / "monitor.py").read_text(
           encoding="utf-8").count(_gha_ruf) >= 4, True)


_direkt, _graph = _melder_graph()
pruefe("Melder-Wächter: JEDER Einstiegspunkt erreicht felder_melden()",
       _ohne_melder(_direkt, _graph), [])
pruefe("Melder-Wächter: alle 41 Plattform-Einträge geprüft",
       len(monitor.PLATFORMS), 41)
# ⚠️⚠️ Gegenprobe — ohne sie wäre „0 offen" nicht von „Prüfer blind" zu
# unterscheiden: wird EINE Meldestelle entfernt, müssen genau ihre Zweige
# auffallen. avaaz_scraper.run_sprache trägt 18 (en + 17 Sprachen).
pruefe("Melder-Wächter: Gegenprobe – entfernte Meldestelle fällt auf",
       len(_ohne_melder(_direkt - {"avaaz_scraper.run_sprache"}, _graph)), 18)


# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# eko run(): fremdsprachige Kampagnen einordnen, Verlust offen lassen (9.11.26)
# ---------------------------------------------------------------------------
# Die deutsche Uebersicht listet auch globale (englische) Kampagnen mit. Deren
# Detailseite weist sich per <html lang> bzw. props.language selbst als
# fremdsprachig aus und kommt als "skip" zurueck — stand damit im Nenner, aber
# in keinem Topf. Am ausgelieferten Manifest gemessen (9.11.2026): eko
# `offen = 17`, und alle 17 Beispiele waren englische Slugs.
# ⚠️⚠️ NICHT nach der Karten-Heuristik `card["german"]` aussortiert: die Karten
# tragen vielfach `title=None`, `_looks_german` sieht dann keinen Text und
# urteilt per Vorgabe "nicht deutsch" — vier so eingestufte Slugs stehen mit
# DEUTSCHEN Titeln im Bestand. Das Negativ der Heuristik heisst "keine Daten".
# Geprueft am ECHTEN run() ueber mehrere Laeufe: nur so ist sichtbar, dass ein
# per entferne_skip geloeschter Satz im NAECHSTEN Lauf als "neu" durch dieselbe
# Schleife laeuft und ohne das Register eingeordnet wuerde (Verlust unsichtbar).
_EKO_KARTEN = {"gesunde_aktion": {"german": True, "title": "Gesunde Aktion"},
               "verlorene_aktion": {"german": True, "title": "Verlorene"},
               "english-campaign": {"german": False, "title": None}}


def _eko_folge(laeufe: list[dict], vorbestand: dict | None = None) -> list:
    """Mehrere eko-Laeufe auf DEMSELBEN Wegwerf-Bestand.
    Rueckgabe: je Lauf (bilanz, register)."""
    echt = (core.Fetcher, _eko.discover_slugs, _eko.scrape_petition,
            _eko.DATA_FILE, dashboard.write_list_html)
    core.Fetcher = lambda *a, **k: None
    dashboard.write_list_html = lambda *a, **k: None
    jetzt: dict = {}
    # ⚠️ Die Entdeckung liefert in JEDEM Lauf alle drei Karten — sonst waere
    # der Kernfall nicht pruefbar: ein geloeschter Satz muss im naechsten Lauf
    # wieder auf der Uebersicht stehen und als "neu" durch die Schleife laufen.
    _eko.discover_slugs = lambda f, *a, **k: {s: dict(c)
                                              for s, c in _EKO_KARTEN.items()}

    def _scrape(fetcher, slug, *a, **k):
        # Vorgabe "skip" = Detailseite nicht lesbar; der Plan nennt nur, was
        # in diesem Lauf online ist.
        st = jetzt.get(slug, "skip")
        rec = {"title": f"Titel {slug}", "signatures": 5} if st == "online" \
            else None
        return st, rec

    _eko.scrape_petition = _scrape
    args = SimpleNamespace(delay=0, limit=0, no_recheck=False,
                           min_interval_hours=0)
    raus = []
    try:
        with tempfile.TemporaryDirectory() as ordner:
            _eko.DATA_FILE = Path(ordner) / "eko_petitions.json"
            if vorbestand:
                core.save_store(dict(vorbestand), _eko.DATA_FILE, quiet=True)
            for lauf in laeufe:
                jetzt.clear()
                jetzt.update(lauf)
                core._TLS.platform = "eko"
                core._TLS.meta_vorher = core._UNGELESEN   # neuer Lauf
                _eko.run(args)
                meta = core.load_meta(_eko.DATA_FILE)
                raus.append(((meta.get("bilanz") or {}),
                             meta.get(core.PER_SKIP_ENTFERNT) or {}))
    finally:
        (core.Fetcher, _eko.discover_slugs, _eko.scrape_petition,
         _eko.DATA_FILE, dashboard.write_list_html) = echt
    return raus


# ---------------------------------------------------------------------------
# eko run_en(): bekannte Saetze werden nachgeprueft (11.11.2026)
# ---------------------------------------------------------------------------
# Bis heute hatte run_en NUR die Schleife ueber die Kampagnenliste. Alles, was
# die Liste verlassen hatte, war damit per Bauart unerreichbar: am
# ausgelieferten Bestand gezaehlt trugen 33 von 66 englischen Saetzen weder
# Startdatum noch Unterschriftenstand (Notdatensaetze aus der Checkpoint-Zeit),
# kein einziger stand noch in der Liste — und alle 33 Detailseiten antworteten
# `online` MIT Datum und Zaehler. Der deutsche Zwilling hatte 0 von 57.
# ⚠️⚠️ Geprueft wird am ECHTEN run_en, nicht am Quelltext: die Eigenschaft ist
# "der eingefrorene Satz wird geheilt", nicht "das Wort kommt vor".
def _eko_en_lauf(vorbestand: dict, gelistet: dict, antwort, n: int = 1,
                 **argv) -> dict:
    """n run_en-Laeufe auf DEMSELBEN Wegwerf-Bestand. Rueckgabe: Store danach.
    ⚠️ n > 1 ist noetig, wo core.OFFLINE_CONFIRMATIONS greift: ein einzelner
    Fehlschlag kippt einen Satz absichtlich NICHT auf offline."""
    echt = (core.Fetcher, _eko.discover_en_slugs, _eko.scrape_petition,
            _eko.EN_DATA_FILE, dashboard.write_list_html)
    core.Fetcher = lambda *a, **k: None
    dashboard.write_list_html = lambda *a, **k: None
    _eko.discover_en_slugs = lambda f, *a, **k: {s: dict(c)
                                                 for s, c in gelistet.items()}
    _eko.scrape_petition = antwort
    args = SimpleNamespace(**{"delay": 0, "limit": 0, "no_recheck": False,
                              "min_interval_hours": 0, **argv})
    try:
        with tempfile.TemporaryDirectory() as ordner:
            _eko.EN_DATA_FILE = Path(ordner) / "eko_en_petitions.json"
            core.save_store(dict(vorbestand), _eko.EN_DATA_FILE, quiet=True)
            for _ in range(n):
                core._TLS.platform = "eko_en"
                core._TLS.meta_vorher = core._UNGELESEN   # neuer Lauf
                _eko.run_en(args)
            return core.load_store(_eko.EN_DATA_FILE)
    finally:
        (core.Fetcher, _eko.discover_en_slugs, _eko.scrape_petition,
         _eko.EN_DATA_FILE, dashboard.write_list_html) = echt


def _eko_satz(slug: str) -> dict:
    return {"slug": slug, "url": f"https://actions.eko.org/a/{slug}",
            "title": f"Titel {slug}", "status": "online", "signatures": 5,
            "first_seen": "2026-01-01T00:00:00+00:00",
            "last_checked": "2026-01-01T00:00:00+00:00"}


print()
print("eko run(): fremdsprachige Kampagnen einordnen")
_EKO_VOR = {"gesunde_aktion": _eko_satz("gesunde_aktion"),
            "verlorene_aktion": _eko_satz("verlorene_aktion")}
_el = _eko_folge([{"gesunde_aktion": "online"}, {"gesunde_aktion": "online"}],
                 vorbestand=_EKO_VOR)
pruefe("eko run(): englische Kampagne eingeordnet, Verlust offen",
       (_el[0][0].get("verworfen"), _el[0][0].get("offen"),
        _el[0][0].get("im_bestand")), (1, 1, 1))
pruefe("eko run(): der geloeschte Slug steht im Register",
       list(_el[0][1]), ["verlorene_aktion"])
# ⚠️⚠️ DER Fall: im zweiten Lauf ist derselbe Slug kein bekannter mehr, sondern
# neue Arbeit. Ohne das Register wuerde er hier eingeordnet und der Verlust
# verschwaende aus dem Rueckstand.
pruefe("eko run(): Lauf 2 — Verlust bleibt OFFEN, nicht verworfen",
       (_el[1][0].get("offen"), _el[1][0].get("offene_beispiele"),
        _el[1][0].get("verworfen")), (1, ["verlorene_aktion"], 1))
# Gegenprobe, dass der Fall ueberhaupt unterscheidet: ohne Vorbestand war der
# Slug nie im Bestand, also ist er schlicht aussortiert.
_eg = _eko_folge([{"gesunde_aktion": "online"}])
pruefe("eko run(): Gegenprobe — nie im Bestand ⇒ eingeordnet, 0 offen",
       (_eg[0][0].get("verworfen"), _eg[0][0].get("offen")), (2, 0))
# Selbstheilung: wird die Seite wieder lesbar, faellt der Registereintrag weg.
_es = _eko_folge([{"gesunde_aktion": "online"},
                  {"gesunde_aktion": "online", "verlorene_aktion": "online"}],
                 vorbestand=_EKO_VOR)
pruefe("eko run(): Selbstheilung — Registereintrag weg, Satz wieder im Bestand",
       (list(_es[1][1]), _es[1][0].get("im_bestand"), _es[1][0].get("offen")),
       ([], 2, 0))
pruefe("eko run(): Mengengleichung geht in allen Laeufen auf",
       [b.get("fehler") for b, _r in (*_el, *_eg, *_es)], [None] * 5)


print()
print("eko run_en(): bekannte Saetze nachpruefen")
# Der eingefrorene Notdatensatz: im Bestand, aber NICHT mehr gelistet, ohne
# Startdatum und ohne Zaehler — genau die 33 aus der Messung.
_EN_STUMPF = {"slug": "weg-von-der-liste",
              "url": "https://actions.eko.org/a/weg-von-der-liste",
              "title": "Nur aus der Kampagnenkarte", "status": "online",
              "first_seen": "2026-01-01T00:00:00+00:00",
              "last_checked": "2026-01-01T00:00:00+00:00"}
_EN_VOR = {"weg-von-der-liste": dict(_EN_STUMPF)}
_EN_LISTE = {"noch-gelistet": {"title": "Noch gelistet"}}


def _en_voll(fetcher, slug, *a, **k):
    return "online", {"title": f"Titel {slug}", "signatures": 4711,
                      "start_date": "2026-07-06"}


_en = _eko_en_lauf(_EN_VOR, _EN_LISTE, _en_voll)
pruefe("eko run_en(): nicht gelisteter Satz wird GEHEILT",
       (_en["weg-von-der-liste"].get("start_date"),
        _en["weg-von-der-liste"].get("signatures")), ("2026-07-06", 4711))
# ⚠️⚠️ Gegenprobe, ohne die der Test nichts wert waere: mit --no-recheck muss
# derselbe Satz UNVERAENDERT bleiben. Sonst koennte die Heilung auch aus der
# Hauptschleife stammen, und der Test wuerde nicht die Nachpruefung messen.
_en_ohne = _eko_en_lauf(_EN_VOR, _EN_LISTE, _en_voll, no_recheck=True)
pruefe("eko run_en(): Gegenprobe – ohne Nachpruefung bleibt er stumpf",
       (_en_ohne["weg-von-der-liste"].get("start_date"),
        _en_ohne["weg-von-der-liste"].get("signatures")), (None, None))
# Bei gesperrter Detailseite darf ein Notdatensatz den Satz nicht ueberschreiben
# und auch nicht verschwinden — der englische Zweig hat keinen Loeschpfad.
_en_err = _eko_en_lauf(_EN_VOR, _EN_LISTE,
                       lambda f, s, *a, **k: ("error", None))
_en_skip = _eko_en_lauf(_EN_VOR, _EN_LISTE,
                        lambda f, s, *a, **k: ("skip", None))
pruefe("eko run_en(): bei error/skip bleibt der Satz erhalten",
       [("weg-von-der-liste" in _en_err, _en_err["weg-von-der-liste"]["title"]),
        ("weg-von-der-liste" in _en_skip,
         _en_skip["weg-von-der-liste"]["title"])],
       [(True, "Nur aus der Kampagnenkarte")] * 2)
# Die zweite Folge der Luecke: Offline-Gehen wurde nie bemerkt. ⚠️⚠️ Geprueft
# ueber ZWEI Laeufe, weil core.OFFLINE_CONFIRMATIONS = 2 absichtlich bremst
# ("nicht beim ersten Fehlschlag abschalten"). Der Einzellauf gehoert als
# Gegenprobe dazu — sonst pruefte dieser Fall die Bremse mit und man koennte
# ihr Versagen nicht von fehlender Erkennung unterscheiden.
_en_off1 = _eko_en_lauf(_EN_VOR, _EN_LISTE,
                        lambda f, s, *a, **k: ("offline", {"title": "T"}))
_en_off2 = _eko_en_lauf(_EN_VOR, _EN_LISTE,
                        lambda f, s, *a, **k: ("offline", {"title": "T"}), n=2)
pruefe("eko run_en(): Offline erst nach zwei Laeufen (Bremse + Erkennung)",
       [_en_off1["weg-von-der-liste"].get("status"),
        _en_off2["weg-von-der-liste"].get("status")], ["online", "offline"])

# ---------------------------------------------------------------------------
# 26.12.2026: foodwatch-Dubletten, Bundestag-Fristende, Avaaz-Kampagnentitel
# ---------------------------------------------------------------------------
def _fw_seite(kanon: str, zahl: int) -> str:
    return (f'<html><head><link rel="canonical" href="{kanon}"></head><body>'
            f'<h1>Titel</h1><span id="form-counter">{zahl}</span></body></html>')


_FW_NL = "https://www.foodwatch.org/nl/doe-mee/doe-mee-aan-online-acties/"
pruefe("foodwatch: Canonical mit Parametern/Fragment → saubere Adresse",
       [_fw.parse_detail(_fw_seite(_FW_NL + "actie-a" + z, 5), _FW_NL + "actie-a",
                         _fw.ZWEIGE["nl"]["detail"])["url"]
        for z in ("", "?gad_campaignid=1&cHash=ab", "#form")],
       [_FW_NL + "actie-a"] * 3)


def _fw_satz(key: str, tag: int, zahl: int, reihe: list) -> dict:
    return {"slug": key, "title": key, "url": _FW_NL + key, "status": "online",
            "signatures": zahl, "first_seen": f"2026-10-{tag - 5:02d}T08:00:00+00:00",
            "last_checked": f"2026-10-{tag:02d}T08:00:00+00:00",
            "signatures_history": [
                {"checked_at": f"2026-10-{t:02d}T08:00:00+00:00", "count": n}
                for t, n in reihe]}


def _fw_alt() -> dict:
    return {k: _fw_satz(k, *w) for k, w in {
        # Der saubere Satz ist hier der ÄLTERE: sein Zähler darf nicht gewinnen.
        "actie-a": (10, 100, [(5, 90), (10, 100)]),
        "actie-a?bot_detected=1&cHash=x": (20, 130, [(7, 95), (20, 130)]),
        "actie-a?gad_campaignid=2&cHash=y": (15, 120, [(15, 120)]),
        # Nur Varianten, kein sauberer Schlüssel.
        "actie-b?gad_campaignid=2&cHash=z": (12, 7, [(12, 7)]),
        "actie-c": (12, 9, [(12, 9)])}.items()}


_fwd = _fw_alt()
pruefe("foodwatch Dubletten: Zahl der weggefallenen Sätze und Schlüssel",
       (_fw.dubletten_zusammenfuehren(_fwd), sorted(_fwd)),
       (2, ["actie-a", "actie-b", "actie-c"]))
pruefe("foodwatch Dubletten: jüngster Zähler, älteste Sichtung, volle Reihe",
       (_fwd["actie-a"]["signatures"], _fwd["actie-a"]["first_seen"][:10],
        [e["count"] for e in _fwd["actie-a"]["signatures_history"]],
        _fwd["actie-a"]["slug"], _fwd["actie-a"]["url"]),
       (130, "2026-10-05", [90, 95, 100, 120, 130], "actie-a", _FW_NL + "actie-a"))
pruefe("foodwatch Dubletten: nur eine Variante → umbenannt, Satz bleibt",
       (_fwd["actie-b"]["signatures"], _fwd["actie-b"]["url"]),
       (7, _FW_NL + "actie-b"))
_fwd1 = json.dumps(_fwd, sort_keys=True)
pruefe("foodwatch Dubletten: zweiter Durchlauf ändert nichts",
       (_fw.dubletten_zusammenfuehren(_fwd),
        json.dumps(_fwd, sort_keys=True) == _fwd1), (0, True))


def _fw_zweig_laeufe(kanon_zusaetze: list[str]) -> list:
    """run_zweig('nl') auf einem Wegwerf-Bestand; je Lauf (Schlüssel, Befunde)."""
    echt = (core.Fetcher, _fw._zweig_dateien, dashboard.write_list_html)
    stand = []
    try:
        with tempfile.TemporaryDirectory() as ordner:
            datei = Path(ordner) / "foodwatch_nl_petitions.json"
            core.save_store(_fw_alt(), datei, quiet=False)
            _fw._zweig_dateien = lambda lang: (datei, Path(ordner) / "x.html")
            dashboard.write_list_html = lambda *a, **k: None
            for zusatz in kanon_zusaetze:
                def get(url, _z=zusatz):
                    if url in _fw.ZWEIGE["nl"]["liste"]:
                        text = "".join(
                            f'<a href="/nl/doe-mee/doe-mee-aan-online-acties/{s}">x</a>'
                            for s in ("actie-a", "actie-b", "actie-c"))
                    else:
                        text = _fw_seite(url + _z, 500)
                    return SimpleNamespace(status_code=200, ok=True, text=text)
                core.Fetcher = lambda *a, _g=get, **k: SimpleNamespace(get=_g)
                core.set_progress_platform("foodwatch_nl")
                _fw.run_zweig(SimpleNamespace(delay=0), "nl")
                stand.append((sorted(core.load_store(datei)),
                              [b["thema"] for b in
                               core.load_meta(datei).get("befunde") or []
                               if "eingebrochen" in b["thema"]]))
    finally:
        core.Fetcher, _fw._zweig_dateien, dashboard.write_list_html = echt
        core.set_progress_platform(None)
    return stand


# Zustand nach ZWEI Läufen, beide mit verschmutzter Canonical: ohne den Fix
# entstünde je Parametersatz wieder ein eigener Satz.
pruefe("foodwatch run_zweig: zwei Läufe, bereinigt und stabil",
       _fw_zweig_laeufe(["?gad_campaignid=9&cHash=n", "?bot_detected=1&cHash=m"]),
       [(["actie-a", "actie-b", "actie-c"], [])] * 2)


def _bt_lauf(deadline: str | None, antwort: str = "online",
             budget: bool = False, laeuft: bool = False,
             seite: tuple | None = None, vor: float = 0, laeufe: int = 1) -> tuple:
    """run() mit EINEM nicht mehr gelisteten, vor `vor` Stunden geprüften Satz.
    `seite` = (HTTP-Status, HTML) läuft durch das echte scrape_petition.
    Rückgabe: (Abrufe, closed, phase)."""
    echt = (core.Fetcher, bundestag.discover_slugs, bundestag.scrape_petition,
            bundestag.DATA_FILE, dashboard.write_list_html, core.budget_erschoepft)
    abrufe = []

    def scrape(f, pid, url):
        abrufe.append(pid)
        if seite:
            return echt[2](SimpleNamespace(get=lambda u: SimpleNamespace(
                status_code=seite[0], ok=seite[0] < 400, text=seite[1])), pid, url)
        rec = {"signatures": 5,
               **({"phase": "mitzeichnung"} if laeuft else {"closed": True})}
        return antwort, (rec if antwort == "online" else None)

    satz = {"slug": "1", "title": "T", "url": "https://example.invalid/1",
            "status": "online", "phase": "mitzeichnung", "closed": False,
            "signatures": 5, "signatures_history": [],
            "last_checked": core.now_iso()}
    if deadline:
        satz["deadline"] = deadline
    try:
        with tempfile.TemporaryDirectory() as ordner:
            bundestag.DATA_FILE = Path(ordner) / "bundestag_petitions.json"
            core.save_store({"1": satz}, bundestag.DATA_FILE, quiet=True)
            core.Fetcher = lambda *a, **k: None
            dashboard.write_list_html = lambda *a, **k: None
            core.budget_erschoepft = lambda *a, **k: budget
            bundestag.discover_slugs = lambda *a, **k: {}
            bundestag.scrape_petition = scrape
            for _ in range(laeufe):
                st = core.load_store(bundestag.DATA_FILE)
                st["1"]["last_checked"] = (
                    _wmdt.datetime.now().astimezone()
                    - _wmdt.timedelta(hours=vor)).isoformat(timespec="seconds")
                core.save_store(st, bundestag.DATA_FILE, quiet=True)
                bundestag.run(SimpleNamespace(
                    delay=0, limit=0, no_recheck=False, force=False,
                    min_interval_hours=core.DEFAULT_MIN_INTERVAL_HOURS,
                    backfill=False, backfill_batch=0))
            r = core.load_store(bundestag.DATA_FILE)["1"]
            return len(abrufe), r.get("closed"), r.get("phase")
    finally:
        (core.Fetcher, bundestag.discover_slugs, bundestag.scrape_petition,
         bundestag.DATA_FILE, dashboard.write_list_html, core.budget_erschoepft) = echt


_BT_HEUTE = datetime.now(ZoneInfo("Europe/Berlin")).date()   # wie der Crawler
_BT_GESTERN = (_BT_HEUTE - timedelta(days=1)).isoformat()
_BT_OFFEN = (0, False, "mitzeichnung")
pruefe("bundestag: Frist vorbei → trotz frischer Prüfung sofort beendet",
       _bt_lauf(_BT_GESTERN), (1, True, "beendet"))
pruefe("bundestag: Frist heute, künftig, fehlend oder unlesbar → wie bisher",
       [_bt_lauf(d) for d in (_BT_HEUTE.isoformat(),
                              (_BT_HEUTE + timedelta(days=9)).isoformat(),
                              None, "unbekannt")], [_BT_OFFEN] * 4)
pruefe("bundestag: Abruffehler ist kein Ende, Zeitbudget sticht weiter",
       [_bt_lauf(_BT_GESTERN, "error"), _bt_lauf(_BT_GESTERN, budget=True)],
       [(1, False, "mitzeichnung"), _BT_OFFEN])


def _alters_meldung(key: str, saetze: list[dict]) -> str:
    """Ausgabe von melde_veraltete_unterschriften() über EINE Kunst-Plattform."""
    echt = (monitor.PLATFORMS, core.load_store, core.in_github_actions)
    puffer = io.StringIO()
    try:
        monitor.PLATFORMS = [SimpleNamespace(key=key, name=key, is_live=True,
                                             data_file=None)]
        core.load_store = lambda *a, **k: {str(i): r for i, r in enumerate(saetze)}
        core.in_github_actions = lambda: True
        with contextlib.redirect_stdout(puffer):
            monitor.melde_veraltete_unterschriften()
    finally:
        monitor.PLATFORMS, core.load_store, core.in_github_actions = echt
    return puffer.getvalue()


_ALT = "2026-01-01T00:00:00+00:00"
_zu = [{"closed": True, "last_checked": _ALT}] * 90
_auf = [{"closed": False, "last_checked": core.now_iso()}] * 10
_auf_alt = [{"closed": False, "last_checked": _ALT}] * 5
_WARN = "::warning title=Unterschriftenzahlen veralten"
pruefe("Unterschriften-Alter: beendete bundestag-Sätze zählen nicht",
       _WARN in _alters_meldung("bundestag", _zu + _auf), False)
pruefe("Unterschriften-Alter: Positivkontrolle – offene veraltete melden weiter",
       "bundestag: 5 von 15 " in _alters_meldung("bundestag", _zu + _auf + _auf_alt),
       True)
_geteilt = [{"last_checked": _ALT, "signatures_von": {"checked_at": t}}
            for t in (core.now_iso(), _ALT)]
pruefe("Unterschriften-Alter: übernommene WeMove-Zahl verdeckt keinen Ausfall",
       [_WARN in _alters_meldung("wemove_pl", [g] * 10) for g in _geteilt],
       [True, True])
pruefe("Unterschriften-Alter: foodwatch prüft Beendete nach → zählt sie mit",
       _WARN in _alters_meldung("foodwatch", _zu + _auf), True)


def _av_titel(h1: str, teilen: str, titel: str) -> str:
    oben = f"<h1>{h1}</h1>" if h1 else ""
    return _av.parse_campaign(
        f'<html><head><title>Avaaz - {titel}</title></head><body>{oben}'
        f'<div id="social_container"><div class="content-mid"><h1>{teilen}</h1>'
        f'</div></div></body></html>',
        "https://secure.avaaz.org/campaign/it/x/")["title"]


# Die Beschriftungen stehen absichtlich NICHT in _GENERIC_H1.
pruefe("Avaaz: Überschrift der Teilen-Sektion ist nie der Titel",
       [_av_titel("", t, "Echter Titel")
        for t in ("Spargi la voce", "友達に伝えよう！", "Рассказать друзьям")],
       ["Echter Titel"] * 3)
pruefe("Avaaz: Gegenprobe – ein echtes h1 gewinnt weiter gegen <title>",
       _av_titel("Titel im h1", "Spargi la voce", "Seitentitel"), "Titel im h1")


def _av_check(sprache: str, uebersicht: str, status: int = 200) -> bool:
    def get(url):
        liste = "community_petitions" in url
        return SimpleNamespace(status_code=status if liste else 200,
                               ok=(status if liste else 200) < 400,
                               text=uebersicht if liste else "")
    return _av.check_sprache(SimpleNamespace(get=get), sprache)[0]


_AV_LEER = '<a href="/community_petitions/%s/start_a_petition/">+</a>'
pruefe("Avaaz-Check: leeres ms ist bekannt, leeres id bleibt ein Fehler",
       [_av_check("ms", _AV_LEER % "ms"), _av_check("id", _AV_LEER % "id"),
        _av_check("ms", _AV_LEER % "ms", 503)], [True, False, False])
pruefe("Avaaz-Check: Sperrseite, Fehlerseite und HTTP 202 sind kein leeres ms",
       [_av_check("ms", "Checking your browser"),
        _av_check("ms", "Database error"),
        _av_check("ms", _AV_LEER % "ms", 202)], [False] * 3)
pruefe("Avaaz: nach dem Teilen-h1 kommt <title>, kein späteres h1",
       _av.parse_campaign(
           '<html><head><title>Avaaz - Echter Titel</title></head><body>'
           '<div id="social_container"><h1>Spargi la voce</h1></div>'
           '<h1>Grazie!</h1></body></html>',
           "https://secure.avaaz.org/campaign/it/x/")["title"], "Echter Titel")


def _fw_zwei(a: tuple, b: tuple) -> dict:
    """Zwei Sätze (Schlüssel, Adresse, Zähler) mit gleichem Prüfzeitpunkt."""
    st = {k: dict(_fw_satz(k, 10, n, [(10, n)]), url=u) for k, u, n in (a, b)}
    _fw.dubletten_zusammenfuehren(st)
    return st


pruefe("foodwatch Dubletten: gleicher Pfadrest, andere Adresse → zwei Sätze",
       [len(_fw_zwei(("foo", _FW_NL + "foo", 1),
                     ("foo?x=1", "https://www.foodwatch.org/nl/b/foo?x=1", 2))),
        len(_fw_zwei(("asp", _FW_NL + "asp", 1),
                     ("at/asp", _FW_NL + "asp", 2)))], [2, 2])
_fwz = _fw_zwei(("y", _FW_NL + "y", 5), ("b&cHash=1", _FW_NL + "y?u=a/b&cHash=1", 7))
pruefe("foodwatch Dubletten: Schrägstrich im Parameter, Gleichstand → höherer Zähler",
       (sorted(_fwz), _fwz["y"]["signatures"]), (["y"], 7))
_fwz = _fw_zwei(("y", _FW_NL + "y", 5), ("y?a=1", None, 7))
pruefe("foodwatch Dubletten: Adresse kommt notfalls vom älteren Satz",
       (sorted(_fwz), _fwz["y"]["url"]), (["y"], _FW_NL + "y"))
_fwz = _fw_zwei(("e", _FW_NL + "e?a=1", 5), ("n?a=1", _FW_NL + "n?a=1", 7))
pruefe("foodwatch Dubletten: Einzelsatz bekommt saubere Adresse, Umbenennung ihre Spur",
       (_fwz["e"]["url"], _fwz["n"]["merged_slugs"]), (_FW_NL + "e", ["n?a=1"]))


def _bt_seite(status: str, frist: str) -> str:
    return (f"<dl><dt>Status</dt><dd>{status}</dd><dt>Mitzeichnungsfrist</dt>"
            f"<dd>{frist}</dd></dl><p>Beginn der Mitzeichnungsfrist.</p>")


pruefe("bundestag: Detailseite trennt laufend von abgelaufen",
       [[bundestag.parse_detail(_bt_seite(*w), "u").get(f)
         for f in ("phase", "closed", "deadline")]
        for w in (("in der Mitzeichnung", "29.12.2026"),
                  ("in der Prüfung", "24.12.2026"))],
       [["mitzeichnung", False, "2026-12-29"], [None, True, None]])
pruefe("bundestag: Liste unvollständig, Seite sagt „läuft“ → bleibt offen",
       _bt_lauf(_BT_GESTERN, laeuft=True), (1, False, "mitzeichnung"))
_BT_KUENFTIG = (_BT_HEUTE + timedelta(days=9)).isoformat()
_BT_WARTUNG = (200, "<h1>Wartungsarbeiten</h1><p>Status in der Wartung.</p>")
pruefe("bundestag: Wartungsseite, 202 oder einmal 404 vor Fristende → bleibt offen",
       [_bt_lauf(_BT_KUENFTIG, seite=s, vor=100)
        for s in (_BT_WARTUNG, (202, ""), (404, ""))],
       [(1, False, "mitzeichnung")] * 3)
pruefe("bundestag: zweimal 404 in Folge → beendet",
       _bt_lauf(_BT_KUENFTIG, seite=(404, ""), vor=100, laeufe=2),
       (2, True, "beendet"))
pruefe("bundestag: Seite nennt ein Ende vor der Frist → beendet",
       [_bt_lauf(_BT_KUENFTIG, seite=(200, _bt_seite(s, "24.12.2026")), vor=100)
        for s in ("in der Prüfung", "Abgeschlossen")], [(1, True, "beendet")] * 2)
pruefe("bundestag: Frist vorbei → Wartungsseite und 404 beenden, 202 nicht",
       [_bt_lauf(_BT_GESTERN, seite=s) for s in (_BT_WARTUNG, (404, ""), (202, ""))],
       [(1, True, "beendet")] * 2 + [(1, False, "mitzeichnung")])
_fwz = _fw_zwei(("petitie?id=1", _FW_NL + "petitie?id=1&cHash=a", 10),
                ("petitie?id=2", _FW_NL + "petitie?id=2", 900))
pruefe("foodwatch Dubletten: verschiedene Seitennummer → zwei Petitionen",
       [(k, _fwz[k]["url"][-12:], _fwz[k]["signatures"]) for k in sorted(_fwz)],
       [("petitie?id=1", "petitie?id=1", 10), ("petitie?id=2", "petitie?id=2", 900)])
pruefe("foodwatch: Seitennummern bleiben, Werbeparameter mit „id“ nicht",
       [_fw._ohne_parameter("u?" + p) for p in (
           "cHash=1&tx_x%5Buid%5D=7", "tx_x[petition]=3#a", "gad_campaignid=1",
           "utm_id=4&f%5B2%5D=9", "fbclid=1&mtm_cid=2&mc_eid=3", "")],
       ["u?tx_x%5Buid%5D=7", "u?tx_x[petition]=3", "u", "u", "u", "u"])
_fwz = {k: _fw_satz(k, t, 5, [(t, 5)]) for k, t in (("q", 10), ("q?cHash=1", 12))}
_fwz["q"]["updates"] = [{"timestamp": "2026-10-01", "text": "alt"}]
_fwz["q?cHash=1"]["updates"] = [{"timestamp": "2026-11-01", "text": "neu"}]
_fw.dubletten_zusammenfuehren(_fwz)
pruefe("foodwatch Dubletten: Neuigkeiten beider Sätze bleiben",
       [e["text"] for e in _fwz["q"]["updates"]], ["alt", "neu"])

# ---------------------------------------------------------------------------
# EU-Parlament je Jahrgang, openPetition-Liste, innn.it-Seitengröße (26.12.2026)
# ---------------------------------------------------------------------------
import innnit_scraper as _a_in                                    # noqa: E402


@contextlib.contextmanager
def _a_ersetzt(*paare):
    """[(Modul, Name, Ersatz)] setzen und auf jeden Fall zurücksetzen."""
    echt = [(m, n, getattr(m, n)) for m, n, _ in paare]
    try:
        for m, n, wert in paare:
            setattr(m, n, wert)
        yield
    finally:
        for m, n, wert in echt:
            setattr(m, n, wert)
        core.set_progress_platform(None)


def _a_args(**kw) -> SimpleNamespace:
    return SimpleNamespace(**{**dict(
        delay=0, limit=0, no_recheck=False, force=False, backfill=False,
        min_interval_hours=core.DEFAULT_MIN_INTERVAL_HOURS, backfill_batch=0), **kw})


def _a_antwort(text: str, status: int = 200) -> SimpleNamespace:
    return SimpleNamespace(status_code=status, ok=status < 400, text=text)


def _a_themen() -> list[str]:
    return [b["thema"] for b in core.BEFUNDE.get("selbsttest", [])]


def _a_eu(bestand: dict, ausfall=(), doppelt=(), gesamt=None, ohne_zaehler=False,
          erster=None, auswahl=()):
    """discover_slugs gegen eine nachgebaute Suche: bestand = {Jahr: Anzahl};
    erster = Zähler nur beim ersten Abruf, auswahl = Jahre im Auswahlfeld."""
    gesehen: list[str] = []

    def get(url, **k):
        jahr = europarl.re.search(r"[?&]years=(\d+)", url)
        size = int(europarl.re.search(r"pageSize=(\d+)", url).group(1))
        if jahr and int(jahr.group(1)) in ausfall:
            return _a_antwort("challenge", 202)
        jahre = [int(jahr.group(1))] if jahr else sorted(bestand, reverse=True)
        nr = [(n, j) for j in jahre for n in range(1, bestand.get(j, 0) + 1)]
        nr += [(1, j) for j in jahre if j in doppelt]
        zahl = len(nr) if jahr or gesamt is None else gesamt
        if erster is not None and not gesehen:
            zahl = erster
        gesehen.append(url)
        return _a_antwort(
            "".join(f'<option value="{j}">{j}</option>' for j in auswahl)
            + ("" if ohne_zaehler else f"<h3>Suchergebnisse {zahl}</h3>")
            + "".join(f'<a href="?petitionNumber={n:04d}%252F{j}">'
                      f'<span class="petition_title">P</span></a>'
                      for n, j in nr[:min(size, 1000)]))
    core.set_progress_platform("selbsttest")
    core.BEFUNDE.pop("selbsttest", None)
    d = europarl.discover_slugs(SimpleNamespace(get=get))
    core.set_progress_platform(None)
    return len(d), _a_themen()


_A_EU_LUECKE = ["Europarl: Entdeckung unvollständig"]
_A_JAHR = date.today().year
print()
print("EU-Parlament: Entdeckung je Jahrgang mit Zählerabgleich")
pruefe("alle Jahrgänge über dem 1000er-Deckel der Gesamtsuche → vollständig, still",
       _a_eu({_A_JAHR: 700, 2020: 500, 2013: 400}), (1600, []))
pruefe("ein Jahrgang fällt aus → Rest bleibt, Meldung",
       _a_eu({_A_JAHR: 60, 2020: 40}, ausfall=(2020,)), (60, _A_EU_LUECKE))
pruefe("Jahrgang jenseits des Deckels → Meldung statt stiller Obergrenze",
       _a_eu({_A_JAHR: 1200}), (1000, _A_EU_LUECKE))
pruefe("Quelle zählt mehr als alle Jahrgänge zusammen → Meldung",
       _a_eu({_A_JAHR: 60}, gesamt=100), (60, _A_EU_LUECKE))
pruefe("doppelt geführte Petition ist keine Lücke",
       _a_eu({_A_JAHR: 60, 2024: 20, 2023: 5, 2022: 5, 2021: 5},
             doppelt=(2024, 2023, 2022, 2021)), (95, []))
pruefe("eine einzige fehlende Petition → Meldung",
       _a_eu({_A_JAHR: 60}, gesamt=61), (60, _A_EU_LUECKE))
pruefe("während der Suche fällt eine weg oder kommt eine dazu → still",
       [_a_eu({_A_JAHR: 60}, erster=n) for n in (61, 59)], [(60, [])] * 2)
pruefe("Jahrgang, den nur das Auswahlfeld nennt → wird mitgesucht",
       _a_eu({_A_JAHR: 60, 2009: 5}, auswahl=(2009, _A_JAHR)), (65, []))
pruefe("Zähler verschwunden → Meldung",
       _a_eu({_A_JAHR: 60}, ohne_zaehler=True), (60, _A_EU_LUECKE))


def _a_eu_lauf(neue: int, budget_leer: bool) -> tuple:
    """run(): ein bekannter, nicht mehr gelisteter Satz und `neue` neue."""
    with tempfile.TemporaryDirectory() as ordner:
        datei = Path(ordner) / "europarl_petitions.json"
        core.save_store({"0001-2020": {
            "slug": "0001-2020", "title": "T", "url": "https://example.invalid/1",
            "status": "online", "country": "Germany", "signatures_history": [],
            "last_checked": core.now_iso()}}, datei, quiet=True)
        with _a_ersetzt(
                (europarl, "DATA_FILE", datei),
                (core, "Fetcher", lambda *a, **k: None),
                (dashboard, "write_list_html", lambda *a, **k: None),
                (core, "budget_erschoepft", lambda *a, **k: budget_leer),
                (europarl, "discover_slugs", lambda f: {
                    f"{n:04d}-2026": {} for n in range(1, neue + 1)}),
                (europarl, "scrape_petition", lambda f, s, v=None: (
                    "online", {"title": s, "country": "Switzerland"}))):
            europarl.run(_a_args())
            st = core.load_store(datei)
    alt = st["0001-2020"]
    return (len(st) - 1, alt["status"], alt.get("offline_misses"), alt["country"],
            st["0001-2026"]["country"])


pruefe("run(): nicht gelistet heißt nicht offline, Land kommt von der Detailseite",
       _a_eu_lauf(60, False), (60, "online", None, "Germany", "Switzerland"))
pruefe("run(): Zeitbudget leer → Sockel neuer Petitionen, Rest im nächsten Lauf",
       _a_eu_lauf(60, True)[0], 50)


def _a_op_karte(slug, zahl="172", zusatz="<span>Unterschriften</span>",
                rechts='<strong title="Mittwoch, 31. März 2027">94 Tage</strong>'
                       "<span>verbleibend</span>") -> str:
    return (f'<div class="module-petition-summary"><a href="/petition/online/{slug}">'
            f'x</a><div class="box-bottom-left"><strong>{zahl}</strong>{zusatz}</div>'
            f'<div class="box-bottom-right">{rechts}</div></div>')


def _a_op_seite(leiste: str, zahl: str = "172") -> str:
    return (f'<h1>T</h1><div class="progress-box">{zahl} Unterschriften</div>'
            f'<div class="module-petition-status-bar">{leiste}</div>')


print()
print("openPetition: Liste, Sammlungsstand, Startdatum")
pruefe("Karte: Zahl mit Partnern, ohne Zusatz, unbekannter Zusatz, letzter Tag",
       list(openpetition._listenkarten(
           _a_op_karte("a", "436.590", '<span title="über Partner">(+40.952)</span>')
           + _a_op_karte("b")
           + _a_op_karte("c", "50", "<span>(+3) offline</span>")
           + _a_op_karte("d", "1", "<span>Unterschrift</span>",
                         '<strong title="Sonntag, 27. Dezember 2026">letzter Tag'
                         "</strong>")
           + _a_op_karte("e", "228", rechts='<strong title="Donnerstag, 24. '
                         'Dezember 2026">24.12.2026</strong><span>beendet</span>')
       ).values()),
       [{"signatures": 477542, "deadline": "2027-03-31"},
        {"signatures": 172, "deadline": "2027-03-31"},
        {"deadline": "2027-03-31"},
        {"signatures": 1, "deadline": "2026-12-27"},
        {"signatures": 228}])
pruefe("Detailseite: laufend, beendet, eingereicht, Erfolg, unbekannt",
       [openpetition.parse_detail(_a_op_seite(l), "u").get("closed") for l in (
           "Gestartet Juli 2026 Sammlung noch 5 Tage Einreichung Dialog",
           "Gestartet Mai 2026 Sammlung beendet Einreichung vorbereiten Dialog",
           "Gestartet April 2025 Sammlung beendet Eingereicht am 04.12.2026",
           "Gestartet 16.12.2026 Sammlung beendet Eingereicht Dialog Erfolg",
           "Wartung")], [False, True, True, True, None])


def _a_op_lauf(satz: dict, karten: str | None, leiste: str | None,
               laeufe: int = 1, zahl: str = "172", weitere: dict | None = None,
               grenze: int | None = None) -> tuple:
    """run() gegen eine nachgebaute Seite. karten=None: Liste fällt aus;
    leiste=None: Detailseite fällt aus. Gibt (Detailabrufe, Satz) zurück."""
    abrufe = []

    def get(url, **k):
        if "/petitionen" in url:
            if karten is None:
                return None
            return _a_antwort(karten)
        if url.endswith("/a"):
            abrufe.append(url)
        return None if leiste is None else _a_antwort(_a_op_seite(leiste, zahl))

    voll = {"slug": "a", "title": "T", "url": "https://www.openpetition.de/x",
            "status": "online", "signatures": 100, "last_checked": _a_vor(30),
            "signatures_history": [{"checked_at": _a_vor(30), "count": 100}], **satz}
    with tempfile.TemporaryDirectory() as ordner:
        datei = Path(ordner) / "openpetition_petitions.json"
        core.save_store({**{k: {**voll, "slug": k, **s}
                            for k, s in (weitere or {}).items()},
                         "a": voll}, datei, quiet=True)
        with _a_ersetzt(
                (openpetition, "DATA_FILE", datei),
                (openpetition, "WIDERSPRUCH_MAX",
                 grenze or openpetition.WIDERSPRUCH_MAX),
                (core, "Fetcher", lambda *a, **k: SimpleNamespace(get=get)),
                (dashboard, "write_list_html", lambda *a, **k: None)):
            for _ in range(laeufe):
                openpetition.run(_a_args())
            return len(abrufe), core.load_store(datei)["a"]


def _a_vor(stunden: float) -> str:
    return (_wmdt.datetime.now().astimezone()
            - _wmdt.timedelta(hours=stunden)).isoformat(timespec="seconds")


def _a_felder(ergebnis: tuple, *felder) -> tuple:
    n, r = ergebnis
    return (n, *(r.get(f) for f in felder))


_A_LAEUFT, _A_ENDE = "Sammlung noch 5 Tage", "Sammlung beendet Eingereicht"
_a_erg = _a_op_lauf({}, _a_op_karte("a"), None)
pruefe("gelistet: Zahl und Enddatum ohne Detailabruf, last_checked bleibt alt",
       (*_a_felder(_a_erg, "signatures", "deadline"),
        len(_a_erg[1]["signatures_history"]),
        _a_erg[1]["last_checked"] < _a_vor(29)), (0, 172, "2027-03-31", 2, True))
pruefe("gelistet: jüngster Messpunkt ist frisch → kein weiterer am selben Tag",
       _a_felder(_a_op_lauf({"signatures_history": [
           {"checked_at": _a_vor(2), "count": 100}]}, _a_op_karte("a"), None),
           "signatures"), (0, 100))
pruefe("nicht mehr gelistet, Seite sagt beendet → closed, künftiges Enddatum weg",
       _a_felder(_a_op_lauf({"deadline": "2099-01-01"}, _a_op_karte("b"), _A_ENDE),
                 "closed", "deadline", "status")[1:], (True, None, "online"))
pruefe("nicht gelistet, Seite sagt läuft → bleibt offen",
       _a_op_lauf({}, _a_op_karte("b"), _A_LAEUFT)[1]["closed"], False)
pruefe("nicht gelistet, Detailseite fällt aus → keine Aussage",
       _a_felder(_a_op_lauf({}, _a_op_karte("b"), None), "closed", "status")[1:],
       (None, "online"))
pruefe("Liste fällt ganz aus → nichts vorgezogen, nichts geändert",
       _a_felder(_a_op_lauf({}, None, _A_ENDE), "closed", "signatures"),
       (0, None, 100))
pruefe("wieder geöffnet und gelistet → kehrt zurück",
       _a_felder(_a_op_lauf({"closed": True}, _a_op_karte("a"), _A_LAEUFT),
                 "closed", "deadline"), (1, False, "2027-03-31"))
pruefe("beendet und nicht gelistet → normaler Abstand, kein Vorziehen",
       _a_op_lauf({"closed": True}, _a_op_karte("b"), _A_ENDE)[0], 0)
pruefe("beendet, Abstand abgelaufen → wird weiter nachgeprüft",
       _a_op_lauf({"closed": True, "last_checked": _a_vor(24 * 15)},
                  _a_op_karte("b"), _A_ENDE)[1]["last_checked"] > _a_vor(1), True)
_a_zwei = _a_op_lauf({}, _a_op_karte("a"), _A_LAEUFT, laeufe=2)
pruefe("zweiter Lauf direkt danach ändert die Zeitreihe nicht",
       (_a_zwei[0], [e["count"] for e in _a_zwei[1]["signatures_history"]]),
       (0, [100, 172]))


_a_erg = _a_op_lauf({"last_checked": _a_vor(24 * 15)}, _a_op_karte("a"),
                    _A_LAEUFT, zahl="175")
pruefe("Liste und Detailseite uneins → ein Messpunkt, die Detailseite gilt",
       ([e["count"] for e in _a_erg[1]["signatures_history"]],
        _a_erg[1]["signatures"]), ([100, 175], 175))
pruefe("beendete und verschwundene Sätze: keine Zahl aus der Liste",
       [_a_op_lauf({f: w, "last_checked": _a_vor(2)}, _a_op_karte("a"), None)[1]
        ["signatures"] for f, w in (("closed", True), ("status", "offline"))],
       [100, 100])
_a_drei = {f"n{i}": {"last_checked": _a_vor(26)} for i in range(3)}
pruefe("Grenze je Lauf: am längsten Ungeprüfte zuerst, der Rest wartet",
       [_a_op_lauf({"last_checked": _a_vor(h)}, _a_op_karte("b"), _A_ENDE,
                   weitere=_a_drei, grenze=2)[0] for h in (50, 25)], [1, 0])


def _a_op_neu(karte: str, leiste: str) -> dict:
    """Ein in diesem Lauf erst entdeckter Satz."""
    netz = SimpleNamespace(get=lambda url, **k: _a_antwort(
        karte if "/petitionen" in url else _a_op_seite(leiste)))
    with tempfile.TemporaryDirectory() as ordner:
        datei = Path(ordner) / "openpetition_petitions.json"
        with _a_ersetzt((openpetition, "DATA_FILE", datei),
                        (core, "Fetcher", lambda *a, **k: netz),
                        (dashboard, "write_list_html", lambda *a, **k: None)):
            openpetition.run(_a_args())
            return core.load_store(datei)["a"]


pruefe("neuer Satz: Enddatum von der Karte, bei beendeter Sammlung kein künftiges",
       [_a_op_neu(_a_op_karte("a", rechts='<strong title="Mittwoch, 31. März 2099">'
                              "9 Tage</strong>"), l).get("deadline")
        for l in (_A_LAEUFT, _A_ENDE)], ["2099-03-31", None])


def _a_op_befund(karten: str) -> int:
    core.set_progress_platform("selbsttest")
    core.BEFUNDE.pop("selbsttest", None)
    openpetition.discover_slugs(SimpleNamespace(get=lambda u: _a_antwort(karten)))
    n = sum("Listenkarten" in t for t in _a_themen())
    core.set_progress_platform(None)
    return n


pruefe("Karten ohne lesbare Zahl → Befund, lesbare → still",
       [_a_op_befund(_a_op_karte("a", z) + _a_op_karte("b", z))
        for z in ("viele", "172")], [1, 0])


def _a_op_start(alt: str | None, leiste: str) -> str | None:
    return _a_op_lauf({"start_date": alt, "last_checked": _a_vor(24 * 15)},
                      _a_op_karte("a"), leiste + " " + _A_LAEUFT)[1].get("start_date")


pruefe("Startdatum: Tag bleibt bei gleicher Monatsangabe, sonst gilt die Seite",
       [_a_op_start("2026-09-11", "Gestartet September 2026"),
        _a_op_start("2026-09-11", "Gestartet Oktober 2026"),
        _a_op_start("2026-09-01", "Gestartet 11.09.2026"),
        _a_op_start(None, "Gestartet September 2026")],
       ["2026-09-11", "2026-10-01", "2026-09-11", "2026-09-01"])


def _a_innnit(bestand: int, ab_seite: int = 0, deckel: int = 10 ** 6,
              gesamt: bool = True) -> tuple:
    """run() gegen eine nachgebaute API; ab_seite: ab dort HTTP 500."""
    abrufe = []

    def get(url, **k):
        if "/api/" not in url:
            return None
        abrufe.append(url)
        if ab_seite and len(abrufe) >= ab_seite:
            return _a_antwort("", 500)
        limit, ab = (int(_a_in.re.search(rf"{n}=(\d+)", url).group(1))
                     for n in ("limit", "offset"))
        daten = [{"name": f"p{i}"} for i in range(bestand)]
        return _a_antwort(json.dumps({
            "data": daten[ab:ab + min(limit, deckel)],
            "meta": {"totalCount": bestand} if gesamt else {}}))

    with tempfile.TemporaryDirectory() as ordner:
        with _a_ersetzt(
                (_a_in, "DATA_FILE", Path(ordner) / "innnit_petitions.json"),
                (_a_in, "record_from_signable", lambda sig: {"title": sig["name"]}),
                (core, "Fetcher", lambda *a, **k: SimpleNamespace(get=get)),
                (dashboard, "write_list_html", lambda *a, **k: None)):
            core.set_progress_platform("selbsttest")
            core.BEFUNDE.pop("selbsttest", None)
            _a_in.run(_a_args())
            n = len(core.load_store(_a_in.DATA_FILE))
            themen = [b["thema"] for b in
                      core.load_meta(_a_in.DATA_FILE).get("befunde") or []]
    return n, len(abrufe), sum(t.startswith("Entdeckung") for t in themen)


print()
print("innn.it: Seitengröße 500 und Abbruch mittendrin")
pruefe("vollständig: 2.422 in 5 Abrufen, still", _a_innnit(2422), (2422, 5, 0))
pruefe("Abbruch nach Seite 1, 2 und 4 → jedes Mal gemeldet",
       [_a_innnit(2422, ab_seite=s) for s in (2, 3, 5)],
       [(500, 2, 1), (1000, 3, 1), (2000, 5, 1)])
pruefe("Abbruch nach Seite 1 und 2 ohne Gesamtzahl → auch gemeldet",
       [_a_innnit(2422, ab_seite=s, gesamt=False)[2] for s in (2, 3)], [1, 1])
pruefe("Abbruch auf der letzten, fast leeren Seite → gemeldet",
       [_a_innnit(2520, ab_seite=6), _a_innnit(2520, ab_seite=5, gesamt=False)],
       [(2500, 6, 1), (2000, 5, 1)])
pruefe("ohne Gesamtzahl bis zur leeren Seite → vollständig, still",
       _a_innnit(2520, gesamt=False), (2520, 7, 0))
pruefe("API deckelt die Seitengröße auf 100 → trotzdem nichts übersprungen",
       _a_innnit(2422, deckel=100), (2422, 25, 0))

# ---------------------------------------------------------------------------
# 26.12.2026: WeAct über Kategorie-JSON, Ekō durchgeblättert, 350.org Regionen
# ---------------------------------------------------------------------------
class _b_Netz:
    """Antwortet aus {Adresse: Text | (Status, Text)}; alles andere ist 404."""

    def __init__(self, seiten, sonst=(404, "")):
        self.seiten, self.sonst, self.abrufe = seiten, sonst, []

    def __call__(self, *a, **k):       # steht im Lauf für core.Fetcher
        return self

    def get(self, url, timeout=None):
        self.abrufe.append(url)
        a = self.seiten.get(url, self.sonst)
        if a is None:
            return None
        status, text = a if isinstance(a, tuple) else (200, a)
        return SimpleNamespace(status_code=status, text=text, url=url,
                               ok=200 <= status < 400)


def _b_lauf(modul, attribut, funktion, netz, bestand, **arg) -> dict:
    """Ein echter Lauf gegen das Kunstnetz; Rückgabe: Bestand danach."""
    echt = (core.Fetcher, getattr(modul, attribut), dashboard.write_list_html)
    core._TLS.platform = "selbsttest"
    try:
        with tempfile.TemporaryDirectory() as ordner:
            core.Fetcher = netz
            dashboard.write_list_html = lambda *a, **k: None
            setattr(modul, attribut, Path(ordner) / "b.json")
            core.save_store(json.loads(json.dumps(bestand)),
                            getattr(modul, attribut), quiet=True)
            args = SimpleNamespace(**{**dict(delay=0, limit=0, force=False,
                                   no_recheck=False, min_interval_hours=72),
                                   **arg})
            with contextlib.redirect_stdout(io.StringIO()):
                funktion(args)
            return core.load_store(getattr(modul, attribut))
    finally:
        core.Fetcher, alt, dashboard.write_list_html = echt
        setattr(modul, attribut, alt)


_B_WA = "https://weact.campact.de"


def _b_pet(slug, **k):
    return {"slug": slug, "creator_name": "Muster\u2800", "signature_count": 7,
            "created_at": "2026-07-01T22:30:00Z", "ended": False,
            "admin_status": "good", **k}


def _b_json(liste, seiten=1):
    return json.dumps({"total_pages": seiten, "results": liste})


def _b_html(*slugs):
    return "".join(f'<cmpr-card href="/petitions/{s}"></cmpr-card>'
                   for s in slugs)


def _b_wa(seiten, kats=("a",)):
    netz = _b_Netz(seiten)
    return _wa.discover_slugs(netz, list(kats)), netz


# Seite 2 von „b" enthält nur Bekanntes, Seite 3 wieder Neues — genau daran
# brach die alte Entdeckung ab (36 von 411 im Klimaschutz).
_b_seiten = {f"{_B_WA}/categories/a.json?page=1": _b_json([_b_pet("p1"), _b_pet("p2")]),
             f"{_B_WA}/categories/b.json?page=1": _b_json([_b_pet("p3")], 3),
             f"{_B_WA}/categories/b.json?page=2": _b_json([_b_pet("p1"), _b_pet("p2")], 3),
             f"{_B_WA}/categories/b.json?page=3": _b_json([_b_pet("p4")], 3)}
_b_f, _b_n = _b_wa(_b_seiten, "ab")
pruefe("weact JSON: Seite ohne Neues beendet die Kategorie nicht",
       (sorted(_b_f), len(_b_n.abrufe)), (["p1", "p2", "p3", "p4"], 7))
pruefe("weact JSON: Datum in Ortszeit, Zähler, Name ohne Füllzeichen",
       [_b_f["p1"][k] for k in ("start_date", "signatures", "started_by")],
       ["2026-07-02T00:30:00+02:00", 7, "Muster"])
_b_h = {f"{_B_WA}/categories/a": _b_html("p1", "p2"),
        f"{_B_WA}/categories/b": _b_html("p1", "p2"),
        f"{_B_WA}/categories/b?cpage=2": _b_html("p9"),
        f"{_B_WA}/categories/b?cpage=3": _b_html("p9")}
pruefe("weact HTML-Ersatz: endet erst, wenn die KATEGORIE nichts Neues zeigt",
       sorted(_b_wa(_b_h, "ab")[0]), ["p1", "p2", "p9"])
for _b_name, _b_antw in (("kein JSON", "<html>"), ("Challenge 202", (202, "{}")),
                         ("Netzfehler", None), ("Format fremd", '{"results": 3}'),
                         ("Einträge fremd", _b_json([{"id": 1}])),
                         ("leer", _b_json([], 0)),
                         ("Seite 2 fehlt", _b_json([_b_pet("p1")], 2)),
                         ("Liste statt Objekt", "[1]")):
    pruefe(f"weact: {_b_name} → HTML-Seiten",
           sorted(_b_wa({**_b_h, f"{_B_WA}/categories/a.json?page=1": _b_antw})[0]),
           ["p1", "p2"])
_b_f, _b_n = _b_wa({f"{_B_WA}/categories/a.json?page={i}":
                    _b_json([_b_pet("p1")], 999) for i in range(1, 99)})
pruefe("weact JSON: wirkungsloses Blättern läuft nicht endlos",
       (sorted(_b_f), len(_b_n.abrufe)), (["p1"], 6))
pruefe("weact JSON: nach zwei Ausfällen in Folge nur noch HTML",
       sum(".json" in u for u in _b_wa({}, "abcdef")[1].abrufe), 2)
pruefe("weact JSON: kaputte Felder werfen nicht",
       [_wa._json_eintrag(_b_pet("p1", created_at=w, creator_name=3))[1]["start_date"]
        for w in (None, "x", 5, "2026-07-01", "2099-01-01T00:00:00Z")], [None] * 5)
pruefe("weact JSON: fremder Slug wird nicht übernommen",
       [_wa._json_eintrag(_b_pet(s)) for s in ("../x", "search", "", 4)], [None] * 4)

_b_det = ('<link rel="canonical" href="' + _B_WA + '/petitions/%s">'
          '<meta property="og:title" content="T"><script>'
          '&quot;signatureFormHidden&quot;:%s</script>')
_B_KAT = "".join(f'<cmpr-tag href="/categories/{k}">K</cmpr-tag>' for k in "a")


def _b_wa_lauf(liste, details, bestand, **arg):
    netz = _b_Netz({f"{_B_WA}/": _B_KAT,
                    f"{_B_WA}/categories/a.json?page=1": _b_json(liste),
                    **{f"{_B_WA}/petitions/{s}": t for s, t in details.items()}})
    return _b_lauf(_wa, "DATA_FILE", _wa.run, netz, bestand, **arg), netz


def _b_satz(slug, **k):
    return {"slug": slug, "url": f"{_B_WA}/petitions/{slug}", "title": "T",
            "status": "online", "first_seen": "2026-01-01T00:00:00+01:00",
            "last_checked": core.now_iso(), "signatures_history": [], **k}


_b_alt = {"p1": _b_satz("p1"), "p2": _b_satz("p2", start_date="2020-01-01")}
_b_l = [_b_pet("p1", ended=True), _b_pet("p2", ended=True), _b_pet("p3")]
_b_d = {"p1": _b_det % ("p1", "true"), "p2": _b_det % ("p2", "false"),
        "p3": _b_det % ("p3", "false")}
_b_s, _b_n = _b_wa_lauf(_b_l, _b_d, _b_alt)
pruefe("weact Lauf: Datum ergänzt, vorhandenes bleibt, Neuzugang datiert",
       [str(_b_s[s].get("start_date"))[:10] for s in ("p1", "p2", "p3")],
       ["2026-07-02", "2020-01-01", "2026-07-02"])
pruefe("weact Lauf: beendet nur ohne Formular, nicht schon wegen `ended`",
       [_b_s[s].get("closed") for s in ("p1", "p2", "p3")], [True, None, None])
_b_s2, _ = _b_wa_lauf(_b_l, {**_b_d, "p1": _b_det % ("p1", "false")},
                      {**_b_s, "p1": {**_b_s["p1"], "detail_checked": "2026-01-01"}})
pruefe("weact Lauf: wieder geöffnet → nicht mehr beendet; zweiter Lauf stabil",
       (_b_s2["p1"].get("closed"), sorted(_b_s2), _b_s2["p3"]["start_date"]),
       (False, ["p1", "p2", "p3"], _b_s["p3"]["start_date"]))
_b_x = {s: _b_d[s] for s in ("p1", "p3")}      # p2 gelistet, Seite aber 404
_b_o1, _ = _b_wa_lauf(_b_l, _b_x, _b_alt)
# Nur die Liste, ohne Detailprüfung. Ohne no_recheck prüfte der Lauf p2 ein
# zweites Mal, sobald zwischen beiden Läufen die Sekunde umsprang (`detail_checked
# != ts`): am 28.12.2026 war der Prüflauf deshalb zufällig rot.
_b_o3, _ = _b_wa_lauf(_b_l, _b_x, _b_o1, no_recheck=True)
pruefe("weact Lauf: die Liste löscht den Verdacht nicht",
       _b_o3["p2"].get("offline_misses"), 1)
_b_o2, _ = _b_wa_lauf(_b_l, _b_x, {**_b_o1, "p2": {**_b_o1["p2"],
                                   "last_checked": "2026-01-01T00:00:00+01:00"}})
pruefe("weact Lauf: gelistet, aber Seite weg → nach zwei Prüfungen offline",
       (_b_o1["p2"]["status"], _b_o1["p2"].get("offline_misses"),
        _b_o2["p2"]["status"]), ("online", 1, "offline"))
_b_g, _ = _b_wa_lauf([_b_pet("p1"), _b_pet("p4", admin_status="inappropriate"),
                      _b_pet("p5", admin_status="neuartig")],
                     {**_b_d, "p4": _b_det % ("p4", "false"),
                      "p5": _b_det % ("p5", "false")}, _b_alt)
pruefe("weact Lauf: gesperrte nicht aufgenommen, unbekannter Zustand schon",
       ("p4" in _b_g, "p5" in _b_g), (False, True))
_b_viele = {f"q{i}": _b_satz(f"q{i}") for i in range(60)}
_b_v, _b_n = _b_wa_lauf([_b_pet(s) for s in _b_viele],
                        {s: _b_det % (s, "false") for s in _b_viele}, _b_viele)
pruefe("weact Lauf: Detailprüfung gelisteter Petitionen ist gedeckelt",
       sum(bool(r.get("detail_checked")) for r in _b_v.values()),
       _wa.DETAIL_JE_LAUF)
_b_e, _b_n = _b_wa_lauf([_b_pet(s) for s in _b_viele], {
    s: (500, "") for s in _b_viele}, _b_viele)
pruefe("weact Lauf: Detailseiten gestört → nichts offline, Prüfung bricht ab",
       ({r["status"] for r in _b_e.values()},
        sum("/petitions/q" in u and ".json" not in u for u in _b_n.abrufe)),
       ({"online"}, 5))

_B_DE, _B_EN = "https://eko.org/de/campaigns", "https://eko.org/en/campaigns"


def _b_karten(*slugs):
    return "".join(
        f'<div data-block="campaign-card"><img alt="Stoppt die {s} und wir">'
        f'<a href="https://actions.eko.org/a/{s}">Los</a></div>' for s in slugs)


_b_menue = ('<a href="https://actions.eko.org/a/kopf-link">x</a><script>'
            + "".join('{\\"url\\":\\"https://action.eko.org/a/%s?source=h\\"}' % s
                      for s in ("m-petition", "m-spende", "m-weg", "k1", "spende"))
            + "</script>")
_b_de = {_B_DE: _b_menue + _b_karten("k1", "k2"),
         _B_DE + "/page/2": _b_menue + _b_karten("k3"), _B_DE + "/page/3": _b_menue}
_b_n = _b_Netz(_b_de)
pruefe("eko de: blättert bis zur leeren Seite, ohne Menü und ohne Suche",
       (sorted(_eko.discover_slugs(_b_n)), len(_b_n.abrufe)), (["k1", "k2", "k3"], 3))
for _b_name, _b_s2 in (("Seite 2 mit Fehler", (500, "")),
                       ("Seite 2 gleich Seite 1", _b_de[_B_DE])):
    _b_n = _b_Netz({**_b_de, _B_DE + "/page/2": _b_s2,
                    _B_DE + "?query=klima": _b_karten("k3", "k4")})
    pruefe(f"eko de: {_b_name} → Suchbegriffe springen ein",
           sorted(_eko.discover_slugs(_b_n)), ["k1", "k2", "k3", "k4"])
pruefe("eko de: gar keine Karten → Auffangmuster nimmt die Links",
       sorted(_eko.discover_slugs(_b_Netz({_B_DE: _b_menue}))),
       ["k1", "kopf-link", "m-petition", "m-spende", "m-weg"])
_b_n = _b_Netz({}, sonst=None)
pruefe("eko de: Quelle weg → ein Abruf, nichts gefunden",
       (_eko.discover_slugs(_b_n), len(_b_n.abrufe)), ({}, 1))


def _b_next(titel, spende, sprache="en"):
    props = {"title": titel, "language": sprache, "action_count": 9,
             "created_at": "2026-01-02", "fundraiser": {"form": []},
             "tags": [{"name": "*Fundraiser" if spende else "*Petition"}]}
    if not spende:
        props["petition"] = {"form": []}
    return ('<script id="__NEXT_DATA__" type="application/json">'
            + json.dumps({"props": {"pageProps": props}}) + "</script>")


_B_A = "https://actions.eko.org/a/"
_b_en = {_B_EN: _b_menue + _b_karten("k1"), _B_EN + "/page/2": _b_menue,
         _B_A + "k1": _b_next("K", False), _B_A + "m-petition": _b_next("M", False),
         _B_A + "m-spende": _b_next("S", True),
         _B_A + "m-weg": "<title>Ekō</title>"}     # toter Slug → Startseite
_b_s = _b_lauf(_eko, "EN_DATA_FILE", _eko.run_en, _b_Netz(_b_en), {})
pruefe("eko en: Menü-Petition aufgenommen, Spende und toter Slug nicht",
       sorted(_b_s), ["k1", "m-petition"])
_b_s2 = _b_lauf(_eko, "EN_DATA_FILE", _eko.run_en, _b_Netz(_b_en), _b_s, force=True)
pruefe("eko en: zweiter Lauf stabil", sorted(_b_s2), sorted(_b_s))
_b_s = _b_lauf(_eko, "EN_DATA_FILE", _eko.run_en,
               _b_Netz({k: v for k, v in _b_en.items() if _B_A not in k},
                       sonst=(429, "")), {})
pruefe("eko en: Seiten gesperrt → Karte als Ersatz, Menü-Aktion bleibt draußen",
       sorted(_b_s), ["k1"])
_b_s = _b_lauf(_eko, "EN_DATA_FILE", _eko.run_en, _b_Netz(_b_en),
               {"m-spende": {**_eko_satz("m-spende"), "last_checked": "2026-01-01"}})
pruefe("eko en: Spendenaufruf im Bestand bleibt unangetastet",
       _b_s.get("m-spende", {}).get("status"), "online")
core.BEFUNDE.pop("selbsttest", None)
core._TLS.platform = "selbsttest"
_eko.discover_en_slugs(_b_Netz({_B_EN: _b_menue + '{"url":"https://action.eko.org'
                                '/a/x1?a"}{"url":"https://action.eko.org/a/x2?a"}'}))
pruefe("eko en: Menü verdeckt den Ausfall der Karten nicht",
       any(b["thema"].startswith("Entdeckung") for b in
           core.BEFUNDE.get("selbsttest", [])), True)


def _b_tf(titel, nr, text=""):
    return {str(nr): {"url": f"https://act.350.org/cms/view_by_page_id/{nr}",
                      "title": titel, "description": text}}


_b_n = _b_Netz({
    _tf._api_url(_tf.TIME_FILTERS[0], "Region: Africa", _tf.EN_LANG_CODE):
        json.dumps(_b_tf("Demand funding for people in Africa", 20725)),
    _tf._api_url(_tf.TIME_FILTERS[0], "Region: Latin America", _tf.EN_LANG_CODE):
        json.dumps({**_b_tf("Protejamos la Amazonía del colonialismo", 12395,
                            "¡Que los bancos del Norte dejen de financiar!"),
                    **_b_tf("Rio de Janeiro: stop the drilling now", 5)})})
pruefe("threefifty en: weitere Regionen, spanische Aktion bleibt draußen",
       (sorted(_tf.discover(_b_n, _tf.EN_LANG_CODE)), len(_b_n.abrufe)),
       (["20725", "5"], 12))
_b_n = _b_Netz({})
_tf.discover(_b_n)
pruefe("threefifty de: unverändert sechs Abfragen", len(_b_n.abrufe), 6)


def _b_themen(aufruf) -> list[str]:
    """Themen der Befunde, die `aufruf` erzeugt."""
    core.BEFUNDE.pop("selbsttest", None)
    core._TLS.platform = "selbsttest"
    with contextlib.redirect_stdout(io.StringIO()):
        aufruf()
    return [b["thema"] for b in core.BEFUNDE.pop("selbsttest", [])]


# --- Nachgezogen nach der Widerlegung (26.12.2026) ---
_b_v, _b_kaputt = dict(_b_viele), {f"q{i}" for i in range(0, 50, 10)}
for _b_i in range(4):
    _b_v, _b_n = _b_wa_lauf(
        [_b_pet(s) for s in _b_viele],
        {s: (500, "") if s in _b_kaputt else _b_det % (s, "false")
         for s in _b_viele}, {s: {**r, **({"detail_checked": "2026-01-0%d" % (
             _b_i + 1)} if r.get("detail_checked") else {}),
             **({"detail_fehler": "2026-01-0%d" % (_b_i + 1)}
                if r.get("detail_fehler") else {})} for s, r in _b_v.items()})
pruefe("weact Lauf: fünf dauerhaft kaputte Seiten halten die übrigen nicht auf",
       (sum(bool(r.get("detail_checked")) for r in _b_v.values()),
        len(_b_n.abrufe) > 40,
        {_b_v[s].get("offline_misses") for s in _b_kaputt}), (55, True, {None}))
_b_ms = (_b_det % ("p3", "false")
         + "<li>2026-08-15 10:00:00 +0200 100 Unterschriften erreicht</li>")
pruefe("weact: Positivkontrolle – die Seite nennt ein Meilensteindatum",
       str(_wa.parse_detail(_b_ms, "")["start_date"])[:10], "2026-08-15")
pruefe("weact Lauf: Anlagedatum schlägt Meilenstein, vorhandenes Datum bleibt",
       [str(_b_wa_lauf([_b_pet("p3")], {"p3": _b_ms}, b)[0]["p3"]["start_date"])[:10]
        for b in ({}, {"p3": _b_satz("p3", start_date="2020-01-01")})],
       ["2026-07-02", "2020-01-01"])
pruefe("weact JSON: NaN und Unendlich sind keine Zahl und kein Abbruch",
       [[_wa.discover_slugs(_b_Netz({f"{_B_WA}/categories/a.json?page=1":
             _b_json([_b_pet("p1")]).replace("7,", w + ",", 1)}), ["a"]
             )["p1"]["signatures"],
         _wa.parse_json_variant('{"signature_count": %s}' % w)]
        for w in ("NaN", "1e999", "-Infinity", "12")], [[None, {}]] * 3
       + [[12, {"signatures": 12}]])
pruefe("weact JSON: unendliche Seitenzahl → HTML-Seiten",
       sorted(_b_wa({**_b_h, f"{_B_WA}/categories/a.json?page=1":
                     '{"total_pages": 1e999, "results": []}'})[0]), ["p1", "p2"])
_b_z = _b_satz("p4", signatures=3)
_b_g, _b_n = _b_wa_lauf([_b_pet("p1"), _b_pet("p4", admin_status="inappropriate")],
                        _b_d, {"p4": _b_z})
pruefe("weact Lauf: gesperrte BEKANNTE wird von der Liste nicht aufgefrischt",
       (_b_g["p4"]["signatures"], _b_g["p4"]["last_checked"],
        any("petitions/p4" in u for u in _b_n.abrufe)),
       (3, _b_z["last_checked"], False))
_b_g, _ = _b_wa_lauf([_b_pet(s, ended=s == "q59") for s in _b_viele],
                     {s: _b_det % (s, "false") for s in _b_viele}, _b_viele)
pruefe("weact Lauf: als beendet gemeldete kommen zuerst dran",
       ["detail_checked" in _b_g[s] for s in ("q59", "q58")], [True, False])
_b_echt, _b_meta = core.lauf_meta_setzen, {}
try:
    core.lauf_meta_setzen = lambda **k: _b_meta.update(k)
    _b_wa_lauf([_b_pet("p1"), _b_pet("p2", created_at="2026-08-03T10:00:00Z")],
               _b_d, _b_alt)
finally:
    core.lauf_meta_setzen = _b_echt
pruefe("weact Lauf: jüngstes Datum der Quelle steht im Lauf-Meta",
       _b_meta.get("quell_startdatum"), "2026-08-03")

_b_neun = [_b_karten(*(f"s{n}x{i}" for i in range(9))) for n in range(3)]
_b_ende = "<p>Anzeigen <span>0</span> of <span>%d</span> Kampagnen</p>"


def _b_eko_seiten(*seiten):
    netz = _b_Netz({_B_DE + (f"/page/{i}" if i > 1 else ""): s
                    for i, s in enumerate(seiten, 1)})
    themen = _b_themen(lambda: _eko.discover_slugs(netz))
    return (sum("query=" in u for u in netz.abrufe) > 0,
            "Kampagnenliste unvollständig" in themen)


for _b_name, _b_s2, _b_soll in (
        ("Fehlerseite mit HTTP 200 nach voller Seite",
         (_b_neun[0], "<h1>Wartung</h1>"), (True, True)),
        ("Gesamtzahl durch 9 teilbar, echte leere Seite",
         (_b_neun[0], _b_neun[1], _b_ende % 18), (False, False)),
        ("leere Seite, obwohl die Quelle mehr zählt",
         (_b_neun[0], _b_ende % 28), (True, True)),
        ("Vorseite nicht voll, Zähler fehlt",
         (_b_neun[0], _b_karten("z1"), "<p>leer</p>"), (False, False)),
        ("„10 of 28“ ist nicht „0 of 28“",
         (_b_neun[0], "<p>Anzeigen 10 of 9 Kampagnen</p>"), (True, True))):
    pruefe(f"eko de: {_b_name} → Ersatzweg/Befund {_b_soll[0]}",
           _b_eko_seiten(*_b_s2), _b_soll)
pruefe("eko en: Listenende nicht gesehen → Befund",
       "Englische Kampagnenliste unvollständig" in _b_themen(
           lambda: _eko.discover_en_slugs(_b_Netz({_B_EN: _b_neun[0]}))), True)
pruefe("eko: Spendenaufruf nur, wenn Schlagwort UND fehlendes Formular",
       [_eko.ist_spendenaufruf(h) for h in (
           _b_next("x", True), _b_next("x", False),
           _b_next("x", False).replace("*Petition", "*Fundraiser"),
           _b_next("x", True).replace("*Fundraiser", "*Umfrage"))],
       [True, False, False, False])


def _b_kat(*tags):
    seite = _b_next("x", False).replace(
        '[{"name": "*Petition"}]', json.dumps([{"name": t} for t in tags]))
    return _eko.parse_detail(seite, "https://x.example", "en")["category"]


pruefe("eko: Kategorie ohne interne Kürzel",
       [_b_kat("Vorname", "%Team", "*Petition", "#Thema"), _b_kat("@UK", "*Petition"),
        _b_kat("Vorname", "%Team"), _b_kat()],
       ["*Petition", "@UK", None, None])
_b_echt, _b_meta = core.save_store, {}
try:
    core.save_store = lambda s, d, extra_meta=None, **k: (
        _b_meta.update(extra_meta or {}),
        _b_echt(s, d, extra_meta=extra_meta, **k))[1]
    _b_lauf(_eko, "EN_DATA_FILE", _eko.run_en, _b_Netz(_b_en), {})
finally:
    core.save_store = _b_echt
pruefe("eko en: Verworfene zählen nicht zur Vollständigkeit",
       _b_meta.get("available"), 2)       # k1 und m-petition


def _b_tf_themen(kaputt, lang=_tf.EN_LANG_CODE, sperre=(500, "")):
    regionen = [(r, t) for r in _tf.REGIONS for t in _tf.TIME_FILTERS]
    if lang == _tf.EN_LANG_CODE:
        regionen += [(r, _tf.TIME_FILTERS[0]) for r in _tf.EN_ZUSATZ_REGIONEN]
    gut = json.dumps({k: v for i in range(9)
                      for k, v in _b_tf("Stop the pipeline now", i).items()})
    netz = _b_Netz({_tf._api_url(t, r, lang): sperre if i >= len(regionen) - kaputt
                    else gut for i, (r, t) in enumerate(regionen)})
    return "Aktionslisten teilweise ausgefallen" in _b_themen(
        lambda: _tf.discover(netz, lang))


pruefe("threefifty en: ab drei von zwölf ausgefallenen Abfragen ein Befund",
       [_b_tf_themen(n) for n in (0, 2, 3, 6)], [False, False, True, True])
pruefe("threefifty en: 202 und unlesbares JSON zählen als Ausfall",
       [_b_tf_themen(3, sperre=s) for s in ((202, ""), "<html>", "{}", "[]")],
       [True, True, False, False])
pruefe("threefifty de: ab zwei von sechs",
       [_b_tf_themen(n, _tf.LANG_CODE) for n in (1, 2)], [False, True])
pruefe("threefifty en: zwei romanische Wörter reichen nicht zum Aussortieren",
       [_tf._wirkt_englisch({"title": t}) for t in (
           "Los Angeles, El Paso", "Salvemos la selva de los bancos")],
       [True, False])
_b_sp = json.dumps(_b_tf("Salvemos la selva de los bancos", 77))
pruefe("threefifty en: über den alten Weg Gefundenes wird nicht aussortiert",
       list(_tf.discover(_b_Netz({
           _tf._api_url(_tf.TIME_FILTERS[0], _tf.REGIONS[0], _tf.EN_LANG_CODE): _b_sp,
           _tf._api_url(_tf.TIME_FILTERS[0], "Region: Africa", _tf.EN_LANG_CODE):
               _b_sp}), _tf.EN_LANG_CODE)), ["77"])

# ---------------------------------------------------------------------------
# Change.org: Archivsätze, englischer Rückstand, Laufreihenfolge (26.12.2026)
# ---------------------------------------------------------------------------
print("\nChange.org: Archivsätze, englischer Rückstand, Laufreihenfolge")
import os                                                         # noqa: E402

_C_DE = "Wir fordern die Stadt auf, den Park für alle Kinder zu erhalten. " * 4
_C_EN = "We ask the city to keep this park open for all of the children. " * 4
_c_text = lambda titel, text: changeorg.text_ist_deutsch(
    {"title": titel, "description_full": text})
pruefe("Textsprache: deutsch · englisch · türkisch · deutscher Titel · "
       "zweisprachig · kurz",
       [_c_text("Park", _C_DE), _c_text("Protect Vjosa–Narta", _C_EN),
        _c_text("Adalet", "Kardeşimiz için adalet istiyoruz ve sesimizi "
                          "duyurmak üzere buradayız. " * 4),
        _c_text("Freiheit für Ayşe", _C_EN), _c_text("Park", _C_EN + _C_DE),
        _c_text("Tiki Bar", "bleibt die Tiki Bar"), _c_text("Stop it", "Now")],
       [True, False, False, True, True, True, False])


def _c_seite(slug, text=_C_DE, sprache="de-DE", zahl=50, ziel=100,
             status="PUBLISHED"):
    return (LOCALE % sprache + LAND % "DE"
            + f'"signatureCount":{{"displayed":{zahl}}}'
            + f'"signatureGoal":{{"displayed":{ziel}}}'
            + f'"ask":"Petition {slug}","description":"{text}",'
        + f'"status":"{status}","redacted":false,"victoryDate":null')


class _CFetcher:
    """seiten: {slug|url: Text | Statuscode}; bricht nach `grenze` Abrufen ab."""
    seiten: dict = {}
    rufe: list = []
    grenze = 10 ** 9

    def __init__(self, *a, **k):
        pass

    def get(self, url):
        name = url.rsplit("/p/", 1)[-1]
        if len(_CFetcher.rufe) >= _CFetcher.grenze:
            raise KeyboardInterrupt("Frist")
        _CFetcher.rufe.append(name)
        s = _CFetcher.seiten.get(name, 404)
        return SimpleNamespace(text=s if isinstance(s, str) else "",
                               status_code=200 if isinstance(s, str) else s,
                               ok=isinstance(s, str))


def _c_buehne(rumpf):
    """Fährt `rumpf(ordner)` mit umgebogenen Pfaden und falschem Netz."""
    echt = (core.Fetcher, changeorg.discover_slugs, changeorg.DATA_FILE,
            changeorg.EN_DATA_FILE, core.ARCHIV_DIR, dashboard.write_list_html,
            core.save_store, core.budget_erschoepft)
    core.Fetcher, dashboard.write_list_html = _CFetcher, lambda *a, **k: None
    changeorg.discover_slugs = lambda f: {}
    _CFetcher.rufe, _CFetcher.grenze = [], 10 ** 9
    try:
        with tempfile.TemporaryDirectory() as o:
            o = Path(o)
            changeorg.DATA_FILE = o / "changeorg_petitions.json"
            changeorg.EN_DATA_FILE = o / "changeorg_en_petitions.json"
            core.ARCHIV_DIR = o / "archiv"
            core.ARCHIV_DIR.mkdir()
            core.set_progress_platform("selbsttest")
            return rumpf(o)
    finally:
        (core.Fetcher, changeorg.discover_slugs, changeorg.DATA_FILE,
         changeorg.EN_DATA_FILE, core.ARCHIV_DIR, dashboard.write_list_html,
         core.save_store, core.budget_erschoepft) = echt
        core.set_progress_platform("selbsttest")


_C_ARGS = SimpleNamespace(delay=0, limit=0, no_recheck=True, force=False,
                          min_interval_hours=72)
_c_archiv = {f"d{i:02}": {"slug": f"d{i:02}", "lang": "de", "signatures": 900 - i,
                          "first_seen": "2026-11-01T00:00:00+00:00"}
             for i in range(12)}
_c_archiv.update({
    "fremd": {"lang": "de", "signatures": 5000}, "weg": {"lang": "de"},
    "kaputt": {"lang": "de", "signatures": 9999}, "eng": {"lang": "en"},
    "tot": {"lang": "de", "status": "offline"}, "im-register": {"lang": "de"}})
_CFetcher.seiten = {f"d{i:02}": _c_seite(f"d{i:02}") for i in range(12)}
_CFetcher.seiten.update(fremd=_c_seite("fremd", _C_EN), kaputt=500)


def _c_archivlauf(o):
    (o / "archiv/changeorg_2026-11.json").write_text(json.dumps(_c_archiv))
    (o / "archiv/changeorg_en_2026-11.json").write_text(
        json.dumps({"aus-en": {"lang": "de"}}))
    (o / "archiv/changeorg_2026-12.json").write_text("{halb")
    core.save_store({}, changeorg.DATA_FILE, quiet=True,
                    extra_meta={"verworfen": {"im-register": "tr/TR"}})
    laeufe = []
    for _ in range(3):
        _CFetcher.rufe = []
        changeorg.run(_C_ARGS)
        laeufe.append(list(_CFetcher.rufe))
    return laeufe, core.load_store(changeorg.DATA_FILE), core.load_meta(
        changeorg.DATA_FILE)


_c_l, _c_store, _c_meta = _c_buehne(_c_archivlauf)
pruefe("Archiv: Kandidaten – größte zuerst, ohne Register/offline/en",
       _c_l[0], ["kaputt", "fremd"] + [f"d{i:02}" for i in range(12)] + ["weg"])
pruefe("Archiv: Aufgenommen wird, was deutsch ist – auch im dritten Lauf",
       sorted(_c_store), [f"d{i:02}" for i in range(12)])
pruefe("Archiv: Abgelehnte kommen nicht wieder, 404 nach zwei Läufen auch nicht",
       [sorted(_c_l[1]), _c_l[2]], [["kaputt", "weg"], ["kaputt"]])
pruefe("Archiv: Register nennt den Grund und hält ihn nicht für englisch",
       _c_meta["verworfen"].get("fremd"), "text:fremd de/DE")
pruefe("Archiv: first_seen bleibt der Tag des Sweeps, nichts zählt als neu",
       [_c_store["d00"]["first_seen"], _c_meta["new_petitions_last_run"]],
       ["2026-11-01T00:00:00+00:00", []])


pruefe("Archiv: Rest steht im _meta", _c_meta["archiv_offen"], 1)


def _c_archivabbruch(o):
    (o / "archiv/changeorg_2026-11.json").write_text(json.dumps(_c_archiv))
    core.save_store({}, changeorg.DATA_FILE, quiet=True)
    _CFetcher.grenze = 9
    try:
        changeorg.run(_C_ARGS)
    except KeyboardInterrupt:
        pass
    n1 = len(core.load_store(changeorg.DATA_FILE))
    core.budget_erschoepft = lambda: True
    _CFetcher.rufe, _CFetcher.grenze = [], 10 ** 9
    changeorg.run(_C_ARGS)
    return n1, _CFetcher.rufe


pruefe("Archiv: Abbruch rettet das Geholte, ohne Zeitanteil kein Abruf",
       _c_buehne(_c_archivabbruch), (7, []))


def _c_registerabbruch(o):
    (o / "archiv/changeorg_2026-11.json").write_text(json.dumps(
        {k: v for k, v in _c_archiv.items() if k[0] in "df"}))
    core.save_store({"alt1": {"title": "x"}, "alt2": {"title": "y"}},
                    changeorg.DATA_FILE, quiet=True)
    _CFetcher.seiten["alt1"] = _c_seite("alt1")
    _CFetcher.grenze = 14                      # 13 Archivsätze + 1 bekannter
    try:
        changeorg.run(SimpleNamespace(**{**vars(_C_ARGS), "no_recheck": False}))
    except KeyboardInterrupt:
        pass
    reg = core.load_meta(changeorg.DATA_FILE)["verworfen"]
    changeorg.discover_slugs = lambda f: {f"neu{i}": {} for i in range(5)}
    core.budget_erschoepft = lambda: len(_CFetcher.rufe) >= 2
    _CFetcher.rufe, _CFetcher.grenze = [], 10 ** 9
    changeorg.run(_C_ARGS)
    return reg, len(_CFetcher.rufe)


pruefe("Archiv: Register übersteht den Abbruch; Zeitanteil gilt auch für Neue",
       _c_buehne(_c_registerabbruch), ({"fremd": "text:fremd de/DE"}, 2))


def _c_ort(*knoten, status="PUBLISHED"):
    return "".join(f'<a href="/p/{s}">"ask":"T","slug":"{s}","status":"{status}",'
                   + (f'"signatureState":{{"signatureCount":{{"displayed":{z}}}}}'
                      if z is not None else "") for s, z in knoten)


pruefe("Ortsseite: Zahl gehört zum eigenen Slug, Widerspruch fällt weg",
       changeorg.orts_zaehlstaende(
           _c_ort(("ohne", None), ("a", 7), ("b", 8), ("b", 9), ("a", 7))
           + _c_ort(("c", 5), status="VICTORY") + _c_ort(("d", 6), status="NEU")
           + _c_ort(("e", 4)) + _c_ort(("e", 4), status="CLOSED")),
       {"a": {"signatures": 7, "closed": False},
        "c": {"signatures": 5, "closed": True}, "d": {"signatures": 6}})
_c_st = {"a": {"title": "A", "signatures": 50, "goal": 100, "last_checked": "x"},
         "b": {"title": "B", "signatures": 90, "goal": 100},
         "c": {"title": "C", "signatures": 900, "goal": 1000}, "d": {},
         "z": {"title": "Z", "signatures": 90, "goal": 100}}
pruefe("Ortsseite: übernommen nur bekannt, unter dem Ziel, ohne Sturz; "
       "beendet auch über dem Ziel",
       [changeorg.ortszahl_uebernehmen(
            _c_st, s, {"signatures": z, **zu}, "2026-12-26T00:00:00+00:00")
        for s, z, zu in (
            ("a", 60, {"closed": False}), ("b", 100, {"closed": False}),
            ("c", 12, {"closed": True}), ("d", 5, {"closed": False}),
            ("neu", 5, {"closed": False}), ("a", None, {"closed": False}),
            ("a", 61, {}), ("z", 120, {"closed": True}))]
       + [_c_st["a"]["signatures"], _c_st["b"]["signatures"],
          "closed" in _c_st["a"], _c_st["z"]["closed"]],
       [True, False, False, False, False, False, False, True,
        60, 90, False, True])


def _c_zustand():
    """Je Zustand der Seite: was steht nach dem Eintragen im Satz?"""
    aus = []
    for vorher in (None, True):
        for zustand in ("PUBLISHED", "VICTORY", "CLOSED", "NEU"):
            st = {"s": {"slug": "s"} | ({"closed": vorher} if vorher else {})}
            rec = changeorg.parse_detail(
                _c_seite("s", status=zustand), "https://x/p/s", "de")
            changeorg.eintragen(st, "s", rec, "online", "2026-12-28T00:00:00")
            aus.append(st["s"].get("closed"))
    return aus


pruefe("Change.org: beendet erkannt, wieder geöffnet auch, „false“ nur dann; "
       "unbekannter Zustand ändert nichts",
       _c_zustand(), [None, True, True, None, False, True, True, True])


def _c_en(erschoepft_ab=None, grenze=10 ** 9, bekannte=60, umbau=False):
    """Ein run_en-Lauf: 60 bekannte, 1 Ortsseite mit 2 neuen und 1 bekannter."""
    def rumpf(o):
        alt = {f"k{i:02}": {"slug": f"k{i:02}", "title": "T", "signatures": 5,
                            "goal": 100, "status": "online",
                            # umgekehrt sortiert, abwechselnde Zonen
                            "last_checked": f"2026-0{1 + (59 - i) // 28}-"
                            f"{1 + (59 - i) % 28:02}T12:00:00"
                            + ("+00:00" if i % 2 else "-06:00")}
               for i in range(bekannte)}
        core.save_store(alt, changeorg.EN_DATA_FILE, quiet=True,
                        extra_meta={"orte_offset": 0})
        core.save_store({}, changeorg.DATA_FILE, quiet=True)
        orte = [f"https://www.change.org/r/o{i}--us" for i in range(100)]
        _CFetcher.seiten = {
            changeorg.LOCATION_SITEMAP: "".join(f"<loc>{x}</loc>" for x in orte),
            orte[0]: _c_ort(("neu1", 3), ("neu2", 4), ("k59", 9)),
            **{s: _c_seite(s, _C_EN, "en-US") for s in [*alt, "neu1", "neu2"]}}
        if umbau:
            _CFetcher.seiten.update({k: _c_seite(k, _C_EN, "fr-FR") for k in alt})
        _CFetcher.grenze = grenze
        speichern, echt = [], core.save_store
        core.save_store = lambda *a, **k: (speichern.append(1), echt(*a, **k))[1]
        if erschoepft_ab is not None:
            core.budget_erschoepft = lambda: len(_CFetcher.rufe) >= erschoepft_ab
        try:
            changeorg.run_en(SimpleNamespace(**{**vars(_C_ARGS),
                                                "no_recheck": False}))
        except KeyboardInterrupt:
            pass
        petitionen = [r for r in _CFetcher.rufe if "/" not in r]
        return (petitionen, len(speichern), core.load_store(changeorg.EN_DATA_FILE),
                core.load_meta(changeorg.EN_DATA_FILE))
    return _c_buehne(rumpf)


_c_r, _c_n, _c_st, _c_m = _c_en()
pruefe("en: erst Neue, dann älteste zuerst; Ortsseiten-Zahl spart den Abruf",
       [_c_r[:4], _c_r[-1], len(_c_r), _c_st["k59"]["signatures"]],
       [["neu1", "neu2", "k58", "k57"], "k00", 61, 9])
pruefe("en: gespeichert wird alle 25 statt nach jedem Satz",
       [_c_n, _c_m["orte_offset"]], [5, 0])
_c_r, _c_n, _c_st, _c_m = _c_en(grenze=101 + 2 + 30)
pruefe("en: Abbruch mitten in der Nachprüfung verliert keinen Satz",
       sum(r["signatures"] == 50 for r in _c_st.values()), 32)
_c_r, _c_n, _c_st, _c_m = _c_en(erschoepft_ab=102)
pruefe("en: Zeitanteil endet bei den Neuen → Fenster bleibt, Lauf schließt ab",
       [_c_r, _c_m["orte_offset"], "kennzahlen" in _c_m, len(_c_st)],
       [["neu1"], 0, True, 61])
_c_r, _c_n, _c_st, _c_m = _c_en(erschoepft_ab=31)
pruefe("en: Zeitanteil endet in den Ortsseiten → nichts Neues, Fenster bleibt",
       [_c_r, _c_m["orte_offset"], len(_c_st), len(_CFetcher.rufe)],
       [[], 0, 60, 31])


pruefe("en: melden plötzlich alle Seiten eine andere Sprache, löscht das nichts",
       len(_c_en(umbau=True)[2]), 62)


def _c_folge(alter, start="bundestag"):
    """laufreihenfolge() an Wegwerf-Beständen; alter = {wemove-Zweig: Tag}."""
    with tempfile.TemporaryDirectory() as o:
        ziele = []
        for n, p in enumerate(monitor.PLATFORMS):
            pfad = Path(o) / f"{p.key}.json"
            tag = 1 if p.key == start else 2
            pfad.write_text(json.dumps({
                "_meta": {"kennzahlen": {"x": 1},
                          "generated_at": f"2026-12-0{tag}T00:00:00+00:00"},
                "s": {"last_checked": f"2026-12-{alter.get(p.key, 20)}"
                                      "T00:00:00+00:00"}}))
            ziele.append(SimpleNamespace(key=p.key, name=p.name, data_file=pfad))
        return [p.key for p in monitor.laufreihenfolge(ziele)]


_c_f = _c_folge({"wemove_nl": 11, "wemove_it": 12})
_c_w = [i for i, k in enumerate(_c_f) if k.startswith("wemove")]
pruefe("Reihenfolge: alle dabei, Englisch zuletzt, Rundlauf-Start erhalten",
       [sorted(_c_f) == sorted(p.key for p in monitor.PLATFORMS), _c_f[-1],
        next(k for k in _c_f if not k.startswith("wemove"))],
       [True, "changeorg_en", "bundestag"])
pruefe("Reihenfolge: WeMove nie nebeneinander, wer am längsten wartet zuerst",
       [min(b - a for a, b in zip(_c_w, _c_w[1:])) > 1, _c_f[0]],
       [True, "wemove_nl"])
pruefe("Reihenfolge: Englisch bleibt zuletzt, auch wenn es am ältesten ist",
       _c_folge({}, "changeorg_en")[-1], "changeorg_en")


def _c_monitorfrist(*argv):
    """Welche Frist meldet monitor.main() für diesen Aufruf an?"""
    gemeldet = []
    echt = (monitor.PLATFORMS, sys.argv, core.budget_start, dashboard.write_dashboard,
            dashboard.write_placeholder_pages, monitor.melde_eingefrorene,
            monitor.melde_veraltete_unterschriften, os.environ.get("FRIST"))
    monitor.PLATFORMS = [SimpleNamespace(key="x", name="X", is_live=True,
                                         data_file=None, run=lambda a: None)]
    core.budget_start = lambda n, f=None, reserve_s=0: gemeldet.append((n, f, reserve_s))
    dashboard.write_dashboard = dashboard.write_placeholder_pages = lambda *a, **k: None
    monitor.melde_eingefrorene = lambda: None
    monitor.melde_veraltete_unterschriften = lambda: None
    sys.argv, os.environ["FRIST"] = ["monitor.py", *argv], "99"
    try:
        monitor.main()
    finally:
        (monitor.PLATFORMS, sys.argv, core.budget_start, dashboard.write_dashboard,
         dashboard.write_placeholder_pages, monitor.melde_eingefrorene,
         monitor.melde_veraltete_unterschriften, frist) = echt
        os.environ.pop("FRIST")
        if frist is not None:
            os.environ["FRIST"] = frist
    return gemeldet


pruefe("Frist: --platform nur mit eigener Angabe, nie aus der Umgebung",
       [_c_monitorfrist("--platform", "x"),
        _c_monitorfrist("--platform", "x", "--frist-epoch", "77")],
       [[], [(1, 77.0, 120.0)]])
pruefe("Frist: Sammellauf lässt 5 min für Abschluss und Dashboard",
       _c_monitorfrist(), [(1, "99", 300.0)])
pruefe("Frist: „Change.org aufholen“ gibt seine Frist an monitor.py weiter",
       '--platform changeorg --frist-epoch "$AUFHOL"' in
       (Path(__file__).parent / ".github/workflows/scrape.yml").read_text(
           encoding="utf-8"), True)


import subprocess as _c_subprocess                              # noqa: E402
# ---- Nachträge aus der Widerlegung vom 26.12.2026 ---------------------------
def _c_sammellauf(*argv, frist=None, kaputt=False):
    """Fährt monitor.main() mit Attrappen aller Plattformen.
    Rückgabe [(Schlüssel, Sekunden bis zur Gesamtfrist)]."""
    lief = []
    echt = (monitor.PLATFORMS, sys.argv, dashboard.write_dashboard,
            dashboard.write_placeholder_pages, monitor.melde_eingefrorene,
            monitor.melde_veraltete_unterschriften, dict(core._BUDGET),
            os.environ.pop("FRIST", None))
    with tempfile.TemporaryDirectory() as o:
        def attrappe(p):
            pfad = Path(o) / f"{p.key}.json"
            pfad.write_text("[]" if kaputt and p.key == "weact" else "{}")
            return SimpleNamespace(
                key=p.key, name=p.name, is_live=True, data_file=pfad,
                run=lambda a: lief.append((p.key, round(
                    (core._BUDGET["frist"] or 0) - time.time(), -1))))
        monitor.PLATFORMS = [attrappe(p) for p in echt[0]]
        dashboard.write_dashboard = dashboard.write_placeholder_pages = lambda *a, **k: None
        monitor.melde_eingefrorene = lambda: None
        monitor.melde_veraltete_unterschriften = lambda: None
        sys.argv = ["monitor.py", *argv]
        if frist:
            os.environ["FRIST"] = str(int(time.time() + frist))
        try:
            monitor.main()
        finally:
            (monitor.PLATFORMS, sys.argv, dashboard.write_dashboard,
             dashboard.write_placeholder_pages, monitor.melde_eingefrorene,
             monitor.melde_veraltete_unterschriften, budget, alt) = echt
            core._BUDGET.clear()
            core._BUDGET.update(budget)
            os.environ.pop("FRIST", None)
            if alt is not None:
                os.environ["FRIST"] = alt
    return lief


_c_s = _c_sammellauf("--schluss-reserve-min", "150", frist=18000)
_c_k = [k for k, _ in _c_s]
pruefe("Sammellauf: benutzt laufreihenfolge() – jede einmal, Englisch zuletzt",
       [sorted(_c_k) == sorted(p.key for p in monitor.PLATFORMS), _c_k[-1],
        _c_k == [p.key for p in monitor.PLATFORMS]], [True, "changeorg_en", False])
pruefe("Sammellauf: nur der Letzte lässt Zeit für die Übersetzungen",
       [{z for _, z in _c_s[:-1]}, _c_s[-1][1]], [{18000}, 9000])
pruefe("Sammellauf: ohne Haken behält der Letzte die ganze Restzeit",
       [_c_sammellauf(frist=18000)[-1][1],
        _c_sammellauf("--schluss-reserve-min", "150")[-1][1] < 0],
       [18000, True])
pruefe("Sammellauf: ein Bestand mit „[]“ hält ihn nicht an",
       len(_c_sammellauf(kaputt=True)), len(monitor.PLATFORMS))
with tempfile.TemporaryDirectory() as _c_o:
    _c_p = Path(_c_o) / "s_petitions.json"
    _c_p.write_text("[]")
    def _c_laden(pfad):
        try:
            return core.load_store(pfad)
        except core.BestandUnlesbar:
            return "angehalten"

    pruefe("Bestand: „[]“ und halbe Datei halten die Plattform an",
           [_c_laden(_c_p), (_c_p.write_text('{"a": {"ti'), _c_laden(_c_p))[1]],
           ["angehalten"] * 2)
    pruefe("Bestand: die kaputte Datei bleibt unangetastet liegen",
           [_c_p.read_text(), [f.name for f in Path(_c_o).iterdir()]],
           ['{"a": {"ti', ["s_petitions.json"]])
    pruefe("Bestand: fehlende Datei ist leer, Anzeige übersteht die kaputte",
           [core.load_store(Path(_c_o) / "neu.json"),
            core.store_zur_anzeige(_c_p)], [{}, {}])
    core.absturz_vermerken(_c_p, "Kunst", ValueError("x"))
    _c_p.write_text("[]")
    core.absturz_vermerken(_c_p, "Kunst", ValueError("x"))
    pruefe("Bestand: der Absturz-Vermerk schreibt nicht in Kaputtes",
           _c_p.read_text(), "[]")
pruefe("Reihenfolge: Change.org läuft immer hinten (vorn nur ~7 min)",
       [[k for k in _c_folge({}, _c_k) if not k.startswith("wemove")][-2:]
        for _c_k in ("changeorg", "avaaz", "openpetition")],
       [["changeorg", "changeorg_en"]] * 3)
_c_yml = (Path(__file__).parent / ".github/workflows/scrape.yml").read_text(
    encoding="utf-8")
pruefe("scrape.yml: Haken „sprachen“ hält 150 min frei",
       "--schluss-reserve-min ${{ inputs.sprachen && 150 || 0 }}" in _c_yml, True)


def _c_aufholschritt(rest):
    """Fährt den ECHTEN Shell-Schritt mit einem falschen python3."""
    rumpf = _c_yml.split('- name: "Change.org aufholen')[1].split("run: |\n")[1]
    rumpf = rumpf.split("\n\n      - name:")[0]
    with tempfile.TemporaryDirectory() as o:
        p = Path(o) / "python3"
        p.write_text('#!/bin/sh\ncase "$1" in ci_*) [ -e "$0.lief" ];; '
                     '*) echo LIEF; touch "$0.lief";; esac\n')
        p.chmod(0o755)
        aus = _c_subprocess.run(
            ["bash", "-ec", rumpf], capture_output=True, text=True, cwd=o,
            env={"PATH": f"{o}:/usr/bin:/bin",
                 "FRIST": str(int(time.time()) + rest - 900)})
        return "LIEF" in aus.stdout, aus.returncode


pruefe("scrape.yml: Aufholen startet unter 8 min keinen Durchgang mehr",
       [_c_aufholschritt(z) for z in (-5, 470, 520)],
       [(False, 0), (False, 0), (True, 0)])


def _c_dublette(o):
    (o / "archiv/changeorg_2026-11.json").write_text(json.dumps(
        {s: {"lang": "de"} for s in ("umbenannt", "umbenannt2", "andere",
                                       "neu1", "neu2")}))
    satz = {"title": "Petition gleich", "start_date": "2026-01-02",
            "started_by": "Anna"}
    core.save_store({"alt": dict(satz)}, changeorg.DATA_FILE, quiet=True)
    echt = changeorg.scrape_petition
    changeorg.scrape_petition = lambda f, slug, *a, **k: (_CFetcher.rufe.append(
        slug), ("online", {**satz, "description_full": _C_DE, "signatures": 5,
                           **({"started_by": "Bea"} if slug == "andere" else {}),
                           **({"title": "Petition neu"} if slug[:3] == "neu"
                              else {})}
                ))[1]
    try:
        changeorg.run(_C_ARGS)
        changeorg.run(_C_ARGS)
    finally:
        changeorg.scrape_petition = echt
    return (sorted(core.load_store(changeorg.DATA_FILE)), sorted(_CFetcher.rufe),
            core.load_meta(changeorg.DATA_FILE)["verworfen"].get("umbenannt"))


pruefe("Archiv: dieselbe Petition unter zweiter Adresse wird kein zweiter Satz",
       _c_buehne(_c_dublette),
       (["alt", "andere", "neu1"],
        ["alt", "alt", "andere", "neu1", "neu1", "neu2", "umbenannt",
         "umbenannt2"], "dublette"))


def _c_zweite(alt):
    """Urteil über eine Petition mit 227 Unterschriften neben `alt`."""
    echt = changeorg.scrape_petition
    changeorg.scrape_petition = lambda *a, **k: alt
    try:
        return changeorg._zweite_adresse(None, {"signatures": 227}, ["alt"])
    finally:
        changeorg.scrape_petition = echt


pruefe("Archiv: gleicher Titel, Tag, Name – erst der Zähler entscheidet",
       [_c_zweite(a) for a in (
           ("online", {"signatures": 6}), ("online", {"signatures": 228}),
           ("offline", None), ("error", None), ("online", {}))],
       ["nein", "ja", "nein", "unklar", "unklar"])


def _c_offline_archiv(o):
    (o / "archiv/changeorg_2026-11.json").write_text(json.dumps(
        {"weg": {"lang": "de"}}))
    core.save_store({}, changeorg.DATA_FILE, quiet=True)
    for _ in range(3):
        changeorg.run(_C_ARGS)
    return (core.load_store(changeorg.DATA_FILE), len(_CFetcher.rufe),
            core.load_meta(changeorg.DATA_FILE)["verworfen"])


pruefe("Archiv: Gelöschtes wird nie ein Satz ohne Titel",
       _c_buehne(_c_offline_archiv), ({}, 2, {"weg": "offline"}))


def _c_tote_quelle(o):
    core.save_store({f"b{i}": {"title": "T"} for i in range(200)},
                    changeorg.DATA_FILE, quiet=True)
    _CFetcher.seiten = {f"b{i}": 500 for i in range(200)}
    core.budget_erschoepft = lambda: True
    changeorg.run(SimpleNamespace(**{**vars(_C_ARGS), "no_recheck": False}))
    tot = len(_CFetcher.rufe)
    _CFetcher.rufe = []
    _CFetcher.seiten = {f"b{i}": _c_seite(f"b{i}") for i in range(200)}
    changeorg.run(SimpleNamespace(**{**vars(_C_ARGS), "no_recheck": False}))
    return tot, len(_CFetcher.rufe)


pruefe("de: tote Quelle ohne Zeitanteil → Schluss nach 30, heile nach 10",
       _c_buehne(_c_tote_quelle), (30, 10))


def _c_sweepmeta(o):
    core.save_store({"a": {"title": "T"}}, changeorg.DATA_FILE, quiet=True,
                    extra_meta={"archiv_offen": 1280, "verworfen": {"x": "tr"},
                                "archiv_fehlversuche": {"y": 1}})
    core.save_store({}, changeorg.EN_DATA_FILE, quiet=True)
    echt = changeorg.alle_sitemap_slugs
    changeorg.alle_sitemap_slugs = lambda f: ["neu"]
    try:
        changeorg.run(SimpleNamespace(**{**vars(_C_ARGS), "sprachsweep": 5}))
    finally:
        changeorg.alle_sitemap_slugs = echt
    m = core.load_meta(changeorg.DATA_FILE)
    return [m.get(k) for k in ("archiv_offen", "verworfen", "archiv_fehlversuche")]


pruefe("Sweep: reicht Archivrest, Register und Fehlversuche weiter",
       _c_buehne(_c_sweepmeta), [1280, {"x": "tr"}, {"y": 1}])


def _c_en_laeufe(fremd, je_lauf, laeufe, n=1000, umbau=()):
    """run_en mit `fremd` nicht englischen Sätzen vorn und `je_lauf` Prüfungen.
    `umbau`: in diesen Läufen melden ALLE Seiten eine fremde Sprache.
    Rückgabe [(Sätze übrig, Fremde übrig)] je Lauf und das letzte _meta."""
    def rumpf(o):
        core.save_store(
            {f"k{i:04}": {"title": "T", "signatures": 5, "goal": 100,
                          "status": "online", "last_checked":
                          f"2025-01-01T{i // 60:02}:{i % 60:02}:00+00:00"}
             for i in range(n)}, changeorg.EN_DATA_FILE, quiet=True)
        core.save_store({}, changeorg.DATA_FILE, quiet=True)
        en = {f"k{i:04}": _c_seite(f"k{i:04}", _C_EN, "en-US") for i in range(n)}
        fr = {k: _c_seite(k, _C_EN, "fr-FR") for k in en}
        weg = list(en)[:fremd]
        stand = []
        core.budget_erschoepft = lambda: sum(
            r.startswith("k") for r in _CFetcher.rufe) >= je_lauf
        for lauf in range(laeufe):
            _CFetcher.rufe = []
            _CFetcher.seiten = {
                changeorg.LOCATION_SITEMAP: "<loc>https://www.change.org/r/o--us"
                                            "</loc>",
                **(fr if lauf in umbau else {**en, **{s: fr[s] for s in weg}})}
            changeorg.run_en(SimpleNamespace(**{**vars(_C_ARGS),
                                                "no_recheck": False}))
            st = core.load_store(changeorg.EN_DATA_FILE)
            stand.append((len(st), sum(s in st for s in weg)))
        return stand, core.load_meta(changeorg.EN_DATA_FILE), st
    return _c_buehne(rumpf)


_c_r, _c_m, _c_st = _c_en_laeufe(40, 100, 3)
pruefe("en: Fremde blockieren die Lösch-Bremse nicht auf Dauer, stehen im Register",
       [_c_r, len(_c_m["verworfen"]), _c_m["bremse_geprueft"]],
       [[(1000, 40), (960, 0), (960, 0)], 40, 0])
_c_r, _c_m, _c_st = _c_en_laeufe(150, 100, 14)
pruefe("en: auch mehr Fremde als Prüfungen je Lauf werden abgebaut",
       [_c_r[0], _c_r[-1]], [(1000, 150), (850, 0)])
_c_r, _c_m, _c_st = _c_en_laeufe(0, 100, 12, umbau=range(6))
pruefe("en: ein Seitenumbau über sechs Läufe löscht nichts, auch danach nicht",
       [{a for a, _ in _c_r}, len(_c_m["verworfen"]),
        sum("fremd_seit" in r for r in _c_st.values())], [{1000}, 0, 50])


_c_r, _c_m, _c_st = _c_en_laeufe(150, 100, 17, umbau=(9, 10))
pruefe("en: Seitenumbau, während noch Verdächtige warten, löscht keine Heilen",
       [min(a - f for a, f in _c_r), _c_r[-1][1]], [850, 0])

pruefe("en: Dauer-Umbau löscht auch einen Bestand nicht, der ganz markiert ist",
       {a for a, _ in _c_en_laeufe(0, 100, 10, n=400, umbau=range(10))[0]}, {400})


_c_en_text = lambda titel, text: changeorg.text_ist_englisch(
    {"title": titel, "description_full": text})
pruefe("Textsprache: englisch · deutsch · deutsch unter englischem Titel · "
       "zweisprachig · ohne Volltext",
       [_c_en_text("Park", _C_EN), _c_en_text("Park", _C_DE),
        _c_en_text("Save the park", _C_DE), _c_en_text("Park", _C_EN + _C_DE),
        _c_en_text("Free Major", None)], [True, False, False, True, True])


def _c_en_archiv(o):
    """Zwei run_en-Läufe über ein Archiv mit jedem Fall, der vorkommt."""
    seit = "2026-11-01T00:00:00+00:00"
    gross = {f"g{i:02}": 20_000 - i for i in range(10)}
    sonst = {"beendet": 30_005, "fremd": 30_004, "kaputt": 30_003, "weg": 30_002,
             "zweit": 30_001, "klein": 9_999, "de": 30_000, "drin": 30_000}
    (o / "archiv/changeorg_2026-11.json").write_text(json.dumps(
        {s: {"slug": s, "lang": "de" if s == "de" else "en", "signatures": n,
             "first_seen": seit} for s, n in {**gross, **sonst}.items()}))
    core.save_store({"drin": {"title": "T", "first_seen": seit},
                     "erst": {"title": "Petition doppelt", "signatures": 50,
                              "start_date": "2026-03-01", "started_by": "Erika",
                              "first_seen": seit}},
                    changeorg.EN_DATA_FILE, quiet=True)
    core.save_store({}, changeorg.DATA_FILE, quiet=True)
    doppelt = (_c_seite("doppelt", _C_EN, "en-US")
               + '"createdAt":"2026-03-01","displayName":"Erika"')
    orte = [f"https://www.change.org/r/o{i}--us" for i in range(300)]
    _CFetcher.seiten = {
        changeorg.LOCATION_SITEMAP: "".join(f"<loc>{x}</loc>" for x in orte),
        # g00 steht auch auf der Ortsseite, zählt aber als Archivsatz.
        orte[0]: _c_ort(("neu1", 3), ("g00", 20_000)),
        **{s: _c_seite(s, _C_EN, "en-US") for s in [*gross, "neu1"]},
        "beendet": _c_seite("beendet", _C_EN, "en-US", status="VICTORY"),
        "fremd": _c_seite("fremd", _C_DE, "en-US"), "kaputt": 500,
        "erst": doppelt, "zweit": doppelt}
    laeufe = []
    for _ in range(2):
        _CFetcher.rufe = []
        changeorg.run_en(_C_ARGS)
        laeufe.append([r for r in _CFetcher.rufe if "/" not in r])
    return (laeufe, core.load_store(changeorg.EN_DATA_FILE),
            core.load_meta(changeorg.EN_DATA_FILE))


_c_l, _c_st, _c_m = _c_buehne(_c_en_archiv)
pruefe("en-Archiv: ab 10.000, größte zuerst, vor den Neuen; danach nur noch, "
       "was sich nicht abrufen ließ",
       _c_l, [["beendet", "fremd", "kaputt", "weg", "zweit", "erst"]
              + [f"g{i:02}" for i in range(10)] + ["neu1"], ["kaputt"]])
pruefe("en-Archiv: beendet, fremd, 404 und zweite Adresse nur im Register",
       [sorted(_c_st), _c_m["verworfen"]],
       [["drin", "erst"] + [f"g{i:02}" for i in range(10)] + ["neu1"],
        {"beendet": "beendet", "fremd": "text:fremd en/DE", "weg": "offline",
         "zweit": "dublette"}])
pruefe("en-Archiv: nichts daraus zählt als neu, das Ortsfenster rückt weiter",
       [[s for s, r in _c_st.items()
         if r["first_seen"] != "2026-11-01T00:00:00+00:00"], _c_m["orte_offset"]],
       [["neu1"], 200])


def _c_en_einmal_alle(o):
    """Stillstand seit 90 Tagen: fällig nur, wer vor dem Stichtag geprüft ist."""
    ab, echt = changeorg.ZUSTAND_GELESEN_AB, core.budget_erschoepft
    jetzt = _wmdt.datetime.now(_wmdt.timezone.utc)
    satz = {"title": "T", "last_checked":
            (jetzt - timedelta(days=5)).isoformat(),
            "signatures_history": [{"count": 5, "checked_at": (
                jetzt - timedelta(days=90)).isoformat()}]}
    args = SimpleNamespace(force=False,
                           min_interval_hours=core.DEFAULT_MIN_INTERVAL_HOURS)
    aus = []
    try:
        for tage, erschoepft in ((1, False), (9, False), (1, True)):
            changeorg.ZUSTAND_GELESEN_AB = (
                jetzt - timedelta(days=tage)).timestamp()
            core.budget_erschoepft = lambda e=erschoepft: e
            aus.append(changeorg.en_ueberspringen(satz, args))
    finally:
        changeorg.ZUSTAND_GELESEN_AB, core.budget_erschoepft = ab, echt
    return aus


pruefe("en: vor dem Stichtag Geprüfte sofort fällig, danach gilt die Staffel; "
       "der Zeitanteil geht vor",
       _c_buehne(_c_en_einmal_alle), [False, True, True])


def _c_en_ohne_nenner(o):
    """Abbruch hinterließ 12 Verdächtige, der nächste Lauf liest keine Seite."""
    core.save_store({f"k{i}": {"title": "T", "status": "online", "fremd_seit":
                               "2026-12-01T00:00:00+00:00"} for i in range(12)},
                    changeorg.EN_DATA_FILE, quiet=True)
    core.save_store({}, changeorg.DATA_FILE, quiet=True)
    echt = changeorg.scrape_petition
    changeorg.scrape_petition = lambda *a, **k: ("error", None)
    _CFetcher.seiten = {changeorg.LOCATION_SITEMAP:
                        "<loc>https://www.change.org/r/o--us</loc>"}
    try:
        changeorg.run_en(SimpleNamespace(**{**vars(_C_ARGS),
                                            "no_recheck": False}))
    except ZeroDivisionError:
        return "Teilung durch null"
    finally:
        changeorg.scrape_petition = echt
    return len(core.load_store(changeorg.EN_DATA_FILE))


pruefe("en: Verdächtige ohne Prüfzahl nach einem Abbruch → kein Absturz",
       _c_buehne(_c_en_ohne_nenner), 12)


def _c_en_404(o):
    """12 neue: 9 online, 3 gelöscht; dazu 3 fremde – belegt sind nur 9."""
    core.save_store({}, changeorg.EN_DATA_FILE, quiet=True)
    core.save_store({}, changeorg.DATA_FILE, quiet=True)
    namen = [f"o{i}" for i in range(9)] + ["w0", "w1", "w2", "f0", "f1", "f2"]
    orte = [f"https://www.change.org/r/o{i}--us" for i in range(300)]
    _CFetcher.seiten = {
        changeorg.LOCATION_SITEMAP: "".join(f"<loc>{x}</loc>" for x in orte),
        orte[0]: _c_ort(*((s, 1) for s in namen)),
        **{s: _c_seite(s, _C_EN, "en-US") for s in namen if s[0] == "o"},
        **{s: _c_seite(s, _C_EN, "fr-FR") for s in namen if s[0] == "f"}}
    changeorg.run_en(_C_ARGS)
    m = core.load_meta(changeorg.EN_DATA_FILE)
    return m["verworfen"], m["orte_offset"]


pruefe("en: 404 belegt keine Sprachprüfung; das Ortsfenster rückt um 100",
       _c_buehne(_c_en_404), ({}, 100))
# ---------------------------------------------------------------------------
# WeMove: ein Zähler je Kampagne, Entwürfe aus der Übersicht, Reihenfolge
# ---------------------------------------------------------------------------
import os as _d_os                                                # noqa: E402


def _d_vor(tage: float) -> str:
    return (_wmdt.datetime.now(_wmdt.timezone.utc) - timedelta(days=tage)
            ).isoformat(timespec="seconds")


def _d_satz(page: str, *messungen, geprueft=None, **mehr) -> dict:
    """Satz mit Messungen [(vor N Tagen, Zahl), …], älteste zuerst."""
    hist = [{"checked_at": _d_vor(t), "count": n} for t, n in messungen]
    return {"slug": page, "url": f"https://action.wemove.eu/sign/{page}",
            "title": page, "status": "online", "description_full": "<p>x</p>",
            "first_seen": _d_vor(200), "signatures_history": hist,
            "last_checked": geprueft or (hist[-1]["checked_at"] if hist
                                         else _d_vor(200)),
            **({"signatures": hist[-1]["count"]} if hist else {}), **mehr}


def _d_uebersicht(titel: dict, kaputt: bool = False) -> str:
    """Kampagnenseite im echten Aufbau: Links plus eingebettete Daten."""
    daten = json.dumps({"signatures": [
        {"url": f"https://action.wemove.eu/sign/{p}", "name": n,
         "total_count": 999999} for p, n in titel.items()]})
    if kaputt:
        daten = daten[:-9]
    return ("".join(f'<a href="https://action.wemove.eu/sign/{p}">x</a>'
                    for p in titel)
            + "<script>self.__next_f.push(" + json.dumps([1, daten])
            + ")</script>")


def _d_lauf(stores: dict, titel: dict, antwort, lang: str = "nl",
            laeufe: int = 1, kaputt: bool = False, uebersicht: int = 200,
            **args) -> tuple:
    """Echte Läufe eines Zweigs in einem Wegwerfordner.
    `antwort(page)` → Zahl | None (Seite da, Zähler nicht) | HTTP-Status als
    Text | "entwurf". Rückgabe: (abgerufene Seiten, Bestand, _meta, ob die
    fremden Dateien unverändert sind)."""
    echt = (core.Fetcher, dashboard.write_list_html, _d_os.getcwd())
    abrufe = []

    def get(url, **_k):
        if url.startswith(_wm.WWW_URL):
            return SimpleNamespace(
                status_code=uebersicht, ok=True,
                text=_d_uebersicht(titel, kaputt) if uebersicht == 200 else "")
        page = url.rsplit("/", 1)[-1]
        a = antwort(page)
        if "/progress/" in url:
            return SimpleNamespace(
                status_code=200 if a is not None else 202, ok=True,
                text="" if a is None else
                'x.onProgressLoaded({"total": {"actions": %d}})' % a)
        abrufe.append(page)
        if a == "202":
            return SimpleNamespace(status_code=202, ok=True, text="")
        if a == "weg":
            return None
        h1 = f"Enter a Title for {page}" if a == "entwurf" else f"T {page}"
        return SimpleNamespace(
            status_code=200, ok=True,
            text=f"<h1>{h1}</h1><article>Text</article>")

    datei = Path("wemove_petitions.json" if lang == "de"
                 else f"wemove_{lang}_petitions.json")
    with tempfile.TemporaryDirectory() as ordner:
        try:
            _d_os.chdir(ordner)
            for name, inhalt in stores.items():
                Path(f"{name}_petitions.json").write_text(
                    inhalt if isinstance(inhalt, str)
                    else json.dumps(inhalt), encoding="utf-8")
            def fremde():
                return {f.name: f.read_bytes() for f in Path(".").iterdir()
                        if f.name.startswith("wemove") and f.name != datei.name
                        and f.suffix == ".json"}
            vorher = fremde()
            core.Fetcher = lambda *a, **k: SimpleNamespace(get=get)
            dashboard.write_list_html = lambda *a, **k: None
            core.set_progress_platform("selbsttest_wm")
            ns = SimpleNamespace(**{"delay": 0, "limit": None, "force": False,
                                    "no_recheck": False, **args})
            with contextlib.redirect_stdout(io.StringIO()):
                for _ in range(laeufe):
                    (_wm.run(ns) if lang == "de" else _wm.run_sprache(ns, lang))
            return (abrufe, core.load_store(datei), core.load_meta(datei),
                    fremde() == vorher)
        finally:
            core.Fetcher, dashboard.write_list_html = echt[:2]
            _d_os.chdir(echt[2])
            core.set_progress_platform(None)


_D_A, _D_B, _D_C = (f"2026-0{i}-k{i}-petition" for i in (1, 2, 3))
_d_weg = lambda page: "202"                                      # noqa: E731
_d_nl = lambda *m, **k: {_D_A + "-NL": _d_satz(_D_A + "-NL", *m, **k)}  # noqa: E731
_d_de = lambda *m, **k: {_D_A + "-DE": _d_satz(_D_A + "-DE", *m, **k)}  # noqa: E731


def _d_zahl(stores, antwort=_d_weg, seite=_D_A + "-NL", **k):
    r = _d_lauf(stores, {}, antwort, **k)[1][seite]
    return (r.get("signatures"), r.get("goal"),
            (r.get("signatures_von") or {}).get("seite"))


# Der ICC-Fall: nl zeigt 4 vom Anlagetag, de steht bei 168.617.
_d_icc = {"wemove_nl": _d_nl((70, 4)), "wemove": _d_de((60, 88338), (2, 168617))}
_d_r = _d_lauf(_d_icc, {}, _d_weg, laeufe=2)
_d_s = _d_r[1][_D_A + "-NL"]
pruefe("WeMove Zähler: jüngerer Stand der Schwesterseite gilt, Lauf 2 stabil",
       (_d_s["signatures"], _d_s.get("goal"), _d_s.get("signatures_von")),
       (168617, 200000, {"zweig": "wemove", "seite": _D_A + "-DE",
        "checked_at": _d_icc["wemove"][_D_A + "-DE"]["last_checked"]}))
pruefe("WeMove Zähler: gilt genauso im deutschen Zweig",
       _d_zahl({"wemove": _d_de((70, 4)), "wemove_nl": _d_nl((2, 900))},
               seite=_D_A + "-DE", lang="de"), (900, 1000, _D_A + "-NL"))
pruefe("WeMove Zähler: Zeitreihe und last_checked bleiben die eigenen",
       ([h["count"] for h in _d_s["signatures_history"]],
        _d_s["last_checked"] == _d_s["signatures_history"][0]["checked_at"]),
       ([4], True))
pruefe("WeMove Zähler: fremde Bestände werden nicht geschrieben", _d_r[3], True)
pruefe("WeMove Zähler: jüngerer Stand gewinnt auch, wenn er kleiner ist",
       _d_zahl({"wemove_nl": _d_nl((9, 137430)), "wemove": _d_de((1, 137429))}),
       (137429, 150000, _D_A + "-DE"))
pruefe("WeMove Zähler: älterer Stand der Schwester gilt nicht",
       _d_zahl({"wemove_nl": _d_nl((1, 500)), "wemove": _d_de((9, 490))}),
       (500, None, None))
pruefe("WeMove Zähler: frische 4 überschreibt den echten Stand nicht",
       _d_zahl({"wemove_nl": _d_nl((9, 168617)), "wemove": _d_de((1, 4))}),
       (168617, None, None))
pruefe("WeMove Zähler: Seite mit eigenem Zähler bleibt außen vor, auch später",
       _d_zahl({"wemove_nl": _d_nl((9, 1), (5, 4)),
                "wemove": _d_de((7, 168000), (1, 168617))}), (4, None, None))
pruefe("WeMove Zähler: unverändert nachgemessen zählt als frische Messung",
       _d_zahl({"wemove_nl": _d_nl((9, 500), zaehler_geprueft=_d_vor(1)),
                "wemove": _d_de((5, 505))}), (500, None, None))
pruefe("WeMove Zähler: Messzeit wird nur bei wirklicher Messung gesetzt",
       ["zaehler_geprueft" in _d_lauf(
           {"wemove_nl": _d_nl((9, 500))}, {}, lambda p, _n=n: _n,
           force=True)[1][_D_A + "-NL"] for n in (500, None)], [True, False])
pruefe("WeMove Zähler: Probekampagne ist eine andere Kampagne",
       _d_zahl({"wemove_nl": _d_nl((9, 4)), "wemove_en": {
           "2026-01-trial-k1-petition-EN":
               _d_satz("2026-01-trial-k1-petition-EN", (1, 655))}}),
       (4, None, None))
pruefe("WeMove Zähler: defekte und fehlende Schwesterdatei stören nicht",
       (_d_zahl({"wemove_nl": _d_nl((9, 4)), "wemove": "{kaputt",
                 "wemove_en": "[]", "wemove_fr": {_D_A + "-FR": None}}),
        _d_lauf({"wemove_nl": _d_nl((9, 4)), "wemove": "{kaputt"}, {},
                _d_weg)[3]), ((4, None, None), True))
pruefe("WeMove Zähler: Stempel aus der Zukunft gewinnt nicht",
       _d_zahl({"wemove_nl": _d_nl((9, 4)), "wemove": _d_de((-30, 900))}),
       (4, None, None))
pruefe("WeMove Zähler: Handkorrektur ohne Datum wird nur überboten",
       [_d_zahl({"wemove_nl": _d_nl((9, 100), signatures=300),
                 "wemove": _d_de((5, n))})[0] for n in (200, 400)], [300, 400])

# Seite antwortet, /progress nicht: die übernommene Zahl darf nicht als eigene
# Messung in die Zeitreihe; danach misst die Seite selbst.
_d_icc2 = {"wemove_nl": _d_nl((70, 4)), "wemove": _d_de((2, 168617))}
_d_s = _d_lauf(_d_icc2, {}, lambda p: None, laeufe=2, force=True)[1][_D_A + "-NL"]
pruefe("WeMove Zähler: ohne Messung kommt nichts in die Zeitreihe",
       ([h["count"] for h in _d_s["signatures_history"]], _d_s["signatures"]),
       ([4], 168617))
_d_s = _d_lauf(_d_icc2, {}, lambda p: 168700, laeufe=2, force=True)[1][_D_A + "-NL"]
pruefe("WeMove Zähler: eigene Messung löst die übernommene ab",
       ([h["count"] for h in _d_s["signatures_history"]], _d_s["signatures"],
        "signatures_von" in _d_s), ([4, 168700], 168700, False))

# Entwurfsseiten
_D_ENTWURF, _D_ECHT = {_D_A + "-NL": f"Enter a Title for {_D_A}"}, {_D_A + "-NL": "Echt"}
_d_r = _d_lauf({}, _D_ENTWURF, lambda p: "entwurf")
pruefe("WeMove Entwurf: laut Übersicht, wird nicht abgerufen",
       (_d_r[0], list(_d_r[2]["unbrauchbare"]), _d_r[2]["entwuerfe"]),
       ([], [_D_A + "-NL"], [_D_A + "-NL"]))
_d_alt = {"wemove_nl": {"_meta": _d_r[2]}}
pruefe("WeMove Entwurf: sobald er einen Titel hat, kommt er SOFORT",
       (lambda r: (r[0], list(r[1]), r[2]["unbrauchbare"]))(
           _d_lauf(_d_alt, _D_ECHT, lambda p: 9)),
       ([_D_A + "-NL"], [_D_A + "-NL"], {}))
pruefe("WeMove Entwurf: Übersicht echt, Seite noch Entwurf → ein Abruf, dann Frist",
       _d_lauf(_d_alt, _D_ECHT, lambda p: "entwurf", laeufe=3)[0], [_D_A + "-NL"])
pruefe("WeMove Entwurf: Übersicht nicht lesbar → heutiger Weg",
       _d_lauf({}, _D_ENTWURF, lambda p: "entwurf", kaputt=True)[0],
       [_D_A + "-NL"])
pruefe("WeMove Entwurf: Übersicht schweigt einmal → Wechsel danach noch erkannt",
       _d_lauf({"wemove_nl": {"_meta": _d_lauf(
           _d_alt, _D_ENTWURF, lambda p: "entwurf", kaputt=True)[2]}},
           _D_ECHT, lambda p: 9)[0], [_D_A + "-NL"])
pruefe("WeMove Entwurf: vorhandener Satz bleibt trotz Platzhalter in der Liste",
       list(_d_lauf({"wemove_nl": _d_nl((1, 9))}, _D_ENTWURF, _d_weg)[1]),
       [_D_A + "-NL"])
pruefe("WeMove Entwurf: leere Übersicht (202) lässt Bestand und Merkzettel stehen",
       (lambda r: (len(r[1]), list(r[2]["unbrauchbare"]),
                   r[2]["entwuerfe"]))(_d_lauf(
           {"wemove_nl": {**_d_nl((1, 9)), "_meta": {
               "unbrauchbare": {"x-NL": _d_vor(0)}, "entwuerfe": ["x-NL"]}}},
           {}, _d_weg, uebersicht=202)), (1, ["x-NL"], ["x-NL"]))

# Reihenfolge
_d_drei = {**_d_nl((20, 5)), _D_B + "-NL": _d_satz(_D_B + "-NL", (90, 5)),
           _D_C + "-NL": _d_satz(_D_C + "-NL", (50, 5))}
_D_NEU = {"2026-12-neu-petition-NL": "Neu"}
pruefe("WeMove Reihenfolge: neue zuerst, dann älteste Stände (nl und de)",
       [[q for q in _d_lauf(
           {n: {p[:-2] + e: {**r, "slug": p[:-2] + e}
                for p, r in _d_drei.items()}},
           {"2026-12-neu-petition-" + e: "Neu"}, lambda p: 6, lang=l)[0]
         if q.endswith(e)]               # de holt nebenbei -EN-Übersetzungen
        for n, e, l in (("wemove_nl", "NL", "nl"), ("wemove", "DE", "de"))],
       [["2026-12-neu-petition-" + e] + [f"{k}-{e}" for k in (_D_B, _D_C, _D_A)]
        for e in ("NL", "DE")])
_d_drei[_D_C + "-NL"] = _d_satz(_D_C + "-NL", (32, 5))
pruefe("WeMove Reihenfolge: frische Schwester schiebt höchstens einen Prüfabstand",
       [_d_lauf({"wemove_nl": _d_drei, "wemove": {
           _D_B + "-DE": _d_satz(_D_B + "-DE", (1, 5))}}, {}, lambda p: 6)[0],
        _d_lauf({"wemove_nl": _d_drei, "wemove": {
            _D_C + "-DE": _d_satz(_D_C + "-DE", (1, 5))}}, {}, lambda p: 6)[0]],
       [[_D_B + "-NL", _D_C + "-NL", _D_A + "-NL"],
        [_D_B + "-NL", _D_A + "-NL", _D_C + "-NL"]])
_d_drei[_D_C + "-NL"] = _d_satz(_D_C + "-NL", (45, 5))
pruefe("WeMove Reihenfolge: … und nicht mehr als das (Altersmelder)",
       _d_lauf({"wemove_nl": _d_drei, "wemove": {
           _D_C + "-DE": _d_satz(_D_C + "-DE", (1, 5))}}, {}, lambda p: 6)[0],
       [_D_B + "-NL", _D_C + "-NL", _D_A + "-NL"])
pruefe("WeMove Abbruch: nach fünf leeren Antworten in Folge ist Schluss",
       len(_d_lauf({"wemove_nl": {f"2026-01-s{i}-NL": _d_satz(
           f"2026-01-s{i}-NL", (50 + i, 5)) for i in range(9)}}, {}, _d_weg)[0]), 5)
_d_b = _wm.DETAIL_BUDGET
try:
    _wm.DETAIL_BUDGET = 2
    pruefe("WeMove Budget: gilt für neue und bekannte zusammen",
           len(_d_lauf({"wemove_nl": _d_drei}, _D_NEU, lambda p: 6)[0]), 2)
finally:
    _wm.DETAIL_BUDGET = _d_b
_d_kaputt = {f"2026-01-s{i}-NL": _d_satz(f"2026-01-s{i}-NL", (150 + i, 5))
             for i in range(5)}
pruefe("WeMove Abbruch: fünf dauerhaft kaputte Seiten sperren die übrigen nicht",
       [p for p in _d_lauf({"wemove_nl": {**_d_drei, **_d_kaputt}}, {},
                           lambda p: "weg" if "-s" in p else 6, laeufe=2)[0]
        if "-s" not in p], [_D_B + "-NL", _D_C + "-NL", _D_A + "-NL"])


def _d_viele(kaputt: int, antwort="weg", laeufe=4, gut=20) -> list:
    """Beantwortete Abrufe je Lauf; die kaputten Seiten sind die ältesten."""
    alle = {f"2026-01-{a}{i}-NL": _d_satz(f"2026-01-{a}{i}-NL", (t + i / 9, 5))
            for a, n, t in (("s", kaputt, 150), ("g", gut, 50)) for i in range(n)}
    meta, je_lauf = {}, []
    for _ in range(laeufe):
        r = _d_lauf({"wemove_nl": {**alle, "_meta": meta}}, {},
                    lambda p: antwort if "-s" in p else 6, force=True)
        meta = r[2]
        je_lauf.append(sum("-g" in p for p in r[0]))
    return je_lauf


pruefe("WeMove Abbruch: zehn und mehr kaputte Seiten verdrängen die guten nicht",
       [_d_viele(10)[2:], _d_viele(12, "202")[3:], _d_viele(3)], [[20, 20], [20], [20] * 4])
_d_alle = {f"2026-01-s{i}-NL": _d_satz(f"2026-01-s{i}-NL", (50 + i, 5))
           for i in range(12)}
_d_r = _d_lauf({"wemove_nl": _d_alle}, _D_NEU, _d_weg, laeufe=8)
_d_r2 = _d_lauf({"wemove_nl": {**_d_r[1], "_meta": _d_r[2]}}, _D_NEU, lambda p: 6)
pruefe("WeMove Abbruch: nach acht gesperrten Läufen kommen alle wieder dran",
       (len(_d_r[0]), {r["status"] for r in _d_r[1].values()},
        len(_d_r2[0]), len(_d_r2[1]), _d_r2[2]["gescheitert"]),
       (40, {"online"}, 13, 13, {}))
pruefe("WeMove Abbruch: Übersprungene rücken Gescheiterte nicht zusammen",
       len(_d_lauf({"wemove_nl": {**{p: _d_satz(
               p, (5, 5), geprueft=_d_vor(40 if p in list(_d_alle)[:6] else 5))
               for p in _d_alle},
           **{f"2026-01-g{i}-NL": _d_satz(     # Stufe 14 Tage: nicht fällig
               f"2026-01-g{i}-NL", (60, 5), geprueft=_d_vor(10)) for i in range(20)},
           "_meta": {"gescheitert": {p: 1 for p in list(_d_alle)[:6]}}}}, {},
           lambda p: "weg" if p in list(_d_alle)[:6] else 6)[0]), 12)
_d_echt = core.host_gesperrt
try:
    core.host_gesperrt = lambda: True
    _d_r = _d_lauf({"wemove_nl": {**_d_drei, "_meta": {"gescheitert": {
        _D_A + "-NL": 2}}}}, {}, _d_weg)
finally:
    core.host_gesperrt = _d_echt
pruefe("WeMove Abbruch: ausgelassener Host zählt keiner Seite als Fehlversuch",
       _d_r[2]["gescheitert"], {_D_A + "-NL": 2})
pruefe("WeMove Zähler: eine Seite, die offline ist, bekommt keinen Stand",
       _d_zahl({"wemove_nl": _d_nl((70, 4), status="offline"),
                "wemove": _d_de((2, 900))}), (4, None, None))
pruefe("WeMove: HTTP 202 ist nie online, auch nicht mit Überschrift",
       [_wm.scrape_petition(SimpleNamespace(get=lambda u, _s=s: SimpleNamespace(
           status_code=_s, ok=True, text="<h1>Titel</h1><article>T</article>")),
           "2026-01-x-NL", sprache="nl")[0] for s in (202, 200)],
       ["error", "online"])


# ---- Schlussrunde der Widerlegung (26.12.2026) ------------------------------
import eko_scraper as _e_eko
import foodwatch_scraper as _e_fw
import innnit_scraper as _e_in
import wemove_scraper as _e_wm

_e_seite = "<div>Anzeigen 0 of {} Kampagnen</div>".format
pruefe("Ekō: „0 of 0“ ist kein Listenende, Tausenderpunkt wird gelesen",
       [_e_eko._ist_listenende(_e_seite(n), k, 9)
        for n, k in (("0", 9), ("0", 0), ("1.000", 9), ("1.000", 990), ("29", 29))],
       [False, False, False, True, True])
# Eine Seite, die einmal in eine Sperre geriet, rückt einen Tag nach hinten und
# nicht hinter alle anderen; eine lange kaputte wird eingestreut.
_e_ws = {p: _d_satz(p, (t, 5), geprueft=_d_vor(t))
         for p, t in (("g20", 20), ("g10", 10), ("x15", 15), ("k90", 90))}
pruefe("WeMove: ein Fehlversuch kostet Tage, nicht den Platz",
       [_e_wm._warteschlange(_e_ws, ["neu"], list(_e_ws), {}, g) for g in
        ({"x15": 1}, {"x15": 4, "k90": 3}, {"neu": 1})],
       [["neu", "k90", "g20", "x15", "g10"], ["neu", "g20", "k90", "g10", "x15"],
        ["k90", "g20", "neu", "x15", "g10"]])


def _e_wemove_lauf(gescheitert):
    merk = {"unbrauchbare": {}, "entwuerfe": [], "gescheitert": gescheitert}
    alt_s = _e_wm.scrape_petition
    _e_wm.scrape_petition = lambda *a, **k: ("error", None)
    try:
        _e_wm._abarbeiten(SimpleNamespace(no_recheck=True, limit=0, force=False,
                                          min_interval_hours=72),
                          {}, ["a", "b", "c"], "en", None, merk,
                          lambda *a, **k: None, core.now_iso(), {})
    finally:
        _e_wm.scrape_petition = alt_s
    return list(merk["gescheitert"].items())


pruefe("WeMove: neuer Fehlversuch stellt die Seite hinten an",
       _e_wemove_lauf({"a": 1, "b": 1}), [("c", 1), ("a", 2), ("b", 2)])
_e_st = {k: {"slug": k, "url": f"https://www.foodwatch.org/fr/{k}", "title": "T",
             "closed": c, "signatures": 5, "last_checked": z}
         for k, c, z in (("x", None, "2026-12-26T00:00:00+00:00"),
                         ("x?cHash=1", True, "2026-12-01T00:00:00+00:00"))}
_e_fw.dubletten_zusammenfuehren(_e_st)
pruefe("foodwatch: „beendet“ einer alten Dublette beendet nicht die laufende",
       [(k, r["closed"]) for k, r in _e_st.items()], [("x", False)])


def _e_innnit(seiten):
    """Meldet der Lauf eine unvollständige Liste? seiten: [(Sätze, totalCount)]"""
    gemeldet, nr = [], iter(seiten)

    def get(url, **k):
        n, t = next(nr, (0, None))
        _e_innnit.i += 1
        return SimpleNamespace(status_code=200, ok=True, text=json.dumps(
            {"data": [{"name": f"p{_e_innnit.i}-{j}", "title": "T"}
                      for j in range(n)], "meta": {"totalCount": t}}))
    _e_innnit.i = 0
    alt_e, alt_f, alt_d = core.entdeckung, core.Fetcher, _e_in.DATA_FILE
    # Ohne das überschriebe der Fall die echte Listenseite im Projektordner.
    alt_h, dashboard.write_list_html = dashboard.write_list_html, lambda *a, **k: None
    core.entdeckung = lambda n, treffer, erwartet_min=0, **k: gemeldet.append(
        treffer < erwartet_min)
    core.Fetcher = lambda *a, **k: SimpleNamespace(get=get)
    with tempfile.TemporaryDirectory() as d:
        _e_in.DATA_FILE = Path(d) / "innnit_petitions.json"
        try:
            _e_in.run(SimpleNamespace(delay=0, limit=0, no_recheck=True,
                                      force=False, min_interval_hours=72,
                                      backfill=False, backfill_batch=0))
        finally:
            core.entdeckung, core.Fetcher, _e_in.DATA_FILE = alt_e, alt_f, alt_d
            dashboard.write_list_html = alt_h
    return gemeldet


pruefe("innn.it: leere Seite mit totalCount 0 mitten im Blättern → gemeldet",
       _e_innnit([(500, 2520)] * 4 + [(0, 0)]), [True])
pruefe("innn.it: eine Petition weniger als gezählt → still",
       _e_innnit([(500, 1501), (500, 1501), (500, 1501), (0, 1501)]), [False])


# ---------------------------------------------------------------------------
# Laufgedächtnis über Zwischenspeicherungen (27.12.2026). Bis dahin löschte die
# erste Zwischenspeicherung lauf_verlauf und kennzahlen; der Abschluss verglich
# gegen nichts, und die Zeitreihe begann bei jedem Lauf neu.
# ---------------------------------------------------------------------------
def _g_laeufe(schritte) -> dict:
    """schritte: (Zahl der Online-Sätze, quiet, neuer Lauf?) → _meta am Ende."""
    with tempfile.TemporaryDirectory() as d:
        datei = Path(d) / "kunst_petitions.json"
        for online, quiet, neuer_lauf in schritte:
            if neuer_lauf:
                core.set_progress_platform("kunst")
                core.BEFUNDE.pop("kunst", None)
            store = {f"p{i}": {"slug": f"p{i}", "url": f"https://x.test/p{i}",
                               "title": f"Petition {i}",
                               "status": "online" if i < online else "offline"}
                     for i in range(100)}
            core.save_store(store, datei, quiet=quiet)
        meta = json.loads(datei.read_text(encoding="utf-8"))["_meta"]
        meta["marke"] = monitor._abschlussmarke(SimpleNamespace(data_file=datei))[0]
        return meta


_g = _g_laeufe([(100, True, True), (100, False, False)] * 3)
pruefe("Gedächtnis: drei Läufe mit Zwischenspeicherung ergeben drei Einträge",
       (len(_g["lauf_verlauf"]), "kennzahlen_vorlauf" in _g), (3, False))
_g = _g_laeufe([(100, False, True), (100, True, True)])
pruefe("Gedächtnis: Abbruch behält Verlauf und Vergleichswert, gilt aber als offen",
       (len(_g["lauf_verlauf"]), _g["kennzahlen_vorlauf"]["online"],
        "kennzahlen" in _g, _g["marke"]), (1, 100, False, 0))
_g = _g_laeufe([(100, True, True)])
pruefe("Gedächtnis: ohne Vorlauf wird keiner erfunden",
       [f for f in ("lauf_verlauf", "kennzahlen_vorlauf") if f in _g], [])


def _g_einbruch(schritte) -> bool:
    return any(b["stufe"] == "warnung" for b in _g_laeufe(schritte)["befunde"])


pruefe("Gedächtnis: Einbruch 100 → 40 wird trotz Zwischenspeicherung gemeldet",
       _g_einbruch([(100, False, True), (40, True, True), (40, False, False)]), True)
pruefe("Gedächtnis: Gegenprobe – ohne Einbruch bleibt es still",
       _g_einbruch([(100, False, True), (100, True, True), (100, False, False)]), False)


# ---- Avaaz: Knopftext als Titel ist sofort wieder dran ---------------------
def _g_dran(titel, frist=None) -> bool:
    core.budget_start(1 if frist else 0, frist)
    try:
        return not _av.nicht_dran(
            {"title": titel, "last_checked": core.now_iso()},
            SimpleNamespace(force=False,
                            min_interval_hours=core.DEFAULT_MIN_INTERVAL_HOURS))
    finally:
        core.budget_start(0, None)


pruefe("avaaz: frisch geprüfter Satz mit Knopftext ist trotzdem dran",
       [_g_dran(t) for t in ("Powiadom znajomych", "Parlez-en à vos amis!",
                             "友達に伝えよう！", "Arkadaşlarına söyle")], [True] * 4)
pruefe("avaaz: Gegenprobe – echter Titel wartet den Abstand ab",
       _g_dran("Mordowani za obronę własnej ziemi"), False)
pruefe("avaaz: das Zeitbudget sticht auch hier",
       _g_dran("Powiadom znajomych", time.time() - 1), False)


# ---- Zahl an den Kacheln ---------------------------------------------------
pruefe("mitzeichenbar: erreichbar und nicht beendet",
       [core.mitzeichenbar(r) for r in (
           {}, {"status": "online"}, {"status": "online", "closed": True},
           {"status": "offline"})], [True, True, False, False])


# ---- „Im Trend" (publish.trend_je_tag, trend_paket) -------------------------
_t_jetzt = datetime(2026, 12, 27, tzinfo=timezone.utc)


def _t_satz(*punkte, zuletzt=0, **mehr) -> dict:
    """Punkte als (Tage her, Zahl)."""
    def tag(n):
        return (_t_jetzt - timedelta(days=n)).isoformat()
    return {"url": "https://x.test/a", "title": "T", "image_url": "b.jpg",
            "signatures": punkte[-1][1] if punkte else None,
            "last_checked": tag(zuletzt),
            "signatures_history": [{"checked_at": tag(n), "count": c}
                                   for n, c in punkte], **mehr}


def _t(*a, **k):
    return _publish.trend_je_tag(_t_satz(*a, **k), _t_jetzt)


pruefe("trend: Zuwachs über das Fenster, nicht seit Beginn",
       _t((60, 0), (7, 1000), (0, 1700)), 100)
pruefe("trend: EIN Messpunkt ohne Startdatum ist unbekannt (war 1.086.549/Tag)",
       _t((0, 1086549)), None)
pruefe("trend: große alte Petition ohne Bewegung hat keinen Trend",
       _t((40, 1086549)), 0)
pruefe("trend: junge Petition zählt ab ihrem Start",
       _t((0, 500), start_date="2026-12-22"), 100)
pruefe("trend: Gegenprobe – alter Start ersetzt keinen Messpunkt",
       _t((0, 500), start_date="2026-01-01"), None)
pruefe("trend: Stillstand seit dem letzten Schub zählt mit",
       _t((20, 0), (14, 7000), (13, 7000)), 0)
pruefe("trend: veraltete Messung gilt nicht",
       _t((40, 0), (30, 9000), zuletzt=30), None)
pruefe("trend: sinkende Zahl wird nicht negativ",
       _t((7, 900), (0, 100)), 0)
pruefe("trend: unter einem Tag Abstand wird nicht hochgerechnet",
       _t((.5, 10), (0, 5000)), None)

_t_basis = {"image_url": "b.jpg", "status": "online", "title": "T"}
_t_paket = _publish.trend_paket({
    "de": [{**_t_basis, "url": "d1", "trend": 5, "campaign_id": "k"},
           {**_t_basis, "url": "d2", "trend": 9},
           {**_t_basis, "url": "d3", "trend": 99, "closed": True},
           {**_t_basis, "url": "d4", "trend": 99, "image_url": None},
           {**_t_basis, "url": "d5"}],
    "en": [{**_t_basis, "url": "e1", "campaign_id": "k"}]})
pruefe("trend.json: stärkste zuerst, ohne Beendete, Bildlose, Trendlose",
       {k: [r["url"] for r in v] for k, v in _t_paket["plattformen"].items()},
       {"de": ["d2", "d1"]})
pruefe("trend.json: nennt die Schwester-Adressen der Kampagne",
       _t_paket["kampagnen"], {"k": ["d1", "e1"]})
pruefe("hld: trend.json kommt mit, wenn das Manifest sie nennt",
       hld.dateiliste({"platforms": [], "trend": 0}), ["trend.json"])


# ---- Reihenfolge der Listen (publish.rang) ----------------------------------
_r_saetze = [
    {"title": "N/A", "signatures": 4774}, {"title": "test", "signatures": 0},
    {"title": "Alt und still", "signatures": 900, "start_date": "2019-01-01"},
    {"title": "Alt, wächst", "signatures": 5, "start_date": "2019-01-01",
     "trend": 3},
    {"title": "Ohne Zahl"},
    {"title": "Neue Petition", "signatures": 80, "start_date": "2026-12-01"},
    {"title": "请愿书请愿", "signatures": 70}]
pruefe("Reihenfolge: Brauchbares, sehr Altes, Titel ohne Inhalt",
       [r["title"] for r in sorted(_r_saetze,
                                   key=lambda r: _publish.rang(r, _t_jetzt))],
       ["Neue Petition", "请愿书请愿", "Alt, wächst", "Ohne Zahl",
        "Alt und still", "N/A", "test"])


# ---- Datum nach deutschem Kalender, egal wo der Rechner steht ---------------
_z_alt = os.environ.get("TZ")
try:
    _z_ist = []
    for _z in ("UTC", "America/Costa_Rica", "Asia/Tokyo"):
        os.environ["TZ"] = _z
        time.tzset()
        # 1782770400000 = 30.06.2026 00:00 in Berlin
        _z_ist.append((bundestag._ms_to_date("1782770400000"),
                       _av._ms_to_iso(1782770400000)))
finally:
    if _z_alt is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = _z_alt
    time.tzset()
pruefe("Bestand: Listendatum hängt nicht an der Zeitzone des Rechners",
       _z_ist, [("2026-06-30", "2026-06-30T00:00:00+02:00")] * 3)


# ---- Verwandtschaft in eigenen Paketen (publish.write_similar) --------------
with tempfile.TemporaryDirectory() as _s_o:
    _s_alt, _publish.OUT_DIR = _publish.OUT_DIR, Path(_s_o)
    try:
        _s_uebersetzt = {"url": "x", "rel": "translation", "score": 1.0}
        _s_saetze = [{"url": f"u{i}", "related": [{"url": "y", "score": .5}]}
                     for i in range(400)] + [{"url": "allein"}]
        _s_saetze[0]["related"].insert(0, _s_uebersetzt)
        _s_n = _publish.write_similar("k", _s_saetze)
        _s_drin = {f.name: json.loads(f.read_text())
                   for f in Path(_s_o).iterdir()}
    finally:
        _publish.OUT_DIR = _s_alt
pruefe("Verwandtschaft: 400 Petitionen in vier Paketen, jede in ihrem",
       [_s_n, len(_s_drin),
        all(r["url"] in _s_drin[f"k.s{r['sc']}.json"] for r in _s_saetze[:400])],
       [4, 4, True])
pruefe("Verwandtschaft: in der Liste bleibt nur die Übersetzung",
       [_s_saetze[0]["related"], sum("related" in r for r in _s_saetze),
        "sc" in _s_saetze[400]], [[_s_uebersetzt], 1, False])
pruefe("Verwandtschaft: das Paket hat beides",
       len(_s_drin[f"k.s{_s_saetze[0]['sc']}.json"]["u0"]), 2)


# ---- App ohne Kommentare ausliefern (schlank.py) ----------------------------
import schlank as _schlank                                       # noqa: E402

for _k_js, _k_ein, _k_aus in (
        (True, 'u = "http://x//y"; // weg\nv', 'u = "http://x//y";\nv\n'),
        (True, "a = /[/*]\"/g.test(s); b = c / d / e;",
         "a = /[/*]\"/g.test(s); b = c / d / e;\n"),
        (True, "return /\\/\\*/.x /* weg */;", "return /\\/\\*/.x  ;\n"),
        (True, "x = 1 /* zwei\nZeilen */\ny", "x = 1\ny\n"),
        (False, 'a{content:"/* */"}\n/* weg */\nb{}',
         'a{content:"/* */"}\nb{}\n')):
    pruefe(f"schlank: {_k_ein[:34]!r}", _schlank.schlank(_k_ein, _k_js), _k_aus)


def _k_bricht(text):
    try:
        _schlank.schlank(text, True)
    except ValueError:
        return True
    return False


pruefe("schlank: Unklares bricht ab, statt geraten zu werden",
       [_k_bricht("a = `x ${y}`"), _k_bricht("/* offen"), _k_bricht("a = 'x\n'")],
       [True] * 3)
for _k_d in sorted((Path(__file__).parent / "webapp").glob("*.js")):
    _k_neu = _schlank.schlank(_k_d.read_text(encoding="utf-8"), True)
    pruefe(f"schlank: {_k_d.name} ist danach kommentarfrei und stabil",
           [any(a == "kommentar" for a, _ in _schlank.stuecke(_k_neu, True)),
            _schlank.schlank(_k_neu, True) == _k_neu], [False, True])


# ---- Crawler entlasten (28.12.2026) -----------------------------------------
_e_std = core.DEFAULT_MIN_INTERVAL_HOURS
pruefe("staffel en: bewegt 72 h, 10 Tage still 30 Tage, 40 Tage still 60 Tage",
       [core.min_interval_fuer(satz_mit_stillstand(t), staffel=changeorg.EN_STAFFEL)
        for t in (1, 10, 40, None)], [_e_std, 720, 1440, _e_std])
pruefe("staffel en: nach 20 Tagen ausgelassen, allgemein wäre der Satz dran",
       [core.skip_recent(satz_mit_stillstand(40, geprueft_vor=20), _args72,
                         staffel=st) for st in (changeorg.EN_STAFFEL, ())],
       [True, False])
pruefe("staffel en: steht am Plattform-Eintrag, damit der Melder mitrechnet",
       [p.key for p in monitor.PLATFORMS if p.nachpruef_staffel],
       ["changeorg_en"])


def _e_melder(melder, **meta):
    """Warnzeilen eines Melders für EINEN Kunstbestand, wie in der CI."""
    import contextlib
    import io
    saetze = meta.pop("saetze", {})
    echt = monitor.PLATFORMS, core.in_github_actions
    aus = io.StringIO()
    with tempfile.TemporaryDirectory() as o:
        pfad = Path(o) / "x_petitions.json"
        pfad.write_text(json.dumps({"_meta": {"da": 1, **meta}, **saetze}))
        monitor.PLATFORMS = [SimpleNamespace(
            key="x", name="X", is_live=True, data_file=pfad,
            nachpruef_staffel=_e_melder.staffel)]
        core.in_github_actions = lambda: True
        try:
            with contextlib.redirect_stdout(aus):
                melder()
        finally:
            monitor.PLATFORMS, core.in_github_actions = echt
    return aus.getvalue().count("::warning")


_e_vor = lambda tage: [{"zeit": (datetime.now(timezone.utc)
                                 - timedelta(days=tage, hours=1)).isoformat()}]
_e_melder.staffel = ()
pruefe("eingefroren: 5 Tage still, 6 und 40 Tage melden, Entdeckung 0 meldet",
       [_e_melder(monitor.melde_eingefrorene, lauf_verlauf=_e_vor(5)),
        _e_melder(monitor.melde_eingefrorene, lauf_verlauf=_e_vor(6)),
        _e_melder(monitor.melde_eingefrorene, lauf_verlauf=_e_vor(40)),
        _e_melder(monitor.melde_eingefrorene, lauf_verlauf=_e_vor(0), available=0)],
       [0, 1, 1, 1])
_e_still = {f"s{i}": satz_mit_stillstand(100, geprueft_vor=50) for i in range(4)}
_e_alt = _e_melder(monitor.melde_veraltete_unterschriften, saetze=_e_still)
_e_melder.staffel = changeorg.EN_STAFFEL
pruefe("veraltet: 50 Tage alte Zahlen melden allgemein, mit EN-Staffel nicht",
       [_e_alt, _e_melder(monitor.melde_veraltete_unterschriften, saetze=_e_still)],
       [1, 0])


def _e_cloud(in_ci, verlauf):
    echt = core.in_github_actions
    core.in_github_actions = lambda: in_ci
    try:
        with tempfile.TemporaryDirectory() as o:
            pfad = Path(o) / "e.json"
            pfad.write_text(json.dumps({"_meta": {"lauf_verlauf": verlauf}}))
            return [p.key for p in monitor.ohne_nur_lokale(
                [SimpleNamespace(key=k, data_file=pfad)
                 for k in ("europarl", "weact")])]
    finally:
        core.in_github_actions = echt


pruefe("nur lokal: Cloud lässt europarl aus, der Rechner nicht",
       [_e_cloud(True, _e_vor(1)), _e_cloud(False, _e_vor(1))],
       [["weact"], ["europarl", "weact"]])
pruefe("nur lokal: bleibt der Rechner aus, versucht es die Cloud wieder",
       [_e_cloud(True, _e_vor(9)), _e_cloud(True, [])],
       [["europarl", "weact"]] * 2)


def _e_sparsam(ende):
    """Zahl der Sätze in der Datei nach 1, 5 und allen Zwischenspeicherungen."""
    with tempfile.TemporaryDirectory() as o:
        pfad, store, stand = Path(o) / "x_petitions.json", {}, []
        core.sparsam_speichern()
        try:
            for i in range(5):
                store[f"s{i}"] = {"slug": f"s{i}"}
                core.save_store(store, pfad, extra_meta={"nr": i}, quiet=True)
                if i in (0, 4):
                    stand.append(len(core.load_store(pfad)))
            if ende == "nachholen":
                core.ausstehendes_speichern()
            else:
                core._TLS.zuletzt_gespeichert[pfad] -= core.SPEICHERN_ABSTAND_S
                core.save_store(store, pfad, extra_meta={"nr": 9}, quiet=True)
        finally:
            core.sparsam_speichern(False)
        return stand + [len(core.load_store(pfad)), core.load_meta(pfad)["nr"]]


pruefe("sparsam: erste sofort, dann Pause, das Ende holt den letzten Stand nach",
       _e_sparsam("nachholen"), [1, 1, 5, 4])
pruefe("sparsam: nach einer Minute wird wieder geschrieben",
       _e_sparsam("minute"), [1, 1, 5, 9])


def _e_abbruch(fehler_art):
    """Bricht die Plattform ab, steht das Geholte trotzdem in der Datei?"""
    echt = (monitor.PLATFORMS, sys.argv, dashboard.write_dashboard,
            dashboard.write_placeholder_pages, monitor.melde_eingefrorene,
            monitor.melde_veraltete_unterschriften)
    with tempfile.TemporaryDirectory() as o:
        pfad = Path(o) / "x_petitions.json"

        def lauf(args):
            store = {}
            for i in range(7):
                store[f"s{i}"] = {"slug": f"s{i}"}
                core.save_store(store, pfad, quiet=True)
            raise fehler_art("Test")

        monitor.PLATFORMS = [SimpleNamespace(key="x", name="X", is_live=True,
                                             data_file=pfad, run=lauf)]
        dashboard.write_dashboard = dashboard.write_placeholder_pages = lambda *a, **k: None
        monitor.melde_eingefrorene = lambda: None
        monitor.melde_veraltete_unterschriften = lambda: None
        sys.argv = ["monitor.py", "--platform", "x"]
        try:
            monitor.main()
        finally:
            (monitor.PLATFORMS, sys.argv, dashboard.write_dashboard,
             dashboard.write_placeholder_pages, monitor.melde_eingefrorene,
             monitor.melde_veraltete_unterschriften) = echt
        return len(core.load_store(pfad))


pruefe("sparsam: Absturz und Abbruch der Frist verlieren nichts",
       [_e_abbruch(RuntimeError), _e_abbruch(KeyboardInterrupt)], [7, 7])

pruefe("robots: unzerlegbare Adresse wird ausgelassen statt abzustürzen",
       core.Fetcher(delay=0).get("https://[kaputt/p/x"), None)
_e_bs = core.BeautifulSoup
try:
    core.BeautifulSoup = lambda *a, **k: (_ for _ in ()).throw(ValueError("Test"))
    _e_tags = core.make_tags({"title": "Parkbank", "description_full":
                              "<p>Spielplatz <b>Spielplatz</b></p>"})
finally:
    core.BeautifulSoup = _e_bs
pruefe("schlagwörter: unlesbares HTML kostet nicht den Satz",
       _e_tags, ["Spielplatz", "Parkbank"])


# ---------------------------------------------------------------------------
# Dashboard: Gruppen, Zusammenfassung, Zustände (28.12.2026). Alle Fälle laufen
# durch die echten Funktionen, die Bestände liegen in einem Wegwerfordner.
# ---------------------------------------------------------------------------
import dataclasses as _db_dc                                      # noqa: E402
import re as _db_re                                               # noqa: E402

import wochenbericht as _db_wb                                    # noqa: E402

_DB_JETZT = datetime.now(timezone.utc).replace(microsecond=0)


def _db_vor(stunden) -> str:
    return (_DB_JETZT - timedelta(hours=stunden)).isoformat()


def _db_meta(vor=3, **mehr) -> dict:
    """_meta eines abgeschlossenen Laufs, in dem nichts auffiel."""
    z = _db_vor(vor)
    return {"generated_at": z, "kennzahlen": {"zeit": z}, "available": 4,
            "lauf_verlauf": [{"zeit": z, "herkunft": core.HERKUNFT_CI, "neu": 0}],
            "new_petitions_last_run": [], "befunde": [],
            "bilanz": {"stand": z, "gefunden": 4, "im_bestand": 4, "offen": 0},
            **mehr}


_DB_SAETZE = {"a": {"title": "A", "first_seen": _db_vor(2)},
              "b": {"title": "B", "closed": True, "first_seen": _db_vor(200)},
              "c": {"title": "C", "status": "offline", "first_seen": _db_vor(200)},
              "d": {"title": "", "first_seen": _db_vor(2)},
              # heute nachgeholt, aber alt: zählt nicht als neu
              "e": {"title": "E", "first_seen": _db_vor(2),
                    "start_date": "2014-05-01"}}


def _db_plattformen(ordner, abweichend: dict) -> list:
    """Alle 41 Bestände; `abweichend` ersetzt das _meta einzelner Schlüssel."""
    aus = []
    for p in monitor.PLATFORMS:
        datei = Path(ordner) / f"{p.key}_petitions.json"
        datei.write_text(json.dumps(
            {"_meta": abweichend.get(p.key) or _db_meta(), **_DB_SAETZE}),
            encoding="utf-8")
        aus.append(_db_dc.replace(p, data_file=datei))
    return aus


def _db_warnung(thema, text="Text dazu.") -> dict:
    return {"stufe": "warnung", "thema": thema, "text": text}


_db_abbruch = _db_meta(kennzahlen_vorlauf={"zeit": _db_vor(20)})
del _db_abbruch["kennzahlen"], _db_abbruch["available"]
_db_faelle = {
    "eko": _db_meta(befunde=[_db_warnung(core.THEMA_HOST_AUSGELASSEN)]),
    "weact": _db_abbruch,
    "europarl": _db_meta(available=0, bilanz=None, befunde=[
        _db_warnung("Entdeckung „Suche“", "0 Treffer.")]),
    "avaaz_fr": _db_meta(available=0, bilanz={
        "stand": _db_vor(99), "gefunden": 9, "im_bestand": 9, "offen": 0}),
    "openpetition": _db_meta(vor=24 * 5),
    "innnit": _db_meta(vor=24 * monitor.EINGEFROREN_TAGE + 1),
    "bundestag": _db_meta(vor=24 * monitor.EINGEFROREN_TAGE - 1),
    "wemove_en": _db_meta(befunde=[{"stufe": "hinweis", "thema": "Nur ein Hinweis",
                                    "text": "Nichts zu tun."}]),
    "changeorg": _db_meta(
        new_petitions_last_run=["a", "b", "c"], kennzahlen={"zeit": _db_vor(3),
                                                            "torsi": 2},
        bilanz={"stand": _db_vor(3), "gefunden": 9, "im_bestand": 4, "offen": 3,
                "zurueckgestellt": 2}),
}
with tempfile.TemporaryDirectory() as _db_ordner:
    _db_p = _db_plattformen(_db_ordner, _db_faelle)
    _db_lage = {p.key: dashboard._bestandslage(p, True) for p in _db_p}
    _db_seite = dashboard.build_dashboard(_db_p, True)
    _db_server = dashboard.build_dashboard(_db_p, False)
    _db_gut = dashboard.build_dashboard(_db_plattformen(_db_ordner, {}), True)
_db_schlecht = sorted(k for k, z in _db_lage.items() if z["warnungen"])
_db_bloecke = dict(_db_wb._bloecke(_db_seite))


def _db_de(html_text: str) -> str:
    """Der sichtbare deutsche Text, ohne Skript und Stil."""
    html_text = _db_re.sub(r"<(script|style).*?</\1>", " ", html_text, flags=_db_re.S)
    return _db_re.sub(r"<[^>]+>", " ", html_text)


pruefe("Dashboard: 41 Bestände, jeder genau einmal, in beiden Fassungen",
       [sorted(_db_re.findall(r'data-platform="([^"]+)"', s))
        == sorted(p.key for p in monitor.PLATFORMS)
        for s in (_db_seite, _db_server)], [True, True])
pruefe("Dashboard: 11 Kacheln, davon 6 mit mehreren Sprachen",
       (len(_db_re.findall(r'<section class="card', _db_seite)),
        len(_db_re.findall(r'data-gruppe="', _db_seite))), (11, 6))
pruefe("Dashboard: auffällig ist genau, was es sein soll",
       _db_schlecht, ["avaaz_fr", "eko", "europarl", "innnit", "openpetition",
                      "weact"])
pruefe("Dashboard: eine Ursache, eine Meldung",
       {k: [w["art"] for w in _db_lage[k]["warnungen"]] for k in _db_schlecht},
       {"avaaz_fr": ["leer"], "eko": ["gesperrt"], "europarl": ["warnung"],
        "innnit": ["alt"], "openpetition": ["pflege"], "weact": ["abbruch"]})
with tempfile.TemporaryDirectory() as _db_tmp:
    _db_ms = _db_dc.replace(next(p for p in monitor.PLATFORMS if p.key == "avaaz_ms"),
                            data_file=Path(_db_tmp) / "ms.json")
    _db_leer = []
    for _db_saetze in ({}, _DB_SAETZE):
        _db_ms.data_file.write_text(json.dumps(
            {"_meta": _db_meta(available=0, bilanz=None), **_db_saetze}))
        _db_leer.append(dashboard._bestandslage(_db_ms, True))
pruefe("Dashboard: nichts gefunden warnt nur, wenn vorher etwas da war",
       [(z["lage"], len(z["warnungen"]), len(z["dauer"])) for z in _db_leer],
       [("ok", 0, 1), ("leer", 1, 1)])
pruefe("Dashboard: gesperrt, abgebrochen, nichts gefunden → Warteschlange unbekannt",
       [_db_lage[k]["schlange"]["n"] for k in ("eko", "weact", "avaaz_fr",
                                               "europarl")], [None] * 4)
pruefe("Dashboard: offen und zurückgestellt sind beide Warteschlange",
       (_db_lage["changeorg"]["schlange"]["kurz"][0],
        _db_lage["bundestag"]["schlange"]["kurz"][0]),
       ("noch 5 in der Warteschlange", "Warteschlange leer"))
pruefe("Dashboard: die Zusammenfassung zählt und verlinkt die Fälle",
       ("35 in Ordnung, 6 brauchen Aufmerksamkeit" in _db_seite,
        sorted(_db_re.findall(r'<li><a href="#z-([^"]+)"', _db_seite)),
        all(f'id="z-{k}"' in _db_seite for k in _db_schlecht)),
       (True, _db_schlecht, True))
pruefe("Dashboard: Fenstertitel trägt die Zahl in beiden Sprachen, sonst keine",
       (len(_db_re.findall(r'(?:<title>|data-title-..=")\(6\) ', _db_seite)),
        "<title>Petitions-Monitor" in _db_gut), (3, True))
pruefe("Dashboard: alles gut → keine Warnung, keine offene Gruppe",
       ("Alle 41 in Ordnung" in _db_gut, 'class="healthwarn"' in _db_gut,
        '<details class="zweige" open' in _db_gut), (True, False, False))
pruefe("Dashboard: offen steht nur eine Gruppe mit Auffälligem",
       [len(_db_re.findall(r'<details class="zweige" open', _db_seite)),
        len(_db_re.findall(r'<details class="zweige"', _db_seite))], [2, 6])
pruefe("Dashboard: Warnung vor den Einzelheiten, Hinweis darin",
       (_db_bloecke["eko"].index('class="healthwarn"')
        < _db_bloecke["eko"].index('<details class="mehr"'),
        _db_bloecke["wemove_en"].index('class="healthinfo"')
        > _db_bloecke["wemove_en"].index('<details class="mehr"')), (True, True))
pruefe("Dashboard: der Wochenbericht liest Warnungen und Hinweise je Bestand",
       ({k: len(_db_wb._meldungen(b, "healthwarn"))
         for k, b in _db_bloecke.items() if _db_wb._meldungen(b, "healthwarn")},
        _db_wb._meldungen(_db_bloecke["europarl"], "healthwarn"),
        _db_wb._meldungen(_db_bloecke["wemove_en"], "healthinfo")),
       ({k: 1 for k in _db_schlecht},
        ["⚠ Entdeckung „Suche“ — 0 Treffer."],
        ["ℹ Nur ein Hinweis — Nichts zu tun."]))
_db_satz = [r for r in _DB_SAETZE.values() if _publish.brauchbarer_titel(r)]
pruefe("Dashboard: Zahlen wie publish.py, die Differenz steht im Hinweis",
       (_db_lage["bundestag"]["anzahl"], _db_lage["bundestag"]["offen"],
        _db_lage["bundestag"]["dauer"][0][0][:22]),
       (len(_db_satz), sum(core.mitzeichenbar(_publish.slim(r))
                           for r in _db_satz), "1 weitere gespeichert,"))
pruefe("Dashboard: neu in 24 Stunden zählt nur, was in die App geht",
       (_db_lage["bundestag"]["neu24"], _db_lage["bundestag"]["beendet"],
        _db_lage["bundestag"]["offline"]), (1, 1, 1))
pruefe("Dashboard: „neu“ steht nur da, wo es etwas gibt",
       (_db_re.findall(r"(\d+) neu im letzten Lauf", _db_de(_db_seite)),
        "neu im letzten Lauf" in _db_gut), (["3", "3"], False))
pruefe("Dashboard: kein Prozentwert, kein ISO-Zeitstempel im Text",
       _db_re.findall(r"100 ?%|abgearbeitet|\d{4}-\d\d-\d\d[T ]\d\d:\d\d",
                  _db_de(_db_seite) + _db_de(_db_server)), [])
pruefe("Dashboard: keine Anrede",
       _db_re.findall(r"(?<![\wäöüß])(?:[Dd]u|[Dd]ich|[Dd]ir|[Dd]ein\w*|Ihnen|Ihre?\w*)"
                  r"(?![\wäöüß])", _db_de(_db_seite) + _db_de(_db_server)), [])
pruefe("Dashboard: jeder deutsche Text hat einen englischen Zwilling",
       [len(_db_re.findall(r"<[^>]*data-de=", s))
        - len(_db_re.findall(r'<[^>]*data-de="[^"]*"[^>]*data-en="[^"]+"', s))
        for s in (_db_seite, _db_server)], [0, 0])
pruefe("Dashboard: Pflege-Text unterscheidet europarl und openpetition",
       ("versucht die Cloud es nicht mehr" in _db_lage["europarl"]["pflege"][0],
        "Die Cloud holt diese Daten selbst" in _db_lage["openpetition"]["pflege"][0],
        _db_lage["weact"]["pflege"]), (True, True, None))
pruefe("Dashboard: Zeiten in Worten, Rohwert im Attribut",
       dashboard._zeit_html("2026-12-27T13:44:00-06:00"),
       '<time datetime="2026-12-27T13:44:00-06:00" '
       'data-de="27.12.2026, 19:44 Uhr UTC" data-en="27 Dec 2026, 19:44 UTC">'
       '27.12.2026, 19:44 Uhr UTC</time>')
pruefe("Dashboard: unlesbare Zeit bleibt unbekannt",
       "unbekannt" in dashboard._zeit_html("gestern"), True)
pruefe("Dashboard: Schwelle für ausbleibende Läufe wie in monitor.py",
       dashboard.EINGEFROREN_TAGE, monitor.EINGEFROREN_TAGE)
pruefe("Dashboard: die Kennung einer Warnung hängt nicht an ihren Zahlen",
       (dashboard._warnung("x", "warnung", ("T", "T"), ("5 fehlen", ""))["id"]
        == dashboard._warnung("x", "warnung", ("T", "T"), ("6 fehlen", ""))["id"],
        dashboard._warnung("x", "warnung", ("T", "T"), ("", ""))["id"]
        == dashboard._warnung("y", "warnung", ("T", "T"), ("", ""))["id"]),
       (True, False))
pruefe("Dashboard: Schnappschuss ohne Listenlink und Startknopf, Server mit",
       [("card-btn\"" in s, 'id="run-all"' in s, 'class="run-pill' in s)
        for s in (_db_seite, _db_server)], [(False,) * 3, (True,) * 3])


# --- „Neu“ zählt 24 Stunden, nicht den letzten Lauf -------------------------
from datetime import datetime as _nh_dt                        # noqa: E402

_nh_jetzt = _nh_dt.fromisoformat("2026-12-22T23:00:00+00:00")
pruefe("neu: beide Läufe des Tages zählen, ältere und künftige nicht",
       [core.neu_dazu({"first_seen": z}, _nh_jetzt) for z in (
           "2026-12-22T08:16:00-06:00", "2026-12-22T16:10:00-06:00",
           "2026-12-21T22:59:00+00:00", "2026-12-23T01:00:00+00:00",
           None, "kaputt", "2026-12-22T20:00:00")],
       [True, True] + [False] * 5)
pruefe("neu: nachgeholte alte Petitionen zählen nicht, unbekannter Start schon",
       {s: core.neu_dazu({"first_seen": "2026-12-22T20:00:00+00:00",
                          "start_date": s}, _nh_jetzt) for s in (
           "2026-12-22", "2026-11-22", "2026-11-21", "2014-05-01", "2025",
           "2026", "2026-11-22T10:00:00", "", None, "kaputt")},
       {"2026-12-22": True, "2026-11-22": True, "2026-11-21": False,
        "2014-05-01": False, "2025": False, "2026": True,
        "2026-11-22T10:00:00": True, "": True, None: True, "kaputt": True})
pruefe("offene je Land: Beendete, Verschwundene und Sätze ohne Land zählen nicht",
       _publish.offene_je_land([
           {"country": "DE", "status": "online"}, {"country": "DE"},
           {"country": "AT", "status": "online", "closed": True},
           {"country": "CH", "status": "offline"}, {"status": "online"}]),
       {"DE": 2})

print()
if fehler:
    print(f"::error::selbsttest.py: {len(fehler)} Fall/Fälle fehlgeschlagen "
          f"({', '.join(fehler[:5])}{', …' if len(fehler) > 5 else ''})")
    sys.exit(1)
print("selbsttest.py: alle Fälle bestanden.")

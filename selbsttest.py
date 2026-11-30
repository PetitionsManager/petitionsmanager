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
import glob
import inspect
import json
import sys
import tempfile
import time
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

from bs4 import BeautifulSoup

import bundestag_scraper as bundestag
import changeorg_aufholen as aufholen
import changeorg_scraper as changeorg
import ci_stores_uebernehmen as ci_stores
import eko_scraper as _eko
import europarl_scraper as europarl
import hole_live_daten as hld
import monitor
import openpetition_scraper as openpetition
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
# Datei grün, wenn jemand `abrufe=` am Aufruf wegnimmt oder `_suche_land` wieder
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
pruefe("europarl verdrahtet: 200 mit Treffern → still", (gut_n, gut_text), (60, ""))
pruefe("europarl verdrahtet: 200 ohne Treffer → Umbau-Vermutung mit Quote",
       "Seitenumbau?" in umbau_text
       and f"{len(europarl.EU_LAENDER)} von {len(europarl.EU_LAENDER)} Abrufen"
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
        ("eko de (26 Quellen)", _eko.discover_slugs, (), "0 von 26 Abrufen"),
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
          changeorg.DATA_FILE, core.write_list_html)
runde = [0]
core.Fetcher = _Fetcher
core.write_list_html = lambda *a, **k: None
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
    (core.Fetcher, changeorg.discover_slugs, changeorg.heile_abgeschnittene,
     changeorg.DATA_FILE, core.write_list_html) = _echte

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
            core.write_list_html)
    core.Fetcher = lambda *a, **k: None
    core.write_list_html = lambda *a, **k: None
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
                core._TLS.bilanz_vorher = core._UNGELESEN   # neuer Lauf
                _av.run(args)
                metas.append((core.load_meta(_av.DATA_FILE),
                              core.load_store(_av.DATA_FILE)))
    finally:
        (core.Fetcher, _av.discover_slugs, _av._scrape_any, _av.DATA_FILE,
         core.write_list_html) = echt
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
            _fw.DATA_FILE, core.write_list_html, _fw._fremdsprachen_holen)
    core.Fetcher = lambda *a, **k: None
    core.write_list_html = lambda *a, **k: None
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
                core._TLS.bilanz_vorher = core._UNGELESEN   # neuer Lauf
                _fw.run(args)
                metas.append(core.load_meta(_fw.DATA_FILE))
    finally:
        (core.Fetcher, _fw.discover_slugs, _fw.scrape_petition, _fw.DATA_FILE,
         core.write_list_html, _fw._fremdsprachen_holen) = echt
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
            _av.scrape_campaign, _av._sprach_dateien, core.write_list_html)
    core.Fetcher = lambda *a, **k: None
    core.write_list_html = lambda *a, **k: None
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
                core._TLS.bilanz_vorher = core._UNGELESEN   # neuer Lauf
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
         core.write_list_html) = echt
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
       {"europarl", "openpetition", "changeorg"} <= (gepflegt_bei(False) or set()),
       True)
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
# Die beiden Bestände, die seit dem 4.10.2026 lokal gepflegt werden, müssen in
# der Übernahmemenge stehen — sonst läuft der PC-Timer ins Leere.
pruefe("übernahme: changeorg und openpetition sind übernahmefähig",
       {"changeorg", "openpetition"} <= ci_stores.uebernahme_menge(), True)


# ---------------------------------------------------------------------------
# 21. Sweep-Versatz und Aufhol-Schwelle (5.10.2026)
# ---------------------------------------------------------------------------
# Der Aufhol-Durchgang lief 21,3 min für `offen = 1` und endete mit Exit 1.
# ---------------------------------------------------------------------------
pruefe("aufholen: nichts offen – übersprungen",
       bool(aufholen.aufhol_verzicht(0, False)), True)
pruefe("aufholen: 1 offen – übersprungen (der gemessene Fall vom 4.10.)",
       bool(aufholen.aufhol_verzicht(1, False)), True)
pruefe("aufholen: knapp unter der Schwelle – übersprungen",
       bool(aufholen.aufhol_verzicht(aufholen.AUFHOL_SCHWELLE - 1, False)), True)
# ⚠️⚠️ Drei Gegenproben: die Schwelle darf nicht alles abwürgen. Ohne sie wäre
# „überspringt immer" grün — und der Aufhol-Weg wäre stillgelegt.
pruefe("aufholen: GENAU auf der Schwelle wird aufgeholt",
       aufholen.aufhol_verzicht(aufholen.AUFHOL_SCHWELLE, False), None)
pruefe("aufholen: großer Rückstand wird aufgeholt",
       aufholen.aufhol_verzicht(5000, False), None)
pruefe("aufholen: `offen` UNBEKANNT ist kein Grund zu überspringen",
       aufholen.aufhol_verzicht(None, False), None)
pruefe("aufholen: --probe sticht die Schwelle",
       aufholen.aufhol_verzicht(1, True), None)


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
        # kann und deshalb auch nicht einkassieren darf — und ein `sweep_offset`
        # als Altlast, die er beim Speichern WEGFALLEN lassen muss.
        core.save_store({}, changeorg.DATA_FILE, quiet=True,
                        extra_meta={"available": 16081,
                                    "verworfen": {"frueher": "tr/TR"},
                                    "sweep_offset": 1500})
        core.save_store({}, changeorg.EN_DATA_FILE, quiet=True)
        _args_sweep = SimpleNamespace(sprachsweep=4, delay=0)
        changeorg.sprachsweep(_args_sweep)
        archiv_keys = core.archiv_schluessel(changeorg.PLATFORM.key)
        geholt1 = list(_sweep_geholt)
        _sweep_geholt.clear()
        changeorg.sprachsweep(_args_sweep)          # zweiter Durchgang
        geholt2 = list(_sweep_geholt)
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
pruefe("sweep-lauf: der Alt-Versatz ist aus dem _meta verschwunden",
       "sweep_offset" in sweep_meta, False)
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

# Der de-Zweig war der einzige, dessen NEU-Schleife weder Budget- noch
# Abbruchwächter hatte; beide Schleifen beider Einstiegspunkte brauchen beide.
pruefe("WeMove de: beide Schleifen haben Budget- und Abbruchwächter",
       [inspect.getsource(_wm.run).count("erfolge >= DETAIL_BUDGET"),
        inspect.getsource(_wm.run).count(
            "fehler_in_folge >= ABBRUCH_NACH_FEHLERN")], [2, 2])
pruefe("WeMove: Gegenprobe – run_sprache hatte sie schon, unverändert",
       [inspect.getsource(_wm.run_sprache).count("erfolge >= DETAIL_BUDGET"),
        inspect.getsource(_wm.run_sprache).count(
            "fehler_in_folge >= ABBRUCH_NACH_FEHLERN")], [2, 2])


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
            _eko.DATA_FILE, core.write_list_html)
    core.Fetcher = lambda *a, **k: None
    core.write_list_html = lambda *a, **k: None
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
                core._TLS.bilanz_vorher = core._UNGELESEN   # neuer Lauf
                _eko.run(args)
                meta = core.load_meta(_eko.DATA_FILE)
                raus.append(((meta.get("bilanz") or {}),
                             meta.get(core.PER_SKIP_ENTFERNT) or {}))
    finally:
        (core.Fetcher, _eko.discover_slugs, _eko.scrape_petition,
         _eko.DATA_FILE, core.write_list_html) = echt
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
            _eko.EN_DATA_FILE, core.write_list_html)
    core.Fetcher = lambda *a, **k: None
    core.write_list_html = lambda *a, **k: None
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
                core._TLS.bilanz_vorher = core._UNGELESEN   # neuer Lauf
                _eko.run_en(args)
            return core.load_store(_eko.EN_DATA_FILE)
    finally:
        (core.Fetcher, _eko.discover_en_slugs, _eko.scrape_petition,
         _eko.EN_DATA_FILE, core.write_list_html) = echt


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

print()
if fehler:
    print(f"::error::selbsttest.py: {len(fehler)} Fall/Fälle fehlgeschlagen "
          f"({', '.join(fehler[:5])}{', …' if len(fehler) > 5 else ''})")
    sys.exit(1)
print("selbsttest.py: alle Fälle bestanden.")

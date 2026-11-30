#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# =============================================================================
#  europarl_scraper.py  —  Plattform-Modul für EU-Parlament-Petitionen (PETI)
# =============================================================================
#
#  Scrapt die Petitionen des Petitionsportals des Europäischen Parlaments,
#  gefiltert auf Petitionen aus DEUTSCHLAND mit Status "AVAILABLE" (für
#  Unterstützer*innen offen). Nutzt petitions_core.py; Einstieg monitor.py.
#
#  QUELLEN (öffentliches Portal, server-gerendert, keine robots-Sperre):
#    - /petitions/en/show-petitions?countries=DE&statuses=AVAILABLE&page=N
#      (20 pro Seite, page 0-basiert; "results <N>" im HTML)
#    - /petitions/en/petition/content/html?petitionNumber=NNNN%252FYYYY
#      (Achtung: der Schrägstrich der Petitionsnummer ist DOPPELT kodiert)
#
#  BESONDERHEITEN:
#  - signatures bleibt leer. ⚠️ Die frühere Begründung „es gibt KEINE
#    öffentliche Unterstützerzahl" stimmt seit dem 30.8.2026 nicht mehr: das
#    öffentliche PDF (siehe _pdf_url) führt „Number of supporters". Genutzt
#    wird es trotzdem nicht — Nutzerentscheidung, die PDF-Inhalte gelten als
#    nicht verlässlich. Wer das ändert, prüft die Zahl erst gegen die Seite.
#  - Titel-Muster: "Petition No 0232/2026 by T. A. (German) on <Thema>"
#    → daraus werden Petent*in ("T. A. (German)") und Thema extrahiert.
#  - "Topics" der Detailseite wird als Kategorie übernommen.
#  - Startdatum = NUR das Jahr aus der Petitionsnummer ("2026"). Bis zum
#    30.8.2026 stand dort ein erfundener 1. Januar; siehe parse_detail.
#  - Die amtliche PDF-Fassung wird in der Beschreibung VERLINKT (nicht
#    ausgelesen), siehe _pdf_url.
#  - Slug = "NNNN-YYYY" (aus der Petitionsnummer).
# =============================================================================

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import time
from datetime import date
from html import unescape as html_unescape
from pathlib import Path
from urllib.parse import quote

from bs4 import BeautifulSoup

import i18n_helfer as i18nh
import petitions_core as core
from petitions_core import Platform, log, now_iso, prog

# ----------------------------------------------------------------------------
# Konfiguration
# ----------------------------------------------------------------------------
BASE_URL  = "https://www.europarl.europa.eu"
DATA_FILE = Path("europarl_petitions.json")
HTML_FILE = Path("europarl_petitions.html")

# Paginierung läuft über ein WACHSENDES pageSize ("Load more"-Button), nicht
# über page=N (das wird ignoriert). Daher direkt mit großem pageSize anfragen
# und bei Bedarf weiter erhöhen.
LIST_URL = (f"{BASE_URL}/petitions/de/show-petitions?keyWords=&_years=1"
            "&_searchThemes=1&_statuses=1&statuses=AVAILABLE&_countries=1"
            "&countries={land}&searchRequest=true&resSize=20&pageSize={size}")
PAGE_SIZE_START = 200
PAGE_SIZE_MAX   = 1000

# ----------------------------------------------------------------------------
# Alle Mitgliedstaaten (Nutzerauftrag 4.9.2026 „alles holen was da ist")
# ----------------------------------------------------------------------------
# Bis dahin stand `countries=DE` fest in der Adresse und die App kannte genau
# ein Land. Jetzt wird JE LAND gesucht.
#
# ⚠️ Warum je Land und nicht einfach ohne Filter: ohne `countries` liefert die
# Suche ≥ 999 Treffer, und `pageSize` ist bei 1000 gedeckelt (PAGE_SIZE_MAX).
# Man erführe also nie, ob noch mehr da ist — die Zahl wäre eine Obergrenze,
# kein Ergebnis. Je Land bleibt jede Antwort weit unter dem Deckel.
#
# Am 4.9.2026 gemessen, mit Kontrolle gegen die dokumentierten Zahlen:
#   DE 91 (deckt sich mit dem 8.8. und 30.8.) · AT 19 (deckt sich mit dem 30.8.)
#   · NL 20 · ES 467 (gemessen am 30.8.)
#
# ⚠️⚠️ ZWEI ÜBERRASCHUNGEN, beide am 4.9.2026 gemessen und beide wichtig:
#
# 1. Die Ergebnismengen ÜBERSCHNEIDEN sich. DE∩AT = 5, DE∩NL = 5, AT∩NL = 3;
#    91+19+20 = 130 Treffer ergeben nur 120 verschiedene Petitionen. Wer die
#    Länderzahlen addiert, zählt doppelt.
#
# 2. `countries=X` ist NICHT das Land der Petition, sondern eine Zuordnung.
#    Beleg: Petition 0020-2022 erscheint unter DE UND AT, ihr Landfeld sagt
#    „Denmark". Gegenprobe an zwei Petitionen, die NUR unter DE erscheinen:
#    beide sagen „Germany". Der bisherige Kommentar bei rec["country"], es
#    stehe „bei JEDER Petition dasselbe, weil die Liste auf countries=DE
#    filtert", war also eine unbelegte Annahme — und die 91 „deutschen"
#    Petitionen waren nie durchweg deutsche.
#
# Folge für den Bau: die Länderschleife ist reine ENTDECKUNG (sie findet mehr
# Petitionen), das LAND kommt weiterhin aus dem Feld der Detailseite. Diese
# Trennung ist der ganze Grund, warum hier nichts geraten werden muss.
#
# ⚠️⚠️ europarl ist aus der CI NICHT scrapebar (AWS-WAF antwortet dort mit
# HTTP 202 auf alles), vom Rechner des Nutzers dagegen mit 200. Diese
# Erweiterung braucht deshalb einen LOKALEN Lauf und den Workflow-Schalter
# `store_aus_repo`. Siehe pm_europarl_waf_gesperrt.
EU_LAENDER = ("DE", "AT", "BE", "BG", "CY", "CZ", "DK", "EE", "ES", "FI",
              "FR", "GR", "HR", "HU", "IE", "IT", "LT", "LU", "LV", "MT",
              "NL", "PL", "PT", "RO", "SE", "SI", "SK")

NUMBER_HREF_RE = re.compile(r"petitionNumber=(\d{4})%25?2F(\d{4})")

# Erntet JEDE Beschriftung der Feldtabelle ("…|Label|:|Wert|…" im get_text mit
# |-Trenner). Bewusst NICHT an SPRACHE gebunden: gesucht wird das Unbekannte.
FELD_LABEL_RE = re.compile(r"(?:^|\|)([^|]{2,40})\|:\|")

# Alle Beschriftungen, die wir GESEHEN und ENTSCHIEDEN haben — genutzte wie
# verworfene. Was hier fehlt, meldet core.felder_melden() am Laufende als
# „Neues Feld auf der Quellseite".
#
# ⚠️ Abgelesen, nicht ausgedacht: am 30.8.2026 an vier echten Seiten in beiden
# Sprachen geerntet (0474/2026, 1428/2016, 2716/2013). Dabei kam prompt ein
# sechstes Feld zum Vorschein, das vorher niemand kannte — „Name of association"
# / „Name der Vereinigung" steht nur bei Petitionen von Verbänden. Genau dieser
# Fall ist der Grund für den Melder.
#
# ⚠️ Die Liste führt BEIDE Sprachen, weil parse_detail für de und en läuft.
# Verworfen (bewusst, nicht vergessen):
#   · Nummer der Petition — steckt schon im Slug
#   · Kurztitel / Summary title — daraus entsteht bereits der Titel
# ⚠️ 30.8.2026 GEÄNDERT: „Land / Country" stand hier als verworfen, weil es
# konstant „Germany" ist. Es wird jetzt als rec["country"] MITGESCHRIEBEN —
# nicht als Schlagwort (dort verdrängte es nur ein echtes Stichwort), sondern
# als eigenes Feld. Solange countries=DE in LIST_URL steht, ändert das nichts;
# es macht nur die spätere Lockerung des Filters umsonst statt teuer.
#   · Nummer der Petition — steckt schon im Slug
#   · Kurztitel / Summary title — daraus entsteht bereits der Titel
BEKANNTE_FELDER = {
    # deutsch
    "Kurztitel", "Land", "Name", "Name der Vereinigung",
    "Nummer der Petition", "Themenbereiche",
    # englisch
    "Country", "Name of association", "Petition number",
    "Summary title", "Topics",
}

# ---------------------------------------------------------------------------
# SPRACHFASSUNGEN
#
# Das EU-Parlament veröffentlicht jede Petition in allen 24 Amtssprachen; die
# Adresse unterscheidet sich nur im Sprachsegment. Bis zum 8.8.2026 holte
# dieser Scraper ausschließlich /en/ – deshalb standen ALLE Petitionen auch
# deutschen Nutzern englisch in der App. Das war kein Merkmal der Quelle,
# sondern unsere eigene Festlegung an zwei Stellen.
#
# Jetzt ist Deutsch die Hauptsprache (flache Felder) und Englisch wandert nach
# rec["i18n"]["en"]. Am 8.8.2026 an ALLEN 91 gelisteten Petitionen gemessen,
# nicht an einer Stichprobe:
#   · /petitions/de/show-petitions und /petitions/en/… liefern dieselbe MENGE
#     Petitionsnummern (91 = 91, Mengenvergleich) – die Sprache der Liste ist
#     also belanglos, sie steht hier nur der Einheitlichkeit halber auf de
#   · die Feldtabelle trägt "Themenbereiche" und "Name" bei 91 von 91
#   · das Titelmuster unten erkennt 85 von 85 vorhandenen Titeln
#   · 6 Seiten tragen GAR KEINEN Titelabschnitt – auf Deutsch wie auf Englisch
#     gleichermaßen. Das ist keine Übersetzungslücke, sondern ein anderer
#     Seitentyp; für sie greift der Rückfall in parse_detail wie bisher.
#
# ⚠️ Der deutsche Titel ist ANDERS gebaut als der englische, und zwar
# unregelmäßiger. Englisch: "Petition No N/J by X (German) on Y" – die
# Staatsangehörigkeit steht in Klammern, das Bindewort ist immer "on".
# Deutsch: "Petition Nr. N/J, eingereicht von X, deutscher
# Staatsangehörigkeit[, im Namen der Z], zu Y". Aus sechs Stichproben hätte man
# ein Muster abgeleitet, das an zwölf Petitionen scheitert. Erst der Lauf über
# alle 91 zeigte vier weitere Formen:
#   · "0174/2014 ," – Leerzeichen VOR dem Komma
#   · "1386/2024 eingereicht" – gar kein Komma
#   · "über das Fischsterben", "betreffend Botulismus" – das Bindewort ist
#     nicht immer "zu/zur/zum"
#   · "im Namen des Bundesverbandes … e. V. zur Umsetzung" – vor dem Bindewort
#     steht kein Komma
# Deshalb: Komma überall optional, fünf Bindewörter. Und weil die nächste
# Petition eine sechste Form mitbringen kann, FÄLLT parse_detail bei einem
# Fehlschlag auf den vollen Titelsatz zurück statt ihn wegzuwerfen.
# ⚠️ 11.8.2026 zurück auf "en" (Nutzerentscheidung). Am 8.8. war auf "de"
# umgestellt worden, weil das EU-Parlament in allen 24 Amtssprachen
# veröffentlicht und der deutsche Abruf echtes Deutsch liefert. Fachlich
# stimmte das; für die App war es die falsche Einordnung: Europarl ist dort
# die einzige nicht-deutschsprachige Plattform, und mit "de" gab es im
# Einrichtungs-Assistenten überhaupt keine englische Auswahl mehr — der
# Schritt „In welchen Sprachen suchst du?" zeigte einen einzigen Chip.
# Deutsch geht dabei NICHT verloren: es wandert nach rec["i18n"]["de"],
# denselben Weg, den vorher Englisch genommen hat. Die Schleife unten
# überspringt nur die Hauptsprache, sie ist richtungsblind.
# ⚠️ LIST_URL bleibt auf /de/ — die Entdeckung liefert in beiden Sprachen
# dieselbe MENGE (oben belegt), und der Filter ist ein LÄNDER-Filter
# (countries=DE), kein Sprachfilter.
HAUPTSPRACHE = "en"
SPRACHEN = ("de", "en")

# ⚠️⚠️ Die Seite wird NICHT mehr am Titel als echt erkannt, sondern an einem
# Bauteil: dem Sprunganker "petition-data".  Grund (gemessen 5.9.2026 über ALLE
# 1897 gelisteten Petitionen): der Titel kommt in mehreren Formen, und
# "Petition No"/"Petition Nr" trifft nur 91 % bzw. 94 % davon.  Die übrigen
# tragen die Nummer OHNE das Kürzel ("Petition 2716/2013, eingereicht von …",
# "Petition 0301/2025 by …") — 138 englische und 83 deutsche Sätze, die der
# Lauf als "kein Petitionstext" verwarf, obwohl die Seite tadellos war.
# Aufgefallen ist es erst, als die Länder-Suche den Bestand von 91 auf 1862
# hob: der Jahrgang 2013 trägt die Kurzform fast geschlossen (EN 0 von 104).
# Kontrollen für den neuen Marker: auf allen 12 erreichbaren Prüfseiten
# vorhanden (auch dort, wo der alte fehlt), auf der 404-Seite einer erfundenen
# Nummer 0-mal.  Er ist zudem sprachunabhängig, weil er ein Anker ist und
# keine Übersetzung.
SEITE_MARKER = "petition-data"

SPRACHE = {
    "de": {
        # Erkennt den Titelsatz unter den Textsegmenten. Das Kürzel "Nr." ist
        # optional — siehe die Messung bei SEITE_MARKER.
        "titel_start": re.compile(r"Petition\s+(?:[Nn]r\.?\s*)?\d{4}/\d{4}"),
        "titel_re": re.compile(
            r"Petition\s+(?:[Nn]r\.?\s*)?(\d{4}/\d{4})\s*,?\s*eingereicht von\s+(.+?)"
            r"(?:,\s*|\s+)((?:zur?m?|über|betreffend)\s+.+)", re.S),
        "themen": "Themenbereiche",
        "land": "Land",
        "summary_h": "Zusammenfassung der Petition",
        "empfaenger": "Petitionsausschuss des Europäischen Parlaments (PETI)",
    },
    "en": {
        "titel_start": re.compile(r"Petition\s+(?:[Nn]o\.?\s*)?\d{4}/\d{4}"),
        # ⚠️ Das "(?!behalf\b)" behebt einen Fehler, den es seit dem ersten Lauf
        # gibt und der erst beim Sprachvergleich am 8.8.2026 auffiel: reicht
        # jemand "on behalf of <Verein>" ein, trennte das Muster am ERSTEN
        # " on " – also mitten in der Einreicherangabe. In der App stand dann
        # als Titel "Petition 0855/2016: behalf of the Interessensgemeinschaft
        # Botulismus …" statt des eigentlichen Gegenstands. An allen 91
        # gelisteten Petitionen nachgezählt: 10 von 78 englischen Titeln
        # betroffen, alle 10 durch diesen Ausschluss geheilt.
        # Das optionale Komma und "calling for" fangen zwei weitere Formen, die
        # das alte Muster gar nicht erkannte ("Petition No 1969/2014, by …",
        # "… (German) calling for a legal regulation …"). Sie fielen bisher auf
        # den nackten "Petition 1969/2014" zurück und verloren den Titel ganz.
        # "filed by", "concerning" und "regarding" kamen am 5.9.2026 dazu; sie
        # stehen in den älteren Jahrgängen ("Petition 2716/2013, filed by …").
        "titel_re": re.compile(
            r"Petition\s+(?:[Nn]o\.?\s*)?(\d{4}/\d{4})\s*,?\s*(?:[Ff]iled\s+)?by\s+(.+?)\s+"
            r"(?:on(?!\s+behalf\b)|calling for|concerning|regarding)\s+(.+)", re.S),
        "themen": "Topics",
        "land": "Country",
        "summary_h": "Petition Summary",
        "empfaenger": "Committee on Petitions of the European Parliament (PETI)",
    },
}

FETCH_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (X11; Linux x86_64; rv:128.0) "
                   "Gecko/20100101 Firefox/128.0"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "de-DE,de;q=0.9,en;q=0.8",
}


def _detail_url(slug: str, lang: str = HAUPTSPRACHE) -> str:
    num, year = slug.split("-")
    return (f"{BASE_URL}/petitions/{lang}/petition/content/html?"
            f"petitionNumber={num}%252F{year}")


def _pdf_url(slug: str, lang: str = HAUPTSPRACHE) -> str:
    """Adresse der amtlichen PDF-Fassung — dieselbe Nummer, anderer Endpunkt.

    Das PDF ist OHNE Login abrufbar (30.8.2026 an sechs Jahrgängen geprüft,
    6 von 6 mit HTTP 200) und trägt die Petition als einseitiges Dokument.

    ⚠️ Es wird bewusst NUR VERLINKT, nicht ausgelesen. Sein Feld „Creation
    date" sähe wie ein besseres Startdatum aus — der Nutzer hat am 30.8.2026
    entschieden, dass die PDF-Inhalte nicht stimmen. Die Zuordnung stimmt
    dagegen nachweislich (6 von 6 PDFs meldeten die angeforderte Nummer), der
    Link führt also nicht in die Irre.

    ⚠️ Die doppelte Kodierung `%252F` ist kein Versehen: die Quelle erwartet
    den Schrägstrich der Petitionsnummer zweifach kodiert, genau wie in
    _detail_url."""
    num, year = slug.split("-")
    return (f"{BASE_URL}/petitions/{lang}/petition/content/pdf?"
            f"petitionNumber={num}%252F{year}")


# ----------------------------------------------------------------------------
# Mitteilung an die Mitglieder (Notice to Members) → Zulässigkeitsdatum
# ----------------------------------------------------------------------------
# Das Portal zeigt weder Start- noch Enddatum. Die Auskunft des PETI-Helpdesks
# an den Nutzer (5.9.2026) nennt zwei andere Quellen: das ZULÄSSIGKEITSdatum
# steht in der „Notice to Members", das Abschlussdatum in den Tagesordnungen.
# Umgesetzt ist nur das erste. Das zweite steht in den Sitzungsprotokollen als
# PROSA — elf verschiedene Formulierungen in fünf Protokollen, dieselbe Nummer
# einmal als Abschluss und einmal als Fristsetzung — und ist eine eigene
# Aufgabe, kein Nebenbei.
#
# ⚠️⚠️ Die Datei liegt unter /RegData/, NICHT unter /doceo/. Beide Pfade führen
# dasselbe Dokument, aber /doceo/ antwortet auf ALLES mit HTTP 202 und einer
# AWS-WAF-Abfrage — auch lokal, auch als HTML, auch mit Referer-Kopf (am
# 5.9.2026 in vier Varianten gemessen). Ein 202 von dort heißt „falscher Pfad",
# nicht „nicht erreichbar".
REGISTER_URL = f"{BASE_URL}/RegistreWeb/en/services/search"

_MONAT_EN = {"january": 1, "february": 2, "march": 3, "april": 4, "may": 5,
             "june": 6, "july": 7, "august": 8, "september": 9, "october": 10,
             "november": 11, "december": 12}

_DATUM = r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})"
# Form B: die Nummer steht HINTER dem Datum. ⚠️ Der Abschnitt muss AM STÜCK
# gelesen werden — vor dem zweiten Datum steht kein „declared admissible on"
# mehr („… on 12 December 2025 for petition 1268/2025 AND 16 January 2026 for
# petition 1559/2025"). Ein Ausdruck, der je Datum die Einleitung verlangt,
# findet nur das erste; genau daran ist die zweite Fassung gescheitert.
# ⚠️⚠️ Der LOOKAHEAD ist tragend. Ohne ihn verbraucht der erste Treffer bis zu
# 400 Zeichen, und ein direkt folgender zweiter Vermerk verschwindet darin —
# das Dokument sieht dann aus, als nenne es nur EIN Datum, und Form A unten
# haelt ein fremdes Datum fuer zugeordnet. Genau so bekam 2098/2014 den
# 22.5.2012 der Petition 0070/2012 (gemessen 6.9.2026).
_ADMIS_SPAN_RE = re.compile(r"(?=declared\s+admissible\s+on\s+(.{0,400}))",
                            re.I | re.S)
_PAAR_RE = re.compile(rf"{_DATUM}(?:\s+for\s+petition\s+(\d{{4}}/\d{{4}}))?",
                      re.I)
# Form C: die Nummer steht DAVOR, eine Zeile je Petition („Petition 0063/2017
# declared admissible on 31 May 2017.").
_ADMIS_VOR_RE = re.compile(
    rf"Petition\s+(?:No\.?\s*)?(\d{{4}}/\d{{4}})\s+declared\s+admissible\s+on\s+{_DATUM}",
    re.I)
# Der Betreff nennt, WELCHE Petitionen das Dokument behandelt — die Zahl
# entscheidet, ob ein Datum ohne Zuordnung überhaupt verwertbar ist.
_BETREFF_RE = re.compile(r"Subject:(.*?)(?:\n\s*1\.\s|Summary of petition)",
                         re.S | re.I)
# ⚠️⚠️ Das Kuerzel ist OPTIONAL, sonst zaehlt der Betreff eines Sammeldokuments
# zu wenige Petitionen: „Petition 0070/2012 by …" (ohne „No") wurde uebersehen,
# das Dokument galt als Einzelfall, und Form A gab dessen Datum an die falsche
# Petition. Gemessen 6.9.2026 ueber alle 929 Dokumente des Bestands: mit dem
# Lookahead oben zusammen verschwinden 3 Fehlzuordnungen und 51 korrekte Daten
# kommen hinzu (0 Daten aendern sich auf einen anderen Wert).
_NUMMER_RE = re.compile(r"Petition\s+(?:No\.?\s*)?(\d{4}/\d{4})", re.I)

_PDFTOTEXT_GEMELDET = False


def _iso(tag: str, monat: str, jahr: str) -> str | None:
    try:
        return date(int(jahr), _MONAT_EN[monat.lower()], int(tag)).isoformat()
    except (ValueError, KeyError):
        return None


def _zulaessig_ab(text: str, nummer: str) -> str | None:
    """Zulässigkeitsdatum als ISO-Datum aus dem Text der Mitteilung.

    ⚠️⚠️ EIN Dokument kann MEHRERE Petitionen behandeln — bis zu 32 gemessen —
    und der Vermerk hat dafür VIER Formen. Am 5.9.2026 am echten Bestand
    aufgeflogen, nachdem eine erste Fassung nur Form A und B kannte und
    51 Sätzen ein fremdes Datum verpasst hatte:

      A einzeln       „Declared admissible on 12 December 2025."
      B qualifiziert  „… on 12 December 2025 for petition 1268/2025 and
                        16 January 2026 for petition 1559/2025."
      C nummernvoran  „Petition 0063/2017 declared admissible on 31 May 2017."
                      (eine Zeile je Petition, PETI_CM(2020)615340: 32 Stück)
      D stellungsab-  zwei Sätze „Declared admissible on …" hintereinander,
        hängig        OHNE jede Nennung; nur die Reihenfolge im Betreff
                      verknüpft sie (PETI_CM(2020)658751).

    ⚠️⚠️ **Form D wird bewusst NICHT ausgewertet.** Sie ließe sich über die
    Position im Betreff paaren, aber genau diese Paarung ist im Projekt schon
    einmal gescheitert (siehe die `category`-Begründung weiter unten): eine
    Reihenfolge, die man nicht geprüft hat, ist eine Annahme. Ein fehlendes
    Datum ist sichtbar, ein erfundenes nicht.

    Reihenfolge der Auswertung: erst die beiden Formen, die die Nummer
    ausdrücklich nennen (C, B) — sie sind eindeutig. Ein Datum OHNE Zuordnung
    (A) gilt nur, wenn das Dokument nachweislich genau EINE Petition behandelt
    und genau EIN Datum nennt."""
    # C: Nummer steht vor dem Datum.
    for num, tag, monat, jahr in _ADMIS_VOR_RE.findall(text):
        if num == nummer:
            return _iso(tag, monat, jahr)
    # B: Nummer steht hinter dem Datum, irgendwo im selben Satz.
    abschnitte = []
    for treffer in _ADMIS_SPAN_RE.finditer(text):
        # Zeilenumbrüche und eingeschobene Seitenköpfe zerreißen den Satz; am
        # Satzende abschneiden, sonst zieht der Folgeabschnitt („Commission
        # reply, received on 20 June 2025") ein fremdes Datum herein.
        satz = re.split(r"\.\s", re.sub(r"\s+", " ", treffer.group(1)))[0]
        paare = [p for p in _PAAR_RE.findall(satz) if p[1].lower() in _MONAT_EN]
        abschnitte.append(paare)
        for tag, monat, jahr, num in paare:
            if num == nummer:
                return _iso(tag, monat, jahr)
    # A: nur wenn das Dokument nachweislich EINE Petition behandelt und es
    # genau EINEN Vermerk mit genau EINEM Datum gibt.
    betreff = _BETREFF_RE.search(text)
    nummern = set(_NUMMER_RE.findall(betreff.group(1) if betreff else text[:1500]))
    if (nummern == {nummer} and len(abschnitte) == 1
            and len(abschnitte[0]) == 1 and not abschnitte[0][0][3]):
        tag, monat, jahr, _ = abschnitte[0][0]
        return _iso(tag, monat, jahr)
    return None


def _TITEL_NENNT(nummer: str) -> re.Pattern:
    """Nennt ein Registertitel DIESE Petition?

    ⚠️⚠️ Die Zeichenkette `f"Petition No {nummer}"` war zu eng und hat am
    6.9.2026 gemessen **9 von 31** vorhandenen Mitteilungen still verworfen.
    Der Registertitel kennt dieselbe Formvielfalt wie die Petitionsseite:

        NOTICE TO MEMBERS Petition No 0179/2022 by …      (traf schon)
        NOTICE TO MEMBERS Petition 0643/2013 by …         (ohne „No", 10 von 12)
        NOTICE TO MEMBERS Petition No. 1989/2014 by …     (mit Punkt)
        Petition 0169/2019, by P. T. (Bulgarian), …       (ohne Kopfzeile)

    Die Nummer bleibt Pflicht — sie ist der ganze Grund für die Prüfung: ein
    Suchtreffer kann eine FREMDE Petition betreffen (bei 0733/2024 kam eine
    Mitteilung zu 1140/2022 mit). Gelockert wird nur das Kürzel davor.
    `re.escape`, weil die Nummer einen Schrägstrich enthält."""
    return re.compile(r"Petition\s+(?:No\.?\s*)?" + re.escape(nummer))


def _notice_finden(fetcher: core.Fetcher, num: str, jahr: str) -> dict:
    """Die Mitteilung an die Mitglieder im Dokumentenregister suchen.

    Rückgabe: ``{"pdf": {sprache: adresse}, "ref": …}`` oder ``{}``.

    ⚠️⚠️ Die Anführungszeichen um die Nummer sind tragend: `0884/2022` als
    Volltext liefert 10.000 Treffer fast reines Rauschen, `"0884/2022"` als
    Phrase zehn, alle aus dem Petitionsausschuss. Die naheliegende Titelsuche
    (`title` statt `fulltext`) ist die SCHLECHTERE — sie zerlegt die Nummer
    ebenfalls: 10.000 Treffer, einer davon richtig.

    ⚠️ Ein Treffer kann eine FREMDE Petition betreffen (bei 0733/2024 kam eine
    Mitteilung zu 1140/2022 mit), deshalb wird der englische Titel gegen die
    angeforderte Nummer geprüft — nicht „nimm das erste CM"."""
    if not fetcher.allowed(REGISTER_URL):
        log(f"  robots.txt verbietet das Dokumentenregister: {REGISTER_URL}")
        return {}
    nummer = f"{num}/{jahr}"
    try:
        resp = fetcher.session.post(
            REGISTER_URL,
            json={"fulltext": {"value": f'"{nummer}"'},
                  "currentPage": 1, "nbRows": 50},
            timeout=core.REQUEST_TIMEOUT)
        time.sleep(fetcher.delay)
    except Exception as exc:                     # Netzfehler jeder Art
        log(f"  Dokumentenregister nicht erreichbar ({exc}) – "
            f"kein Zulässigkeitsdatum für {nummer}.")
        return {}
    if not resp.ok:
        return {}
    try:
        daten = resp.json()
    except ValueError:
        return {}

    bester: dict = {}
    for eintrag in daten.get("references") or []:
        if eintrag.get("codeFamily") != "CM":
            continue
        pdf: dict[str, str] = {}
        passt = False
        for fragment in eintrag.get("fragments") or []:
            for fassung in fragment.get("versions") or []:
                sprache = (fassung.get("language") or "").lower()
                # ⚠️ Die Titel kommen in wechselnden Sprachen zurück
                # (bulgarisch, tschechisch, dänisch …). Ohne die Einschränkung
                # auf EN vergleicht man gegen einen Titel, in dem die Nummer
                # anders geschrieben steht.
                if sprache == "en" and _TITEL_NENNT(nummer).search(
                        fassung.get("title") or ""):
                    passt = True
                for datei in fassung.get("fileInfos") or []:
                    if (datei.get("typeDoc") == "application/pdf"
                            and datei.get("url")):
                        # ⚠️ Ältere Einträge nennen die Datei noch mit http:// —
                        # ohne diese Berichtigung endet der Abruf in einem 301
                        # und liefert nichts (so ist mir 0855/2016 als „fehlt"
                        # durchgerutscht).
                        pdf[sprache] = datei["url"].replace(
                            "http://", "https://", 1)
        # Zu einer Petition kann es MEHRERE Mitteilungen geben (Erst- und
        # Folgefassung, bei 0884/2022 gemessen). Die jüngste gewinnt.
        if passt and pdf and (eintrag.get("dateDocu") or 0) >= bester.get("stand", -1):
            bester = {"pdf": pdf, "ref": eintrag.get("reference"),
                      "stand": eintrag.get("dateDocu") or 0}
    return bester


def _pdf_text(fetcher: core.Fetcher, url: str) -> str:
    """Text eines PDFs. Leer, wenn Abruf oder Werkzeug fehlen — nie ein Abbruch:
    ein fehlendes Datum ist hinnehmbar, ein abgebrochener Lauf nicht."""
    global _PDFTOTEXT_GEMELDET
    if not shutil.which("pdftotext"):
        if not _PDFTOTEXT_GEMELDET:
            log("  pdftotext fehlt (Paket poppler-utils) – Zulässigkeitsdaten "
                "werden übersprungen, alles andere läuft normal weiter.")
            _PDFTOTEXT_GEMELDET = True
        return ""
    resp = fetcher.get(url)
    # ⚠️ Auf den Inhalt prüfen, nicht auf den Statuscode: eine Sperrseite kommt
    # mit HTTP 200/202 und läse sich sonst wie ein Erfolg.
    if resp is None or not resp.ok or not resp.content.startswith(b"%PDF"):
        return ""
    with tempfile.NamedTemporaryFile(suffix=".pdf") as tmp:
        tmp.write(resp.content)
        tmp.flush()
        try:
            fertig = subprocess.run(["pdftotext", "-layout", tmp.name, "-"],
                                    capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            return ""
    return fertig.stdout if fertig.returncode == 0 else ""


def _mitteilung_anreichern(fetcher: core.Fetcher, rec: dict, slug: str,
                           vorher: dict | None = None) -> None:
    """`start_date` auf das Zulässigkeitsdatum setzen und die amtliche
    Mitteilung verlinken — beides nur, wenn es sie gibt.

    ⚠️⚠️ Die Übernahme aus `vorher` ist nicht bloß Sparsamkeit: ohne sie
    schriebe der nächste Lauf das JAHR aus parse_detail zurück. `core.upsert`
    übernimmt jeden Schlüssel, den der neue Satz mitbringt — ein einmal
    gefundenes tagesgenaues Datum wäre also nach dem nächsten Lauf wieder weg.

    ⚠️ Ohne Fund wird NICHTS gesetzt: `start_date` bleibt das Jahr aus der
    Petitionsnummer. Der Bestand ist damit bewusst gemischt (tagesgenau, wo es
    eine Mitteilung gibt, sonst jahresgenau) — die Mitteilung entsteht erst mit
    der Kommissionsantwort, also Monate nach der Zulässigkeit, und für frische
    Petitionen gibt es sie gar nicht."""
    num, jahr = slug.split("-")
    nummer = f"{num}/{jahr}"
    alt = vorher or {}
    datum = alt.get("start_date")
    adressen = alt.get("notice_url")
    if not (isinstance(datum, str) and len(datum) == 10
            and isinstance(adressen, dict) and adressen):
        fund = _notice_finden(fetcher, num, jahr)
        adressen = fund.get("pdf") or {}
        datum = None
        if adressen:
            # ⚠️ Ausgewertet wird die ENGLISCHE Fassung – der Ausdruck kennt nur
            # englische Monatsnamen. Verlinkt wird gleich trotzdem die Fassung
            # in der Sprache des Datensatzes.
            text = _pdf_text(fetcher, adressen.get("en")
                             or next(iter(adressen.values())))
            datum = _zulaessig_ab(text, nummer) if text else None
            if not datum:
                log(f"  {nummer}: Mitteilung {fund.get('ref')} gefunden, aber "
                    f"kein eindeutiges Zulässigkeitsdatum – bleibe beim Jahr.")
    if not adressen:
        return
    rec["notice_url"] = adressen
    if datum:
        rec["start_date"] = datum

    def anhaengen(ziel: dict, sprache: str) -> None:
        # 11 von 12 Mitteilungen haben eine deutsche Fassung (gemessen
        # 5.9.2026); wo nicht, führt der Link auf die englische.
        adresse = (adressen.get(sprache) or adressen.get("en")
                   or next(iter(adressen.values())))
        if not ziel.get("description_full"):
            return
        # ⚠️⚠️ Die Beschriftung ist ABSICHTLICH so knapp wie beim Petitions-PDF
        # darüber: core.make_tags() liest description_full mit, und Wörter ab
        # VIER Zeichen werden zu anklickbaren Schlagwörtern (petitions_core.py,
        # Wortlänge < 4 wird übersprungen). „CM" und Ziffernfolgen können das
        # per Bauart nicht — eine wortreichere Beschriftung („Mitteilung",
        # „Notice") wäre dagegen ein Schlagwort-Kandidat und müsste vorher
        # gegen den echten Bestand gemessen werden.
        ziel["description_full"] += (
            f'<p><a href="{core._esc(adresse)}" target="_blank" '
            f'rel="noopener">CM {core._esc(num)}/{core._esc(jahr)}</a></p>')

    anhaengen(rec, rec.get("lang") or HAUPTSPRACHE)
    for sprache, block in (rec.get("i18n") or {}).items():
        anhaengen(block, sprache)


# ----------------------------------------------------------------------------
# Entdeckung
# ----------------------------------------------------------------------------
def _suche_land(fetcher: core.Fetcher, land: str,
                found: dict[str, dict]) -> tuple[int, bool]:
    """Eine Länder-Suche; ergänzt `found`. Gibt (neue Treffer, Nutzseite?)
    zurück — `Nutzseite` heißt: mindestens ein Abruf kam mit HTTP 200 an.
    pageSize wird erhöht, bis keine neuen Treffer mehr kommen."""
    vorher = len(found)
    size = PAGE_SIZE_START
    nutzseite = False
    while size <= PAGE_SIZE_MAX:
        resp = fetcher.get(LIST_URL.format(land=land, size=size))
        if resp is None or not resp.ok:
            break
        # ⚠️⚠️ Nicht `resp.ok` als Nutzseiten-Kennzeichen nehmen: `ok` ist
        # jedes `status < 400`, also auch die **202** der AWS-WAF am Laufort —
        # genau der Zustand, der hier unterscheidbar werden soll. Verwertbar
        # ist nur 200. Begründung und Messwerte in core.entdeckung.
        nutzseite = nutzseite or resp.status_code == 200
        added = treffer = 0
        for m in NUMBER_HREF_RE.finditer(resp.text):
            treffer += 1
            slug = f"{m.group(1)}-{m.group(2)}"
            if slug not in found:
                found[slug] = {}
                added += 1
        # ⚠️ Abbruch am TREFFER dieser Seite, nicht an len(found): letzteres
        # zählt über alle Länder mit und stünde nach ein paar Ländern immer
        # über `size` — die Schleife liefe dann für jedes Land bis zum Deckel.
        if added == 0 or treffer < size:
            break                        # alle Ergebnisse dieses Landes erfasst
        size *= 2
    return len(found) - vorher, nutzseite


def discover_slugs(fetcher: core.Fetcher) -> dict[str, dict]:
    """{slug: {}} über ALLE Mitgliedstaaten (Status AVAILABLE).

    ⚠️ Je Land eine eigene Suche — Begründung bei EU_LAENDER: ohne Länderfilter
    deckelt pageSize bei 1000 und man erführe nie, ob mehr da ist."""
    found: dict[str, dict] = {}
    prog(phase="discover", current=0, total=len(EU_LAENDER),
         message="Sammle Petitionen …")
    je_land: dict[str, int] = {}
    nutzseiten = 0
    for i, land in enumerate(EU_LAENDER, 1):
        je_land[land], nutzseite = _suche_land(fetcher, land, found)
        nutzseiten += nutzseite
        prog(current=i, total=len(EU_LAENDER),
             message=f"{land} · {len(found)} Petitionen bisher")
    # Die Aufschlüsselung gehört ins Protokoll: ein Land, das plötzlich 0
    # liefert, ist in einer Gesamtzahl nicht zu sehen.
    log("Suche je Land: " + " ".join(f"{k}·{v}" for k, v in je_land.items() if v))
    leer = [k for k, v in je_land.items() if not v]
    if leer:
        log(f"  ohne Treffer: {', '.join(leer)}")
    log(f"Suche: {len(found)} Petitionen aus {len(EU_LAENDER)} Ländern "
        f"(AVAILABLE). Nutzseiten (HTTP 200): "
        f"{nutzseiten}/{len(EU_LAENDER)}.")
    # Diese Suche ist die einzige Entdeckung – es gibt keinen zweiten Zweig,
    # der ihren Ausfall auffangen und damit verdecken würde. Heikel ist dabei
    # die Abbruchbedingung oben: greift NUMBER_HREF_RE nach einem Umbau der
    # Trefferliste nicht mehr, ist added == 0, die Schleife endet ORDENTLICH,
    # und der Lauf meldet keinen Fehler – er findet nur nichts.
    # Schwelle: bis 4.9.2026 stand hier 10, gemessen an den 91 deutschen
    # Petitionen. Mit 27 Ländern ist der Sockel deutlich höher — allein DE 91,
    # AT 19, NL 20, ES 467 (gemessen). 50 liegt weit unter jeder plausiblen
    # Summe und meldet trotzdem, wenn die Suche reihenweise ausfällt.
    # ⚠️ Eine Gesamtzahl verdeckt den Ausfall EINZELNER Länder; die stehen
    # deshalb oben im Protokoll, Land für Land.
    # ⚠️⚠️ `abrufe`/`abrufe_ok` trennen „Muster greift nicht mehr" von „gar
    # nicht angekommen". Anlass ist der Bericht vom 30.11.2026: dort stand
    # „0 Treffer – Zweig vermutlich ausgefallen (Seitenumbau?)", während von
    # hier dieselbe Adresse HTTP 200 mit 89 DE-Slugs lieferte — am Laufort
    # antwortet die WAF mit 202. Die Zeile erscheint überhaupt nur, wenn der
    # Host NICHT ausgelassen wurde (core.host_gesperrt), die robots.txt war
    # also lesbar und der Lauf lief weiter.
    core.entdeckung("Länder-Suche (Status AVAILABLE)", len(found),
                    erwartet_min=50,
                    name_en="per-country search (status AVAILABLE)",
                    abrufe=len(EU_LAENDER), abrufe_ok=nutzseiten)
    return found


# ----------------------------------------------------------------------------
# Detailseite parsen
# ----------------------------------------------------------------------------
def parse_detail(html: str, url: str, slug: str,
                 lang: str = HAUPTSPRACHE) -> dict:
    """Die Detailseite hat kaum nutzbare CSS-Klassen; geparst wird über die
    Text-Segmente (get_text mit |-Trenner). Der Titel ist das erste Segment
    "Petition Nr. …" bzw. "Petition No …"; die Zusammenfassung folgt auf das
    ZWEITE Vorkommen der Überschrift "Zusammenfassung der Petition" /
    "Petition Summary" (das erste gehört zur Kopf-Wiederholung).

    `lang` wählt die Beschriftungen aus SPRACHE – die Seitenstruktur ist in
    allen Amtssprachen dieselbe, nur die Wörter wechseln."""
    L = SPRACHE[lang]
    soup = BeautifulSoup(html, "html.parser")
    rec: dict = {}
    text = soup.get_text("|", strip=True)
    segs = [s.strip() for s in text.split("|") if s.strip()]

    title_seg = next((s for s in segs
                      if L["titel_start"].match(s)), None)
    m = L["titel_re"].match(title_seg) if title_seg else None
    if m:
        rec["title"] = f"Petition {m.group(1)}: {m.group(3).strip()[:250]}"
        rec["started_by"] = m.group(2).strip()[:200]
    elif title_seg:
        # Muster griff nicht, aber ein Titelsatz IST da: lieber den ganzen,
        # etwas behördlichen Satz zeigen als ihn gegen "Petition 0855/2016"
        # einzutauschen. Eine neue Formulierung der Quelle kostet dann Schönheit,
        # nicht Inhalt.
        rec["title"] = title_seg.strip()[:280]
    else:
        rec["title"] = f"Petition {slug.replace('-', '/')}"

    # Feld-Paare ("Themenbereiche|:|Wert") aus dem Fließtext ziehen.
    # Diese Tabelle ist der VERLÄSSLICHE Teil der Seite: am 8.8.2026 trugen
    # 91 von 91 Petitionen sowohl "Themenbereiche" als auch "Name" – anders
    # als der Titelsatz, dessen Formulierung schwankt.
    def field(label: str) -> str | None:
        m2 = re.search(rf"{re.escape(label)}\|:\|+([^|]+)", text)
        return m2.group(1).strip() if m2 else None

    # Dieselbe Tabelle einmal VOLLSTÄNDIG ernten, nicht nur die zwei Felder, die
    # wir lesen. Kostet keinen Zusatzabruf und ist die Grundlage für den Melder
    # „Neues Feld auf der Quellseite" (core.felder_melden am Laufende).
    # ⚠️ Die Ernte darf NICHT von SPRACHE abhängen: sonst fände sie nur, wonach
    # ohnehin schon gesucht wird — und ein neues Feld ist per Definition eines,
    # nach dem niemand sucht.
    core.felder_gesehen(m3.group(1).strip()
                        for m3 in FELD_LABEL_RE.finditer(text))

    rec["category"] = field(L["themen"])
    # ✅ 4.9.2026: Der Filter IST gelockert (Suche je Land, siehe EU_LAENDER) —
    # hier steht jetzt wirklich das Land der Petition, nicht mehr bei jeder
    # dasselbe. Genau dafür wurde der Wert am 30.8. vorsorglich mitgeschrieben,
    # als die Trefferliste noch auf countries=DE stand.
    # ⚠️ Bewusst der WORTLAUT der Seite, kein ISO-Kürzel: die Quelle nennt
    # „Deutschland"/„Germany", je nach Sprachfassung. Daraus ein „DE“ zu machen
    # wäre eine Zuordnung, die niemand geprüft hat.
    rec["country"] = field(L["land"])
    status_seg = next((s for s in segs if s.startswith("Status:")), "")
    status_txt = status_seg.removeprefix("Status:").strip()

    # Zusammenfassung. Die Überschrift "Petition Summary" steht MEHRFACH auf der
    # Seite: einmal im Sprungmenü am Kopf, einmal über dem eigentlichen Text.
    # Auf das erste Vorkommen folgt der Titel der Petition ("Petition No …"),
    # und der ist mit über 120 Zeichen lang genug, um die frühere Suche schon
    # dort zu beenden — gespeichert wurde dann der Titel statt der
    # Zusammenfassung. Nachgewiesen am 3.8.26 an 0474/2026: in der App stand
    # als Kurzbeschreibung wörtlich die Überschrift.
    # Jetzt werden ALLE Vorkommen eingesammelt, Titelwiederholungen verworfen
    # und der längste Rest genommen; die eigentliche Zusammenfassung ist auf
    # dieser Seite immer der längste Textblock.
    kandidaten: list[str] = []
    for i, s in enumerate(segs):
        if s != L["summary_h"]:
            continue
        for t in segs[i + 1:i + 5]:
            if len(t) > 120 and not L["titel_start"].match(t):
                kandidaten.append(t)
    summary = max(kandidaten, key=len) if kandidaten else None
    # Der Text ist auf der Seite DOPPELT maskiert ("&amp;#39;" im Quelltext).
    # get_text() löst eine Stufe auf, übrig bleibt sichtbares "&#39;" mitten im
    # Satz. Die zweite Stufe deshalb hier.
    if summary and "&" in summary:
        summary = html_unescape(summary)
    if summary:
        rec["description_full"] = f"<p>{core._esc(summary)}</p>"
        rec["summary"] = (summary[:200] + "…") if len(summary) > 200 else summary

    # Amtliche PDF-Fassung verlinken (Nutzerwunsch 30.8.2026). Sie enthält den
    # Wortlaut als Dokument und ist ohne Login abrufbar.
    #
    # ⚠️ Der Link hängt AUSSERHALB des `if summary`-Zweigs: er steht auch dann
    # zu, wenn die Zusammenfassung fehlt — gerade dann ist er am nützlichsten,
    # weil die Beschreibung sonst leer bliebe.
    # ⚠️ Adresse selbst gebaut, nicht von der Seite übernommen: dann kann keine
    # fremde Adresse aus fremdem Inhalt hier landen (dieselbe Vorsorge wie
    # core.eigene_adresse). `_esc` bleibt trotzdem drum herum — die Adresse
    # geht in ein Attribut, und `&` darin muss maskiert sein, sonst zerfällt
    # das HTML still.
    # ⚠️ rel="noopener" gehört dazu, target="_blank" öffnet sonst ein Fenster
    # mit Zugriff auf window.opener. sanitize_fragment setzt für fremde Texte
    # dasselbe Paar; hier bauen wir den Link selbst, also auch die Absicherung.
    # ⚠️⚠️ Die Beschriftung ist ABSICHTLICH so knapp — „PDF" plus Nummer.
    # core.make_tags() leitet die Schlagwörter aus title + summary +
    # description_full ab, dieser Linktext landet also mit darin. Eine schöne
    # Beschriftung erzeugt prompt Müll-Schlagwörter: am echten Bestand gemessen
    # hätte „Official version of this petition as PDF" bei 17 von 98 Sätzen
    # „Official" und „Version" als Schlagwort erzeugt, „Amtliche Fassung …"
    # entsprechend „Amtliche", „Original-PDF" sogar sich selbst.
    # Mit „PDF 0474/2026" sind es 0: „PDF" bleibt unter der Mindestlänge von
    # vier Zeichen, die Zahlen fallen als Ziffernfolgen heraus.
    # ➡️ Wer das hier hübscher formulieren will, misst vorher make_tags() gegen
    # den echten Bestand — sonst stehen die neuen Wörter danach in der
    # Schlagwortwolke und sind über die Filter anklickbar.
    num, jahr = slug.split("-")
    pdf = core._esc(_pdf_url(slug, lang))
    rec["description_full"] = (rec.get("description_full") or "") + (
        f'<p><a href="{pdf}" target="_blank" rel="noopener">'
        f'PDF {core._esc(num)}/{core._esc(jahr)}</a></p>')

    rec["recipient"] = L["empfaenger"]
    # Gemeinsame Kennung aller Sprachfassungen: die Petitionsnummer. Sie ist
    # in jeder der 24 Amtssprachen dieselbe. Gebraucht wird sie nur, falls je
    # zwei Sprachfassungen als GETRENNTE Sätze in den Bestand geraten — der
    # Regelfall ist, dass scrape_petition beide in einen Satz legt.
    rec["campaign_id"] = f"europarl:{slug}"
    # Startdatum: NUR das Jahr. Mehr gibt die Quelle an dieser Stelle nicht her —
    # die Zahl stammt aus der Petitionsnummer (0474/2026), nicht von der Seite.
    #
    # ⚠️⚠️ Bis zum 30.8.2026 stand hier f"{year}-01-01" und behauptete damit den
    # 1. Januar. Das ist kein Rundungsfehler, sondern eine Tatsachenbehauptung:
    # die App zeigt den Wert tagesgenau an, und gemessen an sechs Jahrgängen lag
    # er um +1 bis +345 Tage daneben. Ein fehlender Monat ist sichtbar, ein
    # erfundener nicht — dieselbe Entscheidung wie bei der Jahresform von
    # openPetition (siehe openpetition_scraper._startdatum).
    #
    # ⚠️ Folgen, vor der Umstellung gemessen und bewusst so gewollt:
    #   · `date.fromisoformat("2026")` wirft ValueError → Prüfung (e) in
    #     petitions_core setzt alter=None und überspringt europarl still. Das
    #     ist hier richtig: ein Jahreswert kann per Bauart nie „frisch" sein und
    #     hätte den Melder sonst neun von zwölf Monaten blinken lassen.
    #   · Der Stringvergleich trägt weiter ("2026" > "2025-12-31"), Sortierung
    #     und der Frische-Vergleich der App bleiben also heil.
    #   · fmtDate() in der App musste mitwachsen, sonst zeigte sie GAR NICHTS
    #     statt "2026" (der Regex verlangte YYYY-MM-DD).
    if re.fullmatch(r"\d{4}", year := slug.split("-")[1]):
        rec["start_date"] = year
    rec["url"] = url
    rec["kind"] = "petition"
    if status_txt:
        rec["updates"] = [{"timestamp": now_iso()[:19],
                           "text": f"Status: {status_txt}"}]
    return rec


def _status_stempel_behalten(alt: dict | None, rec: dict | None) -> None:
    """Den Status-Eintrag nur bei einer ECHTEN Änderung neu stempeln.

    `parse_detail` baut `updates` bei jedem Abruf neu, mit frischem
    Zeitstempel — der Text ist aber fast immer derselbe. Gemessen am
    6.10.2026 über fünf aufeinanderfolgende Pflege-Läufe: **338 von 1911**
    Sätzen trugen je Lauf eine Änderung, die keine war (identischer Text,
    nur anderer Zeitstempel; 327× „Status: Available to supporters"). Der
    Stempel behauptete damit eine Neuigkeit zum Zeitpunkt des Nachsehens.

    Bleibt der alte Stempel stehen, nennt er stattdessen, **seit wann** der
    Status gilt. Nur für die Nachprüfung bekannter Sätze nötig; neue Sätze
    haben keinen Vorwert, dort ist `alt` None und die Funktion tut nichts.

    ⚠️ Datensicher, weil `core.upsert` leere/fehlende Werte verwirft statt
    sie zu übernehmen (`if val not in (None, "", [], {})`) — ein
    weggelassenes Feld behält also seinen Bestandswert. Würde upsert
    stattdessen überschreiben, löschte dieser Weg die Einträge.
    ⚠️ Die Textliste wird verglichen, nicht die Einträge: der Zeitstempel ist
    genau das Feld, das sich unterscheiden DARF.
    """
    if not alt or not rec:
        return

    def texte(liste) -> list:
        if not isinstance(liste, list):
            return []
        return [u.get("text") for u in liste if isinstance(u, dict)]

    neu, vorher = texte(rec.get("updates")), texte(alt.get("updates"))
    if neu and neu == vorher:
        rec.pop("updates", None)


# Welche Felder eine Fremdsprache mitbringt.
#
# ⚠️⚠️ "category" gehört NICHT dazu, und der Versuch ist am 8.8.2026 GEMESSEN
# gescheitert — nicht vermutet. Er sah zunächst gut aus: die Quelle liefert das
# Feld in beiden Sprachen, wir holen die englische Seite ohnehin, und in
# app.js sind Anzeige und Filter getrennt (der Klick übergibt den Rohwert).
# Nur stimmt die Zuordnung nicht:
#
#   Das Feld ist MEHRWERTIG. Petition 2517/2025 trägt fünf Themenbereiche, und
#   parse_detail nimmt je Sprache den ERSTEN. Die Reihenfolge ist aber je
#   Sprache eine andere — an fünf Petitionen nachgezählt, alle mit gleich
#   langen Listen und durchweg abweichender Ordnung:
#
#     DE 0: Grundrechte                    EN 0: Equal Opportunities and Gender
#     DE 1: Persönliche Angelegenheiten    EN 1: Personal Matter
#     DE 2: Justiz                         EN 2: Fundamental Rights
#
#   Gepaart würde also "Grundrechte" mit "Equal Opportunities and Gender" —
#   eine falsche Übersetzung, und die ist schlechter als gar keine. Ein
#   gemeinsamer Schlüssel (Themen-ID) steht auf der Seite nicht; über die
#   Position lässt sich nichts retten.
#
# ⬜ NEBENBEFUND, ÄLTER ALS DIESE SITZUNG: dass nur der erste von bis zu fünf
# Themenbereichen gespeichert wird, ist auch einsprachig eine willkürliche
# Auswahl. Wer das angeht, muss `category` zu einer Liste machen — das berührt
# Filter, Zählung und Verwandtschaftsrechnung und ist eine eigene Aufgabe.
I18N_FELDER = ("title", "summary", "description_full", "url")

# Titel + Nummer aus einer Trefferliste. Beides in EINEM Ausdruck, damit die
# Zuordnung nicht über die Reihenfolge läuft — die Suche liefert auch fremde
# Nummern (bei „0532/2015" kamen 0532/2020 und 0532/2021 mit).
_LIST_TITEL_RE = re.compile(
    r'petitionNumber=(\d{4})%252F(\d{4})"[^>]*>\s*'
    r'<span class="petition_title">(.*?)</span>', re.S)
# Wortlaut der Login-Schranke; steht so auf der Seite und dient als Beleg,
# dass wirklich sie es ist und nicht irgendeine andere leere Antwort.
_LOGIN_MARKER = "You must create a user account"


def _listentitel(fetcher: core.Fetcher, slug: str, lang: str) -> str | None:
    """Titel aus der öffentlichen Trefferliste holen — der Rückfall, wenn die
    Detailseite eine Anmeldung verlangt.

    ⚠️ Gemessen 7.9.2026: sechs Petitionen (0227/2022 und fünf aus 2015)
    liefern statt der Petition eine Login-Aufforderung — HTTP 200, überall
    dieselben 78.783 Zeichen, kein `petition-data`. Ihr **Titel steht aber
    öffentlich in der Trefferliste**. Ohne diesen Rückfall fehlen sie im
    Bestand ganz (fünf von ihnen) oder bleiben ein Rumpf (0227/2022, seit dem
    6.7.2026 nur „Petition 0227/2022" ohne Text).

    Kostet EINEN Abruf und nur im Fehlerfall: die Liste wird über `keyWords`
    gezielt nach der Nummer gefragt, nicht Land für Land geholt.
    ⚠️ Die Suche liefert auch ähnliche Nummern — deshalb wird die Nummer
    verglichen, statt den ersten Treffer zu nehmen."""
    num, jahr = slug.split("-")
    url = (LIST_URL.format(land="", size=20)
           .replace("/petitions/de/", f"/petitions/{lang}/", 1)
           .replace("keyWords=", f"keyWords={quote(f'{num}/{jahr}')}", 1))
    resp = fetcher.get(url)
    if resp is None or not resp.ok:
        return None
    for a, b, roh in _LIST_TITEL_RE.findall(resp.text):
        if a == num and b == jahr:
            titel = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", roh)).strip()
            return titel.replace("\xa0", " ") or None
    return None


def _hole_sprache(fetcher: core.Fetcher, slug: str, lang: str):
    """Eine Sprachfassung abrufen. Gibt (zustand, rec) zurück, wobei zustand
    aus "vorhanden" | "fehlt" | "login" | "ungeklärt" | "offline" | "error"
    stammt. "login" heißt: die Seite existiert, verlangt aber eine Anmeldung —
    dann trägt die öffentliche Trefferliste immerhin noch den Titel.

    ⚠️ Die Unterscheidung zwischen "fehlt" und "ungeklärt" ist nicht Kosmetik:
    die App zeigt zu einer fehlenden deutschen Fassung ein Abzeichen mit dem
    Satz, die Petition liege dort nicht vor. Steht dahinter in Wahrheit ein
    gescheiterter Abruf, behauptet die Oberfläche etwas Falsches. Ein leeres
    Feld ist KEIN Beleg für ein fehlendes Original – bei WeMove stammen die
    leeren Titel nachweislich vom Bot-Checkpoint, während die deutsche Seite
    einen guten Titel trägt."""
    url = _detail_url(slug, lang)
    resp = fetcher.get(url)
    if resp is None:
        return "ungeklärt", None
    if resp.status_code in (404, 410):
        return "fehlt", None
    if not resp.ok:
        return "ungeklärt", None
    # Ein 200 OHNE Petitionsinhalt ist kein Beleg für "verschwunden": das
    # Portal liefert bei Störungen/Sperren ebenfalls 200 mit Fehlerseite.
    # Solche Antworten daher als ungeklärt behandeln (Datensatz unverändert),
    # NICHT als offline – sonst kippt ein Ausfall den ganzen Bestand.
    if SEITE_MARKER not in resp.text:
        # ⚠️⚠️ Die Login-Schranke wird EIGENS gemeldet und nicht mit einer
        # Störung in einen Topf geworfen. Sonst deckte der Titel-Rückfall
        # jeden Ausfall zu: der Satz bekäme „online" statt eines Fehlers, und
        # ein reihenweiser Ausfall der Detailseiten bliebe unsichtbar.
        if _LOGIN_MARKER in resp.text:
            return "login", None
        return "ungeklärt", None
    return "vorhanden", parse_detail(resp.text, url, slug, lang)


def _nur_listentitel(fetcher: core.Fetcher, slug: str) -> dict | None:
    """Rumpf-Datensatz aus dem Listentitel, wenn die Detailseite gesperrt ist.

    Gibt None zurück, wenn auch die Liste nichts hergibt — dann bleibt es beim
    bisherigen Verhalten (Fehler, Datensatz unverändert).

    ⚠️⚠️ Gesetzt wird NUR der Titel (plus Einreicher und das Jahr aus der
    Nummer), ausdrücklich KEIN Beschreibungstext. Ein selbstgeschriebener
    Hinweis wie „nur nach Anmeldung einsehbar" landete sonst in
    `description_full` — und `core.make_tags()` liest genau dieses Feld und
    machte daraus Schlagwörter. Genau so entstanden am 30.8.2026 bei 17 von 98
    Sätzen Müll-Schlagwörter aus einer gut gemeinten Linkbeschriftung.
    Ein leeres Textfeld ist ehrlich; ein erfundenes wäre es nicht."""
    titel = _listentitel(fetcher, slug, HAUPTSPRACHE)
    if not titel:
        return None
    L = SPRACHE[HAUPTSPRACHE]
    rec: dict = {"lang": HAUPTSPRACHE}
    m = L["titel_re"].match(titel)
    if m:
        # Gleiche Zerlegung wie in parse_detail, damit der Satz sich von einem
        # normal gescrapten nicht unterscheidet.
        rec["title"] = f"Petition {m.group(1)}: {m.group(3).strip()[:250]}"
        rec["started_by"] = m.group(2).strip()[:200]
    else:
        rec["title"] = titel[:280]
    rec["start_date"] = slug.split("-")[1]
    log(f"  {slug}: Detailseite verlangt Anmeldung – Titel aus der "
        f"Trefferliste übernommen, ohne Beschreibungstext.")
    return rec


def scrape_petition(fetcher: core.Fetcher, slug: str,
                    vorher: dict | None = None) -> tuple[str, dict | None]:
    """Hauptsprache holen, danach die übrigen Sprachen nach rec["i18n"].

    Die Hauptsprache entscheidet über den Datensatz: fehlt sie, gibt es nichts
    auszuliefern. Eine fehlgeschlagene Fremdsprache kostet dagegen nur die
    Übersetzung, nie den Satz.

    `vorher` ist der bisher gespeicherte Satz (oder None). Er dient allein
    dazu, ein bereits gefundenes Zulässigkeitsdatum nicht erneut nachzuschlagen
    — und, wichtiger, es nicht zu verlieren; siehe _mitteilung_anreichern."""
    zustand, rec = _hole_sprache(fetcher, slug, HAUPTSPRACHE)
    if zustand == "fehlt":
        return "offline", None
    if zustand == "login":
        rec = _nur_listentitel(fetcher, slug)
        if rec:
            return "online", rec
    if zustand != "vorhanden":
        log(f"  unerwartete Antwort für {slug} (kein Petitionstext) – "
            "als Fehler gewertet, Datensatz bleibt unverändert.")
        return "error", None

    rec["lang"] = HAUPTSPRACHE
    # ⚠️ Der Schalter betrifft NUR die Fremdsprachen. Die Hauptsprache ist oben
    # schon geholt – ohne sie gäbe es gar keinen Datensatz.
    if i18nh.aktiv():
        i18n: dict[str, dict] = {}
        i18n_state: dict[str, str] = {}
        for lang in SPRACHEN:
            if lang == HAUPTSPRACHE:
                continue
            st, fremd = _hole_sprache(fetcher, slug, lang)
            i18n_state[lang] = st
            if fremd:
                block = {k: fremd[k] for k in I18N_FELDER if fremd.get(k)}
                if block:
                    i18n[lang] = block
        if i18n:
            rec["i18n"] = i18n
        if i18n_state:
            rec["i18n_state"] = i18n_state
    # ⚠️ ZULETZT, nach den Fremdsprachen: der Link wird an JEDE Sprachfassung
    # angehängt, die es gibt. Stünde das weiter oben, bekäme ihn nur die
    # Hauptsprache.
    _mitteilung_anreichern(fetcher, rec, slug, vorher)
    return "online", rec


# ----------------------------------------------------------------------------
# Ablauf eines Laufs
# ----------------------------------------------------------------------------
def run(args) -> None:
    store = core.load_store(DATA_FILE)
    fetcher = core.Fetcher(delay=args.delay, headers=FETCH_HEADERS)
    ts = now_iso()

    def save(quiet=True, **extra):
        core.save_store(store, DATA_FILE, extra_meta=extra, quiet=quiet)

    known = list(store.keys())
    if known and not args.no_recheck and not args.limit:
        log(f"Prüfe {len(known)} bekannte Petition(en) …")
        prog(phase="check-known", current=0, total=len(known),
             message="Prüfe bekannte Petitionen …")
        for k, slug in enumerate(known, 1):
            prog(current=k, total=len(known), message=slug)
            if core.skip_recent(store.get(slug), args):
                continue
            status, rec = scrape_petition(fetcher, slug, store.get(slug))
            if status == "error":
                continue
            _status_stempel_behalten(store.get(slug), rec)
            core.upsert(store, slug, rec or {}, {}, status, ts,
                        _detail_url(slug))
            save()
            if status == "offline":
                log(f"  OFFLINE: {slug}")

    log("Sammle deutsche Petitionen (Status AVAILABLE) …")
    discovered = discover_slugs(fetcher)
    # Überlebt jeden Abbruch: save_store schreibt _TLS.lauf_meta bei jeder
    # Zwischenspeicherung mit (24.8.2026); der Abschluss-Save gewinnt.
    core.entdeckt_setzen(discovered)
    new_slugs = [s for s in discovered if s not in store]
    if args.limit:
        new_slugs = new_slugs[:args.limit]
    log(f"{len(new_slugs)} neue Petitionen zum Scrapen "
        f"(Gesamt im Store: {len(store)}).")
    prog(phase="scrape", current=0, total=len(new_slugs),
         message="Beginne Scrape …")

    for i, slug in enumerate(new_slugs, 1):
        log(f"({i}/{len(new_slugs)}) {slug}")
        prog(current=i, total=len(new_slugs), message=slug)
        status, rec = scrape_petition(fetcher, slug)
        if status == "error":
            continue
        core.upsert(store, slug, rec or {}, {}, status, ts, _detail_url(slug))
        save()

    # Einmal je Lauf, nicht je Petition: sonst stünde derselbe Fund 91-mal am
    # Lauf. Steht VOR dem Abschluss-Save, damit der Befund noch ins _meta und
    # damit ins Dashboard wandert.
    core.felder_melden(BEKANNTE_FELDER)

    new_petitions = [s for s, r in store.items() if r.get("first_seen") == ts]
    if new_petitions:
        log(f"NEU: {len(new_petitions)} neue Petition(en) in diesem Lauf.")

    prog(message="Speichere & baue HTML …")
    save(quiet=False, new_petitions_last_run=new_petitions,
         available=len(discovered))
    core.write_list_html(PLATFORM)
    log("Fertig (Europäisches Parlament).")


def check(fetcher):
    # ⚠️ Die Erreichbarkeitsprüfung bleibt bewusst auf DEUTSCHLAND: sie soll
    # billig sein (eine Anfrage) und eine bekannte Sollzahl haben. Seit dem
    # 8.8.2026 sind das 91 Petitionen, die Schwelle 10 liegt weit darunter.
    # Über alle 27 Länder zu prüfen kostete 27 Anfragen für dieselbe Aussage.
    return core.check_source(fetcher, LIST_URL.format(land="DE", size=20),
                             NUMBER_HREF_RE, 10, "DE-Petitionen")

PLATFORM = Platform(
    key="europarl",
    # Land steht je Petition in rec["country"], als WORTLAUT der Seite
    # („Deutschland"/„Germany"); core.land_code() vereinheitlicht das beim
    # Veröffentlichen. Heute liefert die Trefferliste nur DE (countries=DE im
    # LIST_URL) — dahinter liegen 27 Mitgliedstaaten, gemessen AT 19, ES 467.
    country_scope="mehrere",
    # 8.8.2026 auf "de", 11.8.2026 zurück auf "en" — Begründung bei
    # HAUPTSPRACHE oben. Kurz: fachlich waren beide Werte vertretbar (das
    # EU-Parlament veröffentlicht in allen 24 Amtssprachen), für die App ist
    # "en" der richtige, weil die Sprache dort eine Auswahldimension ist und
    # Europarl die einzige nicht-deutschsprachige Plattform stellt.
    # ⚠️ Dieser Wert MUSS zu HAUPTSPRACHE passen: er landet als "language" im
    # Manifest, und die App richtet Kachelgruppen, Flagge und die Sprachwahl
    # im Einrichtungs-Assistenten danach aus. Ein Auseinanderlaufen führt zu
    # einer Plattform, die als deutsch beschriftet ist und Englisch anzeigt —
    # genau der Zustand, der live vom 8. bis 11.8.2026 sichtbar war.
    language=HAUPTSPRACHE,
    openness=4,
    openness_wunsch="Die Suche ist server-gerendert und frei zugänglich. Aus "
                    "Rechenzentren heraus antwortet der Host allerdings mit HTTP 202 "
                    "(AWS-WAF) statt mit Inhalt, von gewöhnlichen Anschlüssen aus "
                    "nicht — eine Ausnahme für Lesezugriffe würde reichen. Dazu fehlt "
                    "eine öffentliche Unterstützerzahl, und das Startdatum liegt nur "
                    "jahresgenau vor.",
    openness_note="Offen: offizielle Suche mit Länder-/Statusfilter, server-"
                  "gerendert; Eigenheiten (Load-more-Paginierung, doppelt kodierte "
                  "URLs) und keine öffentliche Unterstützerzahl.",
    openness_note_en="Open: official search with country and status filters, "
                     "server-rendered; quirks (load-more pagination, doubly "
                     "encoded URLs) and no public supporter count.",
    name="Europäisches Parlament",
    eyebrow="EU-Parlament (PETI) · Petitionen aus Deutschland, offen zur Unterstützung",
    source_url=f"https://www.europarl.europa.eu/petitions/{HAUPTSPRACHE}/home",
    data_file=DATA_FILE,
    html_file=HTML_FILE,
    run=run,
    check=check,
)


if __name__ == "__main__":
    import monitor
    monitor.main()

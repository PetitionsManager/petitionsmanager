#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# =============================================================================
#  petitions_core.py  —  Gemeinsames Kernmodul des Petitions-Monitors
# =============================================================================
#
#  Enthält alles Plattform-UNabhängige:
#    - Platform-Beschreibung (Registry-Eintrag pro Plattform)
#    - Fetcher (HTTP mit Drosselung, Retries, robots.txt je Host)
#    - Datenhaltung (JSON-Store mit Upsert, atomares Speichern)
#    - Fortschritts-Status (für /status-Endpoint + Dashboard-Anzeige)
#    - HTML-Erzeugung (Listen-Seite, Dashboard, Platzhalter-Seiten)
#    - Lokaler Monitor-Server (Dashboard + "Jetzt scrapen" je Plattform)
#
#  Plattform-Module (weact_scraper.py, avaaz_scraper.py, …) liefern nur noch:
#    - Discovery (welche Petitionen gibt es?)
#    - Detail-Parsing (Felder aus der Petitionsseite)
#    - eine run(args)-Funktion mit dem Ablauf des Scrape-Laufs
#  und registrieren sich als Platform-Objekt. monitor.py bindet alles zusammen.
#
#  DATENMODELL pro Petition (Key = slug) — identisch für alle Plattformen;
#  Felder, die eine Plattform nicht liefert, bleiben None/leer:
#    slug, url, petition_id, title, started_by, recipient, category,
#    category_url, summary, description_full, image_url, signatures,
#    signatures_history [{checked_at,count}], milestones [{threshold,timestamp}],
#    updates [{timestamp,text}], goal, start_date, status (online|offline),
#    first_seen, last_seen, last_checked, offline_since
# =============================================================================

from __future__ import annotations

import collections as _collections
import datetime as _dt
import json
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import (urljoin, urlparse, quote, unquote,
                          urlencode as _urlencode)

import requests
from bs4 import BeautifulSoup, Comment

# Sonderregeln je Plattform; der Kern reicht sie unter ihrem alten Namen weiter.
from plattform_regeln import (STARTDATUM_KURATIERT_PRAEFIX,
                              STARTDATUM_MONATSGENAU_PRAEFIX,
                              STARTDATUM_VERFAHRENSDATUM)

# ----------------------------------------------------------------------------
# Gemeinsame Konfiguration
# ----------------------------------------------------------------------------
REQUEST_DELAY   = 1.5          # Sekunden Pause zwischen Anfragen (höflich!)
REQUEST_TIMEOUT = 30
MAX_RETRIES     = 3
RESPECT_ROBOTS  = True
ROBOTS_RETRIES  = 2            # Versuche für robots.txt selbst. Ein einzelner
                               # 5xx darf keine ganze Plattform aussetzen lassen
                               # – danach gilt aber konservativ „gesperrt".
# ⚠️ Ein VERBINDUNGSFEHLER ist etwas anderes als ein Statuscode, und bis zum
# 24.8.2026 wurden beide gleich behandelt: zwei Versuche, ~3 s Pause, dann ist
# der Host für den ganzen Lauf weg. Am 24.8. an den echten Antworten gemessen:
#   · action.eko.org         HTTP 429, 31 KB HTML, KEIN Retry-After — die
#     Prüfseite des Vercel-„Security Checkpoint", auch vom Rechner des Nutzers
#     aus. Konstant. Mehr Versuche brächten nichts als Last.
#   · www.europarl.europa.eu HTTP 202, AWS-WAF-JS-Prüfung. Ebenfalls konstant
#     (siehe pm_europarl_waf_gesperrt: 3 Versuche, eine Session, null Cookies).
#   · www.openpetition.de    „Network is unreachable" — von hier aus HTTP 200,
#     in der CI aber in 3 von 12 Nachtläufen tot. Also SPRUNGHAFT.
# Ein Statuscode ist eine Antwort und wiederholt sich; ein Verbindungsabbruch
# ist keine und kann beim nächsten Versuch weg sein. Deshalb bekommt nur der
# zweite mehr Anläufe. Die Ursache des openPetition-Ausfalls ist damit NICHT
# geklärt — die naheliegende IPv6-Vermutung trägt nicht: weact, avaaz und
# 350.org haben ebenfalls AAAA-Einträge und fallen nie aus.
ROBOTS_NETZ_RETRIES = 4        # Versuche, wenn gar keine Antwort ankommt
ROBOTS_NETZ_PAUSE   = 5.0      # Sekunden Grundpause, wächst je Versuch

# Wie viele Archiv-Kandidaten ein Lauf höchstens prüft (siehe wayback_slugs).
# Bei Avaaz stehen rund 1.700 Kandidaten an – die alle in einem Lauf zu prüfen
# dauerte bei 1,5 s Pause über eine Stunde. Der Rückstand wird deshalb über
# mehrere Läufe abgearbeitet; die Warteschlange steht im _meta der Datendatei.
ARCHIVE_BATCH   = 120

# Wie viele Volltexte ein Lauf höchstens nachträgt (siehe bundestag_scraper).
# Der Bundestag listet neben den ~57 laufenden Petitionen rund 7.850 beendete
# und archivierte. Deren Stammdaten (Titel, Sachgebiet, Mitzeichnungen, Frist)
# stehen schon in der Listentabelle; nur "Text der Petition"/"Begründung"
# brauchen je eine Detailseite. Diese Nacharbeit läuft portionsweise über
# mehrere Läufe; die Warteschlange steht im _meta der Datendatei.
BACKFILL_BATCH  = 300
USER_AGENT      = ("Mozilla/5.0 (X11; Linux x86_64) PetitionsMonitor/2.0 "
                   "(privater/gemeinnütziger Zweck)")

DASHBOARD_FILE  = Path("dashboard.html")

# Tags, die in bereinigten Beschreibungen erhalten bleiben (Gliederung!).
# img/figure/figcaption seit dem 29.7.26: die Aufrufe enthalten Pressefotos mit
# Bildunterschrift (foodwatch: <figure> mit dem Foto des kranken Lachses), und
# ohne diese drei Tags blieb davon nichts übrig – der Text sprach von einem
# Bild, das nicht da war. Die App begrenzt die Größe (style.css, .pet__desc img).
ALLOWED_DESC_TAGS = {"h2", "h3", "h4", "p", "ul", "ol", "li",
                     "strong", "em", "b", "i", "br", "a", "blockquote",
                     "img", "figure", "figcaption"}
# ⚠️⚠️ Tags, deren INHALT Quelltext ist und kein Text. Sie müssen GANZ weg
# (decompose), nicht ausgepackt (unwrap) werden — sonst steht ihr Rumpf als
# sichtbarer Absatz in der Beschreibung. Gemessen am 30.8.2026 über alle
# 19.919 ausgelieferten Volltexte: 25 betroffen (0,13 %), darunter die
# Avaaz-Petition „Welt an Trump", die dem Leser ihr komplettes Seiten-CSS
# zeigte („#sign_the_letter_disclaimer { margin-top: 40px; … }").
#
# ⚠️ Der Fehler ist genau deshalb so lange unbemerkt geblieben, weil unwrap()
# für JEDEN ANDEREN Tag richtig ist: <div>, <span>, <table> auspacken heißt
# den Text behalten und die Hülle wegwerfen. Nur bei <style>/<script> ist der
# Inhalt selbst die Hülle. Wer hier etwas ergänzt, prüfe dieselbe Frage:
# steht im Element Text für Menschen oder Anweisungen für den Browser?
CODE_DESC_TAGS = {"style", "script", "noscript", "template", "iframe",
                  "object", "embed", "applet", "svg", "math", "canvas"}
# Davon die Block-Elemente: steht eines an der Wurzel eines Fragments, darf
# sanitize_fragment kein <p> mehr darumlegen (siehe dort).
BLOCK_DESC_TAGS = {"h2", "h3", "h4", "p", "ul", "ol", "blockquote", "figure"}
# Nur zum Erzeugen neuer <p>-Tags in sanitize_fragment. new_tag gibt es allein
# auf einem BeautifulSoup-Objekt, und eines reicht für alle Aufrufe.
_P_SOUP = BeautifulSoup("", "html.parser")


# ----------------------------------------------------------------------------
# Plattform-Beschreibung
# ----------------------------------------------------------------------------
@dataclass
class Platform:
    key: str                       # Kurzname, auch Server-Route /<key>
    name: str                      # Anzeigename (Dashboard-Kachel, Titel)
    source_url: str                # Quelle (Startseite der Plattform)
    html_file: Path                # Listen- bzw. Platzhalter-Seite
    eyebrow: str = ""              # Kopfzeile der Listen-Seite
    data_file: Path | None = None  # None → reiner Platzhalter
    run: Callable | None = None    # run(args); None → reiner Platzhalter
    check: Callable | None = None  # check(fetcher)->(ok:bool, detail:str):
                                   # leichte Erreichbarkeits-/Format-Prüfung der
                                   # Entdeckungsquelle (wenige Requests). Für
                                   # `monitor.py --check` (erkennt kaputte Quellen).
    openness: int = 0              # Ampel 1(rot)–5(grün): Wie kooperativ gibt
                                   # die Plattform ihre Petitionen frei? 0=unbewertet
    openness_note: str = ""        # Kurzbegründung (Tooltip auf der Kachel)
    # Englische Fassung von openness_note (17.9.2026). Ohne sie stand der
    # Tooltip der Ampel auf allen 41 Dashboard-Kacheln in BEIDEN Sprachen
    # deutsch — data-de und data-en trugen denselben Satz.
    # ⚠️ Die Texte sind KEINE Neuschöpfung: sie stehen wortgleich in
    # webapp/platforms.js als PM_PLATFORMS_EN[key].opennessNote, wo die App sie
    # schon seit dem 8.8.2026 liest. Hier stehen sie ein zweites Mal, weil das
    # Dashboard reines Python ist und die 24 sprachabhängigen Schlüssel dort
    # von einem JS-IIFE erzeugt werden — ein Python-Parser käme an sie nicht
    # heran. ⚠️ Wer einen der beiden Orte ändert, muss den anderen mitziehen.
    openness_note_en: str = ""
    # Zweiter Satz im Nerd-Bereich (30.8.2026): was die Plattform VORBILDLICH
    # macht (Ampel 5) bzw. welche konkrete Sperre fallen müsste, damit ein
    # sauberer maschineller Zugriff möglich wäre.
    # ⚠️ Bewusst ein EIGENES Feld statt einer Verlängerung von openness_note:
    # dort steht der IST-Zustand, hier eine Bewertung bzw. eine Bitte. Beides
    # in einem Satz wurde beim Entwurf unlesbar (openPetition kam auf über 300
    # Zeichen), und getrennt lässt sich jedes für sich fortschreiben.
    # ⚠️ Nur BELEGTES hier hinein — gemessene Statuscodes, fehlende Felder,
    # abwesende Indizes. Keine Mutmaßung über Absichten der Plattform: warum
    # jemand eine Sperre betreibt, wissen wir nicht.
    openness_wunsch: str = ""
    language: str = "de"           # Sprache der angezeigten Petitionen (ISO 639-1;
                                   # für Gruppierung/Flagge in der App)

    # Eigene Stufen für den Nachprüfungsabstand, siehe min_interval_fuer().
    # Leer = die allgemeine Staffel (nach 7 Tagen Stillstand alle 7 Tage, nach
    # 30 alle 14). Der Melder für veraltete Zahlen rechnet mit derselben.
    nachpruef_staffel: tuple = ()

    # ---- Landachse (4.9.2026) ------------------------------------------------
    # Zwilling zu `language`, aber mit einem Unterschied, der alles trägt:
    # JEDE Plattform hat eine Sprache, aber nur SECHS von 17 Einträgen kennen
    # überhaupt die Größe „Land". Deshalb reicht ein Kürzel-Feld nicht — ohne
    # die Angabe, WARUM ein Land fehlt, wäre „kein Land" nicht von „Land noch
    # nicht geholt" zu unterscheiden, und die App müsste raten.
    #
    #   country_scope = "keine"    Die Quelle führt die Größe Land nicht.
    #                              Avaaz, WeMove, Ekō, 350.org (je de/en) — acht
    #                              Einträge. Dort ist NICHTS nachzurüsten; die
    #                              Angabe existiert an der Quelle nicht.
    #                              → in der App „International".
    #   country_scope = "fest"     Genau ein Land, von Natur aus. `country` sagt
    #                              welches. Bundestag (amtliche deutsche Stelle),
    #                              WeAct (Campact), innn.it — drei Einträge;
    #                              bei innn.it an 2.056 Adressen geprüft, kein
    #                              einziges Länderstück.
    #   country_scope = "mehrere"  Die Quelle kennt Länder, und sie stehen je
    #                              PETITION in rec["country"]. Change.org/_en,
    #                              europarl, openPetition, foodwatch/_en.
    #
    # ⚠️ „mehrere" heißt NICHT, dass wir die Länder schon haben. Bei openPetition
    # und foodwatch stehen alle Sätze unter /petition/ bzw. /de/ — das Land ist
    # dort aus unseren Daten NICHT ableitbar und bräuchte eine eigene Entdeckung
    # je Länderliste. Die abgeleitete Liste `countries` im Manifest ist deshalb
    # bei ihnen heute leer, und die App darf einen Eintrag mit leerer Liste NICHT
    # wegfiltern (sonst verschwände eine Plattform, weil uns Daten fehlen).
    country: str | None = None     # ISO-3166-1 alpha-2, GROSS. Nur bei "fest"
                                   # gesetzt; bei "mehrere" steht das Land je
                                   # Petition, bei "keine" gibt es keins.
    country_scope: str = "keine"   # "keine" | "fest" | "mehrere"; Vorgabe ist
                                   # bewusst "keine" — ein erfundenes Land wäre
                                   # schlimmer als ein fehlendes.

    @property
    def is_live(self) -> bool:
        return self.run is not None and self.data_file is not None


# Ampel-Stufen: Label je Offenheits-Level (Farben in CSS .amp-<n>).
OPENNESS_LABELS = {
    5: "sehr offen",
    4: "offen",
    3: "mittel",
    2: "eingeschränkt",
    1: "verschlossen",
}
OPENNESS_LABELS_EN = {
    5: "very open",
    4: "open",
    3: "moderate",
    2: "restricted",
    1: "closed",
}


# ----------------------------------------------------------------------------
# Zweisprachigkeit des Dashboards (de/en)
# ----------------------------------------------------------------------------
# EIN Mechanismus für alles: jeder übersetzbare Knoten trägt seinen Text in
# beiden Sprachen als data-de/data-en und zeigt zunächst Deutsch. Der Umschalter
# tauscht nur noch textContent aus.
#
# Warum nicht Schlüssel + Wörterbuch wie in webapp/texts.js: dort erzeugt
# JavaScript den Text zur Laufzeit, hier erzeugt ihn Python beim Bauen — die
# Sätze mit Zahlen („54 von 263 erreichen die App nicht") sind fertig, sobald
# die Seite entsteht. Ein Schlüsselregister bräuchte zusätzlich eine
# Platzhalter-Mechanik und könnte auseinanderlaufen; hier ist es unmöglich,
# dass ein Schlüssel ohne Text existiert oder umgekehrt.
#
# Der dreistufige Rückfall aus T() gilt sinngemäß weiter: fehlt data-en, bleibt
# der deutsche Inhalt stehen — sichtbar unübersetzt statt leer.
def _zs(de: str, en: str, tag: str = "span", klasse: str = "",
        attrs: str = "") -> str:
    """Ein zweisprachiger Textknoten."""
    k = f' class="{klasse}"' if klasse else ""
    return (f'<{tag}{k}{attrs} data-de="{_esc(de)}" data-en="{_esc(en)}">'
            f'{_esc(de)}</{tag}>')


def _zt(de: str, en: str) -> str:
    """Nur die Attribute — für Elemente, die schon existieren (z. B. ein
    ``title``-Tooltip oder ein Knopf mit eigener Klasse)."""
    return f' data-de="{_esc(de)}" data-en="{_esc(en)}"'


def _openness_badge(platform: Platform) -> str:
    """Ampel-Badge für die Dashboard-Kachel: 5 Punkte, gefüllt bis zum Level,
    eingefärbt über .amp-<level>; Kurzbegründung als Tooltip.

    Der Tooltip nimmt seit dem 17.9.2026 ``openness_note_en``; bis dahin gab es
    das Feld nicht und der Rückfall ``or notiz`` griff auf ALLEN 41 Kacheln —
    data-de und data-en trugen denselben deutschen Satz.

    ⚠️ Der Rückfall bleibt trotzdem stehen: fehlt die englische Fassung bei
    einer neuen Plattform, ist ein sichtbar deutscher Tooltip besser als ein
    leerer. Er darf nur nicht mehr der Normalfall sein.

    ⚠️ Der Plattformname (``platform.name``) ist weiterhin einsprachig — dafür
    gibt es kein ``name_en``, und die App löst ihn über
    ``PM_PLATFORMS_EN[key].name`` auf."""
    lvl = platform.openness
    if not 1 <= lvl <= 5:
        return ""
    dots = "".join(f'<i class="{"on" if i <= lvl else ""}"></i>'
                   for i in range(1, 6))
    notiz = platform.openness_note
    notiz_en = platform.openness_note_en or notiz
    return (f'<div class="amp amp-{lvl}" title="{_esc(notiz)}"'
            f'{_zt(notiz, notiz_en)} data-titel="1">'
            f'<span class="amp-dots">{dots}</span>'
            f'{_zs(OPENNESS_LABELS[lvl], OPENNESS_LABELS_EN[lvl], klasse="amp-label")}'
            f'</div>')


# ----------------------------------------------------------------------------
# Helfer
# ----------------------------------------------------------------------------
def now_iso() -> str:
    return _dt.datetime.now().astimezone().replace(microsecond=0).isoformat()


# Standard-Mindestabstand zwischen zwei Prüfungen derselben Petition (Stunden).
#
# ⚠️⚠️ Am 17.9.2026 von 24 auf 72 erhöht — das ist eine ABWÄGUNG, kein Feinschliff.
# Gerechnet: die Nachprüfung aller Sätze im 24-h-Takt kostete 23.309 Abrufe je
# Tag, verfügbar waren bei 7,16 h gemessener Laufzeit und 1,5 s Abstand nur
# 17.175 — also 136 % des Budgets allein fürs Nachprüfen. Für Neues blieb
# rechnerisch NICHTS übrig, und der Rückstand von 13.513 Change.org-Kandidaten
# wäre nie abgetragen worden (hochgerechnet 2,3 Jahre). Mit 72 h fällt die
# Nachprüfung auf rund ein Drittel und gibt etwa 12.000 Abrufe je Tag frei.
#
# ⚠️ DER PREIS: Unterschriftenzahlen altern jetzt bis zu drei Tage statt einem.
# Das trifft fast alle Sätze — nach Zustand zu unterscheiden bringt nichts,
# gemessen sind nur 0,5 % offline (86 von 17.905). Wer die Zahl in der App mit
# der Quelle vergleicht, sieht also eher eine Abweichung als vorher.
# ⏰ Der Melder für veraltete Unterschriftenzahlen ist seit 24.8.2026 offen
# (siehe pm_zeitrahmen_und_rundlauf) — bis es ihn gibt, fällt das Altern nicht
# von allein auf.
#
# 💡 Nebenwirkung, die niemanden kostet: der lokale Dauerlauf (seit 150f6de alle
# ~2,4 h) prüft europarls 1.881 Sätze nur noch in jedem dritten Lauf nach. Die
# übrigen Läufe gehen fast vollständig in die Entdeckung — genau die Arbeit, die
# bisher an der Frist scheiterte.
#
# Umkehrbar über --min-interval-hours N; 0 schaltet die Sperre ganz ab.
DEFAULT_MIN_INTERVAL_HOURS = 72

# ----------------------------------------------------------------------------
# Gestaffelter Nachprüfungsabstand (4.10.2026)
# ----------------------------------------------------------------------------
# ⚠️⚠️ Das Problem, das ein EINHEITLICHER Abstand nicht lösen kann: 40.711 Sätze
# × REQUEST_DELAY 1,5 s sind 17 h reine Abrufzeit für einen vollen Durchgang,
# die CI hat 2 × 5 h am Tag. Ein Zeitbudget je Plattform (siehe budget_start)
# verteilt diese Knappheit nur gerechter — mehr Durchsatz entsteht daraus
# nicht. Mehr Durchsatz entsteht erst, wenn seltener gefragt wird, WO sich
# ohnehin nichts ändert.
#
# Gemessen am 4.10.2026 über die acht Bestände, deren Kopie hier frisch war
# (18.911 Sätze, davon 16.947 online mit Zeitreihe — changeorg, openpetition,
# europarl, fünf WeMove-Zweige):
#     Stillstand der Unterschriftenzahl   < 7 Tage   26,1 %
#                                         7–30 Tage  66,4 %
#                                         >= 30 Tage  7,5 %
# ⚠️ „Stillstand" ist belastbar, weil `signatures_history` NICHT gekappt wird
# und ein Eintrag nur bei einer ÄNDERUNG entsteht (siehe upsert): der letzte
# Eintrag ist also der Zeitpunkt der letzten Änderung. Median der Länge: 1 —
# zwei Drittel aller Sätze haben ihre Zahl seit der Ersterfassung nie bewegt.
# ⚠️ Die Messung reicht nur ~90 Tage zurück (ältester Eintrag 6.7.2026, Umbau
# des Change.org-Bestands); „0 Sätze mit >= 90 Tagen Stillstand" ist deshalb
# die Reichweite der Daten und KEIN Befund über die Welt.
#
# Daraus die Staffel. Sie kennt bewusst KEINE Sonderregel für `status`:
# ein offline gegangener Satz bewegt seine Zahl nicht mehr und wandert von
# allein in die lange Stufe — eine Regel weniger, die falsch sein kann.
STAFFEL_STILL_TAGE = (30, 7)          # Schwellen, absteigend geprüft
STAFFEL_STUNDEN = (14 * 24, 7 * 24)   # zugehöriger Mindestabstand
# Rechnung für 40.711 Sätze: 26,1 % alle 3 d + 66,4 % alle 7 d + 7,5 % alle
# 14 d = rund 7.600 Abrufe am Tag statt 13.570 — gut 3,2 h statt 5,7 h.
#
# ⚠️⚠️ WER DIESE WERTE ÄNDERT, muss melde_veraltete_unterschriften mitziehen:
# der Melder misst seit demselben Tag gegen den Abstand DIESES Satzes, nicht
# mehr gegen feste 7 Tage. Täte er es nicht, würde er genau die Sätze anklagen,
# die wir hier absichtlich seltener fragen — ein Wächter, der den eigenen
# Entwurf als Fehler meldet, wird nach drei Tagen überlesen.


def min_interval_fuer(rec: dict | None,
                      basis: float = DEFAULT_MIN_INTERVAL_HOURS,
                      staffel: tuple = ()) -> float:
    """Mindestabstand in Stunden für GENAU DIESEN Satz.

    `staffel` ersetzt die allgemeinen Stufen: ((Tage Stillstand, Stunden), …),
    absteigend. Gesetzt wird sie als Platform.nachpruef_staffel.

    Grundlage ist die letzte ÄNDERUNG der Unterschriftenzahl, nicht das Alter
    des Satzes: eine zehn Jahre alte Petition, deren Zahl gestern gestiegen
    ist, gehört in die kurze Stufe, eine letzte Woche angelegte mit
    unbewegter Zahl in die lange.

    ⚠️ Ohne Zeitreihe (frisch angelegt, fremder Bestand, Scraper ohne Zahlen)
    bleibt es beim `basis`-Abstand. Das ist die sichere Richtung: im Zweifel
    öfter fragen, nicht seltener — ein neuer Satz ist der, bei dem sich am
    meisten tut.
    ⚠️⚠️ Diese Funktion verlängert nur (`max(basis, Stufe)`). Ob sie überhaupt
    befragt wird, entscheidet `skip_recent`: **nur beim Vorgabe-Abstand**. Wer
    ausdrücklich `--min-interval-hours 1` setzt, meint „jetzt alles
    nachprüfen" — eine Staffel, die daraus 14 Tage macht, wäre das Gegenteil
    dessen, was er getippt hat.
    """
    if not isinstance(rec, dict):
        return basis
    hist = rec.get("signatures_history") or []
    if not hist:
        return basis
    letzter = hist[-1]
    if not isinstance(letzter, dict):
        return basis
    zp = _zeitpunkt_oder_none(letzter.get("checked_at"))
    if zp is None:
        return basis
    jetzt = _dt.datetime.now(zp.tzinfo) if zp.tzinfo else _dt.datetime.now()
    tage = (jetzt - zp).days
    for schwelle, stunden in (staffel or zip(STAFFEL_STILL_TAGE,
                                            STAFFEL_STUNDEN)):
        if tage >= schwelle:
            return max(basis, stunden) if basis else basis
    return basis


def _zeitpunkt_oder_none(wert) -> "_dt.datetime | None":
    """ISO-Zeitstempel → datetime, oder None. Eigene Funktion, weil ein
    unlesbarer Wert hier „keine Aussage" heißen muss und nicht „1970"."""
    try:
        return _dt.datetime.fromisoformat(str(wert))
    except (TypeError, ValueError):
        return None

# ----------------------------------------------------------------------------
# Archiv: je Plattform, nach Monaten (4.10.2026)
# ----------------------------------------------------------------------------
# ⚠️⚠️ Warum es das gibt, in Zahlen: Der Change.org-Sitemap-Index führt
# **453.168** Petitionen (am 4.10.2026 über alle 51 Sitemaps gezählt, nicht
# geschätzt). Im Bestand stehen davon 13.219 deutsche und 8.600 englische —
# **4,8 %**. Der Rest wurde nie angesehen.
#
# In die Bestände passt er nicht: ein voller Satz wiegt dort 4.644 B, GitHub
# lehnt Dateien über 100 MB ab, und `changeorg_petitions.json` liegt heute
# schon bei 55 MB — Luft für rund 11.000 weitere Sätze, dann scheitert der
# Push des Pflege-Laufs. Ins Verworfenen-Register passt er auch nicht
# (VERWORFEN_MAX = 25.000, und es liegt im _meta eines Bestands).
#
# Das Archiv löst beides: ein SCHLANKER Eintrag (die zehn Felder unten) wiegt
# **402 B** statt 4.644 — Faktor 11,6. Alle 453.168 wären damit 182 MB, auf
# Monate verteilt rund 3,8 MB je Datei. Es liegt im git und nicht im
# Actions-Cache: die CI holt das Repo ohnehin per Checkout, während der Cache
# ausschliesslich `*_petitions.json` sichert (siehe VERWORFEN_MAX).
#
# ⚠️ Das Archiv ist NICHT die Auslieferung. Was die App zeigt, steht weiterhin
# in den Beständen; das Archiv ist die Grundlage, um später zu ENTSCHEIDEN,
# was hinein gehört (Sprache, Unterschriften, Datum stehen drin) — ohne dafür
# noch einmal abrufen zu müssen.
ARCHIV_DIR = Path("archiv")
ARCHIV_FELDER = ("slug", "title", "lang", "country", "signatures", "goal",
                 "start_date", "status", "url", "first_seen")
# Sätze ohne jedes Datum. Ein eigener Topf statt „irgendeinem" Monat: ein
# erfundener Monat wäre später nicht mehr von einem gemessenen zu
# unterscheiden (europarl trägt bei 931 von 1.912 Sätzen kein start_date).
ARCHIV_OHNE_DATUM = "ohne-datum"


def archiv_monat(rec: dict) -> str:
    """„2026-10" aus start_date, sonst aus first_seen, sonst ARCHIV_OHNE_DATUM."""
    for feld in ("start_date", "first_seen"):
        wert = str((rec or {}).get(feld) or "")[:7]
        if len(wert) == 7 and wert[4] == "-" and wert[:4].isdigit():
            return wert
    return ARCHIV_OHNE_DATUM


def archiv_eintrag(rec: dict) -> dict:
    """Der schlanke Satz fürs Archiv — nur ARCHIV_FELDER, nichts erfunden."""
    return {f: rec.get(f) for f in ARCHIV_FELDER if rec.get(f) is not None}


def archiv_datei(key: str, monat: str) -> Path:
    return ARCHIV_DIR / f"{key}_{monat}.json"


def archiv_mergen(key: str, saetze) -> dict[str, int]:
    """Schreibt/aktualisiert die Monatsdateien einer Plattform.

    Rückgabe: {monat: Zahl der Einträge in dieser Datei}. Vorhandene Einträge
    werden ÜBERSCHRIEBEN (der neue Stand ist der bessere), nie gelöscht — ein
    Archiv, aus dem etwas verschwindet, ist keines.

    ⚠️ Atomar je Datei (Temp + os.replace), wie save_store: ein Abbruch mitten
    im Schreiben darf keine halbe Datei hinterlassen.
    """
    nach_monat: dict[str, dict] = {}
    for rec in saetze:
        slug = (rec or {}).get("slug")
        if not slug:
            continue
        nach_monat.setdefault(archiv_monat(rec), {})[slug] = archiv_eintrag(rec)
    ergebnis: dict[str, int] = {}
    for monat, neue in nach_monat.items():
        pfad = archiv_datei(key, monat)
        pfad.parent.mkdir(parents=True, exist_ok=True)
        alt: dict = {}
        if pfad.exists():
            try:
                alt = json.loads(pfad.read_text(encoding="utf-8"))
            except (OSError, ValueError) as e:
                # Nicht still überschreiben: eine unlesbare Archivdatei ist ein
                # Befund, kein Grund, ihren Inhalt wegzuwerfen.
                log(f"⚠️ Archiv {pfad} unlesbar ({e}) – Datei bleibt, "
                    f"{len(neue)} Einträge NICHT geschrieben.")
                continue
        alt.update(neue)
        tmp = pfad.with_suffix(".tmp")
        tmp.write_text(json.dumps(alt, ensure_ascii=False, sort_keys=True),
                       encoding="utf-8")
        os.replace(tmp, pfad)
        ergebnis[monat] = len(alt)
    return ergebnis


def archiv_schluessel(key: str) -> set[str]:
    """Nur die Slugs im Archiv einer Plattform — Datei für Datei.

    ⚠️ Eigene Funktion statt `set(archiv_lesen(key))`: das Archiv wird einmal
    453.168 Einträge tragen, und die ALLE gleichzeitig im Speicher zu halten
    sind über ein Gigabyte. So ist die Spitze immer nur EINE Monatsdatei
    (~3,8 MB) — der Sweep läuft auf dem Rechner des Nutzers, während der damit
    arbeitet."""
    schluessel: set[str] = set()
    for pfad in sorted(ARCHIV_DIR.glob(f"{key}_*.json")):
        try:
            schluessel.update(json.loads(pfad.read_text(encoding="utf-8")))
        except (OSError, ValueError) as e:
            log(f"⚠️ Archiv {pfad} unlesbar ({e}) – übersprungen.")
    return schluessel


def archiv_lesen(key: str, monat: str | None = None) -> dict[str, dict]:
    """Alle Archiveinträge einer Plattform (oder nur eines Monats)."""
    muster = f"{key}_{monat}.json" if monat else f"{key}_*.json"
    gesamt: dict[str, dict] = {}
    for pfad in sorted(ARCHIV_DIR.glob(muster)):
        try:
            gesamt.update(json.loads(pfad.read_text(encoding="utf-8")))
        except (OSError, ValueError) as e:
            log(f"⚠️ Archiv {pfad} unlesbar ({e}) – übersprungen.")
    return gesamt


# So oft muss eine bekannte Petition in aufeinanderfolgenden Läufen fehlen,
# bevor sie wirklich als offline gilt (siehe upsert). Schützt davor, dass eine
# vorübergehend blockierende Quelle einen kompletten Bestand abschaltet.
OFFLINE_CONFIRMATIONS = 2


# ----------------------------------------------------------------------------
# Zeitbudget eines Sammellaufs
# ----------------------------------------------------------------------------
# ⚠️⚠️ Gemessen am 4.10.2026 an CI-Lauf #118: 303 min Laufzeit, bearbeitet wurde
# NUR changeorg — die übrigen 40 Plattformen blieben auf dem Stand des
# Vorlaufs. Die Ursache liegt nicht im Scraper, sondern in der Arbeitsteilung:
# die 300-min-Frist stand ausschließlich in .github/workflows/scrape.yml
# (FRIST), Python kannte sie nicht. changeorg hat 13.209 Sätze; bei
# REQUEST_DELAY = 1,5 s sind das allein 5,5 h Nachprüfung, also mehr als das
# ganze Budget. Weil die Nachprüfung je Lauf nicht gedeckelt ist, wächst der
# fällige Stapel mit jeder verpassten Runde weiter: die erste Plattform der
# Rotation frisst die Frist, die hinteren kommen nie dran.
#
# Die Gegenmaßnahme ist bewusst KEIN Abbruch, sondern ein Riegel VOR den
# Abrufen (skip_recent, siehe unten): jede Plattform bekommt einen Anteil der
# Restzeit; ist er verbraucht, überspringt sie ihre restlichen Abrufe, läuft
# aber bis zu ihrem Abschluss-Save durch.
#
# ⚠️ Der Anteil wird bei JEDEM Plattformstart NEU gerechnet
# ((Frist − jetzt − Reserve) / verbleibende Plattformen), nicht einmal am
# Anfang verteilt. Wer früh fertig ist, vererbt seinen Rest an die hinteren.
# Eine Pauschalverteilung hätte 41 Plattformen je ~7 min gegeben und die
# ungenutzte Zeit der schnellen (die meisten brauchen Sekunden) verfallen
# lassen — changeorg hätte dann wieder nach 7 min aufgehört und die Frist
# wäre trotzdem ungenutzt verstrichen.
#
# ⚠️ Der Sammellauf ist SEQUENZIELL (monitor.py, `for p in targets`), deshalb
# genügt EINE globale Teilfrist; eine Ablage je Thread wäre hier nur Ballast.
# Die Hintergrund-Threads der Web-App rufen budget_start() nie auf — dort
# bleibt das Budget aus und alles verhält sich wie vor dem 4.10.2026.
#
# Rücksetzen (Selbsttest, Einzelläufe): budget_start(0, None).
BUDGET_MINDESTANTEIL_S = 60.0

_BUDGET: dict = {
    "frist": None,       # Epoch-Sekunden, Ende des GANZEN Laufs (None = aus)
    "reserve_s": 0.0,    # Zeit, die am Ende für HTML/Export frei bleiben soll
    "offen": 0,          # noch nicht begonnene Plattformen
    "teilfrist": None,   # Epoch-Sekunden, Ende der LAUFENDEN Plattform
    "gemeldet": set(),   # schon beklagte unbrauchbare Fristwerte (nur 1× melden)
}


def budget_start(plattformen: int, frist_epoch=None,
                 reserve_s: float = 0.0) -> None:
    """Meldet die Gesamtfrist dieses Laufs an — einmal, vor der ersten
    Plattform.

    `frist_epoch` ist der absolute Endzeitpunkt in Epoch-Sekunden und kommt
    in der CI als **str aus der Umgebung** (FRIST), lokal als float oder
    None. `reserve_s` ist die Zeit, die nach dem letzten Abruf noch für
    HTML-Schreiben und Export frei bleiben soll.

    ⚠️ Nicht interpretierbar oder None ⇒ Budget AUS, budget_erschoepft()
    gibt dann immer False zurück und der Lauf verhält sich exakt wie vor dem
    4.10.2026. Das ist die bewusste Richtung des Rückfalls: ein kaputter
    Fristwert darf niemals alle Abrufe sperren.
    ⚠️ Deshalb gelten auch 0 und negative Werte als „aus" und nicht als
    „Frist 1970 längst vorbei" — eine leer gesetzte Umgebungsvariable
    (FRIST="" ⇒ "0") hätte sonst jede Plattform sofort stillgelegt.
    ⚠️ Ein unbrauchbarer Wert wird über log() GEMELDET, nicht verschwiegen
    (je Wert einmal): ein still abgeschaltetes Budget sieht aus wie ein
    gesunder Lauf — genau der Fehler, der #118 erst entstehen ließ."""
    _BUDGET["teilfrist"] = None
    try:
        _BUDGET["reserve_s"] = max(0.0, float(reserve_s or 0.0))
    except (TypeError, ValueError):
        _BUDGET["reserve_s"] = 0.0
    try:
        _BUDGET["offen"] = max(0, int(plattformen or 0))
    except (TypeError, ValueError):
        _BUDGET["offen"] = 0
    frist = None
    if frist_epoch is not None and str(frist_epoch).strip() != "":
        try:
            wert = float(str(frist_epoch).strip())
        except (TypeError, ValueError):
            wert = None
        # NaN und ±∞ überleben float() anstandslos — ohne diese Prüfung wäre
        # "nan" eine Frist, die in keinem Vergleich je True ergibt.
        unbrauchbar = (wert is None or wert != wert
                       or abs(wert) == float("inf") or wert <= 0)
        if unbrauchbar:
            schluessel = repr(frist_epoch)
            if schluessel not in _BUDGET["gemeldet"]:
                _BUDGET["gemeldet"].add(schluessel)
                log(f"⚠️ Zeitbudget AUS: Frist {schluessel} ist nicht als "
                    "Epoch-Sekunde lesbar. Der Lauf arbeitet ungedeckelt "
                    "weiter — die hinteren Plattformen der Rotation können "
                    "also wieder ausfallen (wie CI-Lauf #118).")
        else:
            frist = wert
    _BUDGET["frist"] = frist


def budget_frist_vorziehen(sekunden: float) -> None:
    """Zieht die Gesamtfrist vor, um Zeit für einen späteren Schritt zu lassen."""
    if _BUDGET["frist"] is not None:
        _BUDGET["frist"] -= sekunden


def budget_plattform_beginnt() -> None:
    """Setzt die Teilfrist der Plattform, die JETZT anfängt, und zählt die
    verbleibenden herunter.

    Der Anteil ist (Frist − jetzt − Reserve) / verbleibende Plattformen, bei
    jedem Aufruf neu gerechnet (Begründung oben). Ohne budget_start() ohne
    Wirkung — bewusst, damit Einzelläufe sich nicht anders verhalten als
    bisher (dieselbe Regel wie bei lauf_meta_setzen)."""
    frist = _BUDGET["frist"]
    if frist is None:
        _BUDGET["teilfrist"] = None
        return
    jetzt = time.time()
    # ⚠️ Nie durch 0 teilen. Beginnen mehr Plattformen als angekündigt
    # (Nachzügler, ein zweiter Durchlauf, ein Aufholschritt im selben
    # Prozess), ist "offen" längst 0 — dann gilt die ganze Restzeit dieser
    # einen Plattform.
    offen = _BUDGET["offen"] if _BUDGET["offen"] > 0 else 1
    anteil = (frist - jetzt - _BUDGET["reserve_s"]) / offen
    if anteil > 0:
        # ⚠️ Mindestanteil: unter 60 s täte eine Plattform praktisch nichts
        # mehr, und ihre ENTDECKUNG bräche mitten in der Seitenliste ab. Die
        # halbe Kandidatenmenge sähe in der Bilanz dann wie ein Einbruch der
        # Quelle aus (siehe entdeckt_setzen) — ein Messfehler, den wir uns
        # selbst einbauen würden. 60 s reichen bei REQUEST_DELAY = 1,5 s für
        # ~40 Abrufe, also mindestens die erste Listenseite.
        # ⚠️ Nur solange überhaupt Zeit übrig ist: ist die Gesamtfrist schon
        # vorbei (anteil ≤ 0), gibt es nichts zu verlängern, und die
        # Teilfrist liegt absichtlich in der Vergangenheit.
        anteil = max(anteil, BUDGET_MINDESTANTEIL_S)
    _BUDGET["teilfrist"] = jetzt + anteil
    _BUDGET["offen"] = max(0, _BUDGET["offen"] - 1)
    log(f"Zeitbudget: {anteil / 60:.1f} min für diese Plattform "
        f"({_BUDGET['offen']} danach noch offen).")


def budget_erschoepft() -> bool:
    """True, wenn diese Plattform ihren Zeitanteil verbraucht hat (oder die
    Gesamtfrist des Laufs vorbei ist).

    Ohne budget_start() — lokale Läufe, --platform, Selbsttest — immer
    False. Die Gesamtfrist sticht dabei auch ohne Teilfrist: so ist
    `budget_start(1, time.time() - 1)` sofort erschöpft, ohne dass eine
    Plattform begonnen haben muss."""
    frist = _BUDGET["frist"]
    if frist is None:
        return False
    jetzt = time.time()
    if jetzt > frist:
        return True
    teilfrist = _BUDGET["teilfrist"]
    return teilfrist is not None and jetzt > teilfrist


def skip_recent(rec: dict | None, args=None,
                hours: float | None = None, staffel: tuple = ()) -> bool:
    """True, wenn dieser Datensatz innerhalb des Mindestabstands bereits geprüft
    wurde und daher übersprungen werden soll. So werden Petitionen bei mehreren
    Läufen pro Tag nur ~alle 24 h erneut gescrapt (spart Anfragen).

    Steuerung über die CLI: --min-interval-hours N (0 = immer prüfen),
    --force setzt die Sperre außer Kraft."""
    if args is not None and getattr(args, "force", False):
        return False
    # ⚠️ Das Zeitbudget steht ABSICHTLICH hinter der force-Prüfung. --force ist
    # die Nacharbeit, mit der ein gekürzter Lauf seinen Rückstand abträgt (die
    # Aufholschritte in scrape.yml rufen bewusst EINE Plattform auf), und muss
    # das Budget deshalb weiterhin stechen. Stünde der Riegel davor, würde er
    # genau den Lauf lahmlegen, der den Stapel abbauen soll — und der Stapel
    # wächst nach #118 (303 min nur für changeorg) mit jeder Runde weiter.
    #
    # ⚠️ Hier wird NICHTS abgebrochen: die Plattform überspringt nur ihre
    # restlichen Abrufe, läuft bis zu ihrem Abschluss-Save durch und bleibt
    # damit „abgeschlossen". Genau darum sitzt der Riegel hier und nicht in
    # Fetcher.get — dort heißt None „endgültiger Fehler", und zwei gekürzte
    # Läufe in Folge würden mit OFFLINE_CONFIRMATIONS = 2 ganze Bestände als
    # offline markieren.
    if budget_erschoepft():
        return True
    if hours is None:
        hours = getattr(args, "min_interval_hours", DEFAULT_MIN_INTERVAL_HOURS) \
            if args is not None else DEFAULT_MIN_INTERVAL_HOURS
    if not hours or hours <= 0:
        return False
    # Gestaffelter Abstand — aber NUR, wenn niemand ausdrücklich einen anderen
    # verlangt hat. `--min-interval-hours N` ist eine Ansage des Aufrufers und
    # wird nicht hinterrücks verlängert (Begründung bei min_interval_fuer).
    if hours == DEFAULT_MIN_INTERVAL_HOURS:
        hours = min_interval_fuer(rec, hours, staffel)
    lc = (rec or {}).get("last_checked")
    if not lc:
        return False
    try:
        dt = _dt.datetime.fromisoformat(str(lc))
    except ValueError:
        return False
    now = _dt.datetime.now(dt.tzinfo) if dt.tzinfo else _dt.datetime.now()
    return (now - dt) < _dt.timedelta(hours=hours)


def check_source(fetcher, url: str, pattern, min_count: int = 1,
                 label: str = "Treffer") -> tuple[bool, str]:
    """Baustein für die Plattform-Health-Checks (monitor.py --check): holt EINE
    URL und zählt eindeutige Regex-Treffer. (ok, Detailtext). `pattern` ist ein
    kompiliertes re-Objekt; ok = genug Treffer (Quelle liefert noch Daten)."""
    resp = fetcher.get(url)
    if resp is None:
        return False, f"nicht erreichbar ({url[:55]})"
    if not resp.ok:
        return False, f"HTTP {resp.status_code} ({url[:45]})"
    hits = len({m if isinstance(m, str) else m[0]
                for m in pattern.findall(resp.text)})
    ok = hits >= min_count
    return ok, f"{hits} {label}" + ("" if ok else f" – erwartet ≥{min_count}!")


# ----------------------------------------------------------------------------
# Archiv-Entdeckung über das Internet Archive
# ----------------------------------------------------------------------------
# Manche Plattformen veröffentlichen KEINE vollständige Liste (Avaaz zeigt nur
# ~12 kuratierte Petitionen). Die CDX-API des Internet Archive kennt dagegen
# alle jemals archivierten URLs einer Domain – daraus lassen sich die Slugs
# rekonstruieren und anschließend LIVE gegen die Plattform verifizieren.
# Nur was heute noch erreichbar ist, landet im Bestand.
WAYBACK_CDX = "https://web.archive.org/cdx/search/cdx"


def wayback_slugs(fetcher, url_prefix: str, pattern, limit: int = 200000,
                  label: str = "Slugs") -> list[str]:
    """Eindeutige Slugs aus allen archivierten URLs unterhalb `url_prefix`.

    `pattern` ist ein kompiliertes Regex mit genau einer Gruppe, das den Slug
    aus dem Pfad zieht. Query-Strings/Fragmente werden vorher abgeschnitten,
    Groß-/Kleinschreibung beim Dedupe ignoriert. Fehler sind nicht fatal –
    dann kommt einfach eine leere Liste zurück (die Live-Quellen greifen
    weiterhin)."""
    query = _urlencode({"url": url_prefix, "matchType": "prefix",
                        "output": "json", "fl": "original",
                        "collapse": "urlkey", "limit": str(limit)})
    resp = fetcher.get(f"{WAYBACK_CDX}?{query}", timeout=300)
    if resp is None or not resp.ok:
        log("Archiv-Abfrage (Internet Archive) fehlgeschlagen – übersprungen.")
        return []
    try:
        rows = json.loads(resp.text)[1:]
    except (ValueError, IndexError):
        log("Archiv-Antwort unlesbar – übersprungen.")
        return []
    seen: dict[str, str] = {}
    for row in rows:
        path = str(row[0]).split("?")[0].split("#")[0]
        m = pattern.search(path)
        if m:
            slug = m.group(1).strip("/")
            if slug:
                seen.setdefault(slug.lower(), slug)
    log(f"Internet Archive: {len(rows)} archivierte URLs → "
        f"{len(seen)} eindeutige {label}.")
    return sorted(seen.values())


def archive_queue(data_file: Path) -> tuple[list[str], list[str]]:
    """(todo, dead) – die Archiv-Warteschlange aus dem _meta der Datendatei.

    todo = noch zu prüfende Kandidaten, dead = geprüft und nachweislich weg
    (404/410). Die Dead-Liste verhindert, dass eine spätere Auffrischung der
    Archivliste dieselben verschwundenen Seiten immer wieder einreiht.
    Beide Listen müssen bei JEDEM save_store mitgegeben werden, sonst fallen
    sie beim nächsten Schreiben aus dem _meta heraus."""
    meta = load_meta(data_file)
    return (list(meta.get("archive_todo") or []),
            list(meta.get("archive_dead") or []))


def log(msg: str) -> None:
    print(f"[{_dt.datetime.now():%H:%M:%S}] {msg}", flush=True)


def _fmt_int(n) -> str:
    try:
        return f"{int(n):,}".replace(",", ".")
    except (TypeError, ValueError):
        return "—"


def _fmt_date(iso: str | None) -> str:
    if not iso:
        return "—"
    return str(iso)[:10]


def _fmt_dt(iso: str | None) -> str:
    if not iso:
        return "—"
    return str(iso)[:16].replace("T", " ")


def zahl(wert, default=None):
    """Robuste Ganzzahl aus einem fremden Wert – Zahl, String mit Tausender-
    Trennern („1.234", „1,234") oder None. Gibt `default` zurück, wenn nichts
    Zählbares übrig bleibt, und wirft NIE.

    Warum: Zähl- und Zielwerte (Unterschriften, Ziele) kommen aus fremdem
    JSON/HTML und sind nicht vertrauenswürdig. Ein nacktes int() darauf wirft
    bei „1.234", bei einem Objekt oder bei einem leeren Regex-Rest („."/"") –
    und riss so den betroffenen Plattformlauf täglich an derselben Stelle ab.
    monitor.py fängt die Ausnahme zwar ab, aber der Rest der Schleife entfällt:
    ein stiller Teilausfall, getarnt als eine Logzeile."""
    if wert is None or isinstance(wert, bool):
        return default
    if isinstance(wert, int):
        return wert
    if isinstance(wert, float):
        return int(wert)
    if not isinstance(wert, str):
        # dict/list/bytes NICHT über str() zur Zahl verstümmeln: str({"x":1})
        # enthielte die „1" und ergäbe stillschweigend 1.
        return default
    ziffern = re.sub(r"\D", "", wert)
    return int(ziffern) if ziffern else default


# ----------------------------------------------------------------------------
# Landangaben vereinheitlichen (4.9.2026)
# ----------------------------------------------------------------------------
# Die Quellen schreiben dasselbe Land verschieden auf:
#   Change.org   „DE"            ISO-Kürzel aus dem eingebetteten JSON
#   europarl     „Deutschland"   der WORTLAUT der Seite, je Sprachfassung auch
#                „Germany" — bewusst so gescrapt, weil ein selbstgemachtes „DE"
#                eine ungeprüfte Zuordnung gewesen wäre (Kommentar dort).
# Ohne Vereinheitlichung stünden beide nebeneinander im Manifest, und die App
# hielte sie für zwei Länder.
#
# ⚠️ Diese Tabelle ist am 4.9.2026 gegen NICHTS gemessen worden, denn es gibt
# noch keine Daten: das country-Feld kam am 30.8. in den Code, seither lief kein
# Scrape. Belegt ist nur der eine Fall, den europarl heute erzeugt
# („Deutschland"/„Germany", weil die Trefferliste auf countries=DE filtert).
# Alles andere ist Vorrat. Deshalb verwirft land_code() nichts, was es nicht
# kennt, sondern MELDET es — eine stille Allowlist hätte den ganzen Rest der
# EU-Länder unbemerkt weggeworfen, sobald der Filter gelockert wird.
_LAND_NAMEN = {
    # de / en → ISO-3166-1 alpha-2. Die 27 Mitgliedstaaten, weil europarl genau
    # sie führen kann, plus die drei deutschsprachigen Nachbarn und die Länder,
    # die bei Change.org am 30.8. auffielen (AT, CL, IT, UA, IN).
    "belgien": "BE", "belgium": "BE",
    "bulgarien": "BG", "bulgaria": "BG",
    "dänemark": "DK", "danemark": "DK", "denmark": "DK",
    "deutschland": "DE", "germany": "DE",
    "estland": "EE", "estonia": "EE",
    "finnland": "FI", "finland": "FI",
    "frankreich": "FR", "france": "FR",
    "griechenland": "GR", "greece": "GR",
    "irland": "IE", "ireland": "IE",
    "italien": "IT", "italy": "IT",
    "kroatien": "HR", "croatia": "HR",
    "lettland": "LV", "latvia": "LV",
    "litauen": "LT", "lithuania": "LT",
    "luxemburg": "LU", "luxembourg": "LU",
    "malta": "MT",
    "niederlande": "NL", "netherlands": "NL",
    "österreich": "AT", "osterreich": "AT", "austria": "AT",
    "polen": "PL", "poland": "PL",
    "portugal": "PT",
    "rumänien": "RO", "rumanien": "RO", "romania": "RO",
    "schweden": "SE", "sweden": "SE",
    "slowakei": "SK", "slovakia": "SK",
    "slowenien": "SI", "slovenia": "SI",
    "spanien": "ES", "spain": "ES",
    "tschechien": "CZ", "czechia": "CZ", "czech republic": "CZ",
    "ungarn": "HU", "hungary": "HU",
    "zypern": "CY", "cyprus": "CY",
    # Nicht-EU, aber in unseren Daten belegt bzw. naheliegend:
    "schweiz": "CH", "switzerland": "CH",
    "vereinigtes königreich": "GB", "united kingdom": "GB",
    "chile": "CL",
    "ukraine": "UA",
    "indien": "IN", "india": "IN",
    "vereinigte staaten": "US", "united states": "US",
    # Am 17.9.2026 aus dem ersten Lauf MIT Daten nachgetragen: die Meldung
    # „Landangabe nicht zuordenbar bei 34 Sätzen (6 verschiedene)" nannte
    # genau diese Rohwerte. Vorher war die Tabelle reiner Vorrat (siehe oben).
    "kuba": "CU", "cuba": "CU",
    "türkei": "TR", "turkei": "TR", "turkey": "TR",
    "gibraltar": "GI",
    "russland": "RU", "russia": "RU",
    # Am 22.11.2026 nachgetragen. Der Melder des Laufs #217 nannte
    # „'Venezuela'×1"; nachgemessen im Store DIESES Laufs
    # (a90ed8c:europarl_petitions.json): genau ein Satz auf status=online
    # unter 1.969, und kein zweiter unzuordenbarer Wert — die Meldung ist
    # damit auf denselben Wert zurückgeführt, den sie behauptet. Deutsch und
    # englisch schreiben das Land gleich, ein Schlüssel genügt also.
    "venezuela": "VE",
    # Am 25.11.2026 nachgetragen, gleiche Lage wie Venezuela darüber: der
    # Melder nannte „'Palestinian territories'×1". Nachgemessen am Stand
    # 3d6a4ff über ALLE 21 Stores (31.799 Sätze, davon 18.067 mit zuordenbarem
    # country): genau ein Satz, europarl, status=online — und kein zweiter
    # unzuordenbarer Wert. Die Beschriftung kommt wortgleich vom PETI-Register.
    # ISO-3166-1 führt „PS" für „Palestine, State of"; das ist ein echtes
    # Kürzel mit Flagge, deshalb braucht es hier KEINE app.js-Ausnahme wie ZZ.
    # ⚠️ texts.js nennt bewusst die Wortwahl der Quelle („Palästinensische
    # Gebiete" / „Palestinian territories") und nicht den ISO-Staatsnamen —
    # dieselbe Regel wie bei ZZ: kein Anzeigename, den die Quelle nicht sagt.
    # 💡 Dabei nachgemessen: EIN Satz bei Change.org trug den Rohwert „PS"
    # schon vorher, und land_code() reicht zweibuchstabige Werte unverändert
    # durch — er war also nie „nicht zuordenbar", bekam aber bis heute keinen
    # Anzeigenamen und erschien als nacktes Kürzel. Der texts.js-Eintrag
    # schließt damit zwei Lücken, nicht nur die gemeldete.
    "palestinian territories": "PS",
    # Am 27.12.2026 nachgetragen: zwölf Werte des PETI-Registers waren nicht
    # zuordenbar (21 Sätze). Dazu die übrigen Nachbarn der EU und die Länder,
    # die in Petitionen an das Parlament am ehesten vorkommen, damit nicht
    # jeder einzelne erst als Meldung auffallen muss. Das Register schreibt
    # englisch; „Former Yugoslav Republic of Macedonia" steht dort wörtlich.
    "albania": "AL", "albanien": "AL",
    "andorra": "AD",
    "armenia": "AM", "armenien": "AM",
    "azerbaijan": "AZ", "aserbaidschan": "AZ",
    "belarus": "BY",
    "bosnia and herzegovina": "BA", "bosnien und herzegowina": "BA",
    "former yugoslav republic of macedonia": "MK",
    "north macedonia": "MK", "nordmazedonien": "MK",
    "georgia": "GE", "georgien": "GE",
    "iceland": "IS", "island": "IS",
    "kosovo": "XK",
    "liechtenstein": "LI",
    "moldova": "MD", "republic of moldova": "MD", "moldau": "MD",
    "monaco": "MC",
    "montenegro": "ME",
    "norway": "NO", "norwegen": "NO",
    "san marino": "SM",
    "serbia": "RS", "serbien": "RS",
    "afghanistan": "AF",
    "algeria": "DZ", "algerien": "DZ",
    "argentina": "AR", "argentinien": "AR",
    "australia": "AU", "australien": "AU",
    "brazil": "BR", "brasilien": "BR",
    "canada": "CA", "kanada": "CA",
    "china": "CN",
    "colombia": "CO", "kolumbien": "CO",
    "egypt": "EG", "ägypten": "EG",
    "guinea": "GN",
    "honduras": "HN",
    "indonesia": "ID", "indonesien": "ID",
    "iran": "IR",
    "iraq": "IQ", "irak": "IQ",
    "israel": "IL",
    "japan": "JP",
    "lebanon": "LB", "libanon": "LB",
    "libya": "LY", "libyen": "LY",
    "mexico": "MX", "mexiko": "MX",
    "morocco": "MA", "marokko": "MA",
    "nigeria": "NG",
    "pakistan": "PK",
    "south africa": "ZA", "südafrika": "ZA",
    "syria": "SY", "syrien": "SY",
    "tunisia": "TN", "tunesien": "TN",
    "vietnam": "VN",
    # ⚠️ KEINE Staaten, sondern überstaatliche Angaben — 30 der 34 gemeldeten
    # Sätze. ISO-3166-1 reserviert „EU" ausdrücklich für die Europäische Union,
    # und land_code() reicht zweibuchstabige Werte ohnehin unverändert durch;
    # ein von außen geliefertes „EU" käme also genauso an. Sie hier NICHT
    # aufzunehmen hieße, 30 Sätze dauerhaft als „unbekannt" zu melden, obwohl
    # ihre Herkunft bekannt ist — das ist die schlechtere von zwei Unschärfen.
    "europäische union": "EU", "europaische union": "EU",
    "european union": "EU",
    "alle eu-länder": "EU", "alle eu-laender": "EU",
    "all eu countries": "EU",
    # ⚠️ Auch dies ist KEIN Staat, sondern die Sammelrubrik des PETI-Registers
    # („Other country"). Die Beschriftung kommt wortgleich von der Quellseite;
    # im Scraper steht sie nirgends, er reicht nur durch. Nachgetragen am
    # 22.11.2026, gemessen am Store des Pflege-Laufs 873e60e: ein Satz auf
    # status=online (Petition 0114/2022, Beziehungen der EU zu Kuba).
    # ISO-3166-1 hält „ZZ" für benutzerdefinierte Angaben frei — dieselbe
    # Begründung, mit der oben schon „EU" vergeben ist. Die Alternative wäre,
    # den Wert unbehandelt zu lassen; dann meldet ihn land_code() in JEDEM
    # Lauf als unbekannt, und die Meldung verliert ihren Wert für echte Funde.
    # ⚠️ Der Satz bleibt damit in der Landachse sichtbar, statt sein
    # country-Feld zu verlieren — texts.js gibt „ZZ" einen Anzeigenamen.
    "other country": "ZZ",
}
# Was land_code() nicht zuordnen konnte — je Rohwert einmal. publish.py liest
# das aus und meldet es; so wird aus einem stillen Verlust eine Zeile im Lauf.
_LAND_UNBEKANNT: dict[str, int] = {}


def land_code(wert) -> str | None:
    """Bringt eine fremde Landangabe auf ISO-3166-1 alpha-2 (GROSS).

    Nimmt sowohl das Kürzel („DE", „de") als auch den ausgeschriebenen Namen in
    Deutsch oder Englisch („Deutschland", „Germany"). Gibt None zurück, wenn
    nichts Landartiges übrig bleibt, und wirft NIE.

    ⚠️ Ein zweibuchstabiger Wert wird NICHT gegen eine Länderliste geprüft,
    sondern durchgereicht. Grund: die Liste der Kürzel, die Change.org verwendet,
    ist unbekannt (das Feld kommt aus fremdem JSON), und ein unbekanntes, aber
    echtes Kürzel wegzuwerfen wäre schlimmer als eines durchzulassen — die App
    zeigt es dann als eigenes Land an, statt die Petition zu verlieren."""
    if not isinstance(wert, str):
        return None
    roh = wert.strip()
    if not roh:
        return None
    if len(roh) == 2 and roh.isalpha():
        return roh.upper()
    code = _LAND_NAMEN.get(roh.casefold())
    if code:
        return code
    # Nicht zuordenbar: merken statt schlucken. Der Rohwert bleibt erhalten,
    # damit die Meldung sagt, WAS nicht zugeordnet werden konnte.
    _LAND_UNBEKANNT[roh] = _LAND_UNBEKANNT.get(roh, 0) + 1
    return None


def land_unbekannt() -> dict[str, int]:
    """Die Rohwerte, die land_code() nicht zuordnen konnte, mit Häufigkeit."""
    return dict(_LAND_UNBEKANNT)


def _esc(s) -> str:
    if s is None:
        return ""
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;").replace("'", "&#39;"))


_ERLAUBTE_LINK_SCHEMATA = frozenset(("http", "https", "mailto"))
_ERLAUBTE_BILD_SCHEMATA = frozenset(("http", "https"))


def _sichere_url(href, base_url: str, schemata=_ERLAUBTE_LINK_SCHEMATA):
    """Macht eine Adresse aus Fremdinhalt absolut und lässt nur harmlose
    Schemata durch. Gibt None zurück, wenn die Adresse verworfen werden soll –
    also bei javascript:, data:, vbscript: und allem sonst Unbekannten.

    Warum überhaupt: die Petitionstexte gehören beliebigen Dritten. urljoin()
    reicht ein 'javascript:alert(1)' unverändert durch; landet der Link per
    innerHTML in der App, führt ein Klick fremden Code im App-Origin aus.
    Kontrollzeichen (Tab/Zeilenumbruch) werden vorher entfernt, weil ein
    Browser 'java\\tscript:' trotzdem als javascript: liest – das Schema-Raten
    darf sich davon nicht täuschen lassen."""
    if not href:
        return None
    roh = "".join(c for c in str(href) if c not in "\t\r\n").strip()
    if not roh:
        return None
    # ⚠️⚠️ urljoin()/urlparse() WERFEN bei einer unzerlegbaren Adresse: ein
    # unbalanciertes '[' im Host (href="//[", "http://[::1/x") ergibt
    # ValueError('Invalid IPv6 URL'). Das ist kein Sonderfall, sondern
    # Fremdinhalt, und es stand bis zum 29.11.2026 ungeschützt da — in ALLEN
    # 17 Aufrufstellen von sanitize_fragment über 11 Scraper. Gemessen am
    # Change.org-Sprachsweep: 62 von 95 Läufen (13.10.–29.11.2026) starben
    # daran, und dabei fiel nicht ein Datensatz aus, sondern der GANZE
    # Plattformlauf — gefangen erst in der Plattform-Schleife, die
    # „übersprungen, die übrigen Plattformen laufen weiter" meldet und den
    # Lauf grün lässt. Reproduziert an einer echten Petitionsseite: ein
    # einziges eingefügtes href="//[" genügt.
    # ⚠️ Verwerfen ist hier der VERTRAG, keine Notbremse: was kein Parser
    # zerlegen kann, kann auch kein Browser sinnvoll öffnen — und genau
    # dafür gibt diese Funktion None zurück. Die Schema-Prüfung darunter
    # bleibt unberührt, javascript:/data: fallen weiter durch sie.
    try:
        absolut = urljoin(base_url, roh)
        schema = urlparse(absolut).scheme.lower()
    except ValueError:
        return None
    if schema in schemata:
        return absolut
    return None


# Bedingte Kommentarblöcke von Word/Office und alten IE-Versionen, die als
# TEXT in der Beschreibung ankommen — nicht als Markup.
#
# ⚠️⚠️ Das ist der Fall, den CODE_DESC_TAGS per BAUART NICHT fassen kann, und
# darum stand er drei Wochenberichte lang (21.9./28.9./5.10.2026) als Warnung
# „Quelltext im Petitionstext" mit immer derselben Petition
# (change.org/p/keeping-kids-safe-san-bernardino). Die Quelle liefert dort
# `&lt;style&gt;` — es gibt also **kein** <style>-Element zum decompose(),
# nur den Text „<style>". Der Melder-Text nennt genau zwei Möglichkeiten
# („Name gehört in CODE_DESC_TAGS" ODER „die Quelle liefert eine neue
# Bauform"); dies ist die zweite.
# Der Browser rendert die maskierten Zeichen wieder sichtbar — der Leser sah
# also wörtlich „<!--[if gte mso 9]><xml> Normal 0 false false false …" samt
# kompletter MsoNormalTable-Definition vor dem Petitionstext.
#
# BEIDE Formen müssen ins Muster: im fertigen HTML steht der Block maskiert
# (`&lt;!--[if`), im aufgelösten Text unmaskiert (`<!--[if`). Gemessen am
# 6.10.2026 trägt dieselbe Petition ihn maskiert im Volltext und UNmaskiert
# in der `summary` — ein Muster für nur eine Form hätte die Hälfte verfehlt
# (und mir zuerst ein falsches „0 von 10.591" geliefert).
_BALLAST_RE = re.compile(
    r"(?:<|&lt;)!--\[if\s[^\]]{0,40}\](?:>|&gt;)"      # <!--[if gte mso 9]>
    r".*?"
    r"(?:<|&lt;)!\[endif\]--(?:>|&gt;)",               # <![endif]-->
    re.S | re.I)
# Absatzhüllen, die durch das Entfernen leer zurückbleiben. Ohne diesen
# zweiten Schritt zeigte die App stattdessen Leerzeilen — ein Fix, der die
# Lücke nur verschiebt, ist keiner.
_LEERER_ABSATZ_RE = re.compile(r"<p>(?:\s|&nbsp;|<br\s*/?>)*</p>", re.I)


def entferne_bedingten_ballast(html: str) -> str:
    """Word-/IE-Conditional-Blöcke aus einem Beschreibungs-HTML entfernen.

    ⚠️ Gemessen am echten Bestand, bevor es eingebaut wurde (Pflicht nach der
    Allowlist-Lehre): über die 10.591 ausgelieferten changeorg_en-`summary`
    und die 104 Volltexte des Pakets t12 ändert sich **je genau ein** Satz —
    der bekannte. Negativkontrolle: ein gewöhnlicher `<!-- Kommentar -->`,
    der Fließtext „Wenn if dann endif" und `if (x) { y; }` bleiben unberührt.
    Ein echter IE-Block wird mitentfernt, und das ist gewollt: auch er ist
    Ballast, kein Petitionstext.
    """
    if not html or "[if" not in html:
        return html
    return _LEERER_ABSATZ_RE.sub("", _BALLAST_RE.sub("", html))


def sanitize_fragment(node, base_url: str) -> str:
    """Reduziert einen Container mit gemischtem Inhalt auf erlaubte Tags;
    Links werden absolut gemacht.

    Loser Text wird in '<p>…</p>' gefasst, fertige Absätze NICHT noch einmal:
    vorher lief jeder Inhalt durch die Umhüllung, und weil die Container fast
    immer schon Absätze enthalten, entstand '<p><p>Text</p>…</p>' – am
    2026-07-29 in 756 von 776 veröffentlichten Volltexten. Der Parser schließt
    das äußere <p> beim inneren automatisch und hinterlässt beim Einsetzen per
    innerHTML einen leeren Absatz, also einen zusätzlichen Leerraum über jeder
    Beschreibung in der App.

    Gefasst wird stückweise, nicht alles am Stück: manche Quellen mischen lose
    Textknoten und Absätze im selben Container (WeAct in .trix-content). Die
    alte Doppelhülle hat diesen Fall aus Versehen richtig behandelt, weil der
    Parser das äußere <p> am ersten inneren schloss. Wer nur die Hülle
    weglässt, verliert den Absatz um den losen Text – deshalb bekommt jede
    zusammenhängende Folge loser Stücke ihren eigenen Absatz."""
    for t in list(node.find_all(True)):
        # ⚠️ Die Liste ist eine MOMENTAUFNAHME. Wird ein <svg>/<iframe> unten
        # decompose()t, hängen seine Kinder noch in dieser Liste, aber nicht
        # mehr im Baum — ein unwrap() darauf wirft ("not part of a tree").
        if getattr(t, "decomposed", False):
            continue
        if t.name in CODE_DESC_TAGS:
            # Erst der Inhalt, dann die Hülle: unwrap() würde den Quelltext
            # als Absatz stehen lassen (siehe CODE_DESC_TAGS).
            t.decompose()
            continue
        if t.name not in ALLOWED_DESC_TAGS:
            t.unwrap()
            continue
        if t.name == "a":
            # Nur Adresse behalten und auf ein harmloses Schema einschränken.
            # javascript:/data:/vbscript: werden verworfen; der Text bleibt als
            # gewöhnlicher Absatz erhalten (unwrap), nur eben ohne Link.
            ziel = _sichere_url(t.get("href"), base_url)
            t.attrs = {}
            if ziel:
                t["href"] = ziel
                t["target"] = "_blank"
                t["rel"] = "noopener"
            else:
                t.unwrap()
                continue
        elif t.name == "img":
            # Nur Quelle und Beschriftung behalten. Die Adresse muss absolut
            # sein, sonst zeigte sie später auf die App selbst. Nur http/https
            # zulassen: Bilder ohne brauchbare Quelle (Platzhalter, 1x1-Pixel)
            # sowie data:- und javascript:-Quellen fliegen ganz raus.
            src = (t.get("src") or t.get("data-src") or "").strip()
            alt = (t.get("alt") or "").strip()
            ziel = _sichere_url(src, base_url, _ERLAUBTE_BILD_SCHEMATA)
            t.attrs = {}
            if not ziel:
                t.decompose()
                continue
            t["src"] = ziel
            if alt:
                t["alt"] = alt
            t["loading"] = "lazy"
        else:
            t.attrs = {}
    # Lose Stücke (Text, <strong>, <br> …) in eigene Absätze fassen; Blöcke
    # bleiben, wo sie sind. Das Umbauen läuft über den Baum und nicht über
    # Zeichenketten, damit BeautifulSoup das Maskieren übernimmt.
    puffer: list = []

    def traegt_inhalt(x) -> bool:
        """Ist dieser Knoten es wert, einen Absatz zu bekommen?

        Kommentare nicht: openpetition liefert ein <!--marker--> mitten im Text,
        und daraus wurde ein <p><!--marker--></p> – ein leerer Absatz, also
        genau der Fehler, der hier beseitigt werden soll. Ein einzelnes <br>
        ebenso wenig."""
        if isinstance(x, Comment):
            return False
        name = getattr(x, "name", None)
        if name:
            return name != "br"
        return bool(str(x).strip())

    def fassen() -> None:
        if not puffer:
            return
        if any(traegt_inhalt(x) for x in puffer):
            absatz = _P_SOUP.new_tag("p")
            puffer[0].insert_before(absatz)
            for x in puffer:
                absatz.append(x.extract())
        puffer.clear()

    for kind in list(node.contents):
        if getattr(kind, "name", None) in BLOCK_DESC_TAGS:
            fassen()
        else:
            puffer.append(kind)
    fassen()
    return entferne_bedingten_ballast(node.decode_contents()).strip()


# ----------------------------------------------------------------------------
# Schlagwort-Extraktion (Tags) — beim Scrapen aus Titel/Text abgeleitet und im
# Datensatz gespeichert (Feld "tags"). Gleiche Tags verschiedener Petitionen
# sind identische Strings → die App kann darüber verlinken/filtern.
# ----------------------------------------------------------------------------
_TAG_WORD_RE = re.compile(r"[A-Za-zÄÖÜäöüßÀ-ÿ][A-Za-zÄÖÜäöüßÀ-ÿ\-]{3,}")

# Häufige, nicht themenrelevante Wörter (DE + etwas EN für EU-Plattformen).
_TAG_STOP = frozenset("""
aber alle allein allem allen aller alles also andere anderem anderen anderer
auch auf aus bald beim bereits besonders bestehen bevor bietet bringen dabei
dadurch dafür daher damit danach dann daran darauf darf daris dass davon dazu
dein deine deinem deinen deiner dem den denen denn der deren derzeit des dessen
deshalb dessen deswegen dich diese diesem diesen dieser dieses doch dort durch
eben eigene eigenen eigentlich ein eine einem einen einer eines einfach einige
einmal endlich ente etwa etwas euch euer eure fast folgen folgt fordern
fordert für gab ganz gar geben gegen gehen geht gemacht genau gerade gern
gestartet gestern gewesen gibt gleich groß große großen habe haben hallo hat
hatte hätte heute hier hin hinter ich ihm ihn ihnen ihr ihre ihrem ihren ihrer
ihres immer indem infolge innerhalb ins ist jede jedem jeden jeder jedes jene
jetzt kann kannst kein keine keinen kommen kommt können könnte lassen leben
liebe machen macht man mehr mein meine meinen meist mich mir mit muss müssen
nach nachdem nämlich neben neue neuen nicht nichts noch nötig nun nur oben oder
ohne per rund schon sehr sein seine seinem seinen seit selbst sich sie sind
soll sollen sollte somit sondern sonst sowie statt stets tatsächlich trotz über
überhaupt uns unser unsere unter unterschreiben unterstützen unterstützt viel
viele vielen vom von vor wann war waren warum was weg wegen weil weit weiter
welche welchem welchen welcher welches wenn wer werde werden wichtig wie wieder
will wir wird wirklich wo wollen wollte worden würde würden zeit zeigen zeigt
zudem zum zur zusammen zwar zwischen bitte danke petition petitionen menschen
online offline dafür deutschland europa gefordert forderung insbesondere text
thema folgendes folgende betrifft inhalt sowohl bzw etc mögen möge beschließen
deutsche deutschen deutscher deutsches bundestag begründung
the and for you our are with this that have will from has was not können muss
sowie should would could where which there their these those about being been
into over more most some such than then they them your but all any can may per
via who whom what when why how out its his her she him too now also just only
very much many other another
https http www mailto email newsletter cookie cookies javascript browser embed
widget iframe script share sharesheet campaign medium native options customer
gofundme facebook twitter instagram whatsapp telegram button click link""".split())

# URLs / Domains vorab entfernen, damit keine Slugs als Schlagwörter auftauchen.
_URL_RE = re.compile(r"https?://\S+|www\.\S+|\S+\.(?:de|com|org|net|eu|info)\b\S*",
                     re.I)


def _strip_html(html: str | None) -> str:
    if not html:
        return ""
    try:
        return BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
    except Exception:      # z. B. ParserRejectedMarkup bei abgeschnittenem HTML
        return re.sub(r"<[^>]*>", " ", html)


def meta_inhalt(soup: BeautifulSoup, prop: str) -> str | None:
    """Inhalt eines <meta property|name=prop>, sonst None."""
    tag = (soup.find("meta", property=prop)
           or soup.find("meta", attrs={"name": prop}))
    if tag and tag.get("content"):
        return tag["content"].strip()
    return None


def naechstes_ziel(count: int, stufen: list[int], schritt: int) -> int:
    """Nächste Stufe über `count`; jenseits der letzten in `schritt`-Schritten."""
    return next((t for t in stufen if count < t),
                (count // schritt + 1) * schritt)


def make_tags(rec: dict, max_tags: int = 10) -> list[str]:
    """Bis zu ``max_tags`` Schlagwörter aus Titel + Kurzbeschreibung +
    (gekürztem) Beschreibungstext. Ranking nach Häufigkeit, dann Wortlänge –
    seltene, aber lange (spezifische) Wörter kommen so nach oben. Nomen
    (großgeschrieben in der Quelle) werden bei der Anzeigeschreibweise
    bevorzugt, damit dieselben Wörter platzübergreifend identisch aussehen."""
    parts = [rec.get("title") or "", rec.get("summary") or "",
             _strip_html((rec.get("description_full") or "")[:6000])]
    text = _URL_RE.sub(" ", " ".join(parts))
    freq: dict[str, int] = {}
    disp: dict[str, str] = {}
    for m in _TAG_WORD_RE.finditer(text):
        w = m.group(0).strip("-")
        key = w.lower()
        # zu kurz / Stoppwort / Zahl / Slug-artig (mehrere Bindestriche bzw.
        # sehr lang) überspringen.
        if (len(key) < 4 or len(key) > 24 or key in _TAG_STOP
                or key.isdigit() or key.count("-") > 1):
            continue
        freq[key] = freq.get(key, 0) + 1
        if key not in disp or (w[:1].isupper() and not disp[key][:1].isupper()):
            disp[key] = w
    if not freq:
        return []
    ranked = sorted(freq, key=lambda k: (-freq[k], -len(k), k))
    out: list[str] = []
    for k in ranked[:max_tags]:
        d = disp[k]
        out.append(d[:1].upper() + d[1:])
    return out


# ----------------------------------------------------------------------------
# robots.txt nach RFC 9309 — eigener Matcher statt urllib.robotparser
# ----------------------------------------------------------------------------
#  urllib.robotparser sah lange nach der bequemen Wahl aus, wertet robots.txt
#  aber in DREI Punkten falsch aus. Am 8.8.2026 gegen die echten robots.txt der
#  elf Plattformen gemessen:
#
#   1. `*` mitten im Pfad wird ignoriert. RuleLine.applies_to ist
#      `self.path == "*" or filename.startswith(self.path)` – reines
#      Präfix-Matching. `Disallow: /a/*/follow-up` trifft damit nur eine URL,
#      die ein echtes Sternchen enthält. Betroffen: ~98 Regeln, allein 84 bei
#      Change.org.
#   2. `$` am Regelende wird ignoriert, `Disallow: /*.pdf$` greift nie.
#   3. ⚠️ Die ERSTE passende Regel gewinnt statt der LÄNGSTEN. Ein `Allow: /`
#      am Anfang überschattet damit jede spätere Disallow-Regel. Genau das
#      passiert bei act.350.org: `Disallow: /act/` ist gar keine
#      Wildcard-Regel und wurde trotzdem nicht durchgesetzt.
#
#  Punkt 3 ist der folgenreichste und war am wenigsten offensichtlich.
#
#  ⚠️ Gemessene Folgen des Wechsels: An den 9.451 prüfbaren Petitions-URLs des
#  Bestands und 17 Listen-URLs ändert sich NICHTS – die Sperrregeln der
#  Plattformen zielen auf Admin-, Such- und API-Pfade. Der strengere Matcher
#  kostet also keine Daten; er hält nur das ein, was der Kodex im README ohnehin
#  zusagt.
# ----------------------------------------------------------------------------
class RobotsRules:
    """Eine ausgewertete robots.txt. `None` als Regelsatz heißt „keine
    Einschränkungen", `RobotsRules.BLOCK_ALL` heißt „im Zweifel nichts"."""

    __slots__ = ("groups", "block_all")

    def __init__(self, block_all: bool = False):
        self.groups: dict[str, list[tuple[bool, str, re.Pattern, int]]] = {}
        self.block_all = block_all

    # -- Muster → Regulärausdruck -----------------------------------------
    @staticmethod
    def _to_regex(pattern: str) -> re.Pattern:
        anchored = pattern.endswith("$")
        if anchored:
            pattern = pattern[:-1]
        parts = [".*" if ch == "*" else re.escape(ch) for ch in pattern]
        return re.compile("^" + "".join(parts) + ("$" if anchored else ""))

    @staticmethod
    def _norm(path: str) -> str:
        """Einmal dekodieren, dann einheitlich kodieren – sonst verfehlen
        Regel und URL einander bei %2D & Co."""
        try:
            return quote(unquote(path), safe="/*$~:@&=+,;?-._!()'")
        except Exception:
            return path

    # -- Parsen ------------------------------------------------------------
    @classmethod
    def parse(cls, text: str) -> "RobotsRules":
        self = cls()
        current: list[str] = []
        saw_rule = False          # danach beginnt ein User-agent eine NEUE Gruppe
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line or ":" not in line:
                continue
            field, _, value = line.partition(":")
            field, value = field.strip().lower(), value.strip()
            if field in ("user-agent", "useragent"):
                if saw_rule:
                    current, saw_rule = [], False
                current.append(value.lower())
                self.groups.setdefault(value.lower(), [])
            elif field in ("allow", "disallow"):
                if not current:
                    continue
                saw_rule = True
                if not value:     # "Disallow:" ohne Wert = ausdrücklich alles frei
                    continue
                allow = field == "allow"
                rx = cls._to_regex(cls._norm(value))
                for agent in current:
                    self.groups[agent].append((allow, value, rx, len(value)))
        return self

    # -- Gruppenwahl: spezifischster Treffer, sonst "*" ---------------------
    def _group_for(self, user_agent: str):
        ua = user_agent.lower()
        best, best_len = None, -1
        for name in self.groups:
            if name and name != "*" and name in ua and len(name) > best_len:
                best, best_len = name, len(name)
        return self.groups[best] if best is not None else self.groups.get("*", [])

    # -- Abfrage: längste Regel gewinnt, bei Gleichstand Allow -------------
    def can_fetch(self, user_agent: str, url: str) -> bool:
        if self.block_all:
            return False
        parsed = urlparse(url)
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        path = self._norm(path)
        winner = None
        for rule in self._group_for(user_agent):
            allow, _pattern, rx, length = rule
            if not rx.match(path):
                continue
            if (winner is None or length > winner[3]
                    or (length == winner[3] and allow and not winner[0])):
                winner = rule
        return True if winner is None else winner[0]


RobotsRules.BLOCK_ALL = RobotsRules(block_all=True)


# ----------------------------------------------------------------------------
# HTTP-Schicht (robots.txt wird je Host gecacht → mehrere Hosts pro Plattform)
# ----------------------------------------------------------------------------
class Fetcher:
    def __init__(self, delay: float = REQUEST_DELAY,
                 headers: dict | None = None):
        self.delay = delay
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT,
                                     "Accept-Language": "de-DE,de;q=0.9"})
        if headers:
            self.session.headers.update(headers)
        self.user_agent = self.session.headers["User-Agent"]
        self._robots: dict[str, RobotsRules | None] = {}

    def _robots_for(self, url: str):
        """Regelsatz für den Host. None = keine Einschränkungen.

        ⚠️ Die Fallunterscheidung ist die eigentliche Zusage des Kodex:
        NUR 200 (Regeln gelten) und 404/410 (es gibt keine robots.txt, alles
        frei) sind Freigaben. Alles andere – 401, 403, 429, 5xx, Zeitüberschreitung
        – heißt „wir wissen es nicht" und wird konservativ als Sperre gewertet.
        Früher fiel alles außer 401/403 in einen else-Zweig, der „keine
        Einschränkungen" protokollierte; ein 429 auf robots.txt hat den Host
        damit faktisch freigegeben – das Gegenteil der Zusage im README.
        """
        netloc = urlparse(url).netloc
        if netloc in self._robots:
            return self._robots[netloc]

        # robots.txt über die eigene Session laden (richtiger User-Agent):
        # ein nacktes urllib meldet sich als "Python-urllib/x.y", was z. B.
        # Cloudflare mit 403 beantwortet – dann hielten wir eine erreichbare
        # robots.txt fälschlich für gesperrt.
        letzter = "?"
        # Zweite Kategorie im Meldetext: zwei verschiedene Ursachen haben hier
        # dieselbe Wirkung (Host weg), und „nicht lesbar" nennt nur die
        # harmlosere. Bleibt leer, solange der Statuscode die Wirkung selbst
        # erklärt (401/403/429/5xx/Zeitüberschreitung).
        ursache = ursache_en = ""
        # Die Grenze hängt davon ab, WORAN es scheitert (siehe die Begründung
        # bei ROBOTS_NETZ_RETRIES): eine Antwort — auch eine abweisende — ist
        # eine Auskunft und wiederholt sich; ein Verbindungsabbruch ist keine
        # und kann beim nächsten Anlauf weg sein. Sie wird deshalb in jedem
        # Durchgang neu gesetzt, nicht einmal vorab.
        grenze, versuch = ROBOTS_RETRIES, 0
        while versuch < grenze:
            versuch += 1
            try:
                resp = self.session.get(f"https://{netloc}/robots.txt",
                                        timeout=REQUEST_TIMEOUT)
                letzter = f"HTTP {resp.status_code}"
                if resp.status_code == 200:
                    if "charset" not in resp.headers.get("Content-Type", "").lower():
                        resp.encoding = "utf-8"
                    self._robots[netloc] = RobotsRules.parse(resp.text)
                    log(f"robots.txt von {netloc} geladen und wird beachtet.")
                    return self._robots[netloc]
                if resp.status_code in (404, 410):
                    self._robots[netloc] = None
                    log(f"robots.txt von {netloc}: HTTP {resp.status_code} – "
                        f"es gibt keine, alles erlaubt.")
                    return None
                if 200 <= resp.status_code < 300:
                    # Nur 200 ist eine Freigabe (siehe oben) — ein anderes 2xx
                    # heißt: der Host HAT geantwortet, nur nicht mit der
                    # robots.txt. ⚠️ Das gehört in den Meldetext, sonst liest
                    # die nächste Sitzung „nicht lesbar" als Defekt der Site.
                    # Am 8.11.2026 nachgemessen: von diesem Rechner liefern
                    # www.europarl.europa.eu und action.wemove.eu HTTP 200 mit
                    # gültiger robots.txt (1778 bzw. 217 Byte); die HTTP 202 der
                    # Wochenberichte vom 26.10./2.11. entsteht erst am LAUFORT
                    # (Bot-Challenge aus GitHubs Rechenzentrum, bei WeMove
                    # zusätzlich ratenabhängig). Verhalten bleibt unverändert:
                    # der Körper trägt keine Regeln, also weiter konservativ.
                    # ⚠️ KURZ halten: wochenbericht.py:59 schneidet den Text bei
                    # 140 Zeichen ab, Dashboard und Monitor bei 200. Am
                    # 8.11.2026 durchgerechnet — ein ausformulierter
                    # Ursachensatz (182 Zeichen) drängt „Host komplett
                    # ausgelassen / KEINE frischen Daten" aus BEIDEN Vorschauen.
                    # Die Begründung steht deshalb hier im Kommentar, in der
                    # Meldung nur das Schlagwort.
                    if "user-agent:" in resp.text[:8000].lower():
                        ursache = ("Körper trägt robots.txt-Regeln, Statuscode "
                                   "aber kein 200. ")
                        ursache_en = ("Body carries robots.txt rules, but status "
                                      "code is not 200. ")
                    else:
                        ursache = ("Bot-Challenge statt robots.txt (hängt am "
                                   "Laufort). ")
                        ursache_en = ("Bot challenge instead of robots.txt "
                                      "(depends on the run location). ")
                # 401/403/429/5xx: einmal nachfassen, dann konservativ. Der
                # Server hat geantwortet — mehr Anläufe holen dieselbe Antwort.
                grenze = ROBOTS_RETRIES
                if versuch < grenze:
                    time.sleep(self.delay * versuch * 2)
            except requests.RequestException as exc:
                # Gar keine Antwort: zäher nachfassen und länger warten.
                letzter = str(exc)
                grenze = ROBOTS_NETZ_RETRIES
                if versuch < grenze:
                    log(f"robots.txt von {netloc}: Verbindung fehlgeschlagen "
                        f"(Versuch {versuch}/{grenze}) – neuer Anlauf in "
                        f"{ROBOTS_NETZ_PAUSE * versuch:.0f}s.")
                    time.sleep(ROBOTS_NETZ_PAUSE * versuch)

        # ⚠️ Als BEFUND melden, nicht nur ins Protokoll schreiben. Am 8.8.2026
        # nachgemessen: Ein komplett ausgelassener Host erzeugt in
        # _bestandspruefung() NULL Befunde – jeder Scraper wertet ein
        # ausbleibendes Ergebnis als "error", upsert schreibt dann nichts, und
        # der Bestand ist am Ende byte-gleich. Damit sind alle fünf Melder
        # blind: gesamt, online, ohne_titel, torsi und dubletten stehen
        # unverändert da. Der Lauf sähe aus wie „nichts Neues" – der
        # gefährlichste aller Zustände, weil er nach Erfolg aussieht.
        befund("warnung", THEMA_HOST_AUSGELASSEN,
               f"{netloc}: {letzter}. {ursache}Der Host wurde für diesen Lauf "
               f"komplett ausgelassen; von dort stammen KEINE frischen Daten. "
               f"Der Bestand bleibt unverändert stehen.",
               thema_en="Host skipped (robots.txt unreadable)",
               text_en=f"{netloc}: {letzter}. {ursache_en}The host was skipped "
                       f"entirely for this run; no fresh data came from it. The "
                       f"existing records stay as they are.")
        self._robots[netloc] = RobotsRules.BLOCK_ALL
        return self._robots[netloc]

    def allowed(self, url: str) -> bool:
        if not RESPECT_ROBOTS:
            return True
        try:
            rules = self._robots_for(url)
        except ValueError as exc:       # unzerlegbare Adresse („Invalid IPv6 URL")
            log(f"Adresse nicht lesbar ({exc}): {url[:80]}")
            return False
        if rules is None:
            return True
        try:
            return rules.can_fetch(self.user_agent, url)
        except Exception:
            # Ein Fehler im Auswerten darf nicht zur Freigabe führen.
            return False

    def get(self, url: str, timeout: int | None = None):
        """requests.Response oder None bei endgültigem Fehler.
        404/410 werden bewusst zurückgegeben (Offline-Erkennung).
        `timeout` überschreibt REQUEST_TIMEOUT (z. B. für große Archiv-Listen)."""
        if not self.allowed(url):
            log(f"robots.txt verbietet: {url}")
            return None
        start_host = urlparse(url).netloc
        for attempt in range(1, MAX_RETRIES + 1):
            try:
                resp = self.session.get(url,
                                        timeout=timeout or REQUEST_TIMEOUT)
                time.sleep(self.delay)
                # Fehlt im Content-Type das Charset, rät requests ISO-8859-1
                # (→ "fÃ¼r" statt "für"). Alle Zielplattformen liefern UTF-8.
                if "charset" not in resp.headers.get("Content-Type", "").lower():
                    resp.encoding = "utf-8"
                if resp.status_code in (404, 410):
                    return resp
                if resp.status_code >= 500:
                    raise requests.HTTPError(f"{resp.status_code}")
                # Weiterleitung auf einen ANDEREN Host: dessen robots.txt hat
                # bisher nie jemand gefragt, weil requests dem 301 selbst folgt
                # und allowed() nur die Startadresse sieht. Aufgefallen bei Ekō:
                # actions.eko.org/a/<slug> leitet auf action.eko.org um, wo ein
                # Bot-Schutz sitzt und die robots.txt nicht lesbar ist.
                if resp.history and urlparse(resp.url).netloc != start_host:
                    if not self.allowed(resp.url):
                        log(f"robots.txt des Weiterleitungsziels verbietet: "
                            f"{resp.url}")
                        return None
                return resp
            except requests.RequestException as exc:
                wait = self.delay * attempt * 2
                log(f"  Fehler bei {url} (Versuch {attempt}/{MAX_RETRIES}): "
                    f"{exc} – warte {wait:.1f}s")
                time.sleep(wait)
        return None


# ----------------------------------------------------------------------------
# Datenhaltung: laden, UPSERT, speichern (atomar)
# ----------------------------------------------------------------------------
FIELD_META = {
    "_README": "Petitions-Monitor. Datensaetze werden aktualisiert, nie ueberschrieben.",
    "fields": {
        "slug": "ID/Schluessel aus der URL",
        "merged_slugs": "frühere Schluessel, die auf diesen umgeleitet wurden",
        "url": "kanonische Petitions-URL",
        "petition_id": "interne numerische ID der Plattform oder null",
        "title": "Titel",
        "started_by": "Gestartet von",
        "recipient": "Adressat",
        "category": "Thema/Kategorie (falls die Plattform Kategorien hat)",
        "category_url": "Link zur Kategorieseite",
        "tags": "bis zu 10 aus dem Text abgeleitete Schlagwörter (zum Verlinken)",
        "summary": "Kurzbeschreibung (og:description)",
        "description_full": "komplette, gegliederte Beschreibung als bereinigtes HTML",
        "image_url": "Petitionsbild",
        "signatures": "aktueller Unterschriftenstand",
        "signatures_history": "Zeitreihe [{checked_at,count}]",
        "milestones": "Meilenstein-Marken [{threshold,timestamp}]",
        "updates": "Neuigkeiten [{timestamp,text}]",
        "signatures_von": "WeMove: Zahl stammt aus einer anderen Sprachfassung "
                          "derselben Kampagne {zweig,seite,checked_at}",
        "zaehler_geprueft": "WeMove: wann der Zähler DIESER Seite zuletzt "
                            "selbst gelesen wurde",
        "goal": "aktuelles Unterschriften-Ziel (falls die Plattform eines zeigt)",
        "start_date": "Startdatum (plattformabhängig ermittelt)",
        "notice_url": "amtliches Begleitdokument je Sprache {sprache: adresse}; "
                      "bei europarl die Mitteilung an die Mitglieder, aus der "
                      "das Zulaessigkeitsdatum stammt. Bleibt im Store, geht "
                      "NICHT in die App (der Link steckt in description_full)",
        "deadline": "Ende der Mitzeichnungs-/Unterschriftenfrist oder null",
        "closed": "true = nicht mehr mitzeichenbar (Frist abgelaufen/archiviert)",
        "phase": "Verfahrensstand der Plattform (z. B. mitzeichnung|beendet|archiv)",
        "status": "online | offline (erreichbar die Seite noch?)",
        "first_seen": "erstmals gescrapt (unveraenderlich)",
        "last_seen": "zuletzt online",
        "last_checked": "zuletzt geprueft",
        "offline_since": "seit wann offline oder null",
    },
}


class BestandUnlesbar(ValueError):
    """Die Bestandsdatei ist da, lässt sich aber nicht lesen."""


def load_store(data_file: Path) -> dict:
    """Bestand laden. Fehlt die Datei, ist er leer; ist sie KAPUTT, Abbruch.

    ⚠️ Bis zum 28.12.2026 wurde eine kaputte Datei umbenannt und leer
    weitergemacht. Der nächste Abschluss-Save schrieb dann einen Bestand aus
    den wenigen Petitionen dieses Laufs, und erste Sichtungen, Messreihen und
    Register waren weg. Jetzt hält monitor.py nur diese Plattform an, und die
    Datei bleibt unangetastet liegen."""
    if not data_file.exists():
        return {}
    try:
        data = json.loads(data_file.read_text(encoding="utf-8"))
        data.pop("_meta", None)
        return data
    except (ValueError, OSError, TypeError, AttributeError) as exc:
        raise BestandUnlesbar(
            f"{data_file.name} ist beschädigt ({exc}). Nichts überschrieben. "
            f"Rückweg: älteren Stand einspielen, in der CI über den Schalter "
            f"store_aus_repo.") from exc


def store_zur_anzeige(data_file: Path) -> dict:
    """Wie load_store, aber eine kaputte Datei zählt als leer (nur Lesewege)."""
    try:
        return load_store(data_file)
    except BestandUnlesbar as exc:
        log(f"WARNUNG: {exc}")
        return {}


def load_meta(data_file: Path) -> dict:
    if data_file and data_file.exists():
        try:
            return json.loads(data_file.read_text(encoding="utf-8")).get("_meta", {})
        # AttributeError: eine Datei mit „[]" hielt sonst den ganzen Sammellauf an.
        except (ValueError, OSError, AttributeError):
            pass
    return {}


# ---- Bilanz eines Laufs (19.9.2026) ------------------------------------
# Register, über die ein entdeckter Kandidat als ERLEDIGT gelten kann, in der
# Reihenfolge der Prüfung. Jeder Kandidat zählt in genau einen Topf; wer schon
# im Bestand steht, wird gar nicht erst gefragt. Neue Register gehören HIER
# hinein — sonst rutschen ihre Kandidaten stillschweigend nach "offen" und der
# Zweig sieht auf Dauer unfertig aus, obwohl niemand etwas holen müsste.
# Das dritte Feld: gehören diese Kandidaten IMMER in den Nenner, auch wenn die
# Entdeckung sie in diesem Lauf nicht gelistet hat?
#
# ⚠️⚠️ Der Unterschied ist nicht akademisch. `unbrauchbare` und `verworfen`
# stehen jeden Lauf wieder auf der Listenseite, sind also ohnehin in der
# Entdeckung — für sie ändert das Flag nichts. Eine WARTESCHLANGE dagegen
# (avaaz `archive_todo`, bundestag `backfill_todo`) steht NICHT auf der
# Listenseite: das sind Kandidaten, die wir nachweislich kennen und noch nicht
# geholt haben. Ohne das Flag fielen sie aus dem Nenner — die Kachel zeigte
# 100 %, während die Warteschlange voll ist. Genau davor schützte im
# avaaz-Scraper das alte `max(len(discovered)+len(campaigns),
# len(store)+len(arch_todo))`; diese Absicht wäre sonst verlorengegangen.
BILANZ_TOEPFE = (
    ("unbrauchbar",     ("unbrauchbare",),   False),  # geprüft, keine Petition
    ("verworfen",       ("verworfen",),      False),  # geprüft, aussortiert
    ("dublette",        ("dubletten",),      False),  # zweiter Pfad, gleiche Seite
    ("verschwunden",    ("archive_dead",),   True),   # geprüft, 404/410
    ("zurueckgestellt", ("archive_todo", "backfill_todo"), True),  # bekannt, offen
)
# Wie viele offene Schlüssel als Beispiel mitgeschrieben werden. Die Liste ist
# zum HINSEHEN da ("was fehlt denn?"), nicht als Arbeitsvorrat — bei Change.org
# wären es über 13.000 und der Bestand würde spürbar größer.
BILANZ_BEISPIELE = 50
# Kennzeichen „noch nicht nachgesehen" für den Vorstand der Bilanz. None geht
# dafür NICHT: None ist ein gültiges Ergebnis (Bestand ohne Bilanz), und wir
# würden bei jedem Speichern erneut die Datei lesen.
_UNGELESEN = object()
# Wie viele unbrauchbare Kandidaten die Kachel aufklappt. Der Rest steht in
# data/unbrauchbar.json — 102 Zeilen auf einer Kachel liest niemand, und die
# Datei ist ohnehin die Fassung, mit der sich rechnen lässt.
UNBRAUCHBAR_ZEIGEN = 25


def _bilanz(store: dict, entdeckt, meta: dict, zeit: str,
            zusatz: dict | None = None) -> dict | None:
    """Die Bilanz eines Laufs: jeder entdeckte Kandidat in genau einem Topf.

        gefunden = im_bestand + unbrauchbar + verworfen + zurueckgestellt + offen

    ⚠️⚠️ Die Gleichung gilt durch KONSTRUKTION — jeder Topf wird aus der
    Restmenge herausgeschnitten, die Zahlen entstehen erst danach durch len().
    Genau daran ist die alte Anzeige gescheitert: sie hielt `available` (was
    DIESER Lauf sah) gegen len(store) (was je gesammelt wurde) und bildete aus
    zwei verschiedenen Grundgesamtheiten einen Anteil. Ergebnisse waren
    "1906 von ~1871" und ein Rückstand, der nie kleiner wurde.

    `meta` ist die Sicht NACH diesem Lauf (prev, überschrieben von dem, was der
    Aufrufer gerade mitgibt) — sonst zählte ein Kandidat, den genau dieser Lauf
    als unbrauchbar abgelegt hat, noch als offen.

    Ohne entdeckte Menge gibt es KEINE Bilanz, sondern None: ein Altbestand und
    eine abgebrochene Entdeckung dürfen nicht als "alles erledigt" durchgehen.
    Eine erfundene 100 % wäre schlimmer als keine Angabe.
    """
    if entdeckt is None:
        return None
    zusatz = zusatz or {}
    rest = set(entdeckt)
    # Warteschlangen gehören in den Nenner, auch wenn die Listenseite sie nicht
    # (mehr) führt — siehe die Begründung an BILANZ_TOEPFE. Erst vereinigen,
    # dann zählen: `gefunden` ist alles, wovon wir wissen, nicht nur das, was
    # heute auf der Übersicht stand.
    for _name, felder, immer in BILANZ_TOEPFE:
        if immer:
            for feld in felder:
                rest |= set(als_register(meta.get(feld)))
    gefunden = len(rest)
    im_bestand = rest & set(store)
    rest -= im_bestand
    toepfe: dict[str, int] = {}
    for name, felder, _immer in BILANZ_TOEPFE:
        # Zwei Quellen je Topf: die dauerhaften Register im _meta (wemove führt
        # `unbrauchbare` über Läufe hinweg) und das, was GENAU DIESER Lauf
        # unterwegs eingeordnet hat (foodwatch erkennt Kategorieseiten erst
        # beim Abruf). Beides zusammen, sonst fehlt je nach Scraper die Hälfte.
        treffer: set = set(zusatz.get(name) or ())
        for feld in felder:
            treffer |= set(als_register(meta.get(feld)))
        treffer &= rest
        rest -= treffer
        toepfe[name] = len(treffer)
    bilanz = {"stand": zeit,
              "gefunden": gefunden,
              "im_bestand": len(im_bestand),
              **toepfe,
              "offen": len(rest),
              "offene_beispiele": sorted(rest)[:BILANZ_BEISPIELE],
              # Sätze, die dieser Lauf NICHT entdeckt hat, die aber im Bestand
              # stehen: bundestag holt beendete Petitionen per --backfill,
              # avaaz aus dem Archiv. Das ist der Wert, der früher als
              # "der Bestand ist größer als der Lauf" umschrieben wurde.
              "bestand_gesamt": len(store),
              "bestand_ausserhalb": len(store) - len(im_bestand)}
    summe = bilanz["im_bestand"] + bilanz["offen"] + sum(toepfe.values())
    if summe != gefunden:
        # Kann nur bei einem Programmierfehler auftreten (die Töpfe sind
        # disjunkt). Sichtbar machen statt schweigen — eine Bilanz, die nicht
        # aufgeht, ist keine Bilanz.
        bilanz["fehler"] = f"Summe {summe} weicht von gefunden {gefunden} ab"
    # ⚠️⚠️ Schlüsselraum-Sperre. Die ganze Rechnung ist ein Mengenschnitt; sie
    # setzt voraus, dass die Entdeckung DIESELBEN Schlüssel liefert, unter denen
    # der Bestand ablegt. foodwatch sammelt z. B. ganze PFADE
    # (/kampagnen/x/petition-y), legt aber unter dem letzten Wegstück ab —
    # ein Schnitt daraus ist leer, und die Kachel meldete "alles offen",
    # vollkommen plausibel aussehend. Ein leerer Schnitt bei zwei nichtleeren
    # Mengen ist praktisch nie die Wahrheit: lieber als Fehler ausweisen und
    # die Anzeige stumm schalten, als eine erfundene Zahl zeigen.
    if store and gefunden and not im_bestand:
        bilanz["fehler"] = (
            f"kein einziger der {gefunden} entdeckten Schlüssel steht im "
            f"Bestand ({len(store)} Sätze) – Verdacht auf verschiedene "
            f"Schlüsselräume (Pfad gegen Slug?)")
    return bilanz


def mitzeichenbar(rec: dict) -> bool:
    """Erreichbar und nicht beendet: dieselbe Regel wie die Hauptliste der App."""
    return rec.get("status", "online") == "online" and not rec.get("closed")


NEU_START_TAGE = 30


def neu_dazu(rec: dict, jetzt: _dt.datetime) -> bool:
    """In den letzten 24 Stunden gefunden UND vor höchstens NEU_START_TAGE
    gestartet. Ohne den zweiten Teil zählen nachgeholte alte Petitionen mit:
    am 27.12.2026 beim Europaparlament 446 auf einmal, viele von 2014 bis 2017.

    24 Stunden, nicht der letzte Lauf: es laufen zwei am Tag, und fand der
    zweite nichts, meldete die App „Heute nichts Neues“ trotz Neuzugängen vom
    Morgen. Ohne brauchbares Startdatum entscheidet allein der Fund. Steht nur
    das Jahr da (Europaparlament), zählt sein letzter Tag."""
    try:
        gefunden = _dt.datetime.fromisoformat(rec.get("first_seen") or "")
        if not jetzt - _dt.timedelta(hours=24) < gefunden <= jetzt:
            return False
    except (TypeError, ValueError):   # auch: Stempel ohne Zeitzone
        return False
    start = str(rec.get("start_date") or "")[:10]
    if len(start) == 4:
        start += "-12-31"
    try:
        tag = _dt.date.fromisoformat(start)
    except ValueError:
        return True
    return (jetzt.date() - tag).days <= NEU_START_TAGE


# Was eine Zwischenspeicherung vom letzten ABGESCHLOSSENEN Lauf behalten muss.
VORSTAND_FELDER = ("bilanz", "lauf_verlauf", "verlauf_felder_ab")


def _vorstand(meta: dict) -> dict:
    """Die Felder aus _meta, die bis zum nächsten Abschluss mitreisen."""
    out = {f: meta[f] for f in VORSTAND_FELDER if meta.get(f)}
    kennzahlen = meta.get("kennzahlen") or meta.get("kennzahlen_vorlauf")
    if kennzahlen:
        out["kennzahlen_vorlauf"] = kennzahlen
    return out


# ---- Seltener speichern (28.12.2026) ----------------------------------------
# Fast jede Schleife ruft nach JEDER Petition save(): bei openPetition 19 MB,
# bei Change.org 55 MB für einen geänderten Satz. Im Sammellauf schreibt eine
# Zwischenspeicherung deshalb höchstens einmal je Minute; die jeweils letzte
# ausgelassene wartet hier und wird nachgeholt, wenn die Plattform endet, auch
# bei Absturz oder Abbruch (monitor.py ruft dann ausstehendes_speichern()).
# Ein hart getöteter Prozess verliert so höchstens eine Minute Arbeit.
# Ohne sparsam_speichern() schreibt jeder Aufruf sofort, wie bisher.
SPEICHERN_ABSTAND_S = 60.0


def sparsam_speichern(an: bool = True) -> None:
    _TLS.sparsam = an
    _TLS.wartet = None
    _TLS.zuletzt_gespeichert = {}


def _speichern_zurueckstellen(store, data_file, extra_meta) -> bool:
    """True, wenn dieser Zwischenstand warten kann."""
    if not getattr(_TLS, "sparsam", False):
        return False
    wartet = getattr(_TLS, "wartet", None)
    if wartet and wartet[1] != data_file:
        ausstehendes_speichern()
    jetzt = time.monotonic()
    # Die erste Zwischenspeicherung schreibt sofort: sie belegt den Lauf.
    if jetzt - _TLS.zuletzt_gespeichert.get(data_file, float("-inf")) \
            >= SPEICHERN_ABSTAND_S:
        _TLS.zuletzt_gespeichert[data_file] = jetzt
        _TLS.wartet = None
        return False
    _TLS.wartet = (store, data_file, extra_meta)
    return True


def ausstehendes_speichern() -> None:
    """Holt die letzte zurückgestellte Zwischenspeicherung nach."""
    wartet = getattr(_TLS, "wartet", None)
    if not wartet:
        return
    _TLS.wartet = None
    _TLS.zuletzt_gespeichert.pop(wartet[1], None)
    save_store(*wartet, quiet=True)


def save_store(store: dict, data_file: Path, extra_meta: dict | None = None,
               quiet: bool = False) -> None:
    """Atomar (Temp-Datei + Rename): ein Abbruch mitten im Schreiben hinterlässt
    nie eine kaputte Datei. Wird bei jedem Scrape-Fortschritt aufgerufen, damit
    bei Absturz/Timeout nichts verloren geht.

    Beim Abschluss-Speichern (quiet=False) läuft zusätzlich die Selbstmeldung
    (siehe Abschnitt „Selbstmeldung der Scraper"): der fertige Bestand wird auf
    die Spuren bekannter Ausfälle geprüft, die Kennzahlen des Laufs wandern in
    eine Zeitreihe, und was sich VERSCHLECHTERT hat, geht ins CI. Dieser eine
    Punkt erreicht alle elf Scraper — jeder von ihnen endet hier."""
    if quiet and _speichern_zurueckstellen(store, data_file, extra_meta):
        return
    if not quiet:
        _TLS.wartet = None          # der Abschluss enthält alles Zurückgestellte
    online_now = sum(1 for r in store.values()
                     if isinstance(r, dict) and r.get("status") == "online")
    # ⚠️ Zentrales Lauf-Wissen (24.8.2026): was der laufende Scrape über sich
    # selbst gemeldet hat (lauf_meta_setzen: available nach der Entdeckung;
    # upsert: jeder neue Slug), wandert bei JEDER Speicherung mit ins _meta.
    # Ohne das würfe die nächste Zwischenspeicherung es weg, und ein Abbruch
    # (SIGINT der CI-Frist) hinterließe „unbekannt", obwohl die Entdeckung
    # längst gezählt hatte. Ausdrückliche extra_meta-Felder des Aufrufers
    # GEWINNEN: avaaz/bundestag/weact/wemove reichen eigene Felder durch, und
    # der Abschluss-Save nennt seine endgültigen Werte selbst.
    meta_extra = {**(getattr(_TLS, "lauf_meta", None) or {}),
                  **(extra_meta or {})}
    # ⚠️⚠️ Die Bilanz WEITERREICHEN (20.9.2026). Das _meta wird unten komplett
    # neu gebaut; was nicht in meta_extra steht, fällt weg. Die Bilanz entsteht
    # aber erst beim Abschluss-Save — zwischen zwei Läufen verschwand sie
    # deshalb bei der ersten Zwischenspeicherung und kam erst am Ende zurück.
    # Wirkung: während eines Laufs zeigte die Kachel „Bilanz noch nicht
    # erhoben", und ein Lauf, der vorher stirbt, nahm sie ganz mit. Dieselbe
    # Falle, die für `verworfen` seit 30.8.2026 dokumentiert ist; die
    # Gegenmaßnahme dort ist eine Zeile ganz oben in run(), hier muss sie
    # zentral stehen, weil keine Bilanz aus dem Scraper kommt.
    # Der Vorstand wird EINMAL je Plattform gelesen, nicht bei jedem Speichern.
    # ⚠️⚠️ Seit 27.12.2026 gilt das auch für das LAUFGEDÄCHTNIS (VORSTAND_FELDER).
    # Bis dahin fiel lauf_verlauf bei der ersten Zwischenspeicherung weg, und
    # der Abschluss las seinen Vergleichswert aus genau dieser Datei: die
    # Zeitreihe begann bei jedem Lauf neu (europarl: 1 bis 4 statt 30 Einträge)
    # und der Einbruch-Melder verglich gegen nichts.
    # ⚠️ `kennzahlen` selbst wird NICHT weitergereicht: ihr Fehlen ist für
    # monitor._abschlussmarke() der Beleg „nicht zu Ende gekommen". Die Werte
    # des letzten Abschlusses reisen deshalb als `kennzahlen_vorlauf` mit.
    vorher = getattr(_TLS, "meta_vorher", _UNGELESEN)
    if vorher is _UNGELESEN or vorher[0] != data_file:
        vorher = (data_file, _vorstand(load_meta(data_file)))
        _TLS.meta_vorher = vorher
    for feld, wert in vorher[1].items():
        if feld == "bilanz" or quiet:
            meta_extra.setdefault(feld, wert)
    if not quiet:
        prev = load_meta(data_file)
        vor_kennzahlen = (prev.get("kennzahlen")
                          or prev.get("kennzahlen_vorlauf") or {})
        # Rückfall für Bestände, die noch vor der Selbstmeldung entstanden
        # sind: dort gibt es nur online_count. Ohne das wäre der erste Lauf
        # nach der Umstellung blind für den Online-Einbruch.
        if "online" not in vor_kennzahlen and isinstance(prev.get("online_count"), int):
            vor_kennzahlen = {**vor_kennzahlen, "online": prev["online_count"]}

        # Erst aufräumen, dann prüfen — die entfernten Bruchstücke werden der
        # Prüfung ausdrücklich mitgegeben, damit ein frischer Rückfall trotz
        # Aufräumen gemeldet wird (siehe _entferne_bruchstuecke).
        entfernt = _entferne_bruchstuecke(store)
        if entfernt:
            log(f"{len(entfernt)} abgeschnittene Adresse(n) aus dem Bestand "
                f"entfernt, z. B. {', '.join(entfernt[:3])}.")
        neue_befunde, kennzahlen = _bestandspruefung(store, vor_kennzahlen,
                                                     entfernt)
        key = getattr(_TLS, "platform", None) or "_cli"
        with BEFUND_LOCK:
            gemeldet = list(BEFUNDE.pop(key, []))
        befunde = gemeldet + neue_befunde

        verlauf = list(prev.get("lauf_verlauf") or [])
        # Lauf-Metadaten NEBEN die Bestandskennzahlen (17.9.2026): woher der
        # Lauf kam und wie viele Sätze er neu brachte. Beides bewusst nur im
        # VERLAUFSEINTRAG, nicht in meta_extra["kennzahlen"] — das ist der
        # Vorher-Nachher-Vergleichswert des nächsten Laufs (vor_kennzahlen
        # oben) und soll reine Bestandszahlen enthalten. "neu" hat dort ohnehin
        # keinen Sinn: der Vergleich sucht Einbrüche, keine Zuwächse.
        eintrag = {**kennzahlen,
                   "herkunft": lauf_herkunft(),
                   "neu": _neuzugaenge(meta_extra)}
        verlauf.append(eintrag)
        meta_extra["lauf_verlauf"] = verlauf[-VERLAUF_MAX:]
        meta_extra["kennzahlen"] = kennzahlen
        # Die Bilanz nur beim ABSCHLUSS-Save (quiet=False): eine
        # Zwischenspeicherung sähe den halb abgearbeiteten Vorrat und schriebe
        # einen Rückstand fest, den es am Ende des Laufs nicht mehr gibt.
        # ⚠️ Registerstand NACH diesem Lauf lesen: was der Aufrufer gerade
        # mitgibt (meta_extra) gewinnt über den alten Stand (prev).
        bilanz = _bilanz(store, getattr(_TLS, "entdeckt", None),
                         {**prev, **meta_extra}, kennzahlen["zeit"],
                         getattr(_TLS, "entdeckt_zusatz", None))
        if bilanz is not None:
            meta_extra["bilanz"] = bilanz
        # ⚠️⚠️ Ab wann tragen die Einträge "herkunft" und "neu"? Die Grenze muss
        # im Bestand STEHEN, sonst kann ein späterer Auswerter „vor der
        # Umstellung" nicht von „Feld ging verloren" unterscheiden — und würde
        # die bis zu VERLAUF_MAX Alt-Einträge stillschweigend als lokal/0
        # verbuchen. Einmal gesetzt, wandert der Wert nicht mehr: alles mit
        # zeit < verlauf_felder_ab ist rückwirkend nicht mehr zu ermitteln.
        # ⚠️ Die Marke ist zum ANZEIGEN da („Herkunft erst ab …"), NICHT zum
        # Aussortieren: die Zeitstempel tragen gemischte Zonen (+02:00 lokal,
        # +00:00 aus der CI), ein String-Vergleich zeit < marke liefert an der
        # Stundengrenze das falsche Ergebnis (dieselbe Falle wie bei den
        # Startdaten in _bestandspruefung). Wer je Eintrag entscheiden will,
        # nimmt verlauf_herkunft()/verlauf_neu() — die prüfen das FELD.
        meta_extra["verlauf_felder_ab"] = (prev.get("verlauf_felder_ab")
                                           or eintrag["zeit"])
        meta_extra["befunde"] = befunde
        # health_warning bleibt als Feld erhalten: die Dashboard-Kachel und
        # ältere Bestände lesen es. Es trägt jetzt den ersten Befund.
        erste = next((b for b in befunde if b.get("stufe") == "warnung"), None)
        meta_extra["health_warning"] = (
            f"{erste['thema']}: {erste['text']}" if erste else None)
        meta_extra["online_count"] = online_now
        _TLS.meta_vorher = (data_file, _vorstand(meta_extra))  # ab jetzt neu
        _melde_an_ci(data_file.stem.replace("_petitions", ""), befunde)

    out = {"_meta": {**FIELD_META, "generated_at": now_iso(),
                     "petition_count": len(store), **meta_extra}}
    out.update(store)
    tmp = data_file.with_name(data_file.name + ".tmp")
    tmp.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(data_file)
    if not quiet:
        log(f"{data_file} gespeichert ({len(store)} Petitionen).")


def upsert(store: dict, slug: str, new: dict, list_hint: dict,
           status: str, ts: str, default_url: str) -> None:
    """Fügt ein/aktualisiert einen Datensatz, ohne Bestehendes zu verlieren."""
    if slug not in store:
        # Neu-Meldung ZENTRAL statt in 16 Scraper-Zweigen (24.8.2026): jeder
        # neue Satz landet sofort im Lauf-Wissen dieses Threads; save_store
        # schreibt es bei jeder Zwischenspeicherung mit, die Meldung überlebt
        # damit einen Abbruch. Nur unter monitor.py aktiv (set_progress_platform
        # legt das Dict an) — Standalone-Aufrufe verhalten sich unverändert.
        _lm = getattr(_TLS, "lauf_meta", None)
        if _lm is not None:
            _lm.setdefault("new_petitions_last_run", []).append(slug)
    rec = store.get(slug, {})
    rec.setdefault("slug", slug)
    rec.setdefault("first_seen", ts)
    rec.setdefault("signatures_history", [])

    if status == "online":
        for key, val in (new or {}).items():
            if val not in (None, "", [], {}):
                rec[key] = val
        if list_hint.get("started_by") and not rec.get("started_by"):
            rec["started_by"] = list_hint["started_by"]
        sig = list_hint.get("signatures")
        if sig is None:
            sig = rec.get("signatures")
        if sig is not None:
            rec["signatures"] = sig
            last = rec["signatures_history"][-1] if rec["signatures_history"] else None
            if not last or last.get("count") != sig:
                rec["signatures_history"].append({"checked_at": ts, "count": sig})
        rec["status"] = "online"
        rec["last_seen"] = ts
        rec["offline_since"] = None
        rec.pop("offline_misses", None)
        tags = make_tags(rec)
        if tags:
            rec["tags"] = tags
    elif status == "offline":
        # Nicht beim ersten Fehlschlag abschalten: eine kurzzeitig blockende
        # Quelle (WAF-/Fehlerseite, Rate-Limit) darf keine ganze Plattform auf
        # "offline" kippen. Erst nach OFFLINE_CONFIRMATIONS Läufen in Folge.
        misses = int(rec.get("offline_misses") or 0) + 1
        rec["offline_misses"] = misses
        if rec.get("status") == "offline" or misses >= OFFLINE_CONFIRMATIONS:
            rec["status"] = "offline"
            if not rec.get("offline_since"):
                rec["offline_since"] = ts
        else:
            rec["status"] = "online"      # noch unbestätigt → vorerst behalten

    # Auch im Offline-Zweig darf ein Scraper die URL richtigstellen: wurde sie
    # früher durch eine Weiterleitung auf eine fremde Seite verfälscht (z. B.
    # die Startseite der Plattform), bekommt der Datensatz hier seine eigene
    # zurück. Sonst trügen mehrere entfernte Petitionen dieselbe URL.
    if status == "offline" and (new or {}).get("url"):
        rec["url"] = new["url"]

    rec["last_checked"] = ts
    rec.setdefault("url", default_url)
    store[slug] = rec


def merge_records(store: dict, old_key: str, new_key: str) -> bool:
    """Führt einen umbenannten Datensatz mit seinem Nachfolger zusammen.

    Anlass: Plattformen benennen Slugs um und leiten den alten Pfad auf den
    neuen um (WeAct: /petitions/giftexporte-stoppen → …-4). Wer den Store
    weiter unter dem alten Schlüssel führt, bekommt dieselbe Petition zweimal
    in die App – und weil die Detailseite die kanonische URL liefert, tragen
    beide Datensätze am Ende sogar dieselbe URL. Im Export teilen sie sich
    dann einen Volltext-Eintrag (publish.write_texts speichert je URL), einer
    der beiden Texte geht also verloren.

    Erhalten bleiben das ältere first_seen und die Historie des aufgelösten
    Datensatzes: übernommen werden alle Messpunkte, die AUSSERHALB des
    Zeitraums der Zielhistorie liegen (typischerweise die Zeit vor der
    Umbenennung). Die überlappenden werden bewusst verworfen – beide Slugs
    wurden eine Weile parallel gezählt und die beiden Seiten zeigen nicht
    zwangsläufig dieselbe Zahl (WeAct: 175.128 vs. 157.258 für dieselbe
    Petition). Ineinander sortiert ergäbe das eine Sägezahn-Kurve.

    Rückgabe: True, wenn zusammengeführt oder umbenannt wurde."""
    if old_key == new_key or old_key not in store:
        return False
    old = store.pop(old_key)
    new = store.get(new_key)

    if new is None:
        # Reine Umbenennung: der Datensatz wandert samt Historie mit. Die URL
        # wird verworfen, damit der folgende upsert() die aktuelle setzt –
        # sonst bliebe bei Plattformen ohne canonical-Link die alte stehen.
        old["slug"] = new_key
        old.pop("url", None)
        old["merged_slugs"] = sorted({*(old.get("merged_slugs") or []), old_key})
        store[new_key] = old
        return True

    for field, value in old.items():      # nur Lücken im Zieldatensatz füllen
        if field in ("slug", "url", "first_seen", "signatures_history",
                     "merged_slugs"):
            continue
        if new.get(field) in (None, "", [], {}):
            new[field] = value

    first_old, first_new = old.get("first_seen"), new.get("first_seen")
    if first_old and (not first_new or first_old < first_new):
        new["first_seen"] = first_old

    hist = new.get("signatures_history") or []
    extra = [e for e in (old.get("signatures_history") or []) if e.get("checked_at")]
    if hist and extra:
        von, bis = hist[0]["checked_at"], hist[-1]["checked_at"]
        extra = [e for e in extra if not von <= e["checked_at"] <= bis]
    if extra:
        new["signatures_history"] = sorted(hist + extra,
                                           key=lambda e: e.get("checked_at") or "")

    new["merged_slugs"] = sorted({*(new.get("merged_slugs") or []),
                                  *(old.get("merged_slugs") or []), old_key})
    store[new_key] = new
    return True


# ----------------------------------------------------------------------------
# Fortschritts-Status — PRO PLATTFORM, damit Scraper parallel laufen können.
# Jeder Lauf-Thread meldet über prog(); welcher Plattform ein Aufruf gehört,
# steht thread-lokal (_TLS.platform, gesetzt vom Server-Thread bzw. der CLI).
# ----------------------------------------------------------------------------
def _fresh_progress(key: str | None = None) -> dict:
    return {"running": False, "platform": key, "phase": "idle", "current": 0,
            "total": 0, "message": "", "finished_at": None, "error": None}


PROGRESS_MAP: dict[str, dict] = {}
PROGRESS_LOCK = threading.Lock()
_TLS = threading.local()


def set_progress_platform(key: str) -> None:
    """Bindet nachfolgende prog()-Aufrufe dieses Threads an eine Plattform."""
    _TLS.platform = key
    # ⚠️ Lauf-Wissen hier ZURÜCKSETZEN: sonst erbte die nächste Plattform des
    # Sammellaufs available/Neu-Liste der vorigen und schriebe sie in ihr
    # eigenes _meta (save_store nimmt _TLS.lauf_meta bei jedem Schreiben mit).
    _TLS.lauf_meta = {}
    # Dasselbe für die entdeckte Menge (19.9.2026). Sie liegt bewusst NEBEN
    # lauf_meta und nicht darin: save_store schreibt lauf_meta wörtlich ins
    # _meta, und ein set() ist nicht JSON-fähig — der Export risse ab.
    _TLS.entdeckt = None
    _TLS.entdeckt_zusatz = {}
    # Der gemerkte Vorstand gehört zur VORIGEN Plattform — sonst trüge der
    # nächste Bestand die Bilanz seines Vorgängers.
    _TLS.meta_vorher = _UNGELESEN


def lauf_meta_setzen(**felder) -> None:
    """Merkt, was DIESER Lauf über sich weiß (z. B. available direkt nach der
    Entdeckung). save_store schreibt die Felder ab sofort bei jeder
    Speicherung mit ins _meta; ausdrückliche extra_meta gewinnen. Ohne
    vorheriges set_progress_platform (Standalone-Aufruf eines Scrapers) ohne
    Wirkung — bewusst, damit Einzelläufe sich nicht anders verhalten."""
    d = getattr(_TLS, "lauf_meta", None)
    if d is not None:
        d.update(felder)


def entdeckt_setzen(menge) -> set:
    """Merkt die KANDIDATENMENGE dieses Laufs – nicht nur ihre Anzahl.

    Bis zum 19.9.2026 meldete jeder Scraper nur `available=len(...)`. Aus einer
    Anzahl lässt sich aber nicht sagen, WAS fehlt: „606 von ~708" konnte heißen
    „102 sind noch zu holen" oder „102 sind längst geprüft und als unbrauchbar
    abgelegt". Im Dashboard stand beides als Rückstand, und der Vorlauf-Planer
    schickte deshalb täglich fünf WeMove-Zweige hinter Seiten her, die der
    Scraper unmittelbar danach überspringt — auf Kosten des WAF-Fensters.

    Mit der Menge rechnet save_store die Bilanz als Mengenoperation (_bilanz):
    jeder entdeckte Kandidat landet in genau einem Topf. `available` wird
    weiterhin gesetzt, damit ältere Leser unverändert weiterlaufen.

    ⚠️ Die Menge wird dabei ENTDOPPELT. Kam derselbe Schlüssel zweimal aus der
    Entdeckung, zählte ihn `len(liste)` doppelt — ein Kandidat, der sich nie
    abarbeiten ließ, weil er nur einmal existiert. Eine Entdopplung wird
    gemeldet, nicht verschwiegen: sie ist ein Befund über die Quellseite.
    """
    roh = list(menge or ())
    m = {str(s) for s in roh}
    if len(m) != len(roh):
        log(f"Entdeckung: {len(roh) - len(m)} doppelte Kandidatenschlüssel "
            f"zusammengefasst ({len(roh)} → {len(m)}).")
    _TLS.entdeckt = m
    _TLS.entdeckt_zusatz = {}
    lauf_meta_setzen(available=len(m))
    return m


def entdeckt_klassifizieren(**toepfe) -> None:
    """Ordnet Kandidaten einem Bilanz-Topf zu, die DIESER Lauf unterwegs
    eingeordnet hat – z. B. `unbrauchbar=` für Seiten ohne Unterschriftenzähler
    oder `dublette=` für einen zweiten Pfad auf dieselbe Petition.

    Der Unterschied zu den Registern im _meta: die gelten über Läufe hinweg
    (wemove merkt sich unbrauchbare Seiten, um sie nicht täglich neu zu holen),
    das hier gilt nur für den laufenden Lauf. Für die Bilanz zählt beides
    gleich — ein eingeordneter Kandidat ist erledigt, egal woher man das weiß.

    ⚠️ Erwartet MENGEN von Schlüsseln, keine Anzahlen. Eine Anzahl ließe sich
    nicht überschneidungsfrei verrechnen: derselbe Kandidat könnte in zwei
    Töpfen gezählt werden und die Bilanz ginge über 100 %.
    """
    d = getattr(_TLS, "entdeckt_zusatz", None)
    if d is None:
        return
    for name, menge in toepfe.items():
        d.setdefault(name, set()).update(str(s) for s in (menge or ()))


def prog(**kw) -> None:
    key = getattr(_TLS, "platform", None) or "_cli"
    with PROGRESS_LOCK:
        PROGRESS_MAP.setdefault(key, _fresh_progress(key)).update(**kw)


def progress_snapshot() -> dict:
    """Gesamtbild für /status: aggregiertes running + Map aller Plattformen."""
    with PROGRESS_LOCK:
        platforms = {k: dict(v) for k, v in PROGRESS_MAP.items()}
    running = [k for k, v in platforms.items() if v.get("running")]
    return {"running": bool(running), "count_running": len(running),
            "running_platforms": running, "platforms": platforms}


# ----------------------------------------------------------------------------
# Selbstmeldung der Scraper
# ----------------------------------------------------------------------------
# WARUM ES DAS GIBT (Auftrag des Nutzers vom 4.8.2026). An einem einzigen Tag
# kamen drei Ausfälle ans Licht, die alle unbemerkt WEITERLIEFEN, weil niemand
# sie meldete:
#   1. Change.orgs Themen-Entdeckung lieferte seit unbekannter Zeit null Themen
#      — der Lauf war trotzdem grün, weil die Sitemaps die Lücke füllten.
#   2. Ein abschneidender regulärer Ausdruck erzeugte 81 Datensätze, die als
#      „gelöscht" galten; darunter eine Petition mit 72.111 Unterschriften.
#   3. WeMoves Warteschlange brach seit dem 6.7. bei Position 30 von 261 ab.
#      Die Abbruchmeldung stand im Protokoll — aber niemand liest 300 Minuten
#      Lauf-Log.
#
# Zwei Wege, absichtlich getrennt:
#   befund()/entdeckung()  der Scraper meldet selbst, was ihm auffällt
#   _bestandspruefung()    läuft OHNE Zutun der Scraper über den fertigen
#                          Bestand und sucht die Spuren, die genau diese Fälle
#                          hinterlassen. Deshalb greift sie für ALLE elf
#                          Plattformen, auch für die, die nie etwas melden.
#
# WOHIN ES GEHT: ins _meta der Datendatei (überdauert den Lauf und liegt im
# Actions-Cache), auf die Dashboard-Kachel und — im CI — als ::warning:: plus
# Tabelle in die Zusammenfassung des Laufs. Der letzte Weg ist derselbe wie in
# monitor.run_checks(); dort ist er erprobt.
#
# ⚠️ ALARM NUR BEI VERÄNDERUNG. „Nur zu melden reicht nicht, wenn niemand
# hinsieht" gilt auch andersherum: ein Warnhinweis, der bei jedem Lauf steht,
# wird nach drei Tagen überlesen. Ins CI geht deshalb ausschließlich, was sich
# gegenüber dem Vorlauf VERSCHLECHTERT hat; der Dauerzustand (WeMove trägt
# systembedingt 208 titellose Sätze) steht still auf dem Dashboard.

BEFUNDE: dict[str, list[dict]] = {}
BEFUND_LOCK = threading.Lock()
VERLAUF_MAX = 30       # so viele Läufe hält die Zeitreihe je Plattform

# -----------------------------------------------------------------------------
#  HERKUNFT EINES LAUFS (17.9.2026)
# -----------------------------------------------------------------------------
# Zwei verschiedene Fragen, die vorher beide als os.environ["GITHUB_ACTIONS"]
# dastanden und deshalb leicht verwechselt wurden:
#
#   in_github_actions()  „Versteht mich hier jemand, wenn ich ::warning:: rufe?"
#                        Eine Frage an den AUSGABEKANAL. Genau das meinten alle
#                        vier bisherigen Fundstellen (monitor.rotiere_auf_
#                        aeltestes, monitor.melde_eingefrorene, monitor.
#                        run_checks, _melde_an_ci) — sie schreiben ausnahmslos
#                        Workflow-Kommandos bzw. GITHUB_STEP_SUMMARY. Sie durften
#                        deshalb zusammengelegt werden.
#   lauf_herkunft()      „Wer hat diesen Lauf angestoßen?" Eine Frage an die
#                        HERKUNFT. Sie wird in den lauf_verlauf geschrieben und
#                        ist NICHT dasselbe: ein Ausgabekanal sagt nichts
#                        darüber, ob der Rechner des Nutzers oder ein Runner
#                        gescrapt hat.
#
# ⚠️ Warum der lokale Lauf ZWEI Werte hat: der Timer-Lauf läuft im dedizierten
# Klon PetitionsManager-cron (lokaler_pflege_lauf.sh, systemd-User-Timer), ein
# Handstart dagegen im geteilten Sitzungsbaum. Beide sehen kein GITHUB_ACTIONS,
# beide laufen über denselben Anschluss — als KANAL sind sie dasselbe. Für die
# Auswertung sind sie es nicht: der Timer-Lauf ist der regelmäßige Ertrag, ein
# Handstart ist meist ein Test (--limit, --platform, abgebrochen) und würde die
# Tageskurve verfälschen. Getrennt festhalten, zusammenrechnen kann der Leser
# immer noch (beide beginnen mit "lokal").
HERKUNFT_CI = "ci"                  # GitHub Actions
HERKUNFT_CRON = "lokal_cron"        # systemd-Timer im Klon PetitionsManager-cron
HERKUNFT_HAND = "lokal_hand"        # von Hand gestartet (Sitzungsbaum, Test)
HERKUNFT_UNBEKANNT = "unbekannt"    # ⚠️ NUR für Alt-Einträge, siehe verlauf_herkunft()
HERKUNFT_LIVE = (HERKUNFT_CI, HERKUNFT_CRON, HERKUNFT_HAND)
HERKUNFT_WERTE = HERKUNFT_LIVE + (HERKUNFT_UNBEKANNT,)

# Verzeichnisname des Pflege-Klons. Kein geratener Wert: derselbe Pfad steht
# fest verdrahtet in werkzeuge/systemd/petitionsmanager-pflege.service
# (ExecStart=…/PetitionsManager-cron/lokaler_pflege_lauf.sh).
PFLEGE_KLON_NAME = "PetitionsManager-cron"

# Ausdrückliche Übersteuerung, falls der Klon einmal anders heißt: eine Zeile
# `Environment=PM_HERKUNFT=lokal_cron` in der .service-Datei genügt dann. Nur
# HERKUNFT_LIVE ist zulässig — ein laufender Lauf ist nie "unbekannt".
HERKUNFT_ENV = "PM_HERKUNFT"


def in_github_actions() -> bool:
    """Läuft dieser Prozess in GitHub Actions, verstehen also ::notice::/
    ::warning:: und GITHUB_STEP_SUMMARY? Einzige Fundstelle der Abfrage."""
    return os.environ.get("GITHUB_ACTIONS") == "true"


def lauf_herkunft() -> str:
    """Woher kommt DIESER Lauf? Liefert immer einen Wert aus HERKUNFT_LIVE —
    ein laufender Prozess weiß über sich selbst Bescheid. HERKUNFT_UNBEKANNT
    kommt hier bewusst NICHT vor; den gibt es nur beim LESEN von Alt-Einträgen."""
    if in_github_actions():
        return HERKUNFT_CI
    gesetzt = os.environ.get(HERKUNFT_ENV)
    if gesetzt in HERKUNFT_LIVE:
        return gesetzt
    try:
        if Path(__file__).resolve().parent.name == PFLEGE_KLON_NAME:
            return HERKUNFT_CRON
    except OSError:
        pass
    return HERKUNFT_HAND


def verlauf_herkunft(eintrag: dict | None) -> str:
    """Herkunft eines lauf_verlauf-Eintrags SICHER lesen.

    ⚠️⚠️ Der Grund, warum es diese Funktion gibt: bis zum 17.9.2026 trugen die
    Einträge gar keine Herkunft, und in jedem Bestand stehen bis zu VERLAUF_MAX
    solcher Alt-Einträge. Ein fehlendes Feld heißt „kenne ich nicht" — es darf
    NICHT als „lokal" durchgehen, sonst schreibt die Auswertung dem Rechner des
    Nutzers bis zu 30 Läufe gut, die in Wahrheit aus der CI kamen. Rückwirkend
    ist die Herkunft nicht zu ermitteln und wird auch nicht geraten.
    Ab wann es sie gibt, sagt _meta["verlauf_felder_ab"]."""
    wert = (eintrag or {}).get("herkunft")
    return wert if wert in HERKUNFT_WERTE else HERKUNFT_UNBEKANNT


def verlauf_neu(eintrag: dict | None) -> int | None:
    """Neuzugänge eines lauf_verlauf-Eintrags SICHER lesen: None heißt
    „nicht gemessen", 0 heißt „gemessen, es waren keine".

    ⚠️ Dieselbe Falle wie bei der Herkunft, nur teurer: eine Summe über eine
    Liste, in der die Alt-Einträge als 0 gelten, sieht völlig plausibel aus.
    Wer summiert, muss die None-Einträge ZÄHLEN und die Lücke ausweisen.
    (bool ist in Python ein int — deshalb ausdrücklich ausgeschlossen.)"""
    wert = (eintrag or {}).get("neu")
    if isinstance(wert, bool) or not isinstance(wert, int) or wert < 0:
        return None
    return wert


def _neuzugaenge(lauf_meta: dict) -> int | None:
    """Wie viele Sätze kamen in diesem Lauf NEU dazu? Quelle ist das vorhandene
    new_petitions_last_run (upsert füllt es zentral, die Abschluss-Saves der
    Scraper reichen ihre eigene Liste durch) — keine zweite Zählung.

    ⚠️ „Feld fehlt" ist NICHT „0 neue" (dieselbe Lehre wie in
    ci_changeorg_done.py): fehlt der Schlüssel, hat niemand gezählt → None."""
    if "new_petitions_last_run" not in lauf_meta:
        return None
    wert = lauf_meta.get("new_petitions_last_run")
    if isinstance(wert, bool):
        return None
    if isinstance(wert, int):
        return wert if wert >= 0 else None
    if isinstance(wert, (list, tuple, set, dict)):
        return len(wert)
    return None

# Thema, unter dem der robots-Riegel einen ausgelassenen Host meldet. Steht als
# Konstante hier, weil zwei Stellen sich darauf verlassen (siehe host_gesperrt).
THEMA_HOST_AUSGELASSEN = "Host ausgelassen (robots.txt nicht lesbar)"


def host_gesperrt() -> bool:
    """Wurde für DIESE Plattform in DIESEM Lauf ein Host ausgelassen?

    Anlass (30.8.2026): Das Dashboard zählte eine Ursache mehrfach. Europarl
    stand mit „Host ausgelassen (HTTP 202)" da UND mit „Entdeckung: 0 Treffer",
    Ekō mit „Host ausgelassen (HTTP 429)" UND mit „Startdatum rückt nicht
    nach". Die zweite Zeile ist in beiden Fällen die garantierte Folge der
    ersten und sagt nichts Eigenes — wer täglich sieben Warnungen sieht, von
    denen drei dieselbe Sache meinen, sieht bald gar nicht mehr hin.

    ⚠️⚠️ Das naheliegende Kennzeichen `available == 0` trägt NICHT, obwohl es
    sich anbietet. Am 30.8. an den vier gesperrten Plattformen gemessen:
    Europarl 0, aber Ekō 39, Ekō (EN) 30, WeMove (EN) 698. Der Riegel greift
    dort erst NACH der Entdeckung (anderer Host bzw. spätere Phase), die
    Entdeckungszahl steht also längst. Wer auf available prüft, legt genau die
    Meldung nicht stumm, um die es geht.

    Deshalb das direkte Kennzeichen: der robots-Befund liegt beim Aufruf schon
    in BEFUNDE — er entsteht beim ersten Abruf, lange bevor eine Bestands-
    prüfung läuft. Unter dem Lock gelesen — rein vorsorglich: monitor.py
    arbeitet die Plattformen strikt sequenziell ab (kein --all, keine Threads;
    Stand 5.9.2026). Das Lock bleibt für den Fall künftiger Nebenläufigkeit
    und kostet nichts.

    ⚠️ Der Riegel-Befund selbst wird NIE unterdrückt — er ist die eigentliche
    Aussage. Stumm werden nur die Folgemeldungen."""
    key = getattr(_TLS, "platform", None) or "_cli"
    with BEFUND_LOCK:
        eintraege = list(BEFUNDE.get(key) or ())
    return any(b.get("thema") == THEMA_HOST_AUSGELASSEN for b in eintraege)


def eigene_adresse(kandidat: str | None, url: str,
                   muster: "re.Pattern[str]") -> str:
    """Die Adresse eines Datensatzes — aber nur, wenn sie zu IHM gehört.

    ``canonical`` und ``og:url`` sind Angaben der Gegenseite. Sie sind bequem
    (sie liefern die kanonische Schreibweise), aber sie sind FREMDE Angaben,
    und eine Quelle, die eine entfernte Petition auf eine Sammelseite
    umleitet, schreibt genau diese Sammelseite in unseren Datensatz. Danach
    tragen mehrere Petitionen dieselbe Adresse.

    Das ist in diesem Projekt inzwischen DREIMAL passiert und deshalb kein
    Einzelfall mehr, sondern eine Fehlerklasse:
      · WeAct — entfernte Petitionen wurden auf die Startseite umgeleitet; in
        der App standen Phantomsätze „WeAct – Die Petitionsplattform von
        Campact", mehrere mit derselben Adresse. Repariert mit einer eigenen
        Prüfung (``weact_scraper.ist_petitionsseite``, die zusätzlich einen
        Fremdhost kennt und deshalb dort bleibt).
      · Avaaz — die „This page is not valid"-Hülle nennt als ``og:url`` die
        Übersichtsseite. Repariert am 8.8.2026, zugleich Anlass für diese
        gemeinsame Fassung.
      · foodwatch und openpetition trugen denselben ungeprüften Zugriff. Ihre
        Quellen antworten heute mit sauberem 404 — der Fehler war dort also
        nur nicht scharf. Auf das Wohlverhalten einer fremden Seite zu bauen,
        ist aber keine Absicherung, sondern Glück.

    ``muster`` beschreibt, wie eine Detailadresse dieser Plattform aussieht.
    Passt der Kandidat nicht, gilt die angefragte Adresse — die ist per
    Konstruktion die richtige."""
    k = (kandidat or "").strip()
    return k if k and muster.search(k) else url


def eigener_link(href, base_url: str, muster: "re.Pattern[str]") -> str | None:
    """Einen auf der Seite gefundenen Link übernehmen — aber nur, wenn er auf
    der eigenen Plattform bleibt. Sonst None.

    Dieselbe Fehlerklasse wie bei ``eigene_adresse`` oben, nur eine Ebene
    tiefer: dort geht es um die Adresse des Datensatzes, hier um einen Link
    DARIN (bisher: die Kategorie).

    Die Falle steckt in ``urljoin``: der Name sagt „mit dem Basiswert
    zusammensetzen", aber das geschieht nur bei einem RELATIVEN Verweis. Ist
    der href absolut, gibt urljoin ihn unverändert zurück und der Basiswert
    bleibt ungenutzt. Ein Kategorie-Link, der im Petitionstext steht — und den
    Text schreibt ein beliebiger Dritter —, landete so als unsere
    Kategorieadresse in der App.

    ``muster`` beschreibt eine FERTIGE Adresse dieser Plattform und muss
    deshalb am Host verankert sein (``^https://…``). Das Suchmuster, mit dem
    der Link auf der Seite überhaupt gefunden wird, darf und soll lockerer
    bleiben: es muss auch relative Formen wie ``/categories/klima`` treffen.

    Das Schema prüft ``_sichere_url`` mit, damit kein ``javascript:`` durchkommt."""
    ziel = _sichere_url(href, base_url)
    return ziel if ziel and muster.match(ziel) else None


def befund(stufe: str, thema: str, text: str,
           thema_en: str = "", text_en: str = "") -> None:
    """Eine Auffälligkeit melden; `stufe` ist "warnung" oder "hinweis".
    Die Zuordnung zur Plattform läuft über denselben Thread-Kontext wie prog()
    — monitor.py --all scrapt mehrere Plattformen nebenläufig, ein einfaches
    Modul-Global würde ihre Meldungen vermischen.

    Die englische Fassung wird MITGESCHRIEBEN, nicht später übersetzt: der
    Befund entsteht beim Scrapen und liegt danach als fertiger Satz im _meta.
    Wer ihn erst im Dashboard übersetzen wollte, bräuchte dort eine Tabelle
    aller je erzeugten Sätze samt Zahlen darin. Fehlt die englische Fassung
    (Bestände von vor dem 8.8.2026), zeigt das Dashboard den deutschen Satz —
    sichtbar unübersetzt statt leer, und nach einem Lauf von selbst behoben."""
    key = getattr(_TLS, "platform", None) or "_cli"
    def kurz(t):
        return " ".join(str(t).split())[:300]
    eintrag = {"stufe": stufe, "thema": thema,
               "text": kurz(text), "zeit": now_iso()}
    if thema_en:
        eintrag["thema_en"] = thema_en
    if text_en:
        eintrag["text_en"] = kurz(text_en)
    with BEFUND_LOCK:
        BEFUNDE.setdefault(key, []).append(eintrag)
    log(f"BEFUND [{stufe}] {thema}: {eintrag['text']}")


def felder_gesehen(labels) -> None:
    """Sammelt die Feld-Beschriftungen, die auf einer Detailseite standen.

    Wird beim Parsen JEDER Petition gerufen und kostet nichts extra — das HTML
    liegt ohnehin vor. Gemeldet wird nicht hier, sondern einmal am Laufende
    über `felder_melden()`; sonst stünde derselbe Fund 91-mal am Lauf.

    ⚠️ Die Menge hängt am THREAD, nicht am Modul: `monitor.py --all` scrapt
    mehrere Plattformen nebenläufig, ein Modul-Global würde ihre Felder
    vermischen. Dieselbe Überlegung wie bei `befund()` — nur braucht es hier
    kein Lock, weil `threading.local()` je Thread eine eigene Menge führt.

    ⚠️⚠️ Gezählt wird, nicht nur gesammelt (30.8.2026, nach der Messung an
    innn.it). Eine reine Menge verschweigt das Entscheidende: dort standen über
    acht Seiten **31** Schlüssel, aber nur 22 auf allen. Unter den Wackligen
    waren `gclid`, `mtm_campaign` und `tracked_campaign` — Tracking-Parameter,
    keine Inhalte. Ohne die Häufigkeit im Bericht ist ein einmaliger Ausreißer
    von einem echten neuen Feld nicht zu unterscheiden, und genau diese
    Unterscheidung soll der Melder dem Menschen abnehmen.
    """
    zaehler = getattr(_TLS, "felder", None)
    if zaehler is None:
        zaehler = _TLS.felder = _collections.Counter()
    # Auch eine LEERE Ernte zählt als gesehene Seite — sonst stünde ein Feld,
    # das auf 3 von 2000 Seiten vorkommt, hinterher als „3 von 3".
    _TLS.felder_seiten = getattr(_TLS, "felder_seiten", 0) + 1
    zaehler.update({s for x in (labels or ())
                    if (s := str(x).strip())})


def felder_aus_meta(soup) -> None:
    """Erntet die Namen aller <meta>-Tags einer Detailseite.

    Der gemeinsame Feldraum der HTML-Plattformen. Am 30.8.2026 über je sechs
    bis neun echte Seiten je Plattform gemessen — er ist klein und erstaunlich
    stabil: changeorg 19 Namen auf 19 von 19 Seiten, bundestag 11 von 11,
    openPetition 10 von 10. Ein neuer og:-Eintrag ist dort also ein Signal und
    kein Rauschen.

    ⚠️ Geerntet werden NAMEN, nie Werte. WeAct liefert `csrf-token` und
    `csp-nonce` mit bei jedem Abruf wechselndem Inhalt — als Wert wäre das
    reines Rauschen, als Name ist es eine feste Größe.

    ⚠️ Diese Ernte ersetzt NICHT die plattformeigene: europarl hat eine
    Label-Wert-Tabelle, innn.it ein JSON-Objekt. Beide tragen mehr als ihre
    Meta-Tags, und beide behalten deshalb ihre eigene Ernte.
    """
    felder_gesehen((m.get("property") or m.get("name") or "").strip()
                   for m in soup.find_all("meta"))


def felder_zuruecksetzen() -> None:
    """Leert die Feld-Ernte dieses Threads.

    Ruft `felder_melden()` am Laufende ohnehin selbst; hier steht sie für
    Aufrufer, die VOR einer Ernte einen sauberen Stand brauchen — vor allem
    `selbsttest.py`. Damit muss niemand den internen Typ von `_TLS.felder`
    kennen; genau daran ist der Selbsttest beim Umbau auf Zählen zerbrochen.
    """
    _TLS.felder = _collections.Counter()
    _TLS.felder_seiten = 0


# --- Seitentechnik, die nie Petitionsinhalt trägt ---------------------------
# Am 17.9.2026 eingeführt, nachdem der Melder über fünf Plattformen 64 Namen
# gemeldet hatte und AUSNAHMSLOS alle Ballast waren: Yoast-Standardsätze,
# Bildmaße zum ohnehin geernteten og:image, Mongoose-Interna, Sprachangaben,
# die schon im Plattformschlüssel stecken. Einzeln eingetragen wären das 64
# Zeilen über fünf Dateien — und beim nächsten Yoast-Update wieder neue.
#
# ⚠️⚠️ Die Liste ist BEWUSST ENG. Sie sperrt nur, was sicher Technik ist:
# `og:description`, `og:title`, `title`, `description`, `keywords` und `date`
# stehen ABSICHTLICH NICHT hier — die können Inhalt tragen, und genau dafür
# gibt es den Melder. Wer hier großzügig ergänzt, schaltet ihn ab, statt ihn
# zu entrauschen. Im Zweifel: nicht eintragen, dann meldet er eben einmal.
#
# ⚠️ Ein Eintrag hier ist KEIN Ersatz für BEKANNTE_FELDER. Dort steht die
# plattformeigene Entscheidung („gesehen und verworfen"); hier steht, was auf
# JEDER modernen Website vorkommt und deshalb nirgends eine Entscheidung wert
# ist. Ein Name, der nur eine Plattform betrifft, gehört in BEKANNTE_FELDER.
_TECHNIK_PRAEFIXE = (
    "og:image:",        # :width :height :secure_url :type — nie og:image selbst
    "og:locale",        # auch og:locale:alternate; Sprache steckt im Schlüssel
    "article:",         # Yoast: publisher, modified_time, author
    "twitter:",         # Yoast-Zwillinge der og:-Felder
    "fb:",              # fb:app_id, fb:pages
    "msapplication-",
)
# ⚠️ `__` war hier zuerst als PRÄFIX gedacht (Mongoose-Interna) und ist an der
# Negativkontrolle gescheitert: es hätte auch `__inhalt_der_petition` geschluckt,
# also genau den Fall, für den es den Melder gibt. Die echten Namen sind zwei,
# und die stehen jetzt namentlich unten. Ein zu breites Muster verwirft STILL.
_TECHNIK_NAMEN = frozenset({
    "robots", "googlebot", "generator", "viewport", "charset",
    "og:ttl",                       # Cache-Dauer für den Facebook-Crawler
    "og:site_name",                 # Name der Website, nicht der Petition
    "theme-color", "color-scheme", "format-detection",
    "HandheldFriendly", "MobileOptimized", "apple-mobile-web-app-capable",
    "facebook-domain-verification", "google-site-verification",
    "csrf-token", "csp-nonce",      # wechseln bei JEDEM Abruf (siehe oben)
    "referrer", "mobile-web-app-capable",
    "__t", "__v",                   # Mongoose: Diskriminator (konstant
                                    # 'petition') und Versionszähler der
                                    # DB-Zeile — innn.it, 2158/2158 Seiten
})


def ist_seitentechnik(feld: str) -> bool:
    """True für Namen, die auf jeder Website stehen und nie Inhalt tragen."""
    f = str(feld).strip()
    return f in _TECHNIK_NAMEN or f.startswith(_TECHNIK_PRAEFIXE)


def felder_melden(bekannt, plattform_en: str = "") -> set[str]:
    """Meldet Feld-Beschriftungen, die der Scraper NICHT kennt. Einmal je Lauf.

    Warum es das gibt (30.8.2026, Auftrag des Users): ALLE bisherigen Melder
    fragen „fehlt etwas?" — `entdeckung()`, die Bestandsprüfungen (a)–(f), die
    Lösch-Bremse. Keiner fragt „ist etwas NEU da?". Deshalb stand bei europarl
    seit jeher ein Feld `Country` ungenutzt auf jeder Detailseite, und
    aufgefallen ist es erst, als der User danach fragte. Ein neues Feld der
    Quelle ist aber genau der Moment, in dem man entscheiden will, ob man es
    mitnimmt.

    ⚠️ `bekannt` muss BEIDES enthalten: die genutzten Felder UND die bewusst
    verworfenen. Sonst blinkt der Melder täglich für etwas, das längst
    entschieden ist — dieselbe Falle, für die `entdeckung()` sein
    `aufgegeben=True` hat. Ein Eintrag dort heißt „gesehen und entschieden",
    nicht „genutzt".

    Rückgabe: die unbekannten Beschriftungen (leer, wenn alles bekannt ist).
    """
    gesehen = getattr(_TLS, "felder", None) or _collections.Counter()
    seiten = getattr(_TLS, "felder_seiten", 0)
    _TLS.felder = _collections.Counter()    # nächster Lauf beginnt bei null
    _TLS.felder_seiten = 0
    unbekannt = {f for f in gesehen if f not in bekannt}
    # Seitentechnik wird nicht gemeldet, aber GEZÄHLT: ein stiller Filter, der
    # nirgends auftaucht, ist von einem kaputten Melder nicht zu unterscheiden.
    # Die Zahl steht unten im Text, damit auffällt, wenn sie plötzlich wächst.
    technik = {f for f in unbekannt if ist_seitentechnik(f)}
    neu = unbekannt - technik
    if not neu:
        return set()
    # Nach Häufigkeit sortiert: das Verbreitete zuerst. Ein Feld, das die
    # Quelle wirklich neu ausrollt, steht auf VIELEN Seiten; ein Ausreißer wie
    # `gclid` auf wenigen. Die Zahl dahinter ist die Entscheidungshilfe — ohne
    # sie ist beides derselbe Satz.
    geordnet = sorted(neu, key=lambda f: (-gesehen[f], f))
    # ⚠️ 6 → 12 am 17.9.2026: bei fünf Plattformen standen 37 von 64 Namen nur
    # als „… und N weitere" da — die Meldung war damit nicht abarbeitbar, man
    # konnte die Entscheidung gar nicht treffen, die sie verlangt. Seit dem
    # Technik-Filter sind echte Neufunde selten und wenige; 12 zeigt sie ganz,
    # ohne die Kachel zu sprengen.
    liste = ", ".join(f"{f} ({gesehen[f]}/{seiten})" for f in geordnet[:12])
    if len(geordnet) > 12:
        liste += f" … und {len(geordnet) - 12} weitere"
    if technik:
        liste += (f" (zusätzlich {len(technik)} Seitentechnik-Name(n) "
                  f"herausgefiltert)")
    befund("hinweis", "Neues Feld auf der Quellseite",
           f"{len(neu)} Beschriftung(en) stehen auf den Detailseiten, die der "
           f"Scraper nicht kennt (Zahl = auf wie vielen der {seiten} "
           f"geprüften Seiten): {liste}. Prüfen, ob sich daraus Inhalte holen "
           f"lassen — und die Entscheidung danach in BEKANNTE_FELDER eintragen "
           f"(auch ein „verworfen“ gehört dort hinein), sonst meldet dieser "
           f"Hinweis bei jedem Lauf erneut.",
           thema_en="New field on the source page",
           text_en=f"{len(neu)} label(s) appear on the detail pages that the "
                   f"scraper does not know (the number says on how many of the "
                   f"{seiten} pages checked): {liste}. Check whether they carry "
                   f"usable content – then record the decision in "
                   f"BEKANNTE_FELDER (a deliberate „ignore“ belongs there "
                   f"too), otherwise this note returns on every run.")
    return neu


def entdeckung(name: str, treffer: int, erwartet_min: int = 1,
               aufgegeben: bool = False, name_en: str = "",
               abrufe: int = 0, abrufe_ok: int = 0) -> int:
    """Einen Entdeckungszweig zählen und melden, wenn er (fast) leer bleibt.

    Genau hier fiel Change.org durch (Fall 1 oben): ein Zweig, der NICHTS mehr
    findet, ist selten eine Randnotiz — meist ist er die erste Stufe eines
    Ausfalls, den ein zweiter Zweig noch verdeckt. Gibt `treffer` unverändert
    zurück, damit sich der Aufruf um einen bestehenden Ausdruck legen lässt:
        topics = core.entdeckung("Themenseiten", len(discover_topics(f)))

    ``aufgegeben=True`` ist für den Fall, dass die QUELLE den Zweig abgeschafft
    hat — nicht wir. Dann ist die Null keine Störung, sondern der Normalfall,
    und eine tägliche Warnung darüber ist bloß Lärm, der die echten Warnungen
    entwertet. Umgekehrt wird die Rückkehr des Zweigs gemeldet: sie ist selten,
    sie ist gute Nachricht, und sie verlangt eine Handlung (Erwartung wieder
    scharf stellen).

    ``abrufe``/``abrufe_ok`` trennen zwei Lagen, die bis zum 30.11.2026
    denselben Satz bekamen: „der Zweig findet nichts MEHR" (Seitenumbau — die
    Seite kommt an, das Muster greift nicht) und „der Zweig kam gar nicht an"
    (die Quelle antwortet nicht mit Inhalt). Der alte Text behauptete immer das
    Erste und hat damit zweimal in die falsche Richtung gezeigt:
      · europarl 30.11.2026 — alle Länder-Suchen beantwortet die AWS-WAF am
        Laufort mit HTTP 202; von hier gemessen liefert dieselbe Adresse
        HTTP 200, 369.504 B und 89 Slugs für DE. Umgebaut war nichts.
      · foodwatch 16.11.2026 — vier Zweige auf einmal „Seitenumbau?", Ursache
        war HTTP 403 auf die vorgetäuschte Browser-Kennung (siehe
        foodwatch_scraper, EIGENE Kennung). Umgebaut war ebenfalls nichts.
    Der Aufrufer zählt in seiner EIGENEN Einheit (bei europarl ein Land, bei
    einer Listen-API eine Seite) und meldet, wie viele davon eine verwertbare
    Seite ergaben. ⚠️⚠️ Verwertbar heißt **HTTP 200**, nicht ``resp.ok``:
    ``ok`` ist jedes ``status < 400``, also auch die 202 der WAF — genau der
    Fall, um den es hier geht. ⚠️⚠️ Und es ist NICHT am Körper zu erkennen:
    am 30.11.2026 gemessen stehen „awswaf" und „challenge" auch in der
    erfolgreichen 200er-Seite (das WAF-JS-SDK ist regulär eingebunden). Wer
    hier einen Marker im HTML sucht, misst nichts.
    Ohne die beiden Angaben (``abrufe == 0``) bleibt der Text wörtlich der
    alte — die 15 noch nicht verdrahteten Aufrufe ändern ihre Meldung nicht.
    Verdrahtet sind die 6, deren Quellen am Laufort wegbrechen: europarl (1),
    foodwatch (3), wemove (2)."""
    zweig_en = name_en or name
    if aufgegeben:
        if treffer:
            befund("hinweis", f"Entdeckung „{name}“",
                   f"{treffer} Treffer – dieser Zweig galt als von der Quelle "
                   f"aufgegeben und liefert wieder. Erwartung wieder scharf "
                   f"stellen (aufgegeben=False).",
                   thema_en=f"Discovery “{zweig_en}”",
                   text_en=f"{treffer} hits – this branch was considered "
                           f"abandoned by the source and is delivering again. "
                           f"Re-arm the expectation (aufgegeben=False).")
        return treffer
    # ⚠️ Bei ausgelassenem Host schweigen: dass ein Zweig nichts findet, wenn
    # gar nicht abgerufen werden durfte, ist keine Erkenntnis. Europarl stand
    # am 30.8.2026 mit BEIDEN Zeilen im Dashboard („HTTP 202" und „0 Treffer –
    # erwartet mindestens 10") und lieferte damit zweimal dieselbe Auskunft.
    # Die Sperrmeldung bleibt, sie ist die eigentliche.
    if treffer < erwartet_min and not host_gesperrt():
        # ⚠️⚠️ Die Reihenfolge der Sätze ist gerechnet, nicht gewählt: der
        # Wochenbericht schneidet den Text bei 140 Zeichen (wochenbericht.py,
        # _meldungen), Dashboard und CI-Anmerkung bei 200 (:3647). Die
        # UNTERSCHEIDUNG („Quelle unerreichbar, KEIN Seitenumbau") muss
        # deshalb vor der Einordnung stehen — am 8.11.2026 hatte eine
        # Begründung voran die FOLGE aus beiden Vorschauen gedrängt.
        # ⚠️ Einzahl ist hier KEINE Kosmetik: foodwatch hat Zweige mit genau
        # EINEM Abruf (die Mitmachen-Übersicht ist die ganze Entdeckung), und
        # „0 von 1 Abrufen" wäre falsches Deutsch in einer Zeile, die der User
        # im Wochenbericht liest. Verbfreie Fügung, damit auch die Zahl davor
        # („0 von …") keine Beugung erzwingt.
        wort = "Abruf" if abrufe == 1 else "Abrufen"
        wort_en = "request" if abrufe == 1 else "requests"
        if abrufe and not abrufe_ok:
            befund("warnung", f"Entdeckung „{name}“",
                   f"{treffer} Treffer, aber 0 von {abrufe} {wort} mit "
                   f"HTTP 200: Quelle unerreichbar, KEIN Seitenumbau. Zweig "
                   f"UNGEPRÜFT, keine frischen Daten von dort. "
                   f"Der Bestand bleibt unverändert stehen.",
                   thema_en=f"Discovery “{zweig_en}”",
                   text_en=f"{treffer} hits – 0 of {abrufe} {wort_en} returned "
                           f"HTTP 200: source unreachable, NOT a page "
                           f"redesign. Branch UNTESTED, no fresh data from it. "
                           f"The records stay as they are.")
            return treffer
        # Teilweise durchgekommen: dann ist „Seitenumbau?" die richtige
        # Vermutung — die Quote gehört aber dazu, sonst fehlt sie genau dem,
        # der den nächsten Lauf vergleicht.
        quote = (f" HTTP 200 bei {abrufe_ok} von {abrufe} {wort}."
                 if abrufe else "")
        quote_en = (f" {abrufe_ok} of {abrufe} {wort_en} returned HTTP 200."
                    if abrufe else "")
        befund("warnung", f"Entdeckung „{name}“",
               f"{treffer} Treffer – erwartet mindestens {erwartet_min}. "
               f"Zweig vermutlich ausgefallen (Seitenumbau?).{quote}",
               thema_en=f"Discovery “{zweig_en}”",
               text_en=f"{treffer} hits – expected at least {erwartet_min}. "
                       f"The branch has probably failed (page redesign?)."
                       f"{quote_en}")
    return treffer


# Notbremse gegen Massen-Löschung durch "skip". Ein "skip" heißt "gehört nicht
# mehr in den Bestand" (nicht DE, kein Unterschriften-Formular mehr, keine
# Aktions-Kampagne …). Dieses Urteil stammt aus einer Heuristik auf FREMDEM
# HTML; ändert die Plattform ihren Seitenaufbau, fällt es für ALLE geprüften
# Sätze gleich aus. Früher löschte jeder Scraper solche Sätze sofort einzeln —
# ein einziger Lauf hätte so den ganzen Plattformbestand samt
# Unterschriften-Historie ausgelöscht (der Live-Bestand liegt nur im
# Actions-Cache, nicht im Repo). Deshalb wird ab einem auffälligen Anteil gar
# nicht gelöscht, sondern gewarnt.
STARTDATUM_ALT_TAGE = 90

# Erkennt QUELLTEXT, der als sichtbarer Text in einer Beschreibung gelandet ist
# (Prüfung (f) in _bestandspruefung). Am 30.8.2026 gegen alle 19.919
# ausgelieferten Volltexte gemessen: 25 Treffer, alle EINZELN angesehen und
# durchweg echt — kein Fehlalarm.
#
# ⚠️ Bewusst eng geschnitten, weil Fließtext durchaus geschweifte Klammern
# enthält. Ein CSS-Block zählt erst mit einer VOLLSTÄNDIGEN Deklaration
# („eigenschaft: wert;"), nicht schon bei einer Klammer. Die JS-Zweige nennen
# nur Formen, die in einem Petitionstext nichts verloren haben.
# ⚠️ Der Tag-Zweig ist die billigste Hälfte: nach sanitize_fragment DARF gar
# kein <style>/<script> mehr dastehen. Er allein hätte den Anlassfall aber
# NICHT gefunden — dort war das Tag ja weg und nur sein Inhalt übrig. Beide
# Hälften braucht es.
CODE_IM_TEXT_RE = re.compile(
    r"\{[^{}]{0,400}?[a-z-]{2,30}\s*:\s*[^{};]{1,160};[^{}]{0,400}?\}"
    r"|\bfunction\s*\([^)]{0,80}\)\s*\{"
    r"|\bdocument\.(?:getElementById|querySelector|write)\s*\("
    r"|\bwindow\.(?:location|addEventListener)\s*[.(=]"
    r"|\bvar\s+[A-Za-z_$][\w$]*\s*=\s*(?:function|\{|\[)"
    r"|<\s*(?:style|script|iframe|object|embed)\b",
    re.I)

# Ballast in der KURZFASSUNG — Prüfung (g), gebaut am 12.10.2026.
#
# ⚠️⚠️ Warum CODE_IM_TEXT_RE dafür nicht genügt, obwohl es dieselbe Sorte Müll
# sucht: `summary` ist bei 200 Zeichen abgeschnitten. Im einzigen bekannten Fall
# (changeorg_en /p/keeping-kids-safe-san-bernardino) endet die Kurzfassung
# genau VOR dem `<style>`-Teil — über alle 41 Bestände gemessen trifft
# CODE_IM_TEXT_RE dort **0 von 48.973**, während der Block sichtbar dasteht.
# Ein Wächter für diese Schicht braucht den ERÖFFNENDEN Marker, nicht die
# CSS-Form.
#
# ⚠️ Deshalb nur die Eröffnung `<!--[if` (maskiert und unmaskiert), nicht das
# lose `[if`: englische Petitionstexte schreiben sehr wohl „[if you agree]", und
# ein Melder, der täglich grundlos blinkt, gehört nach drei Tagen niemandem
# mehr. Der Abschluss `<![endif]-->` darf NICHT verlangt werden — er ist beim
# Kürzen auf 200 Zeichen regelmäßig abgeschnitten, und genau dieser Fall ist
# der Anlass.
#
# 📏 Gegen den echten Bestand gemessen, bevor es eingebaut wurde: über alle
# 41 Plattformen und 48.973 ausgelieferten Sätze findet dieses Muster **genau
# EINEN** Satz — den bekannten. `mso-` kommt dort **0×** vor; der Zweig ist
# reine Vorsorge für den Word-Einfügerest OHNE bedingten Block, den der
# Ballast-Fix per Bauart nicht fassen kann (er braucht `[if`).
# ⚠️ Grenze der Messung: gemessen wurde die AUSLIEFERUNG, der Melder liest den
# STORE. Der Store kann Sätze enthalten, die publish herausfiltert — der erste
# Lauf kann also Treffer zeigen, die in dieser Messung nicht vorkamen. Das ist
# kein Fehlalarm, sondern ein echter Befund über eine Schicht, die ich von
# außen nicht sehen konnte.
BALLAST_IN_KURZFASSUNG_RE = re.compile(
    r"(?:<|&lt;)!--\[if\b"
    r"|mso-[a-z-]{2,30}\s*:",
    re.I)
# Zweite, langsamere Stufe: so alt darf das jüngste start_date sein, bevor eine
# LAUFENDE Plattform auch ohne Neuzugänge gemeldet wird (Prüfung (e), Stufe 2).
# Am 30.8.2026 gemessen; die Begründung der Höhe steht dort.

STARTDATUM_MAX_ALTER = 30
# Tage, die das jüngste start_date eines Bestandes alt sein darf, bevor NEUE
# Sätze als verdächtig gelten (Prüfung (e) in _bestandspruefung). Am 29.8.2026
# an allen 17 Beständen gemessen; die Begründung der Zahl steht dort.

def startdatum_monatsgenau(platform: str) -> bool:
    """Trägt diese Plattform ein nur monatsgenaues start_date?"""
    return str(platform or "").startswith(STARTDATUM_MONATSGENAU_PRAEFIX)


def startdatum_kuratiert(platform: str) -> bool:
    """Veröffentlicht die Quelle dieser Plattform kuratiert statt laufend?"""
    return str(platform or "").startswith(STARTDATUM_KURATIERT_PRAEFIX)

SKIP_LOESCH_ANTEIL_MAX = 0.30   # >30 % skip unter den geprüften = Verdacht
SKIP_LOESCH_MIN_ABS = 10        # darunter greift die Bremse nicht (kleine Bestände)

# ---------------------------------------------------------------------------
# Register: welche Sätze hat ein Lauf per „skip" aus dem Bestand GELÖSCHT?
# ---------------------------------------------------------------------------
# ⚠️⚠️ Wozu (8.11.2026, Anlass foodwatch): Ein Kandidat, den der Lauf per
# „skip" aussortiert, steht über entdeckt_setzen() im Nenner der Bilanz, landet
# aber nie im Bestand und in keinem Topf — `_bilanz()` zählt ihn bei JEDEM Lauf
# neu als offen. Für eine Fußzeilenseite (`imprint`) ist das ein erfundener
# Rückstand; sie gehört per entdeckt_klassifizieren(unbrauchbar=…) eingeordnet.
#
# Für einen Satz, der im Bestand STAND, ist es das Gegenteil: dort ist genau
# dieses `offen` die einzige Spur eines Datenverlusts. Gemessen an foodwatch:
# zwei am 28.10.2026 beendete Aktionen verloren ihr `#form-counter`, lieferten
# „skip", entferne_skip löschte sie samt `signatures_history`, die Löschbremse
# griff nicht (2 < SKIP_LOESCH_MIN_ABS) — und `bilanz.offen = 2` war das
# EINZIGE, was davon übrig blieb.
#
# ⚠️⚠️ Ohne dieses Register sind die beiden Fälle nach EINEM Lauf nicht mehr zu
# unterscheiden: ist der Satz gelöscht, zählt der nächste Lauf denselben Slug
# als „neu", und eine Einordnung in der Neu-Schleife schöbe den Verlust in die
# Unbrauchbar-Spalte. Die Kachel ginge auf 0 offen und sähe gesund aus.
#
# Es ist bewusst KEIN Bilanz-Topf (BILANZ_TOEPFE): ein Topf würde den Kandidaten
# gerade aus dem Rückstand herausrechnen. Das Register sagt nur „diesen hier
# NICHT einordnen" — es hält den Melder laut.
PER_SKIP_ENTFERNT = "per_skip_entfernt"


def per_skip_register(data_file: Path) -> dict:
    """Das Register aus dem _meta des Bestandes, als {slug: grund}.

    ⚠️ Der Aufrufer muss es bei JEDEM Speichern wieder mitgeben
    (`extra_meta={core.PER_SKIP_ENTFERNT: reg, …}`) — save_store baut das _meta
    neu auf, was nicht in extra_meta steht, fällt weg. Dieselbe Falle, die für
    `verworfen` seit 30.8.2026 und für `bilanz` seit 20.9.2026 dokumentiert
    ist."""
    return als_register(load_meta(data_file).get(PER_SKIP_ENTFERNT))


def entferne_skip(store: dict, slugs, geprueft: int, plattform: str,
                  grund_de: str, grund_en: str = "", save=None,
                  register: dict | None = None) -> int:
    """Entfernt die als "skip" gesammelten Datensätze – aber nur, wenn ihr
    Anteil an den TATSÄCHLICH geprüften Sätzen unauffällig bleibt. `geprueft`
    ist die Zahl der Sätze mit echtem Ergebnis (online/offline/skip), NICHT die
    Gesamtzahl der bekannten: durch skip_recent läuft pro Tag nur ein Teil, und
    ein an der Gesamtzahl gemessener Anteil verschleierte den Markup-Bruch.

    `register` (optional, wird IN PLACE ergänzt) nimmt die gelöschten Slugs auf
    – siehe PER_SKIP_ENTFERNT. Nur wirklich Gelöschtes kommt hinein: greift die
    Bremse, bleiben die Sätze im Bestand und haben nichts zu vermerken.

    Rückgabe: Zahl der wirklich gelöschten Sätze (0, wenn die Bremse griff)."""
    if not slugs:
        return 0
    anteil = len(slugs) / max(geprueft, 1)
    if len(slugs) >= SKIP_LOESCH_MIN_ABS and anteil > SKIP_LOESCH_ANTEIL_MAX:
        befund("warnung", f"{plattform}: Massen-Löschung verhindert",
               f"{len(slugs)} von {geprueft} geprüften Einträgen als "
               f"„{grund_de}“ eingestuft ({anteil:.0%}). Das deutet auf einen "
               f"geänderten Seitenaufbau hin, nicht auf so viele entfernte "
               f"Petitionen – es wurde nichts gelöscht, die Sätze bleiben.",
               thema_en=f"{plattform}: mass deletion prevented",
               text_en=f"{len(slugs)} of {geprueft} checked entries flagged as "
                       f"“{grund_en or grund_de}” ({anteil:.0%}). This points to "
                       f"a changed page layout rather than that many removed "
                       f"petitions – nothing was deleted, the records stay.")
        return 0
    for s in slugs:
        store.pop(s, None)
        if register is not None:
            # Der Grund ist die ERHEBUNG für später: beim nächsten Lauf steht
            # damit ohne Zusatzabruf da, WARUM der Satz einmal verschwand.
            register[s] = grund_de
    log(f"  {len(slugs)} Eintrag/Einträge entfernt ({grund_de}).")
    if register is not None:
        log(f"  Register „einmal im Bestand“: {len(register)} Slug(s) – diese "
            f"bleiben in der Bilanz OFFEN, auch wenn sie erneut „skip“ "
            f"liefern.")
    if save:
        save()
    return len(slugs)


# ---------------------------------------------------------------------------
# Register verworfener Kandidaten
# ---------------------------------------------------------------------------
# ⚠️⚠️ Wofür das gut ist (30.8.2026 gemessen, Anlass Change.org): Ein Kandidat,
# den die Sprachprüfung verwirft, wurde bis dahin NIRGENDS vermerkt. Beim
# nächsten Lauf war er wieder „nicht im Bestand", die Entdeckung lieferte ihn in
# derselben Reihenfolge, und er belegte erneut einen der 500 Plätze des Deckels.
# Das Fenster stand also still: von 500 Abrufen je Lauf gingen rund 493 an
# Adressen, deren Antwort schon einmal gelesen und verworfen worden war — 12
# Minuten Serverlast pro Lauf, jeden Tag dieselbe, und die 13.826 nie geprüften
# Kandidaten wurden NIE erreicht. Nicht „langsam", sondern gar nicht.
#
# Das Register hält die Verwerfungen fest, die Kandidatenliste filtert damit vor,
# und das Fenster wandert. Es liegt im _meta des Bestandes und nicht in einer
# eigenen Datei, weil der Actions-Cache ausschließlich *_petitions.json sichert
# (.github/workflows/scrape.yml) — eine Extradatei wäre nach jedem Lauf weg.
VERWORFEN_MAX = 25000
# Obergrenze. Change.org kennt rund 16.100 Kandidaten, das Register kann also
# gar nicht darüber hinauswachsen; der Deckel ist ein Netz gegen eine Quelle,
# die eines Tages sehr viel mehr Adressen ausspielt. Bei ~64 Zeichen je Slug
# entspricht er rund 1,7 MB im Bestand.

VERWORFEN_BELEG_MIN = 10
# ⚠️⚠️ DIE NOTBREMSE, und sie ist wichtiger als der Nutzen des Registers.
# Bricht die Sprachprüfung (Change.org benennt "country" um, der Seitenaufbau
# ändert sich), liefert JEDE Seite „verworfen". Ohne Bremse schriebe ein
# einziger solcher Lauf den kompletten Kandidatenvorrat ins Register — und
# anders als beim Löschen von Datensätzen fiele das nie auf: der Bestand bliebe
# unverändert, es kämen nur nie wieder neue Petitionen dazu. Ein stiller,
# dauerhafter Totalausfall.
#
# Die Kontrolle ist deshalb bewusst KEINE Quote auf den Neuzugängen. Am
# 30.8.2026 an 60 echten Kandidaten gemessen: 59 verworfen, 1 angenommen
# (98,3 %). Bei einem so hohen Grundpegel ist „alles verworfen" von „fast alles
# verworfen" nicht zu unterscheiden — eine Quotenbremse hätte hier keine
# Trennschärfe.
#
# Stattdessen dient die NACHPRÜFUNG als Positivkontrolle: die bekannten Sätze
# sind per Konstruktion in der gesuchten Sprache, sie wurden ja einmal als
# solche angenommen. Erkennt der Parser sie weiterhin, funktioniert er. `belegt`
# zählt genau das — die Sätze, die dieser Lauf als gültig ANERKANNT hat. Im
# Normalfall sind das Hunderte, bei kaputtem Parser ist es 0.
# Die Frage „was zeigte diese Messung, wenn der Mechanismus kaputt wäre?" hat
# hier also eine klare Antwort, und das ist der ganze Zweck der Zahl.


def als_register(wert) -> dict:
    """Register als {slug: befund} – nimmt auch die frühere reine Liste an.

    ⚠️ Der Rückfall ist kein Zierrat: das Register wurde am 30.8.2026 zuerst als
    Liste ausgeliefert (`2b49f13`) und noch am selben Abend zur Tabelle
    erweitert. Ein Bestand, der dazwischen entstanden ist, trägt die Liste – ohne
    diese Zeile verlöre er sein ganzes Register, und zwar lautlos."""
    if isinstance(wert, dict):
        return dict(wert)
    return {s: "" for s in (wert or [])}


def merke_verworfene(bekannt, neu, belegt: int, plattform: str,
                     grund_de: str, grund_en: str = "",
                     max_gesamt: int = VERWORFEN_MAX) -> dict:
    """Erweitert das Register verworfener Kandidaten – aber nur, wenn derselbe
    Lauf auch BELEGT hat, dass die Prüfung noch funktioniert.

    `bekannt` ist das bisherige Register, `neu` ein {slug: befund} der in diesem
    Lauf verworfenen Kandidaten, `belegt` die Zahl der als gültig anerkannten
    Sätze (Positivkontrolle, siehe VERWORFEN_BELEG_MIN).

    ⚠️ Der `befund` (bei Change.org „<sprache>/<land>", z. B. „de/AT") ist die
    ERHEBUNG für später: er entsteht beim ohnehin nötigen Abruf und beantwortet
    ohne eine einzige Zusatzanfrage, was in den verworfenen Kandidaten steckt.
    Soll eines Tages ein weiteres Land dazukommen, steht damit schon fest,
    welche Adressen zu holen sind.

    Rückgabe: das neue Register. Bei greifender Bremse unverändert das alte –
    lieber ein Lauf ohne Fortschritt als ein dauerhaft vergifteter Vorrat."""
    vorher = als_register(bekannt)
    frisch = {s: b for s, b in als_register(neu).items() if s not in vorher}
    if not frisch:
        return vorher
    if belegt < VERWORFEN_BELEG_MIN:
        befund("warnung", f"{plattform}: Register nicht erweitert",
               f"{len(frisch)} Kandidat(en) als „{grund_de}“ eingestuft, aber "
               f"nur {belegt} Satz/Sätze in diesem Lauf als gültig anerkannt "
               f"(nötig: {VERWORFEN_BELEG_MIN}). Das deutet auf eine gebrochene "
               f"Sprachprüfung hin – die Kandidaten bleiben im Vorrat und "
               f"werden erneut geprüft.",
               thema_en=f"{plattform}: registry not extended",
               text_en=f"{len(frisch)} candidate(s) flagged as “"
                       f"{grund_en or grund_de}”, but only {belegt} record(s) "
                       f"accepted as valid in this run (required: "
                       f"{VERWORFEN_BELEG_MIN}). This points to a broken "
                       f"language check – the candidates stay in the pool and "
                       f"will be checked again.")
        return vorher
    register = {**vorher, **frisch}
    if len(register) > max_gesamt:
        # ⚠️ Nie still kürzen: was hier herausfällt, wird wieder abgerufen.
        # dict hält die Einfügereihenfolge, vorn stehen also die ältesten.
        entfallen = len(register) - max_gesamt
        register = dict(list(register.items())[entfallen:])
        log(f"  Register am Deckel ({max_gesamt}): {entfallen} älteste "
            f"Eintrag/Einträge entfallen und werden erneut geprüft.")
    # Die Erhebung mitprotokollieren — sonst steht sie zwar im Bestand, aber
    # niemand sieht sie im Lauf.
    verteilung = _collections.Counter(b for b in frisch.values() if b)
    spitze = ", ".join(f"{k} {v}" for k, v in verteilung.most_common(6))
    log(f"  Register: +{len(frisch)} verworfen ({grund_de}), "
        f"gesamt {len(register)}." + (f" Befunde: {spitze}" if spitze else ""))
    return register


UNKLAR_MIN_ABS = 10        # darunter ist es Rauschen (einzelne kaputte Seiten)
UNKLAR_ANTEIL_MAX = 0.30   # >30 % unlesbare Seiten = der Seitenaufbau hat sich geändert


def melde_unklare(unklar: int, gelesen: int, plattform: str) -> None:
    """Meldet Seiten, die geladen haben, aber WEDER einen Datensatz ergaben NOCH
    eine andere Sprache belegten.

    ⚠️⚠️ Warum es diese Meldung geben MUSS: Solange eine unlesbare Seite als
    „andere Sprache“ galt, schlug bei einem Bruch der Sprachprüfung die
    Massen-Lösch-Bremse an – laut, sichtbar, im Dashboard. Seit die beiden Fälle
    getrennt sind (scrape_petition: „skip“ nur bei BELEGTER Fremdsprache), kann
    derselbe Bruch nicht mehr löschen und nicht mehr ins Register schreiben –
    er wäre aber auch stumm. Ein Ausfall, der nichts kaputt macht und nichts
    sagt, ist keiner, den man bemerkt. Diese Funktion ist der Ersatz für den
    Alarm, den die Trennung weggenommen hat.

    `gelesen` sind die Seiten, die mit HTTP 200 antworteten – nur an denen ist
    der Anteil aussagekräftig. Netzfehler und 404 gehören nicht dazu."""
    if unklar < UNKLAR_MIN_ABS:
        return
    anteil = unklar / max(gelesen, 1)
    if anteil <= UNKLAR_ANTEIL_MAX:
        return
    befund("warnung", f"{plattform}: Seiten nicht mehr auswertbar",
           f"{unklar} von {gelesen} geladenen Seiten ergaben weder einen "
           f"Datensatz noch eine erkennbare Sprache ({anteil:.0%}). Das deutet "
           f"auf einen geänderten Seitenaufbau hin – es wurde nichts gelöscht "
           f"und nichts als verworfen vermerkt.",
           thema_en=f"{plattform}: pages no longer parsable",
           text_en=f"{unklar} of {gelesen} loaded pages yielded neither a "
                   f"record nor a recognisable language ({anteil:.0%}). This "
                   f"points to a changed page layout – nothing was deleted and "
                   f"nothing was recorded as rejected.")


# ActionKit (WeMove, 350.org) beantwortet auch unfertige und Testseiten mit
# HTTP 200 — der Titel lautet dann „Enter a Title for <seitenname>". Solche
# Seiten sind keine Petitionen.
#
# Die Regel steht hier und nicht mehr in publish.py, weil BEIDE sie brauchen
# und sie auseinandergelaufen sind: publish verwarf die Platzhalter, das
# Dashboard kannte nur den LEEREN Titel. Am 8.8.2026 stand WeMove deshalb mit
# „13 ohne Titel" und „Vollständigkeit 100 %" da, während tatsächlich 54 von
# 263 Sätzen die App nie erreichten — die 41 Platzhalter zählte niemand. Eine
# Meldung, die den halben Ausfall verschweigt, ist schlimmer als keine.
PLATZHALTER_TITEL = re.compile(r"^\s*enter a title\b", re.I)


def brauchbarer_titel(rec: dict) -> bool:
    """Hat der Datensatz einen Titel, mit dem sich jemand etwas anfangen kann?

    Maßstab dafür, was publish.py ausliefert. Ohne Titel ist eine Petition in
    der App nicht lesbar, nicht suchbar und nicht sortierbar."""
    titel = (rec.get("title") or "").strip()
    return bool(titel) and not PLATZHALTER_TITEL.match(titel)


def _torsi(store: dict, ohne_titel: set) -> list[str]:
    """Slugs, die ANFANG eines anderen Slugs sind UND keinen Titel haben —
    die Signatur einer abgeschnittenen Adresse (Fall 2 oben).

    Beide Bedingungen sind nötig, das ist gemessen und nicht geschätzt
    (6.8.2026, elf Bestände): „Präfix" ALLEIN meldet bei innn.it 50 völlig
    gesunde Slugs, die zufällig Anfang eines längeren sind. Zusammen mit
    „ohne Titel" bleiben dort 0 übrig, während bei Change.org 21 der 23
    Präfix-Slugs übrig bleiben — genau die kaputten.

    Die sortierte Liste macht das billig: steht ein Slug am Anfang eines
    anderen, dann auch am Anfang seines unmittelbaren Nachfolgers."""
    slugs = sorted(k for k, v in store.items() if isinstance(v, dict))
    treffer = []
    for i in range(len(slugs) - 1):
        s, t = slugs[i], slugs[i + 1]
        if t != s and t.startswith(s) and s in ohne_titel:
            treffer.append(s)
    return treffer


def _entferne_bruchstuecke(store: dict) -> list[str]:
    """Abgeschnittene Adressen aus dem Bestand nehmen und zurückmelden.

    Das sind Slugs, die eine frühere Fassung von ``PETITION_SLUG_RE`` an der
    Prozent-Kodierung abgeschnitten hat (change.org, bis 4.8.2026): aus
    „…register-f%C3%BCr-waffen" wurde „…register-f%". Sie liefern 404, bleiben
    deshalb für immer titellos, werden nie ausgeliefert — und meldeten sich
    trotzdem jeden Tag als Dauerzustand, obwohl die Ursache längst behoben ist.
    Stand 8.8.2026 noch 23 Stück bei Change.org, von 81 am 4.8.

    Warum das gefahrlos ist: der Erkenner ist derselbe wie in der Meldung, und
    er ist gemessen — über elf Bestände am 6.8.2026 blieb bei „Präfix UND
    titellos" kein einziger gesunder Satz hängen. Entfernt wird ohnehin nur,
    was die App nie zu sehen bekommt; taucht der Slug doch wieder auf, holt ihn
    der nächste Lauf über die Sitemap zurück.

    ⚠️ Der Aufrufer muss ZUERST melden und DANN aufräumen (siehe save_store).
    Andersherum verdeckt das Aufräumen genau den Rückfall, für den die Meldung
    da ist: ein neu kaputter Ausdruck erzeugt Bruchstücke, die stillschweigend
    verschwinden, und niemand erfährt davon."""
    ohne_titel = {str(r.get("slug") or "") for r in store.values()
                  if isinstance(r, dict)
                  and not str(r.get("title") or "").strip()}
    weg = _torsi(store, ohne_titel)
    for slug in weg:
        store.pop(slug, None)
    return weg


def _bestandspruefung(store: dict, vorher: dict,
                      entfernte_torsi: list[str] | None = None
                      ) -> tuple[list[dict], dict]:
    """Prüft den FERTIGEN Bestand auf die Spuren bekannter Ausfälle.
    Liefert (neue Befunde, Kennzahlen). Die Kennzahlen wandern ins _meta und
    sind beim nächsten Lauf der Vergleichswert — ohne sie gäbe es keinen
    Vorher-Nachher, und ohne den keine Unterscheidung zwischen Dauerzustand
    und frischem Ausfall."""
    saetze = [v for v in store.values() if isinstance(v, dict)]
    gesamt = len(saetze)
    online = sum(1 for r in saetze if r.get("status", "online") == "online")
    ohne_titel = {str(r.get("slug") or "") for r in saetze
                  if not str(r.get("title") or "").strip()}
    # Platzhaltertitel getrennt zählen: sie sind KEIN „ohne Titel" (der Satz
    # hat einen), werden von publish.py aber genauso verworfen. Erst beide
    # zusammen ergeben die Zahl, die den Nutzer interessiert — wie viele Sätze
    # es nicht in die App schaffen.
    platzhalter = {str(r.get("slug") or "") for r in saetze
                   if PLATZHALTER_TITEL.match(str(r.get("title") or ""))}
    nicht_ausgeliefert = sum(1 for r in saetze if not brauchbarer_titel(r))
    # Hat der Aufrufer schon aufgeräumt, sind die Bruchstücke nicht mehr im
    # Bestand — gemeldet werden trotzdem die, die er entfernt hat.
    torsi = (_torsi(store, ohne_titel) if entfernte_torsi is None
             else entfernte_torsi)
    # Mehrere Datensätze auf DERSELBEN Adresse. Am 6.8.2026 über alle elf
    # Bestände gezählt: 0 von 14.354 — die Fehlalarmquote dieser Schwelle ist
    # also gemessen null, jede Dublette ist ein echter Befund. Bekannt ist der
    # Fall von Avaaz, wo sieben titellose Sätze auf der Übersichtsseite der
    # Plattform stehen statt auf je einer Petition; die Ursache ist offen (die
    # naheliegende Vermutung „gelöschte Petition leitet auf die Übersicht um"
    # ist widerlegt: Avaaz antwortet dort sauber mit 404).
    nach_url: dict[str, list[str]] = {}
    for r in saetze:
        u = str(r.get("url") or "")
        if u:
            nach_url.setdefault(u, []).append(str(r.get("slug") or ""))
    dubletten = {u: s for u, s in nach_url.items() if len(s) > 1}
    # Startdaten: jüngstes Datum und Deckung. Beides wandert in die Zeitreihe,
    # weil erst der Vorher-Nachher-Vergleich die Stagnation sichtbar macht
    # (Prüfung (e) unten). Auf TAGESEBENE geschnitten: die Zeitstempel tragen
    # gemischte Zonen ("+02:00" lokal, "+00:00" aus der CI), als ganze
    # Zeichenketten verglichen käme die falsche Reihenfolge heraus.
    startdaten = [str(r.get("start_date") or "")[:10] for r in saetze]
    startdaten = [d for d in startdaten if len(d) == 10 and d[4] == "-"]
    juengstes_start = max(startdaten) if startdaten else None
    kennzahlen = {"zeit": now_iso(), "gesamt": gesamt, "online": online,
                  "offline": gesamt - online, "ohne_titel": len(ohne_titel),
                  "platzhalter": len(platzhalter),
                  "nicht_ausgeliefert": nicht_ausgeliefert,
                  "torsi": len(torsi), "dubletten": len(dubletten),
                  "mit_start": len(startdaten),
                  "juengstes_start": juengstes_start}

    neu: list[dict] = []
    def merke(stufe, thema, text, thema_en="", text_en=""):
        eintrag = {"stufe": stufe, "thema": thema,
                   "text": " ".join(text.split())[:300],
                   "zeit": kennzahlen["zeit"]}
        if thema_en:
            eintrag["thema_en"] = thema_en
        if text_en:
            eintrag["text_en"] = " ".join(text_en.split())[:300]
        neu.append(eintrag)
        log(f"BEFUND [{stufe}] {thema}: {text}")

    v_ohne = vorher.get("ohne_titel")
    v_torsi = vorher.get("torsi")
    v_online = vorher.get("online")

    # (a) Titellose Sätze. Gemeldet wird der ZUWACHS, nicht der Stand: WeMove
    #     trägt bauartbedingt 208 titellose Sätze (Testvorlagen der Plattform),
    #     das ist bekannt und darf nicht täglich blinken. Doppelte Schwelle,
    #     damit weder ein großer Bestand (10 von 7.903 = Rauschen) noch ein
    #     kleiner (10 von 15 = Totalausfall) falsch bewertet wird.
    if isinstance(v_ohne, int) and gesamt:
        zuwachs = len(ohne_titel) - v_ohne
        anteil = zuwachs / gesamt
        if zuwachs >= 10 and anteil >= 0.02:
            merke("warnung", "Datensätze ohne Titel",
                  f"{v_ohne} → {len(ohne_titel)} von {gesamt} (+{zuwachs}). "
                  f"Titel werden vermutlich nicht mehr gelesen.",
                  thema_en="Records without a title",
                  text_en=f"{v_ohne} → {len(ohne_titel)} of {gesamt} "
                          f"(+{zuwachs}). Titles are probably no longer being "
                          f"read.")

    # (a2) Platzhaltertitel („Enter a Title for …"). Gleiche Schwellen wie (a),
    #      gleiche Begründung: WeMove trägt bauartbedingt Dutzende Testvorlagen,
    #      der Stand darf nicht blinken, der Zuwachs schon. Beim ersten Lauf mit
    #      dieser Kennzahl ist ``v_platz`` None — der Umstieg löst also keinen
    #      Fehlalarm aus, obwohl die Zahl neu im _meta auftaucht.
    v_platz = vorher.get("platzhalter")
    if isinstance(v_platz, int) and gesamt:
        zuwachs = len(platzhalter) - v_platz
        if zuwachs >= 10 and zuwachs / gesamt >= 0.02:
            merke("warnung", "Platzhaltertitel statt Petitionen",
                  f"{v_platz} → {len(platzhalter)} von {gesamt} (+{zuwachs}). "
                  f"Die Quelle liefert unfertige Seiten mit HTTP 200; sie "
                  f"werden nicht ausgeliefert.",
                  thema_en="Placeholder titles instead of petitions",
                  text_en=f"{v_platz} → {len(platzhalter)} of {gesamt} "
                          f"(+{zuwachs}). The source returns unfinished pages "
                          f"with HTTP 200; they are not published.")

    # (b) Abgeschnittene Adressen. Seit dem 8.8.2026 räumt der Lauf sie weg
    #     (_entferne_bruchstuecke), der Bestand trägt sie also nicht mehr vor
    #     sich her. Damit ändert sich, was die Zahl bedeutet: nicht mehr ein
    #     Dauerzustand, sondern was DIESER Lauf gefunden hat. Ab 3 ist es ein
    #     Ausdrucksfehler (Bundestag hat dauerhaft 1, gemessener Grundpegel);
    #     nach dem Aufräumen steht sie im Normalfall auf 0, jeder Wert darüber
    #     ist frisch entstanden und deshalb einen Hinweis wert.
    if len(torsi) >= 3 and (v_torsi is None or len(torsi) > v_torsi):
        merke("warnung", "Abgeschnittene Adressen",
              f"{len(torsi)} Slugs sind Anfang eines anderen und haben keinen "
              f"Titel, z. B. {', '.join(torsi[:3])}. Sie wurden entfernt — "
              f"prüfe den Ausdruck, der die Adresse aus der Seite zieht, sonst "
              f"entstehen sie beim nächsten Lauf neu.",
              thema_en="Truncated addresses",
              text_en=f"{len(torsi)} slugs are the beginning of another one and "
                      f"have no title, e.g. {', '.join(torsi[:3])}. They were "
                      f"removed — check the expression that extracts the "
                      f"address from the page, otherwise they come back on the "
                      f"next run.")

    # (c) Doppelt vergebene Adressen. Grundpegel gemessen 0 — deshalb genügt
    #     hier eine einzige, es braucht keinen Puffer. merge_records() liegt
    #     bereit, um zwei Sätze zusammenzuführen.
    v_dub = vorher.get("dubletten")
    if dubletten and (v_dub is None or len(dubletten) > v_dub):
        beispiel = next(iter(dubletten.items()))
        merke("warnung", "Mehrere Sätze auf derselben Adresse",
              f"{len(dubletten)} Adresse(n) doppelt vergeben, z. B. "
              f"{beispiel[0][:70]} für {', '.join(beispiel[1][:3])}. "
              f"Entweder wurde umbenannt (merge_records) oder eine Seite ohne "
              f"Petition ist in den Bestand geraten.",
              thema_en="Several records on the same address",
              text_en=f"{len(dubletten)} address(es) used more than once, e.g. "
                      f"{beispiel[0][:70]} for {', '.join(beispiel[1][:3])}. "
                      f"Either something was renamed (merge_records) or a page "
                      f"without a petition ended up in the store.")

    # (d) Einbruch des Online-Bestands (Fall 3: die Quelle blockt oder wurde
    #     umgebaut, die Petitionen sind gar nicht weg).
    if isinstance(v_online, int) and v_online >= 20 and online < v_online * 0.5:
        merke("warnung", "Online-Bestand eingebrochen",
              f"{v_online} → {online}. Quelle vermutlich blockiert oder "
              f"umgebaut – fast nie ein echtes Verschwinden.",
              thema_en="Online count collapsed",
              text_en=f"{v_online} → {online}. The source is probably blocking "
                      f"or was rebuilt – hardly ever a real disappearance.")

    # (e) Das Startdatum steht still, obwohl neue Sätze dazukamen (29.8.2026).
    #     Bis dahin fragte JEDE Prüfung hier nur „hat der Abruf geklappt?" —
    #     keine, ob das Angekommene noch aktuell ist. Genau darin ist
    #     openPetition unbemerkt verrottet: am 29.8. lieferte der Lauf zwölf
    #     neue Petitionen, das jüngste start_date im Bestand stand trotzdem
    #     seit dem 1.5.2026 still. Alle Melder blieben grün, weil der Abruf ja
    #     funktionierte.
    #
    #     Die Bedingung ist bewusst eng, damit sie sich selbst kalibriert und
    #     keine Schwellentabelle je Plattform braucht:
    #       · Es kamen NEUE Sätze dazu. Eine Plattform, die gerade nichts
    #         veröffentlicht, schweigt damit von allein — sonst blänke Avaaz
    #         (75 Tage ohne neues Datum, aber auch ohne neuen Satz) täglich.
    #       · Das jüngste Datum ist ÄLTER als STARTDATUM_MAX_ALTER. Neue Sätze
    #         mit alten Daten: genau das ist der Ausfall.
    #       · Mindestens ein Fünftel der Sätze trägt überhaupt ein Datum.
    #         WeAct hat 2 von 1907 (0,1 %) — dort fehlt das Feld im Schema der
    #         Quelle, das ist kein Ausfall und darf nicht blinken.
    #
    #     ⚠️ Ein erster Entwurf prüfte stattdessen „das jüngste Datum ist seit
    #     dem letzten Lauf nicht VORGERÜCKT". Der Prüfstand am echten Bestand
    #     hat ihn widerlegt: Change.org und innn.it hätten gemeldet, obwohl ihr
    #     jüngstes Datum von HEUTE war — mehrere Petitionen desselben Tages
    #     lassen das Tagesdatum eben stehen. Auf das Alter zu prüfen ist die
    #     Aussage, die gemeint war.
    #
    #     Beide Schwellen liegen in einer breiten Lücke der echten Werte,
    #     gemessen am 29.8.2026 über alle 17 Bestände:
    #       Deckung : 0 %, 0,1 %  →  dann erst wieder ab 56 %
    #       Alter   : 0, 0, 2, 3 Tage  →  dann erst wieder 40, 59, 75, 110, 120
    #     ⚠️ Der Bundestag liegt mit 40 Tagen als erster ÜBER der Schwelle: er
    #     meldet, sobald ein Lauf dort neue Sätze aufnimmt. Das ist Absicht —
    #     entweder das Feld hakt oder es startete wirklich seit 40 Tagen keine
    #     Petition; beides gehört gesehen. Wer die Schwelle anhebt, verliert
    #     genau diesen Fall und sollte die Zahlen oben neu messen.
    neu_dazu = len((getattr(_TLS, "lauf_meta", None) or {})
                   .get("new_petitions_last_run") or [])
    deckung = len(startdaten) / gesamt if gesamt else 0
    alter = None
    if juengstes_start:
        try:
            alter = (_dt.date.fromisoformat(kennzahlen["zeit"][:10])
                     - _dt.date.fromisoformat(juengstes_start)).days
        except ValueError:          # unerwartetes Format – lieber nicht raten
            alter = None
    #
    #     ⚠️⚠️ ZWEITE STUFE, nachgerüstet am 30.8.2026 — die erste hatte eine
    #     Lücke, und zwar genau an dem Fall, für den sie gebaut wurde. Im Lauf
    #     vom 30.8. meldete sie für eko (1 neuer Satz, Datum 225 Tage alt) und
    #     SCHWIEG für openPetition, dessen Daten seit 121 Tagen stehen — weil
    #     dort an dem Tag nichts Neues dazukam und die Bedingung `neu > 0`
    #     verlangt. Diese Bedingung schützt vor täglichem Blinken bei ruhigen
    #     Plattformen; sie blendet aber aus, was gerade still verrottet.
    #
    #     Zweite Stufe deshalb OHNE `neu > 0`, dafür mit deutlich höherer
    #     Altersschwelle und nur für Plattformen, die WIRKLICH gelaufen sind:
    #     `available > 0` heißt, die Entdeckung hat etwas gefunden. Ein
    #     gesperrter Host hat available == 0 und bekommt seine eigene Meldung
    #     (robots-Riegel und melde_eingefrorene) — der Bestand altert dort
    #     zwangsläufig, das ein drittes Mal zu melden wäre Lärm.
    #
    #     Grundpegel am 30.8.2026 über alle 17 Bestände, Alter des jüngsten
    #     Startdatums in Tagen:
    #       0, 0, 1, 4  ·  41 (bundestag) · 60 (wemove, wemove_en) · 76 (avaaz)
    #       ·  112 (weact, unter der Deckungsschwelle) · 121 (openpetition)
    #       ·  225 (eko) · 241 (europarl)
    #     Die 90 liegen in der Lücke 76 → 121. Damit meldet heute genau
    #     openPetition; bundestag/wemove/avaaz bleiben still, eko und europarl
    #     sind über available == 0 ausgenommen. Wer die Zahl ändert, misst
    #     diese Reihe bitte neu — sie ist der ganze Grund für ihre Höhe.
    verfuegbar = (getattr(_TLS, "lauf_meta", None) or {}).get("available")
    # ⚠️ Wurde ein Host ausgelassen, schweigen BEIDE Stufen. Ein veraltetes
    # Startdatum ist dann die garantierte Folge der Sperre und keine eigene
    # Auskunft; die Sperrmeldung steht ohnehin daneben. Der Riegel sitzt VOR
    # beiden Stufen, nicht nur vor Stufe 1: Ekō hat available = 39, Stufe 2
    # verlangt available > 0 — nur Stufe 1 stumm zu schalten hätte die
    # Warnung also bloß durch die andere ersetzt.
    # ⚠️ Der Riegel für Verfahrensdaten sitzt VOR beiden Stufen und ersetzt sie
    # durch einen Hinweis — siehe STARTDATUM_VERFAHRENSDATUM. Ohne den `elif`
    # liefe die Plattform in die Warnungen hinein, die hier gerade nicht
    # gemeint sind.
    if (getattr(_TLS, "platform", None) or "") in STARTDATUM_VERFAHRENSDATUM:
        if alter is not None and not host_gesperrt():
            merke("hinweis", "Startdatum ist ein Verfahrensdatum",
                  f"Tagesgenaues Datum bei {len(startdaten)} von {gesamt} "
                  f"Sätzen; es ist das Zulässigkeitsdatum aus der "
                  f"Mitteilung an die Mitglieder, nicht der Start der "
                  f"Petition. Das jüngste ist {alter} Tage alt "
                  f"({juengstes_start}) — bauartbedingt, weil das Dokument "
                  f"erst mit der Kommissionsantwort entsteht. Der Altersmelder "
                  f"ist hier deshalb ausgenommen.",
                  thema_en="Start date is a procedural date",
                  text_en=f"Day-exact date on {len(startdaten)} of {gesamt} "
                          f"records; it is the date of admissibility "
                          f"from the Notice to Members, not the start of the "
                          f"petition. The newest is {alter} days old "
                          f"({juengstes_start}) — by design, as the document "
                          f"is only drawn up once the Commission has replied. "
                          f"The ageing check is therefore skipped here.")
    # ⚠️ Zweite Ausnahmeart, eigener Zweig statt eines Eintrags in der Menge
    # oben: dort stünde WeMove unter dem europarl-Text („Zulässigkeitsdatum
    # aus der Mitteilung an die Mitglieder"), und das wäre schlicht falsch.
    # Die Wirkung wäre dieselbe, die AUSKUNFT eine erfundene.
    elif startdatum_monatsgenau(getattr(_TLS, "platform", None)):
        if alter is not None and not host_gesperrt():
            merke("hinweis", "Startdatum ist nur monatsgenau",
                  f"Datum bei {len(startdaten)} von {gesamt} Sätzen, aber nur "
                  f"auf den Monat genau (der Tag steht an der Quelle nicht, "
                  f"der Scraper setzt den 1.). Das jüngste ist "
                  f"{alter} Tage alt ({juengstes_start}) — das ist eine "
                  f"OBERGRENZE, die Petition kann bis zu 30 Tage jünger sein. "
                  f"Der Altersmelder ist hier deshalb ausgenommen; die "
                  f"Deckung bleibt geprüft.",
                  thema_en="Start date is month-granular only",
                  text_en=f"Date on {len(startdaten)} of {gesamt} records, but "
                          f"only accurate to the month (the source gives no "
                          f"day, the scraper fills in the 1st). The newest is "
                          f"{alter} days old ({juengstes_start}) — that is an "
                          f"UPPER BOUND, the petition may be up to 30 days "
                          f"younger. The ageing check is therefore skipped "
                          f"here; coverage is still verified.")
    # ⚠️⚠️ Vierte Ausnahmeart (8.11.2026): KEINE verwertbare Datumsdeckung.
    # Bis hierher fiel so ein Zweig durch die GANZE Kette und meldete gar
    # nichts — auf der Kachel war „keine Warnung" dann nicht von „überhaupt
    # nicht messbar" zu unterscheiden. An der Auslieferung über alle 41 Zweige
    # gemessen: SIEBEN haben 0 % Deckung (foodwatch, foodwatch_en/_fr/_nl,
    # threefifty, threefifty_en, eko_en) und weact 0,1 % (2 von 1986).
    # europarl und die wemove-Zweige tragen für dieselbe Lage längst eine
    # ausdrückliche ℹ (die beiden Zweige oben) — diese acht schwiegen.
    # ⚠️ Bewusst ℹ und nicht ⚠: dass eine Quelle kein Startdatum zeigt, ist
    # ihre Eigenschaft, kein Defekt bei uns (bei foodwatch steht es sogar im
    # Kopfkommentar des Scrapers). Still bleibt es bei leerem Bestand
    # (gesamt == 0, nichts auszusagen) und bei gesperrtem Host (dessen Meldung
    # steht daneben).
    # ⚠️⚠️ `deckung < 0.2` steht hier AUSDRÜCKLICH, obwohl dieser Zweig vor dem
    # Melder sitzt: ein bloßes `elif gesamt and not host_gesperrt()` wäre auch
    # für gesunde Zweige wahr und hätte den Altersmelder darunter vollständig
    # verschluckt — eine Reihenfolgefalle, die kein Test gemeldet hätte, weil
    # das Ergebnis „keine Warnung" heißt.
    elif deckung < 0.2 and gesamt and not host_gesperrt():
        if not startdaten:
            merke("hinweis", "Kein Startdatum an der Quelle",
                  f"Kein einziger der {gesamt} Sätze trägt ein Startdatum — "
                  f"die Quelle veröffentlicht keins. Der Altersmelder ist hier "
                  f"ausgenommen, weil er nichts messen KANN: „keine Warnung“ "
                  f"heißt auf dieser Kachel nicht „aktuell“, sondern „nicht "
                  f"messbar“.",
                  thema_en="Source publishes no start date",
                  text_en=f"Not one of the {gesamt} records carries a start "
                          f"date — the source does not publish one. The ageing "
                          f"check is skipped here because it CANNOT measure "
                          f"anything: on this card 'no warning' does not mean "
                          f"'up to date' but 'not measurable'.")
        else:
            merke("hinweis", "Startdatum nur bei wenigen Sätzen",
                  f"Datum bei {len(startdaten)} von {gesamt} Sätzen "
                  f"({deckung * 100:.1f} %), unter der Mindestdeckung von "
                  f"20 %. Der Altersmelder ist deshalb ausgenommen — aus so "
                  f"wenigen Sätzen ließe sich das Alter des Bestands nicht "
                  f"ablesen."
                  + (f" Jüngstes vorhandenes Datum: {juengstes_start}."
                     if juengstes_start else ""),
                  thema_en="Start date on only a few records",
                  text_en=f"Date on {len(startdaten)} of {gesamt} records "
                          f"({deckung * 100:.1f} %), below the 20 % minimum "
                          f"coverage. The ageing check is therefore skipped — "
                          f"the age of the collection cannot be read off so "
                          f"few records."
                          + (f" Newest date present: {juengstes_start}."
                             if juengstes_start else ""))
    elif deckung >= 0.2 and alter is not None and not host_gesperrt():
        # ⚠️⚠️ Trennt die beiden Fälle, die der Warntext darunter bisher nur
        # NEBENEINANDER nennen konnte („Feld wird nicht gelesen ODER die Quelle
        # hat nichts Neues"). Liefert ein Scraper über lauf_meta das jüngste
        # Startdatum, das die QUELLE selbst anbietet, ist die Frage entschieden:
        #   Quelle == Bestand  → die Quelle stagniert, wir lesen korrekt
        #   Quelle >  Bestand  → wir lesen etwas nicht  → Warnung bleibt
        #
        # Anlass (6.10.2026, bundestag): Der Melder warnte seit Wochen; die
        # Quelle bot als jüngstes ebenfalls 2026-08-17, davor kamen Daten im
        # 1–8-Tage-Rhythmus. Der Bundestag veröffentlicht seit dem 17.8. nichts
        # Neues in der Mitzeichnungsfrist — ein echter Befund über die WELT,
        # kein Fehlalarm. Die Schwelle anzuheben hätte ihn verdeckt; deshalb
        # wird hier nur die EINORDNUNG genauer, nicht der Melder stumm.
        # ⚠️ Kein Rückfall für Scraper ohne dieses Feld: fehlt es, bleibt es
        # beim alten Verhalten (die Warnung mit beiden Möglichkeiten).
        quelle_start = (getattr(_TLS, "lauf_meta", None) or {}).get(
            "quell_startdatum")
        quelle_stagniert = bool(
            quelle_start and juengstes_start
            and str(quelle_start) <= str(juengstes_start))
        if quelle_stagniert and alter > STARTDATUM_MAX_ALTER:
            merke("hinweis", "Quelle selbst liefert nichts Neueres",
                  f"Das jüngste Startdatum im Bestand ist {alter} Tage alt "
                  f"({juengstes_start}) — die Quelle bietet in diesem Lauf "
                  f"aber selbst nichts Neueres an (jüngstes dort: "
                  f"{quelle_start}). Der Scraper liest also korrekt; es "
                  f"erscheint dort nichts Neues. Kein Handlungsbedarf an "
                  f"unserem Code — wird die Quelle wieder aktiv, verschwindet "
                  f"dieser Hinweis von selbst.",
                  thema_en="Source itself offers nothing newer",
                  text_en=f"The newest start date in the store is {alter} days "
                          f"old ({juengstes_start}), but the source itself "
                          f"offers nothing newer in this run (newest there: "
                          f"{quelle_start}). So the scraper reads correctly; "
                          f"nothing new is being published. No action needed "
                          f"on our side — once the source becomes active "
                          f"again, this note disappears by itself.")
        elif (startdatum_kuratiert(getattr(_TLS, "platform", None) or "")
                and ((neu_dazu > 0 and alter > STARTDATUM_MAX_ALTER)
                     or (alter > STARTDATUM_ALT_TAGE
                         and isinstance(verfuegbar, int) and verfuegbar > 0))):
            # ⚠️⚠️ Die Bedingung ist ABSICHTLICH die Vereinigung der beiden
            # Warnzweige darunter — Wort für Wort dieselbe. Damit ist dieser
            # Zweig eine reine UMSTUFUNG: er kann keine Meldung erzeugen, wo
            # vorher keine war. Eine eigene (z. B. nur STARTDATUM_MAX_ALTER)
            # hätte zwischen 30 und 90 Tagen neue Hinweise erfunden.
            merke("hinweis", "Quelle veröffentlicht kuratiert",
                  f"Das jüngste Startdatum im Bestand ist {alter} Tage alt "
                  f"({juengstes_start}). Diese Quelle veröffentlicht aber "
                  f"KURATIERT: ihr „Neu\"-Feed ist nicht chronologisch "
                  f"sortiert, und sie bietet nur eine Auswahl an. Am "
                  f"20.10.2026 standen alle angebotenen Petitionen schon im "
                  f"Bestand. Das Alter sagt hier also nichts über den Scraper "
                  f"und nichts über den Bestand, sondern etwas über die "
                  f"Redaktion der Quelle. Kein Handlungsbedarf. ⚠️ Ein echter "
                  f"Ausfall der Datumsermittlung fiele diesem Melder nicht "
                  f"auf — dafür sind die Deckungsprüfung, die "
                  f"Entdeckungs-Warnung und bilanz.offen zuständig.",
                  thema_en="Source publishes a curated selection",
                  text_en=f"The newest start date in the store is {alter} days "
                          f"old ({juengstes_start}). This source publishes a "
                          f"CURATED selection, though: its \"recent\" feed is "
                          f"not in chronological order and it only offers a "
                          f"subset. On 2026-10-20 every petition it offered "
                          f"was already in the store. So the age says nothing "
                          f"about the scraper and nothing about the store — it "
                          f"says something about the source's editorial "
                          f"choices. No action needed.")
        elif neu_dazu > 0 and alter > STARTDATUM_MAX_ALTER:
            merke("warnung", "Startdatum rückt nicht nach",
                  f"{neu_dazu} neue Sätze aufgenommen, das jüngste Startdatum "
                  f"im Bestand ist aber {alter} Tage alt ({juengstes_start}). "
                  f"Entweder wird das Feld nicht mehr gelesen – dann prüfe den "
                  f"Ausdruck, der start_date aus der Seite zieht – oder die "
                  f"Quelle liefert wirklich nichts Neues.",
                  thema_en="Start date is not catching up",
                  text_en=f"{neu_dazu} new records added, but the newest start "
                          f"date in the store is {alter} days old "
                          f"({juengstes_start}). Either the field is no longer "
                          f"being read – then check the expression that "
                          f"extracts start_date from the page – or the source "
                          f"really has nothing new.")
        elif (alter > STARTDATUM_ALT_TAGE
                and isinstance(verfuegbar, int) and verfuegbar > 0):
            merke("warnung", "Bestand altert",
                  f"Die Entdeckung fand {verfuegbar} Sätze, das jüngste "
                  f"Startdatum im Bestand ist aber {alter} Tage alt "
                  f"({juengstes_start}) – und es kam in diesem Lauf nichts "
                  f"Neues dazu. Die Plattform läuft also, ihr Bestand steht "
                  f"trotzdem still.",
                  thema_en="Store is ageing",
                  text_en=f"Discovery found {verfuegbar} records, but the "
                          f"newest start date in the store is {alter} days old "
                          f"({juengstes_start}) – and nothing new arrived in "
                          f"this run. The platform is running, yet its store "
                          f"stands still.")

    # (f) Quelltext im Petitionstext (30.8.2026). Anlass: die Avaaz-Petition
    #     „Welt an Trump" zeigte dem Leser ihr komplettes Seiten-CSS, weil
    #     sanitize_fragment() <style> AUSGEPACKT statt entfernt hat — der
    #     Inhalt eines <style> ist aber Quelltext, kein Text. Behoben über
    #     CODE_DESC_TAGS; diese Prüfung ist der Melder dazu.
    #
    #     ⚠️⚠️ Warum ein eigener Melder und nicht „der Fix genügt": Der Bruch
    #     war vier Jahre lang unsichtbar, weil er nur 0,13 % der Texte traf und
    #     KEINEN Fehler auslöste — der Abruf klappte, die Länge stimmte, die
    #     App zeigte brav an, was dastand. Gefunden hat ihn ein Nutzer, nicht
    #     der Lauf. Genau dafür ist ein Melder da.
    #
    #     Die Schwelle ist 0 und braucht keine Feinjustierung: nach dem Fix
    #     DARF kein Text mehr Quelltext enthalten. Am 30.8.2026 über alle
    #     19.919 ausgelieferten Volltexte gemessen — 14 der 17 Bestände lagen
    #     schon damals bei exakt 0, die Ausreißer waren avaaz 22, wemove 2,
    #     changeorg_en 1. Alle 25 Treffer wurden EINZELN angesehen: durchweg
    #     echtes CSS, jQuery-Aufrufe und ein Word-Einfügerest
    #     (`mso-style-name`), kein einziger Fehlalarm. Ein Muster, das nur
    #     gezählt und nicht angesehen wurde, ist nicht gemessen.
    #
    #     ⚠️ Der Melder schlägt bis zum nächsten Scrape dieser drei Plattformen
    #     weiter an — die alten Texte tragen den Quelltext ja noch. Das ist
    #     Absicht: der Befund ist wahr, solange er wahr ist.
    mit_code, beispiel = 0, None
    mit_ballast, ballast_beispiel = 0, None
    for rec in store.values():
        # (g) läuft im SELBEN Durchlauf — ein zweiter über 16.569 Sätze wäre
        #     reine Laufzeit für dieselbe Frage an eine andere Spalte.
        kurz = rec.get("summary") or ""
        if kurz and BALLAST_IN_KURZFASSUNG_RE.search(kurz):
            mit_ballast += 1
            if ballast_beispiel is None:
                ballast_beispiel = rec.get("url") or rec.get("slug") or "?"
        text = rec.get("description_full") or ""
        if not text:
            continue
        if CODE_IM_TEXT_RE.search(text):
            mit_code += 1
            if beispiel is None:
                beispiel = rec.get("url") or rec.get("slug") or "?"
    kennzahlen["mit_code_im_text"] = mit_code
    kennzahlen["mit_ballast_in_kurzfassung"] = mit_ballast
    if mit_code:
        merke("warnung", "Quelltext im Petitionstext",
              f"{mit_code} Beschreibung(en) enthalten CSS oder JavaScript als "
              f"sichtbaren Text, z. B. {beispiel}. Entweder packt "
              f"sanitize_fragment() ein Element aus, dessen INHALT Quelltext "
              f"ist – dann gehört sein Name in CODE_DESC_TAGS –, oder die "
              f"Quelle liefert eine neue Bauform. Sollwert ist 0.",
              thema_en="Source code inside petition text",
              text_en=f"{mit_code} description(s) contain CSS or JavaScript as "
                      f"visible text, e.g. {beispiel}. Either "
                      f"sanitize_fragment() unwraps an element whose CONTENT "
                      f"is code – then its name belongs in CODE_DESC_TAGS – or "
                      f"the source introduced a new shape. Target value is 0.")

    # (g) Ballast in der Kurzfassung (12.10.2026). Anlass: der Word-Ballast-Fix
    #     `8a2258f` machte `description_full` sauber — und ließ `summary`
    #     unberührt, weil entferne_bedingten_ballast() auf die serialisierte
    #     Zeichenkette wirkt und nicht auf den Baum, aus dem die Kurzfassung
    #     gebildet wurde. Der Melder (f) liest description_full; er wäre nach
    #     dem nächsten Scrape also VERSTUMMT, während die Liste in der App
    #     weiter den Müll zeigt.
    #
    #     ⚠️⚠️ Genau dafür ist dieser Melder da: er bewacht die Schicht, die der
    #     NUTZER liest. Der Anlassfall hat sich sieben Wochen gehalten, weil
    #     kein Wächter auf sie sah — (f) prüft eine andere Spalte, und ein
    #     grüner Lauf plus eine stille Kachel sahen gesund aus.
    #
    #     ⚠️ Die Schwelle ist 0 und braucht keine Feinjustierung: eine
    #     Kurzfassung ist Text für Menschen, Word-Ballast hat darin nie etwas zu
    #     suchen. Messung hinter der 0 steht bei BALLAST_IN_KURZFASSUNG_RE.
    #
    #     ⚠️⚠️ Der Melder nennt die Ursache, statt zwei Möglichkeiten
    #     aufzuzählen — die Lehre aus `ee23147`, wo ein Meldetext mit
    #     „entweder A oder B" selbst die fehlende Messung benannte. Hier gibt
    #     es nur EINE Bauart: die Kurzfassung wird nicht aus dem gereinigten
    #     description_full abgeleitet. Bekannte Kandidaten (12.10.2026 im Code
    #     gezählt, Bestand damals sauber): bundestag, innnit, eko, wemove
    #     bilden sie aus dem Baum; avaaz, openpetition, weact, foodwatch aus
    #     `og:description`, das den Sanitizer gar nicht sieht.
    if mit_ballast:
        merke("warnung", "Ballast in der Kurzfassung",
              f"{mit_ballast} Kurzfassung(en) enthalten Word-/IE-Ballast als "
              f"sichtbaren Text, z. B. {ballast_beispiel}. Die Kurzfassung "
              f"wird dort nicht aus dem gereinigten description_full "
              f"abgeleitet – siehe changeorg_scraper.py als Vorbild, wo genau "
              f"das behoben ist. ⚠️ Der Melder „Quelltext im Petitionstext“ "
              f"sieht diesen Fall NICHT, er prüft eine andere Spalte. "
              f"Sollwert ist 0.",
              thema_en="Boilerplate in the summary",
              text_en=f"{mit_ballast} summary/summaries contain Word/IE "
                      f"boilerplate as visible text, e.g. {ballast_beispiel}. "
                      f"The summary is not derived from the cleaned "
                      f"description_full there – see changeorg_scraper.py, "
                      f"where exactly that is fixed. Note: the check "
                      f"\"Source code inside petition text\" does NOT see "
                      f"this case, it inspects a different column. Target "
                      f"value is 0.")

    return neu, kennzahlen


def absturz_vermerken(data_file: Path, name: str, exc: BaseException) -> None:
    """Einen abgefangenen Scraper-Absturz SICHTBAR machen.

    ⚠️⚠️ Anlass (19.9.2026): monitor.py fängt eine abgestürzte Plattform ab,
    damit sie den Sammellauf nicht kippt — schrieb den Fehler aber nur ins
    Protokoll. Folge: der Lauf endet mit Exit 0, die Kachel bleibt grün, und
    in der CI ist das Protokoll ohne Token gar nicht lesbar. Change.org ist
    so über Wochen bei jedem Lauf an derselben Stelle abgestürzt
    (`ValueError('Invalid IPv6 URL')` in der Nachprüfung), hat jedes Mal rund
    470 geprüfte Kandidaten verloren und sah dabei durchgehend gesund aus.

    Der übliche Weg über befund() trägt hier NICHT: der schreibt die Meldung
    erst beim Abschluss-Save ins _meta — und genau der findet nach einem
    Absturz nie statt. Deshalb wird hier direkt in die Bestandsdatei
    geschrieben, mit derselben Atomik wie save_store.
    """
    text = (f"Der Scraper ist mitten im Lauf abgestürzt ({exc!r}). Was bis "
            f"dahin geholt wurde, steht im Bestand; alles danach fehlt — "
            f"darunter der Abschluss-Save, der die Register und die Bilanz "
            f"schreibt. Der Lauf sieht trotzdem grün aus, weil eine Plattform "
            f"den Sammellauf nicht kippen darf.")
    text_en = (f"The scraper crashed mid-run ({exc!r}). Whatever was fetched "
               f"up to that point is on record; everything after is missing, "
               f"including the final save that writes the registers and the "
               f"ledger.")
    eintrag = {"stufe": "warnung", "thema": "Scraper abgestürzt",
               "text": text, "thema_en": "scraper crashed", "text_en": text_en,
               "zeit": now_iso()}
    if in_github_actions():
        einzeilig = " ".join(f"{name}: {text}".split())[:400]
        print(f"::error title=Scraper abgestürzt::{einzeilig}")
    try:
        d = json.loads(data_file.read_text(encoding="utf-8"))
        meta = d.setdefault("_meta", {})
    except (ValueError, OSError, AttributeError):
        return                      # kein (lesbarer) Bestand
    meta["befunde"] = [b for b in (meta.get("befunde") or [])
                       if b.get("thema") != "Scraper abgestürzt"] + [eintrag]
    meta["health_warning"] = f"{eintrag['thema']}: {text}"
    tmp = data_file.with_suffix(".tmp.json")
    tmp.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    tmp.replace(data_file)


def _melde_an_ci(name: str, befunde: list[dict]) -> None:
    """Befunde dorthin schreiben, wo man sie OHNE ABSICHT sieht: als Annotation
    am Lauf und als Tabelle in seiner Zusammenfassung. Außerhalb von GitHub
    Actions passiert nichts — dort steht schon alles im Protokoll.
    Der senkrechte Strich muss maskiert werden, sonst zerreißt er die
    Markdown-Tabelle (in monitor.run_checks am 4.8.2026 genau so passiert)."""
    warnungen = [b for b in befunde if b.get("stufe") == "warnung"]
    if not warnungen or not in_github_actions():
        return
    for b in warnungen:
        einzeilig = " ".join(f"{b['thema']}: {b['text']}".split())[:400]
        print(f"::warning title=Scraper {name}::{einzeilig}")
    pfad = os.environ.get("GITHUB_STEP_SUMMARY")
    if not pfad:
        return
    try:
        with open(pfad, "a", encoding="utf-8") as fh:
            fh.write(f"### {name}: {len(warnungen)} Auffälligkeit(en)\n\n")
            fh.write("| Thema | Befund |\n|---|---|\n")
            for b in warnungen:
                zelle = " ".join(b["text"].split())[:200].replace("|", "\\|")
                thema = b["thema"].replace("|", "\\|")
                fh.write(f"| {thema} | {zelle} |\n")
            fh.write("\n")
    except OSError as exc:
        log(f"WARNUNG: Zusammenfassung nicht schreibbar ({exc}).")

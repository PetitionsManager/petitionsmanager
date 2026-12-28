#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# =============================================================================
#  avaaz_scraper.py  —  Plattform-Modul für Avaaz (deutsch):
#                       Bürgerpetitionen + Avaaz-eigene Kampagnen
# =============================================================================
#
#  Scrapt die deutschsprachigen Community-Petitionen ("Bürgerpetitionen") UND
#  die von Avaaz selbst betriebenen Kampagnen. Beide landen im selben Store,
#  getrennt gekennzeichnet über das Feld "kind" ("petition" | "campaign") und
#  sichtbar über das Kategorie-Feld ("Bürgerpetition" bzw. "Avaaz-Kampagne
#  (Unterschriften|Spenden)") – damit funktioniert der Kategorie-Filter der
#  Listenansicht direkt als Umschalter. Nutzt petitions_core.py; Einstiegs-
#  punkt ist monitor.py.
#
#  QUELLEN (alle laut robots.txt von avaaz.org/secure.avaaz.org erlaubt –
#  gesperrt sind /api/, /campaigns/ (PLURAL) und der Legacy-Pfad
#  /community-petitions/ mit BINDESTRICH; erlaubt sind /community_petitions/
#  mit UNTERSTRICH sowie /campaign/ im SINGULAR bis auf zwei
#  Spenden-Testseiten unter /campaign/en/):
#    - https://avaaz.org/de/                       Startseite (featured;
#                                                  verlinkt Petitionen UND Kampagnen)
#    - https://secure.avaaz.org/community_petitions/de/        Übersicht
#    - …/community_petitions/de/popular_petitions.json         Beliebt (5)
#    - …/community_petitions/de/recent_petitions.json          Neu (5)
#    - …/community_petitions/de/<slug>/                        Petitions-Detail
#    - …/campaign/de/<slug>/                                   Kampagnen-Detail
#    - …/stats/petition/<id>_stats.json                        Unterschriften (Petition)
#    - …/stats/campaign/<id>_stats.json                        Stand+Ziel (Kampagne)
#
#  BESONDERHEITEN:
#  - Es gibt KEINE öffentliche "alle Petitionen"-Liste: Avaaz zeigt nur
#    kuratierte/beliebte/neue Petitionen (5–10 Stück). Jeder Lauf sammelt die
#    gerade sichtbaren; der Bestand wächst über die Zeit per Upsert.
#  - Der Unterschriftenstand steht NICHT im HTML (dort Platzhalter "1"),
#    sondern kommt live aus den Stats-Endpoints. Bei Petitionen liefert der
#    Endpoint kein Ziel → nächster Meilenstein über dem Stand (TARGETS unten
#    = 1:1 aus deren counter.js). Bei Kampagnen liefert er das Ziel direkt.
#  - Kampagnen sind entweder Unterschriften- oder Spenden-Kampagnen; der
#    Typ steht im MCounter-Text der Detailseite ("haben unterzeichnet" /
#    "haben gespendet"). Bei Spenden-Kampagnen zählt die "Unterschriften"-
#    Spalte also Spender*innen (per Kategorie kenntlich gemacht).
#  - Startdatum/Aktualisierung stehen als ms-Timestamps im Inline-JS
#    (createdAtTimestamp / updatedAtTimestamp).
#  - Die Petitions-Detailseite listet Starter*in + Adressat in einem Satz:
#    "<Name> hat diese Petition erstellt, an folgende Zielperson/Zielgruppe: <Adressat>"
#  - check-known unterscheidet Bestandsdatensätze über rec["kind"]
#    (fehlend = Petition, Altbestand) und baut daraus die richtige URL.
# =============================================================================

from __future__ import annotations

import datetime as _dt
import json
import re
from pathlib import Path
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

import i18n_helfer as i18n
import petitions_core as core
from petitions_core import Platform, log, now_iso, prog, sanitize_fragment

# ----------------------------------------------------------------------------
# Konfiguration
# ----------------------------------------------------------------------------
BASE_URL     = "https://secure.avaaz.org"
HOME_URL     = "https://avaaz.org/de/"
LIST_URL     = f"{BASE_URL}/community_petitions/de/"
DATA_FILE    = Path("avaaz_petitions.json")
HTML_FILE    = Path("avaaz_petitions.html")

PETITION_HREF_RE = re.compile(r"/community_petitions/de/([a-z0-9_]+)", re.I)
CAMPAIGN_HREF_RE = re.compile(r"/campaign/de/([a-z0-9_]+)", re.I)

# ⚠️ Avaaz beantwortet einen ungültigen Slug NICHT immer mit 404. Am 8.8.2026
# an drei Proben gemessen:
#   Bundesregierung_Schluss_mit_dem   → HTTP 404, 23.569 Zeichen (echte Fehlerseite)
#   Beendigung_der_Diskriminierung_…  → HTTP 200, 503 Zeichen
#   frei erfundener Slug              → HTTP 404, 23.569 Zeichen
# Die 503 Bytes sind eine Weiterleitungshülle: „This page is not valid", ein
# <meta http-equiv="Refresh"> und ein window.location auf die Übersichtsseite.
# Sie hat keinen Titel und kein <link rel=canonical> — WOHL ABER
# <meta property="og:url" content=".../community_petitions/de/">.
#
# Genau daran ist der Bestand erkrankt: parse_detail nimmt canonical, sonst
# og:url — und bekam so die ÜBERSICHTSSEITE als Petitionsadresse. Alle so
# entstandenen Sätze teilten sich eine Adresse (Dashboard-Warnung „Mehrere
# Sätze auf derselben Adresse") und blieben titellos (die 28 „ohne Titel").
# Beide offenen Avaaz-Punkte hatten damit dieselbe eine Ursache.
#
# Die frühere Notiz „Avaaz antwortet dort sauber mit 404" war nicht falsch,
# sondern hat die andere Hälfte getroffen: es gibt BEIDE Verhaltensweisen.
UNGUELTIG_TEXT_RE = re.compile(r"This page is not valid", re.I)
META_REFRESH_RE = re.compile(
    r'http-equiv=["\']?refresh["\']?[^>]*?url=\s*["\']?([^"\'>\s]+)', re.I)
# Eine Detailadresse hat unterhalb von /community_petitions/de/ bzw.
# /campaign/de/ noch ein Wegstück. Alles andere ist eine Übersichtsseite.
# Geprüft wird mit core.eigene_adresse — dort steht, warum.
DETAILADRESSE_RE = re.compile(
    r"^https://secure\.avaaz\.org/(?:community_petitions|campaign)/de/[^/?#]+", re.I)

# ---- Der englische Eintrag (12.8.2026) --------------------------------------
# Bei Avaaz ist die Sprache ein eigenes PFADSEGMENT und der Slug in allen
# Sprachen derselbe — deshalb genügt es, die Adressen und Muster je Sprache zu
# bauen. Genau das macht die Kennung _kampagne() symmetrisch.
# ⚠️ robots.txt erlaubt /community_petitions/ (UNTERSTRICH) und /campaign/
# (SINGULAR); gesperrt sind /api/, /campaigns/ (Plural) und der Legacy-Pfad
# mit Bindestrich. Zwei Spenden-Testseiten unter /campaign/en/ sind dort
# ausdrücklich gesperrt — der Fetcher beachtet die robots.txt ohnehin, es
# braucht dafür also keine eigene Ausnahmeliste.
EN_HOME_URL = "https://avaaz.org/en/"
EN_LIST_URL = f"{BASE_URL}/community_petitions/en/"
EN_DATA_FILE = Path("avaaz_en_petitions.json")
EN_HTML_FILE = Path("avaaz_en_petitions.html")
EN_PETITION_HREF_RE = re.compile(r"/community_petitions/en/([a-z0-9_]+)", re.I)
EN_CAMPAIGN_HREF_RE = re.compile(r"/campaign/en/([a-z0-9_]+)", re.I)
EN_DETAILADRESSE_RE = re.compile(
    r"^https://secure\.avaaz\.org/(?:community_petitions|campaign)/en/[^/?#]+", re.I)


# ----------------------------------------------------------------------------
# Sprachen (4.9.2026)
# ----------------------------------------------------------------------------
# ⚠️⚠️ ZWEI Kürzelsätze, und sie stimmen NICHT überein. Der Sprachumschalter
# der Hauptseite nennt ISO-Kürzel (avaaz.org/pt/, /ja/ …), der Petitionsbereich
# benutzt eigene:
#       ISO   pt    ko    ja    zh
#       Avaaz po    kr    jp    ct
# Am 4.9.2026 gemessen: /community_petitions/pt/ und /ja/ liefern **404**,
# genau wie das erfundene /xx/ (Negativkontrolle); /po/ und /jp/ dagegen 200
# mit je 9 Petitionen und den richtigen Titeln („Petições da Comunidade da
# Avaaz", „Avaazコミュニティー嘆願書"). Positivkontrolle /de/ und /en/: 200.
#
# Hätte man die ISO-Kürzel der Hauptseite genommen, wären vier Plattform-
# Einträge STILL leer geblieben — die Entdeckung hätte 0 gefunden und nur die
# Schwellenmeldung wäre aufgefallen, ohne den Grund zu nennen.
#
# Nach INNEN gilt durchgehend ISO (rec["lang"], Platform.language, die App);
# das Avaaz-Kürzel erscheint ausschließlich in der Adresse.
AVAAZ_PFADKUERZEL = {"pt": "po", "ko": "kr", "ja": "jp", "zh": "ct"}

# Die Sprachen, die der PETITIONSBEREICH führt — aus der Seite selbst
# ausgelesen, nicht aus dem Umschalter der Hauptseite.
# ⚠️ Arabisch (ar) und Hebräisch (he) sind bewusst NICHT dabei: sie laufen von
# rechts nach links, und die App hat keine RTL-Unterstützung (0 mal
# `direction: rtl`, 23 physische margin-left/right, 0 logische margin-inline).
# Ihre Texte wären spiegelverkehrt. Nutzerentscheidung 4.9.2026.
AVAAZ_SPRACHEN = ("el", "es", "fr", "id", "it", "ko", "ms", "nl", "pl",
                  "pt", "ro", "ru", "sw", "tr", "uk", "zh", "ja")

# Zweige, die bei einzelnen Sprachen an der QUELLE leer sind — gemessen,
# nicht geraten. 5.9.2026: avaaz.org/ms/ leitet auf die englische Startseite
# um, die ms-Übersicht („Petisyen Komuniti Avaaz") verlinkt ausschließlich
# Navigation (about, my_account, …) und recent_petitions.json liefert
# {"petitions": []}. Die Startseiten von id und sw verlinken keine
# /campaign/-Slugs. entdeckung(aufgegeben=True) meldet die RÜCKKEHR eines
# solchen Zweigs als Hinweis — liefert Avaaz dort wieder etwas, gehört die
# Sprache hier gestrichen.
# 6.10.2026 nachgemessen (alle neun Warn-Kacheln + Kontrollen de/es): el, ko,
# nl, ro, ru, tr, uk, zh und ja verlinken auf ihren Startseiten KEINE
# /campaign/<sprache>/-Slugs mehr; im September hatten dieselben Zweige noch
# 4–7 eigene Kampagnen entdeckt (stehen im Bestand). Kein Seitenumbau: de
# (4 eigene) und es (1 eigene) finden mit denselben Mustern weiter Kampagnen
# — Avaaz kuratiert die eigensprachigen Kampagnen-Teaser dort schlicht nicht
# mehr.
# ⚠️ 19.10.2026 BERICHTIGT: der Satz „nur noch je zwei englische
# (/campaign/en/)" stand hier falsch. Die zwei en-Pfade sind /campaign/en/
# hiring und /imprint — FUSSZEILEN-Links, die auch die gesunde de-Startseite
# trägt (auf allen fünf gemessenen Seiten identisch). Avaaz verlinkt dort
# also nicht englische Kampagnen statt eigener, sondern GAR KEINE.
# ⚠️⚠️ 19.10.2026 kamen es, it, pl und pt dazu — darunter mit `es` die
# Gegenprobe vom 6.10., die damals „kein Seitenumbau" belegte. Alle vier
# tragen auf der Startseite genau /campaign/<pfad>/disinfo_hub und /donate,
# beide stehen in NON_CAMPAIGN_SLUGS → 0 echte Kampagnen. Positivkontrolle
# de am selben Tag: 3 echte (human_ai_de_rst, stop_the_whale_butcher_loc,
# uganda_wendy_s_petition_loc) neben denselben zwei Nicht-Kampagnen, das
# Muster greift also. Die Seiten sind intakt (lokaler <title>, 4–20 eigene
# Petitions-Links) — leer ist allein der Kampagnen-Zweig. Damit tragen von
# den 17 Sprachen hier nur noch de (3) und fr (2) eigene Kampagnen; kippen
# auch die, ist die Erwartung „mindestens 1" generell zu prüfen und nicht je
# Sprache. ⚠️ Bei fr ist eine der beiden `bequest_gifts_in_wills` — eine
# Spenden-/Vermächtnisseite wie `donate`, die aber NICHT in
# NON_CAMPAIGN_SLUGS steht und daher als Kampagne zählt. Nicht angefasst
# (eigene Entscheidung), aber fr steht damit auf nur EINER echten Kampagne.
# Die sw-Startseite leitet inzwischen wie ms auf secure.avaaz.org um; die
# sw-ÜBERSICHT trägt aber weiter 5 Petitionen (beide Feeds leer) → sw gehört
# NICHT in KEINE_PETITIONEN, nur sein Check braucht den Übersichts-Rückgriff
# (check_sprache unten).
KEINE_PETITIONEN = {"ms"}
KEINE_KAMPAGNEN = {"ms", "id", "sw",
                   # Startseite verlinkt keine eigenen Kampagnen mehr,
                   # gemessen 6.10.2026:
                   "el", "ko", "nl", "ro", "ru", "tr", "uk", "zh", "ja",
                   # dieselbe Lage, gemessen 19.10.2026:
                   "es", "it", "pl", "pt"}


def _pfad(sprache: str) -> str:
    """ISO-Kürzel → das Wegstück, das Avaaz in der Adresse benutzt."""
    return AVAAZ_PFADKUERZEL.get(sprache, sprache)


def _sprachteile(sprache: str):
    """(home, list, petition_re, campaign_re, detail_re) für eine Sprache."""
    if sprache == "de":
        return (HOME_URL, LIST_URL, PETITION_HREF_RE,
                CAMPAIGN_HREF_RE, DETAILADRESSE_RE)
    if sprache == "en":
        return (EN_HOME_URL, EN_LIST_URL, EN_PETITION_HREF_RE,
                EN_CAMPAIGN_HREF_RE, EN_DETAILADRESSE_RE)
    p = _pfad(sprache)
    return (f"https://avaaz.org/{p}/",
            f"{BASE_URL}/community_petitions/{p}/",
            re.compile(rf"/community_petitions/{p}/([a-z0-9_]+)", re.I),
            re.compile(rf"/campaign/{p}/([a-z0-9_]+)", re.I),
            re.compile(rf"^https://secure\.avaaz\.org/"
                       rf"(?:community_petitions|campaign)/{p}/[^/?#]+", re.I))


# Seiten unterhalb von /community_petitions/de/, die keine Petitionen sind.
# (popular_/recent_petitions tauchen nur bei der Archiv-Suche auf – dort steht
# der Dateiname ohne Endung als vermeintlicher Slug im Pfad.)
NON_PETITION_SLUGS = {"about", "how_to_create_petition", "my_account",
                      "start_a_petition", "popular_petitions",
                      "recent_petitions", "search", "sitemap"}
# Seiten unter /campaign/de/, die keine Kampagnen sind.
#
# ⚠️⚠️ 13.10.2026 dazu: `disinfo_hub`. Es ist eine THEMEN-HUB-Seite, keine
# Kampagne — sie antwortet mit HTTP 200 und ~90 KB Markup (Titel de
# „Avaaz - Online Desinformation richtigstellen", it „Avaaz - Rettificare la
# disinformazione online"), trägt aber WEDER `createdAtTimestamp` NOCH
# `campaign_id`. Ohne campaign_id gibt es keinen Zähler und damit keinen
# speicherbaren Satz: der Slug wurde in JEDEM Lauf der Zweige de und it
# entdeckt, abgerufen und verworfen, ohne je im Bestand zu landen.
# 📏 Vor dem Eintrag gegen den Bestand gemessen (Pflicht: diese Menge verwirft
# STILL): über ALLE 19 avaaz-Zweige und 353 ausgelieferte Sätze trägt **kein
# einziger** einen Slug mit „disinfo" — die Sperre nimmt uns also nichts weg.
# Positivkontrolle derselben Suche: `land_rights_evergreen_2026` findet sie 16×.
# 💡 Der Slug war zugleich der letzte offene Punkt bei der Frage, ob die
# Warnung „Bestand altert" für avaaz (de) und avaaz_it einen Scraper-Defekt
# verdeckt. Er tat es nicht: ohne Datum an der Quelle kann er kein jüngeres
# Startdatum liefern.
NON_CAMPAIGN_SLUGS = {"donate", "disinfo_hub"}

KIND_LABELS = {"petition": "Bürgerpetition",
               "campaign_sign": "Avaaz-Kampagne (Unterschriften)",
               "campaign_donate": "Avaaz-Kampagne (Spenden)"}

# Unterschriften-Ziel: nächster Meilenstein über dem Stand – exakt die
# TARGETS-Staffel aus Avaaz' eigenem counter.js.
TARGETS = [50, 100, 200, 300, 500, 750, 1000, 2000, 3000, 5000,
           7500, 10000, 20000, 30000, 50000, 75000, 100000,
           200000, 300000, 500000, 1000000]
TARGET_INCREMENT = 100000      # oberhalb von 1 Mio: nächstes 100k-Vielfaches

# Cloudflare vor avaaz.org blockt Nicht-Browser-User-Agents (403, sogar für
# robots.txt). Daher ein regulärer Browser-UA; die robots.txt-Regeln gelten
# per "User-agent: *" identisch und werden weiterhin beachtet.
FETCH_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (X11; Linux x86_64; rv:128.0) "
                   "Gecko/20100101 Firefox/128.0"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}
# ⚠️ Muss NACH FETCH_HEADERS stehen. Weiter oben führte dieselbe Zeile beim
# Import zu einem NameError — und py_compile findet das nicht, weil es erst
# zur Laufzeit auffällt.
FETCH_HEADERS_EN = dict(FETCH_HEADERS,
                        **{"Accept-Language": "en-US,en;q=0.9"})

CREATED_RE = re.compile(r"createdAtTimestamp\s*=\s*(\d+)")
UPDATED_RE = re.compile(r"updatedAtTimestamp\s*=\s*(\d+)")
PETITION_ID_RE = re.compile(r"petitionId\s*=\s*(\d+)")
CAMPAIGN_ID_RE = re.compile(r"campaign_id:\s*(\d+)")
# MCounter-Text verrät den Kampagnen-Typ ("haben unterzeichnet"/"haben gespendet").
MCOUNTER_TEXT_RE = re.compile(r'MCounter\(\{[^}]*text:\s*"([^"]*)"', re.S)
STARTER_RE = re.compile(
    r"^(.*?)\s+hat diese Petition erstellt, an folgende "
    r"Zielperson/Zielgruppe:\s*(.*)$", re.S)


def _goal_for(count: int) -> int:
    for t in TARGETS:
        if count < t:
            return t
    # jenseits der Staffel: nächstes Vielfaches von TARGET_INCREMENT
    return ((count // TARGET_INCREMENT) + 1) * TARGET_INCREMENT


def _ms_to_iso(ms: str | int) -> str | None:
    try:
        # Deutsche Zeit statt der des Rechners (CI: UTC, lokal: Costa Rica).
        return (_dt.datetime.fromtimestamp(int(ms) / 1000,
                                           ZoneInfo("Europe/Berlin"))
                .replace(microsecond=0).isoformat())
    except (ValueError, OSError, OverflowError):
        return None


# ----------------------------------------------------------------------------
# Entdeckung der Petitionen
# ----------------------------------------------------------------------------
def discover_slugs(fetcher: core.Fetcher,
                   sprache: str = "de") -> tuple[dict[str, dict], set[str]]:
    """(petitionen, kampagnen) aus Startseite, Übersicht und den
    popular/recent-JSON-Endpoints. petitionen = {slug: hint};
    kampagnen = {slug, …} (Avaaz-eigene Kampagnen, nur auf der Startseite
    verlinkt). Avaaz zeigt öffentlich nur kuratierte Inhalte – der Bestand
    wächst über die Zeit per Upsert."""
    found: dict[str, dict] = {}
    campaigns: set[str] = set()
    home, liste, PET_RE, CAMP_RE, _ = _sprachteile(sprache)
    sources = [
        ("Startseite", home, "html"),
        ("Übersicht", liste, "html"),
        ("Beliebt-Feed", f"{liste}popular_petitions.json", "json"),
        ("Neu-Feed", f"{liste}recent_petitions.json", "json"),
    ]
    prog(phase="discover", current=0, total=len(sources),
         message="Sammle Petitionen …")

    # ⚠️⚠️ Zwei Zähler, weil es zwei Melder sind: die Petitionen kommen aus
    # ALLEN vier Quellen, die Kampagnen nur aus den HTML-Seiten (CAMP_RE läuft
    # ausschließlich im html-Zweig unten — die JSON-Feeds führen sie nicht).
    # Nutzseite = HTTP 200, nicht `resp.ok`: `ok` ist jedes status < 400 und
    # schließt die 202 der Bot-Challenges ein, also genau den Fall, den
    # core.entdeckung unterscheiden soll.
    nutzseiten = 0
    html_abrufe = 0
    html_ok = 0

    for i, (label, url, kind) in enumerate(sources, 1):
        resp = fetcher.get(url)
        brauchbar = 1 if resp is not None and resp.status_code == 200 else 0
        nutzseiten += brauchbar
        if kind != "json":
            html_abrufe += 1
            html_ok += brauchbar
        added = 0
        if resp is not None and resp.ok:
            if kind == "json":
                try:
                    data = json.loads(resp.text)
                except ValueError:
                    data = {}
                for pet in data.get("petitions", []):
                    m = PET_RE.search(pet.get("petition_url", ""))
                    if not m:
                        continue
                    slug = m.group(1)
                    if slug in NON_PETITION_SLUGS:
                        continue
                    hint = found.setdefault(slug, {})
                    if pet.get("number_of_signatures") is not None:
                        hint["signatures"] = pet["number_of_signatures"]
                    if pet.get("id") is not None:
                        hint["petition_id"] = pet["id"]
                    added += 1
            else:
                for m in PET_RE.finditer(resp.text):
                    slug = m.group(1)
                    if slug in NON_PETITION_SLUGS or slug in found:
                        continue
                    found[slug] = {}
                    added += 1
                for m in CAMP_RE.finditer(resp.text):
                    slug = m.group(1)
                    if slug not in NON_CAMPAIGN_SLUGS:
                        campaigns.add(slug)
        log(f"{label}: +{added} (gesamt {len(found)} Petitionen, "
            f"{len(campaigns)} Kampagnen).")
        prog(current=i, total=len(sources),
             message=f"{label} geprüft · {len(found)} Petitionen, "
                     f"{len(campaigns)} Kampagnen bisher")

    # Beide Zweige bleiben bewusst auf der Standardschwelle 1, also „meldet nur
    # den Totalausfall". Gemessen am 8.8.2026: 7 Petitionen, 7 Kampagnen –
    # Avaaz zeigt öffentlich nur kuratierte Inhalte, der Bestand wächst per
    # Upsert. Bei einstelligen Zahlen ist jede höhere Schwelle geraten: aus 7
    # können morgen legitim 3 werden, und eine Warnung, die bei normaler
    # Kuratierung anschlägt, entwertet die echten Warnungen daneben. Was hier
    # zählt, ist der Sprung auf null.
    core.entdeckung("Petitions-Quellen", len(found),
                    aufgegeben=sprache in KEINE_PETITIONEN,
                    name_en="petition sources",
                    abrufe=len(sources), abrufe_ok=nutzseiten)
    # Die Kampagnen hängen an EINER Quelle (nur die Startseite verlinkt sie) –
    # der Zweig kann still verschwinden, ohne dass die Petitionen es zeigen.
    # ⚠️ Deshalb hier NICHT len(sources): für diesen Melder sind nur die
    # HTML-Abrufe die Entdeckung. Fielen die beiden aus, während die JSON-Feeds
    # weiter antworten, stünde sonst eine Quote da, die diesen Zweig als
    # „teilweise durchgekommen" ausweist, obwohl er gar nichts gesehen hat.
    core.entdeckung("Avaaz-eigene Kampagnen", len(campaigns),
                    aufgegeben=sprache in KEINE_KAMPAGNEN,
                    name_en="Avaaz’s own campaigns",
                    abrufe=html_abrufe, abrufe_ok=html_ok)
    return found, campaigns


# ----------------------------------------------------------------------------
# Archiv-Discovery: was Avaaz heute nicht mehr verlinkt
# ----------------------------------------------------------------------------
#  Avaaz zeigt öffentlich nur 5–10 kuratierte Petitionen. Alles andere ist zwar
#  weiterhin online, aber von keiner Seite mehr aus erreichbar – über die
#  normale Entdeckung also unauffindbar. Das Internet Archive hat die
#  Übersichtsseiten über Jahre mitgeschnitten und kennt dadurch rund 1.700
#  Slugs, von denen die meisten noch abrufbar sind.
#
#  Ablauf: `--archive` füllt die Warteschlange (steht im _meta der Datendatei),
#  jeder Lauf arbeitet danach ARCHIVE_BATCH Einträge ab. Kandidaten mit 404/410
#  wandern in die Dead-Liste und werden nie wieder eingereiht; sie kommen auch
#  NICHT als Offline-Datensatz in den Bestand – eine Petition, die wir nie
#  gesehen haben, „verschwindet" nicht, sie hat nur nie existiert.
# ----------------------------------------------------------------------------
def _q(kind: str, slug: str) -> str:
    """Warteschlangen-Eintrag: 'petition:slug' bzw. 'campaign:slug'."""
    return f"{kind}:{slug}"


def _unq(entry: str) -> tuple[str, str]:
    kind, _, slug = str(entry).partition(":")
    return slug, (kind or "petition")


# Pfade, die im Archiv als vermeintliche Slugs auftauchen, aber Technik sind.
ARCHIVE_JUNK = {"admin", "api", "contact", "create", "css", "event", "front",
                "gtm", "images", "index", "js", "privacy", "static", "v3"}


def _drop_truncations(slugs: list[str]) -> list[str]:
    """Abgeschnittene URL-Varianten aussortieren.

    Das Archiv hat viele Links aus HTML-Seiten mitgeschnitten, in denen die URL
    umbrochen oder gekürzt war. Dadurch stehen Ketten wie
    ``AKW_Cattenom_abschalten_Kein_`` / ``…_Fukushima_2_im`` / ``…_im_Herzen_Europas``
    nebeneinander – nur die längste ist echt, der Rest liefert 404.

    Regel: Ist ein Slug echtes Präfix eines anderen, fliegt der kürzere raus.
    In sortierter Reihenfolge genügt der Blick auf den direkten Nachfolger:
    liegt zwischen ``s`` und einer Verlängerung von ``s`` ein weiterer Eintrag,
    beginnt auch der zwangsläufig mit ``s``.

    Der seltene Fehlerfall – zwei echte Petitionen, deren Titel exakt
    ineinander stecken – kostet höchstens einen Eintrag, und der kommt über die
    normale Entdeckung wieder rein, sobald Avaaz ihn verlinkt."""
    slugs = sorted(slugs)
    return [s for i, s in enumerate(slugs)
            if not (i + 1 < len(slugs) and slugs[i + 1].startswith(s))]


def archive_candidates(fetcher: core.Fetcher) -> list[str]:
    """Warteschlangen-Einträge aus dem Internet Archive (Petitionen + Kampagnen)."""
    out: list[str] = []
    for prefix, pattern, kind, skip, label in (
        (f"{BASE_URL}/community_petitions/de/", PETITION_HREF_RE, "petition",
         NON_PETITION_SLUGS, "Petitions-Slugs"),
        (f"{BASE_URL}/campaign/de/", CAMPAIGN_HREF_RE, "campaign",
         NON_CAMPAIGN_SLUGS, "Kampagnen-Slugs"),
    ):
        roh = core.wayback_slugs(fetcher, prefix, pattern, label=label)
        sauber = [s for s in _drop_truncations(roh)
                  if s not in skip and s.lower() not in ARCHIVE_JUNK]
        log(f"  {label}: {len(roh)} → {len(sauber)} nach Abzug von "
            f"Kappungen und Technikpfaden.")
        out.extend(_q(kind, s) for s in sauber)
    return out


# ----------------------------------------------------------------------------
# Detailseite parsen
# ----------------------------------------------------------------------------
def _meta(soup: BeautifulSoup, prop: str) -> str | None:
    tag = (soup.find("meta", property=prop)
           or soup.find("meta", attrs={"name": prop}))
    if tag and tag.get("content"):
        return tag["content"].strip()
    return None


def _doc_title(soup: BeautifulSoup) -> str | None:
    """<title> der Seite, ohne die Marken-Zutat.

    Avaaz schreibt dort "Avaaz - <Überschrift>" (gelegentlich mit
    Gedankenstrich oder umgekehrter Reihenfolge). Ohne das Abschneiden stünde
    in der App bei jedem so gewonnenen Titel ein führendes "Avaaz - ".
    Bleibt nach dem Abschneiden nichts oder nur noch der Markenname übrig,
    lieber None zurückgeben als eine leere Überschrift zu schreiben.
    """
    if not soup.title or not soup.title.string:
        return None
    t = re.sub(r"\s+", " ", soup.title.string).strip()
    t = re.sub(r"^\s*Avaaz\s*[-–—|:]\s*", "", t, flags=re.I)
    t = re.sub(r"\s*[-–—|]\s*Avaaz\s*$", "", t, flags=re.I)
    t = t.strip()
    return t or None


# Meta-Namen, die wir GESEHEN und ENTSCHIEDEN haben. Was hier fehlt, meldet
# core.felder_melden() als „Neues Feld auf der Quellseite".
#
# ⚠️ Am 30.8.2026 über 14 echte Detailseiten abgelesen, nicht über eine.
# Genutzt wird davon nur ein Teil (og:description, og:image, og:title …); der
# Rest steht als bewusst VERWORFEN dabei — Seitentechnik, keine Inhalte. Ein
# Eintrag hier heißt „gesehen und entschieden", nicht „genutzt".
BEKANNTE_FELDER = {
    "description",
    "fb:app_id",
    "og:description",
    "og:image",
    "og:site_name",
    "og:title",
    "og:ttl",
    "og:type",
    "og:url",
    "robots",
    "twitter:card",
    "twitter:creator",
    "twitter:site",
    "viewport",
}


def parse_detail(html: str, url: str,
                 muster: re.Pattern = None) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    # Feldraum dieser Quelle sind die Meta-Tags (siehe BEKANNTE_FELDER).
    core.felder_aus_meta(soup)
    rec: dict = {}

    h1 = soup.select_one("h1.petition-page-title")
    title = ((h1.get_text(strip=True) if h1 else None)
             or _meta(soup, "og:title"))
    if title:
        # Zeilenumbrüche und Rest-Entities (&excl; u. ä.) normalisieren.
        import html as _html
        title = re.sub(r"\s+", " ", _html.unescape(title)).strip()
    rec["title"] = title
    rec["summary"] = _meta(soup, "og:description")
    rec["image_url"] = _meta(soup, "og:image")
    canon = soup.find("link", rel="canonical")
    rec["url"] = core.eigene_adresse(
        (canon.get("href") if canon else None) or _meta(soup, "og:url"), url,
        muster if muster is not None else DETAILADRESSE_RE)

    # Interne Petitions-ID (für stats.json) aus dem Inline-JS.
    m_id = PETITION_ID_RE.search(html)
    rec["petition_id"] = int(m_id.group(1)) if m_id else None

    # Starter*in + Adressat aus dem Ersteller-Satz.
    upd = soup.select_one(".user-petition-data")
    if upd:
        m = STARTER_RE.match(upd.get_text(" ", strip=True))
        if m:
            rec["started_by"] = m.group(1).strip()[:200] or None
            rec["recipient"] = m.group(2).strip() or None

    # Beschreibung: kompletter Text mit erhaltener Gliederung.
    desc = soup.select_one(".petition-page-description")
    if desc:
        rec["description_full"] = sanitize_fragment(desc, BASE_URL) or None

    # Start-/Aktualisierungsdatum aus den ms-Timestamps im Inline-JS.
    m_created = CREATED_RE.search(html)
    if m_created:
        rec["start_date"] = _ms_to_iso(m_created.group(1))
    m_updated = UPDATED_RE.search(html)
    if m_updated:
        iso = _ms_to_iso(m_updated.group(1))
        if iso and iso != rec.get("start_date"):
            rec["updates"] = [{"timestamp": iso,
                               "text": "Petitionstext aktualisiert"}]

    # Avaaz hat keine Themen-Kategorien; das Kategorie-Feld kennzeichnet
    # stattdessen die Art des Eintrags (Bürgerpetition vs. Avaaz-Kampagne).
    rec["kind"] = "petition"
    rec["category"] = KIND_LABELS["petition"]
    rec["category_url"] = None
    return rec


def fetch_signatures(fetcher: core.Fetcher, petition_id: int) -> int | None:
    """Live-Unterschriftenstand aus dem Stats-Endpoint (im HTML steht nur
    ein Platzhalter)."""
    resp = fetcher.get(f"{BASE_URL}/stats/petition/{petition_id}_stats.json")
    if resp is None or not resp.ok:
        return None
    try:
        data = json.loads(resp.text)
    except ValueError:
        return None
    val = data.get("signatures", data.get("count"))
    return core.zahl(val)


def ungueltige_seite(html: str, url: str) -> bool:
    """Ist das Avaaz' „This page is not valid"-Hülle statt einer Petition?

    Zwei unabhängige Merkmale, es genügt eines:
    (a) der englische Satz im Rumpf — kurz und eindeutig, aber übersetzbar;
    (b) eine Meta-Weiterleitung WEG von der angeforderten Adresse. Eine echte
        Petitionsseite leitet nirgendwohin; das Merkmal überlebt daher auch
        eine Übersetzung oder eine Textänderung.

    Absichtlich NICHT über die Länge (503 Zeichen) — eine Zahl, die die Quelle
    jederzeit ändert, wäre ein Erkenner mit Verfallsdatum."""
    if UNGUELTIG_TEXT_RE.search(html):
        return True
    m = META_REFRESH_RE.search(html)
    return bool(m and m.group(1).rstrip("/") != url.rstrip("/"))


# ---------------------------------------------------------------------------
# SPRACHFASSUNGEN
#
# Avaaz führt die Sprache als Segment im Pfad, und zwar in BEIDEN Adressformen:
# /community_petitions/de/<slug>/ und /campaign/de/<slug>/. Der Slug selbst
# bleibt in allen Sprachen gleich — er ist damit die gemeinsame Kennung.
# Am 8.8.2026 an je einer live Petition geprüft:
#   /campaign/de/land_rights_evergreen_2026/
#       „Lula da Silvas Unterschrift für unseren Planeten"
#   /campaign/en/land_rights_evergreen_2026/
#       „Lula's Signature to Protect Our Planet"
#   /community_petitions/de/Stand_with_the_Philippines/
#       „Seite an Seite mit den Philippinen"
#   /community_petitions/en/Stand_with_the_Philippines/
#       „Stand with the Philippines"
#
# ⚠️ EIN ERSTER VERSUCH SCHLUG FEHL UND WAR TROTZDEM KEIN GEGENBEWEIS: die
# Probe traf eine GELÖSCHTE Petition, die in beiden Sprachen 404 lieferte. Wer
# hier misst, muss einen Satz mit status == "online" nehmen.
#
# ⚠️ Und Avaaz beantwortet einen ungültigen Slug nicht immer mit 404, sondern
# teils mit HTTP 200 und einer 503 Byte großen Weiterleitungshülle. Deshalb
# läuft die Fremdsprache durch dieselbe ungueltige_seite()-Prüfung wie die
# Hauptsprache — sonst landete die Übersichtsseite als „englische Fassung" im
# Datensatz.
FREMDSPRACHEN = ("en",)


def _kampagne(bereich: str, slug: str) -> str:
    """Gemeinsame Kennung aller Sprachfassungen.

    Das Sprachkürzel ist bei Avaaz ein eigenes Pfadsegment, der Slug bleibt in
    allen Sprachen gleich — beide Richtungen ergeben denselben Wert:
        /community_petitions/de/<slug>/  ->  avaaz:community_petitions:<slug>
        /community_petitions/en/<slug>/  ->  avaaz:community_petitions:<slug>
    ⚠️ Groß-/Kleinschreibung NICHT anfassen: der Bestand enthält beide Formen
    (z. B. „Stand_with_the_Philippines")."""
    return f"avaaz:{bereich}:{slug}"


def _fremdsprachen_holen(fetcher: core.Fetcher, rec: dict, slug: str,
                         bereich: str, parser, sprache: str = "de") -> None:
    """Die übrigen Sprachfassungen an `rec` hängen.

    `bereich` ist „community_petitions" oder „campaign", `parser` der passende
    Parser — die beiden Seitenformen sind verschieden aufgebaut, die
    Sprachlogik ist dieselbe."""
    # ⚠️⚠️ Hauptsprache und Kennung stehen VOR dem Schalter, nicht dahinter.
    # Bis zum 12.8.2026 lagen beide darunter — und weil der Tageslauf mit
    # --keine-sprachen fährt, hätte dort JEDER neue Avaaz-Satz ohne
    # campaign_id geendet und wäre nie mit seiner Fassung in der anderen
    # Sprache verknüpft worden. Lokal fiel das nicht auf (30 von 30 Sätzen
    # haben eine, sie stammen aus Läufen MIT Sprachen). 350.org macht es
    # richtig und begründet es dort auch: die Kennung kostet nichts und
    # verbindet die Fassungen, sobald sie da sind.
    i18n.setze_hauptsprache(rec, sprache)
    rec["campaign_id"] = _kampagne(bereich, slug)
    # Die zweite Fassung IN denselben Satz zu holen, lohnt nur für den
    # deutschen Eintrag und ist zudem abschaltbar (siehe i18n_helfer): der
    # Tageslauf verzichtet darauf, ein eigener Lauf holt sie nach.
    if sprache != "de" or not i18n.aktiv():
        return
    for lang in FREMDSPRACHEN:
        url = f"{BASE_URL}/{bereich}/{lang}/{slug}/"
        resp = fetcher.get(url)
        if resp is None:
            i18n.setze_sprachfassung(rec, lang, "ungeklärt")
            continue
        if resp.status_code in (404, 410):
            i18n.setze_sprachfassung(rec, lang, "fehlt")
            continue
        if not resp.ok:
            i18n.setze_sprachfassung(rec, lang, "ungeklärt")
            continue
        if ungueltige_seite(resp.text, url):
            # Die Hülle „This page is not valid" — die Sprachfassung gibt es
            # nicht. Das ist ein Befund, kein Fehler.
            i18n.setze_sprachfassung(rec, lang, "fehlt")
            continue
        fremd = parser(resp.text, url)
        if (fremd.get("title") or "").strip():
            i18n.setze_sprachfassung(rec, lang, "vorhanden", fremd)
        else:
            i18n.setze_sprachfassung(rec, lang, "ungeklärt")


def scrape_petition(fetcher: core.Fetcher, slug: str,
                    sprache: str = "de") -> tuple[str, dict | None]:
    """(status, record) – status: online | offline | error | skip.

    „skip" heißt: die Adresse gibt es, sie trägt aber keine Petition. Der
    Aufrufer entfernt solche Sätze aus dem Bestand — dieselbe Behandlung wie
    bei Kampagnen ohne Aktion. Damit räumt der nächste Lauf die Altlast von
    selbst weg, ohne dass jemand am Datenbestand herumschneidet."""
    # ⚠️ _pfad(): Avaaz benutzt im Petitionsbereich eigene Kürzel (pt→po,
    # ja→jp …). Ohne die Umsetzung ergibt jede Adresse 404 — siehe oben.
    url = f"{BASE_URL}/community_petitions/{_pfad(sprache)}/{slug}/"
    resp = fetcher.get(url)
    if resp is None:
        return "error", None
    if resp.status_code in (404, 410):
        return "offline", None
    if not resp.ok:
        return "error", None
    if ungueltige_seite(resp.text, url):
        return "skip", None

    rec = parse_detail(resp.text, url, _sprachteile(sprache)[4])
    if rec.get("petition_id"):
        sig = fetch_signatures(fetcher, rec["petition_id"])
        if sig is not None:
            rec["signatures"] = sig
            rec["goal"] = _goal_for(sig)
    _fremdsprachen_holen(fetcher, rec, slug, "community_petitions",
                         parse_detail, sprache)
    return "online", rec


# ----------------------------------------------------------------------------
# Avaaz-eigene Kampagnen (/campaign/de/<slug>/)
# ----------------------------------------------------------------------------
# h1-Texte, die KEIN Kampagnentitel sind: Im "Offener Brief"-Layout mancher
# Kampagnen ist das einzige h1 die Überschrift der Teilen-Sektion.
#
# ⚠️ Diese Liste war bis zum 8.8.2026 rein DEUTSCH — und fiel genau in dem
# Moment auf, als der Scraper anfing, auch die englische Seite zu holen:
# /campaign/en/land_rights_evergreen_2026/ lieferte als Titel „Tell Your
# Friends", also die Überschrift des Teilen-Blocks, während die deutsche Seite
# („WEITERSAGEN") sauber gefiltert wurde. Wer hier eine Sprache ergänzt, muss
# ihre Entsprechungen mit aufnehmen, sonst wandert eine Bedienbeschriftung als
# Petitionstitel in die App.
_GENERIC_H1 = {
    # deutsch
    "weitersagen", "teilen", "jetzt unterschreiben",
    "freunde und bekannte informieren",
    # englisch
    "share", "tell your friends", "sign now", "sign the petition",
    # die übrigen Zweige (27.12.2026), wörtlich aus dem ausgelieferten Bestand:
    # 35 Kampagnen hießen so. Neue Titel hält schon der Ort (#social_container,
    # siehe parse_detail) sauber; hier steht der Wortlaut, damit nicht_dran()
    # die alten Titel erkennt.
    "διάδωσέ το παντού", "cuéntaselo a tus amigos y amigas",
    "parlez-en à vos amis", "spargi la voce", "공유하기", "vertel het verder",
    "powiadom znajomych", "compartilhe nas redes", "spune-le și prietenilor tăi",
    "рассказать друзьям", "arkadaşlarına söyle", "розкажіть вашим друзям",
    "分享給朋友", "友達に伝えよう",
}


def _ist_knopftext(titel: str | None) -> bool:
    """Steht dort die Beschriftung des Teilen-Blocks statt eines Titels?"""
    return (titel or "").lower().strip(" !！") in _GENERIC_H1


def nicht_dran(rec: dict | None, args) -> bool:
    """core.skip_recent, nur dass ein Satz mit falschem Titel sofort dran ist.

    Sonst stünde der Knopftext trotz behobener Ursache bis zu 14 Tage weiter in
    der App (Staffel in core.min_interval_fuer), dort sogar unter „Im Trend".
    ⚠️ Das Zeitbudget gilt weiter: nur der Mindestabstand entfällt."""
    if _ist_knopftext((rec or {}).get("title")):
        return core.budget_erschoepft()
    return core.skip_recent(rec, args)
# ⚠️ „freunde und bekannte informieren" ergänzt am 24.8.2026. Es ist die
# deutsche Entsprechung von „tell your friends", das seit dem 8.8. drinsteht —
# diesmal fehlte also die DEUTSCHE Seite, während die englische sauber
# gefiltert wurde. Genau der Fall, vor dem der Absatz oben warnt, nur
# andersherum.
#
# Am ausgelieferten Bestand gemessen, bevor die Zeile eingebaut wurde:
# 95 der 2.408 Avaaz-Sätze (3,9 %) trugen diesen Text als Titel — mit
# 95 VERSCHIEDENEN URLs, also 95 verschiedene Kampagnen unter einer
# Bedienbeschriftung. In der App standen sie untereinander als „gleiche
# Petitionen", weil die Ähnlichkeit über den Titel läuft.
# An der Quelle gegengeprüft (secure.avaaz.org/campaign/de/save_the_bees_
# canada_loc/): <h1> = „FREUNDE UND BEKANNTE INFORMIEREN", <title> =
# „Avaaz - Kanada: Rettet die Bienen". Der richtige Titel war also da, nur
# eine Ebene weiter — _doc_title() holt ihn jetzt.
#
# ⚠️ Die übrigen Mehrfachtitel im Bestand sind KEINE Fehler und gehören
# NICHT hierher: „Geheimes Abkommen TISA stoppen!" (10×), „EU-Verbot für
# Privatjets" (9×) usw. sind echte Kampagnen, die Avaaz unter mehreren
# Slugs führt. Die anderen drei großen Plattformen haben keinen einzigen
# Titel, der viermal oder öfter vorkommt — der Befund ist also auf Avaaz
# und auf diesen einen Wortlaut begrenzt.


# Bausteine der Seitenform „Offener Brief". Avaaz benutzt sie für einen Teil
# der Kampagnen (2026-07-29: 3 von 7); dort fehlt .margin_left_campaign, und
# genau diese drei standen in der App ohne einen Satz Text da. Reihenfolge hier
# = Leserichtung, nicht DOM-Reihenfolge: im HTML steht der Unterschriftenblock
# vor dem Brief.
BRIEF_TEILE = (
    ".open-letter-intro",                          # Anschrift
    "article.open-letter-intro-quote",             # der Brief selbst
    ".open-letter-content > article:not([class])",  # Hintergrund/„Weitere Infos"
)


def _offener_brief(soup) -> str | None:
    """Beschreibung aus der Seitenform „Offener Brief" zusammensetzen.

    Die drei Bausteine werden EINZELN bereinigt und dann verbunden. Nimmt man
    stattdessen den ganzen Container, löst sanitize_fragment die div/article-
    Hüllen auf und der komplette Brief landet in einem einzigen Absatz.

    Gearbeitet wird auf Kopien: der Container trägt auch den
    Unterschriftenblock, aus dem an anderer Stelle der Zähler gelesen wird –
    der darf im Original nicht verschwinden.
    """
    teile = []
    for sel in BRIEF_TEILE:
        node = soup.select_one(sel)
        if not node:
            continue
        kopie = BeautifulSoup(str(node), "html.parser").find(node.name)
        teile.append(sanitize_fragment(kopie, BASE_URL))
    return "\n".join(t for t in teile if t) or None


def parse_campaign(html: str, url: str,
                   muster: re.Pattern = None) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    rec: dict = {}

    # Volle Überschrift steht meist im (klassenlosen) h1; og:title ist oft
    # gekürzt. Generische h1 (Teilen-Sektion) aber überspringen.
    # ⚠️ Entscheidend ist der ORT, nicht der Wortlaut (26.12.2026): das h1 der
    # Teilen-Sektion steht in JEDER Sprache in #social_container, gemessen an
    # mehr als 20 Seiten in 11 Sprachen. Die Wortliste kannte
    # nur de/en, 35 von 92 Kampagnen der übrigen Zweige hießen deshalb wie der
    # Teilen-Knopf. Sie bleibt als Rückfall, falls Avaaz den Container
    # umbenennt. Kein späteres h1 nehmen: danach kommt nur noch Beiwerk.
    h1 = soup.find("h1")
    if h1 is not None and h1.find_parent(id="social_container") is not None:
        h1 = None
    h1_text = h1.get_text(strip=True) if h1 else None
    if _ist_knopftext(h1_text):
        h1_text = None
    # <title> VOR og:title (2026-08-03). Bei den Dauerkampagnen
    # ("..._evergreen_...") verwendet Avaaz dieselbe URL für wechselnde
    # Inhalte und pflegt dabei den og:title nicht nach -- der beschreibt dann
    # eine Kampagne, die auf der Seite gar nicht mehr vorkommt, während
    # <title> aktuell ist. Am gemeldeten Fall land_rights_evergreen_2026
    # nachgezählt: og:title "Ermordet, weil sie ihr Land verteidigen" taucht im
    # sichtbaren Text 0-mal auf, der <title>-Gegenstand "Lula" 7-mal.
    # og:title bleibt als Rückfall, weil er bei den normalen Kampagnen die
    # sauberere Überschrift liefert (kein Marken-Präfix, keine Kürzung).
    title = h1_text or _doc_title(soup) or _meta(soup, "og:title")
    if title:
        import html as _html
        title = re.sub(r"\s+", " ", _html.unescape(title)).strip()
    rec["title"] = title
    rec["summary"] = _meta(soup, "og:description")
    rec["image_url"] = _meta(soup, "og:image")
    canon = soup.find("link", rel="canonical")
    rec["url"] = core.eigene_adresse(
        (canon.get("href") if canon else None) or _meta(soup, "og:url"), url,
        muster if muster is not None else DETAILADRESSE_RE)

    # Interne Kampagnen-ID (für stats.json) aus dem MCounter-Inline-JS.
    m_id = CAMPAIGN_ID_RE.search(html)
    rec["petition_id"] = int(m_id.group(1)) if m_id else None

    # Typ (Unterschriften vs. Spenden) aus dem MCounter-Text.
    m_txt = MCOUNTER_TEXT_RE.search(html)
    donate = bool(m_txt and "gespendet" in m_txt.group(1))
    rec["kind"] = "campaign"
    rec["category"] = KIND_LABELS["campaign_donate" if donate else "campaign_sign"]
    rec["category_url"] = None
    rec["started_by"] = "Avaaz-Team"

    # Beschreibung: Artikel-Block der klassischen Kampagnenseite, sonst die
    # Form „Offener Brief".
    desc = soup.select_one(".margin_left_campaign article")
    if desc:
        rec["description_full"] = sanitize_fragment(desc, BASE_URL) or None
    else:
        rec["description_full"] = _offener_brief(soup)

    m_created = CREATED_RE.search(html)
    if m_created:
        rec["start_date"] = _ms_to_iso(m_created.group(1))
    return rec


def fetch_campaign_stats(fetcher: core.Fetcher,
                         campaign_id: int) -> tuple[int | None, int | None]:
    """(stand, ziel) aus dem Kampagnen-Stats-Endpoint. Anders als bei den
    Petitionen liefert er das Ziel direkt mit ("target")."""
    resp = fetcher.get(f"{BASE_URL}/stats/campaign/{campaign_id}_stats.json")
    if resp is None or not resp.ok:
        return None, None
    try:
        data = json.loads(resp.text)
    except ValueError:
        return None, None
    sig = data.get("signatures")
    target = data.get("target")
    return core.zahl(sig), core.zahl(target)


def scrape_campaign(fetcher: core.Fetcher, slug: str,
                    sprache: str = "de") -> tuple[str, dict | None]:
    """(status, record) für eine Avaaz-eigene Kampagne.

    status "skip" = Seite existiert, ist aber keine Aktions-Kampagne (kein
    MCounter/keine campaign_id, z. B. CEO-Brief oder Berichte-Hub) – nicht
    aufnehmen bzw. aus dem Bestand entfernen."""
    url = f"{BASE_URL}/campaign/{_pfad(sprache)}/{slug}/"
    resp = fetcher.get(url)
    if resp is None:
        return "error", None
    if resp.status_code in (404, 410):
        return "offline", None
    if not resp.ok:
        return "error", None
    if ungueltige_seite(resp.text, url):
        return "skip", None

    rec = parse_campaign(resp.text, url, _sprachteile(sprache)[4])
    if not rec.get("petition_id"):
        return "skip", None
    sig, target = fetch_campaign_stats(fetcher, rec["petition_id"])
    if sig is not None:
        rec["signatures"] = sig
        rec["goal"] = target if target else _goal_for(sig)
    _fremdsprachen_holen(fetcher, rec, slug, "campaign", parse_campaign,
                         sprache)
    return "online", rec


def _scrape_any(fetcher: core.Fetcher, slug: str,
                kind: str) -> tuple[str, dict | None, str]:
    """Dispatcher für check-known: wählt Scraper + URL anhand von kind."""
    if kind == "campaign":
        status, rec = scrape_campaign(fetcher, slug)
        return status, rec, f"{BASE_URL}/campaign/de/{slug}/"
    status, rec = scrape_petition(fetcher, slug)
    return status, rec, f"{BASE_URL}/community_petitions/de/{slug}/"


# ----------------------------------------------------------------------------
# Ablauf eines Laufs
# ----------------------------------------------------------------------------
def run(args) -> None:
    store = core.load_store(DATA_FILE)
    fetcher = core.Fetcher(delay=args.delay, headers=FETCH_HEADERS)
    ts = now_iso()
    arch_todo, arch_dead = core.archive_queue(DATA_FILE)
    # Sätze, die ein früherer Lauf per „skip“ aus dem Bestand gelöscht hat —
    # Begründung bei core.PER_SKIP_ENTFERNT. Sie dürfen unten NICHT eingeordnet
    # werden: ihr `offen` ist die einzige Spur eines möglichen Datenverlusts.
    per_skip = core.per_skip_register(DATA_FILE)

    def save(quiet=True, **extra):
        # Die Archiv-Warteschlange muss bei jedem Speichern mit, sonst ist sie
        # nach dem nächsten Schreibvorgang weg (save_store ersetzt _meta).
        # Für das Register gilt dasselbe.
        core.save_store(store, DATA_FILE,
                        extra_meta={"archive_todo": arch_todo,
                                    "archive_dead": arch_dead,
                                    core.PER_SKIP_ENTFERNT: per_skip, **extra},
                        quiet=quiet)

    # Bekannte Einträge zuerst prüfen (Status/Unterschriften auffrischen).
    # rec["kind"] steuert Scraper + URL; Altbestand ohne kind = Petition.
    known_slugs = list(store.keys())
    if known_slugs and not args.no_recheck and not args.limit:
        log(f"Prüfe {len(known_slugs)} bekannte Einträge …")
        prog(phase="check-known", current=0, total=len(known_slugs),
             message="Prüfe bekannte Einträge …")
        skip_slugs, geprueft = [], 0
        for k, slug in enumerate(known_slugs, 1):
            prog(current=k, total=len(known_slugs), message=slug)
            if nicht_dran(store.get(slug), args):
                continue
            kind = store[slug].get("kind", "petition")
            status, rec, url = _scrape_any(fetcher, slug, kind)
            if status == "error":
                continue
            geprueft += 1
            if status == "skip":
                # Info-Seite, keine Aktions-Kampagne. Nicht sofort löschen: ein
                # Seitenumbau ließe die Erkennung überall gleich fehlschlagen.
                skip_slugs.append(slug)
                continue
            per_skip.pop(slug, None)     # wieder lesbar → Verdacht erledigt
            core.upsert(store, slug, rec or {}, {}, status, ts, url)
            save()
            if status == "offline":
                log(f"  OFFLINE: {slug}")
        core.entferne_skip(store, skip_slugs, geprueft, "Avaaz",
                           grund_de="keine Aktions-Kampagne",
                           grund_en="not an action campaign", save=save,
                           register=per_skip)
    elif args.no_recheck:
        log("Prüfung bekannter Einträge übersprungen (--no-recheck).")

    log("Sammle Petitionen & Kampagnen (Startseite, Übersicht, Feeds) …")
    discovered, campaigns = discover_slugs(fetcher)
    # Beide Arten sind Kandidaten desselben Bestands und tragen denselben
    # Schlüsselraum — für die Bilanz also EINE Menge.
    # ⚠️ Die Archiv-Warteschlange steht NICHT hier, sondern im Register
    # `archive_todo`; core._bilanz vereinigt sie selbst in den Nenner
    # (BILANZ_TOEPFE, Flag „immer"). Das ersetzt die Absicht des alten
    # max(len(discovered)+len(campaigns), len(store)+len(arch_todo)) unten:
    # solange Archiv-Kandidaten offen sind, darf die Kachel nicht 100 % zeigen.
    core.entdeckt_setzen(set(discovered) | set(campaigns))
    known_set = set(known_slugs)
    # Neue Arbeit: (slug, kind)-Paare; Kampagnen-Slug kollidiert praktisch nie
    # mit Petitions-Slugs (andere Namenskonvention), Petition hätte Vorrang.
    new_work = ([(s, "petition") for s in discovered if s not in known_set]
                + [(s, "campaign") for s in campaigns
                   if s not in known_set and s not in discovered])
    # Bekanntes mit dem Hinweis aus der Entdeckung auffrischen (Zähler und
    # petition_id liefert der Feed gratis mit — ohne Detailabruf).
    # ⚠️⚠️ Die Bedingung prüft den LEBENDEN Bestand, nicht `known_set`. Der Fehler
    # dahinter, am 8.11.2026 am echten run() gemessen: `known_set` stammt aus
    # `known_slugs`, aufgenommen VOR der Recheck-Schleife. Hatte
    # core.entferne_skip dort gerade einen Satz gelöscht, stand sein Slug
    # trotzdem noch darin — und upsert() legte ihn hier als LEEREN
    # „online"-Datensatz wieder an (gemessen: status='online', title=None,
    # signatures=None, 8 Felder) und meldete ihn obendrein als NEUEN Satz.
    # Wirkung: entferne_skip konnte in diesem Zweig nichts dauerhaft entfernen,
    # die Massen-Lösch-Bremse lief ins Leere, und ein Verlust war UNSICHTBAR —
    # die Bilanz zählte den hohlen Satz als `im_bestand` statt als offen. Das
    # ist schlechter als jeder zu laute Zähler.
    # ➡️ `slug in store` ist nicht nur die Reparatur, sondern die richtige Frage:
    # aufgefrischt wird, was wir JETZT haben. Eine zweite Menge daneben kann
    # wieder veralten, der Bestand selbst nicht.
    # ⚠️ `new_work` bleibt bewusst an `known_set`: ein soeben gelöschter Slug
    # wird NICHT im selben Lauf erneut abgerufen (er ist gerade geprüft). Er
    # fehlt damit im Bestand und steht als `offen` in der Bilanz — genau das
    # gewollte Signal; beim nächsten Lauf fängt ihn `per_skip`.
    for slug, hint in discovered.items():
        if slug in store:
            core.upsert(store, slug, {}, hint, "online", ts,
                        f"{BASE_URL}/community_petitions/de/{slug}/")
    if args.limit:
        new_work = new_work[:args.limit]
    log(f"{len(new_work)} neue Einträge zum Scrapen "
        f"(Gesamt im Store: {len(store)}).")
    prog(phase="scrape", current=0, total=len(new_work), message="Beginne Scrape …")

    # Kandidaten, die DIESER Lauf als unbrauchbar erkannt hat — siehe die
    # Begründung bei entdeckt_klassifizieren() weiter unten.
    unbrauchbar_slugs: set[str] = set()
    for i, (slug, kind) in enumerate(new_work, 1):
        log(f"({i}/{len(new_work)}) [{kind}] {slug}")
        prog(current=i, total=len(new_work), message=slug)
        status, rec, url = _scrape_any(fetcher, slug, kind)
        if status == "error":
            # ⚠️⚠️ `error` heißt „nicht erreicht" und wird NICHT eingeordnet:
            # der Kandidat muss offen bleiben, sonst verschwindet ein echter
            # Ausfall in der Unbrauchbar-Spalte und die Kachel sieht gesund aus.
            log("  übersprungen (Fehler) – Datensatz bleibt unverändert.")
            continue
        if status == "skip":
            # `skip` dagegen ist eine Entscheidung ÜBER die Seite: ungueltige_
            # seite() greift bzw. der Kampagne fehlt die petition_id.
            if slug in per_skip:
                # ⚠️⚠️ Dieser Slug STAND einmal im Bestand und wurde per „skip“
                # gelöscht. Nicht einordnen: sein `offen` ist die einzige Spur
                # des möglichen Datenverlusts (s. core.PER_SKIP_ENTFERNT).
                log(f"  übersprungen – stand einmal im Bestand "
                    f"({per_skip[slug]}), bleibt in der Bilanz OFFEN.")
            else:
                unbrauchbar_slugs.add(slug)
                log("  übersprungen (keine Aktions-Kampagne).")
            continue
        per_skip.pop(slug, None)         # wieder da → Verdacht erledigt
        core.upsert(store, slug, rec or {}, discovered.get(slug, {}), status,
                    ts, url)
        save()

    # --- Archiv-Kandidaten -------------------------------------------------
    if getattr(args, "archive", False):
        kandidaten = archive_candidates(fetcher)
        if kandidaten:
            # Neu aufbauen statt anhängen: so verschwinden Altlasten aus
            # früheren, noch ungefilterten Läufen von selbst wieder.
            erledigt = set(arch_dead) | {
                _q(r.get("kind", "petition"), s) for s, r in store.items()}
            vorher = len(arch_todo)
            arch_todo[:] = [e for e in kandidaten if e not in erledigt]
            log(f"Archiv: Warteschlange neu aufgebaut – {len(arch_todo)} offen "
                f"(vorher {vorher}; {len(arch_dead)} bereits als weg bekannt).")
            save()
        else:
            log("Archiv: keine Kandidaten erhalten (Abfrage fehlgeschlagen?) – "
                "Warteschlange unverändert.")

    batch = int(getattr(args, "archive_batch", core.ARCHIVE_BATCH) or 0)
    if args.limit:
        batch = 0        # Testläufe nicht mit dem Rückstand volllaufen lassen
    if batch and arch_todo:
        todo = arch_todo[:batch]
        log(f"Archiv-Rückstand: {len(arch_todo)} offen, prüfe {len(todo)} "
            f"in diesem Lauf …")
        prog(phase="archive", current=0, total=len(todo),
             message="Prüfe Archiv-Kandidaten …")
        gefunden = weg = 0
        for i, entry in enumerate(todo, 1):
            slug, kind = _unq(entry)
            prog(current=i, total=len(todo), message=slug)
            status, rec, url = _scrape_any(fetcher, slug, kind)
            arch_todo.remove(entry)
            if status == "error":
                arch_todo.append(entry)   # ans Ende: nächster Lauf, nicht nie
                continue
            if status in ("offline", "skip"):
                # Nie gesehen und heute weg → gar nicht erst aufnehmen.
                arch_dead.append(entry)
                weg += 1
                continue
            per_skip.pop(slug, None)     # aus dem Archiv zurück → Verdacht weg
            core.upsert(store, slug, rec or {}, {}, "online", ts, url)
            gefunden += 1
            save()
        log(f"Archiv: {gefunden} wiedergefunden, {weg} endgültig weg, "
            f"{len(arch_todo)} bleiben offen.")
        save()

    # Einmal je Lauf, VOR dem Abschluss-Save — sonst fehlte
    # der Befund im _meta und damit im Dashboard.
    core.felder_melden(BEKANNTE_FELDER)

    new_petitions = [s for s, r in store.items() if r.get("first_seen") == ts]
    if new_petitions:
        log(f"NEU: {len(new_petitions)} neue Einträge in diesem Lauf: "
            f"{', '.join(new_petitions[:10])}"
            f"{' …' if len(new_petitions) > 10 else ''}")
    else:
        log("Keine neuen Einträge seit dem letzten Lauf gefunden.")

    prog(message="Speichere & baue HTML …")
    # ⚠️⚠️ Dieselbe Lücke wie am 8.11.2026 in run_sprache() geschlossen (dort
    # die ausführliche Begründung mit den Messwerten): ein Kandidat, den dieser
    # Lauf per „skip" aussortiert hat, steht über entdeckt_setzen() im NENNER,
    # landet aber nie im Bestand und in keinem Topf — `_bilanz()` zählt ihn
    # damit bei JEDEM Lauf neu als offen, der Zähler kann 100 % nie erreichen.
    # Belegt am ausgelieferten Manifest: avaaz_en stand so auf `offen = 3`
    # (`bequest_gifts_in_wills`, `hiring`, `imprint` — Fußzeilenseiten), avaaz_fr
    # auf `offen = 1`. Der deutsche Zweig stand am 8.11. auf `offen = 0`; die
    # Entdeckung ist hier dieselbe (CAMPAIGN_HREF_RE über die Startseite), die
    # Seiten sind auf avaaz.org/de/ nur gerade nicht verlinkt.
    # ⚠️ ORDNUNG, in beide Richtungen: der Aufruf muss NACH entdeckt_setzen()
    # stehen (das initialisiert `_TLS.entdeckt_zusatz`, petitions_core.py:2010,
    # und entdeckt_klassifizieren() kehrt bei fehlendem Topf STILL zurück —
    # dort Z. 2029-2031, davor aufgerufen wirkt es wie ein Erfolg) und NACH der
    # Scrape-Schleife, die die Menge erst füllt. Anders als in run_sprache()
    # liegt entdeckt_setzen() hier VOR der Schleife, deshalb steht der Aufruf
    # am Ende und nicht direkt daneben.
    # ⚠️⚠️ Was NICHT eingeordnet wird, ist der eigentliche Punkt: Sätze, die im
    # Bestand STANDEN und von core.entferne_skip gelöscht wurden. Ihr `offen`
    # ist die einzige Spur eines Datenverlusts. Die Recheck-Schleife kommt
    # deshalb gar nicht in `unbrauchbar_slugs` — und weil ein gelöschter Satz
    # beim NÄCHSTEN Lauf als „neu" wiederkommt und dort erneut „skip" liefert,
    # hält `per_skip` die Grenze über Läufe hinweg (core.PER_SKIP_ENTFERNT).
    core.entdeckt_klassifizieren(unbrauchbar=unbrauchbar_slugs)
    # Vollständigkeit ehrlich halten: solange Archiv-Kandidaten offen sind,
    # kennen wir nachweislich mehr Petitionen, als im Bestand stehen.
    available = max(len(discovered) + len(campaigns),
                    len(store) + len(arch_todo))
    save(quiet=False, new_petitions_last_run=new_petitions,
         available=available)
    core.write_list_html(PLATFORM)
    log("Fertig (Avaaz).")


def check(fetcher):
    # Entdeckung läuft über die Startseite (avaaz.org/de/), nicht über
    # secure.avaaz.org (dessen robots per Cloudflare zeitweise alles sperrt).
    resp = fetcher.get(HOME_URL)
    if resp is None or not resp.ok:
        return False, "Startseite nicht erreichbar"
    n = len(set(PETITION_HREF_RE.findall(resp.text)) |
            set(CAMPAIGN_HREF_RE.findall(resp.text)))
    return (n >= 1), f"{n} Aktionen (Startseite)"

PLATFORM = Platform(
    key="avaaz",
    openness=2,
    openness_wunsch="Eine öffentliche Gesamtliste fehlt; sichtbar sind nur rund 5 bis "
                    "10 kuratierte Kampagnen, ältere nur über das Internet Archive. "
                    "Cloudflare weist Clients ab, die kein Browser sind. Eine "
                    "paginierte Liste oder eine Sitemap würde beides erübrigen.",
    openness_note="Eingeschränkt: keine öffentliche Gesamtliste (nur ~5-10 "
                  "kuratierte/beliebte/neue), Zähler nur via Stats-JSON, "
                  "Cloudflare blockt Nicht-Browser-Clients. Der Altbestand "
                  "kommt über das Internet Archive herein (--archive), "
                  "portionsweise über mehrere Läufe.",
    openness_note_en="Limited: no public overall listing (only ~5-10 "
                     "curated/popular/new ones), counts only via a stats JSON, "
                     "Cloudflare blocks non-browser clients. Older campaigns "
                     "come in through the Internet Archive (--archive), in "
                     "portions across several runs.",
    name="Avaaz",
    eyebrow="Avaaz · Bürgerpetitionen & Kampagnen (deutsch)",
    source_url="https://secure.avaaz.org/community_petitions/de/",
    data_file=DATA_FILE,
    html_file=HTML_FILE,
    run=run,
    check=check,
)


# ----------------------------------------------------------------------------
# Der englische Eintrag
# ----------------------------------------------------------------------------
# Bewusst OHNE die Archiv-Warteschlange (--archive): die ist ein Nachhol-Werk
# für den deutschen Altbestand aus dem Internet Archive und hat mit der
# Sprachauswahl nichts zu tun. Der englische Eintrag sammelt schlicht, was
# Avaaz gerade kuratiert zeigt, und wächst wie der deutsche per Upsert.
def run_sprache(args, sprache: str = "en") -> None:
    """Ein fremdsprachiger Zweig. War bis 4.9.2026 run_en() mit fest
    verdrahtetem Englisch; die Kernfunktionen (discover_slugs, scrape_petition,
    scrape_campaign) nahmen die Sprache schon immer als Parameter."""
    data_file, _ = _sprach_dateien(sprache)
    store = core.load_store(data_file)
    fetcher = core.Fetcher(delay=args.delay,
                           headers=_sprach_headers(sprache))
    ts = now_iso()
    # Sätze, die ein früherer Lauf per „skip“ aus dem Bestand gelöscht hat —
    # Begründung bei core.PER_SKIP_ENTFERNT.
    # ⚠️⚠️ Hier wirkt das Register noch unmittelbarer als in run(): `neu_pet`
    # unten wird gegen den LEBENDEN `store` gebildet, ein soeben gelöschter
    # Slug ist also schon im SELBEN Lauf wieder neue Arbeit, liefert erneut
    # „skip“ — und wäre ohne Register ohne jede Verzögerung als unbrauchbar
    # eingeordnet worden. Der Verlust wäre nie sichtbar geworden.
    # ⚠️ Gegenprobe zum Mitdenken: greift unten die Massen-Lösch-Bremse, bleibt
    # das Register leer — richtig so, denn dann steht der Satz noch im Bestand.
    per_skip = core.per_skip_register(data_file)

    def save(quiet=True, **extra):
        # ⚠️ Das Register bei JEDEM Speichern mitgeben: save_store baut das
        # _meta neu, was hier fehlt, ist nach dem nächsten Schreibvorgang weg.
        core.save_store(store, data_file,
                        extra_meta={core.PER_SKIP_ENTFERNT: per_skip, **extra},
                        quiet=quiet)

    def adresse(slug: str, kind: str) -> str:
        teil = "campaign" if kind == "campaign" else "community_petitions"
        return f"{BASE_URL}/{teil}/{_pfad(sprache)}/{slug}/"

    known = list(store.keys())
    if known and not args.no_recheck and not args.limit:
        log(f"Prüfe {len(known)} bekannte Einträge ({sprache}) …")
        prog(phase="check-known", current=0, total=len(known), message="…")
        # `geprueft` zählt nur Sätze mit ECHTEM Ergebnis (online/offline/skip),
        # nicht die bekannten insgesamt — an der Gesamtzahl gemessen würde der
        # Anteil unten durch skip_recent verwässert (s. core.entferne_skip).
        weg, geprueft = [], 0
        for k, slug in enumerate(known, 1):
            prog(current=k, total=len(known), message=slug)
            if nicht_dran(store.get(slug), args):
                continue
            kind = (store.get(slug) or {}).get("kind") or "petition"
            if kind == "campaign":
                status, rec = scrape_campaign(fetcher, slug, sprache)
            else:
                status, rec = scrape_petition(fetcher, slug, sprache)
            if status == "error":
                continue
            geprueft += 1
            if status == "skip":
                weg.append(slug)
                continue
            per_skip.pop(slug, None)     # wieder lesbar → Verdacht erledigt
            core.upsert(store, slug, rec or {}, {}, status, ts,
                        adresse(slug, kind))
            save()
        # ⚠️⚠️ Bis 9.11.2026 stand hier eine eigene Schleife `for slug in weg:
        # store.pop(...)`. Sie löschte BEDINGUNGSLOS — und damit fehlte diesen
        # 18 Zweigen die Massen-Lösch-Bremse, die run() seit je hat: bräche das
        # Markup eines Sprachbaums (ungueltige_seite() greift dann überall oder
        # die petition_id verschwindet), liefert JEDE Seite „skip", und ein
        # einziger Lauf hätte den ganzen Zweig geleert — ohne eine Warnung.
        # ➡️ Jetzt dieselbe Funktion wie in run(): sie löscht nur, solange der
        # Anteil unauffällig bleibt, meldet sonst „Massen-Löschung verhindert"
        # und lässt die Sätze stehen. Sie führt auch das Register — und zwar
        # NUR bei wirklicher Löschung; greift die Bremse, ist nichts verloren
        # und es gibt nichts zu vermerken.
        # ⚠️ Der Zweigname gehört in die Meldung: 18 Zweige laufen durch diese
        # Funktion, ein nacktes „Avaaz" sagte nicht, welcher gebrochen ist.
        core.entferne_skip(store, weg, geprueft, f"Avaaz {sprache}",
                           grund_de="keine Petition mehr an der Adresse",
                           grund_en="no petition at this address", save=save,
                           register=per_skip)

    log(f"Sammle Petitionen und Kampagnen ({sprache}) …")
    petitionen, kampagnen = discover_slugs(fetcher, sprache)
    neu_pet = [s for s in petitionen if s not in store]
    neu_kamp = [s for s in kampagnen if s not in store]
    if args.limit:
        neu_pet, neu_kamp = neu_pet[:args.limit], neu_kamp[:args.limit]
    gesamt = len(neu_pet) + len(neu_kamp)
    log(f"{gesamt} neue Einträge ({sprache}) zum Scrapen "
        f"(Gesamt im Store: {len(store)}).")
    prog(phase="scrape", current=0, total=gesamt, message="Beginne …")

    i = 0
    # Kandidaten, die DIESER Lauf als unbrauchbar erkannt hat — siehe die
    # Begründung bei entdeckt_klassifizieren() am Ende dieser Funktion.
    unbrauchbar_slugs: set[str] = set()
    for slug, kind in ([(s, "petition") for s in neu_pet]
                       + [(s, "campaign") for s in neu_kamp]):
        i += 1
        prog(current=i, total=gesamt, message=slug)
        if kind == "campaign":
            status, rec = scrape_campaign(fetcher, slug, sprache)
        else:
            status, rec = scrape_petition(fetcher, slug, sprache)
        if status in ("error", "skip"):
            # ⚠️⚠️ NUR `skip` ist eine Entscheidung ÜBER die Seite (sie hat
            # keine `petition_id` bzw. ungueltige_seite() greift, Z. 873/878).
            # `error` heißt „nicht erreicht" — der Kandidat muss OFFEN bleiben,
            # sonst verschwindet ein echter Ausfall in der Unbrauchbar-Spalte
            # und die Kachel sieht gesund aus.
            # ⚠️⚠️ Und ein Slug aus `per_skip` ebenso: der STAND einmal im
            # Bestand (Grund im Register), sein `offen` ist die einzige Spur
            # eines möglichen Datenverlusts. Eingeordnet wird nur, was nie
            # drin war — eine Fußzeilenseite wie `imprint`.
            if status == "skip":
                if slug in per_skip:
                    log(f"  {slug}: übersprungen – stand einmal im Bestand "
                        f"({per_skip[slug]}), bleibt in der Bilanz OFFEN.")
                else:
                    unbrauchbar_slugs.add(slug)
            continue
        if rec is not None and petitionen.get(slug):
            # Der Feed liefert Zähler und ID gratis mit — sie zu verwerfen
            # kostete einen zusätzlichen Stats-Abruf.
            for f, w in petitionen[slug].items():
                rec.setdefault(f, w)
        per_skip.pop(slug, None)         # wieder da → Verdacht erledigt
        core.upsert(store, slug, rec or {}, {}, status, ts, adresse(slug, kind))
        save()

    neu = [s for s, r in store.items() if r.get("first_seen") == ts]
    if neu:
        log(f"NEU: {len(neu)} neue Einträge ({sprache}) in diesem Lauf.")
    # ⚠️⚠️ Gemessen am 4.10.2026 im ausgelieferten Manifest: 18 von 41
    # Plattformen hatten KEIN Feld `bilanz` — genau avaaz_en und die 17
    # Sprachzweige, also alle, die durch diese Funktion laufen. Ursache war
    # nicht die Bilanz selbst, sondern eine fehlende Zeile: run() meldet seine
    # Kandidatenmenge mit core.entdeckt_setzen(), run_sprache() tat es nie.
    # Ohne entdeckte Menge gibt core._bilanz() bewusst None zurück („eine
    # erfundene 100 % wäre schlimmer als keine Angabe") — die Kacheln dieser
    # 18 Zweige konnten ihren Rückstand deshalb gar nicht ausweisen.
    # Genauso gebildet wie in run(): BEIDE Arten sind Kandidaten desselben
    # Bestands und teilen den Schlüsselraum, gehören also in EINE Menge
    # (entdeckt_setzen entdoppelt selbst und meldet eine Entdopplung).
    # Damit wird je Zweig wieder nachrechenbar, dass
    #   gefunden = im_bestand + unbrauchbar + verworfen + zurueckgestellt + offen
    # aufgeht; `available` bleibt daneben stehen, damit ältere Leser der
    # Manifest-Felder unverändert weiterlaufen.
    core.entdeckt_setzen(set(petitionen) | set(kampagnen))
    # ⚠️⚠️ 8.11.2026 am ausgelieferten Manifest gemessen: avaaz_en stand auf
    # `offen = 3`, und die drei waren VOLLSTÄNDIG `bequest_gifts_in_wills`,
    # `hiring`, `imprint` — Fußzeilenseiten, keine Petitionen; avaaz_fr auf
    # `offen = 1` mit demselben `bequest_gifts_in_wills`. Beide Zweige sind
    # also vollständig, die Kachel wies trotzdem dauerhaft Rückstand aus: die
    # Seiten stehen über entdeckt_setzen() im NENNER, landen per „skip" aber
    # nie im Bestand und in keinem Topf — `_bilanz()` zählt sie damit bei
    # JEDEM Lauf neu als offen, der Zähler konnte 100 % nie erreichen.
    # ➡️ Einordnen statt filtern: eine Fußzeilenseite ist ein eingeordneter
    # Kandidat, kein Rückstand. Dieselbe Mechanik wie in foodwatch_scraper.py
    # (run_en und run_zweig, Aufrufe bei :683 und :858).
    # ⚠️⚠️ Die GRENZE dazu zieht `per_skip` oben (core.PER_SKIP_ENTFERNT): ein
    # Slug, der einmal im Bestand STAND, kommt nicht in diese Menge. Ohne das
    # wäre die Einordnung hier ein Verlust-Verdecker, weil `neu_pet` gegen den
    # lebenden Bestand gebildet wird — der gerade gelöschte Satz läuft schon im
    # SELBEN Lauf wieder durch die Schleife darüber.
    # ⚠️ MUSS nach entdeckt_setzen() stehen: das initialisiert
    # `_TLS.entdeckt_zusatz` (petitions_core.py:2010), und
    # entdeckt_klassifizieren() kehrt bei fehlendem Topf STILL zurück
    # (dort Z. 2029-2031) — davor aufgerufen wirkt es wie ein Erfolg.
    core.entdeckt_klassifizieren(unbrauchbar=unbrauchbar_slugs)
    # Einmal je Lauf, VOR dem Abschluss-Save — sonst fehlte der Befund im
    # _meta und damit im Dashboard.
    # ⚠️⚠️ Am 6.10.2026 gemessen, warum dieser Aufruf hier UNENTBEHRLICH ist:
    # fehlt er, meldet der Zweig seine Feldernte nicht, sondern lässt sie in
    # `_TLS.felder` stehen. monitor.py arbeitet alle Plattformen im SELBEN
    # Thread ab, und geleert wird erst beim Melden — die Ernte erschien
    # deshalb beim nächsten Zweig, der überhaupt meldet (threefifty_en, über
    # dessen gemeinsames `_lauf`), und wurde dort als SEIN „Neues Feld auf
    # der Quellseite" ausgewiesen. Betroffen waren avaaz_en und alle 17
    # Sprachzweige, weil run_en() hierher läuft.
    core.felder_melden(BEKANNTE_FELDER)
    prog(message="Speichere & baue HTML …")
    save(quiet=False, new_petitions_last_run=neu,
         available=len(petitionen) + len(kampagnen))
    # ⚠️ Bis 5.9.2026 stand hier fest PLATFORM_EN — die Listen-HTMLs der 16
    # anderen Sprachzweige wurden dadurch nie geschrieben (Kachel-Link lief
    # ins Leere), stattdessen überschrieb jeder Zweig die englische Liste.
    core.write_list_html(PLATFORM_EN if sprache == "en"
                         else PLATFORM_JE_SPRACHE[sprache])
    log(f"Fertig (Avaaz {sprache}).")


def check_en(fetcher):
    resp = fetcher.get(EN_HOME_URL)
    if resp is None or not resp.ok:
        return False, "Startseite nicht erreichbar"
    n = len(set(EN_PETITION_HREF_RE.findall(resp.text)) |
            set(EN_CAMPAIGN_HREF_RE.findall(resp.text)))
    return (n >= 1), f"{n} Aktionen (englische Startseite)"


def _sprach_dateien(sprache: str):
    return (Path(f"avaaz_{sprache}_petitions.json"),
            Path(f"avaaz_{sprache}_petitions.html"))


def _sprach_headers(sprache: str) -> dict:
    return dict(FETCH_HEADERS_EN, **{"Accept-Language": f"{sprache};q=0.9"})


def run_en(args) -> None:
    """Rückwärtskompatibler Name für den englischen Zweig."""
    run_sprache(args, "en")


def check_sprache(fetcher, sprache: str = "en"):
    home, liste, pet, camp, _ = _sprachteile(sprache)

    def _aktionen(text: str) -> int:
        # Navigations- und Spenden-Slugs zählen nicht: eine Seite, die nur
        # noch about/my_account/donate verlinkt, ist für diesen Zweig leer.
        return len({s for s in pet.findall(text)
                    if s not in NON_PETITION_SLUGS} |
                   {s for s in camp.findall(text)
                    if s not in NON_CAMPAIGN_SLUGS})

    resp = fetcher.get(home)
    if resp is None or not resp.ok:
        return False, "Startseite nicht erreichbar"
    n = _aktionen(resp.text)
    if n:
        return True, f"{n} Aktionen (Startseite {sprache})"
    # Eine leere Startseite heißt bei Avaaz nicht „Zweig tot": avaaz.org/sw/
    # leitet seit Herbst 2026 (wie /ms/) auf secure.avaaz.org um, die
    # sw-Petitionen stehen aber weiter in der Übersicht — gemessen 6.10.2026
    # (Startseite 0/0, Übersicht 5, Bilanz des Zweigs 5/5). Die Entdeckung
    # liest die Übersicht ohnehin, also entscheidet erst deren Befund.
    # Für KEINE_PETITIONEN (ms) ist auch die leere Übersicht der bekannte
    # Zustand und kein Ausfall; eine Rückkehr meldet core.entdeckung über
    # `aufgegeben`. Nicht erreichbar bleibt dagegen auch dort ein FAIL, und
    # ebenso eine Sperr- oder Fehlerseite: nur die echte Übersicht verlinkt
    # „Petition starten" in der eigenen Sprache.
    resp = fetcher.get(liste)
    if resp is None or not resp.ok:
        return False, (f"Startseite {sprache} ohne Aktionen, "
                       f"Übersicht nicht erreichbar")
    n = _aktionen(resp.text)
    if (not n and sprache in KEINE_PETITIONEN and resp.status_code == 200
            and f"community_petitions/{sprache}/start_a_petition" in resp.text):
        return True, f"0 Aktionen ({sprache}: bekannt leer)"
    return (n >= 1), f"{n} Aktionen (Übersicht {sprache}; Startseite 0)"


PLATFORM_EN = Platform(
    key="avaaz_en",
    openness=2,
    openness_wunsch="Eine öffentliche Gesamtliste fehlt; sichtbar sind nur rund 5 bis "
                    "10 kuratierte Kampagnen, ältere nur über das Internet Archive. "
                    "Cloudflare weist Clients ab, die kein Browser sind. Eine "
                    "paginierte Liste oder eine Sitemap würde beides erübrigen.",
    openness_note="Eingeschränkt: keine öffentliche Gesamtliste (nur ~5-10 "
                  "kuratierte/beliebte/neue), Zähler nur via Stats-JSON, "
                  "Cloudflare blockt Nicht-Browser-Clients.",
    openness_note_en="Limited: no public overall listing (only ~5-10 "
                     "curated/popular/new ones), counts only via a stats JSON, "
                     "Cloudflare blocks non-browser clients.",
    name="Avaaz (English)",
    eyebrow="Avaaz · Bürgerpetitionen & Kampagnen (englisch)",
    source_url="https://secure.avaaz.org/community_petitions/en/",
    data_file=EN_DATA_FILE,
    html_file=EN_HTML_FILE,
    run=run_en,
    check=check_en,
    language="en",
)


# ----------------------------------------------------------------------------
# Ein Eintrag je Sprache (4.9.2026)
# ----------------------------------------------------------------------------
# ⚠️ Die Namen stehen in der JEWEILIGEN Sprache — so heißt der Umschalter bei
# Avaaz, und wer Portugiesisch sucht, erkennt „Português" auch in deutscher
# Oberfläche.
SPRACHNAME = {
    "el": "Ελληνικά", "es": "Español", "fr": "Français", "id": "Bahasa Indonesia",
    "it": "Italiano", "ja": "日本語", "ko": "한국어", "ms": "Bahasa Melayu",
    "nl": "Nederlands", "pl": "Polski", "pt": "Português", "ro": "Română",
    "ru": "Русский", "sw": "Kiswahili", "tr": "Türkçe", "uk": "Українська",
    "zh": "中文",
}
# Alle fremdsprachigen Zweige teilen Quelle und Offenheit mit dem englischen:
# dieselbe kuratierte Übersicht, dieselbe fehlende Gesamtliste.
_FREMD_NOTE = ("Eingeschränkt: es gibt keine öffentliche Gesamtliste, sichtbar "
               "sind nur rund 5 bis 10 kuratierte Petitionen und Kampagnen. "
               "Der Bestand wächst über die Zeit.")
# Wortgleich aus webapp/platforms.js (dort erzeugt das IIFE am Dateiende
# denselben Satz für alle 17 Sprachen).
_FREMD_NOTE_EN = ("Restricted: there is no public complete list, only some 5 "
                  "to 10 curated petitions and campaigns are visible. The "
                  "record grows over time.")
_FREMD_WUNSCH = ("Eine öffentliche Gesamtliste fehlt; sichtbar sind nur rund 5 "
                 "bis 10 kuratierte Kampagnen, ältere nur über das Internet "
                 "Archive. Ein paginierter Index oder eine Sitemap würde reichen.")


def _platform_fuer(sprache: str) -> Platform:
    data_file, html_file = _sprach_dateien(sprache)
    return Platform(
        key=f"avaaz_{sprache}",
        openness=2,
        openness_wunsch=_FREMD_WUNSCH,
        openness_note=_FREMD_NOTE,
        openness_note_en=_FREMD_NOTE_EN,
        name=f"Avaaz ({SPRACHNAME[sprache]})",
        eyebrow=f"Avaaz · Bürgerpetitionen & Kampagnen ({SPRACHNAME[sprache]})",
        source_url=f"{BASE_URL}/community_petitions/{_pfad(sprache)}/",
        data_file=data_file,
        html_file=html_file,
        # ⚠️ sprache als Vorgabewert BINDEN, sonst führten am Ende alle
        # Einträge dieselbe letzte Sprache aus (Late Binding).
        run=lambda args, _s=sprache: run_sprache(args, _s),
        check=lambda fetcher, _s=sprache: check_sprache(fetcher, _s),
        language=sprache,
        # Avaaz kennt an der Quelle kein Land, nur Sprache (Erhebung 4.9.2026).
        country_scope="keine",
    )


PLATFORM_JE_SPRACHE = {s: _platform_fuer(s) for s in AVAAZ_SPRACHEN}


if __name__ == "__main__":
    import monitor
    monitor.main()

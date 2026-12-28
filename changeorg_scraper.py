#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# =============================================================================
#  changeorg_scraper.py  —  Plattform-Modul für Change.org (Deutschland)
# =============================================================================
#
#  Scrapt deutsche Petitionen von change.org. Nutzt petitions_core.py;
#  Einstieg monitor.py.
#
#  QUELLEN (robots.txt erlaubt /p/<slug>; gesperrt sind nur /p/*/sign,
#  /api-proxy/ u. ä.; Monats-Sitemaps unter /sitemap.xml):
#    - https://www.change.org/sitemap-YYYY_MM_0.xml   neue Petitionen (alle
#      Sprachen gemischt, ohne Sprachkennung)
#    - https://www.change.org/p/<slug>                Detailseite
#
#  BESONDERHEITEN:
#  - Die Sitemap kennzeichnet die Sprache NICHT. Discovery filtert die Slugs
#    deshalb per Wort-Heuristik (deutsche Signalwörter/Umlaut-Encodings) vor
#    und verifiziert auf der Detailseite hart über das eingebettete
#    "country":{"countryCode":"DE"} – Nicht-DE → "skip".
#  - Die Detailseite bettet den kompletten GraphQL-State ins HTML:
#    "ask" = Titel, "signatureCount":{"displayed":N},
#    "signatureGoal":{"displayed":N}, "description" (HTML als JSON-String),
#    "createdAt", "displayName" (Starter*in), Tag-Slugs als Kategorie.
#  - NUR die neuesten 2 Monats-Sitemaps werden gescannt und pro Lauf max.
#    MAX_NEW_PER_RUN neue Kandidaten geprüft (Server-Schonung); der Bestand
#    wächst über die Läufe.
# =============================================================================

from __future__ import annotations

import datetime as _dt
import html as _html
import json
import re
from pathlib import Path

from bs4 import BeautifulSoup

import i18n_helfer as i18n
import lauf
import petitions_core as core
from petitions_core import Platform, log, now_iso, prog, sanitize_fragment

# ----------------------------------------------------------------------------
# Konfiguration
# ----------------------------------------------------------------------------
BASE_URL  = "https://www.change.org"
DATA_FILE = Path("changeorg_petitions.json")
HTML_FILE = Path("changeorg_petitions.html")

SITEMAP_INDEX = f"{BASE_URL}/sitemap.xml"
# Alle verfügbaren Monats-Sitemaps scannen (Index listet ~51 zurück bis 2022;
# alle laut robots.txt erlaubt). Discovery ist billig – teuer sind nur die
# Detailseiten, die über MAX_NEW_PER_RUN pro Lauf gedeckelt bleiben, sodass
# der Bestand über mehrere Läufe vollständig aufgefüllt wird.
SITEMAP_COUNT = 60
MAX_NEW_PER_RUN = 500             # neue Detail-Scrapes pro Lauf (2026-07-27
                                 # von 150 erhöht; die Aufhol-Schleife im
                                 # GitHub-Actions-Workflow ruft den Lauf so oft
                                 # neu auf, bis der Backlog abgearbeitet ist)

# Takt der Verwerfungs-Diagnose (17.9.2026, siehe run()): alle so viele
# Kandidaten wird EINMAL gespeichert, auch wenn der Lauf sonst nichts zu
# speichern hätte. ⚠️ Ohne das misst die Diagnose genau den Fall nicht, für
# den sie gebaut ist: ein verworfener Kandidat löst keinen upsert und damit
# keine Speicherung aus, und am 17.9. ist der Aufhol-Durchgang nachweislich
# 11,2 Minuten ohne eine einzige Speicherung gelaufen. 50 Kandidaten sind bei
# REQUEST_DELAY = 1,5 s rund 75 Sekunden.
DIAGNOSE_TAKT = 50

LOC_RE  = re.compile(r"<loc>https://www\.change\.org/p/([^<]+)</loc>")
# Startseite: aktuelle deutsche Themen (rotieren) im eingebetteten State.
TRENDING_RE = re.compile(r'"trendingTopics":\[(.*?)\]', re.S)
TOPIC_SLUG_RE = re.compile(r'"name":"[^"]*","slug":"([a-z0-9-]+)"')
# Themenseite /t/<slug>: server-gerenderte Petitions-Links (je ~21).
#
# ⚠️ Die Prozent-Kodierung muss als GANZES gefasst werden. Die frühere Fassung
# r'/p/([a-z0-9%-]+)' kannte keine Großbuchstaben — deutsche Slugs enthalten
# aber kodierte Umlaute, und deren Hex-Ziffern sind groß: „vermögens" steht als
# „verm%C3%B6gens" in der Seite. Der Ausdruck nahm „verm%" und brach am „C" ab.
# Folge (4.8.26 gemessen): 81 Datensätze mit abgeschnittener Adresse, die
# kürzesten nur noch ein Zeichen lang („k", „h", „r"). Sie liefern 404, und
# recheck_missing schloss daraus, die Petition sei gelöscht — dabei war unser
# eigener Link kaputt. Gegenprobe: von 1.938 Sätzen MIT Titel tragen 1.543 eine
# vollständige Prozent-Kodierung im Slug (die kommen über LOC_RE aus der
# Sitemap), von den 81 titellosen kein einziger.
PETITION_SLUG_RE = re.compile(r'/p/((?:[a-z0-9-]|%[0-9A-Fa-f]{2})+)')
# /t/<slug> paginiert die restlichen Petitionen nur über /api-proxy/, das
# robots.txt SPERRT – daher bewusst nur die ~21 der gerenderten Seite.
# Deutsche Signalwörter im Slug (inkl. URL-encodeter Umlaute %C3%A4/ö/ü/ß).
GERMAN_SLUG_RE = re.compile(
    r"(f%C3%BCr|fuer|gegen|stoppt|rettet|erhalt|keine?[-_]|deutschland|"
    r"berlin|hamburg|m%C3%BCnchen|jetzt|schule|stadt|verbot|schutz|"
    r"%C3%A4|%C3%B6|%C3%BC|%C3%9F)", re.I)

ASK_RE      = re.compile(r'"ask":"((?:[^"\\]|\\.)*)"')
SIG_RE      = re.compile(r'"signatureCount":\{"displayed":(\d+)')
GOAL_RE     = re.compile(r'"signatureGoal":\{"displayed":(\d+)')
DESC_RE     = re.compile(r'"description":"((?:[^"\\]|\\.)*)"')
# ⚠️ Auf der Seite stehen MEHRERE "description"-Felder, und das ERSTE ist das
# falsche. Am 9.8.2026 an der Petition „Sexualisierte KI-Darstellungen stoppen"
# ausgezählt — sechs Stück:
#   #1   395 Zeichen, endet auf „…"  → schema.org-Block "@type":"Article",
#                                      also der SEO-Anrisstext
#   #2  5012 Zeichen                 → die Petition selbst, direkt hinter
#                                      "ask":"<Titel>"
#   #3–#5                            → die Neuigkeiten der Petition
#                                      (davor steht jeweils "title", nicht "ask")
#
# `DESC_RE.search(html)` nahm #1. Folge: 370 von 376 Change.org-Sätzen (98 %)
# trugen einen abgeschnittenen Text, im Median 396 Zeichen — bei allen zehn
# anderen Plattformen liegt der Anteil bei 0–1 %. Auch die Kurzbeschreibung
# war betroffen, sie wird aus demselben Text gebildet.
#
# Die Verankerung am "ask" ist die Struktur der Seite, keine Heuristik: das
# Petitionsobjekt trägt erst seinen Titel, dann seinen Text. An sechs Live-
# Petitionen gegengeprüft, Zuwachs zwischen dem 4- und dem 46-Fachen.
CREATED_RE  = re.compile(r'"createdAt":"(\d{4}-\d{2}-\d{2})')
# Zustand der Petition. „redacted“ und „victoryDate“ dahinter gehören zum
# Petitionsobjekt; "status" allein steht auch an anderen Stellen der Seite.
# Am 28.12.2026 an 44 Seiten gemessen: genau ein Treffer je Seite. Auf Seiten mit
# VICTORY und CLOSED fehlt der Knopf zum Unterschreiben.
STATUS_RE   = re.compile(r'"status":"([A-Z_]+)","redacted":(?:true|false),'
                         r'"victoryDate"')
BEENDET     = {"PUBLISHED": False, "VICTORY": True, "CLOSED": True}
STARTER_RE  = re.compile(r'"displayName":"((?:[^"\\]|\\.)*)"')
COUNTRY_RE  = re.compile(r'"country":\{"countryCode":"([A-Z]{2})"')
# Die SPRACHE der Petition (nicht ihr Land) — Grundlage des englischen Eintrags.
# ⚠️⚠️ ZIFFERN GEHÖREN IN DIE KLASSE (4.10.2026). Bis hierher stand da
# `[A-Za-z\-]+`, und das ist genau ein Sprachkürzel zu wenig: Lateinamerika-
# Spanisch heißt `es-419` (UN-M49-Regionsnummer statt Länderkürzel). Das Muster
# traf dort nicht, falsche_sprache() lieferte deshalb „nicht belegt" = False,
# und scrape_petition gab „unklar" zurück statt „skip".
# Folge, am 4.10.2026 gemessen: 141 der 142 noch offenen Change.org-Kandidaten
# kamen in JEDEM Durchgang erneut als „unklar" zurück — in der CI und auf dem
# PC dieselben Slugs (Beispiel-Listen 50/50 identisch). Sie wanderten nie ins
# Verworfenen-Register, blieben also für immer offen und wurden endlos neu
# abgerufen; die Aufholschleife konnte nie fertig werden. Reproduziert mit dem
# ECHTEN Scraper: `scrape_petition` → „unklar", ORIGINAL_LOCALE_RE → kein
# Treffer, während dieselbe Zeile auf einer deutschen Seite `de-DE` liefert —
# beide Seiten tragen das Feld in IDENTISCHER Form.
# ⚠️ Vor der Änderung am Bestand gemessen: 13.192 Sätze tragen lang=de, 27
# keins, KEINER ein anderes. Die Erweiterung kann also keinen bekannten Satz
# neu als fremdsprachig verwerfen und die Massen-Lösch-Bremse nicht auslösen;
# sie trifft nur zusätzlich (de-DE, en-US, zh-Hans trafen vorher wie nachher).
ORIGINAL_LOCALE_RE = re.compile(
    r'"originalLocale":\{"localeCode":"([A-Za-z0-9\-]+)"')
TAGS_RE     = re.compile(r'"tags":(\[(?:\{[^{}]*\},?)*\])')
# Freie Schlagwörter tragen die Sprachfassung am Ende („yoga-de-de"), die
# festen Themen von Change.org nicht („politik", „sport-11"). Am 27.12.2026 an
# sechs Petitionen gemessen; als Kategorie taugen nur die festen, von den
# freien gibt es Tausende.
FREIES_TAG_RE = re.compile(r"-[a-z]{2}-[a-z]{2}$", re.I)

FETCH_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (X11; Linux x86_64; rv:128.0) "
                   "Gecko/20100101 Firefox/128.0"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "de-DE,de;q=0.9",
}


def _junescape(s: str) -> str:
    """JSON-String-Escapes (\\u003c, \\" …) in Klartext wandeln."""
    try:
        return json.loads(f'"{s}"')
    except ValueError:
        return s


# ----------------------------------------------------------------------------
# Entdeckung
# ----------------------------------------------------------------------------
def discover_topics(fetcher: core.Fetcher) -> list[str]:
    """Aktuelle deutsche Themen-Slugs (trendingTopics) von der Startseite."""
    resp = fetcher.get(f"{BASE_URL}/?lang=de-DE")
    if resp is None or not resp.ok:
        return []
    m = TRENDING_RE.search(resp.text)
    return TOPIC_SLUG_RE.findall(m.group(1)) if m else []


def discover_slugs(fetcher: core.Fetcher) -> dict[str, dict]:
    """Kandidaten-Slugs aus (a) den deutschen Themenseiten /t/<slug> – der
    beste, kuratierte Weg – und (b) ergänzend den neuesten Monats-Sitemaps
    (Heuristik). Endgültige Sprachprüfung erfolgt je Petition in parse_detail."""
    found: dict[str, dict] = {}

    # (a) Themenseiten: robuste, deutsche Kuratierung (je ~21 Petitionen).
    # ⚠️ Dieser Zweig ist STILL AUSGEFALLEN und lief monatelang unbemerkt: die
    # Startseite hat weder trendingTopics noch einen /t/-Link mehr, der Lauf
    # blieb trotzdem grün, weil die Sitemaps unten die Lücke füllten. Genau
    # dieser Fall war der Anlass für core.entdeckung() — sie meldet einen
    # leeren Zweig, statt ihn im Protokoll verschwinden zu lassen.
    #
    # Am 8.8.2026 nachgemessen und als aufgegeben eingestuft: die deutsche
    # Startseite (266.305 Zeichen) enthält „trendingTopics" 0-mal und keinen
    # einzigen /t/-Link. Das ist keine Störung, die vorbeigeht, sondern eine
    # Entscheidung der Quelle — und eine Warnung, die jeden Tag dasselbe sagt,
    # wird überlesen und nimmt die echten Warnungen daneben mit. Der Abruf
    # bleibt trotzdem stehen (eine Anfrage): kehrt der Zweig zurück, meldet
    # entdeckung() das als Hinweis, und dann gehört „aufgegeben" wieder weg.
    topics = discover_topics(fetcher)
    core.entdeckung("Themenseiten (trendingTopics)", len(topics),
                    aufgegeben=True,
                    name_en="topic pages (trendingTopics)")
    prog(phase="discover", current=0, total=len(topics) + SITEMAP_COUNT,
         message="Sammle Themen …")
    for i, topic in enumerate(topics, 1):
        r = fetcher.get(f"{BASE_URL}/t/{topic}")
        added = 0
        if r is not None and r.ok:
            for slug in set(PETITION_SLUG_RE.findall(r.text)):
                if slug not in found:
                    found[slug] = {}
                    added += 1
        log(f"Thema '{topic}': +{added} (gesamt {len(found)}).")
        prog(current=i, total=len(topics) + SITEMAP_COUNT,
             message=f"Thema „{topic}“ · {len(found)} Kandidaten")

    # (b) Sitemaps als Ergänzung (fängt Petitionen ohne Themenzuordnung).
    resp = fetcher.get(SITEMAP_INDEX)
    maps = (re.findall(r"<loc>([^<]+sitemap-[^<]+)</loc>", resp.text)[:SITEMAP_COUNT]
            if resp is not None and resp.ok else [])
    # ⚠️⚠️ Nutzseite = HTTP 200, nicht `resp.ok` (das ist jedes status < 400 und
    # schließt die 202 der Bot-Prüfung ein — genau den Fall, der hier von einem
    # Seitenumbau zu trennen ist). Begründung und Messwerte in core.entdeckung.
    # EIN Abruf ist die Index-Datei selbst; dieser Melder zählt, wie viele
    # Sitemaps der Index nennt, die Monats-Sitemaps darunter hat er nicht im
    # Blick.
    ok_index = 1 if resp is not None and resp.status_code == 200 else 0
    # Seit der Themen-Zweig tot ist, hängt die gesamte Entdeckung an den
    # Sitemaps. Fällt auch die aus, findet der Lauf gar nichts mehr — und das
    # darf nicht erst am eingebrochenen Bestand auffallen.
    core.entdeckung("Sitemap-Verzeichnis", len(maps),
                    name_en="sitemap index",
                    abrufe=1, abrufe_ok=ok_index)
    for j, sm in enumerate(maps, 1):
        r = fetcher.get(sm)
        added = 0
        if r is not None and r.ok:
            for m in LOC_RE.finditer(r.text):
                slug = m.group(1)
                if GERMAN_SLUG_RE.search(slug) and slug not in found:
                    found[slug] = {}
                    added += 1
        log(f"Sitemap {sm.rsplit('/', 1)[-1]}: +{added} DE-Kandidaten.")
        prog(current=len(topics) + j, total=len(topics) + SITEMAP_COUNT,
             message=f"Sitemap {j}/{len(maps)} · {len(found)} Kandidaten")
    return found


# ----------------------------------------------------------------------------
# Detailseite parsen
# ----------------------------------------------------------------------------
def _volltext_treffer(html: str):
    """Das "description"-Feld der PETITION, nicht das des SEO-Blocks.

    Gesucht wird ab dem "ask" (dem Titel im Petitionsobjekt) — siehe die
    Begründung bei DESC_RE. Findet sich dort keins, gilt wie früher das erste;
    lieber ein verkürzter Text als gar keiner."""
    a = ASK_RE.search(html)
    if a:
        m = DESC_RE.search(html, a.end())
        if m and m.group(1).strip():
            return m
    return DESC_RE.search(html)


# Meta-Namen, die wir GESEHEN und ENTSCHIEDEN haben. Was hier fehlt, meldet
# core.felder_melden() als „Neues Feld auf der Quellseite".
#
# ⚠️ Am 30.8.2026 über 19 echte Detailseiten abgelesen, nicht über eine.
# Genutzt wird davon nur ein Teil (og:description, og:image, og:title …); der
# Rest steht als bewusst VERWORFEN dabei — Seitentechnik, keine Inhalte. Ein
# Eintrag hier heißt „gesehen und entschieden", nicht „genutzt".
BEKANNTE_FELDER = {
    "description",
    "fb:app_id",
    "og:description",
    "og:image",
    "og:image:height",
    "og:image:secure_url",
    "og:image:width",
    "og:locale",
    "og:site_name",
    "og:title",
    "og:ttl",
    "og:type",
    "og:url",
    "twitter:card",
    "twitter:creator",
    "twitter:image",
    "twitter:image:alt",
    "twitter:site",
    "viewport",
}


def falsche_sprache(html: str, sprache: str = "de") -> bool:
    """Ist die Seite BELEGT einer anderen Sprache/eines anderen Landes?

    ⚠️⚠️ Der Unterschied zur Prüfung in parse_detail ist der FEHLENDE Wert, und
    er entscheidet über einen stillen Totalausfall. parse_detail verwirft auch,
    wenn das Feld gar nicht da ist („nicht DE, also weg"). Hier heißt ein
    fehlendes Feld ausdrücklich NEIN: nicht belegt, also keine Aussage.
    Benennt Change.org "country" um, liefert diese Funktion für JEDE Seite
    False — der Aufrufer bekommt „unklar" statt „skip", und damit wandert
    weder etwas ins Register verworfener Kandidaten noch wird etwas gelöscht.
    Der Bruch bleibt folgenlos und wird über core.melde_unklare() gemeldet."""
    # ⚠️ 4.9.2026: BEIDE Zweige prüfen jetzt die SPRACHE. Vorher fragte der
    # deutsche nach dem LAND (country == DE) — Begründung bei parse_detail.
    m_l = ORIGINAL_LOCALE_RE.search(html)
    return bool(m_l) and not m_l.group(1).lower().startswith(sprache)


def parse_detail(html: str, url: str, sprache: str = "de") -> dict | None:
    """None = Petition der falschen Sprache ODER unlesbare Seite.

    ⚠️ Welcher der beiden Fälle vorliegt, klärt scrape_petition über
    falsche_sprache() — hier bleibt es bewusst bei einem gemeinsamen None,
    damit sich am Verhalten der Funktion selbst nichts ändert.

    ⚠️ ZWEI VERSCHIEDENE FELDER, und der Unterschied ist wichtig:
      · "country":{"countryCode":"DE"}          — das LAND der Petition
      · "originalLocale":{"localeCode":"en-US"} — die SPRACHE, in der sie
                                                  verfasst wurde
    ⚠️⚠️ 4.9.2026 UMGESTELLT (Nutzerauftrag „alles holen was da ist"): der
    deutsche Zweig prüfte bis dahin das LAND (country == DE), der englische die
    SPRACHE. Jetzt prüfen beide die Sprache.

    Die alte Begründung lautete, bei Deutsch fielen Land und Sprache zusammen.
    Am 30.8.2026 an 60 Kandidaten nachgemessen stimmte das nicht: 11 waren
    deutschSPRACHIG, kamen aber aus AT, CL, IT, UA oder IN — das Elffache der
    EINEN angenommenen DE-Petition. Sie wurden verworfen, obwohl ein deutscher
    Leser sie versteht. Seit es eine eigene Landachse gibt, ist das Verwerfen
    nicht mehr nötig: die Sprache entscheidet über die AUFNAHME, das Land steht
    als `rec["country"]` daneben und entscheidet über die ANZEIGE.

    ⚠️ Kostet KEINE zusätzliche Anfrage: die Seite ist an dieser Stelle längst
    geholt, es wurde bloß weggeworfen, was darin stand.
    """
    m_l = ORIGINAL_LOCALE_RE.search(html)
    if not m_l or not m_l.group(1).lower().startswith(sprache):
        return None

    rec: dict = {}
    m = ASK_RE.search(html)
    rec["title"] = _junescape(m.group(1))[:250] if m else None
    if not rec["title"]:
        return None

    m = SIG_RE.search(html)
    if m:
        rec["signatures"] = int(m.group(1))
    m = GOAL_RE.search(html)
    if m:
        rec["goal"] = int(m.group(1))
    m = CREATED_RE.search(html)
    if m:
        rec["start_date"] = m.group(1)
    m = STATUS_RE.search(html)
    if m and m.group(1) in BEENDET:       # Unbekanntes lässt den Vermerk stehen
        rec["closed"] = BEENDET[m.group(1)]
    m = STARTER_RE.search(html)
    if m:
        rec["started_by"] = _junescape(m.group(1))[:200]

    m = _volltext_treffer(html)
    if m:
        desc_html = _junescape(m.group(1))
        frag = BeautifulSoup(desc_html, "html.parser")
        rec["description_full"] = sanitize_fragment(frag, BASE_URL) or None
        # ⚠️⚠️ Die Kurzfassung kommt aus dem BEREITS GEREINIGTEN HTML, nicht
        # aus `frag`. Grund: entferne_bedingten_ballast() wirkt am Ende von
        # sanitize_fragment auf die serialisierte Zeichenkette
        # (node.decode_contents()), NICHT auf den Baum — `frag` trägt den
        # Word-/IE-Ballast danach unverändert weiter. Vorher stand hier
        # frag.get_text(): description_full wurde sauber, die Liste in der App
        # zeigte weiter den Müll, und der Melder (er liest description_full)
        # wäre dabei verstummt. Ein Fix, der nur den Wächter beruhigt, ist
        # keiner.
        # ⚠️ Gereinigt wird VOR dem Kürzen. Auf dem bei 200 Zeichen
        # abgeschnittenen Text findet _BALLAST_RE seinen Abschluss
        # `<![endif]-->` nicht mehr und lässt einen Rest stehen.
        # 📏 Differenz alt↔neu über ALLE 16.569 ausgelieferten
        # changeorg_en-Volltexte (gemessen 12.10.2026, Positivkontrolle gegen
        # die Auslieferung 16.564/16.569 zeichengleich): genau EIN Satz,
        # /p/keeping-kids-safe-san-bernardino. Wer hier etwas ändert, messe
        # diese Differenz bitte neu.
        text = BeautifulSoup(rec["description_full"] or "",
                             "html.parser").get_text(" ", strip=True)
        rec["summary"] = (text[:200] + "…") if len(text) > 200 else text or None

    m = TAGS_RE.search(html)
    try:
        tags = json.loads(m.group(1)) if m else []
    except ValueError:
        tags = []
    rec["category"] = next(
        (t["name"] for t in tags if t.get("name") and t.get("slug")
         and not FREIES_TAG_RE.search(t["slug"])), None)

    # Das Land MITSCHREIBEN, obwohl es heute bei jedem angenommenen Satz „DE"
    # lautet — der deutsche Zweig lässt ja nur DE durch. Es kostet nichts (die
    # Seite ist geholt, das Feld gelesen) und macht eine spätere Erweiterung um
    # weitere Länder zu einer Frage der Auswahl statt zu einer Frage der Daten.
    # ⚠️ Ausgeliefert wird es NICHT: publish.SLIM_FIELDS führt es nicht, die App
    # sieht also unverändert nur deutsche Petitionen ohne Länderangabe.
    m_land = COUNTRY_RE.search(html)
    rec["country"] = m_land.group(1) if m_land else None

    soup = BeautifulSoup(html, "html.parser")
    # Feldraum dieser Quelle sind die Meta-Tags (siehe BEKANNTE_FELDER).
    core.felder_aus_meta(soup)
    og = soup.find("meta", property="og:image")
    rec["image_url"] = og["content"].strip() if og and og.get("content") else None
    rec["url"] = url
    rec["kind"] = "petition"
    # ⚠️ Beim Quervergleich der sechs Sprach-Zwillinge am 12.8.2026 aufgefallen:
    # Change.org war die EINZIGE Plattform ohne lang-Vermerk am Datensatz —
    # 0 von 10 englischen Sätzen trugen einen, während alle anderen fünf ihn
    # setzten. Die App richtet Flagge und Sprachhinweis danach
    # (app.js: langInfo(s.relLang || s.plat.language)), und publish.py leitet
    # das languages-Feld des Manifests daraus ab. Der Wert ist hier BELEGT,
    # nicht geraten: er stammt aus "originalLocale" der Seite selbst.
    i18n.setze_hauptsprache(rec, sprache)
    return rec


def sprachbefund(html: str) -> str:
    """„<sprache>/<land>" der Seite, z. B. „de/AT" — leer, wenn nichts dasteht.

    ⚠️⚠️ Das ist die ERHEBUNG, die im Register landet (30.8.2026). Der Lauf holt
    die Seite ohnehin; ihr Land und ihre Sprache mitzuschreiben kostet zwei
    Regex-Suchen und keine einzige zusätzliche Anfrage. Wenn später ein weiteres
    Land dazukommen soll, steht damit schon fest, WELCHE Adressen zu holen sind
    — statt den ganzen Vorrat noch einmal zu durchkriechen.

    ⚠️ Land und Sprache sind NICHT dasselbe, und der Unterschied ist der Grund
    für dieses Feld: am 30.8.2026 an 150 Kandidaten gemessen waren 30
    deutschSPRACHIG, davon nur 13 aus Deutschland — 8 aus Österreich, der Rest
    einzeln aus CL, IN, IT, FR, US, BE, ES, GH. Umgekehrt gab es NULL Fälle
    „Land DE, aber nicht deutschsprachig"."""
    ml = ORIGINAL_LOCALE_RE.search(html)
    mc = COUNTRY_RE.search(html)
    spr = ml.group(1).split("-")[0].lower() if ml else ""
    land = mc.group(1) if mc else ""
    return f"{spr}/{land}" if (spr or land) else ""


def scrape_petition(fetcher: core.Fetcher, slug: str, sprache: str = "de",
                    merker: dict | None = None) -> tuple[str, dict | None]:
    """(status, record) – status: online | offline | error | skip | unklar.

    ⚠️⚠️ „skip" und „unklar" auseinanderzuhalten ist die Voraussetzung dafür,
    dass eine Verwerfung DAUERHAFT vermerkt werden darf (core.merke_verworfene):
      · skip   — die Seite hat ihr Land/ihre Sprache genannt, und es passt
                 nicht. Ein Urteil, das sich nicht mehr ändert.
      · unklar — die Seite hat geladen, ergab aber weder einen Datensatz noch
                 eine erkennbare Sprache. Das ist kein Urteil über die
                 Petition, sondern eines über unser Auswerten.
    Vor dem 30.8.2026 fielen beide unter „skip". Ein fehlender Titel — also ein
    Parser-Problem — hätte damit eine deutsche Petition für immer aus dem Vorrat
    genommen. Unter 60 gemessenen Kandidaten kam der Fall zwar nicht vor, aber
    er kostet nichts, ihn auszuschließen, und alles, ihn zu übersehen."""
    # ⚠️⚠️ EIN Satz darf höchstens sich selbst kosten (19.9.2026). Bis hierher
    # riss eine unzerlegbare Adresse den ganzen Lauf mit: am 19.9. stürzte die
    # Nachprüfung nach 60 Sekunden mit ValueError('Invalid IPv6 URL') ab —
    # Pythons Zerleger wirft das bei einer eckigen Klammer im Adressteil, und
    # die kam NICHT aus unserem Bestand (alle 2.618 Sätze geprüft, 0 Treffer),
    # sondern von einem Weiterleitungsziel. Der Absturz kostete jedes Mal den
    # Abschluss-Save und damit ~470 geprüfte, aber nie vermerkte Kandidaten.
    #
    # ⚠️ Bewusst um den GANZEN Rumpf, nicht nur um fetcher.get(): wo genau die
    # Ausnahme entstand, ist NICHT belegt — der Abruf, das Weiterleitungsziel
    # und das Auswerten der Seite kommen alle in Frage. Ein Riegel, der nur die
    # vermutete Stelle abdeckt, sähe aus wie eine Reparatur und wäre keine.
    # „error" ist der richtige Ausgang: der Aufrufer zählt ihn nicht als
    # geprüft, der Kandidat bleibt im Vorrat und kommt wieder.
    try:
        return _scrape_petition(fetcher, slug, sprache, merker)
    except Exception as exc:
        core.log(f"  Satz nicht verarbeitbar ({exc!r}) – übersprungen: "
                 f"{slug[:60]}")
        return "error", None


def _scrape_petition(fetcher: core.Fetcher, slug: str, sprache: str = "de",
                     merker: dict | None = None) -> tuple[str, dict | None]:
    """Der eigentliche Abruf; Ausnahmen fängt scrape_petition ab."""
    url = f"{BASE_URL}/p/{slug}"
    resp = fetcher.get(url)
    if resp is None:
        return "error", None
    if resp.status_code in (404, 410):
        return "offline", None
    if not resp.ok:
        return "error", None
    if merker is not None:
        merker["befund"] = sprachbefund(resp.text)
    rec = parse_detail(resp.text, url, sprache)
    if rec is not None:
        return "online", rec
    return ("skip" if falsche_sprache(resp.text, sprache) else "unklar"), None


def eintragen(store: dict, slug: str, rec: dict | None, status: str,
              ts: str) -> None:
    """core.upsert ohne überflüssiges „closed: false“: das ist die Vorgabe und
    stünde sonst in 40.000 Sätzen. Geschrieben wird es nur, wenn der Bestand
    die Petition bisher als beendet führt."""
    rec = dict(rec or {})
    if rec.get("closed") is False and not (store.get(slug) or {}).get("closed"):
        del rec["closed"]
    core.upsert(store, slug, rec, {}, status, ts, f"{BASE_URL}/p/{slug}")


# ----------------------------------------------------------------------------
# Deutsche Funde des Sprach-Sweeps aus dem Archiv (26.12.2026)
# ----------------------------------------------------------------------------
# Der Sweep schreibt nur ins Archiv, und kein Lauf las es je wieder ein: 1.427
# Sätze mit lang=de fehlten in der App. Vergessen, nicht verworfen – keiner
# stand im Register, und nur 2 passen auf GERMAN_SLUG_RE, die übrigen konnten
# die normale Entdeckung also nie erreichen. Das Archiv liegt im git und damit
# im CI-Checkout; neue Funde des Sweeps nehmen denselben Weg von selbst.
ARCHIV_JE_LAUF = 150        # ≈ 6 min; 1.427 sind damit in ~10 Läufen durch
# Englische erst ab dieser Größe: im Archiv fehlten am 28.12.2026 rund 80.000,
# 630 davon ab 10.000 Unterschriften, 6.290 ab 1.000. Größere, die der Sweep
# künftig ablegt, kommen von selbst dazu.
EN_ARCHIV_AB = 10_000
SPEICHERN_ALLE = 25         # ein Speichern kostet 0,7–1,6 s

# ⚠️ "originalLocale" ist die Sprache der OBERFLÄCHE, in der jemand die Petition
# angelegt hat, nicht die des Textes: „Protect Vjosa–Narta“ (englisch) trägt de,
# zwei weitere von fünf Stichproben ebenso (türkisch, englisch). Darum zählt
# hier der Text: Anteil deutscher Funktionswörter. Gemessen an 13.227 Sätzen des
# Bestands liegt er bei deutschen Texten zwischen 26 und 48 %, bei fremden
# unter 5 %; mehrsprachige liegen dazwischen und bleiben drin.
DEUTSCHE_WOERTER = frozenset("""und der die das den dem ist nicht ein eine einen
einem einer eines mit für auf von zu zum zur im wir sie ich auch werden wird
wurde sind dass oder aber bei als nach aus um durch über unser unsere unseren
kein keine keinen haben hat sich diese dieser dieses mehr nur noch wenn vor bis
seit gegen ihr ihre mich mir uns muss müssen soll sollen kann können""".split())
# Im TITEL genügt ein einziges Wort – aber keines, das es anderswo auch gibt.
DEUTSCH_NUR_HIER = DEUTSCHE_WOERTER - frozenset(
    "die den dem ist ein mit im um als hat bis von zu sie ich mir noch "
    "ihr wenn aus der das bei nach kann".split())
# Englisch zählt nur im Volltext, nicht im Titel: „Stop“, „Save“ und Eigennamen
# stehen auch über fremden Texten. Wörter, die es in anderen Sprachen ebenso gibt
# (in, a, on, no), fehlen. Gemessen am 28.12.2026 an 114 Archivpetitionen mit
# originalLocale „en“: 17 rein fremde (malaiisch, japanisch, kroatisch …) liegen
# bei höchstens 5,1 %, zweisprachige ab 6,2 %, der Median bei 25 %.
ENGLISCHE_WOERTER = frozenset("""the and of to is for that this we our are with be
from by it have has not will they their you your was were which who these""".split())
DEUTSCH_ANTEIL_MIN = 0.06              # gilt auch für Englisch
DEUTSCH_MINDESTWOERTER = 20
_WORT_RE = re.compile(r"[^\W\d_]+")
_TAG_ODER_URL_RE = re.compile(r"<[^>]+>|https?://\S+")


def text_ist_deutsch(rec: dict) -> bool:
    """Ist der TEXT deutsch (oder enthält er eine deutsche Fassung)?"""
    titel = _WORT_RE.findall(str(rec.get("title") or "").lower())
    if DEUTSCH_NUR_HIER.intersection(titel):
        return True
    return _text_hat_sprache(rec, DEUTSCHE_WOERTER)


def text_ist_englisch(rec: dict) -> bool:
    """Wie text_ist_deutsch; ohne Volltext gibt es kein Urteil (True)."""
    return (not rec.get("description_full")
            or _text_hat_sprache(rec, ENGLISCHE_WOERTER))


def _text_hat_sprache(rec: dict, funktionswoerter: frozenset) -> bool:
    titel = _WORT_RE.findall(str(rec.get("title") or "").lower())
    text = _html.unescape(_TAG_ODER_URL_RE.sub(
        " ", str(rec.get("description_full") or "")))
    woerter = titel + _WORT_RE.findall(text.lower())
    treffer = sum(w in funktionswoerter for w in woerter)
    if len(woerter) < DEUTSCH_MINDESTWOERTER:
        # Zu kurz für einen Anteil: ein Treffer genügt.
        return treffer > 0
    return treffer / len(woerter) >= DEUTSCH_ANTEIL_MIN


def archiv_kandidaten(store, verworfen, fehlversuche=None, sprache: str = "de",
                      ab: int = 0) -> dict[str, str]:
    """{slug: first_seen} der Archivsätze einer Sprache mit mindestens `ab`
    Unterschriften, die weder im Bestand noch im Register stehen.

    Größte zuerst; wer schon scheiterte (Abruffehler, unlesbar), rückt nach
    hinten – sonst belegten dieselben Adressen in jedem Lauf den Anfang.
    ⚠️ Datei für Datei: alle Monate zugleich wären hunderte MB. Und das Muster
    verlangt eine Ziffer, sonst träfe es auch changeorg_en_*."""
    fehl = fehlversuche or {}
    funde: dict[str, tuple[int, str]] = {}
    for pfad in sorted(core.ARCHIV_DIR.glob(f"{PLATFORM.key}_[0-9]*.json")):
        try:
            monat = json.loads(pfad.read_text(encoding="utf-8"))
            for slug, r in monat.items():
                if (isinstance(r, dict) and r.get("lang") == sprache
                        and r.get("status") != "offline"
                        and int(r.get("signatures") or 0) >= ab
                        and slug not in store and slug not in verworfen):
                    funde[slug] = (int(r.get("signatures") or 0),
                                   str(r.get("first_seen") or ""))
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            log(f"⚠️ Archiv {pfad} unlesbar ({exc}) – übersprungen.")
    return {s: funde[s][1] for s in sorted(
        funde, key=lambda s: (fehl.get(s, 0), -funde[s][0], s))}


def _petition_kennung(rec: dict) -> tuple | None:
    """Woran sich dieselbe Petition unter einer zweiten Adresse erkennen lässt.

    Umbenannte Petitionen antworten unter beiden Adressen mit 200, ohne
    Weiterleitung, und die Nummer der Petition steht nicht im Bestand."""
    k = tuple(str(rec.get(f) or "").strip().lower()
              for f in ("title", "start_date", "started_by"))
    return k if all(k) else None


def _kennungen(store: dict) -> dict[tuple, list[str]]:
    """{Kennung: Slugs} des Bestands, zum Nachschlagen zweiter Adressen."""
    aus: dict[tuple, list[str]] = {}
    for slug, r in store.items():
        if _petition_kennung(r):
            aus.setdefault(_petition_kennung(r), []).append(slug)
    return aus


def _zweite_adresse(fetcher, rec: dict, bekannte: list[str],
                    sprache: str = "de") -> str:
    """„ja“, „nein“ oder „unklar“: Ist `rec` eine der `bekannten` Petitionen?

    Titel, Tag und Person genügen nicht: 26.12.2026 zwei eigenständige
    Petitionen mit 6 und 227 Unterschriften. Deshalb wird die bekannte Adresse
    mit abgerufen; dieselbe Petition zeigt dort denselben Zähler. Ist sie
    offline, zählt die lebende Adresse als eigener Satz."""
    n, unklar = rec.get("signatures"), False
    for slug in bekannte:
        status, alt = scrape_petition(fetcher, slug, sprache, {})
        m = (alt or {}).get("signatures")
        if status == "online" and isinstance(m, int) and isinstance(n, int):
            if abs(m - n) <= max(3, n // 100):
                return "ja"
        elif status != "offline":
            unklar = True
    return "unklar" if unklar else "nein"


# ----------------------------------------------------------------------------
# Ablauf eines Laufs
# ----------------------------------------------------------------------------
def heile_abgeschnittene(store: dict, discovered: dict, save) -> list[str]:
    """Datensätze reparieren, deren Slug ein früherer Fehler abgeschnitten hat.

    Bis zum 4.8.26 brach PETITION_SLUG_RE an der Prozent-Kodierung deutscher
    Umlaute ab (siehe dort). Zurück blieben 81 Datensätze mit einer Adresse wie
    „barrierefreiheit-in-k" statt „barrierefreiheit-in-k%C3%B6ln-porz-…". Die
    liefern 404, und recheck_missing hat daraus geschlossen, die Petition sei
    gelöscht — dabei war unser Link kaputt. Der reparierte Ausdruck verhindert
    NEUE Fälle; die vorhandenen bekommt nur diese Zusammenführung zurück, und
    sie muss im Scraper stehen, weil der Live-Bestand im Actions-Cache liegt
    und nicht im Repo.

    Sicherheitsnetz: angefasst wird ausschließlich, was KEINEN Titel hat und
    echter Präfix von GENAU EINEM entdeckten Slug ist. Ein gesunder Datensatz
    kann damit nicht getroffen werden, und bei mehreren Kandidaten wird nichts
    geraten. Am 4.8.26 gemessen: von 81 kaputten Slugs 49 eindeutig auflösbar
    (29 davon Duplikate eines bereits vorhandenen Satzes, 20 echte Neuzugänge),
    24 mehrdeutig, 8 gar nicht in den Sitemaps."""
    kaputt = [s for s, r in store.items()
              if not s.startswith("_") and not (r.get("title") or "").strip()]
    if not kaputt:
        return []
    vervollstaendigt: list[str] = []
    verschmolzen = 0
    for s in kaputt:
        kandidaten = [v for v in discovered if v != s and v.startswith(s)]
        if len(kandidaten) != 1:
            continue
        voll = kandidaten[0]
        if voll in store:
            # Der richtige Datensatz existiert schon – der abgeschnittene ist
            # ein Duplikat und kann weg. Die Unterschriften-Historie des
            # Torsos ist wertlos: er wurde nie erfolgreich abgerufen.
            del store[s]
            verschmolzen += 1
        else:
            rec = store.pop(s)
            rec["slug"] = voll
            rec["url"] = f"{BASE_URL}/p/{voll}"
            # „offline" war die Fehldiagnose aus dem 404 unserer eigenen
            # kaputten Adresse – zurücknehmen, damit der Satz wieder geprüft
            # wird. last_checked entfernen, sonst sperrt skip_recent ihn 24 h.
            for feld in ("status", "offline_since", "offline_misses",
                         "last_checked"):
                rec.pop(feld, None)
            store[voll] = rec
            vervollstaendigt.append(voll)
    if verschmolzen or vervollstaendigt:
        log(f"Abgeschnittene Adressen repariert: {len(vervollstaendigt)} "
            f"Slug(s) vervollständigt, {verschmolzen} Dublette(n) entfernt "
            f"(von {len(kaputt)} kaputten).")
        save()
    return vervollstaendigt


def offene_kandidaten(discovered, store, verworfen) -> list[str]:
    """Kandidaten, die weder im Bestand noch im Register verworfener stehen.

    Eigene Funktion, damit der Selbsttest genau DIESEN Ausdruck prüft und nicht
    einen Nachbau davon — ein Test, der die Logik noch einmal aufschreibt,
    beweist nur, dass zweimal dasselbe gedacht wurde."""
    schon = set(verworfen or ())
    return [s for s in discovered if s not in store and s not in schon]


def run(args) -> None:
    # Sonderlauf statt Tageslauf — dasselbe Muster wie --backfill beim
    # Bundestag und --archive bei Avaaz: ausdrücklich angefordert, nie
    # nebenbei. Begründung und Messwerte stehen bei sprachsweep().
    if int(getattr(args, "sprachsweep", 0) or 0) > 0:
        sprachsweep(args)
        return
    store = core.load_store(DATA_FILE)
    fetcher = core.Fetcher(delay=args.delay, headers=FETCH_HEADERS)
    ts = now_iso()

    # ⚠️⚠️ Was dieser Lauf über sich selbst weiß, wandert bei JEDER Speicherung
    # mit ins _meta. Grund: save_store baut das _meta bei jedem Schreiben neu
    # auf (nur FIELD_META + generated_at + petition_count + extra_meta). Ohne
    # das würden die Zwischenspeicherungen der Nachprüfung genau die Felder
    # wieder wegwerfen, für die die Entdeckung eben gelaufen ist — und ein
    # abgebrochener Lauf hinterließe einen Bestand ohne "available", den das
    # Dashboard laut write_dashboard() als „alle gefundenen abgearbeitet"
    # ausweist (available = meta.get("available") or len(store)). Genau so kam
    # am 24.8.2026 die Falschauskunft „2067 von ~2067 · 0 neue" zustande.
    lauf_meta: dict = {}

    def save(quiet=True, **extra):
        core.save_store(store, DATA_FILE, extra_meta={**lauf_meta, **extra},
                        quiet=quiet)

    # ⚠️⚠️ Das Register verworfener Kandidaten MUSS hier ins lauf_meta, VOR der
    # ersten Speicherung — und heile_abgeschnittene() speichert bereits. Fehlte
    # die Zeile, würfe der erste save_store das Register weg (es baut das _meta
    # bei jedem Schreiben neu auf, siehe oben), und der Vorrat stünde nach einem
    # einzigen Lauf wieder bei null. Der Fehler wäre dabei völlig stumm: der
    # Bestand bliebe unversehrt, das Fenster stünde nur wieder still.
    # ⚠️ EIN load_meta für beide Felder: es liest und parst die ganze Datei
    # (55 MB bei Change.org), ein zweiter Aufruf kostete Sekunden für nichts.
    meta_vorher = core.load_meta(DATA_FILE)
    verworfen = core.als_register(meta_vorher.get("verworfen"))
    lauf_meta["verworfen"] = verworfen
    fehlversuche = {s: n for s, n in
                    (meta_vorher.get("archiv_fehlversuche") or {}).items()
                    if s not in verworfen and s not in store}
    lauf_meta["archiv_fehlversuche"] = fehlversuche

    # ⚠️⚠️ Hier stand vom 5.10.2026 eine Durchreiche für `sweep_offset` — den
    # Fortschrittsversatz des Sprach-Sweeps. Sie ist am selben Tag wieder
    # entfernt worden, weil der Versatz ABGESCHAFFT wurde: er trug den
    # Fortschritt ein zweites Mal neben `bekannt` und übersprang dauerhaft den
    # Anfang der Kandidatenliste (Begründung in sprachsweep()). **Nicht wieder
    # einbauen** — ein erhaltener Versatz ist genau der Schaden, nicht der Fix.

    # Vor der Entdeckung festhalten: „bekannt" meint den Stand zu LAUFBEGINN.
    # Sonst zählten die gleich frisch angelegten Petitionen als nachzuprüfen
    # (sie fielen zwar über skip_recent wieder heraus, aber die Zahl im
    # Protokoll wäre falsch).
    known = list(store.keys())

    # ------------------------------------------------------------------
    # 1. ENTDECKUNG — bewusst VOR der Nachprüfung
    # ------------------------------------------------------------------
    # ⚠️⚠️ Die Reihenfolge war bis zum 24.8.2026 umgekehrt, und das hat die
    # Plattform still zum Erliegen gebracht: erst wurden alle ~2067 bekannten
    # Sätze nachgeprüft (bei 1,5 s Pause rund 52 min), erst danach kam die
    # Entdeckung. Change.org steht im Sammellauf an vierter Stelle und bekam
    # am 24.8. nur noch 29 der 300 Minuten — der Lauf wurde also mitten in der
    # Nachprüfung abgeschnitten und erreichte die Entdeckung NIE. Gemessen:
    # die jüngste ausgelieferte Petition startete am 8.8., während die
    # August-Sitemap 255 Kandidaten führte, die uns fehlten.
    #
    # Der Tausch kostet bei Zeitnot die Auffrischung der Unterschriftenzahlen
    # (die holt der nächste Lauf über skip_recent nach) und rettet dafür das,
    # was sonst gar nicht mehr ankommt: neue Petitionen. Die Sitemaps stehen im
    # Index nach Monaten absteigend, die neuesten Kandidaten liegen also vorn
    # und fallen nicht unter den Deckel MAX_NEW_PER_RUN.
    log("Scanne Sitemaps nach deutschen Kandidaten …")
    discovered = discover_slugs(fetcher)
    archiv_seit = archiv_kandidaten(store, verworfen, fehlversuche)
    archiv_offen = [s for s in archiv_seit if s not in discovered]
    lauf_meta["available"] = len(discovered) + len(archiv_offen)
    # Die Menge zusätzlich für die Bilanz (19.9.2026). Change.org führt sein
    # eigenes lauf_meta (es gewinnt über das im Thread-Speicher), deshalb steht
    # die Zeile darüber unverändert — hier geht es allein um die MENGE.
    core.entdeckt_setzen(set(discovered) | set(archiv_offen))
    repariert = heile_abgeschnittene(store, discovered, save)
    # ⚠️⚠️ Der Register-Filter ist der Unterschied zwischen „langsam" und „nie".
    # Ohne ihn lieferte die Entdeckung dieselben verworfenen Kandidaten in
    # derselben Reihenfolge wieder ganz vorn, und der Deckel MAX_NEW_PER_RUN
    # verbrauchte sich an ihnen: am 30.8.2026 gemessen 59 von 60 Kandidaten am
    # Kopf des Fensters „nicht DE" (34 davon türkisch — GERMAN_SLUG_RE trifft
    # über %C3%B6/%C3%BC auch Türkisch, Ungarisch und Aserbaidschanisch).
    # Rund 493 der 500 Abrufe je Lauf gingen so an bereits gelesene Seiten,
    # und die 13.826 nie geprüften Kandidaten wurden nie erreicht.
    kandidaten = offene_kandidaten(discovered, store, verworfen)
    new_slugs = repariert + kandidaten[:MAX_NEW_PER_RUN]
    if args.limit:
        new_slugs = new_slugs[:args.limit]
    aus_archiv = archiv_offen[:ARCHIV_JE_LAUF]
    if args.limit:
        aus_archiv = aus_archiv[:max(0, args.limit - len(new_slugs))]
    if archiv_offen:
        log(f"{len(archiv_offen)} deutsche Archivsätze fehlen im Bestand, "
            f"davon {len(aus_archiv)} in diesem Lauf.")
    log(f"{len(new_slugs)} Kandidaten zum Prüfen (Gesamt im Store: "
        f"{len(store)}; {len(verworfen)} früher verworfen, "
        f"{len(kandidaten)} ungeprüft im Vorrat).")
    prog(phase="scrape", current=0, total=len(new_slugs),
         message="Beginne Scrape …")

    # belegt/gelesen/unklar laufen über BEIDE Phasen und werden erst nach der
    # Nachprüfung ausgewertet: `belegt` ist die Positivkontrolle des Registers
    # (core.VERWORFEN_BELEG_MIN), und die trägt erst, wenn auch die bekannten
    # Sätze durch sind — unter den Neuzugängen wurde am 30.8.2026 genau EINER
    # von 60 angenommen.
    neu_verworfen: dict[str, str] = {}
    belegt = gelesen = unklar = 0

    # ------------------------------------------------------------------
    # MESSUNG (17.9.2026) — noch KEINE Reparatur
    # ------------------------------------------------------------------
    # Zu klären ist ein Widerspruch: _meta.verworfen bleibt leer (die
    # Kachel-Rechnung erfasst = len(store) + verworfen_n ging exakt auf den
    # Bestand auf, also verworfen_n = 0), obwohl am echten Codepfad gemessen
    # wurde, dass die Spracherkennung greift, neu_verworfen sich füllt und
    # `belegt` über core.VERWORFEN_BELEG_MIN käme. merke_verworfene() unten
    # wird also in keinem der beiden CI-Durchgänge erreicht. Für den
    # Aufhol-Durchgang ist das belegt (11,2 min ohne eine einzige
    # Speicherung); der Sammellauf-Durchgang startet mit ~298 min Vorrat und
    # müsste durchkommen — der ist unerklärt. Diese vier Zahlen fehlen, um
    # ihn zu erklären: Verwerfungen, `belegt`, die Statusverteilung der
    # Urteile, und ob merke_verworfene() erreicht wurde.
    #
    # ⚠️⚠️ Der AUSGABEWEG ist der schwierige Teil — daran ist schon eine
    # Messung gescheitert. Deshalb drei Wege nebeneinander, die VERSCHIEDEN
    # versagen:
    #  1. _meta["verwerfungs_diagnose"] über lauf_meta: wandert bei JEDER
    #     Zwischenspeicherung mit und übersteht damit den SIGINT der Frist
    #     (scrape.yml schickt INT, nicht KILL). Vollständig, aber ⚠️ NICHT
    #     öffentlich: publish.py wirft das _meta weg (data.pop("_meta")),
    #     und Pages liefert nur webapp/. Die Annahme „_meta ist über die
    #     veröffentlichten Daten ohne Token lesbar" trägt also nicht — der
    #     Weg bleibt für den Actions-Cache und lokale Läufe.
    #  2. _meta["befunde"] als Hinweis, denselben Weg: write_dashboard
    #     rendert Befunde als freien Text, und dashboard.html LIEGT auf
    #     Pages (17.9.2026 geprüft, HTTP 200). Damit ohne Token lesbar.
    #     ⚠️ Nur solange der Lauf NICHT durchkommt — der Abschluss-Save
    #     überschreibt "befunde" mit den echten. Der unerklärte Fall ist
    #     aber genau der abgebrochene, also trägt der Weg dort, wo er
    #     gebraucht wird. Eine Stufe „hinweis" (ℹ), keine Warnung: hier ist
    #     nichts kaputt, hier wird gemessen.
    #  3. ::notice-Anmerkung: ohne Token über die check-runs-API lesbar.
    #     ⚠️ GitHub deckelt Anmerkungen je Schritt, daran ist die
    #     ::warning „Zeitrahmen beim Scrapen erreicht" gestorben. Gemessen
    #     an Lauf #79 (23 Anmerkungen): 21 Warnungen, 1 failure und GENAU
    #     EINE notice im ganzen Lauf. Der notice-Eimer ist also praktisch
    #     leer, der warning-Eimer übervoll — deshalb notice. Trotzdem
    #     gedeckelt auf drei Messpunkte je Lauf.
    #
    # Kosten im Bestand: ein Dutzend Zahlen, < 1 KB je Store — gegen 593 KB
    # Bestand und ein Register, das auf ~0,94 MB zugeht, nicht messbar.
    urteile: dict[str, int] = {}
    diagnose: dict = {"phase": "0-start", "verwerfungen": 0, "belegt": 0,
                      "schwelle": core.VERWORFEN_BELEG_MIN, "gelesen": 0,
                      "unklar": 0, "urteile": {},
                      "register_vorher": len(verworfen),
                      "register_nachher": None}
    # ⚠️ Gleiche dict-INSTANZ, nicht Kopie: save() reicht lauf_meta flach
    # weiter, die verschachtelte Diagnose wandert also mit jeder beliebigen
    # Speicherung im frischesten Stand mit — ohne dass hier extra geschrieben
    # werden müsste.
    lauf_meta["verwerfungs_diagnose"] = diagnose

    def stand(phase: str | None = None) -> str:
        """Zähler in die Diagnose spiegeln. Reine Rechnung, kein Schreiben."""
        if phase:
            diagnose["phase"] = phase
        diagnose.update(verwerfungen=len(neu_verworfen), belegt=belegt,
                        gelesen=gelesen, unklar=unklar,
                        urteile=dict(sorted(urteile.items())))
        verteilung = " ".join(f"{k}={v}" for k, v
                              in diagnose["urteile"].items()) or "keine"
        reg = (str(diagnose["register_vorher"])
               if diagnose["register_nachher"] is None else
               f"{diagnose['register_vorher']}→{diagnose['register_nachher']}")
        text = (f"Phase {diagnose['phase']} · Verwerfungen "
                f"{len(neu_verworfen)} · belegt "
                f"{belegt}/{core.VERWORFEN_BELEG_MIN} · gelesen {gelesen} · "
                f"unklar {unklar} · Urteile {verteilung} · Register {reg}")
        lauf_meta["befunde"] = [{"stufe": "hinweis",
                                 "thema": "Verwerfungs-Diagnose",
                                 "thema_en": "Discard diagnostics",
                                 "text": text, "text_en": text}]
        return text

    def takt(n: int, phase: str) -> None:
        """Im Lauf mitschreiben — ohne Anmerkung, die ist gedeckelt.

        ⚠️ Läuft VOR der Auswertung des gerade geholten Satzes: `urteile`
        ist schon fortgeschrieben, `belegt`/`gelesen`/`unklar` noch nicht.
        Ein Zwischenstand kann deshalb um EINEN Satz hinterherhinken; die
        Messpunkte an den Phasengrenzen sind exakt.
        """
        stand(phase)
        if n % DIAGNOSE_TAKT == 0:
            save()

    def messpunkt(phase: str) -> None:
        """Phasengrenze: alle drei Wege bedienen und sofort sichern."""
        text = stand(phase)
        log(f"Verwerfungs-Diagnose: {text}")
        print(f"::notice title=Verwerfungs-Diagnose::Change.org: {text}")
        save()

    for i, slug in enumerate(new_slugs, 1):
        if core.budget_erschoepft():
            log("  Zeitanteil verbraucht – der Rest bleibt im Vorrat.")
            break
        log(f"({i}/{len(new_slugs)}) {slug[:70]}")
        prog(current=i, total=len(new_slugs), message=slug[:60])
        merker: dict = {}
        status, rec = scrape_petition(fetcher, slug, merker=merker)
        # Statusverteilung getrennt nach Phase: `belegt` entsteht fast nur
        # aus bekannt/online, die Verwerfungen fast nur aus neu/skip. In
        # einem Topf wären beide Aussagen nicht mehr trennbar.
        urteile[f"neu/{status}"] = urteile.get(f"neu/{status}", 0) + 1
        takt(i, "1-entdeckung läuft")
        if status == "error":
            continue
        if status in ("online", "skip", "unklar"):
            gelesen += 1
        if status == "unklar":
            unklar += 1
            log("  Seite nicht auswertbar – bleibt im Vorrat.")
            continue
        if status == "skip":
            # ⚠️ Der Befund („de/AT") wandert MIT ins Register. Angezeigt wird
            # weiterhin nur Deutschland – aber die Erhebung, was in den
            # verworfenen Kandidaten steckt, entsteht dabei von selbst und
            # kostet keine zusätzliche Anfrage.
            befund = merker.get("befund") or ""
            log(f"  übersprungen (nicht DE{', ' + befund if befund else ''}).")
            neu_verworfen[slug] = befund
            continue
        if status == "online":
            belegt += 1
        eintragen(store, slug, rec, status, ts)
        save()

    # Deutsche Archivsätze, nach den frischen Kandidaten und im Zeitanteil.
    if aus_archiv:
        prog(phase="scrape", current=0, total=len(aus_archiv),
             message="Archivsätze …")
        ungesichert = 0
        kennungen = _kennungen(store)
        try:
            for i, slug in enumerate(aus_archiv, 1):
                if core.budget_erschoepft():
                    log(f"  Zeitanteil verbraucht – {len(aus_archiv) - i + 1} "
                        f"Archivsätze bleiben für den nächsten Lauf.")
                    break
                prog(current=i, total=len(aus_archiv), message=slug[:60])
                merker = {}
                status, rec = scrape_petition(fetcher, slug, merker=merker)
                urteile[f"archiv/{status}"] = (
                    urteile.get(f"archiv/{status}", 0) + 1)
                ungesichert += 1
                if status in ("online", "skip", "unklar"):
                    gelesen += 1
                if status == "unklar":
                    unklar += 1
                if status == "offline" and fehlversuche.get(slug):
                    # Zweimal in verschiedenen Läufen weg. Ohne Eintrag im
                    # Bestand: ein Satz ohne Titel nützt niemandem.
                    # Direkt ins Register: ein 404 ist kein Sprachurteil und
                    # braucht dessen Positivkontrolle nicht.
                    verworfen[slug] = "offline"
                    fehlversuche.pop(slug, None)
                elif status in ("error", "unklar", "offline"):
                    fehlversuche[slug] = fehlversuche.get(slug, 0) + 1
                elif status == "skip" or not text_ist_deutsch(rec):
                    # ⚠️ „text:“ vorn, damit en_kandidaten_aus_de_register() den
                    # Satz nicht für englisch hält: dort zählt originalLocale,
                    # und die sagt hier „de“.
                    befund = merker.get("befund") or ""
                    neu_verworfen[slug] = (befund if status == "skip"
                                           else f"text:fremd {befund}".strip())
                    # Kommt das Register mangels Positivkontrolle nicht
                    # zustande, steht der Satz beim nächsten Mal hinten.
                    fehlversuche[slug] = fehlversuche.get(slug, 0) + 1
                elif (zweite := _zweite_adresse(fetcher, rec, kennungen.get(
                        _petition_kennung(rec), []))) == "ja":
                    belegt += 1
                    verworfen[slug] = "dublette"
                    fehlversuche.pop(slug, None)
                elif zweite == "unklar":
                    fehlversuche[slug] = fehlversuche.get(slug, 0) + 1
                else:
                    belegt += 1
                    if _petition_kennung(rec):
                        kennungen.setdefault(_petition_kennung(rec),
                                             []).append(slug)
                    fehlversuche.pop(slug, None)
                    eintragen(store, slug, rec, status, ts)
                    # first_seen heißt „erstmals gesehen“, und das war im Sweep.
                    # Sonst stünden an zehn Läufen je 150 alte Petitionen als
                    # „neu“ da, und die Aufholschleife (ci_changeorg_done.py)
                    # hielte sie für einen Grund weiterzulaufen.
                    gesehen = archiv_seit.get(slug)
                    if gesehen:
                        store[slug]["first_seen"] = gesehen
                if ungesichert >= SPEICHERN_ALLE:
                    stand("1b-archiv läuft")
                    save()
                    ungesichert = 0
        finally:
            if ungesichert:
                save()

    # Steht die Positivkontrolle schon, wird das Register JETZT fortgeschrieben:
    # bricht die Nachprüfung ab, wären die Ablehnungen sonst verloren und
    # derselbe Stapel käme wieder. Darunter wartet es wie bisher auf das Ende.
    if belegt >= core.VERWORFEN_BELEG_MIN:
        verworfen = core.merke_verworfene(
            verworfen, neu_verworfen, belegt, "Change.org",
            grund_de="nicht DE", grund_en="not DE")
        lauf_meta["verworfen"] = verworfen

    # Ergebnis der Entdeckung leise festschreiben, BEVOR die lange Nachprüfung
    # beginnt. Ein Abbruch dort lässt den Bestand dann mit richtigen Zahlen
    # zurück statt mit einem leeren _meta.
    # ⚠️ Bewusst quiet=True: save_store(quiet=False) hängt einen Eintrag an
    # lauf_verlauf und stößt die Selbstmeldung an. Zweimal je Lauf aufgerufen
    # verglichen die Kennzahlen sich mit sich selbst, und der Melder für
    # Bestandseinbrüche wäre blind.
    lauf_meta["new_petitions_last_run"] = [
        s for s, r in store.items() if r.get("first_seen") == ts]
    save()
    messpunkt("1-entdeckung")

    # ------------------------------------------------------------------
    # 2. NACHPRÜFUNG der bekannten Petitionen
    # ------------------------------------------------------------------
    if known and not args.no_recheck and not args.limit:
        log(f"Prüfe {len(known)} bekannte Petition(en) …")
        prog(phase="check-known", current=0, total=len(known),
             message="Prüfe bekannte Petitionen …")
        skip_slugs, geprueft, ohne_zeit = [], 0, 0
        for k, slug in enumerate(known, 1):
            # Ohne Zeitanteil wird nur noch für die Positivkontrolle geprüft.
            # Kommt sie nicht zustande (Quelle tot), ist nach 30 Schluss.
            if belegt < core.VERWORFEN_BELEG_MIN and core.budget_erschoepft():
                ohne_zeit += 1
                if ohne_zeit > 3 * core.VERWORFEN_BELEG_MIN:
                    log("  Zeitanteil verbraucht – Nachprüfung beendet.")
                    break
            prog(current=k, total=len(known), message=slug[:60])
            # ⚠️⚠️ Die Bedingung ist bewusst NICHT nur skip_recent. Solange die
            # Positivkontrolle des Registers noch nicht steht, wird geprüft,
            # auch wenn der Satz erst vor Stunden dran war. Ohne das schlüge die
            # Notbremse beim ZWEITEN Lauf eines Tages grundlos an: skip_recent
            # hält dann fast alle bekannten Sätze zurück, `belegt` bliebe bei
            # den ~7 Neuzugängen — unter der Schwelle 10 —, und im Dashboard
            # stünde täglich eine Warnung, die nichts bedeutet. Eine Warnung,
            # die jeden Tag dasselbe sagt, wird überlesen und nimmt die echten
            # daneben mit.
            # Der Preis ist gedeckelt und klein: höchstens 10 zusätzliche
            # Abrufe, also 15 Sekunden, und nur in Läufen, die sonst gar keine
            # Kontrolle hätten.
            if (belegt >= core.VERWORFEN_BELEG_MIN
                    and core.skip_recent(store.get(slug), args)):
                continue
            status, rec = scrape_petition(fetcher, slug)
            urteile[f"bekannt/{status}"] = (
                urteile.get(f"bekannt/{status}", 0) + 1)
            takt(k, "2-nachprüfung läuft")
            if status == "error":
                continue
            if status in ("online", "skip", "unklar"):
                gelesen += 1
            if status == "unklar":
                # Unlesbare Seite: kein Urteil über die Petition. Zählt bewusst
                # NICHT als geprüft — sonst verwässerte sie den Nenner der
                # Massen-Lösch-Bremse genau dann, wenn die gebraucht wird.
                unklar += 1
                continue
            geprueft += 1
            if status == "skip":
                # Nicht sofort löschen: bei einem Seitenumbau lieferten ALLE
                # bekannten Petitionen „nicht DE". Sammeln, unten mit Notbremse.
                skip_slugs.append(slug)
                continue
            if status == "online":
                # ⚠️ Hier entsteht die Positivkontrolle des Registers: ein
                # bekannter Satz ist per Konstruktion deutsch, denn er wurde
                # einmal als solcher angenommen. Erkennt die Prüfung ihn
                # weiterhin, funktioniert sie.
                belegt += 1
            eintragen(store, slug, rec, status, ts)
            save()
            if status == "offline":
                log(f"  OFFLINE: {slug[:60]}")
        core.entferne_skip(store, skip_slugs, geprueft, "Change.org",
                           grund_de="nicht DE", grund_en="not DE", save=save)

    # Bewusst AUSSERHALB des if-Blocks: auch ein Lauf, der die Nachprüfung
    # gar nicht angefasst hat (--limit, --no-recheck), muss hier vorbeikommen
    # — sonst wäre ein fehlender Messpunkt 2 doppeldeutig.
    messpunkt("2-nachpruefung")

    # Erst JETZT — die Positivkontrolle steht erst nach der Nachprüfung fest.
    core.melde_unklare(unklar, gelesen, "Change.org")
    lauf_meta["verworfen"] = core.merke_verworfene(
        verworfen, neu_verworfen, belegt, "Change.org",
        grund_de="nicht DE", grund_en="not DE")
    # Der POSITIVE Beleg, dass merke_verworfene() erreicht wurde. Ein
    # fehlender Messpunkt 3 allein wäre von einer verschluckten Anmerkung
    # nicht zu unterscheiden; diese Zahl steht im _meta und übersteht alles,
    # was danach noch abbrechen kann.
    diagnose["register_nachher"] = len(lauf_meta["verworfen"])
    messpunkt("3-register")

    # Zur Diagnose: so viele der Offenen stammen aus dem Archiv.
    lauf_meta["archiv_offen"] = sum(
        1 for s in archiv_offen
        if s not in store and s not in lauf_meta["verworfen"])

    # Neu zählen: die Nachprüfung kann über heile_abgeschnittene/merge_records
    # weitere Sätze angelegt haben.
    # Einmal je Lauf, VOR dem Abschluss-Save — sonst fehlte
    # der Befund im _meta und damit im Dashboard.
    core.felder_melden(BEKANNTE_FELDER)

    neu = lauf.neue_melden(store, ts, "Petition(en)")
    lauf.abschluss(PLATFORM, save, neu, lauf_meta["available"], "Change.org")


def check(fetcher):
    resp = fetcher.get(SITEMAP_INDEX)
    if resp is None or not resp.ok:
        return False, "Sitemap-Index nicht erreichbar"
    maps = re.findall(r"<loc>([^<]+sitemap-[^<]+)</loc>", resp.text)
    if not maps:
        return False, "keine Monats-Sitemaps im Index"
    return core.check_source(fetcher, maps[0], PETITION_SLUG_RE, 10,
                             "/p/-Slugs (1 Sitemap)")

PLATFORM = Platform(
    key="changeorg",
    # Land steht je Petition in rec["country"] (ISO-Kürzel aus dem
    # eingebetteten JSON, COUNTRY_RE). Die AUSWAHL filtert weiter auf DE.
    country_scope="mehrere",
    openness=3,
    openness_wunsch="Die Themenseiten zeigen je rund 21 Petitionen; „Mehr anzeigen“ "
                    "läuft über /api-proxy/, das die robots.txt sperrt. Über Sitemaps "
                    "sind zwar rund 16.000 Adressen auffindbar, der Weg zu ihren "
                    "Inhalten bleibt aber eng. Eine paginierte Liste ohne den "
                    "gesperrten Zwischenweg würde das lösen.",
    openness_note="Mittel: deutsche Themenseiten /t/<slug> liefern kuratierte "
                  "Petitionen (je ~21; „Mehr anzeigen“ läuft über das robots-"
                  "gesperrte /api-proxy/ und bleibt außen vor), ergänzt um "
                  "Sitemap-Heuristik. Petitionsseiten selbst frei zugänglich.",
    openness_note_en="Moderate: German topic pages /t/<slug> return curated "
                     "petitions (~21 each; „Show more“ goes through the "
                     "robots-blocked /api-proxy/ and stays out of reach), "
                     "supplemented by sitemap heuristics. The petition pages "
                     "themselves are freely accessible.",
    name="Change.org",
    eyebrow="Change.org · deutsche Petitionen (Sitemap-Heuristik + DE-Verifikation)",
    source_url="https://www.change.org/?lang=de-DE",
    data_file=DATA_FILE,
    html_file=HTML_FILE,
    run=run,
    check=check,
)


# ----------------------------------------------------------------------------
# Der englische Eintrag
# ----------------------------------------------------------------------------
# ⚠️⚠️ BEI CHANGE.ORG GIBT ES KEINE SPRACHPAARE — und deshalb bewusst KEINE
# campaign_id. Am 12.8.2026 gemessen: jede Petition existiert in GENAU EINER
# Sprache ("originalLocale"), kein Feld und kein hreflang zeigt auf eine
# andere Fassung, und der Umschalter ?lang=de-DE tauscht nur die
# Bedienoberfläche — der Petitionstext bleibt Zeichen für Zeichen derselbe
# (description-md5 identisch). Der englische Eintrag bringt also eigenständige
# Petitionen, aber keine Übersetzungsverknüpfung. Wer hier eine Paarung
# einbaut, behauptet etwas, das es nicht gibt.
#
# ENTDECKUNG über die Ortsseiten statt über die Sitemap: die Monats-Sitemaps
# kennzeichnen die Sprache NICHT (nur <loc> und <lastmod>), weshalb der
# deutsche Zweig eine Wort-Heuristik braucht. Die 4.579 Ortsseiten aus
# sitemap-location_pages.xml enden ALLE auf „--us" und sind damit sprachlich
# sortenrein — ganz ohne Raten. Eine einzelne Ortsseite lieferte 24
# Petitions-Slugs.
EN_DATA_FILE = Path("changeorg_en_petitions.json")
EN_HTML_FILE = Path("changeorg_en_petitions.html")
LOCATION_SITEMAP = f"{BASE_URL}/sitemap-location_pages.xml"
LOCATION_LOC_RE = re.compile(r"<loc>(https://www\.change\.org/r/[^<]+)</loc>")
# ⚠️ Deckel. 4.579 Ortsseiten × ~24 Slugs wären ein Vielfaches des gesamten
# Tagesbudgets. Der Lauf nimmt ein WANDERNDES Fenster und merkt sich die
# Stelle im _meta — so ist jeder Lauf gleich teuer und der Bestand wächst
# über die Zeit, ohne dass irgendwo still etwas wegfällt.
#
# ⚠️⚠️ 4.10.2026 von 25 auf 100 gestellt, und zwar nachgerechnet: die Sitemap
# führt (an diesem Tag abgerufen) genau 4.579 Ortsseiten. Bei 25 je Lauf und
# zwei CI-Läufen am Tag braucht EINE Umdrehung 184 Läufe = rund 92 Tage — so
# lange dauerte es, bis eine Ortsseite überhaupt wieder an die Reihe kam. Mit
# 100 sind es 46 Läufe = rund 23 Tage. Preis: 100 statt 25 Abrufe à 1,5 s,
# also 2,5 statt 0,6 Minuten je Lauf.
# ⚠️ Der zweite Deckel musste MIT: gemessen kamen 164 neue Sätze je Lauf an,
# also deutlich unter den 300 — es war das FENSTER, das band, nicht dieser
# Wert. Wer nur das Fenster weitet, verschiebt die Bremse bloß hierher.
# 500 entspricht MAX_NEW_PER_RUN des deutschen Zweigs; 500 × 1,5 s = 12,5 min
# ist der Preis im schlechtesten Fall.
# Beide Schleifen halten seit 26.12.2026 das Zeitbudget ein; was es abschneidet,
# holt der nächste Lauf.
EN_ORTE_JE_LAUF = 100
EN_NEUE_JE_LAUF = 500
EN_VERDACHT_JE_LAUF = 50
# Eigene Nachprüf-Staffel (28.12.2026): steht die Zahl seit 7 Tagen still, alle
# 30 Tage nachsehen, nach 30 Tagen Stillstand alle 60. In den Läufen 291 und 292
# füllte dieser Zweig die Frist beide Male ganz (295 min, davor 125 bis 225);
# in 292 liefen 227 min davon für 3 neue Petitionen. 27.700 Sätze mit der
# Verteilung aus petitions_core (26/66/8 %) sind so rund 3.000 statt 5.200
# Abrufe am Tag. Was in der App unter „Im Trend" steht, bewegt sich und bleibt
# deshalb bei 72 Stunden; Ortsseiten frischen Zahlen nebenbei auf.
EN_STAFFEL = ((30, 60 * 24), (7, 30 * 24))


# Zählstand aus der Ortsseite. Am 26.12.2026 an 12 Petitionen (537–8.353
# Unterschriften, laufend und beendet) gegen die Detailseite gehalten: 12 von 12
# gleich, es ist dasselbe Feld signatureCount.displayed.
# ⚠️ Zwischen Slug und Zahl darf kein weiteres "slug" stehen, sonst wanderte die
# Zahl des Nachbarn herüber.
ORT_ZAHL_RE = re.compile(
    r'"slug":"([^"]+)","status":"([A-Z_]+)"(?:(?!"slug":").){0,1500}?'
    r'"signatureState":\{"signatureCount":\{"displayed":(\d+)', re.S)


def orts_zaehlstaende(html: str) -> dict[str, dict]:
    """{slug: {signatures, closed}} einer Ortsseite; Widersprüchliches fällt weg.

    Ohne „closed“ steht ein Satz da, dessen Zustand wir nicht kennen."""
    werte: dict[str, set] = {}
    for slug, status, zahl in ORT_ZAHL_RE.findall(html):
        werte.setdefault(slug, set()).add((int(zahl), BEENDET.get(status)))
    return {s: {"signatures": z} | ({} if zu is None else {"closed": zu})
            for s, w in werte.items() if len(w) == 1 for z, zu in w}


def ortszahl_uebernehmen(store: dict, slug: str, fund: dict, ts: str) -> bool:
    """Schreibt Zählstand und Zustand einer Ortsseite in einen BEKANNTEN Satz.

    Er gilt damit als geprüft und spart seinen Detailabruf. Wo das allein nicht
    reicht, bleibt der Satz für die Detailseite liegen: ohne Titel, bei
    unbekanntem Zustand, bei erreichtem Ziel (das Ziel wächst mit, solange die
    Petition läuft, und das steht nur dort) und bei einem Sturz unter die
    Hälfte."""
    rec, zahl = store.get(slug), fund.get("signatures")
    if zahl is None or "closed" not in fund or not rec or not rec.get("title"):
        return False
    if (zahl >= (rec.get("goal") or 0) and not fund["closed"]
            or zahl * 2 < (rec.get("signatures") or 0)):
        return False
    eintragen(store, slug, fund, "online", ts)
    return True


def _geprueft_am(rec: dict) -> float:
    """last_checked als Zeitpunkt, 0 für nie Geprüfte.

    ⚠️ Nicht als Text vergleichen: CI (+00:00) und Rechner (−06:00) schreiben
    verschiedene Zonen."""
    try:
        z = _dt.datetime.fromisoformat(str(rec.get("last_checked")))
    except ValueError:
        return 0.0
    return (z if z.tzinfo else z.replace(tzinfo=_dt.timezone.utc)).timestamp()


def aelteste_zuerst(store: dict) -> list[str]:
    """Slugs nach last_checked, nie Geprüfte vorn."""
    return sorted(store, key=lambda slug: _geprueft_am(store[slug]))


# Bis hierhin las der Crawler nicht, ob eine Petition beendet ist. Beendete
# stehen still und kämen nach EN_STAFFEL erst in bis zu 60 Tagen dran. Wer
# zuletzt davor geprüft wurde, ist deshalb sofort fällig: einmal rund 27.700
# Abrufe, etwa 6 Tage. Danach trifft die Bedingung niemanden mehr und kann weg.
ZUSTAND_GELESEN_AB = _dt.datetime(2026, 12, 28, 6,
                                  tzinfo=_dt.timezone.utc).timestamp()


def en_ueberspringen(rec: dict, args) -> bool:
    """Kürzlich genug geprüft (oder kein Zeitanteil mehr)?"""
    zustand_fehlt = _geprueft_am(rec) < ZUSTAND_GELESEN_AB
    return core.skip_recent(rec, args, hours=0 if zustand_fehlt else None,
                            staffel=EN_STAFFEL)


def en_pruefliste(store: dict) -> list[str]:
    """Reihenfolge der Nachprüfung: älteste zuerst, Verdächtige begrenzt.

    `fremd_seit` trägt, wer als „nicht englisch" gelesen, aber wegen der
    Massen-Lösch-Bremse behalten wurde. Sein last_checked bleibt alt, er stünde
    also in jedem Lauf vorn. Höchstens EN_VERDACHT_JE_LAUF tun das (ohne zweites
    Lesen wird nichts gelöscht), die übrigen warten hinten."""
    alle = aelteste_zuerst(store)
    verdacht = [s for s in alle if store[s].get("fremd_seit")]
    vorn = verdacht[:EN_VERDACHT_JE_LAUF]
    return (vorn + [s for s in alle if not store[s].get("fremd_seit")]
            + verdacht[EN_VERDACHT_JE_LAUF:])


def discover_en_slugs(fetcher: core.Fetcher,
                      offset: int = 0) -> tuple[dict[str, dict], int]:
    """({slug: {}}, neuer_offset) aus einem wandernden Fenster von Ortsseiten."""
    resp = fetcher.get(LOCATION_SITEMAP)
    orte = LOCATION_LOC_RE.findall(resp.text) if (resp and resp.ok) else []
    # ⚠️⚠️ Nutzseite = HTTP 200, nicht `resp.ok` — siehe core.entdeckung.
    # EIN Abruf ist die Ortsseiten-Sitemap, und derselbe eine Abruf gehört
    # BEIDEN Ausgängen darunter: sie melden dieselbe Datei, nur mit anderem
    # Trefferstand. Die 100 Ortsseiten des Fensters gehören NICHT dazu — die
    # holt der Lauf erst nach dem Melder, und sie sagen nichts darüber, ob die
    # Sitemap angekommen ist.
    ok_sitemap = 1 if resp is not None and resp.status_code == 200 else 0
    if not orte:
        log("  Ortsliste leer – Lauf ohne Entdeckung.")
        # Genau der Fall, für den die beiden Angaben gebaut sind: die fest
        # eingetragene 0 entsteht aus ZWEI Lagen — die Sitemap kam an und das
        # Muster greift nicht (HTTP 200), oder sie kam gar nicht an.
        core.entdeckung("Ortsseiten-Sitemap", 0, erwartet_min=100,
                        name_en="location sitemap",
                        abrufe=1, abrufe_ok=ok_sitemap)
        return {}, offset
    core.entdeckung("Ortsseiten-Sitemap", len(orte), erwartet_min=100,
                    name_en="location sitemap",
                    abrufe=1, abrufe_ok=ok_sitemap)
    offset %= len(orte)
    fenster = [orte[(offset + i) % len(orte)] for i in range(EN_ORTE_JE_LAUF)]
    found: dict[str, dict] = {}
    prog(phase="discover", current=0, total=len(fenster),
         message="Lade Ortsseiten …")
    geladen = 0
    for i, url in enumerate(fenster, 1):
        if core.budget_erschoepft():
            break
        resp = fetcher.get(url)
        geladen = i
        if resp is not None and resp.ok:
            for m in PETITION_SLUG_RE.finditer(resp.text):
                found.setdefault(m.group(1), {})
            for slug, fund in orts_zaehlstaende(resp.text).items():
                if slug in found:
                    found[slug] = fund
        prog(current=i, total=len(fenster),
             message=f"{len(found)} Slugs bisher")
    log(f"{geladen} Ortsseite(n) ab Platz {offset} von {len(orte)}: "
        f"{len(found)} Petitions-Slugs.")
    return found, (offset + geladen) % len(orte)


# ----------------------------------------------------------------------------
# Sprach-Sweep: die nie angesehenen Sitemap-Kandidaten (4.10.2026)
# ----------------------------------------------------------------------------
# ⚠️⚠️ Der blinde Fleck, den dieser Lauf schliesst — gemessen, nicht vermutet:
# Der Sitemap-Index führt 48 datierte Sitemaps mit je ~1.168 Petitionen, also
# rund 56.000. Die deutsche Entdeckung nimmt davon nur, was GERMAN_SLUG_RE
# passieren lässt: in der Sitemap vom Oktober 2026 waren das 43 von 1.168
# (3,7 %). Die übrigen 1.125 wurden nie angesehen — nicht verworfen, nicht
# vermerkt, einfach nie geholt.
#
# Stichprobe vom 4.10.2026 aus genau diesem Rest (25 Kandidaten, gleichmässig
# über die Datei verteilt): englisch 13, portugiesisch 4, französisch 4,
# italienisch 3, spanisch 1. Rund die Hälfte ist also englisch — hochgerechnet
# ~28.000 Petitionen gegen 8.600 im damaligen englischen Bestand.
# ⚠️ Die Stichprobe stammt aus EINER Sitemap (dem laufenden Monat). „Rund die
# Hälfte" ist belastbar, eine genauere Zahl nicht.
#
# Der Sweep schreibt NUR ins Archiv, in keinen Bestand und kein Register.
# Deutsche Funde holt run() von dort (archiv_kandidaten), englische ab
# EN_ARCHIV_AB Unterschriften run_en(); alle übrigen bleiben dort.
SWEEP_JE_LAUF = 1500        # Kandidaten je Aufruf; 1.500 × 1,5 s ≈ 58 min gemessen
# ⚠️⚠️ Hier stand `SWEEP_OFFSET_FELD = "sweep_offset"` (4.–5.10.2026). Der
# Versatz ist abgeschafft: er trug den Fortschritt neben `bekannt` ein zweites
# Mal und übersprang dauerhaft den Anfang der Kandidatenliste. Begründung und
# Messwerte in sprachsweep(). **Nicht wieder einführen.**


def sweep_urteil(html: str) -> tuple[str, str]:
    """('de' | 'en' | 'fremd' | 'unklar', befund) für EINE geholte Seite.

    Eigener Rumpf statt scrape_petition, weil der genau EINE Sprache
    beantwortet — hier wird eine Seite gegen zwei gehalten, ohne sie ein
    zweites Mal zu holen. Das ist der ganze Zweck: 54.000 Abrufe statt 81.000.
    """
    befund = sprachbefund(html)
    if parse_detail(html, "https://x/p/x", "de") is not None:
        return "de", befund
    if parse_detail(html, "https://x/p/x", "en") is not None:
        return "en", befund
    # Dieselbe Unterscheidung wie in scrape_petition: „fremd" ist ein Urteil
    # über die Petition und darf ins Register, „unklar" ist eines über unser
    # Auswerten und darf es NICHT (sonst sperrt ein Seitenumbau den Vorrat).
    return ("fremd" if falsche_sprache(html, "de") else "unklar"), befund


def en_kandidaten_aus_de_register() -> dict[str, str]:
    """Englische Kandidaten, die der DEUTSCHE Zweig schon gemessen hat.

    ⚠️⚠️ Der Grund, warum es diese Brücke geben muss (gemessen 4.10.2026): Die
    englische Entdeckung läuft ausschließlich über `sitemap-location_pages.xml`,
    und deren 4.579 Ortsseiten enden AUSNAHMSLOS auf `--us`. Englische
    Petitionen ausserhalb der USA sind über diese Quelle also nicht spät dran,
    sondern strukturell unsichtbar.

    Der deutsche Zweig holt dieselben Petitionen längst — er verwirft sie als
    „nicht DE" und schreibt dabei ihren Sprachbefund ins Register
    (merke_verworfene, „<sprache>/<land>"). Dort lagen an diesem Tag 600
    englische Kandidaten: SE 144, US 101, DE 81, CH 70, HU 44, GB 18, CA 12,
    NL 12 … — 499 davon ausserhalb der USA. Sie sind bereits bezahlt: ihr
    Abruf hat stattgefunden, nur das Ergebnis lag ungenutzt herum.

    ⚠️ Kostet einmal das Lesen der 55-MB-Datei je Lauf (load_meta parst sie
    ganz). Das ist der Preis; eine zweite, schlankere Ablage wäre ein zweiter
    Zustand, der mit dem Register auseinanderlaufen kann.
    ⚠️ Ein Register in der alten LISTEN-Form trägt keine Sprache (als_register
    füllt dann ""); daraus lässt sich kein englischer Kandidat ableiten, und
    die Funktion liefert zu Recht nichts.
    """
    reg = core.als_register(core.load_meta(DATA_FILE).get("verworfen"))
    return {slug: befund for slug, befund in reg.items()
            if str(befund).lower().startswith("en")}


def alle_sitemap_slugs(fetcher: core.Fetcher) -> list[str]:
    """Jeder Petitions-Slug aus allen Sitemaps des Index — ohne Heuristik.

    ⚠️ Reihenfolge bleibt die der Sitemaps (neueste zuerst, der Index ist nach
    Monaten benannt). Der Sweep läuft mit einem Versatz darüber; eine stabile
    Reihenfolge ist deshalb Bedingung, sonst springt das Fenster."""
    resp = fetcher.get(SITEMAP_INDEX)
    maps = (re.findall(r"<loc>([^<]+sitemap-[^<]+)</loc>", resp.text)[:SITEMAP_COUNT]
            if resp is not None and resp.ok else [])
    # ⚠️⚠️ Nutzseite = HTTP 200, nicht `resp.ok` — siehe core.entdeckung. Der
    # Sweep hat seinen EIGENEN Fetcher (core.Fetcher hat keinen Cache), dieser
    # Abruf der Index-Datei ist also ein echter eigener, keiner, den der
    # deutsche Zweig schon bezahlt hat. EIN Abruf = die Index-Datei; die
    # Monats-Sitemaps in der Schleife darunter zählt kein Melder.
    ok_index = 1 if resp is not None and resp.status_code == 200 else 0
    core.entdeckung("Sitemap-Verzeichnis (Sweep)", len(maps),
                    name_en="sitemap index (sweep)",
                    abrufe=1, abrufe_ok=ok_index)
    slugs: list[str] = []
    gesehen: set[str] = set()
    for j, sm in enumerate(maps, 1):
        r = fetcher.get(sm)
        if r is None or not r.ok:
            continue
        for m in LOC_RE.finditer(r.text):
            s = m.group(1)
            if s not in gesehen:
                gesehen.add(s)
                slugs.append(s)
        prog(current=j, total=len(maps),
             message=f"Sitemap {j}/{len(maps)} · {len(slugs)} Slugs")
    log(f"Sweep: {len(slugs)} Slugs in {len(maps)} Sitemaps.")
    return slugs


def sprachsweep(args) -> None:
    """Holt nie angesehene Sitemap-Kandidaten und sortiert sie nach Sprache.

    Alle Funde gehen ins Archiv; die deutschen holt run() von dort ab.
    ⚠️ Gedacht für den Rechner ohne Frist (lokaler Pflege-Lauf). In der CI
    würde derselbe Vorrat Wochen brauchen: 54.000 Abrufe sind 22,5 h.
    """
    anzahl = int(getattr(args, "sprachsweep", 0) or 0)
    fetcher = core.Fetcher(delay=args.delay, headers=FETCH_HEADERS)
    ts = now_iso()

    # Ausschlussmenge: was schon im Archiv steht, und was beide Bestände
    # ohnehin führen. ⚠️ Die Bestände werden NUR für ihre Schlüssel geladen —
    # der Sweep schreibt in keinen von beiden. Was er findet, geht ins Archiv;
    # die Entscheidung, was davon in die App gehört, fällt später und ohne
    # einen einzigen neuen Abruf.
    bekannt = core.archiv_schluessel(PLATFORM.key)
    bekannt |= set(core.load_store(DATA_FILE))
    bekannt |= set(core.load_store(EN_DATA_FILE))

    alle = alle_sitemap_slugs(fetcher)
    offen = [s for s in alle if s not in bekannt]
    log(f"Sweep: {len(offen)} von {len(alle)} Slugs sind noch nie angesehen "
        f"worden ({len(bekannt)} bereits bekannt).")
    if not offen:
        log("Sweep: nichts offen – fertig.")
        return
    # ⚠️⚠️ KEIN Versatz mehr (5.10.2026, Nutzerentscheid). Bis dahin trug der
    # Sweep den Fortschritt ZWEIMAL: in einem gespeicherten Versatz und in
    # `bekannt`. Beide rückten unabhängig vor, und der Versatz rückte nie
    # zurück — ein einmal angesammelter Wert übersprang den Anfang von `offen`
    # DAUERHAFT (am 5.10. gemessen: 1.500 nie angesehene Kandidaten, die kein
    # Lauf mehr erreicht hätte). Jetzt gibt es eine Quelle der Wahrheit:
    # `bekannt`. Die rückt zuverlässig vor, weil jeder archivierte Kandidat
    # beim nächsten Lauf herausfällt — in drei echten Läufen 1.500 von 1.500.
    # ⚠️ Preis, bewusst in Kauf genommen: Kandidaten, die angesehen, aber nicht
    # vermerkt werden konnten (`error`, `unklar`), bleiben am Anfang der Liste
    # und werden im nächsten Lauf WIEDER abgerufen. Bei transienten Fehlern
    # (502) ist das genau richtig. Bleibt es nicht transient, blockieren sie
    # das Fenster — deshalb nennt der Lauf ihre Zahl unten bei JEDEM Durchgang,
    # auch bei 0. Eine Zeile, die nur im Schadensfall erscheint, ist von einem
    # kaputten Zähler nicht zu unterscheiden.
    fenster = offen[:anzahl]

    urteile: dict[str, int] = {}
    fuers_archiv: list[dict] = []
    prog(phase="sweep", current=0, total=len(fenster), message="Sprach-Sweep …")
    # ⚠️⚠️ try/finally um die GANZE Schleife (29.11.2026). Vorher lag das
    # Archivieren hinter ihr, und damit nahm EIN kaputter Kandidat das ganze
    # Fenster mit: gemessen starben 62 von 95 Läufen (13.10.–29.11.) zwischen
    # Fensterbeginn und dieser Stelle, je bis zu 1.500 Abrufe, ohne einen
    # einzigen Vermerk. Das ist ein geschlossener Kreis — nicht vermerkt heißt
    # beim nächsten Lauf „noch nie angesehen", also wieder dasselbe Fenster.
    # ⚠️ Ein `except` IN der Schleife würde das NICHT heilen: der Absturz kann
    # auch nach ihr liegen (für einen der drei nachgerechneten Läufe ist das
    # nicht ausgeschlossen), und gerettet werden muss der VORRAT, nicht der
    # Lauf. Der Fehler fliegt deshalb weiter — er gehört gemeldet.
    try:
        for i, slug in enumerate(fenster, 1):
            prog(current=i, total=len(fenster), message=slug[:60])
            url = f"{BASE_URL}/p/{slug}"
            try:
                resp = fetcher.get(url)
            except Exception as exc:                 # dieselbe Lehre wie oben:
                core.log(f"  Satz nicht verarbeitbar ({exc!r}): {slug[:60]}")
                urteile["error"] = urteile.get("error", 0) + 1
                continue
            if resp is None or not resp.ok:
                urteile["error"] = urteile.get("error", 0) + 1
                continue
            urteil, befund = sweep_urteil(resp.text)
            urteile[urteil] = urteile.get(urteil, 0) + 1
            if urteil == "unklar":
                # Kein Urteil über die Petition, sondern über unser Auswerten —
                # gehört NICHT ins Archiv, sonst stünde dort eine Sprache, die
                # niemand gemessen hat. Der Kandidat kommt nach einer Umdrehung
                # wieder.
                continue
            rec = parse_detail(resp.text, url, urteil) if urteil in ("de", "en") else None
            eintrag = dict(rec or {})
            eintrag.setdefault("slug", slug)
            eintrag.setdefault("url", url)
            eintrag.setdefault("first_seen", ts)
            # Die gemessene Sprache steht IMMER drin — auch bei „fremd", wo es
            # keinen Datensatz gibt. Genau dafür ist das Archiv da.
            eintrag["lang"] = (befund.split("/")[0] or "") if befund else eintrag.get("lang")
            if befund and "/" in befund and not eintrag.get("country"):
                eintrag["country"] = befund.split("/")[-1]
            fuers_archiv.append(eintrag)
    finally:
        # ⚠️⚠️ Das Archivieren selbst noch einmal abgesichert: eine Ausnahme
        # HIER würde die ursprüngliche ERSETZEN (sie stünde nur noch als
        # __context__ dahinter) — und damit wäre die Ursache verdeckt, also
        # genau das Gegenteil des Zwecks.
        try:
            monate = core.archiv_mergen(PLATFORM.key, fuers_archiv)
        except Exception as exc:
            monate = []
            core.log(f"  !! Archiv NICHT geschrieben ({exc!r}) – "
                     f"{len(fuers_archiv)} Kandidat(en) dieses Fensters gehen "
                     f"verloren und werden erneut abgerufen.")
        nicht_vermerkt = max(0, len(fenster) - len(fuers_archiv))
        # ⚠️ UNBEDINGT, auch bei 0 — siehe Begründung oben am Fenster.
        log(f"Sweep: {nicht_vermerkt} von {len(fenster)} Kandidaten ohne "
            f"Archiveintrag (error/unklar); die werden im nächsten Lauf erneut "
            f"abgerufen. Bleibt die Zahl groß, blockieren sie das Fenster.")
    # Der Bestand bleibt unangetastet: bis 28.12.2026 schrieb der Sweep ihn neu,
    # änderte dabei nur den Zeitstempel und legte so täglich 55 MB ins Repo.
    log(f"Sweep fertig: {dict(sorted(urteile.items()))} · {len(fuers_archiv)} "
        f"ins Archiv ({len(monate)} Monatsdatei(en)).")


def run_en(args) -> None:
    store = core.load_store(EN_DATA_FILE)
    fetcher = core.Fetcher(delay=args.delay, headers=FETCH_HEADERS)
    ts = now_iso()
    en_meta = core.load_meta(EN_DATA_FILE)
    offset = int(en_meta.get("orte_offset") or 0)
    # Eigenes Register des englischen Zweigs. ⚠️⚠️ Ohne das würde die Brücke
    # aus dem deutschen Register zur Endlosschleife: ein Kandidat, der sich
    # hier als doch nicht englisch erweist, käme in JEDEM Lauf erneut — genau
    # das Muster, mit dem 141 Change.org-Seiten wochenlang im Kreis liefen
    # (siehe die es-419-Lehre bei ORIGINAL_LOCALE_RE).
    verworfen = core.als_register(en_meta.get("verworfen"))

    def save(quiet=True, **extra):
        # ⚠️ `verworfen` steht hier bewusst als Name und nicht als Wert: der
        # Lauf schreibt das Register erst am Ende neu, und jede
        # Zwischenspeicherung soll den dann aktuellen Stand mitnehmen
        # (save_store baut _meta jedes Mal komplett neu auf).
        core.save_store(store, EN_DATA_FILE,
                        extra_meta={"orte_offset": offset,
                                    "bremse_geprueft": bremse_geprueft,
                                    "verworfen": verworfen, **extra},
                        quiet=quiet)

    # ⚠️ „unklar" MUSS hier eigens abgefangen werden: der Status ist neu (siehe
    # scrape_petition), und ohne den Zweig fiele er in den upsert darunter und
    # legte einen LEEREN Datensatz an (rec ist None). Gilt für beide Schleifen.
    gelesen = unklar = belegt = fremdsprachig = 0
    neu_verworfen: dict[str, str] = {}
    known = en_pruefliste(store)
    # Geprüfte, seit die Lösch-Bremse zuletzt griff; sonst 0. So wächst der
    # Nenner über die Läufe, statt dass jeder kleine Lauf neu daran scheitert.
    bremse_geprueft = int(en_meta.get("bremse_geprueft") or 0)
    ungesichert = 0

    def vermerke() -> None:
        """Zählt eine Änderung; gespeichert wird alle SPEICHERN_ALLE."""
        nonlocal ungesichert
        ungesichert += 1
        if ungesichert >= SPEICHERN_ALLE:
            save()
            ungesichert = 0

    def register() -> dict:
        return core.merke_verworfene(
            verworfen, neu_verworfen, belegt, "Change.org (English)",
            grund_de="nicht englisch", grund_en="not English")

    # ⚠️ Entdeckung VOR der Nachprüfung (26.12.2026), wie im deutschen Zweig seit
    # 24.8.: die Nachprüfung füllt jede Restzeit, dahinter käme nichts mehr dran.
    # ⚠️ finally: SIGINT der Frist oder ein Absturz kostet so höchstens den Satz,
    # der gerade läuft, nicht die letzten SPEICHERN_ALLE.
    try:
        entdeckt, neuer_offset = discover_en_slugs(fetcher, offset)
        uebernommen = 0
        for slug, fund in entdeckt.items():
            if ortszahl_uebernehmen(store, slug, fund, now_iso()):
                uebernommen += 1
        ungesichert += uebernommen
        if uebernommen:
            log(f"  {uebernommen} Zählstände aus den Ortsseiten übernommen.")
        # Brücke aus dem deutschen Register (4.10.2026) — die einzige Quelle für
        # englische Petitionen AUSSERHALB der USA, siehe
        # en_kandidaten_aus_de_register(). Schon Bekanntes und schon Verworfenes
        # bleibt draussen: sonst stünde derselbe Kandidat in jedem Lauf wieder da.
        aus_register = {s: {} for s in en_kandidaten_aus_de_register()
                        if s not in store and s not in verworfen}
        if aus_register:
            entdeckt.update(aus_register)
            log(f"  {len(aus_register)} englische Kandidat(en) aus dem Register "
                f"des deutschen Zweigs übernommen.")
        # Überlebt jeden Abbruch (s. save_store: _TLS.lauf_meta, 24.8.2026).
        # ⚠️ `entdeckt` ist hier nur das FENSTER dieses Laufs (discover_en_slugs
        # läuft mit offset im Rundlauf) plus die Brücke, nicht der ganze Katalog.
        # Die Bilanz sagt damit „von dem, was dieser Lauf gesehen hat, ist nichts
        # offen" — was für den englischen Zweig die richtige Aussage ist.
        core.entdeckt_setzen(entdeckt)
        archiv_seit = archiv_kandidaten(store, verworfen, sprache="en",
                                        ab=EN_ARCHIV_AB)
        neu = [s for s in offene_kandidaten(entdeckt, store, verworfen)
               if s not in archiv_seit][:EN_NEUE_JE_LAUF]
        aus_archiv = list(archiv_seit)[:ARCHIV_JE_LAUF]
        kennungen = _kennungen(store) if aus_archiv else {}
        log(f"{len(neu)} neue englische Petition(en) und {len(aus_archiv)} von "
            f"{len(archiv_seit)} aus dem Archiv zum Scrapen "
            f"(Gesamt im Store: {len(store)}).")
        # Das Archiv zuerst: reicht die Zeit nicht, bleibt das Ortsfenster stehen
        # und kommt wieder, und das Archiv ist nach wenigen Läufen leer.
        neu = (aus_archiv + neu)[:args.limit or None]
        prog(phase="scrape", current=0, total=len(neu), message="Beginne …")
        for i, slug in enumerate(neu, 1):
            if core.budget_erschoepft():
                log(f"  Zeitanteil verbraucht – {len(neu) - i + 1} neue bleiben, "
                    f"das Ortsfenster kommt im nächsten Lauf noch einmal.")
                break
            prog(current=i, total=len(neu), message=slug)
            # Derselbe Weg wie im deutschen Zweig: der Sprachbefund entsteht beim
            # ohnehin nötigen Abruf und kostet keine zusätzliche Anfrage.
            merker: dict = {}
            status, rec = scrape_petition(fetcher, slug, "en", merker)
            if status == "error":
                continue
            if status in ("online", "skip", "unklar"):
                gelesen += 1
            if status == "unklar":
                unklar += 1
                continue
            if status == "skip":
                # Die Ortsseiten sind US-Seiten, aber nicht jede dort verlinkte
                # Petition ist englisch verfasst. Das ist kein Fehler, sondern
                # genau der Zweck der Sprachprüfung — nur zählen wollen wir es.
                # ⚠️⚠️ Seit 4.10.2026 wird es auch VERMERKT: ohne Register käme
                # jeder dieser Kandidaten im nächsten Lauf erneut, und bei der
                # Brücke aus dem deutschen Register wäre das eine Dauerschleife.
                fremdsprachig += 1
                neu_verworfen[slug] = merker.get("befund") or ""
                continue
            # Positivkontrolle für merke_verworfene: solange hier etwas ankommt,
            # funktioniert die Sprachprüfung — und nur dann darf verworfen werden.
            # ⚠️ Nur „online" belegt etwas; ein 404 sagt nichts über die Sprache.
            if status == "online":
                belegt += 1
            if slug in archiv_seit:
                # Aus dem Archiv nur, was offen, englisch und noch nicht unter
                # einer zweiten Adresse da ist. Der Rest geht ins Register und
                # braucht dafür dieselbe Positivkontrolle wie ein Sprachurteil.
                kennung = _petition_kennung(rec or {})
                grund = ("offline" if status == "offline"
                         else "beendet" if rec.get("closed")
                         else f"text:fremd {merker.get('befund') or ''}".strip()
                         if not text_ist_englisch(rec) else "")
                if not grund:
                    zweite = _zweite_adresse(
                        fetcher, rec, kennungen.get(kennung, []), "en")
                    if zweite == "unklar":
                        continue
                    grund = "dublette" if zweite == "ja" else ""
                if grund:
                    neu_verworfen[slug] = grund
                    continue
                if kennung:
                    kennungen.setdefault(kennung, []).append(slug)
            eintragen(store, slug, rec, status, ts)
            if archiv_seit.get(slug):
                # Gesehen hat sie der Sweep, neu ist sie heute nicht.
                store[slug]["first_seen"] = archiv_seit[slug]
            vermerke()
        else:
            # Das Fenster rückt nur weiter, wenn der Zeitanteil reichte.
            # ⚠️ Führt es mehr als EN_NEUE_JE_LAUF Neue, kommen die übrigen erst
            # bei der nächsten Umdrehung (23 Tage) dran.
            offset = neuer_offset
        if belegt >= core.VERWORFEN_BELEG_MIN:
            verworfen = register()
        # Fensterstand und Register sichern, bevor die lange Nachprüfung beginnt.
        save()
        ungesichert = 0

        if known and not args.no_recheck and not args.limit:
            log(f"Prüfe {len(known)} bekannte englische Petition(en), "
                f"älteste zuerst …")
            prog(phase="check-known", current=0, total=len(known), message="…")
            weg: dict[str, str] = {}
            geprueft = erstmals = 0
            erstmals_fremd: list[str] = []
            for k, slug in enumerate(known, 1):
                if en_ueberspringen(store[slug], args):
                    continue
                prog(current=k, total=len(known), message=slug)
                merker = {}
                status, rec = scrape_petition(fetcher, slug, "en", merker)
                if status == "error":
                    continue
                if status in ("online", "skip", "unklar"):
                    gelesen += 1
                if status == "unklar":
                    unklar += 1
                    continue
                geprueft += 1
                if status == "skip":
                    weg[slug] = merker.get("befund") or ""
                    # Ein zweites Lesen vergrößert den Nenner nicht.
                    if not store[slug].get("fremd_seit"):
                        erstmals += 1
                        erstmals_fremd.append(slug)
                        store[slug]["fremd_seit"] = now_iso()
                        vermerke()
                    continue
                if store[slug].pop("fremd_seit", None) is None:
                    erstmals += 1
                if status == "online":
                    belegt += 1
                # Der Lauf dauert Stunden: Uhrzeit des Abrufs, nicht des Beginns.
                eintragen(store, slug, rec, status, now_iso())
                vermerke()
            log(f"  {geprueft} nachgeprüft.")
            # ⚠️ Mit der Massen-Lösch-Bremse des deutschen Zweigs: seit dieser
            # Lauf Tausende statt Hunderte prüft, wöge ein Seitenumbau schwerer.
            # Gemessen werden ALLE Verdächtigen an allen seither Geprüften und
            # für sich die erstmals Geprüften dieses Laufs (sonst ginge ein Umbau
            # im großen Nenner unter). Gelöscht wird nur, wer in DIESEM Lauf als
            # fremd gelesen wurde.
            bremse_geprueft += erstmals
            verdacht = [s for s, r in store.items() if r.get("fremd_seit")]
            # max(): nach einem Abbruch gibt es Verdächtige ohne Nenner.
            zu_viele = [(v, n) for v, n in ((verdacht, max(bremse_geprueft, 1)),
                                            (erstmals_fremd, max(erstmals, 1)))
                        if len(v) >= core.SKIP_LOESCH_MIN_ABS
                        and len(v) / n > core.SKIP_LOESCH_ANTEIL_MAX]
            if core.entferne_skip(store, *(zu_viele or [
                                      (list(weg), max(bremse_geprueft, 1))])[0],
                                  "Change.org (English)",
                                  grund_de="nicht englisch",
                                  grund_en="not English"):
                neu_verworfen.update(weg)
            if not any(r.get("fremd_seit") for r in store.values()):
                bremse_geprueft = 0
            ungesichert += 1
    finally:
        if ungesichert:
            save()

    core.melde_unklare(unklar, gelesen, "Change.org (English)")
    # Register fortschreiben — mit derselben Positivkontrolle wie im deutschen
    # Zweig: verworfen wird nur, wenn dieser Lauf auch belegt hat, dass die
    # Sprachprüfung noch funktioniert (sonst vergiftet ein Seitenumbau den
    # Vorrat dauerhaft).
    verworfen = register()
    neue = lauf.neue_melden(store, ts, "englische Petition(en)")
    if fremdsprachig:
        log(f"  {fremdsprachig} übersprungen (nicht englisch verfasst).")
    # Einmal je Lauf, VOR dem Abschluss-Save — sonst fehlte der Befund im
    # _meta und damit im Dashboard. ⚠️⚠️ Ohne diesen Aufruf blieb die
    # Feldernte in `_TLS.felder` stehen und erschien beim nächsten Zweig, der
    # meldet (monitor.py läuft in EINEM Thread, geleert wird erst beim
    # Melden) — gemessen am 6.10.2026.
    core.felder_melden(BEKANNTE_FELDER)
    lauf.abschluss(PLATFORM_EN, save, neue, len(entdeckt), "Change.org English")


def check_en(fetcher):
    resp = fetcher.get(LOCATION_SITEMAP)
    if resp is None or not resp.ok:
        return False, "Ortsseiten-Sitemap nicht erreichbar"
    n = len(LOCATION_LOC_RE.findall(resp.text))
    return n >= 100, f"{n} Ortsseiten"


PLATFORM_EN = Platform(
    key="changeorg_en",
    # Wie der deutsche Zwilling: Land je Petition, ISO-Kürzel.
    country_scope="mehrere",
    openness=3,
    openness_wunsch="Die Ortsseiten sind server-gerendert und von der robots.txt "
                    "erlaubt — das ist der offene Teil. Weiterblättern führt aber "
                    "wieder über /api-proxy/, das gesperrt ist. Eine Pagination auf "
                    "demselben offenen Weg würde den Katalog vollständig erreichbar "
                    "machen.",
    openness_note="Mittel: die Ortsseiten /local/<stadt>--<state>--us sind "
                  "server-gerendert, von robots.txt erlaubt und sprachlich "
                  "sortenrein — anders als im deutschen Zweig braucht es "
                  "hier keine Wort-Heuristik. Weiterblättern ginge nur über "
                  "/api-proxy/, und das ist gesperrt.",
    openness_note_en="Moderate: the local pages /local/<city>--<state>--us are "
                     "server-rendered, permitted by robots.txt and "
                     "linguistically clean — unlike the German branch, no word "
                     "heuristics are needed here. Paging further would only "
                     "work through /api-proxy/, and that is blocked.",
    name="Change.org (English)",
    eyebrow="Change.org · englische Petitionen (Ortsseiten)",
    source_url="https://www.change.org/?lang=en-US",
    data_file=EN_DATA_FILE,
    nachpruef_staffel=EN_STAFFEL,
    html_file=EN_HTML_FILE,
    run=run_en,
    check=check_en,
    language="en",
)


if __name__ == "__main__":
    import monitor
    monitor.main()

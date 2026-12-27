#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# =============================================================================
#  openpetition_scraper.py  —  Plattform-Modul für OpenPetition (deutsch)
# =============================================================================
#
#  Scrapt die laufenden Petitionen von openpetition.de. Nutzt
#  petitions_core.py; Einstiegspunkt ist monitor.py.
#
#  QUELLEN (robots.txt ist großzügig: nur Verwaltungs-/Untertabs wie
#  /petition/unterzeichner/, /petition/kommentare/ sind gesperrt – die werden
#  hier nicht angefasst; Crawl-delay 1 s wird über REQUEST_DELAY eingehalten):
#    - https://www.openpetition.de/petitionen?seite=N   Liste (18 pro Seite,
#      ~90+ Seiten), Stopp sobald eine Seite keine neuen Slugs liefert
#    - https://www.openpetition.de/petition/online/<slug>   Detailseite
#
#  BESONDERHEITEN:
#  - Detailseiten sind vollständig server-gerendert – Stand, Ziel, Status,
#    Text stehen direkt im HTML (kein XHR nötig).
#  - .progress-box: "470.240 Unterschriften 94 % 500.000 für Sammelziel"
#    → Unterschriften + Sammelziel.
#  - Statusleiste: "Gestartet 28.08.2026 …" → Startdatum. ⚠️ Die GENAUIGKEIT
#    hängt am Alter der Petition, siehe STARTED_TAG_RE.
#  - .petition-description: Petitionstext; erste Zeile "Petition richtet
#    sich an: <Empfänger>" wird als Adressat extrahiert. Die "Begründung"
#    steht in einem weiteren .unfold-container-text direkt darunter.
#  - Starter*in: "Vielen Dank für Ihre Unterstützung, <Name>".
#  - Kategorie: Link /petitionen?category=<id> auf der Detailseite.
#  - VOLLBESTAND ist groß (~1.600 laufende Petitionen). Der Erst-Backfill
#    dauert entsprechend (Crawl-delay!); Folge-Läufe prüfen erst den Bestand
#    und scrapen dann nur Neues.
# =============================================================================

from __future__ import annotations

import datetime as _dt
import re
from pathlib import Path

from bs4 import BeautifulSoup

import i18n_helfer as i18n
import petitions_core as core
from petitions_core import Platform, log, now_iso, prog, sanitize_fragment

# ----------------------------------------------------------------------------
# Konfiguration
# ----------------------------------------------------------------------------
BASE_URL  = "https://www.openpetition.de"
LIST_URL  = f"{BASE_URL}/petitionen"
DATA_FILE = Path("openpetition_petitions.json")
HTML_FILE = Path("openpetition_petitions.html")

MAX_LIST_PAGES = 200            # Sicherheitslimit für die Paginierung

PETITION_HREF_RE = re.compile(r"/petition/online/([a-z0-9\-]+)")
# Eine Detailadresse hat unterhalb von /petition/online/ noch ein Wegstück.
# Maßstab für core.eigene_adresse.
DETAILADRESSE_RE = re.compile(
    r"^https://(www\.)?openpetition\.de/([a-z]{2}/)?petition/online/[^/?#]+", re.I)
# Suchmuster: findet den Kategorie-Link auf der Seite, auch in relativer Form.
CATEGORY_RE = re.compile(r"/petitionen\?category=(\d+)")
# Prüfmuster für die FERTIGE Adresse — am eigenen Host verankert. Ohne das
# übernähme ein Kategorie-Link mit absoluter fremder Adresse (jeder darf hier
# Text einstellen) diese fremde Adresse als unsere. Siehe core.eigener_link.
# ⚠️ Das Länderstück (/at/, /ch/, /it/, /be/, /es/, /lu/, /us/, /hr/, /au/) muss
# mit hinein: am Bestand gemessen (10.8.2026) tragen 267 von 1.903 echten
# Kategorieadressen eines. Ohne es hätte dieses Muster sie still verworfen —
# dieselbe Falle wie bei TARGET_RE in threefifty_scraper.py.
EIGENE_KATEGORIE_RE = re.compile(
    r"^https://(www\.)?openpetition\.de/([a-z]{2}/)?petitionen\?category=\d+", re.I)
# Das Länderstück AUS dem fertigen Kategorie-Link ziehen (siehe parse_detail).
# ⚠️ Am eigenen Host verankert, sonst könnte ein fremder Link ein Land setzen —
# EIGENE_KATEGORIE_RE hat den Link zwar schon geprüft, aber dieses Muster läuft
# über das Ergebnis und darf sich nicht darauf verlassen, dass das so bleibt.
LAND_IM_KATEGORIELINK_RE = re.compile(
    r"^https://(?:www\.)?openpetition\.de/([a-z]{2})/petitionen\?category=\d+", re.I)
# "470.240 Unterschriften" bzw. "500.000 für Sammelziel"
SIG_RE  = re.compile(r"([\d.]+)\s*Unterschrift", re.I)
GOAL_RE = re.compile(r"([\d.]+)\s*für Sammelziel", re.I)
# Die Statusleiste nennt das Startdatum in DREI Genauigkeiten, je nach Alter
# der Petition (29.8.2026 an echten Seiten abgelesen):
#     "Gestartet 28.08.2026"   frisch gestartet    → tagesgenau
#     "Gestartet Mai 2026"     einige Monate alt   → monatsgenau
#     "Gestartet 2024"         alt                 → nur das Jahr
# ⚠️⚠️ Bis zum 29.8.2026 kannte der Ausdruck NUR die mittlere Form — und das
# war kein bloßes Loch, sondern ein STILLER Ausfall genau am frischen Ende:
# die tagesgenauen (also die neuesten) Petitionen fielen heraus, das jüngste
# start_date im Bestand stand deshalb seit dem 1.5.2026 still, während der
# Lauf weiter neue Petitionen fand. Der Beweis kam aus dem Bestand selbst:
# Mai 2026 wuchs zwischen dem 9.8. und 29.8. von 84 auf 291 Sätze, weil
# Mai-Petitionen in dieser Zeit die Altersschwelle überschritten und von
# "28.05.2026" auf "Mai 2026" umsprangen.
# ⚠️ Wer hier etwas ändert, prüfe ALLE DREI Formen. Eine Stichprobe aus einer
# einzigen Altersklasse zeigt immer nur eine davon und sieht dabei heil aus.
STARTED_TAG_RE   = re.compile(r"Gestartet\s+(\d{1,2})\.(\d{1,2})\.(\d{4})")
STARTED_MONAT_RE = re.compile(r"Gestartet\s+([A-Za-zÄÖÜäöüß]+)\s+(\d{4})")
# Zustand der Sammlung in derselben Leiste. Am 26.12.2026 an 20 Detailseiten
# abgelesen: laufend immer „Sammlung noch 5 Tage"/„noch > 3 Monate"; beendet
# immer „Sammlung beendet", egal was folgt (Einreichung vorbereiten,
# Eingereicht, Dialog, Erfolg). Alles andere bleibt ohne Aussage.
SAMMLUNG_RE = re.compile(r"Sammlung\s+(noch|beendet)\b", re.I)
# Enddatum in der Listenkarte: title="Montag, 1. März 2027"
LANGDATUM_RE = re.compile(r"(\d{1,2})\.\s+([A-Za-zÄÖÜäöü]+)\s+(\d{4})")

# Widerspricht die Liste dem Bestand (nicht mehr gelistet, aber nicht als
# beendet bekannt, oder umgekehrt), entscheidet die Detailseite nach einem Tag
# statt erst nach bis zu 14. Je Lauf gedeckelt: am 26.12.2026 standen 1.607
# solcher Sätze an, rund 1,8 s je Abruf.
WIDERSPRUCH_STUNDEN = 24
WIDERSPRUCH_MAX = 300
# Zahlen aus der Liste höchstens einmal am Tag übernehmen: die Zeitreihe wird
# nie gekürzt, und der Pflegelauf kommt etwa alle vier Stunden vorbei.
LISTENZAHL_STUNDEN = 20

STARTER_RE = re.compile(r"Vielen Dank für Ihre Unterstützung,\s*(.+?)\s*$")
RECIPIENT_RE = re.compile(r"Petition richtet sich an:\s*(.+)", re.S)

# Meta-Namen, die wir GESEHEN und ENTSCHIEDEN haben. Was hier fehlt, meldet
# core.felder_melden() als „Neues Feld auf der Quellseite".
#
# ⚠️ Über NEUN echte Detailseiten abgelesen (30.8.2026), nicht über eine — und
# das Ergebnis ist ungewöhnlich sauber: alle zehn Namen standen auf allen neun
# Seiten, null Streuung. Damit ist jede künftige Ergänzung ein echtes Signal
# und kein Rauschen. (Zum Vergleich innn.it: dort trugen acht Seiten 31
# Schlüssel, aber nur 22 auf allen.)
#
# Genutzt werden davon og:description (summary), og:image, og:title und
# og:url; der Rest steht als bewusst verworfen dabei — Seitentechnik, keine
# Petitionsinhalte.
BEKANNTE_FELDER = {
    "description", "keywords", "msapplication-TileColor",
    "og:description", "og:image", "og:site_name", "og:title",
    "robots", "theme-color", "viewport",
}

GERMAN_MONTHS = {"januar": 1, "februar": 2, "märz": 3, "april": 4, "mai": 5,
                 "juni": 6, "juli": 7, "august": 8, "september": 9,
                 "oktober": 10, "november": 11, "dezember": 12}

FETCH_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (X11; Linux x86_64; rv:128.0) "
                   "Gecko/20100101 Firefox/128.0"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "de-DE,de;q=0.9",
}


# ----------------------------------------------------------------------------
# Entdeckung der Petitionen
# ----------------------------------------------------------------------------
def _listenkarten(html: str) -> dict[str, dict]:
    """{slug: {signatures, deadline}} aus den Karten einer Listenseite.

    ⚠️ „über Partner" gehört dazu: die Detailseite zeigt die SUMME (436.590
    + 40.952 = 477.542). Am 26.12.2026 an neun Petitionen gleichzeitig
    verglichen, 9 von 9 gleich. Steht ein Zusatz da, den wir nicht kennen,
    bleibt die Zahl weg — sonst spränge die Zeitreihe hin und her."""
    karten: dict[str, dict] = {}
    for karte in BeautifulSoup(html, "html.parser").select(
            ".module-petition-summary"):
        link = karte.find("a", href=PETITION_HREF_RE)
        links = karte.select_one(".box-bottom-left")
        if not link or not links:
            continue
        daten: dict = {}
        zahl = links.find("strong")
        zahl = zahl.get_text(strip=True) if zahl else ""
        rest = links.find("span")
        zusatz = rest.get_text(" ", strip=True) if rest else ""
        if re.fullmatch(r"\d{1,3}(\.\d{3})*", zahl):
            partner = re.fullmatch(r"\(\+\s*(\d{1,3}(?:\.\d{3})*)\)", zusatz)
            if partner and "Partner" in (rest.get("title") or ""):
                daten["signatures"] = _num(zahl) + _num(partner.group(1))
            elif re.fullmatch(r"Unterschrift(en)?", zusatz):
                daten["signatures"] = _num(zahl)
        rechts = karte.select_one(".box-bottom-right")
        # Laufend: „64 Tage verbleibend" oder „letzter Tag"; die Liste der
        # Erfolge nennt an derselben Stelle ein „beendet".
        if rechts and "beendet" not in rechts.get_text(" ", strip=True):
            ende = rechts.find(title=LANGDATUM_RE)
            m = LANGDATUM_RE.search(ende["title"]) if ende else None
            monat = GERMAN_MONTHS.get(m.group(2).lower()) if m else None
            if monat:
                try:
                    daten["deadline"] = _dt.date(
                        int(m.group(3)), monat, int(m.group(1))).isoformat()
                except ValueError:
                    pass
        karten[PETITION_HREF_RE.search(link["href"]).group(1)] = daten
    return karten


def discover_slugs(fetcher: core.Fetcher) -> dict[str, dict]:
    """{slug: Kartendaten} aus der paginierten Gesamtliste. Stoppt, sobald eine Seite
    keine NEUEN Slugs mehr liefert (Seiten dahinter wiederholen Seite 1)."""
    found: dict[str, dict] = {}
    prog(phase="discover", current=0, total=0, message="Sammle Petitionen …")

    # ⚠️ Ein Abruf = eine Listenseite; wie viele es werden, entscheidet die
    # Abbruchbedingung unten erst zur Laufzeit → beim Abrufen hochzählen.
    # ⚠️⚠️ Nutzseite = HTTP 200, nicht `resp.ok` (jedes status < 400, also
    # auch die 202 einer Bot-Challenge) — siehe core.entdeckung.
    abrufe = 0
    nutzseiten = 0
    page = 1
    while page <= MAX_LIST_PAGES:
        url = LIST_URL if page == 1 else f"{LIST_URL}?seite={page}"
        resp = fetcher.get(url)
        abrufe += 1
        nutzseiten += 1 if resp is not None and resp.status_code == 200 else 0
        if resp is None or not resp.ok:
            break
        added = 0
        karten = _listenkarten(resp.text)
        # Entdeckt wird weiter über die Links: ein Umbau der Karten kostet dann
        # nur Zahl und Enddatum, nicht die Petition.
        for m in PETITION_HREF_RE.finditer(resp.text):
            slug = m.group(1)
            if slug not in found:
                found[slug] = karten.get(slug, {})
                added += 1
        if added == 0:
            break
        prog(current=page, total=0,
             message=f"Listenseite {page} · {len(found)} Petitionen bisher")
        page += 1

    log(f"Liste: {len(found)} Petitionen auf {page - 1} Seiten.")
    # Die Abbruchbedingung oben (added == 0) ist bequem und zugleich die
    # Schwachstelle: liefert die Paginierung nach wenigen Seiten nur noch
    # Wiederholungen, endet der Lauf ORDENTLICH – mit einem Bruchteil des
    # Bestands und ohne Fehler. Das sieht von außen aus wie ein gesunder Lauf.
    # Schwelle gemessen am 8.8.2026: 1.658 Petitionen auf 93 Seiten, also rund
    # 18 je Seite. 100 liegt bei etwa fünf Seiten — ein früher Abbruch fällt
    # damit auf, während der echte Bestand (die größte deutsche Plattform)
    # dieser Schwelle nie auch nur nahe kommt.
    core.entdeckung("Paginierte Gesamtliste", len(found), erwartet_min=100,
                    name_en="paginated full list",
                    abrufe=abrufe, abrufe_ok=nutzseiten)
    mit_zahl = sum("signatures" in d for d in found.values())
    if found and mit_zahl < len(found) * 0.5:
        core.befund("warnung", "openPetition: Listenkarten unlesbar",
                    f"Nur {mit_zahl} von {len(found)} Karten mit lesbarer "
                    f"Unterschriftenzahl. Die Zahlen kommen jetzt allein von den "
                    f"Detailseiten; _listenkarten() prüfen.",
                    thema_en="openPetition: list cards unreadable",
                    text_en=f"Only {mit_zahl} of {len(found)} cards have a "
                            f"readable count; check _listenkarten().")
    return found


# ----------------------------------------------------------------------------
# Detailseite parsen
# ----------------------------------------------------------------------------
def _meta(soup: BeautifulSoup, prop: str) -> str | None:
    tag = (soup.find("meta", property=prop)
           or soup.find("meta", attrs={"name": prop}))
    if tag and tag.get("content"):
        return tag["content"].strip()
    return None


def _num(s: str) -> int:
    return int(re.sub(r"\D", "", s) or 0)


def _startdatum(text: str) -> str | None:
    """ISO-Startdatum aus dem Text der Statusleiste – oder None.

    Nimmt die genaueste Form, die dasteht (siehe STARTED_TAG_RE). Die
    monatsgenaue Form füllt den Tag mit 01 auf; das tat sie schon immer und
    steht so auch im Bestand.

    ⚠️ Die JAHRESform bleibt bewusst unbeantwortet. Ein "Gestartet 2024" auf
    2024-01-01 zu runden erfände einen Monat, der bis zu elf Monate daneben
    liegt — und die App zeigt den Wert tagesgenau an ("Start: 2024-01-01").
    Ein fehlender Wert ist sichtbar, ein erfundener nicht.
    """
    m = STARTED_TAG_RE.search(text)
    if m:
        tag, monat, jahr = (int(g) for g in m.groups())
        try:
            return _dt.date(jahr, monat, tag).isoformat()
        except ValueError:      # 31.02. o. ä. – lieber nichts als Unsinn
            return None
    m = STARTED_MONAT_RE.search(text)
    if m and m.group(1).lower() in GERMAN_MONTHS:
        return (f"{int(m.group(2)):04d}-"
                f"{GERMAN_MONTHS[m.group(1).lower()]:02d}-01")
    return None


# Die Zwischenüberschrift über .petition-reason steht NICHT im Fragment, wir
# setzen sie selbst — sie muss deshalb der Sprache des Textes folgen. Der
# Wortlaut ist nicht erfunden, sondern von der Seite abgelesen: die englische
# Fassung überschreibt den Abschnitt mit „Reason" (8.8.2026 geprüft an
# /petition/online/strengthening-democracy-citizen-veto-right-…).
BEGRUENDUNG_UEBERSCHRIFT = {"de": "Begründung", "en": "Reason"}


def parse_detail(html: str, url: str, lang: str = "de") -> dict:
    soup = BeautifulSoup(html, "html.parser")
    # Feldraum dieser Quelle sind die META-TAGS: openPetition liest seine
    # Kurzbeschreibung, das Bild und die kanonische Adresse daraus, und ein
    # neues og:-Feld ist eine echte Änderung der Seitenvorlage.
    # ⚠️ Es gibt hier KEINE Label-Wert-Tabelle wie bei europarl und kein
    # JSON-Objekt wie bei innn.it — am 30.8.2026 gemessen: weder JSON-LD noch
    # __NEXT_DATA__. Die Meta-Namen sind der einzige abzählbare Raum, und ein
    # kleiner: zwei Detailseiten trugen exakt dieselben zehn.
    core.felder_gesehen((m.get("property") or m.get("name") or "").strip()
                        for m in soup.find_all("meta"))
    rec: dict = {}

    h1 = soup.find("h1")
    rec["title"] = (h1.get_text(" ", strip=True) if h1
                    else (_meta(soup, "og:title") or "").removesuffix(
                        " - Online-Petition") or None)
    rec["summary"] = _meta(soup, "og:description")
    rec["image_url"] = _meta(soup, "og:image")
    # Nur eine echte Petitionsseite darf die angefragte Adresse ersetzen —
    # siehe core.eigene_adresse. Dieselbe ungeprüfte Übernahme hat bei WeAct
    # und bei Avaaz je einen Schwung Phantomsätze mit gemeinsamer Adresse
    # erzeugt. OpenPetition antwortet heute sauber mit 404 (8.8.2026
    # gemessen), der Riegel ist hier Vorsorge.
    canon = soup.find("link", rel="canonical")
    rec["url"] = core.eigene_adresse(
        (canon.get("href") if canon else None) or _meta(soup, "og:url"), url,
        DETAILADRESSE_RE)

    # Adressat aus der "richtet sich an:"-Zeile.
    node = soup.find(string=re.compile(r"Petition richtet sich an:"))
    if node:
        host = node.find_parent(["p", "div", "span"])
        m = RECIPIENT_RE.search(host.get_text(" ", strip=True)) if host else None
        if m:
            rec["recipient"] = m.group(1).strip()[:300] or None

    # Petitionstext + Begründung: .petition-description und .petition-reason
    # (mit <h4>Begründung</h4> dazwischen); Adressat-Zeile entfernen.
    parts = []
    desc = soup.select_one(".petition-description")
    if desc:
        for p in desc.find_all("p"):
            if "richtet sich an" in p.get_text():
                p.decompose()
                break
        parts.append(sanitize_fragment(desc, BASE_URL))
    reason = soup.select_one(".petition-reason")
    if reason:
        parts.append("<h3>" + BEGRUENDUNG_UEBERSCHRIFT.get(
            lang, BEGRUENDUNG_UEBERSCHRIFT["de"]) + "</h3>")
        parts.append(sanitize_fragment(reason, BASE_URL))
    rec["description_full"] = "\n".join(p for p in parts if p) or None

    # Starter*in aus der Initiator-Box unter der Überschrift.
    ib = soup.select_one(".initiator-information-box")
    if ib:
        rec["started_by"] = ib.get_text(" ", strip=True)[:200] or None

    # Kategorie über den category-Link der Detailseite.
    cat_link = soup.find("a", href=CATEGORY_RE)
    if cat_link:
        name = cat_link.get_text(" ", strip=True)
        if name:
            rec["category"] = name
            # Der Name ist bloßer Text und wird beim Anzeigen maskiert; die
            # ADRESSE wird angeklickt und muss deshalb die unsere sein.
            rec["category_url"] = core.eigener_link(
                cat_link.get("href"), BASE_URL, EIGENE_KATEGORIE_RE)

    # ---- Land (4.9.2026) ----------------------------------------------------
    # ⚠️ Die Petitionsadresse taugt dafür NICHT: sie heißt immer
    # /petition/online/<slug>, ohne Länderstück. Genau daran ist die frühere
    # Einschätzung „bei openPetition ist das Land nicht ableitbar" hängen
    # geblieben. Der KATEGORIE-Link trägt es dagegen sehr wohl: openPetition
    # rendert ihn länderbezogen, /at/petitionen?category=N für österreichische
    # Petitionen.
    #
    # Am 4.9.2026 über alle 1.903 Sätze des Bestands gemessen:
    #   AT 181 · CH 76 · IT 3 · BE 2 · HR/ES/LU/US/AU je 1 · ohne Stück 1.636
    #
    # Der Rückfall „kein Länderstück ⇒ DE" ist FALSIFIZIEREND geprüft, nicht
    # bloß plausibel: ein Detektor für eindeutig österreichische bzw.
    # schweizerische Adressaten schlägt in den Kontrollgruppen an (92/181 bzw.
    # 52/76, dabei je NULL Treffer der anderen Seite), in den 1.636 dagegen nur
    # bei 8 Sätzen = 0,49 % — und die sind bei Einzelsicht sämtlich Fehlalarme
    # (Wort „Österreich" im Fließtext einer Bundestagspetition; „Bundesversamm-
    # lung", die es in Deutschland auch gibt). Belegt an den Adressaten:
    # /at/ → ÖGK, Wiener Gemeinderat; /ch/ → Kanton Bern; ohne → Bundestag.
    #
    # Kostet NULL zusätzliche Abrufe: der Link steht auf der Seite, die wir
    # ohnehin schon geholt haben.
    land = LAND_IM_KATEGORIELINK_RE.search(rec.get("category_url") or "")
    rec["country"] = land.group(1).upper() if land else "DE"

    # Unterschriften + Sammelziel aus der Fortschrittsbox.
    box = soup.select_one(".progress-box")
    if box:
        text = box.get_text(" ", strip=True)
        m = SIG_RE.search(text)
        if m:
            rec["signatures"] = _num(m.group(1))
        m = GOAL_RE.search(text)
        if m:
            rec["goal"] = _num(m.group(1))

    # Startdatum aus der Statusleiste (Genauigkeit je nach Alter, s. o.).
    # Nur bei Erfolg setzen: upsert() überginge ein None zwar ohnehin, aber so
    # trägt auch die Übersetzungsfassung keinen leeren Schlüssel.
    bar = soup.select_one(".module-petition-status-bar")
    if bar:
        leiste = bar.get_text(" ", strip=True)
        datum = _startdatum(leiste)
        if datum:
            rec["start_date"] = datum
        sammlung = SAMMLUNG_RE.search(leiste)
        if sammlung:
            rec["closed"] = sammlung.group(1).lower() == "beendet"
    return rec


# ---------------------------------------------------------------------------
# SPRACHFASSUNGEN
#
# OpenPetition ist von allen elf Plattformen der sauberste Fall: die Seite
# nennt ihre Übersetzungen SELBST, in einem Block „module-petition-translations":
#
#   <h4>Diese Petition wurde in folgende Sprachen übersetzt</h4>
#   <a href="/petition/online/strengthening-democracy-citizen-veto-right-…"
#      title="Petition auf Englisch anzeigen">Englisch</a>
#
# Der Block steht in dem HTML, das dieser Scraper OHNEHIN holt — die Erkennung
# kostet also keinen einzigen Zusatzabruf, nur das Nachladen der Übersetzung
# selbst. Am 8.8.2026 an einer Stichprobe von 40 laufenden Petitionen gemessen:
# 5 mit Übersetzung (~12,5 %), darunter auch Russisch, Türkisch, Arabisch,
# Ukrainisch und Spanisch — nicht nur Englisch.
#
# ⚠️ Die übersetzte Fassung hat einen EIGENEN Slug und ist damit eine eigene
# Adresse. Sie kann deshalb auch eigenständig entdeckt werden und als zweiter
# Satz im Bestand landen; genau dafür trägt der Datensatz `campaign_id` (den
# deutschen Slug), damit publish._uebersetzungen_verknuepfen() die beiden
# hinterher als Übersetzung ausweist statt als „ähnlich".
#
# ⚠️ Ein `?language=en_GB.utf8` bewirkt NICHTS (Antwort byte-identisch); der
# Accept-Language-Kopf schaltet nur die OBERFLÄCHE um, nicht den Petitionstext.
# Der Link im Block ist der einzige Weg.
TRANSLATIONS_BLOCK_RE = re.compile(
    r'module-petition-translations(.{0,1200}?)</(?:div|section)>', re.S | re.I)
TRANSLATION_LINK_RE = re.compile(
    r'<a[^>]+href="(/petition/online/[^"]+)"[^>]*title="[^"]*auf\s+'
    r'([^"]+?)\s+anzeigen"', re.I)
# Sprachname im title-Attribut → Sprachcode. Bewusst nur die, die wir in der
# App auch anzeigen können; alles andere wird erkannt, aber nicht geladen.
SPRACHNAME_ZU_CODE = {"englisch": "en"}


def _uebersetzungen_finden(html: str) -> dict[str, str]:
    """{sprachcode: slug} aus dem Übersetzungsblock der Seite."""
    block = TRANSLATIONS_BLOCK_RE.search(html)
    if not block:
        return {}
    gefunden: dict[str, str] = {}
    for pfad, sprachname in TRANSLATION_LINK_RE.findall(block.group(1)):
        code = SPRACHNAME_ZU_CODE.get(sprachname.strip().lower())
        if not code or code in gefunden:
            continue
        gefunden[code] = pfad.rsplit("/", 1)[-1]
    return gefunden


def _kampagne(slug: str, verlinkt: dict[str, str]) -> str:
    """Kennung, die von JEDER Sprachfassung aus gleich ausfällt.

    ⚠️ Der eigene Slug allein taugt NICHT. Die übersetzte Fassung liegt unter
    einer eigenen Adresse und kann über die Listenseite eigenständig entdeckt
    werden — dann stünden zwei Sätze im Bestand, der deutsche mit
    „openpetition:demokratie-staerken-…", der englische mit
    „openpetition:strengthening-democracy-…". Verschiedene Kennungen, keine
    Verknüpfung: genau die Lücke, die diese Funktion schließt.

    Weil der Block BEIDSEITIG verlinkt (am 8.8.2026 nachgeprüft: die englische
    Seite verweist zurück auf den deutschen Slug), kennt jede Seite dieselbe
    Menge {eigener Slug} ∪ {verlinkte Slugs}. Der alphabetisch kleinste daraus
    ist von beiden Seiten aus derselbe — ohne dass eine Seite wissen müsste,
    welche das Original ist."""
    alle = {slug} | set(verlinkt.values())
    return f"openpetition:{min(alle)}"


def _fremdsprachen_holen(fetcher: core.Fetcher, rec: dict, slug: str,
                         html: str) -> None:
    """Übersetzungen laut Seitenblock nachladen und an `rec` hängen."""
    # Fremdsprachen sind abschaltbar (siehe i18n_helfer) — der
    # Tageslauf verzichtet darauf, ein eigener Lauf holt sie nach.
    if not i18n.aktiv():
        return
    i18n.setze_hauptsprache(rec, "de")
    verlinkt = _uebersetzungen_finden(html)
    rec["campaign_id"] = _kampagne(slug, verlinkt)
    for lang in ("en",):
        fremd_slug = verlinkt.get(lang)
        if not fremd_slug:
            # Der Block ist da oder nicht — fehlt der Sprachlink, hat
            # OpenPetition für diese Petition keine solche Übersetzung. Das ist
            # eine Aussage der Quelle, kein gescheiterter Abruf.
            i18n.setze_sprachfassung(rec, lang, "fehlt")
            continue
        url = f"{BASE_URL}/petition/online/{fremd_slug}"
        resp = fetcher.get(url)
        if resp is None or not resp.ok:
            i18n.setze_sprachfassung(
                rec, lang,
                "fehlt" if resp is not None
                and resp.status_code in (404, 410) else "ungeklärt")
            continue
        fremd = parse_detail(resp.text, url, lang)
        if (fremd.get("title") or "").strip():
            i18n.setze_sprachfassung(rec, lang, "vorhanden", fremd)
        else:
            i18n.setze_sprachfassung(rec, lang, "ungeklärt")


def scrape_petition(fetcher: core.Fetcher, slug: str) -> tuple[str, dict | None]:
    """(status, record) – status: online | offline | error."""
    url = f"{BASE_URL}/petition/online/{slug}"
    resp = fetcher.get(url)
    if resp is None:
        return "error", None
    if resp.status_code in (404, 410):
        return "offline", None
    if not resp.ok:
        return "error", None
    rec = parse_detail(resp.text, url)
    _fremdsprachen_holen(fetcher, rec, slug, resp.text)
    return "online", rec


def _vorzuziehen(store: dict, gelistet: dict, args) -> set[str]:
    """Sätze, bei denen Liste und Bestand uneins sind → Detailseite früher
    fragen, höchstens WIDERSPRUCH_MAX, die am längsten ungeprüften zuerst.

    Die Reihenfolge ist der Punkt: laufende, die dauerhaft in der Liste fehlen,
    sind nach 24 h wieder fällig und nähmen sonst den beendeten den Platz weg.
    ⚠️ „nicht gelistet" ist nur der ANLASS, nie die Aussage: eine Listenseite
    kann fehlen."""
    if not gelistet:
        return set()
    stunden = min(WIDERSPRUCH_STUNDEN,
                  args.min_interval_hours or WIDERSPRUCH_STUNDEN)
    faellig = [s for s, r in store.items()
               if r.get("status") != "offline"
               and (s in gelistet) == bool(r.get("closed"))
               and core.skip_recent(r, args)
               and not core.skip_recent(r, args, hours=stunden)]
    faellig.sort(key=lambda s: str(store[s].get("last_checked") or ""))
    return set(faellig[:WIDERSPRUCH_MAX])


def _mit_bestand_abgleichen(alt: dict | None, rec: dict | None,
                            karte: dict | None = None, ts: str = "") -> None:
    """Vor dem upsert: was die neue Seite SCHLECHTER weiß, nicht übernehmen.

    · Startdatum: nach einigen Monaten nennt die Quelle nur noch den Monat,
      wir füllen mit 01 auf. In 18 Tagen verloren so 141 Sätze ihren Tag
      (11.9. → 1.9.). Steht im Bestand ein Tag desselben Monats, bleibt er.
    · Enddatum: ein Datum in der Zukunft an einer beendeten Sammlung ist
      falsch (vorzeitig beendet); die App zeigte sonst „beendet 1.3.2027".
    · Messpunkt: hat die Liste in DIESEM Lauf schon einen gesetzt und nennt die
      Detailseite eine andere Zahl, gilt ihre – nicht zwei zur selben Zeit."""
    if rec is None:
        return
    reihe = (alt or {}).get("signatures_history") or []
    if (rec.get("signatures") is not None and reihe
            and reihe[-1].get("checked_at") == ts
            and reihe[-1].get("count") != rec["signatures"]):
        reihe.pop()
    if karte and karte.get("deadline"):
        rec["deadline"] = karte["deadline"]
    vorher = str((alt or {}).get("start_date") or "")
    neu = str(rec.get("start_date") or "")
    if len(vorher) == 10 and neu.endswith("-01") and vorher[:7] == neu[:7]:
        rec["start_date"] = vorher
    if rec.get("closed"):
        heute = _dt.date.today().isoformat()
        if str(rec.get("deadline") or "") > heute:
            del rec["deadline"]
        if alt and str(alt.get("deadline") or "") > heute:
            del alt["deadline"]


def _liste_uebernehmen(store: dict, gelistet: dict[str, dict], ts: str) -> int:
    """Unterschriften und Enddatum aus der Liste in bekannte Sätze schreiben.

    ⚠️⚠️ `last_checked` bleibt unberührt: skip_recent ließe sonst die
    Detailseite aus, und nur sie weiß, ob die Sammlung beendet ist (derselbe
    Fehler hielt beim Bundestag beendete Petitionen offen). Deshalb auch kein
    upsert. Beendete und verschwundene Sätze entscheidet allein die
    Detailseite. Gibt die Zahl neuer Messpunkte zurück."""
    jetzt = _dt.datetime.fromisoformat(ts)
    neu = 0
    for slug, karte in gelistet.items():
        rec = store.get(slug)
        if (not isinstance(rec, dict) or rec.get("closed")
                or rec.get("status") == "offline"):
            continue
        if karte.get("deadline"):
            rec["deadline"] = karte["deadline"]
        zahl = karte.get("signatures")
        if zahl is None or zahl == rec.get("signatures"):
            continue
        reihe = rec.setdefault("signatures_history", [])
        try:
            alter = jetzt - _dt.datetime.fromisoformat(reihe[-1]["checked_at"])
        except (IndexError, KeyError, TypeError, ValueError):
            alter = None
        if alter is not None and alter < _dt.timedelta(hours=LISTENZAHL_STUNDEN):
            continue
        rec["signatures"] = zahl
        reihe.append({"checked_at": ts, "count": zahl})
        neu += 1
    return neu


# ----------------------------------------------------------------------------
# Ablauf eines Laufs
# ----------------------------------------------------------------------------
def run(args) -> None:
    store = core.load_store(DATA_FILE)
    fetcher = core.Fetcher(delay=args.delay, headers=FETCH_HEADERS)
    ts = now_iso()

    def save(quiet=True, **extra):
        core.save_store(store, DATA_FILE, extra_meta=extra, quiet=quiet)

    known_slugs = list(store.keys())

    # Die Liste zuerst (26.12.2026): sie liefert Zahlen und Enddaten aller
    # laufenden Petitionen und zeigt, welche Sätze die Nachprüfung vorzieht.
    log("Sammle Petitions-Slugs aus der Gesamtliste …")
    discovered = discover_slugs(fetcher)
    # Überlebt jeden Abbruch (s. save_store: _TLS.lauf_meta, 24.8.2026).
    # Seit 19.9.2026 die MENGE statt nur ihrer Anzahl — daraus rechnet
    # save_store die Bilanz (s. core.entdeckt_setzen).
    core.entdeckt_setzen(discovered)
    if not args.limit:
        log(f"{_liste_uebernehmen(store, discovered, ts)} neue "
            f"Unterschriftenstände aus der Liste übernommen.")
        save()

    if known_slugs and not args.no_recheck and not args.limit:
        log(f"Prüfe {len(known_slugs)} bekannte Petition(en) …")
        prog(phase="check-known", current=0, total=len(known_slugs),
             message="Prüfe bekannte Petitionen …")
        frueher = _vorzuziehen(store, discovered, args)
        for k, slug in enumerate(known_slugs, 1):
            prog(current=k, total=len(known_slugs), message=slug)
            alt = store.get(slug)
            if core.skip_recent(alt, args) and (
                    slug not in frueher or core.budget_erschoepft()):
                continue
            status, rec = scrape_petition(fetcher, slug)
            if status == "error":
                continue
            _mit_bestand_abgleichen(alt, rec, discovered.get(slug), ts)
            core.upsert(store, slug, rec or {}, {}, status, ts,
                        f"{BASE_URL}/petition/online/{slug}")
            save()
            if status == "offline":
                log(f"  OFFLINE: {slug}")
    elif args.no_recheck:
        log("Prüfung bekannter Petitionen übersprungen (--no-recheck).")

    known_set = set(known_slugs)
    new_slugs = [s for s in discovered if s not in known_set]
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
            log("  übersprungen (Fehler) – Datensatz bleibt unverändert.")
            continue
        _mit_bestand_abgleichen(None, rec, discovered[slug])
        core.upsert(store, slug, rec or {}, {}, status, ts,
                    f"{BASE_URL}/petition/online/{slug}")
        save()

    # Einmal je Lauf, VOR dem Abschluss-Save — sonst fehlte der Befund im _meta
    # und damit im Dashboard.
    core.felder_melden(BEKANNTE_FELDER)

    new_petitions = [s for s, r in store.items() if r.get("first_seen") == ts]
    if new_petitions:
        log(f"NEU: {len(new_petitions)} neue Petition(en) in diesem Lauf.")
    else:
        log("Keine neuen Petitionen seit dem letzten Lauf gefunden.")

    prog(message="Speichere & baue HTML …")
    save(quiet=False, new_petitions_last_run=new_petitions,
         available=len(discovered))
    core.write_list_html(PLATFORM)
    log("Fertig (OpenPetition).")


def check(fetcher):
    return core.check_source(fetcher, LIST_URL + "?seite=1", PETITION_HREF_RE, 5,
                             "Petitionen")

PLATFORM = Platform(
    key="openpetition",
    # ⚠️ „mehrere" beschreibt die QUELLE, nicht unseren Bestand: die Länderpfade
    # /at/ /ch/ /it/ /be/ /es/ /lu/ /us/ /hr/ /au/ gibt es (Kommentar oben bei
    # DETAILADRESSE_RE), aber alle 1.903 Sätze bei uns stehen unter /petition/,
    # ohne Kürzel. Das Land ist aus unseren Daten NICHT ableitbar; es bräuchte
    # eine eigene Entdeckung je Länderliste. Bis dahin bleibt `countries` im
    # Manifest leer — und ein leeres `countries` darf die Plattform NICHT
    # ausblenden, sonst verschwindet sie, weil uns Daten fehlen.
    country_scope="mehrere",
    openness=5,
    openness_wunsch="Liste ohne Anmeldung und ohne JavaScript, mit Pagination; "
                    "Unterschriftenstand, Ziel, Status und Volltext stehen im "
                    "ausgelieferten HTML. Die robots.txt erlaubt großzügig und nennt "
                    "eine Sitemap. Das Startdatum steht je nach Alter tages-, monats- "
                    "oder jahresgenau — wer es ausliest, muss alle drei Formen kennen.",
    openness_note="Vorbildlich: vollständige öffentliche Liste (~1.600, paginiert), "
                  "alles server-gerendert (Stand, Ziel, Status, Volltext), "
                  "großzügige robots.txt mit Sitemap.",
    openness_note_en="Exemplary: complete public listing (~1,600, paginated), "
                     "everything server-rendered (count, target, status, full "
                     "text), generous robots.txt with sitemap.",
    name="OpenPetition",
    eyebrow="OpenPetition · laufende Petitionen (deutsch)",
    source_url="https://www.openpetition.de/petitionen",
    data_file=DATA_FILE,
    html_file=HTML_FILE,
    run=run,
    check=check,
)


if __name__ == "__main__":
    import monitor
    monitor.main()

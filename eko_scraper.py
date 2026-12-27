#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# =============================================================================
#  eko_scraper.py  —  Plattform-Modul für Eko (ehem. SumOfUs), deutsch
# =============================================================================
#
#  Scrapt die deutschen Kampagnen von eko.org (Aktions-Host actions.eko.org,
#  Champaign-Plattform). Nutzt petitions_core.py; Einstieg monitor.py.
#
#  QUELLEN (robots.txt: eko.org sperrt /admin/ + /api/, actions.eko.org nur
#  /a/*/follow-up – die Aktionsseiten selbst sind frei):
#    - https://eko.org/de/campaigns              kuratierte deutsche Liste
#    - https://actions.eko.org/a/<slug>          Detailseite
#
#  BOT-SCHUTZ: ZWEI HOSTS, und der ID-Weg ist BEWUSST VERWORFEN
#  ---------------------------------------------------------------------------
#  Ekō zieht von Champaign auf eine Vercel-Anwendung um. Dabei sind zwei Hosts
#  im Spiel, die sich nur durch ein "s" unterscheiden:
#    - actions.eko.org  (PLURAL)   altes Champaign, nginx, robots.txt lesbar
#    - action.eko.org   (SINGULAR) neu, Vercel, "Security Checkpoint" (HTTP 429)
#
#  Gemessen am 8.8.2026, dieselbe Aktion im selben Moment:
#    /a/osceola-gegen-nestle  → 301 auf action.eko.org//a/…  → 429 Checkpoint
#    /a/3204                  → 200 auf actions.eko.org, echter Inhalt
#    action.eko.org/a/3204    → 429  ← ENTSCHEIDEND
#
#  Die letzte Zeile ist der Grund, warum die numerische ID hier NICHT benutzt
#  wird. Auf dem neuen Host ist auch sie gesperrt: Ekō schützt den INHALT, nicht
#  die Schreibweise der URL. Dass die Zahlform auf dem Altsystem noch antwortet,
#  ist ein Rest der unfertigen Migration (die Weiterleitung baut sogar einen
#  doppelten Schrägstrich "//a/"). Sie zu benutzen wäre eine Umgehung des
#  Bot-Schutzes – der Kodex im README ("Fairness beim Scrapen") sagt dessen
#  Einhaltung ausdrücklich zu. Nutzerentscheidung vom 8.8.2026: verwerfen.
#
#  Stattdessen: bei 429 bleibt der Bestand stehen und neue Aktionen werden aus
#  der Kampagnenkarte der deutschen Übersicht übernommen (record_from_card) –
#  mit Titel, Kurztext und Bild, ohne Unterschriftenstand und Volltext.
#
#  ⚠️ BEOBACHTEN: Ist die Migration abgeschlossen, fällt der ID-Weg ohnehin weg.
#  Antwortet actions.eko.org/a/<slug> wieder direkt mit 200, kann der normale
#  Detailabruf zurück – dann diesen Block hier mit aufräumen.
#
#  BESONDERHEITEN:
#  - Es existiert eine Gesamt-Sitemap (actions.eko.org/sitemap/prosecco.txt,
#    ~8.000 URLs), aber OHNE Sprachkennung – alle Sprachen gemischt. Die
#    Discovery nutzt deshalb die kuratierte deutsche Kampagnenliste;
#    Detailseiten werden zusätzlich per <html lang="de"> verifiziert
#    (andere Sprachen → "skip").
#  - Stand/Ziel stehen als eingebettetes Plugin-JSON im HTML:
#    "type":"ActionsThermometer" … "signatures":"128.011","goal_k":"150k"
#    (Zahl deutsch formatiert, Ziel als "<N>k").
#  - Reine Spenden-Kampagnen (nur DonationsThermometer, kein Unterschriften-
#    Thermometer) werden übersprungen – die Tabelle ist unterschriften-
#    zentriert.
#  - Startdatum ≈ frühestes "created_at" im Plugin-JSON.
# =============================================================================

from __future__ import annotations

import json
import re
from pathlib import Path

from bs4 import BeautifulSoup

import i18n_helfer as i18n
import petitions_core as core
from petitions_core import Platform, log, now_iso, prog, sanitize_fragment

# ----------------------------------------------------------------------------
# Konfiguration
# ----------------------------------------------------------------------------
WWW_URL   = "https://eko.org"
BASE_URL  = "https://actions.eko.org"
DATA_FILE = Path("eko_petitions.json")
HTML_FILE = Path("eko_petitions.html")

ACTION_HREF_RE = re.compile(r'https://actions?\.eko\.org/a/([a-z0-9\-]+)')
NON_ACTION_SLUGS = {"donate", "spende"}

# Kampagnenkarten der Übersicht: <div data-block="campaign-card"> mit Bild
# (alt = Titel), Kurztext, und CTA-Link auf /a/<slug>. Aus ihnen wird ein
# Datensatz gebaut, wenn die Detailseite nicht erreichbar ist (siehe unten).
CARD_SEL = 'div[data-block="campaign-card"]'

# Sprach-Heuristik für Karten: die deutsche Übersicht listet auch globale
# (englische) Kampagnen. Ohne Detailseite (die <html lang> liefert) entscheiden
# Funktionswörter – die sind sprachtypisch und robust gegen kaputte Umlaute.
_DE_WORDS = re.compile(
    r"\b(und|oder|der|die|das|den|dem|des|ein|eine|einen|f[uü]r|gegen|nicht|"
    r"kein|keine|wir|sie|ist|sind|werden|wird|jetzt|auf|von|vom|mit|zum|zur|"
    r"dass|muss|soll|sollen|schon|mehr|unsere|unser|ihre|beim|durch)\b", re.I)
_EN_WORDS = re.compile(
    r"\b(the|and|for|with|our|your|this|that|are|from|now|stop|tell|they|"
    r"their|has|have|will|must|need|before|about|into|over|been|being)\b", re.I)

DE_LIST_URL = f"{WWW_URL}/de/campaigns"
DE_MAX_SEITEN = 30          # Deckel gegen Endlosschleife (heute 5 Seiten)

# Aktionsadressen im JSON des Kopfmenüs (s. _menue_aktionen).
MENUE_URL_RE = re.compile(
    r'"url":"https://actions?\.eko\.org/a/([a-z0-9\-]+)(?=["?#/])')

# NUR NOCH ERSATZWEG, falls das Blättern ausfällt (s. discover_slugs).
# Die Kampagnen-Suche (eko.org/de/campaigns?query=…) ist serverseitig hart auf
# 27 Treffer gedeckelt – aber verschiedene Begriffe fördern verschiedene
# Kampagnen zutage. Union über viele deutsche Themenbegriffe hebt die
# Abdeckung deutlich über die 27 der reinen Kampagnen-Startseite.
SEARCH_TERMS = [
    "gegen", "stoppt", "rettet", "schutz", "klima", "wasser", "plastik",
    "wald", "meer", "tier", "bank", "steuer", "kinder", "gesundheit",
    "lebensmittel", "eu", "deutschland", "energie", "menschenrechte",
    "konzern", "pestizid", "fleisch", "regenwald", "soziales", "digital",
]

SIG_RE     = re.compile(r'"signatures":"([\d.,]+)"')
GOAL_K_RE  = re.compile(r'"goal_k":"(\d+)k"')
CREATED_RE = re.compile(r'"created_at":"(\d{4}-\d{2}-\d{2})')
NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', re.S)

# Ziel-Staffel für Seiten ohne explizites Ziel (neues Template liefert keins).
TARGETS = [1000, 2000, 5000, 10000, 25000, 50000, 75000, 100000,
           150000, 200000, 300000, 500000, 1000000]
TARGET_INCREMENT = 100000


def _goal_for(count: int) -> int:
    for t in TARGETS:
        if count < t:
            return t
    return ((count // TARGET_INCREMENT) + 1) * TARGET_INCREMENT

FETCH_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (X11; Linux x86_64; rv:128.0) "
                   "Gecko/20100101 Firefox/128.0"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "de-DE,de;q=0.9",
}


# ----------------------------------------------------------------------------
# Entdeckung
# ----------------------------------------------------------------------------
def _looks_german(text: str) -> bool:
    de = len(_DE_WORDS.findall(text))
    en = len(_EN_WORDS.findall(text))
    return de >= 2 and de > en


def classify(cta: str, title: str) -> str:
    """Format der Aktion (Eko mischt Petitionen, Spendenaufrufe und sonstige
    Aktionen). Petition zuerst prüfen – „unterschreiben“ enthält „schreib“."""
    t = f"{cta} {title}".lower()
    if any(w in t for w in ("unterschreib", "unterzeichn", "petition")):
        return "Petition"
    if "spend" in t:
        return "Spenden-Aktion"
    if "brief" in t:
        return "Brief-Aktion"
    if any(w in t for w in ("mail", "nachricht", "schreib")):
        return "E-Mail-Aktion"
    return "Aktion"


def _parse_card(card) -> tuple[str, dict] | None:
    """(slug, karten-daten) aus einer Kampagnenkarte der Übersicht."""
    link = card.find("a", href=ACTION_HREF_RE)
    if link is None:
        return None
    m = ACTION_HREF_RE.search(link["href"])
    if not m or m.group(1) in NON_ACTION_SLUGS:
        return None
    img = card.find("img")
    title = (img.get("alt") or "").strip() if img else ""
    texts = sorted((d.get_text(" ", strip=True)
                    for d in card.find_all("div")), key=len, reverse=True)
    summary = next((t for t in texts if 40 < len(t) < 1200 and t != title), None)
    # Die Karte hat drei <div>: Überschrift, Fließtext und eine Umhüllung um
    # beide. Die Umhüllung ist die längste und gewinnt deshalb die Sortierung –
    # ohne das Abschneiden stünde der Titel doppelt in jedem Kurztext.
    if summary and title and summary.startswith(title):
        summary = summary[len(title):].lstrip(" –—:·") or None
    data = {
        "title": title or None,
        "summary": summary,
        "image_url": (img.get("src") or "").strip() if img else None,
        "cta": link.get_text(" ", strip=True),
    }
    data["german"] = _looks_german(f"{title} {summary or ''}")
    return m.group(1), data


# Meta-Namen, die wir GESEHEN und ENTSCHIEDEN haben. Was hier fehlt, meldet
# core.felder_melden() als „Neues Feld auf der Quellseite".
#
# ⚠️⚠️ eko ist der Sonderfall unter den elf, aus einem gemessenen Grund: von 18
# angefragten Detailseiten (eko + eko_en, 30.8.2026) antwortete **eine** mit
# HTTP 200; die anderen 17 leiten auf den neuen Vercel-Host um, der mit 429
# sperrt. Der alte Champaign-Host wandert gerade ab.
#
# Deshalb wird an ZWEI Stellen geerntet, mit sehr verschiedener Trefferchance:
#   · in discover_slugs, an der KAMPAGNENÜBERSICHT — sie läuft bei jedem Lauf
#     und ist seit dem Bot-Schutz die Quelle der Sätze (record_from_card).
#     12 Namen, auf beiden geprüften Varianten identisch.
#   · in parse_detail, falls doch einmal eine Detailseite antwortet. Diese
#     Hälfte ruht auf n=1 — mehr war nicht zu holen, und das ist eine Aussage
#     über die Migration, keine Nachlässigkeit.
#     ➡️ ÜBERHOLT, siehe 13.11.2026 unten: n ist jetzt 40.
#
# ⚠️ Antwortet actions.eko.org/a/<slug> wieder verlässlich mit 200 (siehe
# „BEOBACHTEN" im Kopf), gehört diese Liste an echten Seiten nachgemessen.
#
# ✅ 13.11.2026: NACHGEMESSEN. Die Zahlen oben sind überholt — die Sperre ist
# weg (42 von 42 Abrufen HTTP 200, kein 429, kein Checkpoint), und damit ist
# die Bedingung dieses Absatzes erfüllt. Gemessen an 20 de- + 20 en-
# Detailseiten (Slugs aus den Stores) plus beiden Kampagnenübersichten:
#
#   Gruppe                     de-Detail   en-Detail   Übersicht
#   description/og:*           20/20       20/20       2/2
#   title                      17/20       20/20       0/2
#   next-size-adjust            0/20        0/20       2/2   (nur Liste)
#   og:url                     20/20       20/20       0/2
#   csrf-param, liquid_layout,
#   optimization_tags           3/20        0/20       0/2   (Champaign)
#   keywords                    0/20        0/20       0/2
#
# ⚠️⚠️ **Der Champaign-Block ist NICHT tot** — das war meine Hypothese am
# selben Tag, und sie ist widerlegt: 3 von 20 deutschen Detailseiten laufen
# weiter über das alte Template. Im en-Zweig sind es 0 von 20; wer nur dort
# misst, hält den Block für überflüssig und löscht ihn. ➡️ Er bleibt.
# ⚠️ `og:url` steht unten im Champaign-Block, kommt aber auf ALLEN
# Detailseiten beider Templates vor — Einordnung ungenau, Wirkung richtig.
#
# ⚠️⚠️ **11 der 23 Einträge sind WIRKUNGSLOS**, nämlich `viewport`,
# `og:site_name`, `csrf-token`, `fb:app_id` und die sieben `twitter:*`: sie
# werden von `core.ist_seitentechnik()` schon vor dem Vergleich gefiltert und
# erreichen `felder_melden()` nie. Das ist kein Fehler, sondern Alterung —
# diese Liste stammt vom 30.8.2026, der globale Technikfilter kam am 17.9.
# ✅ ENTFERNT auf Nutzerentscheidung 13.11.2026 — 23 → 12 Einträge. Grund:
# ein wirkungsloser Eintrag verschleiert, was die Liste leistet; wer sie liest,
# hält 23 Namen für geprüfte Entscheidungen, obwohl nur 12 je einen Vergleich
# erreichen. Die elf Entfernten waren `viewport`, `og:site_name`, `csrf-token`,
# `fb:app_id`, `twitter:card/creator/description/domain/image/site/title`.
# ⚠️⚠️ **Der Preis, und er ist bewusst bezahlt:** wird `ist_seitentechnik()`
# je VERENGT (etwa `twitter:` raus, weil eine andere Plattform dort Inhalt
# führt), meldet eko diese Namen wieder — sie stehen dann nicht mehr als
# „gesehen und entschieden" hier. Das ist kein Rückschritt: eine Meldung ist
# der gewollte Zustand, wenn die globale Entscheidung zurückgenommen wird.
# ➡️ Wer `_TECHNIK_PRAEFIXE`/`_TECHNIK_NAMEN` in petitions_core verengt, prüft
# diese Liste mit.
#
# ✅ Gegenrichtung mitgemessen (das eigentliche Abnahmekriterium, VOR und NACH
# dem Entfernen identisch): auf den 42 Seiten stehen 24 (de) bzw. 20 (en)
# verschiedene Meta-Namen, und davon wären **0** zu melden. Die Liste ist also
# vollständig, nicht nur plausibel — und das Entfernen hat daran nichts
# geändert, genau das war seine Bedingung.
BEKANNTE_FELDER = {
    # Kampagnenübersicht (eko.org/de/campaigns), zwei Varianten geprüft
    "description", "next-size-adjust", "og:description", "og:image",
    "og:title", "og:type",
    # Detailseiten BEIDER Templates, aber nicht auf der Übersicht:
    # 20/20 de, 20/20 en, 0/2 Liste (13.11.2026).
    "og:url",
    # Detailseite, NUR altes Champaign-Muster — lebt weiter: 3 von 20
    # deutschen Detailseiten am 13.11.2026, im en-Zweig 0 von 20.
    "csrf-param", "liquid_layout", "optimization_tags",
    # 6.10.2026 VERWORFEN: `title` (gemeldet 16/43) — Dublette, kein neuer
    # Inhalt. Steht nur im neuen Next.js-Template (action.eko.org), dort auf
    # 3 von 5 frisch gemessenen Detailseiten, und trägt wortgleich denselben
    # Wert wie das schon geerntete `og:title` bzw. `props.title` aus
    # __NEXT_DATA__ (gemessen: „Schluss mit Plastik!", „Danone & Blue Diamond,
    # stoppen Sie das Bienensterben!"). Der Melder hatte recht, dass es INHALT
    # ist — deshalb gehört es NICHT in ist_seitentechnik(), sondern hierher.
    "title",
    # 13.11.2026 VERWORFEN: `keywords` (gemeldet 1/30 bei eko_en).
    # An 31 frisch abgerufenen Detailseiten gemessen (alle HTTP 200,
    # 87–105 kB, <title> = Petitionstitel): `keywords` steht dort auf
    # **0 von 31**. Abgedeckt waren alle 28 Sätze aus eko_en_petitions.json
    # plus die 19 Karten von eko.org/en/campaigns, Seite 1 und 2.
    # ⚠️ Eine „0" ist nur dann ein Befund, wenn dieselbe Suche anderswo eine
    # „1" liefert — Positivkontrolle: auf https://eko.org/en (251 kB) trifft
    # sie, Wert „ekō, eko, eco, eko movement". Also Markenname in vier
    # Schreibweisen, auf jeder Trägerseite derselbe String, ohne jeden
    # Kampagnenbezug: SEO des Marketing-Templates, kein Datenfeld.
    # ⚠️⚠️ Wie es überhaupt in die Ernte kommt: actions.eko.org liefert bei
    # einem UNBEKANNTEN Slug nicht 404, sondern die eko.org-Startseite aus
    # (reproduziert mit dem Kunst-Slug `/a/_meta`, 251 kB statt ~95 kB) — und
    # genau die trägt `keywords`. Die 1/30 ist deshalb sehr wahrscheinlich ein
    # zurückgezogener Slug, nicht eine Kampagnenseite. ⬜ Welcher, ist NICHT
    # gemessen; der Mechanismus ist reproduziert, die Zuordnung zu dem einen
    # Slug bleibt eine begründete Hypothese.
    # ⚠️ NICHT in ist_seitentechnik(): auf foodwatch_nl trägt dasselbe Feld
    # echten Inhalt („Zalm, kweekzalm, ASC, GNN"). Ein globaler Eintrag würde
    # dort still verwerfen. Die foodwatch-Begründung ist deshalb auch NICHT
    # übertragbar — dort war es Inhalt mit schlechter Deckung, hier ist es
    # Markenname. Gleiche Entscheidung, anderer Grund.
    "keywords",
}


def _karten_einlesen(html: str, found: dict[str, dict]) -> tuple[int, int]:
    """(Karten auf der Seite, davon neu in `found`). Trägt die Karten ein.

    ⚠️ Das Auffangmuster (jeder Link auf /a/<slug>) greift nur noch, wenn die
    Seite GAR KEINE Karte hat. Neben den Karten fand es am 26.12.2026
    ausschließlich das Kopfmenü: 17 englische Aktionen, die der deutsche Zweig
    danach einzeln abrief und verwarf."""
    soup = BeautifulSoup(html, "html.parser")
    # Die Übersicht ist bei eko die Stelle, die WIRKLICH jeden Lauf gesehen
    # wird — die Detailseiten nur bei fälliger Nachprüfung.
    core.felder_aus_meta(soup)
    vorher = len(found)
    karten = [p for p in map(_parse_card, soup.select(CARD_SEL)) if p]
    for slug, daten in karten:
        found.setdefault(slug, daten)
    return len(karten), len(found) - vorher


def _links_einlesen(html: str, found: dict[str, dict]) -> None:
    for m in ACTION_HREF_RE.finditer(html):
        if m.group(1) not in NON_ACTION_SLUGS:
            found.setdefault(m.group(1), {})


KARTEN_JE_SEITE = 9
# Zähler unter der Liste: „Anzeigen 28 - 29 of 29 Kampagnen", hinter dem Ende
# „Anzeigen 0 of 29 Kampagnen" (en: „Showing 0 of 30 Campaigns"). Am 26.12.2026
# an /de Seite 5 und 99 und /en Seite 99 gemessen.
LEERE_LISTE_RE = re.compile(r"(?<![\d-])\s0 of (\d[\d.,]*)")


def _ist_listenende(html: str, karten_bisher: int, vorseite: int) -> bool:
    """Ist diese Seite OHNE Karten das Ende der Liste — oder kaputt?

    HTTP 200 genügt nicht, so antwortet auch eine Fehlerseite. Ende heißt: die
    Seite sagt selbst „0 of N" und N ist im Wesentlichen gesehen, oder schon
    die Vorseite war nicht mehr voll."""
    text = re.sub(r"\s+", " ",
                  BeautifulSoup(html, "html.parser").get_text(" "))
    m = LEERE_LISTE_RE.search(text)
    if m:
        # „0 of 0" sagt eine gestörte Suche, kein Listenende: die Liste war nie
        # leer. Also weiter wie bei einer kaputten Seite.
        anzahl = int(re.sub(r"\D", "", m.group(1)))
        return anzahl > 0 and karten_bisher >= 0.9 * anzahl
    return 0 < vorseite < KARTEN_JE_SEITE


def _melde_unvollstaendig(name: str, name_en: str, gefunden: int) -> None:
    """Listenende nicht gesehen. Unter fünf Treffern meldet core.entdeckung
    schon selbst, bei ausgelassenem Host der robots-Befund."""
    if gefunden < 5 or core.host_gesperrt():
        return
    core.befund("warnung", f"{name} unvollständig",
                f"Das Ende der Liste war nicht zu sehen, {gefunden} Aktionen "
                f"gefunden. Neue Aktionen können fehlen.",
                thema_en=f"{name_en} incomplete",
                text_en=f"The end of the list was not reached, {gefunden} "
                        f"actions found. New actions may be missing.")


def _liste_blaettern(fetcher: core.Fetcher, liste: str, max_seiten: int,
                     found: dict[str, dict]) -> tuple[int, int, bool, str]:
    """Blättert <liste>/page/N bis zur ersten Seite ohne Karten.

    Rückgabe: (Abrufe, davon HTTP 200, vollständig, HTML der ersten Seite).
    ⚠️⚠️ „Vollständig" heißt: das Ende wurde GESEHEN (_ist_listenende) — nach
    mindestens einer Seite mit Karten. Ein Abruffehler,
    eine Seite, die nur schon Bekanntes wiederholt (Blättern wirkungslos), und
    der Deckel sind kein Ende."""
    abrufe = ok = gesamt = vorseite = 0
    erste = ""
    for seite in range(1, max_seiten + 1):
        resp = fetcher.get(liste if seite == 1 else f"{liste}/page/{seite}")
        abrufe += 1
        # ⚠️⚠️ HTTP 200, nicht `resp.ok` — siehe core.entdeckung.
        if resp is None or resp.status_code != 200:
            return abrufe, ok, False, erste
        ok += 1
        if seite == 1:
            erste = resp.text
        karten, neu = _karten_einlesen(resp.text, found)
        if not karten:
            return (abrufe, ok,
                    _ist_listenende(resp.text, gesamt, vorseite), erste)
        if not neu:
            return abrufe, ok, False, erste
        gesamt, vorseite = gesamt + karten, karten
        prog(current=seite, total=max_seiten,
             message=f"Seite {seite} · {len(found)} Kampagnen bisher")
    return abrufe, ok, False, erste


def discover_slugs(fetcher: core.Fetcher) -> dict[str, dict]:
    """{slug: karten-daten} der deutschen Kampagnenliste.

    Die Liste ist paginiert (/de/campaigns/page/N, 9 Karten je Seite). Am
    26.12.2026 gemessen: 9 + 9 + 9 + 1 = 28 Karten, Seite 5 leer — dieselben
    28, die vorher 26 Abrufe (Startseite + 25 Suchbegriffe) brachten.

    Absicherung: Wird das Ende der Liste nicht gesehen, obwohl die erste Seite
    antwortet, laufen die Suchbegriffe wie früher als Ersatzweg. Antwortet
    schon die erste Seite nicht, ist die Quelle weg — dann wären 25 weitere
    Abrufe nur Last."""
    found: dict[str, dict] = {}
    prog(phase="discover", current=0, total=DE_MAX_SEITEN,
         message="Deutsche Kampagnen …")
    abrufe, nutzseiten, komplett, erste = _liste_blaettern(
        fetcher, DE_LIST_URL, DE_MAX_SEITEN, found)
    if not komplett and nutzseiten:
        log("  Kampagnenliste nicht bis zum Ende lesbar – "
            "nehme zusätzlich die Suchbegriffe.")
        if not found:
            _links_einlesen(erste, found)
        for i, begriff in enumerate(SEARCH_TERMS, 1):
            resp = fetcher.get(f"{DE_LIST_URL}?query={begriff}")
            abrufe += 1
            if resp is not None and resp.status_code == 200:
                nutzseiten += 1
                karten, _ = _karten_einlesen(resp.text, found)
                if not karten and not any(found.values()):
                    _links_einlesen(resp.text, found)
            prog(current=i, total=len(SEARCH_TERMS),
                 message=f"„{begriff}“ · {len(found)} Kandidaten bisher")
    german = sum(1 for d in found.values() if d.get("german"))
    log(f"Kampagnen-Liste: {len(found)} eindeutige Aktionen gefunden "
        f"({german} davon deutschsprachig erkannt).")
    # Schwelle: 28 Karten am 26.12.2026. 5 liegt bewusst weit darunter — die
    # Zahl schwankt mit dem Kampagnenbestand, unter 5 ist es ein Defekt.
    # ⚠️⚠️ `abrufe`/`abrufe_ok` trennen „das Muster greift nicht mehr" von
    # „es kam gar nichts an".
    core.entdeckung("Kampagnen-Suche", len(found), erwartet_min=5,
                    name_en="campaign search",
                    abrufe=abrufe, abrufe_ok=nutzseiten)
    if not komplett:
        _melde_unvollstaendig("Kampagnenliste", "Campaign list", len(found))
    return found


def record_from_card(slug: str, card: dict) -> dict:
    """Notdatensatz allein aus der Kampagnenkarte – ohne Unterschriftenstand,
    aber mit Titel, Kurztext und Bild. Besser als gar kein Eintrag."""
    return {
        "title": card.get("title"),
        "summary": card.get("summary"),
        "description_full": (f"<p>{core._esc(card['summary'])}</p>"
                             if card.get("summary") else None),
        "image_url": card.get("image_url"),
        "url": f"{BASE_URL}/a/{slug}",
        "started_by": "Ekō",
        "kind": "petition",
        "category": classify(card.get("cta") or "", card.get("title") or ""),
    }


# ----------------------------------------------------------------------------
# Detailseite parsen
# ----------------------------------------------------------------------------
def _meta(soup: BeautifulSoup, prop: str) -> str | None:
    tag = (soup.find("meta", property=prop)
           or soup.find("meta", attrs={"name": prop}))
    if tag and tag.get("content"):
        return tag["content"].strip()
    return None


# ---------------------------------------------------------------------------
# SPRACHFASSUNGEN — bei Ekō gibt es KEINEN Weg zur Übersetzung, nur eine Klammer
#
# Am 8.8.2026 durchgemessen: Ekō führt dieselbe Kampagne in mehreren Sprachen,
# aber sie ist von der deutschen Seite aus NICHT erreichbar.
#   · kein Sprachsegment, kein Sprachsuffix — der englische Slug ist frei
#     formuliert (nestle-osceola-wasser ↔ nestle-drop-your-plans-in-osceola-township)
#   · kein Sprachumschalter auf der Aktionsseite: 0 hreflang, 0 og:locale,
#     kein „English"-Link. hreflang gibt es nur auf eko.org/de/campaigns, und
#     zwar für die LISTE, nicht je Petition
#   · Accept-Language ändert nichts (dreimal 57.889 Byte, I18n.locale bleibt de)
#   · kein Index und kein API: /api/campaigns/<id> leitet auf die Startseite um,
#     /api/pages/<id> antwortet mit HTTP 500
#
# Verbindend ist allein die `campaign_id` im eingebetteten Seiten-JSON: die
# deutsche und die englische Fassung von Kampagne 91 tragen beide 91. Sie wird
# deshalb hier mitgeschrieben — dann verknüpft publish._uebersetzungen_verknuepfen
# die beiden Sätze, FALLS je beide in den Bestand geraten. Aktiv suchen kann
# der Scraper die Übersetzung nicht.
#
# ⚠️ Die Kennung fehlt bei rund 44 % der Seiten (59 gescannt, 30 mit Wert, 24
# mit null). Ohne sie bleibt der Satz einsprachig — das ist kein Fehler.
#
# ⚠️ Und der Bot-Schutz steht ohnehin davor: actions.eko.org (Plural) leitet
# per 301 auf action.eko.org (Singular, Vercel), und dort antwortet der
# Checkpoint mit HTTP 429. Der Weg über die numerische Seiten-ID sah zunächst
# wie eine Umgehung aus, ist es aber nicht — auf dem neuen Host ist die ID
# ebenfalls 429. Der Checkpoint wird NICHT umgangen.
CAMPAIGN_ID_RE = re.compile(r'"campaign_id"\s*:\s*(\d+)')


def _kampagne_aus_html(html: str, props: dict | None = None) -> str | None:
    """Gemeinsame Kennung der Sprachfassungen, wenn die Seite eine nennt."""
    if props:
        wert = props.get("campaign_id")
        if wert:
            return f"eko:{wert}"
    m = CAMPAIGN_ID_RE.search(html)
    return f"eko:{m.group(1)}" if m else None


def parse_detail(html: str, url: str, sprache: str = "de") -> dict | None:
    """None = keine Unterschriften-Aktion in `sprache` (skip).

    ⚠️⚠️ 8.11.2026: `sprache` war hier fest „de", obwohl scrape_petition sie
    seit dem englischen Zwilling als Parameter annimmt — sie kam nur nie an.
    Beide Template-Parser werfen eine Seite weg, deren Sprache nicht „de" ist,
    also wurde im Zweig eko_en JEDE englische Kampagne als „keine deutsche
    Aktion" ausgesondert. Gemessen am ausgelieferten Manifest: 11 Kandidaten
    standen dauerhaft auf `offen`, alle 11 mit Titel auf der Kartenseite,
    und `eu-leaders-ban-glyphosate` antwortet mit HTTP 200 und 60.325 Zeichen
    ganz normalem Champaign-HTML — die Seiten sind lesbar, nur die Sprachprüfung
    verwarf sie.
    ⚠️ Warum es vorher nicht auffiel: solange `action.eko.org` mit 429
    antwortete, kam `error` heraus und run_en zog die Kampagnenkarte nach
    (eko_scraper.py:695-706). Seit der Host 404/200 liefert, ist daraus `skip`
    geworden — und skip hat keinen Rückfall. Der Wegfall des Bot-Schutzes hat
    den Ersatzweg abgeschaltet, nicht den Zugang.

    Eko hat ZWEI Templates: actions.eko.org (alt, Champaign-Server-HTML mit
    Thermometer-JSON) und action.eko.org (neu, Next.js – ältere Kampagnen
    werden dorthin umgeleitet; Daten in __NEXT_DATA__.props.pageProps)."""
    # Zweite Ernte-Stelle, siehe BEKANNTE_FELDER: greift nur, wenn eine
    # Detailseite überhaupt noch antwortet (1 von 18 am 30.8.2026;
    # 40 von 40 am 13.11.2026 — die Sperre ist weg).
    core.felder_aus_meta(BeautifulSoup(html, "html.parser"))
    m_next = NEXT_DATA_RE.search(html)
    if m_next:
        try:
            props = (json.loads(m_next.group(1))
                     .get("props", {}).get("pageProps", {}))
        except ValueError:
            props = {}
        if props.get("title"):
            return _parse_next_template(props, html, url, sprache)

    return _parse_legacy_template(html, url, sprache)


def _parse_next_template(props: dict, html: str, url: str,
                         sprache: str = "de") -> dict | None:
    if props.get("language") != sprache:
        return None
    count = core.zahl(props.get("action_count"))
    if count is None:
        return None
    rec: dict = {}
    rec["title"] = str(props["title"]).strip()
    rec["signatures"] = count
    rec["goal"] = _goal_for(count)
    rec["summary"] = props.get("meta_description") or None
    created = props.get("created_at")
    if created:
        rec["start_date"] = str(created)[:10]
    content = props.get("content")
    if content:
        frag = BeautifulSoup(content, "html.parser")
        rec["description_full"] = sanitize_fragment(frag, BASE_URL) or None
        if not rec.get("summary"):
            text = frag.get_text(" ", strip=True)
            rec["summary"] = (text[:200] + "…") if len(text) > 200 else text
    soup = BeautifulSoup(html, "html.parser")
    rec["image_url"] = _meta(soup, "og:image")
    rec["url"] = url
    rec["started_by"] = "Ekō"
    rec["kind"] = "petition"
    tags = [t.get("name") for t in props.get("tags") or []
            if isinstance(t, dict) and t.get("name")]
    rec["category"] = tags[0] if tags else None
    return rec


def _parse_legacy_template(html: str, url: str,
                           sprache: str = "de") -> dict | None:
    m_lang = re.search(r'<html[^>]*lang="([a-z]{2})"', html)
    if m_lang and m_lang.group(1) != sprache:
        return None

    m_sig = SIG_RE.search(html)
    if not m_sig:
        return None                      # reine Spenden-/Info-Seite

    soup = BeautifulSoup(html, "html.parser")
    rec: dict = {}
    for ns in soup.find_all("noscript"):
        ns.decompose()

    h1 = soup.find("h1")
    rec["title"] = ((h1.get_text(" ", strip=True) if h1 else None)
                    or _meta(soup, "og:title"))
    rec["summary"] = _meta(soup, "og:description")
    rec["image_url"] = _meta(soup, "og:image")
    rec["url"] = url

    rec["signatures"] = int(re.sub(r"\D", "", m_sig.group(1)) or 0)
    m_goal = GOAL_K_RE.search(html)
    if m_goal:
        rec["goal"] = int(m_goal.group(1)) * 1000

    dates = sorted(CREATED_RE.findall(html))
    if dates:
        rec["start_date"] = dates[0]

    # Kampagnentext: Hauptspalte ohne Formular-/Sidebar-Anteile.
    content = soup.select_one(".center-content")
    if content:
        for bad in content.select(".petition-bar, form, script, style, "
                                  ".overlay-toggle, .fundraiser-bar"):
            bad.decompose()
        rec["description_full"] = sanitize_fragment(content, BASE_URL) or None

    rec["started_by"] = "Ekō"
    rec["kind"] = "petition"
    return rec


def scrape_petition(fetcher: core.Fetcher, slug: str, sprache: str = "de",
                    ohne_spenden: bool = False) -> tuple[str, dict | None]:
    """(status, record) – status: online | offline | error | skip.

    `ohne_spenden` sortiert reine Spendenaufrufe als „skip" aus. Nur für NEUE
    Kandidaten gedacht: im deutschen Zweig löscht „skip" Bestandssätze.

    `sprache` ist die Hauptsprache des Datensatzes: "de" für den deutschen
    Eintrag, "en" für den englischen Zwilling (PLATFORM_EN). Die Detailseite
    selbst ist dieselbe — Ekō adressiert Aktionen sprachneutral unter
    /a/<slug>; welche Sprache herauskommt, entscheidet der Slug."""
    url = f"{BASE_URL}/a/{slug}"
    resp = fetcher.get(url)
    if resp is None:
        return "error", None
    if resp.status_code in (404, 410):
        return "offline", None
    if not resp.ok:
        return "error", None
    rec = parse_detail(resp.text, url, sprache)
    if rec is None or (ohne_spenden and ist_spendenaufruf(resp.text)):
        return "skip", None
    i18n.setze_hauptsprache(rec, sprache)
    # Sprachneutral: die Zahl steht in window.champaign.page und ist bei allen
    # Fassungen derselben Kampagne dieselbe. Genau daran hängt die Verknüpfung
    # „gleiche Kampagne, andere Sprache" zwischen den beiden Plattform-Einträgen
    # (nachgerechnet: nestle-osceola-wasser und
    # nestle-drop-your-plans-in-osceola-township ergeben beide eko:91).
    kennung = _kampagne_aus_html(resp.text)
    if kennung:
        rec["campaign_id"] = kennung
    if sprache == "de":
        # „ungeklärt" und nicht „fehlt": dass wir die englische Fassung nicht
        # finden KÖNNEN, ist eine Aussage über uns, nicht über Ekō. Seit es den
        # eigenen englischen Eintrag gibt, übernimmt die Verknüpfung über
        # campaign_id diese Aufgabe — der i18n-Block bleibt leer.
        i18n.setze_sprachfassung(rec, "en", "ungeklärt")
    return "online", rec


def _quell_startdatum(store: dict, gelistet) -> str | None:
    """Jüngstes `start_date` über die Slugs, die die Quelle GERADE listet.

    Für `core.lauf_meta_setzen(quell_startdatum=…)`: damit unterscheidet der
    Altersmelder die beiden Fälle, die sein Warntext bisher nur nebeneinander
    nennen konnte („Feld wird nicht gelesen ODER die Quelle hat nichts Neues").
    Begründung und Wirkung in `petitions_core._bestandspruefung`.

    Maßgeblich ist die LISTE, nicht der Bestand: Sätze, die die Quelle nicht
    mehr zeigt, sagen nichts darüber, was sie heute anbietet. Das Datum selbst
    kommt aus dem Store, weil es nur auf der Detailseite steht.

    ⚠️⚠️ Hier muss STRENGER gerechnet werden als bei bundestag, und zwar weil
    die Listenseite das Datum nicht trägt: dort heißt „in der Liste kein Datum"
    = „die Quelle hat keins", hier = „wir haben es nicht gelesen" — zwei
    verschiedene Eigenschaften. Fehlt also bei EINEM gelisteten Slug das Datum,
    gibt es gar keine Auskunft (None) und der Melder bleibt bei seiner Warnung.
    Ein aus Lücken gerechnetes Maximum wäre eine UNTERGRENZE; weil der Melder
    bei `quell_startdatum <= juengstes` auf einen Hinweis abstuft, würde es
    genau die Lage stillstellen, für die er da ist — neue Kampagne gelistet,
    Datum nicht gelesen. Lieber einmal zu viel warnen als einmal zu wenig.
    """
    daten = []
    for slug in gelistet:
        sd = (store.get(slug) or {}).get("start_date")
        if not sd:
            return None
        daten.append(str(sd)[:10])
    return max(daten) if daten else None


# ----------------------------------------------------------------------------
# Ablauf eines Laufs
# ----------------------------------------------------------------------------
def run(args) -> None:
    store = core.load_store(DATA_FILE)
    fetcher = core.Fetcher(delay=args.delay, headers=FETCH_HEADERS)
    ts = now_iso()

    # Sätze, die ein früherer Lauf per „skip“ aus dem Bestand gelöscht hat —
    # Begründung bei core.PER_SKIP_ENTFERNT. Sie dürfen unten NICHT eingeordnet
    # werden: ihr `offen` ist die einzige Spur eines möglichen Datenverlusts.
    per_skip = core.per_skip_register(DATA_FILE)

    def save(quiet=True, **extra):
        # ⚠️ Das Register muss bei JEDEM Speichern mit, sonst ist es nach dem
        # nächsten Schreibvorgang weg (save_store ersetzt _meta).
        core.save_store(store, DATA_FILE,
                        extra_meta={core.PER_SKIP_ENTFERNT: per_skip, **extra},
                        quiet=quiet)

    # Erst entdecken, dann nachprüfen: die Kampagnenkarten sind auch beim
    # Nachprüfen bekannter Aktionen die einzige Rückfallebene, solange die
    # Detailseiten hinter dem Bot-Schutz liegen.
    log("Sammle Aktionen von der deutschen Kampagnenliste …")
    discovered = discover_slugs(fetcher)
    # Vorläufiger Wert, überlebt jeden Abbruch; der Abschluss-Save ersetzt ihn
    # durch die endgültige Zählung (s. save_store: _TLS.lauf_meta, 24.8.2026).
    core.entdeckt_setzen(discovered)

    known = list(store.keys())
    if known and not args.no_recheck and not args.limit:
        log(f"Prüfe {len(known)} bekannte Aktion(en) …")
        prog(phase="check-known", current=0, total=len(known),
             message="Prüfe bekannte Aktionen …")
        skip_slugs, geprueft = [], 0
        for k, slug in enumerate(known, 1):
            prog(current=k, total=len(known), message=slug)
            if core.skip_recent(store.get(slug), args):
                continue
            status, rec = scrape_petition(fetcher, slug)
            if status == "error":
                # Detailseite gesperrt – wenigstens die Karte nachziehen. Die
                # Sprachprüfung entfällt hier: der Eintrag steht schon im
                # Bestand, war also bei der Aufnahme deutsch. upsert überschreibt
                # nur mit gefüllten Werten, der Unterschriftenstand bleibt.
                card = discovered.get(slug) or {}
                if card.get("title"):
                    core.upsert(store, slug, record_from_card(slug, card), {},
                                "online", ts, f"{BASE_URL}/a/{slug}")
                    save()
                continue
            geprueft += 1
            if status == "skip":
                # Nicht sofort löschen: Ekō wechselt gerade sein Template – ein
                # Umbau ließe die Sprach-/Aktionsprüfung überall fehlschlagen.
                skip_slugs.append(slug)
                continue
            per_skip.pop(slug, None)     # wieder lesbar → Verdacht erledigt
            core.upsert(store, slug, rec or {}, {}, status, ts,
                        f"{BASE_URL}/a/{slug}")
            save()
            if status == "offline":
                log(f"  OFFLINE: {slug}")
        core.entferne_skip(store, skip_slugs, geprueft, "Ekō",
                           grund_de="keine deutsche Unterschriften-Aktion",
                           grund_en="not a German signature action", save=save,
                           register=per_skip)

    new_slugs = [s for s in discovered if s not in store]
    if args.limit:
        new_slugs = new_slugs[:args.limit]
    log(f"{len(new_slugs)} neue Aktionen zum Scrapen "
        f"(Gesamt im Store: {len(store)}).")
    prog(phase="scrape", current=0, total=len(new_slugs),
         message="Beginne Scrape …")

    from_cards = 0
    # Die deutsche Übersicht listet auch globale (englische) Kampagnen; deren
    # Detailseite weist sich per <html lang> bzw. props.language selbst als
    # fremdsprachig aus und kommt als „skip" zurück. ⚠️⚠️ Am 9.11.2026 am
    # ausgelieferten Manifest gemessen: `offen = 17`, und alle 17 Beispiele
    # waren englische Slugs — ein Rückstand, der nie kleiner wurde, weil diese
    # Kandidaten im Nenner standen, aber in keinem Topf.
    # ⚠️ NICHT nach der Karten-Heuristik `card["german"]` aussortieren: die
    # Karten tragen vielfach `title=None`, `_looks_german` sieht dann keinen
    # Text und urteilt per Vorgabe „nicht deutsch". Am 9.11. gemessen: VIER so
    # eingestufte Slugs stehen mit deutschen Titeln im Bestand
    # (`schweiz-plastik`, `stoppt-den-amazonas-zerstorer-nr-1`, …). Das Negativ
    # der Heuristik heißt „keine Daten", nicht „englisch" — danach zu
    # verwerfen hätte echte deutsche Petitionen still aussortiert.
    verworfen_slugs: set[str] = set()
    for i, slug in enumerate(new_slugs, 1):
        card = discovered.get(slug) or {}
        log(f"({i}/{len(new_slugs)}) {slug}")
        prog(current=i, total=len(new_slugs), message=slug)
        status, rec = scrape_petition(fetcher, slug)
        if status == "error":
            # Typischer Fall seit dem Umzug auf action.eko.org: Bot-Schutz
            # antwortet mit 429. Dann die Kampagnenkarte übernehmen – ohne
            # Unterschriftenstand, aber mit Titel, Text und Bild.
            if card.get("german") and card.get("title"):
                core.upsert(store, slug, record_from_card(slug, card), {},
                            "online", ts, f"{BASE_URL}/a/{slug}")
                save()
                from_cards += 1
                log("  Detailseite gesperrt – aus Kampagnenkarte übernommen.")
            continue
        if status == "skip":
            log("  übersprungen (keine deutsche Unterschriften-Aktion).")
            # ⚠️⚠️ NUR was NIE im Bestand stand. Ein Slug im Register wurde von
            # einem früheren Lauf gelöscht — ihn hier einzuordnen würde den
            # Verlust aus dem Rückstand herausrechnen und die Kachel gesund
            # aussehen lassen (s. core.PER_SKIP_ENTFERNT).
            if slug not in per_skip:
                verworfen_slugs.add(slug)
            continue
        # Wieder lesbar, obwohl ein früherer Lauf ihn gelöscht hatte → Verdacht
        # erledigt. ⚠️ NUR hier, nicht im `error`-Zweig oben: dort kommt der
        # Satz aus der Kampagnenkarte, die Detailseite bleibt unlesbar und der
        # Verdacht offen.
        per_skip.pop(slug, None)
        core.upsert(store, slug, rec or {}, {}, status, ts, f"{BASE_URL}/a/{slug}")
        save()

    # „verworfen“ und nicht „unbrauchbar“: es sind echte Petitionen, nur in der
    # falschen Sprache — geprüft und aussortiert (s. BILANZ_TOEPFE).
    core.entdeckt_klassifizieren(verworfen=verworfen_slugs)

    # Wie im englischen Zweig, aber nur über die Kampagnen, die zum DEUTSCHEN
    # Angebot zählen: die fremdsprachigen sind geprüft und aussortiert
    # (verworfen_slugs) bzw. stehen im per-skip-Register — für sie gibt es per
    # Bauart kein Datum, und sie dürfen die Auskunft nicht verhindern.
    # ⚠️ Bleibt davon ein gelisteter Slug ohne Datum übrig (Kampagnenkarte,
    # weil die Detailseite gesperrt war), schweigt die Auskunft und die
    # Warnung bleibt stehen — so ist _quell_startdatum gebaut.
    quell_start = _quell_startdatum(
        store, set(discovered) - verworfen_slugs - set(per_skip))
    if quell_start:
        core.lauf_meta_setzen(quell_startdatum=quell_start)

    # Einmal je Lauf, VOR dem Abschluss-Save — sonst fehlte der Befund im _meta
    # und damit im Dashboard.
    core.felder_melden(BEKANNTE_FELDER)

    new_petitions = [s for s, r in store.items() if r.get("first_seen") == ts]
    if new_petitions:
        log(f"NEU: {len(new_petitions)} neue Aktion(en) in diesem Lauf "
            f"({from_cards} davon nur aus der Kampagnenkarte).")

    # Vollständigkeit ehrlich rechnen: die deutsche Übersicht listet auch
    # globale (englische) Kampagnen mit – die gehören nicht in den Bestand und
    # dürfen die Quote nicht drücken.
    german = {s for s, d in discovered.items() if d.get("german")}
    available = len(german | set(store)) if german else len(discovered)

    prog(message="Speichere & baue HTML …")
    save(quiet=False, new_petitions_last_run=new_petitions,
         available=available)
    core.write_list_html(PLATFORM)
    log("Fertig (Eko).")


def check(fetcher):
    return core.check_source(fetcher, f"{WWW_URL}/de/campaigns", ACTION_HREF_RE, 3,
                             "Aktionen")

PLATFORM = Platform(
    key="eko",
    # Ampel von 3 auf 2 gesenkt (8.8.2026): Die kuratierte deutsche Liste ist
    # weiter offen, aber die Detailseiten liegen seit dem Umzug auf
    # action.eko.org hinter einem Bot-Schutz. Das ist dieselbe Lage wie bei
    # Avaaz, das dafür seit jeher eine 2 trägt — die Skala nennt „Bot-Schutz“
    # ausdrücklich als Merkmal des unteren Endes.
    openness=2,
    openness_wunsch="Die deutsche Kampagnenliste auf eko.org ist frei. Die "
                    "Kampagnenseiten selbst leiten von actions.eko.org per HTTP 301 "
                    "auf action.eko.org, und dort antwortet ein Bot-Checkpoint mit "
                    "HTTP 429 — auch für gewöhnliche Browser außerhalb von "
                    "Rechenzentren. Im Bestand fehlt deshalb bei allen 39 Sätzen der "
                    "Volltext. Eine Ausnahme für Lesezugriffe oder ein "
                    "maschinenlesbarer Index würde genügen.",
    openness_note="Eingeschränkt: die deutsche Kampagnenliste ist offen, aber "
                  "die Detailseiten liegen seit 8.8.2026 hinter einem "
                  "Bot-Schutz (Umzug auf action.eko.org, HTTP 429). Für neue "
                  "Aktionen übernehmen wir deshalb Titel, Kurztext und Bild "
                  "aus der Kampagnenkarte; Unterschriftenstand und Volltext "
                  "fehlen dann. Ein technisch möglicher Umweg über die "
                  "numerische Seiten-ID wäre eine Umgehung des Bot-Schutzes "
                  "und wird bewusst nicht genutzt.",
    openness_note_en="Moderate: German campaigns are covered via the paginated "
                     "campaign list; "
                     "two page templates, an overall sitemap without a "
                     "language marker — completeness is not guaranteed.",
    # Eigenschreibweise der Plattform ist „Ekō" (mit Makron, seit der
    # Umbenennung von SumOfUs 2023) — der Name steht hier zentral und läuft
    # über publish.py ins Manifest; wirkt also erst mit dem nächsten
    # publish-/CI-Lauf, nicht sofort in webapp/data.
    name="Ekō",
    eyebrow="Ekō · Kampagnen (deutsch)",
    source_url="https://eko.org/de/campaigns",
    data_file=DATA_FILE,
    html_file=HTML_FILE,
    run=run,
    check=check,
)


# ----------------------------------------------------------------------------
# Der englische Eintrag
# ----------------------------------------------------------------------------
# ⚠️ Die englische Liste ist PAGINIERT und braucht darum keine Suchbegriffe:
# 4 Abrufe decken sie vollständig ab, gegen 26 im deutschen Zweig (Startseite
# plus 25 Suchbegriffe). Am 12.8.2026 gemessen: 9 + 9 + 9 + 3 = 30 Kampagnen.
#
# ⚠️⚠️ ABBRUCH AN DER KARTENZAHL, NICHT AM STATUSCODE. Seite 5 antwortet mit
# HTTP **200** und 153.740 Byte, enthält aber NULL Kampagnenkarten. Wer auf
# einen 404 wartet, läuft bis zum Sicherheitsnetz durch und hält das für
# normal.
EN_DATA_FILE = Path("eko_en_petitions.json")
EN_HTML_FILE = Path("eko_en_petitions.html")
EN_LIST_URL = f"{WWW_URL}/en/campaigns"
EN_MAX_SEITEN = 30          # Sicherheitsnetz, falls der Abbruch nie greift
FETCH_HEADERS_EN = dict(FETCH_HEADERS, **{"Accept-Language": "en-US,en;q=0.9"})


def _menue_aktionen(html: str) -> list[str]:
    """Slugs der Aktionen, die nur im Kopfmenü der Seite stehen.

    Das Menü steckt als (maskiertes) JSON im Seitentext, nicht als Link. Am
    26.12.2026 standen dort 16 Aktionen, 10 davon in keiner Karte — sieben
    echte Petitionen und drei Spendenaufrufe (s. ist_spendenaufruf)."""
    return [s for s in dict.fromkeys(
                MENUE_URL_RE.findall(html.replace('\\"', '"')))
            if s not in NON_ACTION_SLUGS]


def ist_spendenaufruf(html: str) -> bool:
    """Reiner Spendenaufruf ohne Unterschriftenformular?

    Zwei Merkmale aus den Seitendaten, die BEIDE zutreffen müssen: das
    Schlagwort „*Fundraiser" und das Fehlen des Blocks `petition`. An zehn
    Seiten gemessen (26.12.2026): 3 Spendenaufrufe tragen beides, 7 Petitionen
    keines davon. ⚠️ `fundraiser` allein taugt nicht — den Block hat jede
    Petition auch, für die Spendenbitte nach dem Unterschreiben."""
    m = NEXT_DATA_RE.search(html)
    if not m:
        return False
    try:
        props = json.loads(m.group(1))["props"]["pageProps"]
        namen = {t.get("name") for t in props.get("tags") or []
                 if isinstance(t, dict)}
    except (ValueError, KeyError, TypeError, AttributeError):
        return False
    return "*Fundraiser" in namen and not props.get("petition")


def discover_en_slugs(fetcher: core.Fetcher) -> dict[str, dict]:
    """{slug: karten-daten} des englischen Kampagnenbaums, dazu die Aktionen
    aus dem Kopfmenü (ohne Kartendaten, `menue: True`)."""
    found: dict[str, dict] = {}
    prog(phase="discover", current=0, total=EN_MAX_SEITEN,
         message="Englische Kampagnen …")
    abrufe, nutzseiten, komplett, erste = _liste_blaettern(
        fetcher, EN_LIST_URL, EN_MAX_SEITEN, found)
    # ⚠️⚠️ VOR dem Menü gezählt: die Menü-Aktionen stehen auf jeder Seite und
    # würden einen Ausfall der Karten sonst verdecken.
    karten = len(found)
    for slug in _menue_aktionen(erste):
        found.setdefault(slug, {"menue": True})
    log(f"Englische Kampagnen-Liste: {karten} Aktionen auf {abrufe} Seite(n), "
        f"dazu {len(found) - karten} nur im Kopfmenü"
        f"{'' if komplett else ' – Listenende nicht gesehen'}.")
    # Gemessen am 12.8.2026: 30. Die Schwelle liegt bewusst weit darunter — der
    # Bestand schwankt, aber unter 5 ist kein Kampagnenstand mehr, sondern ein
    # Defekt (dieselbe Logik wie im deutschen Zweig).
    core.entdeckung("Englische Kampagnen-Liste", karten, erwartet_min=5,
                    name_en="English campaign list",
                    abrufe=abrufe, abrufe_ok=nutzseiten)
    if not komplett:
        _melde_unvollstaendig("Englische Kampagnenliste",
                              "English campaign list", karten)
    return found


def run_en(args) -> None:
    store = core.load_store(EN_DATA_FILE)
    fetcher = core.Fetcher(delay=args.delay, headers=FETCH_HEADERS_EN)
    ts = now_iso()

    def save(quiet=True, **extra):
        core.save_store(store, EN_DATA_FILE, extra_meta=extra, quiet=quiet)

    karten = discover_en_slugs(fetcher)
    core.entdeckt_setzen(karten)   # überlebt Abbruch, trägt die Bilanz
    log(f"{len(karten)} englische Kampagne(n) (Gesamt im Store: {len(store)}).")

    # Erst entdecken, dann nachprüfen — wie im deutschen Zweig (s. run(), der
    # Durchgang dort unter `known`). ⚠️⚠️ Ohne ihn erreicht der Lauf
    # AUSSCHLIESSLICH die gerade gelisteten Kampagnen: was die Liste einmal
    # verlassen hat, friert für immer in dem Zustand ein, in dem es zuletzt
    # gespeichert wurde. Am ausgelieferten Bestand gemessen (11.11.2026):
    # 33 von 66 englischen Sätzen trugen weder Startdatum noch
    # Unterschriftenstand — reine Notdatensätze aus der Checkpoint-Zeit, kein
    # einziger noch in der Liste, und alle 33 Detailseiten antworteten auf
    # Anhieb `online` MIT Datum und Zähler. Der deutsche Zwilling hatte 0 von
    # 57 solcher Sätze, genau weil er diesen Durchgang hat.
    # ⚠️ Zweite Folge derselben Lücke: ohne Nachprüfung erkennt der Zweig auch
    # kein Offline-Gehen — der Status blieb ungeprüft auf „online" stehen.
    bekannt = list(store.keys())
    if bekannt and not args.no_recheck and not args.limit:
        log(f"Prüfe {len(bekannt)} bekannte englische Kampagne(n) …")
        prog(phase="check-known", current=0, total=len(bekannt),
             message="Prüfe bekannte Kampagnen …")
        for k, slug in enumerate(bekannt, 1):
            prog(current=k, total=len(bekannt), message=slug)
            if core.skip_recent(store.get(slug), args):
                continue
            status, rec = scrape_petition(fetcher, slug, sprache="en")
            # ⚠️⚠️ Zwei bewusste Abweichungen vom deutschen Zweig. (1) Bei
            # `error` wird NICHT die Kampagnenkarte nachgezogen: der Satz steht
            # schon im Bestand, und ein Notdatensatz darf einen vollständigen
            # nicht überschreiben (dieselbe Begründung wie in der Hauptschleife
            # unten). (2) Bei `skip` wird NICHT gelöscht — der englische Zweig
            # hat keinen Löschpfad, `core.entferne_skip` steht nur in run().
            # Ein Löschpfad hier wäre eine neue Entscheidung, nicht die
            # Behebung dieser Lücke.
            if status in ("error", "skip"):
                continue
            core.upsert(store, slug, rec or {}, {}, status, ts,
                        f"{BASE_URL}/a/{slug}")
            save()
            if status == "offline":
                log(f"  OFFLINE: {slug}")

    prog(phase="scrape", current=0, total=len(karten), message="Beginne …")

    aus_karte = 0
    verworfen: set[str] = set()     # geprüft und aussortiert, nie im Bestand
    for i, (slug, card) in enumerate(sorted(karten.items()), 1):
        prog(current=i, total=len(karten), message=slug)
        if core.skip_recent(store.get(slug), args):
            continue
        if slug in store:
            status, rec = scrape_petition(fetcher, slug, sprache="en")
        else:
            status, rec = scrape_petition(fetcher, slug, sprache="en",
                                          ohne_spenden=True)
        if status == "skip":
            if slug not in store:
                verworfen.add(slug)
            continue
        if card.get("menue") and slug not in store and status != "online":
            # Ohne lesbare Seite ist weder Sprache noch Art der Aktion belegt,
            # und eine Karte als Ersatz gibt es für Menü-Aktionen nicht.
            continue
        if status == "error":
            # Detailseite blockiert (der Checkpoint auf action.eko.org). Für
            # BEKANNTE Sätze nichts anfassen — sonst überschriebe ein
            # Notdatensatz einen vollständigen. Nur Neuzugänge bekommen die
            # Karte, und die trägt keine campaign_id: die steht ausschließlich
            # auf der Detailseite. Ohne sie gibt es keine Sprachverknüpfung,
            # und das ist richtig so — geraten wird hier nichts.
            if slug in store:
                continue
            rec = record_from_card(slug, card)
            i18n.setze_hauptsprache(rec, "en")
            status, aus_karte = "online", aus_karte + 1
        core.upsert(store, slug, rec or {}, {}, status, ts,
                    f"{BASE_URL}/a/{slug}")
        save()

    neu = [s for s, r in store.items() if r.get("first_seen") == ts]
    if neu:
        log(f"NEU: {len(neu)} neue englische Kampagne(n) in diesem Lauf.")
    if aus_karte:
        log(f"  {aus_karte} Satz/Sätze nur aus der Kampagnenkarte "
            f"(Detailseite blockiert, ohne campaign_id).")

    # Jüngstes Startdatum, das die QUELLE anbietet (s. _quell_startdatum).
    # Anlass (11.11.2026): die Kachel warnte „Startdatum rückt nicht nach, das
    # jüngste ist 36 Tage alt (2026-10-05)". An der GANZEN Quelle gemessen —
    # 29 Kampagnen auf vier Listenseiten, 29 von 29 Detailseiten lesbar und
    # datiert, jüngstes dort ebenfalls 2026-10-05 — war die Warnung sachlich
    # RICHTIG: Ekō veröffentlicht nichts Neueres. Sie gehört also eingeordnet,
    # nicht stummgeschaltet; die Schwellen bleiben unberührt.
    core.entdeckt_klassifizieren(verworfen=verworfen)
    gelistet = set(karten) - verworfen
    quell_start = _quell_startdatum(store, gelistet)
    if quell_start:
        core.lauf_meta_setzen(quell_startdatum=quell_start)

    # Einmal je Lauf, VOR dem Abschluss-Save — sonst fehlte der Befund im
    # _meta und damit im Dashboard. ⚠️⚠️ Ohne diesen Aufruf blieb die
    # Feldernte in `_TLS.felder` stehen und erschien beim nächsten Zweig, der
    # meldet (monitor.py läuft in EINEM Thread, geleert wird erst beim
    # Melden) — gemessen am 6.10.2026. Genau so wanderten die
    # Champaign-Felder `csrf-param`/`liquid_layout`/`optimization_tags` von
    # hier nach threefifty_en, wo sie als dessen Befund erschienen.
    core.felder_melden(BEKANNTE_FELDER)
    prog(message="Speichere & baue HTML …")
    save(quiet=False, new_petitions_last_run=neu, available=len(gelistet))
    core.write_list_html(PLATFORM_EN)
    log("Fertig (Ekō English).")


def check_en(fetcher):
    return core.check_source(fetcher, EN_LIST_URL, ACTION_HREF_RE, 3,
                             "Aktionen")


PLATFORM_EN = Platform(
    key="eko_en",
    openness=2,
    openness_wunsch="Die englische Kampagnenliste ist offen und paginiert — vier "
                    "Abrufe decken sie ab. Die Detailseiten liegen aber hinter "
                    "demselben Bot-Checkpoint wie im deutschen Zweig (action.eko.org, "
                    "HTTP 429); ohne sie bleiben nur Titel, Kurztext und Bild aus der "
                    "Kampagnenkarte. Eine Ausnahme für Lesezugriffe würde genügen.",
    openness_note="Eingeschränkt: die englische Kampagnenliste ist offen und "
                  "sogar paginiert (4 Abrufe decken sie ab), aber die "
                  "Detailseiten liegen hinter demselben Bot-Schutz wie im "
                  "deutschen Zweig (action.eko.org, HTTP 429). Fehlt die "
                  "Detailseite, übernehmen wir Titel, Kurztext und Bild aus "
                  "der Kampagnenkarte.",
    openness_note_en="Limited: the English campaign listing is open and even "
                     "paginated (four requests cover it), but the detail pages "
                     "sit behind the same bot protection as the German branch "
                     "(action.eko.org, HTTP 429). Where the detail page is "
                     "missing, title, summary and image are taken from the "
                     "campaign card.",
    name="Ekō (English)",
    eyebrow="Ekō · Kampagnen (englisch)",
    source_url="https://eko.org/en/campaigns",
    data_file=EN_DATA_FILE,
    html_file=EN_HTML_FILE,
    run=run_en,
    check=check_en,
    language="en",
)


if __name__ == "__main__":
    import monitor
    monitor.main()

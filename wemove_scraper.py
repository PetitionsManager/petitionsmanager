#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# =============================================================================
#  wemove_scraper.py  —  Plattform-Modul für WeMove Europe (deutsch)
# =============================================================================
#
#  Scrapt die deutschen Kampagnen/Appelle von WeMove Europe. Nutzt
#  petitions_core.py; Einstieg monitor.py.
#
#  QUELLEN (robots.txt von action.wemove.eu erlaubt alles außer /act/, /login/,
#  /share/, /cms/unsubscribe – die Sign-Seiten und /progress/ sind frei):
#    - https://wemove.eu/de + /de/campaigns          Übersicht (WordPress) mit
#      Links auf https://action.wemove.eu/sign/<page>
#    - https://action.wemove.eu/sign/<page>          Detailseite (ActionKit)
#    - https://action.wemove.eu/progress/<page>      Live-Zähler (JSONP)
#
#  BESONDERHEITEN:
#  - Die Detailseite ist ActionKit-Template-HTML: Zähler/Ziel werden client-
#    seitig gerendert; der Live-Stand kommt aus /progress/<page>
#    ({"total": {"actions": N}, "goal": 1, …}; goal=1 heißt "dynamisch").
#    Das angezeigte Ziel berechnet WeMove clientseitig als nächsten
#    Meilenstein – hier über die TARGETS-Staffel nachgebildet.
#  - Startdatum steckt im Seitennamen-Präfix: "2026-05-…-petition-DE".
#  - Text: <article> = Appelltext, .why-is-important--text = Begründung.
#  - Deutsche Seiten enden auf "-DE" (Discovery filtert darauf).
# =============================================================================

from __future__ import annotations

import datetime as _dt
import json
import re
from pathlib import Path

from bs4 import BeautifulSoup, Comment

import i18n_helfer as i18n
import lauf
import petitions_core as core
from petitions_core import Platform, log, now_iso, prog, sanitize_fragment

# ----------------------------------------------------------------------------
# Konfiguration
# ----------------------------------------------------------------------------
WWW_URL   = "https://wemove.eu"
BASE_URL  = "https://action.wemove.eu"
DATA_FILE = Path("wemove_petitions.json")
HTML_FILE = Path("wemove_petitions.html")

SIGN_HREF_RE = re.compile(r'https://action\.wemove\.eu/sign/([A-Za-z0-9_-]+)/?')
# Neue Slugs: "2026-05-…", alte: "202203-…" (ohne Bindestrich).
PAGE_DATE_RE = re.compile(r"^(\d{4})-?(\d{2})-")
PROGRESS_RE  = re.compile(r"onProgressLoaded\((.*)\)\s*;?\s*$", re.S)
# Titel unfertiger ActionKit-Seiten: „Enter a Title for 2023-08-michal-test12…"
PLATZHALTER_TITEL_RE = re.compile(r"^\s*enter a title\b", re.I)

# Ziel-Staffel (nächster Meilenstein über dem Stand), analog zu Avaaz/WeMove-JS.
TARGETS = [1000, 2000, 5000, 10000, 20000, 50000, 75000, 100000,
           150000, 200000, 300000, 500000, 750000, 1000000]
TARGET_INCREMENT = 100000

FETCH_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (X11; Linux x86_64; rv:128.0) "
                   "Gecko/20100101 Firefox/128.0"),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "de-DE,de;q=0.9",
}

# Grenzen fuer einen Lauf. action.wemove.eu schaltet nach einigen Dutzend
# Abrufen einen Checkpoint davor, der mit leeren 200/202-Antworten reagiert.
# Am 29.7.26 lieferte ein Lauf ueber alle 262 Kampagnen deshalb nach den ersten
# rund 40 nur noch Leerseiten. Statt das zu umgehen, fragt der Scraper weniger:
# er hoert auf, sobald mehrere Abrufe hintereinander leer bleiben, und holt den
# Rest beim naechsten Tageslauf. Der Rueckstand baut sich so ueber einige Tage
# ab - langsamer, aber ohne dem Betreiber zur Last zu fallen.
DETAIL_BUDGET = 120        # erfolgreiche Detailabrufe pro Lauf
# So lange gilt eine als unbrauchbar erkannte Seite als erledigt, bevor sie
# erneut geprüft wird (siehe Merkzettel in run()).
UNBRAUCHBAR_ERNEUT_NACH_TAGEN = 30
# ⚠️⚠️ 19.10.2026: Die 30 Tage sind für FRISCH ANGELEGTE Seiten falsch und
# haben echte Petitionen verschluckt. WeMove legt eine Kampagne per ActionKit
# mit dem Platzhaltertitel „Enter a Title for <slug>" an; der Scraper besucht
# sie am Tag der Anlage, ordnet völlig korrekt „unbrauchbar" ein — und sperrt
# sie damit einen Monat, während WeMove den echten Titel ein, zwei Tage später
# nachträgt. An der Quelle gemessen: `2026-10-stop-killer-robots-petition-DE`
# (eingeordnet 5.10.) heißt heute „Stoppt Killerroboter",
# `2026-10-handsoffnature-…` (13.10.) „Hände weg von unserer Natur!",
# `2026-10-no-child-excluded-…` (8.10.) „Europas Klassenzimmer gehören allen
# Kindern". Alle vier Oktober-Petitionen des de-Zweigs standen so im Register,
# weshalb sein jüngstes `start_date` auf September festhing.
# ➡️ Der Merkzettel bleibt für tote Testseiten (2023er `michal-test*` &c.)
# unverändert; nur wer KURZ NACH SEINER ANLAGE eingeordnet wurde, kommt schon
# nach UNBRAUCHBAR_FRISCH_TAGE wieder dran.
# ⚠️ Die Regel heilt sich selbst: `2026-09-insurance-natural-disasters-…` ist
# heute noch ein Platzhalter (gemessen) — es wird kurz erneut geprüft, wieder
# eingeordnet, und sobald der Abstand Anlage↔Stempel über
# UNBRAUCHBAR_NEUANLAGE_TAGE wächst, greift wieder die lange Frist.
# ⚠️ Blinder Fleck, bewusst: 34 der 385 Einträge (19.10.) haben gar kein
# Datum im Slug (alte „202203-…"-Form ohne Monat o. ä.) — für sie bleibt es
# bei 30 Tagen. Wer die Zahlen ändert, misst bitte neu: Schwelle 45 traf
# 19 Einträge, 30 nur 18, 60 ebenfalls 19.
UNBRAUCHBAR_FRISCH_TAGE = 2
UNBRAUCHBAR_NEUANLAGE_TAGE = 45


def _frisch_eingeordnet(page: str, zeitstempel: str) -> bool:
    """Wurde die Seite kurz nach ihrer ANLAGE als unbrauchbar eingestuft?
    Maßstab ist der Abstand zwischen dem Monat IM SLUG und dem Stempel — nicht
    der Abstand zu heute. Sonst wanderte eine Seite mit der Zeit von selbst in
    die kurze Frist zurück, obwohl sie längst feststeht."""
    m = PAGE_DATE_RE.match(page or "")
    if not m:
        return False
    try:
        angelegt = _dt.datetime(int(m.group(1)), int(m.group(2)), 1)
        stempel = _dt.datetime.fromisoformat(str(zeitstempel))
    except (TypeError, ValueError):
        return False
    return (stempel.replace(tzinfo=None) - angelegt).days <= UNBRAUCHBAR_NEUANLAGE_TAGE


def _merk_abgelaufen(zeitstempel: str, page: str = "") -> bool:
    """Ist der Merkzettel-Eintrag alt genug für eine erneute Prüfung?
    Ein unlesbarer Stempel gilt als abgelaufen — im Zweifel lieber einmal zu
    viel prüfen als eine Seite für immer abschreiben."""
    try:
        alt = _dt.datetime.fromisoformat(str(zeitstempel))
    except (TypeError, ValueError):
        return True
    frist = (UNBRAUCHBAR_FRISCH_TAGE if _frisch_eingeordnet(page, zeitstempel)
             else UNBRAUCHBAR_ERNEUT_NACH_TAGEN)
    jetzt = _dt.datetime.now(alt.tzinfo)
    return (jetzt - alt).days >= frist
ABBRUCH_NACH_FEHLERN = 5   # Leerantworten in Folge = Checkpoint erreicht


def _goal_for(count: int) -> int:
    return core.naechstes_ziel(count, TARGETS, TARGET_INCREMENT)


# ----------------------------------------------------------------------------
# Entdeckung
# ----------------------------------------------------------------------------
_NEXT_STUECK_RE = re.compile(
    r'self\.__next_f\.push\((\[1,.*?\])\)\s*</script>', re.S)


def uebersicht_titel(html: str) -> dict[str, str]:
    """{Seitenname: Titel} aus den Daten, die in der Übersicht stecken.

    wemove.eu liefert seinen ganzen Katalog als eingebettetes JSON mit
    ("signatures": [{url, name, language, finished, …}], 2.566 Einträge am
    26.12.2026). Unfertige Seiten tragen dort denselben Platzhaltertitel wie
    auf der Seite selbst: gemessen stehen alle 337 Einträge der Merkzettel als
    Platzhalter (336) oder ohne Titel (1) darin, und keine der 1.871
    veröffentlichten Petitionen.

    ⚠️ Die ZÄHLER daneben (`total_count`, `wemove_count`) sind anders definiert
    als /progress (Rio Tinto 513.455 gegen 287.394) – nie anzeigen.

    Findet sich nichts oder ist der Aufbau anders, kommt {} zurück; dann läuft
    alles wie ohne diese Funktion."""
    titel: dict[str, str] = {}
    try:
        text = "".join(teil for m in _NEXT_STUECK_RE.finditer(html or "")
                       for teil in json.loads(m.group(1))[1:2]
                       if isinstance(teil, str))
        for m in re.finditer(r'"signatures"\s*:\s*(?=\[)', text):
            liste, _ = json.JSONDecoder().raw_decode(text, m.end())
            for e in liste:
                if not isinstance(e, dict):
                    continue
                treffer = SIGN_HREF_RE.match(str(e.get("url") or ""))
                if treffer and isinstance(e.get("name"), str):
                    titel[treffer.group(1)] = e["name"].strip()
    except (ValueError, IndexError, TypeError) as exc:
        log(f"Übersicht: eingebettete Daten nicht lesbar ({exc}) – "
            f"Entwurfsseiten werden wie bisher einzeln geprüft.")
        return {}
    return titel


def _titel_eintragen(found: dict[str, dict], html: str) -> None:
    for page, name in uebersicht_titel(html).items():
        if name and page in found:
            found[page]["titel"] = name


def _entwuerfe_vermerken(entdeckt: dict[str, dict], store: dict,
                         unbrauchbare: dict, vorher, ts: str) -> list[str]:
    """Entwurfsseiten nach der Übersicht auf den Merkzettel setzen, fertig
    gewordene SOFORT herunternehmen. Rückgabe: die Entwürfe dieses Laufs
    (kommen als `entwuerfe` ins _meta und beim nächsten Lauf als `vorher`).

    ⚠️⚠️ Der Merkzettel allein sperrte frische Seiten bis zu 30 Tage und hat
    im Oktober 2026 echte Petitionen verschluckt. Deshalb gibt der WECHSEL
    „war Entwurf → hat jetzt einen Titel" die Seite ohne Frist frei. Nur der
    Wechsel: eine Seite, deren Titel in der Übersicht echt ist und auf der
    Seite nicht, käme sonst in jedem Lauf wieder an die Reihe."""
    entwuerfe = []
    for page, info in entdeckt.items():
        titel = (info or {}).get("titel")
        if titel and PLATZHALTER_TITEL_RE.match(titel):
            if page not in store:
                unbrauchbare[page] = ts
                entwuerfe.append(page)
        elif page in (vorher or ()):
            if titel:
                unbrauchbare.pop(page, None)
            elif page in unbrauchbare:
                entwuerfe.append(page)      # Übersicht schweigt: gemerkt lassen
    # Entdeckung ganz oder teilweise ausgefallen: gemerkt lassen, bis der
    # Merkzettel-Eintrag selbst abläuft.
    return entwuerfe + [p for p in vorher or ()
                        if p not in entdeckt and p in unbrauchbare]


def discover_slugs(fetcher: core.Fetcher) -> dict[str, dict]:
    """{page_name: {}} aus Startseite + Kampagnen-Übersicht (nur *-DE)."""
    found: dict[str, dict] = {}
    sources = [("Startseite", f"{WWW_URL}/de"),
               ("Kampagnen", f"{WWW_URL}/de/campaigns")]
    prog(phase="discover", current=0, total=len(sources),
         message="Sammle Kampagnen …")
    nutzseiten = 0
    for i, (label, url) in enumerate(sources, 1):
        resp = fetcher.get(url)
        # ⚠️⚠️ Nutzseite = HTTP 200, nicht `resp.ok` (jedes status < 400).
        # `action.wemove.eu` antwortet aus dem Rechenzentrum mit 202
        # (Bot-Challenge) — genau die Lage, die „Seitenumbau?" nicht ist.
        # Begründung und Messwerte in core.entdeckung.
        nutzseiten += 1 if resp is not None and resp.status_code == 200 else 0
        added = 0
        if resp is not None and resp.ok:
            for m in SIGN_HREF_RE.finditer(resp.text):
                page = m.group(1).rstrip("/")
                if page.endswith("-DE") and page not in found:
                    found[page] = {}
                    added += 1
            _titel_eintragen(found, resp.text)
        log(f"{label}: +{added} (gesamt {len(found)}).")
        prog(current=i, total=len(sources),
             message=f"{label} geprüft · {len(found)} Kampagnen bisher")
    # Ein Melder über beide Quellen, nicht einer je Quelle. Die Messung am
    # 8.8.2026 zeigt, warum: die Startseite brachte +263, die Kampagnen-Seite
    # danach +0. Das sieht nach einem toten Zweig aus, ist aber keiner – `added`
    # oben zählt nur NEUE Slugs (page not in found), und die Übersicht listet
    # eben dieselben Kampagnen, die die Startseite schon hatte. Aus +0 lässt
    # sich hier nichts über die Gesundheit einer einzelnen Quelle ablesen.
    # Schwelle: 263 Kampagnen gemessen; 25 liegt eine Größenordnung darunter
    # und meldet damit erst, wenn BEIDE Listen nichts mehr hergeben.
    core.entdeckung("Startseite + Kampagnen-Übersicht", len(found),
                    erwartet_min=25,
                    name_en="home page + campaign overview",
                    abrufe=len(sources), abrufe_ok=nutzseiten)
    return found


# ----------------------------------------------------------------------------
# Detailseite + Live-Zähler
# ----------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# SPRACHFASSUNGEN
#
# Jeder WeMove-Slug endet auf ein Sprachkürzel; im Bestand vom 8.8.2026 tragen
# ALLE 261 die Endung „-DE". Tauscht man sie gegen „-EN", antwortet dieselbe
# Kampagne auf Englisch — an zehn zufälligen Sätzen geprüft, neun lieferten
# eine echte Übersetzung („Stoppen Sie Volkswagens gefährlichen neuen Deal" →
# „Stop Volkswagen's dangerous new deal", html lang de → en). Der zehnte war
# ein kaputter Slug (2024-5--DE), der in BEIDEN Sprachen 404 liefert.
#
# ⚠️ KOSTEN: das VERDOPPELT die Detailabrufe, und action.wemove.eu schaltet
# nach einigen Dutzend Abrufen einen Checkpoint davor (siehe scrape_petition).
# Deshalb der Schalter unten: er lässt sich abstellen, ohne den Code
# anzufassen, und DETAIL_BUDGET in run() begrenzt weiterhin den ganzen Lauf.
SPRACHSUFFIX = "-DE"
# ⚠️ ZWEI verschiedene Dinge, die man auseinanderhalten muss:
#   FREMDSPRACHEN      welche Übersetzungen an einen DEUTSCHEN Satz gehängt
#                      werden (rec["i18n"]). Bleibt bei „en" — jede weitere
#                      Sprache hier verdoppelte die Abrufe des deutschen
#                      Zweigs, und die Sprachen haben seit 4.9.2026 eigene
#                      Plattform-Einträge, in denen sie ohnehin stehen.
#   SUFFIX_JE_SPRACHE  das Slug-Suffix je Sprache. Wird von _fremd_slug() für
#                      die Übersetzungen UND von discover_sprache_slugs() für
#                      die eigenen Zweige gelesen; deshalb alle sechs.
FREMDSPRACHEN = ("en",)
SUFFIX_JE_SPRACHE = {"en": "-EN", "es": "-ES", "fr": "-FR",
                     "it": "-IT", "nl": "-NL", "pl": "-PL"}

# ⚠️⚠️ _kampagne() muss JEDES Sprachkürzel abstreifen, nicht nur "-DE".
# Am 12.8.2026 nachgerechnet (kein Abruf nötig, die Funktion selbst aufgerufen):
# solange nur "-DE" fiel, ergab dieselbe Kampagne je Sprachfassung eine ANDERE
# Kennung — „wemove:2023-03-stop-rio-tinto" gegen
# „wemove:2023-03-stop-rio-tinto-EN", 3 von 3 geprüften Paaren. Solange beide
# Sprachen in EINEM Satz lagen, fiel das nicht auf; seit es je Sprache einen
# eigenen Plattform-Eintrag gibt, wäre damit KEINE einzige Übersetzung
# verknüpft worden.
# Die sieben Sprachen sind am 12.8.2026 an wemove.eu gemessen (Umschalter:
# Deutsch, English, Español, Français, Italiano, Nederlands, Polski;
# Positivkontrolle /pl → lang="pl", /it → lang="it", Negativkontrolle
# /km → HTTP 404).
ALLE_SPRACHSUFFIXE = ("-DE", "-EN", "-ES", "-FR", "-IT", "-NL", "-PL")
WARUM_UEBERSCHRIFT = {
    "de": "Warum ist das wichtig?",
    "en": "Why is this important?",
}


def _fremd_slug(page: str, lang: str) -> str | None:
    """Slug der Fremdsprache, oder None wenn der Slug nicht dem Muster folgt."""
    suffix = SUFFIX_JE_SPRACHE.get(lang)
    if not suffix or not page.upper().endswith(SPRACHSUFFIX):
        return None
    return page[:-len(SPRACHSUFFIX)] + suffix


def _kampagne(page: str) -> str:
    """Gemeinsame Kennung aller Sprachfassungen: der Slug OHNE Sprachkürzel.

    Muss aus JEDER Sprachrichtung denselben Wert ergeben — siehe den Block
    über ALLE_SPRACHSUFFIXE."""
    oben = page.upper()
    for suffix in ALLE_SPRACHSUFFIXE:
        if oben.endswith(suffix):
            return f"wemove:{page[:-len(suffix)]}"
    return f"wemove:{page}"


_meta = core.meta_inhalt


# Meta-Namen, die wir GESEHEN und ENTSCHIEDEN haben. Was hier fehlt, meldet
# core.felder_melden() als „Neues Feld auf der Quellseite".
#
# ⚠️ Am 30.8.2026 über 11 echte Detailseiten abgelesen, nicht über eine.
# Genutzt wird davon nur ein Teil (og:description, og:image, og:title …); der
# Rest steht als bewusst VERWORFEN dabei — Seitentechnik, keine Inhalte. Ein
# Eintrag hier heißt „gesehen und entschieden", nicht „genutzt".
BEKANNTE_FELDER = {
    "description",
    "og:description",
    "og:image",
    "og:site_name",
    "og:title",
    "og:type",
    "og:url",
    "robots",
    "twitter:card",
    "twitter:image",
    "viewport",
}


def _kurztext(knoten) -> str | None:
    text = " ".join(knoten.get_text(" ", strip=True).split())
    return (text[:200] + "…") if len(text) > 200 else text or None


def parse_detail(html: str, url: str, page: str, lang: str = "de") -> dict:
    soup = BeautifulSoup(html, "html.parser")
    # Feldraum dieser Quelle sind die Meta-Tags (siehe BEKANNTE_FELDER).
    core.felder_aus_meta(soup)
    rec: dict = {}

    # Das erste h1 der Seite steckt in <noscript> ("JavaScript is disabled")
    # – noscript-Inhalte komplett ignorieren.
    for ns in soup.find_all("noscript"):
        ns.decompose()
    h1 = soup.find("h1")
    rec["title"] = (h1.get_text(" ", strip=True) if h1
                    else _meta(soup, "og:title"))
    # Merker für scrape_petition, wird dort wieder entfernt: Eine echte
    # ActionKit-Seite bringt immer ein <h1> mit, auch wenn es leer ist. Die
    # Checkpoint-Antwort bringt gar keins. Daran hängt die Unterscheidung
    # „Seite ist unbrauchbar" gegen „wir werden gerade geblockt".
    rec["_hat_h1"] = h1 is not None
    rec["image_url"] = _meta(soup, "og:image")
    rec["url"] = url

    parts = []
    art = soup.find("article")
    if art:
        # Die Sprachauswahl der Seite steht mit im <article>; ohne diesen
        # Schritt begann der Text mit „Deutsch English Français …".
        for wahl in art.select(".language-pickers"):
            wahl.decompose()
        # Notizen der Seitenbauer („Remove this if you don't want popins …").
        for notiz in art.find_all(string=lambda s: isinstance(s, Comment)):
            notiz.extract()
        parts.append(sanitize_fragment(art, BASE_URL))
    why = soup.select_one(".why-is-important--text")
    if why:
        # ⚠️ Diese Zwischenüberschrift steht NICHT auf der Seite, wir setzen sie
        # selbst. Sie muss deshalb der Sprache des Textes folgen, den sie
        # überschreibt — sonst steht ein deutscher Satz über einem englischen
        # Absatz. WeMove selbst nennt den Abschnitt auf der englischen Seite
        # „Why is this important?".
        parts.append("<h3>" + WARUM_UEBERSCHRIFT.get(lang,
                     WARUM_UEBERSCHRIFT["de"]) + "</h3>")
        parts.append(sanitize_fragment(why, BASE_URL))
    rec["description_full"] = "\n".join(p for p in parts if p) or None
    if art:
        rec["summary"] = _kurztext(art)

    m = PAGE_DATE_RE.match(page)
    if m:
        rec["start_date"] = f"{m.group(1)}-{m.group(2)}-01"

    rec["started_by"] = "WeMove Europe"
    rec["kind"] = "petition"
    return rec


def fetch_progress(fetcher: core.Fetcher, page: str) -> int | None:
    resp = fetcher.get(f"{BASE_URL}/progress/{page}")
    if resp is None or not resp.ok:
        return None
    m = PROGRESS_RE.search(resp.text.strip())
    try:
        data = json.loads(m.group(1) if m else resp.text)
    except ValueError:
        return None
    actions = (data.get("total") or {}).get("actions")
    return core.zahl(actions)


def scrape_petition(fetcher: core.Fetcher, page: str,
                    sprache: str = "de") -> tuple[str, dict | None]:
    """`sprache` ist die Hauptsprache des Datensatzes: "de" für den deutschen
    Eintrag, "en" für den englischen Zwilling (PLATFORM_EN). Sie steuert nur
    die Zwischenüberschrift und den lang-Vermerk — die Adresse ergibt sich
    ohnehin aus dem Sprachkürzel im Seitennamen."""
    url = f"{BASE_URL}/sign/{page}"
    resp = fetcher.get(url)
    if resp is None:
        return "error", None
    if resp.status_code in (404, 410):
        return "offline", None
    if resp.status_code != 200:     # auch 202, die Antwort des Bot-Schutzes
        return "error", None
    rec = parse_detail(resp.text, url, page, lang=sprache)
    hat_h1 = rec.pop("_hat_h1", False)

    # Bot-Schutz erkennen und als FEHLER behandeln, nicht als Erfolg.
    #
    # action.wemove.eu schaltet nach einigen Dutzend Abrufen einen Checkpoint
    # davor. Der antwortet nicht mit 403, sondern mit 200 bzw. 202 und einer
    # Seite ohne Inhalt - selbst robots.txt kommt dann als leeres 202. Ohne
    # diese Pruefung lief das als "online" durch: upsert schreibt zwar keine
    # leeren Werte, setzt aber last_checked, und skip_recent sperrt den
    # Datensatz danach 24 h. Am 29.7.26 hat genau das 241 von 262 Petitionen
    # blockiert, ohne dass ein einziger Text dazukam. Als "error" bleibt
    # last_checked stehen und der naechste Lauf versucht es erneut.
    #
    # Der Checkpoint wird NICHT umgangen - das waere gegen den erklaerten
    # Willen des Betreibers. Die Antwort ist, weniger und langsamer zu fragen
    # (siehe DETAIL_BUDGET in run()).
    titel = (rec.get("title") or "").strip()
    if not titel and not rec.get("description_full") and not hat_h1:
        return "error", None

    # "unbrauchbar": die Seite ANTWORTET vollständig, taugt aber nicht als
    # Petition — leerer Titel (z. B. /sign/2023-10--DE) oder der Platzhalter
    # unfertiger ActionKit-Seiten („Enter a Title for <seitenname>", am 4.8.26
    # zwanzigmal in der App: …michal-test12…, …postactiontest3…, …JOLANTA-
    # TESTING…). Das ist ausdrücklich KEIN Fehler:
    #
    #   Genau hier lag der eigentliche Schaden. Solche Seiten galten als
    #   "error", `known` sortiert Datensaetze ohne Volltext nach VORN, und
    #   ABBRUCH_NACH_FEHLERN bricht nach fünf Fehlschlägen in Folge ab. Die
    #   toten Seiten standen also am Anfang der Warteschlange und beendeten
    #   jeden Lauf, bevor eine einzige lebende Kampagne an die Reihe kam.
    #   Ergebnis (4.8.26 gemessen): 188 von 208 Datensaetzen hatten seit ihrer
    #   Anlage am 6.7.26 nie ein `last_checked` — sie wurden nie erreicht.
    #   Als Checkpoint gewertet wurde dabei ein Zustand, der keiner war.
    #
    # Der Aufrufer stempelt solche Seiten nur mit `last_checked` ab, damit sie
    # 24 h lang aus der Warteschlange sind, und zählt sie NICHT als Fehler.
    if not titel or PLATZHALTER_TITEL_RE.match(titel):
        return "unbrauchbar", None
    sig = fetch_progress(fetcher, page)
    if sig is not None:
        rec["signatures"] = sig
        rec["goal"] = _goal_for(sig)

    i18n.setze_hauptsprache(rec, sprache)
    # Sprachneutral: _kampagne() streicht JEDES Sprachkürzel, beide Fassungen
    # ergeben denselben Wert. Genau daran hängt die Verknüpfung „gleiche
    # Kampagne, andere Sprache" zwischen den beiden Plattform-Einträgen.
    rec["campaign_id"] = _kampagne(page)
    if sprache == "de":
        # Die zweite Fassung IN denselben Satz zu holen, lohnt nur noch für
        # den deutschen Eintrag; seit es PLATFORM_EN gibt, entsteht die
        # englische Fassung als eigener Satz und wird über campaign_id
        # verknüpft.
        _fremdsprachen_holen(fetcher, rec, page)
    return "online", rec


def _fremdsprachen_holen(fetcher: core.Fetcher, rec: dict, page: str) -> None:
    """Die übrigen Sprachfassungen an `rec` hängen.

    Fehlschläge kosten hier nur die Übersetzung, nie den Datensatz — die
    deutsche Fassung steht zu diesem Zeitpunkt schon fest. Der Zustand wird
    trotzdem festgehalten, weil „abgerufen und nicht vorhanden" etwas anderes
    ist als „nicht abgerufen"; nur das Erste rechtfertigt das Abzeichen in der
    App (siehe i18n_helfer)."""
    # Fremdsprachen sind abschaltbar (siehe i18n_helfer) — der
    # Tageslauf verzichtet darauf, ein eigener Lauf holt sie nach.
    if not i18n.aktiv():
        return
    for lang in FREMDSPRACHEN:
        fremd_page = _fremd_slug(page, lang)
        if not fremd_page:
            i18n.setze_sprachfassung(rec, lang, "ungeklärt")
            continue
        url = f"{BASE_URL}/sign/{fremd_page}"
        resp = fetcher.get(url)
        if resp is None or not resp.ok:
            i18n.setze_sprachfassung(
                rec, lang,
                "fehlt" if resp is not None
                and resp.status_code in (404, 410) else "ungeklärt")
            continue
        fremd = parse_detail(resp.text, url, fremd_page, lang)
        hat_h1 = fremd.pop("_hat_h1", False)
        f_titel = (fremd.get("title") or "").strip()
        # Dieselbe Messlatte wie oben für die deutsche Seite: ohne <h1> ist es
        # der Checkpoint (ungeklärt), mit <h1> aber ohne brauchbaren Titel ist
        # es eine unfertige ActionKit-Seite — die gibt es dann wirklich nicht
        # als lesbare Kampagne.
        if not hat_h1:
            i18n.setze_sprachfassung(rec, lang, "ungeklärt")
        elif not f_titel or PLATZHALTER_TITEL_RE.match(f_titel):
            i18n.setze_sprachfassung(rec, lang, "fehlt")
        else:
            i18n.setze_sprachfassung(rec, lang, "vorhanden", fremd)


# ----------------------------------------------------------------------------
# Ein Zählerstand für alle Sprachfassungen
# ----------------------------------------------------------------------------
# /progress zählt je KAMPAGNE, nicht je Sprachseite. Belegt am 26.12.2026:
#   - live: ICC -EN und -DE beide 168.645, während unser Bestand für -EN noch 4
#     zeigte (die 4 war kein Platzhalter, sondern der Stand vom Anlagetag);
#   - Zeitreihen: 4.261 von 4.278 Sprachpaaren, die binnen 48 h gemessen
#     wurden, gleich (±2 %); die 17 übrigen sind Kampagnen im steilen Anstieg;
#   - über alle Sprachen in EINE Zeitachse gelegt, fällt der Zähler nie um mehr
#     als 2 Unterschriften.
# Probekampagnen („…-trial-…", „…icc2-…") haben eigene Kennungen und eigene
# Zähler (674 bzw. 782) und werden deshalb nie mit der echten vermischt.
#
# Daraus folgt die Schutzregel: ein Zähler fällt nicht. Liegt der jüngste Stand
# einer Seite deutlich UNTER einem älteren derselben Kampagne, hängt sie nicht
# am gemeinsamen Zähler (oder die Antwort war falsch) – sie gibt nichts weiter
# und bekommt nichts.
RUECKGANG_ANTEIL = 0.01
RUECKGANG_SOCKEL = 2


def _zeit(wert) -> _dt.datetime | None:
    try:
        t = _dt.datetime.fromisoformat(str(wert))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=_dt.timezone.utc)
    # Ein Stempel aus der Zukunft gewänne sonst für immer.
    if t > _dt.datetime.now(_dt.timezone.utc) + _dt.timedelta(days=1):
        return None
    return t


def _messungen(rec: dict) -> list[tuple]:
    """Die EIGENEN Messungen einer Seite als [(Zeit, Zahl, Stempel)], älteste
    zuerst. Ein übernommener Stand steht nie darin. `last_checked` zählt nicht:
    es wird auch gesetzt, wenn die Seite kam und /progress nicht."""
    punkte = []
    for h in rec.get("signatures_history") or []:
        if not isinstance(h, dict):
            continue
        t, n = _zeit(h.get("checked_at")), h.get("count")
        if t and isinstance(n, int) and not isinstance(n, bool):
            punkte.append((t, n, h["checked_at"]))
    punkte.sort(key=lambda p: p[0])
    # Unverändert nachgemessen: die Zeitreihe führt nur Änderungen.
    t = _zeit(rec.get("zaehler_geprueft"))
    if punkte and t and t > punkte[-1][0]:
        punkte.append((t, punkte[-1][1], rec["zaehler_geprueft"]))
    return punkte


def _fremde_bestaende(lang: str) -> dict[str, dict]:
    """{Zweig: Sätze} der ANDEREN Sprachen, nur gelesen.

    ⚠️ Nicht core.load_store: das benennt eine unlesbare Datei um – in einem
    fremden Bestand wäre das ein Schreibzugriff."""
    bestaende = {}
    for l in ("de",) + FREMDZWEIGE:
        if l == lang:
            continue
        datei = DATA_FILE if l == "de" else _sprach_dateien(l)[0]
        try:
            daten = json.loads(datei.read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue
        except (OSError, ValueError) as exc:
            log(f"Zählerstände: {datei} nicht lesbar ({exc}) – ohne sie weiter.")
            continue
        if isinstance(daten, dict):
            bestaende["wemove" if l == "de" else f"wemove_{l}"] = daten
    return bestaende


def _kampagnen_staende(store: dict, lang: str, fremd: dict) -> dict:
    """{Seite aus `store`: jüngster Stand ihrer Kampagne} als
    (Zeit, Zahl, Stempel, Zweig, Seite). Seiten, die ihrem gemeinsamen Zähler
    widersprechen, fehlen darin."""
    eigen = "wemove" if lang == "de" else f"wemove_{lang}"
    kampagnen: dict[str, list] = {}
    for zweig, saetze in {**fremd, eigen: store}.items():
        for page, rec in saetze.items():
            if page != "_meta" and isinstance(rec, dict):
                kampagnen.setdefault(_kampagne(page), []).append(
                    (zweig, page, _messungen(rec)))
    staende = {}
    for seiten in kampagnen.values():
        alle = [p for _, _, punkte in seiten for p in punkte]
        einig = []
        for zweig, page, punkte in seiten:
            if punkte:
                t, n, _ = punkte[-1]
                hoechst = max(p[1] for p in alle if p[0] <= t)
                if n < hoechst * (1 - RUECKGANG_ANTEIL) - RUECKGANG_SOCKEL:
                    continue
            einig.append((zweig, page, punkte))
        belegt = [(*punkte[-1], zweig, page)
                  for zweig, page, punkte in einig if punkte]
        if belegt:
            juengster = max(belegt, key=lambda b: (b[0], b[1]))
            for zweig, page, _ in einig:
                if zweig == eigen:
                    staende[page] = juengster
    return staende


def _zahl_setzen(rec: dict, zahl: int | None) -> None:
    if zahl is None:
        rec.pop("signatures", None)
        rec.pop("goal", None)
    else:
        rec["signatures"], rec["goal"] = zahl, _goal_for(zahl)


def zaehler_teilen(store: dict, staende: dict) -> int:
    """Übernimmt je Seite den jüngsten Stand ihrer Kampagne. Rückgabe: Zahl
    der geänderten Sätze.

    Geschrieben werden nur `signatures`, `goal` und die Herkunft in
    `signatures_von`. Zeitreihe und `last_checked` bleiben unberührt: diese
    Seite hat niemand abgerufen."""
    geaendert = 0
    for page, rec in store.items():
        if not isinstance(rec, dict) or rec.get("status") == "offline":
            continue
        eigene = _messungen(rec)
        eigener = eigene[-1] if eigene else None
        zahl = rec.get("signatures")
        stand = staende.get(page)
        if (stand and stand[4] != page and stand[1] != (eigener or (0, None))[1]
                and (eigener is None or stand[0] > eigener[0])):
            # Eine Zahl ohne eigene Messung und ohne Herkunft (Handkorrektur
            # vom 22.12.2026) hat kein Datum – sie wird nur überboten.
            if ("signatures_von" not in rec and isinstance(zahl, int)
                    and zahl > stand[1]
                    and (eigener is None or zahl != eigener[1])):
                continue
            _zahl_setzen(rec, stand[1])
            rec["signatures_von"] = {"zweig": stand[3], "seite": stand[4],
                                     "checked_at": stand[2]}
        elif rec.pop("signatures_von", None):
            _zahl_setzen(rec, eigener[1] if eigener else None)
        geaendert += rec.get("signatures") != zahl
    if geaendert:
        log(f"{geaendert} Zählerstand/-stände aus anderen Sprachfassungen "
            f"derselben Kampagne übernommen.")
    return geaendert


def _einpflegen(store: dict, page: str, rec: dict, status: str,
                ts: str) -> None:
    """core.upsert, ohne dass eine nicht gemessene Zahl in die Zeitreihe kommt.

    ⚠️ Fehlt `rec` die Zahl (Seite da, /progress nicht), nimmt upsert die aus
    dem Bestand und schreibt sie als Messung von JETZT fest. Bei einer
    übernommenen Zahl wäre das erfunden. Deshalb steht währenddessen die
    letzte eigene Messung im Satz."""
    alt = store.get(page)
    gemessen = "signatures" in rec
    merk = None
    if alt and gemessen:
        alt.pop("signatures_von", None)
    elif alt and status == "online":
        merk = {f: alt[f] for f in ("signatures", "goal") if f in alt}
        eigene = _messungen(alt)
        _zahl_setzen(alt, eigene[-1][1] if eigene else None)
    core.upsert(store, page, rec, {}, status, ts, f"{BASE_URL}/sign/{page}")
    if merk is not None:
        store[page].update(merk)
    if gemessen:
        store[page]["zaehler_geprueft"] = ts


# ----------------------------------------------------------------------------
# Ablauf eines Laufs
# ----------------------------------------------------------------------------
SPRACHAUSWAHL_RE = re.compile(r"\A<p>(.*?)</p>\s*<ul>(.*?)</ul>\s*", re.S)


def sprachauswahl_entfernen(store: dict) -> int:
    """Bis zum 27.12.2026 las parse() die Sprachauswahl der Seite als Anfang
    des Textes mit („English Français Deutsch …“). Sie steckt im Bestand immer
    als Absatz mit der eigenen Sprache plus Liste mit Links auf die anderen
    Fassungen und lässt sich ohne Abruf herausnehmen. Liefert die Zahl der
    bereinigten Sätze."""
    n = 0
    for rec in store.values():
        voll = rec.get("description_full") or ""
        m = SPRACHAUSWAHL_RE.match(voll)
        if not m:
            continue
        links = BeautifulSoup(m[2], "html.parser").find_all("a")
        eigene = BeautifulSoup(m[1], "html.parser").get_text(strip=True)
        if (not links or len(eigene) > 25 or
                not all(SIGN_HREF_RE.match(a.get("href") or "") for a in links)):
            continue
        rec["description_full"] = voll = voll[m.end():]
        for titel in WARUM_UEBERSCHRIFT.values():     # Kurztext nur aus dem Aufruf
            voll = voll.split(f"<h3>{titel}</h3>")[0]
        rec["summary"] = _kurztext(BeautifulSoup(voll, "html.parser"))
        n += 1
    if n:
        log(f"Sprachauswahl aus {n} gespeicherten Texten entfernt.")
    return n


def _warteschlange(store: dict, neu: list[str], bekannte: list[str],
                   staende: dict, gescheitert: dict) -> list[str]:
    """Reihenfolge der Abrufe: neue Kampagnen, dann bekannte mit dem ältesten
    Stand zuerst. Der Bot-Schutz beendet fast jeden Lauf vorzeitig, also
    entscheidet die Reihenfolge, was überhaupt drankommt.

    Hat eine andere Sprache einen frischen Stand, rückt die Seite um EINEN
    eigenen Prüfabstand nach hinten. Mehr nicht: der Altersmelder
    (monitor.melde_veraltete_unterschriften) warnt ab dem 2,3-Fachen.

    `gescheitert` {Seite: Fehlversuche}: jeder weitere Fehlversuch macht eine
    bekannte Seite scheinbar jünger, um 1, 3, 6, 10 … Tage. Eine gesunde, die
    nur in eine Sperre geriet, ist so nach wenigen Tagen wieder dran; eine
    dauerhaft kaputte immer seltener. Fünf kaputte am Anfang beendeten sonst
    jeden Lauf, bevor eine lebende drankommt (so stand der Zweig im Juli 2026).
    Wer trotzdem noch vor allen anderen stünde (neue Kampagnen ohne Alter,
    lange kaputte), wird eingestreut: je eine nach zwei anderen, der Reihe
    nach."""
    nie = _dt.datetime.min.replace(tzinfo=_dt.timezone.utc)

    def alter(page):
        geprueft = _zeit((store.get(page) or {}).get("last_checked")) or nie
        n = gescheitert.get(page, 0)
        if n and geprueft is not nie:
            geprueft += _dt.timedelta(days=min(n * (n + 1) // 2, 3650))
        stand = staende.get(page)
        if not stand or geprueft is nie:
            return geprueft
        return max(geprueft, min(stand[0], geprueft + _dt.timedelta(
            hours=core.min_interval_fuer(store[page]))))

    reihe = list(neu) + sorted(bekannte, key=alter)
    # Von den bekannten nur, wer auch nach dem Aufschub noch VOR allen steht,
    # die nie scheiterten: das sind die, die den Lauf versperren könnten.
    frei = [alter(p) for p in bekannte if p not in gescheitert]
    grenze = min(frei) if frei else None
    neue = set(neu)
    vorn = {p for p in reihe if p in gescheitert
            and (p in neue or grenze is None or alter(p) < grenze)}
    gut = [p for p in reihe if p not in vorn]
    # `gescheitert` steht in der Reihenfolge des letzten Versuchs.
    spaet = [p for p in gescheitert if p in vorn]
    schlange = []
    while gut or spaet:
        schlange += gut[:2] + spaet[:1]
        del gut[:2], spaet[:1]
    return schlange


def _abarbeiten(args, store: dict, neu: list[str], lang: str, fetcher,
                merk: dict, save, ts: str, staende: dict) -> int:
    """Ruft die Warteschlange ab; Rückgabe: Zahl der beantworteten Abrufe.
    `merk` ist das _meta-Zusatzwissen des Zweigs (Merkzettel, Gescheiterte)."""
    bekannt = bool(store) and not args.no_recheck and not args.limit
    # Nur Fällige: Übersprungene dazwischen rückten die Gescheiterten sonst
    # wieder zu fünf in Folge zusammen.
    faellig = ([p for p in store if not core.skip_recent(store[p], args)]
               if bekannt else [])
    schlange = _warteschlange(store, neu, faellig, staende,
                              merk["gescheitert"])
    log(f"{len(neu)} neue Kampagne(n) ({lang})"
        + (f", danach {len(faellig)} fällige von {len(store)} bekannten"
           if bekannt else "") + ".")
    prog(phase="scrape", current=0, total=len(schlange), message="Beginne …")
    neue = set(neu)
    erfolge = fehler_in_folge = unbrauchbar = 0
    fehlschlaege = {p: n for p, n in merk["gescheitert"].items()
                    if p in store or p in neue}
    for k, page in enumerate(schlange, 1):
        if erfolge >= DETAIL_BUDGET:
            log(f"  Budget von {DETAIL_BUDGET} Abrufen erreicht – "
                f"Rest folgt beim nächsten Lauf.")
            break
        prog(current=k, total=len(schlange), message=page)
        if page not in neue and core.skip_recent(store.get(page), args):
            continue
        status, rec = scrape_petition(fetcher, page, sprache=lang)
        if status == "error":
            # Herausnehmen und hinten anstellen, siehe _warteschlange.
            fehlschlaege[page] = fehlschlaege.pop(page, 0) + 1
            fehler_in_folge += 1
            if fehler_in_folge >= ABBRUCH_NACH_FEHLERN:
                log(f"  {fehler_in_folge} Fehlschläge in Folge – vermutlich "
                    f"der Checkpoint von WeMove. Lauf hier beendet; der "
                    f"Rest folgt beim nächsten Mal.")
                break
            continue
        # Ab hier hat der Host geantwortet, wir sind also NICHT geblockt.
        fehler_in_folge = 0
        fehlschlaege.pop(page, None)
        erfolge += 1
        if status == "unbrauchbar":
            # Test- und Entwurfsseiten entstehen nicht als Satz, und ein
            # vorhandener wird ENTFERNT, nicht abgestempelt (8.8.2026: 54
            # solcher Sätze standen als „online" im Bestand). Der Merkzettel
            # hält sie danach aus der Warteschlange.
            unbrauchbar += 1
            merk["unbrauchbare"][page] = ts
            store.pop(page, None)
        else:
            _einpflegen(store, page, rec or {}, status, ts)
            if status == "offline":
                log(f"  OFFLINE: {page}")
        save()
    if unbrauchbar:
        log(f"  {unbrauchbar} Seite(n) ohne brauchbaren Titel "
            f"(Test-/Entwurfsseiten) – auf dem Merkzettel, nicht als Fehler "
            f"gewertet.")
    # Ein ausgelassener Host sagt nichts über die Seiten; dann bleibt die
    # Liste, wie sie war, und neue Kampagnen rutschen nicht nach hinten.
    if not core.host_gesperrt():
        merk["gescheitert"] = fehlschlaege
    return erfolge


def _merk_laden(data_file: Path) -> dict:
    """Was der Zweig über Läufe hinweg im _meta mitführt. Muss bei JEDEM
    Speichern mitgehen: save_store baut _meta neu auf."""
    meta = core.load_meta(data_file)
    return {
        "unbrauchbare": {
            p: z for p, z in dict(meta.get("unbrauchbare") or {}).items()
            if not _merk_abgelaufen(z, p)},
        "entwuerfe": list(meta.get("entwuerfe") or []),
        "gescheitert": (dict(meta["gescheitert"]) if isinstance(
            meta.get("gescheitert"), dict) else {}),
    }


def _neue_seiten(entdeckt: dict, store: dict, merk: dict, args,
                 ts: str) -> list[str]:
    unbrauchbare = merk["unbrauchbare"]
    merk["entwuerfe"] = _entwuerfe_vermerken(
        entdeckt, store, unbrauchbare, merk["entwuerfe"], ts)
    uebersprungen = [p for p in entdeckt
                     if p not in store and p in unbrauchbare]
    if uebersprungen:
        log(f"{len(uebersprungen)} bekannte Test-/Entwurfsseite(n) "
            f"übersprungen, davon {len(merk['entwuerfe'])} laut Übersicht.")
    neu = [p for p in entdeckt if p not in store and p not in unbrauchbare]
    return neu[:args.limit] if args.limit else neu


def run(args) -> None:
    store = core.load_store(DATA_FILE)
    sprachauswahl_entfernen(store)
    fetcher = core.Fetcher(delay=args.delay, headers=FETCH_HEADERS)
    ts = now_iso()

    # Merkzettel unbrauchbarer Seiten. Ohne ihn kosteten Test- und
    # Entwurfsseiten am 8.8.2026 54 von 120 Abrufen je Lauf. Er läuft ab
    # (_merk_abgelaufen), damit eine später ausgefüllte Seite zurückkommt.
    merk = _merk_laden(DATA_FILE)

    # ⚠️⚠️ Die Kennung braucht KEINEN Abruf. `_kampagne()` ist eine reine
    # Funktion des Seitennamens, und der Seitenname IST der Schlüssel im
    # Bestand — sie lässt sich also für jeden vorhandenen Satz sofort
    # ausrechnen.
    #
    # Am 12.8.2026 teuer gelernt: nach dem Umbau auf eigene Sprach-Einträge
    # fehlte 222 von 241 Sätzen die Kennung, weil sie nur beim erfolgreichen
    # DETAILABRUF geschrieben wurde. Ein Aufhollauf schaffte 21 Sätze, dann
    # stoppte ihn der Checkpoint („5 Fehlschläge in Folge") — neun weitere
    # Läufe wären nötig gewesen, alle gegen eine Seite, die uns ausdrücklich
    # bremst. Hier kostet dasselbe null Abrufe.
    #
    # Gefahrlos, weil nur GESETZT und nie überschrieben wird: der Trockenlauf
    # über den echten Bestand ergab 189 neue und 0 abweichende Werte.
    nachgetragen = 0
    for page, satz in store.items():
        if not satz.get("campaign_id"):
            satz["campaign_id"] = _kampagne(page)
            nachgetragen += 1
    if nachgetragen:
        log(f"{nachgetragen} Kennung(en) ohne Abruf nachgetragen.")

    def save(quiet=True, **extra):
        core.save_store(store, DATA_FILE, extra_meta={**merk, **extra},
                        quiet=quiet)

    fremd = _fremde_bestaende("de")
    log("Sammle Kampagnen (Startseite + Übersicht) …")
    discovered = discover_slugs(fetcher)
    # Vorläufiger Wert, überlebt jeden Abbruch; der Abschluss-Save ersetzt ihn
    # durch len(erreichbar) (s. save_store: _TLS.lauf_meta, 24.8.2026).
    # ⚠️ Die Bilanz bekommt die VOLLE Entdeckung, nicht `erreichbar`. Die
    # unbrauchbaren hier abzuziehen war die alte Notlösung, um den Balken grün
    # zu bekommen — sie versteckte, wie viele Testseiten die Quelle mitliefert.
    # Jetzt werden sie über das Register `unbrauchbare` einsortiert und
    # ausgewiesen; der Nenner bleibt ehrlich.
    core.entdeckt_setzen(discovered)
    new_pages = _neue_seiten(discovered, store, merk, args, ts)
    _abarbeiten(args, store, new_pages, "de", fetcher, merk, save, ts,
                _kampagnen_staende(store, "de", fremd))
    zaehler_teilen(store, _kampagnen_staende(store, "de", fremd))

    # Einmal je Lauf, VOR dem Abschluss-Save — sonst fehlte
    # der Befund im _meta und damit im Dashboard.
    core.felder_melden(BEKANNTE_FELDER)

    neu = lauf.neue_melden(store, ts, "Kampagne(n)")
    # „available" ist der Maßstab des Vollständigkeitsbalkens. Gezählt wird,
    # was überhaupt eine Petition werden kann — die bekannten Test- und
    # Entwurfsseiten gehören nicht dazu. Sonst stünde WeMove dauerhaft bei
    # 209 von 263 = 79 % und meldete Rückstand für einen korrekten Zustand.
    erreichbar = [p for p in discovered if p not in merk["unbrauchbare"]]
    lauf.abschluss(PLATFORM, save, neu, len(erreichbar), "WeMove Europe")


def check(fetcher):
    return core.check_source(fetcher, f"{WWW_URL}/de/campaigns", SIGN_HREF_RE, 20,
                             "Kampagnen-Links")

PLATFORM = Platform(
    key="wemove",
    openness=3,
    openness_wunsch="Kampagnen samt Archiv sind verlinkt, der Unterschriftenstand "
                    "liegt aber auf einem eigenen Progress-Endpunkt. Aus Rechenzentren "
                    "heraus antwortet action.wemove.eu mit HTTP 202 statt mit Inhalt, "
                    "von gewöhnlichen Anschlüssen aus nicht. Der Zähler im HTML der "
                    "Kampagnenseite würde den zweiten Abruf sparen.",
    openness_note="Mittel: Kampagnen inkl. Archiv verlinkt, aber Zähler nur über "
                  "separaten Progress-Endpoint und gedrosselte Antworten bei "
                  "Serien-Abrufen.",
    openness_note_en="Moderate: campaigns including the archive are linked, "
                     "but counts only come from a separate progress endpoint, "
                     "and responses are throttled on series of requests.",
    name="WeMove Europe",
    eyebrow="WeMove Europe · Kampagnen (deutsch)",
    source_url="https://wemove.eu/de/campaigns",
    data_file=DATA_FILE,
    html_file=HTML_FILE,
    run=run,
    check=check,
)


# ----------------------------------------------------------------------------
# Der englische Eintrag
# ----------------------------------------------------------------------------
# Am 12.8.2026 an der echten Übersicht gemessen: wemove.eu/en/campaigns listet
# den GANZEN mehrsprachigen Katalog — 2.288 Adressen, davon 666 auf „-EN",
# 268 „-FR", 254 „-ES", 249 „-DE", 237 „-IT", 209 „-NL". Nach campaign_id
# gruppiert sind das 1.056 Kampagnen:
#
#     mit deutscher Fassung   248
#     mit englischer Fassung  666
#     MIT BEIDEN              197   <- so viele Sprachpaare sind zu erwarten
#     nur englisch            469
#     nur deutsch              51
#
# ⚠️⚠️ Diese 197 gibt es NUR mit der reparierten _kampagne(): mit der alten
# Fassung, die bloß „-DE" strich, waren es gemessen **0** — englische Seiten
# behielten ihr „-EN" und trafen nie auf ihr deutsches Gegenstück.
#
# ⚠️ 666 Kampagnen bei DETAIL_BUDGET = 120 heißt: der Bestand füllt sich über
# mehrere Läufe. Das ist dieselbe Lage wie im deutschen Zweig und kein Fehler —
# nur darf niemand nach dem ersten Lauf „da fehlen ja welche" melden.
# ----------------------------------------------------------------------------
# Fremdsprachige Zweige (4.9.2026 von „nur englisch" verallgemeinert)
# ----------------------------------------------------------------------------
# Bis dahin gab es EINEN fremdsprachigen Zweig, und alles Englische steckte in
# eigenen Konstanten und einer eigenen run_en(). Fünf weitere Sprachen als
# Kopien davon wären fünf Gelegenheiten gewesen, sie auseinanderlaufen zu
# lassen. Jetzt hängt alles am Sprachkürzel.
#
# Die sieben Sprachen sind am 12.8.2026 an wemove.eu gemessen (Umschalter:
# Deutsch, English, Español, Français, Italiano, Nederlands, Polski;
# Positivkontrolle /pl → lang="pl", /it → lang="it", Negativkontrolle
# /km → HTTP 404) — siehe ALLE_SPRACHSUFFIXE oben.
#
# ⚠️⚠️ KOSTEN, unbedingt lesen: die Detailseiten liegen hinter einem
# Checkpoint, DETAIL_BUDGET deckelt bei 120 erfolgreichen Abrufen je Lauf, und
# der englische Zweig ist zusätzlich aus der CI gesperrt (HTTP 202). Nach drei
# Wochen standen dort 8 von 692 Sätzen. Jede weitere Sprache teilt dasselbe
# Budget. Der Nutzer hat das am 4.9.2026 ausdrücklich in Kauf genommen: der
# Code soll bereitstehen, wenn der Engpass fällt.
FREMDZWEIGE = ("en", "es", "fr", "it", "nl", "pl")


def _sprach_dateien(lang: str) -> tuple[Path, Path]:
    return (Path(f"wemove_{lang}_petitions.json"),
            Path(f"wemove_{lang}_petitions.html"))


def _sprach_headers(lang: str) -> dict:
    return dict(FETCH_HEADERS, **{"Accept-Language": f"{lang};q=0.9"})


def discover_sprache_slugs(fetcher: core.Fetcher, lang: str) -> dict[str, dict]:
    """{page_name: {}} aus Startseite + Kampagnen-Übersicht EINER Sprache."""
    suffix = SUFFIX_JE_SPRACHE[lang]
    found: dict[str, dict] = {}
    sources = [(f"Startseite ({lang})", f"{WWW_URL}/{lang}"),
               (f"Kampagnen ({lang})", f"{WWW_URL}/{lang}/campaigns")]
    prog(phase="discover", current=0, total=len(sources),
         message=f"Sammle Kampagnen ({lang}) …")
    nutzseiten = 0
    for i, (label, url) in enumerate(sources, 1):
        resp = fetcher.get(url)
        # ⚠️⚠️ HTTP 200, nicht `resp.ok` — siehe core.entdeckung. Gerade die
        # Sprachzweige treffen das 202-Fenster: welche gesperrt sind, ist eine
        # Funktion der Rundlaufposition, nicht des Zweigs.
        nutzseiten += 1 if resp is not None and resp.status_code == 200 else 0
        added = 0
        if resp is not None and resp.ok:
            for m in SIGN_HREF_RE.finditer(resp.text):
                page = m.group(1).rstrip("/")
                if page.upper().endswith(suffix) and page not in found:
                    found[page] = {}
                    added += 1
            _titel_eintragen(found, resp.text)
        log(f"{label}: +{added} (gesamt {len(found)}).")
        prog(current=i, total=len(sources),
             message=f"{label} geprüft · {len(found)} Kampagnen bisher")
    # Englisch am 12.8.2026 gemessen: 666. Die Schwelle liegt eine
    # Größenordnung darunter und meldet erst, wenn beide Listen praktisch
    # nichts hergeben.
    # ⚠️ Für die fünf neuen Sprachen ist der Sockel NICHT gemessen — sie sind
    # am 4.9.2026 dazugekommen, ohne dass je ein Lauf stattfand. Dieselbe
    # Schwelle ist deshalb eine Annahme; steht sie zu hoch, meldet der erste
    # Lauf einen Fehlalarm statt eines Befunds. Nach dem ersten echten Lauf
    # gehört sie je Sprache nachgezogen.
    core.entdeckung(f"Startseite + Kampagnen-Übersicht ({lang})", len(found),
                    erwartet_min=25,
                    name_en=f"home page + campaign overview ({lang})",
                    abrufe=len(sources), abrufe_ok=nutzseiten)
    return found


def discover_en_slugs(fetcher: core.Fetcher) -> dict[str, dict]:
    """Rückwärtskompatibler Name für den englischen Zweig."""
    return discover_sprache_slugs(fetcher, "en")


EN_DATA_FILE, EN_HTML_FILE = _sprach_dateien("en")
EN_SPRACHSUFFIX = "-EN"
FETCH_HEADERS_EN = _sprach_headers("en")


def run_sprache(args, lang: str = "en") -> None:
    """Ein fremdsprachiger Zweig. `lang` bestimmt Bestandsdatei, Kopfzeilen,
    Entdeckung und die Hauptsprache der Datensätze.

    ⚠️ War bis 4.9.2026 run_en() mit fest verdrahtetem Englisch. Fünf Kopien
    davon wären fünf Gelegenheiten gewesen, sie auseinanderlaufen zu lassen."""
    data_file, _ = _sprach_dateien(lang)
    store = core.load_store(data_file)
    sprachauswahl_entfernen(store)
    fetcher = core.Fetcher(delay=args.delay, headers=_sprach_headers(lang))
    ts = now_iso()

    merk = _merk_laden(data_file)

    def save(quiet=True, **extra):
        core.save_store(store, data_file, extra_meta={**merk, **extra},
                        quiet=quiet)

    fremd = _fremde_bestaende(lang)
    entdeckt = discover_sprache_slugs(fetcher, lang)
    core.entdeckt_setzen(entdeckt)   # überlebt Abbruch, trägt die Bilanz
    neu_slugs = _neue_seiten(entdeckt, store, merk, args, ts)
    erfolge = _abarbeiten(args, store, neu_slugs, lang, fetcher, merk, save,
                          ts, _kampagnen_staende(store, lang, fremd))
    zaehler_teilen(store, _kampagnen_staende(store, lang, fremd))

    neu = lauf.neue_melden(store, ts, f"Kampagne(n) ({lang})")
    # Einmal je Lauf, VOR dem Abschluss-Save — sonst fehlte der Befund im
    # _meta und damit im Dashboard. ⚠️⚠️ Ohne diesen Aufruf blieb die
    # Feldernte in `_TLS.felder` stehen und erschien beim nächsten Zweig, der
    # meldet (monitor.py läuft in EINEM Thread, geleert wird erst beim
    # Melden) — gemessen am 6.10.2026, betraf alle sechs Sprachzweige.
    core.felder_melden(BEKANNTE_FELDER)
    lauf.abschluss(PLATFORM_JE_SPRACHE[lang], save, neu, len(entdeckt),
                   f"WeMove {lang}, {erfolge} Detailabruf(e) erfolgreich")


def run_en(args) -> None:
    """Rückwärtskompatibler Name für den englischen Zweig."""
    run_sprache(args, "en")


def check_sprache(fetcher, lang: str = "en"):
    return core.check_source(fetcher, f"{WWW_URL}/{lang}/campaigns",
                             SIGN_HREF_RE, 3, "Kampagnen")


def check_en(fetcher):
    return check_sprache(fetcher, "en")


# ----------------------------------------------------------------------------
# Ein Plattform-Eintrag je Sprache
# ----------------------------------------------------------------------------
# ⚠️ Die Namen stehen hier in der JEWEILIGEN Sprache („WeMove Europe
# (Español)"), nicht übersetzt — so heißt der Umschalter auf wemove.eu, und
# ein Nutzer, der Spanisch sucht, erkennt „Español" auch dann, wenn die App
# gerade deutsch läuft.
SPRACHNAME = {"en": "English", "es": "Español", "fr": "Français",
              "it": "Italiano", "nl": "Nederlands", "pl": "Polski"}
# ⚠️ Der Offenheitstext gilt für ALLE fremdsprachigen Zweige gleichermaßen:
# dieselbe Übersicht, derselbe Checkpoint, dasselbe Budget.
_FREMD_NOTE = ("Mittel: die Kampagnen-Übersicht ist offen und listet sogar den "
               "ganzen mehrsprachigen Katalog, aber die Detailseiten liegen "
               "hinter einem Checkpoint, der nach einigen Dutzend Abrufen "
               "greift. Der Bestand füllt sich deshalb über mehrere Läufe.")
# Wortgleich aus webapp/platforms.js (IIFE am Dateiende, eine Fassung für
# alle fünf fremdsprachigen Zweige).
_FREMD_NOTE_EN = ("Moderate: the campaign overview is open and even lists the "
                  "entire multilingual catalogue, but the detail pages sit "
                  "behind a checkpoint that kicks in after a few dozen "
                  "requests. The record therefore fills up across several "
                  "runs.")
# ⚠️ EINE Ausnahme, und sie ist kein Versehen: für „wemove_en" führt
# platforms.js einen EIGENEN englischen Satz — er nennt die Übersicht
# ausdrücklich „English". Deutsch teilen sich alle sechs Zweige _FREMD_NOTE,
# englisch tun es nur fünf. Wer hier vereinheitlicht, weicht von der Fassung
# ab, die englische Nutzer in der App sehen.
_NOTE_EN_JE_SPRACHE = {
    "en": ("Moderate: the English campaign overview is open and even "
           "lists the entire multilingual catalogue, but the detail "
           "pages sit behind a checkpoint that kicks in after a few "
           "dozen requests. The record therefore fills up across "
           "several runs."),
}
_FREMD_WUNSCH = ("Die Übersicht ist offen und listet den ganzen mehrsprachigen "
                 "Katalog. Die Detailseiten laufen aber nach einigen Dutzend "
                 "Abrufen in einen Checkpoint; im englischen Bestand standen "
                 "nach drei Wochen erst 8 von rund 692 Sätzen. Ein höheres "
                 "Abruflimit für Lesezugriffe oder der Zähler direkt im "
                 "Übersichts-HTML würde reichen.")


def _platform_fuer(lang: str) -> Platform:
    data_file, html_file = _sprach_dateien(lang)
    return Platform(
        key=f"wemove_{lang}",
        openness=3,
        openness_wunsch=_FREMD_WUNSCH,
        openness_note=_FREMD_NOTE,
        openness_note_en=_NOTE_EN_JE_SPRACHE.get(lang, _FREMD_NOTE_EN),
        name=f"WeMove Europe ({SPRACHNAME[lang]})",
        eyebrow=f"WeMove Europe · Kampagnen ({SPRACHNAME[lang]})",
        source_url=f"https://wemove.eu/{lang}/campaigns",
        data_file=data_file,
        html_file=html_file,
        # ⚠️ lang=lang als Vorgabewert BINDEN, nicht die Schleifenvariable
        # einfangen: sonst führten am Ende alle sechs Einträge dieselbe letzte
        # Sprache aus — ein klassischer Late-Binding-Fehler, der erst im Lauf
        # aufgefallen wäre.
        run=lambda args, _l=lang: run_sprache(args, _l),
        check=lambda fetcher, _l=lang: check_sprache(fetcher, _l),
        language=lang,
        # WeMove kennt an der Quelle kein Land, nur Sprache (Erhebung 4.9.2026).
        country_scope="keine",
    )


PLATFORM_JE_SPRACHE = {lang: _platform_fuer(lang) for lang in FREMDZWEIGE}
PLATFORM_EN = PLATFORM_JE_SPRACHE["en"]


if __name__ == "__main__":
    import monitor
    monitor.main()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# =============================================================================
#  foodwatch_scraper.py  —  Plattform-Modul für foodwatch-Mitmach-Aktionen
# =============================================================================
#
#  Scrapt die Mitmach-Aktionen (E-Mail-Aktionen/Petitionen) von
#  foodwatch.org/de. Nutzt petitions_core.py; Einstieg monitor.py.
#
#  QUELLEN (robots.txt erlaubt alles außer Suche/Privatem; Sitemap vorhanden):
#    - https://www.foodwatch.org/de/mitmachen              Übersicht (DE)
#    - https://www.foodwatch.org/de/mitmachen/<slug>       Detailseite (DE)
#    - https://www.foodwatch.org/at/mitmachen/petitionen   Übersicht (AT)
#    - .../at/mitmachen/petitionen/<slug>                  Detailseite (AT)
#      ⚠️ Der österreichische Baum liegt eine Ebene TIEFER als der deutsche;
#      ein Tausch des Ländersegments ergibt 404. Details bei AT_LIST_URL.
#
#  BESONDERHEITEN:
#  - TYPO3, komplett server-gerendert. Unterschriftenzähler steht direkt im
#    Formular: <p id="form-counter" class="count">401358</p>.
#  - Aktionsseiten OHNE Zähler (z. B. reine Info-/Newsletter-Seiten) werden
#    übersprungen ("skip") bzw. aus dem Bestand entfernt.
#  - Kein Sammelziel und kein Startdatum öffentlich → goal/start_date leer.
#  - Initiator ist immer foodwatch selbst.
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
BASE_URL  = "https://www.foodwatch.org"
LIST_URL  = f"{BASE_URL}/de/mitmachen"
DATA_FILE = Path("foodwatch_petitions.json")
HTML_FILE = Path("foodwatch_petitions.html")

ACTION_HREF_RE = re.compile(r'href="(/de/mitmachen/[a-z0-9\-]+)"')
# Eine Aktionsseite hat unterhalb von /de/mitmachen noch ein Wegstück; die
# Übersicht selbst hat keins. Maßstab für core.eigene_adresse.
DETAILADRESSE_RE = re.compile(
    r"^https://(www\.)?foodwatch\.org/de/mitmachen/[^/?#]+", re.I)

# ----------------------------------------------------------------------------
# ÖSTERREICH (4.9.2026)
# ----------------------------------------------------------------------------
# foodwatch betreibt eigene Landesorganisationen. /at/ ist DEUTSCHsprachig wie
# /de/, aber ein anderes LAND — genau der Fall, für den die Landachse gebaut
# wurde („deutsch/Deutschland" gegen „deutsch/Österreich").
#
# ⚠️ Die Adressstruktur ist NICHT ableitbar, sie musste gemessen werden:
#     Deutschland   /de/mitmachen/<slug>                 (drei Ebenen)
#     Österreich    /at/mitmachen/petitionen/<slug>       (VIER Ebenen)
# Ein Tausch des Ländersegments ergibt 404. Am 4.9.2026 abgerufen; die Übersicht
# /at/mitmachen zeigt nur EINEN Teaser, die vollständige Liste steht unter
# /at/mitmachen/petitionen (dort 10 Aktionen). robots.txt sperrt nur /at/suche.
#
# ⚠️⚠️ Der Bestand ist nach Schlüssel verschlüsselt, und Deutschland und
# Österreich teilen sich EINE Datei (der englische Zwilling hat eine eigene).
# `aspartam-verbieten` gibt es in BEIDEN Ländern — bei nacktem Slug hätte ein
# Satz den anderen still überschrieben. Österreichische Sätze tragen deshalb den
# Präfix „at/". Die 15 bestehenden deutschen Schlüssel bleiben unangetastet,
# es ist also keine Wanderung des Bestands nötig.
AT_PREFIX       = "at/"
AT_LIST_URL     = f"{BASE_URL}/at/mitmachen/petitionen"
AT_ACTION_HREF_RE = re.compile(
    r'href="(/at/mitmachen/petitionen/[a-z0-9\-]+)"')
AT_DETAILADRESSE_RE = re.compile(
    r"^https://(www\.)?foodwatch\.org/at/mitmachen/petitionen/[^/?#]+", re.I)


def _ist_at(key: str) -> bool:
    return key.startswith(AT_PREFIX)


def _slug(pfad: str) -> str:
    """Der Bestands-Schlüssel zu einem Listenpfad: das letzte Wegstück.

    ⚠️ Eigene Funktion, seit die Bilanz (core._bilanz, 19.9.2026) die entdeckte
    MENGE gegen den Bestand schneidet. Die Umrechnung stand vorher nur inline
    in der Abrufschleife; hätte die Bilanz sie nachgebaut und wäre eine der
    beiden Stellen später geändert worden, wäre der Schnitt still leer geworden
    und die Kachel hätte „alles offen" gemeldet. Eine Stelle, ein Ergebnis.
    """
    return pfad.rstrip("/").rsplit("/", 1)[-1]


# Ein Parameter, der sagt, WELCHE Seite gemeint ist (?id=2, …[uid]=7): er
# bleibt. Heute trägt ihn keine foodwatch-Adresse. ⚠️ Bewusst keine Liste der
# Werbeparameter: am 26.12.2026 standen 17 verschiedene Namen im Bestand
# (cHash, gad_campaignid, f[2], bloc, wiz_source, ns_ira_cr_arg …), und jeder
# neue ergäbe wieder Dubletten.
# ⚠️ Dieselbe Regel steht in webapp/app.js (seitenUrl).
INHALT_PARAM_RE = re.compile(
    r"(?:^|(?<!utm)(?<!mtm)_|\[|%5B)(?:u?id|petition)(?:\]|%5D)?$", re.I)


def _ohne_parameter(url: str | None) -> str:
    """Adresse ohne Fragment und ohne Parameter, außer INHALT_PARAM_RE.

    ⚠️⚠️ foodwatch schreibt zeitweise Werbe- und Technikparameter in sein
    eigenes <link rel="canonical"> (?gad_campaignid=…&cHash=…, ?bot_detected=1,
    ?cookieLevel=…). fr und nl bilden daraus den SCHLÜSSEL — jede Variante
    wurde ein eigener Satz. Am 26.12.2026 im ausgelieferten Bestand gemessen:
    fr 65 Sätze für 26 Petitionen, nl 31 für 17."""
    pfad, _, abfrage = (url or "").strip().split("#", 1)[0].partition("?")
    inhalt = [p for p in abfrage.split("&")
              if INHALT_PARAM_RE.search(p.partition("=")[0])]
    return pfad + ("?" + "&".join(sorted(inhalt)) if inhalt else "")


def dubletten_zusammenfuehren(store: dict) -> int:
    """Führt Sätze zusammen, deren Schlüssel sich nur in Parametern
    unterscheiden (Altlast, s. _ohne_parameter). Rückgabe: Zahl der
    weggefallenen Sätze. Ein bereinigter Bestand bleibt unverändert.

    ⚠️ Es gewinnt der ZULETZT GEPRÜFTE Satz, nicht der mit dem sauberen
    Schlüssel: core.merge_records() füllt im Ziel nur Lücken, ein veralteter
    Zähler dort bliebe also stehen. Und die Messreihen werden VEREINIGT statt
    wie dort am Überlapp gekappt — hier ist es dieselbe Seite mit demselben
    Zähler, die Punkte widersprechen sich nicht."""
    gruppen: dict[str, list[str]] = {}
    for key, rec in store.items():
        if key.startswith("_") or not isinstance(rec, dict) or _ist_at(key):
            continue
        sauber = _slug(_ohne_parameter(key))
        # Ein Schrägstrich im Parameterwert zerlegt den Schlüssel: dann bleibt
        # nur sein Rest übrig, die Adresse kennt den ganzen Pfad.
        if re.search(r"[?#&=]", key):
            sauber = _slug(_ohne_parameter(rec.get("url"))) or sauber
        if sauber:
            gruppen.setdefault(sauber, []).append(key)

    def zeit(wert) -> _dt.datetime:
        try:
            d = _dt.datetime.fromisoformat(str(wert))
        except ValueError:
            return _dt.datetime.min.replace(tzinfo=_dt.timezone.utc)
        return d if d.tzinfo else d.replace(tzinfo=_dt.timezone.utc)

    weg = 0
    for sauber, keys in gruppen.items():
        if keys == [sauber]:
            rec = store[sauber]
            if rec.get("url"):
                rec["url"] = _ohne_parameter(rec["url"])
            continue
        # Gleicher letzter Pfadteil, aber verschiedene Adressen: das sind zwei
        # Petitionen. Dann lieber eine Dublette stehen lassen.
        adressen = [a for k in keys
                    if (a := _ohne_parameter(store[k].get("url")).rstrip("/"))]
        if len(set(adressen)) > 1:
            continue
        punkte = {(e.get("checked_at"), e.get("count")): e for k in keys
                  for e in store[k].get("signatures_history") or []}
        listen = {f: [e for k in keys for e in store[k].get(f) or []]
                  for f in ("updates", "milestones")}
        # Bei gleichem Prüfzeitpunkt zählt der höhere Stand.
        neuester = max(keys, key=lambda k: (zeit(store[k].get("last_checked")),
                                            store[k].get("signatures") or 0))
        url = _ohne_parameter(store[neuester].get("url")) or (
            adressen[0] if adressen else "")
        if neuester != sauber:
            # Plätze tauschen, damit der frischeste Satz das Ziel ist.
            frisch, alt = store.pop(neuester), store.pop(sauber, None)
            frisch["slug"] = sauber
            store[sauber] = frisch
            if alt is not None:
                store[neuester] = alt
            else:
                frisch["merged_slugs"] = sorted(
                    {*(frisch.get("merged_slugs") or []), neuester})
        # merge_records füllt Lücken aus dem älteren Satz. Ob die Petition noch
        # läuft, weiß aber nur der jüngste.
        stand = store[sauber].get("closed")
        for k in keys:
            core.merge_records(store, k, sauber)
        rec = store[sauber]
        if not stand and rec.get("closed"):
            rec["closed"] = False
        for f, eintraege in listen.items():
            if eintraege:
                rec[f] = sorted((e for i, e in enumerate(eintraege)
                                 if e not in eintraege[:i]),
                                key=lambda e: str(e.get("timestamp") or ""))
        if url:
            rec["url"] = url
        # Nur Änderungen führen, wie core.upsert() es tut.
        reihe: list[dict] = []
        for e in sorted(punkte.values(), key=lambda e: zeit(e.get("checked_at"))):
            if not reihe or reihe[-1].get("count") != e.get("count"):
                reihe.append(e)
        rec["signatures_history"] = reihe
        weg += len(keys) - 1
    return weg


def _url_fuer(key: str) -> str:
    """Store-Schlüssel → Detailadresse. Der Schlüssel trägt das Land."""
    if _ist_at(key):
        return f"{AT_LIST_URL}/{key[len(AT_PREFIX):]}"
    return f"{LIST_URL}/{key}"


def _muster_fuer(key: str) -> re.Pattern:
    """Maßstab für core.eigene_adresse — je Länderbaum ein eigener."""
    return AT_DETAILADRESSE_RE if _ist_at(key) else DETAILADRESSE_RE


def _land_fuer(key: str) -> str:
    return "AT" if _ist_at(key) else "DE"


# ⚠️⚠️ EIGENE Kennung, abweichend von den anderen zehn Scrapern — und zwar
# gemessen, nicht gewählt (22.11.2026). foodwatch sperrte ab etwa dem 14.11.
# alle vier Zweige: die Wochenberichte vom 13.11. trugen 6 ⚠, der vom 16.11.
# zehn, die vier neuen waren „Entdeckung 0 Treffer – Zweig vermutlich
# ausgefallen (Seitenumbau?)". Umgebaut war aber nichts. Gleicher Rechner,
# gleiche Adresse, gleiche Sekunde, nur die Kennung getauscht:
#   Firefox-128-Wert (der alte)         → HTTP 403, 146 B nginx, 0 Aktionen
#   ohne jeden Header                   → HTTP 200, 18 Aktionen
#   "python-requests/2.32.3"            → HTTP 200, 18 Aktionen
#   diese Kennung hier                  → HTTP 200, 18 Aktionen
#   Googlebot-Wortlaut                  → HTTP 403 (zu Recht: gefälscht)
# Es ist also keine Bot-Abwehr, die wir umgehen würden — die robots.txt sagt
# „User-agent: * / Allow: /" und führt keine der Listenseiten unter Disallow.
# Gesperrt ist die VORGETÄUSCHTE Browser-Kennung. Ein ehrlicher Name ist hier
# die regelkonformere Anfrage, nicht die trickreichere.
# ⚠️ NICHT projektweit übernehmen: dieselbe Messung über alle zehn Hosts ergab
# achtmal „kein Unterschied", aber bei **europarl** genau umgekehrt (Firefox
# 200 / 362 kB, diese Kennung 403). Wer das hier nach petitions_core zieht,
# schaltet europarl ab — gemessen am 22.11.2026 über alle zehn Hosts, je
# zweimal dieselbe Adresse mit getauschter Kennung.
# ⚠️ Den Wortlaut nicht „aufhübschen": gemessen ist genau diese Zeichenkette.
FETCH_HEADERS = {
    "User-Agent": "PetitionsManagerBot/1.0 (+https://petitionsmanager.app)",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "de-DE,de;q=0.9",
}

# ---- Der englische Zwilling als EIGENER Plattform-Eintrag (12.8.2026) -------
# ⚠️ Der englische Baum liegt flach unter /en/<slug> — KEIN /mitmachen/ wie im
# Deutschen (siehe den Block „SPRACHFASSUNGEN" weiter unten). Deshalb ein
# eigenes Adressmuster; mit dem deutschen fiele core.eigene_adresse immer auf
# die angefragte Adresse zurück und der Riegel liefe leer mit.
EN_DATA_FILE = Path("foodwatch_en_petitions.json")
EN_HTML_FILE = Path("foodwatch_en_petitions.html")
EN_ACTION_HREF_RE = re.compile(r'href="(/en/[a-z0-9\-]+)"')
EN_DETAILADRESSE_RE = re.compile(
    r"^https://(www\.)?foodwatch\.org/en/[^/?#]+", re.I)
FETCH_HEADERS_EN = dict(FETCH_HEADERS, **{"Accept-Language": "en-US,en;q=0.9"})


# ----------------------------------------------------------------------------
# Entdeckung
# ----------------------------------------------------------------------------
def discover_slugs(fetcher: core.Fetcher) -> dict[str, dict]:
    """{slug: {}} von der Mitmachen-Übersicht."""
    found: dict[str, dict] = {}
    prog(phase="discover", current=0, total=1, message="Lade Übersicht …")
    resp = fetcher.get(LIST_URL)
    # ⚠️⚠️ Nutzseite = HTTP 200, nicht `resp.ok` (das ist jedes status < 400).
    # Begründung und Messwerte in core.entdeckung; der Anlass steht genau hier
    # in der Kennungs-Erklärung oben: am 16.11.2026 meldeten alle vier Zweige
    # „Seitenumbau?", während die Quelle mit 403 antwortete.
    ok_de = 1 if resp is not None and resp.status_code == 200 else 0
    if resp is not None and resp.ok:
        for m in ACTION_HREF_RE.finditer(resp.text):
            slug = m.group(1).rsplit("/", 1)[-1]
            found.setdefault(slug, {})
    log(f"Übersicht: {len(found)} Aktionen gefunden.")
    prog(current=1, total=1,
         message=f"Übersicht geprüft · {len(found)} Aktionen")
    # Diese eine Seite IST die gesamte Entdeckung — es gibt keinen zweiten
    # Zweig, der einen Ausfall auffangen (und damit verdecken) würde.
    # Schwelle gemessen am 8.8.2026: die Übersicht lieferte 15 Aktionen. 3 liegt
    # tief genug, dass ein normales Auslaufen von Kampagnen nie meldet, fängt
    # aber den realistischen Teilausfall: nach einem Markup-Umbau passt das
    # Muster nur noch auf einzelne Treffer statt auf alle.
    core.entdeckung("Mitmachen-Übersicht", len(found), erwartet_min=3,
                    name_en="campaign overview page",
                    abrufe=1, abrufe_ok=ok_de)

    # ---- Österreich (4.9.2026) ---------------------------------------------
    # ⚠️ EIGENE Meldung, nicht in die deutsche Zahl eingerechnet: sonst
    # verdeckte der eine Länderbaum den Totalausfall des anderen. Fiele
    # Österreich weg, stünden immer noch 15 deutsche Treffer da und keine
    # Schwelle würde anschlagen.
    at_gefunden: dict[str, dict] = {}
    resp_at = fetcher.get(AT_LIST_URL)
    ok_at = 1 if resp_at is not None and resp_at.status_code == 200 else 0
    if resp_at is not None and resp_at.ok:
        for m in AT_ACTION_HREF_RE.finditer(resp_at.text):
            slug = m.group(1).rsplit("/", 1)[-1]
            at_gefunden.setdefault(AT_PREFIX + slug, {})
    # Schwelle am 4.9.2026 gemessen: die Liste lieferte 10 Aktionen. 3 liegt
    # tief genug für normales Auslaufen von Kampagnen, fängt aber den
    # Markup-Umbau, nach dem das Muster nur noch einzeln greift.
    core.entdeckung("Österreich-Petitionsliste", len(at_gefunden),
                    erwartet_min=3, name_en="Austrian petition list",
                    abrufe=1, abrufe_ok=ok_at)
    log(f"Österreich: {len(at_gefunden)} Aktionen gefunden.")
    found.update(at_gefunden)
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


# Meta-Namen, die wir GESEHEN und ENTSCHIEDEN haben. Was hier fehlt, meldet
# core.felder_melden() als „Neues Feld auf der Quellseite".
#
# ⚠️ Am 30.8.2026 über 26 echte Detailseiten abgelesen, nicht über eine.
# Genutzt wird davon nur ein Teil (og:description, og:image, og:title …); der
# Rest steht als bewusst VERWORFEN dabei — Seitentechnik, keine Inhalte. Ein
# Eintrag hier heißt „gesehen und entschieden", nicht „genutzt".
BEKANNTE_FELDER = {
    # 13.10.2026 VERWORFEN: `author` (gemeldet 1/35 auf foodwatch_fr).
    # ⚠️⚠️ EHRLICH VERMERKT: der WERT ist nie gemessen worden. 1/35 heißt eine
    # Einzelseite, und vier frisch geholte fr-Seiten trugen das Feld nicht
    # (0/4). Die Entscheidung hängt aber nicht am Inhalt, sondern an der Art
    # des Inhalts: `author` ist bei diesem CMS die Redaktions-Signatur der
    # Seite, und ein PERSONENNAME hat im ausgelieferten JSON nichts zu suchen.
    # Träger aller foodwatch-Petitionen ist ohnehin foodwatch selbst — das
    # führt `og:site_name` bereits. ➡️ Taucht hier doch einmal ein fachlich
    # gebrauchter Wert auf, ist diese Zeile der Ort, an dem die Begründung
    # widerlegt werden muss; sie steht datiert da, damit das möglich ist.
    "author",
    "description",
    "format-detection",
    "generator",
    "google-site-verification",
    # 13.10.2026 VERWORFEN: `keywords` (gemeldet 1/22 en, 5/35 fr, 14/15 nl).
    # ⚠️ Der Melder hatte recht, dass es INHALT ist — auf niederländischen
    # Seiten stehen dort brauchbare Schlagwörter („Zalm, kweekzalm, ASC, GNN",
    # „aspartaam", „Energiedrank, kindermarketing"). Deshalb gehört es NICHT
    # in ist_seitentechnik(), sondern hierher; dieselbe Begründung wie bei
    # eko `title`.
    # Verworfen wird es aus zwei Gründen, beide am 13.10.2026 an 10 echten
    # Seiten gemessen (je Sprache mit den Scraper-Headern, 1,6 s Pause;
    # Kontrollen: 23–27 Meta-Namen je Seite, `viewport`/`og:title` 10/10):
    #   1. Die Deckung ist willkürlich gepflegt — en 0/3, fr 1/4, nl 3/3. Ein
    #      Feld, das zwei von drei Sprachbäumen nicht führen, taugt nicht als
    #      Schlagwortquelle; `make_tags()` leitet Schlagwörter ohnehin aus
    #      Titel + summary + description_full ab (petitions_core.py:1196).
    #   2. ⚠️⚠️ Auf fr steht dort REDAKTIONSTEXT statt eines Inhalts:
    #      „additifs, ajouter ici tous les EXXX" — eine Notiz an die eigene
    #      Redaktion. Ein Feld, das Redaktionsnotizen in die App tragen kann,
    #      ist kein Datenfeld.
    # Der Gewinn wäre ohnehin klein: foodwatch führt über alle vier Zweige
    # zusammen 84 Sätze.
    "keywords",
    "msapplication-TileColor",
    "msapplication-TileImage",
    "msapplication-config",
    "msapplication-tilecolor",
    "msapplication-tileimage",
    "og:description",
    "og:image",
    "og:image:alt",
    "og:image:height",
    "og:image:url",
    "og:image:width",
    "og:site_name",
    "og:title",
    "og:type",
    "og:url",
    "theme-color",
    "twitter:card",
    "twitter:description",
    "twitter:image",
    "twitter:image:alt",
    "twitter:title",
    "viewport",
}


# ⚠️⚠️ 8.11.2026: Warum es dieses Muster braucht — ohne es GINGEN DATEN VERLOREN.
# Beendete foodwatch-Aktionen tragen kein `#form-counter` mehr; der Zähler kam
# bis dahin ausschliesslich von dort (unten), `scrape_petition` gab deshalb
# "skip" zurück, und `core.entferne_skip` LÖSCHTE den Satz samt
# `signatures_history` aus dem Bestand. Gemessen an zwei am 28.10.2026
# beendeten Aktionen (`minister-rainer-…`, `nestle-…`): HTTP 200, Seite
# vollständig da, Schlussstand im Klartext — 26.557 bzw. 52.141 Unterschriften.
# Die Löschbremse griff nicht (2 Fälle < SKIP_LOESCH_MIN_ABS = 10), und die
# einzige Spur war ein dauerhaftes `offen = 2` in der Lauf-Bilanz.
# ⚠️ `status` bleibt dabei "online": das Feld beantwortet „ist die Seite noch
# erreichbar?", nicht „kann man noch mitzeichnen". Das Ende steht in `closed`,
# `phase` und `deadline` — drei Felder, die das Schema bereits führt und die
# bundestag_scraper.py:436-437 genauso schreibt. Kein neues Feld, also auch
# nicht die Kette aus acht Stellen (s. pm_offenheit_texte).
# ⚠️ Nur deutschsprachig gemessen. Die Zweige en/fr/nl laufen durch denselben
# parse_detail, dort greift das Muster schlicht nicht — ihr Wortlaut ist
# ungemessen, deshalb steht hier kein mehrsprachiges Muster auf Verdacht.
AKTION_BEENDET_RE = re.compile(
    r"Aktion\s+wurde\s+am\s+(\d{1,2})\.(\d{1,2})\.(\d{4})\s+mit\s+insgesamt\s+"
    r"([\d.\s  ]+?)\s*Unterschriften\s+beendet", re.I)


def parse_detail(html: str, url: str, muster: re.Pattern = None) -> dict:
    """`muster` ist der Maßstab für core.eigene_adresse; ohne Angabe der
    deutsche Baum. Der englische Baum hat ein anderes Wegstück und braucht
    deshalb EN_DETAILADRESSE_RE, sonst greift der Riegel dort nie."""
    muster = muster if muster is not None else DETAILADRESSE_RE
    soup = BeautifulSoup(html, "html.parser")
    # Feldraum dieser Quelle sind die Meta-Tags (siehe BEKANNTE_FELDER).
    core.felder_aus_meta(soup)
    rec: dict = {}

    h1 = soup.find("h1")
    rec["title"] = (h1.get_text(" ", strip=True) if h1
                    else _meta(soup, "og:title"))
    rec["summary"] = _meta(soup, "og:description")
    rec["image_url"] = _meta(soup, "og:image")
    # Nur eine echte Aktionsseite darf die angefragte Adresse ersetzen — siehe
    # core.eigene_adresse. Dieselbe ungeprüfte Übernahme hat bei WeAct und bei
    # Avaaz je einen Schwung Phantomsätze mit gemeinsamer Adresse erzeugt.
    # foodwatch antwortet heute sauber mit 404 (8.8.2026 gemessen: HTTP 404,
    # canonical auf …/de/sorry-die-seite…), der Riegel ist hier Vorsorge.
    canon = soup.find("link", rel="canonical")
    rec["url"] = core.eigene_adresse(
        _ohne_parameter((canon.get("href") if canon else None)
                        or _meta(soup, "og:url")), url, muster)

    counter = soup.select_one("#form-counter")
    if counter:
        digits = re.sub(r"\D", "", counter.get_text())
        if digits:
            rec["signatures"] = int(digits)
    else:
        # Kein Formular mehr → beendete Aktion? Dann steht der Schlussstand im
        # Fließtext (s. die Begründung bei AKTION_BEENDET_RE oben). Der Zähler
        # darf dabei NICHT geraten werden: greift das Muster nicht, bleibt
        # `signatures` None und der Satz wird wie bisher als "skip" behandelt.
        treffer = AKTION_BEENDET_RE.search(soup.get_text(" ", strip=True))
        if treffer:
            tag, monat, jahr, zahl = treffer.groups()
            rec["signatures"] = int(re.sub(r"\D", "", zahl))
            rec["deadline"] = f"{jahr}-{int(monat):02d}-{int(tag):02d}"
            rec["closed"] = True
            rec["phase"] = "beendet"

    content = soup.select_one("section.document-content__content")
    if content:
        for bad in content.select("form, script, style"):
            bad.decompose()
        # Hover-Dubletten weg. foodwatch legt zu jeder Kachelbeschriftung eine
        # zweite mit der Endung "--hover" ins HTML und tauscht sie per CSS aus.
        # Im bereinigten Text steht davon nichts mehr im Weg – dort stand
        # jeder Name schlicht zweimal ("Deutschland Deutschland" im Block
        # "Eine gemeinsame Aktion von").
        for dub in content.select('[class*="--hover"]'):
            dub.decompose()
        rec["description_full"] = sanitize_fragment(content, BASE_URL) or None

    rec["started_by"] = "foodwatch"
    rec["kind"] = "petition"
    return rec


def scrape_petition(fetcher: core.Fetcher, slug: str) -> tuple[str, dict | None]:
    """(status, record) – status: online | offline | error | skip.
    skip = Seite ohne Unterschriften-Formular (keine Mitzeichnungs-Aktion).

    `slug` ist der STORE-SCHLÜSSEL, nicht der nackte Slug: bei österreichischen
    Sätzen trägt er den Präfix „at/" und bestimmt damit Adresse, Prüfmuster und
    Land (siehe oben)."""
    url = _url_fuer(slug)
    resp = fetcher.get(url)
    if resp is None:
        return "error", None
    if resp.status_code in (404, 410):
        return "offline", None
    if not resp.ok:
        return "error", None
    rec = parse_detail(resp.text, url, _muster_fuer(slug))
    if rec.get("signatures") is None:
        return "skip", None
    rec["country"] = _land_fuer(slug)
    # ⚠️ Die Fremdsprachen-Heuristik NUR für den deutschen Baum. Sie ordnet über
    # den identischen Unterschriftenstand zu (siehe dort) und wurde am 8.8.2026
    # ausschließlich gegen /de/ gemessen. Auf österreichische Aktionen
    # losgelassen, würde sie denselben Zähler-Vergleich gegen den ENGLISCHEN
    # Baum fahren und Zuordnungen behaupten, die niemand geprüft hat.
    if not _ist_at(slug):
        _fremdsprachen_holen(fetcher, rec, slug)
    return "online", rec


# ---------------------------------------------------------------------------
# SPRACHFASSUNGEN
#
# foodwatch betreibt Länderseiten (/de/ /en/ /fr/ /nl/ /at/, laut robots.txt).
# ⚠️ Die englische Fassung hat einen EIGENEN Slug UND ein anderes Wegstück:
# /de/mitmachen/aspartam-verbieten ↔ /en/no-to-aspartame-in-our-food-and-drinks
# — kein /mitmachen/, kein gemeinsamer Wortstamm. Ein simpler Tausch des
# Sprachsegments ergibt 404 (am 8.8.2026 geprüft). Es gibt also KEINEN
# ableitbaren Weg und auch keine gemeinsame Kampagnen-ID: die Formular-IDs
# unterscheiden sich (action-form-tel-de-53262 gegen action-form-en-50163).
#
# ⚠️⚠️ WAS BLEIBT, IST EINE HEURISTIK: der UNTERSCHRIFTENZÄHLER ist auf beiden
# Seiten identisch und zeitgleich (Aspartam 401.614/401.614, Mineralöl
# 157.331/157.331). Das ist ein starkes, aber kein zwingendes Merkmal — zwei
# verschiedene Aktionen KÖNNTEN denselben Stand haben. Deshalb:
#   · zugeordnet wird nur, wenn der Stand im englischen Baum GENAU EINMAL
#     vorkommt; bei zwei Kandidaten wird nichts geraten
#   · Zähler unter MIN_ZAEHLER bleiben außen vor, weil kleine Zahlen leicht
#     zufällig zusammenfallen
# Von den 15 laufenden Aktionen hatten am 8.8.2026 fünf einen englischen
# Zwilling. Eine englische Aktion (/en/supermarkets-stop-the-toxic-harvest)
# hat KEINE deutsche Entsprechung — die Zuordnung ist also nicht 1:1.
# ⚠️ ZWEI Einstiege, und das ist kein Übereifer: am 12.8.2026 gemessen listet
# /en NUR FÜNF der sieben englischen Aktionen. Es fehlten
# „restrict-food-speculation-feed-people-not-banks" (119.237 Unterschriften)
# und „supermarkets-stop-the-toxic-harvest" (105.356) — beide HTTP 200 mit
# gültigem Zähler, also echte Aktionen, bloß von der Startseite nicht
# verlinkt. Über /en allein fehlten 2 von 7 (29 %). Die Vereinigung beider
# Listen kostet einen Abruf und schließt die Lücke.
EN_LIST_URLS = (f"{BASE_URL}/en/take-action-1", f"{BASE_URL}/en")
MIN_ZAEHLER = 1000
FREMDSPRACHEN = ("en",)
_EN_INDEX: dict[str, dict[int, str]] = {}
_EN_SEITEN: dict[str, dict[str, dict]] = {}


def _en_seiten(fetcher: core.Fetcher) -> dict[str, dict]:
    """{slug: datensatz} des ganzen englischen Baums, einmal je Prozess.

    ⚠️ Diese Abrufe fielen schon immer an: _en_index() hat jede englische Seite
    geholt, geparst und alles außer dem Zählerstand weggeworfen. Seit es einen
    eigenen englischen Plattform-Eintrag gibt (run_en), wird das Ergebnis
    behalten — der Zähler-Index und der englische Lauf teilen sich denselben
    Abruf, statt den Baum zweimal zu holen.
    """
    if "en" in _EN_SEITEN:
        return _EN_SEITEN["en"]
    seiten: dict[str, dict] = {}
    slugs: set[str] = set()
    for liste in EN_LIST_URLS:
        resp = fetcher.get(liste)
        if resp is not None and resp.ok:
            slugs |= {m.rsplit("/", 1)[-1]
                      for m in EN_ACTION_HREF_RE.findall(resp.text)}
    for slug in sorted(slugs):
        url = f"{BASE_URL}/en/{slug}"
        r2 = fetcher.get(url)
        if r2 is None or not r2.ok:
            continue
        seiten[slug] = parse_detail(r2.text, url, EN_DETAILADRESSE_RE)
    _EN_SEITEN["en"] = seiten
    return seiten


def _en_index(fetcher: core.Fetcher) -> dict[int, str]:
    """{unterschriften: slug} des englischen Baums, einmal je Lauf geholt.

    Mehrdeutige Stände (zweimal derselbe Zähler) fliegen ganz heraus — lieber
    keine Zuordnung als eine falsche."""
    if "en" in _EN_INDEX:
        return _EN_INDEX["en"]
    index: dict[int, str] = {}
    doppelt: set[int] = set()
    for slug, rec in sorted(_en_seiten(fetcher).items()):
        zahl = rec.get("signatures")
        if not isinstance(zahl, int) or zahl < MIN_ZAEHLER:
            continue
        if zahl in index:
            doppelt.add(zahl)
        index[zahl] = slug
    for z in doppelt:
        index.pop(z, None)
    log(f"Englischer Baum: {len(index)} eindeutige Zählerstände"
        + (f", {len(doppelt)} mehrdeutige verworfen" if doppelt else ""))
    _EN_INDEX["en"] = index
    return index


def _fremdsprachen_holen(fetcher: core.Fetcher, rec: dict, slug: str) -> None:
    # Fremdsprachen sind abschaltbar (siehe i18n_helfer) — der
    # Tageslauf verzichtet darauf, ein eigener Lauf holt sie nach.
    if not i18n.aktiv():
        return
    i18n.setze_hauptsprache(rec, "de")
    for lang in FREMDSPRACHEN:
        zahl = rec.get("signatures")
        if not isinstance(zahl, int) or zahl < MIN_ZAEHLER:
            i18n.setze_sprachfassung(rec, lang, "ungeklärt")
            continue
        fremd_slug = _en_index(fetcher).get(zahl)
        if not fremd_slug:
            # Kein Zwilling mit gleichem Stand. Das heißt NICHT sicher „gibt es
            # nicht" — der Stand kann sich zwischen beiden Abrufen bewegt
            # haben. Deshalb ungeklärt und kein Abzeichen in der App.
            i18n.setze_sprachfassung(rec, lang, "ungeklärt")
            continue
        # Die Seite liegt aus _en_seiten() schon geparst vor — der frühere
        # Zweitabruf derselben Adresse entfällt.
        fremd = _en_seiten(fetcher).get(fremd_slug)
        if not fremd:
            i18n.setze_sprachfassung(rec, lang, "ungeklärt")
            continue
        if (fremd.get("title") or "").strip():
            i18n.setze_sprachfassung(rec, lang, "vorhanden", fremd)
            # Erst JETZT gibt es eine belastbare gemeinsame Kennung: das Paar
            # ist über den Zähler belegt, nicht bloß vermutet.
            rec["campaign_id"] = f"foodwatch:{slug}"
        else:
            i18n.setze_sprachfassung(rec, lang, "ungeklärt")


# ----------------------------------------------------------------------------
# Ablauf eines Laufs
# ----------------------------------------------------------------------------
def run(args) -> None:
    store = core.load_store(DATA_FILE)
    fetcher = core.Fetcher(delay=args.delay, headers=FETCH_HEADERS)
    ts = now_iso()
    # Sätze, die ein früherer Lauf per „skip" aus dem Bestand gelöscht hat.
    # ⚠️⚠️ Das ist der Unterschied, auf dem die Einordnung unten beruht — die
    # ausführliche Begründung steht bei core.PER_SKIP_ENTFERNT. Kurz: eine
    # Seite, die NIE im Bestand stand und keinen Zähler hat, ist eine
    # Inhaltsseite und gehört eingeordnet; ein Satz, der einmal DRIN war, ist
    # ein möglicher Datenverlust und muss in der Bilanz offen bleiben.
    per_skip = core.per_skip_register(DATA_FILE)

    def save(quiet=True, **extra):
        # ⚠️ Das Register bei JEDEM Speichern mitgeben: save_store baut das
        # _meta neu, was hier fehlt, ist nach dem nächsten Schreibvorgang weg.
        core.save_store(store, DATA_FILE,
                        extra_meta={core.PER_SKIP_ENTFERNT: per_skip, **extra},
                        quiet=quiet)

    known_slugs = list(store.keys())
    if known_slugs and not args.no_recheck and not args.limit:
        log(f"Prüfe {len(known_slugs)} bekannte Aktion(en) …")
        prog(phase="check-known", current=0, total=len(known_slugs),
             message="Prüfe bekannte Aktionen …")
        skip_slugs, geprueft = [], 0
        for k, slug in enumerate(known_slugs, 1):
            prog(current=k, total=len(known_slugs), message=slug)
            if core.skip_recent(store.get(slug), args):
                continue
            status, rec = scrape_petition(fetcher, slug)
            if status == "error":
                continue
            geprueft += 1
            if status == "skip":
                # Nicht sofort löschen: ein geänderter Seitenaufbau ließe das
                # Unterschriften-Formular überall „verschwinden". Sammeln.
                skip_slugs.append(slug)
                continue
            # Wieder lesbar → der Verdacht ist erledigt, Register aufräumen.
            # Ohne das blieb ein einmal verschwundener Satz für immer als
            # „offen" gemeldet, obwohl er längst zurück im Bestand ist.
            per_skip.pop(slug, None)
            core.upsert(store, slug, rec or {}, {}, status, ts,
                        _url_fuer(slug))
            save()
            if status == "offline":
                log(f"  OFFLINE: {slug}")
        core.entferne_skip(store, skip_slugs, geprueft, "foodwatch",
                           grund_de="kein Unterschriften-Formular mehr",
                           grund_en="no signature form anymore", save=save,
                           register=per_skip)

    log("Sammle Aktionen von der Mitmachen-Übersicht …")
    discovered = discover_slugs(fetcher)
    # Überlebt jeden Abbruch (s. save_store: _TLS.lauf_meta, 24.8.2026).
    core.entdeckt_setzen(discovered)
    known_set = set(known_slugs)
    new_slugs = [s for s in discovered if s not in known_set]
    if args.limit:
        new_slugs = new_slugs[:args.limit]
    log(f"{len(new_slugs)} neue Aktionen zum Scrapen "
        f"(Gesamt im Store: {len(store)}).")
    prog(phase="scrape", current=0, total=len(new_slugs),
         message="Beginne Scrape …")

    # Kandidaten, die DIESER Lauf als Inhaltsseite erkannt hat — siehe die
    # Begründung bei entdeckt_klassifizieren() weiter unten.
    inhaltsseiten: set[str] = set()
    for i, slug in enumerate(new_slugs, 1):
        log(f"({i}/{len(new_slugs)}) {slug}")
        prog(current=i, total=len(new_slugs), message=slug)
        status, rec = scrape_petition(fetcher, slug)
        if status == "error":
            # ⚠️ „nicht erreicht" wird NICHT eingeordnet: der Kandidat bleibt
            # offen, sonst verschwindet ein Netz-/WAF-Ausfall in der
            # Unbrauchbar-Spalte und die Kachel sieht gesund aus.
            continue
        if status == "skip":
            if slug in per_skip:
                # ⚠️⚠️ DIESER Slug stand einmal im Bestand und wurde per
                # „skip" gelöscht (Grund im Register). Er wird NICHT
                # eingeordnet: sein `offen` in der Bilanz ist die einzige
                # Spur des möglichen Datenverlusts — genau die Spur, an der
                # am 8.11.2026 zwei beendete Aktionen samt
                # signatures_history auffielen.
                log(f"  übersprungen – stand einmal im Bestand "
                    f"({per_skip[slug]}), bleibt in der Bilanz OFFEN.")
            else:
                # Nie im Bestand und ohne Zähler → Inhaltsseite, kein
                # Rückstand. Dieselbe Einordnung wie in run_en und run_zweig.
                inhaltsseiten.add(slug)
                log("  übersprungen (keine Mitzeichnungs-Aktion).")
            continue
        per_skip.pop(slug, None)       # wieder da → Verdacht erledigt
        core.upsert(store, slug, rec or {}, {}, status, ts, _url_fuer(slug))
        save()

    # Einmal je Lauf, VOR dem Abschluss-Save — sonst fehlte
    # der Befund im _meta und damit im Dashboard.
    core.felder_melden(BEKANNTE_FELDER)

    new_petitions = [s for s, r in store.items() if r.get("first_seen") == ts]
    if new_petitions:
        log(f"NEU: {len(new_petitions)} neue Aktion(en) in diesem Lauf.")

    prog(message="Speichere & baue HTML …")
    # ⚠️⚠️ Am 8.11.2026 am ausgelieferten Manifest gemessen, BEVOR hier etwas
    # geändert wurde: foodwatch stand auf `gefunden 29 · im_bestand 27 ·
    # unbrauchbar 0 · offen 2` — die Entdeckung dieses Zweigs (ACTION_HREF_RE
    # auf der Mitmachen-Übersicht plus AT_ACTION_HREF_RE) liefert also derzeit
    # KEINE einzige Inhaltsseite, und die zwei offenen waren echte Petitionen.
    # Die Einordnung steht deshalb nicht hier, weil sie einen Rückstand
    # wegräumt, den es gibt, sondern damit eine Inhaltsseite, die eines Tages
    # auf der Übersicht landet, keinen erfindet. `per_skip` hält die Grenze:
    # eingeordnet wird nur, was nie im Bestand stand.
    # ⚠️ MUSS nach entdeckt_setzen() stehen (oben, Z. 547): das initialisiert
    # `_TLS.entdeckt_zusatz` (petitions_core.py:2010), und
    # entdeckt_klassifizieren() kehrt bei fehlendem Topf STILL zurück (dort
    # Z. 2029-2031) — davor aufgerufen wirkt es wie ein Erfolg, ohne zu wirken.
    core.entdeckt_klassifizieren(unbrauchbar=inhaltsseiten)
    save(quiet=False, new_petitions_last_run=new_petitions,
         available=len(discovered) - len(inhaltsseiten))
    core.write_list_html(PLATFORM)
    log("Fertig (foodwatch).")


def check(fetcher):
    return core.check_source(fetcher, LIST_URL, ACTION_HREF_RE, 3, "Aktionen")

PLATFORM = Platform(
    key="foodwatch",
    # ✅ 4.9.2026 aufgelöst: Deutschland UND Österreich werden erhoben, der
    # Bestand liefert `countries` = ["AT", "DE"]. Hier stand vorher „nicht
    # ableitbar, countries bleibt leer" — das galt nur, solange die Entdeckung
    # bei /de/mitmachen aufhörte.
    # ⏰ ⬜ Offen bleiben /fr/ und /nl/: das wären neue SPRACHEN und damit
    # eigene Plattform-Einträge, kein bloßer zweiter Länderbaum.
    country_scope="mehrere",
    openness=5,
    openness_wunsch="Komplette Aktionsliste, Unterschriftenzahl und Volltext direkt im "
                    "server-gerenderten HTML: kein Schlüssel, keine Sitzung, kein "
                    "JavaScript nötig. Ein Abruf je Seite genügt, und alles Nötige "
                    "steht darin.",
    openness_note="Sehr offen: komplette Aktionsliste, Zähler und Volltexte direkt "
                  "im server-gerenderten HTML, robots.txt erlaubt praktisch alles.",
    openness_note_en="Very open: the complete list of actions, counts and full "
                     "texts are directly in the server-rendered HTML, and "
                     "robots.txt permits practically everything.",
    name="foodwatch",
    eyebrow="foodwatch · Mitmach-Aktionen (deutsch)",
    source_url="https://www.foodwatch.org/de/mitmachen",
    data_file=DATA_FILE,
    html_file=HTML_FILE,
    run=run,
    check=check,
)


# ----------------------------------------------------------------------------
# Der englische Eintrag — eine eigene Plattform, keine Übersetzungsspalte
# ----------------------------------------------------------------------------
# ⚠️ Bewusst OHNE campaign_id. Die einzige Zuordnung, die foodwatch hergibt,
# ist der Unterschriftenzähler (siehe der Block „SPRACHFASSUNGEN" oben), und
# der ist am 9.8.2026 schon einmal zwischen zwei Abrufen gewandert. Eine
# geratene Zuordnung ließe die App eine falsche Tatsache behaupten — kein
# Abzeichen ist besser als ein falsches. Ob sich ein Paar INHALTLICH belegen
# lässt, wird getrennt gemessen (Etappe 4 des Plans), an den Plattformen mit
# echter Kennung als Prüfstand.
#
# Zwei englische Aktionen haben nachweislich gar kein deutsches Gegenstück
# (u. a. /en/supermarkets-stop-the-toxic-harvest) — der englische Baum ist
# also eine eigenständige Menge und keine Übersetzungsspalte des deutschen.
def run_en(args) -> None:
    store = core.load_store(EN_DATA_FILE)
    fetcher = core.Fetcher(delay=args.delay, headers=FETCH_HEADERS_EN)
    ts = now_iso()

    def save(quiet=True, **extra):
        core.save_store(store, EN_DATA_FILE, extra_meta=extra, quiet=quiet)

    log("Sammle englische Aktionen …")
    prog(phase="scrape", current=0, total=0, message="Hole englischen Baum …")
    seiten = _en_seiten(fetcher)
    core.entdeckt_setzen(seiten)   # überlebt Abbruch, trägt die Bilanz
    log(f"{len(seiten)} englische Aktion(en) gefunden "
        f"(Gesamt im Store: {len(store)}).")

    gesehen = 0
    # Anders als in run_zweig() ist hier kein Netzabruf mehr im Spiel: `seiten`
    # ist bereits geparst. Eine Seite ohne Zähler ist also nachweislich keine
    # Aktion — es gibt keinen „unbekannt"-Fall, der im Nenner bleiben müsste.
    # Als MENGE, nicht als Zähler: die Bilanz muss wissen, WELCHE Seiten
    # Inhaltsseiten sind, sonst kann sie sie nicht überschneidungsfrei aus dem
    # Rest herausrechnen (s. core.entdeckt_klassifizieren).
    keine_aktion_slugs: set[str] = set()
    for i, (slug, rec) in enumerate(sorted(seiten.items()), 1):
        prog(current=i, total=len(seiten), message=slug)
        # Ohne Zähler ist es keine Mitzeichnungs-Aktion, sondern eine
        # Inhaltsseite — dieselbe Bedingung wie im deutschen Lauf.
        if rec.get("signatures") is None:
            keine_aktion_slugs.add(slug)
            continue
        satz = dict(rec)
        i18n.setze_hauptsprache(satz, "en")
        core.upsert(store, slug, satz, {}, "online", ts,
                    f"{BASE_URL}/en/{slug}")
        gesehen += 1
        save()

    # Was der Baum nicht mehr listet, ist damit NICHT offline — die Übersicht
    # kann sich umbauen. Einzeln nachfragen; nur eine 404/410 ist ein Beleg.
    verschwunden = [s for s in store if s not in seiten]
    for slug in verschwunden:
        url = f"{BASE_URL}/en/{slug}"
        resp = fetcher.get(url)
        if resp is None:
            continue
        if resp.status_code in (404, 410):
            core.upsert(store, slug, {}, {}, "offline", ts, url)
            log(f"  OFFLINE: {slug}")
            save()
        elif resp.ok:
            satz = parse_detail(resp.text, url, EN_DETAILADRESSE_RE)
            if satz.get("signatures") is not None:
                i18n.setze_hauptsprache(satz, "en")
                core.upsert(store, slug, satz, {}, "online", ts, url)
                gesehen += 1
                save()

    neu = [s for s, r in store.items() if r.get("first_seen") == ts]
    if neu:
        log(f"NEU: {len(neu)} neue englische Aktion(en) in diesem Lauf.")

    # Einmal je Lauf, VOR dem Abschluss-Save — sonst fehlte der Befund im
    # _meta und damit im Dashboard. ⚠️⚠️ Ohne diesen Aufruf blieb die
    # Feldernte in `_TLS.felder` stehen und erschien beim nächsten Zweig, der
    # meldet (monitor.py läuft in EINEM Thread, geleert wird erst beim
    # Melden) — gemessen am 6.10.2026.
    core.felder_melden(BEKANNTE_FELDER)
    prog(message="Speichere & baue HTML …")
    # Inhaltsseiten aus dem Nenner — siehe die Begründung in run_zweig().
    core.entdeckt_klassifizieren(unbrauchbar=keine_aktion_slugs)
    save(quiet=False, new_petitions_last_run=neu,
         available=len(seiten) - len(keine_aktion_slugs))
    core.write_list_html(PLATFORM_EN)
    log(f"Fertig (foodwatch English, {gesehen} Aktion(en) bestätigt).")


def check_en(fetcher):
    return core.check_source(fetcher, EN_LIST_URLS[0], EN_ACTION_HREF_RE, 3,
                             "Aktionen")


# ----------------------------------------------------------------------------
# Frankreich und Niederlande (4.9.2026)
# ----------------------------------------------------------------------------
# ⚠️⚠️ JEDER Sprachbaum von foodwatch ist ANDERS gebaut. Am 4.9.2026 gemessen:
#
#   DE  /de/mitmachen/<slug>                              3 Ebenen
#   EN  /en/<slug>                                        2 Ebenen, flach
#   AT  /at/mitmachen/petitionen/<slug>                   4 Ebenen
#   NL  /nl/doe-mee/doe-mee-aan-online-acties/<slug>      5 Ebenen
#   FR  /fr/sinformer/nos-campagnes/<thema>/…/<slug>      VARIABEL (5–6)
#
# „Mitmachen" heißt auf Französisch `agir`, auf Niederländisch `doe-mee`, und
# die Petitionen liegen bei beiden noch eine Ebene tiefer. Ein Tausch des
# Sprachsegments ergibt überall 404 — hier ist nichts ableitbar, jeder Zweig
# musste einzeln abgerufen werden.
#
# ⚠️ Frankreich hat KEINE flache Aktionsliste: die Petitionen hängen im
# Themenbaum unter /fr/sinformer/nos-campagnes/, gemischt mit Kategorieseiten
# (…/additifs, …/contaminants). Sie lassen sich am Pfad NICHT auseinanderhalten
# — die Entscheidung fällt am Unterschriftenzähler, genau wie im deutschen
# Zweig ("skip", wenn kein Formular da ist). Deshalb werden dort auch
# Kategorieseiten abgerufen; bei 37 Kandidaten ist das vertretbar.
ZWEIGE = {
    "fr": {
        "name": "foodwatch (Français)",
        "eyebrow": "foodwatch · Pétitions (français)",
        "liste": (f"{BASE_URL}/fr/agir/signez-nos-petitions",),
        # Variable Tiefe → der Pfad darf Schrägstriche enthalten.
        "href": re.compile(r'href="(/fr/sinformer/nos-campagnes/[a-z0-9\-/]+)"'),
        "detail": re.compile(
            r"^https://(www\.)?foodwatch\.org/fr/sinformer/nos-campagnes/[^?#]+",
            re.I),
        "source_url": f"{BASE_URL}/fr/agir/signez-nos-petitions",
        "accept": "fr-FR,fr;q=0.9",
        # Am 4.9.2026 gemessen: 37 Adressen mit ≥ 4 Ebenen im Themenbaum,
        # davon ist ein Teil Kategorieseite. Schwelle bewusst tief.
        "min": 5,
    },
    "nl": {
        "name": "foodwatch (Nederlands)",
        "eyebrow": "foodwatch · Acties (Nederlands)",
        "liste": (f"{BASE_URL}/nl/doe-mee/doe-mee-aan-online-acties",),
        "href": re.compile(
            r'href="(/nl/doe-mee/doe-mee-aan-online-acties/[a-z0-9\-]+)"'),
        "detail": re.compile(
            r"^https://(www\.)?foodwatch\.org/nl/doe-mee/"
            r"doe-mee-aan-online-acties/[^/?#]+", re.I),
        "source_url": f"{BASE_URL}/nl/doe-mee/doe-mee-aan-online-acties",
        "accept": "nl-NL,nl;q=0.9",
        # Am 4.9.2026 gemessen: 15 Aktionen.
        "min": 3,
    },
}


def _zweig_dateien(lang: str) -> tuple[Path, Path]:
    return (Path(f"foodwatch_{lang}_petitions.json"),
            Path(f"foodwatch_{lang}_petitions.html"))


def run_zweig(args, lang: str) -> None:
    """Ein eigenständiger Sprachbaum (fr/nl). Der Aufbau folgt dem deutschen
    Lauf; die Unterschiede stecken alle in ZWEIGE[lang]."""
    z = ZWEIGE[lang]
    data_file, _ = _zweig_dateien(lang)
    store = core.load_store(data_file)
    fetcher = core.Fetcher(delay=args.delay,
                           headers=dict(FETCH_HEADERS,
                                        **{"Accept-Language": z["accept"]}))
    ts = now_iso()

    def save(quiet=True, **extra):
        core.save_store(store, data_file, extra_meta=extra, quiet=quiet)

    # Altlast aus Canonical-Adressen mit Parametern. Steht VOR der Entdeckung:
    # sie wirkt auch, wenn die Quelle heute nicht antwortet.
    vorher = len(store)
    weg = dubletten_zusammenfuehren(store)
    if weg:
        log(f"{lang}: {weg} Dublette(n) mit Parametern in der Adresse "
            f"zusammengeführt ({vorher} → {len(store)} Sätze).")
        save()

    # ---- Entdeckung
    pfade: set[str] = set()
    nutzseiten = 0
    for url in z["liste"]:
        resp = fetcher.get(url)
        # ⚠️⚠️ HTTP 200, nicht `resp.ok` — siehe core.entdeckung.
        nutzseiten += 1 if resp is not None and resp.status_code == 200 else 0
        if resp is not None and resp.ok:
            pfade |= {m.group(1) for m in z["href"].finditer(resp.text)}
    core.entdeckung(f"foodwatch {lang}", len(pfade), erwartet_min=z["min"],
                    name_en=f"foodwatch {lang} action list",
                    abrufe=len(z["liste"]), abrufe_ok=nutzseiten)
    # ⚠️⚠️ `pfade` sind ganze PFADE (/kampagnen/x/petition-y), der Bestand legt
    # aber unter dem letzten Wegstück ab — siehe `slug = …rsplit("/", 1)[-1]`
    # in der Schleife unten. Die Bilanz ist ein Mengenschnitt gegen den
    # Bestand; gäbe man ihr die Pfade, wäre der Schnitt LEER und die Kachel
    # meldete „alles offen", ohne dass irgendetwas falsch aussähe.
    # (core._bilanz hat dafür eine Sperre, aber die ist der Notnagel.)
    core.entdeckt_setzen(_slug(p) for p in pfade)
    log(f"{lang}: {len(pfade)} Kandidat(en) gefunden "
        f"(Gesamt im Store: {len(store)}).")

    # ---- Abrufen. Der Schlüssel ist das LETZTE Wegstück; der volle Pfad steht
    # im Datensatz. ⚠️ Bei Frankreich ist der Pfad variabel tief, der Schlüssel
    # aber eindeutig — am 4.9.2026 an den 37 Kandidaten geprüft.
    gesehen = 0
    # ⚠️ Getrennt von einem gescheiterten Abruf zu zählen ist der ganze Zweck:
    # eine Seite OHNE Zähler ist nachweislich keine Aktion und gehört aus dem
    # Nenner; ein Abruf, der gar nicht durchkam, ist unbekannt und bleibt drin.
    # Beides in einen Topf zu werfen hiesse, bei Netzfehlern den Rueckstand
    # kleinzurechnen. (17.9.2026: foodwatch_fr meldete 64 % Abarbeitung, weil
    # 13 Kategorieseiten im Nenner standen.)
    # Als MENGEN statt als Zähler (19.9.2026): die Bilanz ordnet jeden
    # entdeckten Kandidaten genau einem Topf zu und braucht dafür die
    # SCHLÜSSEL, nicht ihre Anzahl.
    keine_aktion_slugs: set[str] = set()
    zweitpfad_slugs: set[str] = set()
    for i, pfad in enumerate(sorted(pfade), 1):
        slug = _slug(pfad)
        prog(current=i, total=len(pfade), message=slug)
        url = f"{BASE_URL}{pfad}"
        resp = fetcher.get(url)
        if resp is None or not resp.ok:
            continue
        rec = parse_detail(resp.text, url, z["detail"])
        # Ohne Zähler ist es eine Inhalts- oder Kategorieseite, keine Aktion.
        if rec.get("signatures") is None:
            keine_aktion_slugs.add(slug)
            continue
        # ⚠️⚠️ foodwatch verlinkt dieselbe Petition unter MEHREREN Pfaden. Am
        # 17.9.2026 gemeldet („URL 2× vorhanden") und an der Quelle bestätigt:
        # die fr-Liste führt .../logo-nutri-score/petition-nutri-score-... UND
        # .../logo-nutri-score/sante-pour-un-nutri-score-... auf dieselbe
        # Seite. Der Schlüssel kam aus dem LISTENPFAD, rec["url"] dagegen aus
        # dem <link rel="canonical"> — also zwei Sätze für eine Petition.
        # core.upsert() fängt das nicht ab: es vergleicht nur den Schlüssel.
        # Deshalb hier auf die KANONISCHE Adresse umstellen; ein schon unter
        # dem Zweitpfad angelegter Satz wandert samt signatures_history mit,
        # sonst risse die Unterschriftenkurve an der Umstellung ab.
        kanon = (rec.get("url") or url).rstrip("/").rsplit("/", 1)[-1]
        if kanon and kanon != slug:
            # Der ZWEITPFAD-Schlüssel ist die Dublette, nicht der kanonische:
            # unter dem kanonischen steht gleich der echte Satz.
            zweitpfad_slugs.add(slug)
            alt = store.pop(slug, None)
            if alt is not None and kanon not in store:
                alt["slug"] = kanon
                store[kanon] = alt
            slug = kanon
        i18n.setze_hauptsprache(rec, lang)
        core.upsert(store, slug, rec, {}, "online", ts, url)
        gesehen += 1
        save()

    neu = [s for s, r in store.items() if r.get("first_seen") == ts]
    if neu:
        log(f"NEU: {len(neu)} neue Aktion(en) ({lang}) in diesem Lauf.")
    # Einmal je Lauf, VOR dem Abschluss-Save — sonst fehlte der Befund im
    # _meta und damit im Dashboard. ⚠️⚠️ Ohne diesen Aufruf blieb die
    # Feldernte in `_TLS.felder` stehen und erschien beim nächsten Zweig, der
    # meldet (monitor.py läuft in EINEM Thread, geleert wird erst beim
    # Melden) — gemessen am 6.10.2026, betraf die Zweige fr und nl.
    core.felder_melden(BEKANNTE_FELDER)
    prog(message="Speichere & baue HTML …")
    if zweitpfad_slugs:
        # Nie still verwerfen: sonst sieht ein schrumpfender Bestand wie ein
        # Datenverlust aus, obwohl nur Dubletten zusammengefallen sind.
        log(f"{lang}: {len(zweitpfad_slugs)} Zweitpfad(e) auf bereits erfasste "
            f"Petitionen zusammengeführt.")
    # available ist der NENNER der Dashboard-Kachel: „x von y Kandidaten".
    # Kategorieseiten UND Zweitpfade hier abziehen — beide sind keine eigenen
    # Petitionen. Sonst meldet die Kachel dauerhaft einen Rueckstand, den es
    # nicht gibt, und ein erfundener Rueckstand lenkt von den echten ab.
    core.entdeckt_klassifizieren(unbrauchbar=keine_aktion_slugs,
                                 dublette=zweitpfad_slugs)
    save(quiet=False, new_petitions_last_run=neu,
         available=len(pfade) - len(keine_aktion_slugs) - len(zweitpfad_slugs))
    core.write_list_html(PLATFORM_JE_ZWEIG[lang])
    log(f"Fertig (foodwatch {lang}, {gesehen} Aktion(en) bestätigt).")


def _platform_zweig(lang: str) -> Platform:
    z = ZWEIGE[lang]
    data_file, html_file = _zweig_dateien(lang)
    return Platform(
        key=f"foodwatch_{lang}",
        openness=5,
        openness_wunsch="Komplette Aktionsliste, Unterschriftenzahl und "
                        "Volltext direkt im Markup, ohne Anmeldung und ohne "
                        "JavaScript.",
        openness_note="Sehr offen: vollständige Aktionsliste, Zähler und "
                      "Volltext server-gerendert.",
        openness_note_en="Very open: complete action list, counter and full "
                         "text rendered server-side.",
        name=z["name"],
        eyebrow=z["eyebrow"],
        source_url=z["source_url"],
        data_file=data_file,
        html_file=html_file,
        # ⚠️ lang binden, nicht die Schleifenvariable einfangen.
        run=lambda args, _l=lang: run_zweig(args, _l),
        check=lambda fetcher, _l=lang: core.check_source(
            fetcher, ZWEIGE[_l]["liste"][0], ZWEIGE[_l]["href"],
            ZWEIGE[_l]["min"], "Aktionen"),
        language=lang,
        # Ein Sprachbaum EINES Landes: /fr/ ist foodwatch France, /nl/ ist
        # foodwatch Nederland. Anders als /en/, das international ist.
        country=("FR" if lang == "fr" else "NL"),
        country_scope="fest",
    )


PLATFORM_JE_ZWEIG = {lang: _platform_zweig(lang) for lang in ZWEIGE}


PLATFORM_EN = Platform(
    key="foodwatch_en",
    # ⚠️ 4.9.2026 auf "keine" korrigiert. `/en/` ist KEIN Länderbaum, sondern
    # der internationale englischsprachige — foodwatch hat keine britische
    # Organisation. Als "mehrere" mit leerer Länderliste landete der Eintrag
    # unter „Noch nicht zugeordnet", was eine Wissenslücke behauptet, die es
    # nicht gibt: hier ist nichts zu erheben. Gehört unter „Weltweit".
    country_scope="keine",
    openness=5,
    openness_wunsch="Komplette Aktionsliste, Unterschriftenzahl und Volltext direkt im "
                    "server-gerenderten HTML: kein Schlüssel, keine Sitzung, kein "
                    "JavaScript nötig. Ein Abruf je Seite genügt, und alles Nötige "
                    "steht darin.",
    openness_note="Sehr offen: komplette Aktionsliste, Zähler und Volltexte direkt "
                  "im server-gerenderten HTML, robots.txt erlaubt praktisch alles.",
    openness_note_en="Very open: the complete list of actions, counts and full "
                     "texts are directly in the server-rendered HTML, and "
                     "robots.txt permits practically everything.",
    name="foodwatch (English)",
    eyebrow="foodwatch · Mitmach-Aktionen (englisch)",
    source_url="https://www.foodwatch.org/en",
    data_file=EN_DATA_FILE,
    html_file=EN_HTML_FILE,
    run=run_en,
    check=check_en,
    language="en",
)


if __name__ == "__main__":
    import monitor
    monitor.main()

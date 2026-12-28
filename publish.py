#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# =============================================================================
#  publish.py  —  Erzeugt die schlanken Daten für die Mobile-App (webapp/)
# =============================================================================
#
#  Die App (webapp/) ist vom Python-Server ENTKOPPELT: sie lädt statische
#  JSON-Dateien von einer konfigurierbaren URL. Dieses Skript bereitet diese
#  Dateien vor:
#
#    webapp/data/manifest.json      Plattform-Metadaten + Zähler
#    webapp/data/<key>.json         pro Plattform: Array der Petitionen OHNE
#                                   Volltext (title, url, signatures, goal,
#                                   category, status, started_by, start_date,
#                                   image_url, summary, tags, related, tc)
#    webapp/data/<key>.t<N>.json    Volltexte in Häppchen: {url: HTML}
#
#  WARUM DIE TRENNUNG: description_full macht rund drei Viertel der Datenmenge
#  aus (bei OpenPetition 4,9 von 6,5 MB), wird aber nur gebraucht, wenn jemand
#  eine einzelne Kachel aufklappt. Früher lud die App beim Öffnen EINER
#  Petition alle Plattformen komplett (~23 MB) – jetzt die schlanke Liste plus
#  genau ein Textpaket von ~0,4 MB. Die Volltexte bleiben vollständig
#  verfügbar, sie kommen nur später.
#
#  Zusätzlich wird die Verwandtschaft der Petitionen HIER vorab berechnet und
#  als "related" mitgeliefert. Dadurch muss die App für „Gleiche / Ähnliche
#  Petitionen" gar keine fremden Plattformdaten mehr nachladen.
#
#  Diesen Ordner (webapp/) auf einen statischen Host (GitHub Pages, eigener
#  Webspace …) hochladen → die App zeigt Live-Daten. Nach jedem Scrape neu
#  ausführen:  python3 publish.py
# =============================================================================

from __future__ import annotations

import hashlib
import json
import math
import re
import zlib
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import monitor
import dashboard
import petitions_core as core

OUT_DIR = Path("webapp/data")

# Wie viele Petitionen teilen sich ein Volltext-Paket. 150 ergibt Pakete von
# grob 0,3–0,5 MB – klein genug fürs Mobilfunknetz, groß genug, dass nicht
# hunderte Einzeldateien entstehen.
TEXT_CHUNK = 150

# Merkzettel, welche Petition in welchem Volltext-Paket liegt. Muss versioniert
# werden und mitwandern, sonst wird die Zuordnung beim nächsten Lauf neu
# gewürfelt – siehe write_texts().
INDEX_FILE = Path("texts_index.json")

# Felder, die die App für die Listenansicht braucht. description_full fehlt
# hier bewusst – es wandert in die Volltext-Pakete (siehe oben).
SLIM_FIELDS = ("title", "url", "signatures", "goal", "category", "status",
               "started_by", "recipient", "start_date", "image_url", "kind",
               "summary", "tags", "closed", "deadline",
               # Sprachebene (seit 8.8.2026). "lang" nennt die Sprache der
               # FLACHEN Felder, "i18n_state" hält je Fremdsprache fest, ob sie
               # vorhanden ist, nachweislich fehlt oder ungeklärt blieb — nur
               # damit darf die App behaupten, es gebe dort keine Fassung.
               # Der Block "i18n" selbst wird in slim() gesondert behandelt,
               # weil der Volltext daraus in ein eigenes Paket gehört.
               # Gemeinsame Kennung zweier Sprachfassungen derselben Kampagne.
               # Sie kommt vom Scraper (Slug ohne Sprachsuffix, Petitionsnummer,
               # verlinkter Übersetzungs-Slug) und ist die EINZIGE Grundlage,
               # auf der _uebersetzungen_verknuepfen() zwei Sätze zusammenführt.
               "lang", "i18n_state", "campaign_id",
               # Landachse (4.9.2026). Ohne diesen Eintrag schreiben die
               # Scraper rec["country"] zwar, es erreicht die App aber nie —
               # slim() nimmt ausschließlich, was hier steht. Der Wert wird in
               # slim() über core.land_code() auf ISO-Kürzel vereinheitlicht,
               # weil europarl den Wortlaut liefert und Change.org das Kürzel.
               "country")

# Verwandtschaft. Die App trägt dieselbe Rechnung als Notlösung
# (app.js → similarityScore); beide müssen zusammen geändert werden.
# 0.18 → 0.24 und 6 → 4 zusammen mit dem Zuschlag unten (3.8.26). Der Zuschlag
# hebt viele Paare über die alte Schwelle; gemessen am Gesamtbestand stieg die
# Zahl der Petitionen mit Verwandtschaft von 2.891 (32 %) auf 8.716 (97 %) und
# die ausgelieferten related-Listen von 1,8 auf 10,1 MB. Vier statt sechs
# Einträge kosten nichts an Qualität — die Nestlé-Probe fällt mit vier genauso
# aus wie mit sechs — und drücken die Daten auf 6,9 MB.
SIM_MIN_SCORE = 0.24      # darunter ist es kein sinnvoller Treffer mehr
SIM_MAX_PER_PETITION = 8   # die App zeigt fünf, der Rest steht hinter „Mehr"
SIM_TAG_MAX_MEMBERS = 900  # Allerwelts-Schlagwörter beim Vergleichen auslassen
# Hat eine Petition NICHTS über der Schwelle, bekommt sie trotzdem ihren besten
# Treffer — lieber ein schwacher Vorschlag als ein leerer Abschnitt.
SIM_FILL_WEAKEST = True

# ---- Wie weit die Abdeckung überhaupt reichen kann (4.8.26 durchgemessen)
# Die Schwelle ist NICHT der Engpass. Von 0,24 auf 0,00 gesenkt bringt sie bei
# gleichem Deckel nur 97,2 → 97,6 % und kostet 0,6 MB; fast jede Petition hat
# ohnehin genug Treffer über der Schwelle. Dieselben 97,6 % erreicht das
# Auffüllen oben für 0,01 MB und ohne die Güte der übrigen Listen zu verwässern
# (Ø 0,37 statt 0,36) — deshalb Auffüllen statt Schwelle senken.
#
# 97,7 % ist zugleich die BAUARTBEDINGTE OBERGRENZE: verglichen wird nur, wer
# mindestens ein Schlagwort teilt, und Schlagwörter entstehen aus dem Text.
# Die fehlenden 202 Petitionen haben GAR KEINEN TITEL — 183 davon von WeMove,
# dessen Bot-Schutz statt der Kampagne eine leere Vorlage ausliefert
# („[% inititator_name %]"). Das ist kein Ähnlichkeitsproblem: diese Sätze
# stehen in der App ohnehin als „(ohne Titel)". Wer über 97,7 % hinaus will,
# muss WeMove reparieren, nicht an diesen Zahlen drehen.
#
# Von allem, was überhaupt vergleichbar ist (8.766), bekommt seit dem
# Titelwort-Rückfall unten JEDE Petition Verwandte — 100,0 %.
#
# Der Deckel ist der teure Regler. Entscheidend ist aber nicht die rohe Größe,
# sondern was über die Leitung geht; GitHub Pages liefert gzip-komprimiert, und
# JSON schrumpft dabei um das Vierfache (4.8.26 nachgemessen):
#     Deckel   roh MB   gzip MB   Einträge
#        8      12,9      3,17      63.275
#       12      17,2      4,18      84.343
#       16      19,9      4,79      97.457
# Zwölf kostet gegenüber acht rund 1 MB übertragen und hebt den Schnitt von
# 7,2 auf 9,7 Verwandte; von zwölf auf sechzehn wird es spürbar unwirtschaft-
# licher (0,6 MB für 1,5 Einträge mehr). Zum Vergleich der Ausgangspunkt:
# der live ausgelieferte Bestand hatte 8.976 Einträge in 0,27 MB gzip.

# ---- Zuschlag für ein seltenes gemeinsames SCHLAGWORT (Nutzerwunsch 3.8.26)
# Ausgangsbefund: von den sieben offenen Nestlé-Petitionen verwies keine
# einzige auf eine andere, obwohl fünf „Nestlé" als Schlagwort tragen. Die
# Rechnung erklärt es — ein gemeinsames Schlagwort unter elf ergibt 0,09, mal
# 0,45 sind das 0,04 Punkte, weit unter der Schwelle von 0,18. Das
# aussagekräftige Wort ging im Durchschnitt aller anderen unter.
#
# Der erste Versuch, JEDES Wort nach Seltenheit zu gewichten, ist an den Daten
# gescheitert und die Messung steht hier, damit niemand sie wiederholt:
# 98,3 % aller 34.775 Wörter kommen in höchstens 25 Petitionen vor, die Hälfte
# in genau einer. „stillen" (4 Petitionen) ist SELTENER als „nestle" (8).
# Seltenheit allein trennt eine Marke also nicht von einem beliebigen Wort —
# sie hob nur alle Paare gleichmäßig an: 96 % der Petitionen bekamen
# Verwandte und die ausgelieferten Daten wuchsen von 1,8 auf 10 MB.
#
# Was trennt, ist das SCHLAGWORT. Es ist die verdichtete Aussage der Petition
# (core.make_tags), nicht jedes Wort ihres Titels. „nestle" als Schlagwort
# führt acht Petitionen zusammen — darunter „Finger weg von unserem Wasser!",
# die Nestlé nicht einmal im Titel nennt. Deshalb: klassische Bewertung wie
# bisher, plus ein Zuschlag, wenn beide dasselbe SELTENE Schlagwort tragen.
SIM_W_NAME  = 0.36   # Höhe des Zuschlags bei einem sehr seltenen Schlagwort
SIM_NAME_EXP = 3.0   # Steilheit: hoch potenziert zählt nur das wirklich Seltene

_SIM_STOP = set((
    "und oder für mit von den der die das ein eine einen eines dem des im in "
    "auf aus zum zur ist sind wird werden nicht auch mehr gegen ohne über "
    "bei bis dass wir sie ihr uns unsere unser euch euer alle allen soll "
    "sollen muss müssen kann können the and for with from this that are our "
    "you your not petition petitionen deutschland").split())
_SIM_SPLIT = re.compile(r"[^a-zäöüßà-ÿ]+")
# Akzente einebnen, damit „Nestlé" und „Nestle" dasselbe Wort sind — beide
# Schreibweisen stehen im Bestand (WeAct schreibt „Nestle", Avaaz „Nestlé").
# ä, ö, ü und ß bleiben BEWUSST stehen: im Deutschen tragen sie Bedeutung,
# „schön" und „schon" wären sonst dasselbe Wort.
_SIM_DIA = str.maketrans({
    "á": "a", "à": "a", "â": "a", "ã": "a", "å": "a",
    "é": "e", "è": "e", "ê": "e", "ë": "e",
    "í": "i", "ì": "i", "î": "i", "ï": "i",
    "ó": "o", "ò": "o", "ô": "o", "õ": "o",
    "ú": "u", "ù": "u", "û": "u",
    "ý": "y", "ÿ": "y", "ñ": "n", "ç": "c", "č": "c",
})


# Was ausgeliefert wird, entscheidet core.brauchbarer_titel — dieselbe Regel,
# nach der das Dashboard seine Meldung baut. Sie stand bis zum 8.8.2026 nur
# hier, weshalb die Kachel die Hälfte des Ausfalls verschwieg (WeMove meldete
# 13 titellose Sätze, es fehlten 54). Ein Satz ohne brauchbaren Titel ist in
# der App nicht lesbar, nicht suchbar und nicht sortierbar; er bleibt im Store,
# damit ein späterer Lauf ihn füllen kann. Am 4.8.26 betraf das 276 der 16.914
# Datensätze, 184 davon bei WeMove.
brauchbarer_titel = core.brauchbarer_titel
PLATZHALTER_TITEL = core.PLATZHALTER_TITEL


def slim(rec: dict) -> dict:
    out = {k: rec.get(k) for k in SLIM_FIELDS if rec.get(k) is not None}
    # Landangabe vereinheitlichen: europarl liefert „Deutschland"/„Germany",
    # Change.org „DE". Unvereinheitlicht stünden zwei Schreibweisen desselben
    # Landes im Paket, und die App hielte sie für zwei Länder. Was land_code()
    # nicht zuordnen kann, fällt hier heraus — aber nicht still: der Rohwert
    # steht in core.land_unbekannt() und wird am Ende des Laufs gemeldet.
    if out.get("country") is not None:
        code = core.land_code(out["country"])
        if code:
            out["country"] = code
        else:
            del out["country"]
    # Fallback: Ältere Datensätze ohne gespeicherte Tags bekommen sie hier beim
    # Export nachträglich (identische Logik wie beim Scrapen).
    if not out.get("tags"):
        tags = core.make_tags(rec)
        if tags:
            out["tags"] = tags
    # Sprachfassungen: Titel und Kurzbeschreibung wiegen wenig und wandern mit
    # in den Datensatz. Der VOLLTEXT nicht – er geht wie der deutsche in ein
    # eigenes Paket (write_texts mit sprache=…), sonst bläht die Liste auf.
    i18n = rec.get("i18n")
    if isinstance(i18n, dict):
        knapp = {lg: {k: v for k, v in (blk or {}).items()
                      if k != "description_full" and v is not None}
                 for lg, blk in i18n.items()}
        knapp = {lg: blk for lg, blk in knapp.items() if blk}
        if knapp:
            out["i18n"] = knapp
    return out


# ----------------------------------------------------------------------------
# „Im Trend": gemessener Zuwachs (27.12.2026)
# ----------------------------------------------------------------------------
# Vorher teilte die App alle Unterschriften durch das Alter der Petition und
# setzte ohne Startdatum EINEN Tag an: eine Avaaz-Kampagne mit 1.086.549
# Unterschriften stand dadurch als „~1.086.549/Tag" ganz vorn. Außerdem musste
# sie dafür beim Start jede Liste laden (20 bis 45 MB).
TREND_TAGE = 7          # Fenster
TREND_FRISCH_TAGE = 21  # ältere Messungen sagen nichts über heute; der
                        # gestaffelte Prüfabstand reicht bis 14 Tage
TREND_JE_PLATTFORM = 15  # Reserve: die App sortiert Unterschriebenes selbst aus


# ----------------------------------------------------------------------------
# Reihenfolge der Listen
# ----------------------------------------------------------------------------
_PLATZHALTER_TITEL = {"test", "tests", "testing", "petition", "none", "nichts",
                      "untitled", "titel", "title"}
ALT_TAGE = 3 * 365


def rang(rec: dict, jetzt: datetime) -> tuple:
    """Sortierschlüssel: Brauchbares, dann sehr Altes, dann Titel ohne Inhalt.

    Innerhalb jeder Gruppe zählt die Unterschriftenzahl wie bisher. Sehr alt
    heißt: seit über drei Jahren offen und ohne gemessenen Zuwachs. Es fällt
    nichts weg, es steht nur weiter hinten. Am 28.12.2026 trafen die Titel
    („N/A", „.", „test") 47 von 54.316 offenen Petitionen."""
    wort = "".join(z for z in rec.get("title") or "" if z.isalpha()).lower()
    if len(wort) < 4 or wort in _PLATZHALTER_TITEL:
        stufe = 2
    else:
        start = _zeitpunkt(rec.get("start_date"))
        stufe = int(bool(start and not rec.get("trend")
                         and jetzt - start > timedelta(days=ALT_TAGE)))
    zahl = rec.get("signatures")
    return stufe, -(zahl if isinstance(zahl, int) else -1)


def _zeitpunkt(wert) -> datetime | None:
    try:
        z = datetime.fromisoformat(str(wert))
    except ValueError:
        return None
    return z if z.tzinfo else z.replace(tzinfo=timezone.utc)


def trend_je_tag(rec: dict, jetzt: datetime) -> int | None:
    """Unterschriften je Tag, gemessen über rund TREND_TAGE. None = unbekannt.

    Unbekannt heißt: weniger als zwei Messpunkte, weniger als ein Tag Abstand
    oder die letzte Messung ist zu alt. Geschätzt wird nichts. Nur wenn die
    Petition selbst jünger als das Fenster ist, zählt ihr Startdatum als
    Messpunkt 0.

    ⚠️ signatures_history bekommt nur bei GEÄNDERTER Zahl einen Eintrag. Steht
    die Zahl still, sagt allein last_checked, dass weiter gemessen wurde; ohne
    diesen Wert bliebe eine eingeschlafene Petition mit ihrem letzten Schub
    stehen."""
    punkte = sorted(
        (z, h["count"]) for h in rec.get("signatures_history") or []
        if isinstance(h.get("count"), int)
        and (z := _zeitpunkt(h.get("checked_at"))) is not None)
    if not punkte:
        return None
    ende = max(punkte[-1][0], _zeitpunkt(rec.get("last_checked"))
               or punkte[-1][0])
    if jetzt - ende > timedelta(days=TREND_FRISCH_TAGE):
        return None
    fenster = timedelta(days=TREND_TAGE)
    start = _zeitpunkt(rec.get("start_date"))
    if start and start < punkte[0][0] and ende - start <= fenster:
        punkte.insert(0, (start, 0))
    davor = [p for p in punkte if p[0] <= ende - fenster]
    basis = davor[-1] if davor else punkte[0]
    tage = (ende - basis[0]).total_seconds() / 86400
    if tage < 1:
        return None
    return max(0, round((punkte[-1][1] - basis[1]) / tage))


def trend_paket(by_platform: dict[str, list[dict]]) -> dict:
    """Inhalt von trend.json: je Plattform die stärksten Zuwächse mit Bild.

    `kampagnen` nennt zu jeder vorkommenden Kampagne alle Adressen. Daran
    erkennt die App, dass jemand die Kampagne in einer anderen Sprache schon
    unterschrieben hat, ohne die Listen zu laden."""
    plattformen: dict[str, list[dict]] = {}
    for key, items in by_platform.items():
        stark = sorted((r for r in items if r.get("trend") and r.get("url")
                        and r.get("image_url") and core.mitzeichenbar(r)),
                       key=lambda r: -r["trend"])[:TREND_JE_PLATTFORM]
        if not stark:
            continue
        plattformen[key] = []
        for r in stark:
            satz = {f: r[f] for f in ("url", "title", "image_url", "signatures",
                                      "trend", "lang", "campaign_id",
                                      "deadline")
                    if r.get(f) is not None}
            titel = {lg: {"title": blk["title"]}
                     for lg, blk in (r.get("i18n") or {}).items()
                     if (blk or {}).get("title")}
            if titel:
                satz["i18n"] = titel
            plattformen[key].append(satz)
    gefragt = {r["campaign_id"] for liste in plattformen.values()
               for r in liste if r.get("campaign_id")}
    adressen: dict[str, set] = defaultdict(set)
    for items in by_platform.values():
        for r in items:
            if r.get("campaign_id") in gefragt and r.get("url"):
                adressen[r["campaign_id"]].add(r["url"])
    return {"plattformen": plattformen,
            "kampagnen": {k: sorted(v) for k, v in sorted(adressen.items())
                          if len(v) > 1}}


# ----------------------------------------------------------------------------
# Verwandtschaft vorab berechnen
# ----------------------------------------------------------------------------
def _tokens(text: str) -> set[str]:
    return {w.translate(_SIM_DIA)
            for w in _SIM_SPLIT.split((text or "").lower())
            if len(w) >= 4 and w not in _SIM_STOP}


def _jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 0.0
    union = len(a | b)
    return len(a & b) / union if union else 0.0


def _score(a: dict, b: dict, w: dict, w_max: float) -> float:
    """0..1 – identischer Titel zählt als dieselbe Petition.

    Die vier klassischen Anteile sind unverändert; NEU ist allein der Zuschlag
    für ein seltenes gemeinsames Schlagwort (Begründung bei den Konstanten)."""
    ta = (a["title_norm"], b["title_norm"])
    if ta[0] and ta[0] == ta[1]:
        return 1.0
    tag_j = _jaccard(a["tagset"], b["tagset"])
    title_j = _jaccard(a["title_tok"], b["title_tok"])
    content_j = _jaccard(a["content_tok"], b["content_tok"])
    same_cat = 1.0 if (a["cat"] and a["cat"] == b["cat"]) else 0.0
    klassisch = (tag_j * 0.45 + title_j * 0.30 +
                 content_j * 0.15 + same_cat * 0.10)
    # Zuschlag: das SELTENSTE Schlagwort, das beide tragen. Maximum und nicht
    # Durchschnitt — ein einziger starker Beleg („nestle") darf nicht von
    # schwachen Treffern („kinder") verwässert werden. Hoch potenziert, damit
    # nur wirklich seltene Schlagwörter zählen: bei 8 von 8.968 Petitionen
    # kommt gut die Hälfte des Zuschlags an, bei 500 von 8.968 fast nichts.
    gemeinsam = a["tagset"] & b["tagset"]
    if not gemeinsam:
        return klassisch
    selten = max(w.get(t, 0.0) for t in gemeinsam) / w_max
    if selten > 1.0:
        selten = 1.0
    return klassisch + (selten ** SIM_NAME_EXP) * SIM_W_NAME


def compute_related(by_platform: dict[str, list[dict]]) -> int:
    """Schreibt "related" in die Datensätze (an Ort und Stelle).

    Verglichen wird nur, was mindestens ein Schlagwort teilt – ein voller
    Alle-gegen-alle-Vergleich wären bei ~9.000 Petitionen 40 Mio. Paare."""
    items = []
    for key, recs in by_platform.items():
        for rec in recs:
            if (rec.get("status") or "online") == "offline":
                continue
            # Beendete Petitionen bleiben außen vor – weder als Vorschlag
            # (man kann sie nicht mehr unterschreiben) noch als Ausgangspunkt.
            # Beim Bundestag sind das ~7.850 Datensätze; ihre "related"-Listen
            # machten allein 4,8 MB der App-Daten aus.
            if rec.get("closed"):
                continue
            # Schlagwörter wie Titelwörter behandeln: kleingeschrieben,
            # akzentfrei. Sonst wäre das Schlagwort „Nestlé" ein anderes Wort
            # als „nestle" aus dem Titel der Nachbarpetition und die beiden
            # Felder könnten einander nie bestätigen.
            tags = {str(t).lower().translate(_SIM_DIA)
                    for t in (rec.get("tags") or []) if str(t).strip()}
            title_tok = _tokens(rec.get("title"))
            if not tags and not title_tok:
                continue
            items.append({
                "rec": rec, "platform": key,
                "tagset": tags,
                "title_norm": (rec.get("title") or "").strip().lower(),
                "title_tok": title_tok,
                "content_tok": _tokens((rec.get("title") or "") + " " +
                                       (rec.get("summary") or "")),
                "cat": (rec.get("category") or "").lower() or None,
            })

    # Häufigkeit jedes SCHLAGWORTS im Gesamtbestand → Gewicht für den Zuschlag.
    # Ein Schlagwort auf 8 von 8.968 Petitionen wiegt 7,0, eines auf 900 nur
    # 2,3; die Bezugsgröße w_max ist das seltenste überhaupt teilbare (2).
    n = max(1, len(items))
    df: Counter = Counter()
    for it in items:
        for t in it["tagset"]:
            df[t] += 1
    gewicht = {t: math.log(n / c) for t, c in df.items() if c}
    w_max = math.log(n / 2) if n > 2 else 1.0

    index = defaultdict(list)
    for i, it in enumerate(items):
        for t in it["tagset"]:
            index[t].append(i)
    # Schlagwörter, die fast überall kleben, bringen keine Verwandtschaft.
    common = {t for t, lst in index.items() if len(lst) > SIM_TAG_MAX_MEMBERS}

    # Zweiter Index über die TITELWÖRTER, nur als Rückfall. Wessen Schlagwörter
    # im ganzen Bestand einmalig sind, wird über den Schlagwort-Index mit
    # NIEMANDEM verglichen und bleibt als einziger ohne Verwandtschaft — am
    # 4.8.26 traf das genau 10 Petitionen. Der Index kostet einmalig ~70.000
    # Einträge; abgefragt wird er nur, wenn oben nichts herauskam.
    wort_index = defaultdict(list)
    for i, it in enumerate(items):
        for t in it["title_tok"]:
            wort_index[t].append(i)

    written = 0
    for i, it in enumerate(items):
        cand: set[int] = set()
        for t in it["tagset"]:
            if t in common:
                continue
            cand.update(index[t])
        cand.discard(i)
        if not cand:
            for t in it["title_tok"]:
                lst = wort_index[t]
                if len(lst) <= SIM_TAG_MAX_MEMBERS:
                    cand.update(lst)
            cand.discard(i)
        scored = []
        schwaechster = None    # bester Treffer UNTERHALB der Schwelle
        for j in cand:
            other = items[j]
            s = _score(it, other, gewicht, w_max)
            if s >= SIM_MIN_SCORE:
                scored.append((s, other))
            elif SIM_FILL_WEAKEST and (schwaechster is None
                                       or s > schwaechster[0]):
                schwaechster = (s, other)
        # Auffüllen greift nur bei einer sonst LEEREN Liste. Wer schon Treffer
        # über der Schwelle hat, bekommt keine schwachen dazugemischt.
        if not scored and schwaechster is not None:
            scored = [schwaechster]
        if not scored:
            continue
        scored.sort(key=lambda x: (-x[0], -(x[1]["rec"].get("signatures") or 0)))
        it["rec"]["related"] = [
            {"url": o["rec"].get("url"), "title": o["rec"].get("title"),
             "platform": o["platform"], "score": round(s, 3)}
            for s, o in scored[:SIM_MAX_PER_PETITION]
        ]
        written += 1
    _uebersetzungen_verknuepfen(items)
    return written


# ----------------------------------------------------------------------------
# Sprachfassungen als solche kennzeichnen
# ----------------------------------------------------------------------------
# ⚠️ ZWEI SPRACHFASSUNGEN SIND NICHT ÜBER TEXTÄHNLICHKEIT ERKENNBAR. Deutscher
# und englischer Text teilen kaum ein Wort; _score() findet sie nie. Deshalb
# entsteht diese Verknüpfung ausschließlich aus einer AUSDRÜCKLICHEN Kennung,
# die der jeweilige Scraper mitgebracht hat — nie aus einer Vermutung:
#   · WeMove   Slug ohne das Sprachsuffix (…-DE / …-EN)
#   · Avaaz    der Slug selbst, er ist in allen Sprachen gleich
#   · Europarl die Petitionsnummer
#   · OpenPetition der Link aus dem Block "module-petition-translations"
#
# Der Regelfall ist allerdings, dass es GAR KEINE zwei Einträge gibt: wo die
# englische Adresse aus der deutschen herleitbar oder direkt verlinkt ist, holt
# der Scraper beide Fassungen und legt sie in EINEN Datensatz (rec["i18n"]).
# Diese Funktion greift nur, wenn zwei Sätze getrennt in den Bestand geraten
# sind — etwa weil beide Sprachfassungen eigenständig entdeckt wurden.
def _uebersetzungen_verknuepfen(items: list[dict]) -> int:
    """Sätze mit gleicher `campaign_id` gegenseitig als Übersetzung eintragen.

    Der Eintrag trägt `rel: "translation"` und einen Höchstwert; die App zeigt
    ihn dadurch mit eigenem Abzeichen und nicht als „bloß ähnlich". Er wird
    VORNE eingefügt und zählt nicht gegen SIM_MAX_PER_PETITION — eine
    Übersetzung derselben Petition ist nie weniger wichtig als der zwölfte
    thematische Treffer."""
    gruppen: dict[str, list[dict]] = defaultdict(list)
    for it in items:
        kennung = it["rec"].get("campaign_id")
        if kennung:
            gruppen[str(kennung)].append(it)
    n = 0
    for mitglieder in gruppen.values():
        if len(mitglieder) < 2:
            continue
        for it in mitglieder:
            rec = it["rec"]
            eigene = rec.get("lang") or "de"
            fremde = [o for o in mitglieder if o is not it
                      and (o["rec"].get("lang") or "de") != eigene]
            if not fremde:
                continue          # gleiche Sprache: keine Übersetzung
            vorhandene = [e for e in (rec.get("related") or [])
                          if e.get("url") not in
                          {o["rec"].get("url") for o in fremde}]
            rec["related"] = [
                {"url": o["rec"].get("url"), "title": o["rec"].get("title"),
                 "platform": o["platform"], "score": 1.0,
                 "rel": "translation", "lang": o["rec"].get("lang") or "de"}
                for o in fremde
            ] + vorhandene
            n += 1
    return n


# ----------------------------------------------------------------------------
# Verwandtschaft in Häppchen auslagern
# ----------------------------------------------------------------------------
SIM_CHUNK = 150          # Petitionen je Paket <key>.s<N>.json, höchstens


def write_similar(key: str, items: list[dict]) -> int:
    """Verwandtschaft aus der Liste nehmen und als <key>.s<N>.json schreiben.

    Sie machte 68 % der Listen aus, gebraucht wird sie erst in einer offenen
    Karte. Der Satz behält die Paketnummer als "sc" und in "related" nur die
    Übersetzungen: an denen erkennt die App, dass eine Kampagne in einer
    anderen Sprache schon unterschrieben ist.

    Die Nummer folgt aus der Adresse, und die Zahl der Pakete wächst nur in
    Verdopplungen. So findet auch eine ältere Liste auf dem Gerät ihr Paket.
    Gibt die Zahl der geschriebenen Pakete zurück."""
    mit = [r for r in items if r.get("related")]
    anzahl = 1
    while anzahl * SIM_CHUNK < len(mit):
        anzahl *= 2
    pakete: dict[int, dict[str, list]] = defaultdict(dict)
    for r in mit:
        n = zlib.crc32(r["url"].encode("utf-8")) % anzahl
        alle = r.pop("related")
        pakete[n][r["url"]] = alle
        r["sc"] = n
        if fassungen := [e for e in alle if e.get("rel") == "translation"]:
            r["related"] = fassungen
    for n, inhalt in pakete.items():
        (OUT_DIR / f"{key}.s{n}.json").write_text(
            json.dumps(inhalt, ensure_ascii=False, sort_keys=True),
            encoding="utf-8")
    return len(pakete)


# ----------------------------------------------------------------------------
# Volltexte in Häppchen auslagern
# ----------------------------------------------------------------------------
def load_text_index() -> dict[str, dict[str, int]]:
    if INDEX_FILE.exists():
        try:
            return json.loads(INDEX_FILE.read_text(encoding="utf-8"))
        except ValueError:
            print(f"  ! {INDEX_FILE} unlesbar – Zuordnung wird neu aufgebaut.")
    return {}


def write_texts(key: str, items: list[dict], texts: list[str | None],
                index: dict[str, dict[str, int]],
                sprache: str | None = None) -> dict[str, str]:
    """Schreibt <key>.t<N>.json und vermerkt die Paketnummer als "tc" am
    Datensatz. Rückgabe: {"<N>": "<Kennung>"} für das Manifest.

    ⚠️ `sprache` schreibt eine EIGENE Reihe <key>.<sprache>.t<N>.json mit
    eigener Nummernzuordnung, und das ist keine Ordnungsliebe: die Pakete sind
    absichtlich byteweise stabil (siehe unten), damit ein Gerät nur nachlädt,
    was sich geändert hat. Englische Texte in die deutschen Pakete zu mischen
    änderte JEDES Paket auf einen Schlag — alle Geräte lüden die vollen ~16 MB
    erneut. Getrennt bleiben die deutschen Pakete unberührt, und wer die App
    auf Deutsch benutzt, lädt die englischen Texte nie.

    Die Paketnummer hängt bewusst NICHT an der Position in `items`: die Liste
    ist nach Unterschriften sortiert, und die ändern sich täglich. Über die
    Position gerechnet wanderten die Petitionen jeden Tag zwischen den Paketen
    hin und her – jedes Gerät hätte alle 16 MB neu geladen, obwohl sich fast
    nichts geändert hat. Stattdessen bekommt jede URL beim ersten Mal eine
    Nummer und behält sie für immer (INDEX_FILE). Neue Petitionen füllen das
    letzte angefangene Paket auf, danach kommt ein neues dazu. So bleiben alte
    Pakete Byte für Byte gleich und wachsen auf dem Gerät zur Bibliothek.

    Die Nummer bleibt, der INHALT nicht: wird ein Text nachgetragen oder
    reparariert, ändert sich ein Paket unter gleicher Nummer. Weil die App
    Volltexte cache-first ausliefert, behielt ein Gerät dann für immer die alte
    Fassung – bisher blieb nur, die ganze Bibliothek zu verwerfen (sw.js,
    TEXTS hochzählen; zweimal passiert, WeAct und 350.org). Deshalb bekommt
    jedes Paket hier eine kurze Kennung über seinen Inhalt. Die App hängt sie
    beim Laden als "?v=" an, und da der Cache auf der vollständigen Adresse
    liegt, holt sich ein GEÄNDERTES Paket von selbst neu, während alle
    unveränderten liegen bleiben."""
    namensraum = key if sprache is None else f"{key}:{sprache}"
    dateibasis = key if sprache is None else f"{key}.{sprache}"
    zuordnung = index.setdefault(namensraum, {})
    belegung = Counter(zuordnung.values())   # auch gelöschte zählen mit, damit
    chunks: dict[int, dict[str, str]] = defaultdict(dict)   # Nummern nie rücken
    for rec, html in zip(items, texts):
        if not html:
            continue
        url = rec["url"]
        n = zuordnung.get(url)
        if n is None:
            n = next((i for i in range(len(belegung) + 1)
                      if belegung[i] < TEXT_CHUNK), 0)
            zuordnung[url] = n
            belegung[n] += 1
        chunks[n][url] = html
        if sprache is None:
            rec["tc"] = n
        else:
            # Der Datensatz wird über die DEUTSCHE Adresse geschlüsselt, auch
            # im fremdsprachigen Paket — sonst fände die App ihren eigenen Text
            # nicht wieder.
            rec.setdefault("i18n", {}).setdefault(sprache, {})["tc"] = n
    kennungen: dict[str, str] = {}
    for n, mapping in chunks.items():
        # sort_keys, damit ein inhaltlich unverändertes Paket auch byteweise
        # unverändert bleibt (sonst wechselt allein die Reihenfolge im JSON)
        # – und damit die Kennung darunter reproduzierbar ist.
        payload = json.dumps(mapping, ensure_ascii=False, sort_keys=True)
        (OUT_DIR / f"{dateibasis}.t{n}.json").write_text(payload,
                                                        encoding="utf-8")
        kennungen[str(n)] = hashlib.sha1(
            payload.encode("utf-8")).hexdigest()[:8]
    return kennungen


def _stamp(iso: str | None) -> float:
    """ISO-Zeitstempel als Sekunden, unlesbares/fehlendes als 0.

    Muss geparst werden, Textvergleich reicht nicht: die Stempel tragen
    verschiedene Zonen — "…T11:47:11+00:00" aus der CI, "…T10:26:42-06:00" vom
    lokalen Lauf. Als Zeichenketten verglichen gilt 10:26 als früher, in
    Wahrheit liegt es vier Stunden SPÄTER. Dieselbe Falle steht in app.js
    (manifestStamp) beschrieben.
    """
    if not iso:
        return 0.0
    try:
        return datetime.fromisoformat(iso).timestamp()
    except ValueError:
        return 0.0


def offene_je_land(items: list[dict]) -> dict[str, int]:
    return dict(Counter(r["country"] for r in items
                        if r.get("country") and core.mitzeichenbar(r)))


def neu_heute(saetze, jetzt: datetime) -> int:
    """Sätze, die in den letzten 24 Stunden dazukamen.

    Nicht die Zahl des letzten Laufs: es laufen zwei am Tag, und fand der
    zweite nichts, meldete die App „Heute nichts Neues“ trotz Neuzugängen
    vom Morgen."""
    ab = jetzt.timestamp() - 24 * 3600
    return sum(ab < _stamp(r.get("first_seen")) <= jetzt.timestamp()
               for r in saetze)


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    jetzt = datetime.now(timezone.utc)
    manifest = {"platforms": [], "generated_at": None, "format": 2}
    # Je Zweig das Register der unbrauchbaren Kandidaten — wird unten als
    # eigene Datei veröffentlicht, damit die Kachelzahl nachprüfbar ist.
    unbrauchbar_je_key: dict[str, dict] = {}
    by_platform: dict[str, list[dict]] = {}
    texts_by_platform: dict[str, list[str | None]] = {}
    # Je Plattform eine Liste, gleich lang und gleich sortiert wie items:
    # {sprache: volltext} pro Petition.
    i18n_texts_by_platform: dict[str, list[dict[str, str | None]]] = {}

    for p in monitor.PLATFORMS:
        entry = {
            "key": p.key,
            "name": p.name,
            "source_url": p.source_url,
            "openness": p.openness,
            "openness_note": p.openness_note,
            "openness_wunsch": p.openness_wunsch,
            "eyebrow": p.eyebrow,
            "language": p.language,
            # Landachse (4.9.2026), Zwilling zu language/languages weiter unten.
            # "country_scope" sagt, WARUM ein Land fehlt, wenn eines fehlt —
            # ohne diese Angabe könnte die App „die Quelle kennt kein Land"
            # nicht von „wir haben es noch nicht geholt" unterscheiden und
            # müsste raten. "country" ist nur bei scope=="fest" gesetzt.
            "country": p.country,
            "country_scope": p.country_scope,
            "live": p.is_live,
            "count": 0,
            "online": 0,
            "signable": 0,
            "new": 0,
            "generated_at": None,
            # ⚠️ Im GERÜST, nicht erst im Erfolgsfall: ein Zweig ohne
            # Bestandsdatei bekäme das Feld sonst gar nicht, und „Feld fehlt"
            # ist von „noch nicht erhoben" nicht zu unterscheiden. null heißt
            # hier immer dasselbe: wir wissen es nicht.
            "bilanz": None,
        }
        if p.is_live and p.data_file and p.data_file.exists():
            try:
                data = json.loads(p.data_file.read_text(encoding="utf-8"))
            except (ValueError, OSError) as e:
                # Ein einziger kaputter Bestand darf nicht den ganzen Export
                # kippen. Plattform überspringen; die alten Pakete werden erst
                # NACH dieser Schleife weggeräumt, gehen hier also nicht verloren.
                print(f"  {p.key}: Bestand unlesbar ({e}) – übersprungen.")
                continue
            meta = data.pop("_meta", {})
            entry["generated_at"] = meta.get("generated_at")
            # ---- Bilanz maschinenlesbar mitgeben (19.9.2026) ---------------
            # ⚠️ Bis hierher war im Manifest KEINE Angabe zur Vollständigkeit.
            # Die Balken des Dashboards wurden beim Seitenbau aus den Beständen
            # gerechnet, und die Bestände werden nicht veröffentlicht — von
            # außen war also nicht prüfbar, ob ein Zweig durch ist.
            # `bilanz` fehlt, solange der Zweig seit der Umstellung nicht
            # gelaufen ist; dann steht das Feld auf null statt auf einem
            # geschätzten Wert. Ein Auswerter muss „noch nicht erhoben" von
            # „nichts offen" unterscheiden können.
            entry["bilanz"] = meta.get("bilanz")
            # ⚠️ count (unten) ist die AUSGELIEFERTE Zahl nach dem Titelfilter,
            # bilanz.im_bestand der BESTAND. Beide nebeneinander, nie
            # gleichsetzen: bei wemove_en sind das 605 gegen 606.
            unbrauchbar_je_key[p.key] = core.als_register(
                meta.get("unbrauchbare"))
            # Titellose Datensätze bleiben im Store, gehen aber nicht in die
            # App — siehe brauchbarer_titel().
            brauchbar = [r for r in data.values() if brauchbarer_titel(r)]
            entry["new"] = neu_heute(brauchbar, jetzt)
            # Jüngster gelungener Abruf. `generated_at` taugt dafür nicht: es
            # wird auch erneuert, wenn die Quelle gesperrt war.
            entry["zuletzt"] = max((r["last_checked"] for r in brauchbar
                                    if r.get("last_checked")),
                                   key=_stamp, default=None)
            verworfen = len(data) - len(brauchbar)
            if verworfen:
                print(f"  {p.key}: {verworfen} Datensatz/Datensätze ohne "
                      f"brauchbaren Titel nicht ausgeliefert")
            # Reihenfolge siehe rang(); Volltext getrennt mitführen,
            # damit Reihenfolge und Paketnummern zusammenpassen.
            pairs = []
            for r in brauchbar:
                satz = slim(r)
                # slim() lässt die Messreihe weg, deshalb aus dem Rohsatz.
                if je_tag := trend_je_tag(r, jetzt):
                    satz["trend"] = je_tag
                pairs.append((satz, r.get("description_full"),
                              {lg: (blk or {}).get("description_full")
                               for lg, blk in (r.get("i18n") or {}).items()}))
            pairs.sort(key=lambda t: rang(t[0], jetzt))
            items = [a for a, _, _ in pairs]
            by_platform[p.key] = items
            texts_by_platform[p.key] = [b for _, b, _ in pairs]
            i18n_texts_by_platform[p.key] = [c for _, _, c in pairs]
            entry["count"] = len(items)
            entry["online"] = sum(1 for r in items
                                  if r.get("status", "online") == "online")
            # Die Zahl für die Kacheln (27.12.2026): `online` heißt nur „Seite
            # erreichbar" und zählt Beendete mit. Beim Bundestag waren das 8.159
            # angekündigte bei 38 mitzeichenbaren Petitionen.
            entry["signable"] = sum(1 for r in items if core.mitzeichenbar(r))
            # ---- Welche Sprachen liefert diese Plattform WIRKLICH? ---------
            # "language" nennt EINE Sprache je Plattform und war bis zum
            # 8.8.2026 richtig. Seither liefern sieben der elf zwei Sprachen,
            # und das Feld wurde mehrdeutig: die App gruppiert danach die
            # Kacheln UND filtert danach im Einrichtungs-Assistenten ("welche
            # Sprachen willst du sehen"). Als europarl von "en" auf "de"
            # wechselte, verschwand deshalb die ganze Gruppe
            # "Englischsprachige Plattformen" — obwohl europarl seine
            # englischen Texte weiter mitbringt, nur eben als i18n-Block.
            #
            # "languages" wird deshalb aus den DATEN abgeleitet statt von Hand
            # gepflegt: Hauptsprache zuerst, dann alles, was als i18n-Block
            # tatsächlich vorkommt. Eine Plattform, deren Übersetzungen noch
            # nicht geholt wurden (--keine-sprachen), meldet hier ehrlich nur
            # ihre eine Sprache.
            haupt = p.language or "de"
            sprachen = {r.get("lang") or haupt for r in items}
            sprachen |= {lg for r in items for lg in (r.get("i18n") or {})}
            entry["languages"] = ([haupt] +
                                  sorted(s for s in sprachen if s != haupt))
            # ---- Welche LÄNDER liefert diese Plattform wirklich? -------------
            # Genau wie bei den Sprachen aus den DATEN abgeleitet, nicht von
            # Hand gepflegt. Drei Fälle, und der dritte ist der heikle:
            #   "fest"     → das eine deklarierte Land (die Sätze tragen keins)
            #   "keine"    → leer, und das ist eine AUSSAGE: die Quelle kennt
            #                die Größe Land nicht. Die App zeigt sie unter
            #                „International".
            #   "mehrere"  → das, was in den Sätzen steht. Heute ist das bei
            #                openPetition und foodwatch NICHTS, weil das Land
            #                dort nicht ableitbar ist. Eine leere Liste bei
            #                scope=="mehrere" heißt „noch unbekannt", NICHT
            #                „kein Land" — die App darf danach nicht ausblenden.
            # Dazu die ZAHL je Land. Die Liste allein reicht nicht: die App
            # muss unterscheiden können, ob ein Land den Bestand trägt oder ein
            # Streuner ist. Ohne diese Zahl hat die Ländervorwahl am 4.9.2026
            # „Vereinigte Staaten" mit EINER Petition vorausgewählt, weil das
            # Gerät auf en-US stand — gemessen bei openPetition:
            # DE 1.636 · AT 181 · CH 76 · IT 3 · BE 2 · HR/ES/LU/US/AU je 1.
            if p.country_scope == "fest":
                entry["countries"] = [p.country] if p.country else []
                entry["country_counts"] = ({p.country: entry["online"]}
                                           if p.country else {})
            elif p.country_scope == "mehrere":
                zaehl: dict[str, int] = {}
                for r in items:
                    if r.get("status", "online") != "online":
                        continue
                    c = core.land_code(r.get("country"))
                    if c:
                        zaehl[c] = zaehl.get(c, 0) + 1
                entry["countries"] = sorted(zaehl)
                entry["country_counts"] = zaehl
                # Offene je Land: die App zieht abgewählte Länder an der
                # Kachel ab.
                entry["signable_counts"] = offene_je_land(items)
            else:
                entry["countries"] = []
                entry["country_counts"] = {}
            # Jüngster Plattform-Stempel, nicht der erste, der vorbeikommt:
            # vorher stand hier der Stempel der ERSTEN Live-Plattform in
            # monitor.PLATFORMS. Nach einem publish-Lauf am 29.7.26 um 18:59
            # meldete das Manifest deshalb weiter den 28.7. — der Wert sagte
            # nichts über den Stand des Pakets, sondern nur über eine einzelne
            # Plattform. Die App rechnet sich ihr Maß selbst aus (app.js,
            # manifestStamp: Maximum über manifest.platforms) und hing nie an
            # diesem Feld; es steht für Menschen und andere Leser da und soll
            # deshalb auch stimmen.
            if _stamp(entry["generated_at"]) > _stamp(manifest["generated_at"]):
                manifest["generated_at"] = entry["generated_at"]
        manifest["platforms"].append(entry)

    # Verwandtschaft über ALLE Plattformen hinweg – muss vor dem Schreiben
    # laufen, weil "related" in den Datensätzen landet.
    related_n = compute_related(by_platform)

    text_index = load_text_index()
    chunks_total = 0
    # Kennungen je Paket ins Manifest, damit die App "?v=" anhängen kann. Muss
    # nach write_texts passieren (die Kennung entsteht erst beim Schreiben) und
    # vor dem Schreiben des Manifests.
    eintrag_je_key = {e["key"]: e for e in manifest["platforms"]}
    # Alte Volltext-Pakete jetzt wegräumen – NACH dem erfolgreichen Laden aller
    # Bestände und unmittelbar vor dem Neuschreiben. Früher stand das ganz am
    # Anfang von main(); ein kaputtes JSON in der Ladeschleife ließ die Pakete
    # dann gelöscht, aber nicht neu geschrieben zurück (webapp/data ohne Texte).
    # So bleiben Reste geschrumpfter Plattformen weg, ein Ladefehler kostet aber
    # keine Textpakete mehr.
    for old in OUT_DIR.glob("*.[ts][0-9]*.json"):
        old.unlink()
    sim_pakete = 0
    for key, items in by_platform.items():
        kennungen = write_texts(key, items, texts_by_platform[key], text_index)
        chunks_total += len(kennungen)
        if key in eintrag_je_key:
            eintrag_je_key[key]["tv"] = kennungen
        # Fremdsprachige Volltexte: je Sprache eine eigene Paketreihe. Welche
        # Sprachen vorkommen, sagen die Daten – nicht eine Liste hier, die
        # stillschweigend veralten könnte, sobald ein Scraper eine dritte
        # Sprache mitbringt.
        je_sprache = i18n_texts_by_platform.get(key) or []
        sprachen = sorted({lg for eintrag in je_sprache for lg in eintrag})
        for lg in sprachen:
            texte = [(eintrag or {}).get(lg) for eintrag in je_sprache]
            if not any(texte):
                continue
            kenn_lg = write_texts(key, items, texte, text_index, sprache=lg)
            chunks_total += len(kenn_lg)
            if key in eintrag_je_key:
                eintrag_je_key[key].setdefault("tvl", {})[lg] = kenn_lg
        sim_pakete += write_similar(key, items)
        (OUT_DIR / f"{key}.json").write_text(
            json.dumps(items, ensure_ascii=False), encoding="utf-8")
    INDEX_FILE.write_text(
        json.dumps(text_index, ensure_ascii=False, sort_keys=True),
        encoding="utf-8")

    trend = trend_paket(by_platform)
    (OUT_DIR / "trend.json").write_text(
        json.dumps(trend, ensure_ascii=False), encoding="utf-8")
    # Steht im Manifest, damit hole_live_daten.py die Datei in die APK nimmt.
    manifest["trend"] = sum(len(v) for v in trend["plattformen"].values())
    print(f"  trend.json: {manifest['trend']} Petitionen von "
          f"{len(trend['plattformen'])} Plattformen")

    (OUT_DIR / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---- Die unbrauchbaren Kandidaten als eigene Ausgabe (19.9.2026) -------
    # Getrennt von den Petitionsdaten, weil es KEINE Petitionen sind: sie
    # gehören weder in die App noch in die Zählung. Aber sie sind der Grund,
    # warum eine Kachel nicht auf 100 % stand — ohne die Liste bleibt die Zahl
    # eine Behauptung. Die Datei ist die Nachprüfung dazu.
    # ⚠️ Der Zeitstempel ist der der EINORDNUNG, nicht des letzten Abrufs; das
    # Register läuft ab (UNBRAUCHBAR_ERNEUT_NACH_TAGEN in wemove_scraper.py),
    # eine Seite kann also zurückkehren. „unbrauchbar" heißt hier deshalb
    # „beim letzten Hinsehen keine Petition", nicht „für immer erledigt".
    unbrauchbar = {
        "generated_at": manifest["generated_at"],
        "hinweis": ("Kandidaten, die geholt und geprueft wurden und keine "
                    "Petition sind (Test-, Entwurfs- oder Inhaltsseiten). "
                    "Sie zaehlen in der Bilanz als erledigt, nicht als "
                    "Rueckstand."),
        "zweige": {k: {"anzahl": len(reg),
                       "eintraege": [{"slug": s, "eingeordnet": z or None}
                                     for s, z in sorted(reg.items())]}
                   for k, reg in sorted(unbrauchbar_je_key.items()) if reg},
    }
    unbrauchbar["gesamt"] = sum(z["anzahl"]
                                for z in unbrauchbar["zweige"].values())
    (OUT_DIR / "unbrauchbar.json").write_text(
        json.dumps(unbrauchbar, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  unbrauchbar.json: {unbrauchbar['gesamt']} Eintrag/Einträge "
          f"aus {len(unbrauchbar['zweige'])} Zweig(en)")

    # Scraper-Dashboard als Status-Snapshot mit auf GitHub Pages ausliefern.
    # Die Datei ist gitignoriert und entsteht ausschließlich zur Laufzeit.
    # Fehlte sie, lieferte der Pages-Deploy die Status-Ansicht nicht mit und
    # die URL antwortete 404 — das blieb tagelang unbemerkt, weil publish.py
    # sie stillschweigend übersprang. Nur zu MELDEN reicht aber auch nicht:
    # geschrieben wird sie von monitor.py, und wenn dessen Lauf in der Frist
    # abgebrochen wird oder publish.py allein läuft, hat sie niemand erzeugt.
    #
    # Deshalb wird die Pages-Fassung hier NEU GEBAUT statt kopiert (8.8.2026).
    # Kopieren war der Fehler: die Server-Fassung trägt Bedienelemente, die es
    # auf Pages nicht geben kann — elf Listen-Links ins 404, ein Startknopf
    # ohne Server und ein 2-Sekunden-Polling, das dauerhaft ins Leere lief.
    # ``schnappschuss=True`` lässt genau diese Teile weg; die Zahlen stehen
    # ohnehin in denselben Stores, aus denen dieses Skript gerade gelesen hat.
    dashboard.write_dashboard(monitor.PLATFORMS, ziel=OUT_DIR.parent / "dashboard.html",
                         schnappschuss=True)
    print("dashboard.html → webapp/ (Nur-Lesen-Schnappschuss via Pages-URL)")

    live = [p for p in manifest["platforms"] if p["live"]]
    total = sum(p["count"] for p in live)
    list_mb = sum(f.stat().st_size for f in OUT_DIR.glob("*.json")
                  if not re.search(r"\.[ts]\d+$", f.stem)) / 1048576
    text_mb = sum(f.stat().st_size
                  for f in OUT_DIR.glob("*.t[0-9]*.json")) / 1048576
    print(f"publish: {len(live)} Live-Plattformen, {total} Petitionen → {OUT_DIR}/")
    print(f"  Listen: {list_mb:.1f} MB · Volltexte: {text_mb:.1f} MB "
          f"in {chunks_total} Paketen")
    print(f"  Verwandtschaft vorberechnet für {related_n} Petitionen "
          f"in {sim_pakete} Paketen")

    # Landachse: was gefunden wurde, und was nicht zugeordnet werden konnte.
    # ⚠️ Die zweite Zeile ist die wichtigere. Eine Zuordnungstabelle, die
    # unbekannte Werte still verwirft, sieht bis zum Tag der Lockerung des
    # Länderfilters vollkommen gesund aus — und wirft dann 26 Mitgliedstaaten
    # weg, ohne dass jemand etwas merkt. Deshalb steht der Rohwert hier.
    mit_land = sorted({c for p in live for c in (p.get("countries") or [])})
    print(f"  Länder im Bestand: {', '.join(mit_land) if mit_land else '—'}")
    offen = core.land_unbekannt()
    if offen:
        proben = ", ".join(f"{k!r}×{n}" for k, n in
                           sorted(offen.items(), key=lambda kv: -kv[1])[:8])
        print(f"::warning::Landangabe nicht zuordenbar bei "
              f"{sum(offen.values())} Sätzen ({len(offen)} verschiedene): "
              f"{proben} – core._LAND_NAMEN ergänzen.")


if __name__ == "__main__":
    main()

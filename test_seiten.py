#!/usr/bin/env python3
"""Prüft die Auslesefunktionen der elf Plattformen gegen gekürzte Beispielseiten.

    python3 test_seiten.py        Exit 0 = alles grün, sonst 1

Kein Netz: eine Fetcher-Attrappe liefert die Dateien aus testseiten/ aus, der
Verbindungsaufbau ist gesperrt. Gerüst, Feldnamen und Zahlen der Seiten sind
echt (Abruf 27.12.2026), Titel, Texte, Namen und Kennungen sind erfunden.

Je Plattform drei Arten von Zeilen:
  OK / FEHLER  Sollwerte und Gegenprobe. Bei der Gegenprobe ist ein Anker der
               Seite umbenannt; der Wert MUSS sich dann ändern, sonst prüft
               der Sollwert nichts.
  LÜCKE        bekannter Mangel der Auslesefunktion, zählt nicht als Fehler.
               Ist er behoben, meldet das Programm es; der richtige Wert gehört
               dann nach SOLL.
"""
from __future__ import annotations

import contextlib
import importlib
import io
import re
import socket
import sys
from pathlib import Path

ORDNER = Path(__file__).resolve().parent / "testseiten"
PLATTFORMEN = ("avaaz", "bundestag", "changeorg", "eko", "europarl",
               "foodwatch", "innnit", "openpetition", "threefifty", "weact",
               "wemove")

TITEL = "Beispielpetition für mehr Parkbänke"
SLUG = "beispielpetition-parkbaenke"
PERSON = "Erika Beispiel"
ZIEL = "Stadtrat Musterstadt"

# Zählerantworten sind einzeilig und stehen deshalb hier statt in einer Datei.
AVAAZ_STATS = '{\n    "signatures": 2878,\n    "base_signatures": 2878\n}'
ACTIONKIT = ('actionkit.forms.onProgressLoaded({"total": {"actions": %d}, '
             '"goal": %d, "goal_type": "%s", "recent": {"actions": 0}, '
             '"time": 1798431746.019602, "age": 0.0023598670959472656})')


def _netz_gesperrt(*_a, **_k):
    raise OSError("test_seiten.py darf nicht ins Netz")


class Antwort:
    def __init__(self, url: str, text: str = "", status: int = 200,
                 kopf: dict | None = None):
        self.url, self.text, self.status_code = url, text, status
        self.ok = status < 400
        self.headers = kopf or {}
        self.history: list = []


class Attrappe:
    """Ersatz für core.Fetcher: kennt nur die Adressen aus `seiten`."""
    delay = 0

    def __init__(self, seiten: dict[str, str], umleitung: dict | None = None):
        self.seiten, self.umleitung = seiten, umleitung or {}
        self.session = self
        self.unbekannt: list[str] = []

    def allowed(self, _url: str) -> bool:
        return True

    def get(self, url: str, timeout=None, allow_redirects=True):
        if url in self.umleitung:
            return Antwort(url, status=302,
                           kopf={"Location": self.umleitung[url]})
        if url in self.seiten:
            return Antwort(url, self.seiten[url])
        self.unbekannt.append(url)
        return None


# ----------------------------------------------------------------------------
# Je Plattform: Texte → Datensatz, über die echte Funktion des Scrapers
# ----------------------------------------------------------------------------
def _mit_status(ergebnis) -> dict:
    status, rec = ergebnis[0], ergebnis[1]
    return {**(rec or {}), "_status": status}


def avaaz(m, t):
    slug = "beispielpetition_parkbaenke"
    return _mit_status(m.scrape_petition(Attrappe({
        f"{m.BASE_URL}/community_petitions/de/{slug}/": t[0],
        f"{m.BASE_URL}/stats/petition/1000001_stats.json": t[1]}), slug))


def bundestag(m, t):
    url = f"{m.BASE_URL}/petitionen/_2026/_01/_02/Petition_100001.nc.html"
    return _mit_status(m.scrape_petition(Attrappe({url: t[0]}), "100001", url))


def changeorg(m, t):
    return _mit_status(m.scrape_petition(
        Attrappe({f"{m.BASE_URL}/p/{SLUG}": t[0]}), SLUG))


def eko(m, t):
    return _mit_status(m.scrape_petition(
        Attrappe({f"{m.BASE_URL}/a/{SLUG}": t[0]}), SLUG))


def europarl(m, t):
    # Nicht scrape_petition: das fragt zusätzlich das Dokumentenregister ab.
    slug = "9001-2026"
    return m.parse_detail(t[0], m._detail_url(slug, "en"), slug, "en")


def foodwatch(m, t):
    return _mit_status(m.scrape_petition(
        Attrappe({f"{m.LIST_URL}/{SLUG}": t[0]}), SLUG))


def innnit(m, t):
    return _mit_status(m.scrape_petition(
        Attrappe({f"{m.BASE_URL}/{SLUG}": t[0]}), SLUG))


def openpetition(m, t):
    return _mit_status(m.scrape_petition(
        Attrappe({f"{m.BASE_URL}/petition/online/{SLUG}": t[0]}), SLUG))


def threefifty(m, t):
    # Titel und Adresse stammen hier aus der Listen-API, nicht von der Seite.
    start = f"{m.BASE_URL}/cms/view_by_page_id/10001"
    api = {"title": TITEL, "url": start, "button_cta": "Submit",
           "description": "", "image": f"{m.BASE_URL}/beispiel.jpg"}
    f = Attrappe({f"{m.BASE_URL}/sign/{SLUG}/": t[0],
                  f"{m.BASE_URL}/progress/{SLUG}": t[1]},
                 {start: f"/sign/{SLUG}/"})
    return _mit_status(m.scrape_action(f, "10001", api, sprache="en"))


def weact(m, t):
    url = f"{m.BASE_URL}/petitions/{SLUG}"
    return _mit_status(m.scrape_petition(
        Attrappe({url: t[0], url + ".json": t[1]}), SLUG))


def wemove(m, t):
    page = "2023-09-beispiel-parkbaenke-petition-DE"
    return _mit_status(m.scrape_petition(Attrappe({
        f"{m.BASE_URL}/sign/{page}": t[0],
        f"{m.BASE_URL}/progress/{page}": t[1]}), page))


class Enthaelt:
    """Sollwert für lange Texte: alle Teile kommen in dieser Reihenfolge vor."""
    def __init__(self, *teile: str):
        self.teile = teile

    def __eq__(self, wert) -> bool:
        return bool(re.search(".*".join(map(re.escape, self.teile)),
                              str(wert or ""), re.S))

    def __repr__(self) -> str:
        return "enthält " + " … ".join(map(repr, self.teile))


class BeginntMit(Enthaelt):
    def __eq__(self, wert) -> bool:
        return str(wert or "").startswith(self.teile[0])

    def __repr__(self) -> str:
        return f"beginnt mit {self.teile[0]!r}"


# (Plattform, Fall, Texte, Sollwerte, Gegenproben)
# Texte: Dateinamen aus testseiten/ oder wörtlicher Inhalt.
# Gegenprobe: (alter Anker, neuer Anker, Feld, das sich ändern muss)
FAELLE = [
    ("avaaz", "Bürgerpetition", ["avaaz_petition.html", AVAAZ_STATS],
     {"_status": "online", "title": TITEL, "signatures": 2878, "goal": 3000,
      "start_date": "2020-10-07T18:37:38+02:00", "petition_id": 1000001,
      "started_by": PERSON, "recipient": ZIEL, "lang": "de",
      "updates.0.timestamp": "2021-03-03T14:45:33+01:00",
      "description_full": Enthaelt("<p>", "Parkbänke")},
     [("petitionId =", "petitionNr =", "signatures"),
      ("createdAtTimestamp =", "erstelltAm =", "start_date"),
      ("user-petition-data", "user-petition-info", "started_by")]),

    ("bundestag", "beendet", ["bundestag_beendet.html"],
     {"_status": "online", "signatures": 3255, "goal": 30000, "closed": True,
      "recipient": "Deutscher Bundestag · Petitionsausschuss",
      "description_full": Enthaelt("Text der Petition", "Begründung",
                                   "Parkbänke")},
     [("Anzahl Online-Mitzeichnungen", "Zahl der Mitzeichnungen",
       "signatures"),
      ("<strong>Status</strong>", "<strong>Stand</strong>", "closed"),
      ("read-more__text-box", "read-more__inhalt", "description_full")]),

    ("bundestag", "laufend", ["bundestag_laufend.html"],
     {"_status": "online", "signatures": 34, "goal": 30000, "closed": False,
      "phase": "mitzeichnung", "deadline": "2026-12-28",
      "description_full": Enthaelt("Text der Petition", "Begründung",
                                   "Parkbänke")},
     [("in der Mitzeichnung", "offen", "closed"),
      ("<strong>Mitzeichnungsfrist</strong>", "<strong>Frist</strong>",
       "deadline")]),

    ("changeorg", "deutsch", ["changeorg_petition.html"],
     {"_status": "online", "title": TITEL, "signatures": 1789, "goal": 2500,
      "start_date": "2026-07-01", "started_by": PERSON, "country": "DE",
      "lang": "de", "category": "Sport", "closed": False,
      # Der lange Text hinter "ask", nicht der gekürzte SEO-Block davor.
      "description_full": Enthaelt("lang genug ist.</p>",
                                   "<p>Musterstadt")},
     [('"signatureCount":{"displayed"', '"signCount":{"displayed"',
       "signatures"),
      ('"ask":', '"headline":', "title"),
      ('"tags":[', '"topics":[', "category"),
      # Nur freie Schlagwörter: lieber kein Thema als eines von Tausenden.
      ('"slug":"sport-11"},{"id":"1000002","name":"Frauenrechte",'
       '"slug":"frauenrechte"}', '"slug":"sport-de-de"}', "category"),
      ('"redacted":false', '"hidden":false', "closed"),
      ('"originalLocale":', '"sourceLocale":', "_status")]),
    ("changeorg", "beendet", [
        (ORDNER / "changeorg_petition.html").read_text(encoding="utf-8")
        .replace('"status":"PUBLISHED","redacted"',
                 '"status":"VICTORY","redacted"')],
     {"_status": "online", "title": TITEL, "closed": True}, []),

    ("eko", "Vorlage Champaign", ["eko_petition.html"],
     {"_status": "online", "title": TITEL, "signatures": 128858,
      "goal": 150000, "start_date": "2023-09-07", "started_by": "Ekō",
      "lang": "de", "campaign_id": "eko:1000001",
      "description_full": Enthaelt("Parkbänke")},
     [('"signatures":"', '"supporters":"', "signatures"),
      ('"goal_k":', '"goal":', "goal"),
      ("center-content ", "middle-content ", "description_full")]),

    ("europarl", "englisch", ["europarl_petition.html"],
     {"title": "Petition 9001/2026: more park benches in Musterstadt",
      "started_by": "E. B. (German)", "category": "Immigration",
      "country": "Spain", "start_date": "2026",
      "updates.0.text": "Status: Available to supporters",
      # Doppelt maskiertes Apostroph muss aufgelöst sein.
      "summary": Enthaelt("Musterstadt 'on every square'")},
     [("<span>Topics</span>", "<span>Themes</span>", "category"),
      ("Status:", "State:", "updates.0.text"),
      ("<h2>Petition Summary</h2>", "<h2>Abstract</h2>", "summary")]),

    ("foodwatch", "laufend", ["foodwatch_laufend.html"],
     {"_status": "online", "title": TITEL, "signatures": 401358,
      "country": "DE", "closed": None, "started_by": "foodwatch",
      "description_full": Enthaelt("Parkbänke")},
     [('id="form-counter"', 'id="form-zaehler"', "signatures"),
      ("document-content__content", "document-content__text",
       "description_full")]),
    ("foodwatch", "beendet", ["foodwatch_beendet.html"],
     {"_status": "online", "title": TITEL, "signatures": 26557,
      "closed": True, "phase": "beendet", "deadline": "2026-10-28",
      "country": "DE"},
     [("mit insgesamt", "mit", "signatures")]),
    ("foodwatch", "beendet, zweiter Wortlaut",
     [(ORDNER / "foodwatch_beendet.html").read_text(encoding="utf-8").replace(
         "Die Aktion wurde am 28.10.2026 mit insgesamt 26.557 Unterschriften "
         "beendet.",
         "Die Aktion ist seit dem 27. November 2026 beendet, und zwar aus "
         "gutem Grund! 69.095 Menschen haben unseren Appell an die "
         "Verantwortlichen unterschrieben.")],
     {"_status": "online", "signatures": 69095, "closed": True,
      "phase": "beendet", "deadline": "2026-11-27"},
     [("seit dem 27. November 2026 beendet", "zu Ende", "closed")]),

    ("innnit", "Detailseite", ["innnit_petition.html"],
     {"_status": "online", "title": TITEL, "signatures": 5510, "goal": 10000,
      "start_date": "2022-12-05T09:16:36", "category": "Menschenrechte",
      "recipient": f"{ZIEL}, Oberbürgermeisterin Musterstadt",
      "started_by": PERSON, "url": f"https://innn.it/{SLUG}",
      "description_full": Enthaelt("<p>", "Parkbänke")},
     [('"signatureCount":', '"signCount":', "signatures"),
      ('"signatureTarget":', '"signTarget":', "goal"),
      ('"name":"Erika Beispiel"', '"title":"Erika Beispiel"', "started_by"),
      ('"signable":', '"petition":', "_status")]),
    # So liefert das Listen-API 72 der 2.422 Petitionen.
    ("innnit", "Name nur in _initiators", [
        (ORDNER / "innnit_petition.html").read_text(encoding="utf-8")
        .replace('"initiators":[{', '"initiators":[],"alt":[{')],
     {"_status": "online", "started_by": PERSON}, []),

    ("openpetition", "laufend", ["openpetition_petition.html"],
     {"_status": "online", "title": TITEL, "signatures": 2280, "goal": 2500,
      "start_date": "2025-09-01", "closed": False, "country": "DE",
      "category": "Umwelt", "started_by": PERSON, "recipient": ZIEL,
      "lang": "de", "campaign_id": f"openpetition:{SLUG}",
      "description_full": Enthaelt("Parkbänke", "<h3>Begründung</h3>")},
     [("progress-box", "fortschritt-box", "signatures"),
      ("module-petition-status-bar", "module-petition-status", "start_date"),
      ("petition-reason", "petition-grund", "description_full"),
      ("Petition richtet sich an:", "Empfänger:", "recipient"),
      ('dir="ltr" lang="de">', 'dir="ltr" lang="bg">', "lang")]),

    ("threefifty", "englisch, /sign/",
     ["threefifty_petition.html", ACTIONKIT % (45002, 1000, "actions")],
     {"_status": "online", "title": TITEL, "signatures": 45002, "goal": 1000,
      "category": "Petition", "lang": "en",
      "campaign_id": f"threefifty:{SLUG}", "summary": BeginntMit("Musterstadt"),
      "description_full": Enthaelt("Parkbänke",
                                   "<h3>Der ganze Text des Aufrufs</h3>",
                                   "Parkbänke")},
     [('"total":', '"summe":', "signatures"),
      ('id="petition-text"', 'id="appeal-text"', "description_full")]),

    ("weact", "laufend", ["weact_petition.html", "weact_petition.json"],
     {"_status": "online", "title": TITEL, "signatures": 156649,
      "petition_id": 1000001, "closed": False, "category": "Soziales",
      "category_url": "https://weact.campact.de/categories/soziales",
      "recipient": ZIEL,
      "description_full": Enthaelt("<p>Musterstadt",
                                   "<h3>Warum ist das wichtig?</h3>",
                                   "<p>Musterstadt")},
     [('"signature_count":', '"sign_count":', "signatures"),
      ("signatureFormHidden", "signFormHidden", "closed"),
      ("trix-content", "rich-content", "description_full")]),

    ("wemove", "deutsch",
     ["wemove_petition.html", ACTIONKIT % (1718, 1, "users")],
     {"_status": "online", "title": TITEL, "signatures": 1718, "goal": 2000,
      "start_date": "2023-09-01", "lang": "de",
      "campaign_id": "wemove:2023-09-beispiel-parkbaenke-petition",
      "summary": BeginntMit(TITEL),
      "description_full": Enthaelt("Appell", "Parkbänke",
                                   "Warum das wichtig ist", "Parkbänke")},
     [('"total":', '"summe":', "signatures"),
      ("language-pickers", "sprachwahl", "summary"),
      ("article>", "section>", "description_full")]),
]

# Bekannte Mängel, an den echten Seiten gemessen; derzeit keine.
# (Plattform, Text, Dateien, Ersetzung oder None, Feld, heutiger Wert,
#  zulässige richtige Werte)
LUECKEN: list[tuple] = []


def feld(rec: dict, pfad: str):
    wert = rec
    for teil in pfad.split("."):
        try:
            wert = wert[int(teil)] if teil.isdigit() else wert.get(teil)
        except (AttributeError, IndexError, TypeError):
            return None
    return wert


def lade(quellen: list[str]) -> list[str]:
    return [(ORDNER / q).read_text(encoding="utf-8")
            if re.fullmatch(r"[a-z]+_\w+\.(?:html|json)", q) else q
            for q in quellen]


def lies(plattform: str, texte: list[str]) -> dict:
    """Die echte Auslesefunktion laufen lassen; ihr Protokoll bleibt still."""
    modul = importlib.import_module(f"{plattform}_scraper")
    with contextlib.redirect_stdout(io.StringIO()):
        return globals()[plattform](modul, texte)


def kurz(wert) -> str:
    text = repr(wert)
    return text if len(text) <= 70 else text[:67] + "..."


def main() -> int:
    socket.socket.connect = _netz_gesperrt
    socket.create_connection = _netz_gesperrt
    import i18n_helfer
    i18n_helfer.setze_aktiv(False)      # keine zweite Sprachfassung holen

    gut = schlecht = luecken = 0
    voll: dict[str, set] = {}

    def melde(ok: bool, zeile: str) -> None:
        nonlocal gut, schlecht
        gut, schlecht = gut + ok, schlecht + (not ok)
        print(("OK      " if ok else "FEHLER  ") + zeile)

    for plattform, fall, quellen, soll, proben in FAELLE:
        name = f"{plattform} ({fall})"
        try:
            texte = lade(quellen)
            rec = lies(plattform, texte)
        except Exception as exc:                # noqa: BLE001 - als Befund
            melde(False, f"{name}: {exc!r}")
            continue
        voll.setdefault(plattform, set()).add("soll")
        for pfad, erwartet in soll.items():
            ist = feld(rec, pfad)
            ok = erwartet == ist
            melde(ok, f"{name}: {pfad} = {kurz(ist)}"
                  + ("" if ok else f" – erwartet {kurz(erwartet)}"))
        for alt, neu, pfad in proben:
            zeile = f"{name}: Gegenprobe ohne {alt!r}"
            if not any(alt in t for t in texte):
                melde(False, f"{zeile}: Anker steht nicht in der Seite")
                continue
            try:
                ist = feld(lies(plattform, [t.replace(alt, neu)
                                            for t in texte]), pfad)
            except Exception as exc:            # noqa: BLE001 - als Befund
                melde(False, f"{zeile}: {exc!r}")
                continue
            voll[plattform].add("probe")
            melde(not soll[pfad] == ist, f"{zeile}: {pfad} = {kurz(ist)}")

    for plattform, text, quellen, tausch, pfad, heute, richtig in LUECKEN:
        try:
            texte = lade(quellen)
            if tausch:
                assert tausch[0] in texte[0], "Textstelle fehlt in der Seite"
                texte[0] = texte[0].replace(*tausch)
            ist = feld(lies(plattform, texte), pfad)
        except Exception as exc:                # noqa: BLE001 - als Befund
            melde(False, f"{plattform}: bekannte Lücke {pfad}: {exc!r}")
            continue
        if any(r == ist for r in richtig):
            print(f"BEHOBEN {plattform}: {pfad} = {kurz(ist)} – bitte nach "
                  f"FAELLE übernehmen")
        elif heute == ist:
            luecken += 1
            print(f"LÜCKE   {plattform}: {text} ({pfad} = {kurz(ist)})")
        else:
            melde(False, f"{plattform}: {pfad} = {kurz(ist)} – weder der "
                  f"bekannte noch ein richtiger Wert")

    fertig = [p for p in PLATTFORMEN if voll.get(p) == {"soll", "probe"}]
    fehlt = [p for p in PLATTFORMEN if p not in fertig]
    if fehlt:
        melde(False, "nicht vollständig geprüft: " + ", ".join(fehlt))
    print(f"\n{gut} OK, {schlecht} Fehler, {luecken} bekannte Lücken, "
          f"{len(fertig)} von {len(PLATTFORMEN)} Plattformen geprüft")
    return 1 if schlecht or fehlt else 0


if __name__ == "__main__":
    sys.exit(main())

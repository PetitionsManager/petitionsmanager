#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Alle Sonderregeln, die am NAMEN einer Plattform hängen, an einer Stelle.

Was hier nicht steht, gilt für alle gleich. Eigenschaften, die zur Plattform
selbst gehören (Sprache, Land, Offenheit, Nachprüf-Staffel), stehen in ihrem
Platform-Eintrag im jeweiligen Scraper. Ohne Importe, damit auch die kleinen
ci_*.py-Helfer die Datei ohne die Abhängigkeiten des Kerns lesen können.
"""

# ==== Wer pflegt den Bestand? ===============================================

# Plattformen, deren Quelle automatische Abrufe aus der CI sperrt (WAF), die
# aber von einem gewöhnlichen Anschluss aus erreichbar sind: ihr Bestand wird
# per lokalem monitor.py-Lauf + store_aus_repo gepflegt. eko gehört NICHT
# hierher — dort sperrt der Checkpoint jeden, ein lokaler Lauf hilft nicht.
# ⚠️ openpetition dazu am 4.10.2026: dort sperrt kein WAF, die CI kommt
# netzwerkseitig gar nicht an den Host. Anmerkung aus Lauf #117: „Host
# ausgelassen (robots.txt nicht lesbar): www.openpetition.de … Failed to
# establish a new connection". Folge: bilanz = gefunden 0 / offen 0 bei 2.380
# ausgelieferten Sätzen — in der CI kann dort keine neue Petition mehr
# entdeckt werden, und die Kachel sieht dabei ruhig aus. Von diesem Rechner
# antwortet dieselbe Seite mit HTTP 200 und 18 Slugs auf Seite 1 (gemessen
# 4.10.2026), der lokale Lauf trägt den Bestand also.
# 🔴🔴 15.10.2026: die fünf wemove-Zweige sind hier RAUS. Sie standen seit dem
# 5.9.2026 drin, und die Pflege hat über diese Zeit nachweislich nichts
# beigetragen. Fünf Messungen, keine Annahme:
#   1. NULL veröffentlichte Sätze kamen vom PC. Jeder Satz, den der lokale
#      Store führt und die Auslieferung nicht, hat `status=offline`,
#      `title=None`, `signatures=None` — leere Hüllen, die publish zu Recht
#      filtert (fr 8, it 5, en 1, nl 1, pl 0). Umgekehrt führt die
#      Auslieferung 4+1+2+1 Sätze, die der PC NICHT hat.
#   2. Die Unterschriftenzahlen auch nicht: bei wemove_en ist die CI auf
#      57 Sätzen frischer, der PC auf 19 — und dort jeweils um EINE
#      Unterschrift (53000/52999). Die 38–46 Detailabrufe, die der erste
#      Zweig je Lauf verbraucht, kaufen nichts Messbares.
#   3. wemove_nl/_pl bekamen in JEDEM Lauf 0 Abrufe (Host mit 202
#      ausgelassen) und konnten sich ihr `unbrauchbare`-Register nie
#      verdienen; das am 13.10. aus der CI übertragene verfällt ab 18.10.
#      (UNBRAUCHBAR_ERNEUT_NACH_TAGEN = 30).
#   4. Natürliches Experiment: `wemove` (de) und `wemove_es` waren NIE lokal
#      gepflegt und sind gesund (offen 0, Satzzahlen auf Höhe der anderen).
#      Wäre CI-only unzureichend, müssten genau sie verrotten.
#   5. Kosten: 38–46 Detailabrufe plus fünf robots.txt-Abrufe je Lauf aus
#      demselben ~35–40er-WAF-Fenster, das die CI braucht — der PC war ein
#      Konkurrent um das Budget, kein Zulieferer.
#
# ⚠️⚠️ WAS DAGEGEN SPRICHT, und warum es die Entscheidung trotzdem nicht
# kippt: die CI ist STOSSWEISE erfolgreich. Die Registereinträge klumpen in
# KW41 (nl 52 von 55, pl 44 von 47), davor fast nichts, und am 12.10. hat sie
# vier wemove-Zweige ausgelassen. Es ist also NICHT belegt, dass die CI nach
# dem Wegfall des Konkurrenten häufiger durchkommt — belegt ist nur, dass der
# PC den Ausfall nicht abdeckt. Er pflegte leere Hüllen.
# ⏰ ⬜ NACHKONTROLLE, an der diese Entscheidung kippt: je wemove-Zweig
# `bilanz.offen` und das jüngste `start_date` beobachten. Steigt `offen`
# dauerhaft über ~10 oder altert das jüngste Startdatum über 30 Tage, war der
# Ausbau falsch und die Zweige gehören zurück.
# ⚠️ Nebenwirkung, bewusst in Kauf genommen: diese Menge steuert auch den
# 🔄-Vermerk der Kachel und die rote Warnung LOKALE_PFLEGE_MAX_TAGE. Die
# wemove-Kacheln verlieren beides — richtig, aber sichtbar.
LOKALE_PFLEGE = {"europarl", "openpetition"}

# Wächter für den PC-Upload: der Timer auf dem Rechner des Nutzers läuft
# täglich (Persistent=true holt Verpasstes nach). Liegt der letzte
# ABGESCHLOSSENE Lauf (lauf_verlauf — generated_at frischt auch ohne frische
# Daten auf) weiter zurück, klemmt die Kette PC → Push → Auto-Übernahme,
# und die Kachel muss es sagen, statt still zu altern.
LOKALE_PFLEGE_MAX_TAGE = 4

# Aus der Cloud gar nicht erst versuchen (28.12.2026): am 27.12. kosteten 15
# Abrufe 8 Minuten, durch kam keiner (AWS-WAF). Neues bringt allein der
# Pflege-Rechner. Bleibt der länger als LOKALE_PFLEGE_MAX_TAGE aus, versucht es
# die Cloud wieder, siehe monitor.ohne_nur_lokale().
NUR_LOKAL = frozenset({"europarl"})

# Auf Zeit lokal gepflegte Bestände, deren Repo-Stand den Cache-Stand ersetzen
# darf (ci_stores_uebernehmen.py). Nach dem Ende der Aktion wieder leeren.
# changeorg stand vom 4.10. bis 28.12.2026 hier und ist raus: der lokale
# Bestand (13.227 Sätze, seit 5.10. unverändert) ist kleiner als der in der
# Cloud (14.821) und konnte ihn deshalb nie ersetzen.
BEFRISTET_LOKAL: frozenset[str] = frozenset()

# ==== Reihenfolge und Dauer des Sammellaufs =================================

# Change.org (English) läuft immer zuletzt und erbt die Restzeit: gemessen an
# Lauf 287 endete der Sammellauf nach 125 von 300 min, während 23.916 der 27.714
# englischen Sätze überfällig waren.
SCHLUSSLICHT = "changeorg_en"
# Minuten je Zweig aus Lauf 287, soweit über einer Minute; sonst DAUER_SONST.
# Nur zum Verteilen – Fristen rechnet allein core.budget_*.
DAUER_MIN = {"changeorg": 73.0, "weact": 17.0, "openpetition": 4.0,
             "eko": 2.3, "innnit": 1.1, "europarl": 1.1, "foodwatch_fr": 1.4}
DAUER_SONST = 0.3

# ==== Bedeutung einzelner Felder ============================================

# Plattformen, deren Scraper beendete Sätze (`closed`) absichtlich nie wieder
# abruft: deren Zahl steht fest, ihr Alter ist kein Befund. Am 26.12.2026 waren
# das beim Bundestag 8.110 von 8.159 Sätzen, der Melder stand dauerhaft auf 99 %.
# ⚠️ foodwatch setzt `closed` ebenfalls, prüft diese Sätze aber weiter nach und
# gehört deshalb NICHT hierher. Wer etwas einträgt, belegt es am Scraper.
BEENDETE_UNGEPRUEFT = frozenset({"bundestag"})

# Plattformen, deren start_date ein VERFAHRENSdatum ist statt „seit wann läuft
# die Petition". Für sie schweigen BEIDE Stufen von Prüfung (e); an ihre Stelle
# tritt ein Hinweis (Stufe „hinweis"), damit die Ausnahme im Betrieb sichtbar
# bleibt und nicht nur im Code steht.
#
# ⚠️⚠️ Warum überhaupt eine Ausnahme: Bei europarl ist start_date seit dem
# 5.9.2026 das ZULÄSSIGKEITSdatum aus der Mitteilung an die Mitglieder. Dieses
# Dokument entsteht erst mit der Kommissionsantwort, also Monate nach der
# Zulässigkeit — am 5.9.2026 an den zwölf jüngsten Petitionen gemessen: das
# frischeste Zulässigkeitsdatum war 82 Tage alt. Stufe 1 (30 Tage) hätte damit
# bei praktisch jedem Lauf gemeldet, Stufe 2 (90 Tage) stand acht Tage davor.
# Das ist kein Befund, sondern die Bauart der Quelle: der Melder fragt
# „veraltet der Bestand?", das Feld antwortet „wann wurde sie zulässig?".
#
# ⚠️ Preis dieser Ausnahme, bewusst in Kauf genommen: bräche die
# Datumsermittlung, fiele es diesem Melder nicht mehr auf. Die übrigen
# Prüfungen (Deckung, Titel, Torsi, Quelltext im Text) bleiben scharf.
STARTDATUM_VERFAHRENSDATUM = {"europarl"}

# Plattformen, deren start_date nur MONATSGENAU ist — zweite Ausnahmeart,
# und eine andere als oben: europarl liefert ein fachlich anderes Datum
# (Zulässigkeit statt Start), WeMove liefert das richtige Datum zu grob.
#
# ⚠️⚠️ Warum: `wemove_scraper.PAGE_DATE_RE` liest nur `YYYY-MM` **aus dem
# Slug**, `parse_detail` setzt `-01` dazu. Am 6.10.2026 an den ausgelieferten
# Paketen gegengeprüft: **848 von 848** Startdaten der Zweige wemove,
# wemove_en und wemove_pl liegen auf dem **1.** des Monats (Kontrolle:
# openPetition 68,8 % — das Kriterium unterscheidet also). Ein so gebildetes
# Datum ist im Mittel 15 Tage zu alt und kann die 30-Tage-Stufe strukturell
# nie unterschreiten: die Warnung „Startdatum rückt nicht nach" war bei
# wemove_pl eine Aussage über die Granularität, nicht über den Bestand.
#
# ⚠️ PRÄFIX, nicht Aufzählung: die Sprachzweige entstehen in einer Factory
# (`_platform_fuer`), und eine Liste einzelner Schlüssel würde beim nächsten
# neuen Zweig still veralten — genau die Falle, die den Melder hier erst
# nötig gemacht hat.
# ⚠️ Preis, bewusst in Kauf genommen: bräche die Datumsermittlung bei WeMove
# ganz, fiele es diesem Melder nicht mehr auf. Die Deckungsprüfung (wie viele
# Sätze überhaupt ein Datum tragen) bleibt scharf und würde das zeigen.
STARTDATUM_MONATSGENAU_PRAEFIX = ("wemove",)


# DRITTE Ausnahmeart (19.10./20.10.2026): Plattformen, deren Quelle KURATIERT
# veröffentlicht — das Alter des Bestands ist dort keine Aussage über den
# Scraper und auch keine über die Quelle, sondern über deren Redaktion.
#
# ⚠️⚠️ An der Quelle gemessen, nicht angenommen. avaaz (deutsch) hat am
# 20.10.2026 über ALLE VIER Entdeckungsquellen (Startseite, Übersicht,
# Beliebt-Feed, Neu-Feed) genau 8 Petitionen angeboten, und **alle acht
# standen schon im Bestand** (`bilanz`: gefunden 11 = im_bestand 11, offen 0;
# die 11 sind 8 Petitionen + 3 Kampagnen). Die jüngste davon ist vom
# 2026-05-05, also 168 Tage alt. Der Scraper liest also korrekt.
# 🔴 Entscheidend: der „Neu-Feed" (`recent_petitions.json`) ist NICHT
# chronologisch — er lieferte Petitionen von 2020, 2021, 2023 und 2024. Es
# gibt bei Avaaz also gar keinen Frischekanal, und die Alterungswarnung ist
# von der Quelle her NIE erfüllbar.
#
# ⚠️ Warum nicht der bundestag-Weg (`quell_startdatum`, s. u.): die Feeds
# tragen **kein Datumsfeld** — nur `id`, `number_of_signatures`,
# `petition_image`, `petition_name`, `petition_url`. Über Zweige gegengeprüft
# (de, it je 6 Einträge; id, ja leer): in KEINER Sprache ein Datum. Ein
# Quelldatum wäre nur mit einem Zusatzabruf je Petition zu haben, und das
# Abrufbudget ist bei Avaaz schon der Engpass. Die Lücke ist also strukturell,
# nicht Nachlässigkeit.
#
# ⚠️ PRÄFIX, nicht Aufzählung — wie bei WeMove: die 19 Avaaz-Zweige entstehen
# in einer Factory, eine Schlüsselliste würde beim nächsten still veralten.
# Das Präfix ist hier zusätzlich durch das FEED-SCHEMA gedeckt, das für alle
# Sprachen gleich ist; die Chronologie selbst ist an `de` gemessen.
# ⚠️ Preis, bewusst in Kauf genommen: bräche die Datumsermittlung bei Avaaz
# ganz, fiele es DIESEM Melder nicht mehr auf. Scharf bleiben die
# Deckungsprüfung (wie viele Sätze überhaupt ein Datum tragen), die
# Entdeckungs-Warnung je Zweig und `bilanz.offen`.
STARTDATUM_KURATIERT_PRAEFIX = ("avaaz",)

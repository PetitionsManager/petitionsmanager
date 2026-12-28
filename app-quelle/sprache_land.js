  /* ---- Sprachen EINER PLATTFORM (8.8.2026) --------------------------------
     ⚠️ Zwei Fragen, die man auseinanderhalten muss:

       „In welcher Sprache ist diese Plattform?"   → p.language, EINE Sprache.
           Danach wird die Kachelliste GRUPPIERT und die Flagge gewählt. Eine
           zweisprachige Plattform darf hier nicht in zwei Gruppen stehen,
           sonst erschiene dieselbe Kachel zweimal.

       „Welche Sprachen BIETET diese Plattform?"   → platLanguages(), MEHRERE.
           Trägt die zweite Flagge an der Kachel („gibt es auch auf Englisch").

     ⚠️ 11.8.2026 GEÄNDERT: der Einrichtungs-Assistent filtert NICHT mehr
     danach, sondern nach p.language (siehe platMainLanguage weiter unten).
     Hier stand vorher das Gegenteil, und es war für den 8.8.-Stand richtig:
     damals war europarl deutsch mit englischer Übersetzung, und ohne
     platLanguages() hätte man nach Englisch gar nicht filtern können.
     Seit europarl wieder englisch ist und die Sprache eine eigene
     Auswahldimension wird (künftig je Sprache ein eigener Plattform-Eintrag),
     ist die Hauptsprache das richtige Kriterium — sonst stünden unter
     „Englisch" sechs Plattformen, deren Petitionen deutsch sind.

     `languages` liefert publish.py aus den Daten (Hauptsprache zuerst); fehlt
     es (älteres Manifest), bleibt es bei der einen Sprache. */
  function platLanguages(p) {
    if (p && Array.isArray(p.languages) && p.languages.length)
      return p.languages;
    return [(p && p.language) || "de"];
  }
  // Die EINE Sprache einer Plattform — das Kriterium, nach dem der
  // Einrichtungs-Assistent und die Einstellungen gliedern.
  function platMainLanguage(p) { return (p && p.language) || "de"; }

  /* ---- LAND EINER PLATTFORM (4.9.2026) ------------------------------------
     Zwillingsachse zur Sprache, mit EINEM Unterschied, der die ganze Form
     bestimmt: jede Plattform hat eine Sprache, aber nur sechs von 17 Einträgen
     kennen überhaupt die Größe „Land". Ein bloßes Länderkürzel je Eintrag
     würde deshalb nicht reichen — „kein Land" wäre nicht von „Land noch nicht
     geholt" zu unterscheiden, und der Filter müsste raten.

     Das Manifest liefert deshalb drei Angaben (publish.py):
       country_scope  "keine" | "fest" | "mehrere"  — WARUM ein Land fehlt
       country        nur bei "fest" gesetzt
       countries      aus den DATEN abgeleitet, wie languages

     Anlass war ein gemessener Fehler: Change.org verwarf am 30.8.2026 elf von
     60 deutschSPRACHIGEN Petitionen, weil sie aus AT/CL/IT/UA/IN kamen. Sprache
     und Land sind zwei Fragen, und die App hat bis heute nur die erste gestellt. */
  /* ZWEI Pseudo-Codes, nicht einer — und das ist keine Spitzfindigkeit:
       LAND_INTL      die Quelle nennt kein Land (Avaaz, WeMove, Ekō, 350.org)
       LAND_UNERHOBEN die Quelle kennt Länder, WIR haben sie nicht erhoben
     Beides in einen Topf zu werfen hieße, eine Wissenslücke als Eigenschaft
     der Plattform auszugeben. Genau diese Verwechslung hat den Länderschritt
     am 4.9.2026 zweimal unverständlich gemacht — einmal im Chip-Namen, einmal
     an der Kachel. */
  var LAND_INTL = "intl";        // Pseudo-Code für „ohne Landbezug"
  var LAND_UNERHOBEN = "offen";  // Pseudo-Code für „Land noch nicht erhoben"
  /* Reihenfolge im Selektor. Deutschland zuerst (Hauptzielgruppe), dann die
     deutschsprachigen Nachbarn, dann die bei europarl gemessenen Größen. Alles
     Übrige sortiert sich alphabetisch dahinter, „International" ganz ans Ende:
     es ist kein Land und soll nicht zwischen den Ländern stehen. */
  var LAND_ORDER = ["DE", "AT", "CH", "ES", "FR", "IT", "NL", "PL", "GB", "US"];
  function landRank(code) {
    /* „Weltweit" steht GANZ OBEN (Nutzerwunsch 4.9.2026) — es ist die größte
       Gruppe (acht Einträge) und die einzige, die unabhängig von jeder
       Länderwahl gilt. Vorher stand es hinter allen Ländern, also je nach
       Datenlage irgendwo unter zehn Zeilen.
       Die Wissenslücke bleibt dagegen unten: sie ist ein Restposten. */
    if (code === LAND_INTL) return -1;
    if (code === LAND_UNERHOBEN) return 999;
    var i = LAND_ORDER.indexOf(code); return i < 0 ? 99 : i;
  }
  /* Die Flagge wird BERECHNET, nicht in einer Tabelle geführt: ein ISO-Kürzel
     ist genau das Paar regionaler Indikatoren (U+1F1E6 + Buchstabenabstand).
     Eine Tabelle hätte für jedes neue Land gepflegt werden müssen und wäre
     genau dann veraltet gewesen, wenn der Länderfilter gelockert wird. Ein
     unbelegtes Kürzel zeigt der Browser als zwei Buchstabenkästchen — sichtbar
     unfertig, aber nicht kaputt. */
  function landFlagge(code) {
    /* ⚠️ ZZ ist die Ausnahme von der Regel darüber: das Kürzel ist uns
       BEKANNT (die Sammelrubrik „Other country" des PETI-Registers, siehe
       core._LAND_NAMEN), es wird nur nie eine Flagge bekommen. Die zwei
       Buchstabenkästchen wären hier also nicht „sichtbar unfertig", sondern
       dauerhaft falsch — deshalb die neutrale Fahne wie bei „noch nicht
       zugeordnet". Nachgetragen 22.11.2026. */
    if (code === "ZZ") return "🏳️";
    if (!/^[A-Z]{2}$/.test(code || "")) return "🏳️";
    return String.fromCodePoint(0x1F1E6 + code.charCodeAt(0) - 65,
                                0x1F1E6 + code.charCodeAt(1) - 65);
  }
  /* ⚠️ Wie bei langInfo(): der ANZEIGENAME kommt bei jedem Aufruf frisch aus
     texts.js (land.<code>), nie aus einer var auf Modulebene — die würde beim
     Laden genau einmal ausgewertet, und ein Sprachwechsel käme dort nie an.
     Fehlt ein Name, steht das Kürzel da. Das ist Absicht: lieber „PL" als eine
     leere Fläche oder ein erfundener Name. */
  /* ⚠️ Der Pseudo-Eintrag hieß bis zum 4.9.2026 „International" und wurde
     prompt falsch verstanden: der Nutzer erwartete darunter fremdsprachige
     Plattformen und bekam deutsche. Er bedeutet aber „die QUELLE nennt kein
     Land" — Avaaz auf Deutsch ist eine internationale Plattform mit deutschen
     Petitionen und steht zu Recht darin. Der Name sagt das jetzt. */
  // Länder ohne eigenen Eintrag in texts.js nennt der Browser selbst.
  function landName(code) {
    try {
      return new Intl.DisplayNames([SPRACHE], { type: "region" }).of(code) || code;
    } catch (e) { return code || "—"; }
  }
  function landInfo(code) {
    if (code === LAND_INTL)
      return { name: T("land.intl", "Weltweit"), flag: "🌍" };
    if (code === LAND_UNERHOBEN)
      return { name: T("land.offen", "Noch nicht zugeordnet"), flag: "🏳️" };
    return { name: T("land." + code, landName(code)), flag: landFlagge(code) };
  }

  // Kennt die QUELLE dieser Plattform die Größe Land überhaupt nicht?
  // Acht Einträge: Avaaz, WeMove, Ekō, 350.org (je de/en).
  function platLandneutral(p) {
    return !p || p.country_scope === "keine" || !p.country_scope;
  }

  /* Trägt das Manifest die Landachse überhaupt? Das ist NICHT dasselbe wie
     „alle Einträge sind landneutral", und die Unterscheidung ist der ganze
     Punkt: fehlt das Feld `country_scope` durchgehend, stammt das Manifest von
     VOR der Landachse — dann ist der Länderschritt nicht etwa leer, sondern
     unwissend, und er muss das sagen statt einen einzelnen wirkungslosen Chip
     zu zeigen.

     ⚠️ Genau dieser Fall stand am 4.9.2026 in der Vorschau: das ausgelieferte
     Manifest hatte bei 17 von 17 Einträgen kein Landfeld, weil „Scrape &
     Publish" mit dem neuen publish.py noch nicht gelaufen war. Der Schritt sah
     dadurch aus wie ein Fehler im Filter. */
  function manifestKenntLaender() {
    var ps = (state.manifest && state.manifest.platforms) || [];
    return ps.some(function (p) { return !!p.country_scope; });
  }
  /* Die Länder, die dieser Eintrag WIRKLICH führt. Leer heißt je nach scope
     zweierlei — siehe platPasstZuLand(), dort wird der Unterschied ausgewertet. */
  function platCountries(p) {
    if (p && Array.isArray(p.countries) && p.countries.length)
      return p.countries;
    return (p && p.country) ? [p.country] : [];
  }
  /* Wie viele Petitionen stehen insgesamt hinter einem Land? Summiert über
     alle Einträge; publish.py liefert `country_counts` je Plattform.

     ⚠️ Gebraucht wird das NUR für die Vorauswahl, nicht für den Filter. Ein
     Land mit einer einzigen Petition bleibt anwählbar — es wird bloß nicht von
     selbst angehakt. Anlass (4.9.2026): die Ländervorwahl nahm die Region des
     Geräts, sobald sie in der Liste stand, und wählte auf einem en-US-Gerät
     „Vereinigte Staaten" mit EINER Petition vor statt Deutschland. */
  function landBestand(code) {
    return livePlatforms().reduce(function (summe, p) {
      var z = p && p.country_counts;
      return summe + ((z && z[code]) || 0);
    }, 0);
  }
  /* Ab wann trägt ein Land genug Bestand, um vorausgewählt zu werden?
     ⚠️ Nicht geraten, sondern an der Lücke abgelesen. Bei openPetition am
     4.9.2026 gemessen: DE 1.636 · AT 181 · CH 76 — dann fällt es auf IT 3,
     BE 2 und fünf Länder mit je EINER Petition. Zwischen 76 und 3 liegt ein
     Faktor 25; die Schwelle sitzt also mitten in einer breiten Lücke und nicht
     an einer Kante, wo ein einzelner neuer Satz sie kippen könnte. */
  var LAND_MINDEST = 50;

  /* Das Landzeichen an der Plattformkachel — DREI Fälle, drei Glyphen. Ohne
     das war in Schritt 4 nicht zu sehen, warum ein Eintrag drin oder draußen
     ist; die Kachel nannte nur Logo, Name und Zahl.

     ⚠️ Der dritte Fall braucht ein EIGENES Zeichen. „mehrländrig, Land noch
     nicht erhoben" (openPetition, foodwatch) mit derselben Weltkugel zu malen
     wie „die Quelle nennt kein Land" (Avaaz) würde eine Wissenslücke als
     Eigenschaft der Plattform ausgeben — und genau diese Verwechslung hat den
     Länderschritt am 4.9.2026 unverständlich gemacht. */
  function platLandZeichen(p) {
    /* ⚠️ ZUERST fragen, ob das Manifest die Achse überhaupt führt. Ohne diese
       Zeile behauptet die Kachel bei einem alten Manifest „Diese Plattform
       nennt kein Land" — auch beim Bundestag, der fest auf DE steht. Das wäre
       nicht bloß nutzlos, sondern nachweislich falsch: platLandneutral() kann
       „kein Land" und „Feld fehlt" nicht unterscheiden, das ist gerade seine
       Aufgabe als Rückfall. Kein Zeichen ist besser als ein unwahres. */
    if (!manifestKenntLaender()) return null;
    if (platLandneutral(p))
      return { text: "🌍", titel: T("land.intlTitle",
        "Diese Plattform nennt kein Land") };
    var da = platCountries(p);
    if (da.length)
      return { text: da.map(landFlagge).join(""),
               titel: da.map(function (c) { return landInfo(c).name; }).join(", ") };
    return { text: "🏳️", titel: T("land.unknownTitle",
      "Diese Plattform kennt Länder – wir haben sie noch nicht erhoben") };
  }

  /* Passt dieser Plattform-EINTRAG zur Länderauswahl?

     ⚠️ Die dritte Zeile ist die wichtige: ein Eintrag mit scope "mehrere" und
     LEERER Länderliste darf NICHT ausgeblendet werden. Das trifft heute
     openPetition (1.903 Sätze) und foodwatch — bei beiden kennt die Quelle
     Länder, unsere Daten aber nicht, weil alle Sätze unter /petition/ bzw.
     /de/ stehen. Ein Ausblenden hieße: eine Plattform verschwindet, weil UNS
     etwas fehlt, nicht weil sie nicht passt. */
  function platPasstZuLand(p, wahl) {
    if (!wahl || !wahl.size) return true;         // ohne Auswahl keine Einschränkung
    if (platLandneutral(p)) return wahl.has(LAND_INTL);
    var da = platCountries(p);
    /* ⚠️ 4.9.2026 GEÄNDERT. Hier stand `return true` — ein Eintrag mit
       unerhobenem Land passierte JEDE Auswahl. Der Gedanke war richtig (eine
       Plattform darf nicht verschwinden, weil UNS Daten fehlen), die Umsetzung
       aber still: drei Einträge waren dauerhaft an, ohne im Schritt
       aufzutauchen, und die Chip-Zahlen ergaben 14 statt 17. Genau das ist dem
       Nutzer aufgefallen.

       Jetzt hängen sie an einem eigenen Chip, der VORAUSGEWÄHLT ist. Die
       Vorgabe verhält sich damit wie vorher, aber sie ist sichtbar und
       abwählbar — aus einem verschwiegenen Automatismus wird eine Entscheidung. */
    if (!da.length) return wahl.has(LAND_UNERHOBEN);
    return da.some(function (c) { return wahl.has(c); });
  }

  /* Passt diese einzelne PETITION zur Länderauswahl? Zweite Ebene, für die
     mehrländrigen Einträge: europarl trägt 27 Mitgliedstaaten in EINEM Eintrag
     (gemessen DE 91, AT 19, ES 467), Change.org entsprechend.

     ⚠️ Ein Satz OHNE Landangabe passt immer. Bei „fest" und „keine" trägt keine
     Petition ein Land, und bei „mehrere" ist eine Lücke eine Scrape-Lücke, kein
     Ausschluss — Change.orgs COUNTRY_RE greift nicht auf jeder Seite. Sätze
     wegen einer Lücke in unseren Daten zu verstecken wäre derselbe Fehler wie
     oben, nur eine Ebene tiefer. */
  function petitionPasstZuLand(r, p, wahl) {
    if (!wahl || !wahl.size) return true;
    if (platLandneutral(p)) return wahl.has(LAND_INTL);
    if (!r || !r.country) return true;
    return wahl.has(r.country);
  }

  /* Die gespeicherte Länderwahl (prefs.laender, null = alle Länder) auf eine
     Petition anwenden. Die Plattformwahl geht vor: ist eine Plattform an, die zu
     keinem der Länder passt, wurde sie von Hand dazugenommen und zeigt alles.
     „EU" betrifft jedes Mitgliedsland. */
  function landwahl() {
    var l = state.prefs && state.prefs.laender;
    return l && l.length ? new Set(l) : null;
  }
  // Liefert die Prüfung je Plattform, damit lange Listen die Vorfrage nur einmal
  // stellen (Change.org: 28.000 Zeilen).
  function landFilter(key) {
    var wahl = landwahl();
    var p = wahl && ((state.manifest && state.manifest.platforms) || [])
      .filter(function (x) { return x.key === key; })[0];
    if (!p || platLandneutral(p) || !platPasstZuLand(p, wahl))
      return function () { return false; };
    return function (r) {
      return r.country !== "EU" && !petitionPasstZuLand(r, p, wahl);
    };
  }

  /* ---- Sprachgruppe mit Flaggenkreis (11.8.2026) --------------------------
     Gemeinsames Bauteil für Schritt 2 des Einrichtungs-Assistenten UND die
     Plattformliste in den Einstellungen. Der Nutzer soll die Aufteilung dort
     wiedererkennen — deshalb EINE Funktion und nicht zwei ähnliche Blöcke,
     die beim nächsten Eingriff auseinanderlaufen.

     Bewusst flacher als .accordion aus der Hauptliste: beide Einsatzorte
     stecken schon in einem Rahmen (Overlay bzw. das Akkordion „Plattformen"),
     ein zweiter Kasten ergäbe eine Schachtel in der Schachtel.

     Die Flagge trägt die Gliederung, deshalb steht sie NUR in der Kopfzeile —
     dieselbe Regel wie bei den Sprachgruppen der Hauptliste (siehe .flag in
     style.css: „die Gruppenüberschrift zeigt sie einmal").

     `offen` ist nur der Startzustand; geklappt wird danach ohne Neuzeichnen,
     damit weder Auswahl noch Scrollstand springen. */
  function langSection(code, anzahl, offen) {
    var info = langInfo(code);
    var sec = el('<section class="langsec' + (offen ? " open" : "") + '"></section>');
    var kopf = el('<button class="langsec__h" type="button" aria-expanded="' +
      (offen ? "true" : "false") + '">' +
      '<span class="langsec__t"><span class="flag">' + info.flag + "</span>" +
      esc(fill(T("lang.groupLabel", "{lang}sprachige Plattformen"),
               { lang: info.name })) +
      '<span class="langsec__n">' + anzahl + "</span></span>" +
      '<i class="fa-solid fa-chevron-down langsec__c"></i></button>');
    kopf.addEventListener("click", function () {
      var jetzt = !sec.classList.contains("open");
      sec.classList.toggle("open", jetzt);
      kopf.setAttribute("aria-expanded", jetzt ? "true" : "false");
    });
    var body = el('<div class="langsec__b"></div>');
    sec.appendChild(kopf); sec.appendChild(body);
    return { sec: sec, body: body };
  }

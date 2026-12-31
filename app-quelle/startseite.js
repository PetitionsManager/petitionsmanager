  // ---- Rendering: Liste ------------------------------------------------------
  /* Infobox „Neue Plattform" (Nutzerwunsch 28.12.2026). Wer schon eine Auswahl
     gespeichert hat, bekommt eine neue Plattform ausgeschaltet; ohne Hinweis
     erführe das niemand. Die Box geht NUR über „Schließen" weg, auch nicht
     durch das Einschalten. Beim ersten Mal gilt alles Vorhandene als bekannt. */
  function neuePlattformen() {
    var live = livePlatforms(), bekannt = null;
    try { bekannt = JSON.parse(LS.getItem("bekanntePlattformen")); } catch (e) {}
    if (!Array.isArray(bekannt)) {
      if (live.length) plattformenMerken([], live);
      return [];
    }
    return live.filter(function (p) { return bekannt.indexOf(p.key) < 0; });
  }
  // Einmal bekannt bleibt bekannt, auch wenn eine Plattform zeitweise fehlt.
  function plattformenMerken(bekannt, dazu) {
    merken("bekanntePlattformen", JSON.stringify(bekannt.concat(
      dazu.map(function (p) { return p.key; }))));
  }
  var NEUPLAT_MAX = 4;
  function neuPlattformBox() {
    var neu = neuePlattformen();
    if (!neu.length) return null;
    // Sprachen, aus denen schon etwas eingeschaltet ist, stehen vorn.
    var genutzt = {};
    livePlatforms().forEach(function (p) {
      if (neu.indexOf(p) < 0 && isEnabled(p.key)) genutzt[platMainLanguage(p)] = 1; });
    neu.sort(function (a, b) {
      return (genutzt[platMainLanguage(b)] || 0) - (genutzt[platMainLanguage(a)] || 0); });
    var rest = neu.length - NEUPLAT_MAX;
    var box = el('<section class="favtip neuplat" aria-labelledby="neuplat-t">' +
      '<i class="fa-solid fa-bullhorn" aria-hidden="true"></i><div>' +
      '<h2 class="hint-title" id="neuplat-t" tabindex="-1">' + esc(neu.length === 1
        ? T("neuplat.titelEine", "Neue Plattform in der App")
        : fill(T("neuplat.titelMehr", "{n} neue Plattformen in der App"),
               { n: neu.length })) + "</h2>" +
      "<p>" + esc(T("neuplat.text",
        "Ein- und Ausschalten geht jederzeit in den Einstellungen.")) + "</p>" +
      '<ul class="neuplat__l"></ul>' +
      (rest > 0 ? "<p>" + esc(fill(T("neuplat.rest",
        "Dazu {n} weitere, zu finden in den Einstellungen."), { n: rest })) + "</p>" : "") +
      '<button class="hint-dismiss" type="button">' +
      '<i class="fa-solid fa-xmark" aria-hidden="true"></i> ' +
      esc(T("neuplat.schliessen", "Schließen")) + "</button></div></section>");
    neu.slice(0, NEUPLAT_MAX).forEach(function (p) {
      var name = platformName(p.key) || p.name, an = isEnabled(p.key);
      var li = el('<li><span class="neuplat__n">' + esc(name) +
        ' <span class="neuplat__s">' + esc(langInfo(platMainLanguage(p)).name) +
        "</span></span>" + (an
          ? '<span class="neuplat__an"><i class="fa-solid fa-check" aria-hidden="true">' +
            "</i> " + esc(T("neuplat.an", "Eingeschaltet")) + "</span>"
          : '<button class="neuplat__b" type="button" aria-label="' +
            esc(fill(T("neuplat.einschaltenName", "{name} einschalten"),
                     { name: name })) + '">' +
            esc(T("neuplat.einschalten", "Einschalten")) + "</button>") + "</li>");
      var knopf = li.querySelector(".neuplat__b");
      if (knopf) knopf.addEventListener("click", function () {
        ensureSet().add(p.key); saveEnabled(); render();
        // render() baut die Box neu; ohne das spränge der Fokus an den Seitenanfang.
        var titel = document.getElementById("neuplat-t");
        if (titel) titel.focus();
      });
      box.querySelector(".neuplat__l").appendChild(li);
    });
    box.querySelector(".hint-dismiss").addEventListener("click", function () {
      var bekannt = [];
      try { bekannt = JSON.parse(LS.getItem("bekanntePlattformen")) || []; } catch (e) {}
      plattformenMerken(bekannt, neu);
      box.remove();
    });
    return box;
  }

  function renderListe() {
    titleEl.textContent = state.platform ? platformName(state.platform)
                                         : T("nav.petitions", "Petitionen");
    if (state.platform) return renderPlatformDetail(state.platform);

    var live = livePlatforms().filter(function (p) { return isEnabled(p.key); })
      .sort(function (a, b) { return a.name.localeCompare(b.name, "de"); });
    var neuBox = neuPlattformBox();
    if (!live.length) {
      content.innerHTML = "";
      if (neuBox) content.appendChild(neuBox);
      content.appendChild(el('<div class="empty">' +
        T("msg.noPlatforms", "Keine Plattform aktiviert.<br>" +
          "Wähle in den <b>Einstellungen</b> aus, welche du sehen möchtest.") +
        "</div>"));
      return;
    }
    content.innerHTML = "";

    /* Der Begrüßungsblock ist am 3.8.26 auf Nutzerwunsch ganz entfallen —
       Kicker, Überschrift und Fließtext. Die Seite beginnt jetzt unmittelbar
       mit der Suche: wer die App öffnet, will suchen, nicht begrüßt werden.
       Der Kicker wird dafür hier geleert; .pagekick:empty blendet sich in
       style.css selbst aus, sonst bliebe eine leere Zeile stehen. */
    titleEl.textContent = "";

    if (neuBox) content.appendChild(neuBox);
    content.appendChild(rundeStartknopf());

    // Volltextsuche über alle aktivierten Plattformen (Feld + Button).
    var searchRow = el('<form class="mainsearch" role="search">' +
      '<input class="mainsearch__in" type="search" ' +
      'placeholder="' + esc(T("liste.searchPlaceholder",
        "Alle Petitionen durchsuchen …")) + '" value="' +
      esc(state.mainQuery) + '">' +
      /* Nur die Lupe, kein Wort (Nutzerwunsch 3.8.26) — das aria-label trägt
         die Bedeutung für Screenreader, das Symbol ist deshalb aria-hidden. */
      '<button class="mainsearch__btn" type="submit" aria-label="' +
      esc(T("msg.search", "Suchen")) + '">' +
      '<i class="fa-solid fa-magnifying-glass" aria-hidden="true"></i>' +
      "</button></form>");
    var searchIn = searchRow.querySelector(".mainsearch__in");
    /* Vorschläge über alle aktivierten Plattformen. Beim Start liegt dafür
       nichts bereit: state.dataCache füllt sich erst, wenn eine Plattform
       geöffnet wird — auf der Hauptseite ist er also leer. Das erste Antippen
       des Feldes stößt deshalb das Laden an und zeichnet nach jeder
       eintreffenden Liste nach. Dieselben Dateien holt die Volltextsuche beim
       Absenden ohnehin; danach liegen sie im Cache des Service Workers. */
    var acMain = attachAutocomplete(searchIn, function (q) {
      return sucheVorschlaege(q, live.filter(function (p) {
        return isEnabled(p.key);
      }).map(function (p) { return p.key; }));
    });
    var acGeladen = false;
    searchIn.addEventListener("focus", function () {
      if (acGeladen) return;
      acGeladen = true;
      live.forEach(function (p) {
        if (!isEnabled(p.key)) return;
        loadPlatformData(p.key).then(acMain.refresh, function () {});
      });
    });
    searchRow.addEventListener("submit", function (e) {
      e.preventDefault();
      acMain.close();
      var q = searchIn.value.trim();
      if (!q) return;
      state.mainQuery = q;
      state.cross = { type: "text", value: q, fromPlatform: null };
      render();
    });
    content.appendChild(searchRow);
    if (T("liste.searchHint", "")) {
      content.appendChild(el('<p class="mainsearch__hint">' +
        esc(T("liste.searchHint", "")) + "</p>"));
    }

    /* NUR MAGAZIN: Aufmacher-Slider „Im Trend" über den Gruppen (siehe mzHero).
       Die Auswahl kommt fertig gerechnet aus trend.json (publish.py). Bis zum
       27.12.2026 lud die Startseite dafür die Listen ALLER aktivierten
       Plattformen, 20 bis 45 MB bei jedem Start, auch hinter dem Assistenten.
       Der Kasten reserviert sofort seine Höhe, damit nichts springt.

       ⚠️ ANZAHL-LOGIK vom Nutzer vorgegeben (8.8.2026): bei HÖCHSTENS fünf
       aktivierten Plattformen je ZWEI Petitionen, bei mehr als fünf je EINE.
       Kein fester Deckel darüber, der würde die Verteilung wieder
       zerschneiden. */
    if (state.prefs.layout === "magazin" && state.online) {
      var mzBox = el('<div class="mz-herobox mz-herobox--ph"></div>');
      content.appendChild(mzBox);
      loadPlatformData("trend").then(function (daten) {
        var rows = trendAuswahl(daten, live, (live.length <= 5) ? 2 : 1);
        if (!rows.length) { mzBox.remove(); return; }
        var hero = mzHero(rows.map(function (e) {
          return {
            image_url: e.r.image_url, title: txt(e.r, "title"),
            chip: platformName(e.plat),
            meta: (typeof e.r.signatures === "number"
              ? fill(T("platform.signatures", "{n} Unterschriften"),
                     { n: nf.format(e.r.signatures) }) + " · " : "") +
              fill(T("platform.perDay", "~{n}/Tag"),
                   { n: nf.format(e.r.trend) }),
            /* Öffnet die ANGEKLICKTE PETITION, nicht bloß ihre
               Plattform (Nutzerbefund 7.8.26: „ich komme auf den
               falschen Bereich, es erscheint nicht die angeklickte
               Petition"). openPetitionInApp setzt state.openPetitionUrl;
               der Zeichner zieht die Petition damit an den Listenanfang
               — sonst läge sie womöglich hinter dem LIST_MAX-Deckel —,
               klappt sie auf und rollt hin, notfalls sogar in einem
               Bottom-Akkordion. */
            onTap: function () { openPetitionInApp(e.plat, e.r.url); }
          };
        }));
        if (!hero) { mzBox.remove(); return; }
        mzBox.classList.remove("mz-herobox--ph");
        mzBox.appendChild(el('<h2 class="mz-sechead">' +
          esc(T("liste.heroTitle", "Aktuelle Petitionen")) + "</h2>"));
        mzBox.appendChild(hero);
      })["catch"](function () { mzBox.remove(); });
    }

    /* NUR MAGAZIN (7.8.26, Nutzerwunsch): EIN durchgehendes Bento-Raster
       statt der Akkordeon-Gruppen — keine Trennung Favoriten/Deutsch/
       Englisch/künftige. Favoriten stehen vorn, laufen über beide Spalten
       und tragen Stern + eigenen Pfeil; alle übrigen Kacheln tragen nur
       die Kreisflagge ihrer Sprache (die Information der früheren
       Gruppenköpfe wandert damit an die Kachel). Nur horizontal gespannt:
       vertikales Spannen bräuchte wieder feste Zeilenhöhen, die Magazin
       3.0 bewusst abgeschafft hat (Text lief hinein). Danach return —
       der Akkordeon-Pfad darunter bleibt für Relief wörtlich
       unverändert. */
    if (state.prefs.layout === "magazin") {
      var grid = el('<div class="mz-platgrid acc-body--plats"></div>');
      live.filter(function (p) { return isFav(p.key); })
        .forEach(function (p) {
          var favCard = platCard(p, "plat--wide plat--fav");
          favCard.appendChild(el('<span class="plat__favstar">' +
            '<i class="fa-solid fa-star"></i></span>'));
          grid.appendChild(favCard);
        });
      /* ⚠️ Hier stand kurzzeitig eine Bento-Logik, die Karten mit langem Namen
         oder „+N neu"-Abzeichen über beide Spalten legte, damit neben ihnen
         keine halbleere Kachel steht. Vom Nutzer am 12.8.2026 verworfen
         („kein Bento, mache alle Kacheln gleich groß") — die Gleichheit
         besorgt jetzt grid-auto-rows:1fr in layouts.css, ganz ohne Sonderfälle
         beim Bauen. */
      live.filter(function (p) { return !isFav(p.key); })
        .forEach(function (p) {
          var normCard = platCard(p, "");
          normCard.appendChild(el('<span class="plat__flag">' +
            langInfo(p.language || "de").flag + "</span>"));
          grid.appendChild(normCard);
        });
      content.appendChild(grid);
      mehrPlattformen(live.length);
      content.appendChild(supportSection());
      content.appendChild(legalSection());
      return;
    }

    // Gruppen aufbauen: (1) Favoriten zuerst, (2) danach nach Sprache.
    var groupDefs = [];
    var favs = live.filter(function (p) { return isFav(p.key); });
    if (favs.length) groupDefs.push({ key: "__fav",
      label: T("favorites.title", "Favoriten"), plats: favs });
    /* Die Erklärung, wie man einen Favoriten setzt, stand früher hier auf der
       Hauptliste. Sie steht jetzt in den Einstellungen direkt über der
       Plattform-Liste – also dort, wo die Sterne tatsächlich sind – und ist
       wegklickbar (siehe renderEinstellungen). */

    var rest = live.filter(function (p) { return !isFav(p.key); });
    var groups = {};
    rest.forEach(function (p) {
      var c = p.language || "de";
      (groups[c] = groups[c] || []).push(p);
    });
    Object.keys(groups).sort(function (a, b) {
      return langRank(a) - langRank(b) || a.localeCompare(b);
    }).forEach(function (code) {
      /* „Deutsch" + „sprachige Plattformen" — im Englischen dagegen
         „German-language platforms". Deshalb ein Platzhalter statt einer
         Verkettung: die Wortstellung ist nicht in jeder Sprache dieselbe. */
      groupDefs.push({ key: code,
                       label: fill(T("lang.groupLabel",
                                     "{lang}sprachige Plattformen"),
                                   { lang: langInfo(code).name }),
                       plats: groups[code] });
    });

    // Exklusiv: immer genau eine Gruppe offen. Ist die gemerkte Gruppe weg,
    // die erste öffnen.
    var keys = groupDefs.map(function (g) { return g.key; });
    if (keys.indexOf(state.openGroup) < 0) state.openGroup = keys[0] || null;

    var groupEls = [];   // {key, el} – zum gegenseitigen Auf-/Zuklappen
    groupDefs.forEach(function (g) {
      content.appendChild(groupAccordion(g.key, g.label, g.plats, groupEls));
    });

    mehrPlattformen(live.length);
    // Farblich abgetrennter Unterstützungs-Bereich ganz unten.
    content.appendChild(supportSection());
    // Rechtliches darunter: Impressum muss auffindbar sein, nicht versteckt.
    content.appendChild(legalSection());
  }

  // Unterstützungs-Bereich (Hauptseite unten): Intro + vier Akkordions.
  /* Vom Nutzer am 2026-07-28 bestätigt: Schreibweise mit „t" wie der App-Name.
     Die Domain war zu dem Zeitpunkt noch nicht registriert (RDAP/DNS geprüft) –
     vor der Veröffentlichung muss das Postfach also wirklich existieren. */
  var SUPPORT_MAIL = "mail@petitionsmanager.app";
  var GITHUB_URL = "https://github.com/PetitionsManager/petitionsmanager";
  /* Der Zustandsbericht der Scraper (29.8.2026). Bis dahin verlinkte die App
     ihn NIRGENDS — er lag veröffentlicht da und zeigte seine Warnungen
     („Host ausgelassen", „Entdeckung fand 0 Treffer") an niemanden. Genau
     deshalb fiel ein monatelang eingefrorener Bestand erst über „es kommen
     keine neuen Petitionen" auf.
     ⚠️ Bewusst die LIVE-Adresse und nicht das mitgelieferte dashboard.html:
     das im App-Paket stammt vom Bauzeitpunkt und zeigte einen Gesundheits-
     zustand von vor Monaten — bei einer Seite, deren ganzer Zweck „wie geht
     es den Quellen JETZT" ist, wäre das schlechter als kein Link. */
  var DASHBOARD_URL = LIVE_BASE.replace(/\/data$/, "/dashboard.html");
  var SUPPORT_DONATE = "https://liberapay.com/PetitionsManager/donate";
  /* Aufnahmekodex für Petitionsplattformen.
     ENTWURF – vom Nutzer am 2026-07-28 beauftragt, aber juristisch NICHT
     geprüft. Der Text ist eine Selbstverpflichtung, kein Rechtstext: er
     beschreibt, wonach entschieden wird, und macht die Ausschlussgründe
     benennbar. Ob er im konkreten Fall haftungsrechtlich trägt, kann nur eine
     Anwältin oder ein Anwalt beurteilen – vor der Veröffentlichung prüfen
     lassen. Bewusst KEINE Paragrafen zitiert: eine erfundene oder falsch
     wiedergegebene Fundstelle wäre schlimmer als keine.
     Steht hier im Code statt in texts.js, weil texts.js kurze Beschriftungen
     hält; dieser Block ist ein zusammenhängender Text, der als Ganzes
     redigiert wird. */
  /* Der Kodextext liegt seit 8.8.2026 in texts.js (legal.kodexHtml), damit er
     uebersetzbar ist. FUNKTION und nicht `var`: eine Variable auf Modulebene
     wird EINMAL beim Laden ausgewertet - nach einem Sprachwechsel stuende hier
     noch der alte Text, waehrend der Rest der Oberflaeche schon umgestellt
     waere. supportSection() baut seine Liste bei jedem Zeichnen neu, der
     Aufruf kostet also nichts.
     Seit dem 8.8.2026 abends gibt es ihn auch auf Englisch (woertlich
     uebertragen); wer den deutschen Wortlaut aendert, zieht die englische
     Fassung in texts.js im selben Zug nach. */
  function kodexHtml() { return T("legal.kodexHtml", ""); }

  /* ---- Rechtliches -------------------------------------------------------
     ENTWURF – am 2026-07-29 vom Nutzer beauftragt, juristisch NICHT geprüft.
     Wie beim Kodex bewusst OHNE Paragrafenzitate: eine falsch wiedergegebene
     Fundstelle wäre schlimmer als keine. Die üblichen Angaben stehen
     vollständig da, nur die Vorschrift ist nicht benannt.

     WARUM EIN EIGENER ABSCHNITT und kein weiteres Akkordion in
     supportSection(): ein Impressum muss auffindbar beschriftet sein. Unter
     der Überschrift „Unterstütze PetitionsManager" würde es niemand suchen.
     Die CSS-Klassen der Support-Familie werden mitbenutzt (gleiche Optik),
     nur mit eigenem Wurzel-Modifikator .support--legal.

     NOCH OFFEN: eine Datenschutzerklärung. Sie fehlt hier absichtlich, statt
     etwas Erfundenes hinzuschreiben. Zwei Tatsachen müssen darin stehen und
     sind belegt: die App holt ihre Daten von GitHub Pages (dort wird die
     IP-Adresse sichtbar), und die Bilder sind bei den Plattformen EINGEBETTET
     – beim Anzeigen einer Liste sieht also jeder der bis zu 20 Bild-Hosts die
     IP des Geräts. */
  var RECHTE_STAND = {
    /* Stand der Erlaubnis-Anfrage je Plattform. Der Nutzer kontaktiert die
       Betreiber im Zuge der Veröffentlichung und trägt die Antworten hier
       ein — EINE Stelle, eine Zeile je Antwort.
         asked / answer : ISO-Datum oder null
         result         : "erlaubt" | "eingeschraenkt" | "abgelehnt" | null
       null heißt „nicht angefragt". Hier wird nichts vermutet: solange keine
       Antwort vorliegt, sagt die App genau das. */
    weact:        { asked: null, answer: null, result: null },
    openpetition: { asked: null, answer: null, result: null },
    changeorg:    { asked: null, answer: null, result: null },
    innnit:       { asked: null, answer: null, result: null },
    avaaz:        { asked: null, answer: null, result: null },
    bundestag:    { asked: null, answer: null, result: null },
    europarl:     { asked: null, answer: null, result: null },
    wemove:       { asked: null, answer: null, result: null },
    eko:          { asked: null, answer: null, result: null },
    foodwatch:    { asked: null, answer: null, result: null },
    threefifty:   { asked: null, answer: null, result: null }
  };

  function dmy(iso) {
    if (!iso) return "";
    var t = String(iso).slice(0, 10).split("-");
    return t.length === 3 ? t[2] + "." + t[1] + "." + t[0] : String(iso);
  }

  /* Die Texte liegen in texts.js (legal.stand…), seit dem 8.8.2026 abends in
     beiden Sprachen. Es ist eine Auskunft über die Rechtslage: „ungeklärt"
     und "unresolved" müssen dasselbe sagen, sonst steht in einer Sprache eine
     andere Zusage als in der anderen.
     ⬜ OFFEN: {datum} kommt aus dmy() und ist damit auch auf Englisch die
     deutsche Schreibweise (08.08.2026). Fällt heute nicht auf, weil in
     RECHTE_STAND noch kein einziges Datum steht — sobald die erste Antwort
     eingetragen wird, gehört hier eine sprachabhängige Datumsform hin. */
  function rechteStandText(r) {
    if (!r || !r.asked)
      return T("legal.standUngeklaert", "ungeklärt – noch nicht angefragt");
    if (!r.answer)
      return fill(T("legal.standAngefragt",
                    "angefragt am {datum} – noch keine Antwort"),
                  { datum: dmy(r.asked) });
    var wort = { erlaubt: T("legal.standErlaubt", "Nutzung zugesagt"),
                 eingeschraenkt: T("legal.standEingeschraenkt",
                                   "eingeschränkt zugesagt"),
                 abgelehnt: T("legal.standAbgelehnt", "abgelehnt") };
    return fill(T("legal.standAm", "{wort} am {datum}"),
                { wort: wort[r.result] ||
                        T("legal.standAntwort", "Antwort erhalten"),
                  datum: dmy(r.answer) });
  }

  /* Tabelle je Plattform. Bewusst gestapelt und nicht als <table>: bei rund
     380 px Breite läuft eine fünfspaltige Tabelle über den Rand, und ein
     querscrollender Rechtstext wird nicht gelesen. */
  /* ---- Steckbrief einer Plattform ------------------------------------------
     EINE Liste für ALLE Plattformen (Nutzerwunsch 6.8.2026: „schreibe bei
     allen Plattformen den gleichen Steckbrief … so kann man später den
     Steckbrief erweitern und das gilt dann für alle Plattformen"). Wer hier
     eine Zeile ergänzt, ergänzt sie damit überall — genau das war der Wunsch.

     ⚠️ Fehlt ein Wert, steht „–", statt dass die Zeile verschwindet. Vorher
     filterte der Code leere Werte heraus; dadurch hatte jede Plattform einen
     anders langen Steckbrief, und beim Blättern verrutschten die Zeilen
     gegeneinander. Eine leere Angabe ist außerdem selbst eine Information
     („nicht bekannt"), eine fehlende Zeile ist nur eine Lücke, die man für ein
     Versehen hält. */
  /* `key` zeigt auf texts.js, `label` ist nur noch der Rückfall. Aufgelöst
     wird ERST in steckbriefHtml() — diese Liste ist ein `var` und würde die
     Sprache des Startzeitpunkts festhalten. */
  var STECKBRIEF = [
    { feld: "operator",  key: "platform.operatorLabel",  label: "Träger" },
    { feld: "seat",      key: "platform.seatLabel",      label: "Sitz" },
    { feld: "founded",   key: "platform.foundedLabel",   label: "Gegründet" },
    { feld: "financing", key: "platform.financingLabel", label: "Finanzierung" },
    { feld: "impressum", key: "platform.impressumLabel", label: "Impressum",
      alsLink: true },
    /* Nutzungsbedingungen/AGB — nur der LINK, keine Auswertung: was darin
       steht, liest der Nutzer selbst. Eine aus AGB-Fragmenten abgeleitete
       Rechtslage wäre schlechter als der Verweis auf die Quelle.
       Sieben der elf haben welche, vier nachweislich NICHT (7.8.2026 geprüft):
       Ekō führt 93 Seiten in seiner Sitemap und keine davon ist eine;
       WeMove und foodwatch verlinken von ihren eigenen Rechtsseiten nur
       Impressum und Datenschutz; beim Europäischen Parlament ist der
       „Rechtliche Hinweis" das Äquivalent und steht schon in der Zeile
       darüber. Dort erscheint „–" — das heißt „gibt es nicht", nicht „noch
       nicht nachgesehen". */
    { feld: "agb", key: "platform.termsLabel", label: "Nutzungsbedingungen",
      alsLink: true }
  ];

  // Aus einer Adresse den Gastgebernamen — als Linktext lesbarer als die
  // vollständige URL, die in der schmalen Spalte ohnehin umbräche.
  function kurzUrl(u) {
    var m = String(u).match(/^https?:\/\/([^/]+)/i);
    return m ? m[1].replace(/^www\./, "") : String(u);
  }

  /* Baut die Steckbrief-Liste. Das kleine Symbol hinter jeder Angabe führt auf
     die Seite, auf der sie sich nachprüfen lässt (platforms.js →
     about.quelle). Einzelne Zeilen dürfen später eine eigene Quelle bekommen
     (about.quellen[feld]) — ohne dass sich hier etwas ändern muss.
     Zeilen, die selbst schon ein Link sind (Impressum), bekommen KEIN
     zusätzliches Quellsymbol: der Wert ist dort die Quelle. */
  function steckbriefHtml(about) {
    var quellen = about.quellen || {};
    return '<dl class="pabout__facts">' + STECKBRIEF.map(function (z) {
      var wert = about[z.feld];
      var lbl = T(z.key, z.label);
      var leer = wert === null || wert === undefined || wert === "";
      var inhalt, src = "";
      if (leer) {
        inhalt = '<span class="fact-leer" title="' +
          esc(T("platform.unknown", "nicht bekannt")) + '">–</span>';
      } else if (z.alsLink) {
        inhalt = '<a href="' + esc(String(wert)) + '" target="_blank" ' +
          'rel="noopener">' + esc(kurzUrl(wert)) +
          ' <i class="fa-solid fa-arrow-up-right-from-square"></i></a>';
      } else {
        inhalt = esc(String(wert));
        var q = quellen[z.feld] || about.quelle;
        if (q) src = ' <a class="fact-src" href="' + esc(q) +
          '" target="_blank" rel="noopener" title="' +
          esc(T("platform.sourceFor", "Quelle für diese Angabe")) +
          '" aria-label="' +
          esc(fill(T("platform.sourceForAria", "Quelle für {label}"),
                   { label: lbl })) + '">' +
          '<i class="fa-solid fa-arrow-up-right-from-square"></i></a>';
      }
      return "<dt>" + esc(lbl) + "</dt><dd>" + inhalt + src + "</dd>";
    }).join("") + "</dl>";
  }

  function rechtePlattformen() {
    var plats = (state.manifest && state.manifest.platforms)
      ? livePlatforms() : [];
    if (!plats.length) return "";
    return plats.map(function (p) {
      var about = platAbout(p.key);
      var unbekannt = T("legal.platUnbekannt", "nicht bekannt");
      var zeilen = [
        [T("legal.platBetreiber", "Betreiber"), about.operator || unbekannt],
        [T("legal.platSitz", "Sitz"), about.seat || unbekannt],
        [T("legal.platNutzungsrecht", "Nutzungsrecht"),
         rechteStandText(RECHTE_STAND[p.key])]
      ].map(function (z) {
        return "<dt>" + esc(z[0]) + "</dt><dd>" + esc(z[1]) + "</dd>";
      }).join("");
      /* Impressum aus dem eigenen Feld about.impressum statt wie früher über
         eine Regex auf Beschriftung und Adresse. Die Regex traf mal zu viel,
         mal zu wenig — „Impressum & Kontakt" ja, „Richtlinien" nein, obwohl
         beides die Rechtsangaben sind —, und was sie nicht traf, fehlte
         wortlos. Der Nutzer hat genau das am 6.8.2026 bemerkt.
         null heißt: es GIBT keine — Change.org, Avaaz, Ekō und 350.org sitzen
         in den USA und kennen kein Impressum nach deutschem Vorbild. Das steht
         jetzt ausdrücklich da, statt eine Lücke zu lassen. */
      var links = about.impressum
        ? '<a href="' + esc(about.impressum) + '" target="_blank" ' +
          'rel="noopener">' + esc(T("legal.impressumTitle", "Impressum")) +
          "</a>"
        : '<span class="legal__none">' +
          esc(T("legal.keinImpressum",
                "Kein Impressum – Betreiber außerhalb des deutschen " +
                "Rechtsraums")) + "</span>";
      links += (about.links || []).filter(function (l) {
        return /datenschutz|privacy/i.test(l.label + l.url);
      }).map(function (l) {
        return '<a href="' + esc(l.url) + '" target="_blank" rel="noopener">' +
               esc(l.label) + "</a>";
      }).join("");
      return '<div class="legal__plat"><div class="legal__pname">' +
        esc(p.name || p.key) + "</div>" +
        '<dl class="legal__dl">' + zeilen + "</dl>" +
        (links ? '<div class="legal__links">' + links + "</div>" : "") +
        "</div>";
    }).join("");
  }

  /* Der Fließtext steht seit 8.8.2026 in texts.js (legal.rechteLead /
     legal.rechteNote), seit demselben Tag abends in beiden Sprachen.
     Zwei Texte statt einem, weil die Plattform-Tabelle dazwischensteht;
     jeder für sich bleibt ein zusammenhängender Absatz.
     Der Rückfall ist leer statt der ganze deutsche Text: derselbe Weg wie bei
     kodexHtml()/impressumHtml() — 1,5 KB Rechtstext ein zweites Mal im Code
     wären zwei Fassungen, die auseinanderlaufen können. */
  function rechteHtml() {
    return "" +
      T("legal.rechteLead", "") +
      '<div class="legal__tbl">' + rechtePlattformen() + "</div>" +
      /* „– wir nehmen sie heraus." ist auf Wunsch des Nutzers (6.8.2026)
         gestrichen: der Satz gab eine Zusage ab, bevor überhaupt jemand
         geprüft hat, worum es geht. Stattdessen der Weg dorthin — ein Knopf,
         der schreibt, statt eines Versprechens. */
      T("legal.rechteNote", "") +
      '<div class="legal__btns"><a class="support__btn" href="mailto:' +
      SUPPORT_MAIL + "?subject=" +
      encodeURIComponent("[PetitionsManager] " +
                         T("mail.rights", "Rechte an den Inhalten")) +
      '"><i class="fa-solid fa-envelope"></i> ' +
      esc(T("legal.kontaktBtn", "Kontakt aufnehmen")) + "</a></div>";
  }

  /* Wie kodexHtml(): Funktion statt `var`, damit ein Sprachwechsel greift.
     {mail}/{github} werden hier gefuellt - die Adressen stehen weiter oben
     genau einmal (SUPPORT_MAIL, GITHUB_URL) und bleiben damit auch bei
     weiteren Sprachen eine einzige Quelle. */
  function impressumHtml() {
    return fill(T("legal.impressumHtml", ""),
                { mail: SUPPORT_MAIL, github: GITHUB_URL });
  }

  // Rechtlicher Bereich: Impressum, Rechte an den Inhalten, Barrierefreiheit.
  function legalSection() {
    var sec = el('<section class="support support--legal">' +
      '<div class="support__title"><i class="fa-solid fa-scale-balanced">' +
      "</i> " + esc(T("legal.title", "Rechtliches")) + "</div>" +
      '<div class="support__acc"></div></section>');
    var acc = sec.querySelector(".support__acc");
    /* Beides steht in beiden Sprachen. Einzige Ausnahme im ganzen Abschnitt
       ist der INHALT des Impressums (legal.impressumHtml): Pflichtangabe mit
       echter Anschrift, die es nur einmal geben soll — dort greift der
       Rückfall auf Deutsch. */
    [["fa-address-card", T("legal.impressumTitle", "Impressum"),
      T("legal.impressumTeaser",
        "Wer diese App anbietet und wie er erreichbar ist."), impressumHtml()],
     ["fa-copyright", T("legal.rechteTitle", "Rechte an den Inhalten"),
      T("legal.rechteTeaser",
        "Wem die Petitionstexte und Bilder gehören und was mit den " +
        "Plattformen abgestimmt ist."), rechteHtml()],
     ["fa-universal-access", T("legal.barriereTitle", "Barrierefreiheit"),
      T("legal.barriereTeaser", ""),
      fill(T("legal.barriereHtml", ""), { mail: SUPPORT_MAIL })]
    ].forEach(function (it) {
      var item = el('<div class="support__item">' +
        '<button class="support__head" type="button" aria-expanded="false"><span>' +
        '<i class="fa-solid ' + it[0] + '"></i> ' + esc(it[1]) + "</span>" +
        '<i class="fa-solid fa-chevron-down"></i></button>' +
        '<div class="support__body"><p>' + esc(it[2]) + "</p>" +
        it[3] + "</div></div>");
      item.querySelector(".support__head").addEventListener("click", function () {
        klappen(this, item, !item.classList.contains("open"));
      });
      acc.appendChild(item);
    });
    return sec;
  }

  function supportSection() {
    var sec = el('<section class="support">' +
      '<div class="support__title"><i class="fa-solid fa-hand-holding-heart">' +
      "</i> " + esc(T("support.title", "Unterstütze PetitionsManager")) +
      ".</div>" +
      /* support.intro stand seit jeher in texts.js, wurde aber NIE gezeichnet -
         beim Herausziehen der Texte am 8.8.2026 aufgefallen. Der Satz
         "PetitionsManager ist ein freies Projekt…" fehlte dadurch in der
         Oberflaeche, obwohl er gepflegt und sogar uebersetzt war. Jetzt steht
         er unter der Ueberschrift, wo er hingehoert. */
      '<p class="support__intro">' + esc(T("support.intro", "")) + "</p>" +
      '<div class="support__acc"></div></section>');
    var acc = sec.querySelector(".support__acc");

    /* Der Kodex steht bewusst ganz oben: er beantwortet die Frage, nach
       welchen Regeln überhaupt entschieden wird — wer eine Plattform
       vorschlägt, soll sie vorher gelesen haben, nicht hinterher. */
    /* Die vier unteren Einträge benutzen die support.*-Schlüssel, die in
       texts.js längst standen und bisher niemand las — nicht neue, doppelte.
       Der Kodex-Eintrag ist der einzige, der eigene Schlüssel brauchte. */
    var items = [];
    /* NUR IM BROWSER (8.8.2026, Nutzerwunsch): In der Web-Fassung erfaehrt
       sonst niemand, dass es die App auch zum Installieren gibt - und genau
       dort fehlen drei Dinge wirklich (vollstaendig offline, taegliche
       Erinnerung, Sicherung als Datei).
       Geprueft wird auf window.AndroidBackup, weil diese Bruecke in JEDER
       Android-Fassung angemeldet wird - anders als AndroidUpdate, das der
       Bauschalter mitUpdater fuer F-Droid weglaesst. Mit AndroidUpdate zu
       pruefen haette den Hinweis in der F-Droid-App wieder eingeblendet.
       Ganz oben, weil er nur den erreicht, der die App noch nicht hat. */
    if (!window.AndroidBackup) {
      items.push(["fa-mobile-screen",
        T("support.appTitle", "Die App zum Installieren"),
        T("support.appText", ""),
        T("support.appBtn", "Zur Android-App"),
        { url: GITHUB_URL + "/releases/latest" }]);
    }
    items = items.concat([
      ["fa-scale-balanced",
       T("support.kodexTitle", "Wen wir aufnehmen – unser Kodex"),
       T("support.kodexText",
         "Nach diesen Regeln entscheiden wir, welche Petitionsplattform in " +
         "die App kommt und welche nicht."),
       T("support.kodexBtn", "Verstoß melden"),
       { mailto: T("mail.kodexViolation", "Verstoß gegen den Kodex"),
         html: kodexHtml() }],
      ["fa-layer-group",
       T("support.missingPlatform.q", "Fehlt eine Plattform?"),
       T("support.missingPlatform.a",
         "Kennst du eine Petitionsplattform, die hier noch fehlt? Sag uns " +
         "Bescheid – wir prüfen die Aufnahme."),
       T("support.missingPlatform.btn", "Plattform vorschlagen"),
       { mailto: T("mail.platformSuggestion", "Plattform-Vorschlag") }],
      ["fa-file-circle-plus",
       T("support.missingPetition.q", "Fehlt eine Petition?"),
       T("support.missingPetition.a",
         "Eine wichtige Petition wird nicht angezeigt? Melde sie uns am " +
         "besten mit Link."),
       T("support.missingPetition.btn", "Petition melden"),
       { mailto: T("mail.missingPetition", "Fehlende Petition") }],
      ["fa-hands-helping",
       T("support.help.q", "Möchtest du helfen?"),
       T("support.help.a",
         "PetitionsManager ist ein freies Projekt. Hilf mit – mit Feedback, " +
         "Ideen, Übersetzungen oder finanzieller Unterstützung über " +
         "Liberapay."),
       T("support.help.btn", "Mithelfen"),
       { mailto: T("mail.wantToSupport", "Ich möchte unterstützen"),
         donate: true,
         html: "<p>" + esc(T("support.donateWhy",
             "Wir nutzen Liberapay, weil der Dienst gemeinnützig ist, als " +
             "offenes Projekt entwickelt wird und nichts von der Spende " +
             "einbehält. Es gehen nur die Gebühren für die Zahlung ab.")) +
           "</p><p>" + esc(T("support.donateAccount",
             "Liberapay verlangt ein Konto, denn im Mittelpunkt stehen dort " +
             "regelmäßige, auch kleine Spenden. Sie helfen Projekten " +
             "nachhaltig und langfristig. Das zeigt auch die Auswahl der " +
             "Beträge.")) +
           "</p><p>" + esc(T("support.donateOnce",
             "Nur einmal spenden? Dort „Manuelle Erneuerung“ wählen und " +
             "einmal bezahlen. Danach wird nichts von selbst abgebucht.")) +
           "</p><p>" + esc(T("support.donateOther",
             "Lieber ohne Liberapay? Dann bitte über „Mithelfen“ bei uns " +
             "melden. Wir freuen uns.")) + "</p>" }],
      ["fa-share-nodes",
       T("support.share.q", "Möchtest du die App teilen?"),
       T("support.share.a",
         "Teile PetitionsManager mit anderen, die Petitionen mehrerer " +
         "Plattformen im Blick behalten wollen."),
       T("support.share.btn", "App teilen"),
       { share: true }]
    ]);

    items.forEach(function (it) {
      var item = el('<div class="support__item">' +
        '<button class="support__head" type="button" aria-expanded="false"><span>' +
        '<i class="fa-solid ' + it[0] + '"></i> ' + esc(it[1]) + "</span>" +
        '<i class="fa-solid fa-chevron-down"></i></button>' +
        '<div class="support__body"><p>' + esc(it[2]) + "</p>" +
        (it[4].html || "") + "</div></div>");
      item.querySelector(".support__head").addEventListener("click", function () {
        klappen(this, item, !item.classList.contains("open"));
      });
      var body = item.querySelector(".support__body");
      var btns = el('<div class="support__btns"></div>');
      var opt = it[4];
      // Spenden-Button (hervorgehoben) zuerst, falls vorgesehen.
      if (opt.donate) {
        btns.appendChild(el('<a class="support__btn support__btn--donate" href="' +
          esc(SUPPORT_DONATE) + '" target="_blank" rel="noopener">' +
          '<i class="fa-solid fa-heart"></i> ' +
          esc(T("support.donate", "Finanziell unterstützen")) + "</a>"));
      }
      if (opt.share) {
        var sBtn = el('<button class="support__btn" type="button">' +
          '<i class="fa-solid fa-share-nodes"></i> ' + esc(it[3]) + "</button>");
        sBtn.addEventListener("click", function () { shareApp(sBtn); });
        btns.appendChild(sBtn);
      } else if (opt.url) {
        /* Externer Link statt mailto - bisher kannte der Bereich nur
           E-Mail-Knoepfe. Gebraucht fuer den Hinweis auf die Android-App. */
        btns.appendChild(el('<a class="support__btn" href="' + esc(opt.url) +
          '" target="_blank" rel="noopener">' +
          '<i class="fa-solid fa-android"></i> ' + esc(it[3]) + "</a>"));
      } else {
        var href = "mailto:" + SUPPORT_MAIL + "?subject=" +
          encodeURIComponent("[PetitionsManager] " + opt.mailto);
        var ghost = opt.donate ? " support__btn--ghost" : "";
        btns.appendChild(el('<a class="support__btn' + ghost + '" href="' +
          href + '"><i class="fa-solid fa-envelope"></i> ' + esc(it[3]) + "</a>"));
      }
      body.appendChild(btns);
      acc.appendChild(item);
    });
    return sec;
  }

  // App teilen: native Share-Sheet, sonst Link in die Zwischenablage.
  function shareApp(btn) {
    var data = {
      title: T("app.name", "PetitionsManager"),
      text: T("support.shareText",
              "Behalte Petitionen mehrerer Plattformen im Blick."),
      url: location.href
    };
    if (navigator.share) { navigator.share(data).catch(function () {}); return; }
    var done = function () {
      var old = btn.innerHTML;
      btn.innerHTML = '<i class="fa-solid fa-check"></i> ' +
        esc(T("support.linkCopied", "Link kopiert"));
      setTimeout(function () { btn.innerHTML = old; }, 2000);
    };
    var frage = T("support.copyPrompt", "Link kopieren:");
    if (navigator.clipboard && navigator.clipboard.writeText)
      navigator.clipboard.writeText(location.href).then(done, function () {
        window.prompt(frage, location.href);
      });
    else window.prompt(frage, location.href);
  }

  /* Wer nur einen Teil der Plattformen eingeschaltet hat, soll sehen, dass es
     mehr gibt. Führt in die Einstellungen. */
  function mehrPlattformen(an) {
    var n = livePlatforms().length - an;
    if (n < 1) return;
    var b = el('<button class="mehrplat" type="button">' +
      esc(fill(T("liste.mehrPlattformen"), { n: n })) +
      ' <i class="fa-solid fa-chevron-right" aria-hidden="true"></i></button>');
    b.addEventListener("click", function () {
      state.tab = "einstellungen"; render();
    });
    content.appendChild(b);
  }

  // Aufklappbares Gruppen-Akkordion (Favoriten oder Sprache) mit Karten.
  // Exklusiv: Öffnen einer Gruppe schließt die anderen (siehe groupEls).
  function groupAccordion(openKey, label, plats, groupEls) {
    var open = state.openGroup === openKey;
    var acc = el('<section class="accordion langgroup' +
      (open ? " open" : "") + '"></section>');
    // Vorne ein Icon fester Breite: Stern (Favoriten) bzw. Länder-Flagge.
    var ic = openKey === "__fav"
      ? '<span class="grp-ic"><i class="fa-solid fa-star"></i></span>'
      : '<span class="grp-ic">' + langInfo(openKey).flag + "</span>";
    var head = el('<button class="acc-head" type="button" aria-expanded="' + open +
      '"><span class="acc-title">' + ic +
      esc(label) + '<span class="acc-count">' + nf.format(plats.length) + '</span></span>' +
      '<i class="fa-solid fa-chevron-down acc-chev"></i></button>');
    head.addEventListener("click", function () {
      var nowOpen = !acc.classList.contains("open");
      groupEls.forEach(function (g) {          // andere Gruppen schließen
        if (g.el !== acc) klappen(g.el.querySelector(".acc-head"), g.el, false);
      });
      klappen(head, acc, nowOpen);
      state.openGroup = nowOpen ? openKey : null;
    });
    // Zusatzklasse, damit layouts.css genau diese Liste als Kachelraster
    // setzen kann. Ohne sie träfe eine Regel auf .acc-body auch die
    // Schalterlisten in den Einstellungen.
    var body = el('<div class="acc-body acc-body--plats"></div>');
    // Größenrang für das Bento-Raster im Layout „Magazin": alle Kacheln sind
    // gleich groß, nur die größte Plattform der Gruppe belegt zwei Spalten
    // und zwei Zeilen, die zweitgrößte zwei Spalten. Der Rang steckt in einer
    // Klasse, NICHT in der Reihenfolge – die Liste bleibt alphabetisch. In
    // den anderen beiden Layouts hängt an den Klassen keine Regel.
    var rank = plats.slice().sort(function (a, b) {
      return platZahlHier(b) - platZahlHier(a);
    });
    // Ein oder zwei Plattformen ergeben kein Raster: dann laufen alle über die
    // volle Breite, sonst stünde eine halbe Kachel im Leeren (Favoriten!).
    var xlKey   = plats.length > 2 ? rank[0].key : null;
    var wideKey = plats.length > 3 ? rank[1].key : null;
    plats.forEach(function (p) {
      body.appendChild(platCard(p,
        plats.length <= 2      ? "plat--wide"
        : p.key === xlKey      ? "plat--xl"
        : p.key === wideKey    ? "plat--wide" : ""));
    });
    acc.appendChild(head); acc.appendChild(body);
    groupEls.push({ key: openKey, el: acc });
    return acc;
  }

  function platCard(p, size) {
    var info = langInfo(p.language || "de");
    /* ⚠️ Hinweis auf WEITERE Sprachen — behebt eine echte Irreführung.
       Gruppiert wird nach der HAUPTsprache, und seit alle elf Plattformen
       deutsch geführt sind, gibt es nur noch EINE Gruppe. Wer im Assistenten
       „Englisch" auswählt, bekommt sechs Plattformen unter der Überschrift
       „Deutschsprachige Plattformen" — sachlich richtig (deren Hauptsprache
       IST Deutsch), aber es erklärt nicht, warum gerade diese sechs da sind.
       Die zusätzliche Flagge auf der Kachel sagt es.
       Steht in platCard und nicht im Magazin-Zweig: platCard baut die Kachel
       für ALLE Layouts, der Zweig dort nur für eines. */
    var weitere = platLanguages(p).filter(function (c) {
      return c !== (p.language || "de"); });
    var mehrsprachig = weitere.length
      ? '<span class="plat__langs" title="' +
        esc(fill(T("liste.alsoIn", "Liegt auch auf {sprachen} vor"),
                 { sprachen: weitere.map(function (c) {
                     return langInfo(c).name; }).join(", ") })) + '">' +
        weitere.map(function (c) {
          return '<span class="flag">' + langInfo(c).flag + "</span>";
        }).join("") + "</span>"
      : "";
    var newN = p["new"] || 0;
    var newLabel = newN > 0
      ? '<span class="plat__new">' +
        esc(fill(T("liste.newBadge", "+{n} neu"), { n: nf.format(newN) })) +
        "</span>" : "";
    var brand = platColor(p.key);
    /* Die Kachel gibt KEINE eigene Schriftfarbe mehr vor: --on-brand kommt
       einheitlich aus layouts.css und ist überall Weiß (Nutzerentscheidung
       2026-07-28, „alle Schriften/Logos weiß").
       Vorher rechnete platInk() je Markenfarbe die kontraststärkere Seite aus.
       Das ist damit hinfällig — und es kostet etwas: auf drei hellen Marken
       hält Weiß nicht einmal die 3:1 für Großtext (foodwatch #f7a600 → 2,02,
       openPetition #29b0cc → 2,57, innn.it #fc691f → 2,92). Wer das zurück
       will, holt platInk aus der Versionsgeschichte (Commit ae4ab06). */
    var tagline = platTagline(p.key);
    // Echtes Plattform-Logo (platforms.js → logoFile). Liegt als CSS-Maske vor
    // der Textfarbe der Kachel, ist also immer einfarbig im richtigen Ton –
    // ein <img> brächte seine eigene Farbe mit. Standardmäßig ausgeblendet;
    // nur das Bento-Raster zeigt es (layouts.css). Für elf Plattformen gibt es
    // acht Dateien; wo eine fehlt, bleibt es beim Monogramm.
    /* Nur EIN Logo-Element. Früher standen hier zwei: das Monogramm und
       daneben ein zweites Element für die echte Marke im Bento. Seit
       platLogo() selbst die Maske ausgibt, positioniert layouts.css einfach
       dieses eine Element. */
    var card = el(
      '<button class="plat' + (size ? " " + size : "") + '"' +
        (brand ? ' style="--brand:' + esc(brand) + '"' : "") + ">" +
        platLogo(p.key, p.name) +
        '<span class="plat__body">' +
          /* Keine Flagge an der einzelnen Kachel: die Liste ist ohnehin nach
             Sprache gruppiert, und die Gruppenüberschrift trägt sie einmal
             für alle. An jeder Kachel wiederholt, war sie nur Rauschen. */
          '<span class="plat__name">' + esc(p.name) + "</span>" +
          /* Zahl und Einheit getrennt ausgezeichnet: das Magazin setzt die
             Zahl als Bento-Kennzahl gross und die Einheit darunter. In den
             anderen Layouts sind beide Spans ungestylte Inline-Elemente,
             der Textfluss bleibt woertlich derselbe. */
          '<span class="plat__meta"><span class="plat__num">' +
            nf.format(platZahlHier(p)) + '</span><span class="plat__unit"> ' +
            esc(hatOffeneZahl(p) ? T("liste.offeneUnit", "offene Petitionen")
                                 : T("liste.petitionsUnit", "Petitionen")) + "</span>" +
            newLabel + mehrsprachig + '</span>' +
          (tagline ? '<span class="plat__tag">' + esc(tagline) + "</span>" : "") +
        '</span>' +
        '<span class="plat__chev">' +
          '<i class="fa-solid fa-arrow-right"></i></span>' +
      '</button>');
    card.addEventListener("click", function () {
      state.platform = p.key; state.search = "";
      state.catFilter = null; state.tagFilter = null;
      state.sort = null; state.gapFilter = null; render();
    });
    return card;
  }

  /* ⚠️ Name und "Für Nerds"-Satz kommen aus dem MANIFEST, das der Scraper
     erzeugt — also serverseitig und einsprachig deutsch. In der englischen
     Oberfläche stand deshalb „Europäisches Parlament" mitten im englischen
     Satz, und die elf openness_note-Sätze blieben komplett deutsch. Sie
     gehören nicht in texts.js (das hält Beschriftungen der App), sondern zu
     den Stammdaten der Plattformen in platforms.js — dieselbe Sprachebene wie
     tagline und about, mit derselben Regel: was dort fehlt, bleibt deutsch. */
  /* Die Namen im geladenen Manifest EINMAL überlagern, statt an den rund acht
     Stellen einzeln nachzuschlagen, die `p.name` lesen (Kacheln, Steckbrief,
     Auswahllisten, Rechte-Tabelle). Der Originalwert wird in `_nameQuelle`
     festgehalten, damit ein Sprachwechsel nicht auf einer schon übersetzten
     Fassung aufsetzt und beim Zurückschalten der deutsche Name fehlte. */
  function manifestNamenSetzen() {
    var plats = (state.manifest && state.manifest.platforms) || [];
    plats.forEach(function (p) {
      if (p._nameQuelle == null) p._nameQuelle = p.name;
      var ueb = uebersetzung(p.key);
      p.name = (ueb && ueb.name) || p._nameQuelle;
    });
  }
  function platformName(key) {
    var p = state.manifest && state.manifest.platforms
      ? state.manifest.platforms.find(function (x) { return x.key === key; })
      : null;
    if (p) return p.name;
    var ueb = uebersetzung(key);
    return (ueb && ueb.name) || key;
  }
  /* Der Satz hinter dem Offenheits-Balken („Für Nerds"). */
  function platOpennessNote(key, ausManifest) {
    var ueb = uebersetzung(key);
    return (ueb && ueb.opennessNote) || ausManifest || "";
  }
  /* Der zweite Satz darunter: was die Plattform vorbildlich macht bzw. welche
     Sperre fallen müsste. Gleiche Mechanik wie oben — die Übersetzung liegt in
     platforms.js, der deutsche Satz kommt aus dem Manifest. Fehlt beides
     (ältere Datenstände, die das Feld noch nicht kennen), bleibt es leer und
     der Block entfällt ganz. */
  function platOpennessWunsch(key, ausManifest) {
    var ueb = uebersetzung(key);
    return (ueb && ueb.opennessWunsch) || ausManifest || "";
  }

  // Öffnet eine bestimmte Petition IN DER APP: wechselt in die Ziel-Plattform
  // und klappt die Petition (per URL) nach dem Zeichnen automatisch auf.
  function openPetitionInApp(platKey, url) {
    rundeSchliessen(true);   // Sprung zu einer ähnlichen Petition: Runde pausiert
    state.tab = "liste";
    state.cross = null;
    state.platform = platKey;
    state.search = "";
    state.catFilter = null; state.tagFilter = null; state.sort = null;
    state.gapFilter = null;
    state.openPetitionUrl = url;
    render();
  }

  /* Freier Streifen oben: die Kopfleiste steht sticky über dem Inhalt. Wer auf
     die nackte Oberkante eines Elements rollt, schiebt genau diesen Streifen
     darunter. Die Höhe wird GELESEN, nicht angenommen – sie unterscheidet sich
     zwischen den Layouts, und „position" ebenso (nur sticky/fixed verdecken). */
  function stickyOben() {
    var tb = document.querySelector(".topbar");
    if (!tb) return 0;
    var pos = window.getComputedStyle(tb).position;
    if (pos !== "sticky" && pos !== "fixed") return 0;
    return tb.getBoundingClientRect().height;
  }

  /* Rollt ein Element so, dass seine OBERKANTE unter der Kopfleiste steht.
     Ersatz für scrollIntoView({block:"center"}) bei hohen Zielen: eine
     aufgeklappte Petitionskarte misst schnell über 1.400 px (gemessen am
     6.8.2026: 1.419 px bei 812 px Bildhöhe). „center" setzt dann die Mitte der
     KARTE in die Bildmitte – man landet mitten im Beschreibungstext bei den
     Schlagworten, der Titel steht weit über dem Bildrand. Genau das hat der
     Nutzer als „springt zu tief" gemeldet.
     Die Oberkante ist außerdem der stabilere Anker: die Karte wächst nach dem
     Aufklappen weiter (Volltext wird nachgeladen, sizeThumb zieht die Bildhöhe
     über 0,3 s auf das echte Seitenverhältnis). Alles davon passiert UNTERHALB
     der Oberkante und verschiebt sie deshalb nicht – bei „center" wandert das
     Ziel dagegen mit jeder Nachladung weiter.

     ⚠️ Bewusst weiter scrollIntoView und NICHT window.scrollTo({top,behavior}):
     scrollIntoView ist das Mittel, das hier vorher stand und auf dem Gerät des
     Nutzers nachweislich rollt – nur eben an die falsche Stelle. Getauscht wird
     deshalb allein die Zielposition, nicht das Werkzeug. Den von der Kopfleiste
     verdeckten Streifen hält scroll-margin-top frei; der Wert wird aus der
     gemessenen Leistenhöhe gesetzt, weil sie je Layout abweicht. Als Inline-
     Angabe statt CSS-Regel: die Karten werden bei jedem Zeichnen neu gebaut,
     der Wert überlebt also nicht und muss nirgends zurückgenommen werden. */
  function scrollToTop(elm, luft) {
    elm.style.scrollMarginTop =
      (stickyOben() + (luft == null ? 12 : luft) -
       // Den Streifen, den style.css (scroll-padding) schon frei hält, abziehen.
       (parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop) || 0)) +
      "px";
    elm.scrollIntoView({ behavior: "smooth", block: "start" });
  }

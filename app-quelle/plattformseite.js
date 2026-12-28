  // Aufklappbarer Info-Bereich über der Petitionsliste: wer steckt hinter
  // dieser Plattform, wie finanziert sie sich, wo steht das Original?
  function platformAbout(key) {
    var info = platInfo(key);
    var about = platAbout(key);
    var manifestEntry = state.manifest.platforms.find(function (x) {
      return x.key === key; }) || {};
    var brand = info.color;
    var box = el('<div class="pabout"' +
      (brand ? ' style="--brand:' + esc(brand) + '"' : "") + ">" +
      '<button class="pabout__head" type="button" aria-expanded="' +
        !!state.aboutPlatform + '">' +
      '<span class="pabout__lbl">' +
        esc(T("platform.aboutBtn", "Über diese Plattform")) + "</span>" +
      '<i class="fa-solid fa-chevron-down pabout__chev"></i></button>' +
      '<div class="pabout__body"></div></div>');
    var body = box.querySelector(".pabout__body");
    /* Gar kein Logo mehr an diesem Baustein (Nutzerwunsch 3.8.26). Erst fiel das
       zweite Logo im Aufklapp-Bereich weg, seit dem 3.8. auch das in der
       Kopfzeile des Knopfes: der Baustein sitzt jetzt direkt unter dem großen
       Logo der Plattformseite, dieselbe Marke stand also zweimal untereinander.
       manifestEntry wird hier weiterhin für nichts anderes gebraucht - falls
       das Logo je zurückkehrt, ist es die Quelle für den Namen. */
    box.querySelector(".pabout__head").addEventListener("click", function () {
      state.aboutPlatform = !box.classList.contains("open");
      klappen(this, box, state.aboutPlatform);
    });

    if (about.text) body.appendChild(el("<p>" + esc(about.text) + "</p>"));

    // Steckbrief: für jede Plattform dieselben Zeilen, „–" wo nichts vorliegt,
    // Quellsymbol hinter jeder Angabe (siehe STECKBRIEF/steckbriefHtml oben).
    body.appendChild(el(steckbriefHtml(about)));

    var links = (about.links || []).slice();
    if (!links.length && manifestEntry.source_url)
      links.push({ label: T("platform.website", "Website"),
                   url: manifestEntry.source_url });
    // Wikipedia. Der Artikelname steht mit im Etikett, weil er nicht überall
    // gleich der Plattform heißt – Eko führt zu „SumOfUs" (Umbenennung), WeAct
    // zum Träger „Campact". Für innn.it und WeMove Europe gibt es keinen
    // deutschen Artikel; dort fehlt das Feld und damit der Link.
    /* ⚠️ Wikipedia-Adresse SPRACHABHAENGIG (8.8.2026). platInfo() liefert
       Farben und Logos sprachfrei - die Wikipedia-Adresse gehoert aber nicht
       dazu: sieben der neun Plattformen haben einen englischen Artikel, und
       wer die App auf Englisch nutzt, soll nicht auf de.wikipedia.org landen.
       Welche das sind, wurde ueber die langlinks-Schnittstelle von Wikipedia
       ermittelt, nicht geraten. Fuer OpenPetition und den Petitionsausschuss
       des Bundestages gibt es keinen englischen Artikel; dort fehlt das Feld
       im EN-Block, und `||` faellt auf die deutsche Adresse zurueck - ein
       deutscher Artikel ist besser als gar keiner.
       Der Artikelname steht mit im Etikett, weil er nicht ueberall gleich der
       Plattform heisst: Eko fuehrt im Deutschen zu "SumOfUs" (Umbenennung,
       englisch schon "Eko (organization)"), WeAct zum Traeger "Campact".
       Fuer innn.it und WeMove Europe gibt es gar keinen Artikel. */
    var wikiAdresse = platWiki(key);
    if (wikiAdresse) {
      var artikel = entschluesselt(wikiAdresse.split("/wiki/")[1] || "")
        .replace(/_/g, " ");
      links.push({ label: "Wikipedia: " + artikel, url: wikiAdresse });
    }
    if (links.length) {
      var ul = el('<div class="pabout__links"></div>');
      links.forEach(function (l) {
        if (!l || !l.url) return;
        ul.appendChild(el('<a class="pabout__link" href="' + esc(sichereUrl(l.url)) +
          '" target="_blank" rel="noopener">' + esc(l.label || l.url) +
          ' <i class="fa-solid fa-arrow-up-right-from-square"></i></a>'));
      });
      body.appendChild(ul);
    }

    // „Für Nerds": Herkunft und Offenheit der Daten plus der Quellcode der App.
    // Hieß früher „Datenlage" und stand offen da – das ist eine Randnotiz für
    // wenige, deshalb jetzt eingeklappt. <details> statt eigener Schalterlogik,
    // dasselbe Muster wie die Beschreibung in der Petitionskarte (.descacc).
    var nerdInhalt = "";
    var offenheitSatz = platOpennessNote(key, manifestEntry.openness_note);
    if (offenheitSatz)
      nerdInhalt += '<div class="pabout__open ' +
        ampClass(manifestEntry.openness) + '">' +
        esc(offenheitSatz) + "</div>";
    /* Zweiter Block: bei Ampel 5 ein Lob, sonst die konkrete Sperre, die
       fallen müsste. Die Überschrift wechselt mit der Ampelstufe — „Was
       vorbildlich ist" über einer Mängelliste wäre Hohn, „Was helfen würde"
       über einer vorbildlichen Plattform eine Unterstellung. */
    var wunschSatz = platOpennessWunsch(key, manifestEntry.openness_wunsch);
    if (wunschSatz)
      nerdInhalt += '<div class="nerd__row"><b>' +
        esc(manifestEntry.openness >= 5
              ? T("platform.opennessGood", "Was vorbildlich ist")
              : T("platform.opennessWish", "Was helfen würde")) + "</b> " +
        esc(wunschSatz) + "</div>";
    if (manifestEntry.source_url)
      nerdInhalt += '<div class="nerd__row"><b>' +
        esc(T("platform.dataSource", "Quelle der Daten")) + "</b> " +
        '<a href="' + esc(sichereUrl(manifestEntry.source_url)) + '" target="_blank" ' +
        'rel="noopener">' + esc(manifestEntry.source_url) + "</a></div>";
    nerdInhalt += '<div class="nerd__row"><b>' +
      esc(T("platform.appSource", "Quellcode dieser App")) + "</b> " +
      '<a href="' + esc(GITHUB_URL) + '" target="_blank" rel="noopener">' +
      esc(GITHUB_URL.replace(/^https:\/\//, "")) +
      ' <i class="fa-solid fa-arrow-up-right-from-square"></i></a></div>';
    // Der Hinweis „nicht bekannt" muss VOR dem Nerd-Bereich entschieden werden:
    // den gibt es immer (Quellcode-Link), sonst käme er nie zum Zug.
    if (!body.childNodes.length) {
      body.appendChild(el("<p>" + esc(T("platform.unknown", "nicht bekannt")) +
        "</p>"));
    }
    body.appendChild(el('<details class="nerd"><summary class="nerd__sum">' +
      '<span><i class="fa-solid fa-flask"></i> ' +
      esc(T("platform.nerds", "Für Nerds")) + "</span>" +
      '<i class="fa-solid fa-chevron-down nerd__chev"></i></summary>' +
      '<div class="nerd__body">' + nerdInhalt + "</div></details>"));
    return box;
  }

  function renderPlatformDetail(key) {
    content.innerHTML = "";
    /* Favoriten-Stern auch hier, nicht nur in den Einstellungen: wer eine
       Plattform gerade durchsieht, entscheidet genau dann, ob sie oben in der
       Übersicht stehen soll. Gleiche Mechanik wie dort (state.favorites +
       saveFavorites), nur an einer zweiten Stelle bedienbar. */
    /* Marke oben auf der Seite: das Logo steht in der eigenen Farbe der
       Plattform, damit auf einen Blick klar ist, wo man gelandet ist. Der Name
       steht seit 3.8.26 daneben (Nutzerwunsch) — Logo linksbündig, Name
       rechtsbündig. Das ist die einzige Marke der App, die ihren Namen
       AUSGESCHRIEBEN daneben trägt; in den Listen steht er stattdessen im
       Text und das Logo dahinter.
       Damit steht der Name zweimal auf der Seite, denn der Seitentitel über dem
       Inhalt nennt ihn auch. syncPageTitle() blendet den Seitentitel aus, wenn
       er wörtlich mit einer Überschrift im Inhalt übereinstimmt — .phead__name
       ist dort mit aufgenommen. */
    var phead = el('<div class="phead">' + platLogo(key, platformName(key)) +
      '<div class="phead__name" aria-hidden="true">' + esc(platformName(key)) +
      "</div></div>");
    /* Reihenfolge seit 3.8.26 (Nutzerwunsch): Zurück-Zeile mit Favoritenstern
       und Archiv-Knopf · Marke · „Über diese Plattform". Die Bausteine werden
       deshalb HIER gebaut, aber erst weiter unten eingehängt — die Zurück-Zeile
       braucht ihre Ereignis-Zuhörer vorher. */
    var aboutBox = platformAbout(key);
    var head = el('<div class="subhead">' +
      '<button class="backbtn"><i class="fa-solid fa-chevron-left"></i> ' +
        esc(T("nav.allPlatforms", "Alle Plattformen")) + "</button>" +
      '<span class="subhead__r">' +
        '<button class="favbtn favbtn--head' + (isFav(key) ? " on" : "") +
          '" type="button"><i class="' + (isFav(key) ? "fa-solid" : "fa-regular") +
          ' fa-star"></i></button>' +
        '<a class="archlink" href="#"><i class="fa-solid fa-box-archive"></i> ' +
          esc(T("nav.toArchive", "Zum Archiv")) + "</a></span></div>");
    head.querySelector(".backbtn").addEventListener("click", function () {
      state.platform = null;
      state.catFilter = null; state.tagFilter = null;
      state.sort = null; state.gapFilter = null; render();
    });
    var favBtn = head.querySelector(".favbtn");
    favBtn.setAttribute("aria-pressed", isFav(key) ? "true" : "false");
    favBtn.setAttribute("aria-label",
      T("platform.favAria", "Plattform als Favorit merken"));
    favBtn.addEventListener("click", function () {
      if (isFav(key)) state.favorites["delete"](key);
      else state.favorites.add(key);
      saveFavorites();
      var jetzt = isFav(key);
      favBtn.classList.toggle("on", jetzt);
      favBtn.setAttribute("aria-pressed", jetzt ? "true" : "false");
      favBtn.querySelector("i").className =
        (jetzt ? "fa-solid" : "fa-regular") + " fa-star";
    });
    head.querySelector(".archlink").addEventListener("click", function (e) {
      e.preventDefault();
      var a = document.getElementById("pet-archiv");
      if (a) a.scrollIntoView({ behavior: "smooth", block: "start" });
    });
    content.appendChild(head);
    content.appendChild(phead);
    var pMeta = ((state.manifest && state.manifest.platforms) || [])
      .filter(function (p) { return p.key === key; })[0] || {};
    var standText = platStand(pMeta);
    if (standText)
      content.appendChild(el('<p class="count-note pstand">' + esc(standText) + "</p>"));
    content.appendChild(aboutBox);

    /* NUR MAGAZIN: Aufmacher-Slider der Plattform (siehe mzHero) —
       die fünf neuesten laufenden Petitionen MIT Bild, groß über der
       Liste; Antippen springt zur Karte und klappt sie auf. Kasten
       reserviert die Höhe sofort (CLS); Plattformen ohne Bilder
       (Bundestag, Europarl) bekommen schlicht keinen Slider. listWrap
       ist als var gehoben und beim Eintreffen der Daten längst gesetzt. */
    var mzDetailBox = null;
    if (state.prefs.layout === "magazin" && state.online) {
      mzDetailBox = el('<div class="mz-herobox mz-herobox--ph"></div>');
      content.appendChild(mzDetailBox);
      loadPlatformData(key).then(function (arr) {
       var gezeigt = null;                 // Adressen der jetzigen Folien
       var zeichneHero = function () {
        var fremd = landFilter(key);
        var mitBild = arr.filter(function (r) {
          return mzSliderKandidat(r) && !fremd(r); });
        mitBild.sort(function (a, b) {
          return String(b.start_date || "")
            .localeCompare(String(a.start_date || ""));
        });
        mitBild = mitBild.slice(0, 5);
        var adressen = mitBild.map(function (r) { return r.url; }).join("\n");
        if (adressen === gezeigt) return;
        gezeigt = adressen;
        /* Wer beim dritten Bild steht, soll dort bleiben. */
        var alt = mzDetailBox.querySelector(".mz-hero__scroll");
        var stand = alt ? alt.scrollLeft : 0;
        mzDetailBox.innerHTML = "";
        var hero = mzHero(mitBild.map(function (r) {
          return {
            image_url: r.image_url, title: r.title,
            chip: katText(r) || platformName(key),
            meta: (typeof r.signatures === "number")
              ? fill(T("platform.signatures", "{n} Unterschriften"),
                     { n: nf.format(r.signatures) }) : "",
            /* Auch hier über openPetitionInApp statt über eine eigene
               DOM-Suche (Nutzerbefund 7.8.26): die Suche in listWrap
               fand nichts, sobald die Petition hinter dem
               LIST_MAX-Deckel oder in einem zugeklappten Abschnitt lag —
               dann geschah entweder nichts oder man landete an falscher
               Stelle. state.openPetitionUrl kann all das. */
            onTap: function () { openPetitionInApp(key, r.url); }
          };
        }));
        /* Leer statt entfernt: wird eine Markierung zurückgenommen, kommt
           die Petition wieder. */
        mzDetailBox.style.display = hero ? "" : "none";
        if (!hero) return;
        mzDetailBox.classList.remove("mz-herobox--ph");
        /* Überschrift „Neuste" ÜBER dem Slider (8.8.2026, Nutzerwunsch
           „der slider soll auch eine überschrift bekommen") — dieselbe
           Bauform wie auf der Startseite, wo mz-sechead über dem Slider
           „Im Trend" steht. Der Text sitzt in texts.js unter
           platform.heroTitle und passt zur Sortierung dieses Sliders:
           oben mitBild.sort() ordnet nach start_date absteigend.
           Reihenfolge beachten: erst die Überschrift anhängen, dann den
           Slider, sonst steht sie darunter. */
        mzDetailBox.appendChild(el('<h2 class="mz-sechead">' +
          esc(T("platform.heroTitle", "Neuste")) + "</h2>"));
        mzDetailBox.appendChild(hero);
        if (stand) hero.querySelector(".mz-hero__scroll").scrollLeft = stand;
        /* Ohne Zwischentitel „Alle Petitionen" (Nutzerwunsch 7.8.26):
           die Zählzeile darunter sagt dasselbe genauer. */
       };
       zeichneHero();
       var box = mzDetailBox;
       /* Eine verspätet geladene Seite, die niemand mehr sieht, darf der
          sichtbaren das Nachführen nicht wegnehmen. */
       if (document.contains(box)) mzNachfuehren = function () {
         if (document.contains(box)) zeichneHero(); else mzNachfuehren = null;
       };
      }, function () { if (mzDetailBox) mzDetailBox.remove(); });
    }

    if (!LS.getItem("swipeHintDismissed")) {
      var hint = el('<div class="swipe-hint">' +
        '<h3 class="hint-title">' +
        esc(T("petition.swipeHintTitle", "Petitionen wischen")) + "</h3>" +
        "<p>" + T("petition.swipeHintHtml",
          "Wische eine Petition nach <b>rechts</b>, um sie als " +
          "„unterschrieben\" zu markieren. <span class=\"hint-note\">" +
          "<b>Wichtig:</b> Sie wird dadurch <u>nicht</u> automatisch " +
          "unterschrieben – das musst du selbst auf der jeweiligen Plattform " +
          "tun.</span> Nach <b>links</b> wischen archiviert die Petition.") +
        "</p>" +
        '<button class="hint-dismiss" type="button">' +
        '<i class="fa-solid fa-check"></i> ' +
        esc(T("petition.hintDismiss",
              "Verstanden, zukünftig nicht mehr anzeigen")) +
        "</button></div>");
      hint.querySelector(".hint-dismiss").addEventListener("click", function () {
        merken("swipeHintDismissed", "1"); hint.remove();
      });
      content.appendChild(hint);
    }

    /* Lupenknopf wie bei der Hauptsuche (Nutzerwunsch 3.8.26). Die Liste
       filtert weiterhin bei jedem Tastendruck — der Knopf ist für alle, die
       eine Suche abschließen wollen; er schließt auf dem Telefon die Tastatur.
       Ohne preventDefault würde das Formular die Seite neu laden und die App
       von vorn starten. */
    var searchForm = el('<form class="searchrow" role="search"></form>');
    var searchBox = el('<input class="search" type="search" placeholder="' +
      esc(T("tools.searchPlatform", "In dieser Plattform suchen …")) +
      '" value="' + esc(state.search) + '">');
    searchForm.appendChild(searchBox);
    searchForm.appendChild(el('<button class="searchrow__btn" type="submit" ' +
      'aria-label="' + esc(T("msg.search", "Suchen")) +
      '"><i class="fa-solid fa-magnifying-glass" ' +
      'aria-hidden="true"></i></button>'));
    /* Vorschläge aus DIESER Plattform. Anders als auf der Hauptseite muss
       nichts nachgeladen werden — die Liste steht schon im Speicher, sonst
       gäbe es diese Seite nicht. */
    var acPlat = attachAutocomplete(searchBox, function (q) {
      return sucheVorschlaege(q, [key]);
    });
    searchForm.addEventListener("submit", function (e) {
      e.preventDefault(); acPlat.close(); searchBox.blur();
    });
    content.appendChild(searchForm);

    // Ausklapper direkt unter der Suche: Sortierung und die Kategorien DIESER
    // Plattform. Zugeklappt, weil er sonst die Liste nach unten drückt.
    var tools = el('<details class="ptools">' +
      '<summary class="ptools__sum">' +
        '<span class="ptools__lbl"><i class="fa-solid fa-sliders"></i> ' +
        esc(T("tools.title", "Sortieren und filtern")) + "</span>" +
        '<span class="ptools__state"></span>' +
        '<i class="fa-solid fa-chevron-down ptools__chev"></i></summary>' +
      '<div class="ptools__body"></div></details>');
    content.appendChild(tools);
    var toolsBuilt = false;

    /* ---- Abkürzung zu den Neuzugängen (Nutzerwunsch 29.8.2026) ------------
       Ein Knopf, der die Sortierung auf „Datum, neueste zuerst" stellt —
       dieselbe Wirkung wie der Chip im Ausklapper, nur ohne ihn aufklappen
       zu müssen.

       ⚠️ Bewusst NICHT als „zeigt dir die N neuen" beschriftet: `new` zählt,
       was der letzte Lauf ENTDECKT hat, sortiert wird aber nach start_date.
       Ein Nachtrag (--backfill beim Bundestag) bringt alte Petitionen neu
       herein, die danach weit unten stehen. Der Knopf nennt die Zahl deshalb
       als ANLASS und die Sortierung als WIRKUNG, getrennt durch den
       Mittelpunkt — er verspricht keine Auswahl, die er nicht trifft.

       ⚠️⚠️ Bedingung ist die FRISCHE der Startdaten, nicht ihre Menge. Am
       29.8.2026 an den ausgelieferten Daten gemessen:

         changeorg_en  298 neu  100 %   jüngstes 2026-08-27   trägt
         changeorg       8 neu  100 %   jüngstes 2026-08-29   trägt
         innnit          2 neu  100 %   jüngstes 2026-08-29   trägt
         openpetition   12 neu   57 %   jüngstes 2026-05-01   trägt NICHT
         weact           3 neu  0,1 %   jüngstes 2026-05-10   trägt NICHT

       Die naheliegende Regel „die Mehrheit muss ein Datum haben" stand hier
       zuerst und war falsch: sie fängt WeAct (0,1 %), lässt aber
       openPetition durch — dessen Startdaten enden vier Monate vor dem
       Scrape-Zeitpunkt. In beiden Fällen hängt sortRows() die undatierten
       Sätze ans ENDE. Der Knopf schöbe die Neuzugänge dort also nach unten
       statt nach oben und täte das Gegenteil seiner Beschriftung.

       Die Chips im Ausklapper dürfen die Sortierung trotzdem anbieten — sie
       stehen neben der Lückenmeldung („Bei 1905 Petitionen fehlt das
       Startdatum"). Ein herausgestellter Knopf ohne diesen Beipackzettel
       darf es nicht.

       ⚠️ Verglichen wird auf TAGESEBENE (die ersten zehn Zeichen). Die
       Zeitstempel tragen gemischte Zonen (+02:00 im Bestand, +00:00 aus der
       CI); als ganze Zeichenketten verglichen käme die falsche Reihenfolge
       heraus. Gegen ein 14-Tage-Fenster ist ein Zonenversatz von höchstens
       einem Tag ohne Belang.
       ⚠️ Bezugspunkt ist generated_at DIESER Plattform, nicht die Uhr des
       Geräts: sonst verlöre ein lange offline genutztes Gerät den Knopf,
       obwohl seine Daten in sich stimmig sind.
       Die Entscheidung fällt erst in buildTools(), wo die Daten vorliegen. */
    var neuN = pMeta["new"] || 0;
    var neuBtn = null;
    if (neuN > 0) {
      neuBtn = el('<button class="newsort" type="button" hidden aria-label="' +
        esc(T("tools.newSortAria",
              "Nach Startdatum sortieren, neueste zuerst")) + '">' +
        '<i class="fa-solid fa-arrow-up" aria-hidden="true"></i> ' +
        esc(fill(T(neuN === 1 ? "tools.newSortOne" : "tools.newSortMany",
                   neuN === 1 ? "1 neue Petition · neueste zuerst"
                              : "{n} neue Petitionen · neueste zuerst"),
                 { n: nf.format(neuN) })) + "</button>");
      content.appendChild(neuBtn);
    }
    // Filter (Kategorie/Schlagwort) liegen im State, damit sie eine plattform-
    // übergreifende Suche + Zurück-Navigation überstehen.
    var filterBar = el('<div class="filterbar" style="display:none"></div>');
    content.appendChild(filterBar);
    var note = el('<div class="count-note" role="status">' +
      esc(T("msg.loadingShort", "Lade …")) + "</div>");
    content.appendChild(note);
    var listWrap = el('<div id="petlist"></div>');
    content.appendChild(listWrap);

    // Sortierung. Sätze OHNE den jeweiligen Wert wandern immer ans Ende – bei
    // WeAct fehlt das Startdatum durchgehend, bei Europarl die Unterschriften-
    // zahl, bei openPetition liegt das Datum nur für gut die Hälfte vor. Sie
    // vorne einzusortieren würde eine Ordnung vortäuschen, die es nicht gibt.
    // Startdaten sind ISO-Zeichenketten, deshalb genügt der Textvergleich.
    function sortRows(list) {
      var s = state.sort;
      if (!s) return list;
      var out = list.slice();
      if (s === "neu" || s === "alt") {
        out.sort(function (a, b) {
          var da = a.start_date || "", db = b.start_date || "";
          if (!da && !db) return 0;
          if (!da) return 1;
          if (!db) return -1;
          if (da === db) return 0;
          return (s === "neu") === (da > db) ? -1 : 1;
        });
      } else {
        out.sort(function (a, b) {
          var sa = typeof a.signatures === "number" ? a.signatures : null;
          var sb = typeof b.signatures === "number" ? b.signatures : null;
          if (sa === null && sb === null) return 0;
          if (sa === null) return 1;
          if (sb === null) return -1;
          return s === "viel" ? sb - sa : sa - sb;
        });
      }
      return out;
    }

    // Inhalt des Ausklappers. Wird einmal gebaut, sobald die Daten da sind:
    // welche Sortierungen überhaupt Sinn ergeben und welche Kategorien es gibt,
    // steht erst dann fest.
    function buildTools(arr) {
      var tbody = tools.querySelector(".ptools__body");
      var mitDatum = arr.filter(function (r) { return !!r.start_date; }).length;
      var mitZahl = arr.filter(function (r) {
        return typeof r.signatures === "number"; }).length;
      /* Der Neuzugangs-Knopf lebt außerhalb dieses Ausklappers. Seine
         Bedingung ist strenger als die der Datums-Chips (siehe oben): die
         Startdaten müssen AKTUELL sein, sonst verspricht er eine Ordnung,
         die die Daten nicht hergeben. buildTools() läuft genau einmal. */
      var neuestesDatum = "";
      arr.forEach(function (r) {
        var d = r.start_date ? String(r.start_date).slice(0, 10) : "";
        if (d > neuestesDatum) neuestesDatum = d;
      });
      var bezug = Date.parse(pMeta.generated_at || "") || Date.now();
      var frischGrenze = new Date(bezug - 14 * 864e5).toISOString().slice(0, 10);
      if (neuBtn) {
        if (neuestesDatum && neuestesDatum >= frischGrenze) {
          neuBtn.hidden = false;
          neuBtn.addEventListener("click", function () {
            state.sort = "neu";
            draw(arr); window.scrollTo(0, 0);
          });
        } else neuBtn.remove();
      }
      /* [Wert, Beschriftung, Icon HINTER der Beschriftung, Vorlesetext].
         Seit 3.8.26 (Nutzerwunsch) tragen beide Paare dieselbe Beschriftung und
         unterscheiden sich allein durch den Pfeil: „Datum ↑/↓" und
         „Unterschriften ↑/↓". Der Pfeil zeigt in beiden Paaren dasselbe an —
         nach OBEN heißt „das Größte zuerst": das neueste Datum, die meisten
         Unterschriften. Weil jede Beschriftung damit doppelt vorkommt, braucht
         jeder Chip ein aria-label; ein Screenreader läse sonst zweimal
         dasselbe Wort, der Pfeil ist für ihn nicht da.
         Gerade Pfeile statt der 45°-Trendpfeile von vorhin (Nutzerwunsch
         3.8.26); fa-arrow-up/-down liegen im lokalen FontAwesome-Bündel
         (nachgesehen). */
      var opts = [["", T("tools.sortDefault", "Standard"), "", ""]];
      if (mitDatum) opts.push(
        ["neu", T("tools.date", "Datum"), "fa-arrow-up",
         T("tools.newestFirst", "Neueste zuerst")],
        ["alt", T("tools.date", "Datum"), "fa-arrow-down",
         T("tools.oldestFirst", "Älteste zuerst")]);
      if (mitZahl) opts.push(
        ["viel", T("tools.signatures", "Unterschriften"), "fa-arrow-up",
         T("tools.mostFirst", "Meiste Unterschriften zuerst")],
        ["wenig", T("tools.signatures", "Unterschriften"), "fa-arrow-down",
         T("tools.fewestFirst", "Wenigste Unterschriften zuerst")]);
      var h = '<div class="ptools__grp"><span class="ptools__h">' +
        esc(T("tools.sortHeading", "Sortierung")) + "</span>" +
        '<div class="chiprow">' + opts.map(function (o) {
          return '<button class="chip" type="button" data-sort="' + o[0] + '"' +
            (o[3] ? ' aria-label="' + esc(o[3]) + '"' : "") + ">" + esc(o[1]) +
            (o[2] ? ' <i class="fa-solid ' + o[2] + '" aria-hidden="true"></i>'
                  : "") + "</button>";
        }).join("") + "</div>";
      // Ehrlich benennen, wenn die Sortierung nur einen Teil erfassen kann.
      var luecken = [];
      /* „stehen am Ende" gilt NUR bei aktiver Sortierung – sortRows() schiebt
         leere Werte ans Ende, die Standardreihenfolge lässt sie, wo sie sind.
         Vorher stand der Satz unbedingt da und behauptete damit eine Ordnung,
         die ohne Sortierung gar nicht besteht. */
      /* Ein GANZER Satz je Sprache statt der früheren Verkettung aus fünf
         Stücken: „steht sie"/„stehen sie" mitten im Satz ist ein deutsches
         Problem, das andere Sprachen an anderer Stelle haben. */
      function fehlt(n, was, feld) {
        return { text: fill(T(n === 1 ? "tools.gapOne" : "tools.gapMany",
                              n === 1
                                ? "Bei {n} Petition fehlt {was} – beim " +
                                  "Sortieren steht sie am Ende."
                                : "Bei {n} Petitionen fehlt {was} – beim " +
                                  "Sortieren stehen sie am Ende."),
                            { n: nf.format(n), was: was }),
                 feld: feld, anzahl: n };
      }
      if (mitDatum && mitDatum < arr.length)
        luecken.push(fehlt(arr.length - mitDatum,
          T("tools.gapStartDate", "das Startdatum"), "start_date"));
      if (mitZahl && mitZahl < arr.length)
        luecken.push(fehlt(arr.length - mitZahl,
          T("tools.gapSignatures", "die Unterschriftenzahl"), "signatures"));
      if (!mitDatum)
        luecken.push({ text: T("tools.noStartDates",
          "Diese Plattform liefert keine Startdaten.") });
      if (!mitZahl)
        luecken.push({ text: T("tools.noCounts",
          "Diese Plattform liefert keine Unterschriftenzahlen.") });
      /* Die Meldung lässt sich ausblenden („Infos deaktivieren", Nutzerwunsch
         7.8.2026) und kommt über „Hilfe-Hinweise zurücksetzen" wieder — der
         Schlüssel steht dafür in HINT_KEYS, das deckt Zurücksetzen, Sicherung
         und „alles löschen" in einem ab. */
      if (luecken.length && !LS.getItem("toolNoteDismissed")) {
        /* Je Lücke eine eigene ZEILE mit der Aktion rechts daneben. Vorher
           waren es Inline-Spans in einem gemeinsamen Textblock: die Sätze
           liefen ineinander, und der Knopf rutschte auf eine eigene Zeile,
           sobald der Text umbrach (Nutzerbefund 7.8.2026). */
        h += '<div class="ptools__note">' +
             '<i class="fa-solid fa-circle-info ptools__noteicon"></i>' +
             '<div class="ptools__notebody">' +
             luecken.map(function (l) {
               var aktiv = l.feld && state.gapFilter === l.feld;
               return '<div class="ptools__notezeile">' +
                 '<span class="ptools__notetext">' + esc(l.text) + "</span>" +
                 (l.feld
                   ? '<button class="gapbtn' + (aktiv ? " on" : "") +
                     '" type="button" data-luecke="' + esc(l.feld) + '">' +
                     '<i class="fa-solid ' +
                     (aktiv ? "fa-arrow-rotate-left" : "fa-filter") + '"></i> ' +
                     esc(aktiv ? T("tools.showAll", "Alle zeigen")
                               : T("tools.showOnlyThese", "Nur diese zeigen")) +
                     "</button>"
                   : "") +
                 "</div>";
             }).join("") +
             '<button class="ptools__noteoff" type="button">' +
             esc(T("tools.notesOff", "Infos deaktivieren")) + "</button>" +
             "</div></div>";
      }
      h += "</div>";

      /* Kategorien dieser Plattform, häufigste zuerst.
         ⚠️ Gezählt und gefiltert wird über den ROHWERT (data-cat unten,
         state.catFilter), beschriftet wird übersetzt. `katLabel` sammelt die
         Beschriftung beim ersten Datensatz ein, der diese Kategorie trägt —
         eine eigene Übersetzungstabelle wäre hier falsch: es gibt 953
         verschiedene Kategorien, 859 davon amtliche Sachgebiete des
         Bundestags („Straßenverkehrs-Ordnung"), und die sind Eigennamen. */
      var zaehler = {}, katLabel = {};
      arr.forEach(function (r) {
        if (!r.category) return;
        zaehler[r.category] = (zaehler[r.category] || 0) + 1;
        if (!katLabel[r.category]) katLabel[r.category] = katText(r);
      });
      // Sortiert wird nach der ANGEZEIGTEN Beschriftung, sonst stünde die
      // Liste in der englischen Oberfläche in deutscher Reihenfolge.
      var kats = Object.keys(zaehler).sort(function (a, b) {
        return zaehler[b] - zaehler[a] ||
          String(katLabel[a] || a).localeCompare(String(katLabel[b] || b)); });
      if (kats.length) {
        h += '<div class="ptools__grp"><span class="ptools__h">' +
          '<i class="fa-solid fa-tag"></i> ' +
          esc(fill(T("tools.categories", "Kategorien ({n})"),
                   { n: kats.length })) +
          '</span><div class="chiprow">' +
          '<button class="chip" type="button" data-cat="">' +
          esc(T("tools.catAll", "Alle")) + "</button>" +
          kats.map(function (c) {
            return '<button class="chip" type="button" data-cat="' + esc(c) +
              '">' + esc(katLabel[c] || c) + '<span class="chip__n">' +
              nf.format(zaehler[c]) + "</span></button>";
          }).join("") + "</div></div>";
      }
      tbody.innerHTML = h;
      tbody.querySelectorAll("[data-sort]").forEach(function (b) {
        b.addEventListener("click", function () {
          state.sort = b.dataset.sort || null;
          draw(arr); window.scrollTo(0, 0);
        });
      });
      tbody.querySelectorAll("[data-cat]").forEach(function (b) {
        b.addEventListener("click", function () {
          state.catFilter = b.dataset.cat || null;
          if (state.catFilter) state.tagFilter = null;
          draw(arr); window.scrollTo(0, 0);
        });
      });
      /* Je Lücke ein Filter statt der früheren Sprungmarke. Er schaltet um:
         nochmal darauf tippen zeigt wieder alles. buildTools läuft nur EINMAL
         (toolsBuilt), deshalb baut der Klick den Ausklapper neu — sonst
         behielte der Knopf seine alte Beschriftung. */
      tbody.querySelectorAll(".gapbtn").forEach(function (b) {
        b.addEventListener("click", function () {
          var feld = b.dataset.luecke;
          state.gapFilter = state.gapFilter === feld ? null : feld;
          toolsBuilt = false;                    // Beschriftung neu setzen
          draw(arr);
          window.scrollTo(0, 0);
        });
      });
      var aus = tbody.querySelector(".ptools__noteoff");
      if (aus) aus.addEventListener("click", function () {
        merken("toolNoteDismissed", "1");
        /* Einen aktiven Lücken-Filter mit auflösen: sonst bliebe die Liste
           gefiltert, und der Hinweis, der das erklärt, wäre gerade weg. */
        state.gapFilter = null;
        toolsBuilt = false;
        draw(arr);
      });
    }

    // Zeigt am zugeklappten Ausklapper, ob gerade etwas eingestellt ist.
    function markTools() {
      var namen = { neu: T("tools.newestFirst", "Neueste zuerst"),
                    alt: T("tools.oldestFirst", "Älteste zuerst"),
                    viel: T("tools.mostShort", "Meiste Unterschriften"),
                    wenig: T("tools.fewestShort", "Wenigste Unterschriften") };
      var aktiv = [];
      if (state.sort) aktiv.push(namen[state.sort]);
      if (state.catFilter) aktiv.push(katName(state.catFilter));
      // Auch der Lücken-Filter muss am ZUGEKLAPPTEN Bedienfeld ablesbar sein —
      // sonst sitzt man vor einer stark verkürzten Liste ohne sichtbaren Grund.
      if (state.gapFilter) aktiv.push(state.gapFilter === "signatures"
        ? T("tools.withoutCount", "ohne Unterschriftenzahl")
        : T("tools.withoutDate", "ohne Startdatum"));
      var st = tools.querySelector(".ptools__state");
      st.textContent = aktiv.join(" · ");
      tools.classList.toggle("is-active", aktiv.length > 0);
      tools.querySelectorAll("[data-sort]").forEach(function (b) {
        b.classList.toggle("on", (b.dataset.sort || null) === state.sort); });
      // Der Knopf zeigt mit, ob seine Sortierung gerade steht — sonst tippt
      // man ein zweites Mal und sieht nicht, dass er schon gewirkt hat.
      if (neuBtn) {
        neuBtn.classList.toggle("on", state.sort === "neu");
        neuBtn.setAttribute("aria-pressed", state.sort === "neu" ? "true" : "false");
      }
      tools.querySelectorAll("[data-cat]").forEach(function (b) {
        b.classList.toggle("on", (b.dataset.cat || null) === state.catFilter); });
    }

    var gezeigt = {}, gezeigtFilter = null;   // siehe inPortionen()
    function draw(arr) {
      if (!toolsBuilt) { buildTools(arr); toolsBuilt = true; }
      markTools();
      /* Aufmacher-Slider tritt zurück, solange gefiltert oder gesucht
         wird (Nutzerwunsch 7.8.26): wer filtert, will die Treffer sehen,
         nicht die Trend-Werbung. Er kommt zurück, sobald der Filter
         gelöst ist — deshalb nur ausblenden, nicht abbauen. */
      if (mzDetailBox) {
        var filtert = !!(state.catFilter || state.tagFilter ||
          state.gapFilter || state.search.trim());
        mzDetailBox.classList.toggle("mz-herobox--aus", filtert);
      }
      var term = state.search.trim().toLowerCase();
      var rows = sortRows(arr.filter(function (r) {
        if (state.catFilter && r.category !== state.catFilter) return false;
        if (state.tagFilter && (r.tags || []).indexOf(state.tagFilter) < 0) return false;
        /* Lücken-Filter: zeigt genau die Sätze, denen der Wert fehlt.
           Er hat den Sprungknopf „Zur ersten" abgelöst, der PRINZIPBEDINGT
           nicht greifen konnte: gesucht wurde in der gezeichneten Liste, und
           die ist auf LIST_MAX (300) gedeckelt — während die fehlenden Sätze
           per Definition ans Ende sortiert werden. Bei openPetition (1.908)
           oder Change.org (2.019) lagen sie damit immer dahinter, der Knopf
           meldete „Nicht in der angezeigten Liste" (Nutzerbefund 7.8.2026).
           Ein Filter kennt diese Grenze nicht: er verkleinert die Liste, statt
           in ihr zu suchen. */
        if (state.gapFilter === "start_date" && r.start_date) return false;
        if (state.gapFilter === "signatures" &&
            typeof r.signatures === "number") return false;
        if (!term) return true;
        return (sucheText(r) + " " + (r.category || "") + " " + katText(r) + " " +
                (r.started_by || "")).toLowerCase().indexOf(term) > -1;
      }));
      var notArch = rows.filter(function (r) { return !isArchived(r.url); });
      var online = notArch.filter(function (r) { return (r.status || "online") !== "offline"; });
      // Beendete Petitionen aus der aktiven Liste heraushalten: beim Bundestag
      // stehen ~7.800 abgelaufene gegen ~57 laufende – sonst wäre die Liste
      // praktisch nur noch Archiv.
      var laufende = online.filter(function (r) { return !isClosed(r); });
      var fremd = landFilter(key);
      var active = laufende.filter(function (r) { return !fremd(r); });
      var fremde = laufende.filter(fremd);
      var closedRows = online.filter(isClosed);
      var offline = notArch.filter(function (r) { return (r.status || "online") === "offline"; });
      var archived = rows.filter(function (r) { return isArchived(r.url); });
      /* „25 von 26" ließ offen, wo die eine geblieben ist. Die Differenz wird
         deshalb aufgeschlüsselt – jeder Grund entspricht genau einem der
         Abschnitte weiter unten, sodass man sie auch findet. */
      function zahl(n, ein, mehr) {
        return nf.format(n) + " " + (n === 1 ? ein : mehr);
      }
      var gruende = [];
      var wortBeendet = T("liste.reasonClosed", "beendet");
      var wortArchiv = T("liste.reasonArchived", "im Archiv");
      var wortOffline = T("liste.reasonOffline", "offline");
      if (fremde.length)
        gruende.push(zahl(fremde.length, T("liste.reasonLand"), T("liste.reasonLand")));
      if (closedRows.length)
        gruende.push(zahl(closedRows.length, wortBeendet, wortBeendet));
      if (archived.length)
        gruende.push(zahl(archived.length, wortArchiv, wortArchiv));
      if (offline.length)
        gruende.push(zahl(offline.length, wortOffline, wortOffline));
      note.textContent = state.gapFilter
        ? zahl(active.length,
               state.gapFilter === "signatures"
                 ? T("tools.gapCountOne", "Petition ohne Unterschriftenzahl")
                 : T("tools.gapDateOne", "Petition ohne Startdatum"),
               state.gapFilter === "signatures"
                 ? T("tools.gapCountMany", "Petitionen ohne Unterschriftenzahl")
                 : T("tools.gapDateMany", "Petitionen ohne Startdatum"))
        : state.catFilter
        ? zahl(active.length,
               T("tools.catOne", "Petition in dieser Kategorie"),
               T("tools.catMany", "Petitionen in dieser Kategorie"))
        : state.tagFilter
        ? zahl(active.length,
               T("tools.tagOne", "Petition mit diesem Schlagwort"),
               T("tools.tagMany", "Petitionen mit diesem Schlagwort"))
        : fill(T("liste.countOf", "{n} von {total} Petitionen"),
               { n: nf.format(active.length), total: nf.format(arr.length) }) +
          (gruende.length ? " (" + gruende.join(", ") + ")" : "");

      // Filter-Leiste über der Liste, wenn Kategorie ODER Schlagwort aktiv ist.
      if (state.catFilter || state.tagFilter) {
        filterBar.style.display = "";
        var flabel = state.catFilter
          ? '<i class="fa-solid fa-tag"></i> ' +
            esc(T("tools.catLabel", "Kategorie")) + ": <b>" +
            esc(katName(state.catFilter)) + "</b>"
          : '<i class="fa-solid fa-hashtag"></i> ' +
            esc(T("tools.tagLabel", "Schlagwort")) + ": <b>" +
            esc(state.tagFilter) + "</b>";
        filterBar.innerHTML = '<span class="filterbar__cat">' + flabel + "</span>" +
          '<div class="filterbar__actions">' +
          '<button class="filterbar__cross" type="button">' +
          '<i class="fa-solid fa-layer-group"></i> ' +
          esc(T("tools.crossSearch", "Plattformübergreifend suchen")) +
          "</button>" +
          '<button class="filterbar__reset" type="button">' +
          '<i class="fa-solid fa-xmark"></i> ' +
          esc(T("tools.resetFilter", "Filter zurücksetzen")) + "</button></div>";
        filterBar.querySelector(".filterbar__reset").addEventListener("click",
          function () { state.catFilter = null; state.tagFilter = null;
                        var y = window.scrollY; draw(arr); window.scrollTo(0, y); });
        filterBar.querySelector(".filterbar__cross").addEventListener("click",
          function () {
            state.cross = {
              type: state.catFilter ? "cat" : "tag",
              value: state.catFilter || state.tagFilter,
              fromPlatform: key
            };
            render();
          });
      } else { filterBar.style.display = "none"; filterBar.innerHTML = ""; }

      var ctx = {
        redraw: function () {
          var y = window.scrollY; draw(arr); window.scrollTo(0, y);
        },
        setCat: function (cat) {
          if (!cat) return; state.catFilter = cat; state.tagFilter = null;
          draw(arr); window.scrollTo(0, 0);
        },
        setTag: function (tag) {
          if (!tag) return; state.tagFilter = tag; state.catFilter = null;
          draw(arr); window.scrollTo(0, 0);
        }
      };

      listWrap.innerHTML = "";
      // Ziel-Petition (nach In-App-Navigation) nach vorne holen, damit sie
      // sicher innerhalb der ersten LIST_MAX gerendert wird.
      if (state.openPetitionUrl) {
        // Eine alte foodwatch-Schreibweise auf die im Bestand umstellen.
        if (!rows.some(function (r) { return r.url === state.openPetitionUrl; })) {
          var zielUrl = seitenUrl(state.openPetitionUrl);
          var treffer = rows.find(function (r) {
            return seitenUrl(r.url) === zielUrl; });
          if (treffer) state.openPetitionUrl = treffer.url;
        }
        var ti = active.findIndex(function (r) { return r.url === state.openPetitionUrl; });
        if (ti > 0) active.unshift(active.splice(ti, 1)[0]);
      }
      var filterJetzt = [state.sort, state.catFilter, state.tagFilter,
                         state.gapFilter, term].join("|");
      if (filterJetzt !== gezeigtFilter) { gezeigt = {}; gezeigtFilter = filterJetzt; }
      function karte(r) { return petCard(r, ctx, key); }
      // Eigener Kasten, damit „Weitere" vor den Abschnitten darunter bleibt.
      var laufend = el('<div class="petlist"></div>');
      listWrap.appendChild(laufend);
      inPortionen(laufend, active, LIST_MAX, gezeigt, "laufend", karte);

      // Bottom-Akkordion (Beendet, Archiv, Offline) – jeweils klappbar.
      // Der Inhalt entsteht ERST beim Aufklappen und ist wie die Hauptliste
      // gedeckelt: eifrig gerendert stünden allein beim Bundestag 7.845
      // beendete Karten dauerhaft im DOM, obwohl das Akkordion zu ist.
      function bottomSection(id, icon, label, items, stateKey, empty) {
        /* Liegt die Ziel-Petition in DIESEM Abschnitt, muss er aufgeklappt und
           gefüllt werden. Sonst sucht der Sprung weiter unten in einem leeren
           Akkordion, löscht die Absicht und die Navigation endet stumm auf der
           Plattformübersicht. Genau das passierte bei unterschriebenen
           Petitionen: die sind häufig längst beendet, liegen also unter
           „Beendet" und nie in der aktiven Liste. */
        var zielHier = false;
        if (state.openPetitionUrl) {
          var zi = items.findIndex(function (r) {
            return r.url === state.openPetitionUrl; });
          if (zi >= 0) {
            zielHier = true;
            // Nach vorne holen, damit sie innerhalb der ersten LIST_MAX landet.
            if (zi > 0) items.unshift(items.splice(zi, 1)[0]);
          }
        }
        if (zielHier) state[stateKey] = true;   // bleibt bei Filterwechsel offen
        var open = state[stateKey] || zielHier;
        var sec = el('<section class="accordion langgroup bottomacc' +
          (open ? " open" : "") + '" id="' + id + '"></section>');
        var hd = el('<button class="acc-head" type="button" aria-expanded="' +
          open + '"><span class="acc-title">' +
          '<i class="fa-solid ' + icon + '"></i> ' + label +
          '<span class="acc-count">' + nf.format(items.length) + "</span></span>" +
          '<i class="fa-solid fa-chevron-down acc-chev"></i></button>');
        var bd = el('<div class="acc-body"></div>');
        var gefuellt = false;
        function fuellen() {
          if (gefuellt) return;
          gefuellt = true;
          if (!items.length) {
            bd.appendChild(el('<div class="count-note" style="margin:6px 2px">' +
              empty + "</div>"));
            return;
          }
          inPortionen(bd, items, LIST_MAX, gezeigt, id, karte);
        }
        hd.addEventListener("click", function () {
          var o = !sec.classList.contains("open");
          klappen(hd, sec, o); state[stateKey] = o;
          if (o) fuellen();
        });
        if (open) fuellen();
        sec.appendChild(hd); sec.appendChild(bd);
        listWrap.appendChild(sec);
      }
      if (fremde.length)
        bottomSection("pet-land", "fa-earth-europe", esc(T("bottom.land")),
                      fremde, "landOpen", "");
      // Nur zeigen, wo die Quelle beendete Petitionen kennt (bisher Bundestag).
      if (closedRows.length)
        bottomSection("pet-beendet", "fa-flag-checkered",
          esc(T("bottom.closed", "Beendet")), closedRows, "closedOpen",
          esc(T("bottom.closedEmpty", "Keine beendeten Petitionen.")));
      bottomSection("pet-archiv", "fa-box-archive",
        esc(T("bottom.archive", "Archiv")), archived, "archiveOpen",
        esc(T("bottom.archiveEmpty",
              "Noch nichts archiviert. Wische eine Petition nach links.")));
      bottomSection("pet-offline", "fa-circle-xmark",
        esc(T("bottom.offline", "Offline")), offline, "offlineOpen",
        esc(T("bottom.offlineEmpty", "Keine Offline-Petitionen.")));

      /* Nach Navigation aus „Ähnliche Petitionen" oder aus den unterschriebenen
         Petitionen: Ziel aufklappen + hinscrollen. Die Abfrage umfasst auch die
         unteren Akkordeons, weil deren Abschnitte in listWrap hängen — sie
         greift dort aber nur, wenn der Abschnitt vorher gefüllt wurde (siehe
         zielHier in bottomSection). */
      if (state.openPetitionUrl) {
        var target = state.openPetitionUrl; state.openPetitionUrl = null;
        var pets = listWrap.querySelectorAll(".pet");
        var gefunden = false;
        for (var pi = 0; pi < pets.length; pi++) {
          if (pets[pi].dataset.url === target) {
            gefunden = true;
            var petEl = pets[pi];
            if (!petEl.classList.contains("open"))
              petEl.querySelector(".pet__head").click();
            petEl.querySelector(".pet__toggle").focus({ preventScroll: true });
            (function (elm) {
              /* Oberkante statt Mitte – siehe scrollToTop(): die Karte ist
                 gerade eben aufgeklappt und damit um ein Vielfaches höher als
                 das Bild. */
              setTimeout(function () { scrollToTop(elm); }, 80);
            })(petEl);
            break;
          }
        }
        /* Nichts gefunden heißt: die Petition steht nicht mehr in den Daten
           dieser Plattform — etwa weil ihr Slug gewechselt hat. Das muss man
           sehen; ein Klick ohne jede Wirkung ist als Fehler nicht erkennbar. */
        if (!gefunden)
          listWrap.insertBefore(el('<div class="count-note">' +
            esc(T("petition.notInData",
                  "Diese Petition steht nicht mehr in den Daten dieser " +
                  "Plattform. Vermutlich hat sich ihre Adresse geändert.")) +
            "</div>"), listWrap.firstChild);
      }
    }

    var filtern = entprellt(function () {
      if (document.contains(searchBox) && state.dataCache[key])
        draw(state.dataCache[key]);
    });
    searchBox.addEventListener("input", function () {
      state.search = searchBox.value; filtern();
    });

    loadPlatformData(key).then(draw).catch(function () {
      note.textContent = T("msg.loadErrorShort",
                           "Daten konnten nicht geladen werden.");
    });
  }

  // ---- Rendering: Einstellungen ---------------------------------------------
  function ensureSet() {   // Default (null = alle) in echte Menge wandeln
    if (state.enabled === null)
      state.enabled = new Set(livePlatforms().map(function (x) { return x.key; }));
    return state.enabled;
  }

  // Abschnitts-Überschrift für die Einstellungs-Liste.
  function setSection(label) {
    return el('<h2 class="sect">' + esc(label) + "</h2>");
  }

  /* Beschriftung mit Info-Symbol, Erklärtext erst auf Antippen (12.8.2026).
     Gedacht für LANGE Erklärungen: die zum Layout nahm drei Zeilen ein und
     schob die Farbwahl aus dem Bild. Kurze Hinweise („Automatisch folgt der
     Einstellung deines Geräts") bleiben bewusst sichtbar — ein Symbol, hinter
     dem ein Halbsatz steckt, ist mehr Arbeit als Ersparnis.

     ⚠️ Antippen, nicht Überfahren: `title` bzw. :hover gibt es auf dem Telefon
     nicht, und die App ist zuerst eine Telefon-App.

     Liefert Beschriftung und Text GETRENNT zurück, weil der Text unter das
     Bedienelement gehört und nicht zwischen Beschriftung und Schalter — die
     Lesefolge Beschriftung → Schalter → Erklärung bleibt so, wie sie war. */
  function lblMitInfo(label, text) {
    var lbl = el('<div class="srow__lbl lblinfo"><span>' + esc(label) + "</span></div>");
    var knopf = el('<button class="lblinfo__b" type="button" aria-expanded="false"' +
      ' aria-label="' + esc(T("settings.infoShow", "Erklärung anzeigen")) + '">' +
      '<i class="fa-solid fa-circle-info"></i></button>');
    var note = el('<div class="srow__note lblinfo__t">' + esc(text) + "</div>");
    knopf.addEventListener("click", function () {
      var auf = !note.classList.contains("open");
      note.classList.toggle("open", auf);
      knopf.classList.toggle("on", auf);
      knopf.setAttribute("aria-expanded", auf ? "true" : "false");
    });
    lbl.appendChild(knopf);
    return { lbl: lbl, note: note };
  }

  /* Schalterleiste (Segment-Knöpfe). Stand bis zum 12.8.2026 INNERHALB von
     renderEinstellungen() und war damit für den Assistenten unerreichbar —
     seit der Assistent Farbdesign und Layout mitabfragt, brauchen beide
     dieselbe Leiste. Herausgezogen statt kopiert: zwei Fassungen liefen beim
     nächsten Eingriff auseinander, und die Knöpfe hier tragen inzwischen drei
     Sonderfälle (Icon optional, Flagge in eigenem Span, Text escaped).
     Schließt über nichts aus der Einstellungsseite — nur el() und esc(). */
  function segControl(label, items, current, pick) {
    var seg = el('<div class="seg" role="group" aria-label="' +
      esc(label) + '"></div>');
    items.forEach(function (it) {
      /* Icon ist optional (seit der Sprachwahl 8.8.2026): dort trägt die
         Beschriftung schon eine Flagge, ein FontAwesome-Zeichen daneben
         wäre doppelt. Ohne diese Abfrage entstünde `<i class="fa-solid ">`
         — ein leeres Icon-Element, das je nach Schriftstand einen
         Platzhalter oder eine Lücke zeichnet. */
      /* it[3] ist eine FLAGGE. Sie steht in einem eigenen <span class="flag">
         und nicht im Beschriftungstext, weil sie sonst als nacktes Emoji
         erschiene — quer statt rund (Nutzerwunsch 12.8.2026: „Flaggen
         überall als Kreis"). Der Text selbst bleibt escaped. */
      var b = el('<button class="seg__b' +
        (current === it[0] ? " on" : "") + '" type="button">' +
        (it[2] ? '<i class="fa-solid ' + it[2] + '"></i> ' : "") +
        (it[3] ? '<span class="flag">' + it[3] + "</span> " : "") +
        esc(it[1]) + "</button>");
      b.addEventListener("click", function () {
        pick(it[0]);
        seg.querySelectorAll(".seg__b").forEach(function (x) {
          x.classList.remove("on"); });
        b.classList.add("on");
      });
      seg.appendChild(b);
    });
    return seg;
  }

  /* „Bilder in Beschreibungen laden" als fertige Zeile. Ebenfalls
     herausgezogen (12.8.2026), weil der Assistent sie im letzten Schritt
     zeigt: der Erklärtext wechselt mit dem Schalter (refresh), und
     genau diese Kopplung wäre in einer zweiten Fassung als Erstes
     auseinandergelaufen.

     WARUM ES DIESE OPTION BRAUCHT (am 29.7.26 nachgemessen): die Plattformen
     setzen unverkleinerte Pressebilder in den Aufruf-Text. 35 abrufbare
     Bilder, zusammen 27,5 MB, im Mittel 804 KB — das größte ein einzelnes
     foodwatch-PNG mit 17,25 MB, mehr als ein Achtel aller 14.036 Volltexte
     zusammen. Da die Bilder EINGEBETTET sind, kann die App sie nicht
     verkleinern; abschalten ist der einzige Schutz. Deshalb ist die Option
     kein Beiwerk, sondern die Gegenmaßnahme.

     EIN EIGENES BILD-PAKET (Kopien selbst ausliefern, umkodiert auf 800 px)
     wurde gebaut und wieder verworfen: es nützte nur foodwatch — 24,5 MB
     wären auf 0,92 MB geschrumpft —, aber images.avaaz.org beantwortet
     robots.txt mit HTTP 403, seine 16 Bilder dürfen wir nicht kopieren. Für
     eine Plattform lohnte die Mechanik nicht, und eigene Kopien fremder
     Bilder zu verbreiten ist rechtlich etwas anderes als einbetten. Die
     6.037 Vorschaubilder der Listenansicht bleiben aus demselben Grund
     eingebettet; selbst ausgeliefert wären sie auch umkodiert rund 83 MB.

     Anders als Farbdesign und Layout hängt das nicht nur an CSS:
     ausgeschaltet werden die <img> beim Aufbau der Beschreibung entfernt
     (stripImages), deshalb muss die Ansicht danach neu gezeichnet werden.
     Aufgeklappte Petitionen bleiben dabei offen, weil der Zustand in state
     und nicht im DOM steht. */
  /* kurz=true zeigt statt der ausführlichen Begründung nur den Zustand.
     Gebraucht im Assistenten: dort steht das WARUM bereits hinter dem
     Info-Symbol, und der lange Text lief darunter in der 168 px schmalen
     Textspalte über zehn Zeilen — zweimal dasselbe Argument untereinander.
     Auf der Einstellungsseite bleibt es beim langen Text: dort gibt es kein
     Info-Symbol an dieser Zeile, die Begründung hat sonst keinen Ort. */
  function bilderZeile(kurz) {
    var row = el('<div class="srow srow--static">' +
      '<span class="srow__ic"><i class="fa-solid fa-image"></i></span>' +
      '<span class="srow__body"><span class="srow__t">' +
      esc(T("settings.descImagesLabel", "Bilder in Beschreibungen laden")) +
      "</span>" +
      '<span class="srow__s srow__imgnote"></span></span>' +
      '<span class="srow__end"><label class="switch"><input type="checkbox"' +
      (state.prefs.descImages ? " checked" : "") +
      '><span class="slider"></span></label></span></div>');
    var note = row.querySelector(".srow__imgnote");
    function refresh() {
      if (kurz) {
        note.textContent = state.prefs.descImages
          ? T("wizard.imagesOn", "Bilder werden mitgeladen.")
          : T("wizard.imagesOff", "Nur Text – spart Datenvolumen.");
        return;
      }
      note.textContent = state.prefs.descImages
        ? T("settings.descImagesOn",
            "Fotos und Logos werden beim Öffnen einer Petition aus dem Internet "
            + "nachgeladen. Das setzt eine Internetverbindung voraus und "
            + "verbraucht Datenvolumen – einzelne Bilder sind mehrere Megabyte "
            + "groß. Unterwegs am besten nur im WLAN einschalten.")
        : T("settings.descImagesOff",
            "Nur Text. Es werden keine Bilddateien aus dem Internet abgerufen, "
            + "es entsteht also kein Datenverbrauch für Bilder.");
    }
    refresh();
    row.querySelector("input").addEventListener("change", function () {
      state.prefs.descImages = this.checked;
      savePrefs(); refresh();
      /* Im Assistenten NICHT neu zeichnen: render() räumt die Liste unter dem
         Overlay auf, das kostet dort nur Zeit — und mit scrollTo(0,0) am Ende
         zöge es den Hintergrund nach oben, während der Assistent darüber
         stehen bleibt. Auf der Einstellungsseite ist das Neuzeichnen dagegen
         nötig (stripImages greift beim Aufbau), und der Scrollstand muss
         gemerkt werden, sonst stünde man danach wieder ganz oben. */
      if (document.getElementById("wizard")) return;
      var y = window.pageYOffset || document.documentElement.scrollTop || 0;
      render();
      window.scrollTo(0, y);
    });
    return row;
  }

  // Eine Zeile im Listen-Layout: Icon, Titel, Untertitel, rechts ein Element.
  function setRow(icon, title, sub, opts) {
    opts = opts || {};
    var tag = opts.button === false ? "div" : "button";
    var cls = "srow" + (opts.cls ? " " + opts.cls : "");
    var row = el("<" + tag + ' class="' + cls + '"' +
      (tag === "button" ? ' type="button"' : "") + ">" +
      '<span class="srow__ic"><i class="fa-solid ' + icon + '"></i></span>' +
      '<span class="srow__body"><span class="srow__t">' + esc(title) + "</span>" +
      (sub ? '<span class="srow__s">' + esc(sub) + "</span>" : "") +
      "</span>" +
      '<span class="srow__end"></span></' + tag + ">");
    if (opts.end) row.querySelector(".srow__end").innerHTML = opts.end;
    if (opts.onClick) row.addEventListener("click", opts.onClick);
    return row;
  }

  /* ---- Akzentfarbe: EIN Bauteil fuer Einstellungen UND Assistent ----------
     ⚠️ 4.9.2026 herausgezogen. Seit Magazin die Vorgabe ist, gehoert die
     Farbwahl auch in den Assistenten — und zwei Fassungen desselben Blocks
     waeren beim naechsten Eingriff auseinandergelaufen. */
  function relLum(hex) {
    var f = function (paar) {
      var v = parseInt(paar, 16) / 255;
      return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
  };
    return 0.2126 * f(hex.substr(1, 2)) + 0.7152 * f(hex.substr(3, 2)) +
           0.0722 * f(hex.substr(5, 2));
  }

  function akzentFarben() {
    var liste = [["gruen", "#1c5d50",
      T("settings.accentGruen", "Grün"), false],
      ["koralle", "#e15b52",
      T("settings.accentKoralle", "Koralle"), false]];
    Object.keys(window.PM_PLATFORMS || {}).forEach(function (k) {
      var pl = window.PM_PLATFORMS[k];
      if (!pl || !pl.color) return;
      liste.push([k, pl.color, platformName(k) || k,
                  relLum(pl.color) > 0.2046]);
    });
    return liste;
  }

  /* Baut den Block „Akzentfarbe + Akzent-Schriftfarbe". `beiAenderung` laeuft
     nach jeder Wahl — die Einstellungen brauchen nichts, der Assistent zeichnet
     damit seinen Schritt neu. */
  function akzentBereich(beiAenderung) {
    var box = el('<div class="akzentbox"></div>');
    box.appendChild(el('<div class="srow__lbl">' +
      esc(T("settings.accentLabel", "Akzentfarbe")) + "</div>"));
    var acbar = el('<div class="acbar" role="group" aria-label="' +
      esc(T("settings.accentLabel", "Akzentfarbe")) + '"></div>');
    akzentFarben().forEach(function (a) {
      var b = el('<button class="acbtn' +
        (state.prefs.accent === a[0] ? " on" : "") +
        '" type="button" style="--sw:' + a[1] + '" aria-label="' +
        esc(a[2]) + '" title="' + esc(a[2]) + '"></button>');
      b.addEventListener("click", function () {
        state.prefs.accent = a[0]; savePrefs(); applyLayout();
        acbar.querySelectorAll(".acbtn").forEach(function (x) {
          x.classList.remove("on"); });
        b.classList.add("on");
        if (beiAenderung) beiAenderung();
      });
      acbar.appendChild(b);
    });
    box.appendChild(acbar);
    box.appendChild(el('<div class="srow__lbl">' +
      esc(T("settings.accentInkLabel", "Akzent-Schriftfarbe")) + "</div>"));
    box.appendChild(segControl(T("settings.accentInkLabel", "Schrift"),
      [["auto", T("settings.accentInkAuto", "Automatisch"), "fa-wand-magic-sparkles"],
       ["light", T("settings.accentInkLight", "Hell"), "fa-sun"],
       ["dark", T("settings.accentInkDark", "Dunkel"), "fa-moon"]],
      state.prefs.accentInk || "auto",
      function (v) {
        state.prefs.accentInk = v; savePrefs(); applyLayout();
        if (beiAenderung) beiAenderung();
      }));
    return box;
  }

  /* Länderwahl. „Alle Länder" hebt die Einschränkung auf; das erste angetippte
     Land schränkt ein, das letzte abgewählte hebt wieder auf. */
  function landBereich() {
    var kasten = el('<div class="landwahl"></div>'), offen = false;
    function zeichnen() {
      var da = {}, wahl = landwahl();
      livePlatforms().forEach(function (p) {
        if (isEnabled(p.key)) platCountries(p).forEach(function (c) {
          if (c !== "EU") da[c] = true; });
      });
      (state.prefs.laender || []).forEach(function (c) { da[c] = true; });
      var codes = Object.keys(da).sort(function (a, b) {
        return landRank(a) - landRank(b) ||
          landInfo(a).name.localeCompare(landInfo(b).name); });
      kasten.innerHTML = "";
      if (codes.length < 2) return;
      kasten.appendChild(setSection(T("settings.laender")));
      var namen = wahl ? Array.from(wahl).map(function (c) {
        return landInfo(c).name; }).join(", ") : T("settings.laenderAlle");
      var box = el('<details class="langrest"' + (offen ? " open" : "") +
        '><summary class="langrest__h"><span>' + esc(namen) + "</span>" +
        '<i class="fa-solid fa-chevron-down langsec__c" aria-hidden="true"></i>' +
        '</summary><p class="count-note">' + esc(T("settings.laenderHinweis")) +
        '</p><div class="wiz__chips"></div></details>');
      box.addEventListener("toggle", function () { offen = box.open; });
      var reihe = box.querySelector(".wiz__chips");
      function chip(code, name, flagge, an, tippen) {
        var c = el('<button class="chip' + (an ? " on" : "") +
          '" type="button" aria-pressed="' + an + '" data-land="' + code + '">' +
          '<span class="chip__flag flag" aria-hidden="true">' + flagge + "</span>" +
          '<span class="chip__l">' + esc(name) + "</span></button>");
        c.addEventListener("click", function () {
          tippen(); zeichnen();
          var neu = kasten.querySelector('[data-land="' + code + '"]');
          if (neu) neu.focus({ preventScroll: true });
        });
        reihe.appendChild(c);
      }
      chip("alle", T("settings.laenderAlle"), "🌍", !wahl, function () {
        state.prefs.laender = null; savePrefs(); });
      codes.forEach(function (c) {
        chip(c, landInfo(c).name, landFlagge(c), !!wahl && wahl.has(c), function () {
          var neu = new Set(wahl || []);
          if (neu.has(c)) neu["delete"](c); else neu.add(c);
          landwahlSetzen(Array.from(neu), codes);
        });
      });
      kasten.appendChild(box);
    }
    zeichnen();
    return kasten;
  }

  function renderEinstellungen() {
    titleEl.textContent = T("nav.settings", "Einstellungen");
    var live = livePlatforms()
      .sort(function (a, b) { return a.name.localeCompare(b.name, "de"); });
    var activeCount = live.filter(function (p) { return isEnabled(p.key); }).length;
    var allOn = activeCount === live.length;

    // Seitenüberschrift wie auf der Liste: die Seite soll über die Überschrift
    // tragen, nicht über die schmale Kopfleiste.
    content.innerHTML =
      '<div class="welcome"><h1 class="welcome__t">' +
      esc(T("nav.settings", "Einstellungen")) + "</h1>" +
      '<p class="welcome__s">' +
      esc(T("settings.intro", "Wähle, welche Petitionsplattformen in der " +
                              "Liste erscheinen sollen.")) + "</p></div>";

    // ---- Darstellung ---------------------------------------------------------
    // Bewusst GANZ OBEN: das Plattform-Akkordion darunter ist offen rund 1.300 px
    // hoch, alles dahinter lag damit zwei Bildschirmhöhen tief und war praktisch
    // unauffindbar.
    content.appendChild(setSection(T("settings.sections.appearance", "Darstellung")));

    /* Zwei Schalterleisten nach demselben Muster: Farbdesign und Layout.
       Beide setzen nur ein Attribut auf <html> und speichern die Wahl – kein
       Neuzeichnen nötig, weil ausschließlich CSS daran hängt.
       segControl() steht seit dem 12.8.2026 oben im Modul, weil der
       Assistent dieselben Leisten zeigt. */

    /* SPRACHE zuerst — sie ändert alles Weitere auf dem Bildschirm, deshalb
       steht sie über Farbdesign und Layout (8.8.2026, Nutzerwunsch).
       Die Knöpfe tragen bewusst KEINE übersetzte Beschriftung: „Deutsch" und
       „English" stehen in ihrer eigenen Sprache, sonst müsste man die
       gesuchte Sprache erst finden können, um sie einzustellen. Die Liste
       kommt aus SPRACHEN ganz oben — eine neue Sprache erscheint hier von
       selbst.
       Nach der Wahl ein volles render(): Die Oberfläche ist bereits gezeichnet,
       und T() wird beim Zeichnen ausgewertet, nicht laufend beobachtet — ohne
       Neuzeichnen bliebe der alte Text stehen, bis man die Ansicht wechselt. */
    content.appendChild(el('<div class="srow__lbl">' +
      esc(T("settings.langLabel", "Sprache")) + "</div>"));
    content.appendChild(segControl(T("settings.langLabel", "Sprache"),
      // Flagge als eigener Platz (it[3]), damit sie rund beschnitten wird.
      SPRACHEN.map(function (s) { return [s.code, s.name, "", s.flagge]; }),
      state.prefs.lang || STANDARDSPRACHE,
      function (v) {
        state.prefs.lang = v; savePrefs(); applyLayout(); render();
      }));
    content.appendChild(el('<div class="srow__note">' +
      esc(T("settings.langHint",
            "Beim ersten Start folgt die App der Sprache deines Geräts.")) +
      "</div>"));

    content.appendChild(el('<div class="srow__lbl">' +
      esc(T("settings.themeLabel", "Farbdesign")) + "</div>"));
    content.appendChild(segControl(T("settings.themeLabel", "Farbdesign"),
      [["light", T("settings.themeLight", "Hell"), "fa-sun"],
       ["dark", T("settings.themeDark", "Dunkel"), "fa-moon"],
       ["auto", T("settings.themeAuto", "Automatisch"), "fa-circle-half-stroke"]],
      state.prefs.theme,
      function (v) { state.prefs.theme = v; savePrefs(); applyTheme(); }));
    content.appendChild(el('<div class="srow__note">' +
      esc(T("settings.darkModeHint",
            "„Automatisch“ folgt der Einstellung deines Geräts.")) + "</div>"));

    /* Blendet die Akzent-Einstellungen ein oder aus. Steht als Deklaration
       hier oben, damit der Layout-Schalter sie aufrufen kann, obwohl der
       Block selbst erst weiter unten gebaut wird (Funktionsdeklarationen
       werden hochgezogen, die Variable ist beim KLICK längst gesetzt). */
    function akzentSichtbar() {
      akzentBox.hidden = state.prefs.layout !== "magazin";
    }

    /* Die Layout-Erklärung steckt hinter dem Info-Symbol (Nutzerwunsch
       12.8.2026). Sie ist der mit Abstand längste Hinweis der Seite und stand
       dauerhaft zwischen Layout-Schalter und Farbwahl. */
    var layoutLbl = lblMitInfo(T("settings.layoutLabel", "Layout"),
      T("settings.layoutHint",
        "Ändert nur das Aussehen der Listen, nicht die Inhalte."));
    content.appendChild(layoutLbl.lbl);
    content.appendChild(segControl(T("settings.layoutLabel", "Layout"),
      /* ⚠️ Magazin ZUERST (Nutzerwunsch 4.9.2026): es ist seit 514b8b8 die
         Vorgabe, und die Vorgabe gehoert an die erste Stelle. */
      [["magazin", T("settings.layoutMag", "Magazin"), "fa-image"],
       ["relief", T("settings.layoutRelief", "Relief"), "fa-cube"]],
      state.prefs.layout,
      function (v) {
        state.prefs.layout = v; savePrefs(); applyLayout();
        // Akzentwahl gibt es nur im Magazin — sofort mitziehen, nicht erst
        // beim nächsten Betreten der Seite.
        akzentSichtbar();
      }));
    content.appendChild(layoutLbl.note);

    /* Akzentfarbe des Magazins (7.8.26). Immer sichtbar, auch in Relief:
       die Seite wird beim Layout-Umschalten NICHT neu gezeichnet (pick()
       wendet nur an), eine erst-im-Magazin-Fassung erschiene also nie.
       Der Hinweis darunter benennt den Geltungsbereich. Die Punkte zeigen
       die HELLE Stufe (--mz-accent) — die ist wiedererkennbar; gefüllte
       Bedienflächen nutzen intern die dunklere (Kontrast, layouts.css). */
    /* Zur Auswahl stehen die ECHTEN Markenfarben der Plattformen
       (Nutzerwunsch 7.8.26). Die Liste kommt deshalb aus PM_PLATFORMS
       und wächst mit jeder neuen Plattform von selbst mit — nachzutragen
       ist dann nur die Palette in layouts.css.
       Die Gruppen „kräftig" und „hell" sind keine Geschmacksfrage: auf
       kräftigen Marken steht die Schrift weiß, auf hellen dunkel
       (--mz-on-accent). Eingeteilt wird nach relativer Helligkeit
       (WCAG-Formel), damit ein künftiger Eintrag ohne Handarbeit im
       richtigen Block landet.
       Die Schwelle ist NICHT geschätzt, sondern der ausgerechnete
       Umschlagpunkt: dort ist der Kontrast zu Weiß genauso groß wie der
       zu --ink (#1e1c18, Leuchtdichte 0,0117), also
       √(1,05 × 0,0617) − 0,05 = 0,2046. Ein erster Versuch mit 0,16
       sortierte WeAct (0,181) und Avaaz (0,177) falsch nach „hell",
       obwohl auf beiden Weiß besser liest (4,5 gegen 3,7) — die
       Gruppierung widersprach damit den Paletten in layouts.css. */
    /* ⚠️ 4.9.2026: der Block steckt jetzt in akzentBereich() weiter oben —
       seit Magazin die Vorgabe ist, braucht ihn auch der Assistent, und zwei
       Fassungen waeren beim naechsten Eingriff auseinandergelaufen. */
    var akzentBox = akzentBereich(null);
    content.appendChild(akzentBox);
    akzentSichtbar();


    /* ⚠️ KEINE eigene Abschnittsüberschrift „Plattformen" (12.8.2026): die
       Kopfzeile des Akkordions sagt bereits „Plattformen 11/11 aktiv" und ist
       damit selbst die Überschrift. Ein setSection() darüber hat das Wort
       schlicht zweimal gezeigt — erst gebaut, vom Nutzer gesehen, wieder
       entfernt. Das Akkordion trägt den Abschnitt allein.

       Favoriten-Erklärung: wird hier GEBAUT, aber unten IN den Ausklapper
       gehängt (Nutzerwunsch) — sie erklärt die Sterne, die erst in der Liste
       darin auftauchen. Wegklickbar wie der Wisch-Hinweis, mit demselben
       Muster (eigener localStorage-Schlüssel, Element entfernen). */
    if (!LS.getItem("favTipDismissed")) {
      var favTip = el('<div class="favtip">' +
        '<i class="fa-solid fa-star"></i>' +
        '<div><h3 class="hint-title">' +
        esc(T("favorites.howTitle", "Favoriten anlegen")) + "</h3>" +
        "<p>" + esc(T("favorites.how",
          "Tippe auf den Stern neben einer Plattform, um sie zu einem " +
          "Favoriten zu machen. Favoriten erscheinen immer ganz oben in " +
          "der Liste.")) + "</p>" +
        '<button class="hint-dismiss" type="button">' +
        '<i class="fa-solid fa-check"></i> ' +
        esc(T("favorites.hintDismiss", "Verstanden, nicht mehr anzeigen")) +
        "</button></div></div>");
      favTip.querySelector(".hint-dismiss").addEventListener("click", function () {
        merken("favTipDismissed", "1"); favTip.remove();
      });
      // Nicht hier anhängen — siehe unten, der Hinweis gehört IN den Ausklapper.
    }

    // Akkordion "Plattformen" — die Abschnittsüberschrift dazu steht weiter
    // oben, VOR der Favoriten-Erklärung.
    var acc = el('<section class="accordion' +
      (state.prefs.settingsOpen !== false ? " open" : "") + '"></section>');
    var head = el('<button class="acc-head" type="button" aria-expanded="' +
      (state.prefs.settingsOpen !== false) + '"><span class="acc-title">' +
      esc(T("settings.platformsTitle", "Plattformen")) +
      '<span class="acc-count">' +
      esc(fill(T("settings.activeCount", "{n}/{total} aktiv"),
               { n: activeCount, total: live.length })) + "</span></span>" +
      '<i class="fa-solid fa-chevron-down acc-chev"></i></button>');
    head.addEventListener("click", function () {
      state.prefs.settingsOpen = !state.prefs.settingsOpen;
      savePrefs();          // merken, sonst ist er nach dem Neustart wieder auf
      klappen(head, acc, state.prefs.settingsOpen);
    });
    acc.appendChild(head);

    var body = el('<div class="acc-body"></div>');
    /* Favoriten-Erklärung als ERSTES im Ausklapper, direkt unter
       „Plattformen 11/11 aktiv" (Nutzerwunsch 12.8.2026). Sie erklärt die
       Sterne, und die stehen an den Zeilen darunter — außerhalb des
       Ausklappers erklärte sie etwas, das man gar nicht sieht.
       `favTip` ist undefined, wenn der Hinweis schon weggeklickt wurde: `var`
       wird auf Funktionsebene hochgezogen, die Zuweisung steht im if. */
    if (favTip) body.appendChild(favTip);

    // "Alle deaktivieren / Alle aktivieren"-Button (wird UNTER die Liste gesetzt)
    var toggleAll = el('<button class="btn-secondary">' +
      esc(allOn ? T("settings.allOff", "Alle deaktivieren")
                : T("settings.allOn", "Alle aktivieren")) + "</button>");
    toggleAll.addEventListener("click", function () {
      if (allOn) state.enabled = new Set();          // alle aus
      else state.enabled = new Set(live.map(function (x) { return x.key; }));
      saveEnabled();
      renderEinstellungen();                         // neu zeichnen
    });

    /* ---- Nach Sprache gegliedert (Nutzerwunsch 11.8.2026) -----------------
       „Schritt 2 soll sich von der Aufteilung wiedererkennbar in den
       Einstellungen widerspiegeln." Also dieselbe Gliederung wie im
       Einrichtungs-Assistenten: je Sprache eine Gruppe mit Flaggenkreis,
       das Naheliegende offen, der Rest eingeklappt.

       Was im Assistenten die GEWÄHLTEN Sprachen sind, sind hier die Sprachen
       mit mindestens einer aktiven Plattform — die Entsprechung, die ohne
       einen zusätzlichen gespeicherten Zustand auskommt. Wer nur deutsche
       Plattformen aktiv hat, sieht die englische Gruppe also zugeklappt und
       kommt trotzdem mit einem Tipp daran.

       Plattformen „in Vorbereitung" (p.live === false) laufen in derselben
       Gliederung mit; sie zählen nur nicht als aktiv, ihre Gruppe kann
       dadurch zugeklappt starten. Aktuell gibt es keine. */
    var alleP = live.concat(
      state.manifest.platforms.filter(function (p) { return !p.live; }));
    var sGruppen = {};
    alleP.forEach(function (p) {
      var c = platMainLanguage(p);
      (sGruppen[c] = sGruppen[c] || []).push(p);
    });
    var sNachRang = function (a, b) {
      return langRank(a) - langRank(b) || a.localeCompare(b); };
    var hatAktive = function (c) {
      return sGruppen[c].some(function (p) { return p.live && isEnabled(p.key); }); };
    var sCodes = Object.keys(sGruppen).filter(hatAktive).sort(sNachRang)
      .concat(Object.keys(sGruppen).filter(function (c) { return !hatAktive(c); })
                .sort(sNachRang));

    /* Sprachen ohne aktive Plattform stecken zusammen hinter EINER Zeile. Mit
       dreizehn Sprachen waren es sonst zwölf Zeilen, die kaum jemand braucht. */
    var aus = sCodes.filter(function (c) { return !hatAktive(c); });
    var ausBox = null;
    if (aus.length > 1 && aus.length < sCodes.length) {
      ausBox = el('<details class="langrest"><summary class="langrest__h"><span>' +
        esc(T("settings.moreLangs")) + '<span class="langsec__n">' + aus.length +
        "</span></span>" + '<i class="fa-solid fa-chevron-down langsec__c" ' +
        'aria-hidden="true"></i></summary></details>');
    }
    sCodes.forEach(function (code) {
      var grp = langSection(code, sGruppen[code].length, hatAktive(code));
      if (ausBox && !hatAktive(code)) {
        body.appendChild(ausBox);       // die Stillen stehen in sCodes hinten
        ausBox.appendChild(grp.sec);
      } else body.appendChild(grp.sec);
      sGruppen[code].forEach(function (p) {
      var on = p.live && isEnabled(p.key);
      var finfo = langInfo(p.language || "de");
      var fav = p.live && isFav(p.key);
      var brand = platColor(p.key);
      var opt = el('<div class="opt' + (p.live ? "" : " disabled") + '"' +
        (brand ? ' style="--brand:' + esc(brand) + '"' : "") + ">" +
        /* Logo NACH der Beschriftung. Das ist zugleich die bessere Lesefolge
           für Screenreader: erst der Name, dann „Logo <Name>". */
        /* Keine Flagge mehr an der Zeile: die trägt jetzt die
           Gruppenüberschrift, einmal statt elfmal — dieselbe Regel wie bei den
           Sprachgruppen der Hauptliste (siehe .flag in style.css). */
        '<div class="opt__body"><div class="opt__name">' + esc(p.name) + '</div>' +
        '<div class="opt__meta">' + esc(p.live
          ? fill(hatOffeneZahl(p) ? T("settings.platOffen", "{n} offene Petitionen")
                                  : T("settings.platMeta", "{lang} · {n} Petitionen"),
                 { lang: finfo.name, n: nf.format(platZahlHier(p)) })
          : fill(T("settings.platSoon", "{lang} · in Vorbereitung"),
                 { lang: finfo.name })) + "</div></div>" +
        platLogo(p.key, p.name) +
        '<button class="favbtn' + (fav ? " on" : "") + '"' +
          (p.live ? "" : " disabled") + ' aria-label="' +
          esc(T("settings.favMark", "Als Favorit markieren")) + '">' +
          '<i class="' + (fav ? "fa-solid" : "fa-regular") + ' fa-star"></i></button>' +
        '<label class="switch"><input type="checkbox"' +
          (on ? " checked" : "") + (p.live ? "" : " disabled") +
          '><span class="slider"></span></label></div>');

      // Stern-Button: Favorit umschalten
      var favBtn = opt.querySelector(".favbtn");
      if (p.live) favBtn.addEventListener("click", function () {
        if (isFav(p.key)) state.favorites.delete(p.key);
        else state.favorites.add(p.key);
        saveFavorites();
        var nowFav = isFav(p.key);
        favBtn.classList.toggle("on", nowFav);
        favBtn.querySelector("i").className =
          (nowFav ? "fa-solid" : "fa-regular") + " fa-star";
      });

      var input = opt.querySelector("input");
      input.addEventListener("change", function () {
        ensureSet();
        if (input.checked) state.enabled.add(p.key);
        else state.enabled.delete(p.key);
        saveEnabled();
        // Kopf-Zähler live aktualisieren, ohne komplettes Neuzeichnen
        var n = live.filter(function (x) { return isEnabled(x.key); }).length;
        head.querySelector(".acc-count").textContent =
          fill(T("settings.activeCount", "{n}/{total} aktiv"),
               { n: n, total: live.length });
        toggleAll.textContent = (n === live.length)
          ? T("settings.allOff", "Alle deaktivieren")
          : T("settings.allOn", "Alle aktivieren");
        allOn = (n === live.length);
      });
        grp.body.appendChild(opt);
      });
    });

    body.appendChild(toggleAll);          // Button unter der Plattform-Liste
    acc.appendChild(body);
    /* Ganz nach oben (Nutzerwunsch 12.8.2026): WELCHE Plattformen man sieht,
       ist die wichtigste Einstellung der App und stand bisher hinter Sprache,
       Farbdesign und Layout. Eingefügt statt angehängt — der Block wird
       weiterhin hier gebaut, weil er auf live/activeCount/allOn zugreift, die
       oben in dieser Funktion entstehen. Ziel ist die Stelle direkt hinter dem
       Einleitungsblock (.welcome), der als einziges per innerHTML gesetzt wird
       und deshalb sicher das erste Kind ist. */
    content.insertBefore(acc, content.firstElementChild.nextSibling);
    content.insertBefore(landBereich(), acc.nextSibling);

    // ---- Benachrichtigungen --------------------------------------------------
    content.appendChild(setSection(
      T("settings.sections.notify", "Benachrichtigungen")));
    content.appendChild(renderNotifyBox());

    // ---- Daten ---------------------------------------------------------------
    content.appendChild(setSection(T("settings.sections.data", "Daten")));
    /* „Bilder in Beschreibungen laden" gehört hierher und nicht unter
       „Darstellung" (Nutzerentscheidung 12.8.2026): der eigene Erklärtext
       der Zeile argumentiert fast nur mit Verbrauch — „setzt eine
       Internetverbindung voraus und verbraucht Datenvolumen, einzelne Bilder
       sind mehrere Megabyte groß". Das ist keine Frage des Aussehens.
       Gebaut wird sie oben im Modul (bilderZeile), weil der Assistent sie im
       letzten Schritt ebenfalls zeigt. */
    content.appendChild(bilderZeile());

    /* ---- Nach Updates suchen (8.8.2026) ---------------------------------
       Erscheint NUR, wenn window.AndroidUpdate existiert - also in der
       Android-Fassung fuer die Direktverteilung. Im Browser und in der
       F-Droid-Fassung (Bauschalter mitUpdater=false, Bruecke wird gar nicht
       angemeldet) fehlt die Zeile ganz. Bewusst so herum geprueft: ein
       sichtbarer Knopf, der nichts tut, ist schlimmer als gar keiner.

       Die App installiert nichts selbst - sie laedt die Datei und uebergibt
       sie dem Paketinstallierer, der ausdruecklich nachfragt. */
    if (window.AndroidUpdate) {
      var upRow = setRow("fa-cloud-arrow-down",
        T("settings.update", "Nach Updates suchen"),
        T("settings.updateHint", "Prüft, ob eine neuere Fassung der App vorliegt."),
        { end: '<i class="fa-solid fa-chevron-right srow__go"></i>' });
      upRow.addEventListener("click", function () {
        var sub = upRow.querySelector(".srow__s");
        if (upRow.dataset.laeuft === "ja") return;
        upRow.dataset.laeuft = "ja";
        var balken = upRow.querySelector(".srow__bar");
        if (!balken) {
          balken = el('<span class="srow__bar"></span>');
          upRow.appendChild(balken);
        }
        function stand(txt, anteil) {
          sub.textContent = txt;
          balken.style.width = Math.round((anteil || 0) * 100) + "%";
        }
        stand(T("settings.updateChecking", "Wird geprüft …"), .15);

        /* Rueckrufe haengen an window, weil die Java-Seite sie per Namen
           aufruft (evaluateJavascript). Eindeutige Namen, damit sich zwei
           Aufrufe nicht in die Quere kommen. */
        window.__pmUpdateAntwort = function (roh) {
          var d = null;
          try { d = JSON.parse(roh); } catch (e) { d = null; }
          if (!d || d.fehler || !d.tag_name) {
            upRow.dataset.laeuft = "";
            stand(T("settings.updateOffline",
                    "Nicht erreichbar. Später noch einmal versuchen."), 0);
            return;
          }
          var neu = String(d.tag_name).replace(/^v/, "");
          var hier = "";
          try { hier = window.AndroidUpdate.fassung() || ""; } catch (e) {}
          /* Zahlenweiser Vergleich statt Textvergleich: "1.0.9" ist als
             Zeichenkette groesser als "1.0.24", als Fassung aber aelter. */
          function teile(v) {
            return String(v).split(".").map(function (x) {
              return parseInt(x, 10) || 0; });
          }
          function neuer(a, b) {
            var A = teile(a), B = teile(b);
            for (var i = 0; i < Math.max(A.length, B.length); i++) {
              if ((A[i] || 0) !== (B[i] || 0)) return (A[i] || 0) > (B[i] || 0);
            }
            return false;
          }
          if (hier && !neuer(neu, hier)) {
            upRow.dataset.laeuft = "";
            stand(fill(T("settings.updateAktuell",
                         "Die neueste Fassung ({v}) ist installiert."), { v: hier }), 1);
            return;
          }
          var apk = null;
          if (d.assets) {
            for (var i = 0; i < d.assets.length; i++) {
              if (/\.apk$/i.test(d.assets[i].name || "")) {
                apk = d.assets[i].browser_download_url; break;
              }
            }
          }
          if (!apk) {
            upRow.dataset.laeuft = "";
            stand(T("settings.updateKeineDatei",
                    "Neue Fassung gefunden, aber keine Installationsdatei."), 0);
            return;
          }
          stand(fill(T("settings.updateLaedt", "Fassung {v} wird geladen …"),
                     { v: neu }), .2);
          window.AndroidUpdate.hole(apk, "window.__pmUpdateFortschritt");
        };
        window.__pmUpdateFortschritt = function (p) {
          if (p < 0) {
            upRow.dataset.laeuft = "";
            stand(T("settings.updateFehler", "Download fehlgeschlagen."), 0);
            return;
          }
          if (p >= 100) {
            stand(T("settings.updateBereit",
                    "Geladen. Jetzt die Installation bestätigen."), 1);
            return;
          }
          stand(fill(T("settings.updateLaedtProzent", "Wird geladen … {p} %"),
                     { p: p }), .2 + .8 * (p / 100));
        };
        try { window.AndroidUpdate.pruefe("window.__pmUpdateAntwort"); }
        catch (e) {
          upRow.dataset.laeuft = "";
          stand(T("settings.updateFehler", "Download fehlgeschlagen."), 0);
        }
      });
      content.appendChild(upRow);
    }
    var refreshRow = setRow("fa-arrows-rotate",
      T("settings.refresh", "Daten aktualisieren"),
      state.lastRefresh
        ? fill(T("settings.refreshedAt",
                 "Aktualisiert am {zeit} · Quelle: {quelle}"),
               { zeit: fmtDateTime(state.lastRefresh),
                 quelle: state.baseAuto === "live"
                   ? T("settings.srcLiveShort", "live")
                   : T("settings.srcBundledShort", "mitgeliefert") })
        : T("settings.refreshHint", "Petitionen neu von der Quelle laden"),
      { end: '<i class="fa-solid fa-chevron-right srow__go"></i>' });
    /* ⚠️ UMGEBAUT 8.8.2026 (Nutzerbefund: „wenn ich auf Daten aktualisieren
       klicke, springt die Seite nur nach oben, es passiert nichts, kein
       Dialog, keine Fortschrittsbalken, kein Prozess").

       Der alte Handler war nicht kaputt — er war nur unsichtbar. Er lud
       ausschliesslich das MANIFEST (Sekundenbruchteil), leerte den Cache und
       rief sofort render(). Die Petitionslisten selbst kamen gar nicht neu,
       sondern erst beim nächsten Zugriff über loadPlatformData(). Die Meldung
       „Wird geladen …" war weg, bevor man sie lesen konnte, und render()
       setzte die Ansicht neu auf — das war der Sprung nach oben. Aus
       Nutzersicht: ein Klick ohne Wirkung.

       Jetzt passiert wirklich etwas Sichtbares:
       - die aktivierten Plattformen werden TATSAECHLICH neu geholt,
       - jede fertige Plattform schiebt den Balken weiter,
       - am Ende steht die Zahl der geladenen Petitionen,
       - und die Scrollposition bleibt erhalten (Muster wie in draw()).
       Eine einzelne Plattform darf scheitern, ohne den Lauf abzubrechen:
       ihr Fehler wird gezaehlt, nicht geworfen — sonst reisst ein
       Funkloch bei einer Quelle den ganzen Abgleich mit. */
    refreshRow.addEventListener("click", function () {
      var sub = refreshRow.querySelector(".srow__s");
      if (refreshRow.dataset.laeuft === "ja") return;   // Doppelklick abwehren
      refreshRow.dataset.laeuft = "ja";
      var balken = refreshRow.querySelector(".srow__bar");
      if (!balken) {
        balken = el('<span class="srow__bar"></span>');
        refreshRow.appendChild(balken);
      }
      function stand(txt, anteil) {
        sub.textContent = txt;
        balken.style.width = Math.round((anteil || 0) * 100) + "%";
      }
      // Auch die Quelle neu bestimmen: wer vorher im Funkloch startete, sitzt
      // sonst bis zum nächsten App-Start auf den mitgelieferten Daten fest.
      datenVergessen();
      stand(T("settings.refreshChecking", "Verbindung prüfen …"), .05);
      resolveBase().then(loadManifest).then(function () {
        var plats = livePlatforms().filter(function (p) {
          return isEnabled(p.key);
        });
        if (!plats.length) {
          stand(T("settings.refreshNoPlatforms", "Keine Plattform aktiviert."), 1);
          return 0;
        }
        var fertig = 0, kaputt = 0;
        var fortschritt = function (n) {
          return fill(T("settings.refreshProgress", "Lade {n} von {total} …"),
                      { n: n, total: plats.length });
        };
        stand(fortschritt(0), .1);
        return Promise.all(plats.map(function (p) {
          return loadPlatformData(p.key).then(function (arr) {
            return arr.length;
          }, function () { kaputt++; return 0; }).then(function (n) {
            fertig++;
            stand(fortschritt(fertig), .1 + .9 * (fertig / plats.length));
            return n;
          });
        })).then(function (zahlen) {
          var summe = zahlen.reduce(function (a, b) { return a + b; }, 0);
          stand(fill(T("settings.refreshDone", "{n} Petitionen geladen"),
                     { n: nf.format(summe) }) +
            (kaputt ? " · " + fill(T("settings.refreshBroken",
                                     "{n} Quelle(n) nicht erreichbar"),
                                   { n: kaputt }) : ""), 1);
          return summe;
        });
      }).then(function () {
        state.lastRefresh = new Date().toISOString();
        /* Kurz stehen lassen, damit die Fertigmeldung lesbar ist — ohne die
           Pause waere der Umbau genauso unsichtbar wie vorher. Danach neu
           zeichnen UND zurueckrollen: render() setzt sonst an den Anfang,
           und genau das hat der Nutzer als „springt nach oben" gemeldet. */
        var y = window.scrollY;
        setTimeout(function () { render(); window.scrollTo(0, y); }, 1200);
      }).catch(function () {
        refreshRow.dataset.laeuft = "";
        stand(T("settings.refreshFailed", "Nicht erreichbar."), 0);
      });
    });
    content.appendChild(refreshRow);

    /* ⚠️ Ausgesetzt, nicht entfernt (Nutzerwunsch 6.8.2026: „das versteht man
       schlecht … die Quelle soll immer festgeschrieben sein"). Der ganze Block
       bleibt stehen; ZEIGE.datenquelle auf `true` bringt ihn unverändert
       zurück. Solange er ruht, steht die Quelle auf QUELLE_FEST — und der in
       localStorage gespeicherte Wert wird bewusst übergangen, sonst hinge ein
       früher gewählter Wert unsichtbar nach.
       Was ohne Verbindung passiert, erklärt jetzt der Offline-Hinweis am
       unteren Rand statt dieses Umschalters. */
    if (ZEIGE.datenquelle) {
    content.appendChild(el('<div class="srow__lbl">' +
      esc(T("settings.source", "Datenquelle")) + "</div>"));
    content.appendChild(segControl(T("settings.source", "Datenquelle"),
      [[AUTO, T("settings.srcAuto", "Automatisch"), "fa-wand-magic-sparkles"],
       [BUNDLED_BASE, T("settings.srcBundled", "Mitgeliefert"), "fa-box-archive"],
       [LIVE_BASE, T("settings.srcLive", "Live"), "fa-cloud-arrow-down"]],
      state.baseSetting,
      function (v) {
        state.baseSetting = v;
        merken("dataBase", v);
        reloadData();     // zeichnet die Einstellungen samt Hinweis neu
      }));
    content.appendChild(el('<div class="srow__note">' + esc(
      state.baseSetting === AUTO
        ? fill(T("settings.sourceNoteAuto",
                 "Aktiv: {aktiv}{grund}. „Automatisch“ nimmt die " +
                 "tagesaktuellen Daten, wenn sie erreichbar und neuer sind " +
                 "als die mitgelieferten."),
               { aktiv: state.baseAuto === "live"
                          ? T("settings.srcLive", "Live")
                          : T("settings.srcBundled", "Mitgeliefert"),
                 grund: baseWhyText() ? " – " + baseWhyText() : "" })
        : state.baseSetting === BUNDLED_BASE
          ? T("settings.sourceNoteBundled",
              "Nur die Daten aus dem App-Paket. Sie veralten, bis eine neue " +
              "Fassung der App kommt.")
          : T("settings.sourceNoteLive",
              "Immer aus dem Netz. Ohne Verbindung greift die App auf die " +
              "mitgelieferten Daten zurück.")
      ) + "</div>"));
    content.appendChild(setRow("fa-database",
      T("settings.sourceCustom", "Eigene Quelle"),
      isRemote(state.baseSetting) && state.baseSetting !== LIVE_BASE
        ? state.baseSetting
        : T("settings.sourceCustomHint", "Für Tests: eigener Basis-Ordner"),
      { end: '<i class="fa-solid fa-chevron-right srow__go"></i>',
        onClick: function () {
          var v = prompt(T("settings.sourcePrompt",
            "URL der Datenquelle (Basis-Ordner mit manifest.json):"),
            state.base);
          if (v == null) return;
          state.baseSetting = v.trim() || DEFAULT_BASE;
          merken("dataBase", state.baseSetting);
          reloadData();
        } }));
    }   // Ende ZEIGE.datenquelle

    /* Eigener Abschnitt (Nutzerentscheidung 12.8.2026). „Über die App" stand
       unter „Daten", weil dort zufällig der letzte Platz frei war — mit dem
       Datenstand der App hat es aber nichts zu tun. */
    content.appendChild(setSection(T("settings.sections.about", "Über")));

    /* „Über die App" klappt an Ort und Stelle auf. Bis zum 12.8.2026 war es ein
       alert(); der WebView zeigt dafür seinen SYSTEM-Dialog, und der setzt
       immer „Auf der Seite <adresse> steht:" darüber (Nutzerfrage: warum steht
       das da?). Die Adresse ist nur der virtuelle Host des
       WebViewAssetLoader — erklären lässt sich das dem Leser trotzdem nicht,
       und für Angaben wie Fassung oder Datenstand war in einem Textkasten
       ohnehin kein Platz.
       ⚠️ Der Pfeil zeigt jetzt nach UNTEN und dreht sich beim Aufklappen: er
       verspricht damit „hier geht etwas auf" statt „hier geht es weiter". */
    var aboutBox = aboutPanel();
    var aboutRow = setRow("fa-circle-info",
      T("settings.about", "Über die App"), null,
      { end: '<i class="fa-solid fa-chevron-down srow__go"></i>',
        onClick: function () {
          var auf = !aboutBox.classList.contains("open");
          aboutBox.classList.toggle("open", auf);
          aboutRow.classList.toggle("srow--open", auf);
          aboutRow.setAttribute("aria-expanded", auf ? "true" : "false");
        } });
    aboutRow.setAttribute("aria-expanded", "false");
    content.appendChild(aboutRow);
    content.appendChild(aboutBox);

    // ---- Zurücksetzen --------------------------------------------------------
    content.appendChild(setSection(T("settings.sections.reset", "Zurücksetzen")));
    content.appendChild(el('<div class="srow__note">' +
      esc(T("reset.intro", "")) + "</div>"));

    var wizRow = setRow("fa-wand-magic-sparkles",
      T("reset.wizard", "Ersteinrichtung neu starten"),
      T("reset.wizardHint", "Sprachen und Plattformen erneut auswählen"),
      { end: '<i class="fa-solid fa-chevron-right srow__go"></i>',
        onClick: function () { startWizard(); } });
    content.appendChild(wizRow);

    var hintRow = setRow("fa-circle-question",
      T("reset.hints", "Hilfe-Hinweise zurücksetzen"),
      T("reset.hintsHint", "Ausgeblendete Hinweise wieder anzeigen"),
      { end: '<i class="fa-solid fa-arrow-rotate-left srow__go"></i>' });
    hintRow.addEventListener("click", function () {
      HINT_KEYS.forEach(function (k) { LS.removeItem(k); });
      hintRow.classList.add("srow--done");
      hintRow.querySelector(".srow__s").textContent =
        T("reset.hintsDone", "Zurückgesetzt – die Hinweise erscheinen wieder.");
      hintRow.querySelector(".srow__go").className = "fa-solid fa-check srow__go";
      /* Neu zeichnen, damit der Favoriten-Hinweis sofort wieder auftaucht: er
         steht auf DIESER Seite, ohne Neuzeichnen bliebe die Rückmeldung
         behauptet statt sichtbar. Verzögert, damit der Haken kurz zu sehen ist. */
      setTimeout(render, 900);
    });
    content.appendChild(hintRow);

    content.appendChild(renderDangerZone());
  }

  // Doppelt abgesicherter Bereich: erst aufklappen, dann bewusst bestätigen.
  function renderDangerZone() {
    var box = el('<div class="danger">' +
      '<button class="danger__head" type="button" aria-expanded="false">' +
      '<span class="srow__ic"><i class="fa-solid fa-triangle-exclamation"></i></span>' +
      '<span class="srow__body"><span class="srow__t">' +
      esc(T("reset.all", "Alle Daten zurücksetzen")) + "</span>" +
      '<span class="srow__s">' +
      esc(T("reset.allHint", "Löscht alles, was du in der App gesammelt hast")) +
      "</span></span>" +
      '<i class="fa-solid fa-chevron-down srow__go"></i></button>' +
      '<div class="danger__body"></div></div>');
    var body = box.querySelector(".danger__body");
    box.querySelector(".danger__head").addEventListener("click", function () {
      klappen(this, box, !box.classList.contains("open"));
    });

    body.appendChild(el('<div class="danger__warn"><b>' +
      esc(T("reset.allWarnTitle", "Das lässt sich nicht rückgängig machen.")) +
      "</b><p>" +
      esc(T("reset.allWarnText",
            "Gelöscht werden: Favoriten, unterzeichnete Petitionen, Archiv, " +
            "deine Plattform-Auswahl sowie Name und Profilbild.")) +
      "</p></div>"));

    // Zusatzabfrage: erst das Häkchen macht den Knopf scharf.
    var confirmLabel = T("reset.allConfirmLabel",
      "Ja, ich möchte alle meine Daten löschen.");
    var chk = el('<label class="danger__check"><input type="checkbox">' +
      "<span>" + esc(confirmLabel) + "</span></label>");
    var go = el('<button class="danger__btn" type="button" disabled>' +
      '<i class="fa-solid fa-trash-can"></i> ' +
      esc(T("reset.allConfirmBtn", "Endgültig löschen")) + "</button>");
    chk.querySelector("input").addEventListener("change", function () {
      go.disabled = !this.checked;
    });
    go.addEventListener("click", function () {
      /* Eigener Dialog statt window.confirm — dieselbe Machart wie die
         Beenden-Nachfrage (qboxFragen). window.confirm funktioniert im WebView
         durchaus, zeigt aber die Herkunfts-URL und folgt der SYSTEM-Sprache,
         nicht der in den Einstellungen gewählten.
         ⚠️ Der Umbau macht aus einer synchronen Abfrage einen Rückruf: alles
         nach der Bestätigung MUSS in onJa stehen. Ein `return` wie beim alten
         `if (!confirm(...)) return;` gäbe es hier nicht mehr — es käme zu spät
         und löschte trotzdem.
         gefahr: true färbt den Knopf in die Warnfarbe; anders als beim Beenden
         geht hier wirklich alles verloren. */
      qboxFragen({
        titel: T("reset.allWarnTitle", "Wirklich alles löschen?"),
        /* Die Frage steht in der Überschrift, hier gehört die AUFZÄHLUNG hin —
           was genau verloren geht. Der Systemdialog konnte beides nur
           aneinandergeklebt in einem Textblock zeigen. */
        text: T("reset.allWarnText",
                "Dabei werden unwiderruflich gelöscht: deine Favoriten, alle " +
                "als unterzeichnet markierten Petitionen, das Archiv, deine " +
                "Plattform-Auswahl sowie Name und Profilbild. Die App startet " +
                "anschließend neu wie beim ersten Mal."),
        nein: T("reset.cancel", "Abbrechen"),
        ja: T("reset.allConfirmBtn", "Endgültig löschen"),
        gefahr: true,
        onJa: function () {
          wipeEverything();
          box.classList.add("danger--done");
          body.innerHTML = '<div class="danger__done"><i class="fa-solid fa-check"></i> ' +
            esc(T("reset.doneToast", "Alle Daten wurden gelöscht.")) + "</div>";
          setTimeout(function () { startWizard(); }, 900);
        }
      });
    });
    body.appendChild(chk);
    body.appendChild(go);
    return box;
  }

  // Löscht restlos alles, was die App lokal abgelegt hat.
  function wipeEverything() {
    BACKUP_KEYS.concat([PREFS_KEY]).forEach(function (k) { LS.removeItem(k); });
    state.enabled = null;
    state.favorites = new Set();
    state.signed = new Map();
    state.archived = new Set();
    state.prefs = defaultPrefs();
    state.baseSetting = DEFAULT_BASE;   // zurück auf "auto"
    savePrefs();
    applyTheme();
    applyLayout();
  }

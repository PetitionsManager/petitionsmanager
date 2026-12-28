  // ---- Ersteinrichtung (Wizard) ----------------------------------------------
  /* Beim ersten Start: Begrüßung → Sprachen → Farbdesign+Layout → Plattformen
     → Benachrichtigungen+Bilder → Fertig. Liegt als Overlay über der App,
     damit auch die Fußleiste verdeckt ist.

     ⚠️ Am 12.8.2026 von drei auf fünf gezählte Schritte erweitert
     (Nutzerwunsch). Die Schrittzahl steckt an VIER Stellen in renderWizard():
     TOTAL, die Fortschrittspunkte, isLast und die Sperren am „Weiter"-Knopf.
     Sie hängen jetzt alle an TOTAL, damit ein sechster Schritt nicht wieder
     drei Zahlen von Hand nachzieht. */
  /* Auswahl während des Wizards.
       langs   – die in Schritt 1 gewählten Sprachen
       plats   – die angehakten Plattformen (das Ergebnis)
       gesehen – Sprachen, deren Plattformen schon einmal vorausgewählt wurden
       manuell – Plattformen, die der Nutzer SELBST an- oder abgetippt hat
     `manuell` ist der Vorrang-Vermerk: nur damit lässt sich „vom Sprachwechsel
     gesetzt" von „vom Nutzer entschieden" unterscheiden. Ohne ihn würde jeder
     Sprachwechsel die Handauswahl überfahren — und im Ausklapper wäre keine
     einzelne fremdsprachige Plattform dauerhaft mitzunehmen. */
  var wizardSel = { langs: null, plats: null, gesehen: null, manuell: null,
                   langsManuell: false,
                   /* Landachse (4.9.2026), Zwilling zu langs/langsManuell.
                      Bewusst ein EIGENES Feld und kein Anhängsel an langs:
                      Sprache und Land sind zwei Fragen, und sie zu vermengen
                      war genau der Fehler, der am 30.8.2026 elf deutsch-
                      sprachige Petitionen aus Österreich verwarf. */
                   lands: null, landsManuell: false,
                   /* Welche Länder sind AUFGEKLAPPT. Muss ein Neuzeichnen
                      überleben: seit der Länder-Chip den Schritt neu zeichnet
                      (sonst blieben die Kacheln darunter veraltet), klappte
                      sonst bei jedem Klick alles wieder zu. */
                   landOffen: null };

  /* ⚠️ 11.8.2026 umgestellt (Nutzerentscheidung): Schritt 1 fragt nach der
     HAUPTSPRACHE einer Plattform, nicht mehr danach, welche Übersetzungen sie
     mitbringt. Vorher stand hier platLanguages(); „Englisch" umfasste damit
     sechs Plattformen, weil sechs englische Fassungen ihrer deutschen
     Petitionen anbieten.

     Der Grund für die Umstellung ist die geplante Richtung: Plattformen wie
     Avaaz oder Change.org sollen künftig je Sprache EINEN eigenen Eintrag
     bekommen (deutsch, englisch, später weitere). Sprache wird damit eine
     Auswahldimension über Plattform-EINTRÄGE — und die Frage „welche Sprache
     hat dieser Eintrag?" ist genau p.language. Übersetzungen bleiben davon
     unberührt: platLanguages() lebt weiter und trägt die zweite Flagge an der
     Kachel (siehe dort), nur die AUSWAHL hängt nicht mehr daran.

     Heute ergibt das: Deutsch = zehn Plattformen, Englisch = Europarl.
     platMainLanguage() steht oben bei platLanguages(), weil auch die
     Einstellungen danach gliedern. */
  function wizardLanguages() {
    var seen = {};
    livePlatforms().forEach(function (p) { seen[platMainLanguage(p)] = true; });
    return Object.keys(seen).sort(function (a, b) {
      return langRank(a) - langRank(b) || a.localeCompare(b);
    });
  }

  /* Vorbelegung der PLATTFORM-Sprache aus der OBERFLÄCHEN-Sprache
     (Nutzerwunsch 12.8.2026: „wer Englisch wählt, soll auch englisch
     vorausgewählte Plattformen bekommen, genauso bei Deutsch").

     Vorher stand hier fest „de", unabhängig davon, was auf dem
     Begrüßungsbildschirm gewählt wurde — wer auf Englisch umstellte, bekam
     trotzdem die deutschen Plattformen vorgeschlagen.

     ⚠️ Zwei verschiedene Sprachen, die man auseinanderhalten muss:
     state.prefs.lang ist die Sprache der OBERFLÄCHE, wizardSel.langs die der
     PLATTFORMEN. Sie fallen nur zufällig zusammen; deshalb der Abgleich gegen
     wizardLanguages(), das aus p.language kommt (platMainLanguage) und nicht
     aus den Übersetzungen.

     Rückfall, wenn es zur Oberflächensprache gar keine Plattform gibt: erst
     Deutsch, dann die erste vorhandene. Sonst stünde der Assistent mit einer
     leeren Auswahl da. */
  function wizardSprachvorwahl() {
    if (wizardSel.langsManuell) return;   // Handauswahl in Schritt 1 gewinnt
    var da = wizardLanguages();
    var ui = state.prefs.lang || STANDARDSPRACHE;
    /* Ein Gerät ohne Deutsch: die App ist englisch, die Petitionen kommen in
       der ersten Gerätesprache, zu der es welche gibt – auch wenn Englisch
       dahinter steht, denn das hängen viele Browser von selbst an
       (Nutzerentscheidung 28.12.2026). Nur bei der Ersteinrichtung und nur,
       bis jemand auf dem Begrüßungsbildschirm selbst eine Sprache antippt. */
    var geraet = geraeteSprachen();
    if (!state.prefs.wizardDone && !wizardSel.uiGewaehlt &&
        geraet.indexOf("de") < 0)
      ui = geraet.filter(function (s) { return da.indexOf(s) >= 0; })[0] || ui;
    var wahl = da.indexOf(ui) >= 0 ? ui
             : (da.indexOf("de") >= 0 ? "de" : da[0]);
    wizardSel.langs = new Set(wahl ? [wahl] : []);
    // Die Plattform-Vorauswahl muss neu greifen, sonst bliebe sie beim Alten.
    wizardSel.gesehen = new Set();
    /* ⚠️⚠️ Und die LÄNDERvorwahl mit. Welche Länder überhaupt zur Wahl stehen,
       hängt an der Sprache (landRelevant) — nach einem Sprachwechsel passt eine
       Auswahl, die für die alte Sprache getroffen wurde, nicht mehr.

       Gemessen am 4.9.2026: der Assistent startet mit der GERÄTEsprache. Auf
       einem en-US-Gerät stand damit Englisch, und Deutschland war dort gar
       nicht im Angebot. Wer dann auf dem Begrüßungsbildschirm „Deutsch" wählte,
       behielt die englische Ländervorwahl — Deutschland blieb ABGEWÄHLT,
       obwohl es die 5 stärksten Einträge stellt.

       wizardLandvorwahl() kehrt bei Handauswahl von selbst um (landsManuell),
       eine bewusste Wahl wird also nicht überfahren. */
    if (wizardSel.lands) wizardLandvorwahl();
  }

  /* ---- Landachse im Assistenten (4.9.2026) --------------------------------
     Welche Länder stehen überhaupt zur Wahl? Abgeleitet aus dem, was die
     Einträge WIRKLICH führen — nie aus einer festen Liste, sonst stünde ein
     Land im Selektor, zu dem es keine einzige Petition gibt.

     ⚠️ Einträge mit scope "mehrere", deren Länderliste leer ist (heute
     openPetition und foodwatch), steuern hier NICHTS bei. Das ist richtig: sie
     lassen sich keinem Land zuordnen, also dürfen sie auch keins in die Liste
     bringen. Ausgeblendet werden sie deswegen trotzdem nicht — das entscheidet
     platPasstZuLand(). */
  /* Zählt dieser Eintrag für den Länderschritt mit?

     ⚠️⚠️ Nur, wenn seine Sprache in Schritt 1 gewählt wurde. Ohne diese
     Bedingung bot der Länderschritt am 4.9.2026 „Frankreich" an, obwohl nur
     Deutsch gewählt war — FR kommt einzig von `foodwatch_fr`, und der ist
     französischSPRACHIG. Wer Deutsch + Frankreich wählte, bekam eine LEERE
     Schnittmenge: kein einziger deutschsprachiger Eintrag führt FR.
     (Nutzerfrage: „gibt es für frankreich deutsch petitionen?" — nein.)

     Der Länderschritt kommt NACH dem Sprachschritt, die Auswahl steht hier
     also fest. Umgekehrt ginge es nicht. */
  function landRelevant(p) {
    if (!wizardSel.langs || !wizardSel.langs.size) return true;
    return wizardSel.langs.has(platMainLanguage(p));
  }

  /* Gehört dieser Eintrag unter diesen Länder-Chip?

     ⚠️ EINE Funktion für drei Verwendungen: die Chip-Liste, die Zahl am Chip
     und die Kacheln darunter. Drei Kopien derselben Bedingung wären drei
     Gelegenheiten, sie auseinanderlaufen zu lassen — und das fiele erst auf,
     wenn eine Zahl nicht zur Liste darunter passt.

     Die drei Zweige müssen sich zu ALLEN Einträgen ergänzen: ein Eintrag, der
     in keinen fällt, wäre unsichtbar und trotzdem dauerhaft angewählt. */
  function platGehoertZuLand(p, code) {
    if (!landRelevant(p)) return false;
    if (code === LAND_INTL) return platLandneutral(p);
    if (platLandneutral(p)) return false;
    var da = platCountries(p);
    if (code === LAND_UNERHOBEN) return !da.length;
    return da.indexOf(code) >= 0;
  }

  function wizardCountries() {
    var seen = {};
    livePlatforms().forEach(function (p) {
      if (!landRelevant(p)) return;
      if (platLandneutral(p)) { seen[LAND_INTL] = true; return; }
      var da = platCountries(p);
      /* Mehrländrig, aber ohne erhobenes Land: eigener Chip statt gar keiner.
         Vorher steuerten diese Einträge NICHTS bei — die Summe der Chips war
         dadurch kleiner als die Zahl der Plattformen (14 von 17), ohne dass
         irgendwo stand, wo die fehlenden geblieben sind. */
      if (!da.length) { seen[LAND_UNERHOBEN] = true; return; }
      da.forEach(function (c) { seen[c] = true; });
    });
    return Object.keys(seen).sort(function (a, b) {
      return landRank(a) - landRank(b) || a.localeCompare(b);
    });
  }

  /* Die Region des Geräts — anders als systemSprache(), die sie WEGWIRFT
     (`de-AT` → `de`). Genau dieser abgeschnittene Teil ist hier die Antwort:
     wer sein Gerät auf de-AT stehen hat, ist Österreicher und soll nicht
     Deutschland vorausgewählt bekommen. */
  function systemLand() {
    var liste = (navigator.languages && navigator.languages.length)
      ? navigator.languages : [navigator.language || ""];
    for (var i = 0; i < liste.length; i++) {
      var m = /^[a-z]{2,3}[-_]([A-Za-z]{2})$/.exec(String(liste[i] || ""));
      if (m) return m[1].toUpperCase();
    }
    return null;
  }

  /* Vorbelegung der Länderauswahl.

     ⚠️ „International" ist IMMER dabei. Ohne diese Zeile verlöre ein frisch
     eingerichteter Nutzer acht der 17 Einträge (Avaaz, WeMove, Ekō, 350.org je
     de/en) — sie führen an der Quelle kein Land und fielen aus jeder Länder-
     auswahl heraus. Sie sind abwählbar, aber nicht versehentlich. */
  function wizardLandvorwahl() {
    if (wizardSel.landsManuell) return;   // Handauswahl im Landschritt gewinnt
    var da = wizardCountries();
    var region = systemLand();
    var wahl = [];
    /* ⚠️ Die Geräteregion zählt nur, wenn sie auch Bestand hat. Ohne die
       zweite Bedingung genügte EINE australische Petition, damit ein Gerät mit
       australischer Region die ganze Einrichtung auf Australien stellt — und
       der Nutzer sähe eine fast leere App, ohne zu wissen warum. */
    if (region && da.indexOf(region) >= 0 && landBestand(region) >= LAND_MINDEST)
      wahl.push(region);
    else if (da.indexOf("DE") >= 0) wahl.push("DE");
    /* Ist die eigene Region das EINZIGE Land dieser Sprache, zählt sie auch mit
       kleinem Bestand: sonst fehlte einem französischen Gerät foodwatch. */
    else if (region && da.filter(function (c) {
      return c !== LAND_INTL && c !== LAND_UNERHOBEN; }).join() === region)
      wahl.push(region);
    if (da.indexOf(LAND_INTL) >= 0) wahl.push(LAND_INTL);
    /* Ebenfalls vorausgewählt, aus demselben Grund wie „Ohne Landangabe":
       sonst verlöre ein frisch eingerichteter Nutzer openPetition mit 2.140
       Petitionen, nur weil wir deren Land nicht erhoben haben. */
    if (da.indexOf(LAND_UNERHOBEN) >= 0) wahl.push(LAND_UNERHOBEN);
    // Rückfall: gäbe es weder die Region noch DE noch International, stünde der
    // Assistent mit leerer Auswahl und totem „Weiter" da.
    if (!wahl.length && da.length) wahl.push(da[0]);
    wizardSel.lands = new Set(wahl);
    wizardSel.gesehen = new Set();
  }

  function startWizard() {
    state.wizardStep = 0;
    wizardSel.langsManuell = false;
    wizardSel.landsManuell = false;
    wizardSel.uiGewaehlt = false;
    wizardSprachvorwahl();
    wizardLandvorwahl();
    if (state.prefs.laender) {        // erneut geöffnet: die eigene Wahl zeigen
      wizardSel.lands = new Set(state.prefs.laender.concat(
        Array.from(wizardSel.lands).filter(function (c) {
          return c === LAND_INTL || c === LAND_UNERHOBEN; })));
      wizardSel.landsManuell = true;
    }
    wizardSel.plats = new Set(state.enabled === null
      ? livePlatforms().map(function (p) { return p.key; })
      : Array.from(state.enabled));
    wizardSel.landOffen = new Set();  // aufgeklappte Länder im Landschritt
    wizardSel.gesehen = new Set();   // Sprachen, deren Plattformen schon vorausgewählt wurden
    wizardSel.manuell = new Set();   // von Hand an-/abgetippte Plattformen
    renderWizard();
    wizardEintragLegen();
  }

  /* ---- Zurücktaste im Assistenten (11.8.2026) -----------------------------
     Vorher schloss ein Rückschritt den Assistenten sofort — aus Schritt 3
     heraus war die halbe Einrichtung weg. Jetzt geht die Zurücktaste Schritt
     für Schritt zurück und schließt erst auf dem Begrüßungsbildschirm.

     ⚠️ Umgesetzt mit GENAU EINEM History-Eintrag, der bei jedem abgefangenen
     Rückschritt erneuert wird — nicht mit einem Eintrag je Schritt. Ein
     Eintrag je Schritt wäre naheliegender, hinterließe beim „Überspringen"
     aber drei tote Einträge: die Zurücktaste täte danach dreimal scheinbar
     nichts, bevor die App reagiert.

     wizardEintrag sagt, ob unser Eintrag noch auf dem Stapel liegt. Ohne
     dieses Wissen ließe sich „der Browser hat ihn gerade verbraucht" (popstate)
     nicht von „wir räumen ihn selbst ab" (Überspringen/Fertig) unterscheiden,
     und einer der beiden Fälle würde doppelt zurückgehen. */
  var wizardEintrag = false;      // liegt unser History-Eintrag noch auf dem Stapel?
  var wizardRuecknahme = false;   // true, während closeWizard() ihn selbst abräumt

  function wizardEintragLegen() {
    try { history.pushState({ pmWizard: true }, ""); wizardEintrag = true; }
    catch (e) { /* ohne History-API bleiben die Knöpfe im Assistenten */ }
  }

  /* zielListe=false lässt die Ansicht stehen, aus der der Assistent geöffnet
     wurde. Das gilt für GENAU EINEN Ausgang: die Zurücktaste auf dem
     Begrüßungsbildschirm. „Zurück" heißt zurück — dort auf die Liste zu
     springen wäre keine Rücknahme, sondern eine neue Navigation.

     Alle anderen Ausgänge sind ein ABSCHLUSS und führen auf die Liste
     (Nutzerwunsch 12.8.2026): Fertig, Überspringen und der Import. Wer den
     Assistenten aus den Einstellungen heraus geöffnet hatte, landete sonst
     wieder in den Einstellungen und bekam von seiner frischen Auswahl nichts
     zu sehen.

     goHome() statt nur state.tab: es räumt zusätzlich Plattform-, Kategorie-
     und Tag-Filter weg. Nach einer neuen Plattform-Auswahl wäre ein noch
     stehender Filter aus der Zeit davor das Erste, was man sieht — und er
     könnte auf eine Plattform zeigen, die man gerade abgewählt hat. */
  /* `alle` sind die Länder, die zur Auswahl standen. Wer jedes davon nimmt, will
     keine Einschränkung, auch nicht für Länder, die erst später dazukommen. */
  function landwahlSetzen(wahl, alle) {
    var echt = function (c) { return /^[A-Z]{2}$/.test(c); };
    wahl = wahl.filter(echt); alle = alle.filter(echt);
    state.prefs.laender = wahl.length && alle.some(function (c) {
      return wahl.indexOf(c) < 0; }) ? wahl : null;
    savePrefs();
  }

  function closeWizard(save, zielListe) {
    if (save) {
      state.enabled = new Set(wizardSel.plats);
      saveEnabled();
      if (wizardSel.lands) landwahlSetzen(Array.from(wizardSel.lands),
                                          wizardCountries());
    } else if (!state.prefs.wizardDone && state.enabled === null) {
      /* Beim ersten Start übersprungen: nicht alle Plattformen in dreizehn
         Sprachen, sondern die Vorauswahl nach Sprache und Land. */
      var vor = livePlatforms().filter(function (p) {
        return wizardSel.langs.has(platMainLanguage(p)) &&
               platPasstZuLand(p, wizardSel.lands);
      }).map(function (p) { return p.key; });
      if (wizardSel.manuell.size) vor = Array.from(wizardSel.plats);
      if (vor.length) { state.enabled = new Set(vor); saveEnabled(); }
    }
    state.prefs.wizardDone = true;
    savePrefs();
    var ov = document.getElementById("wizard");
    if (ov) ov.remove();
    var app = document.querySelector(".app");
    if (app) app.removeAttribute("inert");
    document.body.classList.remove("wizard-open");
    /* Eigenen Eintrag abräumen, wenn er noch steht (Überspringen/Fertig).
       Sonst bräuchte die Zurücktaste danach einen Leerschritt, bevor sie die
       App überhaupt erreicht. Kommt der Aufruf AUS popstate, ist der Eintrag
       schon verbraucht und wizardEintrag steht auf false — dann passiert hier
       nichts, und genau darum geht es. */
    if (wizardEintrag) {
      wizardEintrag = false;
      wizardRuecknahme = true;
      try { history.back(); } catch (e) { wizardRuecknahme = false; }
    }
    // goHome() zeichnet selbst und scrollt nach oben – kein zweites render().
    if (zielListe === false) render();
    else goHome();
    fokusAnsicht();
  }

  function renderWizard() {
    var old = document.getElementById("wizard");
    /* Jeder Tipp auf eine Auswahl zeichnet den Schritt neu. Der Fokus kehrt an
       denselben Knopf zurück; bei einem neuen Schritt beginnt er am Titel. */
    var BEDIENBAR = "button, input, select, a[href]";
    var platz = old && Number(old.dataset.schritt) === state.wizardStep
      ? Array.prototype.indexOf.call(old.querySelectorAll(BEDIENBAR),
                                     document.activeElement) : -1;
    if (old) old.remove();
    document.body.classList.add("wizard-open");
    var app = document.querySelector(".app");
    if (app) app.setAttribute("inert", "");

    /* Gezählte Schritte OHNE die Begrüßung (die trägt keine Punkte):
       1 Sprachen · 2 Länder · 3 Farbdesign+Layout · 4 Plattformen ·
       5 Benachrichtigungen+Bilder · 6 Fertig.

       ⚠️ 4.9.2026 von 5 auf 6: der Länderschritt ist dazwischengerutscht, und
       damit haben sich die Nummern ALLER folgenden Schritte verschoben. Die
       Zweige unten hängen an `step === n` — wer hier eine Zahl ändert, muss
       jede einzelne mitziehen, auch die beiden Sperren am „Weiter"-Knopf ganz
       unten (Sprachen bei 1, Länder bei 2, Plattformen bei 4). */
    var TOTAL = 5;
    var step = state.wizardStep;
    var ov = el('<div class="wiz" id="wizard" role="dialog" aria-modal="true" ' +
      'aria-labelledby="wiz-t" data-schritt="' + step + '"><div class="wiz__inner">' +
      '<div class="wiz__top"></div>' +
      '<div class="wiz__main"></div>' +
      '<div class="wiz__foot"></div></div></div>');
    var top = ov.querySelector(".wiz__top");
    var main = ov.querySelector(".wiz__main");
    var foot = ov.querySelector(".wiz__foot");

    // Kopf: Fortschrittspunkte + Überspringen
    if (step > 0) {
      var dots = '<div class="wiz__dots">';
      for (var i = 1; i <= TOTAL; i++)
        dots += '<span class="wiz__dot' + (i <= step ? " on" : "") + '"></span>';
      dots += "</div>";
      top.innerHTML = dots +
        '<span class="wiz__step">' +
        esc(fill(T("wizard.stepOf", "Schritt {n} von {total}"),
                 { n: step, total: TOTAL })) + "</span>";
    }
    var skip = el('<button class="wiz__skip" type="button">' +
      esc(T("wizard.skip", "Überspringen")) + "</button>");
    skip.addEventListener("click", function () { closeWizard(false); });
    top.appendChild(skip);

  /* ---- Plattformauswahl (4.9.2026 aus Schritt 4 hierher gezogen) ---------
     Nutzerwunsch: "schritt 4 soll wegfallen und in schritt 2 aufgenommen
     werden (aufklapper)". Der Rumpf ist unveraendert uebernommen; die
     Parameter heissen deshalb weiter `main` und `foot`.

     Sinn der Zusammenlegung: Land und Plattformen sind DIESELBE Frage in zwei
     Schaerfegraden — "woher" und "von wem genau". Wer die Vorauswahl
     akzeptiert, klappt gar nicht erst auf. */
  function plattformAuswahl(foot) {
      /* ---- Gliederung nach Sprache (Nutzerwunsch 11.8.2026) ---------------
         Schritt 2 FILTERT die anderen Sprachen nicht mehr weg, sondern legt
         sie eine Ebene tiefer: die in Schritt 1 gewählten Sprachen stehen
         oben und offen, alle übrigen darunter als eingeklappte Ausklapper,
         nach Sprache sortiert. Erreichbar bleibt damit alles — wer eine
         einzelne fremdsprachige Plattform mitnehmen will, muss nicht erst
         zurück in Schritt 1.

         Jede Gruppe trägt ihren Flaggenkreis (.flag, dieselbe runde Blende
         wie in der Hauptliste): ohne ihn liefen die Kacheln optisch in einem
         Block durch, und die Trennung wäre nur an der Überschrift zu ahnen. */
      var gruppen = {};
      livePlatforms().forEach(function (p) {
        var c = platMainLanguage(p);
        (gruppen[c] = gruppen[c] || []).push(p);
      });
      Object.keys(gruppen).forEach(function (c) {
        gruppen[c].sort(function (a, b) {
          return a.name.localeCompare(b.name, "de"); });
      });
      var nachRang = function (a, b) {
        return langRank(a) - langRank(b) || a.localeCompare(b); };
      var codesAn  = Object.keys(gruppen).filter(function (c) {
        return wizardSel.langs.has(c); }).sort(nachRang);

      /* Die Auswahl an die Sprachwahl angleichen — symmetrisch, und in beide
         Richtungen mit Vorrang für die Handauswahl (wizardSel.manuell).

         Nach oben: eine NEU gewählte Sprache bringt ihre Plattformen mit.
         Ohne das stünde ihre Gruppe zwar offen, aber vollständig abgehakt —
         wer in Schritt 1 Englisch dazunimmt, bekäme das Europaparlament
         angezeigt und trotzdem nicht geliefert, obwohl der Text darüber
         „alle sind vorausgewählt" verspricht.

         Nach unten: eine NICHT gewählte Sprache nimmt ihre Plattformen aus der
         Auswahl. Das muss ohne `gesehen` auskommen, weil die Startbelegung
         gar nicht aus einem Sprachwechsel stammt: startWizard() legt beim
         ersten Start ALLE Plattformen an. Genau daran ist eine frühere Fassung
         gescheitert — Europarl blieb angehakt, obwohl nur Deutsch gewählt war. */
      wizardSel.langs.forEach(function (c) {
        if (wizardSel.gesehen.has(c)) return;
        wizardSel.gesehen.add(c);
        (gruppen[c] || []).forEach(function (p) {
          if (!wizardSel.manuell.has(p.key) &&
              platPasstZuLand(p, wizardSel.lands)) wizardSel.plats.add(p.key);
        });
      });
      Object.keys(gruppen).forEach(function (c) {
        if (wizardSel.langs.has(c)) return;
        wizardSel.gesehen["delete"](c);
        gruppen[c].forEach(function (p) {
          if (!wizardSel.manuell.has(p.key)) wizardSel.plats["delete"](p.key);
        });
      });
      /* Dasselbe für die Landachse, und zwar QUER zu den Sprachgruppen: ein
         abgewähltes Land nimmt seine Plattformen aus der Auswahl, egal in
         welcher Sprachgruppe sie stehen. Ohne diesen Block wäre der
         Länderschritt bloße Zierde — die Kacheln blieben angehakt.

         ⚠️ Die Gegenrichtung („Land dazugewählt → Plattformen dazu") steckt
         schon oben: der Klick auf einen Landchip setzt wizardSel.gesehen
         zurück, womit die Sprachschleife erneut greift und ihr `platPasstZuLand`
         diesmal wahr wird. Ein zweiter Block hier würde die Handauswahl doppelt
         überfahren. */
      livePlatforms().forEach(function (p) {
        if (wizardSel.manuell.has(p.key)) return;
        if (!platPasstZuLand(p, wizardSel.lands)) wizardSel.plats["delete"](p.key);
      });
      /* ⚠️ Sicherheitsnetz: bleibt NICHTS ausgewählt, die gewählten Sprachen
         wieder vorauswählen. Sonst stünde ein deaktiviertes „Weiter" da, ohne
         dass irgendwo steht, warum — dieselbe Sackgasse, die die Sperre an
         den Kacheln gerade beseitigt hat, nur eine Ecke weiter.
         ⚠️ Auch hier gilt die Landwahl mit: ohne sie holte das Netz genau die
         Plattformen zurück, die der Block darüber gerade entfernt hat, und die
         Länderwahl wäre bei leerer Auswahl still wirkungslos. */
      if (!wizardSel.plats.size)
        codesAn.forEach(function (c) {
          gruppen[c].forEach(function (p) {
            if (platPasstZuLand(p, wizardSel.lands)) wizardSel.plats.add(p.key);
          }); });
      /* Letzte Reihe: passt zur Landwahl NICHTS, wäre die Auswahl trotz beider
         Netze leer. Dann gilt die Sprachwahl allein — lieber zu viel zeigen als
         den Nutzer in einem toten „Weiter" sitzen zu lassen. */
      if (!wizardSel.plats.size)
        codesAn.forEach(function (c) {
          gruppen[c].forEach(function (p) { wizardSel.plats.add(p.key); }); });

      /* Eine Kachel bauen. Steckt in einer Funktion, weil sie in beiden
         Bereichen gebraucht wird (oben offen, unten im Ausklapper) — zwei
         Kopien liefen beim nächsten Eingriff auseinander. */
      function wizPlatRow(p) {
        var on = wizardSel.plats.has(p.key);
        var color = platColor(p.key);
        var row = el('<button class="wplat' + (on ? " on" : "") + '" type="button"' +
          (color ? ' style="--brand:' + esc(color) + '"' : "") + ">" +
          platLogo(p.key, p.name) +
          '<span class="wplat__body"><span class="wplat__n">' + esc(p.name) +
          "</span><span class=\"wplat__m\">" +
          esc(fill(hatOffeneZahl(p) ? T("wizard.platOffen", "{n} offene Petitionen")
                                    : T("wizard.platCount", "{n} Petitionen"),
                   { n: nf.format(platZahl(p)) })) +
          /* Das Landzeichen sitzt IN der Meta-Zeile, nicht als eigene Zeile:
             die Kachel trägt schon Logo, Name und Zahl, eine vierte Zeile
             hätte die Liste auf mobilen Geräten unnötig gestreckt.
             null = das Manifest führt die Landachse noch nicht (siehe dort). */
          /* ⚠️ Bei MEHRLÄNDRIGEN Einträgen KEINE Flaggenkette. platLandZeichen()
             reiht sonst alle Länder aneinander — bei openPetition zehn Stück
             („🇦🇹🇦🇺🇧🇪🇨🇭🇩🇪🇪🇸🇭🇷…"), und das an einer Kachel, die ohnehin unter
             ihrem Land steht. Die Zahl darunter sagt dasselbe lesbar. */
          (function (z) {
            if (!z || (!platLandneutral(p) && platCountries(p).length > 1))
              return "";
            return '<span class="wplat__land" title="' + esc(z.titel) +
                   '">' + z.text + "</span>";
          })(platLandZeichen(p)) +
          /* ⚠️ Hinweis bei MEHRLÄNDRIGEN Einträgen (4.9.2026). Seit die
             Kacheln unter ihrem Land stehen, erscheint openPetition unter
             ZEHN Ländern — dieselbe Kachel, derselbe Schlüssel. Ein Klick
             wählt sie deshalb überall zugleich ab, und ohne diesen Satz wäre
             das eine böse Überraschung. Steht nur an der Kachel, nicht am
             Chip: die Zahl am Chip zählt Einträge, nicht Länder. */
          /* ⚠️ Einzahl und Mehrzahl getrennt. „auch in 1 weiteren Ländern"
             stand am 4.9.2026 wirklich so da (foodwatch, zwei Länder) — eine
             Zahl in einen festen Satz zu schieben geht bei 1 schief. */
          (function (n) {
            if (n <= 1) return "";
            var rest = n - 1;
            return '<span class="wplat__mehr">' + esc(fill(
              rest === 1 ? T("wizard.land.auchIn1", "auch in einem weiteren Land")
                         : T("wizard.land.auchIn", "auch in {n} weiteren Ländern"),
              { n: rest })) + "</span>";
          })(platLandneutral(p) ? 0 : platCountries(p).length) +
          "</span></span>" +
          '<span class="wplat__check"><i class="fa-solid fa-check"></i></span>' +
          "</button>");
        row.addEventListener("click", function () {
          /* Dieselbe Sperre wie bei den Sprachen eine Ebene höher: die LETZTE
             angewählte Plattform bleibt an, sonst deaktiviert sich „Weiter"
             und die Einrichtung sitzt fest. Hier ist die Sackgasse leichter
             zu erreichen als bei den Sprachen — es sind alle vorausgewählt,
             und wer sich seine eine Plattform heraussucht, wählt der Reihe
             nach ab und trifft dabei zwangsläufig die letzte.
             ⚠️ Die Sperre zählt über ALLE Gruppen, nicht je Gruppe: die letzte
             deutsche Plattform darf abgewählt werden, solange oben oder im
             Ausklapper noch eine andere an ist. Maßgeblich ist, was am Ende
             gespeichert wird, und das ist wizardSel.plats als Ganzes.
             ⚠️ Nicht mit den Schleifen oben verwechseln: die schalten
             Plattformen bei einem SPRACHWECHSEL um und dürfen dabei bis auf
             null leeren — das Sicherheitsnetz dort fängt es ab. */
          if (wizardSel.plats.has(p.key)) {
            if (wizardSel.plats.size <= 1) {
              row.classList.remove("wplat--locked");
              void row.offsetWidth;             // Neustart der Animation erzwingen
              row.classList.add("wplat--locked");
              return;
            }
            wizardSel.plats["delete"](p.key);
          } else wizardSel.plats.add(p.key);
          /* Ab jetzt gilt für diese Plattform die Entscheidung des Nutzers,
             nicht mehr die Sprachwahl. Auch beim ABWÄHLEN vermerken: sonst
             hakte ein Sprachwechsel sie wieder an. */
          wizardSel.manuell.add(p.key);
          row.classList.toggle("on", wizardSel.plats.has(p.key));
          foot.querySelector(".wiz__next").disabled = !wizardSel.plats.size;
        });
        row.addEventListener("animationend", function () {
          row.classList.remove("wplat--locked");
        });
        return row;
      }

      /* Eine Sprachgruppe. Machart und Kopfzeile kommen aus langSection() —
         demselben Bauteil, das die Einstellungen benutzen. Hier kommt nur
         .wiz__plats dazu, das die Kacheln als Spalte mit Abstand setzt. */
      /* ⚠️ 4.9.2026: die Gliederung nach SPRACHE ist hier entfallen. Die
         Kacheln stehen jetzt unter dem jeweiligen Länder-Button (Nutzerwunsch
         „die plattformen sollen direkt unter dem Button des Landes stehen").
         Was BLEIBT, ist alles oberhalb: die Vorbelegung aus Sprache und Land
         und die drei Sicherheitsnetze. Sie müssen laufen, egal wie gezeichnet
         wird — deshalb baut diese Funktion kein DOM mehr, sondern liefert nur
         den Kachelbauer zurück. */
      return wizPlatRow;
  }

    if (step === 0) {
      main.appendChild(el('<div class="wiz__hero">' +
        '<div class="wiz__mark"><i class="fa-solid fa-hand-holding-heart"></i></div>' +
        '<h1 class="wiz__title">' +
        esc(T("wizard.intro.title", "Willkommen im PetitionsManager")) + "</h1>" +
        '<p class="wiz__text">' +
        esc(T("wizard.intro.text",
              "Petitionen vieler Plattformen an einem Ort – such dir aus, " +
              "was du sehen möchtest.")) + "</p></div>"));

      /* OBERFLÄCHENSPRACHE auf dem Begrüßungsbildschirm (8.8.2026,
         Nutzerwunsch „bei der Einrichtung soll die Sprache ausgewählt werden
         können").

         Bewusst HIER und nicht als eigener Schritt: Der Assistent zählt
         TOTAL = 3, ein vierter Schritt hätte alle Nummern und die
         Fortschrittspunkte verschoben — viel Risiko für nichts. Vor allem
         aber gehört die Sprache VOR die erste Frage: Wer den Assistenten
         nicht lesen kann, soll ihn nicht erst durchklicken müssen, um ihn
         umzustellen. Vorbelegt ist sie mit der Systemsprache, die meisten
         tippen hier also gar nichts.

         ⚠️ NICHT verwechseln mit Schritt 1 („wizard.lang"): der fragt, welche
         PLATTFORM-Sprachen jemand sehen will (deutschsprachige, englisch-
         sprachige Petitionen) — eine ganz andere Frage. Die Namensähnlichkeit
         ist eine Falle; deshalb heißt dieser Block hier uiLang.

         renderWizard() nach der Wahl neu aufrufen, sonst bliebe der
         Assistent in der alten Sprache stehen, bis man weiterblättert. */
      var uiLang = el('<div class="wiz__langbar"></div>');
      SPRACHEN.forEach(function (s) {
        var an = (state.prefs.lang || STANDARDSPRACHE) === s.code;
        // Flagge im eigenen .flag-Span, wie im Sprachumschalter der
        // Einstellungen — sonst stünde hier ein quer laufendes Emoji.
        var b = el('<button class="seg__b' + (an ? " on" : "") +
          '" type="button"><span class="flag">' + s.flagge + "</span> " +
          esc(s.name) + "</button>");
        b.addEventListener("click", function () {
          state.prefs.lang = s.code; savePrefs(); applyLayout();
          wizardSel.uiGewaehlt = true;
          /* Die Plattform-Vorauswahl folgt der Oberflächensprache mit —
             es sei denn, in Schritt 1 wurde schon von Hand gewählt. */
          wizardSprachvorwahl();
          renderWizard();
        });
        uiLang.appendChild(b);
      });
      main.appendChild(uiLang);

      /* ---- Sicherung importieren statt einrichten (Nutzerwunsch 12.8.2026)
         „auf der ersten seite unter sprachen soll auch ein import button sein
         … der dann den Einrichtungsassistenten überspringt, weil alle
         informationen ja schon im import sind."

         Und genau so ist es: applyBackup() schreibt Plattform-Auswahl,
         Favoriten, unterschrieben/archiviert und prefs zurück — prefs trägt
         Sprache, Farbdesign, Layout und Benachrichtigungen. Jede Frage des
         Assistenten wäre danach eine Frage nach etwas, das schon
         beantwortet ist.

         ⚠️ closeWizard(FALSE), nicht true: true würde wizardSel.plats
         speichern — die Vorauswahl des Assistenten, die die eben
         eingespielte Plattform-Auswahl wieder überschriebe. Der Import hat
         state.enabled bereits gesetzt, hier ist nichts mehr zu sichern.
         Der Assistent gilt trotzdem als erledigt: das setzt closeWizard()
         unabhängig vom Argument.

         Die Rückmeldung bleibt bei einem FEHLER im Assistenten stehen, statt
         ihn zu schließen — eine fehlgeschlagene Datei darf nicht dazu
         führen, dass man ohne Einrichtung und ohne Erklärung in der App
         landet. */
      var imp = el('<div class="wiz__imp"><div class="wiz__imp-n">' +
        esc(T("wizard.importHint",
              "Du hast schon eine Sicherung? Dann übernehmen wir alles " +
              "daraus und du bist sofort fertig.")) + "</div></div>");
      var impNote = imp.querySelector(".wiz__imp-n");
      var impBtn = el('<button class="wiz__imp-b" type="button">' +
        '<i class="fa-solid fa-file-import"></i> ' +
        esc(T("wizard.importBtn", "Sicherung importieren")) + "</button>");
      var impFile = el('<input type="file" accept="application/json,.json" ' +
        'style="display:none">');
      impBtn.addEventListener("click", function () { impFile.click(); });
      impFile.addEventListener("change", function () {
        if (!impFile.files || !impFile.files[0]) return;
        var datei = impFile.files[0];
        // Vor dem Lesen leeren: sonst löst dieselbe Datei beim zweiten Anlauf
        // kein `change` mehr aus, und der Knopf wirkte kaputt.
        impFile.value = "";
        impBtn.disabled = true;
        importData(datei, function (ok, res) {
          impBtn.disabled = false;
          if (!ok) {
            imp.classList.add("wiz__imp--err");
            impNote.textContent = fill(T("io.importFailed",
              "Import fehlgeschlagen: {fehler}"), { fehler: res });
            return;
          }
          closeWizard(false);
        });
      });
      imp.appendChild(impBtn);
      imp.appendChild(impFile);
      main.appendChild(imp);

    } else if (step === 1) {
      main.appendChild(el('<h1 class="wiz__title">' +
        esc(T("wizard.lang.title", "In welchen Sprachen suchst du?")) + "</h1>" ));
      main.appendChild(el('<p class="wiz__text">' +
        esc(T("wizard.lang.text",
              "Wir zeigen dir nur Plattformen in den Sprachen, die du " +
              "verstehst.")) + "</p>"));
      var lgrid = el('<div class="wiz__chips"></div>');
      wizardLanguages().forEach(function (code) {
        var info = langInfo(code);
        var n = livePlatforms().filter(function (p) {
          return platMainLanguage(p) === code; }).length;
        var chip = el('<button class="chip' +
          (wizardSel.langs.has(code) ? " on" : "") + '" type="button">' +
          /* flag mit dazu: die runde Blende steckt in .flag (style.css),
             chip__flag trägt nur noch den Abstand im Chip. */
          '<span class="chip__flag flag">' + info.flag + "</span>" +
          '<span class="chip__l">' + esc(info.name) + "</span>" +
          '<span class="chip__n">' + n + "</span></button>");
        chip.addEventListener("click", function () {
          /* ⚠️ Mindestens EINE Sprache muss angewählt bleiben (Nutzerwunsch
             11.8.2026). Vorher ließ sich die letzte Sprache abwählen; „Weiter"
             wurde dann deaktiviert und die Einrichtung saß fest — der einzige
             Ausweg war „Zurück" oder „Überspringen", ohne dass irgendwo stand,
             warum es nicht weitergeht.

             Das ist keine Randlage: gerade liefert das Manifest bei ALLEN elf
             Plattformen nur `languages: ["de"]`, hier steht also ein einziger
             Chip. Ein Fehlklick darauf ist die Sackgasse. Die Sperre gilt
             deshalb für den letzten angewählten Chip, egal wie viele es sind.

             Statt still zu schlucken kurz rütteln (.chip--locked, CSS), sonst
             wirkt der Chip kaputt. Die Klasse wird am Ende der Animation
             wieder entfernt, damit ein zweiter Klick erneut rüttelt. */
          if (wizardSel.langs.has(code)) {
            if (wizardSel.langs.size <= 1) {
              chip.classList.remove("chip--locked");
              void chip.offsetWidth;            // Neustart der Animation erzwingen
              chip.classList.add("chip--locked");
              return;
            }
            wizardSel.langs["delete"](code);
          } else wizardSel.langs.add(code);
          // Ab jetzt gilt die Wahl des Nutzers, nicht mehr die Oberflächensprache.
          wizardSel.langsManuell = true;
          /* Dieselbe Auffrischung wie in wizardSprachvorwahl(): eine andere
             Sprache heißt andere Länder. Ohne das stünde im nächsten Schritt
             eine Auswahl, die zur neuen Sprache nicht passt. */
          wizardLandvorwahl();
          chip.classList.toggle("on", wizardSel.langs.has(code));
          foot.querySelector(".wiz__next").disabled = !wizardSel.langs.size;
        });
        chip.addEventListener("animationend", function () {
          chip.classList.remove("chip--locked");
        });
        lgrid.appendChild(chip);
      });
      main.appendChild(lgrid);
      main.appendChild(el('<p class="wiz__hint">' +
        esc(T("wizard.lang.hint", "Das lässt sich jederzeit ändern.")) + "</p>"));

    } else if (step === 2) {
      /* ---- Länder (Nutzerentscheidung 4.9.2026) ---------------------------
         Bewusst ein EIGENER Schritt neben der Sprache, nicht eine zweite Reihe
         Chips im Sprachschritt. Anlass war ein gemessener Fehler: Change.org
         verwarf elf von 60 deutschSPRACHIGEN Petitionen, weil sie aus AT, CL,
         IT, UA und IN kamen. Sprache und Land sind zwei Fragen — „deutsch /
         Deutschland" und „deutsch / Österreich" sind verschiedene Antworten,
         und ein gemeinsames Bedienelement legt nahe, dass sie es nicht sind.

         Der Chip „International" ist kein Land, sondern die ehrliche Antwort
         für die acht Einträge, deren Quelle die Größe Land gar nicht führt.
         Er steht deshalb hinten (landRank) und trägt ein eigenes Zeichen. */
      main.appendChild(el('<h1 class="wiz__title">' +
        esc(T("wizard.land.title", "Aus welchen Ländern?")) + "</h1>"));
      main.appendChild(el('<p class="wiz__text">' +
        esc(T("wizard.land.text",
              "Viele Plattformen sammeln über Ländergrenzen hinweg. Wähle, " +
              "welche Länder dich interessieren.")) + "</p>"));
      /* Einspaltig und volle Breite — das steckt seit 4.9.2026 in der
         Grundregel .wiz__chips und gilt für beide Auswahlschritte. */
      var cgrid = el('<div class="wiz__chips"></div>');
      /* ⚠️ Aufräumen, BEVOR gezeichnet wird: wer zurückgeht und die Sprache
         ändert, hat sonst Länder angewählt, die es nicht mehr gibt — die
         Auswahl wäre unsichtbar falsch, und der Plattformschritt filterte
         gegen etwas, das kein Chip mehr zeigt. Bleibt dabei nichts übrig,
         greift die Vorwahl erneut; sonst stünde ein totes „Weiter" da. */
      /* ⚠️⚠️ MUSS hier laufen, vor dem Zeichnen: plattformAuswahl() enthält
         die Vorbelegung aus Sprache und Land und drei Sicherheitsnetze gegen
         eine leere Auswahl. Sie liefert den Kachelbauer zurück; die Kacheln
         selbst hängt die Chip-Schleife unten unter ihr Land. */
      var platZeile = plattformAuswahl(foot);
      var landListe = wizardCountries();
      if (wizardSel.lands) {
        Array.from(wizardSel.lands).forEach(function (c) {
          if (landListe.indexOf(c) < 0) wizardSel.lands["delete"](c);
        });
      }
      if (!wizardSel.lands || !wizardSel.lands.size) {
        wizardSel.landsManuell = false;
        wizardLandvorwahl();
      }
      landListe.forEach(function (code) {
        var info = landInfo(code);
        // Zahl unter dem Chip: wie viele EINTRÄGE dieses Land führen. Nicht die
        // Petitionen — die stehen erst nach dem Laden der Pakete fest, und eine
        // Zahl, die sich beim Weiterklicken ändert, wäre schlimmer als keine.
        /* Die drei Zweige müssen JEDEN Eintrag erfassen — ein Eintrag, der in
           keinen fällt, wäre wieder unsichtbar und dauerhaft an.
           ⚠️ Die Summe der Chip-Zahlen ist dabei NICHT die Zahl der
           Plattformen. Ich hatte das am 4.9.2026 kurz als Kontrolle benutzt;
           sie galt nur, solange jeder Eintrag höchstens EIN Land führte. Seit
           openPetition zehn Länder mitbringt, zählt es in zehn Chips mit —
           richtig so, aber als Prüfgleichung wertlos. */
        var meine = livePlatforms().filter(function (p) {
          return platGehoertZuLand(p, code); });
        var n = meine.length;
        var chip = el('<button class="chip' +
          (wizardSel.lands.has(code) ? " on" : "") + '" type="button">' +
          '<span class="chip__flag flag">' + info.flag + "</span>" +
          '<span class="chip__l">' + esc(info.name) + "</span>" +
          '<span class="chip__n">' + n + "</span></button>");
        chip.addEventListener("click", function () {
          /* ⚠️ Dieselbe Sperre wie bei den Sprachen: der letzte angewählte Chip
             lässt sich nicht abwählen. Ohne sie säße die Einrichtung fest —
             „Weiter" wäre tot, und nirgends stünde, warum. Hier ist das keine
             Randlage, sondern der Normalfall: heute liefert das Manifest genau
             zwei Chips (Deutschland und International). */
          if (wizardSel.lands.has(code)) {
            if (wizardSel.lands.size <= 1) {
              chip.classList.remove("chip--locked");
              void chip.offsetWidth;            // Neustart der Animation erzwingen
              chip.classList.add("chip--locked");
              return;
            }
            wizardSel.lands["delete"](code);
          } else wizardSel.lands.add(code);
          // Ab jetzt gilt die Wahl des Nutzers, nicht mehr die Geräteregion.
          wizardSel.landsManuell = true;
          /* Die Plattform-Vorauswahl in Schritt 4 muss neu greifen: eine
             abgewählte Landgruppe darf ihre Plattformen nicht angehakt lassen.
             Ohne dieses Zurücksetzen bliebe die Auswahl beim Alten und der
             Länderschritt wäre folgenlos. */
          wizardSel.gesehen = new Set();
          /* ⚠️ NEU ZEICHNEN, nicht bloß die Klasse umschalten. Seit die
             Kacheln unter ihrem Land stehen, hängt an der Landwahl auch, was
             darunter angehakt ist und welche Abschnitte ausgegraut sind. Ein
             bloßes classList.toggle() ließ beides veraltet stehen — die
             Vorauswahl greift erst beim nächsten Zeichnen.
             Der Aufklappzustand überlebt das über wizardSel.landOffen. */
          renderWizard();
        });
        chip.addEventListener("animationend", function () {
          chip.classList.remove("chip--locked");
        });
        /* ---- Die Kacheln DIREKT unter ihrem Land (Nutzerwunsch 4.9.2026)
           „die plattformen sollen direkt unter dem Button des Landes stehen".

           ⚠️ Der Chip behält seine EINE Aufgabe: an- und abwählen. Das
           Auf- und Zuklappen liegt auf einem eigenen Knopf daneben. Beides auf
           denselben Chip zu legen hieße, dass ein Fehlgriff die Auswahl
           ändert, obwohl man nur nachsehen wollte. */
        var anGewaehlt = wizardSel.lands.has(code);
        var sek = el('<div class="wiz__landsek' +
          (anGewaehlt ? "" : " wiz__landsek--aus") +
          (wizardSel.landOffen.has(code) ? " open" : "") + '"></div>');
        var zeile = el('<div class="wiz__landzeile"></div>');
        var liste = el('<div class="wiz__landplats"></div>');
        meine.forEach(function (pl) {
          var k = platZeile(pl);
          /* ⚠️ Unter einem NICHT gewählten Land steht die Kachel trotzdem
             angehakt — sie hängt an einem ANDEREN, gewählten Land (openPetition
             kommt über Deutschland herein). Das ist sachlich richtig und las
             sich trotzdem wie ein Fehler: „Kroatien ist aus, die Plattform aber
             an." Deshalb hier ausgegraut, mit dem Grund daneben, und nicht
             bedienbar: ein Klick würde den Eintrag GLOBAL abwählen, also auch
             unter Deutschland — aus einem Abschnitt heraus, der behauptet, gar
             nicht gewählt zu sein. */
          if (!anGewaehlt && wizardSel.plats.has(pl.key)) {
            k.classList.add("wplat--fremd");
            k.disabled = true;
            var ueber = landListe.filter(function (c) {
              return wizardSel.lands.has(c) && platGehoertZuLand(pl, c); });
            var b = k.querySelector(".wplat__m");
            if (b) b.appendChild(el('<span class="wplat__ueber">' +
              esc(ueber.length
                ? fill(T("wizard.land.ueber", "über {land} gewählt"),
                       { land: landInfo(ueber[0]).name })
                : T("wizard.land.vonHand", "von Hand gewählt")) + "</span>"));
          }
          liste.appendChild(k);
        });
        var auf = el('<button class="wiz__landauf" type="button" ' +
          'aria-expanded="false" aria-label="' +
          esc(fill(T("wizard.land.zeigen", "Plattformen für {land} zeigen"),
                   { land: info.name })) + '">' +
          '<i class="fa-solid fa-chevron-down"></i></button>');
        auf.setAttribute("aria-expanded",
                         wizardSel.landOffen.has(code) ? "true" : "false");
        auf.addEventListener("click", function () {
          var jetzt = !sek.classList.contains("open");
          sek.classList.toggle("open", jetzt);
          auf.setAttribute("aria-expanded", jetzt ? "true" : "false");
          // Über das Neuzeichnen retten, das der Länder-Chip auslöst.
          if (jetzt) wizardSel.landOffen.add(code);
          else wizardSel.landOffen["delete"](code);
        });
        zeile.appendChild(chip);
        zeile.appendChild(auf);
        sek.appendChild(zeile);
        sek.appendChild(liste);
        cgrid.appendChild(sek);
      });
      main.appendChild(cgrid);
      /* Zwei verschiedene Fußzeilen, und die Unterscheidung ist wichtiger als
         sie aussieht: „ein Chip, der nichts bewirkt" und „die Landangaben sind
         noch nicht geholt" sehen auf dem Schirm gleich aus, sind aber
         verschiedene Lagen. Schweigt der Schritt darüber, liest sich der zweite
         Fall wie ein kaputter Filter. */
      main.appendChild(el('<p class="wiz__hint">' + esc(manifestKenntLaender()
        ? T("wizard.land.hint", "Das lässt sich jederzeit ändern.")
        : T("wizard.land.nodata",
            "Die Landangaben kommen mit dem nächsten Datenlauf – bis dahin "
            + "steht hier nur „Weltweit“.")) + "</p>"));

    } else if (step === 3) {
      /* ---- Farbdesign + Layout (Nutzerwunsch 12.8.2026) -------------------
         „farbdesign und layout können zusammen abgefragt werden im
         assistenten" — beide beantworten dieselbe Frage („wie soll es
         aussehen?") und ändern beide nur ein Attribut an <html>. Der Effekt
         ist sofort sichtbar, weil der Assistent selbst aus denselben
         CSS-Variablen gezeichnet wird: man sieht die Wahl an der Seite, auf
         der man sie trifft.

         Gebaut aus DENSELBEN Bauteilen wie die Einstellungsseite
         (segControl, lblMitInfo) — deshalb wurden die beiden herausgezogen.
         Eine zweite Fassung der Schalterleiste wäre beim nächsten Eingriff
         auseinandergelaufen, und ausgerechnet hier fiele es nicht auf: den
         Assistenten sieht man genau einmal.

         Die AKZENTFARBE bleibt bewusst draußen. Sie wirkt nur im Magazin
         (alle 36 [data-accent]-Regeln hängen unter [data-layout="magazin"]),
         und eine Farbwahl, die je nach Layout eine Wirkung hat oder nicht,
         ist nichts für den ersten Start. In den Einstellungen steht sie
         weiter — dort blendet der Layout-Schalter sie passend um. */
      main.appendChild(el('<h1 class="wiz__title">' +
        esc(T("wizard.look.title", "Wie soll die App aussehen?")) + "</h1>"));
      main.appendChild(el('<p class="wiz__text">' +
        esc(T("wizard.look.text",
              "Wähle, was dir besser gefällt – beides lässt sich später " +
              "jederzeit umstellen.")) + "</p>"));

      /* Beide Erklärungen hinter dem Info-Symbol (Nutzerwunsch: „mit
         tooltips wie bei layout"). Auf der Einstellungsseite steht der
         Farbdesign-Hinweis noch offen, weil er dort ein Halbsatz zwischen
         zwei Leisten ist; hier sind es zwei Blöcke direkt untereinander,
         und offene Hinweistexte schöben den zweiten Schalter aus dem Bild. */
      var themeLbl = lblMitInfo(T("settings.themeLabel", "Farbdesign"),
        T("settings.darkModeHint",
          "„Automatisch“ folgt der Einstellung deines Geräts."));
      main.appendChild(themeLbl.lbl);
      main.appendChild(segControl(T("settings.themeLabel", "Farbdesign"),
        [["light", T("settings.themeLight", "Hell"), "fa-sun"],
         ["dark", T("settings.themeDark", "Dunkel"), "fa-moon"],
         ["auto", T("settings.themeAuto", "Auto"), "fa-circle-half-stroke"]],
        state.prefs.theme,
        function (v) { state.prefs.theme = v; savePrefs(); applyTheme(); }));
      main.appendChild(themeLbl.note);

      var layoutLbl2 = lblMitInfo(T("settings.layoutLabel", "Layout"),
        T("settings.layoutHint",
          "Ändert nur das Aussehen der Listen, nicht die Inhalte."));
      main.appendChild(layoutLbl2.lbl);
      main.appendChild(segControl(T("settings.layoutLabel", "Layout"),
        // ⚠️ Magazin zuerst, wie in den Einstellungen — es ist die Vorgabe.
        [["magazin", T("settings.layoutMag", "Magazin"), "fa-image"],
         ["relief", T("settings.layoutRelief", "Relief"), "fa-cube"]],
        state.prefs.layout,
        /* ⚠️ NEU ZEICHNEN: der Akzent-Block darunter gilt nur im Magazin.
           Ohne das bliebe er beim Wechsel auf Relief stehen (oder erschiene
           beim Zurückschalten nie) — genau die Falle, die in den Einstellungen
           mit akzentSichtbar() gelöst ist. Hier ist Neuzeichnen billiger: der
           Assistent hat keinen Scrollstand zu retten. */
        function (v) {
          state.prefs.layout = v; savePrefs(); applyLayout(); renderWizard();
        }));
      main.appendChild(layoutLbl2.note);

      /* ---- Akzentfarbe (Nutzerwunsch 4.9.2026) ---------------------------
         ⚠️ Hier stand bis heute die Begründung, die Farbwahl bleibe „bewusst
         draußen", weil sie nur im Magazin wirke und „eine Farbwahl, die je
         nach Layout eine Wirkung hat oder nicht, ist nichts für den ersten
         Start". Das galt, solange RELIEF die Vorgabe war. Seit Magazin die
         Vorgabe ist, wirkt sie bei jedem Neuling — die Begründung ist damit
         hinfällig geworden, nicht falsch gewesen.

         Gezeigt wird sie deshalb nur unter Magazin. Dasselbe Bauteil wie in
         den Einstellungen (akzentBereich), damit beide nicht auseinanderlaufen. */
      if (state.prefs.layout === "magazin")
        main.appendChild(akzentBereich(null));

    } else if (step === 4) {
      /* ---- Benachrichtigungen + Bilder (Nutzerwunsch 12.8.2026) -----------
         Die letzten beiden Fragen vor dem Schlussbild. Beide kosten den
         Nutzer etwas — die eine eine Systemfreigabe, die andere
         Datenvolumen —, deshalb stehen sie hier und nicht versteckt in den
         Einstellungen: wer sie beim ersten Start bewusst beantwortet, wird
         später nicht überrascht.

         ⚠️ Der Schalter fragt die Android-Freigabe wirklich an
         (notifyRequest im Schalter von renderNotifyBox). Das ist gewollt:
         eine Zusage, die erst beim nächsten App-Start eingeholt wird, käme
         ohne jeden Zusammenhang. */
      main.appendChild(el('<h1 class="wiz__title">' +
        esc(T("wizard.extras.title", "Zwei Kleinigkeiten noch")) + "</h1>"));
      main.appendChild(el('<p class="wiz__text">' +
        esc(T("wizard.extras.text",
              "Beides ist freiwillig und jederzeit umstellbar.")) + "</p>"));

      /* Erklärungen hinter dem Info-Symbol, wie beim Layout (ausdrücklicher
         Nutzerwunsch). Bei den Bildern trägt der ⓘ-Text bewusst etwas
         ANDERES als die Zeile darunter: die Zeile sagt, was gerade
         passiert (und wechselt mit dem Schalter), der ⓘ-Text sagt, warum es
         die Option überhaupt gibt. */
      var notLbl = lblMitInfo(T("settings.sections.notify", "Benachrichtigungen"),
        T("wizard.notifyInfo",
          "Einmal am Tag eine kurze Info über neue Petitionen deiner " +
          "Plattformen. Dein Gerät fragt dafür einmalig um Erlaubnis. " +
          "Es werden dabei keine Daten verschickt – die App zählt nur, was " +
          "sie ohnehin schon geladen hat."));
      main.appendChild(notLbl.lbl);
      main.appendChild(notLbl.note);
      // ohne die eigene Einleitungszeile: die steht hier im ⓘ-Text.
      main.appendChild(renderNotifyBox(true));

      /* ⚠️ Die Überschrift heißt „Bilder", NICHT „Bilder in Beschreibungen
         laden": die Zeile darunter trägt den vollen Namen bereits, und beides
         untereinander las sich wie ein Fehler (am 12.8.2026 im Prüfstand
         gesehen — derselbe Doppelbefund wie zuvor bei „Plattformen" in den
         Einstellungen). Die beiden Überschriften dieser Seite wirken als
         Abschnittsköpfe, genau wie setSection() in den Einstellungen. */
      var imgLbl = lblMitInfo(T("wizard.imagesLabel", "Bilder"),
        T("wizard.imagesInfo",
          "Die Plattformen betten unverkleinerte Pressebilder in ihre " +
          "Aufruftexte ein – einzelne sind über 17 MB groß. Die App kann sie " +
          "nicht verkleinern, weil sie mitten im Text stecken; abschalten " +
          "ist der einzige Weg, Datenvolumen zu sparen."));
      main.appendChild(imgLbl.lbl);
      main.appendChild(imgLbl.note);
      main.appendChild(bilderZeile(true));   // kurzer Zustandstext, s. ⓘ oben

    } else {
      main.appendChild(el('<div class="wiz__hero">' +
        '<div class="wiz__mark wiz__mark--done">' +
        '<i class="fa-solid fa-check"></i></div>' +
        '<h1 class="wiz__title">' +
        esc(T("wizard.done.title", "Fertig!")) + "</h1>" +
        '<p class="wiz__text">' +
        esc(T("wizard.done.text",
              "Tippe eine Plattform an, um ihre Petitionen zu sehen. " +
              "Mit dem Stern merkst du dir, was dir wichtig ist.")) +
        "</p></div>"));
    }

    // Fußzeile: Zurück / Weiter
    // Auf dem Schlussbild kein „Zurück" — dort steht nur noch „Los geht's".
    if (step > 0 && step < TOTAL) {
      var back = el('<button class="wiz__back" type="button">' +
        '<i class="fa-solid fa-chevron-left"></i> ' +
        esc(T("wizard.back", "Zurück")) + "</button>");
      back.addEventListener("click", function () {
        /* Bewusst über history.back(): dann gehen Bildschirm-Knopf und
           Zurücktaste des Telefons durch dieselbe Stelle (popstate), und der
           History-Eintrag wird dabei richtig verbraucht und erneuert. Ein
           eigener Rückweg hier hätte den Stapel mit jedem Klick wachsen
           lassen — man müsste danach so oft zurückdrücken, wie man geklickt
           hat. Ohne History-API bleibt der direkte Weg als Rückfallebene. */
        if (wizardEintrag) { history.back(); return; }
        state.wizardStep--; renderWizard();
      });
      foot.appendChild(back);
    }
    var isLast = step === TOTAL;
    var nextLabel = step === 0 ? T("wizard.intro.cta", "Los geht's")
                  : isLast     ? T("wizard.finish", "Los geht's")
                               : T("wizard.next", "Weiter");
    var next = el('<button class="wiz__next" type="button">' + esc(nextLabel) +
      ' <i class="fa-solid fa-arrow-right"></i></button>');
    /* Die drei Auswahlschritte lassen sich nicht leer verlassen. Die
       Sperren an den Kacheln selbst verhindern das schon (mindestens eine
       Sprache, ein Land, eine Plattform) — das hier ist die zweite Reihe
       für den Fall, dass die Auswahl aus einem Sprachwechsel leer hervorgeht.
       ⚠️ Schrittnummern: 1 = Sprachen, 2 = Länder, 4 = Plattformen. Seit dem
       Länderschritt (4.9.2026) ist die Plattformzahl von 3 auf 4 gerückt —
       diese Zeile stand vorher auf 3 und hätte lautlos den falschen Schritt
       gesperrt: „Weiter" wäre im Farbdesign-Schritt tot gewesen. */
    if ((step === 1 && !wizardSel.langs.size) ||
        (step === 2 && (!wizardSel.lands.size || !wizardSel.plats.size)))
      next.disabled = true;
    next.addEventListener("click", function () {
      if (isLast) { closeWizard(true); return; }
      state.wizardStep++; renderWizard();
    });
    foot.appendChild(next);

    document.body.appendChild(ov);
    var t = ov.querySelector(".wiz__title");
    if (t) { t.id = "wiz-t"; t.tabIndex = -1; }
    var ziel = (platz >= 0 && ov.querySelectorAll(BEDIENBAR)[platz]) || t;
    if (ziel) ziel.focus({ preventScroll: true });
  }

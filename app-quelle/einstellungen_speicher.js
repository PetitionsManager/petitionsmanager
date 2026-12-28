  // ---- Persönliche Einstellungen ---------------------------------------------
  // Ein einziger localStorage-Schlüssel für alles, was die Person selbst
  // einstellt (Darstellung, Benachrichtigungen, Name/Bild, Wizard-Status).
  var PREFS_KEY = "prefs";
  function defaultPrefs() {
    return {
      /* Oberflächensprache. Vorgabe ist die SYSTEMSPRACHE, sofern sie
         auslesbar und unterstützt ist (Nutzerwunsch 8.8.2026) — siehe
         systemSprache(). Deshalb ein Funktionsaufruf und kein fester Wert:
         defaultPrefs() läuft beim ersten Start, und genau dann soll das
         Gerät entscheiden. Sobald jemand die Sprache in den Einstellungen
         oder im Assistenten wählt, steht sie hier fest und das System
         redet nicht mehr hinein. */
      lang: systemSprache(),      // "de" | "en" (siehe SPRACHEN)
      theme: "auto",              // "light" | "dark" | "auto"
      /* ⚠️ 4.9.2026 von "relief" auf "magazin" (Nutzerwunsch „Standardansicht
         soll magazin layout sein"). Betrifft NUR Neuinstallationen —
         defaultPrefs() läuft beim ersten Start; wer schon einmal gewählt hat,
         behält seine Einstellung.
         ⚠️ Die beiden Wanderungen unten (band/klassisch → relief) bleiben
         bewusst auf „relief": das sind ABGESCHAFFTE Layouts, deren Nutzer
         damals dem Relief am nächsten standen. Sie auf magazin umzubiegen
         hieße, eine getroffene Wahl nachträglich zu überschreiben. */
      layout: "magazin",          // "relief" | "magazin" (layouts.css)
      /* Akzentfarbe des Magazin-Layouts (7.8.26, Nutzerwunsch „muss nicht
         koralle sein … aus einer palette"). Werte = ACCENTS unten; die
         Farben selbst stehen in layouts.css unter [data-accent="…"] und
         wirken nur im Magazin — Relief ignoriert das Attribut. */
      accent: "gruen",
      /* Stand der Vorgabe: 2 = seit 26.12.2026 Grün statt Koralle. Fehlt die
         Zahl im Speicher, war „koralle" nur die mitgespeicherte alte Vorgabe
         und wandert in loadPrefs() EINMAL mit; wer sie danach wählt, behält sie. */
      accentStand: 2,
      /* Schriftfarbe auf gefüllten Akzentflächen: "auto" folgt der
         gerechneten Empfehlung je Farbe, "light"/"dark" überschreiben
         sie (Nutzerwunsch 7.8.26). */
      accentInk: "auto",
      /* Bilder in den Aufruf-Texten. Vorgabe an: sie gehören zum Aufruf.
         Wer über Mobilfunk spart, schaltet sie aus — dann werden die <img>
         beim Aufbau der Beschreibung ENTFERNT statt versteckt (siehe
         stripImages): ein display:none-Bild lädt der Browser trotzdem.
         Am 29.7.26 gemessen: 21 verlinkte Bilder, zusammen 24,5 MB, im
         Schnitt 1,2 MB je Bild, das größte 4,9 MB. */
      descImages: true,
      /* Plattformen-Ausklapper auf oder zu. Liegt in den prefs und nicht
         mehr im state: nur so überlebt der Zustand den App-Start. Ein
         Ansichtswechsel überstand er schon vorher (state bleibt im
         Speicher), ein Neustart nicht. */
      settingsOpen: true,
      wizardDone: false,
      laender: null,              // null = alle, sonst Länderkürzel
      name: "",
      photo: null,                // Data-URL des Profilbilds
      notify: { on: false, time: "09:00", quiet: true, lastDate: null }
      // notify.quiet = true  → auch melden, wenn es nichts Neues gibt
    };
  }
  function loadPrefs() {
    var p = defaultPrefs(), raw = LS.getItem(PREFS_KEY);
    if (raw) {
      try {
        var o = JSON.parse(raw);
        if (o && typeof o === "object") {
          /* Gespeicherte Sprache nur übernehmen, wenn sie noch unterstützt
             wird. Sonst bliebe ein Wert stehen, zu dem es keinen Textbaum
             gibt — dieselbe Vorsicht wie bei layout und accent weiter
             unten. Ohne Eintrag greift die Vorgabe aus defaultPrefs(), also
             die Systemsprache; wer schon einmal gewählt hat, behält seine
             Wahl auch dann, wenn das Gerät auf eine andere Sprache
             umgestellt wird. */
          if (o.lang && spracheUnterstuetzt(o.lang)) p.lang = o.lang;
          if (o.theme) p.theme = o.theme;
          /* „band" (Farbband) ist am 2026-07-29 durch „relief"
             (Neumorphismus) ersetzt worden. Wer das alte Layout gewählt
             hatte, hat den Wert im localStorage stehen; ohne Umschreiben
             fiele die App stillschweigend auf „klassisch" zurück, weil
             layouts.css zu "band" keine Regel mehr kennt. Beides sind
             Nachfolger des SELBEN Wunsches („nicht die Standardansicht"),
             deshalb wird umgestellt und nicht zurückgesetzt. */
          if (o.layout === "band") o.layout = "relief";
          /* „klassisch" ist am 2026-08-03 auf Nutzerwunsch aus der Auswahl
             genommen worden. Der Wert steht bei allen im localStorage, die nie
             umgestellt haben — das war die bisherige Vorgabe. Ohne Umschreiben
             bliebe data-layout="klassisch" stehen, und weil layouts.css dazu
             (wie schon immer) keine Regel kennt, sähen genau diese Nutzer
             weiterhin die alte Ansicht, ohne sie in den Einstellungen noch
             auswählen oder verlassen zu können. */
          if (o.layout === "klassisch") o.layout = "relief";
          if (o.layout) p.layout = o.layout;
          /* Nur bekannte Palettenwerte übernehmen: ein Tippfehler im
             Speicher hieße sonst data-accent="…" ohne CSS-Regel, und das
             Magazin fiele still auf die :root-Vorgabe (Grün) zurück —
             gleiches Muster wie die layout-Umschreibungen oben. */
          /* Gültig sind „gruen", „koralle" und jeder Plattform-Schlüssel — die
             Farbwerte stehen in platforms.js, die Paletten dazu in
             layouts.css. Unbekanntes fällt auf Grün zurück, sonst
             stünde data-accent ohne passende Regel da. */
          if (o.accent === "koralle" && o.accentStand !== 2) o.accent = "gruen";
          if (o.accent && (o.accent === "gruen" || o.accent === "koralle" ||
              (window.PM_PLATFORMS && window.PM_PLATFORMS[o.accent])))
            p.accent = o.accent;
          if (["auto", "light", "dark"].indexOf(o.accentInk) !== -1)
            p.accentInk = o.accentInk;
          if (typeof o.descImages === "boolean") p.descImages = o.descImages;
          if (typeof o.settingsOpen === "boolean") p.settingsOpen = o.settingsOpen;
          if (o.wizardDone) p.wizardDone = true;
          if (Array.isArray(o.laender)) {
            var kuerzel = o.laender.filter(function (c) {
              return /^[A-Z]{2}$/.test(c); });
            if (kuerzel.length) p.laender = kuerzel;
          }
          if (typeof o.name === "string") p.name = o.name;
          if (typeof o.photo === "string") p.photo = o.photo;
          if (o.notify && typeof o.notify === "object") {
            if (typeof o.notify.on === "boolean") p.notify.on = o.notify.on;
            if (o.notify.time) p.notify.time = o.notify.time;
            if (typeof o.notify.quiet === "boolean") p.notify.quiet = o.notify.quiet;
            if (o.notify.lastDate) p.notify.lastDate = o.notify.lastDate;
          }
        }
      } catch (e) {}
    }
    return p;
  }
  /* Jedes Speichern läuft hier durch. Ein voller oder gesperrter Speicher darf
     weder die Handlung abbrechen noch still bleiben. */
  function merken(k, v) {
    try { LS.setItem(k, v); if (!speicherGesperrt) return true; } catch (e) {}
    speicherWarnung();
    return false;
  }
  var speicherGewarnt = false;
  function speicherWarnung() {
    if (speicherGewarnt) return;
    speicherGewarnt = true;
    var bar = el('<div class="offbar" role="alert">' +
      '<i class="fa-solid fa-triangle-exclamation" aria-hidden="true"></i>' +
      '<span class="offbar__t">' + esc(T("msg.speicherVoll")) + "</span>" +
      '<button class="offbar__x" type="button" aria-label="' +
      esc(T("shell.offlineClose", "Hinweis schließen")) + '">' +
      '<i class="fa-solid fa-xmark" aria-hidden="true"></i></button></div>');
    bar.querySelector("button").addEventListener("click", function () { bar.remove(); });
    document.body.appendChild(bar);
  }
  function savePrefs() { merken(PREFS_KEY, JSON.stringify(state.prefs)); }

  // Darstellung anwenden: das CSS in theme.css hängt an <html data-theme="…">.
  function applyTheme() {
    var t = (state.prefs && state.prefs.theme) || "auto";
    document.documentElement.setAttribute("data-theme", t);
    var dark = t === "dark" || (t === "auto" && window.matchMedia &&
      window.matchMedia("(prefers-color-scheme: dark)").matches);
    /* Das Ergebnis für layouts.css: eine Regel statt zweier wortgleicher
       (eine für den Schalter, eine für das System). */
    if (dark) document.documentElement.setAttribute("data-dunkel", "");
    else document.documentElement.removeAttribute("data-dunkel");
    // Statusleiste des Geräts an den Seitengrund angleichen (siehe style.css
    // bzw. theme.css: --bg). Sonst bleibt oben ein andersfarbiger Streifen.
    // index.html liefert zwei Tags mit media-Abfrage für den ersten Aufbau;
    // sobald wir selbst entscheiden, bleibt genau eines ohne media übrig.
    var metas = document.querySelectorAll('meta[name="theme-color"]');
    for (var i = metas.length - 1; i > 0; i--) metas[i].parentNode.removeChild(metas[i]);
    if (metas[0]) {
      metas[0].removeAttribute("media");
      metas[0].setAttribute("content", dark ? "#191714" : "#f7f4ec");
    }
  }

  // Layout anwenden. Zweite Ebene neben dem Hell/Dunkel-Design und nach
  // demselben Muster gebaut: das CSS in layouts.css hängt an
  // <html data-layout="…">, die Farben bleiben in beiden Fällen dieselben
  // Variablen. Seit dem 3.8.26 gibt es nur noch „relief" und „magazin";
  // „klassisch" (= gar keine Regel, es griff allein style.css) ist entfallen,
  // alte gespeicherte Werte schreibt loadPrefs() auf „relief" um.
  /* Passen weniger als 17 rem in die Breite, ist die Schrift stark vergrößert
     (ein kleines Telefon kommt auf 20). style.css, „Stark vergrößerte Schrift". */
  function schriftMessen() {
    var wurzel = document.documentElement;
    var gross = window.innerWidth /
      (parseFloat(getComputedStyle(wurzel).fontSize) || 16) < 17;
    if (gross) wurzel.setAttribute("data-gross", "");
    else wurzel.removeAttribute("data-gross");
  }
  window.addEventListener("resize", schriftMessen);
  function englisch() { return !!state.prefs && state.prefs.lang === "en"; }
  function applyLayout() {
    /* Sprache zuerst: sie tauscht den Textbaum aus, den alle folgenden
       T()-Aufrufe lesen. applyLayout() läuft ohnehin nach jeder Änderung an
       den Einstellungen und nach loadPrefs() — damit ist genau EIN Ort dafür
       zuständig, dass Gespeichertes und Angezeigtes zusammenpassen. Der
       Funktionsname sagt „Layout", die Funktion setzt aber schon länger auch
       Akzent und Schriftfarbe; die Sprache reiht sich dort ein. */
    setzeSprache((state.prefs && state.prefs.lang) || STANDARDSPRACHE);
    nf = new Intl.NumberFormat(englisch() ? "en-GB" : "de-DE");
    var l = (state.prefs && state.prefs.layout) || "relief";
    document.documentElement.setAttribute("data-layout", l);
    /* Akzentfarbe hängt am selben Schalter: layouts.css kennt die Paletten
       nur unter [data-layout="magazin"], in Relief ist das Attribut
       wirkungslos — deshalb kein eigenes applyAccent. */
    document.documentElement.setAttribute("data-accent",
      (state.prefs && state.prefs.accent) || "gruen");
    document.documentElement.setAttribute("data-accent-ink",
      (state.prefs && state.prefs.accentInk) || "auto");
    setzeRahmenTexte();
    schriftMessen();
  }

  /* ---- Texte des Bedienrahmens (8.8.2026) --------------------------------
     Kopfleiste, Fußleiste, Offline-Band und Nach-oben-Knopf stehen als festes
     Markup in index.html. Die Datei wird geladen, bevor es texts.js oder
     app.js gibt, und kann T() deshalb nicht aufrufen — die deutschen Worte
     bleiben dort als Rückfall stehen (fällt app.js aus, ist die Bedienung
     trotzdem beschriftet) und werden hier überschrieben.

     WARUM AUS applyLayout() HERAUS und nicht aus boot(): applyLayout() ist
     schon die Stelle, an der setzeSprache() den Textbaum austauscht. Von dort
     gerufen greift es beim Start UND nach jedem Sprachwechsel, ohne dass
     jemand daran denken muss. Aus render() heraus ginge es nicht — diese vier
     Elemente liegen außerhalb von #content und überleben jedes Zeichnen; sie
     würden also nie neu beschriftet.

     Die Reiter „Einstellungen" und „Profil" lesen aus nav.settings/
     nav.profile: dieselben Worte wie an den Überschriften, und so bleibt es
     auch. Nur „Liste" hat einen eigenen Schlüssel, weil nav.petitions
     „Petitionen" heißt. */
  function setzeRahmenTexte() {
    function txt(sel, wert) {
      var n = document.querySelector(sel);
      if (n) n.textContent = wert;
    }
    function attr(sel, name, wert) {
      var n = document.querySelector(sel);
      if (n) n.setAttribute(name, wert);
    }
    attr("#brandhome", "aria-label", T("shell.brandHome", "Zur Übersicht"));
    txt(".reportbtn__t", T("shell.reportBtn", "Fehler melden"));
    attr("#reportbug", "title",
         T("shell.reportTitle", "Fehler gefunden? Bitte melden!"));
    attr("#reportbug", "aria-label",
         T("shell.reportAria", "Fehler gefunden? Bitte melden"));
    txt(".offbar__t", T("shell.offline",
      "Kein Internet. Du siehst gespeicherte Daten – " +
      "Bilder und Aktualisierungen fehlen."));
    attr("#offbarx", "aria-label",
         T("shell.offlineClose", "Hinweis schließen"));
    attr("#to-top", "aria-label", T("shell.toTop", "Nach oben"));
    var reiter = { liste:         T("shell.tabList", "Liste"),
                   einstellungen: T("nav.settings", "Einstellungen"),
                   profil:        T("nav.profile", "Profil") };
    document.querySelectorAll(".tab").forEach(function (t) {
      var wort = reiter[t.dataset.tab];
      if (!wort) return;
      /* aria-label UND die sichtbare Beschriftung: sie tragen denselben Text,
         ein Screenreader läse sonst das deutsche Wort zum englischen Knopf. */
      t.setAttribute("aria-label", wort);
      var s = t.querySelector("span");
      if (s) s.textContent = wort;
    });
  }

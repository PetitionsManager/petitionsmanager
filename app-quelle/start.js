  // ---- Router ----------------------------------------------------------------
  function render() {
    document.querySelectorAll(".tab").forEach(function (t) {
      t.classList.toggle("active", t.dataset.tab === state.tab);
    });
    if (!state.manifest && ladeFehler) { ladeFehlerZeigen(); return; }
    if (!state.manifest) { content.innerHTML =
      '<div class="empty">' + esc(T("msg.loading", "Lade Daten …")) +
      "</div>"; return; }
    if (state.tab === "liste") {
      if (state.cross) renderCrossSearch();
      else renderListe();
    }
    else if (state.tab === "einstellungen") renderEinstellungen();
    else if (state.tab === "profil") renderProfil();
    syncPageTitle();
    ansichtMelden();
    // Erst nachdem die Ansicht steht: sonst schriebe der frühe Ausstieg
    // oben („Lade Daten …") schon einen Eintrag, den es nie gab.
    navTrack();
    window.scrollTo(0, 0);
  }

  /* Name der Ansicht im Fenstertitel und als Hauptüberschrift. Beim Wechsel geht
     der Fokus dorthin: der angetippte Knopf ist mit der alten Ansicht
     verschwunden, Tastatur und Vorleseprogramm begännen sonst ganz vorn. */
  var ansichtLetzte = null;
  function ansichtName() {
    if (state.tab === "einstellungen") return T("nav.settings", "Einstellungen");
    if (state.tab === "profil") return T("profile.title", "Profil");
    if (state.cross) return T("msg.search", "Suchen") + ": " + state.cross.value;
    return state.platform ? platformName(state.platform)
                          : T("nav.petitions", "Petitionen");
  }
  function ansichtMelden() {
    var name = ansichtName();
    document.title = (state.tab === "liste" && !state.platform && !state.cross
      ? "" : name + " – ") + "PetitionsManager";
    var h = document.getElementById("seitenname");
    if (h) {
      h.textContent = name;
      h.hidden = !!content.querySelector(".welcome__t");
    }
    var jetzt = [state.tab, state.platform, !!state.cross].join("|");
    if (ansichtLetzte !== null && ansichtLetzte !== jetzt) fokusAnsicht();
    ansichtLetzte = jetzt;
  }
  function fokusAnsicht() {
    var h = content.querySelector(".welcome__t") ||
            document.getElementById("seitenname");
    if (!h) return;
    h.tabIndex = -1;
    h.focus({ preventScroll: true });
  }

  // Seitentitel und Inhaltsüberschrift können denselben Text tragen – in den
  // Einstellungen steht zweimal „Einstellungen" untereinander. Dann wird die
  // Titelzeile ausgeblendet statt sie doppelt zu zeigen. Bewusst als Vergleich
  // der Texte und nicht als Liste von Ausnahmen: so greift es von allein auch
  // für Ansichten, die später dazukommen.
  function syncPageTitle() {
    function norm(s) { return String(s || "").trim().toLowerCase(); }
    var h1 = content.querySelector(".welcome__t, .phead__name");
    titleEl.classList.toggle("is-dup",
      !!h1 && norm(h1.textContent) === norm(titleEl.textContent));
  }

  /* Zurück zur Plattform-Übersicht: verlässt Plattform-Detail und
     plattformübergreifende Suche und räumt deren Filter weg.
     Die Volltextsuche der Hauptseite (state.mainQuery) bleibt bewusst stehen –
     sie wird in localStorage gehalten, ist also eine bewusste Einstellung des
     Nutzers und keine Navigationsspur. */
  function goHome() {
    state.platform = null; state.cross = null;
    state.catFilter = null; state.tagFilter = null; state.sort = null;
    state.gapFilter = null;
    state.openPetitionUrl = null;
    state.tab = "liste";
    render();
    window.scrollTo(0, 0);
  }

  // ---- Tab-Navigation --------------------------------------------------------
  document.querySelectorAll(".tab").forEach(function (t) {
    t.addEventListener("click", function () {
      // Footer-Tab "Liste" führt immer zur Plattform-Übersicht (frischer Start).
      if (t.dataset.tab === "liste") { goHome(); return; }
      state.tab = t.dataset.tab; render();
    });
  });

  // Wortmarke in der Kopfleiste = Weg zurück zur Übersicht (wie das Logo auf
  // einer Website). Erreicht man aus jeder Ansicht, auch aus Einstellungen.
  var brandHome = document.getElementById("brandhome");
  if (brandHome) brandHome.addEventListener("click", goHome);

  /* „Fehler gefunden? Bitte melden!" (Nutzerwunsch 6.8.2026, Knopf rechts in
     der Kopfleiste). Führt auf dieselbe Adresse wie die Melde-Knöpfe im
     Abschnitt „Unterstützen"; neu ist allein, dass er aus JEDER Ansicht
     erreichbar ist statt nur unten auf der Übersicht.
     Die technischen Angaben werden erst beim Klick zusammengestellt – sie
     sollen die Ansicht beschreiben, in der der Fehler aufgetreten ist, nicht
     die beim Start. Sie stehen im Text und nicht in einem stillen Anhang:
     was mitgeschickt wird, soll vor dem Absenden lesbar und kürzbar sein.
     Geöffnet über einen kurzlebigen Anker statt location.href – dasselbe
     Muster wie beim Datenexport weiter oben, und es funktioniert auch dort,
     wo eine Zuweisung an location von einer Sperre abgefangen würde. */
  var reportBtn = document.getElementById("reportbug");
  if (reportBtn) reportBtn.addEventListener("click", function () {
    var ansicht = state.cross
                ? T("mail.viewCrossSearch", "Suche über alle Plattformen")
                : state.platform
                ? fill(T("mail.viewPlatform", "Plattform {name}"),
                       { name: platformName(state.platform) })
                : state.tab === "einstellungen"
                ? T("nav.settings", "Einstellungen")
                : state.tab === "profil"
                ? T("profile.title", "Profil")
                : T("nav.overview", "Übersicht");
    var stand = state.manifest && state.manifest.generated_at
      ? String(state.manifest.generated_at).slice(0, 10)
      : T("mail.unknown", "unbekannt");
    var prefs = state.prefs || {};
    /* EIN Text mit Platzhaltern statt zehn verketteter Zeilen: „Ansicht:"
       und „Stand" stehen mitten im Satzbau der jeweiligen Sprache. */
    var text = fill(T("mail.bugBody",
      "Was hast du getan?\n\n\n" +
      "Was ist passiert?\n\n\n" +
      "Was hättest du erwartet?\n\n\n" +
      "--- Technische Angaben (helfen beim Suchen, gerne kürzen) ---\n" +
      "Ansicht: {ansicht}\n" +
      "Daten: {daten}, Stand {stand}\n" +
      "Darstellung: {darstellung}\n" +
      "Gerät: {geraet}\n"),
      { ansicht: ansicht,
        daten: state.baseAuto || state.baseSetting,
        stand: stand,
        darstellung: (prefs.theme || "?") + " / " + (prefs.layout || "?"),
        geraet: navigator.userAgent });
    var a = document.createElement("a");
    a.href = "mailto:" + SUPPORT_MAIL +
      "?subject=" + encodeURIComponent("[PetitionsManager] " +
        T("mail.bugSubject", "Fehlerbericht")) +
      "&body=" + encodeURIComponent(text);
    document.body.appendChild(a); a.click(); a.remove();
  });

  // ---- Start -----------------------------------------------------------------
  function boot() {
    state.enabled = loadEnabled();
    state.favorites = loadFavorites();
    state.signed = loadSigned();
    state.archived = loadSet("archivedPetitions");
    state.prefs = loadPrefs();
    applyTheme();
    applyLayout();
    // Bei „automatisch" auf Systemwechsel reagieren (Nachtmodus des Geräts).
    if (window.matchMedia) {
      var mq = window.matchMedia("(prefers-color-scheme: dark)");
      if (mq.addEventListener) mq.addEventListener("change", applyTheme);
      else if (mq.addListener) mq.addListener(applyTheme);
    }

    /* Verbindungszustand mitführen. Der Startwert steht schon im state; hier
       wird nur das Attribut an <html> gesetzt und das Band gezeigt, falls es
       beim Start schon kein Netz gibt. */
    document.documentElement.setAttribute("data-offline",
      state.online ? "" : "1");
    if (!state.online) offbarZeigen(true);
    window.addEventListener("online", function () { setzeOnline(true); });
    window.addEventListener("offline", function () { setzeOnline(false); });
    var offx = document.getElementById("offbarx");
    if (offx) offx.addEventListener("click", function () {
      /* Nur wegklicken, den Zustand NICHT ändern: die App bleibt offline, das
         Band kommt beim nächsten Wechsel von selbst wieder. */
      offbarZeigen(false);
    });

    // Nach-oben-Button: erscheint nach dem Scrollen, scrollt sanft hoch.
    var toTop = document.getElementById("to-top");
    if (toTop) {
      var updateTop = function () {
        toTop.classList.toggle("show", window.scrollY > 300);
      };
      window.addEventListener("scroll", updateTop, { passive: true });
      toTop.addEventListener("click", function () {
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
      updateTop();
    }
    datenHolen();
  }

  /* Daten laden und anzeigen: beim Start, nach „Erneut versuchen" und nach
     einem Wechsel der Datenquelle. ladeFehler merkt sich den Fehlschlag, sonst
     zeigte render() beim nächsten Reiterwechsel dauerhaft „Lade Daten …". */
  var ladeFehler = false;
  function ladeFehlerZeigen() {
    content.innerHTML = '<div class="empty"><p role="alert">' +
      esc(T("msg.loadError")) + "</p></div>";
    var b = el('<button class="btn-secondary" type="button">' +
      esc(T("runde.retry")) + "</button>");
    b.addEventListener("click", function () {
      datenHolen().then(function () {
        // Wieder gescheitert: der angetippte Knopf ist weg, Fokus auf den neuen.
        var neu = ladeFehler && content.querySelector(".empty button");
        if (neu) neu.focus();
      });
    });
    content.firstChild.appendChild(b);
  }
  function datenHolen() {
    ladeFehler = false;
    render();   // zeigt "Lade Daten …"
    /* Marken-Bogen parallel zu den Daten holen: die elf Dateien liegen im
       Cache des Service Workers, kosten also normalerweise keine Wartezeit.
       Der erste render() oben zeigt nur „Lade Daten …" und braucht kein
       Logo. Bewusst mit eigenem catch: eine fehlende Logodatei darf die
       Liste nicht verhindern — platLogo() nimmt dann wieder die Maske. */
    var marken = loadLogoSprite().catch(function () {});
    // resolveBase() vor loadManifest(): erst danach steht fest, woher geladen wird.
    return resolveBase().then(loadManifest).then(function () {
      return marken;
    }).then(function () {
      render();
      // Beim allerersten Start durch die Ersteinrichtung führen.
      if (!state.prefs.wizardDone) startWizard();
      else offlineVorrat();
      scheduleNotify();
    }).catch(function () {
      ladeFehler = true;
      ladeFehlerZeigen();
    });
  }

  // Service Worker registrieren (PWA: installierbar + offline auf Android/iOS).
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () {
      navigator.serviceWorker.register("sw.js").catch(function () {});
    });
  }

  /* Wiederaufnahme-Horcher. Am Modulende und nicht in boot(), damit sie genau
     einmal hängen — denselben Grund nennt reloadData() dafür, dass es nicht
     boot() ruft. */
  document.addEventListener("visibilitychange", refreshIfStale);
  window.addEventListener("pageshow", refreshIfStale);
  window.addEventListener("focus", refreshIfStale);

  boot();
})();

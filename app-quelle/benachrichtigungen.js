  // ---- Benachrichtigungen ----------------------------------------------------
  // Ehrliche Umsetzung ohne Server: die App prüft, während sie läuft, ob die
  // gewählte Uhrzeit heute schon erreicht war, und meldet sich dann EINMAL.
  // Ein echter Push zu einer festen Uhrzeit bräuchte einen Server – das steht
  // so auch im Hinweistext, damit niemand etwas anderes erwartet.
  var notifyTimer = null;

  /* Android-Brücke (MainActivity.NotifyBridge). Sie hat Vorrang, wo sie
     existiert: im WebView fehlt die Web-Notification-API ersatzlos, dort ginge
     es ohne sie überhaupt nicht. Zusätzlich weckt sie über den AlarmManager,
     also auch bei geschlossener App — das kann die Web-Variante grundsätzlich
     nicht, die braucht eine laufende Seite. */
  var AN = window.AndroidNotify || null;
  function notifySupported() { return !!AN || ("Notification" in window); }
  function notifyPermission() {
    if (AN) return AN.permission();
    return ("Notification" in window) ? Notification.permission : "denied";
  }
  function notifyRequest() {
    if (!AN) return Notification.requestPermission();
    /* Android antwortet nicht auf dem Rückweg des Aufrufs, sondern später über
       onRequestPermissionsResult. Bis das Ereignis kommt, wissen wir nichts. */
    AN.requestPermission();
    return new Promise(function (resolve) {
      var fertig = function () {
        window.removeEventListener("androidNotifyPermission", fertig);
        resolve(AN.permission());
      };
      window.addEventListener("androidNotifyPermission", fertig);
      // Notausgang, falls der Dialog weggewischt wird und nie ein Ergebnis kommt.
      setTimeout(fertig, 30000);
    });
  }
  /* Weckruf im Android-Teil setzen bzw. abbestellen. Ohne Brücke ein Nichts —
     im Browser bleibt es beim Minutentakt in scheduleNotify(). */
  function notifySyncAlarm() {
    if (!AN) return;
    var n = state.prefs.notify;
    if (n.on && notifyPermission() === "granted") {
      var t = String(n.time || "09:00").split(":");
      AN.schedule(parseInt(t[0], 10) || 0, parseInt(t[1], 10) || 0);
    } else {
      AN.cancel();
    }
  }

  /* ohneIntro=true lässt die Einleitungszeile weg. Gebraucht im Assistenten:
     dort steht dieselbe Aussage ausführlicher hinter dem Info-Symbol, und
     zweimal dasselbe untereinander liest sich wie ein Fehler. Als Parameter
     statt „im Aufrufer das erste Kind entfernen" — das hinge daran, dass die
     Einleitung das erste Kind BLEIBT. */
  function renderNotifyBox(ohneIntro) {
    var n = state.prefs.notify;
    var box = el('<div class="nbox"></div>');

    if (!ohneIntro)
      box.appendChild(el('<div class="srow__note">' +
        esc(T("notify.intro",
              "Einmal am Tag eine kurze Info über neue Petitionen.")) +
        "</div>"));

    var main = el('<div class="srow srow--static">' +
      '<span class="srow__ic"><i class="fa-solid fa-bell"></i></span>' +
      '<span class="srow__body"><span class="srow__t">' +
      esc(T("notify.enable", "Tägliche Info")) + "</span>" +
      '<span class="srow__s nbox__state"></span></span>' +
      '<span class="srow__end"><label class="switch">' +
      '<input type="checkbox"' + (n.on ? " checked" : "") +
      '><span class="slider"></span></label></span></div>');
    var stateLbl = main.querySelector(".nbox__state");
    var detail = el('<div class="nbox__detail"' +
      (n.on ? "" : ' style="display:none"') + "></div>");

    function refreshState() {
      if (!notifySupported()) {
        stateLbl.textContent = T("notify.notSupported",
          "Dieses Gerät unterstützt keine Benachrichtigungen.");
      } else if (notifyPermission() === "denied") {
        stateLbl.textContent = T("notify.permissionDenied",
          "In den Geräte-Einstellungen gesperrt.");
      } else if (n.on) {
        stateLbl.textContent = fill(T("notify.dailyAt", "Täglich um {zeit} Uhr"),
                                    { zeit: n.time });
      } else {
        stateLbl.textContent = T("notify.off", "Aus");
      }
    }

    main.querySelector("input").addEventListener("change", function () {
      var on = this.checked;
      var self = this;
      if (on && notifySupported() && notifyPermission() === "default") {
        notifyRequest().then(function (perm) {
          if (perm !== "granted") { self.checked = false; on = false; }
          n.on = on; savePrefs(); refreshState();
          detail.style.display = on ? "" : "none";
          scheduleNotify(); notifySyncAlarm();
        });
        return;
      }
      n.on = on; savePrefs(); refreshState(); notifySyncAlarm();
      detail.style.display = on ? "" : "none";
      scheduleNotify();
    });
    box.appendChild(main);

    // Uhrzeit
    var timeRow = el('<div class="srow srow--static">' +
      '<span class="srow__ic"><i class="fa-solid fa-clock"></i></span>' +
      '<span class="srow__body"><span class="srow__t">' +
      esc(T("notify.timeLabel", "Uhrzeit")) + "</span></span>" +
      '<span class="srow__end"><input class="timein" type="time" value="' +
      esc(n.time) + '"></span></div>');
    timeRow.querySelector("input").addEventListener("change", function () {
      n.time = this.value || "09:00";
      n.lastDate = null;              // neue Uhrzeit → heute erneut zulassen
      savePrefs(); refreshState(); scheduleNotify();
      notifySyncAlarm();              // Weckruf im Android-Teil nachziehen
    });
    detail.appendChild(timeRow);

    // Auch melden, wenn es nichts Neues gibt?
    var quietRow = el('<div class="srow srow--static">' +
      '<span class="srow__ic"><i class="fa-solid fa-comment-dots"></i></span>' +
      '<span class="srow__body"><span class="srow__t">' +
      esc(T("notify.quietLabel",
            "Auch melden, wenn es nichts Neues gibt")) + "</span>" +
      '<span class="srow__s nbox__quiet"></span></span>' +
      '<span class="srow__end"><label class="switch"><input type="checkbox"' +
      (n.quiet ? " checked" : "") + '><span class="slider"></span></label>' +
      "</span></div>");
    var quietLbl = quietRow.querySelector(".nbox__quiet");
    function refreshQuiet() {
      quietLbl.textContent = n.quiet
        ? T("notify.quietHintOn", "Du hörst täglich von uns.")
        : T("notify.quietHintOff", "Nur wenn es wirklich Neues gibt.");
    }
    refreshQuiet();
    quietRow.querySelector("input").addEventListener("change", function () {
      n.quiet = this.checked; savePrefs(); refreshQuiet();
    });
    detail.appendChild(quietRow);

    var testBtn = el('<button class="btn-secondary" type="button">' +
      '<i class="fa-regular fa-bell"></i> ' +
      esc(T("notify.testBtn", "Testbenachrichtigung")) + "</button>");
    /* Rückmeldung neben der Schaltfläche. Vorher gab es keine: schlug die
       Meldung fehl — kein Recht erteilt, WebView ohne Meldungs-Schnittstelle,
       Android-Konstruktorfehler —, passierte sichtbar gar nichts und man
       konnte nicht unterscheiden, ob die App kaputt ist oder das Gerät. */
    var testMsg = el('<div class="srow__note"></div>');
    function sagen(text) { testMsg.textContent = text; }
    testBtn.addEventListener("click", function () {
      if (!notifySupported()) {
        sagen(T("notify.testUnsupported",
                "Diese Umgebung kennt keine Benachrichtigungen — weder über " +
                "den Browser noch über die Android-Brücke."));
        return;
      }
      var senden = function () {
        showNotification(T("notify.sampleTitle", "PetitionsManager"),
          fill(T("notify.sampleBodyNew", "{n} neue Petitionen warten auf dich."),
               { n: countNew() })).then(function (ok) {
          sagen(ok
            ? T("notify.testSent",
                "Gesendet. Erscheint sie nicht, sind Benachrichtigungen für " +
                "den Browser in den Systemeinstellungen abgeschaltet.")
            : T("notify.testFailed", "Konnte nicht gesendet werden."));
        });
      };
      var recht = notifyPermission();
      if (recht === "granted") { senden(); return; }
      if (recht === "denied") {
        sagen(AN
          ? T("notify.deniedAndroid",
              "Benachrichtigungen sind für diese App gesperrt. Das lässt " +
              "sich nur in den Android-Einstellungen der App zurücknehmen.")
          : T("notify.deniedBrowser",
              "Du hast Benachrichtigungen für diese Seite abgelehnt. Das " +
              "lässt sich nur in den Einstellungen des Browsers " +
              "zurücknehmen."));
        return;
      }
      // "default" – vorher scheiterte der Test hier stumm, weil das Recht nur
      // beim Einschalten des Schalters erfragt wurde.
      sagen(T("notify.waiting", "Warte auf deine Erlaubnis …"));
      notifyRequest().then(function (perm) {
        if (perm === "granted") { notifySyncAlarm(); senden(); }
        else sagen(T("notify.noPermission",
                     "Ohne Erlaubnis keine Benachrichtigung."));
      });
    });
    detail.appendChild(testBtn);
    detail.appendChild(testMsg);

    /* Der Hinweis muss die Wahrheit für die jeweilige Umgebung sagen: mit der
       Android-Brücke weckt ein AlarmManager auch bei geschlossener App, im
       Browser gibt es nur den Minutentakt einer laufenden Seite. */
    detail.appendChild(el('<div class="srow__note">' + esc(AN
      ? T("notify.hintAndroid",
          "Die Erinnerung kommt zur gewählten Uhrzeit, auch wenn die App " +
          "geschlossen ist. Android darf sie um einige Minuten verschieben, " +
          "um Akku zu sparen. Wie viele Petitionen neu sind, steht in der " +
          "App – die Meldung selbst kennt die Daten nicht.")
      : T("notify.hintBrowser",
          "Hinweis: Die Meldung erscheint, sobald du die App nach der " +
          "gewählten Uhrzeit das nächste Mal öffnest oder sie im Hintergrund " +
          "noch läuft. Eine Erinnerung bei komplett geschlossener App " +
          "bräuchte einen eigenen Server – den hat diese App im Browser " +
          "bewusst nicht. In der Android-App übernimmt das ein Weckruf des " +
          "Systems.")) + "</div>"));

    box.appendChild(detail);
    refreshState();
    return box;
  }

  // Summe der „neu"-Zähler aller aktivierten Plattformen.
  function countNew() {
    if (!state.manifest) return 0;
    return livePlatforms().filter(function (p) { return isEnabled(p.key); })
      .reduce(function (s, p) { return s + (p["new"] || 0); }, 0);
  }

  /* Meldung anzeigen. Liefert ein Promise auf true/false.

     Der Weg über den Service Worker ist NICHT bloß eine Absicherung, sondern
     auf Android der einzige, der funktioniert: dort wirft `new Notification()`
     einen TypeError ("Illegal constructor"), Meldungen müssen zwingend über
     registration.showNotification() laufen. Vorher fing das try/catch den
     Fehler ab und gab stillschweigend false zurück — die Schaltfläche tat
     also am Telefon sichtbar nichts, ohne einen Grund zu nennen. */
  function showNotification(title, body) {
    if (!notifySupported() || notifyPermission() !== "granted")
      return Promise.resolve(false);
    if (AN) return Promise.resolve(!!AN.show(title, body));
    var opt = { body: body, icon: "icons/icon-192.png",
                badge: "icons/icon-192.png", tag: "petitionsmanager-daily" };
    var viaSW = navigator.serviceWorker && navigator.serviceWorker.ready
      ? navigator.serviceWorker.ready.then(function (reg) {
          return reg.showNotification(title, opt).then(function () { return true; });
        }).catch(function () { return null; })
      : Promise.resolve(null);
    return viaSW.then(function (ok) {
      if (ok) return true;
      try {                       // Rückfall für Desktop-Browser ohne SW
        new Notification(title, opt);
        return true;
      } catch (e) { return false; }
    });
  }

  // Prüft im Minutentakt, ob die gewählte Uhrzeit heute erreicht wurde.
  function scheduleNotify() {
    if (notifyTimer) { clearInterval(notifyTimer); notifyTimer = null; }
    var n = state.prefs.notify;
    if (!n.on || !notifySupported()) return;
    var tick = function () {
      var now = new Date();
      var today = now.getFullYear() + "-" + (now.getMonth() + 1) + "-" + now.getDate();
      if (n.lastDate === today) return;
      var parts = String(n.time || "09:00").split(":");
      var due = new Date(now);
      due.setHours(parseInt(parts[0], 10) || 0,
                   parseInt(parts[1], 10) || 0, 0, 0);
      if (now < due) return;
      var fresh = countNew();
      if (!fresh && !n.quiet) { n.lastDate = today; savePrefs(); return; }
      var body = fresh
        ? fill(T("notify.sampleBodyNew", "{n} neue Petitionen warten auf dich."),
               { n: fresh })
        : T("notify.sampleBodyNone", "Heute nichts Neues – schau gern trotzdem rein.");
      // showNotification liefert jetzt ein Promise. Ein blankes `if` darauf wäre
      // immer wahr und hätte den Tag als gemeldet abgehakt, auch wenn nichts kam.
      showNotification(T("notify.sampleTitle", "PetitionsManager"), body)
        .then(function (ok) {
          if (ok) { n.lastDate = today; savePrefs(); }
        });
    };
    notifyTimer = setInterval(tick, 60000);
    tick();
  }

  /* ---- „Über die App": die Fläche (12.8.2026) ------------------------------
     Erklärtexte oben, darunter eine Fakten-Liste und Verweise.

     ⚠️ Jede Angabe hat eine Rückfallebene, und zwar eine SICHTBARE: fehlt ein
     Wert, steht dort die Web-Fassung bzw. „—". Die Alternative wäre eine Zeile,
     die einfach fehlt — und dann sucht man den Fehler in der Anzeige statt in
     der Quelle. Im Browser gibt es die Android-Brücke nicht, dort ist das der
     Normalfall und keine Störung. */
  function aboutFakten() {
    var zeilen = [];

    // Fassung: nur die Android-Fassung kennt eine. Der Browser sagt das auch so.
    var v = "", b = "";
    try {
      if (window.AndroidApp && window.AndroidApp.fassung) {
        v = window.AndroidApp.fassung() || "";
        b = window.AndroidApp.bau ? (window.AndroidApp.bau() || "") : "";
      }
    } catch (e) { /* Brücke da, aber unwillig — dann gilt der Rückfall unten */ }
    zeilen.push([T("about.factVersion", "Fassung"),
      v ? (b ? fill(T("about.versionMitBau", "{v} (Bau {b})"), { v: v, b: b }) : v)
        : T("about.versionWeb", "Web-Fassung")]);

    /* Datenstand aus dem Manifest, in der Zeitzone des Geräts — die rechnet
       toLocale… von selbst um, das Manifest trägt UTC.

       ⚠️ Mit MONATSNAMEN, nicht in Ziffern: „8/12/2026" heißt in den USA der
       12. August und fast überall sonst der 8. Dezember. Bei einer Angabe,
       deren ganzer Zweck „wie alt sind die Daten?" ist, wäre das die
       schlechteste Stelle zum Raten.
       Die Sprache folgt der WAHL in den Einstellungen, nicht dem Gerät: die
       Beschriftung daneben tut es auch, sonst stünde „Datenstand" neben einem
       englischen Monat.
       try/catch, weil dateStyle/timeStyle ein jüngeres Intl braucht — bei
       minSdk 24 kann ein sehr alter WebView darunterliegen. Dann eben das
       schlichte Format statt einer leeren Zeile. */
    var m = state.manifest;
    var stand = "—";
    if (m && m.generated_at) {
      var d = new Date(m.generated_at);
      if (!isNaN(d.getTime())) {
        var loc = (state.prefs.lang === "en") ? "en-GB" : "de-DE";
        try {
          stand = d.toLocaleString(loc, { dateStyle: "medium", timeStyle: "short" });
        } catch (e) { stand = d.toLocaleString(loc); }
      }
    }
    zeilen.push([T("about.factData", "Datenstand"), stand]);

    // Umfang: zählt NUR die Live-Plattformen, so wie die Liste sie auch zeigt.
    var pl = (m && m.platforms) ? m.platforms.filter(function (p) { return p.live; }) : [];
    var summe = pl.reduce(function (s, p) { return s + (p.count || 0); }, 0);
    var offen = pl.reduce(function (s, p) { return s + platZahl(p); }, 0);
    zeilen.push([T("about.factScope", "Umfang"),
      fill(pl.length && pl.every(hatOffeneZahl)
             ? T("about.scopeOffen", "{o} offene Petitionen auf {m} Plattformen, {n} mit den beendeten")
             : T("about.scopeWert", "{n} Petitionen auf {m} Plattformen"),
           { n: nf.format(summe), m: pl.length, o: nf.format(offen) })]);

    /* Datenquelle: state.baseAuto/baseWhy rechnet resolveBase() längst aus,
       gezeigt wurde es bisher nirgends — außer im ausgeblendeten
       Datenquellen-Umschalter (ZEIGE.datenquelle). */
    var q = state.baseAuto === "live" ? T("about.quelleLive", "Tagesaktuell von GitHub Pages")
          : state.baseAuto === "bundled" ? T("about.quellePaket", "Aus dem App-Paket")
          : T("about.quelleFest", "Fest eingestellt");
    /* Der Grund kommt NUR beim App-Paket dazu. Bei „live" ist er wortgleich
       mit der Beschriftung — beide stammen aus derselben Wendung —, und die
       Zeile las sich „Tagesaktuell von GitHub Pages (Tagesaktuell von GitHub
       Pages)". Am Zustand entschieden und nicht am Textvergleich: der ginge
       schief, sobald die Übersetzungen auseinanderlaufen. */
    if (state.baseAuto === "bundled" && baseWhyText())
      q += " (" + baseWhyText() + ")";
    zeilen.push([T("about.factSource", "Datenquelle"), q]);

    return '<dl class="pabout__facts">' + zeilen.map(function (z) {
      return "<dt>" + esc(z[0]) + "</dt><dd>" + esc(z[1]) + "</dd>";
    }).join("") + "</dl>";
  }

  function aboutPanel() {
    var box = el('<div class="aboutbox"></div>');
    [T("about.text", ""), T("about.dataNote", ""), T("about.disclaimer", "")]
      .forEach(function (t) {
        if (t) box.appendChild(el('<p class="aboutbox__p">' + esc(t) + "</p>"));
      });
    box.appendChild(el(aboutFakten()));
    /* Verweise. Das Impressum steht bewusst NICHT hier, sondern bleibt im
       Rechtsbereich unten auf der Liste — 1,5 KB Rechtstext ein zweites Mal
       im Code wäre genau die Dopplung, vor der dort schon gewarnt wird. */
    box.appendChild(el('<div class="aboutbox__links">' +
      '<a href="' + esc(GITHUB_URL) + '" target="_blank" rel="noopener">' +
      esc(T("about.linkCode", "Quellcode")) +
      ' <i class="fa-solid fa-arrow-up-right-from-square"></i></a>' +
      '<a href="' + esc(GITHUB_URL + "/blob/main/LICENSE") +
      '" target="_blank" rel="noopener">' +
      esc(T("about.linkLizenz", "Lizenz: GPL-3.0")) +
      ' <i class="fa-solid fa-arrow-up-right-from-square"></i></a>' +
      '<a href="' + esc(DASHBOARD_URL) + '" target="_blank" rel="noopener">' +
      esc(T("about.linkStatus", "Zustand der Quellen")) +
      ' <i class="fa-solid fa-arrow-up-right-from-square"></i></a>' +
      '<a href="mailto:' + esc(SUPPORT_MAIL) + '">' +
      esc(T("about.linkKontakt", "Kontakt")) +
      ' <i class="fa-solid fa-envelope"></i></a></div>'));
    return box;
  }

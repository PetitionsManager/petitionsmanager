  /* ---- Ohne Internet --------------------------------------------------------
     Die Datenquelle steht fest (siehe ZEIGE.datenquelle). Damit ist „kein
     Netz" kein Einstellungsproblem mehr, sondern ein Zustand, den die App
     erklären muss: es kommen keine Aktualisierungen, und die Bilder fehlen —
     die liegen ALLE auf fremden Servern (19 verschiedene), kein einziges im
     App-Paket.

     Zwei sichtbare Folgen, beide gewollt:
       1. ein Hinweisband am unteren Rand (index.html → #offbar), wegklickbar,
          das beim nächsten Wechsel des Zustands von selbst wiederkommt;
       2. statt kaputter Bildsymbole überall Platzhalter — in der Liste das
          Plattform-Logo, im Aufruftext ein beschrifteter Kasten.
     Das Attribut an <html> ist der Schalter für alles Weitere im CSS. */
  function setzeOnline(jetztOnline) {
    var vorher = state.online;
    state.online = !!jetztOnline;
    if (vorher === state.online) return;      // nichts hat sich geändert
    document.documentElement.setAttribute("data-offline",
      state.online ? "" : "1");
    if (!state.online) offbarZeigen(true);    // Zustandswechsel → wieder zeigen
    else offbarZeigen(false);
    /* Neu zeichnen, weil die Bild-Entscheidung im Markup steckt und nicht im
       CSS: ein <img> mit fremder Adresse würde offline ein kaputtes Symbol
       zeigen, noch bevor eine Regel greifen könnte. */
    if (state.manifest) render();
  }

  function offbarZeigen(zeigen) {
    var bar = document.getElementById("offbar");
    if (bar) bar.hidden = !zeigen;
    document.body.classList.toggle("hat-offbar", !!zeigen);
  }

  /* Bilder im Aufruftext durch beschriftete Platzhalter ersetzen — OHNE sie zu
     laden. Derselbe DOMParser-Weg wie stripImages(): das entstehende Dokument
     ist „inert" und holt keine Dateien. Ein losgelöstes <div> mit innerHTML
     täte es NICHT, dort startet ein gesetztes img.src den Abruf trotzdem. */
  function bilderAlsPlatzhalter(html) {
    if (!html || html.indexOf("<img") < 0 || !window.DOMParser) return html;
    try {
      var doc = new DOMParser().parseFromString(
        "<!DOCTYPE html><body>" + html, "text/html");
      var bilder = doc.body.querySelectorAll("img");
      for (var i = 0; i < bilder.length; i++) {
        var ph = doc.createElement("div");
        ph.className = "img-off";
        ph.textContent = T("offline.imageMissing",
                           "Bild – ohne Internet nicht verfügbar");
        bilder[i].parentNode.replaceChild(ph, bilder[i]);
      }
      return doc.body.innerHTML;
    } catch (e) { return html; }
  }

  /* ---- Zurück-Navigation ----------------------------------------------------
     Die App ist eine einzige Seite. Ohne Zutun kennt der Browser deshalb genau
     EINEN History-Eintrag – und auf Android hieß das: die Zurücktaste des
     Telefons schließt die App, statt eine Ebene zurückzugehen. MainActivity
     fragt web.canGoBack(), und das war immer false, weil hier nie jemand einen
     Eintrag angelegt hat (Nutzerbefund 6.8.2026).

     Gegenmittel: jeder Ansichtswechsel bekommt einen eigenen Eintrag. Damit
     wird canGoBack() wahr, goBack() löst popstate aus, und der Java-Teil bleibt
     unverändert – Browser und installierte PWA gewinnen dasselbe mit.

     Aufgehängt am Router, dem einzigen Punkt, durch den jede Ansicht geht.
     Verglichen wird der Abzug mit dem zuletzt geschriebenen: nur eine ECHTE
     Änderung legt einen Eintrag an. Ohne diesen Vergleich zählte jedes
     Neuzeichnen mit – Schalter umlegen, Petition unterschreiben, Daten
     aktualisieren – und man müsste zehnmal zurück, um eine Ebene zu verlassen.

     Im Abzug stehen bewusst NUR tab/platform/cross, nicht die Filter
     (catFilter, tagFilter, sort): die werden von draw() geändert, das den
     Router gar nicht durchläuft. Sie wären damit nur zufällig richtig, und
     ein Rückschritt würde einen gesetzten Filter still wegräumen. So bleiben
     sie unangetastet; beim Betreten einer Plattform setzt die App sie ohnehin
     selbst zurück (platCard und der Zurück-Knopf im Plattformkopf). */
  var navLetzte = null;     // zuletzt geschriebener Abzug, als Zeichenkette
  var navZurueck = false;   // true, während popstate die Ansicht zurückstellt

  function navSnap() {
    return { tab: state.tab, platform: state.platform, cross: state.cross };
  }

  function navAnwenden(s) {
    state.tab = s.tab;
    state.platform = s.platform;
    state.cross = s.cross;
  }

  var navErsetzen = false;    // gesetzt beim Sprung aus der Unterschriften-Runde
  function navTrack() {
    var snap = navSnap();
    var jetzt = JSON.stringify(snap);
    if (jetzt === navLetzte) return;
    var erster = navLetzte === null;
    navLetzte = jetzt;
    if (navZurueck) return;   // popstate hat die Ansicht schon selbst gestellt
    /* Der allererste Abzug ERSETZT den Starteintrag, statt einen zweiten
       anzulegen. Sonst bräuchte es auf der Übersicht – dem Ausgangspunkt –
       erst einen Rückschritt ins Leere, bevor die App sich schließen darf. */
    try {
      history[erster || navErsetzen ? "replaceState" : "pushState"](
        { pmNav: snap }, "");
      navErsetzen = false;
    } catch (e) { /* ohne History-API läuft die App wie bisher weiter */ }
  }

  window.addEventListener("popstate", function (e) {
    /* Unser eigener Rückschritt aus closeWizard() – der Eintrag ist schon
       abgeräumt, die Ansicht steht. Nichts weiter tun, sonst ginge die App
       eine Ebene zu weit zurück. */
    if (wizardRuecknahme) { wizardRuecknahme = false; return; }
    if (rundeZurueck()) return;

    /* Liegt die Ersteinrichtung über der App, gilt der Rückweg zuerst ihr:
       sonst navigierte die App unter einem Fenster, das sichtbar stehen
       bleibt. Innerhalb des Assistenten geht es SCHRITT FÜR SCHRITT zurück
       (Nutzerwunsch 11.8.2026) und erst auf dem Begrüßungsbildschirm zu.
       Den nötigen Eintrag legt startWizard() an, erneuert wird er hier. */
    if (document.getElementById("wizard")) {
      wizardEintrag = false;          // den hat der Browser gerade verbraucht
      if (state.wizardStep > 0) {
        state.wizardStep--;
        renderWizard();
        wizardEintragLegen();         // damit die nächste Zurücktaste wieder hier landet
        return;
      }
      // Zurücktaste auf dem Begrüßungsbildschirm: zurück, wo man herkam —
      // NICHT auf die Liste. Der einzige Ausgang mit zielListe=false.
      closeWizard(false, false);
      return;
    }
    var s = e.state && e.state.pmNav;
    if (!s) return;           // fremder oder leerer Eintrag – nicht anfassen
    navZurueck = true;
    navAnwenden(s);
    render();
    navZurueck = false;
  });

  /* ---- Nachfrage vor dem Beenden (11.8.2026) --------------------------------
     Am Ende des Verlaufs fragt MainActivity.onBackPressed() hier nach, statt
     die App sofort zu schließen. Rückgabe `true` heißt „ich übernehme" — dann
     beendet Java NICHT.

     Bewusst KEIN window.confirm(): ein eigener Dialog spricht die in den
     Einstellungen gewählte Sprache, trägt beide Layouts mit und nennt keine
     Herkunfts-URL. Der Systemdialog kann das alles nicht.
     ⚠️ Nicht etwa, weil window.confirm im WebView nicht ginge — es geht (am
     Quelltext von WebViewContentsClientAdapter geprüft: liefert onJsConfirm
     false, zeigt der WebView seinen eigenen Dialog). Es ist eine Entscheidung
     für die Gestaltung, kein Ausweichen vor einem Fehler.

     ⚠️ Steht der Dialog schon, liefert die Funktion `false` — dann beendet
     Java. Das ist die übliche Android-Geste „zweimal Zurück zum Beenden", und
     der Text im Dialog kündigt sie an. Ohne diese Regel käme man mit der
     Zurücktaste allein nie aus der App: sie öffnete und schlösse den Dialog
     immer abwechselnd. */
  /* ---- Der Nachfrage-Dialog, EINMAL --------------------------------------
     Benutzt von der Beenden-Nachfrage und von der Warnung vor „Alles
     zurücksetzen". Beide brauchen dieselbe Form: Überschrift, Erklärung, zwei
     Knöpfe. Zwei Kopien liefen beim nächsten Eingriff auseinander.

     `gefahr: true` färbt den bestätigenden Knopf in die Warnfarbe — für den
     zerstörerischen Fall. Ohne diesen Unterschied sähen „App beenden" (nichts
     geht verloren) und „Alles löschen" (alles geht verloren) gleich aus.

     Es steht immer HÖCHSTENS EINER offen: `qboxOffen()` beantwortet das, und
     die Zurücktaste braucht die Antwort (siehe beendenNachfrage). */
  var QBOX_ID = "pmquest";
  function qboxOffen() { return document.getElementById(QBOX_ID); }

  function qboxZu() {
    var d = qboxOffen();
    if (d) d.remove();
    document.removeEventListener("keydown", qboxTaste);
  }
  function qboxTaste(e) { if (e.key === "Escape") qboxZu(); }

  /* o = { titel, text, ja, nein, gefahr, onJa }. Liefert true, wenn geöffnet. */
  function qboxFragen(o) {
    qboxZu();                                  // nie zwei übereinander
    var ov = el('<div class="qbox" id="' + QBOX_ID +
      '" role="dialog" aria-modal="true">' +
      '<div class="qbox__in">' +
      '<h2 class="qbox__t">' + esc(o.titel) + "</h2>" +
      '<p class="qbox__x">' + esc(o.text) + "</p>" +
      '<div class="qbox__row"></div></div></div>');
    var reihe = ov.querySelector(".qbox__row");
    var nein = el('<button class="qbox__no" type="button">' +
      esc(o.nein) + "</button>");
    var ja = el('<button class="qbox__yes' + (o.gefahr ? " qbox__yes--danger" : "") +
      '" type="button">' + esc(o.ja) + "</button>");
    nein.addEventListener("click", qboxZu);
    ja.addEventListener("click", function () { qboxZu(); o.onJa(); });
    reihe.appendChild(nein); reihe.appendChild(ja);
    /* Daneben getippt = abbrechen. Der folgenreiche Weg braucht einen Treffer.
       Der Abbrechen-Knopf bekommt den Fokus, aus demselben Grund. */
    ov.addEventListener("click", function (e) { if (e.target === ov) qboxZu(); });
    document.addEventListener("keydown", qboxTaste);
    document.body.appendChild(ov);
    nein.focus();
    return true;
  }

  function beendenNachfrage() {
    /* ⚠️ Steht schon ein Dialog, entscheidet WELCHER:
         - die Beenden-Nachfrage selbst → `false`, Java beendet. Das ist die
           übliche Android-Geste „zweimal Zurück zum Beenden", und der Text im
           Dialog kündigt sie an. Ohne diese Regel käme man mit der Zurücktaste
           allein nie aus der App: sie öffnete und schlösse ihn abwechselnd.
         - eine ANDERE Nachfrage (etwa die Löschwarnung) → schließen und `true`.
           Sie ist das Oberste auf dem Schirm, also gilt der Rückweg ihr. Ohne
           diese Unterscheidung schlösse die Zurücktaste bei offener
           Löschwarnung die ganze App. */
    var offen = qboxOffen();
    if (offen) {
      if (offen.dataset.pmBeenden === "1") return false;
      qboxZu();
      return true;
    }
    qboxFragen({
      titel: T("beenden.title", "App beenden?"),
      text: T("beenden.text", "Du bist am Anfang. Noch einmal zurück schließt " +
              "den PetitionsManager."),
      nein: T("beenden.abbrechen", "Bleiben"),
      ja: T("beenden.ok", "Beenden"),
      onJa: function () {
        /* Im Browser gibt es die Brücke nicht — window.close() wirkt dort nur
           bei Fenstern, die ein Skript geöffnet hat. Dann bleibt es beim
           Schließen des Dialogs, statt einen Knopf anzubieten, der nichts tut. */
        if (window.AndroidApp && window.AndroidApp.beenden)
          window.AndroidApp.beenden();
      }
    });
    // Kennzeichen für den nächsten Rückschritt (siehe oben).
    qboxOffen().dataset.pmBeenden = "1";
    return true;
  }
  /* Der Name ist der Vertrag mit MainActivity.onBackPressed() — wird er hier
     geändert, beendet sich die App wieder ohne Nachfrage, ohne dass irgendwo
     ein Fehler auftaucht. */
  window.pmFrageBeenden = beendenNachfrage;

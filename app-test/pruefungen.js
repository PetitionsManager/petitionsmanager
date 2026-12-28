"use strict";
/* Bedient die App in einem iframe über ihre echte Oberfläche und meldet das
   Ergebnis an app_test.py. Jede Gruppe beginnt mit leerem Speicher. Zu jeder
   Prüfung gehört eine Gegenprobe, die den anderen Ausgang zeigt. */
(function () {
  window.BOESE = [];          // hier trägt sich fremder Code ein, wenn er liefe
  var liste = [], frame = null, w = null, d = null, abrufe = [];
  var GRUND = { lang: "de", theme: "light", layout: "relief", wizardDone: true };

  function pruefe(name, ist, soll) {
    var a = JSON.stringify(ist), b = JSON.stringify(soll);
    liste.push({ name: name, ok: a === b, ist: a, soll: b });
  }
  function pause(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
  async function warte(was, f) {
    for (var ende = Date.now() + 8000; Date.now() < ende; await pause(15)) {
      var v = f();
      if (v) return v;
    }
    throw new Error("Zeit abgelaufen: " + was);
  }
  function $(s, in_) { return (in_ || d).querySelector(s); }
  function alle(s, in_) { return Array.from((in_ || d).querySelectorAll(s)); }
  function text(s, in_) { var n = $(s, in_); return n ? n.textContent.trim() : null; }

  /* App frisch laden. Ohne `speicher` ist der localStorage leer bis auf die
     Einstellungen; mit `behalten` bleibt er stehen (Neustart). */
  async function start(opt) {
    opt = opt || {};
    if (frame) frame.remove();
    if (!opt.behalten) {
      localStorage.clear();
      localStorage.setItem("prefs", JSON.stringify(Object.assign({}, GRUND, opt.prefs)));
      Object.keys(opt.speicher || {}).forEach(function (k) {
        localStorage.setItem(k, opt.speicher[k]); });
    }
    abrufe = [];
    frame = document.createElement("iframe");
    frame.src = opt.seite || "/index.html";
    document.body.appendChild(frame);
    await new Promise(function (r) { frame.onload = r; });
    w = frame.contentWindow; d = w.document;
    var echt = w.fetch;
    w.fetch = function (u) { abrufe.push(String(u)); return echt.apply(w, arguments); };
    await warte("Start", function () { return $(opt.bis || ".plat"); });
  }
  function kachel(name) {
    return alle(".plat").find(function (p) {
      return text(".plat__name", p).indexOf(name) === 0; });
  }
  async function oeffne(name) {
    kachel(name).click();
    await warte("Liste " + name, function () { return $("#petlist .petlist"); });
  }
  function titel(wo) { return alle((wo || "#petlist > .petlist") + " .pet__title")
    .map(function (n) { return n.textContent; }); }
  function karte(name) {
    return alle(".pet").find(function (p) { return text(".pet__title", p) === name; });
  }
  async function tippe(feld, wort) {
    feld.focus(); feld.value = wort;
    feld.dispatchEvent(new w.Event("input", { bubbles: true }));
    await pause(260);         // TIPP_PAUSE in app.js ist 180
  }
  async function reiter(name) { $('.tab[data-tab="' + name + '"]').click(); await pause(0); }
  function gespeichert(k) { return JSON.parse(localStorage.getItem(k) || "null"); }
  async function datei(inhalt) {
    var dt = new w.DataTransfer();
    dt.items.add(new w.File([inhalt], "sicherung.json", { type: "application/json" }));
    var feld = $(".io input[type=file]"), vorher = text(".io__note");
    feld.files = dt.files;
    feld.dispatchEvent(new w.Event("change"));
    await warte("Rückmeldung", function () { return text(".io__note") !== vorher; });
  }

  var OFFEN = ["Radweg am Fluss", "Bahnhof ohne Stufen", "Stadtlinden erhalten",
               "Freibad retten", "Buslinie 7 behalten", "Spielplatz im Norden"];
  var gruppen = {
    "Suche": async function () {
      await start(); await oeffne("Alpha");
      var feld = $(".search input, input.search, form input[type=search]");
      await tippe(feld, "fluss");
      pruefe("Suche in der Plattform", titel(), ["Radweg am Fluss"]);
      await tippe(feld, "gibtesnicht");
      pruefe("Suche ohne Treffer", titel(), []);
      await tippe(feld, "");
      pruefe("Suche geleert zeigt alles", titel(), OFFEN);

      await reiter("liste");
      var haupt = $(".mainsearch__in");
      haupt.value = "Fluss"; $(".mainsearch__btn").click();
      await warte("Treffer", function () { return $("#crosslist .pet"); });
      pruefe("Suche über alle Plattformen", titel("#crosslist"),
        ["Radweg am Fluss", "Uferweg für alle"]);
      await reiter("liste");
      $(".mainsearch__in").value = "gibtesnicht"; $(".mainsearch__btn").click();
      await warte("leer", function () { return $("#crosslist .empty"); });
      pruefe("Suche über alle ohne Treffer", titel("#crosslist"), []);
    },

    "Filter": async function () {
      await start();
      pruefe("Kachel zählt nur offene", text(".plat__meta", kachel("Alpha")),
        "6 offene Petitionen");
      await oeffne("Alpha");
      pruefe("Offene Petitionen in der Liste", titel(), OFFEN);
      pruefe("Beendete stehen getrennt", text("#pet-beendet .acc-count"), "1");
      $("#pet-beendet .acc-head").click();
      pruefe("Beendete aufgeklappt", titel("#pet-beendet"), ["Alte Mühle"]);
      $("#pet-offline .acc-head").click();
      pruefe("Offline aufgeklappt", titel("#pet-offline"), ["Verschwundene Seite"]);
      $('[data-cat="Verkehr"]').click();
      pruefe("Kategorie Verkehr", titel(),
        ["Radweg am Fluss", "Bahnhof ohne Stufen", "Buslinie 7 behalten"]);
      $('[data-cat="Freizeit"]').click();
      pruefe("Kategorie Freizeit", titel(), ["Freibad retten", "Spielplatz im Norden"]);
      $(".filterbar__reset").click();
      pruefe("Filter zurückgesetzt", titel(), OFFEN);
      $('[data-luecke="signatures"]').click();
      pruefe("Nur ohne Unterschriftenzahl", titel(), ["Buslinie 7 behalten"]);
    },

    "Land": async function () {
      for (var land of ["Deutschland", "Österreich"]) {
        await start({ prefs: { wizardDone: false }, bis: "#wizard .wiz__next" });
        $(".wiz__next").click();
        // Beide Sprachen an, damit allein das Land entscheidet.
        alle(".wiz__chips .chip:not(.on)").forEach(function (c) { c.click(); });
        $(".wiz__next").click();
        var chip = function (n) {
          return alle(".wiz__landzeile .chip").find(function (c) {
            return text(".chip__l", c) === n; }); };
        if (!chip(land).classList.contains("on")) chip(land).click();
        alle(".wiz__landzeile .chip.on").map(function (c) { return text(".chip__l", c); })
          .forEach(function (n) { if (n !== land) chip(n).click(); });
        for (var i = 0; i < 9 && $("#wizard"); i++) $(".wiz__next").click();
        await warte("Ende der Einrichtung", function () {
          return !$("#wizard") && $(".plat"); });
        await pause(60);
        pruefe("Nur " + land, alle(".plat__name").map(function (n) {
          return n.textContent; }).sort(),
          [land === "Deutschland" ? "Alpha" : "Beta", "Epsilon"]);
        pruefe(land + " ist gespeichert", gespeichert("prefs").laender,
          [land === "Deutschland" ? "DE" : "AT"]);
        pruefe(land + ": Zahl an der Kachel", text(".plat__num", kachel("Epsilon")),
          land === "Deutschland" ? "2" : "3");
      }
    },

    "Gerätesprache": async function () {
      var deutsch = ["alpha", "delta", "epsilon", "gamma"];
      // [Gerät, Sprache der App, vorgeschlagene Sprache, eingeschaltet]
      for (var g of [["fr-FR,fr", "en", "French", ["beta"]],
                     ["sw-KE", "en", "English", ["beta"]],   // dort keine Plattform
                     ["fr-FR,en-US", "en", "French", ["beta"]],
                     ["fr-FR,de-DE", "de", "Deutsch", deutsch],
                     ["", "de", "Deutsch", deutsch]]) {
        var name = (g[0] || "ohne Angabe") + ": ";
        await start({ seite: "/geraet.html?" + g[0], bis: "#wizard .wiz__next",
                      prefs: { wizardDone: false, lang: undefined } });
        pruefe(name + "App-Sprache", d.documentElement.lang, g[1]);
        $(".wiz__next").click();
        pruefe(name + "vorgeschlagen", text(".wiz__chips .chip.on .chip__l"), g[2]);
        for (var i = 0; i < 9 && $("#wizard"); i++) $(".wiz__next").click();
        await warte("Ende der Einrichtung", function () { return !$("#wizard"); });
        pruefe(name + "eingeschaltet", gespeichert("enabledPlatforms"), g[3]);
      }
      // Wer auf dem Begrüßungsbildschirm selbst wählt, bekommt diese Sprache.
      await start({ seite: "/geraet.html?fr-FR,fr", bis: "#wizard .wiz__next",
                    prefs: { wizardDone: false, lang: undefined } });
      $(".wiz__langbar .seg__b").click();
      $(".wiz__next").click();
      pruefe("Deutsch angetippt", text(".wiz__chips .chip.on .chip__l"), "Deutsch");
      // Fertig eingerichtet: die gespeicherte Sprache bleibt.
      await start({ seite: "/geraet.html?fr-FR,fr" });
      pruefe("Eingerichtete App bleibt deutsch", d.documentElement.lang, "de");
    },

    "Stand": async function () {
      for (var p of [["Alpha", /^Zuletzt aktualisiert heute$/],
                     ["Beta", /^Zuletzt aktualisiert gestern$/],
                     ["Epsilon", /^Zuletzt aktualisiert vor 5 Tagen \(\d\d\.\d\d\.\d{4}\)$/]]) {
        await start(); await oeffne(p[0]);
        pruefe(p[0], p[1].test(text(".pstand")) || text(".pstand"), true);
      }
      await start(); await oeffne("Gamma");
      pruefe("Ohne Angabe keine Zeile", $(".pstand"), null);
    },

    "Länderwahl": async function () {
      var ALLE = ["Seebad öffnen", "Almweg erhalten", "Bergbahn fahren lassen", "Offener Brief"];
      async function waehle(code) {
        await reiter("einstellungen");
        $('.landwahl [data-land="' + code + '"]').click();
        await reiter("liste");
        await oeffne("Epsilon");
      }
      await start(); await oeffne("Epsilon");
      pruefe("Ohne Wahl alle Länder", [titel(), $("#pet-land")], [ALLE, null]);
      await waehle("DE");
      pruefe("Nur Deutschland, ohne Angabe bleibt", titel(), [ALLE[0], ALLE[3]]);
      $("#pet-land .acc-head").click();
      pruefe("Der Rest steht darunter", titel("#pet-land"), [ALLE[1], ALLE[2]]);
      await start({ behalten: true });
      async function sucheAlle() {
        await reiter("liste");
        $(".mainsearch__in").value = "erhalten"; $(".mainsearch__btn").click();
        await warte("Treffer", function () { return $("#crosslist .pet"); });
        return titel("#crosslist");
      }
      pruefe("Suche über alle lässt es weg", await sucheAlle(), [OFFEN[2]]);
      await start({ behalten: true });
      await oeffne("Alpha");
      pruefe("Plattform mit einem Land unberührt", titel(), OFFEN);
      await start({ behalten: true });
      await waehle("AT");
      pruefe("Zwei Länder: wieder alles", [titel(), gespeichert("prefs").laender], [ALLE, null]);
      await waehle("AT");
      pruefe("Nur Österreich", titel(), [ALLE[1], ALLE[2], ALLE[3]]);
      await waehle("alle");
      pruefe("Alle Länder hebt es auf", [titel(), gespeichert("prefs").laender], [ALLE, null]);
      pruefe("Suche über alle findet es wieder", await sucheAlle(), [OFFEN[2], ALLE[1]]);
      await start({ prefs: { laender: ["FR"] } }); await oeffne("Epsilon");
      pruefe("Plattform ohne passendes Land zeigt alles", titel(), ALLE);
      await start({ prefs: { laender: ["<b>", 7] } }); await oeffne("Epsilon");
      pruefe("Unbrauchbare Angabe zählt nicht", titel(), ALLE);
    },

    "Sortierung": async function () {
      await start(); await oeffne("Alpha");
      function sort(s) { $('[data-sort="' + s + '"]').click(); return titel(); }
      var O = OFFEN;
      pruefe("Meiste Unterschriften", sort("viel"), [O[3], O[1], O[0], O[2], O[5], O[4]]);
      pruefe("Wenigste Unterschriften", sort("wenig"), [O[5], O[2], O[0], O[1], O[3], O[4]]);
      pruefe("Neueste zuerst", sort("neu"), [O[1], O[2], O[0], O[4], O[5], O[3]]);
      pruefe("Älteste zuerst", sort("alt"), [O[5], O[4], O[0], O[2], O[1], O[3]]);
      pruefe("Ohne Sortierung", sort(""), O);
    },

    "Frist": async function () {
      await start(); await oeffne("Alpha");
      var sätze = await (await fetch("/data/alpha.json")).json();
      function datum(i) { return sätze[i].deadline.split("-").reverse().join("."); }
      function frist(i) { return text(".pet-frist", karte(OFFEN[i])); }
      pruefe("Frist in zwölf Tagen", frist(0), "noch 12 Tage · " + datum(0));
      pruefe("Frist heute", frist(1), "endet heute");
      pruefe("Frist morgen", frist(2), "endet morgen · " + datum(2));
      pruefe("Frist vorbei", [frist(3), text(".pet-closed", karte(OFFEN[3]))],
        [null, "Frist abgelaufen " + datum(3)]);
      pruefe("Ohne Frist kein Abzeichen", [frist(4), text(".pet-closed", karte(OFFEN[4]))],
        [null, null]);
      pruefe("Unlesbare Frist kein Abzeichen", frist(5), null);
      $("#pet-beendet .acc-head").click();
      pruefe("Beendet mit Datum", [text(".pet-closed", karte("Alte Mühle")),
        text(".pet-frist", karte("Alte Mühle"))], ["beendet 10.01.2026", null]);
    },

    "Navigation": async function () {
      function ort() { return [text("#seitenname"), !!$("#petlist"), !!$(".mainsearch")]; }
      async function zurueck(bis) { w.history.back(); await warte("Zurück", bis); }
      await start();
      var anfang = ort();
      await oeffne("Alpha");
      pruefe("Plattform geöffnet", ort(), ["Alpha", true, false]);
      await reiter("einstellungen");
      pruefe("Einstellungen geöffnet", ort(), ["Einstellungen", false, false]);
      await reiter("profil");
      pruefe("Profil geöffnet", ort(), ["Profil", false, false]);
      await zurueck(function () { return text("#seitenname") === "Einstellungen"; });
      await zurueck(function () { return $("#petlist .pet"); });
      pruefe("Zweimal zurück: wieder in der Plattform", ort(), ["Alpha", true, false]);
      await zurueck(function () { return $(".mainsearch"); });
      pruefe("Noch einmal zurück: Übersicht", ort(), anfang);
      await oeffne("Beta");
      $(".backbtn").click();
      pruefe("Knopf „Alle Plattformen“", ort(), anfang);
      await oeffne("Beta");
      $("#brandhome").click();
      pruefe("Wortmarke führt zur Übersicht", ort(), anfang);
    },

    "Markieren": async function () {
      var url = "https://alpha.example/p/radweg", name = OFFEN[0];
      await start(); await oeffne("Alpha");
      $(".pet__head", karte(name)).click();
      pruefe("Karte klappt auf", [karte(name).classList.contains("open"),
        karte(OFFEN[1]).classList.contains("open")], [true, false]);
      $('[data-h="zeichnen"]', karte(name)).click();
      pruefe("Als unterschrieben markiert", [text(".pet-signed", karte(name)),
        text(".pet-signed", karte(OFFEN[1])),
        gespeichert("signedPetitions").map(function (e) { return e.url; })],
        ["unterschrieben", null, [url]]);
      await reiter("profil");
      pruefe("Profil führt die Unterschrift", alle(".signed-item__t").map(function (n) {
        return n.textContent; }), [name]);
      $(".signed-item").click();
      await warte("Sprung", function () { return $("#petlist .pet.open"); });
      pruefe("Sprung aus dem Profil", text(".pet.open .pet__title"), name);
      $('[data-h="zeichnen"]', karte(name)).click();
      pruefe("Markierung zurückgenommen", [text(".pet-signed", karte(name)),
        gespeichert("signedPetitions")], [null, []]);

      $('[data-h="archiv"]', karte(name)).click();
      $("#pet-archiv .acc-head").click();
      pruefe("Archiviert", [titel(), titel("#pet-archiv"), gespeichert("archivedPetitions")],
        [OFFEN.slice(1), [name], [url]]);
      await start({ behalten: true }); await oeffne("Alpha");
      pruefe("Archiv übersteht den Neustart", titel(), OFFEN.slice(1));
      $("#pet-archiv .acc-head").click();
      $(".pet__head", karte(name)).click();
      $('[data-h="archiv"]', karte(name)).click();
      pruefe("Aus dem Archiv zurück", [titel(), gespeichert("archivedPetitions")],
        [OFFEN, []]);

      async function wische(n, weg) {
        var p = karte(n), x = 200;
        [["pointerdown", 0], ["pointermove", weg / 2], ["pointermove", weg],
         ["pointerup", weg]].forEach(function (s) {
          p.dispatchEvent(new w.PointerEvent(s[0], { bubbles: true, cancelable: true,
            pointerType: "touch", clientX: x + s[1], clientY: 300 })); });
        await pause(260);
      }
      await wische(OFFEN[1], -40);
      pruefe("Kurzes Wischen tut nichts", titel(), OFFEN);
      await wische(OFFEN[1], -120);
      pruefe("Wischen nach links archiviert", titel().indexOf(OFFEN[1]), -1);
      await wische(OFFEN[2], 120);
      pruefe("Wischen nach rechts markiert", text(".pet-signed", karte(OFFEN[2])),
        "unterschrieben");
    },

    "Weitere anzeigen": async function () {
      function stand() { return [titel().length, text(".petlist .mehr__t")]; }
      await start(); await oeffne("Gamma");
      pruefe("Erste Portion", stand(), [300, "300 von 650 angezeigt"]);
      $(".petlist .mehr button").click();
      pruefe("Zweite Portion", stand(), [600, "600 von 650 angezeigt"]);
      $(".petlist .mehr button").click();
      pruefe("Rest, Knopf weg", stand(), [650, null]);
      pruefe("Jede Petition einmal", new Set(titel()).size, 650);
      $(".backbtn").click(); await oeffne("Alpha");
      pruefe("Kurze Liste ohne Knopf", stand(), [6, null]);
    },

    "Neue Plattform": async function () {
      function box() { return $(".neuplat"); }
      function namen() { return alle(".neuplat__l li").map(function (l) {
        return l.textContent.replace(/\s+/g, " ").trim(); }); }
      await start({ speicher: { enabledPlatforms: '["alpha"]' } });
      pruefe("Erster Start: alles gilt als bekannt",
        [!!box(), gespeichert("bekanntePlattformen").length], [false, 5]);

      await start({ speicher: { enabledPlatforms: '["alpha"]',
        bekanntePlattformen: '["alpha","delta","gamma"]' } });
      // Epsilon ist deutsch wie Alpha und steht deshalb vor Beta (englisch).
      pruefe("Neue Plattformen gemeldet", [text(".neuplat .hint-title"), namen()],
        ["2 neue Plattformen in der App",
         ["Epsilon DeutschEinschalten", "Beta EnglischEinschalten"]]);
      await start({ behalten: true });
      pruefe("Neustart lässt die Box stehen", !!box(), true);
      await reiter("einstellungen"); await reiter("liste");
      pruefe("Reiterwechsel auch", !!box(), true);
      $(".neuplat__b").click();
      pruefe("Einschalten wirkt, Box bleibt",
        [gespeichert("enabledPlatforms"), !!kachel("Epsilon"), namen()[0]],
        [["alpha", "epsilon"], true, "Epsilon Deutsch Eingeschaltet"]);
      $(".neuplat .hint-dismiss").click();
      pruefe("Schließen entfernt sie", !!box(), false);
      await start({ behalten: true });
      pruefe("Und zwar dauerhaft, Beta bleibt aus",
        [!!box(), gespeichert("enabledPlatforms")], [false, ["alpha", "epsilon"]]);

      await start({ speicher: { enabledPlatforms: "[]",
        bekanntePlattformen: '["alpha","beta","delta","gamma"]' }, bis: ".neuplat" });
      pruefe("Auch ohne eingeschaltete Plattform", text(".neuplat .hint-title"),
        "Neue Plattform in der App");
    },

    "Sprache": async function () {
      /* Jeder fest geschriebene Textschlüssel braucht beide Sprachen, sonst
         steht deutscher Rückfalltext in der englischen Oberfläche. */
      var js = await (await fetch("/app.js")).text(), keys = {}, m;
      var re = /\bT\(\s*"([\w.]+)"\s*[,)]/g;
      while ((m = re.exec(js))) keys[m[1]] = 1;
      await start();
      function da(sprache, pfad) {
        return typeof pfad.split(".").reduce(function (o, k) {
          return o && o[k]; }, w.PM_TEXTS[sprache]) === "string";
      }
      keys = Object.keys(keys);
      pruefe("Textschlüssel gefunden", keys.length > 400, true);
      pruefe("Alle Texte auf Englisch da", keys.filter(function (k) {
        return !da("en", k); }), ["legal.impressumHtml"]);   // mit Absicht
      pruefe("Alle Texte auf Deutsch da", keys.filter(function (k) {
        return !da("de", k); }), []);
      pruefe("Unbekannter Schlüssel fällt auf", da("en", "gibt.es.nicht"), false);
      function rahmen() { return [d.documentElement.lang, text('.tab[data-tab="liste"] span'),
        text('.tab[data-tab="einstellungen"] span'), text(".welcome__t"),
        gespeichert("prefs").lang]; }
      function waehle(n) { alle(".seg__b").find(function (b) {
        return b.textContent.indexOf(n) >= 0; }).click(); }
      /* Abschnitt „Barrierefreiheit“ aufgeklappt bei 375 px: Aufbau, Mail-
         Adresse eingesetzt, nichts breiter als sein Kasten. */
      async function barriere(lang, name) {
        await start({ prefs: { lang: lang } });
        frame.style.width = "375px";
        var e = await warte(name, function () {
          return alle(".support--legal .support__item").find(function (n) {
            return text(".support__head", n) === name; }); });
        $(".support__head", e).click();
        await warte("offen", function () { return $(".support__body", e).offsetHeight; });
        var b = $(".support__body", e), a = $("a", b);
        function breit() { return alle("*", b).concat(b).filter(function (n) {
          return n.getBoundingClientRect().right > 375 ||
                 n.scrollWidth > n.clientWidth + 1 && n.clientWidth; }).length; }
        var ist = [alle("h3", b).map(function (n) { return n.textContent; }),
          alle("ul", b).map(function (n) { return n.children.length; }),
          alle("p, li, h3", b).filter(function (n) { return !n.textContent.trim(); }).length,
          a.getAttribute("href"), a.textContent, breit()];
        a.textContent = new Array(80).join("x");
        return [ist, breit() > 0];
      }
      var post = "mail@petitionsmanager.app", b = await barriere("de", "Barrierefreiheit");
      pruefe("Barrierefreiheit deutsch", b[0], [["Das geht",
        "Das geht noch nicht oder ist offen"], [5, 3], 0, "mailto:" + post, post, 0]);
      pruefe("Zu Breites fiele auf", b[1], true);
      b = await barriere("en", "Accessibility");
      pruefe("Barrierefreiheit englisch", b[0], [["What works",
        "What does not work yet or is still open"], [5, 3], 0, "mailto:" + post, post, 0]);
      pruefe("Zu Breites fiele auch dort auf", b[1], true);
      /* Spracheinträge wie "avaaz_en" erben die Übersetzung ihrer Organisation. */
      async function plattformtexte(lang) {
        await start({ seite: "/geraet.html?en#avaaz_en,threefifty_en,eko_en",
          prefs: { lang: lang },
          speicher: { enabledPlatforms: '["avaaz_en","threefifty_en","eko_en"]' } });
        return [text(".plat__tag", kachel("avaaz_en")),
          d.body.textContent.indexOf("mit globalem Netzwerk") >= 0];
      }
      pruefe("Plattform-Texte englisch", await plattformtexte("en"),
        ["Global citizens' movement", false]);
      pruefe("Plattform-Texte deutsch", await plattformtexte("de"),
        ["Globale Bürgerbewegung", true]);
      function arten() { return alle(".pet__catbar").map(function (n) {
        return n.textContent.trim(); }); }
      await oeffne("avaaz_en");
      pruefe("Avaaz-Arten deutsch", arten(), ["Bürgerpetition",
        "Avaaz-Kampagne (Unterschriften)", "Avaaz-Kampagne (Spenden)"]);
      await plattformtexte("en"); await oeffne("avaaz_en");
      pruefe("Avaaz-Arten englisch", arten(), ["Citizens' petition",
        "Avaaz campaign (signatures)", "Avaaz campaign (donations)"]);
      $(".pet__catbar").click();
      var ort = [text(".filterbar__cat b"), titel()];
      $(".filterbar__cross").click();
      await warte("Suche", function () { return $("#crosslist .pet"); });
      pruefe("Filter über den Rohwert, Anzeige übersetzt",
        ort.concat([text(".crosshead b"), titel("#crosslist")]),
        ["Citizens' petition", ["Protect the reef"],
         "Citizens' petition", ["Protect the reef"]]);
      await plattformtexte("en"); await oeffne("threefifty_en");
      pruefe("350.org-Arten englisch", arten(),
        ["Sign-up", "Letter campaign", "Campaign", "Survey", "Petition",
         "Email campaign"]);
      $(".backbtn").click(); await oeffne("eko_en");
      pruefe("Ekō-Kategorien englisch", arten(), ["Petition", "Fundraiser",
        "Animal rights", "Human rights and civil liberties", "Workers' rights",
        "Anti-racism", "Privatization and political meddling",
        "Extractives and climate", "Global", "Germany", "New Topic", "Verkehr"]);
      await plattformtexte("de"); await oeffne("eko_en");
      pruefe("Ekō-Kategorien deutsch", arten(), ["Petition", "Spendenaufruf",
        "Tierrechte", "Menschen- und Bürgerrechte", "Arbeitsrechte",
        "Gegen Rassismus", "Privatisierung und politische Einflussnahme",
        "Rohstoffabbau und Klima", "Weltweit", "Deutschland", "New Topic", "Verkehr"]);
      alle(".pet__catbar")[2].click();
      pruefe("Ekō filtert über den Rohwert", [text(".filterbar__cat b"), titel()],
        ["Tierrechte", ["Ekō 3"]]);
      await start(); await reiter("einstellungen");
      var de = rahmen();
      pruefe("Deutsch", de, ["de", "Liste", "Einstellungen", "Einstellungen", "de"]);
      waehle("English");
      pruefe("Englisch", rahmen(), ["en", "List", "Settings", "Settings", "en"]);
      await reiter("liste"); await oeffne("Beta");
      pruefe("Petition in Englisch, sonst Original", titel(),
        ["A riverside path for all", "Schulgarten"]);
      await reiter("einstellungen"); waehle("Deutsch");
      pruefe("Zurück auf Deutsch", rahmen(), de);
      await reiter("liste"); await oeffne("Beta");
      pruefe("Petition wieder deutsch", titel(), ["Uferweg für alle", "Schulgarten"]);
    },

    "Sicherung": async function () {
      var url = "https://alpha.example/p/bahnhof";
      function abzug() { return ["favorites", "enabledPlatforms", "archivedPetitions"]
        .map(gespeichert).concat((gespeichert("signedPetitions") || [])
          .map(function (e) { return e.url + "|" + e.title; })); }
      await start({ speicher: {
        favorites: '["beta"]', enabledPlatforms: '["alpha","beta"]',
        archivedPetitions: '["https://alpha.example/p/bus"]',
        signedPetitions: JSON.stringify([{ url: url, title: "Bahnhof ohne Stufen",
          platform: "alpha", ts: "2026-05-01T10:00:00Z" }]) } });
      var soll = abzug(), blob = null;
      await reiter("profil");
      w.URL.createObjectURL = function (b) { blob = b; return "blob:test"; };
      d.addEventListener("click", function (e) {     // nichts auf die Platte legen
        if (e.target.closest("a[download]")) e.preventDefault(); }, true);
      $(".io__btn").click();
      var sicherung = await blob.text(), obj = JSON.parse(sicherung);
      pruefe("Sicherung ausgegeben", [obj.app, obj.type, obj.data.favorites],
        ["PetitionsManager", "backup", '["beta"]']);

      await start(); await reiter("profil");
      pruefe("Vor dem Einspielen leer", [abzug(), alle(".signed-item").length],
        [[null, null, null], 0]);
      await datei("{kaputt");
      pruefe("Kaputte Datei abgelehnt", [abzug(),
        text(".io__note").indexOf("Import fehlgeschlagen")], [[null, null, null], 0]);
      await datei(sicherung);
      pruefe("Sicherung eingespielt", [abzug(), text(".io__note")],
        [soll, "✓ Importiert: 1 Favoriten, 1 unterschrieben, 1 archiviert."]);
      await reiter("liste");
      pruefe("Eingespielte Plattformen gelten", alle(".plat__name").map(function (n) {
        return n.textContent; }).sort(), ["Alpha", "Beta"]);

      // Eine Sicherung darf nicht bestimmen, woher die Daten kommen.
      obj.data.dataBase = location.origin + "/fremd";
      obj.data.favorites = '["alpha"]';
      for (var eigen of [null, "./data"]) {
        await start({ speicher: eigen ? { dataBase: eigen } : {} });
        await reiter("profil"); abrufe = [];
        await datei(JSON.stringify(obj));
        await pause(50);
        pruefe("Datenquelle bleibt (" + (eigen || "keine gespeichert") + ")",
          [localStorage.getItem("dataBase"), gespeichert("favorites"),
           abrufe.filter(function (u) { return u.indexOf("/fremd") >= 0; })],
          [eigen, ["alpha"], []]);
      }
    },

    /* Ohne die CSP aus index.html: nur so zeigt sich, ob fremder Code liefe.
       Mit ihr hielte schon der Browser ihn auf, und die Prüfung bewiese nichts. */
    "Fremde Texte": async function () {
      function gefahr() {
        var a = [];
        alle("*").forEach(function (n) {
          Array.from(n.attributes).forEach(function (at) {
            if (/^on/i.test(at.name)) a.push(n.localName + "[" + at.name + "]");
            if (/^(xlink:)?(href|src|action)$/i.test(at.name) &&
                /^\s*javascript:/i.test(at.value.replace(/[\t\n\r]/g, "")))
              a.push(n.localName + "=" + at.value.slice(0, 40));
          });
          if (/^(script|iframe|form|style)$/.test(n.localName) && $("#content").contains(n) &&
              !n.matches(".search, .mainsearch, #content form[role=search]"))
            a.push(n.localName);
        });
        return a;
      }
      async function beschreibung(name) {
        $(".pet__head", karte(name)).click();
        $(".descacc", karte(name)).open = true;
        return warte("Volltext", function () {
          var b = $(".pet__desc", karte(name));
          return b && !$(".count-note", b) && b; });
      }
      await start({ seite: "/ohne-csp.html" });
      var probe = d.createElement("div");
      probe.innerHTML = '<img src=x onerror="top.BOESE.push(1)">' +
        '<a href="java\tscript:1">x</a>';
      $("#content").appendChild(probe);
      await warte("Gegenprobe", function () { return window.BOESE.length; });
      pruefe("Gegenprobe: eingeschleuster Code läuft und wird gefunden",
        [window.BOESE, gefahr().length], [[1], 2]);
      window.BOESE = []; probe.remove();
      pruefe("Übersicht sauber", gefahr(), []);

      await oeffne("Delta");
      var boese = "<img src=x onerror=top.BOESE.push('titel')>Harmlos klingend";
      pruefe("Titel steht als Text da", titel()[0], boese);
      $(".pabout__head").click(); $(".nerd").open = true;
      var box = await beschreibung(boese);
      await pause(120);
      pruefe("Böser Volltext: nichts Gefährliches übrig", gefahr(), []);
      pruefe("Böser Volltext: Lesbares bleibt",
        [box.textContent.replace(/\s+/g, " ").trim(),
         alle("a", box).map(function (a) { return a.getAttribute("href"); }),
         alle("img", box).map(function (i) { return i.getAttribute("src"); }),
         alle("[style]", box).length],
        ["VorherLink eins Link zwei Link dreiSendenNachher",
         [null, null, "https://delta.example/gut"], ["https://delta.example/b.jpg"], 0]);
      alle("a", box).forEach(function (a) {
        if (!a.hasAttribute("href")) a.click(); });
      pruefe("Petitionslink ohne javascript:",
        $(".pet__extlink", karte(boese)).getAttribute("href"), "#");
      await reiter("liste"); await oeffne("Alpha");
      box = await beschreibung("Radweg am Fluss");
      await warte("Ähnliche", function () { return $(".simrow[data-url]"); });
      pruefe("Ähnliche Petitionen sauber", [alle(".simrow__t").length, gefahr()], [5, []]);
      pruefe("Kaputte Prozentangabe in der Adresse stört nicht",
        alle(".simrow__slug").map(function (n) { return n.textContent; }),
        ["100%-mehr", "mühle"]);
      pruefe("Kein fremder Code gelaufen", window.BOESE, []);

      var quelle = Object.values(await (await fetch("/data/alpha.t0.json")).json())[0];
      var roh = new DOMParser().parseFromString("<body>" + quelle, "text/html").body;
      box = box.cloneNode(true);
      alle("img", box).forEach(function (i) { i.removeAttribute("class"); });
      pruefe("Guter Volltext unverändert", box.innerHTML, roh.innerHTML);
      pruefe("Absätze, Listen, Links, Fettdruck da", ["p", "li", "a[href]", "strong, b", "img"]
        .map(function (s) { return alle(s, box).length; }), [2, 2, 2, 2, 1]);
    },

    async ladefehler() {
      for (var g of [["de", "Petitionen konnten nicht geladen werden. " +
          "Bitte die Internetverbindung prüfen.", "Erneut versuchen"],
        ["en", "Petitions could not be loaded. " +
          "Please check the internet connection.", "Try again"]]) {
        await start({ seite: "/geraet.html?de", bis: ".empty button",
          prefs: { lang: g[0] }, speicher: { testOhneDaten: "1" } });
        var zeige = function () { return [text(".empty [role=alert]"), text(".empty button")]; };
        pruefe("Meldung mit Knopf " + g[0], zeige(), g.slice(1));
        if (g[0] === "en") break;
        await reiter("profil");
        pruefe("Meldung bleibt beim Reiterwechsel", zeige(), g.slice(1));
        await reiter("liste");
        var alt = $(".empty button");
        alt.click();
        await warte("neue Meldung", function () {
          var b = $(".empty button"); return b && b !== alt && d.activeElement === b; });
        localStorage.removeItem("testOhneDaten");
        $(".empty button").click();
        await warte("Petitionen", function () { return $(".plat"); });
        pruefe("Erneut versuchen lädt die Petitionen",
          [!!kachel("Alpha"), !!$(".empty [role=alert]")], [true, false]);
      }
    }
  };

  (async function () {
    var nur = new URLSearchParams(location.search).get("nur"), zeiten = {};
    for (var g of Object.keys(gruppen)) {
      if (nur && g !== nur) continue;
      var t = Date.now(), n = liste.length;
      try { await gruppen[g](); }
      catch (e) { liste.push({ name: "Abbruch", ok: false, ist: String(e && e.stack || e),
                               soll: "" }); }
      liste.slice(n).forEach(function (e) { e.gruppe = g; });
      zeiten[g] = Date.now() - t;
    }
    if (frame) frame.remove();
    var aus = JSON.stringify({ liste: liste, zeiten: zeiten });
    document.getElementById("ergebnis").textContent = aus;
    fetch("/ergebnis", { method: "POST", body: aus });
  })();
})();

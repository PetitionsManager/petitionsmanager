  // ---- Daten laden -----------------------------------------------------------
  /* `geduld`: so viele Millisekunden auf den ANFANG der Antwort warten. Eine
     große Liste, die einmal fließt, darf danach dauern, so lange sie will. */
  function fetchJSON(url, cacheMode, geduld) {
    var antwort = fetch(url, { cache: cacheMode || "no-store" });
    return (geduld ? withTimeout(antwort, geduld) : antwort).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status); return r.json();
    });
  }
  function isRemote(base) { return /^https?:/i.test(base); }
  /* Auf der Website zeigen „mitgeliefert" und „live" auf denselben Ordner. */
  function aufDerWebsite() {
    return new URL(BUNDLED_BASE, location.href).href === LIVE_BASE;
  }
  /* Eigene Dateien mit "no-store", sonst hält der HTTP-Cache alte Stände fest
     (das hat am 28.7.26 dreimal eine veraltete app.js vorgetäuscht). Für die
     Live-Quelle dagegen ausdrücklich der normale Cache: die Listen sind
     zusammen ~14 MB, die dürfen nicht bei jedem Start neu über die
     Mobilfunkverbindung kommen. Pages schickt max-age=600 und einen ETag, die
     Daten wechseln ohnehin nur einmal täglich. */
  function fetchFrom(base, path) {
    return fetchJSON(base + "/" + path,
                     isRemote(base) ? "default" : "no-store",
                     isRemote(base) && !aufDerWebsite() ? LIVE_PROBE_MS : 0);
  }
  /* Holt eine Datendatei und fällt auf die mitgelieferten Daten zurück, wenn
     die Live-Quelle unterwegs wegbricht — Verbindung verloren, Pages-Ausfall.
     Der Service Worker kann das nicht abfangen: sein fetch-Handler lässt
     fremde Herkunft absichtlich unangetastet durch, cached davon also nichts.

     Grenze des Rückfalls, bewusst so gelassen: die Paketnummer eines Volltexts
     (r.tc) stammt aus der Liste, die geladen wurde. Live- und Paketstand
     vergeben Nummern unabhängig voneinander — CI und lokaler Lauf kennen nicht
     dieselben Petitionen (am 29.7.26: 1.895 gegen 1.865 bei WeAct). Für eine
     erst kürzlich hinzugekommene Petition kann die Nummer daher auseinander
     laufen. Schlimmster Fall ist kein falscher Text, sondern keiner: die Pakete
     sind nach URL geschlüsselt, ein Fehlgriff findet den Eintrag einfach nicht
     und die Karte zeigt „kein ausführlicher Text". Das ist der Preis dafür,
     dass die App bei Verbindungsverlust überhaupt weiterläuft. */
  function fetchData(path) {
    return fetchFrom(state.base, path).catch(function (err) {
      if (state.base === BUNDLED_BASE) throw err;
      return fetchFrom(BUNDLED_BASE, path);
    });
  }
  /* Wann das Manifest zuletzt geholt wurde, in Millisekunden. 0 = noch nie.
     Steuert die Auffrischung bei Wiederaufnahme, siehe refreshIfStale(). */
  var manifestGeholt = 0;

  /* Bewusst getrennt vom Holen: refreshManifest() muss den neuen Stand erst
     VERGLEICHEN dürfen, bevor er den alten ersetzt. */
  function uebernehmeManifest(m) {
    state.manifest = m;
    manifestGeholt = Date.now();
    manifestNamenSetzen();  // Plattformnamen in die gewählte Sprache bringen
    pruneTextLibrary();   // erst jetzt möglich: braucht die Kennungen
    return m;
  }
  // `m` reicht resolveBase() durch, wenn es das Manifest schon geholt hat.
  function loadManifest(m) {
    return (m ? Promise.resolve(m) : fetchData("manifest.json"))
      .then(uebernehmeManifest);
  }
  /* Läuft der Abruf schon (Slider, Suche, Unterschriften-Runde), hängt sich der
     zweite an – sonst käme Change.org mit über 40 MB doppelt über das Netz. */
  var datenAbruf = {};
  function loadPlatformData(key) {
    if (state.dataCache[key]) return Promise.resolve(state.dataCache[key]);
    var id = state.base + "|" + manifestGeholt + "|" + key;
    if (datenAbruf[id]) return datenAbruf[id];
    function weg() { delete datenAbruf[id]; }
    datenAbruf[id] = fetchData(key + ".json").then(function (arr) {
      state.dataCache[key] = arr; return arr;
    });
    datenAbruf[id].then(weg, weg);
    return datenAbruf[id];
  }

  /* Offline-Vorrat der INSTALLIERTEN Web-App: die Listen der aktivierten
     Plattformen einmal je Datenstand in den Cache des Service Workers legen.
     Früher geschah das nebenbei, weil „Im Trend" jede Liste lud. Jetzt läuft
     es nach dem Start, eine Liste nach der anderen und ohne sie einzulesen.
     Im Browser-Tab, bei „Daten sparen" und in der APK (bringt ihre Daten mit)
     passiert nichts.
     Der Cache wird mit abgefragt: ein App-Update räumt ihn leer (sw.js,
     activate), der Merker im localStorage wüsste davon nichts. */
  var VORRAT_NACH_MS = 5000;
  var vorratLaeuft = false;
  function installiert() {
    return navigator.standalone === true || !!(window.matchMedia &&
      window.matchMedia("(display-mode: standalone)").matches);
  }
  function offlineVorrat() {
    if (vorratLaeuft || !installiert() || !state.online || !window.caches ||
        // Fremde Herkunft reicht der Service Worker nur durch (sw.js, fetch).
        new URL(state.base, location.href).origin !== location.origin ||
        !navigator.serviceWorker ||
        !navigator.serviceWorker.controller ||
        (navigator.connection && navigator.connection.saveData)) return;
    vorratLaeuft = true;
    setTimeout(function () {
      var stand = {};
      try { stand = JSON.parse(LS.getItem("offlineVorrat")) || {}; }
      catch (e) {}
      livePlatforms().filter(function (p) { return isEnabled(p.key); })
        .reduce(function (kette, p) {
          var url = state.base + "/" + p.key + ".json";
          return kette.then(function () {
            return caches.match(url);
          }).then(function (da) {
            if (da && stand[p.key] === p.generated_at) return;
            return fetch(url).then(function (res) {
              if (!res.ok) return;
              return res.blob().then(function () {
                stand[p.key] = p.generated_at;
                merken("offlineVorrat", JSON.stringify(stand));
              });
            });
          })["catch"](function () {});
        }, Promise.resolve())
        .then(function () { vorratLaeuft = false; });
    }, VORRAT_NACH_MS);
  }

  /* Jüngster Scrape-Zeitpunkt eines Manifests, in Millisekunden.
     Date.parse statt Textvergleich ist Pflicht: die Zeitstempel tragen
     unterschiedliche Zonen ("…+00:00" aus der CI, "…-06:00" vom lokalen Lauf),
     als Zeichenketten verglichen käme die falsche Reihenfolge heraus. */
  function manifestStamp(m) {
    var best = 0;
    ((m && m.platforms) || []).forEach(function (p) {
      var t = Date.parse(p.generated_at || "");
      if (t && t > best) best = t;
    });
    return best;
  }
  function withTimeout(p, ms) {
    return new Promise(function (resolve, reject) {
      var fertig = false;
      var t = setTimeout(function () {
        if (!fertig) { fertig = true; reject(new Error("Zeitüberschreitung")); }
      }, ms);
      p.then(function (v) {
        if (!fertig) { fertig = true; clearTimeout(t); resolve(v); }
      }, function (e) {
        if (!fertig) { fertig = true; clearTimeout(t); reject(e); }
      });
    });
  }
  /* Bei "auto": Live-Daten nehmen, wenn sie erreichbar UND nicht älter sind als
     die mitgelieferten. Der Vergleich ist nötig, weil beide Stände auseinander
     laufen können — die APK bringt einen Stand vom Bauzeitpunkt mit, der
     CI-Lauf veröffentlicht täglich neu, kann aber auch mal ausfallen (am
     29.7.26 lief er ins Job-Limit und veröffentlichte nichts). Scheitert die
     Prüfung, bleibt es beim App-Paket; die App startet also auch im Flugmodus.
     Liefert das Manifest der gewählten Quelle, damit es niemand noch einmal
     holt, oder nichts, wenn keines da ist. */
  function resolveBase() {
    if (state.baseSetting !== AUTO) {
      state.base = state.baseSetting;
      state.baseAuto = null; state.baseWhy = null;
      return Promise.resolve();
    }
    state.base = BUNDLED_BASE;      // Rückfall, bis die Prüfung etwas Besseres weiß
    if (aufDerWebsite())
      return fetchFrom(LIVE_BASE, "manifest.json").then(function (m) {
        state.base = LIVE_BASE;
        state.baseAuto = "live"; state.baseWhy = "settings.whyLive";
        return m;
      }, function () {
        state.baseAuto = "bundled"; state.baseWhy = "settings.whyNoConnection";
      });
    var eigen = fetchFrom(BUNDLED_BASE, "manifest.json")
                  .catch(function () { return null; });
    var live = withTimeout(fetchFrom(LIVE_BASE, "manifest.json"), LIVE_PROBE_MS)
                  .catch(function () { return null; });
    return Promise.all([live, eigen]).then(function (r) {
      var mLive = r[0], mEigen = r[1];
      if (!mLive) {
        state.baseAuto = "bundled";
        state.baseWhy = mEigen ? "settings.whyLiveUnreachable"
                               : "settings.whyNoConnection";
        return mEigen;
      }
      if (mEigen && manifestStamp(mEigen) > manifestStamp(mLive)) {
        state.baseAuto = "bundled";
        state.baseWhy = "settings.whyBundledNewer";
        return mEigen;
      }
      state.base = LIVE_BASE;
      state.baseAuto = "live";
      state.baseWhy = "settings.whyLive";
      return mLive;
    });
  }

  /* ⚠️ state.baseWhy hält seit 12.8.2026 den SCHLÜSSEL, nicht den fertigen
     Text. Vorher stand dort das Ergebnis von T(...), und resolveBase() läuft
     genau einmal beim Start: nach einem Sprachwechsel blieb die Begründung in
     der alten Sprache stehen. Sichtbar wurde das erst, als „Über die App" sie
     anzeigte — der Datenquellen-Umschalter, der sie sonst zeigt, ist
     ausgeblendet (ZEIGE.datenquelle). Die Rückfalltexte stehen hier an einer
     Stelle, damit sie nicht an jeder Fundstelle abweichen können. */
  var BASE_WHY_FALLBACK = {
    "settings.whyLiveUnreachable": "Live-Daten nicht erreichbar",
    "settings.whyNoConnection":    "Keine Verbindung",
    "settings.whyBundledNewer":    "Mitgelieferte Daten sind neuer",
    "settings.whyLive":            "Tagesaktuell von GitHub Pages"
  };
  function baseWhyText() {
    if (!state.baseWhy) return "";
    return T(state.baseWhy, BASE_WHY_FALLBACK[state.baseWhy] || "");
  }
  /* Quelle gewechselt: alles Geladene verwerfen und neu auflösen. textChunks
     MUSS mit weg, sonst behält die App die Volltexte der alten Quelle — das
     war in der Prompt-Variante vorher ein stiller Fehler. Bewusst nicht boot():
     das hängt bei jedem Aufruf erneut Scroll- und matchMedia-Horcher an. */
  function datenVergessen() {
    state.dataCache = {}; textChunks = {}; simPakete = {};
  }
  function reloadData() {
    datenVergessen(); state.manifest = null;
    content.innerHTML = '<div class="empty">' +
      esc(T("msg.loading", "Lade Daten …")) + "</div>";
    return resolveBase().then(loadManifest).then(function () { render(); })
      .catch(function () {
        content.innerHTML = '<div class="empty">' +
          T("msg.loadError", "Daten konnten nicht geladen werden.<br>" +
            "Prüfe die <b>Datenquelle</b> in den Einstellungen.") + "</div>";
      });
  }

  /* ---- Datenstand auffrischen, wenn die App zurückkommt (29.8.2026) --------
     loadManifest() lief bis hierher NUR beim Kaltstart. Eine App, die im
     Hintergrund liegt statt neu zu starten — auf dem Telefon der Regelfall —
     behielt ihren Datenstand damit unbegrenzt: die Kacheln zeigten die Zahlen
     des letzten Kaltstarts, und countNew() meldete dessen Neuzugänge. So kam
     die Tagesmeldung auf „Heute nichts Neues", während im ausgelieferten
     Manifest 358 Neuzugänge standen. Vom Nutzer am 29.8.2026 daran bemerkt,
     dass er „manuell refreshen" musste.

     ⚠️ Ein NICHT neueres Manifest wird verworfen, samt Quelle. Ohne das wäre
     die Auffrischung ein Rückschritt: resolveBase() fällt ohne Netz auf das
     App-Paket zurück, und dessen Stand ist älter als der, der schon geladen
     war — die Zahlen sprängen beim Wiederaufnehmen auf den Bauzeitpunkt der
     App. Deshalb läuft uebernehmeManifest() erst NACH dem Vergleich: sonst
     hätte pruneTextLibrary() längst die Textpakete der Plattformen aus dem
     Cache geräumt, die im App-Paket noch fehlen.

     ⚠️ dataCache und textChunks müssen mit weg, sobald der Stand wechselt —
     sonst nennt die Kachel die neue Anzahl und die Liste darunter zeigt die
     alte. Denselben Grund nennt reloadData() für den Quellenwechsel. */
  var REFRESH_MIN_MS = 5 * 60 * 1000;   // höchstens alle fünf Minuten fragen
  var refreshLaeuft = false;

  function refreshManifest() {
    var altStamp = manifestStamp(state.manifest);
    var vorher = { base: state.base, auto: state.baseAuto, why: state.baseWhy };
    var zurueck = function () {
      state.base = vorher.base;
      state.baseAuto = vorher.auto;
      state.baseWhy = vorher.why;
      return false;
    };
    return resolveBase().then(function (m) {
      return m || fetchData("manifest.json");
    }).then(function (m) {
      // Auch ohne Änderung merken, sonst fragt jeder Tabwechsel erneut.
      manifestGeholt = Date.now();
      if (!(manifestStamp(m) > altStamp)) return zurueck();
      uebernehmeManifest(m);
      datenVergessen();
      return true;
    })["catch"](zurueck);
  }

  /* Drei Auslöser, weil keiner davon überall feuert: sichtbar geworden, aus
     dem bfcache zurück, Fenster wieder im Vordergrund. In der APK bekommt der
     WebView kein onPause/onResume gesetzt (MainActivity hat die Methoden gar
     nicht) — dort ist „focus" oft das einzige Signal. Mehrfaches Auslösen
     kostet nichts, refreshLaeuft und REFRESH_MIN_MS fangen es ab. */
  function refreshIfStale() {
    if (!state.manifest) return;          // der Erststart lädt noch selbst
    if (document.visibilityState === "hidden") return;
    if (refreshLaeuft) return;
    if (Date.now() - manifestGeholt < REFRESH_MIN_MS) return;
    // Den Assistenten nicht unter den Händen wegziehen.
    if (document.body.classList.contains("wizard-open")) return;
    // Ebenso wenig die Daten unter einer laufenden Unterschriften-Runde.
    if (runde) return;
    refreshLaeuft = true;
    refreshManifest().then(function (geaendert) {
      refreshLaeuft = false;
      if (!geaendert) return;
      render();
      /* Die Tagesmeldung neu bewerten — sie hängt an genau den Zahlen, die
         sich gerade geändert haben. Zweimal meldet sie deswegen nicht: tick()
         steigt bei n.lastDate === today sofort wieder aus. */
      scheduleNotify();
      offlineVorrat();
    });
  }

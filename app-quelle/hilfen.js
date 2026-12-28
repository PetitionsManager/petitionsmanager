  // ---- Hilfen ----------------------------------------------------------------
  /* Meldung nur für Vorleseprogramme: was gerade geschehen ist. */
  function ansage(text) {
    var a = document.getElementById("ansage");
    if (!a) return;
    a.textContent = "";
    setTimeout(function () { a.textContent = text; }, 60);
  }
  /* Klappt `kasten` um und sagt den Zustand am Knopf an. */
  function klappen(knopf, kasten, offen) {
    kasten.classList.toggle("open", offen);
    knopf.setAttribute("aria-expanded", offen ? "true" : "false");
  }
  /* Erst rechnen, wenn das Tippen kurz ruht: eine Suche über 8.000 Petitionen
     bei jedem Buchstaben ließ das Eingabefeld stocken. */
  var TIPP_PAUSE = 180;
  function entprellt(fn) {
    var t = null;
    var f = function () { clearTimeout(t); t = setTimeout(fn, TIPP_PAUSE); };
    f.halt = function () { clearTimeout(t); };
    return f;
  }
  /* Karten in Portionen. `stand` merkt sich über das Neuzeichnen hinweg, wie
     viele schon zu sehen waren, sonst spränge die Liste nach dem Wischen
     einer späten Karte auf die erste Portion zurück. */
  function inPortionen(box, items, portion, stand, id, karte) {
    var n = 0, knopf = null;
    function weiter(bis) {
      var erste = null;
      if (knopf) knopf.remove();
      items.slice(n, bis).forEach(function (r) {
        var k = karte(r);
        erste = erste || k;
        box.appendChild(k);
      });
      n = Math.min(bis, items.length);
      stand[id] = n;
      if (n >= items.length) return erste;
      knopf = el('<div class="mehr"><p class="mehr__t">' +
        esc(fill(T("liste.gezeigt"), { n: nf.format(n),
          total: nf.format(items.length) })) + "</p>" +
        '<button class="btn-secondary" type="button">' +
        esc(T("liste.weitere")) + "</button></div>");
      knopf.querySelector("button").addEventListener("click", function () {
        var k = weiter(n + portion);
        var ziel = k && k.querySelector(".pet__toggle");
        if (ziel) ziel.focus({ preventScroll: true });
      });
      box.appendChild(knopf);
      return erste;
    }
    weiter(Math.max(portion, stand[id] || 0));
  }
  function el(html) { var t = document.createElement("template");
    t.innerHTML = html.trim(); return t.content.firstChild; }
  function esc(s) { return (s == null ? "" : String(s))
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;"); }

  /* decodeURIComponent wirft bei „%" ohne gültige Ziffern dahinter; eine
     einzige solche Adresse ließ den ganzen Block leer. */
  function entschluesselt(s) {
    try { return decodeURIComponent(s); } catch (e) { return s; }
  }

  /* Nur harmlose Schemata als Navigationsziel zulassen. Die Petitions-URL
     gehört beliebigen Dritten; esc() verhindert nur den Ausbruch aus dem
     Attribut, nicht ein href="javascript:…". Kontrollzeichen werden entfernt,
     sonst täuscht "java\tscript:" das Schema vor. Serverseitig filtert
     sanitize_fragment bereits; dies ist die zweite Verteidigungslinie. */
  function sichereUrl(u) {
    var s = (u == null ? "" : String(u)).replace(/[\t\n\r]/g, "").trim();
    return /^(https?:|mailto:)/i.test(s) ? s : "#";
  }
  function ampClass(o) { return "amp" + (o >= 1 && o <= 5 ? o : 0); }

  function loadEnabled() {
    var raw = LS.getItem("enabledPlatforms");
    if (raw) { try { return new Set(JSON.parse(raw)); } catch (e) {} }
    return null;   // null = "alle Live-Plattformen" (Default)
  }
  function saveEnabled() {
    merken("enabledPlatforms", JSON.stringify(Array.from(state.enabled)));
  }
  function isEnabled(key) {
    if (state.enabled === null) return true;
    return state.enabled.has(key);
  }

  function loadFavorites() {
    var raw = LS.getItem("favorites");
    if (raw) { try { return new Set(JSON.parse(raw)); } catch (e) {} }
    return new Set();
  }
  function saveFavorites() {
    merken("favorites", JSON.stringify(Array.from(state.favorites)));
  }
  function isFav(key) { return state.favorites.has(key); }

  // Generische URL-Mengen (unterschrieben / archiviert), in localStorage.
  function loadSet(k) {
    var raw = LS.getItem(k);
    if (raw) { try { return new Set(JSON.parse(raw)); } catch (e) {} }
    return new Set();
  }
  function saveSet(k, s) { merken(k, JSON.stringify(Array.from(s))); }

  // Unterschrieben: Map url -> {ts, title, platform, signatures, date}. Der
  // Zeitstempel (ts) hält fest, WANN als "unterschrieben" markiert wurde (für
  // die Liste im Profil). signatures/date sind ein Abzug des Datensatzes aus
  // demselben Moment und seit 3.8.26 dabei: der Profiltab lädt keine
  // Plattformlisten nach, ohne den Abzug stünde die Zeile dort sonst ohne Zahl
  // und ohne Datum da. Ältere Einträge haben beides nicht — dann bleiben die
  // Felder null und die Anzeige lässt sie weg (siehe drawSigned).
  function loadSigned() {
    var raw = LS.getItem("signedPetitions"), m = new Map();
    if (raw) {
      try {
        var arr = JSON.parse(raw);
        if (Array.isArray(arr)) arr.forEach(function (x) {
          if (typeof x === "string") m.set(x, { ts: null });      // altes Format
          else if (x && x.url) m.set(x.url, {
            ts: x.ts || null, title: x.title || null, platform: x.platform || null,
            signatures: (typeof x.signatures === "number") ? x.signatures : null,
            date: x.date || null });
        });
      } catch (e) {}
    }
    return m;
  }
  function saveSigned() {
    var arr = [];
    state.signed.forEach(function (v, k) {
      arr.push({ url: k, ts: v.ts || null, title: v.title || null,
                 platform: v.platform || null,
                 signatures: (typeof v.signatures === "number") ? v.signatures : null,
                 date: v.date || null });
    });
    merken("signedPetitions", JSON.stringify(arr));
  }
  /* foodwatch-Adressen trugen bis 26.12.2026 Werbeparameter (?cHash=…); seither
     führt der Bestand jede Petition nur noch unter der sauberen Adresse. Eine
     Markierung unter der alten soll weiter gelten. Sie wird deshalb beim
     VERGLEICHEN zugeordnet und nie umgeschrieben: gespeicherte Einträge bleiben,
     wie sie sind, und auch ein älterer Datenstand zeigt sie richtig.
     ⚠️ Dieselbe Regel steht in foodwatch_scraper.py (INHALT_PARAM_RE). */
  function seitenUrl(u) {
    u = String(u || "");
    if (!/^https?:\/\/(www\.)?foodwatch\.org\//i.test(u) ||
        !/[?#]/.test(u)) return u;
    var teile = u.split("#")[0].split("?");
    var inhalt = teile.slice(1).join("?").split("&").filter(function (p) {
      var n = p.split("=")[0];
      return !/^[um]tm_/i.test(n) &&
        /(^|_|\[|%5B)(u?id|petition)(\]|%5D)?$/i.test(n);
    }).sort();
    return teile[0] + (inhalt.length ? "?" + inhalt.join("&") : "");
  }
  // Alle gespeicherten Schreibweisen derselben Seite (Map oder Set).
  function markierungen(menge, u) {
    if (!/foodwatch\.org\//i.test(u || "")) return menge.has(u) ? [u] : [];
    var ziel = seitenUrl(u);
    return Array.from(menge.keys()).filter(function (k) {
      return seitenUrl(k) === ziel;
    });
  }
  function isSigned(u) { return markierungen(state.signed, u).length > 0; }
  function isArchived(u) { return markierungen(state.archived, u).length > 0; }
  // Von der Quelle beendet (Frist abgelaufen/archiviert) – nicht mehr
  // unterschreibbar. Das ist etwas anderes als "offline" (Seite weg) und als
  // "archiviert" (das ist das persönliche Archiv des Nutzers).
  function isClosed(r) { return !!(r && r.closed); }
  /* Zahl an den Plattform-Kacheln: nur, was man noch mitzeichnen kann. `online`
     zählt Beendete mit (Bundestag: 8.159 statt 38). Ein älteres Manifest, etwa
     im App-Paket, kennt `signable` nicht; dann bleibt es bei der alten Zahl
     samt alter Beschriftung. */
  function hatOffeneZahl(p) { return typeof p.signable === "number"; }
  function platZahl(p) { return hatOffeneZahl(p) ? p.signable : (p.online || 0); }
  // Dieselbe Zahl nach Abzug der abgewählten Länder: so viele stehen in der Liste.
  function platZahlHier(p) {
    var z = p.signable_counts || {}, fremd = landFilter(p.key);
    return Object.keys(z).reduce(function (n, c) {
      return fremd({ country: c }) ? n - z[c] : n;
    }, platZahl(p));
  }
  function toggleSigned(u, meta) {
    var alte = markierungen(state.signed, u);
    if (alte.length) alte.forEach(function (k) { state.signed.delete(k); });
    else state.signed.set(u, {
      ts: new Date().toISOString(),
      title: (meta && meta.title) || null,
      platform: (meta && meta.platform) || null,
      signatures: (meta && typeof meta.signatures === "number")
        ? meta.signatures : null,
      date: (meta && meta.date) || null
    });
    saveSigned();
    mzMarkierungGeaendert();
  }
  /* Zu einer gespeicherten Unterschrift den AKTUELLEN Datensatz suchen. Der
     Abzug in der Unterschrift ist vom Tag des Markierens; liegt die Liste der
     Plattform schon im Speicher, ist ihre Unterschriftenzahl die frischere.
     state.dataCache füllt sich nur, wenn die Liste in dieser Sitzung geöffnet
     wurde — sonst gibt es hier nichts und der Abzug bleibt stehen. */
  function signedRecord(url, v) {
    var arr = (v && v.platform) ? state.dataCache[v.platform] : null;
    if (!arr) return null;
    // Andere Schreibweisen derselben Seite gibt es nur bei foodwatch; die
    // großen Listen (Change.org: 14.000 Zeilen) vergleichen direkt.
    var fw = /foodwatch\.org\//i.test(url), ziel = fw ? seitenUrl(url) : url;
    for (var i = 0; i < arr.length; i++) {
      if ((fw ? seitenUrl(arr[i].url) : arr[i].url) === ziel) return arr[i];
    }
    return null;
  }
  function setArchived(u, on) {
    if (on) state.archived.add(u);
    else markierungen(state.archived, u).forEach(function (k) {
      state.archived.delete(k);
    });
    saveSet("archivedPetitions", state.archived);
    mzMarkierungGeaendert();
  }
  /* Alle Live-Plattformen, IMMER alphabetisch (Nutzerwunsch 6.8.2026).
     Die Sortierung sitzt hier und nicht bei den Aufrufern: sie stand vorher an
     drei Stellen einzeln (Liste, Einstellungen) und fehlte an mehreren anderen
     — Rechte-Tabelle, Ersteinrichtung und Cross-Suche liefen in der Reihenfolge
     des Manifests, also nach Aufnahmedatum. Eine Kopie mit slice(), damit die
     Reihenfolge im Manifest unangetastet bleibt.
     localeCompare mit „de": sonst stünde „Ekō" hinter „Innn.it" und „Über…"
     hinter „Zeit". Ziffern kommen davor, 350.org steht also zuerst. */
  function livePlatforms() {
    return state.manifest.platforms
      .filter(function (p) { return p.live; })
      .slice()
      .sort(function (a, b) {
        return String(a.name || a.key).localeCompare(
               String(b.name || b.key), "de", { numeric: true });
      });
  }

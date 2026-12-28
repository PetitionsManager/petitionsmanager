"use strict";
/* Petitionen — Mobile-App (entkoppelt vom Server; lädt statische JSON-Daten).
   Datenquelle über localStorage "dataBase": "auto" (Vorgabe), "./data" für die
   mitgelieferten Daten oder eine eigene URL. Was "auto" wählt, entscheidet
   resolveBase() beim Start. */

(function () {
  /* Gesperrter Speicher (strenge Browser-Einstellung) wirft schon beim Zugriff.
     Dann läuft die App mit einem Ersatz, der bis zum Schließen hält. */
  var LS, speicherGesperrt = false;
  try { LS = window.localStorage; LS.getItem("prefs"); }
  catch (e) {
    speicherGesperrt = true;
    LS = (function () {
      var m = {};
      return {
        getItem: function (k) {
          return Object.prototype.hasOwnProperty.call(m, k) ? m[k] : null; },
        setItem: function (k, v) { m[k] = String(v); },
        removeItem: function (k) { delete m[k]; }
      };
    })();
  }
  var BUNDLED_BASE = "./data";        // im App-Paket bzw. neben index.html
  /* Tagesaktueller Stand aus dem GitHub-Actions-Lauf. Muss absolut sein: in
     der APK läuft die Seite unter appassets.androidplatform.net, ein relativer
     Pfad zeigt dort ins App-Paket und käme nie über den Bauzeitpunkt hinaus.
     GitHub Pages schickt "access-control-allow-origin: *", der Abruf von
     fremder Herkunft ist also erlaubt (am 29.7.26 nachgemessen). */
  var LIVE_BASE = "https://petitionsmanager.github.io/petitionsmanager/data";
  var AUTO = "auto";
  var DEFAULT_BASE = AUTO;
  /* Wartezeit für die Erreichbarkeitsprüfung. Bewusst knapp: sie sitzt vor dem
     ersten Bild, und wer im Funkloch startet, soll nicht warten müssen —
     die mitgelieferten Daten liegen ja bereit. Auf der Website übernimmt das
     der Service Worker (sw.js, GEDULD_MS). */
  var LIVE_PROBE_MS = 4000;
  // Wie viele Karten eine Liste höchstens auf einmal rendert. Der Bundestag
  // bringt allein 7.845 beendete Petitionen mit; ungedeckelt wächst die Seite
  // auf über 180.000 DOM-Knoten und braucht schon am PC ~2 s zum Aufbau.
  var LIST_MAX = 300;
  /* Alle Schlüssel weggeklickter Hinweise an EINER Stelle — hier eintragen,
     sobald ein neuer Hinweis dazukommt. Vorher stand "swipeHintDismissed"
     dreimal einzeln im Code (Zurücksetzen, BACKUP_KEYS, wipeEverything). Als
     "favTipDismissed" für den Favoriten-Hinweis dazukam, wurde es an keiner
     dieser Stellen nachgetragen: der Hinweis ließ sich nicht zurückholen,
     fehlte in der Sicherung und überlebte sogar „alles löschen". */
  var HINT_KEYS = ["swipeHintDismissed", "favTipDismissed",
                   "toolNoteDismissed"];
  var nf = new Intl.NumberFormat("de-DE");   // folgt der Sprache, applyLayout()

  /* ---- Vorerst ausgeblendete Teile (Nutzerwunsch 6.8.2026) -----------------
     „Kann erstmal ausgeblendet werden (NICHT gelöscht), brauchen wir aktuell
     nicht." Der Code bleibt deshalb vollständig stehen — nur diese Schalter
     entscheiden, ob er gezeigt wird. Zum Zurückholen genügt ein `true`, es
     muss nichts wiederhergestellt werden.
     An EINER Stelle gesammelt, aus demselben Grund wie HINT_KEYS darüber: ein
     verstreutes `if (false)` findet später niemand wieder. */
  var ZEIGE = {
    // Avatar, Bild-Knopf und Namensfeld auf der Profilseite. Der Name wird
    // weiterhin gespeichert und im Export verwendet, nur die Eingabe ruht.
    profilKopf: false,
    // Umschalter Automatisch/Mitgeliefert/Live samt „Eigene Quelle".
    // Ist er aus, steht die Quelle FEST (siehe QUELLE_FEST unten) — der
    // gespeicherte Wert aus localStorage wird dann bewusst übergangen.
    datenquelle: false
  };
  /* Die feste Quelle, solange der Umschalter ruht: „Automatisch" nimmt die
     tagesaktuellen Daten, wenn sie erreichbar und neuer sind als die
     mitgelieferten — und fällt ohne Verbindung von selbst auf das App-Paket
     zurück. Genau das Verhalten, das der Nutzer beschrieben hat („wenn es kein
     Internet gibt, können halt keine Updates geladen werden"). */
  var QUELLE_FEST = DEFAULT_BASE;

  var state = {
    baseSetting: ZEIGE.datenquelle
      ? (LS.getItem("dataBase") || DEFAULT_BASE)   // "auto" | "./data" | URL
      : QUELLE_FEST,
    base: BUNDLED_BASE,   // tatsächlich benutzte Quelle; resolveBase() setzt sie
    baseAuto: null,       // bei "auto": "live" | "bundled"
    baseWhy: null,        // Kurzbegründung für die Zeile in den Einstellungen
    lastRefresh: null,    // ISO-Zeit des letzten „Daten aktualisieren"
    manifest: null,
    dataCache: {},        // key -> array of petitions
    tab: "liste",
    platform: null,       // aktuell geöffnete Plattform (Detailansicht)
    search: "",
    enabled: null,        // Set der aktivierten Plattform-Keys
    favorites: null,      // Set der favorisierten Plattform-Keys
    signed: null,         // Set unterschriebener Petitionen (per URL)
    archived: null,       // Set archivierter Petitionen (per URL)
    openGroup: null,      // aktuell offene Listen-Gruppe (exklusiv); Key/"__fav"
    catFilter: null,      // aktiver Kategorie-Filter (Plattform-Detail)
    tagFilter: null,      // aktiver Schlagwort-Filter (Plattform-Detail)
    sort: null,           // Sortierung der Liste: null|"neu"|"alt"|"viel"|"wenig"
    /* Zeigt NUR die Petitionen, denen ein Wert fehlt: null|"start_date"|
       "signatures". Erklaerung in buildTools bei der Luecken-Meldung. */
    gapFilter: null,
    mainQuery: "",        // letzte Volltextsuche auf der Hauptseite
    cross: null,          // plattformübergreifende Suche {type,value,fromPlatform}
    openPetitionUrl: null,// nach Navigation diese Petition automatisch aufklappen
    archiveOpen: false,   // Archiv-Akkordion (Plattform-Detail) offen?
    offlineOpen: false,   // Offline-Akkordion offen?
    closedOpen: false,    // Akkordion "Beendet" offen? (Frist abgelaufen)
    // Verbindungszustand. navigator.onLine ist die einzige Angabe, die ohne
    // eigenen Netzabruf zu haben ist; sie ist grob (WLAN ohne Internet gilt
    // als online), aber für „Bilder gar nicht erst anfordern" genau richtig.
    online: (typeof navigator === "undefined" || navigator.onLine !== false),
    prefs: null,          // persönliche Einstellungen (siehe loadPrefs)
    signedQuery: "",      // Suchwort in "Meine unterzeichneten Petitionen"
    aboutPlatform: false, // Info-Panel "Über diese Plattform" offen?
    wizardStep: 0         // aktueller Schritt der Ersteinrichtung
  };

  var content = document.getElementById("content");
  // Seitentitel. Sitzt seit dem Logo-Umbau nicht mehr in der Kopfleiste,
  // sondern als Zeile über dem Inhalt (index.html → .pagekick). NICHT mit der
  // Klasse .page-title verwechseln — das sind die kleinen Etiketten innerhalb
  // einer Seite („DARSTELLUNG"), deshalb heißt das hier bewusst anders.
  var titleEl = document.getElementById("pagekick");

  // Sprache → Anzeigename + Flagge (für Tag & Gruppierung in der Liste).
  var LANG = {
    de: { name: "Deutsch", flag: "🇩🇪" },
    en: { name: "Englisch", flag: "🇬🇧" },
    fr: { name: "Französisch", flag: "🇫🇷" },
    es: { name: "Spanisch", flag: "🇪🇸" },
    it: { name: "Italienisch", flag: "🇮🇹" },
    /* 4.9.2026 dazu: WeMove liefert seine Kampagnen in sieben Sprachen, seither
       hat jede einen eigenen Plattform-Eintrag. Ohne diese beiden Zeilen stünde
       im Sprachschritt „nl" und „pl" statt eines Namens, mit weißer Fahne. */
    nl: { name: "Niederländisch", flag: "🇳🇱" },
    pl: { name: "Polnisch", flag: "🇵🇱" },
    /* Avaaz führt seine Bürgerpetitionen in 21 Sprachen (4.9.2026 aus dem
       Petitionsbereich selbst ausgelesen). Diese zwölf sind dazugekommen.
       ⚠️ Die Flagge ist ein BEHELF: eine Sprache ist kein Land. Wo die
       Zuordnung eindeutig genug ist, steht die übliche Flagge; bei Suaheli,
       das in mehreren Staaten Amtssprache ist, wäre jede Wahl eine Behauptung
       — dort steht die Weltkugel. */
    pt: { name: "Portugiesisch", flag: "🇵🇹" },
    ru: { name: "Russisch", flag: "🇷🇺" },
    uk: { name: "Ukrainisch", flag: "🇺🇦" },
    tr: { name: "Türkisch", flag: "🇹🇷" },
    ro: { name: "Rumänisch", flag: "🇷🇴" },
    el: { name: "Griechisch", flag: "🇬🇷" },
    ja: { name: "Japanisch", flag: "🇯🇵" },
    ko: { name: "Koreanisch", flag: "🇰🇷" },
    zh: { name: "Chinesisch", flag: "🇨🇳" },
    id: { name: "Indonesisch", flag: "🇮🇩" },
    ms: { name: "Malaiisch", flag: "🇲🇾" },
    sw: { name: "Suaheli", flag: "🌍" }
  };
  /* Reihenfolge im Sprachschritt: Deutsch und Englisch zuerst (die Oberfläche
     kennt nur diese beiden), dann die europäischen Nachbarn, dann der Rest. */
  var LANG_ORDER = ["de", "en", "fr", "es", "it", "nl", "pl", "pt", "ro",
                    "el", "uk", "ru", "tr", "id", "ms", "sw", "ja", "ko", "zh"];
  /* ⚠️ Der ANZEIGENAME wird bei jedem Aufruf frisch aus texts.js geholt
     (lang.<code>), nicht aus LANG selbst: LANG ist ein `var` und wird beim
     Laden GENAU EINMAL ausgewertet — ein Sprachwechsel käme dort nie an.
     Die Flagge bleibt in LANG, die ist in jeder Sprache dieselbe. */
  function langInfo(code) {
    var e = LANG[code];
    if (e) return { name: T("lang." + code, e.name), flag: e.flag };
    return { name: (code || T("lang.other", "Andere")), flag: "🏳️" };
  }
  function langRank(code) {
    var i = LANG_ORDER.indexOf(code); return i < 0 ? 99 : i;
  }

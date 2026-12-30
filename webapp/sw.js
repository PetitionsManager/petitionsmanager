/* Service Worker für PetitionsManager (PWA / Offline).
   Strategie: network-first mit Cache-Fallback. Online → immer frische Daten
   und App-Dateien; offline → zuletzt geladene Inhalte aus dem Cache. Beim
   Install wird die App-Hülle vorab gecacht, damit sie auch beim ersten
   Offline-Start funktioniert.

   AUSNAHME Volltext-Pakete (data/<key>.t<N>.json): eine einmal vergebene
   Paketnummer wechselt nie mehr (siehe publish.write_texts). Sie laufen
   deshalb cache-first und liegen in einem EIGENEN Cache, den das Hochzählen
   der Version nicht wegräumt. So wächst auf dem Gerät eine Bibliothek: einmal
   gelesene Petitionstexte bleiben da und werden nie erneut heruntergeladen.

   Die Nummer bleibt, der INHALT kann sich ändern (nachgetragene oder
   reparierte Texte). Damit ein Gerät dann nicht für immer die alte Fassung
   behält, hängt die App an jedes Paket die Inhaltskennung aus dem Manifest an
   ("?v=ab12cd", siehe app.js/loadTextChunk). Der Cache liegt auf der
   VOLLSTÄNDIGEN Adresse einschließlich Suchteil, ein geändertes Paket wird
   also von selbst neu geholt, während alle unveränderten liegen bleiben; das
   Aufräumen der überholten Einträge macht app.js/pruneTextLibrary. TEXT_RE
   prüft nur den Pfad und ist vom Suchteil unberührt. */
/* Version hochzählen, sobald Dateien in SHELL dazukommen oder sich die
   App-Hülle grundlegend ändert – sonst behalten installierte Geräte die
   alte Fassung. */
/* Was sich je Fassung geändert hat, steht in AENDERUNGEN.md. */
var CACHE = "pm-cache-v82";
/* Versionsunabhängig – überlebt das Hochzählen von CACHE. Diese Zahl sollte ab
   jetzt NICHT mehr steigen: seit die Pakete eine Inhaltskennung tragen ("?v=",
   siehe oben) holt sich jedes geänderte Paket von selbst neu. Ein Sprung wäre
   nur noch nötig, wenn die NUMMERIERUNG selbst umgestellt würde – und würde
   dann wie bisher die ganze Bibliothek auf allen Geräten kosten.
   pm-texts-2: die WeAct-Reparatur hat genau diesen Fall ausgelöst – 423 Pakete
   behielten ihre Nummer, bekamen aber vollständige Texte. Ohne den Sprung
   hätten Geräte mit gefüllter Bibliothek die abgeschnittenen Fassungen
   dauerhaft behalten, weil Volltexte cache-first ausgeliefert werden.
   pm-texts-3: 350.org holt seine Texte jetzt von der Aktionsseite statt aus
   dem Anreißer der Discovery-API. Sechs Aktionen bekommen dadurch überhaupt
   erst einen Text und dreizehn einen längeren – alles im bestehenden Paket
   threefifty.t0.json, also wieder gleiche Nummer bei geändertem Inhalt.
   Dass dieser Sprung jedes Mal die GANZE Bibliothek kostet, ist der Preis der
   Nummern-Unveränderlichkeit; eine Kennung je Paket würde das auf das eine
   geänderte Paket begrenzen (siehe Aufgabenliste). */
var TEXTS = "pm-texts-3";
var TEXT_RE = /\.t\d+\.json$/;
/* Listen, Manifest und Verwandtschaft. Auch ohne Versionsnummer: bis v66 lagen
   sie in CACHE, und jedes App-Update löschte den Offline-Vorrat. */
var DATEN = "pm-daten-1";
var DATEN_RE = /\/data\/[^/]+\.json$/;
var SHELL = [
  "./",
  "./index.html",
  "./app.js",
  "./texts.js",
  "./platforms.js",
  "./style.css",
  "./theme.css",
  "./layouts.css",
  "./manifest.webmanifest",
  "./fontawesome/css/all.min.css",
  "./fontawesome/webfonts/fa-solid-900.woff2",
  "./fontawesome/webfonts/fa-regular-400.woff2",
  "./icons/icon-192.png",
  "./icons/icon-512.png",
  "./icons/apple-touch-icon.png",
  /* Echte Plattform-Logos. Gehören zur Hülle, nicht zu den Daten: sie ändern
     sich nur, wenn eine Plattform ihre Marke wechselt. */
  "./logos/avaaz.svg",
  "./logos/bundestag.svg",
  "./logos/changeorg.svg",
  "./logos/eko.svg",
  "./logos/europarl.svg",
  "./logos/foodwatch.svg",
  "./logos/innnit.svg",
  "./logos/openpetition.svg",
  "./logos/threefifty.svg",
  "./logos/weact.svg",
  "./logos/wemove.svg"
];

self.addEventListener("install", function (e) {
  self.skipWaiting();
  e.waitUntil(
    caches.open(CACHE).then(function (c) {
      // cache:"reload" erzwingt echte Netz-Abrufe. Ohne das holt sich der
      // Install die Hülle aus dem HTTP-Cache des Browsers – dann zählt man
      // die Version hoch und bekommt trotzdem die alten Dateien.
      return Promise.all(SHELL.map(function (u) {
        return c.add(new Request(u, { cache: "reload" }))
          .catch(function () { /* einzelne fehlende Datei nicht fatal */ });
      }));
    })
  );
});

self.addEventListener("activate", function (e) {
  e.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(keys.map(function (k) {
        if (k !== CACHE && k !== TEXTS && k !== DATEN && k.indexOf("pm-") === 0)
          return caches.delete(k);
      }));
    }).then(function () { return self.clients.claim(); })
  );
});

function cacheFirst(req) {
  return caches.match(req).then(function (hit) {
    if (hit) return hit;
    return fetch(req).then(function (res) {
      if (res && res.ok) {
        var copy = res.clone();
        caches.open(TEXTS).then(function (c) { c.put(req, copy); });
      }
      return res;
    });
  });
}

/* Netz zuerst, gespeicherter Stand als Ersatz. Kommt binnen GEDULD_MS keine
   Antwort, gilt das Netz für eine halbe Minute als langsam: bis dahin zeigt
   die App sofort, was gespeichert ist, statt bei jeder Datei neu zu warten
   (und mischt nicht Dateien zweier Fassungen). Der Abruf läuft weiter und
   füllt den Speicher für den nächsten Start. */
var GEDULD_MS = 4000;
var LANGSAM_MS = 30000;
var langsamBis = 0;

function netzZuerst(e, req, lager) {
  var fertig = false;
  function gespeichert() {
    return caches.match(req).then(function (hit) {
      return hit || (req.mode === "navigate"
        ? caches.match("./index.html") : undefined);
    });
  }
  var netz = fetch(req).then(function (res) {
    fertig = true;
    if (res && res.ok) {
      var copy = res.clone();
      e.waitUntil(caches.open(lager).then(function (c) {
        return c.put(req, copy);
      }).catch(function () { /* Speicher voll: anzeigen geht trotzdem */ }));
    }
    return res;
  }).catch(function (err) {
    fertig = true;
    return gespeichert().then(function (hit) {
      if (hit) return hit;
      throw err;
    });
  });
  var geduld = new Promise(function (weiter) {
    setTimeout(weiter, Date.now() < langsamBis ? 0 : GEDULD_MS);
  }).then(function () {
    if (fertig) return netz;
    return gespeichert().then(function (hit) {
      if (!hit || fertig) return netz;
      langsamBis = Date.now() + LANGSAM_MS;
      return hit;
    });
  });
  e.waitUntil(netz.catch(function () {}));
  return Promise.race([netz, geduld]);
}

self.addEventListener("fetch", function (e) {
  var req = e.request;
  if (req.method !== "GET") return;
  var url = new URL(req.url);
  if (url.origin !== self.location.origin) return;   // nur eigene Herkunft
  if (TEXT_RE.test(url.pathname)) { e.respondWith(cacheFirst(req)); return; }
  e.respondWith(netzZuerst(e, req,
    DATEN_RE.test(url.pathname) ? DATEN : CACHE));
});

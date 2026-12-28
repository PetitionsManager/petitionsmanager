  // ---- Texte & Plattform-Stammdaten ------------------------------------------
  // Sämtliche Bildschirmtexte stehen in texts.js, die Marken-Daten der
  // Plattformen in platforms.js. Beide werden vor app.js geladen. Fehlt eine
  // der Dateien, läuft die App weiter – dann greifen die Rückfalltexte.
  /* ---- Sprachen (8.8.2026) ------------------------------------------------
     texts.js liefert seit heute nicht mehr EINEN Textbaum, sondern einen je
     Sprache: window.PM_TEXTS = { de: {…}, en: {…} }. Eine weitere Sprache ist
     damit ein weiterer Block dort plus ein Eintrag in SPRACHEN hier — am Code
     muss nichts angefasst werden.

     SPRACHEN ist bewusst die einzige Liste: Auswahl in den Einstellungen,
     Schritt im Einrichtungs-Assistenten und die Erkennung der Systemsprache
     lesen alle daraus. Zwei Listen wären zwei Gelegenheiten, sie
     auseinanderlaufen zu lassen.

     DE bleibt Rückfallebene: fehlt ein Schlüssel in einer Übersetzung,
     erscheint der deutsche Text statt einer leeren Fläche. Das ist beim
     schrittweisen Übersetzen der Normalfall, nicht die Ausnahme — rund 120
     Texte stehen noch hartkodiert im Code und werden erst nach und nach
     hierher gezogen. */
  var SPRACHEN = [
    { code: "de", name: "Deutsch",  flagge: "🇩🇪" },
    { code: "en", name: "English",  flagge: "🇬🇧" }
  ];
  var STANDARDSPRACHE = "de";

  function spracheUnterstuetzt(code) {
    for (var i = 0; i < SPRACHEN.length; i++)
      if (SPRACHEN[i].code === code) return true;
    return false;
  }

  /* Systemsprache ermitteln — Vorgabe beim ersten Start (Nutzerwunsch:
     „Default ist die Systemsprache (wenn auslesbar)").
     navigator.languages steht zuerst, weil es die vollständige Rangfolge des
     Nutzers enthält; navigator.language ist nur der erste Eintrag davon und
     fehlt in alten WebViews gelegentlich ganz. Aus "de-AT" wird "de" — die
     Region interessiert hier nicht, nur die Sprache.
     Nennt das Gerät nur andere Sprachen, startet die App auf Englisch
     (Nutzerentscheidung 28.12.2026, vorher Deutsch). Nennt es gar keine,
     bleibt es bei Deutsch. */
  function geraeteSprachen() {
    var kandidaten = [];
    try {
      if (navigator.languages && navigator.languages.length)
        kandidaten = kandidaten.concat(Array.prototype.slice.call(navigator.languages));
      if (navigator.language) kandidaten.push(navigator.language);
    } catch (e) { /* alte WebViews: dann eben die Standardsprache */ }
    return kandidaten.map(function (k) {
      return String(k || "").toLowerCase().split(/[-_]/)[0];
    }).filter(Boolean);
  }
  function systemSprache() {
    var da = geraeteSprachen();
    return da.filter(spracheUnterstuetzt)[0] || (da.length ? "en" : STANDARDSPRACHE);
  }

  var ALLE_TEXTE = window.PM_TEXTS || {};
  /* Aktueller Textbaum. Wird von setzeSprache() ausgetauscht; alle T()-Aufrufe
     lesen danach automatisch die neue Sprache, ohne dass sie es merken. */
  var TX = ALLE_TEXTE[STANDARDSPRACHE] || ALLE_TEXTE || {};
  var TX_FALLBACK = ALLE_TEXTE[STANDARDSPRACHE] || {};
  /* Die gewählte Sprache als Code. Wird gebraucht, wo nicht T() nachschlägt,
     sondern ein ganzer Datenblock ausgewählt wird — die Stammdaten der
     Plattformen (PLATS_LANG weiter unten). */
  var SPRACHE = STANDARDSPRACHE;

  function setzeSprache(code) {
    if (!spracheUnterstuetzt(code)) code = STANDARDSPRACHE;
    TX = ALLE_TEXTE[code] || TX_FALLBACK;
    SPRACHE = code;
    try { document.documentElement.setAttribute("lang", code); } catch (e) {}
    // Die Plattformnamen stehen im Manifest und nicht in texts.js; sie werden
    // deshalb hier nachgezogen. Beim ersten Aufruf gibt es noch kein Manifest
    // – dann tut die Funktion nichts und der Aufruf nach dem Laden erledigt es.
    manifestNamenSetzen();
    return code;
  }
  var PLATS = window.PM_PLATFORMS || {};
  /* ---- Stammdaten der Plattformen je Sprache (8.8.2026) -------------------
     platforms.js liefert den deutschen Baum (PM_PLATFORMS) und daneben einen
     absichtlich lückenhaften Übersetzungsbaum (PM_PLATFORMS_EN) — dort steht
     nur, was auf Englisch wirklich anders lautet. Begründung für diesen
     Aufbau steht ausführlich im Kopf des Blocks in platforms.js.
     Eine weitere Sprache ist hier EINE Zeile und dort ein Block. */
  var PLATS_LANG = { en: window.PM_PLATFORMS_EN || {} };

  // T("wizard.lang.title", "Rückfalltext") – holt einen Text über seinen Pfad.
  /* Einen Pfad wie "liste.heroTitle" in einem Textbaum nachschlagen. */
  function ausBaum(baum, path) {
    var cur = baum, parts = String(path).split("."), i;
    for (i = 0; i < parts.length; i++) {
      if (cur == null || typeof cur !== "object") return null;
      cur = cur[parts[i]];
    }
    return (cur == null || cur === "") ? null : cur;
  }
  /* ⚠️ DREISTUFIGER RÜCKFALL (8.8.2026, mit den Sprachen dazugekommen):
     gewählte Sprache → Deutsch → der im Aufruf mitgegebene Ersatztext.
     Die mittlere Stufe ist die wichtige: Solange eine Übersetzung
     unvollständig ist, erscheint der deutsche Satz statt einer leeren
     Fläche. Ohne sie hätte jede noch nicht übersetzte Zeile ein Loch in die
     Oberfläche gerissen — und beim schrittweisen Übersetzen ist das der
     Normalfall, nicht der Ausnahmefall. */
  function T(path, fallback) {
    var wert = ausBaum(TX, path);
    if (wert != null) return wert;
    wert = ausBaum(TX_FALLBACK, path);
    if (wert != null) return wert;
    return fallback || "";
  }
  // Platzhalter der Form {n} ersetzen: fill("Schritt {n}", {n: 2}).
  function fill(str, vals) {
    return String(str).replace(/\{(\w+)\}/g, function (m, k) {
      return Object.prototype.hasOwnProperty.call(vals, k) ? vals[k] : m;
    });
  }

  /* ---- Sprachfassung einer PETITION (8.8.2026) ----------------------------
     T() übersetzt die Oberfläche, txt() den Inhalt. Beide fallen gleich
     zurück: gewählte Sprache → Deutsch → nichts. Die flachen Felder eines
     Datensatzes (title, summary, …) sind immer die Hauptsprache; steht daneben
     ein Block r.i18n[code], hat der Vorrang.

     Der Aufbau ist bewusst additiv: älterer Datenbestand hat kein "i18n" und
     verhält sich unverändert, eine dritte Sprache ist ein weiterer Schlüssel.
     Und weil die flachen Felder stehen bleiben, mussten die rund 40 Stellen,
     die .title lesen, NICHT alle angefasst werden — nur die, die wirklich
     etwas anzeigen.

     ⚠️ Nicht alles ist übersetzbar: "category" bleibt einsprachig, weil danach
     per Zeichenkettenvergleich gefiltert wird (state.catFilter) und ein
     übersetzter Wert den Filter ins Leere laufen ließe. */
  function txt(r, feld) {
    if (!r) return "";
    var blk = r.i18n && r.i18n[SPRACHE];
    var wert = blk && blk[feld];
    if (wert != null && wert !== "") return wert;
    return r[feld];
  }
  /* Beschriftung einer Kategorie aus PM_KATEGORIEN (platforms.js). Fehlt ein
     technischer Name von Ekō dort, wird "#Neues_Thema" zu "Neues Thema".
     Nur zum Anzeigen; gefiltert wird weiter über den Rohwert. */
  function katName(kat) {
    var woerter = (window.PM_KATEGORIEN || {})[SPRACHE] || {};
    kat = kat || "";
    return woerter[kat] ||
      (/^[*#@]\w/.test(kat) ? kat.slice(1).replace(/_/g, " ") : kat);
  }
  function katText(r) { return katName(txt(r, "category")); }

  /* Gibt es zu diesem Datensatz eine Fassung in der gewählten Sprache, und
     wenn nein: wissen wir überhaupt, dass es keine gibt?

     ⚠️ Der Unterschied ist der Kern des Abzeichens weiter unten. "fehlt" heißt,
     der Scraper hat die Sprachfassung abgerufen und sie gibt es nachweislich
     nicht. "ungeklärt" heißt, der Abruf ist gescheitert — geblockt, gestört,
     nie versucht. Ein leeres Feld allein beweist GAR NICHTS: bei WeMove
     stammen die leeren Titel nachweislich vom Bot-Checkpoint, während die
     deutsche Seite einen guten Titel trägt. Würde die App daraus "liegt nicht
     vor" machen, behauptete sie etwas Falsches. */
  /* Titel und Kurzbeschreibung in ALLEN vorhandenen Sprachen, für die Suche.
     Gesucht wird bewusst sprachübergreifend: wer die App auf Englisch benutzt,
     kennt eine Petition womöglich unter ihrem deutschen Namen — und umgekehrt.
     Ein Treffer, den man nur in der gerade nicht gewählten Sprache fände, wäre
     für den Suchenden schlicht nicht vorhanden. */
  function sucheText(r) {
    var s = (r.title || "") + " " + (r.summary || "");
    var i18n = r.i18n;
    if (i18n) for (var code in i18n) {
      if (!Object.prototype.hasOwnProperty.call(i18n, code)) continue;
      s += " " + (i18n[code].title || "") + " " + (i18n[code].summary || "");
    }
    return s;
  }

  function sprachStand(r) {
    if (!r || SPRACHE === STANDARDSPRACHE) return "haupt";
    if (r.i18n && r.i18n[SPRACHE]) return "vorhanden";
    var st = r.i18n_state && r.i18n_state[SPRACHE];
    return st === "fehlt" ? "fehlt" : "ungeklärt";
  }
  /* ---- Sprachzwillinge erben die Marke (29.8.2026) ------------------------
     Seit 1b7cf8c liefert der Sammellauf je Quelle einen Eintrag PRO SPRACHE:
     neben "changeorg" auch "changeorg_en". platforms.js führt aber weiterhin
     nur die elf Grundschlüssel — und das soll so bleiben, denn Logo,
     Hausfarben, Gründungsjahr und Wikipedia-Artikel gelten für beide
     Einträge: es ist dieselbe Organisation, nur die Sprachhälfte ihres
     Bestandes. Ohne diese Auflösung lief platInfo() für die sechs
     _en-Einträge ins leere Objekt; sie standen als nackter Anfangsbuchstabe
     ("3", "A", "C", "E", "F", "W") und OHNE Markenfarbe in der Liste. Nur
     "European Parliament" sah richtig aus — das ist ein Grundschlüssel.

     ⚠️ Abgeschnitten wird nur, wenn der Rest WIRKLICH eine bekannte
     Plattform ist. Sonst würde ein künftiger Schlüssel mit Unterstrich still
     auf einen fremden Eintrag zeigen und die falsche Marke tragen — ein
     unbekannter Schlüssel behält lieber seine Initiale. Damit trägt die
     Regel auch für _fr/_es, ohne dass hier etwas nachzupflegen wäre. */
  function basisKey(key) {
    var k = String(key || "");
    if (PLATS[k]) return k;
    var i = k.lastIndexOf("_");
    var basis = i > 0 ? k.slice(0, i) : "";
    return PLATS[basis] ? basis : k;
  }
  function platInfo(key) { return PLATS[basisKey(key)] || {}; }

  /* ---- Plattform-Stammdaten in der gewählten Sprache ----------------------
     platInfo() bleibt die Quelle für alles Sprachlose (Farben, Logodatei,
     Seitenverhältnis, Wikipedia-Adresse). Für die TEXTE gehen alle Aufrufer
     über platAbout()/platTagline() — sie legen die Übersetzung ÜBER die
     deutschen Werte, statt sie zu ersetzen. Deshalb ist der englische Block
     lückenhaft gepflegt: was dort fehlt (Eigennamen, "San Francisco, USA",
     ein nicht vorhandenes financing), bleibt automatisch deutsch stehen,
     und eine fehlende platforms.js-Sprachebene fällt gar nicht auf. */
  function uebersetzung(key) {
    var paket = PLATS_LANG[SPRACHE];
    return paket ? paket[key] : null;
  }
  /* Angaben zur ORGANISATION (tagline, about, wikipedia) gelten für alle ihre
     Spracheinträge: fehlt das Feld bei "avaaz_en", zählt das von "avaaz".
     ⚠️ Nicht für name und opennessNote benutzen: die sind je Eintrag anders. */
  function uebersetzungOrg(key, feld) {
    var ueb = uebersetzung(key), basis = uebersetzung(basisKey(key));
    return (ueb && ueb[feld]) || (basis && basis[feld]) || null;
  }
  /* Wikipedia-Adresse in der gewaehlten Sprache. Eigene Funktion, weil das
     Feld auf der OBERSTEN Ebene der Plattform liegt und nicht in `about` -
     platAbout() ueberlagert nur das about-Unterobjekt und wuerde es nie
     sehen. Fehlt eine englische Fassung (OpenPetition, Bundestag haben
     keinen englischen Artikel), bleibt die deutsche Adresse: ein deutscher
     Artikel ist besser als gar keiner. */
  function platWiki(key) {
    return uebersetzungOrg(key, "wikipedia") || platInfo(key).wikipedia || "";
  }

  function platAbout(key) {
    var basis = platInfo(key).about || {};
    var paket = PLATS_LANG[SPRACHE];
    if (!paket) return basis;                      // Deutsch: nichts zu tun
    var ueb = uebersetzungOrg(key, "about");
    var woerter = paket._linkLabels || null;
    if (!ueb && !woerter) return basis;
    var out = {}, k, hat = Object.prototype.hasOwnProperty;
    for (k in basis) if (hat.call(basis, k)) out[k] = basis[k];
    /* Leere Felder überschreiben nichts: ein "" in der Übersetzung wäre
       sonst schlechter als der deutsche Satz, den es verdrängt. */
    if (ueb) for (k in ueb)
      if (hat.call(ueb, k) && ueb[k] != null && ueb[k] !== "") out[k] = ueb[k];
    /* Linkbeschriftungen kommen aus dem gemeinsamen Wörterbuch, nachgeschlagen
       über die deutsche Beschriftung. Die Adresse bleibt unangetastet — auch
       weil rechtePlattformen() die Datenschutz-Zeile daran erkennt. */
    if (woerter && basis.links) out.links = basis.links.map(function (l) {
      var t = l && woerter[l.label];
      return t ? { label: t, url: l.url } : l;
    });
    return out;
  }
  function platTagline(key) {
    return uebersetzungOrg(key, "tagline") || platInfo(key).tagline;
  }
  // Marken-Monogramm; ohne platforms.js ein schlichtes Buchstaben-Badge.
  /* ---- Logo-Register ------------------------------------------------------
     EINE Stelle, die ein Plattform-Logo ausgibt. Vorher lieferte platLogo ein
     selbstgebautes Monogramm („350", „Av", „BT" …) aus platforms.js; seit alle
     elf Plattformen ihre echte Marke haben, sind die Insignien überflüssig.

     Technik: CSS-Maske vor einer Farbfläche, kein <img>. Dadurch lässt sich
     dieselbe Datei in JEDER Farbe ausgeben — das ist der ganze Trick hinter
     den Varianten:
        "marke"  Markenfarbe (Listen auf hellem/dunklem Grund)
        "weiss"  Weiß        (auf Vollton-Markenflächen, Bento)
        "schwarz" Textton    (Druck/Kontrastfälle)
        "auto"   currentColor – erbt vom Elternteil
     Ein <img> könnte das nicht: es brächte seine eigenen Farben mit und
     verschwände auf gleichfarbigem Grund.

     GRÖSSENNORMIERUNG: Die Marken sind verschieden proportioniert — Bundestag
     6,17:1, foodwatch 5,23:1 gegen WeAct 1,42:1. Bei gleicher HÖHE nimmt die
     breiteste viermal so viel Fläche ein wie die schmalste und erschlägt sie
     optisch. Deshalb skaliert die Höhe mit 1/Wurzel(Seitenverhältnis): dann
     ist die FLÄCHE aller Marken gleich. Die Wurzel kann CSS nicht, der Faktor
     kommt deshalb hier als --logo-k heraus. */
  /* ---- Marken-Bogen -------------------------------------------------------
     Die Maske kann nur EINE Farbe. Sie kennt vom Bild nur „bemalt oder
     nicht" (den Alphakanal) und wirft damit zwei Dinge weg: die echten
     Markenfarben UND jede Aussparung. Bei openPetition war der Vogel
     deshalb eine Silhouette, bei foodwatch fehlte die weiße Apfelscheibe.

     Deshalb liegen die Marken jetzt EINGEBETTET im Dokument. Nicht je
     Fundstelle — das wären bei wemove.svg (80 Formen, 85 kB) in einer Liste
     mit zwanzig Zeilen 1,7 MB —, sondern einmal als <symbol> in einem
     verborgenen Bogen. Jede Fundstelle kostet dann nur noch ein <use>.

     Die Farben kommen als eigene Variablen, nicht über Klassen: ein
     CSS-Selektor erreicht den Schattenbaum eines <use> NICHT, geerbte
     Eigenschaften und eigene Variablen aber schon. In den Dateien steht
     darum style="fill:var(--pl-b1, <hausfarbe>)" statt einer Klassenregel.

     Bis der Bogen geladen ist (und falls er es nie wird) liefert platLogo()
     weiter die Maske. Die App kann daran also nicht scheitern. */
  var LOGO_READY = {};   // key -> true, sobald die Marke im Bogen steht
  var LOGO_AR = {};      // key -> Seitenverhältnis AUS DER DATEI
  /* Über basisKey(): der Bogen wird aus PLATS gebaut, trägt also nur die elf
     Grundschlüssel. "changeorg_en" muss auf dasselbe <symbol> zeigen, sonst
     zeigt <use> ins Leere — sichtbar als leeres Kästchen statt der Marke. */
  function logoSymbolId(key) {
    return "pl-" + basisKey(key).replace(/[^A-Za-z0-9_-]/g, "");
  }
  function loadLogoSprite() {
    var keys = [], k;
    for (k in PLATS) if (PLATS[k] && PLATS[k].logoFile) keys.push(k);
    if (!keys.length || !window.DOMParser) return Promise.resolve();
    var sprite = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    sprite.setAttribute("class", "plogo-sprite");
    sprite.setAttribute("aria-hidden", "true");
    return Promise.all(keys.map(function (key) {
      return fetch(PLATS[key].logoFile, { cache: "no-store" })
        .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status);
                             return r.text(); })
        .then(function (txt) { addLogoSymbol(sprite, key, txt); })
        .catch(function () { /* diese Marke bleibt bei der Maske */ });
    })).then(function () {
      if (sprite.childNodes.length) document.body.appendChild(sprite);
    });
  }
  function addLogoSymbol(sprite, key, txt) {
    var doc = new DOMParser().parseFromString(txt, "image/svg+xml");
    var root = doc.documentElement;
    // Bei einem Parserfehler heißt das Wurzelelement <parsererror>.
    if (!root || root.nodeName.toLowerCase() !== "svg") return;
    var vb = root.getAttribute("viewBox");
    if (!vb) return;
    var sym = document.createElementNS("http://www.w3.org/2000/svg", "symbol");
    sym.setAttribute("id", logoSymbolId(key));
    sym.setAttribute("viewBox", vb);
    /* Wie die Maske vorher: links ausgerichtet, senkrecht mittig. Wichtig
       für die Stellen mit festem quadratischem Kasten (Magazin-Layout). */
    sym.setAttribute("preserveAspectRatio", "xMinYMid meet");
    var kids = root.childNodes, i, n;
    for (i = 0; i < kids.length; i++) {
      n = kids[i];
      /* <style> NICHT übernehmen. Zwei Dateien bringen Kurznamen wie .st0
         mit; elf Dateien in EINEM Dokument würden sich damit gegenseitig
         umfärben. Beide Dateien tragen ihre Füllung deshalb am Element. */
      if (n.nodeType === 1 && n.nodeName.toLowerCase() === "style") continue;
      sym.appendChild(document.importNode(n, true));
    }
    sprite.appendChild(sym);
    LOGO_READY[key] = true;
    var p = String(vb).trim().split(/[\s,]+/);
    var w = parseFloat(p[2]), h = parseFloat(p[3]);
    if (w > 0 && h > 0) LOGO_AR[key] = w / h;
  }
  function logoVars(key) {
    var info = platInfo(key);
    if (!info.logoFile) return null;
    /* Das Seitenverhältnis kommt aus der DATEI, sobald sie geladen ist —
       logoAR in platforms.js ist nur der Rückfall. Genau diese doppelte
       Buchführung war am 29.7.26 die Fehlerquelle: der Wert dort stand für
       innn.it auf 2,64, die Datei zeichnete 3,65. */
    var ar = LOGO_AR[basisKey(key)] || info.logoAR || 4;
    /* Normierung, seit 3.8.26 mit der VIERTEN Wurzel statt der zweiten
       (Nutzerwunsch: „Bundestag-Logo größer, openPetition auch, WeMove auch").
       Die zweite Wurzel macht die FLÄCHE aller Marken gleich — mathematisch
       sauber, in der Zeile aber zu streng: die breiten Schriftzüge wurden so
       flach, dass sie nicht mehr lesbar waren. Der Bundestag (6,17:1) stand
       auf 40 % der Bezugshöhe, WeMove (4,55:1) auf 47 %, openPetition auf 48 %.
       Mit der vierten Wurzel liegt die Höhe zwischen gleicher Fläche und
       gleicher Höhe: Bundestag 63 %, WeMove 68 %, openPetition 69 %, die
       schmale WeAct-Marke (1,42:1) bleibt bei 92 % statt 84 %. Breiter werden
       sie dabei um rund die Hälfte — die Schutzzonen in layouts.css sind
       darauf nachgerechnet. */
    return "--logo:url(" + esc(info.logoFile) +
           ");--logo-ar:" + (Math.round(ar * 1000) / 1000) +
           ";--logo-k:" + Math.pow(ar, -0.25).toFixed(3);
  }
  /* variante: "marke" | "weiss" | "schwarz" | "auto" (Vorgabe "marke") */
  function platLogo(key, name, variante) {
    var vars = logoVars(key);
    if (!vars) {
      // Kein Logo hinterlegt: Anfangsbuchstabe auf der Markenfarbe.
      var initial = String(name || key || "?").trim().charAt(0).toUpperCase();
      return '<span class="plogo plogo--fallback">' + esc(initial) + "</span>";
    }
    /* Beide Markentöne mitgeben: die Variante „marke" nimmt im Dunkel-Design
       den aufgehellten Wert. Ohne das verschwindet Ekōs #6400ff auf dunklem
       Grund (2,5:1). Dazu die zweite Hausfarbe, wo es eine gibt — innn.it
       hat einen violetten Punkt, WeMove ein magentafarbenes Muster. */
    var info = platInfo(key), farbe = platColor(key);
    var toene = (farbe ? ";--brand:" + esc(farbe) : "") +
      (info.colorDark ? ";--brand-dark:" + esc(info.colorDark) : "") +
      (info.color2 ? ";--brand2:" + esc(info.color2) : "") +
      (info.color2Dark ? ";--brand2-dark:" + esc(info.color2Dark) : "");
    /* href UND xlink:href: das kurze href kann erst SVG2 (Chrome 51). Diese
       Datei ist bewusst in altem JavaScript geschrieben — var, keine
       Pfeilfunktionen —, weil die APK auch auf betagte Android-WebViews
       kommt. Dort wäre das Logo sonst lautlos unsichtbar. Der HTML-Parser
       hängt xlink:href von selbst in den richtigen Namensraum, eine eigene
       Namensraum-Angabe braucht es dafür nicht. */
    var ziel = "#" + logoSymbolId(key);
    var marke = LOGO_READY[basisKey(key)]
      ? '<svg class="plogo__i" aria-hidden="true" focusable="false"><use href="' +
        ziel + '" xlink:href="' + ziel + '"/></svg>'
      : "";
    return '<span class="plogo' + (marke ? " plogo--svg" : "") +
      " plogo--v-" + (variante || "marke") +
      '" role="img" aria-label="Logo ' + esc(name || key) + '" style="' +
      vars + toene + '">' + marke + "</span>";
  }
  function platColor(key) { return platInfo(key).color || null; }

  /* Hier stand platInk(): die Schriftfarbe der Bento-Kachel wurde je
     Markenfarbe gerechnet (relative Leuchtdichte nach WCAG 2.1) und auf die
     kontraststärkere Seite gesetzt. Seit der Nutzerentscheidung „alle
     Schriften/Logos weiß" ist die Farbe fest und die Rechnung hinfällig —
     der Wert kommt jetzt aus layouts.css. Zum Zurückholen siehe Commit
     ae4ab06 (samt der Messreihe über alle elf Marken). */

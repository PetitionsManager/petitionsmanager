  function petCard(r, ctx, platKey) {
    var wrap = el('<div class="pet-wrap"></div>');
    var imArchiv = isArchived(r.url);
    var rechtsLabel = isSigned(r.url)
      ? esc(T("petition.swipeUndo", "Zurücksetzen"))
      : esc(T("petition.swipeSign", "Unterschrieben"));
    var linksLabel = imArchiv
      ? esc(T("petition.swipeRestore", "Wiederherstellen"))
      : esc(T("petition.swipeArchive", "Archivieren"));
    var linksIcon = imArchiv ? "fa-rotate-left" : "fa-box-archive";
    var bg = el('<div class="pet-bg">' +
      '<span class="pet-bg__l"><i class="fa-solid fa-circle-check"></i> ' +
        rechtsLabel + "</span>" +
      '<span class="pet-bg__r">' + linksLabel +
        ' <i class="fa-solid ' + linksIcon + '"></i>' +
      "</span></div>");
    var pet = el('<div class="pet"></div>');
    pet.dataset.url = r.url || "";

    var sig = (typeof r.signatures === "number")
      ? '<span class="sig"><b>' + nf.format(r.signatures) + "</b> " +
        '<i class="fa-solid fa-pen"></i></span>' : "";
    /* Datum HINTER der Unterschriftenzahl (Nutzerwunsch 3.8.26). Es ist das
       Startdatum — dasselbe, nach dem die Chips „Datum ↑/↓" sortieren. Der
       title sagt das, weil eine nackte Datumsangabe neben einer
       Unterschriftenzahl sonst auch das Ende meinen könnte; das Ende steht,
       wenn es eins gibt, im Abzeichen „beendet". Nicht jede Plattform liefert
       ein Startdatum (siehe Lückenhinweis in buildTools), deshalb bedingt. */
    var datum = r.start_date
      ? '<span class="sig pet__date" title="' +
        esc(T("petition.startTitle", "Start der Petition")) + '">' +
        esc(fmtDate(r.start_date)) +
        ' <i class="fa-solid fa-calendar-day" aria-hidden="true"></i></span>' : "";
    var signedBadge = isSigned(r.url)
      ? '<span class="pet-signed"><i class="fa-solid fa-circle-check"></i> ' +
        esc(T("petition.signedInline", "unterschrieben")) + "</span>" : "";
    var closedBadge = isClosed(r)
      ? '<span class="pet-closed"><i class="fa-solid fa-flag-checkered"></i> ' +
        esc(r.deadline
              ? fill(T("petition.closedOn", "beendet {datum}"),
                     { datum: fmtDate(r.deadline) })
              : T("petition.closed", "beendet")) + "</span>"
      : "";
    // Laufend mit bekannter Frist: „noch 12 Tage · 08.01.2027".
    var frist = fristInfo(r, heuteInDeutschland());
    var fristBadge = frist
      ? '<span class="' + (frist.vorbei ? "pet-closed" : "pet-frist") +
        '" title="' + esc(T("petition.fristTitle",
          "Ende der Unterschriftensammlung laut Plattform")) + '">' +
        '<i class="fa-solid fa-hourglass-half" aria-hidden="true"></i> ' +
        esc(frist.text) + "</span>" : "";
    // Vorschaubild. Über die Hälfte des Bestands hat gar keins – Bundestag
    // (7.903 Sätze) und Europarl liefern grundsätzlich keine Bilder. Ohne
    // Ersatz stünde dort nichts, der Titel rutschte nach links, und in einer
    // gemischten Liste sähe jede zweite Kachel anders aus. Ersatz ist deshalb
    // das Plattform-Logo auf neutraler Fläche, im exakten Maß des Bildes –
    // die Markenfarbe steckt schon im Logo selbst (siehe style.css). Dasselbe
    // greift, wenn ein Bild nicht kommt: alle Bilder liegen auf fremden
    // Servern, offline oder bei einer Störung lädt keines davon.
    var thumbPh = '<span class="pet__thumb pet__thumb--ph">' +
      platLogo(platKey, platInfo(platKey).name) + "</span>";
    /* draggable="false" ist hier KEIN Beiwerk: auf einem <img> startet der
       Browser sein eigenes Bild-Ziehen, sobald man mit gedrückter Taste zieht,
       und bricht dabei die Zeigerereignisse ab. In „klassisch" fiel das kaum
       auf (54×40 großes Bildchen), im Magazin füllt das Bild die halbe Karte –
       dort ging das Wischen deshalb fast immer ins Leere. */
    /* Ohne Internet direkt den Platzhalter: alle Vorschaubilder liegen auf
       fremden Servern, ein <img> darauf zeigte offline nur ein kaputtes
       Symbol — und der onerror-Ersatz weiter unten greift bei Bildern
       ausserhalb des Sichtfensters gar nicht erst, weil loading="lazy" sie
       nie anfordert und deshalb auch kein error feuert. */
    var thumb = (r.image_url && state.online)
      ? '<img class="pet__thumb" src="' + esc(r.image_url) + '" alt="" ' +
        'loading="lazy" draggable="false">'
      : thumbPh;
    var ext = r.url
      ? '<a class="pet__ext" href="' + esc(sichereUrl(r.url)) + '" target="_blank" ' +
        'rel="noopener" aria-label="' +
        esc(T("petition.openExternAria", "Petition extern öffnen")) + '">' +
        '<i class="fa-solid fa-arrow-up-right-from-square"></i></a>' : "";
    /* Kategorie als Balken oben an der Kachel (klickbar → filtert).
       ⚠️ Angezeigt wird die ÜBERSETZUNG, gefiltert wird über den Rohwert
       r.category (siehe der Klick-Zuhörer weiter unten und state.catFilter).
       Beides auseinanderzuhalten ist der ganze Trick: der Rohwert bleibt die
       Kennung, die Übersetzung ist nur Beschriftung. Wo keine Übersetzung
       vorliegt — und das ist der Regelfall, etwa bei den 859 amtlichen
       Sachgebieten des Bundestags —, fällt txt() auf den deutschen Wert
       zurück. Die sind Eigennamen und sollen auch gar nicht übersetzt werden. */
    var catBar = r.category
      ? '<button class="pet__catbar" type="button">' +
        '<i class="fa-solid fa-tag"></i> ' + esc(txt(r, "category")) +
        "</button>" : "";
    var titel = txt(r, "title") || T("petition.noTitle", "(ohne Titel)");
    var head = el('<div class="pet__head">' + thumb +
      '<div class="pet__main">' +
        '<h3 class="pet__title">' + esc(titel) + "</h3>" +
        '<div class="pet__row">' + signedBadge + closedBadge + fristBadge +
          sig + datum +
        "</div>" +
      "</div>" +
      /* Der Pfeil ist der Knopf für Tastatur und Vorleseprogramm, er trägt den
         Titel als Namen. Getippt werden kann weiter auf die ganze Zeile: der
         Klick steigt zu ihr auf. */
      '<button class="pet__toggle" type="button" aria-expanded="false" ' +
        'aria-label="' + esc(titel) + '">' +
        '<i class="fa-solid fa-chevron-down" aria-hidden="true"></i></button>' +
      ext +
    "</div>");
    // Scheitert das Fremdbild, tritt der Platzhalter an seine Stelle. Vorher
    // wurde es per onerror einfach ausgeblendet – dann fehlte der Kasten und
    // die Kachel sprang um.
    var thumbImg = head.querySelector("img.pet__thumb");
    if (thumbImg) thumbImg.addEventListener("error", function () {
      thumbImg.outerHTML = thumbPh;
    });
    var body = el('<div class="pet__body"></div>');
    if (ctx && ctx.runde) {
      /* Unterschriften-Runde: fest aufgeklappt, der Weg zur Plattform steht
         gleich unter dem Titel statt erst am Ende des Textes. */
      pet.classList.add("open");
      var bild = pet.querySelector("img.pet__thumb");
      if (bild) bild.addEventListener("load", function () { sizeThumb(pet); });
      buildPetBody(body, r, ctx, platKey);
      if (r.url) {
        var unten = body.querySelector(".pet__extlink");
        if (unten) unten.remove();
        body.insertBefore(el('<div class="runde__los"><a class="pet__extlink" ' +
          'href="' + esc(sichereUrl(r.url)) + '" target="_blank" rel="noopener">' +
          '<i class="fa-solid fa-arrow-up-right-from-square" ' +
          'aria-hidden="true"></i> ' + esc(fill(T("runde.openPlatform"),
          { name: platformName(platKey) })) + "</a><p>" +
          esc(T("runde.openHint")) + "</p></div>"), body.firstChild);
      }
      Array.prototype.forEach.call(body.querySelectorAll(".tag"),
        function (t) { t.tabIndex = -1; });
    } else head.addEventListener("click", function (e) {
      if (e.target.closest(".pet__ext")) return;   // Extern-Link klappt nicht
      var open = !pet.classList.contains("open");
      klappen(head.querySelector(".pet__toggle"), pet, open);
      sizeThumb(pet);
      if (open && !body.dataset.built) {
        // platKey mitgeben: daraus wird das Volltext-Paket geladen.
        buildPetBody(body, r, ctx, platKey); body.dataset.built = "1";
      }
    });
    // Kommt das Bild erst nach dem Aufklappen an (loading="lazy"), sind seine
    // Maße beim Klick noch 0 – dann greift die Höhe aus dem CSS und wird hier
    // nachgezogen.
    if (thumbImg) thumbImg.addEventListener("load", function () {
      sizeThumb(pet);
    });
    if (catBar) {
      var catEl = el(catBar);
      if (ctx && ctx.setCat) catEl.addEventListener("click", function (e) {
        e.stopPropagation(); ctx.setCat(r.category);
      });
      pet.appendChild(catEl);
    }
    pet.appendChild(head); pet.appendChild(body);
    wrap.appendChild(bg); wrap.appendChild(pet);
    if (!(ctx && ctx.runde)) attachSwipe(wrap, pet, r, ctx, platKey);
    return wrap;
  }

  // Horizontale Wisch-Gesten (Pointer-Events; vertikales Scrollen bleibt frei
  // über touch-action:pan-y). Schwelle THRESHOLD löst die Aktion aus.
  function markieren(r, platKey) {
    toggleSigned(r.url, { title: r.title, platform: platKey,
                          signatures: r.signatures, date: r.start_date });
  }
  function karteZu(url) {
    return Array.prototype.find.call(content.querySelectorAll(".pet"),
      function (p) { return p.dataset.url === url; });
  }
  /* Dasselbe wie die beiden Wischgesten, als Knöpfe in der offenen Karte: wer
     mit Tastatur, Maus oder Vorleseprogramm arbeitet, kann nicht wischen. Das
     Neuzeichnen klappt die Karte zu, deshalb danach wieder auf und der Fokus
     zurück an seinen Platz. */
  function karteKnoepfe(r, ctx, platKey) {
    var gezeichnet = isSigned(r.url), archiviert = isArchived(r.url);
    var box = el('<div class="pet__acts">' +
      '<button class="pet__act" type="button" data-h="zeichnen">' +
      '<i class="fa-solid ' + (gezeichnet ? "fa-rotate-left" : "fa-circle-check") +
      '" aria-hidden="true"></i> ' + esc(T(gezeichnet ? "petition.markUndo"
        : "petition.markSigned")) + "</button>" +
      '<button class="pet__act" type="button" data-h="archiv">' +
      '<i class="fa-solid ' + (archiviert ? "fa-rotate-left" : "fa-box-archive") +
      '" aria-hidden="true"></i> ' + esc(T(archiviert ? "petition.swipeRestore"
        : "petition.swipeArchive")) + "</button></div>");
    box.querySelector('[data-h="zeichnen"]').addEventListener("click", function () {
      markieren(r, platKey);
      ctx.redraw();
      ansage(T(gezeichnet ? "petition.saidUndo" : "petition.saidSigned"));
      var pet = karteZu(r.url);
      if (!pet) return;
      if (!pet.classList.contains("open")) pet.querySelector(".pet__head").click();
      var k = pet.querySelector('[data-h="zeichnen"]');
      if (k) k.focus({ preventScroll: true });
    });
    box.querySelector('[data-h="archiv"]').addEventListener("click", function () {
      var alle = Array.prototype.slice.call(content.querySelectorAll(".pet"));
      var i = alle.findIndex(function (p) { return p.contains(box); });
      var nachbar = alle[i + 1] || alle[i - 1];
      setArchived(r.url, !archiviert);
      ctx.redraw();
      ansage(T(archiviert ? "petition.saidRestored" : "petition.saidArchived"));
      var pet = nachbar && karteZu(nachbar.dataset.url);
      if (pet) pet.querySelector(".pet__toggle").focus();
    });
    return box;
  }

  function attachSwipe(wrap, pet, r, ctx, platKey) {
    var THRESHOLD = 80, startX = 0, startY = 0, dx = 0,
        dragging = false, decided = false, horiz = false;

    pet.addEventListener("pointerdown", function (e) {
      if (e.pointerType === "mouse" && e.button !== 0) return;
      startX = e.clientX; startY = e.clientY; dx = 0;
      dragging = true; decided = false; horiz = false;
      pet.style.transition = "none";
    });
    pet.addEventListener("pointermove", function (e) {
      if (!dragging) return;
      var mx = e.clientX - startX, my = e.clientY - startY;
      if (!decided) {
        if (Math.abs(mx) < 8 && Math.abs(my) < 8) return;
        decided = true; horiz = Math.abs(mx) > Math.abs(my);
        if (!horiz) { dragging = false; return; }  // vertikal → Scrollen
      }
      e.preventDefault();
      dx = mx;
      pet.style.transform = "translateX(" + dx + "px)";
      wrap.classList.toggle("swipe-right", dx > 0);
      wrap.classList.toggle("swipe-left", dx < 0);
    });
    function reset() {
      pet.style.transition = "transform .2s";
      pet.style.transform = "";
      wrap.classList.remove("swipe-right", "swipe-left");
    }
    function finish(e) {
      if (!dragging) { return; }
      dragging = false;
      if (horiz && Math.abs(dx) >= THRESHOLD) {
        if (dx > 0) {
          // Rechts: unterschreiben – im Archiv genauso wie in der Liste.
          markieren(r, platKey);
          reset(); ctx.redraw();
        } else {
          // Links: archivieren, im Archiv zurückholen. Beide Male verlässt
          // die Karte ihre Liste, also gleitet sie in beiden Fällen hinaus.
          setArchived(r.url, !isArchived(r.url));
          slideAndRedraw(-1);
        }
      } else reset();
    }
    function slideAndRedraw(dir) {
      pet.style.transition = "transform .18s";
      pet.style.transform = "translateX(" + (dir > 0 ? "110%" : "-110%") + ")";
      setTimeout(ctx.redraw, 170);
    }
    pet.addEventListener("pointerup", finish);
    pet.addEventListener("pointercancel", finish);
  }

  // Vorberechnete Verwandtschaft (publish.py) in die Form bringen, die
  // renderSimilar erwartet – ganz ohne Nachladen fremder Plattformdaten.
  function relatedFromData(liste) {
    var out = [];
    (Array.isArray(liste) ? liste : []).forEach(function (rel) {
      if (!rel || !rel.url || isArchived(rel.url)) return;
      var plat = state.manifest.platforms.find(function (x) {
        return x.key === rel.platform; });
      if (!plat || !isEnabled(plat.key)) return;
      var sc = typeof rel.score === "number" ? rel.score : 0;
      out.push({ c: { url: rel.url, title: rel.title }, plat: plat,
                 score: sc, same: sc >= 0.8,
                 uebersetzung: rel.rel === "translation", relLang: rel.lang });
    });
    return out;
  }

  // Volltext-Pakete: <key>.t<N>.json, einmal geladen und dann gemerkt.
  var textChunks = {};        // "key.N" -> Promise auf {url: html}

  /* Inhaltskennung eines Pakets aus dem Manifest ("tv": {"0": "ab12cd"}).
     Eine Paketnummer bleibt für immer, ihr INHALT nicht: wird ein Text
     nachgetragen oder repariert, ändert sich das Paket unter gleicher Nummer.
     Weil der Service Worker Volltexte cache-first ausliefert, behielt ein
     Gerät dann für immer die alte Fassung – bis hierhin blieb nur, die ganze
     Bibliothek zu verwerfen (sw.js, TEXTS hochzählen). Die Kennung wandert
     deshalb als "?v=" in die Adresse: der Cache liegt auf der vollständigen
     Adresse, ein geändertes Paket wird also von selbst neu geholt und alle
     unveränderten bleiben liegen. Fehlt "tv" (älteres Manifest), läuft alles
     wie vorher – ohne Kennung, ohne Fehler. */
  /* `lang` wählt die fremdsprachige Paketreihe <key>.<lang>.t<N>.json, deren
     Kennungen im Manifest unter "tvl" stehen. Ohne `lang` bleibt alles beim
     Alten — die deutschen Pakete behalten Namen UND Nummern, sonst müsste
     jedes Gerät seine ganze Bibliothek neu laden. */
  function chunkRev(key, n, lang) {
    var plats = (state.manifest && state.manifest.platforms) || [];
    var p = plats.find(function (x) { return x.key === key; });
    if (!p) return null;
    if (lang) return (p.tvl && p.tvl[lang] && p.tvl[lang][String(n)]) || null;
    return (p.tv && p.tv[String(n)]) || null;
  }
  function chunkFile(key, n, lang) {
    return key + (lang ? "." + lang : "") + ".t" + n + ".json";
  }
  function loadTextChunk(key, n, lang) {
    var id = key + "." + (lang || "") + "." + n;
    return einmal(textChunks, id, function () {
      var rev = chunkRev(key, n, lang);
      return fetchData(chunkFile(key, n, lang) +
        (rev ? "?v=" + encodeURIComponent(rev) : ""));
    });
  }

  /* Veraltete Fassungen aus der Bibliothek werfen. Ohne das lägen nach einer
     Textänderung zwei Einträge für dasselbe Paket im Cache: der alte (ohne
     oder mit falschem "?v=") würde nie mehr gelesen und belegte dauerhaft
     Platz. Angefasst werden ausschließlich Pakete, die im Manifest stehen –
     unbekannte Einträge bleiben unberührt, damit ein unvollständiges Manifest
     nicht die halbe Bibliothek kostet. */
  function pruneTextLibrary() {
    if (!("caches" in window) || !state.manifest) return;
    var soll = {};      // "threefifty.t0.json" -> "ab12cd"
    (state.manifest.platforms || []).forEach(function (p) {
      var tv = p.tv || {};
      Object.keys(tv).forEach(function (n) {
        soll[p.key + ".t" + n + ".json"] = tv[n];
      });
      // Fremdsprachige Reihen genauso aufräumen. Ohne das läge nach jeder
      // Textänderung eine tote englische Fassung dauerhaft im Cache — der
      // Fehler, den "tv" für die deutschen Pakete längst behebt.
      var tvl = p.tvl || {};
      Object.keys(tvl).forEach(function (lg) {
        Object.keys(tvl[lg] || {}).forEach(function (n) {
          soll[p.key + "." + lg + ".t" + n + ".json"] = tvl[lg][n];
        });
      });
    });
    if (!Object.keys(soll).length) return;
    caches.keys().then(function (namen) {
      namen.filter(function (n) { return n.indexOf("pm-texts-") === 0; })
        .forEach(function (name) {
          caches.open(name).then(function (c) {
            c.keys().then(function (reqs) {
              reqs.forEach(function (req) {
                var u = new URL(req.url);
                var datei = u.pathname.split("/").pop();
                if (!(datei in soll)) return;
                if (u.searchParams.get("v") !== soll[datei]) c.delete(req);
              });
            });
          });
        });
    }).catch(function () { /* Bibliothek aufzuräumen ist nie dringend */ });
  }

  /* „Gleiche / Ähnliche" einer Petition: <key>.s<N>.json, geschrieben von
     publish.write_similar. Die APK bringt diese Pakete nicht mit, deshalb der
     Rückgriff auf die Live-Quelle. */
  var simPakete = {};         // Dateiname -> Promise auf {url: [Verwandte]}
  function loadSimilar(key, n) {
    var datei = key + ".s" + n + ".json";
    return einmal(simPakete, datei, function () {
      return fetchFrom(state.base, datei).catch(function (err) {
        if (state.base === LIVE_BASE) throw err;
        return fetchFrom(LIVE_BASE, datei);
      });
    });
  }
  /* Abruf merken, einen gescheiterten aber wieder vergessen: sonst bliebe die
     Karte bis zum Neustart leer, auch wenn das Netz längst zurück ist. */
  function einmal(speicher, id, holen) {
    if (!speicher[id]) {
      var abruf = speicher[id] = holen();
      abruf["catch"](function () {
        if (speicher[id] === abruf) delete speicher[id];
      });
    }
    return speicher[id];
  }

  function renderSimilar(box, sim, leer) {
    var lbl = '<div class="pet__similar-lbl"><i class="fa-solid fa-link"></i> ' +
      esc(T("petition.similarTitle", "Gleiche / Ähnliche Petitionen")) +
      "</div>";
    if (!sim.length) {
      box.innerHTML = lbl + '<div class="count-note" style="margin:0">' +
        esc(leer ||
            T("petition.similarNone", "Keine ähnlichen Petitionen gefunden.")) +
        "</div>";
      return;
    }
    // Volle Breite (gestapelt); Flagge hinter dem Plattformnamen.
    // Klick öffnet die Petition IN DER APP.
    /* Nur die ersten fünf zeigen, der Rest hinter „Mehr anzeigen"
       (Nutzerwunsch 7.8.26): bis zu acht Zeilen schoben die restliche
       Karte weit nach unten, und die schwächsten Treffer stehen ohnehin
       hinten. Die Zeilen werden alle GEBAUT und nur verborgen — so
       braucht der Knopf keinen zweiten Zeichenweg und die Zuhörer
       hängen schon dran. */
    var SIM_VORAB = 5;

    /* Gleiche Petitionen bündeln (Nutzerwunsch 24.8.2026: „gleiche
       petitionen müssen gebündelt werden, ggf in einem weiteren ausklapper
       und mit anzahl badge rechts").

       Anlass: Avaaz führt dieselbe Kampagne unter mehreren Slugs. Am
       ausgelieferten Bestand gezählt: „Geheimes Abkommen TISA stoppen!"
       10×, „EU-Verbot für Privatjets" 9×, „EU: Durchgreifen für die
       Natur!" 6×. Untereinander gelistet füllten sie das sichtbare
       Kontingent von fünf Zeilen und verdrängten die echten Treffer.

       ⚠️ Gebündelt wird NUR innerhalb DERSELBEN Plattform. Dieselbe
       Petition auf einer anderen Plattform zu zeigen ist der Kernzweck
       dieser App — fielen die zusammen, verschwände genau die Auskunft,
       für die es den Abschnitt gibt.

       ⚠️ Ohne Titel wird NICHT gebündelt (Schlüssel fällt auf die Adresse
       zurück): sonst landeten alle titellosen Sätze einer Plattform in
       einem Bündel, das nichts gemeinsam hat. Der Plattformschlüssel steht
       dabei VOR der Fallunterscheidung, gilt also für beide Zweige — bis
       29.8.2026 fehlte er im Adress-Rückfall, womit zwei titellose Sätze
       verschiedener Plattformen mit gleicher Adresse entgegen der Regel oben
       zusammengefallen wären. Am echten Bestand folgenlos (78.763 Sätze
       geprüft: 0 ohne Titel, 0 Adresse unter mehreren Plattformen), weil
       relatedFromData leere Adressen schon vorher aussortiert — aber die
       Regel darf nicht davon abhängen, dass die Daten sie nicht verletzen.

       ⚠️ Die drei anderen großen Plattformen haben keinen einzigen Titel,
       der viermal oder öfter vorkommt (24.8. gemessen) — die Bündelung
       greift dort also praktisch nie und kostet dort nichts.

       ⚠️ Das Trennzeichen steht als ESCAPE-SEQUENZ im Quelltext, nie als
       echtes Byte. Bis 29.8.2026 lagen hier drei literale 0x00 in der Datei;
       app.js galt Werkzeugen damit als BINÄR, und der grep-Wrapper (ugrep -I)
       lieferte für die größte Datei des Projekts stumm null Treffer statt
       einer Fehlermeldung. 0x1F kann in keinem Plattformschlüssel vorkommen
       (alles Kleinbuchstaben-Bezeichner) — und trennzeichenfrei muss nur der
       LINKE Teil sein, damit die Zerlegung eindeutig bleibt. */
    var gruppen = [], gIndex = {};
    sim.forEach(function (s) {
      var t = (txt(s.c, "title") || "").toLowerCase().replace(/\s+/g, " ").trim();
      var key = s.plat.key + "\x1f" + (t || "url\x1f" + s.c.url);
      if (gIndex[key]) { gIndex[key].alle.push(s); return; }
      gIndex[key] = { kopf: s, alle: [s] };
      gruppen.push(gIndex[key]);
    });

    /* Eine einzelne Zeile. `kind` = steckt in einem Bündel: dort ist der
       Plattformname überflüssig (alle gleich) und die Unterschriftenzahl
       das Einzige, was die Sätze unterscheidet. */
    function simZeile(s, extra, kind) {
      var info = langInfo(s.relLang || s.plat.language || "de");
      var same = s.uebersetzung
        ? '<span class="sim-trans">' +
          esc(fill(T("petition.similarTranslation",
                     "Dieselbe Petition auf {sprache}"),
            { sprache: langInfo(s.relLang || "de").name || "" })) + "</span>"
        : (s.same && !kind ? '<span class="sim-same">' +
           esc(T("petition.similarSame", "gleich")) + "</span>" : "");
      /* In einem Bündel sind Titel UND Plattform bei allen gleich — beides
         noch einmal zu zeigen hätte das Problem nur eine Ebene tiefer
         wiederholt. Unterscheidbar sind die Sätze über die
         Unterschriftenzahl und, wenn die fehlt oder gleich ist, über den
         Slug: „offener_brief_an_merz_1_0" gegen „…_excl_germany" (am
         24.8.2026 an einem echten Bündel abgelesen). Deshalb beides. */
      var unten;
      if (kind) {
        var slug = decodeURIComponent(
          String(s.c.url || "").replace(/\/+$/, "").split("/").pop() || "");
        unten = '<span class="simrow__p">' +
          (s.c.signatures != null
            ? '<span class="sig"><b>' + nf.format(s.c.signatures) + "</b> " +
              '<i class="fa-solid fa-pen" aria-hidden="true"></i></span>' : "") +
          (slug ? '<span class="simrow__slug">' + esc(slug) + "</span>" : "") +
          "</span>";
      } else {
        unten = '<span class="simrow__p">' + esc(s.plat.name) +
          '<span class="flag">' + info.flag + "</span></span>";
      }
      return '<button class="simrow' + (extra || "") +
        '" type="button" data-key="' + esc(s.plat.key) +
        '" data-url="' + esc(s.c.url) + '"><span class="simrow__t">' +
        esc(txt(s.c, "title") || T("petition.noTitle", "(ohne Titel)")) + same +
        "</span>" + unten + "</button>";
    }

    box.innerHTML = lbl + gruppen.map(function (g, i) {
      var versteckt = i >= SIM_VORAB ? " simrow--rest" : "";
      if (g.alle.length < 2) return simZeile(g.kopf, versteckt, false);
      var s = g.kopf;
      var info = langInfo(s.relLang || s.plat.language || "de");
      /* Kopfzeile des Bündels: KEIN data-url — sie öffnet keine Petition,
         sondern klappt auf. Ein echter <button> mit aria-expanded, damit
         Tastatur und Sprachausgabe mitkommen. */
      return '<div class="simgrp' + versteckt + '">' +
        '<button class="simrow simrow--grp" type="button" aria-expanded="false">' +
          '<span class="simrow__t">' +
            esc(txt(s.c, "title") || T("petition.noTitle", "(ohne Titel)")) +
            (s.same ? '<span class="sim-same">' +
              esc(T("petition.similarSame", "gleich")) + "</span>" : "") +
          "</span>" +
          '<span class="simrow__p">' + esc(s.plat.name) +
            '<span class="flag">' + info.flag + "</span>" +
            '<span class="simcount">' + g.alle.length + "</span>" +
          "</span>" +
        "</button>" +
        '<div class="simgrp__kinder" hidden>' +
          g.alle.map(function (k) { return simZeile(k, " simrow--kind", true); }).join("") +
        "</div>" +
      "</div>";
    }).join("");

    box.querySelectorAll(".simrow--grp").forEach(function (btn) {
      btn.addEventListener("click", function (e) {
        e.stopPropagation();
        var kinder = btn.nextElementSibling;
        var auf = kinder.hasAttribute("hidden");
        /* hidden statt nur optisch verbergen: sonst blieben die Zeilen per
           Tabulator erreichbar, obwohl sie niemand sieht. */
        if (auf) { kinder.removeAttribute("hidden"); }
        else { kinder.setAttribute("hidden", ""); }
        btn.setAttribute("aria-expanded", auf ? "true" : "false");
        btn.classList.toggle("simrow--grp-auf", auf);
      });
    });

    /* ⚠️ Gezählt werden seit der Bündelung GRUPPEN, nicht Einzelsätze.
       Mit sim.length stünde hier „Mehr anzeigen (12)", während nur drei
       weitere Zeilen erscheinen — die restlichen neun stecken in Bündeln,
       die schon sichtbar sind. */
    if (gruppen.length > SIM_VORAB) {
      var mehr = el('<button class="simmore" type="button">' +
        esc(fill(T("petition.similarMore", "Mehr anzeigen ({n})"),
                 { n: gruppen.length - SIM_VORAB })) + "</button>");
      mehr.addEventListener("click", function (e) {
        e.stopPropagation();
        box.querySelectorAll(".simrow--rest").forEach(function (r) {
          r.classList.remove("simrow--rest");
        });
        mehr.remove();
      });
      box.appendChild(mehr);
    }
    /* ⚠️ Die Kopfzeile eines Bündels ausdrücklich AUSNEHMEN: sie trägt kein
       data-url und würde openPetitionInApp(undefined, undefined) aufrufen.
       Ihren eigenen Zuhörer hat sie oben schon. */
    box.querySelectorAll(".simrow:not(.simrow--grp)").forEach(function (btn) {
      btn.addEventListener("click", function (e) {
        e.stopPropagation();
        openPetitionInApp(btn.dataset.key, btn.dataset.url);
      });
    });
  }

  /* Zweites Netz für die Volltexte, das einzige fremde HTML der App (alles
     andere geht durch esc). Das erste ist sanitize_fragment beim Abruf.
     Durch kommt nur, was hier steht; unbekannte Elemente geben ihren Text frei,
     TEXT_WEG verschwindet samt Inhalt. Das Dokument aus DOMParser ist „inert":
     es lädt nichts und führt nichts aus. */
  var TEXT_TAGS = /^(p|br|strong|b|em|i|u|ul|ol|li|h[1-6]|blockquote|figure|figcaption|a|img)$/;
  var TEXT_WEG = /^(script|style|template|noscript|iframe|object|embed|svg|math)$/;
  var TEXT_ATTR = { a: /^(href|target|rel)$/, img: /^(src|alt|loading)$/ };
  function sauberHtml(html) {
    if (!window.DOMParser) return esc(html.replace(/<[^>]*>/g, " "));
    var body = new DOMParser().parseFromString(
      "<!DOCTYPE html><body>" + html, "text/html").body;
    Array.prototype.forEach.call(body.querySelectorAll("*"), function (n) {
      var tag = n.localName, p = n.parentNode, ziel;
      if (TEXT_WEG.test(tag)) { p.removeChild(n); return; }
      if (!TEXT_TAGS.test(tag)) {
        while (n.firstChild) p.insertBefore(n.firstChild, n);
        p.removeChild(n);
        return;
      }
      Array.prototype.slice.call(n.attributes).forEach(function (at) {
        if (!TEXT_ATTR[tag] || !TEXT_ATTR[tag].test(at.name))
          n.removeAttribute(at.name);
      });
      ziel = (n.getAttribute(tag === "img" ? "src" : "href") || "")
        .replace(/[\t\n\r]/g, "").trim();
      if (tag === "img" && !/^https?:/i.test(ziel)) p.removeChild(n);
      if (tag === "a" && !/^(https?:|mailto:|tel:)/i.test(ziel))
        n.removeAttribute("href");
    });
    return body.innerHTML;
  }

  /* Beschreibung fürs Einsetzen vorbereiten: bei ausgeschalteter Option ohne
     Bilder. Eine einzige Stelle, durch die JEDER Beschreibungstext läuft —
     sowohl der schon im Datensatz stehende als auch der nachgeladene. */
  function descHtml(html) {
    if (!html) return html;
    html = sauberHtml(html);
    if (state.prefs && state.prefs.descImages === false)
      return stripImages(html);
    // Ohne Internet gar nicht erst versuchen: die Bilder liegen ausnahmslos
    // auf fremden Servern. Statt kaputter Symbole ein beschrifteter Kasten.
    if (!state.online) return bilderAlsPlatzhalter(html);
    return html;
  }

  /* Reserviert Platz für Bilder im Aufruftext, bis sie da sind, und räumt den
     Platzhalter wieder weg. Grund ist der SPRUNG, nicht das Laden:

     Ein Bild aus dem Aufruf-Text hat vor dem Laden keine Maße — die Scraper
     schreiben nur loading="lazy" ins <img>, Breite und Höhe kennt niemand.
     Mit width:auto ist so ein Element 0×0; kommt das Bild an, wächst es auf
     317×178, und der ganze Text darunter rutscht um diesen Betrag nach unten.

     ⚠️ NICHT verwechseln mit dem Befund „Bilder erscheinen nie" vom Vormittag
     des 3.8.2026. Der ist ZWEIMAL widerlegt — am Abend desselben Tages und
     erneut am 6.8.2026 an einer Petition, deren Bilder in der Sitzung noch nie
     geholt worden waren: ein 0×0-Bild im Sichtfeld lädt (y=711 bei 948 px
     Fensterhöhe), eines weit darunter lädt beim Hinscrollen. Wer hier etwas
     ändert, misst vorher selbst — und prüft dabei zwei Fallen, die beide schon
     zugeschlagen haben: Bilder aus dem HTTP-Cache melden „geladen", bevor
     irgendetwas geprüft wurde, und auf einer Seite mit visibilityState
     "hidden" feuert loading="lazy" ÜBERHAUPT nicht, auch nicht mit Maßen.

     ⚠️ loading="lazy" bleibt: foodwatch liefert ein einzelnes PNG mit
     17,25 MB, das darf nicht ungefragt über die Mobilverbindung gehen.
     Der Platzhalter verschwindet mit .img-da wieder — bliebe die Mindesthöhe
     stehen, bekämen kleine Partnerlogos (gemessen 105×59 und 105×51) einen zu
     hohen Kasten oder würden verzerrt. */
  function bilderBeobachten(box) {
    if (!box) return;
    var bilder = box.querySelectorAll("img");
    for (var i = 0; i < bilder.length; i++) {
      (function (img) {
        if (img.complete && img.naturalWidth > 0) {
          img.classList.add("img-da");
          return;
        }
        img.addEventListener("load", function () { img.classList.add("img-da"); });
        /* Auch der Fehlerfall muss den Platzhalter räumen: ein Bild von einem
           fremden Server, das nicht kommt, hinterließe sonst dauerhaft einen
           leeren Kasten mitten im Text. */
        img.addEventListener("error", function () { img.classList.add("img-da"); });
      })(bilder[i]);
    }
  }

  /* Bilder herausnehmen, OHNE sie zu laden.
     Der Umweg über DOMParser ist der Kern der Sache: das entstehende Dokument
     ist „inert", es holt keine Dateien. Schreibt man den Text stattdessen per
     innerHTML in ein losgelöstes <div>, beginnt der Browser den Abruf
     trotzdem — ein gesetztes img.src genügt, das Element muss nicht im
     Dokument hängen (genau darauf beruht das übliche Bild-Vorladen). Und
     display:none hilft erst recht nicht. */
  function stripImages(html) {
    if (html.indexOf("<img") < 0) return html;
    if (window.DOMParser) {
      try {
        var doc = new DOMParser().parseFromString(
          "<!DOCTYPE html><body>" + html, "text/html");
        var weg = doc.body.querySelectorAll("img");
        for (var i = 0; i < weg.length; i++)
          weg[i].parentNode.removeChild(weg[i]);
        // Bildunterschrift ohne Bild erklärt nichts mehr; ein Link, der nur
        // das Bild umschloss, wäre unsichtbar und unklickbar.
        var figs = doc.body.querySelectorAll("figure");
        for (var j = 0; j < figs.length; j++)
          if (!figs[j].querySelector("img"))
            figs[j].parentNode.removeChild(figs[j]);
        var links = doc.body.querySelectorAll("a");
        for (var k = 0; k < links.length; k++)
          if (!links[k].textContent.replace(/\s+/g, ""))
            links[k].parentNode.removeChild(links[k]);
        return doc.body.innerHTML;
      } catch (e) { /* unten weiter mit dem einfachen Weg */ }
    }
    return html.replace(/<img\b[^>]*>/gi, "");
  }

  /* Aus welcher Sprachreihe kommt der Volltext? Gibt den Sprachcode zurück,
     oder null für die deutsche Reihe. Es reicht nicht, auf SPRACHE zu sehen:
     eine Petition kann in der gewählten Sprache einen Titel haben, aber keinen
     Volltext — dann bleibt es beim deutschen Text. */
  function descSprache(r) {
    if (!r || SPRACHE === STANDARDSPRACHE) return null;
    var blk = r.i18n && r.i18n[SPRACHE];
    return blk && typeof blk.tc === "number" ? SPRACHE : null;
  }
  function descChunk(r, lang) {
    if (!r) return null;
    if (lang) return (r.i18n[lang] || {}).tc;
    return r.tc;
  }

  /* Das Abzeichen über dem aufgeklappten Text.

     📌 Wortlaut vom Nutzer entschieden (8.8.2026): "Englische Fassung", NICHT
     "Übersetzt aus dem Englischen". Wir übersetzen nichts — WeMove, Avaaz und
     das EU-Parlament veröffentlichen beide Fassungen selbst. Der Tooltip nennt
     deshalb die Plattform als Urheberin.

     ⚠️ Gezeigt wird es NUR bei sprachStand() === "fehlt", also wenn der
     Scraper nachgesehen hat und die Fassung nachweislich nicht existiert.
     Bei "ungeklärt" schweigt die App: dort wäre jeder Satz über das Fehlen
     eine Behauptung über etwas, das wir nicht gemessen haben. */
  function sprachHinweis(r, platKey) {
    if (sprachStand(r) !== "fehlt") return "";
    // Welche Sprache steht hier tatsächlich? Die des Datensatzes, nicht die
    // gewählte — und "lang" fehlt bei älteren Beständen, dann ist es Deutsch.
    var gezeigt = langInfo((r && r.lang) || STANDARDSPRACHE);
    var name = gezeigt.name || (r && r.lang) || STANDARDSPRACHE;
    var pname = platformName(platKey) || platKey;
    var hinweis = fill(T("petition.langFallbackHint",
      "In der gewählten Sprache liegt diese Petition bei {plattform} nicht " +
      "vor. Angezeigt wird der Text der Plattform auf {sprache}."),
      { plattform: pname, sprache: name });
    var label = fill(T("petition.langFallback", "Fassung auf {sprache}"),
      { sprache: name });
    return '<div class="pet__langbadge" title="' + esc(hinweis) +
      '" aria-label="' + esc(label + " – " + hinweis) + '">' +
      '<span class="flag" aria-hidden="true">' + (gezeigt.flag || "") +
      "</span> " + esc(label) +
      ' <i class="fa-solid fa-circle-info" aria-hidden="true"></i></div>';
  }

  function buildPetBody(body, r, ctx, platKey) {
    // Kein Bild mehr an dieser Stelle: hier stand früher ein ZWEITES <img> mit
    // derselben Adresse wie das Vorschaubild der Kachel – dasselbe Motiv zweimal
    // untereinander, und zweimal über das Netz geholt. Stattdessen wächst beim
    // Aufklappen das vorhandene Vorschaubild zum Aufmacher (style.css, .pet.open).
    var h = sprachHinweis(r, platKey);
    var kurz = txt(r, "summary");
    if (kurz) h += "<h4>" + esc(T("petition.summary", "Kurzbeschreibung")) +
      "</h4><p>" + esc(kurz) + "</p>";
    if (r.recipient) h += "<h4>" + esc(T("petition.recipient", "Adressat")) +
      "</h4><p>" + esc(r.recipient) + "</p>";
    if (r.started_by) h += "<h4>" +
      esc(T("petition.startedBy", "Gestartet von")) +
      "</h4><p>" + esc(r.started_by) + "</p>";
    // Beschreibung: entweder schon im Datensatz (alte Datenstände) oder als
    // Paketnummer "tc" hinterlegt – dann wird sie unten nachgeladen.
    // In einer Fremdsprache steht die Nummer im Sprachblock (i18n[…].tc);
    // fehlt dort eine, greift die deutsche Fassung.
    var descLang = descSprache(r);
    var descText = descLang ? (r.i18n[descLang] || {}).description_full
                            : r.description_full;
    var textPending = !descText && typeof descChunk(r, descLang) === "number";
    if (descText || textPending)
      h += '<details class="descacc"><summary>' +
        '<span class="descacc__lbl"><i class="fa-solid fa-align-left"></i> ' +
        esc(T("petition.description", "Beschreibung")) + "</span>" +
        '<i class="fa-solid fa-chevron-down descacc__chev"></i></summary>' +
        '<div class="pet__desc">' + (descHtml(descText) ||
          '<div class="count-note">' +
          esc(T("petition.textLoading", "Text wird geladen …")) + "</div>") +
        "</div></details>";
    // Schlagwörter (Tags) – aus dem Text abgeleitet; Klick verlinkt/filtert.
    if (Array.isArray(r.tags) && r.tags.length) {
      h += '<div class="pet__tags"><span class="pet__tags-lbl">' +
        '<i class="fa-solid fa-hashtag"></i> ' +
        esc(T("petition.tags", "Schlagwörter")) + "</span>" +
        '<div class="taglist">' +
        r.tags.slice(0, 10).map(function (t) {
          return '<button class="tag" type="button" data-tag="' + esc(t) +
            '">' + esc(t) + "</button>";
        }).join("") + "</div></div>";
    }
    var meta = [];
    if (r.start_date) meta.push(esc(fill(T("petition.metaStart", "Start: {datum}"),
      { datum: String(r.start_date).slice(0, 10) })));
    if (fristInfo(r, heuteInDeutschland()))
      meta.push(esc(fill(T("petition.metaFrist", "Frist: {datum}"),
        { datum: r.deadline })));
    if (typeof r.signatures === "number")
      meta.push(nf.format(r.signatures) +
        ' <i class="fa-solid fa-pen"></i>');
    if (meta.length) h += '<div class="pet__meta">' + meta.join(" · ") + "</div>";
    if (r.url)
      h += '<a class="pet__extlink" href="' + esc(sichereUrl(r.url)) + '" target="_blank" ' +
        'rel="noopener"><i class="fa-solid fa-arrow-up-right-from-square"></i> ' +
        esc(T("petition.openExtern", "Petition öffnen")) + "</a>";
    // Footer: gleiche/ähnliche Petitionen (nur wenn Tags vorhanden sind).
    var hasTags = Array.isArray(r.tags) && r.tags.length;
    if (hasTags) h += '<div class="pet__similar"></div>';
    body.innerHTML = h;
    if (r.url && ctx && ctx.redraw && !ctx.runde) {
      var nach = body.querySelector(".pet__extlink");
      nach.parentNode.insertBefore(karteKnoepfe(r, ctx, platKey), nach.nextSibling);
    }
    bilderBeobachten(body.querySelector(".pet__desc"));

    if (ctx && ctx.setTag)
      body.querySelectorAll(".tag").forEach(function (tEl) {
        tEl.addEventListener("click", function (e) {
          e.stopPropagation(); ctx.setTag(tEl.dataset.tag);
        });
      });

    // Beschreibung nachladen, sobald sie gebraucht wird.
    if (textPending && platKey) {
      var descBox = body.querySelector(".pet__desc");
      loadTextChunk(platKey, descChunk(r, descLang), descLang)
        .then(function (map) {
        // Auch das fremdsprachige Paket ist über die Adresse des Datensatzes
        // geschlüsselt (die deutsche) – siehe write_texts in publish.py.
        var html = map[r.url];
        if (html) {
          // Gemerkt wird je Sprache getrennt, sonst zeigte ein Sprachwechsel
          // den zuerst geladenen Text weiter an.
          if (descLang) r.i18n[descLang].description_full = html;
          else r.description_full = html;
          descBox.innerHTML = descHtml(html);   // gefiltert wird erst beim Anzeigen
          bilderBeobachten(descBox);            // Platzhalter räumen, sobald da
        } else {
          // Eigene Klasse: .count-note ist im Petitionstext der pulsierende
          // Ladehinweis – eine Meldung darf nicht blinken.
          descBox.innerHTML = '<div class="pet__desc-note">' +
            esc(T("petition.noText",
                  "Für diese Petition liegt kein ausführlicher Text vor.")) +
            "</div>";
        }
      }).catch(function () {
        descBox.innerHTML = '<div class="pet__desc-note">' +
          esc(T("petition.textError", "Der Text konnte nicht geladen werden. " +
                "Prüfe deine Verbindung.")) + "</div>";
      });
    }

    // Gleiche/ähnliche Petitionen. "sc" nennt das Paket; ohne steht alles, was
    // es gibt, schon im Satz (Datenstände vor dem 28.12.2026).
    var simBox = hasTags ? body.querySelector(".pet__similar") : null;
    if (simBox && platKey && typeof r.sc === "number") {
      renderSimilar(simBox, [], T("petition.similarSearching", "Wird geladen …"));
      loadSimilar(platKey, r.sc).then(function (map) {
        renderSimilar(simBox, relatedFromData(map[r.url] || r.related));
      }).catch(function () {
        renderSimilar(simBox, relatedFromData(r.related),
          T("petition.similarError", "Nicht geladen, keine Verbindung."));
      });
    } else if (simBox) renderSimilar(simBox, relatedFromData(r.related));
  }

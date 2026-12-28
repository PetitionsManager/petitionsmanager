  // ---- Rendering: Profil (Platzhalter) --------------------------------------
  // ---- Import / Export der persönlichen Daten -------------------------------
  // Alle vom Nutzer angepassten Einstellungen liegen im localStorage. Diese
  // Schlüssel werden gesichert/wiederhergestellt.
  var BACKUP_KEYS = ["enabledPlatforms", "favorites", "signedPetitions",
                     "archivedPetitions", "dataBase",
                     "bekanntePlattformen",
                     "rundeLaufend", "rundenHistorie",
                     "prefs"].concat(HINT_KEYS);

  // Profilbild verkleinern, bevor es im localStorage landet (dort ist bei
  // ~5 MB Schluss – ein Kamerafoto würde den Speicher allein sprengen).
  function readImageScaled(file, maxSide, done) {
    var reader = new FileReader();
    reader.onload = function () {
      var img = new Image();
      img.onload = function () {
        var w = img.width, h = img.height;
        var scale = Math.min(1, maxSide / Math.max(w, h));
        var c = document.createElement("canvas");
        c.width = Math.round(w * scale); c.height = Math.round(h * scale);
        c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
        try { done(c.toDataURL("image/jpeg", 0.82)); }
        catch (e) { done(reader.result); }
      };
      img.onerror = function () { done(reader.result); };
      img.src = reader.result;
    };
    reader.readAsDataURL(file);
  }

  function tsStamp() {
    var d = new Date(), p = function (n) { return (n < 10 ? "0" : "") + n; };
    return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate()) +
      "-" + p(d.getHours()) + "-" + p(d.getMinutes());
  }

  // "2026-07-20" → "20.07.2026", "2026" → "2026" (leer, wenn unbrauchbar)
  //
  // ⚠️ Der Jahres-Zweig ist kein Schönheitswunsch: seit dem 30.8.2026 liefert
  // europarl ein REINES Jahr, weil die Quelle nicht mehr hergibt (vorher stand
  // dort ein erfundener 1. Januar). Ohne diesen Zweig griffe der Regex nicht
  // und die Funktion gäbe "" zurück — die Petition zeigte dann GAR KEIN Datum
  // an, was wie ein fehlender Wert aussieht statt wie ein ungenauer.
  // Geprüft werden muss die Länge mit: /^\d{4}/ allein träfe auch "20260720".
  var MONATE_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep",
                   "Oct", "Nov", "Dec"];
  function fmtDate(iso) {
    var s = String(iso || "");
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s);
    if (m && englisch()) return Number(m[3]) + " " + MONATE_EN[m[2] - 1] + " " + m[1];
    if (m) return m[3] + "." + m[2] + "." + m[1];
    return /^\d{4}$/.test(s) ? s : "";
  }

  /* Frist laufender Petitionen (27.12.2026). `deadline` ist bei Bundestag und
     openPetition der letzte Tag der Unterschriftensammlung, nach deutschem
     Kalender. Gerechnet wird deshalb in ganzen Kalendertagen über Date.UTC:
     new Date("2027-01-08") wäre Mitternacht UTC und läge westlich davon noch
     am Vortag. Kennt eine alte WebView die Zeitzone nicht, zählt der
     Kalender des Geräts. */
  function tagNummer(iso) {
    var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(iso || ""));
    if (!m) return null;
    var t = Date.UTC(+m[1], m[2] - 1, +m[3]);
    // „2026-02-30" rollte sonst still auf den 2. März.
    return new Date(t).toISOString().slice(0, 10) === m[0] ? t / 864e5 : null;
  }
  var berlinFmt = null;
  // „Zuletzt aktualisiert gestern": der jüngste gelungene Abruf der Plattform.
  function platStand(p) {
    var t = new Date((p && p.zuletzt) || NaN);
    if (isNaN(t.getTime())) return "";
    var tag = t.getFullYear() + "-" + ("0" + (t.getMonth() + 1)).slice(-2) + "-" +
      ("0" + t.getDate()).slice(-2), jetzt = new Date();
    var n = Math.round((new Date(jetzt.getFullYear(), jetzt.getMonth(), jetzt.getDate()) -
      new Date(t.getFullYear(), t.getMonth(), t.getDate())) / 864e5);
    return n <= 0 ? T("platform.standHeute") : n === 1 ? T("platform.standGestern")
      : fill(T("platform.standTage"), { n: n, datum: fmtDate(tag) });
  }

  function heuteInDeutschland() {
    var d = new Date(), p = function (n) { return (n < 10 ? "0" : "") + n; };
    try {
      berlinFmt = berlinFmt || new Intl.DateTimeFormat("en-GB", {
        timeZone: "Europe/Berlin", year: "numeric", month: "2-digit",
        day: "2-digit" });
      var m = /^(\d{2})\/(\d{2})\/(\d{4})$/.exec(berlinFmt.format(d));
      if (m) return m[3] + "-" + m[2] + "-" + m[1];
    } catch (e) {}
    return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate());
  }
  // null = nichts anzeigen (beendet, offline, keine oder unlesbare Frist).
  function fristInfo(r, heute) {
    if (!r || isClosed(r) || r.status === "offline") return null;
    var ende = tagNummer(r.deadline);
    if (ende === null) return null;
    var n = ende - tagNummer(heute), vals = { n: n, datum: fmtDate(r.deadline) };
    // Vorbei, aber noch nicht als beendet gemeldet: der Bestand kann einen Tag
    // alt sein.
    if (n < 0) return { vorbei: true, text:
      fill(T("petition.fristVorbei", "Frist abgelaufen {datum}"), vals) };
    if (n === 0) return { text: T("petition.fristHeute", "endet heute") };
    if (n === 1) return { text:
      fill(T("petition.fristMorgen", "endet morgen · {datum}"), vals) };
    return { text:
      fill(T("petition.fristTage", "noch {n} Tage · {datum}"), vals) };
  }

  function fmtDateTime(iso) {
    var unbekannt = T("msg.timeUnknown", "Zeitpunkt unbekannt");
    if (!iso) return unbekannt;
    var d = new Date(iso);
    if (isNaN(d.getTime())) return unbekannt;
    var p = function (n) { return (n < 10 ? "0" : "") + n; };
    return fmtDate(d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" +
      p(d.getDate())) + ", " + p(d.getHours()) + ":" + p(d.getMinutes()) +
      (englisch() ? "" : " Uhr");
  }

  function collectBackup() {
    var data = {};
    BACKUP_KEYS.forEach(function (k) {
      var v = LS.getItem(k);
      if (v !== null) data[k] = v;      // Roh-Strings → verlustfreier Roundtrip
    });
    return {
      app: "PetitionsManager", type: "backup", version: 2,
      // Der Name steht bewusst auch oben in der Datei – so ist auf einen
      // Blick erkennbar, wessen Sicherung man vor sich hat.
      owner: (state.prefs && state.prefs.name) || null,
      exportedAt: new Date().toISOString(), data: data
    };
  }

  // Dateiname mit Datum vorn und – falls gesetzt – dem Namen der Person.
  function backupFilename() {
    var n = (state.prefs && state.prefs.name || "").trim()
      .replace(/[^\wÄÖÜäöüß -]/g, "").replace(/\s+/g, "-");
    return tsStamp() + "-petitionsmanager-backup" + (n ? "-" + n : "") + ".json";
  }

  function exportData() {
    var json = JSON.stringify(collectBackup(), null, 2);
    var name = backupFilename();
    // In der Android-APK übernimmt eine native Brücke das Speichern.
    if (window.AndroidBackup && window.AndroidBackup.saveBackup) {
      try { window.AndroidBackup.saveBackup(name, json); return true; }
      catch (e) { /* Fallback unten */ }
    }
    var blob = new Blob([json], { type: "application/json" });
    var url = URL.createObjectURL(blob);
    var a = document.createElement("a");
    a.href = url; a.download = name;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 1500);
    return true;
  }

  // Wendet eine importierte Sicherung an und lädt den In-Memory-Zustand neu.
  function applyBackup(obj) {
    var data = obj && obj.data;
    if (!data || typeof data !== "object")
      throw new Error(T("io.invalidBackup",
                        "Keine gültige PetitionsManager-Sicherung."));
    BACKUP_KEYS.forEach(function (k) {
      // Eine fremde Datei darf nicht bestimmen, woher die App ihre Daten holt.
      if (k === "dataBase") return;
      if (Object.prototype.hasOwnProperty.call(data, k)) {
        if (data[k] === null || data[k] === "") LS.removeItem(k);
        else merken(k, String(data[k]));
      }
    });
    // Zustand aus dem localStorage neu aufbauen.
    state.enabled = loadEnabled();
    state.favorites = loadFavorites();
    state.signed = loadSigned();
    state.archived = loadSet("archivedPetitions");
    state.prefs = loadPrefs();
    applyTheme();
    applyLayout();
    scheduleNotify();
    // Zahlen für die Rückmeldung.
    return {
      favoriten: state.favorites.size,
      unterschrieben: state.signed.size,
      archiviert: state.archived.size
    };
  }

  function importData(file, onDone) {
    var reader = new FileReader();
    reader.onload = function () {
      try {
        onDone(true, applyBackup(JSON.parse(reader.result)));
      } catch (e) { onDone(false, e.message); }
    };
    reader.onerror = function () {
      onDone(false, T("io.unreadable", "Datei nicht lesbar."));
    };
    reader.readAsText(file);
  }

  // Treffer im Text farbig hervorheben (Eingabe wird escaped, dann markiert).
  function highlight(text, query) {
    var safe = esc(text || "");
    var q = String(query || "").trim();
    if (!q) return safe;
    var rx = new RegExp("(" + q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + ")", "gi");
    return safe.replace(rx, "<mark>$1</mark>");
  }

  // Meilenstein-Zeile – nur bei GENAU erreichter Schwelle, sonst wäre bei drei
  // Unterschriften dauerhaft „Deine erste Unterschrift" zu lesen.
  function milestoneFor(count) {
    return T("signed.milestones." + count, "");
  }

  function renderProfil() {
    titleEl.textContent = T("profile.title", "Profil");
    /* Seitenüberschrift wie in den Einstellungen (Nutzerwunsch 6.8.2026):
       dort trägt die Seite über eine große Überschrift, hier stand bisher nur
       das kleine Versalien-Etikett der schmalen Titelzeile.
       Das Etikett oben verschwindet von selbst: syncPageTitle() blendet die
       Titelzeile aus, sobald der Inhalt eine gleichlautende Überschrift trägt
       (dieselbe Mechanik wie auf der Einstellungsseite).
       OHNE Untertitel: hier stand `profile.intro` („Du kannst einen Namen und
       ein Bild hinterlegen …"). Der Satz beschrieb genau den Profil-Kopf, der
       seit ZEIGE.profilKopf ruht — er kündigte also etwas an, das auf der Seite
       gar nicht zu finden ist. Der Eintrag bleibt in texts.js stehen; wer den
       Profil-Kopf zurückholt, holt diese Zeile mit zurück. */
    content.innerHTML =
      '<div class="welcome"><h1 class="welcome__t">' +
      esc(T("profile.title", "Profil")) + "</h1></div>";
    var p = state.prefs;

    // ---- Kopf: Bild, Name, Datenschutz-Hinweis ------------------------------
    var initial = (p.name || "?").trim().charAt(0).toUpperCase() || "?";
    var head = el('<div class="profile-head">' +
      '<button class="avatar' + (p.photo ? " avatar--img" : "") +
        '" type="button" aria-label="' + esc(T("profile.photoLabel", "Profilbild")) +
        '">' + (p.photo ? '<img src="' + esc(p.photo) + '" alt="">'
                        : esc(initial)) +
        '<span class="avatar__edit"><i class="fa-solid fa-camera"></i></span>' +
      "</button>" +
      '<input class="profile-namein" type="text" maxlength="40" value="' +
        esc(p.name) + '" placeholder="' +
        esc(T("profile.namePlaceholder", "Dein Name")) + '">' +
      '<div class="profile-sub">' + esc(T("profile.privacy",
        "Alles bleibt auf deinem Gerät – kein Konto, kein Server.")) +
      "</div></div>");
    var photoIn = el('<input type="file" accept="image/*" style="display:none">');
    var avatar = head.querySelector(".avatar");
    avatar.addEventListener("click", function () { photoIn.click(); });
    photoIn.addEventListener("change", function () {
      var f = photoIn.files && photoIn.files[0];
      if (!f) return;
      readImageScaled(f, 256, function (dataUrl) {
        p.photo = dataUrl; savePrefs(); renderProfil();
      });
      photoIn.value = "";
    });
    var nameIn = head.querySelector(".profile-namein");
    nameIn.addEventListener("change", function () {
      p.name = nameIn.value.trim(); savePrefs();
      if (!p.photo) avatar.firstChild.textContent =
        (p.name || "?").trim().charAt(0).toUpperCase() || "?";
    });
    nameIn.addEventListener("blur", function () { nameIn.dispatchEvent(
      new Event("change")); });
    head.appendChild(photoIn);
    if (p.photo) {
      var rm = el('<button class="profile-rmphoto" type="button">' +
        esc(T("profile.photoRemove", "Bild entfernen")) + "</button>");
      rm.addEventListener("click", function () {
        p.photo = null; savePrefs(); renderProfil();
      });
      head.appendChild(rm);
    }
    /* ⚠️ Ausgesetzt, nicht entfernt (Nutzerwunsch 6.8.2026: „brauchen wir
       aktuell nicht"). Ausgesetzt ist NUR der Einbau — der Block darüber wird
       weiter vollständig gebaut und bleibt funktionsfähig; ein `true` bei
       ZEIGE.profilKopf holt ihn unverändert zurück. Der gespeicherte Name
       bleibt erhalten und wandert weiterhin in den Export-Dateinamen und in
       die Sicherung, er lässt sich nur gerade nicht ändern. */
    if (ZEIGE.profilKopf) content.appendChild(head);

    // ---- Wirkungs-Karte ------------------------------------------------------
    var total = state.signed.size;
    var impacts = TX.impact && TX.impact.length ? TX.impact
      : [T("profile.impactFallback",
           "Jede Unterschrift macht ein Anliegen ein Stück sichtbarer.")];
    var impact = impacts[Math.floor(Date.now() / 86400000) % impacts.length];
    content.appendChild(el('<div class="impact">' +
      '<div class="impact__n">' + nf.format(total) + "</div>" +
      '<div class="impact__l">' +
        esc(total === 1 ? T("signed.countOne", "1 Petition")
                        : fill(T("signed.countMany", "{n} Petitionen"),
                               { n: nf.format(total) })) +
        " " + esc(T("profile.signedSuffix", "unterzeichnet")) + "</div>" +
      (milestoneFor(total)
        ? '<div class="impact__m">' + esc(milestoneFor(total)) + "</div>" : "") +
      '<div class="impact__q">' + esc(impact) + "</div></div>"));

    // ---- Meine unterzeichneten Petitionen ------------------------------------
    var signedSorted = Array.from(state.signed.entries()).sort(function (a, b) {
      return String(b[1].ts || "").localeCompare(String(a[1].ts || ""));
    });
    var sec = el('<section class="signed">' +
      '<div class="signed__head"><h2>' +
        esc(T("signed.title", "Meine unterzeichneten Petitionen")) + "</h2>" +
      '<p>' + esc(T("signed.intro", "")) + "</p></div>" +
      '<div class="signed__searchwrap"><i class="fa-solid fa-magnifying-glass">' +
      '</i><input class="signed__search" type="search" placeholder="' +
        esc(T("signed.searchPlaceholder", "In deinen Unterschriften suchen …")) +
        '" value="' + esc(state.signedQuery) + '"></div>' +
      /* Sagt, worüber die Suche läuft. Der Filter unten verkettet Titel,
         Plattformnamen und URL — der Aufruftext ist bewusst NICHT dabei, er
         liegt nur in den Volltext-Paketen und nicht in state.signed. */
      '<div class="signed__hint">' +
        esc(T("signed.searchHint",
              "Durchsucht Titel, Plattform und Adresse der Petition — " +
              "nicht den Aufruftext.")) + "</div>" +
      '<div class="signed__count"></div>' +
      '<div class="signed-list"></div></section>');
    var sList = sec.querySelector(".signed-list");
    var sCount = sec.querySelector(".signed__count");
    var sSearch = sec.querySelector(".signed__search");

    function drawSigned() {
      var q = state.signedQuery.trim().toLowerCase();
      sList.innerHTML = "";
      if (!signedSorted.length) {
        sList.appendChild(el('<div class="signed-empty">' +
          '<i class="fa-regular fa-hand-pointer"></i><p>' +
          esc(T("signed.empty",
                "Noch nichts markiert. Wische eine Petition nach rechts, " +
                "sobald du sie unterschrieben hast.")) + "</p></div>"));
        sCount.textContent = "";
        return;
      }
      var rows = signedSorted.filter(function (e) {
        if (!q) return true;
        var pn = e[1].platform ? platformName(e[1].platform) : "";
        return ((e[1].title || "") + " " + pn + " " + e[0])
          .toLowerCase().indexOf(q) > -1;
      });
      sCount.textContent = q
        ? fill(T("signed.hitsOf", "{n} von {total} Treffern"),
               { n: rows.length, total: signedSorted.length })
        : (signedSorted.length === 1
            ? T("signed.countOne", "1 Petition")
            : fill(T("signed.countMany", "{n} Petitionen"),
                   { n: nf.format(signedSorted.length) }));
      if (!rows.length) {
        sList.appendChild(el('<div class="signed-empty"><p>' +
          fill(T("signed.noHits", "Keine Treffer für „{q}“."),
               { q: esc(state.signedQuery) }) + "</p></div>"));
        return;
      }
      rows.forEach(function (e) {
        var url = e[0], v = e[1];
        var pn = v.platform ? platformName(v.platform) : "";
        var brand = v.platform ? platColor(v.platform) : null;
        /* Zahl und Datum wie in der Kachel (Nutzerwunsch 3.8.26). Vorrang hat
           der aktuelle Datensatz: der Abzug in der Unterschrift ist vom Tag des
           Markierens, die Unterschriftenzahl von damals wäre heute zu niedrig.
           Ohne geladene Liste und ohne Abzug (Einträge vor 3.8.26) bleibt die
           Angabe einfach weg — lieber nichts als eine erfundene Zahl. */
        var rec = signedRecord(url, v);
        var zahl = (rec && typeof rec.signatures === "number") ? rec.signatures
                 : ((typeof v.signatures === "number") ? v.signatures : null);
        var dat = (rec && rec.start_date) || v.date || null;
        var fakten = "";
        if (zahl !== null)
          fakten += '<span class="sig"><b>' + nf.format(zahl) + "</b> " +
            '<i class="fa-solid fa-pen" aria-hidden="true"></i></span>';
        if (dat)
          fakten += '<span class="sig" title="' +
            esc(T("petition.startTitle", "Start der Petition")) + '">' +
            esc(fmtDate(dat)) +
            ' <i class="fa-solid fa-calendar-day" aria-hidden="true"></i></span>';
        var row = el('<button class="signed-item" type="button"' +
          (brand ? ' style="--brand:' + esc(brand) + '"' : "") + ">" +
          /* Logo in einem Kasten FESTER Breite (Nutzerwunsch 3.8.26), damit
             alle Titel an derselben Stelle beginnen. Die Marken sind bewusst
             flächen- und nicht breitengleich (--logo-k), der Bundestag-Schriftzug
             ist dadurch doppelt so breit wie die WeAct-Marke — ohne Kasten
             begänne jede Zeile woanders. Der Kasten steht auch ohne Plattform,
             sonst rutschte genau diese eine Zeile aus der Spalte. */
          '<span class="signed-item__logo">' +
          (v.platform ? platLogo(v.platform, pn) : "") + "</span>" +
          '<span class="signed-item__body">' +
          '<span class="signed-item__t">' +
            highlight(v.title || url, state.signedQuery) + "</span>" +
          '<span class="signed-item__meta">' +
            (pn ? '<span class="signed-item__plat">' +
                  highlight(pn, state.signedQuery) + "</span>" : "") +
            fakten + "</span>" +
          /* „Unterschrieben am" steht seit 3.8.26 abgesetzt in einer eigenen
             Zeile (Nutzerwunsch): es ist die einzige Angabe der Zeile, die vom
             NUTZER stammt und nicht von der Plattform. Vorher hing der
             Zeitpunkt hinter dem Plattformnamen in derselben grauen Zeile und
             war von den Daten der Petition nicht zu unterscheiden. */
          '<span class="signed-item__signed">' +
            esc(T("signed.signedOn", "Unterschrieben am")) + " " +
            '<span class="signed-item__when">' + esc(fmtDateTime(v.ts)) +
          "</span></span>" +
          "</span></button>");
        if (v.platform) {
          row.addEventListener("click", function () {
            openPetitionInApp(v.platform, url);
          });
        } else { row.disabled = true; row.classList.add("signed-item--nolink"); }
        sList.appendChild(row);
      });
    }
    /* Vorschläge aus den eigenen Unterschriften. Die Liste darunter filtert
       ohnehin schon beim Tippen — der Nutzen liegt hier im Sprung: ein Antippen
       öffnet die Petition direkt in ihrer Plattform, statt sie nur zu zeigen.
       Einträge ohne Plattform (Altbestand) sind wie die Zeilen unten kein
       Sprungziel und bekommen deshalb kein pick. */
    attachAutocomplete(sSearch, function (q) {
      var out = [];
      signedSorted.forEach(function (e) {
        var v = e[1], t = v.title || e[0];
        if (t.toLowerCase().indexOf(q) === -1) return;
        out.push({
          t: t, sub: v.platform ? platformName(v.platform) : "",
          pick: v.platform
            ? function () { openPetitionInApp(v.platform, e[0]); } : null
        });
      });
      return out;
    });
    var signedSpaeter = entprellt(drawSigned);
    sSearch.addEventListener("input", function () {
      state.signedQuery = sSearch.value; signedSpaeter();
    });
    drawSigned();
    content.appendChild(sec);

    // Daten sichern: Export / Import (Favoriten, unterschrieben/archiviert,
    // Plattform-Auswahl & Einstellungen).
    var io = el('<div class="io">' +
      '<div class="io__lbl"><i class="fa-solid fa-database"></i> ' +
      esc(T("io.title", "Deine Daten sichern")) + "</div>" +
      '<div class="io__note">' + esc(T("io.note",
        "Favoriten, unterschrieben/archiviert, Plattform-Auswahl und " +
        "Einstellungen als Datei sichern oder wiederherstellen.")) + "</div>" +
      '<div class="io__btns"></div></div>');
    var ioBtns = io.querySelector(".io__btns");
    var ioNote = io.querySelector(".io__note");
    var exBtn = el('<button class="io__btn" type="button">' +
      '<i class="fa-solid fa-file-export"></i> ' +
      esc(T("io.exportBtn", "Exportieren")) + "</button>");
    var imBtn = el('<button class="io__btn io__btn--ghost" type="button">' +
      '<i class="fa-solid fa-file-import"></i> ' +
      esc(T("io.importBtn", "Importieren")) + "</button>");
    var fileIn = el('<input type="file" accept="application/json,.json" ' +
      'style="display:none">');
    exBtn.addEventListener("click", function () {
      exportData();
      ioNote.textContent = fill(T("io.exported",
        "✓ Sicherung exportiert ({fav} Favoriten, {sig} unterschrieben, " +
        "{arch} archiviert)."),
        { fav: state.favorites.size, sig: state.signed.size,
          arch: state.archived.size });
    });
    imBtn.addEventListener("click", function () { fileIn.click(); });
    fileIn.addEventListener("change", function () {
      if (!fileIn.files || !fileIn.files[0]) return;
      importData(fileIn.files[0], function (ok, res) {
        if (ok) {
          ioNote.textContent = fill(T("io.imported",
            "✓ Importiert: {fav} Favoriten, {sig} unterschrieben, " +
            "{arch} archiviert."),
            { fav: res.favoriten, sig: res.unterschrieben,
              arch: res.archiviert });
          io.classList.add("io--done");
        } else {
          ioNote.textContent = fill(T("io.importFailed",
            "Import fehlgeschlagen: {fehler}"), { fehler: res });
        }
      });
      fileIn.value = "";
    });
    ioBtns.appendChild(exBtn); ioBtns.appendChild(imBtn); ioBtns.appendChild(fileIn);
    content.appendChild(io);
  }

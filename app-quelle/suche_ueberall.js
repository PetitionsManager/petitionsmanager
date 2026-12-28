  // ---- Rendering: Plattformübergreifende Suche ------------------------------
  // Zeigt zum aktiven Filter (Kategorie ODER Schlagwort) passende Petitionen aus
  // ALLEN aktivierten Plattformen, je Plattform gruppiert. "Zurück" kehrt zum
  // Plattform-Detail zurück – der Filter dort bleibt erhalten.
  function crossMatch(r, v) {
    if ((r.tags || []).some(function (t) { return t.toLowerCase() === v; })) return true;
    if ((r.category || "").toLowerCase() === v) return true;
    var hay = (sucheText(r) + " " +
               (r.category || "") + " " + katText(r) + " " + (r.started_by || "") + " " +
               (r.tags || []).join(" ")).toLowerCase();
    return hay.indexOf(v) > -1;
  }

  function renderCrossSearch() {
    var f = state.cross;
    /* Kein Seitentitel mehr (Nutzerwunsch 3.8.26): „SUCHE: WASSER" stand
       unmittelbar über einer Zeile, die dasselbe noch einmal sagt — die
       Brotkrume darunter nennt Art und Wort der Suche vollständig
       („Volltextsuche: Wasser"). .pagekick:empty blendet sich selbst aus. */
    titleEl.textContent = "";
    content.innerHTML = "";

    var backLabel = f.fromPlatform
      ? fill(T("nav.backTo", "Zurück zu {name}"),
             { name: platformName(f.fromPlatform) })
      : T("nav.backOverview", "Zurück zur Übersicht");
    var head = el('<div class="subhead">' +
      '<button class="backbtn"><i class="fa-solid fa-chevron-left"></i> ' +
      esc(backLabel) + "</button></div>");
    head.querySelector(".backbtn").addEventListener("click", function () {
      state.cross = null; render();
    });
    content.appendChild(head);

    var crumb = el('<div class="crosshead"></div>');
    content.appendChild(crumb);
    var note = el('<div class="count-note" role="status">' +
      esc(T("cross.searching", "Suche über alle Plattformen …")) + "</div>");
    content.appendChild(note);
    var listWrap = el('<div id="crosslist"></div>');
    content.appendChild(listWrap);

    var plats = livePlatforms().filter(function (p) { return isEnabled(p.key); });

    var gezeigt = {}, gezeigtWort = null;
    function drawCross() {
      var v = String(state.cross.value).toLowerCase();
      if (gezeigtWort !== v) { gezeigt = {}; gezeigtWort = v; }
      crumb.innerHTML = (state.cross.type === "cat"
        ? '<i class="fa-solid fa-tag"></i> ' +
          esc(T("cross.typeCat", "Kategorie"))
        : state.cross.type === "tag"
        ? '<i class="fa-solid fa-hashtag"></i> ' +
          esc(T("cross.typeTag", "Schlagwort"))
        : '<i class="fa-solid fa-magnifying-glass"></i> ' +
          esc(T("cross.typeText", "Volltextsuche"))) +
        ': <b>' + esc(state.cross.type === "cat" ? katName(state.cross.value)
          : state.cross.value) + "</b>";

      var ctx = {
        redraw: function () {
          var y = window.scrollY; drawCross(); window.scrollTo(0, y);
        },
        setCat: function (cat) {
          if (!cat) return; state.cross.type = "cat"; state.cross.value = cat;
          drawCross(); window.scrollTo(0, 0);
        },
        setTag: function (tag) {
          if (!tag) return; state.cross.type = "tag"; state.cross.value = tag;
          drawCross(); window.scrollTo(0, 0);
        }
      };

      listWrap.innerHTML = "";
      var total = 0, nPlat = 0;
      plats.forEach(function (p) {
        var arr = state.dataCache[p.key];
        if (!arr) return;
        var fremd = landFilter(p.key);
        var hits = arr.filter(function (r) {
          return !isArchived(r.url) && !isClosed(r) && !fremd(r) &&
                 (r.status || "online") !== "offline" && crossMatch(r, v);
        });
        if (!hits.length) return;
        nPlat++; total += hits.length;
        var info = langInfo(p.language || "de");
        var sec = el('<section class="accordion langgroup crossgroup open"></section>');
        /* Logo hinter dem Namen wie auf den anderen Übersichtsseiten
           (Nutzerwunsch 3.8.26). --brand muss am Kopf selbst stehen: die
           Farbrollen des Logos lesen die Variable, und anders als bei .plat
           gibt es hier kein umgebendes Element, das sie schon setzt. */
        var pcol = (platInfo(p.key) || {}).color;
        var hd = el('<button class="acc-head" type="button" aria-expanded="true"' +
          (pcol ? ' style="--brand:' + esc(pcol) + '"' : "") +
          '><span class="acc-title">' +
          esc(p.name) + '<span class="flag">' + info.flag + "</span>" +
          '<span class="acc-count">' + nf.format(hits.length) + "</span></span>" +
          platLogo(p.key, p.name) +
          '<i class="fa-solid fa-chevron-down acc-chev"></i></button>');
        hd.addEventListener("click", function () {
          klappen(hd, sec, !sec.classList.contains("open"));
        });
        var bd = el('<div class="acc-body"></div>');
        inPortionen(bd, hits, 100, gezeigt, p.key,
          function (r) { return petCard(r, ctx, p.key); });
        sec.appendChild(hd); sec.appendChild(bd);
        listWrap.appendChild(sec);
      });

      note.textContent = total
        ? fill(T("cross.hits", "{n} Treffer auf {p} Plattform(en)"),
               { n: nf.format(total), p: nPlat })
        : T("cross.noHits", "Keine Treffer.");
      if (!total)
        listWrap.appendChild(el('<div class="empty">' +
          fill(T("cross.empty", "Zu „{q}“ wurde auf den aktivierten " +
                 "Plattformen nichts gefunden."),
               { q: esc(state.cross.value) }) + "</div>"));
    }

    Promise.all(plats.map(function (p) {
      return loadPlatformData(p.key).catch(function () { return []; });
    })).then(function () { drawCross(); }).catch(function () {
      note.textContent = T("msg.loadErrorShort",
                           "Daten konnten nicht geladen werden.");
    });
  }

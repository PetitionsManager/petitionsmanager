  /* ---- Vorschlagsliste beim Tippen (Autocomplete) ---------------------------
     Eine Mechanik für alle drei Suchfelder der App (Nutzerwunsch 3.8.26):
     Hauptseite, Plattformseite und unterzeichnete Petitionen. Was
     vorgeschlagen wird, steckt allein in `quelle` – einer Funktion, die das
     kleingeschriebene Suchwort bekommt und [{t, sub, pick}] liefert.

     KEIN <datalist>: das wäre die eingebaute Lösung, lässt sich aber nicht
     gestalten, zeigt auf Android nur den nackten Text und trägt keine zweite
     Zeile. Die Plattform gehört aber dazu – bei gleichlautenden Titeln wüsste
     man sonst nicht, welche Petition gemeint ist.

     Zurück kommt {refresh, close}: refresh() für Quellen, die erst nachladen
     (Hauptseite), close() fürs Aufräumen von außen. */
  var AC_MIN = 2;      // ab so vielen Zeichen wird vorgeschlagen
  var AC_MAX = 8;      // so viele Vorschläge stehen höchstens da
  var AC_POOL = 400;   // so viele Treffer werden zum Sortieren gesammelt
  var acLfd = 0;       // laufende Nummer für eindeutige Element-Kennungen
  function attachAutocomplete(input, quelle) {
    var wrap = input.parentNode;
    var leer = { refresh: function () {}, close: function () {} };
    if (!wrap) return leer;
    var kennung = "ac" + (++acLfd);
    var box = el('<div class="ac" role="listbox" id="' + kennung + '"></div>');
    box.hidden = true;
    wrap.appendChild(box);
    var eintraege = [], aktiv = -1;

    /* role="combobox" ohne die Zustandsangaben wäre eine Falschauskunft: ein
       Screenreader kündigte damit eine Liste an, die es die meiste Zeit gar
       nicht gibt. Deshalb vollständig – und aria-expanded wird bei jedem
       Öffnen und Schließen mitgeführt. */
    input.setAttribute("autocomplete", "off");
    input.setAttribute("role", "combobox");
    input.setAttribute("aria-autocomplete", "list");
    input.setAttribute("aria-expanded", "false");
    input.setAttribute("aria-controls", kennung);

    function zu() {
      spaeter.halt();
      box.hidden = true; box.innerHTML = ""; eintraege = []; aktiv = -1;
      input.setAttribute("aria-expanded", "false");
      input.removeAttribute("aria-activedescendant");
    }
    function aktivZeigen() {
      var kinder = box.querySelectorAll(".ac__i");
      for (var i = 0; i < kinder.length; i++) {
        var an = (i === aktiv);
        kinder[i].classList.toggle("is-on", an);
        kinder[i].setAttribute("aria-selected", an ? "true" : "false");
      }
      if (aktiv > -1) {
        input.setAttribute("aria-activedescendant", kennung + "-" + aktiv);
        kinder[aktiv].scrollIntoView({ block: "nearest" });
      } else input.removeAttribute("aria-activedescendant");
    }
    function waehlen(i) {
      var e = eintraege[i];
      zu();
      if (e && e.pick) e.pick();
    }
    function zeichnen() {
      var q = input.value.trim().toLowerCase();
      if (q.length < AC_MIN) { zu(); return; }
      eintraege = quelle(q).slice(0, AC_MAX);
      aktiv = -1;
      if (!eintraege.length) { zu(); return; }
      box.innerHTML = eintraege.map(function (e, i) {
        return '<div class="ac__i" role="option" aria-selected="false" id="' +
          kennung + "-" + i + '" data-i="' + i + '">' +
          '<span class="ac__t">' + highlight(e.t, q) + "</span>" +
          (e.sub ? '<span class="ac__s">' + esc(e.sub) + "</span>" : "") +
          "</div>";
      }).join("");
      box.hidden = false;
      input.setAttribute("aria-expanded", "true");
    }

    var spaeter = entprellt(function () {
      if (document.activeElement === input) zeichnen();
    });
    input.addEventListener("input", spaeter);
    input.addEventListener("keydown", function (e) {
      if (e.key === "Escape") { zu(); return; }
      if (box.hidden) return;
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        /* preventDefault ist hier Pflicht und nicht Kosmetik: ohne ihn springt
           der Schreibzeiger im Feld an Anfang oder Ende, während die Auswahl
           wandert. -1 ist ein gültiger Zustand (nichts ausgewählt) – so kommt
           man aus der Liste auch wieder heraus, ohne sie zu schließen. */
        e.preventDefault();
        aktiv += (e.key === "ArrowDown" ? 1 : -1);
        if (aktiv < -1) aktiv = eintraege.length - 1;
        if (aktiv >= eintraege.length) aktiv = -1;
        aktivZeigen();
      } else if (e.key === "Enter" && aktiv > -1) {
        e.preventDefault(); waehlen(aktiv);
      }
    });
    /* pointerdown abfangen, damit das Feld den Fokus NICHT verliert: sonst
       schlösse blur die Liste, bevor der Klick beim Eintrag ankommt – der
       klassische Fehler bei selbstgebauten Vorschlagslisten. */
    box.addEventListener("pointerdown", function (e) { e.preventDefault(); });
    box.addEventListener("click", function (e) {
      var t = e.target.closest(".ac__i");
      if (t) waehlen(parseInt(t.getAttribute("data-i"), 10));
    });
    input.addEventListener("blur", function () { setTimeout(zu, 150); });

    return {
      refresh: function () { if (document.activeElement === input) zeichnen(); },
      close: zu
    };
  }

  /* Titel-Treffer für die Vorschlagsliste, quer über die übergebenen
     Plattformen. Titel, die MIT dem Suchwort beginnen, stehen vorn: wer
     „Nestlé" tippt, will nicht zuerst einen Titel sehen, in dem das Wort
     hinten steht. Bei gleicher Fundstelle entscheidet das Alphabet, damit die
     Reihenfolge zwischen zwei Tastendrücken stabil bleibt.
     Die Sammlung bricht bei AC_POOL ab. Bei zwei Zeichen passt fast jeder
     Titel, und für acht Vorschläge lohnt es nicht, 17.000 Treffer zu
     sortieren — die Grenze liegt bewusst weit über AC_MAX, damit die Auswahl
     trotzdem aus einem breiten Feld kommt. */
  function sucheVorschlaege(q, keys) {
    var pool = [];
    for (var k = 0; k < keys.length && pool.length < AC_POOL; k++) {
      var arr = state.dataCache[keys[k]];
      if (!arr) continue;
      var fremd = landFilter(keys[k]);
      for (var i = 0; i < arr.length && pool.length < AC_POOL; i++) {
        var t = txt(arr[i], "title") || "";
        var p = t.toLowerCase().indexOf(q);
        if (p > -1 && !fremd(arr[i])) pool.push({ t: t, pos: p, key: keys[k], url: arr[i].url });
      }
    }
    pool.sort(function (a, b) {
      return (a.pos - b.pos) || a.t.localeCompare(b.t);
    });
    return pool.map(function (e) {
      return { t: e.t, sub: platformName(e.key),
               pick: function () { openPetitionInApp(e.key, e.url); } };
    });
  }

  /* Höhe des aufgeklappten Vorschaubildes auf sein echtes Seitenverhältnis
     setzen. Vorher stand dort feste 11rem und object-fit:cover – bei einem
     breiten Aufmacher wie dem von 350.org schnitt das unten sichtbar ab.
     Mit passender Höhe ist der Ausschnitt deckungsgleich mit dem Bild, es
     fehlt nichts, und weil es ein Pixelwert ist, kann die Höhe weich
     wachsen (height:auto ließe sich nicht animieren).
     Beim Zuklappen wieder freigeben, sonst bliebe die Karte hoch. */
  function sizeThumb(pet) {
    var img = pet.querySelector("img.pet__thumb");
    if (!img) return;                       // Platzhalter: feste Höhe aus dem CSS
    /* ⚠️ Im Magazin NICHT anfassen (Nutzerentscheidung 24.8.2026: das Bild
       soll beim Aufklappen unverändert bleiben). Dort bestimmt allein das
       aspect-ratio aus layouts.css die Höhe, geschlossen wie aufgeklappt.
       Ein Pixelwert von hier würde es überstimmen und war die halbe Ursache
       des gemeldeten Sprungs: gemessen sprang das Bild beim Aufklappen erst
       schlagartig 250 → 224 px (eine CSS-Regel, siehe layouts.css) und
       wanderte dann über 300 ms auf die 234 px, die diese Funktion aus dem
       NATÜRLICHEN Seitenverhältnis rechnete. Der Knopf darunter machte die
       Bewegung mit — erst 34 px hoch, dann zurück.
       Eine schon gesetzte Höhe wird geräumt, sonst bliebe sie beim Wechsel
       von Relief nach Magazin an einer offenen Karte hängen. */
    if (state.prefs && state.prefs.layout === "magazin") {
      if (img.style.height) img.style.height = "";
      return;
    }
    if (!pet.classList.contains("open")) { img.style.height = ""; return; }
    var breite = img.parentNode.clientWidth;
    if (!img.naturalWidth || !img.naturalHeight || !breite) return;
    img.style.height =
      Math.round(breite * img.naturalHeight / img.naturalWidth) + "px";
  }
  /* Dreht der Nutzer das Gerät, stimmt der Pixelwert nicht mehr. EIN Zuhörer
     für die ganze Liste statt einer pro Karte – offen sind immer nur wenige. */
  window.addEventListener("resize", function () {
    var offene = document.querySelectorAll(".pet.open");
    for (var i = 0; i < offene.length; i++) sizeThumb(offene[i]);
  });

  /* Ausklappbare Petitions-Karte (Akkordion) im Swipe-Wrapper.
     Wischrichtungen sind ÜBERALL gleich belegt, auch im Archiv:
       rechts = unterschreiben bzw. Markierung zurücknehmen,
       links  = archivieren – im Archiv stattdessen wiederherstellen.
     Vorher lag das Wiederherstellen rechts und links bot im Archiv noch
     einmal „Archivieren" an, was dort nichts bewirken konnte.
     ctx.redraw() zeichnet die Liste neu. */
  /* NUR MAGAZIN (7.8.26, Nutzerauftrag „orientiere dich stärker an den
     Beispielbildern … das sliding verhalten, die bilder groß oben"):
     Aufmacher-Slider nach dem Muster der News-App-Vorlage — Bild groß,
     weiße Karte unten aufgelegt (Kategorie-Chip, Titel, Meta), seitlich
     wischbar mit Scroll-Snap, Punkte darunter. KEIN Markup in Relief:
     alle Aufrufer stehen hinter state.prefs.layout === "magazin".
     items: [{image_url,title,chip,meta,onTap}] — nur Sätze MIT Bild.
     Scheitert ein Bild, fliegt die Folie raus (gleiche Logik wie der
     onerror-Ersatz in petCard, nur dass der Slider keinen Platzhalter
     braucht — er zeigt dann eben eine Folie weniger). */
  /* Folien-Auswahl der Slider (7.8.26, Nutzerwunsch): NIE archivierte,
     unterschriebene oder beendete Sätze — der Slider wirbt, und was ich
     unterschrieben oder weggelegt habe, braucht keine Werbung mehr.
     Seit 26.12.26 zählt dabei die KAMPAGNE, nicht die Adresse: WeMove und
     Avaaz führen dieselbe je Sprache unter eigener Adresse, publish.py
     verknüpft sie als „translation". */
  function mzErledigt(u) { return isArchived(u) || isSigned(u); }
  function fristVorbei(r) {
    return !!r.deadline &&
      !!(fristInfo(r, heuteInDeutschland()) || {}).vorbei;
  }
  function mzSliderKandidat(r) {
    return r.image_url && !isClosed(r) && !fristVorbei(r) &&
      !mzErledigt(r.url) &&
      !(r.related || []).some(function (rel) {
        return rel && rel.rel === "translation" && mzErledigt(rel.url);
      });
  }
  /* Der Slider steht über der Liste, in der markiert wird. Ohne Nachführen
     bliebe die eben unterschriebene Petition darin stehen, bis die Seite neu
     aufgebaut wird (Nutzerwunsch 26.12.26: „andere nachrutschen").
     toggleSigned und setArchived rufen deshalb hier an. */
  var mzNachfuehren = null;
  function mzMarkierungGeaendert() { if (mzNachfuehren) mzNachfuehren(); }
  /* Trend = gemessene Unterschriften je Tag, gerechnet in publish.py
     (trend_je_tag). Fehlt das Feld, ist der Zuwachs unbekannt oder null; hier
     wird nichts geschätzt. */
  function mzTrend(r) { return r.trend || 0; }

  /* Welche Petitionen „Im Trend" zeigt. Jede Kampagne nur EINMAL: Avaaz und
     WeMove führen dieselbe je Sprache als eigene Petition. Vorrang hat die
     Fassung in der Sprache der App, dann der stärkere Zuwachs. */
  function trendAuswahl(daten, plats, jePlat) {
    var alle = [];
    plats.forEach(function (p) {
      var fremd = landFilter(p.key);
      ((daten.plattformen || {})[p.key] || []).forEach(function (r) {
        var schwestern = (daten.kampagnen || {})[r.campaign_id] || [];
        if (!mzSliderKandidat(r) || fremd(r) ||
            schwestern.some(mzErledigt)) return;
        alle.push({ r: r, plat: p.key,
          eigen: (r.lang || p.language || "de") === SPRACHE ||
                 !!(r.i18n && r.i18n[SPRACHE]) });
      });
    });
    var nachTrend = function (a, b) { return mzTrend(b.r) - mzTrend(a.r); };
    var gesehen = {}, jeKey = {};
    return alle.sort(function (a, b) {
      return (b.eigen - a.eigen) || nachTrend(a, b);
    }).filter(function (e) {
      // Nicht themaNorm(): das wirft kyrillische und asiatische Schrift weg.
      var titel = "t:" + String(e.r.title || "").toLowerCase()
        .replace(/\s+/g, " ").trim();
      var kampagne = e.r.campaign_id ? "k:" + e.r.campaign_id : titel;
      if (gesehen[titel] || gesehen[kampagne]) return false;
      gesehen[titel] = gesehen[kampagne] = true;
      return true;
    }).sort(nachTrend).filter(function (e) {
      jeKey[e.plat] = (jeKey[e.plat] || 0) + 1;
      return jeKey[e.plat] <= jePlat;
    });
  }

  function mzHero(items) {
    if (!items.length) return null;
    var hero = el('<div class="mz-hero"></div>');
    var sc = el('<div class="mz-hero__scroll"></div>');
    var dots = el('<div class="mz-hero__dots"></div>');
    /* Schrittweite MESSEN statt rechnen (8.8.2026): seit die Folien in
       layouts.css ein `gap` zwischen sich haben, ist eine Folie weiter
       nicht mehr `clientWidth`, sondern `clientWidth + gap`. Wer weiter
       durch die Containerbreite teilt, bekommt einen Index, der mit
       jeder Folie ein Stück weiter danebenliegt — bei sechs Folien
       zeigte der aktive Punkt am Ende auf die falsche.
       Der Abstand zweier benachbarter Folien ist die ehrliche Antwort:
       er enthält den gap automatisch und überlebt jede spätere Änderung
       an Breite oder Abstand, ohne dass hier etwas nachgezogen werden
       muss. Nur eine einzige Folie → Rückfall auf die Containerbreite. */
    function schritt() {
      var a = sc.children[0], b = sc.children[1];
      if (a && b) {
        var d = b.offsetLeft - a.offsetLeft;
        if (d > 0) return d;
      }
      return sc.clientWidth || 1;
    }
    function zuFolie(idx) {
      sc.scrollTo({ left: idx * schritt(), behavior: "smooth" });
    }
    /* Punkte sind BEDIENELEMENTE, nicht nur Anzeige (7.8.26): am
       Desktop gibt es keine Wischgeste, dort sind sie der zweite Weg
       neben dem Maus-Ziehen unten. */
    function malDots(aktiv) {
      dots.innerHTML = "";
      var n = sc.children.length;
      dots.style.display = (n < 2) ? "none" : "";
      for (var i = 0; i < n; i++) (function (i2) {
        var d = el('<button class="mz-hero__dot' +
          (i2 === (aktiv || 0) ? " on" : "") + '" type="button" ' +
          (i2 === (aktiv || 0) ? 'aria-current="true" ' : "") + 'aria-label="' +
          esc(fill(T("liste.folie"), { n: i2 + 1, total: n })) + '"></button>');
        d.addEventListener("click", function () { zuFolie(i2); });
        dots.appendChild(d);
      })(i);
    }
    /* Maus-Ziehen (7.8.26, Nutzerbefund „funktionieren die slider?"):
       eine native Scrollfläche folgt am Desktop KEINEM Mausziehen —
       am Telefon wischt der Daumen nativ, mit der Maus passierte
       schlicht nichts. Nur pointerType "mouse": Touch scrollt selbst,
       ein eigener Zieh-Pfad daneben ergäbe doppelte Bewegung.
       Während des Ziehens ist das Einrasten (scroll-snap) abgeschaltet,
       sonst kämpft es gegen jede scrollLeft-Zuweisung; beim Loslassen
       wird von Hand auf die nächste Folie gerastet. Ein Zug ist KEIN
       Klick: bewegt sich die Maus >6 px, schluckt der Folien-Klick
       das anschließende click-Ereignis. */
    var zieh = { an: false, bewegt: false, x0: 0, s0: 0 };
    sc.addEventListener("pointerdown", function (ev) {
      if (ev.pointerType !== "mouse") return;
      zieh.an = true; zieh.bewegt = false;
      zieh.x0 = ev.clientX; zieh.s0 = sc.scrollLeft;
    });
    sc.addEventListener("pointermove", function (ev) {
      if (!zieh.an) return;
      var dx = ev.clientX - zieh.x0;
      if (!zieh.bewegt) {
        if (Math.abs(dx) <= 6) return;
        /* Zeiger ERST JETZT einfangen und das Einrasten abschalten.
           Beides schon beim pointerdown zu tun war der Fehler: ein
           gefangener Zeiger lenkt auch das folgende click-Ereignis auf
           die Scrollfläche um — die Folien waren dadurch überhaupt
           nicht mehr anklickbar (Nutzerbefund 7.8.26). Ohne Bewegung
           bleibt der Zeiger frei und der Klick erreicht seine Folie. */
        zieh.bewegt = true;
        sc.style.scrollSnapType = "none";
        try { sc.setPointerCapture(ev.pointerId); } catch (e) {}
      }
      sc.scrollLeft = zieh.s0 - dx;
    });
    function ziehEnde() {
      if (!zieh.an) return;
      zieh.an = false;
      if (!zieh.bewegt) return;          // reiner Klick: nichts rasten
      sc.style.scrollSnapType = "";
      zuFolie(Math.round(sc.scrollLeft / schritt()));
    }
    sc.addEventListener("pointerup", ziehEnde);
    sc.addEventListener("pointercancel", ziehEnde);
    items.forEach(function (it) {
      var s = el('<button class="mz-hero__slide" type="button">' +
        '<img class="mz-hero__img" src="' + esc(it.image_url) + '" alt="" ' +
          'loading="lazy" draggable="false">' +
        '<span class="mz-hero__card">' +
          (it.chip ? '<span class="mz-hero__chip">' + esc(it.chip) +
            "</span>" : "") +
          '<span class="mz-hero__t">' + esc(it.title || "") + "</span>" +
          (it.meta ? '<span class="mz-hero__m">' + esc(it.meta) +
            "</span>" : "") +
        "</span></button>");
      s.addEventListener("click", function () {
        if (zieh.bewegt) { zieh.bewegt = false; return; }
        it.onTap();
      });
      s.querySelector("img").addEventListener("error", function () {
        s.remove(); malDots(0);
        if (!sc.children.length) hero.remove();
      });
      sc.appendChild(s);
    });
    malDots(0);
    /* Aktiven Punkt direkt nachführen — der frühere Umweg über
       requestAnimationFrame verschluckte Aktualisierungen. */
    sc.addEventListener("scroll", function () {
      var idx = Math.round(sc.scrollLeft / schritt());
      for (var i = 0; i < dots.children.length; i++)
        if (i === idx) {
          dots.children[i].classList.add("on");
          dots.children[i].setAttribute("aria-current", "true");
        } else {
          dots.children[i].classList.remove("on");
          dots.children[i].removeAttribute("aria-current");
        }
    });
    hero.appendChild(sc);
    hero.appendChild(dots);
    return hero;
  }

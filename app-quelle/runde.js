  // ---- Unterschriften-Runde (26.12.2026, Nutzerwunsch) -----------------------
  /* Geführter Durchgang von der Startseite aus: Anzahl → Thema → eine Petition
     nach der anderen → Übersicht. Heißt überall „Runde" und nie „Assistent":
     den Namen trägt schon die Ersteinrichtung (wizard…).

     Gezählt werden UNTERSCHRIFTEN. Für eine übersprungene Petition rückt eine
     andere nach, bis die gewünschte Zahl erreicht ist.

     Zwei Einträge im localStorage, beide in BACKUP_KEYS (also auch in Export,
     Import und „Alles zurücksetzen"):
       rundeLaufend   der offene Durchgang – überlebt Neustart und den Wechsel
                      in den Browser zum Unterschreiben
       rundenHistorie die letzten Durchgänge, neueste zuerst */
  var RUNDE_KEY = "rundeLaufend", RUNDEN_KEY = "rundenHistorie";
  var RUNDEN_MAX = 10, RUNDE_ZIEL_MAX = 50;

  /* Themen. Trägt der Satz eine aussagekräftige Kategorie, entscheidet sie.
     Drei Viertel des Bestands haben keine (Change.org, WeMove, foodwatch) —
     dort zählen Stichwörter in Titel, Schlagwörtern und Kurztext.
     `kat`: Kategorien der Quellen. `wort`: Wortanfänge, kurze bis
     fünf Zeichen nur als ganzes Wort – es sei denn, ein * folgt. Mit ~ davor
     zählt der Wortteil auch mitten im Wort („~schule" trifft „Grundschule"),
     ein _ steht für das Leerzeichen einer Wortgruppe.
     Wer nirgends passt, erscheint nur unter „Alle Themen". */
  var THEMEN = [
    { id: "umwelt", icon: "fa-leaf",
      kat: "Umwelt|Klima|Klimaschutz|Umwelt & Ressourcen|Energiewende|Kohle|Energie|Environment|Energy|#Extractives_and_Climate|#Pesticides_NOT_Bees",
      wort: "klima ~klimaschutz climat clima umwelt ~umwelt environment ambient " +
        "ambiente energiewende energie ~energie energy fossil kohle coal " +
        "~kraftwerk erdgas gasbohr windkraft windrad windpark windenerg " +
        "solar photovoltai atomkraft nuclear pestizid pesticid glyphosat " +
        "plasti ~plastik müll abfall recycl pollut emission co2 wald wälder " +
        "~wald abholz rodung ~rodung bäume baumfäll forest deforest foresta " +
        "forêt bosque amazon naturschutz ~naturschutz biodivers artenschutz " +
        "artensterb moor ocean meere tiefsee trinkwasser wetland river " +
        "flüsse data_center ~rechenzentr mining bergbau pfas toxic planet " +
        "nature landfill renewable klima* natur naturn* tree trees baum " +
        "~baum rainforest rivers lake lakes watershed windr* biogas " +
        "heizung* ~wasserschutz geotherm* cambiament* contamin* " +
        "medioambient* środowisk* klimat* rzek* lasów las_deszczowy ~wälder " +
        "ozean* ostsee* nordsee* ~gletscher küste* pvc gift* ewigkeitschem* " +
        "wasserversorg* ~abholzung" },
    { id: "tiere", icon: "fa-paw",
      kat: "Tierschutz|Animal Welfare|#Animal_Rights|The Humane League|Tierhaltung|Wildlife Emergency Services",
      wort: "tier tiere tieren tierschutz ~tierschutz ~tierheim tierqual " +
        "tierversuch ~tierhalt ~tierwohl animal animaux animales animali " +
        "hund hunde hunden ~hunde dog dogs puppy puppies katze katzen kater " +
        "cat cats kitten pferd pferde pony ponys horse horses schweine kühe " +
        "rinder kälber hühner ~hühner legehennen chicken hens pigs cow cows " +
        "wale wal whale delfin dolphin bienen bees wolf wölfe wolves bear " +
        "bears bären elefant elephant affen monkey vögel tauben bird birds " +
        "geese goose deer coyote fuchs füchse jagd jäger hunting wildlife " +
        "zoo zirkus circus pelz fur dierenwelzijn zwierząt perros veterinar " +
        "tierarzt vet shelter animals species hundes* hundef* hundeh* " +
        "hundew* ~katzen ~tauben tierk* tierr* tiera* tierh* veterinar* " +
        "veterinär* bark_park pet pets ~vögel ~pferde animals* galgo* toros " +
        "zwierz* haustier* wildtier* nutztier* straßentier* tierl* wals " +
        "~hähnchen ~pelz waschbär* papageient* robben haie haien oktopus* " +
        "~schweine kaninchen igel" },
    { id: "menschen", icon: "fa-dove",
      kat: "Menschenrechte|Migration|Flucht & Asyl|Internationales|Außenpolitik|Immigration|Asylum|External Relations|#Human_Rights_and_Civil_Liberties|Nordatlantisches Bündnis  (NATO)",
      wort: "menschenrecht human_rights droits_de_l derechos_humanos " +
        "diritti_umani flucht flüchtling geflüchtet refugee asyl asylum " +
        "abschieb ~abschieb deport migra ~migration immigra visum visa " +
        "seenotrettung frontex krieg ~krieg guerre guerra frieden peace " +
        "paix waffen ~waffen weapon arms ceasefire waffenstill gaza israel " +
        "palest ukrain russland russia iran afghan syri sudan kongo congo " +
        "genozid genocid völkerrecht völkermord sanktion geisel hostage " +
        "gefangen political_prisoner prisoner execution hinrichtung " +
        "todesstrafe folter torture ice_agents detention rwanda ruanda " +
        "taiwan nato bundeswehr wehrpflicht aufenthalts* ~aufenthalt " +
        "humanitar* humanitär* embargo ~kriegs* migrant* gazie wojn* " +
        "droits_humains war_in war_on war_crime* per_la_pace landmin* " +
        "gazastreif* palästin* flot* killerrobot* neutralität* " +
        "zivilklausel* aufrüst* abrüst* atomwaffen*" },
    { id: "demokratie", icon: "fa-landmark",
      kat: "Demokratie|Bürgerrechte|Justiz|Justice|Antifaschismus|Steuern|Lobbyismus & Transparenz|Constitutional Affairs|Fraud and Corruption|Institutions|Voting Rights and Elections|Taxation|Security|#Privatization_and_Political_Meddling|Fundamental Rights|Bürger*innen- & Menschenrechte|Wahlrecht|Zivilprozessordnung|Strafprozessordnung|Gerichtsverfassung|Bundeszentralregister|Verfahren in Familiensachen|Arbeitsgerichtsbarkeit|Bürgerliches Recht",
      wort: "demokrat ~demokratie democra démocrat wahl wahlen wahlrecht " +
        "~wahlrecht wähler election vote voter voting ballot referendum " +
        "volksentscheid bürgerentscheid parlament bundestag afd " +
        "~verbotsverfahren faschis fascis nazi rechtsextrem korrupt corrupt " +
        "lobby transparen rechtsstaat verfassung ~verfassung constitution " +
        "grundgesetz justiz justice court judge richter staatsanwalt " +
        "prosecut polizei police sheriff politiker rücktritt resign impeach " +
        "recall mayor bürgermeister ~minister steuer ~steuer steuern tax " +
        "taxes meinungsfreiheit free_speech grundrecht strafe strafrecht " +
        "~strafen mörder murder parole sentenc accountab city_council " +
        "school_board bundespräsident* misstrauensvotum neuwahlen " +
        "bundesregierung merz regierung ~regierung curfew* audit " +
        "district_attorney clemency wrongful* murdered killed recount veto " +
        "vetoe* demokrac* sprawiedliw* praworząd* ~gesetz_ ~gericht_ " +
        "gerichts* commutation* rechtsradikal* extremist* bürgerbeteilig*" },
    { id: "soziales", icon: "fa-people-roof",
      kat: "Soziale Gerechtigkeit|Soziales|Wohnen|Beruf|Wirtschaft|Wirtschaft & Finanzen|Employment|Social Affairs|Pension|Property Rights|Economic and Monetary Affairs|#Workers_Rights|Altersteilzeit|Arbeitsschutz|Wohnungseigentum|Förderung der ganzjährigen Beschäftigung in der Bauwirtschaft|Financial Services|Industry and Entreprise",
      wort: "sozial ~sozial social armut poverty obdachlos wohnungslos homeless " +
        "rente renten rentner pension miete ~miete mieter ~mieter rent " +
        "tenant landlord evict wohnung ~wohnung wohnen wohnraum housing " +
        "affordable lohn löhne mindestlohn wage wages salary arbeit " +
        "arbeiter arbeitnehmer ~arbeitsplätze worker workers ~labor union " +
        "gewerkschaft bürgergeld hartz grundeinkommen arbeitslos layoff " +
        "entlass jobs kündig insolven minijob ehrenamt trinkgeld inflation " +
        "lebenshaltung grundsicherung wohngeld* rente* ~geldes bezahlung " +
        "~bezahlung 4_tage_woche tariflohn* witwenr* seniorenheim* pensjon* " +
        "praca pracown* hoa tenants evict* apartment* ~bürgergeld lavoro " +
        "trabajador* renten* lohn* 4_tage" },
    { id: "gesundheit", icon: "fa-heart-pulse",
      kat: "Gesundheit|Health|Heilberufe",
      wort: "gesundheit ~gesundheit health healthcare santé salud salute krank " +
        "~krank krankenhaus ~krankenhaus klinik ~klinik klinikum hospital " +
        "pflege pflegekr pflegeheim ~pflege nurse nurses arzt ärzte ~ärzt " +
        "~arzt doctor medizin ~medizin medicine medical medicaid medicare " +
        "medikament ~medikament therap ~therap krebs cancer tumor impf " +
        "vaccin pandemi corona covid psych ~psych mental organspende autis " +
        "adhs adhd me_cfs long_covid diabet insulin demenz alzheimer " +
        "hebamme geburtshilfe notaufnahme rettungsdienst notarzt apotheke " +
        "pharma cannabis drug sucht tabak rauch vape rare disease patient " +
        "insurance krankenkasse pflegeg* pflegek* patienten ~patienten " +
        "hebammen notfall* sanit* zdrow* szpital* verhütung* pflegend*" },
    { id: "bildung", icon: "fa-graduation-cap",
      kat: "Bildung|Bildung & Kinderrechte|Familie|Education|Wissenschaft|Research and Innovation|Juristenausbildung|Berufsbildung|Berufsbildungsgesetz|Förderung der beruflichen Qualifikation|Familienfragen|Familienrecht|Familienleistungsausgleich|Unterhaltsvorschussgesetz|Internal Market - Recognition of qualifications",
      wort: "bildung ~bildung schule schulen schul ~schule ~schulen schüler " +
        "~schüler lehrer ~lehrer lehrkr lehrplan unterricht ~unterricht " +
        "abitur ~abitur noten klausur ~prüfung prüfung school schools " +
        "teacher student students education classroom curriculum graduation " +
        "university college campus professor exam universität ~universität " +
        "uni hochschul ~hochschule studium studier studierend école escuela " +
        "scuola szkoł kita kitas ~kita kinder ~kinder kindergarten " +
        "~kindergarten kind ~kindes child children kids childcare eltern " +
        "~eltern parent familie ~familie family sorgerecht umgangsrecht " +
        "custody jugendamt jugend ~jugend youth spielplatz ~spielplatz " +
        "playground wechselmodell ~klausuren vater väter mütter " +
        "mutterschutz elterngeld* kindergeld* classmate* senior_prom prom " +
        "dress_code homework semester ferien* edukacj* szkol* kinderkrippe* " +
        "student_* iep ieps alleinerzieh*" },
    { id: "verkehr", icon: "fa-train-tram",
      kat: "Verkehr|Mobilität|Bauen|Transport|Urban Development|Straßenverkehrs-Ordnung|Zulassung zum Straßenverkehr|Straßengüterverkehr|Führerscheinwesen|Kraftstoffe für Fahrzeuge|Regional Policy",
      wort: "verkehr ~verkehr tempo tempolimit straße ~straße strasse ~strasse " +
        "straßen autobahn umgehungsstraße parkplatz ~parkplätze parkplätze " +
        "parken parkgebühr anwohnerpark parking bahn ~bahn " +
        "deutschlandticket ticket nahverkehr öpnv bus busse ~bus buslinie " +
        "züge train rail tram straßenbahn fahrrad radweg ~radweg radfahr " +
        "bike cyclist fußgänger ~fußgänger zebrastreifen ampel pedestrian " +
        "crosswalk sidewalk traffic speed stop_sign intersection road roads " +
        "street highway bridge brücke ~brücke tunnel flughafen airport " +
        "führerschein motorrad e_scooter transit transport bebauung " +
        "~bebauung bebauungsplan neubau zoning rezoning rezone construction " +
        "townhomes warehouse development_plan lkw spritpreis benzin baugen* " +
        "gewerbegebiet* parkbeschr* parkverbot* anwohnerp* carsharing* " +
        "car_sharing fahrerlaubnis* trucks truck gehweg* ~gehweg stau staus " +
        "kreuzung* ~kreuzung parkhaus* zufahrt* ortsdurchfahrt* blitzer* " +
        "schallschutz* fluglärm* lärmschutz* subdivision* " +
        "apartments_development zugverbind* zugausfäll* bahnstreck*" },
    { id: "verbraucher", icon: "fa-wheat-awn",
      kat: "Verbraucherschutz|Verbraucher*innen-Schutz|Ernährung|Landwirtschaft|Agriculture|Consumer Rights|Food Safety|Lebens- und Genussmittel|Internal Market|Handel|Trade|Competition|Fishery and Maritime Affairs|Pflanzenbau|Ernährungssicherstellung|Außenhandel|Internal Market - Free movement of goods and services|Gewerberechtliche Vorschriften für den Handel",
      wort: "verbraucher ~verbraucher consumer consommat lebensmittel " +
        "~lebensmittel ernährung food nahrung zucker sugar nutri foodwatch " +
        "bauern landwirt ~landwirt farm farmer farmers agricult agrar " +
        "mercosur ceta gentechnik gmo supermarkt grocery store edeka rewe " +
        "aldi lidl mcdonald restaurant menu recipe flavor snack drink soda " +
        "cola schokolade chocolate milch milk fleisch meat veggie vegan " +
        "mogelpackung pfand preise ~preise prices refund abzocke abo " +
        "subscription warranty rückruf aliment nitrit rolnik* żywno* cibo " +
        "aliments kosmeti* pricing" },
    { id: "kultur", icon: "fa-masks-theater",
      kat: "Kultur|Sport|Medien|Medienpolitik|Culture and Heritage|Information Society and Media|Bibliothekswesen|Flaggen",
      wort: "kultur ~kultur culture cultural theater ~theater theatre museum " +
        "~museum musik ~musik music band concert ~konzert konzert festival " +
        "~festival album song kunst ~kunst künstler artist film ~film filme " +
        "kino movie serie ~serie series season staffel netflix disney " +
        "tv_show fernseh rundfunk ~rundfunk gez zdf ard bbc podcast buch " +
        "bücher ~bibliothek bibliothek library book books denkmal ~denkmal " +
        "historic heritage statue sport ~sport sports fußball ~fußball " +
        "football soccer basketball baseball softball hockey tennis " +
        "pickleball schwimmbad ~schwimmbad freibad ~freibad hallenbad " +
        "~hallenbad pool stadium stadion ~stadion coach team athlet skate " +
        "skatepark bolzplatz game games gaming gamer spiel spiele anime " +
        "manga fan fans rock radio wm olymp fifa verfilm volleyball* opera " +
        "oper trail golf jugendzentrum* statue* turf gym tournament* " +
        "athletic* kirche ~kirche orchest* tanz* konzerth* skateboard* " +
        "festiv* musical* actor* season_2 season_3 arts art_class* " +
        "art_program* artwork* vereinsheim* sportverein* ~sportanlage " +
        "pumptrack*" },
    { id: "gleich", icon: "fa-venus-mars",
      kat: "Feminismus|Frauen*rechte|Queer-Rechte|Rassismus|Antirassismus|Behindertenrechte|Minderheitenschutz|Equal Opportunities and Gender|Disability Issues|#Anti_Racism|Geschlechterspezifische Fragen",
      wort: "frauen ~frauen frau feminis femizid femicid women woman femmes " +
        "mujeres donne girls gender abtreib abortion schwangerschaftsabbr " +
        "sexuali sexual sexism belästig harass vergewaltig rape " +
        "domestic_violence häusliche queer lgbt ~lgbt gay lesbisch lesbian " +
        "trans transgender homophob homosex pride rassis ~rassis racis " +
        "racial antisemit islamophob diskrimin discrimin behinder ~behinder " +
        "disab barrierefrei ~barrierefrei accessib inklusion inclusi " +
        "inklusiv rollstuhl wheelchair gleichstell gleichberecht equal " +
        "equality indigen indigenous minderheit konversionstherap " +
        "gebärdensprach blind gehörlos deaf feminicid* kobiet* lgbtq* " +
        "lgbtiq* ada_ramp special_needs" },
    { id: "digital", icon: "fa-shield-halved",
      kat: "Internet|Datenschutz|Technologie|Soziale Netzwerke",
      wort: "digital ~digital internet online datenschutz ~datenschutz privacy " +
        "überwach ~überwach surveillance flock camera cameras kameras " +
        "chatkontrolle vorratsdaten künstliche_intelligenz ai " +
        "artificial_intelligence algorithm chatgpt openai facebook meta " +
        "instagram tiktok twitter youtube google apple microsoft windows " +
        "whatsapp telegram discord roblox app apps software server website " +
        "social_media cyber hack deepfake smartphone handyverbot breitband " +
        "glasfaser mobilfunk 5g gesichtserkennung facial_recognition " +
        "spyware smart_meter camaras kamer* gesichtserk* altersverif* " +
        "age_verification twitch snapchat big_tech palantir ki tech_giant*" }
  ];
  var THEMA_REGEL = null;
  /* Rahmt jedes Wort mit einem Leerzeichen; Satzzeichen, #, _ und Bindestriche
     werden zu Leerzeichen. So prüft „ wort" den Wortanfang – \b taugt dafür
     nicht, es hält Umlaute für Trennzeichen. */
  function themaNorm(s) {
    return " " + String(s || "").toLowerCase()
      .replace(/[^0-9a-z\u00df-\u024f]+/g, " ") + " ";
  }
  /* Kurze Wörter müssen GANZ stimmen, sonst träfe „war" auf „warum" und „art"
     auf „Arten". */
  function themaRegeln() {
    if (THEMA_REGEL) return THEMA_REGEL;
    THEMA_REGEL = THEMEN.map(function (t) {
      var kat = {};
      t.kat.split("|").forEach(function (k) { kat[k] = 1; });
      return { id: t.id, kat: kat, rx: new RegExp(
        t.wort.split(" ").map(function (w) {
          var ganz = w.length <= 5;
          w = w.replace(/_/g, " ");
          if (w.slice(-1) === "*") { ganz = false; w = w.slice(0, -1); }
          if (w.charAt(0) === "~") return w.slice(1);
          return " " + w + (ganz ? "(?= )" : "");
        }).join("|"), "g") };
    });
    return THEMA_REGEL;
  }
  function themaVon(r) {
    var regeln = themaRegeln(), i;
    var kat = String(r.category || "").replace(/ · Erfolg$/, "");
    if (kat) {
      for (i = 0; i < regeln.length; i++) if (regeln[i].kat[kat]) return regeln[i].id;
      // „Environment - Pollution" gehört zu „Environment".
      var grob = kat.split(" - ")[0];
      for (i = 0; i < regeln.length; i++) if (regeln[i].kat[grob]) return regeln[i].id;
    }
    var titel = themaNorm(r.title);
    var rest = themaNorm((r.tags || []).join(" ") + " " + (r.summary || ""));
    var best = null, bestPunkte = 0;
    for (i = 0; i < regeln.length; i++) {
      var imTitel = (titel.match(regeln[i].rx) || []).length;
      var imRest = Object.keys((rest.match(regeln[i].rx) || [])
        .reduce(function (m, w) { m[w] = 1; return m; }, {})).length;
      var punkte = imTitel * 3 + Math.min(imRest, 5);
      if (punkte > bestPunkte) { best = regeln[i].id; bestPunkte = punkte; }
    }
    return bestPunkte >= 3 ? best : null;   // ein Titelwort oder drei im Text
  }
  /* Einmal je Datenbestand gerechnet. Hängt am ARRAY, nicht am Schlüssel:
     kommen neue Daten, ist es ein neues Array. In Scheiben, weil fast 30.000
     Petitionen am Stück das Telefon sekundenlang einfrieren ließen. */
  function themenIndex(arr) {
    if (arr.pmThemen) return Promise.resolve(arr);
    return new Promise(function (fertig) {
      var idx = [], i = 0;
      (function scheibe() {
        var bis = Date.now() + 25;
        while (i < arr.length && (i % 20 || Date.now() < bis))
          idx.push(themaVon(arr[i++]));
        if (i < arr.length) { setTimeout(scheibe, 0); return; }
        Object.defineProperty(arr, "pmThemen", { value: idx, configurable: true });
        fertig(arr);
      })();
    });
  }
  function themaName(id) { return T("runde.themen." + id, id); }

  // --- Speicher ---
  function rundeLesen(key) {
    try { return JSON.parse(LS.getItem(key)); } catch (e) { return null; }
  }
  function rundeSchreiben(key, wert) {
    /* Voller Speicher darf den Durchgang nicht abbrechen – er geht dann nur
       beim Schließen verloren. */
    try {
      if (wert === null) LS.removeItem(key);
      else LS.setItem(key, JSON.stringify(wert));
    } catch (e) {}
  }
  function rundeZahl(n) {
    n = Math.round(Number(n));
    return n >= 1 ? Math.min(n, RUNDE_ZIEL_MAX) : null;
  }
  function themaGueltig(id) {
    return id === "alle" || THEMEN.some(function (t) { return t.id === id; });
  }
  function rundenHistorie() {
    var a = rundeLesen(RUNDEN_KEY);
    return (Array.isArray(a) ? a : []).filter(function (h) {
      return h && rundeZahl(h.ziel) && themaGueltig(h.thema) &&
        !isNaN(Date.parse(h.ts));
    }).slice(0, RUNDEN_MAX);
  }
  function laufendeRunde() {
    var r = rundeLesen(RUNDE_KEY);
    if (!r || typeof r !== "object" || !rundeZahl(r.ziel) ||
        !themaGueltig(r.thema) || !Array.isArray(r.liste) ||
        isNaN(Date.parse(r.ts))) return null;
    r.ziel = rundeZahl(r.ziel);
    r.liste = r.liste.filter(function (e) {
      return e && typeof e.url === "string" && (e.was === "s" || e.was === "u");
    });
    if (!r.jetzt || typeof r.jetzt.url !== "string") r.jetzt = null;
    r.fertig = !!r.fertig;
    return r;
  }
  function rundeSichern() { rundeSchreiben(RUNDE_KEY, runde.lauf); }
  function rundeAnzahl(lauf, was) {
    return lauf.liste.filter(function (e) { return e.was === was; }).length;
  }
  /* Gehört derselbe Durchgang schon zur Historie (Entscheidung in der Übersicht
     geändert), wird sein Eintrag ersetzt. ts ist die Kennung. */
  function rundeInHistorie(lauf) {
    if (!lauf.liste.length) return;
    var alt = rundenHistorie().filter(function (h) { return h.ts !== lauf.ts; });
    alt.unshift({ ts: lauf.ts, ziel: lauf.ziel, thema: lauf.thema,
                  unterschrieben: rundeAnzahl(lauf, "s"),
                  uebersprungen: rundeAnzahl(lauf, "u") });
    rundeSchreiben(RUNDEN_KEY, alt.slice(0, RUNDEN_MAX));
  }

  // --- Daten ---
  var runde = null;   // offene Ansicht: {schritt, ziel, lauf, geladen, …}

  /* Ohne eigene Auswahl (Einrichtung übersprungen) sind ALLE Plattformen an,
     darunter dreizehn Sprachen. Durch die führt die Runde nicht: dann nur die
     Plattformen in der App-Sprache. Eine eigene Auswahl gilt unverändert. */
  function rundePlattformen() {
    var an = livePlatforms().filter(function (p) { return isEnabled(p.key); });
    if (state.enabled === null) {
      var eigene = an.filter(function (p) {
        return platMainLanguage(p) === state.prefs.lang; });
      if (eigene.length) an = eigene;
    }
    return an.sort(function (a, b) { return (a.online || 0) - (b.online || 0); });
  }
  /* Kleine Bestände zuerst, höchstens drei zugleich: die Themen füllen sich
     sofort, während Change.org (über 40 MB) noch lädt. */
  function rundeLaden() {
    var r = runde, offen = r.plats.filter(function (p) { return !r.geladen[p.key]; });
    r.fehlt = [];
    r.rest = offen.length;
    function naechste() {
      var p = offen.shift();
      if (!p) return;
      loadPlatformData(p.key).then(function (arr) {
        var fremd = landFilter(p.key);
        return themenIndex((Array.isArray(arr) ? arr : []).filter(function (r) {
          return !fremd(r); }));
      }).then(function (arr) { r.geladen[p.key] = arr; }, function () { r.fehlt.push(p.key); }).then(function () {
        r.rest--;
        if (runde !== r) return;      // inzwischen geschlossen
        if (r.nachLaden) r.nachLaden();
        naechste();
      });
    }
    for (var i = 0; i < 3; i++) naechste();
  }

  /* Was gar nicht unterschrieben werden kann, gehört nicht in die Führung:
     Spendenaufrufe, Anmeldungen, Umfragen und bereits gewonnene Petitionen. */
  var KEINE_PETITION =
    /^\*Fundraiser$|\(Spenden\)$|^Anmeldung$|^Umfrage$| · Erfolg$/;
  function rundeKandidat(r) {
    return r.url && !isClosed(r) && (r.status || "online") !== "offline" &&
      !KEINE_PETITION.test(r.category || "") && !fristVorbei(r) &&
      !mzErledigt(r.url) &&
      !(r.related || []).some(function (rel) {
        return rel && rel.rel === "translation" && mzErledigt(rel.url);
      });
  }
  function rundeThemenzahl() {
    var n = { alle: 0 };
    Object.keys(runde.geladen).forEach(function (k) {
      // Je Plattform einmal zählen; rundeMarkieren() verwirft die Zahlen.
      var z = runde.zahlen[k];
      if (!z) {
        var arr = runde.geladen[k];
        z = runde.zahlen[k] = { alle: 0 };
        arr.forEach(function (r, i) {
          if (!rundeKandidat(r)) return;
          z.alle++;
          var t = arr.pmThemen[i];
          if (t) z[t] = (z[t] || 0) + 1;
        });
      }
      Object.keys(z).forEach(function (t) { n[t] = (n[t] || 0) + z[t]; });
    });
    return n;
  }
  function rundeTitelKern(s) { return themaNorm(s).trim(); }

  /* Die nächste Petition: von der Plattform, die in diesem Durchgang am
     seltensten dran war; bei Gleichstand die mit dem stärksten Trend. */
  function rundeNaechste() {
    var lauf = runde.lauf, oft = {}, gesehen = {}, titel = {};
    lauf.liste.forEach(function (e) {
      oft[e.plat] = (oft[e.plat] || 0) + 1;
      gesehen[e.url] = 1; titel[rundeTitelKern(e.titel)] = 1;
    });
    var best = null;
    Object.keys(runde.geladen).forEach(function (k) {
      var arr = runde.geladen[k];
      var idx = lauf.thema === "alle" ? null : arr.pmThemen;
      var top = null, topWert = -1;
      arr.forEach(function (r, i) {
        if (idx && idx[i] !== lauf.thema) return;
        var w = mzTrend(r);
        if (w <= topWert || gesehen[r.url] || !rundeKandidat(r) ||
            titel[rundeTitelKern(r.title)]) return;
        top = r; topWert = w;
      });
      if (!top) return;
      var n = oft[k] || 0;
      if (!best || n < best.n || (n === best.n && topWert > best.wert))
        best = { r: top, plat: k, n: n, wert: topWert };
    });
    return best;
  }
  function rundeSatz(jetzt) {
    var arr = jetzt && runde.geladen[jetzt.plat];
    return arr ? arr.find(function (r) { return r.url === jetzt.url; }) : null;
  }

  // --- Entscheidungen ---
  function rundeMarkieren(e, was) {
    runde.zahlen = {};
    /* toggleSigned schaltet UM – ohne die Abfrage nähme ein zweites Mal die
       Unterschrift wieder zurück. */
    if ((was === "s") !== isSigned(e.url))
      toggleSigned(e.url, { title: e.titel, platform: e.plat,
                            signatures: e.zahl, date: e.datum });
    if ((was !== null) !== isArchived(e.url)) setArchived(e.url, was !== null);
  }
  function rundeEntscheiden(r, plat, was) {
    var e = { url: r.url, plat: plat, titel: txt(r, "title") || "",
              zahl: r.signatures, datum: r.start_date || null, was: was };
    rundeMarkieren(e, was);
    runde.lauf.liste.push(e);
    runde.lauf.jetzt = null;
    if (rundeAnzahl(runde.lauf, "s") >= runde.lauf.ziel) rundeAbschliessen();
    else { rundeSichern(); rundeZeichnen(); }
  }
  function rundeZuruecknehmen() {
    var e = runde.lauf.liste.pop();
    if (!e) return;
    rundeMarkieren(e, null);
    runde.lauf.jetzt = { url: e.url, plat: e.plat };
    runde.lauf.fertig = false;
    rundeSichern(); rundeZeichnen();
  }
  function rundeAbschliessen() {
    runde.lauf.fertig = true; runde.lauf.jetzt = null;
    rundeInHistorie(runde.lauf);
    rundeSichern(); rundeZeichnen();
  }

  // --- Öffnen, Schließen, Zurücktaste ---
  /* Zurücktaste wie in der Ersteinrichtung: GENAU EIN Verlaufseintrag, der
     nach jedem abgefangenen Rückschritt erneuert wird. */
  var rundeEintrag = false, rundeRuecknahme = false;
  function rundeEintragLegen() {
    try { history.pushState({ pmRunde: true }, ""); rundeEintrag = true; }
    catch (e) {}
  }
  function rundeTaste(e) {
    if (e.key === "Escape" && !qboxOffen()) rundeSchliessen();
  }
  function startRunde() {
    if (runde) return;
    var lauf = laufendeRunde();
    runde = { schritt: lauf ? (lauf.fertig ? 4 : 0) : 1, lauf: lauf,
              ziel: lauf ? lauf.ziel : ((rundenHistorie()[0] || {}).ziel || 3),
              plats: rundePlattformen(), geladen: {}, zahlen: {},
              fehlt: [], rest: 0 };
    document.body.classList.add("runde-open");
    var app = document.querySelector(".app");
    if (app) app.setAttribute("inert", "");
    document.addEventListener("keydown", rundeTaste);
    rundeEintragLegen();
    rundeZeichnen();
    rundeLaden();
  }
  /* ohneListe: die Ansicht darunter wechselt gleich selbst (Sprung zu einer
     ähnlichen Petition). */
  function rundeSchliessen(ohneListe) {
    if (!runde) return;
    /* Aus der Übersicht heraus ist der Durchgang erledigt; sonst bleibt er
       gespeichert und die Startseite bietet „Weitermachen" an. */
    if (runde.lauf && runde.lauf.fertig) rundeSchreiben(RUNDE_KEY, null);
    runde = null;
    var ov = document.getElementById("runde");
    if (ov) ov.remove();
    document.body.classList.remove("runde-open");
    var app = document.querySelector(".app");
    if (app) app.removeAttribute("inert");
    document.removeEventListener("keydown", rundeTaste);
    if (ohneListe === true) {
      /* history.back() liefe erst NACH dem Eintrag der neuen Ansicht und nähme
         den statt unseres weg. Also überschreibt die neue Ansicht unseren. */
      navErsetzen = rundeEintrag; rundeEintrag = false;
      return;
    }
    if (rundeEintrag) {
      rundeEintrag = false; rundeRuecknahme = true;
      try { history.back(); } catch (e) { rundeRuecknahme = false; }
    }
    goHome();
    var knopf = document.getElementById("rundestart");
    if (knopf) knopf.focus({ preventScroll: true });
  }
  /* Liefert true, wenn der Rückschritt der Runde galt (siehe popstate). */
  function rundeZurueck() {
    if (rundeRuecknahme) { rundeRuecknahme = false; return true; }
    if (!runde) return false;
    rundeEintrag = false;
    if (qboxOffen()) { qboxZu(); rundeEintragLegen(); return true; }
    if (!rundeSchrittZurueck()) { rundeSchliessen(); return true; }
    rundeEintragLegen();
    return true;
  }
  /* Eine getroffene Entscheidung nimmt die Zurücktaste NICHT zurück – das wäre
     eine Datenänderung aus Versehen. Dafür gibt es den eigenen Knopf. */
  function rundeSchrittZurueck() {
    if (runde.schritt === 2) { runde.schritt = 1; rundeZeichnen(); return true; }
    if (runde.schritt === 3 && !runde.lauf.liste.length) {
      rundeSchreiben(RUNDE_KEY, null);
      runde.lauf = null; runde.schritt = 2; rundeZeichnen(); return true;
    }
    return false;
  }

  function rundeStarten(thema) {
    runde.lauf = { v: 1, ts: new Date().toISOString(), ziel: runde.ziel,
                   thema: thema, liste: [], jetzt: null, fertig: false };
    runde.schritt = 3;
    rundeSichern(); rundeZeichnen();
  }

  // --- Ansicht ---
  function rundeZeichnen() {
    var alt = document.getElementById("runde");
    if (alt) alt.remove();
    runde.nachLaden = null;
    if (runde.lauf && runde.lauf.fertig) runde.schritt = 4;
    var s = runde.schritt;
    var ov = el('<div class="runde" id="runde" role="dialog" aria-modal="true" ' +
      'aria-labelledby="runde-t"><div class="runde__top"><div class="runde__w">' +
      '<button class="runde__ic" type="button" data-r="zurueck" aria-label="' +
        esc(T("runde.back")) + '"><i class="fa-solid fa-arrow-left" ' +
        'aria-hidden="true"></i></button>' +
      '<span class="runde__step"></span>' +
      '<button class="runde__ic" type="button" data-r="zu" aria-label="' +
        esc(T("runde.close")) + '"><i class="fa-solid fa-xmark" ' +
        'aria-hidden="true"></i></button></div></div>' +
      '<div class="runde__main"><div class="runde__w"></div></div>' +
      '<div class="runde__foot"><div class="runde__w"></div></div></div>');
    var main = ov.querySelector(".runde__main .runde__w");
    var foot = ov.querySelector(".runde__foot .runde__w");
    var zur = ov.querySelector('[data-r="zurueck"]');
    ov.querySelector('[data-r="zu"]').addEventListener("click", function () {
      rundeSchliessen(); });
    zur.addEventListener("click", rundeSchrittZurueck);
    if (!(s === 2 || (s === 3 && !runde.lauf.liste.length)))
      zur.style.visibility = "hidden";
    ov.querySelector(".runde__step").textContent = s >= 1 && s <= 3
      ? fill(T("runde.stepOf"), { n: s, total: 3 }) : T("runde.name");
    [rundeFrage, rundeSchritt1, rundeSchritt2, rundeSchritt3, rundeUebersicht][s](
      main, foot, ov);
    if (!foot.children.length) ov.querySelector(".runde__foot").remove();
    /* Die Knöpfe stehen in jedem Schritt an derselben Stelle: ein Doppeltipp
       träfe sonst gleich die nächste Petition und archivierte sie ungesehen.
       Tastatur (detail 0) ist nicht betroffen, dort wandert der Fokus. */
    var seit = Date.now();
    ov.addEventListener("click", function (e) {
      if (!e.detail || Date.now() - seit > 400) return;
      e.stopPropagation(); e.preventDefault();
    }, true);
    document.body.appendChild(ov);
    // Vorlesen und Tastatur beginnen bei der Überschrift des Schritts.
    var h = ov.querySelector("#runde-t");
    if (h) { h.tabIndex = -1; h.focus({ preventScroll: true }); }
  }
  function rundeTitel(t, sub) {
    return el('<div class="runde__kopf"><h1 class="runde__t" id="runde-t">' +
      esc(t) + "</h1>" + (sub ? '<p class="runde__s">' + esc(sub) + "</p>" : "") +
      "</div>");
  }
  function rundeKnopf(label, art, icon, klick, hinweis) {
    var b = el('<button class="runde__btn runde__btn--' + art + '" type="button">' +
      '<span class="runde__btnt">' + (icon ? '<i class="fa-solid ' + icon +
      '" aria-hidden="true"></i> ' : "") + esc(label) + "</span>" +
      (hinweis ? '<span class="runde__btns">' + esc(hinweis) + "</span>" : "") +
      "</button>");
    b.addEventListener("click", klick);
    return b;
  }
  function rundeStandText(lauf) {
    return fill(T("runde.progress"),
      { n: rundeAnzahl(lauf, "s"), ziel: lauf.ziel });
  }

  // 0 – es gibt einen offenen Durchgang
  function rundeFrage(main, foot) {
    var l = runde.lauf;
    main.appendChild(rundeTitel(T("runde.resumeTitle"),
      fill(T("runde.resumeText"), { datum: rundeDatum(l.ts),
        thema: themaName(l.thema), stand: rundeStandText(l) })));
    foot.appendChild(rundeKnopf(T("runde.resume"), "ja", "fa-play", function () {
      runde.schritt = 3; rundeZeichnen(); }));
    foot.appendChild(rundeKnopf(T("runde.restart"), "nein", null, function () {
      rundeInHistorie(l);
      rundeSchreiben(RUNDE_KEY, null);
      runde.lauf = null; runde.schritt = 1; rundeZeichnen();
    }));
  }
  /* Ortszeit, nicht die ersten zehn Zeichen des ISO-Stempels: der steht in UTC,
     abends in Amerika wäre das schon der nächste Tag. */
  function rundeDatum(ts) {
    var d = new Date(ts), p = function (n) { return (n < 10 ? "0" : "") + n; };
    return fmtDate(d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate()));
  }
  function rundeHistorieListe(main, zeile, waehlen) {
    var h = rundenHistorie();
    if (!h.length) return;
    main.appendChild(el('<h2 class="runde__h2"><i class="fa-solid ' +
      'fa-clock-rotate-left" aria-hidden="true"></i> ' +
      esc(T("runde.history")) + "</h2>"));
    var ul = el('<ul class="runde__hist"></ul>');
    h.forEach(function (e) {
      var li = el('<li><button class="runde__row" type="button">' +
        '<span class="runde__rowd">' + esc(rundeDatum(e.ts)) + "</span>" +
        '<span class="runde__rowt">' + esc(zeile(e)) + "</span>" +
        '<i class="fa-solid fa-chevron-right" aria-hidden="true"></i>' +
        "</button></li>");
      li.firstChild.addEventListener("click", function () { waehlen(e); });
      ul.appendChild(li);
    });
    main.appendChild(ul);
  }

  // 1 – Wie viele?
  function rundeSchritt1(main, foot) {
    main.appendChild(rundeTitel(T("runde.countTitle"), T("runde.countText")));
    var box = el('<div class="runde__zahl" role="group" aria-label="' +
      esc(T("runde.countLabel")) + '">' +
      '<button class="runde__ic runde__pm" type="button" aria-label="' +
        esc(T("runde.less")) + '"><i class="fa-solid fa-minus" ' +
        'aria-hidden="true"></i></button>' +
      '<output class="runde__n" aria-live="polite"></output>' +
      '<button class="runde__ic runde__pm" type="button" aria-label="' +
        esc(T("runde.more")) + '"><i class="fa-solid fa-plus" ' +
        'aria-hidden="true"></i></button></div>');
    var chips = el('<div class="runde__chips"></div>');
    function setze(n) {
      runde.ziel = Math.max(1, Math.min(RUNDE_ZIEL_MAX, n));
      box.querySelector(".runde__n").textContent = runde.ziel;
      box.firstChild.disabled = runde.ziel <= 1;
      box.lastChild.disabled = runde.ziel >= RUNDE_ZIEL_MAX;
      Array.prototype.forEach.call(chips.children, function (c) {
        var an = Number(c.textContent) === runde.ziel;
        c.classList.toggle("on", an);
        c.setAttribute("aria-pressed", an ? "true" : "false");
      });
    }
    box.firstChild.addEventListener("click", function () { setze(runde.ziel - 1); });
    box.lastChild.addEventListener("click", function () { setze(runde.ziel + 1); });
    [1, 3, 5, 10].forEach(function (n) {
      var c = el('<button class="runde__chip" type="button">' + n + "</button>");
      c.addEventListener("click", function () { setze(n); });
      chips.appendChild(c);
    });
    main.appendChild(box); main.appendChild(chips);
    setze(runde.ziel);
    function weiter() { runde.schritt = 2; rundeZeichnen(); }
    rundeHistorieListe(main, function (e) {
      return e.ziel === 1 ? T("runde.histCountOne")
        : fill(T("runde.histCount"), { n: e.ziel });
    }, function (e) { setze(rundeZahl(e.ziel)); weiter(); });
    foot.appendChild(rundeKnopf(T("runde.next"), "ja", null, weiter));
  }

  // 2 – Welches Thema?
  function rundeSchritt2(main) {
    main.appendChild(rundeTitel(T("runde.topicTitle"), T("runde.topicText")));
    var lade = el('<div class="runde__lade" role="status"></div>');
    var grid = el('<div class="runde__themen"></div>');
    var knoepfe = {};
    [{ id: "alle", icon: "fa-layer-group" }].concat(THEMEN).forEach(function (t) {
      var b = el('<button class="runde__thema" type="button">' +
        '<i class="fa-solid ' + t.icon + '" aria-hidden="true"></i>' +
        '<span class="runde__themat">' + esc(themaName(t.id)) + "</span>" +
        '<span class="runde__theman"></span></button>');
      b.addEventListener("click", function () { rundeStarten(t.id); });
      knoepfe[t.id] = b; grid.appendChild(b);
    });
    main.appendChild(lade); main.appendChild(grid);
    /* Leere Themen verschwinden erst, wenn alles geladen ist – sonst spränge
       das Raster bei jeder eintreffenden Plattform. */
    function zahlen() {
      var n = rundeThemenzahl(), fertig = !runde.rest;
      Object.keys(knoepfe).forEach(function (id) {
        var z = n[id] || 0;
        knoepfe[id].querySelector(".runde__theman").textContent =
          (z || fertig) ? nf.format(z) : "…";
        knoepfe[id].hidden = fertig && !z;
      });
      rundeLadezeile(lade, fertig && !n.alle);
    }
    runde.nachLaden = zahlen;
    zahlen();
    rundeHistorieListe(main, function (e) { return themaName(e.thema); },
      function (e) { rundeStarten(e.thema); });
  }
  function rundeLadezeile(box, leer) {
    box.innerHTML = "";
    var ges = runde.plats.length;
    if (runde.rest) {
      box.appendChild(el('<span><i class="fa-solid fa-spinner fa-spin" ' +
        'aria-hidden="true"></i> ' + esc(fill(T("runde.loading"),
        { n: ges - runde.rest, total: ges })) + "</span>"));
      return;
    }
    if (runde.fehlt.length) {
      box.appendChild(el("<span>" + esc(
        fill(T(runde.fehlt.length === ges ? "runde.loadNone" : "runde.loadSome"),
          { namen: runde.fehlt.map(platformName).join(", ") })) + "</span>"));
      var b = el('<button class="runde__mini" type="button">' +
        esc(T("runde.retry")) + "</button>");
      b.addEventListener("click", function () {
        rundeLaden(); if (runde.nachLaden) runde.nachLaden(); });
      box.appendChild(b);
    } else if (leer) {
      box.appendChild(el("<span>" + esc(T("runde.emptyAll")) + "</span>"));
    }
  }

  // 3 – eine Petition nach der anderen
  function rundeSchritt3(main, foot, ov) {
    var lauf = runde.lauf, r = null, plat = null;
    var uebers = rundeAnzahl(lauf, "u");
    var leiste = el('<div class="runde__stand"><div class="runde__bar" ' +
      'role="progressbar" aria-valuemin="0" aria-valuemax="' + lauf.ziel +
      '" aria-valuenow="' + rundeAnzahl(lauf, "s") + '" aria-label="' +
      esc(rundeStandText(lauf)) + '"><span style="width:' +
      Math.round(100 * rundeAnzahl(lauf, "s") / lauf.ziel) + '%"></span></div>' +
      '<div class="runde__standz"><span>' + esc(rundeStandText(lauf)) +
      (uebers ? " · " + esc(fill(T("runde.skippedN"), { n: uebers })) : "") +
      "</span></div></div>");
    var zeile = leiste.querySelector(".runde__standz");
    function mini(label, icon, klick) {
      var b = el('<button class="runde__mini" type="button"><i class="fa-solid ' +
        icon + '" aria-hidden="true"></i> ' + esc(label) + "</button>");
      b.addEventListener("click", klick); zeile.appendChild(b);
    }
    if (lauf.liste.length) {
      mini(T("runde.undo"), "fa-rotate-left", rundeZuruecknehmen);
      mini(T("runde.stop"), "fa-flag-checkered", rundeAbschliessen);
    }
    main.appendChild(leiste);

    /* Die angefangene Petition bleibt stehen, auch nach einem Neustart. Ist sie
       inzwischen woanders markiert worden, geht es mit der nächsten weiter. */
    if (lauf.jetzt) {
      r = rundeSatz(lauf.jetzt); plat = lauf.jetzt.plat;
      if (r && mzErledigt(r.url)) { r = null; lauf.jetzt = null; }
      if (!r && lauf.jetzt && runde.rest && !runde.geladen[plat]) {
        rundeWarten(main, function () { return !!runde.geladen[plat]; });
        return;
      }
    }
    if (!r) {
      var n = rundeNaechste();
      if (n) {
        r = n.r; plat = n.plat;
        lauf.jetzt = { url: r.url, plat: plat };
        rundeSichern();
      }
    }
    if (!r && runde.rest) { rundeWarten(main, rundeNaechste); return; }
    if (!r) { rundeLeer(main, foot); return; }

    main.appendChild(el('<h1 class="runde__nr" id="runde-t">' +
      esc(fill(T("runde.petitionN"), { n: lauf.liste.length + 1 })) +
      ' <span>' + esc(platformName(plat)) + "</span></h1>"));
    /* Dieselbe Karte wie in der Liste, aufgeklappt und ohne Wischen: die
       Entscheidung fällt hier über die beiden Knöpfe. */
    main.appendChild(petCard(r, { runde: true, redraw: function () {} }, plat));
    foot.appendChild(rundeKnopf(T("runde.signed"), "ja", "fa-circle-check",
      function () { rundeEntscheiden(r, plat, "s"); }, T("runde.signedHint")));
    foot.appendChild(rundeKnopf(T("runde.skip"), "nein", null,
      function () { rundeEntscheiden(r, plat, "u"); }));
  }
  function rundeWarten(main, bereit) {
    main.appendChild(rundeTitel(T("runde.waitTitle")));
    var lade = el('<div class="runde__lade" role="status"></div>');
    main.appendChild(lade);
    rundeLadezeile(lade);
    runde.nachLaden = function () {
      if (bereit() || !runde.rest) rundeZeichnen(); else rundeLadezeile(lade);
    };
  }
  function rundeLeer(main, foot) {
    var lauf = runde.lauf;
    main.appendChild(rundeTitel(T("runde.noneTitle"),
      T(lauf.thema === "alle" ? "runde.noneAll" : "runde.noneTopic")));
    var lade = el('<div class="runde__lade" role="status"></div>');
    main.appendChild(lade);
    rundeLadezeile(lade);
    runde.nachLaden = rundeZeichnen;      // „Erneut versuchen" hatte Erfolg
    if (lauf.thema !== "alle")
      foot.appendChild(rundeKnopf(T("runde.widen"), "ja", "fa-layer-group",
        function () { lauf.thema = "alle"; rundeSichern(); rundeZeichnen(); }));
    if (lauf.liste.length)
      foot.appendChild(rundeKnopf(T("runde.toSummary"),
        lauf.thema === "alle" ? "ja" : "nein", null, rundeAbschliessen));
  }

  // 4 – Übersicht
  function rundeUebersicht(main, foot) {
    var lauf = runde.lauf;
    function kopf() {
      var s = rundeAnzahl(lauf, "s"), u = rundeAnzahl(lauf, "u");
      return fill(T("runde.summaryText"), { s: s, u: u, thema: themaName(lauf.thema) });
    }
    main.appendChild(rundeTitel(T("runde.summaryTitle"), kopf()));
    var ul = el('<ul class="runde__liste"></ul>');
    lauf.liste.forEach(function (e) {
      var li = el('<li class="runde__erg"><span class="runde__ergi" ' +
        'aria-hidden="true"></span><span class="runde__ergb">' +
        '<a class="runde__ergt" href="' + esc(sichereUrl(e.url)) +
        '" target="_blank" rel="noopener">' +
        esc(e.titel || T("petition.noTitle")) + "</a>" +
        '<span class="runde__ergs"></span></span>' +
        '<button class="runde__mini" type="button"></button></li>');
      function male() {
        var ja = e.was === "s";
        li.classList.toggle("ist-ja", ja);
        li.firstChild.innerHTML = '<i class="fa-solid ' +
          (ja ? "fa-circle-check" : "fa-forward") + '"></i>';
        li.querySelector(".runde__ergs").textContent =
          T(ja ? "runde.wasSigned" : "runde.wasSkipped") + " · " +
          platformName(e.plat);
        var b = li.lastChild;
        b.textContent = T("runde.change");
        b.setAttribute("aria-label", fill(
          T(ja ? "runde.changeToSkip" : "runde.changeToSigned"),
          { titel: e.titel }));
      }
      li.lastChild.addEventListener("click", function () {
        e.was = e.was === "s" ? "u" : "s";
        rundeMarkieren(e, e.was);
        rundeInHistorie(lauf); rundeSichern(); male();
        main.querySelector(".runde__s").textContent = kopf();
      });
      male(); ul.appendChild(li);
    });
    main.appendChild(ul);
    main.appendChild(el('<p class="runde__fuss">' +
      esc(T("runde.summaryHint")) + "</p>"));
    foot.appendChild(rundeKnopf(T("runde.done"), "ja", null, function () {
      rundeSchliessen(); }));
  }

  /* Knopf ganz oben auf der Startseite. */
  function rundeStartknopf() {
    var l = laufendeRunde();
    var offen = l && !l.fertig;
    var b = el('<button class="rundestart" id="rundestart" type="button">' +
      '<i class="fa-solid fa-signature rundestart__i" aria-hidden="true"></i>' +
      '<span class="rundestart__b"><span class="rundestart__t">' +
      esc(T(offen ? "runde.startResume" : "runde.start")) + "</span>" +
      '<span class="rundestart__s">' +
      esc(offen ? rundeStandText(l) : T("runde.startHint")) + "</span></span>" +
      '<i class="fa-solid fa-chevron-right" aria-hidden="true"></i></button>');
    b.addEventListener("click", startRunde);
    return b;
  }

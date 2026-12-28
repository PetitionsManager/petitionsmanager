#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Alle HTML-Seiten, die Python erzeugt: Listenseite je Plattform, Dashboard,
Ablaufschema, Platzhalterseiten.

Bis 28.12.2026 Teil von petitions_core.py. Der Kern weiß nichts von dieser
Datei; hier wird alles Gemeinsame ausdrücklich über `core.` geholt.
"""
from __future__ import annotations

import datetime as _dt
import json
import re
from pathlib import Path

import petitions_core as core
from plattform_regeln import LOKALE_PFLEGE, LOKALE_PFLEGE_MAX_TAGE

# ----------------------------------------------------------------------------
# HTML: Listen-Seite (sortier-/filterbare Tabelle) — für jede Live-Plattform
# ----------------------------------------------------------------------------
def _img_tag(url, cls: str) -> str:
    if not url:
        return f'<span class="{cls} ph" aria-hidden="true"></span>'
    return (f'<img class="{cls}" src="{core._esc(url)}" alt="" loading="lazy" '
            f'onerror="this.classList.add(\'broken\')">')


def _desc_html(text) -> str:
    if not text:
        return '<p class="muted">—</p>'
    s = str(text)
    if "<" in s and ">" in s:
        return s
    parts = [p.strip() for p in s.split("\n\n") if p.strip()]
    return "".join(f"<p>{core._esc(p)}</p>" for p in parts) or '<p class="muted">—</p>'


def _veroeffentlichte_daten(platform: core.Platform) -> dict[str, dict]:
    """Was publish.py zuletzt für die App ausgeliefert hat, nach Adresse.

    Nur für zwei Dinge, die es NUR dort gibt: die vorberechnete Verwandtschaft
    („Gleiche / Ähnliche Petitionen" in der App) und die nachgerechneten
    Schlagwörter. Beides entsteht plattformübergreifend beim Export, nicht beim
    Scrapen — die Listenseite kann es also nicht selbst berechnen, ohne alle elf
    Bestände zu laden.

    ⚠️ Der Stand ist der des LETZTEN publish-Laufs: im CI schreibt monitor.py
    die Listen, bevor publish.py läuft. Für frisch entdeckte Petitionen fehlt
    die Verwandtschaft also einen Lauf lang. Fehlt die Datei ganz (frischer
    Klon, publish nie gelaufen), bleiben die Abschnitte einfach weg."""
    datei = Path("webapp/data") / f"{platform.key}.json"
    if not datei.exists():
        return {}
    try:
        daten = json.loads(datei.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        core.log(f"{datei} nicht lesbar – Verwandtschaft bleibt auf der Liste leer.")
        return {}
    saetze = {str(e.get("url")): e for e in daten
              if isinstance(e, dict) and e.get("url")}
    # Die Verwandtschaft liegt in eigenen Paketen (publish.write_similar).
    for paket in datei.parent.glob(f"{platform.key}.s[0-9]*.json"):
        try:
            for url, verwandt in json.loads(
                    paket.read_text(encoding="utf-8")).items():
                if url in saetze:
                    saetze[url]["related"] = verwandt
        except (ValueError, OSError, AttributeError):
            core.log(f"{paket} nicht lesbar – Verwandtschaft fehlt teilweise.")
    return saetze


def _kategorie_zelle(kategorie: str | None) -> str:
    """Die Kategorie als Knopf statt als totem Etikett.

    In der App filtert ein Klick auf die Kategorie plattformweit; in der Liste
    war dieselbe Angabe eine reine Beschriftung, obwohl die Auswahlliste
    darüber genau diesen Filter schon kann. Gleiche Angabe, gleiche Geste."""
    if not kategorie:
        return "—"
    return (f'<button type="button" class="pill catchip" '
            f'data-cat="{core._esc(kategorie)}">{core._esc(kategorie)}</button>')


def _detail_panel(slug: str, r: dict, ausgeliefert: dict | None = None) -> str:
    img = _img_tag(r.get("image_url"), "detail-pic")
    summary = core._esc(r.get("summary") or "—")
    recipient = core._esc(r.get("recipient") or "—")
    full = _desc_html(r.get("description_full"))

    ms = r.get("milestones") or []
    ms_html = "".join(
        f'<li><b>{core._fmt_int(m.get("threshold"))}</b> · '
        f'<span class="mono">{core._fmt_dt(m.get("timestamp"))}</span></li>' for m in ms
    ) or '<li class="muted">—</li>'

    up = r.get("updates") or []
    up_html = "".join(
        f'<li><span class="mono">{core._fmt_dt(u.get("timestamp"))}</span> '
        f'{core._esc(u.get("text"))}</li>' for u in up
    ) or '<li class="muted">—</li>'

    hist = r.get("signatures_history") or []
    hist_html = "".join(
        f'<li><span class="mono">{core._fmt_dt(h.get("checked_at"))}</span> · '
        f'{core._fmt_int(h.get("count"))}</li>' for h in hist
    ) or '<li class="muted">—</li>'

    # Schlagwörter. Im Store stehen sie nur, wenn der Scraper sie beim Anlegen
    # erzeugt hat (bei WeMove 53 von 261, bei innn.it gar keine) — publish.py
    # rechnet sie beim Export nach. Dieselbe Rückfallebene hier, sonst zeigte
    # die Liste weniger als die App aus denselben Daten macht.
    tags = r.get("tags") or core.make_tags(r)
    tag_html = "".join(
        f'<button type="button" class="tagchip" data-tag="{core._esc(t)}">'
        f'{core._esc(t)}</button>' for t in tags[:10])
    tag_block = (f'<div class="field">'
                 f'{core._zs("Schlagwörter", "Tags", tag="h4")}'
                 f'<div class="tagrow">{tag_html}</div></div>') if tags else ""

    # „Gleiche / Ähnliche Petitionen" — in der App der Fuß jeder Petition.
    # Die Liste zeigt dasselbe, sofern publish.py schon einmal gelaufen ist.
    verwandt = ((ausgeliefert or {}).get(r.get("url") or "") or {}).get("related") or []
    verw_html = "".join(
        f'<li><a href="{core._esc(v.get("url"))}" target="_blank" rel="noopener">'
        f'{core._esc(v.get("title") or v.get("url"))}</a></li>'
        for v in verwandt[:8] if v.get("url"))
    verw_block = (f'<div class="field">'
                  f'{core._zs("Gleiche / Ähnliche Petitionen", "Same / similar petitions", tag="h4")}'
                  f'<ul class="verwandt">{verw_html}</ul></div>') if verw_html else ""

    pid = r.get("petition_id")
    url = r.get("url") or ""
    caturl = r.get("category_url") or ""
    meta = [
        ("slug", core._esc(slug)),
        ("ID", core._esc(pid) if pid is not None else "—"),
        ("URL", f'<a href="{core._esc(url)}" target="_blank" rel="noopener">{core._esc(url)}</a>'
                if url else "—"),
        (core._zs("Kategorie", "Category"), f'<a href="{core._esc(caturl)}" target="_blank" rel="noopener">'
                      f'{core._esc(r.get("category") or caturl)}</a>' if caturl
                      else core._esc(r.get("category") or "—")),
    ]
    if r.get("goal"):
        meta.append((core._zs("Ziel", "Goal"), core._fmt_int(r.get("goal"))))
    # Frist und Art zeigt die App, die Liste bisher nicht. „Beendet" stand hier
    # nur als Abzeichen, ohne das Datum dazu.
    if r.get("deadline"):
        meta.append((core._zs("Frist", "Deadline"), core._fmt_date(r.get("deadline"))))
    if r.get("kind"):
        meta.append((core._zs("Art", "Kind"), core._esc(r.get("kind"))))
    meta += [
        (core._zs("Erstmals erfasst", "First seen"), core._fmt_dt(r.get("first_seen"))),
        (core._zs("Zuletzt online", "Last online"), core._fmt_dt(r.get("last_seen"))),
        (core._zs("Zuletzt geprüft", "Last checked"), core._fmt_dt(r.get("last_checked"))),
        (core._zs("Offline seit", "Offline since"), core._fmt_dt(r.get("offline_since"))
                          if r.get("offline_since") else "—"),
    ]
    meta_html = "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in meta)

    return (
        '<div class="detail-panel">'
        f'<div class="detail-img">{img}</div>'
        '<div class="detail-body">'
        f'<div class="field">{core._zs("Kurzbeschreibung", "Summary", tag="h4")}'
        f'<p>{summary}</p></div>'
        f'<div class="field">{core._zs("Adressat", "Addressed to", tag="h4")}'
        f'<p>{recipient}</p></div>'
        f'{tag_block}'
        f'<details class="fulltext">'
        f'{core._zs("Komplette Beschreibung", "Full description", tag="summary")}'
        f'<div class="ft-body">{full}</div></details>'
        '<div class="lists">'
        f'<div>{core._zs("Meilensteine", "Milestones", tag="h4")}<ul>{ms_html}</ul></div>'
        f'<div>{core._zs("Neuigkeiten", "Updates", tag="h4")}<ul>{up_html}</ul></div>'
        f'<div>{core._zs("Unterschriften-Verlauf", "Signature history", tag="h4")}'
        f'<ul>{hist_html}</ul></div>'
        '</div>'
        f'{verw_block}'
        f'<dl class="kv">{meta_html}</dl>'
        '</div>'
        '</div>'
    )


def build_list_html(store: dict, platform: core.Platform) -> str:
    ausgeliefert = _veroeffentlichte_daten(platform)
    rows = []
    online = offline = 0
    cols = 9

    meta = core.load_meta(platform.data_file)
    new_petitions = meta.get("new_petitions_last_run", [])
    new_categories = meta.get("new_categories_last_run", [])
    notes = []
    if new_petitions:
        notes.append(core._zs(f"+{len(new_petitions)} neue Petition(en) im letzten Lauf",
                         f"+{len(new_petitions)} new petition(s) in the last run"))
    if new_categories:
        katliste = ", ".join(new_categories)
        notes.append(core._zs(f"+{len(new_categories)} neue Kategorie(n): {katliste}",
                         f"+{len(new_categories)} new categor"
                         f"{'y' if len(new_categories) == 1 else 'ies'}: {katliste}"))
    new_note = (f'<p class="sub new-note">{" · ".join(notes)}</p>'
               if notes else "")

    cat_names = sorted({r["category"] for r in store.values() if r.get("category")})
    cat_options = "\n".join(
        f'      <option value="{core._esc(c.lower())}">{core._esc(c)}</option>' for c in cat_names)

    for slug, r in sorted(store.items(),
                          key=lambda kv: kv[1].get("signatures") or -1,
                          reverse=True):
        status = r.get("status", "online")
        if status == "online":
            online += 1
        else:
            offline += 1
        sig = r.get("signatures")
        # "closed" = nicht mehr unterschreibbar (Frist abgelaufen/archiviert).
        # Das ist etwas anderes als "offline" (Seite nicht mehr erreichbar),
        # deshalb eine eigene Kennzeichnung statt eines dritten status-Wertes.
        closed = bool(r.get("closed")) and status == "online"
        rows.append(
            f'<tr class="main" data-slug="{core._esc(slug)}" data-status="{status}" '
            f'data-closed="{"1" if closed else ""}" '
            f'data-title="{core._esc((r.get("title") or "").lower())}" '
            f'data-starter="{core._esc((r.get("started_by") or "").lower())}" '
            f'data-category="{core._esc((r.get("category") or "").lower())}" '
            f'data-tags="{core._esc(" ".join(r.get("tags") or core.make_tags(r)).lower())}" '
            f'data-signatures="{sig if isinstance(sig, int) else -1}" '
            f'data-start="{core._esc(r.get("start_date") or "")}" '
            f'data-checked="{core._esc(r.get("last_checked") or "")}">'
            f'<td class="c-toggle"><button class="toggle" type="button" '
            f'aria-expanded="false" aria-label="Details">'
            f'<span class="chev">›</span></button></td>'
            f'<td class="c-thumb">{_img_tag(r.get("image_url"), "thumb")}</td>'
            f'<td class="c-status"><span class="badge '
            f'{"closed" if closed else status}">'
            f'<span class="dot"></span>'
            + (core._zs("Beendet", "Ended") if closed
               else core._zs("Online", "Online") if status == "online"
               else core._zs("Offline", "Offline")) +
            f'</span></td>'
            f'<td class="c-title"><a href="{core._esc(r.get("url"))}" target="_blank" '
            f'rel="noopener">{core._esc(r.get("title") or slug)}</a>'
            f'<div class="recipient">{core._esc(r.get("recipient") or "")}</div></td>'
            f'<td>{core._esc(r.get("started_by") or "—")}</td>'
            f'<td>{_kategorie_zelle(r.get("category"))}</td>'
            f'<td class="num">{core._fmt_int(sig)}</td>'
            f'<td class="mono">{core._fmt_date(r.get("start_date"))}</td>'
            f'<td class="mono">{core._fmt_dt(r.get("last_checked"))}</td>'
            f'</tr>'
            f'<tr class="detail"><td colspan="{cols}">'
            f'{_detail_panel(slug, r, ausgeliefert)}</td></tr>'
        )

    tmpl = _LIST_TEMPLATE
    tmpl = tmpl.replace("{{KEY}}", core._esc(platform.key))
    tmpl = tmpl.replace("{{NAME}}", core._esc(platform.name))
    # Die Rubrikzeile beschreibt die Plattform („Avaaz · Bürgerpetitionen &
    # Kampagnen (deutsch)") und ist damit deutscher Text, kein Eigenname.
    # Sie liegt in der Plattformdefinition; sobald dort ein Feld `eyebrow_en`
    # auftaucht, nimmt die Liste es von selbst — wie bei name_en und
    # openness_note_en. Bis dahin steht in beiden Sprachen dasselbe.
    eb = platform.eyebrow or platform.name
    tmpl = tmpl.replace("{{EYEBROW}}",
                        core._zs(eb, getattr(platform, "eyebrow_en", "") or eb))
    tmpl = tmpl.replace("{{GENERATED}}", core._esc(core.now_iso()))
    # Die Filter "Laufend"/"Beendet" nur zeigen, wo es überhaupt beendete
    # Einträge gibt (bisher nur Bundestag) – sonst bliebe die Leiste leer.
    n_closed = sum(1 for r in store.values()
                   if isinstance(r, dict) and r.get("closed"))
    tmpl = tmpl.replace("{{CLOSEDFILTERS}}",
                        ('<button data-f="running" aria-pressed="false">'
                         + core._zs("Laufend", "Running") + '</button>'
                         '<button data-f="closed" aria-pressed="false">'
                         + core._zs("Beendet", "Ended") + '</button>')
                        if n_closed else "")
    tmpl = tmpl.replace("{{TOTAL}}", str(len(store)))
    tmpl = tmpl.replace("{{ONLINE}}", str(online))
    tmpl = tmpl.replace("{{OFFLINE}}", str(offline))
    tmpl = tmpl.replace("{{NEW}}", str(len(new_petitions)))
    tmpl = tmpl.replace("{{NEW_NOTE}}", new_note)
    tmpl = tmpl.replace("{{CAT_OPTIONS}}", cat_options)
    tmpl = tmpl.replace("{{ROWS}}", "\n".join(rows) or
                        f'<tr><td colspan="{cols}" class="empty">'
                        + core._zs("Noch keine Daten – erst scrapen.",
                              "No data yet – scrape first.") + '</td></tr>')
    tmpl = tmpl.replace("{{TOTOP}}", _TOTOP)
    tmpl = _i18n_einsetzen(tmpl)
    for platzhalter, inhalt in _LIST_I18N_BLOECKE.items():
        tmpl = tmpl.replace(platzhalter, inhalt)
    return tmpl


def write_list_html(platform: core.Platform) -> None:
    store = core.store_zur_anzeige(platform.data_file)
    platform.html_file.write_text(build_list_html(store, platform), encoding="utf-8")
    core.log(f"{platform.html_file} geschrieben.")


# Gemeinsamer "Nach oben"-Button (links unten), erscheint erst nach Scrollen.
# Wird über {{TOTOP}} in Dashboard- und Listen-Template eingesetzt.
_TOTOP = """
<button id="to-top" type="button" aria-label="Nach oben scrollen" title="Nach oben">
  <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
    <path fill="currentColor" d="M12 5l7 7-1.4 1.4L13 8.8V20h-2V8.8L6.4 13.4 5 12z"/>
  </svg>
</button>
<style>
  #to-top{position:fixed;right:20px;bottom:20px;z-index:999;width:46px;height:46px;
    border:0;border-radius:50%;background:#2f3f86;color:#fff;cursor:pointer;
    display:flex;align-items:center;justify-content:center;
    box-shadow:0 4px 14px rgba(22,26,34,.28);opacity:0;visibility:hidden;
    transform:translateY(10px);transition:opacity .2s,transform .2s,visibility .2s}
  #to-top.show{opacity:1;visibility:visible;transform:translateY(0)}
  #to-top:hover{background:#26326b}
  #to-top:focus-visible{outline:2px solid #161a22;outline-offset:2px}
  @media (prefers-reduced-motion:reduce){#to-top{transition:none}}
</style>
<script>
(function(){
  var b=document.getElementById("to-top");
  if(!b)return;
  function upd(){ (window.scrollY>300?b.classList.add:b.classList.remove).call(b.classList,"show"); }
  window.addEventListener("scroll",upd,{passive:true});
  b.addEventListener("click",function(){
    window.scrollTo({top:0,behavior:"smooth"});
  });
  upd();
})();
</script>
"""


_LIST_TEMPLATE = """<!DOCTYPE html>
<html lang="de"
      data-title-de="{{NAME}} · Petitions-Monitor"
      data-title-en="{{NAME}} · Petition Monitor">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{NAME}} · Petitions-Monitor</title>
<style>
{{FARBEN}}
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--ink);font-family:var(--sans);
       font-size:14px;line-height:1.45}
  header{background:var(--surface);border-bottom:2px solid var(--ink);
         padding:22px clamp(16px,4vw,40px)}
  a.back{color:var(--indigo);text-decoration:none;font-weight:650;font-size:13px}
  .eyebrow{font-family:var(--mono);font-size:11px;letter-spacing:.18em;
           text-transform:uppercase;color:var(--indigo);margin:12px 0 6px}
  h1{margin:0;font-size:clamp(20px,3vw,28px);font-weight:800;letter-spacing:-.01em}
  .sub{color:var(--muted);margin-top:4px}
  .board{display:flex;flex-wrap:wrap;gap:10px;margin-top:18px}
  .stat{background:var(--bg);border:1px solid var(--line);border-radius:10px;
        padding:10px 16px;min-width:120px}
  .stat .n{font-family:var(--mono);font-size:24px;font-weight:700}
  .stat .l{font-size:11px;letter-spacing:.08em;text-transform:uppercase;
           color:var(--muted)}
  .stat.online .n{color:var(--online)} .stat.offline .n{color:var(--offline)}
  .stat.new .n{color:var(--indigo)}
  .new-note{color:var(--indigo);font-weight:600}
  .dot{width:8px;height:8px;border-radius:50%;display:inline-block;
       margin-right:6px;vertical-align:middle}
  .online .dot{background:var(--online)} .offline .dot{background:var(--offline)}
  main{padding:clamp(16px,4vw,40px)}
  .toolbar{display:flex;flex-wrap:wrap;gap:10px;align-items:center;margin-bottom:14px}
  #q{flex:1;min-width:220px;padding:10px 14px;border:1px solid var(--line);
     border-radius:10px;font-size:14px;background:var(--surface)}
  #q:focus{outline:2px solid var(--indigo);outline-offset:1px}
  .seg{display:inline-flex;border:1px solid var(--line);border-radius:10px;
       overflow:hidden;background:var(--surface)}
  .seg button{border:0;background:transparent;padding:9px 14px;cursor:pointer;
              font:inherit;color:var(--muted)}
  .seg button[aria-pressed=true]{background:var(--indigo);color:var(--on-accent)}
  #catFilter{padding:9px 12px;border:1px solid var(--line);border-radius:10px;
             font-size:14px;background:var(--surface);color:var(--ink)}
  #catFilter:focus{outline:2px solid var(--indigo);outline-offset:1px}
  .count{font-family:var(--mono);font-size:12px;color:var(--muted)}
  .run-btn{display:inline-flex;align-items:center;gap:8px;border:0;
           background:var(--indigo);color:var(--on-accent);font:inherit;font-weight:650;
           padding:10px 16px;border-radius:10px;cursor:pointer}
  .run-btn:hover{background:var(--indigo-hover)}
  .run-btn:focus-visible{outline:2px solid var(--ink);outline-offset:2px}
  .run-btn:disabled{opacity:.6;cursor:default}
  .run-btn .sp{width:14px;height:14px;border-radius:50%;display:none;
       border:2px solid color-mix(in srgb,var(--on-accent) 45%,transparent);
       border-top-color:var(--on-accent)}
  .run-btn.busy .sp{display:inline-block;animation:spin .8s linear infinite}
  .run-status{font-family:var(--mono);font-size:12px;color:var(--muted)}
  @keyframes spin{to{transform:rotate(360deg)}}
  .wrap{overflow-x:auto;border:1px solid var(--line);border-radius:12px;
        background:var(--surface)}
  table{border-collapse:collapse;width:100%;min-width:1040px}
  th,td{padding:11px 14px;text-align:left;vertical-align:top}
  thead th{position:sticky;top:0;background:var(--surface);border-bottom:2px solid var(--ink);
           font-size:12px;letter-spacing:.04em;text-transform:uppercase;
           color:var(--muted);cursor:pointer;user-select:none;white-space:nowrap}
  thead th[aria-sort=ascending]::after{content:" \\2191";color:var(--indigo)}
  thead th[aria-sort=descending]::after{content:" \\2193";color:var(--indigo)}
  tbody tr{border-top:1px solid var(--line)}
  tbody tr:hover{background:var(--indigo-soft)}
  tr.offline{opacity:.62}
  tr.main{cursor:pointer}
  .c-title a{color:var(--indigo);font-weight:650;text-decoration:none}
  .c-title a:hover{text-decoration:underline}
  .recipient{color:var(--muted);font-size:12px;margin-top:3px;max-width:42ch;
             overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .num{font-family:var(--mono);text-align:right;white-space:nowrap}
  .mono{font-family:var(--mono);color:var(--muted);white-space:nowrap}
  .pill{display:inline-block;background:var(--indigo-soft);color:var(--indigo);
        border-radius:999px;padding:2px 10px;font-size:12px;font-weight:600}
  .badge{display:inline-flex;align-items:center;font-weight:700;font-size:12px;
         padding:3px 10px;border-radius:999px}
  .badge.online{background:var(--online-bg);color:var(--online)}
  .badge.offline{background:var(--offline-bg);color:var(--offline)}
  .badge.closed{background:var(--closed-bg);color:var(--closed)}
  .c-toggle{width:42px} .c-thumb{width:78px}
  .toggle{width:28px;height:28px;border:1px solid var(--line);background:var(--surface);
          border-radius:7px;cursor:pointer;display:inline-flex;align-items:center;
          justify-content:center;color:var(--indigo);font-size:18px;line-height:1}
  .toggle:hover{background:var(--indigo-soft)}
  .toggle:focus-visible{outline:2px solid var(--indigo);outline-offset:1px}
  .chev{display:inline-block;transition:transform .15s}
  tr.main.open .chev{transform:rotate(90deg)}
  .thumb{width:64px;height:42px;object-fit:cover;border-radius:7px;
         border:1px solid var(--line);display:block;background:var(--thumb-bg)}
  .thumb.ph{background:repeating-linear-gradient(45deg,var(--raster-a),
      var(--raster-a) 6px,var(--raster-b) 6px,var(--raster-b) 12px)}
  .thumb.broken,.detail-pic.broken{display:none}
  tr.detail{display:none}
  tr.detail>td{background:var(--detail-bg);border-top:0;padding:0}
  .detail-panel{padding:18px clamp(14px,3vw,26px);display:grid;gap:18px;
                grid-template-columns:minmax(0,1fr)}
  .detail-body{display:grid;gap:14px;min-width:0}
  .detail-pic{width:100%;border-radius:10px;border:1px solid var(--line);display:block}
  .detail-img .ph{display:block;width:100%;aspect-ratio:725/300;border-radius:10px;
       background:repeating-linear-gradient(45deg,var(--raster-a),
      var(--raster-a) 8px,var(--raster-b) 8px,var(--raster-b) 16px)}
  .detail-body h4{margin:0 0 4px;font-size:12px;letter-spacing:.05em;
                  text-transform:uppercase;color:var(--muted)}
  .detail-body .field p{margin:0;max-width:74ch}
  .muted{color:var(--muted)}
  details.fulltext{border:1px solid var(--line);border-radius:10px;background:var(--surface)}
  details.fulltext>summary{cursor:pointer;padding:10px 14px;font-weight:650;
       list-style:none;display:flex;align-items:center;gap:8px}
  details.fulltext>summary::-webkit-details-marker{display:none}
  details.fulltext>summary::before{content:"\\25B8";color:var(--indigo)}
  details.fulltext[open]>summary::before{content:"\\25BE"}
  .ft-body{padding:0 14px 12px;max-width:74ch}
  .ft-body p{margin:0 0 10px}
  .ft-body h2,.ft-body h3,.ft-body h4{margin:14px 0 6px;font-size:14px;
       font-weight:700;color:var(--ink)}
  .ft-body ul,.ft-body ol{margin:0 0 10px;padding-left:20px}
  .ft-body li{margin:3px 0}
  .ft-body a{color:var(--indigo)}
  .ft-body strong,.ft-body b{font-weight:700}
  .lists{display:grid;gap:16px;grid-template-columns:repeat(auto-fit,minmax(190px,1fr))}
  .lists ul{margin:0;padding-left:16px;font-size:13px;max-height:220px;overflow:auto}
  .lists li{margin:2px 0}
  .kv{display:grid;grid-template-columns:max-content 1fr;gap:4px 14px;font-size:13px;
      margin:0;align-items:baseline}
  .kv dt{color:var(--muted);font-family:var(--mono);font-size:12px}
  .kv dd{margin:0;word-break:break-word}
  @media(min-width:760px){.detail-panel{grid-template-columns:240px minmax(0,1fr)}}
  .empty{text-align:center;color:var(--muted);padding:40px}
  footer{padding:18px clamp(16px,4vw,40px);color:var(--muted);font-size:12px}
  @media (prefers-reduced-motion:reduce){*{transition:none!important;animation:none!important}}
  /* Schlagwörter und Verwandtschaft — beides zeigt die App, die Liste bisher
     nicht. Die Chips sind Knöpfe, weil sie etwas TUN (filtern); ein <span>
     wäre für die Tastatur unerreichbar. */
  .catchip{font:inherit;cursor:pointer;border:1px solid transparent}
  .catchip:hover{border-color:var(--indigo);color:var(--indigo)}
  .tagrow{display:flex;flex-wrap:wrap;gap:6px;margin-top:4px}
  .tagchip{appearance:none;border:1px solid var(--line);background:var(--bg);
      color:var(--ink);font:inherit;font-size:11px;line-height:1;cursor:pointer;
      padding:5px 9px;border-radius:999px}
  .tagchip:hover{background:var(--indigo-soft);border-color:var(--indigo);
      color:var(--indigo)}
  .verwandt{margin:4px 0 0;padding-left:18px;font-size:12.5px;line-height:1.6}
  .verwandt a{color:var(--indigo)}
{{LANGCSS}}
</style>
</head>
<body>
<header>
  <div class="head-top">
    <a class="back" href="dashboard.html">{{BACK}}</a>
    {{LANGSEL}}
  </div>
  <p class="eyebrow">{{EYEBROW}} — {{STANDLABEL}} {{GENERATED}}</p>
  {{H1}}
  <p class="sub">{{LISTSUB}}</p>
  <div class="board">
    <div class="stat"><div class="n">{{TOTAL}}</div>{{L_PETITIONS}}</div>
    <div class="stat online"><div class="n">{{ONLINE}}</div>{{L_ONLINE}}</div>
    <div class="stat offline"><div class="n">{{OFFLINE}}</div>{{L_OFFLINE}}</div>
    <div class="stat new"><div class="n">{{NEW}}</div>{{L_NEW}}</div>
  </div>
  {{NEW_NOTE}}
</header>
<main>
  <div class="toolbar">
    <button id="run" class="run-btn" type="button"><span class="sp"></span>{{RUNNOW}}</button>
    <span class="run-status" id="run-status"></span>
    <input id="q" type="search" aria-label="Filter"
           data-ph-de="Filtern nach Titel, Starter*in, Kategorie …"
           data-ph-en="Filter by title, starter, category …"
           placeholder="Filtern nach Titel, Starter*in, Kategorie …">
    <div class="seg" role="group" aria-label="Status">
      <button data-f="all" aria-pressed="true">{{F_ALL}}</button>
      <button data-f="online" aria-pressed="false">{{F_ONLINE}}</button>
      <button data-f="offline" aria-pressed="false">{{F_OFFLINE}}</button>{{CLOSEDFILTERS}}
    </div>
    <select id="catFilter" aria-label="Kategorie / Category">
      <option value="">{{F_ALLCATS}}</option>
{{CAT_OPTIONS}}
    </select>
    <span class="count" id="count"></span>
  </div>
  <div class="wrap">
    <table id="t">
      <thead><tr>
        <th class="c-toggle" aria-hidden="true"></th>
        <th class="c-thumb">{{TH_IMG}}</th>
        <th data-k="status">{{TH_STATUS}}</th>
        <th data-k="title">{{TH_TITLE}}</th>
        <th data-k="starter">{{TH_STARTER}}</th>
        <th data-k="category">{{TH_CATEGORY}}</th>
        <th data-k="signatures" class="num">{{TH_SIGS}}</th>
        <th data-k="start">{{TH_START}}</th>
        <th data-k="checked">{{TH_CHECKED}}</th>
      </tr></thead>
      <tbody>
{{ROWS}}
      </tbody>
    </table>
  </div>
</main>
<footer>{{FOOTER}}</footer>
{{I18N}}
<script>
(function(){
  var tbody=document.querySelector("#t tbody");
  var rows=[].slice.call(tbody.querySelectorAll("tr.main"));
  rows.forEach(function(r){
    var d=r.nextElementSibling;
    r._detail=(d&&d.classList.contains("detail"))?d:null;
  });
  var q=document.getElementById("q"), count=document.getElementById("count");
  var catFilter=document.getElementById("catFilter");
  var statusFilter="all";

  function toggle(r){
    if(!r._detail)return;
    var open=r.classList.toggle("open");
    var btn=r.querySelector(".toggle");
    if(btn)btn.setAttribute("aria-expanded",open?"true":"false");
    r._detail.style.display=(open&&r.style.display!=="none")?"table-row":"none";
  }
  rows.forEach(function(r){
    var btn=r.querySelector(".toggle");
    if(btn)btn.addEventListener("click",function(e){e.stopPropagation();toggle(r);});
    r.addEventListener("click",function(e){
      if(e.target.closest("a")||e.target.closest(".toggle"))return;
      toggle(r);
    });
  });

  function apply(){
    var term=q.value.trim().toLowerCase(), cat=catFilter.value, shown=0;
    rows.forEach(function(r){
      var okText=!term || (r.dataset.title+" "+r.dataset.starter+" "+
                           r.dataset.category+" "+
                           (r.dataset.tags||"")).indexOf(term)>-1;
      var okStatus = statusFilter==="all" ? true
        : statusFilter==="closed"  ? r.dataset.closed==="1"
        : statusFilter==="running" ? (r.dataset.status==="online" &&
                                      r.dataset.closed!=="1")
        : r.dataset.status===statusFilter;
      var okCat=!cat||r.dataset.category===cat;
      var ok=okText&&okStatus&&okCat;
      r.style.display=ok?"":"none";
      if(r._detail)r._detail.style.display=(ok&&r.classList.contains("open"))?"table-row":"none";
      if(ok)shown++;
    });
    count.textContent=PM_T(shown+" von "+rows.length+" sichtbar",
                           shown+" of "+rows.length+" shown");
  }
  // Klick auf die Kategorie stellt die Auswahlliste darüber — die App filtert
  // bei derselben Geste plattformweit, hier eben innerhalb der Plattform.
  document.addEventListener("click",function(e){
    var chip=e.target.closest?e.target.closest(".catchip"):null;
    if(!chip)return;
    e.stopPropagation();
    catFilter.value=chip.getAttribute("data-cat").toLowerCase();
    apply();
    window.scrollTo({top:0,behavior:"smooth"});
  });
  // Klick auf ein Schlagwort filtert danach — dieselbe Geste wie in der App.
  // Der Klick darf die Zeile nicht zuklappen, daher stopPropagation.
  document.addEventListener("click",function(e){
    var chip=e.target.closest?e.target.closest(".tagchip"):null;
    if(!chip)return;
    e.stopPropagation();
    q.value=chip.getAttribute("data-tag");
    apply();
    window.scrollTo({top:0,behavior:"smooth"});
  });
  // Nach einem Sprachwechsel den Zähler neu schreiben — er entsteht in JS und
  // wird vom data-de/data-en-Tausch nicht erfasst.
  document.addEventListener("click",function(e){
    if(e.target.closest && e.target.closest(".langsel__b[data-lang]"))
      setTimeout(apply,0);
  });
  q.addEventListener("input",apply);
  catFilter.addEventListener("change",apply);
  document.querySelectorAll(".seg button").forEach(function(b){
    b.addEventListener("click",function(){
      statusFilter=b.dataset.f;
      document.querySelectorAll(".seg button").forEach(function(x){
        x.setAttribute("aria-pressed", x===b);});
      apply();
    });
  });

  var sortState={};
  document.querySelectorAll("thead th[data-k]").forEach(function(th){
    th.addEventListener("click",function(){
      var k=th.dataset.k, dir=sortState[k]==="asc"?"desc":"asc";
      sortState={}; sortState[k]=dir;
      document.querySelectorAll("thead th").forEach(function(x){
        x.removeAttribute("aria-sort");});
      th.setAttribute("aria-sort",dir==="asc"?"ascending":"descending");
      var num=(k==="signatures");
      rows.sort(function(a,b){
        var x=a.dataset[k]||"", y=b.dataset[k]||"";
        if(num){x=+x;y=+y;return dir==="asc"?x-y:y-x;}
        return dir==="asc"?x.localeCompare(y):y.localeCompare(x);
      });
      rows.forEach(function(r){
        tbody.appendChild(r);
        if(r._detail)tbody.appendChild(r._detail);
      });
    });
  });
  // --- Button "Jetzt scrapen" (funktioniert nur im --serve-Modus) ---
  var runBtn=document.getElementById("run");
  var runStatus=document.getElementById("run-status");
  var fileMode=(location.protocol==="file:");
  var platformKey="{{KEY}}";
  function poll(){
    fetch("/status?platform="+platformKey).then(function(r){return r.json();}).then(function(s){
      if(s.running){
        var p=s.total?" ("+s.current+"/"+s.total+" · "+
              Math.round(s.current/s.total*100)+"%)":"";
        runStatus.textContent=(s.message||PM_T("läuft …","running …"))+p;
        setTimeout(poll,1500);
      }else if(s.error){
        runStatus.textContent=PM_T("Fehler: ","Error: ")+s.error;
        runBtn.disabled=false; runBtn.classList.remove("busy");
      }else{
        runStatus.textContent=PM_T("Fertig – Seite wird aktualisiert …",
                                 "Done – reloading the page …");
        setTimeout(function(){location.reload();},600);
      }
    }).catch(function(){
      runStatus.textContent=PM_T("Verbindung zum Server verloren.",
                                 "Lost the connection to the server.");
      runBtn.disabled=false; runBtn.classList.remove("busy");
    });
  }
  if(runBtn){
    if(fileMode){
      runBtn.title=PM_T("Funktioniert nur über den lokalen Server: ",
                        "Only works via the local server: ")+
                   "python3 monitor.py --serve";
    }
    runBtn.addEventListener("click",function(){
      if(fileMode){
        runStatus.textContent=PM_T("Nur über den Server: ","Only via the server: ")+
                              "python3 monitor.py --serve";
        return;
      }
      runBtn.disabled=true; runBtn.classList.add("busy");
      runStatus.textContent=PM_T("Starte …","Starting …");
      fetch("/run?platform="+platformKey).then(function(r){return r.json();})
        .then(function(){poll();})
        .catch(function(){
          runStatus.textContent="Kein Server. Starte: python3 monitor.py --serve";
          runBtn.disabled=false; runBtn.classList.remove("busy");
        });
    });
    if(!fileMode){
      fetch("/status?platform="+platformKey).then(function(r){return r.json();}).then(function(s){
        if(s.running){runBtn.disabled=true;runBtn.classList.add("busy");poll();}
      }).catch(function(){});
    }
  }

  apply();
})();
</script>
{{TOTOP}}
</body>
</html>
"""


# ----------------------------------------------------------------------------
# HTML: Dashboard (Übersicht aller Plattformen) + Platzhalter-Seiten
# ----------------------------------------------------------------------------
# ----------------------------------------------------------------------------
# Farben: EIN Satz für Dashboard, Listen und Platzhalterseiten
# ----------------------------------------------------------------------------
# Vorher hatte jede der drei Vorlagen ihren eigenen :root-Block — 15, 7 und 30
# Variablen, teils mit denselben Werten, und der Dunkelmodus existierte nur im
# Dashboard. Die Listen blieben deshalb hell, auch wenn das System dunkel steht.
#
# Beide Fassungen entstehen aus DIESEN ZWEI Wörterbüchern. Der dunkle Satz muss
# an zwei Stellen im CSS stehen (einmal für die Systemeinstellung, einmal für
# die ausdrückliche Wahl) — von Hand wären das zwei Gelegenheiten, sie
# auseinanderlaufen zu lassen; erzeugt sind sie zwangsläufig gleich.
_FARBEN_HELL = {
    "bg": "#eef0f4", "surface": "#ffffff", "ink": "#161a22", "muted": "#5d6675",
    "line": "#e2e5ec",
    "indigo": "#2f3f86", "indigo-soft": "#eaeefb", "indigo-hover": "#26326b",
    "on-accent": "#ffffff",
    "online": "#1f7a4d", "online-bg": "#e6f3ec",
    "offline": "#b23b3b", "offline-bg": "#f7e8e8",
    "closed": "#6b5a2e", "closed-bg": "#f4eeda",
    "grow": "#c98a20",
    # Aufgeklapptes Detailfeld und Vorschaubilder. Standen fest im
    # Listen-Regelwerk — im Dunkelmodus blieb das aufgeklappte Feld
    # deshalb fast weiß, mit heller Schrift darauf.
    "detail-bg": "#f6f7fb", "thumb-bg": "#dfe3ec",
    "raster-a": "#e9ecf3", "raster-b": "#eef1f7",
    "warn-bg": "#fdeceb", "warn-ink": "#8d2f28", "warn-line": "#f3c3bf",
    "info-bg": "#eaf1fb", "info-ink": "#254a7d", "info-line": "#c3d6f0",
    # Ampel: Punktfarbe und Schriftfarbe getrennt — Gelb und Hellgrün taugen als
    # Fläche, aber nicht als Schrift. Die drei -ink-Werte sind nachgedunkelt,
    # weil .amp-label mit 11px fett als Kleintext zählt (4,5:1 statt 3:1).
    "amp5": "#1f7a4d", "amp5-ink": "#1f7a4d",
    "amp4": "#7cb342", "amp4-ink": "#5b812d",
    "amp3": "#e0a80f", "amp3-ink": "#96710a",
    "amp2": "#e07b39", "amp2-ink": "#bb5c1e",
    "amp1": "#b23b3b", "amp1-ink": "#b23b3b",
}
_FARBEN_DUNKEL = {
    "bg": "#12151b", "surface": "#1a1e26", "ink": "#e7eaf0", "muted": "#9aa4b4",
    "line": "#2b313c",
    # --indigo ist hier BEIDES: Schrift auf der Fläche und Fläche unter der
    # Schrift. Deshalb wird es hell und --on-accent kippt auf dunkel.
    "indigo": "#93a8f0", "indigo-soft": "#222a3f", "indigo-hover": "#aab9f5",
    "on-accent": "#12151b",
    "online": "#4cc38a", "online-bg": "#15291f",
    "offline": "#f2867d", "offline-bg": "#2f1a18",
    "closed": "#e0c98a", "closed-bg": "#2a2416",
    "grow": "#e2a93c",
    "detail-bg": "#151922", "thumb-bg": "#232833",
    "raster-a": "#1e232d", "raster-b": "#242a36",
    "warn-bg": "#2f1a18", "warn-ink": "#ffb3ab", "warn-line": "#5b302b",
    "info-bg": "#17222f", "info-ink": "#a9c9f2", "info-line": "#2d4056",
    "amp5": "#3aa972", "amp5-ink": "#5cc48e",
    "amp4": "#8cc457", "amp4-ink": "#9ed36a",
    "amp3": "#e0a80f", "amp3-ink": "#e8bb44",
    "amp2": "#e07b39", "amp2-ink": "#ef9a63",
    "amp1": "#d05a56", "amp1-ink": "#f2867d",
}
_SCHRIFTEN = ('--mono:ui-monospace,"SFMono-Regular",Menlo,Consolas,monospace;'
              '--sans:ui-sans-serif,system-ui,"Segoe UI",Roboto,Helvetica,'
              'Arial,sans-serif;')


def _farben_css() -> str:
    """Der Farbsatz als CSS — hell, systemdunkel und ausdrücklich dunkel.

    Die Reihenfolge ist wesentlich: die Systemregel greift nur, solange NICHT
    ausdrücklich hell gewählt wurde (`:not([data-theme="light"])`), und die
    ausdrückliche Wahl steht danach und gewinnt in jedem Fall. Ohne das
    `:not(…)` könnte man auf einem dunkel eingestellten System nicht auf Hell
    schalten — die Systemregel überschriebe die Wahl."""
    def satz(d):
        return "".join(f"--{k}:{v};" for k, v in d.items())
    return (f"  :root{{{satz(_FARBEN_HELL)}{_SCHRIFTEN}}}\n"
            f"  @media (prefers-color-scheme:dark){{\n"
            f"    :root:not([data-theme=\"light\"]){{{satz(_FARBEN_DUNKEL)}}}\n"
            f"  }}\n"
            f"  :root[data-theme=\"dark\"]{{{satz(_FARBEN_DUNKEL)}}}")


# Nur diese Adressform liefert der Monitor-Server als Datei aus.
LOGO_PFAD_RE = re.compile(r"/webapp/logos/[a-z0-9_]+\.svg")

_STECKBRIEF_FELDER = ("tagline", "color", "operator", "seat", "founded",
                      "financing")


def _js_block(text: str, key: str) -> str | None:
    """Den Objektblock eines Schlüssels aus JS-Quelltext schneiden."""
    m = re.search(rf"^  {re.escape(key)}:\s*\{{", text, re.M)
    if not m:
        return None
    tiefe, j = 0, m.end() - 1
    while j < len(text):
        if text[j] == "{":
            tiefe += 1
        elif text[j] == "}":
            tiefe -= 1
            if tiefe == 0:
                return text[m.start():j + 1]
        j += 1
    return None


def _app_steckbriefe() -> dict[str, dict]:
    """Hausfarbe, Kurzbeschreibung und Steckbrief je Plattform — GELESEN aus
    ``webapp/platforms.js``, derselben Datei, aus der auch die App sie nimmt.

    Bewusst gelesen und nicht nach Python kopiert: zwei Fassungen derselben
    Angaben laufen auseinander, und man merkt es erst, wenn jemand die falsche
    liest. Der Preis ist eine Kopplung an das Dateiformat — deshalb ist jeder
    Zugriff einzeln abgesichert, und ein Fehlschlag kostet nur die Anzeige.

    ⚠️ ZWEI FALLEN, beide beim Bauen erlebt:
    1. **Der eigene Kommentar erschlägt das Suchmuster.** „PM_PLATFORMS_EN"
       steht schon im Kopfkommentar der Datei (Zeile 3). Wer am ersten
       Vorkommen schneidet, trifft den Kommentar und hält anschließend die
       DEUTSCHEN Daten für die englischen. Deshalb `^window\\.…` am
       ZEILENANFANG verankert.
    2. **Der englische Block ist eine TEIL-Überschreibung**, kein Vollsatz: er
       trägt nur das Übersetzbare (tagline, seat, financing), weder Farbe noch
       Gründungsjahr. Der Rückfall gilt deshalb je FELD, nicht je Plattform.

    Findet sich gar nichts, wird das gemeldet statt verschwiegen — eine leere
    Rückgabe sähe sonst aus, als hätten die Plattformen keinen Steckbrief."""
    datei = Path("webapp/platforms.js")
    if not datei.exists():
        return {}
    try:
        s = datei.read_text(encoding="utf-8")
    except OSError:
        return {}
    m_de = re.search(r"^window\.PM_PLATFORMS\s*=", s, re.M)
    m_en = re.search(r"^window\.PM_PLATFORMS_EN\s*=", s, re.M)
    if not m_de:
        core.log(f"{datei}: window.PM_PLATFORMS nicht gefunden – die Kacheln "
            f"bleiben ohne Steckbrief.")
        return {}
    teil_de = s[m_de.start():m_en.start() if m_en else len(s)]
    teil_en = s[m_en.start():] if m_en else ""

    def feld(block: str | None, name: str) -> str:
        if not block:
            return ""
        m = (re.search(rf'\b{name}:\s*"([^"]*)"', block)
             or re.search(rf"\b{name}:\s*(\d+)", block))
        return m.group(1).strip() if m else ""

    aus: dict[str, dict] = {}
    for key in re.findall(r"^  ([a-z0-9_]+):\s*\{", teil_de, re.M):
        b_de, b_en = _js_block(teil_de, key), _js_block(teil_en, key)
        eintrag = {f: (feld(b_de, f), feld(b_en, f) or feld(b_de, f))
                   for f in _STECKBRIEF_FELDER}
        if any(w for w, _ in eintrag.values()):
            aus[key] = eintrag
    if not aus:
        core.log(f"{datei}: kein einziger Steckbrief lesbar – Format geändert? "
            f"Die Kacheln bleiben ohne.")
    return aus


def _logo_chip(platform: core.Platform, schnappschuss: bool, farbe: str) -> str:
    """Das Plattform-Logo auf der Kachel — das auffälligste Element, das die
    App hat und die Kachel bisher nicht.

    Als ``<img>`` eingebunden, NICHT eingebettet: die elf Bögen wiegen zusammen
    165 KB, WeMove allein 87 KB. Eingebettet vervierfachte das den Pages-
    Schnappschuss, den der Nutzer auf dem Handy öffnet; als Verweis lädt der
    Browser sie einzeln und behält sie im Cache.

    ⚠️ Der Pfad hängt davon ab, WO die Datei liegt: der Schnappschuss landet in
    ``webapp/`` (also neben ``logos/``), die Server-Fassung im Projektwurzel-
    verzeichnis (also eine Ebene darüber). Derselbe Fehler wie bei den
    Listen-Links, nur andersherum.

    ⚠️ Die Bögen tragen teils ``currentColor``. In einem ``<img>`` erbt das
    nichts von der Seite und wird schwarz — auf einer dunklen Kachel also
    unsichtbar. Deshalb sitzt das Logo auf einer FESTEN hellen Fläche, in
    beiden Designs gleich; die Hausfarbe rahmt sie."""
    # ⚠️ Sprachzwillinge erben die Marke vom Grundschlüssel (30.8.2026). Der
    # Sammellauf führt neben "changeorg" auch "changeorg_en", eine eigene
    # Logodatei gibt es dafür nicht — die sechs englischen Kacheln standen
    # deshalb OHNE Logo da, während die elf deutschen eines trugen (am
    # ausgelieferten Dashboard gezählt: 11 plogo bei 17 Karten).
    # Dieselbe Lücke hatte die App; dort ist sie am 29.8. mit basisKey()
    # geschlossen worden. Sie steckt hier ein ZWEITES Mal, weil das Dashboard
    # einen eigenen Weg geht — eine Reparatur im JS erreicht dieses Python nie.
    # ⚠️ Abgeschnitten wird nur, wenn zum Rest WIRKLICH eine Datei existiert.
    # Sonst borgte sich ein künftiger Schlüssel mit Unterstrich stillschweigend
    # eine fremde Marke; ohne Treffer bleibt es beim leeren Rückgabewert wie
    # bisher. Trägt damit auch für _fr/_es, ohne Nachpflege an dieser Stelle.
    schluessel = platform.key
    if not (Path("webapp/logos") / f"{schluessel}.svg").exists() \
            and "_" in schluessel:
        stamm = schluessel.rsplit("_", 1)[0]
        if stamm and (Path("webapp/logos") / f"{stamm}.svg").exists():
            schluessel = stamm
    datei = Path("webapp/logos") / f"{schluessel}.svg"
    if not datei.exists():
        return ""
    pfad = f"logos/{schluessel}.svg" if schnappschuss \
        else f"webapp/logos/{schluessel}.svg"
    rahmen = f'border-color:{core._esc(farbe)}' if farbe else ""
    return (f'<span class="plogo" style="{rahmen}">'
            f'<img src="{core._esc(pfad)}" alt="" loading="lazy"></span>')


def _steckbrief_teile(key: str, steckbriefe: dict) -> tuple[str, str, str]:
    """(Punktfarbe, Kurzbeschreibung, Steckbriefzeile) für eine Kachel.

    Alles drei zeigt die App längst — die Kachel bisher nicht. Die Punktfarbe
    steht als Inline-Stil im Markup, obwohl Inline-Farben sonst in diesem
    Regelwerk verpönt sind: hier ist die Farbe ein DATENWERT je Plattform, den
    keine Klasse abbilden kann, und sie ist eine Hausfarbe — sie soll sich mit
    dem Dunkelmodus ausdrücklich NICHT ändern."""
    e = steckbriefe.get(key)
    if not e:
        return "", "", ""
    farbe = e["color"][0]
    tl_de, tl_en = e["tagline"]
    tagline = (f'<p class="tagline" data-de="{core._esc(tl_de)}" '
               f'data-en="{core._esc(tl_en)}">{core._esc(tl_de)}</p>') if tl_de else ""

    paare = (("Träger", "Operator", "operator"),
             ("Sitz", "Based in", "seat"),
             ("Gegründet", "Founded", "founded"),
             ("Finanzierung", "Funding", "financing"))
    stuecke_de, stuecke_en = [], []
    for lab_de, lab_en, feld in paare:
        w_de, w_en = e[feld]
        if not w_de:
            continue
        stuecke_de.append(f"{lab_de} {w_de}")
        stuecke_en.append(f"{lab_en} {w_en}")
    zeile = (f'<p class="steckbrief">'
             + core._zs(" · ".join(stuecke_de), " · ".join(stuecke_en))
             + "</p>") if stuecke_de else ""
    return farbe, tagline, zeile


def _plattformname(platform: core.Platform) -> str:
    """Die Überschrift der Kachel.

    Zehn der elf Namen sind Eigennamen und bleiben in jeder Sprache gleich
    (WeAct, Avaaz, foodwatch …). Der Ausreißer ist „Europäisches Parlament" —
    der gehört zum laufenden Auftrag „mehrsprachige Scraper" und wird dort in
    der Plattformdefinition übersetzt, nicht hier. Sobald das Feld ``name_en``
    auftaucht, nimmt die Kachel es von selbst; bis dahin steht in beiden
    Sprachen derselbe Name."""
    name = platform.name
    return core._zs(name, getattr(platform, "name_en", "") or name, tag="h2")


def _kachel_rahmen(platform: core.Platform, schnappschuss: bool,
                   extra_klasse: str = "") -> tuple[str, str, str, str, str]:
    """Hülle und Bedienteile einer Kachel — (auf, zu, Laufpille, Laufbalken,
    Listenknopf).

    Der Unterschied zwischen Server-Ansicht und Pages-Schnappschuss steckt
    ausschließlich hier. Anlass war ein am 8.8.2026 im Browser nachgeklickter
    Fehler: der Schnappschuss verlinkte auf ``<key>_petitions.html``, diese
    Listenseiten liegen aber gar nicht auf Pages — alle elf Kacheln führten auf
    GitHubs 404-Seite, von der aus nur die Zurück-Taste zurückführt. Sie
    mitzukopieren ist keine Lösung: die elf Dateien wiegen zusammen rund 45 MB
    (bundestag allein 22) und lägen als Assets in JEDER APK, weil
    ``build.gradle`` den ganzen ``webapp``-Ordner einbindet.

    Ohne Server sind Laufpille und Fortschrittsbalken ebenfalls sinnlos: sie
    werden nur von ``/status`` befüllt, das es dort nicht gibt."""
    if schnappschuss:
        return (f'<div class="card{extra_klasse}" '
                f'data-platform="{core._esc(platform.key)}">',
                "</div>", "", "", "")
    return (f'<a class="card{extra_klasse}" href="{platform.html_file.name}" '
            f'data-platform="{core._esc(platform.key)}">',
            "</a>",
            core._zs("läuft …", "running …", klasse="run-pill"),
            '<div class="mini-progress">'
            '<div class="mini-progress__bar">'
            '<div class="mini-progress__fill"></div></div>'
            '<span class="mini-progress__text"></span></div>',
            core._zs("Zur Liste →", "View list →", klasse="card-btn"))


def _live_card(platform: core.Platform, schnappschuss: bool = False,
               steckbriefe: dict | None = None) -> str:
    store = core.store_zur_anzeige(platform.data_file)
    online = sum(1 for r in store.values() if r.get("status", "online") == "online")
    offline = len(store) - online
    laufend = sum(1 for r in store.values() if core.mitzeichenbar(r))
    meta = core.load_meta(platform.data_file)
    new_count = len(meta.get("new_petitions_last_run", []))
    cat_count = len(meta.get("categories", {}))
    generated = meta.get("generated_at")
    # Nur zeigen, wenn die Quelle Kategorien liefert: vorher stand auf 40 von
    # 41 Kacheln „—".
    kategorien = (f'<div class="cs"><div class="n">{cat_count}</div>'
                  + core._zs("Kategorien", "Categories", klasse="l", tag="div")
                  + "</div>") if cat_count else ""

    # Verworfene Kandidaten (nur Change.org führt ein solches Register): sie
    # sind GEPRÜFT und bewusst aussortiert (fremdsprachig), gehören also zum
    # Abgearbeiteten. Ohne sie bliebe die Kachel dauerhaft im Rückstand, obwohl
    # der Vorrat durch ist — das Register wächst auf ~13.500 (siehe unten, die
    # Abgearbeitet-Rechnung, und [[pm_changeorg_kandidatenfenster]]).
    verworfen_n = len(core.als_register(meta.get("verworfen")))
    # Wurde der Host in DIESEM Lauf ausgelassen (robots.txt nicht lesbar)? Dann
    # ist der Bestand eingefroren; "alle abgearbeitet" wäre eine Falschaussage,
    # weil von hier gar nichts Frisches kam. host_gesperrt() liest zur Laufzeit
    # die noch flüchtigen BEFUNDE — auf der veröffentlichten Kachel gibt es die
    # nicht mehr, deshalb hier die im _meta gespeicherte Fassung.
    host_ausgelassen = any(
        b.get("stufe") == "warnung"
        and b.get("thema") == core.THEMA_HOST_AUSGELASSEN
        for b in (meta.get("befunde") or []))

    # Wie viele der bei der Entdeckung gefundenen Kandidaten (Feld "available")
    # stecken schon im Store? Zeigt z. B. den großen Change.org-Rückstand.
    # Ohne "available" (Altbestand vor diesem Feature) Rückfall auf 100 %.
    #
    # ⚠️ Das hieß bis zum 8.8.2026 „Vollständigkeit", und das war eine falsche
    # Auskunft: verglichen wird mit dem, was DIESER LAUF gefunden hat, nicht
    # mit dem Bestand der Quelle. Bei zehn von elf Plattformen setzt „available"
    # der Lauf selbst — der Balken stand also zwangsläufig auf 100 %, egal wie
    # viel die Quelle wirklich führt. Sichtbar wurde der Unsinn an WeAct:
    # „1899 von ~1879 entdeckten · vollständig", also mehr als alles. Nur
    # innn.it nennt eine echte Quell-Gesamtzahl (API-totalCount); zwei
    # Gegenproben am 3.8.2026: innn.it 2.040 Quelle / 2.045 bei uns, Europarl
    # 100 / 98. Wer echte Vollständigkeit wissen will, muss die Quellzahl je
    # Plattform holen — bis dahin sagt der Balken, was er kann: abgearbeitet.
    # ⚠️⚠️ 24.8.2026: der Rückfall „available or len(store)" war eine
    # FALSCHAUSKUNFT, und zwar in den beiden Fällen, in denen die Kachel
    # gebraucht wird:
    #   · available FEHLT      → der Lauf ist vor seinem Abschluss-Save
    #     abgebrochen (save_store baut das _meta bei jedem Schreiben neu auf).
    #     Change.org zeigte so „2067 von ~2067 · alle gefundenen abgearbeitet",
    #     obwohl es die Entdeckung nie erreicht hatte.
    #   · available ist 0      → die Entdeckung hat nichts gefunden, weil der
    #     Host ausgelassen wurde (robots.txt nicht lesbar) oder der Zweig tot
    #     ist. openPetition zeigte so „2031 von ~2031", ohne dass von dort ein
    #     einziger frischer Satz kam. 0 ist falsy und lief in denselben
    #     Rückfall.
    # Beides sah wie Vollständigkeit aus. Es ist aber „wir wissen es nicht" —
    # und das muss dranstehen, sonst versteckt die Kachel genau den Ausfall,
    # den sie melden soll. Zwei Wochen Stillstand sind so unbemerkt geblieben.
    available = meta.get("available")
    # Die Bilanz des letzten Laufs (19.9.2026). Fehlt sie, ist der Bestand vor
    # der Umstellung entstanden oder der Lauf hat die Entdeckung nicht beendet
    # — dann greifen unten die alten Rückfälle, und zwar SICHTBAR: ein stilles
    # Zurückfallen auf eine Rechnung, die den Rückstand anders definiert, wäre
    # genau der Fehler, der hier behoben wird.
    bilanz = meta.get("bilanz") or None
    if host_ausgelassen:
        # Vorrang vor available/Bestand: von diesem Host kam in diesem Lauf
        # nichts Frisches, egal was die Zahlen nahelegen. eko zeigte so „39 von
        # ~39 · alle gefundenen abgearbeitet" (grün) neben der roten Sperr-
        # Warnung. Balken als Schraffur ohne Füllung (wie „unbekannt") und in
        # Warnfarbe — nicht als grüner Erfolg lesbar.
        pct = 0
        comp_cls = "gesperrt"
        comp_wert, comp_wert_en = "—", "—"
        comp_sub = (f"Host in diesem Lauf gesperrt · die {len(store)} Sätze "
                    f"und ihre Zahlen stammen aus früheren Läufen")
        comp_sub_en = (f"source blocked in this run · the {len(store)} records "
                       f"and their numbers are from earlier runs")
    elif bilanz and bilanz.get("gefunden") and not bilanz.get("fehler"):
        # ---- Der Regelfall seit 19.9.2026: die Bilanz des Laufs ------------
        # EINE Formulierung für alle 41 Kacheln. Vorher gab es drei, die sich
        # gegenseitig widersprachen: „X von ~Y abgearbeitet", „alle X in diesem
        # Lauf gefundenen sind im Bestand" und ein nacktes „—". changeorg stand
        # damit auf 16 %, changeorg_en auf 100 % — dieselbe Plattform.
        #
        # Die Bilanz teilt jeden entdeckten Kandidaten in genau einen Topf
        # (core._bilanz). „Erledigt" ist alles außer `offen`: ein Kandidat, den
        # wir geprüft und als unbrauchbar abgelegt haben, ist bearbeitet — er
        # darf nicht ewig als Rückstand erscheinen und den Vorlauf-Planer
        # Abrufe kosten, die nie einen Satz bringen.
        gefunden = bilanz["gefunden"]
        offen = bilanz.get("offen", 0)
        pct = min(100, round((gefunden - offen) / gefunden * 100))
        comp_wert, comp_wert_en = f"{pct}%", f"{pct}%"
        comp_cls, comp_lbl, comp_lbl_en = (
            ("full", "vollständig", "complete") if offen == 0 else
            ("full", "fast vollständig", "nearly complete") if pct >= 95 else
            ("grow", "Rückstand", "backlog") if pct >= 50 else
            ("low", "großer Rückstand", "large backlog"))
        # Nur benennen, was es gibt — sonst steht auf 35 Kacheln dreimal „0".
        teile, teile_en = [], []
        for zahl, de, en in (
                (bilanz.get("im_bestand", 0), "im Bestand", "on record"),
                (bilanz.get("unbrauchbar", 0), "unbrauchbar", "unusable"),
                (bilanz.get("verworfen", 0), "verworfen", "rejected"),
                (bilanz.get("dublette", 0), "Dublette(n)", "duplicates"),
                (bilanz.get("verschwunden", 0), "verschwunden", "gone"),
                (bilanz.get("zurueckgestellt", 0), "in Warteschlange",
                 "queued"),
                (offen, "offen", "open")):
            if zahl or de == "offen":     # „0 offen" ist die Kernaussage
                teile.append(f"{zahl} {de}")
                teile_en.append(f"{zahl} {en}")
        rest = bilanz.get("bestand_ausserhalb", 0)
        if rest:
            # bundestag holt beendete Petitionen per --backfill, avaaz aus dem
            # Archiv: die stehen im Bestand, ohne dass dieser Lauf sie listet.
            # Früher erzeugte genau das „1906 von ~1871" und den Sonderzweig
            # „der Bestand ist größer als der Lauf".
            teile.append(f"{rest} weitere im Bestand, von diesem Lauf nicht "
                         f"gelistet")
            teile_en.append(f"{rest} more on record, not listed by this run")
        comp_sub = (f"{' · '.join(teile)} von {gefunden} gefundenen "
                    f"· {comp_lbl}")
        comp_sub_en = (f"{' · '.join(teile_en)} of {gefunden} discovered "
                       f"· {comp_lbl_en}")
    elif not available:
        pct = 0
        comp_cls = "unbekannt"
        comp_wert, comp_wert_en = "—", "—"
        if "available" in meta:
            # 0 gefunden: die Quelle wurde erreicht, hat aber nichts geliefert.
            comp_sub = (f"{len(store)} im Bestand · die Entdeckung fand in "
                        f"diesem Lauf NICHTS – Quelle ausgelassen oder Zweig "
                        f"ausgefallen; die Zahlen stammen aus früheren Läufen")
            comp_sub_en = (f"{len(store)} on record · discovery found NOTHING "
                           f"in this run – source skipped or branch broken; "
                           f"the numbers are from earlier runs")
        else:
            comp_sub = (f"{len(store)} im Bestand · der Lauf ist vor seinem "
                        f"Abschluss abgebrochen, wie viele Kandidaten es gibt "
                        f"ist unbekannt")
            comp_sub_en = (f"{len(store)} on record · the run was cut off "
                           f"before finishing, the number of candidates is "
                           f"unknown")
    elif available < len(store):
        # ⚠️ „1906 von ~1871 gefundenen Kandidaten" ist arithmetisch unmöglich
        # und las sich, als nenne die Zahl hinter dem ~ den Gesamtbestand der
        # QUELLE. Sie nennt aber nur, was DIESER Lauf gesehen hat — und das ist
        # bei mehreren Plattformen von Haus aus weniger als unser Bestand:
        #   · bundestag: der Tageslauf entdeckt nur die laufende Mitzeichnungs-
        #     frist (57), die 7.903 beendeten stammen aus --backfill.
        #   · avaaz: nur die ~10 verlinkten, der Rest kam aus dem Archiv.
        #   · weact/openpetition: offline gegangene Sätze fallen aus der Liste,
        #     bleiben aber im Bestand stehen.
        # Ein Anteil lässt sich daraus nicht bilden. Was man sagen kann, ist:
        # es liegt nichts in der Warteschlange — deshalb bleibt es grün.
        pct = 100
        comp_cls = "full"
        comp_wert = comp_wert_en = "100%"
        comp_sub = (f"alle {available} in diesem Lauf gefundenen Kandidaten "
                    f"sind im Bestand · der Bestand ({len(store)}) ist größer "
                    f"als das, was dieser Lauf gesehen hat "
                    f"· Bilanz noch nicht erhoben")
        comp_sub_en = (f"all {available} candidates found in this run are on "
                       f"record · the record ({len(store)}) is larger than "
                       f"what this run saw · no ledger yet")
    else:
        # Abgearbeitet = übernommen + geprüft-und-verworfen. Ein verworfener
        # Kandidat ist bearbeitet (geholt, sprachlich geprüft, aussortiert) und
        # darf nicht als Rückstand zählen — sonst bliebe Change.org für immer
        # rot, obwohl der Vorrat durch ist. Für alle anderen Plattformen ist
        # verworfen_n == 0, die Rechnung bleibt unverändert.
        erfasst = len(store) + verworfen_n
        pct = min(100, round(erfasst / available * 100))
        comp_wert, comp_wert_en = f"{pct}%", f"{pct}%"
        # „alle" nur bei ECHTEM Gleichstand — bei 220 von 222 stand hier bis
        # 5.9.2026 „alle gefundenen abgearbeitet", und die zwei fehlenden waren
        # damit unsichtbar. Grün (full) bleibt ab 95 %, nur das Wort wird ehrlich.
        comp_cls, comp_lbl, comp_lbl_en = (
            ("full", "alle gefundenen abgearbeitet", "all found items processed")
            if erfasst >= available else
            ("full", "fast alle abgearbeitet", "nearly all processed")
            if pct >= 95 else
            ("grow", "Rückstand", "backlog") if pct >= 50 else
            ("low", "großer Rückstand", "large backlog"))
        if verworfen_n:
            offen = max(0, available - erfasst)
            comp_sub = (f"{len(store)} übernommen · {verworfen_n} geprüft und "
                        f"verworfen · {offen} offen von ~{available} · {comp_lbl}")
            comp_sub_en = (f"{len(store)} taken · {verworfen_n} checked and "
                           f"rejected · {offen} open of ~{available} · {comp_lbl_en}")
        else:
            comp_sub = (f"{len(store)} von ~{available} gefundenen Kandidaten "
                        f"· {comp_lbl}")
            comp_sub_en = (f"{len(store)} of ~{available} discovered candidates "
                           f"· {comp_lbl_en}")
        # ⚠️ Diese Rechnung kennt nur `verworfen` und zählt jedes andere
        # Register als Rückstand. Sie steht hier als Rückfall für Bestände ohne
        # Bilanz — und sagt das auch, statt sich als Wahrheit auszugeben.
        comp_sub += " · Bilanz noch nicht erhoben (Rückfall auf die alte "
        comp_sub += "Rechnung, erst der nächste Lauf ist belastbar)"
        comp_sub_en += (" · no ledger yet (fallback to the old formula, only "
                        "the next run is dependable)")

    # ---- Die unbrauchbaren getrennt ausweisen (19.9.2026) -----------------
    # Sie zählen in der Bilanz als erledigt — damit ist die Zahl aber eine
    # BEHAUPTUNG, solange niemand nachsehen kann, was dahintersteckt. Deshalb
    # aufklappbar darunter, und maschinenlesbar in data/unbrauchbar.json
    # (publish.py). Zugeklappt, weil es der Normalfall ist und die Kachel nicht
    # beherrschen soll; die Zahl steht schon in der Zeile darüber.
    unbrauchbar_reg = core.als_register(meta.get("unbrauchbare"))
    if unbrauchbar_reg:
        zeilen = "".join(
            f"<li>{core._esc(s)}</li>" for s in sorted(unbrauchbar_reg)[:core.UNBRAUCHBAR_ZEIGEN])
        mehr = len(unbrauchbar_reg) - core.UNBRAUCHBAR_ZEIGEN
        rest_de = (f"<li>… und {mehr} weitere, vollständig in "
                   f"data/unbrauchbar.json</li>" if mehr > 0 else "")
        # ⚠️ Kopf und Hinweis VOR dem f-String zusammensetzen: gleiche
        # Anführungszeichen INNERHALB eines f-Strings setzen Python 3.12
        # voraus (PEP 701). Hier läuft 3.14, die CI bringt ihre eigene Fassung
        # mit — nichts voraussetzen, was ein älterer Übersetzer nicht kennt.
        kopf = core._zs(f"{len(unbrauchbar_reg)} unbrauchbare Kandidaten ansehen",
                   f"show {len(unbrauchbar_reg)} unusable candidates")
        hinweis = core._zs("Geholt, geprüft, keine Petition — Test-, Entwurfs- oder "
                      "Inhaltsseiten. Der Merkzettel läuft ab, eine Seite kann "
                      "also zurückkehren.",
                      "Fetched, checked, not a petition — test, draft or "
                      "content pages. The note expires, so a page can return.",
                      klasse="unbrauchbar__hint")
        unbrauchbar_html = (
            f'<details class="unbrauchbar"><summary>{kopf}</summary>{hinweis}'
            f'<ul class="unbrauchbar__liste">{zeilen}{rest_de}</ul></details>')
    else:
        unbrauchbar_html = ""

    # Einbruch des Online-Bestands = fast immer ein Quellenproblem, kein echtes
    # Verschwinden der Petitionen (siehe save_store).
    # Selbstmeldung des letzten Laufs. Warnungen zuerst und rot; darunter der
    # stille Dauerzustand, damit man ihn beim Suchen findet, ohne dass er die
    # frische Warnung überstrahlt (siehe Abschnitt „Selbstmeldung der Scraper").
    # Warnungen rot, Hinweise leise — aber BEIDE sichtbar. Bis zum 8.8.2026
    # zeigte die Kachel nur „warnung"; die Stufe „hinweis" war zwar in befund()
    # dokumentiert, wurde aber nirgends gerendert und tauchte auch im CI nicht
    # auf. Ein Meldeweg, der nichts meldet, ist schlimmer als keiner: er lädt
    # dazu ein, etwas hineinzuschreiben, das nie jemand liest.
    def _befund_html(b: dict, klasse: str, zeichen: str) -> str:
        # thema_en/text_en tragen Befunde erst seit dem 8.8.2026. Ältere
        # Bestände fallen auf Deutsch zurück — sichtbar unübersetzt statt leer,
        # und nach einem Lauf ist es von selbst behoben.
        thema = b.get("thema") or ""
        text = b.get("text") or ""
        thema_en = b.get("thema_en") or thema
        text_en = b.get("text_en") or text
        kopf = core._zs(f"{zeichen} {thema}", f"{zeichen} {thema_en}", tag="b")
        return f'<div class="{klasse}">{kopf}{core._zs(text, text_en)}</div>'

    befunde = meta.get("befunde")
    if befunde:
        warn_html = "".join(_befund_html(b, "healthwarn", "⚠")
                            for b in befunde if b.get("stufe") == "warnung")
        warn_html += "".join(_befund_html(b, "healthinfo", "ℹ")
                             for b in befunde if b.get("stufe") == "hinweis")
    else:
        # Bestände von vor der Selbstmeldung tragen nur das alte Einzelfeld.
        warning = meta.get("health_warning")
        warn_html = (f'<div class="healthwarn">⚠ {core._esc(warning)}</div>'
                     if warning else "")

    kz = meta.get("kennzahlen") or {}
    dauer = []
    dauer_en = []
    # Gemeldet wird die AUSWIRKUNG, nicht das Symptom: „13 ohne Titel" ließ
    # niemanden ahnen, dass in Wahrheit 54 Sätze in der App fehlen. Die Arten
    # stehen dahinter in Klammern, aber die erste Zahl ist die, die zählt.
    # ⚠️ Direkt aus dem geladenen Store zählen, NICHT aus kennzahlen: die
    # schreibt nur der Abschluss-Save (save_store quiet=False). Genau die von
    # der CI-Frist dauerhaft abgeschnittenen Plattformen (Change.org) erreichen
    # ihn nie — ihre „erreicht die App nicht"-Zahl fehlte deshalb ganz auf der
    # Kachel, obwohl sie am größten war. Maßstab ist brauchbarer_titel(), genau
    # wie in publish.py; die beiden Arten werden disjunkt gezählt.
    ohne_titel_live = platzhalter_live = 0
    for r in store.values():
        if not isinstance(r, dict):
            continue
        titel = (r.get("title") or "").strip()
        if not titel:
            ohne_titel_live += 1
        elif core.PLATZHALTER_TITEL.match(titel):
            platzhalter_live += 1
    fehlt = ohne_titel_live + platzhalter_live
    if fehlt:
        anteil = round(fehlt / max(1, len(store)) * 100)
        arten = []
        if ohne_titel_live:
            arten.append(("ohne Titel", "without a title", ohne_titel_live))
        if platzhalter_live:
            arten.append(("Platzhaltertitel", "placeholder titles",
                          platzhalter_live))
        if len(arten) > 1:
            auf = " (" + ", ".join(f"{n} {w}" for w, _e, n in arten) + ")"
            auf_en = " (" + ", ".join(f"{n} {e}" for _w, e, n in arten) + ")"
        elif arten:
            auf, auf_en = f" ({arten[0][0]})", f" ({arten[0][1]})"
        else:
            auf = auf_en = ""
        pz = f" – {anteil} %" if anteil >= 1 else ""
        dauer.append(f"{fehlt} von {len(store)} erreichen die App nicht{pz}{auf}")
        dauer_en.append(f"{fehlt} of {len(store)} never reach the app{pz}{auf_en}")
    if kz.get("torsi"):
        dauer.append(f"{kz['torsi']} abgeschnittene Adresse(n) entfernt")
        dauer_en.append(f"{kz['torsi']} truncated address(es) removed")
    if dauer:
        warn_html += '<div class="healthnote">' + core._zs(
            "Dauerzustand: " + " · ".join(dauer),
            "Steady state: " + " · ".join(dauer_en)) + "</div>"

    pflege_html = ""
    if platform.key in LOKALE_PFLEGE:
        pflege_html = '<div class="healthnote">' + core._zs(
            "🔄 Die Quelle sperrt automatische Abrufe aus der CI – dieser "
            "Bestand wird manuell per lokalem Lauf aufgefüllt.",
            "🔄 The source blocks automated fetches from CI – this data set "
            "is replenished manually via local runs.") + "</div>"
        # Altert der Bestand, ist die Kette PC → Push → Übernahme gerissen.
        letzter = None
        try:
            letzter = _dt.datetime.fromisoformat(
                (meta.get("lauf_verlauf") or [])[-1]["zeit"])
        except (KeyError, IndexError, TypeError, ValueError):
            pass
        if letzter is not None and letzter.tzinfo is None:
            # Naiver Stempel: nicht mit aware-now verrechenbar — lieber als
            # „unbekannt" warnen, als den ganzen Dashboard-Bau zu kippen.
            letzter = None
        alter_tage = (None if letzter is None else
                      (_dt.datetime.now(_dt.timezone.utc) - letzter).days)
        if alter_tage is None or alter_tage > LOKALE_PFLEGE_MAX_TAGE:
            wann = (f"vor {alter_tage} Tagen" if alter_tage is not None
                    else "nie verzeichnet")
            wann_en = (f"{alter_tage} days ago" if alter_tage is not None
                       else "never recorded")
            pflege_html = ('<div class="healthwarn">'
                           + core._zs("⚠ Lokale Pflege überfällig",
                                 "⚠ Local maintenance overdue", tag="b")
                           + core._zs(f"Letzter abgeschlossener Lauf {wann} "
                                 f"(Schwelle {LOKALE_PFLEGE_MAX_TAGE} Tage). "
                                 f"Läuft der Timer auf dem Pflege-Rechner, "
                                 f"und geht sein Push durch?",
                                 f"Last completed run {wann_en} (threshold "
                                 f"{LOKALE_PFLEGE_MAX_TAGE} days). Is the "
                                 f"maintenance machine's timer running and "
                                 f"its push getting through?")
                           + "</div>") + pflege_html

    auf, zu, pille, balken, knopf = _kachel_rahmen(platform, schnappschuss)
    stand = core._fmt_dt(generated) if generated else "—"
    # generated_at frischt bei JEDEM Speichern auf — auch wenn der Host in
    # diesem Lauf ausgelassen wurde und kein einziger frischer Satz kam. „Daten-
    # stand heute" wäre dann eine Frische-Behauptung ohne Deckung. Deshalb bei
    # Sperre keine Datumszahl, sondern die Sperre benennen.
    if host_ausgelassen:
        stand_de = "Host derzeit gesperrt – in diesem Lauf keine frischen Daten"
        stand_en = "source currently blocked – no fresh data in this run"
    else:
        stand_de = f"Datenstand {stand}"
        stand_en = f"data as of {stand}"
    farbe, tagline, steckbrief = _steckbrief_teile(platform.key,
                                                   steckbriefe or {})
    punkt = _logo_chip(platform, schnappschuss, farbe) or (
        f'<span class="card-dot" style="background:{core._esc(farbe)}"></span>'
        if farbe else '<span class="card-dot weact"></span>')

    return f"""
    {auf}
      <div class="card-head">{punkt}{_plattformname(platform)}
        {pille}</div>
      {tagline}
      {core._openness_badge(platform)}
      <div class="card-stats">
        <div class="cs"><div class="n">{len(store)}</div>{core._zs("Petitionen", "Petitions", klasse="l", tag="div")}</div>
        <div class="cs"><div class="n">{laufend}</div>{core._zs("Laufend", "Active", klasse="l", tag="div")}</div>
        <div class="cs"><div class="n">{online - laufend}</div>{core._zs("Beendet", "Ended", klasse="l", tag="div")}</div>
        <div class="cs"><div class="n">{offline}</div>{core._zs("Offline", "Offline", klasse="l", tag="div")}</div>
        {kategorien}
      </div>
      <div class="completeness {comp_cls}">
        <div class="completeness__head">{core._zs("Abgearbeitet", "Processed")}
          {core._zs(comp_wert, comp_wert_en, tag="b")}</div>
        <div class="completeness__bar"><div class="completeness__fill" style="width:{pct}%"></div></div>
        {core._zs(comp_sub, comp_sub_en, klasse="completeness__sub")}
        {unbrauchbar_html}
      </div>
      {warn_html}
      {pflege_html}
      {steckbrief}
      {balken}
      <p class="card-sub">{core._zs(
          f"{new_count} neue Petition(en) im letzten Lauf · {stand_de}",
          f"{new_count} new petition(s) in the last run · {stand_en}")}</p>
      {knopf}
    {zu}"""


def _placeholder_card(platform: core.Platform, schnappschuss: bool = False) -> str:
    auf, zu, _pille, _balken, knopf = _kachel_rahmen(platform, schnappschuss,
                                                     extra_klasse=" placeholder")
    return f"""
    {auf}
      <div class="card-head"><span class="card-dot other"></span>{_plattformname(platform)}</div>
      {core._openness_badge(platform)}
      <div class="card-stats">
        <div class="cs"><div class="n">—</div>{core._zs("Petitionen", "Petitions", klasse="l", tag="div")}</div>
        <div class="cs"><div class="n">—</div>{core._zs("Laufend", "Active", klasse="l", tag="div")}</div>
        <div class="cs"><div class="n">—</div>{core._zs("Beendet", "Ended", klasse="l", tag="div")}</div>
        <div class="cs"><div class="n">—</div>{core._zs("Offline", "Offline", klasse="l", tag="div")}</div>
      </div>
      <p class="card-sub">{core._zs("Noch keine Daten – Scraper in Vorbereitung.",
                               "No data yet – scraper in preparation.")}</p>
      {knopf}
    {zu}"""


def _i18n_einsetzen(tmpl: str) -> str:
    """Die drei gemeinsamen Bausteine der Zweisprachigkeit in eine Vorlage
    setzen: Wähler, Stil, Skript. Jede Seite, die {{LANGSEL}}, {{LANGCSS}} und
    {{I18N}} enthält, ist damit umschaltbar."""
    return (tmpl.replace("{{LANGSEL}}", _THEMESEL + "\n    " + _LANGSEL)
                .replace("{{LANGCSS}}", _LANGSEL_CSS)
                .replace("{{FARBEN}}", _farben_css())
                .replace("{{I18N}}", _I18N_SCRIPT))


# --- Zuwachs je Tag --------------------------------------------------------
# Wie viele Petitionen an einem Tag dazugekommen sind, getrennt danach, ob sie
# über die Cloud oder über den Rechner des Nutzers kamen.
#
# ⚠️⚠️ Die Trennung nach Herkunft gibt es erst seit dem 17.9.2026 (Felder
# `herkunft` und `neu` je lauf_verlauf-Eintrag). Ältere Einträge sind NICHT
# nachträglich zuzuordnen — sie zählen als „unbekannt" und bekommen eine eigene
# Farbe. Wer sie stillschweigend als „Cloud" verbucht, erfindet Daten; wer sie
# weglässt, erfindet einen Einbruch. Beides wäre schlimmer als die graue Säule.
#
# ⚠️ VERLAUF_MAX deckelt die Reihe je Plattform auf 30 Läufe. Das ist eine
# Grenze in LÄUFEN, nicht in Tagen: schnelle Zweige decken damit weniger Tage ab
# als langsame. Ein Tag am linken Rand kann deshalb niedrig aussehen, weil dort
# nur noch die langsamen Plattformen hinreichen — darum steht die Zahl der
# beitragenden Zweige je Tag im Tooltip, und der Text unter dem Diagramm nennt
# den Effekt ausdrücklich.
_ZUWACHS_TAGE = 21          # Fensterbreite; mehr deckt VERLAUF_MAX nicht ab
_ZUWACHS_H = 120            # Höhe der Zeichenfläche in SVG-Einheiten


def _zuwachs_reihe(platforms: list, tage: int = _ZUWACHS_TAGE) -> dict:
    """Zuwachs je Tag und Herkunft, plus was daran unsicher ist."""
    jetzt = _dt.datetime.now(_dt.timezone.utc)
    erster = (jetzt - _dt.timedelta(days=tage - 1)).date()
    tage_map: dict = {}
    zweige_je_tag: dict = {}
    ohne_neu = 0            # Einträge im Fenster, die keine Zahl tragen
    mit_neu = 0
    frueheste_marke = None  # ab wann überhaupt erfasst wird

    for p in platforms:
        if not getattr(p, "is_live", False):
            continue
        try:
            meta = core.load_meta(p.data_file)
        except (OSError, ValueError):
            continue
        marke = _schema_zeit((meta or {}).get("verlauf_felder_ab"))
        if marke and (frueheste_marke is None or marke < frueheste_marke):
            frueheste_marke = marke
        for eintrag in ((meta or {}).get("lauf_verlauf") or []):
            zeit = _schema_zeit(eintrag.get("zeit"))
            if zeit is None:
                continue
            tag = zeit.astimezone(_dt.timezone.utc).date()
            if tag < erster or tag > jetzt.date():
                continue
            neu = core.verlauf_neu(eintrag)
            if neu is None:
                ohne_neu += 1
                continue
            mit_neu += 1
            if neu <= 0:
                zweige_je_tag.setdefault(tag, set()).add(p.key)
                tage_map.setdefault(tag, {})
                continue
            herkunft = core.verlauf_herkunft(eintrag)
            # lokal_cron und lokal_hand fallen für die Anzeige zusammen: den
            # Nutzer interessiert „von meinem Rechner", nicht welcher Startweg.
            spalte = ("ci" if herkunft == core.HERKUNFT_CI
                      else "unbekannt" if herkunft == core.HERKUNFT_UNBEKANNT
                      else "lokal")
            # ⚠️ setdefault MUSS auf einer eigenen Zeile stehen. In
            # `d.setdefault(k, {})[s] = d[k].get(s, 0) + n` wertet Python die
            # RECHTE Seite zuerst aus — `d[k]` läuft also, bevor setdefault den
            # Schlüssel anlegt, und wirft KeyError.
            eintraege_tag = tage_map.setdefault(tag, {})
            eintraege_tag[spalte] = eintraege_tag.get(spalte, 0) + neu
            zweige_je_tag.setdefault(tag, set()).add(p.key)

    reihe = []
    for i in range(tage):
        tag = (jetzt - _dt.timedelta(days=tage - 1 - i)).date()
        werte = tage_map.get(tag, {})
        reihe.append({
            "tag": tag,
            "ci": werte.get("ci", 0),
            "lokal": werte.get("lokal", 0),
            "unbekannt": werte.get("unbekannt", 0),
            "summe": sum(werte.values()),
            "zweige": len(zweige_je_tag.get(tag, ())),
            # Vor der Grenzmarke wurde gar nicht erfasst — das ist etwas
            # anderes als „an dem Tag kam nichts".
            "vor_erfassung": bool(frueheste_marke
                                  and tag < frueheste_marke.astimezone(
                                      _dt.timezone.utc).date()),
        })
    return {"reihe": reihe, "ohne_neu": ohne_neu, "mit_neu": mit_neu,
            "marke": frueheste_marke, "jetzt": jetzt}


def _zuwachs_diagramm(platforms: list) -> str:
    """Säulendiagramm des Tageszuwachses, gestapelt nach Herkunft."""
    daten = _zuwachs_reihe(platforms)
    reihe = daten["reihe"]
    hoechst = max((z["summe"] for z in reihe), default=0)
    breite, luecke = 34, 6
    gesamt_b = len(reihe) * (breite + luecke)
    teile = []

    if hoechst == 0:
        # ⚠️ Kein Balken heißt hier NICHT „kein Zuwachs" — meist heißt es, dass
        # die Zählung gerade erst begonnen hat. Das muss dastehen.
        teile.append(core._zs(
            "Noch keine Zahlen im Fenster. Die Zählung je Lauf beginnt mit dem "
            "ersten Lauf nach dem 17.9.2026 — vorher wurde nicht erfasst.",
            "No figures in this window yet. Per-run counting starts with the "
            "first run after 17 Sept 2026 — before that nothing was recorded.",
            tag="p", klasse="zuwachs-leer"))
    else:
        for i, z in enumerate(reihe):
            x = i * (breite + luecke)
            unten = _ZUWACHS_H
            if z["vor_erfassung"]:
                teile.append(f'<rect class="zw-vor" x="{x}" y="0" '
                             f'width="{breite}" height="{_ZUWACHS_H}"/>')
            for spalte, klasse in (("ci", "zw-ci"), ("lokal", "zw-lokal"),
                                   ("unbekannt", "zw-unbek")):
                wert = z[spalte]
                if wert <= 0:
                    continue
                h = max(2, round(wert / hoechst * (_ZUWACHS_H - 4)))
                unten -= h
                teile.append(f'<rect class="{klasse}" x="{x}" y="{unten}" '
                             f'width="{breite}" height="{h}"><title>'
                             f'{core._esc(z["tag"].strftime("%d.%m."))}: {wert}'
                             f'</title></rect>')
            if i % 3 == 0 or i == len(reihe) - 1:
                teile.append(f'<text class="zw-tag" x="{x + breite / 2}" '
                             f'y="{_ZUWACHS_H + 13}" text-anchor="middle">'
                             f'{z["tag"].strftime("%d.%m.")}</text>')

    # Was an den Zahlen unsicher ist, steht unter dem Bild — nicht darin.
    hinweise = []
    if daten["ohne_neu"]:
        hinweise.append(core._zs(
            f"{daten['ohne_neu']} Lauf/Läufe im Fenster tragen keine Zahl "
            f"(vor der Umstellung) und fehlen deshalb in den Säulen.",
            f"{daten['ohne_neu']} run(s) in this window carry no figure "
            f"(from before the change) and are therefore missing from the bars.",
            tag="li"))
    hinweise.append(core._zs(
        "Die Reihe endet, wo die gespeicherten Läufe enden — je Plattform "
        "höchstens 30. Schnelle Zweige reichen deshalb weniger Tage zurück als "
        "langsame; ein niedriger Tag am linken Rand kann daran liegen.",
        "The series ends where the stored runs end — at most 30 per platform. "
        "Fast branches therefore reach back fewer days than slow ones; a low "
        "day at the left edge may be down to that.", tag="li"))
    hinweise.append(core._zs(
        "Grau = Läufe ohne festgehaltene Herkunft. Sie nachträglich einer "
        "Seite zuzuschlagen wäre geraten, nicht gemessen.",
        "Grey = runs with no recorded origin. Assigning them to one side "
        "afterwards would be guesswork, not measurement.", tag="li"))

    svg = ""
    if hoechst:
        svg = (f'<div class="zuwachs-scroll"><svg viewBox="0 0 {gesamt_b} '
               f'{_ZUWACHS_H + 18}" xmlns="http://www.w3.org/2000/svg" '
               f'role="img" aria-label="'
               + core._esc("Zuwachs je Tag, gestapelt nach Herkunft") + '">'
               + "".join(teile) + '</svg></div>')
    else:
        svg = "".join(teile)

    return (
        '<details class="schema zuwachs">\n'
        '  <summary>' + core._zs("Zuwachs je Tag", "Growth per day") + '</summary>\n'
        '  <div class="schema-body">\n'
        '    <p class="schema-hint">'
        + core._zs(f"Neue Petitionen der letzten {_ZUWACHS_TAGE} Tage, getrennt "
              "danach, ob sie über die Cloud oder über den Rechner kamen.",
              f"New petitions over the last {_ZUWACHS_TAGE} days, split by "
              "whether they arrived via the cloud or via the computer.")
        + '</p>\n'
        '    <p class="zw-legende">'
        + '<span class="zw-punkt zw-ci"></span>' + core._zs("Cloud", "Cloud")
        + '<span class="zw-punkt zw-lokal"></span>' + core._zs("Rechner", "Computer")
        + '<span class="zw-punkt zw-unbek"></span>'
        + core._zs("Herkunft nicht erfasst", "origin not recorded")
        + '</p>\n    ' + svg + '\n'
        '    <ul class="zw-hinweise">' + "".join(hinweise) + '</ul>\n'
        '  </div>\n'
        '</details>'
    )


# --- Ablaufschema ----------------------------------------------------------
# Eine Seite, auf der Außenstehende sehen, was in welcher Reihenfolge läuft.
# Kuratiert aus einer Vollkartierung des Codes (70 Knoten, jeder mit Beleg) auf
# 25 Knoten in fünf Bahnen — mehr passt nicht lesbar auf eine Seite. Was hier
# fehlt, fehlt absichtlich.
#
# Die BAHNEN sind der eigentliche Erkenntnisgewinn: sie sagen, WO etwas läuft.
# Genau das ahnt von außen niemand — sechs Zweige laufen ausschließlich auf dem
# Rechner des Nutzers, weil ihre Quellen Rechenzentren per WAF aussperren.
#
# ⚠️ Inline-SVG ohne Fremdabhängigkeit (kein Mermaid, kein CDN): die Seite wird
# als Schnappschuss nach webapp/ gebaut und in die APK gebündelt, sie muss also
# offline funktionieren. Farben ausschließlich aus den vorhandenen Variablen
# ({{FARBEN}}), damit das Schema den Themenwechsel hell/dunkel mitmacht.
# ⚠️ Jeder Text über _zs(), sonst bleibt das Schema beim Sprachwechsel deutsch.

# ----------------------------------------------------------------------------
# Zustand der Ablauf-Punkte
# ----------------------------------------------------------------------------
# ⚠️⚠️ Die Grenze, die diesen ganzen Abschnitt bestimmt: das Dashboard auf
# GitHub Pages ist ein SCHNAPPSCHUSS. Er entsteht IM CI-Lauf (publish.py ruft
# write_dashboard(schnappschuss=True)) und liegt danach unverändert herum, bis
# der nächste Lauf ihn ersetzt — heute zweimal am Tag. Daraus folgt dreierlei:
#
#   1. „läuft gerade" darf im Schnappschuss NICHT stehen. Es wäre in der
#      Sekunde falsch, in der der Lauf endet — und gelesen wird die Seite fast
#      nur danach. Nur die Server-Fassung (monitor.py --serve) hat über
#      /status echten Live-Zustand.
#   2. Der Schnappschuss kann den lokalen systemd-Timer NICHT sehen. Er
#      entsteht in der GitHub-Cloud; der Rechner des Nutzers ist von dort
#      unerreichbar. Was der lokale Lauf getan hat, weiß diese Seite
#      ausschließlich aus dem, was er in die Bestände geschrieben hat.
#   3. Ein toter Lauf kann seinen eigenen Tod nicht melden. Hört das CI auf,
#      entsteht kein neuer Schnappschuss — die alte Seite bleibt liegen und
#      behauptet weiter, was am letzten guten Tag stimmte. Dagegen hilft nur
#      eine Uhr, die NICHT zur Anlage gehört: die des Lesers. Deshalb trägt
#      die Seite ihren Bauzeitpunkt maschinenlesbar mit und rechnet das Alter
#      im Browser aus (siehe _SCHEMA_STANDSKRIPT).
#
# ⚠️ Gemessen am 17.9.2026, nicht angenommen: laufzeiten.tsv und
# ci-laufzeiten.tsv liegen im Cron-Klon und sind gitignoriert (.gitignore
# Z. 16/17). Im CI-Lauf existieren sie NICHT. Auf ihnen darf hier deshalb
# nichts stehen, sonst wäre die Anzeige auf Pages dauerhaft leer und lokal
# gefüllt — der schlimmste aller Fälle, weil er beim Entwickeln gut aussieht.
#
# Belegbar ist genau das, was in den Beständen steht; die wandern als Datei
# mit und werden im CI aus dem Actions-Cache zurückgeholt.

# Erwartungsfenster des Sammellaufs: scrape.yml startet 03:17 und 15:17 UTC,
# also alle 12 h. Ein Lauf braucht im Median 5,2 h (siehe
# [[pm_laufzeiten_protokoll]]), der Abschluss-Save liegt also gegen 08:30 bzw.
# 20:30 UTC. 36 h sind damit drei verpasste Fenster — auffällig, aber noch
# erklärbar; 72 h sind sechs und damit ein Ausfall.
SAMMELLAUF_AUFFAELLIG_H = 36
SAMMELLAUF_AUSFALL_H = 72


def _schema_zeit(wert) -> "_dt.datetime | None":
    """Ein ISO-Zeitstempel aus einem Bestand als aware datetime — oder None.

    ⚠️ Nie mit einem Rückfall auf „jetzt" oder auf das Dateidatum: ein
    unlesbarer Zeitstempel ist „unbekannt" und muss als solcher durchschlagen.
    Ein Rückfall auf jetzt machte aus jedem kaputten Feld einen frischen Lauf."""
    if not isinstance(wert, str) or not wert:
        return None
    try:
        d = _dt.datetime.fromisoformat(wert)
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=_dt.timezone.utc)


def _schema_letzter_lauf(meta: dict) -> "_dt.datetime | None":
    """Der letzte ABGESCHLOSSENE Lauf einer Plattform.

    ⚠️⚠️ Quelle ist ``lauf_verlauf``, NICHT ``generated_at``. generated_at
    frischt bei JEDER Zwischenspeicherung auf, auch wenn kein einziger frischer
    Satz ankam — ein komplett gesperrter Host sah dadurch grün und taufrisch
    aus. Ein Eintrag in lauf_verlauf entsteht dagegen nur beim Abschluss-Save
    (save_store mit quiet=False), ist also ein echter Lauf-Beleg."""
    verlauf = meta.get("lauf_verlauf")
    if not isinstance(verlauf, list) or not verlauf:
        return None
    letzter = verlauf[-1]
    if not isinstance(letzter, dict):
        return None
    return _schema_zeit(letzter.get("zeit"))


def _schema_fakten(platforms: list) -> dict:
    """Alle Belege für das Ablaufschema, einmal aus den Beständen gelesen.

    Gibt ausdrücklich auch zurück, was NICHT belegbar ist (``ohne_verlauf``) —
    eine Plattform ohne lauf_verlauf ist „unbekannt", nicht „null Läufe"."""
    jetzt = _dt.datetime.now(_dt.timezone.utc)
    f = {
        "jetzt": jetzt,
        "cloud": None,        # jüngster Lauf der NICHT lokal gepflegten Zweige
        "lokal": None,        # jüngster Lauf der LOKALE_PFLEGE-Zweige
        "changeorg": None,
        "gesperrt": [],       # Plattform-Schlüssel mit ausgelassenem Host
        "ohne_verlauf": 0,    # live, aber ohne einen einzigen Abschluss-Beleg
        "live": 0,
        "herkunft_bekannt": False,
    }
    for p in platforms:
        if not getattr(p, "is_live", False):
            continue
        f["live"] += 1
        try:
            meta = core.load_meta(p.data_file)
        except (OSError, ValueError):
            continue
        key = getattr(p, "key", "")
        # Gesperrter Host: das Kennzeichen ist der BEFUND, nicht available == 0.
        # eko trug 39 verfügbare Sätze bei gesperrtem Host; nur europarl stand
        # auf 0. Wer auf die Null prüft, übersieht die Sperre fast überall.
        if any(isinstance(b, dict) and b.get("thema") == core.THEMA_HOST_AUSGELASSEN
               for b in (meta.get("befunde") or [])):
            f["gesperrt"].append(key)
        letzter = _schema_letzter_lauf(meta)
        if letzter is None:
            f["ohne_verlauf"] += 1
            continue
        # ⚠️ Das Feld „herkunft" (ci/lokal) entsteht parallel in einer anderen
        # Sitzung. Es ist hier NICHT vorausgesetzt: ohne das Feld trennen wir
        # nach dem, was ohnehin feststeht — die LOKALE_PFLEGE-Zweige kann
        # die Cloud gar nicht holen, alle anderen holt sie. Das ist gröber als
        # eine echte Herkunft, aber es ist wahr. Sobald das Feld da ist, wird
        # es zusätzlich ausgewertet und die Anzeige genauer.
        verlauf = meta.get("lauf_verlauf") or []
        if isinstance(verlauf[-1], dict) and verlauf[-1].get("herkunft"):
            f["herkunft_bekannt"] = True
        eimer = "lokal" if key in LOKALE_PFLEGE else "cloud"
        if f[eimer] is None or letzter > f[eimer]:
            f[eimer] = letzter
        if key.startswith("changeorg"):
            if f["changeorg"] is None or letzter > f["changeorg"]:
                f["changeorg"] = letzter
    return f


def _schema_stufe(letzter, jetzt, auffaellig_h, ausfall_h) -> str:
    """Zustandsstufe aus dem Alter eines Belegs.

    ``unbekannt`` ist ausdrücklich KEINE Zwischenstufe zwischen gut und
    schlecht, sondern eine eigene Aussage: wir haben keinen Beleg."""
    if letzter is None:
        return "unbekannt"
    stunden = (jetzt - letzter).total_seconds() / 3600.0
    if stunden > ausfall_h:
        return "ausfall"
    if stunden > auffaellig_h:
        return "auffaellig"
    return "frisch"


def _schema_alter(letzter, jetzt) -> tuple:
    """Alter als zweisprachiges Wortpaar — grob, aber nie beschönigend."""
    if letzter is None:
        return ("Zeitpunkt unbekannt", "time unknown")
    sek = max(0, int((jetzt - letzter).total_seconds()))
    std, tage = sek // 3600, sek // 86400
    if tage >= 2:
        return (f"vor {tage} Tagen", f"{tage} days ago")
    if std >= 2:
        return (f"vor {std} Stunden", f"{std} hours ago")
    return ("vor unter 2 Stunden", "less than 2 hours ago")


def _schema_datum(letzter) -> str:
    """Der Beleg-Zeitpunkt als kurzes, sprachneutrales Datum (UTC)."""
    if letzter is None:
        return "—"
    return letzter.astimezone(_dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _schema_naechster_taeglich(jetzt, zeiten) -> "_dt.datetime":
    """Nächster Termin aus festen UTC-Uhrzeiten (Stunde, Minute)."""
    kandidaten = []
    for tag in (0, 1):
        basis = (jetzt + _dt.timedelta(days=tag)).date()
        for std, minute in zeiten:
            kandidaten.append(_dt.datetime.combine(
                basis, _dt.time(std, minute), tzinfo=_dt.timezone.utc))
    return min(k for k in kandidaten if k > jetzt)


def _schema_naechster_montag(jetzt, std, minute) -> "_dt.datetime":
    """Nächster Montagstermin (UTC) — für den Wochenbericht."""
    ziel = _dt.datetime.combine(jetzt.date(), _dt.time(std, minute),
                                tzinfo=_dt.timezone.utc)
    vor = (0 - jetzt.weekday()) % 7
    if vor == 0 and ziel <= jetzt:
        vor = 7
    return ziel + _dt.timedelta(days=vor)


_SCHEMA_CSS = """
    details.schema{margin-top:28px;background:var(--surface);
        border:1px solid var(--line);border-radius:14px;padding:0}
    details.schema>summary{cursor:pointer;padding:16px 20px;font-weight:700;
        list-style:none;display:flex;align-items:center;gap:10px}
    details.schema>summary::-webkit-details-marker{display:none}
    details.schema>summary::before{content:"▸";color:var(--indigo);
        font-size:13px;transition:transform .15s}
    details.schema[open]>summary::before{transform:rotate(90deg)}
    details.schema>summary:hover{color:var(--indigo)}
    details.schema>summary:focus-visible{outline:2px solid var(--indigo);
        outline-offset:-2px}
    .schema-body{padding:0 20px 20px}
    /* Auf schmalen Schirmen seitlich scrollbar statt gestaucht: ein
       Flussdiagramm, das auf 380px zusammengequetscht wird, ist unlesbar. */
    .schema-scroll{overflow-x:auto;-webkit-overflow-scrolling:touch}
    /* color setzt currentColor für die Pfeilspitzen. Das MUSS hier stehen und
       nicht als Präsentationsattribut am <g>: dort sind CSS-Variablen nicht
       erlaubt, var(--muted) bliebe wirkungslos und die Spitzen erbten die
       Schriftfarbe. */
    .schema-scroll>svg{display:block;width:100%;min-width:900px;height:auto;
        color:var(--muted)}
    .schema-hint{color:var(--muted);font-size:12px;margin:0 0 10px}
    .schema dl{margin:16px 0 0;font-size:13px}
    .schema dt{font-weight:650;margin-top:12px}
    .schema dd{margin:2px 0 0;color:var(--muted)}
    .schema .marke{display:inline-block;width:17px;height:17px;line-height:16px;
        text-align:center;border:1px solid var(--indigo);border-radius:50%;
        color:var(--indigo);font-size:10px;font-weight:700;margin-right:6px}
    .s-lane{fill:var(--bg)}
    .s-lbl{fill:var(--muted);font-size:10px;font-weight:600;letter-spacing:.06em}
    .s-box{fill:var(--surface);stroke:var(--line);stroke-width:1}
    .s-run{fill:var(--surface);stroke:var(--indigo);stroke-width:1.4}
    .s-trig{fill:none;stroke:var(--muted);stroke-width:1;stroke-dasharray:3 2}
    .s-ttl{fill:var(--ink);font-size:11.5px;font-weight:600}
    .s-sub{fill:var(--muted);font-size:10px}
    .s-ln{stroke:var(--muted);stroke-width:1.3;fill:none}
    .s-lnd{stroke:var(--muted);stroke-width:1.2;fill:none;stroke-dasharray:4 3;
        opacity:.75}
    .s-note{fill:var(--indigo);font-size:9px;font-weight:700}
    .s-nc{fill:none;stroke:var(--indigo);stroke-width:1}
    /* Zustandsstreifen am linken Rand eines Knotens. Bewusst ein Streifen und
       keine Einfärbung der Fläche: die Kästen tragen schon Titel, Untertitel
       und teils ein Merkzeichen — eine vierte farbige Fläche machte das
       Diagramm unlesbar. Der Streifen kollidiert mit keinem Text.
       ⚠️ Farbe ist hier NIE die einzige Aussage: jeder Knoten mit Streifen
       trägt zusätzlich einen <title>-Tooltip im Klartext, und die Tabelle
       unter dem Diagramm sagt dasselbe noch einmal in ganzen Sätzen. */
    .s-z-frisch{fill:var(--online)}
    .s-z-auffaellig{fill:var(--grow)}
    .s-z-ausfall{fill:var(--offline)}
    .s-z-unbekannt{fill:var(--muted);opacity:.45}
    /* „Plan" ist KEIN Zustand — der Punkt hat hier keinen Beleg, nur einen
       Fahrplan. Deshalb sichtbar anders: schmal, blass, ohne Ampelfarbe. */
    .s-z-plan{fill:var(--line)}
    /* Der Stand-Streifen in der Zusammenfassung: immer sichtbar, auch
       zugeklappt. Er trägt die einzige Angabe, die einen toten Lauf verrät. */
    .schema-stand{margin-left:auto;display:flex;align-items:center;gap:8px;
        font-weight:500;font-size:12px;color:var(--muted)}
    .schema-stand b{font-weight:650;font-variant-numeric:tabular-nums}
    .schema-stand.ist-alt{color:var(--warn-ink)}
    .schema-punkt{width:9px;height:9px;border-radius:50%;flex:0 0 auto;
        background:var(--muted)}
    .schema-stand.ist-frisch .schema-punkt{background:var(--online)}
    .schema-stand.ist-alt .schema-punkt{background:var(--offline)}
    /* Zustandstabelle. Als Liste aus Zeilen statt <table>: auf 380px bricht
       eine vierspaltige Tabelle entweder um oder scrollt, beides schlechter
       als gestapelte Blöcke. */
    .zust{margin:18px 0 0;display:grid;gap:10px}
    .zust h4{margin:0 0 2px;font-size:13px}
    .zust-z{border:1px solid var(--line);border-radius:10px;padding:10px 12px;
        border-left-width:4px}
    .zust-z.z-frisch{border-left-color:var(--online)}
    .zust-z.z-auffaellig{border-left-color:var(--grow)}
    .zust-z.z-ausfall{border-left-color:var(--offline)}
    .zust-z.z-unbekannt{border-left-color:var(--muted)}
    .zust-z.z-plan{border-left-color:var(--line)}
    .zust-k{font-size:12px;color:var(--muted);margin:0 0 3px}
    .zust-t{font-size:13px;font-weight:650;margin:0 0 4px}
    .zust-s{font-size:12.5px;margin:0;line-height:1.45}
    .zust-q{font-size:11.5px;color:var(--muted);margin:5px 0 0}
    .zust-q b{font-weight:650}
    /* Der Warnsatz, der die Grenze der ganzen Anzeige benennt. Er steht
       bewusst NICHT klein und grau. */
    .schema-grenze{margin:14px 0 0;padding:10px 12px;border-radius:10px;
        background:var(--info-bg);color:var(--info-ink);
        border:1px solid var(--info-line);font-size:12.5px;line-height:1.45}
    /* --- Zuwachs je Tag --- */
    .zuwachs-scroll{overflow-x:auto;-webkit-overflow-scrolling:touch}
    .zuwachs-scroll>svg{display:block;width:100%;min-width:640px;height:auto}
    .zw-ci{fill:var(--indigo)}
    .zw-lokal{fill:var(--ink);opacity:.62}
    .zw-unbek{fill:var(--muted);opacity:.38}
    /* Streifen für Tage VOR der Erfassung — bewusst kein leerer Balken, sonst
       liest man „nichts dazugekommen", wo „nicht gemessen" gilt. */
    .zw-vor{fill:var(--muted);opacity:.07}
    .zw-tag{fill:var(--muted);font-size:9px}
    .zw-legende{display:flex;flex-wrap:wrap;align-items:center;gap:6px 16px;
        color:var(--muted);font-size:12px;margin:0 0 10px}
    .zw-punkt{width:11px;height:11px;border-radius:3px;display:inline-block;
        margin-right:-10px}
    span.zw-punkt.zw-ci{background:var(--indigo)}
    span.zw-punkt.zw-lokal{background:var(--ink);opacity:.62}
    span.zw-punkt.zw-unbek{background:var(--muted);opacity:.38}
    .zw-hinweise{color:var(--muted);font-size:12px;margin:12px 0 0;
        padding-left:18px}
    .zw-hinweise li{margin-top:5px}
    .zuwachs-leer{color:var(--muted);font-size:13px;margin:0}
"""


# ⚠️⚠️ Das einzige Stück dieser Seite, das einen STILLSTAND der ganzen Anlage
# aufdecken kann — und der einzige Grund, warum hier überhaupt Skript steht.
#
# Alles andere auf dieser Seite stammt aus dem Lauf, der sie erzeugt hat. Hört
# der Lauf auf, entsteht kein neuer Schnappschuss: die alte Datei bleibt auf
# Pages liegen und behauptet in alle Ewigkeit, was am letzten guten Tag stimmte.
# Eine serverseitig eingesetzte Altersangabe wäre dagegen wirkungslos, denn sie
# altert ja nicht mit. Gebraucht wird eine Uhr, die NICHT zur Anlage gehört —
# und die einzige erreichbare ist die des Lesers.
#
# Deshalb: Bauzeitpunkt als data-stand mitgeben, Alter im Browser rechnen.
# Ohne Netz, ohne Server, ohne Abruf — das funktioniert auch offline.
#
# ⚠️ Das Skript schreibt data-de UND data-en und erst dann den Text. Der
# Sprachumschalter am Dateiende läuft NACH diesem Skript und setzt textContent
# aus genau diesen Attributen; wer nur textContent setzte, dessen Angabe wäre
# beim ersten Sprachwechsel wieder weg.
_SCHEMA_STANDSKRIPT = """<script>
(function(){
  var el = document.getElementById("schema-stand");
  var ziel = document.getElementById("schema-stand-text");
  if (!el || !ziel) return;
  var t = Date.parse(el.getAttribute("data-stand") || "");
  if (!t) return;
  // Negative Werte kommen vor: die Uhr des Lesers kann nachgehen. Dann ist
  // "0" die ehrlichste Aussage, nicht eine Zukunftsangabe.
  var std = Math.max(0, (Date.now() - t) / 3600000);
  var auff = parseFloat(el.getAttribute("data-auff")) || 36;
  var aus  = parseFloat(el.getAttribute("data-aus"))  || 72;
  var tage = Math.floor(std / 24), de, en;
  if (tage >= 2)      { de = "vor " + tage + " Tagen";  en = tage + " days ago"; }
  else if (std >= 2)  { de = "vor " + Math.floor(std) + " Stunden";
                        en = Math.floor(std) + " hours ago"; }
  else                { de = "vor unter 2 Stunden";     en = "less than 2 hours ago"; }
  var wann = new Date(t).toLocaleString();
  var stufe = std > aus ? "ausfall" : (std > auff ? "auffaellig" : "frisch");
  var vde = "Stand " + wann + " \\u00b7 " + de;
  var ven = "As of " + wann + " \\u00b7 " + en;
  if (stufe !== "frisch") {
    vde += " \\u2014 \\u00fcberf\\u00e4llig: es sollte zweimal am Tag eine "
         + "neue Seite geben. Der Lauf steht vermutlich still.";
    ven += " \\u2014 overdue: a new page is due twice a day. The run has "
         + "probably stopped.";
  }
  function setz(k, a, b){
    if (!k) return;
    k.setAttribute("data-de", a);
    k.setAttribute("data-en", b);
    k.textContent =
      (document.documentElement.getAttribute("lang") === "en") ? b : a;
  }
  setz(ziel, vde, ven);
  el.className = "schema-stand " + (stufe === "frisch" ? "ist-frisch" : "ist-alt");
  var zeile = document.getElementById("zust-seite");
  if (zeile) {
    zeile.className = "zust-z z-" + stufe;
    setz(document.getElementById("zust-seite-alter"),
         "Gebaut " + wann + " \\u00b7 " + de + ".",
         "Built " + wann + " \\u00b7 " + en + ".");
  }
})();
</script>"""


# Öffentliche REST-API von GitHub. Kein Token: das Repo ist öffentlich, und
# ein Token in einer statischen Seite wäre ein verschenktes Geheimnis.
# ⚠️ Gemessen am 17.9.2026, nicht angenommen:
#   · access-control-allow-origin: *  → aus dem Browser abrufbar.
#   · 60 Abrufe je Stunde und IP, unangemeldet. Deshalb HÖCHSTENS ein Abruf je
#     Seitenaufruf, Ergebnis in sessionStorage.
#   · per_page=30 über alle Workflows = 484 KB. Eine einzelne Workflow-Abfrage
#     mit per_page=1 = 17 KB roh, 2,7 KB gzip. Nur die wird benutzt.
_SCHEMA_API = ("https://api.github.com/repos/PetitionsManager/petitionsmanager"
               "/actions/workflows/scrape.yml/runs"
               "?per_page=1&exclude_pull_requests=true")

# ⚠️⚠️ Live-Abfrage — die Aufwertung, NICHT der Boden.
#
# Der gebackene Zustand bleibt in jedem Fehlerfall stehen und behält seine
# Farbe. Das ist die zentrale Eigenschaft: eine kaputte Abfrage darf einen
# echten Ausfall niemals zudecken. Deshalb gibt es drei streng getrennte
# Darstellungen — gebacken (mit Bauzeit), live (mit Abrufzeit), nicht
# ermittelbar (mit Grund) — und die Live-Zeile überschreibt nie die gebackene.
#
# ⚠️ Der teure Vorgänger-Fehler, der sich hier NICHT wiederholen darf: der
# Schnappschuss fragte früher alle 2 s /status ab, bekam GitHubs 404-Seite mit
# 5.442 B und verschluckte sie still — rund 9,8 MB je Stunde. Gegenmittel hier:
# genau ein Abruf je Seitenaufruf, kein Intervall, kein Wiederholen nach einem
# Fehlschlag, Abbruch nach 6 s, und bei erschöpftem Limit eine Sperre für die
# ganze Sitzung.
#
# ⚠️ Offline ist der Normalfall, nicht die Ausnahme: die Seite wird auch ohne
# Netz gelesen. navigator.onLine === false überspringt den Abruf sofort — es
# bleibt kein Platzhalter stehen und nichts lädt endlos.
_SCHEMA_LIVESKRIPT = """<script>
(function(){
  var zeile = document.getElementById("zust-live");
  var text  = document.getElementById("zust-live-text");
  var quelle = document.getElementById("streifen-quelle");
  if (!zeile || !text) return;
  var API = "__API__", SCHL = "pm-schema-live", SPERRE = "pm-schema-live-stopp";
  var AUFF = 36, AUS = 72;

  function setz(k, de, en){
    if (!k) return;
    k.setAttribute("data-de", de);
    k.setAttribute("data-en", en);
    k.textContent =
      (document.documentElement.getAttribute("lang") === "en") ? en : de;
  }
  // Ein Fehlschlag faerbt die Zeile NEUTRAL, nie gruen und nie rot: ueber den
  // Lauf sagt er nichts. Rot waere eine Falschmeldung ueber die Anlage, gruen
  // erst recht. Der gebackene Zustand daneben bleibt unberuehrt stehen.
  function nichtErmittelbar(de, en){
    zeile.className = "zust-z z-unbekannt";
    setz(text, "Nicht ermittelbar: " + de
         + " Der Zustand oben bleibt der gebackene.",
         "Not available: " + en + " The state above remains the baked one.");
  }
  function zeitwort(std){
    var t = Math.floor(std / 24);
    if (t >= 2) return ["vor " + t + " Tagen", t + " days ago"];
    if (std >= 2) return ["vor " + Math.floor(std) + " Stunden",
                          Math.floor(std) + " hours ago"];
    return ["vor unter 2 Stunden", "less than 2 hours ago"];
  }

  function zeige(d, abgerufen, ausSpeicher){
    var r = (d && d.workflow_runs && d.workflow_runs[0]) || null;
    if (!r || typeof r.status !== "string") {
      nichtErmittelbar("GitHub hat geantwortet, aber nicht in der erwarteten "
                       + "Form.",
                       "GitHub answered, but not in the expected shape.");
      return;
    }
    var wann = new Date(abgerufen).toLocaleTimeString();
    var vor = ausSpeicher ? " (aus dem Zwischenspeicher dieser Sitzung)" : "";
    var vorEn = ausSpeicher ? " (from this session's cache)" : "";
    var nr = r.run_number ? "#" + r.run_number : "";
    var laeuft = (r.status === "in_progress" || r.status === "queued");
    var stufe, de, en;
    if (laeuft) {
      // „laeuft gerade" steht NUR hier: live gemessen, mit Abrufzeit daneben.
      // Im gebackenen Text darf es nie stehen — dort waere es in der Sekunde
      // falsch, in der der Lauf endet.
      var seit = new Date(r.run_started_at || r.created_at).toLocaleTimeString();
      stufe = "frisch";
      de = "Lauf " + nr + " laeuft gerade, gestartet " + seit + ".";
      en = "Run " + nr + " is running right now, started " + seit + ".";
    } else {
      var ende = Date.parse(r.updated_at || r.created_at);
      var std = Math.max(0, (Date.now() - ende) / 3600000);
      var w = zeitwort(std);
      var gut = (r.conclusion === "success");
      stufe = !gut ? "ausfall"
              : (std > AUS ? "ausfall" : (std > AUFF ? "auffaellig" : "frisch"));
      de = "Letzter Lauf " + nr + ": " + (gut ? "erfolgreich" : "FEHLGESCHLAGEN ("
           + (r.conclusion || "unklar") + ")") + ", " + w[0] + ".";
      en = "Last run " + nr + ": " + (gut ? "succeeded" : "FAILED ("
           + (r.conclusion || "unknown") + ")") + ", " + w[1] + ".";
      if (!gut) {
        de += " Das ist der Grund, warum nichts Frisches ankommt.";
        en += " That is why nothing fresh is arriving.";
      }
    }
    zeile.className = "zust-z z-" + stufe;
    setz(text, de + " Abgerufen " + wann + vor + ".",
         en + " Fetched at " + wann + vorEn + ".");
    // Erst JETZT duerfen die Streifen im Bild live bedeuten - und die
    // Bildunterschrift sagt in derselben Sekunde, dass sie es tun.
    var knoten = document.querySelectorAll('[data-lg="sammellauf"] rect[class^="s-z-"]');
    for (var i = 0; i < knoten.length; i++) knoten[i].setAttribute("class", "s-z-" + stufe);
    setz(quelle,
         "Streifen im Bild: Live-Stand der Cloud-Kette, abgerufen " + wann
         + ". Die Bahn „Auf deinem Rechner\\u201c bleibt gebacken.",
         "Stripes in the diagram: live state of the cloud chain, fetched at "
         + wann + ". The „on your computer\\u201c lane stays baked.");
  }

  // --- Ab hier die Fehlerfaelle, jeder mit eigener Anzeige ----------------
  try {
    if (sessionStorage.getItem(SPERRE)) {
      nichtErmittelbar("Die Abrufgrenze von GitHub ist erreicht (60 Abrufe je "
                       + "Stunde und Adresse).",
                       "GitHub's rate limit is reached (60 requests per hour "
                       + "per address).");
      return;
    }
    var roh = sessionStorage.getItem(SCHL);
    if (roh) {
      var c = JSON.parse(roh);
      zeige(c.d, c.t, true);
      return;
    }
  } catch (e) {}

  if (navigator.onLine === false) {
    nichtErmittelbar("Kein Netz — der Abruf wurde gar nicht erst versucht.",
                     "No network — the request was not even attempted.");
    return;
  }
  if (!window.fetch || !window.AbortController) {
    nichtErmittelbar("Dieser Browser kann die Abfrage nicht ausfuehren.",
                     "This browser cannot perform the query.");
    return;
  }
  var ab = new AbortController();
  var uhr = setTimeout(function(){ ab.abort(); }, 6000);
  fetch(API, {signal: ab.signal, headers: {"Accept": "application/vnd.github+json"}})
    .then(function(r){
      clearTimeout(uhr);
      if (r.status === 403 || r.status === 429) {
        // Nach einem erschoepften Limit NICHT wiederholen - sonst ist die
        // Seite die Ursache ihres eigenen Fehlers.
        var rest = r.headers.get("x-ratelimit-remaining");
        try { if (rest === "0") sessionStorage.setItem(SPERRE, "1"); } catch (e) {}
        var bis = r.headers.get("x-ratelimit-reset");
        var wann = bis ? new Date(parseInt(bis, 10) * 1000).toLocaleTimeString() : "";
        nichtErmittelbar("Die Abrufgrenze von GitHub ist erreicht (60 je Stunde "
                         + "und Adresse)." + (wann ? " Wieder frei ab " + wann + "." : ""),
                         "GitHub's rate limit is reached (60 per hour per "
                         + "address)." + (wann ? " Free again at " + wann + "." : ""));
        return null;
      }
      if (!r.ok) {
        nichtErmittelbar("GitHub antwortete mit " + r.status + ".",
                         "GitHub answered with " + r.status + ".");
        return null;
      }
      return r.json();
    })
    .then(function(d){
      if (!d) return;
      var t = Date.now();
      try { sessionStorage.setItem(SCHL, JSON.stringify({d: d, t: t})); } catch (e) {}
      zeige(d, t, false);
    })
    .catch(function(e){
      clearTimeout(uhr);
      var abgebrochen = (e && e.name === "AbortError");
      nichtErmittelbar(
        abgebrochen ? "Der Abruf hat laenger als 6 Sekunden gebraucht und wurde "
                      + "abgebrochen."
                    : "Der Abruf hat nicht geklappt (kein Netz, oder er wurde "
                      + "blockiert).",
        abgebrochen ? "The request took longer than 6 seconds and was aborted."
                    : "The request failed (no network, or it was blocked).");
    });
})();
</script>"""


def _s_kasten(x, y, w, h, art, de, en, sub_de="", sub_en="", marke="",
              zustand="", z_de="", z_en="", livegruppe=""):
    """Ein Knoten des Schemas: Rahmen, Titel, optionaler Untertitel, Merkzeichen.

    ``zustand`` hängt einen Zustandsstreifen an den linken Rand und legt den
    Klartext als <title> darüber (Tooltip beim Zeigen, und Screenreader lesen
    ihn als zugänglichen Namen der Gruppe).

    ⚠️ Der Streifen ist nur eine Abkürzung für das Auge. Die Aussage steht im
    Tooltip UND in der Zustandstabelle unter dem Diagramm — ein Punkt, der nur
    durch seine Farbe spräche, wäre für jeden zweiten Leser stumm."""
    teile = [f'<rect class="s-{art}" x="{x}" y="{y}" width="{w}" height="{h}" rx="6"/>',
             core._zs(de, en, tag="text", klasse="s-ttl",
                 attrs=f' x="{x + 10}" y="{y + 20}"')]
    if sub_de:
        teile.append(core._zs(sub_de, sub_en, tag="text", klasse="s-sub",
                         attrs=f' x="{x + 10}" y="{y + 34}"'))
    if marke:
        teile.append(f'<circle class="s-nc" cx="{x + w - 8}" cy="{y + 8}" r="7"/>'
                     f'<text class="s-note" x="{x + w - 11}" y="{y + 11}">{marke}</text>')
    if zustand:
        teile.insert(1, f'<rect class="s-z-{zustand}" x="{x + 1}" y="{y + 1}" '
                        f'width="3" height="{h - 2}" rx="1.5"/>')
    if not z_de:
        return "".join(teile)
    # data-lg kennzeichnet Knoten, deren Zustand eine Live-Abfrage später
    # AUFWERTEN darf. Nur die Cloud-Kette trägt es: den Timer auf dem Rechner
    # des Nutzers kann kein Browser abfragen (siehe _SCHEMA_LIVESKRIPT).
    lg = f' data-lg="{livegruppe}"' if livegruppe else ""
    # <title> als erstes Kind der Gruppe — so liest es jeder Browser als
    # Tooltip der ganzen Gruppe, nicht nur des Rechtecks darunter.
    return (f'<g{lg}>' + core._zs(z_de, z_en, tag="title") + "".join(teile) + '</g>')


def _ablaufschema(platforms: list | None = None,
                  schnappschuss: bool = False) -> str:
    """Der aufklappbare Abschnitt mit dem Ablaufdiagramm und dem Zustand.

    ⚠️⚠️ Drei Regeln, die hier NICHT verhandelbar sind:

    · Kein „läuft gerade" im Schnappschuss. Die Seite wird fast nur gelesen,
      wenn der Lauf längst vorbei ist; ein Laufzeichen wäre dann gelogen.
    · Ein Punkt ohne Beleg bekommt KEINE Ampelfarbe. Er bekommt das Wort
      „Fahrplan" oder „kein Beleg" — sonst sähe ein nie gelaufener Schritt
      genauso aus wie ein eben gelaufener.
    · Das Alter DIESER Seite rechnet der Browser gegen die Uhr des Lesers.
      Es ist die einzige Angabe, die einen toten Lauf verraten kann: stirbt
      das CI, entsteht kein neuer Schnappschuss, und alle serverseitigen
      Angaben frieren in ihrem letzten guten Zustand ein."""
    k, teile = _s_kasten, []
    f = _schema_fakten(platforms or [])
    jetzt = f["jetzt"]

    # --- Sammellauf (Cloud-Kette) -------------------------------------------
    st_cloud = _schema_stufe(f["cloud"], jetzt, SAMMELLAUF_AUFFAELLIG_H,
                             SAMMELLAUF_AUSFALL_H)
    alt_cloud = _schema_alter(f["cloud"], jetzt)
    dat_cloud = _schema_datum(f["cloud"])
    n_scrape = _schema_naechster_taeglich(jetzt, [(3, 17), (15, 17)])
    zc_de = (f"Letzter abgeschlossener Lauf: {dat_cloud} ({alt_cloud[0]})"
             if f["cloud"] else "Kein abgeschlossener Lauf belegt")
    zc_en = (f"Last completed run: {dat_cloud} ({alt_cloud[1]})"
             if f["cloud"] else "No completed run on record")

    # --- Lokale Pflege ------------------------------------------------------
    # Schwelle NICHT neu erfunden: LOKALE_PFLEGE_MAX_TAGE ist die Schwelle, mit
    # der die Kacheln schon warnen. Zwei verschiedene Schwellen für dieselbe
    # Sache wären ein Widerspruch auf einer Seite.
    st_lokal = _schema_stufe(f["lokal"], jetzt, LOKALE_PFLEGE_MAX_TAGE * 24 / 2,
                             LOKALE_PFLEGE_MAX_TAGE * 24)
    alt_lokal = _schema_alter(f["lokal"], jetzt)
    dat_lokal = _schema_datum(f["lokal"])
    zl_de = (f"Letzte lokale Pflege: {dat_lokal} ({alt_lokal[0]})"
             if f["lokal"] else "Keine lokale Pflege belegt")
    zl_en = (f"Last local maintenance: {dat_lokal} ({alt_lokal[1]})"
             if f["lokal"] else "No local maintenance on record")

    # --- Change.org ---------------------------------------------------------
    st_co = _schema_stufe(f["changeorg"], jetzt, SAMMELLAUF_AUFFAELLIG_H,
                          SAMMELLAUF_AUSFALL_H)
    zo_de = (f"Letzter Abschluss: {_schema_datum(f['changeorg'])} "
             f"({_schema_alter(f['changeorg'], jetzt)[0]})"
             if f["changeorg"] else "Kein Abschluss belegt")
    zo_en = (f"Last completion: {_schema_datum(f['changeorg'])} "
             f"({_schema_alter(f['changeorg'], jetzt)[1]})"
             if f["changeorg"] else "No completion on record")

    # --- Zwei Sorten Nicht-Beleg --------------------------------------------
    # „Fahrplan" = wir kennen den Termin, nicht die Ausführung.
    # „kein Beleg" = dieser Schritt hinterlässt in den Beständen gar nichts.
    plan_de = "Fahrplan, kein Beleg — ob der Start kam, steht hier nicht"
    plan_en = "Schedule only, no evidence — this page cannot see the start"
    ohne_de = ("Kein Beleg: dieser Schritt hinterlässt in den Beständen "
               "keine Spur")
    ohne_en = "No evidence: this step leaves no trace in the stores"

    # Bahnen als Hintergrundstreifen, Beschriftung links.
    for y, h in ((34, 74), (116, 176), (300, 84), (392, 84), (484, 84)):
        teile.append(f'<rect class="s-lane" x="0" y="{y}" width="960" height="{h}"/>')
    for y, de, en in ((52, "WAS STARTET", "WHAT STARTS IT"),
                      (134, "IN DER CLOUD", "IN THE CLOUD"),
                      (148, "(GITHUB)", "(GITHUB)"),
                      (318, "AUF DEINEM", "ON YOUR"),
                      (332, "RECHNER", "COMPUTER"),
                      (410, "GEMEINSAMER", "SHARED"),
                      (424, "KERN", "CORE"),
                      (502, "ERGEBNIS", "RESULT")):
        teile.append(core._zs(de, en, tag="text", klasse="s-lbl", attrs=f' x="10" y="{y}"'))

    # Bahn 1 — Auslöser. KEIN Auslöser hat einen eigenen Beleg: dass ein Cron
    # gefeuert hat, steht nirgends in den Beständen. Sichtbar ist nur der
    # Fahrplan — und genau das steht dran.
    teile += [
        k(106, 46, 152, 46, "trig", "Cron 03:17 + 15:17", "Cron 03:17 + 15:17",
          "UTC, täglich", "UTC, daily", zustand="plan",
          z_de=f"{plan_de}. Nächster Start {_schema_datum(n_scrape)}",
          z_en=f"{plan_en}. Next start {_schema_datum(n_scrape)}"),
        # ⚠️ Seit 17.9.2026 KEINE feste Uhrzeit mehr: der Timer startet 20 min
        # nach dem ENDE des letzten Laufs (OnUnitInactiveSec), solange der
        # Rechner an ist. Hier eine Uhrzeit zu nennen wäre Scheingenauigkeit —
        # und die frühere Angabe „20:15" war nach der Umstellung schlicht
        # falsch, also schädlicher als gar keine. Angegeben wird der ABSTAND.
        k(272, 46, 132, 46, "trig", "Timer, laufend", "Timer, continuous",
          "dein Rechner", "your computer", zustand="plan",
          z_de=plan_de + ". Kein fester Termin: 20 min nach dem Ende des "
                         "letzten Laufs, solange der Rechner an ist "
                         "(ein Lauf dauert rund 2 h)",
          z_en=plan_en + ". No fixed time: 20 min after the previous run ends, "
                         "for as long as the computer is on "
                         "(a run takes about 2 h)"),
        k(418, 46, 122, 46, "trig", "Jeder Push", "Every push",
          "ins Repository", "to the repository", zustand="plan",
          z_de="Nicht planbar — ein Push kommt, wenn jemand pusht",
          z_en="Not schedulable — a push happens when someone pushes"),
        k(554, 46, 132, 46, "trig", "Start von Hand", "Manual start",
          "App bauen", "build the app", zustand="plan",
          z_de="Nicht planbar — läuft nur, wenn jemand ihn auslöst",
          z_en="Not schedulable — runs only when someone starts it"),
        k(700, 46, 142, 46, "trig", "Cron montags", "Cron on Mondays",
          "Wochenbericht", "weekly report", zustand="plan",
          z_de=(plan_de + ". Nächster Start "
                + _schema_datum(_schema_naechster_montag(jetzt, 6, 17))),
          z_en=(plan_en + ". Next start "
                + _schema_datum(_schema_naechster_montag(jetzt, 6, 17)))),
    ]
    # Bahn 2 — GitHub Actions. Nur „Sammellauf" und „Change.org" hinterlassen
    # einen datierten Beleg (den Abschluss-Eintrag in lauf_verlauf). Cache,
    # Frist, Checks und APK laufen spurlos an den Beständen vorbei — sie
    # bekommen deshalb keinen grünen Streifen, sondern ein ehrliches „kein
    # Beleg". Wer ihren Zustand wissen will, muss ins Actions-Protokoll sehen.
    # „Veröffentlichen" ist ein Sonderfall: publish.py und Pages haben DIESE
    # Seite erzeugt, ihr Beleg ist also ihr eigenes Alter — und das kann nur
    # der Browser des Lesers ausrechnen (data-stand-* weiter unten).
    teile += [
        k(106, 158, 104, 44, "run", "Cache holen", "Restore cache",
          "letzter Stand", "last known state", zustand="plan",
          z_de=ohne_de, z_en=ohne_en),
        k(224, 158, 118, 44, "run", "Lokales", "Adopt local",
          "übernehmen", "stores if newer", zustand="plan",
          z_de=ohne_de + " (Wirkung sichtbar an der lokalen Pflege)",
          z_en=ohne_en + " (its effect shows in local maintenance)"),
        k(356, 158, 104, 44, "run", "Frist setzen", "Set deadline",
          "300 min", "300 min", marke="3", zustand="plan",
          z_de=ohne_de, z_en=ohne_en),
        k(474, 158, 118, 44, "run", "Sammellauf", "Main run",
          "41 Zweige", "41 branches", zustand=st_cloud,
          z_de=zc_de, z_en=zc_en, livegruppe="sammellauf"),
        k(606, 158, 118, 44, "run", "Change.org", "Change.org",
          "aufholen", "catch up", zustand=st_co, z_de=zo_de, z_en=zo_en,
          livegruppe="sammellauf"),
        k(738, 158, 104, 44, "run", "publish.py", "publish.py",
          "App-Daten", "app data", zustand="plan",
          z_de="Beleg ist das Alter dieser Seite — siehe Zustandstabelle",
          z_en="Its evidence is this page's own age — see the state table"),
        k(856, 158, 94, 44, "box", "Pages", "Pages",
          "ausliefern", "deliver", zustand="plan",
          z_de="Beleg ist das Alter dieser Seite — siehe Zustandstabelle",
          z_en="Its evidence is this page's own age — see the state table"),
        k(418, 238, 174, 40, "run", "Checks", "Checks",
          "Syntax · Selbsttest · Texte", "syntax · self-test · texts",
          zustand="plan", z_de=ohne_de, z_en=ohne_en),
        k(606, 238, 236, 40, "run", "APK bauen", "Build the APK",
          "holt die Daten zuerst von Pages", "fetches the data from Pages first",
          zustand="plan", z_de=ohne_de, z_en=ohne_en),
    ]
    # Bahn 3 — lokal. Diese drei Punkte laufen auf dem Rechner des Nutzers.
    # Der Schnappschuss entsteht in der Cloud und kann dorthin NICHT sehen: was
    # er weiß, weiß er allein daraus, dass ein lokaler Lauf einen Abschluss in
    # die LOKALE_PFLEGE-Bestände geschrieben und sie hochgeschoben hat.
    teile += [
        k(106, 318, 132, 44, "run", "git pull", "git pull",
          "6 Anläufe", "6 attempts", zustand=st_lokal, z_de=zl_de, z_en=zl_en),
        k(272, 318, 188, 44, "run", "6 gesperrte Zweige", "6 blocked branches",
          "europarl · 5× WeMove", "europarl · 5× WeMove", marke="2",
          zustand=st_lokal, z_de=zl_de, z_en=zl_en),
        k(494, 318, 152, 44, "run", "Stände pushen", "Push the stores",
          "nur Daten", "data only", zustand=st_lokal, z_de=zl_de, z_en=zl_en),
    ]
    # ⚠️ Diese Bahn trägt ausdrücklich den Hinweis, dass sie NICHT live
    # abfragbar ist. Ohne ihn liest man das Fehlen einer Live-Angabe als
    # Ausfall — dabei steht dort nur ein Rechner, den kein Browser erreicht.
    teile.append(core._zs("aus dem Browser nicht abfragbar — Stand nur aus dem, "
                     "was der Lauf in die Bestände geschrieben hat",
                     "cannot be queried from a browser — state comes only "
                     "from what the run wrote into the stores",
                     tag="text", klasse="s-sub", attrs=' x="106" y="374"'))
    # Bahn 4 — gemeinsamer Kern. Kein eigener Beleg: der Kern läuft genau dann,
    # wenn einer der beiden Läufe ihn aufruft. Sein Zustand IST deren Zustand,
    # deshalb trägt er denselben Streifen wie der Sammellauf — und nicht etwa
    # einen eigenen, der Frische vortäuschte.
    teile += [
        k(106, 410, 132, 44, "run", "monitor.py", "monitor.py",
          "41 Einträge", "41 entries", zustand=st_cloud, z_de=zc_de, z_en=zc_en,
          livegruppe="sammellauf"),
        k(272, 410, 152, 44, "run", "Rundlauf", "Round-robin",
          "Ältestes zuerst", "stalest first", marke="1",
          zustand=st_cloud, z_de=zc_de, z_en=zc_en,
          livegruppe="sammellauf"),
        k(458, 410, 160, 44, "run", "11 Scraper", "11 scrapers",
          "bedienen 41 Zweige", "serve 41 branches",
          zustand=st_cloud, z_de=zc_de, z_en=zc_en,
          livegruppe="sammellauf"),
        k(652, 410, 190, 44, "run", "petitions_core.py", "petitions_core.py",
          "holen · zusammenführen", "fetch · merge",
          zustand=st_cloud, z_de=zc_de, z_en=zc_en,
          livegruppe="sammellauf"),
    ]
    # Bahn 5 — Ergebnis. Die Bestände tragen den Beleg selbst; alles danach
    # (App-Daten, Dashboard, Web-App) ist so frisch wie DIESE Seite und damit
    # nur gegen die Uhr des Lesers zu beurteilen.
    seite_de = "So frisch wie diese Seite — siehe Zustandstabelle"
    seite_en = "As fresh as this page — see the state table"
    teile += [
        k(106, 502, 152, 44, "box", "41 Bestände", "41 stores",
          "*_petitions.json", "*_petitions.json",
          zustand=st_cloud, z_de=zc_de, z_en=zc_en,
          livegruppe="sammellauf"),
        k(292, 502, 152, 44, "box", "App-Daten", "App data",
          "nur auf Pages", "on Pages only", marke="4", zustand="plan",
          z_de=seite_de, z_en=seite_en),
        k(478, 502, 132, 44, "box", "Dashboard", "Dashboard",
          "diese Seite", "this page", zustand="plan",
          z_de=seite_de, z_en=seite_en),
        k(644, 502, 198, 44, "box", "Web-App · PWA · APK", "Web app · PWA · APK",
          "beim Nutzer", "on the device", zustand="plan",
          z_de=seite_de, z_en=seite_en),
    ]

    # Kanten. Durchgezogen = ruft auf/erzeugt, gestrichelt = liest.
    for d in ("M182 92 L182 158", "M338 92 L338 306 L172 306 L172 318",
              "M479 92 L479 238", "M620 92 L620 238",
              "M210 180 L224 180", "M342 180 L356 180", "M460 180 L474 180",
              "M592 180 L606 180", "M724 180 L738 180", "M842 180 L856 180",
              "M238 340 L272 340", "M460 340 L494 340",
              "M533 202 L533 218 L90 218 L90 432 L106 432",
              "M366 362 L366 380 L96 380 L96 424 L106 424",
              "M238 432 L272 432", "M424 432 L458 432", "M618 432 L652 432",
              "M747 454 L747 478 L182 478 L182 502",
              "M610 524 L644 524"):
        teile.append(f'<path class="s-ln" d="{d}" marker-end="url(#s-a)"/>')
    for d in ("M771 92 L771 132 L903 132 L903 158",
              "M570 318 L570 296 L283 296 L283 202",
              "M258 524 L292 524", "M444 524 L478 524",
              "M903 202 L903 560 L743 560 L743 546"):
        teile.append(f'<path class="s-lnd" d="{d}" marker-end="url(#s-a)"/>')
    teile.append(core._zs("Stände wandern in die Cloud", "stores travel to the cloud",
                     tag="text", klasse="s-sub", attrs=' x="292" y="292"'))

    # Legende
    teile.append('<g transform="translate(106,596)">'
                 '<rect class="s-trig" x="0" y="0" width="22" height="13" rx="3"/>'
                 '<rect class="s-run" x="106" y="0" width="22" height="13" rx="3"/>'
                 '<rect class="s-box" x="268" y="0" width="22" height="13" rx="3"/>'
                 '<path class="s-ln" d="M446 7 L476 7" marker-end="url(#s-a)"/>'
                 '<path class="s-lnd" d="M548 7 L578 7" marker-end="url(#s-a)"/>'
                 + core._zs("Auslöser", "trigger", tag="text", klasse="s-sub",
                       attrs=' x="30" y="10"')
                 + core._zs("läuft (Skript / Schritt)", "runs (script / step)",
                       tag="text", klasse="s-sub", attrs=' x="136" y="10"')
                 + core._zs("Ergebnis (Datei / Dienst)", "result (file / service)",
                       tag="text", klasse="s-sub", attrs=' x="298" y="10"')
                 + core._zs("ruft auf", "calls", tag="text", klasse="s-sub",
                       attrs=' x="482" y="10"')
                 + core._zs("liest", "reads", tag="text", klasse="s-sub",
                       attrs=' x="584" y="10"')
                 + '</g>')
    # Zweite Legendenzeile: was die Zustandsstreifen am linken Rand bedeuten.
    # „Fahrplan/kein Beleg" steht ausdrücklich mit dabei und nicht als Lücke —
    # ein Streifen ohne Erklärung würde als „alles in Ordnung" gelesen.
    teile.append('<g transform="translate(106,624)">'
                 '<rect class="s-z-frisch" x="0" y="0" width="3" height="13" rx="1.5"/>'
                 '<rect class="s-z-auffaellig" x="112" y="0" width="3" height="13" rx="1.5"/>'
                 '<rect class="s-z-ausfall" x="244" y="0" width="3" height="13" rx="1.5"/>'
                 '<rect class="s-z-plan" x="360" y="0" width="3" height="13" rx="1.5"/>'
                 + core._zs("im Takt", "on schedule", tag="text", klasse="s-sub",
                       attrs=' x="11" y="10"')
                 + core._zs("überfällig", "overdue", tag="text", klasse="s-sub",
                       attrs=' x="123" y="10"')
                 + core._zs("ausgefallen", "stopped", tag="text", klasse="s-sub",
                       attrs=' x="255" y="10"')
                 + core._zs("Fahrplan / kein Beleg", "schedule only / no evidence",
                       tag="text", klasse="s-sub", attrs=' x="371" y="10"')
                 + '</g>')

    # Die vier Stellen, die ohne Erklärung falsch verstanden werden.
    fussnoten = [
        ("1", "Die Reihenfolge wechselt",
         "The order changes from run to run",
         "Die Reihenfolge der 41 Zweige ist nicht die Listenreihenfolge. Jeder "
         "Lauf beginnt bei dem Zweig, der am längsten nicht an der Reihe war — "
         "sonst kämen die hinteren nie dran, wenn die Frist zuschlägt.",
         "The order of the 41 branches is not the order of the list. Each run "
         "starts at the branch that has waited longest — otherwise the ones at "
         "the back would never get their turn when the deadline hits."),
        ("2", "Sechs Zweige laufen nur auf einem gewöhnlichen Anschluss",
         "Six branches run only on an ordinary connection",
         "Europäisches Parlament und fünf WeMove-Sprachen sperren Rechenzentren "
         "aus; sie laufen deshalb nicht in der Cloud. Ekō sperrt dagegen jeden — "
         "dort hilft auch der eigene Rechner nicht.",
         "The European Parliament and five WeMove languages block data centres, "
         "so they cannot run in the cloud. Ekō blocks everyone, though — running "
         "on your own machine does not help there."),
        ("3", "Ein Lauf hat 300 Minuten",
         "A run has 300 minutes",
         "Was danach kommt, bleibt liegen und wird beim nächsten Mal zuerst "
         "geholt.",
         "Whatever comes after that is left for next time, and is picked up "
         "first then."),
        ("4", "Die App-Daten liegen nicht im Repository",
         "The app data is not in the repository",
         "Sie liegen ausschließlich auf GitHub Pages. Die Android-App holt sie "
         "sich beim Bauen von dort. Einen zweiten Weg zu den Daten gibt es nicht.",
         "It lives only on GitHub Pages. The Android build fetches it from there. "
         "There is no second route to the data."),
    ]
    dl = []
    for nr, t_de, t_en, b_de, b_en in fussnoten:
        dl.append(f'<dt><span class="marke">{nr}</span>'
                  + core._zs(t_de, t_en) + '</dt><dd>' + core._zs(b_de, b_en) + '</dd>')

    # ------------------------------------------------------------------
    # Zustandstabelle: dasselbe noch einmal in ganzen Sätzen.
    # ------------------------------------------------------------------
    # Gruppiert nach BELEG, nicht nach Knoten. Sechs Punkte, die alle aus
    # demselben Abschluss-Eintrag folgen, sechsmal einzeln aufzuführen hieße,
    # eine Messung als sechs Messungen auszugeben.
    # ⚠️ ``extra`` hängt einen EIGENEN Knoten an, nie ein Kind in einen der
    # data-de-Absätze: der Sprachumschalter setzt textContent: eingehängte
    # Kinder wären beim ersten Sprachwechsel spurlos weg.
    def zeile(stufe, kn_de, kn_en, t_de, t_en, s_de, s_en, q_de, q_en,
              attrs="", extra=""):
        return (f'<div class="zust-z z-{stufe}"{attrs}>'
                + core._zs(kn_de, kn_en, tag="p", klasse="zust-k")
                + core._zs(t_de, t_en, tag="p", klasse="zust-t")
                + core._zs(s_de, s_en, tag="p", klasse="zust-s")
                + extra
                + core._zs(q_de, q_en, tag="p", klasse="zust-q")
                + '</div>')

    grund_cloud_de = grund_cloud_en = ""
    if st_cloud == "ausfall":
        grund_cloud_de = (" Seit über "
                          f"{SAMMELLAUF_AUSFALL_H} Stunden kein Abschluss — "
                          "bei zwei Läufen am Tag sind das mindestens sechs "
                          "verpasste. Der Lauf startet nicht oder bricht ab.")
        grund_cloud_en = (f" No completion for over {SAMMELLAUF_AUSFALL_H} "
                          "hours — at two runs a day that is at least six "
                          "missed. The run is not starting, or it aborts.")
    elif st_cloud == "auffaellig":
        grund_cloud_de = (" Älter als erwartet — ein Lauf kann bis zu fünf "
                          "Stunden dauern, mehrere verpasste Fenster sind das "
                          "aber nicht mehr.")
        grund_cloud_en = (" Older than expected — a run can take up to five "
                          "hours, but several missed windows is more than that.")

    rows = [zeile(
        st_cloud,
        "Sammellauf · monitor.py · Rundlauf · 11 Scraper · petitions_core.py "
        "· 41 Bestände",
        "Main run · monitor.py · round-robin · 11 scrapers · petitions_core.py "
        "· 41 stores",
        "Sammeln", "Collecting",
        zc_de + "." + grund_cloud_de + " Nächster planmäßiger Start: "
        + _schema_datum(n_scrape) + ".",
        zc_en + "." + grund_cloud_en + " Next scheduled start: "
        + _schema_datum(n_scrape) + ".",
        f"Quelle: _meta.lauf_verlauf der Bestände — ein Eintrag entsteht nur "
        f"beim Abschluss eines Laufs, nicht beim Zwischenspeichern. "
        f"{f['ohne_verlauf']} von {f['live']} Zweigen tragen hier gar keinen "
        f"Abschluss-Beleg; für sie ist der Zustand unbekannt, nicht gut.",
        f"Source: _meta.lauf_verlauf in the stores — an entry is written only "
        f"when a run completes, never on an intermediate save. "
        f"{f['ohne_verlauf']} of {f['live']} branches carry no completion "
        f"record at all; for those the state is unknown, not good.")]

    grund_lokal_de = grund_lokal_en = ""
    if st_lokal == "ausfall":
        grund_lokal_de = (" Überfällig: die Kette Timer → Push → "
                          "Auto-Übernahme ist gerissen. Das ist ein Fall für "
                          "den Rechner (läuft der Timer? kam der Push "
                          "durch?), kein Fehler dieser Seite.")
        grund_lokal_en = (" Overdue: the chain timer → push → auto-adoption is "
                          "broken. That is something to check on the computer "
                          "(is the timer running? did the push get through?), "
                          "not a fault of this page.")
    rows.append(zeile(
        st_lokal,
        "Timer laufend · git pull · 6 gesperrte Zweige · Stände pushen",
        "Continuous timer · git pull · 6 blocked branches · push the stores",
        "Lokale Pflege", "Local maintenance",
        zl_de + "." + grund_lokal_de + " Ein nächster Termin lässt sich nicht "
        "angeben: der Timer startet 20 Minuten nach dem Ende des letzten Laufs "
        "und nur, solange der Rechner an ist. Bei rund 2 Stunden Laufdauer sind "
        "das etwa 7 Läufe an einem 16-Stunden-Tag — aber wann der Rechner "
        "läuft, weiß diese Seite nicht.",
        zl_en + "." + grund_lokal_en + " A next time cannot be given: the timer "
        "starts 20 minutes after the previous run ends, and only while the "
        "computer is on. At roughly 2 hours per run that is about 7 runs on a "
        "16-hour day — but this page cannot know when the computer is running.",
        f"Quelle: lauf_verlauf der {len(LOKALE_PFLEGE)} lokal gepflegten "
        f"Bestände, Schwelle {LOKALE_PFLEGE_MAX_TAGE} Tage — dieselbe, mit der "
        f"auch die Kacheln warnen. Diese Seite entsteht in der Cloud und kann "
        f"den Timer nicht sehen; sie schließt allein daraus, dass ein lokaler "
        f"Lauf etwas hochgeschoben hat.",
        f"Source: lauf_verlauf of the {len(LOKALE_PFLEGE)} locally maintained "
        f"stores, threshold {LOKALE_PFLEGE_MAX_TAGE} days — the same one the "
        f"cards warn with. This page is built in the cloud and cannot see the "
        f"timer; it infers only from a local run having pushed something up."))

    if f["gesperrt"]:
        g_liste = ", ".join(sorted(f["gesperrt"]))
        rows.append(zeile(
            "auffaellig", "6 gesperrte Zweige", "6 blocked branches",
            "Warum etwas nicht läuft", "Why something is not running",
            f"{len(f['gesperrt'])} Zweige meldeten zuletzt einen ausgelassenen "
            f"Host: {g_liste}. Dort sperrt die Quelle den Abruf; der Bestand "
            f"bleibt eingefroren, bis ein Lauf von einem gewöhnlichen "
            f"Anschluss ihn auffüllt.",
            f"{len(f['gesperrt'])} branches last reported a skipped host: "
            f"{g_liste}. The source blocks the request there; the store stays "
            f"frozen until a run from an ordinary connection refills it.",
            "Quelle: _meta.befunde, Thema „Host ausgelassen“. Nicht an "
            "available == 0 erkannt — das trägt nicht (eko hatte 39 bei "
            "gesperrtem Host).",
            "Source: _meta.befunde, topic „host skipped“. Not "
            "detected via available == 0 — that test does not hold (eko had "
            "39 with a blocked host)."))

    rows.append(zeile(
        st_co, "Change.org aufholen", "Change.org catch-up",
        "Nacharbeit", "Catch-up",
        zo_de + ". Läuft als eigener Schritt nach dem Sammellauf.",
        zo_en + ". Runs as its own step after the main run.",
        "Quelle: lauf_verlauf der Change.org-Bestände.",
        "Source: lauf_verlauf of the Change.org stores."))

    # ⚠️⚠️ Die wichtigste Zeile der Tabelle — und die einzige, die ein totes
    # CI überhaupt verraten kann. Alles andere auf dieser Seite stammt aus dem
    # Lauf, der sie erzeugt hat: hört der auf, friert es in seinem letzten
    # guten Zustand ein und sieht für immer gesund aus. Das Alter der Seite
    # rechnet deshalb der Browser gegen die Uhr des LESERS aus.
    if schnappschuss:
        rows.append(zeile(
            "plan", "publish.py · Pages · App-Daten · Dashboard · Web-App",
            "publish.py · Pages · app data · dashboard · web app",
            "Veröffentlichen", "Publishing",
            "Diese Seite ist das Ergebnis dieses Schritts — er lief also, als "
            "sie entstand. Wie lange das her ist, rechnet dein Gerät aus: ",
            "This page is the result of that step, so it ran when the page was "
            "made. How long ago that was is worked out by your device: ",
            "Quelle: Bauzeitpunkt dieser Seite gegen die Uhr deines Geräts. "
            "Bewusst nicht gegen eine Angabe vom Server — käme die Kette zum "
            "Erliegen, entstünde gar keine neue Seite mehr, und jede "
            "Server-Angabe darauf bliebe für immer auf ihrem letzten guten "
            "Wert stehen.",
            "Source: this page's build time against your device's clock. "
            "Deliberately not against a server value — if the chain stopped, "
            "no new page would be produced at all, and every server value on "
            "it would stay frozen at its last good reading.",
            attrs=' id="zust-seite"',
            extra=core._zs("(dein Gerät rechnet das gleich aus)",
                      "(your device is working this out)",
                      tag="p", klasse="zust-s",
                      attrs=' id="zust-seite-alter"')))
    else:
        rows.append(zeile(
            "plan", "publish.py · Pages · App-Daten · Web-App",
            "publish.py · Pages · app data · web app",
            "Veröffentlichen", "Publishing",
            "Kein Beleg. Du siehst die Server-Fassung: sie entsteht bei jedem "
            "Abruf neu und sagt deshalb nichts darüber, wann zuletzt "
            "veröffentlicht wurde. Das steht nur auf der Seite, die auf Pages "
            "liegt.",
            "No evidence. You are looking at the server version: it is rebuilt "
            "on every request and therefore says nothing about when publishing "
            "last happened. Only the page served from Pages can say that.",
            "Quelle: keine. Ausdrücklich leer gelassen statt geraten.",
            "Source: none. Deliberately left empty rather than guessed."))

    rows.append(zeile(
        "plan",
        "Cache holen · Frist setzen · Checks · APK bauen · Jeder Push · "
        "Start von Hand",
        "Restore cache · set deadline · checks · build the APK · every push · "
        "manual start",
        "Ohne Beleg von hier", "No evidence from here",
        "Diese Schritte hinterlassen in den Beständen keine Spur. Ob sie "
        "liefen, steht ausschließlich im Actions-Protokoll bei GitHub — diese "
        "Seite weiß es nicht und behauptet es deshalb auch nicht.",
        "These steps leave no trace in the stores. Whether they ran is "
        "recorded only in the Actions log at GitHub — this page does not know, "
        "and so does not claim to.",
        "Quelle: keine.", "Source: none."))

    # ⚠️⚠️ Die Live-Zeile steht OBEN und ist eine EIGENE Zeile — sie
    # überschreibt die gebackene nie. Genau daran hängt die Ehrlichkeit des
    # ganzen Aufbaus: fällt die Abfrage aus, bleibt der gebackene Zustand mit
    # seiner Farbe stehen, und ein Netzfehler kann keinen echten Ausfall
    # zudecken. Beide Zeilen nennen ihre Herkunft im Text.
    if schnappschuss:
        rows.insert(0, zeile(
            "plan",
            "Sammellauf · Change.org · Kern · Bestände — nur die Cloud-Kette",
            "Main run · Change.org · core · stores — the cloud chain only",
            "Live-Abfrage bei GitHub", "Live query at GitHub",
            "Fragt beim Öffnen dieser Seite einmal die GitHub-API, ob der "
            "Sammellauf gerade läuft, wann er zuletzt lief und wie er "
            "ausging. Höchstens ein Abruf je Seitenaufruf; ohne Netz "
            "unterbleibt er, und es bleibt beim gebackenen Stand darunter.",
            "On opening this page it asks the GitHub API once whether the "
            "main run is going, when it last ran and how it ended. At most "
            "one request per page view; without a network it is skipped and "
            "the baked state below stands.",
            "Quelle: öffentliche GitHub-REST-API, ohne Anmeldung. Grenze 60 "
            "Abrufe je Stunde und Adresse — deshalb ein Abruf je Aufruf und "
            "ein Zwischenspeicher für die Sitzung. Den Timer auf deinem "
            "Rechner erreicht diese Abfrage NICHT.",
            "Source: public GitHub REST API, unauthenticated. Limit 60 "
            "requests per hour per address — hence one request per view and a "
            "per-session cache. This query does NOT reach the timer on your "
            "computer.",
            attrs=' id="zust-live"',
            extra=core._zs("Noch nicht abgefragt.", "Not queried yet.",
                      tag="p", klasse="zust-s",
                      attrs=' id="zust-live-text"')))

    # Stand-Anzeige in der Zusammenfassung — sichtbar auch zugeklappt.
    stand_iso = core.now_iso()
    if schnappschuss:
        stand = ('<span class="schema-stand" id="schema-stand" '
                 f'data-stand="{core._esc(stand_iso)}" '
                 f'data-auff="{SAMMELLAUF_AUFFAELLIG_H}" '
                 f'data-aus="{SAMMELLAUF_AUSFALL_H}">'
                 '<span class="schema-punkt" aria-hidden="true"></span>'
                 + core._zs("Stand wird berechnet …", "working out how old this is …",
                       tag="b", klasse="", attrs=' id="schema-stand-text"')
                 + '</span>')
    else:
        stand = ('<span class="schema-stand">'
                 '<span class="schema-punkt" aria-hidden="true"></span>'
                 + core._zs("Server-Fassung · bei jedem Abruf neu",
                       "server version · rebuilt on every request", tag="b")
                 + '</span>')

    grenze = ('<p class="schema-grenze">' + core._zs(
        "Was diese Seite NICHT weiß: sie entsteht selbst im Lauf. Steht der "
        "Lauf still, entsteht keine neue Seite — die alte bleibt liegen und "
        "zeigt weiter den letzten guten Stand. Der einzige Hinweis darauf ist "
        "das Alter oben; alles andere hier stammt aus der Anlage, die es zu "
        "prüfen gilt.",
        "What this page does NOT know: it is produced by the run itself. If "
        "the run stops, no new page is made — the old one stays up and keeps "
        "showing the last good state. The only clue is the age shown above; "
        "everything else here comes from the very system it is meant to "
        "check.") + '</p>')

    # Bildunterschrift: sie sagt in JEDEM Moment, was die Streifen gerade
    # bedeuten. Solange keine Live-Antwort da ist, steht hier „gebacken" samt
    # Bauzeitpunkt; erst wenn die Abfrage geglückt ist, schreibt das Skript sie
    # auf „live, abgerufen um HH:MM" um. Ohne diese Zeile wäre nach einer
    # Live-Aufwertung nicht mehr erkennbar, woher die Farbe stammt.
    if schnappschuss:
        streifen_quelle = (
            '    <p class="schema-hint">'
            + core._zs("Streifen im Bild: gebackener Stand vom " + stand_iso[:16]
                  + " — sie stammen aus den Beständen, nicht aus einer "
                    "Live-Abfrage.",
                  "Stripes in the diagram: baked state from " + stand_iso[:16]
                  + " — they come from the stores, not from a live query.",
                  attrs=' id="streifen-quelle"')
            + '</p>\n')
    else:
        streifen_quelle = (
            '    <p class="schema-hint">'
            + core._zs("Streifen im Bild: Stand der Bestände zum Zeitpunkt dieses "
                  "Abrufs. Den laufenden Lauf zeigen die Kacheln oben.",
                  "Stripes in the diagram: state of the stores at the time of "
                  "this request. The cards above show the run in progress.")
            + '</p>\n')

    zustand_block = (
        '    <div class="zust">'
        + core._zs("Zustand je Punkt", "State of each step", tag="h4")
        + "".join(rows) + '</div>\n' + '    ' + grenze + '\n'
        + ('    ' + _SCHEMA_STANDSKRIPT + '\n'
           + '    ' + _SCHEMA_LIVESKRIPT.replace("__API__", _SCHEMA_API) + '\n'
           if schnappschuss else ''))

    return (
        '<details class="schema">\n'
        '  <summary>' + core._zs("So läuft die Sammlung ab",
                            "How the collection works") + stand + '</summary>\n'
        '  <div class="schema-body">\n'
        '    <p class="schema-hint">'
        + core._zs("Fünf Bahnen von oben nach unten: was startet, was in der Cloud "
              "läuft, was auf dem Rechner läuft, der gemeinsame Kern und das "
              "Ergebnis.",
              "Five lanes from top to bottom: what starts it, what runs in the "
              "cloud, what runs on the computer, the shared core, and the result.")
        + '</p>\n'
        '    <div class="schema-scroll">\n'
        '      <svg viewBox="0 0 960 660" xmlns="http://www.w3.org/2000/svg" '
        'role="img" aria-labelledby="s-t s-d">\n'
        '        <title id="s-t">' + core._esc("Ablauf der Scraper-Kette") + '</title>\n'
        '        <desc id="s-d">'
        + core._esc("Fünf Bahnen: Auslöser, Ablauf in der GitHub-Cloud, Ablauf auf dem "
               "Rechner des Nutzers, der gemeinsame Kern, und die Ergebnisse.")
        + '</desc>\n'
        '        <defs><marker id="s-a" viewBox="0 0 8 8" refX="7" refY="4" '
        'markerWidth="6" markerHeight="6" orient="auto">'
        '<path d="M0 0 L8 4 L0 8 z" fill="currentColor"/></marker></defs>\n'
        '        <g>' + "".join(teile) + '</g>\n'
        '      </svg>\n'
        '    </div>\n'
        + streifen_quelle
        + '    <dl>' + "".join(dl) + '</dl>\n'
        + zustand_block
        + '  </div>\n'
        '</details>'
    )


def build_dashboard(platforms: list[core.Platform], schnappschuss: bool = False) -> str:
    """Das Dashboard in zwei Ausprägungen aus EINER Vorlage.

    Vorgabe ist die Server-Ansicht (``monitor.py --serve``). Mit
    ``schnappschuss=True`` entsteht die Fassung für GitHub Pages: dort gibt es
    keinen Server, also auch nichts zu bedienen — siehe ``_kachel_rahmen``.

    ZWEISPRACHIG: jeder übersetzbare Knoten trägt data-de/data-en, der
    Umschalter oben rechts tauscht nur textContent. Siehe ``_zs``.

    GEMESSENE KONTRASTE (8.8.2026, WCAG-Verhältnis hell / dunkel). Ziel ist
    4,5:1, denn die kleinste Schrift der Seite (.amp-label, 11px fett) zählt
    als Kleintext — die 3:1-Ausnahme gilt erst ab 18,66px fett:

        Fließtext auf Kachel     17,43 / 13,86   Warnschrift im Kasten  7,15 / 9,59
        Fließtext auf Grund      15,27 / 15,17   Hinweisschrift         7,85 / 9,43
        Gedämpft auf Kachel       5,80 /  6,63   Online-Zahl            5,32 / 7,54
        Gedämpft auf Grund        5,08 /  7,26   Offline-Zahl           5,86 / 6,74
        Akzentschrift             9,65 /  7,24   Ampel 5                5,32 / 7,75
        Knopfschrift auf Akzent   9,65 /  7,92   Ampel 4                4,54 / 9,53
                                                 Ampel 3                4,50 / 9,24
                                                 Ampel 2                4,50 / 7,53
                                                 Ampel 1                5,86 / 6,74

    Warn- und Hinweiskasten sind zusätzlich am gerenderten Pixel nachgemessen
    (getComputedStyle im Headless, beide Modi): 7,15/9,59 und 7,85/9,43 —
    Rechnung und Browser kommen auf dieselben Werte."""
    steckbriefe = _app_steckbriefe()
    cards = "\n".join(
        _live_card(p, schnappschuss, steckbriefe) if p.is_live
        else _placeholder_card(p, schnappschuss) for p in platforms)
    tmpl = _DASHBOARD_TEMPLATE
    tmpl = tmpl.replace("{{MODUS}}", ' data-modus="schnappschuss"'
                        if schnappschuss else "")
    tmpl = tmpl.replace("{{SUBNOTE}}", _SUB_SCHNAPPSCHUSS if schnappschuss
                        else _SUB_SERVER)
    tmpl = tmpl.replace("{{RUNALL}}", "" if schnappschuss else _RUNALL_ROW)
    tmpl = _i18n_einsetzen(tmpl)
    for platzhalter, inhalt in _I18N_BLOECKE.items():
        tmpl = tmpl.replace(platzhalter, inhalt)
    tmpl = tmpl.replace("{{GENERATED}}", core._esc(core.now_iso()))
    tmpl = tmpl.replace("{{CARDS}}", cards)
    # Das Ablaufschema steht in BEIDEN Fassungen: es ist Information, kein
    # Bedienelement, und gerade der Schnappschuss auf Pages ist die Fassung,
    # die Außenstehende zu sehen bekommen.
    tmpl = tmpl.replace("{{SCHEMA_CSS}}", _SCHEMA_CSS)
    tmpl = tmpl.replace("{{SCHEMA}}", _ablaufschema(platforms, schnappschuss)
                        + "\n" + _zuwachs_diagramm(platforms))
    tmpl = tmpl.replace("{{TOTOP}}", _TOTOP)
    return tmpl


def write_dashboard(platforms: list[core.Platform], ziel: Path | None = None,
                    schnappschuss: bool = False) -> None:
    datei = ziel or core.DASHBOARD_FILE
    datei.write_text(build_dashboard(platforms, schnappschuss),
                     encoding="utf-8")
    core.log(f"{datei} geschrieben{' (Schnappschuss)' if schnappschuss else ''}.")


def build_placeholder_page(platform: core.Platform) -> str:
    tmpl = _PLACEHOLDER_TEMPLATE
    tmpl = tmpl.replace("{{PH_TEXT}}", core._zs(
        f"Für {platform.name} gibt es noch keinen Scraper und keine Daten. "
        f"Dieser Bereich ist als Platzhalter für die geplante Anbindung angelegt.",
        f"There is no scraper and no data for {platform.name} yet. This page is "
        f"a placeholder for the planned connection."))
    tmpl = tmpl.replace("{{PH_SOURCE}}", core._zs("Quelle:", "Source:"))
    tmpl = tmpl.replace("{{PH_STAND}}", core._zs("Datenstand dieser Seite:",
                                            "This page is current as of:"))
    tmpl = tmpl.replace("{{BACK}}", _LIST_I18N_BLOECKE["{{BACK}}"])
    tmpl = _i18n_einsetzen(tmpl)
    tmpl = tmpl.replace("{{NAME}}", core._esc(platform.name))
    tmpl = tmpl.replace("{{SOURCE_URL}}", core._esc(platform.source_url))
    tmpl = tmpl.replace("{{GENERATED}}", core._esc(core.now_iso()))
    return tmpl


def write_placeholder_pages(platforms: list[core.Platform]) -> None:
    names = []
    for p in platforms:
        if not p.is_live:
            p.html_file.write_text(build_placeholder_page(p), encoding="utf-8")
            names.append(p.name)
    if names:
        core.log(f"Platzhalter-Seiten geschrieben ({', '.join(names)}).")


# Kopfzeile und Bedienleiste unterscheiden sich zwischen den beiden Fassungen
# (siehe build_dashboard). Der Schnappschuss sagt ausdrücklich, dass er nur
# liest — vorher versprach er „Wähle eine Plattform für die Detailliste" und
# löste das Versprechen mit elf 404-Seiten ein. Der Weg weiter führt dort in
# die App, die im selben Ordner liegt (relativ, damit es lokal wie auf Pages
# stimmt).
_SUB_SERVER = core._zs("Wähle eine Plattform für die Detailliste.",
                  "Pick a platform to see its detailed list.")
_SUB_SCHNAPPSCHUSS = (
    core._zs("Nur-Lesen-Schnappschuss des letzten Laufs — die Detaillisten und die "
        "Scraper-Steuerung gibt es nur im lokalen Monitor.",
        "Read-only snapshot of the last run — detailed lists and scraper "
        "controls exist only in the local monitor.")
    + ' ' + core._zs("Zur App →", "Open the app →", tag="a", klasse="sub-link",
                attrs=' href="./"'))
# Der Sprachwähler sitzt oben rechts, weil ihn dort jeder sucht. Als
# `role="group"` mit `aria-pressed` statt als <select>: zwei Sprachen sind mit
# einem Griff erreichbar, ein Auswahlfeld bräuchte zwei. Die Beschriftungen
# stehen bewusst in der JEWEILIGEN Sprache („Deutsch"/„English") und werden
# NICHT mitübersetzt — wer die aktuelle Sprache nicht versteht, muss seine
# eigene trotzdem finden.
# Oben rechts stehen zwei Umschalter nebeneinander: Design und Sprache. Beide
# als Zweiergruppe mit `aria-pressed`, damit sie sich gleich anfühlen und die
# Tastatur beide gleich bedient. Die Designknöpfe tragen Symbole statt Wörtern —
# ☀/☾ braucht keine Übersetzung und keine Breite.
_THEMESEL = """<div class="langsel themesel" role="group"
         aria-label="Design / Appearance">
      <button type="button" class="langsel__b" data-theme-set="light"
              aria-pressed="true" data-de="Hell" data-en="Light"
              data-titel="1" title="Hell"><span aria-hidden="true">☀</span></button>
      <button type="button" class="langsel__b" data-theme-set="dark"
              aria-pressed="false" data-de="Dunkel" data-en="Dark"
              data-titel="1" title="Dunkel"><span aria-hidden="true">☾</span></button>
    </div>"""

_LANGSEL = """<div class="langsel" role="group" aria-label="Sprache · Language">
      <button type="button" class="langsel__b" data-lang="de" lang="de"
              aria-pressed="true">Deutsch</button>
      <button type="button" class="langsel__b" data-lang="en" lang="en"
              aria-pressed="false">English</button>
    </div>"""

# Das Umschalt-Skript. Steht als Konstante hier, weil es Dashboard UND
# Listenseiten bedient — zweimal derselbe Code wäre zweimal Gelegenheit,
# ihn auseinanderlaufen zu lassen. Der Seitentitel kommt aus
# data-title-de/-en am <html>, damit jede Seite ihren eigenen mitbringt.
# Stil des Sprachwählers samt Fokusring. Wie das Skript geteilt, damit
# Dashboard und Listenseiten gleich aussehen und gleich bedienbar sind.
_LANGSEL_CSS = """  /* Kopfzeile: Rubrik links, Sprachwähler rechts. */
  .head-top{display:flex;align-items:flex-start;justify-content:space-between;
      gap:16px;flex-wrap:wrap}
  .langsel{display:inline-flex;border:1px solid var(--line);border-radius:8px;
      overflow:hidden;background:var(--surface);flex:none}
  .langsel__b{appearance:none;border:0;background:transparent;cursor:pointer;
      font:inherit;font-size:12px;font-weight:650;color:var(--muted);
      padding:6px 12px;min-height:32px;line-height:1}
  .langsel__b + .langsel__b{border-left:1px solid var(--line)}
  .langsel__b[aria-pressed="true"]{background:var(--indigo);color:var(--on-accent)}
  .langsel__b:hover:not([aria-pressed="true"]){background:var(--indigo-soft);
      color:var(--indigo)}
  /* Die beiden Leisten sitzen nebeneinander und dürfen auf schmalen Schirmen
     umbrechen, ohne die Rubrikzeile mitzureißen. */
  .head-top{gap:10px}
  .themesel .langsel__b{font-size:14px;padding:6px 10px;line-height:1}
  /* Tastaturbedienung sichtbar machen. :focus-visible statt :focus, damit der
     Ring nur bei Tastatur erscheint und nicht nach jedem Mausklick. */
  a:focus-visible,button:focus-visible{outline:2px solid var(--indigo);
      outline-offset:2px;border-radius:6px}"""


_I18N_SCRIPT = """<script>
// Sprachumschaltung. Steht bewusst HIER — direkt hinter dem Inhalt und nicht
// am Dateiende: an dieser Stelle existieren alle [data-de]-Knoten schon, das
// Skript läuft während des Parsens und tauscht die Texte in aller Regel vor
// dem ersten Bild. Am Dateiende (nach dem Status-Skript) sähe man erst Deutsch
// und dann den Sprung.
// Laufzeit-Meldungen („läuft …", „Kein Server erreichbar.") entstehen erst beim
// Anzeigen und können deshalb nicht als data-de/data-en im Markup stehen. Dafür
// dieser Zwerg: er liest die Sprache dort ab, wo der Umschalter sie hinschreibt.
window.PM_T = function(de, en){
  return document.documentElement.getAttribute("lang") === "en" ? en : de;
};

// Hell/Dunkel. Ohne gespeicherte Wahl steht KEIN data-theme am <html> — dann
// gilt die Systemeinstellung über die Medienabfrage im Farbsatz. Erst ein
// Klick schreibt die Wahl fest; sie überstimmt das System dann in beide
// Richtungen (deshalb im CSS das :not([data-theme="light"]) an der Systemregel).
(function(){
  var SPEICHER = "pmDashTheme";

  function aktiv(){
    var gesetzt = document.documentElement.getAttribute("data-theme");
    if (gesetzt) return gesetzt;
    return (window.matchMedia
            && window.matchMedia("(prefers-color-scheme: dark)").matches)
           ? "dark" : "light";
  }

  function knoepfeStellen(){
    var jetzt = aktiv();
    var b = document.querySelectorAll("[data-theme-set]");
    for (var i = 0; i < b.length; i++){
      b[i].setAttribute("aria-pressed",
        b[i].getAttribute("data-theme-set") === jetzt ? "true" : "false");
    }
  }

  try {
    var w = localStorage.getItem(SPEICHER);
    if (w === "light" || w === "dark")
      document.documentElement.setAttribute("data-theme", w);
  } catch (e) {}
  knoepfeStellen();

  document.addEventListener("click", function(ev){
    var b = ev.target.closest ? ev.target.closest("[data-theme-set]") : null;
    if (!b) return;
    var wahl = b.getAttribute("data-theme-set");
    document.documentElement.setAttribute("data-theme", wahl);
    try { localStorage.setItem(SPEICHER, wahl); } catch (e) {}
    knoepfeStellen();
  });

  // Ohne eigene Wahl folgt die Seite dem System auch WÄHREND sie offen ist.
  if (window.matchMedia){
    var mq = window.matchMedia("(prefers-color-scheme: dark)");
    var reagieren = function(){
      if (!document.documentElement.getAttribute("data-theme")) knoepfeStellen();
    };
    if (mq.addEventListener) mq.addEventListener("change", reagieren);
    else if (mq.addListener) mq.addListener(reagieren);
  }
})();

(function(){
  var SPRACHEN = ["de", "en"];
  var SPEICHER = "pmDashLang";

  function systemSprache(){
    var liste = (navigator.languages && navigator.languages.length)
                ? navigator.languages : [navigator.language || "de"];
    for (var i = 0; i < liste.length; i++){
      var kurz = String(liste[i] || "").toLowerCase().split("-")[0];
      if (SPRACHEN.indexOf(kurz) !== -1) return kurz;
    }
    return "de";
  }

  function gewaehlt(){
    try {
      var eigen = localStorage.getItem(SPEICHER);
      if (SPRACHEN.indexOf(eigen) !== -1) return eigen;
      // Auf GitHub Pages liegt die App unter derselben Herkunft. Wer dort
      // Englisch gewählt hat, soll das Dashboard nicht auf Deutsch bekommen.
      // Geschrieben wird prefs NICHT — eine Statusseite verstellt nichts.
      var p = JSON.parse(localStorage.getItem("prefs") || "{}");
      if (p && SPRACHEN.indexOf(p.lang) !== -1) return p.lang;
    } catch (e) {}
    return systemSprache();
  }

  function setze(lang){
    var knoten = document.querySelectorAll("[data-de]");
    for (var i = 0; i < knoten.length; i++){
      var el = knoten[i];
      var txt = el.getAttribute("data-" + lang) || el.getAttribute("data-de");
      // Knoten mit data-titel tragen ihren Text im Tooltip, nicht im Inhalt.
      if (el.getAttribute("data-titel")) el.setAttribute("title", txt);
      else el.textContent = txt;
    }
    // Eingabefelder tragen ihren Text im placeholder — der ist kein Inhalt und
    // fiele bei textContent unter den Tisch.
    var felder = document.querySelectorAll("[data-ph-de]");
    for (var f = 0; f < felder.length; f++){
      felder[f].setAttribute("placeholder",
        felder[f].getAttribute("data-ph-" + lang)
        || felder[f].getAttribute("data-ph-de"));
    }
    document.documentElement.setAttribute("lang", lang);
    var wurzel = document.documentElement;
    var t = wurzel.getAttribute("data-title-" + lang)
            || wurzel.getAttribute("data-title-de");
    if (t) document.title = t;
    // ⚠️ NUR die Sprachknöpfe. Vorher stand hier ".langsel__b", und weil die
    // Designknöpfe dieselbe Klasse tragen (damit sie gleich aussehen), aber
    // kein data-lang, verglich der Ausdruck `null === lang` — beide wurden bei
    // JEDEM Sprachwechsel auf „nicht gedrückt" gesetzt. Da dieses Skript nach
    // dem Design-Skript läuft, war der Design-Umschalter schon beim Laden ohne
    // aktiven Zustand.
    var knoepfe = document.querySelectorAll(".langsel__b[data-lang]");
    for (var j = 0; j < knoepfe.length; j++){
      knoepfe[j].setAttribute("aria-pressed",
        knoepfe[j].getAttribute("data-lang") === lang ? "true" : "false");
    }
  }

  var aktuell = gewaehlt();
  setze(aktuell);

  document.addEventListener("click", function(ev){
    // ⚠️ Auch hier NUR die Sprachknöpfe. Ohne [data-lang] fing dieser Fänger
    // die Klicks auf die Designknöpfe mit (gleiche Klasse), las deren
    // data-lang als null und rief setze(null) — das schrieb lang="null" ans
    // <html> und löschte den aktiven Zustand der Sprachwahl. Erst beim
    // Nachmessen aufgefallen: „Dunkel" anklicken machte die Sprache leer.
    var b = ev.target.closest ? ev.target.closest(".langsel__b[data-lang]") : null;
    if (!b) return;
    aktuell = b.getAttribute("data-lang");
    try { localStorage.setItem(SPEICHER, aktuell); } catch (e) {}
    setze(aktuell);
  });
})();
</script>
"""


# Textbausteine der Listenseite. Gleicher Mechanismus wie beim Dashboard: der
# Knoten trägt beide Sprachen, der gemeinsame Umschalter tauscht den Inhalt.
# „Online", „Offline", „Status" und „Start" stehen mit drin, obwohl sie gleich
# lauten — sonst müsste man beim Lesen jedes Mal prüfen, ob eine Beschriftung
# vergessen wurde oder nur zufällig in beiden Sprachen gleich heißt.
_LIST_I18N_BLOECKE = {
    "{{BACK}}": core._zs("← Dashboard", "← Dashboard"),
    "{{H1}}": core._zs("Petitions-Monitor", "Petition Monitor", tag="h1"),
    "{{STANDLABEL}}": core._zs("Datenstand", "Data as of"),
    "{{LISTSUB}}": core._zs(
        "Lokal gescrapte Übersicht. Status zeigt, ob eine Petition beim letzten "
        "Lauf noch erreichbar war.",
        "Locally scraped overview. Status shows whether a petition was still "
        "reachable during the last run."),
    "{{L_PETITIONS}}": core._zs("Petitionen", "Petitions", tag="div", klasse="l"),
    "{{L_ONLINE}}": core._zs("Online", "Online", tag="div", klasse="l"),
    "{{L_OFFLINE}}": core._zs("Offline", "Offline", tag="div", klasse="l"),
    "{{L_NEW}}": core._zs("Neu (letzter Lauf)", "New (last run)", tag="div",
                     klasse="l"),
    "{{RUNNOW}}": core._zs("Jetzt scrapen", "Scrape now"),
    "{{F_ALL}}": core._zs("Alle", "All"),
    "{{F_ONLINE}}": core._zs("Online", "Online"),
    "{{F_OFFLINE}}": core._zs("Offline", "Offline"),
    "{{F_ALLCATS}}": core._zs("Alle Kategorien", "All categories"),
    "{{TH_IMG}}": core._zs("Bild", "Image"),
    "{{TH_STATUS}}": core._zs("Status", "Status"),
    "{{TH_TITLE}}": core._zs("Titel", "Title"),
    "{{TH_STARTER}}": core._zs("Gestartet von", "Started by"),
    "{{TH_CATEGORY}}": core._zs("Kategorie", "Category"),
    "{{TH_SIGS}}": core._zs("Unterschriften", "Signatures"),
    "{{TH_START}}": core._zs("Start", "Start"),
    "{{TH_CHECKED}}": core._zs("Zuletzt geprüft", "Last checked"),
    "{{FOOTER}}": core._zs(
        "Erzeugt vom Petitions-Monitor · Daten werden bei jedem Lauf "
        "aktualisiert, nicht überschrieben.",
        "Generated by the Petition Monitor · data is updated on every run, "
        "not overwritten."),
}

_I18N_BLOECKE = {
    "{{EYEBROW}}": core._zs("Petitions-Monitor — Dashboard",
                       "Petition Monitor — Dashboard", tag="p",
                       klasse="eyebrow"),
    "{{H1}}": core._zs("Übersicht", "Overview", tag="h1"),
    "{{STANDLABEL}}": core._zs("Datenstand", "Data as of"),
    "{{LEGENDTITLE}}": core._zs("Ampel — Datenfreigabe:", "Traffic light — data access:",
                           tag="b"),
    "{{LG5}}": core._zs("sehr offen (volle Liste, alles im HTML)",
                   "very open (full list, everything in the HTML)"),
    "{{LG4}}": core._zs("offen (volle Liste, kleine Hürden)",
                   "open (full list, minor hurdles)"),
    "{{LG3}}": core._zs("mittel (begrenzte Listen/Extra-Endpoints)",
                   "moderate (limited lists / extra endpoints)"),
    "{{LG2}}": core._zs("eingeschränkt (nur kuratierte Auswahl/Heuristik)",
                   "restricted (curated selection / heuristics only)"),
    "{{LG1}}": core._zs("verschlossen (keine öffentliche Liste/Blockade)",
                   "closed (no public list / blocked)"),
    "{{LEGENDNOTE}}": (
        core._zs("„Abgearbeitet“", "“Processed”", tag="b") + " " +
        core._zs("vergleicht den Bestand mit dem, was derselbe Lauf gefunden hat — "
            "nicht mit dem Gesamtbestand der Quelle. Eine echte Quell-Gesamtzahl "
            "nennt bislang nur innn.it. 100 % heißt also: nichts liegt in der "
            "Warteschlange, nicht: wir haben alles.",
            "compares what we hold against what the same run discovered — not "
            "against everything the source carries. So far only innn.it reports "
            "a real source total. So 100% means nothing is queued, not that we "
            "have it all.")),
}

_RUNALL_ROW = f"""<div class="runall-row">
    <button id="run-all" class="runall-btn" type="button">
      <span class="sp"></span>{core._zs("Alle Scraper starten", "Run all scrapers")}</button>
    <span class="runall-status" id="run-all-status"></span>
  </div>"""

_DASHBOARD_TEMPLATE = """<!DOCTYPE html>
<html lang="de"{{MODUS}}
      data-title-de="Petitions-Monitor · Dashboard"
      data-title-en="Petition Monitor · Dashboard">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Petitions-Monitor · Dashboard</title>
<style>
{{FARBEN}}
{{SCHEMA_CSS}}
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--ink);font-family:var(--sans);
       font-size:14px;line-height:1.45}
  header{background:var(--surface);border-bottom:2px solid var(--ink);
         padding:22px clamp(16px,4vw,40px)}
  .eyebrow{font-family:var(--mono);font-size:11px;letter-spacing:.18em;
           text-transform:uppercase;color:var(--indigo);margin:0 0 6px}
  h1{margin:0;font-size:clamp(20px,3vw,28px);font-weight:800;letter-spacing:-.01em}
  .sub{color:var(--muted);margin-top:4px}
  main{padding:clamp(16px,4vw,40px)}
  /* Volle Breite (8.8.2026). Vorher deckelte max-width:1320px das Raster: auf
     einem 2560er Schirm standen drei Kacheln und rechts daneben nichts. Der
     Deckel ist weg, dafür wächst die Mindestbreite der Spalte von 280 auf
     320px — sonst entstehen bei voller Breite sehr viele sehr schmale
     Kacheln, in denen „26 Petitionen" umbricht (dieselbe Enge, die im
     Magazin-Layout die 13.5rem-Zeilenhöhe nötig machte). Gemessen: 1280px
     ergibt 3 Spalten, 1920px 5, 2560px 7. */
  .grid{display:grid;gap:20px;
        grid-template-columns:repeat(auto-fill,minmax(320px,1fr))}
  .card{display:block;background:var(--surface);border:1px solid var(--line);
        border-radius:14px;padding:20px;text-decoration:none;color:inherit;
        transition:box-shadow .15s,transform .15s}
  /* Nur die verlinkte Kachel darf sich beim Überfahren heben. Im
     Schnappschuss ist die Kachel ein div ohne Ziel — dort wäre die Bewegung
     ein Versprechen, das kein Klick einlöst. */
  a.card:hover{box-shadow:0 6px 20px rgba(22,26,34,.1);transform:translateY(-2px)}
  .sub-link{color:var(--indigo);font-weight:650}
  .card-head{display:flex;align-items:center;gap:10px;margin-bottom:14px}
  .card-dot{width:12px;height:12px;border-radius:50%;display:inline-block}
  .card-dot.weact{background:var(--indigo)}
  .card-dot.other{background:var(--muted)}
  .card-head h2{margin:0;font-size:18px}
  /* Kurzbeschreibung und Steckbrief — beides steht in der App unter „Über
     diese Plattform" und fehlte auf der Kachel. Der Steckbrief sitzt unten
     und abgesetzt: er ändert sich fast nie, die Zahlen darüber täglich. */
  /* Feste helle Fläche unter dem Logo: die Bögen tragen teils currentColor,
     das in einem <img> zu Schwarz wird — auf dunkler Kachel unsichtbar. */
  /* Feste helle Fläche unter dem Logo: die Bögen tragen teils currentColor,
     das in einem <img> zu Schwarz wird — auf dunkler Kachel unsichtbar.
     ⚠️ Die Maße sind ABSICHTLICH ganzzahlig und am Bild wie am Rahmen fest
     gesetzt. Mit `max-width:100%` ergab sich die Bildgröße aus dem Innenraum
     und war bei einem Seitenverhältnis von 1,423 gebrochen; während der
     Schwebe-Bewegung der Kachel (`translateY(-2px)`) landete der Bogen dann
     jeden Frame auf anderen Gerätepunkten und wurde neu gerastert — das sah
     aus, als wackle das Logo. `translateZ(0)` gibt ihm zusätzlich eine eigene
     Ebene, sodass die Bewegung ihn nur verschiebt statt ihn neu zu zeichnen.
     Größe von 38×26 auf 60×38 — vorher blieben dem Bogen netto 30×18. */
  .plogo{display:inline-flex;align-items:center;justify-content:center;
      width:60px;height:38px;flex:none;background:#ffffff;border-radius:7px;
      border:1px solid var(--line);padding:5px;
      transform:translateZ(0);backface-visibility:hidden}
  .plogo img{width:48px;height:26px;object-fit:contain;display:block}
  .tagline{margin:-8px 0 10px;font-size:12.5px;color:var(--muted)}
  .steckbrief{margin:0 0 12px;padding-top:10px;border-top:1px solid var(--line);
      font-size:11px;line-height:1.5;color:var(--muted)}
  .card-stats{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-bottom:12px}
  .cs .n{font-family:var(--mono);font-size:20px;font-weight:700}
  .cs .l{font-size:10px;letter-spacing:.06em;text-transform:uppercase;color:var(--muted)}
  .card-sub{color:var(--muted);font-size:12px;margin:0 0 14px;min-height:2.6em}
  .completeness{margin:0 0 12px}
  .completeness__head{display:flex;justify-content:space-between;align-items:baseline;
    font-size:11px;letter-spacing:.05em;text-transform:uppercase;color:var(--muted)}
  .completeness__head b{font-family:var(--mono);font-size:15px;color:var(--ink)}
  .completeness__bar{height:7px;background:var(--bg);border-radius:999px;
    overflow:hidden;margin:4px 0 4px}
  .completeness__fill{height:100%;border-radius:999px;transition:width .3s}
  .completeness__sub{font-size:11px;color:var(--muted)}
  /* Die unbrauchbaren Kandidaten: zugeklappt der Normalfall, deshalb leise
     gesetzt. <details> braucht kein JavaScript — die Seite ist ein
     Schnappschuss und muss auch ohne Skripte vollständig lesbar sein. */
  .unbrauchbar{margin-top:6px;font-size:11px;color:var(--muted)}
  .unbrauchbar>summary{cursor:pointer;opacity:.85}
  .unbrauchbar>summary:hover{opacity:1}
  .unbrauchbar__hint{margin:4px 0 2px}
  .unbrauchbar__liste{margin:0;padding-left:16px;max-height:190px;
    overflow-y:auto;word-break:break-all}
  .completeness.full  .completeness__fill{background:var(--online)}
  .completeness.grow  .completeness__fill{background:var(--grow)}
  .completeness.low   .completeness__fill{background:var(--offline)}
  /* „unbekannt" = available fehlt (Lauf abgebrochen) oder ist 0 (Quelle
     ausgelassen). Bewusst KEIN leerer Balken: 0 % läse sich wie eine Messung,
     und genau diese Verwechslung hat den Ausfall vom 24.8.2026 zwei Wochen
     lang versteckt. Die Schraffur sagt „hier wurde nichts gemessen", der
     Wert steht als „—" in der Warnfarbe. */
  .completeness.unbekannt .completeness__bar{
      background:repeating-linear-gradient(135deg,
        var(--line) 0 6px, var(--bg) 6px 12px)}
  .completeness.unbekannt .completeness__head b{color:var(--warn-ink)}
  /* „gesperrt" = der Host wurde in diesem Lauf ausgelassen (robots.txt nicht
     lesbar). Wie „unbekannt" geschrafft und in Warnfarbe – ein blockierter
     Bestand darf nicht als grüne „alle abgearbeitet"-Vollständigkeit erscheinen
     (eko zeigte genau das). */
  .completeness.gesperrt .completeness__bar{
      background:repeating-linear-gradient(135deg,
        var(--line) 0 6px, var(--bg) 6px 12px)}
  .completeness.gesperrt .completeness__head b{color:var(--warn-ink)}
  .healthwarn{margin:0 0 12px;padding:8px 10px;border-radius:8px;font-size:12px;
              line-height:1.4;background:var(--warn-bg);color:var(--warn-ink);
              border:1px solid var(--warn-line)}
  .healthwarn b{display:block;font-weight:700}
  .healthwarn + .healthwarn{margin-top:-6px}
  /* Hinweis: etwas ist anders als erwartet, aber nichts ist kaputt — z. B.
     ein aufgegebener Entdeckungszweig, der wieder liefert. Blau statt rot,
     damit er die echten Warnungen nicht verwässert. */
  .healthinfo{margin:0 0 12px;padding:8px 10px;border-radius:8px;font-size:12px;
              line-height:1.4;background:var(--info-bg);color:var(--info-ink);
              border:1px solid var(--info-line)}
  .healthinfo b{display:block;font-weight:700}
  .healthinfo + .healthinfo{margin-top:-6px}
  /* Dauerzustand statt frischer Ausfall: sichtbar, aber ohne Alarmfarbe —
     sonst blinkt WeMoves bauartbedingter Titelmangel jeden Tag rot und man
     sieht die echte Warnung daneben nicht mehr. */
  .healthnote{margin:0 0 12px;padding:6px 10px;border-radius:8px;font-size:11.5px;
              line-height:1.4;background:var(--bg);color:var(--muted);
              border:1px solid var(--line)}
  .completeness.full  .completeness__head b{color:var(--online)}
  .completeness.low   .completeness__head b{color:var(--offline)}
  .card-btn{display:inline-block;font-weight:650;color:var(--indigo)}
  .card.placeholder .cs .n{color:var(--muted)}
  .run-pill{display:none;align-items:center;font-size:10px;font-weight:700;
      color:var(--on-accent);background:var(--indigo);border-radius:999px;padding:3px 9px;
      letter-spacing:.04em;text-transform:uppercase;margin-left:auto}
  .mini-progress{display:none;align-items:center;gap:8px;margin:-2px 0 12px}
  .mini-progress__bar{flex:1;height:5px;background:var(--bg);border-radius:999px;
      overflow:hidden}
  .mini-progress__fill{height:100%;background:var(--indigo);width:0%;
      transition:width .4s}
  .mini-progress__text{font-family:var(--mono);font-size:11px;color:var(--muted);
      white-space:nowrap}
  /* Ampel: Wie kooperativ gibt die Plattform ihre Petitionen frei? */
  .amp{display:flex;align-items:center;gap:8px;margin:-6px 0 10px;cursor:help}
  .amp-dots{display:inline-flex;gap:3px}
  .amp-dots i{width:9px;height:9px;border-radius:50%;background:var(--line);
      display:inline-block}
  .amp-label{font-size:11px;font-weight:700;letter-spacing:.04em;
      text-transform:uppercase}
  .amp-5 .amp-dots i.on,.amp-5 .amp-label{background:var(--amp5);color:var(--amp5-ink)}
  .amp-4 .amp-dots i.on,.amp-4 .amp-label{background:var(--amp4);color:var(--amp4-ink)}
  .amp-3 .amp-dots i.on,.amp-3 .amp-label{background:var(--amp3);color:var(--amp3-ink)}
  .amp-2 .amp-dots i.on,.amp-2 .amp-label{background:var(--amp2);color:var(--amp2-ink)}
  .amp-1 .amp-dots i.on,.amp-1 .amp-label{background:var(--amp1);color:var(--amp1-ink)}
  .amp .amp-label{background:transparent!important}
  .runall-row{display:flex;align-items:center;gap:12px;margin-top:14px}
  .runall-btn{display:inline-flex;align-items:center;gap:8px;border:0;
      background:var(--indigo);color:var(--on-accent);font:inherit;font-weight:650;
      padding:10px 16px;border-radius:10px;cursor:pointer}
  .runall-btn:hover{background:var(--indigo-hover)}
  .runall-btn:disabled{opacity:.6;cursor:default}
  .runall-btn .sp{width:14px;height:14px;border-radius:50%;display:none;
      border:2px solid color-mix(in srgb,var(--on-accent) 45%,transparent);
      border-top-color:var(--on-accent)}
  .runall-btn.busy .sp{display:inline-block;animation:spin .8s linear infinite}
  .runall-status{font-family:var(--mono);font-size:12px;color:var(--muted)}
  @keyframes spin{to{transform:rotate(360deg)}}
  .legend{display:flex;flex-wrap:wrap;gap:6px 14px;align-items:center;
      margin-top:14px;font-size:11px;color:var(--muted)}
  .legend b{font-weight:700;letter-spacing:.03em}
  .legend .lg{display:inline-flex;align-items:center;gap:5px}
  .legend .lg i{width:9px;height:9px;border-radius:50%;display:inline-block}
  /* Die fünf Punkte standen als style="background:#…" im Markup und waren
     damit dem Dunkelmodus entzogen — Inline-Stil schlägt jede Regel. */
  .lg-5{background:var(--amp5)} .lg-4{background:var(--amp4)}
  .lg-3{background:var(--amp3)} .lg-2{background:var(--amp2)}
  .lg-1{background:var(--amp1)}
  .legend-note{margin:10px 0 0;max-width:70ch;font-size:11px;line-height:1.5;
      color:var(--muted)}
  .legend-note b{color:var(--ink);font-weight:700}
{{LANGCSS}}
  /* Zahlen untereinander bündig — ohne tabellarische Ziffern tanzen die
     Spalten „Petitionen/Online/Offline" von Kachel zu Kachel. */
  .cs .n,.completeness__head b{font-variant-numeric:tabular-nums}
  @media (prefers-reduced-motion:reduce){*{transition:none!important}}
</style>
</head>
<body>
<header>
  <div class="head-top">
    {{EYEBROW}}
    {{LANGSEL}}
  </div>
  {{H1}}
  <p class="sub">{{STANDLABEL}} {{GENERATED}} · {{SUBNOTE}}</p>
  {{RUNALL}}
  <div class="legend">{{LEGENDTITLE}}
    <span class="lg"><i class="lg-5"></i>{{LG5}}</span>
    <span class="lg"><i class="lg-4"></i>{{LG4}}</span>
    <span class="lg"><i class="lg-3"></i>{{LG3}}</span>
    <span class="lg"><i class="lg-2"></i>{{LG2}}</span>
    <span class="lg"><i class="lg-1"></i>{{LG1}}</span>
  </div>
  <p class="legend-note">{{LEGENDNOTE}}</p>
</header>
<main>
  <div class="grid">
{{CARDS}}
  </div>
{{SCHEMA}}
</main>
{{I18N}}
<script>
(function(){
  // Ohne Server gibt es nichts abzufragen. Der Schnappschuss auf GitHub Pages
  // fragte trotzdem alle 2 s /status ab; die Antwort war GitHubs 404-Seite mit
  // 5.442 Bytes, die der catch-Zweig still verschluckte — am 8.8.2026 an der
  // echten Seite gemessen: 5 Abrufe in 10 s, rund 9,8 MB je Stunde geöffneter
  // Seite, auf dem Handy dauerhaft und ohne jede Aussicht auf Erfolg. Der
  // catch-Kommentar rechnete nur mit file://, nicht mit Pages.
  if (document.documentElement.getAttribute("data-modus") === "schnappschuss") return;
  var allBtn = document.getElementById("run-all");
  var allStatus = document.getElementById("run-all-status");
  var wasRunning = false;
  function poll(){
    fetch("/status").then(function(r){ return r.json(); }).then(function(s){
      var map = s.platforms || {};
      document.querySelectorAll(".card").forEach(function(card){
        var pill = card.querySelector(".run-pill");
        var wrap = card.querySelector(".mini-progress");
        if (!pill || !wrap) return;
        var e = map[card.dataset.platform];
        var mine = !!(e && e.running);
        pill.style.display = mine ? "inline-flex" : "none";
        wrap.style.display = mine ? "flex" : "none";
        if (mine){
          var fill = card.querySelector(".mini-progress__fill");
          var text = card.querySelector(".mini-progress__text");
          var pct = e.total ? Math.round(e.current / e.total * 100) : 0;
          fill.style.width = pct + "%";
          text.textContent = e.total
            ? (e.current + "/" + e.total + " · " + pct + "%")
            : (e.message || PM_T("läuft …", "running …"));
        }
      });
      if (allBtn){
        if (s.running){
          allBtn.disabled = true; allBtn.classList.add("busy");
          allStatus.textContent = s.count_running +
            PM_T(" Scraper laufen: ", " scrapers running: ") +
            (s.running_platforms || []).join(", ");
          wasRunning = true;
        } else {
          allBtn.disabled = false; allBtn.classList.remove("busy");
          if (wasRunning){
            allStatus.textContent = PM_T("Alle fertig – Seite wird aktualisiert …",
                                         "All done – reloading the page …");
            setTimeout(function(){ location.reload(); }, 800);
          }
        }
      }
    }).catch(function(){ /* kein Server (file://) – Anzeige bleibt aus */ });
  }
  if (allBtn){
    allBtn.addEventListener("click", function(){
      if (location.protocol === "file:"){
        allStatus.textContent = PM_T("Nur über den Server: ", "Only via the server: ")
                              + "python3 monitor.py --serve";
        return;
      }
      allBtn.disabled = true; allBtn.classList.add("busy");
      allStatus.textContent = PM_T("Starte alle Scraper …", "Starting all scrapers …");
      fetch("/run?platform=all").then(function(r){ return r.json(); })
        .then(function(res){
          if (!res.started && res.running){
            allStatus.textContent = PM_T("Es läuft bereits ein Scrape.",
                                         "A scrape is already running.");
          }
        })
        .catch(function(){
          allStatus.textContent = PM_T("Kein Server erreichbar.",
                                       "No server reachable.");
          allBtn.disabled = false; allBtn.classList.remove("busy");
        });
    });
  }
  poll();
  setInterval(poll, 2000);
})();
</script>
{{TOTOP}}
</body>
</html>
"""

_PLACEHOLDER_TEMPLATE = """<!DOCTYPE html>
<html lang="de"
      data-title-de="{{NAME}} · Petitions-Monitor"
      data-title-en="{{NAME}} · Petition Monitor">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{NAME}} · Petitions-Monitor</title>
<style>
{{FARBEN}}
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--ink);font-family:var(--sans);
       font-size:14px;line-height:1.5}
  header{background:var(--surface);border-bottom:2px solid var(--ink);
         padding:22px clamp(16px,4vw,40px)}
  a.back{color:var(--indigo);text-decoration:none;font-weight:650;font-size:13px}
  h1{margin:10px 0 0;font-size:clamp(20px,3vw,28px);font-weight:800}
  main{padding:clamp(24px,6vw,60px);max-width:640px}
  .box{background:var(--surface);border:1px solid var(--line);border-radius:14px;
       padding:28px;color:var(--muted)}
  .box a{color:var(--indigo)}
{{LANGCSS}}
</style>
</head>
<body>
<header>
  <div class="head-top">
    <a class="back" href="dashboard.html">{{BACK}}</a>
    {{LANGSEL}}
  </div>
  <h1>{{NAME}}</h1>
</header>
<main>
  <div class="box">
    <p>{{PH_TEXT}}</p>
    <p>{{PH_SOURCE}} <a href="{{SOURCE_URL}}" target="_blank" rel="noopener">{{SOURCE_URL}}</a></p>
    <p>{{PH_STAND}} {{GENERATED}}</p>
  </div>
</main>
{{I18N}}
</body>
</html>
"""

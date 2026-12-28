#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Alle HTML-Seiten, die Python erzeugt: Listenseite je Plattform, Dashboard,
Ablaufschema, Platzhalterseiten.

Bis 28.12.2026 Teil von petitions_core.py. Der Kern weiß nichts von dieser
Datei; hier wird alles Gemeinsame ausdrücklich über `core.` geholt.
"""
from __future__ import annotations

import datetime as _dt
import hashlib
import json
import re
from pathlib import Path

import petitions_core as core
from plattform_regeln import LOKALE_PFLEGE, LOKALE_PFLEGE_MAX_TAGE, NUR_LOKAL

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


# ==== Zahlen und Zeiten lesbar machen =======================================

_MONATE_EN = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep",
              "Oct", "Nov", "Dec")


def _tsd(n: int) -> str:
    """Zahl mit deutschem Tausenderpunkt."""
    return f"{n:,}".replace(",", ".")


def _zeit_worte(zeit: "_dt.datetime | None") -> tuple[str, str]:
    """Ein Zeitpunkt in Worten, deutsch und englisch, immer in UTC."""
    if zeit is None:
        return "unbekannt", "unknown"
    u = zeit.astimezone(_dt.timezone.utc)
    return (f"{u:%d.%m.%Y, %H:%M} Uhr UTC",
            f"{u.day} {_MONATE_EN[u.month - 1]} {u.year}, {u:%H:%M} UTC")


def _zeit_html(wert) -> str:
    """Ein gespeicherter Zeitstempel als <time>, mit dem Rohwert im Attribut.

    Unlesbares bleibt „unbekannt": ein Rückfall auf jetzt machte aus jedem
    kaputten Feld einen frischen Lauf."""
    zeit = _schema_zeit(wert)
    de, en = _zeit_worte(zeit)
    if zeit is None:
        return core._zs(de, en)
    return core._zs(de, en, tag="time", attrs=f' datetime="{core._esc(wert)}"')


# ==== Der Zustand eines Bestands ============================================
# Ein Bestand ist eine Plattform in einer Sprache (heute 41). Alle Angaben
# entstehen einmal in _bestandslage(); Zusammenfassung, Gruppenkopf und Kachel
# lesen dieselben Werte und können sich deshalb nicht widersprechen.

# Zwilling von monitor.EINGEFROREN_TAGE; der Import liefe im Kreis. Der
# Selbsttest hält beide Zahlen gleich.
EINGEFROREN_TAGE = 6

# Schlimmster Zustand zuerst. "ok" steht nicht drin: es heißt „keine Warnung".
_LAGEN = (
    ("gesperrt", "Quelle gesperrt", "source blocked"),
    ("abbruch", "Lauf abgebrochen", "run cut off"),
    ("leer", "nichts gefunden", "nothing found"),
    ("ohne", "keine Daten", "no data"),
    ("warnung", "Warnung", "warning"),
    ("pflege", "Pflege überfällig", "maintenance overdue"),
    ("alt", "kein neuer Lauf", "no recent run"),
)
_LAGE_RANG = {art: i for i, (art, _de, _en) in enumerate(_LAGEN)}
_LAGE_WORT = {art: (de, en) for art, de, en in _LAGEN}
_LAGE_WORT["ok"] = ("in Ordnung", "all good")

_SPRACHNAMEN = {"de": "Deutsch", "en": "English"}


def _gruppen(platforms: list) -> list[tuple[str, list]]:
    """Die Sprachzweige je Plattform zusammenfassen, Reihenfolge wie geliefert.
    Gruppenschlüssel ist der Teil vor dem ersten „_" (avaaz_en → avaaz)."""
    aus: dict[str, list] = {}
    for p in platforms:
        aus.setdefault(p.key.split("_")[0], []).append(p)
    return list(aus.items())


def _zweigname(platform: core.Platform) -> str:
    """Der Name der Sprache innerhalb ihrer Gruppe, in dieser Sprache selbst:
    „WeMove Europe (Français)" → „Français", der Grundeintrag → „Deutsch"."""
    m = re.search(r"\(([^()]+)\)\s*$", platform.name)
    return m.group(1) if m else _SPRACHNAMEN.get(platform.language,
                                                 platform.name)


def _warnung(key: str, art: str, thema: tuple, text: tuple,
             kurz: tuple | None = None) -> dict:
    """Eine Warnung samt Kennung, an der der Browser sie wiedererkennt.

    Die Kennung hängt am THEMA, nicht am Text: im Text stehen Zahlen, die sich
    mit jedem Lauf ändern, und jede Warnung wäre dann jedes Mal „neu"."""
    return {"art": art, "thema": thema, "text": text, "kurz": kurz or thema,
            "id": hashlib.sha1(f"{key}|{art}|{thema[0]}".encode()
                               ).hexdigest()[:10]}


def _bestandslage(platform: core.Platform, schnappschuss: bool = False) -> dict:
    """Alles, was die Seite über einen Bestand sagt, einmal ausgerechnet."""
    key = platform.key
    store = core.store_zur_anzeige(platform.data_file)
    meta = core.load_meta(platform.data_file)
    jetzt = _dt.datetime.now(_dt.timezone.utc)
    seit24 = jetzt - _dt.timedelta(hours=24)

    # ---- Gezählt wird, was publish.py ausliefert ---------------------------
    # Maßstab ist core.brauchbarer_titel, dieselbe Bedingung wie dort. Bis zum
    # 27.12.2026 zählte die Kachel den Rohbestand: WeAct 2.189 hier, 2.187 in
    # der App. Die Differenz steht jetzt als Hinweis in den Einzelheiten.
    anzahl = erreichbar = offen = neu24 = 0
    ohne_titel = platzhalter = 0
    for r in store.values():
        if not isinstance(r, dict):
            continue
        if not core.brauchbarer_titel(r):
            if (r.get("title") or "").strip():
                platzhalter += 1
            else:
                ohne_titel += 1
            continue
        anzahl += 1
        erreichbar += r.get("status", "online") == "online"
        offen += core.mitzeichenbar(r)
        zuerst = _schema_zeit(r.get("first_seen"))
        neu24 += zuerst is not None and seit24 < zuerst <= jetzt

    befunde = [b for b in (meta.get("befunde") or []) if isinstance(b, dict)]
    kz = meta.get("kennzahlen") or {}
    letzter = _schema_letzter_lauf(meta)
    generated = _schema_zeit(meta.get("generated_at"))
    laeuft = (not schnappschuss
              and bool((core.PROGRESS_MAP.get(key) or {}).get("running")))
    # Gesperrt ist, was der Befund so nennt. `available == 0` taugt dafür nicht
    # (eko hatte 39 bei gesperrtem Host), host_gesperrt() auch nicht: es liest
    # die flüchtigen Meldungen des laufenden Prozesses.
    gesperrt = any(b.get("stufe") == "warnung"
                   and b.get("thema") == core.THEMA_HOST_AUSGELASSEN
                   for b in befunde)
    # Abgebrochen: `kennzahlen` schreibt nur der Abschluss eines Laufs.
    # ⚠️ Die Bilanz taugt NICHT als Beleg, sie reist über Zwischenspeicherungen
    # mit. Bis zum 27.12.2026 stand ein abgebrochener Lauf deshalb mit den
    # Zahlen des vorigen auf „100 % · vollständig". Bestände von vor dem
    # 8.8.2026 kennen kennzahlen nicht; dort zeigt es das fehlende `available`.
    abbruch = bool(meta) and not kz and not laeuft and (
        "kennzahlen_vorlauf" in meta or "available" not in meta)

    bilanz = meta.get("bilanz") or {}
    bilanz_gilt = bool(bilanz.get("gefunden")) and not bilanz.get("fehler")
    # Findet ein Lauf nichts, bleibt die Bilanz des vorigen stehen. Erkennbar
    # ist das am Stand: im selben Lauf ist er gleich der Zeit der Kennzahlen.
    if bilanz_gilt and not meta.get("available") and "available" in meta \
            and kz.get("zeit") and bilanz.get("stand") != kz["zeit"]:
        bilanz_gilt = False
    leer = (bool(meta) and not gesperrt and not abbruch and not bilanz_gilt
            and "available" in meta and not meta["available"])
    # Nichts gefunden und nichts gespeichert (Avaaz auf Malaiisch): dort gibt es
    # zurzeit nichts. Als Warnung stünde das für immer oben.
    ohne_angebot = leer and not store
    leer = leer and not ohne_angebot

    # ---- Warnungen: eine Ursache, eine Meldung -----------------------------
    warnungen = []
    for b in befunde:
        if b.get("stufe") != "warnung":
            continue
        thema = (b.get("thema") or "", b.get("thema_en") or b.get("thema") or "")
        text = (b.get("text") or "", b.get("text_en") or b.get("text") or "")
        if thema[0] == core.THEMA_HOST_AUSGELASSEN:
            warnungen.append(_warnung(key, "gesperrt", thema, text,
                                      ("Quelle gesperrt, keine frischen Daten",
                                       "source blocked, no fresh data")))
        else:
            # „Entdeckung" ist ein Wort aus dem Code; oben steht es in Klartext.
            warnungen.append(_warnung(
                key, "warnung", thema, text,
                ("Suche auf der Quellseite liefert zu wenig oder nichts",
                 "search on the source site returns too little or nothing")
                if thema[0].startswith("Entdeckung") else None))
    if not befunde and meta.get("health_warning"):
        # Bestände von vor der Selbstmeldung tragen nur dieses Einzelfeld.
        warnungen.append(_warnung(
            key, "warnung", ("Meldung des letzten Laufs", "Report of the last run"),
            (str(meta["health_warning"]),) * 2))
    if not meta:
        warnungen.append(_warnung(
            key, "ohne", ("Keine Daten", "No data"),
            ("Für diesen Bestand liegt noch kein lesbares Ergebnis vor.",
             "There is no readable result for this data set yet.")))
    elif abbruch and not gesperrt:
        warnungen.append(_warnung(
            key, "abbruch", ("Lauf abgebrochen", "Run cut off"),
            ("Der letzte Lauf ist vor seinem Ende abgebrochen. Wie viele "
             "Petitionen noch fehlen, ist unbekannt.",
             "The last run stopped before it was finished. How many petitions "
             "are still missing is unknown.")))
    elif leer and not any(w["thema"][0].startswith("Entdeckung")
                          for w in warnungen):
        warnungen.append(_warnung(
            key, "leer", ("Nichts gefunden", "Nothing found"),
            ("Der letzte Lauf hat auf der Quellseite keine einzige Petition "
             "gefunden. Die Zahlen stammen aus früheren Läufen.",
             "The last run found not a single petition on the source site. The "
             "numbers are from earlier runs.")))

    # ---- Bleiben die Läufe aus? --------------------------------------------
    alter = None if letzter is None else (jetzt - letzter).days
    if key in LOKALE_PFLEGE:
        # Ein Stempel ohne Zeitzone gilt hier als „nie verzeichnet": lieber
        # einmal zu viel warnen als eine Lücke von Stunden übersehen.
        try:
            if _dt.datetime.fromisoformat(
                    meta["lauf_verlauf"][-1]["zeit"]).tzinfo is None:
                alter = None
        except (KeyError, IndexError, TypeError, ValueError):
            alter = None
        if alter is None or alter > LOKALE_PFLEGE_MAX_TAGE:
            wann = (("nie verzeichnet", "never recorded") if alter is None else
                    (f"vor {alter} Tagen", f"{alter} days ago"))
            grund = (("Diese Daten kommen allein vom Pflege-Rechner: Läuft "
                      "dort der Timer, und geht sein Push durch?",
                      "This data comes from the maintenance machine only: is "
                      "its timer running, and does its push get through?")
                     if key in NUR_LOKAL else
                     ("Weder die Cloud noch der Pflege-Rechner hat seitdem "
                      "einen Lauf beendet.",
                      "Neither the cloud nor the maintenance machine has "
                      "finished a run since."))
            warnungen.append(_warnung(
                key, "pflege", ("Lokale Pflege überfällig",
                                "Local maintenance overdue"),
                (f"Letzter abgeschlossener Lauf {wann[0]} (Schwelle "
                 f"{LOKALE_PFLEGE_MAX_TAGE} Tage). {grund[0]}",
                 f"Last completed run {wann[1]} (threshold "
                 f"{LOKALE_PFLEGE_MAX_TAGE} days). {grund[1]}")))
    elif meta:
        # Ohne Laufbeleg gilt generated_at als OBERGRENZE: es frischt bei jedem
        # Speichern auf, ist es selbst alt, war danach sicher kein Lauf mehr.
        beleg = letzter or generated
        tage = None if beleg is None else (jetzt - beleg).days
        if tage is not None and tage >= EINGEFROREN_TAGE:
            warnungen.append(_warnung(
                key, "alt", ("Kein neuer Lauf", "No recent run"),
                (f"Seit {tage} Tagen ist hier kein Lauf mehr zu Ende gekommen. "
                 f"Die Zahlen sind so alt.",
                 f"No run has finished here for {tage} days. The numbers are "
                 f"that old.")))

    arten = [w["art"] for w in warnungen] + (["leer"] if leer else [])
    lage = min(arten, key=_LAGE_RANG.get) if arten else "ok"

    # ---- Hinweise: nichts zu tun, deshalb zugeklappt -----------------------
    dauer = []
    if ohne_angebot:
        dauer.append(("Die Quelle hat in dieser Sprache zurzeit keine Petitionen",
                      "The source currently has no petitions in this language"))
    fehlt = ohne_titel + platzhalter
    if fehlt:
        dauer.append((
            f"{_tsd(fehlt)} weitere gespeichert, aber ohne brauchbaren Titel "
            f"und deshalb nicht in der App",
            f"{fehlt:,} more stored, but without a usable title and therefore "
            f"not in the app"))
    if kz.get("torsi"):
        dauer.append((f"{kz['torsi']} abgeschnittene Adresse(n) entfernt",
                      f"{kz['torsi']} truncated address(es) removed"))
    pflege = None
    if key in NUR_LOKAL:
        pflege = ("🔄 Diese Daten kommen vom Pflege-Rechner. Die Quelle sperrt "
                  "Abrufe aus der Cloud, deshalb versucht die Cloud es nicht "
                  "mehr. Fällt der Pflege-Rechner länger als "
                  f"{LOKALE_PFLEGE_MAX_TAGE} Tage aus, versucht sie es wieder.",
                  "🔄 This data comes from the maintenance machine. The source "
                  "blocks requests from the cloud, so the cloud no longer "
                  "tries. If the maintenance machine is silent for more than "
                  f"{LOKALE_PFLEGE_MAX_TAGE} days, the cloud tries again.")
    elif key in LOKALE_PFLEGE:
        pflege = ("🔄 Die Cloud holt diese Daten selbst. Der Pflege-Rechner "
                  "läuft zusätzlich, weil die Verbindung aus der Cloud "
                  "zeitweise ausfiel.",
                  "🔄 The cloud fetches this data itself. The maintenance "
                  "machine runs in addition, because the connection from the "
                  "cloud failed at times.")

    return {
        "platform": platform, "key": key, "meta": meta,
        "bestand": len(store), "anzahl": anzahl, "offen": offen,
        "beendet": erreichbar - offen, "offline": anzahl - erreichbar,
        "neu24": neu24, "neu": len(meta.get("new_petitions_last_run") or []),
        "warnungen": warnungen, "lage": lage,
        "hinweise": [b for b in befunde if b.get("stufe") == "hinweis"],
        "dauer": dauer, "pflege": pflege, "letzter": letzter,
        "schlange": _warteschlange(meta, len(store), bilanz, bilanz_gilt,
                                   gesperrt, abbruch, leer, laeuft),
    }


def _warteschlange(meta: dict, bestand: int, bilanz: dict, bilanz_gilt: bool,
                   gesperrt: bool, abbruch: bool, leer: bool,
                   laeuft: bool) -> dict:
    """Was noch zu holen ist: {n, kurz, lang}. n ist None, wenn es niemand weiß.

    ⚠️ „Warteschlange leer" vergleicht mit dem, was der LAUF gefunden hat, nicht
    mit dem Gesamtbestand der Quelle. Vorher stand hier „100 %", und das las
    sich wie „alles erfasst"."""
    def aus(n, kurz, lang):
        return {"n": n, "kurz": kurz, "lang": lang}

    unbekannt = ("Warteschlange unbekannt", "queue unknown")
    if gesperrt:
        return aus(None, unbekannt, (
            f"Die Quelle war im letzten Lauf gesperrt. Die {_tsd(bestand)} "
            f"gespeicherten Petitionen stammen aus früheren Läufen.",
            f"The source was blocked during the last run. The {bestand:,} "
            f"stored petitions are from earlier runs."))
    if not meta:
        return aus(None, unbekannt, ("Noch nichts gespeichert.",
                                     "Nothing stored yet."))
    # Beide Töpfe sind Warteschlange: `offen` hat der letzte Lauf gefunden und
    # nicht geholt, `zurueckgestellt` ist aus früheren Läufen bekannt.
    wartend = (bilanz.get("offen") or 0) + (bilanz.get("zurueckgestellt") or 0)
    if abbruch or laeuft:
        lang = (("Der Lauf ist noch nicht zu Ende.", "The run is not finished yet.")
                if laeuft else
                ("Der letzte Lauf wurde nicht fertig.",
                 "The last run did not finish."))
        if bilanz_gilt:
            stand = _zeit_worte(_schema_zeit(bilanz.get("stand")))
            lang = (f"{lang[0]} Nach dem letzten vollständigen Lauf "
                    f"({stand[0]}) warteten {_tsd(wartend)}.",
                    f"{lang[1]} After the last complete run ({stand[1]}) "
                    f"{wartend:,} were waiting.")
        return aus(None, unbekannt, lang)
    if leer:
        return aus(None, unbekannt, (
            f"Der letzte Lauf hat nichts gefunden. Die {_tsd(bestand)} "
            f"gespeicherten Petitionen stammen aus früheren Läufen.",
            f"The last run found nothing. The {bestand:,} stored petitions are "
            f"from earlier runs."))

    def kurz(n):
        return (("Warteschlange leer", "queue empty") if n == 0 else
                (f"noch {_tsd(n)} in der Warteschlange", f"{n:,} still queued"))

    if bilanz_gilt:
        gefunden = bilanz["gefunden"]
        teile = [(bilanz.get("im_bestand", 0), "gespeichert", "stored"),
                 (bilanz.get("unbrauchbar", 0), "unbrauchbar", "unusable"),
                 (bilanz.get("verworfen", 0), "verworfen", "rejected"),
                 (bilanz.get("dublette", 0), "doppelt", "duplicate"),
                 (bilanz.get("verschwunden", 0), "verschwunden", "gone"),
                 (bilanz.get("zurueckgestellt", 0), "zurückgestellt", "postponed"),
                 (bilanz.get("offen", 0), "noch nicht geholt", "not fetched yet")]
        de = " · ".join(f"{_tsd(z)} {w}" for z, w, _e in teile if z)
        en = " · ".join(f"{z:,} {e}" for z, _w, e in teile if z)
        lang = [f"Gefunden im letzten Lauf: {_tsd(gefunden)}. Davon {de}.",
                f"Found in the last run: {gefunden:,}. Of these {en}."]
        rest = bilanz.get("bestand_ausserhalb", 0)
        if rest:
            # Beim Bundestag etwa die beendeten Petitionen: sie bleiben im
            # Bestand, die Quelle listet sie aber nicht mehr.
            lang[0] += (f" {_tsd(rest)} weitere sind aus früheren Läufen "
                        f"gespeichert.")
            lang[1] += f" {rest:,} more are stored from earlier runs."
        return aus(wartend, kurz(wartend), tuple(lang))

    # Rückfall für Bestände ohne (stimmige) Bilanz. Die Rechnung kennt nur das
    # Register `verworfen`; ein Gleichstand belegt hier nichts, deshalb heißt
    # er „nicht erhoben" und nicht „leer".
    available = meta.get("available") or 0
    erfasst = bestand + len(core.als_register(meta.get("verworfen")))
    grund = ((" Die Bilanz des Laufs geht nicht auf.",
              " The run's own count does not add up.")
             if bilanz.get("fehler") else
             (" Eine genaue Bilanz gibt es erst nach dem nächsten Lauf.",
              " An exact count follows with the next run."))
    if available > erfasst:
        # „von ~" liest auch der Wochenbericht (wochenbericht.py), und zwar
        # ohne Tausenderpunkt.
        return aus(available - erfasst, kurz(available - erfasst), (
            f"{erfasst} von ~{available} gefundenen sind bearbeitet." + grund[0],
            f"{erfasst} of ~{available} found are processed." + grund[1]))
    return aus(None, ("Warteschlange nicht erhoben", "queue not recorded"), (
        f"Gefunden im letzten Lauf: {_tsd(available)}, gespeichert: "
        f"{_tsd(bestand)}." + grund[0],
        f"Found in the last run: {available:,}, stored: {bestand:,}." + grund[1]))


# ==== Bausteine der Kacheln =================================================

def _zahlen(spalten: list[tuple]) -> str:
    """Die Zahlenreihe einer Kachel: [(Zahl, Wort de, Wort en), …]."""
    return '<div class="card-stats">' + "".join(
        '<div class="cs">'
        + (core._zs(_tsd(n), f"{n:,}", tag="div", klasse="n")
           if isinstance(n, int) else f'<div class="n">{n}</div>')
        + core._zs(de, en, klasse="l", tag="div") + "</div>"
        for n, de, en in spalten) + "</div>"


def _zahlenspalten(lagen: list[dict]) -> list[tuple]:
    return [(sum(z[feld] for z in lagen), de, en) for feld, de, en in (
        ("anzahl", "Petitionen", "Petitions"), ("offen", "Offen", "Open"),
        ("beendet", "Beendet", "Ended"), ("offline", "Offline", "Offline"))]


def _lage_pille(lage: str) -> str:
    de, en = _LAGE_WORT[lage]
    return core._zs(de, en, klasse=f"pille {'gut' if lage == 'ok' else 'schlecht'}")


def _neu_marke(ids: list[str]) -> str:
    """„neu seit dem letzten Besuch", unsichtbar, bis der Browser es weiß."""
    return core._zs("neu seit dem letzten Besuch", "new since the last visit",
                    klasse="neu-marke",
                    attrs=f' data-warn="{" ".join(ids)}" hidden')


def _warn_html(lage: dict) -> str:
    """Die Warnungen eines Bestands, immer offen sichtbar.

    ⚠️ Die Hülle muss wörtlich <div class="healthwarn"> bleiben, mit Titel und
    Text als ersten beiden Teilen: so liest sie wochenbericht.py."""
    return "".join(
        '<div class="healthwarn">'
        + core._zs(f"⚠ {w['thema'][0]}", f"⚠ {w['thema'][1]}", tag="b")
        + core._zs(*w["text"]) + _neu_marke([w["id"]]) + "</div>"
        for w in lage["warnungen"])


def _kurzzeile(lagen: list[dict], leere_nennen: bool = True) -> str:
    """Neues und Warteschlange in einer Zeile. Null Neue stehen nicht da."""
    teile = []
    neu = sum(z["neu"] for z in lagen)
    if neu:
        teile.append(core._zs(f"{_tsd(neu)} neu im letzten Lauf",
                              f"{neu:,} new in the last run", klasse="neuzahl"))
    if len(lagen) == 1:
        s = lagen[0]["schlange"]
        if leere_nennen or s["n"] != 0:
            teile.append(core._zs(*s["kurz"],
                                  klasse="" if not s["n"] else "schlange"))
        return " · ".join(teile)
    wartend = sum(z["schlange"]["n"] or 0 for z in lagen)
    unklar = sum(1 for z in lagen if z["schlange"]["n"] is None)
    if wartend:
        teile.append(core._zs(f"noch {_tsd(wartend)} in der Warteschlange",
                              f"{wartend:,} still queued", klasse="schlange"))
    elif not unklar:
        teile.append(core._zs("Warteschlange leer", "queue empty"))
    if unklar:
        teile.append(core._zs(
            f"Warteschlange bei {unklar} von {len(lagen)} Sprachen unbekannt",
            f"queue unknown for {unklar} of {len(lagen)} languages"))
    return " · ".join(teile)


def _bedienteile(platform: core.Platform, schnappschuss: bool
                 ) -> tuple[str, str, str]:
    """(Laufpille, Laufbalken, Listenknopf) der Server-Ansicht.

    Im Pages-Schnappschuss entfällt alles drei: die Listenseiten liegen nicht
    auf Pages (am 8.8.2026 führten alle Kacheln ins 404), und den Lauf kennt
    nur /status, das es dort nicht gibt."""
    if schnappschuss:
        return "", "", ""
    key = core._esc(platform.key)
    return (core._zs("läuft …", "running …", klasse="run-pill"),
            '<div class="mini-progress">'
            '<div class="mini-progress__bar">'
            '<div class="mini-progress__fill"></div></div>'
            '<span class="mini-progress__text"></span></div>',
            core._zs("Zur Liste →", "View list →", tag="a", klasse="card-btn",
                     attrs=f' id="l-{key}" href="{platform.html_file.name}"'
                           f' aria-labelledby="t-{key} l-{key}"'))


def _einzelheiten(lage: dict, mit_zahlen: bool, steckbriefzeile: str = "") -> str:
    """Alles ohne Handlungsbedarf: Hinweise, Dauerzustände, Herkunft, Stand."""
    p, meta = lage["platform"], lage["meta"]
    teile = []
    cat = len(meta.get("categories") or {})
    if mit_zahlen:
        teile.append(_zahlen(_zahlenspalten([lage])))
    teile.append('<p class="klein">' + core._zs(*lage["schlange"]["lang"]) + "</p>")

    # Die Unbrauchbaren zählen als erledigt. Damit das nachprüfbar bleibt,
    # stehen sie hier; vollständig in data/unbrauchbar.json (publish.py).
    register = core.als_register(meta.get("unbrauchbare"))
    if register:
        zeilen = "".join(f"<li>{core._esc(s)}</li>"
                         for s in sorted(register)[:core.UNBRAUCHBAR_ZEIGEN])
        mehr = len(register) - core.UNBRAUCHBAR_ZEIGEN
        if mehr > 0:
            zeilen += core._zs(
                f"… und {mehr} weitere, vollständig in data/unbrauchbar.json",
                f"… and {mehr} more, complete in data/unbrauchbar.json", tag="li")
        teile.append(
            '<details class="unbrauchbar"><summary>'
            + core._zs(f"{len(register)} unbrauchbare Adressen ansehen",
                       f"Show {len(register)} unusable addresses")
            + "</summary>"
            + core._zs("Geholt und geprüft, aber keine Petition: Test-, Entwurfs- "
                       "oder Inhaltsseiten. Der Vermerk läuft ab, eine Seite "
                       "kann also zurückkehren.",
                       "Fetched and checked, but not a petition: test, draft or "
                       "content pages. The note expires, so a page can return.",
                       tag="p", klasse="unbrauchbar__hint")
            + f'<ul class="unbrauchbar__liste">{zeilen}</ul></details>')

    # thema_en/text_en tragen Befunde erst seit dem 8.8.2026; ältere bleiben
    # sichtbar deutsch statt leer.
    for b in lage["hinweise"]:
        thema, text = b.get("thema") or "", b.get("text") or ""
        teile.append(
            '<div class="healthinfo">'
            + core._zs(f"ℹ {thema}", f"ℹ {b.get('thema_en') or thema}", tag="b")
            + core._zs(text, b.get("text_en") or text) + "</div>")
    if lage["dauer"]:
        teile.append('<div class="healthnote">' + core._zs(
            "Dauerzustand: " + " · ".join(d for d, _e in lage["dauer"]),
            "Steady state: " + " · ".join(e for _d, e in lage["dauer"])) + "</div>")
    if lage["pflege"]:
        teile.append('<div class="healthnote">' + core._zs(*lage["pflege"])
                     + "</div>")

    if p.openness_note:
        teile.append('<p class="klein">' + core._zs(
            f"Datenfreigabe: {p.openness_note}",
            f"Data access: {p.openness_note_en or p.openness_note}") + "</p>")
    if cat:
        teile.append('<p class="klein">' + core._zs(
            f"Kategorien: {cat}", f"Categories: {cat}") + "</p>")
    teile.append(steckbriefzeile)
    # Zwei Zeiten, weil sie Verschiedenes sagen: gespeichert wird auch
    # zwischendurch und ohne einen frischen Satz, abgeschlossen nur am Ende.
    verlauf = meta.get("lauf_verlauf") or [{}]
    beleg = verlauf[-1].get("zeit") if isinstance(verlauf[-1], dict) else None
    teile.append(
        '<p class="klein">' + core._zs("Letzter abgeschlossener Lauf:",
                                       "Last completed run:")
        + " " + (_zeit_html(beleg) if lage["letzter"] else
                 core._zs("nicht verzeichnet", "not recorded"))
        + " · " + core._zs("zuletzt gespeichert:", "last saved:")
        + " " + _zeit_html(meta.get("generated_at")) + "</p>")

    n = len(lage["hinweise"]) + len(lage["dauer"])
    kopf = (("Einzelheiten", "Details") if not n else
            ("Einzelheiten und 1 Hinweis", "Details and 1 note") if n == 1 else
            (f"Einzelheiten und {n} Hinweise", f"Details and {n} notes"))
    return ('<details class="mehr"><summary>' + core._zs(*kopf) + "</summary>"
            + '<div class="mehr__innen">' + "".join(teile) + "</div></details>")


def _logo_oder_punkt(platform: core.Platform, schnappschuss: bool,
                     farbe: str) -> str:
    return _logo_chip(platform, schnappschuss, farbe) or (
        f'<span class="card-dot" style="background:{core._esc(farbe)}"></span>'
        if farbe else '<span class="card-dot weact"></span>')


def _live_card(platform: core.Platform, schnappschuss: bool = False,
               steckbriefe: dict | None = None, lage: dict | None = None) -> str:
    """Die Kachel einer Plattform mit nur einem Bestand."""
    lage = lage or _bestandslage(platform, schnappschuss)
    pille, balken, knopf = _bedienteile(platform, schnappschuss)
    farbe, tagline, steckbrief = _steckbrief_teile(platform.key,
                                                   steckbriefe or {})
    key = core._esc(platform.key)
    return f"""
    <section class="card{' auffaellig' if lage['warnungen'] else ''}" id="z-{key}" data-platform="{key}" aria-labelledby="t-{key}">
      <div class="card-head">{_logo_oder_punkt(platform, schnappschuss, farbe)}<h3 id="t-{key}">{core._esc(platform.name)}</h3>
        {pille}{_lage_pille(lage['lage'])}</div>
      {balken}
      {tagline}
      {_warn_html(lage)}
      {_zahlen(_zahlenspalten([lage]))}
      <p class="card-sub">{_kurzzeile([lage])}</p>
      {core._openness_badge(platform)}
      {_einzelheiten(lage, False, steckbrief)}
      {knopf}
    </section>"""


def _zweig_zeile(lage: dict, schnappschuss: bool) -> str:
    """Ein Sprachzweig als kompakte Zeile innerhalb seiner Gruppe."""
    p = lage["platform"]
    pille, balken, knopf = _bedienteile(p, schnappschuss)
    key = core._esc(p.key)
    teile = [core._zs(
        f"{_tsd(lage['anzahl'])} Petition{'' if lage['anzahl'] == 1 else 'en'}, "
        f"{_tsd(lage['offen'])} offen",
        f"{lage['anzahl']:,} petition{'' if lage['anzahl'] == 1 else 's'}, "
        f"{lage['offen']:,} open")]
    # Eine leere Warteschlange ist der Normalfall und steht im Gruppenkopf.
    if rest := _kurzzeile([lage], leere_nennen=False):
        teile.append(rest)
    return f"""
        <div class="zweig{' auffaellig' if lage['warnungen'] else ''}" id="z-{key}" data-platform="{key}">
          <div class="zweig__kopf"><h4 id="t-{key}">{core._esc(_zweigname(p))}</h4>
            {pille}<p class="card-sub">{' · '.join(teile)}</p></div>
          {balken}
          {_warn_html(lage)}
          {_einzelheiten(lage, True)}
          {knopf}
        </div>"""


def _gruppen_card(gruppe: str, lagen: list[dict], schnappschuss: bool,
                  steckbriefe: dict) -> str:
    """Alle Sprachen einer Plattform in einer Kachel."""
    kopf = next((z for z in lagen if z["key"] == gruppe), lagen[0])["platform"]
    farbe, tagline, steckbrief = _steckbrief_teile(gruppe, steckbriefe)
    auff = sum(1 for z in lagen if z["warnungen"])
    n = len(lagen)
    schlimmste = min((z["lage"] for z in lagen if z["warnungen"]),
                     key=_LAGE_RANG.get, default="ok")
    if auff:
        satz = core._zs(
            f"{auff} von {n} Sprachen {'braucht' if auff == 1 else 'brauchen'} "
            f"Aufmerksamkeit",
            f"{auff} of {n} languages need{'s' if auff == 1 else ''} attention",
            tag="p", klasse="gruppe__lage")
    else:
        satz = ""
    g = core._esc(gruppe)
    laufpille = "" if schnappschuss else core._zs(
        "läuft …", "running …", klasse="run-pill gruppe-pille")
    return f"""
    <section class="card gruppe{' auffaellig' if auff else ''}" id="g-{g}" data-gruppe="{g}" aria-labelledby="tg-{g}">
      <div class="card-head">{_logo_oder_punkt(kopf, schnappschuss, farbe)}<h3 id="tg-{g}">{core._esc(kopf.name)}</h3>
        {laufpille}{_lage_pille(schlimmste)}</div>
      {tagline}
      {satz}
      {_zahlen(_zahlenspalten(lagen))}
      <p class="card-sub">{_kurzzeile(lagen)}</p>
      {core._openness_badge(kopf)}
      <details class="zweige"{' open' if auff else ''}>
        <summary>{core._zs(f"{n} Sprachen einzeln", f"{n} languages one by one")}</summary>
        <div class="zweige__liste">{''.join(_zweig_zeile(z, schnappschuss) for z in lagen)}
        </div>
        {steckbrief}
      </details>
    </section>"""


def _placeholder_card(platform: core.Platform, schnappschuss: bool = False) -> str:
    _pille, _balken, knopf = _bedienteile(platform, schnappschuss)
    key = core._esc(platform.key)
    return f"""
    <section class="card placeholder" id="z-{key}" data-platform="{key}" aria-labelledby="t-{key}">
      <div class="card-head"><span class="card-dot other"></span><h3 id="t-{key}">{core._esc(platform.name)}</h3></div>
      {core._openness_badge(platform)}
      <p class="card-sub">{core._zs("Noch keine Daten, der Scraper ist in Vorbereitung.",
                               "No data yet, the scraper is in preparation.")}</p>
      {knopf}
    </section>"""


def _kacheln(platforms: list, lagen: dict[str, dict], schnappschuss: bool,
             steckbriefe: dict) -> str:
    """Alle Gruppen. Was Aufmerksamkeit braucht, steht vorn; darunter zuerst
    die mehrsprachigen, weil sie aufgeklappt die volle Breite einnehmen."""
    fertig = []
    for gruppe, mitglieder in _gruppen(platforms):
        da = [lagen[p.key] for p in mitglieder if p.key in lagen]
        auff = any(z["warnungen"] for z in da)
        if len(mitglieder) > 1 and len(da) == len(mitglieder):
            fertig.append((0 if auff else 2, _gruppen_card(
                gruppe, da, schnappschuss, steckbriefe)))
            continue
        for p in mitglieder:
            fertig.append((1 if auff else 2,
                           _live_card(p, schnappschuss, steckbriefe, lagen[p.key])
                           if p.key in lagen else
                           _placeholder_card(p, schnappschuss)))
    return "\n".join(html for _rang, html in sorted(fertig, key=lambda t: t[0]))


# ==== Zusammenfassung =======================================================

def _zusammenfassung(platforms: list, lagen: dict[str, dict],
                     schnappschuss: bool) -> str:
    """Der Kopf der Seite: wie viele Bestände in Ordnung sind und welche nicht."""
    alle = list(lagen.values())
    faelle = [z for z in alle if z["warnungen"]]
    gut, schlecht = len(alle) - len(faelle), len(faelle)
    if schlecht:
        titel = (f"{gut} in Ordnung, {schlecht} "
                 f"{'braucht' if schlecht == 1 else 'brauchen'} Aufmerksamkeit",
                 f"{gut} fine, {schlecht} need{'s' if schlecht == 1 else ''} "
                 f"attention")
    else:
        titel = (f"Alle {gut} in Ordnung", f"All {gut} fine")
    n_gruppen = len(_gruppen(platforms))

    werte = [(sum(z["anzahl"] for z in alle), "Petitionen in der App",
              "petitions in the app"),
             (sum(z["offen"] for z in alle), "davon offen", "of these open")]
    neu = sum(z["neu24"] for z in alle)
    if neu:
        werte.append((neu, "neu in 24 Stunden", "new in 24 hours"))
    zahlen = "".join(
        "<div>" + core._zs(_tsd(n), f"{n:,}", tag="dd")
        + core._zs(de, en, tag="dt") + "</div>" for n, de, en in werte)

    laeufe = [z["letzter"] for z in alle if z["letzter"]]
    if laeufe:
        iso = max(laeufe).isoformat()
        lauf = (core._zs("Letzter abgeschlossener Lauf:", "Last completed run:")
                + " " + _zeit_html(iso)
                + f' <span data-alter="{core._esc(iso)}"></span>')
    else:
        lauf = core._zs("Letzter abgeschlossener Lauf: nicht verzeichnet",
                        "Last completed run: not recorded")

    zeilen = []
    for z in faelle:
        p = z["platform"]
        stamm = p.key.split("_")[0]
        geschwister = [q for q in platforms if q.key.split("_")[0] == stamm]
        name = p.name if len(geschwister) == 1 else (
            f"{next((q for q in geschwister if q.key == stamm), p).name}"
            f" · {_zweigname(p)}")
        zeilen.append(
            f'<li><a href="#z-{core._esc(p.key)}">{core._esc(name)}</a> '
            + core._zs(" · ".join(w["kurz"][0] for w in z["warnungen"]),
                       " · ".join(w["kurz"][1] for w in z["warnungen"]))
            + " " + _neu_marke([w["id"] for w in z["warnungen"]]) + "</li>")
    liste = (f'<ul class="ueb__faelle">{"".join(zeilen)}</ul>' if zeilen else "")

    # Das Alter der Seite rechnet der Browser aus: bleibt der Lauf stehen,
    # entsteht keine neue Seite, und die alte kann es nicht selbst wissen.
    alt = (f'<p class="ueb__alt" id="ueb-alt" hidden '
           f'data-stand="{core._esc(core.now_iso())}" '
           f'data-grenze="{SAMMELLAUF_AUFFAELLIG_H}"></p>'
           if schnappschuss else "")
    return f"""<section class="ueb{' auffaellig' if schlecht else ''}" aria-labelledby="ueb-titel">
    {core._zs(*titel, tag="h2", attrs=' id="ueb-titel"')}
    {alt}
    <p class="ueb__neu" id="ueb-neu" hidden></p>
    {liste}
    <dl class="ueb__zahlen">{zahlen}</dl>
    <p class="klein">{lauf}</p>
    <p class="klein">{core._zs(
        f"Gezählt werden {len(alle)} Bestände auf {n_gruppen} Plattformen, "
        f"je Sprache einer.",
        f"Counted are {len(alle)} data sets on {n_gruppen} platforms, one per "
        f"language.")}</p>
  </section>"""


# Alter in Worten, Merkliste der Warnungen, Sprungziele aufklappen. Läuft nach
# dem Sprachumschalter und schreibt wie er data-de/data-en, damit ein späterer
# Sprachwechsel nichts verliert.
_UEBERSICHT_SKRIPT = """<script>
(function(){
  function setz(k, de, en){
    if (!k) return;
    k.setAttribute("data-de", de);
    k.setAttribute("data-en", en);
    k.textContent = PM_T(de, en);
  }
  function alter(iso){
    var t = Date.parse(iso || "");
    if (!t) return null;
    // Eine nachgehende Uhr ergäbe Negatives; 0 ist dann die ehrliche Angabe.
    var std = Math.max(0, (Date.now() - t) / 3600000), tage = Math.floor(std / 24);
    var h = Math.floor(std);
    return {std: std, w: tage >= 2 ? ["vor " + tage + " Tagen", tage + " days ago"]
      : h >= 2 ? ["vor " + h + " Stunden", h + " hours ago"]
      : h === 1 ? ["vor 1 Stunde", "1 hour ago"]
      : ["vor weniger als 1 Stunde", "less than 1 hour ago"]};
  }
  document.querySelectorAll("[data-alter]").forEach(function(k){
    var a = alter(k.getAttribute("data-alter"));
    if (a) setz(k, "(" + a.w[0] + ")", "(" + a.w[1] + ")");
  });
  var alt = document.getElementById("ueb-alt");
  var a = alt && alter(alt.getAttribute("data-stand"));
  if (a && a.std > parseFloat(alt.getAttribute("data-grenze"))){
    setz(alt, "⚠ Diese Seite wurde " + a.w[0] + " erstellt und müsste längst "
              + "erneuert sein. Der Lauf steht vermutlich still.",
              "⚠ This page was made " + a.w[1] + " and should have been renewed "
              + "by now. The run has probably stopped.");
    alt.hidden = false;
  }

  // Welche Warnungen sind neu? Verglichen wird mit dem letzten BESUCH, nicht
  // mit dem letzten Laden: wer binnen 30 Minuten neu lädt, sieht die Marken
  // weiter. Beim ersten Besuch und bei gesperrtem Speicher gilt nichts als neu.
  var SPEICHER = "pmDashWarnungen", BESUCH = 30 * 60000;
  var marken = [].slice.call(document.querySelectorAll("[data-warn]"));
  function ids(k){ return (k.getAttribute("data-warn") || "").split(" "); }
  var alle = [];
  marken.forEach(function(k){
    ids(k).forEach(function(i){ if (i && alle.indexOf(i) < 0) alle.push(i); });
  });
  var war = null, jetzt = Date.now();
  try { war = JSON.parse(localStorage.getItem(SPEICHER) || "null"); } catch (e) {}
  var basis = alle;
  if (war && Array.isArray(war.gesehen)){
    var seit = jetzt - war.zeit;
    basis = (seit >= 0 && seit < BESUCH && Array.isArray(war.basis))
            ? war.basis : war.gesehen;
  }
  function neu(i){ return i && basis.indexOf(i) < 0; }
  marken.forEach(function(k){ if (ids(k).some(neu)) k.hidden = false; });
  var n = alle.filter(neu).length;
  if (n){
    var z = document.getElementById("ueb-neu");
    setz(z, n === 1 ? "1 Warnung ist neu seit dem letzten Besuch."
                    : n + " Warnungen sind neu seit dem letzten Besuch.",
            n === 1 ? "1 warning is new since the last visit."
                    : n + " warnings are new since the last visit.");
    z.hidden = false;
  }
  try {
    localStorage.setItem(SPEICHER,
      JSON.stringify({basis: basis, gesehen: alle, zeit: jetzt}));
  } catch (e) {}

  // Ein Sprungziel in einem zugeklappten Abschnitt wäre unsichtbar.
  function oeffne(){
    var ziel = document.getElementById(decodeURIComponent(location.hash.slice(1)));
    if (!ziel) return;
    for (var k = ziel; k; k = k.parentElement)
      if (k.tagName === "DETAILS") k.open = true;
    ziel.scrollIntoView();
  }
  window.addEventListener("hashchange", oeffne);
  if (location.hash) oeffne();
})();
</script>"""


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
        '  <summary>' + core._zs("Zuwachs je Tag", "Growth per day", tag="h3") + '</summary>\n'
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
        # Sitzung. Es ist hier NICHT vorausgesetzt: ohne das Feld zählen die
        # LOKALE_PFLEGE-Bestände als lokal und alle anderen als Cloud.
        verlauf = meta.get("lauf_verlauf") or []
        if isinstance(verlauf[-1], dict) and verlauf[-1].get("herkunft"):
            f["herkunft_bekannt"] = True
        # ⚠️ openpetition holen BEIDE: der jüngste Eintrag kann aus der Cloud
        # stammen und wäre dann kein Beleg für den Pflege-Rechner.
        lokal = key in LOKALE_PFLEGE
        aus_cloud = (core.verlauf_herkunft(verlauf[-1]) == core.HERKUNFT_CI
                     or not lokal)
        if aus_cloud and (f["cloud"] is None or letzter > f["cloud"]):
            f["cloud"] = letzter
        if lokal:
            for eintrag in reversed(verlauf):
                zeit = (_schema_zeit(eintrag.get("zeit"))
                        if isinstance(eintrag, dict) and
                        core.verlauf_herkunft(eintrag) != core.HERKUNFT_CI
                        else None)
                if zeit is not None:
                    if f["lokal"] is None or zeit > f["lokal"]:
                        f["lokal"] = zeit
                    break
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


def _schema_datum(letzter, sprache: str = "de") -> str:
    """Der Beleg-Zeitpunkt in Worten (UTC)."""
    if letzter is None:
        return "—"
    return _zeit_worte(letzter)[sprache == "en"]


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
    details.schema{margin-top:12px;background:var(--surface);
        border:1px solid var(--line);border-radius:14px;padding:0}
    details.schema>summary{cursor:pointer;padding:16px 20px;font-weight:700;
        list-style:none;display:flex;align-items:center;gap:10px}
    details.schema>summary::-webkit-details-marker{display:none}
    details.schema>summary h3{margin:0;font-size:inherit}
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
  var form = {dateStyle: "medium", timeStyle: "short"};
  var wann = new Date(t).toLocaleString("de-DE", form) + " Uhr";
  var wannEn = new Date(t).toLocaleString("en-GB", form);
  var stufe = std > aus ? "ausfall" : (std > auff ? "auffaellig" : "frisch");
  var vde = "Stand " + wann + " \\u00b7 " + de;
  var ven = "As of " + wannEn + " \\u00b7 " + en;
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
         "Built " + wannEn + " \\u00b7 " + en + ".");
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
         + ". Die Bahn „Auf dem PC\\u201c bleibt gebacken.",
         "Stripes in the diagram: live state of the cloud chain, fetched at "
         + wann + ". The „on the PC\\u201c lane stays baked.");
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
    n_scrape = _schema_naechster_taeglich(jetzt, [(3, 17), (15, 17)])
    zc_de = (f"Letzter abgeschlossener Lauf: {_schema_datum(f['cloud'])} ({alt_cloud[0]})"
             if f["cloud"] else "Kein abgeschlossener Lauf belegt")
    zc_en = (f"Last completed run: {_schema_datum(f['cloud'], 'en')} ({alt_cloud[1]})"
             if f["cloud"] else "No completed run on record")

    # --- Lokale Pflege ------------------------------------------------------
    # Schwelle NICHT neu erfunden: LOKALE_PFLEGE_MAX_TAGE ist die Schwelle, mit
    # der die Kacheln schon warnen. Zwei verschiedene Schwellen für dieselbe
    # Sache wären ein Widerspruch auf einer Seite.
    st_lokal = _schema_stufe(f["lokal"], jetzt, LOKALE_PFLEGE_MAX_TAGE * 24 / 2,
                             LOKALE_PFLEGE_MAX_TAGE * 24)
    alt_lokal = _schema_alter(f["lokal"], jetzt)
    zl_de = (f"Letzte lokale Pflege: {_schema_datum(f['lokal'])} ({alt_lokal[0]})"
             if f["lokal"] else "Keine lokale Pflege belegt")
    zl_en = (f"Last local maintenance: {_schema_datum(f['lokal'], 'en')} ({alt_lokal[1]})"
             if f["lokal"] else "No local maintenance on record")

    # --- Change.org ---------------------------------------------------------
    st_co = _schema_stufe(f["changeorg"], jetzt, SAMMELLAUF_AUFFAELLIG_H,
                          SAMMELLAUF_AUSFALL_H)
    zo_de = (f"Letzter Abschluss: {_schema_datum(f['changeorg'])} "
             f"({_schema_alter(f['changeorg'], jetzt)[0]})"
             if f["changeorg"] else "Kein Abschluss belegt")
    zo_en = (f"Last completion: {_schema_datum(f['changeorg'], 'en')} "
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
                      (318, "AUF DEM PC", "ON THE PC"),
                      (332, "(PFLEGE)", "(LOCAL)"),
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
          z_en=f"{plan_en}. Next start {_schema_datum(n_scrape, 'en')}"),
        # ⚠️ Seit 17.9.2026 KEINE feste Uhrzeit mehr: der Timer startet 20 min
        # nach dem ENDE des letzten Laufs (OnUnitInactiveSec), solange der
        # Rechner an ist. Hier eine Uhrzeit zu nennen wäre Scheingenauigkeit —
        # und die frühere Angabe „20:15" war nach der Umstellung schlicht
        # falsch, also schädlicher als gar keine. Angegeben wird der ABSTAND.
        k(272, 46, 132, 46, "trig", "Timer, laufend", "Timer, continuous",
          "Pflege-Rechner", "maintenance PC", zustand="plan",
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
                + _schema_datum(_schema_naechster_montag(jetzt, 6, 17), "en"))),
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
          f"{f['live'] - len(NUR_LOKAL)} Bestände",
          f"{f['live'] - len(NUR_LOKAL)} data sets", zustand=st_cloud,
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
        k(272, 318, 188, 44, "run", "Lokal gepflegt", "Maintained locally",
          " · ".join(sorted(LOKALE_PFLEGE)), " · ".join(sorted(LOKALE_PFLEGE)),
          marke="2",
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
        ("2", "Zwei Bestände pflegt auch ein eigener Rechner",
         "Two data sets are also maintained by a separate computer",
         "Das Europäische Parlament sperrt Abrufe aus der Cloud, dieser Bestand "
         "kommt allein vom Pflege-Rechner. OpenPetition holt die Cloud selbst; "
         "der Pflege-Rechner läuft dort zusätzlich, weil die Verbindung aus der "
         "Cloud zeitweise ausfiel.",
         "The European Parliament blocks requests from the cloud, so that data "
         "set comes from the maintenance computer only. OpenPetition is fetched "
         "by the cloud itself; the maintenance computer runs there in addition, "
         "because the connection from the cloud failed at times."),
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
        + _schema_datum(n_scrape, "en") + ".",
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
        "Timer laufend · git pull · Lokal gepflegt · Stände pushen",
        "Continuous timer · git pull · Maintained locally · push the stores",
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
            "auffaellig", "Gesperrte Quellen", "Blocked sources",
            "Warum etwas nicht läuft", "Why something is not running",
            f"{len(f['gesperrt'])} Zweige meldeten zuletzt einen ausgelassenen "
            f"Host: {g_liste}. Dort sperrt die Quelle den Abruf; der Bestand "
            f"bleibt eingefroren, bis wieder ein Lauf durchkommt.",
            f"{len(f['gesperrt'])} branches last reported a skipped host: "
            f"{g_liste}. The source blocks the request there; the store stays "
            f"frozen until a run gets through again.",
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
            "sie entstand. Wie lange das her ist, rechnet der Browser aus: ",
            "This page is the result of that step, so it ran when the page was "
            "made. How long ago that was is worked out by the browser: ",
            "Quelle: Bauzeitpunkt dieser Seite gegen die Uhr des eigenen Geräts. "
            "Bewusst nicht gegen eine Angabe vom Server — käme die Kette zum "
            "Erliegen, entstünde gar keine neue Seite mehr, und jede "
            "Server-Angabe darauf bliebe für immer auf ihrem letzten guten "
            "Wert stehen.",
            "Source: this page's build time against the device's own clock. "
            "Deliberately not against a server value — if the chain stopped, "
            "no new page would be produced at all, and every server value on "
            "it would stay frozen at its last good reading.",
            attrs=' id="zust-seite"',
            extra=core._zs("(wird gleich ausgerechnet)",
                      "(being worked out)",
                      tag="p", klasse="zust-s",
                      attrs=' id="zust-seite-alter"')))
    else:
        rows.append(zeile(
            "plan", "publish.py · Pages · App-Daten · Web-App",
            "publish.py · Pages · app data · web app",
            "Veröffentlichen", "Publishing",
            "Kein Beleg. Dies ist die Server-Fassung: sie entsteht bei jedem "
            "Abruf neu und sagt deshalb nichts darüber, wann zuletzt "
            "veröffentlicht wurde. Das steht nur auf der Seite, die auf Pages "
            "liegt.",
            "No evidence. This is the server version: it is rebuilt "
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
            "ein Zwischenspeicher für die Sitzung. Den Timer auf dem "
            "Pflege-Rechner erreicht diese Abfrage NICHT.",
            "Source: public GitHub REST API, unauthenticated. Limit 60 "
            "requests per hour per address — hence one request per view and a "
            "per-session cache. This query does NOT reach the timer on the "
            "maintenance computer.",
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
            + core._zs("Streifen im Bild: gebackener Stand vom " + _zeit_worte(_schema_zeit(stand_iso))[0]
                  + " — sie stammen aus den Beständen, nicht aus einer "
                    "Live-Abfrage.",
                  "Stripes in the diagram: baked state from " + _zeit_worte(_schema_zeit(stand_iso))[1]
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
                            "How the collection works", tag="h3") + stand + '</summary>\n'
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
    keinen Server, also auch nichts zu bedienen — siehe ``_bedienteile``.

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
    lagen = {p.key: _bestandslage(p, schnappschuss)
             for p in platforms if p.is_live}
    schlecht = sum(1 for z in lagen.values() if z["warnungen"])
    tmpl = _DASHBOARD_TEMPLATE
    tmpl = tmpl.replace("{{MODUS}}", ' data-modus="schnappschuss"'
                        if schnappschuss else "")
    # Auch data-title-*: der Sprachumschalter schreibt den Titel daraus neu.
    tmpl = tmpl.replace("{{TITELZAHL}}", f"({schlecht}) " if schlecht else "")
    tmpl = tmpl.replace("{{SUBNOTE}}", _SUB_SCHNAPPSCHUSS if schnappschuss
                        else _SUB_SERVER)
    tmpl = tmpl.replace("{{RUNALL}}", "" if schnappschuss else _RUNALL_ROW)
    tmpl = _i18n_einsetzen(tmpl)
    for platzhalter, inhalt in _I18N_BLOECKE.items():
        tmpl = tmpl.replace(platzhalter, inhalt)
    tmpl = tmpl.replace("{{GENERATED}}", _zeit_html(core.now_iso()))
    tmpl = tmpl.replace("{{ZUSAMMENFASSUNG}}",
                        _zusammenfassung(platforms, lagen, schnappschuss))
    tmpl = tmpl.replace("{{CARDS}}", _kacheln(platforms, lagen, schnappschuss,
                                              steckbriefe))
    tmpl = tmpl.replace("{{UEBERSICHT_JS}}", _UEBERSICHT_SKRIPT)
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
    tmpl = tmpl.replace("{{GENERATED}}", _zeit_html(core.now_iso()))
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
_SUB_SERVER = core._zs("Die Detaillisten stehen hinter „Zur Liste“.",
                       "The detailed lists are behind “View list”.")
_SUB_SCHNAPPSCHUSS = (
    core._zs("Momentaufnahme nach dem letzten Lauf, nur zum Lesen.",
             "Snapshot taken after the last run, read only.")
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
    # „Erstellt", nicht „Datenstand": der Bau der Seite belegt keine frischen
    # Daten. Wann die kamen, steht beim letzten abgeschlossenen Lauf.
    "{{STANDLABEL}}": core._zs("Seite erstellt:", "Page made:"),
    "{{H_PLATTFORMEN}}": core._zs("Plattformen", "Platforms", tag="h2"),
    "{{H_MEHR}}": core._zs("Hintergrund", "Background", tag="h2"),
    "{{H_LEGENDE}}": core._zs("Was die Angaben bedeuten", "What the labels mean",
                              tag="h3"),
    "{{LEGENDTITLE}}": core._zs("Punkte: Wie offen gibt die Plattform ihre Daten "
                                "frei?",
                                "Dots: how openly does the platform share its "
                                "data?", tag="b"),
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
        core._zs("„Warteschlange leer“", "“Queue empty”", tag="b") + " " +
        core._zs("heißt: Alles, was der letzte Lauf auf der Quellseite gefunden "
                 "hat, ist bearbeitet. Es heißt nicht, dass jede Petition der "
                 "Plattform erfasst ist. Eine Gesamtzahl nennt bisher nur "
                 "innn.it.",
                 "means: everything the last run found on the source site has "
                 "been processed. It does not mean that every petition of the "
                 "platform is covered. So far only innn.it reports a total.")),
    "{{LEGENDNOTE2}}": (
        core._zs("„Offen“", "“Open”", tag="b") + " " +
        core._zs("sind Petitionen, die noch unterschrieben werden können. "
                 "„Offline“ sind solche, deren Seite nicht mehr erreichbar ist.",
                 "are petitions that can still be signed. “Offline” are those "
                 "whose page can no longer be reached.")),
}

_RUNALL_ROW = f"""<div class="runall-row">
    <button id="run-all" class="runall-btn" type="button">
      <span class="sp"></span>{core._zs("Alle Scraper starten", "Run all scrapers")}</button>
    <span class="runall-status" id="run-all-status"></span>
  </div>"""

_DASHBOARD_TEMPLATE = """<!DOCTYPE html>
<html lang="de"{{MODUS}}
      data-title-de="{{TITELZAHL}}Petitions-Monitor · Dashboard"
      data-title-en="{{TITELZAHL}}Petition Monitor · Dashboard">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{{TITELZAHL}}Petitions-Monitor · Dashboard</title>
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
  .head-top{margin-bottom:8px}
  .head-top .eyebrow{margin-right:auto}
  main h2{margin:28px 0 12px;font-size:19px}
  [hidden]{display:none!important}
  .klein{margin:0;font-size:12px;line-height:1.5;color:var(--muted)}

  /* Zusammenfassung */
  .ueb{background:var(--surface);border:1px solid var(--line);
       border-left:6px solid var(--online);border-radius:14px;padding:18px 20px}
  .ueb.auffaellig{border-left-color:var(--offline)}
  .ueb h2{margin:0 0 10px;font-size:clamp(20px,3vw,26px);line-height:1.25}
  .ueb__faelle{list-style:none;margin:0 0 14px;padding:0}
  .ueb__faelle li{padding:4px 0;border-top:1px solid var(--line)}
  .ueb__faelle a{display:inline-block;padding:3px 0;min-height:26px;
      color:var(--indigo);font-weight:650}
  .ueb__alt,.ueb__neu{margin:0 0 10px;padding:8px 10px;border-radius:8px;
      background:var(--warn-bg);color:var(--warn-ink);
      border:1px solid var(--warn-line);font-weight:650}
  .ueb__zahlen{display:flex;flex-wrap:wrap;gap:10px 24px;margin:0 0 10px}
  .ueb__zahlen div{display:flex;flex-direction:column}
  .ueb__zahlen dd{margin:0;font-family:var(--mono);font-size:22px;font-weight:700;
      font-variant-numeric:tabular-nums}
  .ueb__zahlen dt{order:2;font-size:12px;color:var(--muted)}
  .neu-marke{display:inline-block;padding:2px 8px;border-radius:999px;
      background:var(--warn-ink);color:var(--surface);font-size:11px;font-weight:700}

  /* Volle Breite, Spalten ab 320px. min(100%,…): sonst ist die Spalte auf
     einem 320px-Schirm breiter als der Platz neben den Rändern. */
  .grid{display:grid;gap:16px;align-items:start;
        grid-template-columns:repeat(auto-fill,minmax(min(100%,320px),1fr))}
  .card{background:var(--surface);border:1px solid var(--line);
        border-radius:14px;padding:16px 18px;min-width:0}
  .card.auffaellig{border-color:var(--offline)}
  .sub-link{color:var(--indigo);font-weight:650;display:inline-block;
      padding:3px 0;min-height:24px}
  .card-head{display:flex;flex-wrap:wrap;align-items:center;gap:6px 10px;
      margin-bottom:8px}
  .card-head h3{margin:0;font-size:18px;min-width:0;overflow-wrap:anywhere}
  .card-dot{width:12px;height:12px;border-radius:50%;display:inline-block}
  .card-dot.weact{background:var(--indigo)}
  .card-dot.other{background:var(--muted)}
  .pille{margin-left:auto;padding:3px 10px;border-radius:999px;font-size:12px;
      font-weight:700}
  .pille.gut{background:var(--online-bg);color:var(--online)}
  .pille.schlecht{background:var(--warn-bg);color:var(--warn-ink);
      border:1px solid var(--warn-line)}
  /* Feste helle Fläche unter dem Logo: die Bögen tragen teils currentColor,
     das in einem <img> zu Schwarz wird, auf dunkler Kachel also unsichtbar. */
  .plogo{display:inline-flex;align-items:center;justify-content:center;
      width:60px;height:38px;flex:none;background:#ffffff;border-radius:7px;
      border:1px solid var(--line);padding:5px}
  .plogo img{width:48px;height:26px;object-fit:contain;display:block}
  .tagline{margin:0 0 10px;font-size:12.5px;color:var(--muted)}
  .steckbrief{margin:0;font-size:12px;line-height:1.5;color:var(--muted)}
  .card-stats{display:grid;grid-template-columns:repeat(4,auto);gap:8px;
      justify-content:space-between;max-width:420px;margin-bottom:8px}
  .cs .n{font-family:var(--mono);font-size:18px;font-weight:700;
      font-variant-numeric:tabular-nums}
  .cs .l{font-size:11.5px;color:var(--muted)}
  .card-sub{color:var(--muted);font-size:12.5px;margin:0 0 8px}
  .neuzahl{color:var(--online);font-weight:650}
  .schlange{color:var(--amp3-ink);font-weight:650}
  .gruppe__lage{margin:0 0 10px;font-weight:650;color:var(--warn-ink)}

  /* Aufklappbares: jede Zeile mindestens 28px hoch, damit sie sich treffen
     lässt. */
  .card summary{cursor:pointer;padding:5px 0;min-height:28px;font-size:12.5px;
      font-weight:650;color:var(--indigo)}
  .card summary:focus-visible{outline:2px solid var(--indigo);outline-offset:2px;
      border-radius:6px}
  .mehr__innen{display:grid;gap:8px;padding:4px 0 8px;min-width:0;
      overflow-wrap:anywhere}
  .mehr__innen>*{min-width:0}
  .zweige>.steckbrief{border-top:1px solid var(--line);padding:10px 0 4px}

  /* Sprachzweige. Eine aufgeklappte Gruppe nimmt die ganze Breite, sonst
     stünden 19 Zeilen in einer Spalte neben leerem Grund. */
  .gruppe:has(>.zweige[open]){grid-column:1/-1}
  .zweige__liste{display:grid;gap:0 24px;align-items:start;
      grid-template-columns:repeat(auto-fill,minmax(min(100%,290px),1fr))}
  .zweig{padding:10px 0 4px;border-top:1px solid var(--line);min-width:0}
  .zweig__kopf{display:flex;flex-wrap:wrap;align-items:center;gap:4px 10px}
  .zweig h4{margin:0;font-size:14px}
  .zweig .card-sub{margin:0}
  .zweig .healthwarn{margin:6px 0}
  .zweig .cs .n{font-size:15px}
  .zweig .card-stats{margin:0}

  .unbrauchbar{font-size:12px;color:var(--muted)}
  .unbrauchbar__hint{margin:4px 0 2px}
  .unbrauchbar__liste{margin:0;padding-left:16px;max-height:190px;
    overflow-y:auto;word-break:break-all}
  .healthwarn{margin:0 0 10px;padding:8px 10px;border-radius:8px;font-size:12.5px;
              line-height:1.4;background:var(--warn-bg);color:var(--warn-ink);
              border:1px solid var(--warn-line);overflow-wrap:anywhere}
  .healthwarn b{display:block;font-weight:700}
  .healthwarn .neu-marke{margin-top:4px}
  /* Hinweis: anders als erwartet, aber nichts ist kaputt. Blau statt rot. */
  .healthinfo{padding:8px 10px;border-radius:8px;font-size:12px;
              line-height:1.4;background:var(--info-bg);color:var(--info-ink);
              border:1px solid var(--info-line)}
  .healthinfo b{display:block;font-weight:700}
  .healthnote{padding:6px 10px;border-radius:8px;font-size:12px;
              line-height:1.4;background:var(--bg);color:var(--muted);
              border:1px solid var(--line)}
  .card-btn{display:inline-block;padding:4px 0;min-height:26px;font-weight:650;
      color:var(--indigo)}
  .run-pill{display:none;align-items:center;font-size:11px;font-weight:700;
      color:var(--on-accent);background:var(--indigo);border-radius:999px;
      padding:3px 9px}
  .mini-progress{display:none;align-items:center;gap:8px;margin:0 0 10px}
  .mini-progress__bar{flex:1;height:5px;background:var(--bg);border-radius:999px;
      overflow:hidden}
  .mini-progress__fill{height:100%;background:var(--indigo);width:0%;
      transition:width .4s}
  .mini-progress__text{font-family:var(--mono);font-size:11px;color:var(--muted);
      white-space:nowrap}
  /* Ampel: Wie kooperativ gibt die Plattform ihre Petitionen frei? */
  .amp{display:flex;align-items:center;gap:8px;margin:0 0 6px;cursor:help}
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
      margin-top:14px;font-size:12px;color:var(--muted)}
  .legend b{flex-basis:100%}
  .legend b{font-weight:700;letter-spacing:.03em}
  .legend .lg{display:inline-flex;align-items:center;gap:5px}
  .legend .lg i{width:9px;height:9px;border-radius:50%;display:inline-block}
  /* Die fünf Punkte standen als style="background:#…" im Markup und waren
     damit dem Dunkelmodus entzogen — Inline-Stil schlägt jede Regel. */
  .lg-5{background:var(--amp5)} .lg-4{background:var(--amp4)}
  .lg-3{background:var(--amp3)} .lg-2{background:var(--amp2)}
  .lg-1{background:var(--amp1)}
  .legend-note{margin:0 0 8px;max-width:70ch;font-size:12.5px;line-height:1.5;
      color:var(--muted)}
  .legend-note b{color:var(--ink);font-weight:700}
{{LANGCSS}}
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
</header>
<main>
  {{ZUSAMMENFASSUNG}}
  {{H_PLATTFORMEN}}
  <div class="grid">
{{CARDS}}
  </div>
  {{H_MEHR}}
  <details class="schema">
    <summary>{{H_LEGENDE}}</summary>
    <div class="schema-body">
      <p class="legend-note">{{LEGENDNOTE}}</p>
      <p class="legend-note">{{LEGENDNOTE2}}</p>
      <div class="legend">{{LEGENDTITLE}}
        <span class="lg"><i class="lg-5"></i>{{LG5}}</span>
        <span class="lg"><i class="lg-4"></i>{{LG4}}</span>
        <span class="lg"><i class="lg-3"></i>{{LG3}}</span>
        <span class="lg"><i class="lg-2"></i>{{LG2}}</span>
        <span class="lg"><i class="lg-1"></i>{{LG1}}</span>
      </div>
    </div>
  </details>
{{SCHEMA}}
</main>
{{I18N}}
{{UEBERSICHT_JS}}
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
      document.querySelectorAll("[data-platform]").forEach(function(card){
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
      // Eine zugeklappte Gruppe verdeckt die Laufpille ihres Zweigs.
      document.querySelectorAll("[data-gruppe]").forEach(function(g){
        var an = [].some.call(g.querySelectorAll("[data-platform]"), function(k){
          var e = map[k.dataset.platform];
          return !!(e && e.running);
        });
        g.querySelector(".gruppe-pille").style.display = an ? "inline-flex" : "none";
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

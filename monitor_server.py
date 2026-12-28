#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Lokaler Server für `monitor.py --serve`: Dashboard ansehen, Läufe starten.

Bis 28.12.2026 Teil von petitions_core.py.
"""
from __future__ import annotations

import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import dashboard
import petitions_core as core

# ----------------------------------------------------------------------------
# Lokaler Monitor-Server
# ----------------------------------------------------------------------------
_SERVER_PLATFORMS: list[core.Platform] = []
_SERVER_ARGS = None


_HTML_WRITE_LOCK = threading.Lock()    # Dashboard-Schreiben bei Parallel-Läufen


def _background_scrape(platform: core.Platform) -> None:
    core.set_progress_platform(platform.key)
    core.prog(running=True, phase="start", current=0, total=0,
         message="Starte …", error=None, finished_at=None)
    try:
        platform.run(_SERVER_ARGS)
    except Exception as exc:                       # noqa: BLE001
        core.prog(error=str(exc))
        core.log(f"Scrape-Fehler ({platform.key}): {exc}")
    finally:
        core.prog(running=False, phase="done", finished_at=core.now_iso())
        # Dashboard nach jedem Lauf aktualisieren (statische Datei)
        try:
            with _HTML_WRITE_LOCK:
                dashboard.write_dashboard(_SERVER_PLATFORMS)
        except Exception:
            pass


class MonitorHandler(BaseHTTPRequestHandler):
    def _send(self, code: int, body, ctype: str = "application/json") -> None:
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", f"{ctype}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    @staticmethod
    def _launch(platform: core.Platform) -> bool:
        """Startet den Lauf einer Plattform, falls sie nicht schon läuft."""
        with core.PROGRESS_LOCK:
            entry = core.PROGRESS_MAP.get(platform.key)
            if entry and entry.get("running"):
                return False
            core.PROGRESS_MAP.setdefault(platform.key,
                                    core._fresh_progress(platform.key))["running"] = True
        threading.Thread(target=_background_scrape, args=(platform,),
                         daemon=True).start()
        return True

    def _start_run(self, platform: core.Platform) -> None:
        started = self._launch(platform)
        self._send(200, json.dumps({"started": started,
                                    "running": not started,
                                    "platform": platform.key}))

    def _start_run_all(self) -> None:
        """Startet ALLE Live-Plattformen parallel (jede drosselt nur ihren
        eigenen Ziel-Host, daher unbedenklich)."""
        live = [p for p in _SERVER_PLATFORMS if p.is_live]
        started = [p.key for p in live if self._launch(p)]
        self._send(200, json.dumps({"started": bool(started),
                                    "platforms": started}))

    def _platform_for_run(self):
        qs = parse_qs(urlparse(self.path).query)
        key = (qs.get("platform") or [""])[0]
        live = [p for p in _SERVER_PLATFORMS if p.is_live]
        if not key:
            return live[0] if live else None
        return next((p for p in live if p.key == key), None)

    def do_GET(self):
        path = urlparse(self.path).path
        platform = next(
            (p for p in _SERVER_PLATFORMS
             if path in (f"/{p.key}", f"/{p.html_file.name}")), None)
        data_platform = next(
            (p for p in _SERVER_PLATFORMS
             if p.data_file and path == f"/{p.data_file.name}"), None)

        if path in ("/", "/index.html", "/dashboard", "/dashboard.html"):
            self._send(200, dashboard.build_dashboard(_SERVER_PLATFORMS), "text/html")
        elif platform is not None and platform.is_live:
            store = core.store_zur_anzeige(platform.data_file)
            self._send(200, dashboard.build_list_html(store, platform), "text/html")
        elif platform is not None:
            self._send(200, dashboard.build_placeholder_page(platform), "text/html")
        elif path == "/status":
            qs = parse_qs(urlparse(self.path).query)
            key = (qs.get("platform") or [""])[0]
            if key:
                # Einzel-Status im alten Format (für die Listen-Seiten).
                with core.PROGRESS_LOCK:
                    entry = dict(core.PROGRESS_MAP.get(key) or core._fresh_progress(key))
                self._send(200, json.dumps(entry))
            else:
                self._send(200, json.dumps(core.progress_snapshot()))
        elif path == "/run":
            qs = parse_qs(urlparse(self.path).query)
            if (qs.get("platform") or [""])[0] == "all":
                self._start_run_all()
                return
            target = self._platform_for_run()
            if target is None:
                self._send(404, json.dumps({"error": "unbekannte Plattform"}))
            else:
                self._start_run(target)
        elif dashboard.LOGO_PFAD_RE.fullmatch(path):
            # Die Plattform-Logos auf der Kachel. Der Server ist sonst eine
            # reine Positivliste ohne Dateiauslieferung — genau deshalb kam
            # das <img> zunächst als 404 zurück, obwohl die Datei existierte.
            #
            # Eng gefasst: nur Kleinbuchstaben, Ziffern und Unterstrich vor
            # „.svg", und ausgeliefert wird ausschließlich, was WIRKLICH in
            # webapp/logos liegt. Damit gibt es keinen Weg aus dem Ordner
            # heraus, auch nicht über kodierte Punkte.
            datei = Path("webapp/logos") / Path(path).name
            if datei.is_file() and datei.parent.resolve() == \
                    Path("webapp/logos").resolve():
                self._send(200, datei.read_text(encoding="utf-8"),
                           "image/svg+xml")
            else:
                self._send(404, json.dumps({"error": "not found"}))
        elif data_platform is not None:
            txt = (data_platform.data_file.read_text(encoding="utf-8")
                   if data_platform.data_file.exists() else "{}")
            self._send(200, txt)
        else:
            self._send(404, json.dumps({"error": "not found"}))

    def do_POST(self):
        if urlparse(self.path).path == "/run":
            target = self._platform_for_run()
            if target is None:
                self._send(404, json.dumps({"error": "unbekannte Plattform"}))
            else:
                self._start_run(target)
        else:
            self._send(404, json.dumps({"error": "not found"}))

    def log_message(self, *args):                  # Konsole ruhig halten
        return


def serve(platforms: list[core.Platform], args) -> None:
    global _SERVER_PLATFORMS, _SERVER_ARGS
    _SERVER_PLATFORMS = platforms
    _SERVER_ARGS = args
    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), MonitorHandler)
    url = f"http://127.0.0.1:{args.port}/"
    core.log(f"Monitor läuft auf {url}  (Strg+C beendet den Server)")
    try:
        webbrowser.open(url)
    except Exception:
        pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        core.log("Server wird beendet.")
        httpd.shutdown()

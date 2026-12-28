#!/usr/bin/env python3
"""Tests der Web-App: python3 app_test.py  (nur Standardbibliothek + Chrome)

Ein kleiner Server liefert webapp/ mit erfundenen Daten aus app-test/daten/ aus,
ein kopfloser Chrome mit frischem Profil öffnet app-test/test.html. Die bedient
die App in einem iframe (app-test/pruefungen.js) und schickt das Ergebnis zurück.
Kein Abruf verlässt den Rechner.

  --webapp ORDNER   einen anderen Stand der App prüfen
  --nur GRUPPE      nur eine Gruppe (z. B. Suche), ohne Mindestzahl
"""
import argparse
import datetime
import http.server
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import zoneinfo
from pathlib import Path

HIER = Path(__file__).resolve().parent
TESTS = HIER / "app-test"
# So viele Prüfungen müssen gelaufen sein. Wer eine ergänzt, zählt hier mit;
# weniger heißt: eine Gruppe ist still ausgefallen.
SOLL = 139
GRENZE_S = 120
CSP = re.compile(r'<meta http-equiv="Content-Security-Policy"[^>]*>')
ARTEN = {".html": "text/html", ".js": "text/javascript", ".css": "text/css",
         ".json": "application/json", ".svg": "image/svg+xml",
         ".png": "image/png", ".woff2": "font/woff2",
         ".webmanifest": "application/manifest+json"}


def daten(name):
    """Testdatei mit eingesetzten Tagen: @3@ = in drei Tagen (Kalender Berlin)."""
    if name == "gamma.json":           # lang genug für „Weitere anzeigen"
        return json.dumps([
            {"title": f"Petition {i:03}", "url": f"https://gamma.example/p/{i}",
             "signatures": 1000 - i, "category": "Sonstiges", "status": "online",
             "start_date": "2026-05-01"} for i in range(1, 651)])
    heute = datetime.datetime.now(zoneinfo.ZoneInfo("Europe/Berlin")).date()
    return re.sub(
        r"@(-?\d+)@",
        lambda m: (heute + datetime.timedelta(days=int(m[1]))).isoformat(),
        (TESTS / "daten" / name).read_text(encoding="utf-8"))


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, webapp):
        super().__init__(("127.0.0.1", 0), Anfrage)
        self.webapp = webapp
        self.fertig = threading.Event()
        self.ergebnis = None


class Anfrage(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def antwort(self, status, inhalt=b"", art="text/plain"):
        self.send_response(status)
        self.send_header("Content-Type", f"{art}; charset=utf-8")
        self.send_header("Content-Length", str(len(inhalt)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(inhalt)

    def do_POST(self):
        roh = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.antwort(204)
        if self.path == "/ergebnis":
            self.server.ergebnis = json.loads(roh)
            self.server.fertig.set()

    def do_GET(self):
        pfad = self.path.split("?")[0].lstrip("/")
        webapp = self.server.webapp
        try:
            if pfad == "sw.js":        # sonst bediente er spätere Aufrufe
                raise FileNotFoundError
            if pfad.startswith("data/"):
                inhalt = daten(Path(pfad).name).encode()
            elif pfad == "ohne-csp.html":
                seite, n = CSP.subn("", (webapp / "index.html").read_text("utf-8"))
                if n != 1:
                    raise ValueError("CSP-Zeile in index.html nicht gefunden")
                inhalt = seite.encode()
            elif pfad == "geraet.html":    # geraet.html?fr-FR,fr = Gerätesprachen
                # Mit fr im Gerät ist Beta eine französische Plattform;
                # #avaaz_en,… hängt Plattformen mit diesen Schlüsseln an.
                seite = CSP.sub("", (webapp / "index.html").read_text("utf-8"))
                inhalt = seite.replace('<script src="texts.js">', """<script>
(function () {
  var s = decodeURIComponent(location.search.slice(1)).split(",").filter(Boolean);
  Object.defineProperty(navigator, "languages", { value: s });
  Object.defineProperty(navigator, "language", { value: s[0] || "" });
  var echt = window.fetch;
  window.fetch = function (u) {
    if (localStorage.getItem("testOhneDaten") && /manifest\\.json/.test(u))
      return Promise.reject(new TypeError("kein Netz"));
    var p = echt.apply(window, arguments);
    return String(u).indexOf("manifest.json") < 0 ? p : p.then(function (r) {
      return r.json(); }).then(function (m) {
        m.platforms.forEach(function (x) { if (x.key === "beta" && /fr/.test(s)) {
          x.language = "fr"; x.country = "FR"; x.countries = ["FR"];
          x.country_counts = { FR: 2 }; } });
        location.hash.slice(1).split(",").filter(Boolean).forEach(function (k) {
          m.platforms.push(Object.assign({}, m.platforms[0], { key: k, name: k })); });
        return new Response(JSON.stringify(m)); });
  };
})();
</script>
<script src="texts.js">""", 1).encode()
            else:
                wurzel = TESTS if pfad.startswith("app-test/") else webapp
                ziel = (wurzel / pfad.removeprefix("app-test/")).resolve()
                ziel.relative_to(wurzel.resolve())
                inhalt = ziel.read_bytes()
        except (OSError, ValueError):
            return self.antwort(404)
        self.antwort(200, inhalt, ARTEN.get(Path(pfad).suffix,
                                            "application/octet-stream"))


def chrome_finden():
    for name in (os.environ.get("CHROME"), "google-chrome",
                 "google-chrome-stable", "chromium", "chromium-browser"):
        if name and shutil.which(name):
            return shutil.which(name)
    sys.exit("app_test: kein Chrome gefunden (Umgebungsvariable CHROME setzen)")


def laufen(server, nur):
    chrome = chrome_finden()
    ziel = f"http://127.0.0.1:{server.server_port}/app-test/test.html"
    if nur:
        ziel += "?nur=" + nur
    with tempfile.TemporaryDirectory(prefix="app-test-",
                                     ignore_cleanup_errors=True) as profil:
        befehl = [
            chrome, "--headless=new", f"--user-data-dir={profil}",
            "--no-first-run", "--no-default-browser-check", "--disable-gpu",
            "--disable-dev-shm-usage", "--disable-extensions",
            "--disable-background-networking", "--disable-component-update",
            "--disable-sync", "--window-size=500,1000", "--lang=de-DE",
            # Kein Name wird aufgelöst: Live-Daten und Bilder bleiben unerreichbar.
            "--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1",
        ]
        if os.environ.get("CI"):
            befehl.append("--no-sandbox")
        proc = subprocess.Popen(befehl + [ziel], stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, start_new_session=True,
                                # wie daten(): derselbe Kalendertag auf jedem Rechner
                                env={**os.environ, "TZ": "Europe/Berlin"})
        try:
            ende = time.monotonic() + GRENZE_S
            while not server.fertig.wait(0.2):
                if time.monotonic() > ende or proc.poll() is not None:
                    break
        finally:
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(proc.pid, sig)
                    proc.wait(5)
                except (ProcessLookupError, subprocess.TimeoutExpired):
                    pass
    return server.ergebnis


def main():
    p = argparse.ArgumentParser(description="Tests der Web-App")
    p.add_argument("--webapp", type=Path, default=HIER / "webapp")
    p.add_argument("--nur")
    arg = p.parse_args()
    start = time.monotonic()
    server = Server(arg.webapp)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    erg = laufen(server, arg.nur)
    server.shutdown()
    dauer = time.monotonic() - start
    if not erg:
        print(f"FEHLER  kein Ergebnis aus dem Browser nach {dauer:.0f} s")
        return 1
    fehler = 0
    for e in erg["liste"]:
        print(f"{'ok    ' if e['ok'] else 'FEHLER'}  {e['gruppe']}: {e['name']}")
        if not e["ok"]:
            fehler += 1
            print(f"          ist:  {e['ist']}\n          soll: {e['soll']}")
    n = len(erg["liste"])
    zu_wenig = not arg.nur and n < SOLL
    if zu_wenig:
        print(f"FEHLER  nur {n} von mindestens {SOLL} Prüfungen gelaufen")
    print(f"app_test: {n - fehler} von {n} Prüfungen bestanden, "
          f"{fehler} Fehler, {dauer:.1f} s")
    return 1 if fehler or zu_wenig or not n else 0


if __name__ == "__main__":
    sys.exit(main())

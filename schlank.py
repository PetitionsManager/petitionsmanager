#!/usr/bin/env python3
"""Nimmt die Kommentare aus JS und CSS der App, unmittelbar vor dem Ausliefern.

Im Quelltext stehen die Begründungen, und dort bleiben sie. Auf das Gerät
gehören sie nicht: sie machten gepackt mehr als die Hälfte von JS und CSS aus.
Läuft in der CI auf der Arbeitskopie (scrape.yml, build-apk.yml), nie im
Repo. Entfernt werden nur Kommentare, Einrückung und Leerzeilen, umbenannt
wird nichts. Kommt etwas Unerwartetes vor, bleibt die Datei, wie sie ist.

    python3 schlank.py webapp            # schreibt an Ort und Stelle
    python3 schlank.py webapp --ziel X   # legt die Fassungen nach X
"""

from __future__ import annotations

import argparse
import gzip
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# Nach diesen Zeichen und Wörtern beginnt mit "/" ein Ausdruck, sonst wird
# geteilt.
_VOR_REGEX = set("(,=:[!&|?{};+-*%~^<>")
_WORT_VOR_REGEX = {"return", "typeof", "case", "in", "of", "delete", "void",
                   "throw", "new", "else", "do", "instanceof"}
_REGEX = re.compile(r"/(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\[\n])+/[a-z]*")
_TEXT = {"'": re.compile(r"'(?:\\.|[^'\\\n])*'", re.S),
         '"': re.compile(r'"(?:\\.|[^"\\\n])*"', re.S),
         "`": re.compile(r"`(?:\\.|[^`\\])*`", re.S)}


def stuecke(text: str, js: bool) -> list[tuple[str, str]]:
    """[(art, inhalt)] mit art = code, text (unantastbar) oder kommentar."""
    out: list[tuple[str, str]] = []
    code: list[str] = []
    i, davor = 0, ""

    def ablegen(art: str, inhalt: str) -> None:
        if code:
            out.append(("code", "".join(code)))
            code.clear()
        out.append((art, inhalt))

    while i < len(text):
        z = text[i]
        if text.startswith("/*", i):
            ende = text.find("*/", i + 2)
            if ende < 0:
                raise ValueError(f"offener Kommentar bei Zeichen {i}")
            ablegen("kommentar", text[i:ende + 2])
            i = ende + 2
            continue
        if js and text.startswith("//", i):
            ende = text.find("\n", i)
            ende = len(text) if ende < 0 else ende
            ablegen("kommentar", text[i:ende])
            i = ende
            continue
        muster = _TEXT.get(z) if js or z != "`" else None
        if js and z == "/":
            wort = re.search(r"[\w$]+$", davor)
            if (not davor or davor[-1] in _VOR_REGEX
                    or (wort and wort.group() in _WORT_VOR_REGEX)):
                muster = _REGEX
        if muster:
            m = muster.match(text, i)
            if not m or (z == "`" and "${" in m.group()):
                raise ValueError(f"unklare Stelle bei Zeichen {i}: "
                                 f"{text[i:i + 40]!r}")
            ablegen("text", m.group())
            i, davor = m.end(), "x)"
            continue
        code.append(z)
        if not z.isspace():
            davor = (davor + z)[-20:]
        elif davor[-1:].isalnum():
            # „return /x/": das Leerzeichen trennt nicht vom Schlüsselwort,
            # „a b" darf aber nicht zu einem Wort verschmelzen.
            naechstes = text[i + 1:i + 2]
            if naechstes.isalnum() or naechstes in "_$":
                davor = ""
        i += 1
    if code:
        out.append(("code", "".join(code)))
    return out


def schlank(text: str, js: bool) -> str:
    teile = []
    for art, inhalt in stuecke(text, js):
        if art == "kommentar":
            # Der Zeilenumbruch bleibt: JavaScript beendet daran Anweisungen.
            teile.append("\n" if "\n" in inhalt else " ")
        elif art == "code":
            teile.append(re.sub(r"[ \t]*\n\s*", "\n", inhalt))
        else:
            teile.append(inhalt)
    # Texte über mehrere Zeilen gibt es in JS und CSS der App nicht, außer mit
    # Rückstrich am Zeilenende; solche Zeilen bleiben unangetastet.
    fertig = "".join(teile)
    if re.search(r"\\\n", fertig):
        return fertig
    zeilen = (z.strip() for z in fertig.split("\n"))
    return "\n".join(z for z in zeilen if z) + "\n"


def syntax_ok(datei: Path) -> bool:
    node = shutil.which("node")
    if not node or datei.suffix != ".js":
        return True
    return subprocess.run([node, "--check", str(datei)],
                          capture_output=True).returncode == 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("ordner")
    ap.add_argument("--ziel", help="hierhin schreiben statt an Ort und Stelle")
    args = ap.parse_args()
    ordner = Path(args.ordner)
    ziel = Path(args.ziel) if args.ziel else ordner
    ziel.mkdir(parents=True, exist_ok=True)
    dateien = sorted([*ordner.glob("*.js"), *ordner.glob("*.css")])
    if not dateien:
        print(f"::error::{ordner}: weder JS noch CSS gefunden.")
        return 1
    vorher = nachher = 0
    pannen = 0
    for datei in dateien:
        alt = datei.read_text(encoding="utf-8")
        try:
            neu = schlank(alt, datei.suffix == ".js")
            with tempfile.TemporaryDirectory() as tmp:
                probe = Path(tmp) / datei.name
                probe.write_text(neu, encoding="utf-8")
                if not syntax_ok(probe):
                    raise ValueError("Ergebnis ist kein gültiges JavaScript")
        except ValueError as exc:
            print(f"::warning::{datei.name} bleibt unverkürzt: {exc}")
            neu, pannen = alt, pannen + 1
        (ziel / datei.name).write_text(neu, encoding="utf-8")
        a, b = (len(gzip.compress(t.encode("utf-8"), 9)) for t in (alt, neu))
        vorher, nachher = vorher + a, nachher + b
        print(f"  {datei.name}: {a // 1000} → {b // 1000} kB gepackt")
    print(f"schlank: {vorher // 1000} → {nachher // 1000} kB gepackt")
    # Beim Ausliefern kein Grund anzuhalten, in der Prüfung (--ziel) schon.
    return 1 if pannen and args.ziel else 0


if __name__ == "__main__":
    sys.exit(main())

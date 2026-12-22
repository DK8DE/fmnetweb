# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Erzeugt docs/anleitung.pdf aus docs/anleitung.html (gleiche Quelle wie die Web-Anleitung).

Aufruf (in der Entwicklungsumgebung, WeasyPrint aus requirements-dev.txt):
    python tools/make-pdf.py [--out docs/anleitung.pdf]

Benötigt die Schriften DejaVu Sans / DejaVu Sans Mono (Debian/Ubuntu: fonts-dejavu-core).
Das Ergebnis ist reproduzierbar: gleiche Quelle ergibt dieselbe PDF-Datei.
"""
from __future__ import annotations

import argparse
import calendar
import html
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "docs" / "anleitung.html"
OUT = ROOT / "docs" / "anleitung.pdf"

TITLE = "FMNetWeb – Installations- und Bedienungsanleitung"
AUTHOR = "Frank, DF6AX"
COPYRIGHT = "Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)"
# Datum der Ausgabe; fest, damit die PDF-Datei reproduzierbar bleibt.
ISSUED = "2026-12-22"

# Zeichen ohne Glyphe in den eingebetteten Schriften durch Text ersetzen.
REPLACE = {
    "\U0001F507": "[Lautsprecher-Symbol]",  # 🔇
    "\U0001F50A": "[Lautsprecher]",         # 🔊
    "\U0001F4E1": "[Antenne]",              # 📡
    "⚙️": "[Zahnrad]",
    "⚙": "[Zahnrad]",
    "📻 ": "",                       # 📻 vor „Funk“
    "📷 ": "",                       # 📷 vor „SSTV“                  # ⚙
}

CSS = """
@page {
  size: A4;
  margin: 22mm 20mm 24mm 22mm;
  @bottom-left {
    content: "FMNetWeb %(version)s · DF6AX";
    font: 8.5pt "DejaVu Sans"; color: #667;
  }
  @bottom-right {
    content: "Seite " counter(page) " von " counter(pages);
    font: 8.5pt "DejaVu Sans"; color: #667;
  }
}
@page :first {
  @bottom-left { content: none; }
  @bottom-right { content: none; }
}
html { font-family: "DejaVu Sans", sans-serif; font-size: 10.5pt; line-height: 1.5; color: #1c2230; }
body { margin: 0; }
a { color: #0b5cad; text-decoration: none; }

.title-page { break-after: page; }
.title-page .top { margin-top: 55mm; border-left: 3mm solid #0b5cad; padding-left: 8mm; }
.title-page .name { font-size: 34pt; font-weight: bold; letter-spacing: .02em; color: #0b5cad; line-height: 1.1; }
.title-page .sub { font-size: 17pt; margin-top: 4mm; }
.title-page .ver { font-size: 12pt; margin-top: 8mm; color: #445; }
.title-page .who { margin-top: 95mm; font-size: 10.5pt; line-height: 1.7; }
.title-page .who b { font-size: 12pt; }
.title-page .lic { margin-top: 6mm; font-size: 9pt; color: #556; border-top: .4pt solid #bbc; padding-top: 3mm; }

nav.toc { break-after: page; }
nav.toc h2 { border: 0; margin-top: 0; }
nav.toc ol { list-style: none; padding: 0; margin: 0; }
nav.toc li { margin: 0 0 2.2mm; font-size: 11pt; }
nav.toc a { color: inherit; }
nav.toc a::after { content: leader(".") " " target-counter(attr(href), page); color: #445; }

h2 {
  font-size: 15pt; color: #0b5cad;
  margin: 9mm 0 3mm; padding-bottom: 1.2mm;
  border-bottom: .6pt solid #c9d3e3;
  break-after: avoid;
}
h2.new-page { break-before: page; margin-top: 0; }
p, li { orphans: 3; widows: 3; }
ul, ol { padding-left: 6mm; }
li { margin: 1mm 0; }
code {
  font-family: "DejaVu Sans Mono", monospace; font-size: 9pt;
  background: #eceff4; padding: .2mm 1mm; border-radius: 1mm;
}
pre {
  font-family: "DejaVu Sans Mono", monospace; font-size: 9pt; line-height: 1.4;
  background: #eceff4; border: .4pt solid #d5dbe5; border-radius: 1.5mm;
  padding: 3mm 4mm; white-space: pre-wrap; break-inside: avoid;
}
pre code { background: none; padding: 0; border-radius: 0; }
figure.shot { margin: 4mm 0 5mm; text-align: center; break-inside: avoid; }
table { border-collapse: collapse; margin: 3mm 0; font-size: 9pt; break-inside: avoid; }
th, td { border: .4pt solid #c9d3e3; padding: 1mm 2.5mm; text-align: left; }
th { background: #eceff4; }
th:last-child, td:last-child { text-align: right; }
figure.shot img { max-width: 100%%; height: auto; border: .5pt solid #c9d3e3; border-radius: 2mm; }
figure.shot.phone img { width: 58mm; }
figure.shot.narrow img { width: 75mm; }
figure.shot.wide img { width: 100%%; }
figcaption { font-size: 9pt; color: #556; margin-top: 1.5mm; }
strong { color: #111; }
"""


def read_version() -> str:
    text = (ROOT / "fmnetweb" / "__init__.py").read_text(encoding="utf-8")
    m = re.search(r'^__version__ = "([^"]+)"$', text, re.M)
    if not m:
        raise SystemExit("Version in fmnetweb/__init__.py nicht gefunden.")
    return m.group(1)


def build_html(source: str, version: str) -> str:
    m = re.search(r"<main>(.*)</main>", source, re.S)
    if not m:
        raise SystemExit("docs/anleitung.html: <main> nicht gefunden.")
    body = m.group(1)
    # Titel und Kopfangaben stehen auf der Titelseite.
    body = re.sub(r"<h1>.*?</h1>\s*", "", body, count=1, flags=re.S)
    body = re.sub(r'<p class="meta"[^>]*>.*?</p>\s*', "", body, count=1, flags=re.S)
    for ch, txt in REPLACE.items():
        body = body.replace(ch, txt)

    toc = []

    def number(mh: "re.Match[str]") -> str:
        n = len(toc) + 1
        toc.append((n, mh.group(1)))
        # Lizenz-Kapitel immer auf einer eigenen Seite
        cls = ' class="new-page"' if "Lizenz und Autor" in mh.group(1) else ""
        return '<h2 id="k%d"%s>%s</h2>' % (n, cls, mh.group(1))

    body = re.sub(r"<h2>(.*?)</h2>", number, body, flags=re.S)
    toc_html = "\n".join('<li><a href="#k%d">%s</a></li>' % (n, t) for n, t in toc)

    esc = html.escape
    return """<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="utf-8">
<title>{title}</title>
<meta name="author" content="{author}">
<meta name="description" content="FMNetWeb {version}">
<meta name="dcterms.created" content="{issued}">
<meta name="dcterms.modified" content="{issued}">
<style>{css}</style>
</head>
<body>
<section class="title-page">
  <div class="top">
    <div class="name">FMNetWeb</div>
    <div class="sub">Installations- und Bedienungsanleitung</div>
    <div class="ver">Version {version}</div>
  </div>
  <div class="who">
    <b>{author}</b> (Lamspringe)<br>
    <b>Jörg, DK8DE</b><br>
    Webseite: <a href="https://df6ax.de">https://df6ax.de</a><br>
    Projekt-Download: <a href="https://df6ax.de/fmnetweb/">https://df6ax.de/fmnetweb/</a>
    <div class="lic">{copyright}<br>
    Lizenz: GNU General Public License Version 2 oder später (GPL-2.0-or-later).
    Diese Anleitung und die Software dürfen frei kopiert und weitergegeben werden.</div>
  </div>
</section>
<nav class="toc">
<h2>Inhalt</h2>
<ol>
{toc}
</ol>
</nav>
{body}
</body>
</html>
""".format(title=esc(TITLE), author=esc(AUTHOR), version=esc(version), issued=ISSUED,
           css=CSS % {"version": version}, copyright=esc(COPYRIGHT), toc=toc_html, body=body)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Anleitung als PDF erzeugen")
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--html", help="erzeugtes Zwischen-HTML zusätzlich speichern")
    args = ap.parse_args(argv)
    # Zeitstempel in den eingebetteten Schriften (fontTools) festlegen.
    os.environ["SOURCE_DATE_EPOCH"] = str(calendar.timegm(
        tuple(int(x) for x in ISSUED.split("-")) + (0, 0, 0)))
    try:
        from weasyprint import HTML
    except ImportError:
        print("WeasyPrint fehlt: pip install -r requirements-dev.txt", file=sys.stderr)
        return 1
    doc = build_html(SOURCE.read_text(encoding="utf-8"), read_version())
    if args.html:
        Path(args.html).write_text(doc, encoding="utf-8")
    rendered = HTML(string=doc, base_url=str(ROOT / "docs")).render()
    rendered.write_pdf(args.out)
    print("%s: %d Seiten" % (args.out, len(rendered.pages)))
    return 0


if __name__ == "__main__":
    sys.exit(main())

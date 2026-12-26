# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Erzeugt den Textteil von docs/anleitung.html aus ANLEITUNG.md.

Kopf, Titel und Gestaltung der HTML-Datei bleiben, ersetzt wird alles ab
Kapitel 1. Bilder werden eingebettet. Aufruf: python tools/make-html.py
"""
from __future__ import annotations

import base64
import html
import re
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Bild -> (Klasse, Breite in der Anleitung)
SHOTS = {"handy": ("phone", 390), "mehrere": ("wide", 1580)}


def inline(text: str) -> str:
    codes: list = []

    def keep(m: "re.Match[str]") -> str:
        codes.append("<code>%s</code>" % html.escape(m.group(1), quote=False))
        return "\0%d\0" % (len(codes) - 1)

    text = html.escape(re.sub(r"`([^`]+)`", keep, text), quote=False)
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r'<a href="\2">\1</a>', text)
    # Verweise auf Dateien im Projekt gibt es in der einzelnen HTML-Datei nicht.
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"<code>\1</code>", text)
    text = re.sub(r'(?<!["\w>])(https://(?:df6ax\.de|github\.com)(?:[\w./-]*[\w/])?)', r'<a href="\1">\1</a>', text)
    return re.sub(r"\0(\d+)\0", lambda m: codes[int(m.group(1))], text)


def figure(alt: str, src: str, caption: str) -> str:
    data = (ROOT / src).read_bytes()
    w, h = struct.unpack(">II", data[16:24])
    cls, width = next((v for k, v in SHOTS.items() if k in src), ("wide", 1100))
    return ('<figure class="shot %s"><img src="data:image/png;base64,%s" alt="%s" width="%d" height="%d">'
            "<figcaption>%s</figcaption></figure>" % (
                cls, base64.b64encode(data).decode(), html.escape(alt), width, round(h * width / w), inline(caption)))


def convert(md: str) -> str:
    out: list = []
    stack: list = []   # offene Listen: (Einzug, Art)
    lines = md.splitlines()
    i = 0

    def close(to: int = 0) -> None:
        while len(stack) > to:
            out.append("</li>\n</%s>" % stack.pop()[1])

    while i < len(lines):
        line = lines[i]
        item = re.match(r"( *)(-|\d+\.) +(.*)", line)
        if not line.strip():
            i += 1
            nxt = next((x for x in lines[i:] if x.strip()), "")
            if stack and not re.match(r" *(-|\d+\.) ", nxt):
                close()
            continue
        if item:
            ind, kind = len(item.group(1)), "ul" if item.group(2) == "-" else "ol"
            while stack and stack[-1][0] > ind:
                close(len(stack) - 1)
            if stack and stack[-1][0] == ind and stack[-1][1] == kind:
                out.append("</li>")
            else:
                if stack and stack[-1][0] == ind:
                    close(len(stack) - 1)
                out.append("<%s>" % kind)
                stack.append((ind, kind))
            out.append("<li>" + inline(item.group(3)))
            i += 1
            continue
        close()
        if line.startswith("```"):
            end = next(k for k in range(i + 1, len(lines)) if lines[k].startswith("```"))
            out.append("<pre><code>%s</code></pre>" % html.escape("\n".join(lines[i + 1:end]), quote=False))
            i = end + 1
        elif line.startswith("#"):
            level = len(line) - len(line.lstrip("#"))
            out.append("<h%d>%s</h%d>" % (level, inline(line[level:].strip()), level))
            i += 1
        elif line.startswith("!["):
            alt, src = re.match(r"!\[([^\]]*)\]\(([^)]+)\)", line).groups()
            out.append(figure(alt, src, lines[i + 1].strip().strip("*")))
            i += 2
        elif line.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            cells = ["".join("<%s>%s</%s>" % (t, inline(c), t) for c in r)
                     for r, t in zip(rows, ["th"] + ["td"] * len(rows))]
            out.append("<table>\n<thead><tr>%s</tr></thead>\n<tbody>\n%s\n</tbody>\n</table>" % (
                cells[0], "\n".join("<tr>%s</tr>" % c for c in cells[2:])))
        else:
            para = [line]
            i += 1
            while i < len(lines) and lines[i].strip() and not re.match(r" *(-|\d+\.) |```|#|!\[|\|", lines[i]):
                para.append(lines[i])
                i += 1
            out.append("<p>%s</p>" % "<br>\n".join(inline(x.rstrip()) for x in para))
    close()
    return re.sub(r"\n</li>", "</li>", "\n".join(out))


def main() -> None:
    md = (ROOT / "ANLEITUNG.md").read_text(encoding="utf-8")
    version = re.search(r"^Version (\S+)", md, re.M).group(1)
    page = ROOT / "docs" / "anleitung.html"
    old = page.read_text(encoding="utf-8")
    head, foot = old[:old.index("<h2>1. ")], old[old.rindex("</main>"):]
    head = re.sub(r"Version \d+\.\d+\.\d+", "Version " + version, head)
    page.write_text(head + convert(md[md.index("## 1. "):]) + "\n" + foot, encoding="utf-8", newline="\n")
    print("docs/anleitung.html: %d KB" % (page.stat().st_size // 1024))


if __name__ == "__main__":
    main()

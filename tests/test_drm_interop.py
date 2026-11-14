"""Jede // INTEROP: <ID>-Marke im Code hat einen Eintrag in docs/EASYPAL-PRUEFUNG.md und umgekehrt."""
from __future__ import annotations

import re

from tests.sstv_js import ROOT, STATIC

MARK = re.compile(r"//\s*INTEROP:\s*([A-Z0-9][A-Z0-9-]*)")
HEAD = re.compile(r"^###\s+([A-Z0-9][A-Z0-9-]*)\s*$", re.M)


def _marks():
    ids = set()
    for f in STATIC.rglob("*.js"):
        ids.update(MARK.findall(f.read_text(encoding="utf-8", errors="replace")))
    return ids


def _heads():
    doc = ROOT / "docs/EASYPAL-PRUEFUNG.md"
    assert doc.exists()
    return set(HEAD.findall(doc.read_text(encoding="utf-8")))


def test_marks_have_entries():
    marks, heads = _marks(), _heads()
    assert marks, "keine INTEROP-Marken gefunden"
    assert marks - heads == set()


def test_entries_have_marks():
    assert _heads() - _marks() == set()

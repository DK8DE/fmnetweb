# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Seed-Reihe der DRM-Nachführung (drm-track.js) über Opus-Kanäle mit Paketverlust (PLC); nicht ausgeliefert.

Je Fall (Modus, Opus-Profil, Verlustrate) werden 2 TX-Seeds × 4 Kanal-Seeds je 40 s akquiriert und nachgeführt.
Gezählt wird, wie oft keine Akquisition gelang, wie oft lost gemeldet wurde (auf diesen Kanälen immer falsch:
das Signal läuft ohne Sprung und Lücke durch) und wie oft dcHz am Ende mehr als 2 Hz neben 350 lag.

Aufruf in der Test-venv (WSL), aus dem Projektverzeichnis:
    python tools/drm-track-plc-sweep.py
Es wird nichts gesendet; alles läuft lokal über Node.js und libopus.
"""
from __future__ import annotations

import os
import sys
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests import drm_js  # noqa: E402
from tests.drm_js import run_drm_bytes  # noqa: E402
from tests.test_drm_track import LEAD, track  # noqa: E402

CASES = [("A", 0, "sstv", 0.10), ("E", 1, "sstv", 0.05), ("E", 1, "voice", 0.02), ("B", 1, "sstv", 0.05),
         ("A", 0, "sstv", 0.05), ("B", 1, "sstv", 0.10), ("E", 1, "sstv", 0.10), ("A", 0, "voice", 0.05),
         ("B", 1, "voice", 0.05)]
TXS = [13, 17]
CHS = [21, 22, 23, 24]


def job(a):
    mode, so, prof, loss, txs, cs = a
    base = run_drm_bytes("outBytes(concat(new Int16Array(%d), ofdmPcm(%r, %d, undefined, undefined, 100, %d)));"
                         % (round(LEAD * 16000), mode, so, txs))
    r = track(drm_js.opus(base, prof, loss, cs))
    return (mode, so, prof, loss, txs, cs, bool(r["acq"]), r.get("lost"), r.get("dcHz"))


def main():
    jobs = [c + (t, s) for c in CASES for t in TXS for s in CHS]
    with Pool(8) as p:
        res = p.map(job, jobs)
    agg = {}
    for m, so, pr, loss, t, s, acq, lost, dc in res:
        k = "%s%d %s %d%%" % (m, so, pr, round(loss * 100))
        a = agg.setdefault(k, [0, 0, 0, 0])
        a[0] += 1
        a[1] += not acq
        a[2] += bool(lost)
        a[3] += bool(acq and dc is not None and abs(dc - 350) > 2)
        if lost:
            print("  LOST", k, "tx", t, "ch", s, flush=True)
    print("| Fall | Läufe | ohne Akq | lost | Frequenz daneben |")
    print("|---|---|---|---|---|")
    for k, a in agg.items():
        print("| %s | %d | %d | %d | %d |" % (k, *a))


if __name__ == "__main__":
    main()

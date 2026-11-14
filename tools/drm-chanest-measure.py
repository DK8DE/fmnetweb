# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Messreihe der DRM-Kanalschätzung (drm-chanest.js) über Kanäle, Modi und Seeds; nicht ausgeliefert.

Je Modus/SO und Seed wird eine Aussendung mit bekannten Zellen erzeugt (OfdmTx + PcmOut, zufällige QPSK-Zellen),
durch den Kanal geschickt, akquiriert, nachgeführt (SymbolDemod) und entzerrt (ChannelEstimator). Gemessen wird
über die MSC-Zellen nach dem Einschwingen (2 Rahmen nach dem ersten entzerrten Symbol):
  - MER des Schätzers (lineare Interpolation über Zeit, dann Frequenz)
  - Schranke "ohne gemeinsame Phase" wie in der Task-10-Messung: fester Kanal je Träger aus den bekannten Zellen
    über die ganze Aufnahme (Genie) und gemeinsame Phase je Symbol aus den Piloten entfernt; dazu "fest" ohne
    Phasenabzug
  - dieselbe Schranke mit über ±y Symbole geglätteter gemeinsamer Phase: was eine Zeitinterpolation über die
    Pilotperiode höchstens nachziehen kann (nahe an der Schranke: die Phase wandert langsam)
  - Lücke = Schranke − MER (Abnahme Task 11: höchstens 1 dB auf sstv mit 10 % PLC und AWGN 0 dB)
  - CPU: Zeit in ChannelEstimator.push je Sekunde Audio
Ausgabe: eine JSON-Zeile je Lauf, dann eine Markdown-Tabelle (Mittel, Minimum, Maximum über die Seeds).

Aufruf in der Test-venv (WSL), aus dem Projektverzeichnis:
    python tools/drm-chanest-measure.py [KANAL ...]        # Standard: alle Kanäle
Es wird nichts gesendet; alles läuft lokal über Node.js und libopus.
"""
from __future__ import annotations

import json
import os
import sys
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests import drm_js  # noqa: E402
from tests.drm_js import awgn  # noqa: E402
from tests.test_drm_chanest import ce, tx  # noqa: E402

MODES = [("A", 0), ("B", 1), ("E", 1)]
FRAMES = 100              # 40 s
SEEDS = [(5, 3), (11, 4), (17, 7)]       # (Sender-Seed, Kanal-Seed)

CHANNELS = {
    "ideal": lambda p, s: p,
    "awgn10": lambda p, s: awgn(p, 10, s),
    "awgn0": lambda p, s: awgn(p, 0, s),
    "bandpass": None,                                  # JS-Vorverarbeitung, siehe unten
    "opus-sstv": lambda p, s: drm_js.opus(p, "sstv", 0.0, s),
    "opus-voice": lambda p, s: drm_js.opus(p, "voice", 0.0, s),
    "sstv-2%PLC": lambda p, s: drm_js.opus(p, "sstv", 0.02, s),
    "sstv-10%PLC": lambda p, s: drm_js.opus(p, "sstv", 0.10, s),
}


def measure(args):
    mode, so, name, txs, chs = args
    pcm = tx(mode, so, FRAMES, txs)
    if name == "bandpass":
        r = ce(pcm, FRAMES, txs, pre="p = bandpass(p, 300, 3000, -12);")
    else:
        r = ce(CHANNELS[name](pcm, chs), FRAMES, txs)
    res = {"mode": "%s%d" % (mode, so), "chan": name, "txSeed": txs, "chSeed": chs}
    if not r.get("acq") or not r.get("n"):
        res["fail"] = True
        return res
    res.update({"lost": r["lost"], "n": r["n"], "mer": round(r["mer"], 2), "bound": round(r["merBound"], 2), "smooth": round(r["merBoundSmooth"], 2),
                "fixed": round(r["merFixed"], 2), "gap": round(r["merBound"] - r["mer"], 2),
                "csiMedian": round(r["csiMedian"], 3), "cpu": round(r["cpuMs"] / r["audioS"], 2)})
    return res


def main():
    names = sys.argv[1:] or list(CHANNELS)
    jobs = [(m, s, n, a, b) for n in names for (m, s) in MODES for (a, b) in SEEDS]
    with Pool(min(8, len(jobs))) as p:
        out = p.map(measure, jobs)
    for o in out:
        print(json.dumps(o))
    print()
    print("| Kanal | Modus | Seeds | lost | MER Mittel (min…max) | Schranke ohne gem. Phase | dto. Phase geglättet ±y | fest | Lücke Mittel (max) | CPU ms/s |")
    print("|---|---|---|---|---|---|---|---|---|---|")
    for n in names:
        for (m, s) in MODES:
            rows = [o for o in out if o["chan"] == n and o["mode"] == "%s%d" % (m, s)]
            ok = [o for o in rows if not o.get("fail")]
            if not ok:
                print("| %s | %s%d | %d | keine Akquisition | | | | | | |" % (n, m, s, len(rows)))
                continue
            av = lambda k: sum(o[k] for o in ok) / len(ok)  # noqa: E731
            print("| %s | %s%d | %d | %d | %.2f (%.2f…%.2f) | %.2f | %.2f | %.2f | %.2f (%.2f) | %.2f |"
                  % (n, m, s, len(ok), sum(bool(o["lost"]) for o in ok), av("mer"), min(o["mer"] for o in ok),
                     max(o["mer"] for o in ok), av("bound"), av("smooth"), av("fixed"), av("gap"), max(o["gap"] for o in ok), av("cpu")))


if __name__ == "__main__":
    main()

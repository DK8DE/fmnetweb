# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Messreihe der DRM-Nachführung (drm-track.js) über Kanäle und Modi; nicht ausgeliefert.

Je Modus/SO wird eine 40-s-Aussendung mit bekannten Zellen erzeugt (OfdmTx + PcmOut, zufällige QPSK-Zellen,
Pilot-Varianten wie der Sender), durch den Kanal geschickt, akquiriert und an SymbolDemod übergeben. Gemessen
wird nach dem Einschwingen (2 Rahmen nach dem Einrasten):
  - Zeitfehler: Schutzlückenbeginn des Trackers gegen den wahren (Sendertakt, Kanal- und Codec-Verzögerung,
    Sprung), Mittel und Streuung in Samples (12 kHz)
  - Frequenzfehler (dcHz gegen 350·(1+ppm)) und ppm-Fehler, Mittel über die zweite Hälfte und Endwert
  - Phasenfehler der Gain-Piloten (RMS nach Abzug des Mittels je Symbol)
  - EVM aller Zellen gegen die gesendeten Zellen mit einem festen Kanal je Träger (Mittel über alle Symbole):
    erfasst alles, was die Nachführung übrig lässt (Restdrehung, Steigung, Takt). Zweiter Wert: dasselbe nach
    Abzug der gemeinsamen Phase je Symbol (aus den Piloten), wie sie eine Kanalschätzung über die Zeit ausgleicht
  - CPU: Zeit in SymbolDemod.push je Sekunde Audio nach dem Einrasten
Ausgabe: eine JSON-Zeile je Modus und Kanal, am Ende eine Markdown-Tabelle.

Aufruf in der Test-venv (WSL), aus dem Projektverzeichnis:
    python tools/drm-track-measure.py [KANAL ...]        # Standard: alle Kanäle
Es wird nichts gesendet; alles läuft lokal über Node.js und libopus.
"""
from __future__ import annotations

import json
import math
import os
import sys
import tempfile
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests import drm_js  # noqa: E402
from tests.drm_js import awgn, run_drm, run_drm_bytes  # noqa: E402

MODES = [("B", 1), ("A", 0), ("E", 1)]
FRAMES = 100              # 40 s
LEAD = 0.5
EVENT = 20.0              # Sprung/Lücke bei 20 s (16-kHz-Zeit)
RX_DELAY = 163
OPUS_DELAY16 = 104
SEED = 5

# Kanal: (Funktion, ppm, Opus-Verzögerung (16 kHz), Sprung (16 kHz))
CHANNELS = {
    "ideal": (lambda p: p, 0, 0, 0),
    "awgn10": (lambda p: awgn(p, 10, 3), 0, 0, 0),
    "awgn5": (lambda p: awgn(p, 5, 3), 0, 0, 0),
    "awgn0": (lambda p: awgn(p, 0, 3), 0, 0, 0),
    "opus-sstv": (lambda p: drm_js.opus(p, "sstv"), 0, OPUS_DELAY16, 0),
    "opus-voice": (lambda p: drm_js.opus(p, "voice"), 0, OPUS_DELAY16, 0),
    "sstv-2%PLC": (lambda p: drm_js.opus(p, "sstv", 0.02, 4), 0, OPUS_DELAY16, 0),
    "voice-2%PLC": (lambda p: drm_js.opus(p, "voice", 0.02, 4), 0, OPUS_DELAY16, 0),
    "sstv-10%PLC": (lambda p: drm_js.opus(p, "sstv", 0.10, 4), 0, OPUS_DELAY16, 0),
    "ppm+500": (lambda p: drm_js.ppm(p, 500), 500, 0, 0),
    "ppm-500": (lambda p: drm_js.ppm(p, -500), -500, 0, 0),
    "ppm+1000": (lambda p: drm_js.ppm(p, 1000), 1000, 0, 0),
    "ppm-1000": (lambda p: drm_js.ppm(p, -1000), -1000, 0, 0),
    "ppm+1000+voice": (lambda p: drm_js.opus(drm_js.ppm(p, 1000), "voice"), 1000, OPUS_DELAY16, 0),
    "jump+8": (lambda p: drm_js.jump(p, EVENT, 8), 0, 0, 8),
    "jump-8": (lambda p: drm_js.jump(p, EVENT, -8), 0, 0, -8),
    "jump+200": (lambda p: drm_js.jump(p, EVENT, 200), 0, 0, 200),
    "jump-200": (lambda p: drm_js.jump(p, EVENT, -200), 0, 0, -200),
    "gap1.5s": (lambda p: drm_js.gap(p, EVENT, 1.5), 0, 0, 0),
}

CELLS_JS = """
function txCells(mode, so, frames, seed) {
  const T = FMNW_DRM_TABLES, map = T.buildCellMap(mode, so, T.TX_VARIANT), r = rng(seed), q = Math.SQRT1_2, grids = [];
  for (let f = 0; f < frames; f++) {
    const msc = new Float32Array(2 * map.nMsc), fac = new Float32Array(2 * map.fac.length);
    for (let i = 0; i < msc.length; i++) msc[i] = r() < 0.5 ? -q : q;
    for (let i = 0; i < fac.length; i++) fac[i] = r() < 0.5 ? -q : q;
    const g = Float32Array.from(map.pilot);
    for (let j = 0; j < map.nMsc; j++) { g[2 * map.msc[j]] = msc[2 * j]; g[2 * map.msc[j] + 1] = msc[2 * j + 1]; }
    for (let j = 0; j < map.fac.length; j++) { g[2 * map.fac[j]] = fac[2 * j]; g[2 * map.fac[j] + 1] = fac[2 * j + 1]; }
    grids.push(g);
  }
  return { map: map, grids: grids };
}
"""

RX_JS = """
const b = require('fs').readFileSync(%(path)s);
const c = toCplx(new Int16Array(b.buffer, b.byteOffset, b.length >> 1));
const T = FMNW_DRM_TABLES, A = new FMNW_DRM_ACQ.Acquirer();
let r = null, i = 0;
for (; i < c.length && !r; i += 960) r = A.push(c.subarray(i, i + 960));
if (!r) { out({ acq: null }); return; }
const map = T.buildCellMap(r.mode, r.so, Object.assign({}, T.TX_VARIANT, { eJump: r.eJump }));
const sd = new FMNW_DRM_TRACK.SymbolDemod(r, map), rows = [], keep = [];
let cpu = 0, pushed = 0, lostSeen = null;
const take = (arr, end) => {
  for (const s of arr) { rows.push([s.frame, s.sym, s.t, symStat(s, map)[3], sd.dcHz, sd.ppm]); keep.push(s.bins); }
  if (sd.lost && lostSeen === null) lostSeen = end;
};
let t1 = performance.now(), first = A.since(r.t0);
take(sd.push(first), i / 2); cpu += performance.now() - t1; pushed += first.length / 2;
for (; i < c.length && !sd.lost; i += 960) {
  const ch = c.subarray(i, i + 960); t1 = performance.now();
  take(sd.push(ch), Math.min(c.length, i + 960) / 2); cpu += performance.now() - t1; pushed += ch.length / 2;
}
// EVM: feste Kanalschätzung je Träger über die eingeschwungenen Symbole (ref = gesendete Zellen)
const tx = txCells(%(mode)r, %(so)d, %(frames)d, %(seed)d), nCar = map.nCar, nSym = map.nSym;
out({ acq: { mode: r.mode, so: r.so, t0: r.t0, ppm: r.ppm, dcHz: r.dcHz }, rows: rows, lost: sd.lost,
      lostReason: sd.lostReason, lostSeen: lostSeen, cpuMs: cpu, audioS: pushed / 12000,
      evmData: evmPrep(keep, rows, tx, nCar, nSym),
      pilotMask: Array.from({ length: nSym }, (_, s) => { const o = []; for (let k = 0; k < nCar; k++) { const ty = map.type[s * nCar + k];
        if (ty === T.CELL.GAIN || ty === T.CELL.TIME || ty === T.CELL.FREQ) o.push(k); } return o; }) });
function evmPrep(keep, rows, tx, nCar, nSym) {
  // Rahmenversatz F0 per Korrelation des ersten vollständigen Rahmens mit allen gesendeten Rahmen
  let best = -1, F0 = 0;
  const j0 = rows.findIndex((x) => x[1] === 0);
  for (let F = 0; F < tx.grids.length; F++) {
    let a = 0, bq = 0;
    for (let s = 0; s < nSym && j0 + s < keep.length; s++) {
      const g = tx.grids[F], y = keep[j0 + s];
      for (let k = 0; k < nCar; k++) { const gi = s * nCar + k; a += y[2 * k] * g[2 * gi] + y[2 * k + 1] * g[2 * gi + 1]; bq += y[2 * k + 1] * g[2 * gi] - y[2 * k] * g[2 * gi + 1]; }
    }
    const v = Math.hypot(a, bq);
    if (v > best) { best = v; F0 = F - rows[j0][0]; }
  }
  return { F0: F0, cells: keep.map((y, j) => {
    const f = rows[j][0] + F0, s = rows[j][1];
    if (f < 0 || f >= tx.grids.length) return null;
    return [Array.from(y), Array.from(tx.grids[f].subarray(2 * s * nCar, 2 * (s + 1) * nCar))];
  }) };
}
"""


def measure(args):
    mode, so, name = args
    fn, ppm, odel, jmp = CHANNELS[name]
    pcm = run_drm_bytes("outBytes(concat(new Int16Array(%d), ofdmPcm(%r, %d, undefined, undefined, %d, %d)));"
                        % (round(LEAD * 16000), mode, so, FRAMES, SEED))
    pcm = fn(pcm)
    fd, path = tempfile.mkstemp(suffix=".pcm")
    with os.fdopen(fd, "wb") as f:
        f.write(pcm)
    try:
        from tests.test_drm_track import TRACK_JS
        r = run_drm(TRACK_JS + CELLS_JS + RX_JS % {"path": json.dumps(path), "mode": mode, "so": so,
                                                    "frames": FRAMES, "seed": SEED}, timeout=900)
    finally:
        os.unlink(path)
    res = {"mode": "%s%d" % (mode, so), "chan": name}
    if not r["acq"]:
        res["acq"] = False
        return res
    M = {"A": (320, 15), "B": (320, 15), "E": (240, 20)}[mode]
    Ts, nSym = M
    fct = 1 + ppm * 1e-6
    ev16 = EVENT * 16000

    def t_true(g):
        p16 = (LEAD * 16000 + g * Ts * 4 / 3) / fct + odel
        if jmp and p16 > ev16:
            p16 -= jmp
        return p16 * 0.75 + RX_DELAY

    rows = r["rows"]
    F0 = r["evmData"]["F0"]
    t_set = r["acq"]["t0"] + 2 * 4800
    terr, pe, ferr, perr = [], [], [], []
    for x in rows:
        g = (x[0] + F0) * nSym + x[1]
        if x[2] < t_set:
            continue
        terr.append(x[2] - t_true(g))
        pe.append(x[3])
        ferr.append(x[4] - 350 * fct)
        perr.append(x[5] - ppm)
    half = len(ferr) // 2

    def ms(v):
        if not v:
            return (float("nan"), float("nan"))
        m = sum(v) / len(v)
        return (m, math.sqrt(sum((a - m) ** 2 for a in v) / len(v)))
    # EVM über die eingeschwungenen Symbole, Kanal je Träger fest
    sel = [((c[0], c[1]), x[1]) for c, x in zip(r["evmData"]["cells"], rows) if c and x[2] >= t_set]
    cells = [c for c, _ in sel]
    csym = [q for _, q in sel]
    evm, evm_cpe = float("nan"), float("nan")
    if cells:
        pil = r["pilotMask"]
        n = len(cells[0][0]) // 2

        def chan(rot):
            hr, hi, hp = [0.0] * n, [0.0] * n, [0.0] * n
            for (y, g), (c, d) in zip(cells, rot):
                for k in range(n):
                    yr, yi = y[2 * k] * c + y[2 * k + 1] * d, y[2 * k + 1] * c - y[2 * k] * d
                    hr[k] += yr * g[2 * k] + yi * g[2 * k + 1]
                    hi[k] += yi * g[2 * k] - yr * g[2 * k + 1]
                    hp[k] += g[2 * k] ** 2 + g[2 * k + 1] ** 2
            return [a / p for a, p in zip(hr, hp)], [a / p for a, p in zip(hi, hp)]

        def evm_of(rot, hr, hi):
            num = den = 0.0
            for (y, g), (c, d) in zip(cells, rot):
                for k in range(n):
                    yr, yi = y[2 * k] * c + y[2 * k + 1] * d, y[2 * k + 1] * c - y[2 * k] * d
                    er = hr[k] * g[2 * k] - hi[k] * g[2 * k + 1]
                    ei = hr[k] * g[2 * k + 1] + hi[k] * g[2 * k]
                    num += (yr - er) ** 2 + (yi - ei) ** 2
                    den += er * er + ei * ei
            return 10 * math.log10(num / den) if den else float("nan")
        none = [(1.0, 0.0)] * len(cells)
        hr, hi = chan(none)
        evm = evm_of(none, hr, hi)
        # gemeinsame Phase je Symbol aus den Pilotzellen gegen H·ref (zwei Runden)
        rot = none
        for _ in range(2):
            rot = []
            for (y, g), sq in zip(cells, csym):
                cr = ci = 0.0
                for k in pil[sq]:
                    er = hr[k] * g[2 * k] - hi[k] * g[2 * k + 1]
                    ei = hr[k] * g[2 * k + 1] + hi[k] * g[2 * k]
                    cr += y[2 * k] * er + y[2 * k + 1] * ei
                    ci += y[2 * k + 1] * er - y[2 * k] * ei
                m = math.hypot(cr, ci) or 1.0
                rot.append((cr / m, ci / m))
            hr, hi = chan(rot)
        evm_cpe = evm_of(rot, hr, hi)
    tm, ts = ms(terr)
    res.update({
        "lost": r["lost"], "reason": r["lostReason"],
        "lostAfterFrames": round((r["lostSeen"] - (EVENT * 12000 + RX_DELAY)) / 4800, 2) if r["lostSeen"] else None,
        "syms": len(rows), "tMean": round(tm, 3), "tStd": round(ts, 3),
        "fMean": round(ms(ferr[half:])[0], 4), "fStd": round(ms(ferr[half:])[1], 4),
        "ppmEnd": round(perr[-1], 1) if perr else None, "ppmStd": round(ms(perr[half:])[1], 1),
        "ppmAcq": round(r["acq"]["ppm"] - ppm, 1),
        "phRms": round(math.sqrt(sum(a * a for a in pe) / len(pe)), 2) if pe else None,
        "evmDb": round(evm, 1), "evmCpeDb": round(evm_cpe, 1), "cpuMsPerS": round(r["cpuMs"] / r["audioS"], 2),
    })
    return res


def main():
    names = sys.argv[1:] or list(CHANNELS)
    jobs = [(m, s, n) for n in names for (m, s) in MODES]
    with Pool(min(8, len(jobs))) as p:
        out = p.map(measure, jobs)
    for o in out:
        print(json.dumps(o))
    print()
    print("| Modus | Kanal | lost | Zeit Mittel/Streuung (Samples) | Frequenz Mittel/Streuung (Hz) | ppm Ende/Streuung (Akq) "
          "| Pilotphase RMS | EVM fest / ohne gem. Phase | CPU ms/s |")
    print("|---|---|---|---|---|---|---|---|---|")
    for o in out:
        if o.get("acq") is False:
            print("| %s | %s | keine Akquisition | | | | | | |" % (o["mode"], o["chan"]))
            continue
        lost = ("ja (%s, %+.2f Rahmen)" % (o["reason"], o["lostAfterFrames"])) if o["lost"] else "nein"
        if o["phRms"] is None:
            print("| %s | %s | %s | (zu früh verloren) | | | | | %.2f |" % (o["mode"], o["chan"], lost, o["cpuMsPerS"]))
            continue
        print("| %s | %s | %s | %+.2f / %.2f | %+.3f / %.3f | %+.1f / %.1f (%+.1f) | %.2f° | %.1f / %.1f dB | %.2f |"
              % (o["mode"], o["chan"], lost, o["tMean"], o["tStd"], o["fMean"], o["fStd"],
                 o["ppmEnd"], o["ppmStd"], o["ppmAcq"], o["phRms"], o["evmDb"], o["evmCpeDb"], o["cpuMsPerS"]))


if __name__ == "__main__":
    main()

# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Messreihe der DRM-Akquisition (drm-acquire.js) über Kanäle und Modi; nicht ausgeliefert.

Je Modus/SO wird eine 21-s-Aussendung erzeugt (txPcm, 400 Byte, 16-QAM, RS 0), durch den Kanal geschickt und an
12 Einstiegen (alle 1,37 s) mit je einem frischen Acquirer höchstens 3 s lang gesucht. Ausgabe: eine JSON-Zeile je
Modus und Kanal, am Ende eine Markdown-Tabelle. Mit --sstv stattdessen die Gegenprobe über alle analogen SSTV-Modi
(sauber, AWGN 20 dB, Opus voice): größte Werte der Stufenmerkmale über alle Versuche und Zahl der Ergebnisse.

Aufruf in der Test-venv (WSL), aus dem Projektverzeichnis:
    python tools/drm-acq-measure.py [KANAL ...]        # Standard: alle Kanäle
    python tools/drm-acq-measure.py --sstv
Es wird nichts gesendet; alles läuft lokal über Node.js und libopus.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests import drm_js  # noqa: E402
from tests.drm_js import awgn, run_drm, run_drm_bytes  # noqa: E402
from tests.sstv_js import run_js_bytes  # noqa: E402

MODES = [("A", 0), ("A", 1), ("B", 0), ("B", 1), ("E", 0), ("E", 1)]
STARTS = [round(0.1 + 1.37 * i, 2) for i in range(12)]
FRAME = 4800
RX_DELAY = 163
OPUS_DELAY = 78
CHANNELS = {
    "ideal": lambda p: p,
    "awgn10": lambda p: awgn(p, 10, 3), "awgn5": lambda p: awgn(p, 5, 3), "awgn0": lambda p: awgn(p, 0, 3),
    "opus-sstv": lambda p: drm_js.opus(p, "sstv"), "opus-voice": lambda p: drm_js.opus(p, "voice"),
    "sstv-2%PLC": lambda p: drm_js.opus(p, "sstv", 0.02, 4), "voice-2%PLC": lambda p: drm_js.opus(p, "voice", 0.02, 4),
    "sstv-10%PLC": lambda p: drm_js.opus(p, "sstv", 0.10, 4),
    "ppm+1000": lambda p: drm_js.ppm(p, 1000), "ppm-1000": lambda p: drm_js.ppm(p, -1000),
    "ppm+1000+opus-sstv": lambda p: drm_js.opus(drm_js.ppm(p, 1000), "sstv"),
}

ACQ_JS = """
const b = require('fs').readFileSync(%s);
const c = toCplx(new Int16Array(b.buffer, b.byteOffset, b.length >> 1)), res = [];
for (const st of %s) {
  const a = new FMNW_DRM_ACQ.Acquirer(), i0 = Math.round(st * 12000) * 2;
  let r = null, n = 0;
  for (let i = i0; i < c.length && n < 3 * 12000 && !r; i += 480) { r = a.push(c.subarray(i, i + 480)); n += 240; }
  const d = a.diag;
  res.push(r ? { mode: r.mode, so: r.so, t0: r.t0 + i0 / 2, ppm: r.ppm, dc: r.dcHz, q: r.quality, at: n / 12000,
                 kappa: d.guard[0][1], cMed: d.st.cMed, q30: d.st.q30, freq: d.freqCoh, flat: d.flat, tref: d.tref[0] } : null);
}
out(res);"""

SSTV_JS = """
const b = require('fs').readFileSync(%s);
const c = toCplx(new Int16Array(b.buffer, b.byteOffset, b.length >> 1)), a = new FMNW_DRM_ACQ.Acquirer();
const m = { attempts: 0, stage1: 0, kappa: 0, cMed: 0, q30: 0, s1q30: 0, freq: 0, locks: 0 };
let last = null;
for (let i = 0; i < c.length; i += 1920) {
  const r = a.push(c.subarray(i, i + 1920)), d = a.diag;
  if (d && d !== last) {
    last = d; m.attempts++;
    m.kappa = Math.max(m.kappa, d.guard[0][1]);
    if (d.st) { m.cMed = Math.max(m.cMed, d.st.cMed); m.q30 = Math.max(m.q30, d.st.q30);
      if (d.guard[0][1] >= 0.3) m.s1q30 = Math.max(m.s1q30, d.st.q30); }
    if (d.stage >= 1) m.stage1++;
    if (d.freqCoh) m.freq = Math.max(m.freq, d.freqCoh);
  }
  if (r) { m.locks++; a.reset(); }
}
out(m);"""


def _tmp(pcm: bytes) -> str:
    fd, path = tempfile.mkstemp(suffix=".pcm")
    with os.fdopen(fd, "wb") as f:
        f.write(pcm)
    return path


def full_tx(mode: str, so: int) -> bytes:
    return run_drm_bytes("""const b = new Uint8Array(400); for (let i = 0; i < b.length; i++) b[i] = (i * 37 + 11) & 255;
outBytes(txPcm(b, { profile: { mode: %r, so: %d, qam: 16, prot: 0, longIl: false }, rs: 0 }).pcm);""" % (mode, so))


def _err(t0: float, ref: float, period: float) -> float:
    d = (t0 - ref) % period
    return min(d, period - d)


def measure_mode(args):
    mode, so, channels = args
    base, rows = full_tx(mode, so), []
    for ch in channels:
        ppm = 1000 if ch.startswith("ppm+1000") else -1000 if ch.startswith("ppm-1000") else 0
        f = 1 + ppm * 1e-6
        path = _tmp(CHANNELS[ch](base))
        try:
            r = run_drm(ACQ_JS % (json.dumps(path), json.dumps(STARTS)), timeout=900)
        finally:
            os.unlink(path)
        ok = [x for x in r if x and (x["mode"], x["so"]) == (mode, so)]
        delay = RX_DELAY + (OPUS_DELAY if ("opus" in ch or "PLC" in ch) else 0)
        mx = lambda k, fn=lambda x: x: max(fn(x) for x in ok) if ok else None  # noqa: E731
        mn = lambda k: min(x[k] for x in ok) if ok else None  # noqa: E731
        rows.append(dict(mode="%s%d" % (mode, so), ch=ch, ok=len(ok), n=len(r),
                         wrong=sum(1 for x in r if x and (x["mode"], x["so"]) != (mode, so)),
                         t0=mx("t0", lambda x: _err(x["t0"], delay, FRAME / f)),
                         ppm=mx("ppm", lambda x: abs(x["ppm"] - ppm)), dc=mx("dc", lambda x: abs(x["dc"] - 350 * f)),
                         q=mn("q"), at=mx("at", lambda x: x["at"]), kappa=mn("kappa"), cMed=mn("cMed"), q30=mn("q30"),
                         freq=mn("freq"), flat=mn("flat"), tref=mn("tref")))
    return rows


def sstv_one(args):
    mode, tag = args
    pcm = run_js_bytes("outBytes(enc(%r));" % mode, "modes", "enc")
    if tag == "awgn20":
        pcm = awgn(pcm, 20, 3)
    elif tag == "opus-voice":
        pcm = drm_js.opus(pcm, "voice")
    path = _tmp(pcm)
    try:
        return dict(mode=mode, tag=tag, **run_drm(SSTV_JS % json.dumps(path), timeout=1800, extra=("modes", "enc")))
    finally:
        os.unlink(path)


def main(argv):
    if argv and argv[0] == "--sstv":
        modes = run_drm("out(Object.keys(FMNW_SSTV_MODES.MODES));", extra=("modes",))
        with Pool(7) as p:
            for r in p.imap_unordered(sstv_one, [(m, t) for m in modes for t in ("clean", "awgn20", "opus-voice")]):
                print(json.dumps(r), flush=True)
        return 0
    channels = argv or list(CHANNELS)
    rows = []
    with Pool(6) as p:
        for rs in p.imap_unordered(measure_mode, [(m, s, channels) for m, s in MODES]):
            for line in rs:
                print(json.dumps(line), flush=True)
            rows += rs
    print("\n| Kanal | Erfolg | falsch | t0-Fehler max | ppm-Fehler max | dcHz-Fehler max | quality min | Lock nach max |")
    print("|---|---|---|---|---|---|---|---|")
    for ch in channels:
        R = [r for r in rows if r["ch"] == ch and r["ok"]]
        print("| %s | %d/%d | %d | %.2f | %.1f | %.3f | %.3f | %.2f s |" % (
            ch, sum(r["ok"] for r in rows if r["ch"] == ch), sum(r["n"] for r in rows if r["ch"] == ch),
            sum(r["wrong"] for r in rows if r["ch"] == ch), max(r["t0"] for r in R), max(r["ppm"] for r in R),
            max(r["dc"] for r in R), min(r["q"] for r in R), max(r["at"] for r in R)))
    print("\nkleinste Stufenwerte erfolgreicher Versuche:")
    for k in ("kappa", "cMed", "q30", "freq", "flat", "tref", "q"):
        print("  %s: %.3f" % (k, min(r[k] for r in rows if r["ok"])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

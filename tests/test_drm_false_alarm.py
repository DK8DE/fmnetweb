"""DRM-Akquisition: keine Fehlalarme auf Rauschen, Sprache, Dauertönen und allen analogen SSTV-Modi
(auch über Opus voice und mit Rauschen), siehe Schwellen in drm-acquire.js."""
from __future__ import annotations

import json
import os
import tempfile

import pytest

from tests import drm_js
from tests.drm_js import awgn, run_drm
from tests.sstv_js import run_js, run_js_bytes

SSTV_MODES = run_js("out(Object.keys(FMNW_SSTV_MODES.MODES));", "modes") if drm_js.sstv_js.NODE else []
HARD_SSTV = ["pd90", "pd160", "pd180", "mp115", "p7"]   # höchste Schutzlücken-Kontraste im Vortest


def _no_result(src: str, label: str):
    r = run_drm("""%s
const c = toCplx(pcm), t = Date.now();
const a = acquire(c, {}, 960);
out({ res: a.res, s: pcm.length / 16000, ms: Date.now() - t });""" % src, timeout=900, extra=("modes", "enc"))
    print("FEHLALARM %s: %.0f s Audio, %s, %d ms" % (label, r["s"], r["res"], r["ms"]))
    assert r["res"] is None, r["res"]


def test_no_false_alarm_noise():
    _no_result("const pcm = noise(60, -20, 77);", "Rauschen 60 s")


def _no_result_pcm(pcm: bytes, label: str):
    fd, path = tempfile.mkstemp(suffix=".pcm")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(pcm)
        _no_result("const bb = require('fs').readFileSync(%s);"
                   "const pcm = new Int16Array(bb.buffer, bb.byteOffset, bb.length >> 1);" % json.dumps(path), label)
    finally:
        os.unlink(path)


def test_all_sstv_modes_known():
    assert len(SSTV_MODES) == 24


@pytest.mark.parametrize("mode", SSTV_MODES)
def test_no_false_alarm_sstv(mode):
    _no_result("const pcm = enc(%r);" % mode, mode)


@pytest.mark.parametrize("chan", ["opus-voice", "awgn20"])
@pytest.mark.parametrize("mode", HARD_SSTV)
def test_no_false_alarm_sstv_channel(mode, chan):
    pcm = run_js_bytes("outBytes(enc(%r));" % mode, "modes", "enc")
    pcm = drm_js.opus(pcm, "voice") if chan == "opus-voice" else awgn(pcm, 20.0, 3)
    _no_result_pcm(pcm, "%s %s" % (mode, chan))


# Sprachähnliches Signal: Pulsfolge mit schwankender Tonhöhe durch drei Formantresonatoren, Silben und Pausen
SPEECH_JS = r"""
function speech(seconds, seed) {
  const r = rng(seed), n = Math.round(seconds * 16000), o = new Int16Array(n);
  const V = [[730, 1090, 2440], [270, 2290, 3010], [300, 870, 2240], [530, 1840, 2480], [570, 840, 2410]];
  const st = [[0, 0], [0, 0], [0, 0]];
  let ph = 0, f0 = 120 + 80 * r(), vow = V[0], env = 0;
  for (let i = 0; i < n; i++) {
    if (i % 2400 === 0) { vow = V[Math.floor(r() * V.length)]; f0 = Math.max(85, Math.min(260, f0 + (r() - 0.5) * 40)); }
    const syl = Math.sin(Math.PI * ((i / 16000 * 4) % 1)), on = (Math.floor(i / 16000 * 0.7 + 0.3) % 3) !== 2;
    env += ((on ? syl : 0) - env) * 0.01;
    ph += f0 * (1 + 0.01 * Math.sin(i / 700)) / 16000;
    let x = 0;
    if (ph >= 1) { ph -= 1; x = 1; }
    x += (r() - 0.5) * 0.05;
    let y = 0;
    for (let k = 0; k < 3; k++) {
      const f = vow[k], bw = 80 + 40 * k, R = Math.exp(-Math.PI * bw / 16000), c = 2 * R * Math.cos(2 * Math.PI * f / 16000);
      const v = x + c * st[k][0] - R * R * st[k][1]; st[k][1] = st[k][0]; st[k][0] = v; y += v / (k + 1);
    }
    o[i] = Math.max(-32767, Math.min(32767, Math.round(y * env * 2500)));
  }
  return o;
}
"""


def test_no_false_alarm_speech():
    _no_result(SPEECH_JS + "const pcm = speech(60, 9);", "Sprache (synthetisch) 60 s")


def test_no_false_alarm_pilot_tones():
    # Drei Dauertöne genau auf den Frequenzpiloten (725/1475/1850 Hz): kein Schutzlücken-Muster, kein Sync
    _no_result("""const n = 30 * 16000, pcm = new Int16Array(n);
for (let i = 0; i < n; i++) pcm[i] = Math.round(3000 * (Math.sin(2 * Math.PI * 725 * i / 16000) +
  Math.sin(2 * Math.PI * 1475 * i / 16000 + 1) + Math.sin(2 * Math.PI * 1850 * i / 16000 + 2)));""", "Pilottöne 30 s")

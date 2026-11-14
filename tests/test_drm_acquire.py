"""DRM-Akquisition (drm-acquire.js): Modus, Bandbreite, Zeit, Abtastrate, Frequenz, Rahmen; keine Fehlalarme."""
from __future__ import annotations

import json
import math
import os
import tempfile

import pytest

from tests import drm_js
from tests.drm_js import awgn, run_drm, run_drm_bytes

MODES = [("A", 0), ("A", 1), ("B", 0), ("B", 1), ("E", 0), ("E", 1)]
FRAME = 4800              # Rahmen bei 12 kHz
RX_DELAY = 36 + 127       # Empfangskette (Resampler + Hilbert), siehe drm_js.RX_HELPERS_JS


def tx(mode: str, so: int, seconds: float = 4.0, lead: float = 0.25, shape=None, variant=None) -> bytes:
    """Sendesignal (16 kHz Int16) mit lead Sekunden Stille davor. shape/variant: direkt über OfdmTx statt txPcm."""
    n = round(seconds * 16000)
    if shape is None and variant is None:
        src = """const b = new Uint8Array(400); for (let i = 0; i < b.length; i++) b[i] = (i * 37 + 11) & 255;
const pcm = txPcm(b, { profile: { mode: %r, so: %d, qam: 16, prot: 0, longIl: false }, rs: 0 }).pcm;""" % (mode, so)
    else:
        src = "const pcm = ofdmPcm(%r, %d, %s, %s, %d);" % (
            mode, so, json.dumps(variant) if variant else "undefined",
            "undefined" if shape is None else repr(shape), math.ceil(seconds / 0.4) + 1)
    return run_drm_bytes(src + "outBytes(concat(new Int16Array(%d), pcm.subarray(0, %d)));"
                         % (round(lead * 16000), n))


def acq(pcm: bytes, opts=None, shift: float = 0.0, block: int = 240) -> dict:
    fd, path = tempfile.mkstemp(suffix=".pcm")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(pcm)
        return run_drm("""const b = require('fs').readFileSync(%s);
let c = toCplx(new Int16Array(b.buffer, b.byteOffset, b.length >> 1));
if (%r) c = shiftHz(c, %r);
out(acquire(c, %s, %d));""" % (json.dumps(path), shift, shift, json.dumps(opts or {}), block))
    finally:
        os.unlink(path)


def t0_err(t0: float, lead: float) -> float:
    """Abstand von t0 zum nächsten wahren Rahmenbeginn (Symbol 0, Beginn der Schutzlücke)."""
    true = round(lead * 12000) + RX_DELAY
    d = (t0 - true) % FRAME
    return min(d, FRAME - d)


def _report(tag, r, lead=0.25):
    res = r["res"]
    if not res:
        print("AKQ %s: kein Ergebnis" % tag)
        return
    print("AKQ %s: %s%d t0err=%.2f ppm=%.1f dc=%.2f tref=%s q=%.3f nach %.2f s"
          % (tag, res["mode"], res["so"], t0_err(res["t0"], lead), res["ppm"], res["dcHz"], res["timeRef"],
             res["quality"], (r["at"] - lead * 12000) / 12000))


@pytest.mark.parametrize("shape", [None, 0])
@pytest.mark.parametrize("mode,so", MODES)
def test_ideal_all_modes(mode, so, shape):
    r = acq(tx(mode, so, shape=shape))
    _report("ideal %s%d shape=%s" % (mode, so, shape), r)
    res = r["res"]
    assert res, "kein Ergebnis"
    assert (res["mode"], res["so"]) == (mode, so)
    assert t0_err(res["t0"], 0.25) <= 2
    assert r["at"] - 0.25 * 12000 <= 2.0 * 12000
    assert abs(res["ppm"]) < 20
    assert abs(res["dcHz"] - 350) < 1
    assert set(res) >= {"mode", "so", "t0", "ppm", "dcHz", "timeRef", "quality"}
    assert res["timeRef"] in (944, 950)
    assert 0 < res["quality"] <= 1


@pytest.mark.parametrize("mode,so", MODES)
def test_awgn_10db(mode, so):
    r = acq(awgn(tx(mode, so, lead=0.0), 10.0, seed=11))
    _report("awgn10 %s%d" % (mode, so), r, lead=0.0)
    res = r["res"]
    assert res, "kein Ergebnis"
    assert (res["mode"], res["so"]) == (mode, so)
    assert t0_err(res["t0"], 0.0) <= 4
    assert r["at"] <= 2.0 * 12000


def t0_err_ppm(t0: float, lead: float, ppm: float) -> float:
    """Wie t0_err, aber auf der Zeitachse des schnelleren Sendertakts (Rahmenabstand 4800/(1+ppm))."""
    f = 1 + ppm * 1e-6
    k = round((t0 - RX_DELAY - lead * 12000 / f) / (FRAME / f))
    return abs(t0 - RX_DELAY - (lead * 12000 + k * FRAME) / f)


@pytest.mark.parametrize("ppm", [500, -500, 1000, -1000])
def test_ppm(ppm):
    r = acq(drm_js.ppm(tx("B", 1), ppm))
    _report("ppm %+d" % ppm, r)
    res = r["res"]
    assert res, "kein Ergebnis"
    assert (res["mode"], res["so"]) == ("B", 1)
    assert abs(res["ppm"] - ppm) <= 50
    print("  t0-Fehler auf der Sendertakt-Achse: %.2f" % t0_err_ppm(res["t0"], 0.25, ppm))
    assert t0_err_ppm(res["t0"], 0.25, ppm) <= 2


@pytest.mark.parametrize("mode,so", [("A", 0), ("E", 1)])
@pytest.mark.parametrize("ppm", [1000, -1000])
def test_ppm_other_modes(mode, so, ppm):
    r = acq(drm_js.ppm(tx(mode, so), ppm))
    _report("ppm %+d %s%d" % (ppm, mode, so), r)
    res = r["res"]
    assert res and (res["mode"], res["so"]) == (mode, so)
    assert abs(res["ppm"] - ppm) <= 50
    assert t0_err_ppm(res["t0"], 0.25, ppm) <= 2


@pytest.mark.parametrize("ppm", [1500, -1500])
def test_ppm_beyond_limit(ppm):
    pcm = drm_js.ppm(tx("B", 1, seconds=6.0), ppm)
    r = acq(pcm)
    _report("ppm %+d" % ppm, r)
    assert r["res"] is None
    # mit weiterer Grenze wird dasselbe Signal gefunden
    r = acq(pcm, {"maxPpm": 2000})
    _report("ppm %+d maxPpm 2000" % ppm, r)
    assert r["res"] and abs(r["res"]["ppm"] - ppm) <= 75


@pytest.mark.parametrize("hz", [30.0, -30.0])
def test_freq_offset(hz):
    r = acq(tx("B", 1), shift=hz)
    _report("freq %+g Hz" % hz, r)
    res = r["res"]
    assert res and (res["mode"], res["so"]) == ("B", 1)
    assert abs(res["dcHz"] - (350 + hz)) <= 2


def test_freq_offset_large():
    # Die ganzzahlige Ablage wird zyklisch über alle Bins gesucht: auch 500 Hz daneben wird gefunden
    r = acq(tx("A", 1), shift=500.0)
    _report("freq +500 Hz", r)
    res = r["res"]
    assert res and (res["mode"], res["so"]) == ("A", 1)
    assert abs(res["dcHz"] - 850) <= 2


@pytest.mark.parametrize("last", [944, 950])
@pytest.mark.parametrize("shape", [None, 0])
def test_timeref_variants(last, shape):
    r = acq(tx("B", 1, variant={"eJump": True, "bTimeLast": last, "aBoost": 4}, shape=shape))
    _report("timeref %d shape=%s" % (last, shape), r)
    res = r["res"]
    assert res and (res["mode"], res["so"]) == ("B", 1)
    assert t0_err(res["t0"], 0.25) <= 2
    assert res["timeRef"] in (944, 950)


@pytest.mark.parametrize("mode,so", [("A", 0), ("E", 0), ("E", 1)])
def test_rx_variants(mode, so):
    # Alle 8 Pilot-Varianten (RX_VARIANTS) werden erkannt, auch der Phasensprung in Modus E an und aus
    r = run_drm("""const res = [];
for (const v of FMNW_DRM_TABLES.RX_VARIANTS) {
  const c = toCplx(concat(new Int16Array(4000), ofdmPcm(%r, %d, v, undefined, 10).subarray(0, 64000)));
  const a = acquire(c);
  res.push({ v: v, r: a.res && { mode: a.res.mode, so: a.res.so, t0: a.res.t0, eJump: a.res.eJump } });
}
out(res);""" % (mode, so))
    for e in r:
        print("AKQ Variante %s%d %s: %s" % (mode, so, e["v"], e["r"]))
        assert e["r"] and (e["r"]["mode"], e["r"]["so"]) == (mode, so), e
        assert t0_err(e["r"]["t0"], 0.25) <= 2, e
        if mode == "E":
            assert e["r"]["eJump"] == e["v"]["eJump"], e      # Phasensprung wird erkannt


def _no_result(src: str, label: str):
    r = run_drm("""%s
const c = toCplx(pcm), t = Date.now();
const a = acquire(c, {}, 960);
out({ res: a.res, s: pcm.length / 16000, ms: Date.now() - t });""" % src, timeout=600, extra=("modes", "enc"))
    print("FEHLALARM %s: %.0f s Audio, %s, %d ms" % (label, r["s"], r["res"], r["ms"]))
    assert r["res"] is None, r["res"]


def test_no_false_alarm_noise():
    _no_result("const pcm = noise(60, -20, 77);", "Rauschen 60 s")


@pytest.mark.parametrize("mode", ["martin1", "robot36", "scottie1", "pd120"])
def test_no_false_alarm_sstv(mode):
    _no_result("const pcm = enc(%r);" % mode, mode)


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


def test_reset_and_since():
    r = run_drm("""const c = toCplx(concat(new Int16Array(4000), ofdmPcm('B', 1, undefined, undefined, 10)));
const a = new FMNW_DRM_ACQ.Acquirer();
let res = null, i = 0;
for (; i < c.length && !res; i += 480) res = a.push(c.subarray(i, i + 480));
const after = a.push(c.subarray(i, i + 480));
const k = Math.ceil(res.t0), back = a.since(k);
const ok = back.length > 0 && back[0] === c[2 * k] && back[1] === c[2 * k + 1];
a.reset();
let res2 = null;
for (let j = 0; j < c.length && !res2; j += 480) res2 = a.push(c.subarray(j, j + 480));
// ein einziger großer Brocken: der Puffer behält t0 und den ganzen Rest
const b = new FMNW_DRM_ACQ.Acquirer(), res3 = b.push(c), k3 = Math.ceil(res3.t0), back3 = b.since(k3);
const ok3 = back3.length === c.length - 2 * k3 && back3[0] === c[2 * k3] && back3[back3.length - 1] === c[c.length - 1];
out({ t0: res.t0, after: after, ok: ok, n: back.length / 2, end: i / 2, t1: res2 && res2.t0, t3: res3.t0, ok3: ok3 });""")
    assert r["after"] is None          # nach dem Ergebnis ruht der Acquirer bis reset()
    assert r["ok"] and r["n"] == r["end"] - math.ceil(r["t0"])
    assert r["t1"] is not None and abs(r["t1"] - r["t0"]) < 1
    assert r["ok3"] and abs(r["t3"] - r["t0"]) < 0.01


def test_block_invariance():
    # Brockengröße beliebig (1 Sample bis 10 s): dasselbe Ergebnis
    r = run_drm("""const c = toCplx(concat(new Int16Array(4000), ofdmPcm('E', 0, undefined, undefined, 10)));
const o = [];
for (const b of [1, 37, 240, 1000, 120000]) { const a = acquire(c, {}, b); o.push(a.res && [a.res.mode, a.res.t0, a.res.ppm]); }
out(o);""")
    print(r)
    assert all(x is not None for x in r)
    assert all(x[0] == "E" and abs(x[1] - r[0][1]) < 0.01 for x in r)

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
    assert res["timeRef"] is None          # nur Modus B bei klarem Abstand der Varianten, praktisch nie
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


def t0_err_ppm(t0: float, lead: float, ppm: float, delay: float = 0.0) -> float:
    """Wie t0_err, aber auf der Zeitachse des schnelleren Sendertakts (Rahmenabstand 4800/(1+ppm)).
    delay: zusätzliche Verzögerung nach dem Takt (Opus: 78 Samples bei 12 kHz)."""
    f = 1 + ppm * 1e-6
    d = RX_DELAY + delay
    k = round((t0 - d - lead * 12000 / f) / (FRAME / f))
    return abs(t0 - d - (lead * 12000 + k * FRAME) / f)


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


OPUS_DELAY = 78           # Opus-Codecverzögerung: 104 Samples bei 16 kHz


def acq_starts(pcm: bytes, starts, limit: float = 3.0) -> list:
    """Frischer Acquirer je Einstieg (Sekunden); höchstens limit Sekunden Signal je Einstieg. t0 absolut."""
    fd, path = tempfile.mkstemp(suffix=".pcm")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(pcm)
        return run_drm("""const b = require('fs').readFileSync(%s);
const c = toCplx(new Int16Array(b.buffer, b.byteOffset, b.length >> 1)), res = [];
for (const st of %s) {
  const a = new FMNW_DRM_ACQ.Acquirer(), i0 = 2 * Math.round(st * 12000);
  let r = null, n = 0;
  for (let i = i0; i < c.length && n < %r * 12000 && !r; i += 480) { r = a.push(c.subarray(i, i + 480)); n += 240; }
  res.push(r && { mode: r.mode, so: r.so, t0: r.t0 + i0 / 2, ppm: r.ppm, dcHz: r.dcHz, q: r.quality, at: n / 12000 });
}
out(res);""" % (json.dumps(path), json.dumps(list(starts)), limit))
    finally:
        os.unlink(path)


STARTS = [0.1, 1.5, 2.9, 4.3]
HARD = {
    # Name: (Kanal, Modi, Codec-Verzögerung, ppm-Vorgabe, ppm-Toleranz eines einzelnen Fensters)
    "opus-voice-2pct-plc": (lambda p: drm_js.opus(p, "voice", 0.02, 4), [("B", 1), ("E", 0), ("A", 0)], OPUS_DELAY, 0, 200),
    "opus-sstv": (lambda p: drm_js.opus(p, "sstv"), [("A", 1), ("B", 0), ("E", 1)], OPUS_DELAY, 0, 100),
    "awgn5": (lambda p: awgn(p, 5.0, 5), [("A", 0), ("B", 1), ("E", 1)], 0, 0, 150),
    "awgn0": (lambda p: awgn(p, 0.0, 5), [("A", 1), ("B", 0), ("E", 0)], 0, 0, 300),
    "ppm+1000-opus-sstv": (lambda p: drm_js.opus(drm_js.ppm(p, 1000), "sstv"), [("B", 1), ("E", 1)], OPUS_DELAY, 1000, 100),
    "ppm-1000-opus-sstv": (lambda p: drm_js.opus(drm_js.ppm(p, -1000), "sstv"), [("A", 0)], OPUS_DELAY, -1000, 100),
}


@pytest.mark.parametrize("name", list(HARD))
def test_hard_channels(name):
    chan, modes, delay, ppm, tol = HARD[name]
    for mode, so in modes:
        r = acq_starts(chan(tx(mode, so, seconds=8.0, lead=0.0)), STARTS)
        for st, x in zip(STARTS, r):
            assert x, "%s %s%d ab %.1f s: kein Ergebnis" % (name, mode, so, st)
            e = t0_err_ppm(x["t0"], 0.0, ppm, delay)
            print("AKQ %s %s%d ab %.1f s: %s%d t0err=%.2f ppm=%.0f dc=%.2f q=%.3f nach %.2f s"
                  % (name, mode, so, st, x["mode"], x["so"], e, x["ppm"], x["dcHz"], x["q"], x["at"]))
            assert (x["mode"], x["so"]) == (mode, so)
            assert e <= 2
            assert abs(x["ppm"] - ppm) <= tol
            assert abs(x["dcHz"] - 350 * (1 + ppm * 1e-6)) <= 1
            assert x["at"] <= 2.0


def test_gap_mid_transmission():
    # 1 s Pause (Squelch/VOX) ab 2,0 s; Einstieg bei 1,7 s: kein Ergebnis über die Lücke, danach richtig
    pcm = drm_js.gap(tx("B", 1, seconds=8.0, lead=0.0), 2.0, 1.0)
    r = acq_starts(pcm, [1.7], limit=6.0)[0]
    print("AKQ gap:", r)
    assert r and (r["mode"], r["so"]) == ("B", 1)
    assert t0_err(r["t0"], 0.0) <= 2
    assert r["t0"] >= 3.0 * 12000 - 1          # Rahmen nach der Lücke
    assert r["at"] <= 1.3 + 2.0                # spätestens 2 s nach Ende der Lücke


@pytest.mark.parametrize("mode,so", [("E", 1), ("A", 0)])
def test_join_late(mode, so):
    # Später Einstieg bei 30 % der Aussendung: Zeitraster um den abgeschnittenen Teil verschoben
    pcm = tx(mode, so, seconds=8.0, lead=0.0)
    cut = len(pcm) // 2 - len(drm_js.join(pcm, 0.3)) // 2
    r = acq(drm_js.join(pcm, 0.3))
    _report("join 0.3 %s%d" % (mode, so), r, lead=0.0)
    res = r["res"]
    assert res and (res["mode"], res["so"]) == (mode, so)
    assert t0_err(res["t0"] + cut * 0.75, 0.0) <= 2
    assert r["at"] <= 2.0 * 12000


@pytest.mark.parametrize("last", [944, 950])
@pytest.mark.parametrize("shape", [None, 0])
def test_timeref_variants(last, shape):
    r = acq(tx("B", 1, variant={"eJump": True, "bTimeLast": last, "aBoost": 4}, shape=shape))
    _report("timeref %d shape=%s" % (last, shape), r)
    res = r["res"]
    assert res and (res["mode"], res["so"]) == ("B", 1)
    assert t0_err(res["t0"], 0.25) <= 2
    assert res["timeRef"] in (None, 944, 950)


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
    assert r["ok"] and r["n"] == r["end"] + 240 - math.ceil(r["t0"])   # der Brocken nach dem Ergebnis ist mit gepuffert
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


def test_buffer_after_lock():
    # Nach dem Ergebnis bleibt alles ab floor(t0) gepuffert, bis release(); danach mindestens die jüngsten 5 s
    r = run_drm("""const c = toCplx(concat(new Int16Array(4000), ofdmPcm('B', 1, undefined, undefined, 40)));
const a = new FMNW_DRM_ACQ.Acquirer();
let res = null, i = 0;
for (; i < c.length && !res; i += 480) res = a.push(c.subarray(i, i + 480));
const k = Math.floor(res.t0), lockEnd = i / 2;
for (; i < 2 * (lockEnd + 12 * 12000); i += 480) a.push(c.subarray(i, i + 480));    // 12 s später, kein release
const b1 = a.since(res.t0), ok1 = b1.length === i - 2 * k && b1[0] === c[2 * k] && b1[b1.length - 1] === c[i - 1];
a.release();
for (const end = i + 2 * 3 * 12000; i < end; i += 2) a.push(c.subarray(i, i + 2));  // 3 s in Einzelsamples
const st = a.bufferStart(), b2 = a.since(0);
out({ ok1: ok1, st: st, end: i / 2, n2: b2.length / 2, first: b2[0] === c[2 * st], last: b2[b2.length - 1] === c[i - 1] });""")
    assert r["ok1"]
    assert 60000 <= r["n2"] <= 120000 and r["st"] == r["end"] - r["n2"] and r["first"] and r["last"]


@pytest.mark.parametrize("frames", [16, 75])
def test_lock_in_one_long_chunk(frames):
    # Ein einziger Brocken von 6,6 s bzw. 30 s: since(t0) liefert alles von t0 bis zum Ende
    r = run_drm("""const c = toCplx(concat(new Int16Array(4000), ofdmPcm('B', 1, undefined, undefined, %d)));
const a = new FMNW_DRM_ACQ.Acquirer(), res = a.push(c), k = Math.floor(res.t0), b = a.since(res.t0);
let same = b.length === c.length - 2 * k;
for (let j = 0; same && j < b.length; j += 997) same = b[j] === c[2 * k + j];
out({ t0: res.t0, n: b.length / 2, want: c.length / 2 - k, same: same && b[b.length - 1] === c[c.length - 1],
      st: a.bufferStart(), sec: c.length / 2 / 12000 });""" % frames)
    print(r)
    assert r["sec"] > 6
    assert t0_err(r["t0"], 0.25) <= 2
    assert r["n"] == r["want"] and r["same"] and r["st"] <= math.floor(r["t0"])


def test_buffer_cap_without_release():
    # Ohne release() höchstens LOCK_MAX (60 s) ab t0: ältere Samples fallen heraus, die jüngsten 60 s bleiben
    r = run_drm("""const one = toCplx(ofdmPcm('B', 1, undefined, undefined, 30));
const a = new FMNW_DRM_ACQ.Acquirer(); let res = null, tot = 0;
for (let i = 0; !res; i += 480) { res = a.push(one.subarray(i, i + 480)); tot += Math.min(240, one.length / 2 - i / 2); }
for (let r = 0; r < 7; r++) for (let i = 0; i < one.length; i += 9600) { const ch = one.subarray(i, i + 9600); a.push(ch); tot += ch.length / 2; }
out({ t0: res.t0, st: a.bufferStart(), tot: tot, n: a.since(0).length / 2 });""")
    print(r)
    assert r["st"] > r["t0"]
    assert 60 * 12000 <= r["n"] <= 65 * 12000 and r["st"] == r["tot"] - r["n"]


def test_mode_change_window():
    # B1 direkt gefolgt von A0: jedes Ergebnis passt zu dem Signal, in dem t0 liegt (kein Mischergebnis wie A1)
    pcm = tx("B", 1, seconds=6.0, lead=0.0) + tx("A", 0, seconds=6.0, lead=0.0)
    edge = 6.0 * 12000 + RX_DELAY
    fd, path = tempfile.mkstemp(suffix=".pcm")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(pcm)
        r = run_drm("""const b = require('fs').readFileSync(%s);
const c = toCplx(new Int16Array(b.buffer, b.byteOffset, b.length >> 1)), res = [];
for (let st = 0; st < 10 * 12000; st += 1700) {     // viele Einstiege, auch kurz vor dem Wechsel
  const a = new FMNW_DRM_ACQ.Acquirer(); let r = null, n = 0;
  for (let i = 2 * st; i < c.length && !r; i += 480) { r = a.push(c.subarray(i, i + 480)); n += 240; }
  if (r) res.push({ st: st, mode: r.mode, so: r.so, t0: r.t0 + st, q: r.quality, end: st + n });
}
out(res);""" % json.dumps(path))
    finally:
        os.unlink(path)
    assert len(r) >= 40
    for x in r:
        want = ("B", 1) if x["t0"] < edge else ("A", 0)
        print("AKQ Wechsel ab %d: %s%d t0=%.1f q=%.3f" % (x["st"], x["mode"], x["so"], x["t0"], x["q"]))
        assert (x["mode"], x["so"]) == want, x
        assert t0_err(x["t0"], 0.0) <= 2, x


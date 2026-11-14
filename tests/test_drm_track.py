"""DRM-Nachführung und Symbol-Demodulation (drm-track.js): Zeit, Frequenz, Abtastrate, Verlust, Zähler."""
from __future__ import annotations

import json
import math
import os
import tempfile

import pytest

from tests import drm_js
from tests.drm_js import run_drm, run_drm_bytes

LEAD = 0.5                 # Sekunden Stille vor der Aussendung
RX_DELAY = 36 + 127        # Empfangskette 16 -> 12 kHz komplex (Resampler + Hilbert)
FRAME = 4800               # Rahmen bei 12 kHz
SETTLE = 2                 # Rahmen nach dem Einrasten, die für Phasenfehler nicht zählen

# Nachführung: Akquisition, dann Übergabe an SymbolDemod (since(t0) einmal, danach die rohen Brocken).
# Je Symbol: [frame, sym, t, Phasenfehler in Grad (RMS der Gain-Piloten nach Abzug des Mittels je Symbol)].
TRACK_JS = r"""
function symStat(s, map) {
  const C = FMNW_DRM_TABLES.CELL, zr = [], zi = [];
  let sr = 0, si = 0;
  for (let k = 0; k < map.nCar; k++) {
    const i = s.sym * map.nCar + k;
    if (map.type[i] !== C.GAIN) continue;
    const br = s.bins[2 * k], bi = s.bins[2 * k + 1], pr = map.pilot[2 * i], pi = map.pilot[2 * i + 1];
    const a = br * pr + bi * pi, b = bi * pr - br * pi, m = Math.hypot(a, b) || 1;
    zr.push(a / m); zi.push(b / m); sr += a / m; si += b / m;
  }
  let e = 0;
  for (let j = 0; j < zr.length; j++) { const d = Math.atan2(zi[j] * sr - zr[j] * si, zr[j] * sr + zi[j] * si); e += d * d; }
  return [s.frame, s.sym, Math.round(s.t * 100) / 100, Math.round(Math.sqrt(e / zr.length) * 180 / Math.PI * 1000) / 1000];
}
function trackRun(c, o) {
  o = o || {};
  const T = FMNW_DRM_TABLES, blk = 2 * (o.block || 480);
  const A = new FMNW_DRM_ACQ.Acquirer();
  let r = null, i = 0;
  for (; i < c.length && !r; i += blk) r = A.push(c.subarray(i, i + blk));
  if (!r) return { acq: null };
  const map = T.buildCellMap(r.mode, r.so, Object.assign({}, T.TX_VARIANT, { eJump: r.eJump }));
  const sd = new FMNW_DRM_TRACK.SymbolDemod(r, map);
  const syms = [];
  let lostSeen = null;
  const take = (arr, end) => { for (const s of arr) syms.push(symStat(s, map)); if (sd.lost && lostSeen === null) lostSeen = end; };
  take(sd.push(A.since(r.t0)), Math.min(c.length, i) / 2);
  for (; i < c.length && !sd.lost; i += blk) take(sd.push(c.subarray(i, i + blk)), Math.min(c.length, i + blk) / 2);
  return { acq: { mode: r.mode, so: r.so, t0: r.t0, ppm: r.ppm, dcHz: r.dcHz, eJump: r.eJump }, nSym: map.nSym,
           syms: syms, lost: sd.lost, lostSeen: lostSeen, lostAt: sd.lostAt, ppm: sd.ppm, dcHz: sd.dcHz, end: c.length / 2 };
}
"""


def _tmp(pcm: bytes) -> str:
    fd, path = tempfile.mkstemp(suffix=".pcm")
    with os.fdopen(fd, "wb") as f:
        f.write(pcm)
    return path


def track(pcm: bytes, block: int = 480) -> dict:
    path = _tmp(pcm)
    try:
        return run_drm(TRACK_JS + """const b = require('fs').readFileSync(%s);
out(trackRun(toCplx(new Int16Array(b.buffer, b.byteOffset, b.length >> 1)), { block: %d }));"""
                       % (json.dumps(path), block))
    finally:
        os.unlink(path)


@pytest.fixture(scope="module")
def sig60() -> bytes:
    """Standardprofil (B, 2,5 kHz, 16-QAM, High, lang, RS2) über txPcm, etwa 60 s, LEAD s Stille davor."""
    return run_drm_bytes("""const P = FMNW_DRM_TX.PROFILE_DEFAULT;
let n = 2000; while (FMNW_DRM_TX.estimateDuration(n + 500, P, 2) <= 60) n += 500;
const r = rng(7), b = new Uint8Array(n); for (let i = 0; i < n; i++) b[i] = (r() * 256) | 0;
outBytes(concat(new Int16Array(%d), txPcm(b, {}).pcm));""" % round(LEAD * 16000))


def at12(t16_s: float) -> float:
    """Position (Sekunden im 16-kHz-Signal) als Index im 12-kHz-Empfangssignal."""
    return t16_s * 12000 + RX_DELAY


def settled(res: dict, after: float = None) -> list:
    """Phasenfehler der Symbole ab SETTLE Rahmen nach dem Einrasten (bzw. ab Index after)."""
    t_from = res["acq"]["t0"] + SETTLE * FRAME if after is None else after
    return [s[3] for s in res["syms"] if s[2] >= t_from]


def rms(v) -> float:
    return math.sqrt(sum(x * x for x in v) / len(v)) if v else float("nan")


def _report(tag: str, res: dict) -> None:
    a = res["acq"]
    pe = settled(res)
    first = [s[3] for s in res["syms"][:res["nSym"]]]
    print("TRACK %s: %s%d acq ppm=%.1f dc=%.2f | Symbole=%d lost=%s ppm=%.1f dc=%.3f | Phase RMS %.2f° (1. Rahmen %.2f°), max %.2f°"
          % (tag, a["mode"], a["so"], a["ppm"], a["dcHz"], len(res["syms"]), res["lost"], res["ppm"], res["dcHz"],
             rms(pe), rms(first), max(pe) if pe else float("nan")))


def _covers(res: dict, until: float) -> bool:
    """Symbole reichen bis kurz vor until (12-kHz-Index): kein vorzeitiges Ende."""
    return res["syms"] and res["syms"][-1][2] >= until - 2 * FRAME


def test_ideal_pilot_phase(sig60):
    res = track(sig60)
    _report("ideal", res)
    assert res["acq"] and (res["acq"]["mode"], res["acq"]["so"]) == ("B", 1)
    assert not res["lost"]
    assert _covers(res, res["end"])
    assert rms(settled(res)) < 3.0
    assert abs(res["ppm"]) < 20
    assert abs(res["dcHz"] - 350) < 0.5


@pytest.mark.parametrize("ppm", [500, -500])
def test_ppm_500_tracks(sig60, ppm):
    pcm = drm_js.ppm(sig60, ppm)
    res = track(pcm)
    _report("ppm %+d" % ppm, res)
    assert res["acq"]
    assert not res["lost"]
    assert _covers(res, res["end"])
    assert rms(settled(res)) < 5.0
    assert abs(res["ppm"] - ppm) <= 20
    assert abs(res["dcHz"] - 350 * (1 + ppm * 1e-6)) < 0.5


@pytest.mark.parametrize("ppm", [1000, -1000])
def test_ppm_1000_tracks(sig60, ppm):
    res = track(drm_js.ppm(sig60, ppm))
    _report("ppm %+d" % ppm, res)
    assert res["acq"]
    assert not res["lost"]
    assert _covers(res, res["end"])


@pytest.mark.parametrize("samples", [8, -8])
def test_small_jump(sig60, samples):
    res = track(drm_js.jump(sig60, 30.0, samples))
    _report("jump %+d" % samples, res)
    j = at12(30.0)
    after = settled(res, j + 2 * FRAME)
    print("  nach dem Sprung (ab 2 Rahmen): RMS %.2f°, max %.2f°, Symbole %d" % (rms(after), max(after), len(after)))
    assert not res["lost"]
    assert _covers(res, res["end"])
    assert len(after) > 100
    assert rms(after) < 5.0
    frames = [s[0] for s in res["syms"]]
    assert all(b - a in (0, 1) for a, b in zip(frames, frames[1:]))    # Zähler läuft über den Sprung weiter


@pytest.mark.parametrize("samples", [200, -200])
def test_big_jump_lost(sig60, samples):
    res = track(drm_js.jump(sig60, 30.0, samples))
    _report("jump %+d" % samples, res)
    j = at12(30.0)
    print("  lost erkannt bei %.0f, Sprung bei %.0f: %.2f Rahmen" % (res["lostSeen"] or -1, j, ((res["lostSeen"] or 0) - j) / FRAME))
    assert res["lost"]
    assert res["lostSeen"] > j                     # nicht schon vor dem Sprung
    assert res["lostSeen"] - j <= 2 * FRAME


def test_gap_lost(sig60):
    res = track(drm_js.gap(sig60, 30.0, 1.5))
    _report("gap 1,5 s", res)
    g = at12(30.0)
    print("  lost erkannt bei %.0f, Lücke ab %.0f: %.2f Rahmen" % (res["lostSeen"] or -1, g, ((res["lostSeen"] or 0) - g) / FRAME))
    assert res["lost"]
    assert res["lostSeen"] > g
    assert res["lostSeen"] - g <= 3 * FRAME


@pytest.mark.parametrize("ejump", [True, False])
def test_e_jump_both(ejump):
    v = {"eJump": ejump, "bTimeLast": 944, "aBoost": 4}
    pcm = run_drm_bytes("outBytes(concat(new Int16Array(%d), ofdmPcm('E', 1, %s, undefined, 150)));"
                        % (round(LEAD * 16000), json.dumps(v)))
    res = track(pcm)
    _report("E1 eJump=%s" % ejump, res)
    assert res["acq"] and (res["acq"]["mode"], res["acq"]["so"]) == ("E", 1)
    assert res["acq"]["eJump"] == ejump
    assert not res["lost"]
    assert _covers(res, res["end"])
    assert rms(settled(res)) < 5.0


def test_frame_counter(sig60):
    res = track(sig60)
    syms, n = res["syms"], res["nSym"]
    assert syms[0][0] == 0 and syms[0][1] == 0
    for a, b in zip(syms, syms[1:]):
        if a[1] == n - 1:
            assert (b[0], b[1]) == (a[0] + 1, 0), (a, b)
        else:
            assert (b[0], b[1]) == (a[0], a[1] + 1), (a, b)
        assert abs(b[2] - a[2] - 320) < 1.0      # Symbolabstand Ts (Modus B)
    assert syms[-1][0] >= 140                     # etwa 60 s = 150 Rahmen


def test_chunk_invariance():
    # Brockengröße beliebig (1 Sample bis alles auf einmal): dieselben Symbole
    r = run_drm(TRACK_JS + """
const c = toCplx(concat(new Int16Array(4000), ofdmPcm('B', 1, undefined, undefined, 20)));
const T = FMNW_DRM_TABLES, o = [];
for (const blk of [1, 37, 4800, c.length / 2]) {
  const A = new FMNW_DRM_ACQ.Acquirer(); let r = null, i = 0;
  for (; i < c.length && !r; i += 2 * blk) r = A.push(c.subarray(i, i + 2 * blk));
  const sd = new FMNW_DRM_TRACK.SymbolDemod(r, T.buildCellMap(r.mode, r.so));
  let syms = sd.push(A.since(r.t0));
  for (; i < c.length; i += 2 * blk) syms = syms.concat(sd.push(c.subarray(i, i + 2 * blk)));
  o.push(syms);
}
const ref = o[0]; let maxd = 0, same = true;
for (const s of o) {
  if (s.length !== ref.length) { same = false; continue; }
  for (let j = 0; j < s.length; j++) {
    if (s[j].frame !== ref[j].frame || s[j].sym !== ref[j].sym) same = false;
    for (let q = 0; q < s[j].bins.length; q++) maxd = Math.max(maxd, Math.abs(s[j].bins[q] - ref[j].bins[q]));
  }
}
out({ n: o.map((s) => s.length), same: same, maxd: maxd });""")
    print(r)
    assert r["same"] and r["n"][0] > 250
    assert r["maxd"] < 1e-3


def test_relock_after_gap(sig60):
    # Nach dem Verlust liefert rest() die Samples ab lostAt; ein neuer Acquirer findet das Signal hinter der Lücke
    pcm = drm_js.gap(sig60, 30.0, 1.5)
    path = _tmp(pcm)
    try:
        r = run_drm(TRACK_JS + """const b = require('fs').readFileSync(%s);
const c = toCplx(new Int16Array(b.buffer, b.byteOffset, b.length >> 1)), T = FMNW_DRM_TABLES;
const A = new FMNW_DRM_ACQ.Acquirer(); let r = null, i = 0;
for (; i < c.length && !r; i += 960) r = A.push(c.subarray(i, i + 960));
const sd = new FMNW_DRM_TRACK.SymbolDemod(r, T.buildCellMap(r.mode, r.so));
sd.push(A.since(r.t0));
for (; i < c.length && !sd.lost; i += 960) sd.push(c.subarray(i, i + 960));
const rest = sd.rest(), base = i / 2 - rest.length / 2;
let same = true;
for (let q = 0; q < rest.length; q += 101) if (rest[q] !== c[2 * base + q]) same = false;
const B = new FMNW_DRM_ACQ.Acquirer(); let r2 = B.push(rest), j = i;
for (; j < c.length && !r2; j += 960) r2 = B.push(c.subarray(j, j + 960));
out({ lostAt: sd.lostAt, base: base, same: same, reason: sd.lostReason, t0: r2 && r2.t0 + base, mode: r2 && r2.mode });"""
                    % json.dumps(path))
    finally:
        os.unlink(path)
    print(r)
    assert r["same"] and abs(r["base"] - math.floor(r["lostAt"])) <= 1
    assert r["mode"] == "B" and r["t0"] >= at12(31.5) - 1


def _ofdm(mode: str, so: int, frames: int, seed: int, lead: bool = True) -> bytes:
    return run_drm_bytes("outBytes(concat(new Int16Array(%d), ofdmPcm(%r, %d, undefined, undefined, %d, %d)));"
                         % (round(LEAD * 16000) if lead else 0, mode, so, frames, seed))


HARD = {
    # Kanäle, auf denen die Nachführung in Zwischenständen versagte: falsches lost über PLC (Schutzlücke an
    # wechselnden Stellen, Aliasschritt in A) und Rutschen des Frequenzreglers um FS/(2·Ts) (E1 awgn0, B1 10 % PLC).
    # Je Kanal drei Paare (TX-Seed, Kanal-Seed), 40 s.
    "A0-sstv-10%PLC": ("A", 0, lambda p, c: drm_js.opus(p, "sstv", 0.10, c)),
    "E1-sstv-5%PLC": ("E", 1, lambda p, c: drm_js.opus(p, "sstv", 0.05, c)),
    "E1-voice-2%PLC": ("E", 1, lambda p, c: drm_js.opus(p, "voice", 0.02, c)),
    "B1-sstv-5%PLC": ("B", 1, lambda p, c: drm_js.opus(p, "sstv", 0.05, c)),
    "A0-voice-2%PLC": ("A", 0, lambda p, c: drm_js.opus(p, "voice", 0.02, c)),
    "B1-sstv-10%PLC": ("B", 1, lambda p, c: drm_js.opus(p, "sstv", 0.10, c)),
    "E1-awgn0": ("E", 1, lambda p, c: drm_js.awgn(p, 0.0, c)),
}
SEEDS = [(13, 21), (17, 22), (19, 23)]


@pytest.mark.parametrize("seeds", SEEDS, ids=lambda x: "tx%d-ch%d" % x)
@pytest.mark.parametrize("name", list(HARD))
def test_hard_channels_hold(name, seeds):
    mode, so, chan = HARD[name]
    res = track(chan(_ofdm(mode, so, 100, seeds[0]), seeds[1]))
    _report("%s %s" % (name, seeds), res)
    assert res["acq"] and (res["acq"]["mode"], res["acq"]["so"]) == (mode, so)
    assert not res["lost"]
    assert _covers(res, res["end"])
    assert abs(res["dcHz"] - 350) < 2          # kein Rutschen um 18,75/25 Hz
    assert abs(res["ppm"]) < 60


def _noise_like(pcm: bytes, seconds: float, seed: int = 1) -> bytes:
    import random
    x = drm_js._unpack(pcm)
    sd = math.sqrt(sum(v * v for v in x) / len(x))
    rnd = random.Random(seed)
    return drm_js._pack([rnd.gauss(0, sd) for _ in range(round(seconds * 16000))])


@pytest.mark.parametrize("mode,so", [("A", 0), ("B", 1), ("E", 1)])
def test_real_events_still_lost(mode, so):
    # Echte Ereignisse werden trotz der PLC-Festigkeit erkannt: Sprung ±200 (2 Rahmen), Lücke 1,5 s (3 Rahmen),
    # Signal ab 12 s durch Rauschen gleicher Leistung oder Sprache (Opus voice) ersetzt (2 Rahmen).
    sig = _ofdm(mode, so, 50, 5)
    cut = 2 * round((LEAD + 12.0) * 16000)
    noise = _noise_like(sig[2 * round(LEAD * 16000):cut], 15.0)
    cases = {
        "jump+200": (drm_js.jump(sig, LEAD + 12.0, 200), 2),
        "jump-200": (drm_js.jump(sig, LEAD + 12.0, -200), 2),
        "gap1.5s": (drm_js.gap(sig, LEAD + 12.0, 1.5), 3),
        "noise": (sig[:cut] + noise, 2),
        "voice": (sig[:cut] + drm_js.opus(noise, "voice"), 2),
    }
    t = at12(LEAD + 12.0)
    for name, (pcm, limit) in cases.items():
        res = track(pcm)
        late = ((res["lostSeen"] or 0) - t) / FRAME
        print("TRACK %s%d %s: lost=%s nach %.2f Rahmen (Grenze %d)" % (mode, so, name, res["lost"], late, limit))
        assert res["lost"], name
        assert res["lostSeen"] > t, name
        assert late <= limit, name


@pytest.mark.parametrize("ppm", [1000, -1000])
def test_ppm_1000_200s(ppm):
    # 200 s bei ±1000 ppm: kein lost, ppm am Ende ±20, Phasenfehler < 5°
    res = track(drm_js.ppm(_ofdm("B", 1, 500, 7), ppm))
    _report("200 s ppm %+d" % ppm, res)
    assert res["acq"] and not res["lost"]
    assert _covers(res, res["end"])
    assert abs(res["ppm"] - ppm) <= 20
    assert rms(settled(res)) < 5.0


def test_symbol_fields_and_buffer():
    # Symbol trägt coh und fPhase; nach einem großen Brocken schrumpft der Puffer wieder
    r = run_drm("""const c = toCplx(concat(new Int16Array(4000), ofdmPcm('B', 1, undefined, undefined, 40)));
const T = FMNW_DRM_TABLES, A = new FMNW_DRM_ACQ.Acquirer(); let r = null, i = 0;
for (; i < c.length && !r; i += 960) r = A.push(c.subarray(i, i + 960));
const sd = new FMNW_DRM_TRACK.SymbolDemod(r, T.buildCellMap(r.mode, r.so));
let syms = sd.push(A.since(r.t0));
const big = c.subarray(i, i + 2 * 12000 * 8); syms = syms.concat(sd.push(big)); i += big.length;
const lenBig = sd._buf.length;
for (let k = 0; k < 20; k++, i += 960) syms = syms.concat(sd.push(c.subarray(i, i + 960)));
const s = syms[syms.length - 1];
out({ coh: s.coh, fPhase: s.fPhase, minCoh: Math.min(...syms.map((x) => x.coh)), lenBig: lenBig, lenAfter: sd._buf.length });""")
    print(r)
    assert 0.95 <= r["coh"] <= 1.0 and r["minCoh"] > 0.9
    assert -math.pi <= r["fPhase"] <= math.pi
    assert r["lenBig"] >= 2 * 12000 * 8 and r["lenAfter"] <= r["lenBig"] / 4

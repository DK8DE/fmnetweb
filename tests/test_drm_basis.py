"""FFT, Umtastung 16<->12 kHz, analytisches Signal, CRC und Energieverwürfelung (drm-fft/-resample/-crc)."""
from __future__ import annotations

import pytest

from tests.drm_js import run_drm

PRELUDE = """
let seed = 12345;
const rnd = () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296 - 0.5; };
const tone = (f, fs, n, a) => { const x = new Float32Array(n);
  for (let i = 0; i < n; i++) x[i] = a * Math.sin(2 * Math.PI * f * i / fs); return x; };
const rms = (x, a, b) => { let s = 0; for (let i = a; i < b; i++) s += x[i] * x[i]; return Math.sqrt(s / (b - a)); };
const db = (v) => 20 * Math.log10(v);
"""


@pytest.mark.parametrize("n", [160, 256, 288, 1152])
def test_fft_vs_dft(n):
    r = run_drm(PRELUDE + """
    const N = %d, F = FMNW_DRM_FFT;
    const re = new Float64Array(N), im = new Float64Array(N);
    for (let i = 0; i < N; i++) { re[i] = rnd(); im[i] = rnd(); }
    const re0 = re.slice(), im0 = im.slice();
    let err = 0;
    const fr = re.slice(), fi = im.slice();
    F.fft(fr, fi);
    for (let k = 0; k < N; k++) { let sr = 0, si = 0;
      for (let t = 0; t < N; t++) { const a = -2 * Math.PI * ((k * t) %% N) / N;
        sr += re0[t] * Math.cos(a) - im0[t] * Math.sin(a); si += re0[t] * Math.sin(a) + im0[t] * Math.cos(a); }
      err = Math.max(err, Math.abs(sr - fr[k]), Math.abs(si - fi[k])); }
    F.fft(fr, fi, true);
    let rt = 0;
    for (let i = 0; i < N; i++) rt = Math.max(rt, Math.abs(fr[i] / N - re0[i]), Math.abs(fi[i] / N - im0[i]));
    out({ err: err, rt: rt });
    """ % n)
    assert r["err"] < 1e-9 * n
    assert r["rt"] < 1e-9


def test_fft_small_and_mixed_sizes():
    r = run_drm("""
    const F = FMNW_DRM_FFT; const res = {};
    for (const N of [1, 2, 3, 5, 6, 15, 30, 45, 75, 90, 225]) {
      const re = new Float64Array(N), im = new Float64Array(N); re[1 % N] = 1;
      F.fft(re, im);
      let e = 0; for (let k = 0; k < N; k++) { const a = -2 * Math.PI * (1 % N) * k / N;
        e = Math.max(e, Math.abs(re[k] - Math.cos(a)), Math.abs(im[k] - Math.sin(a))); }
      res[N] = e; }
    out(res);
    """)
    for n, e in r.items():
        assert e < 1e-12, n


def test_resample_tone():
    r = run_drm(PRELUDE + """
    const R = FMNW_DRM_RESAMPLE; const res = {};
    const f0 = 1475, n = 16000 * 2;
    let y = new R.Resampler(16000, 12000).push(tone(f0, 16000, n, 0.5));
    // Nulldurchgänge (aufsteigend, interpoliert) ab 0,25 s
    const s0 = 3000; let first = -1, last = -1, cnt = 0;
    for (let i = s0; i < y.length - 1; i++) if (y[i] < 0 && y[i + 1] >= 0) {
      const t = i + (-y[i]) / (y[i + 1] - y[i]); if (first < 0) first = t; last = t; cnt++; }
    res.freq = (cnt - 1) * 12000 / (last - first);
    res.levels = {};
    for (const f of [300, 800, 1475, 2000, 2900]) {
      const yy = new R.Resampler(16000, 12000).push(tone(f, 16000, n, 0.5));
      res.levels[f] = db(rms(yy, 3000, yy.length - 400) / (0.5 / Math.SQRT2)); }
    const y5 = new R.Resampler(16000, 12000).push(tone(5000, 16000, n, 0.5));
    res.stop5k = db(rms(y5, 3000, y5.length - 400) / (0.5 / Math.SQRT2));
    const up = new R.Resampler(12000, 16000).push(tone(1000, 12000, 24000, 0.5));
    res.up = db(rms(up, 3000, up.length - 400) / (0.5 / Math.SQRT2));
    res.upLen = up.length;
    out(res);
    """)
    assert abs(r["freq"] - 1475) < 0.5
    for f, lv in r["levels"].items():
        assert abs(lv) < 0.1, (f, lv)
    assert r["stop5k"] <= -50
    assert abs(r["up"]) < 0.1
    assert 31900 <= r["upLen"] <= 32000


def test_resample_attributes():
    r = run_drm("""
    const R = FMNW_DRM_RESAMPLE; let bad = false;
    try { new R.Resampler(8000, 12000); } catch (e) { bad = true; }
    out([new R.Resampler(16000, 12000).delay, new R.Resampler(12000, 16000).delay,
         new R.Analytic().delay, bad]);
    """)
    assert all(d > 0 for d in r[:3])
    assert r[3] is True


def test_resample_roundtrip():
    r = run_drm(PRELUDE + """
    const R = FMNW_DRM_RESAMPLE; const n = 16000 * 3;
    const x = new Float32Array(n);
    for (let c = 0; c < 150; c++) { const f = 300 + 2600 * (c + 0.5) / 150, ph = rnd() * 6.28;
      for (let i = 0; i < n; i++) x[i] += Math.sin(2 * Math.PI * f * i / 16000 + ph) * 0.02; }
    const dn = new R.Resampler(16000, 12000), up = new R.Resampler(12000, 16000);
    const y = up.push(dn.push(x));
    const D = Math.round(dn.delay * 4 / 3 + up.delay);
    let e = 0, s = 0;
    for (let i = 4000; i < n - 4000; i++) { const d = y[i + D] - x[i]; e += d * d; s += x[i] * x[i]; }
    out({ D: D, res: 10 * Math.log10(e / s) });
    """)
    assert r["res"] <= -40


def test_resample_blocks():
    r = run_drm(PRELUDE + """
    const R = FMNW_DRM_RESAMPLE; const n = 16000;
    const x = new Float32Array(n); for (let i = 0; i < n; i++) x[i] = rnd();
    const cat = (parts, tot) => { const c = new Float32Array(tot); let o = 0; for (const p of parts) { c.set(p, o); o += p.length; } return c; };
    const res = {};
    for (const [a, b] of [[16000, 12000], [12000, 16000]]) {
      const whole = new R.Resampler(a, b).push(x);
      const rs = new R.Resampler(a, b), parts = []; let tot = 0;
      for (let i = 0; i < n; i += 320) { const p = rs.push(x.subarray(i, Math.min(n, i + 320))); parts.push(p); tot += p.length; }
      const c = cat(parts, tot);
      let m = 0; for (let i = 0; i < Math.min(whole.length, c.length); i++) m = Math.max(m, Math.abs(whole[i] - c[i]));
      res[a + '>' + b] = { m: m, dl: whole.length - c.length }; }
    // krumme Blockgrößen
    const rs = new R.Resampler(16000, 12000), w = new R.Resampler(16000, 12000).push(x);
    const parts = []; let tot = 0, i = 0; const sz = [1, 7, 333, 2, 1000];
    for (let k = 0; i < n; k++) { const e = Math.min(n, i + sz[k % 5]); const p = rs.push(x.subarray(i, e)); parts.push(p); tot += p.length; i = e; }
    const c = cat(parts, tot);
    let m = 0; for (let j = 0; j < Math.min(w.length, c.length); j++) m = Math.max(m, Math.abs(w[j] - c[j]));
    res.odd = { m: m, dl: w.length - c.length };
    out(res);
    """)
    for k, v in r.items():
        assert v["m"] < 1e-6, k
        assert v["dl"] == 0, k


@pytest.mark.parametrize("f", [400, 1500, 2800])
def test_analytic(f):
    r = run_drm(PRELUDE + """
    const R = FMNW_DRM_RESAMPLE, F = FMNW_DRM_FFT;
    const f = %d, N = 4096;
    const a = new R.Analytic(), z = a.push(tone(f, 12000, 12000, 1));
    const re = new Float64Array(N), im = new Float64Array(N);
    for (let i = 0; i < N; i++) { const w = 0.5 - 0.5 * Math.cos(2 * Math.PI * i / N);
      re[i] = z[2 * (i + 1000)] * w; im[i] = z[2 * (i + 1000) + 1] * w; }
    F.fft(re, im);
    const mag = (k) => Math.hypot(re[(k + N) %% N], im[(k + N) %% N]);
    const k0 = Math.round(f * N / 12000); let pos = 0, neg = 0;
    for (let d = -4; d <= 4; d++) { pos = Math.max(pos, mag(k0 + d)); neg = Math.max(neg, mag(-k0 + d)); }
    out({ len: z.length, diff: db(pos / neg) });
    """ % f)
    assert r["len"] == 24000
    assert r["diff"] >= 40


def test_crc16_check():
    r = run_drm("""
    const b = new Uint8Array(Buffer.from('123456789'));
    out([FMNW_DRM_CRC.crc16(b), FMNW_DRM_CRC.crc16(new Uint8Array(0))]);
    """)
    assert r[0] == 0xD64E
    assert r[1] == 0x0000    # leere Eingabe: Start 0xFFFF, invertiert


def test_crc8_check():
    r = run_drm("""
    const b = Buffer.from('123456789'), bits = new Uint8Array(b.length * 8);
    for (let i = 0; i < bits.length; i++) bits[i] = (b[i >> 3] >> (7 - (i & 7))) & 1;
    out(FMNW_DRM_CRC.crc8(bits));
    """)
    assert r == 0x4B


def test_prbs_start_and_period():
    r = run_drm("""
    const p = FMNW_DRM_CRC.prbs(1100);
    const per = Array.from(p.slice(0, 511));
    out({ first: Array.from(p.slice(0, 16)), n: p.length,
          same: per.every((v, i) => v === p[i + 511] && (i + 1022 >= 1100 || v === p[i + 1022])),
          ones: per.reduce((a, b) => a + b, 0) });
    """)
    assert r["first"] == [0, 0, 0, 0, 0, 1, 1, 1, 1, 0, 1, 1, 1, 1, 1, 0]
    assert r["n"] == 1100
    assert r["same"]
    assert r["ones"] == 256    # m-Folge: 256 Einsen je 511 Bit


def test_disperse():
    r = run_drm("""
    const C = FMNW_DRM_CRC, bits = new Uint8Array(40); for (let i = 0; i < 40; i++) bits[i] = (i * 7) & 1;
    const d = C.disperse(bits), back = C.disperse(d), p = C.prbs(40);
    out({ twice: Array.from(back).join('') === Array.from(bits).join(''), isNew: d !== bits,
          x: Array.from(d).every((v, i) => v === (bits[i] ^ p[i])) });
    """)
    assert r == {"twice": True, "isNew": True, "x": True}

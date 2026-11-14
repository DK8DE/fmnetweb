"""OFDM-Sender und PCM-Ausgang (drm-ofdm-tx)."""
from __future__ import annotations

from tests.drm_js import run_drm

PRELUDE = """
const T = FMNW_DRM_TABLES, O = FMNW_DRM_OFDM_TX, F = FMNW_DRM_FFT;
let seed = 4242;
const u01 = () => { seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0; return (seed + 0.5) / 4294967296; };
const MODES = [['A', 0], ['A', 1], ['B', 0], ['B', 1], ['E', 0], ['E', 1]];
const qpsk = (n) => { const a = new Float32Array(2 * n), r = Math.SQRT1_2;
  for (let i = 0; i < 2 * n; i++) a[i] = u01() < 0.5 ? -r : r; return a; };
const cells = (mode, so) => ({ msc: qpsk(T.buildCellMap(mode, so).nMsc), fac: qpsk(45) });
// Spektrum (Hann) des Mittelwerts über Blöcke von 4096 Samples bei 16 kHz
function spectrum(x, fs) {
  const N = 4096, nb = Math.floor(x.length / N), P = new Float64Array(N / 2);
  for (let b = 0; b < nb; b++) {
    const re = new Float64Array(N), im = new Float64Array(N);
    for (let i = 0; i < N; i++) re[i] = x[b * N + i] * (0.5 - 0.5 * Math.cos(2 * Math.PI * i / N));
    F.fft(re, im, false);
    for (let i = 0; i < N / 2; i++) P[i] += re[i] * re[i] + im[i] * im[i];
  }
  return { P: P, df: fs / N };
}
"""


def test_frame_length():
    r = run_drm(PRELUDE + """
const res = {};
for (const [mode, so] of MODES) {
  const c = cells(mode, so), tx = new O.OfdmTx(mode, so);
  const a = tx.frame(c.msc, c.fac), b = tx.frameComplex(c.msc, c.fac);
  res[mode + so] = [a.length, b.length, a instanceof Float32Array];
}
out(res);""")
    assert len(r) == 6
    for k, v in r.items():
        assert v == [4800, 9600, True], k


def test_guard_correlation():
    r = run_drm(PRELUDE + """
const res = {};
for (const [mode, so] of MODES) {
  const c = cells(mode, so), tx = new O.OfdmTx(mode, so), z = tx.frameComplex(c.msc, c.fac);
  const M = T.MODES[mode]; let err = 0, en = 0;
  for (let s = 0; s < M.nSym; s++) for (let i = 0; i < M.Tg; i++) for (let q = 0; q < 2; q++) {
    const g = z[2 * (s * M.Ts + i) + q], e = z[2 * (s * M.Ts + M.Tu + i) + q];
    err = Math.max(err, Math.abs(g - e)); en = Math.max(en, Math.abs(e));
  }
  res[mode + so] = [err, en];
}
out(res);""")
    for k, (err, en) in r.items():
        assert en > 0.01, k
        assert err < 1e-6, (k, err)


def test_pilot_cells_exact():
    # Zellen je Symbol aus dem reellen 12-kHz-Signal per Kleinste-Quadrate-Anpassung aller Träger
    # (Modell y[n] = Re Σ c_k·exp(j2π(350 + kΔf)n/12000) über den Nutzteil): exakte Rückgewinnung ohne
    # Näherung durch ein analytisches Signal.
    r = run_drm(PRELUDE + """
function solve(A, b, n) {            // Gauß mit Spaltenpivot, A: n×n (Float64Array zeilenweise)
  for (let c = 0; c < n; c++) {
    let p = c; for (let r = c + 1; r < n; r++) if (Math.abs(A[r * n + c]) > Math.abs(A[p * n + c])) p = r;
    if (p !== c) { for (let j = 0; j < n; j++) { const t = A[c * n + j]; A[c * n + j] = A[p * n + j]; A[p * n + j] = t; }
      const t = b[c]; b[c] = b[p]; b[p] = t; }
    for (let r = c + 1; r < n; r++) { const f = A[r * n + c] / A[c * n + c]; if (f === 0) continue;
      for (let j = c; j < n; j++) A[r * n + j] -= f * A[c * n + j]; b[r] -= f * b[c]; }
  }
  const x = new Float64Array(n);
  for (let r = n - 1; r >= 0; r--) { let a = b[r]; for (let j = r + 1; j < n; j++) a -= A[r * n + j] * x[j]; x[r] = a / A[r * n + r]; }
  return x;
}
const res = {};
for (const [mode, so] of MODES) {
  const map = T.buildCellMap(mode, so), M = T.MODES[mode], tx = new O.OfdmTx(mode, so);
  const nc = map.nCar, nu = 2 * nc;
  let y;
  for (let f = 0; f < 3; f++) { const c = cells(mode, so); y = tx.frame(c.msc, c.fac); }   // dritter Rahmen
  let worstA = 0, worstP = 0, n = 0;
  for (let s = 0; s < M.nSym; s++) {
    const n0 = s * M.Ts + M.Tg;      // Rahmenanfang hat Mischerphase 0 (140 ganze Zyklen je Rahmen)
    const cols = new Array(nu);
    for (let q = 0; q < nc; q++) {
      const cc = new Float64Array(M.Tu), ss = new Float64Array(M.Tu);
      for (let m = 0; m < M.Tu; m++) { const th = 2 * Math.PI * (350 * (n0 + m) / 12000 + (map.kmin + q) * m / M.Tu); cc[m] = Math.cos(th); ss[m] = -Math.sin(th); }
      cols[2 * q] = cc; cols[2 * q + 1] = ss;     // y = a·cos(θ) − b·sin(θ)
    }
    const A = new Float64Array(nu * nu), b = new Float64Array(nu);
    for (let i = 0; i < nu; i++) {
      for (let j = i; j < nu; j++) { let a = 0; for (let m = 0; m < M.Tu; m++) a += cols[i][m] * cols[j][m]; A[i * nu + j] = a; A[j * nu + i] = a; }
      let a = 0; for (let m = 0; m < M.Tu; m++) a += cols[i][m] * y[n0 + m]; b[i] = a;
    }
    const x = solve(A, b, nu);
    for (let q = 0; q < nc; q++) {
      const i = s * nc + q, t = map.type[i];
      if (t !== T.CELL.FREQ && t !== T.CELL.TIME && t !== T.CELL.GAIN) continue;
      const pr = map.pilot[2 * i], pi = map.pilot[2 * i + 1], g = tx.cellGain / M.Tu;   // IFFT ohne 1/N: Zelle · cellGain/Tu
      const rr = x[2 * q] / g, ri = x[2 * q + 1] / g;
      const mag = Math.hypot(rr, ri) / Math.hypot(pr, pi);
      let dph = Math.atan2(ri, rr) - Math.atan2(pi, pr);
      dph = Math.atan2(Math.sin(dph), Math.cos(dph)) * 180 / Math.PI;
      worstA = Math.max(worstA, Math.abs(mag - 1)); worstP = Math.max(worstP, Math.abs(dph)); n++;
    }
  }
  res[mode + so] = [worstA, worstP, n];
}
out(res);""")
    for k, (da, dp, n) in r.items():
        assert n > 100, k
        assert da < 0.01, (k, da)
        assert dp < 1.0, (k, dp)


def test_pilots_in_spectrum():
    r = run_drm(PRELUDE + """
const res = {};
for (const [mode, so] of MODES) {
  const tx = new O.OfdmTx(mode, so), pcm = new O.PcmOut(), parts = [];
  for (let f = 0; f < 10; f++) { const c = cells(mode, so); parts.push(pcm.push(tx.frame(c.msc, c.fac))); }
  parts.push(pcm.flush());
  let n = 0; for (const p of parts) n += p.length;
  const x = new Float32Array(n); let o = 0; for (const p of parts) { x.set(p, o); o += p.length; }
  const sp = spectrum(x, 16000), db = (f) => { const i = Math.round(f / sp.df);
    return 10 * Math.log10(Math.max(sp.P[i - 1], sp.P[i], sp.P[i + 1])); };
  const band = []; for (let i = Math.round(500 / sp.df); i <= Math.round(2500 / sp.df); i++) band.push(10 * Math.log10(sp.P[i]));
  band.sort((a, b) => a - b);
  const med = band[band.length >> 1];
  res[mode + so] = [725, 1475, 1850].map((f) => db(f) - med);
}
out(res);""")
    for k, v in r.items():
        for d in v:
            assert d >= 6, (k, v)


def test_out_of_band():
    r = run_drm(PRELUDE + """
const res = {};
for (const [mode, so] of MODES) {
  const tx = new O.OfdmTx(mode, so), pcm = new O.PcmOut(), parts = [];
  for (let f = 0; f < 10; f++) { const c = cells(mode, so); parts.push(pcm.push(tx.frame(c.msc, c.fac))); }
  parts.push(pcm.flush());
  let n = 0; for (const p of parts) n += p.length;
  const x = new Float32Array(n); let o = 0; for (const p of parts) { x.set(p, o); o += p.length; }
  const sp = spectrum(x, 16000);
  let lo = 0, hi = 0, mid = 0;
  for (let i = 0; i < sp.P.length; i++) { const f = i * sp.df;
    if (f < 250) lo += sp.P[i]; else if (f > 3000) hi += sp.P[i]; else mid += sp.P[i]; }
  res[mode + so] = [10 * Math.log10(lo / mid), 10 * Math.log10(hi / mid)];
}
out(res);""")
    for k, (lo, hi) in r.items():
        assert lo <= -30, (k, lo)
        assert hi <= -30, (k, hi)


def test_level():
    r = run_drm(PRELUDE + """
const res = {};
for (const [mode, so] of MODES) {
  const tx = new O.OfdmTx(mode, so), pcm = new O.PcmOut(), parts = [];
  for (let f = 0; f < 10; f++) { const c = cells(mode, so); parts.push(pcm.push(tx.frame(c.msc, c.fac))); }
  parts.push(pcm.flush());
  let pk = 0, e = 0, n = 0;
  for (const p of parts) for (let i = 0; i < p.length; i++) { pk = Math.max(pk, Math.abs(p[i])); e += p[i] * p[i]; n++; }
  res[mode + so] = [pk / 32767, 20 * Math.log10(Math.sqrt(e / n) / 32767), n];
}
out(res);""")
    for k, (pk, rms, n) in r.items():
        assert pk <= 0.3, (k, pk)
        assert abs(rms + 21) <= 1, (k, rms)
        assert n == 64000, (k, n)   # 10 Rahmen · 4800 · 4/3


def test_unshaped_is_pure_cyclic_prefix_and_shaping_confined():
    r = run_drm(PRELUDE + """
const res = {};
for (const [mode, so] of MODES) {
  const M = T.MODES[mode], c = cells(mode, so), ref = new O.OfdmTx(mode, so);
  const z = ref.frameComplex(c.msc, c.fac);
  const expect = new Float32Array(4800);
  for (let i = 0; i < 4800; i++) { const a = 2 * Math.PI * 7 * (i % 240) / 240;
    expect[i] = z[2 * i] * Math.cos(a) - z[2 * i + 1] * Math.sin(a); }
  const t0 = new O.OfdmTx(mode, so, undefined, { shapeFrac: 0 }), y0 = t0.frame(c.msc, c.fac);
  const t1 = new O.OfdmTx(mode, so), y1 = t1.frame(c.msc, c.fac), R = t1.shapeSamples;
  let e0 = 0, outside = 0, inside = 0;
  for (let i = 0; i < 4800; i++) {
    e0 = Math.max(e0, Math.abs(y0[i] - expect[i]));
    const r = i % M.Ts, d = Math.abs(y1[i] - expect[i]);
    if (r < R) inside = Math.max(inside, d); else outside = Math.max(outside, d);
  }
  res[mode + so] = [e0, outside, inside, R, M.Tg];
}
out(res);""")
    for k, (e0, outside, inside, R, Tg) in r.items():
        assert e0 < 1e-6, k
        assert outside < 1e-6, k      # Formung nur in den ersten R Samples der Schutzlücke
        assert R == round(Tg / 4), k
        assert inside > 1e-3, k

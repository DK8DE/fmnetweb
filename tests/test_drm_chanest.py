"""DRM-Kanalschätzung und Entzerrung (drm-chanest.js): Gain-Piloten, lineare Interpolation, CSI je Zelle."""
from __future__ import annotations

import json
import math
import os
import random
import tempfile

import pytest

from tests import drm_js
from tests.drm_js import awgn, run_drm, run_drm_bytes

LEAD = 0.5                 # Sekunden Stille vor der Aussendung
RX_DELAY = 36 + 127        # Empfangskette 16 -> 12 kHz komplex (Resampler + Hilbert)
SETTLE = 2                 # Rahmen nach dem ersten entzerrten Symbol, die nicht in die MER eingehen
FRAMES = 75                # 30 s
SEED = 5
TS = {"A": 320, "B": 320, "E": 240}
TG = {"A": 32, "B": 64, "E": 80}
TU = {"A": 288, "B": 256, "E": 160}

# Akquisition -> SymbolDemod -> ChannelEstimator. Gesendete Zellen aus demselben Zufallsstrom wie ofdmPcm.
# MER = Leistung der gesendeten MSC-Zellen / Fehlerleistung der entzerrten MSC-Zellen (eingeschwungen).
# Schranke ("ohne gemeinsame Phase", wie Task 10): fester Kanal je Träger über die ganze Aufnahme aus den bekannten
# Zellen (Genie) und gemeinsame Phase je Symbol aus den Piloten entfernt; derselbe Symbolsatz.
CE_JS = r"""
function txGrids(mode, so, variant, frames, seed) {
  const T = FMNW_DRM_TABLES, map = T.buildCellMap(mode, so, variant || T.TX_VARIANT), r = rng(seed), q = Math.SQRT1_2, grids = [];
  for (let f = 0; f < frames; f++) {
    const msc = new Float32Array(2 * map.nMsc), fac = new Float32Array(2 * map.fac.length);
    for (let i = 0; i < msc.length; i++) msc[i] = r() < 0.5 ? -q : q;
    for (let i = 0; i < fac.length; i++) fac[i] = r() < 0.5 ? -q : q;
    const g = Float32Array.from(map.pilot);
    for (let j = 0; j < map.nMsc; j++) { g[2 * map.msc[j]] = msc[2 * j]; g[2 * map.msc[j] + 1] = msc[2 * j + 1]; }
    for (let j = 0; j < map.fac.length; j++) { g[2 * map.fac[j]] = fac[2 * j]; g[2 * map.fac[j] + 1] = fac[2 * j + 1]; }
    grids.push(g);
  }
  return grids;
}
// RBJ-Biquads (Butterworth, Q = 1/√2) auf Int16 16 kHz: Hochpass lo, Tiefpass hi, Dämpfung gainDb
function bandpass(pcm, lo, hi, gainDb) {
  const fs = 16000, x = Float64Array.from(pcm);
  function bq(type, f0) {
    const w = 2 * Math.PI * f0 / fs, al = Math.sin(w) / (2 * Math.SQRT1_2), cw = Math.cos(w);
    const b = type === 'hp' ? [(1 + cw) / 2, -(1 + cw), (1 + cw) / 2] : [(1 - cw) / 2, 1 - cw, (1 - cw) / 2];
    const a0 = 1 + al, a1 = -2 * cw, a2 = 1 - al;
    let x1 = 0, x2 = 0, y1 = 0, y2 = 0;
    for (let i = 0; i < x.length; i++) {
      const v = (b[0] * x[i] + b[1] * x1 + b[2] * x2 - a1 * y1 - a2 * y2) / a0;
      x2 = x1; x1 = x[i]; y2 = y1; y1 = v; x[i] = v;
    }
  }
  bq('hp', lo); bq('lp', hi);
  const g = Math.pow(10, gainDb / 20), o = new Int16Array(x.length);
  for (let i = 0; i < x.length; i++) o[i] = Math.max(-32768, Math.min(32767, Math.round(x[i] * g)));
  return o;
}
function ceRun(c, o) {
  const T = FMNW_DRM_TABLES, C = T.CELL, blk = 960;
  const A = new FMNW_DRM_ACQ.Acquirer();
  let r = null, i = 0;
  for (; i < c.length && !r; i += blk) r = A.push(c.subarray(i, i + blk));
  if (!r) return { acq: null };
  const map = T.buildCellMap(r.mode, r.so, Object.assign({}, T.TX_VARIANT, { eJump: r.eJump }));
  const sd = new FMNW_DRM_TRACK.SymbolDemod(r, map), ce = new FMNW_DRM_CHANEST.ChannelEstimator(map);
  const nCar = map.nCar, nSym = map.nSym, raw = new Map(), eqs = [], order = [];
  let cpu = 0, nulls = 0, firstOut = -1, pushed = 0, lastIn = -1;
  const feed = (arr) => {
    for (const s of arr) {
      raw.set(s.frame * nSym + s.sym, { bins: s.bins, t: s.t }); lastIn = s.frame * nSym + s.sym;
      const t1 = performance.now(), e = ce.push(s); cpu += performance.now() - t1;
      pushed++;
      if (e) { if (firstOut < 0) firstOut = pushed; eqs.push(e); order.push(e.frame * nSym + e.sym); } else if (firstOut < 0) nulls++;
    }
  };
  feed(sd.push(A.since(r.t0)));
  for (; i < c.length && !sd.lost; i += blk) feed(sd.push(c.subarray(i, i + blk)));
  const fl = ce.flush();                       // Rest am Ende der Aufnahme bzw. bei lost
  for (const e of fl) { eqs.push(e); order.push(e.frame * nSym + e.sym); }
  if (!eqs.length) return { acq: true, n: 0 };
  const grids = txGrids(r.mode, r.so, o.variant, o.frames, o.seed);
  // Rahmenversatz über den ersten vollständigen entzerrten Rahmen
  const j0 = eqs.findIndex((e) => e.sym === 0);
  let best = -1, F0 = 0;
  for (let F = 0; F < grids.length; F++) {
    let a = 0, b = 0;
    for (let s = 0; s < nSym && j0 + s < eqs.length; s++) {
      const g = grids[F], y = eqs[j0 + s].cells;
      for (let k = 0; k < nCar; k++) { const gi = s * nCar + k; a += y[2 * k] * g[2 * gi] + y[2 * k + 1] * g[2 * gi + 1]; b += y[2 * k + 1] * g[2 * gi] - y[2 * k] * g[2 * gi + 1]; }
    }
    const v = Math.hypot(a, b);
    if (v > best) { best = v; F0 = F - eqs[j0].frame; }
  }
  const fr0 = eqs[0].frame + o.settle;
  const sel = eqs.filter((e) => e.frame >= fr0 && e.frame + F0 >= 0 && e.frame + F0 < grids.length);
  const isMsc = (s, k) => map.type[s * nCar + k] === C.MSC;
  const isPil = (s, k) => { const ty = map.type[s * nCar + k]; return ty === C.GAIN || ty === C.TIME || ty === C.FREQ; };
  // MER des Schätzers, CSI-Statistik, H-Abweichung
  let ep = 0, rp = 0, hr = 0, hi = 0, hn = 0;
  const rows = [], csiAll = [];
  for (const e of sel) {
    const g = grids[e.frame + F0], s = e.sym;
    let es = 0, rs = 0, cs = 0, cn = 0, cm = 0;
    for (let k = 0; k < nCar; k++) {
      if (!isMsc(s, k)) continue;
      const gi = s * nCar + k, dr = e.cells[2 * k] - g[2 * gi], di = e.cells[2 * k + 1] - g[2 * gi + 1];
      es += dr * dr + di * di; rs += g[2 * gi] * g[2 * gi] + g[2 * gi + 1] * g[2 * gi + 1];
      cs += e.csi[k]; cn++; cm = Math.max(cm, e.csi[k]); csiAll.push(e.csi[k]);
    }
    ep += es; rp += rs;
    for (let k = 0; k < nCar; k++) { hr += e.h[2 * k]; hi += e.h[2 * k + 1]; hn++; }
    rows.push([e.frame, s, raw.get(e.frame * nSym + s).t, es, rs, cs / cn, e.snrDb, cm]);
  }
  hr /= hn; hi /= hn;
  const hm2 = hr * hr + hi * hi;
  let hdev = 0;
  for (const e of sel) for (let k = 0; k < nCar; k++) {
    const a = e.h[2 * k], b = e.h[2 * k + 1];
    const nr = (a * hr + b * hi) / hm2, ni = (b * hr - a * hi) / hm2;
    hdev = Math.max(hdev, Math.hypot(nr - 1, ni));
  }
  csiAll.sort((a, b) => a - b);
  // Schranke: fester Kanal je Träger (Genie), gemeinsame Phase je Symbol aus den Piloten (zwei Runden)
  const Y = sel.map((e) => raw.get(e.frame * nSym + e.sym).bins), G = sel.map((e) => grids[e.frame + F0].subarray(2 * e.sym * nCar, 2 * (e.sym + 1) * nCar));
  let rot = sel.map(() => [1, 0]);
  const fixH = () => {
    const ar = new Float64Array(nCar), ai = new Float64Array(nCar), ap = new Float64Array(nCar);
    for (let n = 0; n < sel.length; n++) {
      const y = Y[n], g = G[n], c0 = rot[n][0], d0 = rot[n][1];
      for (let k = 0; k < nCar; k++) {
        const yr = y[2 * k] * c0 + y[2 * k + 1] * d0, yi = y[2 * k + 1] * c0 - y[2 * k] * d0;
        ar[k] += yr * g[2 * k] + yi * g[2 * k + 1]; ai[k] += yi * g[2 * k] - yr * g[2 * k + 1]; ap[k] += g[2 * k] * g[2 * k] + g[2 * k + 1] * g[2 * k + 1];
      }
    }
    for (let k = 0; k < nCar; k++) { ar[k] /= ap[k]; ai[k] /= ap[k]; }
    return [ar, ai];
  };
  const merOf = (H) => {
    let e2 = 0, r2 = 0;
    for (let n = 0; n < sel.length; n++) {
      const y = Y[n], g = G[n], c0 = rot[n][0], d0 = rot[n][1], s = sel[n].sym;
      for (let k = 0; k < nCar; k++) {
        if (!isMsc(s, k)) continue;
        const yr = y[2 * k] * c0 + y[2 * k + 1] * d0, yi = y[2 * k + 1] * c0 - y[2 * k] * d0, m = H[0][k] * H[0][k] + H[1][k] * H[1][k];
        const qr = (yr * H[0][k] + yi * H[1][k]) / m, qi = (yi * H[0][k] - yr * H[1][k]) / m;
        e2 += (qr - g[2 * k]) ** 2 + (qi - g[2 * k + 1]) ** 2; r2 += g[2 * k] * g[2 * k] + g[2 * k + 1] * g[2 * k + 1];
      }
    }
    return 10 * Math.log10(r2 / e2);
  };
  let H = fixH();
  const merFixed = merOf(H);
  for (let it = 0; it < 2; it++) {
    rot = sel.map((e, n) => {
      const y = Y[n], g = G[n];
      let cr = 0, ci = 0;
      for (let k = 0; k < nCar; k++) {
        if (!isPil(e.sym, k)) continue;
        const er = H[0][k] * g[2 * k] - H[1][k] * g[2 * k + 1], ei = H[0][k] * g[2 * k + 1] + H[1][k] * g[2 * k];
        cr += y[2 * k] * er + y[2 * k + 1] * ei; ci += y[2 * k + 1] * er - y[2 * k] * ei;
      }
      const m = Math.hypot(cr, ci) || 1;
      return [cr / m, ci / m];
    });
    H = fixH();
  }
  const merBound = merOf(H);
  // Dasselbe mit geglätteter gemeinsamer Phase (Dreieck über ±y Symbole): was eine Zeitinterpolation über die
  // Pilotperiode höchstens nachziehen kann. Nahe merBound heißt: die Phase wandert langsam gegenüber y Symbolen.
  const yy = FMNW_DRM_TABLES.MODES[r.mode].y, rot1 = rot;
  rot = rot1.map((_, n) => {
    let cr = 0, ci = 0;
    for (let d = -yy; d <= yy; d++) {
      const q = n + d;
      if (q < 0 || q >= rot1.length || sel[q].frame * nSym + sel[q].sym !== sel[n].frame * nSym + sel[n].sym + d) continue;
      const w = yy + 1 - Math.abs(d);
      cr += w * rot1[q][0]; ci += w * rot1[q][1];
    }
    const m = Math.hypot(cr, ci) || 1;
    return [cr / m, ci / m];
  });
  const merBoundSmooth = merOf(H);
  rot = rot1;
  // H gegen den wahren Kanal (Genie: fester Kanal je Träger mit gemeinsamer Phase je Symbol), normiert auf das Mittel
  const ratio = (n, k) => {
    const e = sel[n], a = e.h[2 * k] * rot[n][0] + e.h[2 * k + 1] * rot[n][1], b = e.h[2 * k + 1] * rot[n][0] - e.h[2 * k] * rot[n][1];
    const m = H[0][k] * H[0][k] + H[1][k] * H[1][k];
    return [(a * H[0][k] + b * H[1][k]) / m, (b * H[0][k] - a * H[1][k]) / m];
  };
  let gr = 0, gi = 0;
  for (let n = 0; n < sel.length; n++) for (let k = 0; k < nCar; k++) { const q = ratio(n, k); gr += q[0]; gi += q[1]; }
  gr /= sel.length * nCar; gi /= sel.length * nCar;
  // max, RMS über alle Zellen und größte Abweichung des Zeitmittels je Träger (systematischer Fehler)
  let hdevG = 0, h2s = 0, hbias = 0;
  const br = new Float64Array(nCar), bi = new Float64Array(nCar);
  for (let n = 0; n < sel.length; n++) for (let k = 0; k < nCar; k++) {
    const q = ratio(n, k), g2 = gr * gr + gi * gi, dr = (q[0] * gr + q[1] * gi) / g2 - 1, di = (q[1] * gr - q[0] * gi) / g2;
    hdevG = Math.max(hdevG, Math.hypot(dr, di)); h2s += dr * dr + di * di; br[k] += dr; bi[k] += di;
  }
  for (let k = 0; k < nCar; k++) hbias = Math.max(hbias, Math.hypot(br[k], bi[k]) / sel.length);
  const hrms = Math.sqrt(h2s / (sel.length * nCar));
  return { acq: { mode: r.mode, so: r.so, t0: r.t0 }, lost: sd.lost, n: sel.length, nulls: nulls, delay: firstOut - 1,
           ordered: order.every((v, j) => j === 0 || v === order[j - 1] + 1), F0: F0,
           flushed: fl.length, lastOut: order[order.length - 1], lastIn: lastIn,
           mer: 10 * Math.log10(rp / ep), merBound: merBound, merBoundSmooth: merBoundSmooth, merFixed: merFixed, hdev: hdev, hdevG: hdevG, hrms: hrms, hbias: hbias,
           csiMedian: csiAll[csiAll.length >> 1], aBoost: ce.aBoost, rows: rows,
           cpuMs: cpu, audioS: pushed * FMNW_DRM_TABLES.MODES[r.mode].Ts / 12000 };
}
"""


def _tmp(pcm: bytes) -> str:
    fd, path = tempfile.mkstemp(suffix=".pcm")
    with os.fdopen(fd, "wb") as f:
        f.write(pcm)
    return path


def tx(mode: str = "B", so: int = 1, frames: int = FRAMES, seed: int = SEED, variant: dict = None) -> bytes:
    """Bekannte QPSK-Zellen über OfdmTx/PcmOut (ofdmPcm), LEAD s Stille davor."""
    v = "undefined" if variant is None else "Object.assign({}, FMNW_DRM_TABLES.TX_VARIANT, %s)" % json.dumps(variant)
    return run_drm_bytes("outBytes(concat(new Int16Array(%d), ofdmPcm(%r, %d, %s, undefined, %d, %d)));"
                         % (round(LEAD * 16000), mode, so, v, frames, seed))


def ce(pcm: bytes, frames: int = FRAMES, seed: int = SEED, variant: dict = None, pre: str = "") -> dict:
    """Empfang mit Kanalschätzung; pre: JS-Ausdruck auf das Int16-Signal p (z. B. Bandpass)."""
    path = _tmp(pcm)
    v = "undefined" if variant is None else "Object.assign({}, FMNW_DRM_TABLES.TX_VARIANT, %s)" % json.dumps(variant)
    try:
        return run_drm(CE_JS + """const b = require('fs').readFileSync(%s);
let p = new Int16Array(b.buffer, b.byteOffset, b.length >> 1); %s
out(ceRun(toCplx(p), { frames: %d, seed: %d, variant: %s, settle: %d }));"""
                       % (json.dumps(path), pre, frames, seed, v, SETTLE), timeout=600)
    finally:
        os.unlink(path)


def report(tag: str, r: dict) -> None:
    print("CHANEST %s: %s%d Symbole=%d MER %.2f dB (Schranke ohne gem. Phase %.2f dB, fest %.2f dB) "
          "|H-1| gegen wahren Kanal: RMS %.4f, Zeitmittel je Träger max %.4f, max %.4f CSI-Median %.3f aBoost=%s CPU %.2f ms/s"
          % (tag, r["acq"]["mode"], r["acq"]["so"], r["n"], r["mer"], r["merBound"], r["merFixed"], r["hrms"], r["hbias"], r["hdevG"],
             r["csiMedian"], r["aBoost"], r["cpuMs"] / r["audioS"]))


def fft_window(mode: str, t: float):
    """FFT-Fenster eines Symbols (12-kHz-Index) aus dem Schutzlückenbeginn t (Vorverlegung 3/8 Tg wie drm-track)."""
    a = t + TG[mode] - 3 / 8 * TG[mode]
    return a, a + TU[mode]


def overlap(a0, a1, b0, b1) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


@pytest.fixture(scope="module")
def sig_b() -> bytes:
    return tx("B", 1)


@pytest.mark.parametrize("mode,so", [("B", 1), ("A", 0), ("E", 1)])
def test_ideal(mode, so):
    r = ce(tx(mode, so))
    report("ideal", r)
    y = {"A": 5, "B": 3, "E": 4}[mode]
    assert r["acq"] and (r["acq"]["mode"], r["acq"]["so"]) == (mode, so)
    assert r["delay"] == y and r["nulls"] == y          # Verzögerung y Symbole
    assert r["ordered"]                                  # Ausgabe in Eingangsreihenfolge, lückenlos
    assert r["flushed"] == y and r["lastOut"] == r["lastIn"]     # flush() liefert die letzten y Symbole
    # |H − 1| nach Normierung auf den wahren Kanal: RMS über alle Zellen und Zeitmittel je Träger (das Maximum über
    # alle Zellen folgt dem Rauschen der Empfangskette, etwa -43 dB, und wird nur ausgegeben)
    assert r["hrms"] < 0.01
    assert r["hbias"] < 0.01
    assert r["mer"] >= 30


def test_awgn_20db(sig_b):
    r = ce(awgn(sig_b, 20, 3))
    report("awgn20", r)
    assert r["mer"] >= 18


def test_filter_channel(sig_b):
    r = ce(sig_b, pre="p = bandpass(p, 300, 3000, -12);")
    report("Bandpass 300-3000 -12 dB", r)
    assert r["mer"] >= 25


def test_opus_sstv(sig_b):
    r = ce(drm_js.opus(sig_b, "sstv"))
    report("opus sstv", r)
    assert r["mer"] >= 12


def test_opus_voice(sig_b):
    r = ce(drm_js.opus(sig_b, "voice"))
    report("opus voice", r)
    if r["mer"] < 12:
        pytest.xfail("nur Messung: Sprachprofil, MER %.2f dB" % r["mer"])


def _hit_rows(r: dict, mode: str, spans, frac: float = 0.5) -> tuple:
    """Symbole, deren FFT-Fenster zu mindestens frac in einem der Bereiche (12-kHz-Index) liegt, und die
    ganz unberührten (kein Bereich näher als ein Symbol)."""
    hit, clean = [], []
    for row in r["rows"]:
        w0, w1 = fft_window(mode, row[2])
        ov = sum(overlap(w0, w1, a, b) for a, b in spans)
        near = any(overlap(row[2] - TS[mode], row[2] + 2 * TS[mode], a, b) > 0 for a, b in spans)
        if ov >= frac * TU[mode]:
            hit.append(row)
        elif not near:
            clean.append(row)
    return hit, clean


def test_csi_marks_loss_zeros(sig_b):
    at = 15.0
    r = ce(drm_js.gap(sig_b, at, 0.02))
    report("20 ms Nullen", r)
    a = at * 12000 + RX_DELAY
    hit, clean = _hit_rows(r, "B", [(a, a + 0.02 * 12000)], 0.2)
    med = r["csiMedian"]
    print("  getroffen (Symbol, CSI-Maximum der MSC-Zellen):", [(h[0], h[1], round(h[7], 4)) for h in hit],
          "Median", round(med, 3))
    assert hit
    assert all(h[7] < 0.1 * med for h in hit)            # jede MSC-Zelle des getroffenen Symbols
    assert sum(c[5] < 0.1 * med for c in clean) == 0


def _plc_spans(n16: int, loss: float, seed: int):
    """Lage der PLC-Pakete (20 ms) wie sstv_js.through_opus, als 12-kHz-Indexbereiche des Empfangssignals."""
    rnd = random.Random(seed)
    spans = []
    for i in range(n16 // 320):
        if rnd.random() < loss:
            spans.append((i * 320 * 0.75 + RX_DELAY, (i + 1) * 320 * 0.75 + RX_DELAY))
    return spans


@pytest.mark.parametrize("seed", [4, 9])
def test_csi_marks_loss_plc(sig_b, seed):
    loss = 0.05
    r = ce(drm_js.opus(sig_b, "sstv", loss, seed))
    report("opus sstv %d %% PLC" % round(loss * 100), r)
    hit, clean = _hit_rows(r, "B", _plc_spans(len(sig_b) // 2, loss, seed))
    med = r["csiMedian"]
    marked = [h for h in hit if h[7] < 0.1 * med]       # Maximum über die MSC-Zellen des Symbols
    false = [c for c in clean if c[5] < 0.1 * med]
    print("  PLC-Symbole %d, davon alle MSC-Zellen CSI < 0,1·Median: %d; unberührte %d, davon im Mittel markiert %d"
          % (len(hit), len(marked), len(clean), len(false)))
    print("  nicht markiert:", [(h[0], h[1], round(h[7], 3)) for h in hit if h[7] >= 0.1 * med])
    assert len(hit) >= 10
    assert len(marked) == len(hit)
    assert len(false) <= 0.01 * len(clean)


@pytest.mark.parametrize("boost", [4, 6])
def test_a_boost_variants(boost):
    v = {"aBoost": boost}
    r = ce(tx("A", 0, variant=v), variant=v)
    report("A0 aBoost %d" % boost, r)
    assert r["aBoost"] == boost
    assert r["mer"] >= 30


BOOST_SEEDS = [(23, 31), (41, 43), (59, 61), (71, 73), (83, 89), (97, 101)]


@pytest.mark.parametrize("boost", [4, 6])
def test_a_boost_awgn0(boost):
    """AWGN 0 dB, 8 s, 6 Seeds je Variante: Randpilot immer richtig erkannt."""
    v, got = {"aBoost": boost}, []
    for txs, chs in BOOST_SEEDS:
        r = ce(awgn(tx("A", 0, 20, txs, variant=v), 0, chs), 20, txs, variant=v)
        got.append(r["aBoost"])
    print("aBoost %d bei AWGN 0 dB:" % boost, got)
    assert got == [boost] * len(BOOST_SEEDS)


@pytest.mark.parametrize("boost", [4, 6])
@pytest.mark.parametrize("lo", [800, 300])
def test_a_boost_tilt(boost, lo):
    """Neigung durch Hochpass (2-polig) bei 800 bzw. 300 Hz: Bezug 2/10 symmetrisch um Träger 6."""
    v = {"aBoost": boost}
    r = ce(tx("A", 0, 20, 29, variant=v), 20, 29, variant=v, pre="p = bandpass(p, %d, 3000, 0);" % lo)
    report("A0 aBoost %d, Hochpass %d Hz" % (boost, lo), r)
    assert r["aBoost"] == boost


def test_flush_and_guard():
    """flush() gibt die letzten y Symbole aus; Lücken, Wiederholungen und push nach flush werfen."""
    r = run_drm("""
const T = FMNW_DRM_TABLES, map = T.buildCellMap('B', 1), C = FMNW_DRM_CHANEST.ChannelEstimator;
const sym = (n) => { const b = new Float32Array(2 * map.nCar);
  for (let i = 0; i < map.nCar; i++) { const c = (n % map.nSym) * map.nCar + i;
    if (map.type[c] === T.CELL.MSC || map.type[c] === T.CELL.FAC) { b[2 * i] = 0.7; b[2 * i + 1] = 0.7; }
    else { b[2 * i] = map.pilot[2 * c]; b[2 * i + 1] = map.pilot[2 * c + 1]; } }
  return { frame: Math.floor(n / map.nSym), sym: n % map.nSym, bins: b, t: n * 320 }; };
const thrown = (f) => { try { f(); return false; } catch (e) { return true; } };
const a = new C(map), outs = [];
for (let n = 0; n < 20; n++) { const e = a.push(sym(n)); if (e) outs.push(e.frame * map.nSym + e.sym); }
const fl = a.flush().map((e) => e.frame * map.nSym + e.sym);
const b = new C(map); b.push(sym(0)); b.push(sym(1));
const c = new C(map); c.push(sym(0));
out({ outs: outs, fl: fl, again: a.flush().length, afterFlush: thrown(() => a.push(sym(20))),
      repeat: thrown(() => b.push(sym(1))), gap: thrown(() => c.push(sym(2))), back: thrown(() => b.push(sym(0))),
      empty: new C(map).flush().length });
""")
    assert r["outs"] == list(range(17)) and r["fl"] == [17, 18, 19]
    assert r["again"] == 0 and r["empty"] == 0
    assert r["afterFlush"] and r["repeat"] and r["gap"] and r["back"]


def test_csi_for_demapper(sig_b):
    """CSI ist |H|²/σ² auf Median 1: Median nahe 1, snrDb passt zur gemessenen MER (AWGN 10 dB)."""
    r = ce(awgn(sig_b, 10, 5))
    report("awgn10", r)
    snr = sorted(row[6] for row in r["rows"])[len(r["rows"]) // 2]
    print("  snrDb Median %.2f dB, MER %.2f dB" % (snr, r["mer"]))
    assert 0.7 < r["csiMedian"] < 1.4
    assert abs(snr - r["mer"]) < 3

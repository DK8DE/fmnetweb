"""Faltungscode, Punktierung und Soft-Viterbi (drm-conv)."""
from __future__ import annotations

import pytest

from tests.drm_js import run_drm

PRELUDE = """
const T = FMNW_DRM_TABLES, C = FMNW_DRM_CONV;
let seed = 987654321;
const u01 = () => { seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0; return (seed + 0.5) / 4294967296; };
const gauss = () => Math.sqrt(-2 * Math.log(u01())) * Math.cos(2 * Math.PI * u01());
const randBits = (n) => { const b = new Uint8Array(n); for (let i = 0; i < n; i++) b[i] = u01() < 0.5 ? 0 : 1; return b; };
const sum = (a) => { let s = 0; for (let i = 0; i < a.length; i++) s += a[i]; return s; };
const pop = (v) => (v & 1) + ((v >> 1) & 1) + ((v >> 2) & 1) + ((v >> 3) & 1);
"""

# Aus TableMLC.h (iPuncturingPatterns, iPunctPatTailbits) von Hand übernommen; Maske: Bit j = Ausgang B_j.
# 1111=15, 0111=7, 0011=3, 0001=1, 0101=5
PUNCT_REF = [
    [15], [15, 7, 7], [7], [7, 7, 7, 3], [3], [3, 5, 3, 1], [3, 1, 3], [3, 1],
    [3, 1, 1, 3, 1, 1, 3, 1], [3, 1, 1], [3, 1, 1, 1], [3, 1, 1, 1, 1, 1, 1], [3, 1, 1, 1, 1, 1, 1, 1],
]
TAIL_REF = [
    [3, 3, 3, 3, 3, 3], [7, 3, 3, 3, 3, 3], [7, 3, 3, 7, 3, 3], [7, 7, 3, 7, 3, 3],
    [7, 7, 3, 7, 7, 3], [7, 7, 7, 7, 7, 3], [7, 7, 7, 7, 7, 7], [15, 7, 7, 7, 7, 7],
    [15, 7, 7, 15, 7, 7], [15, 15, 7, 15, 7, 7], [15, 15, 7, 15, 7, 15], [15, 15, 15, 15, 7, 15],
]
RATES_REF = [(1, 4), (3, 10), (1, 3), (4, 11), (1, 2), (4, 7), (3, 5), (2, 3), (8, 11), (3, 4),
             (4, 5), (7, 8), (8, 9)]


def test_punct_content_pinned():
    r = run_drm(PRELUDE + "out({ p: T.PUNCT, t: T.PUNCT_TAIL, r: T.RATES });")
    assert r["p"] == PUNCT_REF
    assert r["t"] == TAIL_REF
    assert [tuple(x) for x in r["r"]] == RATES_REF


def test_punct_structure():
    for i, (rx, ry) in enumerate(RATES_REF):
        assert len(PUNCT_REF[i]) == rx
        assert sum(bin(m).count("1") for m in PUNCT_REF[i]) == ry
    # Tail-Muster i überträgt 12 + i Bit (i = (2N-12) mod RY)
    for i, row in enumerate(TAIL_REF):
        assert len(row) == 6
        assert sum(bin(m).count("1") for m in row) == 12 + i
    r = run_drm(PRELUDE + "out({ p: T.PUNCT, t: T.PUNCT_TAIL });")
    for i, (rx, ry) in enumerate(RATES_REF):
        assert len(r["p"][i]) == rx
        assert sum(bin(m).count("1") for m in r["p"][i]) == ry
    for i, row in enumerate(r["t"]):
        assert sum(bin(m).count("1") for m in row) == 12 + i


def test_generators():
    r = run_drm(PRELUDE + """
    const bits = new Uint8Array([1, 0, 0, 0, 0, 0, 0]);
    const p = C.makePuncture(0, 7, 4 * 13);
    const y = C.convEncode(bits, p);
    const g = [[], [], [], []];
    for (let i = 0; i < 7; i++) for (let j = 0; j < 4; j++) g[j].push(y[4 * i + j]);
    out({ g: g, n: y.length });
    """)
    bits = lambda octal: [int(c) for c in format(octal, "07b")]
    assert r["n"] == 52
    assert r["g"] == [bits(0o133), bits(0o171), bits(0o145), bits(0o133)]


def test_punctured_rates_derived():
    r = run_drm(PRELUDE + """
    const res = [];
    for (let ri = 0; ri < 13; ri++) {
      const rx = T.PUNCT[ri].length;
      let tx = 0; for (const m of T.PUNCT[ri]) tx += pop(m);
      res.push([rx, tx]);
    }
    out(res);
    """)
    assert [tuple(x) for x in r] == RATES_REF


def test_fac_length():
    r = run_drm(PRELUDE + """
    const p = C.makePuncture(6, 48, 90);
    const y = C.convEncode(randBits(48), p);
    out({ s: sum(p.mask), n: p.mask.length, y: y.length });
    """)
    assert r == {"s": 90, "n": 216, "y": 90}


def test_level_lengths():
    r = run_drm(PRELUDE + """
    let n = 0, bad = [];
    for (const mode of ['A', 'B', 'E']) for (const so of [0, 1]) {
      const nMux = T.buildCellMap(mode, so).nMsc;
      for (const qam of [4, 16, 64]) for (const prot of [0, 1]) for (const ri of T.MLC_RATES[qam][prot]) {
        const nInfo = T.bitsPerLevel(nMux, ri), nCoded = 2 * nMux;
        const p = C.makePuncture(ri, nInfo, nCoded);
        n++;
        if (p.nCoded !== nCoded || sum(p.mask) !== nCoded || p.mask.length !== 4 * (nInfo + 6)) bad.push([mode, so, qam, prot, ri]);
      }
    }
    out({ n: n, bad: bad });
    """)
    assert r["n"] > 50
    assert r["bad"] == []


def test_noiseless_all_rates():
    r = run_drm(PRELUDE + """
    const res = [];
    for (let ri = 0; ri < 13; ri++) {
      const [rx, ry] = T.RATES[ri];
      // Länge so, dass die Tail-Regel gilt: nCoded = ry*k + 12 + idx
      const nInfo = rx * Math.ceil(1000 / rx);
      const nCoded = nInfo * ry / rx + 12 + (ri % ry);
      const p = C.makePuncture(ri, nInfo, nCoded);
      const bits = randBits(nInfo);
      const y = C.convEncode(bits, p);
      const llr = new Float32Array(y.length);
      for (let i = 0; i < y.length; i++) llr[i] = y[i] ? -4 : 4;
      const d = C.viterbiDecode(llr, p);
      let e = 0; for (let i = 0; i < nInfo; i++) e += d[i] !== bits[i];
      res.push([ri, e, d.length === nInfo]);
    }
    out(res);
    """)
    assert all(e == 0 and ok for _, e, ok in r), r


def test_awgn_r12():
    r = run_drm(PRELUDE + """
    const nInfo = 20000, ebn0 = Math.pow(10, 0.4), R = 0.5;
    const sigma2 = 1 / (2 * R * ebn0), sigma = Math.sqrt(sigma2);
    const nCoded = nInfo * 2 + 12;
    const p = C.makePuncture(4, nInfo, nCoded);
    const bits = randBits(nInfo);
    const y = C.convEncode(bits, p);
    const llr = new Float32Array(y.length);
    for (let i = 0; i < y.length; i++) llr[i] = 2 * ((y[i] ? -1 : 1) + sigma * gauss()) / sigma2;
    const d = C.viterbiDecode(llr, p);
    let e = 0; for (let i = 0; i < nInfo; i++) e += d[i] !== bits[i];
    out({ ber: e / nInfo });
    """)
    print("BER R1/2 bei 4 dB Eb/N0: %.2e" % r["ber"])
    assert r["ber"] < 1e-3


def test_erasures():
    r = run_drm(PRELUDE + """
    const nInfo = 1500, nCoded = nInfo * 3 + 12 + 2;
    const p = C.makePuncture(2, nInfo, nCoded);
    const bits = randBits(nInfo);
    const y = C.convEncode(bits, p);
    const llr = new Float32Array(y.length);
    for (let i = 0; i < y.length; i++) llr[i] = u01() < 0.05 ? 0 : (y[i] ? -4 : 4);
    const d = C.viterbiDecode(llr, p);
    let e = 0; for (let i = 0; i < nInfo; i++) e += d[i] !== bits[i];
    out({ e: e });
    """)
    assert r["e"] == 0


def test_speed():
    r = run_drm(PRELUDE + """
    const nInfo = 100000, p = C.makePuncture(0, nInfo, 4 * (nInfo + 6));
    const bits = randBits(nInfo), y = C.convEncode(bits, p);
    const llr = new Float32Array(y.length);
    for (let i = 0; i < y.length; i++) llr[i] = y[i] ? -4 : 4;
    C.viterbiDecode(llr, p);
    const t0 = process.hrtime.bigint();
    const d = C.viterbiDecode(llr, p);
    const dt = Number(process.hrtime.bigint() - t0) / 1e9;
    out({ bps: nInfo / dt, ok: d[0] === bits[0] });
    """)
    print("Viterbi: %.0f Bit/s (64 Zustände)" % r["bps"])
    assert r["ok"] and r["bps"] > 50000

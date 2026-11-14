"""MLC-Encoder und Multistage-Decoder für 4/16/64-QAM (drm-mlc)."""
from __future__ import annotations

import pytest

from tests.drm_js import run_drm

PRELUDE = """
const T = FMNW_DRM_TABLES, M = FMNW_DRM_MLC, C = FMNW_DRM_CONV, IL = FMNW_DRM_IL, CRC = FMNW_DRM_CRC;
let seed = 777001;
const u01 = () => { seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0; return (seed + 0.5) / 4294967296; };
const gauss = () => Math.sqrt(-2 * Math.log(u01())) * Math.cos(2 * Math.PI * u01());
const randBytes = (n) => { const b = new Uint8Array(n); for (let i = 0; i < n; i++) b[i] = (u01() * 256) | 0; return b; };
const same = (a, b) => { if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i++) if (a[i] !== b[i]) return false; return true; };
const bitErr = (a, b) => { let e = 0; for (let i = 0; i < a.length; i++) { let x = a[i] ^ b[i];
  while (x) { e += x & 1; x >>= 1; } } return e; };
// Es/N0 in dB bei mittlerer Zellenergie 1
const noisy = (cells, snrDb) => { const s = Math.sqrt(1 / (2 * Math.pow(10, snrDb / 10)));
  const o = new Float32Array(cells.length); for (let i = 0; i < o.length; i++) o[i] = cells[i] + s * gauss(); return o; };
const ones = (n) => new Float32Array(n).fill(1);
const MODES = [['A', 0], ['A', 1], ['B', 0], ['B', 1], ['E', 0], ['E', 1]];
const QP = [[4, 0], [4, 1], [16, 0], [16, 1], [64, 0], [64, 1]];
const prof = (mode, so, qam, prot) => ({ mode: mode, so: so, qam: qam, prot: prot, longIl: true });
"""

# Ref. §1.7, Nutzbytes je Rahmen: [4-QAM, 16 High, 16 Low, 64 High, 64 Low]
REF_BYTES = {
    "A0": [96, 160, 200, 240, 288], "A1": [104, 174, 218, 261, 313],
    "B0": [67, 112, 140, 168, 201], "B1": [78, 130, 163, 196, 235],
    "E0": [49, 83, 103, 124, 149], "E1": [54, 90, 113, 135, 163],
}


def test_config_bytes():
    r = run_drm(PRELUDE + """
const res = {};
for (const [mode, so] of MODES) {
  const nMux = T.buildCellMap(mode, so).nMsc, row = [];
  for (const [qam, prot] of QP) {
    const p = prof(mode, so, qam, prot), cfg = M.mscConfig(p);
    const t0 = { 4: [21], 16: [13, 21], 64: [0, 13, 21] }[qam];
    let ok = cfg.bytes === T.frameBytes(p) && cfg.nMux === nMux && cfg.qam === qam &&
             cfg.levels.length === t0.length;
    let sumM = 0;
    cfg.levels.forEach((lv, j) => {
      const r = T.MLC_RATES[qam][prot][j];
      ok = ok && lv.rateIdx === r && lv.M === T.bitsPerLevel(nMux, r) &&
           lv.punct.nInfo === lv.M && lv.punct.nCoded === 2 * nMux;
      if (t0[j] === 0) ok = ok && lv.perm === null;
      else ok = ok && lv.perm instanceof Int32Array && same(lv.perm, IL.blockPerm(2 * nMux, t0[j]));
      sumM += lv.M;
    });
    ok = ok && cfg.bytes === Math.floor(sumM / 8);
    row.push({ ok: ok, bytes: cfg.bytes, rates: cfg.levels.map((l) => l.rateIdx) });
  }
  res[mode + so] = row;
}
out(res);""")
    for key, row in r.items():
        assert all(c["ok"] for c in row), (key, row)
        # 4-QAM: Schutz 0 und 1 identisch
        assert row[0]["bytes"] == row[1]["bytes"] and row[0]["rates"] == row[1]["rates"], key
        assert [row[0]["bytes"]] + [c["bytes"] for c in row[2:]] == REF_BYTES[key], key


def test_encoder_chain():
    """Unabhängige Nachrechnung: Zellen zurück auf Ebenenbits, entschachteln, mit convEncode vergleichen."""
    r = run_drm(PRELUDE + """
const res = [];
for (const [qam, prot] of QP) {
  const cfg = M.mscConfig(prof('B', 1, qam, prot)), L = cfg.levels.length, n2 = 2 * cfg.nMux;
  const bytes = randBytes(cfg.bytes), cells = M.mlcEncode(bytes, cfg);
  let sumM = 0; for (const lv of cfg.levels) sumM += lv.M;
  const bits = new Uint8Array(sumM);
  for (let i = 0; i < 8 * cfg.bytes; i++) bits[i] = (bytes[i >> 3] >> (7 - (i & 7))) & 1;
  const d = CRC.disperse(bits);
  let ok = cells instanceof Float32Array && cells.length === n2, off = 0, energy = 0;
  const tab = T.QAM_MAP[qam];
  const idx = new Int32Array(n2);
  for (let k = 0; k < n2; k++) {
    const col = k & 1;   // gerade = I, ungerade = Q
    let f = -1; for (let v = 0; v < tab.length; v++) if (Math.abs(tab[v][col] - cells[k]) < 1e-6) f = v;
    if (f < 0) ok = false;
    idx[k] = f; energy += cells[k] * cells[k];
  }
  cfg.levels.forEach((lv, j) => {
    const coded = C.convEncode(d.subarray(off, off + lv.M), lv.punct); off += lv.M;
    for (let k = 0; k < n2; k++) {
      const b = (idx[k] >> (L - 1 - j)) & 1;   // Ebene 0 = höchstwertiges Indexbit
      if (b !== coded[lv.perm ? lv.perm[k] : k]) { ok = false; break; }
    }
  });
  res.push({ qam: qam, ok: ok, energy: energy / cfg.nMux });
}
out(res);""")
    for c in r:
        assert c["ok"], c
        assert 0.85 < c["energy"] < 1.15, c


def test_roundtrip_noiseless():
    r = run_drm(PRELUDE + """
let bad = [], n = 0;
for (const [mode, so] of MODES) for (const [qam, prot] of QP) {
  const cfg = M.mscConfig(prof(mode, so, qam, prot));
  for (let f = 0; f < 2; f++) {
    const bytes = randBytes(cfg.bytes), cells = M.mlcEncode(bytes, cfg);
    for (const it of [1, 2]) {
      const dec = M.msdDecode(cells, ones(cfg.nMux), cfg, it);
      n++;
      if (!(dec instanceof Uint8Array) || !same(dec, bytes)) bad.push([mode, so, qam, prot, it]);
    }
    if (!same(M.msdDecode(cells, ones(cfg.nMux), cfg), bytes)) bad.push([mode, so, qam, prot, 'default']);
  }
}
out({ bad: bad, n: n });""")
    assert r["n"] == 6 * 6 * 2 * 2
    assert r["bad"] == []


def _awgn(qam, prot, snr, frames, erase=0.0):
    return run_drm(PRELUDE + """
const cfg = M.mscConfig(prof('B', 1, __Q__, __P__)), nMux = cfg.nMux;
const res = { ok1: 0, ok2: 0, e1: 0, e2: 0, bits: 0 };
for (let f = 0; f < __F__; f++) {
  const bytes = randBytes(cfg.bytes), rx = noisy(M.mlcEncode(bytes, cfg), __S__), csi = ones(nMux);
  if (__E__ > 0) for (let i = 0; i < nMux; i++) if (u01() < __E__) {
    csi[i] = 0; rx[2 * i] = 3 * (u01() - 0.5); rx[2 * i + 1] = 3 * (u01() - 0.5); }
  const d1 = M.msdDecode(rx, csi, cfg, 1), d2 = M.msdDecode(rx, csi, cfg);
  if (same(d1, bytes)) res.ok1++;
  if (same(d2, bytes)) res.ok2++;
  res.e1 += bitErr(d1, bytes); res.e2 += bitErr(d2, bytes); res.bits += 8 * bytes.length;
}
out(res);""".replace("__Q__", str(qam)).replace("__P__", str(prot)).replace("__F__", str(frames))
                   .replace("__S__", str(snr)).replace("__E__", str(erase)), timeout=600)


@pytest.mark.parametrize("qam,prot,snr", [(4, 0, 6), (16, 0, 12), (64, 0, 18)])
def test_awgn_thresholds(qam, prot, snr):
    r = _awgn(qam, prot, snr, 100)
    print("B/2,5 %d-QAM Schutz %d bei %d dB: fehlerfrei 1 It. %d/100, 2 It. %d/100; Bitfehler %d / %d (BER %.2e / %.2e)"
          % (qam, prot, snr, r["ok1"], r["ok2"], r["e1"], r["e2"], r["e1"] / r["bits"], r["e2"] / r["bits"]))
    assert r["ok2"] >= 95


def test_iterations_not_worse():
    r = _awgn(64, 1, 20, 40)
    print("64-QAM Low bei 20 dB: Bitfehler 1 It. %d, 2 It. %d von %d; fehlerfrei %d / %d von 40"
          % (r["e1"], r["e2"], r["bits"], r["ok1"], r["ok2"]))
    assert r["e2"] <= r["e1"]


def test_iterations_help_near_threshold():
    """Zusatz: nahe der Schwelle (16-QAM High, 7,5 dB) bringt die zweite Iteration deutlich weniger Fehler."""
    r = _awgn(16, 0, 7.5, 40)
    print("16-QAM High bei 7,5 dB: Bitfehler 1 It. %d, 2 It. %d; fehlerfrei %d / %d von 40"
          % (r["e1"], r["e2"], r["ok1"], r["ok2"]))
    assert r["e2"] * 2 < r["e1"] and r["ok2"] > r["ok1"]


def test_csi_erasures():
    r = _awgn(16, 0, 15, 100, erase=0.03)
    print("16-QAM High bei 15 dB, 3 %% Zellen gelöscht: fehlerfrei 1 It. %d/100, 2 It. %d/100"
          % (r["ok1"], r["ok2"]))
    assert r["ok2"] >= 95


def test_speed():
    """Decoderzeit je Rahmen im ungünstigsten Profil A/2,5/64-QAM (Low und High), Standard-Iterationen."""
    r = run_drm(PRELUDE + """
const res = {};
for (const prot of [1, 0]) {
  const cfg = M.mscConfig(prof('A', 1, 64, prot)), N = 20;
  const frames = [];
  for (let f = 0; f < N; f++) {
    const b = randBytes(cfg.bytes);
    frames.push({ b: b, rx: noisy(M.mlcEncode(b, cfg), prot ? 16 : 14) });
  }
  const csi = ones(cfg.nMux);
  M.msdDecode(frames[0].rx, csi, cfg); M.msdDecode(frames[1].rx, csi, cfg, 1);   // Aufwärmen
  let t0 = process.hrtime.bigint(), ok = 0;
  for (const fr of frames) if (same(M.msdDecode(fr.rx, csi, cfg), fr.b)) ok++;
  const ms2 = Number(process.hrtime.bigint() - t0) / 1e6 / N;
  t0 = process.hrtime.bigint();
  for (const fr of frames) M.msdDecode(fr.rx, csi, cfg, 1);
  const ms1 = Number(process.hrtime.bigint() - t0) / 1e6 / N;
  t0 = process.hrtime.bigint();
  for (const fr of frames) M.mlcEncode(fr.b, cfg);
  const msE = Number(process.hrtime.bigint() - t0) / 1e6 / N;
  // Ungünstigster Fall: weit unter der Schwelle ändern sich alle Ebenen, keine wird übersprungen
  const bad = frames.map((fr) => noisy(M.mlcEncode(fr.b, cfg), 8));
  t0 = process.hrtime.bigint();
  for (const rx of bad) M.msdDecode(rx, csi, cfg);
  const msW = Number(process.hrtime.bigint() - t0) / 1e6 / N;
  res[prot ? 'low' : 'high'] = { ms2: ms2, ms1: ms1, msE: msE, msW: msW, ok: ok, n: N };
}
out(res);""")
    for k, v in r.items():
        print("A/2,5/64-QAM %s: Decoder %.1f ms/Rahmen (2 It.), %.1f ms (1 It.), %.1f ms (2 It., 8 dB), "
              "Encoder %.2f ms; fehlerfrei %d/%d"
              % (k, v["ms2"], v["ms1"], v["msW"], v["msE"], v["ok"], v["n"]))
        assert v["ms2"] < 100 and v["msW"] < 100, v   # Budget im Worker: 400 ms je Rahmen für die ganze Kette

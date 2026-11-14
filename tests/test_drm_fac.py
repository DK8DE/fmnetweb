"""Bit- und Zellinterleaver und FAC mit Rufzeichen (drm-interleave, drm-fac)."""
from __future__ import annotations

import pytest

from tests.drm_js import run_drm

PRELUDE = """
const T = FMNW_DRM_TABLES, IL = FMNW_DRM_IL, F = FMNW_DRM_FAC, C = FMNW_DRM_CONV, CRC = FMNW_DRM_CRC;
let seed = 424242;
const u01 = () => { seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0; return (seed + 0.5) / 4294967296; };
const gauss = () => Math.sqrt(-2 * Math.log(u01())) * Math.cos(2 * Math.PI * u01());
const isPerm = (p, n) => { if (p.length !== n) return false; const s = new Uint8Array(n);
  for (const v of p) { if (v < 0 || v >= n || s[v]) return false; s[v] = 1; } return true; };
const SIGMA_6DB = Math.sqrt(1 / (2 * Math.pow(10, 0.6)));   // Es/N0 = 6 dB bei Zellenergie 1
"""


def test_block_perm_values():
    r = run_drm(PRELUDE + """
const res = { head: Array.from(IL.blockPerm(90, 21).subarray(0, 4)), perm: true, sizes: [] };
for (const mode of ['A', 'B', 'E']) for (const so of [0, 1]) {
  const nMux = T.buildCellMap(mode, so).nMsc;
  for (const n of [nMux, 2 * nMux, 90]) for (const t0 of [5, 13, 21]) {
    if (!isPerm(IL.blockPerm(n, t0), n)) res.perm = false;
  }
  res.sizes.push(nMux);
}
out(res);""")
    assert r["head"] == [0, 31, 42, 17]
    assert r["perm"] is True
    assert len(r["sizes"]) == 6


@pytest.mark.parametrize("long", [True, False])
def test_cell_interleaver_roundtrip(long):
    r = run_drm(PRELUDE + """
const nMux = T.buildCellMap('B', 1).nMsc, LONG = __LONG__, N = 12;
const ti = new IL.CellInterleaver(nMux, LONG), di = new IL.CellDeinterleaver(nMux, LONG);
const frames = [], res = { firstReady: -1, bad: 0, scrambled: false, ready: 0 };
for (let n = 0; n < N; n++) {
  const f = new Float32Array(2 * nMux);
  for (let i = 0; i < f.length; i++) f[i] = u01() - 0.5;
  frames.push(f);
  const e = ti.push(f);
  if (e.length !== f.length) res.bad++;
  for (let i = 0; i < f.length; i++) if (e[i] !== f[i]) { res.scrambled = true; break; }
  const o = di.push(e, new Float32Array(nMux).fill(1));
  if (o.ready) {
    res.ready++;
    if (res.firstReady < 0) res.firstReady = n;
    const m = n - (LONG ? 4 : 0);
    for (let i = 0; i < f.length; i++) if (o.cells[i] !== frames[m][i]) { res.bad++; break; }
  }
}
out(res);""".replace("__LONG__", "true" if long else "false"))
    assert r["firstReady"] == (4 if long else 0)
    assert r["ready"] == (8 if long else 12)
    assert r["bad"] == 0
    assert r["scrambled"] is True


def test_cell_deinterleaver_csi_follows_cells():
    r = run_drm(PRELUDE + """
const nMux = 200, ti = new IL.CellInterleaver(nMux, true), di = new IL.CellDeinterleaver(nMux, true);
// Zelle i trägt Zellnummer und Rahmennummer; die Zuverlässigkeit wird aus den verschachtelten Zellen
// abgeleitet und muss mit den Zellen entschachtelt werden
let bad = 0, ready = 0;
for (let n = 0; n < 10; n++) {
  const f = new Float32Array(2 * nMux), csi = new Float32Array(nMux);
  for (let i = 0; i < nMux; i++) { f[2 * i] = i; f[2 * i + 1] = n; }
  const e = ti.push(f);
  for (let i = 0; i < nMux; i++) csi[i] = e[2 * i + 1] + 1;
  const o = di.push(e, csi);
  if (o.ready) { ready++; for (let i = 0; i < nMux; i++) {
    if (o.cells[2 * i] !== i || o.cells[2 * i + 1] !== n - 4) bad++;
    if (o.csi[i] !== (n - 4) + 1) bad++;
  } }
}
out({ bad: bad, ready: ready });""")
    assert r["bad"] == 0
    assert r["ready"] == 6


def test_fac_bits():
    r = run_drm(PRELUDE + """
const res = {};
const base = { so: 1, longIl: true, qam: 16, prot: 0, callsign: 'DL1ABCD-12' };
res.ids = [0, 1, 2].map((id) => { const b = F.encodeFac(Object.assign({ frameId: id }, base)); return [b[0], b[1]]; });
const bits = (o) => Array.from(F.encodeFac(Object.assign({ frameId: 0 }, base, o)));
res.so = [bits({ so: 0 })[2], bits({ so: 1 })[2]];
res.il = [bits({ longIl: true })[3], bits({ longIl: false })[3]];
res.prot = [bits({ prot: 0 })[5], bits({ prot: 1 })[5]];
res.fixed = bits({}).slice(6, 9);
res.qam = [64, 16, 4].map((q) => { const b = bits({ qam: q }); return [b[4], b[9]]; });
res.len = bits({}).length;
const chars = (id, cs) => { const b = Array.from(F.encodeFac({ frameId: id, so: 0, longIl: true, qam: 4, prot: 0, callsign: cs }));
  const o = []; for (let c = 0; c < 3; c++) { let v = 0; for (let k = 0; k < 7; k++) v = v * 2 + b[10 + 7 * c + k]; o.push(v); }
  return { chars: o, zero: b.slice(31, 40) }; };
res.c0 = chars(0, 'DL1ABCD-12'); res.c1 = chars(1, 'DL1ABCD-12'); res.c2 = chars(2, 'DL1ABCD-12');
res.short = chars(1, 'df6ax');   // Zeichen 3..5 = 'A', 'X', Auffüllung
out(res);""")
    assert r["len"] == 48
    assert r["ids"] == [[1, 1], [0, 1], [1, 0]]
    assert r["so"] == [0, 1]
    assert r["il"] == [0, 1]
    assert r["prot"] == [0, 1]
    assert r["fixed"] == [1, 0, 0]
    assert r["qam"] == [[0, 0], [1, 0], [1, 1]]
    ords = lambda s: [ord(c) for c in s]
    assert r["c0"]["chars"] == ords("DL1")
    assert r["c1"]["chars"] == ords("ABC")
    assert r["c2"]["chars"] == ords("D-1")
    assert r["c0"]["zero"] == [0] * 9
    assert r["short"]["chars"] == [ord("A"), ord("X"), 0]


def test_fac_crc():
    r = run_drm(PRELUDE + """
const bits = F.encodeFac({ frameId: 1, so: 1, longIl: false, qam: 16, prot: 1, callsign: 'DF6AX' });
const flipped = [];
for (let k = 0; k < 48; k++) { const b = Uint8Array.from(bits); b[k] ^= 1; flipped.push(F.checkFacBits(b)); }
out({ ok: F.checkFacBits(bits), flipped: flipped });""")
    assert r["ok"] is True
    assert r["flipped"] == [False] * 48


def test_fac_cells_roundtrip():
    r = run_drm(PRELUDE + """
let n = 0; const bad = [];
const csi = new Float32Array(45).fill(1);
for (const so of [0, 1]) for (const longIl of [true, false]) for (const qam of [4, 16, 64]) for (const prot of [0, 1])
for (const frameId of [0, 1, 2]) {
  const x = { frameId: frameId, so: so, longIl: longIl, qam: qam, prot: prot, callsign: 'DF6AX' };
  const cells = F.facToCells(F.encodeFac(x));
  const d = F.decodeFac(cells, csi);
  n++;
  const want = 'DF6AX\\0\\0\\0\\0'.slice(3 * frameId, 3 * frameId + 3);
  if (cells.length !== 90 || !d.crcOk || d.frameId !== frameId || d.so !== so || d.longIl !== longIl ||
      d.qam !== qam || d.prot !== prot || d.chars !== want) bad.push(JSON.stringify([x, d]));
}
out({ n: n, bad: bad.slice(0, 3) });""")
    assert r["n"] == 2 * 2 * 3 * 2 * 3
    assert r["bad"] == []


def test_fac_full_chain_roundtrip():
    """Bits -> CRC-8 -> Verwürfelung -> Faltungscode R 3/5 -> Bitinterleaver -> 4-QAM auf 45 Zellen
    -> (ohne und mit Rauschen) -> Demapper -> Entschachteln -> Viterbi -> CRC. Die Sendekette wird hier
    aus den Einzelbausteinen nachgebaut und muss facToCells entsprechen."""
    r = run_drm(PRELUDE + """
const P = C.makePuncture(6, 48, 90);
const perm = IL.blockPerm(90, 21);
const q = T.QAM_MAP[4];
const facCells = T.buildCellMap('B', 1).fac;

// Sendeseite aus Bausteinen
function txCells(bits) {
  const sc = CRC.disperse(bits);
  const coded = C.convEncode(sc, P);
  const il = new Uint8Array(90); for (let i = 0; i < 90; i++) il[i] = coded[perm[i]];
  const cells = new Float32Array(90);
  for (let k = 0; k < 45; k++) { cells[2 * k] = q[il[2 * k]][0]; cells[2 * k + 1] = q[il[2 * k + 1]][1]; }
  return cells;
}
// Empfangsseite aus Bausteinen
function rxBits(cells, w) {
  const llr = new Float32Array(90);
  for (let k = 0; k < 45; k++) { llr[2 * k] = cells[2 * k] * w[k]; llr[2 * k + 1] = cells[2 * k + 1] * w[k]; }
  const de = new Float32Array(90); for (let i = 0; i < 90; i++) de[perm[i]] = llr[i];
  return CRC.disperse(C.viterbiDecode(de, P));
}
const field = (b, o, n) => { let v = 0; for (let i = 0; i < n; i++) v = v * 2 + b[o + i]; return v; };
const crcOf = (b) => CRC.crc8(b.slice(0, 40)) === field(b, 40, 8);

const res = { facCellsN: facCells.length, tailMask: true, tailSteps: null, tailPlain: null };
// Die letzten 6 Schritte des FAC nutzen das Hauptmuster (R 3/5, Index 6), kein Tail-Muster
const pat = T.PUNCT[6];
res.tailSteps = []; res.tailPlain = [];
for (let k = 0; k < 6; k++) {
  res.tailSteps.push(pat[(48 + k) % pat.length]);
  let m = 0; for (let j = 0; j < 4; j++) m |= P.mask[4 * (48 + k) + j] << j; res.tailPlain.push(m);
}

function run(sigma) {
  const asm = new F.CallsignAssembler(); let call = null, ok = true, same = true;
  for (let id = 0; id < 3; id++) {
    const x = { frameId: id, so: 1, longIl: true, qam: 4, prot: 0, callsign: 'DL1ABCD-12' };
    const bits = F.encodeFac(x);
    const cells = txCells(bits);
    const ref = F.facToCells(bits);
    for (let i = 0; i < 90; i++) if (Math.abs(ref[i] - cells[i]) > 1e-6) same = false;
    const rx = Float32Array.from(cells, (v) => v + sigma * gauss());
    const w = new Float32Array(45).fill(1);
    const b = rxBits(rx, w);
    const d = F.decodeFac(rx, w);
    const mine = crcOf(b);
    if (!mine || !d.crcOk) { ok = false; asm.push({ crcOk: false }); continue; }
    if (field(b, 0, 2) !== [3, 1, 2][id] || field(b, 2, 1) !== 1 || field(b, 3, 1) !== 0 ||
        d.frameId !== id || d.so !== 1 || d.longIl !== true || d.qam !== 4 || d.prot !== 0) ok = false;
    call = asm.push(d);
  }
  return { ok: ok, same: same, call: call };
}
res.noiseless = run(0);
res.noisy = [];
for (let k = 0; k < 100; k++) res.noisy.push(run(SIGMA_6DB));
res.noisyOk = res.noisy.filter((r) => r.ok && r.call === 'DL1ABCD-1').length;
res.noisySame = res.noisy.every((r) => r.same);
delete res.noisy;
out(res);""")
    assert r["facCellsN"] == 45
    assert r["tailPlain"] == r["tailSteps"]
    assert r["noiseless"] == {"ok": True, "same": True, "call": "DL1ABCD-1"}
    assert r["noisySame"] is True
    assert r["noisyOk"] >= 90


def test_fac_awgn():
    r = run_drm(PRELUDE + """
let ok = 0; const N = 300;
for (let k = 0; k < N; k++) {
  const x = { frameId: k % 3, so: 1, longIl: true, qam: 16, prot: 0, callsign: 'DF6AX' };
  const cells = F.facToCells(F.encodeFac(x));
  for (let i = 0; i < 90; i++) cells[i] += SIGMA_6DB * gauss();
  const d = F.decodeFac(cells, new Float32Array(45).fill(1));
  if (d.crcOk && d.frameId === x.frameId && d.qam === 16) ok++;
}
out({ ok: ok, n: N });""")
    assert r["ok"] >= 297   # >= 99 %


def test_callsign_assembly():
    r = run_drm(PRELUDE + """
const mk = (call, id, crcOk) => (crcOk === false ? { crcOk: false } : { crcOk: true, frameId: id, so: 1, longIl: true,
  qam: 4, prot: 0, chars: (call + '\\0\\0\\0\\0\\0\\0\\0\\0\\0').slice(3 * id, 3 * id + 3) });
const run = (call, seq) => { const a = new F.CallsignAssembler(); const o = [];
  for (const [id, ok] of seq) o.push(a.push(mk(F.normCallsign(call), id, ok))); return o; };
const res = {};
res.norm = [F.normCallsign('DL1ABCD-12'), F.normCallsign('df6ax'), F.normCallsign('ä1'), F.normCallsign('')];
res.long = run('DL1ABCD-12', [[0], [1], [2]]);
res.short = run('df6ax', [[0], [1], [2]]);
res.startMid = run('DF6AX', [[1], [2], [0], [1], [2]]);
res.crcBreak = run('DF6AX', [[0], [1, false], [2], [0], [1], [2]]);
res.noEarly = run('DF6AX', [[0], [1]]);
out(res);""")
    assert r["norm"] == ["DL1ABCD-1", "DF6AX", "?1", ""]
    assert r["long"] == [None, None, "DL1ABCD-1"]
    assert r["short"] == [None, None, "DF6AX"]
    assert r["startMid"] == [None, None, None, None, "DF6AX"]
    assert r["crcBreak"] == [None, None, None, None, None, "DF6AX"]
    assert r["noEarly"] == [None, None]

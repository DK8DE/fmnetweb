"""HamDRM-Tabellen und Zellkarte (drm-tables.js)."""
from __future__ import annotations

import math

import pytest

from tests.drm_js import run_drm

MODES = ["A", "B", "E"]
COMBOS = [(m, so) for m in MODES for so in (0, 1)]
FREQ = {"A": ([9, 27, 36], [205, 836, 215]), "B": ([8, 24, 32], [331, 651, 555]),
        "E": ([5, 15, 20], [788, 1014, 332])}
KRANGE = {"A": [[2, 54], [2, 58]], "B": [[1, 45], [1, 51]], "E": [[1, 29], [1, 31]]}
BOOST = {("A", 0): [2, 4, 50, 54], ("A", 1): [2, 6, 54, 58], ("B", 0): [1, 3, 43, 45],
         ("B", 1): [1, 3, 49, 51], ("E", 0): [1, 29], ("E", 1): [1, 31]}

# Ref. 1.7
BYTES = {
    ("A", 0): [96, 160, 200, 240, 288], ("A", 1): [104, 174, 218, 261, 313],
    ("B", 0): [67, 112, 140, 168, 201], ("B", 1): [78, 130, 163, 196, 235],
    ("E", 0): [49, 83, 103, 124, 149], ("E", 1): [54, 90, 113, 135, 163],
}
PROFILES = [(4, 0), (16, 0), (16, 1), (64, 0), (64, 1)]   # Reihenfolge wie BYTES


def test_constants():
    r = run_drm("const T = FMNW_DRM_TABLES; out([T.RATE, T.DC_HZ, T.FRAME_SAMPLES, T.MODES, T.KRANGE, T.CELL]);")
    assert r[0:3] == [12000, 350, 4800]
    assert r[3] == {"A": {"Tu": 288, "Tg": 32, "Ts": 320, "nSym": 15, "x": 4, "y": 5, "Q": 36},
                    "B": {"Tu": 256, "Tg": 64, "Ts": 320, "nSym": 15, "x": 2, "y": 3, "Q": 12},
                    "E": {"Tu": 160, "Tg": 80, "Ts": 240, "nSym": 20, "x": 1, "y": 4, "Q": 10}}
    assert r[4] == KRANGE
    assert r[5] == {"NONE": 0, "MSC": 1, "FAC": 2, "GAIN": 3, "TIME": 4, "FREQ": 5}


def test_tg_is_ts_minus_tu():
    r = run_drm("out(FMNW_DRM_TABLES.MODES);")
    for m in r.values():
        assert m["Tg"] == m["Ts"] - m["Tu"]


def test_msc_cells_per_frame():
    r = run_drm("const T = FMNW_DRM_TABLES; out([0,1].flatMap(so => ['A','B','E'].map(m => "
                "[m, so, T.buildCellMap(m, so).nMsc])));")
    got = {(m, so): n for m, so, n in r}
    assert got == {("A", 0): 647, ("A", 1): 704, ("B", 0): 455, ("B", 1): 530,
                   ("E", 0): 339, ("E", 1): 369}


def test_cellmap_shape():
    r = run_drm("""const T = FMNW_DRM_TABLES; const o = [];
      for (const m of ['A','B','E']) for (const so of [0,1]) { const c = T.buildCellMap(m, so);
        o.push([m, so, c.kmin, c.kmax, c.nCar, c.nSym, c.type.length, c.pilot.length, c.msc.length, c.nMsc,
          c.type instanceof Uint8Array, c.pilot instanceof Float32Array, c.msc instanceof Int32Array]); }
      out(o);""")
    for m, so, kmin, kmax, ncar, nsym, tl, pl, ml, nmsc, a, b, c in r:
        assert [kmin, kmax] == KRANGE[m][so]
        assert ncar == kmax - kmin + 1
        assert nsym == {"A": 15, "B": 15, "E": 20}[m]
        assert tl == nsym * ncar and pl == 2 * nsym * ncar
        assert ml == nmsc and a and b and c


@pytest.mark.parametrize("mode,so", COMBOS)
def test_fac_cells(mode, so):
    r = run_drm("""const T = FMNW_DRM_TABLES; const c = T.buildCellMap(%r, %d);
      const seen = new Set(); let dup = 0, bad = 0;
      for (const i of c.fac) { if (seen.has(i)) dup++; seen.add(i); if (c.type[i] !== T.CELL.FAC) bad++; }
      let nFac = 0; for (const t of c.type) if (t === T.CELL.FAC) nFac++;
      // MSC-Liste ebenfalls ohne Doppelte und nur MSC-Zellen
      const ms = new Set(); let mdup = 0, mbad = 0;
      for (const i of c.msc) { if (ms.has(i)) mdup++; ms.add(i); if (c.type[i] !== T.CELL.MSC) mbad++; }
      let nM = 0; for (const t of c.type) if (t === T.CELL.MSC) nM++;
      out([c.fac.length, dup, bad, nFac, mdup, mbad, nM, c.nMsc]);""" % (mode, so))
    assert r == [45, 0, 0, 45, 0, 0, r[7], r[7]]


@pytest.mark.parametrize("mode,so", COMBOS)
def test_transmit_order(mode, so):
    """fac und msc stehen in Sendereihenfolge: Symbol für Symbol, je Symbol aufsteigende Träger."""
    r = run_drm("""const c = FMNW_DRM_TABLES.buildCellMap(%r, %d);
      out([Array.from(c.fac), Array.from(c.msc)]);""" % (mode, so))
    for lst in r:
        assert lst == sorted(lst)


@pytest.mark.parametrize("mode", MODES)
def test_freq_pilots_audio(mode):
    ks, phases = FREQ[mode]
    r = run_drm("""const T = FMNW_DRM_TABLES; const o = [];
      for (const so of [0,1]) { const c = T.buildCellMap(%r, so); const Tu = T.MODES[%r].Tu;
        for (let s = 0; s < c.nSym; s++) { const f = [];
          for (let j = 0; j < c.nCar; j++) { const i = s * c.nCar + j;
            if (c.type[i] === T.CELL.FREQ) f.push([T.DC_HZ + (c.kmin + j) * T.RATE / Tu, c.kmin + j,
              Math.hypot(c.pilot[2*i], c.pilot[2*i+1])]); }
          o.push(f); } }
      out(o);""" % (mode, mode))
    for f in r:
        assert [round(x[0], 6) for x in f] == [725, 1475, 1850]
        assert [x[1] for x in f] == ks
        for x in f:
            assert x[2] == pytest.approx(math.sqrt(2), abs=1e-5)


@pytest.mark.parametrize("mode", MODES)
def test_freq_pilot_phases(mode):
    ks, phases = FREQ[mode]
    r = run_drm("""const T = FMNW_DRM_TABLES; const c = T.buildCellMap(%r, 1); const o = [];
      for (let s = 0; s < c.nSym; s++) { const f = [];
        for (let j = 0; j < c.nCar; j++) { const i = s * c.nCar + j;
          if (c.type[i] === T.CELL.FREQ) f.push(Math.round(Math.atan2(c.pilot[2*i+1], c.pilot[2*i]) / (2*Math.PI) * 1024 + 1024) %% 1024); }
        o.push(f); }
      out(o);""" % mode)
    for s, f in enumerate(r):
        exp = list(phases)
        if mode == "E" and s % 2 == 1:
            exp[0] = (exp[0] + 512) % 1024
            exp[1] = (exp[1] + 512) % 1024
        assert f == exp, (mode, s)


def test_freq_pilot_e_jump():
    r = run_drm("""const T = FMNW_DRM_TABLES;
      const ph = (c, s, n) => { let k = 0; for (let j = 0; j < c.nCar; j++) { const i = s * c.nCar + j;
        if (c.type[i] === T.CELL.FREQ) { if (k++ === n) return Math.round(Math.atan2(c.pilot[2*i+1], c.pilot[2*i]) / (2*Math.PI) * 1024 + 1024) % 1024; } } };
      const on = T.buildCellMap('E', 0, { eJump: true, bTimeLast: 944, aBoost: 4 });
      const off = T.buildCellMap('E', 0, { eJump: false, bTimeLast: 944, aBoost: 4 });
      out([[0,1,2].map(n => [ph(on,0,n), ph(on,1,n), ph(off,0,n), ph(off,1,n)])]);""")[0]
    # Symbol 0 unverändert; ungerade Symbole: erste zwei Piloten +512, der dritte nie
    assert r[0] == [788, 276, 788, 788]
    assert r[1] == [1014, 502, 1014, 1014]
    assert r[2] == [332, 332, 332, 332]


def test_time_refs():
    r = run_drm("""const T = FMNW_DRM_TABLES; const o = {};
      const deg = (c, i) => Math.round(Math.atan2(c.pilot[2*i+1], c.pilot[2*i]) / (2*Math.PI) * 1024 + 1024) % 1024;
      for (const m of ['A','B','E']) for (const so of [0,1]) { const c = T.buildCellMap(m, so); const ks = [], ph = [];
        for (let j = 0; j < c.nCar; j++) if (c.type[j] === T.CELL.TIME) { ks.push(c.kmin + j); ph.push(deg(c, j)); }
        o[m + so] = [ks, ph]; }
      const b950 = T.buildCellMap('B', 0, { eJump: true, bTimeLast: 950, aBoost: 4 });
      let last = -1; for (let j = 0; j < b950.nCar; j++) if (b950.type[j] === T.CELL.TIME) last = deg(b950, j);
      o.b950 = last; out(o);""")
    # Zeitzellen, die auf Frequenzpiloten fallen, zählen als Frequenzpiloten (Vorrang);
    # in Symbol 0 trifft das hier nie zu, also bleiben 16/15/8.
    assert len(r["A0"][0]) == 16 and len(r["A1"][0]) == 16
    assert len(r["B0"][0]) == 15 and len(r["B1"][0]) == 15
    assert len(r["E0"][0]) == 8 and len(r["E1"][0]) == 8
    assert r["A0"][1][-1] == 1008
    assert r["B0"][1][-1] == 944          # TX
    assert r["b950"] == 950               # RX-Variante
    assert r["E0"][1][-1] == 304
    assert r["B0"][0][:3] == [6, 10, 11]


def test_time_refs_only_in_symbol_zero():
    r = run_drm("""const T = FMNW_DRM_TABLES; let bad = 0;
      for (const m of ['A','B','E']) { const c = T.buildCellMap(m, 1);
        for (let s = 1; s < c.nSym; s++) for (let j = 0; j < c.nCar; j++) if (c.type[s*c.nCar+j] === T.CELL.TIME) bad++; }
      out(bad);""")
    assert r == 0


@pytest.mark.parametrize("mode,so", COMBOS)
def test_boosted(mode, so):
    r = run_drm("""const T = FMNW_DRM_TABLES; const c = T.buildCellMap(%r, %d); const boosted = new Set(); let reg = 0, regBad = 0;
      for (let s = 0; s < c.nSym; s++) for (let j = 0; j < c.nCar; j++) { const i = s * c.nCar + j;
        if (c.type[i] !== T.CELL.GAIN) continue; const a = Math.hypot(c.pilot[2*i], c.pilot[2*i+1]);
        if (Math.abs(a - 2) < 1e-4) boosted.add(c.kmin + j);
        else if (Math.abs(a - Math.SQRT2) < 1e-4) reg++; else regBad++; }
      out([Array.from(boosted).sort((a, b) => a - b), reg, regBad]);""" % (mode, so))
    # Randpiloten wirken nur dort, wo ein verstreuter Pilot sitzt: A/4 ist nie ein
    # Pilotplatz (k = 2 + 4*(s mod 5) + 20p), die TX-Tabelle von SO 0 boostet dort also nichts.
    exp = [k for k in BOOST[(mode, so)] if not (mode == "A" and so == 0 and k == 4)]
    assert r[0] == exp
    assert r[1] > 0 and r[2] == 0


def test_boost_variant_a6():
    r = run_drm("""const T = FMNW_DRM_TABLES; const o = [];
      for (const ab of [4, 6]) { const c = T.buildCellMap('A', 0, { eJump: true, bTimeLast: 944, aBoost: ab }); const b = new Set();
        for (let s = 0; s < c.nSym; s++) for (let j = 0; j < c.nCar; j++) { const i = s * c.nCar + j;
          if (c.type[i] === T.CELL.GAIN && Math.hypot(c.pilot[2*i], c.pilot[2*i+1]) > 1.9) b.add(c.kmin + j); }
        o.push(Array.from(b).sort((a, b) => a - b)); }
      out(o);""")
    assert r == [[2, 50, 54], [2, 6, 50, 54]]


@pytest.mark.parametrize("mode", MODES)
def test_gain_pilot_formula(mode):
    """Lage und Phase der verstreuten Piloten nach ETSI-Formel, Tabellen unabhängig neu eingegeben."""
    W = {"A": [[228, 341, 455], [455, 569, 683], [683, 796, 910], [910, 0, 114], [114, 228, 341]],
         "B": [[512, 0, 512, 0, 512], [0, 512, 0, 512, 0], [512, 0, 512, 0, 512]],
         "E": [[512, 0, 512, 0, 512], [0, 512, 0, 512, 0], [512, 0, 512, 0, 512], [0, 512, 0, 512, 0]]}[mode]
    Z = {"A": [[0, 81, 248], [18, 106, 106], [122, 116, 31], [129, 129, 39], [33, 32, 111]],
         "B": [[0, 57, 164, 64, 12], [168, 255, 161, 106, 118], [25, 232, 132, 233, 38]],
         "E": [[0, 57, 164, 64, 12], [168, 255, 161, 106, 118], [25, 232, 132, 233, 38],
               [168, 255, 161, 106, 118]]}[mode]
    x, y, q = {"A": (4, 5, 36), "B": (2, 3, 12), "E": (1, 4, 10)}[mode]
    r = run_drm("""const T = FMNW_DRM_TABLES; const c = T.buildCellMap(%r, 1); const o = [];
      for (let s = 0; s < c.nSym; s++) for (let j = 0; j < c.nCar; j++) { const i = s * c.nCar + j;
        if (c.type[i] === T.CELL.GAIN) o.push([s, c.kmin + j,
          Math.round(Math.atan2(c.pilot[2*i+1], c.pilot[2*i]) / (2*Math.PI) * 1024 + 1024) %% 1024]); }
      out(o);""" % mode)
    nsym = {"A": 15, "B": 15, "E": 20}[mode]
    kmin, kmax = KRANGE[mode][1]
    exp = {}
    for s in range(nsym):
        p = 0
        while True:
            k = -(-x // 2) + x * (s % y) + x * y * p
            if k > kmax:
                break
            if k >= kmin:
                n, m = s % y, s // y
                exp[(s, k)] = (4 * Z[n][m] + p * W[n][m] + p * p * (1 + s) * q) % 1024
            p += 1
    # Wo ein Zeit- oder Frequenzpilot liegt, gilt dessen Definition (steht dann nicht als GAIN in r).
    got = {(s, k): ph for s, k, ph in r}
    assert set(got) <= set(exp)
    assert len(exp) - len(got) < 20          # nur wenige Überschneidungen mit anderen Piloten
    assert len(got) > 40
    for key, ph in got.items():
        assert ph == exp[key], key


def _bytes_script(mode, so):
    return """const T = FMNW_DRM_TABLES; const c = T.buildCellMap(%r, %d); const o = [];
      for (const qam of [4, 16, 64]) for (const prot of (qam === 4 ? [0] : [0, 1])) {
        let sum = 0; for (const r of T.MLC_RATES[qam][prot]) sum += T.bitsPerLevel(c.nMsc, r);
        o.push([Math.floor(sum / 8), T.frameBytes({ mode: %r, so: %d, qam, prot, longIl: true })]); }
      out(o);""" % (mode, so, mode, so)


@pytest.mark.parametrize("mode,so", COMBOS)
def test_frame_bytes_derived(mode, so):
    r = run_drm(_bytes_script(mode, so))
    exp = BYTES[(mode, so)]
    assert [x[0] for x in r] == exp
    assert [x[1] for x in r] == exp


def test_bits_per_level_formula():
    r = run_drm("const T = FMNW_DRM_TABLES; out([T.bitsPerLevel(647, 6), T.bitsPerLevel(704, 2), T.bitsPerLevel(704, 7)]);")
    assert r == [3 * ((2 * 647 - 12) // 5), 1 * ((2 * 704 - 12) // 3), 2 * ((2 * 704 - 12) // 3)]


def test_frame_bytes_4qam_protection_irrelevant():
    r = run_drm("""const T = FMNW_DRM_TABLES;
      out([0,1].map(prot => T.frameBytes({ mode: 'B', so: 1, qam: 4, prot, longIl: true })));""")
    assert r[0] == r[1] == 78


@pytest.mark.parametrize("mode", MODES)
def test_frame_samples(mode):
    r = run_drm("const m = FMNW_DRM_TABLES.MODES[%r]; out([m.nSym * m.Ts, FMNW_DRM_TABLES.FRAME_SAMPLES]);" % mode)
    assert r == [4800, 4800]


def test_rates_and_puncturing():
    r = run_drm("const T = FMNW_DRM_TABLES; out([T.RATES, T.PUNCT.length, T.PUNCT_TAIL.length, T.MLC_RATES]);")
    assert r[0] == [[1, 4], [3, 10], [1, 3], [4, 11], [1, 2], [4, 7], [3, 5], [2, 3], [8, 11],
                    [3, 4], [4, 5], [7, 8], [8, 9]]
    assert r[1] == 13 and r[2] == 12
    assert r[3] == {"4": {"0": [6], "1": [6]}, "16": {"0": [2, 7], "1": [4, 9]},
                    "64": {"0": [0, 4, 9], "1": [2, 7, 10]}}


def test_qam_map():
    r = run_drm("const Q = FMNW_DRM_TABLES.QAM_MAP; out([Object.keys(Q), Q[4].length, Q[16].length, Q[64].length, Q[4][0], Q[16][0], Q[64][0], Q[64][7]]);")
    assert r[0] == ["4", "16", "64"]
    assert r[1:4] == [2, 4, 8]
    assert r[4] == pytest.approx([0.7071067811, 0.7071067811])
    assert r[5] == pytest.approx([0.9486832980, 0.9486832980])
    assert r[6] == pytest.approx([1.0801234497, 1.0801234497])
    assert r[7] == pytest.approx([-1.0801234497, -1.0801234497])


def test_profile_label():
    r = run_drm("""const L = FMNW_DRM_TABLES.profileLabel;
      out([L({ mode: 'B', so: 1, qam: 16, prot: 0, longIl: true }), L({ mode: 'A', so: 0, qam: 64, prot: 1, longIl: false })]);""")
    assert r == ["B · 2,5 kHz · 16-QAM · High · lang", "A · 2,2 kHz · 64-QAM · Low · kurz"]


def test_variants():
    r = run_drm("const T = FMNW_DRM_TABLES; out([T.TX_VARIANT, T.RX_VARIANTS]);")
    assert r[0] == {"eJump": True, "bTimeLast": 944, "aBoost": 4}
    assert len(r[1]) == 8
    assert len({(v["eJump"], v["bTimeLast"], v["aBoost"]) for v in r[1]}) == 8
    assert {v["bTimeLast"] for v in r[1]} == {944, 950} and {v["aBoost"] for v in r[1]} == {4, 6}

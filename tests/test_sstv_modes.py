"""SSTV-Modustabelle (sstv-modes.js): Zeitsummen, Dauer gegen QSSTV, VIS, Helfer."""
from __future__ import annotations

import pytest

from tests.sstv_js import run_js

# imageTime aus QSSTV in Sekunden (nur Zahlen übernommen)
QSSTV_TIME = {
    "martin2": 58.064, "scottie1": 109.6325, "scottie2": 71.0945, "scottiedx": 268.8938,
    "robot24": 24.0015, "bw8": 8.028, "bw12": 12.001, "pd50": 49.6877, "pd90": 89.995,
    "pd120": 126.1115, "pd160": 160.8942, "pd180": 187.0645, "pd240": 248.017,
    "pd290": 288.702, "p3": 203.0642, "p5": 304.596, "p7": 406.128,
    "mp73": 72.9642, "mp115": 115.464, "mp140": 139.528, "mp175": 175.373,
}

# Periodenlänge in ms nach MMSSTV (PD, MP: zwei Bildzeilen je Periode). Schon
# 0,001 ms Abweichung je Zeile macht über ein langes Bild sichtbare Schräglage.
MMSSTV_LINE_MS = {
    "martin2": 226.798, "scottie1": 428.22, "scottie2": 277.692, "scottiedx": 1050.3,
    "robot24": 200, "bw8": 66.9, "bw12": 100,
    "pd50": 388.16, "pd90": 703.04, "pd120": 508.48, "pd160": 804.416, "pd180": 754.24,
    "pd240": 1000.0, "pd290": 937.28,
    "p3": 409.375, "p5": 614.0625, "p7": 818.75,
    "mp73": 570, "mp115": 902, "mp140": 1090, "mp175": 1370,
}

VIS8 = {
    "robot36": 8, "robot72": 12, "martin1": 44, "martin2": 40, "scottie1": 60,
    "scottie2": 56, "scottiedx": 76, "robot24": 4, "bw8": 2, "bw12": 6, "pd50": 93,
    "pd90": 99, "pd120": 95, "pd180": 96, "pd240": 97, "pd160": 98, "pd290": 94,
    "p3": 113, "p5": 114, "p7": 115,
}


def test_line_sums():
    r = run_js("""
      const M = FMNW_SSTV_MODES; const bad = [];
      for (const m of Object.values(M.MODES)) {
        for (const p of [0, 1]) {
          const segs = m.line(p);
          const sum = segs.reduce((t, s) => t + s.ms, 0);
          if (Math.abs(sum - m.lineMs) > 0.001) bad.push([m.id, 'sum', sum, m.lineMs]);
          if (m.family === 'Scottie') {
            const i = segs.findIndex((s) => s.f === 1200);
            const before = segs.slice(0, i).reduce((t, s) => t + s.ms, 0);
            if (Math.abs(before - m.syncAt) > 0.001) bad.push([m.id, 'syncAt', before, m.syncAt]);
          }
        }
      }
      out({bad: bad, n: Object.keys(M.MODES).length});""")
    assert r["bad"] == []
    assert r["n"] == 24


def test_durations_match_qsstv():
    r = run_js("""
      const M = FMNW_SSTV_MODES; out(Object.values(M.MODES).map((m) => [m.id, m.lines * m.lineMs / 1000]));""")
    got = dict(r)
    for mid, want in QSSTV_TIME.items():
        assert abs(got[mid] - want) <= want * 0.001, (mid, got[mid], want)


def test_line_ms_match_mmsstv():
    # lineMs (Decoder) und Summe der Segmente (Encoder) gegen MMSSTV
    r = run_js("""
      const M = FMNW_SSTV_MODES;
      out(Object.values(M.MODES).map((m) => [m.id, m.lineMs,
        [0, 1].map((p) => m.line(p).reduce((t, s) => t + s.ms, 0))]));""")
    got = {mid: (line, sums) for mid, line, sums in r}
    for mid, want in MMSSTV_LINE_MS.items():
        line, sums = got[mid]
        assert abs(line - want) <= 0.001, (mid, line, want)
        assert all(abs(s - want) <= 0.001 for s in sums), (mid, sums, want)


def test_vis_lookup():
    r = run_js("""
      const M = FMNW_SSTV_MODES; const codes = %s;
      out({ids: Object.keys(codes).map((id) => [id, M.byVis(codes[id]).id]),
           ext: M.byVisExt(0x25).id, none: M.byVis(0x23), noext: M.byVisExt(0x99),
           names: [M.visName(0, undefined), M.visName(0x23, 0x45), M.visName(0x23, 0x89), M.visName(60)]});"""
              % __import__("json").dumps(VIS8))
    assert all(a == b for a, b in r["ids"])
    assert r["ext"] == "mp73" and r["none"] is None and r["noext"] is None
    assert r["names"] == ["Robot12", "MR73", "ML280", "Scottie S1"]


def test_ext_vis_segments():
    r = run_js("""
      const M = FMNW_SSTV_MODES; const s = M.visSegments(0x23, 0x25);
      out({n: s.length, ms: s.reduce((t, x) => t + x.ms, 0),
           bits: s.slice(4, 20).map((x) => x.f), last: s[s.length - 1], start: s[3],
           mp: M.MODES.mp73.visExt, vms: [M.visMs(M.MODES.mp73), M.visMs(M.MODES.robot36)]});""")
    word = sum((1 if f == 1100 else 0) << i for i, f in enumerate(r["bits"]))
    assert set(r["bits"]) <= {1100, 1300}
    assert word == 0x2523
    assert r["n"] == 21 and r["ms"] == 1150
    assert r["start"] == {"f": 1200, "ms": 30} and r["last"] == {"f": 1200, "ms": 30}
    assert r["mp"] == 0x25 and r["vms"] == [1150, 910]


def test_helpers():
    r = run_js("""
      const M = FMNW_SSTV_MODES;
      out({p: ['scottie1', 'pd120', 'mp73', 'robot36'].map((id) => M.periodAtTime(M.MODES[id], M.syncTimeMs(M.MODES[id], 17))),
           r36: M.syncTimeMs(M.MODES.robot36, 0), lead: M.leadMs(M.MODES.scottie1),
           s1: M.syncTimeMs(M.MODES.scottie1, 0), half: M.periodAtTime(M.MODES.robot36, 910 + 75)});""")
    assert all(abs(p - 17) < 1e-9 for p in r["p"])
    assert r["r36"] == 910 and r["lead"] == 9
    assert abs(r["s1"] - (910 + 9 + 3 + 2 * 138.24)) < 1e-9
    assert abs(r["half"] - 0.5) < 1e-9


def test_channels_per_color():
    r = run_js("""
      const M = FMNW_SSTV_MODES; const o = {};
      for (const id of ['bw8', 'pd50', 'mp73', 'scottie2', 'martin2', 'p3', 'robot24'])
        o[id] = M.channels(M.MODES[id], 0).map((c) => c.ch).sort();
      out({o: o, d: ['robot36', 'robot72', 'martin1'].map((id) => { const m = M.MODES[id];
        return [m.lead.length, m.syncAt, m.rows, m.lines === m.height, m.family]; })});""")
    assert r["o"]["bw8"] == ["l"]
    assert r["o"]["pd50"] == r["o"]["mp73"] == ["u", "v", "y", "y2"]
    assert r["o"]["scottie2"] == ["b", "g", "r"]
    assert r["o"]["martin2"] == r["o"]["p3"] == ["b", "g", "r"]
    assert r["o"]["robot24"] == ["u", "v", "y"]
    assert r["d"] == [[0, 0, 1, True, "Robot"], [0, 0, 1, True, "Robot"], [0, 0, 1, True, "Martin"]]

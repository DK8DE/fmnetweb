/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – SSTV: Modustabelle (Robot36, Robot72, Martin M1), VIS, Farbumrechnung.
 * Zeiten und Farbraum wie MMSSTV. Encoder und Decoder lesen dieselbe Tabelle:
 * mode.line(y) liefert die Segmente einer Zeile ab Beginn des Sync-Impulses,
 * entweder Ton {f, ms} oder Bildkanal {ch: 'y'|'u'|'v'|'r'|'g'|'b', ms}.
 * color: 'yuv420' (Chroma abwechselnd je Zeile), 'yuv' (beide je Zeile), 'rgb'. */
'use strict';
(function (root) {
  const SSTV_TG = 26599;

  const F_SYNC = 1200;
  const F_BLACK = 1500;
  const F_WHITE = 2300;

  // VIS: Vorspann, Startbit, 7 Datenbits (LSB zuerst), gerade Parität, Stoppbit
  const VIS_MS = 910;
  function visSegments(code) {
    const seg = [{ f: 1900, ms: 300 }, { f: 1200, ms: 10 }, { f: 1900, ms: 300 },
                 { f: 1200, ms: 30 }];
    let ones = 0;
    for (let i = 0; i < 7; i++) {
      const b = (code >> i) & 1;
      ones += b;
      seg.push({ f: b ? 1100 : 1300, ms: 30 });
    }
    seg.push({ f: (ones & 1) ? 1100 : 1300, ms: 30 });
    seg.push({ f: 1200, ms: 30 });
    return seg;
  }

  // Robot36: Y in jeder Zeile, Chroma abwechselnd R-Y (gerade) / B-Y (ungerade)
  const ROBOT36 = {
    id: 'robot36', name: 'Robot36', vis: 8, width: 320, height: 240,
    lineMs: 150, syncMs: 9, color: 'yuv420',
    line(y) {
      const even = (y & 1) === 0;
      return [{ f: F_SYNC, ms: 9 }, { f: F_BLACK, ms: 3 }, { ch: 'y', ms: 88 },
              { f: even ? F_BLACK : F_WHITE, ms: 4.5 }, { f: 1900, ms: 1.5 },
              { ch: even ? 'v' : 'u', ms: 44 }];
    },
  };

  // Robot72: Y, dann R-Y und B-Y in jeder Zeile
  const ROBOT72 = {
    id: 'robot72', name: 'Robot72', vis: 12, width: 320, height: 240,
    lineMs: 300, syncMs: 9, color: 'yuv',
    line() {
      return [{ f: F_SYNC, ms: 9 }, { f: F_BLACK, ms: 3 }, { ch: 'y', ms: 138 },
              { f: F_BLACK, ms: 4.5 }, { f: 1900, ms: 1.5 }, { ch: 'v', ms: 69 },
              { f: F_WHITE, ms: 4.5 }, { f: 1900, ms: 1.5 }, { ch: 'u', ms: 69 }];
    },
  };

  // Martin M1: Sync, Porch, G, B, R mit Trennern
  const MARTIN1 = {
    id: 'martin1', name: 'Martin M1', vis: 44, width: 320, height: 256,
    lineMs: 446.446, syncMs: 4.862, color: 'rgb',
    line() {
      return [{ f: F_SYNC, ms: 4.862 }, { f: F_BLACK, ms: 0.572 },
              { ch: 'g', ms: 146.432 }, { f: F_BLACK, ms: 0.572 },
              { ch: 'b', ms: 146.432 }, { f: F_BLACK, ms: 0.572 },
              { ch: 'r', ms: 146.432 }, { f: F_BLACK, ms: 0.572 }];
    },
  };

  const MODES = { robot36: ROBOT36, robot72: ROBOT72, martin1: MARTIN1 };
  for (const m of Object.values(MODES)) {
    m.durationS = (VIS_MS + m.height * m.lineMs) / 1000;
  }

  // Namen bekannter, aber nicht unterstützter Modi (für die Meldung beim Empfang)
  const VIS_NAMES = {
    0: 'Robot12', 4: 'Robot24', 32: 'Martin M3', 36: 'Martin M4', 40: 'Martin M2',
    48: 'Scottie S4', 52: 'Scottie S3', 55: 'Wraase SC2-180', 56: 'Scottie S2',
    60: 'Scottie S1', 76: 'Scottie DX', 93: 'PD50', 94: 'PD290', 95: 'PD120',
    96: 'PD180', 97: 'PD240', 98: 'PD160', 99: 'PD90',
    113: 'Pasokon P3', 114: 'Pasokon P5', 115: 'Pasokon P7',
  };
  function visName(code) {
    const m = byVis(code);
    return m ? m.name : VIS_NAMES[code] || '';
  }

  function byVis(code) {
    for (const m of Object.values(MODES)) if (m.vis === code) return m;
    return null;
  }

  // Bildkanäle einer Zeile mit Lage ab Sync-Beginn: [{ch, startMs, ms}]
  function channels(mode, y) {
    const out = [];
    let t = 0;
    for (const s of mode.line(y)) {
      if (s.ch) out.push({ ch: s.ch, startMs: t, ms: s.ms });
      t += s.ms;
    }
    return out;
  }

  function clamp(v) { return v < 0 ? 0 : v > 255 ? 255 : Math.round(v); }

  // BT.601 mit Studiohub, Koeffizienten wie MMSSTV. u = B-Y, v = R-Y.
  function rgbToYuv(r, g, b) {
    return [clamp(16 + 0.003906 * (65.738 * r + 129.057 * g + 25.064 * b)),
            clamp(128 + 0.003906 * (-37.945 * r - 74.494 * g + 112.439 * b)),
            clamp(128 + 0.003906 * (112.439 * r - 94.154 * g - 18.285 * b))];
  }

  function yuvToRgb(y, u, v) {
    const yy = 298.082 * (y - 16);
    return [clamp(0.003906 * (yy + 408.583 * (v - 128))),
            clamp(0.003906 * (yy - 100.291 * (u - 128) - 208.120 * (v - 128))),
            clamp(0.003906 * (yy + 516.411 * (u - 128)))];
  }

  function freqForValue(v) { return F_BLACK + v * (F_WHITE - F_BLACK) / 255; }
  function valueForFreq(f) { return (f - F_BLACK) * 255 / (F_WHITE - F_BLACK); }

  const api = {
    SSTV_TG: SSTV_TG, MODES: MODES, byVis: byVis, visName: visName, visSegments: visSegments,
    VIS_MS: VIS_MS, channels: channels, rgbToYuv: rgbToYuv, yuvToRgb: yuvToRgb,
    freqForValue: freqForValue, valueForFreq: valueForFreq,
    F_SYNC: F_SYNC, F_BLACK: F_BLACK, F_WHITE: F_WHITE,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_SSTV_MODES = api;
})(typeof window !== 'undefined' ? window : globalThis);

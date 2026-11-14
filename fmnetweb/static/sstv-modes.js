/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – SSTV: Modustabelle (Robot, Martin, Scottie, PD, Pasokon, MP, S/W), VIS,
 * Farbumrechnung. Zeiten und Farbraum wie MMSSTV. Encoder und Decoder lesen dieselbe
 * Tabelle: mode.line(p) liefert die Segmente einer Sync-Periode in Sendereihenfolge ab
 * Periodenbeginn, entweder Ton {f, ms} oder Bildkanal
 * {ch: 'y'|'y2'|'u'|'v'|'r'|'g'|'b'|'l', ms}.
 * color: 'yuv420' (Chroma abwechselnd je Zeile), 'yuv' (beide je Zeile), 'rgb',
 * 'mono' (Kanal l, voller Bereich 0-255), 'pd' (y = Zeile 2p, y2 = Zeile 2p+1, v, u).
 * Weitere Felder: lead (Töne zwischen VIS und Periode 0), syncAt (Sync-Beginn ab
 * Periodenbeginn), rows (Bildzeilen je Periode), lines (Perioden), visExt (zweites
 * VIS-Byte bei 16-Bit-VIS), family (Gruppe in der Auswahl). */
'use strict';
(function (root) {
  const SSTV_TG = 26599;
  const SSTV_TGS = [26599, 265990];   // beide SSTV-TGs (SSTV_TG: Standard)

  const F_SYNC = 1200;
  const F_BLACK = 1500;
  const F_WHITE = 2300;

  // VIS: Vorspann, Startbit, 7 Datenbits (LSB zuerst), gerade Parität, Stoppbit.
  // Mit ext (16-Bit-VIS): Startbit, 16 Datenbits LSB zuerst von 0x23 | ext<<8
  // (ohne berechnete Parität), Stoppbit; Gesamtdauer 1150 ms.
  const VIS_MS = 910;
  const VIS_EXT_MS = 1150;
  function visSegments(code, ext) {
    const seg = [{ f: 1900, ms: 300 }, { f: 1200, ms: 10 }, { f: 1900, ms: 300 },
                 { f: 1200, ms: 30 }];
    if (ext !== undefined && ext !== null) {
      const word = 0x23 | (ext << 8);
      for (let i = 0; i < 16; i++) seg.push({ f: ((word >> i) & 1) ? 1100 : 1300, ms: 30 });
      seg.push({ f: 1200, ms: 30 });
      return seg;
    }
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

  const tone = (f, ms) => ({ f: f, ms: ms });
  const chan = (ch, ms) => ({ ch: ch, ms: ms });
  // auf 1 ns gerundet (nur Gleitkommarauschen weg, Pasokon P5: 614,0625 ms bleibt exakt)
  const sumMs = (segs) => Math.round(segs.reduce((t, s) => t + s.ms, 0) * 1e6) / 1e6;

  // Robot36: Y in jeder Zeile, Chroma abwechselnd R-Y (gerade) / B-Y (ungerade)
  const ROBOT36 = {
    id: 'robot36', name: 'Robot36', vis: 8, width: 320, height: 240,
    lineMs: 150, syncMs: 9, color: 'yuv420', family: 'Robot',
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
    lineMs: 300, syncMs: 9, color: 'yuv', family: 'Robot',
    line() {
      return [{ f: F_SYNC, ms: 9 }, { f: F_BLACK, ms: 3 }, { ch: 'y', ms: 138 },
              { f: F_BLACK, ms: 4.5 }, { f: 1900, ms: 1.5 }, { ch: 'v', ms: 69 },
              { f: F_WHITE, ms: 4.5 }, { f: 1900, ms: 1.5 }, { ch: 'u', ms: 69 }];
    },
  };

  // Martin: Sync, Porch, G, B, R mit Trennern
  const MARTIN1 = {
    id: 'martin1', name: 'Martin M1', vis: 44, width: 320, height: 256,
    lineMs: 446.446, syncMs: 4.862, color: 'rgb', family: 'Martin',
    line() {
      return [{ f: F_SYNC, ms: 4.862 }, { f: F_BLACK, ms: 0.572 },
              { ch: 'g', ms: 146.432 }, { f: F_BLACK, ms: 0.572 },
              { ch: 'b', ms: 146.432 }, { f: F_BLACK, ms: 0.572 },
              { ch: 'r', ms: 146.432 }, { f: F_BLACK, ms: 0.572 }];
    },
  };

  function martin2() {
    return {
      id: 'martin2', name: 'Martin M2', vis: 40, width: 320, height: 256,
      syncMs: 4.862, color: 'rgb', family: 'Martin',
      line() {
        return [tone(F_SYNC, 4.862), tone(F_BLACK, 0.572), chan('g', 73.216),
                tone(F_BLACK, 0.572), chan('b', 73.216), tone(F_BLACK, 0.572),
                chan('r', 73.216), tone(F_BLACK, 0.572)];
      },
    };
  }

  // Scottie: Der Sync liegt vor dem Rotkanal; vor Periode 0 steht zusätzlich ein Sync (lead).
  function scottie(id, name, vis, c) {
    return {
      id: id, name: name, vis: vis, width: 320, height: 256,
      syncMs: 9, color: 'rgb', family: 'Scottie',
      syncAt: 3 + 2 * c, lead: [tone(F_SYNC, 9)],
      line() {
        return [tone(F_BLACK, 1.5), chan('g', c), tone(F_BLACK, 1.5), chan('b', c),
                tone(F_SYNC, 9), tone(F_BLACK, 1.5), chan('r', c)];
      },
    };
  }

  function robot24() {
    return {
      id: 'robot24', name: 'Robot24', vis: 4, width: 160, height: 120,
      syncMs: 6, color: 'yuv', family: 'Robot',
      line() {
        return [tone(F_SYNC, 6), tone(F_BLACK, 2), chan('y', 92), tone(F_BLACK, 3),
                tone(1900, 1), chan('v', 46), tone(F_WHITE, 3), tone(1900, 1), chan('u', 46)];
      },
    };
  }

  // Schwarzweiß: Sync, Porch, Helligkeit (0-255), Abschluss
  function mono(id, name, vis, porch, l, tail) {
    return {
      id: id, name: name, vis: vis, width: 160, height: 120,
      syncMs: 6, color: 'mono', family: 'Schwarzweiß',
      line() { return [tone(F_SYNC, 6), tone(F_BLACK, porch), chan('l', l), tone(F_BLACK, tail)]; },
    };
  }

  // PD und MP: zwei Bildzeilen je Periode, Kanäle y (Zeile 2p), v, u, y2 (Zeile 2p+1)
  function pdLike(id, name, family, w, h, sync, porch, c, vis, visExt) {
    const m = {
      id: id, name: name, vis: vis, width: w, height: h,
      syncMs: sync, color: 'pd', family: family, rows: 2,
      line() {
        return [tone(F_SYNC, sync), tone(F_BLACK, porch), chan('y', c), chan('v', c),
                chan('u', c), chan('y2', c)];
      },
    };
    if (visExt !== undefined) m.visExt = visExt;
    return m;
  }
  const pd = (id, name, vis, w, h, c) => pdLike(id, name, 'PD', w, h, 20, 2.08, c, vis);
  const mp = (id, name, ext, c) => pdLike(id, name, 'MP', 320, 256, 9, 1, c, 0x23, ext);

  // Pasokon: Sync, dann R, G, B je mit Porch davor/danach
  function pasokon(id, name, vis, s, p, c) {
    return {
      id: id, name: name, vis: vis, width: 640, height: 496,
      syncMs: s, color: 'rgb', family: 'Pasokon',
      line() {
        return [tone(F_SYNC, s), tone(F_BLACK, p), chan('r', c), tone(F_BLACK, p),
                chan('g', c), tone(F_BLACK, p), chan('b', c), tone(F_BLACK, p)];
      },
    };
  }

  const LIST = [
    ROBOT36, ROBOT72, robot24(),
    mono('bw8', 'B/W 8', 2, 0.5, 59.4, 1), mono('bw12', 'B/W 12', 6, 1, 92, 1),
    MARTIN1, martin2(),
    scottie('scottie1', 'Scottie S1', 60, 138.24), scottie('scottie2', 'Scottie S2', 56, 88.064),
    scottie('scottiedx', 'Scottie DX', 76, 345.6),
    pd('pd50', 'PD50', 93, 320, 256, 91.52), pd('pd90', 'PD90', 99, 320, 256, 170.24),
    pd('pd120', 'PD120', 95, 640, 496, 121.6), pd('pd160', 'PD160', 98, 512, 400, 195.584),
    pd('pd180', 'PD180', 96, 640, 496, 183.04), pd('pd240', 'PD240', 97, 640, 496, 244.48),
    pd('pd290', 'PD290', 94, 800, 616, 228.8),
    // Pasokon: Sync, Porch und Kanal in Einheiten von 1/192 ms (exakt wie MMSSTV)
    pasokon('p3', 'Pasokon P3', 113, 1000 / 192, 200 / 192, 25600 / 192),
    pasokon('p5', 'Pasokon P5', 114, 1500 / 192, 300 / 192, 38400 / 192),
    pasokon('p7', 'Pasokon P7', 115, 2000 / 192, 400 / 192, 51200 / 192),
    mp('mp73', 'MP73', 0x25, 140), mp('mp115', 'MP115', 0x29, 223),
    mp('mp140', 'MP140', 0x2A, 270), mp('mp175', 'MP175', 0x2C, 340),
  ];

  function visMs(mode) { return mode.visExt !== undefined ? VIS_EXT_MS : VIS_MS; }
  function leadMs(mode) { return mode.lead.reduce((t, s) => t + s.ms, 0); }

  const MODES = {};
  for (const m of LIST) {
    // Standardwerte für Modi ohne Besonderheit
    if (m.lead === undefined) m.lead = [];
    if (m.syncAt === undefined) m.syncAt = 0;
    if (m.rows === undefined) m.rows = 1;
    m.lines = m.height / m.rows;
    if (m.lineMs === undefined) m.lineMs = sumMs(m.line(0));
    m.durationS = (visMs(m) + leadMs(m) + m.lines * m.lineMs) / 1000;
    MODES[m.id] = m;
  }

  // Sync-Beginn der Periode p ab Sendebeginn; periodAtTime ist die (ungerundete) Umkehrung
  function syncTimeMs(mode, p) { return visMs(mode) + leadMs(mode) + mode.syncAt + p * mode.lineMs; }
  function periodAtTime(mode, ms) {
    return (ms - visMs(mode) - leadMs(mode) - mode.syncAt) / mode.lineMs;
  }

  // Namen bekannter, aber nicht unterstützter Modi (für die Meldung beim Empfang).
  // 16-Bit-VIS (MR, ML) unter 'x' + zweites Byte.
  const VIS_NAMES = {
    0: 'Robot12', 32: 'Martin M3', 36: 'Martin M4', 48: 'Scottie S4', 52: 'Scottie S3',
    55: 'Wraase SC2-180',
    x69: 'MR73', x70: 'MR90', x73: 'MR115', x74: 'MR140',
    x133: 'ML180', x134: 'ML240', x137: 'ML280', x138: 'ML320',
  };
  function visName(code, ext) {
    if (ext !== undefined && ext !== null) {
      const m = byVisExt(ext);
      return m ? m.name : VIS_NAMES['x' + ext] || '';
    }
    const m = byVis(code);
    return m ? m.name : VIS_NAMES[code] || '';
  }

  function byVis(code) {
    for (const m of Object.values(MODES)) if (m.visExt === undefined && m.vis === code) return m;
    return null;
  }

  function byVisExt(ext) {
    for (const m of Object.values(MODES)) if (m.visExt === ext) return m;
    return null;
  }

  // Bildkanäle einer Periode mit Lage ab Periodenbeginn: [{ch, startMs, ms}]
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
    SSTV_TG: SSTV_TG, SSTV_TGS: SSTV_TGS, MODES: MODES, byVis: byVis, byVisExt: byVisExt, visName: visName,
    visSegments: visSegments, VIS_MS: VIS_MS, visMs: visMs, leadMs: leadMs,
    syncTimeMs: syncTimeMs, periodAtTime: periodAtTime,
    channels: channels, rgbToYuv: rgbToYuv, yuvToRgb: yuvToRgb,
    freqForValue: freqForValue, valueForFreq: valueForFreq,
    F_SYNC: F_SYNC, F_BLACK: F_BLACK, F_WHITE: F_WHITE,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_SSTV_MODES = api;
})(typeof window !== 'undefined' ? window : globalThis);

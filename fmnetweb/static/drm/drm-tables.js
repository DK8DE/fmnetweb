/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – EasyPal/HamDRM: Tabellen und Zellkarte (Modi A/B/E, Träger, Piloten, FAC-Zellen,
 * Punktierung, QAM-Konstellationen, Bytes je Rahmen).
 * Vorlage: QSSTV drmtx/common/tables/TableCarrier.h, TableCarMap.h, TableMLC.h,
 *   TableQAMMapping.h und ofdmcellmapping/CellMappingTable.cpp (Dream, TU Darmstadt,
 *   V. Fischer; HamDRM-Anpassung PA0MBO; GPL-2-or-later), nach JavaScript portiert.
 * Alle Phasen sind auf 1024 normiert. Die Zellkarte gilt für einen Rahmen (400 ms,
 * 4800 Samples bei 12 kHz); ein Superrahmen besteht aus drei gleichen Rahmen. */
(function (root) {
  'use strict';

  const RATE = 12000, DC_HZ = 350, FRAME_SAMPLES = 4800;
  // Tg = Ts - Tu (der RX-Fehler Tg_C 64 aus QSSTV drmdefs.h wird nicht übernommen)
  const MODES = {
    A: { Tu: 288, Tg: 32, Ts: 320, nSym: 15, x: 4, y: 5, Q: 36 },
    B: { Tu: 256, Tg: 64, Ts: 320, nSym: 15, x: 2, y: 3, Q: 12 },
    E: { Tu: 160, Tg: 80, Ts: 240, nSym: 20, x: 1, y: 4, Q: 10 },
  };
  const KRANGE = { A: [[2, 54], [2, 58]], B: [[1, 45], [1, 51]], E: [[1, 29], [1, 31]] };   // Index = so
  const CELL = { NONE: 0, MSC: 1, FAC: 2, GAIN: 3, TIME: 4, FREQ: 5 };

  // Offene Pilot-Varianten (Referenz 1.4, offene Frage 5). TX folgt QSSTV drmtx.
  // INTEROP: PILOT-E-JUMP – Phasensprung 512 der Frequenzpiloten in ungeraden Symbolen von Modus E (QSSTV-TX ja, QSSTV-RX nein)
  // INTEROP: PILOT-B-TIMEREF – letzte Zeitreferenz in Modus B: 944 (QSSTV-TX) oder 950 (QSSTV-RX)
  // INTEROP: PILOT-A-BOOST – zweiter Randpilot in Modus A, SO 0: Träger 4 (QSSTV-TX, kein Pilotplatz) oder 6 (QSSTV-RX)
  const TX_VARIANT = { eJump: true, bTimeLast: 944, aBoost: 4 };
  const RX_VARIANTS = [];
  for (const eJump of [true, false]) for (const bTimeLast of [944, 950]) for (const aBoost of [4, 6])
    RX_VARIANTS.push({ eJump: eJump, bTimeLast: bTimeLast, aBoost: aBoost });

  // FAC-Zellen {Symbol, Träger} (TableCarrier.h)
  const FAC_CELLS = {
    A: [[1, 10], [1, 22], [1, 30], [1, 50], [2, 14], [2, 26], [2, 34], [3, 18], [3, 30], [3, 38],
        [4, 22], [4, 34], [4, 42], [5, 18], [5, 26], [5, 38], [5, 46], [6, 22], [6, 30], [6, 42], [6, 50],
        [7, 26], [7, 34], [7, 46], [8, 10], [8, 30], [8, 38], [8, 50], [9, 14], [9, 34], [9, 42],
        [10, 18], [10, 38], [10, 46], [11, 10], [11, 22], [11, 42], [11, 50], [12, 14], [12, 26], [12, 46],
        [13, 18], [13, 30], [14, 22], [14, 34]],
    B: [[0, 21], [1, 11], [1, 23], [1, 35], [2, 13], [2, 25], [2, 37], [3, 15], [3, 27], [3, 39],
        [4, 5], [4, 17], [4, 29], [4, 41], [5, 7], [5, 19], [5, 31], [6, 9], [6, 21], [6, 33],
        [7, 11], [7, 23], [7, 35], [8, 13], [8, 25], [8, 37], [9, 15], [9, 27], [9, 39],
        [10, 5], [10, 17], [10, 29], [10, 41], [11, 7], [11, 19], [11, 31], [12, 9], [12, 21], [12, 33],
        [13, 11], [13, 23], [13, 35], [14, 13], [14, 25], [14, 37]],
    E: [[1, 7], [1, 23], [2, 8], [2, 16], [2, 24], [3, 9], [3, 17], [4, 10], [4, 18], [5, 11], [5, 19],
        [6, 4], [6, 12], [7, 13], [7, 21], [8, 6], [8, 14], [8, 22], [9, 7], [9, 23],
        [10, 8], [10, 16], [10, 24], [11, 9], [11, 13], [11, 17], [12, 10], [12, 18], [13, 11], [13, 19],
        [14, 4], [14, 12], [14, 16], [15, 13], [15, 21], [16, 6], [16, 14], [16, 22], [17, 7], [17, 23],
        [18, 8], [18, 16], [18, 24], [19, 9], [19, 17]],
  };

  // Frequenzpiloten {Träger, Phase}
  const FREQ_PIL = {
    A: [[9, 205], [27, 836], [36, 215]],
    B: [[8, 331], [24, 651], [32, 555]],
    E: [[5, 788], [15, 1014], [20, 332]],
  };

  // Zeitreferenzen {Träger, Phase}, nur in Symbol 0 jedes Rahmens
  const TIME_PIL = {
    A: [[6, 973], [7, 205], [11, 717], [12, 264], [15, 357], [16, 357], [23, 952], [29, 440],
        [30, 856], [33, 88], [34, 88], [38, 68], [39, 836], [41, 836], [45, 836], [46, 1008]],
    B: [[6, 304], [10, 331], [11, 108], [14, 620], [17, 192], [18, 704], [27, 44], [28, 432],
        [30, 588], [33, 844], [34, 651], [38, 651], [40, 651], [41, 460], [44, 944]],
    E: [[7, 432], [8, 331], [13, 108], [14, 620], [21, 192], [22, 704], [26, 44], [27, 304]],
  };

  // Verstreute Piloten: W[n][m], Z[n][m] mit n = s mod y, m = floor(s / y)
  const SCAT = {
    A: { W: [[228, 341, 455], [455, 569, 683], [683, 796, 910], [910, 0, 114], [114, 228, 341]],
         Z: [[0, 81, 248], [18, 106, 106], [122, 116, 31], [129, 129, 39], [33, 32, 111]] },
    B: { W: [[512, 0, 512, 0, 512], [0, 512, 0, 512, 0], [512, 0, 512, 0, 512]],
         Z: [[0, 57, 164, 64, 12], [168, 255, 161, 106, 118], [25, 232, 132, 233, 38]] },
    E: { W: [[512, 0, 512, 0, 512], [0, 512, 0, 512, 0], [512, 0, 512, 0, 512], [0, 512, 0, 512, 0]],
         Z: [[0, 57, 164, 64, 12], [168, 255, 161, 106, 118], [25, 232, 132, 233, 38], [168, 255, 161, 106, 118]] },
  };

  // Randpiloten (Amplitude 2), Index = so. A/SO 0, zweiter Eintrag: Variante aBoost.
  const BOOSTED = {
    A: [[2, 4, 50, 54], [2, 6, 54, 58]],
    B: [[1, 3, 43, 45], [1, 3, 49, 51]],
    E: [[1, 29], [1, 31]],
  };

  const SQRT2 = Math.SQRT2;
  function polar(a, ph1024, out, i) {
    out[2 * i] = a * Math.cos(2 * Math.PI * ph1024 / 1024);
    out[2 * i + 1] = a * Math.sin(2 * Math.PI * ph1024 / 1024);
  }
  const mod = (a, n) => ((a % n) + n) % n;

  /* Zellkarte eines Rahmens. Vorrang: MSC < FAC < verstreut < Zeit < Frequenz. */
  function buildCellMap(mode, so, variant) {
    const v = variant || TX_VARIANT;
    const M = MODES[mode];
    if (!M || (so !== 0 && so !== 1)) throw new Error('Unbekannter Modus: ' + mode + '/' + so);
    const kmin = KRANGE[mode][so][0], kmax = KRANGE[mode][so][1];
    const nCar = kmax - kmin + 1, nSym = M.nSym;
    const type = new Uint8Array(nSym * nCar).fill(CELL.MSC);
    const pilot = new Float32Array(2 * nSym * nCar);
    const idx = (s, k) => s * nCar + (k - kmin);

    for (const sc of FAC_CELLS[mode]) if (sc[1] >= kmin && sc[1] <= kmax) type[idx(sc[0], sc[1])] = CELL.FAC;

    // Verstreute Piloten: k = ceil(x/2) + x*(s mod y) + x*y*p
    const S = SCAT[mode], x = M.x, y = M.y;
    const boost = BOOSTED[mode][so].slice();
    if (mode === 'A' && so === 0) boost[1] = v.aBoost;
    for (let s = 0; s < nSym; s++) {
      const n = s % y, m = Math.floor(s / y);
      for (let p = 0; ; p++) {
        const k = Math.ceil(x / 2) + x * n + x * y * p;
        if (k > kmax) break;
        if (k < kmin) continue;
        const ph = mod(4 * S.Z[n][m] + p * S.W[n][m] + p * p * (1 + s) * M.Q, 1024);
        const i = idx(s, k);
        type[i] = CELL.GAIN;
        polar(boost.indexOf(k) >= 0 ? 2 : SQRT2, ph, pilot, i);
      }
    }

    // Zeitreferenzen, nur Symbol 0
    for (const tp of TIME_PIL[mode]) {
      if (tp[0] < kmin || tp[0] > kmax) continue;
      const ph = (mode === 'B' && tp[0] === 44) ? v.bTimeLast : tp[1];
      type[idx(0, tp[0])] = CELL.TIME;
      polar(SQRT2, ph, pilot, idx(0, tp[0]));
    }

    // Frequenzreferenzen, jedes Symbol; Modus E: erste zwei Piloten in ungeraden Symbolen +512
    for (let s = 0; s < nSym; s++) {
      FREQ_PIL[mode].forEach((fp, j) => {
        const jump = v.eJump && mode === 'E' && j !== FREQ_PIL[mode].length - 1 && s % 2 === 1;
        type[idx(s, fp[0])] = CELL.FREQ;
        polar(SQRT2, jump ? mod(fp[1] + 512, 1024) : fp[1], pilot, idx(s, fp[0]));
      });
    }

    // Sendereihenfolge: Symbol für Symbol, je Symbol aufsteigende Träger
    const msc = [], fac = [];
    for (let i = 0; i < type.length; i++) {
      if (type[i] === CELL.MSC) msc.push(i);
      else if (type[i] === CELL.FAC) fac.push(i);
    }
    return { mode: mode, so: so, kmin: kmin, kmax: kmax, nCar: nCar, nSym: nSym, type: type, pilot: pilot,
             msc: Int32Array.from(msc), fac: Int32Array.from(fac), nMsc: msc.length };
  }

  // Coderaten [RX, RY], Index 0..12 (TableMLC.h)
  const RATES = [[1, 4], [3, 10], [1, 3], [4, 11], [1, 2], [4, 7], [3, 5], [2, 3], [8, 11],
                 [3, 4], [4, 5], [7, 8], [8, 9]];

  // Punktierung je Rate: eine 4-Bit-Maske je Gruppe, Bit j = Ausgang B_j wird gesendet
  // (PP_TYPE_1111 = 15, 0111 = 7, 0011 = 3, 0001 = 1, 0101 = 5).
  const PUNCT = [
    [15],
    [15, 7, 7],
    [7],
    [7, 7, 7, 3],
    [3],
    [3, 5, 3, 1],
    [3, 1, 3],
    [3, 1],
    [3, 1, 1, 3, 1, 1, 3, 1],
    [3, 1, 1],
    [3, 1, 1, 1],
    [3, 1, 1, 1, 1, 1, 1],
    [3, 1, 1, 1, 1, 1, 1, 1],
  ];

  // Punktierung der 6 Tail-Bits (12 Muster, TableMLC.h iPunctPatTailbits)
  const PUNCT_TAIL = [
    [3, 3, 3, 3, 3, 3],
    [7, 3, 3, 3, 3, 3],
    [7, 3, 3, 7, 3, 3],
    [7, 7, 3, 7, 3, 3],
    [7, 7, 3, 7, 7, 3],
    [7, 7, 7, 7, 7, 3],
    [7, 7, 7, 7, 7, 7],
    [15, 7, 7, 7, 7, 7],
    [15, 7, 7, 15, 7, 7],
    [15, 15, 7, 15, 7, 7],
    [15, 15, 7, 15, 7, 15],
    [15, 15, 15, 15, 7, 15],
  ];

  // Coderaten-Indizes je Ebene: MLC_RATES[QAM][Schutz] (Schutz 0 = High)
  const MLC_RATES = { 4: { 0: [6], 1: [6] }, 16: { 0: [2, 7], 1: [4, 9] }, 64: { 0: [0, 4, 9], 1: [2, 7, 10] } };

  // QAM-Konstellationen, Standard-Mapping: Zeile = Bitwert, Spalte [I, Q]
  const QAM_MAP = {
    4: [[0.7071067811, 0.7071067811], [-0.7071067811, -0.7071067811]],
    16: [[0.9486832980, 0.9486832980], [-0.3162277660, -0.3162277660],
         [0.3162277660, 0.3162277660], [-0.9486832980, -0.9486832980]],
    64: [[1.0801234497, 1.0801234497], [-0.1543033499, -0.1543033499], [0.4629100498, 0.4629100498],
         [-0.7715167498, -0.7715167498], [0.7715167498, 0.7715167498], [-0.4629100498, -0.4629100498],
         [0.1543033499, 0.1543033499], [-1.0801234497, -1.0801234497]],
  };

  // Informationsbits der Ebene: M = RX * floor((2*nMux - 12) / RY)
  function bitsPerLevel(nMux, rateIdx) {
    const r = RATES[rateIdx];
    return r[0] * Math.floor((2 * nMux - 12) / r[1]);
  }

  const nMscCache = {};
  function nMscOf(mode, so) {
    const key = mode + so;
    if (nMscCache[key] === undefined) nMscCache[key] = buildCellMap(mode, so).nMsc;
    return nMscCache[key];
  }

  // Nutzbytes je Rahmen: floor(Summe M / 8)
  function frameBytes(profile) {
    const nMux = nMscOf(profile.mode, profile.so);
    let sum = 0;
    for (const r of MLC_RATES[profile.qam][profile.prot]) sum += bitsPerLevel(nMux, r);
    return Math.floor(sum / 8);
  }

  function profileLabel(p) {
    return p.mode + ' · ' + (p.so ? '2,5' : '2,2') + ' kHz · ' + p.qam + '-QAM · ' +
      (p.prot ? 'Low' : 'High') + ' · ' + (p.longIl ? 'lang' : 'kurz');
  }

  const api = {
    RATE: RATE, DC_HZ: DC_HZ, FRAME_SAMPLES: FRAME_SAMPLES, MODES: MODES, KRANGE: KRANGE, CELL: CELL,
    TX_VARIANT: TX_VARIANT, RX_VARIANTS: RX_VARIANTS, buildCellMap: buildCellMap,
    RATES: RATES, PUNCT: PUNCT, PUNCT_TAIL: PUNCT_TAIL, MLC_RATES: MLC_RATES, QAM_MAP: QAM_MAP,
    bitsPerLevel: bitsPerLevel, frameBytes: frameBytes, profileLabel: profileLabel,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_DRM_TABLES = api;
})(typeof window !== 'undefined' ? window : globalThis);

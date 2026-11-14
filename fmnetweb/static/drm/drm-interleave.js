/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – EasyPal/HamDRM: ETSI-Blockpermutation (Bitinterleaver) und Zellinterleaver.
 * Vorlage: QSSTV drmtx/common/interleaver/BlockInterleaver.cpp und SymbolInterleaver.cpp (Dream, TU Darmstadt,
 *   V. Fischer; GPL-2-or-later), nach JavaScript portiert. Die Entschachtelung ist die Umkehrung davon. */
(function (root) {
  'use strict';

  // Π(0) = 0, Π(i) = (t0·Π(i−1) + q) mod s, s = 2^⌈log2 n⌉, q = s/4 − 1; Werte ≥ n werden übersprungen
  // (ES 201 980 §7.3.3). Bitinterleaver: aus[i] = ein[Π(i)].
  function blockPerm(n, t0) {
    let s = 1;
    while (s < n) s <<= 1;
    const q = s / 4 - 1, p = new Int32Array(n);
    for (let i = 1; i < n; i++) {
      let v = (t0 * p[i - 1] + q) % s;
      while (v >= n) v = (t0 * v + q) % s;
      p[i] = v;
    }
    return p;
  }

  const T0_CELL = 5, D_LONG = 5;

  // Zellinterleaver (Faltungsverschachtelung): aus_t[i] = ein_{t − (i mod D)}[Π(i)], D = 5 (lang) bzw. 1 (kurz).
  // Vor dem ersten Rahmen ist der Speicher leer (0).
  class CellInterleaver {
    constructor(nMux, long) {
      this.n = nMux; this.D = long ? D_LONG : 1;
      this.perm = blockPerm(nMux, T0_CELL);
      this.hist = [];   // hist[0] = jüngster Rahmen
    }
    push(cells) {
      const n = this.n, D = this.D, perm = this.perm, hist = this.hist;
      hist.unshift(cells);
      if (hist.length > D) hist.pop();
      const out = new Float32Array(2 * n);
      for (let i = 0; i < n; i++) {
        const src = hist[i % D];
        if (!src) continue;   // Rahmen vor dem Start: 0
        const j = perm[i];
        out[2 * i] = src[2 * j]; out[2 * i + 1] = src[2 * j + 1];
      }
      return out;
    }
  }

  // Umkehrung: Rahmen m liegt vollständig vor, sobald Rahmen m + D − 1 eingetroffen ist.
  // Zelle i des Rahmens t stammt aus Rahmen t − (D − 1 − i mod D) des Eingangs. Die Zuverlässigkeit (csi)
  // wird genauso verschoben wie die Zellen.
  class CellDeinterleaver {
    constructor(nMux, long) {
      this.n = nMux; this.D = long ? D_LONG : 1;
      this.perm = blockPerm(nMux, T0_CELL);
      this.hist = [];   // {cells, csi}, hist[0] = jüngster Rahmen
    }
    push(cells, csi) {
      const n = this.n, D = this.D, perm = this.perm, hist = this.hist;
      hist.unshift({ cells: cells, csi: csi });
      if (hist.length > D) hist.pop();
      const ready = hist.length >= D;
      const oc = new Float32Array(2 * n), oq = new Float32Array(n);
      if (ready) {
        for (let i = 0; i < n; i++) {
          const src = hist[D - 1 - (i % D)];   // Alter = Verzögerung (D−1−i mod D) → Index im Verlauf
          const j = perm[i];
          oc[2 * j] = src.cells[2 * i]; oc[2 * j + 1] = src.cells[2 * i + 1];
          oq[j] = src.csi ? src.csi[i] : 1;
        }
      }
      return { cells: oc, csi: oq, ready: ready };
    }
  }

  const api = { blockPerm: blockPerm, CellInterleaver: CellInterleaver, CellDeinterleaver: CellDeinterleaver };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_DRM_IL = api;
})(typeof window !== 'undefined' ? window : globalThis);

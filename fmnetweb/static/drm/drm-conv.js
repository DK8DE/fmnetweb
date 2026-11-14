/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – EasyPal/HamDRM: Faltungscode R 1/4 (K = 7), Punktierung und Soft-Viterbi.
 * Vorlage: Encoder und Punktierung nach QSSTV drmtx/common/mlc/ConvEncoder.cpp, ChannelCode.cpp und
 *   tables/TableMLC.h (Dream, TU Darmstadt, V. Fischer; GPL-2-or-later), nach JavaScript portiert.
 * Viterbi: neu nach Literatur (Viterbi 1971, Soft-Decision Add-Compare-Select, ETSI ES 201 980);
 *   QSSTV drmrx/viterbi_decode.cpp nur als Spezifikation gelesen, nicht portiert.
 * LLR-Konvention: log P(b=0)/P(b=1); positiv = 0, 0 = keine Information (punktiert, gelöscht). */
(function (root) {
  'use strict';

  const K = 7, NSTATES = 64, NOUT = 4, NTAIL = 6;

  // INTEROP: CONV-ORDER – Reihenfolge der Ausgänge B0..B3 je Schritt, Bitreihenfolge der Generatoren,
  // Lage der Punktierungsmaske und Tail-Muster, nur gegen Fremdsoftware prüfbar
  // Generatoren oktal 133, 171, 145, 133, Bitreihenfolge wie im Standard: das neueste Bit
  // paart sich mit dem höchstwertigen Generatorbit. Im Schieberegister (neuestes Bit = Bit 0)
  // stehen sie daher bitgespiegelt (QSSTV: 0155, 0117, 0123, 0155).
  const GEN = [0o155, 0o117, 0o123, 0o155];

  // Ausgangsbits (B0 | B1<<1 | B2<<2 | B3<<3) für jedes 7-Bit-Register
  const OUTCODE = new Uint8Array(128);
  for (let reg = 0; reg < 128; reg++) {
    let c = 0;
    for (let j = 0; j < NOUT; j++) {
      let v = reg & GEN[j];
      v ^= v >> 4; v ^= v >> 2; v ^= v >> 1;
      c |= (v & 1) << j;
    }
    OUTCODE[reg] = c;
  }

  function tables() { return root.FMNW_DRM_TABLES; }

  // Punktierungsmaske für nInfo Informationsbits + 6 Tailbits, 4 Einträge je Schritt (B0..B3).
  // Tail: Muster PUNCT_TAIL[idx] mit idx = nCoded - nInfo*RY/RX - 12. Liegt idx außerhalb 0..11 (FAC:
  // 48 Bit R 3/5 → 90 Bit, es bleiben 10 für die Tailbits), läuft das Hauptmuster durch den Tail weiter
  // (Dream: "In case of FAC do not use special tailbit-pattern").
  function makePuncture(rateIdx, nInfo, nCoded) {
    const T = tables();
    const rate = T.RATES[rateIdx], pat = T.PUNCT[rateIdx], rx = rate[0], ry = rate[1];
    const steps = nInfo + NTAIL;
    const mask = new Uint8Array(NOUT * steps);
    const tailIdx = nCoded - (nInfo * ry) / rx - 12;
    const tail = (tailIdx >= 0 && tailIdx < T.PUNCT_TAIL.length && Number.isInteger(tailIdx)) ? T.PUNCT_TAIL[tailIdx] : null;
    let total = 0;
    for (let i = 0; i < steps; i++) {
      const m = (i >= nInfo && tail) ? tail[i - nInfo] : pat[i % rx];
      for (let j = 0; j < NOUT; j++) if ((m >> j) & 1) { mask[NOUT * i + j] = 1; total++; }
    }
    if (total !== nCoded) throw new Error('Punktierung: ' + total + ' statt ' + nCoded + ' Bit');
    return { rateIdx: rateIdx, nInfo: nInfo, nCoded: nCoded, mask: mask };
  }

  function convEncode(bits, punct) {
    const n = punct.nInfo, mask = punct.mask;
    const out = new Uint8Array(punct.nCoded);
    let reg = 0, o = 0;
    for (let i = 0; i < n + NTAIL; i++) {
      reg = ((reg << 1) | (i < n ? (bits[i] & 1) : 0)) & 0x7F;
      const c = OUTCODE[reg];
      for (let j = 0; j < NOUT; j++) if (mask[NOUT * i + j]) out[o++] = (c >> j) & 1;
    }
    return out;
  }

  // Soft-Viterbi über den ganzen Block, Start und Ende (nach den Tailbits) in Zustand 0.
  // Zustand = die letzten 6 Eingangsbits. Metrik wird maximiert: Summe LLR·(1-2·Bit).
  function viterbiDecode(llr, punct) {
    const n = punct.nInfo, steps = n + NTAIL, mask = punct.mask;
    // Entpunktieren (LLR 0 für nicht gesendete Bits)
    const full = new Float32Array(NOUT * steps);
    for (let i = 0, o = 0; i < full.length; i++) if (mask[i]) full[i] = llr[o++];

    const dec = new Uint8Array(steps * NSTATES);   // Entscheidung = oberstes Bit des Vorgängers
    let pm = new Float32Array(NSTATES), nm = new Float32Array(NSTATES);
    const bm = new Float32Array(16);
    const NEG = -1e30;
    for (let s = 1; s < NSTATES; s++) pm[s] = NEG;

    for (let t = 0; t < steps; t++) {
      const l0 = full[NOUT * t], l1 = full[NOUT * t + 1], l2 = full[NOUT * t + 2], l3 = full[NOUT * t + 3];
      for (let c = 0; c < 16; c++) {
        bm[c] = ((c & 1) ? -l0 : l0) + ((c & 2) ? -l1 : l1) + ((c & 4) ? -l2 : l2) + ((c & 8) ? -l3 : l3);
      }
      const base = t * NSTATES;
      const tailStep = t >= n;
      for (let s = 0; s < NSTATES; s++) {
        // Nachfolgezustand s, Eingangsbit b = s & 1, Vorgänger p = (s >> 1) | (x << 5)
        const b = s & 1;
        if (tailStep && b) { nm[s] = NEG; continue; }   // im Tail nur Nullbits
        const p0 = s >> 1, p1 = p0 | 32;
        const m0 = pm[p0] + bm[OUTCODE[(p0 << 1) | b]];
        const m1 = pm[p1] + bm[OUTCODE[(p1 << 1) | b]];
        if (m1 > m0) { nm[s] = m1; dec[base + s] = 1; } else { nm[s] = m0; dec[base + s] = 0; }
      }
      const tmp = pm; pm = nm; nm = tmp;
      if ((t & 15) === 15) {   // Normierung gegen Überlauf
        const ref = pm[0] > -1e29 ? pm[0] : pm[1];
        for (let s = 0; s < NSTATES; s++) if (pm[s] > -1e29) pm[s] -= ref; else pm[s] = NEG;
      }
    }

    const res = new Uint8Array(n);
    let s = 0;
    for (let t = steps - 1; t >= 0; t--) {
      if (t < n) res[t] = s & 1;
      s = (s >> 1) | (dec[t * NSTATES + s] << 5);
    }
    return res;
  }

  const api = { makePuncture: makePuncture, convEncode: convEncode, viterbiDecode: viterbiDecode, K: K };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_DRM_CONV = api;
})(typeof window !== 'undefined' ? window : globalThis);

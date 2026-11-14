/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – EasyPal/HamDRM: MSC-Multilevel-Codierung (4/16/64-QAM, SM) und Multistage-Decoder.
 * Vorlage: Encoder nach QSSTV drmtx/common/mlc/MLC.cpp und QAMMapping.cpp (Dream, TU Darmstadt,
 *   V. Fischer; GPL-2-or-later), nach JavaScript portiert (nur EEP Teil B, kein HM).
 * MSD: neu nach ETSI ES 201 980 (Multilevel-Codierung) und Wachsmann/Fischer/Huber 1999 (Multistage-
 *   Decoding, Max-Log-Demapping); QSSTV drmrx nicht herangezogen.
 * LLR-Konvention: log P(b=0)/P(b=1); positiv = 0, 0 = keine Information. */
(function (root) {
  'use strict';

  // Bitinterleaver je Ebene (t0, 0 = ohne), Ref. §1.7
  const T0 = { 4: [21], 16: [13, 21], 64: [0, 13, 21] };
  const cfgCache = {};
  const work = new WeakMap();   // MscConfig → Arbeitsspeicher des Decoders

  function mods() {
    return { T: root.FMNW_DRM_TABLES, C: root.FMNW_DRM_CONV, IL: root.FMNW_DRM_IL, CRC: root.FMNW_DRM_CRC };
  }

  // MscConfig {nMux, qam, bytes, levels: [{rateIdx, M, punct, perm}]}; je Profil zwischengespeichert,
  // der Aufrufer darf das Objekt nicht verändern.
  function mscConfig(p) {
    const qam = p.qam, prot = p.prot ? 1 : 0;
    const key = p.mode + (p.so ? 1 : 0) + '/' + qam + '/' + prot;
    if (cfgCache[key]) return cfgCache[key];
    const D = mods();
    if (!D.T.MLC_RATES[qam]) throw new Error('MLC: QAM ' + qam + ' unbekannt');
    const nMux = D.T.buildCellMap(p.mode, p.so).nMsc, nCoded = 2 * nMux;
    const levels = D.T.MLC_RATES[qam][prot].map(function (r, j) {
      const M = D.T.bitsPerLevel(nMux, r), t0 = T0[qam][j];
      return { rateIdx: r, M: M, punct: D.C.makePuncture(r, M, nCoded), perm: t0 ? D.IL.blockPerm(nCoded, t0) : null };
    });
    const cfg = { nMux: nMux, qam: qam, bytes: D.T.frameBytes({ mode: p.mode, so: p.so, qam: qam, prot: prot }),
                  levels: levels };
    cfgCache[key] = cfg;
    return cfg;
  }

  function sumM(cfg) {
    let s = 0;
    for (const lv of cfg.levels) s += lv.M;
    return s;
  }

  // Amplituden je PAM-Index (Spalte I bzw. Q aus QAM_MAP, beide gleich)
  function amps(qam, col) {
    const tab = mods().T.QAM_MAP[qam], a = new Float32Array(tab.length);
    for (let v = 0; v < tab.length; v++) a[v] = tab[v][col];
    return a;
  }

  // Bytes (MSB zuerst) → Bitstrom der Länge Summe M, Rest mit 0 aufgefüllt, dann verwürfelt.
  // INTEROP: MLC-MAPPING – Füllbits hinter cfg.bytes (0) und Verwürfelung über alle Summe-M-Bits
  function bytesToBits(bytes, cfg) {
    const n = sumM(cfg), bits = new Uint8Array(n), nb = Math.min(8 * cfg.bytes, 8 * bytes.length);
    for (let i = 0; i < nb; i++) bits[i] = (bytes[i >> 3] >> (7 - (i & 7))) & 1;
    return mods().CRC.disperse(bits);
  }

  // Bytes → verwürfeln → Ebenen (Ebene 0 zuerst) → Faltungscode → Bitinterleaver → SM-Mapping.
  // INTEROP: MLC-MAPPING – Aufteilung des Bitstroms auf die Ebenen (Ebene 0 zuerst, je M_j Bit),
  // Bitinterleaver aus[k] = ein[Π(k)], Indexbit von Ebene 0 = höchstwertig, Bit 2i → I, Bit 2i+1 → Q
  function mlcEncode(bytes, cfg) {
    const D = mods(), L = cfg.levels.length, n2 = 2 * cfg.nMux;
    const d = bytesToBits(bytes, cfg);
    const idx = new Uint8Array(n2);
    let off = 0;
    for (let j = 0; j < L; j++) {
      const lv = cfg.levels[j], sh = L - 1 - j;
      const coded = D.C.convEncode(d.subarray(off, off + lv.M), lv.punct);
      off += lv.M;
      const perm = lv.perm;
      if (perm) for (let k = 0; k < n2; k++) idx[k] |= coded[perm[k]] << sh;
      else for (let k = 0; k < n2; k++) idx[k] |= coded[k] << sh;
    }
    const aI = amps(cfg.qam, 0), aQ = amps(cfg.qam, 1), cells = new Float32Array(n2);
    for (let k = 0; k < n2; k += 2) { cells[k] = aI[idx[k]]; cells[k + 1] = aQ[idx[k + 1]]; }
    return cells;
  }

  // Arbeitsspeicher des Decoders je Konfiguration (einmal angelegt)
  function getWork(cfg) {
    let w = work.get(cfg);
    if (w) return w;
    const L = cfg.levels.length, n2 = 2 * cfg.nMux;
    w = { amp: amps(cfg.qam, 0), llr: new Float32Array(n2), sym: new Uint8Array(n2), info: new Uint8Array(sumM(cfg)),
          chg: new Int32Array(L), seen: new Int32Array(L * L), full: new Uint8Array(L) };
    work.set(cfg, w);
    return w;
  }

  // Max-Log-LLR der Ebene j an allen 2·nMux Achsen (I und Q getrennt, SM ist je Achse eine PAM).
  // Kandidaten sind die Punkte, deren Bits auf den Ebenen in mask zu den Entscheidungen in sym passen.
  function demapLevel(cells, csi, w, j, L, mask, perm) {
    const amp = w.amp, sym = w.sym, llr = w.llr, P = amp.length, n2 = sym.length, sh = L - 1 - j;
    for (let k = 0; k < n2; k++) {
      const q = csi ? csi[k >> 1] : 1;
      const c = perm ? perm[k] : k;
      if (!(q > 0)) { llr[c] = 0; continue; }
      const r = cells[k], ctx = sym[k] & mask;
      let m0 = 1e30, m1 = 1e30;
      for (let v = 0; v < P; v++) {
        if ((v & mask) !== ctx) continue;
        const e = r - amp[v], dd = e * e;
        if ((v >> sh) & 1) { if (dd < m1) m1 = dd; } else if (dd < m0) m0 = dd;
      }
      llr[c] = q * (m1 - m0);
    }
  }

  // Multistage-Decoder; csi je Zelle (0 = gelöscht, null = überall 1). Iteration 1: Ebene j kennt die schon dekodierten Ebenen < j. Ab Iteration 2 gehen die
  // Entscheidungen aller anderen Ebenen ein. Nach jeder Ebene wird neu kodiert. Eine Ebene wird übersprungen,
  // wenn sie schon mit voller Kenntnis dekodiert ist und sich seitdem keine andere Ebene geändert hat
  // (das Ergebnis wäre dasselbe).
  function msdDecode(cells, csi, cfg, iterations) {
    const it = iterations === undefined ? 2 : Math.max(1, iterations | 0);
    const D = mods(), L = cfg.levels.length, n2 = 2 * cfg.nMux, w = getWork(cfg);
    const sym = w.sym, info = w.info, chg = w.chg, seen = w.seen, full = w.full;
    const allMask = (1 << L) - 1;
    sym.fill(0); chg.fill(0); seen.fill(0); full.fill(0);
    for (let pass = 0; pass < it; pass++) {
      let any = false;
      let off = 0;
      for (let j = 0; j < L; j++) {
        const lv = cfg.levels[j], sh = L - 1 - j, bit = 1 << sh;
        const curOff = off;
        off += lv.M;
        if (pass > 0 && full[j]) {
          let stale = false;
          for (let i = 0; i < L; i++) if (i !== j && seen[j * L + i] !== chg[i]) stale = true;
          if (!stale) continue;
        }
        // Bekannte Ebenen: in Iteration 1 die unteren, danach alle anderen
        const mask = pass === 0 ? (allMask & ~((1 << (L - j)) - 1)) : (allMask & ~bit);
        demapLevel(cells, csi, w, j, L, mask, lv.perm);
        const dec = D.C.viterbiDecode(w.llr, lv.punct);
        info.set(dec, curOff);
        const coded = D.C.convEncode(dec, lv.punct), perm = lv.perm;
        let changed = false;
        for (let k = 0; k < n2; k++) {
          const b = coded[perm ? perm[k] : k] << sh;
          if ((sym[k] & bit) !== b) { sym[k] ^= bit; changed = true; }
        }
        if (changed || pass === 0) chg[j]++;
        for (let i = 0; i < L; i++) seen[j * L + i] = chg[i];
        full[j] = mask === (allMask & ~bit) ? 1 : 0;
        any = true;
      }
      if (!any) break;
    }
    const bits = D.CRC.disperse(info), out = new Uint8Array(cfg.bytes);
    for (let i = 0; i < 8 * cfg.bytes; i++) out[i >> 3] |= bits[i] << (7 - (i & 7));
    return out;
  }

  const api = { mscConfig: mscConfig, mlcEncode: mlcEncode, msdDecode: msdDecode };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_DRM_MLC = api;
})(typeof window !== 'undefined' ? window : globalThis);

/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – EasyPal/HamDRM: FAC (Fast Access Channel) mit Rufzeichen.
 * Vorlage: Encoder (Bitbelegung) nach QSSTV drmtx/common/FAC/FAC.cpp (Dream, TU Darmstadt, V. Fischer;
 *   GPL-2-or-later), nach JavaScript portiert. Decoder, Demapper und Rufzeichen-Zusammenbau neu nach
 *   ETSI ES 201 980; QSSTV drmrx/channeldecode.cpp nur als Spezifikation gelesen, nicht portiert. */
(function (root) {
  'use strict';

  const NBITS = 48, NCODED = 90, NCELLS = 45, RATE_IDX = 6, T0_FAC = 21, MAXCALL = 9;
  const ID_BITS = [3, 1, 2];   // Identity-Bits 0..1 für Rahmen 0, 1, 2

  let cache = null;
  function setup() {
    if (cache) return cache;
    const T = root.FMNW_DRM_TABLES, C = root.FMNW_DRM_CONV, IL = root.FMNW_DRM_IL;
    cache = { punct: C.makePuncture(RATE_IDX, NBITS, NCODED), perm: IL.blockPerm(NCODED, T0_FAC),
              qam: T.QAM_MAP[4], conv: C, crc: root.FMNW_DRM_CRC };
    return cache;
  }

  // Großbuchstaben, nur 7-Bit-ASCII 0x20–0x7E (anderes wird '?'), höchstens 9 Zeichen
  function normCallsign(s) {
    const u = String(s == null ? '' : s).toUpperCase();
    let o = '';
    for (let i = 0; i < u.length && o.length < MAXCALL; i++) {
      const c = u.charCodeAt(i);
      o += (c >= 0x20 && c <= 0x7E) ? u[i] : '?';
    }
    return o;
  }

  function put(bits, pos, value, n) {
    for (let k = n - 1; k >= 0; k--) bits[pos + (n - 1 - k)] = (value >> k) & 1;
    return pos + n;
  }
  function get(bits, pos, n) {
    let v = 0;
    for (let k = 0; k < n; k++) v = (v << 1) | (bits[pos + k] & 1);
    return v;
  }

  // Bitbelegung (Ref. §1.5), Bit 0 zuerst:
  //   0–1 Identity (Rahmen 0/1/2 = 11/01/10), 2 Spektrum, 3 Interleaver (1 = kurz), 4 MSC-Modus,
  //   5 Schutz, 6 Daten (=1), 7–8 Packet-ID (=0), 9 erweiterter MSC-Modus (1 = 4-QAM),
  //   10–30 drei Zeichen zu je 7 Bit, 31–39 = 0, 40–47 CRC-8 über Bit 0–39.
  // INTEROP: FAC-BITORDER – Reihenfolge der FAC-Bits (Identity-Codes, Zeichenbits MSB zuerst, Lage von
  // Interleaver-, Schutz- und QAM-Bits, CRC über Bit 0–39 MSB zuerst), nur gegen Fremdsoftware prüfbar
  // INTEROP: FAC-CALLPAD – Auffüllen kurzer Rufzeichen mit NUL (0x00) bis 9 Zeichen; der Empfänger entfernt
  // Leerzeichen und NUL, nur gegen Fremdsoftware prüfbar
  function encodeFac(p) {
    const S = setup();
    const bits = new Uint8Array(NBITS);
    let pos = 0;
    pos = put(bits, pos, ID_BITS[p.frameId], 2);
    pos = put(bits, pos, p.so ? 1 : 0, 1);
    pos = put(bits, pos, p.longIl ? 0 : 1, 1);
    pos = put(bits, pos, p.qam === 64 ? 0 : 1, 1);
    pos = put(bits, pos, p.prot ? 1 : 0, 1);
    pos = put(bits, pos, 1, 1);                    // Daten
    pos = put(bits, pos, 0, 2);                    // Packet-ID
    pos = put(bits, pos, p.qam === 4 ? 1 : 0, 1);  // erweiterter MSC-Modus
    const call = normCallsign(p.callsign);
    for (let i = 3 * p.frameId; i < 3 * p.frameId + 3; i++)
      pos = put(bits, pos, i < call.length ? call.charCodeAt(i) & 127 : 0, 7);
    put(bits, 40, S.crc.crc8(bits.subarray(0, 40)), 8);
    return bits;
  }

  function checkFacBits(bits) {
    return setup().crc.crc8(bits.subarray(0, 40)) === get(bits, 40, 8);
  }

  // 48 Bit → Verwürfelung → R 3/5 (90 Bit) → Bitinterleaver t0 = 21 → 4-QAM auf 45 Zellen.
  // Zelle k: Bit 2k → I, Bit 2k+1 → Q (QAM_MAP[4], Zeile = Bitwert).
  function facToCells(bits) {
    const S = setup();
    const coded = S.conv.convEncode(S.crc.disperse(bits), S.punct);
    const cells = new Float32Array(2 * NCELLS);
    for (let k = 0; k < NCELLS; k++) {
      cells[2 * k] = S.qam[coded[S.perm[2 * k]]][0];
      cells[2 * k + 1] = S.qam[coded[S.perm[2 * k + 1]]][1];
    }
    return cells;
  }

  // Zellen (I/Q verschachtelt, entzerrt) und Zuverlässigkeit je Zelle → FacInfo.
  // LLR = Wert · csi (positiv = Bit 0, passend zu QAM_MAP[4][0] > 0).
  function decodeFac(cells, csi) {
    const S = setup();
    const llr = new Float32Array(NCODED);
    for (let i = 0; i < NCODED; i++) llr[S.perm[i]] = cells[i] * (csi ? csi[i >> 1] : 1);
    const bits = S.crc.disperse(S.conv.viterbiDecode(llr, S.punct));
    const crc = checkFacBits(bits);
    const m4 = bits[4], m9 = bits[9];
    const qam = (m4 === 0 && m9 === 0) ? 64 : (m4 === 1 && m9 === 0) ? 16 : (m4 === 1 && m9 === 1) ? 4 : 0;
    const idx = ID_BITS.indexOf(get(bits, 0, 2));
    let chars = '';
    for (let c = 0; c < 3; c++) chars += String.fromCharCode(get(bits, 10 + 7 * c, 7));
    return { crcOk: crc && qam !== 0 && idx >= 0, frameId: idx, so: bits[2], longIl: bits[3] === 0,
             qam: qam, prot: bits[5], chars: chars };
  }

  // Setzt das Rufzeichen aus den drei FAC eines Superrahmens zusammen. Freigabe erst, wenn Identity 2
  // erreicht ist und 3 FAC in Folge gültig waren; ein CRC-Fehler oder eine Lücke setzt die Folge zurück.
  class CallsignAssembler {
    constructor() { this.reset(); }
    reset() { this.count = 0; this.prev = -1; this.parts = ['', '', '']; }
    push(info) {
      if (!info || !info.crcOk) { this.reset(); return null; }
      const id = info.frameId;
      if (this.prev >= 0 && id === (this.prev + 1) % 3) this.count++;
      else { this.count = 1; this.parts = ['', '', '']; }
      this.prev = id;
      this.parts[id] = info.chars;
      if (id !== 2 || this.count < 3) return null;
      return this.parts.join('').replace(/[\0 ]/g, '');
    }
  }

  const api = { encodeFac: encodeFac, facToCells: facToCells, decodeFac: decodeFac, checkFacBits: checkFacBits,
                CallsignAssembler: CallsignAssembler, normCallsign: normCallsign };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_DRM_FAC = api;
})(typeof window !== 'undefined' ? window : globalThis);

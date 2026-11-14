/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – EasyPal/HamDRM: CRC-8 (FAC), CRC-16 (Paket, Datengruppe) und Energieverwürfelung.
 * Vorlage: QSSTV drmtx/common/util/CRC.cpp und mlc/EnergyDispersal.cpp (Dream, TU Darmstadt,
 *   V. Fischer; GPL-2-or-later), nach JavaScript portiert; Prüfwerte aus ETSI ES 201 980. */
(function (root) {
  'use strict';

  // x^8 + x^4 + x^3 + x^2 + 1, Startwert 0xFF, invertiert; Eingabe Bit für Bit, MSB zuerst
  function crc8(bits) {
    let crc = 0xFF;
    for (let i = 0; i < bits.length; i++) {
      const fb = ((crc >> 7) & 1) ^ (bits[i] & 1);
      crc = (crc << 1) & 0xFF;
      if (fb) crc ^= 0x1D;
    }
    return (~crc) & 0xFF;
  }

  // x^16 + x^12 + x^5 + 1, Startwert 0xFFFF, invertiert, MSB zuerst
  // INTEROP: CRC-BYTEORDER – in welcher Reihenfolge (High-Byte zuerst?) die CRC hinter Paket und Datengruppe steht, nur gegen Fremdsoftware prüfbar
  function crc16(bytes) {
    let crc = 0xFFFF;
    for (let i = 0; i < bytes.length; i++) {
      crc ^= (bytes[i] & 0xFF) << 8;
      for (let b = 0; b < 8; b++) crc = (crc & 0x8000) ? (((crc << 1) ^ 0x1021) & 0xFFFF) : ((crc << 1) & 0xFFFF);
    }
    return (~crc) & 0xFFFF;
  }

  // PRBS x^9 + x^5 + 1, Register anfangs 0x1FF (ES 201 980 §7.2.2)
  function prbs(n) {
    const out = new Uint8Array(n);
    let reg = 0x1FF;
    for (let i = 0; i < n; i++) {
      const b = ((reg >> 8) ^ (reg >> 4)) & 1;
      out[i] = b;
      reg = ((reg << 1) | b) & 0x1FF;
    }
    return out;
  }

  function disperse(bits) {
    const p = prbs(bits.length), out = new Uint8Array(bits.length);
    for (let i = 0; i < bits.length; i++) out[i] = (bits[i] & 1) ^ p[i];
    return out;
  }

  const api = { crc8: crc8, crc16: crc16, prbs: prbs, disperse: disperse };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_DRM_CRC = api;
})(typeof window !== 'undefined' ? window : globalThis);

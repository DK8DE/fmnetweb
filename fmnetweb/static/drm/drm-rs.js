/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – EasyPal/HamDRM: Reed-Solomon-Schicht RS1–RS4 (RS(255, 224/192/160/128) über GF(2^8)).
 * Vorlage: QSSTV utils/reedsolomoncoder.cpp (ON4QZ, GPL-2-or-later) und utils/rs.cpp
 *   (Phil Karn, KA9Q, 1996/1999, GNU public licence), nach JavaScript portiert. Absichtlich nah am
 *   Original gehalten (Tabellen, Schieberegister-Encoder, Berlekamp-Massey/Chien/Forney-Decoder),
 *   weil nur bitgleiche Parität mit QSSTV/EasyPal zusammenpasst. Läuft einmal je Datei, daher
 *   Klarheit vor Tempo. */
(function (root) {
  'use strict';

  const NN = 255;           // Blocklänge
  const A0 = NN;            // „Index“ der Null in Indexform
  const B0 = 1;             // erste Wurzel des Generatorpolynoms (alpha^1)
  const PRIM = 1;           // Wurzeln alpha^(PRIM*(B0+i))
  const RS_K = { 1: 224, 2: 192, 3: 160, 4: 128 };

  // Primitivpolynom 1 + x^2 + x^3 + x^4 + x^8 = 0x11D
  const ALPHA_TO = new Int32Array(NN + 1);
  const INDEX_OF = new Int32Array(NN + 1);
  (function genGf() {
    let x = 1;
    for (let i = 0; i < NN; i++) {
      ALPHA_TO[i] = x; INDEX_OF[x] = i;
      x <<= 1; if (x & 0x100) x ^= 0x11D;
    }
    INDEX_OF[0] = A0; ALPHA_TO[NN] = 0;
  })();

  function modnn(x) {
    while (x >= NN) { x -= NN; x = (x >> 8) + (x & NN); }
    return x;
  }

  // Generatorpolynom (Indexform) je Datenlänge k, Koeffizient Gg[0..nr]
  const GG_CACHE = {};
  function genPoly(k) {
    if (GG_CACHE[k]) return GG_CACHE[k];
    const nr = NN - k, gg = new Int32Array(nr + 1);
    gg[0] = 1;
    for (let i = 0; i < nr; i++) {
      gg[i + 1] = 1;
      // (gg0 + gg1 x + ... + ggi x^i) * (alpha^((B0+i)*PRIM) + x)
      for (let j = i; j > 0; j--) {
        if (gg[j] !== 0) gg[j] = gg[j - 1] ^ ALPHA_TO[modnn(INDEX_OF[gg[j]] + (B0 + i) * PRIM)];
        else gg[j] = gg[j - 1];
      }
      gg[0] = ALPHA_TO[modnn(INDEX_OF[gg[0]] + (B0 + i) * PRIM)];
    }
    for (let i = 0; i <= nr; i++) gg[i] = INDEX_OF[gg[i]];
    return (GG_CACHE[k] = gg);
  }

  // INTEROP: RS-PARITY – Paritätsreihenfolge (bb[0] direkt hinter den Daten), erste Wurzel B0=1 mit PRIM=1, Präfixlage und Transposition (Byte j von Codewort i an Position j·bep + i) sind nur gegen QSSTV/EasyPal-Dateien prüfbar (offene Frage 6)
  // Systematischer Encoder von Karn (encode_rs): data[0..k-1] -> bb[0..nr-1]; data[k-1] wird zuerst geschoben.
  function encodeRs(data, k) {
    const nr = NN - k, gg = genPoly(k), bb = new Uint8Array(nr);
    for (let i = k - 1; i >= 0; i--) {
      const feedback = INDEX_OF[data[i] ^ bb[nr - 1]];
      if (feedback !== A0) {
        for (let j = nr - 1; j > 0; j--) {
          if (gg[j] !== A0) bb[j] = bb[j - 1] ^ ALPHA_TO[modnn(gg[j] + feedback)];
          else bb[j] = bb[j - 1];
        }
        bb[0] = ALPHA_TO[modnn(gg[0] + feedback)];
      } else {
        for (let j = nr - 1; j > 0; j--) bb[j] = bb[j - 1];
        bb[0] = 0;
      }
    }
    return bb;
  }

  // Fehler- und Erasure-Decoder von Karn (eras_dec_rs). data (255 Byte) wird bei Erfolg verbessert;
  // eras = nullbasierte Feldindizes der Erasures. Rückgabe: Zahl korrigierter Symbole oder -1.
  function erasDecRs(data, eras, noEras, k) {
    const nr = NN - k;
    const lambda = new Int32Array(nr + 1), s = new Int32Array(nr + 1);
    const b = new Int32Array(nr + 1), t = new Int32Array(nr + 1), omega = new Int32Array(nr + 1);
    const reg = new Int32Array(nr + 1), rootA = new Int32Array(nr), loc = new Int32Array(nr);
    let i, j, k0, count;

    // Syndrome: data[j] ist Koeffizient von x^j, ausgewertet bei alpha^((B0+i-1)*PRIM)
    for (i = 1; i <= nr; i++) s[i] = data[0];
    for (j = 1; j < NN; j++) {
      if (data[j] === 0) continue;
      const tmp = INDEX_OF[data[j]];
      for (i = 1; i <= nr; i++) s[i] ^= ALPHA_TO[modnn(tmp + (B0 + i - 1) * PRIM * j)];
    }
    let synError = 0;
    for (i = 1; i <= nr; i++) { synError |= s[i]; s[i] = INDEX_OF[s[i]]; }
    if (!synError) return 0;

    lambda[0] = 1;
    if (noEras > 0) {
      // lambda auf das Erasure-Lokatorpolynom setzen
      lambda[1] = ALPHA_TO[modnn(PRIM * eras[0])];
      for (i = 1; i < noEras; i++) {
        const u = modnn(PRIM * eras[i]);
        for (j = i + 1; j > 0; j--) {
          const tmp = INDEX_OF[lambda[j - 1]];
          if (tmp !== A0) lambda[j] ^= ALPHA_TO[modnn(u + tmp)];
        }
      }
    }
    for (i = 0; i <= nr; i++) b[i] = INDEX_OF[lambda[i]];

    // Berlekamp-Massey
    let r = noEras, el = noEras;
    while (++r <= nr) {
      let discr = 0;
      for (i = 0; i < r; i++) {
        if (lambda[i] !== 0 && s[r - i] !== A0) discr ^= ALPHA_TO[modnn(INDEX_OF[lambda[i]] + s[r - i])];
      }
      discr = INDEX_OF[discr];
      if (discr === A0) {
        for (i = nr - 1; i >= 0; i--) b[i + 1] = b[i];
        b[0] = A0;
      } else {
        t[0] = lambda[0];
        for (i = 0; i < nr; i++) {
          if (b[i] !== A0) t[i + 1] = lambda[i + 1] ^ ALPHA_TO[modnn(discr + b[i])];
          else t[i + 1] = lambda[i + 1];
        }
        if (2 * el <= r + noEras - 1) {
          el = r + noEras - el;
          for (i = 0; i <= nr; i++) b[i] = (lambda[i] === 0) ? A0 : modnn(INDEX_OF[lambda[i]] - discr + NN);
        } else {
          for (i = nr - 1; i >= 0; i--) b[i + 1] = b[i];
          b[0] = A0;
        }
        for (i = 0; i <= nr; i++) lambda[i] = t[i];
      }
    }

    // lambda in Indexform, Grad bestimmen
    let degLambda = 0;
    for (i = 0; i <= nr; i++) {
      lambda[i] = INDEX_OF[lambda[i]];
      if (lambda[i] !== A0) degLambda = i;
    }

    // Chien-Suche
    for (i = 1; i <= nr; i++) reg[i] = lambda[i];
    count = 0;
    for (i = 1, k0 = NN - 1; i <= NN; i++, k0 = modnn(NN + k0 - 1)) {
      let q = 1;
      for (j = degLambda; j > 0; j--) {
        if (reg[j] !== A0) { reg[j] = modnn(reg[j] + j); q ^= ALPHA_TO[reg[j]]; }
      }
      if (q !== 0) continue;
      rootA[count] = i; loc[count] = k0;
      if (++count === degLambda) break;
    }
    if (degLambda !== count) return -1;

    // Bewertungspolynom omega = s * lambda mod x^nr
    let degOmega = 0;
    for (i = 0; i < nr; i++) {
      let tmp = 0;
      j = (degLambda < i) ? degLambda : i;
      for (; j >= 0; j--) {
        if (s[i + 1 - j] !== A0 && lambda[j] !== A0) tmp ^= ALPHA_TO[modnn(s[i + 1 - j] + lambda[j])];
      }
      if (tmp !== 0) degOmega = i;
      omega[i] = INDEX_OF[tmp];
    }
    omega[nr] = A0;

    // Fehlerwerte (Forney) und Korrektur
    for (j = count - 1; j >= 0; j--) {
      let num1 = 0;
      for (i = degOmega; i >= 0; i--) {
        if (omega[i] !== A0) num1 ^= ALPHA_TO[modnn(omega[i] + i * rootA[j])];
      }
      const num2 = ALPHA_TO[modnn(rootA[j] * (B0 - 1) + NN)];
      let den = 0;
      for (i = (Math.min(degLambda, nr - 1)) & ~1; i >= 0; i -= 2) {
        if (lambda[i + 1] !== A0) den ^= ALPHA_TO[modnn(lambda[i + 1] + i * rootA[j])];
      }
      if (den === 0) return -1;
      if (num1 !== 0) data[loc[j]] ^= ALPHA_TO[modnn(INDEX_OF[num1] + INDEX_OF[num2] + NN - INDEX_OF[den])];
    }
    return count;
  }

  function rsEncodeBlock(data, k) {
    const cw = new Uint8Array(NN);
    cw.set(data.subarray(0, k));
    cw.set(encodeRs(cw, k), k);
    return cw;
  }

  function rsDecodeBlock(cw, k, erasures) {
    const nr = NN - k;
    if (cw.length !== NN) return { ok: false };
    const list = Array.from(new Set(erasures));
    if (list.length > nr) return { ok: false };
    for (const p of list) if (!(p >= 0 && p < NN)) return { ok: false };
    const work = Uint8Array.from(cw);
    const n = erasDecRs(work, list, list.length, k);
    if (n < 0) return { ok: false };
    return { ok: true, data: work.slice(0, k) };
  }

  // Byte-Interleave: Byte p = j*bep + i ist Byte j von Codewort i
  function transpose(blocks, bep) {
    const out = new Uint8Array(bep * NN);
    for (let i = 0; i < bep; i++) for (let j = 0; j < NN; j++) out[j * bep + i] = blocks[i * NN + j];
    return out;
  }

  // INTEROP: RS-SIZE – Randfall der Größenrechnung: QSSTV rechnet bep·k − Byte0 und liefert bei size mod k > k−7 sowie (vorzeichenbehaftetes char auf x86) bei Byte0 ≥ 128 angehängte Nullbytes statt der exakten Größe; unser Sender füllt deshalb nach dem JPEG-EOI so auf, dass 7 ≤ k − (Größe mod k) ≤ 127 gilt (rsSafeSize). Ob EasyPal selbst damit zurechtkommt, ist offen
  // Füllbytes, damit size' mod k im Fenster [k−127, k−7] liegt (Byte0 = k − r' zwischen 7 und 127);
  // kleinste solche Größe size' >= size.
  function rsSafeSize(size, level) {
    const k = RS_K[level], lo = k - 127, hi = k - 7, r = size % k;
    if (r >= lo && r <= hi) return 0;
    return r < lo ? lo - r : k - r + lo;
  }

  function rsEncodeFile(bytes, level, ext) {
    const k = RS_K[level];
    const bep = Math.ceil((bytes.length + 7) / k);
    if (bep > 0xFFFF) throw new RangeError('Datei zu groß für RS' + level + ' (bep > 65535)');
    const e = String(ext || '').slice(0, 3);
    const buf = new Uint8Array(bep * k);
    buf[0] = k - (bytes.length % k);
    buf[1] = bep & 0xFF;
    buf[2] = bep >> 8;
    for (let i = 0; i < 3; i++) buf[3 + i] = i < e.length ? e.charCodeAt(i) & 0xFF : 0;
    buf[6] = 0;
    buf.set(bytes, 7);
    const blocks = new Uint8Array(bep * NN);
    for (let i = 0; i < bep; i++) blocks.set(rsEncodeBlock(buf.subarray(i * k, (i + 1) * k), k), i * NN);
    return transpose(blocks, bep);
  }

  // body: transponierter Datenstrom (fehlende Segmente mit 0 gefüllt), missing: Indizes fehlender Segmente
  function rsDecodeFile(body, level, opts) {
    const k = RS_K[level], nr = NN - k;
    if (!k || !body || body.length === 0) return { ok: false };
    const bep = Math.ceil(body.length / NN);
    if (bep > 0xFFFF) return { ok: false };
    const stream = new Uint8Array(bep * NN);
    stream.set(body);
    const seg = (opts && opts.segSize) | 0, miss = (opts && opts.missing) || [];
    const lost = new Uint8Array(bep * NN);
    if (seg > 0) {
      for (const sIdx of miss) {
        const end = Math.min((sIdx + 1) * seg, body.length);
        for (let p = Math.max(0, sIdx * seg); p < end; p++) lost[p] = 1;
      }
    }
    const data = new Uint8Array(bep * k);
    for (let i = 0; i < bep; i++) {
      const cw = new Uint8Array(NN), eras = [];
      for (let j = 0; j < NN; j++) {
        cw[j] = stream[j * bep + i];
        if (lost[j * bep + i]) eras.push(j);
      }
      if (eras.length > nr) return { ok: false };
      const res = rsDecodeBlock(cw, k, eras);
      if (!res.ok) return { ok: false };
      data.set(res.data, i * k);
    }
    if (data[1] + data[2] * 256 !== bep) return { ok: false };
    // Exakte Größe: Füllbytes z = (Byte0 − 7) mod k, Größe = bep·k − 7 − z. Das deckt auch Dateien
    // ab, deren Größe mod k > k−7 ist (dort rechnet QSSTV bep·k − Byte0, siehe RS-SIZE).
    const b0 = data[0];
    if (b0 < 1 || b0 > k) return { ok: false };
    const size = bep * k - 7 - ((b0 - 7 + k) % k);
    if (size < 0 || 7 + size > data.length) return { ok: false };
    let ext = '';
    for (let i = 3; i < 6 && data[i] !== 0; i++) ext += String.fromCharCode(data[i]);
    return { ok: true, bytes: data.slice(7, 7 + size), ext: ext };
  }

  const api = {
    RS_K: RS_K, rsEncodeBlock: rsEncodeBlock, rsDecodeBlock: rsDecodeBlock,
    rsEncodeFile: rsEncodeFile, rsDecodeFile: rsDecodeFile, rsSafeSize: rsSafeSize,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_DRM_RSC = api;
})(typeof window !== 'undefined' ? window : globalThis);

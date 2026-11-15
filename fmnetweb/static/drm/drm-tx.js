/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – EasyPal/HamDRM: Sender-Fassade (Datei -> RS -> MOT-Karussell -> MLC -> Zellinterleaver -> OFDM -> PCM 16 kHz),
 * Dateiname, Dauerschätzung und JPEG-Anpassung an eine Zieldauer.
 * Vorlage: QSSTV drmtx/drmtx.cpp, drmtx/drmtransmitter.cpp und drmtx/common/CDrmTransmitter.cpp (ON4QZ; Dream, TU Darmstadt;
 *   GPL-2-or-later), Ablauf nach JavaScript portiert. Hier wird nichts gesendet; die Fassade liefert nur Samples. */
(function (root) {
  'use strict';

  const PROFILE_DEFAULT = { mode: 'B', so: 1, qam: 16, prot: 0, longIl: true };
  const RS_DEFAULT = 2;
  const FRAME_S = 0.4;
  const RS_K = { 1: 224, 2: 192, 3: 160, 4: 128 };
  const Q_MIN = 0.30, Q_MAX = 0.92, FIT_STEPS = 6;

  const pad2 = (n) => (n < 10 ? '0' : '') + n;

  // Dateiname der Aussendung: <RUFZEICHEN>_<JJJJMMTT-HHMMSS>.jpg in UTC, Rufzeichen ohne '/'.
  // INTEROP: IMG-JPEG – Name und Endung (.jpg, dazu .rsN) sowie der JPEG-Inhalt (Baseline, YCbCr) müssen von EasyPal,
  // QSSTV, der FM-Funknetz-App und dem Dashboard gelesen werden (offene Fragen 2 und 3); nur gegen Fremdsoftware prüfbar
  function fileName(callsign, date) {
    const d = new Date(date instanceof Date ? date.getTime() : date);
    let c = String(callsign || '').toUpperCase().replace(/[^A-Z0-9-]/g, '');
    if (!c) c = 'NOCALL';
    return c + '_' + d.getUTCFullYear() + pad2(d.getUTCMonth() + 1) + pad2(d.getUTCDate()) + '-' +
      pad2(d.getUTCHours()) + pad2(d.getUTCMinutes()) + pad2(d.getUTCSeconds()) + '.jpg';
  }

  // Länge der gesendeten Nutzdaten (Body) nach der Füllung und der RS-Schicht
  function bodyLength(nBytes, rs) {
    if (!rs) return nBytes;
    const R = root.FMNW_DRM_RSC, k = RS_K[rs];
    return Math.ceil((nBytes + R.rsSafeSize(nBytes, rs) + 7) / k) * 255;
  }

  function frameCount(nBytes, profile, rs) {
    const M = root.FMNW_DRM_MOTTX, fb = root.FMNW_DRM_TABLES.frameBytes(profile);
    return M.carousel(M.segmentCount(bodyLength(nBytes, rs), fb)).length;
  }

  function estimateDuration(nBytes, profile, rs) {
    return frameCount(nBytes, profile || PROFILE_DEFAULT, rs) * FRAME_S;
  }

  function extOf(name) {
    const m = /\.([A-Za-z0-9]{1,3})$/.exec(name);
    return m ? m[1].toLowerCase() : '';
  }

  // Datei -> PCM 16 kHz (Int16). opts: {profile, rs, callsign, shapeFrac}. Mit RS wird zuerst nach rsSafeSize aufgefüllt.
  // shapeFrac geht an OfdmTx (undefined = dessen Voreinstellung 0,25; 0 = Rechteckübergänge wie Dream).
  function encodeFile(bytes, baseName, opts) {
    const o = opts || {}, profile = o.profile || PROFILE_DEFAULT, rs = o.rs === undefined ? RS_DEFAULT : o.rs;
    const D = root, T = D.FMNW_DRM_TABLES, M = D.FMNW_DRM_MOTTX, L = D.FMNW_DRM_MLC, IL = D.FMNW_DRM_IL, F = D.FMNW_DRM_FAC,
          OF = D.FMNW_DRM_OFDM_TX, R = D.FMNW_DRM_RSC;
    let body = bytes, name = baseName;
    if (rs) {
      const padded = new Uint8Array(bytes.length + R.rsSafeSize(bytes.length, rs));
      padded.set(bytes);
      body = R.rsEncodeFile(padded, rs, extOf(baseName));
      name = baseName + '.rs' + rs;
    }
    const packets = M.buildPackets(body, name, profile);
    const cfg = L.mscConfig(profile), il = new IL.CellInterleaver(cfg.nMux, profile.longIl);
    const fac = [0, 1, 2].map((i) => F.facToCells(F.encodeFac({ frameId: i, so: profile.so, longIl: profile.longIl,
      qam: profile.qam, prot: profile.prot, callsign: o.callsign || '' })));
    const tx = new OF.OfdmTx(profile.mode, profile.so, undefined, { shapeFrac: o.shapeFrac }), pcm = new OF.PcmOut();
    tx.reset(); pcm.reset();
    const parts = [];
    let total = 0;
    for (let t = 0; t < packets.length; t++) {
      const cells = il.push(L.mlcEncode(packets[t], cfg));   // frisches Feld je Rahmen: der Interleaver behält es
      const p = pcm.push(tx.frame(cells, fac[t % 3]));
      parts.push(p); total += p.length;
    }
    const tail = pcm.flush();
    parts.push(tail); total += tail.length;
    const out = new Int16Array(total);
    let k = 0;
    for (const p of parts) { out.set(p, k); k += p.length; }
    return { pcm: out, frames: packets.length, durationS: packets.length * FRAME_S, name: name };
  }

  // JPEG-Qualität per Bisektion (6 Schritte über [0,30; 0,92]) so wählen, dass die Sendedauer höchstens
  // min(targetS, maxS) beträgt. Passt selbst die kleinste Qualität nicht, kommt sie mit tooLong = true zurück.
  async function fitJpeg(encodeJpeg, o) {
    const profile = o.profile || PROFILE_DEFAULT, rs = o.rs === undefined ? RS_DEFAULT : o.rs;
    const bound = Math.min(o.targetS === undefined ? Infinity : o.targetS, o.maxS === undefined ? Infinity : o.maxS);
    let lo = Q_MIN, hi = Q_MAX, best = null;
    for (let i = 0; i < FIT_STEPS; i++) {
      const q = (lo + hi) / 2, b = await encodeJpeg(q), d = estimateDuration(b.length, profile, rs);
      if (d <= bound) { best = { bytes: b, quality: q, durationS: d, tooLong: false }; lo = q; } else hi = q;
    }
    if (best) return best;
    const b = await encodeJpeg(Q_MIN), d = estimateDuration(b.length, profile, rs);
    return { bytes: b, quality: Q_MIN, durationS: d, tooLong: d > bound };
  }

  const api = { PROFILE_DEFAULT: PROFILE_DEFAULT, RS_DEFAULT: RS_DEFAULT, FRAME_S: FRAME_S, fileName: fileName,
                encodeFile: encodeFile, estimateDuration: estimateDuration, fitJpeg: fitJpeg };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_DRM_TX = api;
})(typeof window !== 'undefined' ? window : globalThis);

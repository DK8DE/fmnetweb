/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – Werkzeug (nicht ausgeliefert): FER des MLC/MSD-Decoders (drm-mlc.js) über einem AWGN-Zellkanal mit
 * 1, 2 und 4 MSD-Iterationen, je QAM/Schutzstufe über einen SNR-Bereich (Task 5, Wahl der Iterationen).
 * Aufruf aus dem Projektverzeichnis: node tools/drm-mlc-sweep.js <Modus> <SO> <Rahmen> <qam:prot:von:bis> …
 *   z. B. node tools/drm-mlc-sweep.js B 1 400 16:0:8:12 64:0:14:18   (Seed fest 99173)
 * Es wird nichts gesendet; reine Rechnung. */
const R = require('path').join(__dirname, '..', 'fmnetweb', 'static', 'drm') + '/';
for (const [g, f] of [['TABLES','drm-tables'],['CRC','drm-crc'],['CONV','drm-conv'],['IL','drm-interleave'],['MLC','drm-mlc']])
  globalThis['FMNW_DRM_' + g] = require(R + f + '.js');
const M = FMNW_DRM_MLC;
let seed = 99173;
const u01 = () => { seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0; return (seed + 0.5) / 4294967296; };
const gauss = () => Math.sqrt(-2 * Math.log(u01())) * Math.cos(2 * Math.PI * u01());
const mode = process.argv[2], so = +process.argv[3], F = +process.argv[4];
for (const spec of process.argv.slice(5)) {
  const [qam, prot, from, to] = spec.split(':').map(Number);
  const cfg = M.mscConfig({ mode, so, qam, prot, longIl: true });
  const csi = new Float32Array(cfg.nMux).fill(1);
  for (let snr = from; snr <= to + 1e-9; snr += 0.5) {
    const s = Math.sqrt(1 / (2 * Math.pow(10, snr / 10)));
    let e1 = 0, e2 = 0, e4 = 0, t2 = 0;
    for (let f = 0; f < F; f++) {
      const b = new Uint8Array(cfg.bytes); for (let i = 0; i < b.length; i++) b[i] = (u01() * 256) | 0;
      const c = M.mlcEncode(b, cfg); for (let i = 0; i < c.length; i++) c[i] += s * gauss();
      const eq = (d) => { for (let i = 0; i < d.length; i++) if (d[i] !== b[i]) return false; return true; };
      if (!eq(M.msdDecode(c, csi, cfg, 1))) e1++;
      const t0 = process.hrtime.bigint();
      if (!eq(M.msdDecode(c, csi, cfg, 2))) e2++;
      t2 += Number(process.hrtime.bigint() - t0) / 1e6;
      if (!eq(M.msdDecode(c, csi, cfg, 4))) e4++;
    }
    console.log(`${mode}/${so} ${qam}-QAM p${prot} ${snr.toFixed(1)} dB  FER it1 ${(100*e1/F).toFixed(1)}%  it2 ${(100*e2/F).toFixed(1)}%  it4 ${(100*e4/F).toFixed(1)}%  t2 ${(t2/F).toFixed(1)} ms`);
  }
}

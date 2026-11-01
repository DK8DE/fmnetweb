/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – SSTV: Bild auf Modusgröße bringen (reine Pixelfunktionen) und
 * Sendetakt (wie viele 20-ms-Blöcke bis jetzt fällig sind). */
'use strict';
(function (root) {
  // Mittig auf das Seitenverhältnis w:h zuschneiden, bilinear skalieren,
  // Transparenz auf Schwarz. src: {width, height, data: RGBA}
  function fitImage(src, w, h) {
    const sw = src.width, sh = src.height, s = src.data;
    let cw = sw, ch = sw * h / w;
    if (ch > sh) { ch = sh; cw = sh * w / h; }
    const cx = (sw - cw) / 2, cy = (sh - ch) / 2;
    const out = new Uint8ClampedArray(w * h * 4);
    const px = (x, y, k) => {
      const i = (y * sw + x) * 4;
      return s[i + k] * s[i + 3] / 255;
    };
    for (let y = 0; y < h; y++) {
      const fy = Math.min(sh - 1, Math.max(0, cy + (y + 0.5) * ch / h - 0.5));
      const y0 = Math.floor(fy), y1 = Math.min(sh - 1, y0 + 1), ty = fy - y0;
      for (let x = 0; x < w; x++) {
        const fx = Math.min(sw - 1, Math.max(0, cx + (x + 0.5) * cw / w - 0.5));
        const x0 = Math.floor(fx), x1 = Math.min(sw - 1, x0 + 1), tx = fx - x0;
        const o = (y * w + x) * 4;
        for (let k = 0; k < 3; k++) {
          const a = px(x0, y0, k) * (1 - tx) + px(x1, y0, k) * tx;
          const b = px(x0, y1, k) * (1 - tx) + px(x1, y1, k) * tx;
          out[o + k] = Math.round(a * (1 - ty) + b * ty);
        }
        out[o + 3] = 255;
      }
    }
    return out;
  }

  // Sendetakt ab dem ersten Aufruf: fällige Blöcke inkl. Vorlauf, ohne Drift
  function pacer(now, blockMs, leadMs) {
    const bm = blockMs || 20;
    const lead = leadMs === undefined ? 60 : leadMs;
    let t0 = null;
    return {
      due() {
        const t = now();
        if (t0 === null) t0 = t;
        return Math.floor((t - t0 + lead) / bm);
      },
    };
  }

  const api = { fitImage: fitImage, pacer: pacer };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_SSTV_IMG = api;
})(typeof window !== 'undefined' ? window : globalThis);

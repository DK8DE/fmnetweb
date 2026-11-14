/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – SSTV-Encoder: RGBA-Bild -> PCM Int16 (16 kHz), VIS + Bildzeilen.
 * Phasenkontinuierlicher Oszillator; jede Segmentgrenze wird aus der exakten
 * Sollzeit berechnet, damit sich keine Rundungsfehler aufsummieren. */
'use strict';
(function (root) {
  const M = (typeof module !== 'undefined' && module.exports)
    ? (root.FMNW_SSTV_MODES || require('./sstv-modes.js')) : root.FMNW_SSTV_MODES;

  function getMode(modeId) {
    const mode = M.MODES[modeId];
    if (!mode) throw new Error('Unbekannter SSTV-Modus: ' + modeId);
    return mode;
  }

  function totalSeconds(modeId) { return getMode(modeId).durationS; }

  // Kanalwerte einer Sync-Periode p (0..255) für ch in y,y2,u,v,r,g,b,l
  function rowValues(mode, rgba, p, ch) {
    const w = mode.width;
    const out = new Float32Array(w);
    if (ch === 'l') {
      const base = p * w * 4;
      for (let x = 0; x < w; x++) {
        const i = base + x * 4;
        out[x] = 0.299 * rgba[i] + 0.587 * rgba[i + 1] + 0.114 * rgba[i + 2];
      }
      return out;
    }
    if (ch === 'r' || ch === 'g' || ch === 'b') {
      const base = p * w * 4;
      const k = ch === 'r' ? 0 : ch === 'g' ? 1 : 2;
      for (let x = 0; x < w; x++) out[x] = rgba[base + x * 4 + k];
      return out;
    }
    if (mode.color === 'pd') {
      // y: Zeile 2p, y2: Zeile 2p+1, u/v: Mittel über beide Zeilen
      const r0 = 2 * p;
      const r1 = 2 * p + 1;
      if (ch === 'y' || ch === 'y2') {
        const base = (ch === 'y' ? r0 : r1) * w * 4;
        for (let x = 0; x < w; x++) {
          const i = base + x * 4;
          out[x] = M.rgbToYuv(rgba[i], rgba[i + 1], rgba[i + 2])[0];
        }
        return out;
      }
      const k = ch === 'u' ? 1 : 2;
      for (let x = 0; x < w; x++) {
        const a = (r0 * w + x) * 4;
        const b = (r1 * w + x) * 4;
        out[x] = (M.rgbToYuv(rgba[a], rgba[a + 1], rgba[a + 2])[k]
                + M.rgbToYuv(rgba[b], rgba[b + 1], rgba[b + 2])[k]) / 2;
      }
      return out;
    }
    const y = p;
    if (ch === 'y') {
      const base = y * w * 4;
      for (let x = 0; x < w; x++) {
        const i = base + x * 4;
        out[x] = M.rgbToYuv(rgba[i], rgba[i + 1], rgba[i + 2])[0];
      }
      return out;
    }
    // Chroma: Robot36 Mittel über das Zeilenpaar, sonst die Zeile selbst
    const y0 = mode.color === 'yuv420' ? y & ~1 : y;
    const y1 = mode.color === 'yuv420' ? Math.min(y0 + 1, mode.height - 1) : y;
    const k = ch === 'u' ? 1 : 2;
    for (let x = 0; x < w; x++) {
      const a = (y0 * w + x) * 4;
      const b = (y1 * w + x) * 4;
      out[x] = (M.rgbToYuv(rgba[a], rgba[a + 1], rgba[a + 2])[k]
              + M.rgbToYuv(rgba[b], rgba[b + 1], rgba[b + 2])[k]) / 2;
    }
    return out;
  }

  function encode(modeId, rgba, opts) {
    const mode = getMode(modeId);
    const o = opts || {};
    const rate = o.rate || 16000;
    // 0,3 (≈ −10 dBFS): lautere reine Töne übersteuern Opus (SILK) nach Paketverlusten
    const amp = (o.amplitude === undefined ? 0.3 : o.amplitude) * 32767;
    if (!rgba || rgba.length !== mode.width * mode.height * 4) {
      throw new Error('Bildgröße passt nicht zum Modus ' + mode.name);
    }
    const total = Math.ceil(mode.durationS * rate);
    const pcm = new Int16Array(total);
    let n = 0;
    let phase = 0;
    let tMs = 0;
    const step = 2 * Math.PI / rate;

    function tone(f, ms) {
      tMs += ms;
      const end = Math.min(total, Math.round(tMs * rate / 1000));
      const d = f * step;
      for (; n < end; n++) {
        phase += d;
        if (phase > 2 * Math.PI) phase -= 2 * Math.PI;
        pcm[n] = Math.round(amp * Math.sin(phase));
      }
    }

    function scan(values, ms) {
      const t0 = tMs;
      tMs += ms;
      const end = Math.min(total, Math.round(tMs * rate / 1000));
      const w = values.length;
      for (; n < end; n++) {
        const pos = ((n + 0.5) * 1000 / rate - t0) / ms * w;
        const x = pos < 0 ? 0 : pos >= w ? w - 1 : Math.floor(pos);
        phase += M.freqForValue(values[x]) * step;
        if (phase > 2 * Math.PI) phase -= 2 * Math.PI;
        pcm[n] = Math.round(amp * Math.sin(phase));
      }
    }

    for (const s of M.visSegments(mode.vis, mode.visExt)) tone(s.f, s.ms);
    for (const s of mode.lead) tone(s.f, s.ms);
    for (let p = 0; p < mode.lines; p++) {
      for (const s of mode.line(p)) {
        if (s.ch) scan(rowValues(mode, rgba, p, s.ch), s.ms);
        else tone(s.f, s.ms);
      }
    }
    tone(M.F_BLACK, 1000);  // Rest bis zur vollen Sample-Zahl (end ist begrenzt)
    return pcm;
  }

  const api = { encode: encode, totalSeconds: totalSeconds };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_SSTV_ENC = api;
})(typeof window !== 'undefined' ? window : globalThis);

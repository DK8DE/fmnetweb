/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – EasyPal/HamDRM: Umtastung 16 <-> 12 kHz (3:4) und analytisches Signal (Hilbert-FIR).
 * Vorlage: Konzept QSSTV dsp/filters.cpp; Polyphasen-FIR (Kaiser-Fenster) und Hilbert-FIR neu geschrieben.
 * Beide Filter sind linearphasig und haben ganzzahlige Verzögerungen (.delay in Samples der Zielrate). */
(function (root) {
  'use strict';

  function bessel0(x) {
    let s = 1, t = 1;
    for (let k = 1; k < 60; k++) { t *= (x / (2 * k)) * (x / (2 * k)); s += t; if (t < 1e-16 * s) break; }
    return s;
  }
  const kaiser = (n, N, beta) => {          // n = 0..N-1
    const r = 2 * n / (N - 1) - 1;
    return bessel0(beta * Math.sqrt(Math.max(0, 1 - r * r))) / bessel0(beta);
  };

  // Tiefpass auf dem 48-kHz-Raster: 289 Taps (Verzögerung 144 = 36 Samples bei 12 kHz = 48 bei 16 kHz),
  // Grenze 3,95 kHz, Kaiser β = 6,5: Durchlass ≥ 0 bis 2,9 kHz, Sperre ab 5 kHz.
  const L = 289, MID = 144, FC = 3950 / 48000;
  const h = new Float64Array(L);
  for (let n = 0; n < L; n++) {
    const m = n - MID;
    h[n] = (m === 0 ? 2 * FC : Math.sin(2 * Math.PI * FC * m) / (Math.PI * m)) * kaiser(n, L, 6.5);
  }

  // Polyphasen-Umtaster: Eingang × U, Filter h (Verstärkung U), Ausgang ÷ D; Blockgrenzen sind unsichtbar.
  function Resampler(fromHz, toHz) {
    let U, D;
    if (fromHz === 16000 && toHz === 12000) { U = 3; D = 4; }
    else if (fromHz === 12000 && toHz === 16000) { U = 4; D = 3; }
    else throw new Error('Resampler: nur 16000->12000 und 12000->16000');
    this.delay = MID / D;
    this._U = U; this._D = D;
    this._buf = new Float64Array(0);   // Eingabe ab Index _base
    this._base = 0; this._n = 0; this._m = 0;
  }
  Resampler.prototype.push = function (x) {
    const U = this._U, D = this._D, taps = Math.ceil(L / U);
    const buf = new Float64Array(this._buf.length + x.length);
    buf.set(this._buf); for (let i = 0; i < x.length; i++) buf[this._buf.length + i] = x[i];
    this._n += x.length;
    const base = this._base, out = [];
    let m = this._m;
    for (;;) {
      const n = m * D, top = Math.floor(n / U);        // jüngster beteiligter Eingang
      if (top >= this._n) break;
      let acc = 0, k = n % U, i = top;
      for (; k < L && i >= 0; k += U, i--) {
        if (i >= base) acc += h[k] * buf[i - base];
        else break;
      }
      out.push(acc * U);
      m++;
    }
    this._m = m;
    // History für den nächsten Aufruf: ab Index des nächsten Ausgangs minus Filterlänge
    const keepFrom = Math.max(base, Math.floor(m * D / U) - taps - 1);
    this._buf = buf.slice(keepFrom - base); this._base = keepFrom;
    return Float32Array.from(out);
  };

  // Analytisches Signal: Hilbert-FIR ungerader Länge (255), Realteil um 127 verzögert.
  const HL = 255, HM = 127;
  const hh = new Float64Array(HL);
  for (let n = 0; n < HL; n++) {
    const m = n - HM;
    hh[n] = (m & 1) ? (2 / (Math.PI * m)) * kaiser(n, HL, 6) : 0;
  }
  function Analytic() {
    this.delay = HM;
    this._hist = new Float64Array(HL);   // letzte HL Eingänge, neuester zuletzt
  }
  Analytic.prototype.push = function (x) {
    const n = x.length, hist = this._hist;
    const buf = new Float64Array(HL + n);
    buf.set(hist); for (let i = 0; i < n; i++) buf[HL + i] = x[i];
    const out = new Float32Array(2 * n);
    for (let i = 0; i < n; i++) {
      const e = HL + i;                      // aktueller Eingang
      let im = 0;
      // Faltung Σ hh[k]·x[e-k]; hh[k] ist nur bei ungeradem (k-HM), also geradem k, ungleich null
      for (let k = 0; k < HL; k += 2) im += hh[k] * buf[e - k];
      out[2 * i] = buf[e - HM]; out[2 * i + 1] = im;
    }
    this._hist = buf.slice(n);
    return out;
  };

  const api = { Resampler: Resampler, Analytic: Analytic };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_DRM_RESAMPLE = api;
})(typeof window !== 'undefined' ? window : globalThis);

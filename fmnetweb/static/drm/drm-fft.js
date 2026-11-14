/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – EasyPal/HamDRM: FFT für Längen mit den Faktoren 2, 3 und 5.
 * Vorlage: eigene Mischradix-FFT nach Lehrbuch (rekursive Zerlegung, Zeitbereichsverschachtelung), kein QSSTV-Code.
 * Unnormiert, in place; die Rückwärtstransformation kehrt nur das Vorzeichen des Exponenten um. */
(function (root) {
  'use strict';

  const plans = new Map();
  const t = new Float64Array(8);
  const scratchRe = new Float64Array(5), scratchIm = new Float64Array(5);   // Arbeitsfelder der Radix-3/5-Butterflies (kein Allokieren je Aufruf)

  // Plan: Faktorenfolge, Drehfaktoren exp(-2πik/N) und Arbeitsfelder je N.
  function plan(N) {
    let p = plans.get(N);
    if (p) return p;
    const factors = [];
    let n = N;
    for (const f of [4, 2, 3, 5]) while (n % f === 0) { factors.push(f); n /= f; }
    if (n !== 1) throw new Error('FFT: Länge ' + N + ' hat Primfaktoren außer 2, 3, 5');
    const wr = new Float64Array(N), wi = new Float64Array(N);
    for (let k = 0; k < N; k++) { const a = -2 * Math.PI * k / N; wr[k] = Math.cos(a); wi[k] = Math.sin(a); }
    p = { N: N, factors: factors, wr: wr, wi: wi, tr: new Float64Array(N), ti: new Float64Array(N) };
    plans.set(N, p);
    return p;
  }

  // Rekursive DIT-FFT: liest n Werte ab (inR, inI, off) mit Schrittweite s, schreibt in (outR, outI, o) fortlaufend.
  // sign = +1 Vorwärts (Drehfaktoren wi), -1 rückwärts (konjugiert).
  function rec(p, level, inR, inI, off, s, outR, outI, o, n, sign) {
    if (n === 1) { outR[o] = inR[off]; outI[o] = inI[off]; return; }
    const f = p.factors[level], m = n / f;
    for (let q = 0; q < f; q++) rec(p, level + 1, inR, inI, off + q * s, s * f, outR, outI, o + q * m, m, sign);
    const wr = p.wr, wi = p.wi, step = p.N / n;     // Drehfaktor exp(-2πi·k/n) = w[k·step]
    if (f === 2) {
      for (let k = 0; k < m; k++) {
        const c = wr[k * step], d = sign * wi[k * step];
        const ar = outR[o + k], ai = outI[o + k];
        const xr = outR[o + k + m], xi = outI[o + k + m];
        const br = xr * c - xi * d, bi = xr * d + xi * c;
        outR[o + k] = ar + br; outI[o + k] = ai + bi;
        outR[o + k + m] = ar - br; outI[o + k + m] = ai - bi;
      }
    } else if (f === 4) {
      for (let k = 0; k < m; k++) {
        for (let q = 0; q < 4; q++) {
          const c = wr[(k * q * step) % p.N], d = sign * wi[(k * q * step) % p.N];
          const xr = outR[o + k + q * m], xi = outI[o + k + q * m];
          t[2 * q] = xr * c - xi * d; t[2 * q + 1] = xr * d + xi * c;
        }
        const s0r = t[0] + t[4], s0i = t[1] + t[5], d0r = t[0] - t[4], d0i = t[1] - t[5];
        const s1r = t[2] + t[6], s1i = t[3] + t[7], d1r = t[2] - t[6], d1i = t[3] - t[7];
        // ·(-i·sign): (a+bi)·(-i) = b - ai
        const jr = sign * d1i, ji = -sign * d1r;
        outR[o + k] = s0r + s1r; outI[o + k] = s0i + s1i;
        outR[o + k + m] = d0r + jr; outI[o + k + m] = d0i + ji;
        outR[o + k + 2 * m] = s0r - s1r; outI[o + k + 2 * m] = s0i - s1i;
        outR[o + k + 3 * m] = d0r - jr; outI[o + k + 3 * m] = d0i - ji;
      }
    } else {
      // allgemeiner Butterfly für 3 und 5 (O(f²) je Spalte)
      const tr = scratchRe, ti = scratchIm;
      for (let k = 0; k < m; k++) {
        for (let q = 0; q < f; q++) {
          const idx = (k * q * step) % p.N;
          const c = wr[idx], d = sign * wi[idx];
          const xr = outR[o + k + q * m], xi = outI[o + k + q * m];
          tr[q] = xr * c - xi * d; ti[q] = xr * d + xi * c;
        }
        for (let r = 0; r < f; r++) {
          let sr = 0, si = 0;
          for (let q = 0; q < f; q++) {
            const idx = ((q * r) % f) * (p.N / f);
            const c = wr[idx], d = sign * wi[idx];
            sr += tr[q] * c - ti[q] * d; si += tr[q] * d + ti[q] * c;
          }
          outR[o + k + r * m] = sr; outI[o + k + r * m] = si;
        }
      }
    }
  }

  function fft(re, im, inverse) {
    const N = re.length;
    if (im.length !== N) throw new Error('FFT: re und im müssen gleich lang sein');
    if (N <= 1) return;
    const p = plan(N);
    rec(p, 0, re, im, 0, 1, p.tr, p.ti, 0, N, inverse ? -1 : 1);
    re.set(p.tr); im.set(p.ti);
  }

  const api = { fft: fft };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_DRM_FFT = api;
})(typeof window !== 'undefined' ? window : globalThis);

/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* Senden: Mikrofon (sampleRate des AudioContext) -> Tiefpass -> 16 kHz,
 * Blöcke zu genau 320 Samples Int16 (20 ms) an den Hauptthread.
 * Nur aktiv, solange der Hauptthread {active:true} gemeldet hat. */
'use strict';

const OUT_RATE = 16000;
const BLOCK = 320;

function lowpass(fs, fc, q) {
  const w0 = 2 * Math.PI * fc / fs;
  const cs = Math.cos(w0);
  const alpha = Math.sin(w0) / (2 * q);
  const a0 = 1 + alpha;
  return {
    b0: (1 - cs) / 2 / a0, b1: (1 - cs) / a0, b2: (1 - cs) / 2 / a0,
    a1: -2 * cs / a0, a2: (1 - alpha) / a0,
    x1: 0, x2: 0, y1: 0, y2: 0,
  };
}

function biquad(s, x) {
  const y = s.b0 * x + s.b1 * s.x1 + s.b2 * s.x2 - s.a1 * s.y1 - s.a2 * s.y2;
  s.x2 = s.x1; s.x1 = x;
  s.y2 = s.y1; s.y1 = y;
  return y;
}

class TxCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.active = false;
    this.ratio = sampleRate / OUT_RATE;   // Eingangssamples pro Ausgangssample
    // Zwei Biquads (4. Ordnung) knapp unter der neuen Nyquist-Frequenz (8 kHz).
    this.filter = this.ratio > 1.0001;
    const fc = Math.min(7000, sampleRate * 0.45);
    this.f1 = lowpass(sampleRate, fc, 0.5412);
    this.f2 = lowpass(sampleRate, fc, 1.3066);
    this.pos = 0;        // Position des nächsten Ausgangssamples relativ zum aktuellen Eingang
    this.prev = 0;       // letztes gefiltertes Eingangssample
    this.block = new Int16Array(BLOCK);
    this.fill = 0;
    this.sum = 0;
    this.port.onmessage = (ev) => {
      const d = ev.data || {};
      if (typeof d.active === 'boolean') {
        this.active = d.active;
        this.fill = 0;
        this.sum = 0;
      }
    };
  }

  emit(v) {
    if (v > 1) v = 1; else if (v < -1) v = -1;
    this.block[this.fill++] = v < 0 ? v * 32768 : v * 32767;
    this.sum += v * v;
    if (this.fill === BLOCK) {
      const level = Math.sqrt(this.sum / BLOCK);
      const pcm = this.block.buffer;
      this.port.postMessage({ pcm, level }, [pcm]);
      this.block = new Int16Array(BLOCK);
      this.fill = 0;
      this.sum = 0;
    }
  }

  process(inputs) {
    const inp = inputs[0];
    const x = inp && inp[0];
    if (!x) return true;
    for (let i = 0; i < x.length; i++) {
      let s = x[i];
      if (this.filter) s = biquad(this.f2, biquad(this.f1, s));
      // Lineare Interpolation zwischen prev (t = -1) und s (t = 0)
      while (this.pos <= 0) {
        if (this.active) this.emit(this.prev + (s - this.prev) * (1 + this.pos));
        this.pos += this.ratio;
      }
      this.pos -= 1;
      this.prev = s;
    }
    return true;
  }
}

registerProcessor('tx-capture', TxCapture);

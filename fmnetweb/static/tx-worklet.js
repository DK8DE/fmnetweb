/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* Senden: Mikrofon (sampleRate des AudioContext) -> Hochpass/Tiefpass ->
 * Kaiser-FIR-Tiefpass -> 16 kHz, Blöcke zu genau 320 Samples Int16 (20 ms)
 * an den Hauptthread. Nur aktiv, solange der Hauptthread {active:true} gemeldet hat.
 * 48 kHz läuft als Polyphase 3:1, andere Raten als gebrochene FIR-Umrechnung.
 * Hochpass und Tiefpass kommen als {type:'filter', highpass, lowpass}. */
'use strict';

const OUT_RATE = 16000;
const BLOCK = 320;
const CUTOFF_HZ = 7200;
const KAISER_BETA = 8;

function bessel0(x) {
  let s = 1, t = 1;
  for (let k = 1; k < 40; k++) {
    t *= (x / (2 * k)) * (x / (2 * k));
    s += t;
    if (t < 1e-16 * s) break;
  }
  return s;
}

function kaiser(n, N, beta) {
  const r = 2 * n / (N - 1) - 1;
  return bessel0(beta * Math.sqrt(Math.max(0, 1 - r * r))) / bessel0(beta);
}

function kaiserAt(t, half, beta) {
  const a = Math.abs(t) / half;
  if (a >= 1) return 0;
  return bessel0(beta * Math.sqrt(1 - a * a)) / bessel0(beta);
}

function designLowpass(fs, fcHz, taps, beta) {
  const h = new Float64Array(taps);
  const mid = (taps - 1) / 2;
  const fc = Math.min(fcHz, fs * 0.45) / fs;
  let sum = 0;
  for (let n = 0; n < taps; n++) {
    const m = n - mid;
    const sinc = m === 0 ? 2 * fc : Math.sin(2 * Math.PI * fc * m) / (Math.PI * m);
    h[n] = sinc * kaiser(n, taps, beta);
    sum += h[n];
  }
  if (sum !== 0) {
    for (let n = 0; n < taps; n++) h[n] /= sum;
  }
  return h;
}

function sincLp(t, fc) {
  if (Math.abs(t) < 1e-12) return 2 * fc;
  return Math.sin(2 * Math.PI * fc * t) / (Math.PI * t);
}

class PolyDecim {
  constructor(factor, h) {
    this.factor = factor;
    this.h = h;
    this.taps = h.length;
    this.buf = new Float32Array(this.taps);
    this.reset();
  }
  reset() {
    this.buf.fill(0);
    this.n = 0;
    this.mod = 0;
  }
  push(x, emit) {
    this.buf[this.n % this.taps] = x;
    this.n++;
    this.mod++;
    if (this.mod < this.factor) return;
    this.mod = 0;
    let acc = 0;
    const newest = this.n - 1;
    for (let k = 0; k < this.taps; k++) {
      const idx = newest - k;
      if (idx < 0) break;
      acc += this.h[k] * this.buf[idx % this.taps];
    }
    emit(acc);
  }
}

class FracFir {
  constructor(inRate, outRate) {
    this.ratio = inRate / outRate;
    this.fc = Math.min(CUTOFF_HZ, Math.min(inRate, outRate) * 0.45) / inRate;
    this.half = 32;
    this.beta = KAISER_BETA;
    this.reset();
  }
  reset() {
    this.x = [];
    this.base = 0;
    this.inCount = 0;
    this.outCount = 0;
  }
  sampleAt(i) {
    if (i < this.base || i >= this.inCount) return 0;
    return this.x[i - this.base];
  }
  interp(pos) {
    let acc = 0, wsum = 0;
    const i0 = Math.ceil(pos - this.half);
    const i1 = Math.floor(pos + this.half);
    for (let i = i0; i <= i1; i++) {
      const t = pos - i;
      const w = sincLp(t, this.fc) * kaiserAt(t, this.half, this.beta);
      acc += this.sampleAt(i) * w;
      wsum += w;
    }
    return wsum !== 0 ? acc / wsum : 0;
  }
  push(x, emit) {
    this.x.push(x);
    this.inCount++;
    while (true) {
      const pos = this.outCount * this.ratio;
      if (pos + this.half >= this.inCount) break;
      emit(this.interp(pos));
      this.outCount++;
    }
    const keep = Math.max(0, Math.floor(this.outCount * this.ratio) - this.half - 2);
    if (keep > this.base) {
      this.x.splice(0, keep - this.base);
      this.base = keep;
    }
  }
}

const HP_Q = [0.541196100146197, 1.3065629648763766];

function makeBiquad(kind, fs, freq, q) {
  const ny = fs * 0.45;
  const f0 = Math.max(20, Math.min(ny, Number(freq) || (kind === 'hp' ? 80 : 7000)));
  const w0 = 2 * Math.PI * f0 / fs;
  const cos = Math.cos(w0);
  const sin = Math.sin(w0);
  const alpha = sin / (2 * q);
  let b0, b1, b2;
  if (kind === 'hp') {
    b0 = (1 + cos) / 2;
    b1 = -(1 + cos);
    b2 = (1 + cos) / 2;
  } else {
    b0 = (1 - cos) / 2;
    b1 = 1 - cos;
    b2 = (1 - cos) / 2;
  }
  const a0 = 1 + alpha;
  return {
    b0: b0 / a0, b1: b1 / a0, b2: b2 / a0,
    a1: (-2 * cos) / a0, a2: (1 - alpha) / a0,
    z1: 0, z2: 0,
  };
}

function biquadStep(f, x) {
  const y = f.b0 * x + f.z1;
  f.z1 = f.b1 * x - f.a1 * y + f.z2;
  f.z2 = f.b2 * x - f.a2 * y;
  return y;
}

class VoiceFilter {
  constructor(fs, hp, lp) {
    this.fs = fs;
    this.stages = [];
    this.set(hp, lp);
  }
  set(hp, lp) {
    let high = Math.round(Number(hp));
    let low = Math.round(Number(lp));
    if (!isFinite(high)) high = 80;
    if (!isFinite(low)) low = 7000;
    high = Math.max(40, Math.min(400, high));
    low = Math.max(2500, Math.min(7500, low));
    if (high >= low) { high = 80; low = 7000; }
    this.stages = [];
    for (const q of HP_Q) this.stages.push(makeBiquad('hp', this.fs, high, q));
    for (const q of HP_Q) this.stages.push(makeBiquad('lp', this.fs, low, q));
  }
  reset() {
    for (const s of this.stages) { s.z1 = 0; s.z2 = 0; }
  }
  process(x) {
    let y = x;
    for (const s of this.stages) y = biquadStep(s, y);
    return y;
  }
}

class TxCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.active = false;
    this.block = new Int16Array(BLOCK);
    this.fill = 0;
    this.sum = 0;
    this.rs = null;
    this.voice = new VoiceFilter(sampleRate, 80, 7000);
    if (sampleRate === OUT_RATE) {
      this.mode = 'copy';
    } else if (sampleRate === 48000) {
      this.mode = 'poly';
      this.rs = new PolyDecim(3, designLowpass(48000, CUTOFF_HZ, 75, KAISER_BETA));
    } else {
      this.mode = 'frac';
      this.rs = new FracFir(sampleRate, OUT_RATE);
    }
    this.port.onmessage = (ev) => {
      const d = ev.data || {};
      if (d && d.type === 'filter') {
        this.voice.set(d.highpass, d.lowpass);
        return;
      }
      if (typeof d.active === 'boolean') {
        this.active = d.active;
        this.fill = 0;
        this.sum = 0;
        this.voice.reset();
        if (this.rs) this.rs.reset();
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
    if (!this.active) return true;
    if (this.mode === 'copy') {
      for (let i = 0; i < x.length; i++) this.emit(this.voice.process(x[i]));
      return true;
    }
    for (let i = 0; i < x.length; i++) this.rs.push(this.voice.process(x[i]), (v) => this.emit(v));
    return true;
  }
}

registerProcessor('tx-capture', TxCapture);

/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* Empfang: PCM 16 kHz/16 bit aus dem WebSocket in einen Ringpuffer (2 s),
 * per Kaiser-FIR auf die Abtastrate des AudioContext hochgerechnet,
 * danach Hochpass und Tiefpass. Wiedergabe startet erst bei Zielfüllstand
 * (rx_buffer_ms); bei Unterlauf Stille und erneutes Vorpuffern; über Ziel
 * + 200 ms werden die ältesten Samples bis auf den Zielstand verworfen.
 * Hochpass und Tiefpass kommen als {type:'filter', highpass, lowpass}. */
'use strict';

const IN_RATE = 16000;
const CAPACITY = IN_RATE * 2;          // 2 s
const OVERFLOW_MARGIN = IN_RATE * 0.2; // 200 ms
const CUTOFF_HZ = 7200;
const KAISER_BETA = 8;
const HALF = 32;

function bessel0(x) {
  let s = 1, t = 1;
  for (let k = 1; k < 40; k++) {
    t *= (x / (2 * k)) * (x / (2 * k));
    s += t;
    if (t < 1e-16 * s) break;
  }
  return s;
}

function kaiserAt(t, half, beta) {
  const a = Math.abs(t) / half;
  if (a >= 1) return 0;
  return bessel0(beta * Math.sqrt(1 - a * a)) / bessel0(beta);
}

function sincLp(t, fc) {
  if (Math.abs(t) < 1e-12) return 2 * fc;
  return Math.sin(2 * Math.PI * fc * t) / (Math.PI * t);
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

class RxPlayer extends AudioWorkletProcessor {
  constructor() {
    super();
    this.buf = new Float32Array(CAPACITY);
    this.w = 0;          // Anzahl geschriebener Samples (gesamt)
    this.r = 0;          // Leseposition (gesamt, mit Nachkommaanteil)
    this.step = IN_RATE / sampleRate;
    this.fc = Math.min(CUTOFF_HZ, IN_RATE * 0.45) / IN_RATE;
    this.target = Math.round(IN_RATE * 0.12);
    this.playing = false;
    this.voice = new VoiceFilter(sampleRate, 80, 7000);
    this.port.onmessage = (ev) => this.onMessage(ev.data);
  }

  onMessage(d) {
    if (d instanceof ArrayBuffer) {
      this.push(new Int16Array(d, 0, d.byteLength >> 1));
    } else if (d && d.type === 'config') {
      const ms = Math.max(20, Math.min(1500, Number(d.bufferMs) || 120));
      this.target = Math.round(IN_RATE * ms / 1000);
    } else if (d && d.type === 'filter') {
      this.voice.set(d.highpass, d.lowpass);
    } else if (d && d.type === 'flush') {
      this.r = this.w;
      this.playing = false;
      this.voice.reset();
    }
  }

  push(pcm) {
    const n = pcm.length;
    for (let i = 0; i < n; i++) {
      this.buf[(this.w + i) % CAPACITY] = pcm[i] / 32768;
    }
    this.w += n;
    // Puffer voll: Älteste Samples überschreiben bedeutet Leseposition nachziehen.
    if (this.w - this.r > CAPACITY - 1) this.r = this.w - (CAPACITY - 1);
    // Zu viel Verzögerung: auf Zielstand kürzen.
    if (this.w - this.r > this.target + OVERFLOW_MARGIN) this.r = this.w - this.target;
  }

  sampleAt(k) {
    if (k < 0 || k >= this.w) return 0;
    if (this.w > CAPACITY && k <= this.w - CAPACITY) return 0;
    return this.buf[k % CAPACITY];
  }

  firAt(pos) {
    let acc = 0, wsum = 0;
    const i0 = Math.ceil(pos - HALF);
    const i1 = Math.floor(pos + HALF);
    for (let k = i0; k <= i1; k++) {
      const t = pos - k;
      const w = sincLp(t, this.fc) * kaiserAt(t, HALF, KAISER_BETA);
      acc += this.sampleAt(k) * w;
      wsum += w;
    }
    return wsum !== 0 ? acc / wsum : 0;
  }

  process(inputs, outputs) {
    const out = outputs[0];
    const ch0 = out[0];
    if (!ch0) return true;
    const n = ch0.length;
    for (let i = 0; i < n; i++) {
      if (!this.playing) {
        if (this.w - this.r >= this.target) {
          this.playing = true;
        } else {
          ch0[i] = 0;
          continue;
        }
      }
      if (Math.floor(this.r) >= this.w) {
        // Unterlauf: Stille und erneut vorpuffern
        this.playing = false;
        this.r = Math.max(this.r, this.w);
        ch0[i] = 0;
        continue;
      }
      ch0[i] = this.voice.process(this.firAt(this.r));
      this.r += this.step;
    }
    for (let c = 1; c < out.length; c++) out[c].set(ch0);
    return true;
  }
}

registerProcessor('rx-player', RxPlayer);

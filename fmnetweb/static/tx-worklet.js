/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* Senden: Mikrofon (sampleRate des AudioContext) -> Hochpass/Tiefpass ->
 * Noise Gate -> Kompressor -> Ausgang für die Pegelanzeige, und bei
 * {active:true} Kaiser-FIR-Tiefpass -> 16 kHz, Blöcke zu genau
 * 320 Samples Int16 (20 ms) an den Hauptthread. 48 kHz läuft als Polyphase 3:1,
 * andere Raten als gebrochene FIR-Umrechnung.
 * Hochpass und Tiefpass kommen als {type:'filter', highpass, lowpass}.
 * Der 5-Band-EQ kommt als {type:'eq', on, bands}.
 * Gate und Kompressor kommen als {type:'dyn', gate, gateDb, comp, compDb, ratio, outDb}.
 *
 * Läuft im Ton-Thread des Browsers, auch auf Raspberry Pi 3/4: Filter-
 * gewichte nur im Konstruktor berechnen, in process() nur Tabellen lesen
 * (siehe docs/ENTWICKLUNG.md). tests/test_resample.js prüft das. */
'use strict';

// Kompressor: Zielverstärkung alle 32 Samples (0,7 ms bei 48 kHz) neu.
const COMP_CTRL = 32;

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

/* Filtertabelle für die gebrochene Umrechnung: PHASES+1 Zeilen zu je 2*half
 * Gewichten, jede Zeile auf Summe 1 normiert. Zeile p gilt für den Bruchteil
 * p/PHASES; dazwischen wird linear gemischt. Wird EINMAL im Konstruktor
 * berechnet: sin() und Bessel-Reihen haben in process() nichts zu suchen
 * (siehe docs/ENTWICKLUNG.md, „Ton-Thread“). */
const PHASES = 256;

function makeFracTable(fc, half, beta) {
  const taps = 2 * half;
  const table = new Float32Array((PHASES + 1) * taps);
  for (let p = 0; p <= PHASES; p++) {
    const frac = p / PHASES;
    const row = p * taps;
    let sum = 0;
    for (let j = 0; j < taps; j++) {
      const t = frac + half - 1 - j;   // Abstand zwischen Lesestelle und Sample
      const w = sincLp(t, fc) * kaiserAt(t, half, beta);
      table[row + j] = w;
      sum += w;
    }
    if (sum !== 0) for (let j = 0; j < taps; j++) table[row + j] /= sum;
  }
  return table;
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
    this.table = makeFracTable(this.fc, this.half, this.beta);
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
    const half = this.half;
    const taps = 2 * half;
    const base = Math.floor(pos);
    const p = (pos - base) * PHASES;
    const pi = Math.floor(p);
    const a = p - pi;
    const t = this.table;
    const r0 = pi * taps;
    const r1 = r0 + taps;
    const k0 = base - half + 1;
    let acc = 0;
    for (let j = 0; j < taps; j++) {
      const w0 = t[r0 + j];
      acc += this.sampleAt(k0 + j) * (w0 + a * (t[r1 + j] - w0));
    }
    return acc;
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

function dbToLin(db) {
  return Math.pow(10, Number(db) / 20);
}

function dynCoeff(fs, seconds) {
  const tau = Math.max(0.0005, Number(seconds) || 0.01);
  return Math.exp(-1 / (tau * fs));
}

function dynClamp(value, fallback, lo, hi, step) {
  const n = Number(value);
  if (!isFinite(n)) return fallback;
  const snapped = step ? Math.round(n / step) * step : Math.round(n);
  return Math.max(lo, Math.min(hi, snapped));
}

class TxDynamics {
  constructor(fs) {
    this.fs = fs || 48000;
    this.set({});
    this.reset();
  }
  set(prefs) {
    const src = prefs || {};
    this.gateOn = src.gate === true;
    this.compOn = src.comp === true;
    this.gateLin = dbToLin(dynClamp(src.gateDb, -45, -60, -20, 1));
    this.compDb = dynClamp(src.compDb, -18, -40, 0, 1);
    this.ratio = dynClamp(src.ratio, 3, 1, 8, 0.5);
    this.outLin = dbToLin(dynClamp(src.outDb, 0, -12, 12, 1));
    this.compThr = dbToLin(this.compDb);
    this.compExp = this.ratio > 1 ? 1 - 1 / this.ratio : 0;
    this.compTick = 0;
    this.gateAtk = dynCoeff(this.fs, dynClamp(src.gateMs, 2, 1, 50, 1) / 1000);
    this.gateRel = dynCoeff(this.fs, 0.040);
    this.holdN = Math.max(1, Math.round(this.fs * 0.200));
    const lookN = Math.max(1, Math.round(this.fs * 0.020));
    if (!this.look || this.look.length !== lookN) {
      this.look = new Float32Array(lookN);
      this.lookI = 0;
      this.lookFill = 0;
    }
    this.envAtk = dynCoeff(this.fs, 0.003);
    this.envRel = dynCoeff(this.fs, 0.050);
    this.compAtk = dynCoeff(this.fs, 0.005);
    this.compRel = dynCoeff(this.fs, 0.100);
  }
  reset() {
    this.env = 0;
    this.gateGain = this.gateOn ? 0 : 1;
    this.hold = 0;
    this.compEnv = 0;
    this.compGain = 1;
    this.compTick = 0;
    this.compWant = this.outLin;
    this.lookI = 0;
    this.lookFill = 0;
    this.meter = 0;
    if (this.look) this.look.fill(0);
  }
  // Wie 20*log10: über der Schwelle (1 - 1/ratio) dB je dB zurück, dann Ausgangspegel.
  compTarget(env) {
    if (this.compExp <= 0 || env <= this.compThr) return this.outLin;
    return this.outLin * Math.pow(this.compThr / env, this.compExp);
  }
  follow(prev, sample, atk, rel) {
    const a = Math.abs(sample);
    const c = a > prev ? atk : rel;
    return c * prev + (1 - c) * a;
  }
  process(x) {
    let y = x;
    let meter = x;
    if (this.gateOn) {
      this.env = this.follow(this.env, x, this.envAtk, this.envRel);
      if (this.env >= this.gateLin) this.hold = this.holdN;
      else if (this.hold > 0) this.hold--;
      const want = this.hold > 0 ? 1 : 0;
      const c = want > this.gateGain ? this.gateAtk : this.gateRel;
      this.gateGain = c * this.gateGain + (1 - c) * want;
      const delayed = this.lookFill >= this.look.length ? this.look[this.lookI] : 0;
      this.look[this.lookI] = x;
      this.lookI = (this.lookI + 1) % this.look.length;
      if (this.lookFill < this.look.length) this.lookFill++;
      y = delayed * this.gateGain;
      // Die Anzeige folgt dem aktuellen Ton, nicht der 20-ms-Vorausschau.
      meter = x * this.gateGain;
      if (this.gateGain < 0.5) {
        this.compEnv = 0;
        this.compGain = this.outLin;
      }
    }
    if (this.compOn) {
      this.compEnv = this.follow(this.compEnv, y, this.compAtk, this.compRel);
      // Zielverstärkung nur alle COMP_CTRL Samples neu: pow ist im Ton-Thread
      // zu teuer für jedes Sample (Raspberry Pi 3, docs/ENTWICKLUNG.md).
      if (--this.compTick <= 0) {
        this.compTick = COMP_CTRL;
        this.compWant = this.compTarget(this.compEnv);
      }
      const want = this.compWant;
      const c = want < this.compGain ? this.compAtk : this.compRel;
      this.compGain = c * this.compGain + (1 - c) * want;
      y *= this.compGain;
      meter *= this.compGain;
    }
    if (y > 1) y = 1;
    else if (y < -1) y = -1;
    if (meter > 1) meter = 1;
    else if (meter < -1) meter = -1;
    this.meter = meter;
    return y;
  }
}

function eqClamp(value, fallback, lo, hi) {
  const n = Number(value);
  if (!isFinite(n)) return fallback;
  return Math.max(lo, Math.min(hi, n));
}

function makePeak(fs, hz, db, q) {
  const f0 = Math.max(20, Math.min(fs * 0.45, eqClamp(hz, 1000, 60, 7000)));
  const gain = eqClamp(db, 0, -15, 15);
  const qq = Math.max(0.2, eqClamp(q, 1.4, 0.3, 8));
  const a = Math.pow(10, gain / 40);
  const w0 = 2 * Math.PI * f0 / fs;
  const cos = Math.cos(w0);
  const sin = Math.sin(w0);
  const alpha = sin / (2 * qq);
  const a0 = 1 + alpha / a;
  return {
    b0: (1 + alpha * a) / a0, b1: (-2 * cos) / a0, b2: (1 - alpha * a) / a0,
    a1: (-2 * cos) / a0, a2: (1 - alpha / a) / a0,
    z1: 0, z2: 0,
  };
}

class TxEq {
  constructor(fs) {
    this.fs = fs || 48000;
    this.set({});
  }
  set(prefs) {
    const src = prefs || {};
    this.on = src.on === true;
    this.stages = [];
    if (!this.on) return;
    const bands = Array.isArray(src.bands) ? src.bands : [];
    for (let i = 0; i < bands.length && i < 5; i++) {
      const b = bands[i] || {};
      const db = eqClamp(b.db, 0, -15, 15);
      if (!db) continue;
      this.stages.push(makePeak(this.fs, b.hz, db, b.q));
    }
  }
  reset() {
    for (let i = 0; i < this.stages.length; i++) {
      this.stages[i].z1 = 0;
      this.stages[i].z2 = 0;
    }
  }
  process(x) {
    if (!this.on || !this.stages.length) return x;
    let y = x;
    for (let i = 0; i < this.stages.length; i++) y = biquadStep(this.stages[i], y);
    if (y > 1) y = 1;
    else if (y < -1) y = -1;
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
    this.eq = new TxEq(sampleRate);
    this.dyn = new TxDynamics(sampleRate);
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
      if (d && d.type === 'eq') {
        this.eq.set(d);
        return;
      }
      if (d && d.type === 'dyn') {
        this.dyn.set(d);
        return;
      }
      if (typeof d.active === 'boolean') {
        this.active = d.active;
        this.fill = 0;
        this.sum = 0;
        this.voice.reset();
        this.eq.reset();
        this.dyn.reset();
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

  process(inputs, outputs) {
    const inp = inputs[0];
    const x = inp && inp[0];
    const out = outputs && outputs[0] && outputs[0][0];
    if (!x) {
      if (out) out.fill(0);
      return true;
    }
    // Immer filtern und gaten, damit die Pegelanzeige dem Noise Gate folgt.
    // Gesendet wird nur, solange active gesetzt ist.
    if (this.mode === 'copy') {
      for (let i = 0; i < x.length; i++) {
        const y = this.dyn.process(this.eq.process(this.voice.process(x[i])));
        if (out) out[i] = this.dyn.meter;
        if (this.active) this.emit(y);
      }
      return true;
    }
    for (let i = 0; i < x.length; i++) {
      const y = this.dyn.process(this.eq.process(this.voice.process(x[i])));
      if (out) out[i] = this.dyn.meter;
      if (this.active) this.rs.push(y, (v) => this.emit(v));
    }
    return true;
  }
}

registerProcessor('tx-capture', TxCapture);

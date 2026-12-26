/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* Mikrofon-Test: Noise Gate und Kompressor wie beim Senden, ohne Senden. */
'use strict';

// Kompressor: Zielverstärkung alle 32 Samples (0,7 ms bei 48 kHz) neu.
const COMP_CTRL = 32;

function dbToLin(db) {
  return Math.pow(10, Number(db) / 20);
}

function coeff(fs, seconds) {
  const tau = Math.max(0.0005, Number(seconds) || 0.01);
  return Math.exp(-1 / (tau * fs));
}

function clampNum(value, fallback, lo, hi, step) {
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
    this.gateLin = dbToLin(clampNum(src.gateDb, -45, -60, -20, 1));
    this.compDb = clampNum(src.compDb, -18, -40, 0, 1);
    this.ratio = clampNum(src.ratio, 3, 1, 8, 0.5);
    this.outLin = dbToLin(clampNum(src.outDb, 0, -12, 12, 1));
    this.compThr = dbToLin(this.compDb);
    this.compExp = this.ratio > 1 ? 1 - 1 / this.ratio : 0;
    this.compTick = 0;
    this.gateAtk = coeff(this.fs, clampNum(src.gateMs, 2, 1, 50, 1) / 1000);
    this.gateRel = coeff(this.fs, 0.040);
    this.holdN = Math.max(1, Math.round(this.fs * 0.200));
    const lookN = Math.max(1, Math.round(this.fs * 0.020));
    if (!this.look || this.look.length !== lookN) {
      this.look = new Float32Array(lookN);
      this.lookI = 0;
      this.lookFill = 0;
    }
    this.envAtk = coeff(this.fs, 0.003);
    this.envRel = coeff(this.fs, 0.050);
    this.compAtk = coeff(this.fs, 0.005);
    this.compRel = coeff(this.fs, 0.100);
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

function peakStep(f, x) {
  const y = f.b0 * x + f.z1;
  f.z1 = f.b1 * x - f.a1 * y + f.z2;
  f.z2 = f.b2 * x - f.a2 * y;
  return y;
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
  process(x) {
    if (!this.on || !this.stages.length) return x;
    let y = x;
    for (let i = 0; i < this.stages.length; i++) y = peakStep(this.stages[i], y);
    if (y > 1) y = 1;
    else if (y < -1) y = -1;
    return y;
  }
}

class TxDynPreview extends AudioWorkletProcessor {
  constructor() {
    super();
    this.eq = new TxEq(sampleRate);
    this.dyn = new TxDynamics(sampleRate);
    this.port.onmessage = (ev) => {
      const d = ev.data || {};
      if (d && d.type === 'eq') this.eq.set(d);
      if (d && d.type === 'dyn') this.dyn.set(d);
    };
  }
  process(inputs, outputs) {
    const inp = inputs[0] && inputs[0][0];
    const out = outputs[0] && outputs[0][0];
    if (!out) return true;
    if (!inp) {
      out.fill(0);
      return true;
    }
    for (let i = 0; i < out.length; i++) {
      this.dyn.process(this.eq.process(inp[i] || 0));
      out[i] = this.dyn.meter;
    }
    return true;
  }
}

registerProcessor('tx-dyn-preview', TxDynPreview);

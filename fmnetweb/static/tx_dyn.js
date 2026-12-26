/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* Noise Gate und Kompressor für den Sendeton. Werte liegen im Cookie dieses Browsers. */
'use strict';

// Kompressor: Zielverstärkung alle 32 Samples (0,7 ms bei 48 kHz) neu.
const COMP_CTRL = 32;
(function (root) {
  const COOKIE = 'fmnw-txdyn';
  const MAX_AGE = 31536000;
  const GATE_MIN = -60, GATE_MAX = -20, GATE_DEF = -45;
  const ATK_MIN = 1, ATK_MAX = 50, ATK_DEF = 2;
  const COMP_MIN = -40, COMP_MAX = 0, COMP_DEF = -18;
  const RATIO_MIN = 1, RATIO_MAX = 8, RATIO_DEF = 3;
  const OUT_MIN = -12, OUT_MAX = 12, OUT_DEF = 0;

  function defaults() {
    return {
      gate: false, gateDb: GATE_DEF, gateMs: ATK_DEF,
      comp: false, compDb: COMP_DEF, ratio: RATIO_DEF, outDb: OUT_DEF,
    };
  }

  function clampNum(value, fallback, lo, hi, step) {
    const n = Number(value);
    if (!isFinite(n)) return fallback;
    const snapped = step ? Math.round(n / step) * step : Math.round(n);
    return Math.max(lo, Math.min(hi, snapped));
  }

  function normalize(prefs) {
    const out = defaults();
    const src = prefs || {};
    out.gate = src.gate === true;
    out.comp = src.comp === true;
    out.gateDb = clampNum(src.gateDb, GATE_DEF, GATE_MIN, GATE_MAX, 1);
    out.gateMs = clampNum(src.gateMs, ATK_DEF, ATK_MIN, ATK_MAX, 1);
    out.compDb = clampNum(src.compDb, COMP_DEF, COMP_MIN, COMP_MAX, 1);
    out.ratio = clampNum(src.ratio, RATIO_DEF, RATIO_MIN, RATIO_MAX, 0.5);
    out.outDb = clampNum(src.outDb, OUT_DEF, OUT_MIN, OUT_MAX, 1);
    return out;
  }

  function serialize(prefs) {
    const p = normalize(prefs);
    return [
      'g' + (p.gate ? '1' : '0'),
      't' + p.gateDb,
      'a' + p.gateMs,
      'c' + (p.comp ? '1' : '0'),
      's' + p.compDb,
      'r' + p.ratio,
      'o' + p.outDb,
    ].join('.');
  }

  function parse(raw) {
    const out = defaults();
    if (!raw) return out;
    let text = String(raw);
    try { text = decodeURIComponent(text); } catch (e) { /* unverändert */ }
    const parts = text.split('.');
    const map = {};
    for (const part of parts) {
      if (!part) continue;
      map[part.charAt(0)] = part.slice(1);
    }
    if (map.g === '1' || map.g === '0') out.gate = map.g === '1';
    if (map.c === '1' || map.c === '0') out.comp = map.c === '1';
    if (map.t !== undefined) out.gateDb = map.t;
    if (map.a !== undefined) out.gateMs = map.a;
    if (map.s !== undefined) out.compDb = map.s;
    if (map.r !== undefined) out.ratio = map.r;
    if (map.o !== undefined) out.outDb = map.o;
    return normalize(out);
  }

  function cookieValue(header) {
    const src = String(header || '');
    const parts = src.split(';');
    for (const part of parts) {
      const it = part.trim();
      if (it.indexOf(COOKIE + '=') === 0) return it.slice(COOKIE.length + 1);
    }
    return '';
  }

  function readFrom(header) {
    return parse(cookieValue(header));
  }

  function cookieLine(prefs, secure) {
    let line = COOKIE + '=' + encodeURIComponent(serialize(prefs))
      + '; Path=/; Max-Age=' + MAX_AGE + '; SameSite=Lax';
    if (secure) line += '; Secure';
    return line;
  }

  const OFF = 'fmnw-txdyn-off';

  // Nach einem Update gilt wieder die Vorgabe: Gate und Kompressor aus.
  // Schwelle, Attack, Verhältnis und Ausgangspegel bleiben erhalten.
  function defaultOff(prefs) {
    const p = normalize(prefs);
    try {
      if (!root.localStorage || root.localStorage.getItem(OFF) === '1') return p;
      p.gate = false;
      p.comp = false;
      root.localStorage.setItem(OFF, '1');
      writeCookie(p);
    } catch (e) { /* ohne Speicher bleibt das Cookie */ }
    return p;
  }

  function readCookie() {
    try { return defaultOff(readFrom(root.document && root.document.cookie)); } catch (e) { return defaults(); }
  }

  function writeCookie(prefs) {
    const secure = !!(root.location && root.location.protocol === 'https:');
    try { root.document.cookie = cookieLine(prefs, secure); } catch (e) { /* ohne Cookie */ }
    return normalize(prefs);
  }

  function dbToLin(db) {
    return Math.pow(10, Number(db) / 20);
  }

  function coeff(fs, seconds) {
    const tau = Math.max(0.0005, Number(seconds) || 0.01);
    return Math.exp(-1 / (tau * fs));
  }

  class TxDynamics {
    constructor(fs) {
      this.fs = fs || 48000;
      this.set(defaults());
      this.reset();
    }
    set(prefs) {
      const p = normalize(prefs);
      this.gateOn = p.gate;
      this.compOn = p.comp;
      this.gateLin = dbToLin(p.gateDb);
      this.compDb = p.compDb;
      this.ratio = p.ratio;
      this.outLin = dbToLin(p.outDb);
      this.compThr = dbToLin(this.compDb);
      this.compExp = this.ratio > 1 ? 1 - 1 / this.ratio : 0;
      this.compTick = 0;
      this.gateAtk = coeff(this.fs, p.gateMs / 1000);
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
      }
      if (y > 1) y = 1;
      else if (y < -1) y = -1;
      return y;
    }
  }

  const api = {
    COOKIE: COOKIE,
    defaults: defaults,
    normalize: normalize,
    serialize: serialize,
    parse: parse,
    readFrom: readFrom,
    cookieLine: cookieLine,
    defaultOff: defaultOff,
    readCookie: readCookie,
    writeCookie: writeCookie,
    TxDynamics: TxDynamics,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_TXDYN = api;
})(typeof window !== 'undefined' ? window : globalThis);

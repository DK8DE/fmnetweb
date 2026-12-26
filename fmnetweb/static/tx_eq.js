/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* 5-Band-EQ für den Sendeton. Werte liegen im Cookie dieses Browsers. */
'use strict';
(function (root) {
  const COOKIE = 'fmnw-txeq';
  const MAX_AGE = 31536000;
  const BANDS = 5;
  const OLD_BANDS = 7;
  const HZ_MIN = 60, HZ_MAX = 7000;
  const DB_MIN = -15, DB_MAX = 15;
  const Q_MIN = 0.3, Q_MAX = 8;
  const DEF_HZ = [150, 400, 1000, 2500, 5500];
  const OLD_HZ = [120, 250, 500, 1000, 2000, 3500, 6000];
  const DEF_Q = 1.4;

  function defaults() {
    const bands = [];
    for (let i = 0; i < BANDS; i++) bands.push({ hz: DEF_HZ[i], db: 0, q: DEF_Q });
    return { on: false, bands: bands };
  }

  function clampNum(value, fallback, lo, hi, step) {
    const n = Number(value);
    if (!isFinite(n)) return fallback;
    const snapped = step ? Math.round(n / step) * step : n;
    const clipped = Math.max(lo, Math.min(hi, snapped));
    return step && step < 1 ? Math.round(clipped * 10) / 10 : clipped;
  }

  function normalizeBand(src, index, fallbackHz) {
    const it = src && typeof src === 'object' ? src : {};
    const fallback = fallbackHz == null ? DEF_HZ[index] : fallbackHz;
    return {
      hz: Math.round(clampNum(it.hz, fallback, HZ_MIN, HZ_MAX, 1)),
      db: clampNum(it.db, 0, DB_MIN, DB_MAX, 0.5),
      q: clampNum(it.q, DEF_Q, Q_MIN, Q_MAX, 0.1),
    };
  }

  function responseOfBands(bands, hz, fs) {
    const rate = fs || 48000;
    let sum = 0;
    for (let i = 0; i < bands.length; i++) {
      const b = bands[i];
      if (!b || !b.db) continue;
      sum += magDb(makePeak(rate, b.hz, b.db, b.q), rate, hz);
    }
    return sum;
  }

  // Eine bisherige 7-Band-Kurve bleibt hörbar ähnlich, die fünf Punkte sitzen aber gröber.
  function fitFive(oldBands) {
    const bands = defaults().bands;
    const targets = [];
    for (let i = 0; i < BANDS; i++) targets.push(responseOfBands(oldBands, bands[i].hz, 48000));
    for (let pass = 0; pass < 8; pass++) {
      for (let i = 0; i < BANDS; i++) {
        const have = responseOfBands(bands, bands[i].hz, 48000);
        bands[i].db = clampNum(bands[i].db + (targets[i] - have), 0, DB_MIN, DB_MAX, 0.5);
      }
    }
    return bands;
  }

  function normalize(prefs) {
    const out = defaults();
    const src = prefs || {};
    out.on = src.on === true;
    const list = Array.isArray(src.bands) ? src.bands : [];
    if (list.length >= OLD_BANDS) {
      const old = [];
      for (let i = 0; i < OLD_BANDS; i++) old.push(normalizeBand(list[i], i, OLD_HZ[i]));
      out.bands = fitFive(old);
      return out;
    }
    for (let i = 0; i < BANDS; i++) out.bands[i] = normalizeBand(list[i], i);
    return out;
  }

  function shaped(prefs) {
    const p = normalize(prefs);
    for (let i = 0; i < BANDS; i++) {
      if (p.bands[i].db) return true;
    }
    return false;
  }

  const LIVE = 'fmnw-txeq-live';
  const OFF = 'fmnw-txeq-off';
  let live = false;

  function adopted() {
    if (live) return true;
    try { return !!(root.localStorage && root.localStorage.getItem(LIVE) === '1'); } catch (e) { return false; }
  }

  function markAdopted() {
    live = true;
    try { if (root.localStorage) root.localStorage.setItem(LIVE, '1'); } catch (e) { /* ohne Speicher */ }
  }

  // Nach einem Update gilt wieder die Vorgabe: EQ aus. Die Kurve bleibt erhalten.
  function defaultOff(prefs) {
    const p = normalize(prefs);
    try {
      if (!root.localStorage || root.localStorage.getItem(OFF) === '1') return p;
      p.on = false;
      root.localStorage.setItem(OFF, '1');
      markAdopted();
      writeCookie(p);
    } catch (e) { /* ohne Speicher bleibt das Cookie */ }
    return p;
  }

  // Der EQ bleibt aus, bis das Häkchen ihn einschaltet.
  function forTransmit(prefs) {
    const p = normalize(prefs);
    markAdopted();
    return p;
  }

  function serialize(prefs) {
    const p = normalize(prefs);
    const parts = ['e' + (p.on ? '1' : '0')];
    for (let i = 0; i < BANDS; i++) {
      const b = p.bands[i];
      parts.push(b.hz + ':' + b.db + ':' + b.q);
    }
    return parts.join('_');
  }

  function parse(raw) {
    const out = defaults();
    if (!raw) return out;
    let text = String(raw);
    try { text = decodeURIComponent(text); } catch (e) { /* unverändert */ }
    const parts = text.split('_');
    if (parts[0] === 'e1' || parts[0] === 'e0') out.on = parts[0] === 'e1';
    const bands = [];
    for (let i = 1; i < parts.length; i++) {
      const bit = parts[i];
      if (!bit || bit.indexOf(':') < 0) continue;
      const n = bit.split(':');
      bands.push({ hz: n[0], db: n[1], q: n[2] });
    }
    return normalize({ on: out.on, bands: bands });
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

  function cookieBandCount(raw) {
    if (!raw) return 0;
    let text = String(raw);
    try { text = decodeURIComponent(text); } catch (e) { /* unverändert */ }
    const parts = text.split('_');
    let n = 0;
    for (let i = 1; i < parts.length; i++) {
      if (parts[i] && parts[i].indexOf(':') > 0) n++;
    }
    return n;
  }

  function readCookie() {
    try {
      const raw = cookieValue(root.document && root.document.cookie);
      let prefs = parse(raw);
      if (cookieBandCount(raw) >= OLD_BANDS) prefs = writeCookie(prefs);
      return defaultOff(prefs);
    } catch (e) { return defaults(); }
  }

  function writeCookie(prefs) {
    const secure = !!(root.location && root.location.protocol === 'https:');
    try { root.document.cookie = cookieLine(prefs, secure); } catch (e) { /* ohne Cookie */ }
    return normalize(prefs);
  }

  function bandEdges(band) {
    const q = Math.max(Q_MIN, Number(band && band.q) || DEF_Q);
    const hz = Math.max(HZ_MIN, Number(band && band.hz) || DEF_HZ[0]);
    const half = 1 / (2 * q);
    return { lo: hz / Math.pow(2, half), hi: hz * Math.pow(2, half) };
  }

  function qFromEdge(hz, edgeHz) {
    const center = Math.max(HZ_MIN, Number(hz) || DEF_HZ[0]);
    const edge = Math.max(1, Number(edgeHz) || center);
    const half = Math.abs(Math.log(edge / center) / Math.LN2);
    return clampNum(1 / (2 * Math.max(0.04, half)), DEF_Q, Q_MIN, Q_MAX, 0.1);
  }

  function makePeak(fs, hz, db, q) {
    const rate = fs || 48000;
    const f0 = Math.max(20, Math.min(rate * 0.45, Number(hz) || 1000));
    const gain = Number(db) || 0;
    const qq = Math.max(0.2, Number(q) || DEF_Q);
    const a = Math.pow(10, gain / 40);
    const w0 = 2 * Math.PI * f0 / rate;
    const cos = Math.cos(w0);
    const sin = Math.sin(w0);
    const alpha = sin / (2 * qq);
    const b0 = 1 + alpha * a;
    const b1 = -2 * cos;
    const b2 = 1 - alpha * a;
    const a0 = 1 + alpha / a;
    const a1 = -2 * cos;
    const a2 = 1 - alpha / a;
    return {
      b0: b0 / a0, b1: b1 / a0, b2: b2 / a0,
      a1: a1 / a0, a2: a2 / a0,
      z1: 0, z2: 0,
    };
  }

  function biquadStep(f, x) {
    const y = f.b0 * x + f.z1;
    f.z1 = f.b1 * x - f.a1 * y + f.z2;
    f.z2 = f.b2 * x - f.a2 * y;
    return y;
  }

  function magDb(f, fs, hz) {
    const w = 2 * Math.PI * hz / fs;
    const c1 = Math.cos(w), s1 = Math.sin(w);
    const c2 = Math.cos(2 * w), s2 = Math.sin(2 * w);
    const nr = f.b0 + f.b1 * c1 + f.b2 * c2;
    const ni = -(f.b1 * s1 + f.b2 * s2);
    const dr = 1 + f.a1 * c1 + f.a2 * c2;
    const di = -(f.a1 * s1 + f.a2 * s2);
    const num = nr * nr + ni * ni;
    const den = dr * dr + di * di;
    if (den <= 0 || num <= 0) return 0;
    return 10 * Math.log10(num / den);
  }

  function responseDb(prefs, hz, fs) {
    const p = normalize(prefs);
    const rate = fs || 48000;
    let sum = 0;
    for (let i = 0; i < BANDS; i++) {
      const b = p.bands[i];
      if (!b.db) continue;
      sum += magDb(makePeak(rate, b.hz, b.db, b.q), rate, hz);
    }
    return sum;
  }

  class TxEq {
    constructor(fs) {
      this.fs = fs || 48000;
      this.set(defaults());
    }
    set(prefs) {
      const p = normalize(prefs);
      this.on = p.on;
      this.stages = [];
      if (!this.on) return;
      for (let i = 0; i < BANDS; i++) {
        const b = p.bands[i];
        if (!b.db) continue;
        this.stages.push(makePeak(this.fs, b.hz, b.db, b.q));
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

  function cssVar(name, fallback) {
    try {
      const v = getComputedStyle(root.document.documentElement).getPropertyValue(name).trim();
      return v || fallback;
    } catch (e) {
      return fallback;
    }
  }

  function mount(canvas, onChange) {
    if (!canvas || !canvas.getContext) return null;
    const ctx = canvas.getContext('2d');
    let prefs = readCookie();
    let drag = null;
    const pad = { l: 28, r: 8, t: 16, b: 22 };
    const fMin = 50, fMax = 8000;

    function plot() {
      const w = canvas.clientWidth || 320;
      const h = canvas.clientHeight || 168;
      return { w: w, h: h, x0: pad.l, y0: pad.t, x1: w - pad.r, y1: h - pad.b };
    }

    function xOf(hz, box) {
      const t = Math.log(Math.max(fMin, Math.min(fMax, hz)) / fMin) / Math.log(fMax / fMin);
      return box.x0 + t * (box.x1 - box.x0);
    }

    function hzOf(x, box) {
      const t = Math.max(0, Math.min(1, (x - box.x0) / Math.max(1, box.x1 - box.x0)));
      return fMin * Math.pow(fMax / fMin, t);
    }

    function yOf(db, box) {
      const t = (DB_MAX - db) / (DB_MAX - DB_MIN);
      return box.y0 + t * (box.y1 - box.y0);
    }

    function dbOf(y, box) {
      const t = Math.max(0, Math.min(1, (y - box.y0) / Math.max(1, box.y1 - box.y0)));
      return DB_MAX - t * (DB_MAX - DB_MIN);
    }

    function resize() {
      const dpr = root.devicePixelRatio || 1;
      const w = canvas.clientWidth || 320;
      const h = canvas.clientHeight || 168;
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      draw();
    }

    function draw() {
      const box = plot();
      const accent = cssVar('--skin-accent', cssVar('--ok', '#2e9d4b'));
      const line = cssVar('--line', '#3a3a3a');
      const text = cssVar('--text', '#e8e8e8');
      const muted = cssVar('--muted', '#a0a0a0');
      const panel = cssVar('--panel', '#1f1f1f');
      ctx.clearRect(0, 0, box.w, box.h);
      ctx.fillStyle = panel;
      ctx.fillRect(0, 0, box.w, box.h);
      ctx.strokeStyle = line;
      ctx.lineWidth = 1;
      ctx.strokeRect(box.x0 + 0.5, box.y0 + 0.5, box.x1 - box.x0, box.y1 - box.y0);
      const ticks = [100, 200, 500, 1000, 2000, 5000];
      ctx.fillStyle = muted;
      ctx.font = '10px sans-serif';
      ctx.textAlign = 'center';
      for (let i = 0; i < ticks.length; i++) {
        const x = xOf(ticks[i], box);
        ctx.beginPath();
        ctx.moveTo(x, box.y0);
        ctx.lineTo(x, box.y1);
        ctx.strokeStyle = line;
        ctx.stroke();
        ctx.fillText(ticks[i] >= 1000 ? (ticks[i] / 1000) + 'k' : String(ticks[i]), x, box.h - 6);
      }
      ctx.textAlign = 'right';
      ctx.fillText('+15', box.x0 - 4, box.y0 + 8);
      ctx.fillText('0', box.x0 - 4, yOf(0, box) + 3);
      ctx.fillText('-15', box.x0 - 4, box.y1);
      const zero = yOf(0, box);
      ctx.beginPath();
      ctx.moveTo(box.x0, zero);
      ctx.lineTo(box.x1, zero);
      ctx.strokeStyle = muted;
      ctx.lineWidth = 1;
      ctx.stroke();

      for (let i = 0; i < BANDS; i++) {
        const b = prefs.bands[i];
        const edge = bandEdges(b);
        const xL = xOf(edge.lo, box);
        const xR = xOf(edge.hi, box);
        ctx.fillStyle = accent;
        ctx.globalAlpha = prefs.on ? 0.16 : 0.08;
        ctx.fillRect(xL, box.y0, Math.max(2, xR - xL), box.y1 - box.y0);
        ctx.globalAlpha = prefs.on ? 0.7 : 0.35;
        ctx.fillRect(xL - 1, box.y0, 2, box.y1 - box.y0);
        ctx.fillRect(xR - 1, box.y0, 2, box.y1 - box.y0);
        ctx.globalAlpha = 1;
        ctx.fillStyle = muted;
        ctx.textAlign = 'center';
        ctx.fillText('Q ' + b.q.toFixed(1), xOf(b.hz, box), 11);
      }

      ctx.beginPath();
      const steps = Math.max(80, Math.round((box.x1 - box.x0) * 2));
      for (let i = 0; i <= steps; i++) {
        const x = box.x0 + (box.x1 - box.x0) * i / steps;
        const db = responseDb(prefs, hzOf(x, box), 48000);
        const y = yOf(Math.max(DB_MIN, Math.min(DB_MAX, db)), box);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.strokeStyle = accent;
      ctx.lineWidth = 2.5;
      ctx.lineJoin = 'round';
      ctx.lineCap = 'round';
      ctx.globalAlpha = prefs.on ? 1 : 0.85;
      ctx.stroke();
      ctx.globalAlpha = 1;

      for (let i = 0; i < BANDS; i++) {
        const b = prefs.bands[i];
        const x = xOf(b.hz, box);
        const db = responseDb(prefs, b.hz, 48000);
        const y = yOf(Math.max(DB_MIN, Math.min(DB_MAX, db)), box);
        ctx.beginPath();
        ctx.arc(x, y, drag && drag.band === i ? 7 : 5.5, 0, Math.PI * 2);
        ctx.fillStyle = accent;
        ctx.fill();
        ctx.lineWidth = 1.5;
        ctx.strokeStyle = text;
        ctx.stroke();
      }
    }

    function local(ev) {
      const r = canvas.getBoundingClientRect();
      return { x: ev.clientX - r.left, y: ev.clientY - r.top };
    }

    function knobY(band, box) {
      const db = responseDb(prefs, band.hz, 48000);
      return yOf(Math.max(DB_MIN, Math.min(DB_MAX, db)), box);
    }

    function hit(pt) {
      const box = plot();
      let best = null;
      let bestD = 14;
      for (let i = 0; i < BANDS; i++) {
        const b = prefs.bands[i];
        const edge = bandEdges(b);
        const dx = pt.x - xOf(b.hz, box);
        const dy = pt.y - knobY(b, box);
        const d = Math.sqrt(dx * dx + dy * dy);
        if (d < bestD) {
          bestD = d;
          best = { kind: 'knob', band: i };
        }
        if (pt.y >= box.y0 && pt.y <= box.y1) {
          if (Math.abs(pt.x - xOf(edge.lo, box)) < 7) best = { kind: 'lo', band: i };
          if (Math.abs(pt.x - xOf(edge.hi, box)) < 7) best = { kind: 'hi', band: i };
        }
      }
      for (let i = 0; i < BANDS; i++) {
        const b = prefs.bands[i];
        const dx = pt.x - xOf(b.hz, box);
        const dy = pt.y - knobY(b, box);
        if (dx * dx + dy * dy <= 100) return { kind: 'knob', band: i };
      }
      return best;
    }

    function emit() {
      prefs = writeCookie(prefs);
      draw();
      if (typeof onChange === 'function') onChange(prefs);
    }

    function move(ev) {
      if (!drag) return;
      const box = plot();
      const pt = local(ev);
      const b = prefs.bands[drag.band];
      if (drag.kind === 'knob') {
        const shift = dbOf(pt.y, box) - dbOf(drag.y0, box);
        b.db = clampNum(drag.db0 + shift, 0, DB_MIN, DB_MAX, 0.5);
        b.hz = Math.round(clampNum(hzOf(pt.x, box), b.hz, HZ_MIN, HZ_MAX, 1));
      } else if (drag.kind === 'lo') {
        b.q = qFromEdge(b.hz, hzOf(pt.x, box));
      } else if (drag.kind === 'hi') {
        b.q = qFromEdge(b.hz, hzOf(pt.x, box));
      }
      prefs = normalize(prefs);
      draw();
      if (typeof onChange === 'function') onChange(prefs);
    }

    canvas.addEventListener('pointerdown', (ev) => {
      const found = hit(local(ev));
      if (!found) return;
      drag = found;
      if (found.kind === 'knob') {
        drag.y0 = local(ev).y;
        drag.db0 = prefs.bands[found.band].db;
      }
      canvas.setPointerCapture(ev.pointerId);
      ev.preventDefault();
      draw();
    });
    canvas.addEventListener('pointermove', (ev) => {
      if (!drag) return;
      move(ev);
      ev.preventDefault();
    });
    function endDrag(ev) {
      if (!drag) return;
      drag = null;
      emit();
      if (ev) ev.preventDefault();
    }
    canvas.addEventListener('pointerup', endDrag);
    canvas.addEventListener('pointercancel', endDrag);
    canvas.addEventListener('dblclick', (ev) => {
      const found = hit(local(ev));
      if (!found || found.kind !== 'knob') return;
      prefs.bands[found.band].db = 0;
      emit();
    });
    if (root.ResizeObserver) new ResizeObserver(resize).observe(canvas);
    else root.addEventListener('resize', resize);
    resize();

    return {
      prefs: function () { return normalize(prefs); },
      set: function (next) { prefs = normalize(next); draw(); },
      redraw: draw,
    };
  }

  const api = {
    COOKIE: COOKIE,
    BANDS: BANDS,
    defaults: defaults,
    normalize: normalize,
    shaped: shaped,
    defaultOff: defaultOff,
    forTransmit: forTransmit,
    serialize: serialize,
    parse: parse,
    readFrom: readFrom,
    cookieLine: cookieLine,
    readCookie: readCookie,
    writeCookie: writeCookie,
    bandEdges: bandEdges,
    qFromEdge: qFromEdge,
    responseDb: responseDb,
    TxEq: TxEq,
    mount: mount,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_TXEQ = api;
})(typeof window !== 'undefined' ? window : globalThis);

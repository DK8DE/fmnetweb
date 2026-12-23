// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
// Mikrofonbearbeitung und Tonfilter. Fehlt ein Schalter, gilt an.
// Hochpass 80 Hz, Tiefpass 7000 Hz. Stationswerte gelten nur, wenn shared gesetzt ist.
(function () {
  'use strict';

  const KEYS = {
    echoCancellation: 'fmnw-echo',
    noiseSuppression: 'fmnw-ns',
    autoGainControl: 'fmnw-agc',
    highpassHz: 'fmnw-hp',
    lowpassHz: 'fmnw-lp',
  };
  const FLAGS = ['echoCancellation', 'noiseSuppression', 'autoGainControl'];
  const HP_MIN = 40, HP_MAX = 400, LP_MIN = 2500, LP_MAX = 7500;

  function defaults() {
    return {
      echoCancellation: true, noiseSuppression: true, autoGainControl: true,
      highpassHz: 80, lowpassHz: 7000,
    };
  }

  function clampHz(value, fallback, lo, hi) {
    const n = Number(value);
    if (!isFinite(n)) return fallback;
    return Math.max(lo, Math.min(hi, Math.round(n)));
  }

  function normalize(prefs) {
    const out = defaults();
    const src = prefs || {};
    for (const name of FLAGS) out[name] = src[name] !== false;
    out.highpassHz = clampHz(src.highpassHz, 80, HP_MIN, HP_MAX);
    out.lowpassHz = clampHz(src.lowpassHz, 7000, LP_MIN, LP_MAX);
    if (out.highpassHz >= out.lowpassHz) {
      out.highpassHz = 80;
      out.lowpassHz = 7000;
    }
    return out;
  }

  function lsGet(key) {
    try { return localStorage.getItem(key); } catch (e) { return null; }
  }

  function lsSet(key, value) {
    try { localStorage.setItem(key, value); } catch (e) { /* ohne Speicher */ }
  }

  function readLocal() {
    const out = defaults();
    for (const name of FLAGS) {
      const saved = lsGet(KEYS[name]);
      if (saved === '0') out[name] = false;
      else if (saved === '1') out[name] = true;
    }
    const hp = lsGet(KEYS.highpassHz);
    const lp = lsGet(KEYS.lowpassHz);
    if (hp !== null) out.highpassHz = hp;
    if (lp !== null) out.lowpassHz = lp;
    return normalize(out);
  }

  function writeLocal(prefs) {
    const src = normalize(prefs);
    for (const name of FLAGS) lsSet(KEYS[name], src[name] ? '1' : '0');
    lsSet(KEYS.highpassHz, String(src.highpassHz));
    lsSet(KEYS.lowpassHz, String(src.lowpassHz));
  }

  function fromRemote(data) {
    const out = defaults();
    if (!data || typeof data !== 'object') return { shared: false, prefs: out };
    for (const name of FLAGS) {
      if (data[name] === false) out[name] = false;
      else if (data[name] === true) out[name] = true;
    }
    if (data.highpassHz !== undefined) out.highpassHz = data.highpassHz;
    if (data.lowpassHz !== undefined) out.lowpassHz = data.lowpassHz;
    return { shared: data.shared === true, prefs: normalize(out) };
  }

  async function fetchRemote() {
    const r = await fetch('/api/audio', { cache: 'no-store', credentials: 'same-origin' });
    if (!r.ok) throw new Error('audio');
    return fromRemote(await r.json());
  }

  async function saveRemote(shared, prefs) {
    const src = normalize(prefs);
    const body = {
      shared: !!shared,
      echoCancellation: src.echoCancellation,
      noiseSuppression: src.noiseSuppression,
      autoGainControl: src.autoGainControl,
      highpassHz: src.highpassHz,
      lowpassHz: src.lowpassHz,
    };
    const r = await fetch('/api/audio', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    const data = await r.json().catch(() => null);
    if (!r.ok || !data || !data.ok) throw new Error('audio');
    return fromRemote(data);
  }

  async function effective() {
    const local = readLocal();
    try {
      const remote = await fetchRemote();
      if (remote.shared) {
        writeLocal(remote.prefs);
        return remote.prefs;
      }
    } catch (e) { /* ohne Stationswert gilt dieser Browser */ }
    return local;
  }

  function same(a, b) {
    const left = normalize(a);
    const right = normalize(b);
    return FLAGS.every((name) => !!left[name] === !!right[name])
      && left.highpassHz === right.highpassHz
      && left.lowpassHz === right.lowpassHz;
  }

  window.FMNW_AUDIO = {
    FLAGS: FLAGS,
    KEYS: KEYS,
    defaults: defaults,
    normalize: normalize,
    readLocal: readLocal,
    writeLocal: writeLocal,
    fetchRemote: fetchRemote,
    saveRemote: saveRemote,
    effective: effective,
    same: same,
  };
})();

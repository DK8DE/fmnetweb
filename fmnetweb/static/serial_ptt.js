/* SPDX-License-Identifier: GPL-2.0-or-later */
/* FMNetWeb – Serial-Eingänge CTS, DSR und DCD, Ausgänge DTR und RTS. */
'use strict';
(function (root) {
  const LINES = ['clearToSend', 'dataSetReady', 'dataCarrierDetect'];
  const ACTIONS = ['off', 'ptt', 'scan', 'next', 'mute'];
  const OUTS = ['dataTerminalReady', 'requestToSend'];
  const OUT_ACTIONS = ['off', 'buddy', 'buddy2', 'monitor', 'jump', 'sstv'];
  const LS = 'fmnw-serial-ptt';
  const LS_OFF = 'fmnw-serial-ptt-off';
  const LS_MAP = 'fmnw-serial-map';
  const LS_LATCH = 'fmnw-serial-latch';
  const POLL_MS = 25;
  const STABLE_N = 4;
  const DEBOUNCE_MS = 30;
  const BAUD = 9600;

  function lineMap(signals) {
    const src = signals || {};
    const out = {};
    for (const k of LINES) out[k] = !!src[k];
    return out;
  }

  // Eine Leitung gilt als ruhig, wenn die letzten Messungen gleich sind.
  function stableIdle(samples) {
    if (!samples || samples.length < STABLE_N) return null;
    const tail = samples.slice(-STABLE_N);
    const idle = {};
    for (const k of LINES) {
      const first = !!tail[0][k];
      if (tail.every((s) => !!s[k] === first)) idle[k] = first;
    }
    return Object.keys(idle).length ? idle : null;
  }

  function lineDown(now, idle, key) {
    if (!now || !idle || !(key in idle)) return false;
    return !!now[key] !== !!idle[key];
  }

  // Gedrückt, sobald eine beobachtete Leitung ihren Ruhepegel verlässt.
  function pressedOf(now, idle) {
    if (!now || !idle) return false;
    for (const k of Object.keys(idle)) {
      if (lineDown(now, idle, k)) return true;
    }
    return false;
  }

  function blankDown() {
    const out = {};
    for (const k of LINES) out[k] = false;
    return out;
  }

  function blankAt() {
    const out = {};
    for (const k of LINES) out[k] = 0;
    return out;
  }

  function oldLatch() {
    try { return root.localStorage.getItem(LS_LATCH) === '1'; } catch (e) { return false; }
  }

  function defaultMap() {
    const latch = oldLatch();
    const out = {};
    for (const k of LINES) out[k] = { action: 'ptt', latch: latch };
    out.outputs = {};
    for (const k of OUTS) out.outputs[k] = 'off';
    return out;
  }

  function readMap() {
    const out = defaultMap();
    let raw = '';
    try { raw = root.localStorage.getItem(LS_MAP) || ''; } catch (e) { raw = ''; }
    if (!raw) return out;
    let data = null;
    try { data = JSON.parse(raw); } catch (e) { return out; }
    if (!data || typeof data !== 'object') return out;
    for (const k of LINES) {
      const it = data[k];
      if (!it || ACTIONS.indexOf(it.action) < 0) continue;
      out[k] = { action: it.action, latch: it.action === 'ptt' && !!it.latch };
    }
    const outs = data.outputs && typeof data.outputs === 'object' ? data.outputs : {};
    for (const k of OUTS) {
      if (OUT_ACTIONS.indexOf(outs[k]) >= 0) out.outputs[k] = outs[k];
    }
    return out;
  }

  function writeMap(map) {
    const out = defaultMap();
    const src = map || {};
    for (const k of LINES) {
      const it = src[k];
      if (!it || ACTIONS.indexOf(it.action) < 0) continue;
      out[k] = { action: it.action, latch: it.action === 'ptt' && !!it.latch };
    }
    const outs = src.outputs && typeof src.outputs === 'object' ? src.outputs : {};
    for (const k of OUTS) {
      if (OUT_ACTIONS.indexOf(outs[k]) >= 0) out.outputs[k] = outs[k];
    }
    try { root.localStorage.setItem(LS_MAP, JSON.stringify(out)); } catch (e) { /* ohne Speicher */ }
    return out;
  }

  function ownCall(call, own) {
    if (!call || !own) return false;
    return String(call).toUpperCase().split('-')[0] === String(own).toUpperCase().split('-')[0];
  }

  function buddyHit(call, list) {
    if (!call || !list || !list.length) return false;
    const c = String(call).toUpperCase();
    const base = c.split('-')[0];
    for (const b of list) {
      const want = String(b || '').toUpperCase();
      if (!want) continue;
      if (want === c || (want.indexOf('-') < 0 && want === base)) return true;
    }
    return false;
  }

  // LED an, solange die gewählte Meldung zutrifft. own blendet das eigene Rufzeichen aus.
  function signalOn(action, info) {
    const src = info || {};
    const active = Array.isArray(src.active) ? src.active : [];
    if (action === 'buddy' || action === 'buddy2') {
      const list = action === 'buddy2' ? src.buddySwitch : src.buddies;
      for (const it of active) {
        if (!it || ownCall(it.call, src.own)) continue;
        if (buddyHit(it.call, list)) return true;
      }
      return false;
    }
    if (action === 'monitor' || action === 'jump') {
      const list = action === 'jump' ? src.favoriteSwitch : src.monitor;
      if (!Array.isArray(list) || !list.length) return false;
      for (const it of active) {
        if (it && list.indexOf(it.tg) >= 0) return true;
      }
      return false;
    }
    if (action === 'sstv') return !!src.sstv;
    return false;
  }

  function blankOut() {
    return { dataTerminalReady: false, requestToSend: false };
  }

  function portKey(port) {
    try {
      const info = port && port.getInfo ? port.getInfo() : null;
      if (!info || info.usbVendorId == null) return '';
      return String(info.usbVendorId) + ':' + String(info.usbProductId);
    } catch (e) {
      return '';
    }
  }

  function sleep(ms) {
    return new Promise((resolve) => root.setTimeout(resolve, ms));
  }

  function wanted() {
    try { return root.localStorage.getItem(LS_OFF) !== '1'; } catch (e) { return true; }
  }
  function setWanted(on) {
    try {
      if (on) root.localStorage.removeItem(LS_OFF);
      else root.localStorage.setItem(LS_OFF, '1');
    } catch (e) { /* ohne Speicher */ }
  }

  function SerialPtt(handlers) {
    this.h = handlers || {};
    this.port = null;
    this.reader = null;
    this.idle = null;
    this.samples = [];
    this.last = null;
    this.pressed = false;
    this.down = blankDown();
    this.pending = blankDown();
    this.pendingAt = blankAt();
    this.timer = 0;
    this.busy = false;
    this.wantOut = blankOut();
    this.out = null;
    this.outBusy = false;
  }
  SerialPtt.supported = function () {
    return !!(root.navigator && root.navigator.serial && root.isSecureContext !== false);
  };
  SerialPtt.wanted = wanted;
  SerialPtt.prototype.connected = function () {
    return !!this.port;
  };
  SerialPtt.prototype.autoConnect = async function () {
    if (!SerialPtt.supported() || this.port || !wanted()) return false;
    let ports = [];
    try { ports = await root.navigator.serial.getPorts(); } catch (e) { return false; }
    if (!ports.length) return false;
    let key = '';
    try { key = root.localStorage.getItem(LS) || ''; } catch (e) { key = ''; }
    let port = null;
    if (key) port = ports.find((p) => portKey(p) === key) || null;
    if (!port && ports.length === 1) port = ports[0];
    return port ? this.open(port) : false;
  };
  SerialPtt.prototype.request = async function () {
    if (!SerialPtt.supported()) return false;
    let port = null;
    try { port = await root.navigator.serial.requestPort(); } catch (e) { return false; }
    if (!port) return false;
    const key = portKey(port);
    if (key) {
      try { root.localStorage.setItem(LS, key); } catch (e) { /* ohne Speicher */ }
    }
    setWanted(true);
    return this.open(port);
  };
  SerialPtt.prototype.open = async function (port) {
    if (this.port) await this.close();
    let opened = false;
    for (let i = 0; i < 8 && !opened; i++) {
      try {
        if (!port.readable && !port.writable) await port.open({ baudRate: BAUD });
        opened = true;
      } catch (e) {
        await sleep(150);
      }
    }
    if (!opened) return false;
    this.port = port;
    this.idle = null;
    this.samples = [];
    this.last = null;
    this.pressed = false;
    this.down = blankDown();
    this.pending = blankDown();
    this.pendingAt = blankAt();
    this.wantOut = blankOut();
    this.out = null;
    this.startRead(port);
    this.startPoll();
    // Adapter ziehen DTR und RTS beim Öffnen oft auf LOW. LED aus heißt HIGH.
    await this.applyOutputs();
    if (this.h.onChange) this.h.onChange();
    if (this.h.onOpen) this.h.onOpen();
    return true;
  }
  // true = LED an = Ausgang LOW. Viele USB-Adapter legen den Pin bei gesetztem Signal auf LOW.
  SerialPtt.prototype.wantOutputs = function (want) {
    const src = want || {};
    this.wantOut = {
      dataTerminalReady: !!src.dataTerminalReady,
      requestToSend: !!src.requestToSend,
    };
    this.applyOutputs();
  };
  SerialPtt.prototype.applyOutputs = async function () {
    if (!this.port || this.outBusy || typeof this.port.setSignals !== 'function') return;
    const want = this.wantOut || blankOut();
    if (this.out
        && this.out.dataTerminalReady === want.dataTerminalReady
        && this.out.requestToSend === want.requestToSend) return;
    this.outBusy = true;
    const port = this.port;
    let ok = false;
    try {
      await port.setSignals({
        dataTerminalReady: !!want.dataTerminalReady,
        requestToSend: !!want.requestToSend,
      });
      ok = true;
      if (this.port === port) this.out = {
        dataTerminalReady: !!want.dataTerminalReady,
        requestToSend: !!want.requestToSend,
      };
    } catch (e) { /* Adapter ohne diese Ausgänge */ }
    this.outBusy = false;
    if (ok && this.port === port) {
      const now = this.wantOut || blankOut();
      if (!this.out
          || this.out.dataTerminalReady !== now.dataTerminalReady
          || this.out.requestToSend !== now.requestToSend) this.applyOutputs();
    }
  };
  // Manche Adapter melden die Steuerleitungen erst, wenn der Port gelesen wird.
  SerialPtt.prototype.startRead = function (port) {
    if (!port.readable) return;
    let reader = null;
    try { reader = port.readable.getReader(); } catch (e) { return; }
    this.reader = reader;
    (async () => {
      try {
        while (this.port === port) {
          const r = await reader.read();
          if (r.done) break;
        }
      } catch (e) { /* geschlossen */ }
      try { reader.releaseLock(); } catch (e) { /* schon frei */ }
    })();
  };
  SerialPtt.prototype.startPoll = function () {
    this.stopPoll();
    const tick = async () => {
      this.timer = 0;
      if (!this.port || this.busy) {
        if (this.port) this.timer = root.setTimeout(tick, POLL_MS);
        return;
      }
      this.busy = true;
      try {
        await this.poll();
      } finally {
        this.busy = false;
        if (this.port) this.timer = root.setTimeout(tick, POLL_MS);
      }
    };
    this.timer = root.setTimeout(tick, POLL_MS);
  };
  SerialPtt.prototype.stopPoll = function () {
    if (this.timer) root.clearTimeout(this.timer);
    this.timer = 0;
  };
  SerialPtt.prototype.poll = async function () {
    if (!this.port) return;
    let now;
    try {
      now = lineMap(await this.port.getSignals());
    } catch (e) {
      await this.lost(this.port);
      return;
    }
    this.last = now;
    this.samples.push(now);
    if (this.samples.length > 12) this.samples.shift();
    // Schon gemerkte Leitungen behalten ihren ersten Ruhepegel.
    // Eine gedrückte Leitung schreibt ihren Pegel nicht als Ruhepegel fest.
    const idle = stableIdle(this.samples);
    if (idle) {
      if (!this.idle) this.idle = idle;
      else {
        for (const k of Object.keys(idle)) {
          if (!(k in this.idle) && !this.down[k]) this.idle[k] = idle[k];
        }
      }
    }
    if (this.h.onChange) this.h.onChange();
    if (!this.idle) return;
    const t = Date.now();
    let changed = false;
    for (const k of LINES) {
      if (!(k in this.idle)) continue;
      const want = lineDown(now, this.idle, k);
      if (want !== this.pending[k]) {
        this.pending[k] = want;
        this.pendingAt[k] = t;
      }
      if (want === this.down[k] || t - this.pendingAt[k] < DEBOUNCE_MS) continue;
      this.down[k] = want;
      changed = true;
      if (this.h.onLine) this.h.onLine(k, want);
    }
    this.pressed = LINES.some((k) => this.down[k]);
    if (changed && this.h.onPtt) this.h.onPtt(this.pressed);
    if (changed && this.h.onChange) this.h.onChange();
  };
  SerialPtt.prototype.lost = async function (port) {
    if (!this.port || (port && port !== this.port)) return;
    await this.close();
  };
  SerialPtt.prototype.disconnect = async function () {
    setWanted(false);
    await this.close();
  };
  SerialPtt.prototype.close = async function () {
    this.stopPoll();
    const port = this.port;
    const reader = this.reader;
    const was = this.down || blankDown();
    this.wantOut = blankOut();
    if (port && typeof port.setSignals === 'function') {
      try {
        await port.setSignals({ dataTerminalReady: false, requestToSend: false });
      } catch (e) { /* schon zu */ }
    }
    this.port = null;
    this.out = null;
    this.outBusy = false;
    this.reader = null;
    this.idle = null;
    this.samples = [];
    this.last = null;
    this.pressed = false;
    this.down = blankDown();
    this.pending = blankDown();
    this.pendingAt = blankAt();
    for (const k of LINES) {
      if (was[k] && this.h.onLine) this.h.onLine(k, false);
    }
    if (LINES.some((k) => was[k]) && this.h.onPtt) this.h.onPtt(false);
    if (reader) {
      try { await reader.cancel(); } catch (e) { /* schon zu */ }
    }
    if (port) {
      try { await port.close(); } catch (e) { /* schon zu */ }
    }
    if (this.h.onChange) this.h.onChange();
  };

  const api = {
    SerialPtt: SerialPtt,
    lineMap: lineMap,
    stableIdle: stableIdle,
    pressedOf: pressedOf,
    lineDown: lineDown,
    readMap: readMap,
    writeMap: writeMap,
    defaultMap: defaultMap,
    signalOn: signalOn,
    LINES: LINES,
    ACTIONS: ACTIONS,
    OUTS: OUTS,
    OUT_ACTIONS: OUT_ACTIONS,
    LS_MAP: LS_MAP,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_SERIAL = api;
})(typeof window !== 'undefined' ? window : globalThis);

/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – Serial-Eingänge CTS, DSR, DCD und RI, Ausgänge DTR, RTS und TXD. */
'use strict';
(function (root) {
  const LINES = ['clearToSend', 'dataSetReady', 'dataCarrierDetect', 'ringIndicator'];
  const ACTIONS = ['off', 'ptt', 'scan', 'next', 'favnext', 'favprev', 'favactive', 'buddy', 'buddy2', 'home', 'back', 'mute', 'micmute', 'sstvmute', 'volup', 'voldown', 'record'];
  const OUTS = ['dataTerminalReady', 'requestToSend', 'txd'];
  const OUT_ACTIONS = ['off', 'ptt', 'buddy', 'buddy2', 'monitor', 'jump', 'sstv', 'mute',
    'buddyhold', 'scanhold', 'sstvtx', 'sstvmute', 'micmute', 'rx', 'link', 'scan'];
  const BLINK_MS = 250;
  const LS = 'fmnw-serial-ptt';
  const LS_OFF = 'fmnw-serial-ptt-off';
  const LS_MAP = 'fmnw-serial-map';
  const LS_LATCH = 'fmnw-serial-latch';
  const POLL_MS = 8;
  const STABLE_N = 4;
  const DEBOUNCE_MS = 10;
  const SHORT_MS = 6;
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
    for (const k of LINES) {
      const off = k === 'ringIndicator';
      out[k] = { action: off ? 'off' : 'ptt', latch: off ? false : latch, double: 'off' };
    }
    out.outputs = {};
    out.blinks = {};
    for (const k of OUTS) {
      out.outputs[k] = 'off';
      out.blinks[k] = 'off';
    }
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
      out[k] = {
        action: it.action,
        latch: it.action === 'ptt' && !!it.latch,
        double: ACTIONS.indexOf(it.double) >= 0 ? it.double : 'off',
      };
    }
    const outs = data.outputs && typeof data.outputs === 'object' ? data.outputs : {};
    const blinks = data.blinks && typeof data.blinks === 'object' ? data.blinks : {};
    for (const k of OUTS) {
      if (OUT_ACTIONS.indexOf(outs[k]) >= 0) out.outputs[k] = outs[k];
      if (OUT_ACTIONS.indexOf(blinks[k]) >= 0) out.blinks[k] = blinks[k];
    }
    return out;
  }

  function writeMap(map) {
    const out = defaultMap();
    const src = map || {};
    for (const k of LINES) {
      const it = src[k];
      if (!it || ACTIONS.indexOf(it.action) < 0) continue;
      out[k] = {
        action: it.action,
        latch: it.action === 'ptt' && !!it.latch,
        double: ACTIONS.indexOf(it.double) >= 0 ? it.double : 'off',
      };
    }
    const outs = src.outputs && typeof src.outputs === 'object' ? src.outputs : {};
    const blinks = src.blinks && typeof src.blinks === 'object' ? src.blinks : {};
    for (const k of OUTS) {
      if (OUT_ACTIONS.indexOf(outs[k]) >= 0) out.outputs[k] = outs[k];
      if (OUT_ACTIONS.indexOf(blinks[k]) >= 0) out.blinks[k] = blinks[k];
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
    if (action === 'mute') return !!src.mute;
    if (action === 'ptt') return !!src.ptt;
    if (action === 'buddyhold') return !!src.buddyhold;
    if (action === 'scanhold') return !!src.scanhold;
    if (action === 'sstvtx') return !!src.sstvtx;
    if (action === 'sstvmute') return !!src.sstvmute;
    if (action === 'micmute') return !!src.micmute;
    if (action === 'rx') return !!src.rx;
    if (action === 'link') return !!src.link;
    if (action === 'scan') return !!src.scan;
    return false;
  }

  // Dauerlicht und Blinken derselben LED. Das später eintreffende Ereignis gewinnt.
  // Beginnen beide zugleich, gewinnt das Dauerlicht. Endet eines, gilt das andere weiter.
  function ledMode(steady, blink, prev) {
    const was = prev || { steady: false, blink: false, mode: 'off' };
    let mode = 'off';
    if (steady && blink) {
      if (!was.steady && !was.blink) mode = 'steady';
      else if (!was.steady) mode = 'steady';
      else if (!was.blink) mode = 'blink';
      else if (was.mode === 'steady' || was.mode === 'blink') mode = was.mode;
      else mode = 'steady';
    } else if (steady) mode = 'steady';
    else if (blink) mode = 'blink';
    return { steady: !!steady, blink: !!blink, mode: mode };
  }

  function blankOut() {
    return { dataTerminalReady: 'off', requestToSend: 'off', txd: 'off' };
  }

  function outMode(value) {
    return value === 'steady' || value === 'blink' ? value : 'off';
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
    this.watch = 0;
    this.tick = null;
    this.lastPollAt = 0;
    this.pollStartedAt = 0;
    this.pollGen = 0;
    this.pollRun = 0;
    this.busy = false;
    this.bindWake();
    this.wantOut = blankOut();
    this.out = null;
    this.outBusy = false;
    this.blinkOn = false;
    this.blinkTimer = 0;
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
    // TXD liegt im Ruhezustand auf HIGH. Break hält TXD auf LOW, dann leuchtet die LED.
    await this.applyOutputs();
    if (this.h.onChange) this.h.onChange();
    if (this.h.onOpen) this.h.onOpen();
    return true;
  }
  // true = LED an = Ausgang LOW. Viele USB-Adapter legen den Pin bei gesetztem Signal auf LOW.
  SerialPtt.prototype.wantOutputs = function (want) {
    const src = want || {};
    this.wantOut = {
      dataTerminalReady: outMode(src.dataTerminalReady),
      requestToSend: outMode(src.requestToSend),
      txd: outMode(src.txd),
    };
    this.syncBlink();
    this.applyOutputs();
  };
  SerialPtt.prototype.levelOf = function (mode) {
    if (mode === 'steady') return true;
    if (mode === 'blink') return !!this.blinkOn;
    return false;
  };
  SerialPtt.prototype.syncBlink = function () {
    const want = this.wantOut || blankOut();
    const blinking = OUTS.some((k) => want[k] === 'blink');
    if (!blinking) {
      if (this.blinkTimer) root.clearInterval(this.blinkTimer);
      this.blinkTimer = 0;
      this.blinkOn = false;
      return;
    }
    if (this.blinkTimer) return;
    this.blinkOn = true;
    this.blinkTimer = root.setInterval(() => {
      this.blinkOn = !this.blinkOn;
      this.applyOutputs();
    }, BLINK_MS);
  };
  SerialPtt.prototype.applyOutputs = async function () {
    if (!this.port || this.outBusy || typeof this.port.setSignals !== 'function') return;
    const want = this.wantOut || blankOut();
    const level = {
      dataTerminalReady: this.levelOf(want.dataTerminalReady),
      requestToSend: this.levelOf(want.requestToSend),
      txd: this.levelOf(want.txd),
    };
    if (this.out
        && this.out.dataTerminalReady === level.dataTerminalReady
        && this.out.requestToSend === level.requestToSend
        && this.out.txd === level.txd) return;
    this.outBusy = true;
    const port = this.port;
    let ok = false;
    try {
      await port.setSignals({
        dataTerminalReady: !!level.dataTerminalReady,
        requestToSend: !!level.requestToSend,
        break: !!level.txd,
      });
      ok = true;
      if (this.port === port) this.out = {
        dataTerminalReady: !!level.dataTerminalReady,
        requestToSend: !!level.requestToSend,
        txd: !!level.txd,
      };
    } catch (e) { /* Adapter ohne diese Ausgänge */ }
    this.outBusy = false;
    if (ok && this.port === port) {
      const now = this.wantOut || blankOut();
      if (!this.out
          || this.out.dataTerminalReady !== this.levelOf(now.dataTerminalReady)
          || this.out.requestToSend !== this.levelOf(now.requestToSend)
          || this.out.txd !== this.levelOf(now.txd)) this.applyOutputs();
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
  SerialPtt.prototype.bindWake = function () {
    if (this.wakeBound) return;
    this.wakeBound = true;
    const wake = () => {
      if (!this.port) return;
      if (root.document && root.document.visibilityState === 'hidden') return;
      this.wake();
    };
    if (root.document) root.document.addEventListener('visibilitychange', wake);
    if (typeof root.addEventListener === 'function') {
      root.addEventListener('focus', wake);
      root.addEventListener('pageshow', wake);
    }
  };
  SerialPtt.prototype.startPoll = function () {
    this.stopPoll();
    const tick = async () => {
      this.timer = 0;
      if (!this.port) return;
      if (this.busy) return;
      this.busy = true;
      this.pollStartedAt = Date.now();
      const started = this.pollStartedAt;
      const run = ++this.pollRun;
      try {
        await this.poll();
      } finally {
        if (run === this.pollRun) {
          this.busy = false;
          this.lastPollAt = Date.now();
          if (this.port && !this.timer) {
            const wait = Math.max(2, POLL_MS - (Date.now() - started));
            this.timer = root.setTimeout(tick, wait);
          }
        }
      }
    };
    this.tick = tick;
    this.timer = root.setTimeout(tick, POLL_MS);
    if (!this.watch) {
      this.watch = root.setInterval(() => {
        if (!this.port) return;
        if (root.document && root.document.visibilityState === 'hidden') return;
        if (this.busy) {
          if (Date.now() - this.pollStartedAt > 800) this.wake();
          return;
        }
        if (!this.lastPollAt || Date.now() - this.lastPollAt > 250) this.wake();
      }, 250);
    }
  };
  SerialPtt.prototype.wake = function () {
    if (!this.port || !this.tick) return;
    if (this.busy) {
      if (Date.now() - this.pollStartedAt < 800) return;
      this.pollGen += 1;
      this.pollRun += 1;
      this.busy = false;
    }
    this.stopPoll();
    this.tick();
  };
  SerialPtt.prototype.stopPoll = function () {
    if (this.timer) root.clearTimeout(this.timer);
    this.timer = 0;
  };
  SerialPtt.prototype.readSignals = function (port, gen) {
    const pending = port.getSignals();
    const hidden = root.document && root.document.visibilityState === 'hidden';
    if (hidden) return pending;
    return new Promise((resolve, reject) => {
      let done = false;
      const timer = root.setTimeout(() => {
        if (done) return;
        done = true;
        if (gen === this.pollGen) this.pollGen += 1;
        resolve(null);
      }, 800);
      pending.then((value) => {
        if (done) return;
        done = true;
        root.clearTimeout(timer);
        resolve(value);
      }, (err) => {
        if (done) return;
        done = true;
        root.clearTimeout(timer);
        reject(err);
      });
    });
  };
  SerialPtt.prototype.poll = async function () {
    if (!this.port) return;
    const gen = this.pollGen;
    let now;
    try {
      const signals = await this.readSignals(this.port, gen);
      if (gen !== this.pollGen || !this.port) return;
      if (!signals) return;
      now = lineMap(signals);
    } catch (e) {
      if (gen !== this.pollGen) return;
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
        // Kurzer Druck: Loslassen vor der Entprellzeit trotzdem als Klick werten.
        if (!want && this.pending[k] && !this.down[k] && t - this.pendingAt[k] >= SHORT_MS) {
          this.down[k] = true;
          changed = true;
          if (this.h.onLine) this.h.onLine(k, true);
          this.down[k] = false;
          if (this.h.onLine) this.h.onLine(k, false);
          this.pending[k] = false;
          this.pendingAt[k] = t;
          continue;
        }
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
    if (this.watch) root.clearInterval(this.watch);
    this.watch = 0;
    this.tick = null;
    this.lastPollAt = 0;
    this.pollGen += 1;
    this.pollRun += 1;
    this.busy = false;
    if (this.blinkTimer) root.clearInterval(this.blinkTimer);
    this.blinkTimer = 0;
    this.blinkOn = false;
    const port = this.port;
    const reader = this.reader;
    const was = this.down || blankDown();
    this.wantOut = blankOut();
    if (port && typeof port.setSignals === 'function') {
      try {
        await port.setSignals({ dataTerminalReady: false, requestToSend: false, break: false });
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
    ledMode: ledMode,
    LINES: LINES,
    ACTIONS: ACTIONS,
    OUTS: OUTS,
    OUT_ACTIONS: OUT_ACTIONS,
    LS_MAP: LS_MAP,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_SERIAL = api;
})(typeof window !== 'undefined' ? window : globalThis);

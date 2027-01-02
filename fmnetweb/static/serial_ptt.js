/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – Serial-Eingänge CTS, DSR, DCD und RI, Ausgänge DTR, RTS und TXD. */
'use strict';
(function (root) {
  const LINES = ['clearToSend', 'dataSetReady', 'dataCarrierDetect', 'ringIndicator'];
  const ACTIONS = ['off', 'ptt', 'scan', 'next', 'favnext', 'favprev', 'favactive', 'buddy', 'buddy2', 'home', 'back', 'mute', 'micmute', 'sstvmute', 'volup', 'voldown', 'record', 'funk', 'sstv', 'view'];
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
  const TXD_CHUNK = 8;               // Nullbytes, solange TXD LOW sein soll
  const TXD_CHUNK_MS = 9;            // 8 Byte bei 9600 Baud, 8N1
  const HANG_MS = 800;               // so lange darf eine Abfrage dauern
  const HANG_MAX = 2;                // danach wird der Anschluss neu geöffnet
  const BG_MS = 20;                  // Takt im Hintergrund
  const BG_REOPEN_MS = 60 * 1000;    // so lange im Hintergrund: bei der Rückkehr neu öffnen
  const BEAT_MS = 250;
  const RETRY_MS = 1000;
  const RETRY_MAX = 10;
  const SLOW_MS = 60;                // Adapter antwortet im Mittel langsamer: neu öffnen
  const SLOW_N = 12;                 // so viele Abfragen in Folge
  const SLOW_PAUSE_MS = 60 * 1000;   // höchstens einmal je Minute
  const WORKER_NAME = 'fmnw-serial';
  const WORKER_WAIT_MS = 4000;       // so lange auf den eigenen Thread warten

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

  // Manche Treiber antworten nie mehr. Dann nicht ewig warten.
  function limit(promise, ms) {
    return Promise.race([Promise.resolve(promise).catch(() => {}), sleep(ms)]);
  }

  function isHidden() {
    return !!(root.document && root.document.visibilityState === 'hidden');
  }

  // Browser bremsen Zeitgeber in verdeckten Tabs auf einen Lauf je Sekunde, nach einigen
  // Minuten auf einen je Minute. Ein Worker läuft ungebremst und gibt dort den Takt.
  function startTicker(ms, fn) {
    if (typeof root.Worker !== 'function' || typeof root.Blob !== 'function' || !root.URL) return null;
    let url = '';
    try {
      url = root.URL.createObjectURL(new root.Blob(['setInterval(() => postMessage(0), ' + ms + ');'],
        { type: 'text/javascript' }));
      const worker = new root.Worker(url);
      worker.onmessage = fn;
      return { stop() { worker.terminate(); root.URL.revokeObjectURL(url); } };
    } catch (e) {
      if (url) root.URL.revokeObjectURL(url);
      return null;
    }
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
    this.hangs = 0;
    this.stale = false;
    this.slowN = 0;
    this.slowAt = 0;
    this.stats = { polls: 0, ms: 0, max: 0, opens: 0, slow: 0 };
    this.readGen = 0;
    this.retryGen = 0;
    this.opening = false;
    this.reopening = false;
    this.hiddenAt = isHidden() ? Date.now() : 0;
    this.ticker = null;
    this.beatAt = 0;
    this.blinkAt = 0;
    this.jobs = [];
    this.bindWake();
    this.wantOut = blankOut();
    this.out = null;
    this.outBusy = false;
    this.outAgain = false;
    this.txdHoldAt = 0;
    this.writer = null;
    this.txdPump = 0;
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
    if (!SerialPtt.supported() || this.port || this.opening || this.reopening || !wanted()) return false;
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
    if (this.opening) return false;
    this.opening = true;
    try { return await this.openPort(port); } finally { this.opening = false; }
  };
  SerialPtt.prototype.openPort = async function (port) {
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
    this.stats.opens += 1;
    this.slowN = 0;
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
    this.outAgain = false;
    this.txdHoldAt = 0;
    this.startRead(port);
    this.startWrite(port);
    this.startPoll();
    // Adapter ziehen DTR und RTS beim Öffnen oft auf LOW. LED aus heißt HIGH.
    // TXD liegt im Ruhezustand auf HIGH. LOW hält den Break, und Nullbytes halten den Pegel,
    // falls der Adapter den Break wieder loslässt.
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
    this.blinkAt = Date.now();
    this.blinkTimer = root.setInterval(() => { if (!this.ticker) this.blinkStep(); }, BLINK_MS);
  };
  SerialPtt.prototype.blinkStep = function () {
    this.blinkAt = Date.now();
    this.blinkOn = !this.blinkOn;
    this.applyOutputs();
  };
  SerialPtt.prototype.applyOutputs = async function () {
    if (!this.port || typeof this.port.setSignals !== 'function') return;
    if (this.outBusy) { this.outAgain = true; return; }
    const want = this.wantOut || blankOut();
    const level = {
      dataTerminalReady: this.levelOf(want.dataTerminalReady),
      requestToSend: this.levelOf(want.requestToSend),
      txd: this.levelOf(want.txd),
    };
    if (this.out
        && this.out.dataTerminalReady === level.dataTerminalReady
        && this.out.requestToSend === level.requestToSend
        && this.out.txd === level.txd) {
      this.holdTxd();
      return;
    }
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
      if (this.port === port) {
        this.out = {
          dataTerminalReady: !!level.dataTerminalReady,
          requestToSend: !!level.requestToSend,
          txd: !!level.txd,
        };
        this.txdHoldAt = Date.now();
      }
    } catch (e) { /* Adapter ohne diese Ausgänge */ }
    this.outBusy = false;
    if (this.outAgain) {
      this.outAgain = false;
      this.applyOutputs();
      return;
    }
    if (ok && this.port === port) {
      const now = this.wantOut || blankOut();
      if (!this.out
          || this.out.dataTerminalReady !== this.levelOf(now.dataTerminalReady)
          || this.out.requestToSend !== this.levelOf(now.requestToSend)
          || this.out.txd !== this.levelOf(now.txd)) this.applyOutputs();
    }
  };
  SerialPtt.prototype.txdHeld = function () {
    return !!this.port && this.levelOf((this.wantOut || blankOut()).txd);
  };
  // Solange TXD LOW sein soll, Nullbytes senden. Der Stoppbit bleibt kurz HIGH,
  // der Break hält die Leitung dazwischen auf LOW. Beim Blinken pausiert das Senden
  // in der Aus-Phase, damit TXD wieder auf HIGH geht.
  SerialPtt.prototype.startWrite = function (port) {
    const gen = ++this.txdPump;
    this.writer = null;
    const self = this;
    (async () => {
      let writer = null;
      try {
        if (port.writable && typeof port.writable.getWriter === 'function') writer = port.writable.getWriter();
      } catch (e) { writer = null; }
      self.writer = writer;
      const chunk = new Uint8Array(TXD_CHUNK);
      while (self.port === port && self.txdPump === gen) {
        if (!writer || !self.txdHeld()) {
          await sleep(TXD_CHUNK_MS);
          continue;
        }
        const started = Date.now();
        try {
          await writer.write(chunk);
        } catch (e) {
          break;
        }
        const left = TXD_CHUNK_MS - (Date.now() - started);
        if (left > 0 && self.txdHeld() && self.port === port && self.txdPump === gen) await sleep(left);
      }
      if (writer) {
        try { writer.releaseLock(); } catch (e) { /* schon frei */ }
      }
      if (self.writer === writer) self.writer = null;
    })();
  };
  // TXD liegt nur auf LOW, solange der Break gehalten wird. Manche FT232-Treiber
  // lassen ihn wieder los. Dann die LED erneut setzen, ohne DTR und RTS anzufassen.
  SerialPtt.prototype.holdTxd = function (force) {
    if (!this.port || typeof this.port.setSignals !== 'function') return;
    if (this.outBusy) { this.outAgain = true; return; }
    if (!this.txdHeld()) return;
    const t = Date.now();
    if (!force && this.txdHoldAt && t - this.txdHoldAt < 250) return;
    this.txdHoldAt = t;
    const port = this.port;
    this.outBusy = true;
    Promise.resolve(port.setSignals({ break: true })).then(() => {
      this.outBusy = false;
      if (this.port !== port) return;
      if (this.outAgain) {
        this.outAgain = false;
        this.applyOutputs();
      }
    }, () => {
      this.outBusy = false;
      if (this.out) this.out.txd = false;
      if (this.port === port) this.applyOutputs();
    });
  };
  // Manche Adapter melden die Steuerleitungen erst, wenn der Port gelesen wird.
  // Nach einem Lesefehler (Break, Rahmenfehler, Überlauf) gibt der Browser einen neuen
  // Datenstrom aus. Der muss wieder gelesen werden, sonst bleibt es beim langsamen Melden.
  SerialPtt.prototype.startRead = function (port) {
    const gen = ++this.readGen;
    const mine = () => this.port === port && this.readGen === gen;
    (async () => {
      while (mine()) {
        let reader = null;
        try { if (port.readable) reader = port.readable.getReader(); } catch (e) { reader = null; }
        if (reader) {
          this.reader = reader;
          try {
            while (mine()) {
              const r = await reader.read();
              if (r.done) break;
            }
          } catch (e) {
            // Break meldet der Leser als Fehler. Danach den TXD-Pegel erneut halten.
            if (mine()) this.holdTxd(true);
          }
          try { reader.releaseLock(); } catch (e) { /* schon frei */ }
        }
        if (mine()) await sleep(100);
      }
    })();
  };
  SerialPtt.prototype.bindWake = function () {
    if (this.wakeBound) return;
    this.wakeBound = true;
    const wake = () => {
      if (isHidden()) {
        if (!this.hiddenAt) this.hiddenAt = Date.now();
        this.syncTicker();
        return;
      }
      const away = this.hiddenAt ? Date.now() - this.hiddenAt : 0;
      this.hiddenAt = 0;
      this.syncTicker();
      if (!this.port) return;
      // Dasselbe wie beim Neuladen der Seite: Anschluss frisch öffnen, sobald keine Taste gedrückt ist.
      if (away >= BG_REOPEN_MS) this.stale = true;
      this.wake();
    };
    if (root.document) root.document.addEventListener('visibilitychange', wake);
    if (typeof root.addEventListener === 'function') {
      root.addEventListener('focus', wake);
      root.addEventListener('pageshow', wake);
    }
  };
  SerialPtt.prototype.syncTicker = function () {
    const want = !!this.port && isHidden();
    if (want && !this.ticker) this.ticker = startTicker(BG_MS, () => this.beat());
    else if (!want && this.ticker) {
      this.ticker.stop();
      this.ticker = null;
    }
  };
  // Ein Takt im Hintergrund: abfragen, LEDs blinken lassen, Seite nachziehen.
  SerialPtt.prototype.beat = function () {
    if (!this.port || !this.tick || !this.ticker) return;
    const t = Date.now();
    if (this.blinkTimer && t - this.blinkAt >= BLINK_MS) this.blinkStep();
    if (t - this.beatAt >= BEAT_MS) {
      this.beatAt = t;
      if (this.h.onBeat) this.h.onBeat();
    }
    if (this.busy) {
      if (t - this.pollStartedAt > HANG_MS) this.hung();
      return;
    }
    this.stopPoll();
    this.tick();
  };
  // Wie setTimeout, läuft aber auch im verdeckten Tab pünktlich mit der Abfrage.
  SerialPtt.prototype.after = function (ms, fn) {
    const job = { at: Date.now() + ms, fn: fn };
    this.jobs.push(job);
    return job;
  };
  SerialPtt.prototype.cancel = function (job) {
    this.jobs = this.jobs.filter((j) => j !== job);
  };
  SerialPtt.prototype.runJobs = function () {
    if (!this.jobs.length) return;
    const t = Date.now();
    const due = this.jobs.filter((j) => j.at <= t);
    if (!due.length) return;
    this.jobs = this.jobs.filter((j) => j.at > t);
    for (const j of due) j.fn();
  };
  SerialPtt.prototype.hung = function () {
    this.hangs += 1;
    if (this.hangs >= HANG_MAX) this.reopen();
    else this.wake();
  };
  // Anschluss schließen und wieder öffnen. Der gelernte Ruhepegel bleibt.
  SerialPtt.prototype.reopen = async function () {
    const port = this.port;
    if (!port || this.opening || this.reopening) return false;
    const idle = this.idle;
    const out = this.wantOut;
    this.reopening = true;
    let ok = false;
    try {
      await this.close();
      if (wanted()) ok = await this.open(port);
    } finally {
      this.reopening = false;
    }
    if (ok) {
      if (idle) this.idle = idle;
      this.wantOutputs(out);
    } else this.retry(port, idle);
    return ok;
  };
  SerialPtt.prototype.retry = async function (port, idle) {
    const gen = ++this.retryGen;
    for (let i = 0; i < RETRY_MAX; i++) {
      await sleep(RETRY_MS);
      if (gen !== this.retryGen || this.port || this.opening || !wanted()) return;
      if (await this.open(port)) {
        if (idle) this.idle = idle;
        return;
      }
      // Neu eingesteckt kann der Adapter unter einem anderen Eintrag stehen.
      if (gen !== this.retryGen || await this.autoConnect()) return;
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
        this.runJobs();
        await this.poll();
      } finally {
        if (run === this.pollRun) {
          this.busy = false;
          this.lastPollAt = Date.now();
          if (this.port && !this.timer && !this.ticker) {
            const wait = Math.max(2, POLL_MS - (Date.now() - started));
            this.timer = root.setTimeout(tick, wait);
          }
        }
      }
    };
    this.tick = tick;
    this.timer = root.setTimeout(tick, POLL_MS);
    this.syncTicker();
    if (!this.watch) {
      this.watch = root.setInterval(() => {
        if (!this.port) return;
        if (isHidden()) return;
        if (this.busy) {
          if (Date.now() - this.pollStartedAt > HANG_MS) this.hung();
          return;
        }
        if (!this.lastPollAt || Date.now() - this.lastPollAt > 250) this.wake();
      }, 250);
    }
  };
  SerialPtt.prototype.wake = function () {
    if (!this.port || !this.tick) return;
    if (this.busy) {
      if (Date.now() - this.pollStartedAt < HANG_MS) return;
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
  SerialPtt.prototype.poll = async function () {
    if (!this.port) return;
    const gen = this.pollGen;
    let now;
    const asked = Date.now();
    try {
      const signals = await this.port.getSignals();
      if (gen !== this.pollGen || !this.port) return;
      this.hangs = 0;
      this.noteSpeed(Date.now() - asked);
      if (!signals) return;
      now = lineMap(signals);
    } catch (e) {
      if (gen !== this.pollGen) return;
      // Abfrage gescheitert, Adapter vielleicht noch da: nicht bis zum Neuladen aufgeben.
      this.reopen();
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
    this.holdTxd();
    // Offener Doppelklick (jobs) wird vorher noch abgewartet.
    if (this.stale && !this.jobs.length && !LINES.some((k) => this.down[k] || this.pending[k])) this.reopen();
  };
  // Antwortet der Adapter dauerhaft träge, fallen kurze Drücke durch. Neu öffnen hilft.
  SerialPtt.prototype.noteSpeed = function (ms) {
    const s = this.stats;
    s.polls += 1;
    s.ms += ms;
    if (ms > s.max) s.max = ms;
    this.slowN = ms >= SLOW_MS ? this.slowN + 1 : 0;
    const t = Date.now();
    if (this.slowN < SLOW_N || t - this.slowAt < SLOW_PAUSE_MS) return;
    this.slowN = 0;
    this.slowAt = t;
    s.slow += 1;
    this.stale = true;
  };
  SerialPtt.prototype.takeStats = function () {
    const s = this.stats;
    this.stats = { polls: 0, ms: 0, max: 0, opens: 0, slow: 0 };
    return Promise.resolve(s);
  };
  // Adapter abgezogen. Beim Einstecken meldet sich der Browser mit „connect“.
  SerialPtt.prototype.lost = async function (port) {
    this.retryGen += 1;
    if (!this.port || (port && port !== this.port)) return;
    await this.close();
  };
  SerialPtt.prototype.disconnect = async function () {
    setWanted(false);
    this.retryGen += 1;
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
    this.hangs = 0;
    this.stale = false;
    this.readGen += 1;
    this.txdPump += 1;
    if (this.ticker) this.ticker.stop();
    this.ticker = null;
    if (this.blinkTimer) root.clearInterval(this.blinkTimer);
    this.blinkTimer = 0;
    this.blinkOn = false;
    const port = this.port;
    const reader = this.reader;
    const was = this.down || blankDown();
    this.wantOut = blankOut();
    const wrote = Date.now();
    while (this.writer && Date.now() - wrote < 200) await sleep(10);
    if (port && typeof port.setSignals === 'function') {
      try {
        await limit(port.setSignals({ dataTerminalReady: false, requestToSend: false, break: false }), 500);
      } catch (e) { /* schon zu */ }
    }
    this.port = null;
    this.out = null;
    this.outBusy = false;
    this.outAgain = false;
    this.txdHoldAt = 0;
    this.writer = null;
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
      try { await limit(reader.cancel(), 500); } catch (e) { /* schon zu */ }
    }
    if (port) {
      try { await limit(port.close(), 1000); } catch (e) { /* schon zu */ }
    }
    if (this.h.onChange) this.h.onChange();
  };

  // --- Abfrage in einem eigenen Thread -----------------------------------------
  // Ist die Seite beschäftigt, läuft die Abfrage dort trotzdem im vollen Takt weiter.
  // Auch im verdeckten Tab bremst der Browser diesen Thread nicht.
  function storeCopy() {
    const out = {};
    for (const k of [LS, LS_OFF]) {
      try { out[k] = root.localStorage.getItem(k); } catch (e) { out[k] = null; }
    }
    return out;
  }

  // Seite: gleiche Aufrufe wie SerialPtt, die Arbeit macht der Thread.
  function SerialRemote(handlers) {
    this.h = handlers || {};
    this.local = null;      // Ersatz ohne Thread
    this.worker = null;
    this.seq = 0;
    this.calls = new Map();
    this.jobs = new Map();
    this.want = null;
    this.hiddenAt = isHidden() ? Date.now() : 0;
    try {
      this.worker = new root.Worker('/static/serial_ptt.js', { name: WORKER_NAME });
    } catch (e) {
      this.useLocal();
      return;
    }
    this.guard = root.setTimeout(() => this.useLocal(), WORKER_WAIT_MS);
    this.worker.onerror = () => { if (this.guard) this.useLocal(); };
    this.worker.onmessage = (ev) => this.onMessage(ev.data || {});
    const wake = () => {
      if (this.local) return;
      if (isHidden()) {
        if (!this.hiddenAt) this.hiddenAt = Date.now();
        return;
      }
      const away = this.hiddenAt ? Date.now() - this.hiddenAt : 0;
      this.hiddenAt = 0;
      this.post({ t: 'back', away: away });
    };
    if (root.document) root.document.addEventListener('visibilitychange', wake);
    if (typeof root.addEventListener === 'function') {
      root.addEventListener('focus', wake);
      root.addEventListener('storage', (ev) => {
        if (ev.key === LS || ev.key === LS_OFF) this.post({ t: 'store', store: storeCopy() });
      });
    }
  }
  SerialRemote.prototype.post = function (msg) {
    if (this.worker) this.worker.postMessage(msg);
  };
  SerialRemote.prototype.onMessage = function (m) {
    if (m.t === 'ready') {
      root.clearTimeout(this.guard);
      this.guard = 0;
      if (!m.ok) this.useLocal();
    } else if (m.t === 'line') {
      if (this.h.onLine) this.h.onLine(m.line, m.down);
    } else if (m.t === 'open') {
      if (this.h.onOpen) this.h.onOpen();
    } else if (m.t === 'beat') {
      this.post({ t: 'beat' });   // erst nach der Quittung kommt der nächste Takt
      if (this.h.onBeat) this.h.onBeat();
    } else if (m.t === 'job') {
      const job = this.jobs.get(m.id);
      this.jobs.delete(m.id);
      if (job) job.fn();
    } else if (m.t === 'answer') {
      const done = this.calls.get(m.id);
      this.calls.delete(m.id);
      if (done) done(m.value);
    }
  };
  // Kein Thread oder dort kein serieller Anschluss: wie bisher in der Seite abfragen.
  SerialRemote.prototype.useLocal = function () {
    if (this.local) return;
    if (this.guard) root.clearTimeout(this.guard);
    this.guard = 0;
    if (this.worker) this.worker.terminate();
    this.worker = null;
    this.local = new SerialPtt(this.h);
    if (this.want) this.local.wantOutputs(this.want);
    for (const job of this.jobs.values()) job.local = this.local.after(Math.max(0, job.at - Date.now()), job.fn);
    this.jobs.clear();
    const calls = Array.from(this.calls.values());
    this.calls.clear();
    if (calls.length) this.local.autoConnect().then((ok) => { for (const done of calls) done(ok); });
  };
  SerialRemote.prototype.ask = function (what, extra) {
    const id = ++this.seq;
    return new Promise((resolve) => {
      this.calls.set(id, resolve);
      this.post(Object.assign({ t: what, id: id }, extra));
    });
  };
  SerialRemote.prototype.autoConnect = function () {
    if (this.local) return this.local.autoConnect();
    return this.ask('connect', { store: storeCopy() });
  };
  SerialRemote.prototype.takeStats = function () {
    if (this.local) return this.local.takeStats();
    return this.ask('stats');
  };
  SerialRemote.prototype.wantOutputs = function (want) {
    if (this.local) { this.local.wantOutputs(want); return; }
    this.want = want;
    this.post({ t: 'outputs', want: want });
  };
  SerialRemote.prototype.after = function (ms, fn) {
    if (this.local) return this.local.after(ms, fn);
    const job = { id: ++this.seq, at: Date.now() + ms, fn: fn, local: null };
    this.jobs.set(job.id, job);
    this.post({ t: 'after', id: job.id, ms: ms });
    return job;
  };
  SerialRemote.prototype.cancel = function (job) {
    if (!job) return;
    if (this.local) { this.local.cancel(job.local || job); return; }
    this.jobs.delete(job.id);
  };
  SerialRemote.prototype.lost = function (port) {
    if (this.local) return this.local.lost(port);
    this.post({ t: 'lost' });
    return Promise.resolve();
  };
  SerialRemote.prototype.close = function () {
    if (this.local) return this.local.close();
    this.post({ t: 'close' });
    return Promise.resolve();
  };

  // Seitenthread oder eigener Thread, je nachdem, was der Browser kann.
  function createPtt(handlers) {
    return typeof root.Worker === 'function' ? new SerialRemote(handlers) : new SerialPtt(handlers);
  }

  // Der eigene Thread: Hier läuft SerialPtt, die Seite bekommt nur die Ereignisse.
  function runWorker() {
    const post = (msg) => root.postMessage(msg);
    let store = {};
    // Im Thread gibt es keinen localStorage. Die Seite schickt die beiden Werte mit.
    const shim = { getItem: (k) => (store[k] == null ? null : store[k]), setItem() {}, removeItem() {} };
    try { Object.defineProperty(root, 'localStorage', { value: shim, configurable: true }); } catch (e) { /* bleibt */ }
    const ok = SerialPtt.supported();
    if (!ok) { post({ t: 'ready', ok: false }); return; }
    const dev = new SerialPtt({
      onLine: (line, down) => post({ t: 'line', line: line, down: down }),
      onOpen: () => post({ t: 'open' }),
    });
    let beatOpen = false;
    root.setInterval(() => {
      if (!dev.port || beatOpen) return;
      beatOpen = true;
      post({ t: 'beat' });
    }, BEAT_MS);
    root.onmessage = async (ev) => {
      const m = ev.data || {};
      if (m.t === 'connect') {
        store = m.store || {};
        post({ t: 'answer', id: m.id, value: await dev.autoConnect() });
      } else if (m.t === 'store') store = m.store || {};
      else if (m.t === 'stats') post({ t: 'answer', id: m.id, value: await dev.takeStats() });
      else if (m.t === 'outputs') dev.wantOutputs(m.want);
      else if (m.t === 'after') root.setTimeout(() => post({ t: 'job', id: m.id }), m.ms);
      else if (m.t === 'beat') beatOpen = false;
      else if (m.t === 'back') {
        if (dev.port && m.away >= BG_REOPEN_MS) dev.stale = true;
        dev.wake();
      } else if (m.t === 'lost') {
        // Welcher Adapter fehlt, weiß nur dieser Thread: seine Anschlüsse sind eigene Objekte.
        let ports = [];
        try { ports = await root.navigator.serial.getPorts(); } catch (e) { ports = []; }
        if (dev.port && ports.indexOf(dev.port) < 0) dev.lost();
      } else if (m.t === 'close') dev.close();
    };
    post({ t: 'ready', ok: true });
  }

  const api = {
    SerialPtt: SerialPtt,
    SerialRemote: SerialRemote,
    createPtt: createPtt,
    runWorker: runWorker,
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
  if (typeof WorkerGlobalScope !== 'undefined' && root instanceof WorkerGlobalScope
      && root.name === WORKER_NAME) runWorker();
})(typeof window !== 'undefined' ? window : globalThis);

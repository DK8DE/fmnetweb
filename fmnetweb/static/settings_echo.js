/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* Echotest in den Einstellungen: Knopf halten sendet auf TG 9990, loslassen spielt das Echo ab. */
'use strict';
(function () {
  const $ = (id) => document.getElementById(id);
  const btn = $('echo');
  if (!btn) return;

  const ECHO_TG = 9990;
  const TX_GRACE_MS = 1500;
  const WS_MAX_BUFFERED = 64 * 1024;
  const TG_WAIT_MS = 4000;
  const ECHO_IDLE_MS = 4000;
  const ECHO_MAX_MS = 30000;
  const LABEL = 'Echotest (TG 9990)';

  let ws = null;
  let wsOpen = false;
  let st = null;
  let ctx = null;
  let gain = null;
  let rxNode = null;
  let txNode = null;
  let micStream = null;
  let micSource = null;
  let micGain = null;
  let sinkMode = '';
  let sinkAudio = null;
  let rxBufferMs = null;
  let audioReady = null;

  let held = false;
  let busy = false;
  let holdGen = 0;
  let pttSent = false;
  let pttSentAt = 0;
  let pttRefused = false;
  let closeTimer = 0;
  let echoDeadline = 0;
  let lastRxAt = 0;
  let heardEcho = false;

  function lsGet(k) {
    try { return localStorage.getItem(k) || ''; } catch (e) { return ''; }
  }
  function savedVol() {
    const saved = lsGet('fmnw-vol');
    if (saved !== '' && Number.isFinite(Number(saved))) return Number(saved);
    return 70;
  }
  function savedMicVol() {
    const saved = lsGet('fmnw-mic-vol');
    if (saved !== '' && Number.isFinite(Number(saved))) return Number(saved);
    return 100;
  }
  function show(text) {
    const box = $('result');
    if (box) box.textContent = text || '';
  }
  function setLabel(text) {
    btn.textContent = text;
  }
  function send(obj) {
    if (ws && wsOpen) ws.send(JSON.stringify(obj));
  }
  function txConfirmed() {
    return !!(st && st.tx && st.tx.active && st.tx.owner_is_me);
  }
  function onEchoTg() {
    return !!(st && st.state === 'verbunden' && st.tg === ECHO_TG);
  }
  function micApi() {
    return window.FMNW_SETTINGS_MIC || null;
  }

  function detectSinkMode() {
    if (typeof AudioContext !== 'undefined' && 'setSinkId' in AudioContext.prototype) return 'context';
    if (typeof HTMLMediaElement !== 'undefined' && 'setSinkId' in HTMLMediaElement.prototype) return 'element';
    return '';
  }
  async function applySink(id) {
    try {
      if (sinkMode === 'context' && ctx) await ctx.setSinkId(id || '');
      else if (sinkMode === 'element' && sinkAudio) await sinkAudio.setSinkId(id || '');
      return true;
    } catch (e) {
      if (id) return applySink('');
      return false;
    }
  }

  function applyTone() {
    const prefs = window.FMNW_AUDIO ? window.FMNW_AUDIO.readLocal() : { highpassHz: 80, lowpassHz: 7000 };
    const msg = { type: 'filter', highpass: prefs.highpassHz, lowpass: prefs.lowpassHz };
    if (txNode) txNode.port.postMessage(msg);
    if (rxNode) rxNode.port.postMessage(msg);
  }
  function applyTxEq() {
    if (!txNode || !window.FMNW_TXEQ) return;
    const api = window.FMNW_TXEQ;
    const before = api.readCookie();
    const p = api.forTransmit ? api.forTransmit(before) : before;
    if (api.writeCookie && p.on !== before.on) api.writeCookie(p);
    txNode.port.postMessage({ type: 'eq', on: p.on, bands: p.bands });
  }
  function applyTxDyn() {
    if (!txNode || !window.FMNW_TXDYN) return;
    const p = window.FMNW_TXDYN.readCookie();
    txNode.port.postMessage({
      type: 'dyn', gate: p.gate, gateDb: p.gateDb, gateMs: p.gateMs, comp: p.comp,
      compDb: p.compDb, ratio: p.ratio, outDb: p.outDb,
    });
  }
  function applyLive() {
    if (micGain) micGain.gain.value = savedMicVol() / 100;
    if (gain && ctx) gain.gain.setTargetAtTime(savedVol() / 100, ctx.currentTime, 0.02);
    applyTone();
    applyTxEq();
    applyTxDyn();
  }
  function configureRx() {
    if (!rxNode || !st) return;
    if (st.rx_buffer_ms !== rxBufferMs) {
      rxBufferMs = st.rx_buffer_ms;
      rxNode.port.postMessage({ type: 'config', bufferMs: rxBufferMs });
    }
  }
  function flushRx() {
    if (rxNode) rxNode.port.postMessage({ type: 'flush' });
  }

  function stopMic() {
    if (micSource) {
      try { micSource.disconnect(); } catch (e) { /* schon getrennt */ }
      micSource = null;
    }
    if (micStream) {
      micStream.getTracks().forEach((t) => t.stop());
      micStream = null;
    }
  }

  async function openMic() {
    const prefs = window.FMNW_AUDIO ? await window.FMNW_AUDIO.effective() : {
      echoCancellation: true, noiseSuppression: true, autoGainControl: true,
      highpassHz: 80, lowpassHz: 7000,
    };
    const base = {
      echoCancellation: prefs.echoCancellation !== false,
      noiseSuppression: prefs.noiseSuppression !== false,
      autoGainControl: prefs.autoGainControl !== false,
    };
    const id = lsGet('fmnw-mic');
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: id ? Object.assign({ deviceId: { exact: id } }, base) : base,
      });
    } catch (e) {
      if (!id || e.name === 'NotAllowedError' || e.name === 'SecurityError') throw e;
      stream = await navigator.mediaDevices.getUserMedia({ audio: base });
    }
    if (!held) {
      stream.getTracks().forEach((t) => t.stop());
      return false;
    }
    stopMic();
    micStream = stream;
    micSource = ctx.createMediaStreamSource(stream);
    if (!micGain) {
      micGain = ctx.createGain();
      micGain.connect(txNode);
    }
    micGain.gain.value = savedMicVol() / 100;
    micSource.connect(micGain);
    applyTone();
    applyTxEq();
    applyTxDyn();
    return true;
  }

  function startAudio() {
    if (audioReady) return audioReady;
    audioReady = (async () => {
      sinkMode = detectSinkMode();
      try {
        ctx = new AudioContext({ sampleRate: 48000, latencyHint: 'interactive' });
      } catch (e) {
        ctx = new AudioContext();
      }
      if (!ctx.audioWorklet) throw new Error('AudioWorklet fehlt – Seite über https:// öffnen');
      await ctx.audioWorklet.addModule('/static/rx-worklet.js');
      await ctx.audioWorklet.addModule('/static/tx-worklet.js?v=gate2');
      gain = ctx.createGain();
      gain.gain.value = savedVol() / 100;
      if (sinkMode === 'element') {
        const dest = ctx.createMediaStreamDestination();
        gain.connect(dest);
        sinkAudio = new Audio();
        sinkAudio.autoplay = true;
        sinkAudio.srcObject = dest.stream;
        sinkAudio.play().catch(() => {});
      } else {
        gain.connect(ctx.destination);
      }
      rxNode = new AudioWorkletNode(ctx, 'rx-player', {
        numberOfInputs: 0, numberOfOutputs: 1, outputChannelCount: [1],
      });
      rxNode.connect(gain);
      txNode = new AudioWorkletNode(ctx, 'tx-capture', {
        numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1],
        channelCount: 1, channelCountMode: 'explicit', channelInterpretation: 'speakers',
      });
      txNode.port.onmessage = (ev) => onMicBlock(ev.data);
      const mute = ctx.createGain();
      mute.gain.value = 0;
      txNode.connect(mute);
      mute.connect(ctx.destination);
      applyTone();
      applyTxEq();
      applyTxDyn();
      const spk = lsGet('fmnw-spk');
      if (spk && sinkMode) await applySink(spk);
      await ctx.resume().catch(() => {});
    })().catch((e) => {
      audioReady = null;
      throw e;
    });
    return audioReady;
  }

  function onMicBlock(data) {
    if (!data || !data.pcm) return;
    if (!held || !pttSent || pttRefused || !ws || !wsOpen) return;
    if (!onEchoTg()) return;
    if (!txConfirmed() && performance.now() - pttSentAt >= TX_GRACE_MS) return;
    if (ws.bufferedAmount > WS_MAX_BUFFERED) return;
    ws.send(data.pcm);
  }

  function onAudio(buf) {
    if (!(buf instanceof ArrayBuffer) || buf.byteLength < 2) return;
    if (held && !pttRefused) return;
    if (!rxNode) return;
    lastRxAt = performance.now();
    heardEcho = true;
    rxNode.port.postMessage(buf, [buf]);
    armClose();
  }

  function onMessage(msg) {
    if (msg.type === 'state') {
      st = msg;
      configureRx();
      if (held && pttSent && !onEchoTg()) stopTx('Echotest abgebrochen: TG ist nicht 9990.');
      if (!held && heardEcho && st && !st.talker) armClose(800);
      return;
    }
    if (msg.type === 'notice' && msg.text) {
      show(String(msg.text));
      if (msg.ptt_refused && held && !txConfirmed()) {
        pttRefused = true;
        if (txNode) txNode.port.postMessage({ active: false });
        setLabel(LABEL);
        btn.classList.remove('tx');
      }
    }
  }

  function connect() {
    if (ws && (wsOpen || ws.readyState === WebSocket.CONNECTING)) return;
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    let sock;
    try {
      sock = new WebSocket(proto + '//' + location.host + '/ws');
    } catch (e) {
      show('Echotest nicht möglich: Verbindung zum Funkgerät fehlt.');
      return;
    }
    ws = sock;
    sock.binaryType = 'arraybuffer';
    sock.onopen = () => {
      if (ws !== sock) return;
      wsOpen = true;
    };
    sock.onmessage = (ev) => {
      if (ws !== sock) return;
      if (typeof ev.data === 'string') {
        let msg;
        try { msg = JSON.parse(ev.data); } catch (e) { return; }
        onMessage(msg);
      } else {
        onAudio(ev.data);
      }
    };
    sock.onclose = () => {
      if (ws !== sock) return;
      ws = null;
      wsOpen = false;
      st = null;
      if (held) stopTx('Echotest abgebrochen: Verbindung getrennt.');
    };
    sock.onerror = () => { /* onclose folgt */ };
  }

  function waitUntil(pred, ms) {
    return new Promise((resolve) => {
      const t0 = performance.now();
      const tick = () => {
        if (pred()) return resolve(true);
        if (performance.now() - t0 >= ms) return resolve(false);
        setTimeout(tick, 40);
      };
      tick();
    });
  }

  function stopTx(text) {
    if (txNode) txNode.port.postMessage({ active: false });
    if (pttSent) send({ cmd: 'ptt', on: false });
    pttSent = false;
    pttRefused = false;
    held = false;
    setLabel(LABEL);
    btn.classList.remove('tx');
    stopMic();
    if (text) show(text);
    armClose(200);
  }

  function armClose(ms) {
    if (held) return;
    clearTimeout(closeTimer);
    const wait = ms == null ? ECHO_IDLE_MS : ms;
    closeTimer = setTimeout(closeLink, wait);
  }

  function closeLink() {
    if (held || busy) {
      armClose(200);
      return;
    }
    if (heardEcho && performance.now() < echoDeadline && st && st.talker) {
      armClose(ECHO_IDLE_MS);
      return;
    }
    if (heardEcho && lastRxAt && performance.now() - lastRxAt < ECHO_IDLE_MS
        && performance.now() < echoDeadline) {
      armClose(ECHO_IDLE_MS);
      return;
    }
    clearTimeout(closeTimer);
    closeTimer = 0;
    if (ws) {
      const sock = ws;
      ws = null;
      wsOpen = false;
      try { sock.close(); } catch (e) { /* egal */ }
    }
    st = null;
    stopMic();
    if (sinkAudio) {
      sinkAudio.pause();
      sinkAudio.srcObject = null;
      sinkAudio = null;
    }
    if (ctx) {
      ctx.close().catch(() => {});
      ctx = null;
    }
    gain = null;
    rxNode = null;
    txNode = null;
    micGain = null;
    audioReady = null;
    rxBufferMs = null;
    heardEcho = false;
    const api = micApi();
    if (api && api.resume) api.resume();
  }

  async function beginHold() {
    const gen = ++holdGen;
    busy = true;
    held = true;
    pttSent = false;
    pttRefused = false;
    heardEcho = false;
    clearTimeout(closeTimer);
    btn.classList.add('tx');
    setLabel('SENDET');
    show('Echotest: TG 9990 wird vorbereitet …');
    const api = micApi();
    if (api && api.pause) api.pause();
    try {
      if (!window.isSecureContext || !navigator.mediaDevices
          || typeof navigator.mediaDevices.getUserMedia !== 'function') {
        stopTx('Mikrofon nicht verfügbar.');
        return;
      }
      try {
        await startAudio();
      } catch (e) {
        if (gen === holdGen) stopTx('Ton konnte nicht gestartet werden: ' + (e && e.message ? e.message : e));
        return;
      }
      if (!held || gen !== holdGen) return;
      connect();
      try {
        const micOk = await openMic();
        if (!held || gen !== holdGen) return;
        if (!micOk) {
          stopTx('');
          return;
        }
      } catch (e) {
        if (gen === holdGen) stopTx('Mikrofon nicht verfügbar.');
        return;
      }
      const linked = await waitUntil(() => wsOpen && st, TG_WAIT_MS);
      if (!held || gen !== holdGen) return;
      if (!linked) {
        stopTx('Echotest nicht möglich: Verbindung zum Funkgerät fehlt.');
        return;
      }
      if (st.state !== 'verbunden') {
        stopTx('Echotest nicht möglich: nicht verbunden.');
        return;
      }
      if (st.tg !== ECHO_TG) {
        show('TG 9990 wird eingestellt …');
        send({ cmd: 'select_tg', tg: ECHO_TG });
        const ready = await waitUntil(() => st && st.tg === ECHO_TG, TG_WAIT_MS);
        if (!held || gen !== holdGen) return;
        if (!ready || !onEchoTg()) {
          stopTx('Echotest nicht möglich: TG 9990 nicht erreicht.');
          return;
        }
      }
      if (!held || gen !== holdGen || !onEchoTg()) return;
      flushRx();
      applyTxEq();
      applyTxDyn();
      send({ cmd: 'ptt', on: true });
      pttSent = true;
      pttSentAt = performance.now();
      if (txNode) txNode.port.postMessage({ active: true });
      show('Sprechen, danach loslassen. Das Echo kommt hier.');
    } finally {
      busy = false;
    }
  }

  function endHold() {
    if (!held && !pttSent) return;
    const sent = pttSent;
    holdGen += 1;
    held = false;
    if (txNode) txNode.port.postMessage({ active: false });
    if (pttSent) send({ cmd: 'ptt', on: false });
    pttSent = false;
    pttRefused = false;
    setLabel(LABEL);
    btn.classList.remove('tx');
    stopMic();
    if (sent) {
      show('Echo …');
      echoDeadline = performance.now() + ECHO_MAX_MS;
      armClose(ECHO_MAX_MS);
    } else {
      armClose(200);
    }
  }

  btn.addEventListener('contextmenu', (e) => e.preventDefault());
  btn.addEventListener('pointerdown', (e) => {
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    e.preventDefault();
    try { btn.setPointerCapture(e.pointerId); } catch (err) { /* egal */ }
    beginHold();
  });
  const up = () => endHold();
  btn.addEventListener('pointerup', up);
  btn.addEventListener('pointercancel', up);
  btn.addEventListener('lostpointercapture', up);
  btn.addEventListener('pointerleave', (e) => {
    if (!btn.hasPointerCapture || !btn.hasPointerCapture(e.pointerId)) up();
  });
  btn.addEventListener('keydown', (e) => {
    if (e.key !== ' ' && e.key !== 'Enter') return;
    e.preventDefault();
    if (!e.repeat && !held) beginHold();
  });
  btn.addEventListener('keyup', (e) => {
    if (e.key !== ' ' && e.key !== 'Enter') return;
    e.preventDefault();
    endHold();
  });
  document.addEventListener('input', applyLive);
  document.addEventListener('change', (e) => {
    applyLive();
    if (e.target && e.target.id === 'spk-sel' && ctx) applySink(lsGet('fmnw-spk'));
    if (e.target && e.target.id === 'mic-sel' && held && ctx) openMic().catch(() => {});
  });
  window.addEventListener('pagehide', () => {
    if (held || pttSent) endHold();
    closeLink();
  });
})();

/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* Ton und RC-28 auf der Einstellungsseite. Die Werte liegen im Browser. */
'use strict';
(function () {
  const $ = (id) => document.getElementById(id);
  const LS_MIC = 'fmnw-mic';
  const LS_SPK = 'fmnw-spk';
  const LS_VOL = 'fmnw-vol';
  const LS_MIC_VOL = 'fmnw-mic-vol';
  const LS_RC_SENS = 'fmnw-rc28-steps';
  const TXT_NO_SINK = 'Lautsprecher-Auswahl wird von diesem Browser nicht unterstützt – Ausgabe über das Systemgerät.';

  let micStream = null;
  let micCtx = null;
  let micAnalyser = null;
  let micBuf = null;
  let micGain = null;

  function lsGet(k) {
    try { return localStorage.getItem(k) || ''; } catch (e) { return ''; }
  }
  function lsSet(k, v) {
    try {
      if (v) localStorage.setItem(k, v); else localStorage.removeItem(k);
    } catch (e) { /* ohne Speicher */ }
  }

  function fillSelect(sel, devices, saved, fallbackName) {
    const keep = sel.value;
    sel.textContent = '';
    const def = document.createElement('option');
    def.value = '';
    def.textContent = 'Standard';
    sel.appendChild(def);
    let n = 0;
    for (const d of devices) {
      if (d.deviceId === 'default' || !d.deviceId) continue;
      n++;
      const o = document.createElement('option');
      o.value = d.deviceId;
      o.textContent = d.label || (fallbackName + ' ' + n);
      sel.appendChild(o);
    }
    const want = saved || keep;
    sel.value = [...sel.options].some((o) => o.value === want) ? want : '';
  }

  async function refreshDevices() {
    if (!navigator.mediaDevices || typeof navigator.mediaDevices.enumerateDevices !== 'function') return;
    let list = [];
    try { list = await navigator.mediaDevices.enumerateDevices(); } catch (e) { return; }
    const ins = list.filter((d) => d.kind === 'audioinput');
    const outs = list.filter((d) => d.kind === 'audiooutput');
    const labelled = ins.some((d) => d.label);
    fillSelect($('mic-sel'), ins, lsGet(LS_MIC), 'Mikrofon');
    fillSelect($('spk-sel'), outs, lsGet(LS_SPK), 'Lautsprecher');
    $('dev-perm').classList.toggle('hidden', labelled);
  }

  function stopMicTest() {
    if (micStream) {
      for (const t of micStream.getTracks()) t.stop();
      micStream = null;
    }
    if (micCtx) {
      micCtx.close().catch(() => {});
      micCtx = null;
    }
    micAnalyser = null;
    micGain = null;
    const bar = $('mic-test-bar');
    if (bar) bar.style.width = '0';
  }

  async function startMicTest() {
    stopMicTest();
    if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== 'function') return false;
    const id = lsGet(LS_MIC);
    const base = { echoCancellation: true, noiseSuppression: true, autoGainControl: true };
    try {
      micStream = await navigator.mediaDevices.getUserMedia({
        audio: id ? Object.assign({ deviceId: { exact: id } }, base) : base,
      });
    } catch (e) {
      return false;
    }
    micCtx = new AudioContext();
    const src = micCtx.createMediaStreamSource(micStream);
    micGain = micCtx.createGain();
    micGain.gain.value = savedMicVol() / 100;
    micAnalyser = micCtx.createAnalyser();
    micAnalyser.fftSize = 512;
    micBuf = new Float32Array(micAnalyser.fftSize);
    src.connect(micGain);
    micGain.connect(micAnalyser);
    if (micCtx.state !== 'running') micCtx.resume().catch(() => {});
    return true;
  }

  function meterPct(rms) {
    if (rms <= 0.0001) return 0;
    const db = 20 * Math.log10(rms);
    return Math.max(0, Math.min(100, (db + 50) * 2));
  }

  function drawMicTest() {
    const bar = $('mic-test-bar');
    if (bar && micAnalyser) {
      micAnalyser.getFloatTimeDomainData(micBuf);
      let s = 0;
      for (let i = 0; i < micBuf.length; i++) s += micBuf[i] * micBuf[i];
      bar.style.width = meterPct(Math.sqrt(s / micBuf.length)).toFixed(1) + '%';
    }
    requestAnimationFrame(drawMicTest);
  }

  function savedMicVol() {
    const saved = lsGet(LS_MIC_VOL);
    if (saved !== '' && Number.isFinite(Number(saved))) return Number(saved);
    return 100;
  }

  function bindVolume(inputId, outputId, key, fallback) {
    const input = $(inputId);
    const saved = lsGet(key);
    if (saved !== '' && Number.isFinite(Number(saved))) input.value = saved;
    else input.value = String(fallback);
    const apply = () => {
      $(outputId).textContent = Number(input.value) + ' %';
      try { localStorage.setItem(key, String(Number(input.value))); } catch (e) { /* ohne Speicher */ }
      if (key === LS_MIC_VOL && micGain) micGain.gain.value = Number(input.value) / 100;
    };
    input.addEventListener('input', apply);
    apply();
  }

  function setupVolume() {
    bindVolume('vol', 'vol-out', LS_VOL, 70);
    bindVolume('mic-vol', 'mic-vol-out', LS_MIC_VOL, 100);
  }

  function sinkSupported() {
    return (typeof AudioContext !== 'undefined' && 'setSinkId' in AudioContext.prototype)
      || (typeof HTMLMediaElement !== 'undefined' && 'setSinkId' in HTMLMediaElement.prototype);
  }

  function setupDevices() {
    const spk = $('spk-sel');
    if (!sinkSupported()) {
      spk.disabled = true;
      $('spk-note').textContent = TXT_NO_SINK;
      $('spk-note').classList.remove('hidden');
    }
    $('mic-sel').addEventListener('change', async () => {
      lsSet(LS_MIC, $('mic-sel').value);
      if (micStream) await startMicTest();
    });
    spk.addEventListener('change', () => lsSet(LS_SPK, spk.value));
    $('dev-perm').addEventListener('click', async () => {
      if (await startMicTest()) refreshDevices();
    });
    if (navigator.mediaDevices && typeof navigator.mediaDevices.addEventListener === 'function') {
      navigator.mediaDevices.addEventListener('devicechange', refreshDevices);
    }
    refreshDevices().then(() => {
      if (!$('dev-perm').classList.contains('hidden')) return;
      startMicTest();
    });
    window.addEventListener('pagehide', stopMicTest);
    requestAnimationFrame(drawMicTest);
  }

  function setupRc28() {
    const box = $('rc');
    const api = window.FMNW_RC28;
    if (!box || !api || !api.Rc28.supported()) return;
    box.classList.remove('hidden');
    const rc = new api.Rc28({
      onChange: () => {
        const on = rc.connected();
        $('rc-status').textContent = on
          ? 'verbunden'
          : 'nicht verbunden – Knopf drücken und „Icom RC-28“ auswählen';
        $('rc-connect').classList.toggle('hidden', !!on);
      },
    });
    const sens = $('rc-sens');
    sens.value = lsGet(LS_RC_SENS) || '30';
    if (!sens.value) sens.value = '30';
    rc.setStepsPerTg(Number(sens.value));
    sens.addEventListener('change', () => {
      lsSet(LS_RC_SENS, sens.value);
      rc.setStepsPerTg(Number(sens.value));
    });
    $('rc-connect').addEventListener('click', async () => {
      if (!(await rc.request())) {
        $('rc-status').textContent = 'nicht verbunden – Knopf drücken und „Icom RC-28“ auswählen';
      }
    });
    navigator.hid.addEventListener('connect', () => rc.autoConnect());
    navigator.hid.addEventListener('disconnect', (e) => rc.lost(e.device));
    rc.autoConnect().then(() => {
      const on = rc.connected();
      $('rc-status').textContent = on
        ? 'verbunden'
        : 'nicht verbunden – Knopf drücken und „Icom RC-28“ auswählen';
      $('rc-connect').classList.toggle('hidden', !!on);
    });
  }

  if (!$('vol') || !$('mic-vol') || !$('mic-sel')) return;
  setupVolume();
  setupDevices();
  setupRc28();
})();

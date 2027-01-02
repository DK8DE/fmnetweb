/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* Ton, RC-28 und serielle Sendetaste auf der Einstellungsseite. Die Werte liegen im Browser. */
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
  let micFilters = null;
  let micDyn = null;
  let micTestPeak = 0;
  let micTestPeakColor = '#2fbf55';
  let micTestShown = 0;
  function peakZoneColor(pct) {
    if (pct >= 88.889) return '#d63a3a';
    if (pct >= 66.667) return '#e0b400';
    return '#2fbf55';
  }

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
    micFilters = null;
    micDyn = null;
    const bar = $('mic-test-bar');
    if (bar) bar.style.width = '0';
    micTestPeak = 0;
    micTestPeakColor = '#2fbf55';
    micTestShown = 0;
    const peak = $('mic-test-peak');
    if (peak) {
      peak.style.left = '0';
      peak.style.background = '';
      peak.hidden = true;
    }
  }

  async function startMicTest() {
    stopMicTest();
    if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== 'function') return false;
    const id = lsGet(LS_MIC);
    const prefs = window.FMNW_AUDIO ? await window.FMNW_AUDIO.effective() : {
      echoCancellation: true, noiseSuppression: true, autoGainControl: true,
      highpassHz: 80, lowpassHz: 7000,
    };
    const base = {
      echoCancellation: prefs.echoCancellation !== false,
      noiseSuppression: prefs.noiseSuppression !== false,
      autoGainControl: prefs.autoGainControl !== false,
    };
    try {
      micStream = await navigator.mediaDevices.getUserMedia({
        audio: id ? Object.assign({ deviceId: { exact: id } }, base) : base,
      });
    } catch (e) {
      return false;
    }
    micCtx = new AudioContext();
    if (micCtx.audioWorklet) {
      try { await micCtx.audioWorklet.addModule('/static/tx-dyn-worklet.js?v=gate2'); } catch (e) { /* Test ohne Gate */ }
    }
    const src = micCtx.createMediaStreamSource(micStream);
    micGain = micCtx.createGain();
    micGain.gain.value = savedMicVol() / 100;
    micAnalyser = micCtx.createAnalyser();
    micAnalyser.fftSize = 256;
    micAnalyser.smoothingTimeConstant = 0;
    micBuf = new Float32Array(micAnalyser.fftSize);
    src.connect(micGain);
    micFilters = [];
    let node = micGain;
    const qs = [0.541196100146197, 1.3065629648763766];
    const hp = Number(prefs.highpassHz) || 80;
    const lp = Number(prefs.lowpassHz) || 7000;
    for (const q of qs) {
      const f = micCtx.createBiquadFilter();
      f.type = 'highpass';
      f.frequency.value = hp;
      f.Q.value = q;
      node.connect(f);
      node = f;
      micFilters.push(f);
    }
    for (const q of qs) {
      const f = micCtx.createBiquadFilter();
      f.type = 'lowpass';
      f.frequency.value = lp;
      f.Q.value = q;
      node.connect(f);
      node = f;
      micFilters.push(f);
    }
    if (micCtx.audioWorklet) {
      try {
        micDyn = new AudioWorkletNode(micCtx, 'tx-dyn-preview', {
          numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1],
        });
        node.connect(micDyn);
        node = micDyn;
        applyTxDyn(readTxDyn());
        applyTxEq(readTxEq());
      } catch (e) {
        micDyn = null;
      }
    }
    node.connect(micAnalyser);
    if (micCtx.state !== 'running') micCtx.resume().catch(() => {});
    return true;
  }

  function meterPct(peak) {
    if (peak <= 0.0001) return 0;
    if (peak >= 0.99) return 100;
    const db = 20 * Math.log10(peak);
    return Math.max(0, Math.min(100, (db + 50) * 2));
  }

  function drawMicTest() {
    const bar = $('mic-test-bar');
    if (bar && micAnalyser) {
      micAnalyser.getFloatTimeDomainData(micBuf);
      let peak = 0;
      for (let i = 0; i < micBuf.length; i++) {
        const a = Math.abs(micBuf[i]);
        if (a > peak) peak = a;
      }
      const pct = meterPct(peak);
      micTestShown = pct >= micTestShown ? pct : Math.max(pct, micTestShown * 0.93);
      bar.style.width = micTestShown.toFixed(1) + '%';
      if (pct > micTestPeak) {
        micTestPeak = pct;
        micTestPeakColor = peakZoneColor(pct);
      } else {
        micTestPeak = Math.max(pct, micTestPeak * 0.992);
      }
      const peakMark = $('mic-test-peak');
      if (peakMark) {
        peakMark.style.left = micTestPeak.toFixed(1) + '%';
        peakMark.style.background = micTestPeakColor;
        peakMark.hidden = micTestPeak < 0.5;
      }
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

  function serialStatusText(dev) {
    if (!dev || !dev.port) return 'nicht verbunden – Knopf drücken und den USB-Seriell-Adapter auswählen';
    if (!dev.idle) return 'verbunden · warte auf ruhige Leitungen';
    return dev.pressed ? 'verbunden · Taste gedrückt' : 'verbunden';
  }

  function paintSerialNames(dev) {
    const names = [
      ['clearToSend', 'serial-cts-name'],
      ['dataSetReady', 'serial-dsr-name'],
      ['dataCarrierDetect', 'serial-dcd-name'],
      ['ringIndicator', 'serial-ri-name'],
    ];
    const live = !!(dev && dev.port && dev.down);
    for (const [key, id] of names) {
      const el = $(id);
      if (el) el.classList.toggle('serial-on', live && !!dev.down[key]);
    }
  }

  function paintSerial(dev) {
    const on = !!(dev && dev.port);
    $('serial-status').textContent = serialStatusText(dev);
    paintSerialNames(dev);
    $('serial-connect').classList.toggle('hidden', on);
    if ($('serial-disconnect')) $('serial-disconnect').classList.toggle('hidden', !on);
  }

  function setupSerialInfo() {
    const dlg = $('serial-info-dialog');
    const open = $('serial-info');
    if (!dlg || !open) return;
    const close = () => { if (dlg.open) dlg.close(); };
    open.addEventListener('click', () => {
      if (typeof dlg.showModal === 'function') dlg.showModal();
    });
    if ($('serial-info-close')) $('serial-info-close').addEventListener('click', close);
    dlg.addEventListener('click', (e) => { if (e.target === dlg) close(); });
  }

  const KEY_TIPS = {
    off: 'Diese Taste löst nichts aus.',
    ptt: 'Sendet, solange die Taste gedrückt ist. Mit Einrasten schaltet ein Druck zwischen Dauersenden und Aus.',
    scan: 'Schaltet den Suchlauf ein oder aus.',
    next: 'Wechselt auf die nächste TG, auf der gerade jemand spricht oder vor weniger als 10 Sekunden gesprochen hat.',
    favnext: 'Geht zur nächsten Favoriten-TG, wie die Taste TG ▶.',
    favprev: 'Geht zur vorherigen Favoriten-TG, wie die Taste ◀ TG.',
    favactive: 'Geht zur nächsten Favoriten-TG, auf der gerade jemand spricht oder vor weniger als 10 Sekunden gesprochen hat.',
    buddy: 'Wechselt auf die TG, auf der ein Buddy aus der Liste spricht oder vor weniger als 10 Sekunden gesprochen hat.',
    buddy2: 'Wie der nächste aktive Buddy, aber nur Buddies mit zwei Sternen.',
    home: 'Wechselt auf die eingestellte Standard-Talkgroup.',
    back: 'Wechselt auf die TG, die zuletzt gewählt war.',
    mute: 'Schaltet den Empfang stumm oder wieder an.',
    micmute: 'Schaltet nur das eigene Mikrofon stumm. Der Empfang bleibt an.',
    sstvmute: 'Schaltet nur die SSTV-Töne stumm. Sprache bleibt hörbar.',
    volup: 'Erhöht die Empfangslautstärke um 5 Prozent.',
    voldown: 'Verringert die Empfangslautstärke um 5 Prozent.',
    record: 'Startet die Aufnahme des Empfangs auf der aktuellen TG. Der nächste Druck beendet sie.',
    funk: 'Öffnet Funk.',
    sstv: 'Öffnet SSTV.',
    view: 'Wechselt zwischen Funk und SSTV.',
  };
  const LED_TIPS = {
    off: 'Diese LED bleibt aus.',
    ptt: 'Leuchtet, solange du sendest oder die Sendetaste eingerastet ist. Beim Dauerlicht blinkt sie in den letzten 15 Sekunden der Sendezeit.',
    buddy: 'Leuchtet, solange ein Rufzeichen aus der Buddy-Liste spricht.',
    buddy2: 'Leuchtet, solange ein Buddy mit zwei Sternen spricht.',
    monitor: 'Leuchtet, solange auf einer Monitor-TG jemand spricht.',
    jump: 'Leuchtet, solange auf einer Favoriten-TG mit Sofort jemand spricht.',
    sstv: 'Leuchtet, solange auf TG 26599 oder 265990 jemand anderes sendet.',
    mute: 'Leuchtet, solange der Empfang stumm ist.',
    buddyhold: 'Leuchtet, solange ein Buddy spricht, und danach noch etwa 5 Sekunden.',
    scanhold: 'Leuchtet, solange der Suchlauf auf einer gefundenen TG stehen bleibt.',
    sstvtx: 'Leuchtet, solange diese Seite ein SSTV-Bild sendet.',
    sstvmute: 'Leuchtet, solange die SSTV-Töne stumm sind.',
    micmute: 'Leuchtet, solange das eigene Mikrofon stumm ist.',
    rx: 'Leuchtet, solange auf der eingestellten TG jemand anderes spricht.',
    link: 'Leuchtet, solange die Verbindung zum Funknetz steht.',
    scan: 'Leuchtet, solange der Suchlauf eingeschaltet ist.',
  };
  let syncSerialDrops = function () {};

  function ledSelect(sel) {
    const id = sel && sel.id ? sel.id : '';
    return id.indexOf('serial-dtr') === 0 || id.indexOf('serial-rts') === 0 || id.indexOf('serial-txd') === 0;
  }

  function setupSerialTips() {
    const box = $('serial-ptt');
    if (!box) return;
    let tip = $('serial-tip');
    if (!tip) {
      tip = document.createElement('div');
      tip.id = 'serial-tip';
      tip.className = 'serial-tip';
      tip.hidden = true;
      document.body.appendChild(tip);
    }
    function hideTip() { tip.hidden = true; }
    function showTip(text, anchor) {
      if (!text || !anchor) { hideTip(); return; }
      tip.textContent = text;
      tip.hidden = false;
      const r = anchor.getBoundingClientRect();
      const tw = tip.offsetWidth;
      const th = tip.offsetHeight;
      let left = r.right + 8;
      let top = r.top;
      if (left + tw > window.innerWidth - 8) left = Math.max(8, r.left - tw - 8);
      if (top + th > window.innerHeight - 8) top = Math.max(8, window.innerHeight - th - 8);
      tip.style.left = left + 'px';
      tip.style.top = top + 'px';
    }
    function closeMenus(except) {
      box.querySelectorAll('.serial-dd.open').forEach((dd) => {
        if (dd === except) return;
        dd.classList.remove('open');
        const btn = dd.querySelector('.serial-dd-btn');
        const menu = dd.querySelector('.serial-dd-menu');
        if (btn) btn.setAttribute('aria-expanded', 'false');
        if (menu) menu.hidden = true;
      });
      hideTip();
    }
    function syncOne(sel) {
      const dd = sel.closest('.serial-dd');
      const btn = dd && dd.querySelector('.serial-dd-btn');
      const opt = sel.options[sel.selectedIndex];
      if (btn) btn.textContent = opt ? opt.textContent : '';
    }
    syncSerialDrops = function () {
      box.querySelectorAll('select').forEach(syncOne);
    };
    box.querySelectorAll('select').forEach((sel) => {
      if (sel.closest('.serial-dd')) return;
      const tips = ledSelect(sel) ? LED_TIPS : KEY_TIPS;
      for (const opt of sel.options) {
        if (tips[opt.value]) opt.title = tips[opt.value];
      }
      const dd = document.createElement('div');
      dd.className = 'serial-dd';
      sel.parentNode.insertBefore(dd, sel);
      dd.appendChild(sel);
      sel.classList.add('serial-dd-native');
      sel.tabIndex = -1;
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'serial-dd-btn';
      btn.setAttribute('aria-haspopup', 'listbox');
      btn.setAttribute('aria-expanded', 'false');
      const menu = document.createElement('div');
      menu.className = 'serial-dd-menu';
      menu.setAttribute('role', 'listbox');
      menu.hidden = true;
      dd.appendChild(btn);
      dd.appendChild(menu);
      function fill() {
        menu.textContent = '';
        for (const opt of sel.options) {
          const item = document.createElement('button');
          item.type = 'button';
          item.className = 'serial-dd-item';
          item.setAttribute('role', 'option');
          item.dataset.value = opt.value;
          item.textContent = opt.textContent;
          item.setAttribute('aria-selected', opt.value === sel.value ? 'true' : 'false');
          item.addEventListener('mouseenter', () => showTip(opt.title, item));
          item.addEventListener('focus', () => showTip(opt.title, item));
          item.addEventListener('mouseleave', hideTip);
          item.addEventListener('click', () => {
            if (sel.value !== opt.value) {
              sel.value = opt.value;
              sel.dispatchEvent(new Event('change', { bubbles: true }));
            }
            closeMenus();
            btn.focus();
          });
          menu.appendChild(item);
        }
      }
      btn.addEventListener('click', () => {
        const open = !dd.classList.contains('open');
        closeMenus(open ? dd : null);
        if (!open) return;
        fill();
        dd.classList.add('open');
        btn.setAttribute('aria-expanded', 'true');
        menu.hidden = false;
      });
      syncOne(sel);
    });
    document.addEventListener('click', (ev) => {
      if (!ev.target.closest('.serial-dd')) closeMenus();
    });
    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape') closeMenus();
    });
    window.addEventListener('scroll', hideTip, true);
    const refresh = () => syncSerialDrops();
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => setTimeout(refresh, 0));
    else setTimeout(refresh, 0);
  }

  function setupSerialPtt() {
    const box = $('serial-ptt');
    const api = window.FMNW_SERIAL;
    setupSerialInfo();
    if (!box || !api || !api.SerialPtt.supported()) return;
    box.classList.remove('hidden');
    const lines = [
      ['clearToSend', 'serial-cts'],
      ['dataSetReady', 'serial-dsr'],
      ['dataCarrierDetect', 'serial-dcd'],
      ['ringIndicator', 'serial-ri'],
    ];
    const outs = [
      ['dataTerminalReady', 'serial-dtr'],
      ['requestToSend', 'serial-rts'],
      ['txd', 'serial-txd'],
    ];
    const ledTest = { dataTerminalReady: 'off', requestToSend: 'off', txd: 'off' };
    const testBtns = [
      ['serial-dtr-test', 'dataTerminalReady', 'steady'],
      ['serial-dtr-blink-test', 'dataTerminalReady', 'blink'],
      ['serial-rts-test', 'requestToSend', 'steady'],
      ['serial-rts-blink-test', 'requestToSend', 'blink'],
      ['serial-txd-test', 'txd', 'steady'],
      ['serial-txd-blink-test', 'txd', 'blink'],
    ];
    function paintLedTest() {
      const on = !!(dev && dev.port);
      for (const [id, pin, mode] of testBtns) {
        const btn = $(id);
        if (!btn) continue;
        const pressed = on && ledTest[pin] === mode;
        btn.disabled = false;
        btn.setAttribute('aria-pressed', pressed ? 'true' : 'false');
        btn.classList.toggle('blink', mode === 'blink');
      }
    }
    function ensureSerial() {
      // requestPort braucht die Klick-Geste, deshalb ohne vorheriges await.
      if (dev.port) return Promise.resolve(true);
      return dev.request();
    }
    function applyLedTest() {
      if (dev && dev.port) dev.wantOutputs(ledTest);
      paintLedTest();
    }
    function clearLedTest() {
      ledTest.dataTerminalReady = 'off';
      ledTest.requestToSend = 'off';
      ledTest.txd = 'off';
      applyLedTest();
    }
    function paintMap() {
      const map = api.readMap();
      for (const [key, id] of lines) {
        const sel = $(id);
        const latch = $(id + '-latch');
        const wrap = $(id + '-latch-wrap');
        if (!sel) continue;
        sel.value = map[key].action;
        if (latch) latch.checked = !!map[key].latch;
        if (wrap) wrap.classList.toggle('hidden', map[key].action !== 'ptt');
        if ($(id + '-double')) $(id + '-double').value = map[key].double || 'off';
      }
      for (const [key, id] of outs) {
        if ($(id)) $(id).value = (map.outputs && map.outputs[key]) || 'off';
        if ($(id + '-blink')) $(id + '-blink').value = (map.blinks && map.blinks[key]) || 'off';
      }
      syncSerialDrops();
    }
    function uiLatchMode() {
      try { return localStorage.getItem('fmnw-ptt-latch') === '1'; } catch (e) { return false; }
    }
    function setUiLatchMode(on) {
      try { localStorage.setItem('fmnw-ptt-latch', on ? '1' : '0'); } catch (e) { /* ohne Speicher */ }
    }
    function applyLatchChecks(on) {
      for (const [, id] of lines) {
        const sel = $(id);
        const latch = $(id + '-latch');
        if (sel && latch && sel.value === 'ptt') latch.checked = !!on;
      }
    }
    function saveMap() {
      const map = api.readMap();
      let pttCount = 0;
      let latchOn = false;
      for (const [key, id] of lines) {
        const sel = $(id);
        const latch = $(id + '-latch');
        const dbl = $(id + '-double');
        if (!sel) continue;
        const ptt = sel.value === 'ptt';
        if (ptt) pttCount += 1;
        if (ptt && latch && latch.checked) latchOn = true;
        map[key] = {
          action: sel.value,
          latch: ptt && !!(latch && latch.checked),
          double: dbl ? dbl.value : 'off',
        };
      }
      if (pttCount) {
        for (const [key] of lines) {
          if (map[key] && map[key].action === 'ptt') map[key].latch = latchOn;
        }
        setUiLatchMode(latchOn);
      }
      map.outputs = map.outputs || {};
      map.blinks = map.blinks || {};
      for (const [key, id] of outs) {
        if ($(id)) map.outputs[key] = $(id).value;
        if ($(id + '-blink')) map.blinks[key] = $(id + '-blink').value;
      }
      api.writeMap(map);
      paintMap();
    }
    setupSerialTips();
    paintMap();
    try {
      const stored = localStorage.getItem('fmnw-ptt-latch');
      if (stored === '1' || stored === '0') {
        applyLatchChecks(stored === '1');
        saveMap();
      }
    } catch (e) { /* ohne Speicher */ }
    for (const [, id] of lines) {
      if ($(id)) $(id).addEventListener('change', () => {
        const sel = $(id);
        const latch = $(id + '-latch');
        if (sel && latch && sel.value === 'ptt') latch.checked = uiLatchMode();
        saveMap();
      });
      if ($(id + '-latch')) $(id + '-latch').addEventListener('change', (ev) => {
        applyLatchChecks(ev.target.checked);
        saveMap();
      });
      if ($(id + '-double')) $(id + '-double').addEventListener('change', saveMap);
    }
    for (const [, id] of outs) {
      if ($(id)) $(id).addEventListener('change', saveMap);
      if ($(id + '-blink')) $(id + '-blink').addEventListener('change', saveMap);
    }
    window.addEventListener('storage', (ev) => {
      if (ev.key === api.LS_MAP || ev.key === 'fmnw-serial-latch' || ev.key === 'fmnw-ptt-latch') paintMap();
    });
    const dev = new api.SerialPtt({
      onChange: () => {
        if (!dev.port) {
          ledTest.dataTerminalReady = 'off';
          ledTest.requestToSend = 'off';
          ledTest.txd = 'off';
        }
        paintSerial(dev);
        paintLedTest();
      },
      onOpen: () => applyLedTest(),
    });
    for (const [id, pin, mode] of testBtns) {
      const btn = $(id);
      if (!btn) continue;
      btn.addEventListener('click', async () => {
        if (!(await ensureSerial())) {
          paintSerial(dev);
          paintLedTest();
          return;
        }
        ledTest[pin] = ledTest[pin] === mode ? 'off' : mode;
        applyLedTest();
      });
    }
    $('serial-connect').addEventListener('click', async () => {
      if (!(await dev.request())) paintSerial(dev);
      applyLedTest();
    });
    if ($('serial-disconnect')) {
      $('serial-disconnect').addEventListener('click', () => { clearLedTest(); dev.disconnect(); });
    }
    navigator.serial.addEventListener('connect', () => dev.autoConnect());
    navigator.serial.addEventListener('disconnect', (e) => dev.lost(e.target));
    window.addEventListener('pagehide', () => { clearLedTest(); dev.close(); });
    paintLedTest();
    dev.autoConnect().then(() => { paintSerial(dev); applyLedTest(); });
    setInterval(() => {
      if (dev.port) return;
      dev.autoConnect().then(() => { paintSerial(dev); applyLedTest(); });
    }, 1000);
  }

  function paintHz() {
    if ($('hp-hz') && $('hp-hz-out')) $('hp-hz-out').textContent = $('hp-hz').value + ' Hz';
    if ($('lp-hz') && $('lp-hz-out')) $('lp-hz-out').textContent = $('lp-hz').value + ' Hz';
  }

  function readTxDyn() {
    const api = window.FMNW_TXDYN;
    const raw = {
      gate: !!($('tx-gate') && $('tx-gate').checked),
      gateDb: $('tx-gate-db') ? Number($('tx-gate-db').value) : -45,
      gateMs: $('tx-gate-ms') ? Number($('tx-gate-ms').value) : 2,
      comp: !!($('tx-comp') && $('tx-comp').checked),
      compDb: $('tx-comp-db') ? Number($('tx-comp-db').value) : -18,
      ratio: $('tx-comp-ratio') ? Number($('tx-comp-ratio').value) : 3,
      outDb: $('tx-comp-out') ? Number($('tx-comp-out').value) : 0,
    };
    return api ? api.normalize(raw) : raw;
  }

  function paintTxDyn(prefs) {
    const api = window.FMNW_TXDYN;
    const p = api ? api.normalize(prefs) : prefs;
    if ($('tx-gate')) $('tx-gate').checked = !!p.gate;
    if ($('tx-comp')) $('tx-comp').checked = !!p.comp;
    if ($('tx-gate-db')) $('tx-gate-db').value = String(p.gateDb);
    if ($('tx-gate-ms')) $('tx-gate-ms').value = String(p.gateMs);
    if ($('tx-comp-db')) $('tx-comp-db').value = String(p.compDb);
    if ($('tx-comp-ratio')) $('tx-comp-ratio').value = String(p.ratio);
    if ($('tx-comp-out')) $('tx-comp-out').value = String(p.outDb);
    if ($('tx-gate-db-out')) $('tx-gate-db-out').textContent = p.gateDb + ' dB';
    if ($('tx-gate-ms-out')) $('tx-gate-ms-out').textContent = p.gateMs + ' ms';
    if ($('tx-comp-db-out')) $('tx-comp-db-out').textContent = p.compDb + ' dB';
    if ($('tx-comp-ratio-out')) $('tx-comp-ratio-out').textContent = p.ratio + ':1';
    if ($('tx-comp-out-out')) $('tx-comp-out-out').textContent = p.outDb + ' dB';
  }

  function applyTxDyn(prefs) {
    if (!micDyn) return;
    const p = window.FMNW_TXDYN ? window.FMNW_TXDYN.normalize(prefs) : prefs;
    micDyn.port.postMessage({
      type: 'dyn', gate: p.gate, gateDb: p.gateDb, gateMs: p.gateMs, comp: p.comp,
      compDb: p.compDb, ratio: p.ratio, outDb: p.outDb,
    });
  }

  function readTxEq() {
    const api = window.FMNW_TXEQ;
    return api ? api.readCookie() : { on: false, bands: [] };
  }

  function applyTxEq(prefs) {
    if (!micDyn) return;
    const p = window.FMNW_TXEQ ? window.FMNW_TXEQ.normalize(prefs) : prefs;
    micDyn.port.postMessage({ type: 'eq', on: !!p.on, bands: p.bands || [] });
  }

  function setupTxEq() {
    const api = window.FMNW_TXEQ;
    const box = $('tx-eq');
    const canvas = $('tx-eq-view');
    if (!api || !box || !canvas) return;
    const view = api.mount(canvas, (prefs) => {
      const next = api.normalize(prefs);
      next.on = api.shaped(next) ? true : !!box.checked;
      if (next.on) box.checked = true;
      api.writeCookie(next);
      applyTxEq(next);
    });
    const paint = () => {
      const before = api.readCookie();
      const p = api.forTransmit(before);
      if (p.on !== before.on) api.writeCookie(p);
      box.checked = !!p.on;
      if (view) view.set(p);
      applyTxEq(p);
    };
    paint();
    box.addEventListener('change', () => {
      const next = view ? view.prefs() : api.readCookie();
      next.on = !!box.checked;
      api.forTransmit(next);
      api.writeCookie(next);
      if (view) view.set(next);
      applyTxEq(next);
    });
  }

  function setupTxDyn() {
    const api = window.FMNW_TXDYN;
    if (!api || !$('tx-gate') || !$('tx-comp') || !$('tx-gate-db') || !$('tx-gate-ms')
        || !$('tx-comp-db') || !$('tx-comp-ratio') || !$('tx-comp-out')) return;
    paintTxDyn(api.readCookie());
    applyTxDyn(readTxDyn());
    const save = () => {
      const next = readTxDyn();
      paintTxDyn(next);
      api.writeCookie(next);
      applyTxDyn(next);
    };
    for (const id of ['tx-gate', 'tx-comp']) $(id).addEventListener('change', save);
    for (const id of ['tx-gate-db', 'tx-gate-ms', 'tx-comp-db', 'tx-comp-ratio', 'tx-comp-out']) {
      $(id).addEventListener('input', save);
    }
  }

  function applyMicFilters(hp, lp) {
    if (!micFilters) return;
    for (const f of micFilters) {
      f.frequency.value = f.type === 'highpass' ? hp : lp;
    }
  }

  function paintAudioProc(prefs, shared) {
    const p = window.FMNW_AUDIO ? window.FMNW_AUDIO.normalize(prefs) : prefs;
    if ($('mic-echo')) $('mic-echo').checked = p.echoCancellation !== false;
    if ($('mic-ns')) $('mic-ns').checked = p.noiseSuppression !== false;
    if ($('mic-agc')) $('mic-agc').checked = p.autoGainControl !== false;
    if ($('hp-hz')) $('hp-hz').value = String(p.highpassHz || 80);
    if ($('lp-hz')) $('lp-hz').value = String(p.lowpassHz || 7000);
    paintHz();
    if ($('audio-shared')) $('audio-shared').checked = !!shared;
  }

  function readAudioProc() {
    const raw = {
      echoCancellation: !$('mic-echo') || $('mic-echo').checked,
      noiseSuppression: !$('mic-ns') || $('mic-ns').checked,
      autoGainControl: !$('mic-agc') || $('mic-agc').checked,
      highpassHz: $('hp-hz') ? Number($('hp-hz').value) : 80,
      lowpassHz: $('lp-hz') ? Number($('lp-hz').value) : 7000,
    };
    return window.FMNW_AUDIO ? window.FMNW_AUDIO.normalize(raw) : raw;
  }

  function audioProcStatus(text) {
    const el = $('audio-proc-status');
    if (el) el.textContent = text || '';
  }

  async function setupAudioProc() {
    const api = window.FMNW_AUDIO;
    if (!api || !$('mic-echo') || !$('mic-ns') || !$('mic-agc') || !$('audio-shared')
        || !$('hp-hz') || !$('lp-hz')) return;
    let shared = false;
    let prefs = api.readLocal();
    try {
      const remote = await api.fetchRemote();
      shared = remote.shared;
      if (shared) {
        prefs = remote.prefs;
        api.writeLocal(prefs);
      }
    } catch (e) {
      audioProcStatus('Die Stationswerte konnten nicht gelesen werden.');
    }
    paintAudioProc(prefs, shared);

    async function applyChange(restartMic) {
      const next = readAudioProc();
      paintAudioProc(next, $('audio-shared').checked);
      const wantShared = $('audio-shared').checked;
      api.writeLocal(next);
      applyMicFilters(next.highpassHz, next.lowpassHz);
      audioProcStatus('');
      try {
        if (wantShared) {
          await api.saveRemote(true, next);
          shared = true;
        } else if (shared) {
          await api.saveRemote(false, next);
          shared = false;
        }
      } catch (e) {
        $('audio-shared').checked = shared;
        audioProcStatus('Die Audioeinstellung konnte nicht gespeichert werden.');
        return;
      }
      if (restartMic && micStream) await startMicTest();
    }

    for (const id of ['mic-echo', 'mic-ns', 'mic-agc', 'audio-shared']) {
      $(id).addEventListener('change', () => { applyChange(true); });
    }
    for (const id of ['hp-hz', 'lp-hz']) {
      $(id).addEventListener('input', () => {
        const next = readAudioProc();
        paintHz();
        api.writeLocal(next);
        applyMicFilters(next.highpassHz, next.lowpassHz);
      });
      $(id).addEventListener('change', () => { applyChange(false); });
    }
  }

  window.FMNW_SETTINGS_MIC = {
    pause: stopMicTest,
    resume() {
      const perm = $('dev-perm');
      if (perm && !perm.classList.contains('hidden')) return;
      if ($('mic-sel')) startMicTest();
    },
  };

  if (!$('vol') || !$('mic-vol') || !$('mic-sel')) return;
  setupVolume();
  setupDevices();
  setupAudioProc();
  setupTxDyn();
  setupTxEq();
  setupRc28();
  setupSerialPtt();
})();

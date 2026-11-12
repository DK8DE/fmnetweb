/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – SSTV-Ansicht: Reiter, Sitzung auf dem Pi (TG 26599), Empfang,
 * Galerie, Senden. Baut auf window.FMNW (app.js) und den sstv-*.js-Modulen auf. */
'use strict';
(function () {
  const $ = (id) => document.getElementById(id);
  const F = window.FMNW;
  const M = window.FMNW_SSTV_MODES;
  if (!F || !M) return;
  const SSTV_TG = M.SSTV_TG;

  let viewOn = false;
  // Ansicht verlassen: laufende Sendung zuerst abbrechen (Senden-Teil setzt das)
  const leaveHooks = [];
  const enterHooks = [];

  function st() { return F.state(); }
  function onTg() { const s = st(); return !!s && s.tg === SSTV_TG; }

  // --- Reiter --------------------------------------------------------------
  function setView(on) {
    if (on === viewOn) return;
    if (!on) for (const fn of leaveHooks) fn();
    else if (F.releasePtt) F.releasePtt();   // Sprechtaste nicht in die SSTV-Ansicht mitnehmen
    viewOn = on;
    F.sstvView = on;
    if (on) for (const fn of enterHooks) fn();
    document.querySelector('main.app').classList.toggle('sstv-on', on);
    $('view-sstv').classList.toggle('hidden', !on);
    $('tab-funk').setAttribute('aria-selected', on ? 'false' : 'true');
    $('tab-sstv').setAttribute('aria-selected', on ? 'true' : 'false');
    F.send({ cmd: 'sstv_view', on: on });
    renderBanner();
    if (on) window.scrollTo(0, 0);
  }

  // Roter Punkt am Reiter, solange jemand auf der SSTV-TG sendet (nicht bei eigener Sendung)
  function renderDot() {
    const s = st();
    const busy = s && s.state === 'verbunden' && s.sstv && s.sstv.busy;
    const own = s && s.tx && s.tx.active;
    const on = !!busy && !own;
    const call = on ? (busy.call || 'unbekannt') : '';
    $('sstv-dot').classList.toggle('hidden', !on);
    const tab = $('tab-sstv');
    tab.title = on ? 'Betrieb auf TG ' + SSTV_TG + ': ' + call : '';
    if (on) tab.setAttribute('aria-label', 'SSTV – Betrieb auf TG ' + SSTV_TG + ': ' + call);
    else tab.removeAttribute('aria-label');
  }

  function renderBanner() {
    const b = $('sstv-banner');
    const s = st();
    const wrong = viewOn && s && s.sstv && s.sstv.in_session && s.tg !== SSTV_TG;
    b.textContent = wrong ? 'TG gewechselt – SSTV nur auf ' + SSTV_TG : '';
    b.classList.toggle('hidden', !wrong);
  }

  // Hinweis in der Funk-Ansicht, wenn ein Bild ankommt
  let hintText = '';
  function incomingHint(call) {
    if (viewOn) return;
    hintText = '📷 SSTV-Bild von ' + (call || 'unbekannt') + ' kommt an – antippen zum Ansehen';
    F.notice(hintText);
  }

  function setup() {
    $('tab-funk').addEventListener('click', () => setView(false));
    $('tab-sstv').addEventListener('click', () => setView(true));
    // Nur der SSTV-Hinweis selbst öffnet die Ansicht, keine spätere Meldung
    $('notice').addEventListener('click', () => {
      if (hintText && $('notice').textContent === hintText) setView(true);
      hintText = '';
    });
    F.on('open', () => { if (viewOn) F.send({ cmd: 'sstv_view', on: true }); });
    F.on('state', renderBanner);
    F.on('state', renderDot);
  }

  setup();

  // Für die Teile Empfang/Senden in dieser Datei
  window.FMNW_SSTV = {
    get viewOn() { return viewOn; }, onTg: onTg, setView: setView,
    incomingHint: incomingHint, onLeave: (fn) => leaveHooks.push(fn),
    onEnter: (fn) => enterHooks.push(fn),
    rxBusy: false, addToGallery: null,
  };
})();

/* --- Senden ---------------------------------------------------------------- */
(function () {
  const $ = (id) => document.getElementById(id);
  const F = window.FMNW;
  const S = window.FMNW_SSTV;
  const M = window.FMNW_SSTV_MODES;
  const ENC = window.FMNW_SSTV_ENC;
  const IMG = window.FMNW_SSTV_IMG;
  if (!F || !S || !M || !ENC || !IMG) return;

  const LS_CALL = 'fmnw-sstv-callsign';
  const LS_TEXT = 'fmnw-sstv-text';
  const MAX_EDGE = 1600;   // reicht für 320×256, spart Speicher am Handy
  const CONFIRM_MS = 2000;
  const MARGIN_S = 5;
  const MAX_BACKLOG = 10;   // Blöcke (200 ms), die bei vollem Puffer warten dürfen

  let source = null;     // {width, height, data} des gewählten Bildes (begrenzt)
  let tx = null;         // laufende Sendung
  let lastMsg = '';      // Ergebnis der letzten Sendung (bleibt stehen)

  function lsGet(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function lsSet(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* egal */ } }
  function fmt(sec) {
    sec = Math.max(0, Math.ceil(sec));
    return Math.floor(sec / 60) + ':' + String(sec % 60).padStart(2, '0');
  }
  function mode() { return M.MODES[$('sstv-mode').value] || M.MODES.martin1; }

  // --- Bild laden und Vorschau ------------------------------------------------
  async function loadFile(file) {
    try {
      let bmp = await createImageBitmap(file);
      const big = Math.max(bmp.width, bmp.height);
      if (big > MAX_EDGE) {
        const f = MAX_EDGE / big;
        const small = await createImageBitmap(bmp, {
          resizeWidth: Math.max(1, Math.round(bmp.width * f)),
          resizeHeight: Math.max(1, Math.round(bmp.height * f)), resizeQuality: 'high',
        });
        bmp.close();
        bmp = small;
      }
      const c = document.createElement('canvas');
      c.width = bmp.width; c.height = bmp.height;
      const g = c.getContext('2d');
      g.drawImage(bmp, 0, 0);
      bmp.close();
      const d = g.getImageData(0, 0, c.width, c.height);
      source = { width: d.width, height: d.height, data: d.data };
      lastMsg = '';
    } catch (e) {
      source = null;
      F.notice('Bild konnte nicht gelesen werden');
    }
    renderPreview();
    update();
  }

  function drawCallsign(g, w, h) {
    const s = F.state();
    const call = s && s.callsign ? String(s.callsign) : '';
    if (!call || !$('sstv-callsign').checked) return;
    const size = Math.round(h / 10);
    g.font = 'bold ' + size + 'px system-ui, sans-serif';
    g.textBaseline = 'top';
    g.lineJoin = 'round';
    g.lineWidth = 3;
    g.strokeStyle = '#000';
    g.fillStyle = '#fff';
    g.strokeText(call, 6, 6);
    g.fillText(call, 6, 6);
  }

  // Freitext unten mittig; Schrift wird verkleinert, bis er in die Breite passt
  function drawText(g, w, h) {
    const text = $('sstv-text').value.trim();
    if (!text) return;
    let size = Math.round(h / 12);
    const min = Math.max(8, Math.round(h / 24));
    for (;;) {
      g.font = 'bold ' + size + 'px system-ui, sans-serif';
      if (size <= min || g.measureText(text).width <= w - 12) break;
      size--;
    }
    g.textAlign = 'center';
    g.textBaseline = 'bottom';
    g.lineJoin = 'round';
    g.lineWidth = 3;
    g.strokeStyle = '#000';
    g.fillStyle = '#fff';
    g.strokeText(text, w / 2, h - 6, w - 12);
    g.fillText(text, w / 2, h - 6, w - 12);
    g.textAlign = 'start';
  }

  // Vorschau = genau das Bild, das gesendet wird
  function renderPreview() {
    const m = mode();
    const c = $('sstv-tx-canvas');
    c.width = m.width; c.height = m.height;
    const g = c.getContext('2d', { willReadFrequently: true });
    g.fillStyle = '#000';
    g.fillRect(0, 0, m.width, m.height);
    if (!source) return;
    const px = IMG.fitImage(source, m.width, m.height);
    g.putImageData(new ImageData(px, m.width, m.height), 0, 0);
    drawCallsign(g, m.width, m.height);
    drawText(g, m.width, m.height);
  }

  function framePixels() {
    const m = mode();
    return $('sstv-tx-canvas').getContext('2d', { willReadFrequently: true }).getImageData(0, 0, m.width, m.height).data;
  }

  // --- Sperren -----------------------------------------------------------------
  function blockReason() {
    const s = F.state();
    if (!s || s.state !== 'verbunden') return 'Nicht verbunden';
    if (s.tg !== M.SSTV_TG) return 'SSTV nur auf TG ' + M.SSTV_TG;
    if (s.talker) return 'Gerade spricht ' + (s.talker.call || '?');
    if (S.rxBusy) return 'Empfang läuft';
    if (s.tx && s.tx.active) {
      return s.tx.owner_is_me ? 'Erst die Sprechtaste loslassen' : 'Es sendet bereits ein anderes Gerät';
    }
    if (!source) return 'Erst ein Bild wählen';
    const m = mode();
    if (s.tx && s.tx.max_s < m.durationS + MARGIN_S) return 'Max. Sendezeit zu kurz für ' + m.name;
    return '';
  }

  function updateModes() {
    const s = F.state();
    const max = s && s.tx ? s.tx.max_s : 600;
    for (const o of $('sstv-mode').options) {
      const m = M.MODES[o.value];
      const len = m.durationS < 60 ? Math.round(m.durationS) + ' s' : fmt(m.durationS);
      const short = max < m.durationS + MARGIN_S;
      o.disabled = short;
      o.textContent = m.name + ' (' + len + ')' + (short ? ' (max. Sendezeit zu kurz)' : '');
    }
  }

  function update() {
    updateModes();
    if (tx) return;
    const why = blockReason();
    $('sstv-send').disabled = !!why;
    $('sstv-tx-status').textContent = why || lastMsg;
  }

  // --- Sendung -------------------------------------------------------------------
  function setSending(on) {
    $('sstv-send').classList.toggle('hidden', on);
    $('sstv-cancel').classList.toggle('hidden', !on);
    $('sstv-tx-progress').classList.toggle('hidden', !on);
    $('sstv-pick').disabled = on;
    $('sstv-mode').disabled = on;
    $('sstv-callsign').disabled = on;
    $('sstv-text').disabled = on;
    if (!on) $('sstv-tx-bar').style.width = '0';
  }

  async function wakeLock() {
    try {
      if (navigator.wakeLock) return await navigator.wakeLock.request('screen');
    } catch (e) { /* egal */ }
    return null;
  }

  function start() {
    if (tx || blockReason()) { update(); return; }
    const m = mode();
    const rgba = framePixels();
    let pcm;
    try {
      pcm = ENC.encode(m.id, rgba);
    } catch (e) {
      F.notice('Bild konnte nicht kodiert werden');
      return;
    }
    tx = { mode: m, rgba: new Uint8ClampedArray(rgba), pcm: pcm, worker: null, phase: 'wait',
           queue: [], timer: null, lock: null };
    setSending(true);
    $('sstv-tx-status').textContent = 'Warte auf Freigabe …';
    F.send({ cmd: 'ptt', on: true, mode: 'sstv' });
    const t = tx;
    t.timer = setTimeout(() => {
      if (tx === t && t.phase === 'wait') finish('Senden nicht bestätigt');
    }, CONFIRM_MS);
  }

  function begin() {
    const t = tx;
    t.phase = 'send';
    clearTimeout(t.timer);
    wakeLock().then((l) => { if (tx === t) t.lock = l; else if (l) l.release().catch(() => {}); });
    t.worker = new Worker('/static/sstv-tx-worker.js');
    t.worker.onmessage = (ev) => {
      if (tx !== t) return;
      const d = ev.data;
      if (d.type === 'block') {
        // Bei vollem Sendepuffer nichts verwerfen (Zeitachse!), nur kurz zurückhalten
        t.queue.push(d.buf);
        while (t.queue.length && F.sendPcm(t.queue[0])) t.queue.shift();
        if (t.queue.length > MAX_BACKLOG) { finish('Verbindung zu langsam – Sendung abgebrochen'); return; }
        $('sstv-tx-bar').style.width = (100 * d.sent / d.total).toFixed(1) + '%';
        $('sstv-tx-status').textContent = 'Sende ' + t.mode.name + ' · noch ' + fmt((d.total - d.sent) * 0.02);
      } else if (d.type === 'done') {
        if (t.queue.length) { flushRest(t); return; }
        finish('');
      }
    };
    t.worker.onerror = () => finish('Sendung abgebrochen (Fehler)');
    const buf = t.pcm.buffer;
    t.pcm = null;
    t.worker.postMessage({ cmd: 'start', pcm: buf }, [buf]);
  }

  // Letzte zurückgehaltene Blöcke nachschieben, dann beenden
  function flushRest(t, tries) {
    while (t.queue.length && F.sendPcm(t.queue[0])) t.queue.shift();
    if (tx !== t) return;
    if (!t.queue.length) { finish(''); return; }
    if ((tries || 0) >= 50) { finish('Verbindung zu langsam – Sendung abgebrochen'); return; }
    setTimeout(() => flushRest(t, (tries || 0) + 1), 20);
  }

  // Sendung beenden: reason leer = vollständig gesendet
  function finish(reason) {
    const t = tx;
    if (!t) return;
    tx = null;
    clearTimeout(t.timer);
    if (t.worker) { t.worker.postMessage({ cmd: 'stop' }); t.worker.terminate(); }
    if (t.lock) t.lock.release().catch(() => {});
    F.send({ cmd: 'ptt', on: false });
    setSending(false);
    if (!reason && S.addToGallery) {
      S.addToGallery({ rgba: t.rgba, width: t.mode.width, height: t.mode.height, mode: t.mode.id,
                       call: (F.state() || {}).callsign || '', ts: Date.now() / 1000, sent: true,
                       partial: false });
    }
    lastMsg = reason || ('Gesendet: ' + t.mode.name);
    update();
  }

  function onState(s) {
    if (tx) {
      const mine = !!(s.tx && s.tx.active && s.tx.owner_is_me);
      if (s.tg !== M.SSTV_TG) finish('TG gewechselt – Sendung abgebrochen');
      else if (tx.phase === 'wait' && mine) begin();
      else if (tx.phase === 'send' && !mine) finish('Sendung vom Dienst beendet');
    }
    update();
  }

  function setup() {
    const cb = $('sstv-callsign');
    cb.checked = lsGet(LS_CALL) !== '0';
    cb.addEventListener('change', () => { lsSet(LS_CALL, cb.checked ? '1' : '0'); renderPreview(); });
    const tf = $('sstv-text');
    tf.value = lsGet(LS_TEXT) || '';
    tf.addEventListener('input', () => { lsSet(LS_TEXT, tf.value); renderPreview(); });
    $('sstv-mode').addEventListener('change', () => { renderPreview(); update(); });
    $('sstv-pick').addEventListener('click', () => $('sstv-file').click());
    $('sstv-file').addEventListener('change', () => {
      const f = $('sstv-file').files && $('sstv-file').files[0];
      if (f) loadFile(f);
      $('sstv-file').value = '';
    });
    $('sstv-send').addEventListener('click', start);
    $('sstv-cancel').addEventListener('click', () => finish('Abgebrochen'));
    F.on('state', onState);
    F.on('notice', (n) => { if (tx && tx.phase === 'wait' && n.ptt_refused) finish(n.text || 'Abgelehnt'); });
    S.onLeave(() => { if (tx) finish('Abgebrochen'); });
    window.addEventListener('pagehide', () => { if (tx) finish('Abgebrochen'); });
    // Der Browser gibt den Wake Lock beim Verbergen frei: beim Zurückkehren neu holen
    document.addEventListener('visibilitychange', () => {
      const t = tx;
      if (!t || t.phase !== 'send' || document.visibilityState !== 'visible') return;
      wakeLock().then((l) => {
        if (tx === t) { if (t.lock) t.lock.release().catch(() => {}); t.lock = l; }
        else if (l) l.release().catch(() => {});
      });
    });
    S.updateTx = update;
    renderPreview();
    update();
  }

  setup();
})();

/* --- Galerie (IndexedDB, ohne sie nur für die Sitzung) ---------------------- */
(function () {
  const $ = (id) => document.getElementById(id);
  const S = window.FMNW_SSTV;
  if (!S) return;

  const DB = 'fmnw-sstv';
  const STORE = 'images';
  const MAX = 20;
  let db = null;            // IDBDatabase oder null
  let mem = [];             // Fallback und Anzeige-Cache: [{id, blob, ...}]
  let nextId = 1;
  const urls = new Map();   // id -> Object-URL
  let shown = null;         // Eintrag im Dialog

  function openDb() {
    return new Promise((resolve) => {
      try {
        const rq = indexedDB.open(DB, 1);
        rq.onupgradeneeded = () => rq.result.createObjectStore(STORE, { keyPath: 'id', autoIncrement: true });
        rq.onsuccess = () => resolve(rq.result);
        rq.onerror = () => resolve(null);
        rq.onblocked = () => resolve(null);
      } catch (e) { resolve(null); }
    });
  }

  function tx(mode, fn) {
    return new Promise((resolve) => {
      try {
        const t = db.transaction(STORE, mode);
        const r = fn(t.objectStore(STORE));
        t.oncomplete = () => resolve(r && r.result);
        t.onerror = t.onabort = () => resolve(undefined);
      } catch (e) { resolve(undefined); }
    });
  }

  async function load() {
    db = await openDb();
    if (!db) return;
    const all = await tx('readonly', (s) => s.getAll());
    if (Array.isArray(all)) mem = all.filter((e) => e && e.blob).sort((a, b) => b.ts - a.ts);
    render();
  }

  function toBlob(rgba, w, h) {
    return new Promise((resolve) => {
      const c = document.createElement('canvas');
      c.width = w; c.height = h;
      c.getContext('2d').putImageData(new ImageData(new Uint8ClampedArray(rgba), w, h), 0, 0);
      c.toBlob((b) => resolve(b), 'image/png');
    });
  }

  async function add(e) {
    const blob = await toBlob(e.rgba, e.width, e.height);
    if (!blob) return null;
    const rec = { blob: blob, width: e.width, height: e.height, mode: e.mode, call: e.call || '',
                  ts: e.ts, sent: !!e.sent, partial: !!e.partial };
    if (db) {
      const id = await tx('readwrite', (s) => s.add(rec));
      rec.id = id !== undefined ? id : 'm' + nextId++;
    } else {
      rec.id = 'm' + nextId++;
    }
    mem.unshift(rec);
    while (mem.length > MAX) {
      const old = mem.pop();
      if (db && typeof old.id === 'number') tx('readwrite', (s) => s.delete(old.id));
      const u = urls.get(old.id);
      if (u) { URL.revokeObjectURL(u); urls.delete(old.id); }
    }
    render();
    return rec;
  }

  function url(e) {
    if (!urls.has(e.id)) urls.set(e.id, URL.createObjectURL(e.blob));
    return urls.get(e.id);
  }

  function two(n) { return String(n).padStart(2, '0'); }
  function fileName(e) {
    const d = new Date(e.ts * 1000);
    const call = String(e.call || 'unbekannt').toUpperCase().replace(/[^A-Z0-9-]/g, '');
    return 'sstv_' + d.getFullYear() + '-' + two(d.getMonth() + 1) + '-' + two(d.getDate()) + '_'
      + two(d.getHours()) + two(d.getMinutes()) + two(d.getSeconds()) + '_' + (call || 'unbekannt')
      + '_' + e.mode + '.png';
  }

  function save(e) {
    const a = document.createElement('a');
    a.href = url(e);
    a.download = fileName(e);
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  function render() {
    const ul = $('sstv-gallery');
    ul.textContent = '';
    for (const e of mem) {
      const li = document.createElement('li');
      const img = document.createElement('img');
      img.src = url(e);
      img.alt = 'SSTV-Bild ' + (e.call || '');
      li.appendChild(img);
      const tag = e.sent ? 'gesendet' : e.partial ? 'unvollständig' : '';
      if (tag) {
        const t = document.createElement('span');
        t.className = 't-tag';
        t.textContent = tag;
        li.appendChild(t);
      }
      const d = new Date(e.ts * 1000);
      const meta = document.createElement('div');
      meta.className = 't-meta';
      meta.textContent = two(d.getHours()) + ':' + two(d.getMinutes()) + ' · ' + (e.call || '?');
      li.appendChild(meta);
      li.title = fileName(e);
      li.addEventListener('click', () => show(e));
      ul.appendChild(li);
    }
    $('sstv-gallery-empty').classList.toggle('hidden', mem.length > 0);
  }

  function show(e) {
    shown = e;
    const d = new Date(e.ts * 1000);
    $('sstv-dlg-title').textContent = (e.call || '?') + ' · ' + two(d.getHours()) + ':'
      + two(d.getMinutes()) + (e.sent ? ' · gesendet' : e.partial ? ' · unvollständig' : '');
    $('sstv-dlg-img').src = url(e);
    const dlg = $('sstv-dialog');
    if (typeof dlg.showModal === 'function') dlg.showModal();
  }

  $('sstv-dlg-close').addEventListener('click', () => $('sstv-dialog').close());
  $('sstv-dlg-save').addEventListener('click', () => { if (shown) save(shown); });
  $('sstv-dialog').addEventListener('click', (ev) => { if (ev.target === $('sstv-dialog')) $('sstv-dialog').close(); });

  S.addToGallery = (e) => add(e).catch(() => null);
  S.save = (rec) => { if (rec) save(rec); };
  render();
  load();
})();

/* --- Empfang ---------------------------------------------------------------- */
(function () {
  const $ = (id) => document.getElementById(id);
  const F = window.FMNW;
  const S = window.FMNW_SSTV;
  const M = window.FMNW_SSTV_MODES;
  const DEC = window.FMNW_SSTV_DEC;
  if (!F || !S || !M || !DEC) return;

  let call = '';          // Rufzeichen des laufenden Bildes
  let late = '';          // Statuszusatz bei spätem Einstieg
  let lastTalker = null;  // Sprecher auf 26599 beim letzten state
  let wasOnTg = false;
  let saved = null;       // zuletzt fertig empfangenes Bild (für „Speichern“)
  // Später Einstieg: Beginn der laufenden Sendung (performance.now()) aus talker.elapsed_s
  let talkCall = null;
  let talkStart = null;
  let imageInTalk = false; // schon ein Bild in diesem Durchgang: Lage des nächsten unbekannt
  const LS_MUTE = 'fmnw-sstv-mute';
  let muteOn = false;
  let unmuteTimer = null;
  const canvas = $('sstv-rx-canvas');
  const g = canvas.getContext('2d');

  function status(t) { $('sstv-rx-status').textContent = t; }

  function busy(on) {
    S.rxBusy = on;
    if (S.updateTx) S.updateTx();
  }

  // Zeile, deren Sync vor ageMs begann, aus der Zeit seit Sendebeginn (VIS + Zeilen).
  // null: kein Durchgang (kein Späteinstieg); NaN: Lage unbekannt (Decoder richtet am Ende aus)
  function lineAt(mode, ageMs) {
    if (!talkCall) return null;
    if (imageInTalk || talkStart === null) return NaN;
    const el = performance.now() - talkStart - ageMs;
    return (el - M.VIS_MS) / mode.lineMs;
  }

  // Nur SSTV-Töne stumm: solange der Decoder ein Signal sieht. Der Empfangspuffer
  // spielt noch nach, deshalb erst danach wieder laut.
  function updateMute() {
    const want = muteOn && dec.active;
    if (want) {
      clearTimeout(unmuteTimer);
      unmuteTimer = null;
      F.muteRx('sstv', true);
    } else if (unmuteTimer === null) {
      const s = F.state();
      const ms = (s && s.rx_buffer_ms ? s.rx_buffer_ms : 120) + 300;
      unmuteTimer = setTimeout(() => { unmuteTimer = null; if (!(muteOn && dec.active)) F.muteRx('sstv', false); }, ms);
    }
  }

  const dec = new DEC.Decoder({
    lineAt: lineAt,
    onStart(info) {
      const m = info.mode;
      imageInTalk = true;
      late = info.blind ? ' · Einstieg mitten im Bild' : info.y0 > 0 ? ' · ab Zeile ' + info.y0 : '';
      const s = F.state();
      call = s && s.talker && s.talker.call ? s.talker.call : '';
      canvas.width = m.width; canvas.height = m.height;
      g.fillStyle = '#000';
      g.fillRect(0, 0, m.width, m.height);
      $('sstv-rx-save').classList.add('hidden');
      busy(true);
      status('Empfang ' + m.name + ' · ' + (call || '?') + late + ' · 0 %');
      S.incomingHint(call);
    },
    onLine(y, row, progress) {
      g.putImageData(new ImageData(new Uint8ClampedArray(row), canvas.width, 1), 0, y);
      status('Empfang ' + dec.img.mode.name + ' · ' + (call || '?') + late + ' · ' + Math.round(progress * 100) + ' %');
    },
    onDone(r) {
      g.putImageData(new ImageData(new Uint8ClampedArray(r.rgba), r.width, r.height), 0, 0);
      busy(false);
      status((r.partial ? 'Unvollständig: ' : 'Empfangen: ') + r.mode.name + ' · ' + (call || '?'));
      saved = null;
      if (S.addToGallery) {
        S.addToGallery({ rgba: r.rgba, width: r.width, height: r.height, mode: r.mode.id, call: call,
                         ts: Date.now() / 1000, sent: false, partial: r.partial })
          .then((rec) => { saved = rec; $('sstv-rx-save').classList.toggle('hidden', !rec); });
      }
    },
    onUnknown(u) {
      if (S.rxBusy) return;
      const s = F.state();
      const who = s && s.talker && s.talker.call ? ' · ' + s.talker.call : '';
      status('Modus nicht unterstützt: ' + (u.name || 'unbekannt') + ' (VIS ' + u.vis + ')' + who);
    },
  });

  // Ende eines Durchgangs oder TG-Wechsel: Teilbild abschließen
  function close(reset) {
    if (S.rxBusy) {
      dec.finish();       // ruft ggf. onDone
      if (S.rxBusy) { busy(false); status('Warte auf Bild …'); }
    } else if (reset) {
      dec.reset();
    }
    updateMute();
  }

  F.on('audio', (pcm) => {
    const s = F.state();
    if (!s || s.tg !== M.SSTV_TG) return;
    if (s.tx && s.tx.active && s.tx.owner_is_me) return;   // eigene Sendung
    dec.push(pcm);
    updateMute();
  });

  F.on('state', (s) => {
    const on = s.tg === M.SSTV_TG;
    const talker = on && s.talker ? s.talker.call : null;
    if (wasOnTg && !on) close(true);
    else if (on && lastTalker && !talker) close(false);
    if (on && talker && S.rxBusy && !call) call = talker;
    const el = on && s.talker && typeof s.talker.elapsed_s === 'number' ? s.talker.elapsed_s : null;
    if (talker !== talkCall) {
      talkCall = talker;
      imageInTalk = false;
      talkStart = talker && el !== null ? performance.now() - el * 1000 : null;
    } else if (talker && talkStart === null && el !== null) {
      talkStart = performance.now() - el * 1000;
    }
    wasOnTg = on;
    lastTalker = talker;
  });

  $('sstv-rx-save').addEventListener('click', () => { if (saved && S.save) S.save(saved); });

  const mb = $('sstv-mute');
  try { muteOn = localStorage.getItem(LS_MUTE) === '1'; } catch (e) { muteOn = false; }
  mb.checked = muteOn;
  mb.addEventListener('change', () => {
    muteOn = mb.checked;
    try { localStorage.setItem(LS_MUTE, muteOn ? '1' : '0'); } catch (e) { /* egal */ }
    updateMute();
  });
})();

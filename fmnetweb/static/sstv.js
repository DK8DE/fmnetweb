/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – SSTV-Ansicht: Reiter, Sitzung auf dem Linux-PC (TG 26599 oder 265990), Empfang,
 * Galerie, Senden. Baut auf window.FMNW (app.js) und den sstv-*.js-Modulen auf. */
'use strict';
(function () {
  const $ = (id) => document.getElementById(id);
  const F = window.FMNW;
  const M = window.FMNW_SSTV_MODES;
  if (!F || !M) return;
  const TGS = M.SSTV_TGS;

  let viewOn = false;
  // Ansicht verlassen: laufende Sendung zuerst abbrechen (Senden-Teil setzt das)
  const leaveHooks = [];
  const enterHooks = [];

  function st() { return F.state(); }
  function tgsOf(s) { return s && s.sstv && Array.isArray(s.sstv.tgs) ? s.sstv.tgs : TGS; }
  // Liegt die tatsächliche TG des Geräts auf einer SSTV-TG? Sie entscheidet, was gesendet wird.
  function onSstvTg(s) { return !!s && tgsOf(s).indexOf(s.tg) >= 0; }
  function onTg() { return onSstvTg(st()); }
  // Angezeigte SSTV-TG: die echte TG, wenn sie SSTV-TG ist, sonst die gemerkte
  function activeTg(s) {
    if (!s) return TGS[0];
    if (tgsOf(s).indexOf(s.tg) >= 0) return s.tg;
    return s.sstv && s.sstv.tg ? s.sstv.tg : TGS[0];
  }
  function otherTg(s) { const a = activeTg(s); return tgsOf(s).find((t) => t !== a); }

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

  // SSTV-Knopf einfärben, solange jemand auf einer der SSTV-TGs sendet (nicht bei eigener Sendung)
  function activityOf(s) {
    const act = s && s.sstv && s.sstv.activity ? s.sstv.activity : null;
    if (act) return act;
    const o = {};
    if (s && s.sstv && s.sstv.busy) o[s.sstv.tg] = s.sstv.busy;
    return o;
  }
  function renderDot() {
    const s = st();
    const act = activityOf(s);
    const own = s && s.tx && s.tx.active;
    const list = [];
    if (s && s.state === 'verbunden' && !own) {
      for (const t of tgsOf(s)) if (act[t]) list.push('TG ' + t + ': ' + (act[t].call || 'unbekannt'));
    }
    const on = list.length > 0;
    $('sstv-dot').classList.toggle('hidden', !on);
    const tab = $('tab-sstv');
    tab.classList.toggle('sstv-rx', on);
    tab.title = on ? 'Betrieb auf ' + list.join(', ') : '';
    if (on) tab.setAttribute('aria-label', 'SSTV – Betrieb auf ' + list.join(', '));
    else tab.removeAttribute('aria-label');
  }

  function renderBanner() {
    const b = $('sstv-banner');
    const s = st();
    const wrong = viewOn && s && s.sstv && s.sstv.in_session && tgsOf(s).indexOf(s.tg) < 0;
    b.textContent = wrong ? 'TG gewechselt – SSTV nur auf TG ' + tgsOf(s).join(' oder ') : '';
    b.classList.toggle('hidden', !wrong);
  }

  // Umschaltung der SSTV-TG im Kopf der Empfangskarte und Hinweis auf die andere TG
  function renderTg() {
    const s = st();
    const a = activeTg(s);
    for (const t of TGS) {
      const b = $('sstv-tg-' + t);
      b.setAttribute('aria-pressed', t === a ? 'true' : 'false');
      b.disabled = !!(s && s.tx && s.tx.active) || !s || s.state !== 'verbunden';
    }
    const box = $('sstv-other');
    const o = otherTg(s);
    const act = activityOf(s);
    const who = s && s.state === 'verbunden' && o !== undefined ? act[o] : null;
    if (who && !(s.tx && s.tx.active)) {
      $('sstv-other-text').textContent = '📷 Auf TG ' + o + ' sendet ' + (who.call || 'unbekannt');
      $('sstv-other-go').textContent = 'Umschalten';
      $('sstv-other-go').dataset.tg = String(o);
      box.classList.remove('hidden');
    } else {
      box.classList.add('hidden');
    }
  }

  // Hinweis in der Funk-Ansicht, wenn ein Bild ankommt
  let hintText = '';
  // kind: Bildart im Text, Voreinstellung „SSTV-Bild“ (EasyPal: „EasyPal-Bild“)
  function incomingHint(call, kind) {
    if (viewOn) return;
    hintText = '📷 ' + (kind || 'SSTV-Bild') + ' von ' + (call || 'unbekannt') + ' kommt an – antippen zum Ansehen';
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
    for (const t of TGS) {
      $('sstv-tg-' + t).addEventListener('click', () => F.send({ cmd: 'sstv_tg', tg: t }));
    }
    $('sstv-other-go').addEventListener('click', () => {
      const t = parseInt($('sstv-other-go').dataset.tg, 10);
      if (t) F.send({ cmd: 'sstv_tg', tg: t });
    });
    F.on('state', renderBanner);
    F.on('state', renderDot);
    F.on('state', renderTg);
    renderTg();
  }

  setup();

  // Für die Teile Empfang/Senden in dieser Datei
  window.FMNW_SSTV = {
    get viewOn() { return viewOn; }, onTg: onTg, onSstvTg: onSstvTg, activeTg: activeTg, tgsOf: tgsOf,
    setView: setView,
    incomingHint: incomingHint, onLeave: (fn) => leaveHooks.push(fn),
    onEnter: (fn) => enterHooks.push(fn),
    rxBusy: false, addToGallery: null,
    adoptMode: null,   // Senden: Sendetyp eines empfangenen Bildes übernehmen (id, EasyPal-Profil)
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
  const CAM = window.FMNW_SSTV_CAM;
  const DTX = window.FMNW_DRM_TX;       // EasyPal: fitJpeg, fileName (drm/drm-tx.js)
  const DV = window.FMNW_SSTV_DRMTX;    // EasyPal: Profilfeld, Statuszeile, Sperrgrund (sstv-drm-tx.js)
  const LS_CAM = 'fmnw-sstv-cam';
  if (!F || !S || !M || !ENC || !IMG) return;
  const drmOk = !!(DTX && DV);

  const LS_CALL = 'fmnw-sstv-callsign';
  const LS_TEXT = 'fmnw-sstv-text';
  const LS_MODE = 'fmnw-sstv-mode';
  const LS_DRM = 'fmnw-sstv-drm';
  const LS_SHAPE = 'fmnw-drm-shape';   // Entwickleroption: OFDM-Formung (docs/EASYPAL-PRUEFUNG.md, OFDM-SHAPING)
  const GROUPS = ['Martin', 'Scottie', 'Robot', 'PD', 'Pasokon', 'MP', 'Schwarzweiß', 'Digital'];
  // EasyPal steht nur in der Moduswahl, nie in M.MODES (der analoge Decoder iteriert darüber)
  const EASYPAL = 'easypal';
  const DRM_FIELDS = { mode: 'sstv-drm-mode', qam: 'sstv-drm-qam', rs: 'sstv-drm-rs', size: 'sstv-drm-size',
                       target: 'sstv-drm-target' };
  const ENCODE_MS = 30000;  // EasyPal: Watchdog für das Kodieren im Worker (vor der Sendetaste)
  const FIT_MS = 300;       // Entprellung der JPEG-Anpassung nach Änderungen an Bild, Text oder Profil
  const MAX_EDGE = 1600;   // reicht für 320×256, spart Speicher am Handy
  const CONFIRM_MS = 2000;
  const MARGIN_S = 5;
  const MAX_BACKLOG = 10;   // Blöcke (200 ms), die bei vollem Puffer warten dürfen

  let source = null;     // {width, height, data} des gewählten Bildes (begrenzt)
  let tx = null;         // laufende Sendung
  let camMsg = '';       // Kamerafehler: hat Vorrang vor Sperrgrund und lastMsg
  let lastMsg = '';      // Ergebnis der letzten Sendung (bleibt stehen)
  let drmSet = drmOk ? DV.load(null) : null;   // EasyPal-Einstellungen {mode, qam, rs, size, target}
  let fit = null;        // EasyPal: Ergebnis von fitJpeg für die aktuelle Vorschau (null: läuft noch)
  let fitSeq = 0;        // verwirft Ergebnisse einer überholten Anpassung
  let fitTimer = null;

  function lsGet(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function lsSet(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* egal */ } }
  function fmt(sec) {
    sec = Math.max(0, Math.ceil(sec));
    return Math.floor(sec / 60) + ':' + String(sec % 60).padStart(2, '0');
  }
  function mode() { return M.MODES[$('sstv-mode').value] || M.MODES.martin1; }
  function isDrm() { return drmOk && $('sstv-mode').value === EASYPAL; }
  // Bildgröße der Vorschau: analoger Modus oder EasyPal-Größe
  function dims() { return isDrm() ? DV.SIZES[drmSet.size] : mode(); }

  // Moduswahl aus der Tabelle: je Familie eine Gruppe, darin nach Dauer sortiert
  function buildModes() {
    const sel = $('sstv-mode');
    sel.textContent = '';
    const fams = GROUPS.concat(Object.values(M.MODES).map((m) => m.family).filter((f) => GROUPS.indexOf(f) < 0));
    for (const fam of new Set(fams)) {
      if (fam === 'Digital') {
        if (!drmOk) continue;
        const og = document.createElement('optgroup');
        og.label = 'Digital';
        const o = document.createElement('option');
        o.value = EASYPAL;
        o.textContent = 'EasyPal';
        og.appendChild(o);
        sel.appendChild(og);
        continue;
      }
      const ms = Object.values(M.MODES).filter((m) => m.family === fam).sort((a, b) => a.durationS - b.durationS);
      if (!ms.length) continue;
      const og = document.createElement('optgroup');
      og.label = fam;
      for (const m of ms) {
        const o = document.createElement('option');
        o.value = m.id;
        o.textContent = m.name;
        og.appendChild(o);
      }
      sel.appendChild(og);
    }
    const saved = lsGet(LS_MODE);
    sel.value = saved && (M.MODES[saved] || (saved === EASYPAL && drmOk)) ? saved : 'martin1';
    if (!sel.value) sel.value = 'martin1';
  }

  // --- Bild laden und Vorschau ------------------------------------------------
  async function loadFile(file) {
    camClose();
    camMsg = '';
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
    renderPreview();   // ruft über scheduleFit auch update()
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
    const m = dims();
    $('sstv-drm-tx').classList.toggle('hidden', !isDrm());
    const c = $('sstv-tx-canvas');
    c.width = m.width; c.height = m.height;
    c.classList.toggle('sstv-pixel', m.width < 320);
    const g = c.getContext('2d', { willReadFrequently: true });
    g.fillStyle = '#000';
    g.fillRect(0, 0, m.width, m.height);
    if (source) {
      const px = IMG.fitImage(source, m.width, m.height);
      g.putImageData(new ImageData(px, m.width, m.height), 0, 0);
      drawCallsign(g, m.width, m.height);
      drawText(g, m.width, m.height);
    }
    scheduleFit();
  }

  // --- EasyPal: JPEG-Qualität passend zu Zieldauer und max. Sendezeit -------------
  function txMax() { const s = F.state(); return s && s.tx ? s.tx.max_s : undefined; }

  function jpegOf(c, q) {
    return new Promise((resolve, reject) => {
      c.toBlob((b) => {
        if (!b) { reject(new Error('toBlob')); return; }
        b.arrayBuffer().then((a) => resolve(new Uint8Array(a)), reject);
      }, 'image/jpeg', q);
    });
  }

  // Nach jeder Änderung von Bild, Text oder Profil (entprellt): fitJpeg über canvas.toBlob
  function scheduleFit() {
    fit = null;
    const seq = ++fitSeq;
    clearTimeout(fitTimer);
    fitTimer = null;
    if (isDrm() && source) fitTimer = setTimeout(() => runFit(seq), FIT_MS);
    update();
  }

  async function runFit(seq) {
    const max = txMax();
    const o = DV.fitOptions(drmSet, max, MARGIN_S);
    let r = null;
    try {
      r = await DTX.fitJpeg((q) => jpegOf($('sstv-tx-canvas'), q), o);
    } catch (e) { r = null; }
    if (seq !== fitSeq) return;
    fit = r ? { bytes: r.bytes, quality: r.quality, durationS: r.durationS, tooLong: r.tooLong,
                targetS: o.targetS, maxS: o.maxS, txMax: max } : { error: true };
    update();
  }

  function readDrmFields() {
    const o = {};
    for (const k of Object.keys(DRM_FIELDS)) o[k] = $(DRM_FIELDS[k]).value;
    drmSet = DV.load(JSON.stringify(o));
    lsSet(LS_DRM, DV.dump(drmSet));
    lastMsg = '';
    renderPreview();   // Größe kann sich geändert haben; startet die Anpassung neu
  }

  // Empfangenes Bild: gleichen Sendetyp einstellen (analog: Modus; EasyPal: dazu
  // Modus A/B/E und QAM aus dem FAC). Nicht während einer Sendung.
  S.adoptMode = (id, prof) => {
    if (tx) return;
    const sel = $('sstv-mode');
    let changed = false;
    if (id === EASYPAL) {
      if (!drmOk) return;
      if (sel.value !== EASYPAL) { sel.value = EASYPAL; changed = true; }
      if (prof) {
        const want = { mode: String(prof.mode), qam: String(prof.qam) };
        for (const k of Object.keys(want)) {
          const el = $(DRM_FIELDS[k]);
          if (el.value !== want[k] && Array.from(el.options).some((o) => o.value === want[k])) {
            el.value = want[k];
            changed = true;
          }
        }
        if (changed) { lsSet(LS_MODE, EASYPAL); readDrmFields(); return; }
      }
    } else {
      const o = Array.from(sel.options).find((x) => x.value === id);
      if (!o || o.disabled || sel.value === id) return;
      sel.value = id;
      changed = true;
    }
    if (!changed) return;
    lsSet(LS_MODE, sel.value);
    renderPreview();
  };

  function setupDrm() {
    if (!drmOk) return;
    drmSet = DV.load(lsGet(LS_DRM));
    for (const k of Object.keys(DRM_FIELDS)) {
      const el = $(DRM_FIELDS[k]);
      el.value = String(drmSet[k]);
      el.addEventListener('change', readDrmFields);
    }
  }

  // JPEG wie gesendet für die Galerie (null: nicht lesbar, dann die Vorschau)
  async function jpegRgba(bytes, w, h) {
    try {
      const bmp = await createImageBitmap(new Blob([bytes], { type: 'image/jpeg' }));
      const c = document.createElement('canvas');
      c.width = w; c.height = h;
      const g = c.getContext('2d');
      g.drawImage(bmp, 0, 0, w, h);
      bmp.close();
      return g.getImageData(0, 0, w, h).data;
    } catch (e) { return null; }
  }

  function framePixels() {
    const m = dims();
    return $('sstv-tx-canvas').getContext('2d', { willReadFrequently: true }).getImageData(0, 0, m.width, m.height).data;
  }

  // --- Sperren -----------------------------------------------------------------
  function blockReason() {
    const s = F.state();
    if (!s || s.state !== 'verbunden') return 'Nicht verbunden';
    if (!s.sstv || S.tgsOf(s).indexOf(s.tg) < 0) return 'SSTV nur auf TG ' + M.SSTV_TGS.join(' oder ');
    if (s.talker) return 'Gerade spricht ' + (s.talker.call || '?');
    if (S.rxBusy) return 'Empfang läuft';
    if (s.tx && s.tx.active) {
      return s.tx.owner_is_me ? 'Erst die Sprechtaste loslassen' : 'Es sendet bereits ein anderes Gerät';
    }
    if (!source) return 'Erst ein Bild wählen';
    if (isDrm()) {
      if (!fit) return 'EasyPal: Bildgröße wird berechnet …';
      if (fit.error) return 'Bild konnte nicht kodiert werden';
      return DV.problem(fit, fit.targetS, fit.maxS);   // tooLong: Sendezeit bzw. Zieldauer zu kurz
    }
    const m = mode();
    if (s.tx && s.tx.max_s < m.durationS + MARGIN_S) return 'Max. Sendezeit zu kurz für ' + m.name;
    return '';
  }

  function updateModes() {
    const s = F.state();
    const max = s && s.tx ? s.tx.max_s : 600;
    for (const o of $('sstv-mode').options) {
      const m = M.MODES[o.value];
      if (!m) continue;   // EasyPal: Dauer hängt vom Bild ab (Statuszeile)
      const len = m.durationS < 60 ? Math.round(m.durationS) + ' s' : fmt(m.durationS);
      const short = max < m.durationS + MARGIN_S;
      o.disabled = short;
      o.textContent = m.name + ' (' + len + ')' + (short ? ' (max. Sendezeit zu kurz)' : '');
    }
  }

  // Zieldauer über max_s − Reserve: wählbar, aber auf die Grenze begrenzt (Text zeigt es)
  function updateTargets() {
    if (!drmOk) return;
    const max = txMax();
    const lim = typeof max === 'number' ? max - MARGIN_S : Infinity;
    for (const o of $('sstv-drm-target').options) o.textContent = DV.targetLabel(Number(o.value), lim);
  }

  function update() {
    updateModes();
    updateTargets();
    if (tx) return;
    // max. Sendezeit geändert: neu anpassen
    if (isDrm() && fit && !fit.error && fit.txMax !== txMax()) { scheduleFit(); return; }
    const why = blockReason();
    $('sstv-send').disabled = !!why;
    let text = camMsg || why || lastMsg;
    if (isDrm() && fit && !fit.error && !camMsg) {
      // Vorschau: Dauer und Dateigröße, auch beim Sperrgrund „zu lang“
      if (!why) text = lastMsg || DV.status(drmSet, fit);
      else if (fit.tooLong) text = why + ' (' + DV.summary(drmSet, fit) + ')';
    }
    const el = $('sstv-tx-status');
    el.textContent = text;
    el.classList.toggle('sstv-wrap', isDrm());
  }

  // --- Sendung -------------------------------------------------------------------
  function setSending(on) {
    $('sstv-send').classList.toggle('hidden', on);
    $('sstv-cancel').classList.toggle('hidden', !on);
    $('sstv-tx-progress').classList.toggle('hidden', !on);
    $('sstv-pick').disabled = on;
    $('sstv-cam').disabled = on || camPending;
    $('sstv-mode').disabled = on;
    $('sstv-callsign').disabled = on;
    $('sstv-text').disabled = on;
    for (const id of Object.values(DRM_FIELDS)) $(id).disabled = on;
    if (!on) $('sstv-tx-bar').style.width = '0';
    if (window.FMNW) window.FMNW.sstvTx = !!on;
  }

  async function wakeLock() {
    try {
      if (navigator.wakeLock) return await navigator.wakeLock.request('screen');
    } catch (e) { /* egal */ }
    return null;
  }

  function start() {
    if (tx || blockReason()) { update(); return; }
    camClose();
    camMsg = '';
    if (isDrm()) { startDrm(); return; }
    const m = mode();
    const s0 = F.state();
    const rgba = framePixels();
    let pcm;
    try {
      pcm = ENC.encode(m.id, rgba);
    } catch (e) {
      F.notice('Bild konnte nicht kodiert werden');
      return;
    }
    tx = { tg: s0.tg, mode: m, rgba: new Uint8ClampedArray(rgba), pcm: pcm, worker: null, phase: 'wait',
           queue: [], timer: null, lock: null };
    setSending(true);
    requestPtt(tx);
  }

  // Sendetaste anfordern; ohne Bestätigung binnen CONFIRM_MS abbrechen
  function requestPtt(t) {
    t.phase = 'wait';
    $('sstv-tx-status').textContent = 'Warte auf Freigabe …';
    F.send({ cmd: 'ptt', on: true, mode: 'sstv' });
    t.timer = setTimeout(() => {
      if (tx === t && t.phase === 'wait') finish('Senden nicht bestätigt');
    }, CONFIRM_MS);
  }

  // EasyPal: zuerst im Worker kodieren (die Oberfläche bleibt bedienbar), dann Sendetaste, dann 'go'.
  // Der Dienst beendet eine Sendung nach 1 s ohne Ton (txguard.py); das Kodieren kann länger dauern.
  function startDrm() {
    const s0 = F.state();
    const d = dims();
    const set = drmSet;
    tx = { tg: s0.tg, mode: { id: EASYPAL, name: 'EasyPal', width: d.width, height: d.height }, drm: true,
           label: DV.label(set), rgba: new Uint8ClampedArray(framePixels()), jpeg: fit.bytes, pcm: null,
           worker: null, phase: 'encode', queue: [], timer: null, lock: null };
    const t = tx;
    setSending(true);
    $('sstv-tx-status').textContent = 'Kodiere EasyPal (' + t.label + ') …';
    try {
      t.worker = new Worker('/static/sstv-tx-worker.js');
    } catch (e) {
      finish('Bild konnte nicht kodiert werden');
      return;
    }
    attachWorker(t);
    t.timer = setTimeout(() => {
      if (tx !== t || t.phase !== 'encode') return;
      F.notice('EasyPal-Kodierung hängt – abgebrochen');
      finish('EasyPal-Kodierung hängt – abgebrochen');   // Phase encode: keine Sendetaste
    }, ENCODE_MS);
    const file = fit.bytes.slice().buffer;
    t.worker.postMessage({ cmd: 'drm', file: file, name: DTX.fileName(s0.callsign, new Date()),
                           profile: DV.profile(set), rs: set.rs, callsign: s0.callsign || '',
                           shapeFrac: DV.shapeFrac(lsGet(LS_SHAPE)), hold: true }, [file]);
  }

  function begin() {
    const t = tx;
    t.phase = 'send';
    clearTimeout(t.timer);
    wakeLock().then((l) => { if (tx === t) t.lock = l; else if (l) l.release().catch(() => {}); });
    if (t.drm) { t.worker.postMessage({ cmd: 'go' }); return; }
    t.worker = new Worker('/static/sstv-tx-worker.js');
    attachWorker(t);
    const buf = t.pcm.buffer;
    t.pcm = null;
    t.worker.postMessage({ cmd: 'start', pcm: buf }, [buf]);
  }

  function attachWorker(t) {
    t.worker.onmessage = (ev) => {
      if (tx !== t) return;
      const d = ev.data;
      if (d.type === 'encoded') {
        if (t.phase !== 'encode') return;
        clearTimeout(t.timer);
        const why = blockReason();   // beim Kodieren kann z. B. jemand zu sprechen begonnen haben
        if (why) { finish(why); return; }
        const late = DV.txCheck(d.durationS, txMax(), MARGIN_S);   // tatsächliche Dauer gegen max_s − Reserve
        if (late) { F.notice(late); finish(late); return; }
        requestPtt(t);
      } else if (d.type === 'error') {
        finish('Bild konnte nicht kodiert werden');
      } else if (d.type === 'block') {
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
    t.worker.onerror = () => { if (tx === t) finish('Sendung abgebrochen (Fehler)'); };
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
    if (t.phase !== 'encode') F.send({ cmd: 'ptt', on: false });   // beim Kodieren war die Taste noch nicht angefordert
    setSending(false);
    if (!reason && S.addToGallery) {
      const e = { rgba: t.rgba, width: t.mode.width, height: t.mode.height, mode: t.mode.id,
                  call: (F.state() || {}).callsign || '', ts: Date.now() / 1000, sent: true, tg: t.tg, partial: false };
      if (t.drm) jpegRgba(t.jpeg, e.width, e.height).then((px) => { if (px) e.rgba = px; S.addToGallery(e); });
      else S.addToGallery(e);
    }
    lastMsg = reason || ('Gesendet: ' + t.mode.name + (t.drm ? ' (' + t.label + ')' : ''));
    update();
  }

  function onState(s) {
    if (tx) {
      const mine = !!(s.tx && s.tx.active && s.tx.owner_is_me);
      if (s.tg !== tx.tg) finish('TG gewechselt – Sendung abgebrochen');
      else if (tx.phase === 'wait' && mine) begin();
      else if (tx.phase === 'send' && !mine) finish('Sendung vom Dienst beendet');
    }
    update();
  }

  // --- Kamera ------------------------------------------------------------------
  let camOn = false;
  let camPending = false;   // open() läuft (Freigabe-Dialog): keine zweite Öffnung
  function setCamPending(on) {
    camPending = on;
    $('sstv-cam').disabled = on || !!tx;
    $('sstv-cam-dev').disabled = on;
    $('sstv-cam-shot').disabled = on;
  }
  let camSeq = 0;   // verwirft späte Antworten von open(), wenn inzwischen geschlossen wurde
  function camClose() {
    camSeq++;
    camOn = false;
    setCamPending(false);
    if (CAM) CAM.close();
    $('sstv-cam-video').classList.add('hidden');
    $('sstv-cam-bar').classList.add('hidden');
    $('sstv-tx-canvas').classList.remove('hidden');
  }
  function camError(e) {
    camClose();
    const n = e && e.name;
    camMsg = n === 'NotAllowedError' ? 'Kamera nicht freigegeben'
      : n === 'NotFoundError' ? 'Keine Kamera gefunden' : 'Kamera nicht verfügbar';
    update();
  }
  async function camOpen(deviceId) {
    if (camPending) return;
    const seq = ++camSeq;
    camMsg = '';
    setCamPending(true);
    const v = $('sstv-cam-video');
    try {
      const r = await CAM.open(v, deviceId);
      if (seq !== camSeq) { CAM.close(); return; }   // inzwischen abgebrochen
      camOn = true;
      setCamPending(false);
      lastMsg = '';
      v.classList.remove('hidden');
      $('sstv-tx-canvas').classList.add('hidden');
      $('sstv-cam-bar').classList.remove('hidden');
      const sel = $('sstv-cam-dev');
      sel.textContent = '';
      r.devices.forEach((d, i) => {
        const o = document.createElement('option');
        o.value = d.deviceId;
        o.textContent = d.label || ('Kamera ' + (i + 1));
        sel.appendChild(o);
      });
      const cur = v.srcObject && v.srcObject.getVideoTracks()[0];
      const curId = cur && cur.getSettings ? cur.getSettings().deviceId : '';
      if (curId) sel.value = curId;
      sel.classList.toggle('hidden', r.devices.length < 2);
      update();
    } catch (e) {
      if (seq === camSeq) camError(e);
    }
  }
  function camShot() {
    try {
      source = CAM.capture($('sstv-cam-video'), MAX_EDGE);
      lastMsg = '';
      camMsg = '';
    } catch (e) {
      camError(e);
      return;
    }
    camClose();
    renderPreview();   // ruft über scheduleFit auch update()
  }
  function setupCamera() {
    const btn = $('sstv-cam');
    if (!CAM || !(navigator.mediaDevices && navigator.mediaDevices.getUserMedia)) return;
    btn.classList.remove('hidden');
    btn.addEventListener('click', () => { if (!tx && !camOn && !camPending) camOpen(lsGet(LS_CAM) || undefined); });
    $('sstv-cam-shot').addEventListener('click', camShot);
    $('sstv-cam-stop').addEventListener('click', camClose);
    $('sstv-cam-dev').addEventListener('change', () => {
      lsSet(LS_CAM, $('sstv-cam-dev').value);
      camOpen($('sstv-cam-dev').value);
    });
    S.onLeave(camClose);
    window.addEventListener('pagehide', camClose);
    document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'hidden') camClose(); });
  }

  function setup() {
    setupCamera();
    const cb = $('sstv-callsign');
    cb.checked = lsGet(LS_CALL) !== '0';
    cb.addEventListener('change', () => { lsSet(LS_CALL, cb.checked ? '1' : '0'); renderPreview(); });
    const tf = $('sstv-text');
    tf.value = lsGet(LS_TEXT) || '';
    tf.addEventListener('input', () => { lsSet(LS_TEXT, tf.value); renderPreview(); });
    buildModes();
    setupDrm();
    $('sstv-mode').addEventListener('change', () => {
      lsSet(LS_MODE, $('sstv-mode').value);
      renderPreview();   // ruft über scheduleFit auch update()
    });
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
    renderPreview();   // ruft über scheduleFit auch update()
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
  let mem = [];             // Anzeige: Bilder vom Linux-PC, sonst lokale Sitzung
  let nextId = 1;
  const urls = new Map();   // id -> Object-URL
  let shown = null;         // Eintrag im Dialog
  let shownIdx = -1;
  let fromPi = false;
  const GALLERY_SHOW = 10;
  const GALLERY_MIN = 128;
  const STRIP_PRELOAD = 10;
  let stripScrollRaf = 0;
  let stripShown = -1;
  let zoomed = false;
  let panX = 0;
  let panY = 0;
  let ptr = null;           // laufende Zeigeraktion in der Großansicht
  let fadeSeq = 0;          // laufender Bildwechsel mit Überblendung
  let stripPtr = null;      // Mauszug auf der Vorschaüleiste
  let stripMoved = false;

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

  async function loadLocal() {
    db = await openDb();
    if (!db) return;
    const all = await tx('readonly', (s) => s.getAll());
    if (Array.isArray(all)) mem = all.filter((e) => e && e.blob).sort((a, b) => b.ts - a.ts);
  }

  // Bilder aus der früheren Galerie dieses Browsers einmalig zum Gerät kopieren.
  // Die Originale bleiben im Browser liegen; bei einem Fehler geht es beim
  // nächsten Öffnen mit dem ersten noch fehlenden Bild weiter.
  const MOVED = 'fmnw-gallery-moved';
  async function moveOld() {
    let done;
    try {
      done = localStorage.getItem(MOVED);
      if (done === 'all') return;
    } catch (e) { return; }
    db = db || await openDb();
    if (!db) return;
    const all = await tx('readonly', (s) => s.getAll());
    if (!Array.isArray(all)) return;
    const last = Number(done) || 0;
    const old = all.filter((e) => e && e.blob && Number(e.id) > last).sort((a, b) => a.id - b.id);
    try {
      for (const e of old) {
        await upload(e.blob, e, e.ts);
        localStorage.setItem(MOVED, String(e.id));
      }
      localStorage.setItem(MOVED, 'all');
    } catch (e) { /* später erneut */ }
    if (old.length) await load();
  }

  async function load() {
    const keepId = shown && shown.id;
    try {
      const r = await fetch('/api/sstv-images', { cache: 'no-store' });
      if (r.ok) {
        const data = await r.json();
        if (data && Array.isArray(data.images)) {
          fromPi = true;
          mem = data.images;
          render();
          refreshDialog(keepId);
          return;
        }
      }
    } catch (e) { /* Linux-PC nicht erreichbar: lokale Galerie */ }
    fromPi = false;
    await loadLocal();
    render();
    refreshDialog(keepId);
  }

  function bgOn() {
    const s = window.FMNW && window.FMNW.state && window.FMNW.state();
    return !!(s && s.sstv && s.sstv.bg && s.sstv.bg.on);
  }

  async function upload(blob, e, ts) {
    const q = new URLSearchParams({
      call: e.call || '', mode: e.mode || 'sstv', tg: String(e.tg || 26599),
      partial: e.partial ? '1' : '0', sent: e.sent ? '1' : '0',
    });
    if (ts) q.set('ts', String(ts));
    const r = await fetch('/api/sstv-images?' + q.toString(), {
      method: 'POST', body: blob, headers: { 'Content-Type': blob.type || 'image/png' },
    });
    if (!r.ok) throw new Error('upload');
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
                  ts: e.ts, sent: !!e.sent, partial: !!e.partial, tg: e.tg || 26599 };
    // Empfangene Bilder speichert der Hintergrundempfang selbst, sonst doppelt.
    if (!bgOn() || rec.sent) {
      try { await upload(blob, rec); await load(); return mem[0] || rec; } catch (err) { /* lokal weiter */ }
    } else {
      await load();
      return mem[0] || rec;
    }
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
    if (e.blob) {
      if (!urls.has(e.id)) urls.set(e.id, URL.createObjectURL(e.blob));
      return urls.get(e.id);
    }
    return '/api/sstv-images/' + encodeURIComponent(e.id);
  }

  function two(n) { return String(n).padStart(2, '0'); }
  function tgOf(e) { return e.tg || 26599; }   // alte Einträge ohne TG: 26599
  function fileName(e) {
    const d = new Date(e.ts * 1000);
    const call = String(e.call || 'unbekannt').toUpperCase().replace(/[^A-Z0-9-]/g, '');
    return 'sstv-' + (call || 'unbekannt') + '-' + e.mode + '-tg' + tgOf(e) + '-'
      + d.getFullYear() + two(d.getMonth() + 1) + two(d.getDate()) + '-'
      + two(d.getHours()) + two(d.getMinutes()) + two(d.getSeconds()) + '.png';
  }

  function save(e) {
    const a = document.createElement('a');
    a.href = url(e);
    a.download = fileName(e);
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  function galleryLimit() {
    const wide = window.matchMedia && window.matchMedia('(min-width: 760px)').matches;
    const ul = $('sstv-gallery');
    if (!wide || !ul) {
      ul && ul.style.removeProperty('--gal-cols');
      return GALLERY_SHOW;
    }
    const gap = 6;
    const w = ul.clientWidth;
    const cols = w > 0 ? Math.max(1, Math.floor((w + gap) / (GALLERY_MIN + gap))) : GALLERY_SHOW;
    ul.style.setProperty('--gal-cols', String(cols));
    return Math.min(MAX, cols);
  }

  function render() {
    const ul = $('sstv-gallery');
    ul.textContent = '';
    for (const e of mem.slice(0, galleryLimit())) {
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
      meta.textContent = two(d.getHours()) + ':' + two(d.getMinutes()) + ' · ' + (e.call || '?')
        + (tgOf(e) !== 26599 ? ' · TG ' + tgOf(e) : '');
      li.appendChild(meta);
      li.title = fileName(e);
      li.addEventListener('click', () => show(e));
      ul.appendChild(li);
    }
    $('sstv-gallery-empty').classList.toggle('hidden', mem.length > 0);
  }

  function dlg() { return $('sstv-dialog'); }
  function imgEl() { return $('sstv-dlg-img'); }
  function viewEl() { return $('sstv-dlg-view'); }

  function canZoom() {
    const img = imgEl();
    const view = viewEl();
    if (!img || !view || !img.naturalWidth) return false;
    return img.naturalWidth > img.clientWidth + 1 || img.naturalHeight > img.clientHeight + 1;
  }

  function clampPan() {
    const img = imgEl();
    const view = viewEl();
    const maxX = Math.max(0, (img.naturalWidth - view.clientWidth) / 2);
    const maxY = Math.max(0, (img.naturalHeight - view.clientHeight) / 2);
    panX = Math.max(-maxX, Math.min(maxX, panX));
    panY = Math.max(-maxY, Math.min(maxY, panY));
  }

  function applyZoom() {
    const img = imgEl();
    const box = dlg();
    box.classList.toggle('zoomed', zoomed);
    box.classList.toggle('can-zoom', canZoom());
    if (zoomed) {
      img.style.width = img.naturalWidth + 'px';
      img.style.height = img.naturalHeight + 'px';
      clampPan();
      img.style.transform = 'translate(' + panX + 'px,' + panY + 'px)';
    } else {
      panX = 0;
      panY = 0;
      img.style.width = '';
      img.style.height = '';
      img.style.transform = '';
    }
  }

  function resetZoom() {
    zoomed = false;
    panX = 0;
    panY = 0;
    applyZoom();
  }

  function updateNav() {
    $('sstv-dlg-prev').disabled = shownIdx <= 0;
    $('sstv-dlg-next').disabled = shownIdx < 0 || shownIdx >= mem.length - 1;
  }

  function revealStrip() {
    const box = $('sstv-dlg-strip');
    const cur = box.children[shownIdx];
    if (!cur) return;
    const left = cur.offsetLeft;
    const right = left + cur.offsetWidth;
    const pad = 6;
    if (left < box.scrollLeft + pad) box.scrollLeft = Math.max(0, left - pad);
    else if (right > box.scrollLeft + box.clientWidth - pad) box.scrollLeft = right - box.clientWidth + pad;
  }

  function stripKeep() {
    const keep = new Set();
    if (shownIdx >= 0 && mem.length) {
      let start = Math.max(0, shownIdx - Math.floor(STRIP_PRELOAD / 2));
      let end = Math.min(mem.length, start + STRIP_PRELOAD);
      start = Math.max(0, end - STRIP_PRELOAD);
      for (let i = start; i < end; i++) keep.add(i);
    }
    const box = $('sstv-dlg-strip');
    const left = box.scrollLeft;
    const right = left + box.clientWidth;
    [...box.children].forEach((b, i) => {
      const bLeft = b.offsetLeft;
      const bRight = bLeft + b.offsetWidth;
      if (bRight >= left - 48 && bLeft <= right + 48) keep.add(i);
    });
    return keep;
  }

  function syncStripImages() {
    const box = $('sstv-dlg-strip');
    const keep = stripKeep();
    [...box.children].forEach((b, i) => {
      const img = b.querySelector('img');
      const e = mem[i];
      if (!img || !e) return;
      if (keep.has(i)) {
        const src = url(e);
        if (img.getAttribute('src') !== src) img.src = src;
      } else if (img.getAttribute('src')) {
        img.removeAttribute('src');
      }
    });
  }

  function renderStrip() {
    const box = $('sstv-dlg-strip');
    const ids = mem.map((e) => e.id).join(',');
    const rebuilt = box.dataset.ids !== ids;
    if (rebuilt) {
      box.textContent = '';
      box.dataset.ids = ids;
      mem.forEach((e, i) => {
        const b = document.createElement('button');
        b.type = 'button';
        b.setAttribute('role', 'listitem');
        const img = document.createElement('img');
        img.alt = (e.call || '?') + ' · ' + (e.mode || '');
        b.appendChild(img);
        b.addEventListener('click', () => showAt(i, true));
        box.appendChild(b);
      });
    }
    [...box.children].forEach((b, i) => b.classList.toggle('cur', i === shownIdx));
    const moved = shownIdx !== stripShown;
    stripShown = shownIdx;
    syncStripImages();
    if (rebuilt || moved) {
      requestAnimationFrame(() => {
        revealStrip();
        syncStripImages();
      });
    }
  }

  function fillTitle(e) {
    const d = new Date(e.ts * 1000);
    $('sstv-dlg-title').textContent = (e.call || '?') + ' · ' + two(d.getHours()) + ':'
      + two(d.getMinutes()) + ' · TG ' + tgOf(e)
      + (e.sent ? ' · gesendet' : e.partial ? ' · unvollständig' : '');
  }

  function reduceMotion() {
    return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  }

  function paintAt(i) {
    shownIdx = i;
    shown = mem[i];
    fillTitle(shown);
    const img = imgEl();
    img.classList.toggle('sstv-pixel', (shown.width || img.naturalWidth) < 320);
    resetZoom();
    renderStrip();
    updateNav();
    const box = dlg();
    if (!box.open && typeof box.showModal === 'function') box.showModal();
    const src = url(shown);
    if (img.getAttribute('src') !== src) img.src = src;
    else applyZoom();
    requestAnimationFrame(applyZoom);
  }

  function showAt(i, fade) {
    if (i < 0 || i >= mem.length) return;
    const box = dlg();
    const img = imgEl();
    const changed = box.open && shownIdx >= 0 && i !== shownIdx;
    if (!(fade && changed) || reduceMotion()) {
      fadeSeq++;
      img.classList.remove('sstv-fade');
      paintAt(i);
      return;
    }
    const seq = ++fadeSeq;
    img.classList.add('sstv-fade');
    setTimeout(() => {
      if (seq !== fadeSeq) return;
      paintAt(i);
      const done = () => { if (seq === fadeSeq) img.classList.remove('sstv-fade'); };
      if (img.complete) requestAnimationFrame(done);
      else img.addEventListener('load', done, { once: true });
      setTimeout(done, 280);
    }, 180);
  }

  function show(e) {
    const i = mem.findIndex((x) => x.id === e.id);
    showAt(i >= 0 ? i : 0);
  }

  function refreshDialog(keepId) {
    const box = dlg();
    if (!box.open) return;
    if (!keepId) return;
    const i = mem.findIndex((e) => e.id === keepId);
    if (i < 0) {
      box.close();
      shown = null;
      shownIdx = -1;
      return;
    }
    shownIdx = i;
    shown = mem[i];
    fillTitle(shown);
    renderStrip();
    updateNav();
  }

  function step(dir, fade) {
    if (zoomed) return;
    showAt(shownIdx + dir, fade);
  }

  $('sstv-dlg-close').addEventListener('click', () => dlg().close());
  $('sstv-dlg-save').addEventListener('click', () => { if (shown) save(shown); });
  $('sstv-dlg-prev').addEventListener('click', (ev) => { ev.stopPropagation(); step(-1, true); });
  $('sstv-dlg-next').addEventListener('click', (ev) => { ev.stopPropagation(); step(1, true); });
  $('sstv-dlg-delete').addEventListener('click', async () => {
    if (!shown) return;
    if (!window.confirm('Bild löschen?')) return;
    const id = shown.id;
    const idx = shownIdx;
    if (fromPi && typeof id === 'string') {
      try {
        await fetch('/api/sstv-images/delete', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ id: id }),
        });
      } catch (e) { /* Liste danach neu laden */ }
      shown = null;
      await load();
    } else {
      mem = mem.filter((e) => e.id !== id);
      if (db && typeof id === 'number') tx('readwrite', (s) => s.delete(id));
      shown = null;
      render();
    }
    if (!mem.length) {
      dlg().close();
      shownIdx = -1;
      return;
    }
    showAt(Math.min(idx, mem.length - 1));
  });
  dlg().addEventListener('click', (ev) => { if (ev.target === dlg()) dlg().close(); });
  dlg().addEventListener('close', () => {
    resetZoom();
    ptr = null;
    fadeSeq++;
    imgEl().classList.remove('sstv-fade');
    const strip = $('sstv-dlg-strip');
    strip.textContent = '';
    delete strip.dataset.ids;
    stripShown = -1;
  });
  dlg().addEventListener('keydown', (ev) => {
    if (ev.key === 'ArrowLeft') { ev.preventDefault(); step(-1, true); }
    else if (ev.key === 'ArrowRight') { ev.preventDefault(); step(1, true); }
  });
  imgEl().addEventListener('load', () => { applyZoom(); });

  viewEl().addEventListener('pointerdown', (ev) => {
    if (ev.button !== undefined && ev.button !== 0) return;
    ptr = { id: ev.pointerId, x: ev.clientX, y: ev.clientY, panX: panX, panY: panY, moved: false };
    viewEl().setPointerCapture(ev.pointerId);
    if (zoomed) viewEl().classList.add('panning');
  });
  viewEl().addEventListener('pointermove', (ev) => {
    if (!ptr || ptr.id !== ev.pointerId) return;
    const dx = ev.clientX - ptr.x;
    const dy = ev.clientY - ptr.y;
    if (Math.abs(dx) > 6 || Math.abs(dy) > 6) ptr.moved = true;
    if (!zoomed) return;
    panX = ptr.panX + dx;
    panY = ptr.panY + dy;
    clampPan();
    imgEl().style.transform = 'translate(' + panX + 'px,' + panY + 'px)';
  });
  function endPtr(ev) {
    if (!ptr || ptr.id !== ev.pointerId) return;
    const dx = ev.clientX - ptr.x;
    const dy = ev.clientY - ptr.y;
    const moved = ptr.moved;
    ptr = null;
    viewEl().classList.remove('panning');
    if (zoomed) {
      if (!moved) resetZoom();
      return;
    }
    if (moved && Math.abs(dx) >= 40 && Math.abs(dx) > Math.abs(dy)) {
      step(dx < 0 ? 1 : -1, true);
      return;
    }
    if (!moved && canZoom()) {
      zoomed = true;
      panX = 0;
      panY = 0;
      applyZoom();
    }
  }
  viewEl().addEventListener('pointerup', endPtr);
  viewEl().addEventListener('pointercancel', () => { ptr = null; viewEl().classList.remove('panning'); });

  const stripEl = $('sstv-dlg-strip');
  stripEl.addEventListener('pointerdown', (ev) => {
    if (ev.button !== undefined && ev.button !== 0) return;
    stripMoved = false;
    stripPtr = {
      id: ev.pointerId, x: ev.clientX, left: stripEl.scrollLeft,
      mouse: ev.pointerType === 'mouse',
    };
    // Zeigerfang erst beim Ziehen, sonst erreicht der Klick das Bild nicht
  });
  stripEl.addEventListener('pointermove', (ev) => {
    if (!stripPtr || stripPtr.id !== ev.pointerId) return;
    const dx = ev.clientX - stripPtr.x;
    if (Math.abs(dx) > 6) {
      if (!stripMoved && stripPtr.mouse) {
        try { stripEl.setPointerCapture(ev.pointerId); } catch (e) { /* ohne Fang */ }
      }
      stripMoved = true;
    }
    if (!stripPtr.mouse || !stripMoved) return;
    ev.preventDefault();
    stripEl.scrollLeft = stripPtr.left - dx;
  });
  function endStrip(ev) {
    if (!stripPtr || stripPtr.id !== ev.pointerId) return;
    stripPtr = null;
  }
  stripEl.addEventListener('pointerup', endStrip);
  stripEl.addEventListener('pointercancel', endStrip);
  stripEl.addEventListener('click', (ev) => {
    if (!stripMoved) return;
    stripMoved = false;
    ev.preventDefault();
    ev.stopPropagation();
  }, true);
  stripEl.addEventListener('scroll', () => {
    if (stripScrollRaf) return;
    stripScrollRaf = requestAnimationFrame(() => {
      stripScrollRaf = 0;
      syncStripImages();
    });
  });

  S.addToGallery = (e) => add(e).catch(() => null);
  S.save = (rec) => { if (rec) save(rec); };
  S.reloadGallery = () => load();
  window.addEventListener('resize', () => {
    if (window.matchMedia && window.matchMedia('(min-width: 760px)').matches) render();
  });
  const sstvView = $('view-sstv');
  if (sstvView) {
    new MutationObserver(() => {
      if (!sstvView.classList.contains('hidden')) render();
    }).observe(sstvView, { attributes: true, attributeFilter: ['class'] });
  }
  render();
  load().then(moveOld);
  setInterval(() => { if (fromPi) load(); }, 5000);
})();

/* --- Empfang ---------------------------------------------------------------- */
(function () {
  const $ = (id) => document.getElementById(id);
  const F = window.FMNW;
  const S = window.FMNW_SSTV;
  const M = window.FMNW_SSTV_MODES;
  const DEC = window.FMNW_SSTV_DEC;
  const DRMV = window.FMNW_SSTV_DRM;    // EasyPal-Anzeige (sstv-drm.js)
  const DIMG = window.FMNW_DRM_IMG;     // Bildformate (drm/drm-image.js)
  const DTAB = window.FMNW_DRM_TABLES;  // Profilbezeichnung
  // Ohne sstv-drm.js (404, Inhaltsblocker, Syntax) läuft der analoge Empfang trotzdem: EasyPal bleibt dann aus
  if (!F || !S || !M || !DEC) return;

  let call = '';          // Rufzeichen des laufenden Bildes
  let late = '';          // Statuszusatz bei spätem Einstieg
  let lastTalker = null;  // Sprecher auf der SSTV-TG beim letzten state
  let lastTg = null;      // SSTV-TG beim letzten state (null: nicht auf einer SSTV-TG)
  let rxTg = 26599;       // TG des laufenden Bildes
  let saved = null;       // zuletzt fertig empfangenes Bild (für „Speichern“)
  // Später Einstieg: Beginn der laufenden Sendung (performance.now()) aus talker.elapsed_s
  let talkCall = null;
  let talkStart = null;
  let imageInTalk = false; // schon ein Bild in diesem Durchgang: Lage des nächsten unbekannt
  const LS_MUTE = 'fmnw-sstv-mute';
  let muteOn = false;
  let anaBusy = false;    // analoges Bild läuft
  let drmBusy = false;    // EasyPal-Karte offen
  let drmWorker = null;   // drm/drm-rx-worker.js, solange das Gerät auf einer SSTV-TG ist (wie der analoge Decoder)
  let drmDrawn = false;   // EasyPal-Bild im Canvas
  let drmBroken = false;  // Worker ließ sich nicht starten oder stürzte zu oft ab: bis zum Neuladen nicht erneut
  let drmCrashes = [];    // Zeitpunkte der automatischen Neustarts nach einem Absturz (Date.now)
  const DRM_RESTARTS = 3, DRM_RESTART_WINDOW_MS = 10 * 60 * 1000;   // höchstens 3 Neustarts je 10 min
  const canvas = $('sstv-rx-canvas');
  const g = canvas.getContext('2d');

  function status(t) { $('sstv-rx-status').textContent = t; }

  // S.rxBusy sperrt das Senden: analoges Bild oder EasyPal-Empfang
  function applyBusy() {
    S.rxBusy = anaBusy || drmBusy;
    if (S.updateTx) S.updateTx();
  }

  function busy(on) {
    anaBusy = on;
    applyBusy();
  }

  // Zeile, deren Sync vor ageMs begann, aus der Zeit seit Sendebeginn (VIS + Zeilen).
  // null: kein Durchgang (kein Späteinstieg); NaN: Lage unbekannt (Decoder richtet am Ende aus)
  function lineAt(mode, ageMs) {
    if (!talkCall) return null;
    if (imageInTalk || talkStart === null) return NaN;
    return M.periodAtTime(mode, performance.now() - talkStart - ageMs);
  }

  // Nur SSTV-Töne stumm: solange der analoge Decoder ein Signal sieht oder der EasyPal-Empfänger
  // synchron ist. Der Empfangspuffer spielt noch nach, deshalb erst danach wieder laut (sstv-drm.js).
  // Ersatz ohne sstv-drm.js: gleiche Regel wie createMuteGate dort (dann nur der analoge Decoder)
  function localMuteGate(o) {
    let timer = null;
    function want() { return !!o.enabled() && !!o.active(); }
    return {
      update() {
        if (want()) {
          if (timer !== null) { clearTimeout(timer); timer = null; }
          o.mute(true);
        } else if (timer === null) {
          timer = setTimeout(() => { timer = null; if (!want()) o.mute(false); }, o.delayMs());
        }
      },
    };
  }
  const muteGate = (DRMV ? DRMV.createMuteGate : localMuteGate)({
    // Im SSTV-Reiter: nur die Checkbox. Sonst: Hintergrundempfang und SSTV-Töne stumm halten.
    enabled: () => muteOn || !S.viewOn,
    active: () => {
      const s = F.state();
      if (s && s.sstv && s.sstv.auto) return true;
      return dec.active || drm.active;
    },
    mute: (on) => F.muteRx('sstv', on),
    delayMs: () => { const s = F.state(); return (s && s.rx_buffer_ms ? s.rx_buffer_ms : 120) + 300; },
  });
  function updateMute() { muteGate.update(); }

  // Die SSTV-TGs werden immer mitgehört, auch wenn gerade eine andere TG gewählt ist.
  function sstvHear(s) {
    if (!s) return null;
    if (S.onSstvTg(s)) {
      const talker = s.talker && s.talker.call ? s.talker.call : null;
      const elapsed = s.talker && typeof s.talker.elapsed_s === 'number' ? s.talker.elapsed_s : null;
      return { tg: s.tg, call: talker, elapsed: elapsed };
    }
    const act = s.sstv && s.sstv.activity ? s.sstv.activity : null;
    const tgs = S.tgsOf ? S.tgsOf(s) : [26599, 265990];
    if (!act) return null;
    for (const tg of tgs) {
      const who = act[String(tg)] || act[tg];
      if (who) return { tg: tg, call: who.call || null, elapsed: null };
    }
    return null;
  }

  const dec = new DEC.Decoder({
    lineAt: lineAt,
    onStart(info) {
      const m = info.mode;
      imageInTalk = true;
      late = info.blind ? ' · Einstieg mitten im Bild' : info.y0 > 0 ? ' · ab Zeile ' + info.y0 : '';
      const hear = sstvHear(F.state());
      call = hear && hear.call ? hear.call : '';
      rxTg = hear && hear.tg ? hear.tg : 26599;
      canvas.width = m.width; canvas.height = m.height;
      canvas.classList.toggle('sstv-pixel', m.width < 320);
      g.fillStyle = '#000';
      g.fillRect(0, 0, m.width, m.height);
      $('sstv-rx-save').classList.add('hidden');
      busy(true);
      status('Empfang ' + m.name + ' · ' + (call || '?') + late + ' · 0 %');
      if (S.adoptMode) S.adoptMode(m.id);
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
                         ts: Date.now() / 1000, sent: false, partial: r.partial, tg: rxTg })
          .then((rec) => { saved = rec; $('sstv-rx-save').classList.toggle('hidden', !rec); });
      }
    },
    onUnknown(u) {
      if (S.rxBusy) return;
      const s = F.state();
      const hear = sstvHear(s);
      const who = hear && hear.call ? ' · ' + hear.call : '';
      const vis = u.vis > 255 ? '0x' + u.vis.toString(16) : u.vis;
      status('Modus nicht unterstützt: ' + (u.name || 'unbekannt') + ' (VIS ' + vis + ')' + who);
    },
  });

  // --- EasyPal (HamDRM): Empfänger im Worker, Anzeige über sstv-drm.js ---------
  const drmDeps = {
    status: status,
    showCard(on) {
      if (on) { drmDrawn = false; $('sstv-rx-save').classList.add('hidden'); }
      $('sstv-drm').classList.toggle('hidden', !on);
      canvas.classList.toggle('hidden', on && !drmDrawn);   // statt des analogen Live-Bildes
    },
    setInfo(i) {
      $('sstv-drm-profile').textContent = i.profile && DTAB ? DTAB.profileLabel(i.profile) : '';
      if (i.profile && S.adoptMode) S.adoptMode('easypal', i.profile);
      $('sstv-drm-call').textContent = i.callsign || '';
      $('sstv-drm-quality').textContent = typeof i.snrDb === 'number' && isFinite(i.snrDb)
        ? 'Signalgüte ' + Math.round(i.snrDb) + ' dB' : '';
    },
    setProgress(got, total) {
      $('sstv-drm-bar').style.width = total ? Math.min(100, 100 * got / total).toFixed(1) + '%' : '0';
      $('sstv-drm-progress').textContent = 'Segmente ' + got + '/' + (total || '?');
    },
    decodeImage(bytes) {
      return DIMG ? DIMG.decodeImage(bytes) : Promise.reject(new Error('Bildformate nicht geladen'));
    },
    draw(rgba, w, h) {
      canvas.width = w; canvas.height = h;
      canvas.classList.toggle('sstv-pixel', w < 320);
      const px = rgba instanceof Uint8ClampedArray ? rgba : new Uint8ClampedArray(rgba);
      g.putImageData(new ImageData(px, w, h), 0, 0);
      drmDrawn = true;
      canvas.classList.remove('hidden');
    },
    addToGallery(e) {
      saved = null;
      if (!S.addToGallery) return Promise.resolve(null);
      return S.addToGallery(e).then((rec) => {
        saved = rec;
        $('sstv-rx-save').classList.toggle('hidden', !rec);
        return rec;
      });
    },
    tg() { const hear = sstvHear(F.state()); return hear && hear.tg ? hear.tg : 26599; },
    busy(on) { drmBusy = on; applyBusy(); },
    // Funk-Ansicht: Hinweis wie beim analogen Bild (S.incomingHint tut in der SSTV-Ansicht nichts)
    hint(c) {
      const hear = sstvHear(F.state());
      S.incomingHint(c || (hear && hear.call) || '', 'EasyPal-Bild');
    },
  };
  // Ohne sstv-drm.js: Anzeige ohne Wirkung, drmStart startet keinen Worker
  const drm = DRMV ? DRMV.createDrmView(drmDeps) : { onEvent() {}, reset() { return 0; }, active: false, busy: false };

  function drmCmd(cmd) { if (drmWorker) drmWorker.postMessage({ cmd: cmd }); }
  // Ereignisse, die der Worker vor dem reset abgeschickt hat, verwirft die Anzeige bis zum Echo der Folgenummer
  function drmReset() {
    const seq = drm.reset();
    if (drmWorker) drmWorker.postMessage({ cmd: 'reset', seq: seq });
  }

  function drmStop() {
    if (!drmWorker) return;
    drmWorker.terminate();
    drmWorker = null;
    drm.reset();
    updateMute();
  }

  // Absturz des Workers (onerror oder gemeldete Ausnahme): neu starten, höchstens DRM_RESTARTS-mal je Zeitfenster,
  // danach bis zum Neuladen aus. Die Statuszeile nur, wenn kein analoges Bild läuft.
  function drmFailed() {
    const now = Date.now();
    drmCrashes = drmCrashes.filter((t) => now - t < DRM_RESTART_WINDOW_MS);
    drmStop();
    if (drmCrashes.length >= DRM_RESTARTS) {
      drmBroken = true;
      if (!anaBusy) status('EasyPal-Empfang ausgefallen');
      return;
    }
    drmCrashes.push(now);
    if (!anaBusy) status('EasyPal-Empfang neu gestartet');
    if (S.onSstvTg(F.state())) drmStart();
  }

  function drmStart() {
    if (drmWorker || drmBroken) return;
    if (!DRMV) { drmBroken = true; return; }   // sstv-drm.js fehlt: kein EasyPal-Empfang, analog läuft weiter
    try {
      if (typeof Worker !== 'function') throw new Error('kein Worker');
      drmWorker = new Worker('/static/drm/drm-rx-worker.js');
    } catch (e) {
      drmWorker = null;
      drmBroken = true;
      if (!anaBusy) status('EasyPal-Empfang ausgefallen');
      return;
    }
    drmWorker.onmessage = (ev) => {
      if (ev.data && ev.data.type === 'error') { drmFailed(); return; }   // Worker fing eine Ausnahme ab
      drm.onEvent(ev.data);
      updateMute();
    };
    drmWorker.onerror = (ev) => {
      if (ev && ev.preventDefault) ev.preventDefault();
      drmFailed();
    };
    drmReset();   // frischer Zustand mit eigener Folgenummer
  }

  // Ende eines Durchgangs oder TG-Wechsel: Teilbild abschließen
  function close(reset) {
    if (anaBusy) {
      dec.finish();       // ruft ggf. onDone
      if (anaBusy) { busy(false); status('Warte auf Bild …'); }
    } else if (reset) {
      dec.reset();
    }
    if (reset) {
      drmReset();         // Teilbestand verwerfen (Spec §6.4)
    } else {
      drmCmd('end');      // talker_stop: Nachlauf, ggf. „unvollständig“
    }
    updateMute();
  }

  F.on('audio', (pcm) => {
    const s = F.state();
    if (s && s.tx && s.tx.active && s.tx.owner_is_me) return;   // eigene Sendung
    // Mithören der SSTV-TGs: Decoder und Stummschaltung laufen auch auf einer anderen TG.
    dec.push(pcm);
    if (drmWorker) {
      const c = pcm.slice();   // dieselbe PCM, eigener Puffer für den Worker
      drmWorker.postMessage({ cmd: 'pcm', buf: c.buffer }, [c.buffer]);
    }
    updateMute();
  });

  F.on('state', (s) => {
    updateMute();
    const hear = sstvHear(s);
    const tg = hear ? hear.tg : null;
    const talker = hear ? hear.call : null;
    // Wechsel zwischen den SSTV-TGs: Teilbild abschließen
    if (lastTg !== null && tg !== lastTg) close(true);
    else if (lastTalker && !talker) close(false);
    // EasyPal-Empfänger läuft, solange die Seite offen ist: die SSTV-TGs werden immer mitgehört.
    drmStart();
    if (talker && anaBusy && !call) call = talker;
    const el = hear ? hear.elapsed : null;
    if (lastTg !== null && tg !== lastTg) talkCall = undefined;   // TG gewechselt: neu zuordnen
    if (talker !== talkCall) {
      talkCall = talker;
      imageInTalk = false;
      talkStart = talker && el !== null ? performance.now() - el * 1000 : null;
    } else if (talker && talkStart === null && el !== null) {
      talkStart = performance.now() - el * 1000;
    }
    lastTg = tg;
    lastTalker = talker;
  });

  $('sstv-rx-save').addEventListener('click', () => { if (saved && S.save) S.save(saved); });
  window.addEventListener('pagehide', drmStop);

  const mb = $('sstv-mute');
  try { muteOn = localStorage.getItem(LS_MUTE) === '1'; } catch (e) { muteOn = false; }
  mb.checked = muteOn;
  mb.addEventListener('change', () => {
    muteOn = mb.checked;
    try { localStorage.setItem(LS_MUTE, muteOn ? '1' : '0'); } catch (e) { /* egal */ }
    updateMute();
  });
  drmStart();
})();

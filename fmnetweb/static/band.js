/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – Scanner-Band: ein Streifen je Talkgroup, aktive TGs leuchten,
 * kürzlich aktive glimmen kurz nach. Darunter ein Wasserfall (eine Zeile je
 * Sekunde, neueste oben) für den Verlauf der letzten Minute. Antippen wechselt auf die TG (der nächste
 * leuchtende Streifen in Fingerbreite gewinnt). Dazu Suchlauf-Steuerung:
 * Start/Stopp und Quelle (Monitor-TGs oder ganzes Netz). */
'use strict';
(function () {
  const $ = (id) => document.getElementById(id);
  const F = window.FMNW;
  if (!F || !$('band')) return;

  const FADE_MS = 3 * 1000;          // so lange glimmt eine TG im Band nach
  const WF_ROW_MS = 1000;            // eine Wasserfall-Zeile je Sekunde
  const WF_ROW_PX = 2;               // Zeilenhöhe in CSS-Pixeln
  const WF_ROWS = 60;                // 60 Zeilen = eine Minute Verlauf
  const ZOOMS = [0, 6, 12, 24];      // Streifenbreite in px, 0 = ganzes Band
  const HIT_PX = 16;                 // Fingerbreite für „nächster leuchtender Streifen“
  const LS_ZOOM = 'fmnw-band-zoom';

  let names = new Map();             // tg -> Name (tgdb)
  let active = new Map();            // tg -> {call, since}
  const recent = new Map();          // tg -> Date.now() beim Ende der Aktivität
  let order = [];                    // TGs auf dem Band, aufsteigend
  let strips = new Map();            // tg -> div
  let zoom = 0;
  let pointed = null;                // TG unter dem Zeiger (Infozeile)
  const rows = [];                   // Wasserfall: je Zeile die aktiven TGs, neueste vorn

  function lsGet(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function lsSet(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* egal */ } }
  function st() { return F.state(); }
  function fmt(sec) {
    sec = Math.max(0, Math.floor(sec));
    return Math.floor(sec / 60) + ':' + String(sec % 60).padStart(2, '0');
  }

  // --- Band aufbauen -----------------------------------------------------------
  function wanted() {
    const s = st();
    const set = new Set(names.keys());
    for (const tg of active.keys()) set.add(tg);
    for (const tg of recent.keys()) set.add(tg);
    if (s) {
      for (const tg of s.monitor || []) set.add(tg);
      for (const tg of s.favorites || []) set.add(tg);
      if (typeof s.tg === 'number' && s.tg > 0) set.add(s.tg);
    }
    return Array.from(set).filter((t) => typeof t === 'number').sort((a, b) => a - b);
  }

  function rebuild() {
    const next = wanted();
    if (next.length === order.length && next.every((t, i) => t === order[i])) return false;
    order = next;
    const band = $('band');
    band.textContent = '';
    strips = new Map();
    for (const tg of order) {
      const d = document.createElement('div');
      d.className = 'band-s';
      d.dataset.tg = String(tg);
      band.appendChild(d);
      strips.set(tg, d);
    }
    applyZoom(false);
    drawWf();
    return true;
  }

  function glow(tg, now) {
    if (active.has(tg)) return 1;
    const t = recent.get(tg);
    if (t === undefined) return 0;
    const a = 1 - (now - t) / FADE_MS;
    if (a <= 0) { recent.delete(tg); return 0; }
    return a;
  }

  function paint() {
    rebuild();
    const now = Date.now();
    const s = st();
    const cur = s ? s.tg : null;
    const hold = s && s.scan ? s.scan.holding_tg : null;
    for (const [tg, d] of strips) {
      const g = glow(tg, now);
      d.classList.toggle('on', g === 1);
      d.classList.toggle('rec', g > 0 && g < 1);
      d.style.setProperty('--a', g > 0 && g < 1 ? (0.25 + 0.6 * g).toFixed(2) : '');
      d.classList.toggle('cur', tg === cur);
      d.classList.toggle('hold', tg === hold);
    }
    info();
  }

  // --- Wasserfall -----------------------------------------------------------------
  function inWf(tg) {
    for (const r of rows) if (r.includes(tg)) return true;
    return false;
  }

  function wfTick() {
    const r = Array.from(active.keys());
    // Kürzer als eine Zeile aktiv gewesen: trotzdem eine Zeile zeichnen
    for (const tg of recent.keys()) if (Date.now() - recent.get(tg) < WF_ROW_MS && !r.includes(tg)) r.push(tg);
    rows.unshift(r);
    if (rows.length > WF_ROWS) rows.length = WF_ROWS;
    drawWf();
  }

  function drawWf() {
    const cv = $('band-wf');
    const band = $('band');
    const css = getComputedStyle(cv);
    const w = band.scrollWidth;
    const h = WF_ROWS * WF_ROW_PX;
    const dpr = window.devicePixelRatio || 1;
    if (cv.style.width !== w + 'px') cv.style.width = w + 'px';
    const pw = Math.round(w * dpr), ph = Math.round(h * dpr);
    if (cv.width !== pw || cv.height !== ph) { cv.width = pw; cv.height = ph; }
    const g = cv.getContext('2d');
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, h);
    const fg = css.getPropertyValue('--rx-fg').trim() || '#7dff7d';
    const s = st();
    const curD = s && strips.get(s.tg);
    if (curD) {  // Spalte der aktuellen TG dezent markieren
      g.fillStyle = 'rgba(255,255,255,.18)';
      g.fillRect(curD.offsetLeft, 0, Math.max(curD.offsetWidth, 3), h);
    }
    g.fillStyle = fg;
    for (let i = 0; i < rows.length; i++) {
      g.globalAlpha = 1 - 0.6 * i / WF_ROWS;  // nach unten leicht verblassend
      for (const tg of rows[i]) {
        const d = strips.get(tg);
        if (!d) continue;
        g.fillRect(d.offsetLeft, i * WF_ROW_PX, Math.max(d.offsetWidth, 2), WF_ROW_PX);
      }
    }
    g.globalAlpha = 1;
  }

  // --- Infozeile -----------------------------------------------------------------
  function label(tg) {
    const nm = names.get(tg) || '';
    return 'TG ' + tg + (nm ? ' ' + nm : '');
  }

  function info() {
    const el = $('band-info');
    if (pointed !== null && strips.has(pointed)) {
      const a = active.get(pointed);
      let t = label(pointed);
      if (a) t += ' · ◀ ' + (a.call || '?') + ' ' + fmt(Date.now() / 1000 - (a.since || 0));
      else if (recent.has(pointed) || inWf(pointed)) t += ' · eben noch aktiv';
      el.textContent = t;
      return;
    }
    if (!order.length) { el.textContent = 'Band wird geladen …'; return; }
    const n = active.size;
    el.textContent = n ? n + (n === 1 ? ' TG aktiv' : ' TGs aktiv') + ' · ' + order.length + ' im Band'
                       : 'Gerade kein Betrieb · ' + order.length + ' TGs im Band';
  }

  // --- Zoom ----------------------------------------------------------------------
  function applyZoom(center) {
    const w = ZOOMS[zoom];
    const band = $('band');
    band.classList.toggle('fit', w === 0);
    band.style.setProperty('--w', w ? w + 'px' : '');
    $('band-out').disabled = zoom === 0;
    $('band-all').disabled = zoom === 0;
    $('band-in').disabled = zoom === ZOOMS.length - 1;
    drawWf();
    if (center) {
      const s = st();
      const d = s && strips.get(s.tg);
      const wrap = $('band-wrap');
      if (d) wrap.scrollLeft = d.offsetLeft - wrap.clientWidth / 2;
    }
  }

  function setZoom(z) {
    zoom = Math.max(0, Math.min(ZOOMS.length - 1, z));
    lsSet(LS_ZOOM, String(zoom));
    applyZoom(true);
  }

  // --- Treffer: nächster leuchtender Streifen in Fingerbreite, sonst der darunter ---
  function hit(clientX) {
    let best = null, bestD = HIT_PX + 1, under = null;
    const now = Date.now();
    for (const [tg, d] of strips) {
      const r = d.getBoundingClientRect();
      if (clientX >= r.left && clientX < r.right) under = tg;
      if (glow(tg, now) <= 0 && !inWf(tg)) continue;
      const dist = clientX < r.left ? r.left - clientX : clientX >= r.right ? clientX - r.right : 0;
      if (dist < bestD) { bestD = dist; best = tg; }
    }
    return best !== null ? best : under;
  }

  // --- Suchlauf-Steuerung -------------------------------------------------------
  function renderScan() {
    const s = st();
    const sc = s && s.scan ? s.scan : {};
    const on = !!sc.enabled;
    const b = $('band-scan');
    b.setAttribute('aria-pressed', on ? 'true' : 'false');
    b.textContent = on ? 'Suchlauf stoppen' : 'Suchlauf starten';
    $('scan-src-mon').setAttribute('aria-pressed', sc.net ? 'false' : 'true');
    $('scan-src-net').setAttribute('aria-pressed', sc.net ? 'true' : 'false');
  }

  function setup() {
    const z = Number(lsGet(LS_ZOOM));
    zoom = Number.isInteger(z) && z >= 0 && z < ZOOMS.length ? z : 0;
    const band = $('band');
    for (const el of [band, $('band-wf')]) {
      el.addEventListener('click', (ev) => {
        const tg = hit(ev.clientX);
        if (tg === null) return;
        const s = st();
        if (s && s.tg === tg) return;
        F.send({ cmd: 'select_tg', tg: tg });
      });
      el.addEventListener('pointermove', (ev) => { pointed = hit(ev.clientX); info(); });
      el.addEventListener('pointerleave', () => { pointed = null; info(); });
    }
    window.addEventListener('resize', drawWf);
    $('band-out').addEventListener('click', () => setZoom(zoom - 1));
    $('band-in').addEventListener('click', () => setZoom(zoom + 1));
    $('band-all').addEventListener('click', () => setZoom(0));
    $('band-scan').addEventListener('click', () => {
      const s = st();
      F.send({ cmd: 'scan', enabled: !(s && s.scan && s.scan.enabled) });
    });
    $('scan-src-mon').addEventListener('click', () => F.send({ cmd: 'scan_net', on: false }));
    $('scan-src-net').addEventListener('click', () => F.send({ cmd: 'scan_net', on: true }));

    F.on('tglist', (items) => {
      const m = new Map();
      for (const it of items) {
        if (Array.isArray(it) && typeof it[0] === 'number') m.set(it[0], String(it[1] || ''));
      }
      names = m;
      paint();
    });
    F.on('active', (items) => {
      const next = new Map();
      for (const it of items) {
        if (!it || typeof it.tg !== 'number') continue;
        const old = next.get(it.tg);
        if (!old || (it.since || 0) > (old.since || 0)) next.set(it.tg, { call: it.call, since: it.since });
        if (it.tg_name && !names.has(it.tg)) names.set(it.tg, it.tg_name);
      }
      const now = Date.now();
      for (const tg of active.keys()) if (!next.has(tg)) recent.set(tg, now);
      for (const tg of next.keys()) recent.delete(tg);
      active = next;
      paint();
    });
    F.on('state', () => { paint(); renderScan(); });
    // Nachglimmen und Laufzeit in der Infozeile
    setInterval(() => { if (active.size || recent.size || pointed !== null) paint(); }, 1000);
    setInterval(wfTick, WF_ROW_MS);
    rebuild();
    applyZoom(true);
    paint();
    renderScan();
  }

  setup();
})();

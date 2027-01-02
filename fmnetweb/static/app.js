/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – Hauptseite: WebSocket, Anzeige, Bedienung, Ton. */
'use strict';
(function () {
  const $ = (id) => document.getElementById(id);

  const RECONNECT_MS = 2000;
  const UPDATE_POLL_MS = 30 * 60 * 1000;
  const TX_GRACE_MS = 1500;      // so lange senden wir ohne Bestätigung des Dienstes
  const NOTICE_MS = 6000;
  const WS_MAX_BUFFERED = 64 * 1024;
  const ECHO_TG = 9990;

  // --- Zustand ---------------------------------------------------------
  let ws = null;
  let wsOpen = false;
  let reconnected = false;
  let st = null;          // letzter Zustand vom Dienst
  let stAt = 0;           // performance.now() beim Empfang
  let activeItems = [];
  let lhItems = [];
  let tgSeen = null;
  let prevTg = null;
  let micMuted = false;
  const names = new Map();
  let echotest = new URLSearchParams(location.search).has('echotest');

  // Ton
  let ctx = null;
  let gain = null;
  let recGain = null;
  let rxNode = null;
  let txNode = null;
  let audioStarted = false;
  let startPromise = null;
  let micPromise = null;
  let rxBufferMs = null;
  let rxLevel = 0;
  let rxPeak = 0;
  let micLevel = 0;
  const rxMutes = new Set();   // Gründe für stummen Empfang (z. B. 'sstv')

  // Sende-Taste
  let pttDown = false;
  let pttSource = '';
  let pttSent = false;
  let pttSentAt = 0;
  let pttRefused = false;   // Dienst hat „ptt on“ abgelehnt (notice.ptt_refused)
  const LS_PTT_LATCH = 'fmnw-ptt-latch';
  let pttLatchMode = false; // true: SENDEN rastet, false: gedrückt halten
  let pttLatched = false;

  // RC-28: Drehknopf wählt eine Favoriten-TG vor, F-1 wechselt dorthin
  const RC_PREVIEW_MS = 4000;
  const LS_RC_SENS = 'fmnw-rc28-steps';
  let rc = null;
  let rcPreview = null;     // {tg, until} solange eine TG vorgewählt ist
  let serialPtt = null;
  const serialHold = new Set();
  let serialLatchWant = false;
  let serialNotice = '';
  const SERIAL_RECENT_S = 10;

  // --- Hilfen ------------------------------------------------------------
  function fmtDur(sec) {
    sec = Math.max(0, Math.floor(sec));
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return m + ':' + (s < 10 ? '0' : '') + s;
  }
  function fmtClock(ts) {
    const d = new Date(ts * 1000);
    const p = (n) => (n < 10 ? '0' : '') + n;
    return p(d.getHours()) + ':' + p(d.getMinutes());
  }
  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function tgName(tg) {
    if (st && st.tg === tg && st.tg_name) return st.tg_name;
    return names.get(tg) || '';
  }
  let customTgNames = {};
  function buddyTgLabel(tg) {
    const custom = customTgNames[String(tg)];
    if (typeof custom === 'string' && custom.trim()) return custom.trim();
    return tgName(tg);
  }
  function noteCustomTgNames(map) {
    customTgNames = map && typeof map === 'object' ? map : {};
    buddyListKey = '';
    renderBuddyList();
  }
  function loadCustomTgNames() {
    fetch('/api/custom-tg-names', { cache: 'no-store', credentials: 'same-origin' })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => { if (d && d.names) noteCustomTgNames(d.names); })
      .catch(() => {});
  }
  function rememberNames(items) {
    for (const it of items) {
      if (it && typeof it.tg === 'number' && it.tg_name) names.set(it.tg, it.tg_name);
    }
  }
  // Entfernung: ganze km, ab 1000 mit Tausenderpunkt
  function fmtKm(km) {
    const n = Math.max(0, Math.round(Number(km)));
    return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, '.') + ' km';
  }
  // „Name · Ort · 23 km“ – fehlende Teile entfallen. Name/Ort werden bei
  // Platzmangel gekürzt (…), die Entfernung steht in eigenem Span und bleibt sichtbar.
  function fillStation(box, o) {
    box.textContent = '';
    if (!o) return;
    const parts = [];
    if (typeof o.name === 'string' && o.name) parts.push(o.name);
    if (typeof o.location === 'string' && o.location) parts.push(o.location);
    const hasKm = typeof o.distance_km === 'number' && isFinite(o.distance_km);
    if (parts.length) box.appendChild(el('span', 'st-text', parts.join(' · ')));
    if (hasKm) box.appendChild(el('span', 'st-km', fmtKm(o.distance_km)));
  }

  // --- Buddys ---------------------------------------------------------------
  // Buddy ohne Zusatz (DL1ABC) passt auf jede Station des Rufzeichens
  // (DL1ABC-APP, DL1ABC-L …); mit Zusatz nur genau diese Station.
  function baseCall(call) {
    return String(call || '').toUpperCase().split('-')[0];
  }
  function buddyOf(call) {
    const list = st && Array.isArray(st.buddies) ? st.buddies : [];
    if (!call || !list.length) return '';
    const c = String(call).toUpperCase();
    const base = baseCall(c);
    for (const b of list) {
      if (b === c || (b.indexOf('-') < 0 && b === base)) return b;
    }
    return '';
  }
  function buddySwitchOf(call) {
    const b = buddyOf(call);
    const list = st && Array.isArray(st.buddy_switch) ? st.buddy_switch : [];
    return !!(b && list.indexOf(b) >= 0);
  }
  function buddyLevel(call) {
    if (!buddyOf(call)) return 0;
    return buddySwitchOf(call) ? 2 : 1;
  }
  function buddyMark(level) {
    return level === 2 ? '★★' : level === 1 ? '★' : '☆';
  }
  function buddyTitle(call, level) {
    const who = baseCall(call);
    if (level === 2) return who + ' aus der Buddy-Liste entfernen';
    if (level === 1) return who + ' sofort folgen, wenn er spricht';
    return who + ' in die Buddy-Liste übernehmen';
  }
  function heardName(call) {
    const want = String(call || '').toUpperCase();
    const base = baseCall(want);
    const pools = [activeItems, lhItems, st && Array.isArray(st.history) ? st.history : []];
    for (const items of pools) {
      for (const it of items) {
        if (!it || !it.call || typeof it.name !== 'string' || !it.name.trim()) continue;
        const c = String(it.call).toUpperCase();
        if (c === want || baseCall(c) === base) return it.name.trim();
      }
    }
    return '';
  }
  function stepBuddy(call) {
    const b = buddyOf(call);
    const level = buddyLevel(call);
    if (level === 0) send({ cmd: 'buddy_add', call: baseCall(call), name: heardName(call) });
    else if (level === 1) send({ cmd: 'buddy_switch', call: b, on: true });
    else send({ cmd: 'buddy_remove', call: b });
  }
  const BUDDY_LED_MS = 5000;
  const buddyHold = new Map();
  const buddyNameSent = new Set();
  let buddyListKey = '';
  function buddyTalk(call) {
    let best = null;
    for (const it of activeItems) {
      if (!it || typeof it.tg !== 'number' || buddyOf(it.call) !== call) continue;
      if (!best || (it.since || 0) < (best.since || 0)) best = it;
    }
    if (!best && st && st.talker && st.talker.call && typeof st.tg === 'number'
        && buddyOf(st.talker.call) === call) {
      best = { tg: st.tg, call: st.talker.call, since: 0, name: st.talker.name || '' };
    }
    return best;
  }
  // Letzte Aktivität je Buddy (Uhr dieses Browsers): LED danach 5 Minuten orange
  const BUDDY_RECENT_MS = 5 * 60 * 1000;
  const buddySeen = new Map();
  const tgSeenAt = new Map();   // dasselbe je Monitor-TG
  let buddyOnline = new Set();  // Buddys mit mindestens einem angemeldeten Gerät
  function noteLastActive(msg) {
    const now = Date.now();
    const take = (map, ages, key) => {
      for (const k of Object.keys(ages || {})) {
        const at = now - Number(ages[k]) * 1000;
        if (at > (map.get(key(k)) || 0)) map.set(key(k), at);
      }
    };
    take(buddySeen, msg.buddies, String);
    take(tgSeenAt, msg.tgs, Number);
    renderBuddyList();
    paintMonitorLeds();
  }
  function buddyRecent(call) {
    return Date.now() - (buddySeen.get(call) || 0) < BUDDY_RECENT_MS;
  }
  function buddyShown(call) {
    const live = buddyTalk(call);
    const now = Date.now();
    if (live) {
      buddySeen.set(call, now);
      buddyHold.set(call, { tg: live.tg, until: now + BUDDY_LED_MS, name: live.name || '' });
      return { tg: live.tg, live: true, name: live.name || '' };
    }
    const held = buddyHold.get(call);
    if (held && held.until > now) return { tg: held.tg, live: false, name: held.name || '' };
    if (held) buddyHold.delete(call);
    return null;
  }
  function buddyNameOf(call) {
    const names = st && st.buddy_names && typeof st.buddy_names === 'object' ? st.buddy_names : {};
    return typeof names[call] === 'string' ? names[call] : '';
  }
  function buddyListName(call) {
    const b = buddyOf(call);
    return b ? buddyNameOf(b).trim() : '';
  }
  function rememberBuddyName(call, name) {
    const clean = String(name || '').trim();
    if (!call || !clean || buddyNameOf(call) || buddyNameSent.has(call)) return;
    buddyNameSent.add(call);
    send({ cmd: 'buddy_name', call: call, name: clean });
  }
  let buddyNameDraft = null;
  let buddyNameHold = false;
  function rememberBuddyNameDraft(input) {
    if (!input) return;
    buddyNameDraft = {
      call: input.dataset.call || '',
      value: input.value,
      start: input.selectionStart,
      end: input.selectionEnd,
    };
  }
  function startBuddyNameEdit(li, call, draft) {
    if (!li || li.querySelector('.buddy-name-edit')) return;
    const shown = li.querySelector('.buddy-note');
    const input = el('input', 'buddy-name-edit');
    input.type = 'text';
    input.maxLength = 40;
    input.dataset.call = call;
    input.value = draft && typeof draft.value === 'string' ? draft.value : buddyNameOf(call);
    input.setAttribute('aria-label', 'Name für ' + call);
    let done = false;
    const finish = (save) => {
      if (done) return;
      done = true;
      buddyNameDraft = null;
      if (save) send({ cmd: 'buddy_name', call: call, name: input.value });
      if (input.parentNode) input.remove();
      buddyListKey = '';
      renderBuddyList();
    };
    input.addEventListener('input', () => rememberBuddyNameDraft(input));
    input.addEventListener('keydown', (ev) => {
      if (ev.key === 'Enter') { ev.preventDefault(); finish(true); }
      else if (ev.key === 'Escape') { ev.preventDefault(); finish(false); }
    });
    input.addEventListener('blur', () => {
      if (buddyNameHold) return;
      finish(true);
    });
    input.addEventListener('click', (ev) => ev.stopPropagation());
    if (shown) shown.replaceWith(input);
    else li.insertBefore(input, li.querySelector('.buddy-name-btn'));
    input.focus();
    if (draft && typeof draft.start === 'number') {
      const end = typeof draft.end === 'number' ? draft.end : draft.start;
      input.setSelectionRange(draft.start, end);
    } else input.select();
    rememberBuddyNameDraft(input);
  }
  function renderBuddyList() {
    const box = $('buddy-items');
    const empty = $('buddy-empty');
    if (!box || !empty) return;
    const openEdit = box.querySelector('.buddy-name-edit');
    if (openEdit) {
      rememberBuddyNameDraft(openEdit);
      return;
    }
    const list = st && Array.isArray(st.buddies) ? st.buddies : [];
    const switches = st && Array.isArray(st.buddy_switch) ? st.buddy_switch : [];
    const talks = list.map((call) => {
      const talk = buddyShown(call);
      if (talk && talk.name) rememberBuddyName(call, talk.name);
      return talk ? talk.tg + '|' + buddyTgLabel(talk.tg) : '';
    });
    const notes = list.map((call) => buddyNameOf(call));
    // Sprechende Buddys stehen oben, darunter der zuletzt gehörte zuerst. Wer noch nie
    // gehört wurde, bleibt unten in der gespeicherten Reihenfolge.
    const order = list.map((call, i) => i).sort((a, b) =>
      (talks[a] ? 0 : 1) - (talks[b] ? 0 : 1)
      || (talks[a] ? 0 : (buddySeen.get(list[b]) || 0) - (buddySeen.get(list[a]) || 0))
      || a - b);
    const ordered = order.map((i) => list[i]);
    const key = JSON.stringify([ordered, switches, talks, notes, list.map(buddyRecent), list.map((c) => buddyOnline.has(c))]);
    if (key === buddyListKey) return;
    const draft = buddyNameDraft;
    buddyListKey = key;
    const scrollBox = box.closest('.buddy-box');
    const scrollTop = scrollBox ? scrollBox.scrollTop : 0;
    buddyNameHold = true;
    try {
    box.textContent = '';
    for (const call of ordered) {
      const talk = buddyShown(call);
      const li = el('li', 'buddy-item' + (talk ? ' talk' : ''));
      const follow = switches.indexOf(call) >= 0;
      const star = el('button', 'buddy-star' + (follow ? ' follow' : ''), follow ? '★★' : '★');
      star.type = 'button';
      star.dataset.call = call;
      const stitle = follow
        ? call + ' nur melden, nicht selbst wechseln'
        : call + ' sofort folgen, wenn er spricht';
      star.title = stitle;
      star.setAttribute('aria-label', stitle);
      star.setAttribute('aria-pressed', follow ? 'true' : 'false');
      li.appendChild(star);
      const led = el('span', 'buddy-led' + (talk ? ' on' : buddyRecent(call) ? ' recent' : buddyOnline.has(call) ? ' online' : ''));
      led.setAttribute('aria-hidden', 'true');
      li.appendChild(led);
      const who = el('span', 'buddy-who');
      who.appendChild(el('span', 'buddy-call' + (buddyOnline.has(call) ? ' online' : ''), call));
      const line = el('span', 'buddy-line');
      const note = buddyNameOf(call);
      const noteEl = el('span', 'buddy-note', note);
      noteEl.title = note ? 'Name ändern' : 'Name eintragen';
      line.appendChild(noteEl);
      const tgEl = el('span', 'buddy-tg');
      if (talk) {
        const label = buddyTgLabel(talk.tg);
        if (label) tgEl.appendChild(el('span', 'buddy-tg-name', label));
        tgEl.appendChild(el('span', 'buddy-tg-num', String(talk.tg)));
        tgEl.title = label ? label + ' ' + talk.tg : 'TG ' + talk.tg;
      }
      line.appendChild(tgEl);
      who.appendChild(line);
      li.appendChild(who);
      const edit = el('button', 'buddy-name-btn', 'Name');
      edit.type = 'button';
      edit.dataset.call = call;
      edit.title = note ? 'Name ändern' : 'Name eintragen';
      edit.setAttribute('aria-label', edit.title + ' für ' + call);
      li.appendChild(edit);
      if (talk) {
        li.dataset.tg = String(talk.tg);
        const go = call + ' spricht auf TG ' + talk.tg + ', antippen zum Wechseln';
        li.title = go;
        li.setAttribute('aria-label', go);
        noteEl.title = go;
        tgEl.title = go;
      }
      const eye = el('button', 'buddy-eye');
      eye.type = 'button';
      eye.dataset.call = call;
      eye.title = '';  // kein Hinweistext über dem Fenster, auch nicht der von der Zeile
      eye.setAttribute('aria-label', call + ': Anmeldung und letzte Durchgänge anzeigen');
      const glyph = el('span', '', '👁');
      glyph.setAttribute('aria-hidden', 'true');
      eye.appendChild(glyph);
      li.appendChild(eye);
      const rm = el('button', 'buddy-rm', '✕');
      rm.type = 'button';
      rm.dataset.call = call;
      const t = call + ' aus der Buddy-Liste entfernen';
      rm.title = t;
      rm.setAttribute('aria-label', t);
      li.appendChild(rm);
      box.appendChild(li);
    }
    empty.classList.toggle('hidden', list.length > 0);
    if (scrollBox) scrollBox.scrollTop = scrollTop;
    } finally {
      buddyNameHold = false;
    }
    if (draft && draft.call) {
      let row = null;
      for (const li of box.children) {
        const callEl = li.querySelector('.buddy-call');
        if (callEl && callEl.textContent === draft.call) { row = li; break; }
      }
      if (row) startBuddyNameEdit(row, draft.call, draft);
      else buddyNameDraft = null;
    }
  }

  // Hinweis „Buddy spricht auf TG …“ – antippen wechselt dorthin
  const buddyHidden = new Set();   // weggeklickte Durchgänge (call|tg|since)
  let buddyKey = '';
  function renderBuddyBar() {
    const cur = st ? st.tg : null;
    const hits = [];
    const live = new Set();
    const seenTg = new Set();
    const favSwitch = st && Array.isArray(st.favorite_switch) ? st.favorite_switch : [];
    for (const it of activeItems) {
      if (typeof it.tg !== 'number' || !buddyOf(it.call)) continue;
      const k = it.call + '|' + it.tg + '|' + (it.since || 0);
      live.add(k);
      if (it.tg === cur || buddyHidden.has(k)) continue;
      hits.push({ it: it, k: k, fav: false });
      seenTg.add(it.tg);
    }
    for (const it of activeItems) {
      if (typeof it.tg !== 'number' || favSwitch.indexOf(it.tg) < 0) continue;
      if (seenTg.has(it.tg)) continue;
      const k = 'fav|' + it.tg + '|' + (it.call || '') + '|' + (it.since || 0);
      live.add(k);
      seenTg.add(it.tg);
      if (it.tg === cur || buddyHidden.has(k)) continue;
      hits.push({ it: it, k: k, fav: true });
    }
    for (const k of [...buddyHidden]) if (!live.has(k)) buddyHidden.delete(k);
    const key = JSON.stringify(hits.map((h) => [h.k, h.fav, h.it.tg_name || tgName(h.it.tg), h.it.name]));
    if (key === buddyKey) return;
    buddyKey = key;
    const bar = $('buddy-bar');
    bar.textContent = '';
    for (const h of hits) {
      const it = h.it;
      const row = el('div', 'buddy-row');
      const go = el('button', 'buddy-go');
      go.type = 'button';
      go.dataset.tg = String(it.tg);
      const nm = it.tg_name || tgName(it.tg);
      go.appendChild(el('span', 'buddy-ic', h.fav ? '★' : buddyMark(buddyLevel(it.call) || 1)));
      const txt = el('span', 'buddy-txt');
      txt.appendChild(el('b', '', it.call));
      txt.appendChild(el('span', 'buddy-sp', ' spricht'));
      txt.appendChild(document.createTextNode(' auf TG ' + it.tg + (nm ? ' ' + nm : '')));
      if (it.name) txt.appendChild(el('span', 'buddy-nm', ' · ' + it.name));
      go.appendChild(txt);
      go.appendChild(el('span', 'buddy-link', 'wechseln ›'));
      go.title = 'Auf TG ' + it.tg + ' wechseln';
      const x = el('button', 'buddy-x', '✕');
      x.type = 'button';
      x.dataset.key = h.k;
      x.title = 'Hinweis ausblenden';
      x.setAttribute('aria-label', 'Hinweis ausblenden');
      row.appendChild(go);
      row.appendChild(x);
      bar.appendChild(row);
    }
    bar.classList.toggle('hidden', !hits.length);
  }
  function setupBuddyBar() {
    $('buddy-bar').addEventListener('click', (e) => {
      const x = e.target.closest('.buddy-x');
      if (x) {
        buddyHidden.add(x.dataset.key);
        buddyKey = '';
        renderBuddyBar();
        return;
      }
      const go = e.target.closest('.buddy-go');
      if (go) send({ cmd: 'select_tg', tg: Number(go.dataset.tg) });
    });
  }

  let noticeTimer = 0;
  function showNotice(text) {
    const n = $('notice');
    n.textContent = text;
    n.classList.remove('hidden');
    clearTimeout(noticeTimer);
    noticeTimer = setTimeout(() => n.classList.add('hidden'), NOTICE_MS);
  }
  function showMicError(on) {
    $('mic-error').classList.toggle('hidden', !on);
  }

  // --- WebSocket ---------------------------------------------------------
  function send(obj) {
    if (ws && wsOpen) ws.send(JSON.stringify(obj));
  }

  // Schnittstelle für Zusatzmodule (SSTV): Ereignisse und Senden
  const hooks = { state: [], audio: [], notice: [], open: [], active: [], tglist: [] };
  function emit(ev, arg) {
    for (const fn of hooks[ev]) {
      try { fn(arg); } catch (e) { console.error('FMNW-Hook ' + ev, e); }
    }
  }
  const FMNW = {
    send: send,
    sendPcm(buf) {
      if (!ws || !wsOpen || ws.bufferedAmount > WS_MAX_BUFFERED) return false;
      ws.send(buf);
      return true;
    },
    state: () => st,
    on(ev, fn) { if (hooks[ev]) hooks[ev].push(fn); },
    notice: (text) => showNotice(text),
    releasePtt: () => { if (pttDown) releasePtt(); },
    customTgNames: noteCustomTgNames,
    sstvView: false,      // SSTV-Ansicht offen: Mikrofon-PTT gesperrt
    sstvTx: false,        // eigene SSTV-Sendung läuft
    // Empfangston stumm schalten (key: Grund); Lautstärke-Regler bleibt unberührt
    muteRx(key, on) {
      const had = rxMutes.has(key);
      if (on === had) return;
      if (on) rxMutes.add(key); else rxMutes.delete(key);
      applyRxGain();
      serialApplyOutputs();
    },
  };
  window.FMNW = FMNW;

  function connect() {
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    let sock;
    try {
      sock = new WebSocket(proto + '//' + location.host + '/ws');
    } catch (e) {
      setTimeout(connect, RECONNECT_MS);
      return;
    }
    ws = sock;
    sock.binaryType = 'arraybuffer';
    sock.onopen = () => {
      wsOpen = true;
      render();
      if (reconnected) { showVersion(); checkUpdate(); }  // z. B. nach einem Update
      reconnected = true;
      emit('open');
    };
    sock.onmessage = (ev) => {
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
      if (pttDown) releasePtt();
      render();
      checkLogin();
      setTimeout(connect, RECONNECT_MS);
    };
    sock.onerror = () => { /* onclose folgt */ };
  }

  let localVersion = '';
  let localBuild = null;

  // Versionsnummer in der Kopfzeile (neben den Flaggen) und in der Fußzeile
  function paintVersion() {
    if (!localVersion) return;
    const text = localBuild != null
      ? localVersion + ' · Build ' + localBuild
      : localVersion;
    $('foot-ver').textContent = text;
    $('head-ver').textContent = 'v' + text;
    $('head-ver').title = 'FMNetWeb ' + text;
  }

  function showVersion() {
    fetch('/api/settings', { cache: 'no-store', credentials: 'same-origin' })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (!d || !d.version) return;
        localVersion = String(d.version);
        paintVersion();
        $('d-ver').textContent = 'v' + d.version;
        $('d-ver').title = 'FMNetWeb Version ' + d.version;
      })
      .catch(() => {});
  }

  // Dezenter Hinweis an der Einstellungs-Taste, wenn ein Update bereitsteht
  // (Punkt im Zahnrad, absolut positioniert: verschiebt nichts).
  function checkUpdate() {
    fetch('/api/update', { cache: 'no-store', credentials: 'same-origin' })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        const avail = !!(d && d.state === 'available');
        if (d && d.local) {
          localVersion = String(d.local);
          if (d.local_build != null) localBuild = d.local_build;
          paintVersion();
        }
        const gear = $('gear');
        $('upd-dot').classList.toggle('hidden', !avail);
        gear.href = avail ? '/settings#update' : '/settings';
        const label = avail
          ? 'Einstellungen – Update verfügbar' + (d.remote ? ': ' + d.remote : '')
          : 'Einstellungen';
        gear.title = label;
        gear.setAttribute('aria-label', label);
      })
      .catch(() => {});
  }

  let defaultTg = null;
  function checkLogin() {
    fetch('/api/settings', { cache: 'no-store', credentials: 'same-origin' })
      .then((r) => {
        if (r.status === 401) {
          location.href = '/login';
          return null;
        }
        return r.ok ? r.json() : null;
      })
      .then((body) => {
        if (body && Number.isInteger(body.default_tg) && body.default_tg > 0) defaultTg = body.default_tg;
      })
      .catch(() => {});
  }

  function onMessage(msg) {
    switch (msg.type) {
      case 'state':
        st = msg;
        stAt = performance.now();
        if (typeof st.tg === 'number') {
          if (tgSeen !== null && tgSeen !== st.tg) prevTg = tgSeen;
          tgSeen = st.tg;
        }
        if (st.tg_name) names.set(st.tg, st.tg_name);
        if (st.tg_names && typeof st.tg_names === 'object') {
          for (const k of Object.keys(st.tg_names)) {
            if (st.tg_names[k]) names.set(Number(k), String(st.tg_names[k]));
          }
        }
        if ($('fav-dialog').open) renderFavs();
        configureRx();
        emit('state', st);
        if (echotest) {
          echotest = false;
          history.replaceState(null, '', '/');
          send({ cmd: 'select_tg', tg: ECHO_TG });
          showNotice('Echotest: TG ' + ECHO_TG + ' – kurz sprechen, danach hörst du dich selbst.');
        }
        render();
        serialApplyOutputs();
        serialFlushAfterSstv();
        break;
      case 'active':
        activeItems = Array.isArray(msg.items) ? msg.items : [];
        rememberNames(activeItems);
        renderActive();
        renderBuddyBar();
        renderBuddyList();
        paintMonitorLeds();
        if (bhCall) send({ cmd: 'buddy_heard', call: bhCall });  // offenes Fenster mitführen
        serialApplyOutputs();
        emit('active', activeItems);
        break;
      case 'tglist': {
        const items = Array.isArray(msg.items) ? msg.items : [];
        for (const it of items) {
          if (Array.isArray(it) && typeof it[0] === 'number' && it[1]) names.set(it[0], String(it[1]));
        }
        emit('tglist', items);
        buddyListKey = '';
        renderBuddyList();
        break;
      }
      case 'lastheard':
        lhItems = Array.isArray(msg.items) ? msg.items : [];
        rememberNames(lhItems);
        renderLastheard();
        renderMonitor();
        break;
      case 'notice':
        if (msg.text) showNotice(String(msg.text));
        emit('notice', msg);
        if (msg.ptt_refused && pttDown && !txConfirmed()) {
          // Abgelehnt: nichts senden, wieder Empfang anzeigen
          pttRefused = true;
          if (txNode) txNode.port.postMessage({ active: false });
          render();
        }
        break;
      case 'tg_stations':
        renderTgStations(msg);
        break;
      case 'last_active':
        noteLastActive(msg);
        break;
      case 'buddy_online':
        buddyOnline = new Set(Array.isArray(msg.calls) ? msg.calls : []);
        renderBuddyList();
        if (bhCall) send({ cmd: 'buddy_heard', call: bhCall });
        break;
      case 'buddy_heard':
        renderBuddyHeard(msg);
        break;
      default:
        break;
    }
  }

  function onAudio(buf) {
    if (!(buf instanceof ArrayBuffer) || buf.byteLength < 2) return;
    const pcm = new Int16Array(buf, 0, buf.byteLength >> 1);
    if (hooks.audio.length) emit('audio', pcm.slice());   // Kopie: buf geht an den Worklet
    let sum = 0;
    let peak = 0;
    for (let i = 0; i < pcm.length; i++) {
      const s = pcm[i] / 32768;
      sum += s * s;
      const a = Math.abs(s);
      if (a > peak) peak = a;
    }
    const rms = Math.sqrt(sum / pcm.length);
    if (pttDown && !pttRefused) return;   // Halbduplex: während der eigenen Sendung kein Empfang
    rxLevel = Math.max(rxLevel, rms);
    rxPeak = Math.max(rxPeak, peak);
    if (audioStarted && rxNode) rxNode.port.postMessage(buf, [buf]);
  }

  // --- Anzeige -------------------------------------------------------------
  function txElapsed() {
    if (!st || !st.tx || !st.tx.active) return 0;
    return st.tx.elapsed_s + (performance.now() - stAt) / 1000;
  }
  function rxElapsed() {
    const t = st && st.talker;
    if (!t || typeof t.elapsed_s !== 'number') return null;
    return t.elapsed_s + (performance.now() - stAt) / 1000;
  }
  function txConfirmed() {
    return !!(st && st.tx && st.tx.active && st.tx.owner_is_me);
  }
  // Rote Sendeanzeige nur, wenn der Dienst eine Sendung meldet (eigene oder anderes Gerät).
  function txView() {
    return !!(st && st.tx && st.tx.active);
  }
  // Taste gedrückt, Bestätigung des Dienstes steht noch aus (neutrale Anzeige).
  function txPending() {
    if (!pttDown || pttRefused || txConfirmed() || txView()) return false;
    return !pttSent || performance.now() - pttSentAt < TX_GRACE_MS;
  }

  function scanLine(scan) {
    if (!scan || !scan.enabled) return 'SUCHLAUF AUS';
    if (scan.holding_tg !== null && scan.holding_tg !== undefined) {
      if (scan.remaining_s !== null && scan.remaining_s !== undefined) {
        return 'SUCHLAUF AN · TG ' + scan.holding_tg + ' · weiter in ' + Math.ceil(scan.remaining_s) + ' s';
      }
      return 'SUCHLAUF AN · hält TG ' + scan.holding_tg;
    }
    return 'SUCHLAUF AN · Haltezeit ' + scan.hold_s + ' s';
  }

  function render() {
    // Kopfzeile
    const head = $('head');
    const dot = $('dot');
    const status = $('status');
    if (!wsOpen) {
      head.classList.add('offline');
      dot.className = 'dot warn';
      status.textContent = 'Keine Verbindung zum Dienst – neuer Versuch …';
      status.title = '';
    } else {
      head.classList.remove('offline');
      const s = st ? st.state : '';
      const call = st && st.callsign ? st.callsign : '';
      if (s === 'verbunden') {
        dot.className = 'dot ok';
        // Die grüne LED zeigt die Verbindung, sichtbar bleibt nur das Rufzeichen.
        status.textContent = call;
        status.title = 'verbunden' + (call ? ' · ' + call : '');
      } else if (s === 'verbinde') {
        dot.className = 'dot warn';
        status.textContent = (st && st.status_text) || 'Verbinde …';
        status.title = '';
      } else if (s === 'getrennt') {
        dot.className = 'dot bad';
        status.textContent = 'Getrennt';
        status.title = '';
      } else {
        dot.className = 'dot bad';
        status.textContent = (st && st.status_text) || 'Getrennt';
        status.title = '';
      }
      head.title = st && st.server ? 'Server: ' + st.server : '';
    }
    // Ein/Aus-Knopf der Reflektor-Verbindung
    const linkOn = !st || st.link !== false;
    const lb = $('link');
    lb.classList.toggle('on', linkOn);
    lb.disabled = !wsOpen;
    lb.setAttribute('aria-pressed', String(linkOn));
    const lt = linkOn ? 'Verbindung zum Funknetz ausschalten' : 'Verbindung zum Funknetz einschalten';
    lb.title = lt;
    lb.setAttribute('aria-label', lt);
    if (wsOpen && !linkOn) {
      dot.className = 'dot bad';
      status.textContent = 'Getrennt';
      status.title = 'Verbindung ausgeschaltet';
    }

    // Display
    const tx = txView();
    const pending = txPending();
    $('display').classList.toggle('tx', tx);
    $('display').classList.toggle('pending', pending);
    const pre = rcPreview && !tx && !pending ? rcPreview : null;
    $('display').classList.toggle('preview', !!pre);
    if (pre) {
      const nm = tgName(pre.tg);
      $('d-tg').textContent = 'TG ' + pre.tg + ' ?';
      $('d-name').textContent = (nm ? nm + ' · ' : '') + 'F-1 = wechseln';
    } else {
      $('d-tg').textContent = st && st.tg ? 'TG ' + st.tg : 'TG –';
      $('d-name').textContent = st ? (st.tg_name || '') : '';
    }
    const mine = txConfirmed();
    const call = st && st.callsign ? st.callsign : '';
    if (tx) {
      $('d-call').textContent = mine ? '▶ SENDE · ' + call : '▶ SENDET · anderes Gerät';
      $('d-op').textContent = '';
    } else if (pending) {
      $('d-call').textContent = '… warte auf Sendefreigabe';
      $('d-op').textContent = '';
    } else if (st && st.talker && st.talker.call) {
      $('d-call').textContent = '◀ ' + st.talker.call;
      fillStation($('d-op'), st.talker);
    } else {
      $('d-call').textContent = '';
      $('d-op').textContent = '';
    }
    renderLine();
    renderEye();
    renderHistory();
    renderLastheard();
    renderBuddyBar();
    renderBuddyList();

    // Tasten
    const scanOn = !!(st && st.scan && st.scan.enabled);
    $('k-scan').setAttribute('aria-pressed', scanOn ? 'true' : 'false');
    $('k-scan').textContent = scanOn ? 'Suchlauf an' : 'Suchlauf';
    const recOn = !!(st && st.rec && st.rec.on);
    if ($('k-rec')) {
      $('k-rec').setAttribute('aria-pressed', recOn ? 'true' : 'false');
      $('k-rec').setAttribute('aria-label', recOn ? 'Aufnahme an' : 'Aufnahme');
      $('k-rec').title = recOn ? 'Aufnahme an' : 'Gespräch auf der aktuellen TG aufnehmen';
    }
    if ($('rec-stop')) $('rec-stop').classList.toggle('hidden', !(st && st.rec && st.rec.play));
    const ptt = $('ptt');
    ptt.disabled = !wsOpen;
    ptt.classList.toggle('on', pttDown);
    const pttLabel = $('ptt-label');
    if (pttLabel) pttLabel.textContent = pttDown && mine ? 'SENDET' : 'SENDEN';

    // eigene TG in „Jetzt aktiv“ hervorheben
    const cur = st ? st.tg : null;
    for (const b of $('active').querySelectorAll('button[data-tg]')) {
      b.classList.toggle('own', Number(b.dataset.tg) === cur);
    }
    rcLeds();
    serialApplyOutputs();
  }

  // --- Auge: Stationen auf der eingestellten TG -----------------------------
  let eyeCount = null;
  function renderEye() {
    const n = st && typeof st.tg_count === 'number' ? st.tg_count : null;
    $('eye-n').textContent = n === null ? '–' : String(n);
    const tg = st && st.tg ? st.tg : null;
    $('eye').disabled = !tg;
    // Fenster offen: bei geänderter Zahl oder TG neu anfordern
    const dlg = $('st-dialog');
    const key = tg + ':' + n + ':' + (st ? st.tg_listeners : 0);
    if (dlg.open && eyeCount !== key) send({ cmd: 'tg_stations' });
    eyeCount = key;
  }
  // hover = true: Maus über dem Auge – Fenster ohne Abdunkeln direkt unter dem
  // Auge, schließt beim Verlassen. Klick/Tippen: normales Fenster (modal).
  let stModal = false;
  function openStations(hover) {
    const dlg = $('st-dialog');
    if (dlg.open) {
      if (hover || stModal) return;
      dlg.close();  // per Hover offen, jetzt geklickt: als festes Fenster öffnen
    }
    $('st-title').textContent = 'Stationen auf TG ' + (st && st.tg ? st.tg : '–');
    $('st-list').textContent = '';
    $('st-mon').textContent = '';
    for (const id of ['st-empty', 'st-wait', 'st-here-title', 'st-mon-title']) $(id).classList.add('hidden');
    if (hover && typeof dlg.show === 'function') {
      const r = $('eye').getBoundingClientRect();
      const w = Math.min(window.innerWidth * 0.94, 420);
      const left = Math.max(8, Math.min(r.right - w, window.innerWidth - w - 8));
      dlg.style.left = left + 'px';
      dlg.style.top = (r.bottom + 6) + 'px';
      dlg.classList.add('hover');
      stModal = false;
      dlg.show();
      if (document.activeElement === $('st-close')) $('st-close').blur();  // kein Fokusrahmen beim Hover
    } else if (typeof dlg.showModal === 'function') {
      stModal = true;
      dlg.showModal();
    } else {
      stModal = true;
      dlg.setAttribute('open', '');
    }
    send({ cmd: 'tg_stations' });
  }
  const HOVER_OPEN_MS = 250;
  const HOVER_CLOSE_MS = 300;
  let hoverOpenT = 0;
  let hoverCloseT = 0;
  function setupEyeHover() {
    const eye = $('eye');
    const dlg = $('st-dialog');
    const isMouse = (e) => e.pointerType === 'mouse';
    const keep = () => { clearTimeout(hoverCloseT); };
    const leave = (e) => {
      if (!isMouse(e)) return;
      clearTimeout(hoverOpenT);
      if (dlg.open && !stModal) {
        clearTimeout(hoverCloseT);
        hoverCloseT = setTimeout(() => { if (!stModal) dlg.close(); }, HOVER_CLOSE_MS);
      }
    };
    eye.addEventListener('pointerenter', (e) => {
      if (!isMouse(e) || eye.disabled) return;
      keep();
      clearTimeout(hoverOpenT);
      hoverOpenT = setTimeout(() => openStations(true), HOVER_OPEN_MS);
    });
    eye.addEventListener('pointerleave', leave);
    dlg.addEventListener('pointerenter', (e) => { if (isMouse(e)) keep(); });
    dlg.addEventListener('pointerleave', leave);
    dlg.addEventListener('close', () => {
      stModal = false;
      dlg.classList.remove('hover');
      dlg.style.left = '';
      dlg.style.top = '';
    });
  }
  function renderTgStations(msg) {
    const items = Array.isArray(msg.items) ? msg.items : [];
    const nm = tgName(msg.tg);
    $('st-title').textContent = items.length + ' Station' + (items.length === 1 ? '' : 'en') +
      ' auf TG ' + msg.tg + (nm ? ' ' + nm : '');
    if (msg.known === false) $('st-title').textContent = 'Stationen auf TG ' + msg.tg;
    $('st-here-title').textContent = 'Auf dieser TG eingestellt: ' + items.length;
    $('st-here-title').classList.toggle('hidden', !items.length);
    fillStations($('st-list'), items);
    $('st-empty').classList.toggle('hidden', items.length > 0 || msg.known === false);
    $('st-wait').classList.toggle('hidden', msg.known !== false);
    const mon = Array.isArray(msg.listeners) ? msg.listeners : [];
    $('st-mon-title').textContent = 'Hören im Monitor mit: ' + mon.length;
    $('st-mon-title').classList.toggle('hidden', !mon.length);
    fillStations($('st-mon'), mon);
  }
  function fillStations(ul, items) {
    ul.textContent = '';
    for (const it of items) {
      const li = el('li', it.own ? 'own' : '');
      const top = el('div', 'st-top');
      top.appendChild(el('span', 'st-call', it.call || '?'));
      if (it.name) top.appendChild(document.createTextNode(' ' + it.name));
      if (it.own) top.appendChild(document.createTextNode(' (ich)'));
      li.appendChild(top);
      const dist = el('span', 'st-dist',
        typeof it.distance_km === 'number' && isFinite(it.distance_km) ? fmtKm(it.distance_km) : '–');
      li.appendChild(dist);
      li.appendChild(el('div', 'st-sub', [it.location, it.locator].filter(Boolean).join(' · ')));
      ul.appendChild(li);
    }
  }

  // --- Auge in der Buddy-Liste: wann und wo zuletzt gesprochen --------------
  // Maus darüber: schwebendes Fenster am Auge. Klick/Tippen: festes Fenster.
  let bhCall = '';
  let bhModal = false;
  let bhKey = '';
  let bhOpenT = 0;
  let bhCloseT = 0;
  function buddyEyeOf(call) {
    for (const b of $('buddy-items').querySelectorAll('.buddy-eye')) if (b.dataset.call === call) return b;
    return null;
  }
  function stopBuddyHover() {
    clearTimeout(bhOpenT);
    clearTimeout(bhCloseT);
    bhCloseT = 0;
  }
  function openBuddyHeard(call, hover) {
    stopBuddyHover();
    const dlg = $('bh-dialog');
    if (hover && (bhModal || isTyping(document.activeElement))) return;  // Eingabe nicht unterbrechen
    const eye = buddyEyeOf(call);
    if (hover && !eye) return;
    closeBuddyHeard();  // schwebend offen, jetzt geklickt oder anderer Buddy
    bhCall = call;
    const name = buddyNameOf(call).trim();
    $('bh-title').textContent = call + (name ? ' ' + name : '');
    $('bh-online').textContent = '';
    $('bh-list').textContent = '';
    bhKey = '';
    $('bh-empty').classList.add('hidden');
    if (hover && typeof dlg.show === 'function') {
      const r = eye.getBoundingClientRect();
      const w = Math.min(window.innerWidth * 0.94, 420);
      const below = window.innerHeight - r.bottom;
      const up = below < 300 && r.top > below;  // die Liste steht oft ganz unten
      dlg.style.left = Math.max(8, Math.min(r.right - w, window.innerWidth - w - 8)) + 'px';
      dlg.style.top = up ? 'auto' : (r.bottom + 6) + 'px';
      dlg.style.bottom = up ? (window.innerHeight - r.top + 6) + 'px' : 'auto';
      $('bh-scroll').style.maxHeight = Math.max(80, Math.min(460, (up ? r.top : below) - 50)) + 'px';
      dlg.classList.add('hover');
      dlg.show();
      if (document.activeElement === $('bh-close')) $('bh-close').blur();
    } else {
      bhModal = true;
      if (typeof dlg.showModal === 'function') dlg.showModal();
      else dlg.setAttribute('open', '');
    }
    send({ cmd: 'buddy_heard', call: call });
  }
  function resetBuddyHeard() {
    const dlg = $('bh-dialog');
    bhModal = false;
    bhCall = '';
    dlg.classList.remove('hover');
    dlg.style.left = dlg.style.top = dlg.style.bottom = '';
    $('bh-scroll').style.maxHeight = '';
  }
  function closeBuddyHeard() {
    const dlg = $('bh-dialog');
    if (dlg.open) dlg.close();
    resetBuddyHeard();
  }
  function setupBuddyHeard() {
    const dlg = $('bh-dialog');
    const leave = () => {
      clearTimeout(bhOpenT);
      if (dlg.open && !bhModal && !bhCloseT) {
        bhCloseT = setTimeout(() => { bhCloseT = 0; if (!bhModal) closeBuddyHeard(); }, HOVER_CLOSE_MS);
      }
    };
    // Am Dokument, weil die Zeilen der Liste laufend neu entstehen
    document.addEventListener('pointerover', (e) => {
      if (e.pointerType !== 'mouse' || !e.target.closest) return;
      const eye = e.target.closest('.buddy-eye');
      if (!eye && !dlg.contains(e.target)) { leave(); return; }
      stopBuddyHover();
      if (!eye || (dlg.open && (bhModal || bhCall === eye.dataset.call))) return;
      const call = eye.dataset.call;
      bhOpenT = setTimeout(() => openBuddyHeard(call, true), HOVER_OPEN_MS);
    });
    document.documentElement.addEventListener('pointerleave', (e) => {
      if (e.pointerType === 'mouse') leave();
    });
    $('bh-close').addEventListener('click', closeBuddyHeard);
    $('bh-scroll').addEventListener('click', (e) => {
      const b = e.target.closest('.bh-tg');
      if (!b || b.disabled) return;
      closeBuddyHeard();
      send({ cmd: 'select_tg', tg: Number(b.dataset.tg) });
    });
    dlg.addEventListener('click', (e) => { if (e.target === dlg) closeBuddyHeard(); });
    dlg.addEventListener('close', () => { if (!dlg.open) resetBuddyHeard(); });
  }
  function fmtHeardAt(ts) {
    const d = new Date(ts * 1000);
    if (d.toDateString() === new Date().toDateString()) return fmtClock(ts);
    return d.toLocaleDateString(window.FMNW_LANG === 'en' ? 'en-GB' : 'de-DE',
      { day: '2-digit', month: '2-digit' }) + ' ' + fmtClock(ts);
  }
  // TG zum Anklicken: wechselt dorthin
  function buddyTgButton(tg, name) {
    const label = buddyTgLabel(tg) || name || '';
    const b = el('button', 'bh-tg');
    b.type = 'button';
    b.dataset.tg = String(tg);
    b.disabled = !!(st && st.tg === tg);
    b.title = b.disabled ? 'Du bist auf dieser TG' : 'Empfang auf diese TG stellen';
    b.appendChild(el('span', 'st-call', 'TG ' + tg));
    if (label) b.appendChild(document.createTextNode(' ' + label));
    return b;
  }
  const BH_MON_MAX = 8;
  function renderBuddyOnline(msg, at) {
    const box = $('bh-online');
    box.textContent = '';
    const list = Array.isArray(msg.stations) ? msg.stations : [];
    const head = el('div', 'bh-head');
    head.appendChild(el('span', list.length ? 'bh-on' : '', list.length ? 'Angemeldet'
      : msg.known ? 'Gerade nicht am Netz angemeldet' : 'Anmeldung wird abgefragt …'));
    const when = el('span', 'bh-at', at);
    when.dataset.at = at;
    head.appendChild(when);
    box.appendChild(head);
    for (const s of list) {
      const row = el('div', 'bh-dev');
      const top = el('div', 'bh-dev-top');
      top.appendChild(el('span', 'st-call', s.call));
      top.appendChild(s.tg ? buddyTgButton(s.tg, s.tg_name) : el('span', 'bh-none', 'keine TG gewählt'));
      row.appendChild(top);
      const mon = (Array.isArray(s.monitor) ? s.monitor : []).filter((tg) => tg !== s.tg);
      if (mon.length) {
        const more = mon.length - BH_MON_MAX;
        row.appendChild(el('div', 'bh-sub', 'Monitor: ' + mon.slice(0, BH_MON_MAX).join(', ')
          + (more > 0 ? ' +' + more : '')));
      }
      const info = [s.location, s.sw].filter(Boolean).join(' · ');
      if (info) row.appendChild(el('div', 'bh-sub', info));
      box.appendChild(row);
    }
  }
  function renderBuddyHeard(msg) {
    if (!$('bh-dialog').open || msg.call !== bhCall) return;
    const items = Array.isArray(msg.items) ? msg.items : [];
    const at = typeof msg.age_s === 'number' ? 'Stand ' + fmtClock(Date.now() / 1000 - msg.age_s) : '';
    // Nur bei neuem Inhalt neu aufbauen, sonst ginge ein Klick auf die TG verloren
    const key = JSON.stringify([msg.known, msg.stations, items, st && st.tg]);
    if (key === bhKey) {
      const old = $('bh-online').querySelector('.bh-at');
      if (old && old.dataset.at !== at) { old.dataset.at = at; old.textContent = at; }
      return;
    }
    bhKey = key;
    renderBuddyOnline(msg, at);
    const ul = $('bh-list');
    ul.textContent = '';
    for (const it of items) {
      const li = el('li');
      const top = el('div', 'st-top');
      top.appendChild(buddyTgButton(it.tg, it.tg_name));
      li.appendChild(top);
      li.appendChild(el('span', 'st-dist', fmtHeardAt(it.ts)));
      // Mit welcher Station, wenn der Buddy ohne Zusatz eingetragen ist
      if (it.call && it.call.toUpperCase() !== msg.call) li.appendChild(el('div', 'st-sub', it.call));
      ul.appendChild(li);
    }
    $('bh-empty').classList.toggle('hidden', items.length > 0);
  }

  // --- Historie: letzte 4 Durchgänge auf der eingestellten TG ---------------
  const HIST_ROWS = 6;
  let histKey = '';
  function renderHistory() {
    const items = st && Array.isArray(st.history) ? st.history.slice(0, HIST_ROWS) : [];
    const tg = st && st.tg ? st.tg : null;
    const keyItems = items.map((it) => it && it.talking ? Object.assign({}, it, { duration: 0 }) : it);
    const key = tg + '|' + JSON.stringify(keyItems) + '|' + JSON.stringify(st ? [st.buddies, st.buddy_switch, st.buddy_names] : null);
    if (key === histKey) return;
    histKey = key;
    const histLabel = document.querySelector('#hist-title .hist-title-text');
    if (histLabel) histLabel.textContent = tg ? 'Zuletzt auf TG ' + tg : 'Zuletzt auf dieser TG';
    const ol = $('hist-list');
    ol.textContent = '';
    if (!items.length) {
      const li = el('li', 'blank');
      li.appendChild(el('span', 'h-time', ''));
      li.appendChild(el('span', 'h-main', 'Noch nichts gehört.'));
      li.appendChild(el('span', 'h-right'));
      ol.appendChild(li);
    }
    for (let i = 0; i < items.length; i++) {
      const it = items[i];
      const li = el('li', (it.own ? 'own' : '') + (it.talking ? ' talking' : ''));
      li.appendChild(el('span', 'h-time', it.ts ? fmtClock(it.ts) : ''));
      const main = el('div', 'h-main');
      const top = el('div', 'h-top');
      top.appendChild(el('b', '', it.call || '?'));
      const buddyName = it.own ? '' : buddyListName(it.call);
      const shownName = buddyName || it.name || '';
      if (shownName) top.appendChild(el('span', buddyName ? 'h-buddy-name' : '', ' ' + shownName));
      if (it.own) top.appendChild(document.createTextNode(' (ich)'));
      main.appendChild(top);
      const sub = [];
      if (it.location) sub.push(it.location);
      if (typeof it.distance_km === 'number' && isFinite(it.distance_km)) sub.push(fmtKm(it.distance_km));
      if (it.locator) sub.push(it.locator);
      main.appendChild(el('div', 'h-sub', sub.join(' · ')));
      li.appendChild(main);
      const right = el('span', 'h-right');
      const dur = el('span', 'h-dur', fmtDur(it.talking && it.ts ? (Date.now() / 1000 - it.ts) : (it.duration || 0)));
      if (it.talking && it.ts) dur.dataset.since = String(it.ts);
      right.appendChild(dur);
      if (it.call && !it.own) {
        const level = buddyLevel(it.call);
        const bb = el('button', 'h-buddy' + (level ? ' on' : '') + (level === 2 ? ' follow' : ''), buddyMark(level));
        bb.type = 'button';
        bb.dataset.call = it.call;
        const t = buddyTitle(it.call, level);
        bb.title = t;
        bb.setAttribute('aria-label', t);
        bb.setAttribute('aria-pressed', level ? 'true' : 'false');
        right.appendChild(bb);
      }
      li.appendChild(right);
      ol.appendChild(li);
    }
  }

  // Oben links: „RX 0:12“ beim Empfang, „TX 0:05“ beim Senden;
  // unten links: Software der Gegenstation (z. B. SvxLink 1.9.99.36).
  function renderRxTx() {
    const box = $('d-rxtx');
    const sw = $('d-sw');
    let k = '';
    let t = null;
    if (txView()) {
      k = 'TX';
      t = txElapsed();
    } else if (txPending()) {
      k = 'TX';
      t = 0;
    } else if (st && st.talker && st.talker.call && !rcPreview) {
      k = 'RX';
      t = rxElapsed();
    }
    box.classList.toggle('hidden', !k);
    if (k) {
      $('d-rxtx-k').textContent = k;
      $('d-rxtx-t').textContent = t === null ? '' : fmtDur(t);
    }
    const showSw = k === 'RX' && st.talker.sw ? String(st.talker.sw) : '';
    if (sw.textContent !== showSw) {
      sw.textContent = showSw;
      sw.title = showSw ? 'Gegenstation sendet mit ' + showSw : '';
    }
  }

  function renderLine() {
    renderRxTx();
    const tx = txView();
    const line = $('d-line');
    const count = $('ptt-count');
    const maxS = st && st.tx ? st.tx.max_s : 0;
    if (tx) {
      const el_ = txElapsed();
      const rest = Math.max(0, maxS - el_);
      const mine = txConfirmed();
      line.textContent = (mine ? 'Mikrofonpegel · ' : 'Fremdsendung · ') + fmtDur(el_) +
        (maxS ? ' · noch ' + fmtDur(rest) : '');
      if (mine && maxS) {
        count.textContent = 'noch ' + fmtDur(rest) + ' Sendezeit';
        count.classList.toggle('warn', rest <= 10);
      } else {
        count.textContent = '';
        count.classList.remove('warn');
      }
    } else {
      line.textContent = st ? scanLine(st.scan) : '';
      count.textContent = '';
      count.classList.remove('warn');
    }
  }

  function renderActive() {
    const ul = $('active');
    ul.textContent = '';
    const cur = st ? st.tg : null;
    for (const it of activeItems) {
      if (typeof it.tg !== 'number') continue;
      const li = el('li');
      const b = el('button', 'row' + (it.tg === cur ? ' own' : ''));
      b.type = 'button';
      b.dataset.tg = String(it.tg);
      b.title = 'Antippen = wechseln';
      const top = el('span', 'r-top');
      const left = el('span', 'r-left');
      left.appendChild(el('b', '', String(it.tg)));
      const nm = it.tg_name || tgName(it.tg);
      if (nm) left.appendChild(document.createTextNode(' ' + nm));
      const right = el('span', 'r-right', '◀ ' + (buddyLevel(it.call) ? buddyMark(buddyLevel(it.call)) + ' ' : '') + (it.call || '?') + ' · ');
      const t = el('span', 'since', '');
      t.dataset.since = String(it.since || 0);
      right.appendChild(t);
      top.appendChild(left);
      top.appendChild(right);
      b.appendChild(top);
      const sub = el('span', 'r-sub');
      fillStation(sub, it);
      b.appendChild(sub);
      li.appendChild(b);
      ul.appendChild(li);
    }
    $('active-empty').classList.toggle('hidden', ul.children.length > 0);
    updateTimes();
  }

  function updateTimes() {
    const now = Date.now() / 1000;
    for (const t of $('active').querySelectorAll('.since')) {
      t.textContent = fmtDur(now - Number(t.dataset.since));
    }
    for (const t of $('hist-list').querySelectorAll('.h-dur[data-since]')) {
      t.textContent = fmtDur(now - Number(t.dataset.since));
    }
  }

  function monitorTalking(tg) {
    for (const it of activeItems) {
      if (it && it.tg === tg) return true;
    }
    return !!(st && st.talker && st.talker.call && st.tg === tg);
  }
  function paintMonitorLeds() {
    const ul = $('monitor');
    if (!ul) return;
    for (const b of ul.querySelectorAll('button.mon-row[data-tg]')) {
      const tg = Number(b.dataset.tg);
      const talking = monitorTalking(tg);
      if (talking) tgSeenAt.set(tg, Date.now());
      const led = b.querySelector('.mon-led');
      if (led) led.classList.toggle('on', talking);
      b.classList.toggle('talk', talking);
      const label = talking
        ? 'Auf TG ' + tg + ' wird gesprochen, Empfang auf diese TG stellen'
        : 'Empfang auf diese TG stellen';
      b.title = label;
      b.setAttribute('aria-label', label);
    }
    orderMonitorRows();
  }
  // Oben, wo gerade gesprochen wird, darunter die zuletzt aktive TG zuerst
  function orderMonitorRows() {
    const ul = $('monitor');
    if (!ul || !st || !Array.isArray(st.monitor)) return;
    const rank = new Map();
    st.monitor.forEach((tg, i) => rank.set(Number(tg), i));
    const items = [...ul.children];
    const next = items.slice().sort((a, b) => {
      const ta = Number((a.querySelector('button.mon-row[data-tg]') || { dataset: {} }).dataset.tg);
      const tb = Number((b.querySelector('button.mon-row[data-tg]') || { dataset: {} }).dataset.tg);
      const aa = monitorTalking(ta) ? 0 : 1;
      const bb = monitorTalking(tb) ? 0 : 1;
      if (aa !== bb) return aa - bb;
      const seen = aa ? (tgSeenAt.get(tb) || 0) - (tgSeenAt.get(ta) || 0) : 0;
      if (seen) return seen;
      return (rank.has(ta) ? rank.get(ta) : 999) - (rank.has(tb) ? rank.get(tb) : 999);
    });
    let same = next.length === items.length;
    if (same) {
      for (let i = 0; i < next.length; i++) {
        if (next[i] !== items[i]) { same = false; break; }
      }
    }
    if (same) return;
    const scrollTop = ul.scrollTop;
    for (const li of next) ul.appendChild(li);
    ul.scrollTop = scrollTop;
  }
  function renderMonitor() {
    const mon = st && Array.isArray(st.monitor) ? st.monitor : [];
    const monLabel = document.querySelector('#mon-sum .mon-sum-text');
    if (monLabel) monLabel.textContent = 'Monitor';
    const ul = $('monitor');
    const scrollTop = ul.scrollTop;
    ul.textContent = '';
    const cur = st ? st.tg : null;
    for (const tg of mon) {   // die Reihenfolge setzt orderMonitorRows
      const li = el('li');
      const b = el('button', 'mon-row');
      b.type = 'button';
      b.dataset.tg = String(tg);
      b.classList.toggle('on', tg === cur);
      const led = el('span', 'mon-led');
      led.setAttribute('aria-hidden', 'true');
      b.appendChild(led);
      b.appendChild(el('span', 'mono', 'TG ' + tg));
      b.appendChild(el('span', 'grow', tgName(tg)));
      li.appendChild(b);
      ul.appendChild(li);
    }
    paintMonitorLeds();
    ul.scrollTop = scrollTop;
    const favs = st && Array.isArray(st.favorites) ? st.favorites : [];
    $('favs').textContent = favs.length ? 'Favoriten (◀ TG ▶): ' + favs.join(' · ') : 'Keine Favoriten eingestellt.';
  }

  function renderLastheard() {
    const ul = $('lastheard');
    ul.textContent = '';
    for (const it of lhItems) {
      const li = el('li', 'lh-row');
      const top = el('div', 'lh-top');
      top.appendChild(el('span', 'mono', it.ts ? fmtClock(it.ts) : ''));
      const nm = it.tg_name || tgName(it.tg);
      top.appendChild(el('span', 'grow', (it.call || '?') + ' · TG ' + it.tg + (nm ? ' ' + nm : '')));
      top.appendChild(el('span', 'mono', fmtDur(it.duration || 0)));
      if (it.call) {
        const level = buddyLevel(it.call);
        const bb = el('button', 'h-buddy lh-buddy' + (level ? ' on' : '') + (level === 2 ? ' follow' : ''), buddyMark(level));
        bb.type = 'button';
        bb.dataset.call = it.call;
        const t = buddyTitle(it.call, level);
        bb.title = t;
        bb.setAttribute('aria-label', t);
        bb.setAttribute('aria-pressed', level ? 'true' : 'false');
        top.appendChild(bb);
      }
      li.appendChild(top);
      const sub = el('div', 'lh-sub');
      fillStation(sub, it);
      li.appendChild(sub);
      ul.appendChild(li);
    }
    $('lh-empty').classList.toggle('hidden', ul.children.length > 0);
  }

  let lastStatic = '';
  function tick() {
    renderLine();
    updateTimes();
    // Wartezustand endet ohne Bestätigung nach TX_GRACE_MS: zurück auf Empfang
    const d = $('display');
    if (rcPreview && performance.now() > rcPreview.until) {
      rcPreview = null;
      render();
    }
    if (d.classList.contains('tx') !== txView()
        || d.classList.contains('pending') !== txPending()) render();
    const key = st ? JSON.stringify([st.monitor, st.favorites, st.tg, st.tg_name]) : '';
    if (key !== lastStatic) {
      lastStatic = key;
      renderMonitor();
    }
    renderBuddyList();
    paintMonitorLeds();
  }

  // Pegelbalken
  function meterPct(rms) {
    if (rms <= 0.0001) return 0;
    const db = 20 * Math.log10(rms);
    return Math.max(0, Math.min(100, (db + 50) * 2));
  }
  function peakPct(peak) {
    if (peak <= 0.0001) return 0;
    if (peak >= 0.99) return 100;
    const db = 20 * Math.log10(peak);
    return Math.max(0, Math.min(100, (db + 50) * 2));
  }
  const BAR_FALL = 0.93;
  const PEAK_FALL = 0.992;
  let volMicPeak = 0;
  let volMicPeakColor = '#2fbf55';
  let volMicShown = 0;
  let volRxShown = 0;
  function peakZoneColor(pct) {
    if (pct >= 88.889) return '#d63a3a';
    if (pct >= 66.667) return '#e0b400';
    return '#2fbf55';
  }
  function holdFall(shown, target, fall) {
    if (target >= shown) return target;
    return Math.max(target, shown * fall);
  }
  function sampleMicLevel() {
    if (!micAnalyser || !micBuf || !micStream) return 0;
    micAnalyser.getFloatTimeDomainData(micBuf);
    let peak = 0;
    for (let i = 0; i < micBuf.length; i++) {
      const a = Math.abs(micBuf[i]);
      if (a > peak) peak = a;
    }
    return peak;
  }
  function paintVolMeter(barId, pct) {
    const bar = $(barId);
    if (!bar) return;
    bar.style.width = pct.toFixed(1) + '%';
    const meter = bar.parentElement;
    if (meter) meter.setAttribute('aria-valuenow', String(Math.round(pct)));
  }
  function paintMicPeak(peakId, pct, color) {
    const peak = $(peakId);
    if (!peak) return;
    peak.style.left = pct.toFixed(1) + '%';
    if (color) peak.style.background = color;
    peak.hidden = pct < 0.5;
  }
  function paintVolMeters() {
    const dlg = $('vol-dialog');
    if (!dlg || !dlg.open) {
      volMicPeak = 0;
      volMicPeakColor = '#2fbf55';
      volMicShown = 0;
      volRxShown = 0;
      return;
    }
    volRxShown = holdFall(volRxShown, peakPct(rxPeak), BAR_FALL);
    paintVolMeter('vol-rx-meter', volRxShown);
    const micPct = peakPct(sampleMicLevel());
    volMicShown = holdFall(volMicShown, micPct, BAR_FALL);
    paintVolMeter('vol-mic-meter', volMicShown);
    if (micPct > volMicPeak) {
      volMicPeak = micPct;
      volMicPeakColor = peakZoneColor(micPct);
    } else {
      volMicPeak = Math.max(micPct, volMicPeak * PEAK_FALL);
    }
    paintMicPeak('vol-mic-peak', volMicPeak, volMicPeakColor);
  }
  function animate() {
    const level = (txConfirmed() || txPending()) ? micLevel : rxLevel;
    $('d-meter').style.width = meterPct(level).toFixed(1) + '%';
    paintVolMeters();
    rxLevel *= 0.88;
    rxPeak *= 0.88;
    micLevel *= 0.88;
    requestAnimationFrame(animate);
  }

  // --- Ton ---------------------------------------------------------------
  function configureRx() {
    if (!rxNode || !st) return;
    if (st.rx_buffer_ms !== rxBufferMs) {
      rxBufferMs = st.rx_buffer_ms;
      rxNode.port.postMessage({ type: 'config', bufferMs: rxBufferMs });
    }
  }

  function flushRx() {
    rxLevel = 0;
    rxPeak = 0;
    if (rxNode) rxNode.port.postMessage({ type: 'flush' });
  }

  // --- Gerätewahl (Mikrofon/Lautsprecher) --------------------------------
  const LS_MIC = 'fmnw-mic';
  const LS_SPK = 'fmnw-spk';
  const TXT_NO_SINK = 'Lautsprecher-Auswahl wird von diesem Browser nicht unterstützt – Ausgabe über das Systemgerät.';
  let micStream = null;
  let micSource = null;
  let micGain = null;
  let micAnalyser = null;
  let micBuf = null;
  let sinkMode = '';        // 'context' | 'element' | ''
  let sinkAudio = null;     // <audio> bei sinkMode 'element'
  let devLabelled = false;  // Gerätenamen sichtbar = Mikrofon bereits erlaubt

  function lsGet(k) {
    try { return localStorage.getItem(k) || ''; } catch (e) { return ''; }
  }
  function lsSet(k, v) {
    try {
      if (v) localStorage.setItem(k, v); else localStorage.removeItem(k);
    } catch (e) { /* ohne Speicher */ }
  }

  function detectSinkMode() {
    if (typeof AudioContext !== 'undefined' && 'setSinkId' in AudioContext.prototype) return 'context';
    if (typeof HTMLMediaElement !== 'undefined' && 'setSinkId' in HTMLMediaElement.prototype) return 'element';
    return '';
  }

  function fillSelect(sel, devices, saved, fallbackName) {
    const keep = sel.value;
    sel.textContent = '';
    const def = el('option', '', 'Standard');
    def.value = '';
    sel.appendChild(def);
    let n = 0;
    for (const d of devices) {
      if (d.deviceId === 'default' || !d.deviceId) continue;
      n++;
      const o = el('option', '', d.label || (fallbackName + ' ' + n));
      o.value = d.deviceId;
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
    devLabelled = labelled;
    const savedMic = lsGet(LS_MIC);
    const savedSpk = lsGet(LS_SPK);
    if ($('vol-mic-sel')) fillSelect($('vol-mic-sel'), ins, savedMic, 'Mikrofon');
    if ($('vol-spk-sel')) fillSelect($('vol-spk-sel'), outs, savedSpk, 'Lautsprecher');
    // Verschwundene Geräte nur nach der Freigabe erkennbar (vorher keine IDs/Namen)
    if (labelled && savedMic && !ins.some((d) => d.deviceId === savedMic)) {
      lsSet(LS_MIC, '');
      showNotice('Gespeichertes Mikrofon nicht gefunden – Standard wird verwendet.');
      if (micStream) openMic('').catch(() => showMicError(true));
    }
    if (labelled && savedSpk && sinkMode && !outs.some((d) => d.deviceId === savedSpk)) {
      lsSet(LS_SPK, '');
      showNotice('Gespeicherter Lautsprecher nicht gefunden – Standard wird verwendet.');
      if (audioStarted) applySink('');
    }
  }

  async function applySink(id) {
    try {
      if (sinkMode === 'context' && ctx) await ctx.setSinkId(id);
      else if (sinkMode === 'element' && sinkAudio) await sinkAudio.setSinkId(id);
      return true;
    } catch (e) {
      if (id) {
        lsSet(LS_SPK, '');
        showNotice('Lautsprecher nicht verfügbar – Standard wird verwendet.');
        return applySink('');
      }
      return false;
    }
  }

  let micPrefs = { echoCancellation: true, noiseSuppression: true, autoGainControl: true,
                   highpassHz: 80, lowpassHz: 7000 };

  async function loadMicPrefs() {
    if (window.FMNW_AUDIO) return window.FMNW_AUDIO.effective();
    return { echoCancellation: true, noiseSuppression: true, autoGainControl: true,
             highpassHz: 80, lowpassHz: 7000 };
  }

  function applyToneFilter(prefs) {
    const p = window.FMNW_AUDIO ? window.FMNW_AUDIO.normalize(prefs || {}) : {
      highpassHz: 80, lowpassHz: 7000,
    };
    const msg = { type: 'filter', highpass: p.highpassHz, lowpass: p.lowpassHz };
    if (txNode) txNode.port.postMessage(msg);
    if (rxNode) rxNode.port.postMessage(msg);
    applyTxEq();
    applyTxDyn();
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

  function micFlagsSame(a, b) {
    return !!a.echoCancellation === !!b.echoCancellation
      && !!a.noiseSuppression === !!b.noiseSuppression
      && !!a.autoGainControl === !!b.autoGainControl;
  }

  // Öffnet das Mikrofon (id '' = Standard) und ersetzt die bisherige Quelle.
  async function openMic(id) {
    const prefs = await loadMicPrefs();
    micPrefs = prefs;
    const base = {
      echoCancellation: prefs.echoCancellation !== false,
      noiseSuppression: prefs.noiseSuppression !== false,
      autoGainControl: prefs.autoGainControl !== false,
    };
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: id ? Object.assign({ deviceId: { exact: id } }, base) : base,
      });
    } catch (e) {
      if (!id || e.name === 'NotAllowedError' || e.name === 'SecurityError') throw e;
      lsSet(LS_MIC, '');
      showNotice('Gespeichertes Mikrofon nicht gefunden – Standard wird verwendet.');
      stream = await navigator.mediaDevices.getUserMedia({ audio: base });
    }
    if (!txNode) {
      const node = new AudioWorkletNode(ctx, 'tx-capture', {
        numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [1],
        channelCount: 1, channelCountMode: 'explicit', channelInterpretation: 'speakers',
      });
      node.port.onmessage = (ev) => onMicBlock(ev.data);
      const mute = ctx.createGain();
      mute.gain.value = 0;      // hält den Knoten aktiv, ohne Mithören
      node.connect(mute);
      mute.connect(ctx.destination);
      micAnalyser = ctx.createAnalyser();
      micAnalyser.fftSize = 256;
      micAnalyser.smoothingTimeConstant = 0;
      micBuf = new Float32Array(micAnalyser.fftSize);
      txNode = node;
      applyToneFilter(prefs);
      applyTxEq();
      applyTxDyn();
    }
    if (micSource) micSource.disconnect();
    if (micStream) micStream.getTracks().forEach((t) => t.stop());
    micStream = stream;
    micSource = ctx.createMediaStreamSource(stream);
    if (!micGain) {
      micGain = ctx.createGain();
      micGain.connect(txNode);
      // Nach Hochpass, EQ, Noise Gate und Kompressor, damit die Anzeige
      // bei geschlossenem Gate keinen Ausschlag mehr zeigt.
      txNode.connect(micAnalyser);
    }
    micGain.gain.value = micGainValue();
    micSource.connect(micGain);
    showMicError(false);
    return true;
  }

  function startAudio() {
    if (startPromise) return startPromise;
    startPromise = (async () => {
      try {
        try {
          ctx = new AudioContext({ sampleRate: 48000, latencyHint: 'interactive' });
        } catch (e) {
          ctx = new AudioContext();
        }
        ctx.addEventListener('statechange', updateMute);
        updateMute();
        if (!ctx.audioWorklet) throw new Error('AudioWorklet fehlt – Seite über https:// öffnen');
        await ctx.audioWorklet.addModule('/static/rx-worklet.js');
        await ctx.audioWorklet.addModule('/static/tx-worklet.js?v=gate2');
        gain = ctx.createGain();
        gain.gain.value = rxGain();
        recGain = ctx.createGain();
        recGain.gain.value = savedVol() / 100;
        if (sinkMode === 'element') {
          // Ausgabe über ein <audio>-Element, dessen Ausgabegerät wählbar ist
          const dest = ctx.createMediaStreamDestination();
          gain.connect(dest);
          recGain.connect(dest);
          sinkAudio = new Audio();
          sinkAudio.autoplay = true;
          sinkAudio.srcObject = dest.stream;
          sinkAudio.play().catch(() => {});
        } else {
          gain.connect(ctx.destination);
          recGain.connect(ctx.destination);
        }
        rxNode = new AudioWorkletNode(ctx, 'rx-player', {
          numberOfInputs: 0, numberOfOutputs: 1, outputChannelCount: [1],
        });
        rxNode.connect(gain);
        rxBufferMs = null;
        configureRx();
        applyToneFilter(await loadMicPrefs());
        // Nicht auf resume() warten: ohne Nutzeraktion bleibt es ggf. offen,
        // bis der erste Klick/Tastendruck den Ton freigibt (unlockAudio).
        ctx.resume().catch(() => {});
        audioStarted = true;
        updateMute();
        const spk = lsGet(LS_SPK);
        if (spk && sinkMode) await applySink(spk);
      } catch (e) {
        showNotice('Ton konnte nicht gestartet werden: ' + (e && e.message ? e.message : e));
      }
    })();
    return startPromise;
  }

  function micAvailable() {
    return window.isSecureContext && navigator.mediaDevices &&
      typeof navigator.mediaDevices.getUserMedia === 'function';
  }

  function ensureMic() {
    if (!micAvailable()) {
      showMicError(true);
      return Promise.resolve(false);
    }
    if (micPromise) return micPromise;
    micPromise = (async () => {
      try {
        await startAudio();
        if (!audioStarted) return false;
        const prefs = await loadMicPrefs();
        applyToneFilter(prefs);
        if (txNode && micStream && (!window.FMNW_AUDIO || micFlagsSame(prefs, micPrefs))) {
          micPrefs = prefs;
          return true;
        }
        await openMic(lsGet(LS_MIC));
        refreshDevices();
        return true;
      } catch (e) {
        showMicError(true);
        return false;
      } finally {
        micPromise = null;
      }
    })();
    return micPromise;
  }

  function setupDevices() {
    sinkMode = detectSinkMode();
    if (!sinkMode && $('vol-spk-sel')) {
      $('vol-spk-sel').disabled = true;
      if ($('vol-spk-note')) {
        $('vol-spk-note').textContent = TXT_NO_SINK;
        $('vol-spk-note').classList.remove('hidden');
      }
    }
    if (navigator.mediaDevices && typeof navigator.mediaDevices.addEventListener === 'function') {
      navigator.mediaDevices.addEventListener('devicechange', refreshDevices);
    }
    window.addEventListener('storage', (ev) => {
      if (ev.key === 'fmnw-vol') applyRxGain();
      if (ev.key === 'fmnw-mic-vol' && micGain && ctx) micGain.gain.setTargetAtTime(micGainValue(), ctx.currentTime, 0.02);
      if (ev.key === LS_SPK && audioStarted) applySink(lsGet(LS_SPK));
      if (ev.key === LS_MIC && micStream) openMic(lsGet(LS_MIC)).catch(() => showMicError(true));
      if (window.FMNW_AUDIO && micStream && (ev.key === 'fmnw-echo' || ev.key === 'fmnw-ns' || ev.key === 'fmnw-agc')) {
        openMic(lsGet(LS_MIC)).catch(() => showMicError(true));
      }
      if (window.FMNW_AUDIO && (ev.key === 'fmnw-hp' || ev.key === 'fmnw-lp')) {
        loadMicPrefs().then((prefs) => { micPrefs = prefs; applyToneFilter(prefs); }).catch(() => {});
      }
      if (ev.key === LS_RC_SENS && rc) rc.setStepsPerTg(Number(lsGet(LS_RC_SENS) || '30'));
    });
    refreshDevices();
  }

  function onMicBlock(data) {
    if (!data || !data.pcm) return;
    micLevel = Math.max(micLevel, data.level || 0);
    if (!pttDown || !pttSent || pttRefused || !ws || !wsOpen) return;
    if (!txConfirmed() && performance.now() - pttSentAt >= TX_GRACE_MS) return;
    if (ws.bufferedAmount > WS_MAX_BUFFERED) return;
    ws.send(data.pcm);
  }

  // --- Sende-Taste -------------------------------------------------------
  async function pressPtt(source) {
    if (pttDown || !wsOpen || FMNW.sstvView) return;
    pttDown = true;
    pttSource = source;
    pttSent = false;
    pttRefused = false;
    flushRx();   // Halbduplex: gepufferten Empfang sofort verwerfen
    serialApplyOutputs();
    render();
    if (ctx && ctx.state !== 'running') ctx.resume().catch(() => {});
    const ok = await ensureMic();
    if (!pttDown || pttSource !== source) return;   // inzwischen losgelassen
    if (!ok || !wsOpen) {
      pttDown = false;
      if (source === 'latch' || source === 'serial') {
        pttLatched = false;
        serialLatchWant = false;
      }
      render();
      return;
    }
    send({ cmd: 'ptt', on: true });
    pttSent = true;
    pttSentAt = performance.now();
    applyTxEq();
    applyTxDyn();
    txNode.port.postMessage({ active: true });
    render();
  }

  function pttLatchedNow() {
    return pttLatched || serialLatchWant || pttSource === 'latch';
  }

  function serialLines() {
    const api = window.FMNW_SERIAL;
    return api && api.LINES ? api.LINES : ['clearToSend', 'dataSetReady', 'dataCarrierDetect', 'ringIndicator'];
  }

  function serialAnyPttLatch() {
    const map = serialMap();
    if (!map) return false;
    return serialLines().some((k) => map[k] && map[k].action === 'ptt' && map[k].latch);
  }

  function syncSerialPttLatch(on) {
    const api = window.FMNW_SERIAL;
    if (!api || typeof api.readMap !== 'function' || typeof api.writeMap !== 'function') return;
    const map = api.readMap();
    let changed = false;
    for (const k of serialLines()) {
      if (!map[k] || map[k].action !== 'ptt') continue;
      if (!!map[k].latch !== !!on) {
        map[k].latch = !!on;
        changed = true;
      }
    }
    if (changed) api.writeMap(map);
  }

  function readPttLatchMode() {
    let stored = null;
    try { stored = localStorage.getItem(LS_PTT_LATCH); } catch (e) { stored = null; }
    if (stored === '1' || stored === '0') return stored === '1';
    return serialAnyPttLatch();
  }

  function paintPttMode() {
    const mode = $('ptt-mode');
    const hint = $('ptt-hint');
    const holdHint = 'gedrückt halten · am PC: Leertaste';
    const latchHint = 'antippen zum Senden · nochmal antippen beendet';
    if (mode) {
      mode.textContent = pttLatchMode ? 'Rasten' : 'Tasten';
      mode.setAttribute('aria-pressed', pttLatchMode ? 'true' : 'false');
      mode.title = pttLatchMode
        ? 'Rasten: antippen sendet, nochmal antippen beendet'
        : 'Tasten: gedrückt halten zum Senden';
    }
    if (hint) hint.textContent = pttLatchMode ? latchHint : holdHint;
    const ptt = $('ptt');
    if (ptt) ptt.title = pttLatchMode ? latchHint : holdHint;
  }

  function setPttLatchMode(on) {
    pttLatchMode = !!on;
    try { localStorage.setItem(LS_PTT_LATCH, pttLatchMode ? '1' : '0'); } catch (e) { /* ohne Speicher */ }
    syncSerialPttLatch(pttLatchMode);
    if (!pttLatchMode && pttLatchedNow()) releasePtt();
    paintPttMode();
    serialApplyOutputs();
  }

  function toggleLatchedPtt(source) {
    if (pttLatchedNow()) {
      releasePtt();
      return;
    }
    if (pttDown) {
      pttLatched = true;
      serialLatchWant = true;
      render();
      return;
    }
    pttLatched = true;
    serialLatchWant = true;
    if (source === 'serial') trySerialPtt();
    else pressPtt(source || 'latch');
  }

  function releasePtt() {
    if (!pttDown && !pttLatched && !serialLatchWant) return;
    pttDown = false;
    pttLatched = false;
    serialLatchWant = false;
    pttSource = '';
    if (txNode) txNode.port.postMessage({ active: false });
    if (pttSent) send({ cmd: 'ptt', on: false });
    pttSent = false;
    pttRefused = false;
    serialApplyOutputs();
    render();
  }

  function dialogOpen() {
    if (bhModal) return true;  // nur das feste Fenster, das schwebende sperrt keine Tasten
    for (const id of ['tg-dialog', 'fav-dialog', 'vol-dialog', 'buddy-rm-dialog', 'sstv-dialog', 'st-dialog']) {
      const dlg = $(id);
      if (dlg && dlg.open) return true;
    }
    return false;
  }
  function isTyping(t) {
    if ($('tg-dialog').open || $('fav-dialog').open) return true;
    if (!t || !t.tagName) return false;
    const tag = t.tagName;
    return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || t.isContentEditable;
  }
  function isSpace(e) {
    return e.code === 'Space' || e.key === ' ' || e.key === 'Spacebar';
  }

  function setupPtt() {
    const ptt = $('ptt');
    pttLatchMode = readPttLatchMode();
    try { localStorage.setItem(LS_PTT_LATCH, pttLatchMode ? '1' : '0'); } catch (e) { /* ohne Speicher */ }
    syncSerialPttLatch(pttLatchMode);
    paintPttMode();
    const mode = $('ptt-mode');
    if (mode) {
      mode.addEventListener('pointerdown', (e) => {
        e.preventDefault();
        e.stopPropagation();
      });
      mode.addEventListener('click', (e) => {
        e.preventDefault();
        e.stopPropagation();
        setPttLatchMode(!pttLatchMode);
      });
    }
    ptt.addEventListener('pointerdown', (e) => {
      if (e.pointerType === 'mouse' && e.button !== 0) return;
      e.preventDefault();
      if (pttLatchedNow() || pttLatchMode) {
        toggleLatchedPtt('latch');
        return;
      }
      try { ptt.setPointerCapture(e.pointerId); } catch (err) { /* egal */ }
      pressPtt('pointer');
    });
    const up = () => { if (!pttLatchMode && !pttLatchedNow() && pttSource === 'pointer') releasePtt(); };
    ptt.addEventListener('pointerup', up);
    ptt.addEventListener('pointercancel', up);
    ptt.addEventListener('lostpointercapture', up);
    ptt.addEventListener('pointerleave', (e) => {
      // Mit Pointer-Capture kommt pointerleave erst nach dem Loslassen;
      // ohne Capture beendet das Wegrutschen des Fingers die Sendung.
      if (pttLatchMode) return;
      if (!ptt.hasPointerCapture || !ptt.hasPointerCapture(e.pointerId)) up();
    });
    ptt.addEventListener('contextmenu', (e) => e.preventDefault());
    ptt.addEventListener('click', (e) => e.preventDefault());

    document.addEventListener('keydown', (e) => {
      if (!isSpace(e) || isTyping(e.target)) return;
      e.preventDefault();
      if (e.repeat) return;
      if (pttLatchedNow() || pttLatchMode) toggleLatchedPtt('latch');
      else pressPtt('key');
    });
    document.addEventListener('keyup', (e) => {
      if (!isSpace(e)) return;
      // Eine per Leertaste gestartete Sendung endet bei jedem Loslassen,
      // egal wo der Fokus inzwischen ist (z. B. offener TG-Dialog).
      if (!pttLatchMode && !pttLatchedNow() && pttSource === 'key') {
        e.preventDefault();
        releasePtt();
        return;
      }
      if (!isTyping(e.target)) e.preventDefault();
    });
    // Fensterwechsel beendet gehaltene Maus-/Tasten-Sendungen (das Loslassen käme nicht an).
    // Eingerastetes Senden, RC-28 und die serielle Taste bleiben.
    window.addEventListener('blur', () => {
      if (pttLatchedNow() || pttSource === 'rc28' || pttSource === 'serial') return;
      releasePtt();
    });
    window.addEventListener('pagehide', releasePtt);
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'hidden') {
        if (!pttLatchedNow()) releasePtt();
      } else {
        applyTxEq();
        applyTxDyn();
        if (ctx && ctx.state !== 'running') ctx.resume().catch(() => {});
      }
    });
  }

  // --- Favoriten: Liste zum direkten Umschalten -------------------------------
  let favKey = '';
  function renderFavs() {
    const favs = st && Array.isArray(st.favorites) ? st.favorites : [];
    const cur = st ? st.tg : null;
    const key = JSON.stringify([favs, cur, favs.map(tgName)]);
    if (key === favKey) return;   // unverändert: Liste (und Fokus) stehen lassen
    favKey = key;
    const ul = $('fav-list');
    ul.textContent = '';
    for (const tg of favs) {
      const li = el('li');
      const b = el('button', tg === cur ? 'own' : '');
      b.type = 'button';
      b.dataset.tg = String(tg);
      b.appendChild(el('span', 'f-tg', 'TG ' + tg));
      b.appendChild(el('span', 'f-name', tgName(tg)));
      li.appendChild(b);
      ul.appendChild(li);
    }
    $('fav-empty').classList.toggle('hidden', favs.length > 0);
  }
  function openFavs() {
    const dlg = $('fav-dialog');
    favKey = '';
    renderFavs();
    if (typeof dlg.showModal === 'function') dlg.showModal();
    else dlg.setAttribute('open', '');
    const own = $('fav-list').querySelector('button.own') || $('fav-list').querySelector('button');
    if (own) own.focus();
  }
  function setupFavs() {
    const dlg = $('fav-dialog');
    $('k-fav').addEventListener('click', openFavs);
    $('fav-close').addEventListener('click', () => dlg.close());
    dlg.addEventListener('click', (e) => {
      if (e.target === dlg) { dlg.close(); return; }   // Klick daneben schließt
      const b = e.target.closest('button[data-tg]');
      if (!b) return;
      send({ cmd: 'select_tg', tg: Number(b.dataset.tg) });
      dlg.close();
    });
  }

  // --- Tasten und Dialog ---------------------------------------------------
  let buddyRemoveCall = '';
  function askBuddyRemove(call) {
    const dlg = $('buddy-rm-dialog');
    buddyRemoveCall = call || '';
    if (!buddyRemoveCall) return;
    const text = buddyRemoveCall + ' aus der Buddy-Liste löschen?';
    if ($('buddy-rm-text')) $('buddy-rm-text').textContent = text;
    if (!dlg || typeof dlg.showModal !== 'function') {
      if (window.confirm(text)) send({ cmd: 'buddy_remove', call: buddyRemoveCall });
      buddyRemoveCall = '';
      return;
    }
    dlg.showModal();
    if ($('buddy-rm-cancel')) $('buddy-rm-cancel').focus();
  }
  function setupBuddyRemove() {
    const dlg = $('buddy-rm-dialog');
    if (!dlg) return;
    const close = () => {
      buddyRemoveCall = '';
      if (dlg.open) dlg.close();
    };
    if ($('buddy-rm-cancel')) $('buddy-rm-cancel').addEventListener('click', close);
    if ($('buddy-rm-close')) $('buddy-rm-close').addEventListener('click', close);
    if ($('buddy-rm-go')) $('buddy-rm-go').addEventListener('click', () => {
      const call = buddyRemoveCall;
      close();
      if (call) send({ cmd: 'buddy_remove', call: call });
    });
    dlg.addEventListener('close', () => { buddyRemoveCall = ''; });
  }
  function openTgDialog() {
    const dlg = $('tg-dialog');
    if (typeof dlg.showModal !== 'function') {
      const v = window.prompt('TG eingeben');
      if (v !== null) selectTyped(v);
      return;
    }
    $('tg-input').value = '';
    $('tg-error').textContent = '';
    dlg.showModal();
    $('tg-input').focus();
  }
  function selectTyped(v) {
    v = String(v).trim();
    if (!/^[0-9]{1,8}$/.test(v)) return 'Bitte eine Zahl mit höchstens 8 Ziffern eingeben.';
    send({ cmd: 'select_tg', tg: Number(v) });
    return '';
  }

  function setupKeys() {
    $('link').addEventListener('click', () => {
      if (st) send({ cmd: 'link', on: st.link === false });
    });
    $('k-prev').addEventListener('click', () => send({ cmd: 'tg_step', dir: -1 }));
    $('k-next').addEventListener('click', () => send({ cmd: 'tg_step', dir: 1 }));
    $('k-scan').addEventListener('click', () =>
      send({ cmd: 'scan', enabled: !(st && st.scan && st.scan.enabled) }));
    setupVolDialog();
    setupRec();
    setupBuddyRemove();
    $('k-enter').addEventListener('click', openTgDialog);
    $('eye').addEventListener('click', () => { clearTimeout(hoverOpenT); openStations(false); });
    setupEyeHover();
    setupBuddyHeard();
    $('st-close').addEventListener('click', () => $('st-dialog').close());
    $('st-dialog').addEventListener('click', (e) => {
      if (e.target === $('st-dialog')) $('st-dialog').close();  // Klick daneben schließt
    });
    $('tg-form').addEventListener('submit', (e) => {
      e.preventDefault();
      const err = selectTyped($('tg-input').value);
      if (err) {
        $('tg-error').textContent = err;
        return;
      }
      $('tg-dialog').close();
    });
    $('tg-cancel').addEventListener('click', () => $('tg-dialog').close());
    $('tg-close').addEventListener('click', () => $('tg-dialog').close());
    $('active').addEventListener('click', (e) => {
      const b = e.target.closest('button[data-tg]');
      if (b) send({ cmd: 'select_tg', tg: Number(b.dataset.tg) });
    });
    $('monitor').addEventListener('click', (e) => {
      const b = e.target.closest('button[data-tg]');
      if (!b) return;
      const tg = Number(b.dataset.tg);
      if (st && st.tg === tg) return;
      send({ cmd: 'select_tg', tg: tg });
    });

  }

  function readVolPct(key, fallback) {
    try {
      const saved = localStorage.getItem(key);
      if (saved !== null && saved !== '' && Number.isFinite(Number(saved))) {
        return Math.max(0, Math.min(200, Number(saved)));
      }
    } catch (e) { /* ohne Speicher */ }
    return fallback;
  }

  function paintVolDialog() {
    const rx = $('vol-rx');
    const mic = $('vol-mic');
    if (!rx || !mic) return;
    const rxPct = readVolPct('fmnw-vol', 70);
    const micPct = readVolPct('fmnw-mic-vol', 100);
    rx.value = String(rxPct);
    mic.value = String(micPct);
    $('vol-rx-out').textContent = rxPct + ' %';
    $('vol-mic-out').textContent = micPct + ' %';
    paintVolTx();
  }

  let volEqView = null;
  function paintVolTx() {
    const eqApi = window.FMNW_TXEQ;
    const dynApi = window.FMNW_TXDYN;
    if (eqApi && $('vol-eq')) {
      const before = eqApi.readCookie();
      const p = eqApi.forTransmit ? eqApi.forTransmit(before) : before;
      if (eqApi.writeCookie && p.on !== before.on) eqApi.writeCookie(p);
      $('vol-eq').checked = !!p.on;
      if ($('vol-eq-opts')) $('vol-eq-opts').classList.toggle('hidden', !p.on);
      if (volEqView) volEqView.set(p);
      if (p.on && volEqView && volEqView.redraw) volEqView.redraw();
    }
    if (dynApi && $('vol-gate')) {
      const p = dynApi.readCookie();
      $('vol-gate').checked = !!p.gate;
      $('vol-comp').checked = !!p.comp;
      $('vol-gate-db').value = String(p.gateDb);
      $('vol-gate-ms').value = String(p.gateMs);
      $('vol-comp-db').value = String(p.compDb);
      $('vol-comp-ratio').value = String(p.ratio);
      $('vol-comp-out').value = String(p.outDb);
      $('vol-gate-db-out').textContent = p.gateDb + ' dB';
      $('vol-gate-ms-out').textContent = p.gateMs + ' ms';
      $('vol-comp-db-out').textContent = p.compDb + ' dB';
      $('vol-comp-ratio-out').textContent = p.ratio + ':1';
      $('vol-comp-out-out').textContent = p.outDb + ' dB';
      if ($('vol-gate-opts')) $('vol-gate-opts').classList.toggle('hidden', !p.gate);
      if ($('vol-comp-opts')) $('vol-comp-opts').classList.toggle('hidden', !p.comp);
    }
  }

  function readVolDyn() {
    const api = window.FMNW_TXDYN;
    const raw = {
      gate: !!($('vol-gate') && $('vol-gate').checked),
      gateDb: $('vol-gate-db') ? Number($('vol-gate-db').value) : -45,
      gateMs: $('vol-gate-ms') ? Number($('vol-gate-ms').value) : 2,
      comp: !!($('vol-comp') && $('vol-comp').checked),
      compDb: $('vol-comp-db') ? Number($('vol-comp-db').value) : -18,
      ratio: $('vol-comp-ratio') ? Number($('vol-comp-ratio').value) : 3,
      outDb: $('vol-comp-out') ? Number($('vol-comp-out').value) : 0,
    };
    return api ? api.normalize(raw) : raw;
  }

  function saveVolDyn() {
    const api = window.FMNW_TXDYN;
    if (!api) return;
    const next = readVolDyn();
    api.writeCookie(next);
    paintVolTx();
    applyTxDyn();
  }

  function setupVolTx() {
    const eqApi = window.FMNW_TXEQ;
    const canvas = $('vol-eq-view');
    const box = $('vol-eq');
    if (eqApi && canvas && box && !volEqView) {
      volEqView = eqApi.mount(canvas, (prefs) => {
        const next = eqApi.normalize(prefs);
        next.on = eqApi.shaped(next) ? true : !!box.checked;
        if (next.on) box.checked = true;
        eqApi.writeCookie(next);
        applyTxEq();
      });
      box.addEventListener('change', () => {
        const next = volEqView ? volEqView.prefs() : eqApi.readCookie();
        next.on = !!box.checked;
        if (eqApi.forTransmit) eqApi.forTransmit(next);
        eqApi.writeCookie(next);
        if (volEqView) volEqView.set(next);
        paintVolTx();
        applyTxEq();
      });
    }
    if ($('vol-gate') && $('vol-comp')) {
      $('vol-gate').addEventListener('change', saveVolDyn);
      $('vol-comp').addEventListener('change', saveVolDyn);
      for (const id of ['vol-gate-db', 'vol-gate-ms', 'vol-comp-db', 'vol-comp-ratio', 'vol-comp-out']) {
        if ($(id)) $(id).addEventListener('input', saveVolDyn);
      }
    }
    paintVolTx();
  }

  function applyVolSlider(kind, raw) {
    const pct = Math.max(0, Math.min(200, Number(raw)));
    const key = kind === 'mic' ? 'fmnw-mic-vol' : 'fmnw-vol';
    try { localStorage.setItem(key, String(pct)); } catch (e) { /* ohne Speicher */ }
    if (kind === 'mic') {
      if (micGain && ctx) micGain.gain.setTargetAtTime(micGainValue(), ctx.currentTime, 0.02);
      if ($('vol-mic-out')) $('vol-mic-out').textContent = pct + ' %';
    } else {
      applyRxGain();
      if ($('vol-rx-out')) $('vol-rx-out').textContent = pct + ' %';
    }
  }

  function openVolDialog() {
    const dlg = $('vol-dialog');
    if (!dlg) return;
    paintVolDialog();
    if (typeof dlg.showModal === 'function') dlg.showModal();
    else dlg.setAttribute('open', '');
    if (volEqView) volEqView.redraw();
    refreshDevices();
    // Mikrofon nur für die Pegelanzeige, gesendet wird dabei nichts.
    ensureMic();
  }

  let recPick = '';
  let recAskMode = '';
  let recLocalSrc = null;
  let recLocalName = '';
  let recLocalGen = 0;

  function recDuration(sec) {
    sec = Math.max(0, Math.round(Number(sec) || 0));
    const m = Math.floor(sec / 60);
    const s = sec % 60;
    return m + ':' + String(s).padStart(2, '0');
  }

  function recWhen(stamp) {
    const m = /^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})(\d{2})$/.exec(stamp || '');
    if (!m) return '';
    return m[4] + ':' + m[5] + ':' + m[6] + ' · ' + m[3] + '.' + m[2] + '.' + m[1];
  }

  function recHead(item) {
    const who = item.call ? item.call + ' · ' : '';
    return who + 'TG ' + item.tg;
  }

  function recLabel(item) {
    const when = recWhen(item.stamp);
    return recHead(item) + (when ? ' · ' + when : '') + ' · ' + recDuration(item.duration_s);
  }

  function recAskHide() {
    recAskMode = '';
    $('rec-ask').classList.add('hidden');
    $('rec-yes').classList.add('hidden');
    $('rec-no').classList.add('hidden');
    $('rec-yes').textContent = 'Ja, senden';
    recAskPaint();
  }

  function recAskPaint() {
    const list = $('rec-list');
    if (!list) return;
    [].forEach.call(list.querySelectorAll('.rec-row'), (row) => {
      const on = recAskMode === 'delete' && row.dataset.name === recPick;
      row.classList.toggle('rec-ask-del', on);
    });
  }

  function recAskSend(name, label) {
    recPick = name;
    recAskMode = 'send';
    const tg = st && st.tg ? st.tg : '';
    $('rec-yes').textContent = 'Ja, senden';
    $('rec-ask').textContent = label + ' auf TG ' + tg + ' senden?';
    $('rec-ask').classList.remove('hidden');
    $('rec-yes').classList.remove('hidden');
    $('rec-no').classList.remove('hidden');
    recAskPaint();
  }

  function recAskDelete(name) {
    recPick = name;
    recAskMode = 'delete';
    $('rec-ask').classList.add('hidden');
    $('rec-yes').classList.add('hidden');
    $('rec-no').classList.add('hidden');
    recAskPaint();
  }

  function recLocalPaint() {
    const list = $('rec-list');
    if (!list) return;
    [].forEach.call(list.querySelectorAll('.rec-hear'), (btn) => {
      const on = btn.dataset.name === recLocalName;
      btn.classList.toggle('on', on);
      btn.title = on ? 'Stopp' : 'Anhören';
      btn.setAttribute('aria-label', on ? 'Stopp' : 'Anhören');
      btn.setAttribute('aria-pressed', on ? 'true' : 'false');
      const play = btn.querySelector('.rec-hear-play');
      const stop = btn.querySelector('.rec-hear-stop');
      if (play) play.style.display = on ? 'none' : '';
      if (stop) stop.style.display = on ? '' : 'none';
    });
  }

  function recLocalStop() {
    recLocalGen += 1;
    const src = recLocalSrc;
    recLocalSrc = null;
    recLocalName = '';
    if (src) {
      src.onended = null;
      try { src.stop(); } catch (e) { /* schon zu Ende */ }
    }
    if (window.FMNW) FMNW.muteRx('recplay', false);
    recLocalPaint();
  }

  async function recLocalToggle(name) {
    if (recLocalName === name) {
      recLocalStop();
      return;
    }
    recLocalStop();
    const gen = recLocalGen;
    try {
      await startAudio();
      if (gen !== recLocalGen) return;
      if (!ctx || !recGain) {
        showNotice('Ton konnte nicht gestartet werden');
        return;
      }
      const res = await fetch('/api/recordings/' + encodeURIComponent(name), { cache: 'no-store' });
      if (gen !== recLocalGen) return;
      if (!res.ok) {
        showNotice('Aufnahme nicht gefunden');
        return;
      }
      const raw = await res.arrayBuffer();
      if (gen !== recLocalGen) return;
      const audio = await ctx.decodeAudioData(raw.slice(0));
      if (gen !== recLocalGen) return;
      if (ctx.state !== 'running') await ctx.resume();
      if (gen !== recLocalGen) return;
      const src = ctx.createBufferSource();
      src.buffer = audio;
      src.connect(recGain);
      src.onended = () => {
        if (recLocalSrc !== src) return;
        recLocalSrc = null;
        recLocalName = '';
        if (window.FMNW) FMNW.muteRx('recplay', false);
        recLocalPaint();
      };
      recLocalSrc = src;
      recLocalName = name;
      src.start();
      FMNW.muteRx('recplay', true);
      recLocalPaint();
    } catch (e) {
      if (gen !== recLocalGen) return;
      recLocalStop();
      showNotice('Aufnahme nicht gefunden');
    }
  }

  function recHearButton(name) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'rec-hear';
    btn.dataset.name = name;
    btn.title = 'Anhören';
    btn.setAttribute('aria-label', 'Anhören');
    btn.setAttribute('aria-pressed', 'false');
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', '0 0 24 24');
    svg.setAttribute('aria-hidden', 'true');
    svg.setAttribute('focusable', 'false');
    const play = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    play.setAttribute('class', 'rec-hear-play');
    play.setAttribute('d', 'M8 5.4v13.2L19.2 12Z');
    const stop = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
    stop.setAttribute('class', 'rec-hear-stop');
    stop.setAttribute('x', '7');
    stop.setAttribute('y', '7');
    stop.setAttribute('width', '10');
    stop.setAttribute('height', '10');
    stop.setAttribute('rx', '1');
    stop.style.display = 'none';
    svg.append(play, stop);
    btn.appendChild(svg);
    btn.addEventListener('click', () => recLocalToggle(name));
    return btn;
  }

  async function recDelete() {
    if (!recPick) return;
    const name = recPick;
    if (recLocalName === name) recLocalStop();
    recAskHide();
    try {
      const res = await fetch('/api/recordings/delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: name, confirm: true }),
      });
      const body = await res.json();
      if (!body || !body.ok) showNotice((body && body.error) || 'Aufnahme nicht gefunden');
    } catch (e) {
      showNotice('Aufnahme nicht gefunden');
    }
    recRefresh();
  }

  async function recRefresh() {
    const list = $('rec-list');
    const empty = $('rec-empty');
    if (!list) return;
    let items = [];
    try {
      const res = await fetch('/api/recordings', { cache: 'no-store' });
      const body = await res.json();
      items = body && Array.isArray(body.items) ? body.items : [];
    } catch (e) {
      items = [];
    }
    list.textContent = '';
    empty.classList.toggle('hidden', items.length > 0);
    if (recPick && !items.some((it) => it.name === recPick)) {
      recPick = '';
      recAskMode = '';
    }
    if (recLocalName && !items.some((it) => it.name === recLocalName)) recLocalStop();
    items.forEach((it) => {
      const row = document.createElement('div');
      row.className = 'rec-row';
      row.dataset.name = it.name;
      row.setAttribute('role', 'listitem');
      const label = recLabel(it);
      const name = document.createElement('span');
      name.className = 'rec-name';
      const head = document.createElement('span');
      head.className = 'rec-head';
      head.textContent = recHead(it);
      const when = document.createElement('span');
      when.className = 'rec-when';
      when.textContent = recWhen(it.stamp);
      name.append(head, when);
      const hear = recHearButton(it.name);
      const dl = document.createElement('a');
      dl.className = 'rec-dl';
      dl.href = '/api/recordings/' + encodeURIComponent(it.name);
      dl.setAttribute('download', it.name);
      dl.title = 'Herunterladen';
      dl.setAttribute('aria-label', 'Herunterladen');
      const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      svg.setAttribute('viewBox', '0 0 24 24');
      svg.setAttribute('aria-hidden', 'true');
      svg.setAttribute('focusable', 'false');
      const shaft = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      shaft.setAttribute('d', 'M12 4v10.2');
      const arrow = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      arrow.setAttribute('d', 'M7.6 11.2 12 15.8l4.4-4.6');
      const base = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      base.setAttribute('d', 'M5.5 19h13');
      svg.append(shaft, arrow, base);
      dl.appendChild(svg);
      const sendBtn = document.createElement('button');
      sendBtn.type = 'button';
      sendBtn.className = 'rec-send';
      sendBtn.title = 'Senden';
      sendBtn.setAttribute('aria-label', 'Senden');
      const sendSvg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      sendSvg.setAttribute('viewBox', '0 0 24 24');
      sendSvg.setAttribute('aria-hidden', 'true');
      sendSvg.setAttribute('focusable', 'false');
      const mast = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      mast.setAttribute('d', 'M12 12.4V20');
      const tip = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
      tip.setAttribute('cx', '12');
      tip.setAttribute('cy', '10.2');
      tip.setAttribute('r', '1.7');
      const waveIn = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      waveIn.setAttribute('d', 'M8.1 7.4a5 5 0 0 1 7.8 0');
      const waveOut = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      waveOut.setAttribute('d', 'M5.4 4.8a8.6 8.6 0 0 1 13.2 0');
      sendSvg.append(mast, tip, waveIn, waveOut);
      sendBtn.appendChild(sendSvg);
      sendBtn.addEventListener('click', () => recAskSend(it.name, label));
      const del = document.createElement('button');
      del.type = 'button';
      del.className = 'rec-del';
      del.textContent = 'X';
      del.title = 'Löschen';
      del.setAttribute('aria-label', 'Löschen');
      del.addEventListener('click', () => recAskDelete(it.name));
      const ask = document.createElement('span');
      ask.className = 'rec-ask-row';
      const yes = document.createElement('button');
      yes.type = 'button';
      yes.className = 'btn';
      yes.textContent = 'Löschen';
      yes.addEventListener('click', () => {
        recPick = it.name;
        recDelete();
      });
      const no = document.createElement('button');
      no.type = 'button';
      no.className = 'btn';
      no.textContent = 'Abbrechen';
      no.addEventListener('click', recAskHide);
      ask.append(yes, no);
      row.append(name, hear, dl, del, sendBtn, ask);
      list.appendChild(row);
    });
    recAskPaint();
    recLocalPaint();
  }

  function setupRec() {
    const rec = $('k-rec');
    const open = $('k-recs');
    const dlg = $('rec-dialog');
    if (!rec || !open || !dlg) return;
    rec.addEventListener('click', () => {
      send({ cmd: 'rec', on: !(st && st.rec && st.rec.on) });
    });
    open.addEventListener('click', () => {
      recAskHide();
      recRefresh();
      if (typeof dlg.showModal === 'function') dlg.showModal();
      else dlg.setAttribute('open', '');
    });
    $('rec-close').addEventListener('click', () => { recLocalStop(); dlg.close(); });
    dlg.addEventListener('click', (e) => { if (e.target === dlg) { recLocalStop(); dlg.close(); } });
    dlg.addEventListener('close', () => recLocalStop());
    $('rec-no').addEventListener('click', recAskHide);
    $('rec-yes').addEventListener('click', () => {
      if (!recPick) return;
      if (recAskMode === 'delete') {
        recDelete();
        return;
      }
      send({ cmd: 'rec_play', name: recPick, confirm: true });
      recAskHide();
    });
    $('rec-stop').addEventListener('click', () => send({ cmd: 'rec_play_stop' }));
  }

  function setupVolDialog() {
    const btn = $('k-vol');
    const dlg = $('vol-dialog');
    if (!btn || !dlg) return;
    setupVolTx();
    btn.addEventListener('click', openVolDialog);
    $('vol-close').addEventListener('click', () => dlg.close());
    dlg.addEventListener('click', (e) => { if (e.target === dlg) dlg.close(); });
    $('vol-rx').addEventListener('input', () => applyVolSlider('rx', $('vol-rx').value));
    $('vol-mic').addEventListener('input', () => applyVolSlider('mic', $('vol-mic').value));
    if ($('vol-mic-sel')) {
      $('vol-mic-sel').addEventListener('change', () => {
        lsSet(LS_MIC, $('vol-mic-sel').value);
        if (micStream) openMic(lsGet(LS_MIC)).catch(() => showMicError(true));
        else ensureMic();
      });
    }
    if ($('vol-spk-sel')) {
      $('vol-spk-sel').addEventListener('change', () => {
        lsSet(LS_SPK, $('vol-spk-sel').value);
        if (audioStarted) applySink(lsGet(LS_SPK));
      });
    }
    window.addEventListener('storage', (ev) => {
      if (dlg.open && (ev.key === 'fmnw-vol' || ev.key === 'fmnw-mic-vol')) paintVolDialog();
    });
  }

  function savedVol() {
    try {
      const saved = localStorage.getItem('fmnw-vol');
      if (saved !== null && saved !== '' && Number.isFinite(Number(saved))) return Number(saved);
    } catch (e) { /* ohne Speicher */ }
    return 70;
  }

  function rxGain() { return rxMutes.size ? 0 : savedVol() / 100; }

  function applyRxGain() {
    if (!ctx) return;
    if (gain) gain.gain.setTargetAtTime(rxGain(), ctx.currentTime, 0.02);
    if (recGain) recGain.gain.setTargetAtTime(savedVol() / 100, ctx.currentTime, 0.02);
  }

  function savedMicVol() {
    try {
      const saved = localStorage.getItem('fmnw-mic-vol');
      if (saved !== null && saved !== '' && Number.isFinite(Number(saved))) return Number(saved);
    } catch (e) { /* ohne Speicher */ }
    return 100;
  }

  function micGainValue() { return micMuted ? 0 : savedMicVol() / 100; }

  // --- Ton-Freigabe ohne Overlay --------------------------------------------
  // Browser lassen Ton oft erst nach einer Nutzeraktion zu. Die erste Aktion
  // (Klick, Tippen, Taste) gibt den Ton frei und behält ihre normale Wirkung.
  const UNLOCK_EVENTS = ['pointerdown', 'keydown', 'touchend', 'click'];
  function updateMute() {
    const running = !!(ctx && ctx.state === 'running');
    $('mute').classList.toggle('hidden', running);
    if (running) {
      for (const t of UNLOCK_EVENTS) document.removeEventListener(t, unlockAudio, true);
    }
  }
  function unlockAudio() {
    if (!ctx) startAudio();
    if (ctx && ctx.state !== 'running') ctx.resume().then(updateMute).catch(() => {});
    if (sinkAudio && sinkAudio.paused) sinkAudio.play().catch(() => {});
  }
  function setupAudioUnlock() {
    for (const t of UNLOCK_EVENTS) document.addEventListener(t, unlockAudio, true);
    startAudio();
  }

  // --- Layout --------------------------------------------------------------
  function setupLayout() {
    // Mobil zuerst eingeklappt, am PC aufgeklappt. Am Handy und am PC bleiben
    // die Listen einklappbar. In der Tablet-Ansicht stehen sie links und rechts
    // und bleiben offen, damit ein Klick auf die Kopfzeile den Inhalt nicht nimmt.
    const mq = window.matchMedia ? window.matchMedia('(min-width: 760px)') : null;
    const lists = ['hist', 'active-card', 'lh', 'mon', 'buddy-card'].map((id) => $(id)).filter((el) => el && el.tagName === 'DETAILS');
    const host = document.querySelector('main.app');
    const sideFixed = (list) => !!(host && host.classList.contains('tablet-on') && list.classList.contains('list-tablet'));
    const apply = () => {
      const tablet = !!(host && host.classList.contains('tablet-on'));
      const open = tablet || !!(mq && mq.matches);
      for (const list of lists) list.open = sideFixed(list) || open;
    };
    if (mq) {
      if (typeof mq.addEventListener === 'function') mq.addEventListener('change', apply);
      else if (typeof mq.addListener === 'function') mq.addListener(apply);
    }
    apply();
    if (host) {
      let tabletKey = host.classList.contains('tablet-on') ? '1' : '0';
      new MutationObserver(() => {
        const next = host.classList.contains('tablet-on') ? '1' : '0';
        if (next === tabletKey) return;
        tabletKey = next;
        apply();
      }).observe(host, { attributes: true, attributeFilter: ['class'] });
    }
    for (const list of lists) {
      const sum = list.querySelector(':scope > summary');
      if (!sum) continue;
      list.addEventListener('toggle', () => {
        if (sideFixed(list) && !list.open) list.open = true;
      });
      sum.addEventListener('click', (ev) => {
        if (!sideFixed(list)) return;
        if (ev.target instanceof Element && ev.target.closest('button')) return;
        ev.preventDefault();
      });
      sum.addEventListener('keydown', (ev) => {
        if (!sideFixed(list)) return;
        if (ev.key !== 'Enter' && ev.key !== ' ') return;
        if (ev.target instanceof Element && ev.target.closest('button')) return;
        ev.preventDefault();
      });
      new MutationObserver(() => {
        if (sideFixed(list)) list.open = true;
      }).observe(list, { attributes: true, attributeFilter: ['class'] });
    }
    // Hinweise per Tippen schließen
    $('notice').addEventListener('click', () => $('notice').classList.add('hidden'));
    $('mic-error').addEventListener('click', () => showMicError(false));
  }

  // --- RC-28 -----------------------------------------------------------------
  function rcStep(dir) {
    const favs = st && Array.isArray(st.favorites) ? st.favorites : [];
    if (!favs.length) {
      showNotice('Keine Favoriten-TGs eingestellt (Einstellungen).');
      return;
    }
    const from = rcPreview ? rcPreview.tg : (st ? st.tg : null);
    let i = favs.indexOf(from);
    if (i < 0) i = dir > 0 ? -1 : 0;
    const tg = favs[(i + dir + favs.length) % favs.length];
    rcPreview = { tg: tg, until: performance.now() + RC_PREVIEW_MS };
    render();
  }

  function rcButton(name, down) {
    if (name === 'tx') {
      if (!down) {
        if (pttSource === 'rc28') releasePtt();
        return;
      }
      // Ton und Mikrofon lassen sich erst nach einem Klick in die Seite starten
      if (!ctx || ctx.state !== 'running') {
        showNotice('Bitte einmal in die Seite klicken – erst dann sind Ton und Mikrofon frei.');
        return;
      }
      pressPtt('rc28');
    } else if (name === 'f1' && down) {
      if (rcPreview) {
        send({ cmd: 'select_tg', tg: rcPreview.tg });
        rcPreview = null;
        render();
      }
    } else if (name === 'f2' && down) {
      send({ cmd: 'scan', enabled: !(st && st.scan && st.scan.enabled) });
    }
  }

  function rcLeds() {
    if (!rc) return;
    rc.setLeds({
      tx: pttDown && !pttRefused,
      f1: !!rcPreview,
      f2: !!(st && st.scan && st.scan.enabled),
      link: wsOpen && !!st && st.state === 'verbunden',
    });
  }

  function rcStatus() {
    rcLeds();
  }

  function setupRc28() {
    const api = window.FMNW_RC28;
    if (!api || !api.Rc28.supported()) return;   // z. B. Firefox, Safari, iPhone
    rc = new api.Rc28({ onStep: rcStep, onButton: rcButton, onChange: rcStatus });
    rc.setStepsPerTg(Number(lsGet(LS_RC_SENS) || '30'));
    navigator.hid.addEventListener('connect', () => rc.autoConnect());
    navigator.hid.addEventListener('disconnect', (e) => rc.lost(e.device));
    window.addEventListener('pagehide', () => rc.setLeds({}));
    rcStatus();
    rc.autoConnect();
  }

  function serialMap() {
    const api = window.FMNW_SERIAL;
    return api && api.readMap ? api.readMap() : null;
  }

  function serialWantsTx() {
    return serialLatchWant || serialHold.size > 0;
  }

  function recentActiveTgs() {
    const now = Date.now() / 1000;
    const seen = new Set();
    for (const it of activeItems) {
      if (typeof it.tg === 'number') seen.add(it.tg);
    }
    for (const it of lhItems) {
      if (typeof it.tg === 'number' && it.ts && now - it.ts < SERIAL_RECENT_S) seen.add(it.tg);
    }
    return Array.from(seen).sort((a, b) => a - b);
  }

  function serialCycleTg(tgs, empty, dir) {
    if (!tgs.length) {
      showNotice(empty);
      return;
    }
    const cur = st && typeof st.tg === 'number' ? st.tg : null;
    const i = cur === null ? -1 : tgs.indexOf(cur);
    const step = dir < 0 ? -1 : 1;
    const next = i < 0
      ? (step < 0 ? tgs[tgs.length - 1] : tgs[0])
      : tgs[(i + step + tgs.length) % tgs.length];
    send({ cmd: 'select_tg', tg: next });
  }

  function serialNextTg() {
    serialCycleTg(recentActiveTgs(), 'Keine aktive TG in den letzten 10 Sekunden');
  }

  function serialPrevTg() {
    serialCycleTg(recentActiveTgs(), 'Keine aktive TG in den letzten 10 Sekunden', -1);
  }

  function setupHotkeys() {
    document.addEventListener('keydown', (e) => {
      if (e.repeat || e.ctrlKey || e.altKey || e.metaKey || e.defaultPrevented) return;
      if (isTyping(e.target) || dialogOpen()) return;
      if (e.key === 'ArrowLeft') {
        e.preventDefault();
        serialPrevTg();
        return;
      }
      if (e.key === 'ArrowRight') {
        e.preventDefault();
        serialNextTg();
        return;
      }
      const key = e.key.length === 1 ? e.key.toLowerCase() : '';
      if (key === 'm') {
        e.preventDefault();
        const btn = $('k-fav-add');
        if (btn && !btn.disabled) btn.click();
      } else if (key === 's') {
        e.preventDefault();
        $('k-scan').click();
      } else if (key === 't') {
        e.preventDefault();
        openTgDialog();
      } else if (key === 'f') {
        e.preventDefault();
        openFavs();
      } else if (key === 'l') {
        e.preventDefault();
        openVolDialog();
      }
    });
  }

  function recentBuddyTgs(starOnly) {
    const now = Date.now() / 1000;
    const seen = new Set();
    const take = (it) => {
      if (!it || typeof it.tg !== 'number' || !it.call) return;
      if (starOnly ? buddySwitchOf(it.call) : !!buddyOf(it.call)) seen.add(it.tg);
    };
    for (const it of activeItems) take(it);
    if (st && st.talker) take({ tg: st.tg, call: st.talker.call });
    for (const it of lhItems) {
      if (it && it.ts && now - it.ts < SERIAL_RECENT_S) take(it);
    }
    return Array.from(seen).sort((a, b) => a - b);
  }

  function activeFavoriteTgs() {
    const favs = st && Array.isArray(st.favorites) ? st.favorites : [];
    const live = new Set(recentActiveTgs());
    return favs.filter((tg) => live.has(tg));
  }

  function serialHomeTg() {
    if (!Number.isInteger(defaultTg) || defaultTg < 1) {
      showNotice('Standard-TG ist noch nicht bekannt');
      return;
    }
    if (st && st.tg === defaultTg) {
      showNotice('Schon auf der Standard-TG ' + defaultTg + '.');
      return;
    }
    send({ cmd: 'select_tg', tg: defaultTg });
  }

  function serialBackTg() {
    if (!Number.isInteger(prevTg) || prevTg < 0) {
      showNotice('Keine vorherige TG');
      return;
    }
    send({ cmd: 'select_tg', tg: prevTg });
  }

  function serialMicMute() {
    micMuted = !micMuted;
    if (micGain && ctx) micGain.gain.setTargetAtTime(micGainValue(), ctx.currentTime, 0.02);
    showNotice(micMuted ? 'Mikrofon stumm' : 'Mikrofon wieder an');
  }

  function serialSstvMute() {
    const box = $('sstv-mute');
    if (!box) {
      showNotice('SSTV-Töne nicht verfügbar');
      return;
    }
    box.checked = !box.checked;
    box.dispatchEvent(new Event('change'));
    showNotice(box.checked ? 'SSTV-Töne stumm' : 'SSTV-Töne wieder an');
  }

  function serialVolStep(dir) {
    const cur = readVolPct('fmnw-vol', 70);
    const next = Math.max(0, Math.min(200, cur + dir * 5));
    applyVolSlider('rx', next);
    const slider = $('vol-rx');
    if (slider) slider.value = String(next);
    showNotice('Lautstärke ' + next + ' %.');
  }

  const SERIAL_DBL_MS = 400;
  const serialTap = {};
  const serialDown = new Set();

  function serialCfg(line) {
    const map = serialMap();
    if (map && map[line]) return map[line];
    return { action: line === 'ringIndicator' ? 'off' : 'ptt', latch: false, double: 'off' };
  }

  function serialClearTaps() {
    for (const line of Object.keys(serialTap)) {
      serialPtt.cancel(serialTap[line].timer);
      delete serialTap[line];
    }
  }

  function serialToggleLatch() {
    serialNotice = '';
    toggleLatchedPtt('serial');
  }

  let serialAfterSstv = null;
  let serialAfterSstvTimer = 0;

  function serialFlushAfterSstv() {
    if (!serialAfterSstv) return;
    if (st && st.sstv && st.sstv.in_session) return;
    const run = serialAfterSstv;
    serialAfterSstv = null;
    if (serialAfterSstvTimer) clearTimeout(serialAfterSstvTimer);
    serialAfterSstvTimer = 0;
    run();
  }

  function serialRunAfterSstv(run) {
    const sstv = window.FMNW_SSTV;
    if (!(sstv && sstv.viewOn && typeof sstv.setView === 'function')) {
      run();
      return;
    }
    serialAfterSstv = run;
    sstv.setView(false);
    if (serialAfterSstvTimer) clearTimeout(serialAfterSstvTimer);
    serialAfterSstvTimer = setTimeout(() => {
      serialAfterSstvTimer = 0;
      if (!serialAfterSstv) return;
      const run = serialAfterSstv;
      serialAfterSstv = null;
      run();
    }, 800);
  }

  function serialRunRadioAction(action) {
    if (action === 'scan') {
      send({ cmd: 'scan', enabled: !(st && st.scan && st.scan.enabled) });
    } else if (action === 'next') {
      serialNextTg();
    } else if (action === 'favnext') {
      send({ cmd: 'tg_step', dir: 1 });
    } else if (action === 'favprev') {
      send({ cmd: 'tg_step', dir: -1 });
    } else if (action === 'favactive') {
      serialCycleTg(activeFavoriteTgs(), 'Keine aktive Favoriten-TG in den letzten 10 Sekunden');
    } else if (action === 'buddy') {
      serialCycleTg(recentBuddyTgs(false), 'Kein aktiver Buddy in den letzten 10 Sekunden');
    } else if (action === 'buddy2') {
      serialCycleTg(recentBuddyTgs(true), 'Kein Buddy mit zwei Sternen in den letzten 10 Sekunden');
    } else if (action === 'home') {
      serialHomeTg();
    } else if (action === 'back') {
      serialBackTg();
    }
  }

  function serialApplyAction(line, cfg, down, asDouble) {
    const action = asDouble ? (cfg.double || 'off') : cfg.action;
    const latch = action === 'ptt' && (asDouble || cfg.latch || pttLatchMode);
    if (action === 'ptt' && latch) {
      if (down) serialToggleLatch();
      return;
    }
    if (action === 'ptt') {
      if (down) serialHold.add(line);
      else serialHold.delete(line);
      if (!serialWantsTx()) {
        serialNotice = '';
        if (pttSource === 'serial') releasePtt();
        return;
      }
      if (down) trySerialPtt();
      return;
    }
    if (!down) return;
    if (action === 'scan' || action === 'next' || action === 'favnext' || action === 'favprev'
        || action === 'favactive' || action === 'buddy' || action === 'buddy2'
        || action === 'home' || action === 'back') {
      serialRunAfterSstv(() => serialRunRadioAction(action));
      return;
    }
    if (action === 'mute') {
      const on = !rxMutes.has('serial');
      FMNW.muteRx('serial', on);
      showNotice(on ? 'Empfang stumm' : 'Empfang wieder an');
    } else if (action === 'micmute') {
      serialMicMute();
    } else if (action === 'sstvmute') {
      serialSstvMute();
    } else if (action === 'volup') {
      serialVolStep(1);
    } else if (action === 'voldown') {
      serialVolStep(-1);
    } else if (action === 'record') {
      send({ cmd: 'rec', on: !(st && st.rec && st.rec.on) });
    } else if (action === 'funk' || action === 'sstv' || action === 'view') {
      serialShowTab(action);
    }
  }

  function serialShowTab(action) {
    const sstv = window.FMNW_SSTV;
    const onSstv = !!(sstv && sstv.viewOn);
    const id = action === 'funk' ? 'tab-funk'
      : action === 'sstv' ? 'tab-sstv'
      : (onSstv ? 'tab-funk' : 'tab-sstv');
    const tab = $(id);
    if (tab) tab.click();
  }

  function serialLine(line, down) {
    if (down) serialDown.add(line);
    else serialDown.delete(line);
    const cfg = serialCfg(line);
    const dbl = cfg.double && cfg.double !== 'off' ? cfg.double : 'off';
    if (dbl === 'off') {
      serialApplyAction(line, cfg, down, false);
      return;
    }
    if (!down) {
      if (cfg.action === 'ptt' && !cfg.latch && serialHold.has(line)) serialApplyAction(line, cfg, false, false);
      return;
    }
    const now = Date.now();
    const tap = serialTap[line];
    if (tap && now - tap.at <= SERIAL_DBL_MS) {
      serialPtt.cancel(tap.timer);
      delete serialTap[line];
      serialApplyAction(line, cfg, true, true);
      return;
    }
    if (tap) serialPtt.cancel(tap.timer);
    serialTap[line] = {
      at: now,
      timer: serialPtt.after(SERIAL_DBL_MS, () => {
        delete serialTap[line];
        const nowCfg = serialCfg(line);
        if (nowCfg.action === 'ptt' && !nowCfg.latch && !pttLatchMode && !serialDown.has(line)) return;
        serialApplyAction(line, nowCfg, true, false);
      }),
    };
  }

  function trySerialPtt() {
    const want = serialWantsTx();
    if (!want || pttDown) return;
    if (!wsOpen) {
      if (serialNotice !== 'link') {
        serialNotice = 'link';
        showNotice('Senden nicht möglich: nicht verbunden');
      }
      return;
    }
    if (!ctx || ctx.state !== 'running') {
      if (serialNotice !== 'audio') {
        serialNotice = 'audio';
        showNotice('Bitte einmal in die Seite klicken – erst dann sind Ton und Mikrofon frei.');
      }
      return;
    }
    serialNotice = '';
    pressPtt('serial');
  }

  function sstvTalking() {
    if (!st || st.state !== 'verbunden' || (st.tx && st.tx.active)) return false;
    const sstv = st.sstv && typeof st.sstv === 'object' ? st.sstv : {};
    const tgs = Array.isArray(sstv.tgs) ? sstv.tgs : [26599, 265990];
    const act = sstv.activity && typeof sstv.activity === 'object' ? sstv.activity : null;
    if (act) {
      for (const tg of tgs) if (act[tg]) return true;
      return false;
    }
    return !!sstv.busy;
  }
  const serialLedPrev = {
    dataTerminalReady: { steady: false, blink: false, mode: 'off' },
    requestToSend: { steady: false, blink: false, mode: 'off' },
    txd: { steady: false, blink: false, mode: 'off' },
  };

  function serialPttRestBlink() {
    if (!txConfirmed()) return false;
    const maxS = st && st.tx ? st.tx.max_s : 0;
    if (!maxS) return false;
    return Math.max(0, maxS - txElapsed()) <= 15;
  }

  function serialApplyOutputs() {
    const api = window.FMNW_SERIAL;
    if (!serialPtt || !api || typeof api.signalOn !== 'function' || typeof api.ledMode !== 'function') return;
    const map = serialMap();
    const outs = map && map.outputs ? map.outputs : {};
    const blinks = map && map.blinks ? map.blinks : {};
    const own = st && st.callsign ? st.callsign : '';
    const buddies = st && Array.isArray(st.buddies) ? st.buddies : [];
    let buddyhold = false;
    for (const call of buddies) {
      if (buddyShown(call)) { buddyhold = true; break; }
    }
    const talker = st && st.talker && st.talker.call ? String(st.talker.call) : '';
    const info = {
      active: activeItems,
      buddies: buddies,
      buddySwitch: st && Array.isArray(st.buddy_switch) ? st.buddy_switch : [],
      monitor: st && Array.isArray(st.monitor) ? st.monitor : [],
      favoriteSwitch: st && Array.isArray(st.favorite_switch) ? st.favorite_switch : [],
      own: own,
      sstv: sstvTalking(),
      mute: rxMutes.size > 0,
      ptt: !pttRefused && (pttDown || pttLatched || serialLatchWant || serialHold.size > 0),
      buddyhold: buddyhold,
      scanhold: !!(st && st.scan && st.scan.holding_tg !== null && st.scan.holding_tg !== undefined),
      sstvtx: !!(FMNW.sstvTx && txConfirmed()),
      sstvmute: rxMutes.has('sstv'),
      micmute: micMuted,
      rx: !!(talker && (!own || baseCall(talker) !== baseCall(own))),
      link: !!(wsOpen && st && st.state === 'verbunden' && st.link !== false),
      scan: !!(st && st.scan && st.scan.enabled),
    };
    const restBlink = serialPttRestBlink();
    const want = {};
    for (const pin of ['dataTerminalReady', 'requestToSend', 'txd']) {
      const steadyAct = outs[pin] || 'off';
      let steady = api.signalOn(steadyAct, info);
      let blink = api.signalOn(blinks[pin] || 'off', info);
      if (steadyAct === 'ptt' && steady && restBlink) {
        steady = false;
        blink = true;
      }
      serialLedPrev[pin] = api.ledMode(steady, blink, serialLedPrev[pin]);
      want[pin] = serialLedPrev[pin].mode;
    }
    serialPtt.wantOutputs(want);
  }

  function setupSerialPtt() {
    const api = window.FMNW_SERIAL;
    if (!api || !api.SerialPtt.supported()) return;
    const beat = () => { trySerialPtt(); serialApplyOutputs(); };
    serialPtt = api.createPtt({ onLine: serialLine, onOpen: serialApplyOutputs, onBeat: beat });
    navigator.serial.addEventListener('connect', () => serialPtt.autoConnect());
    navigator.serial.addEventListener('disconnect', (e) => {
      serialPtt.lost(e.target);
      serialClearTaps();
      serialDown.clear();
      serialLatchWant = false;
      serialHold.clear();
      if (pttSource === 'serial') releasePtt();
    });
    window.addEventListener('storage', (ev) => {
      if (ev.key === LS_PTT_LATCH) {
        const on = ev.newValue === '1';
        if (on !== pttLatchMode) setPttLatchMode(on);
        return;
      }
      if (ev.key !== api.LS_MAP && ev.key !== 'fmnw-serial-latch') return;
      const map = serialMap();
      if (map) {
        for (const line of Array.from(serialHold)) {
          if (!map[line] || map[line].action !== 'ptt' || map[line].latch || pttLatchMode) serialHold.delete(line);
        }
        const anyLatch = serialAnyPttLatch();
        if (anyLatch !== pttLatchMode) {
          pttLatchMode = anyLatch;
          try { localStorage.setItem(LS_PTT_LATCH, pttLatchMode ? '1' : '0'); } catch (e) { /* ohne Speicher */ }
          paintPttMode();
        }
        if (!anyLatch && !pttLatchMode) serialLatchWant = false;
      }
      if (!serialWantsTx() && (pttSource === 'serial' || pttLatchedNow()) && !serialHold.size) releasePtt();
      serialApplyOutputs();
    });
    window.addEventListener('pagehide', () => { serialClearTaps(); if (serialPtt) serialPtt.close(); });
    const again = (left) => {
      serialPtt.autoConnect().then((ok) => {
        if (!ok && left > 0 && api.SerialPtt.wanted()) setTimeout(() => again(left - 1), 250);
      });
    };
    again(12);
    setInterval(beat, 250);
    // Hat eine andere Seite den Adapter kurz geöffnet, danach wieder verbinden.
    setInterval(() => { if (serialPtt) serialPtt.autoConnect(); }, 1000);
  }

  // --- Trägheit mitschreiben -----------------------------------------------
  // Kommt die Seite oder der Adapter nicht nach, steht es hier. Das Protokoll übersteht
  // ein Neuladen: localStorage „fmnw-lag“, die letzten 40 Einträge.
  const LS_LAG = 'fmnw-lag';
  const LAG_STEP_MS = 1000;
  const LAG_EVERY = 30;       // Auswertung alle 30 Schritte
  const LAG_LIMIT_MS = 100;   // mittlere Verspätung, ab der etwas nicht stimmt
  function setupLagLog() {
    let at = performance.now();
    let sum = 0;
    let max = 0;
    let n = 0;
    let skip = true;          // Rückkehr aus dem Hintergrund: laufenden Schritt nicht werten
    document.addEventListener('visibilitychange', () => { skip = true; n = 0; sum = 0; max = 0; });
    const note = async (lag, worst) => {
      const s = serialPtt ? await serialPtt.takeStats() : null;
      const slow = !!s && (s.slow > 0 || (s.polls > 0 && s.ms / s.polls > 40));
      if (lag < LAG_LIMIT_MS && !slow) return;
      const row = {
        t: new Date().toISOString(), up: Math.round(performance.now() / 60000),
        lag: Math.round(lag), max: Math.round(worst), nodes: document.getElementsByTagName('*').length,
        heap: performance.memory ? Math.round(performance.memory.usedJSHeapSize / 1e6) : 0,
        polls: s ? s.polls : 0, ms: s && s.polls ? Math.round(s.ms / s.polls) : 0, slow: s ? s.slow : 0,
      };
      let rows = [];
      try { rows = JSON.parse(localStorage.getItem(LS_LAG) || '[]'); } catch (e) { rows = []; }
      if (!Array.isArray(rows)) rows = [];
      rows.push(row);
      try { localStorage.setItem(LS_LAG, JSON.stringify(rows.slice(-40))); } catch (e) { /* ohne Speicher */ }
      console.warn('FMNW träge', JSON.stringify(row));
    };
    const step = () => {
      const t = performance.now();
      const late = Math.max(0, t - at - LAG_STEP_MS);
      at = t;
      if (!document.hidden && !skip) {
        sum += late;
        max = Math.max(max, late);
        if (++n >= LAG_EVERY) {
          note(sum / n, max);
          n = 0; sum = 0; max = 0;
        }
      }
      skip = false;
      setTimeout(step, LAG_STEP_MS);
    };
    setTimeout(step, LAG_STEP_MS);
  }

  // --- Start -------------------------------------------------------------
  if (!micAvailable()) showMicError(true);
  setupLayout();
  setupKeys();
  setupFavs();
  setupBuddyBar();
  $('hist-list').addEventListener('click', (e) => {
    const b = e.target.closest('.h-buddy');
    if (b) stepBuddy(b.dataset.call);
  });
  $('lastheard').addEventListener('click', (e) => {
    const b = e.target.closest('.h-buddy');
    if (b) stepBuddy(b.dataset.call);
  });
  $('buddy-items').addEventListener('click', (e) => {
    const star = e.target.closest('.buddy-star');
    if (star && star.dataset.call) {
      send({ cmd: 'buddy_switch', call: star.dataset.call, on: !buddySwitchOf(star.dataset.call) });
      return;
    }
    const eye = e.target.closest('.buddy-eye');
    if (eye) {
      openBuddyHeard(eye.dataset.call, false);
      return;
    }
    const b = e.target.closest('.buddy-rm');
    if (b && b.dataset.call) {
      askBuddyRemove(b.dataset.call);
      return;
    }
    const row = e.target.closest('.buddy-item');
    const talkTg = row && row.dataset.tg ? Number(row.dataset.tg) : 0;
    const edit = e.target.closest('.buddy-name-btn, .buddy-name-edit');
    const note = e.target.closest('.buddy-note');
    // Spricht der Buddy, wechselt ein Tipp auf die Zeile wie in der Monitor-Tabelle.
    // Den Namen ändert dann nur der Knopf „Name“.
    if (edit || (note && !talkTg)) {
      const src = edit || note;
      const call = (src.dataset && src.dataset.call) || (row && row.querySelector('.buddy-call')
        ? row.querySelector('.buddy-call').textContent : '');
      if (row && call) startBuddyNameEdit(row, call);
      return;
    }
    if (talkTg && !(st && st.tg === talkTg)) send({ cmd: 'select_tg', tg: talkTg });
  });
  setupAudioUnlock();
  setupDevices();
  setupPtt();
  setupHotkeys();
  setupRc28();
  setupSerialPtt();
  setupLagLog();
  render();
  renderActive();
  renderLastheard();
  connect();
  loadCustomTgNames();
  showVersion();
  checkUpdate();
  setInterval(checkUpdate, UPDATE_POLL_MS);
  setInterval(tick, 250);
  requestAnimationFrame(animate);
})();

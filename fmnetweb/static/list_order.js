/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* Listen auf der Funkseite von Hand tauschen und in der Höhe ziehen. Plätze und Höhen gelten nur in diesem Browser. */
'use strict';
(function () {
  const KEY = 'fmnw-list-place';
  const IDS = ['hist', 'mon', 'active-card', 'lh', 'buddy-card'];
  const DEFAULT = ['hist', 'active-card', 'mon', 'lh', 'buddy-card'];
  const HKEY = 'fmnw-list-height';
  const MIN_H = 144;
  const MAX_H = 960;
  const BOX = '.hist-list, .active-box, .lh-box, #monitor, .buddy-box';
  const TKEY = 'fmnw-tablet-lists';

  function app() { return document.querySelector('main.app'); }
  function radio() { return document.querySelector('.col-radio'); }
  function side() { return document.querySelector('.col-side'); }

  function clean(raw) {
    const seen = new Set();
    const slots = [];
    const take = (id) => {
      if (IDS.indexOf(id) < 0 || seen.has(id) || slots.length >= 5) return;
      seen.add(id);
      slots.push(id);
    };
    if (Array.isArray(raw)) raw.forEach(take);
    else if (raw && Array.isArray(raw.slots)) raw.slots.forEach(take);
    else if (raw && typeof raw === 'object') {
      const top = Array.isArray(raw.top) ? raw.top : [];
      const under = Array.isArray(raw.under) ? raw.under : [];
      const sideIds = Array.isArray(raw.side) ? raw.side : [];
      const foot = Array.isArray(raw.foot) ? raw.foot : [];
      take(top[0]);
      take(sideIds[0]);
      take(under[0]);
      take(sideIds[1]);
      take(foot[0]);
      top.concat(under, sideIds, foot).forEach(take);
    }
    DEFAULT.forEach(take);
    IDS.forEach(take);
    return slots;
  }

  function load() {
    try { return clean(JSON.parse(localStorage.getItem(KEY) || 'null')); }
    catch (e) { return clean(null); }
  }

  function save(slots) {
    try {
      if (same(slots, DEFAULT)) localStorage.removeItem(KEY);
      else localStorage.setItem(KEY, JSON.stringify({ slots: slots }));
    } catch (e) { /* ohne Speicher */ }
  }

  function same(a, b) {
    return JSON.stringify(a) === JSON.stringify(b);
  }

  function apply(slots) {
    const host = app();
    const left = radio();
    const right = side();
    if (!host || !left || !right) return;
    const node = (i) => document.getElementById(slots[i]);
    const topLeft = node(0);
    const topRight = node(1);
    const lowLeft = node(2);
    const lowRight = node(3);
    const foot = node(4);
    if (!topLeft || !topRight || !lowLeft || !lowRight || !foot) return;

    const display = document.getElementById('display');
    if (display && display.parentElement === left) display.after(topLeft);
    else left.insertBefore(topLeft, left.firstChild);

    const bar = document.getElementById('buddy-bar');
    if (bar && bar.parentElement === left) bar.after(lowLeft);
    else topLeft.after(lowLeft);

    const band = right.querySelector('.band-card');
    if (band) band.after(topRight);
    else right.insertBefore(topRight, right.firstChild);
    topRight.after(lowRight);
    right.after(foot);

    for (const id of IDS) {
      const card = document.getElementById(id);
      if (card) card.classList.toggle('list-foot', card === foot);
    }
    const custom = !same(slots, DEFAULT);
    host.classList.toggle('list-place-custom', custom);
    slots.forEach((id, i) => {
      const card = document.getElementById(id);
      if (!card) return;
      card.style.order = custom ? String(4 + i) : '';
    });
  }

  function rowOf(slots, id) {
    const i = slots.indexOf(id);
    if (i === 4) return 'foot';
    if (i === 0 || i === 1) return 'row0';
    if (i === 2 || i === 3) return 'row1';
    return '';
  }

  function clampH(n) {
    n = Math.round(Number(n));
    if (!isFinite(n)) return 0;
    return Math.max(MIN_H, Math.min(MAX_H, n));
  }

  function loadHeights() {
    const out = { row0: 0, row1: 0, foot: 0 };
    try {
      const raw = JSON.parse(localStorage.getItem(HKEY) || 'null');
      if (raw && typeof raw === 'object') {
        for (const key of ['row0', 'row1', 'foot']) {
          const n = Number(raw[key]);
          if (n >= MIN_H) out[key] = clampH(n);
        }
      }
    } catch (e) { /* Standardhöhe */ }
    return out;
  }

  function saveHeights(heights) {
    try {
      if (!heights.row0 && !heights.row1 && !heights.foot) localStorage.removeItem(HKEY);
      else localStorage.setItem(HKEY, JSON.stringify(heights));
    } catch (e) { /* ohne Speicher */ }
  }

  function boxOf(card) {
    return card && card.querySelector(BOX);
  }

  function captureListScroll() {
    return [...document.querySelectorAll(BOX)].map((box) => [box, box.scrollTop]);
  }

  function restoreListScroll(saved) {
    for (const item of saved) item[0].scrollTop = item[1];
  }

  function applyHeights(slots, heights) {
    const keys = ['row0', 'row0', 'row1', 'row1', 'foot'];
    slots.forEach((id, i) => {
      const box = boxOf(document.getElementById(id));
      if (!box) return;
      const h = heights[keys[i]];
      box.style.height = h ? h + 'px' : '';
    });
  }

  function addResize() {
    for (const id of IDS) {
      const card = document.getElementById(id);
      if (!card || card.querySelector('.list-resize')) continue;
      const bar = document.createElement('button');
      bar.type = 'button';
      bar.className = 'list-resize';
      bar.title = 'Listenhöhe ändern';
      bar.setAttribute('aria-label', 'Listenhöhe ändern');
      card.appendChild(bar);
    }
  }

  function cleanTablet(raw) {
    const src = Array.isArray(raw) ? raw : (raw && Array.isArray(raw.lists) ? raw.lists : []);
    const out = [];
    for (const id of src) {
      if (IDS.indexOf(id) < 0 || out.indexOf(id) >= 0 || out.length >= 4) continue;
      out.push(id);
    }
    return out;
  }

  function loadTablet() {
    try { return cleanTablet(JSON.parse(localStorage.getItem(TKEY) || 'null')); }
    catch (e) { return []; }
  }

  function saveTablet(picked) {
    try {
      if (!picked.length) localStorage.removeItem(TKEY);
      else localStorage.setItem(TKEY, JSON.stringify({ lists: picked }));
    } catch (e) { /* ohne Speicher */ }
  }

  function paintStars(picked) {
    for (const id of IDS) {
      const card = document.getElementById(id);
      const star = card && card.querySelector('.list-star');
      if (!star) continue;
      const on = picked.indexOf(id) >= 0;
      star.classList.toggle('on', on);
      star.setAttribute('aria-pressed', on ? 'true' : 'false');
      star.textContent = on ? '★' : '☆';
      star.disabled = !on && picked.length >= 4;
    }
  }

  function addStars() {
    for (const id of IDS) {
      const card = document.getElementById(id);
      const sum = card && card.querySelector('summary');
      if (!sum || sum.querySelector('.list-star')) continue;
      const star = document.createElement('button');
      star.type = 'button';
      star.className = 'list-star';
      star.title = 'In Tablet-Ansicht zeigen';
      star.setAttribute('aria-label', 'In Tablet-Ansicht zeigen');
      star.textContent = '☆';
      sum.appendChild(star);
    }
  }

  function tabletBand() {
    const host = app();
    if (!host || !host.classList.contains('tablet-on') || host.classList.contains('sstv-on')) return null;
    const band = host.querySelector(':scope > .band-card');
    return band || null;
  }

  function clearTabletRails() {
    const host = app();
    if (!host) return;
    host.classList.remove('tablet-lists');
    host.classList.remove('toolbar-stack');
    for (const id of IDS) {
      const card = document.getElementById(id) || host.querySelector('#' + id);
      if (card) card.classList.remove('list-tablet');
    }
    host.querySelectorAll(':scope > .tablet-lists-left, :scope > .tablet-lists-right').forEach((rail) => {
      while (rail.firstChild) host.appendChild(rail.firstChild);
      rail.remove();
    });
  }

  function tabletToolbarFits() {
    const band = tabletBand();
    if (!band) return false;
    const nodes = [band, band.querySelector('.skin-ctrl-toolbar'), band.querySelector('.skin-ctrl-scan')];
    if (!nodes.every((node) => !node || node.scrollWidth <= node.clientWidth + 2)) return false;
    // Die Tasten schrumpfen mit, die Zeile bleibt dann gleich breit.
    // Abgeschnittene Beschriftung zählt deshalb als „passt nicht“.
    const buttons = band.querySelectorAll('.skin-ctrl-toolbar .key, .skin-ctrl-toolbar .sstv-mini, .skin-ctrl-toolbar #band-scan');
    for (const btn of buttons) {
      if (btn.classList.contains('skin-k-scan-hidden')) continue;
      if (btn.clientWidth < 1 || getComputedStyle(btn).display === 'none') continue;
      if (btn.scrollWidth > btn.clientWidth + 1) return false;
    }
    const box = band.getBoundingClientRect();
    const zoom = band.querySelector('.band-zoom');
    if (!zoom) return true;
    const z = zoom.getBoundingClientRect();
    return z.width < 1 || (z.left >= box.left - 1 && z.right <= box.right + 1);
  }

  function hideTabletLists(slots, heights) {
    const host = app();
    const had = host && host.querySelector(':scope > .tablet-lists-left, :scope > .tablet-lists-right');
    clearTabletRails();
    if (had) {
      apply(slots);
      applyHeights(slots, heights);
    }
    return !!had;
  }

  function placeTablet(picked, slots, heights) {
    const band = tabletBand();
    if (!band || !picked.length) {
      if (hideTabletLists(slots, heights) && band) window.dispatchEvent(new Event('resize'));
      return;
    }
    const host = app();
    let left = host.querySelector(':scope > .tablet-lists-left');
    let right = host.querySelector(':scope > .tablet-lists-right');
    if (!left) {
      left = document.createElement('div');
      left.className = 'tablet-lists-left';
    }
    if (!right) {
      right = document.createElement('div');
      right.className = 'tablet-lists-right';
    }
    if (left.nextElementSibling !== band) host.insertBefore(left, band);
    if (band.nextElementSibling !== right) band.after(right);
    const rightIds = picked.slice(0, 2);
    const leftIds = picked.slice(2, 4);
    const cards = {};
    for (const id of IDS) cards[id] = document.getElementById(id);
    left.replaceChildren();
    right.replaceChildren();
    for (const id of leftIds) {
      if (cards[id]) left.appendChild(cards[id]);
    }
    for (const id of rightIds) {
      if (cards[id]) right.appendChild(cards[id]);
    }
    left.hidden = leftIds.length === 0;
    right.hidden = rightIds.length === 0;
    host.classList.toggle('tablet-lists', picked.length > 0);
    for (const id of IDS) {
      const card = document.getElementById(id);
      if (!card) continue;
      card.classList.toggle('list-tablet', picked.indexOf(id) >= 0);
      if (picked.indexOf(id) >= 0) card.style.order = '';
      const box = boxOf(card);
      if (box && picked.indexOf(id) >= 0) box.style.height = '';
    }
    host.classList.remove('toolbar-stack');
    void host.offsetWidth;
    if (!tabletToolbarFits()) {
      host.classList.add('toolbar-stack');
      void host.offsetWidth;
    }
    if (!tabletToolbarFits()) {
      hideTabletLists(slots, heights);
    }
    window.dispatchEvent(new Event('resize'));
  }

  function addHandles() {
    for (const id of IDS) {
      const card = document.getElementById(id);
      const sum = card && card.querySelector('summary');
      if (!sum || sum.querySelector('.list-grip')) continue;
      const grip = document.createElement('button');
      grip.type = 'button';
      grip.className = 'list-grip';
      grip.title = 'Liste verschieben';
      grip.setAttribute('aria-label', 'Liste verschieben');
      grip.textContent = '⠿';
      sum.insertBefore(grip, sum.firstChild);
    }
  }

  function listFromPoint(x, y) {
    const el = document.elementFromPoint(x, y);
    if (!(el instanceof Element)) return null;
    const card = el.closest('#hist, #mon, #active-card, #lh, #buddy-card');
    return card && IDS.indexOf(card.id) >= 0 ? card : null;
  }

  function start() {
    if (!app() || !radio() || !side()) return;
    addHandles();
    addResize();
    addStars();
    let slots = load();
    let heights = loadHeights();
    let picked = loadTablet();
    let placing = false;
    let settleTimer = 0;
    let toolbarWatched = false;
    function watchToolbar() {
      if (toolbarWatched) return;
      const toolbar = document.querySelector('.skin-ctrl-toolbar');
      if (!toolbar) return;
      toolbarWatched = true;
      new MutationObserver(() => syncPlace()).observe(toolbar, { childList: true, characterData: true, subtree: true });
    }
    let scrollWant = [];
    let scrollRaf = 0;
    let dragId = '';
    let grip = null;
    let pointerDrag = false;
    let resize = null;
    let drag = null;
    let placePending = false;
    function syncPlace(settled) {
      if (placing) return;
      // Während des Ziehens die Plätze nicht neu setzen. Sonst verschwindet
      // die Lücke und die übrige Liste wächst auf die ganze Spaltenhöhe.
      if (dragId) {
        placePending = true;
        return;
      }
      watchToolbar();
      placing = true;
      const saved = captureListScroll();
      try {
        apply(slots);
        applyHeights(slots, heights);
        placeTablet(picked, slots, heights);
        paintStars(picked);
      } finally {
        placing = false;
        restoreListScroll(saved);
        // Im verdeckten Tab läuft kein Bildaufruf. Nur den letzten Stand merken, sonst stauen sie sich.
        scrollWant = saved;
        if (!scrollRaf) scrollRaf = requestAnimationFrame(() => { scrollRaf = 0; restoreListScroll(scrollWant); });
      }
      if (settled) return;
      if (settleTimer) clearTimeout(settleTimer);
      settleTimer = setTimeout(() => {
        settleTimer = 0;
        syncPlace(true);
      }, 180);
    }
    syncPlace();
    setTimeout(syncPlace, 0);
    window.addEventListener('resize', () => syncPlace());
    const host = app();
    if (host) {
      let tabletKey = (host.classList.contains('tablet-on') ? '1' : '0') + (host.classList.contains('sstv-on') ? '1' : '0');
      new MutationObserver(() => {
        const next = (host.classList.contains('tablet-on') ? '1' : '0') + (host.classList.contains('sstv-on') ? '1' : '0');
        if (next === tabletKey) return;
        tabletKey = next;
        syncPlace();
      }).observe(host, { attributes: true, attributeFilter: ['class'] });
    }

    function clearMarks() {
      for (const id of IDS) {
        const node = document.getElementById(id);
        if (node) node.classList.remove('list-drop');
      }
      const slot = document.querySelector('.list-drag-slot');
      if (slot) slot.classList.remove('list-drop');
    }

    function freezeTabletZones() {
      const frozen = [];
      if (!tabletBand()) return frozen;
      for (const id of picked) {
        const node = document.getElementById(id);
        if (!node || !node.classList.contains('list-tablet')) continue;
        const box = node.getBoundingClientRect();
        frozen.push({ node: node, flex: node.style.flex, height: node.style.height });
        node.style.flex = '0 0 auto';
        node.style.height = Math.round(box.height) + 'px';
      }
      return frozen;
    }

    function thawTabletZones(frozen) {
      if (!frozen) return;
      for (const item of frozen) {
        item.node.style.flex = item.flex;
        item.node.style.height = item.height;
      }
    }

    function lift(card, ev) {
      const box = card.getBoundingClientRect();
      const frozen = freezeTabletZones();
      const slot = document.createElement('div');
      slot.className = 'list-drag-slot';
      slot.style.height = Math.round(box.height) + 'px';
      card.before(slot);
      card.classList.add('list-dragging');
      card.style.position = 'fixed';
      card.style.left = Math.round(box.left) + 'px';
      card.style.top = Math.round(box.top) + 'px';
      card.style.width = Math.round(box.width) + 'px';
      card.style.height = Math.round(box.height) + 'px';
      card.style.margin = '0';
      card.style.zIndex = '80';
      card.style.pointerEvents = 'none';
      card.style.boxSizing = 'border-box';
      drag = {
        card: card,
        slot: slot,
        frozen: frozen,
        dx: ev.clientX - box.left,
        dy: ev.clientY - box.top,
      };
    }

    function moveLift(ev) {
      if (!drag) return;
      drag.card.style.left = Math.round(ev.clientX - drag.dx) + 'px';
      drag.card.style.top = Math.round(ev.clientY - drag.dy) + 'px';
    }

    function dropLift() {
      if (!drag) return;
      const card = drag.card;
      card.classList.remove('list-dragging');
      card.style.position = '';
      card.style.left = '';
      card.style.top = '';
      card.style.width = '';
      card.style.height = '';
      card.style.margin = '';
      card.style.zIndex = '';
      card.style.pointerEvents = '';
      card.style.boxSizing = '';
      if (drag.slot) drag.slot.remove();
      thawTabletZones(drag.frozen);
      drag = null;
    }

    function onMove(ev) {
      if (resize) {
        if (ev.type === 'mousemove' && resize.pointer) return;
        const next = clampH(resize.startH + (ev.clientY - resize.startY));
        heights[resize.row] = next;
        applyHeights(slots, heights);
        return;
      }
      if (!dragId) return;
      if (ev.type === 'mousemove' && pointerDrag) return;
      moveLift(ev);
      clearMarks();
      const hit = document.elementFromPoint(ev.clientX, ev.clientY);
      const slot = drag && drag.slot;
      if (slot && hit instanceof Element && slot.contains(hit)) {
        slot.classList.add('list-drop');
        return;
      }
      const over = listFromPoint(ev.clientX, ev.clientY);
      if (over && over.id !== dragId && (!tabletBand() || picked.indexOf(over.id) >= 0)) over.classList.add('list-drop');
    }

    function onUp(ev) {
      if (resize) {
        if (ev.type === 'mouseup' && resize.pointer) {
          resize.pointer = false;
          return;
        }
        try { if (resize.bar && ev.pointerId != null) resize.bar.releasePointerCapture?.(ev.pointerId); } catch (e) { /* Zeiger schon frei */ }
        resize = null;
        saveHeights(heights);
        window.dispatchEvent(new Event('resize'));
        return;
      }
      if (ev.type === 'mouseup' && pointerDrag) {
        pointerDrag = false;
        return;
      }
      if (!dragId) return;
      const id = dragId;
      dragId = '';
      pointerDrag = false;
      dropLift();
      try { if (grip && ev.pointerId != null) grip.releasePointerCapture?.(ev.pointerId); } catch (e) { /* Zeiger schon frei */ }
      const over = listFromPoint(ev.clientX, ev.clientY);
      clearMarks();
      grip = null;
      const refresh = () => {
        if (!placePending) return;
        placePending = false;
        syncPlace();
      };
      if (!over || over.id === id) {
        refresh();
        return;
      }
      if (tabletBand()) {
        const from = picked.indexOf(id);
        const to = picked.indexOf(over.id);
        if (from < 0 || to < 0) {
          refresh();
          return;
        }
        picked[from] = over.id;
        picked[to] = id;
        placeTablet(picked, slots, heights);
        saveTablet(picked);
        refresh();
        return;
      }
      const from = slots.indexOf(id);
      const to = slots.indexOf(over.id);
      if (from < 0 || to < 0) {
        refresh();
        return;
      }
      slots[from] = over.id;
      slots[to] = id;
      apply(slots);
      applyHeights(slots, heights);
      save(slots);
      refresh();
    }

    function onDown(ev) {
      if (ev.type === 'mousedown' && (pointerDrag || (resize && resize.pointer))) return;
      if (ev.target instanceof Element && ev.target.closest('.list-star')) return;
      const bar = ev.target instanceof Element ? ev.target.closest('.list-resize') : null;
      if (bar && tabletBand()) return;
      if (bar && !ev.button) {
        const card = bar.closest('#hist, #mon, #active-card, #lh, #buddy-card');
        const box = boxOf(card);
        const row = card && rowOf(slots, card.id);
        if (!card || !box || !row || !card.open) return;
        ev.preventDefault();
        ev.stopPropagation();
        resize = {
          row: row,
          bar: bar,
          startY: ev.clientY,
          startH: Math.round(box.getBoundingClientRect().height),
          pointer: ev.type === 'pointerdown',
        };
        try { if (ev.pointerId != null) bar.setPointerCapture?.(ev.pointerId); } catch (e) { /* ohne Fang */ }
        return;
      }
      if (ev.type === 'mousedown' && pointerDrag) return;
      const handle = ev.target instanceof Element ? ev.target.closest('.list-grip') : null;
      if (!handle || ev.button) return;
      const card = handle.closest('#hist, #mon, #active-card, #lh, #buddy-card');
      if (!card) return;
      if (tabletBand() && picked.indexOf(card.id) < 0) return;
      ev.preventDefault();
      ev.stopPropagation();
      dragId = card.id;
      grip = handle;
      pointerDrag = ev.type === 'pointerdown';
      try { if (ev.pointerId != null) handle.setPointerCapture?.(ev.pointerId); } catch (e) { /* ohne Fang */ }
      lift(card, ev);
    }
    document.addEventListener('pointerdown', onDown);
    document.addEventListener('pointermove', onMove);
    document.addEventListener('pointerup', onUp);
    document.addEventListener('pointercancel', onUp);
    document.addEventListener('mousedown', onDown);
    document.addEventListener('mousemove', onMove);
    document.addEventListener('mouseup', onUp);
    document.addEventListener('click', (ev) => {
      if (!(ev.target instanceof Element)) return;
      if (ev.target.closest('.list-grip')) {
        ev.preventDefault();
        ev.stopPropagation();
        return;
      }
      const star = ev.target.closest('.list-star');
      if (!star) return;
      ev.preventDefault();
      ev.stopPropagation();
      const card = star.closest('#hist, #mon, #active-card, #lh, #buddy-card');
      if (!card) return;
      const at = picked.indexOf(card.id);
      if (at >= 0) picked.splice(at, 1);
      else if (picked.length < 4) picked.push(card.id);
      else return;
      saveTablet(picked);
      paintStars(picked);
      if (tabletBand() || (app() && app().classList.contains('tablet-lists'))) syncPlace();
    }, true);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();

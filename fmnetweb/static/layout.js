// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
// Layout der Farb-Skins: Band, Bedienfeld, Favoriten und eigene TG-Namen.
(function () {
  const ADD_ID = 'k-fav-add';
  const MONITOR_MAX = 28;
  let customNames = {};
  let monitorTgs = [];
  let switchTgs = [];

  function currentTg() {
    const el = document.getElementById('d-tg');
    const m = String(el && el.textContent || '').match(/(\d{1,8})/);
    return m ? Number(m[1]) : null;
  }

  function uiLang() {
    return window.FMNW_LANG || document.documentElement.lang || 'de';
  }

  function t(de, en) {
    return uiLang() === 'en' ? en : de;
  }

  function notice(text) {
    const n = document.getElementById('notice');
    if (!n) return;
    n.textContent = text;
    n.classList.remove('hidden');
    clearTimeout(notice.t);
    notice.t = setTimeout(() => n.classList.add('hidden'), 4000);
  }

  function favoritesFromPage() {
    const text = String((document.getElementById('favs') || {}).textContent || '');
    if (!text) return null;
    const nums = text.match(/\d{1,8}/g);
    return nums ? nums.map(Number) : [];
  }

  function paint(favs) {
    const btn = document.getElementById(ADD_ID);
    if (!btn) return;
    const tg = currentTg();
    const on = !!(tg && favs.indexOf(tg) >= 0);
    btn.disabled = !tg;
    btn.setAttribute('aria-pressed', on ? 'true' : 'false');
    btn.textContent = on ? t('TG gespeichert', 'TG saved') : t('TG Speicher', 'Save TG');
    btn.setAttribute('aria-label', on
      ? t('TG ' + tg + ' ist schon gespeichert', 'TG ' + tg + ' is already saved')
      : (tg ? t('TG ' + tg + ' speichern', 'Save TG ' + tg) : t('Keine TG gewählt', 'No TG selected')));
    btn.title = btn.getAttribute('aria-label');
  }

  async function loadFavorites() {
    const r = await fetch('/api/settings', { cache: 'no-store', credentials: 'same-origin' });
    if (!r.ok) throw new Error('settings');
    const d = await r.json();
    if (Array.isArray(d.monitor_tgs)) monitorTgs = d.monitor_tgs.map(Number);
    if (Array.isArray(d.favorite_switch_tgs)) switchTgs = d.favorite_switch_tgs.map(Number);
    return Array.isArray(d.favorite_tgs) ? d.favorite_tgs.map(Number) : [];
  }

  async function loadMonitorTgs() {
    await loadFavorites();
    return monitorTgs;
  }

  async function postSettings(payload) {
    const r = await fetch('/api/settings', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const d = await r.json().catch(() => null);
    if (!r.ok || !d || !d.ok) {
      let err = d && d.errors && d.errors._;
      if (d && d.errors) {
        for (const k of Object.keys(d.errors)) {
          if (k !== '_' && d.errors[k]) { err = d.errors[k]; break; }
        }
      }
      throw new Error(err || 'Speichern fehlgeschlagen');
    }
    return d;
  }

  async function saveMonitorTgs(list) {
    await postSettings({ monitor_tgs: list });
    monitorTgs = list.slice();
    syncMonChecks();   // die Liste kann inzwischen neu gezeichnet sein
  }

  async function removeFavorite(tg) {
    const favs = await loadFavorites();
    const fi = favs.indexOf(tg);
    if (fi < 0) throw new Error('TG ist kein Favorit.');
    favs.splice(fi, 1);
    const payload = { favorite_tgs: favs };
    const mi = monitorTgs.indexOf(tg);
    if (mi >= 0) {
      const mon = monitorTgs.slice();
      mon.splice(mi, 1);
      payload.monitor_tgs = mon;
    }
    const si = switchTgs.indexOf(tg);
    if (si >= 0) {
      const sw = switchTgs.slice();
      sw.splice(si, 1);
      payload.favorite_switch_tgs = sw;
    }
    await postSettings(payload);
    if (payload.monitor_tgs) monitorTgs = payload.monitor_tgs;
    if (payload.favorite_switch_tgs) switchTgs = payload.favorite_switch_tgs;
    paint(favs);
  }

  async function setFavoriteMonitor(tg, on) {
    let list = monitorTgs.slice();
    const i = list.indexOf(tg);
    if (on) {
      if (i >= 0) return;
      if (list.length >= MONITOR_MAX) {
        throw new Error('Höchstens ' + MONITOR_MAX + ' Monitor-TGs erlaubt.');
      }
      list.push(tg);
      list.sort((a, b) => a - b);
    } else if (i < 0) {
      return;
    } else {
      list.splice(i, 1);
    }
    await saveMonitorTgs(list);
  }

  function syncMonChecks() {
    const list = document.getElementById('fav-list');
    if (!list) return;
    for (const li of list.querySelectorAll('li.fav-row')) {
      const main = li.querySelector('button[data-tg]');
      const cb = li.querySelector('.f-mon');
      const sw = li.querySelector('.f-sw');
      if (!main) continue;
      const tg = Number(main.dataset.tg);
      if (cb) cb.checked = monitorTgs.indexOf(tg) >= 0;
      if (sw) sw.checked = switchTgs.indexOf(tg) >= 0;
    }
  }

  async function setFavoriteSwitch(tg, on) {
    let list = switchTgs.slice();
    const i = list.indexOf(tg);
    if (on) {
      if (i >= 0) return;
      list.push(tg);
      list.sort((a, b) => a - b);
    } else if (i < 0) {
      return;
    } else {
      list.splice(i, 1);
    }
    await postSettings({ favorite_switch_tgs: list });
    switchTgs = list;
    syncMonChecks();   // die Liste kann inzwischen neu gezeichnet sein
  }

  function ensureMonitorCheckbox(li, tg) {
    if (li.querySelector('.f-mon-wrap')) return;
    const wrap = document.createElement('label');
    wrap.className = 'f-mon-wrap';
    wrap.title = 'Als Monitor-TG überwachen (Sprecher am Reflektor, Suchlauf „Monitor-TGs“)';
    const input = document.createElement('input');
    input.type = 'checkbox';
    input.className = 'f-mon';
    input.setAttribute('aria-label', 'Monitor-TG für TG ' + tg);
    input.checked = monitorTgs.indexOf(tg) >= 0;
    input.addEventListener('click', (e) => e.stopPropagation());
    input.addEventListener('change', async (e) => {
      e.stopPropagation();
      const want = input.checked;
      input.disabled = true;
      try {
        await setFavoriteMonitor(tg, want);
        notice(want
          ? 'TG ' + tg + ' ist jetzt eine Monitor-TG.'
          : 'TG ' + tg + ' wurde aus den Monitor-TGs entfernt.');
      } catch (err) {
        input.checked = !want;
        notice(String(err.message || err));
      } finally {
        input.disabled = false;
      }
    });
    wrap.appendChild(input);
    const cap = document.createElement('span');
    cap.className = 'f-mon-label';
    cap.textContent = 'Monitor';
    wrap.appendChild(cap);
    const edit = li.querySelector('.f-edit');
    if (edit) li.insertBefore(wrap, edit);
    else li.appendChild(wrap);
  }

  function ensureSwitchCheckbox(li, tg) {
    if (li.querySelector('.f-sw-wrap')) return;
    const wrap = document.createElement('label');
    wrap.className = 'f-sw-wrap';
    wrap.title = t('Bei Aktivität selbst auf diese TG wechseln', 'Switch to this TG when it becomes active');
    const input = document.createElement('input');
    input.type = 'checkbox';
    input.className = 'f-sw';
    input.setAttribute('aria-label', t('Sofort wechseln zu TG ', 'Switch immediately to TG ') + tg);
    input.checked = switchTgs.indexOf(tg) >= 0;
    input.addEventListener('click', (e) => e.stopPropagation());
    input.addEventListener('change', async (e) => {
      e.stopPropagation();
      const want = input.checked;
      input.disabled = true;
      try {
        await setFavoriteSwitch(tg, want);
        notice(want
          ? t('TG ' + tg + ' wechselt bei Aktivität sofort.', 'TG ' + tg + ' switches immediately when active.')
          : t('TG ' + tg + ' wechselt nicht mehr sofort.', 'TG ' + tg + ' no longer switches immediately.'));
      } catch (err) {
        input.checked = !want;
        notice(String(err.message || err));
      } finally {
        input.disabled = false;
      }
    });
    wrap.appendChild(input);
    const cap = document.createElement('span');
    cap.className = 'f-sw-label';
    cap.textContent = t('Sofort', 'Auto');
    wrap.appendChild(cap);
    const edit = li.querySelector('.f-edit');
    if (edit) li.insertBefore(wrap, edit);
    else li.appendChild(wrap);
  }

  function ensureRemoveButton(li, tg) {
    if (li.querySelector('.f-rm')) return;
    const rm = document.createElement('button');
    rm.type = 'button';
    rm.className = 'f-rm';
    rm.textContent = 'Entfernen';
    rm.title = 'Aus Favoriten entfernen; Monitor-TG wird ggf. mit entfernt';
    rm.addEventListener('click', async (e) => {
      e.preventDefault();
      e.stopPropagation();
      rm.disabled = true;
      try {
        const hadMon = monitorTgs.indexOf(tg) >= 0;
        await removeFavorite(tg);
        notice(hadMon
          ? 'TG ' + tg + ' aus Favoriten und Monitor entfernt.'
          : 'TG ' + tg + ' aus Favoriten entfernt.');
      } catch (err) {
        notice(String(err.message || err));
        rm.disabled = false;
      }
    });
    li.appendChild(rm);
  }

  async function addFavorite() {
    const tg = currentTg();
    if (!tg) {
      notice('Keine TG gewählt.');
      return;
    }
    const btn = document.getElementById(ADD_ID);
    if (btn) btn.disabled = true;
    try {
      const favs = await loadFavorites();
      if (favs.indexOf(tg) >= 0) {
        paint(favs);
        notice('TG ' + tg + ' ist schon in den Favoriten.');
        return;
      }
      favs.push(tg);
      const r = await fetch('/api/settings', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ favorite_tgs: favs }),
      });
      const d = await r.json().catch(() => null);
      if (!r.ok || !d || !d.ok) {
        const err = d && d.errors && (d.errors.favorite_tgs || d.errors._);
        notice(err || 'Favorit konnte nicht gespeichert werden.');
        return;
      }
      paint(favs);
      notice('TG ' + tg + ' ist jetzt ein Favorit.');
    } catch (e) {
      notice('Favorit konnte nicht gespeichert werden.');
    } finally {
      const b = document.getElementById(ADD_ID);
      if (b) b.disabled = !currentTg();
    }
  }

  function ensureButton() {
    const scan = document.getElementById('k-scan');
    const keys = scan && scan.parentElement;
    if (!scan || !keys) return;
    let btn = document.getElementById(ADD_ID);
    if (!btn) {
      btn = document.createElement('button');
      btn.id = ADD_ID;
      btn.className = 'key';
      btn.type = 'button';
      keys.insertBefore(btn, scan);
    }
    if (btn.dataset.bound !== '1') {
      btn.dataset.bound = '1';
      btn.addEventListener('click', addFavorite);
    }
    paint(favoritesFromPage() || []);
    placeControlPanel();
  }

  async function loadCustomNames() {
    const r = await fetch('/api/custom-tg-names', { cache: 'no-store', credentials: 'same-origin' });
    if (!r.ok) throw new Error('names');
    const d = await r.json();
    customNames = d && d.names && typeof d.names === 'object' ? d.names : {};
    if (window.FMNW && typeof FMNW.customTgNames === 'function') FMNW.customTgNames(customNames);
  }

  async function saveCustomName(tg, name) {
    const r = await fetch('/api/custom-tg-names', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ tg: tg, name: name }),
    });
    const d = await r.json().catch(() => null);
    if (!r.ok || !d || !d.ok) throw new Error((d && d.error) || 'speichern');
    customNames = d.names || {};
    if (window.FMNW && typeof FMNW.customTgNames === 'function') FMNW.customTgNames(customNames);
  }

  function shownName(tg, official) {
    return customNames[String(tg)] || official || '';
  }

  function paintDisplayName() {
    const el = document.getElementById('d-name');
    const tg = currentTg();
    if (!el || !tg) return;
    if (String(el.textContent || '').indexOf('F-1') >= 0) return;
    const custom = customNames[String(tg)];
    // Nur schreiben, wenn sich der Text wirklich ändert. Sonst löst der
    // MutationObserver dieselbe Änderung endlos erneut aus und die Seite friert ein.
    if (custom && el.textContent !== custom) el.textContent = custom;
  }

  function paintFavRow(li) {
    const main = li.querySelector('button[data-tg]');
    const nameEl = li.querySelector('.f-name');
    if (!main || !nameEl || li.querySelector('.f-edit-box')) return;
    const tg = Number(main.dataset.tg);
    const official = nameEl.dataset.official != null ? nameEl.dataset.official : nameEl.textContent;
    nameEl.dataset.official = official;
    const name = shownName(tg, official);
    const shown = name || 'kein Name';
    if (nameEl.textContent !== shown) nameEl.textContent = shown;
    nameEl.classList.toggle('missing', !name);
  }

  function paintMonitorNames() {
    const list = document.getElementById('monitor');
    if (!list) return;
    for (const btn of list.querySelectorAll('button.mon-row[data-tg]')) {
      const nameEl = btn.querySelector('.grow');
      if (!nameEl) continue;
      if (nameEl.dataset.official == null) nameEl.dataset.official = nameEl.textContent || '';
      const name = shownName(Number(btn.dataset.tg), nameEl.dataset.official);
      if (nameEl.textContent !== name) nameEl.textContent = name;
    }
  }

  function beginEdit(li, tg) {
    if (li.querySelector('.f-edit-box')) return;
    const box = document.createElement('div');
    box.className = 'f-edit-box';
    const label = document.createElement('span');
    label.className = 'f-tg';
    label.textContent = 'TG ' + tg;
    const input = document.createElement('input');
    input.type = 'text';
    input.maxLength = 40;
    input.value = customNames[String(tg)] || '';
    input.placeholder = 'Name für TG ' + tg;
    input.setAttribute('aria-label', 'Name für TG ' + tg);
    const save = document.createElement('button');
    save.type = 'button';
    save.className = 'f-save';
    save.textContent = 'Speichern';
    const cancel = document.createElement('button');
    cancel.type = 'button';
    cancel.className = 'f-save';
    cancel.textContent = 'Abbrechen';
    box.appendChild(label);
    box.appendChild(input);
    box.appendChild(save);
    box.appendChild(cancel);
    li.appendChild(box);
    input.focus();

    const finish = () => { box.remove(); decorateFavs(); };
    cancel.addEventListener('click', finish);
    const commit = async () => {
      save.disabled = true;
      try {
        await saveCustomName(tg, input.value);
        finish();
        paintDisplayName();
        paintMonitorNames();
        notice(input.value.trim() ? 'Name für TG ' + tg + ' gespeichert.' : 'Eigener Name für TG ' + tg + ' entfernt.');
      } catch (e) {
        save.disabled = false;
        notice('Name konnte nicht gespeichert werden.');
      }
    };
    save.addEventListener('click', commit);
    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') { e.preventDefault(); commit(); }
      if (e.key === 'Escape') { e.preventDefault(); finish(); }
    });
  }

  function decorateFavs() {
    if (decorateFavs.busy) return;
    const list = document.getElementById('fav-list');
    if (!list) return;
    decorateFavs.busy = true;
    try {
    for (const li of list.querySelectorAll('li')) {
      const main = li.querySelector('button[data-tg]');
      if (!main) continue;
      li.classList.add('fav-row');
      paintFavRow(li);
      const tg = Number(main.dataset.tg);
      ensureMonitorCheckbox(li, tg);
      ensureSwitchCheckbox(li, tg);
      if (!li.querySelector('.f-edit')) {
        const edit = document.createElement('button');
        edit.type = 'button';
        edit.className = 'f-edit';
        edit.textContent = 'Ändern';
        edit.title = 'Namen für TG ' + tg + ' eintragen';
        edit.addEventListener('click', (e) => {
          e.preventDefault();
          e.stopPropagation();
          beginEdit(li, tg);
        });
        const rm = li.querySelector('.f-rm');
        if (rm) li.insertBefore(edit, rm);
        else li.appendChild(edit);
      }
      ensureRemoveButton(li, tg);
    }
      syncMonChecks();
    } finally {
      decorateFavs.busy = false;
    }
  }

  const bandNames = new Map();
  const bandActive = new Map();
  const bandSpec = new Map();
  const bandRecent = new Map();
  const bandRows = [];
  let bandHover = null;
  let bandPtr = null;
  let wfPhaseAt = 0;
  /** Im Fit-Modus sind .band-s unsichtbar, aber inaktive Streifen sehr breit (flex) – Zeichnung nur schmal um die Mitte. */
  const TG_PLOT_HALF = 2.5;
  const TG_WF_PX = 2;
  const TG_MARK_PX = 4;

  function stripMid(d) {
    return d.offsetLeft + d.offsetWidth / 2;
  }

  function bandName(tg) {
    return customNames[String(tg)] || bandNames.get(tg) || '';
  }

  function plotSize() {
    const mobile = window.matchMedia('(max-width: 759px)').matches;
    const app = document.querySelector('main.app');
    const tablet = !!(app && app.classList.contains('tablet-on') && !app.classList.contains('sstv-on'));
    const size = mobile && !tablet ? { scale: 63, wf: 75, row: 2 } : { scale: 74, wf: 124, row: 2 };
    if (!tablet) return size;
    const wrap = document.getElementById('band-wrap');
    if (!wrap) return size;
    const wf = Math.round(wrap.clientHeight - size.scale);
    if (wf > size.wf) size.wf = wf;
    return size;
  }

  function unwrapPttRow() {
    const pttArea = document.querySelector('.ptt-area.skin-ptt-below-band');
    if (!pttArea) return;
    const row = pttArea.querySelector('.skin-ptt-row');
    if (!row) return;
    while (row.firstChild) pttArea.insertBefore(row.firstChild, row);
    row.remove();
  }

  function placeKeysInToolbar() {
    const main = document.querySelector('.band-card.band-wide .skin-ctrl-main');
    if (!main) return;
    let toolbar = main.querySelector('.skin-ctrl-toolbar');
    if (!toolbar) {
      toolbar = document.createElement('div');
      toolbar.className = 'skin-ctrl-toolbar';
    }
    const pttArea = document.querySelector('.ptt-area');
    if (toolbar.parentElement !== main) {
      if (pttArea && pttArea.parentElement === main) main.insertBefore(toolbar, pttArea);
      else main.appendChild(toolbar);
    }
    const scanRow = document.querySelector('.band-card.band-wide .band-line:has(#scan-src-mon)');
    if (scanRow) {
      scanRow.classList.add('skin-ctrl-scan');
      if (scanRow.parentElement !== toolbar) toolbar.insertBefore(scanRow, toolbar.firstChild);
    }
    const keys = document.querySelector('.col-radio .keys') || document.querySelector('.keys');
    if (keys) {
      keys.classList.add('skin-keys-toolbar');
      const scan = document.getElementById('k-scan');
      if (scan) scan.classList.add('skin-k-scan-hidden');
      if (keys.parentElement !== toolbar) {
        const scanEl = toolbar.querySelector('.skin-ctrl-scan');
        if (scanEl) scanEl.insertAdjacentElement('afterend', keys);
        else toolbar.appendChild(keys);
      }
    }
    unwrapPttRow();
    reorderToolbar();
  }

  function reorderToolbar() {
    const line = document.querySelector('.skin-ctrl-toolbar > .band-line.skin-ctrl-scan')
      || document.querySelector('.band-card.band-wide .band-line:has(#scan-src-mon)');
    if (!line) return;
    const scan = document.getElementById('band-scan');
    if (!scan || scan.parentElement !== line) return;
    const scanSeg = line.querySelector('.seg:not(.skin-view-seg)');
    const keyBtns = [];
    for (const id of ['k-prev', 'k-fav', ADD_ID, 'k-enter', 'k-next']) {
      const el = document.getElementById(id);
      if (el) keyBtns.push(el);
    }
    // Reihenfolge: ◀ TG · Favoriten · TG Speicher · TG eingeben · TG ▶ · Suchlauf · Monitor-TGs · Lautstärke
    let after = null;
    for (const b of keyBtns) {
      if (!after) {
        if (line.firstChild !== b) line.insertBefore(b, line.firstChild);
      } else {
        after.insertAdjacentElement('afterend', b);
      }
      after = b;
    }
    if (after) after.insertAdjacentElement('afterend', scan);
    else if (line.firstChild !== scan) line.insertBefore(scan, line.firstChild);
    if (scanSeg) line.appendChild(scanSeg);
    let audio = line.querySelector(':scope > .skin-audio-keys');
    if (!audio) {
      audio = document.createElement('div');
      audio.className = 'skin-audio-keys';
    }
    for (const id of ['k-vol', 'k-rec', 'k-recs']) {
      const btn = document.getElementById(id);
      if (btn) audio.appendChild(btn);
    }
    line.appendChild(audio);
    // #k-scan muss im DOM bleiben: app.js greift in render() darauf zu.
    // Entfernen würde SENDEN dauerhaft disabled lassen.
    const keysWrap = document.querySelector('.keys.skin-keys-toolbar');
    const hiddenScan = document.getElementById('k-scan');
    if (hiddenScan) hiddenScan.classList.add('skin-k-scan-hidden');
    if (keysWrap && hiddenScan && hiddenScan.parentElement !== keysWrap) {
      keysWrap.appendChild(hiddenScan);
    }
  }

  function ensureDisplayInfoLine() {
    const disp = document.getElementById('display');
    if (!disp) return;
    let line = disp.querySelector('.skin-ctrl-info-line');
    if (!line) {
      line = document.createElement('div');
      line.className = 'skin-ctrl-info-line';
    }
    let meta = line.querySelector('.skin-ctrl-meta');
    if (!meta) {
      meta = document.createElement('div');
      meta.className = 'skin-ctrl-meta';
    }
    let metaTop = meta.querySelector('.skin-ctrl-meta-row1');
    let metaBot = meta.querySelector('.skin-ctrl-meta-row2');
    if (!metaTop) {
      metaTop = document.createElement('div');
      metaTop.className = 'skin-ctrl-meta-row1';
    }
    if (!metaBot) {
      metaBot = document.createElement('div');
      metaBot.className = 'skin-ctrl-meta-row2';
    }
    const tg = document.getElementById('d-tg');
    if (tg && tg.parentElement !== line) line.insertBefore(tg, line.firstChild);
    for (const id of ['d-call', 'd-name']) {
      const el = document.getElementById(id);
      if (el && el.parentElement !== metaTop) metaTop.appendChild(el);
    }
    const op = document.getElementById('d-op');
    if (op && op.parentElement !== metaBot) metaBot.appendChild(op);
    if (metaTop.parentElement !== meta) meta.appendChild(metaTop);
    if (metaBot.parentElement !== meta) meta.appendChild(metaBot);
    if (meta.parentElement !== line) line.appendChild(meta);
    if (line.parentElement !== disp) {
      const label = disp.querySelector('.d-label');
      if (label) label.insertAdjacentElement('afterend', line);
      else disp.insertBefore(line, disp.firstChild);
    }
  }

  function placeControlPanel() {
    const card = document.querySelector('.band-card.band-wide');
    if (!card) return;
    let panel = card.querySelector('.skin-ctrl-panel');
    if (!panel) {
      panel = document.createElement('div');
      panel.className = 'skin-ctrl-panel';
      const wrap = document.getElementById('band-wrap');
      if (wrap) wrap.insertAdjacentElement('afterend', panel);
      else card.appendChild(panel);
    }
    let main = panel.querySelector('.skin-ctrl-main');
    if (!main) {
      main = document.createElement('div');
      main.className = 'skin-ctrl-main';
      panel.appendChild(main);
    }
    if (main.parentElement !== panel) panel.appendChild(main);
    const disp = document.getElementById('display');
    if (disp) {
      disp.classList.add('skin-ctrl-display');
      ensureDisplayInfoLine();
      if (disp.parentElement !== main) main.insertBefore(disp, main.firstChild);
    }
    const pttArea = document.querySelector('.ptt-area');
    if (pttArea && pttArea.parentElement !== main) main.appendChild(pttArea);
    const buddy = document.getElementById('buddy-bar');
    if (buddy && pttArea) {
      if (buddy.previousElementSibling !== pttArea) pttArea.insertAdjacentElement('afterend', buddy);
    } else if (buddy && buddy.parentElement !== main) {
      main.appendChild(buddy);
    }
    placeKeysInToolbar();
  }

  function placePttBelowBand() {
    const card = document.querySelector('.band-card.band-wide');
    const ptt = document.querySelector('.ptt-area');
    if (!card || !ptt) return;
    ptt.classList.add('skin-ptt-below-band');
    setupPttHint();
    placeControlPanel();
  }

  function setupPttHint() {
    const ptt = document.getElementById('ptt');
    const hint = document.querySelector('.ptt-area .ptt-hint');
    if (!ptt || !hint || hint.dataset.skinDone === '1') return;
    const text = (hint.textContent || '').trim();
    if (text && !ptt.getAttribute('title')) ptt.setAttribute('title', text);
    hint.dataset.skinDone = '1';
    hint.hidden = true;
    hint.classList.add('skin-ptt-hint-off');
  }

  function relocateViewTabs() {
    const head = document.getElementById('head');
    const tablet = document.getElementById('tablet');
    const nav = document.querySelector('nav.tabs');
    const funk = document.getElementById('tab-funk');
    const sstv = document.getElementById('tab-sstv');
    if (!head || !funk || !sstv) return;
    let seg = document.querySelector('.skin-view-seg');
    if (!seg) {
      seg = document.createElement('span');
      seg.className = 'seg skin-view-seg';
      seg.setAttribute('role', 'group');
      seg.setAttribute('aria-label', 'Ansicht Funk oder SSTV');
    }
    if (tablet && tablet.parentElement === head) {
      if (seg.nextElementSibling !== tablet) head.insertBefore(seg, tablet);
    } else if (seg.parentElement !== head) {
      head.appendChild(seg);
    }
    if (funk.parentElement !== seg) {
      funk.classList.remove('tab');
      funk.classList.add('sstv-mini');
      funk.textContent = 'Funk';
      sstv.classList.remove('tab');
      sstv.classList.add('sstv-mini');
      // #sstv-dot nicht löschen: sstv.js setzt darauf classList.
      const sstvDot = document.getElementById('sstv-dot');
      sstv.textContent = 'SSTV';
      if (sstvDot) sstv.appendChild(sstvDot);
      else {
        const dot = document.createElement('span');
        dot.id = 'sstv-dot';
        dot.className = 'tab-dot hidden';
        dot.setAttribute('aria-hidden', 'true');
        sstv.appendChild(dot);
      }
      seg.appendChild(funk);
      seg.appendChild(sstv);
    }
    if (nav) {
      nav.classList.add('skin-tabs-moved');
      nav.hidden = true;
    }
    syncViewTabPressed();
    if (!seg.dataset.skinObs) {
      seg.dataset.skinObs = '1';
      for (const id of ['tab-funk', 'tab-sstv']) {
        const b = document.getElementById(id);
        if (b) {
          new MutationObserver(syncViewTabPressed).observe(b, { attributes: true, attributeFilter: ['aria-selected'] });
        }
      }
    }
  }

  let scanOnPrev = null;

  function syncBandScanUi() {
    const F = window.FMNW;
    const b = document.getElementById('band-scan');
    const k = document.getElementById('k-scan');
    if (!F) return;
    const sc = F.state() && F.state().scan;
    const on = !!(sc && sc.enabled);
    if (b) {
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
      b.textContent = on ? t('Suchlauf stoppen', 'Stop scan') : t('Suchlauf', 'Scan');
    }
    if (k && !k.classList.contains('skin-k-scan-hidden')) {
      k.setAttribute('aria-pressed', on ? 'true' : 'false');
      k.textContent = on ? 'Suchlauf an' : 'Suchlauf';
    }
    if (scanOnPrev !== null && on && !scanOnPrev) {
      const net = !!(sc && sc.net);
      notice(net
        ? 'Suchlauf aktiv – springt auf aktive TGs im ganzen Netz.'
        : 'Suchlauf aktiv – nur Monitor-TGs (Häkchen in ★ Favoriten), nicht nur „Gemerkt“.');
    }
    scanOnPrev = on;
  }

  function ensureBandScanRow() {
    const row = document.querySelector('.band-card.band-wide .band-line:has(#scan-src-mon)');
    if (!row || row.dataset.skinScan === '1') return;
    row.dataset.skinScan = '1';
    const mon = document.getElementById('scan-src-mon');
    if (mon && !mon.title) {
      mon.title = 'Suchlauf nur für TGs mit Monitor-Häkchen in der Favoritenliste';
    }
    const net = document.getElementById('scan-src-net');
    if (net && !net.title) {
      net.title = 'Suchlauf springt auf alle gerade aktiven TGs im FM-Netz (MQTT)';
    }
  }

  function syncViewTabPressed() {
    const funk = document.getElementById('tab-funk');
    const sstv = document.getElementById('tab-sstv');
    if (!funk || !sstv) return;
    funk.setAttribute('aria-pressed', funk.getAttribute('aria-selected') === 'true' ? 'true' : 'false');
    sstv.setAttribute('aria-pressed', sstv.getAttribute('aria-selected') === 'true' ? 'true' : 'false');
  }

  function placeBand() {
    const app = document.querySelector('main.app');
    const card = document.querySelector('.band-card');
    const tabs = document.querySelector('.tabs');
    const wrap = document.getElementById('band-wrap');
    if (!app || !card || !tabs || !wrap) return;
    if (card.parentElement !== app) app.insertBefore(card, tabs);
    card.classList.add('band-wide');
    placePttBelowBand();
    relocateViewTabs();
    ensureBandScanRow();
    reorderToolbar();
    ensureBandHeadMeta();
    if (document.getElementById('skin-scale')) return;

    const title = card.querySelector('.card-title');
    const zoom = card.querySelector('.band-zoom');
    if (title) {
      title.textContent = '';
      const label = document.createElement('span');
      label.textContent = 'FM-Funknetz · Band';
      const run = document.createElement('span');
      run.id = 'skin-band-run';
      run.className = 'skin-band-run';
      run.textContent = 'läuft';
      const count = document.createElement('span');
      count.id = 'skin-band-count';
      count.className = 'skin-band-count';
      title.appendChild(label);
      title.appendChild(run);
      title.appendChild(count);
      if (zoom) title.appendChild(zoom);
      ensureBandHeadMeta();
    }
    if (!document.getElementById('skin-band-legend')) {
      const legend = document.createElement('div');
      legend.id = 'skin-band-legend';
      legend.className = 'skin-band-legend';
      card.insertBefore(legend, wrap);
    }

    const scale = document.createElement('canvas');
    scale.id = 'skin-scale';
    scale.className = 'skin-scale';
    const wf = document.createElement('canvas');
    wf.id = 'skin-wf';
    wf.className = 'skin-wf';
    const mark = document.createElement('div');
    mark.id = 'skin-band-mark';
    mark.className = 'skin-band-mark';
    mark.hidden = true;
    const tag = document.createElement('div');
    tag.id = 'skin-band-label';
    tag.className = 'skin-band-label';
    tag.hidden = true;
    const xh = document.createElement('div');
    xh.id = 'skin-band-x';
    xh.className = 'skin-band-x';
    xh.hidden = true;
    const yh = document.createElement('div');
    yh.id = 'skin-band-y';
    yh.className = 'skin-band-y';
    yh.hidden = true;
    const tip = document.createElement('div');
    tip.id = 'skin-band-tip';
    tip.className = 'skin-band-tip';
    tip.hidden = true;
    wrap.appendChild(scale);
    wrap.appendChild(wf);
    wrap.appendChild(mark);
    wrap.appendChild(tag);
    wrap.appendChild(xh);
    wrap.appendChild(yh);
    wrap.appendChild(tip);
    relocateViewTabs();
    setupPttHint();
  }

  function strips() {
    return Array.from(document.querySelectorAll('#band .band-s'));
  }

  function bandWidth() {
    const band = document.getElementById('band');
    const wrap = document.getElementById('band-wrap');
    return Math.max(band ? band.scrollWidth : 0, wrap ? wrap.clientWidth : 0, 100);
  }

  function fitCanvas(cv, w, h) {
    const dpr = window.devicePixelRatio || 1;
    if (cv.style.width !== w + 'px') cv.style.width = w + 'px';
    if (cv.style.height !== h + 'px') cv.style.height = h + 'px';
    const pw = Math.round(w * dpr);
    const ph = Math.round(h * dpr);
    if (cv.width !== pw || cv.height !== ph) {
      cv.width = pw;
      cv.height = ph;
    }
    const g = cv.getContext('2d');
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    return g;
  }

  // Feste, gut unterscheidbare Farben. Grün fehlt, damit die Spur nicht
  // mit Markierung und Bandhintergrund verschwimmt.
  const CALL_COLORS = [
    '#ff5d5d', '#ff9f1c', '#ffe14a', '#ff7ad9', '#c084fc',
    '#7aa2ff', '#4cc9f0', '#ff8f6b', '#f472b6', '#a78bfa',
    '#60a5fa', '#fbbf24', '#fb7185', '#38bdf8', '#e879f9',
    '#fdba74', '#93c5fd', '#f0abfc', '#fcd34d', '#fda4af'
  ];
  const callColors = new Map();

  function callHex(call) {
    const key = String(call || '?').toUpperCase();
    if (callColors.has(key)) return callColors.get(key);
    let hash = 2166136261;
    for (let i = 0; i < key.length; i++) {
      hash ^= key.charCodeAt(i);
      hash = Math.imul(hash, 16777619);
    }
    const used = new Set(callColors.values());
    const start = (hash >>> 0) % CALL_COLORS.length;
    let chosen = CALL_COLORS[start];
    for (let n = 0; n < CALL_COLORS.length; n++) {
      const cand = CALL_COLORS[(start + n) % CALL_COLORS.length];
      if (!used.has(cand)) { chosen = cand; break; }
    }
    callColors.set(key, chosen);
    return chosen;
  }

  function callColor(call, fade) {
    const hex = callHex(call);
    const n = parseInt(hex.slice(1), 16);
    const a = 0.42 + 0.58 * Math.max(0.25, Math.min(1, fade || 1));
    return 'rgba(' + ((n >> 16) & 255) + ',' + ((n >> 8) & 255) + ',' + (n & 255) + ',' + a.toFixed(2) + ')';
  }

  // Über Relais und HF steht im Netz oft nur das Relaisrufzeichen.
  // Die Person steht dann im Namen, z. B. "Max,DL1ABC".
  function speakerOf(call, name) {
    const text = String(name || '').toUpperCase();
    const found = text.match(/\b[A-Z]{1,2}[0-9][A-Z]{1,4}(?:-[A-Z0-9]{1,4})?\b/);
    if (found) return found[0];
    return String(call || '?').toUpperCase();
  }

  function speakerLabel(info) {
    if (!info) return '?';
    const who = info.speaker || speakerOf(info.call, info.name);
    const via = String(info.call || '').toUpperCase();
    if (via && via !== who && via !== '?') return who + ' über ' + via;
    return who;
  }

  function rowStepMs() { return 500; }

  function wfShift(row) {
    if (!wfPhaseAt) return 0;
    const age = performance.now() - wfPhaseAt;
    return Math.min(1, Math.max(0, age / rowStepMs())) * (row || plotSize().row);
  }

  function skinPaint(name, fallback) {
    const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return v || fallback;
  }

  function drawScale() {
    const cv = document.getElementById('skin-scale');
    if (!cv) return;
    const size = plotSize();
    const w = bandWidth();
    const h = size.scale;
    const g = fitCanvas(cv, w, h);
    g.fillStyle = skinPaint('--skin-band', '#06140c');
    g.fillRect(0, 0, w, h);
    g.fillStyle = skinPaint('--skin-scale', '#0c2216');
    g.fillRect(0, 0, w, 24);
    g.font = '650 10px ui-monospace, Menlo, Consolas, monospace';
    g.textBaseline = 'top';
    const cur = currentTg();
    let last = -Infinity;
    const peaks = [];
    for (const d of strips()) {
      const tg = Number(d.dataset.tg);
      const x = d.offsetLeft + d.offsetWidth / 2;
      const text = String(tg);
      const half = g.measureText(text).width / 2;
      const labeled = x - last >= 46 && x - half >= 4 && x + half <= w - 4;
      g.fillStyle = tg === cur ? skinPaint('--skin-accent', '#8dffb0') : skinPaint('--skin-tick', 'rgba(170, 220, 186, 0.55)');
      g.fillRect(Math.round(x), 24 - (labeled ? 7 : 3), 1, labeled ? 7 : 3);
      if (labeled) {
        g.fillStyle = tg === cur ? skinPaint('--skin-tick-cur', '#d8ffe4') : skinPaint('--skin-tick-label', '#c5e6d0');
        g.textAlign = 'center';
        g.fillText(text, Math.round(x), 4);
        last = x;
      }
      const v = bandSpec.get(tg) || 0;
      if (v > 0.02) {
        const act = bandActive.get(tg);
        const rec = bandRecent.get(tg);
        peaks.push({ x: x, v: v, half: TG_PLOT_HALF, call: (act && act.call) || (rec && rec.call) || '' });
      }
    }
      g.fillStyle = skinPaint('--skin-base', 'rgba(150, 220, 170, 0.28)');
    g.fillRect(0, 23, w, 1);

    const floor = h - 6;
    const rise = h - 24 - 14;
    const heightAt = (x) => {
      let m = 0;
      for (const p of peaks) {
        const d = (x - p.x) / p.half;
        if (d > -3 && d < 3) m = Math.max(m, p.v * Math.exp(-d * d * 1.4));
      }
      return m;
    };
    const grad = g.createLinearGradient(0, floor - rise, 0, floor);
    grad.addColorStop(0, skinPaint('--skin-grad0', 'rgba(170, 255, 190, 0.55)'));
    grad.addColorStop(0.5, skinPaint('--skin-grad1', 'rgba(46, 190, 96, 0.32)'));
    grad.addColorStop(1, skinPaint('--skin-grad2', 'rgba(20, 90, 48, 0.08)'));
    g.beginPath();
    g.moveTo(0, floor);
    for (let x = 0; x <= w; x++) g.lineTo(x, floor - heightAt(x) * rise);
    g.lineTo(w, floor);
    g.closePath();
    g.fillStyle = grad;
    g.fill();
    g.beginPath();
    for (let x = 0; x <= w; x++) {
      const y = floor - heightAt(x) * rise;
      if (x === 0) g.moveTo(x, y); else g.lineTo(x, y);
    }
    g.strokeStyle = skinPaint('--skin-spectrum', 'rgba(226, 232, 240, 0.92)');
    g.lineWidth = 1;
    g.stroke();
    placeMark();
    paintBandHead();
  }

  // Lage der Streifen einmal messen und merken. Jede Messung zwingt den Browser, die Seite
  // neu zu vermessen; je Punkt und Bild gemacht, kostete das mehr als alles andere.
  const WF_GEO_MS = 1000;
  const WF_FRAME_MS = 66;   // der Verlauf wandert 4 Pixel je Sekunde, 15 Bilder reichen
  let wfGeo = null;
  let wfDrawnAt = 0;
  function waterfallGeo() {
    const t = performance.now();
    if (wfGeo && t - wfGeo.at < WF_GEO_MS) return wfGeo;
    const mids = new Map();
    for (const d of strips()) mids.set(Number(d.dataset.tg), stripMid(d));
    wfGeo = { at: t, mids: mids, size: plotSize(), w: bandWidth(), bg: skinPaint('--skin-band', '#06140c') };
    return wfGeo;
  }

  function drawWaterfall() {
    const cv = document.getElementById('skin-wf');
    if (!cv || document.hidden) return;
    const geo = waterfallGeo();
    wfDrawnAt = performance.now();
    const size = geo.size;
    const w = geo.w;
    const h = size.wf;
    const g = fitCanvas(cv, w, h);
    g.fillStyle = geo.bg;
    g.fillRect(0, 0, w, h);
    const shift = wfShift(size.row);
    for (let i = 0; i < bandRows.length; i++) {
      // Die neueste Zeile bleibt am oberen Rand, der Verlauf gleitet dazwischen nach unten.
      const y = i === 0 ? 0 : i * size.row + shift;
      const rowH = i === 0 ? size.row + shift : size.row;
      if (y >= h) break;
      const top = Math.max(0, y);
      const bot = Math.min(h, y + rowH);
      if (bot <= top) continue;
      for (const hit of bandRows[i]) {
        const mid = geo.mids.get(hit.tg);
        if (mid === undefined) continue;
        const width = TG_WF_PX;
        const left = Math.round(mid - width / 2);
        g.fillStyle = callColor(hit.call, hit.v);
        g.fillRect(left, top, width, bot - top);
      }
    }
  }

  function placeMark() {
    const mark = document.getElementById('skin-band-mark');
    const label = document.getElementById('skin-band-label');
    if (!mark) return;
    const tg = currentTg();
    const d = tg && document.querySelector('#band .band-s[data-tg="' + tg + '"]');
    if (!d) {
      mark.hidden = true;
      if (label) label.hidden = true;
      return;
    }
    const width = TG_MARK_PX;
    const left = stripMid(d) - width / 2;
    mark.hidden = false;
    mark.style.left = left + 'px';
    mark.style.width = width + 'px';
    if (label) {
      const name = bandName(tg);
      label.hidden = false;
      label.textContent = 'TG ' + tg + (name ? ' · ' + name : '');
      // Mittig über dem Kanal, am Rand nach innen schieben: sonst ragt der
      // Name rechts hinaus und der Bandbereich bekommt einen Schiebebalken.
      const contentW = bandWidth();
      const half = label.offsetWidth / 2;
      const mid = left + width / 2;
      const min = half;
      const max = Math.max(half, contentW - half);
      label.style.left = Math.min(max, Math.max(min, mid)) + 'px';
    }
  }

  function paintBandHead() {
    const run = document.getElementById('skin-band-run');
    const count = document.getElementById('skin-band-count');
    const head = document.getElementById('head');
    const online = head && !head.classList.contains('offline');
    if (run) {
      run.textContent = online ? 'läuft' : 'aus';
      run.classList.toggle('off', !online);
    }
    if (count) {
      const n = strips().length;
      const a = bandActive.size;
      count.textContent = n + ' Sprechgruppen · ' + a + ' aktiv';
    }
    syncBandHeadWrap();
    paintLegend();
  }

  function ensureBandHeadMeta() {
    const title = document.querySelector('.band-card.band-wide .card-title');
    const count = document.getElementById('skin-band-count');
    const zoom = document.querySelector('.band-card.band-wide .band-zoom');
    if (!title || !count) return;
    let meta = title.querySelector('.skin-band-meta');
    if (!meta) {
      meta = document.createElement('span');
      meta.className = 'skin-band-meta';
      title.insertBefore(meta, count);
    }
    if (count.parentElement !== meta) meta.appendChild(count);
    if (zoom && zoom.parentElement !== meta) meta.appendChild(zoom);
    syncBandHeadWrap();
  }

  function syncBandHeadWrap() {
    const title = document.querySelector('.band-card.band-wide .card-title');
    const count = document.getElementById('skin-band-count');
    const zoom = document.querySelector('.band-card.band-wide .band-zoom');
    if (!title || !count || !zoom) return;
    title.classList.remove('skin-band-head-wrap');
    const wrapped = zoom.getBoundingClientRect().top > count.getBoundingClientRect().top + 2;
    title.classList.toggle('skin-band-head-wrap', wrapped);
  }

  const LEGEND_FADE_MS = 1500;

  function legendFadeMs() {
    if (document.hidden) return 0;   // verdeckt: kein Einblenden, sonst stauen sich die Bildaufrufe
    try {
      if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return 0;
    } catch (e) { /* egal */ }
    return LEGEND_FADE_MS;
  }

  function dropLegendText(legend) {
    for (const node of Array.from(legend.childNodes)) {
      if (node.nodeType === 3) node.remove();
    }
  }

  function showLegendIdle(legend) {
    if (bandActive.size || legend.querySelector('.skin-band-chip')) return;
    if (legend.textContent !== 'Gerade spricht niemand') legend.textContent = 'Gerade spricht niemand';
  }

  function paintLegend() {
    const legend = document.getElementById('skin-band-legend');
    if (!legend) return;
    const items = Array.from(bandActive.entries());
    const sig = items.map(([tg, info]) => tg + ':' + (info.speaker || '') + ':' + (info.call || '')).join('|');
    const fading = legend.querySelector('.skin-band-chip.is-out');
    if (legend.dataset.sig === sig && (items.length ? legend.querySelector('.skin-band-chip') : (!fading && legend.textContent))) return;
    legend.dataset.sig = sig;
    dropLegendText(legend);

    const fade = legendFadeMs();
    const keep = new Set();
    for (const [tg, info] of items) {
      const key = String(tg);
      keep.add(key);
      const who = info.speaker || speakerOf(info.call, info.name);
      let chip = legend.querySelector('.skin-band-chip[data-tg="' + key + '"]');
      const fresh = !chip;
      if (!chip) {
        chip = document.createElement('span');
        chip.className = 'skin-band-chip is-in';
        chip.dataset.tg = key;
        legend.appendChild(chip);
      }
      if (chip._legendTimer) { clearTimeout(chip._legendTimer); chip._legendTimer = 0; }
      chip.classList.remove('is-out');
      chip.textContent = who + '·TG ' + tg;
      chip.title = speakerLabel(info);
      chip.style.color = callColor(who, 1);
      if (fresh || chip.classList.contains('is-in')) {
        if (!fade) chip.classList.remove('is-in');
        else {
          chip.classList.add('is-in');
          requestAnimationFrame(() => {
            requestAnimationFrame(() => chip.classList.remove('is-in'));
          });
        }
      }
    }

    for (const chip of Array.from(legend.querySelectorAll('.skin-band-chip'))) {
      if (keep.has(chip.dataset.tg)) continue;
      if (!fade) { chip.remove(); continue; }
      if (chip.classList.contains('is-out')) continue;
      chip.classList.remove('is-in');
      chip.classList.add('is-out');
      chip._legendTimer = setTimeout(() => {
        chip._legendTimer = 0;
        if (chip.classList.contains('is-out')) chip.remove();
        showLegendIdle(legend);
      }, fade + 40);
    }
    if (!items.length) showLegendIdle(legend);
  }

  function hideCross() {
    bandHover = null;
    bandPtr = null;
    for (const id of ['skin-band-x', 'skin-band-y', 'skin-band-tip']) {
      const el = document.getElementById(id);
      if (el) el.hidden = true;
    }
  }

  function showCross(ev) {
    const wrap = document.getElementById('band-wrap');
    const cv = document.getElementById('band-wf');
    if (!wrap || !cv) return;
    const rect = cv.getBoundingClientRect();
    const x = ev.clientX - rect.left;
    const y = ev.clientY - rect.top;
    let best = null;
    let bestD = 17;
    for (const d of strips()) {
      const left = d.getBoundingClientRect().left;
      const right = left + d.getBoundingClientRect().width;
      const dist = ev.clientX < left ? left - ev.clientX : ev.clientX > right ? ev.clientX - right : 0;
      if (dist < bestD) { bestD = dist; best = d; }
    }
    bandHover = best ? Number(best.dataset.tg) : null;
    bandPtr = { x: x, y: y };
    const xh = document.getElementById('skin-band-x');
    const yh = document.getElementById('skin-band-y');
    const tip = document.getElementById('skin-band-tip');
    if (!xh || !yh || !tip) return;
    xh.hidden = false;
    yh.hidden = true;
    xh.style.left = x + 'px';
    if (!bandHover) { tip.hidden = true; return; }
    const name = bandName(bandHover);
    let text = 'TG ' + bandHover + (name ? ' · ' + name : '');
    const size = plotSize();
    const local = y - size.scale - wfShift();
    const rowIndex = y > size.scale && local >= 0 ? Math.floor(local / size.row) : (y > size.scale ? 0 : -1);
    const heard = rowIndex >= 0 ? speakerAt(bandHover, rowIndex) : null;
    if (heard) {
      const sec = Math.max(1, Math.round(heard.rows * rowStepMs() / 1000));
      text += ' · ' + (heard.label || heard.call || '?') + ' ' + Math.floor(sec / 60) + ':' + String(sec % 60).padStart(2, '0');
    } else {
      const act = bandActive.get(bandHover);
      if (act) {
        const sec = Math.max(0, Math.floor(Date.now() / 1000 - (act.since || Date.now() / 1000)));
        text += ' · ' + speakerLabel(act) + ' ' + Math.floor(sec / 60) + ':' + String(sec % 60).padStart(2, '0');
      }
    }
    tip.textContent = text;
    tip.hidden = false;
    const tipX = Math.min(bandWidth() - tip.offsetWidth - 4, Math.max(4, x + 10));
    tip.style.left = tipX + 'px';
    tip.style.top = Math.max(28, y - 22) + 'px';
  }

  function speakerAt(tg, rowIndex) {
    const row = bandRows[rowIndex];
    if (!row) return null;
    const hit = row.find((it) => it.tg === tg);
    if (!hit || !hit.call) return null;
    let from = rowIndex;
    let to = rowIndex;
    const same = (idx) => {
      const r = bandRows[idx];
      return r && r.some((it) => it.tg === tg && it.call === hit.call);
    };
    while (from > 0 && same(from - 1)) from--;
    while (to + 1 < bandRows.length && same(to + 1)) to++;
    return { call: hit.call, label: hit.label || hit.call, rows: to - from + 1 };
  }

  function pushWaterfallRow() {
    const now = Date.now();
    const row = [];
    for (const [tg, info] of bandActive) {
      const who = info.speaker || speakerOf(info.call, info.name);
      row.push({ tg: tg, v: 1, call: who, label: speakerLabel(info) });
    }
    for (const [tg, rec] of bandRecent) {
      if (bandActive.has(tg)) continue;
      const age = now - rec.t;
      if (age > 4000) { bandRecent.delete(tg); continue; }
      const who = rec.speaker || speakerOf(rec.call, rec.name);
      row.push({ tg: tg, v: Math.max(0.22, 1 - age / 4000), call: who, label: rec.label || who });
    }
    bandRows.unshift(row);
    const max = Math.ceil(plotSize().wf / plotSize().row) + 2;
    if (bandRows.length > max) bandRows.length = max;
  }

  function runWaterfall(now) {
    if (!wfPhaseAt) wfPhaseAt = now;
    const step = rowStepMs();
    const due = now - wfPhaseAt >= step;
    const maxCatch = due ? Math.ceil(plotSize().wf / plotSize().row) + 2 : 0;
    let pushed = 0;
    while (now - wfPhaseAt >= step && pushed < maxCatch) {
      pushWaterfallRow();
      wfPhaseAt += step;
      pushed++;
    }
    if (now - wfPhaseAt >= step) wfPhaseAt = now;
    if (due || now - wfDrawnAt >= WF_FRAME_MS) drawWaterfall();
    requestAnimationFrame(runWaterfall);
  }

  function seedWaterfall(items) {
    if (!Array.isArray(items) || !items.length) return;
    const step = rowStepMs();
    const max = Math.ceil(plotSize().wf / plotSize().row) + 2;
    const now = Date.now();
    while (bandRows.length < max) bandRows.push([]);
    for (const it of items) {
      if (!it || typeof it.tg !== 'number') continue;
      const end = (Number(it.ts) || 0) * 1000;
      const dur = Math.max(step, (Number(it.duration) || 0) * 1000);
      if (!end) continue;
      const start = end - dur;
      for (let i = 0; i < max; i++) {
        const t = now - i * step;
        if (t > end || t < start) continue;
        if (bandRows[i].some((hit) => hit.tg === it.tg)) continue;
        const who = speakerOf(it.call, it.name);
        const via = String(it.call || '').toUpperCase();
        const label = via && via !== who ? who + ' über ' + via : who;
        bandRows[i].push({ tg: it.tg, v: 1, call: who, label: label });
      }
    }
    drawWaterfall();
  }

  function seedFromService() {
    const proto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    let sock;
    try { sock = new WebSocket(proto + '//' + location.host + '/ws'); }
    catch (e) { return; }
    sock.onmessage = (ev) => {
      if (typeof ev.data !== 'string') return;
      let msg;
      try { msg = JSON.parse(ev.data); } catch (e) { return; }
      if (!msg || msg.type !== 'lastheard') return;
      seedWaterfall(msg.items);
      sock.close();
    };
  }

  let scaleDrawnAt = 0;
  function decaySpectrum() {
    let moved = false;
    for (const [tg, v] of bandSpec) {
      if (bandActive.has(tg)) { if (v !== 1) { bandSpec.set(tg, 1); moved = true; } continue; }
      moved = true;
      const n = v * 0.86;
      if (n < 0.03) bandSpec.delete(tg); else bandSpec.set(tg, n);
    }
    for (const tg of bandActive.keys()) if (bandSpec.get(tg) !== 1) { bandSpec.set(tg, 1); moved = true; }
    // Steht das Bild, reicht einmal je Sekunde. Verdeckt gar nicht.
    if (document.hidden || (!moved && performance.now() - scaleDrawnAt < 1000)) return;
    scaleDrawnAt = performance.now();
    drawScale();
  }

  function redrawBand() {
    if (document.hidden) return;
    wfGeo = null;
    drawScale();
    drawWaterfall();
  }

  function startBand() {
    placeBand();
    const F = window.FMNW;
    const wf = document.getElementById('band-wf');
    if (wf) {
      wf.addEventListener('pointermove', showCross);
      wf.addEventListener('pointerleave', hideCross);
    }
    if (F) {
      F.on('tglist', (items) => {
        bandNames.clear();
        for (const it of items || []) {
          if (Array.isArray(it) && typeof it[0] === 'number') bandNames.set(it[0], String(it[1] || ''));
        }
        redrawBand();
      });
      F.on('active', (items) => {
        const next = new Map();
        for (const it of items || []) {
          if (!it || typeof it.tg !== 'number') continue;
          const speaker = speakerOf(it.call, it.name);
          next.set(it.tg, { call: it.call, name: it.name || '', speaker: speaker, since: it.since });
          if (it.tg_name && !bandNames.has(it.tg)) bandNames.set(it.tg, it.tg_name);
        }
        const now = Date.now();
        for (const [tg, info] of bandActive) {
          if (!next.has(tg)) {
            bandRecent.set(tg, {
              t: now,
              call: info.call || '',
              name: info.name || '',
              speaker: info.speaker || speakerOf(info.call, info.name),
              label: speakerLabel(info)
            });
          }
        }
        for (const tg of next.keys()) bandRecent.delete(tg);
        bandActive.clear();
        for (const [tg, info] of next) bandActive.set(tg, info);
        redrawBand();
      });
      F.on('state', () => { placeMark(); paintBandHead(); syncBandScanUi(); });
      syncBandScanUi();
      ensureBandScanRow();
    }
    seedFromService();
    const band = document.getElementById('band');
    if (band) new MutationObserver(redrawBand).observe(band, { childList: true });
    window.addEventListener('resize', () => { syncBandHeadWrap(); redrawBand(); });
    document.addEventListener('visibilitychange', () => { if (!document.hidden) { redrawBand(); paintLegend(); } });
    for (const id of ['band-in', 'band-out', 'band-all']) {
      const b = document.getElementById(id);
      if (b) b.addEventListener('click', () => setTimeout(redrawBand, 0));
    }
    const head = document.getElementById('head');
    if (head) new MutationObserver(paintBandHead).observe(head, { attributes: true, attributeFilter: ['class'] });
    requestAnimationFrame(runWaterfall);
    setInterval(decaySpectrum, 120);
    redrawBand();
  }

  function setupPttStuckGuard() {
    let since = 0;
    setInterval(() => {
      const F = window.FMNW;
      const disp = document.getElementById('display');
      const pending = disp && disp.classList.contains('pending');
      const st = F && F.state && F.state();
      const txMine = st && st.tx && st.tx.active && st.tx.owner_is_me;
      if (txMine || !pending) {
        since = 0;
        return;
      }
      if (!since) since = Date.now();
      if (Date.now() - since < 8000) return;
      since = 0;
      if (F) {
        F.notice(
          'Senden bestätigt sich nicht in der Anzeige. Ton läuft ggf. trotzdem – '
          + 'Echotest-TG 9990 probieren. Seite einmal neu laden (Strg+F5).'
        );
        F.releasePtt();
      }
    }, 500);
  }

  function setupPttAudioPrime() {
    const prime = () => {
      document.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }));
    };
    const panel = document.querySelector('.band-card.band-wide');
    if (panel) panel.addEventListener('pointerdown', prime, { capture: true, once: true });
    const ptt = document.getElementById('ptt');
    if (ptt) {
      ptt.addEventListener('pointerdown', () => {
        const mute = document.getElementById('mute');
        if (mute && !mute.classList.contains('hidden')) prime();
      }, true);
    }
  }

  const LIST_BOXES = '.hist-list, .active-box, .lh-box, #monitor, .buddy-box';

  function syncListOverflow() {
    document.querySelectorAll(LIST_BOXES).forEach((box) => {
      const tall = box.scrollHeight > box.clientHeight + 1;
      const next = tall ? 'auto' : 'clip';
      if (box.style.overflowY !== next) box.style.overflowY = next;
    });
  }

  function setupListPageScroll() {
    syncListOverflow();
    const obs = new MutationObserver(syncListOverflow);
    document.querySelectorAll(LIST_BOXES).forEach((box) => {
      obs.observe(box, { childList: true, subtree: true, characterData: true });
    });
    for (const id of ['hist', 'active-card', 'lh', 'mon', 'buddy-card']) {
      const card = document.getElementById(id);
      if (card) card.addEventListener('toggle', syncListOverflow);
    }
    window.addEventListener('resize', syncListOverflow);
    document.addEventListener('wheel', (e) => {
      if (e.defaultPrevented || e.ctrlKey || e.metaKey) return;
      if (Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;
      const fav = document.getElementById('fav-dialog');
      if (fav && fav.open && e.target instanceof Element && fav.contains(e.target)) {
        const list = document.getElementById('fav-list');
        let dy = e.deltaY;
        if (e.deltaMode === 1) dy *= 16;
        else if (e.deltaMode === 2) dy *= (list ? list.clientHeight : window.innerHeight);
        e.preventDefault();
        if (list && dy) list.scrollTop += dy;
        return;
      }
      const box = e.target instanceof Element ? e.target.closest(LIST_BOXES) : null;
      if (!box) return;
      if (box.scrollHeight > box.clientHeight + 1) {
        const max = box.scrollHeight - box.clientHeight;
        if (e.deltaY < 0 && box.scrollTop > 0.5) return;
        if (e.deltaY > 0 && box.scrollTop < max - 0.5) return;
      }
      let dy = e.deltaY;
      if (e.deltaMode === 1) dy *= 16;
      else if (e.deltaMode === 2) dy *= window.innerHeight;
      if (!dy) return;
      if (document.documentElement.scrollHeight <= window.innerHeight + 1) return;
      e.preventDefault();
      window.scrollBy(0, dy);
    }, { passive: false });
  }

  function setupTablet() {
    const btn = document.getElementById('tablet');
    const app = document.querySelector('main.app');
    if (!btn || !app || btn.dataset.tabletDone === '1') return;
    btn.dataset.tabletDone = '1';
    const apply = (on) => {
      app.classList.toggle('tablet-on', on);
      btn.classList.toggle('on', on);
      btn.setAttribute('aria-pressed', on ? 'true' : 'false');
      const label = on ? t('Normale Ansicht', 'Normal view') : t('Tablet-Ansicht', 'Tablet view');
      btn.title = label;
      btn.setAttribute('aria-label', label);
      try { localStorage.setItem('fmnw-tablet', on ? '1' : '0'); } catch (e) { /* ohne Speicher */ }
      window.dispatchEvent(new Event('resize'));
    };
    let on = false;
    try { on = localStorage.getItem('fmnw-tablet') === '1'; } catch (e) { /* ohne Speicher */ }
    apply(on);
    btn.addEventListener('click', () => apply(!app.classList.contains('tablet-on')));
  }

  function start() {
    ensureButton();
    setupTablet();
    setupPttHint();
    placeControlPanel();
    setupPttAudioPrime();
    setupPttStuckGuard();
    setupListPageScroll();
    startBand();
    const watch = () => {
      const favs = favoritesFromPage();
      if (favs) paint(favs);
      paintDisplayName();
      placeMark();
    };
    const tg = document.getElementById('d-tg');
    const favs = document.getElementById('favs');
    const name = document.getElementById('d-name');
    const list = document.getElementById('fav-list');
    const monitor = document.getElementById('monitor');
    if (tg) new MutationObserver(watch).observe(tg, { childList: true, characterData: true, subtree: true });
    if (favs) new MutationObserver(watch).observe(favs, { childList: true, characterData: true, subtree: true });
    if (name) new MutationObserver(paintDisplayName).observe(name, { childList: true, characterData: true, subtree: true });
    if (list) new MutationObserver(decorateFavs).observe(list, { childList: true });
    if (monitor) new MutationObserver(paintMonitorNames).observe(monitor, { childList: true });
    const kfav = document.getElementById('k-fav');
    if (kfav) {
      kfav.addEventListener('click', () => {
        loadMonitorTgs().then(() => decorateFavs()).catch(() => {});
      });
    }
    const F = window.FMNW;
    if (F) {
      F.on('state', () => {
        const s = F.state();
        if (s && Array.isArray(s.monitor)) {
          monitorTgs = s.monitor.map(Number);
        }
        if (s && Array.isArray(s.favorite_switch)) {
          switchTgs = s.favorite_switch.map(Number);
        }
        if (s) syncMonChecks();
      });
    }
    const appRoot = document.querySelector('main.app');
    if (appRoot) {
      new MutationObserver(() => { relocateViewTabs(); syncViewTabPressed(); }).observe(appRoot, {
        attributes: true,
        attributeFilter: ['class'],
      });
    }
    loadFavorites().then(paint).catch(() => {});
    loadCustomNames().then(() => {
      paintDisplayName();
      decorateFavs();
      paintMonitorNames();
      placeMark();
    }).catch(() => {});
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();

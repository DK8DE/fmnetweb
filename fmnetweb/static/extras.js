// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
// Favoriten speichern, Häkchen für Monitor und Sofort, eigene TG-Namen.
(function () {
  const ADD_ID = 'k-fav-add';
  const MONITOR_MAX = 28;
  let customNames = {};
  let monitorTgs = [];
  let switchTgs = [];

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

  function currentTg() {
    const el = document.getElementById('d-tg');
    const m = String(el && el.textContent || '').match(/(\d{1,8})/);
    return m ? Number(m[1]) : null;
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


  function bindAdd() {
    const btn = document.getElementById(ADD_ID);
    if (!btn || btn.dataset.bound === '1') return;
    btn.dataset.bound = '1';
    btn.addEventListener('click', addFavorite);
    paint(favoritesFromPage() || []);
  }

  function start() {
    bindAdd();
    const watch = () => {
      const favs = favoritesFromPage();
      if (favs) paint(favs);
      paintDisplayName();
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
          syncMonChecks();
        }
      });
    }
    loadFavorites().then(paint).catch(() => {});
    loadCustomNames().then(() => {
      paintDisplayName();
      decorateFavs();
      paintMonitorNames();
    }).catch(() => {});
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();

/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – Einstellungsseite */
'use strict';
(function () {
  const $ = (id) => document.getElementById(id);
  const form = $('form');

  const TEXT = ['port', 'callsign', 'default_tg', 'monitor_tgs', 'favorite_tgs', 'buddies',
    'scan_hold_s', 'max_tx_s', 'rx_buffer_ms', 'recordings_max', 'idle_s', 'lat', 'lon', 'locator', 'qth',
    'sysop', 'website', 'aprs_callsign', 'aprs_interval_min', 'aprs_comment',
    'aprs_symbol', 'aprs_server', 'web_port', 'ca_port',
    'live_server', 'dashboard_url', 'api_port'];
  // Fehlerschlüssel des Dienstes -> Eingabefeld
  const FIELD_OF = { servers: 'server1' };

  function setResult(text, bad) {
    const r = $('result');
    r.textContent = text || '';
    r.classList.toggle('bad', !!bad);
  }
  function setGeneral(text) {
    $('general').textContent = text || '';
  }

  function clearErrors() {
    for (const e of form.querySelectorAll('.field-error[data-for]')) e.textContent = '';
    for (const i of form.querySelectorAll('input[aria-invalid]')) i.removeAttribute('aria-invalid');
    setGeneral('');
  }

  function showErrors(errors) {
    let first = null;
    const rest = [];
    for (const key of Object.keys(errors || {})) {
      const msg = String(errors[key]);
      const box = form.querySelector('.field-error[data-for="' + key + '"]');
      const input = $(FIELD_OF[key] || key);
      if (box) {
        box.textContent = msg;
        if (input) {
          input.setAttribute('aria-invalid', 'true');
          if (!first) first = input;
        }
      } else {
        rest.push(msg);
      }
    }
    if (first) {
      const details = first.closest('details');
      if (details) details.open = true;
      first.focus();
    }
    if (rest.length) setGeneral(rest.join(' '));
    else if (first) setGeneral('Bitte die markierten Felder prüfen.');
  }

  function listText(v) {
    return Array.isArray(v) ? v.join(', ') : (v === undefined || v === null ? '' : String(v));
  }

  // Wirksames APRS-Rufzeichen, wenn das Feld leer bleibt (wie im Dienst).
  function aprsDefault() {
    const base = $('callsign').value.trim().toUpperCase().split('-')[0];
    return base ? base + '-10' : 'z. B. DL1ABC-10';
  }
  function updateAprsPlaceholder() {
    $('aprs_callsign').placeholder = aprsDefault();
  }

  function showAprsStatus(st) {
    const el = $('aprs_status');
    if (!st) { el.textContent = ''; return; }
    if (!st.enabled) {
      el.textContent = 'APRS-Positionsmeldung ist aus.';
      el.classList.remove('bad');
      return;
    }
    const last = st.last_ok_ts
      ? new Date(st.last_ok_ts * 1000).toLocaleString('de-DE')
      : 'noch keine';
    el.textContent = 'Letzte Meldung: ' + last +
      (st.last_error ? ' / Fehler: ' + st.last_error : '');
    el.classList.toggle('bad', !!st.last_error);
  }

  const GEO_ERRORS = {
    1: 'Zugriff auf den Standort wurde verweigert. Bitte in den Browser-Einstellungen erlauben.',
    2: 'Der Standort ist nicht verfügbar.',
    3: 'Zeitüberschreitung bei der Standortbestimmung.',
  };

  function setupGeo() {
    const btn = $('geo');
    const msg = $('geo_msg');
    if (!window.isSecureContext || !navigator.geolocation) {
      btn.disabled = true;
      msg.textContent = 'Standort nur über eine sichere Verbindung (HTTPS) verfügbar.';
      return;
    }
    btn.addEventListener('click', () => {
      msg.textContent = '';
      btn.disabled = true;
      const label = btn.textContent;
      btn.textContent = 'Standort wird ermittelt …';
      const done = () => { btn.disabled = false; btn.textContent = label; };
      navigator.geolocation.getCurrentPosition((pos) => {
        done();
        $('lat').value = pos.coords.latitude.toFixed(6);
        $('lon').value = pos.coords.longitude.toFixed(6);
        for (const id of ['lat', 'lon']) $(id).dispatchEvent(new Event('input'));
        msg.textContent = '';
        queueSave();
      }, (err) => {
        done();
        msg.textContent = GEO_ERRORS[err && err.code] ||
          ('Standort konnte nicht ermittelt werden' + (err && err.message ? ': ' + err.message : '.'));
      }, { enableHighAccuracy: true, timeout: 15000, maximumAge: 60000 });
    });
  }

  async function api(method, url, body) {
    const opt = { method, credentials: 'same-origin', cache: 'no-store', headers: {} };
    if (body !== undefined) {
      opt.headers['Content-Type'] = 'application/json';
      opt.body = JSON.stringify(body);
    }
    const r = await fetch(url, opt);
    if (r.status === 401) {
      location.href = '/login';
      throw new Error('Nicht angemeldet');
    }
    let data = null;
    try { data = await r.json(); } catch (e) { data = null; }
    return { status: r.status, data };
  }

  // Zuletzt geladene (vom Dienst normalisierte) Einstellungen
  let current = null;
  // Änderungen hieran führen zur Neuanmeldung am Reflektor (wie in app.py)
  const REFLECTOR_KEYS = ['servers', 'port', 'callsign', 'default_tg', 'monitor_tgs',
    'opus_bitrate'];
  // Stationsinfos: SvxLink übernimmt sie mit einem kurzen Neustart
  const INFO_KEYS = ['locator', 'lat', 'lon', 'qth', 'sysop', 'website'];

  function differs(a, b, keys) {
    if (!a || !b) return true;
    return keys.some((k) => listText(a[k]) !== listText(b[k]));
  }

  async function load() {
    try {
      const { data } = await api('GET', '/api/settings');
      if (!data) throw new Error('Keine Daten');
      current = data;
      if (data.version) $('about_version').textContent = String(data.version);
      $('update_send_callsign').checked = data.update_send_callsign !== false;
      const servers = Array.isArray(data.servers) ? data.servers : [];
      setValue('server1', servers[0] || '');
      setValue('server2', servers.slice(1).join(', '));
      for (const k of TEXT) setValue(k, listText(data[k]));
      setChecked('aprs_enabled', !!data.aprs_enabled);
      setChecked('sstv_auto_rx', !!data.sstv_auto_rx);
      setChecked('sstv_auto_rx_closed', !!data.sstv_auto_rx_closed);
      setChecked('api_enabled', !!data.api_enabled);
      setChecked('api_require_password', !!data.api_require_password);
      setValue('opus_bitrate', String(data.opus_bitrate || 20000));
      updateAprsPlaceholder();
      showAprsStatus(data.aprs_status);
      setValue('auth_key', '');
      setValue('web_password', '');
      setChecked('web_password_clear', false);
      $('web_password_clear').disabled = !data.web_password_set;
      $('web_password_clear').closest('.field').classList.toggle('hidden', !data.web_password_set);
      if (data.web_password_set) {
        $('web_password').placeholder = 'unverändert';
        $('web_pw_help').textContent = 'Passwort-Schutz ist aktiv. Leer lassen = unverändert.';
      } else {
        $('web_password').placeholder = 'kein Passwort – Seite offen';
        $('web_pw_help').textContent = 'Kein Passwort gesetzt: Jeder im Netz kann die Seite öffnen. Mindestens 4 Zeichen.';
      }
      if (data.auth_key_set) {
        $('auth_key').placeholder = 'unverändert';
        $('auth_help').textContent = 'Wird nie angezeigt. Leer lassen, um es nicht zu ändern.';
      } else {
        $('auth_key').placeholder = 'noch nicht gesetzt';
        $('auth_help').textContent = 'Pflichtfeld: das Passwort für den Reflektor eintragen.';
      }
      markSaved();
    } catch (e) {
      setGeneral('Einstellungen konnten nicht geladen werden: ' + e.message);
    }
  }

  function setValue(id, value) {
    const el = $(id);
    if (!el || document.activeElement === el) return;
    el.value = value;
  }

  function setChecked(id, on) {
    const el = $(id);
    if (!el || document.activeElement === el) return;
    el.checked = !!on;
  }

  let savedKey = '';
  function markSaved() {
    savedKey = current ? JSON.stringify(collectCurrent()) : '';
  }

  function unchanged() {
    return !!savedKey && JSON.stringify(collect()) === savedKey;
  }

  // Gespeicherter Stand aus den geladenen Daten, nicht aus dem Formular:
  // ein Feld, das gerade bearbeitet wird, darf nicht als schon gespeichert gelten.
  function collectCurrent() {
    const data = {};
    const servers = current && Array.isArray(current.servers) ? current.servers : [];
    data.servers = [String(servers[0] || '').trim(), servers.slice(1).map(String).join(', ').trim()].filter((s) => s);
    for (const k of TEXT) data[k] = listText(current ? current[k] : '').trim();
    data.aprs_enabled = !!(current && current.aprs_enabled);
    data.sstv_auto_rx = !!(current && current.sstv_auto_rx);
    data.sstv_auto_rx_closed = !!(current && current.sstv_auto_rx_closed);
    data.api_enabled = !!(current && current.api_enabled);
    data.api_require_password = !!(current && current.api_require_password);
    data.opus_bitrate = String((current && current.opus_bitrate) || 20000);
    return data;
  }

  function collect() {
    const data = {};
    data.servers = [$('server1').value.trim(), $('server2').value.trim()].filter((s) => s);
    for (const k of TEXT) data[k] = $(k).value.trim();
    data.aprs_enabled = $('aprs_enabled').checked;
    data.sstv_auto_rx = $('sstv_auto_rx').checked;
    data.sstv_auto_rx_closed = $('sstv_auto_rx_closed').checked;
    data.api_enabled = $('api_enabled').checked;
    data.api_require_password = $('api_require_password').checked;
    data.opus_bitrate = $('opus_bitrate').value;
    const key = $('auth_key').value;
    if (key.trim()) data.auth_key = key;
    if ($('web_password_clear').checked) data.web_password_clear = true;
    else if ($('web_password').value !== '') data.web_password = $('web_password').value;
    return data;
  }

  let saveChain = Promise.resolve(true);
  let portRedirect = false;

  function queueSave() {
    saveChain = saveChain.then(saveNow, saveNow);
    return saveChain;
  }

  async function saveNow() {
    if (!current || unchanged()) return true;
    clearErrors();
    setResult('');
    try {
      const payload = collect();
      const before = current;
      const { status, data } = await api('POST', '/api/settings', payload);
      if (data && data.ok) {
        setValue('auth_key', '');
        setValue('web_password', '');
        if (data.redirect) {
          portRedirect = true;
          setResult('Gespeichert. Der Dienst startet neu – weiter in 3 s …');
          setTimeout(() => { location.href = data.redirect; }, 3000);
          return true;
        }
        await load();
        if (payload.auth_key || differs(before, current, REFLECTOR_KEYS)) {
          setResult('Gespeichert. Die Verbindung wird mit den neuen Werten aufgebaut.');
        } else if (differs(before, current, INFO_KEYS)) {
          setResult('Gespeichert – Stationsinfos übertragen');
        } else {
          setResult('Gespeichert.');
        }
        return true;
      }
      if (data && data.errors) showErrors(data.errors);
      else setGeneral('Speichern fehlgeschlagen (HTTP ' + status + ').');
      return false;
    } catch (e) {
      setGeneral('Speichern fehlgeschlagen: ' + e.message);
      return false;
    }
  }

  async function test() {
    const btn = $('test');
    btn.disabled = true;
    const label = btn.textContent;
    btn.textContent = 'Teste Verbindung …';
    setResult('');
    try {
      const { data } = await api('POST', '/api/test');
      if (!data) throw new Error('keine Antwort');
      const ok = data.state === 'verbunden';
      setResult((ok ? 'Verbindung erfolgreich: ' : 'Keine Verbindung: ') +
        (data.status_text || data.state), !ok);
    } catch (e) {
      setResult('Test fehlgeschlagen: ' + e.message, true);
    } finally {
      btn.disabled = false;
      btn.textContent = label;
    }
  }

  // --- Update (F7) --------------------------------------------------------
  // Geprüft wird vom Gerät (beim Start, täglich); hier nur Anzeige und Knöpfe.
  const UPD_FAST_MS = 2000;
  const UPD_SLOW_MS = 30000;
  const UPD_CHECK_TIMEOUT_MS = 2 * 60 * 1000;
  const UPD_INSTALL_TIMEOUT_MS = 8 * 60 * 60 * 1000;  // SvxLink-Neubau auf kleinem Pi
  let busySince = 0;       // seit wann "wird geprüft/installiert" angezeigt wird
  let upd = null;          // letzter Status von /api/update
  let installing = false;  // dieser Browser hat die Installation angestoßen
  let updTimer = null;

  function verText(v, b) {
    const parts = [];
    if (v) parts.push(String(v));
    if (b !== null && b !== undefined) parts.push('Build ' + b);
    return parts.join(', ');
  }

  function updText(d) {
    const local = verText(d.local, d.local_build);
    switch (d.state) {
      case 'available':
        return 'Update verfügbar: ' + (d.remote || '?') +
          (d.remote_build !== null && d.remote_build !== undefined ? ' (Build ' + d.remote_build + ')' : '');
      case 'checking':
        return installing ? 'Update: wird installiert …' : 'Update: wird geprüft …';
      case 'updating':
        return 'Update: wird installiert …';
      case 'error':
        return 'Update – Fehler: ' + (d.msg || 'unbekannt');
      case 'current':
      case 'updated':
        return 'Update: aktuell' + (local ? ' (' + local + ')' : '');
      default:
        return 'Update: noch nicht geprüft' + (local ? ' (installiert: ' + local + ')' : '');
    }
  }

  // Zeigt den Status; Rückgabe true = bald erneut fragen.
  function showUpdate(d) {
    upd = d;
    const line = $('upd_status');
    if (installing && d.state === 'updated') {
      line.textContent = 'Update: installiert – Seite lädt neu';
      line.className = 'status-line';
      setTimeout(() => location.reload(), 2000);
      return false;
    }
    if (installing && (d.state === 'error' || d.state === 'current')) installing = false;
    let busy = d.state === 'checking' || d.state === 'updating' || installing;
    // Hängt eine Prüfung/Installation (keine Rückmeldung vom Gerät), Knopf wieder freigeben.
    const now = Date.now();
    if (!busy) busySince = 0;
    else if (!busySince) busySince = now;
    const limit = installing || d.state === 'updating' ? UPD_INSTALL_TIMEOUT_MS : UPD_CHECK_TIMEOUT_MS;
    const stuck = busy && now - busySince > limit;
    if (stuck) {
      installing = false;
      busy = false;
    }
    line.textContent = stuck
      ? 'Update: Keine Rückmeldung vom Update-Dienst – bitte später erneut „Nach Update suchen“ ' +
        '(Details: /var/log/fmnetweb-update.log).'
      : updText(d);
    line.className = 'status-line' + (d.state === 'error' || stuck ? ' bad' : '') +
      (d.state === 'available' && !installing ? ' avail' : '');
    if (d.local) $('about_version').textContent = verText(d.local, d.local_build);
    const avail = d.state === 'available' && !installing;
    $('upd_install').classList.toggle('hidden', !avail);
    $('upd_install').disabled = !avail;
    $('upd_check').disabled = busy;
    return busy;
  }

  async function pollUpdate() {
    clearTimeout(updTimer);
    let fast = installing;
    try {
      const r = await fetch('/api/update', { cache: 'no-store', credentials: 'same-origin' });
      if (r.status === 401) { location.href = '/login'; return; }
      if (r.ok) fast = showUpdate(await r.json());
    } catch (e) {
      // Während der Installation startet der Dienst neu – einfach weiter fragen.
      if (!installing) $('upd_status').textContent = 'Update: Status nicht abrufbar';
    }
    updTimer = setTimeout(pollUpdate, fast ? UPD_FAST_MS : UPD_SLOW_MS);
  }

  async function requestUpdate(kind) {
    const { status, data } = await api('POST', '/api/update/' + kind);
    if (!data || !data.ok) {
      throw new Error((data && data.error) || ('HTTP ' + status));
    }
    if (data.status) showUpdate(data.status);
  }

  function updFailed(e) {
    installing = false;
    $('upd_status').className = 'status-line bad';
    $('upd_status').textContent = 'Update – Fehler: ' + e.message;
    $('upd_check').disabled = false;
  }

  async function updCheck() {
    busySince = 0;
    $('upd_check').disabled = true;
    $('upd_status').className = 'status-line';
    $('upd_status').textContent = 'Update: wird geprüft …';
    try {
      await requestUpdate('check');
    } catch (e) {
      updFailed(e);
      return;
    }
    clearTimeout(updTimer);
    updTimer = setTimeout(pollUpdate, UPD_FAST_MS);
  }

  // Änderungsliste (changes.json) als Überschrift je Version mit Punkten. Texte
  // stammen vom Update-Server: nur als Text einsetzen, nie als HTML.
  function paintChanges(box, list) {
    const lang = window.FMNW_LANG === 'en' ? 'en' : 'de';
    box.textContent = '';
    (Array.isArray(list) ? list : []).forEach((c) => {
      const lines = c && [c[lang], c.de, c.en].find((l) => Array.isArray(l) && l.length);
      if (!lines) return;
      const h = document.createElement('h4');
      h.textContent = 'Version ' + verText(c.version, c.build) + (c.date
        ? ' · ' + (lang === 'de' ? c.date.split('-').reverse().join('.') : c.date) : '');
      const ul = document.createElement('ul');
      lines.forEach((t) => {
        const li = document.createElement('li');
        li.textContent = String(t);
        ul.appendChild(li);
      });
      box.append(h, ul);
    });
    return box.childElementCount > 0;
  }

  // „Was ist neu?“ zur installierten Version; klappt nach einem Update einmal auf.
  const SEEN_KEY = 'fmnw-changes-seen';
  async function loadWhatsNew() {
    try {
      const r = await fetch('/static/changes.json', { cache: 'no-cache' });
      if (!r.ok) return;
      const list = await r.json();
      const box = $('whats_new');
      if (!paintChanges($('whats_new_list'), list)) return;
      box.classList.remove('hidden');
      const newest = String(list[0].build);
      if (localStorage.getItem(SEEN_KEY) !== newest) {
        box.open = true;
        localStorage.setItem(SEEN_KEY, newest);
      }
    } catch (e) { /* reine Anzeige */ }
  }

  // Rückfrage im Seitenstil (kein window.confirm)
  function updInstall() {
    if (!upd || upd.state !== 'available') return;
    const dlg = $('upd_dialog');
    $('upd_dialog_text').textContent = 'Update auf ' + (upd.remote || 'die neue Version') +
      ' installieren? Der Dienst startet dabei neu, laufende Verbindungen werden kurz getrennt.';
    $('upd_changes_box').classList.toggle('hidden', !paintChanges($('upd_changes'), upd.changes));
    dlg.returnValue = '';
    dlg.showModal();
  }

  async function updInstallConfirmed() {
    busySince = 0;
    installing = true;
    $('upd_install').disabled = true;
    $('upd_install').classList.add('hidden');
    $('upd_check').disabled = true;
    $('upd_status').className = 'status-line';
    $('upd_status').textContent = 'Update: wird installiert …';
    try {
      await requestUpdate('install');
    } catch (e) {
      updFailed(e);
      return;
    }
    clearTimeout(updTimer);
    updTimer = setTimeout(pollUpdate, UPD_FAST_MS);
  }

  async function saveSendCallsign() {
    const box = $('update_send_callsign');
    const msg = $('upd_saved');
    box.disabled = true;
    msg.textContent = '';
    try {
      const { status, data } = await api('POST', '/api/settings', { update_send_callsign: box.checked });
      if (!data || !data.ok) throw new Error('HTTP ' + status);
      msg.textContent = box.checked
        ? 'Gespeichert: Das Rufzeichen wird bei der Update-Prüfung mitgesendet.'
        : 'Gespeichert: Das Rufzeichen wird nicht mehr mitgesendet.';
    } catch (e) {
      box.checked = !box.checked;
      msg.textContent = 'Speichern fehlgeschlagen: ' + e.message;
    } finally {
      box.disabled = false;
    }
  }

  $('upd_check').addEventListener('click', updCheck);
  $('upd_install').addEventListener('click', updInstall);
  $('upd_dialog').addEventListener('close', () => {
    if ($('upd_dialog').returnValue === 'ok') updInstallConfirmed();
  });
  $('update_send_callsign').addEventListener('change', saveSendCallsign);

  form.addEventListener('submit', (ev) => {
    ev.preventDefault();
    queueSave();
  });
  $('test').addEventListener('click', test);
  $('callsign').addEventListener('input', updateAprsPlaceholder);
  setupGeo();
  const SAVE_IDS = ['server1', 'server2'].concat(TEXT, [
    'auth_key', 'web_password', 'web_password_clear',
    'aprs_enabled', 'sstv_auto_rx', 'sstv_auto_rx_closed',
    'api_enabled', 'api_require_password', 'opus_bitrate',
  ]);
  for (const id of SAVE_IDS) {
    const el = $(id);
    if (!el) continue;
    if (el.type === 'checkbox' || el.tagName === 'SELECT') {
      el.addEventListener('change', () => { queueSave(); });
    } else {
      el.addEventListener('blur', () => { queueSave(); });
    }
  }
  const back = document.querySelector('a.back');
  if (back) {
    back.addEventListener('click', async (ev) => {
      ev.preventDefault();
      const ok = await queueSave();
      if (ok && !portRedirect) location.href = back.href;
    });
  }
  for (const i of form.querySelectorAll('input')) {
    i.addEventListener('input', () => {
      i.removeAttribute('aria-invalid');
      const key = Object.keys(FIELD_OF).find((k) => FIELD_OF[k] === i.id) || i.id;
      const box = form.querySelector('.field-error[data-for="' + key + '"]');
      if (box) box.textContent = '';
    });
  }
  load();
  pollUpdate();
  loadWhatsNew();
})();

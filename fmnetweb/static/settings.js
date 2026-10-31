/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – Einstellungsseite */
'use strict';
(function () {
  const $ = (id) => document.getElementById(id);
  const form = $('form');

  const TEXT = ['port', 'callsign', 'default_tg', 'monitor_tgs', 'favorite_tgs',
    'scan_hold_s', 'max_tx_s', 'rx_buffer_ms', 'lat', 'lon', 'locator', 'qth',
    'sysop', 'website', 'aprs_callsign', 'aprs_interval_min', 'aprs_comment',
    'aprs_symbol', 'aprs_server', 'web_port', 'ca_port', 'sw', 'sw_ver'];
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
  const REFLECTOR_KEYS = ['servers', 'port', 'callsign', 'default_tg', 'sw', 'sw_ver'];
  // Stationsinfos: werden ohne Neuanmeldung übertragen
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
      const servers = Array.isArray(data.servers) ? data.servers : [];
      $('server1').value = servers[0] || '';
      $('server2').value = servers.slice(1).join(', ');
      for (const k of TEXT) $(k).value = listText(data[k]);
      $('aprs_enabled').checked = !!data.aprs_enabled;
      updateAprsPlaceholder();
      showAprsStatus(data.aprs_status);
      $('auth_key').value = '';
      $('web_password').value = '';
      $('web_password_clear').checked = false;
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
    } catch (e) {
      setGeneral('Einstellungen konnten nicht geladen werden: ' + e.message);
    }
  }

  function collect() {
    const data = {};
    data.servers = [$('server1').value.trim(), $('server2').value.trim()].filter((s) => s);
    for (const k of TEXT) data[k] = $(k).value.trim();
    data.aprs_enabled = $('aprs_enabled').checked;
    const key = $('auth_key').value;
    if (key.trim()) data.auth_key = key;
    if ($('web_password_clear').checked) data.web_password_clear = true;
    else if ($('web_password').value !== '') data.web_password = $('web_password').value;
    return data;
  }

  async function save(ev) {
    ev.preventDefault();
    clearErrors();
    setResult('');
    const btn = $('save');
    btn.disabled = true;
    try {
      const payload = collect();
      const before = current;
      const { status, data } = await api('POST', '/api/settings', payload);
      if (data && data.ok) {
        $('auth_key').value = '';
        $('web_password').value = '';
        if (data.redirect) {
          setResult('Gespeichert. Der Dienst startet neu – weiter in 3 s …');
          setTimeout(() => { location.href = data.redirect; }, 3000);
          return;
        }
        await load();
        if (payload.auth_key || differs(before, current, REFLECTOR_KEYS)) {
          setResult('Gespeichert. Die Verbindung wird mit den neuen Werten aufgebaut.');
        } else if (differs(before, current, INFO_KEYS)) {
          setResult('Gespeichert – Stationsinfos übertragen');
        } else {
          setResult('Gespeichert.');
        }
      } else if (data && data.errors) {
        showErrors(data.errors);
      } else {
        setGeneral('Speichern fehlgeschlagen (HTTP ' + status + ').');
      }
    } catch (e) {
      setGeneral('Speichern fehlgeschlagen: ' + e.message);
    } finally {
      btn.disabled = false;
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

  form.addEventListener('submit', save);
  $('test').addEventListener('click', test);
  $('echo').addEventListener('click', () => { location.href = '/?echotest=1'; });
  $('callsign').addEventListener('input', updateAprsPlaceholder);
  setupGeo();
  for (const i of form.querySelectorAll('input')) {
    i.addEventListener('input', () => {
      i.removeAttribute('aria-invalid');
      const key = Object.keys(FIELD_OF).find((k) => FIELD_OF[k] === i.id) || i.id;
      const box = form.querySelector('.field-error[data-for="' + key + '"]');
      if (box) box.textContent = '';
    });
  }
  load();
})();

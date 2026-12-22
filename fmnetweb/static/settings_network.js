// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
// Netzwerk unter den Experten: IPv4 und, falls vorhanden, WLAN.
(function () {
  const box = document.getElementById('network');
  if (!box) return;
  const iface = document.getElementById('net-iface');
  const method = document.getElementById('net-method');
  const address = document.getElementById('net-address');
  const prefix = document.getElementById('net-prefix');
  const gateway = document.getElementById('net-gateway');
  const dns1 = document.getElementById('net-dns1');
  const dns2 = document.getElementById('net-dns2');
  const apply = document.getElementById('net-apply');
  const status = document.getElementById('net-status');
  const link = document.getElementById('net-link');
  const wifiBox = document.getElementById('net-wifi');
  const scan = document.getElementById('net-scan');
  const list = document.getElementById('net-list');
  const ssid = document.getElementById('net-ssid');
  const pass = document.getElementById('net-pass');
  const connect = document.getElementById('net-connect');
  let interfaces = [];

  function lang() {
    return window.FMNW_LANG || document.documentElement.lang || 'de';
  }
  function t(de, en) {
    return lang() === 'en' ? en : de;
  }
  function say(text, bad) {
    status.textContent = text || '';
    status.classList.toggle('bad', !!bad);
  }
  function current() {
    return interfaces.find((item) => item.name === iface.value) || interfaces[0] || null;
  }
  function fill(item) {
    if (!item) return;
    method.value = item.method === 'manual' ? 'manual' : 'auto';
    address.value = item.address || '';
    prefix.value = item.prefix || 24;
    gateway.value = item.gateway || '';
    dns1.value = (item.dns && item.dns[0]) || '';
    dns2.value = (item.dns && item.dns[1]) || '';
    const fixed = method.value === 'manual';
    address.disabled = !fixed;
    prefix.disabled = !fixed;
    gateway.disabled = !fixed;
    dns1.disabled = !fixed;
    dns2.disabled = !fixed;
  }
  function wifiName(item) {
    return (item && (item.ssid || item.connection)) || '';
  }
  function showLink(data) {
    if (!link) return;
    const lan = interfaces.find((item) => item.type === 'ethernet' && item.address);
    const wifi = interfaces.find((item) => item.type === 'wifi');
    const parts = [];
    if (lan) parts.push(t('LAN', 'LAN') + ' ' + lan.address);
    if (wifi && wifi.state === 'connected' && wifiName(wifi)) {
      let text = t('WLAN verbunden mit ', 'Wi-Fi connected to ') + wifiName(wifi);
      if (wifi.address) text += ' · ' + wifi.address;
      parts.push(text);
    } else if (wifi) {
      parts.push(t('WLAN nicht verbunden', 'Wi-Fi not connected'));
    }
    const via = data && data.internet;
    if (via && wifi && via === wifi.name) parts.push(t('Internet über WLAN', 'Internet via Wi-Fi'));
    else if (via && lan && via === lan.name) parts.push(t('Internet über LAN', 'Internet via LAN'));
    link.textContent = parts.join('. ') + (parts.length ? '.' : '');
    if (wifi && wifi.state === 'connected' && wifiName(wifi) && !ssid.value) ssid.value = wifiName(wifi);
  }
  function renderIfaces(data) {
    interfaces = (data && data.interfaces) || [];
    iface.textContent = '';
    for (const item of interfaces) {
      const opt = document.createElement('option');
      opt.value = item.name;
      const kind = item.type === 'wifi' ? 'WLAN' : 'LAN';
      const extra = item.type === 'wifi' && wifiName(item) ? ' · ' + wifiName(item) : (item.address ? ' · ' + item.address : '');
      opt.textContent = item.name + ' (' + kind + ')' + extra;
      iface.appendChild(opt);
    }
    const lan = interfaces.find((item) => item.type === 'ethernet' && item.address);
    const active = lan || interfaces.find((item) => item.state === 'connected') || interfaces[0];
    if (active) iface.value = active.name;
    fill(current());
    showLink(data);
    wifiBox.hidden = !(data && data.wifi);
    if (!data || !data.available) {
      say(t('NetworkManager wurde nicht gefunden.', 'NetworkManager was not found.'), true);
      apply.disabled = true;
    } else {
      apply.disabled = false;
    }
  }
  async function load() {
    try {
      const r = await fetch('/api/network', { cache: 'no-store', credentials: 'same-origin' });
      const data = await r.json();
      if (!r.ok || !data || !data.ok) throw new Error('net');
      renderIfaces(data);
      if (data.available) say('');
    } catch (e) {
      say(t('Netzwerk gerade nicht lesbar.', 'Network is unavailable right now.'), true);
    }
  }
  async function post(url, body) {
    const r = await fetch(url, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body || {})
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok || !data || !data.ok) throw new Error(data.error || 'net');
    return data;
  }
  iface.addEventListener('change', () => fill(current()));
  method.addEventListener('change', () => {
    const fixed = method.value === 'manual';
    address.disabled = !fixed;
    prefix.disabled = !fixed;
    gateway.disabled = !fixed;
    dns1.disabled = !fixed;
    dns2.disabled = !fixed;
  });
  apply.addEventListener('click', async () => {
    const item = current();
    if (!item) return;
    apply.disabled = true;
    say(t('Netzwerk wird übernommen …', 'Applying network …'));
    try {
      const dns = [dns1.value.trim(), dns2.value.trim()].filter(Boolean);
      const data = await post('/api/network', {
        iface: item.name,
        method: method.value,
        address: address.value.trim(),
        prefix: Number(prefix.value),
        gateway: gateway.value.trim(),
        dns: dns
      });
      if (data.network) renderIfaces(data.network);
      say(data.message || t('Netzwerk übernommen.', 'Network applied.'));
    } catch (e) {
      say(String(e.message || e), true);
    }
    apply.disabled = false;
  });
  scan.addEventListener('click', async () => {
    scan.disabled = true;
    say(t('WLAN wird gesucht …', 'Scanning for Wi-Fi …'));
    list.textContent = '';
    try {
      const data = await post('/api/network/scan', {});
      const networks = data.networks || [];
      if (!networks.length) say(t('Kein WLAN gefunden.', 'No Wi-Fi network found.'));
      else say('');
      for (const net of networks) {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'btn net-pick';
        const currentWifi = interfaces.find((item) => item.type === 'wifi' && item.state === 'connected');
        const here = currentWifi && wifiName(currentWifi) === net.ssid;
        btn.textContent = net.ssid + '  ' + net.signal + ' %  ' + (net.security || '') + (here ? t('  verbunden', '  connected') : '');
        btn.addEventListener('click', () => {
          ssid.value = net.ssid;
          pass.focus();
        });
        list.appendChild(btn);
      }
    } catch (e) {
      say(String(e.message || e), true);
    }
    scan.disabled = false;
  });
  connect.addEventListener('click', async () => {
    connect.disabled = true;
    say(t('WLAN wird verbunden …', 'Connecting Wi-Fi …'));
    try {
      const data = await post('/api/network/wifi', { ssid: ssid.value.trim(), password: pass.value });
      pass.value = '';
      if (data.network) renderIfaces(data.network);
      say(data.message || t('WLAN verbunden.', 'Wi-Fi connected.'));
    } catch (e) {
      say(String(e.message || e), true);
    }
    connect.disabled = false;
  });
  load();
})();

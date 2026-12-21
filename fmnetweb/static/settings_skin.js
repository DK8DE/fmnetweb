// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
// Skin-Auswahl auf der Einstellungsseite.
(function () {
  const sel = document.getElementById('skin_id');
  const status = document.getElementById('skin_status');
  const title = document.getElementById('skin_title');
  const label = document.getElementById('skin_label');
  const help = document.getElementById('skin_help');
  if (!sel) return;

  function lang() {
    return window.FMNW_LANG || document.documentElement.lang || 'de';
  }
  function t(de, en) {
    return lang() === 'en' ? en : de;
  }
  function skinName(item) {
    return lang() === 'en' ? (item.name_en || item.name || item.id) : (item.name || item.id);
  }
  if (title) title.textContent = t('Oberfläche', 'Appearance');
  if (label) label.textContent = t('Skin', 'Skin');
  if (help) help.textContent = t(
    'Original ist die Oberfläche des Installers. Die anderen Skins nutzen das eigene Layout.',
    'Original is the installer interface. The other skins use the custom layout.'
  );

  async function load() {
    const r = await fetch('/api/skins', { cache: 'no-store', credentials: 'same-origin' });
    const d = await r.json();
    if (!r.ok || !d || !d.ok) throw new Error('skins');
    sel.textContent = '';
    for (const item of d.skins || []) {
      const opt = document.createElement('option');
      opt.value = item.id;
      opt.textContent = skinName(item);
      sel.appendChild(opt);
    }
    sel.value = d.active || 'original';
  }

  async function waitApplied(id) {
    for (let i = 0; i < 20; i++) {
      await new Promise((resolve) => setTimeout(resolve, 250));
      const r = await fetch('/api/skins', { cache: 'no-store', credentials: 'same-origin' });
      const d = await r.json().catch(() => null);
      if (d && d.applied === id) return true;
    }
    return false;
  }

  sel.addEventListener('change', () => {
    const id = sel.value;
    sel.disabled = true;
    if (status) status.textContent = t('Skin wird umgeschaltet …', 'Switching skin …');
    fetch('/api/skins', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: id }),
    }).then((r) => r.json().then((d) => ({ r: r, d: d }))).then(async (res) => {
      if (!res.r.ok || !res.d || !res.d.ok) throw new Error((res.d && res.d.error) || 'switch');
      const ok = await waitApplied(id);
      if (!ok) throw new Error('timeout');
      location.reload();
    }).catch(() => {
      sel.disabled = false;
      if (status) status.textContent = t('Skin konnte nicht umgeschaltet werden.', 'Could not switch skin.');
    });
  });

  load().catch(() => {
    if (status) status.textContent = t('Skins konnten nicht geladen werden.', 'Could not load skins.');
  });
})();

// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
// SSTV-Bilder auf dem Linux-PC ab einem Datum löschen.
(function () {
  const $ = (id) => document.getElementById(id);
  const btn = $('sstv-clean-go');
  const dateEl = $('sstv-clean-date');
  const status = $('sstv-clean-status');
  if (!btn || !dateEl || !status) return;

  function say(text) { status.textContent = text; }

  function cutoff() {
    const raw = String(dateEl.value || '');
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(raw);
    if (!m) return null;
    const y = Number(m[1]), mo = Number(m[2]), d = Number(m[3]);
    const dt = new Date(y, mo - 1, d);
    if (dt.getFullYear() !== y || dt.getMonth() !== mo - 1 || dt.getDate() !== d) return null;
    return { before: dt.getTime() / 1000, label: d + '.' + mo + '.' + y };
  }

  btn.addEventListener('click', async () => {
    const cut = cutoff();
    if (!cut) {
      say('Bitte ein Datum wählen.');
      return;
    }
    btn.disabled = true;
    say('Bilder werden geprüft …');
    try {
      const list = await fetch('/api/sstv-images', { cache: 'no-store' });
      if (!list.ok) throw new Error('list');
      const data = await list.json();
      const images = data && Array.isArray(data.images) ? data.images : [];
      const n = images.filter((e) => Number(e.ts) < cut.before).length;
      if (!n) {
        say('Keine Bilder vor diesem Datum.');
        return;
      }
      const frage = n === 1
        ? '1 Bild vor dem ' + cut.label + ' löschen?'
        : n + ' Bilder vor dem ' + cut.label + ' löschen?';
      if (!window.confirm(frage)) {
        say('');
        return;
      }
      say('Bilder werden gelöscht …');
      const r = await fetch('/api/sstv-images/delete-before', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ before: cut.before }),
      });
      const out = await r.json().catch(() => null);
      if (!r.ok || !out || !out.ok) throw new Error('delete');
      const deleted = Number(out.deleted) || 0;
      say(deleted === 1 ? '1 Bild gelöscht.' : deleted + ' Bilder gelöscht.');
    } catch (e) {
      say('Löschen fehlgeschlagen.');
    } finally {
      btn.disabled = false;
    }
  });
})();

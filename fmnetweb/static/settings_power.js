// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
// Herunterfahren und Neustart oben in der Einstellungsseite.
(function () {
  const openBtn = document.getElementById('power-open');
  const dialog = document.getElementById('power-dialog');
  const offBtn = document.getElementById('power-off');
  const rebootBtn = document.getElementById('power-reboot');
  const cancelBtn = document.getElementById('power-cancel');
  const status = document.getElementById('power-status');
  if (!openBtn || !dialog) return;

  function lang() {
    return window.FMNW_LANG || document.documentElement.lang || 'de';
  }
  function t(de, en) {
    return lang() === 'en' ? en : de;
  }
  function say(text, bad) {
    if (!status) return;
    status.hidden = !text;
    status.textContent = text || '';
    status.classList.toggle('bad', !!bad);
  }
  function busy(on) {
    offBtn.disabled = on;
    rebootBtn.disabled = on;
    cancelBtn.disabled = on;
    openBtn.disabled = on;
  }
  openBtn.addEventListener('click', () => {
    say('');
    if (typeof dialog.showModal === 'function') dialog.showModal();
    else dialog.setAttribute('open', '');
    cancelBtn.focus();
  });
  cancelBtn.addEventListener('click', () => dialog.close());
  dialog.addEventListener('cancel', (event) => {
    if (offBtn.disabled) event.preventDefault();
  });
  async function run(action) {
    busy(true);
    say(action === 'reboot'
      ? t('Linux-PC startet neu …', 'Linux PC is restarting …')
      : t('Linux-PC wird heruntergefahren …', 'Linux PC is shutting down …'));
    try {
      const response = await fetch('/api/power', {
        method: 'POST',
        credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: action })
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok || !data || !data.ok) throw new Error(data.error || 'power');
      dialog.close();
      say(data.message || status.textContent);
    } catch (error) {
      busy(false);
      say(String(error.message || error), true);
    }
  }
  offBtn.addEventListener('click', () => run('poweroff'));
  rebootBtn.addEventListener('click', () => run('reboot'));
})();

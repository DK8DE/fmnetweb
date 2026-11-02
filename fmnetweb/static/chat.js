/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – Reiter „Chat“: bettet den WebChat des FM-Funknetzes ein (Adresse aus
 * den Einstellungen, leer = Reiter aus). Der Rahmen bleibt nach dem ersten Öffnen
 * bestehen, damit der Chat beim Reiterwechsel verbunden bleibt. */
'use strict';
(function () {
  const $ = (id) => document.getElementById(id);
  const F = window.FMNW;
  const S = window.FMNW_SSTV;
  if (!F) return;

  let on = false;
  let loadedUrl = '';

  function chatUrl() {
    const s = F.state();
    return s && typeof s.chat_url === 'string' ? s.chat_url : '';
  }

  function ensureFrame(url) {
    if (loadedUrl === url) return;
    const box = $('chat-frame');
    box.textContent = '';
    const f = document.createElement('iframe');
    f.src = url;
    f.title = 'Chat des FM-Funknetzes';
    f.referrerPolicy = 'no-referrer';
    f.setAttribute('allow', 'clipboard-write');
    box.appendChild(f);
    loadedUrl = url;
  }

  function setChat(want) {
    const url = chatUrl();
    if (want && !url) want = false;
    if (want === on) return;
    if (want && S && S.viewOn) S.setView(false);   // SSTV-Sitzung sauber verlassen
    on = want;
    document.querySelector('main.app').classList.toggle('chat-on', on);
    $('view-chat').classList.toggle('hidden', !on);
    $('tab-chat').setAttribute('aria-selected', on ? 'true' : 'false');
    if (on) {
      if (F.releasePtt) F.releasePtt();
      $('tab-funk').setAttribute('aria-selected', 'false');
      $('tab-sstv').setAttribute('aria-selected', 'false');
      ensureFrame(url);
      window.scrollTo(0, 0);
    } else if (!(S && S.viewOn)) {
      $('tab-funk').setAttribute('aria-selected', 'true');
    }
  }

  function render() {
    const url = chatUrl();
    $('tab-chat').classList.toggle('hidden', !url);
    $('chat-open').href = url || '#';
    const s = F.state();
    const call = s && s.callsign ? s.callsign : '';
    $('chat-hint').textContent = 'Im Chat mit deinem Rufzeichen anmelden'
      + (call ? ', z. B. „' + call + '“' : '') + '.';
    if (!url) { setChat(false); if (loadedUrl) { $('chat-frame').textContent = ''; loadedUrl = ''; } }
    else if (on && loadedUrl !== url) ensureFrame(url);
  }

  $('tab-chat').addEventListener('click', () => setChat(true));
  $('tab-funk').addEventListener('click', () => setChat(false));
  $('tab-sstv').addEventListener('click', () => setChat(false));
  if (S && S.onEnter) S.onEnter(() => setChat(false));
  F.on('state', render);
  render();
})();

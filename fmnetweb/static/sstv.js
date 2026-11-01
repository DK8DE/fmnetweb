/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – SSTV-Ansicht: Reiter, Sitzung auf dem Pi (TG 26599), Empfang,
 * Galerie, Senden. Baut auf window.FMNW (app.js) und den sstv-*.js-Modulen auf. */
'use strict';
(function () {
  const $ = (id) => document.getElementById(id);
  const F = window.FMNW;
  const M = window.FMNW_SSTV_MODES;
  if (!F || !M) return;
  const SSTV_TG = M.SSTV_TG;

  let viewOn = false;
  // Ansicht verlassen: laufende Sendung zuerst abbrechen (Senden-Teil setzt das)
  const leaveHooks = [];

  function st() { return F.state(); }
  function onTg() { const s = st(); return !!s && s.tg === SSTV_TG; }

  // --- Reiter --------------------------------------------------------------
  function setView(on) {
    if (on === viewOn) return;
    if (!on) for (const fn of leaveHooks) fn();
    viewOn = on;
    F.sstvView = on;
    document.querySelector('main.app').classList.toggle('sstv-on', on);
    $('view-sstv').classList.toggle('hidden', !on);
    $('tab-funk').setAttribute('aria-selected', on ? 'false' : 'true');
    $('tab-sstv').setAttribute('aria-selected', on ? 'true' : 'false');
    F.send({ cmd: 'sstv_view', on: on });
    renderBanner();
    if (on) window.scrollTo(0, 0);
  }

  function renderBanner() {
    const b = $('sstv-banner');
    const s = st();
    const wrong = viewOn && s && s.sstv && s.sstv.in_session && s.tg !== SSTV_TG;
    b.textContent = wrong ? 'TG gewechselt – SSTV nur auf ' + SSTV_TG : '';
    b.classList.toggle('hidden', !wrong);
  }

  // Hinweis in der Funk-Ansicht, wenn ein Bild ankommt
  function incomingHint(call) {
    if (viewOn) return;
    F.notice('📷 SSTV-Bild von ' + (call || 'unbekannt') + ' kommt an – antippen zum Ansehen');
    const n = $('notice');
    const open = () => { n.removeEventListener('click', open); setView(true); };
    n.addEventListener('click', open);
  }

  function setup() {
    $('tab-funk').addEventListener('click', () => setView(false));
    $('tab-sstv').addEventListener('click', () => setView(true));
    F.on('open', () => { if (viewOn) F.send({ cmd: 'sstv_view', on: true }); });
    F.on('state', renderBanner);
  }

  setup();

  // Für die Teile Empfang/Senden in dieser Datei
  window.FMNW_SSTV = {
    get viewOn() { return viewOn; }, onTg: onTg, setView: setView,
    incomingHint: incomingHint, onLeave: (fn) => leaveHooks.push(fn),
  };
})();

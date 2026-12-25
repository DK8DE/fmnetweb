// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
// Einstellungsseite in Karten anordnen (alle Skins).
(function () {
  if (document.body.classList.contains('skin-settings')) return;

  const LEFT = {
    reflektor: 1, reflector: 1,
    sprechgruppen: 1, talkgroups: 1,
    betrieb: 1, operation: 1,
    ton: 1, audio: 1
  };
  const RIGHT = {
    'rc-28': 1,
    station: 1,
    'station (anzeige im dashboard)': 1,
    'station (shown on the dashboard)': 1,
    aprs: 1,
    weboberflaeche: 1,
    'weboberfläche': 1,
    'web interface': 1,
    'hw-ptt über serial': 1,
    'hw-ptt via serial': 1
  };

  function keyOf(el) {
    const label = el && el.querySelector('.list-head > span:last-child');
    return String((label || el) && (label || el).textContent || '').trim().toLowerCase();
  }

  function card(nodes, wide) {
    const box = document.createElement('section');
    box.className = 'skin-settings-card' + (wide ? ' skin-settings-wide' : '');
    const anchor = nodes[0];
    anchor.parentNode.insertBefore(box, anchor);
    for (const n of nodes) box.appendChild(n);
    return box;
  }

  function layout() {
    const form = document.getElementById('form');
    if (!form || form.dataset.skinLaid === '1') return;
    form.dataset.skinLaid = '1';
    document.body.classList.add('skin-settings');

    const sys = document.getElementById('sysmon');
    if (sys) {
      sys.classList.add('skin-settings-card', 'skin-settings-wide');
      if (sys.nextElementSibling !== form) form.parentNode.insertBefore(sys, form);
    }

    const grid = document.createElement('div');
    grid.className = 'skin-settings-grid';
    const left = document.createElement('div');
    left.className = 'skin-settings-col';
    const right = document.createElement('div');
    right.className = 'skin-settings-col';
    grid.appendChild(left);
    grid.appendChild(right);
    form.insertBefore(grid, form.firstChild);

    const heads = Array.from(form.querySelectorAll(':scope > h2.section'));
    for (const head of heads) {
      const nodes = [head];
      let next = head.nextElementSibling;
      while (next && next.tagName !== 'H2' && !next.classList.contains('expert') && next.id !== 'result' && next.id !== 'save') {
        nodes.push(next);
        next = next.nextElementSibling;
      }
      const box = card(nodes, false);
      const key = keyOf(head);
      if (RIGHT[key]) right.appendChild(box);
      else left.appendChild(box);
    }

    const rcTitle = document.getElementById('rc-title');
    if (rcTitle && rcTitle.parentNode && rcTitle.parentNode.parentNode === right) {
      right.appendChild(rcTitle.parentNode);
    }

    const serialTitle = document.getElementById('serial-title');
    if (serialTitle && serialTitle.parentNode && serialTitle.parentNode.parentNode === right) {
      right.appendChild(serialTitle.parentNode);
    }

    const stationHead = Array.from(right.querySelectorAll('h2.section')).find((h) => {
      const key = keyOf(h);
      return key.indexOf('station') === 0;
    });
    const webHead = document.getElementById('web_title');
    if (stationHead && webHead && stationHead.parentNode && webHead.parentNode
        && stationHead.parentNode.parentNode === right && webHead.parentNode.parentNode === right
        && stationHead.parentNode.nextElementSibling !== webHead.parentNode) {
      right.insertBefore(webHead.parentNode, stationHead.parentNode.nextElementSibling);
    }

    const apiPort = document.getElementById('api_port');
    if (apiPort) {
      const apiCard = apiPort.closest('.skin-settings-card');
      if (apiCard) right.appendChild(apiCard);
    }

    const actions = document.createElement('div');
    actions.className = 'skin-settings-actions';
    const result = document.getElementById('result');
    if (result) actions.appendChild(result);
    for (const id of ['test', 'echo']) {
      const btn = document.getElementById(id);
      if (btn) actions.appendChild(btn);
    }
    form.appendChild(actions);

    const net = document.getElementById('network');
    if (net) {
      net.classList.add('skin-settings-card', 'skin-settings-wide');
      form.insertBefore(net, actions);
    }

    const sstvClean = document.getElementById('sstv-clean');
    if (sstvClean) {
      sstvClean.classList.add('skin-settings-card', 'skin-settings-wide');
      form.insertBefore(sstvClean, actions);
    }

    const expert = form.querySelector(':scope > details.expert');
    if (expert) {
      form.insertBefore(card([expert], true), actions);
    }

    const about = document.querySelector('main.wrap > section.about');
    if (about) {
      const update = document.getElementById('update');
      if (update) {
        const updateCard = document.createElement('section');
        updateCard.className = 'skin-settings-card skin-settings-wide';
        const title = document.createElement('h2');
        title.className = 'section';
        title.innerHTML = '<span class="list-head"><span class="list-ico list-ico-upd" aria-hidden="true"></span><span>Update</span></span>';
        updateCard.appendChild(title);
        updateCard.appendChild(update);
        about.parentNode.insertBefore(updateCard, about);
      }
      about.classList.add('skin-settings-card', 'skin-settings-wide');
    }
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', layout);
  else layout();
})();

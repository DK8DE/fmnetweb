// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
// Systemüberwachung auf der Einstellungsseite: CPU, RAM und Festplatte, sparsam abgefragt.
(function () {
  const box = document.getElementById('sysmon');
  const cpuText = document.getElementById('sys-cpu');
  const ramText = document.getElementById('sys-ram');
  const cpuBar = document.getElementById('sys-cpu-bar');
  const ramBar = document.getElementById('sys-ram-bar');
  const cpuMeter = document.getElementById('sys-cpu-meter');
  const ramMeter = document.getElementById('sys-ram-meter');
  const ramHelp = document.getElementById('sys-ram-text');
  const tempText = document.getElementById('sys-cpu-temp');
  const tempBar = document.getElementById('sys-temp-bar');
  const tempMeter = document.getElementById('sys-temp-meter');
  const diskText = document.getElementById('sys-disk');
  const diskBar = document.getElementById('sys-disk-bar');
  const diskMeter = document.getElementById('sys-disk-meter');
  const diskHelp = document.getElementById('sys-disk-text');
  const canvas = document.getElementById('sys-cpu-graph');
  if (!box || !cpuText || !ramText || !cpuBar || !ramBar || !canvas || !tempText || !tempBar || !diskText || !diskBar || !diskHelp) return;

  const HIST = 60;
  const STEP_MS = 2000;
  const hist = [];
  let timer = 0;

  function lang() {
    return window.FMNW_LANG || document.documentElement.lang || 'de';
  }
  function t(de, en) {
    return lang() === 'en' ? en : de;
  }
  function pct(n) {
    return (Math.round(n * 10) / 10).toFixed(1).replace('.', lang() === 'en' ? '.' : ',') + ' %';
  }
  function gb(bytes) {
    const n = bytes / (1024 * 1024 * 1024);
    const s = (Math.round(n * 10) / 10).toFixed(1);
    return (lang() === 'en' ? s : s.replace('.', ',')) + ' GB';
  }
  function deg(n) {
    const s = (Math.round(n * 10) / 10).toFixed(1);
    return (lang() === 'en' ? s : s.replace('.', ',')) + ' °C';
  }
  function setBar(bar, meter, value) {
    const v = Math.max(0, Math.min(100, value));
    bar.style.width = v + '%';
    if (meter) meter.setAttribute('aria-valuenow', String(Math.round(v)));
  }
  function contentHeight(el) {
    const top = el.getBoundingClientRect().top;
    let bottom = top;
    for (const child of el.children) {
      bottom = Math.max(bottom, child.getBoundingClientRect().bottom);
    }
    return bottom - top;
  }
  function fitGraph() {
    const left = canvas.parentElement;
    const right = left && left.nextElementSibling;
    if (!left || !right || window.matchMedia('(max-width: 759px)').matches) {
      canvas.style.height = '';
      return;
    }
    const gap = canvas.getBoundingClientRect().top - left.getBoundingClientRect().top;
    const next = Math.max(88, Math.round(contentHeight(right) - gap));
    if (canvas.style.height !== next + 'px') canvas.style.height = next + 'px';
  }
  function paint() {
    fitGraph();
    const w = Math.max(1, canvas.clientWidth);
    const h = Math.max(1, canvas.clientHeight);
    const dpr = window.devicePixelRatio || 1;
    const pw = Math.round(w * dpr);
    const ph = Math.round(h * dpr);
    if (canvas.width !== pw || canvas.height !== ph) {
      canvas.width = pw;
      canvas.height = ph;
    }
    const g = canvas.getContext('2d');
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    const css = getComputedStyle(document.documentElement);
    const bg = css.getPropertyValue('--rx-bg').trim() || '#0a0e17';
    const line = css.getPropertyValue('--skin-line').trim() || '#345441';
    const accent = css.getPropertyValue('--skin-accent').trim() || '#86F579';
    g.fillStyle = bg;
    g.fillRect(0, 0, w, h);
    g.strokeStyle = line;
    g.lineWidth = 1;
    for (const yv of [0.5, 1]) {
      const y = Math.round(h - yv * (h - 2)) + 0.5;
      g.beginPath();
      g.moveTo(0, y);
      g.lineTo(w, y);
      g.stroke();
    }
    if (hist.length < 2) return;
    const step = w / (HIST - 1);
    g.beginPath();
    hist.forEach((v, i) => {
      const x = i * step;
      const y = h - 1 - (Math.max(0, Math.min(100, v)) / 100) * (h - 2);
      if (i === 0) g.moveTo(x, y);
      else g.lineTo(x, y);
    });
    g.strokeStyle = accent;
    g.lineWidth = 2;
    g.stroke();
    g.lineTo((hist.length - 1) * step, h);
    g.lineTo(0, h);
    g.closePath();
    g.globalAlpha = 0.22;
    g.fillStyle = accent;
    g.fill();
    g.globalAlpha = 1;
  }
  async function tick() {
    if (document.hidden) return;
    try {
      const r = await fetch('/api/system', { cache: 'no-store', credentials: 'same-origin' });
      const data = await r.json();
      if (!r.ok || !data || !data.ok) throw new Error('sys');
      const cpu = Number(data.cpu) || 0;
      const ram = Number(data.mem_percent) || 0;
      cpuText.textContent = pct(cpu);
      ramText.textContent = pct(ram);
      setBar(cpuBar, cpuMeter, cpu);
      setBar(ramBar, ramMeter, ram);
      if (data.cpu_temp == null || data.cpu_temp === '') {
        tempText.textContent = t('nicht verfügbar', 'unavailable');
        tempText.classList.remove('sysmon-hot');
        setBar(tempBar, tempMeter, 0);
      } else {
        const temp = Number(data.cpu_temp);
        tempText.textContent = deg(temp);
        tempText.classList.toggle('sysmon-hot', temp >= 80);
        setBar(tempBar, tempMeter, temp);
      }
      ramHelp.textContent = t('Belegt ', 'Used ') + gb(Number(data.mem_used) || 0)
        + t(' von ', ' of ') + gb(Number(data.mem_total) || 0);
      if (data.disk_total) {
        const disk = Number(data.disk_percent) || 0;
        diskText.textContent = pct(disk);
        setBar(diskBar, diskMeter, disk);
        diskHelp.textContent = t('Belegt ', 'Used ') + gb(Number(data.disk_used) || 0)
          + t(' von ', ' of ') + gb(Number(data.disk_total) || 0);
      } else {
        diskText.textContent = t('nicht verfügbar', 'unavailable');
        setBar(diskBar, diskMeter, 0);
        diskHelp.textContent = '';
      }
      hist.push(cpu);
      if (hist.length > HIST) hist.shift();
      paint();
    } catch (e) {
      ramHelp.textContent = t('Systemwerte gerade nicht verfügbar.', 'System values are unavailable right now.');
    }
  }
  function start() {
    if (timer) return;
    tick();
    timer = window.setInterval(tick, STEP_MS);
  }
  function stop() {
    if (!timer) return;
    window.clearInterval(timer);
    timer = 0;
  }
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) stop();
    else start();
  });
  window.addEventListener('resize', paint);
  if (!document.hidden) start();
})();

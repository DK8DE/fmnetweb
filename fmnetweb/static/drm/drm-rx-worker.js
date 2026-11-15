/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – EasyPal/HamDRM-Empfang im Worker (die Oberfläche bleibt bedienbar, Anti-Ziel „Browser hängt“).
 * Vorlage: sstv-tx-worker.js (Worker-Rahmen und Nachrichten).
 * Haupt -> Worker: {cmd: 'pcm', buf: ArrayBuffer(Int16, 16 kHz)}, {cmd: 'end'} (talker_stop),
 *   {cmd: 'reset', seq} (TG-Wechsel, neuer Worker)
 * Worker -> Haupt: die DrmRx-Ereignisse unverändert ('file' mit übertragenem bytes-Puffer), dazu {type: 'active', on}
 *   bei jeder Änderung von DrmRx.active, {type: 'error', text} nach einer abgefangenen Ausnahme (Zustand verworfen)
 *   und nach jedem reset das Echo {type: 'reset', seq}: Alles danach stammt aus
 *   dem neuen Zustand (sstv-drm.js verwirft Ereignisse bis zum Echo). Die Uhr ist die echte (Date.now); .active wird auch ohne neue PCM alle
 *   CHECK_MS geprüft, damit „SSTV-Töne stumm“ nach einem Abbruch ohne talker_stop nicht hängen bleibt. */
'use strict';
importScripts('drm-tables.js', 'drm-fft.js', 'drm-resample.js', 'drm-crc.js', 'drm-conv.js', 'drm-interleave.js',
              'drm-fac.js', 'drm-mlc.js', 'drm-rs.js', 'drm-acquire.js', 'drm-track.js', 'drm-chanest.js',
              'drm-frame.js', 'drm-mot-rx.js', 'drm-rx.js');

const CHECK_MS = 500;
let active = false;

const rx = new self.FMNW_DRM_RX.DrmRx({
  onEvent: (e) => {
    if (e.type === 'file' && e.bytes) {
      const b = e.bytes.slice();   // eigener Puffer, der übertragen werden kann
      self.postMessage(Object.assign({}, e, { bytes: b }), [b.buffer]);
    } else {
      self.postMessage(e);
    }
  },
});

function checkActive() {
  const on = rx.active;
  if (on === active) return;
  active = on;
  self.postMessage({ type: 'active', on: on });
}

// Eine Ausnahme im Empfänger (unbekannte Eingabe) legt den Worker nicht still: Zustand verwerfen und als
// {type: 'error', text} melden; sstv.js startet den Worker dann begrenzt oft neu.
self.onmessage = (ev) => {
  const d = ev.data || {};
  try {
    if (d.cmd === 'pcm' && d.buf instanceof ArrayBuffer) rx.push(new Int16Array(d.buf));
    else if (d.cmd === 'end') rx.end();
    else if (d.cmd === 'reset') { rx.reset(); self.postMessage({ type: 'reset', seq: d.seq }); }
    else return;
  } catch (e) {
    try { rx.reset(); } catch (e2) { /* der Haupt-Thread startet den Worker neu */ }
    self.postMessage({ type: 'error', text: String(e && e.message ? e.message : e) });
  }
  checkActive();
};

setInterval(checkActive, CHECK_MS);

/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – SSTV-Sendetakt im Worker (Timer im Hintergrund-Tab nicht gedrosselt).
 * {cmd:'start', pcm: ArrayBuffer(Int16)} -> {type:'block', buf, sent, total} ... {type:'done'}
 * {cmd:'drm', file: ArrayBuffer, name, profile, rs, callsign, shapeFrac?, hold?} (EasyPal): lädt die Sendekette
 *   per importScripts, kodiert mit FMNW_DRM_TX.encodeFile (FAC-Rufzeichen über normCallsign) und meldet
 *   {type:'encoded', total, durationS}; danach Takt wie bei 'start'. Mit hold: true wartet die fertige Sendung auf
 *   {cmd:'go'} – so kodiert die Ansicht vor der Sendetaste (der Dienst beendet eine Sendung nach 1 s ohne Ton).
 *   Fehler beim Kodieren: {type:'error', text}.
 * {cmd:'stop'} beendet sofort und verwirft eine gehaltene Sendung. */
'use strict';
importScripts('sstv-image.js');

const BLOCK = 320;
let timer = null;
let held = null;    // kodierte EasyPal-Sendung, die auf 'go' wartet
let drmLoaded = false;

function stop() {
  if (timer !== null) clearInterval(timer);
  timer = null;
}

function pace(pcm) {
  const total = Math.ceil(pcm.length / BLOCK);
  const p = self.FMNW_SSTV_IMG.pacer(() => performance.now());
  let sent = 0;
  const step = () => {
    const due = Math.min(total, p.due(sent));
    while (sent < due) {
      const blk = new Int16Array(BLOCK);   // letzter Block mit Stille aufgefüllt
      blk.set(pcm.subarray(sent * BLOCK, Math.min(pcm.length, (sent + 1) * BLOCK)));
      sent++;
      self.postMessage({ type: 'block', buf: blk.buffer, sent: sent, total: total }, [blk.buffer]);
    }
    if (sent >= total) {
      stop();
      self.postMessage({ type: 'done' });
    }
  };
  step();
  timer = setInterval(step, 10);
}

// Sendekette erst beim ersten EasyPal-Bild laden (analoge Sendungen brauchen sie nicht)
function loadDrm() {
  if (drmLoaded) return;
  importScripts('drm/drm-tables.js', 'drm/drm-fft.js', 'drm/drm-resample.js', 'drm/drm-crc.js', 'drm/drm-conv.js',
                'drm/drm-interleave.js', 'drm/drm-fac.js', 'drm/drm-mlc.js', 'drm/drm-ofdm-tx.js', 'drm/drm-rs.js',
                'drm/drm-mot-tx.js', 'drm/drm-tx.js');
  drmLoaded = true;
}

function drm(d) {
  let e;
  try {
    loadDrm();
    const X = self.FMNW_DRM_TX;
    const opts = { profile: d.profile || X.PROFILE_DEFAULT, rs: d.rs === undefined ? X.RS_DEFAULT : d.rs,
                   callsign: self.FMNW_DRM_FAC.normCallsign(d.callsign || '') };
    if (typeof d.shapeFrac === 'number') opts.shapeFrac = d.shapeFrac;
    e = X.encodeFile(new Uint8Array(d.file), String(d.name || ''), opts);
  } catch (err) {
    self.postMessage({ type: 'error', text: String((err && err.message) || err) });
    return;
  }
  self.postMessage({ type: 'encoded', total: Math.ceil(e.pcm.length / BLOCK), durationS: e.durationS });
  if (d.hold) held = e.pcm;
  else pace(e.pcm);
}

self.onmessage = (ev) => {
  const d = ev.data || {};
  if (d.cmd === 'stop') { stop(); held = null; return; }
  if (d.cmd === 'go') {
    if (held && timer === null) { const p = held; held = null; pace(p); }
    return;
  }
  if (d.cmd === 'drm' && d.file instanceof ArrayBuffer) { stop(); held = null; drm(d); return; }
  if (d.cmd !== 'start' || !(d.pcm instanceof ArrayBuffer)) return;
  stop();
  held = null;
  pace(new Int16Array(d.pcm));
};

/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – SSTV-Sendetakt im Worker (Timer im Hintergrund-Tab nicht gedrosselt).
 * {cmd:'start', pcm: ArrayBuffer(Int16)} -> {type:'block', buf, sent, total} ... {type:'done'}
 * {cmd:'stop'} beendet sofort. */
'use strict';
importScripts('sstv-image.js');

const BLOCK = 320;
let timer = null;

function stop() {
  if (timer !== null) clearInterval(timer);
  timer = null;
}

self.onmessage = (ev) => {
  const d = ev.data || {};
  if (d.cmd === 'stop') { stop(); return; }
  if (d.cmd !== 'start' || !(d.pcm instanceof ArrayBuffer)) return;
  stop();
  const pcm = new Int16Array(d.pcm);
  const total = Math.ceil(pcm.length / BLOCK);
  const pace = self.FMNW_SSTV_IMG.pacer(() => performance.now());
  let sent = 0;
  const step = () => {
    const due = Math.min(total, pace.due(sent));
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
};

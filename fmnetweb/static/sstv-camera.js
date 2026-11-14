/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* Kamera als Bildquelle für SSTV: getUserMedia, Standbild, Freigabe aller Tracks. */
(function () {
  'use strict';
  let stream = null;

  // Idempotent: stoppt alle Tracks und löst das Video vom Stream
  function close() {
    const s = stream;
    stream = null;
    if (s) for (const t of s.getTracks()) { try { t.stop(); } catch (e) { /* egal */ } }
    const v = document.getElementById('sstv-cam-video');
    if (v) { try { v.pause(); } catch (e) { /* egal */ } v.srcObject = null; }
  }

  // Öffnet die Kamera (optional eine bestimmte) und zeigt sie im Video-Element.
  // Liefert die Liste der Videoeingänge (Namen gibt es erst nach der Freigabe).
  async function open(videoEl, deviceId) {
    close();
    const video = deviceId ? { deviceId: { exact: deviceId } } : { facingMode: 'environment' };
    let s;
    try {
      s = await navigator.mediaDevices.getUserMedia({ video: video, audio: false });
    } catch (e) {
      // gemerkte Kamera nicht mehr da: mit der Standardkamera noch einmal
      if (deviceId && e && (e.name === 'OverconstrainedError' || e.name === 'NotFoundError')) {
        s = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
      } else { throw e; }
    }
    stream = s;
    try {
      videoEl.srcObject = s;
      await videoEl.play();
      const all = await navigator.mediaDevices.enumerateDevices();
      return { devices: all.filter((d) => d.kind === 'videoinput') };
    } catch (e) {
      close();
      throw e;
    }
  }

  // Standbild aus dem Video, auf maxEdge begrenzt; Format wie loadFile in sstv.js
  function capture(videoEl, maxEdge) {
    let w = videoEl.videoWidth, h = videoEl.videoHeight;
    if (!w || !h) throw new Error('Kein Bild');
    const big = Math.max(w, h);
    if (big > maxEdge) {
      const f = maxEdge / big;
      w = Math.max(1, Math.round(w * f));
      h = Math.max(1, Math.round(h * f));
    }
    const c = document.createElement('canvas');
    c.width = w; c.height = h;
    const g = c.getContext('2d');
    g.drawImage(videoEl, 0, 0, w, h);
    const d = g.getImageData(0, 0, w, h);
    return { width: d.width, height: d.height, data: d.data };
  }

  window.FMNW_SSTV_CAM = { open: open, capture: capture, close: close };
})();

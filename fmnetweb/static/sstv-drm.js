/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – EasyPal/HamDRM-Empfang in der SSTV-Ansicht: Anzeige-Logik ohne DOM (in Node testbar).
 * Vorlage: Empfangsteil von sstv.js (Statuszeilen, Galerie-Eintrag, Belegt-Anzeige).
 *
 * createDrmView(deps) -> {onEvent(ev), reset(), active, busy}
 *   deps: status(text), showCard(on), setInfo({profile, callsign, snrDb}), setProgress(got, total),
 *         decodeImage(bytes) -> Promise<{width, height, rgba}>, draw(rgba, w, h), addToGallery(entry) -> Promise,
 *         tg() -> number, busy(on) (optional: S.rxBusy, sperrt das Senden)
 *   onEvent nimmt die DrmRx-Ereignisse aus drm-rx-worker.js unverändert, dazu {type: 'active', on}.
 *     Für 'file' gibt es das Promise des Dekodierens zurück (Tests), sonst undefined.
 *   reset()  TG-Wechsel oder Worker beendet: Karte zu, ein laufendes Dekodieren wird verworfen (kein Bild, kein Eintrag).
 *   active   DRM-Empfänger synchron (für „SSTV-Töne stumm“)
 *   busy     Karte offen (Empfang läuft)
 * Regeln: Die Karte öffnet bei 'sync' und schließt, wenn der Empfänger nicht mehr aktiv ist und keine Datei mehr
 * dekodiert wird. Nur ein vollständig dekodiertes Bild kommt in die Galerie, nie ein Teilbestand (Spec §6.4). */
(function (root) {
  'use strict';

  function createDrmView(deps) {
    const d = deps;
    let shown = false, active = false, decoding = 0, gen = 0, call = '', final = false;

    function setBusy(on) {
      if (shown === on) return;
      shown = on;
      d.showCard(on);
      if (typeof d.busy === 'function') d.busy(on);
    }

    function status(t, isFinal) {
      final = !!isFinal;
      d.status(t);
    }

    function maybeClose() {
      if (active || decoding || !shown) return;
      setBusy(false);
      if (!final) status('Warte auf Bild …', false);
    }

    function who(ev) { return (ev && ev.callsign) || call || '?'; }

    function decode(ev) {
      const g = gen, c = who(ev), name = ev.name || '?';
      decoding++;
      let p;
      try { p = Promise.resolve(d.decodeImage(ev.bytes)); } catch (e) { p = Promise.reject(e); }
      return p.then((r) => {
        if (g !== gen) return;
        d.draw(r.rgba, r.width, r.height);
        status('Empfangen: EasyPal · ' + c, true);
        return d.addToGallery({ rgba: r.rgba, width: r.width, height: r.height, mode: 'easypal', call: c === '?' ? '' : c,
                                ts: Date.now() / 1000, sent: false, partial: false, tg: d.tg() });
      }, () => {
        if (g === gen) status('EasyPal-Bild nicht lesbar (' + name + ')', true);
      }).catch(() => null).then((rec) => {
        if (g !== gen) return null;
        decoding--;
        maybeClose();
        return rec;
      });
    }

    function onEvent(ev) {
      if (!ev || typeof ev.type !== 'string') return undefined;
      switch (ev.type) {
        case 'sync':
          active = true;
          final = false;
          call = '';             // neues Signal: Rufzeichen kommt mit dem FAC
          setBusy(true);
          d.setInfo({ profile: ev.profile || null, callsign: call, snrDb: ev.snrDb });
          d.setProgress(0, 0);
          status('EasyPal · ' + (call || '?') + ' · Signal gefunden', false);
          break;
        case 'fac':
          if (ev.callsign) call = String(ev.callsign);
          d.setInfo({ profile: ev.profile || null, callsign: call, snrDb: ev.snrDb });
          break;
        case 'segment':
          d.setProgress(ev.got, ev.total);
          status('EasyPal · ' + (call || '?') + ' · Segmente ' + ev.got + '/' + (ev.total ? ev.total : '?'), false);
          break;
        case 'file':
          if (ev.callsign) call = String(ev.callsign);
          return decode(ev);
        case 'incomplete':
          status('EasyPal-Bild unvollständig (' + ev.got + '/' + (ev.total ? ev.total : '?') + ' Segmente)', true);
          maybeClose();
          break;
        case 'lost':
          active = false;
          status('EasyPal: Signal verloren, suche …', true);   // bleibt stehen, auch wenn die Karte schließt
          maybeClose();
          break;
        case 'ignored':
          if (ev.reason === 'hybrid') status('EasyPal-Hybrid wird nicht unterstützt', true);
          else if (ev.reason === 'duplicate') status('EasyPal · ' + (call || '?') + ' · Bild schon empfangen', false);
          break;
        case 'active':
          active = !!ev.on;
          if (!active) maybeClose();
          break;
        default:
          break;
      }
      return undefined;
    }

    function reset() {
      gen++;
      decoding = 0;
      active = false;
      call = '';
      if (shown) { setBusy(false); status('Warte auf Bild …', false); }
      final = false;
    }

    return {
      onEvent: onEvent, reset: reset,
      get active() { return active; },
      get busy() { return shown; },
    };
  }

  const api = { createDrmView: createDrmView };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_SSTV_DRM = api;
})(typeof window !== 'undefined' ? window : globalThis);

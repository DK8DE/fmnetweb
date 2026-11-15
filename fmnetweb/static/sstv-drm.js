/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – EasyPal/HamDRM-Empfang auf den SSTV-TGs: Anzeige-Logik und Stummschaltung ohne DOM (in Node testbar).
 * Vorlage: Empfangsteil von sstv.js (Statuszeilen, Galerie-Eintrag, Belegt-Anzeige, updateMute).
 *
 * createDrmView(deps) -> {onEvent(ev), reset() -> seq, active, busy}
 *   deps: status(text), showCard(on), setInfo({profile, callsign, snrDb}), setProgress(got, total),
 *         decodeImage(bytes) -> Promise<{width, height, rgba}> (Ablehnung mit e.tooBig, e.width, e.height: „zu groß“), draw(rgba, w, h), addToGallery(entry) -> Promise,
 *         tg() -> number, busy(on) (optional: S.rxBusy, sperrt das Senden),
 *         hint(callsign) (optional: einmal je Signal beim ersten FAC, Hinweis in der Funk-Ansicht)
 *   onEvent nimmt die DrmRx-Ereignisse aus drm-rx-worker.js unverändert, dazu {type: 'active', on} und das Echo
 *     {type: 'reset', seq}. Für 'file' gibt es das Promise des Dekodierens zurück (Tests), sonst undefined.
 *   reset()  TG-Wechsel oder neuer Worker: Karte zu, ein laufendes Dekodieren wird verworfen (kein Bild, kein Eintrag).
 *            Gibt eine Folgenummer zurück, die der Aufrufer als {cmd: 'reset', seq} an den Worker schickt. Bis dessen
 *            Echo {type: 'reset', seq} ankommt, werden alle Ereignisse verworfen: Sie stammen noch aus dem alten Zustand
 *            (vor dem reset abgeschickt) und dürfen weder die Karte öffnen noch ein Bild unter der neuen TG speichern.
 *   active   DRM-Empfänger synchron (für „SSTV-Töne stumm“)
 *   busy     Karte offen (Empfang läuft)
 *
 * createMuteGate({enabled(), active(), mute(on), delayMs(), setTimeout?, clearTimeout?}) -> {update()}
 *   „SSTV-Töne stumm“: stumm, solange enabled() und active() (analog ODER EasyPal). Laut erst delayMs() nach dem
 *   letzten aktiven Zustand (der Empfangspuffer spielt nach), und nur, wenn dann keine Quelle mehr aktiv ist.
 * Regeln: Die Karte öffnet bei 'sync' (und wieder bei 'fac', 'segment' oder 'active' an, wenn sie in einer Lücke
 * schon zu war: drm-rx.js meldet .active nach 2 s ohne FAC als false, sucht aber erst nach 3,2 s neu) und schließt, wenn der Empfänger nicht mehr aktiv ist und keine Datei mehr
 * dekodiert wird. Nur ein vollständig dekodiertes Bild kommt in die Galerie, nie ein Teilbestand (Spec §6.4). */
(function (root) {
  'use strict';

  function createDrmView(deps) {
    const d = deps;
    let shown = false, active = false, decoding = 0, gen = 0, call = '', final = false, hinted = false;
    let seq = 0, waitSeq = 0;   // waitSeq > 0: Echo des reset mit dieser Nummer steht noch aus
    let synced = false;         // 'sync' gesehen, noch kein 'lost'/reset: nur dann öffnet reopen() die Karte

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

    // Empfang läuft weiter (FAC oder Segmente nach einer Lücke, in der 'active' kurz false war): Karte wieder öffnen
    function reopen() {
      if (!synced) return;
      active = true;
      if (!shown) setBusy(true);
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
      }, (e) => {
        if (g !== gen) return;
        if (e && e.tooBig) status('EasyPal-Bild zu groß (' + e.width + '×' + e.height + ')', true);
        else status('EasyPal-Bild nicht lesbar (' + name + ')', true);
      }).catch(() => null).then((rec) => {
        if (g !== gen) return null;
        decoding--;
        maybeClose();
        return rec;
      });
    }

    function onEvent(ev) {
      if (!ev || typeof ev.type !== 'string') return undefined;
      if (ev.type === 'reset') {
        if (ev.seq === waitSeq) waitSeq = 0;
        return undefined;
      }
      if (waitSeq) return undefined;   // noch aus dem Zustand vor dem reset
      switch (ev.type) {
        case 'sync':
          synced = true;
          active = true;
          final = false;
          call = '';             // neues Signal: Rufzeichen kommt mit dem FAC
          hinted = false;
          setBusy(true);
          d.setInfo({ profile: ev.profile || null, callsign: call, snrDb: ev.snrDb });
          d.setProgress(0, 0);
          status('EasyPal · ' + (call || '?') + ' · Signal gefunden', false);
          break;
        case 'fac':
          reopen();
          if (ev.callsign) call = String(ev.callsign);
          d.setInfo({ profile: ev.profile || null, callsign: call, snrDb: ev.snrDb });
          if (!hinted && shown) {
            hinted = true;
            if (typeof d.hint === 'function') d.hint(call);
          }
          break;
        case 'segment':
          reopen();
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
          synced = false;
          active = false;
          status('EasyPal: Signal verloren, suche …', true);   // bleibt stehen, auch wenn die Karte schließt
          maybeClose();
          break;
        case 'ignored':
          if (ev.reason === 'hybrid') status('EasyPal-Hybrid wird nicht unterstützt', true);
          else if (ev.reason === 'duplicate') status('EasyPal · ' + (call || '?') + ' · Bild schon empfangen', false);
          break;
        case 'active':
          if (ev.on) reopen();
          else { active = false; maybeClose(); }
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
      synced = false;
      call = '';
      hinted = false;
      if (shown) { setBusy(false); status('Warte auf Bild …', false); }
      final = false;
      waitSeq = ++seq;
      return waitSeq;
    }

    return {
      onEvent: onEvent, reset: reset,
      get active() { return active; },
      get busy() { return shown; },
    };
  }

  function createMuteGate(o) {
    const st = o.setTimeout || ((f, ms) => setTimeout(f, ms));
    const ct = o.clearTimeout || ((t) => clearTimeout(t));
    let timer = null;
    function want() { return !!o.enabled() && !!o.active(); }
    function update() {
      if (want()) {
        if (timer !== null) { ct(timer); timer = null; }
        o.mute(true);
      } else if (timer === null) {
        timer = st(() => { timer = null; if (!want()) o.mute(false); }, o.delayMs());
      }
    }
    return { update: update };
  }

  const api = { createDrmView: createDrmView, createMuteGate: createMuteGate };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_SSTV_DRM = api;
})(typeof window !== 'undefined' ? window : globalThis);

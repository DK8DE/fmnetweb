/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – EasyPal/HamDRM: Empfänger-Fassade (PCM 16 kHz -> Ereignisse).
 * Vorlage: eigener Ablauf; setzt drm-resample.js, drm-acquire.js, drm-track.js, drm-chanest.js, drm-frame.js und
 *   drm-mot-rx.js zusammen. QSSTV drmrx/demodulator.cpp nur als Spezifikation gelesen (Neusuche nach Sync-Verlust).
 *   Kein QSSTV-Code.
 * Kette: Int16 16 kHz -> Resampler 16->12 kHz -> analytisches Signal -> Acquirer -> (since(t0), danach roh)
 *   SymbolDemod -> ChannelEstimator -> FrameDecoder -> MotAssembler. Bei lost: Schätzer leeren (flush), Rahmenschicht
 *   zurücksetzen, rest() an einen neuen Acquirer. Die Segmente bleiben im MotAssembler (Schlüssel TID).
 *
 * DrmRx({onEvent, now = Date.now, iterations = 2, onPacket}):
 *   .push(pcm16k: Int16Array)   beliebige Brockengröße (1 Sample … 10 s und mehr). Intern wird an festen absoluten
 *                               Grenzen (alle BLOCK = 320 Samples ab dem ersten push bzw. reset) geschnitten, sodass
 *                               die Ereignisfolge nicht von der Brockengröße abhängt (Review Focus 4). Sehr kleine
 *                               Brocken (1 Sample) bleiben korrekt, kosten aber je push einen festen Aufwand
 *                               (Umtaster-, Hilbert- und Puffer-Aufrufe); ab etwa 20 ms je Brocken fällt er nicht ins Gewicht.
 *   .end()                      talker_stop: füllt PAD_S Sekunden Nullen nach, damit der Tracker das letzte Symbol und
 *                               der Schätzer die letzten y Symbole ausgibt, leert Schätzer und Rahmenschicht und meldet
 *                               'incomplete', wenn ein Teilbestand dieses Durchgangs offen ist: nur die TID, die seit
 *                               dem letzten end()/reset() als letzte ein neues Segment bekam, und nur, wenn sie in
 *                               diesem Durchgang nicht geliefert wurde. Ein älterer Teilbestand wird also nicht bei
 *                               jedem talker_stop erneut gemeldet, und nach einem gelieferten Bild auch nicht. Danach wird neu gesucht; die Segmente bleiben (eine Wiederholung derselben
 *                               Sendung kann sie ergänzen).
 *   .reset()                    TG-Wechsel: alles verwerfen, auch Segmente und die Liste gelieferter TIDs. Aus onEvent
 *                               heraus aufgerufen (also mitten in push/end) wird es aufgeschoben: Ab dem Aufruf gehen
 *                               keine Ereignisse mehr hinaus, zurückgesetzt wird an der nächsten 320er-Grenze, der Rest
 *                               des Brockens läuft danach schon im neuen Zustand; ein end() endet dann ohne 'incomplete'.
 *   .active                     synchron und ein gültiges FAC in den letzten ACTIVE_MS (für die Stummschaltung)
 *   now                         Uhr in ms. Die Zeit eines Ereignisses wird auf den Teilblock zurückgerechnet:
 *                               now() beim push minus Dauer der danach noch folgenden Samples des Brockens. Ein
 *                               10-s-Brocken (Hintergrund-Tab) bekommt so keine gleichen Zeitstempel für 10 s Signal;
 *                               das zählt für Duplikat-Pause (4 s) und Ablauf (3 min) im MotAssembler.
 *   iterations                  MSD-Iterationen (Spec §6.4: Voreinstellung 2)
 *   onPacket(ev)                nur Tests/Messungen: jedes 'packet' der Rahmenschicht vor der Paket-CRC
 * Ereignisse an onEvent:
 *   {type: 'sync', profile, snrDb}                 erstes gültiges FAC nach einer Akquisition
 *   {type: 'fac', profile, callsign, snrDb}        bei Änderung von Profil oder Rufzeichen, sonst höchstens alle FAC_MS
 *   {type: 'segment', tid, name, got, total, rs}   neues Segment oder Header
 *   {type: 'file', tid, name, ext, bytes, rs, callsign, profile}   profile: zuletzt angewandtes FAC-Profil
 *   {type: 'lost'}                                  Nachführung nach 'sync' verloren; es wird neu gesucht
 *   {type: 'incomplete', tid, name, got, total}    nur aus end()
 *   {type: 'ignored', reason, name}                 bsr / hybrid / duplicate
 * FAC-Wächter: Kommen nach dem Einrasten FAC_MISS Rahmen in Folge ohne gültiges FAC (falsches Einrasten auf Töne oder
 * ein Signal, das bei gleicher Leistung kein DRM mehr ist), wird wie bei lost neu gesucht. */
(function (root) {
  'use strict';

  const D = () => ({ T: root.FMNW_DRM_TABLES, RS: root.FMNW_DRM_RESAMPLE, A: root.FMNW_DRM_ACQ,
                     TR: root.FMNW_DRM_TRACK, CE: root.FMNW_DRM_CHANEST, F: root.FMNW_DRM_FRAME,
                     M: root.FMNW_DRM_MOT_RX });

  const RATE = 16000;
  const BLOCK = 320;             // interne Schnittgrenze (20 ms, wie die Netz-PCM)
  const PAD_S = 0.2;             // Nachlauf in end(): Filter (≈ 0,014 s) + Suchbereich und Länge eines Symbols (≤ 0,04 s)
  const ACTIVE_MS = 2000;        // .active: FAC gültig in den letzten 2 s
  const FAC_MS = 1200;           // 'fac' ohne Änderung höchstens so oft
  const FAC_MISS = 8;            // Rahmen ohne gültiges FAC in Folge, nach denen neu gesucht wird (3,2 s)

  function sameProfile(a, b) {
    return !!a && !!b && a.mode === b.mode && a.so === b.so && a.qam === b.qam && a.prot === b.prot && a.longIl === b.longIl;
  }

  function DrmRx(opts) {
    const o = opts || {};
    this._onEvent = typeof o.onEvent === 'function' ? o.onEvent : function () {};
    this._onPacket = typeof o.onPacket === 'function' ? o.onPacket : null;
    this._now = typeof o.now === 'function' ? o.now : () => Date.now();
    this.iterations = o.iterations == null ? 2 : Math.max(1, o.iterations | 0);
    this.reset();
  }

  DrmRx.prototype.reset = function () {
    if (this._busy) { this._resetPending = true; return; }
    this._doReset();
  };

  DrmRx.prototype._doReset = function () {
    const M = D();
    this._resetPending = false;
    this._passLast = null;       // TID mit dem jüngsten neuen Segment seit dem letzten end()/reset()
    this._passDone = new Set();  // in diesem Durchgang gelieferte TIDs
    this._clock = this._now();
    this._mot = new M.M.MotAssembler({ now: () => this._clock });
    this._rs = new M.RS.Resampler(RATE, 12000);
    this._an = new M.RS.Analytic();
    this._pos = 0;               // Samples (16 kHz) seit reset, für die Schnittgrenzen
    this._ending = false;
    this.diag = { acquisitions: 0, lost: 0, facfail: 0, packets: 0 };
    this._search();
  };

  // Zurück in die Suche: neuer Acquirer, keine Nachführung, Rahmenzustand verworfen (Segmente bleiben)
  DrmRx.prototype._search = function () {
    this._acq = new (D().A.Acquirer)({ maxPpm: 1000 });
    this._sd = null; this._ce = null; this._fd = null;
    this._synced = false;
    this._facMiss = 0;
    this._lastFacT = -Infinity;
    this._facEmitT = -Infinity;
    this._facLast = null;        // {profile, callsign} des letzten 'fac'-Ereignisses
    this._profile = null;        // zuletzt angewandtes Profil (FAC mit applied)
    this._callsign = null;
  };

  Object.defineProperty(DrmRx.prototype, 'active', {
    get: function () { return this._synced && this._now() - this._lastFacT <= ACTIVE_MS; },
  });

  // Nach einem aus onEvent angeforderten reset() geht nichts mehr hinaus, bis es ausgeführt ist
  DrmRx.prototype._emit = function (e) { if (!this._resetPending) this._onEvent(e); };

  DrmRx.prototype.push = function (pcm) {
    const n = pcm ? pcm.length : 0, t0 = this._now();
    let i = 0;
    this._busy = true;
    try {
      while (i < n) {
        const m = Math.min(BLOCK - this._pos % BLOCK, n - i), x = new Float32Array(m);
        for (let k = 0; k < m; k++) x[k] = pcm[i + k] / 32768;
        i += m; this._pos += m;
        this._clock = t0 - (n - i) * 1000 / RATE;
        this._feed(this._an.push(this._rs.push(x)));
        if (this._resetPending) this._doReset();
      }
    } finally { this._busy = false; }
    this._clock = t0;
    this._mot.expire();
  };

  DrmRx.prototype.end = function () {
    const t0 = this._now();
    this._busy = true; this._ending = true;
    try {
      this._clock = t0;
      let left = Math.round(PAD_S * RATE);
      while (left > 0) {
        const m = Math.min(BLOCK - this._pos % BLOCK, left);
        left -= m; this._pos += m;
        this._feed(this._an.push(this._rs.push(new Float32Array(m))));
      }
      if (this._sd) this._flush();
    } finally { this._busy = false; this._ending = false; }
    if (this._resetPending) { this._doReset(); return; }
    this._clock = t0;
    const inc = this._mot.incomplete();
    if (inc && inc.tid === this._passLast && !this._passDone.has(inc.tid)) {
      this._emit({ type: 'incomplete', tid: inc.tid, name: inc.name, got: inc.got, total: inc.total });
    }
    this._passLast = null; this._passDone.clear();
    this._search();
  };

  DrmRx.prototype._feed = function (c) {
    if (!c.length) return;
    if (!this._sd) {
      const r = this._acq.push(c);
      if (!r) return;
      this._lock(r);
      const first = this._acq.since(r.t0);
      this._acq = null;
      this._symbols(this._sd.push(first));
    } else this._symbols(this._sd.push(c));
    this._check();
  };

  DrmRx.prototype._lock = function (r) {
    const M = D(), map = M.T.buildCellMap(r.mode, r.so, Object.assign({}, M.T.TX_VARIANT, { eJump: r.eJump }));
    this._sd = new M.TR.SymbolDemod(r, map);
    this._ce = new M.CE.ChannelEstimator(map);
    this._fd = new M.F.FrameDecoder({ mode: r.mode, so: r.so, iterations: this.iterations });
    this._facMiss = 0;
    this.diag.acquisitions++;
  };

  // Verlust (Tracker) oder FAC-Wächter: leeren, melden, Rest an einen neuen Acquirer
  DrmRx.prototype._check = function () {
    const sd = this._sd;
    if (!sd || !(sd.lost || this._facMiss >= FAC_MISS)) return;
    this._flush();
    const rest = sd.rest(), was = this._synced;
    this._search();
    if (this._ending) return;
    this.diag.lost++;
    if (was) this._emit({ type: 'lost' });
    this._feed(rest);
  };

  DrmRx.prototype._flush = function () {
    if (this._ce) this._frames(this._ce.flush());
    if (this._fd) this._fd.reset();
  };

  DrmRx.prototype._symbols = function (syms) {
    const ce = this._ce;
    for (const s of syms) {
      const e = ce.push(s);
      if (e) this._frames([e]);
    }
  };

  DrmRx.prototype._frames = function (eqs) {
    const fd = this._fd;
    for (const e of eqs) for (const ev of fd.push(e)) this._frameEvent(ev);
  };

  DrmRx.prototype._frameEvent = function (ev) {
    if (ev.type === 'facfail') { this._facMiss++; this.diag.facfail++; return; }
    if (ev.type === 'fac') {
      this._facMiss = 0;
      this._lastFacT = this._clock;
      const snr = Math.round(ev.snrDb * 10) / 10;
      if (!this._synced) {
        this._synced = true;
        this._emit({ type: 'sync', profile: ev.profile, snrDb: snr });
      }
      if (ev.applied) { this._profile = ev.profile; this._callsign = ev.callsign; }
      const last = this._facLast;
      if (!last || !sameProfile(last.profile, ev.profile) || last.callsign !== ev.callsign ||
          this._clock - this._facEmitT >= FAC_MS) {
        this._facLast = { profile: ev.profile, callsign: ev.callsign };
        this._facEmitT = this._clock;
        this._emit({ type: 'fac', profile: ev.profile, callsign: ev.callsign, snrDb: snr });
      }
      return;
    }
    if (ev.type !== 'packet') return;
    this.diag.packets++;
    if (this._onPacket) this._onPacket(ev);
    for (const m of this._mot.pushPacket(ev.bytes, { callsign: this._callsign })) {
      if (m.type === 'segment') this._passLast = m.tid;
      if (m.type === 'file') this._passDone.add(m.tid);
      if (m.type === 'segment') this._emit({ type: 'segment', tid: m.tid, name: m.name, got: m.got, total: m.total, rs: m.rs });
      else if (m.type === 'file') {
        this._emit({ type: 'file', tid: m.tid, name: m.name, ext: m.ext, bytes: m.bytes, rs: m.rs, callsign: m.callsign,
                     profile: this._profile });
      } else if (m.type === 'ignored') this._emit({ type: 'ignored', reason: m.reason, name: m.name });
    }
  };

  const api = { DrmRx: DrmRx, BLOCK: BLOCK, PAD_S: PAD_S, FAC_MISS: FAC_MISS };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_DRM_RX = api;
})(typeof window !== 'undefined' ? window : globalThis);

/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – EasyPal/HamDRM: Paket- und MOT-Schicht der Empfangsseite (DRM-Datenpakete, MSC-Datengruppen,
 * MOT-Header, Segmente je Transport-ID, Vervollständigung mit und ohne Reed-Solomon).
 * Vorlage: QSSTV drmrx/sourcedecoder.cpp (ON4QZ, GPL-2-or-later), portiert; Aufbau nach ETSI EN 300 401 / EN 301 234.
 * Kette: FrameDecoder 'packet' (drm-frame.js) -> MotAssembler.pushPacket(bytes, {callsign}) -> MotEvent[].
 *
 * MotAssembler({now: () => ms}):
 *   .pushPacket(bytes, info?) -> MotEvent[]   bytes: ein DRM-Datenpaket (frameBytes lang, mit CRC-16);
 *                                             info.callsign: Rufzeichen aus dem letzten FAC mit applied = true
 *   .incomplete() -> {tid, name, got, total, rs, callsign} | null   (zuletzt aktiver Teilbestand; ruft expire())
 *   .expire()   verwirft Teilbestände, deren letztes neues Segment (oder erster Header) mehr als 180 s zurückliegt
 *               (läuft auch in pushPacket und incomplete)
 *   .reset()    verwirft alles, auch die Liste gelieferter TIDs (TG-Wechsel)
 * MotEvent:
 *   {type: 'segment', tid, name: string|null, got, total: number|null, rs: 0..4|null, callsign}  (neues Segment/Header)
 *   {type: 'file', tid, name, ext, bytes, rs, callsign}   name ohne .rsN (mit RS die Endung aus dem RS-Präfix)
 *   {type: 'ignored', reason: 'bsr'|'hybrid'|'duplicate', name}   je TID einmal pro Durchgang
 * Ein Durchgang endet, wenn 4 s lang kein Paket der TID kam; eine Wiederholung derselben Sendung meldet danach einmal
 * 'duplicate'. Nie wird eine unvollständige oder verfälschte Datei als 'file' gemeldet: ohne RS nur mit Header, allen
 * Segmenten und passender BodySize, mit RS nur nach erfolgreicher Dekodierung (Präfix bep geprüft). */
(function (root) {
  'use strict';

  const D = () => ({ C: root.FMNW_DRM_CRC, R: root.FMNW_DRM_RSC });

  const EXPIRE_MS = 180000;     // Spec §6.4: 3 Minuten ohne Segment derselben TID
  const PASS_GAP_MS = 4000;     // Pause, nach der Pakete einer TID als neuer Durchgang gelten (10 Rahmen)
  const RS_PCT = 63;            // sourcedecoder.cpp:491-503
  const MAX_SETS = 16;          // gleichzeitige Teilbestände
  const MAX_DONE = 64;          // gemerkte gelieferte bzw. ignorierte TIDs
  const MAX_HOLD = 8;           // Pakete je Datengruppe (HamDRM: immer 1)
  const MAX_BODY = 2 * 1024 * 1024;   // Plausibilitätsgrenze BodySize (Byte)
  const MAX_SEG = 4096;         // Plausibilitätsgrenze Segmentnummer
  const NN = 255;

  function rsLevel(name) {
    const m = /\.rs([1-4])$/i.exec(name || '');
    return m ? +m[1] : 0;
  }

  // INTEROP: MOT-HYBRID – Hybrid-Erkennung am Namenspräfix wie QSSTV (sourcedecoder.cpp saveImage: „de_“ oder „.de“);
  // eine normale Datei mit diesem Präfix würde verworfen, und ob EasyPal weitere Kennungen nutzt, ist nur gegen
  // Fremdsoftware prüfbar
  function isHybrid(name) { return /^(de_|\.de)/.test(name || ''); }

  // MSC-Datengruppe (Ref. §2.3, sourcedecoder.cpp setupDataPacket). Datengruppen-CRC über die ganze Gruppe, auch über
  // eine Nullfüllung hinter SegmentSize (MOT-PPI: aufgefüllte Gruppen ohne PPI); Nutzdaten = die ersten SegmentSize Byte.
  function parseDataGroup(dg) {
    const n = dg.length;
    if (n < 4) return null;
    const h = dg[0], type = h & 15;
    let end = n;
    if (h & 0x40) {
      const c = D().C.crc16(dg.subarray(0, n - 2));
      if (dg[n - 2] !== (c >> 8) || dg[n - 1] !== (c & 0xFF)) return null;
      end = n - 2;
    }
    let p = 2;
    if (h & 0x80) p += 2;
    let segNo = 0, last = false;
    if (h & 0x20) {
      if (p + 2 > end) return null;
      last = (dg[p] & 0x80) !== 0;
      segNo = ((dg[p] & 0x7F) << 8) | dg[p + 1];
      p += 2;
    }
    let tid = -1;
    if (h & 0x10) {
      if (p + 1 > end) return null;
      const ua = dg[p], li = ua & 15;
      if ((ua & 0x10) && li >= 2 && p + 3 <= end) tid = (dg[p + 1] << 8) | dg[p + 2];
      p += 1 + li;
    }
    if (p + 2 > end) return null;
    const segSize = ((dg[p] & 31) << 8) | dg[p + 1];
    p += 2;
    if (p + segSize > end || segSize === 0) return null;
    if (tid < 0 || (type !== 3 && type !== 4)) return null;
    return { type: type, tid: tid, segNo: segNo, last: last, segSize: segSize, payload: dg.slice(p, p + segSize) };
  }

  // MOT-Header (Ref. §2.4): BodySize, HeaderSize, ContentType/SubType, ContentName (Parameter 12, ETSI EN 301 234:
  // nach dem PLI/ID-Byte bei PLI 3 ein Byte Ext/Länge (7 Bit) bzw. zwei Byte (15 Bit), dann Zeichensatzbyte und Name).
  function parseHeader(b) {
    if (b.length < 7) return null;
    const bodySize = b[0] * 1048576 + (b[1] << 12) + (b[2] << 4) + (b[3] >> 4);
    const hs = ((b[3] & 15) << 9) | (b[4] << 1) | (b[5] >> 7);
    const end = Math.min(b.length, hs >= 7 ? hs : b.length);
    let p = 7, name = null;
    while (p < end) {
      const pli = b[p] >> 6, id = b[p] & 63;
      if (pli === 0) p += 1;
      else if (pli === 1) p += 2;
      else if (pli === 2) p += 5;
      else {
        if (p + 1 >= end) break;
        let dl;
        if (b[p + 1] & 0x80) { if (p + 2 >= end) break; dl = ((b[p + 1] & 0x7F) << 8) | b[p + 2]; p += 3; }
        else { dl = b[p + 1] & 0x7F; p += 2; }
        if (p + dl > end) break;
        if (id === 12 && dl >= 2) {
          let s = '';
          for (let i = p + 1; i < p + dl && b[i] !== 0; i++) s += String.fromCharCode(b[i]);
          name = s;
        }
        p += dl;
      }
    }
    return { bodySize: bodySize, headerSize: hs, contentType: (b[5] >> 1) & 63,
             subType: ((b[5] & 1) << 8) | b[6], name: name };
  }

  function newSet(tid, t, callsign, hdr) {
    return { tid: tid, seen: t, callsign: callsign || null, hdr: hdr || null, segs: new Map(),
             segSize: 0, total: null, lastSize: 0, maxIdx: -1 };
  }

  function MotAssembler(opts) {
    const o = opts || {};
    this._now = typeof o.now === 'function' ? o.now : () => Date.now();
    this.reset();
  }

  MotAssembler.prototype.reset = function () {
    this._sets = new Map();     // tid -> Teilbestand
    this._done = new Map();     // tid -> {name, motName, bodySize, seen}  geliefert
    this._ign = new Map();      // tid -> {reason, name, seen}    bsr / hybrid
    this._hold = null;          // Paketschicht: Teile einer Datengruppe über mehrere Pakete
    this._cont = -1;
  };

  MotAssembler.prototype.expire = function () {
    const t = this._now();
    for (const [tid, s] of this._sets) if (t - s.seen > EXPIRE_MS) this._sets.delete(tid);
  };

  // Ruft expire() selbst auf, damit ein abgelaufener Teilbestand nie mehr angezeigt wird (kein Timer nötig).
  MotAssembler.prototype.incomplete = function () {
    this.expire();
    let best = null;
    for (const s of this._sets.values()) if (!best || s.seen >= best.seen) best = s;
    if (!best) return null;
    return { tid: best.tid, name: best.hdr ? best.hdr.name : null, got: best.segs.size, total: best.total,
             rs: best.hdr ? rsLevel(best.hdr.name) : null, callsign: best.callsign };
  };

  // DRM-Datenpaket (Ref. §2.2, sourcedecoder.cpp:72-168): CRC über das ganze Paket, PPI-Längenbyte, Continuity mod 8
  // innerhalb einer Datengruppe über mehrere Pakete (First/Last). Pakete mit Fehler werden still verworfen.
  MotAssembler.prototype.pushPacket = function (bytes, info) {
    const ev = [];
    this.expire();
    const n = bytes ? bytes.length : 0;
    if (n < 4) return ev;
    const c = D().C.crc16(bytes.subarray(0, n - 2));
    if (bytes[n - 2] !== (c >> 8) || bytes[n - 1] !== (c & 0xFF)) { this._hold = null; return ev; }
    const h = bytes[0], first = (h & 0x80) !== 0, last = (h & 0x40) !== 0, cont = h & 7;
    let chunk;
    if (h & 0x08) {
      const len = bytes[1];
      if (2 + len > n - 2) { this._hold = null; return ev; }
      chunk = bytes.subarray(2, 2 + len);
    } else chunk = bytes.subarray(1, n - 2);
    if (first) { this._hold = [chunk]; this._cont = cont; }
    else {
      if (!this._hold || cont !== ((this._cont + 1) & 7) || this._hold.length >= MAX_HOLD) { this._hold = null; return ev; }
      this._cont = cont;
      this._hold.push(chunk);
    }
    if (!last) return ev;
    const parts = this._hold;
    this._hold = null;
    let dg = parts[0];
    if (parts.length > 1) {
      let m = 0;
      for (const x of parts) m += x.length;
      dg = new Uint8Array(m);
      let k = 0;
      for (const x of parts) { dg.set(x, k); k += x.length; }
    }
    const g = parseDataGroup(dg);
    if (g) this._group(g, info, ev);
    return ev;
  };

  // Einmal je Durchgang melden (erster Kontakt oder nach PASS_GAP_MS Pause)
  function once(entry, t, ev, e) {
    if (entry.seen === null || t - entry.seen > PASS_GAP_MS) ev.push(e);
    entry.seen = t;
  }

  MotAssembler.prototype._ignore = function (tid, reason, name, ev) {
    const t = this._now();
    this._sets.delete(tid);
    let e = this._ign.get(tid);
    if (!e) { e = { reason: reason, name: name, seen: null }; this._ign.set(tid, e); trim(this._ign); }
    once(e, t, ev, { type: 'ignored', reason: e.reason, name: e.name });
  };

  function trim(map) {
    while (map.size > MAX_DONE) map.delete(map.keys().next().value);
  }

  MotAssembler.prototype._group = function (g, info, ev) {
    const t = this._now(), tid = g.tid;
    const hdr = g.type === 3 ? parseHeader(g.payload) : null;
    if (g.type === 3 && (!hdr || hdr.bodySize > MAX_BODY)) return;
    if (g.type === 4 && g.segNo >= MAX_SEG) return;
    // bsr.bin (TID 0…2 in QSSTV) und Hybrid-Zugangsdaten (de_…) nur erkennen, nicht verarbeiten (Ref. §2.8–2.9)
    if (tid <= 2) { this._ignore(tid, 'bsr', 'bsr.bin', ev); return; }
    if (hdr && hdr.name === 'bsr.bin') { this._ignore(tid, 'bsr', hdr.name, ev); return; }
    if (hdr && isHybrid(hdr.name)) { this._ignore(tid, 'hybrid', hdr.name, ev); return; }
    // Ein normaler Header gibt eine früher ignorierte TID wieder frei (anderer Name, gleiche TID)
    if (hdr && hdr.name) this._ign.delete(tid);
    const ig = this._ign.get(tid);
    if (ig) { once(ig, t, ev, { type: 'ignored', reason: ig.reason, name: ig.name }); return; }
    // Schon geliefert: Wiederholung (Karussell, zweite Sendung, FIX) ergibt höchstens ein 'duplicate' je Durchgang.
    // Ein Header mit anderem Namen oder anderer Größe unter derselben TID ist eine andere Datei (Hash-Kollision).
    const done = this._done.get(tid);
    if (done) {
      if (hdr && (hdr.name !== done.motName || hdr.bodySize !== done.bodySize)) this._done.delete(tid);
      else { once(done, t, ev, { type: 'ignored', reason: 'duplicate', name: done.name }); return; }
    }
    const cs = info && info.callsign ? info.callsign : null;
    let s = this._sets.get(tid);
    if (!s) {
      s = newSet(tid, t, cs);
      this._sets.set(tid, s);
      if (this._sets.size > MAX_SETS) {
        let old = null;
        for (const x of this._sets.values()) if (!old || x.seen < old.seen) old = x;
        this._sets.delete(old.tid);
      }
    }
    if (cs) s.callsign = cs;
    let changed = false;
    if (hdr) {
      if (s.hdr && (s.hdr.bodySize !== hdr.bodySize || s.hdr.name !== hdr.name)) s = this._restart(s, null);
      if (!s.hdr) {
        // Vorhandene Segmente müssen zur BodySize passen, sonst gehören sie zu einer anderen Datei
        if (!fitsHeader(s, hdr)) s = this._restart(s, null);
        s.hdr = hdr;
        changed = true;
      }
    } else {
      // Review Focus 2: abweichende Segmentierung derselben TID (anderes Profil, FIX einer anderen Station) beginnt den
      // Teilbestand neu; der Header bleibt, wenn nur die Segmente einander widersprechen.
      const k = conflict(s, g);
      if (k) s = this._restart(s, k === 'hdr' ? null : s.hdr);
      if (!s.segs.has(g.segNo)) {
        s.segs.set(g.segNo, g.payload);
        if (g.segNo > s.maxIdx) s.maxIdx = g.segNo;
        if (g.last) { s.total = g.segNo + 1; s.lastSize = g.segSize; if (s.total === 1) s.segSize = g.segSize; }
        else s.segSize = g.segSize;
        changed = true;
      }
    }
    if (!changed) return;
    s.seen = t;   // Spec §6.4: Ablauf zählt ab dem letzten NEUEN Segment (bzw. erstem Header), nicht ab Wiederholungen
    ev.push({ type: 'segment', tid: tid, name: s.hdr ? s.hdr.name : null, got: s.segs.size, total: s.total,
              rs: s.hdr ? rsLevel(s.hdr.name) : null, callsign: s.callsign });
    this._complete(s, ev);
  };

  MotAssembler.prototype._restart = function (s, hdr) {
    const ns = newSet(s.tid, s.seen, s.callsign, hdr);
    this._sets.set(s.tid, ns);
    return ns;
  };

  // Passen die schon gesammelten Segmente zu einem (neuen) Header?
  function fitsHeader(s, hdr) {
    const bs = hdr.bodySize;
    if (s.segs.size === 0) return true;
    if (s.total !== null && s.segSize && (s.total - 1) * s.segSize + s.lastSize !== bs) return false;
    if (s.segSize && s.total === null && (s.maxIdx + 1) * s.segSize >= bs) return false;
    if (s.total !== null && !s.segSize && s.lastSize > bs) return false;
    return true;
  }

  // Widerspruch eines Body-Segments zum Teilbestand: 'hdr' (zur BodySize), 'seg' (zu anderen Segmenten) oder ''.
  function conflict(s, g) {
    if (s.segs.size === 0 && !s.hdr) return '';
    const bs = s.hdr ? s.hdr.bodySize : -1;
    if (g.last) {
      if (s.total !== null && g.segNo + 1 !== s.total) return 'seg';
      if (s.total === null && s.maxIdx >= g.segNo) return 'seg';
      if (s.segSize && s.total !== 1 && g.segSize > s.segSize) return 'seg';
      if (s.segSize && s.total !== 1 && bs >= 0 && g.segNo * s.segSize + g.segSize !== bs) return 'seg';
      if (!s.segSize && bs >= 0 && g.segNo === 0 && g.segSize !== bs) return 'hdr';
    } else {
      if (s.segSize && s.total !== 1 && g.segSize !== s.segSize) return 'seg';
      if (s.total !== null && g.segNo >= s.total - 1) return 'seg';
      if (s.total !== null && s.lastSize > g.segSize) return 'seg';
      if (s.total !== null && bs >= 0 && (s.total - 1) * g.segSize + s.lastSize !== bs) return 'seg';
      if (bs >= 0 && (g.segNo + 1) * g.segSize >= bs) return 'hdr';
    }
    return '';
  }

  MotAssembler.prototype._complete = function (s, ev) {
    if (!s.hdr || s.hdr.name === null || s.total === null) return;
    const name = s.hdr.name, rs = rsLevel(name), bs = s.hdr.bodySize, total = s.total, got = s.segs.size;
    const seg = s.segSize || s.lastSize;
    if (!seg || (total - 1) * seg + s.lastSize !== bs) return;
    if (!rs) {
      if (got < total) return;
      const out = new Uint8Array(bs);
      for (let i = 0; i < total; i++) out.set(s.segs.get(i), i * seg);
      const m = /\.([^./]+)$/.exec(name);
      this._deliver(s, { type: 'file', tid: s.tid, name: name, ext: m ? m[1] : '', bytes: out, rs: 0,
                         callsign: s.callsign }, ev);
      return;
    }
    // INTEROP: MOT-RS63 – wie QSSTV (sourcedecoder.cpp:459-503) erst ab Header, letztem Segment und ≥ 63 % der Segmente
    // dekodieren, fehlende Segmente als Nullen mit Erasure-Liste (Segmentindizes); ob EasyPal früher/später dekodiert oder
    // Segmente anders löscht, ist nur gegen Fremdsoftware prüfbar
    if (got * 100 < RS_PCT * total) return;
    const R = D().R, k = R.RS_K[rs], body = new Uint8Array(bs), missing = [];
    for (let i = 0; i < total; i++) {
      const x = s.segs.get(i);
      if (x) body.set(x, i * seg); else missing.push(i);
    }
    // Vorprüfung: Erasures je Codewort (Byte p gehört zu Codewort p mod bep); mehr als 255 − k kann rsDecodeFile nicht
    const bep = Math.ceil(bs / NN), cnt = new Uint16Array(bep);
    for (const i of missing) {
      const e = Math.min((i + 1) * seg, bs);
      for (let p = i * seg; p < e; p++) if (++cnt[p % bep] > NN - k) return;
    }
    const res = R.rsDecodeFile(body, rs, { segSize: seg, missing: missing });
    if (!res || !res.ok) return;
    let nm = name.replace(/\.rs[1-4]$/i, '');
    const ext = res.ext || '';
    if (ext && !nm.toLowerCase().endsWith('.' + ext.toLowerCase())) nm += '.' + ext;
    this._deliver(s, { type: 'file', tid: s.tid, name: nm, ext: ext, bytes: res.bytes, rs: rs, callsign: s.callsign }, ev);
  };

  MotAssembler.prototype._deliver = function (s, e, ev) {
    this._sets.delete(s.tid);
    this._done.set(s.tid, { name: e.name, motName: s.hdr.name, bodySize: s.hdr.bodySize, seen: this._now() });
    trim(this._done);
    ev.push(e);
  };

  const api = { MotAssembler: MotAssembler, parseDataGroup: parseDataGroup, parseHeader: parseHeader,
                rsLevel: rsLevel, EXPIRE_MS: EXPIRE_MS, RS_PCT: RS_PCT };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_DRM_MOT_RX = api;
})(typeof window !== 'undefined' ? window : globalThis);

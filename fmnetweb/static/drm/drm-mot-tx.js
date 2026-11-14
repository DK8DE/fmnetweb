/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – EasyPal/HamDRM: Paket- und MOT-Schicht der Sendeseite (MOT-Header, MSC-Datengruppen,
 * DRM-Datenpakete, Karussell).
 * Vorlage: QSSTV drmtx/common/datadecoding/DataDecoder.cpp, DABMOT.cpp und MOTSlideShow.cpp (Dream, TU Darmstadt,
 *   V. Fischer; ON4QZ; GPL-2-or-later), nach JavaScript portiert; Aufbau nach ETSI EN 300 401 / EN 301 234. */
(function (root) {
  'use strict';

  const CRC = () => root.FMNW_DRM_CRC;

  const OVERHEAD = 14;          // Datengruppe 11 + Paket 3 Byte
  const MAXNAME = 80;           // Zeichen im ContentName
  const RUN_IN = 24, RUN_OUT = 10, SPACING = 50, EXTRA = 5;

  // Transport-ID („special hamcode“, DABMOT.cpp): Hash über den Dateinamen.
  // INTEROP: MOT-TID – Hash (xor ^= c; add = (add + c) & 0xFF; add ^= k, TID = 256·add + xor; bei TID ≤ 2 wird die
  // Namenslänge addiert); gleicher Name gibt gleiche TID, deshalb steht ein UTC-Zeitstempel im Dateinamen. Ob der
  // 8-Bit-Überlauf von add so wie in QSSTV/EasyPal läuft, ist nur gegen Fremdsoftware prüfbar
  function transportId(name) {
    let x = 0, add = 0;
    for (let k = 0; k < name.length; k++) {
      const c = name.charCodeAt(k) & 0xFF;
      x ^= c;
      add = (add + c) & 0xFF;
      add ^= k;
    }
    let tid = 256 * add + x;
    if (tid <= 2) tid += name.length;
    return tid;
  }

  // MOT-Header (Ref. §2.4): Kern 7 Byte, dann TriggerTime, VersionNumber, ContentName.
  // INTEROP: MOT-HEADER – Bitbelegung des Header-Kerns (BodySize 28, HeaderSize 13, ContentType 6 = 2,
  // SubType 9 = 1) und der drei Parameter (PLI/ID, ContentName mit Zeichensatzbyte 0) nur gegen Fremdsoftware prüfbar
  function motHeader(bodySize, name) {
    const nm = String(name).slice(0, MAXNAME);
    const hs = 7 + 5 + 2 + 3 + nm.length;
    const h = new Uint8Array(hs);
    const bs = bodySize >>> 0;
    h[0] = (bs >>> 20) & 0xFF;
    h[1] = (bs >>> 12) & 0xFF;
    h[2] = (bs >>> 4) & 0xFF;
    h[3] = ((bs & 15) << 4) | ((hs >> 9) & 15);
    h[4] = (hs >> 1) & 0xFF;
    h[5] = ((hs & 1) << 7) | (2 << 1) | 0;          // ContentType 2 (Bild), SubType-Bit 8 = 0
    h[6] = 1;                                        // ContentSubType 1 (jpg, jp2, rsN)
    h[7] = (2 << 6) | 5;                             // TriggerTime: PLI 2, ID 5, 4 Byte 0
    h[12] = (1 << 6) | 6;                            // VersionNumber: PLI 1, ID 6, 1 Byte 0
    h[14] = (3 << 6) | 12;                           // ContentName: PLI 3, ID 12
    h[15] = 1 + nm.length;                           // Ext 0, Länge 7 Bit (Zeichensatzbyte + Name)
    h[16] = 0;                                       // Zeichensatz 0
    for (let i = 0; i < nm.length; i++) h[17 + i] = nm.charCodeAt(i) & 0x7F;
    return h;
  }

  // MSC-Datengruppe mit einem Segment (Ref. §2.3); Overhead 11 Byte inklusive CRC-16.
  // INTEROP: MOT-SEGMENT – Feldfolge der Datengruppe (Flags 0/1/1/1, Typ 3|4, Continuity je Typ mod 16, Last und
  // Segmentnummer, TransportID-Feld, Segmentkopf mit Größe) und CRC-Byteordnung nur gegen Fremdsoftware prüfbar
  function dataGroup(o) {
    const pl = o.payload, n = pl.length, m = Math.max(n, o.padTo || 0);   // m: mit Nullen gefüllte Nutzlänge
    const dg = new Uint8Array(11 + m);
    dg[0] = 0x70 | (o.type & 15);
    dg[1] = (o.cont & 15) << 4;
    dg[2] = ((o.last ? 1 : 0) << 7) | ((o.segNo >> 8) & 0x7F);
    dg[3] = o.segNo & 0xFF;
    dg[4] = 0x12;                                    // TransportID-Flag 1, Längenindikator 2
    dg[5] = (o.tid >> 8) & 0xFF;
    dg[6] = o.tid & 0xFF;
    dg[7] = (n >> 8) & 31;                           // Wiederholungszähler 0, Segmentgröße 13 Bit
    dg[8] = n & 0xFF;
    dg.set(pl, 9);
    const c = CRC().crc16(dg.subarray(0, 9 + m));
    dg[9 + m] = c >> 8;
    dg[10 + m] = c & 0xFF;
    return dg;
  }

  // DRM-Datenpaket (Ref. §2.2): genau frameBytes lang. Kürzere Datengruppen mit PPI = 1, Längenbyte und Nullen.
  // INTEROP: MOT-PPI – QSSTV (DataDecoder.cpp:98-111, sourcedecoder.cpp:133-137) schreibt bei PPI = 1 die Zahl der
  // Nutzbytes in EIN Byte (iRemainSize / 8, 8 Bit) und füllt den Rest; es füllt das letzte Segment nicht auf. Bei Paketen über 258
  // Byte (A/2,5/64-QAM: 261 bzw. 313 Byte je Rahmen) läuft dieses Längenbyte bei Datengruppen ab 256 Byte über, und
  // QSSTV selbst erzeugt dort ein unlesbares Paket. Wir verwenden PPI nur bis 255 Byte; längere kurze Segmente füllen wir
  // in der Datengruppe mit Nullen auf volle Größe auf (Segmentgrößenfeld und CRC bleiben gültig, siehe dataGroup padTo).
  function packet(dg, frameBytes, cont) {
    const out = new Uint8Array(frameBytes), cap = frameBytes - 3;
    if (dg.length > cap) throw new RangeError('Datengruppe passt nicht in ein Paket');
    const ppi = dg.length < cap;
    if (ppi && dg.length > 255) throw new RangeError('PPI-Längenbyte läuft über (' + dg.length + ' > 255)');
    out[0] = 0xC0 | (ppi ? 8 : 0) | (cont & 7);      // First 1, Last 1, ID 0
    if (ppi) { out[1] = dg.length; out.set(dg, 2); } else out.set(dg, 1);
    const c = CRC().crc16(out.subarray(0, frameBytes - 2));
    out[frameBytes - 2] = c >> 8;
    out[frameBytes - 1] = c & 0xFF;
    return out;
  }

  // Sendereihenfolge (Ref. §2.5). Einträge {kind: 'H'} (Header) und {kind: 'S', seg} (Segment, auch das letzte).
  // INTEROP: MOT-CAROUSEL – Run-in 24, Header und letztes Segment vor jedem 50. Segment, Run-out 10 und 5
  // Zusatzrahmen im Wechsel Header / letztes Segment (offene Frage 7): Zählweise (Header-Rahmen zählen nicht
  // mit, das letzte Segment zählt als Segment) und Inhalt der Zusatzrahmen nur gegen Fremdsoftware prüfbar
  function carousel(nSeg) {
    const out = [], last = nSeg - 1;
    const run = function (count) {
      let s = 0;
      while (s < count) {
        out.push({ kind: 'H' });
        out.push({ kind: 'S', seg: last }); s++;
        for (let i = 0; i < nSeg && s < count; i++) { out.push({ kind: 'S', seg: i }); s++; }
      }
    };
    run(RUN_IN);
    for (let i = 0; i < nSeg; i++) {
      if (i % SPACING === 0) { out.push({ kind: 'H' }); out.push({ kind: 'S', seg: last }); }
      out.push({ kind: 'S', seg: i });
    }
    run(RUN_OUT);
    for (let i = 0; i < EXTRA; i++) out.push(i % 2 === 0 ? { kind: 'H' } : { kind: 'S', seg: last });
    return out;
  }

  function segmentSize(frameBytes) { return frameBytes - OVERHEAD; }
  function segmentCount(bodyLen, frameBytes) { return Math.max(1, Math.ceil(bodyLen / segmentSize(frameBytes))); }

  // Alle Pakete einer Aussendung in Sendereihenfolge (je Rahmen eins).
  function buildPackets(body, name, profile) {
    const fb = root.FMNW_DRM_TABLES.frameBytes(profile), seg = segmentSize(fb);
    if (seg < 20) throw new RangeError('Profil zu klein für den MOT-Header');
    // Zu lange Namen am Basisnamen kürzen, das Suffix .rsN bleibt (der Empfänger liest daran die RS-Stufe)
    const full = String(name), lim = Math.min(MAXNAME, seg - 17), sm = /\.rs[1-4]$/.exec(full);
    const nm = full.length <= lim ? full : sm ? full.slice(0, lim - sm[0].length) + sm[0] : full.slice(0, lim);
    const tid = transportId(nm), header = motHeader(body.length, nm);
    const n = segmentCount(body.length, fb), list = carousel(n);
    const out = [], cap = fb - 3;
    // Datengruppen, die mit PPI nicht darstellbar wären (Längenbyte > 255), auf volle Paketgröße auffüllen
    const padTo = (len) => (len > 255 && len < cap ? cap - 11 : 0);
    let pc = 0, contH = 0, contB = 0;
    for (const e of list) {
      let dg;
      if (e.kind === 'H') {
        dg = dataGroup({ type: 3, cont: contH++, segNo: 0, last: true, tid: tid, payload: header,
                         padTo: padTo(11 + header.length) });
      } else {
        const pl = body.subarray(e.seg * seg, (e.seg + 1) * seg);
        dg = dataGroup({ type: 4, cont: contB++, segNo: e.seg, last: e.seg === n - 1, tid: tid, payload: pl,
                         padTo: padTo(11 + pl.length) });
      }
      out.push(packet(dg, fb, pc++));
    }
    return out;
  }

  const api = { transportId: transportId, motHeader: motHeader, dataGroup: dataGroup, packet: packet,
                carousel: carousel, buildPackets: buildPackets, segmentSize: segmentSize,
                segmentCount: segmentCount, OVERHEAD: OVERHEAD };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_DRM_MOTTX = api;
})(typeof window !== 'undefined' ? window : globalThis);

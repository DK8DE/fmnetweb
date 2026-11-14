/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – EasyPal/HamDRM: Bildformate des Empfangs (Erkennung, JP2-Boxen, Decoder, JPEG-Auffüllung).
 * Vorlage: eigene Box-Auswertung nach ISO/IEC 15444-1 Anhang I; Decoder @cornerstonejs/codec-openjpeg 1.3.6
 *   (OpenJPEG, eingecheckt unter static/vendor/openjpeg/, wird erst beim ersten JP2/J2K-Bild geladen). */
(function (root) {
  'use strict';

  // Erkennung an den ersten Bytes
  function sniff(b) {
    if (!b || b.length < 2) return null;
    if (b.length >= 3 && b[0] === 0xFF && b[1] === 0xD8 && b[2] === 0xFF) return 'jpeg';
    if (b.length >= 8 && b[0] === 0 && b[1] === 0 && b[2] === 0 && b[3] === 0x0C &&
        b[4] === 0x6A && b[5] === 0x50 && b[6] === 0x20 && b[7] === 0x20) return 'jp2';
    if (b.length >= 4 && b[0] === 0xFF && b[1] === 0x4F && b[2] === 0xFF && b[3] === 0x51) return 'j2k';
    if (b.length >= 4 && b[0] === 0x89 && b[1] === 0x50 && b[2] === 0x4E && b[3] === 0x47) return 'png';
    if (b.length >= 4 && b[0] === 0x47 && b[1] === 0x49 && b[2] === 0x46 && b[3] === 0x38) return 'gif';
    if (b[0] === 0x42 && b[1] === 0x4D) return 'bmp';
    return null;
  }

  // Nutzlast der jp2c-Box. LBox = 1: 64-Bit-Länge in XLBox; LBox = 0: Box reicht bis zum Dateiende.
  // Eine Box, die über das Dateiende hinausreicht, heißt abgeschnitten und wird abgelehnt.
  // INTEROP: IMG-JP2 – ob EasyPal und die FM-Funknetz-App JP2 mit Boxen (ftyp/jp2h/jp2c) oder nackte J2K-Codestreams senden, ist nur gegen Fremdsoftware prüfbar
  function jp2Codestream(b) {
    let p = 0;
    while (p + 8 <= b.length) {
      let len = ((b[p] << 24) | (b[p + 1] << 16) | (b[p + 2] << 8) | b[p + 3]) >>> 0;
      const type = String.fromCharCode(b[p + 4], b[p + 5], b[p + 6], b[p + 7]);
      let hdr = 8;
      if (len === 1) {
        if (p + 16 > b.length) break;
        const hi = ((b[p + 8] << 24) | (b[p + 9] << 16) | (b[p + 10] << 8) | b[p + 11]) >>> 0;
        const lo = ((b[p + 12] << 24) | (b[p + 13] << 16) | (b[p + 14] << 8) | b[p + 15]) >>> 0;
        len = hi * 4294967296 + lo; hdr = 16;
      } else if (len === 0) len = b.length - p;
      if (len < hdr) throw new Error('JP2: ungültige Boxlänge');
      if (type === 'jp2c') {
        if (p + len > b.length) throw new Error('JP2: Bild abgeschnitten');
        return b.subarray(p + hdr, p + len);
      }
      p += len;
    }
    throw new Error('JP2: keine Bilddaten (jp2c) gefunden');
  }

  // Index nach dem letzten FF D9, sonst -1
  function lastMarkerEnd(b) {
    for (let i = b.length - 2; i >= 0; i--) if (b[i] === 0xFF && b[i + 1] === 0xD9) return i + 2;
    return -1;
  }

  // Der Sender füllt mit Nullen hinter dem EOI auf (rsSafeSize). Alles hinter dem letzten FF D9 entfällt;
  // ohne EOI bleibt die Datei unverändert (der Aufrufer lehnt sie als abgeschnitten ab).
  function stripJpegPadding(b) {
    const e = lastMarkerEnd(b);
    return e < 0 ? b : b.subarray(0, e);
  }

  // --- OpenJPEG laden (einmal) ---------------------------------------------------------------------------
  let opjPromise = null;
  function noop() {}
  const quiet = { print: noop, printErr: noop };   // OpenJPEG meldet [INFO]/[WARNING] sonst auf die Konsole (in Node: stdout)

  function loadOpenJpeg(baseUrl) {
    if (opjPromise) return opjPromise;
    const base = baseUrl || '/static/vendor/openjpeg/';
    let p;
    if (typeof process !== 'undefined' && process.versions && process.versions.node && typeof require === 'function') {
      p = Promise.resolve().then(function () {
        const path = require('path');
        return require(path.join(__dirname, '..', 'vendor', 'openjpeg', 'openjpegwasm_decode.js'))(quiet);
      });
    } else {
      p = new Promise(function (resolve, reject) {
        const url = base + 'openjpegwasm_decode.js';
        function ready() {
          if (typeof root.OpenJPEGWASM !== 'function') return reject(new Error('OpenJPEG-Decoder nicht geladen'));
          root.OpenJPEGWASM({ locateFile: function (f) { return base + f; }, print: noop, printErr: noop }).then(resolve, reject);
        }
        if (typeof importScripts === 'function') {
          try { importScripts(url); } catch (e) { return reject(e); }
          return ready();
        }
        const s = root.document.createElement('script');
        s.src = url; s.onload = ready;
        s.onerror = function () { reject(new Error('OpenJPEG-Decoder nicht ladbar')); };
        root.document.head.appendChild(s);
      });
    }
    opjPromise = p;
    p.catch(function () { if (opjPromise === p) opjPromise = null; });   // nach Fehler erneut versuchbar
    return p;
  }

  // Nackter Codestream -> RGBA. 1, 3 oder 4 Komponenten zu 8 Bit; alles andere und jeder Fehler wird abgelehnt.
  async function decodeJ2k(bytes) {
    const e = lastMarkerEnd(bytes);   // EOC; Auffüllung dahinter weg, kein EOC = abgeschnitten
    if (bytes.length < 4 || bytes[0] !== 0xFF || bytes[1] !== 0x4F) throw new Error('J2K: kein Codestream');
    if (e < 0) throw new Error('J2K: Bild abgeschnitten');
    const cs = bytes.subarray(0, e);
    const m = await loadOpenJpeg();
    const dec = new m.J2KDecoder();
    try {
      dec.getEncodedBuffer(cs.length).set(cs);
      dec.decode();
      const fi = dec.getFrameInfo(), w = fi.width, h = fi.height, nc = fi.componentCount;
      if (!(w > 0 && h > 0)) throw new Error('J2K: leeres Bild');
      if (fi.bitsPerSample !== 8 || fi.isSigned) throw new Error('J2K: nur 8 Bit ohne Vorzeichen unterstützt');
      if (nc !== 1 && nc !== 3 && nc !== 4) throw new Error('J2K: ' + nc + ' Komponenten nicht unterstützt');
      const src = dec.getDecodedBuffer();
      if (src.length < w * h * nc) throw new Error('J2K: Bilddaten unvollständig');
      const rgba = new Uint8ClampedArray(w * h * 4);
      for (let i = 0, n = w * h; i < n; i++) {
        const o = i * 4, s = i * nc;
        if (nc === 1) { rgba[o] = rgba[o + 1] = rgba[o + 2] = src[s]; rgba[o + 3] = 255; }
        else { rgba[o] = src[s]; rgba[o + 1] = src[s + 1]; rgba[o + 2] = src[s + 2]; rgba[o + 3] = nc === 4 ? src[s + 3] : 255; }
      }
      return { width: w, height: h, rgba: rgba };
    } finally {
      dec.delete();
    }
  }

  // Browser: JPEG, PNG, GIF, BMP über createImageBitmap
  async function decodeBrowser(bytes, fmt) {
    const type = { jpeg: 'image/jpeg', png: 'image/png', gif: 'image/gif', bmp: 'image/bmp' }[fmt];
    const bmp = await root.createImageBitmap(new root.Blob([bytes], { type: type }));
    const w = bmp.width, h = bmp.height;
    const cv = typeof root.OffscreenCanvas === 'function' ? new root.OffscreenCanvas(w, h)
      : Object.assign(root.document.createElement('canvas'), { width: w, height: h });
    const ctx = cv.getContext('2d');
    ctx.drawImage(bmp, 0, 0);
    if (bmp.close) bmp.close();
    const d = ctx.getImageData(0, 0, w, h);
    return { width: w, height: h, rgba: d.data };
  }

  // Ergebnis: {width, height, rgba, format, bytes}. bytes ist die Datei ohne Auffüllung (JPEG), so wie sie in die Galerie kommt.
  async function decodeImage(bytes, opts) {
    const fmt = sniff(bytes);
    if (!fmt) throw new Error('Unbekanntes Bildformat');
    let data = bytes, r;
    if (fmt === 'jp2' || fmt === 'j2k') {
      r = await decodeJ2k(fmt === 'jp2' ? jp2Codestream(bytes) : bytes);
    } else {
      if (fmt === 'jpeg') {
        if (lastMarkerEnd(bytes) < 0) throw new Error('JPEG: Bild abgeschnitten (kein Endmarker)');
        data = stripJpegPadding(bytes);
      }
      const other = (opts && opts.decodeOther) || decodeBrowser;
      r = await other(data, fmt);
      if (!r || !(r.width > 0 && r.height > 0) || !r.rgba || r.rgba.length < r.width * r.height * 4)
        throw new Error('Bild nicht dekodierbar');
    }
    return { width: r.width, height: r.height, rgba: r.rgba, format: fmt, bytes: data };
  }

  const api = { sniff: sniff, jp2Codestream: jp2Codestream, stripJpegPadding: stripJpegPadding,
    loadOpenJpeg: loadOpenJpeg, decodeJ2k: decodeJ2k, decodeImage: decodeImage };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_DRM_IMAGE = api;
})(typeof window !== 'undefined' ? window : globalThis);

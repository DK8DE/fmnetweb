/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* SSTV-Hintergrunddecoder für den Linux-PC. stdin: Rahmen, stdout: eine JSON-Zeile je Bild. */
'use strict';

const fs = require('fs');
const path = require('path');
const zlib = require('zlib');

const staticDir = process.argv[2];
const outDir = process.argv[3];
if (!staticDir || !outDir) {
  process.stderr.write('Aufruf: sstv-bg-decode.js <static> <ausgabe>\n');
  process.exit(2);
}

global.FMNW_SSTV_MODES = require(path.join(staticDir, 'sstv-modes.js'));
const DEC = require(path.join(staticDir, 'sstv-decode.js'));
const drmDir = path.join(staticDir, 'drm');
const DRM_LOAD = [
  ['drm-tables.js', 'FMNW_DRM_TABLES'], ['drm-fft.js', 'FMNW_DRM_FFT'],
  ['drm-resample.js', 'FMNW_DRM_RESAMPLE'], ['drm-crc.js', 'FMNW_DRM_CRC'],
  ['drm-conv.js', 'FMNW_DRM_CONV'], ['drm-interleave.js', 'FMNW_DRM_IL'],
  ['drm-fac.js', 'FMNW_DRM_FAC'], ['drm-mlc.js', 'FMNW_DRM_MLC'],
  ['drm-rs.js', 'FMNW_DRM_RSC'], ['drm-acquire.js', 'FMNW_DRM_ACQ'],
  ['drm-track.js', 'FMNW_DRM_TRACK'], ['drm-chanest.js', 'FMNW_DRM_CHANEST'],
  ['drm-frame.js', 'FMNW_DRM_FRAME'], ['drm-mot-rx.js', 'FMNW_DRM_MOT_RX'],
  ['drm-rx.js', 'FMNW_DRM_RX'],
];
for (const [name, key] of DRM_LOAD) global[key] = require(path.join(drmDir, name));
const IMG = require(path.join(drmDir, 'drm-image.js'));

let talkStart = null;
let imageInTalk = false;
let seq = 0;

function lineAt(mode, ageMs) {
  if (talkStart === null) return NaN;
  if (imageInTalk) return NaN;
  return global.FMNW_SSTV_MODES.periodAtTime(mode, Date.now() - talkStart - ageMs);
}

function crc32(buf) {
  let c = ~0;
  for (let i = 0; i < buf.length; i++) {
    c ^= buf[i];
    for (let k = 0; k < 8; k++) c = (c >>> 1) ^ (0xEDB88320 & -(c & 1));
  }
  return ~c >>> 0;
}

function chunk(type, data) {
  const out = Buffer.alloc(12 + data.length);
  out.writeUInt32BE(data.length, 0);
  out.write(type, 4, 4, 'ascii');
  data.copy(out, 8);
  const crcBuf = Buffer.concat([Buffer.from(type, 'ascii'), data]);
  out.writeUInt32BE(crc32(crcBuf), 8 + data.length);
  return out;
}

function pngFromRgba(rgba, w, h) {
  const raw = Buffer.alloc((w * 4 + 1) * h);
  for (let y = 0; y < h; y++) {
    raw[y * (w * 4 + 1)] = 0;
    Buffer.from(rgba.buffer, rgba.byteOffset + y * w * 4, w * 4).copy(raw, y * (w * 4 + 1) + 1);
  }
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(w, 0);
  ihdr.writeUInt32BE(h, 4);
  ihdr[8] = 8;
  ihdr[9] = 6;
  return Buffer.concat([
    Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]),
    chunk('IHDR', ihdr),
    chunk('IDAT', zlib.deflateSync(raw)),
    chunk('IEND', Buffer.alloc(0)),
  ]);
}

function emit(meta, bytes, ext) {
  seq += 1;
  const file = path.join(outDir, 'img-' + process.pid + '-' + seq + '.' + ext);
  fs.writeFileSync(file, bytes);
  process.stdout.write(JSON.stringify(Object.assign({ file: file, ext: ext }, meta)) + '\n');
}

const dec = new DEC.Decoder({
  lineAt: lineAt,
  onStart() { imageInTalk = true; },
  onDone(r) {
    imageInTalk = false;
    try {
      emit({
        kind: 'analog', mode: r.mode.id, width: r.width, height: r.height,
        partial: !!r.partial,
      }, pngFromRgba(r.rgba, r.width, r.height), 'png');
    } catch (e) {
      process.stderr.write(String(e && e.message ? e.message : e) + '\n');
    }
  },
});

let drm = null;
function drmRx() {
  if (drm) return drm;
  drm = new global.FMNW_DRM_RX.DrmRx({
    onEvent(e) {
      if (e.type !== 'file' || !e.bytes) return;
      const bytes = Buffer.from(e.bytes.buffer, e.bytes.byteOffset, e.bytes.byteLength);
      Promise.resolve().then(async () => {
        const fmt = IMG.sniff(bytes);
        if (fmt === 'jpeg' || fmt === 'png') {
          const data = fmt === 'jpeg' ? Buffer.from(IMG.stripJpegPadding(bytes)) : bytes;
          emit({
            kind: 'easypal', mode: 'easypal', call: e.callsign || '',
            width: 0, height: 0, partial: false,
          }, data, fmt === 'jpeg' ? 'jpg' : 'png');
          return;
        }
        const img = await IMG.decodeImage(bytes);
        emit({
          kind: 'easypal', mode: 'easypal', call: e.callsign || '',
          width: img.width, height: img.height, partial: false,
        }, pngFromRgba(img.rgba, img.width, img.height), 'png');
      }).catch((err) => {
        process.stderr.write(String(err && err.message ? err.message : err) + '\n');
      });
    },
  });
  return drm;
}

function resetAll() {
  dec.reset();
  imageInTalk = false;
  if (drm) drm.reset();
}

let buf = Buffer.alloc(0);
process.stdin.on('data', (chunk) => {
  buf = Buffer.concat([buf, chunk]);
  while (buf.length) {
    const typ = buf[0];
    if (typ === 0x45) { // E
      buf = buf.subarray(1);
      dec.finish();
      if (drm) drm.end();
      continue;
    }
    if (typ === 0x52) { // R
      buf = buf.subarray(1);
      resetAll();
      talkStart = null;
      continue;
    }
    if (typ === 0x54) { // T + u32 elapsed ms
      if (buf.length < 5) return;
      const elapsed = buf.readUInt32LE(1);
      buf = buf.subarray(5);
      talkStart = Date.now() - elapsed;
      imageInTalk = false;
      continue;
    }
    if (typ === 0x50) { // P + u32 len + pcm
      if (buf.length < 5) return;
      const n = buf.readUInt32LE(1);
      if (buf.length < 5 + n) return;
      const pcm = buf.subarray(5, 5 + n);
      buf = buf.subarray(5 + n);
      const samples = new Int16Array(Math.floor(pcm.length / 2));
      for (let i = 0; i < samples.length; i++) samples[i] = pcm.readInt16LE(i * 2);
      dec.push(samples);
      drmRx().push(samples);
      continue;
    }
    buf = buf.subarray(1);
  }
});

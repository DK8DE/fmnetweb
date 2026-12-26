/* Kleiner Node-Test: 48 kHz -> 16 kHz -> Browser-Rate.
 * 1 kHz soll die Umrechnung mit wenig Pegelverlust überstehen,
 * 10 kHz soll beim Senden stark gedämpft werden. */
'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.resolve(__dirname, '..', 'fmnetweb', 'static');

function loadWorklet(file, rate, mathObj) {
  const sandbox = {
    sampleRate: rate,
    console,
    Math: mathObj || Math,
    AudioWorkletProcessor: class {
      constructor() {
        this.port = {
          onmessage: null,
          postMessage() {},
        };
      }
    },
    registerProcessor(name, cls) {
      sandbox._cls = cls;
    },
  };
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(path.join(ROOT, file), 'utf8'), sandbox);
  return sandbox;
}

function rms(samples, from, to) {
  let sum = 0;
  const a = Math.max(0, from | 0);
  const b = Math.min(samples.length, to | 0);
  for (let i = a; i < b; i++) sum += samples[i] * samples[i];
  const n = Math.max(1, b - a);
  return Math.sqrt(sum / n);
}

function sine(rate, hz, seconds, amp) {
  const n = Math.round(rate * seconds);
  const out = new Float32Array(n);
  for (let i = 0; i < n; i++) out[i] = amp * Math.sin(2 * Math.PI * hz * i / rate);
  return out;
}

function txBlocks(rate, input) {
  const ctx = loadWorklet('tx-worklet.js', rate);
  const proc = new ctx._cls();
  const blocks = [];
  proc.port.postMessage = (msg) => {
    if (msg && msg.pcm) blocks.push(Int16Array.from(new Int16Array(msg.pcm)));
  };
  proc.port.onmessage({ data: { active: true } });
  for (let i = 0; i < input.length; i += 128) {
    const chunk = input.subarray(i, Math.min(input.length, i + 128));
    const frame = new Float32Array(128);
    frame.set(chunk);
    proc.process([[frame]]);
  }
  const pcm = new Float32Array(blocks.length * 320);
  let k = 0;
  for (const b of blocks) {
    for (let i = 0; i < b.length; i++) pcm[k++] = b[i] / 32768;
  }
  return pcm;
}

function rxPlay(rate, pcm16) {
  const ctx = loadWorklet('rx-worklet.js', rate);
  const proc = new ctx._cls();
  proc.port.onmessage({ data: { type: 'config', bufferMs: 40 } });
  const out = [];
  const frame = 128;
  const chunk = 320;
  const outPerChunk = Math.round(chunk * rate / 16000);
  let fed = 0;
  function play(count) {
    let left = count;
    while (left > 0) {
      const buf = new Float32Array(frame);
      proc.process([], [[buf]]);
      const n = Math.min(frame, left);
      for (let i = 0; i < n; i++) out.push(buf[i]);
      left -= n;
    }
  }
  // Zufuhr und Wiedergabe im gleichen Takt, sonst kürzt der Puffer wie bei zu großer Verzögerung.
  while (fed < pcm16.length) {
    const n = Math.min(chunk, pcm16.length - fed);
    const block = new Int16Array(n);
    for (let i = 0; i < n; i++) {
      const v = Math.max(-1, Math.min(1, pcm16[fed + i]));
      block[i] = v < 0 ? Math.round(v * 32768) : Math.round(v * 32767);
    }
    proc.push(block);
    fed += n;
    play(Math.round(n * rate / 16000));
  }
  play(outPerChunk);
  return Float32Array.from(out);
}

function fail(msg) {
  console.error(msg);
  process.exit(1);
}

const amp = 0.5;
const src1k = sine(48000, 1000, 0.4, amp);
const tx1k = txBlocks(48000, src1k);
if (tx1k.length < 3200) fail('1 kHz: zu wenige 16-kHz-Samples: ' + tx1k.length);
const rx1k = rxPlay(48000, tx1k);
const inRms = amp / Math.SQRT2;
const txRms = rms(tx1k, 800, tx1k.length - 400);
const rxRms = rms(rx1k, 4800, rx1k.length - 2400);
const txLoss = txRms / inRms;
const rtLoss = rxRms / inRms;
console.log('1 kHz TX RMS-Verhältnis', txLoss.toFixed(3), 'RX', rtLoss.toFixed(3));
if (txLoss < 0.85 || txLoss > 1.15) fail('1 kHz: Sendeumrechnung verliert zu viel Pegel');
if (rtLoss < 0.80 || rtLoss > 1.20) fail('1 kHz: Hin- und Rückweg verliert zu viel Pegel');

const src10k = sine(48000, 10000, 0.3, amp);
const tx10k = txBlocks(48000, src10k);
const tx10 = rms(tx10k, 640, tx10k.length - 320);
const atten = tx10 / inRms;
console.log('10 kHz TX RMS-Verhältnis', atten.toFixed(4));
if (atten > 0.1) fail('10 kHz: beim Senden nicht stark genug gedämpft');

// Andere Browser-Rate: 1 kHz muss auch bei 44,1 kHz stehen bleiben.
const src441 = sine(44100, 1000, 0.3, amp);
const tx441 = txBlocks(44100, src441);
const tx441Rms = rms(tx441, 640, tx441.length - 320);
console.log('1 kHz TX 44,1 kHz RMS-Verhältnis', (tx441Rms / inRms).toFixed(3));
if (tx441Rms / inRms < 0.85 || tx441Rms / inRms > 1.15) {
  fail('1 kHz: Umrechnung von 44,1 kHz verliert zu viel Pegel');
}

// Vorgabe-Hochpass 80 Hz: 200 Hz bleibt, 40 Hz wird gedämpft.
const src200 = sine(48000, 200, 0.4, amp);
const tx200 = txBlocks(48000, src200);
const tx200Rms = rms(tx200, 800, tx200.length - 400) / inRms;
console.log('200 Hz TX RMS-Verhältnis', tx200Rms.toFixed(3));
if (tx200Rms < 0.75) fail('200 Hz: Hochpass dämpft die Stimme zu stark');

const src40 = sine(48000, 40, 0.4, amp);
const tx40 = txBlocks(48000, src40);
const tx40Rms = rms(tx40, 800, tx40.length - 400) / inRms;
console.log('40 Hz TX RMS-Verhältnis', tx40Rms.toFixed(3));
if (tx40Rms > 0.35) fail('40 Hz: Hochpass dämpft zu wenig');

const rx200 = rxPlay(48000, tx200);
const rx200Rms = rms(rx200, 4800, rx200.length - 2400) / inRms;
console.log('200 Hz RX RMS-Verhältnis', rx200Rms.toFixed(3));
if (rx200Rms < 0.65) fail('200 Hz: Empfangsfilter dämpft die Stimme zu stark');

// --- Ton-Thread: process() darf keine Filtergewichte rechnen ----------------
// Build 34 hat die FIR-Gewichte (sin, Bessel) für jedes Sample neu berechnet:
// auf dem Raspberry Pi 3 5,7-mal zu langsam, der Browser blieb stumm.
// Regel (docs/ENTWICKLUNG.md): teure Mathematik nur im Konstruktor.
const HEAVY = ['sin', 'cos', 'tan', 'asin', 'acos', 'atan', 'atan2', 'sinh', 'cosh',
               'tanh', 'sqrt', 'cbrt', 'hypot', 'exp', 'expm1', 'log', 'log10',
               'log2', 'log1p', 'pow'];

function countingMath() {
  const counts = { n: 0 };
  const m = Object.create(null);
  for (const key of Object.getOwnPropertyNames(Math)) {
    const v = Math[key];
    if (typeof v === 'function' && HEAVY.includes(key)) {
      m[key] = function (...args) { counts.n++; return v.apply(Math, args); };
    } else {
      m[key] = v;
    }
  }
  return { m, counts };
}

function heavyCallsInProcess(file, rate, extras) {
  const { m, counts } = countingMath();
  const ctx = loadWorklet(file, rate, m);
  const proc = new ctx._cls();
  let samples = 1;
  if (file.startsWith('rx')) {
    proc.port.onmessage({ data: { type: 'config', bufferMs: 20 } });
    const block = new Int16Array(320);
    for (let i = 0; i < 320; i++) block[i] = (i % 40) * 500 - 10000;
    counts.n = 0;
    samples = 20 * 320;
    for (let b = 0; b < 20; b++) {
      proc.push(block);
      for (let k = 0; k < Math.ceil(320 * rate / 16000 / 128); k++) {
        proc.process([], [[new Float32Array(128)]]);
      }
    }
  } else {
    for (const msg of extras || []) proc.port.onmessage({ data: msg });
    proc.port.onmessage({ data: { active: true } });
    const frame = new Float32Array(128);
    for (let i = 0; i < 128; i++) frame[i] = ((i % 32) - 16) / 40;
    counts.n = 0;
    samples = 100 * 128;
    for (let b = 0; b < 100; b++) proc.process([[frame]]);
  }
  return counts.n / samples;
}

for (const [file, rate] of [['rx-worklet.js', 48000], ['rx-worklet.js', 44100],
                            ['tx-worklet.js', 48000], ['tx-worklet.js', 44100]]) {
  // Erlaubt: wenige Aufrufe je Block (z. B. Pegel mit sqrt). Build 34: ~130 je Sample.
  const n = heavyCallsInProcess(file, rate);
  console.log(file, rate, 'teure Math-Aufrufe je Sample in process():', n.toFixed(4));
  if (n > 0.01) fail(file + ' @' + rate + ': process() rechnet ' + n.toFixed(2) + 'x sin/sqrt/… je Sample; Gewichte im Konstruktor vorberechnen (docs/ENTWICKLUNG.md)');
}

// Senden mit allem, was der Ton-Thread je Sample tun kann: 5-Band-EQ, Noise
// Gate und Kompressor (Schwelle tief, damit er wirklich regelt). Die
// Zielverstärkung des Kompressors darf nur mit Steuerrate (alle 32 Samples)
// neu gerechnet werden; log10/pow je Sample wären 2 Aufrufe je Sample.
const TX_ALL = [
  { type: 'eq', on: true, bands: [{ hz: 100, db: 6, q: 1 }, { hz: 400, db: -3, q: 1.4 },
    { hz: 1200, db: 4, q: 2 }, { hz: 3000, db: 3, q: 1.4 }, { hz: 6000, db: -6, q: 1 }] },
  { type: 'dyn', gate: true, gateDb: -50, gateMs: 2, comp: true, compDb: -30, ratio: 4, outDb: 3 },
];
for (const rate of [48000, 44100]) {
  const n = heavyCallsInProcess('tx-worklet.js', rate, TX_ALL);
  console.log('tx-worklet.js', rate, 'mit EQ, Gate, Kompressor, teure Math-Aufrufe je Sample:', n.toFixed(4));
  if (n > 0.05) fail('tx-worklet.js @' + rate + ' mit EQ/Gate/Kompressor: ' + n.toFixed(2) + ' teure Aufrufe je Sample; nur mit Steuerrate rechnen (docs/ENTWICKLUNG.md)');
}

// Grobe Zeitgrenze: 1 s Empfang bei 48 kHz. Hier in der vm-Sandbox braucht
// die Tabellenfassung am PC ~0,1 s, Build 34 lief minutenlang. Ohne Sandbox:
// PC 0,02 statt 0,37, Raspberry Pi 3 0,15 statt 5,7.
{
  const ctx = loadWorklet('rx-worklet.js', 48000);
  const proc = new ctx._cls();
  proc.port.onmessage({ data: { type: 'config', bufferMs: 20 } });
  const block = new Int16Array(320).fill(1000);
  const out = [[new Float32Array(128)]];
  const run = (blocks) => {
    for (let b = 0; b < blocks; b++) {
      proc.push(block);
      for (let k = 0; k < 15; k++) proc.process([], out);
      proc.push(block);
    }
  };
  run(100);   // JIT aufwärmen
  const t0 = process.hrtime.bigint();
  run(300);
  const sec = Number(process.hrtime.bigint() - t0) / 1e9;
  const audio = 300 * 15 * 128 / 48000;
  const factor = sec / audio;
  console.log('RX Rechenzeit je Sekunde Ton', factor.toFixed(3));
  if (factor > 0.3) fail('RX-Worklet zu langsam (' + factor.toFixed(3) + '): auf dem Raspberry Pi bleibt der Ton stumm');
}

console.log('ok');

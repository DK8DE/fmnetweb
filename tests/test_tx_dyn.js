/* Noise Gate, Kompressor und Cookie für den Sendeton. */
'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.resolve(__dirname, '..', 'fmnetweb', 'static');
const dyn = require(path.join(ROOT, 'tx_dyn.js'));

function fail(msg) {
  console.error(msg);
  process.exit(1);
}

function rms(samples) {
  let sum = 0;
  for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
  return Math.sqrt(sum / Math.max(1, samples.length));
}

function tone(fs, hz, seconds, amp) {
  const n = Math.round(fs * seconds);
  const out = new Float32Array(n);
  for (let i = 0; i < n; i++) out[i] = amp * Math.sin(2 * Math.PI * hz * i / fs);
  return out;
}

function run(proc, input) {
  const out = new Float32Array(input.length);
  for (let i = 0; i < input.length; i++) out[i] = proc.process(input[i]);
  return out;
}

const missing = dyn.readFrom('');
if (missing.gate || missing.comp) fail('fehlendes Cookie muss Gate und Kompressor aus lassen');
if (missing.gateDb !== -45 || missing.gateMs !== 2 || missing.compDb !== -18 || missing.ratio !== 3 || missing.outDb !== 0) {
  fail('fehlendes Cookie muss die Vorgaben behalten');
}

const written = dyn.cookieLine({
  gate: true, gateDb: -40, gateMs: 12, comp: true, compDb: -12, ratio: 4, outDb: 3,
}, true);
if (written.indexOf('fmnw-txdyn=') !== 0) fail('Cookie-Name fehlt');
if (written.indexOf('Path=/') < 0 || written.indexOf('SameSite=Lax') < 0 || written.indexOf('Secure') < 0) {
  fail('Cookie braucht Pfad, SameSite und Secure');
}
if (written.indexOf('HttpOnly') >= 0) fail('Cookie darf nicht HttpOnly sein');
const round = dyn.readFrom('other=1; ' + written.split(';')[0] + '; x=2');
if (!round.gate || !round.comp || round.gateDb !== -40 || round.gateMs !== 12 || round.compDb !== -12 || round.ratio !== 4 || round.outDb !== 3) {
  fail('Cookie-Runde liefert andere Werte');
}
const old = dyn.parse('g1.t-45.c0.s-18.r3.o0');
if (!old.gate || old.gateMs !== 2) fail('altes Cookie ohne Attack muss 2 ms behalten');
const bad = dyn.parse('unsinn');
if (bad.gate || bad.comp) fail('ungültiges Cookie muss aus bleiben');

const rate = 48000;
const quiet = tone(rate, 1000, 0.25, 0.002);
const loud = tone(rate, 1000, 0.25, 0.5);

const off = new dyn.TxDynamics(rate);
off.set({ gate: false, comp: false });
const offOut = run(off, loud);
if (Math.abs(rms(offOut) / rms(loud) - 1) > 0.01) fail('ausgeschaltet darf den Pegel nicht ändern');

const gate = new dyn.TxDynamics(rate);
gate.set({ gate: true, gateDb: -45, comp: false });
const gated = run(gate, quiet);
const quietTail = gated.subarray(gated.length - 2000);
if (rms(quietTail) > rms(quiet) * 0.2) fail('Gate dämpft den leisen Ton zu wenig');

const open = new dyn.TxDynamics(rate);
open.set({ gate: true, gateDb: -45, comp: false });
const opened = run(open, loud);
const loudTail = opened.subarray(opened.length - 2000);
if (rms(loudTail) < rms(loud) * 0.7) fail('Gate lässt den lauten Ton nicht durch');

const fast = new dyn.TxDynamics(rate);
fast.set({ gate: true, gateDb: -45, gateMs: 1, comp: false });
const slow = new dyn.TxDynamics(rate);
slow.set({ gate: true, gateDb: -45, gateMs: 50, comp: false });
const fastOut = run(fast, loud);
const slowOut = run(slow, loud);
const headFrom = Math.round(rate * 0.022);
const headTo = headFrom + Math.round(rate * 0.012);
if (rms(fastOut.subarray(headFrom, headTo)) <= rms(slowOut.subarray(headFrom, headTo))) {
  fail('kurze Attack muss das Gate schneller öffnen als lange Attack');
}

function gatedPauseSyllable() {
  const proc = new dyn.TxDynamics(rate);
  proc.set({ gate: true, gateDb: -45, gateMs: 2, comp: false });
  const first = tone(rate, 700, 0.2, 0.25);
  const pause = new Float32Array(Math.round(rate * 0.3));
  const syllable = tone(rate, 900, 0.12, 0.22);
  run(proc, first);
  run(proc, pause);
  return run(proc, syllable);
}
const afterPause = gatedPauseSyllable();
const sylHead = afterPause.subarray(Math.round(rate * 0.03), Math.round(rate * 0.08));
if (rms(sylHead) < 0.08) fail('nach der Pause fehlt die erste Silbe im Sendeton');

const comp = new dyn.TxDynamics(rate);
comp.set({ gate: false, comp: true, compDb: -18, ratio: 4, outDb: 0 });
const pressed = run(comp, loud);
const pressedTail = pressed.subarray(pressed.length - 2000);
if (rms(pressedTail) > rms(loud) * 0.7) fail('Kompressor senkt den lauten Ton zu wenig');

function loadWorklet(file, rate) {
  const sandbox = {
    sampleRate: rate,
    console,
    AudioWorkletProcessor: class {
      constructor() {
        this.port = { onmessage: null, postMessage() {} };
      }
    },
    registerProcessor(name, cls) { sandbox._cls = cls; },
  };
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(path.join(ROOT, file), 'utf8'), sandbox);
  return sandbox;
}

const ctx = loadWorklet('tx-worklet.js', 48000);
const proc = new ctx._cls();
const blocks = [];
proc.port.postMessage = (msg) => {
  if (msg && msg.pcm) blocks.push(Int16Array.from(new Int16Array(msg.pcm)));
};
proc.port.onmessage({ data: { type: 'dyn', gate: true, gateDb: -45, comp: false, compDb: -18, ratio: 3, outDb: 0 } });
proc.port.onmessage({ data: { active: true } });
const src = tone(48000, 1000, 0.3, 0.002);
for (let i = 0; i < src.length; i += 128) {
  const frame = new Float32Array(128);
  frame.set(src.subarray(i, Math.min(src.length, i + 128)));
  proc.process([[frame]]);
}
let sum = 0, n = 0;
for (const b of blocks) {
  for (let i = 0; i < b.length; i++) {
    const v = b[i] / 32768;
    sum += v * v;
    n++;
  }
}
const workletRms = Math.sqrt(sum / Math.max(1, n));
if (workletRms > 0.001) fail('Sende-Worklet lässt den leisen Ton trotz Gate durch');

const idle = new ctx._cls();
let idleBlocks = 0;
idle.port.postMessage = (msg) => { if (msg && msg.pcm) idleBlocks++; };
idle.port.onmessage({ data: { type: 'dyn', gate: true, gateDb: -20, comp: false } });
let idleTail = 0;
let idleSamples = 0;
const idleQuiet = tone(48000, 1000, 0.25, 0.002);
const idleSkip = Math.round(48000 * 0.15);
for (let i = 0; i < idleQuiet.length; i += 128) {
  const frame = new Float32Array(128);
  const out = new Float32Array(128);
  frame.set(idleQuiet.subarray(i, Math.min(idleQuiet.length, i + 128)));
  idle.process([[frame]], [[out]]);
  for (let k = 0; k < out.length; k++) {
    if (idleSamples >= idleSkip) idleTail = Math.max(idleTail, Math.abs(out[k]));
    idleSamples++;
  }
}
if (idleBlocks) fail('ohne Senden darf das Worklet keinen Tonblock melden');
if (idleTail > 0.001) fail('geschlossenes Gate muss den Pegelausgang auf Null lassen');

const openIdle = new ctx._cls();
openIdle.port.onmessage({ data: { type: 'dyn', gate: false, comp: false } });
let openPeak = 0;
const loudIdle = tone(48000, 1000, 0.05, 0.3);
for (let i = 0; i < loudIdle.length; i += 128) {
  const frame = new Float32Array(128);
  const out = new Float32Array(128);
  frame.set(loudIdle.subarray(i, Math.min(loudIdle.length, i + 128)));
  openIdle.process([[frame]], [[out]]);
  for (let k = 0; k < out.length; k++) openPeak = Math.max(openPeak, Math.abs(out[k]));
}
if (openPeak < 0.1) fail('ohne Gate muss der Pegelausgang den Mikrofonton zeigen');

const onset = new ctx._cls();
onset.port.onmessage({ data: { type: 'dyn', gate: true, gateDb: -45, gateMs: 2, comp: false } });
const burst = tone(48000, 1000, 0.04, 0.4);
let meterEarly = 0;
const earlyN = Math.round(48000 * 0.008);
let seen = 0;
for (let i = 0; i < burst.length && seen < earlyN; i += 128) {
  const frame = new Float32Array(128);
  const out = new Float32Array(128);
  frame.set(burst.subarray(i, Math.min(burst.length, i + 128)));
  onset.process([[frame]], [[out]]);
  for (let k = 0; k < out.length && seen < earlyN; k++, seen++) {
    meterEarly = Math.max(meterEarly, Math.abs(out[k]));
  }
}
if (meterEarly < 0.05) fail('Pegelanzeige muss beim Sprechbeginn sofort ausschlagen');

console.log('ok');

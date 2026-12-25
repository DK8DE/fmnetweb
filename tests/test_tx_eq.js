/* 5-Band-EQ, Cookie und Sendekette. */
'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

const ROOT = path.resolve(__dirname, '..', 'fmnetweb', 'static');
const eq = require(path.join(ROOT, 'tx_eq.js'));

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

function bandsWith(hz, db, q) {
  const p = eq.defaults();
  p.on = true;
  p.bands[2] = { hz: hz, db: db, q: q || 1.4 };
  return p;
}

const missing = eq.readFrom('');
if (missing.on) fail('fehlendes Cookie muss den EQ aus lassen');
if (eq.shaped(missing)) fail('flache Kurve darf nicht als eingestellt gelten');
const storedOff = eq.parse('e0_120:-15:1_250:-15:1.4_500:-15:1.4_1000:-15:0.4_2000:-15:1.4_3500:12:1.4_6000:14:1.4');
if (storedOff.on || !eq.shaped(storedOff) || !eq.forTransmit(storedOff).on) {
  fail('eingestellte Kurve muss vor dem Senden eingeschaltet werden');
}
const laterOff = eq.forTransmit(storedOff);
if (laterOff.on) fail('nach dem Einschalten muss das Häkchen den EQ wieder ausschalten können');
if (eq.forTransmit(missing).on) fail('flache Kurve darf den EQ nicht einschalten');
if (missing.bands.length !== 5 || missing.bands[2].hz !== 1000 || missing.bands[2].db !== 0) {
  fail('fehlendes Cookie muss die flachen Vorgaben behalten');
}
const oldSeven = eq.parse('e1_60:-8.5:1.4_164:-4:1.4_355:5.5:1.1_897:6.5:1.4_1628:5:1.4_3485:-2.5:1.4_5937:-8.5:1.4');
if (!oldSeven.on || oldSeven.bands.length !== 5) fail('7-Band-Cookie muss auf 5 Bänder kommen');
if (!(oldSeven.bands[0].db < 0 && oldSeven.bands[2].db > 0 && oldSeven.bands[4].db < 0)) {
  fail('übernommene Kurve muss Tiefen und Höhen senken und die Mitte anheben');
}

const written = eq.cookieLine(bandsWith(1000, 6, 2), true);
if (written.indexOf('fmnw-txeq=') !== 0) fail('Cookie-Name fehlt');
if (written.indexOf('Path=/') < 0 || written.indexOf('SameSite=Lax') < 0 || written.indexOf('Secure') < 0) {
  fail('Cookie braucht Pfad, SameSite und Secure');
}
if (written.indexOf('HttpOnly') >= 0) fail('Cookie darf nicht HttpOnly sein');
const round = eq.readFrom('other=1; ' + written.split(';')[0] + '; x=2');
if (!round.on || round.bands[2].hz !== 1000 || round.bands[2].db !== 6 || round.bands[2].q !== 2) {
  fail('Cookie-Runde liefert andere Werte');
}
const bad = eq.parse('unsinn');
if (bad.on || bad.bands[0].db !== 0) fail('ungültiges Cookie muss aus und flach bleiben');

const rate = 48000;
const mid = tone(rate, 1000, 0.25, 0.2);
const offTone = tone(rate, 3000, 0.25, 0.2);

const off = new eq.TxEq(rate);
off.set(eq.defaults());
const offOut = run(off, mid);
if (Math.abs(rms(offOut) / rms(mid) - 1) > 0.01) fail('ausgeschaltet darf den Pegel nicht ändern');

const flat = new eq.TxEq(rate);
flat.set({ on: true, bands: eq.defaults().bands });
const flatOut = run(flat, mid);
if (Math.abs(rms(flatOut) / rms(mid) - 1) > 0.02) fail('eingeschaltet und flach darf den Pegel kaum ändern');

const boost = new eq.TxEq(rate);
boost.set(bandsWith(1000, 12, 2));
const boosted = run(boost, mid);
const boostTail = boosted.subarray(boosted.length - 2000);
if (rms(boostTail) < rms(mid) * 1.6) fail('Anhebung bei 1 kHz hebt den Ton zu wenig');

const cut = new eq.TxEq(rate);
cut.set(bandsWith(1000, -12, 2));
const cutOut = run(cut, mid);
const cutTail = cutOut.subarray(cutOut.length - 2000);
if (rms(cutTail) > rms(mid) * 0.55) fail('Absenkung bei 1 kHz dämpft den Ton zu wenig');

const other = new eq.TxEq(rate);
other.set(bandsWith(1000, 12, 4));
const otherOut = run(other, offTone);
const otherTail = otherOut.subarray(otherOut.length - 2000);
if (rms(otherTail) > rms(offTone) * 1.25) fail('schmales Band bei 1 kHz darf 3 kHz kaum anheben');

if (eq.responseDb(bandsWith(1000, 9, 2), 1000, rate) < 7) fail('Kurve muss die Anhebung bei 1 kHz zeigen');
if (Math.abs(eq.responseDb(eq.defaults(), 1000, rate)) > 0.2) fail('flache Kurve muss bei 0 dB bleiben');

const edge = eq.bandEdges({ hz: 1000, q: 2 });
if (!(edge.lo < 1000 && edge.hi > 1000)) fail('Bandbreite muss links und rechts der Mitte liegen');
const qBack = eq.qFromEdge(1000, edge.hi);
if (Math.abs(qBack - 2) > 0.15) fail('Bandbreite muss wieder dieselbe Güte ergeben');

function loadWorklet(file, rateHz) {
  const sandbox = {
    sampleRate: rateHz,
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
proc.port.onmessage({ data: { type: 'eq', on: true, bands: bandsWith(1000, 12, 2).bands } });
proc.port.onmessage({ data: { active: true } });
const src = tone(48000, 1000, 0.35, 0.15);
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
if (workletRms < 0.16) fail('Sende-Worklet hebt das 1-kHz-Band zu wenig an');

console.log('ok');

"""EasyPal senden: sstv-tx-worker.js mit dem Befehl 'drm' (Node-vm, gestubbte Worker-Umgebung, schnelle Uhr)."""
from __future__ import annotations

import json

from tests.drm_js import payload
from tests.sstv_js import STATIC, run_js

# Worker in einem eigenen vm-Kontext: self = globalThis, importScripts lädt aus fmnetweb/static,
# performance.now() ist eine künstliche Uhr, setInterval-Rückrufe treibt run() von Hand.
WORKER_JS = r"""
const vm = require('vm'), fs = require('fs'), path = require('path');
const STATIC = %s;
function makeWorker() {
  const ctx = vm.createContext({});
  const st = { now: 0, timers: new Map(), next: 1, msgs: [], imported: [] };
  ctx.__host = {
    post: (m) => st.msgs.push(m),
    imp: (files) => { for (const f of files) { st.imported.push(f);
      vm.runInContext(fs.readFileSync(path.join(STATIC, f), 'utf8'), ctx, { filename: f }); } },
    now: () => st.now,
    setI: (fn) => { const id = st.next++; st.timers.set(id, fn); return id; },
    clrI: (id) => { st.timers.delete(id); },
  };
  vm.runInContext(`
    var self = globalThis;
    self.postMessage = (m) => __host.post(m);
    self.importScripts = (...f) => __host.imp(f);
    self.performance = { now: () => __host.now() };
    self.setInterval = (fn) => __host.setI(fn);
    self.clearInterval = (id) => __host.clrI(id);`, ctx);
  vm.runInContext(fs.readFileSync(path.join(STATIC, 'sstv-tx-worker.js'), 'utf8'), ctx, { filename: 'sstv-tx-worker.js' });
  return {
    ctx: ctx, st: st,
    // Nachricht im Kontext bauen (eigene Realm: instanceof ArrayBuffer muss im Worker stimmen)
    send: (src, vars) => { ctx.__v = vars || {}; vm.runInContext('self.onmessage({ data: ' + src + ' });', ctx); },
    eval: (src, vars) => { ctx.__v = vars || {}; return vm.runInContext(src, ctx); },
    run: (maxMs) => { for (let t = 0; t < maxMs; t += 10) {
      st.now += 10; for (const fn of Array.from(st.timers.values())) fn();
      if (st.msgs.some((m) => m.type === 'done')) break; } },
  };
}
function summary(w) {
  const enc = w.st.msgs.filter((m) => m.type === 'encoded');
  const blocks = w.st.msgs.filter((m) => m.type === 'block');
  const types = w.st.msgs.map((m) => m.type);
  let n = 0; for (const b of blocks) n += b.buf.byteLength / 2;
  const all = new Int16Array(n); let k = 0;
  for (const b of blocks) { const a = new Int16Array(b.buf); all.set(a, k); k += a.length; }
  return { enc: enc, blocks: blocks.length, types: types, all: all,
           sentOk: blocks.every((b, i) => b.sent === i + 1 && b.total === blocks.length) };
}
"""


def _run(body: str, timeout: float = 300):
    return run_js(WORKER_JS % json.dumps(str(STATIC)) + body, "modes", timeout=timeout)


FILE = list(payload(3000, seed=7))


def test_drm_command_encodes_and_paces_like_start():
    r = _run("""
const w = makeWorker();
w.send("{ cmd: 'drm', file: new Uint8Array(__v.file).buffer, name: 'DF6AX_20261115-120000.jpg', " +
       "rs: 2, callsign: 'df6ax', " +
       "profile: { mode: 'B', so: 1, qam: 16, prot: 0, longIl: true } }", { file: %s });
w.run(400000);
const s = summary(w);
const ref = w.eval("self.FMNW_DRM_TX.encodeFile(Uint8Array.from(__v.file), 'DF6AX_20261115-120000.jpg', " +
                   "{ profile: { mode: 'B', so: 1, qam: 16, prot: 0, longIl: true }, rs: 2, " +
                   "callsign: self.FMNW_DRM_FAC.normCallsign('df6ax') })", { file: %s });
let same = s.all.length === Math.ceil(ref.pcm.length / 320) * 320;
for (let i = 0; same && i < s.all.length; i++) if (s.all[i] !== (i < ref.pcm.length ? ref.pcm[i] : 0)) same = false;
out({ enc: s.enc.map((e) => ({ total: e.total, durationS: e.durationS })), blocks: s.blocks, sentOk: s.sentOk,
      first: s.types[0], last: s.types[s.types.length - 1], done: s.types.filter((t) => t === 'done').length,
      refLen: ref.pcm.length, refDur: ref.durationS, same: same, tail: s.all.length - ref.pcm.length,
      imported: w.st.imported });
""" % (json.dumps(FILE), json.dumps(FILE)))
    assert r["first"] == "encoded" and len(r["enc"]) == 1
    total = -(-r["refLen"] // 320)
    assert r["enc"][0]["total"] == total
    assert abs(r["enc"][0]["durationS"] - r["refDur"]) < 1e-9
    assert r["blocks"] == total and r["sentOk"]
    assert r["last"] == "done" and r["done"] == 1
    assert r["same"], "Blöcke weichen von encodeFile(...).pcm ab"
    assert 0 <= r["tail"] < 320
    assert "drm/drm-tx.js" in r["imported"] and "drm/drm-ofdm-tx.js" in r["imported"]


def test_drm_hold_waits_for_go_and_stop_discards():
    r = _run("""
const msg = "{ cmd: 'drm', file: new Uint8Array(__v.file).buffer, name: 'X_20261115-120000.jpg', rs: 0, " +
            "callsign: 'DF6AX', profile: { mode: 'B', so: 1, qam: 16, prot: 0, longIl: true }, hold: true }";
const w = makeWorker();
w.send(msg, { file: %s });
w.run(2000);
const held = summary(w);
w.send("{ cmd: 'go' }");
w.run(400000);
const went = summary(w);
const w2 = makeWorker();
w2.send(msg, { file: %s });
w2.send("{ cmd: 'stop' }");
w2.send("{ cmd: 'go' }");
w2.run(2000);
out({ heldTypes: held.types, wentBlocks: went.blocks, total: went.enc[0].total, wentDone: went.types.includes('done'),
      stopTypes: summary(w2).types });
""" % (json.dumps(FILE), json.dumps(FILE)))
    assert r["heldTypes"] == ["encoded"]          # kodiert, aber noch kein Block vor 'go'
    assert r["wentBlocks"] == r["total"] and r["wentDone"]
    assert r["stopTypes"] == ["encoded"]          # 'stop' verwirft die gehaltene Sendung


def test_drm_shape_frac_reaches_the_ofdm_sender():
    r = _run("""
const p = "{ mode: 'B', so: 1, qam: 16, prot: 0, longIl: true }";
function viaWorker(extra) {
  const w = makeWorker();
  w.send("{ cmd: 'drm', file: new Uint8Array(__v.file).buffer, name: 'X_20261115-120000.jpg', rs: 0, " +
         "callsign: 'DF6AX', profile: " + p + extra + " }", { file: %s });
  w.run(400000);
  const s = summary(w);
  const ref = w.eval("self.FMNW_DRM_TX.encodeFile(Uint8Array.from(__v.file), 'X_20261115-120000.jpg', " +
                     "{ profile: " + p + ", rs: 0, callsign: 'DF6AX'" + extra + " }).pcm", { file: %s });
  let same = true;
  for (let i = 0; i < ref.length; i++) if (s.all[i] !== ref[i]) { same = false; break; }
  return { pcm: s.all, same: same };
}
const a = viaWorker(''), b = viaWorker(', shapeFrac: 0');
let diff = 0; for (let i = 0; i < a.pcm.length; i++) if (a.pcm[i] !== b.pcm[i]) diff++;
out({ aSame: a.same, bSame: b.same, diff: diff });
""" % (json.dumps(FILE), json.dumps(FILE)))
    assert r["aSame"] and r["bSame"]
    assert r["diff"] > 0            # shapeFrac 0 (Rechteck wie Dream) ändert die Samples


def test_start_command_unchanged():
    r = _run("""
const w = makeWorker();
w.send("{ cmd: 'start', pcm: Int16Array.from({ length: 1000 }, (_, i) => i - 500).buffer }");
w.run(10000);
const s = summary(w);
let ok = s.all.length === 1280;
for (let i = 0; i < 1280; i++) if (s.all[i] !== (i < 1000 ? i - 500 : 0)) ok = false;
out({ types: s.types, ok: ok, imported: w.st.imported });
""")
    assert r["types"] == ["block"] * 4 + ["done"]
    assert r["ok"]
    assert r["imported"] == ["sstv-image.js"]   # ohne 'drm' keine DRM-Module

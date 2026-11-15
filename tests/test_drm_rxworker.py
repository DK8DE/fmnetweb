"""drm-rx-worker.js in Node mit Fake-self/importScripts: Eine Ausnahme im Empfänger legt den Worker nicht still,
sondern verwirft den Zustand und meldet {type: 'error'} (Final-Review M1)."""
from __future__ import annotations

import json

from tests.drm_js import DRM_MODULES
from tests.sstv_js import STATIC, run_js

WORKER = (STATIC / "drm/drm-rx-worker.js").read_text(encoding="utf-8")

BODY = r"""
const posted = [];
let resets = 0, throwNext = 0;
const P = FMNW_DRM_RX.DrmRx.prototype, push0 = P.push, reset0 = P.reset;
P.push = function (pcm) { if (throwNext) { throwNext--; throw new Error('kaputt'); } return push0.call(this, pcm); };
P.reset = function () { resets++; return reset0.call(this); };
const timers = [];
globalThis.self = globalThis;
globalThis.importScripts = () => {};
globalThis.postMessage = (m) => posted.push(m);
const realSetInterval = setInterval;
globalThis.setInterval = (f) => { timers.push(f); return 0; };
(0, eval)(@@W@@);
globalThis.setInterval = realSetInterval;
const r0 = resets;
throwNext = 1;
self.onmessage({ data: { cmd: 'pcm', buf: new Int16Array(320).buffer } });     // wirft: abgefangen
const afterErr = { resets: resets - r0, posted: posted.slice() };
self.onmessage({ data: { cmd: 'pcm', buf: new Int16Array(320).buffer } });     // läuft weiter
self.onmessage({ data: { cmd: 'reset', seq: 7 } });
out({ afterErr: afterErr, last: posted[posted.length - 1], n: posted.length });
"""


def test_worker_catches_exception_and_resets():
    r = run_js(BODY.replace("@@W@@", json.dumps(WORKER)), *DRM_MODULES)
    assert r["afterErr"]["resets"] == 1
    assert r["afterErr"]["posted"] == [{"type": "error", "text": "kaputt"}]
    assert r["last"] == {"type": "reset", "seq": 7}
    assert r["n"] == 2

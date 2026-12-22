"""Empfangsteil von sstv.js in Node mit Fake-DOM und Fake-FMNW: Der analoge Empfang, „SSTV-Töne stumm“ und die
Statuszeile laufen auch ohne sstv-drm.js (Final-Review I1); ein abgestürzter EasyPal-Worker wird begrenzt oft neu
gestartet (Final-Review M1)."""
from __future__ import annotations

import json

import pytest

from tests.sstv_js import STATIC, run_js

SRC = (STATIC / "sstv.js").read_text(encoding="utf-8")
RX_BLOCK = "'use strict';\n" + SRC[SRC.index("/* --- Empfang"):]

# Fake-Umgebung; danach wird RX_BLOCK ausgewertet. opts.drm: sstv-drm.js geladen, opts.worker: Fake-Worker
HARNESS_JS = r"""
function harness(opts) {
  const o = opts || {};
  const log = { status: [], mute: [], gallery: [], workers: [] };
  const handlers = {};
  let state = null;
  const els = {};
  function el(id) {
    if (!els[id]) {
      const cls = new Set(), lis = {};
      els[id] = {
        id: id, style: {}, checked: false, width: 0, height: 0, src: '',
        _text: '',
        get textContent() { return this._text; },
        set textContent(t) { this._text = t; if (id === 'sstv-rx-status') log.status.push(t); },
        classList: { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c),
                     toggle: (c, on) => { if (on === undefined ? !cls.has(c) : on) cls.add(c); else cls.delete(c); } },
        addEventListener: (ev, fn) => { lis[ev] = fn; }, _fire: (ev) => lis[ev] && lis[ev]({}),
        getContext: () => ({ fillStyle: '', fillRect() {}, putImageData() {} }),
      };
    }
    return els[id];
  }
  globalThis.window = globalThis;
  globalThis.document = { getElementById: el };
  globalThis.ImageData = function (d, w, h) { this.data = d; this.width = w; this.height = h; };
  globalThis.localStorage = { getItem: (k) => (k === 'fmnw-sstv-mute' && o.mute ? '1' : null), setItem() {} };
  globalThis.addEventListener = () => {};
  globalThis.FMNW = {
    on: (n, fn) => { (handlers[n] = handlers[n] || []).push(fn); },
    state: () => state,
    muteRx: (kind, on) => log.mute.push([kind, on]),
  };
  globalThis.FMNW_SSTV = {
    onSstvTg: (s) => !!s && s.tg === 26599,
    incomingHint() {},
    addToGallery: (e) => { log.gallery.push({ mode: e.mode, call: e.call, partial: e.partial }); return Promise.resolve({ id: 1 }); },
    save() {},
  };
  if (!o.drm) delete globalThis.FMNW_SSTV_DRM;
  if (o.worker) {
    globalThis.Worker = function (url) {
      this.url = url; this.msgs = []; this.terminated = false;
      this.postMessage = (m) => this.msgs.push(m);
      this.terminate = () => { this.terminated = true; };
      log.workers.push(this);
    };
  } else {
    delete globalThis.Worker;
  }
  const emit = (n, v) => { for (const fn of handlers[n] || []) fn(v); };
  return {
    log: log, el: el,
    setState: (s) => { state = s; emit('state', s); },
    audio: (pcm) => emit('audio', pcm),
  };
}
"""


def run_rx(body: str, drm: bool):
    mods = ["modes", "enc", "dec"] + (["sstv_drm"] if drm else [])
    return run_js(HARNESS_JS + body.replace("@@RX@@", json.dumps(RX_BLOCK)), *mods, timeout=300)


ANALOG_JS = r"""
const h = harness({ mute: true, drm: @@DRM@@, worker: @@DRM@@ });
(0, eval)(@@RX@@);
const errors = [];
h.setState({ tg: 26599, talker: { call: 'DL1ABC', elapsed_s: 0 }, tx: null });
const pcm = enc('robot36');
let mutedDuring = false;
for (let i = 0; i < pcm.length; i += 320) {
  try { h.audio(pcm.slice(i, i + 320)); } catch (e) { errors.push(String(e)); }
  if (i === 320 * 400) mutedDuring = h.log.mute.length > 0 && h.log.mute[h.log.mute.length - 1][1] === true;
}
h.setState({ tg: 26599, talker: null, tx: null });
await new Promise((r) => setTimeout(r, 800));   // Nachlauf der Stummschaltung (rx_buffer_ms 120 + 300)
const st = h.log.status;
out({ errors: errors, gallery: h.log.gallery, started: st.some((t) => t.startsWith('Empfang Robot36')),
      last: st[st.length - 1], mutedDuring: mutedDuring, lastMute: h.log.mute[h.log.mute.length - 1],
      hasDrm: typeof FMNW_SSTV_DRM !== 'undefined' });
"""


@pytest.mark.parametrize("drm", [False, True], ids=["ohne-sstv-drm", "mit-sstv-drm"])
def test_analog_receive_without_easypal_view(drm):
    r = run_rx(ANALOG_JS.replace("@@DRM@@", "true" if drm else "false"), drm)
    assert r["hasDrm"] is drm
    assert r["errors"] == []
    assert r["started"]
    assert r["last"].startswith("Empfangen: Robot36")
    assert r["gallery"] == [{"mode": "robot36", "call": "DL1ABC", "partial": False}]
    assert r["mutedDuring"]                  # „SSTV-Töne stumm“ greift während des Bildes
    assert r["lastMute"] == ["sstv", False]  # und gibt danach wieder frei


MONITOR_JS = r"""
const h = harness({ mute: true, drm: false, worker: false });
(0, eval)(@@RX@@);
h.setState({ tg: 262, talker: null, tx: null,
             sstv: { tgs: [26599, 265990], activity: { 26599: null, 265990: { call: 'DL1ABC' } } } });
const pcm = enc('robot36');
let mutedDuring = false;
for (let i = 0; i < pcm.length; i += 320) {
  h.audio(pcm.slice(i, i + 320));
  if (i === 320 * 400) mutedDuring = h.log.mute.length > 0 && h.log.mute[h.log.mute.length - 1][1] === true;
}
h.setState({ tg: 262, talker: null, tx: null,
             sstv: { tgs: [26599, 265990], activity: { 26599: null, 265990: null } } });
await new Promise((r) => setTimeout(r, 800));
const st = h.log.status;
out({ started: st.some((t) => t.startsWith('Empfang Robot36')),
      gallery: h.log.gallery, mutedDuring: mutedDuring,
      lastMute: h.log.mute[h.log.mute.length - 1] });
"""


def test_mute_while_other_tg_selected():
    r = run_rx(MONITOR_JS.replace("@@DRM@@", "false"), False)
    assert r["started"]
    assert r["gallery"] == [{"mode": "robot36", "call": "DL1ABC", "partial": False}]
    assert r["mutedDuring"]
    assert r["lastMute"] == ["sstv", False]


RESTART_JS = r"""
const h = harness({ drm: true, worker: true });
let now = 1e12;
Date.now = () => now;
(0, eval)(@@RX@@);
h.setState({ tg: 26599, talker: null, tx: null });
const counts = [h.log.workers.length];
// zwei Absturzarten: gemeldete Ausnahme und onerror
for (let k = 0; k < 4; k++) {
  const w = h.log.workers[h.log.workers.length - 1];
  if (k % 2) w.onerror({ preventDefault() {} }); else w.onmessage({ data: { type: 'error', text: 'x' } });
  counts.push(h.log.workers.length);
}
const afterLimit = h.log.status[h.log.status.length - 1];
h.setState({ tg: 26599, talker: null, tx: null });   // gesperrt: auch ein neuer state startet keinen Worker
counts.push(h.log.workers.length);
const terminated = h.log.workers.every((w) => w.terminated);
// Neustart schickt zuerst ein reset mit Folgenummer
const firstMsg = h.log.workers[1].msgs[0];
out({ counts: counts, afterLimit: afterLimit, terminated: terminated, firstMsg: firstMsg });
"""


def test_drm_worker_restarts_limited():
    r = run_rx(RESTART_JS, True)
    assert r["counts"] == [1, 2, 3, 4, 4, 4]
    assert r["afterLimit"] == "EasyPal-Empfang ausgefallen"
    assert r["terminated"]
    assert r["firstMsg"]["cmd"] == "reset"


WINDOW_JS = r"""
const h = harness({ drm: true, worker: true });
let now = 1e12;
Date.now = () => now;
(0, eval)(@@RX@@);
h.setState({ tg: 26599, talker: null, tx: null });
const crash = () => h.log.workers[h.log.workers.length - 1].onmessage({ data: { type: 'error', text: 'x' } });
crash(); crash(); crash();          // drei Neustarts verbraucht
now += 11 * 60 * 1000;              // nach 11 min ist das Fenster leer
crash();
out({ workers: h.log.workers.length, last: h.log.status[h.log.status.length - 1] });
"""


def test_drm_worker_restart_window():
    r = run_rx(WINDOW_JS, True)
    assert r["workers"] == 5
    assert r["last"] == "EasyPal-Empfang neu gestartet"

"""EasyPal-Empfang in der SSTV-Ansicht: Abgrenzung analog ↔ HamDRM, Sprache, Stummschaltung und die Anzeige-Logik
sstv-drm.js (createDrmView) mit Fake-Abhängigkeiten. Anti-Ziele aus Spec §4: kein analoges Bild aus einem DRM-Signal,
keine DRM-Datei aus einem analogen Bild, kein unvollständiges Bild in der Galerie (Review Focus 5: Sprache)."""
from __future__ import annotations

import functools
import json
import os
import tempfile

import pytest

from tests import drm_js
from tests.drm_js import PROFILE_DEFAULT, payload, run_drm, tx_pcm
from tests.sstv_js import run_js

RATE = 16000


def _prof(mode, so, qam, long_il=True, prot=0):
    return {"mode": mode, "so": so, "qam": qam, "prot": prot, "longIl": long_il}


@functools.lru_cache(maxsize=None)
def std_tx(rs: int = 2) -> bytes:
    return tx_pcm(payload(10000, 1), PROFILE_DEFAULT, rs)


def _with_pcm(pcm: bytes, fn):
    """Legt pcm in eine Temp-Datei; fn(js_load) bekommt JS, das daraus `pcm` (Int16Array) macht."""
    fd, path = tempfile.mkstemp(suffix=".pcm")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(pcm)
        return fn("const _b = require('fs').readFileSync(%s);"
                  "const pcm = new Int16Array(_b.buffer, _b.byteOffset, _b.length >> 1);" % json.dumps(path))
    finally:
        os.unlink(path)


# Fake-Abhängigkeiten der Anzeige: alles wird protokolliert. decodeImage lehnt mit reject=true ab.
VIEW_JS = r"""
function fakeView(opts) {
  const o = opts || {}, log = { status: [], card: [], info: [], progress: [], draw: [], gallery: [], busy: [] };
  const deps = {
    status: (t) => log.status.push(t), showCard: (on) => log.card.push(on), setInfo: (i) => log.info.push(i),
    setProgress: (g, t) => log.progress.push([g, t]),
    decodeImage: (b) => o.reject ? Promise.reject(new Error('kaputt')) : Promise.resolve({ width: 320, height: 240, rgba: new Uint8ClampedArray(320 * 240 * 4) }),
    draw: (rgba, w, h) => log.draw.push([w, h]), addToGallery: (e) => { const c = Object.assign({}, e); delete c.rgba; log.gallery.push(c); return Promise.resolve({ id: 1 }); },
    tg: () => 265990, busy: (on) => log.busy.push(on),
  };
  const v = FMNW_SSTV_DRM.createDrmView(deps);
  return { v: v, log: log };
}
const tick = () => new Promise((r) => setTimeout(r, 0));
const PROF = { mode: 'B', so: 1, qam: 16, prot: 0, longIl: true };
"""


def run_view(body: str, timeout: float = 300):
    return run_js(drm_js.TX_HELPERS_JS + drm_js.RX_HELPERS_JS + VIEW_JS + body,
                  *drm_js.DRM_MODULES, "sstv_drm", timeout=timeout)


# --- Abgrenzung analog ↔ DRM ---

@pytest.mark.parametrize("prof", [PROFILE_DEFAULT, _prof("A", 1, 64)], ids=["B-16QAM", "A-64QAM"])
def test_drm_signal_no_analog_image(prof):
    """60 s HamDRM im analogen Decoder: kein Start, kein Bild."""
    pcm = (std_tx() if prof is PROFILE_DEFAULT else tx_pcm(payload(16000, 2), prof, 2))[:2 * 60 * RATE]
    assert len(pcm) >= 2 * 50 * RATE
    r = _with_pcm(pcm, lambda load: run_js(load + "const r = decodeAll(pcm); out({starts: r.starts, done: r.done.length});",
                                           "modes", "enc", "dec", timeout=600))
    assert r["starts"] == []
    assert r["done"] == 0


@pytest.mark.parametrize("mode", ["martin1", "robot36", "scottie1", "pd120", "bw8"])
def test_analog_no_drm_file(mode):
    r = run_drm("const res = rxAll(enc(%r)); out({types: res.evs.map((e) => e.type), active: res.activeSeen});" % mode,
                timeout=600, extra=("modes", "enc"))
    assert "sync" not in r["types"]
    assert "file" not in r["types"]
    assert not r["active"]


# Pseudo-Sprache: harmonische Reihe 120 Hz … 3 kHz mit schwankender Grundfrequenz, Silben-Hüllkurve 4 Hz, Pausen
SPEECH_JS = r"""
function pseudoSpeech(seconds, seed) {
  const r = rng(seed), n = Math.round(seconds * 16000), o = new Int16Array(n);
  let ph = 0, f0 = 120, tilt = 1;
  for (let i = 0; i < n; i++) {
    if (i % 1600 === 0) { f0 = 120 + 60 * r(); tilt = 0.6 + 0.8 * r(); }
    const t = i / 16000, syl = Math.max(0, Math.sin(2 * Math.PI * 4 * t));
    const pause = (Math.floor(t / 1.5) % 4) === 3;                       // jede vierte 1,5-s-Phase Pause
    ph += 2 * Math.PI * f0 / 16000;
    let y = 0;
    for (let k = 1; k * f0 <= 3000; k++) y += Math.sin(k * ph + k * k) / Math.pow(k, tilt);
    o[i] = Math.round((pause ? 0 : syl) * 3000 * y + (r() - 0.5) * 60);
  }
  return o;
}
"""

SPEECH_VIEW_JS = r"""
const res = rxAll(pcm);
const { v, log } = fakeView();
for (const e of res.evs) v.onEvent(e);
await tick();
out({ types: res.evs.map((e) => e.type), active: res.activeSeen, card: log.card, viewActive: v.active });
"""


def _check_quiet(r):
    assert "sync" not in r["types"], r["types"]
    assert not r["active"]
    assert True not in r["card"]
    assert not r["viewActive"]


def test_speech_like_no_sync():
    """Review Focus 5: Sprache auf der SSTV-TG, direkt und über Opus voice: kein Sync, nie aktiv, keine Karte."""
    _check_quiet(run_view(SPEECH_JS + "const pcm = pseudoSpeech(60, 3);" + SPEECH_VIEW_JS, timeout=600))
    raw = drm_js.run_drm_bytes(SPEECH_JS + "outBytes(pseudoSpeech(60, 3));")
    voiced = drm_js.opus(raw, "voice")
    _check_quiet(_with_pcm(voiced, lambda load: run_view(load + SPEECH_VIEW_JS, timeout=600)))


# --- Anzeige (Fake-Abhängigkeiten) ---

def test_view_complete_to_gallery():
    r = run_view(r"""
const { v, log } = fakeView();
v.onEvent({ type: 'sync', profile: PROF, snrDb: 21.3 });
const busyAtSync = v.busy;
v.onEvent({ type: 'fac', profile: PROF, callsign: 'DL1ABC', snrDb: 21.3 });
v.onEvent({ type: 'segment', tid: 7, name: 'X.jpg', got: 12, total: 120, rs: 2 });
const segStatus = log.status[log.status.length - 1];
v.onEvent({ type: 'segment', tid: 7, name: 'X.jpg', got: 3, total: 0, rs: 0 });
const unknownStatus = log.status[log.status.length - 1];
await v.onEvent({ type: 'file', tid: 7, name: 'X.jpg', ext: 'jpg', bytes: new Uint8Array([0xff, 0xd8, 0xff]), rs: 2,
                  callsign: 'DL1ABC', profile: PROF });
await tick();
const cardAfterFile = log.card.slice();
v.onEvent({ type: 'active', on: false });
out({ log: log, busyAtSync: busyAtSync, busyEnd: v.busy, segStatus: segStatus, unknownStatus: unknownStatus,
      cardAfterFile: cardAfterFile });
""")
    log = r["log"]
    assert len(log["gallery"]) == 1
    g = log["gallery"][0]
    assert g["mode"] == "easypal" and g["partial"] is False and g["sent"] is False
    assert g["tg"] == 265990 and g["call"] == "DL1ABC" and g["width"] == 320 and g["height"] == 240
    assert g["ts"] > 1.7e9
    assert log["draw"] == [[320, 240]]
    assert r["segStatus"] == "EasyPal · DL1ABC · Segmente 12/120"
    assert r["unknownStatus"] == "EasyPal · DL1ABC · Segmente 3/?"
    assert log["status"][-1] == "Empfangen: EasyPal · DL1ABC"
    assert r["busyAtSync"] is True and r["busyEnd"] is False
    assert r["cardAfterFile"] == [True]
    assert log["card"] == [True, False]
    assert log["info"][-1]["callsign"] == "DL1ABC" and log["info"][-1]["profile"]["qam"] == 16
    assert log["progress"] == [[0, 0], [12, 120], [3, 0]]


def test_view_incomplete_no_gallery():
    r = run_view(r"""
const { v, log } = fakeView();
v.onEvent({ type: 'sync', profile: PROF, snrDb: 15 });
v.onEvent({ type: 'segment', tid: 3, name: 'P.jpg', got: 40, total: 120, rs: 0 });
v.onEvent({ type: 'incomplete', tid: 3, name: 'P.jpg', got: 40, total: 120 });
v.onEvent({ type: 'active', on: false });
await tick();
out(log);
""")
    assert r["gallery"] == []
    assert r["draw"] == []
    assert r["status"][-1] == "EasyPal-Bild unvollständig (40/120 Segmente)"
    assert r["card"] == [True, False]


def test_view_broken_no_gallery():
    r = run_view(r"""
const { v, log } = fakeView({ reject: true });
v.onEvent({ type: 'sync', profile: PROF, snrDb: 15 });
v.onEvent({ type: 'active', on: false });          // Datei läuft noch nicht: Karte zu
v.onEvent({ type: 'sync', profile: PROF, snrDb: 15 });
const p = v.onEvent({ type: 'file', tid: 3, name: 'B.jpg', ext: 'jpg', bytes: new Uint8Array([1, 2]), rs: 0, callsign: 'DL1ABC', profile: PROF });
v.onEvent({ type: 'active', on: false });          // Dekodieren läuft: Karte bleibt bis zum Ergebnis
const cardWhileDecoding = log.card.slice();
await p; await tick();
out({ log: log, cardWhileDecoding: cardWhileDecoding });
""")
    log = r["log"]
    assert log["gallery"] == [] and log["draw"] == []
    assert log["status"][-1].startswith("EasyPal-Bild nicht lesbar")
    assert "B.jpg" in log["status"][-1]
    assert r["cardWhileDecoding"] == [True, False, True]
    assert log["card"] == [True, False, True, False]


def test_view_lost_hybrid_and_reset():
    r = run_view(r"""
const { v, log } = fakeView();
v.onEvent({ type: 'sync', profile: PROF, snrDb: 15 });
v.onEvent({ type: 'active', on: true });
v.onEvent({ type: 'ignored', reason: 'hybrid', name: 'H.jpg' });
const hybrid = log.status[log.status.length - 1];
v.onEvent({ type: 'fac', profile: PROF, callsign: 'DL1ABC', snrDb: 15 });
v.onEvent({ type: 'ignored', reason: 'duplicate', name: 'H.jpg' });
const dup = log.status[log.status.length - 1];
v.onEvent({ type: 'lost' });
const lost = log.status[log.status.length - 1];
const activeAfterLost = v.active;
v.onEvent({ type: 'sync', profile: PROF, snrDb: 15 });
const p = v.onEvent({ type: 'file', tid: 3, name: 'R.jpg', ext: 'jpg', bytes: new Uint8Array([0xff, 0xd8, 0xff]), rs: 2, callsign: 'DL1ABC', profile: PROF });
v.reset();                                          // TG-Wechsel während des Dekodierens: kein Bild, kein Eintrag
const activeAfterReset = v.active, busyAfterReset = v.busy;
await p; await tick();
out({ log: log, hybrid: hybrid, dup: dup, lost: lost, activeAfterLost: activeAfterLost,
      activeAfterReset: activeAfterReset, busyAfterReset: busyAfterReset });
""")
    assert r["hybrid"] == "EasyPal-Hybrid wird nicht unterstützt"
    assert r["dup"] == "EasyPal · DL1ABC · Bild schon empfangen"   # Wiederholung: kein zweiter Eintrag
    assert r["lost"] == "EasyPal: Signal verloren, suche …"
    assert r["activeAfterLost"] is False and r["activeAfterReset"] is False and r["busyAfterReset"] is False
    assert r["log"]["gallery"] == [] and r["log"]["draw"] == []
    assert r["log"]["card"][-1] is False


def test_partial_never_file_end_to_end():
    """Echte DrmRx ohne RS, Einstieg bei 50 %, end(): 'incomplete', kein 'file', kein Galerie-Eintrag."""
    pcm = drm_js.join(std_tx(rs=0), 0.5)
    r = _with_pcm(pcm, lambda load: run_view(load + r"""
const res = rxAll(pcm);
const { v, log } = fakeView();
for (const e of res.evs) await v.onEvent(e);
await tick();
out({ types: res.evs.map((e) => e.type), log: log });
"""))
    assert "incomplete" in r["types"]
    assert "file" not in r["types"]
    assert r["log"]["gallery"] == []
    assert r["log"]["status"][-1].startswith("EasyPal-Bild unvollständig (")


def test_active_for_mute():
    """.active (Stummschaltung) ist wahr ab 'sync' bis zum Signalende und spätestens 2,5 s danach falsch (ohne end())."""
    sig = std_tx()[:2 * 40 * RATE]
    pcm = sig + bytes(2 * 4 * RATE)
    r = _with_pcm(pcm, lambda load: run_drm(load + r"""
const sigEnd = %d; let pos = 0, syncAt = -1; const act = [];
const rx = new FMNW_DRM_RX.DrmRx({ now: () => pos / 16, onEvent: (e) => { if (e.type === 'sync' && syncAt < 0) syncAt = pos; } });
for (let i = 0; i < pcm.length; i += 320) { const c = pcm.subarray(i, i + 320); pos += c.length; rx.push(c); act.push([pos, rx.active]); }
const between = act.filter(([p]) => syncAt >= 0 && p >= syncAt && p <= sigEnd);
const offAt = act.find(([p, a]) => p > sigEnd && !a);
out({ syncAt: syncAt, allOn: between.every(([, a]) => a), n: between.length, offAt: offAt ? offAt[0] : null });
""" % (len(sig) // 2)))
    assert r["syncAt"] > 0 and r["n"] > 100
    assert r["allOn"]
    assert r["offAt"] is not None and r["offAt"] - len(sig) // 2 <= 2.5 * RATE

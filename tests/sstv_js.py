"""Hilfen für die SSTV-Tests: JavaScript-Module per Node, Testbild, Bildvergleich."""
from __future__ import annotations

import json
import random
import shutil
import subprocess
from pathlib import Path
from typing import Any, List

import pytest

from fmnetweb import opus

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "fmnetweb/static"
NODE = shutil.which("node")
if NODE and NODE.startswith("/mnt/"):
    NODE = None   # Windows-Node unter WSL kann /mnt-Pfade nicht laden

# Reihenfolge wie im Browser; jedes Modul legt sein globales Objekt an.
MODULES = {
    "modes": "sstv-modes.js",
    "enc": "sstv-encode.js",
    "dec": "sstv-decode.js",
    "img": "sstv-image.js",
    "sstv_drm": "sstv-drm.js",
    "sstv_drm_tx": "sstv-drm-tx.js",
}
GLOBALS = {"modes": "FMNW_SSTV_MODES", "enc": "FMNW_SSTV_ENC",
           "dec": "FMNW_SSTV_DEC", "img": "FMNW_SSTV_IMG", "sstv_drm": "FMNW_SSTV_DRM",
           "sstv_drm_tx": "FMNW_SSTV_DRMTX"}

# EasyPal/HamDRM-Module unter static/drm/ (Schlüssel = Kurzname, Ladereihenfolge
# bestimmt der Aufrufer, siehe tests/drm_js.py). Nicht jede Datei gibt es von Anfang an;
# geladen wird nur, was ein Test anfordert.
_DRM = {
    "drm_tables": ("drm-tables.js", "TABLES"), "drm_fft": ("drm-fft.js", "FFT"),
    "drm_resample": ("drm-resample.js", "RESAMPLE"), "drm_crc": ("drm-crc.js", "CRC"),
    "drm_conv": ("drm-conv.js", "CONV"), "drm_interleave": ("drm-interleave.js", "IL"),
    "drm_fac": ("drm-fac.js", "FAC"), "drm_mlc": ("drm-mlc.js", "MLC"),
    "drm_ofdm_tx": ("drm-ofdm-tx.js", "OFDM_TX"), "drm_rs": ("drm-rs.js", "RSC"),
    "drm_mot_tx": ("drm-mot-tx.js", "MOTTX"), "drm_tx": ("drm-tx.js", "TX"),
    "drm_acquire": ("drm-acquire.js", "ACQ"), "drm_track": ("drm-track.js", "TRACK"),
    "drm_chanest": ("drm-chanest.js", "CHANEST"), "drm_frame": ("drm-frame.js", "FRAME"),
    "drm_mot_rx": ("drm-mot-rx.js", "MOT_RX"), "drm_rx": ("drm-rx.js", "RX"),
    "drm_image": ("drm-image.js", "IMG"),
}
for _k, (_f, _g) in _DRM.items():
    MODULES[_k] = "drm/" + _f
    GLOBALS[_k] = "FMNW_DRM_" + _g

# Testbild als JS-Funktion, damit Python und Node dasselbe Bild haben.
TEST_IMAGE_JS = r"""
function testImage(w, h) {
  const bars = [[255,255,255],[255,255,0],[0,255,255],[0,255,0],
                [255,0,255],[255,0,0],[0,0,255],[0,0,0]];
  const d = new Uint8ClampedArray(w * h * 4);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      let c;
      if (y < h / 2) c = bars[Math.floor(x * 8 / w)];
      else if (y < h * 3 / 4) { const g = Math.round(x * 255 / (w - 1)); c = [g, g, g]; }
      else c = x < w / 2 ? [0, 0, 0] : [255, 255, 255];
      const i = (y * w + x) * 4;
      d[i] = c[0]; d[i + 1] = c[1]; d[i + 2] = c[2]; d[i + 3] = 255;
    }
  }
  return d;
}
"""


# Signalbearbeitung für die Tests (deterministisch).
HELPERS_JS = r"""
function rng(seed) { let s = seed >>> 0; return () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; }; }
function concat(...arrs) { let n = 0; for (const a of arrs) n += a.length;
  const o = new Int16Array(n); let k = 0; for (const a of arrs) { o.set(a, k); k += a.length; } return o; }
// Sendertakt um factor schneller: out[n] = x(n * factor), linear interpoliert
function resample(pcm, factor) { const n = Math.floor((pcm.length - 1) / factor);
  const o = new Int16Array(n); for (let i = 0; i < n; i++) { const t = i * factor; const k = Math.floor(t);
  const f = t - k; o[i] = Math.round(pcm[k] * (1 - f) + pcm[Math.min(k + 1, pcm.length - 1)] * f); } return o; }
// Entfernt zufällig Anteil p der 320-Sample-Blöcke (ohne Ersatz)
function dropBlocks(pcm, p, seed) { const r = rng(seed); const parts = [];
  for (let i = 0; i < pcm.length; i += 320) if (r() >= p) parts.push(pcm.subarray(i, i + 320));
  return concat(...parts); }
function noise(seconds, dbfs, seed) { const r = rng(seed); const n = Math.round(seconds * 16000);
  const a = 32767 * Math.pow(10, dbfs / 20) * Math.sqrt(3); const o = new Int16Array(n);
  for (let i = 0; i < n; i++) o[i] = Math.round((r() * 2 - 1) * a); return o; }
// Töne {f, ms} als PCM (z. B. ein VIS mit beliebigem Code)
function tones(segs) { let n = 0; for (const s of segs) n += Math.round(s.ms * 16); const o = new Int16Array(n);
  let k = 0, ph = 0; for (const s of segs) { const m = Math.round(s.ms * 16);
  for (let i = 0; i < m; i++) { ph += 2 * Math.PI * s.f / 16000; o[k++] = Math.round(0.3 * 32767 * Math.sin(ph)); } } return o; }
// Späteinstieg erlaubt, Lage unbekannt
const blindLineAt = { add: () => {}, fn: () => NaN };
function img(mode) { const m = FMNW_SSTV_MODES.MODES[mode]; return testImage(m.width, m.height); }
const imgOf = img;
function enc(mode) { return FMNW_SSTV_ENC.encode(mode, img(mode)); }
// Später Einstieg: Periode aus der wahren Zeit seit Sendebeginn (skipMs abgeschnitten, errMs Fehler)
function lateLineAt(skipMs, errMs) { let pushed = 0;
  return { add: (n) => { pushed += n; },
           fn: (mode, ageMs) => FMNW_SSTV_MODES.periodAtTime(mode, skipMs + pushed / 16 - ageMs + (errMs || 0)) }; }
function decodeAll(pcm, opts) { const o = opts || {}; const blk = o.block || 320; const res = []; const starts = [];
  const lines = []; const late = o.late || null;
  const d = new FMNW_SSTV_DEC.Decoder({ onStart: (i) => { starts.push(i.mode.id); lines.push(i.y0); },
    onDone: (r) => res.push(r), lineAt: late ? late.fn : undefined });
  for (let i = 0; i < pcm.length; i += blk) { const c = pcm.subarray(i, i + blk); if (late) late.add(c.length); d.push(c); }
  d.finish();   // Sender fertig (talker_stop)
  if (o.then) { for (let i = 0; i < o.then.length; i += blk) d.push(o.then.subarray(i, i + blk)); d.finish(); }
  return { starts: starts, lines: lines, done: res.map((r) => ({ mode: r.mode.id, partial: r.partial,
    firstLine: r.firstLine, slantPpm: r.slantPpm, blind: !!r.blind,
    width: r.width, height: r.height, rgba: Buffer.from(r.rgba.buffer, r.rgba.byteOffset, r.rgba.byteLength).toString('base64') })) }; }
"""


def decode(body: str, timeout: float = 300) -> dict:
    """body liefert per out(decodeAll(...)) das Ergebnis; rgba wird zu bytes."""
    import base64
    r = run_js(body, "modes", "enc", "dec", timeout=timeout)
    for d in r["done"]:
        d["rgba"] = base64.b64decode(d["rgba"])
    return r


def _prelude(mods: List[str]) -> str:
    lines = []
    for m in mods:
        lines.append("globalThis.%s = require(%s);"
                     % (GLOBALS[m], json.dumps(str(STATIC / MODULES[m]))))
    return "\n".join(lines) + "\n" + TEST_IMAGE_JS + HELPERS_JS


def _run(body: str, mods: List[str], timeout: float) -> bytes:
    if not NODE:
        pytest.skip("node nicht installiert")
    script = _prelude(mods) + "\n(async () => {\n" + body + "\n})().catch(e => " \
        "{ console.error(e && e.stack || e); process.exit(1); });"
    r = subprocess.run([NODE, "--max-old-space-size=2048", "-e", script],
                       capture_output=True, timeout=timeout)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    return r.stdout


def run_js(body: str, *mods: str, timeout: float = 120) -> Any:
    """Führt body aus; body gibt sein Ergebnis mit out(wert) als JSON aus."""
    body = "const out = (v) => process.stdout.write(JSON.stringify(v));\n" + body
    return json.loads(_run(body, list(mods) or ["modes"], timeout))


def run_js_bytes(body: str, *mods: str, timeout: float = 120) -> bytes:
    """Wie run_js, aber body schreibt Binärdaten mit outBytes(typedArray)."""
    body = ("const outBytes = (a) => process.stdout.write(Buffer.from(a.buffer, "
            "a.byteOffset, a.byteLength));\n" + body)
    return _run(body, list(mods) or ["modes"], timeout)


def test_image(w: int, h: int) -> bytes:
    return run_js_bytes("outBytes(testImage(%d, %d));" % (w, h))


test_image.__test__ = False  # kein pytest-Test


_ref: dict = {}
_table: dict = {}


def info(mode: str) -> dict:
    """Modusdaten aus sstv-modes.js (Größe, Perioden, Farbraum)."""
    if not _table:
        _table.update(run_js("""const o = {};
          for (const m of Object.values(FMNW_SSTV_MODES.MODES))
            o[m.id] = { w: m.width, h: m.height, rows: m.rows, lines: m.lines,
                        lineMs: m.lineMs, color: m.color };
          out(o);"""))
    return _table[mode]


def size(mode: str) -> tuple:
    return info(mode)["w"], info(mode)["h"]


def ref(mode: str) -> bytes:
    """Testbild; bei Schwarzweiß-Modi die Helligkeit wie im Encoder."""
    if mode not in _ref:
        im = test_image(*size(mode))
        if info(mode)["color"] == "mono":
            g = bytearray(im)
            for i in range(0, len(g), 4):
                v = round(0.299 * im[i] + 0.587 * im[i + 1] + 0.114 * im[i + 2])
                g[i] = g[i + 1] = g[i + 2] = v
            im = bytes(g)
        _ref[mode] = im
    return _ref[mode]


def mean_abs_diff(a: bytes, b: bytes) -> float:
    """Mittlere absolute Abweichung über R, G, B (Alpha ignoriert)."""
    assert len(a) == len(b)
    tot = 0
    n = 0
    for i in range(0, len(a), 4):
        tot += abs(a[i] - b[i]) + abs(a[i + 1] - b[i + 1]) + abs(a[i + 2] - b[i + 2])
        n += 3
    return tot / n


def edge_columns(rgba: bytes, w: int, h: int) -> List[int]:
    """Spalte des Schwarz→Weiß-Übergangs je Zeile im unteren Viertel."""
    cols = []
    for y in range(h * 3 // 4 + 2, h - 1):
        row = rgba[y * w * 4:(y + 1) * w * 4]
        lum = [(row[i] + row[i + 1] + row[i + 2]) / 3 for i in range(0, len(row), 4)]
        best = max(range(1, w), key=lambda x: lum[x] - lum[x - 1])
        cols.append(best)
    return cols


# Opus-Sendeprofile und der echte Opus-Weg (wie Linux-PC -> Reflektor -> Linux-PC) für die Qualitäts- und DRM-Tests:
# 20-ms-Rahmen kodieren und wieder dekodieren, verlorene Rahmen per PLC wie auf dem Linux-PC.
PROFILES = {
    "voice": dict(application=opus.OPUS_APPLICATION_VOIP, bitrate=opus.BITRATE),
    "sstv": dict(application=opus.OPUS_APPLICATION_AUDIO, bitrate=opus.SSTV_BITRATE),
}


def through_opus(pcm: bytes, profile: str, loss: float = 0.0, seed: int = 1) -> bytes:
    enc = opus.OpusEncoder(**PROFILES[profile])
    dec = opus.OpusDecoder()
    rnd = random.Random(seed)
    out = bytearray()
    n = len(pcm) // 640 * 640
    for i in range(0, n, 640):
        pkt = enc.encode(pcm[i:i + 640])
        if loss and rnd.random() < loss:
            out += dec.decode_lost(320)
        else:
            out += dec.decode(pkt)
    return bytes(out)

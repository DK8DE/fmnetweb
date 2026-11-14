"""Hilfen für die EasyPal/HamDRM-Tests: DRM-Module per Node laden (über tests/sstv_js.py)."""
from __future__ import annotations

import json
import math
import os
import random
import struct
import tempfile
from typing import Any

import pytest

from tests import sstv_js
from tests.sstv_js import ROOT, run_js, run_js_bytes

# Ladereihenfolge der Schlüssel aus sstv_js.MODULES. Spätere Tasks hängen ihre Module an.
DRM_MODULES = ["drm_tables", "drm_fft", "drm_resample", "drm_crc", "drm_conv", "drm_interleave", "drm_fac", "drm_mlc", "drm_ofdm_tx", "drm_rs", "drm_mot_tx", "drm_tx",
               "drm_acquire", "drm_track", "drm_chanest", "drm_frame", "drm_mot_rx", "drm_rx"]


# JS-Helfer für Sendetests: txPcm(bytes, opts) -> encodeFile-Ergebnis (Standardprofil, RS2, DF6AX).
TX_HELPERS_JS = """
function txPcm(bytes, opts) {
  const o = opts || {};
  return FMNW_DRM_TX.encodeFile(Uint8Array.from(bytes), o.name || 'T.jpg',
    { profile: o.profile || FMNW_DRM_TX.PROFILE_DEFAULT, rs: o.rs === undefined ? FMNW_DRM_TX.RS_DEFAULT : o.rs,
      callsign: o.callsign || 'DF6AX' });
}
"""


# JS-Helfer für Empfangstests.
RX_HELPERS_JS = """
// Verzögerung der Empfangskette 16 kHz -> 12 kHz komplex (Resampler 36 + Hilbert 127 Samples bei 12 kHz)
const RX_DELAY = 36 + 127;
// Int16-PCM 16 kHz -> CArray 12 kHz (wie im Empfänger: Resampler, dann analytisches Signal)
function toCplx(pcm) {
  const R = FMNW_DRM_RESAMPLE, rs = new R.Resampler(16000, 12000), an = new R.Analytic();
  const x = new Float32Array(pcm.length);
  for (let i = 0; i < pcm.length; i++) x[i] = pcm[i] / 32768;
  return an.push(rs.push(x));
}
// Frequenzverschiebung des komplexen Signals um hz
function shiftHz(c, hz) {
  const o = new Float32Array(c.length), w = 2 * Math.PI * hz / 12000;
  for (let i = 0; i < c.length / 2; i++) {
    const cs = Math.cos(w * i), sn = Math.sin(w * i);
    o[2 * i] = c[2 * i] * cs - c[2 * i + 1] * sn; o[2 * i + 1] = c[2 * i] * sn + c[2 * i + 1] * cs;
  }
  return o;
}
// Acquirer blockweise füttern; at = Anzahl komplexer Samples bis einschließlich des Blocks mit dem Ergebnis
function acquire(c, opts, block) {
  const a = new FMNW_DRM_ACQ.Acquirer(opts || {}), b = 2 * (block || 240);
  for (let i = 0; i < c.length; i += b) {
    const r = a.push(c.subarray(i, i + b));
    if (r) return { res: r, at: Math.min(c.length, i + b) / 2 };
  }
  return { res: null, at: c.length / 2 };
}
// Empfang über die Fassade DrmRx. Brocken: fest o.chunk (Voreinstellung 320) oder mit o.seed zufällig 1 … o.chunk
// (log-gleichverteilt, damit kleine und große Brocken vorkommen). Uhr = gefütterte Samples / 16 (ms), deterministisch.
// o.resetAt: reset() genau bei diesem Sample; o.endsAt: [Samples], dort end() (talker_stop mitten im Strom);
// o.end === false: kein end() am Schluss; o.iterations; o.onPacket (Messung).
// Ergebnis: evs (Dateien als hex, at = Sample-Position beim Ereignis; 'reset'/'end' markieren die Aufrufe), cpuMs (nur
// Empfang), diag, active am Ende.
function rxAll(pcm, opts) {
  const o = opts || {}, evs = [], chunk = o.chunk || 320, r = o.seed ? rng(o.seed) : null;
  const ops = (o.endsAt || []).map((a) => ({ at: a, op: 'end' }));
  if (o.resetAt !== undefined) ops.push({ at: o.resetAt, op: 'reset' });
  ops.sort((a, b) => a.at - b.at);
  let pos = 0;
  const rx = new FMNW_DRM_RX.DrmRx({ now: () => pos / 16, iterations: o.iterations, onPacket: o.onPacket,
    onEvent: (e) => {
      const c = Object.assign({}, e);
      if (e.bytes) { c.hex = Buffer.from(e.bytes.buffer, e.bytes.byteOffset, e.bytes.byteLength).toString('hex'); delete c.bytes; }
      c.at = pos; evs.push(c);
    } });
  const c0 = process.cpuUsage();
  let i = 0, activeSeen = false, chunks = 0, k = 0;
  while (i < pcm.length) {
    while (k < ops.length && i >= ops[k].at) {
      if (ops[k].op === 'reset') rx.reset(); else rx.end();
      evs.push({ type: ops[k].op, at: pos }); k++;
    }
    let m = r ? Math.max(1, Math.min(chunk, Math.floor(Math.exp(r() * Math.log(chunk + 1))))) : chunk;
    if (k < ops.length) m = Math.min(m, ops[k].at - i);
    const c = pcm.subarray(i, i + m);
    pos += c.length; i += c.length; chunks++;
    rx.push(c);
    if (rx.active) activeSeen = true;
  }
  const activeAtEnd = rx.active;
  if (o.end !== false) rx.end();
  const cu = process.cpuUsage(c0);
  return { evs: evs, cpuMs: (cu.user + cu.system) / 1000, diag: rx.diag, activeSeen: activeSeen, activeAtEnd: activeAtEnd,
           activeAfterEnd: rx.active, chunks: chunks, seconds: pcm.length / 16000 };
}
// OFDM mit zufälligen QPSK-Zellen über OfdmTx/PcmOut (für Pilot-Varianten und Formung), Int16 16 kHz
function ofdmPcm(mode, so, variant, shapeFrac, frames, seed) {
  const T = FMNW_DRM_TABLES, O = FMNW_DRM_OFDM_TX, r = rng(seed || 5);
  const tx = new O.OfdmTx(mode, so, variant || T.TX_VARIANT, shapeFrac === undefined ? {} : { shapeFrac: shapeFrac });
  const pc = new O.PcmOut(), parts = [], q = Math.SQRT1_2;
  const nm = tx.map.nMsc, nf = tx.map.fac.length;
  for (let f = 0; f < frames; f++) {
    const msc = new Float32Array(2 * nm), fac = new Float32Array(2 * nf);
    for (let i = 0; i < msc.length; i++) msc[i] = r() < 0.5 ? -q : q;
    for (let i = 0; i < fac.length; i++) fac[i] = r() < 0.5 ? -q : q;
    parts.push(pc.push(tx.frame(msc, fac)));
  }
  parts.push(pc.flush());
  return concat(...parts);
}
"""


def run_drm(body: str, timeout: float = 300, extra=()) -> Any:
    """Wie sstv_js.run_js, mit allen bis dahin vorhandenen DRM-Modulen geladen (extra: weitere, z. B. "modes", "enc")."""
    return run_js(TX_HELPERS_JS + RX_HELPERS_JS + body, *extra, *DRM_MODULES, timeout=timeout)


def run_drm_bytes(body: str, timeout: float = 300) -> bytes:
    """Wie run_drm, Ergebnis als Binärdaten (outBytes)."""
    return run_js_bytes(TX_HELPERS_JS + RX_HELPERS_JS + body, *DRM_MODULES, timeout=timeout)


def payload(n: int, seed: int = 1) -> bytes:
    """Zufällige Datei mit JPEG-Kopf (SOI/APP0) und -Ende (EOI), n Byte."""
    b = bytearray(random.Random(seed).randbytes(n))
    b[0:4] = bytes([0xFF, 0xD8, 0xFF, 0xE0])
    b[-2:] = bytes([0xFF, 0xD9])
    return bytes(b)


PROFILE_DEFAULT = {"mode": "B", "so": 1, "qam": 16, "prot": 0, "longIl": True}


def tx_pcm(data: bytes, profile: dict | None = None, rs: int = 2, name: str = "T.jpg", callsign: str = "DF6AX") -> bytes:
    """Sendung über drm-tx.js (encodeFile) als PCM 16 kHz Int16 little-endian."""
    return run_drm_bytes("const e = txPcm(Buffer.from(%s, 'hex'), %s); outBytes(e.pcm);" % (
        json.dumps(data.hex()), json.dumps({"profile": profile or PROFILE_DEFAULT, "rs": rs, "name": name,
                                            "callsign": callsign})))


def rx_all(pcm: bytes, timeout: float = 600, **opts) -> dict:
    """Empfang über DrmRx (JS-Helfer rxAll); opts wie dort (chunk, seed, resetAt, end, iterations)."""
    fd, path = tempfile.mkstemp(suffix=".pcm")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(pcm)
        return run_drm("const b = require('fs').readFileSync(%s);"
                       "const pcm = new Int16Array(b.buffer, b.byteOffset, b.length >> 1);"
                       "out(rxAll(pcm, %s));" % (json.dumps(path), json.dumps(opts)), timeout=timeout)
    finally:
        os.unlink(path)


def files_of(res: dict) -> list:
    """file-Ereignisse aus rx_all mit bytes statt hex."""
    out = []
    for e in res["evs"]:
        if e["type"] == "file":
            e = dict(e)
            e["bytes"] = bytes.fromhex(e.pop("hex"))
            out.append(e)
    return out


def _wav_tool():
    import importlib.util
    spec = importlib.util.spec_from_file_location("drm_wav_tool", ROOT / "tools" / "drm-wav.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def write_wav(path, pcm: bytes, rate: int = 16000) -> None:
    """Mono, 16 Bit. Bei 48000 wird das 16-kHz-Signal x3 hochgetastet (QSSTV "From file")."""
    _wav_tool().write_wav(path, pcm, rate)


# --- Kanäle für die Empfängertests: alle auf bytes (16 kHz, Int16 little-endian), deterministisch ---

RATE = 16000


def _unpack(pcm: bytes):
    return struct.unpack("<%dh" % (len(pcm) // 2), pcm[:len(pcm) // 2 * 2])


def _pack(x) -> bytes:
    return struct.pack("<%dh" % len(x), *(max(-32768, min(32767, int(round(v)))) for v in x))


def awgn(pcm: bytes, snr_db: float, seed: int = 1) -> bytes:
    """Weißes Gaußrauschen über das ganze Band; SNR bezogen auf die mittlere Signalleistung."""
    x = _unpack(pcm)
    if not x:
        return pcm
    p = sum(v * v for v in x) / len(x)
    sigma = math.sqrt(p / 10 ** (snr_db / 10))
    rnd = random.Random(seed)
    return _pack([v + rnd.gauss(0.0, sigma) for v in x])


def opus(pcm: bytes, profile: str, loss: float = 0.0, seed: int = 1) -> bytes:
    """Echter Opus-Weg ("sstv" = AUDIO 48 kbit/s, "voice" = VOIP 20 kbit/s), Verlust mit PLC."""
    from fmnetweb import opus as _op
    try:
        _op.OpusEncoder()
    except _op.OpusUnavailable:
        pytest.skip("libopus nicht vorhanden")
    return sstv_js.through_opus(pcm, profile, loss, seed)   # Länge auf ganze 20-ms-Rahmen gekürzt


def ppm(pcm: bytes, ppm: float) -> bytes:
    """Sendertakt um ppm schneller (positiv: Signal wird kürzer), über den JS-Helfer resample."""
    if ppm == 0:
        return pcm
    fd, path = tempfile.mkstemp(suffix=".pcm")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(pcm)
        return run_js_bytes("const b = require('fs').readFileSync(%s);"
                            "outBytes(resample(new Int16Array(b.buffer, b.byteOffset, b.length >> 1), %r));"
                            % (json.dumps(path), 1 + ppm * 1e-6))
    finally:
        os.unlink(path)


def gap(pcm: bytes, at_s: float, dur_s: float) -> bytes:
    """Nullen statt Signal ab at_s für dur_s (Squelch/VOX-Pause); die Länge bleibt."""
    a = min(len(pcm), 2 * round(at_s * RATE))
    b = min(len(pcm), a + 2 * round(dur_s * RATE))
    return pcm[:a] + bytes(b - a) + pcm[b:]


def jump(pcm: bytes, at_s: float, samples: int) -> bytes:
    """Zeitsprung ab at_s: samples > 0 entfernt so viele Samples, < 0 fügt Nullen ein (Jitter-Puffer)."""
    a = min(len(pcm), 2 * round(at_s * RATE))
    if samples >= 0:
        return pcm[:a] + pcm[a + 2 * samples:]
    return pcm[:a] + bytes(-2 * samples) + pcm[a:]


def join(pcm: bytes, frac: float) -> bytes:
    """Später Einstieg: Der Empfänger hört erst ab dem Anteil frac der Aussendung zu."""
    return pcm[2 * int(len(pcm) // 2 * frac):]


def read_wav(path) -> bytes:
    """WAV -> 16 kHz mono Int16. 48 kHz (mono oder Stereo, linker Kanal) wird gefiltert und x3 heruntergetastet
    (tools/drm-wav.py read_wav, dieselbe Umsetzung wie im Werkzeug „decode“)."""
    return _wav_tool().read_wav(path)

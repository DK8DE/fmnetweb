"""Hilfen für die EasyPal/HamDRM-Tests: DRM-Module per Node laden (über tests/sstv_js.py)."""
from __future__ import annotations

import json
import math
import os
import random
import struct
import tempfile
import wave
from typing import Any

import pytest

from tests import sstv_js
from tests.sstv_js import ROOT, run_js, run_js_bytes

# Ladereihenfolge der Schlüssel aus sstv_js.MODULES. Spätere Tasks hängen ihre Module an.
DRM_MODULES = ["drm_tables", "drm_fft", "drm_resample", "drm_crc", "drm_conv", "drm_interleave", "drm_fac", "drm_mlc", "drm_ofdm_tx", "drm_rs", "drm_mot_tx", "drm_tx",
               "drm_acquire", "drm_track", "drm_chanest", "drm_frame", "drm_mot_rx"]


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


# Tiefpass für 48 -> 16 kHz: gefensterter Sinc (Blackman), 95 Taps, Grenze 7 kHz, Verstärkung 1.
_DEC_TAPS = 95


def _dec_filter():
    m = (_DEC_TAPS - 1) / 2
    fc = 7000 / 48000
    h = []
    for n in range(_DEC_TAPS):
        t = n - m
        s = 2 * fc if t == 0 else math.sin(2 * math.pi * fc * t) / (math.pi * t)
        w = 0.42 - 0.5 * math.cos(2 * math.pi * n / (_DEC_TAPS - 1)) + 0.08 * math.cos(4 * math.pi * n / (_DEC_TAPS - 1))
        h.append(s * w)
    g = sum(h)
    return [v / g for v in h]


def read_wav(path) -> bytes:
    """WAV -> 16 kHz mono Int16. 48 kHz (mono oder Stereo, linker Kanal) wird gefiltert und x3 heruntergetastet."""
    with wave.open(str(path), "rb") as w:
        ch, sw, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if sw != 2:
        raise ValueError("nur 16 Bit")
    x = _unpack(raw)
    if ch > 1:
        x = x[::ch]
    if rate == 16000:
        return _pack(x)
    if rate != 48000:
        raise ValueError("nur 16000 oder 48000 Hz")
    h = _dec_filter()
    m = (_DEC_TAPS - 1) // 2
    nx = len(x)
    out = []
    for i in range(0, nx, 3):            # Ausgang i/3 gehört zur Zeit i (verzögerungsfrei, symmetrisch)
        acc = 0.0
        lo = i - m
        for k in range(_DEC_TAPS):
            j = lo + k
            if 0 <= j < nx:
                acc += h[k] * x[j]
        out.append(acc)
    return _pack(out)

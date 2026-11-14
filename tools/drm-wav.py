# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Schreibt ein JPEG als HamDRM-Aussendung in eine WAV-Datei (mono, 16 Bit) und dekodiert HamDRM aus einer WAV-Datei.

Nur zur lokalen Interop-Prüfung (QSSTV „Input -> From file“, Audacity, Mitschnitte). Das Werkzeug liest und schreibt
ausschließlich Dateien und öffnet keine Netz- oder Audioverbindung; es sendet nichts.

Aufruf (Node.js wird für Sender und Empfänger gebraucht):
    python tools/drm-wav.py encode IN.jpg OUT.wav [--mode B --bw 2.5 --qam 16 --prot high --il long
                                                    --rs 2 --call DF6AX --rate 16000|48000]
    python tools/drm-wav.py decode IN.wav [--out DIR] [--iterations 2]
        WAV mit 16 oder 48 kHz (mono oder Stereo, linker Kanal) über die Empfänger-Fassade drm-rx.js; empfangene
        Dateien landen in DIR (Voreinstellung: Ordner der WAV-Datei), die Ereignisse stehen auf stderr.
"""
from __future__ import annotations

import argparse
import json
import math
import shutil
import struct
import subprocess
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "fmnetweb" / "static" / "drm"
CHAIN = [("drm-tables.js", "TABLES"), ("drm-fft.js", "FFT"), ("drm-resample.js", "RESAMPLE"), ("drm-crc.js", "CRC"),
         ("drm-conv.js", "CONV"), ("drm-interleave.js", "IL"), ("drm-fac.js", "FAC"), ("drm-mlc.js", "MLC"),
         ("drm-ofdm-tx.js", "OFDM_TX"), ("drm-rs.js", "RSC"), ("drm-mot-tx.js", "MOTTX"), ("drm-tx.js", "TX")]
RX_CHAIN = CHAIN + [("drm-acquire.js", "ACQ"), ("drm-track.js", "TRACK"), ("drm-chanest.js", "CHANEST"),
                    ("drm-frame.js", "FRAME"), ("drm-mot-rx.js", "MOT_RX"), ("drm-rx.js", "RX")]


def upsample3(pcm: bytes) -> bytes:
    """16 -> 48 kHz durch lineare Interpolation (für QSSTV „From file“ genügt das; das Nutzband liegt unter 3 kHz)."""
    n = len(pcm) // 2
    s = struct.unpack("<%dh" % n, pcm[:2 * n])
    out = []
    for i in range(n):
        a = s[i]
        b = s[i + 1] if i + 1 < n else a
        out.append(a)
        out.append(round(a + (b - a) / 3))
        out.append(round(a + (b - a) * 2 / 3))
    return struct.pack("<%dh" % len(out), *out)


def write_wav(path, pcm: bytes, rate: int = 16000) -> None:
    """Mono, 16 Bit. Bei 48000 wird das 16-kHz-Signal x3 hochgetastet."""
    if rate == 48000:
        pcm = upsample3(pcm)
    elif rate != 16000:
        raise ValueError("rate muss 16000 oder 48000 sein")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)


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


def _pack(x) -> bytes:
    return struct.pack("<%dh" % len(x), *(max(-32768, min(32767, int(round(v)))) for v in x))


def read_wav(path) -> bytes:
    """WAV -> 16 kHz mono Int16. 48 kHz (mono oder Stereo, linker Kanal) wird gefiltert und x3 heruntergetastet."""
    with wave.open(str(path), "rb") as w:
        ch, sw, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if sw != 2:
        raise ValueError("nur 16 Bit")
    x = struct.unpack("<%dh" % (len(raw) // 2), raw[:len(raw) // 2 * 2])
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


def decode_pcm(pcm: bytes, iterations: int, node: str) -> list:
    """PCM 16 kHz -> Ereignisse der Empfänger-Fassade (Dateien mit hex), 320er-Blöcke, am Ende end()."""
    loads = "\n".join("globalThis.FMNW_DRM_%s = require(%s);" % (g, json.dumps(str(STATIC / f))) for f, g in RX_CHAIN)
    script = loads + """
const b = require('fs').readFileSync(0), pcm = new Int16Array(b.buffer, b.byteOffset, b.length >> 1), evs = [];
let pos = 0;
const rx = new FMNW_DRM_RX.DrmRx({ now: () => pos / 16, iterations: +process.argv[1], onEvent: (e) => {
  const c = Object.assign({ t: +(pos / 16000).toFixed(2) }, e);
  if (e.bytes) { c.hex = Buffer.from(e.bytes).toString('hex'); delete c.bytes; }
  evs.push(c); } });
for (let i = 0; i < pcm.length; i += 320) { const c = pcm.subarray(i, i + 320); pos += c.length; rx.push(c); }
rx.end();
process.stdout.write(JSON.stringify(evs));
"""
    r = subprocess.run([node, "--max-old-space-size=2048", "-e", script, str(iterations)], input=pcm,
                       capture_output=True, timeout=3600)
    sys.stderr.write(r.stderr.decode("utf-8", "replace"))
    if r.returncode != 0:
        raise SystemExit("Node-Fehler")
    return json.loads(r.stdout)


def safe_name(name: str) -> str:
    """Dateiname aus der Sendung ohne Pfadanteile und Steuerzeichen (fremde Namen nie als Pfad verwenden)."""
    base = str(name or "").replace("\\", "/").split("/")[-1]
    base = "".join(c for c in base if c.isprintable() and c not in '<>:"|?*').strip(" .")
    return base or "empfang.bin"


def encode_pcm(jpeg: bytes, profile: dict, rs: int, call: str, name: str, node: str) -> bytes:
    loads = "\n".join("globalThis.FMNW_DRM_%s = require(%s);" % (g, json.dumps(str(STATIC / f))) for f, g in CHAIN)
    script = loads + """
const fs = require('fs');
const a = JSON.parse(process.argv[1]);
const bytes = new Uint8Array(fs.readFileSync(a.inp));
const e = FMNW_DRM_TX.encodeFile(bytes, a.name, { profile: a.profile, rs: a.rs, callsign: a.call });
process.stderr.write(e.frames + ' Rahmen, ' + e.durationS.toFixed(1) + ' s, ' + e.name + String.fromCharCode(10));
process.stdout.write(Buffer.from(e.pcm.buffer, e.pcm.byteOffset, e.pcm.byteLength));
"""
    arg = json.dumps({"inp": jpeg, "profile": profile, "rs": rs, "call": call, "name": name})
    r = subprocess.run([node, "-e", script, arg], capture_output=True, timeout=1800)
    sys.stderr.write(r.stderr.decode("utf-8", "replace"))
    if r.returncode != 0:
        raise SystemExit("Node-Fehler")
    return r.stdout


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("encode", help="JPEG -> WAV")
    e.add_argument("inp")
    e.add_argument("out")
    e.add_argument("--mode", default="B", choices=["A", "B", "E"])
    e.add_argument("--bw", default="2.5", choices=["2.2", "2.5"])
    e.add_argument("--qam", type=int, default=16, choices=[4, 16, 64])
    e.add_argument("--prot", default="high", choices=["high", "low"])
    e.add_argument("--il", default="long", choices=["long", "short"])
    e.add_argument("--rs", type=int, default=2, choices=[0, 1, 2, 3, 4])
    e.add_argument("--call", default="DF6AX")
    e.add_argument("--rate", type=int, default=16000, choices=[16000, 48000])
    d = sub.add_parser("decode", help="WAV -> empfangene Dateien")
    d.add_argument("inp")
    d.add_argument("--out", default=None)
    d.add_argument("--iterations", type=int, default=2)
    a = ap.parse_args(argv)
    node = shutil.which("node")
    if not node:
        raise SystemExit("node nicht gefunden")
    if a.cmd == "decode":
        out = Path(a.out) if a.out else Path(a.inp).resolve().parent
        evs = decode_pcm(read_wav(a.inp), a.iterations, node)
        n = 0
        for e in evs:
            if e["type"] == "segment":
                continue
            if e["type"] == "file":
                out.mkdir(parents=True, exist_ok=True)
                p = out / safe_name(e["name"])
                p.write_bytes(bytes.fromhex(e.pop("hex")))
                e["datei"] = str(p)
                n += 1
            sys.stderr.write(json.dumps(e, ensure_ascii=False) + "\n")
        sys.stderr.write("%d Datei(en)\n" % n)
        return 0 if n else 1
    profile = {"mode": a.mode, "so": 1 if a.bw == "2.5" else 0, "qam": a.qam,
               "prot": 0 if a.prot == "high" else 1, "longIl": a.il == "long"}
    inp = Path(a.inp)
    name = inp.stem + ".jpg"
    pcm = encode_pcm(str(inp), profile, a.rs, a.call, name, node)
    write_wav(a.out, pcm, a.rate)
    return 0


if __name__ == "__main__":
    sys.exit(main())

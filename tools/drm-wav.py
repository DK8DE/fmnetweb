# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Schreibt ein JPEG als HamDRM-Aussendung in eine WAV-Datei (mono, 16 Bit).

Nur zur lokalen Interop-Prüfung (QSSTV „Input -> From file“, Audacity). Das Werkzeug erzeugt ausschließlich eine
Datei und öffnet keine Netz- oder Audioverbindung; es sendet nichts.

Aufruf (Node.js wird für den Sender gebraucht):
    python tools/drm-wav.py encode IN.jpg OUT.wav [--mode B --bw 2.5 --qam 16 --prot high --il long
                                                    --rs 2 --call DF6AX --rate 16000|48000]
"""
from __future__ import annotations

import argparse
import json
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
    a = ap.parse_args(argv)
    node = shutil.which("node")
    if not node:
        raise SystemExit("node nicht gefunden")
    profile = {"mode": a.mode, "so": 1 if a.bw == "2.5" else 0, "qam": a.qam,
               "prot": 0 if a.prot == "high" else 1, "longIl": a.il == "long"}
    inp = Path(a.inp)
    name = inp.stem + ".jpg"
    pcm = encode_pcm(str(inp), profile, a.rs, a.call, name, node)
    write_wav(a.out, pcm, a.rate)
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""SSTV über den echten Opus-Weg (wie Pi -> Reflektor -> Pi), mit Verlust und Taktfehler.

Ablauf: Node erzeugt das SSTV-Signal, Python kodiert es in 20-ms-Rahmen mit dem
Sendeprofil und dekodiert es wieder (verlorene Rahmen per PLC wie auf dem Pi),
Node dekodiert das Bild. Messwerte: docs/superpowers/specs/2026-11-01-sstv-quality.md
"""
from __future__ import annotations

import json
import os
import random
import tempfile

import pytest

from fmnetweb import opus
from tests import sstv_js
from tests.sstv_js import decode, edge_columns, mean_abs_diff, run_js_bytes

OLD = ["robot36", "martin1"]
NEW = ["martin2", "scottie1", "robot24", "bw8", "bw12", "pd120", "p3", "mp73"]
# Ohne Verlust auch über das Sprachprofil zu halten; sonst dort nur Messung (mit
# Verlust schwankt das Sprachprofil je nach Verlustmuster um die Schwelle)
VOICE_MUST = {"robot36", "martin1", "bw8", "bw12"}
PROFILES = {
    "voice": dict(application=opus.OPUS_APPLICATION_VOIP, bitrate=opus.BITRATE),
    "sstv": dict(application=opus.OPUS_APPLICATION_AUDIO, bitrate=opus.SSTV_BITRATE),
}
_ref: dict = {}
_cache: dict = {}


def _opus():
    try:
        opus.OpusEncoder()
    except opus.OpusUnavailable:
        pytest.skip("libopus nicht vorhanden")


def ref(mode: str) -> bytes:
    if mode not in _ref:
        _ref[mode] = sstv_js.ref(mode)   # Größe und Graustufen aus der Modustabelle
    return _ref[mode]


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


def run(mode: str, profile: str, loss: float = 0.0, factor: float = 1.0) -> dict:
    key = (mode, profile, loss, factor)
    if key in _cache:
        return _cache[key]
    _opus()
    body = "outBytes(%s);" % ("resample(enc(%r), %r)" % (mode, factor) if factor != 1.0
                              else "enc(%r)" % mode)
    pcm = run_js_bytes(body, "modes", "enc")
    rx = through_opus(pcm, profile, loss)
    fd, path = tempfile.mkstemp(suffix=".pcm")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(rx)
        r = decode("const b = require('fs').readFileSync(%s);"
                   "out(decodeAll(new Int16Array(b.buffer, b.byteOffset, b.length >> 1)));"
                   % json.dumps(path))
    finally:
        os.unlink(path)
    assert len(r["done"]) == 1, r["starts"]
    d = r["done"][0]
    w, h = sstv_js.size(mode)
    edges = [abs(c - w // 2) <= 2 for c in edge_columns(d["rgba"], w, h)]
    res = {"mad": mean_abs_diff(d["rgba"], ref(mode)), "edges": sum(edges) / len(edges),
           "slant": d["slantPpm"], "rgba": d["rgba"]}
    _cache[key] = res
    print("QUALITÄT %s %s loss=%s factor=%s: mad=%.2f kanten=%.3f slant=%d"
          % (mode, profile, loss, factor, res["mad"], res["edges"], res["slant"]))
    return res


def _voice_xfail(profile: str, mode: str = ""):
    if profile == "voice" and mode not in VOICE_MUST:
        pytest.xfail("nur Messung: Sprachprofil")


@pytest.mark.parametrize("mode", OLD + NEW)
@pytest.mark.parametrize("profile", ["sstv", "voice"])
def test_opus_clean(mode, profile):
    r = run(mode, profile)
    _voice_xfail(profile, mode) if r["mad"] > 14 or r["edges"] < 1 else None
    assert r["mad"] <= 14
    assert r["edges"] == 1.0


@pytest.mark.parametrize("mode", OLD + NEW)
@pytest.mark.parametrize("profile", ["sstv", "voice"])
def test_opus_loss_2pct_plc(mode, profile):
    r = run(mode, profile, loss=0.02)
    _voice_xfail(profile) if r["mad"] > 20 or r["edges"] < 0.97 else None
    assert r["mad"] <= 20
    assert r["edges"] >= 0.97


@pytest.mark.parametrize("mode", ["robot36", "martin1"])
@pytest.mark.parametrize("factor", [1.001, 0.999])
def test_opus_slant(mode, factor):
    r = run(mode, "sstv", factor=factor)
    assert r["edges"] == 1.0
    assert r["mad"] <= 16

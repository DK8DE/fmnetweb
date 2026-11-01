from __future__ import annotations

import math
import struct

import pytest

from fmnetweb import opus


def _codec():
    try:
        return opus.OpusEncoder(rate=16000, channels=1), opus.OpusDecoder(rate=16000)
    except opus.OpusUnavailable:
        pytest.skip("libopus nicht vorhanden")


def _sine(start: int, n: int = 320, freq: float = 1000.0, rate: int = 16000) -> list:
    return [int(10000 * math.sin(2 * math.pi * freq * (start + i) / rate)) for i in range(n)]


def _corr(a, b) -> float:
    ma = sum(a) / len(a)
    mb = sum(b) / len(b)
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    da = math.sqrt(sum((x - ma) ** 2 for x in a))
    db = math.sqrt(sum((y - mb) ** 2 for y in b))
    return num / (da * db)


def test_opus_roundtrip():
    enc, dec = _codec()
    orig, out = [], []
    for k in range(8):
        frame = _sine(k * 320)
        pkt = enc.encode(struct.pack("<320h", *frame))
        assert 0 < len(pkt) < 400
        pcm = dec.decode(pkt)
        assert len(pcm) == 640
        orig.extend(frame)
        out.extend(struct.unpack("<320h", pcm))
    # nach 3 Rahmen Einschwingen; Codec-Verzögerung durch Verschiebungssuche ausgleichen
    ref = orig[3 * 320:]
    best = max(_corr(ref[:-200], out[3 * 320 + d:3 * 320 + d + len(ref) - 200])
               for d in range(0, 200))
    assert best > 0.5


def test_decoder_reset_and_bad_input():
    enc, dec = _codec()
    pkt = enc.encode(b"\x00\x00" * 320)
    assert len(dec.decode(pkt)) == 640
    dec.reset()
    assert len(dec.decode(pkt)) == 640
    with pytest.raises(ValueError):
        enc.encode(b"\x00" * 3)


def _dominant_freq(pcm: bytes, rate: int = 16000) -> float:
    s = struct.unpack("<%dh" % (len(pcm) // 2), pcm)
    s = s[len(s) // 2:]
    z = sum(1 for a, b in zip(s, s[1:]) if (a < 0) != (b < 0))
    return z / 2 / (len(s) / rate)


def test_encoder_audio_profile_roundtrip():
    try:
        enc = opus.OpusEncoder(application=opus.OPUS_APPLICATION_AUDIO,
                               bitrate=opus.SSTV_BITRATE)
        dec = opus.OpusDecoder(rate=16000)
    except opus.OpusUnavailable:
        pytest.skip("libopus nicht vorhanden")
    out = b""
    for k in range(50):
        pcm = struct.pack("<320h", *_sine(k * 320, freq=1500.0))
        out += dec.decode(enc.encode(pcm))
    assert abs(_dominant_freq(out) - 1500) <= 10


def test_decode_lost_returns_frame():
    _enc, dec = _codec()
    assert len(dec.decode_lost(320)) == 640

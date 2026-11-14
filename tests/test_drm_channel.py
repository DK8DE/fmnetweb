"""Kanal-Testumgebung für den DRM-Empfänger (tests/drm_js.py): Rauschen, Opus, Takt, Lücken, Sprünge, WAV."""
from __future__ import annotations

import math
import random
import struct
import wave

from tests import drm_js
from tests.drm_js import awgn, gap, join, jump, ppm, read_wav, write_wav


def _pcm(n: int, seed: int = 3, amp: float = 3000.0) -> bytes:
    """Bandbegrenztes Testsignal: Summe einiger Töne mit Zufallsphasen (16 kHz, Int16)."""
    rnd = random.Random(seed)
    tones = [(rnd.uniform(400, 2800), rnd.uniform(0, 2 * math.pi)) for _ in range(8)]
    s = [round(amp / 3 * sum(math.sin(2 * math.pi * f * i / 16000 + p) for f, p in tones)) for i in range(n)]
    return struct.pack("<%dh" % n, *s)


def _samples(b: bytes):
    return struct.unpack("<%dh" % (len(b) // 2), b)


def _power(x) -> float:
    return sum(v * v for v in x) / len(x)


def test_awgn_snr():
    x = _pcm(64000)
    for snr in (0.0, 10.0, 20.0):
        y = awgn(x, snr, seed=7)
        assert len(y) == len(x)
        a, b = _samples(x), _samples(y)
        noise = [q - p for p, q in zip(a, b)]
        got = 10 * math.log10(_power(a) / _power(noise))
        print("AWGN Soll %.1f dB, Ist %.2f dB" % (snr, got))
        assert abs(got - snr) <= 0.2
    assert awgn(x, 10.0, seed=7) == awgn(x, 10.0, seed=7)
    assert awgn(x, 10.0, seed=7) != awgn(x, 10.0, seed=8)


def test_ppm_length():
    x = _pcm(160000)
    y = ppm(x, 500)
    n, m = len(x) // 2, len(y) // 2
    assert abs((n - m) / n - 0.0005) < 2e-5, (n, m)
    z = ppm(x, -500)
    assert abs((len(z) // 2 - n) / n - 0.0005) < 2e-5
    assert ppm(x, 0) == x[:len(ppm(x, 0))]


def test_gap_and_jump():
    x = _pcm(32000)
    g = gap(x, 0.5, 0.25)
    assert len(g) == len(x)
    s = _samples(g)
    assert all(v == 0 for v in s[8000:12000])
    assert s[:8000] == _samples(x)[:8000] and s[12000:] == _samples(x)[12000:]
    j = jump(x, 1.0, 100)
    assert len(j) == len(x) - 200
    assert j[:32000] == x[:32000] and j[32000:] == x[32200:]
    k = jump(x, 1.0, -100)
    assert len(k) == len(x) + 200
    assert k[:32000] == x[:32000] and k[32000:32200] == bytes(200) and k[32200:] == x[32000:]


def test_join():
    x = _pcm(16000)
    y = join(x, 0.25)
    assert y == x[8000:]
    assert join(x, 0.0) == x


def test_wav_roundtrip_16k(tmp_path):
    x = _pcm(16000)
    p = tmp_path / "a.wav"
    write_wav(p, x)
    assert read_wav(p) == x


def _crossings(s, rate):
    """Frequenz aus den interpolierten Nulldurchgängen (steigend)."""
    t = []
    for i in range(1, len(s)):
        if s[i - 1] < 0 <= s[i]:
            t.append(i - 1 + s[i - 1] / (s[i - 1] - s[i]))
    return (len(t) - 1) / ((t[-1] - t[0]) / rate)


def test_wav_48k_stereo(tmp_path):
    p = tmp_path / "s.wav"
    n = 48000 * 2
    fr = bytearray()
    for i in range(n):
        left = round(8000 * math.sin(2 * math.pi * 1000 * i / 48000))
        right = round(8000 * math.sin(2 * math.pi * 3100 * i / 48000))   # rechter Kanal wird ignoriert
        fr += struct.pack("<hh", left, right)
    with wave.open(str(p), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(48000)
        w.writeframes(bytes(fr))
    y = _samples(read_wav(p))
    assert abs(len(y) - 32000) <= 2
    f = _crossings(y[200:-200], 16000)
    print("48 kHz stereo -> 16 kHz: %.3f Hz" % f)
    assert abs(f - 1000) <= 0.5
    amp = math.sqrt(2 * _power(y[200:-200]))
    assert 7000 < amp < 9000


def test_wav_48k_mono(tmp_path):
    x = _pcm(16000)
    p = tmp_path / "m.wav"
    write_wav(p, x, 48000)            # x3 linear hochgetastet
    y = read_wav(p)
    assert abs(len(y) - len(x)) <= 4


def test_opus_channel():
    x = _pcm(32100)
    y = drm_js.opus(x, "sstv")
    assert len(y) == 64000                     # auf ganze 20-ms-Rahmen gekürzt
    z = drm_js.opus(x, "voice", loss=0.1, seed=2)
    assert len(z) == 64000 and z != drm_js.opus(x, "voice")

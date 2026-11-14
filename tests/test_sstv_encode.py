"""SSTV-Encoder (sstv-modes.js, sstv-encode.js): VIS, Dauer, Sync-Lage, Phase."""
from __future__ import annotations

import math
import struct

import pytest

from tests.sstv_js import run_js, run_js_bytes

RATE = 16000


def encode_pcm(mode: str, w: int, h: int) -> list:
    raw = run_js_bytes("outBytes(FMNW_SSTV_ENC.encode(%r, testImage(%d, %d)));"
                       % (mode, w, h), "modes", "enc")
    return list(struct.unpack("<%dh" % (len(raw) // 2), raw))


@pytest.fixture(scope="module")
def robot36():
    return encode_pcm("robot36", 320, 240)


@pytest.fixture(scope="module")
def robot72():
    return encode_pcm("robot72", 320, 240)


@pytest.fixture(scope="module")
def martin1():
    return encode_pcm("martin1", 320, 256)


@pytest.fixture(scope="module")
def scottie1():
    return encode_pcm("scottie1", 320, 256)


@pytest.fixture(scope="module")
def pd50():
    return encode_pcm("pd50", 320, 256)


@pytest.fixture(scope="module")
def bw8():
    return encode_pcm("bw8", 160, 120)


def freq(pcm: list, t0_ms: float, t1_ms: float, edge_ms: float = 3.0) -> float:
    """Frequenz über Nulldurchgänge (mit Interpolation) im Inneren des Segments."""
    a = int((t0_ms + edge_ms) * RATE / 1000)
    b = int((t1_ms - edge_ms) * RATE / 1000)
    s = pcm[a:b]
    cross = []
    for i in range(1, len(s)):
        if s[i - 1] < 0 <= s[i]:
            cross.append(i - 1 + (-s[i - 1]) / (s[i] - s[i - 1]))
    assert len(cross) >= 3
    return (len(cross) - 1) / ((cross[-1] - cross[0]) / RATE)


def vis_expected(code: int) -> list:
    bits = [(code >> i) & 1 for i in range(7)]
    parity = sum(bits) % 2
    seq = [(0, 300, 1900), (300, 310, 1200), (310, 610, 1900), (610, 640, 1200)]
    t = 640
    for b in bits + [parity]:
        seq.append((t, t + 30, 1100 if b else 1300))
        t += 30
    seq.append((t, t + 30, 1200))
    return seq


@pytest.mark.parametrize("fixture,code", [("robot36", 8), ("robot72", 12), ("martin1", 44)])
def test_vis_bits(request, fixture, code):
    pcm = request.getfixturevalue(fixture)
    for t0, t1, f in vis_expected(code):
        edge = 1.5 if t1 - t0 <= 10 else 3.0
        assert abs(freq(pcm, t0, t1, edge) - f) <= 15, (t0, f)


def test_durations(robot36, martin1):
    assert abs(len(robot36) / RATE - 36.91) <= 0.01
    assert abs(len(martin1) / RATE - 115.20) <= 0.01
    tot = run_js("out([FMNW_SSTV_ENC.totalSeconds('robot36'),"
                 " FMNW_SSTV_ENC.totalSeconds('martin1')]);", "modes", "enc")
    assert abs(tot[0] - 36.91) <= 0.01
    assert abs(tot[1] - 115.20) <= 0.01


@pytest.mark.parametrize("line", [1, 100, 239])  # Zeile 0 folgt direkt dem 1200-Hz-Stoppbit
def test_sync_positions_exact(robot36, line):
    start = 910 + line * 150.0      # ms, Beginn des Sync-Impulses
    pos = start * RATE / 1000
    assert abs(freq(robot36, start, start + 9, 1.5) - 1200) <= 15
    # Lage: Die 1200-Hz-Energie in einem Fenster von genau 9 ms ist bei
    # richtiger Ausrichtung am größten (Zeltprofil).
    n = int(9 * RATE / 1000)

    def energy(k: int) -> float:
        i0 = int(round(pos)) + k
        c = sum(robot36[i0 + i] * math.cos(2 * math.pi * 1200 * i / RATE) for i in range(n))
        s_ = sum(robot36[i0 + i] * math.sin(2 * math.pi * 1200 * i / RATE) for i in range(n))
        return c * c + s_ * s_

    best = max(range(-20, 21), key=energy)
    assert abs(best) <= 2  # Messverfahren: Nachbarfrequenzen verschieben das Zelt leicht


@pytest.mark.parametrize("fixture", ["robot36", "martin1", "scottie1", "pd50", "bw8"])
def test_no_phase_jumps(request, fixture):
    pcm = request.getfixturevalue(fixture)
    limit = 2 * math.sin(math.pi * 2300 / RATE) * 0.3 * 32767 + 2
    worst = max(abs(b - a) for a, b in zip(pcm, pcm[1:]))
    assert worst <= limit


def test_bad_size_raises():
    r = run_js("""
      try { FMNW_SSTV_ENC.encode('robot36', new Uint8ClampedArray(10)); out('kein Fehler'); }
      catch (e) { out('Fehler'); }""", "modes", "enc")
    assert r == "Fehler"


def test_unknown_mode_raises():
    r = run_js("""
      try { FMNW_SSTV_ENC.encode('martin3', new Uint8ClampedArray(320*256*4)); out('ok'); }
      catch (e) { out('Fehler'); }""", "modes", "enc")
    assert r == "Fehler"


def test_yuv_roundtrip():
    r = run_js("""
      const M = FMNW_SSTV_MODES;
      const bars = [[255,255,255],[255,255,0],[0,255,255],[0,255,0],
                    [255,0,255],[255,0,0],[0,0,255],[0,0,0]];
      out(bars.map(c => M.yuvToRgb(...M.rgbToYuv(...c))));""")
    bars = [[255, 255, 255], [255, 255, 0], [0, 255, 255], [0, 255, 0],
            [255, 0, 255], [255, 0, 0], [0, 0, 255], [0, 0, 0]]
    for got, want in zip(r, bars):
        assert all(abs(g - w) <= 2 for g, w in zip(got, want)), (got, want)


def test_modes_table():
    r = run_js("""
      const M = FMNW_SSTV_MODES;
      out({tg: M.SSTV_TG, r: [M.MODES.robot36.vis, M.MODES.robot36.width, M.MODES.robot36.height],
           m: [M.MODES.martin1.vis, M.MODES.martin1.width, M.MODES.martin1.height],
           v8: M.byVis(8).id, v44: M.byVis(44).id, none: M.byVis(100),
           f0: M.freqForValue(0), f255: M.freqForValue(255)});""")
    assert r == {"tg": 26599, "r": [8, 320, 240], "m": [44, 320, 256],
                 "v8": "robot36", "v44": "martin1", "none": None,
                 "f0": 1500, "f255": 2300}


def test_robot72_duration_and_line(robot72):
    assert abs(len(robot72) / RATE - 72.91) <= 0.01
    # Zeile 0: Sync, Porch, Y, Trenner 1500, Porch, R-Y, Trenner 2300, Porch, B-Y
    t = 910.0
    assert abs(freq(robot72, t, t + 9, 1.5) - 1200) <= 15
    assert abs(freq(robot72, t + 150, t + 154.5, 1.0) - 1500) <= 30
    assert abs(freq(robot72, t + 225, t + 229.5, 1.0) - 2300) <= 30


NEW_IDS = ["robot24", "bw8", "bw12", "martin2", "scottie1", "scottie2", "scottiedx",
           "pd50", "pd90", "pd120", "pd160", "pd180", "pd240", "pd290",
           "p3", "p5", "p7", "mp73", "mp115", "mp140", "mp175"]


@pytest.mark.parametrize("mode", NEW_IDS)
def test_durations_new(mode):
    r = run_js("const p = enc(%r); out([p.length, FMNW_SSTV_MODES.MODES[%r].durationS]);"
               % (mode, mode), "modes", "enc")
    assert abs(r[0] / RATE - r[1]) <= 0.01


def sync_time(mode: str, p: int) -> float:
    return run_js("out(FMNW_SSTV_MODES.syncTimeMs(FMNW_SSTV_MODES.MODES[%r], %d));" % (mode, p),
                  "modes")


def test_scottie_sync_mid_line(scottie1):
    assert abs(freq(scottie1, 910, 919, 1.5) - 1200) <= 15  # Start-Sync vor Periode 0
    for p in (0, 1, 255):
        t = sync_time("scottie1", p)
        assert abs(freq(scottie1, t, t + 9, 1.5) - 1200) <= 15, p


def test_pd_sync_positions():
    pcm = encode_pcm("pd120", 640, 496)
    for p in (0, 1, 247):
        t = sync_time("pd120", p)
        assert abs(freq(pcm, t, t + 20, 1.5) - 1200) <= 15, p


def test_ext_vis_bits():
    pcm = encode_pcm("mp73", 320, 256)
    assert abs(freq(pcm, 610, 640) - 1200) <= 15  # Startbit
    word = 0
    for i in range(16):
        t = 640 + 30 * i
        f = freq(pcm, t, t + 30)
        assert min(abs(f - 1100), abs(f - 1300)) <= 15, i
        if f < 1200:
            word |= 1 << i
    assert word == 0x2523
    assert abs(freq(pcm, 1120, 1150) - 1200) <= 15  # Stoppbit


def test_mono_gray_levels():
    raw = run_js_bytes("""
      const w = 160, h = 120, d = new Uint8ClampedArray(w * h * 4);
      for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
        const v = x < w / 2 ? 0 : 255, i = (y * w + x) * 4;
        d[i] = d[i + 1] = d[i + 2] = v; d[i + 3] = 255; }
      outBytes(FMNW_SSTV_ENC.encode('bw8', d));""", "modes", "enc")
    pcm = list(struct.unpack("<%dh" % (len(raw) // 2), raw))
    t = sync_time("bw8", 10)
    # Sync 6, Porch 0,5, Helligkeit 59,4 ms: linke Hälfte 29,7 ms, rechte danach
    l0 = t + 6.5
    assert abs(freq(pcm, l0, l0 + 29.7, 3) - 1500) <= 30
    assert abs(freq(pcm, l0 + 29.7, l0 + 59.4, 3) - 2300) <= 30

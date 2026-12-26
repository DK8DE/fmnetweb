# SPDX-License-Identifier: GPL-2.0-or-later
"""Gesprächsaufnahmen der aktuellen Talkgroup."""
from __future__ import annotations

import time
import wave
from pathlib import Path

from fmnetweb.recordings import Recordings

SEC = b"\x01\x02" * 16000


class Clk:
    def __init__(self, t: float) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


def _stamp(clk: Clk) -> str:
    return time.strftime("%Y%m%d-%H%M%S", time.localtime(clk.t))


def test_name_with_call(tmp_path):
    clk = Clk(1794744000.0)
    rec = Recordings(tmp_path, clock=clk)
    assert rec.start(26269) is None
    rec.audio(26269, "DL1ABC", SEC)
    path = rec.stop()
    assert path is not None
    assert path.name == "DL1ABC_26269_%s.wav" % _stamp(clk)
    with wave.open(str(path)) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (16000, 1, 2)
        assert w.getnframes() == 16000


def test_name_without_call(tmp_path):
    clk = Clk(1794744000.0)
    rec = Recordings(tmp_path, clock=clk)
    rec.start(262)
    rec.audio(262, "", SEC)
    path = rec.stop()
    assert path is not None
    assert path.name == "262_%s.wav" % _stamp(clk)


def test_rename_when_call_arrives_late(tmp_path):
    clk = Clk(1794744000.0)
    rec = Recordings(tmp_path, clock=clk)
    rec.start(4242)
    rec.audio(4242, "", SEC)
    rec.audio(4242, "DH4M", SEC)
    path = rec.stop()
    assert path is not None
    assert path.name == "DH4M_4242_%s.wav" % _stamp(clk)
    assert list(tmp_path.glob("*.wav")) == [path]


def test_rename_from_talker_without_more_audio(tmp_path):
    clk = Clk(1794744000.0)
    rec = Recordings(tmp_path, clock=clk)
    rec.start(15745)
    rec.audio(15745, "", SEC)
    rec.audio(15745, "DO9BAU-APP", b"")
    path = rec.stop()
    assert path is not None
    assert path.name == "DO9BAU-APP_15745_%s.wav" % _stamp(clk)
    assert list(tmp_path.glob("*.wav")) == [path]


def test_rotation_keeps_twenty(tmp_path):
    clk = Clk(1794744000.0)
    rec = Recordings(tmp_path, clock=clk)
    names = []
    for i in range(21):
        clk.t += 1
        rec.start(262)
        rec.audio(262, "DL1ABC", SEC)
        path = rec.stop()
        assert path is not None
        names.append(path.name)
    left = sorted(p.name for p in tmp_path.glob("*.wav"))
    assert len(left) == 20
    assert names[0] not in left
    assert names[-1] in left


def test_custom_limit_and_delete(tmp_path):
    clk = Clk(1794744000.0)
    rec = Recordings(tmp_path, max_files=2, clock=clk)
    names = []
    for i in range(3):
        clk.t += 1
        rec.start(262)
        rec.audio(262, "DL1ABC", SEC)
        path = rec.stop()
        assert path is not None
        names.append(path.name)
    left = sorted(p.name for p in tmp_path.glob("*.wav"))
    assert len(left) == 2
    assert names[0] not in left
    assert rec.delete(names[-1]) is True
    assert rec.delete(names[-1]) is False
    assert rec.delete("../x.wav") is False
    rec.set_max_files(1)
    assert len(list(tmp_path.glob("*.wav"))) == 1


def test_compress_makes_mp3(tmp_path):
    import shutil
    if not shutil.which("lame") or not shutil.which("ffmpeg"):
        return
    clk = Clk(1794744000.0)
    rec = Recordings(tmp_path, clock=clk)
    rec.start(262)
    rec.audio(262, "DL1ABC", SEC)
    wav = rec.stop()
    assert wav is not None and wav.suffix == ".wav"
    wav_size = wav.stat().st_size
    mp3 = rec.compress(wav)
    assert mp3.suffix == ".mp3"
    assert mp3.stat().st_size < wav_size
    assert not wav.exists()
    pcm = rec.pcm(mp3.name)
    assert pcm is not None and len(pcm) >= 16000
    items = rec.list()
    assert items[0]["name"] == mp3.name
    assert items[0]["duration_s"] >= 0.9


def test_empty_recording_is_dropped(tmp_path):
    rec = Recordings(tmp_path, clock=Clk(1794744000.0))
    rec.start(262)
    assert rec.stop() is None
    assert list(Path(tmp_path).glob("*.wav")) == []

# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Rohmitschnitt der SSTV-Empfangs-PCM."""
from __future__ import annotations

import wave
from pathlib import Path

import pytest

from fmnetweb import config as C
from fmnetweb.capture import SstvCapture
from tests.test_web import Env, FRAME, wait_for  # noqa: F401

TG = 26599
SEC = b"\x01\x02" * 16000  # 1 s PCM


class Clk:
    def __init__(self, t: float = 1794744000.0) -> None:  # 2026-11-15 12:00:00 UTC
        self.t = t

    def __call__(self) -> float:
        return self.t


def _files(d: Path):
    return sorted(d.glob("*.wav"))


def test_wav_valid(tmp_path):
    cap = SstvCapture(tmp_path, clock=Clk())
    for _ in range(3):
        cap.audio(TG, "DL1ABC", SEC)
    cap.stop(TG)
    (f,) = _files(tmp_path)
    with wave.open(str(f)) as w:
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (16000, 1, 2)
        assert w.getnframes() == 48000


def test_name(tmp_path):
    cap = SstvCapture(tmp_path, clock=Clk())
    cap.audio(TG, "DL1ABC", SEC)
    cap.close()
    assert [f.name for f in _files(tmp_path)] == ["26599_DL1ABC_20261115-120000.wav"]


def test_rotation_count(tmp_path):
    clk = Clk()
    cap = SstvCapture(tmp_path, clock=clk)
    for i in range(25):
        clk.t += 1
        cap.audio(TG, "DL1ABC", SEC)
        cap.stop(TG)
    names = [f.name for f in _files(tmp_path)]
    assert len(names) == 20
    # die ältesten fünf (Sekunden 01..05) sind weg
    assert "26599_DL1ABC_20261115-120001.wav" not in names
    assert "26599_DL1ABC_20261115-120025.wav" in names


def test_rotation_size(tmp_path):
    clk = Clk()
    cap = SstvCapture(tmp_path, max_bytes=1024 * 1024, clock=clk)
    for i in range(10):
        clk.t += 1
        for _ in range(10):  # 320 KB je Durchgang
            cap.audio(TG, "DL1ABC", SEC[:32000])
        cap.stop(TG)
        assert sum(f.stat().st_size for f in _files(tmp_path)) <= 1024 * 1024
    assert len(_files(tmp_path)) >= 2


def test_single_file_capped(tmp_path):
    cap = SstvCapture(tmp_path, max_bytes=100_000, clock=Clk())
    for _ in range(10):
        cap.audio(TG, "DL1ABC", SEC)  # 32 KB je Aufruf
    cap.stop(TG)
    (f,) = _files(tmp_path)
    assert f.stat().st_size <= 100_000
    with wave.open(str(f)) as w:
        assert w.getnframes() > 0


def test_rotation_by_mtime_not_name(tmp_path):
    # Uhr sprang zurück: die neueste Datei trägt die älteste Zeit im Namen und darf nicht zuerst weg
    import os
    old = tmp_path / "26599_DL1ABC_20261115-120000.wav"
    new = tmp_path / "26599_DL1ABC_19700101-000005.wav"
    for i, p in enumerate((old, new)):
        p.write_bytes(b"x" * 100)
        os.utime(p, (1000.0 + i * 100, 1000.0 + i * 100))
    cap = SstvCapture(tmp_path, max_files=2, clock=Clk())
    cap.audio(TG, "DO7XY", SEC)
    cap.stop(TG)
    names = {f.name for f in _files(tmp_path)}
    assert old.name not in names
    assert new.name in names and len(names) == 2


def test_disk_total_bounded_while_writing(tmp_path):
    # Spitzenlast: alte Dateien plus die offene Datei bleiben nach jedem Block <= max_bytes
    clk = Clk()
    limit = 1024 * 1024
    cap = SstvCapture(tmp_path, max_bytes=limit, clock=clk)
    for i in range(3):  # drei alte Durchgänge à 320 KB
        clk.t += 1
        for _ in range(10):
            cap.audio(TG, "DL1ABC", SEC[:32000])
        cap.stop(TG)
    clk.t += 1
    for _ in range(25):  # langer Durchgang, 800 KB
        cap.audio(TG, "DO7XY", SEC[:32000])
        cap._f.flush()
        assert sum(f.stat().st_size for f in _files(tmp_path)) <= limit
    cap.stop(TG)
    assert sum(f.stat().st_size for f in _files(tmp_path)) <= limit
    assert any("DO7XY" in f.name for f in _files(tmp_path))


@pytest.mark.parametrize("call, part", [("../x", "_x_"), ("A/B", "_AB_"), (r"..\..", "_UNKNOWN_"),
                                        ("DL1ABC-7", "_DL1ABC-7_")])
def test_callsign_sanitised(tmp_path, call, part):
    d = tmp_path / "cap"
    cap = SstvCapture(d, clock=Clk())
    cap.audio(TG, call, SEC)
    cap.close()
    (f,) = _files(d)
    assert part in f.name and f.parent == d
    assert list(tmp_path.glob("*.wav")) == []  # nichts außerhalb des Verzeichnisses


def test_audio_before_callsign_same_file(tmp_path):
    # Audio vor talker_start: keine eigene UNKNOWN-Datei, die Datei bekommt das Rufzeichen
    cap = SstvCapture(tmp_path, clock=Clk())
    cap.audio(TG, "", SEC[:3200])
    cap.audio(TG, "DL1ABC", SEC)
    cap.audio(TG, "DL1ABC", SEC)
    cap.stop(TG)
    (f,) = _files(tmp_path)
    assert f.name == "26599_DL1ABC_20261115-120000.wav"
    with wave.open(str(f)) as w:
        assert w.getnframes() == 1600 + 2 * 16000


def test_io_error_disables(tmp_path):
    blocker = tmp_path / "capture"
    blocker.write_bytes(b"x")  # Verzeichnis lässt sich nicht anlegen
    cap = SstvCapture(blocker, clock=Clk())
    cap.audio(TG, "DL1ABC", SEC)  # kein Ausnahmefall nach außen
    assert cap.disabled
    cap.audio(TG, "DL1ABC", SEC)
    cap.stop(TG)
    cap.close()


def test_config_default_off(tmp_path):
    assert C.Config().sstv_capture is False
    p = tmp_path / "c.json"
    C.save(C.Config(callsign="DL1ABC", auth_key="k"), p)
    import json
    d = json.loads(p.read_text(encoding="utf-8"))
    d["sstv_capture"] = True
    p.write_text(json.dumps(d), encoding="utf-8")
    cfg = C.load(p)
    assert cfg.sstv_capture is True
    new, errs = C.merge_form(cfg, {})
    assert new is not None and new.sstv_capture is True


async def _station(tmp_path, tg, capture=True):
    e = Env(tmp_path, sstv_capture=capture, monitor_tgs=[262, 9990, 91])
    await e.start()
    e.refl.current_tg = tg
    return e


async def test_station_captures_sstv_rx(tmp_path):
    e = await _station(tmp_path, TG)
    try:
        e.refl.emit("talker_start", {"tg": TG, "callsign": "DL1ABC"})
        for _ in range(3):
            e.refl.emit("audio", {"pcm": FRAME})
        e.refl.emit("talker_stop", {"tg": TG})
        fs = _files(e.data_dir / "capture")
        assert len(fs) == 1 and fs[0].name.startswith("26599_DL1ABC_")
        with wave.open(str(fs[0])) as w:
            assert w.getnframes() == 3 * 320
    finally:
        await e.close()


async def test_station_audio_before_talker_start(tmp_path):
    e = await _station(tmp_path, TG)
    try:
        e.refl.emit("audio", {"pcm": FRAME})  # UDP vor dem TCP-TalkerStart
        e.refl.emit("talker_start", {"tg": TG, "callsign": "DL1ABC"})
        e.refl.emit("audio", {"pcm": FRAME})
        e.refl.emit("talker_stop", {"tg": TG})
        fs = _files(e.data_dir / "capture")
        assert [f.name.split("_")[1] for f in fs] == ["DL1ABC"]
        with wave.open(str(fs[0])) as w:
            assert w.getnframes() == 2 * 320
    finally:
        await e.close()


async def test_station_stop_closes_capture_on_error(tmp_path):
    e = await _station(tmp_path, TG)
    try:
        e.refl.emit("talker_start", {"tg": TG, "callsign": "DL1ABC"})
        e.refl.emit("audio", {"pcm": FRAME})

        async def boom():
            raise RuntimeError("x")
        orig = e.station.aprs.stop
        e.station.aprs.stop = boom
        with pytest.raises(RuntimeError):
            await e.station.stop()
        e.station.aprs.stop = orig
        assert e.station.capture._f is None  # Datei trotzdem geschlossen, Kopf nachgetragen
        with wave.open(str(_files(e.data_dir / "capture")[0])) as w:
            assert w.getnframes() == 320
    finally:
        await e.close()


async def test_station_no_capture_other_tg(tmp_path):
    e = await _station(tmp_path, 91)
    try:
        e.refl.emit("talker_start", {"tg": 91, "callsign": "DL1ABC"})
        e.refl.emit("audio", {"pcm": FRAME})
        e.refl.emit("talker_stop", {"tg": 91})
        assert not list((e.data_dir / "capture").glob("*.wav"))
    finally:
        await e.close()


async def test_station_no_capture_own_tx(tmp_path):
    e = await _station(tmp_path, TG)
    try:
        ws = await e.ws()
        await ws.send_json({"cmd": "ptt", "on": True, "mode": "sstv"})
        assert await wait_for(lambda: e.station.txguard.active)
        e.refl.emit("audio", {"pcm": FRAME})
        e.refl.emit("talker_stop", {"tg": TG})
        assert not list((e.data_dir / "capture").glob("*.wav"))
        await ws.close()
    finally:
        await e.close()


async def test_station_tg_change_closes_file(tmp_path):
    e = await _station(tmp_path, TG)
    try:
        e.refl.emit("talker_start", {"tg": TG, "callsign": "DL1ABC"})
        e.refl.emit("audio", {"pcm": FRAME})
        e.station._select(91)
        with wave.open(str(_files(e.data_dir / "capture")[0])) as w:
            assert w.getnframes() == 320  # Kopf ist nachgetragen
    finally:
        await e.close()


async def test_station_off_by_default(tmp_path):
    e = await _station(tmp_path, TG, capture=False)
    try:
        e.refl.emit("talker_start", {"tg": TG, "callsign": "DL1ABC"})
        e.refl.emit("audio", {"pcm": FRAME})
        e.refl.emit("talker_stop", {"tg": TG})
        assert not (e.data_dir / "capture").exists()
    finally:
        await e.close()

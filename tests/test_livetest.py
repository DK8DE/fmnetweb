from __future__ import annotations

import asyncio
import json
import wave

from fmnetweb import protocol as P
from tests.fake_reflector import FakeReflector, wait_until
from tools import livetest


async def _echo(fake: FakeReflector, tg: int = 9990) -> None:
    """Spielt nach dem Flush des Clients dessen Audio als ECHOTEST zurück."""
    await wait_until(lambda: P.UDP_FLUSH in fake.udp_types(), timeout=10)
    audio = [u[3] for u in fake.udp_received if u[0] == P.UDP_AUDIO]
    fake.talker_start(tg, "ECHOTEST")
    for i, a in enumerate(audio):
        fake.send_udp(P.UDP_AUDIO, i, a)
        if i % 10 == 0:
            await asyncio.sleep(0.005)
    await asyncio.sleep(0.2)
    fake.send_udp(P.UDP_FLUSH, len(audio) + 1)
    fake.talker_stop(tg, "ECHOTEST")


def _cfg(tmp_path):
    p = tmp_path / "live.json"
    p.write_text(json.dumps({"callsign": "DL0TST", "auth_key": "geheim"}))
    return p


async def test_livetest_ok_against_fake(tmp_path, capsys):
    fake = FakeReflector(auth_key="geheim")
    await fake.start()
    out = tmp_path / "echo.wav"
    echo = asyncio.ensure_future(_echo(fake))
    try:
        code = await livetest.run(livetest.parse_args(
            [str(_cfg(tmp_path)), "--host", "127.0.0.1", "--port", str(fake.port),
             "--seconds", "15", "--out", str(out)]))
        await echo
    finally:
        await fake.stop()
    text = capsys.readouterr().out
    assert code == 0
    assert "OK: Login, TG 9990, Echo empfangen (3,0 s)" in text
    assert "geheim" not in text
    with wave.open(str(out), "rb") as w:
        assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 16000)
        assert abs(w.getnframes() / 16000 - 3.0) < 0.1
    assert (P.SELECT_TG, {"tg": 9990}) in fake.received
    assert (P.TG_MONITOR, {"tgs": {9990}}) in fake.received


async def test_livetest_uses_tg_option(tmp_path, capsys):
    fake = FakeReflector(auth_key="geheim")
    await fake.start()
    echo = asyncio.ensure_future(_echo(fake, tg=9998))
    try:
        code = await livetest.run(livetest.parse_args(
            [str(_cfg(tmp_path)), "--host", "127.0.0.1", "--port", str(fake.port),
             "--seconds", "15", "--out", str(tmp_path / "e.wav"), "--tg", "9998"]))
        await echo
    finally:
        await fake.stop()
    text = capsys.readouterr().out
    assert code == 0
    assert "OK: Login, TG 9998, Echo empfangen" in text
    assert (P.SELECT_TG, {"tg": 9998}) in fake.received
    assert (P.TG_MONITOR, {"tgs": {9998}}) in fake.received


async def test_livetest_fails_without_echo(tmp_path, capsys):
    fake = FakeReflector(auth_key="geheim")
    await fake.start()
    try:
        code = await livetest.run(livetest.parse_args(
            [str(_cfg(tmp_path)), "--host", "127.0.0.1", "--port", str(fake.port),
             "--seconds", "4", "--out", str(tmp_path / "e.wav")]))
    finally:
        await fake.stop()
    assert code == 1
    assert "FEHLER" in capsys.readouterr().out

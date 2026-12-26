"""TCP-Audio-API: Talkgroup, PCM, Opus, Passwort, Sendeschutz, SSTV."""
from __future__ import annotations

import asyncio
import json
import socket
import struct
from typing import Any, Dict, Optional, Tuple

import pytest

from fmnetweb.opus import OpusDecoder, OpusEncoder, OpusUnavailable
from tests.test_web import FRAME, PASSWORD, Env, recv_json, is_state

HEAD = struct.Struct("!BI")
SSTV_TG = 26599


def free_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


class Client:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader = reader
        self.writer = writer

    async def close(self) -> None:
        self.writer.close()
        try:
            await self.writer.wait_closed()
        except (ConnectionError, OSError):
            pass

    async def send_json(self, msg: Dict[str, Any]) -> None:
        raw = json.dumps(msg).encode("utf-8")
        self.writer.write(HEAD.pack(1, len(raw)) + raw)
        await self.writer.drain()

    async def send_audio(self, payload: bytes) -> None:
        self.writer.write(HEAD.pack(2, len(payload)) + payload)
        await self.writer.drain()

    async def read(self, timeout: float = 2.0) -> Tuple[int, bytes]:
        head = await asyncio.wait_for(self.reader.readexactly(5), timeout)
        kind, size = HEAD.unpack(head)
        data = await asyncio.wait_for(self.reader.readexactly(size), timeout) if size else b""
        return kind, data

    async def json(self, timeout: float = 2.0) -> Dict[str, Any]:
        kind, data = await self.read(timeout)
        assert kind == 1
        return json.loads(data.decode("utf-8"))

    async def cmd(self, msg: Dict[str, Any]) -> Dict[str, Any]:
        await self.send_json(msg)
        return await self.json()


async def connect(port: int) -> Client:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    client = Client(reader, writer)
    hello = await client.json()
    assert hello["type"] == "hello"
    client.hello = hello  # type: ignore[attr-defined]
    return client


async def start_api(tmp_path, **over: Any) -> Tuple[Env, int]:
    port = over.pop("api_port", free_port())
    env = Env(tmp_path, api_enabled=True, api_port=port, **over)
    await env.start()
    return env, port


def opus_ok() -> bool:
    try:
        OpusEncoder()
        return True
    except OpusUnavailable:
        return False


async def test_disabled_api_opens_no_port(tmp_path):
    port = free_port()
    env = Env(tmp_path, api_enabled=False, api_port=port)
    await env.start()
    try:
        with pytest.raises(OSError):
            await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), 1)
    finally:
        await env.close()


async def test_get_and_set_tg(tmp_path):
    env, port = await start_api(tmp_path)
    client = await connect(port)
    try:
        assert client.hello["tg"] == 262  # type: ignore[attr-defined]
        got = await client.cmd({"cmd": "get_tg"})
        assert got["type"] == "ok" and got["tg"] == 262
        changed = await client.cmd({"cmd": "set_tg", "tg": 20})
        assert changed["type"] == "ok" and changed["tg"] == 20
        assert env.refl.current_tg == 20
        back = await client.cmd({"cmd": "set_tg", "tg": 262})
        assert back["tg"] == 262
    finally:
        await client.close()
        await env.close()


async def test_pcm_receive_and_send(tmp_path):
    env, port = await start_api(tmp_path)
    client = await connect(port)
    try:
        assert (await client.cmd({"cmd": "rx", "on": True}))["on"] is True
        env.refl.emit("audio", {"pcm": FRAME})
        kind, data = await client.read()
        assert kind == 2 and data == FRAME

        ptt = await client.cmd({"cmd": "ptt", "on": True})
        assert ptt["type"] == "ok" and ptt["on"] is True
        await client.send_audio(FRAME)
        await asyncio.sleep(0.05)
        assert env.refl.sent == [FRAME]
        assert (await client.cmd({"cmd": "ptt", "on": False}))["on"] is False
    finally:
        await client.close()
        await env.close()


async def test_opus_switch(tmp_path):
    if not opus_ok():
        pytest.skip("libopus fehlt")
    env, port = await start_api(tmp_path)
    client = await connect(port)
    try:
        switched = await client.cmd({"cmd": "codec", "codec": "opus"})
        assert switched["type"] == "ok" and switched["codec"] == "opus"
        await client.cmd({"cmd": "rx", "on": True})
        env.refl.emit("audio", {"pcm": FRAME})
        kind, data = await client.read()
        assert kind == 2 and data != FRAME
        assert OpusDecoder().decode(data) == FRAME or len(OpusDecoder().decode(data)) == 640

        await client.cmd({"cmd": "ptt", "on": True})
        packet = OpusEncoder().encode(FRAME)
        await client.send_audio(packet)
        await asyncio.sleep(0.05)
        assert len(env.refl.sent) == 1 and len(env.refl.sent[0]) == 640
        await client.cmd({"cmd": "ptt", "on": False})
    finally:
        await client.close()
        await env.close()


async def test_wrong_password(tmp_path):
    env, port = await start_api(tmp_path, api_require_password=True)
    client = await connect(port)
    try:
        assert client.hello["auth_required"] is True  # type: ignore[attr-defined]
        denied = await client.cmd({"cmd": "get_tg"})
        assert denied["type"] == "error"
        bad = await client.cmd({"cmd": "auth", "password": "falsch"})
        assert bad["type"] == "error" and "Passwort" in bad["text"]
        ok = await client.cmd({"cmd": "auth", "password": PASSWORD})
        assert ok["type"] == "ok"
        got = await client.cmd({"cmd": "get_tg"})
        assert got["tg"] == 262
    finally:
        await client.close()
        await env.close()


async def test_second_transmitter_rejected(tmp_path):
    env, port = await start_api(tmp_path)
    first = await connect(port)
    second = await connect(port)
    try:
        assert (await first.cmd({"cmd": "ptt", "on": True}))["on"] is True
        denied = await second.cmd({"cmd": "ptt", "on": True})
        assert denied["type"] == "error"
        assert "sendet" in denied["text"]
        await first.cmd({"cmd": "ptt", "on": False})
    finally:
        await first.close()
        await second.close()
        await env.close()


async def test_sstv_auto_yields_to_api_stream(tmp_path):
    env, port = await start_api(tmp_path)
    client = await connect(port)
    try:
        env.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL1PIC"})
        assert await _wait(lambda: env.refl.current_tg == SSTV_TG)
        rx = await client.cmd({"cmd": "rx", "on": True})
        assert rx["on"] is True
        assert await _wait(lambda: env.refl.current_tg == 262)
        env.refl.emit("talker_stop", {"tg": SSTV_TG, "callsign": "DL1PIC"})
        env.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL2PIC"})
        await asyncio.sleep(0.05)
        assert env.refl.current_tg == 262
    finally:
        await client.close()
        await env.close()


async def test_settings_restart_api_listener(tmp_path):
    env, port = await start_api(tmp_path)
    new_port = free_port()
    try:
        await env.login()
        r = await env.client.post("/api/settings", headers=env.auth,
                                  json={"api_port": new_port})
        assert r.status == 200, await r.text()
        with pytest.raises(OSError):
            await asyncio.wait_for(asyncio.open_connection("127.0.0.1", port), 1)
        client = await connect(new_port)
        assert client.hello["tg"] == 262  # type: ignore[attr-defined]
        await client.close()
    finally:
        await env.close()


async def _wait(pred, timeout: float = 2.0) -> bool:
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while loop.time() < end:
        if pred():
            return True
        await asyncio.sleep(0.02)
    return False


async def test_repeated_wrong_password_disconnects(tmp_path, monkeypatch):
    from fmnetweb import api_tcp
    monkeypatch.setattr(api_tcp, "AUTH_FAIL_DELAY_S", 0.0)
    env, port = await start_api(tmp_path, api_require_password=True)
    client = await connect(port)
    try:
        for _ in range(api_tcp.AUTH_MAX_FAILS - 1):
            assert (await client.cmd({"cmd": "auth", "password": "falsch"}))["type"] == "error"
        with pytest.raises((asyncio.IncompleteReadError, ConnectionError)):
            await client.cmd({"cmd": "auth", "password": "falsch"})
    finally:
        await client.close()
        await env.close()

# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""TCP-Audio-API: TG abfragen und setzen, Empfang und Senden als Stream.

Eine Verbindung trägt Nachrichten mit 5-Byte-Kopf: Typ (1 JSON, 2 Audio)
und Länge als 32-Bit big-endian, danach die Nutzdaten.
"""
from __future__ import annotations

import asyncio
import json
import logging
import struct
from typing import Any, Dict, Optional

from . import config as C
from .opus import OpusDecoder, OpusEncoder, OpusError, OpusUnavailable

log = logging.getLogger(__name__)

HEAD = struct.Struct("!BI")
TYPE_JSON = 1
TYPE_AUDIO = 2
MAX_JSON = 4096
MAX_AUDIO = 4000
FRAME_BYTES = 640
MAX_SESSIONS = 8
AUTH_FAIL_DELAY_S = 1.0
AUTH_MAX_FAILS = 3


def pack(kind: int, payload: bytes) -> bytes:
    return HEAD.pack(kind, len(payload)) + payload


class ApiTcpServer:
    """Startet und stoppt den Listener passend zur aktuellen Konfiguration."""

    def __init__(self, station: Any) -> None:
        self.station = station
        self._server: Optional[asyncio.AbstractServer] = None
        self._sessions: set = set()
        self._bound: Optional[tuple] = None
        self.auth_lock = asyncio.Lock()  # höchstens eine Passwortprüfung gleichzeitig

    async def sync(self) -> None:
        cfg = self.station.cfg
        want = (bool(cfg.api_enabled), int(cfg.api_port))
        if self._bound == want and (self._server is not None or not want[0]):
            return
        await self.stop()
        if not want[0]:
            self._bound = want
            return
        try:
            self._server = await asyncio.start_server(
                self._accept, "0.0.0.0", want[1])
        except OSError as exc:
            log.error("Audio-API auf Port %d nicht nutzbar: %s", want[1], exc)
            self._server = None
            self._bound = None
            return
        self._bound = want
        log.info("Audio-API: tcp://0.0.0.0:%d", want[1])

    async def stop(self) -> None:
        sessions, self._sessions = self._sessions, set()
        for sess in sessions:
            sess.close()
        server, self._server = self._server, None
        self._bound = None
        if server is not None:
            server.close()
            await server.wait_closed()

    async def _accept(self, reader: asyncio.StreamReader,
                      writer: asyncio.StreamWriter) -> None:
        if len(self._sessions) >= MAX_SESSIONS:
            writer.close()
            return
        sess = _Session(self.station, reader, writer, self.auth_lock)
        self._sessions.add(sess)
        try:
            await sess.run()
        finally:
            self._sessions.discard(sess)
            sess.close()


class _Session:
    def __init__(self, station: Any, reader: asyncio.StreamReader,
                 writer: asyncio.StreamWriter, auth_lock: asyncio.Lock) -> None:
        self.station = station
        self._auth_lock = auth_lock
        self._auth_fails = 0
        self.reader = reader
        self.writer = writer
        self.owner = "api-%d" % id(self)
        self.codec = "pcm"
        self.rx = False
        self.tx = False
        self.held = False
        self.authed = False
        self._enc: Optional[OpusEncoder] = None
        self._dec: Optional[OpusDecoder] = None
        self._out: asyncio.Queue = asyncio.Queue(maxsize=50)
        self._writer_task: Optional[asyncio.Task] = None
        self._closed = False

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._release()
        if self._writer_task is not None:
            self._writer_task.cancel()
        try:
            self.writer.close()
        except Exception:
            pass

    def _need_auth(self) -> bool:
        cfg = self.station.cfg
        return bool(cfg.api_require_password and cfg.web_password_hash)

    def _hold(self, on: bool) -> None:
        if on and not self.held:
            self.held = True
            self.station.api_stream(True)
        elif not on and self.held and not self.rx and not self.tx:
            self.held = False
            self.station.api_stream(False)

    def _release(self) -> None:
        if self.rx:
            self.rx = False
            self.station.api_unlisten(self._on_pcm)
        if self.tx:
            self.tx = False
            self.station.api_drop(self.owner)
        if self.held:
            self.held = False
            self.station.api_stream(False)

    def _on_pcm(self, pcm: bytes) -> None:
        if self._closed or not self.rx or self.tx:
            return
        try:
            payload = pcm if self.codec == "pcm" else self._encoder().encode(pcm)
        except (OpusError, OpusUnavailable, ValueError):
            log.exception("Audio-API: Empfangston nicht kodierbar")
            return
        try:
            self._out.put_nowait(pack(TYPE_AUDIO, payload))
        except asyncio.QueueFull:
            try:
                self._out.get_nowait()
            except asyncio.QueueEmpty:
                pass
            try:
                self._out.put_nowait(pack(TYPE_AUDIO, payload))
            except asyncio.QueueFull:
                pass

    def _encoder(self) -> OpusEncoder:
        if self._enc is None:
            self._enc = OpusEncoder()
        return self._enc

    def _decoder(self) -> OpusDecoder:
        if self._dec is None:
            self._dec = OpusDecoder()
        return self._dec

    async def _send_json(self, msg: Dict[str, Any]) -> None:
        raw = json.dumps(msg, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        await self._out.put(pack(TYPE_JSON, raw))

    async def _pump(self) -> None:
        try:
            while True:
                data = await self._out.get()
                self.writer.write(data)
                await self.writer.drain()
        except (asyncio.CancelledError, ConnectionError, OSError):
            return

    async def run(self) -> None:
        self._writer_task = asyncio.get_running_loop().create_task(self._pump())
        hello = {"type": "hello", "codec": self.codec, "rx": False,
                 "auth_required": self._need_auth()}
        hello.update(self.station.api_status())
        await self._send_json(hello)
        try:
            while not self._closed:
                head = await self.reader.readexactly(HEAD.size)
                kind, size = HEAD.unpack(head)
                limit = MAX_JSON if kind == TYPE_JSON else MAX_AUDIO
                if kind not in (TYPE_JSON, TYPE_AUDIO) or size > limit:
                    await self._send_json({"type": "error", "text": "Ungültige Nachricht"})
                    return
                payload = await self.reader.readexactly(size) if size else b""
                if kind == TYPE_JSON:
                    await self._on_json(payload)
                else:
                    await self._on_audio(payload)
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            return
        finally:
            self.close()

    async def _on_json(self, payload: bytes) -> None:
        try:
            msg = json.loads(payload.decode("utf-8"))
        except (UnicodeError, ValueError):
            await self._send_json({"type": "error", "text": "Ungültiges JSON"})
            return
        if not isinstance(msg, dict):
            await self._send_json({"type": "error", "text": "Ungültige Nachricht"})
            return
        cmd = msg.get("cmd")
        if cmd == "auth":
            await self._auth(msg.get("password"))
            return
        if self._need_auth() and not self.authed:
            await self._send_json({"type": "error", "text": "Passwort fehlt"})
            return
        if cmd == "get_tg":
            body = {"type": "ok", "cmd": "get_tg"}
            body.update(self.station.api_status())
            await self._send_json(body)
            return
        if cmd == "set_tg":
            err = self.station.api_set_tg(msg.get("tg"))
            if err:
                await self._send_json({"type": "error", "text": err})
                return
            body = {"type": "ok", "cmd": "set_tg"}
            body.update(self.station.api_status())
            await self._send_json(body)
            return
        if cmd == "codec":
            codec = msg.get("codec")
            if codec not in ("pcm", "opus"):
                await self._send_json({"type": "error", "text": "Codec muss pcm oder opus sein"})
                return
            if codec == "opus":
                try:
                    self._encoder()
                    self._decoder()
                except OpusUnavailable:
                    await self._send_json({"type": "error", "text": "libopus fehlt"})
                    return
            self.codec = codec
            await self._send_json({"type": "ok", "cmd": "codec", "codec": codec})
            return
        if cmd == "rx":
            on = msg.get("on")
            if not isinstance(on, bool):
                await self._send_json({"type": "error", "text": "Ungültige Nachricht"})
                return
            if on and not self.rx:
                self.rx = True
                self.station.api_listen(self._on_pcm)
                self._hold(True)
            elif not on and self.rx:
                self.rx = False
                self.station.api_unlisten(self._on_pcm)
                self._hold(False)
            await self._send_json({"type": "ok", "cmd": "rx", "on": self.rx})
            return
        if cmd == "ptt":
            on = msg.get("on")
            if not isinstance(on, bool):
                await self._send_json({"type": "error", "text": "Ungültige Nachricht"})
                return
            if on:
                err = self.station.api_ptt(self.owner, True)
                if err:
                    await self._send_json({"type": "error", "text": err})
                    return
                self.tx = True
                self._hold(True)
            elif self.tx:
                self.station.api_ptt(self.owner, False)
                self.tx = False
                self._hold(False)
            await self._send_json({"type": "ok", "cmd": "ptt", "on": self.tx})
            return
        await self._send_json({"type": "error", "text": "Unbekannter Befehl"})

    async def _auth(self, password: Any) -> None:
        if not self._need_auth():
            self.authed = True
            await self._send_json({"type": "ok", "cmd": "auth"})
            return
        pw = password if isinstance(password, str) else ""
        async with self._auth_lock:
            # PBKDF2 im Thread, sonst stockt der Ton; nach Fehlern warten alle
            ok = await asyncio.get_running_loop().run_in_executor(
                None, C.check_password, pw, self.station.cfg.web_password_hash)
            if not ok:
                await asyncio.sleep(AUTH_FAIL_DELAY_S)
        if ok:
            self.authed = True
            await self._send_json({"type": "ok", "cmd": "auth"})
            return
        self._auth_fails += 1
        log.warning("Audio-API: falsches Passwort von %s", self.writer.get_extra_info("peername"))
        if self._auth_fails >= AUTH_MAX_FAILS:
            self.close()
            return
        await self._send_json({"type": "error", "text": "Passwort falsch"})

    async def _on_audio(self, payload: bytes) -> None:
        if self._need_auth() and not self.authed:
            await self._send_json({"type": "error", "text": "Passwort fehlt"})
            return
        if not self.tx:
            await self._send_json({"type": "error", "text": "Senden nicht möglich: Sendetaste nicht gedrückt"})
            return
        try:
            pcm = payload if self.codec == "pcm" else self._decoder().decode(payload)
        except (OpusError, OpusUnavailable, ValueError):
            await self._send_json({"type": "error", "text": "Audio nicht lesbar"})
            return
        if len(pcm) != FRAME_BYTES:
            await self._send_json({"type": "error", "text": "Audio muss 20 ms lang sein"})
            return
        self.station.api_audio(self.owner, pcm)

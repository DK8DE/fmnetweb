"""Test-Reflektor: spricht den SvxLink-V2-Login über TCP und UDP auf 127.0.0.1."""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import socket
import struct
from typing import Any, Callable, Dict, List, Optional, Tuple

from fmnetweb import protocol as P


def _str(s: str) -> bytes:
    b = s.encode("utf-8")
    return struct.pack(">H", len(b)) + b


def _strvec(items) -> bytes:
    return struct.pack(">H", len(items)) + b"".join(_str(i) for i in items)


def enc_challenge(ch: bytes) -> bytes:
    return struct.pack(">HH", P.AUTH_CHALLENGE, len(ch)) + ch


def enc_auth_ok() -> bytes:
    return struct.pack(">H", P.AUTH_OK)


def enc_error(msg: str) -> bytes:
    return struct.pack(">H", P.ERROR) + _str(msg)


def enc_server_info(client_id: int, nodes, codecs) -> bytes:
    return struct.pack(">HHH", P.SERVER_INFO, 0, client_id) + _strvec(nodes) + _strvec(codecs)


def enc_talker(start: bool, tg: int, callsign: str) -> bytes:
    t = P.TALKER_START if start else P.TALKER_STOP
    return struct.pack(">HI", t, tg) + _str(callsign)


class _Cur:
    def __init__(self, d: bytes) -> None:
        self.d = d
        self.p = 0

    def u16(self) -> int:
        v = struct.unpack_from(">H", self.d, self.p)[0]
        self.p += 2
        return v

    def u32(self) -> int:
        v = struct.unpack_from(">I", self.d, self.p)[0]
        self.p += 4
        return v

    def raw(self) -> bytes:
        n = self.u16()
        b = self.d[self.p:self.p + n]
        self.p += n
        return b


def parse_client_msg(payload: bytes) -> Tuple[int, Dict[str, Any]]:
    """Dekodiert Client->Server-Nachrichten (nur was die Tests brauchen)."""
    c = _Cur(payload)
    t = c.u16()
    f: Dict[str, Any] = {}
    if t == P.PROTO_VER:
        f = {"major": c.u16(), "minor": c.u16()}
    elif t == P.AUTH_RESPONSE:
        f = {"callsign": c.raw().decode("utf-8"), "digest": c.raw()}
    elif t == P.NODE_INFO:
        f = {"json": json.loads(c.raw().decode("utf-8"))}
    elif t == P.SELECT_TG:
        f = {"tg": c.u32()}
    elif t == P.TG_MONITOR:
        f = {"tgs": {c.u32() for _ in range(c.u16())}}
    return t, f


class _UdpProto(asyncio.DatagramProtocol):
    def __init__(self, owner: "FakeReflector") -> None:
        self.owner = owner

    def datagram_received(self, data: bytes, addr) -> None:
        self.owner.udp_addr = addr
        self.owner.udp_received.append(P.dec_udp(data))


class FakeReflector:
    def __init__(self, auth_key: str = "test", client_id: int = 4711,
                 codecs=("OPUS",), error_msg: Optional[str] = None,
                 error_after_login: Optional[str] = None,
                 drop_after_login: bool = False) -> None:
        self.auth_key = auth_key
        self.client_id = client_id
        self.codecs = list(codecs)
        self.error_msg = error_msg
        self.error_after_login = error_after_login
        self.drop_after_login = drop_after_login
        self.port = 0
        self.received: List[Tuple[int, Dict[str, Any]]] = []
        self.udp_received: List[Tuple[int, int, int, Optional[bytes]]] = []
        self.udp_addr = None
        self.connections = 0
        self._server: Optional[asyncio.AbstractServer] = None
        self._udp: Optional[asyncio.DatagramTransport] = None
        self._writers: List[asyncio.StreamWriter] = []

    # --- Lebenszyklus ---------------------------------------------------
    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        for _ in range(20):
            server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
            port = server.sockets[0].getsockname()[1]
            try:
                udp, _ = await loop.create_datagram_endpoint(
                    lambda: _UdpProto(self), local_addr=("127.0.0.1", port),
                    family=socket.AF_INET)
            except OSError:
                server.close()
                await server.wait_closed()
                continue
            self._server, self._udp, self.port = server, udp, port
            return
        raise RuntimeError("Kein freier Port für den Fake-Reflektor")

    async def stop(self) -> None:
        for w in self._writers:
            w.close()
        for w in self._writers:
            try:
                await w.wait_closed()
            except Exception:
                pass
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
        if self._udp is not None:
            self._udp.close()

    # --- TCP ------------------------------------------------------------
    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connections += 1
        self._writers.append(writer)
        fr = P.FrameReader(max_size=65536)
        challenge = os.urandom(20)
        try:
            while True:
                data = await reader.read(4096)
                if not data:
                    break
                for payload in fr.feed(data):
                    t, f = parse_client_msg(payload)
                    self.received.append((t, f))
                    if t == P.NODE_INFO and self.error_after_login is not None:
                        self._write(writer, enc_error(self.error_after_login))
                        writer.close()
                    elif t == P.NODE_INFO and self.drop_after_login:
                        writer.close()
                    elif t == P.PROTO_VER:
                        self._write(writer, enc_challenge(challenge))
                    elif t == P.AUTH_RESPONSE:
                        good = hmac.new(self.auth_key.encode(), challenge, hashlib.sha1).digest()
                        if self.error_msg is not None:
                            self._write(writer, enc_error(self.error_msg))
                        elif not hmac.compare_digest(good, f["digest"]):
                            self._write(writer, enc_error("Access denied"))
                        else:
                            # AuthOk und ServerInfo bewusst in einem Segment
                            writer.write(P.frame(enc_auth_ok())
                                         + P.frame(enc_server_info(
                                             self.client_id, ["DL0AAA"], self.codecs)))
        except (ConnectionError, P.ProtocolError):
            pass
        finally:
            writer.close()

    def _write(self, writer: asyncio.StreamWriter, payload: bytes) -> None:
        writer.write(P.frame(payload))

    def send_tcp(self, payload: bytes) -> None:
        for w in self._writers:
            if not w.is_closing():
                self._write(w, payload)

    def talker_start(self, tg: int, callsign: str) -> None:
        self.send_tcp(enc_talker(True, tg, callsign))

    def talker_stop(self, tg: int, callsign: str) -> None:
        self.send_tcp(enc_talker(False, tg, callsign))

    def send_error(self, msg: str) -> None:
        self.send_tcp(enc_error(msg))

    def drop_clients(self) -> None:
        for w in self._writers:
            w.close()

    # --- UDP ------------------------------------------------------------
    def send_udp(self, type: int, seq: int = 0, audio: Optional[bytes] = None,
                 client_id: Optional[int] = None) -> None:
        assert self._udp is not None and self.udp_addr is not None
        cid = self.client_id if client_id is None else client_id
        self._udp.sendto(P.enc_udp(type, cid, seq, audio), self.udp_addr)

    def tcp_types(self) -> List[int]:
        return [t for t, _ in self.received]

    def udp_types(self) -> List[int]:
        return [u[0] for u in self.udp_received]


async def wait_until(pred: Callable[[], bool], timeout: float = 3.0) -> None:
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not pred():
        if loop.time() > end:
            raise AssertionError("Bedingung nicht erfüllt innerhalb %.1f s" % timeout)
        await asyncio.sleep(0.01)

# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Kodierung und Dekodierung des SvxLink-Reflektor-Protokolls V2."""
from __future__ import annotations

import hashlib
import hmac
import json
import struct
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

MSG_HEARTBEAT = 1
PROTO_VER = 5
AUTH_CHALLENGE = 10
AUTH_RESPONSE = 11
AUTH_OK = 12
ERROR = 13
SERVER_INFO = 100
NODE_LIST = 101
NODE_JOINED = 102
NODE_LEFT = 103
TALKER_START = 104
TALKER_STOP = 105
SELECT_TG = 106
TG_MONITOR = 107
REQUEST_QSY = 109
STATE_EVENT = 110
NODE_INFO = 111

UDP_HEARTBEAT = 1
UDP_AUDIO = 101
UDP_FLUSH = 102
UDP_ALL_FLUSHED = 103


class ProtocolError(Exception):
    """Ungültige oder unvollständige Protokolldaten."""


@dataclass
class Msg:
    type: int
    fields: Dict[str, object] = field(default_factory=dict)


def frame(payload: bytes) -> bytes:
    return struct.pack(">I", len(payload)) + payload


class FrameReader:
    """Setzt TCP-Datenstrom zu vollständigen Payloads zusammen."""

    def __init__(self, max_size: int = 64) -> None:
        self.max_size = max_size
        self._buf = bytearray()

    def feed(self, data: bytes) -> List[bytes]:
        self._buf += data
        out: List[bytes] = []
        while len(self._buf) >= 4:
            (n,) = struct.unpack_from(">I", self._buf, 0)
            if n > self.max_size:
                raise ProtocolError("Frame zu groß: %d Bytes (max. %d)" % (n, self.max_size))
            if len(self._buf) < 4 + n:
                break
            out.append(bytes(self._buf[4:4 + n]))
            del self._buf[:4 + n]
        return out


# --- Encoder -----------------------------------------------------------

def _str(s: str) -> bytes:
    b = s.encode("utf-8")
    if len(b) > 0xFFFF:
        raise ProtocolError("Zeichenkette zu lang")
    return struct.pack(">H", len(b)) + b


def _bytes_vec(b: bytes) -> bytes:
    if len(b) > 0xFFFF:
        raise ProtocolError("Vektor zu lang")
    return struct.pack(">H", len(b)) + b


def enc_proto_ver(major: int = 2, minor: int = 0) -> bytes:
    return struct.pack(">HHH", PROTO_VER, major, minor)


def enc_auth_response(callsign: str, auth_key: str, challenge: bytes) -> bytes:
    digest = hmac.new(auth_key.encode("utf-8"), challenge, hashlib.sha1).digest()
    return struct.pack(">H", AUTH_RESPONSE) + _str(callsign) + _bytes_vec(digest)


def enc_heartbeat() -> bytes:
    return struct.pack(">H", MSG_HEARTBEAT)


def enc_select_tg(tg: int) -> bytes:
    return struct.pack(">HI", SELECT_TG, tg)


def enc_tg_monitor(tgs: Iterable[int]) -> bytes:
    s = sorted(set(tgs))
    return struct.pack(">HH", TG_MONITOR, len(s)) + b"".join(struct.pack(">I", t) for t in s)


def enc_node_info(info: dict) -> bytes:
    js = json.dumps(info, separators=(",", ":"), ensure_ascii=False)
    return struct.pack(">H", NODE_INFO) + _str(js)


# --- Decoder -----------------------------------------------------------

class _Cur:
    def __init__(self, data: bytes, pos: int = 0) -> None:
        self.d = data
        self.p = pos

    def _take(self, n: int) -> bytes:
        if self.p + n > len(self.d):
            raise ProtocolError("Nachricht abgeschnitten")
        b = self.d[self.p:self.p + n]
        self.p += n
        return b

    def u16(self) -> int:
        return struct.unpack(">H", self._take(2))[0]

    def u32(self) -> int:
        return struct.unpack(">I", self._take(4))[0]

    def string(self) -> str:
        raw = self._take(self.u16())
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return raw.decode("latin-1")

    def strvec(self) -> List[str]:
        return [self.string() for _ in range(self.u16())]

    def bytevec(self) -> bytes:
        return bytes(self._take(self.u16()))


def decode(payload: bytes) -> Msg:
    c = _Cur(payload)
    t = c.u16()
    if t == AUTH_CHALLENGE:
        return Msg(t, {"challenge": c.bytevec()})
    if t == ERROR:
        return Msg(t, {"msg": c.string()})
    if t == SERVER_INFO:
        c.u16()  # reserviert
        cid = c.u16()
        nodes = c.strvec()
        codecs = c.strvec()
        return Msg(t, {"client_id": cid, "nodes": nodes, "codecs": codecs})
    if t == NODE_LIST:
        return Msg(t, {"nodes": c.strvec()})
    if t in (NODE_JOINED, NODE_LEFT):
        return Msg(t, {"callsign": c.string()})
    if t in (TALKER_START, TALKER_STOP):
        tg = c.u32()
        return Msg(t, {"tg": tg, "callsign": c.string()})
    if t == STATE_EVENT:
        src = c.string()
        name = c.string()
        return Msg(t, {"src": src, "name": name, "msg": c.string()})
    return Msg(t, {})


# --- UDP ---------------------------------------------------------------

def enc_udp(type: int, client_id: int, seq: int, audio: Optional[bytes] = None) -> bytes:
    head = struct.pack(">HHH", type, client_id, seq)
    if audio is not None:
        return head + _bytes_vec(audio)
    return head


def dec_udp(data: bytes) -> Tuple[int, int, int, Optional[bytes]]:
    c = _Cur(data)
    t = c.u16()
    cid = c.u16()
    seq = c.u16()
    audio = c.bytevec() if t == UDP_AUDIO else None
    return t, cid, seq, audio

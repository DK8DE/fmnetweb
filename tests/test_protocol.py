from __future__ import annotations

import hashlib
import hmac
import json
import struct

import pytest

from fmnetweb.protocol import (
    AUTH_CHALLENGE, ERROR, NODE_JOINED, NODE_LEFT, NODE_LIST, SERVER_INFO,
    STATE_EVENT, TALKER_START, TALKER_STOP, UDP_AUDIO, UDP_HEARTBEAT,
    FrameReader, ProtocolError, decode, dec_udp, enc_auth_response,
    enc_heartbeat, enc_node_info, enc_proto_ver, enc_select_tg,
    enc_tg_monitor, enc_udp, frame,
)


def _str(s: str) -> bytes:
    b = s.encode("utf-8")
    return struct.pack(">H", len(b)) + b


def _strvec(items) -> bytes:
    return struct.pack(">H", len(items)) + b"".join(_str(i) for i in items)


def test_proto_ver_frame():
    assert frame(enc_proto_ver()) == bytes.fromhex("00000006" "0005" "0002" "0000")


def test_auth_response_digest():
    ch = bytes(range(20))
    p = enc_auth_response("DF6AX-App", "geheim", ch)
    exp = hmac.new(b"geheim", ch, hashlib.sha1).digest()
    assert p == struct.pack(">H", 11) + struct.pack(">H", 9) + b"DF6AX-App" + struct.pack(">H", 20) + exp


def test_decode_server_info():
    body = struct.pack(">HHH", 100, 0, 4711) + _strvec(["DL1ABC"]) + _strvec(["OPUS"])
    m = decode(body)
    assert m.type == SERVER_INFO and m.fields == {"client_id": 4711, "nodes": ["DL1ABC"], "codecs": ["OPUS"]}


def test_decode_talker_start():
    m = decode(struct.pack(">HI", 104, 262) + _str("DL1ABC"))
    assert m.fields == {"tg": 262, "callsign": "DL1ABC"}


def test_decode_talker_stop_and_others():
    assert decode(struct.pack(">HI", 105, 9) + _str("X")).type == TALKER_STOP
    m = decode(struct.pack(">H", 10) + struct.pack(">H", 20) + bytes(range(20)))
    assert m.type == AUTH_CHALLENGE and m.fields == {"challenge": bytes(range(20))}
    assert decode(struct.pack(">H", 13) + _str("nope")).fields == {"msg": "nope"}
    assert decode(struct.pack(">H", 101) + _strvec(["A", "B"])).fields == {"nodes": ["A", "B"]}
    assert decode(struct.pack(">H", 102) + _str("A")).type == NODE_JOINED
    assert decode(struct.pack(">H", 103) + _str("A")).fields == {"callsign": "A"}
    m = decode(struct.pack(">H", 110) + _str("s") + _str("n") + _str("m"))
    assert m.type == STATE_EVENT and m.fields == {"src": "s", "name": "n", "msg": "m"}
    m = decode(struct.pack(">H", 999) + b"xyz")
    assert m.type == 999 and m.fields == {}
    assert NODE_LIST == 101 and NODE_LEFT == 103 and ERROR == 13


def test_decode_truncated():
    with pytest.raises(ProtocolError):
        decode(struct.pack(">HI", 104, 262) + b"\x00\x09ab")
    with pytest.raises(ProtocolError):
        decode(b"\x00")


def test_simple_encoders():
    assert enc_heartbeat() == struct.pack(">H", 1)
    assert enc_select_tg(262) == struct.pack(">HI", 106, 262)
    info = {"a": "ä"}
    assert enc_node_info(info) == struct.pack(">H", 111) + _str(json.dumps(info, separators=(",", ":"), ensure_ascii=False))


def test_tg_monitor_sorted_unique():
    assert enc_tg_monitor([9990, 262, 262]) == struct.pack(">HHII", 107, 2, 262, 9990)


def test_frame_reader_split_and_oversize():
    r = FrameReader(max_size=64)
    data = frame(b"\x00\x01") + frame(b"\x00\x0c")
    assert r.feed(data[:3]) == [] and r.feed(data[3:]) == [b"\x00\x01", b"\x00\x0c"]
    with pytest.raises(ProtocolError):
        r.feed(struct.pack(">I", 65))


def test_udp_roundtrip():
    d = enc_udp(UDP_AUDIO, 4711, 7, b"abc")
    assert d == struct.pack(">HHHH", 101, 4711, 7, 3) + b"abc"
    assert dec_udp(d) == (101, 4711, 7, b"abc")
    h = enc_udp(UDP_HEARTBEAT, 1, 2)
    assert h == struct.pack(">HHH", 1, 1, 2) and dec_udp(h) == (1, 1, 2, None)

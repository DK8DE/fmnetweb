from __future__ import annotations

import asyncio
from typing import List, Optional

import pytest

from fmnetweb import __version__
from fmnetweb import aprs as A
from fmnetweb.config import Config
from tests.fake_reflector import wait_until


class FakeAprsServer:
    """Lokaler APRS-IS-Ersatz auf 127.0.0.1 (kein Internet)."""

    def __init__(self, logresp: Optional[str] = "# logresp {call} verified, server T2TEST") -> None:
        self.logresp = logresp
        self.logins: List[str] = []
        self.packets: List[str] = []
        self.connections = 0
        self.port = 0
        self._server: Optional[asyncio.AbstractServer] = None

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.connections += 1
        try:
            writer.write(b"# aprsc 2.1.14 test\r\n")
            await writer.drain()
            line = await reader.readline()
            raw = line.decode("latin-1")
            assert raw.endswith("\r\n")
            self.logins.append(raw[:-2])
            if self.logresp is None:
                await reader.read()  # nie antworten
                return
            call = raw.split()[1]
            writer.write((self.logresp.format(call=call) + "\r\n").encode())
            await writer.drain()
            pkt = await reader.readline()
            if pkt:
                self.packets.append(pkt.decode("latin-1"))
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()


@pytest.fixture
async def server():
    s = FakeAprsServer()
    await s.start()
    yield s
    await s.stop()


def _cfg(port: int = 9, **kw) -> Config:
    base = dict(callsign="DL1ABC-APP", lat="51.006100", lon="8.210641",
                locator="JO41ca", aprs_enabled=True,
                aprs_server="127.0.0.1:%d" % port)
    base.update(kw)
    return Config(**base)


# --- reine Funktionen --------------------------------------------------------

def test_passcode_known_value():
    assert A.aprs_passcode("N0CALL") == 13023
    assert A.aprs_passcode("n0call-10") == 13023


def test_position_format():
    assert A.format_lat(51.0061) == "5100.37N"
    assert A.format_lon(8.210641) == "00812.64E"
    assert A.format_lat(-33.8688) == "3352.13S"
    assert A.format_lon(151.2093) == "15112.56E"
    assert A.format_lat(40.7128) == "4042.77N"
    assert A.format_lon(-74.0060) == "07400.36W"
    # Minuten-Überlauf 59.999 -> volle Grad
    assert A.format_lat(10.999999) == "1100.00N"
    assert A.format_lon(-0.0000001) == "00000.00W" or A.format_lon(-0.0000001) == "00000.00E"


def test_ascii_fold():
    assert A.ascii_text("Grüße aus Köln – Ärger über Öl") == "Gruesse aus Koeln - Aerger ueber Oel"
    assert A.ascii_text("Café \x07OK") == "Cafe OK"


def test_packet_format():
    cfg = _cfg(aprs_comment="FMNetWeb FM-Funknetz")
    pkt = A.build_packet(cfg, 262)
    assert pkt == "DL1ABC-10>APZFMN,TCPIP*:!5100.37N/00812.64ErFMNetWeb FM-Funknetz TG 262\r\n"
    pkt = A.build_packet(_cfg(aprs_symbol="\\k", aprs_callsign="DL1ABC-7",
                              aprs_comment="Grüße"), None)
    assert pkt == "DL1ABC-7>APZFMN,TCPIP*:!5100.37N\\00812.64EkGruesse\r\n"


def _comment_of(pkt: str) -> str:
    body = pkt.split("!", 1)[1][:-2]
    return body[len("5100.37N/00812.64Er"):]


def test_packet_comment_truncated_to_43():
    assert _comment_of(A.build_packet(_cfg(aprs_comment="x" * 50), None)) == "x" * 43


@pytest.mark.parametrize("length", [34, 35, 38, 40, 43])
def test_packet_long_comment_keeps_full_tg(length):
    # Die TG-Nummer darf nie abgeschnitten werden – nur der Kommentar wird gekürzt.
    comment = _comment_of(A.build_packet(_cfg(aprs_comment="y" * length), 31061))
    assert comment == "y" * min(length, 43 - len(" TG 31061")) + " TG 31061"
    assert len(comment) <= 43


def test_packet_long_comment_umlauts_keeps_full_tg():
    # Umlaute werden zu zwei Zeichen – die Kürzung erfolgt nach dem Umwandeln.
    comment = _comment_of(A.build_packet(_cfg(aprs_comment="ä" * 40), 262))
    assert comment.endswith(" TG 262") and len(comment) <= 43
    assert comment == ("ae" * 20)[:43 - len(" TG 262")] + " TG 262"


def test_packet_empty_comment_only_tg():
    assert _comment_of(A.build_packet(_cfg(aprs_comment=""), 31061)) == "TG 31061"


def test_packet_uses_locator_when_no_lat_lon():
    pkt = A.build_packet(_cfg(lat="", lon="", locator="JO62qm"), None)
    assert ":!5231.25N/01322.50Er" in pkt


# --- Bake gegen lokalen Fake-Server ----------------------------------------

async def test_send_once_against_fake_server(server):
    cfg = _cfg(server.port, aprs_comment="Grüße aus Köln")
    b = A.AprsBeacon(lambda: cfg, lambda: {"tg": 262}, clock=lambda: 1234.5)
    assert await b.send_once() is True
    assert server.logins == ["user DL1ABC-10 pass %d vers FMNetWeb %s"
                             % (A.aprs_passcode("DL1ABC"), __version__)]
    await wait_until(lambda: server.packets)
    assert server.packets == [
        "DL1ABC-10>APZFMN,TCPIP*:!5100.37N/00812.64ErGruesse aus Koeln TG 262\r\n"]
    st = b.status()
    assert st == {"enabled": True, "last_ok_ts": 1234.5, "last_error": ""}


async def test_send_once_no_logresp_times_out(server, monkeypatch):
    monkeypatch.setattr(A, "LOGRESP_TIMEOUT_S", 0.2)
    server.logresp = None
    cfg = _cfg(server.port)
    b = A.AprsBeacon(lambda: cfg)
    assert await b.send_once() is False
    assert server.packets == []
    assert b.status()["last_error"]
    assert b.status()["last_ok_ts"] is None


async def test_send_once_unverified_is_error(server):
    server.logresp = "# logresp {call} unverified, server T2TEST"
    cfg = _cfg(server.port)
    b = A.AprsBeacon(lambda: cfg)
    assert await b.send_once() is False
    assert server.packets == []
    assert "nicht" in b.status()["last_error"]


async def test_send_once_connect_error_logged():
    async def refuse(host, port):
        raise OSError("Verbindung abgelehnt")

    cfg = _cfg()
    b = A.AprsBeacon(lambda: cfg, connect=refuse)
    assert await b.send_once() is False
    assert "Verbindung abgelehnt" in b.status()["last_error"]


class Sleeper:
    """Zeichnet Wartezeiten auf; ab block_after blockiert es dauerhaft."""

    def __init__(self, block_after: int = 10**9, block_over: float = float("inf")) -> None:
        self.delays: List[float] = []
        self.block_after = block_after
        self.block_over = block_over

    async def __call__(self, d: float) -> None:
        self.delays.append(d)
        if len(self.delays) >= self.block_after or d > self.block_over:
            await asyncio.Event().wait()
        await asyncio.sleep(0)


async def test_loop_first_after_30s_then_interval(server):
    cfg = _cfg(server.port, aprs_interval_min=15)
    sl = Sleeper(block_after=3)
    b = A.AprsBeacon(lambda: cfg, sleep=sl)
    await b.start()
    try:
        await wait_until(lambda: len(sl.delays) >= 3 and len(server.packets) == 2)
        assert sl.delays[:3] == [30, 15 * 60, 15 * 60]
    finally:
        await b.stop()


async def test_loop_retry_after_error():
    calls = []

    async def refuse(host, port):
        calls.append((host, port))
        raise OSError("weg")

    cfg = _cfg()
    sl = Sleeper(block_after=3)
    b = A.AprsBeacon(lambda: cfg, connect=refuse, sleep=sl)
    await b.start()
    try:
        await wait_until(lambda: len(sl.delays) >= 3)
        assert sl.delays[:3] == [30, 300, 300]
        assert calls[0] == ("127.0.0.1", 9)
    finally:
        await b.stop()


async def test_disabled_never_connects():
    calls = []

    async def connect(host, port):
        calls.append(1)
        raise OSError("darf nicht passieren")

    for cfg in (_cfg(aprs_enabled=False), _cfg(lat="", lon="", locator="")):
        sl = Sleeper()
        b = A.AprsBeacon(lambda: cfg, connect=connect, sleep=sl)
        await b.start()
        b.trigger()
        for _ in range(20):
            await asyncio.sleep(0)
        await b.stop()
        assert b.status()["enabled"] is False
    assert calls == []


async def test_trigger_sends_immediately(server):
    cfg = _cfg(server.port)
    sl = Sleeper(block_after=1)  # erste Wartezeit blockiert
    t = [5000.0]
    b = A.AprsBeacon(lambda: cfg, sleep=sl, clock=lambda: t[0])
    await b.start()
    try:
        await wait_until(lambda: len(sl.delays) >= 1)
        b.trigger()
        await wait_until(lambda: len(server.packets) == 1)
        assert b.status()["last_ok_ts"] == 5000.0
    finally:
        await b.stop()


async def test_trigger_activation_and_rate_limit(server):
    holder = {"cfg": _cfg(server.port, aprs_enabled=False)}
    sl = Sleeper(block_over=100)  # Intervall-Wartezeit blockiert
    t = [100.0]
    b = A.AprsBeacon(lambda: holder["cfg"], sleep=sl, clock=lambda: t[0])
    await b.start()
    try:
        for _ in range(10):
            await asyncio.sleep(0)
        assert sl.delays == []  # deaktiviert: wartet nur auf trigger()
        holder["cfg"] = _cfg(server.port)
        b.trigger()  # Aktivierung: erste Meldung nach 30 s
        await wait_until(lambda: len(server.packets) == 1)
        assert sl.delays[0] == 30
        t[0] = 110.0
        b.trigger()  # zu kurz nach der letzten Meldung -> Mindestabstand
        await wait_until(lambda: len(server.packets) == 2)
        assert A.MIN_GAP_S - 10.0 in sl.delays
    finally:
        await b.stop()


async def test_stop_cancels_cleanly_while_connecting():
    started = asyncio.Event()

    async def hang(host, port):
        started.set()
        await asyncio.Event().wait()

    cfg = _cfg()
    b = A.AprsBeacon(lambda: cfg, connect=hang, sleep=Sleeper())
    await b.start()
    b.trigger()
    await asyncio.wait_for(started.wait(), 2)
    await asyncio.wait_for(b.stop(), 2)


# --- Fix-Runde 1: Abschalten, beschädigte Konfiguration, Tocall --------------

def test_tocall_experimental():
    assert A.TOCALL == "APZFMN"
    assert ">APZFMN,TCPIP*:" in A.build_packet(_cfg(), None)


async def test_disabled_during_gap_sends_nothing(server):
    holder = {"cfg": _cfg(server.port)}
    t = [100.0]
    delays: List[float] = []

    async def sleep(d: float) -> None:
        delays.append(d)
        if d == A.MIN_GAP_S - 10.0:
            holder["cfg"] = _cfg(server.port, aprs_enabled=False)  # während der Pause aus
            await asyncio.sleep(0)
            return
        if d > 100:
            await asyncio.Event().wait()
        await asyncio.sleep(0)

    b = A.AprsBeacon(lambda: holder["cfg"], sleep=sleep, clock=lambda: t[0])
    await b.start()
    try:
        await wait_until(lambda: len(server.packets) == 1)
        t[0] = 110.0
        b.trigger()
        await wait_until(lambda: A.MIN_GAP_S - 10.0 in delays)
        for _ in range(50):
            await asyncio.sleep(0.005)
        assert server.connections == 1
    finally:
        await b.stop()


async def test_send_once_rechecks_active(server):
    cfg = _cfg(server.port, aprs_enabled=False)
    b = A.AprsBeacon(lambda: cfg)
    assert await b.send_once() is False
    assert server.connections == 0


@pytest.mark.parametrize("over, word", [
    (dict(aprs_symbol="/\r"), "Symbol"),
    (dict(aprs_symbol="/ "), "Symbol"),
    (dict(aprs_symbol="xr"), "Symbol"),
    (dict(aprs_symbol="/rr"), "Symbol"),
    (dict(aprs_callsign="DL1ABC>X"), "Rufzeichen"),
    (dict(aprs_callsign="DL1:AB"), "Rufzeichen"),
    (dict(callsign="DL,1ABC"), "Rufzeichen"),
])
async def test_damaged_config_refuses_to_send(server, over, word):
    cfg = _cfg(server.port, **over)
    b = A.AprsBeacon(lambda: cfg)
    assert await b.send_once() is False
    assert server.connections == 0
    assert word in b.status()["last_error"]


def test_comment_control_chars_removed():
    pkt = A.build_packet(_cfg(aprs_comment="Hallo\r\nDL9XX>APRS:!evil\x00\t"), None)
    assert pkt.count("\r\n") == 1 and pkt.endswith("\r\n")
    assert "\n" not in pkt[:-2] and "\r" not in pkt[:-2] and "\x00" not in pkt


@pytest.mark.parametrize("value, expected", [
    (0, 600), (-5, 600), (9, 600), ("x", 1800), (None, 1800), (True, 600),
    ("15", 900), (15, 900), (120, 7200),
    (float("inf"), 7200), (float("-inf"), 600), (float("nan"), 1800),
    ("Infinity", 1800), ("NaN", 1800), (10 ** 400, 7200), (-(10 ** 400), 600),
    (1e308, 7200), (500, 7200), (12.7, 720)])
def test_interval_clamped(value, expected):
    assert A.interval_s(_cfg(aprs_interval_min=value)) == expected


async def test_loop_with_zero_interval_no_flood(server):
    cfg = _cfg(server.port, aprs_interval_min=0)
    sl = Sleeper(block_after=2)
    b = A.AprsBeacon(lambda: cfg, sleep=sl)
    await b.start()
    try:
        await wait_until(lambda: len(sl.delays) >= 2)
        assert sl.delays[:2] == [30, 600]
    finally:
        await b.stop()


def test_retry_delay_at_least_60s():
    assert A.RETRY_S >= 60

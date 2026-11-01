from __future__ import annotations

import asyncio
import struct

import pytest

from fmnetweb import opus
from fmnetweb import protocol as P
from fmnetweb.config import Config
from fmnetweb.reflector import ReflectorClient
from tests.fake_reflector import FakeReflector, wait_until


def _has_opus() -> bool:
    try:
        opus.OpusEncoder()
        return True
    except opus.OpusUnavailable:
        return False


needs_opus = pytest.mark.skipif(not _has_opus(), reason="libopus nicht vorhanden")


def _cfg(port: int, **kw) -> Config:
    base = dict(servers=["127.0.0.1"], port=port, callsign="DL0TST", auth_key="test",
                default_tg=262, monitor_tgs=[262, 9990], locator="JO62QM")
    base.update(kw)
    return Config(**base)


class Harness:
    def __init__(self, fake: FakeReflector, client: ReflectorClient, events: list,
                 delays: list) -> None:
        self.fake = fake
        self.client = client
        self.events = events
        self.delays = delays


@pytest.fixture
async def make():
    created = []

    async def factory(fake_kw=None, cfg_kw=None, clock=None, block_after=None):
        fake = FakeReflector(**(fake_kw or {}))
        await fake.start()
        events: list = []
        delays: list = []

        async def fake_sleep(d):
            delays.append(d)
            if block_after is not None and len(delays) >= block_after:
                await asyncio.Event().wait()
            await asyncio.sleep(0)

        kw = {"sleep": fake_sleep}
        if clock is not None:
            kw["clock"] = clock
        client = ReflectorClient(_cfg(fake.port, **(cfg_kw or {})),
                                 lambda n, d: events.append((n, d)), **kw)
        h = Harness(fake, client, events, delays)
        created.append(h)
        await client.start()
        return h

    yield factory
    for h in created:
        await h.client.stop()
        await h.fake.stop()


async def _connected(h: Harness) -> None:
    await wait_until(lambda: h.client.state == "verbunden"
                     and P.UDP_HEARTBEAT in h.fake.udp_types())


async def test_login_sends_nodeinfo_select_monitor(make):
    h = await make()
    await _connected(h)
    types = h.fake.tcp_types()
    assert types[:5] == [P.PROTO_VER, P.AUTH_RESPONSE, P.NODE_INFO, P.SELECT_TG, P.TG_MONITOR]
    rec = h.fake.received
    assert rec[0][1] == {"major": 2, "minor": 0}
    assert rec[1][1]["callsign"] == "DL0TST"
    info = rec[2][1]["json"]
    assert info["sw"] == "SvxLink"
    assert info["swVer"] == "24.02"
    assert info["Locator"] == "JO62QM"
    assert "projVer" in info
    assert rec[3][1] == {"tg": 262}
    assert rec[4][1] == {"tgs": {262, 9990}}
    t, cid, seq, _ = h.fake.udp_received[0]
    assert (t, cid) == (P.UDP_HEARTBEAT, 4711)
    assert h.client.state == "verbunden"
    assert h.client.current_tg == 262
    assert h.client.server == "127.0.0.1"
    assert ("state", {"state": "verbunden", "status_text": h.client.status_text,
                      "server": "127.0.0.1"}) in h.events


async def test_wrong_key_reports_error(make):
    h = await make(cfg_kw={"auth_key": "falsch"}, block_after=1)
    await wait_until(lambda: h.client.state == "fehler")
    assert h.client.status_text.startswith("Anmeldung abgelehnt")
    assert "Access denied" in h.client.status_text


async def test_already_logged_in_hint(make):
    h = await make(fake_kw={"error_msg": "Callsign already logged in"}, block_after=1)
    await wait_until(lambda: h.client.state == "fehler")
    assert "bereits angemeldet" in h.client.status_text
    assert "-App" in h.client.status_text


async def test_no_opus_codec_is_error(make):
    h = await make(fake_kw={"codecs": ["GSM"]}, block_after=1)
    await wait_until(lambda: h.client.state == "fehler")
    assert h.client.status_text == "Server bietet kein Opus an"


async def test_error_message_sets_status_and_backoff(make):
    h = await make(fake_kw={"error_msg": "Access denied"},
                   cfg_kw={"servers": ["127.0.0.1", "localhost"]}, block_after=3)
    await wait_until(lambda: len(h.delays) >= 3)
    assert h.delays == [1, 2, 4]
    tried = [d["server"] for n, d in h.events if n == "state" and d["state"] == "verbinde"]
    assert tried == ["127.0.0.1", "localhost", "127.0.0.1"]
    assert h.client.state == "fehler"


async def test_unreachable_server(make):
    h = await make(block_after=1)
    port = h.fake.port
    await h.client.stop()
    await h.fake.stop()
    h.client.reconfigure(_cfg(port))
    await h.client.start()
    await wait_until(lambda: h.client.state == "fehler")
    assert h.client.status_text == "Server nicht erreichbar"


async def test_backoff_resets_after_login(make):
    now = [1000.0]
    h = await make(clock=lambda: now[0])
    await _connected(h)
    now[0] += 11  # stabile Sitzung (>= 10 s)
    h.fake.drop_clients()
    await wait_until(lambda: h.fake.connections >= 2 and h.client.state == "verbunden")
    assert h.delays == [1]


async def test_talker_events(make):
    h = await make()
    await _connected(h)
    h.fake.talker_start(2622, "DO7XY")
    await wait_until(lambda: any(n == "talker_start" for n, _ in h.events))
    assert ("talker_start", {"tg": 2622, "callsign": "DO7XY"}) in h.events
    assert h.client.talker is None  # nicht die aktuelle TG
    h.fake.talker_start(262, "DL1ABC")
    await wait_until(lambda: h.client.talker is not None)
    assert h.client.talker == {"tg": 262, "callsign": "DL1ABC"}
    h.fake.talker_stop(262, "DL1ABC")
    await wait_until(lambda: h.client.talker is None)
    assert ("talker_stop", {"tg": 262, "callsign": "DL1ABC"}) in h.events


async def test_select_tg_and_monitor(make):
    h = await make()
    await _connected(h)
    h.client.select_tg(9990)
    h.client.set_monitor([91, 262])
    await wait_until(lambda: h.fake.tcp_types().count(P.TG_MONITOR) >= 2)
    assert h.client.current_tg == 9990
    assert (P.SELECT_TG, {"tg": 9990}) in h.fake.received
    assert h.fake.received[-1] == (P.TG_MONITOR, {"tgs": {91, 262}})


async def test_rx_flush_replies_all_flushed(make):
    h = await make()
    await _connected(h)
    h.fake.send_udp(P.UDP_FLUSH, seq=1)
    await wait_until(lambda: P.UDP_ALL_FLUSHED in h.fake.udp_types())
    assert ("rx_flush", {}) in h.events
    t, cid, _, _ = [u for u in h.fake.udp_received if u[0] == P.UDP_ALL_FLUSHED][0]
    assert cid == 4711


async def test_udp_wrong_client_id_dropped(make):
    h = await make()
    await _connected(h)
    h.fake.send_udp(P.UDP_FLUSH, seq=1, client_id=99)
    h.fake.send_udp(P.UDP_HEARTBEAT, seq=2)
    await asyncio.sleep(0.2)
    assert ("rx_flush", {}) not in h.events
    assert P.UDP_ALL_FLUSHED not in h.fake.udp_types()


@needs_opus
async def test_rx_audio_event(make):
    h = await make()
    await _connected(h)
    pkt = opus.OpusEncoder().encode(b"\x00\x00" * 320)
    h.fake.send_udp(P.UDP_AUDIO, seq=1, audio=pkt)
    await wait_until(lambda: any(n == "audio" for n, _ in h.events))
    pcm = [d for n, d in h.events if n == "audio"][0]["pcm"]
    assert len(pcm) == 640


@needs_opus
async def test_send_audio_increments_seq(make):
    h = await make()
    await _connected(h)
    pcm = struct.pack("<320h", *([1000, -1000] * 160))
    h.client.send_audio(pcm)
    h.client.send_audio(pcm)
    h.client.end_tx()
    await wait_until(lambda: P.UDP_FLUSH in h.fake.udp_types())
    audio = [u for u in h.fake.udp_received if u[0] == P.UDP_AUDIO]
    assert len(audio) == 2
    n = audio[0][2]
    assert audio[1][2] == (n + 1) % 65536
    assert all(u[1] == 4711 and u[3] for u in audio)
    flush = [u for u in h.fake.udp_received if u[0] == P.UDP_FLUSH][0]
    assert flush[2] == (n + 2) % 65536


async def test_heartbeat_after_idle(make):
    now = [1000.0]
    h = await make(clock=lambda: now[0])
    await _connected(h)
    before = h.fake.tcp_types().count(P.MSG_HEARTBEAT)
    for _ in range(9):
        now[0] += 1
        h.client._tick()
    await asyncio.sleep(0.1)
    assert h.fake.tcp_types().count(P.MSG_HEARTBEAT) == before
    now[0] += 1
    h.client._tick()
    await wait_until(lambda: h.fake.tcp_types().count(P.MSG_HEARTBEAT) == before + 1)


async def test_disconnect_on_tcp_rx_timeout(make):
    now = [1000.0]
    h = await make(clock=lambda: now[0], block_after=1)
    await _connected(h)
    now[0] += 16
    h.client._tick()
    await wait_until(lambda: h.client.state == "fehler")
    assert h.client.status_text == "Server nicht erreichbar"


async def test_tick_exception_tears_down_session_and_reconnects(make, monkeypatch, caplog):
    # Stirbt der Takt (Heartbeat/Timeouts), darf die Sitzung nicht als "verbunden" hängen.
    from fmnetweb import reflector as R
    monkeypatch.setattr(R, "TICK_S", 0.01)
    h = await make()
    await _connected(h)
    states = []
    texts = []
    orig_emit = h.client._emit

    def spy(name, data):
        if name == "state":
            states.append(data["state"])
            texts.append(data["status_text"])
        orig_emit(name, data)

    h.client._emit = spy
    calls = [0]

    def boom():
        calls[0] += 1
        if calls[0] == 1:
            raise RuntimeError("Testfehler im Takt")

    h.client._tick = boom
    await wait_until(lambda: "fehler" in states)
    assert R.TXT_TICK_ERROR in texts
    await wait_until(lambda: h.fake.connections >= 2 and h.client.state == "verbunden")
    assert any("Verbindungstakt" in r.getMessage() for r in caplog.records)


async def test_stop_sets_disconnected(make):
    h = await make()
    await _connected(h)
    await h.client.stop()
    assert h.client.state == "getrennt"


async def test_error_after_nodeinfo_counts_as_failure(make):
    # Software abgewiesen bzw. Kick nach dem Login: kein 1-s-Reconnect-Loop
    h = await make(fake_kw={"error_after_login": "Software not allowed"},
                   cfg_kw={"servers": ["127.0.0.1", "localhost"]}, block_after=3)
    await wait_until(lambda: len(h.delays) >= 3)
    assert h.delays == [1, 2, 4]
    tried = [d["server"] for n, d in h.events if n == "state" and d["state"] == "verbinde"]
    assert tried == ["127.0.0.1", "localhost", "127.0.0.1"]
    assert h.client.state == "fehler"
    assert h.client.status_text == "Anmeldung abgelehnt: Software not allowed"


async def test_quick_drop_after_login_counts_as_failure(make):
    h = await make(fake_kw={"drop_after_login": True}, block_after=3)
    await wait_until(lambda: len(h.delays) >= 3)
    assert h.delays == [1, 2, 4]
    assert h.fake.connections == 3
    assert h.client.state == "fehler"


async def test_nodeinfo_station_fields(make):
    h = await make(cfg_kw=dict(default_tg=31061, locator="JO41ca", lat="51.006100",
                               lon="8.210641", qth="Erndtebrück", sysop="Dirk",
                               website="dj1jay.de"))
    await _connected(h)
    info = [f["json"] for t, f in h.fake.received if t == P.NODE_INFO][0]
    assert info["Mode"] == "FM"
    assert info["Type"] == "3"
    assert info["Verbund"] == "FM-Funknetz"
    assert info["DefaultTG"] == "31061"
    assert info["LAT"] == "51.006100"
    assert info["LONG"] == "8.210641"
    assert info["Locator"] == "JO41ca"
    assert info["Location"] == "Erndtebrück"
    assert info["Sysop"] == "Dirk"
    assert info["Website"] == "dj1jay.de"
    assert "QTH" not in info
    assert all(isinstance(v, str) for v in info.values())


async def test_nodeinfo_omits_empty_fields(make):
    h = await make(cfg_kw=dict(locator=""))
    await _connected(h)
    info = [f["json"] for t, f in h.fake.received if t == P.NODE_INFO][0]
    assert set(info) == {"sw", "swVer", "projVer", "Mode", "Type", "Verbund", "DefaultTG"}
    assert all(v != "" for v in info.values())


async def test_nodeinfo_position_from_old_locator(make):
    h = await make(cfg_kw=dict(locator="JO62QM"))
    await _connected(h)
    info = [f["json"] for t, f in h.fake.received if t == P.NODE_INFO][0]
    assert abs(float(info["LAT"]) - 52.52) < 0.05
    assert abs(float(info["LONG"]) - 13.375) < 0.05
    assert len(info["LAT"].split(".")[1]) == 6


async def test_update_info_resends_nodeinfo_without_reconnect(make):
    h = await make()
    await _connected(h)
    conns = h.fake.connections
    cfg = _cfg(h.fake.port, qth="Berlin", sysop="Hans")
    h.client.update_info(cfg)
    await wait_until(lambda: h.fake.tcp_types().count(P.NODE_INFO) >= 2)
    info = [f["json"] for t, f in h.fake.received if t == P.NODE_INFO][-1]
    assert info["Location"] == "Berlin" and info["Sysop"] == "Hans"
    assert h.fake.connections == conns
    assert h.client.cfg is cfg


async def test_callsign_case_sent_unchanged(make):
    h = await make(cfg_kw=dict(callsign="DF6AX-iOS"))
    await _connected(h)
    assert h.fake.received[1][1]["callsign"] == "DF6AX-iOS"


def _audio_events(h: Harness) -> list:
    return [d for n, d in h.events if n == "audio"]


@needs_opus
async def test_rx_gap_filled_with_plc(make):
    h = await make()
    await _connected(h)
    pkt = opus.OpusEncoder().encode(b"\x00\x00" * 320)
    for seq in (1, 2, 5):
        h.fake.send_udp(P.UDP_AUDIO, seq=seq, audio=pkt)
    await wait_until(lambda: len(_audio_events(h)) >= 5)
    await asyncio.sleep(0.05)
    ev = _audio_events(h)
    assert len(ev) == 5
    assert all(len(d["pcm"]) == 640 for d in ev)


@needs_opus
async def test_rx_large_gap_not_filled(make):
    h = await make()
    await _connected(h)
    pkt = opus.OpusEncoder().encode(b"\x00\x00" * 320)
    for seq in (1, 40):
        h.fake.send_udp(P.UDP_AUDIO, seq=seq, audio=pkt)
    await wait_until(lambda: len(_audio_events(h)) >= 2)
    await asyncio.sleep(0.05)
    assert len(_audio_events(h)) == 2


@needs_opus
async def test_rx_seq_wraparound(make):
    h = await make()
    await _connected(h)
    pkt = opus.OpusEncoder().encode(b"\x00\x00" * 320)
    for seq in (65535, 0):
        h.fake.send_udp(P.UDP_AUDIO, seq=seq, audio=pkt)
    await wait_until(lambda: len(_audio_events(h)) >= 2)
    await asyncio.sleep(0.05)
    assert len(_audio_events(h)) == 2


@needs_opus
async def test_rx_gap_state_reset_on_flush(make):
    h = await make()
    await _connected(h)
    pkt = opus.OpusEncoder().encode(b"\x00\x00" * 320)
    h.fake.send_udp(P.UDP_AUDIO, seq=1, audio=pkt)
    await wait_until(lambda: len(_audio_events(h)) >= 1)
    h.fake.send_udp(P.UDP_FLUSH, seq=2)
    await wait_until(lambda: P.UDP_ALL_FLUSHED in h.fake.udp_types())
    h.fake.send_udp(P.UDP_AUDIO, seq=9, audio=pkt)
    await wait_until(lambda: len(_audio_events(h)) >= 2)
    await asyncio.sleep(0.05)
    assert len(_audio_events(h)) == 2


@needs_opus
async def test_set_tx_profile_switches_encoder(make):
    h = await make()
    await _connected(h)
    assert h.client.tx_profile == "voice"
    h.client.set_tx_profile("sstv")
    assert h.client.tx_profile == "sstv"
    pcm = struct.pack("<320h", *([1000, -1000] * 160))
    h.client.send_audio(pcm)
    await wait_until(lambda: P.UDP_AUDIO in h.fake.udp_types())
    with pytest.raises(ValueError):
        h.client.set_tx_profile("x")


@needs_opus
async def test_rx_reordered_packet_no_spurious_plc(make):
    h = await make()
    await _connected(h)
    pkt = opus.OpusEncoder().encode(b"\x00\x00" * 320)
    for seq in (1, 2, 4, 3, 5):
        h.fake.send_udp(P.UDP_AUDIO, seq=seq, audio=pkt)
    await wait_until(lambda: len(_audio_events(h)) >= 6)
    await asyncio.sleep(0.05)
    # 1, 2, PLC(3), 4, 3 (spät), 5 – kein zusätzlicher PLC-Rahmen vor 5
    assert len(_audio_events(h)) == 6

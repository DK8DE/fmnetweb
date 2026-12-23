import asyncio
import json
import os
import socket
import stat
import sys
from pathlib import Path
from typing import Any, Dict, List, Tuple

import pytest

from fmnetweb import config as C
from fmnetweb import svxlink as S
from tests.helpers import wait_until


def _cfg(**kw: Any) -> C.Config:
    base = dict(servers=["1.reflector-network.eu", "2.reflector-network.eu"],
                callsign="DL1ABC-App", auth_key="geheim", default_tg=20,
                monitor_tgs=[262, 20], locator="JO51AX", qth="Lamspringe")
    base.update(kw)
    return C.Config(**base)


class Events:
    def __init__(self) -> None:
        self.items: List[Tuple[str, Dict[str, Any]]] = []

    def __call__(self, name: str, data: Dict[str, Any]) -> None:
        self.items.append((name, data))

    def names(self) -> List[str]:
        return [n for n, _ in self.items]


def _client(tmp_path: Path, **kw: Any) -> Tuple[S.SvxLinkClient, Events, List[Tuple[str, str]]]:
    ev = Events()
    c = S.SvxLinkClient(_cfg(**kw), ev, work_dir=tmp_path / "svx")
    writes: List[Tuple[str, str]] = []

    def fake_write(path: Path, text: str) -> bool:
        writes.append((Path(path).name, text))
        return True

    c._pty_write = fake_write  # type: ignore[assignment]
    return c, ev, writes


# --- Konfiguration für SvxLink ------------------------------------------

def test_conf_uses_pty_squelch_and_udp_audio_no_vox(tmp_path: Path) -> None:
    p = S.Paths(tmp_path)
    conf = S.build_conf(_cfg(), p, [262, 20, 26599])
    assert "SQL_DET=PTY" in conf
    assert "VOX" not in conf
    assert "AUDIO_DEV=udp:127.0.0.1:%d" % S.PORT_TO_SVX in conf
    assert "AUDIO_DEV=udp:127.0.0.1:%d" % S.PORT_FROM_SVX in conf
    assert "HOSTS=1.reflector-network.eu,2.reflector-network.eu" in conf
    assert "MONITOR_TGS=262,20,26599" in conf
    assert 'AUTH_KEY="geheim"' in conf
    assert "DEFAULT_TG=20" in conf
    assert "DTMF_DEC_TYPE=NONE" in conf
    assert "CARD_SAMPLE_RATE=16000" in conf and "CARD_CHANNELS=1" in conf
    assert "OPUS_ENC_BITRATE=64000" in conf
    assert "OPUS_ENC_VBR=1" in conf
    assert "OPUS_ENC_COMPLEXITY=10" in conf
    assert "OPUS_ENC_FRAME_SIZE=20" in conf
    conf20 = S.build_conf(_cfg(opus_bitrate=20000), p, [262, 20, 26599])
    assert "OPUS_ENC_BITRATE=20000" in conf20
    assert "CARD_SAMPLE_RATE=16000" in conf20


def test_node_info_has_no_own_software_id(tmp_path: Path) -> None:
    info = S.node_info(_cfg())
    # sw/swVer setzt SvxLink selbst – FMNetWeb darf sie nicht vorgeben
    assert "sw" not in info and "swVer" not in info and "projVer" not in info
    assert info["Locator"] == "JO51AX"
    assert info["Location"] == "Lamspringe"
    assert info["Frontend"].startswith("FMNetWeb ")


def test_write_files_private(tmp_path: Path) -> None:
    p = S.Paths(tmp_path / "svx")
    S.write_files(_cfg(), p, [20])
    assert p.conf.exists() and p.events.exists()
    assert json.loads(p.node_info.read_text(encoding="utf-8"))["DefaultTG"] == "20"
    if os.name != "nt":
        assert stat.S_IMODE(p.conf.stat().st_mode) == 0o600


# --- Meldungen ------------------------------------------------------------

@pytest.mark.parametrize("line,name,groups", [
    ("ReflectorLogic: Connection established to 1.reflector-network.eu:5308 (primary)",
     "established", ("1.reflector-network.eu", "5308")),
    ('ReflectorLogic: Using audio codec "OPUS"', "codec", ("OPUS",)),
    ("ReflectorLogic: Talker start on TG #262: DL1ABC", "talker_start", ("262", "DL1ABC")),
    ("ReflectorLogic: Talker stop on TG #262: DL1ABC", "talker_stop", ("262", "DL1ABC")),
    ("ReflectorLogic: Selecting TG #20", "select", ("20",)),
    ("ReflectorLogic: Error message received from server: Access denied",
     "server_error", ("Access denied",)),
    ("Tue Nov 20 07:00:00 2026: ReflectorLogic: Disconnected from 1.x:5308: Connection refused",
     "disconnected", ("1.x", "5308", "Connection refused")),
])
def test_parse_line(line: str, name: str, groups: tuple) -> None:
    assert S.parse_line(line) == (name, groups)


def test_parse_unknown_line() -> None:
    assert S.parse_line("SimplexLogic: Activating link ReflLink") is None


def test_login_selects_tg_and_reports_connected(tmp_path: Path) -> None:
    c, ev, writes = _client(tmp_path)
    c.handle_line("ReflectorLogic: Connection established to 1.reflector-network.eu:5308 (primary)")
    assert c.state == "verbinde"
    c.handle_line('ReflectorLogic: Using audio codec "OPUS"')
    assert c.state == "verbunden"
    assert c.status_text == "Verbunden mit 1.reflector-network.eu"
    assert writes == [("dtmf", "9120#")]


def test_rejection_text(tmp_path: Path) -> None:
    c, ev, _ = _client(tmp_path)
    c.handle_line("ReflectorLogic: Error message received from server: Already connected")
    c.handle_line("ReflectorLogic: Disconnected from h:5308: Connection closed by remote peer")
    assert c.state == "fehler"
    assert "Anmeldung abgelehnt" in c.status_text and "-App" in c.status_text


def test_talker_events_and_disconnect_ends_talkers(tmp_path: Path) -> None:
    c, ev, _ = _client(tmp_path)
    c.handle_line('ReflectorLogic: Using audio codec "OPUS"')
    c.handle_line("ReflectorLogic: Talker start on TG #20: DL2XYZ")
    c.handle_line("ReflectorLogic: Talker start on TG #262: DB0ABC")
    assert c.talker == {"tg": 20, "callsign": "DL2XYZ"}
    c.handle_line("ReflectorLogic: Disconnected from h:5308: Connection reset")
    stops = [d for n, d in ev.items if n == "talker_stop"]
    assert {d["tg"] for d in stops} == {20, 262}
    assert c.talker is None


def test_select_tg_via_dtmf_and_svxlink_report(tmp_path: Path) -> None:
    c, ev, writes = _client(tmp_path)
    c.select_tg(262)              # nicht angemeldet: nur merken
    assert writes == [] and c.current_tg == 262
    c.handle_line('ReflectorLogic: Using audio codec "OPUS"')
    c.select_tg(31061)
    assert writes[-1] == ("dtmf", "9131061#")
    c.handle_line("ReflectorLogic: Selecting TG #9")   # z. B. QSY vom Server
    assert c.current_tg == 9


def test_ptt_opens_and_closes_squelch(tmp_path: Path) -> None:
    c, ev, writes = _client(tmp_path)
    sent: List[bytes] = []

    class T:
        def sendto(self, data: bytes) -> None:
            sent.append(data)

    c._tx_transport = T()  # type: ignore[assignment]
    c.send_audio(b"\0" * 640)          # nicht angemeldet: nichts
    assert sent == [] and writes == []
    c.handle_line('ReflectorLogic: Using audio codec "OPUS"')
    writes.clear()
    c.send_audio(b"\1" * 640)
    c.send_audio(b"\2" * 640)
    c.end_tx()
    c.end_tx()
    assert writes == [("sql", "O"), ("sql", "Z")]
    assert len(sent) == 2


def test_rx_audio_is_framed(tmp_path: Path) -> None:
    c, ev, _ = _client(tmp_path)
    c._on_rx_audio(b"\1" * 1000)       # nicht angemeldet: verworfen
    c.handle_line('ReflectorLogic: Using audio codec "OPUS"')
    c._on_rx_audio(b"\1" * 1000)
    c._on_rx_audio(b"\2" * 300)
    frames = [d["pcm"] for n, d in ev.items if n == "audio"]
    assert [len(f) for f in frames] == [640, 640]


def test_tx_profile_validated(tmp_path: Path) -> None:
    c, _, _ = _client(tmp_path)
    c.set_tx_profile("sstv")
    assert c.tx_profile == "sstv"
    with pytest.raises(ValueError):
        c.set_tx_profile("laut")


# --- Prozess (nur unter Linux: Ersatzprogramm statt SvxLink) ---------------

FAKE_SVX = """#!/bin/sh
echo 'ReflectorLogic: Connection established to fake:5308 (primary)'
echo 'ReflectorLogic: Authentication OK'
echo 'ReflectorLogic: Using audio codec "OPUS"'
echo 'ReflectorLogic: Talker start on TG #20: DL2XYZ'
exec sleep 30
"""


@pytest.mark.skipif(sys.platform == "win32", reason="braucht ein Shell-Skript")
def test_process_lifecycle_and_restart(tmp_path: Path) -> None:
    async def run() -> None:
        fake = tmp_path / "svxlink"
        fake.write_text(FAKE_SVX)
        fake.chmod(0o755)
        ev = Events()
        c = S.SvxLinkClient(_cfg(), ev, work_dir=tmp_path / "svx", binary=str(fake))
        c._pty_write = lambda path, text: True  # type: ignore[assignment]
        await c.start()
        try:
            await wait_until(lambda: c.state == "verbunden", 5)
            assert "talker_start" in ev.names()
            assert "MONITOR_TGS=262,20" in c.paths.conf.read_text()
            c.set_monitor([262, 20, 26599])
            await wait_until(lambda: "26599" in c.paths.conf.read_text(), 5)
            await wait_until(lambda: c.state == "verbunden", 5)
        finally:
            await c.stop()
        assert c.state == "getrennt"
    asyncio.run(run())


@pytest.mark.skipif(sys.platform == "win32", reason="UDP-Test unter Linux")
def test_udp_audio_roundtrip(tmp_path: Path) -> None:
    async def run() -> None:
        ev = Events()
        fake = tmp_path / "svxlink"
        fake.write_text(FAKE_SVX)
        fake.chmod(0o755)
        c = S.SvxLinkClient(_cfg(), ev, work_dir=tmp_path / "svx", binary=str(fake))
        c._pty_write = lambda path, text: True  # type: ignore[assignment]
        rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        rx.bind(("127.0.0.1", S.PORT_TO_SVX))
        rx.settimeout(2)
        await c.start()
        try:
            await wait_until(lambda: c.state == "verbunden", 5)
            tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            tx.sendto(b"\3" * 640, ("127.0.0.1", S.PORT_FROM_SVX))
            await wait_until(lambda: "audio" in ev.names(), 2)
            c.send_audio(b"\4" * 640)
            data = await asyncio.get_running_loop().run_in_executor(None, rx.recv, 2048)
            assert data == b"\4" * 640
        finally:
            await c.stop()
            rx.close()
    asyncio.run(run())

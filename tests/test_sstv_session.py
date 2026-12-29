"""SSTV-Sitzung (TG 26599 merken/wiederherstellen) und SSTV-Senden auf dem Linux-PC."""
from __future__ import annotations

import asyncio

import pytest

from tests.test_web import Env, FRAME, env, is_state, recv_json, wait_for  # noqa: F401

SSTV_TG = 26599
SSTV_TG2 = 265990


def is_notice(d: dict) -> bool:
    return d.get("type") == "notice"


async def _scan_on(ws) -> None:
    await ws.send_json({"cmd": "scan", "enabled": True})
    await recv_json(ws, lambda d: is_state(d) and d["scan"]["enabled"])


async def _view(ws, on: bool) -> dict:
    await ws.send_json({"cmd": "sstv_view", "on": on})
    return await recv_json(ws, lambda d: is_state(d) and d["sstv"]["in_session"] is on)


async def test_view_on_selects_26599_and_pauses_scan(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await _scan_on(ws)
    st = await _view(ws, True)
    assert st["tg"] == SSTV_TG
    assert st["scan"]["enabled"] is False
    assert st["sstv"]["tg"] == SSTV_TG
    assert st["sstv"]["tgs"] == [SSTV_TG, SSTV_TG2]
    assert st["sstv"]["session"] is True and st["sstv"]["in_session"] is True
    assert st["sstv"]["busy"] is None
    assert st["sstv"]["activity"] == {"26599": None, "265990": None}
    assert "on" in st["sstv"]["bg"]
    await ws.close()


async def test_view_off_restores_tg_and_scan(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await _scan_on(ws)
    await _view(ws, True)
    st = await _view(ws, False)
    assert st["tg"] == 262
    assert st["scan"]["enabled"] is True
    assert st["sstv"]["session"] is False
    await ws.close()


async def test_view_off_keeps_manual_tg_change(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await _scan_on(ws)
    await _view(ws, True)
    await ws.send_json({"cmd": "select_tg", "tg": 91})
    await recv_json(ws, lambda d: is_state(d) and d["tg"] == 91)
    st = await _view(ws, False)
    assert st["tg"] == 91
    assert st["scan"]["enabled"] is False
    await ws.close()


async def test_view_restored_on_disconnect(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await _view(ws, True)
    assert env.refl.current_tg == SSTV_TG
    await ws.close()
    assert await wait_for(lambda: env.refl.current_tg == 262)
    assert env.station.snapshot()["sstv"]["session"] is False


async def test_view_double_on_counts_once(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await _view(ws, True)
    await ws.send_json({"cmd": "sstv_view", "on": True})
    await _view(ws, False)
    assert env.refl.current_tg == 262
    await ws.close()


async def test_view_refcount_two_clients(env):
    a = await env.ws()
    await recv_json(a, is_state)
    b = await env.ws()
    await recv_json(b, is_state)
    await _view(a, True)
    await _view(b, True)
    await _view(a, False)
    assert env.refl.current_tg == SSTV_TG
    await b.close()
    assert await wait_for(lambda: env.refl.current_tg == 262)
    await a.close()


async def test_view_while_scanner_holds_26599(tmp_path):
    e = Env(tmp_path, monitor_tgs=[262, 9990, SSTV_TG])
    await e.start()
    try:
        ws = await e.ws()
        await recv_json(ws, is_state)
        await _scan_on(ws)
        e.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL1ABC"})
        await recv_json(ws, lambda d: is_state(d) and d["scan"]["holding_tg"] == SSTV_TG)
        await _view(ws, True)
        st = await _view(ws, False)
        assert st["tg"] == SSTV_TG
        assert st["scan"]["enabled"] is True
        await ws.close()
    finally:
        await e.close()


async def test_sstv_ptt_wrong_tg_refused(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await ws.send_json({"cmd": "ptt", "on": True, "mode": "sstv"})
    n = await recv_json(ws, is_notice)
    assert n["text"] == "SSTV nur auf TG 26599 oder 265990"
    assert n.get("ptt_refused") is True
    assert env.station.txguard.active is False
    await ws.close()


async def test_sstv_ptt_refused_while_talker(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await _view(ws, True)
    env.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL1ABC"})
    await recv_json(ws, lambda d: is_state(d) and d["talker"] is not None)
    await ws.send_json({"cmd": "ptt", "on": True, "mode": "sstv"})
    n = await recv_json(ws, is_notice)
    assert n["text"] == "Senden nicht möglich: auf TG 26599 spricht gerade DL1ABC"
    assert n.get("ptt_refused") is True
    assert env.station.txguard.active is False
    await ws.close()


async def test_sstv_ptt_sets_and_resets_profile(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await _view(ws, True)
    await ws.send_json({"cmd": "ptt", "on": True, "mode": "sstv"})
    await recv_json(ws, lambda d: is_state(d) and d["tx"]["owner_is_me"])
    assert env.refl.tx_profiles[-1] == "sstv"
    await ws.send_bytes(FRAME)
    assert await wait_for(lambda: len(env.refl.sent) == 1)
    await ws.send_json({"cmd": "ptt", "on": False})
    await recv_json(ws, lambda d: is_state(d) and not d["tx"]["active"])
    assert env.refl.tx_profiles[-1] == "voice"
    await ws.close()


async def test_sstv_tx_stopped_on_disconnect_restores_profile(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await _view(ws, True)
    await ws.send_json({"cmd": "ptt", "on": True, "mode": "sstv"})
    await recv_json(ws, lambda d: is_state(d) and d["tx"]["owner_is_me"])
    await ws.close()
    assert await wait_for(lambda: env.refl.end_tx_calls == 1)
    assert env.refl.tx_profiles[-1] == "voice"
    assert await wait_for(lambda: env.refl.current_tg == 262)


async def test_voice_ptt_unchanged_on_26599(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await _view(ws, True)
    env.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL1ABC"})
    await recv_json(ws, lambda d: is_state(d) and d["talker"] is not None)
    await ws.send_json({"cmd": "ptt", "on": True})
    n = await recv_json(ws, is_notice)
    assert "Achtung" in n["text"]
    assert env.station.txguard.active is True
    assert "sstv" not in env.refl.tx_profiles
    await ws.close()


@pytest.mark.parametrize("bad", [None, "x", 1])
async def test_sstv_view_requires_bool(env, bad):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await ws.send_json({"cmd": "sstv_view", "on": bad})
    n = await recv_json(ws, is_notice)
    assert n["text"] == "Ungültige Nachricht"
    await ws.close()


async def test_tg_change_during_sstv_tx_stops_transmission(env):
    a = await env.ws()
    await recv_json(a, is_state)
    b = await env.ws()
    await recv_json(b, is_state)
    await _view(a, True)
    await a.send_json({"cmd": "ptt", "on": True, "mode": "sstv"})
    await recv_json(a, lambda d: is_state(d) and d["tx"]["owner_is_me"])
    await b.send_json({"cmd": "select_tg", "tg": 91})
    st = await recv_json(a, lambda d: is_state(d) and d["tg"] == 91)
    assert st["tx"]["active"] is False
    assert env.refl.end_tx_calls == 1
    assert env.refl.tx_profiles[-1] == "voice"
    await a.send_bytes(FRAME)
    await asyncio.sleep(0.1)
    assert env.refl.sent == []          # kein SSTV-Ton auf TG 91
    await a.close()
    await b.close()


async def test_sstv_ptt_refused_while_own_voice_tx(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await _view(ws, True)
    await ws.send_json({"cmd": "ptt", "on": True})
    await recv_json(ws, lambda d: is_state(d) and d["tx"]["owner_is_me"])
    await ws.send_json({"cmd": "ptt", "on": True, "mode": "sstv"})
    n = await recv_json(ws, is_notice)
    assert n["text"] == "Senden nicht möglich: Sprechtaste noch gedrückt"
    assert "sstv" not in env.refl.tx_profiles
    await ws.close()


# --- Betrieb auf der SSTV-TG anzeigen (roter Punkt am Reiter) ---------------

def test_reflector_always_monitors_sstv_tg(env):
    assert env.refl.monitor == [262, 9990, SSTV_TG, SSTV_TG2]
    assert SSTV_TG not in env.station.scanner.monitor_tgs


async def test_monitor_change_keeps_sstv_tg(env):
    from fmnetweb import config as C
    cfg = C.load(env.cfg_path)
    cfg.monitor_tgs = [91]
    await env.station.apply_config(cfg)
    assert env.refl.monitor == [91, SSTV_TG, SSTV_TG2]
    assert env.station.scanner.monitor_tgs == [91]


async def test_busy_shown_while_on_other_tg(env, monkeypatch):
    monkeypatch.setattr("fmnetweb.app.SSTV_AUTO_TAIL_S", 0.05)
    ws = await env.ws()
    st = await recv_json(ws, is_state)
    assert st["tg"] == 262 and st["sstv"]["busy"] is None
    env.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL1PIC"})
    st = await recv_json(ws, lambda d: is_state(d) and d["sstv"]["busy"])
    assert st["sstv"]["busy"] == {"call": "DL1PIC"}
    assert st["tg"] == SSTV_TG and st["sstv"]["auto"] is True
    env.refl.emit("talker_stop", {"tg": SSTV_TG, "callsign": "DL1PIC"})
    st = await recv_json(ws, lambda d: is_state(d) and d["tg"] == 262)
    assert st["sstv"]["auto"] is False
    await ws.close()


async def test_scan_restored_after_sstv_auto(env, monkeypatch):
    monkeypatch.setattr("fmnetweb.app.SSTV_AUTO_TAIL_S", 0.05)
    ws = await env.ws()
    await recv_json(ws, is_state)
    await _scan_on(ws)
    env.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL1PIC"})
    st = await recv_json(ws, lambda d: is_state(d) and d["tg"] == SSTV_TG)
    assert st["scan"]["enabled"] is False
    assert st["sstv"]["auto"] is True
    env.refl.emit("talker_stop", {"tg": SSTV_TG, "callsign": "DL1PIC"})
    st = await recv_json(ws, lambda d: is_state(d) and d["tg"] == 262 and d["scan"]["enabled"])
    await ws.close()


async def test_recent_own_tx_blocks_sstv_auto(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    env.station._last_own_tx = env.station._clock()
    env.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL1PIC"})
    st = await recv_json(ws, lambda d: is_state(d) and d["sstv"]["busy"])
    assert st["tg"] == 262 and st["sstv"]["auto"] is False
    assert env.refl.selected == []
    await ws.close()


async def test_idle_s_zero_allows_sstv_auto_right_after_own_tx(tmp_path):
    e = Env(tmp_path, idle_s=0)
    await e.start()
    try:
        ws = await e.ws()
        await recv_json(ws, is_state)
        e.station._last_own_tx = e.station._clock()
        e.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL1PIC"})
        st = await recv_json(ws, lambda d: is_state(d) and d["tg"] == SSTV_TG)
        assert st["sstv"]["auto"] is True
        await ws.close()
    finally:
        await e.close()


async def test_sstv_auto_rx_off_does_not_switch(tmp_path):
    e = Env(tmp_path, sstv_auto_rx=False)
    await e.start()
    try:
        ws = await e.ws()
        st = await recv_json(ws, is_state)
        assert st["tg"] == 262
        e.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL1PIC"})
        st = await recv_json(ws, lambda d: is_state(d) and d["sstv"]["busy"])
        assert st["tg"] == 262 and st["sstv"]["auto"] is False
        assert e.refl.selected == []
        await ws.close()
    finally:
        await e.close()


async def test_sstv_auto_closed_off_does_not_switch_without_browser(tmp_path):
    e = Env(tmp_path, sstv_auto_rx=True, sstv_auto_rx_closed=False)
    await e.start()
    try:
        assert e.refl.current_tg == 262
        e.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL1PIC"})
        await asyncio.sleep(0.05)
        assert e.refl.current_tg == 262
        assert e.refl.selected == []
        assert e.station.snapshot()["sstv"]["auto"] is False
    finally:
        await e.close()


async def test_sstv_auto_without_browser_uses_closed_switch(tmp_path):
    e = Env(tmp_path, sstv_auto_rx=False, sstv_auto_rx_closed=True)
    await e.start()
    try:
        e.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL1PIC"})
        assert await wait_for(lambda: e.refl.current_tg == SSTV_TG)
        assert e.station.snapshot()["sstv"]["auto"] is True
    finally:
        await e.close()


async def test_sstv_auto_open_page_ignores_closed_switch(tmp_path):
    e = Env(tmp_path, sstv_auto_rx=True, sstv_auto_rx_closed=False)
    await e.start()
    try:
        ws = await e.ws()
        await recv_json(ws, is_state)
        e.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL1PIC"})
        st = await recv_json(ws, lambda d: is_state(d) and d["tg"] == SSTV_TG)
        assert st["sstv"]["auto"] is True
        await ws.close()
    finally:
        await e.close()


async def test_last_browser_close_stops_auto_when_closed_off(tmp_path, monkeypatch):
    monkeypatch.setattr("fmnetweb.app.SSTV_AUTO_TAIL_S", 0.05)
    e = Env(tmp_path, sstv_auto_rx=True, sstv_auto_rx_closed=False)
    await e.start()
    try:
        ws = await e.ws()
        await recv_json(ws, is_state)
        e.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL1PIC"})
        st = await recv_json(ws, lambda d: is_state(d) and d["tg"] == SSTV_TG)
        assert st["sstv"]["auto"] is True
        await ws.close()
        assert await wait_for(lambda: e.refl.current_tg == 262)
        assert e.station.snapshot()["sstv"]["auto"] is False
    finally:
        await e.close()


async def test_settings_disable_sstv_auto_restores_tg(env, monkeypatch):
    monkeypatch.setattr("fmnetweb.app.SSTV_AUTO_TAIL_S", 0.05)
    ws = await env.ws()
    await recv_json(ws, is_state)
    env.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL1PIC"})
    st = await recv_json(ws, lambda d: is_state(d) and d["tg"] == SSTV_TG)
    assert st["sstv"]["auto"] is True
    r = await env.client.post("/api/settings", headers=env.auth,
                              json={"sstv_auto_rx": False})
    assert r.status == 200, await r.text()
    st = await recv_json(ws, lambda d: is_state(d) and d["tg"] == 262)
    assert st["sstv"]["auto"] is False
    env.refl.emit("talker_stop", {"tg": SSTV_TG, "callsign": "DL1PIC"})
    env.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL2PIC"})
    st = await recv_json(ws, lambda d: is_state(d) and d["sstv"]["busy"])
    assert st["tg"] == 262 and st["sstv"]["auto"] is False
    await ws.close()


async def test_busy_survives_leaving_sstv_view(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await _view(ws, True)
    env.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL1PIC"})
    await recv_json(ws, lambda d: is_state(d) and d["sstv"]["busy"])
    st = await _view(ws, False)
    assert st["tg"] == 262
    assert st["sstv"]["busy"] == {"call": "DL1PIC"}
    await ws.close()


# --- zweite SSTV-TG 265990 --------------------------------------------------

async def _set_tg(ws, tg: int) -> None:
    await ws.send_json({"cmd": "sstv_tg", "tg": tg})


async def test_sstv_tg_switch_in_session(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await _view(ws, True)
    await _set_tg(ws, SSTV_TG2)
    st = await recv_json(ws, lambda d: is_state(d) and d["tg"] == SSTV_TG2)
    assert st["sstv"]["tg"] == SSTV_TG2
    st = await _view(ws, False)
    assert st["tg"] == 262
    await ws.close()


async def test_sstv_tg_remembered_for_next_session(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await _set_tg(ws, SSTV_TG2)
    await recv_json(ws, lambda d: is_state(d) and d["sstv"]["tg"] == SSTV_TG2)
    assert env.refl.current_tg == 262
    st = await _view(ws, True)
    assert st["tg"] == SSTV_TG2
    await ws.close()


async def test_sstv_tg_invalid_refused(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await _view(ws, True)
    await _set_tg(ws, 91)
    n = await recv_json(ws, is_notice)
    assert n["text"] == "SSTV nur auf TG 26599 oder 265990"
    assert env.refl.current_tg == SSTV_TG
    assert env.station.snapshot()["sstv"]["tg"] == SSTV_TG
    await ws.close()


async def test_sstv_ptt_allowed_on_265990(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await _view(ws, True)
    await _set_tg(ws, SSTV_TG2)
    await recv_json(ws, lambda d: is_state(d) and d["tg"] == SSTV_TG2)
    await ws.send_json({"cmd": "ptt", "on": True, "mode": "sstv"})
    await recv_json(ws, lambda d: is_state(d) and d["tx"]["owner_is_me"])
    assert env.refl.tx_profiles[-1] == "sstv"
    await ws.close()


async def test_sstv_ptt_refused_on_91(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await ws.send_json({"cmd": "select_tg", "tg": 91})
    await recv_json(ws, lambda d: is_state(d) and d["tg"] == 91)
    await ws.send_json({"cmd": "ptt", "on": True, "mode": "sstv"})
    n = await recv_json(ws, is_notice)
    assert n["text"] == "SSTV nur auf TG 26599 oder 265990"
    assert env.station.txguard.active is False
    await ws.close()


async def test_sstv_busy_text_names_current_tg(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await _view(ws, True)
    await _set_tg(ws, SSTV_TG2)
    await recv_json(ws, lambda d: is_state(d) and d["tg"] == SSTV_TG2)
    env.refl.emit("talker_start", {"tg": SSTV_TG2, "callsign": "DL1ABC"})
    await recv_json(ws, lambda d: is_state(d) and d["talker"] is not None)
    await ws.send_json({"cmd": "ptt", "on": True, "mode": "sstv"})
    n = await recv_json(ws, is_notice)
    assert n["text"] == "Senden nicht möglich: auf TG 265990 spricht gerade DL1ABC"
    await ws.close()


def test_reflector_monitors_both_sstv_tgs(env):
    assert SSTV_TG in env.refl.monitor and SSTV_TG2 in env.refl.monitor


def test_scan_skips_both_sstv_tgs(env):
    assert SSTV_TG not in env.station.scanner.monitor_tgs
    assert SSTV_TG2 not in env.station.scanner.monitor_tgs
    assert env.station.scanner.exclude >= {SSTV_TG, SSTV_TG2}


async def test_scan_does_not_jump_to_265990(env, monkeypatch):
    monkeypatch.setattr("fmnetweb.app.SSTV_AUTO_TAIL_S", 0.05)
    ws = await env.ws()
    await recv_json(ws, is_state)
    await _scan_on(ws)
    env.refl.emit("talker_start", {"tg": SSTV_TG2, "callsign": "DL1PIC"})
    st = await recv_json(ws, lambda d: is_state(d) and d["tg"] == SSTV_TG2)
    assert st["sstv"]["activity"]["265990"] == {"call": "DL1PIC"}
    assert st["sstv"]["auto"] is True
    env.refl.emit("talker_stop", {"tg": SSTV_TG2, "callsign": "DL1PIC"})
    st = await recv_json(ws, lambda d: is_state(d) and d["tg"] == 262 and d["scan"]["enabled"])
    await ws.close()


async def test_activity_other_tg(env, monkeypatch):
    monkeypatch.setattr("fmnetweb.app.SSTV_AUTO_TAIL_S", 0.05)
    ws = await env.ws()
    await recv_json(ws, is_state)
    env.refl.emit("talker_start", {"tg": SSTV_TG2, "callsign": "DL1ABC"})
    st = await recv_json(ws, lambda d: is_state(d) and d["tg"] == SSTV_TG2)
    assert st["sstv"]["tg"] == SSTV_TG
    assert st["sstv"]["activity"]["265990"] == {"call": "DL1ABC"}
    assert st["sstv"]["activity"]["26599"] is None
    assert st["sstv"]["auto"] is True
    await ws.close()


async def test_sstv_tg_switch_stops_own_sstv_tx(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await _view(ws, True)
    await ws.send_json({"cmd": "ptt", "on": True, "mode": "sstv"})
    await recv_json(ws, lambda d: is_state(d) and d["tx"]["owner_is_me"])
    await _set_tg(ws, SSTV_TG2)
    st = await recv_json(ws, lambda d: is_state(d) and d["tg"] == SSTV_TG2)
    assert st["tx"]["active"] is False
    assert env.refl.end_tx_calls == 1
    assert env.refl.tx_profiles[-1] == "voice"
    await ws.send_bytes(FRAME)
    await asyncio.sleep(0.1)
    assert env.refl.sent == []
    await ws.close()


async def test_session_auto_switches_other_sstv_tg(env, monkeypatch):
    monkeypatch.setattr("fmnetweb.app.SSTV_AUTO_TAIL_S", 0.05)
    ws = await env.ws()
    await recv_json(ws, is_state)
    await _view(ws, True)
    await _set_tg(ws, SSTV_TG2)
    await recv_json(ws, lambda d: is_state(d) and d["tg"] == SSTV_TG2)
    env.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL1PIC"})
    st = await recv_json(ws, lambda d: is_state(d) and d["tg"] == SSTV_TG)
    assert st["sstv"]["tg"] == SSTV_TG2
    assert st["sstv"]["in_session"] is True
    assert st["sstv"]["auto"] is False
    env.refl.emit("talker_stop", {"tg": SSTV_TG, "callsign": "DL1PIC"})
    st = await recv_json(ws, lambda d: is_state(d) and d["tg"] == SSTV_TG2)
    assert st["sstv"]["tg"] == SSTV_TG2
    assert st["sstv"]["in_session"] is True
    await ws.close()


async def test_session_recent_tx_keeps_chosen_sstv_tg(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await _view(ws, True)
    await _set_tg(ws, SSTV_TG2)
    await recv_json(ws, lambda d: is_state(d) and d["tg"] == SSTV_TG2)
    env.station._last_own_tx = env.station._clock()
    env.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL1PIC"})
    st = await recv_json(ws, lambda d: is_state(d) and d["sstv"]["activity"]["26599"])
    assert st["tg"] == SSTV_TG2
    await ws.close()


async def test_session_keeps_current_sstv_while_busy(env, monkeypatch):
    monkeypatch.setattr("fmnetweb.app.SSTV_AUTO_TAIL_S", 0.05)
    ws = await env.ws()
    await recv_json(ws, is_state)
    await _view(ws, True)
    await _set_tg(ws, SSTV_TG2)
    await recv_json(ws, lambda d: is_state(d) and d["tg"] == SSTV_TG2)
    env.refl.emit("talker_start", {"tg": SSTV_TG2, "callsign": "DL1ABC"})
    await recv_json(ws, lambda d: is_state(d) and d["talker"] is not None)
    env.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL1PIC"})
    st = await recv_json(ws, lambda d: is_state(d) and d["sstv"]["activity"]["26599"])
    assert st["tg"] == SSTV_TG2
    env.refl.emit("talker_stop", {"tg": SSTV_TG2, "callsign": "DL1ABC"})
    st = await recv_json(ws, lambda d: is_state(d) and d["tg"] == SSTV_TG)
    assert st["sstv"]["activity"]["26599"] == {"call": "DL1PIC"}
    env.refl.emit("talker_stop", {"tg": SSTV_TG, "callsign": "DL1PIC"})
    st = await recv_json(ws, lambda d: is_state(d) and d["tg"] == SSTV_TG2)
    await ws.close()


async def test_listen_on_sstv_tg_hops_to_other(env, monkeypatch):
    monkeypatch.setattr("fmnetweb.app.SSTV_AUTO_TAIL_S", 0.05)
    ws = await env.ws()
    await recv_json(ws, is_state)
    await ws.send_json({"cmd": "select_tg", "tg": SSTV_TG2})
    await recv_json(ws, lambda d: is_state(d) and d["tg"] == SSTV_TG2)
    env.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL1PIC"})
    assert env.refl.current_tg == SSTV_TG2  # gerade von Hand gewählt: Wartezeit läuft
    env.refl.emit("talker_stop", {"tg": SSTV_TG, "callsign": "DL1PIC"})
    env.clock.t += 121
    env.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL1PIC"})
    st = await recv_json(ws, lambda d: is_state(d) and d["tg"] == SSTV_TG)
    assert st["sstv"]["auto"] is True
    env.refl.emit("talker_stop", {"tg": SSTV_TG, "callsign": "DL1PIC"})
    st = await recv_json(ws, lambda d: is_state(d) and d["tg"] == SSTV_TG2)
    assert st["sstv"]["auto"] is False
    await ws.close()


async def test_view_off_from_265990_restores_prev_26599(tmp_path):
    e = Env(tmp_path, monitor_tgs=[262, 9990])
    await e.start()
    try:
        ws = await e.ws()
        await recv_json(ws, is_state)
        await ws.send_json({"cmd": "select_tg", "tg": SSTV_TG})
        await recv_json(ws, lambda d: is_state(d) and d["tg"] == SSTV_TG)
        await _view(ws, True)
        await _set_tg(ws, SSTV_TG2)
        await recv_json(ws, lambda d: is_state(d) and d["tg"] == SSTV_TG2)
        st = await _view(ws, False)
        assert st["tg"] == SSTV_TG
        await ws.close()
    finally:
        await e.close()


async def _followed(tmp_path, monkeypatch):
    """Station folgt gerade von TG 262 aus einem Sofort-Favoriten auf TG 91."""
    from fmnetweb import app as A
    monkeypatch.setattr(A, "SSTV_AUTO_TAIL_S", 0.02)
    monkeypatch.setattr(A, "FOLLOW_TAIL_S", 5.0)
    e = Env(tmp_path, favorite_switch_tgs=[91])
    await e.start()
    act = [{"tg": 91, "call": "DL9QQQ", "since": 5.0}]
    e.station.activity.active = lambda: act
    e.station._follow_consider(act)
    assert e.refl.current_tg == 91
    act.clear()
    return e


async def test_sstv_auto_during_follow_returns_to_origin(tmp_path, monkeypatch):
    e = await _followed(tmp_path, monkeypatch)
    try:
        e.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL8QQQ"})
        assert e.refl.current_tg == SSTV_TG
        e.refl.emit("talker_stop", {"tg": SSTV_TG, "callsign": "DL8QQQ"})
        assert await wait_for(lambda: e.refl.current_tg == 262)
    finally:
        await e.close()


async def test_sstv_view_during_follow_returns_to_origin(tmp_path, monkeypatch):
    e = await _followed(tmp_path, monkeypatch)
    try:
        ws = await e.ws()
        await _view(ws, True)
        st = await _view(ws, False)
        assert st["tg"] == 262
        await ws.close()
    finally:
        await e.close()


async def test_closed_page_without_node_stays(tmp_path, monkeypatch):
    from fmnetweb import sstv_bg
    monkeypatch.setattr(sstv_bg, "find_node", lambda: None)
    e = Env(tmp_path)
    await e.start()
    try:
        e.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL8QQQ"})
        assert e.refl.current_tg == 262
    finally:
        await e.close()


async def test_old_gallery_image_keeps_time(env):
    await env.login()
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 20
    r = await env.client.post("/api/sstv-images?call=DL8QQQ&ts=1700000000.5", data=png, headers=env.auth)
    assert r.status == 200 and (await r.json())["image"]["ts"] == 1700000000.5
    for bad in ("x", "-1", "nan", "99999999999"):
        r = await env.client.post("/api/sstv-images?ts=" + bad, data=png, headers=env.auth)
        assert r.status == 400

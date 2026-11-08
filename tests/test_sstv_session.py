"""SSTV-Sitzung (TG 26599 merken/wiederherstellen) und SSTV-Senden auf dem Pi."""
from __future__ import annotations

import asyncio

import pytest

from tests.test_web import Env, FRAME, env, is_state, recv_json, wait_for  # noqa: F401

SSTV_TG = 26599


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
    assert st["sstv"] == {"tg": SSTV_TG, "session": True, "in_session": True, "busy": None}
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
    assert n["text"] == "SSTV nur auf TG 26599"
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
    assert env.refl.monitor == [262, 9990, SSTV_TG]
    assert SSTV_TG not in env.station.scanner.monitor_tgs


async def test_monitor_change_keeps_sstv_tg(env):
    from fmnetweb import config as C
    cfg = C.load(env.cfg_path)
    cfg.monitor_tgs = [91]
    await env.station.apply_config(cfg)
    assert env.refl.monitor == [91, SSTV_TG]
    assert env.station.scanner.monitor_tgs == [91]


async def test_busy_shown_while_on_other_tg(env):
    ws = await env.ws()
    st = await recv_json(ws, is_state)
    assert st["tg"] == 262 and st["sstv"]["busy"] is None
    env.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL1PIC"})
    st = await recv_json(ws, lambda d: is_state(d) and d["sstv"]["busy"])
    assert st["sstv"]["busy"] == {"call": "DL1PIC"}
    assert st["tg"] == 262 and st["talker"] is None
    env.refl.emit("talker_stop", {"tg": SSTV_TG, "callsign": "DL1PIC"})
    st = await recv_json(ws, lambda d: is_state(d) and d["sstv"]["busy"] is None)
    await ws.close()


async def test_scan_does_not_jump_to_sstv_tg(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await _scan_on(ws)
    env.refl.emit("talker_start", {"tg": SSTV_TG, "callsign": "DL1PIC"})
    st = await recv_json(ws, lambda d: is_state(d) and d["sstv"]["busy"])
    assert st["tg"] == 262 and env.refl.selected == []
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

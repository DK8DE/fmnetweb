from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from aiohttp import web

from fmnetweb.activity import NetActivity, TgNames

DATA = Path(__file__).parent / "data"


class Clock:
    def __init__(self, t: float = 1000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


def _payload(talk: str, call: str = "DL1ABC", tg: str = "262") -> bytes:
    return json.dumps({"time": "07:59:36", "talk": talk, "call": call,
                       "tg": tg, "server": "1"}).encode()


def make(clock=None, **kw):
    changes, heard = [], []
    act = NetActivity(lambda a: changes.append(a), lambda l: heard.append(l),
                      clock or Clock(), **kw)
    return act, changes, heard


class FakeMqtt:
    def __init__(self, fail: bool = False):
        self.fail = fail
        self.stopped = False
        self.connects = 0

    def tls_set(self, *a, **k): pass
    def ws_set_options(self, *a, **k): pass
    def subscribe(self, *a, **k): pass

    def connect(self, *a, **k):
        self.connects += 1
        self.last_connect = a[:2]
        if self.fail:
            raise OSError("keine Verbindung")

    def loop_start(self): pass

    def loop_stop(self):
        self.stopped = True

    def disconnect(self): pass


def test_mqtt_start_stop():
    clock = Clock()
    act, changes, heard = make(clock)
    act.handle_mqtt("/server/statethr/1", _payload("start"))
    assert act.active() == [{"tg": 262, "call": "DL1ABC", "since": 1000.0}]
    clock.t = 1004.0
    act.handle_mqtt("/server/statethr/1", _payload("stop"))
    assert act.active() == []
    lh = act.lastheard()
    assert lh[0]["call"] == "DL1ABC" and lh[0]["tg"] == 262
    assert lh[0]["duration"] == 4.0
    assert changes[-1] == [] and heard


def test_other_topics_and_garbage_ignored():
    act, changes, _ = make()
    act.handle_mqtt("/server/other", _payload("start"))
    act.handle_mqtt("/server/statethr/1", b"not json")
    act.handle_mqtt("/server/m2/statethr/1", _payload("start", tg="9"))
    assert [e["tg"] for e in act.active()] == [9]


def test_newest_first_and_lastheard_limit():
    clock = Clock()
    act, _, _ = make(clock)
    for i in range(25):
        clock.t += 1
        act.handle_mqtt("/server/statethr/1", _payload("start", f"DL{i}", "1"))
        clock.t += 1
        act.handle_mqtt("/server/statethr/1", _payload("stop", f"DL{i}", "1"))
    lh = act.lastheard()
    assert len(lh) == 20 and lh[0]["call"] == "DL24"
    act.handle_mqtt("/server/statethr/1", _payload("start", "A", "1"))
    clock.t += 1
    act.handle_mqtt("/server/statethr/1", _payload("start", "B", "2"))
    assert [e["call"] for e in act.active()] == ["B", "A"]


def test_new_talker_ends_entry_with_lost_stop():
    # "stop" von DL1ABC ging verloren: der nächste Sprecher auf der TG beendet ihn.
    clock = Clock()
    act, _, _ = make(clock)
    act.handle_mqtt("/server/statethr/1", _payload("start", "DL1ABC", "262"))
    act.handle_mqtt("/server/statethr/1", _payload("start", "DB0XYZ", "9"))
    clock.t += 5
    act.handle_mqtt("/server/statethr/1", _payload("start", "DL2XYZ", "262"))
    assert sorted((e["tg"], e["call"]) for e in act.active()) == [(9, "DB0XYZ"), (262, "DL2XYZ")]
    lh = act.lastheard()
    assert lh[0]["call"] == "DL1ABC" and lh[0]["duration"] == 5.0
    # dasselbe Rufzeichen startet auf einer anderen TG: alter Eintrag endet
    act.handle_mqtt("/server/statethr/1", _payload("start", "DB0XYZ", "26"))
    assert sorted((e["tg"], e["call"]) for e in act.active()) == [(26, "DB0XYZ"), (262, "DL2XYZ")]


def test_stale_entries_dropped():
    clock = Clock()
    act, changes, _ = make(clock)
    act.handle_mqtt("/server/statethr/1", _payload("start"))
    clock.t += 299
    assert len(act.active()) == 1
    clock.t += 2
    assert act.active() == []
    assert changes[-1] == []


def test_live_json_replaces_and_only_fires_on_change():
    act, changes, _ = make(Clock(2_000_000_000.0))
    items = json.loads((DATA / "live.sample.json").read_text(encoding="utf-8"))
    clock = Clock(items[-1]["ts_start"] + 5)
    act, changes, _ = make(clock)
    act.handle_live_json(items)
    a = act.active()
    assert len(a) == len(items) and isinstance(a[0]["tg"], int)
    assert a[0]["since"] >= a[-1]["since"]
    n = len(changes)
    act.handle_live_json(items)
    assert len(changes) == n
    act.handle_live_json([])
    assert act.active() == []


async def _server(live, lastheard):
    app = web.Application()

    async def h_live(_):
        return web.json_response(live)

    async def h_lh(_):
        return web.json_response(lastheard)

    app.router.add_get("/live.json", h_live)
    app.router.add_get("/lastheard.json", h_lh)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    return runner, f"http://127.0.0.1:{port}"


async def test_falls_back_to_polling_when_mqtt_fails():
    now = 1793436700.0
    live = [{"call": "DB0QAF", "tg": "26234", "server": "1",
             "time": "09:50:51", "ts_start": 1793436651}]
    lh = [{"call": "DL2QAA", "tg": "61389", "server": "1", "time": "x",
           "duration": 2, "ts": 1793436657}]
    runner, base = await _server(live, lh)
    got = asyncio.Event()
    act, changes, heard = make(
        Clock(now), mqtt_factory=lambda: FakeMqtt(fail=True),
        live_url=base + "/live.json", lastheard_url=base + "/lastheard.json",
        fallback_delay=0.2, poll_interval=0.1, reconnect_delay=0.1)
    act._on_change = lambda a: (changes.append(a), got.set())
    await act.start()
    try:
        await asyncio.wait_for(got.wait(), 1.0)
        assert changes[-1][0]["call"] == "DB0QAF" and changes[-1][0]["tg"] == 26234
        await asyncio.sleep(0.2)
        assert act.lastheard()[0]["call"] == "DL2QAA"
    finally:
        await act.stop()
        await runner.cleanup()
    assert not [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]


async def test_stop_stops_mqtt_loop_when_connected():
    fake = FakeMqtt()
    act, _, _ = make(mqtt_factory=lambda: fake, fallback_delay=60,
                     poll_interval=0.05)
    await act.start()
    await asyncio.sleep(0.1)
    await act.stop()
    assert fake.stopped and fake.connects == 1


async def test_tgnames_refresh_and_formats(tmp_path):
    raw = (DATA / "tgdb.sample.json").read_text(encoding="utf-8")
    app = web.Application()
    state = {"body": raw}

    async def h(_):
        return web.Response(text=state["body"], content_type="application/json")

    app.router.add_get("/tgdb.php", h)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    try:
        cache = tmp_path / "sub" / "tg.json"
        n = TgNames(cache, url=f"http://127.0.0.1:{port}/tgdb.php")
        assert n.name(262) == ""
        await n.refresh()
        assert cache.exists() and n.name(262) != "" and n.name(999999999) == ""
        state["body"] = json.dumps([{"tg": 5, "name": "Fuenf"}])
        await n.refresh()
        assert n.name(5) == "Fuenf"
    finally:
        await runner.cleanup()


async def test_tgnames_cache_survives_fetch_error(tmp_path):
    cache = tmp_path / "tg.json"
    cache.write_text(json.dumps({"262": "Deutschland"}), encoding="utf-8")
    n = TgNames(cache, url="http://127.0.0.1:1/tgdb.php")
    n.load_cache()
    assert n.name(262) == "Deutschland"
    await n.refresh()
    assert n.name(262) == "Deutschland"
    assert json.loads(cache.read_text(encoding="utf-8")) == {"262": "Deutschland"}
    n2 = TgNames(cache, url="http://127.0.0.1:1/tgdb.php")
    assert n2.name(262) == "Deutschland"


async def test_raising_callback_does_not_kill_polling():
    state = {"live": [{"call": "A1", "tg": "1", "server": "1", "time": "x",
                       "ts_start": 1793436651}]}
    app = web.Application()

    async def h_live(_):
        return web.json_response(state["live"])

    async def h_lh(_):
        return web.json_response([])

    app.router.add_get("/live.json", h_live)
    app.router.add_get("/lastheard.json", h_lh)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    base = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
    calls = []
    got = asyncio.Event()

    def on_change(a):
        calls.append(a)
        if len(calls) == 1:
            raise RuntimeError("Verbraucher kaputt")
        got.set()

    act = NetActivity(on_change, lambda l: None, Clock(1793436700.0),
                      mqtt_factory=lambda: FakeMqtt(fail=True),
                      live_url=base + "/live.json",
                      lastheard_url=base + "/lastheard.json",
                      fallback_delay=0.1, poll_interval=0.1, reconnect_delay=0.1)
    await act.start()
    try:
        await asyncio.sleep(0.5)
        state["live"] = [{"call": "B2", "tg": "2", "server": "1", "time": "x",
                          "ts_start": 1793436660}]
        await asyncio.wait_for(got.wait(), 1.0)
        assert calls[-1][0]["call"] == "B2"
        # MQTT-Pfad: raising Callback bricht handle_mqtt nicht
        act.handle_mqtt("/server/statethr/1", _payload("start", "C3", "3"))
    finally:
        await act.stop()
        await runner.cleanup()


async def test_set_endpoints_uses_new_mqtt_server():
    fake = FakeMqtt()
    act, _, _ = make(mqtt_factory=lambda: fake, fallback_delay=60, poll_interval=0.05)
    assert act.set_endpoints("live.example.org", 8443, "https://d.example/l.json",
                             "https://d.example/h.json") is True
    assert act.set_endpoints("live.example.org", 8443, "https://d.example/l.json",
                             "https://d.example/h.json") is False
    await act.start()
    await asyncio.sleep(0.1)
    await act.stop()
    assert fake.last_connect == ("live.example.org", 8443)

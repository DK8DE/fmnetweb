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


async def test_stop_stops_mqtt_loop_when_connected():
    fake = FakeMqtt()
    act, _, _ = make(mqtt_factory=lambda: fake)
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

    app.router.add_get("/tgdb_list.txt", h)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    try:
        cache = tmp_path / "sub" / "tg.json"
        n = TgNames(cache, url=f"http://127.0.0.1:{port}/tgdb_list.txt")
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
    n = TgNames(cache, url="http://127.0.0.1:1/tgdb_list.txt")
    n.load_cache()
    assert n.name(262) == "Deutschland"
    await n.refresh()
    assert n.name(262) == "Deutschland"
    assert json.loads(cache.read_text(encoding="utf-8")) == {"262": "Deutschland"}
    n2 = TgNames(cache, url="http://127.0.0.1:1/tgdb_list.txt")
    assert n2.name(262) == "Deutschland"


async def test_set_endpoints_uses_new_mqtt_server():
    fake = FakeMqtt()
    act, _, _ = make(mqtt_factory=lambda: fake)
    assert act.set_endpoints("live.example.org", 1884) is True
    assert act.set_endpoints("live.example.org", 1884) is False
    await act.start()
    await asyncio.sleep(0.1)
    await act.stop()
    assert fake.last_connect == ("live.example.org", 1884)


def test_default_is_official_broker_without_websocket_or_tls():
    fake = FakeMqtt()
    act, _, _ = make(mqtt_factory=lambda: fake)
    assert (act._host, act._port) == ("mqtt.fm-funknetz.de", 1883)
    tls = []
    fake.tls_set = lambda *a, **k: tls.append(1)
    act._setup_client()
    assert tls == []


def test_no_polling_code_left():
    import fmnetweb.activity as A
    src = Path(A.__file__).read_text(encoding="utf-8")
    assert "live.json" not in src and "lastheard.json" not in src
    assert not hasattr(A.NetActivity, "handle_live_json")


def test_raising_callback_does_not_break_handle_mqtt():
    def boom(a):
        raise RuntimeError("Verbraucher kaputt")
    act = NetActivity(boom, lambda l: None, Clock())
    act.handle_mqtt("/server/statethr/1", _payload("start", "C3", "3"))
    assert act.active()[0]["call"] == "C3"


class SubMqtt(FakeMqtt):
    def __init__(self):
        super().__init__()
        self.subs, self.unsubs = [], []

    def subscribe(self, topic, *a, **k):
        self.subs.append(topic)

    def unsubscribe(self, topic, *a, **k):
        self.unsubs.append(topic)


async def test_extra_topics_subscribed_on_connect_and_dispatched():
    fake = SubMqtt()
    act, _, _ = make(mqtt_factory=lambda: fake)
    got = []
    act.add_handler("/server/state/nodes/", lambda t, p: got.append((t, p)))
    act.subscribe("/server/state/nodes/DL1ABC")   # noch nicht verbunden: gemerkt
    await act.start()
    try:
        await asyncio.sleep(0.05)
        act._client = fake
        act._on_connected(fake)
        assert "/server/statethr/1" in fake.subs
        assert "/server/state/nodes/DL1ABC" in fake.subs
        act.subscribe("/server/state/activeTG/262")
        assert fake.subs[-1] == "/server/state/activeTG/262"
        act.unsubscribe("/server/state/activeTG/262")
        assert fake.unsubs == ["/server/state/activeTG/262"]
        act.dispatch("/server/state/nodes/DL1ABC", b"{}")
        assert got == [("/server/state/nodes/DL1ABC", b"{}")]
    finally:
        await act.stop()

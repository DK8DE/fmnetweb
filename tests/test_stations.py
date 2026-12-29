from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

import pytest

from fmnetweb import stations as S
from fmnetweb.stations import StationDirectory, distance_km, parse_mqtt_node

NODE_DF6AX = {"call": "DF6AX-TRX", "location": "Lamspringe", "locator": "JO51ax",
              "lat": 51.979167, "lon": 10.041667, "mode": "FM", "sysop": "Frank",
              "verbund": "FM-Funknetz", "website": "df6ax.de", "default_tg": "31061",
              "projVer": "24.02", "sw": "SvxLink", "swVer": "1.8.0", "isTalker": False,
              "monitoredTGs": [26599, 31061], "tg": 31061}


class Clock:
    def __init__(self, t: float = 1000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


class FakeHub:
    """Ersetzt die MQTT-Verbindung von NetActivity."""

    def __init__(self) -> None:
        self.handlers: List[Tuple[str, Callable[[str, bytes], None]]] = []
        self.subs: Dict[str, int] = {}
        self.log: List[str] = []

    def add_handler(self, prefix: str, fn: Callable[[str, bytes], None]) -> None:
        self.handlers.append((prefix, fn))

    def subscribe(self, topic: str) -> None:
        self.subs[topic] = self.subs.get(topic, 0) + 1
        self.log.append("+" + topic)

    def unsubscribe(self, topic: str) -> None:
        self.subs[topic] -= 1
        if not self.subs[topic]:
            del self.subs[topic]
        self.log.append("-" + topic)

    def send(self, topic: str, payload: Any) -> None:
        raw = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        for prefix, fn in self.handlers:
            if topic.startswith(prefix):
                fn(topic, raw)


def make(tmp_path: Path = None, clock: Clock = None) -> Tuple[StationDirectory, FakeHub, list]:
    updates: list = []
    d = StationDirectory(cache_path=(tmp_path / "stations.json") if tmp_path else None,
                         clock=clock or Clock(), on_update=lambda: updates.append(1))
    hub = FakeHub()
    d.attach(hub)
    return d, hub, updates


def test_distance_lamspringe_berlin():
    d = distance_km(51.979167, 10.041667, 52.52, 13.405)
    assert abs(d - 236) <= 3


def test_distance_zero():
    assert distance_km(50.0, 8.0, 50.0, 8.0) == pytest.approx(0.0)


def test_parse_mqtt_node():
    e = parse_mqtt_node(json.dumps(NODE_DF6AX).encode())
    assert e["name"] == "Frank" and e["location"] == "Lamspringe"
    assert e["lat"] == pytest.approx(51.979167) and e["locator"] == "JO51ax"
    assert e["sw"] == "SvxLink 1.8.0" and e["tg"] == 31061


def test_parse_mqtt_node_position_from_locator():
    e = parse_mqtt_node({"call": "X", "locator": "JO51ax", "lat": None, "lon": None})
    assert e["lat"] is not None and e["lon"] is not None


def test_no_http_polling_left():
    src = Path(S.__file__).read_text(encoding="utf-8")
    assert "58091" not in src and "aiohttp" not in src


def test_active_tg_subscription_follows_selected_tg():
    d, hub, _ = make()
    d.set_tg(31061)
    assert "/server/state/activeTG/31061" in hub.subs
    d.set_tg(262)
    assert "/server/state/activeTG/31061" not in hub.subs
    assert "/server/state/activeTG/262" in hub.subs
    d.set_tg(0)
    assert not [t for t in hub.subs if "activeTG" in t]


async def test_active_tg_lists_stations_and_fetches_their_data_once(tmp_path):
    d, hub, updates = make(tmp_path)
    d.set_tg(31061)
    hub.send("/server/state/activeTG/31061", ["DF6AX-TRX", "DB0QAD"])
    assert d.on_tg(31061) == ["DB0QAD", "DF6AX-TRX"]
    assert d.on_tg(262) == []
    # Einzel-Abos für die Stationsdaten
    assert "/server/state/nodes/DF6AX-TRX" in hub.subs
    hub.send("/server/state/nodes/DF6AX-TRX", NODE_DF6AX)
    # Daten da: Abo sofort wieder beendet
    assert "/server/state/nodes/DF6AX-TRX" not in hub.subs
    e = d.lookup("df6ax-trx")
    assert e["location"] == "Lamspringe" and "tg" not in e
    await asyncio.sleep(S.NOTIFY_DELAY_S + 0.2)
    assert updates
    # erneut gewünscht, Daten frisch: kein neues Abo
    n = len(hub.log)
    d.want(["DF6AX-TRX"])
    assert len(hub.log) == n


def test_activetg_of_other_tg_ignored():
    d, hub, _ = make()
    d.set_tg(262)
    hub.send("/server/state/activeTG/31061", ["A"])
    assert d.on_tg(31061) == [] and d.on_tg(262) == []


def test_pending_limit_and_timeout():
    clock = Clock()
    d, hub, _ = make(clock=clock)
    calls = ["DL%dAA" % i for i in range(S.PENDING_MAX + 10)]
    d.want(calls)
    node_subs = [t for t in hub.subs if t.startswith(S.TOPIC_NODE)]
    assert len(node_subs) == S.PENDING_MAX
    clock.t += S.PENDING_TIMEOUT_S + 1
    d.want([])            # räumt abgelaufene Abos ab und holt die nächsten
    node_subs = [t for t in hub.subs if t.startswith(S.TOPIC_NODE)]
    assert len(node_subs) == 10


def test_refetch_after_ttl():
    clock = Clock()
    d, hub, _ = make(clock=clock)
    d.want(["DF6AX-TRX"])
    hub.send("/server/state/nodes/DF6AX-TRX", NODE_DF6AX)
    clock.t += S.NODE_TTL_S + 1
    d.want(["DF6AX-TRX"])
    assert "/server/state/nodes/DF6AX-TRX" in hub.subs


def test_wildcards_in_calls_not_subscribed():
    d, hub, _ = make()
    d.want(["A/B", "#", "C+", "", None, 5])
    assert hub.subs == {}


def test_network_strings_capped_to_40():
    d, hub, _ = make()
    long = "Ort " + "x" * 500
    d.want(["DL1X"])
    hub.send("/server/state/nodes/DL1X", {"sysop": "N" * 300, "location": long,
                                          "locator": "L" * 300})
    e = d.lookup("DL1X")
    assert e["name"] == "N" * 40 and e["location"] == long[:40]
    assert len(e["locator"]) <= 40


def test_garbage_payload_ignored():
    d, hub, _ = make()
    d.want(["DL1X"])
    hub.send("/server/state/nodes/DL1X", b"kein json")
    hub.send("/server/state/activeTG/kaputt", b"[]")
    assert d.lookup("DL1X") is None


async def test_cache_written_and_loaded(tmp_path):
    d, hub, _ = make(tmp_path)
    d.want(["DF6AX-TRX"])
    hub.send("/server/state/nodes/DF6AX-TRX", NODE_DF6AX)
    await asyncio.sleep(S.NOTIFY_DELAY_S + 0.2)
    d2, hub2, _ = make(tmp_path)
    await d2.start()
    assert d2.lookup("DF6AX-TRX")["name"] == "Frank"
    d2.want(["DF6AX-TRX"])     # aus dem Zwischenspeicher frisch genug
    assert hub2.subs == {}


def test_cache_strings_capped_to_40(tmp_path):
    cache = tmp_path / "stations.json"
    cache.write_text(json.dumps({"ts": 1, "nodes": {"DL1X": {
        "name": "N" * 300, "location": "O" * 300, "lat": None, "lon": None,
        "locator": "L" * 300}}}), encoding="utf-8")
    d = StationDirectory(cache_path=cache)
    d.load_cache()
    e = d.lookup("DL1X")
    assert e["name"] == "N" * 40 and e["location"] == "O" * 40
    assert len(e["locator"]) <= 40


def test_broken_cache_ignored(tmp_path):
    cache = tmp_path / "stations.json"
    cache.write_text("{kaputt", encoding="utf-8")
    d = StationDirectory(cache_path=cache)
    d.load_cache()
    assert len(d) == 0


# --- Belegung aller TGs aus den Stationsdaten (Auge auf ruhigen TGs) ----------

def node(call: str, tg: int, time: str = "2026-12-23 06:51:28", mon: Any = ()) -> dict:
    return {"call": call, "sysop": "Op " + call, "tg": tg, "time": time,
            "monitoredTGs": list(mon)}


ALL = S.TOPIC_NODE + "+"


def sweep(d: StationDirectory, hub: FakeHub, clock: Clock, *nodes: dict) -> None:
    """Eine vollständige Abfrage mit diesen Stationen."""
    d.tick(watching=True)
    assert ALL in hub.subs
    for n in nodes:
        hub.send(S.TOPIC_NODE + n["call"], n)
    clock.t += S.SWEEP_LISTEN_S + 1
    d.tick(watching=True)
    assert ALL not in hub.subs


def test_quiet_tg_shows_tuned_stations_without_activetg():
    clock = Clock()
    d, hub, _ = make(clock=clock)
    d.set_tg(31061)
    assert not d.known(31061)          # noch nichts gehört: unbekannt statt 0
    sweep(d, hub, clock, node("DL1QAA", 31061), node("DL2QBB", 262), node("DL3QCC", 0))
    assert d.known(31061) and d.on_tg(31061) == ["DL1QAA"]
    assert d.on_tg(262) == ["DL2QBB"]  # TG-Wechsel: Zahl ist sofort da
    assert d.lookup("DL1QAA")["name"] == "Op DL1QAA"


def test_logged_off_stations_not_counted():
    clock = Clock()
    d, hub, _ = make(clock=clock)
    d.set_tg(31061)
    sweep(d, hub, clock, node("DL9QAL", 31061, "2026-12-21 02:11:27", [31061]),
          node("DL1QAA", 31061))
    assert d.on_tg(31061) == ["DL1QAA"] and d.listeners(31061) == []


def test_listeners_are_monitoring_but_not_tuned():
    clock = Clock()
    d, hub, _ = make(clock=clock)
    d.set_tg(31061)
    sweep(d, hub, clock, node("DL1QAA", 31061, mon=[31061]), node("DL2QBB", 262, mon=[31061]),
          node("DL3QCC", 0, mon=[31061, "kaputt"]), node("DL4QDD", 0, mon=[91]))
    assert d.on_tg(31061) == ["DL1QAA"]
    assert d.listeners(31061) == ["DL2QBB", "DL3QCC"]


def test_online_with_tg_and_monitor_until_data_is_too_old():
    clock = Clock()
    d, hub, _ = make(clock=clock)
    assert d.occ_age() is None and d.online() == {}
    rev = d.revision
    sweep(d, hub, clock, node("DL1QAA", 31061, mon=[262, 91]), node("DL3QCC", 0),
          node("DL9QAL", 31061, "2026-12-21 02:11:27"))
    assert d.revision > rev and d.occ_age() is not None
    assert d.online() == {"DL1QAA": (31061, [91, 262]), "DL3QCC": (0, [])}
    clock.t += S.OCC_MAX_AGE_S + 60
    assert d.occ_age() is None and d.online() == {}


def test_heard_station_is_online_on_that_tg_at_once():
    clock = Clock()
    d, hub, _ = make(clock=clock)
    d.heard("DL1QAA", 91)              # ohne Abfrage keine Aussage
    assert d.online() == {}
    sweep(d, hub, clock, node("DL1QAA", 262, mon=[262]))
    rev = d.revision
    d.heard("DL1QAA", 91)
    d.heard("DL2QBB", 91)
    assert d.online() == {"DL1QAA": (91, [262]), "DL2QBB": (91, [])}
    assert d.revision == rev + 2
    d.heard("DL1QAA", 91)              # nichts Neues: nicht neu auswerten
    assert d.revision == rev + 2


def test_only_queried_while_someone_watches_and_at_intervals():
    clock = Clock()
    d, hub, _ = make(clock=clock)
    d.set_tg(31061)
    d.tick(watching=False)
    assert ALL not in hub.subs
    sweep(d, hub, clock, node("DL1QAA", 31061))
    clock.t += S.SWEEP_EVERY_S - S.SWEEP_LISTEN_S - 5
    d.tick(watching=True)
    assert ALL not in hub.subs
    clock.t += 10
    d.tick(watching=False)
    assert ALL not in hub.subs
    d.tick(watching=True)
    assert ALL in hub.subs
    d.tick(watching=False)             # Browser zu: Abfrage sofort beenden
    assert ALL not in hub.subs


def test_tg_change_and_open_eye_refresh_but_not_too_often():
    clock = Clock()
    d, hub, _ = make(clock=clock)
    d.set_tg(31061)
    sweep(d, hub, clock, node("DL1QAA", 31061))
    d.set_tg(262)
    d.tick(watching=True)
    assert ALL not in hub.subs         # Daten sind gerade erst gekommen
    clock.t += S.SWEEP_MIN_S + 1
    d.tick(watching=True, calm=False)  # Suchlauf oder Senden: nicht jetzt
    assert ALL not in hub.subs
    d.refresh_soon()
    d.tick(watching=True)
    assert ALL in hub.subs


def test_not_started_without_mqtt_connection():
    d, hub, _ = make()
    hub.connected = False
    d.tick(watching=True)
    assert hub.subs == {}


def test_station_leaves_after_next_query():
    clock = Clock()
    d, hub, _ = make(clock=clock)
    d.set_tg(31061)
    sweep(d, hub, clock, node("DL1QAA", 31061), node("DL2QBB", 31061))
    clock.t += S.SWEEP_EVERY_S
    sweep(d, hub, clock, node("DL1QAA", 31061, "2026-12-23 06:54:28"),
          node("DL3QCC", 0, "2026-12-23 06:54:28"))
    assert d.on_tg(31061) == ["DL1QAA"]


def test_activetg_wins_while_talking_and_stays_after_end():
    clock = Clock()
    d, hub, _ = make(clock=clock)
    d.set_tg(31061)
    sweep(d, hub, clock, node("DL1QAA", 31061), node("DL2QBB", 262))
    hub.send("/server/state/activeTG/31061", ["DL2QBB"])
    assert d.on_tg(31061) == ["DL2QBB"]
    hub.send("/server/state/activeTG/31061", [])   # Gespräch zu Ende: nicht auf 0 springen
    assert d.on_tg(31061) == ["DL2QBB"] and d.on_tg(262) == []


def test_activetg_without_end_message_expires():
    clock = Clock()
    d, hub, _ = make(clock=clock)
    d.set_tg(31061)
    sweep(d, hub, clock, node("DL1QAA", 31061))
    hub.send("/server/state/activeTG/31061", ["DL1QAA", "DL2QBB"])
    clock.t += S.SWEEP_EVERY_S
    sweep(d, hub, clock, node("DL1QAA", 31061, "2026-12-23 06:54:28"))
    assert d.on_tg(31061) == ["DL1QAA"]


def test_own_station_follows_own_tg_at_once():
    clock = Clock()
    d, hub, _ = make(clock=clock)
    d.set_tg(31061, "DF6AX-TRX")
    sweep(d, hub, clock, NODE_DF6AX | {"time": "2026-12-23 06:51:28"})
    assert d.on_tg(31061) == ["DF6AX-TRX"] and d.listeners(31061) == []
    d.set_tg(262, "DF6AX-TRX")
    assert d.on_tg(262) == ["DF6AX-TRX"] and d.on_tg(31061) == []


def test_old_data_becomes_unknown():
    clock = Clock()
    d, hub, _ = make(clock=clock)
    d.set_tg(31061)
    sweep(d, hub, clock, node("DL1QAA", 31061))
    clock.t += S.OCC_MAX_AGE_S + 1
    assert not d.known(31061) and d.on_tg(31061) == []


async def test_burst_processed_in_small_steps():
    d, hub, _ = make()
    d.set_tg(31061)
    d.tick(watching=True)
    for i in range(300):
        hub.send(S.TOPIC_NODE + "DL%d" % i, node("DL%d" % i, 31061))
    assert len(d.on_tg(31061)) < 300   # Audio darf nicht auf den Bestand warten
    await asyncio.sleep(1.5)
    assert len(d.on_tg(31061)) == 300
    await d.stop()


def test_queried_stations_need_no_single_subscription():
    clock = Clock()
    d, hub, _ = make(clock=clock)
    sweep(d, hub, clock, node("DL1QAA", 31061))
    d.want(["DL1QAA"])
    assert hub.subs == {} and d.lookup("DL1QAA")["name"] == "Op DL1QAA"

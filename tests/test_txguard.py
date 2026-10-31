from __future__ import annotations

from fmnetweb.txguard import TxGuard


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def make(max_tx=180):
    clock = Clock()
    stops = []
    return TxGuard(max_tx, stops.append, clock), clock, stops


def test_watchdog_stops_tx_without_audio():
    g, clock, stops = make()
    assert g.try_start("a") is None
    clock.t = 0.5
    g.audio("a")
    clock.t = 1.4
    g.tick()
    assert g.active and stops == []
    clock.t = 1.6
    g.tick()
    assert stops == ["kein Ton (1 s)"]
    assert not g.active and g.owner is None


def test_max_tx_time():
    g, clock, stops = make(180)
    g.try_start("a")
    for i in range(1, 1801):
        clock.t = i * 0.1
        g.audio("a")
    clock.t = 180.1
    g.tick()
    assert stops == ["max. Sendezeit erreicht"]


def test_second_owner_rejected():
    g, _, _ = make()
    g.try_start("a")
    assert g.try_start("b") == "Es sendet bereits ein anderes Gerät"
    assert g.owner == "a"


def test_same_owner_idempotent():
    g, _, _ = make()
    assert g.try_start("a") is None
    assert g.try_start("a") is None


def test_owner_gone_stops():
    g, _, stops = make()
    g.try_start("a")
    g.owner_gone("a")
    assert stops == ["Verbindung getrennt"]
    assert not g.active


def test_owner_gone_other_ignored():
    g, _, stops = make()
    g.try_start("a")
    g.owner_gone("b")
    assert stops == [] and g.active


def test_stop_by_owner_once_and_non_owner_ignored():
    g, _, stops = make()
    g.try_start("a")
    g.stop("b", "losgelassen")
    assert stops == []
    g.stop("a", "losgelassen")
    g.stop("a", "losgelassen")
    assert stops == ["losgelassen"]


def test_elapsed():
    g, clock, _ = make()
    assert g.elapsed_s == 0.0
    g.try_start("a")
    clock.t = 2.5
    assert g.elapsed_s == 2.5

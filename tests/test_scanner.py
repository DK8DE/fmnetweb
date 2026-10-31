from __future__ import annotations

from fmnetweb.scanner import Scanner


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def make(monitor=(9990, 262), hold=20):
    clock = Clock()
    calls = []
    sc = Scanner(list(monitor), hold, calls.append, clock)
    sc.set_enabled(True)
    return sc, clock, calls


def test_scan_jumps_to_active_monitor_tg():
    sc, _, calls = make()
    sc.on_talker_start(9990, 262)
    assert calls == [9990]
    assert sc.holding_tg == 9990


def test_scan_ignores_non_monitor_tg():
    sc, _, calls = make()
    sc.on_talker_start(1234, 262)
    assert calls == []
    assert sc.holding_tg is None


def test_scan_no_jump_while_current_busy():
    sc, _, calls = make()
    sc.on_talker_start(262, 262)
    sc.on_talker_start(9990, 262)
    assert calls == []
    sc.tick(262)
    assert calls == []


def test_scan_holds_then_resumes():
    sc, clock, calls = make()
    sc.on_talker_start(9990, 262)
    sc.on_talker_stop(9990)
    clock.t = 19
    sc.tick(9990)
    assert sc.holding_tg == 9990
    assert sc.status()["remaining_s"] == 1.0
    clock.t = 21
    sc.tick(9990)
    assert sc.holding_tg is None
    assert sc.status()["remaining_s"] is None
    assert calls == [9990]


def test_no_jump_during_hold():
    sc, clock, calls = make(monitor=(9990, 262, 91))
    sc.on_talker_start(9990, 262)
    sc.on_talker_stop(9990)
    clock.t = 5
    sc.on_talker_start(91, 9990)
    assert calls == [9990]


def test_new_talker_resets_hold():
    sc, clock, calls = make()
    sc.on_talker_start(9990, 262)
    sc.on_talker_stop(9990)
    clock.t = 15
    sc.on_talker_start(9990, 9990)
    assert sc.status()["remaining_s"] is None
    clock.t = 30
    sc.tick(9990)
    assert sc.holding_tg == 9990
    sc.on_talker_stop(9990)
    clock.t = 49
    sc.tick(9990)
    assert sc.holding_tg == 9990
    clock.t = 51
    sc.tick(9990)
    assert sc.holding_tg is None


def test_manual_select_pauses_scan():
    sc, _, calls = make()
    sc.on_talker_start(9990, 262)
    sc.on_manual_select()
    assert sc.enabled is False
    assert sc.holding_tg is None
    sc.on_talker_start(262, 9990)
    assert calls == [9990]


def test_own_tx_pauses_scan():
    sc, _, _ = make()
    sc.on_own_tx()
    assert sc.enabled is False


def test_status_and_setters():
    sc, _, _ = make()
    sc.set_hold(30)
    assert sc.status() == {"enabled": True, "hold_s": 30, "holding_tg": None, "remaining_s": None}


def test_tick_jumps_when_current_becomes_quiet():
    sc, _, calls = make()
    sc.on_talker_start(262, 262)
    sc.on_talker_start(9990, 262)
    sc.on_talker_stop(262)
    sc.tick(262)
    assert calls == [9990]

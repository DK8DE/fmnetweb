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


def test_new_talker_does_not_extend_hold():
    # Haltezeit zählt ab dem Sprung; weiteres QSO auf der TG verlängert sie nicht
    sc, clock, calls = make()
    sc.on_talker_start(9990, 262)
    sc.on_talker_stop(9990, 9990)
    clock.t = 15
    sc.on_talker_start(9990, 9990)
    assert sc.status()["remaining_s"] == 5.0
    sc.on_talker_stop(9990, 9990)
    clock.t = 21
    sc.tick(9990)
    assert sc.holding_tg is None


def test_after_hold_waits_for_end_of_transmission_then_moves_on():
    sc, clock, calls = make(monitor=(9990, 262, 91))
    sc.on_talker_start(9990, 262)
    sc.on_talker_stop(9990, 9990)
    sc.on_talker_start(91, 9990)            # während der Haltezeit: kein Sprung
    sc.on_talker_start(9990, 9990)          # QSO auf 9990 geht weiter
    clock.t = 25
    sc.tick(9990)
    assert calls == [9990]                  # nicht mitten in den Durchgang springen
    sc.on_talker_stop(9990, 9990)           # Durchgang zu Ende: sofort weiter
    assert calls == [9990, 91]
    assert sc.holding_tg == 91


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
    assert sc.status() == {"enabled": True, "hold_s": 30, "net": False, "holding_tg": None,
                           "remaining_s": None}


def test_tick_jumps_when_current_becomes_quiet():
    sc, _, calls = make()
    sc.on_talker_start(262, 262)
    sc.on_talker_start(9990, 262)
    sc.on_talker_stop(262)
    sc.tick(262)
    assert calls == [9990]



def make_net(hold=20):
    clock = Clock()
    calls = []
    sc = Scanner([9990], hold, calls.append, clock, net=True, exclude={26599})
    sc.set_enabled(True)
    return sc, clock, calls


def test_net_mode_jumps_to_newest_active_tg():
    sc, _, calls = make_net()
    sc.set_net_active([91, 1234], 262)
    assert calls == [91] and sc.holding_tg == 91


def test_net_mode_skips_excluded_and_current():
    sc, _, calls = make_net()
    sc.set_net_active([26599, 262], 262)
    assert calls == []


def test_net_mode_no_jump_while_current_busy():
    sc, _, calls = make_net()
    sc.on_talker_start(262, 262)
    sc.set_net_active([91], 262)
    assert calls == []


def test_net_mode_moves_on_after_hold_while_tg_stays_busy_in_list():
    # Sprung mitten in einen Durchgang, Reflektor meldet nichts: nach der Haltezeit weiter
    sc, clock, calls = make_net(hold=10)
    sc.set_net_active([91], 262)
    assert sc.holding_tg == 91 and sc.status()["remaining_s"] == 10
    clock.t = 5
    sc.set_net_active([91, 1234], 91)
    assert calls == [91]
    clock.t = 11
    sc.tick(91)
    assert calls == [91, 1234]


def test_monitor_mode_ignores_net_list():
    sc, _, calls = make()
    sc.set_net_active([1234, 9990], 262)
    assert calls == []
    assert sc.status()["net"] is False


def test_switch_to_net_mode_at_runtime():
    sc, _, calls = make()
    sc.set_net_active([1234], 262)
    sc.set_net(True)
    sc.tick(262)
    assert calls == [1234]

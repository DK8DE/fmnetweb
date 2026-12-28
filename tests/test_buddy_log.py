# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Tests für den Verlauf der Buddys (fmnetweb/buddy_log.py)."""
from __future__ import annotations

import json

from fmnetweb.buddy_log import MAX_ITEMS, SAVE_DELAY_S, BuddyLog


class Clock:
    t = 0.0

    def __call__(self) -> float:
        return self.t


def test_same_talk_is_one_entry_with_latest_time(tmp_path):
    log = BuddyLog(tmp_path / "b.json", Clock())
    assert log.note("DL2QAA", "DL2QAA-L", 91, 1000.0)
    assert not log.note("DL2QAA", "DL2QAA-L", 91, 1000.0)
    assert log.note("DL2QAA", "DL2QAA", 91, 1300.0)
    assert not log.note("DL2QAA", "DL2QAA-L", 91, 1000.0)  # älterer Stand noch einmal gemeldet
    assert log.items("DL2QAA") == [{"tg": 91, "call": "DL2QAA", "ts": 1300.0}]
    log.note("DL2QAA", "DL2QAA", 91, 1901.0)  # mehr als 10 Minuten Pause
    log.note("DL2QAA", "DL2QAA", 262, 1910.0)
    assert [(i["tg"], i["ts"]) for i in log.items("DL2QAA")] == [
        (262, 1910.0), (91, 1901.0), (91, 1300.0)]


def test_keeps_last_ten(tmp_path):
    log = BuddyLog(tmp_path / "b.json", Clock())
    for i in range(MAX_ITEMS + 3):
        log.note("DL2QAA", "DL2QAA", 100 + i, float(i))
    tgs = [i["tg"] for i in log.items("DL2QAA")]
    assert len(tgs) == MAX_ITEMS == 10
    assert tgs[0] == 112 and tgs[-1] == 103


def test_saved_collected_and_loaded(tmp_path):
    clock, path = Clock(), tmp_path / "b.json"
    log = BuddyLog(path, clock)
    log.note("DL2QAA", "DL2QAA", 91, 1.0)
    log.note("DL3QAA", "DL3QAA", 91, 1.0)
    log.tick()
    assert not path.exists()
    clock.t = SAVE_DELAY_S
    log.tick()
    assert BuddyLog(path, clock).items("DL2QAA") == log.items("DL2QAA") != []
    log.keep(["DL3QAA"])
    log.flush()
    again = BuddyLog(path, clock)
    assert again.items("DL2QAA") == [] and again.items("DL3QAA")


def test_broken_file_is_ignored(tmp_path):
    path = tmp_path / "b.json"
    path.write_text("{kaputt", encoding="utf-8")
    assert BuddyLog(path).items("DL2QAA") == []
    path.write_text(json.dumps({"DL2QAA": [{"tg": "x"}, 5, {"tg": 91, "call": "DL2QAA", "ts": 2}],
                                "DL3QAA": "nichts"}), encoding="utf-8")
    log = BuddyLog(path)
    assert [i["tg"] for i in log.items("DL2QAA")] == [91]
    assert log.items("DL3QAA") == []

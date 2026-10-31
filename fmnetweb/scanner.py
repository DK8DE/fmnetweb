# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
from __future__ import annotations

from typing import Callable, Dict, List, Optional


class Scanner:
    """Suchlauf: springt auf aktive Monitor-TGs, haelt danach hold_s Sekunden."""

    def __init__(self, monitor_tgs: List[int], hold_s: int,
                 select: Callable[[int], None], clock: Callable[[], float]):
        self.monitor_tgs = list(monitor_tgs)
        self.hold_s = hold_s
        self._select = select
        self._clock = clock
        self.enabled = False
        self.holding_tg: Optional[int] = None
        self._hold_started: Optional[float] = None
        self._talkers: Dict[int, bool] = {}

    def set_enabled(self, on: bool) -> None:
        self.enabled = bool(on)
        self.holding_tg = None
        self._hold_started = None

    def set_monitor(self, tgs: List[int]) -> None:
        self.monitor_tgs = list(tgs)

    def set_hold(self, s: int) -> None:
        self.hold_s = s

    def _can_jump(self, tg: int, current_tg: Optional[int]) -> bool:
        return (self.enabled and self.holding_tg is None
                and tg in self.monitor_tgs and tg != current_tg
                and not self._talkers.get(current_tg, False)
                and self._talkers.get(tg, False))

    def _jump(self, tg: int) -> None:
        self._select(tg)
        self.holding_tg = tg
        self._hold_started = None

    def on_talker_start(self, tg: int, current_tg: Optional[int]) -> None:
        self._talkers[tg] = True
        if self.holding_tg == tg:
            self._hold_started = None
            return
        if self._can_jump(tg, current_tg):
            self._jump(tg)

    def on_talker_stop(self, tg: int) -> None:
        self._talkers[tg] = False
        if self.holding_tg == tg:
            self._hold_started = self._clock()

    def on_manual_select(self) -> None:
        self.enabled = False
        self.holding_tg = None
        self._hold_started = None

    def on_own_tx(self) -> None:
        self.on_manual_select()

    def tick(self, current_tg: Optional[int]) -> None:
        if self.holding_tg is not None:
            if (self._hold_started is not None
                    and self._clock() - self._hold_started >= self.hold_s):
                self.holding_tg = None
                self._hold_started = None
            return
        if not self.enabled:
            return
        for tg in self.monitor_tgs:
            if self._can_jump(tg, current_tg):
                self._jump(tg)
                return

    def status(self) -> dict:
        remaining = None
        if self.holding_tg is not None and self._hold_started is not None:
            remaining = round(max(0.0, self.hold_s - (self._clock() - self._hold_started)), 1)
        return {"enabled": self.enabled, "hold_s": self.hold_s,
                "holding_tg": self.holding_tg, "remaining_s": remaining}

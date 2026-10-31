# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
from __future__ import annotations

from typing import Callable, Optional

NO_AUDIO_TIMEOUT_S = 1.0


class TxGuard:
    """Ein Sender zugleich, Watchdog (kein Ton) und maximale Sendezeit."""

    def __init__(self, max_tx_s: int, on_stop: Callable[[str], None],
                 clock: Callable[[], float]):
        self.max_tx_s = max_tx_s
        self._on_stop = on_stop
        self._clock = clock
        self.owner: Optional[str] = None
        self._start = 0.0
        self._last_audio = 0.0

    @property
    def active(self) -> bool:
        return self.owner is not None

    @property
    def elapsed_s(self) -> float:
        if self.owner is None:
            return 0.0
        return self._clock() - self._start

    def try_start(self, owner_id: str) -> Optional[str]:
        if self.owner is not None and self.owner != owner_id:
            return "Es sendet bereits ein anderes Gerät"
        if self.owner is None:
            self.owner = owner_id
            self._start = self._last_audio = self._clock()
        return None

    def audio(self, owner_id: str) -> None:
        if self.owner == owner_id:
            self._last_audio = self._clock()

    def _finish(self, reason: str) -> None:
        self.owner = None
        self._on_stop(reason)

    def stop(self, owner_id: str, reason: str = "") -> None:
        if self.owner == owner_id:
            self._finish(reason or "losgelassen")

    def owner_gone(self, owner_id: str) -> None:
        if self.owner == owner_id:
            self._finish("Verbindung getrennt")

    def tick(self) -> None:
        if self.owner is None:
            return
        now = self._clock()
        if now - self._start >= self.max_tx_s:
            self._finish("max. Sendezeit erreicht")
        elif now - self._last_audio > NO_AUDIO_TIMEOUT_S:
            self._finish("kein Ton (1 s)")

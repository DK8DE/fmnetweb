# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Merkt sich je Buddy, wann und auf welcher TG er zuletzt gesprochen hat.

Je Buddy bleiben die letzten 10 Einträge. Mehrere Durchgänge desselben
Gesprächs (gleiche TG, höchstens 10 Minuten Pause) sind ein Eintrag mit der
Uhrzeit des letzten Durchgangs, sonst füllt ein einziges QSO die Liste.
Geschrieben wird gesammelt, das schont die SD-Karte.

Dieselbe Klasse merkt sich je Monitor-TG den letzten Durchgang (Schlüssel ist
dann die TG-Nummer), danach richtet sich die Reihenfolge der Monitor-Liste.
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional

log = logging.getLogger(__name__)

MAX_ITEMS = 10
SAME_TALK_S = 600.0
SAVE_DELAY_S = 60.0


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


class BuddyLog:
    def __init__(self, path: Path, clock: Callable[[], float] = time.monotonic,
                 max_items: int = MAX_ITEMS, save_delay_s: float = SAVE_DELAY_S) -> None:
        self._max = max_items
        self._delay = save_delay_s
        self.path = Path(path)
        self._clock = clock
        self._items: Dict[str, List[Dict[str, Any]]] = {}  # ältester Eintrag zuerst
        self._dirty_since: Optional[float] = None
        self._load()

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        for buddy, rows in data.items():
            if not isinstance(rows, list):
                continue
            good = [{"tg": r["tg"], "call": r["call"], "ts": r["ts"]} for r in rows
                    if isinstance(r, dict) and isinstance(r.get("tg"), int)
                    and not isinstance(r["tg"], bool)
                    and isinstance(r.get("call"), str) and _is_num(r.get("ts"))]
            if good:
                self._items[buddy] = good[-self._max:]

    def note(self, buddy: str, call: str, tg: int, ts: float) -> bool:
        """Durchgang ab ``ts`` (Wanduhr) merken; True, wenn er neu ist."""
        rows = self._items.setdefault(buddy, [])
        if any(r["tg"] == tg and r["ts"] >= ts for r in rows):
            return False  # schon bekannt, die Liste wird öfter mit gleichem Inhalt gemeldet
        if rows and rows[-1]["tg"] == tg and ts - rows[-1]["ts"] <= SAME_TALK_S:
            rows[-1].update(call=call, ts=ts)
        else:
            rows.append({"tg": tg, "call": call, "ts": ts})
            del rows[:-self._max]
        self._touch()
        return True

    def items(self, buddy: str) -> List[Dict[str, Any]]:
        """Einträge eines Buddys, der neueste zuerst."""
        return [dict(r) for r in reversed(self._items.get(buddy, []))]

    def keep(self, buddies: Iterable[str]) -> None:
        """Einträge entfernter Buddys löschen."""
        wanted = set(buddies)
        gone = [b for b in self._items if b not in wanted]
        for b in gone:
            del self._items[b]
        if gone:
            self._touch()

    def _touch(self) -> None:
        if self._dirty_since is None:
            self._dirty_since = self._clock()

    def tick(self) -> None:
        if self._dirty_since is not None and self._clock() - self._dirty_since >= self._delay:
            self.flush()

    def flush(self) -> None:
        if self._dirty_since is None:
            return
        self._dirty_since = None
        tmp = self.path.with_name(self.path.name + ".tmp")
        try:
            tmp.write_text(json.dumps(self._items, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as exc:
            log.warning("Buddy-Verlauf nicht speicherbar: %s", exc)

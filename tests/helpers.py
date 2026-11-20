"""Hilfsfunktionen für asynchrone Tests."""
from __future__ import annotations

import asyncio
from typing import Callable


async def wait_until(pred: Callable[[], bool], timeout: float = 3.0) -> None:
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not pred():
        if loop.time() > end:
            raise AssertionError("Bedingung nicht erfüllt innerhalb %.1f s" % timeout)
        await asyncio.sleep(0.01)

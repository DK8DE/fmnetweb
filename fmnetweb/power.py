# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Herunterfahren und Neustart über den Hilfsdienst anfordern."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Optional

from . import helper_io

DATA_DIR = Path("/var/lib/fmnetweb")
REQUEST_FILE = DATA_DIR / "power-request.json"
STATUS_FILE = helper_io.RUN_DIR / "power-status.json"
ACTIONS = ("poweroff", "reboot")


def validate_power(data: dict) -> Optional[str]:
    action = str(data.get("action") or "")
    if action not in ACTIONS:
        return "Aktion ungültig"
    return None


def write_request(data_dir: Path, payload: dict) -> None:
    helper_io.write_request(Path(data_dir) / REQUEST_FILE.name, payload)


def wait_status(request_id: str, timeout: float) -> dict[str, Any]:
    return helper_io.wait_status(STATUS_FILE, request_id, timeout, "Herunterfahren hat nicht geantwortet")

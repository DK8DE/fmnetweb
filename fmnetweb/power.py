# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Herunterfahren und Neustart über den Hilfsdienst anfordern."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Optional

DATA_DIR = Path("/var/lib/fmnetweb")
REQUEST_FILE = DATA_DIR / "power-request.json"
STATUS_FILE = DATA_DIR / "power-status.json"
ACTIONS = ("poweroff", "reboot")


def validate_power(data: dict) -> Optional[str]:
    action = str(data.get("action") or "")
    if action not in ACTIONS:
        return "Aktion ungültig"
    return None


def read_status() -> dict[str, Any]:
    try:
        data = json.loads(STATUS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_request(data_dir: Path, payload: dict) -> None:
    path = Path(data_dir) / "power-request.json"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.chmod(0o600)
    tmp.replace(path)


def wait_status(request_id: str, timeout: float) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = read_status()
        if status.get("id") == request_id and status.get("state") in ("done", "error"):
            return status
        time.sleep(0.2)
    return {"ok": False, "state": "error", "error": "Herunterfahren hat nicht geantwortet"}

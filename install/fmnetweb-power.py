#!/usr/bin/python3
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Fährt den Linux-PC herunter oder startet ihn neu. Läuft als root."""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from fmnetweb import helper_io  # noqa: E402
from fmnetweb.power import (  # noqa: E402
    REQUEST_FILE,
    STATUS_FILE,
    validate_power,
)


def write_status(data: dict) -> None:
    helper_io.write_status(STATUS_FILE, data)


def fail(request_id: str, message: str) -> None:
    write_status({"id": request_id, "ok": False, "state": "error", "error": message})


def main() -> int:
    data = helper_io.take_request(REQUEST_FILE)
    if data is None:
        fail("", "Anfrage ungültig")
        return 1
    request_id = str(data.get("id") or "")
    error = validate_power(data)
    if error:
        fail(request_id, error)
        return 1
    action = str(data.get("action"))
    message = "Linux-PC startet neu." if action == "reboot" else "Linux-PC wird heruntergefahren."
    # Erst antworten, dann die Aktion auslösen, damit die Seite die Meldung noch sieht.
    write_status({"id": request_id, "ok": True, "state": "done", "message": message})
    time.sleep(2)
    command = "reboot" if action == "reboot" else "poweroff"
    done = subprocess.run(["systemctl", command], capture_output=True, text=True, timeout=20, check=False)
    if done.returncode != 0:
        fail(request_id, (done.stderr or done.stdout or "Aktion fehlgeschlagen").strip())
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

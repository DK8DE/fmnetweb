# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Anforderung und Antwort zwischen Weboberfläche und den root-Hilfsdiensten.

Die Anforderung schreibt der Dienstbenutzer in sein Datenverzeichnis. Der
Hilfsdienst läuft als root: Er folgt dort keinem Link und schreibt dort nichts,
sonst könnte der Dienstbenutzer beliebige Dateien überschreiben lassen. Die
Antwort liegt deshalb im root-eigenen /run/fmnetweb.
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import tempfile
import time
from pathlib import Path
from typing import Any, Optional

RUN_DIR = Path("/run/fmnetweb")
MAX_REQUEST = 65536


def write_request(path: Path, payload: dict) -> None:
    """Weboberfläche: Anforderung atomar ablegen, nur für den Dienst lesbar."""
    raw = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
    fd, tmp = tempfile.mkstemp(prefix="." + path.name, dir=str(path.parent))  # 0600
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
        os.replace(tmp, path)
    except OSError:
        os.unlink(tmp)
        raise


def take_request(path: Path) -> Optional[dict]:
    """Hilfsdienst: Anforderung lesen und immer entfernen. None = ungültig."""
    data: Any = None
    try:
        fd = os.open(str(path), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                     | getattr(os, "O_NONBLOCK", 0))
        with os.fdopen(fd, "rb") as fh:
            if stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
                raw = fh.read(MAX_REQUEST + 1)
                if len(raw) <= MAX_REQUEST:
                    data = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError):
        data = None
    # Bliebe etwas liegen, würde die .path-Unit den Dienst endlos neu starten.
    try:
        os.unlink(path)
    except OSError:
        shutil.rmtree(path, ignore_errors=True)
    return data if isinstance(data, dict) else None


def write_status(path: Path, data: dict) -> None:
    """Hilfsdienst: Antwort atomar ablegen, für alle lesbar."""
    path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + path.name, dir=str(path.parent))
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(data, ensure_ascii=False) + "\n")
    os.chmod(tmp, 0o644)
    os.replace(tmp, path)


def read_status(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def wait_status(path: Path, request_id: str, timeout: float, error: str) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = read_status(path)
        if status.get("id") == request_id and status.get("state") in ("done", "error"):
            return status
        time.sleep(0.2)
    return {"ok": False, "state": "error", "error": error}

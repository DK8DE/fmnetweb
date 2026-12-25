# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""5-Band-EQ für den Sendeton (Node)."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")


def test_tx_eq_cookie_and_bands():
    if not NODE:
        pytest.skip("node nicht installiert")
    script = ROOT / "tests" / "test_tx_eq.js"
    r = subprocess.run([NODE, str(script)], cwd=str(ROOT), capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr or r.stdout
    assert "ok" in r.stdout

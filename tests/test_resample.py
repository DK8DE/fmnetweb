"""FIR-Umrechnung der Sende- und Empfangs-Worklets (Node)."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")


@pytest.mark.skipif(not NODE, reason="Node fehlt")
def test_resample_tone_levels():
    script = ROOT / "tests" / "test_resample.js"
    proc = subprocess.run([NODE, str(script)], cwd=str(ROOT), capture_output=True,
                          text=True, timeout=30)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "ok" in proc.stdout

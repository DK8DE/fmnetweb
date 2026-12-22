from __future__ import annotations

import json
import struct
import subprocess
import time
from pathlib import Path

import pytest

from tests.sstv_js import NODE, STATIC, run_js

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = STATIC / "sstv-bg-decode.js"


def test_background_decoder_writes_png(tmp_path: Path):
    if not NODE:
        pytest.skip("node nicht installiert")
    pcm_b64 = run_js(
        "const pcm = enc('robot36'); out({ b64: Buffer.from(pcm.buffer, pcm.byteOffset, pcm.byteLength).toString('base64') });",
        "modes", "enc", timeout=60,
    )["b64"]
    import base64
    pcm = base64.b64decode(pcm_b64)
    out = tmp_path / "out"
    out.mkdir()
    proc = subprocess.Popen(
        [NODE, str(SCRIPT), str(STATIC), str(out)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    assert proc.stdin is not None
    proc.stdin.write(b"T" + struct.pack("<I", 0))
    step = 640
    for i in range(0, len(pcm), step):
        chunk = pcm[i:i + step]
        proc.stdin.write(b"P" + struct.pack("<I", len(chunk)) + chunk)
    proc.stdin.write(b"E")
    proc.stdin.close()
    line = b""
    deadline = time.time() + 90
    assert proc.stdout is not None
    while time.time() < deadline:
        line = proc.stdout.readline()
        if line:
            break
    proc.kill()
    assert line, proc.stderr.read().decode("utf-8", "replace") if proc.stderr else "kein Bild"
    msg = json.loads(line.decode("utf-8"))
    assert msg["mode"] == "robot36"
    data = Path(msg["file"]).read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    assert msg["width"] == 320 and msg["height"] == 240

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


async def _bg(tmp_path, monkeypatch, script: str):
    import asyncio
    from fmnetweb import sstv_bg
    from fmnetweb.sstv_store import SstvStore
    if not NODE:
        pytest.skip("node nicht installiert")
    js = tmp_path / "dec.js"
    js.write_text(script, encoding="utf-8")
    monkeypatch.setattr(sstv_bg, "DECODE_JS", js)
    bg = sstv_bg.SstvBackground(SstvStore(tmp_path / "img"), tmp_path)
    await bg.start()

    async def until(cond):
        for _ in range(300):
            if cond():
                return True
            await asyncio.sleep(0.02)
        return False
    return sstv_bg, bg, until


async def test_decoder_starts_on_demand_and_stops_when_idle(tmp_path, monkeypatch):
    mod, bg, until = await _bg(tmp_path, monkeypatch, """
const fs=require('fs'),p=require('path');let n=0;
process.stdin.on('data',d=>{n+=d.length;if(d.includes(0x45)){const f=p.join(process.argv[3],'a.png');
fs.writeFileSync(f,'x'+n);console.log(JSON.stringify({file:f,mode:'m'}));}});""")
    try:
        assert bg.available and bg._runner is None          # noch kein Prozess
        bg.reset()
        assert bg._runner is None                           # Zurücksetzen startet keinen
        monkeypatch.setattr(mod, "IDLE_STOP_S", 1.5)
        bg.talker_start(26599, "DL8QQQ")
        bg.feed(b"\0" * 640, 26599, "DL8QQQ")               # vor dem Prozessstart gepuffert
        bg.talker_stop(26599)
        assert await until(lambda: bg.store.list())
        item = bg.store.list()[0]
        assert item["call"] == "DL8QQQ"
        assert (bg.store.dir / item["file"]).read_bytes() == b"x%d" % (5 + 5 + 640 + 1)
        assert await until(lambda: bg._runner is None)
        assert bg.available
    finally:
        await bg.stop()


async def test_crashing_decoder_gives_up(tmp_path, monkeypatch):
    mod, bg, until = await _bg(tmp_path, monkeypatch, "process.exit(3)")
    try:
        for _ in range(mod.MAX_CRASHES):
            bg.feed(b"\0" * 640, 26599, "DL8QQQ")
            assert await until(lambda: bg._runner is None)
        assert not bg.available and bg.status()["state"] == "fehler"
    finally:
        await bg.stop()

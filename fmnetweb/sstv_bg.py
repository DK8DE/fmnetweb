# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""SSTV-Decoder auf dem Linux-PC (eine Reflektor-Anmeldung).

PCM kommt von der Hauptverbindung, sobald die gewählte TG eine SSTV-TG ist.
Fertige Bilder landen im SstvStore – auch ohne offenen Browser.
"""
from __future__ import annotations

import asyncio
import json
import logging
import shutil
import struct
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from .sstv_store import SstvStore

log = logging.getLogger(__name__)

SSTV_TGS = (26599, 265990)
STATIC_DIR = Path(__file__).parent / "static"
DECODE_JS = STATIC_DIR / "sstv-bg-decode.js"


class SstvBackground:
    def __init__(self, store: SstvStore, data_dir: Path,
                 on_image: Optional[Callable[[], None]] = None,
                 tg_getter: Optional[Callable[[], Optional[int]]] = None) -> None:
        self.store = store
        self.data_dir = Path(data_dir)
        self._on_image = on_image
        self._tg_getter = tg_getter or (lambda: None)
        self.state = "aus"
        self.status_text = "Decoder aus"
        self._call = ""
        self._tg: Optional[int] = None
        self._proc: Optional[asyncio.subprocess.Process] = None
        self._reader: Optional[asyncio.Task] = None
        self._out = self.data_dir / "sstv-decode"
        self._lock = asyncio.Lock()
        self._active = False

    def status(self) -> Dict[str, Any]:
        return {"on": self._active, "state": self.state, "text": self.status_text,
                "callsign": ""}

    async def start(self) -> None:
        async with self._lock:
            await self._stop_locked()
            if shutil.which("node") is None and shutil.which("nodejs") is None:
                self.state = "fehler"
                self.status_text = "Node.js fehlt, SSTV-Bilder können nicht dekodiert werden"
                log.warning(self.status_text)
                return
            self._out.mkdir(parents=True, exist_ok=True)
            await self._start_decoder()
            self._active = True
            self.state = "bereit"
            self.status_text = "Decoder bereit"

    async def stop(self) -> None:
        async with self._lock:
            await self._stop_locked()

    async def _stop_locked(self) -> None:
        await self._stop_decoder()
        self._active = False
        self._call = ""
        self._tg = None
        self.state = "aus"
        self.status_text = "Decoder aus"

    async def _start_decoder(self) -> None:
        node = shutil.which("node") or shutil.which("nodejs")
        self._proc = await asyncio.create_subprocess_exec(
            node, str(DECODE_JS), str(STATIC_DIR), str(self._out),
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE)
        self._reader = asyncio.get_running_loop().create_task(self._read_images())

    async def _stop_decoder(self) -> None:
        proc, self._proc = self._proc, None
        task, self._reader = self._reader, None
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        if proc is None:
            return
        if proc.stdin is not None:
            try:
                proc.stdin.close()
            except Exception:
                pass
        try:
            proc.terminate()
            await asyncio.wait_for(proc.wait(), 3)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass

    def _write(self, data: bytes) -> None:
        proc = self._proc
        if not self._active or proc is None or proc.stdin is None or proc.stdin.is_closing():
            return
        try:
            proc.stdin.write(data)
        except Exception:
            log.debug("SSTV-Decoder nimmt keinen Ton an", exc_info=True)

    def feed(self, pcm: bytes, tg: Optional[int], call: str = "") -> None:
        if not self._active or not pcm or tg not in SSTV_TGS:
            return
        if call:
            self._call = call
        self._tg = tg
        self._write(b"P" + struct.pack("<I", len(pcm)) + pcm)

    def talker_start(self, tg: int, call: str = "", elapsed_ms: int = 0) -> None:
        if not self._active or tg not in SSTV_TGS:
            return
        self._call = call or ""
        self._tg = tg
        self._write(b"T" + struct.pack("<I", max(0, int(elapsed_ms))))

    def talker_stop(self, tg: int) -> None:
        if not self._active or tg not in SSTV_TGS:
            return
        if self._tg == tg:
            self._write(b"E")

    def reset(self) -> None:
        if not self._active:
            return
        self._write(b"R")
        self._call = ""
        self._tg = None

    async def _read_images(self) -> None:
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        try:
            while True:
                line = await proc.stdout.readline()
                if not line:
                    return
                try:
                    msg = json.loads(line.decode("utf-8"))
                except ValueError:
                    continue
                self._store_message(msg)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("SSTV-Hintergrundbild konnte nicht gelesen werden")

    def _store_message(self, msg: Dict[str, Any]) -> None:
        path = Path(str(msg.get("file") or ""))
        try:
            if not path.is_file() or path.parent.resolve() != self._out.resolve():
                return
            data = path.read_bytes()
            tg = self._tg or self._tg_getter() or SSTV_TGS[0]
            call = str(msg.get("call") or self._call or "")
            self.store.save(
                data, call=call, mode=str(msg.get("mode") or "sstv"), tg=int(tg),
                partial=bool(msg.get("partial")), sent=False,
                width=int(msg.get("width") or 0), height=int(msg.get("height") or 0),
                ext=str(msg.get("ext") or "png"))
            if self._on_image:
                self._on_image()
        except Exception:
            log.exception("SSTV-Bild konnte nicht gespeichert werden")
        finally:
            try:
                path.unlink()
            except OSError:
                pass

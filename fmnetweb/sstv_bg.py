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


IDLE_STOP_S = 300.0        # Decoder nach dieser Ruhe beenden (gibt Speicher frei)
MAX_BACKLOG = 4_000_000    # rund 2 min Ton; mehr nur, wenn der Decoder hängt
MAX_CRASHES = 3


def find_node() -> Optional[str]:
    return shutil.which("node") or shutil.which("nodejs")


class SstvBackground:
    """Der Node-Prozess startet erst mit dem ersten SSTV-Ton und endet nach Ruhe."""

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
        self._runner: Optional[asyncio.Task] = None
        self._pending = bytearray()
        self._last_data = 0.0
        self._crashes = 0
        self._out = self.data_dir / "sstv-decode"
        self._lock = asyncio.Lock()
        self._active = False

    @property
    def available(self) -> bool:
        return self._active

    def status(self) -> Dict[str, Any]:
        return {"on": self._active, "state": self.state, "text": self.status_text,
                "callsign": ""}

    async def start(self) -> None:
        async with self._lock:
            await self._stop_locked()
            if find_node() is None:
                self.state = "fehler"
                self.status_text = "Node.js fehlt, SSTV-Bilder können nicht dekodiert werden"
                log.warning(self.status_text)
                return
            self._out.mkdir(parents=True, exist_ok=True)
            self._crashes = 0
            self._active = True
            self.state = "bereit"
            self.status_text = "Decoder bereit"

    async def stop(self) -> None:
        async with self._lock:
            await self._stop_locked()

    async def _stop_locked(self) -> None:
        self._active = False
        task, self._runner = self._runner, None
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._pending.clear()
        self._call = ""
        self._tg = None
        self.state = "aus"
        self.status_text = "Decoder aus"

    async def _run(self) -> None:
        """Ein Decoderlauf: starten, Bilder abholen, nach Ruhe oder Absturz enden."""
        proc: Optional[asyncio.subprocess.Process] = None
        helpers = []
        idle = False
        try:
            proc = await asyncio.create_subprocess_exec(
                find_node() or "node", str(DECODE_JS), str(STATIC_DIR), str(self._out),
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE)
            self._proc = proc
            if self._pending:
                proc.stdin.write(bytes(self._pending))
                self._pending.clear()
            loop = asyncio.get_running_loop()
            reader = loop.create_task(self._read_images(proc))
            helpers = [reader, loop.create_task(self._read_errors(proc))]
            while not reader.done():
                rest = self._last_data + IDLE_STOP_S - loop.time()
                if rest <= 0:
                    idle = True
                    break
                await asyncio.wait({reader}, timeout=rest)
        except OSError as exc:
            log.error("SSTV-Decoder startet nicht: %s", exc)
        finally:
            self._proc = None
            for h in helpers:
                h.cancel()
            if proc is not None and proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                await proc.wait()
        self._runner = None
        if idle or not self._active:
            self._crashes = 0
            return
        self._crashes += 1
        log.warning("SSTV-Decoder unerwartet beendet (%d)", self._crashes)
        if self._crashes >= MAX_CRASHES:
            # Aufgeben: offene Browser speichern ihre Bilder dann wieder selbst.
            self._active = False
            self._pending.clear()
            self.state = "fehler"
            self.status_text = "SSTV-Decoder läuft nicht"

    async def _read_errors(self, proc: asyncio.subprocess.Process) -> None:
        while True:
            line = await proc.stderr.readline()
            if not line:
                return
            log.warning("SSTV-Decoder: %s", line.decode("utf-8", "replace").rstrip()[:300])

    def _write(self, data: bytes, start: bool = True) -> None:
        if not self._active:
            return
        loop = asyncio.get_running_loop()
        self._last_data = loop.time()
        proc = self._proc
        if proc is not None and proc.stdin is not None and not proc.stdin.is_closing():
            if proc.stdin.transport.get_write_buffer_size() < MAX_BACKLOG:
                proc.stdin.write(data)
            return
        if self._runner is None:
            if not start:
                return
            self._runner = loop.create_task(self._run())
        if len(self._pending) < MAX_BACKLOG:
            self._pending += data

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
            self._write(b"E", start=False)

    def reset(self) -> None:
        if not self._active:
            return
        self._write(b"R", start=False)
        self._call = ""
        self._tg = None

    async def _read_images(self, proc: asyncio.subprocess.Process) -> None:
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

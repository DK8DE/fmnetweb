# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Rohmitschnitt der SSTV-Empfangs-PCM (16 kHz, mono, 16 Bit) als WAV-Dateien.

Zur späteren Analyse von EasyPal-Problemen aus echtem Empfang. Eine Datei je
Durchgang; alte Dateien werden rotiert. Der Mitschnitt darf den Betrieb nie
stören: bei jedem Dateifehler wird er einmal gemeldet und abgeschaltet.
"""
from __future__ import annotations

import logging
import re
import struct
import time
from pathlib import Path
from typing import BinaryIO, Callable, List, Optional, Tuple

log = logging.getLogger(__name__)

RATE = 16000
HEADER_BYTES = 44
HEADER_EVERY_S = 5.0


def _header(data_bytes: int) -> bytes:
    return (b"RIFF" + struct.pack("<I", 36 + data_bytes) + b"WAVEfmt "
            + struct.pack("<IHHIIHH", 16, 1, 1, RATE, RATE * 2, 2, 16)
            + b"data" + struct.pack("<I", data_bytes))


def _age_key(p: Path) -> Tuple[str, str]:
    # Name: <tg>_<CALL>_<JJJJMMTT-HHMMSS>[-n].wav, älteste zuerst
    return (p.stem.rsplit("_", 1)[-1], p.name)


class SstvCapture:
    def __init__(self, directory: Path, max_files: int = 20,
                 max_bytes: int = 200 * 1024 * 1024,
                 clock: Callable[[], float] = time.time) -> None:
        self.dir = Path(directory)
        self.max_files = max_files
        self.max_bytes = max_bytes
        self._clock = clock
        self._f: Optional[BinaryIO] = None
        self._path: Optional[Path] = None
        self._tg: Optional[int] = None
        self._call = ""
        self._data = 0
        self._hdr_at = 0.0
        self._full_tg: Optional[int] = None  # Datei voll: bis stop() nichts mehr
        self.disabled = False

    # --- öffentlich -----------------------------------------------------
    def audio(self, tg: int, call: str, pcm: bytes) -> None:
        if self.disabled or not pcm:
            return
        try:
            call = re.sub(r"[^A-Za-z0-9-]", "", call or "") or "UNKNOWN"
            if self._f is not None and (self._tg != tg or self._call != call):
                self._close_file()
            if self._full_tg == tg:
                return
            if self._f is None:
                self._open(tg, call)
            if HEADER_BYTES + self._data + len(pcm) > self.max_bytes:
                self._close_file()
                self._full_tg = tg
                return
            self._f.write(pcm)
            self._data += len(pcm)
            now = self._clock()
            if now - self._hdr_at >= HEADER_EVERY_S:
                self._patch_header()
                self._hdr_at = now
        except Exception as exc:  # OSError u. a.: nie den Betrieb stören
            self._fail(exc)

    def stop(self, tg: int) -> None:
        if self._full_tg == tg:
            self._full_tg = None
        if self._f is not None and self._tg == tg:
            self._guard(self._close_file)

    def close(self) -> None:
        self._full_tg = None
        self._guard(self._close_file)

    # --- intern ---------------------------------------------------------
    def _guard(self, fn: Callable[[], None]) -> None:
        if self.disabled:
            return
        try:
            fn()
        except Exception as exc:
            self._fail(exc)

    def _fail(self, exc: BaseException) -> None:
        if not self.disabled:
            log.error("SSTV-Mitschnitt abgeschaltet: %s", exc)
        self.disabled = True
        f, self._f = self._f, None
        if f is not None:
            try:
                f.close()
            except Exception:
                pass

    def _others(self) -> List[Path]:
        cur = self._path
        files = [p for p in self.dir.glob("*.wav") if p != cur]
        files.sort(key=_age_key)
        return files

    def _rotate(self, reserve_file: bool) -> None:
        files = self._others()
        used = HEADER_BYTES + self._data if self._f is not None else 0
        keep_files = self.max_files - (1 if (self._f is not None or reserve_file) else 0)
        sizes = {p: p.stat().st_size for p in files}
        total = used + sum(sizes.values())
        while files and (len(files) > keep_files or total > self.max_bytes):
            p = files.pop(0)
            try:
                p.unlink()
            except FileNotFoundError:
                pass
            total -= sizes[p]

    def _open(self, tg: int, call: str) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        self._rotate(reserve_file=True)
        stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime(self._clock()))
        base = "%d_%s_%s" % (tg, call, stamp)
        path = self.dir / (base + ".wav")
        n = 0
        while path.exists():
            n += 1
            path = self.dir / ("%s-%d.wav" % (base, n))
        self._f = open(path, "wb")
        self._path, self._tg, self._call, self._data = path, tg, call, 0
        self._f.write(_header(0))
        self._f.flush()
        self._hdr_at = self._clock()

    def _patch_header(self) -> None:
        f = self._f
        if f is None:
            return
        f.seek(0)
        f.write(_header(self._data))
        f.seek(0, 2)
        f.flush()

    def _close_file(self) -> None:
        f = self._f
        if f is None:
            return
        try:
            self._patch_header()
        finally:
            self._f = None
            f.close()
        self._tg = None
        self._path = None  # die geschlossene Datei zählt nun wie jede andere
        self._rotate(reserve_file=False)

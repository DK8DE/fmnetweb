# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Gesprächsaufnahmen der aktuellen Talkgroup als MP3-Dateien.

Eine laufende Aufnahme schreibt den Empfangston mit. Die Zahl der
aufbewahrten Dateien steht in der Konfiguration, Vorgabe 20. Vor der
nächsten wird die älteste gelöscht, sobald die Zahl erreicht ist. Der
Mitschnitt darf den Betrieb nie stören: bei einem Dateifehler wird er
abgebrochen und gemeldet.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import struct
import subprocess
import time
from pathlib import Path
from typing import Any, BinaryIO, Callable, Dict, List, Optional

log = logging.getLogger(__name__)

RATE = 16000
HEADER_BYTES = 44
MAX_FILES = 20
MAX_S = 600
MP3_KBPS = 32
NAME_RE = re.compile(r"^[A-Za-z0-9._-]+\.(wav|mp3)$")


def _header(data_bytes: int) -> bytes:
    return (b"RIFF" + struct.pack("<I", 36 + data_bytes) + b"WAVEfmt "
            + struct.pack("<IHHIIHH", 16, 1, 1, RATE, RATE * 2, 2, 16)
            + b"data" + struct.pack("<I", data_bytes))


def safe_call(call: str) -> str:
    return re.sub(r"[^A-Za-z0-9-]", "", call or "")


def safe_name(name: str) -> bool:
    return bool(name) and NAME_RE.fullmatch(name) is not None and ".." not in name


class Recordings:
    def __init__(self, directory: Path, max_files: int = MAX_FILES,
                 max_s: float = MAX_S,
                 clock: Callable[[], float] = time.time) -> None:
        self.dir = Path(directory)
        self.max_files = max_files
        self.max_s = max_s
        self._clock = clock
        self._f: Optional[BinaryIO] = None
        self._path: Optional[Path] = None
        self._tg: Optional[int] = None
        self._call = ""
        self._data = 0
        self._started = 0.0
        self.disabled = False

    @property
    def active(self) -> bool:
        return self._f is not None

    @property
    def tg(self) -> Optional[int]:
        return self._tg

    def status(self) -> Dict[str, Any]:
        if not self.active:
            return {"on": False}
        return {"on": True, "tg": self._tg, "call": self._call,
                "elapsed_s": round(max(0.0, self._clock() - self._started), 1)}

    def start(self, tg: int) -> Optional[str]:
        if self.disabled:
            return "Aufnahme ist abgeschaltet"
        if self.active:
            return "Aufnahme läuft schon"
        if not isinstance(tg, int) or tg <= 0:
            return "Keine Talkgroup gewählt"
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            self._rotate()
            self._started = self._clock()
            stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(self._started))
            path = self._unique(self._base("", tg, stamp))
            self._f = open(path, "wb")
            self._path, self._tg, self._call, self._data = path, tg, "", 0
            self._f.write(_header(0))
            self._f.flush()
        except Exception as exc:
            self._fail(exc)
            return "Aufnahme konnte nicht gestartet werden"
        return None

    def audio(self, tg: int, call: str, pcm: bytes) -> None:
        if not self.active or self.disabled:
            return
        if self._tg != tg:
            return
        try:
            call = safe_call(call)
            if call and not self._call:
                self._rename(call)
            if not pcm:
                return
            if self._clock() - self._started >= self.max_s:
                self.stop()
                return
            assert self._f is not None
            self._f.write(pcm)
            self._data += len(pcm)
        except Exception as exc:
            self._fail(exc)

    def due(self) -> bool:
        return self.active and self._clock() - self._started >= self.max_s

    def stop(self) -> Optional[Path]:
        """Schließt die Aufnahme. Leere Dateien werden verworfen."""
        path = self._path
        data = self._data
        try:
            self._close_file()
        except Exception as exc:
            self._fail(exc)
            return None
        if path is None:
            return None
        if data <= 0:
            try:
                path.unlink()
            except FileNotFoundError:
                pass
            return None
        return path

    def list(self) -> List[Dict[str, Any]]:
        items = []
        if not self.dir.is_dir():
            return items
        files = []
        for p in self._audio_files():
            if self._path is not None and p == self._path:
                continue
            try:
                files.append((p.stat().st_mtime, p))
            except FileNotFoundError:
                pass
        files.sort(key=lambda it: (it[0], it[1].name), reverse=True)
        for mtime, path in files:
            items.append(self._info(path, mtime))
        return items

    def set_max_files(self, max_files: int) -> None:
        self.max_files = max(1, int(max_files))
        self.trim()

    def trim(self) -> None:
        """Löscht die ältesten fertigen Dateien, bis höchstens max_files bleiben."""
        files = self._finished()
        while len(files) > self.max_files:
            _mtime, _name, path = files.pop(0)
            try:
                path.unlink()
            except FileNotFoundError:
                pass

    def delete(self, name: str) -> bool:
        path = self.path_of(name)
        if path is None:
            return False
        try:
            path.unlink()
        except FileNotFoundError:
            return False
        return True

    def _audio_files(self) -> List[Path]:
        if not self.dir.is_dir():
            return []
        return [p for p in self.dir.iterdir() if p.is_file() and p.suffix in (".wav", ".mp3")]

    def path_of(self, name: str) -> Optional[Path]:
        if not safe_name(name):
            return None
        path = (self.dir / name).resolve()
        try:
            path.relative_to(self.dir.resolve())
        except ValueError:
            return None
        if not path.is_file():
            return None
        if self._path is not None and path == self._path.resolve():
            return None
        return path

    def pcm(self, name: str) -> Optional[bytes]:
        path = self.path_of(name)
        if path is None:
            return None
        if path.suffix == ".mp3":
            return _mp3_pcm(path)
        data = path.read_bytes()
        if len(data) < HEADER_BYTES or data[:4] != b"RIFF":
            return None
        return data[HEADER_BYTES:]

    def compress(self, path: Path) -> Path:
        """Wandelt eine fertige WAV-Aufnahme in MP3. Ohne Encoder bleibt die WAV."""
        path = Path(path)
        if path.suffix != ".wav" or not path.is_file():
            return path
        lame = shutil.which("lame")
        if not lame:
            return path
        part = path.with_suffix(".mp3.part")
        dest = path.with_suffix(".mp3")
        try:
            subprocess.run(
                [lame, "--quiet", "-m", "m", "-b", str(MP3_KBPS), "--cbr",
                 str(path), str(part)],
                check=True, timeout=120, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            os.replace(part, dest)
            path.unlink()
            return dest
        except Exception as exc:
            log.error("MP3 konnte nicht erzeugt werden: %s", exc)
            for leftover in (part, dest):
                try:
                    leftover.unlink()
                except FileNotFoundError:
                    pass
            return path

    def compress_old(self) -> None:
        if not self.dir.is_dir():
            return
        for path in list(self.dir.glob("*.wav")):
            if self._path is not None and path == self._path:
                continue
            self.compress(path)

    def _info(self, path: Path, mtime: float) -> Dict[str, Any]:
        call, tg, stamp = _parse_name(path.name)
        return {"name": path.name, "call": call, "tg": tg, "stamp": stamp,
                "duration_s": _duration(path), "mtime": mtime}

    def _base(self, call: str, tg: int, stamp: str) -> str:
        if call:
            return "%s_%d_%s" % (call, tg, stamp)
        return "%d_%s" % (tg, stamp)

    def _unique(self, base: str) -> Path:
        path = self.dir / (base + ".wav")
        n = 0
        while path.exists():
            n += 1
            path = self.dir / ("%s-%d.wav" % (base, n))
        return path

    def _finished(self) -> List[tuple]:
        files = []
        if not self.dir.is_dir():
            return files
        for p in self._audio_files():
            if self._path is not None and p == self._path:
                continue
            try:
                files.append((p.stat().st_mtime, p.name, p))
            except FileNotFoundError:
                pass
        files.sort()
        return files

    def _rotate(self) -> None:
        files = self._finished()
        while len(files) >= self.max_files:
            _mtime, _name, path = files.pop(0)
            try:
                path.unlink()
            except FileNotFoundError:
                pass

    def _rename(self, call: str) -> None:
        old = self._path
        if self._f is None or old is None or self._tg is None:
            return
        self._patch_header()
        self._f.close()
        self._f = None
        stamp = _stamp_of(old.name)
        path = self._unique(self._base(call, self._tg, stamp))
        os.replace(old, path)
        self._f = open(path, "r+b")
        self._f.seek(0, 2)
        self._path, self._call = path, call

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
            self._path = None
            self._tg = None
            self._call = ""
            self._data = 0
            return
        try:
            self._patch_header()
        finally:
            self._f = None
            f.close()
        self._tg = None
        self._path = None
        self._call = ""
        self._data = 0

    def _fail(self, exc: BaseException) -> None:
        log.error("Aufnahme abgebrochen: %s", exc)
        self.disabled = True
        f, self._f = self._f, None
        path = self._path
        self._path = None
        self._tg = None
        if f is not None:
            try:
                f.close()
            except Exception:
                pass
        if path is not None:
            try:
                path.unlink()
            except FileNotFoundError:
                pass


def _duration(path: Path) -> float:
    if path.suffix == ".wav":
        pcm = max(0, path.stat().st_size - HEADER_BYTES)
        return round(pcm / (RATE * 2), 1)
    probe = shutil.which("ffprobe")
    if probe:
        try:
            out = subprocess.check_output(
                [probe, "-v", "error", "-show_entries", "format=duration",
                 "-of", "csv=p=0", str(path)],
                timeout=10, stderr=subprocess.DEVNULL)
            return round(float(out.decode().strip()), 1)
        except Exception:
            pass
    return round(path.stat().st_size * 8 / (MP3_KBPS * 1000), 1)


def _mp3_pcm(path: Path) -> Optional[bytes]:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return None
    try:
        return subprocess.check_output(
            [ffmpeg, "-v", "error", "-i", str(path), "-f", "s16le",
             "-ac", "1", "-ar", str(RATE), "-"],
            timeout=60, stderr=subprocess.DEVNULL)
    except Exception as exc:
        log.error("MP3 konnte nicht gelesen werden: %s", exc)
        return None


def _stamp_of(name: str) -> str:
    stem = _stem(name)
    # Zähler -n am Ende abtrennen, die Zeit selbst enthält einen Bindestrich.
    m = re.search(r"(\d{8}-\d{6})(?:-\d+)?$", stem)
    return m.group(1) if m else time.strftime("%Y%m%d-%H%M%S")


def _stem(name: str) -> str:
    for ext in (".wav", ".mp3"):
        if name.endswith(ext):
            return name[:-len(ext)]
    return name


def _parse_name(name: str) -> tuple:
    stem = _stem(name)
    m = re.fullmatch(r"(?:([A-Za-z0-9-]+)_)?(\d+)_(\d{8}-\d{6})(?:-\d+)?", stem)
    if not m:
        return "", 0, ""
    call = m.group(1) or ""
    # Ohne Rufzeichen beginnt der Name mit der TG. Ein Rufzeichen ist nie nur Ziffern? Doch möglich.
    # Unser Schema: mit Rufzeichen CALL_TG_STAMP, ohne TG_STAMP.
    if call and call.isdigit():
        return "", int(call), m.group(3)
    return call, int(m.group(2)), m.group(3)

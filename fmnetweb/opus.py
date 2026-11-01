# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Opus-Kodierung/-Dekodierung über libopus (ctypes)."""
from __future__ import annotations

import ctypes
import ctypes.util
from typing import Optional

OPUS_APPLICATION_VOIP = 2048
OPUS_APPLICATION_AUDIO = 2049
OPUS_SET_BITRATE_REQUEST = 4002
OPUS_SET_COMPLEXITY_REQUEST = 4010
OPUS_RESET_STATE = 4028

BITRATE = 20000
SSTV_BITRATE = 48000  # SSTV: reine Töne, Musikmodus (Messung: sstv-quality.md)
COMPLEXITY = 5
MAX_PACKET = 4000
MAX_FRAME_MS = 120


class OpusUnavailable(Exception):
    """libopus ist nicht installiert."""


class OpusError(Exception):
    """Fehler aus libopus."""


_lib: Optional[ctypes.CDLL] = None


def _load() -> ctypes.CDLL:
    global _lib
    if _lib is not None:
        return _lib
    names = []
    found = ctypes.util.find_library("opus")
    if found:
        names.append(found)
    names += ["libopus.so.0", "libopus.so", "libopus.0.dylib", "opus.dll", "libopus-0.dll"]
    lib = None
    for name in names:
        try:
            lib = ctypes.CDLL(name)
            break
        except OSError:
            continue
    if lib is None:
        raise OpusUnavailable("libopus fehlt")
    vp = ctypes.c_void_p
    ip = ctypes.POINTER(ctypes.c_int)
    lib.opus_encoder_create.argtypes = [ctypes.c_int32, ctypes.c_int, ctypes.c_int, ip]
    lib.opus_encoder_create.restype = vp
    lib.opus_encode.argtypes = [vp, ctypes.POINTER(ctypes.c_int16), ctypes.c_int,
                                ctypes.c_char_p, ctypes.c_int32]
    lib.opus_encode.restype = ctypes.c_int32
    lib.opus_encoder_ctl.restype = ctypes.c_int  # variadisch: keine argtypes
    lib.opus_encoder_destroy.argtypes = [vp]
    lib.opus_encoder_destroy.restype = None
    lib.opus_decoder_create.argtypes = [ctypes.c_int32, ctypes.c_int, ip]
    lib.opus_decoder_create.restype = vp
    lib.opus_decode.argtypes = [vp, ctypes.c_char_p, ctypes.c_int32,
                                ctypes.POINTER(ctypes.c_int16), ctypes.c_int, ctypes.c_int]
    lib.opus_decode.restype = ctypes.c_int
    lib.opus_decoder_ctl.restype = ctypes.c_int
    lib.opus_decoder_destroy.argtypes = [vp]
    lib.opus_decoder_destroy.restype = None
    _lib = lib
    return lib


def _check(code: int, what: str) -> int:
    if code < 0:
        raise OpusError("%s fehlgeschlagen (Opus-Fehler %d)" % (what, code))
    return code


class OpusEncoder:
    """Kodiert PCM Int16LE (z. B. 20 ms = 320 Samples = 640 Bytes bei 16 kHz)."""

    def __init__(self, rate: int = 16000, channels: int = 1,
                 application: int = OPUS_APPLICATION_VOIP, bitrate: int = BITRATE) -> None:
        self._lib = _load()
        self.rate = rate
        self.channels = channels
        err = ctypes.c_int(0)
        self._st = self._lib.opus_encoder_create(rate, channels, application,
                                                 ctypes.byref(err))
        if not self._st or err.value != 0:
            self._st = None
            raise OpusError("Opus-Encoder konnte nicht erzeugt werden (%d)" % err.value)
        _check(self._lib.opus_encoder_ctl(ctypes.c_void_p(self._st),
                                          ctypes.c_int(OPUS_SET_BITRATE_REQUEST),
                                          ctypes.c_int32(bitrate)), "Bitrate setzen")
        _check(self._lib.opus_encoder_ctl(ctypes.c_void_p(self._st),
                                          ctypes.c_int(OPUS_SET_COMPLEXITY_REQUEST),
                                          ctypes.c_int32(COMPLEXITY)), "Komplexität setzen")
        self._out = ctypes.create_string_buffer(MAX_PACKET)

    def reset(self) -> None:
        self._lib.opus_encoder_ctl(ctypes.c_void_p(self._st), ctypes.c_int(OPUS_RESET_STATE))

    def encode(self, pcm: bytes) -> bytes:
        step = 2 * self.channels
        if not pcm or len(pcm) % step:
            raise ValueError("PCM-Länge passt nicht zu Int16 × %d Kanäle" % self.channels)
        n = len(pcm) // step
        buf = (ctypes.c_int16 * (n * self.channels)).from_buffer_copy(pcm)
        size = _check(self._lib.opus_encode(self._st, buf, n, self._out, MAX_PACKET),
                      "Opus-Kodierung")
        return self._out.raw[:size]

    def __del__(self) -> None:
        st = getattr(self, "_st", None)
        if st:
            self._lib.opus_encoder_destroy(st)
            self._st = None


class OpusDecoder:
    """Dekodiert Opus-Pakete zu PCM Int16LE mono."""

    def __init__(self, rate: int = 16000) -> None:
        self._lib = _load()
        self.rate = rate
        err = ctypes.c_int(0)
        self._st = self._lib.opus_decoder_create(rate, 1, ctypes.byref(err))
        if not self._st or err.value != 0:
            self._st = None
            raise OpusError("Opus-Decoder konnte nicht erzeugt werden (%d)" % err.value)
        self._max = rate * MAX_FRAME_MS // 1000
        self._pcm = (ctypes.c_int16 * self._max)()

    def decode(self, packet: bytes) -> bytes:
        if not packet:
            return b""
        n = _check(self._lib.opus_decode(self._st, packet, len(packet), self._pcm,
                                         self._max, 0), "Opus-Dekodierung")
        return ctypes.string_at(self._pcm, n * 2)

    def decode_lost(self, samples: int = 320) -> bytes:
        """Verlustverdeckung (PLC) für einen fehlenden Rahmen."""
        samples = max(1, min(samples, self._max))
        n = _check(self._lib.opus_decode(self._st, None, 0, self._pcm, samples, 0),
                   "Opus-Verlustverdeckung")
        return ctypes.string_at(self._pcm, n * 2)

    def reset(self) -> None:
        self._lib.opus_decoder_ctl(ctypes.c_void_p(self._st), ctypes.c_int(OPUS_RESET_STATE))

    def __del__(self) -> None:
        st = getattr(self, "_st", None)
        if st:
            self._lib.opus_decoder_destroy(st)
            self._st = None

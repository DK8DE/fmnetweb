"""Live-Test gegen einen SvxReflector: Login, Test-TG (Standard 9990), 3 s Sinus senden,
Echo aufnehmen.

Aufruf: python tools/livetest.py tests/live.local.json [--seconds 30] [--out echo.wav]
                                [--host H] [--port P] [--tg 9998]
"""
from __future__ import annotations

import argparse
import asyncio
import dataclasses
import math
import struct
import sys
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fmnetweb import config as C  # noqa: E402
from fmnetweb.reflector import ReflectorClient  # noqa: E402

RATE = 16000
FRAME_SAMPLES = 320  # 20 ms
FRAMES = 150  # 3 s
TEST_TG = 9990
LOGIN_TIMEOUT_S = 20.0


def sine_frames(n: int = FRAMES, freq: float = 1000.0, dbfs: float = -12.0) -> List[bytes]:
    amp = 32767 * 10 ** (dbfs / 20.0)
    out = []
    for i in range(n):
        base = i * FRAME_SAMPLES
        out.append(struct.pack("<%dh" % FRAME_SAMPLES, *(
            int(round(amp * math.sin(2 * math.pi * freq * (base + k) / RATE)))
            for k in range(FRAME_SAMPLES))))
    return out


def _fmt_s(x: float) -> str:
    return ("%.1f" % x).replace(".", ",")


def write_wav(path: Path, pcm: bytes) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)


async def run(args: argparse.Namespace) -> int:
    cfg = C.load(Path(args.config))
    cfg = dataclasses.replace(cfg, default_tg=args.tg, monitor_tgs=[args.tg])
    if args.host:
        cfg = dataclasses.replace(cfg, servers=[args.host])
    if args.port:
        cfg = dataclasses.replace(cfg, port=args.port)
    if not cfg.callsign or not cfg.auth_key:
        print("FEHLER: Rufzeichen oder Auth-Key fehlen in %s" % args.config)
        return 1

    loop = asyncio.get_running_loop()
    own = cfg.callsign.upper()
    connected = asyncio.Event()
    echo_done = asyncio.Event()
    state: Dict[str, Any] = {"tx_done": False, "talker_seen": False}
    pcm_chunks: List[bytes] = []

    def on_event(name: str, data: Dict[str, Any]) -> None:
        if name == "audio":
            if state["tx_done"]:
                pcm_chunks.append(data["pcm"])
            return
        print("Ereignis: %s %s" % (name, data))
        if name == "state" and data["state"] == "verbunden":
            connected.set()
        elif name == "talker_start" and data["tg"] == args.tg \
                and data["callsign"].upper() != own:
            state["talker_seen"] = True
        elif name == "talker_stop" and data["tg"] == args.tg \
                and data["callsign"].upper() != own and pcm_chunks:
            echo_done.set()

    client = ReflectorClient(cfg, on_event)
    result = "FEHLER: unbekannt"
    code = 1
    try:
        await client.start()
        try:
            await asyncio.wait_for(connected.wait(), LOGIN_TIMEOUT_S)
        except asyncio.TimeoutError:
            print("FEHLER: Login nicht erfolgreich (%s)" % client.status_text)
            return 1
        if not client.opus_available:
            print("FEHLER: libopus fehlt")
            return 1
        deadline = loop.time() + args.seconds

        # Echtzeit-Takt: ein Frame alle 20 ms, driftkorrigiert (monotone Uhr der Schleife)
        t0 = loop.time()
        for i, frame in enumerate(sine_frames()):
            delay = t0 + i * 0.02 - loop.time()
            if delay > 0:
                await asyncio.sleep(delay)
            client.send_audio(frame)
        client.end_tx()
        state["tx_done"] = True
        print("Gesendet: %d Frames, warte auf Echo" % FRAMES)

        try:
            await asyncio.wait_for(echo_done.wait(), max(0.0, deadline - loop.time()))
        except asyncio.TimeoutError:
            pass
        await asyncio.sleep(0.1)

        pcm = b"".join(pcm_chunks)
        write_wav(Path(args.out), pcm)
        secs = len(pcm) / 2.0 / RATE
        if pcm:
            result = "OK: Login, TG %d, Echo empfangen (%s s)" % (args.tg, _fmt_s(secs))
            code = 0
        elif state["talker_seen"]:
            result = "FEHLER: Sprecher auf TG %d, aber kein Audio empfangen" % args.tg
        else:
            result = "FEHLER: Kein Echo empfangen (Login ok, TG %d)" % args.tg
    finally:
        await client.stop()
    print(result)
    return code


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="Live-Test SvxReflector")
    ap.add_argument("config", help="Config-JSON (Rufzeichen, Auth-Key)")
    ap.add_argument("--seconds", type=float, default=30.0, help="Gesamtzeit (Standard 30)")
    ap.add_argument("--out", default="echo.wav", help="Ausgabedatei (Standard echo.wav)")
    ap.add_argument("--host", help="Server überschreiben (Test)")
    ap.add_argument("--port", type=int, help="Port überschreiben (Test)")
    ap.add_argument("--tg", type=int, default=TEST_TG, help="Test-TG (Standard 9990)")
    return ap.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    return asyncio.run(run(parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())

# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""APRS-Positionsmeldung über APRS-IS (TCP, unkomprimiertes Positionspaket)."""
from __future__ import annotations

import asyncio
import logging
import time
import unicodedata
from typing import Any, Awaitable, Callable, Dict, Optional, Tuple

from . import __version__
from . import config as C

log = logging.getLogger(__name__)

FIRST_DELAY_S = 30
RETRY_S = 300  # nach Fehler; nie unter 60 s
MIN_GAP_S = 60  # Mindestabstand bei sofortigen Meldungen (trigger)
MIN_INTERVAL_MIN = 10
MAX_INTERVAL_MIN = 120
DEFAULT_INTERVAL_MIN = 30
CONNECT_TIMEOUT_S = 10
LOGRESP_TIMEOUT_S = 10
IO_TIMEOUT_S = 10
TOCALL = "APZFMN"  # APZxxx: experimenteller Bereich, ohne Registrierung erlaubt

_FOLD = {"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss",
         "–": "-", "—": "-", "‘": "'", "’": "'", "‚": "'", "“": '"', "”": '"',
         "„": '"', "€": "EUR"}


def aprs_passcode(callsign: str) -> int:
    """Standard-APRS-IS-Passcode für das Grundrufzeichen (ohne SSID)."""
    call = callsign.strip().upper().split("-")[0]
    h = 0x73E2
    for i in range(0, len(call), 2):
        h ^= ord(call[i]) << 8
        if i + 1 < len(call):
            h ^= ord(call[i + 1])
    return h & 0x7FFF


def _fmt(value: float, deg_digits: int, pos: str, neg: str) -> str:
    hemi = pos if value >= 0 else neg
    hundredths = int(round(abs(value) * 6000))  # Hundertstel-Minuten
    deg, rest = divmod(hundredths, 6000)
    return "%0*d%02d.%02d%s" % (deg_digits, deg, rest // 100, rest % 100, hemi)


def format_lat(lat: float) -> str:
    return _fmt(lat, 2, "N", "S")


def format_lon(lon: float) -> str:
    return _fmt(lon, 3, "E", "W")


def ascii_text(text: str) -> str:
    """Nur druckbares ASCII: Umlaute ersetzen, Akzente entfernen, Rest weglassen."""
    out = "".join(_FOLD.get(ch, ch) for ch in text)
    out = unicodedata.normalize("NFKD", out)
    return "".join(ch for ch in out if 0x20 <= ord(ch) <= 0x7E)


def interval_s(cfg: C.Config) -> int:
    """Meldeintervall in Sekunden – auch bei beschädigter Datei immer 10–120 min."""
    raw = cfg.aprs_interval_min
    if isinstance(raw, float) and raw != raw:  # NaN
        n = DEFAULT_INTERVAL_MIN
    elif isinstance(raw, float) and raw in (float("inf"), float("-inf")):
        n = MAX_INTERVAL_MIN if raw > 0 else MIN_INTERVAL_MIN
    else:
        try:
            n = int(raw)
        except (TypeError, ValueError, OverflowError):
            n = DEFAULT_INTERVAL_MIN
    return min(MAX_INTERVAL_MIN, max(MIN_INTERVAL_MIN, n)) * 60


def checked_callsign(cfg: C.Config) -> str:
    """APRS-Rufzeichen; ValueError, wenn es nicht dem gültigen Format entspricht."""
    try:
        call = C.aprs_callsign(cfg)
    except (AttributeError, TypeError):
        call = ""
    if not isinstance(call, str) or not C.APRS_CALL_RE.match(call):
        raise ValueError("Ungültiges APRS-Rufzeichen in der Konfiguration – keine Meldung.")
    return call


def checked_symbol(cfg: C.Config) -> str:
    sym = cfg.aprs_symbol
    if (not isinstance(sym, str) or len(sym) != 2
            or not C.APRS_SYMBOL_TABLE.match(sym[0]) or not 0x21 <= ord(sym[1]) <= 0x7E):
        raise ValueError("Ungültiges APRS-Symbol in der Konfiguration – keine Meldung.")
    return sym


def build_packet(cfg: C.Config, tg: Optional[int]) -> str:
    """Positionspaket; ValueError (deutsch) bei ungültigen Werten (Datei nicht geprüft)."""
    call = checked_callsign(cfg)
    symbol = checked_symbol(cfg)
    pos = C.position(cfg)
    if pos is None:
        raise ValueError("Keine Position eingestellt – keine Meldung.")
    # nur 0x20–0x7E: kein CR/LF. Gekürzt wird nur der Kommentar, nie die TG-Nummer.
    comment = ascii_text(str(cfg.aprs_comment or "")).strip()
    if tg:
        suffix = "TG %d" % tg
        room = C.APRS_COMMENT_MAX - len(suffix) - 1
        comment = comment[:max(0, room)].rstrip()
        comment = (comment + " " + suffix) if comment else suffix
    else:
        comment = comment[:C.APRS_COMMENT_MAX]
    return "%s>%s,TCPIP*:!%s%s%s%s%s\r\n" % (
        call, TOCALL, format_lat(pos[0]), symbol[0], format_lon(pos[1]), symbol[1],
        comment)


def _split_server(server: str) -> Tuple[str, int]:
    host, _, port = server.strip().rpartition(":")
    return host.strip("[]"), int(port)


class AprsBeacon:
    """Sendet die Station regelmäßig als APRS-Position an APRS-IS."""

    def __init__(self, cfg_getter: Callable[[], C.Config],
                 status_getter: Optional[Callable[[], Dict[str, Any]]] = None, *,
                 connect: Callable[..., Awaitable[Any]] = asyncio.open_connection,
                 clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep) -> None:
        self._cfg = cfg_getter
        self._status = status_getter
        self._connect = connect
        self._clock = clock
        self._sleep = sleep
        self.last_ok_ts: Optional[float] = None
        self.last_error = ""
        self._last_send: Optional[float] = None
        self._task: Optional[asyncio.Task] = None
        self._event: Optional[asyncio.Event] = None

    # --- öffentliche API ------------------------------------------------
    async def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        self._event = asyncio.Event()
        self._task = asyncio.get_running_loop().create_task(self._run())

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    def trigger(self) -> None:
        """Einstellungen neu bewerten und (falls aktiv) sofort melden."""
        if self._event is not None:
            self._event.set()

    def status(self) -> Dict[str, Any]:
        return {"enabled": C.aprs_active(self._cfg()),
                "last_ok_ts": self.last_ok_ts, "last_error": self.last_error}

    async def send_once(self) -> bool:
        """Eine Meldung senden; Fehler werden protokolliert, nie geworfen."""
        cfg = self._cfg()
        if not C.aprs_active(cfg):
            return False  # inzwischen abgeschaltet: nichts senden
        self._last_send = self._clock()
        writer = None
        try:
            tg = None
            if self._status is not None:
                st = self._status() or {}
                t = st.get("tg")
                if isinstance(t, int) and not isinstance(t, bool) and t > 0:
                    tg = t
            packet = build_packet(cfg, tg)
            call = checked_callsign(cfg)
            host, port = _split_server(cfg.aprs_server)
            reader, writer = await asyncio.wait_for(
                self._connect(host, port), CONNECT_TIMEOUT_S)
            login = "user %s pass %d vers FMNetWeb %s\r\n" % (
                call, aprs_passcode(call), __version__)
            writer.write(login.encode("ascii"))
            await asyncio.wait_for(writer.drain(), IO_TIMEOUT_S)
            await asyncio.wait_for(self._await_logresp(reader), LOGRESP_TIMEOUT_S)
            writer.write(packet.encode("ascii"))
            await asyncio.wait_for(writer.drain(), IO_TIMEOUT_S)
        except asyncio.CancelledError:
            raise
        except asyncio.TimeoutError:
            self._fail("Zeitüberschreitung bei %s" % cfg.aprs_server)
            return False
        except Exception as exc:  # noqa: BLE001 – Bake darf nie abstürzen
            self._fail(str(exc) or exc.__class__.__name__)
            return False
        finally:
            if writer is not None:
                writer.close()
                try:
                    await asyncio.wait_for(writer.wait_closed(), 2)
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001
                    pass
        self.last_ok_ts = self._clock()
        self.last_error = ""
        log.info("APRS-Position gesendet: %s", packet.strip())
        return True

    # --- intern -----------------------------------------------------------
    def _fail(self, text: str) -> None:
        self.last_error = text
        log.warning("APRS-Meldung fehlgeschlagen: %s", text)

    @staticmethod
    async def _await_logresp(reader: asyncio.StreamReader) -> None:
        while True:
            line = await reader.readline()
            if not line:
                raise ConnectionError("APRS-Server hat die Verbindung getrennt")
            text = line.decode("latin-1").strip()
            if text.startswith("# logresp"):
                if " unverified" in text:
                    raise ConnectionError("Anmeldung nicht bestätigt (Passcode?)")
                return

    async def _wait(self, delay: float) -> bool:
        """Wartet delay Sekunden oder bis trigger(); True = ausgelöst."""
        ev = self._event
        assert ev is not None
        if ev.is_set():
            ev.clear()
            return True
        sleeper = asyncio.ensure_future(self._sleep(delay))
        waiter = asyncio.ensure_future(ev.wait())
        try:
            await asyncio.wait({sleeper, waiter}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for f in (sleeper, waiter):
                if not f.done():
                    f.cancel()
            await asyncio.gather(sleeper, waiter, return_exceptions=True)
        fired = ev.is_set()
        ev.clear()
        return fired

    async def _run(self) -> None:
        ev = self._event
        assert ev is not None
        delay: Optional[float] = FIRST_DELAY_S
        while True:
            try:
                if not C.aprs_active(self._cfg()):
                    await ev.wait()
                    ev.clear()
                    delay = FIRST_DELAY_S  # nach Aktivierung erste Meldung in 30 s
                    continue
                triggered = await self._wait(delay)
                if not C.aprs_active(self._cfg()):
                    continue
                if triggered and self._last_send is not None:
                    gap = MIN_GAP_S - (self._clock() - self._last_send)
                    if gap > 0:
                        await self._sleep(gap)
                        ev.clear()
                        if not C.aprs_active(self._cfg()):
                            continue  # während der Pause abgeschaltet
                ok = await self.send_once()
                delay = interval_s(self._cfg()) if ok else max(60, RETRY_S)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                log.exception("Fehler in der APRS-Bake")
                delay = max(60, RETRY_S)

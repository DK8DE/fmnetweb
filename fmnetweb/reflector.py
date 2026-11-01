# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Client für den SvxLink-Reflektor (Protokoll V2) über TCP und UDP."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Awaitable, Callable, Dict, List, Optional

from . import __version__
from . import protocol as P
from .config import Config, effective_locator, position
from .opus import (OPUS_APPLICATION_AUDIO, SSTV_BITRATE, OpusDecoder, OpusEncoder,
                   OpusError, OpusUnavailable)

log = logging.getLogger(__name__)

TICK_S = 1.0
TCP_HB_TX_S = 10
UDP_HB_TX_S = 15
TCP_RX_TIMEOUT_S = 15
UDP_RX_TIMEOUT_S = 60
CONNECT_TIMEOUT_S = 10
BACKOFF_MAX_S = 60
STABLE_SESSION_S = 10  # kürzere Sitzungen zählen beim Backoff als Fehlschlag
FRAME_MAX_LOGIN = 64
FRAME_MAX = 16384
PLC_MAX_GAP = 10       # so viele fehlende 20-ms-Rahmen werden per PLC aufgefüllt
PLC_SAMPLES = 320
TX_PROFILES = ("voice", "sstv")

TXT_UNREACHABLE = "Server nicht erreichbar"
TXT_NO_OPUS = "Server bietet kein Opus an"
TXT_OPUS_MISSING = "libopus fehlt"
TXT_TICK_ERROR = "Interner Fehler im Verbindungstakt – verbinde neu"
TXT_ALREADY = ("Rufzeichen ist bereits angemeldet – eigenes Rufzeichen mit Zusatz "
               "(z. B. -App) verwenden.")

EventCb = Callable[[str, Dict[str, Any]], None]


class _Udp(asyncio.DatagramProtocol):
    def __init__(self, client: "ReflectorClient", peer) -> None:
        self.client = client
        self.peer = peer

    def datagram_received(self, data: bytes, addr) -> None:
        if addr is not None and tuple(addr[:2]) != self.peer:
            return
        self.client._on_udp(data)

    def error_received(self, exc: Exception) -> None:
        log.debug("UDP-Fehler: %s", exc)


class ReflectorClient:
    def __init__(self, cfg: Config, on_event: EventCb, *,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep) -> None:
        self.cfg = cfg
        self._on_event = on_event
        self._clock = clock
        self._sleep = sleep
        self.state = "getrennt"
        self.status_text = "Getrennt"
        self.server = cfg.servers[0] if cfg.servers else ""
        self.current_tg = cfg.default_tg
        self.talker: Optional[Dict[str, Any]] = None
        self._monitor: List[int] = list(cfg.monitor_tgs)
        self._encoder: Optional[OpusEncoder] = None
        self._decoder: Optional[OpusDecoder] = None
        self._encoders: Dict[str, OpusEncoder] = {}
        self.tx_profile = "voice"
        self._rx_seq: Optional[int] = None
        try:
            self._encoder = OpusEncoder(rate=16000, channels=1)
            self._encoders["voice"] = self._encoder
            self._decoder = OpusDecoder(rate=16000)
        except (OpusUnavailable, OpusError) as exc:
            log.warning("Opus nicht verfügbar: %s", exc)
            self._encoder = self._decoder = None
        self._run_task: Optional[asyncio.Task] = None
        self._session_task: Optional[asyncio.Task] = None
        self._wake: Optional[asyncio.Event] = None
        self._reconf = False
        self._reset_session()

    # --- öffentliche API ------------------------------------------------
    @property
    def opus_available(self) -> bool:
        return self._encoder is not None

    async def start(self) -> None:
        if self._run_task is not None and not self._run_task.done():
            return
        self._wake = asyncio.Event()
        self._run_task = asyncio.get_running_loop().create_task(self._run())

    async def stop(self) -> None:
        task, self._run_task = self._run_task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._set_state("getrennt", "Getrennt")

    def reconfigure(self, cfg: Config) -> None:
        old = self.cfg
        self.cfg = cfg
        if cfg.default_tg != old.default_tg:
            self.current_tg = cfg.default_tg
        self._monitor = list(cfg.monitor_tgs)
        self.server = cfg.servers[0] if cfg.servers else ""
        self._reconf = True
        if self._session_task is not None and not self._session_task.done():
            self._session_task.cancel()
        elif self._wake is not None:
            self._wake.set()

    def update_info(self, cfg: Config) -> None:
        """Übernimmt geänderte Stationsinfos und sendet NodeInfo ohne Neuanmeldung."""
        self.cfg = cfg
        if self._logged_in:
            self._send_tcp(P.enc_node_info(self._node_info()))

    def select_tg(self, tg: int) -> None:
        if tg != self.current_tg:
            self.talker = None
        self.current_tg = tg
        if self._logged_in:
            self._send_tcp(P.enc_select_tg(tg))

    def set_monitor(self, tgs: List[int]) -> None:
        self._monitor = list(tgs)
        if self._logged_in:
            self._send_tcp(P.enc_tg_monitor(self._monitor))

    def set_tx_profile(self, profile: str) -> None:
        """Opus-Einstellung für die nächsten Sendungen: "voice" oder "sstv"."""
        if profile not in TX_PROFILES:
            raise ValueError("Unbekanntes Sendeprofil: %r" % profile)
        if self._encoder is None or profile == self.tx_profile:
            self.tx_profile = profile
            return
        enc = self._encoders.get(profile)
        try:
            if enc is None:
                enc = OpusEncoder(rate=16000, channels=1, application=OPUS_APPLICATION_AUDIO,
                                  bitrate=SSTV_BITRATE)
                self._encoders[profile] = enc
            else:
                enc.reset()
        except OpusError as exc:
            log.warning("Sendeprofil %s nicht verfügbar: %s", profile, exc)
            return
        self._encoder = enc
        self.tx_profile = profile

    def send_audio(self, pcm20ms: bytes) -> None:
        if self._encoder is None or not self._logged_in or self._udp is None:
            return
        try:
            pkt = self._encoder.encode(pcm20ms)
        except (OpusError, ValueError) as exc:
            log.warning("Kodierfehler: %s", exc)
            return
        self._send_udp(P.UDP_AUDIO, pkt)

    def end_tx(self) -> None:
        if self._logged_in and self._udp is not None:
            self._send_udp(P.UDP_FLUSH)

    # --- Hauptschleife --------------------------------------------------
    async def _run(self) -> None:
        idx = 0
        backoff = 1
        try:
            while True:
                if self._reconf:
                    self._reconf = False
                    idx, backoff = 0, 1
                servers = self.cfg.servers or [""]
                host = servers[idx % len(servers)]
                self._session_task = asyncio.get_running_loop().create_task(
                    self._session(host))
                try:
                    await asyncio.wait({self._session_task})
                finally:
                    if not self._session_task.done():
                        self._session_task.cancel()
                        await asyncio.wait({self._session_task})
                st, self._session_task = self._session_task, None
                if st.cancelled():  # durch reconfigure()
                    continue
                if st.exception() is not None:
                    log.exception("Sitzungsfehler", exc_info=st.exception())
                    self._fail("Interner Fehler: %s" % st.exception())
                    stable = False
                else:
                    stable = st.result()
                if stable:
                    backoff = 1
                    delay = 1
                else:
                    idx = (idx + 1) % len(servers)
                    delay = backoff
                    backoff = min(backoff * 2, BACKOFF_MAX_S)
                if self._reconf:
                    continue
                await self._wait(delay)
        finally:
            self._reset_session()

    async def _wait(self, delay: float) -> None:
        assert self._wake is not None
        self._wake.clear()
        loop = asyncio.get_running_loop()
        sleeper = loop.create_task(self._sleep(delay))
        waker = loop.create_task(self._wake.wait())
        try:
            await asyncio.wait({sleeper, waker}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in (sleeper, waker):
                if not t.done():
                    t.cancel()
            await asyncio.wait({sleeper, waker})

    async def _session(self, host: str) -> bool:
        """Eine Verbindung inkl. Login. Rückgabe: ob die Sitzung stabil war (Login, kein MsgError, >= 10 s)."""
        self._reset_session()
        self.server = host
        self._set_state("verbinde", "Verbinde mit %s …" % host)
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(host, self.cfg.port), CONNECT_TIMEOUT_S)
        except (OSError, asyncio.TimeoutError) as exc:
            log.info("Verbindung zu %s fehlgeschlagen: %s", host, exc)
            self._fail(TXT_UNREACHABLE)
            return False
        self._writer = writer
        now = self._clock()
        self._last_tcp_rx = now
        self._frames = P.FrameReader(max_size=FRAME_MAX_LOGIN)
        tick = asyncio.get_running_loop().create_task(self._tick_loop())
        try:
            self._send_tcp(P.enc_proto_ver())
            while not self._closing:
                try:
                    data = await reader.read(4096)
                except (OSError, ConnectionError):
                    break
                if not data:
                    break
                self._last_tcp_rx = self._clock()
                try:
                    for payload in self._frames.feed(data):
                        await self._handle(P.decode(payload))
                        if self._closing:
                            break
                except P.ProtocolError as exc:
                    log.warning("Protokollfehler: %s", exc)
                    self._fail_reason = "Protokollfehler: %s" % exc
                    break
            # Nur eine stabile Sitzung (Login, kein MsgError, >= 10 s) setzt den Backoff zurück
            stable = (self._logged_in and not self._rejected
                      and self._clock() - self._login_at >= STABLE_SESSION_S)
            self._fail(self._fail_reason or TXT_UNREACHABLE)
            return stable
        finally:
            tick.cancel()
            await asyncio.wait({tick})
            self._end_talkers()
            udp, self._udp = self._udp, None
            if udp is not None:
                udp.close()
            self._writer = None
            self._logged_in = False
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    def _reset_session(self) -> None:
        self._writer: Optional[asyncio.StreamWriter] = None
        self._udp: Optional[asyncio.DatagramTransport] = None
        self._frames = P.FrameReader(max_size=FRAME_MAX_LOGIN)
        self._closing = False
        self._logged_in = False
        self._fail_reason: Optional[str] = None
        self._rejected = False
        self._login_at = 0.0
        self._client_id: Optional[int] = None
        self._udp_seq = 0
        self._rx_seq = None
        self._talkers: Dict[int, str] = {}
        now = self._clock()
        self._last_tcp_tx = self._last_tcp_rx = now
        self._last_udp_tx = self._last_udp_rx = now

    def _abort(self, reason: Optional[str] = None) -> None:
        if reason and not self._fail_reason:
            self._fail_reason = reason
        self._closing = True
        if self._writer is not None:
            self._writer.transport.abort()

    # --- Nachrichten ----------------------------------------------------
    async def _handle(self, msg: P.Msg) -> None:
        t = msg.type
        f = msg.fields
        if t == P.AUTH_CHALLENGE:
            self._send_tcp(P.enc_auth_response(self.cfg.callsign, self.cfg.auth_key,
                                               f["challenge"]))
            self._frames.max_size = FRAME_MAX
        elif t == P.AUTH_OK:
            self._frames.max_size = FRAME_MAX
        elif t == P.ERROR:
            text = str(f.get("msg", "")).strip()
            reason = "Anmeldung abgelehnt: %s" % text
            low = text.lower()
            if "already" in low or "bereits" in low:
                reason = "%s. %s" % (reason.rstrip(". "), TXT_ALREADY)
            self._rejected = True
            self._abort(reason)
        elif t == P.SERVER_INFO:
            await self._on_server_info(f)
        elif t in (P.TALKER_START, P.TALKER_STOP):
            self._on_talker(t == P.TALKER_START, int(f["tg"]), str(f["callsign"]))

    async def _on_server_info(self, f: Dict[str, Any]) -> None:
        codecs = [str(c).upper() for c in f.get("codecs", [])]
        if "OPUS" not in codecs:
            self._abort(TXT_NO_OPUS)
            return
        self._client_id = int(f["client_id"])
        assert self._writer is not None
        peer = self._writer.get_extra_info("peername")
        loop = asyncio.get_running_loop()
        try:
            transport, _ = await loop.create_datagram_endpoint(
                lambda: _Udp(self, (peer[0], self.cfg.port)),
                remote_addr=(peer[0], self.cfg.port))
        except OSError as exc:
            self._abort("UDP-Fehler: %s" % exc)
            return
        if self._closing:
            transport.close()
            return
        self._udp = transport
        now = self._clock()
        self._last_udp_rx = now
        self._logged_in = True
        self._login_at = now
        self._send_tcp(P.enc_node_info(self._node_info()))
        self._send_tcp(P.enc_select_tg(self.current_tg))
        self._send_tcp(P.enc_tg_monitor(self._monitor))
        self._send_udp(P.UDP_HEARTBEAT)
        if self._decoder is not None:
            self._decoder.reset()
        text = "Verbunden mit %s" % self.server
        if self._encoder is None:
            text += " – %s, kein Ton" % TXT_OPUS_MISSING
        self._set_state("verbunden", text)

    def _node_info(self) -> Dict[str, Any]:
        cfg = self.cfg
        info: Dict[str, Any] = {"sw": cfg.sw, "swVer": cfg.sw_ver,
                                "projVer": __version__, "Mode": "FM", "Type": "3",
                                "Verbund": "FM-Funknetz",
                                "DefaultTG": str(cfg.default_tg)}
        pos = position(cfg)
        extra = {"LAT": "%.6f" % pos[0] if pos else "",
                 "LONG": "%.6f" % pos[1] if pos else "",
                 "Locator": effective_locator(cfg),
                 "Location": cfg.qth, "Sysop": cfg.sysop, "Website": cfg.website}
        for key, value in extra.items():
            if value:
                info[key] = str(value)
        return info

    def _on_talker(self, start: bool, tg: int, callsign: str) -> None:
        data = {"tg": tg, "callsign": callsign}
        self._rx_seq = None
        if start:
            self._talkers[tg] = callsign
            if tg == self.current_tg:
                self.talker = dict(data)
        else:
            self._talkers.pop(tg, None)
            if self.talker is not None and self.talker["tg"] == tg:
                self.talker = None
        self._emit("talker_start" if start else "talker_stop", data)

    def _fill_gap(self, seq: int) -> None:
        """Fehlende Rahmen per PLC ersetzen, damit die Zeitachse stimmt (SSTV)."""
        last = self._rx_seq
        if last is not None and (seq - last) % 65536 > 32768:
            return                       # verspätetes Paket: Zählung nicht zurücksetzen
        self._rx_seq = seq
        if last is None or self._decoder is None:
            return
        gap = (seq - last - 1) % 65536
        if not 1 <= gap <= PLC_MAX_GAP:
            return
        for _ in range(gap):
            try:
                pcm = self._decoder.decode_lost(PLC_SAMPLES)
            except OpusError as exc:
                log.debug("PLC-Fehler: %s", exc)
                return
            if pcm:
                self._emit("audio", {"pcm": pcm})

    def _end_talkers(self) -> None:
        talkers, self._talkers = self._talkers, {}
        self.talker = None
        for tg, cs in talkers.items():
            self._emit("talker_stop", {"tg": tg, "callsign": cs})

    def _on_udp(self, data: bytes) -> None:
        if not self._logged_in:
            return
        try:
            t, cid, seq, audio = P.dec_udp(data)
        except P.ProtocolError:
            return
        if cid != self._client_id:
            return
        self._last_udp_rx = self._clock()
        if t == P.UDP_AUDIO:
            if self._decoder is None or not audio:
                return
            self._fill_gap(seq)
            try:
                pcm = self._decoder.decode(audio)
            except OpusError as exc:
                log.debug("Dekodierfehler: %s", exc)
                return
            if pcm:
                self._emit("audio", {"pcm": pcm})
        elif t == P.UDP_FLUSH:
            self._rx_seq = None
            if self._decoder is not None:
                self._decoder.reset()
            self._send_udp(P.UDP_ALL_FLUSHED)
            self._emit("rx_flush", {})

    # --- Senden ---------------------------------------------------------
    def _send_tcp(self, payload: bytes) -> None:
        w = self._writer
        if w is None or w.is_closing():
            return
        w.write(P.frame(payload))
        self._last_tcp_tx = self._clock()

    def _send_udp(self, type: int, audio: Optional[bytes] = None) -> None:
        if self._udp is None or self._client_id is None or self._udp.is_closing():
            return
        self._udp.sendto(P.enc_udp(type, self._client_id, self._udp_seq, audio))
        self._udp_seq = (self._udp_seq + 1) % 65536
        self._last_udp_tx = self._clock()

    # --- Zeitsteuerung --------------------------------------------------
    async def _tick_loop(self) -> None:
        while True:
            await asyncio.sleep(TICK_S)
            try:
                self._tick()
            except Exception:
                # Ohne Takt keine Heartbeats/Timeouts: Sitzung abbauen, damit neu verbunden wird.
                log.exception("Fehler im Verbindungstakt – trenne und verbinde neu")
                self._abort(TXT_TICK_ERROR)
                return

    def _tick(self) -> None:
        if self._writer is None or self._closing:
            return
        now = self._clock()
        if now - self._last_tcp_rx >= TCP_RX_TIMEOUT_S:
            log.info("Keine TCP-Daten seit %d s – trenne", TCP_RX_TIMEOUT_S)
            self._abort()
            return
        if self._logged_in and now - self._last_udp_rx >= UDP_RX_TIMEOUT_S:
            log.info("Keine UDP-Daten seit %d s – trenne", UDP_RX_TIMEOUT_S)
            self._abort()
            return
        if now - self._last_tcp_tx >= TCP_HB_TX_S:
            self._send_tcp(P.enc_heartbeat())
        if self._logged_in and now - self._last_udp_tx >= UDP_HB_TX_S:
            self._send_udp(P.UDP_HEARTBEAT)

    # --- Zustand / Events -----------------------------------------------
    def _fail(self, text: str) -> None:
        self._set_state("fehler", text)

    def _set_state(self, state: str, text: str) -> None:
        self.state = state
        self.status_text = text
        self._emit("state", {"state": state, "status_text": text, "server": self.server})

    def _emit(self, name: str, data: Dict[str, Any]) -> None:
        try:
            self._on_event(name, data)
        except Exception:
            log.exception("Fehler im Event-Handler (%s)", name)

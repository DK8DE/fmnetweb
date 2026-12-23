# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Anbindung an das FM-Funknetz über SvxLink.

FMNetWeb spricht das Reflektor-Protokoll nicht selbst. SvxLink
(ReflectorLogic) hält die Verbindung, meldet sich an, sendet NodeInfo
(mit der echten Kennung ``sw=SvxLink``) und kodiert/dekodiert Opus. FMNetWeb
startet SvxLink als Kindprozess und ist nur Bedienoberfläche und Tonbrücke:

* Ton Netz → Browser: [Tx1] schreibt 16 kHz/mono/s16le per UDP an FMNetWeb.
* Ton Browser → Netz: FMNetWeb schickt PCM per UDP an [Rx1].
* Sendetaste: Rauschsperre von [Rx1] über einen PTY ('O' offen, 'Z' zu) –
  nur auf Tastendruck, kein VOX.
* Talkgroup: DTMF-Steuerkanal der SimplexLogic, ``91<TG>#`` (Link-Präfix 9,
  Befehl 1 der ReflectorLogic).
* Zustand und Sprecher: aus den Meldungen von SvxLink auf stdout.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import signal
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import __version__
from .config import Config, effective_locator, position

log = logging.getLogger(__name__)

SVXLINK_BIN = "svxlink"
SAMPLE_RATE = 16000
FRAME_BYTES = 640            # 20 ms, 16 kHz, s16le mono
PORT_FROM_SVX = 47301        # SvxLink [Tx1] → FMNetWeb
PORT_TO_SVX = 47302          # FMNetWeb → SvxLink [Rx1]
RESTART_DEBOUNCE_S = 0.3
STOP_TIMEOUT_S = 5.0
BACKOFF_MAX_S = 60
STABLE_RUN_S = 30            # so lange gelaufen: Backoff zurücksetzen
TG_SELECT_TIMEOUT = 2000000  # gewählte TG bleibt (praktisch) dauerhaft
TX_PROFILES = ("voice", "sstv")

TXT_MISSING = "SvxLink ist nicht installiert – bitte install.sh erneut ausführen"
TXT_NO_OPUS = "Server bietet kein Opus an"
TXT_ALREADY = ("Rufzeichen ist bereits angemeldet – eigenes Rufzeichen mit Zusatz "
               "(z. B. -App) verwenden.")

EventCb = Callable[[str, Dict[str, Any]], None]

# Standard-Ereignisse laden, dann alle Ansagen und Töne beider Logiken
# stummschalten: Im Browser soll nur echter Funkverkehr zu hören sein.
EVENTS_TCL = """\
# Von FMNetWeb erzeugt – Änderungen werden überschrieben.
# events.tcl sucht events.d/ neben $script_path (sonst neben dieser Datei)
set ::script_path /usr/share/svxlink/events.tcl
source $::script_path
if {$::logic_name == "ReflectorLogic" || $::logic_name == "SimplexLogic"} {
  foreach p [info procs ::${::logic_name}::*] {
    proc $p args {}
  }
}
"""


# --- Dateien für SvxLink --------------------------------------------------

class Paths:
    def __init__(self, work_dir: Path) -> None:
        self.dir = Path(work_dir)
        self.conf = self.dir / "svxlink.conf"
        self.node_info = self.dir / "node_info.json"
        self.events = self.dir / "events.tcl"
        self.sql_pty = self.dir / "sql"
        self.dtmf_pty = self.dir / "dtmf"


def node_info(cfg: Config) -> Dict[str, Any]:
    """Stationsinfos für NODE_INFO_FILE. sw/swVer/projVer setzt SvxLink selbst."""
    info: Dict[str, Any] = {"Mode": "FM", "Type": "3", "Verbund": "FM-Funknetz",
                            "DefaultTG": str(cfg.default_tg),
                            "Frontend": "FMNetWeb %s" % __version__}
    pos = position(cfg)
    extra = {"LAT": "%.6f" % pos[0] if pos else "",
             "LONG": "%.6f" % pos[1] if pos else "",
             "Locator": effective_locator(cfg),
             "Location": cfg.qth, "Sysop": cfg.sysop, "Website": cfg.website}
    for key, value in extra.items():
        if value:
            info[key] = str(value)
    return info


def _q(value: str) -> str:
    """Wert für svxlink.conf; Anführungszeichen schützen Leer- und Sonderzeichen."""
    return '"%s"' % str(value).replace('"', "")


def build_conf(cfg: Config, paths: Paths, monitor: List[int],
               port_from: int = PORT_FROM_SVX, port_to: int = PORT_TO_SVX) -> str:
    hosts = ",".join(h for h in cfg.servers if h)
    mon = ",".join(str(t) for t in dict.fromkeys(monitor))
    return f"""\
# Von FMNetWeb erzeugt – Änderungen werden überschrieben.
# SvxLink hält die Verbindung zum FM-Funknetz, FMNetWeb ist die Bedienoberfläche.
[GLOBAL]
LOGICS=SimplexLogic,ReflectorLogic
LINKS=ReflLink
CARD_SAMPLE_RATE={SAMPLE_RATE}
CARD_CHANNELS=1

[ReflLink]
CONNECT_LOGICS=SimplexLogic:9:,ReflectorLogic
DEFAULT_ACTIVE=1
TIMEOUT=0

[SimplexLogic]
TYPE=Simplex
RX=Rx1
TX=Tx1
CALLSIGN={_q(cfg.callsign)}
EVENT_HANDLER={paths.events}
DEFAULT_LANG=en_US
DTMF_CTRL_PTY={paths.dtmf_pty}
RGR_SOUND_DELAY=-1
SHORT_IDENT_INTERVAL=0
LONG_IDENT_INTERVAL=0

[ReflectorLogic]
TYPE=Reflector
HOSTS={hosts}
HOST_PORT={cfg.port}
CALLSIGN={_q(cfg.callsign)}
AUTH_KEY={_q(cfg.auth_key)}
DEFAULT_TG={cfg.default_tg}
MONITOR_TGS={mon}
TG_SELECT_TIMEOUT={TG_SELECT_TIMEOUT}
MUTE_FIRST_TX_LOC=0
MUTE_FIRST_TX_REM=0
NODE_INFO_FILE={paths.node_info}
EVENT_HANDLER={paths.events}
DEFAULT_LANG=en_US
OPUS_ENC_BITRATE={cfg.opus_bitrate}
OPUS_ENC_VBR=1
OPUS_ENC_COMPLEXITY=10
OPUS_ENC_FRAME_SIZE=20

[Rx1]
TYPE=Local
AUDIO_DEV=udp:127.0.0.1:{port_to}
AUDIO_CHANNEL=0
SQL_DET=PTY
PTY_PATH={paths.sql_pty}
SQL_START_DELAY=0
SQL_DELAY=0
SQL_HANGTIME=0
DTMF_DEC_TYPE=NONE
DEEMPHASIS=0
PEAK_METER=0

[Tx1]
TYPE=Local
AUDIO_DEV=udp:127.0.0.1:{port_from}
AUDIO_CHANNEL=0
PTT_TYPE=NONE
TX_DELAY=0
PREEMPHASIS=0
"""


def write_files(cfg: Config, paths: Paths, monitor: List[int],
                port_from: int = PORT_FROM_SVX, port_to: int = PORT_TO_SVX) -> None:
    paths.dir.mkdir(parents=True, exist_ok=True)
    os.chmod(str(paths.dir), 0o700)  # enthält den Auth-Key
    for path, text in ((paths.conf, build_conf(cfg, paths, monitor, port_from, port_to)),
                       (paths.node_info, json.dumps(node_info(cfg), ensure_ascii=False,
                                                    indent=1)),
                       (paths.events, EVENTS_TCL)):
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.chmod(str(tmp), 0o600)
        os.replace(str(tmp), str(path))


# --- Meldungen von SvxLink -------------------------------------------------

_RE = {
    "established": re.compile(r"ReflectorLogic: Connection established to (\S+?):(\d+)"),
    "auth_ok": re.compile(r"ReflectorLogic: Authentication OK"),
    "codec": re.compile(r'ReflectorLogic: Using audio codec "([^"]+)"'),
    "no_codec": re.compile(r"ReflectorLogic: No supported codec"),
    "disconnected": re.compile(r"ReflectorLogic: Disconnected from (\S+?):(\d+): ?(.*)"),
    "server_error": re.compile(r"ReflectorLogic: Error message received from server: ?(.*)"),
    "select": re.compile(r"ReflectorLogic: Selecting TG #(\d+)"),
    "talker_start": re.compile(r"ReflectorLogic: Talker start on TG #(\d+): (\S+)"),
    "talker_stop": re.compile(r"ReflectorLogic: Talker stop on TG #(\d+): (\S+)"),
    "error": re.compile(r"\*\*\* ERROR(?:\[[^\]]*\])?: ?(.*)"),
}


def parse_line(line: str) -> Optional[Tuple[str, Tuple[str, ...]]]:
    """Ordnet eine Zeile von SvxLink einem Ereignis zu (oder None)."""
    for name, rx in _RE.items():
        m = rx.search(line)
        if m:
            return name, m.groups()
    return None


# --- Ton per UDP -----------------------------------------------------------

class _RxAudio(asyncio.DatagramProtocol):
    def __init__(self, client: "SvxLinkClient") -> None:
        self.client = client

    def datagram_received(self, data: bytes, addr: Any) -> None:
        self.client._on_rx_audio(data)

    def error_received(self, exc: Exception) -> None:
        log.debug("UDP-Fehler (Empfangston): %s", exc)


# --- Client ----------------------------------------------------------------

class SvxLinkClient:
    """Gleiche Schnittstelle wie der frühere eigene Reflektor-Client."""

    def __init__(self, cfg: Config, on_event: EventCb, *,
                 work_dir: Path = Path("/var/lib/fmnetweb/svxlink"),
                 binary: str = SVXLINK_BIN,
                 port_from: int = PORT_FROM_SVX,
                 port_to: int = PORT_TO_SVX,
                 rx_only: bool = False) -> None:
        self.cfg = cfg
        self._on_event = on_event
        self.paths = Paths(work_dir)
        self._bin = binary
        self.port_from = port_from
        self.port_to = port_to
        self.rx_only = rx_only
        self.state = "getrennt"
        self.status_text = "Getrennt"
        self.server = cfg.servers[0] if cfg.servers else ""
        self.current_tg = cfg.default_tg
        self.talker: Optional[Dict[str, Any]] = None
        self.tx_profile = "voice"
        self._monitor: List[int] = list(cfg.monitor_tgs)
        self._run_task: Optional[asyncio.Task] = None
        self._proc: Optional[asyncio.subprocess.Process] = None
        self._restart: Optional[asyncio.Event] = None
        self._rx_transport: Optional[asyncio.DatagramTransport] = None
        self._tx_transport: Optional[asyncio.DatagramTransport] = None
        self._rx_buf = bytearray()
        self._reset_session()

    @property
    def opus_available(self) -> bool:
        """Opus kodiert SvxLink; verfügbar, sobald SvxLink installiert ist."""
        return shutil.which(self._bin) is not None

    # --- öffentliche API ------------------------------------------------
    async def start(self) -> None:
        if self._run_task is not None and not self._run_task.done():
            return
        self._restart = asyncio.Event()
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
        self._request_restart()

    def update_info(self, cfg: Config) -> None:
        """Stationsinfos liest SvxLink beim Start: neu starten."""
        self.cfg = cfg
        self._request_restart()

    def set_monitor(self, tgs: List[int]) -> None:
        tgs = list(tgs)
        if tgs == self._monitor:
            return
        self._monitor = tgs
        self._request_restart()

    def select_tg(self, tg: int) -> None:
        if tg != self.current_tg:
            self.talker = None
        self.current_tg = tg
        if self._logged_in:
            self._pty_write(self.paths.dtmf_pty, "91%d#" % tg)

    def set_tx_profile(self, profile: str) -> None:
        """Die Opus-Einstellungen bestimmt SvxLink; das Profil wird nur gemerkt."""
        if profile not in TX_PROFILES:
            raise ValueError("Unbekanntes Sendeprofil: %r" % profile)
        self.tx_profile = profile

    def send_audio(self, pcm20ms: bytes) -> None:
        if self.rx_only or not self._logged_in or self._tx_transport is None:
            return
        if not self._tx_open:
            if not self._pty_write(self.paths.sql_pty, "O"):
                return
            self._tx_open = True
        self._tx_transport.sendto(pcm20ms)

    def end_tx(self) -> None:
        if self.rx_only:
            return
        if self._tx_open:
            self._tx_open = False
            self._pty_write(self.paths.sql_pty, "Z")

    # --- Prozess --------------------------------------------------------
    def _request_restart(self) -> None:
        if self._restart is not None:
            self._restart.set()

    async def _run(self) -> None:
        loop = asyncio.get_running_loop()
        backoff = 1
        try:
            try:
                self._rx_transport, _ = await loop.create_datagram_endpoint(
                    lambda: _RxAudio(self), local_addr=("127.0.0.1", self.port_from))
                self._tx_transport, _ = await loop.create_datagram_endpoint(
                    asyncio.DatagramProtocol, remote_addr=("127.0.0.1", self.port_to))
            except OSError as exc:
                self._fail("Tonverbindung zu SvxLink nicht möglich (UDP %d): %s"
                           % (self.port_from, exc))
                return
            while True:
                assert self._restart is not None
                self._restart.clear()
                started = loop.time()
                exit_code = await self._run_once()
                if self._restart.is_set():
                    backoff = 1
                    continue
                if loop.time() - started >= STABLE_RUN_S:
                    backoff = 1
                if exit_code is not None:
                    self._fail("SvxLink beendet (Code %s) – starte neu" % exit_code)
                await self._wait(backoff)
                backoff = min(backoff * 2, BACKOFF_MAX_S)
        finally:
            await self._kill()
            for t in (self._rx_transport, self._tx_transport):
                if t is not None:
                    t.close()
            self._rx_transport = self._tx_transport = None
            self._reset_session()

    async def _wait(self, delay: float) -> None:
        assert self._restart is not None
        try:
            await asyncio.wait_for(self._restart.wait(), delay)
        except asyncio.TimeoutError:
            pass

    async def _run_once(self) -> Optional[int]:
        """Startet SvxLink einmal; Rückgabe: Exit-Code (None = für Neustart beendet)."""
        self._reset_session()
        if shutil.which(self._bin) is None:
            self._fail(TXT_MISSING)
            return None
        if not self.cfg.servers or not self.cfg.callsign or not self.cfg.auth_key:
            self._fail("Rufzeichen, Auth-Key und Server in den Einstellungen eintragen")
            assert self._restart is not None
            await self._restart.wait()
            return None
        try:
            write_files(self.cfg, self.paths, self._monitor, self.port_from, self.port_to)
        except OSError as exc:
            self._fail("SvxLink-Konfiguration nicht schreibbar: %s" % exc)
            return 1
        self._set_state("verbinde", "Starte SvxLink …")
        try:
            self._proc = await asyncio.create_subprocess_exec(
                self._bin, "--config=%s" % self.paths.conf,
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT, start_new_session=True)
        except OSError as exc:
            self._fail("SvxLink startet nicht: %s" % exc)
            return 1
        proc = self._proc
        assert proc.stdout is not None and self._restart is not None
        reader = asyncio.ensure_future(self._read_output(proc.stdout))
        restart = asyncio.ensure_future(self._restart.wait())
        try:
            done, _ = await asyncio.wait({reader, restart},
                                         return_when=asyncio.FIRST_COMPLETED)
            if restart in done:
                await asyncio.sleep(RESTART_DEBOUNCE_S)  # mehrere Änderungen bündeln
                await self._kill()
                return None
            return await proc.wait()
        finally:
            for t in (reader, restart):
                if not t.done():
                    t.cancel()
            await asyncio.gather(reader, restart, return_exceptions=True)
            await self._kill()
            self._end_talkers()
            self._logged_in = False
            self._tx_open = False

    async def _kill(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None or proc.returncode is not None:
            return
        try:
            proc.send_signal(signal.SIGTERM)
            await asyncio.wait_for(proc.wait(), STOP_TIMEOUT_S)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
        except ProcessLookupError:
            pass

    async def _read_output(self, stream: asyncio.StreamReader) -> None:
        while True:
            raw = await stream.readline()
            if not raw:
                return
            line = raw.decode("utf-8", "replace").rstrip()
            if line:
                log.info("svxlink: %s", line)
                self.handle_line(line)

    # --- Meldungen auswerten --------------------------------------------
    def handle_line(self, line: str) -> None:
        ev = parse_line(line)
        if ev is None:
            return
        name, g = ev
        if name == "established":
            self.server = g[0]
            self._fail_reason = None
            self._set_state("verbinde", "Anmeldung bei %s …" % g[0])
        elif name == "codec":
            if g[0].upper() != "OPUS":
                self._set_state("fehler", TXT_NO_OPUS)
                return
            self._logged_in = True
            self._set_state("verbunden", "Verbunden mit %s" % self.server)
            # SvxLink beginnt ohne gewählte TG: die eingestellte wählen
            if self.current_tg:
                self._pty_write(self.paths.dtmf_pty, "91%d#" % self.current_tg)
        elif name == "no_codec":
            self._set_state("fehler", TXT_NO_OPUS)
        elif name == "server_error":
            text = g[0].strip()
            reason = "Anmeldung abgelehnt: %s" % text
            low = text.lower()
            if "already" in low or "bereits" in low:
                reason = "%s. %s" % (reason.rstrip(". "), TXT_ALREADY)
            self._fail_reason = reason
            self._set_state("fehler", reason)
        elif name == "disconnected":
            was = self._logged_in
            self._logged_in = False
            self._tx_open = False
            self._end_talkers()
            if self._fail_reason:
                self._set_state("fehler", self._fail_reason)
            else:
                text = "Verbindung zu %s getrennt" % g[0]
                if g[2]:
                    text += " (%s)" % g[2]
                self._set_state("fehler" if not was else "verbinde", text)
        elif name == "select":
            tg = int(g[0])
            if tg != self.current_tg:
                self.talker = None
                self.current_tg = tg
                self._emit("tg_selected", {"tg": tg})
        elif name in ("talker_start", "talker_stop"):
            self._on_talker(name == "talker_start", int(g[0]), g[1])
        elif name == "error":
            if not self._logged_in:
                self._set_state("fehler", "SvxLink: %s" % g[0][:200])

    def _on_talker(self, start: bool, tg: int, callsign: str) -> None:
        data = {"tg": tg, "callsign": callsign}
        if start:
            self._talkers[tg] = callsign
            if tg == self.current_tg:
                self.talker = dict(data)
        else:
            self._talkers.pop(tg, None)
            if self.talker is not None and self.talker["tg"] == tg:
                self.talker = None
        self._emit("talker_start" if start else "talker_stop", data)

    def _end_talkers(self) -> None:
        talkers, self._talkers = self._talkers, {}
        self.talker = None
        for tg, cs in talkers.items():
            self._emit("talker_stop", {"tg": tg, "callsign": cs})

    # --- Ton ------------------------------------------------------------
    def _on_rx_audio(self, data: bytes) -> None:
        if not self._logged_in:
            return
        self._rx_buf += data
        while len(self._rx_buf) >= FRAME_BYTES:
            frame = bytes(self._rx_buf[:FRAME_BYTES])
            del self._rx_buf[:FRAME_BYTES]
            self._emit("audio", {"pcm": frame})

    def _pty_write(self, path: Path, text: str) -> bool:
        try:
            fd = os.open(str(path), os.O_WRONLY | os.O_NOCTTY | os.O_NONBLOCK)
        except OSError as exc:
            log.warning("PTY %s nicht erreichbar: %s", path, exc)
            return False
        try:
            os.write(fd, text.encode("ascii"))
            return True
        except OSError as exc:
            log.warning("Schreiben auf PTY %s fehlgeschlagen: %s", path, exc)
            return False
        finally:
            os.close(fd)

    # --- Zustand --------------------------------------------------------
    def _reset_session(self) -> None:
        self._logged_in = False
        self._tx_open = False
        self._fail_reason: Optional[str] = None
        self._talkers: Dict[int, str] = {}
        self._rx_buf = bytearray()

    def _fail(self, text: str) -> None:
        self._set_state("fehler", text)

    def _set_state(self, state: str, text: str) -> None:
        if state == self.state and text == self.status_text:
            return
        self.state = state
        self.status_text = text
        self._emit("state", {"state": state, "status_text": text, "server": self.server})

    def _emit(self, name: str, data: Dict[str, Any]) -> None:
        try:
            self._on_event(name, data)
        except Exception:
            log.exception("Fehler im Event-Handler (%s)", name)

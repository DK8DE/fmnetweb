"""Entwicklungs-Server für die Weboberfläche – ohne echtes Funknetz.

Startet Station + Web-App auf https://127.0.0.1:8443 mit einem selbst
signierten Zertifikat (tests/devtls/, nicht im Repository), Web-Passwort
"test" und einem Fake-Reflektor, der Sprecher simuliert, bei aktivem Sprecher
auf der gewählten TG einen 1-kHz-Ton als Empfang schickt und alle Aufrufe
select_tg/send_audio/end_tx protokolliert. Die „Jetzt aktiv“-Liste wird mit
simulierten Einträgen gefüllt, Namen/Orte/Positionen kommen aus einem
Fake-Stationsverzeichnis (kein Netzzugriff).

Aufruf: python tools/devserver.py [--port 8443] [--host 127.0.0.1]
Nicht Teil des ausgelieferten Pakets.
"""
from __future__ import annotations

import argparse
import asyncio
import datetime
import ipaddress
import json
import logging
import math
import random
import shutil
import ssl
import struct
import sys
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from aiohttp import web  # noqa: E402

from fmnetweb import aprs as A  # noqa: E402
from fmnetweb import config as C  # noqa: E402
from fmnetweb.activity import NetActivity, TgNames  # noqa: E402
from fmnetweb.app import Station  # noqa: E402
from fmnetweb.stations import StationDirectory, parse_node  # noqa: E402
from fmnetweb.web import make_app  # noqa: E402

DEV_DIR = ROOT / "tests" / "devtls"
RATE = 16000
FRAME_SAMPLES = 320
CALLS = ["DL1ABC", "DO7XY", "DB0ZZ", "DK2RB", "DG5MM", "DL9QRP", "DO1TST"]

log = logging.getLogger("devserver")

# Fake-Statusseite (Format wie die Reflektor-Statusseiten); DO1TST ohne Infos.
FAKE_STATUS: Dict[str, Any] = {"nodes": {
    "DL1ABC": {"SysOp": "Anna", "Location": "Lamspringe",
               "LAT": "51.979167", "LONG": "10.041667", "Locator": "JO51ax", "tg": 262,
               "sw": "SvxLink", "swVer": "1.9.99.36"},
    "DO7XY": {"Sysop": "Xaver", "nodeLocation": "München", "LAT": "", "LONG": "",
              "Locator": "JN58td", "tg": 262, "sw": "JaYTrX-iOS", "swVer": "0.9.0 (21)"},
    "DB0ZZ": {"SysOp": "Relais-Team Zugspitze", "Location": "Zugspitze",
              "LAT": "47,4211", "LONG": "10,9853", "tg": 262},
    "DK2RB": {"SysOp": "Rolf", "Location": "Musterstadt NRW",
              "LAT": "51.500000", "LONG": "7.300000", "tg": 262,
              "sw": "SvxLink", "swVer": "24.02"},
    "DG5MM": {"Sysop": "433.50000 Mhz @Markus mit sehr langem Text dahinter",
              "Location": "Teneriffa (Kanarische Inseln, Spanien)",
              "LAT": "28.2916", "LONG": "-16.6291"},
    "DL9QRP": {"SysOp": "Quirin", "Location": "Berlin", "tg": 262},
    "DL9QRP-LANGESRUFZEICHEN": {"SysOp": "Quirin mit Langname",
                                "Location": "Berlin-Charlottenburg-Wilmersdorf",
                                "LAT": "52.52", "LONG": "13.405",
                                "sw": "SvxLink", "swVer": "1.8.0"},
    "DO1TST": {},
}}


# --- Fake-Komponenten --------------------------------------------------------

def tone_frame(n: int, freq: float = 1000.0, amp: float = 0.3) -> bytes:
    base = n * FRAME_SAMPLES
    a = 32767 * amp
    return struct.pack("<%dh" % FRAME_SAMPLES, *(
        int(round(a * math.sin(2 * math.pi * freq * (base + k) / RATE)))
        for k in range(FRAME_SAMPLES)))


class DevActivity(NetActivity):
    """NetActivity ohne MQTT/HTTP; Einträge kommen aus der Simulation."""

    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()

    async def stop(self) -> None:
        pass

    def talk(self, tg: int, call: str, start: bool) -> None:
        payload = json.dumps({"talk": "start" if start else "stop",
                              "call": call, "tg": tg}).encode()
        self.handle_mqtt("/server/statethr/1", payload)


class DevAprs(A.AprsBeacon):
    """APRS-Bake ohne Netz: trigger() protokolliert das Paket und meldet Erfolg."""

    async def start(self) -> None:
        pass

    async def stop(self) -> None:
        pass

    def trigger(self) -> None:
        cfg = self._cfg()
        if not C.aprs_active(cfg):
            return
        info = self._status() if self._status else {}
        log.info("FAKE APRS: %s", A.build_packet(cfg, info.get("tg")).strip())
        self.last_ok_ts = time.time()
        self.last_error = ""


class DevStations(StationDirectory):
    """Stationsverzeichnis mit festen Fake-Stationen statt MQTT."""

    def __init__(self, *args: Any, **kw: Any) -> None:
        super().__init__(**kw)
        self._dev_tg: Dict[str, int] = {}
        for call, node in FAKE_STATUS["nodes"].items():
            e = parse_node(node)
            if e is not None:
                self._dev_tg[call] = e.pop("tg", 0)
                self._nodes[call] = e
                self._lower.setdefault(call.lower(), call)

    def attach(self, hub: Any) -> None:
        pass

    def on_tg(self, tg: Any) -> List[str]:
        return sorted(c for c, t in self._dev_tg.items() if t and t == tg)

    def listeners(self, tg: Any) -> List[str]:
        return sorted(c for c, t in self._dev_tg.items() if not t) if tg else []

    def known(self, tg: Any) -> bool:
        return True


class DevTgNames(TgNames):
    async def refresh(self) -> bool:
        return False


class DevReflector:
    """Ersetzt ReflectorClient: simuliert Sprecher und 1-kHz-Empfangston."""

    activity: Optional[DevActivity] = None

    def __init__(self, cfg: C.Config, on_event: Callable[[str, Dict[str, Any]], None],
                 **_kw: Any) -> None:
        self.cfg = cfg
        self._on_event = on_event
        self.state = "getrennt"
        self.status_text = "Getrennt"
        self.server = cfg.servers[0] if cfg.servers else ""
        self.current_tg = cfg.default_tg
        self.talker: Optional[Dict[str, Any]] = None
        self.opus_available = True
        self._monitor = list(cfg.monitor_tgs)
        self._talkers: Dict[int, str] = {}
        self._tasks: List[asyncio.Task] = []
        self._sent = 0
        self.tx_profile = "voice"
        self._tx_rec: List[bytes] = []

    # Schnittstelle wie ReflectorClient
    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        self._tasks = [loop.create_task(self._login())]
        if self.cycle:
            self._tasks.append(loop.create_task(self._cycle()))
        else:
            if self.sstv_demo:
                self._tasks.append(loop.create_task(self._sstv_loop()))
                if self.sstv_other:
                    self._tasks.append(loop.create_task(self._sstv_other_loop()))
            self._tasks += [loop.create_task(self._simulate(0, 5.0)),
                            loop.create_task(self._simulate(1, 2.0)),
                            loop.create_task(self._simulate(1, 4.0))]

    cycle = False
    sstv_demo: Optional[bytes] = None     # --sstv: Demobild als PCM (Robot36 oder --sstv-mode, auch easypal)
    SSTV_TG = 26599
    SSTV_TGS = (26599, 265990)
    sstv_tg = 26599                       # TG des Demobilds
    # EasyPal: vor jeder weiteren Demo neu erzeugen (neuer Dateiname -> neue TID; dieselbe TID meldet der Empfänger
    # als Wiederholung eines schon empfangenen Bildes und zeigt kein neues)
    sstv_factory: Optional[Callable[[], bytes]] = None
    sstv_other = False                    # --sstv: ab und zu Sprecher auf der anderen SSTV-TG
    echo_call = "DL1ABC-ECHO"             # --echo-call: Absender des SSTV-Echos

    async def _cycle(self) -> None:
        """Layout-Test: „Jetzt aktiv“ wächst von 0 auf 6 Einträge und leert sich wieder."""
        tgs = [2622, 91, 9, 8, 20, 262]
        while True:
            await asyncio.sleep(2.0)
            for tg, call in zip(tgs, CALLS):
                if self.activity is not None:
                    self.activity.talk(tg, call, True)
                log.info("FAKE Zyklus: %s auf TG %s aktiv", call, tg)
                await asyncio.sleep(1.0)
            # Sprecher auch auf der gewählten TG (Display-Zeile erscheint)
            cur = self.current_tg
            self._talkers[cur] = "DL9QRP-LANGESRUFZEICHEN"
            self.talker = {"tg": cur, "callsign": self._talkers[cur]}
            self._emit("talker_start", {"tg": cur, "callsign": self._talkers[cur]})
            await asyncio.sleep(2.0)
            self._talkers.pop(cur, None)
            self.talker = None
            self._emit("talker_stop", {"tg": cur, "callsign": "DL9QRP-LANGESRUFZEICHEN"})
            for tg, call in zip(tgs, CALLS):
                if self.activity is not None:
                    self.activity.talk(tg, call, False)
            log.info("FAKE Zyklus: alle beendet")

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        self._set_state("getrennt", "Getrennt")

    def reconfigure(self, cfg: C.Config) -> None:
        log.info("FAKE reconfigure: callsign=%s servers=%s", cfg.callsign, cfg.servers)
        self.cfg = cfg
        self._monitor = list(cfg.monitor_tgs)
        self.server = cfg.servers[0] if cfg.servers else ""
        self._tasks.append(asyncio.get_running_loop().create_task(self._login()))

    def select_tg(self, tg: int) -> None:
        log.info("FAKE select_tg(%s)", tg)
        if tg != self.current_tg:
            self.talker = None
        self.current_tg = tg
        if tg in self._talkers:
            self.talker = {"tg": tg, "callsign": self._talkers[tg]}

    def set_monitor(self, tgs: List[int]) -> None:
        log.info("FAKE set_monitor(%s)", tgs)
        self._monitor = list(tgs)

    def send_audio(self, pcm20ms: bytes) -> None:
        now = time.monotonic()
        last = getattr(self, "_last_tx", None)
        if last is not None and self._sent and now - last > 0.1:
            log.warning("FAKE send_audio: Lücke %.0f ms vor Rahmen %d", (now - last) * 1000,
                        self._sent + 1)
        self._last_tx = now
        self._sent += 1
        if self.tx_profile == "sstv" and self.current_tg in self.SSTV_TGS:
            self._tx_tg = self.current_tg
            self._tx_rec.append(bytes(pcm20ms))
        if self._sent == 1 or self._sent % 50 == 0:
            log.info("FAKE send_audio: %d Bytes (Rahmen Nr. %d)", len(pcm20ms), self._sent)

    def end_tx(self) -> None:
        log.info("FAKE end_tx (insgesamt %d Rahmen)", self._sent)
        self._sent = 0
        rec, self._tx_rec = self._tx_rec, []
        tg = getattr(self, "_tx_tg", self.SSTV_TG)
        if len(rec) > 50:
            # Echo der eigenen SSTV-Sendung nach 3 s (nur Testbetrieb)
            log.info("FAKE SSTV-Echo in 3 s (%d Rahmen)", len(rec))
            asyncio.get_running_loop().call_later(
                3.0, lambda: asyncio.ensure_future(
                    self._talk(tg, self.echo_call, 0, b"".join(rec))))

    def set_tx_profile(self, profile: str) -> None:
        if profile not in ("voice", "sstv"):
            raise ValueError(profile)
        log.info("FAKE set_tx_profile(%s)", profile)
        self.tx_profile = profile

    # Simulation
    def _emit(self, name: str, data: Dict[str, Any]) -> None:
        try:
            self._on_event(name, data)
        except Exception:
            log.exception("Ereignis %s fehlgeschlagen", name)

    def _set_state(self, state: str, text: str) -> None:
        self.state = state
        self.status_text = text
        self._emit("state", {"state": state, "text": text})

    async def _login(self) -> None:
        self._set_state("verbinde", "Verbinde mit %s …" % self.server)
        await asyncio.sleep(0.8)
        self._set_state("verbunden", "Verbunden mit %s (Fake)" % self.server)

    async def _simulate(self, idx: int, first_delay: float) -> None:
        pools = [lambda: list(dict.fromkeys(self._monitor + [self.current_tg])),
                 lambda: [2622, 91, 9, 262, 8, 20]]
        await asyncio.sleep(first_delay)
        while True:
            tg = random.choice(pools[idx]())
            if self.sstv_demo and tg in self.SSTV_TGS:
                await asyncio.sleep(1.0)   # SSTV-TG nur für Bilder
                continue
            if tg in self._talkers:
                await asyncio.sleep(1.0)
                continue
            call = random.choice(CALLS)
            dur = random.uniform(3.0, 7.0)
            await self._talk(tg, call, dur)
            await asyncio.sleep(random.uniform(2.0, 6.0))

    async def _sstv_loop(self) -> None:
        await asyncio.sleep(15.0)
        while True:
            while self.sstv_tg in self._talkers:
                await asyncio.sleep(1.0)
            log.info("FAKE SSTV-Demobild auf TG %d", self.sstv_tg)
            demo = self.sstv_demo
            await self._talk(self.sstv_tg, "DL1ABC", 0, demo)
            if self.sstv_factory is not None:
                self.sstv_demo = await asyncio.to_thread(self.sstv_factory)
            await asyncio.sleep(len(demo) / 2 / RATE + 30.0)   # Pause: Dauer der Demo + 30 s

    async def _sstv_other_loop(self) -> None:
        """Sprecher auf der SSTV-TG, auf der gerade nicht gehört wird („andere TG“-Hinweis)."""
        await asyncio.sleep(8.0)
        while True:
            other = [t for t in self.SSTV_TGS if t != self.current_tg]
            tg = other[0] if len(other) == 1 else self.SSTV_TGS[1]
            if tg not in self._talkers:
                log.info("FAKE Sprecher auf TG %d", tg)
                await self._talk(tg, "DL2XYZ", 12.0)
            await asyncio.sleep(25.0)

    async def _talk(self, tg: int, call: str, dur: float, pcm: Optional[bytes] = None) -> None:
        frames = [pcm[i:i + 640] for i in range(0, len(pcm) - 639, 640)] if pcm else None
        if frames:
            dur = len(frames) * 0.02
        heard = tg in self._monitor or tg == self.current_tg
        self._talkers[tg] = call
        if self.activity is not None:
            self.activity.talk(tg, call, True)
        if heard:
            if tg == self.current_tg:
                self.talker = {"tg": tg, "callsign": call}
            self._emit("talker_start", {"tg": tg, "callsign": call})
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        n = 0
        try:
            while loop.time() - t0 < dur:
                # wie der echte Reflektor: Ton nur für die gewählte TG
                if tg == self.current_tg and self.state == "verbunden":
                    if frames:
                        if n < len(frames):
                            self._emit("audio", {"pcm": frames[n]})
                    else:
                        self._emit("audio", {"pcm": tone_frame(n)})
                n += 1
                await asyncio.sleep(max(0.0, t0 + n * 0.02 - loop.time()))
        finally:
            self._talkers.pop(tg, None)
            if self.talker is not None and self.talker.get("tg") == tg:
                self.talker = None
            if self.activity is not None:
                self.activity.talk(tg, call, False)
            if heard:
                self._emit("talker_stop", {"tg": tg, "callsign": call})


def easypal_demo(callsign: str = "DL1ABC") -> bytes:
    """EasyPal-Demo (HamDRM): Testbild 320×240 als JPEG (Qualität 0,7, Pillow), über drm-tx.js encodeFile mit dem
    Standardprofil und RS2 zu PCM 16 kHz. Nur lokal (Fake-Reflektor), es wird nichts gesendet."""
    import io

    from PIL import Image

    from tests import drm_js
    from tests.sstv_js import test_image

    im = Image.frombytes("RGBA", (320, 240), test_image(320, 240)).convert("RGB")
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=70)
    data = buf.getvalue()
    pcm = drm_js.run_drm_bytes(
        "const d = Buffer.from(%s, 'hex');"
        "const e = FMNW_DRM_TX.encodeFile(Uint8Array.from(d), FMNW_DRM_TX.fileName(%s, Date.now()),"
        " { profile: FMNW_DRM_TX.PROFILE_DEFAULT, rs: FMNW_DRM_TX.RS_DEFAULT, callsign: %s });"
        "outBytes(e.pcm);" % (json.dumps(data.hex()), json.dumps(callsign), json.dumps(callsign)))
    log.info("EasyPal-Demo: JPEG %d Byte, %.0f s", len(data), len(pcm) / 2 / RATE)
    return pcm


# --- Einrichtung -------------------------------------------------------------

def make_cert(tls_dir: Path) -> None:
    crt, key = tls_dir / "server.crt", tls_dir / "server.key"
    if crt.exists() and key.exists():
        return
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    k = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "FMNetWeb Dev")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(name).issuer_name(name)
            .public_key(k.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=365))
            .add_extension(x509.SubjectAlternativeName([
                x509.DNSName("localhost"),
                x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), critical=False)
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .sign(k, hashes.SHA256()))
    tls_dir.mkdir(parents=True, exist_ok=True)
    crt.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (tls_dir / "ca.crt").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    key.write_bytes(k.private_bytes(serialization.Encoding.PEM,
                                    serialization.PrivateFormat.PKCS8,
                                    serialization.NoEncryption()))


DEV_CALLSIGN = "DF6AX"   # --callsign: z. B. Beispielrufzeichen für Screenshots


def write_config(path: Path, port: int, password: bool = True) -> None:
    # Vorhandenen Hash behalten, damit Browser-Sitzungen einen Neustart überleben.
    pw_hash = C.load(path).web_password_hash if path.exists() else ""
    if not password:
        pw_hash = ""
    elif not C.check_password("test", pw_hash):
        pw_hash = C.hash_password("test")
    # Absichtlich nicht auflösbare Servernamen: der Dev-Server verbindet sich nie
    # mit dem echten FM-Funknetz (DevReflector ist rein im Speicher).
    cfg = C.Config(servers=["fake-1.invalid", "fake-2.invalid"],
                   callsign=DEV_CALLSIGN, auth_key="dev", web_port=port, ca_port=8080,
                   locator="JO51ax",
                   monitor_tgs=[262, 2622, 9990], favorite_tgs=[262, 91, 9990],
                   web_password_hash=pw_hash)
    C.save(cfg, path)


async def serve(host: str, port: int, dev_dir: Path = DEV_DIR,
                password: bool = True) -> None:
    data_dir = dev_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    tgdb = data_dir / "tgdb.json"
    if not tgdb.exists():
        shutil.copy(ROOT / "tests" / "data" / "tgdb.sample.json", tgdb)
    cfg_path = dev_dir / "dev.json"
    write_config(cfg_path, port, password)
    make_cert(dev_dir)

    holder: Dict[str, DevActivity] = {}

    def activity_factory(on_change: Any, on_lh: Any) -> DevActivity:
        a = DevActivity(on_change, on_lh)
        holder["a"] = a
        DevReflector.activity = a
        return a

    station = Station(cfg_path, data_dir, DevReflector,
                      activity_factory=activity_factory, tgnames_factory=DevTgNames,
                      aprs_factory=DevAprs, stations_factory=DevStations)
    now = time.time()
    # Beispiel-Einträge für „Zuletzt gehört“ (direkt, ohne Netz)
    holder["a"]._lastheard = [
        {"tg": 262, "call": "DL1ABC", "ts": now - 120, "duration": 42.0},
        {"tg": 2622, "call": "DO7XY", "ts": now - 300, "duration": 8.0},
        {"tg": 9, "call": "DB0ZZ", "ts": now - 900, "duration": 75.0},
    ]

    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.load_cert_chain(str(dev_dir / "server.crt"), str(dev_dir / "server.key"))
    # Update-Status (F7): Datei im Dev-Verzeichnis statt /run/fmnetweb – zum
    # Ausprobieren der Anzeige z. B. {"state": "available", "remote": "1.0.1", …}
    # hineinschreiben. Anforderungen landen in data/update-request-*.
    runner = web.AppRunner(make_app(station, station.cfg,
                                    restart=lambda: log.info("FAKE Neustart"),
                                    update_status_path=dev_dir / "update-status.json",
                                    build_file=dev_dir / "BUILD"))
    await runner.setup()
    await station.start()
    await web.TCPSite(runner, host, port, ssl_context=ctx).start()
    log.info("Dev-Server: https://%s:%d  (%s)", host, port,
             "Passwort: test" if password else "ohne Passwort")
    try:
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()
        await station.stop()


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8443)
    p.add_argument("--dir", default=str(DEV_DIR),
                   help="Verzeichnis für Zertifikat, dev.json und Daten")
    p.add_argument("--no-password", action="store_true",
                   help="ohne Web-Passwort starten (offene Seite)")
    p.add_argument("--cycle", action="store_true",
                   help="statt Zufalls-Sprechern: „Jetzt aktiv“ zyklisch 0 → 6 → 0 (Layout-Test)")
    p.add_argument("--sstv", action="store_true",
                   help="ein Demobild auf TG 26599, danach Pause (Dauer + 30 s; braucht node), dazu ab und zu "
                        "ein Sprecher auf TG 265990")
    p.add_argument("--sstv-mode", default="robot36",
                   help="Modus des Demobilds (z. B. pd120, scottie1, martin1, easypal), Standard robot36")
    p.add_argument("--sstv-demo-tg", type=int, default=26599, choices=(26599, 265990),
                   help="TG des Demobilds, Standard 26599")
    p.add_argument("--callsign", default="DF6AX",
                   help="eigenes Rufzeichen im Testbetrieb (Screenshots: Beispielrufzeichen)")
    p.add_argument("--echo-call", default="DL1ABC-ECHO",
                   help="Rufzeichen, unter dem das SSTV-Echo zurückkommt")
    args = p.parse_args()
    DevReflector.echo_call = args.echo_call
    global DEV_CALLSIGN
    DEV_CALLSIGN = args.callsign
    DevReflector.cycle = args.cycle
    if args.sstv:
        if args.sstv_mode == "easypal":
            DevReflector.sstv_demo = easypal_demo("DL1ABC")
            DevReflector.sstv_factory = staticmethod(lambda: easypal_demo("DL1ABC"))
        else:
            from tests.sstv_js import run_js_bytes
            DevReflector.sstv_demo = run_js_bytes("outBytes(enc(%r));" % args.sstv_mode, "modes", "enc")
        DevReflector.sstv_tg = args.sstv_demo_tg
        DevReflector.sstv_other = True
    password = not args.no_password
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        asyncio.run(serve(args.host, args.port, Path(args.dir), password))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

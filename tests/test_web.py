from __future__ import annotations

import asyncio
import base64
import json
import plistlib
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import aiohttp
import pytest
from aiohttp.test_utils import TestClient, TestServer

from fmnetweb import config as C
from fmnetweb.app import Station
from fmnetweb.web import make_app, make_ca_app

PASSWORD = "funk123"
PW_HASH = C.hash_password(PASSWORD)
FRAME = b"\x01\x02" * 320  # 640 Bytes


class Clock:
    def __init__(self, t: float = 1000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


class FakeReflector:
    def __init__(self, cfg: C.Config, on_event: Callable[[str, Dict[str, Any]], None],
                 **_kw: Any) -> None:
        self.cfg = cfg
        self.on_event = on_event
        self.state = "verbunden"
        self.status_text = "Verbunden mit test"
        self.server = cfg.servers[0]
        self.current_tg = cfg.default_tg
        self.talker: Optional[Dict[str, Any]] = None
        self.opus_available = True
        self.selected: List[int] = []
        self.sent: List[bytes] = []
        self.end_tx_calls = 0
        self.reconfigured: List[C.Config] = []
        self.info_updates: List[C.Config] = []
        self.monitor = list(cfg.monitor_tgs)
        self.started = False
        self.tx_profile = "voice"
        self.tx_profiles: List[str] = []

    async def start(self) -> None:
        self.started = True

    async def stop(self) -> None:
        self.started = False

    def reconfigure(self, cfg: C.Config) -> None:
        self.reconfigured.append(cfg)
        self.cfg = cfg

    def update_info(self, cfg: C.Config) -> None:
        self.info_updates.append(cfg)
        self.cfg = cfg

    def select_tg(self, tg: int) -> None:
        self.selected.append(tg)
        if tg != self.current_tg:
            self.talker = None
        self.current_tg = tg

    def set_monitor(self, tgs: List[int]) -> None:
        self.monitor = list(tgs)

    def send_audio(self, pcm: bytes) -> None:
        self.sent.append(pcm)

    def end_tx(self) -> None:
        self.end_tx_calls += 1

    def set_tx_profile(self, profile: str) -> None:
        if profile not in ("voice", "sstv"):
            raise ValueError(profile)
        self.tx_profile = profile
        self.tx_profiles.append(profile)

    def emit(self, name: str, data: Dict[str, Any]) -> None:
        if name == "talker_start" and data["tg"] == self.current_tg:
            self.talker = dict(data)
        if name == "talker_stop" and self.talker and self.talker["tg"] == data["tg"]:
            self.talker = None
        if name == "state":
            self.state = data["state"]
            self.status_text = data["status_text"]
        self.on_event(name, data)


class FakeAprs:
    """Ersetzt AprsBeacon – keine Verbindung zu APRS-IS."""

    def __init__(self, cfg_getter, status_getter=None, **_kw: Any) -> None:
        self.cfg_getter = cfg_getter
        self.status_getter = status_getter
        self.running = False
        self.triggers = 0
        self.last_ok_ts: Optional[float] = None
        self.last_error = ""

    async def start(self) -> None:
        self.running = True

    async def stop(self) -> None:
        self.running = False

    def trigger(self) -> None:
        self.triggers += 1

    def status(self) -> Dict[str, Any]:
        return {"enabled": C.aprs_active(self.cfg_getter()),
                "last_ok_ts": self.last_ok_ts, "last_error": self.last_error}


class FakeActivity:
    def __init__(self, on_change, on_lastheard, clock=None, **_kw):
        self.on_change = on_change
        self.on_lastheard = on_lastheard
        self.items: List[dict] = []
        self.lh: List[dict] = []
        self.running = False
        self.endpoints: List[tuple] = []
        self.starts = 0

    def add_handler(self, prefix, fn) -> None:
        pass

    def set_endpoints(self, host, port) -> bool:
        ep = (host, port)
        if self.endpoints and self.endpoints[-1] == ep:
            return False
        self.endpoints.append(ep)
        return True

    async def start(self) -> None:
        self.running = True
        self.starts += 1

    async def stop(self) -> None:
        self.running = False

    def active(self) -> List[dict]:
        return [dict(e) for e in self.items]

    def lastheard(self) -> List[dict]:
        return [dict(e) for e in self.lh]


class FakeNames:
    def __init__(self, cache_path: Path) -> None:
        self.cache_path = cache_path
        self.names = {262: "Deutschland", 91: "Weltweit", 9990: "Echotest"}
        self.refreshed = 0
        self.loaded = 0

    def load_cache(self) -> None:
        self.loaded += 1

    def name(self, tg: int) -> str:
        return self.names.get(tg, "")

    def all(self):
        return sorted(self.names.items())

    async def refresh(self) -> bool:
        self.refreshed += 1
        return True


class FakeStations:
    """Ersetzt StationDirectory – kein Abruf der Reflektor-Statusseiten."""

    def __init__(self, cache_path: Optional[Path] = None, on_update=None, **_kw: Any) -> None:
        self.cache_path = cache_path
        self.on_update = on_update
        self.running = False
        self.entries: Dict[str, Dict[str, Any]] = {
            "DL3AAA": {"name": "Anna", "location": "Lamspringe", "lat": 51.979167,
                       "lon": 10.041667, "locator": "JO51ax", "sw": "SvxLink 1.9.99.36"},
            "DL7QQ": {"name": "Quentin", "location": "", "lat": None, "lon": None,
                      "locator": ""},
            "DF6AX-iOS": {"name": "Frank", "location": "Berlin", "lat": 52.52,
                          "lon": 13.405, "locator": "JO62qm"},
        }

    async def start(self) -> None:
        self.running = True

    async def stop(self) -> None:
        self.running = False

    def lookup(self, call: str) -> Optional[Dict[str, Any]]:
        return self.entries.get(call)

    def attach(self, hub: Any) -> None:
        self.hub = hub

    def set_tg(self, tg: Any, own: str = "") -> None:
        self.tg = tg

    ticks: List[Any] = []

    def tick(self, watching: bool, calm: bool = True) -> None:
        self.ticks = [(watching, calm)]

    refreshed = 0

    def refresh_soon(self) -> None:
        self.refreshed += 1

    is_known = True

    def known(self, tg: Any) -> bool:
        return self.is_known

    mons: Dict[str, int] = {}

    def listeners(self, tg: int) -> List[str]:
        return sorted(c for c, t in self.mons.items() if t == tg)

    wanted: List[str] = []

    def want(self, calls: Any) -> None:
        self.wanted = list(self.wanted) + [c for c in calls if c]

    revision = 0
    online_calls: Dict[str, Any] = {}
    heard_calls: List[Any] = []

    def occ_age(self) -> Optional[float]:
        return 30.0 if self.is_known else None

    def online(self) -> Dict[str, Any]:
        return dict(self.online_calls)

    def heard(self, call: str, tg: int) -> None:
        self.heard_calls = self.heard_calls + [(call, tg)]

    tgs: Dict[str, int] = {}

    def on_tg(self, tg: int) -> List[str]:
        return sorted(c for c, t in self.tgs.items() if t == tg)


def base_cfg(**over: Any) -> C.Config:
    cfg = C.Config(callsign="DL1ABC-APP", auth_key="geheim-key", default_tg=262,
                   monitor_tgs=[262, 9990], favorite_tgs=[262, 91, 9990],
                   web_port=8443, ca_port=8080, web_password_hash=PW_HASH,
                   sstv_auto_rx=True, sstv_auto_rx_closed=True, api_require_password=False)
    for k, v in over.items():
        setattr(cfg, k, v)
    return cfg


class Env:
    def __init__(self, tmp_path: Path, **cfg_over: Any) -> None:
        self.tmp = tmp_path
        self.cfg_path = tmp_path / "config.json"
        self.data_dir = tmp_path / "data"
        C.save(base_cfg(**cfg_over), self.cfg_path)
        self.clock = Clock()
        self.restarts: List[int] = []
        self.client: Optional[TestClient] = None
        self.cookie = ""

    async def start(self, login_delay: float = 0.0) -> "Env":
        self.station = Station(self.cfg_path, self.data_dir,
                               reflector_factory=FakeReflector,
                               activity_factory=FakeActivity,
                               tgnames_factory=FakeNames,
                               aprs_factory=FakeAprs,
                               stations_factory=FakeStations,
                               clock=self.clock)
        await self.station.start()
        self.refl: FakeReflector = self.station.reflector
        app = make_app(self.station, self.station.cfg,
                       restart=lambda: self.restarts.append(1),
                       restart_delay=0.05, login_delay=login_delay)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        return self

    async def close(self) -> None:
        if self.client is not None:
            await self.client.close()
        await self.station.stop()

    async def login(self) -> str:
        r = await self.client.post("/login", data={"password": PASSWORD},
                                   allow_redirects=False)
        assert r.status == 302
        self.cookie = r.cookies["fmnw"].value
        return self.cookie

    @property
    def auth(self) -> Dict[str, str]:
        return {"Cookie": "fmnw=" + self.cookie}

    async def ws(self) -> aiohttp.ClientWebSocketResponse:
        if not self.cookie:
            await self.login()
        return await self.client.ws_connect("/ws", headers=self.auth)


@pytest.fixture
async def env(tmp_path):
    e = Env(tmp_path)
    await e.start()
    yield e
    await e.close()


async def recv_json(ws, pred: Callable[[dict], bool], timeout: float = 2.0) -> dict:
    async def run() -> dict:
        while True:
            msg = await ws.receive()
            if msg.type == aiohttp.WSMsgType.TEXT:
                d = json.loads(msg.data)
                if pred(d):
                    return d
            elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED,
                              aiohttp.WSMsgType.ERROR):
                raise AssertionError("WebSocket geschlossen")
    return await asyncio.wait_for(run(), timeout)


async def recv_bytes(ws, timeout: float = 1.0) -> Optional[bytes]:
    """Nächste Binärnachricht oder None bei Zeitablauf."""
    async def run() -> bytes:
        while True:
            msg = await ws.receive()
            if msg.type == aiohttp.WSMsgType.BINARY:
                return msg.data
            if msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED,
                            aiohttp.WSMsgType.ERROR):
                raise AssertionError("WebSocket geschlossen")
    try:
        return await asyncio.wait_for(run(), timeout)
    except asyncio.TimeoutError:
        return None


async def wait_for(cond: Callable[[], bool], timeout: float = 1.0) -> bool:
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while loop.time() < end:
        if cond():
            return True
        await asyncio.sleep(0.01)
    return cond()


def is_state(d: dict) -> bool:
    return d.get("type") == "state"


# --- Login ------------------------------------------------------------------

async def test_requires_login(env):
    r = await env.client.get("/", allow_redirects=False)
    assert r.status == 302
    assert r.headers["Location"] == "/login"
    r = await env.client.get("/settings", allow_redirects=False)
    assert r.status == 302
    r = await env.client.get("/ws")
    assert r.status == 401
    r = await env.client.get("/api/settings")
    assert r.status == 401
    r = await env.client.get("/", headers={"Cookie": "fmnw=123.abc"},
                             allow_redirects=False)
    assert r.status == 302
    r = await env.client.get("/login")
    assert r.status == 200
    assert 'name="password"' in await r.text()


async def test_login_sets_cookie(env):
    r = await env.client.post("/login", data={"password": "falsch"},
                              allow_redirects=False)
    assert r.status != 302
    assert "fmnw" not in r.cookies
    assert "Falsches Passwort" in await r.text()

    r = await env.client.post("/login", data={"password": PASSWORD},
                              allow_redirects=False)
    assert r.status == 302
    assert r.headers["Location"] == "/"
    sc = r.headers["Set-Cookie"]
    assert sc.startswith("fmnw=")
    assert "HttpOnly" in sc
    assert "Secure" in sc
    assert "SameSite=Strict" in sc
    assert "Max-Age=2592000" in sc
    morsel = r.cookies["fmnw"]
    token = morsel.value
    exp, sig = token.split(".")
    assert int(exp) > 0 and len(sig) == 64

    r = await env.client.get("/", headers={"Cookie": "fmnw=" + token},
                             allow_redirects=False)
    assert r.status == 200
    assert "<html" in (await r.text()).lower()
    r = await env.client.get("/settings", headers={"Cookie": "fmnw=" + token})
    assert r.status == 200
    # Manipulierte Signatur wird abgewiesen
    bad = exp + "." + ("0" * 64)
    r = await env.client.get("/api/settings", headers={"Cookie": "fmnw=" + bad})
    assert r.status == 401


async def test_secret_file_created(env):
    secret = env.data_dir / "secret"
    assert secret.exists()
    assert len(secret.read_bytes()) == 32


async def test_open_access_without_password(tmp_path):
    e = Env(tmp_path, web_password_hash="")
    await e.start()
    try:
        r = await e.client.get("/", allow_redirects=False)
        assert r.status == 200
        r = await e.client.get("/settings", allow_redirects=False)
        assert r.status == 200
        r = await e.client.get("/api/settings")
        assert r.status == 200
        assert (await r.json())["web_password_set"] is False
        r = await e.client.get("/login", allow_redirects=False)
        assert r.status == 302 and r.headers["Location"] == "/"
        r = await e.client.post("/login", data={"password": ""}, allow_redirects=False)
        assert r.status == 302 and r.headers["Location"] == "/"
        assert "fmnw" not in r.cookies
        ws = await e.client.ws_connect("/ws")
        st = await recv_json(ws, is_state)
        assert st["callsign"] == "DL1ABC-APP"
        await ws.close()
    finally:
        await e.close()


async def test_set_password_requires_login_and_keeps_setter(tmp_path):
    e = Env(tmp_path, web_password_hash="")
    await e.start()
    try:
        r = await e.client.post("/api/settings", json={"web_password": "abc"})
        assert r.status == 400
        assert "web_password" in (await r.json())["errors"]
        assert e.station.cfg.web_password_hash == ""

        r = await e.client.post("/api/settings", json={"web_password": "neu-geheim"})
        assert r.status == 200
        cookie = r.cookies["fmnw"].value          # Setzer bleibt angemeldet
        assert C.check_password("neu-geheim", C.load(e.cfg_path).web_password_hash)
        # sofort wirksam: ohne Cookie Login nötig
        r = await e.client.get("/", allow_redirects=False,
                               headers={"Cookie": "fmnw=x"})
        assert r.status == 302 and r.headers["Location"] == "/login"
        r = await e.client.get("/api/settings", headers={"Cookie": "fmnw=x"})
        assert r.status == 401
        r = await e.client.get("/api/settings", headers={"Cookie": "fmnw=" + cookie})
        assert r.status == 200
        assert (await r.json())["web_password_set"] is True
        r = await e.client.post("/login", data={"password": "neu-geheim"},
                                allow_redirects=False)
        assert r.status == 302 and "fmnw" in r.cookies
        # leeres Feld lässt das Passwort unverändert
        h = e.station.cfg.web_password_hash
        r = await e.client.post("/api/settings", json={"web_password": ""},
                                headers={"Cookie": "fmnw=" + cookie})
        assert r.status == 200 and "fmnw" not in r.cookies
        assert e.station.cfg.web_password_hash == h

        # Schutz entfernen -> wieder offen
        r = await e.client.post("/api/settings", json={"web_password_clear": True},
                                headers={"Cookie": "fmnw=" + cookie})
        assert r.status == 200
        assert C.load(e.cfg_path).web_password_hash == ""
        r = await e.client.get("/", allow_redirects=False, headers={"Cookie": "fmnw=x"})
        assert r.status == 200
    finally:
        await e.close()


async def test_password_change_closes_open_websockets(tmp_path):
    e = Env(tmp_path, web_password_hash="")
    await e.start()
    try:
        ws = await e.client.ws_connect("/ws")
        await recv_json(ws, is_state)
        ws2 = await e.client.ws_connect("/ws")
        await recv_json(ws2, is_state)
        r = await e.client.post("/api/settings", json={"web_password": "neu-geheim"})
        assert r.status == 200
        cookie = r.cookies["fmnw"].value

        async def closed(sock) -> aiohttp.WSMessage:
            while True:
                msg = await sock.receive()
                if msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED,
                                aiohttp.WSMsgType.ERROR):
                    return msg
        for sock in (ws, ws2):
            await asyncio.wait_for(closed(sock), 2.0)
            assert sock.closed
            assert sock.close_code == 4001
        # Wiederverbinden ohne Cookie: abgewiesen
        r = await e.client.get("/ws")
        assert r.status == 401
        with pytest.raises(aiohttp.WSServerHandshakeError) as exc:
            await e.client.ws_connect("/ws")
        assert exc.value.status == 401
        # mit dem neuen Cookie des ändernden Browsers: erlaubt
        ws3 = await e.client.ws_connect("/ws", headers={"Cookie": "fmnw=" + cookie})
        await recv_json(ws3, is_state)
        await ws3.close()
    finally:
        await e.close()


async def test_ws_rejects_foreign_origin(tmp_path):
    e = Env(tmp_path, web_password_hash="")
    await e.start()
    try:
        with pytest.raises(aiohttp.WSServerHandshakeError) as exc:
            await e.client.ws_connect("/ws", headers={"Origin": "https://boese.example"})
        assert exc.value.status == 403
        ws = await e.client.ws_connect(
            "/ws", headers={"Origin": "http://%s:%d" % (e.client.host, e.client.port)})
        await recv_json(ws, is_state)
        await ws.close()
    finally:
        await e.close()


async def test_api_post_rejects_foreign_origin(tmp_path):
    e = Env(tmp_path, web_password_hash="")
    await e.start()
    try:
        r = await e.client.post("/api/settings", json={"default_tg": 91},
                                headers={"Origin": "https://boese.example"})
        assert r.status == 403
        assert e.station.cfg.default_tg == 262
        r = await e.client.post("/api/test", headers={"Origin": "https://boese.example"})
        assert r.status == 403
    finally:
        await e.close()


async def test_login_rate_limit(tmp_path):
    e = Env(tmp_path)
    await e.start(login_delay=0.3)
    try:
        loop = asyncio.get_running_loop()
        for _ in range(5):
            t0 = loop.time()
            await e.client.post("/login", data={"password": "x"},
                                allow_redirects=False)
        t0 = loop.time()
        r = await e.client.post("/login", data={"password": "x"},
                                allow_redirects=False)
        assert loop.time() - t0 >= 0.3
        assert r.status != 302
    finally:
        await e.close()


# --- Einstellungen ----------------------------------------------------------

async def test_settings_validation_errors(env):
    await env.login()
    before = env.cfg_path.read_bytes()
    r = await env.client.post("/api/settings", json={"default_tg": "abc"},
                              headers=env.auth)
    assert r.status == 400
    d = await r.json()
    assert d["ok"] is False
    assert "default_tg" in d["errors"]
    assert env.cfg_path.read_bytes() == before
    assert env.refl.reconfigured == []
    r = await env.client.post("/api/settings", data="kein json",
                              headers=env.auth)
    assert r.status == 400
    assert env.cfg_path.read_bytes() == before


async def test_settings_hides_auth_key(env):
    await env.login()
    r = await env.client.get("/api/settings", headers=env.auth)
    assert r.status == 200
    d = await r.json()
    assert "auth_key" not in d
    assert "web_password_hash" not in d
    assert d["auth_key_set"] is True
    assert d["callsign"] == "DL1ABC-APP"
    assert "geheim-key" not in json.dumps(d)


async def test_settings_save_applies(env):
    await env.login()
    r = await env.client.post("/api/settings", headers=env.auth, json={
        "default_tg": 91, "scan_hold_s": 30, "max_tx_s": 60,
        "monitor_tgs": "262, 91", "auth_key": ""})
    assert r.status == 200
    d = await r.json()
    assert d == {"ok": True}
    saved = C.load(env.cfg_path)
    assert saved.default_tg == 91
    assert saved.auth_key == "geheim-key"
    assert saved.web_password_hash == PW_HASH
    assert len(env.refl.reconfigured) == 1
    assert env.station.scanner.hold_s == 30
    assert env.station.scanner.monitor_tgs == [262, 91]
    assert env.station.txguard.max_tx_s == 60
    assert env.station.recordings.max_files == 20
    assert env.station.cfg.default_tg == 91
    await asyncio.sleep(0.15)
    assert env.restarts == []


async def test_settings_port_change_redirects_and_restarts(env):
    await env.login()
    r = await env.client.post("/api/settings", headers=env.auth,
                              json={"web_port": 9443})
    assert r.status == 200
    d = await r.json()
    assert d["ok"] is True
    assert d["redirect"].startswith("https://")
    assert d["redirect"].endswith(":9443/settings")
    assert C.load(env.cfg_path).web_port == 9443
    assert await wait_for(lambda: env.restarts == [1], 1.0)


async def test_api_test_connection(env):
    await env.login()
    r = await env.client.post("/api/test", headers=env.auth)
    assert r.status == 200
    assert await r.json() == {"state": "verbunden",
                              "status_text": "Verbunden mit test"}


async def test_api_test_waits_for_result(env):
    await env.login()
    env.refl.state, env.refl.status_text = "fehler", "Server nicht erreichbar"

    def reconf(cfg):
        env.refl.reconfigured.append(cfg)
        loop = asyncio.get_running_loop()
        loop.call_later(0.05, env.refl.emit, "state",
                        {"state": "verbinde", "status_text": "Verbinde …",
                         "server": "x"})
        loop.call_later(0.1, env.refl.emit, "state",
                        {"state": "verbunden", "status_text": "Verbunden mit x",
                         "server": "x"})
    env.refl.reconfigure = reconf
    r = await env.client.post("/api/test", headers=env.auth)
    assert await r.json() == {"state": "verbunden",
                              "status_text": "Verbunden mit x"}


# --- WebSocket --------------------------------------------------------------

async def test_ws_initial_snapshot(env):
    env.station.activity.items = [{"tg": 9990, "call": "DL2XYZ", "since": 5.0}]
    ws = await env.ws()
    st = await recv_json(ws, is_state)
    for key in ("state", "status_text", "server", "callsign", "tg", "tg_name",
                "talker", "tx", "scan", "monitor", "favorites", "rx_buffer_ms"):
        assert key in st
    assert st["tg"] == 262 and st["tg_name"] == "Deutschland"
    assert st["callsign"] == "DL1ABC-APP"
    assert st["tx"] == {"active": False, "owner_is_me": False,
                        "elapsed_s": 0.0, "max_s": 180}
    assert st["talker"] is None
    act = await recv_json(ws, lambda d: d.get("type") == "active")
    assert act["items"] == [{"tg": 9990, "tg_name": "Echotest", "call": "DL2XYZ",
                             "since": 5.0, "name": "", "location": "",
                             "distance_km": None}]
    await ws.close()


async def test_tgnames_refreshed_at_start(env):
    assert await wait_for(lambda: env.station.tgnames.refreshed >= 1)
    assert env.station.tgnames.cache_path == env.data_dir / "tgdb.json"


async def test_ws_active_and_lastheard_enriched(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    env.station.activity.on_change([{"tg": 91, "call": "DL3AAA", "since": 7.0}])
    act = await recv_json(ws, lambda d: d.get("type") == "active"
                          and d["items"] != [])
    assert act["items"][0]["tg_name"] == "Weltweit"
    env.station.activity.on_lastheard([{"tg": 262, "call": "DL3AAA", "ts": 8.0,
                                        "duration": 3.0}])
    lh = await recv_json(ws, lambda d: d.get("type") == "lastheard"
                         and d["items"] != [])
    assert lh["items"][0]["call"] == "DL3AAA"
    assert lh["items"][0]["tg_name"] == "Deutschland"
    await ws.close()


async def test_ws_talker_in_state(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    env.refl.emit("talker_start", {"tg": 262, "callsign": "DL7QQ"})
    st = await recv_json(ws, lambda d: is_state(d) and d["talker"] is not None)
    elapsed = st["talker"].pop("elapsed_s")
    assert isinstance(elapsed, float) and 0 <= elapsed < 5
    assert st["talker"] == {"call": "DL7QQ", "tg": 262, "name": "Quentin",
                            "location": "", "distance_km": None, "sw": ""}
    env.refl.emit("talker_stop", {"tg": 262, "callsign": "DL7QQ"})
    st = await recv_json(ws, lambda d: is_state(d) and d["talker"] is None)
    await ws.close()


async def test_ws_select_tg_calls_reflector_and_pauses_scan(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await ws.send_json({"cmd": "scan", "enabled": True})
    st = await recv_json(ws, lambda d: is_state(d) and d["scan"]["enabled"])
    assert env.station.scanner.enabled is True
    await ws.send_json({"cmd": "select_tg", "tg": 91})
    st = await recv_json(ws, lambda d: is_state(d) and d["tg"] == 91)
    assert env.refl.selected == [91]
    assert st["scan"]["enabled"] is False
    assert st["tg_name"] == "Weltweit"
    assert env.station.scanner.enabled is False
    await ws.send_json({"cmd": "select_tg", "tg": "abc"})
    n = await recv_json(ws, lambda d: d.get("type") == "notice")
    assert "Talkgroup" in n["text"]
    assert env.refl.selected == [91]
    await ws.close()


async def test_scanner_jumps_on_monitor_talker(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await ws.send_json({"cmd": "scan", "enabled": True})
    await recv_json(ws, lambda d: is_state(d) and d["scan"]["enabled"])
    env.refl.emit("talker_start", {"tg": 9990, "callsign": "DL5ECHO"})
    st = await recv_json(ws, lambda d: is_state(d) and d["tg"] == 9990)
    assert env.refl.selected == [9990]
    assert st["scan"]["holding_tg"] == 9990
    st["talker"].pop("elapsed_s")
    assert st["talker"] == {"call": "DL5ECHO", "tg": 9990, "name": "",
                            "location": "", "distance_km": None, "sw": ""}
    await ws.close()


async def test_tg_step_wraps_favorites(env):
    env.refl.current_tg = 9990
    ws = await env.ws()
    await recv_json(ws, is_state)
    await ws.send_json({"cmd": "scan", "enabled": True})
    await recv_json(ws, lambda d: is_state(d) and d["scan"]["enabled"])
    await ws.send_json({"cmd": "tg_step", "dir": 1})
    await recv_json(ws, lambda d: is_state(d) and d["tg"] == 262)
    assert env.refl.selected == [262]
    assert env.station.scanner.enabled is False
    await ws.send_json({"cmd": "tg_step", "dir": -1})
    await recv_json(ws, lambda d: is_state(d) and d["tg"] == 9990)
    await ws.send_json({"cmd": "tg_step", "dir": -1})
    await recv_json(ws, lambda d: is_state(d) and d["tg"] == 91)
    assert env.refl.selected == [262, 9990, 91]
    await ws.close()


async def test_second_client_ptt_rejected(env):
    ws1 = await env.ws()
    ws2 = await env.ws()
    await recv_json(ws1, is_state)
    await recv_json(ws2, is_state)
    await ws1.send_json({"cmd": "ptt", "on": True})
    st = await recv_json(ws1, lambda d: is_state(d) and d["tx"]["active"])
    assert st["tx"]["owner_is_me"] is True
    st2 = await recv_json(ws2, lambda d: is_state(d) and d["tx"]["active"])
    assert st2["tx"]["owner_is_me"] is False
    await ws2.send_json({"cmd": "ptt", "on": True})
    n = await recv_json(ws2, lambda d: d.get("type") == "notice")
    assert "Es sendet bereits ein anderes Gerät" in n["text"]
    assert n.get("ptt_refused") is True  # Browser zeigt dann wieder Empfang
    assert env.station.txguard.owner is not None
    # Mikrofon-Ton nur vom Besitzer, nur 640 Bytes
    await ws2.send_bytes(FRAME)
    await ws1.send_bytes(b"\x00" * 100)
    await ws1.send_bytes(FRAME)
    assert await wait_for(lambda: len(env.refl.sent) == 1)
    await asyncio.sleep(0.05)
    assert env.refl.sent == [FRAME]
    await ws1.send_json({"cmd": "ptt", "on": False})
    await recv_json(ws1, lambda d: is_state(d) and not d["tx"]["active"])
    assert env.refl.end_tx_calls == 1
    await ws1.close()
    await ws2.close()


async def test_ws_close_stops_tx(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await ws.send_json({"cmd": "ptt", "on": True})
    await recv_json(ws, lambda d: is_state(d) and d["tx"]["active"])
    assert env.refl.end_tx_calls == 0
    await ws.close()
    # Uhr steht still: nur das Schließen kann die Sendung beenden
    assert await wait_for(lambda: env.refl.end_tx_calls == 1, 1.0)
    assert env.station.txguard.active is False


async def test_tx_watchdog_notice(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await ws.send_json({"cmd": "ptt", "on": True})
    await recv_json(ws, lambda d: is_state(d) and d["tx"]["active"])
    env.clock.t += 1.5
    n = await recv_json(ws, lambda d: d.get("type") == "notice")
    assert "kein Ton" in n["text"]
    assert env.refl.end_tx_calls == 1
    await ws.close()


async def test_ptt_release_no_notice(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await ws.send_json({"cmd": "ptt", "on": True})
    await recv_json(ws, lambda d: is_state(d) and d["tx"]["active"])
    await ws.send_json({"cmd": "ptt", "on": False})
    await recv_json(ws, lambda d: is_state(d) and not d["tx"]["active"])
    with pytest.raises(asyncio.TimeoutError):
        await recv_json(ws, lambda d: d.get("type") == "notice", timeout=0.3)
    await ws.close()


async def test_ptt_rejected_when_disconnected(env):
    env.refl.state = "fehler"
    ws = await env.ws()
    await recv_json(ws, is_state)
    await ws.send_json({"cmd": "ptt", "on": True})
    n = await recv_json(ws, lambda d: d.get("type") == "notice")
    assert "nicht verbunden" in n["text"].lower()
    assert n.get("ptt_refused") is True
    assert env.station.txguard.active is False
    # andere Fehler sind keine PTT-Ablehnung
    await ws.send_json({"cmd": "gibtsnicht"})
    n = await recv_json(ws, lambda d: d.get("type") == "notice")
    assert "ptt_refused" not in n
    await ws.close()


async def test_rx_audio_fanout_and_muted_during_tx(env):
    ws1 = await env.ws()
    ws2 = await env.ws()
    await recv_json(ws1, is_state)
    await recv_json(ws2, is_state)
    env.refl.emit("audio", {"pcm": FRAME})
    assert await recv_bytes(ws1) == FRAME
    assert await recv_bytes(ws2) == FRAME
    await ws1.send_json({"cmd": "ptt", "on": True})
    await recv_json(ws1, lambda d: is_state(d) and d["tx"]["active"])
    await recv_json(ws2, lambda d: is_state(d) and d["tx"]["active"])
    env.refl.emit("audio", {"pcm": FRAME})
    assert await recv_bytes(ws1, 0.3) is None
    assert await recv_bytes(ws2, 0.3) is None
    await ws1.send_json({"cmd": "ptt", "on": False})
    await recv_json(ws1, lambda d: is_state(d) and not d["tx"]["active"])
    env.refl.emit("audio", {"pcm": b"\x05" * 640})
    assert await recv_bytes(ws2) == b"\x05" * 640
    await ws1.close()
    await ws2.close()


async def test_rx_queue_bounded(env):
    q: asyncio.Queue = asyncio.Queue()
    env.station.subscribe(q)
    for i in range(30):
        env.refl.emit("audio", {"pcm": bytes([i]) * 640})
    items = []
    while not q.empty():
        items.append(q.get_nowait())
    frames = [x for x in items if isinstance(x, bytes)]
    assert len(items) <= 25
    assert frames[-1] == bytes([29]) * 640
    assert frames[0] != bytes([0]) * 640
    env.station.unsubscribe(q)


async def test_snapshot_owner_relative(env):
    st = env.station
    assert st.command("a", {"cmd": "ptt", "on": True}) is None
    assert st.snapshot("a")["tx"]["owner_is_me"] is True
    assert st.snapshot("b")["tx"]["owner_is_me"] is False
    assert st.snapshot()["tx"]["owner_is_me"] is False
    assert st.command("b", {"cmd": "ptt", "on": True}) == \
        "Es sendet bereits ein anderes Gerät"
    assert st.command("a", {"cmd": "gibtsnicht"})
    st.client_gone("a")
    assert st.txguard.active is False


# --- CA ---------------------------------------------------------------------

DER = b"\x30\x82\x01\x0a" + bytes(range(200))
PEM = ("-----BEGIN CERTIFICATE-----\n"
       + "\n".join(base64.b64encode(DER).decode()[i:i + 64]
                   for i in range(0, len(base64.b64encode(DER)), 64))
       + "\n-----END CERTIFICATE-----\n")


async def test_ca_download(tmp_path):
    ca = tmp_path / "ca.crt"
    ca.write_bytes(PEM.encode())
    async with TestClient(TestServer(make_ca_app(ca))) as client:
        r = await client.get("/")
        assert r.status == 200
        assert "/ca" in await r.text()
        r = await client.get("/ca")
        assert r.status == 200
        assert r.headers["Content-Type"].startswith("application/x-x509-ca-cert")
        assert "fmnetweb-ca.crt" in r.headers["Content-Disposition"]
        assert await r.read() == PEM.encode()

        r = await client.get("/ca.mobileconfig")
        assert r.status == 200
        assert r.headers["Content-Type"].startswith("application/x-apple-aspen-config")
        p = plistlib.loads(await r.read())
        assert p["PayloadType"] == "Configuration"
        assert p["PayloadIdentifier"] == "de.df6ax.fmnetweb.ca"
        inner = p["PayloadContent"][0]
        assert inner["PayloadType"] == "com.apple.security.root"
        assert inner["PayloadContent"] == DER
        uuid1 = p["PayloadUUID"]
        r = await client.get("/ca.mobileconfig")
        p2 = plistlib.loads(await r.read())
        assert p2["PayloadUUID"] == uuid1  # stabil
        assert p2["PayloadContent"][0]["PayloadUUID"] != uuid1


async def test_ca_missing(tmp_path):
    async with TestClient(TestServer(make_ca_app(tmp_path / "fehlt.crt"))) as client:
        r = await client.get("/ca")
        assert r.status == 404


def test_main_exits_without_cert(tmp_path, caplog):
    from fmnetweb.__main__ import main
    with pytest.raises(SystemExit) as ei:
        main(["--config", str(tmp_path / "c.json"), "--data", str(tmp_path / "d"),
              "--tls", str(tmp_path / "tls")])
    assert ei.value.code == 1
    assert "Zertifikat" in caplog.text


def test_check_token_rejects_garbage():
    from fmnetweb.web import check_token, make_token
    secret = b"s" * 32
    tok = make_token(secret, "h", 1000.0)
    assert check_token(secret, "h", tok, 1000.0)
    assert not check_token(secret, "anders", tok, 1000.0)
    assert not check_token(secret, "h", tok, 1000.0 + 31 * 24 * 3600)
    assert not check_token(secret, "h", "9999999999.äö", 1000.0)
    assert not check_token(secret, "h", "abc", 1000.0)


async def test_login_rate_limit_parallel(tmp_path, monkeypatch):
    """Parallele Fehlversuche laufen nacheinander und mit Abstand."""
    import threading
    real = C.check_password
    lock = threading.Lock()
    stats = {"cur": 0, "max": 0}

    def counting(pw, h):
        with lock:
            stats["cur"] += 1
            stats["max"] = max(stats["max"], stats["cur"])
        try:
            return real(pw, h)
        finally:
            with lock:
                stats["cur"] -= 1

    monkeypatch.setattr(C, "check_password", counting)
    e = Env(tmp_path)
    await e.start(login_delay=0.1)
    try:
        async def bad():
            r = await e.client.post("/login", data={"password": "x"},
                                    allow_redirects=False)
            return r.status
        assert all(s != 302 for s in await asyncio.gather(*[bad() for _ in range(5)]))
        assert stats["max"] == 1
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        n = 6
        statuses = await asyncio.gather(*[bad() for _ in range(n)])
        assert loop.time() - t0 >= (n - 1) * 0.1
        assert all(s != 302 for s in statuses)
        assert stats["max"] == 1
    finally:
        await e.close()


# --- F4: Stationsinfos und APRS ---------------------------------------------

async def test_station_info_change_resends_nodeinfo_without_reconnect(env):
    await env.login()
    r = await env.client.post("/api/settings", headers=env.auth, json={
        "qth": "Erndtebrück", "sysop": "Dirk", "website": "dj1jay.de",
        "lat": "51,0061", "lon": "8.210641"})
    assert r.status == 200, await r.text()
    assert env.refl.reconfigured == []
    assert len(env.refl.info_updates) == 1
    saved = C.load(env.cfg_path)
    assert saved.locator == "JO41ca"
    assert saved.lat == "51.006100"
    assert env.refl.info_updates[0].website == "dj1jay.de"


async def test_station_info_unchanged_no_resend(env):
    await env.login()
    r = await env.client.post("/api/settings", headers=env.auth, json={"max_tx_s": 60})
    assert r.status == 200
    assert env.refl.info_updates == [] and env.refl.reconfigured == []


async def test_settings_get_contains_new_fields_and_aprs_status(env):
    await env.login()
    r = await env.client.get("/api/settings", headers=env.auth)
    d = await r.json()
    for k in ("lat", "lon", "website", "aprs_enabled", "aprs_callsign",
              "aprs_interval_min", "aprs_comment", "aprs_symbol", "aprs_server",
              "sstv_auto_rx", "sstv_auto_rx_closed", "idle_s", "recordings_max", "api_enabled",
              "api_port", "api_require_password"):
        assert k in d, k
    assert d["aprs_status"] == {"enabled": False, "last_ok_ts": None, "last_error": ""}
    assert d["sstv_auto_rx"] is True
    assert d["sstv_auto_rx_closed"] is True
    assert d["idle_s"] == 120
    assert d["api_enabled"] is False
    assert d["api_port"] == 4242


async def test_settings_aprs_errors_per_field(env):
    await env.login()
    r = await env.client.post("/api/settings", headers=env.auth, json={
        "aprs_enabled": True, "aprs_symbol": "x", "lat": "95"})
    assert r.status == 400
    errors = (await r.json())["errors"]
    assert {"aprs_symbol", "lat"} <= set(errors)


async def test_aprs_started_triggered_and_in_snapshot(env):
    aprs = env.station.aprs
    assert isinstance(aprs, FakeAprs) and aprs.running
    assert env.station.snapshot()["aprs"] == {"enabled": False, "last_ok_ts": None,
                                              "last_error": ""}
    await env.login()
    r = await env.client.post("/api/settings", headers=env.auth, json={
        "aprs_enabled": True, "locator": "JO62qm"})
    assert r.status == 200, await r.text()
    assert aprs.triggers == 1
    assert env.station.snapshot()["aprs"]["enabled"] is True
    # Änderung ohne APRS-Bezug löst keine Meldung aus
    r = await env.client.post("/api/settings", headers=env.auth, json={"max_tx_s": 61})
    assert r.status == 200 and aprs.triggers == 1
    r = await env.client.post("/api/settings", headers=env.auth, json={"aprs_comment": "Neu"})
    assert r.status == 200 and aprs.triggers == 2
    # Station-Status liefert aktuelle TG für den Kommentar
    assert aprs.status_getter()["tg"] == env.refl.current_tg
    await env.station.stop()
    assert aprs.running is False
    await env.station.start()


async def test_station_default_aprs_factory_is_beacon(tmp_path):
    from fmnetweb.aprs import AprsBeacon
    C.save(base_cfg(), tmp_path / "c.json")
    st = Station(tmp_path / "c.json", tmp_path / "d", reflector_factory=FakeReflector,
                 activity_factory=FakeActivity, tgnames_factory=FakeNames)
    assert isinstance(st.aprs, AprsBeacon)


async def test_settings_roundtrip_keeps_callsign_case(env):
    await env.login()
    r = await env.client.post("/api/settings", headers=env.auth,
                              json={"callsign": "DF6AX-iOS"})
    assert r.status == 200, await r.text()
    assert C.load(env.cfg_path).callsign == "DF6AX-iOS"
    assert env.refl.reconfigured[-1].callsign == "DF6AX-iOS"
    d = await (await env.client.get("/api/settings", headers=env.auth)).json()
    assert d["callsign"] == "DF6AX-iOS"
    assert env.station.snapshot()["callsign"] == "DF6AX-iOS"
    # erneutes Speichern ohne Änderung: keine Neuanmeldung
    n = len(env.refl.reconfigured)
    r = await env.client.post("/api/settings", headers=env.auth, json=d)
    assert r.status == 200 and len(env.refl.reconfigured) == n


# --- Stationsverzeichnis (F5) -----------------------------------------------

async def test_station_directory_started_and_stopped(env):
    sd = env.station.stations
    assert isinstance(sd, FakeStations)
    assert sd.running is True
    assert sd.cache_path == env.data_dir / "stations.json"
    await env.station.stop()
    assert sd.running is False
    await env.station.start()


async def test_default_stations_factory_is_directory(tmp_path):
    from fmnetweb.stations import StationDirectory
    C.save(base_cfg(), tmp_path / "c.json")
    st = Station(tmp_path / "c.json", tmp_path / "d", reflector_factory=FakeReflector,
                 activity_factory=FakeActivity, tgnames_factory=FakeNames,
                 aprs_factory=FakeAprs)
    assert isinstance(st.stations, StationDirectory)
    assert st.stations.cache_path == tmp_path / "d" / "stations.json"


async def test_ws_items_and_talker_with_station_info(tmp_path):
    # eigene Position: Berlin (lat/lon)
    e = Env(tmp_path, lat="52.52", lon="13.405", locator="JO62qm")
    await e.start()
    try:
        ws = await e.ws()
        await recv_json(ws, is_state)
        e.station.activity.on_change([{"tg": 91, "call": "DL3AAA", "since": 7.0},
                                      {"tg": 262, "call": "DL7QQ", "since": 6.0},
                                      {"tg": 9990, "call": "DF6AX-iOS", "since": 5.0}])
        act = await recv_json(ws, lambda d: d.get("type") == "active" and d["items"])
        a, b, c = act["items"]
        assert a["name"] == "Anna" and a["location"] == "Lamspringe"
        assert isinstance(a["distance_km"], int) and abs(a["distance_km"] - 236) <= 3
        assert b["name"] == "Quentin" and b["distance_km"] is None   # fremde Position fehlt
        assert c["call"] == "DF6AX-iOS" and c["name"] == "Frank"
        assert c["distance_km"] == 0
        e.station.activity.on_lastheard([{"tg": 262, "call": "DL3AAA", "ts": 8.0,
                                          "duration": 3.0},
                                         {"tg": 262, "call": "DX0UNK", "ts": 7.0,
                                          "duration": 1.0}])
        lh = await recv_json(ws, lambda d: d.get("type") == "lastheard" and d["items"])
        assert lh["items"][0]["name"] == "Anna"
        assert abs(lh["items"][0]["distance_km"] - 236) <= 3
        assert lh["items"][1] == {"tg": 262, "tg_name": "Deutschland", "call": "DX0UNK",
                                  "ts": 7.0, "duration": 1.0, "name": "",
                                  "location": "", "distance_km": None}
        e.refl.emit("talker_start", {"tg": 262, "callsign": "DL3AAA"})
        st = await recv_json(ws, lambda d: is_state(d) and d["talker"] is not None)
        assert st["talker"]["call"] == "DL3AAA" and st["talker"]["name"] == "Anna"
        assert st["talker"]["location"] == "Lamspringe"
        assert abs(st["talker"]["distance_km"] - 236) <= 3
        assert st["talker"]["sw"] == "SvxLink 1.9.99.36"
        await ws.close()
    finally:
        await e.close()


async def test_own_position_from_locator(tmp_path):
    e = Env(tmp_path, lat="", lon="", locator="JO62qm")
    await e.start()
    try:
        e.station.activity.items = [{"tg": 91, "call": "DL3AAA", "since": 7.0}]
        ws = await e.ws()
        act = await recv_json(ws, lambda d: d.get("type") == "active")
        assert abs(act["items"][0]["distance_km"] - 236) <= 5
        await ws.close()
    finally:
        await e.close()


async def test_no_own_position_gives_null_distance(env):
    assert C.position(env.station.cfg) is None
    env.station.activity.items = [{"tg": 91, "call": "DL3AAA", "since": 7.0}]
    env.refl.emit("talker_start", {"tg": 262, "callsign": "DL3AAA"})
    ws = await env.ws()
    st = await recv_json(ws, is_state)
    assert st["talker"]["name"] == "Anna" and st["talker"]["distance_km"] is None
    act = await recv_json(ws, lambda d: d.get("type") == "active")
    assert act["items"][0]["name"] == "Anna"
    assert act["items"][0]["distance_km"] is None
    await ws.close()


async def test_callsign_case_kept_in_enriched_items(env):
    env.station.activity.items = [{"tg": 91, "call": "DF6AX-iOS", "since": 7.0}]
    ws = await env.ws()
    act = await recv_json(ws, lambda d: d.get("type") == "active")
    assert act["items"][0]["call"] == "DF6AX-iOS"
    assert act["items"][0]["name"] == "Frank"
    await ws.close()


async def test_own_position_change_applies_to_distance(env):
    env.station.activity.items = [{"tg": 91, "call": "DL3AAA", "since": 7.0}]
    cfg = C.load(env.cfg_path)
    cfg.lat, cfg.lon, cfg.locator = "52.52", "13.405", "JO62qm"
    await env.station.apply_config(cfg)
    ws = await env.ws()
    act = await recv_json(ws, lambda d: d.get("type") == "active")
    assert abs(act["items"][0]["distance_km"] - 236) <= 3
    await ws.close()


async def test_directory_update_resends_lists(env):
    env.station.activity.items = [{"tg": 91, "call": "DL9NEW", "since": 7.0}]
    env.station.activity.lh = [{"tg": 262, "call": "DL9NEW", "ts": 8.0, "duration": 1.0}]
    ws = await env.ws()
    act = await recv_json(ws, lambda d: d.get("type") == "active")
    assert act["items"][0]["name"] == ""
    await recv_json(ws, lambda d: d.get("type") == "lastheard")
    env.station.stations.entries["DL9NEW"] = {"name": "Neu", "location": "Neustadt",
                                              "lat": None, "lon": None, "locator": ""}
    env.station.stations.on_update()
    act = await recv_json(ws, lambda d: d.get("type") == "active")
    assert act["items"][0]["name"] == "Neu" and act["items"][0]["location"] == "Neustadt"
    lh = await recv_json(ws, lambda d: d.get("type") == "lastheard")
    assert lh["items"][0]["name"] == "Neu"
    await ws.close()


async def test_ws_error_notices_bounded_when_client_not_reading(env):
    # Ungültige Befehle eines Clients, der nichts liest, dürfen die Warteschlange
    # nicht unbegrenzt wachsen lassen (gleiche Grenze wie Audio/Status).
    from fmnetweb import app as A
    queues: List[asyncio.Queue] = []
    orig = env.station.subscribe

    def subscribe(q, client_id=None):
        async def never():
            await asyncio.Event().wait()
        q.get = never  # Sender blockiert: Client liest nicht
        queues.append(q)
        orig(q, client_id)

    env.station.subscribe = subscribe
    ws = await env.ws()
    assert await wait_for(lambda: bool(queues))
    for _ in range(3 * A.QUEUE_MAX):
        await ws.send_str("kein json")
    await ws.send_str(json.dumps({"type": "unbekannt"}))
    assert await wait_for(lambda: queues[0].qsize() >= A.QUEUE_MAX)
    await asyncio.sleep(0.2)
    assert queues[0].qsize() <= A.QUEUE_MAX
    items = []
    while not queues[0].empty():
        items.append(queues[0].get_nowait())
    assert items[-1]["type"] == "notice"
    await ws.close()


# --- Auge-Knopf (Stationen auf der TG) und Historie ---------------------------

def talk(env, tg: int, call: str, secs: float) -> None:
    env.refl.emit("talker_start", {"tg": tg, "callsign": call})
    env.clock.t += secs
    env.refl.emit("talker_stop", {"tg": tg, "callsign": call})


async def test_tg_count_in_state(env):
    env.station.stations.tgs = {"DL3AAA": 262, "DL7QQ": 262, "DF6AX-iOS": 91}
    assert env.station.snapshot()["tg_count"] == 2
    env.station.command("c", {"cmd": "select_tg", "tg": 91})
    assert env.station.snapshot()["tg_count"] == 1
    env.station.command("c", {"cmd": "select_tg", "tg": 5})
    assert env.station.snapshot()["tg_count"] == 0


async def test_tg_count_unknown_without_data(env):
    env.station.stations.is_known = False
    assert env.station.snapshot()["tg_count"] is None


async def test_stations_queried_only_while_browser_open(env):
    env.station.tick()
    assert env.station.stations.ticks == [(False, True)]
    ws = await env.ws()
    env.station.tick()
    assert env.station.stations.ticks == [(True, True)]
    env.station.command("c", {"cmd": "scan", "enabled": True})
    env.station.tick()
    assert env.station.stations.ticks == [(True, False)]
    await ws.close()


async def test_tg_stations_sorted_by_distance(env):
    # eigener Standort Lamspringe (JO51ax): DL3AAA 0 km, DF6AX-iOS Berlin, DL7QQ ohne Position
    env.station.cfg.locator = "JO51ax"
    env.station.stations.tgs = {"DL3AAA": 262, "DL7QQ": 262, "DF6AX-iOS": 262,
                                "DL1ABC-APP": 262, "DX0X": 91}
    items = env.station.tg_stations(262)
    assert [i["call"] for i in items] == ["DL3AAA", "DF6AX-iOS", "DL1ABC-APP", "DL7QQ"]
    assert items[0]["name"] == "Anna" and items[0]["locator"] == "JO51ax"
    assert items[0]["distance_km"] == 0
    assert [i["own"] for i in items] == [False, False, True, False]


async def test_tg_stations_command_answers_only_asker(env):
    env.station.stations.tgs = {"DL3AAA": 262}
    env.station.stations.mons = {"DL7QQ": 262}
    ws = await env.ws()
    await ws.send_json({"cmd": "tg_stations"})
    msg = await recv_json(ws, lambda d: d.get("type") == "tg_stations")
    assert msg["tg"] == 262 and [i["call"] for i in msg["items"]] == ["DL3AAA"]
    assert [i["call"] for i in msg["listeners"]] == ["DL7QQ"] and msg["known"] is True
    assert env.station.stations.refreshed == 1
    await ws.close()


async def test_history_last_six_on_current_tg(env):
    st = env.station
    for i, call in enumerate(["DL1", "DL2", "DL3AAA", "DL4", "DL5", "DL6", "DL1ABC-APP"]):
        talk(env, 262, call, 10 + i)
    h = st.snapshot()["history"]
    assert [x["call"] for x in h] == ["DL1ABC-APP", "DL6", "DL5", "DL4", "DL3AAA", "DL2"]  # neueste zuerst
    assert h[0]["duration"] == 16 and h[0]["own"] is True
    assert h[4]["name"] == "Anna" and h[4]["location"] == "Lamspringe"
    assert h[4]["locator"] == "JO51ax" and isinstance(h[4]["ts"], float)


async def test_tglist_sent_on_connect(env):
    ws = await env.ws()
    msg = await recv_json(ws, lambda d: d.get("type") == "tglist")
    assert msg["items"] == [[91, "Weltweit"], [262, "Deutschland"], [9990, "Echotest"]]
    await ws.close()


async def test_scan_net_jumps_to_any_active_tg_and_is_saved(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await ws.send_json({"cmd": "scan_net", "on": True})
    st = await recv_json(ws, lambda d: is_state(d) and d["scan"]["net"])
    assert env.station.cfg.scan_net is True
    assert C.load(env.station.cfg_path).scan_net is True
    await ws.send_json({"cmd": "scan", "enabled": True})
    await recv_json(ws, lambda d: is_state(d) and d["scan"]["enabled"])
    # TG 91 ist keine Monitor-TG; im Netz-Modus springt der Suchlauf trotzdem hin
    env.station.activity.on_change([{"tg": 91, "call": "DL3AAA", "since": 7.0}])
    st = await recv_json(ws, lambda d: is_state(d) and d["tg"] == 91)
    assert env.refl.selected == [91]
    assert st["scan"]["holding_tg"] == 91
    await ws.send_json({"cmd": "scan_net", "on": "ja"})
    err = await recv_json(ws, lambda d: d.get("type") == "notice")
    assert err["text"] == "Ungültige Nachricht"
    await ws.close()


async def test_scan_monitor_mode_ignores_net_activity(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await ws.send_json({"cmd": "scan", "enabled": True})
    await recv_json(ws, lambda d: is_state(d) and d["scan"]["enabled"])
    env.station.activity.on_change([{"tg": 91, "call": "DL3AAA", "since": 7.0}])
    await asyncio.sleep(0.05)
    assert env.refl.selected == []
    await ws.close()


async def test_scan_net_never_jumps_to_sstv_tg(env):
    env.station.command("c", {"cmd": "scan_net", "on": True})
    env.station.command("c", {"cmd": "scan", "enabled": True})
    env.station.activity.on_change([{"tg": 26599, "call": "DL1PIC", "since": 7.0}])
    assert env.refl.selected == []


async def test_history_ignores_other_tgs_and_scan(env):
    st = env.station
    talk(env, 9990, "DL5ECHO", 3)            # Monitor-TG, nicht eingestellt
    st.command("c", {"cmd": "scan", "enabled": True})
    talk(env, 262, "DL7QQ", 3)               # im Suchlauf gehört
    st.command("c", {"cmd": "scan", "enabled": False})
    assert st.snapshot()["history"] == []
    talk(env, 262, "DL3AAA", 3)
    assert [x["call"] for x in st.snapshot()["history"]] == ["DL3AAA"]


async def test_history_is_per_tg(env):
    st = env.station
    talk(env, 262, "DL3AAA", 3)
    st.command("c", {"cmd": "select_tg", "tg": 91})
    assert st.snapshot()["history"] == []
    talk(env, 91, "DL7QQ", 2)
    st.command("c", {"cmd": "select_tg", "tg": 262})
    assert [x["call"] for x in st.snapshot()["history"]] == ["DL3AAA"]


async def test_history_shows_talker_while_speaking(env):
    st = env.station
    env.refl.emit("talker_start", {"tg": 262, "callsign": "DL2QAA"})
    h = st.snapshot()["history"]
    assert len(h) == 1 and h[0]["call"] == "DL2QAA" and h[0]["talking"] is True
    env.clock.t += 4
    assert st.snapshot()["history"][0]["duration"] == 4
    env.refl.emit("talker_stop", {"tg": 262, "callsign": "DL2QAA"})
    h = st.snapshot()["history"]
    assert len(h) == 1 and h[0]["call"] == "DL2QAA" and not h[0].get("talking")
    assert h[0]["duration"] == 4


async def test_history_drops_unfinished_on_switch(env):
    st = env.station
    env.refl.emit("talker_start", {"tg": 262, "callsign": "DL3AAA"})
    st.command("c", {"cmd": "select_tg", "tg": 91})
    env.refl.on_event("talker_stop", {"tg": 262, "callsign": "DL3AAA"})
    st.command("c", {"cmd": "select_tg", "tg": 262})
    assert st.snapshot()["history"] == []


async def settle() -> None:
    for _ in range(5):
        await asyncio.sleep(0)
    # Der SSTV-Decoder startet und stoppt mit der Verbindung und braucht etwas Zeit.
    await asyncio.sleep(0.2)


async def test_link_toggle_stops_and_starts_reflector(env):
    st = env.station
    assert st.snapshot()["link"] is True and env.refl.started
    assert st.command("c", {"cmd": "link", "on": False}) is None
    await settle()
    assert st.snapshot()["link"] is False and not env.refl.started
    assert st.command("c", {"cmd": "link", "on": True}) is None
    await settle()
    assert st.snapshot()["link"] is True and env.refl.started


async def test_link_off_ends_running_tx(env):
    st = env.station
    assert st.command("a", {"cmd": "ptt", "on": True}) is None
    assert st.txguard.active
    st.command("c", {"cmd": "link", "on": False})
    await settle()
    assert not st.txguard.active


async def test_link_rejects_invalid_value(env):
    assert env.station.command("c", {"cmd": "link", "on": "ja"})


async def test_connection_test_reports_link_off(env):
    env.station.command("c", {"cmd": "link", "on": False})
    await settle()
    r = await asyncio.wait_for(env.station.test_connection(timeout=5), 1)
    assert r["status_text"] == "Verbindung ist ausgeschaltet"


async def test_server_addresses_reach_services(env):
    st = env.station
    assert st.activity.endpoints[-1] == ("mqtt.fm-funknetz.de", 1883)
    assert st.tgnames.url == "https://dashboard.fm-funknetz.de/tgdb_list.txt"
    assert st.stations.hub is st.activity       # Stationsdaten über dasselbe MQTT


async def test_station_data_requested_for_talkers_and_tg(env):
    st = env.station
    st.tick()
    assert st.stations.tg == st.reflector.current_tg
    st.reflector.emit("talker_start", {"tg": 262, "callsign": "DL9ZZZ"})
    assert "DL9ZZZ" in st.stations.wanted
    assert st.snapshot()["chat_url"] == "https://chat.fm-funknetz.de/"


async def test_changed_server_addresses_restart_activity(env):
    st = env.station
    starts = st.activity.starts
    cfg = C.load(env.cfg_path)
    cfg.live_server = "mqtt.example.org:8883"
    cfg.dashboard_url = "https://dash.example.org"
    cfg.chat_url = ""
    await st.apply_config(cfg)
    assert st.activity.endpoints[-1] == ("mqtt.example.org", 8883)
    assert st.activity.starts == starts + 1 and st.activity.running
    assert st.tgnames.url == "https://dash.example.org/tgdb_list.txt"
    assert st.snapshot()["chat_url"] == ""
    await st.apply_config(cfg)            # unverändert: kein Neustart
    assert st.activity.starts == starts + 1


async def test_ws_buddy_add_and_remove(env):
    ws = await env.ws()
    st = await recv_json(ws, is_state)
    assert st["buddies"] == []
    await ws.send_json({"cmd": "buddy_add", "call": "dl7qq"})
    st = await recv_json(ws, lambda d: is_state(d) and d["buddies"])
    assert st["buddies"] == ["DL7QQ"]
    assert C.load(env.cfg_path).buddies == ["DL7QQ"]
    await ws.send_json({"cmd": "buddy_add", "call": "DL7QQ"})   # doppelt: bleibt einmal
    await ws.send_json({"cmd": "buddy_add", "call": "kein call!"})
    n = await recv_json(ws, lambda d: d.get("type") == "notice")
    assert "Rufzeichen" in n["text"]
    assert env.station.cfg.buddies == ["DL7QQ"]
    await ws.send_json({"cmd": "buddy_remove", "call": "DL7QQ"})
    st = await recv_json(ws, lambda d: is_state(d) and d["buddies"] == [])
    assert C.load(env.cfg_path).buddies == []
    await ws.send_json({"cmd": "buddy_add", "call": "DL7QQ", "name": "Hans"})
    st = await recv_json(ws, lambda d: is_state(d) and d.get("buddy_names", {}).get("DL7QQ") == "Hans")
    assert st["buddy_names"]["DL7QQ"] == "Hans"
    await ws.send_json({"cmd": "buddy_name", "call": "DL7QQ", "name": "Hans Meier"})
    st = await recv_json(ws, lambda d: is_state(d) and d.get("buddy_names", {}).get("DL7QQ") == "Hans Meier")
    assert C.load(env.cfg_path).buddy_names == {"DL7QQ": "Hans Meier"}
    await ws.send_json({"cmd": "buddy_remove", "call": "DL7QQ"})
    st = await recv_json(ws, lambda d: is_state(d) and d["buddies"] == [])
    assert C.load(env.cfg_path).buddy_names == {}
    await ws.close()


def _active(env, items):
    env.station.activity.items = list(items)
    env.station.activity.on_change(list(items))


async def test_buddy_one_star_does_not_switch(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    await ws.send_json({"cmd": "select_tg", "tg": 50})
    await recv_json(ws, lambda d: is_state(d) and d["tg"] == 50)
    await ws.send_json({"cmd": "buddy_add", "call": "DL7QQ"})
    await recv_json(ws, lambda d: is_state(d) and d["buddies"] == ["DL7QQ"])
    _active(env, [{"tg": 91, "call": "DL7QQ", "since": 7.0}])
    await asyncio.sleep(0.05)
    assert env.refl.current_tg == 50
    await ws.close()


async def test_buddy_two_stars_switch_and_return(env, monkeypatch):
    monkeypatch.setattr("fmnetweb.app.FOLLOW_TAIL_S", 0.05)
    ws = await env.ws()
    await recv_json(ws, is_state)
    await ws.send_json({"cmd": "select_tg", "tg": 50})
    await recv_json(ws, lambda d: is_state(d) and d["tg"] == 50)
    await ws.send_json({"cmd": "buddy_add", "call": "DL7QQ"})
    await recv_json(ws, lambda d: is_state(d) and d["buddies"] == ["DL7QQ"])
    await ws.send_json({"cmd": "buddy_switch", "call": "DL7QQ", "on": True})
    st = await recv_json(ws, lambda d: is_state(d) and d.get("buddy_switch") == ["DL7QQ"])
    assert st["tg"] == 50
    env.clock.t += 121  # Wartezeit nach dem TG-Wechsel von Hand
    _active(env, [{"tg": 91, "call": "DL7QQ-L", "since": 7.0}])
    assert await wait_for(lambda: env.refl.current_tg == 91)
    _active(env, [])
    assert await wait_for(lambda: env.refl.current_tg == 50)
    await ws.close()


async def test_buddy_switch_waits_on_favorite_after_own_tx(env):
    ws = await env.ws()
    await recv_json(ws, is_state)
    assert env.refl.current_tg == 262
    await ws.send_json({"cmd": "buddy_add", "call": "DL7QQ"})
    await recv_json(ws, lambda d: is_state(d) and d["buddies"] == ["DL7QQ"])
    await ws.send_json({"cmd": "buddy_switch", "call": "DL7QQ", "on": True})
    await recv_json(ws, lambda d: is_state(d) and d.get("buddy_switch") == ["DL7QQ"])
    env.station._last_own_tx = env.station._clock()
    _active(env, [{"tg": 91, "call": "DL7QQ", "since": 7.0}])
    await asyncio.sleep(0.05)
    assert env.refl.current_tg == 262
    env.clock.t += 121
    _active(env, [{"tg": 91, "call": "DL7QQ", "since": 8.0}])
    assert await wait_for(lambda: env.refl.current_tg == 91)
    await ws.close()


async def test_manual_tg_change_restarts_wait_for_follow(env):
    st = env.station
    st.cfg.buddies = ["DL2QAA"]
    st.cfg.buddy_switch = ["DL2QAA"]
    assert st._idle_ok()  # nach dem Start ohne Sendung und Wechsel
    talk = [{"tg": 91, "call": "DL2QAA", "since": 7.0}]

    assert st.command("x", {"cmd": "select_tg", "tg": 50}) is None  # kein Favorit
    _active(env, talk)
    assert env.refl.current_tg == 50
    env.clock.t += 100
    assert st.command("x", {"cmd": "select_tg", "tg": 50}) is None  # gleiche TG zählt nicht
    assert st.api_set_tg(20) is None  # echter Wechsel: Wartezeit beginnt neu
    env.clock.t += 100
    st.tick()
    assert env.refl.current_tg == 20 and not st._idle_ok()
    env.clock.t += 21
    st.tick()  # Wartezeit vorbei, der Buddy spricht noch
    assert env.refl.current_tg == 91
    assert st._idle_ok()  # der automatische Wechsel startet die Wartezeit nicht


async def test_wait_zero_follows_at_once(env):
    st = env.station
    st.cfg.idle_s = 0
    st.cfg.favorite_switch_tgs = [91]
    assert st.command("x", {"cmd": "select_tg", "tg": 50}) is None
    _active(env, [{"tg": 91, "call": "DL2QAA", "since": 7.0}])
    assert env.refl.current_tg == 91


async def test_buddy_heard_list(env):
    env.station.activity.lh = [{"tg": 9990, "call": "DL2QAA-L", "ts": 500.0, "duration": 4.0}]
    ws = await env.ws()
    await recv_json(ws, is_state)
    await ws.send_json({"cmd": "buddy_add", "call": "DL2QAA"})
    await recv_json(ws, lambda d: is_state(d) and d["buddies"] == ["DL2QAA"])
    _active(env, [{"tg": 91, "call": "DL2QAA", "since": 2000.0}, {"tg": 91, "call": "DL3QAA", "since": 2001.0}])
    await ws.send_json({"cmd": "buddy_heard", "call": "DL2QAA"})
    msg = await recv_json(ws, lambda d: d.get("type") == "buddy_heard")
    assert msg["call"] == "DL2QAA"
    assert [(i["tg"], i["call"], i["ts"], i["tg_name"]) for i in msg["items"]] == [
        (91, "DL2QAA", 2000.0, "Weltweit"), (9990, "DL2QAA-L", 500.0, "Echotest")]
    assert env.station.command("x", {"cmd": "buddy_heard", "call": "DL3QAA"}) == "Rufzeichen ist kein Buddy"
    await ws.send_json({"cmd": "buddy_remove", "call": "DL2QAA"})
    await recv_json(ws, lambda d: is_state(d) and d["buddies"] == [])
    assert env.station.buddy_log.items("DL2QAA") == []
    await ws.close()


async def test_buddy_seen_counts_from_end_of_talk(env):
    now = [10000.0]
    st = env.station
    st._wall = lambda: now[0]
    ws = await env.ws()
    await recv_json(ws, is_state)
    seen = lambda d: d.get("type") == "last_active"
    assert (await recv_json(ws, seen))["buddies"] == {}
    await ws.send_json({"cmd": "buddy_add", "call": "DL2QAA"})
    await recv_json(ws, lambda d: is_state(d) and d["buddies"] == ["DL2QAA"])
    _active(env, [{"tg": 91, "call": "DL2QAA-L", "since": 10000.0}])
    await recv_json(ws, lambda d: seen(d) and d["buddies"] == {"DL2QAA": 0.0})
    now[0] += 400  # langer Durchgang: es zählt das Ende, nicht der Beginn
    _active(env, [])
    await recv_json(ws, lambda d: seen(d) and d["buddies"] == {"DL2QAA": 0.0})
    now[0] += 299
    assert st._seen_msg()["buddies"] == {"DL2QAA": 299.0}
    # nach einem Neustart hilft der gespeicherte Verlauf
    st._buddy_seen.clear()
    now[0] = 10060.0
    assert st._seen_msg()["buddies"] == {"DL2QAA": 60.0}
    await ws.send_json({"cmd": "buddy_remove", "call": "DL2QAA"})
    await recv_json(ws, lambda d: is_state(d) and d["buddies"] == [])
    assert st._seen_msg()["buddies"] == {}
    await ws.close()


async def test_buddy_online_and_devices(env):
    st, sd = env.station, env.station.stations
    ws = await env.ws()
    await recv_json(ws, is_state)
    await ws.send_json({"cmd": "buddy_add", "call": "DL7QQ"})
    await recv_json(ws, lambda d: is_state(d) and d["buddies"] == ["DL7QQ"])
    sd.online_calls = {"DL7QQ-HS": (91, [262]), "DL7QQ": (0, []), "DL3QAA": (91, [])}
    sd.revision += 1
    env.clock.t += 3
    online = lambda d: d.get("type") == "buddy_online" and d["calls"]
    msg = await recv_json(ws, online)
    assert msg == {"type": "buddy_online", "known": True, "calls": ["DL7QQ"]}
    await ws.send_json({"cmd": "buddy_heard", "call": "DL7QQ"})
    msg = await recv_json(ws, lambda d: d.get("type") == "buddy_heard")
    assert msg["known"] is True and msg["age_s"] == 30
    assert [(s["call"], s["tg"], s["tg_name"], s["monitor"], s["name"]) for s in msg["stations"]] == [
        ("DL7QQ", 0, "", [], "Quentin"), ("DL7QQ-HS", 91, "Weltweit", [262], "")]
    # wer gerade spricht, ist sicher angemeldet; Fremde gehen das Verzeichnis nichts an
    _active(env, [{"tg": 262, "call": "DL7QQ-HS", "since": 1.0}, {"tg": 262, "call": "DL3QAA", "since": 1.0}])
    assert set(sd.heard_calls) == {("DL7QQ-HS", 262)}
    sd.online_calls = {}
    sd.revision += 1
    env.clock.t += 3
    await recv_json(ws, lambda d: d.get("type") == "buddy_online" and not d["calls"])
    assert st._buddy_stations("DL7QQ") == []
    await ws.close()


async def test_monitor_tgs_last_active_survives_restart(tmp_path):
    e = Env(tmp_path, monitor_tgs=[262, 9990])
    await e.start()
    now = [10000.0]
    e.station._wall = lambda: now[0]
    try:
        assert e.station._seen_msg()["tgs"] == {}
        _active(e, [{"tg": 9990, "call": "DL2QAA", "since": 10000.0},
                    {"tg": 91, "call": "DL3QAA", "since": 10000.0}])
        now[0] += 700
        _active(e, [])
        now[0] += 5
        assert e.station._seen_msg()["tgs"] == {"9990": 5.0}  # 91 steht nicht im Monitor
    finally:
        await e.close()
    again = Env(tmp_path, monitor_tgs=[262, 9990])
    await again.start()
    again.station._wall = lambda: now[0]
    try:
        assert again.station._seen_msg()["tgs"] == {"9990": 5.0}
    finally:
        await again.close()


async def test_favorite_switch_returns_unless_manual_or_tx(env, monkeypatch):
    monkeypatch.setattr("fmnetweb.app.FOLLOW_TAIL_S", 0.05)
    ws = await env.ws()
    await recv_json(ws, is_state)
    r = await env.client.post("/api/settings", json={"favorite_switch_tgs": [91]},
                              headers=env.auth)
    assert r.status == 200
    await ws.send_json({"cmd": "select_tg", "tg": 50})
    await recv_json(ws, lambda d: is_state(d) and d["tg"] == 50)
    env.clock.t += 121
    _active(env, [{"tg": 91, "call": "DL3AAA", "since": 7.0}])
    assert await wait_for(lambda: env.refl.current_tg == 91)
    _active(env, [])
    assert await wait_for(lambda: env.refl.current_tg == 50)

    _active(env, [{"tg": 91, "call": "DL3AAA", "since": 9.0}])
    assert await wait_for(lambda: env.refl.current_tg == 91)
    await ws.send_json({"cmd": "select_tg", "tg": 20})
    await recv_json(ws, lambda d: is_state(d) and d["tg"] == 20)
    _active(env, [])
    await asyncio.sleep(0.12)
    assert env.refl.current_tg == 20

    await ws.send_json({"cmd": "select_tg", "tg": 50})
    await recv_json(ws, lambda d: is_state(d) and d["tg"] == 50)
    env.clock.t += 121
    _active(env, [{"tg": 91, "call": "DL3AAA", "since": 11.0}])
    assert await wait_for(lambda: env.refl.current_tg == 91)
    await ws.send_json({"cmd": "ptt", "on": True})
    await recv_json(ws, lambda d: is_state(d) and d["tx"]["active"])
    await ws.send_json({"cmd": "ptt", "on": False})
    await recv_json(ws, lambda d: is_state(d) and not d["tx"]["active"])
    _active(env, [])
    await asyncio.sleep(0.12)
    assert env.refl.current_tg == 91
    await ws.close()


async def test_static_files_revalidate(env):
    # nach einem Update soll der Browser sofort die neuen Dateien laden
    r = await env.client.get("/static/app.js")
    assert r.status == 200
    assert r.headers.get("Cache-Control") == "no-cache"


async def test_static_files_revalidate(env):
    # nach einem Update soll der Browser sofort die neuen Dateien laden
    r = await env.client.get("/static/app.js")
    assert r.status == 200
    assert r.headers.get("Cache-Control") == "no-cache"


def test_settings_has_system_monitor():
    from pathlib import Path
    html = (Path(__file__).resolve().parent.parent / "fmnetweb/static/settings.html").read_text(encoding="utf-8")
    for ident in ("sysmon", "sys-cpu", "sys-ram", "sys-disk", "sys-cpu-temp", "sys-temp-bar", "sys-cpu-graph", "sys-cpu-bar", "sys-ram-bar", "sys-disk-bar"):
        assert 'id="%s"' % ident in html
    assert html.index('id="sysmon"') < html.index('id="form"')
    assert html.index('id="sys-cpu-temp"') < html.index('id="sys-ram"') < html.index('id="sys-disk"')


def test_settings_has_power():
    from pathlib import Path
    html = (Path(__file__).resolve().parent.parent / "fmnetweb/static/settings.html").read_text(encoding="utf-8")
    for ident in ("power-open", "power-dialog", "power-off", "power-reboot", "power-cancel", "power-status"):
        assert 'id="%s"' % ident in html
    assert html.index('class="topline"') < html.index('id="power-open"')
    assert "Herunterfahren oder neu starten?" in html


def test_power_validation():
    from fmnetweb import power as P
    assert P.validate_power({"action": "poweroff"}) is None
    assert P.validate_power({"action": "reboot"}) is None
    assert P.validate_power({"action": "halt"})
    assert P.validate_power({})


def test_settings_has_network():
    from pathlib import Path
    html = (Path(__file__).resolve().parent.parent / "fmnetweb/static/settings.html").read_text(encoding="utf-8")
    for ident in ("network", "net-iface", "net-method", "net-address", "net-gateway", "net-dns1", "net-apply", "net-scan", "net-connect", "net-link"):
        assert 'id="%s"' % ident in html
    assert html.index('class="expert"') < html.index('id="network"')
    assert 'id="save"' not in html
    assert 'id="serial-info"' in html and 'id="serial-info-dialog"' in html
    serial = html[html.index('id="serial-ptt"'):html.index('Station (Anzeige im Dashboard)')]
    assert "Einrasten gilt nur bei PTT" not in serial
    dialog = html[html.index('id="serial-info-dialog"'):html.index('id="power-dialog"')]
    assert "Einrasten gilt nur bei PTT" in dialog
    assert "LED über 1 kΩ" in dialog
    assert "USB-Seriell-Adapter am PC anschließen" in dialog
    assert html.count('value="funk">Funk</option>') == 8
    assert html.count('value="sstv">SSTV</option>') == 8
    assert html.count('value="view">Funk und SSTV wechseln</option>') == 8
    assert "Funk und SSTV wechseln" in dialog
    assert "serial-info-body" in dialog
    css = (Path(__file__).resolve().parent.parent / "fmnetweb/static/settings_layout.css").read_text(encoding="utf-8")
    assert "justify-content: center" in css
    js = (Path(__file__).resolve().parent.parent / "fmnetweb/static/settings.js").read_text(encoding="utf-8")
    assert "queueSave" in js and "a.back" in js and "blur" in js
    assert "echotest=1" not in js
    echo = (Path(__file__).resolve().parent.parent / "fmnetweb/static/settings_echo.js").read_text(encoding="utf-8")
    assert 'src="/static/settings_echo.js"' in html
    assert "ECHO_TG = 9990" in echo and "select_tg" in echo
    assert "st.tg !== ECHO_TG" in echo and "cmd: 'ptt'" in echo
    assert "location.href" not in echo
    layout = (Path(__file__).resolve().parent.parent / "fmnetweb/static/settings_layout.js").read_text(encoding="utf-8")
    assert layout.index("getElementById('network')") < layout.index("getElementById('sstv-clean')")
    assert layout.index("getElementById('sstv-clean')") < layout.index("details.expert")
    assert "getElementById('api_port')" in layout
    assert layout.index("getElementById('rc-title')") < layout.index("getElementById('api_port')")
    assert layout.index("getElementById('serial-title')") < layout.index("getElementById('api_port')")
    assert "right.appendChild(apiCard)" in layout
    assert html.index('Station (Anzeige im Dashboard)') < html.index('id="web_title"')
    assert html.index('id="web_title"') < html.index('id="skin_id"') < html.index('id="lang-pick"')
    assert html.index('id="lang-pick"') < html.index('>APRS<')
    assert 'id="skin_title"' not in html
    assert html.count('>Weboberfläche<') == 1
    for icon in ("list-ico-sys", "list-ico-ref", "list-ico-tg", "list-ico-op", "list-ico-vol",
                 "list-ico-rc", "list-ico-serial", "list-ico-station", "list-ico-web", "list-ico-aprs",
                 "list-ico-api", "list-ico-net", "list-ico-wifi", "list-ico-sstv", "list-ico-about",
                 "list-ico-expert"):
        assert icon in html
    assert "list-ico-upd" in layout
    css = (Path(__file__).resolve().parent.parent / "fmnetweb/static/style.css").read_text(encoding="utf-8")
    assert ".list-ico-sys" in css and ".list-ico-expert" in css and "background: currentColor" in css


def test_settings_has_sstv_cleanup():
    from pathlib import Path
    html = (Path(__file__).resolve().parent.parent / "fmnetweb/static/settings.html").read_text(encoding="utf-8")
    for ident in ("sstv-clean", "sstv-clean-date", "sstv-clean-go", "sstv-clean-status"):
        assert 'id="%s"' % ident in html
    assert html.index('id="network"') < html.index('id="sstv-clean"')


def test_network_validation():
    from fmnetweb import network as N
    assert N.validate_apply({"iface": "eth0", "method": "auto"}) is None
    assert N.validate_apply({"iface": "eth0", "method": "manual", "address": "192.168.0.40",
                             "prefix": 24, "gateway": "192.168.0.1", "dns": ["192.168.0.1"]}) is None
    assert N.validate_apply({"iface": "eth0", "method": "manual", "address": "nope", "prefix": 24}) 
    assert N.validate_wifi({"ssid": "ubnt1", "password": "12345678"}) is None
    assert N.validate_wifi({"ssid": "", "password": ""})
    assert N.wifi_key_mgmt("WPA2", "12345678") == "wpa-psk"
    assert N.wifi_key_mgmt("WPA3", "12345678") == "sae"
    assert N.wifi_key_mgmt("WPA2 WPA3", "12345678") == "wpa-psk"
    assert N.wifi_key_mgmt("", "") == ""
    assert N.wifi_key_mgmt("WPA2", "") == "wpa-psk"
    fixed = N.ipv4_persist_fields({"method": "manual", "address": "192.168.0.155", "prefix": 24,
                                   "gateway": "", "dns": []})
    assert fixed == {"dhcp4": False, "addresses": ["192.168.0.155/24"]}
    routed = N.ipv4_persist_fields({"method": "manual", "address": "192.168.0.155", "prefix": 24,
                                    "gateway": "192.168.0.1", "dns": ["192.168.0.1"]})
    assert routed["routes"] == [{"to": "default", "via": "192.168.0.1"}]
    assert routed["nameservers"] == {"addresses": ["192.168.0.1"]}
    assert N.ipv4_persist_fields({"method": "auto"}) == {"dhcp4": True}
    section = {"dhcp4": True, "addresses": ["192.168.0.23/24"], "gateway4": "192.168.0.1"}
    N.apply_ipv4_to_section(section, {"method": "manual", "address": "192.168.0.155", "prefix": 24,
                                      "gateway": "", "dns": []})
    assert section["dhcp4"] is False
    assert section["addresses"] == ["192.168.0.155/24"]
    assert "gateway4" not in section


async def test_system_api(env):
    import sys
    if not sys.platform.startswith("linux"):
        return
    await env.login()
    r = await env.client.get("/api/system", headers=env.auth)
    assert r.status == 200
    data = await r.json()
    assert data["ok"] is True
    assert 0 <= data["cpu"] <= 100
    assert data["mem_total"] > 0
    assert 0 <= data["mem_used"] <= data["mem_total"]
    assert 0 <= data["mem_percent"] <= 100
    if "cpu_temp" in data:
        assert -20 <= data["cpu_temp"] <= 125
    assert data["disk_total"] > 0
    assert 0 <= data["disk_used"] <= data["disk_total"]
    assert 0 <= data["disk_percent"] <= 100


def test_index_volume_dialog_has_level_meters():
    html = (Path(__file__).resolve().parent.parent / "fmnetweb/static/index.html").read_text(encoding="utf-8")
    dialog = html[html.index('id="vol-dialog"'):html.index('id="tg-dialog"')]
    assert 'id="vol-rx"' in dialog
    assert 'id="vol-mic"' in dialog
    assert dialog.index('id="vol-mic"') < dialog.index('id="vol-rx-meter"') < dialog.index('id="vol-mic-meter"')
    assert dialog.index('id="vol-mic-meter"') < dialog.index('id="vol-mic-peak"') < dialog.index('id="vol-eq"') < dialog.index('id="vol-eq-opts"') < dialog.index('id="vol-eq-view"')
    assert dialog.index('id="vol-eq-view"') < dialog.index('id="vol-gate"') < dialog.index('id="vol-gate-opts"') < dialog.index('id="vol-comp"')
    assert dialog.index('id="vol-comp"') < dialog.index('id="vol-comp-opts"') < dialog.index('id="vol-comp-out"')
    assert dialog.index('id="vol-comp-out"') < dialog.index('id="vol-mic-sel"') < dialog.index('id="vol-spk-sel"')
    assert 'id="vol-gate-db"' in dialog and 'id="vol-gate-ms"' in dialog
    assert 'id="vol-comp-db"' in dialog and 'id="vol-comp-ratio"' in dialog and 'id="vol-comp-out"' in dialog
    assert "Noise Gate" in dialog and "Kompressor" in dialog
    assert "Audioeinstellungen" not in dialog
    assert "vol-settings" not in dialog
    assert 'aria-label="Empfangspegel"' in dialog
    assert 'aria-label="Mikrofonpegel"' in dialog
    app = (Path(__file__).resolve().parent.parent / "fmnetweb/static/app.js").read_text(encoding="utf-8")
    assert "paintVolMeters()" in app
    assert "ensureMic();" in app[app.index("function openVolDialog"):app.index("function savedVol")]
    assert "setupVolTx()" in app
    assert "volEqView.redraw()" in app


def test_index_has_sstv_gallery_lightbox():
    from pathlib import Path
    html = (Path(__file__).resolve().parent.parent / "fmnetweb/static/index.html").read_text(encoding="utf-8")
    for ident in ("sstv-gallery", "sstv-dialog", "sstv-dlg-prev", "sstv-dlg-next",
                  "sstv-dlg-view", "sstv-dlg-strip"):
        assert 'id="%s"' % ident in html
    assert html.index('class="card sstv-rx"') < html.index('class="card sstv-gallery"') < html.index('class="sstv-side"')


def test_index_has_sstv_tg_switch():
    # SSTV-Ansicht: Umschaltung zwischen beiden SSTV-TGs und Hinweis auf die andere TG
    from pathlib import Path
    html = (Path(__file__).resolve().parent.parent / "fmnetweb/static/index.html").read_text(encoding="utf-8")
    for ident in ("sstv-tg-26599", "sstv-tg-265990", "sstv-other"):
        assert 'id="%s"' % ident in html


def test_index_has_sstv_camera():
    # Kamera als Bildquelle: Script vor sstv.js, Knöpfe und Video vorhanden
    from pathlib import Path
    html = (Path(__file__).resolve().parent.parent / "fmnetweb/static/index.html").read_text(encoding="utf-8")
    cam = '<script src="/static/sstv-camera.js"></script>'
    assert cam in html
    assert html.index(cam) < html.index('<script src="/static/sstv.js"></script>')
    for ident in ("sstv-cam", "sstv-cam-video", "sstv-cam-shot", "sstv-cam-stop", "sstv-cam-dev"):
        assert 'id="%s"' % ident in html


def test_index_has_easypal_receive():
    # EasyPal-Empfang: Karte in der Empfangskarte, sstv-drm.js (und die Bildformate) vor sstv.js
    html = (Path(__file__).resolve().parent.parent / "fmnetweb/static/index.html").read_text(encoding="utf-8")
    for ident in ("sstv-drm", "sstv-drm-profile", "sstv-drm-call", "sstv-drm-progress", "sstv-drm-quality"):
        assert 'id="%s"' % ident in html
    view = '<script src="/static/sstv-drm.js"></script>'
    sstv = html.index('<script src="/static/sstv.js"></script>')
    assert view in html and html.index(view) < sstv
    for dep in ("drm/drm-tables.js", "drm/drm-image.js"):
        tag = '<script src="/static/%s"></script>' % dep
        assert tag in html and html.index(tag) < sstv


def test_index_has_easypal_send():
    # EasyPal senden: Profilfeld (Modus, QAM, RS), Bildgröße, Zieldauer; Module für fitJpeg vor sstv.js
    import re
    html = (Path(__file__).resolve().parent.parent / "fmnetweb/static/index.html").read_text(encoding="utf-8")
    for ident in ("sstv-drm-tx", "sstv-drm-mode", "sstv-drm-qam", "sstv-drm-rs", "sstv-drm-size", "sstv-drm-target"):
        assert 'id="%s"' % ident in html

    def opts(ident):
        m = re.search(r'<select id="%s"[^>]*>(.*?)</select>' % ident, html, flags=re.S)
        assert m, ident
        return re.findall(r'<option value="([^"]*)"( selected)?>([^<]*)</option>', m.group(1))

    assert [v for v, _, _ in opts("sstv-drm-mode")] == ["A", "B", "E"]
    assert [(v, t) for v, _, t in opts("sstv-drm-qam")] == [("4", "4-QAM (robust)"), ("16", "16-QAM")]
    assert [(v, t) for v, _, t in opts("sstv-drm-rs")] == [("0", "keine"), ("1", "RS1"), ("2", "RS2"), ("3", "RS3"), ("4", "RS4")]
    assert [v for v, _, _ in opts("sstv-drm-size")] == ["320x240", "640x496"]
    assert [v for v, _, _ in opts("sstv-drm-target")] == ["60", "90", "120", "180"]
    # Voreinstellung im HTML wie im Code: B, 16-QAM, RS2, 320×240, 90 s
    for ident, want in (("sstv-drm-mode", "B"), ("sstv-drm-qam", "16"), ("sstv-drm-rs", "2"),
                        ("sstv-drm-size", "320x240"), ("sstv-drm-target", "90")):
        assert [v for v, sel, _ in opts(ident) if sel] == [want], ident
    sstv = html.index('<script src="/static/sstv.js"></script>')
    for dep in ("drm/drm-crc.js", "drm/drm-rs.js", "drm/drm-mot-tx.js", "drm/drm-tx.js", "sstv-drm-tx.js"):
        tag = '<script src="/static/%s"></script>' % dep
        assert tag in html and html.index(tag) < sstv, dep


def test_sstv_js_easypal_is_digital_group_not_a_mode():
    # EasyPal nie in FMNW_SSTV_MODES.MODES (der analoge Decoder iteriert darüber); eigene Gruppe „Digital“
    root = Path(__file__).resolve().parent.parent / "fmnetweb/static"
    src = (root / "sstv.js").read_text(encoding="utf-8")
    assert "'Digital'" in src and "'easypal'" in src and "'fmnw-sstv-drm'" in src
    from tests.sstv_js import run_js
    ids = run_js("out(Object.keys(FMNW_SSTV_MODES.MODES));")
    assert "easypal" not in ids and all("easypal" not in i.lower() for i in ids)


def test_sstv_tx_worker_loads_tx_modules():
    # Befehl 'drm': der Sende-Worker lädt die Sendekette (alles, was drm-tx.js zur Laufzeit braucht)
    import re
    src = (Path(__file__).resolve().parent.parent / "fmnetweb/static/sstv-tx-worker.js").read_text(encoding="utf-8")
    loaded = set(re.findall(r"'drm/([\w.-]+\.js)'", src))
    want = {"drm-tables.js", "drm-fft.js", "drm-resample.js", "drm-crc.js", "drm-conv.js", "drm-interleave.js",
            "drm-fac.js", "drm-mlc.js", "drm-ofdm-tx.js", "drm-rs.js", "drm-mot-tx.js", "drm-tx.js"}
    assert want <= loaded, sorted(want - loaded)


def test_drm_rx_worker_loads_all_receive_modules():
    # Der Worker lädt per importScripts jedes Empfangsmodul unter static/drm/ (alles außer Senden und Bildformaten)
    import re
    d = Path(__file__).resolve().parent.parent / "fmnetweb/static/drm"
    src = (d / "drm-rx-worker.js").read_text(encoding="utf-8")
    calls = re.findall(r"importScripts\(([^)]*)\)", src)
    loaded = set(re.findall(r"'([\w.-]+\.js)'", " ".join(calls)))
    want = {p.name for p in d.glob("drm-*.js")
            if not p.name.endswith("-tx.js") and p.name not in ("drm-image.js", "drm-rx-worker.js")}
    assert "drm-rx.js" in want and "drm-mot-rx.js" in want and "drm-rs.js" in want
    assert want <= loaded, sorted(want - loaded)
    assert {n for n in loaded if n.endswith("-tx.js")} == set()


async def test_talker_from_active_list_when_joining_mid_transmission(env):
    # TG ohne Monitor: der Reflektor meldet den laufenden Sprecher nicht nach
    import time as _time
    ws = await env.ws()
    await recv_json(ws, is_state)
    await ws.send_json({"cmd": "select_tg", "tg": 91})
    await recv_json(ws, lambda d: is_state(d) and d["tg"] == 91)
    env.station.activity.items = [{"tg": 91, "call": "DL3AAA", "since": _time.time() - 12}]
    st = await recv_json(ws, lambda d: is_state(d) and d["talker"] is not None)
    assert st["talker"]["call"] == "DL3AAA"
    assert 11 <= st["talker"]["elapsed_s"] < 20
    assert st["talker"]["sw"] == "SvxLink 1.9.99.36"
    # Reflektor meldet das Ende: hängender Listeneintrag zählt nicht mehr
    env.refl.emit("talker_start", {"tg": 91, "callsign": "DL3AAA"})
    env.refl.emit("talker_stop", {"tg": 91, "callsign": "DL3AAA"})
    st = await recv_json(ws, lambda d: is_state(d) and d["talker"] is None)
    await ws.close()


async def test_state_contains_names_of_favorites_and_monitor(env):
    ws = await env.ws()
    st = await recv_json(ws, is_state)
    # Favoriten 262, 91, 9990 und Monitor 262, 9990 – Namen aus der TG-Datenbank
    assert st["tg_names"] == {"262": "Deutschland", "91": "Weltweit", "9990": "Echotest"}
    await ws.close()


def test_sstv_js_helpers_only_used_in_their_block():
    """Hilfsfunktionen des ersten Blocks von sstv.js sind in den anderen Blöcken nur über S erreichbar.

    Regression: blockReason rief tgsOf direkt auf, das im Senden-Block nicht existiert
    (ReferenceError beim Bildende, Bild erschien nicht)."""
    import re
    src = (Path(__file__).resolve().parent.parent / "fmnetweb/static/sstv.js").read_text(encoding="utf-8")
    blocks = re.split(r"^\(function \(\) \{$", src, flags=re.M)[1:]
    first = blocks[0]
    helpers = [n for n in re.findall(r"^  function (\w+)\(", first, flags=re.M)]
    assert "tgsOf" in helpers
    for i, b in enumerate(blocks[1:], start=2):
        own = set(re.findall(r"function (\w+)\(", b)) | set(re.findall(r"(?:const|let) (\w+) =", b))
        for h in helpers:
            if h in own:
                continue
            bare = re.findall(r"(?<![\w.])" + h + r"\(", b)
            assert not bare, "Block %d ruft %s() ohne S. auf" % (i, h)


def test_all_pages_load_i18n_and_flags():
    """Zweisprachige Oberfläche: jede Seite lädt i18n.js, die Sprache steht in den Einstellungen."""
    static = Path(__file__).resolve().parent.parent / "fmnetweb" / "static"
    for name in ("index.html", "settings.html", "login.html"):
        html = (static / name).read_text(encoding="utf-8")
        assert '<script src="/static/i18n.js"></script>' in html, name
        assert 'class="lang-switch"' not in html, name
    settings = (static / "settings.html").read_text(encoding="utf-8")
    assert 'id="lang-pick"' in settings
    js = (static / "i18n.js").read_text(encoding="utf-8")
    assert "'Verbunden mit %s': 'Connected to %s'" in js
    assert "['de', 'German']" in js
    assert "['en', 'English']" in js
    assert "data-lang" in js
    assert "/api/lang" in js
    assert 'id="sstv_auto_rx_closed"' in settings


async def test_custom_tg_names_roundtrip(env):
    await env.login()
    r = await env.client.get("/api/custom-tg-names", headers=env.auth)
    assert r.status == 200
    assert (await r.json()) == {"ok": True, "names": {}}
    r = await env.client.post("/api/custom-tg-names", headers=env.auth,
                              json={"tg": 262, "name": "  Heimat  "})
    assert r.status == 200
    d = await r.json()
    assert d["ok"] is True
    assert d["names"] == {"262": "Heimat"}
    stored = json.loads((env.data_dir / "custom-tg-names.json").read_text(encoding="utf-8"))
    assert stored == {"262": "Heimat"}
    r = await env.client.post("/api/custom-tg-names", headers=env.auth,
                              json={"tg": 262, "name": ""})
    assert (await r.json())["names"] == {}


async def test_custom_tg_names_rejects_bad_input(env):
    await env.login()
    r = await env.client.post("/api/custom-tg-names", headers=env.auth,
                              json={"tg": 0, "name": "x"})
    assert r.status == 400
    r = await env.client.post("/api/custom-tg-names", headers=env.auth,
                              json={"tg": 20, "name": "x" * 41})
    assert r.status == 400


async def test_skins_default_standard_and_switch(env):
    await env.login()
    r = await env.client.get("/api/skins", headers=env.auth)
    assert r.status == 200
    d = await r.json()
    assert d["ok"] is True
    assert d["active"] == "standard"
    assert [s["id"] for s in d["skins"]] == [
        "standard", "carbon", "carbongreen", "carbonred", "deepocean", "arctic", "emerald", "violet", "crimson"]
    assert [s["name"] for s in d["skins"][:3]] == ["Standard", "Carbon Yellow", "Carbon Green"]
    page = await (await env.client.get("/", headers=env.auth)).text()
    assert 'data-skin="standard"' in page
    assert "/static/skins/standard/skin.css" in page
    assert "/static/extras.js" in page
    assert "/static/layout.js" not in page
    # Einstellungen: im Skin Standard derselbe Aufbau in Karten wie in den Farb-Skins
    settings = await (await env.client.get("/settings", headers=env.auth)).text()
    assert "/static/settings_layout.js" in settings
    assert "/static/settings_layout.css" in settings
    r = await env.client.post("/api/skins", headers=env.auth, json={"id": "arctic"})
    assert r.status == 200
    assert (await r.json())["active"] == "arctic"
    page = await (await env.client.get("/", headers=env.auth)).text()
    assert 'data-skin="arctic"' in page
    assert "/static/skins/arctic/skin.css" in page
    assert "/static/layout.js" in page
    settings = await (await env.client.get("/settings", headers=env.auth)).text()
    assert 'id="skin_id"' in settings
    assert "/static/settings_layout.js" in settings
    r = await env.client.post("/api/skins", headers=env.auth, json={"id": "standard"})
    assert r.status == 200
    page = await (await env.client.get("/", headers=env.auth)).text()
    assert 'data-skin="standard"' in page
    assert "/static/skins/standard/skin.css" in page
    assert "/static/extras.js" in page
    assert "/static/layout.js" not in page
    settings = await (await env.client.get("/settings", headers=env.auth)).text()
    assert "/static/settings_skin.js" in settings
    assert "/static/settings_layout.js" in settings
    assert "/static/settings_layout.css" in settings
    r = await env.client.post("/api/skins", headers=env.auth, json={"id": "pink"})
    assert r.status == 400
    r = await env.client.post("/api/skins", headers=env.auth, json={"id": "orange"})
    assert r.status == 400
    r = await env.client.post("/api/skins", headers=env.auth, json={"id": "original"})
    assert r.status == 400


def test_skin_css_keeps_only_colors():
    static = Path(__file__).resolve().parent.parent / "fmnetweb" / "static"
    style = (static / "style.css").read_text(encoding="utf-8")
    assert 'html[data-skin]:not([data-skin="standard"]) .ptt {' in style
    assert 'html[data-skin]:not([data-skin="standard"]) .band-card.band-wide .skin-ctrl-toolbar #k-scan.skin-k-scan-hidden' in style
    assert "html[data-skin] .ptt {" not in style
    skins = static / "skins"
    bodies = []
    for skin_css in sorted(skins.glob("*/skin.css")):
        text = skin_css.read_text(encoding="utf-8")
        assert ":root {" in text, skin_css.parent.name
        assert ".ptt" not in text, skin_css.parent.name
        assert "skin-settings" not in text, skin_css.parent.name
        bodies.append(skin_css.parent.name)
    assert bodies == [
        "arctic", "carbon", "carbongreen", "carbonred",
        "crimson", "deepocean", "emerald", "standard", "violet"]
    carbon = (skins / "carbon" / "skin.css").read_text(encoding="utf-8")
    deep = (skins / "deepocean" / "skin.css").read_text(encoding="utf-8")
    assert "--skin-accent: #FACC15;" in carbon
    assert "--skin-accent: #38BDF8;" in deep
    red = (skins / "carbonred" / "skin.css").read_text(encoding="utf-8")
    assert "--sstv-rx-bg: #F0B429;" in red


async def test_audio_processing_defaults_on_and_saved(env):
    html = (Path(__file__).resolve().parent.parent / "fmnetweb/static/settings.html").read_text(encoding="utf-8")
    for ident in ("mic-echo", "mic-ns", "mic-agc", "audio-shared", "hp-hz", "lp-hz",
                  "tx-gate", "tx-gate-db", "tx-gate-ms", "tx-comp", "tx-comp-db", "tx-comp-ratio", "tx-comp-out",
                  "tx-eq", "tx-eq-view"):
        assert 'id="%s"' % ident in html
    assert 'id="tx-gate" type="checkbox"' in html
    assert 'id="tx-comp" type="checkbox"' in html
    assert "/static/tx_dyn.js" in html
    assert "/static/tx_eq.js" in html
    assert 'id="tx-eq" type="checkbox"' in html
    assert 'id="mic-echo" type="checkbox" checked' in html
    assert 'id="mic-ns" type="checkbox" checked' in html
    assert 'id="mic-agc" type="checkbox" checked' in html
    assert html.index('id="mic-sel"') < html.index('id="mic-vol"') < html.index('id="spk-sel"') < html.index('id="vol"') < html.index('id="tx-eq"')
    css = (Path(__file__).resolve().parent.parent / "fmnetweb/static/settings_layout.css").read_text(encoding="utf-8")
    assert 'input[type="range"]' in css and "height: 22px" in css
    assert "/static/audio_prefs.js" in html
    index = (Path(__file__).resolve().parent.parent / "fmnetweb/static/index.html").read_text(encoding="utf-8")
    assert index.index("/static/audio_prefs.js") < index.index("/static/app.js")
    assert index.index("/static/tx_dyn.js") < index.index("/static/app.js")
    assert index.index("/static/tx_eq.js") < index.index("/static/app.js")
    await env.login()
    r = await env.client.get("/api/audio", headers=env.auth)
    assert r.status == 200
    assert (await r.json()) == {
        "ok": True, "shared": False,
        "echoCancellation": True, "noiseSuppression": True, "autoGainControl": True,
        "highpassHz": 80, "lowpassHz": 7000,
    }
    r = await env.client.post("/api/audio", headers=env.auth, json={
        "shared": True, "echoCancellation": False,
        "noiseSuppression": True, "autoGainControl": False,
        "highpassHz": 60, "lowpassHz": 6500,
    })
    assert r.status == 200
    stored = json.loads((env.data_dir / "audio.json").read_text(encoding="utf-8"))
    assert stored["shared"] is True and stored["echoCancellation"] is False
    assert stored["highpassHz"] == 60 and stored["lowpassHz"] == 6500
    r = await env.client.get("/api/audio", headers=env.auth)
    body = await r.json()
    assert body["shared"] is True and body["autoGainControl"] is False
    assert body["highpassHz"] == 60 and body["lowpassHz"] == 6500
    r = await env.client.post("/api/audio", headers=env.auth, json={
        "shared": True, "echoCancellation": False,
        "noiseSuppression": True, "autoGainControl": False,
        "highpassHz": 500, "lowpassHz": 6500,
    })
    assert r.status == 400
    r = await env.client.post("/api/audio", headers=env.auth, json={
        "shared": True, "echoCancellation": "nein",
        "noiseSuppression": True, "autoGainControl": True,
    })
    assert r.status == 400
    r = await env.client.get("/api/audio")
    assert r.status == 401


async def test_lang_saved_for_every_browser(env):
    await env.login()
    r = await env.client.get("/api/lang", headers=env.auth)
    assert r.status == 200
    assert (await r.json()) == {"ok": True, "lang": ""}
    page = await (await env.client.get("/", headers=env.auth)).text()
    assert "data-lang=" not in page
    r = await env.client.post("/api/lang", headers=env.auth, json={"lang": "en"})
    assert r.status == 200
    assert (await r.json()) == {"ok": True, "lang": "en"}
    page = await (await env.client.get("/", headers=env.auth)).text()
    assert 'lang="en"' in page and 'data-lang="en"' in page
    settings = await (await env.client.get("/settings", headers=env.auth)).text()
    assert 'data-lang="en"' in settings
    login = await (await env.client.get("/login")).text()
    assert 'data-lang="en"' in login
    r = await env.client.post("/api/lang", headers=env.auth, json={"lang": "fr"})
    assert r.status == 400
    r = await env.client.get("/api/lang")
    assert r.status == 401


async def test_sstv_images_roundtrip_and_delete(env):
    await env.login()
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
    r = await env.client.post("/api/sstv-images?call=DL1PIC&mode=martin1&tg=26599",
                              data=png, headers=env.auth)
    assert r.status == 200
    image_id = (await r.json())["image"]["id"]
    r = await env.client.get("/api/sstv-images", headers=env.auth)
    images = (await r.json())["images"]
    assert images[0]["id"] == image_id and images[0]["call"] == "DL1PIC"
    r = await env.client.get("/api/sstv-images/" + image_id, headers=env.auth)
    assert r.status == 200
    assert await r.read() == png
    r = await env.client.post("/api/sstv-images/delete", headers=env.auth, json={"id": image_id})
    assert r.status == 200
    r = await env.client.get("/api/sstv-images", headers=env.auth)
    assert (await r.json())["images"] == []


async def test_sstv_images_delete_before(env):
    await env.login()
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
    r = await env.client.post("/api/sstv-images?call=DL1PIC&mode=martin1&tg=26599",
                              data=png, headers=env.auth)
    assert r.status == 200
    image = (await r.json())["image"]
    r = await env.client.post("/api/sstv-images/delete-before", headers=env.auth, json={"before": "x"})
    assert r.status == 400
    r = await env.client.post("/api/sstv-images/delete-before", headers=env.auth,
                              json={"before": float(image["ts"])})
    assert r.status == 200
    assert (await r.json())["deleted"] == 0
    r = await env.client.get("/api/sstv-images", headers=env.auth)
    assert len((await r.json())["images"]) == 1
    r = await env.client.post("/api/sstv-images/delete-before", headers=env.auth,
                              json={"before": float(image["ts"]) + 1})
    assert r.status == 200
    assert (await r.json())["deleted"] == 1
    r = await env.client.get("/api/sstv-images", headers=env.auth)
    assert (await r.json())["images"] == []


def test_index_keeps_scan_and_sstv_dot():
    html = (Path(__file__).resolve().parent.parent / "fmnetweb/static/index.html").read_text(encoding="utf-8")
    assert 'id="k-scan"' in html
    assert 'id="sstv-dot"' in html
    assert 'id="k-fav-add"' in html


def test_ptt_has_latch_switch():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "fmnetweb/static"
    html = (root / "index.html").read_text(encoding="utf-8")
    app = (root / "app.js").read_text(encoding="utf-8")
    assert 'id="ptt-mode"' in html
    assert html.index('id="ptt"') < html.index('id="ptt-mode"')
    assert "fmnw-ptt-latch" in app and "toggleLatchedPtt" in app
    assert "syncSerialPttLatch" in app and "serialAnyPttLatch" in app
    assert "pttLatchMode" in app and "cfg.latch || pttLatchMode" in app
    assert 'id="k-scan"' in html and 'id="sstv-dot"' in html
    assert "setupHotkeys" in app and "serialPrevTg" in app
    assert "key === 'm'" in app and "key === 's'" in app and "key === 't'" in app
    assert "key === 'f'" in app and "key === 'l'" in app
    left = app[app.index("if (e.key === 'ArrowLeft')"):app.index("if (e.key === 'ArrowRight')")]
    right = app[app.index("if (e.key === 'ArrowRight')"):app.index("const key = e.key.length === 1")]
    assert "serialPrevTg()" in left and "serialNextTg()" in right


def test_tablet_lists_stack_toolbar_before_hiding():
    root = Path(__file__).resolve().parent.parent / "fmnetweb/static"
    css = (root / "style.css").read_text(encoding="utf-8")
    js = (root / "list_order.js").read_text(encoding="utf-8")
    layout = (root / "layout.js").read_text(encoding="utf-8")
    assert "toolbar-stack" in css and "toolbar-stack" in js
    assert "host.classList.add('toolbar-stack')" in js
    assert "btn.scrollWidth > btn.clientWidth + 1" in js
    assert "syncPlace(true)" in js and "band-zoom" in js
    assert "captureListScroll" in js and "restoreListScroll(saved)" in js
    assert "min-width: 150px" in css
    assert "@container buddy (max-width: 240px)" in css
    assert '"star led call eye rm edit"' in css and '"star .   line line line line"' in css
    assert "details.list-tablet::details-content" in css
    app = (root / "app.js").read_text(encoding="utf-8")
    assert "sideFixed" in app
    assert "list-tablet" in app
    assert ".app.tablet-on .list-tablet > summary" in css
    assert "toolbar-stack .band-card.band-wide .band-line:has(#scan-src-mon) #band-scan" in css
    assert "grid-column: 1 / 5" in css
    assert "max-width: 32px" in css
    html = (root / "index.html").read_text(encoding="utf-8")
    assert 'id="k-rec"' in html and 'class="rec-dot"' in html
    assert html.index('id="k-next"') < html.index('id="k-vol"')
    assert 'class="list-ico list-ico-vol"' in html
    assert 'id="st-title"' in html and 'id="tg-close"' in html
    assert ".st-head" in css and "background: var(--row-own)" in css
    assert "overflow-y: auto" in css
    assert "window.innerWidth < 760" not in js
    assert "const tablet = !!(app && app.classList.contains('tablet-on')" in layout
    app = (root / "app.js").read_text(encoding="utf-8")
    assert "const open = tablet || !!(mq && mq.matches);" in app
    assert "host.classList.contains('tablet-on')" in app
    html = (root / "index.html").read_text(encoding="utf-8")
    assert 'id="k-scan"' in html and 'id="sstv-dot"' in html


def test_tablet_sstv_fits_screen_height():
    css = (Path(__file__).resolve().parent.parent / "fmnetweb/static/style.css").read_text(encoding="utf-8")
    start = css.index("@media (min-width: 760px) and (min-height: 560px) {")
    block = css[start:css.index("\n}\n", start)]
    assert "height: 100dvh;" in block and "overflow: hidden;" in block
    assert "grid-template-rows: minmax(0, max-content) auto;" in block
    assert "object-fit: contain;" in block
    # muss nach den allgemeinen SSTV-Regeln stehen, sonst gewinnen deren Zeilenhöhen
    assert start > css.index(".sstv-main > .sstv-gallery { grid-column: 1 / -1; grid-row: 2; }")


def test_talking_buddy_row_switches_tg():
    js = (Path(__file__).resolve().parent.parent / "fmnetweb/static/app.js").read_text(encoding="utf-8")
    start = js.index("$('buddy-items').addEventListener('click'")
    block = js[start:js.index("setupAudioUnlock();")]
    assert "buddy-name-btn, .buddy-name-edit" in block
    js = (Path(__file__).resolve().parent.parent / "fmnetweb/static/app.js").read_text(encoding="utf-8")
    render = js[js.index("function renderBuddyList()"):js.index("function renderBuddyBar()")]
    assert "if (openEdit)" in render and "return;" in render
    assert render.index("if (openEdit)") < render.index("box.textContent = ''")
    assert "askBuddyRemove(b.dataset.call)" in block
    assert block.index("'.buddy-eye'") < block.index("'.buddy-rm'") < block.index("select_tg")
    assert "talk ? ' on' : buddyRecent(call) ? ' recent' : buddyOnline.has(call) ? ' online' : ''" in render
    assert render.index("'buddy-eye'") < render.index("'buddy-rm'")
    assert "buddy_remove" not in block
    assert "note && !talkTg" in block
    assert "select_tg" in block
    html = (Path(__file__).resolve().parent.parent / "fmnetweb/static/index.html").read_text(encoding="utf-8")
    dialog = html[html.index('id="buddy-rm-dialog"'):html.index('id="tg-dialog"')]
    assert "Löschen" in dialog and "Abbrechen" in dialog
    assert 'id="buddy-rm-go"' in dialog and 'id="buddy-rm-cancel"' in dialog
    assert "st.tg === talkTg" in block
    assert 'id="k-scan"' in (Path(__file__).resolve().parent.parent / "fmnetweb/static/index.html").read_text(encoding="utf-8")


def test_active_monitor_and_buddy_rows_stay_on_top():
    js = (Path(__file__).resolve().parent.parent / "fmnetweb/static/app.js").read_text(encoding="utf-8")
    buddy = js[js.index("function renderBuddyList"):js.index("function renderBuddyBar")]
    assert "(talks[a] ? 0 : 1) - (talks[b] ? 0 : 1)" in buddy
    assert "buddySeen.get(list[b])" in buddy and "|| a - b)" in buddy
    assert "scrollBox.scrollTop = scrollTop" in buddy
    mon = js[js.index("function orderMonitorRows"):js.index("function renderLastheard")]
    assert "monitorTalking(ta)" in mon
    assert "rank.get(ta)" in mon and "tgSeenAt.get(tb)" in mon
    assert "ul.appendChild(li)" in mon
    assert "ul.scrollTop = scrollTop" in mon
    active = js[js.index("case 'active':"):js.index("case 'tglist':")]
    assert "paintMonitorLeds();" in active
    assert "renderMonitor();" not in active
    order = (Path(__file__).resolve().parent.parent / "fmnetweb/static/list_order.js").read_text(encoding="utf-8")
    assert "captureListScroll" in order and "restoreListScroll(saved)" in order
    assert 'id="k-scan"' in (Path(__file__).resolve().parent.parent / "fmnetweb/static/index.html").read_text(encoding="utf-8")
    assert 'id="sstv-dot"' in (Path(__file__).resolve().parent.parent / "fmnetweb/static/index.html").read_text(encoding="utf-8")


def test_mic_opens_only_for_ptt():
    """Beim Tonstart darf das Mikrofon nicht geöffnet werden, erst beim Senden oder für die Pegelanzeige."""
    js = (Path(__file__).resolve().parent.parent / "fmnetweb/static/app.js").read_text(encoding="utf-8")
    start = js[js.index("function startAudio"):js.index("function micAvailable")]
    assert "ensureMic()" not in start
    assert "const ok = await ensureMic();" in js
    assert "ensureMic();" in js[js.index("function openVolDialog"):js.index("function savedVol")]


def test_skin_layout_names_correct_echo_tg():
    js = (Path(__file__).resolve().parent.parent / "fmnetweb/static/layout.js").read_text(encoding="utf-8")
    assert "Echotest-TG 9990 " in js and "99837" not in js


def test_favourite_switch_checkbox_in_every_skin():
    """Standard (extras.js) und Farb-Skins (layout.js) brauchen beide das Häkchen „Sofort“."""
    static = Path(__file__).resolve().parent.parent / "fmnetweb/static"
    for name in ("extras.js", "layout.js"):
        js = (static / name).read_text(encoding="utf-8")
        assert "ensureSwitchCheckbox(li, tg);" in js, name
        assert "favorite_switch_tgs: list" in js, name
        assert "payload.favorite_switch_tgs = sw" in js, name


async def test_recording_delete_requires_confirm(env):
    await env.login()
    rec = env.station.recordings
    assert rec.start(262) is None
    rec.audio(262, "DL1ABC", b"\x01\x02" * 160)
    path = rec.stop()
    assert path is not None
    name = path.name
    r = await env.client.post("/api/recordings/delete", headers=env.auth, json={"name": name})
    assert r.status == 400
    r = await env.client.get("/api/recordings", headers=env.auth)
    assert any(it["name"] == name for it in (await r.json())["items"])
    r = await env.client.post("/api/recordings/delete", headers=env.auth,
                              json={"name": name, "confirm": True})
    assert r.status == 200
    r = await env.client.get("/api/recordings", headers=env.auth)
    assert (await r.json())["items"] == []


def test_static_files_do_not_use_sendfile():
    """sendfile über TLS bricht in asyncio gelegentlich ab, dann fehlt skin.css."""
    import os
    import subprocess
    import sys
    env = {k: v for k, v in os.environ.items() if k != "AIOHTTP_NOSENDFILE"}
    code = ("import fmnetweb.__main__, aiohttp.web_fileresponse as f; "
            "raise SystemExit(0 if f.NOSENDFILE else 1)")
    root = Path(__file__).resolve().parent.parent
    assert subprocess.run([sys.executable, "-c", code], cwd=str(root), env=env).returncode == 0

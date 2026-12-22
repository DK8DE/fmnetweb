"""F7: Update-Status und Update-Anforderungen über die Weboberfläche."""
from __future__ import annotations

import json
from pathlib import Path

import fmnetweb
from fmnetweb import config as C
from fmnetweb.app import Station
from fmnetweb.web import make_app
from aiohttp.test_utils import TestClient, TestServer

from tests.test_web import (Env, FakeActivity, FakeAprs, FakeNames, FakeReflector,
                            FakeStations)


# --- Konfiguration -----------------------------------------------------------

def test_update_send_callsign_default_true(tmp_path):
    assert C.Config().update_send_callsign is True
    p = tmp_path / "c.json"
    p.write_text('{"callsign": "DF6AX-iOS"}', encoding="utf-8")
    assert C.load(p).update_send_callsign is True


def test_update_send_callsign_false_roundtrip(tmp_path):
    p = tmp_path / "c.json"
    cfg = C.Config(callsign="DF6AX-iOS", update_send_callsign=False)
    C.save(cfg, p)
    assert json.loads(p.read_text(encoding="utf-8"))["update_send_callsign"] is False
    loaded = C.load(p)
    assert loaded.update_send_callsign is False
    assert loaded.callsign == "DF6AX-iOS"


def test_update_send_callsign_merge_form():
    cfg = C.Config(callsign="DF6AX-iOS", auth_key="k")
    new, errors = C.merge_form(cfg, {"update_send_callsign": False})
    assert errors == {} and new is not None
    assert new.update_send_callsign is False
    assert new.callsign == "DF6AX-iOS"
    new2, errors = C.merge_form(new, {"update_send_callsign": True})
    assert errors == {} and new2.update_send_callsign is True
    assert C.public_dict(new)["update_send_callsign"] is False


# --- Web-API ---------------------------------------------------------------

class UpdEnv(Env):
    """Env mit eigener Status-Datei statt /run/fmnetweb/update-status.json."""

    def __init__(self, tmp_path: Path, **over) -> None:
        super().__init__(tmp_path, **over)
        self.status_path = tmp_path / "run" / "update-status.json"
        self.build_file = tmp_path / "BUILD"

    async def start(self, login_delay: float = 0.0) -> "UpdEnv":
        self.station = Station(self.cfg_path, self.data_dir,
                               reflector_factory=FakeReflector,
                               activity_factory=FakeActivity,
                               tgnames_factory=FakeNames,
                               aprs_factory=FakeAprs,
                               stations_factory=FakeStations,
                               clock=self.clock)
        await self.station.start()
        app = make_app(self.station, self.station.cfg,
                       restart=lambda: self.restarts.append(1),
                       restart_delay=0.05, login_delay=login_delay,
                       update_status_path=self.status_path,
                       build_file=self.build_file)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        return self

    def write_status(self, **st) -> None:
        self.status_path.parent.mkdir(parents=True, exist_ok=True)
        self.status_path.write_text(json.dumps(st), encoding="utf-8")

    @property
    def req_check(self) -> Path:
        return self.data_dir / "update-request-check"

    @property
    def req_install(self) -> Path:
        return self.data_dir / "update-request-install"


async def _env(tmp_path, **over) -> UpdEnv:
    e = UpdEnv(tmp_path, **over)
    await e.start()
    await e.login()
    return e


AVAILABLE = dict(state="available", msg="Update verfügbar", local=fmnetweb.__version__,
                 local_build=3, remote="1.0.1", remote_build=4,
                 time="2026-10-31T10:00:00+01:00")


async def test_update_get_requires_login(tmp_path):
    e = UpdEnv(tmp_path)
    await e.start()
    try:
        r = await e.client.get("/api/update")
        assert r.status == 401
        r = await e.client.post("/api/update/check")
        assert r.status == 401
        assert not e.req_check.exists()
    finally:
        await e.close()


async def test_update_get_unknown_without_status_file(tmp_path):
    e = await _env(tmp_path)
    try:
        e.build_file.write_text("7\n")
        r = await e.client.get("/api/update", headers=e.auth)
        assert r.status == 200
        d = await r.json()
        assert d["state"] == "unknown"
        assert d["local"] == fmnetweb.__version__
        assert d["local_build"] == 7
        assert d["send_callsign"] is True
    finally:
        await e.close()


async def test_update_get_reads_status_file(tmp_path):
    e = await _env(tmp_path)
    try:
        e.write_status(**AVAILABLE)
        d = await (await e.client.get("/api/update", headers=e.auth)).json()
        for k, v in AVAILABLE.items():
            assert d[k] == v
    finally:
        await e.close()


async def test_update_changes_between_local_and_remote(tmp_path):
    e = await _env(tmp_path)
    try:
        e.build_file.write_text("3\n")
        e.write_status(**dict(AVAILABLE, remote_build=5))
        path = e.status_path.with_name("update-changes.json")

        async def get():
            return await (await e.client.get("/api/update", headers=e.auth)).json()
        assert (await get())["changes"] == []        # keine Liste: Update geht trotzdem
        path.write_text("kaputt", encoding="utf-8")
        assert (await get())["changes"] == []
        path.write_text(json.dumps([
            {"build": 4, "version": "1.0.1", "date": "2026-01-02", "de": ["vier"], "en": ["four"]},
            {"build": 5, "version": "1.0.2", "de": ["fünf", 7, "", "x" * 999], "en": "falsch"},
            {"build": 3, "de": ["installiert"]}, {"build": 6, "de": ["zu neu"]},
            {"build": "5", "de": ["Text"]}, "Unsinn"]), encoding="utf-8")
        got = (await get())["changes"]
        assert [c["build"] for c in got] == [5, 4]
        assert got[0]["de"] == ["fünf", "x" * 300] and got[0]["en"] == []
        assert got[1] == {"build": 4, "version": "1.0.1", "date": "2026-01-02",
                          "de": ["vier"], "en": ["four"]}
        e.write_status(**dict(AVAILABLE, state="current", remote_build=5))
        assert (await get())["changes"] == []
    finally:
        await e.close()


def test_changes_file_has_entry_for_this_version():
    root = Path(fmnetweb.__file__).parent
    items = json.loads((root / "static/changes.json").read_text(encoding="utf-8"))
    assert items[0]["version"] == fmnetweb.__version__
    builds = [i["build"] for i in items]
    assert builds == sorted(builds, reverse=True)
    for i in items:
        assert i["de"] and len(i["de"]) == len(i["en"])


async def test_update_get_ignores_status_from_before_install(tmp_path):
    # Statusdatei vom letzten Check vor einer Installation per lokalem Paket:
    # nicht die alte Version melden, sondern die laufende und die BUILD-Datei.
    e = await _env(tmp_path)
    try:
        e.build_file.write_text("27\n")
        e.write_status(state="current", msg="Version 0.0.1 (Build 26) ist aktuell",
                       local="0.0.1", local_build=26, remote="0.0.1", remote_build=26)
        d = await (await e.client.get("/api/update", headers=e.auth)).json()
        assert d["local"] == fmnetweb.__version__
        assert d["local_build"] == 27
        assert d["state"] == "unknown"
        assert d["msg"] == ""
        # gleiche Version, nur neuerer Build: ebenfalls veraltet
        e.write_status(**dict(AVAILABLE, local_build=26, remote_build=27))
        d = await (await e.client.get("/api/update", headers=e.auth)).json()
        assert d["local_build"] == 27
        assert d["state"] == "unknown"
        r = await e.client.post("/api/update/install", headers=e.auth)
        assert r.status == 409
    finally:
        await e.close()


async def test_update_get_sanitizes_bad_status(tmp_path):
    e = await _env(tmp_path)
    try:
        e.write_status(state="<script>", msg="x" * 1000, remote_build="viel")
        d = await (await e.client.get("/api/update", headers=e.auth)).json()
        assert d["state"] == "unknown"
        assert len(d["msg"]) <= 200
        assert d.get("remote_build") is None
        e.status_path.write_text("kein json", encoding="utf-8")
        d = await (await e.client.get("/api/update", headers=e.auth)).json()
        assert d["state"] == "unknown"
    finally:
        await e.close()


async def test_update_check_writes_request_file(tmp_path):
    e = await _env(tmp_path)
    try:
        r = await e.client.post("/api/update/check", headers=e.auth)
        assert r.status == 200
        assert (await r.json())["ok"] is True
        assert e.req_check.exists()
        # Solange die Anforderung nicht abgeholt ist: "wird geprüft"
        d = await (await e.client.get("/api/update", headers=e.auth)).json()
        assert d["state"] == "checking"
    finally:
        await e.close()


async def test_update_install_only_when_available(tmp_path):
    e = await _env(tmp_path)
    try:
        r = await e.client.post("/api/update/install", headers=e.auth)
        assert r.status == 409
        assert not e.req_install.exists()
        e.write_status(**dict(AVAILABLE, state="current"))
        r = await e.client.post("/api/update/install", headers=e.auth)
        assert r.status == 409
        assert not e.req_install.exists()
        e.write_status(**AVAILABLE)
        r = await e.client.post("/api/update/install", headers=e.auth)
        assert r.status == 200
        assert (await r.json())["ok"] is True
        assert e.req_install.exists()
        d = await (await e.client.get("/api/update", headers=e.auth)).json()
        assert d["state"] == "updating"
    finally:
        await e.close()


async def test_update_posts_reject_foreign_origin(tmp_path):
    e = UpdEnv(tmp_path, web_password_hash="")
    await e.start()
    try:
        e.write_status(**AVAILABLE)
        bad = {"Origin": "https://boese.example"}
        assert (await e.client.post("/api/update/check", headers=bad)).status == 403
        assert (await e.client.post("/api/update/install", headers=bad)).status == 403
        assert not e.req_check.exists() and not e.req_install.exists()
    finally:
        await e.close()


async def test_update_request_file_content_is_not_a_parameter(tmp_path):
    """Die Anforderungsdatei trägt keine Daten aus der Anfrage."""
    e = await _env(tmp_path)
    try:
        e.write_status(**AVAILABLE)
        r = await e.client.post("/api/update/install", headers=e.auth,
                                json={"url": "http://boese.example/x.tar.gz"})
        assert r.status == 200
        assert "boese" not in e.req_install.read_text()
    finally:
        await e.close()


async def test_update_send_callsign_via_settings(tmp_path):
    e = await _env(tmp_path)
    try:
        r = await e.client.post("/api/settings", headers=e.auth,
                                json={"update_send_callsign": False})
        assert (await r.json())["ok"] is True
        assert e.station.cfg.update_send_callsign is False
        raw = json.loads(e.cfg_path.read_text(encoding="utf-8"))
        assert raw["update_send_callsign"] is False
        assert raw["callsign"] == "DL1ABC-APP"
        d = await (await e.client.get("/api/update", headers=e.auth)).json()
        assert d["send_callsign"] is False
    finally:
        await e.close()


async def test_stale_request_file_not_reported_as_pending(tmp_path):
    """Hängt eine Anforderung (z. B. Startlimit von systemd), meldet der Dienst
    nach UPDATE_REQ_STALE_S nicht mehr ewig "wird geprüft" (Knopf wieder frei)."""
    import os
    import time
    from fmnetweb import web as W
    e = await _env(tmp_path)
    try:
        e.write_status(**dict(AVAILABLE, state="current"))
        await e.client.post("/api/update/check", headers=e.auth)
        old = time.time() - W.UPDATE_REQ_STALE_S - 5
        os.utime(str(e.req_check), (old, old))
        d = await (await e.client.get("/api/update", headers=e.auth)).json()
        assert d["state"] == "current"
        # erneut anfordern erneuert die Datei
        await e.client.post("/api/update/check", headers=e.auth)
        d = await (await e.client.get("/api/update", headers=e.auth)).json()
        assert d["state"] == "checking"
    finally:
        await e.close()

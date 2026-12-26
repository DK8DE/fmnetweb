"""Anforderung/Antwort der root-Hilfsdienste (Netzwerk, Herunterfahren)."""
from __future__ import annotations

import json
import os

import pytest

from fmnetweb import helper_io as H
from fmnetweb import network as N
from fmnetweb import power as P


def test_roundtrip_removes_request(tmp_path):
    P.write_request(tmp_path, {"id": "1", "action": "reboot"})
    req = tmp_path / "power-request.json"
    if os.name == "posix":
        assert req.stat().st_mode & 0o777 == 0o600
    assert H.take_request(req) == {"id": "1", "action": "reboot"}
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("raw", ["", "[1]", "{", "x" * (H.MAX_REQUEST + 1)])
def test_invalid_request_is_removed(tmp_path, raw):
    req = tmp_path / "r.json"
    req.write_text(raw, encoding="utf-8")
    assert H.take_request(req) is None
    assert not req.exists()


def test_directory_as_request_is_removed(tmp_path):
    req = tmp_path / "r.json"
    (req / "x").mkdir(parents=True)
    assert H.take_request(req) is None
    assert not req.exists()


@pytest.mark.skipif(os.name != "posix", reason="Links nur unter Linux")
def test_links_are_not_followed(tmp_path):
    secret = tmp_path / "secret"
    secret.write_text(json.dumps({"action": "reboot"}), encoding="utf-8")
    req = tmp_path / "r.json"
    req.symlink_to(secret)
    assert H.take_request(req) is None
    assert secret.exists() and not req.is_symlink()
    status = tmp_path / "status.json"
    status.symlink_to(secret)
    H.write_status(status, {"id": "1"})
    assert not status.is_symlink()
    assert json.loads(secret.read_text(encoding="utf-8")) == {"action": "reboot"}


def test_status_is_not_in_user_writable_dir():
    for mod in (N, P):
        assert mod.STATUS_FILE.parent == H.RUN_DIR
        assert mod.STATUS_FILE.parent != mod.REQUEST_FILE.parent


def test_wait_status(tmp_path):
    f = tmp_path / "s.json"
    H.write_status(f, {"id": "a", "state": "done", "ok": True})
    assert H.wait_status(f, "a", 1, "x")["ok"] is True
    assert H.wait_status(f, "b", 0.1, "keine Antwort")["error"] == "keine Antwort"

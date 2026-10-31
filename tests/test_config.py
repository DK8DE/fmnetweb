from __future__ import annotations

import os
import sys

import pytest

from fmnetweb.config import (
    Config, check_password, hash_password, load, merge_form, public_dict, save, validate,
)


def test_defaults_when_missing(tmp_path):
    cfg = load(tmp_path / "x.json")
    assert cfg.default_tg == 31061
    assert cfg.monitor_tgs == [262, 31061]
    assert cfg.favorite_tgs == [31061, 262, 20, 9990]


def test_unknown_keys_ignored(tmp_path):
    p = tmp_path / "c.json"
    p.write_text('{"callsign": "DL1ABC", "bogus": 1}', encoding="utf-8")
    assert load(p).callsign == "DL1ABC"


def test_roundtrip_and_mode(tmp_path):
    p = tmp_path / "c.json"
    cfg = Config(callsign="DL1ABC", auth_key="geheim", monitor_tgs=[1, 2])
    save(cfg, p)
    assert load(p) == cfg
    if sys.platform != "win32":
        assert p.stat().st_mode & 0o777 == 0o600


def test_validate_rejects_bad_values():
    cfg, errors = validate({"callsign": "", "default_tg": "abc", "web_port": "70000", "rx_buffer_ms": "5"})
    assert cfg is None
    assert set(errors) == {"callsign", "default_tg", "web_port", "rx_buffer_ms"}


def test_validate_ok_uppercases_and_parses():
    cfg, errors = validate({"callsign": "dl1abc-r", "default_tg": "91", "monitor_tgs": "262, 9990"})
    assert errors == {}
    assert cfg.callsign == "DL1ABC-R"
    assert cfg.default_tg == 91
    assert cfg.monitor_tgs == [262, 9990]


def test_validate_ports_must_differ():
    cfg, errors = validate({"callsign": "DL1ABC", "web_port": 80, "ca_port": 80})
    assert cfg is None and "web_port" in errors


def test_validate_bad_callsign_and_ranges():
    _, errors = validate({"callsign": "x!", "scan_hold_s": 2, "max_tx_s": 601,
                          "favorite_tgs": "0,5", "sw": ""})
    assert {"callsign", "scan_hold_s", "max_tx_s", "favorite_tgs", "sw"} <= set(errors)


def test_save_is_atomic(tmp_path, monkeypatch):
    p = tmp_path / "c.json"
    save(Config(callsign="DL1ABC"), p)

    def boom(*a, **k):
        raise OSError("kaputt")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        save(Config(callsign="DL9XYZ"), p)
    monkeypatch.undo()
    assert load(p).callsign == "DL1ABC"


def test_merge_keeps_auth_key_when_blank():
    old = Config(callsign="DL1ABC", auth_key="alt", web_password_hash="h")
    cfg, errors = merge_form(old, {"callsign": "DL1ABC", "auth_key": "", "default_tg": "91"})
    assert errors == {}
    assert cfg.auth_key == "alt"
    assert cfg.default_tg == 91
    assert cfg.web_password_hash == "h"
    cfg2, _ = merge_form(old, {"auth_key": "neu"})
    assert cfg2.auth_key == "neu" and cfg2.callsign == "DL1ABC"


def test_monitor_list_parsing():
    cfg, errors = validate({"callsign": "DL1ABC", "monitor_tgs": "262, 9990,262"})
    assert errors == {}
    assert cfg.monitor_tgs == [262, 9990]


def test_password_hash():
    h = hash_password("a")
    assert h.startswith("pbkdf2$200000$")
    assert check_password("a", h)
    assert not check_password("b", h)
    assert not check_password("a", "")
    assert not check_password("a", "müll")


def test_public_dict_hides_secrets():
    d = public_dict(Config(callsign="DL1ABC", auth_key="x", web_password_hash="h"))
    assert "auth_key" not in d and "web_password_hash" not in d
    assert d["auth_key_set"] is True
    assert public_dict(Config())["auth_key_set"] is False


def test_merge_web_password_set_keep_clear():
    old = Config(callsign="DL1ABC", web_password_hash="h")
    cfg, errors = merge_form(old, {"web_password": ""})
    assert errors == {} and cfg.web_password_hash == "h"
    cfg, errors = merge_form(old, {"web_password": "abc"})
    assert cfg is None and "web_password" in errors
    assert "mindestens 4" in errors["web_password"]
    cfg, errors = merge_form(old, {"web_password": "geheim1"})
    assert errors == {} and check_password("geheim1", cfg.web_password_hash)
    cfg, errors = merge_form(old, {"web_password_clear": True, "web_password": "x"})
    assert errors == {} and cfg.web_password_hash == ""
    cfg, errors = merge_form(old, {"web_password_clear": False})
    assert errors == {} and cfg.web_password_hash == "h"


def test_public_dict_web_password_set():
    assert public_dict(Config(web_password_hash="h"))["web_password_set"] is True
    d = public_dict(Config())
    assert d["web_password_set"] is False and "web_password_hash" not in d

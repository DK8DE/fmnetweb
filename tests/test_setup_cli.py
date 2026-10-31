from __future__ import annotations

import sys

import pytest

from fmnetweb import setup_cli
from fmnetweb.config import check_password, load


def test_writes_valid_config(tmp_path):
    p = tmp_path / "config.json"
    rc = setup_cli.main(["--config", str(p), "--callsign", "DF6AX-iOS",
                         "--auth-key", "geheim", "--web-password", "pw123",
                         "--web-port", "8443", "--ca-port", "8080"])
    assert rc == 0
    cfg = load(p)
    assert cfg.callsign == "DF6AX-iOS"  # Schreibweise bleibt erhalten
    assert cfg.auth_key == "geheim"
    assert cfg.web_port == 8443
    assert cfg.ca_port == 8080
    assert check_password("pw123", cfg.web_password_hash)
    if sys.platform != "win32":
        assert p.stat().st_mode & 0o777 == 0o600


def test_second_call_only_updates_port(tmp_path):
    p = tmp_path / "config.json"
    setup_cli.main(["--config", str(p), "--callsign", "DL1ABC",
                    "--auth-key", "geheim", "--web-password", "pw123"])
    before = load(p)
    rc = setup_cli.main(["--config", str(p), "--web-port", "9443"])
    assert rc == 0
    after = load(p)
    assert after.web_port == 9443
    assert after.callsign == "DL1ABC"
    assert after.auth_key == "geheim"
    assert after.web_password_hash == before.web_password_hash


def test_servers_option(tmp_path):
    p = tmp_path / "config.json"
    setup_cli.main(["--config", str(p), "--callsign", "DL1ABC",
                    "--auth-key", "k", "--web-password", "pw",
                    "--servers", "127.0.0.1, 127.0.0.2"])
    assert load(p).servers == ["127.0.0.1", "127.0.0.2"]


def test_new_config_requires_callsign_and_key(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("FMNW_KEY", raising=False)
    monkeypatch.delenv("FMNW_WEBPW", raising=False)
    p = tmp_path / "config.json"
    rc = setup_cli.main(["--config", str(p), "--web-port", "8443"])
    assert rc != 0
    assert not p.exists()
    err = capsys.readouterr().err
    assert "Rufzeichen" in err and "Reflektor-Passwort" in err
    assert "Web-Passwort" not in err


def test_web_password_is_optional(tmp_path, monkeypatch):
    monkeypatch.delenv("FMNW_WEBPW", raising=False)
    p = tmp_path / "config.json"
    rc = setup_cli.main(["--config", str(p), "--callsign", "DL1ABC",
                         "--auth-key", "geheim"])
    assert rc == 0
    assert load(p).web_password_hash == ""
    # leeres --web-password setzt kein Passwort
    assert setup_cli.main(["--config", str(p), "--web-password", ""]) == 0
    assert load(p).web_password_hash == ""
    # später gesetztes Passwort wird gehasht, ein Port-Update behält es
    assert setup_cli.main(["--config", str(p), "--web-password", "neu"]) == 0
    h = load(p).web_password_hash
    assert check_password("neu", h)
    assert setup_cli.main(["--config", str(p), "--web-port", "9443"]) == 0
    assert load(p).web_password_hash == h


def test_invalid_values_rejected(tmp_path, capsys):
    p = tmp_path / "config.json"
    rc = setup_cli.main(["--config", str(p), "--callsign", "x",
                         "--auth-key", "k", "--web-password", "pw"])
    assert rc != 0
    assert not p.exists()
    assert "Rufzeichen" in capsys.readouterr().err


def test_same_ports_rejected(tmp_path):
    p = tmp_path / "config.json"
    rc = setup_cli.main(["--config", str(p), "--callsign", "DL1ABC",
                         "--auth-key", "k", "--web-password", "pw",
                         "--web-port", "8443", "--ca-port", "8443"])
    assert rc != 0


def test_secrets_from_environment(tmp_path, monkeypatch):
    p = tmp_path / "config.json"
    monkeypatch.setenv("FMNW_KEY", "envkey")
    monkeypatch.setenv("FMNW_WEBPW", "envpw")
    assert setup_cli.main(["--config", str(p), "--callsign", "DL1ABC"]) == 0
    cfg = load(p)
    assert cfg.auth_key == "envkey"
    assert check_password("envpw", cfg.web_password_hash)
    # Update: Umgebungsvariablen überschreiben eine vorhandene Konfiguration nicht
    monkeypatch.setenv("FMNW_KEY", "anders")
    monkeypatch.setenv("FMNW_WEBPW", "anders")
    assert setup_cli.main(["--config", str(p), "--web-port", "8443"]) == 0
    after = load(p)
    assert after.auth_key == "envkey"
    assert after.web_password_hash == cfg.web_password_hash

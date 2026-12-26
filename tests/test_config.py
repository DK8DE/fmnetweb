from __future__ import annotations

import os
import sys

import pytest

from fmnetweb.config import (
    Config, check_password, hash_password, load, merge_form, public_dict, save, validate,
)


def test_defaults_when_missing(tmp_path):
    cfg = load(tmp_path / "x.json")
    assert cfg.default_tg == 262
    assert cfg.monitor_tgs == [262]
    assert cfg.favorite_tgs == [262, 20]
    assert cfg.api_enabled is False
    assert cfg.api_port == 4242
    assert cfg.api_require_password is True
    assert cfg.idle_s == 120
    assert cfg.opus_bitrate == 20000
    assert cfg.recordings_max == 20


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


def test_recordings_max_range():
    cfg, errors = validate({"callsign": "DL1ABC"})
    assert errors == {}
    assert cfg.recordings_max == 20
    cfg, errors = validate({"callsign": "DL1ABC", "recordings_max": "7"})
    assert errors == {}
    assert cfg.recordings_max == 7
    cfg, errors = validate({"callsign": "DL1ABC", "recordings_max": 0})
    assert cfg is None
    assert "recordings_max" in errors
    cfg, errors = validate({"callsign": "DL1ABC", "recordings_max": 101})
    assert cfg is None
    assert "recordings_max" in errors


def test_opus_bitrate_default_and_steps():
    cfg, errors = validate({"callsign": "DL1ABC"})
    assert errors == {}
    assert cfg.opus_bitrate == 20000
    for rate in (20000, 32000, 48000, 64000, "32000"):
        cfg, errors = validate({"callsign": "DL1ABC", "opus_bitrate": rate})
        assert errors == {}
        assert cfg.opus_bitrate == int(rate)
    cfg, errors = validate({"callsign": "DL1ABC", "opus_bitrate": 24000})
    assert cfg is None
    assert "opus_bitrate" in errors
    cfg, errors = validate({"callsign": "DL1ABC", "opus_bitrate": 16000})
    assert cfg is None
    assert "opus_bitrate" in errors


def test_validate_ok_keeps_callsign_case_and_parses():
    cfg, errors = validate({"callsign": " dl1abc-r ", "default_tg": "91", "monitor_tgs": "262, 9990"})
    assert errors == {}
    assert cfg.callsign == "dl1abc-r"
    assert cfg.default_tg == 91
    assert cfg.monitor_tgs == [262, 9990]


def test_validate_ports_must_differ():
    cfg, errors = validate({"callsign": "DL1ABC", "web_port": 80, "ca_port": 80})
    assert cfg is None and "web_port" in errors
    _, errors = validate({"callsign": "DL1ABC", "web_port": 443, "ca_port": 80,
                          "api_port": 443})
    assert "api_port" in errors
    _, errors = validate({"callsign": "DL1ABC", "web_port": 443, "ca_port": 80,
                          "api_port": 80})
    assert "api_port" in errors


def test_load_old_file_without_api_fields(tmp_path):
    p = tmp_path / "c.json"
    p.write_text('{"callsign": "DL1ABC", "web_port": 443, "ca_port": 80}',
                 encoding="utf-8")
    cfg = load(p)
    assert cfg.api_enabled is False
    assert cfg.api_port == 4242
    assert cfg.api_require_password is True
    assert cfg.idle_s == 120


def test_idle_s_range():
    assert _ok(idle_s=0).idle_s == 0
    assert _ok(idle_s="30").idle_s == 30
    _, errors = validate({"callsign": "DL1ABC", "idle_s": 3601})
    assert "idle_s" in errors


def test_validate_bad_callsign_and_ranges():
    _, errors = validate({"callsign": "x!", "scan_hold_s": 2, "max_tx_s": 601,
                          "favorite_tgs": "0,5"})
    assert {"callsign", "scan_hold_s", "max_tx_s", "favorite_tgs"} <= set(errors)


def test_monitor_tgs_limited_to_net_rule():
    # FM-Funknetz: max. 30 Monitor-TGs, 2 davon belegen die SSTV-TGs
    ok, errors = validate({"callsign": "DL1ABC", "monitor_tgs": list(range(1, 29))})
    assert ok is not None and len(ok.monitor_tgs) == 28
    _, errors = validate({"callsign": "DL1ABC", "monitor_tgs": list(range(1, 30))})
    assert "monitor_tgs" in errors and "28" in errors["monitor_tgs"]


def test_load_truncates_too_many_monitor_tgs(tmp_path):
    import json
    path = tmp_path / "c.json"
    path.write_text(json.dumps({"callsign": "DL1ABC", "monitor_tgs": list(range(1, 41)),
                                "sw": "SvxLink", "sw_ver": "24.02"}), encoding="utf-8")
    cfg = load(path)
    assert cfg.monitor_tgs == list(range(1, 29))
    assert not hasattr(cfg, "sw")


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


# --- F4: Station (Position, Locator) und APRS --------------------------------

def _ok(**kw):
    data = {"callsign": "DL1ABC"}
    data.update(kw)
    cfg, errors = validate(data)
    assert errors == {}, errors
    return cfg


def test_new_fields_defaults():
    cfg = Config()
    assert (cfg.lat, cfg.lon, cfg.website) == ("", "", "")
    assert cfg.aprs_enabled is False
    assert cfg.aprs_callsign == ""
    assert cfg.aprs_interval_min == 30
    assert cfg.aprs_comment == "FMNetWeb FM-Funknetz"
    assert cfg.aprs_symbol == "/r"
    assert cfg.aprs_server == "rotate.aprs2.net:14580"


def test_old_config_without_new_fields_loads(tmp_path):
    p = tmp_path / "c.json"
    p.write_text('{"callsign": "DL1ABC", "locator": "JO62QM", "qth": "Berlin"}',
                 encoding="utf-8")
    cfg = load(p)
    assert cfg.callsign == "DL1ABC" and cfg.qth == "Berlin"
    assert cfg.lat == "" and cfg.aprs_enabled is False
    assert cfg.aprs_interval_min == 30


def test_lat_lon_parsing_comma_and_format():
    cfg = _ok(lat="51,0061", lon=" 8.210641 ")
    assert cfg.lat == "51.006100"
    assert cfg.lon == "8.210641"
    cfg = _ok(lat="-33.8688", lon="-74,006")
    assert (cfg.lat, cfg.lon) == ("-33.868800", "-74.006000")
    cfg = _ok(lat="90", lon="-180")
    assert (cfg.lat, cfg.lon) == ("90.000000", "-180.000000")


def test_lat_lon_invalid():
    _, errors = validate({"callsign": "DL1ABC", "lat": "91", "lon": "181"})
    assert set(errors) == {"lat", "lon"}
    assert "Breitengrad" in errors["lat"] and "-90" in errors["lat"]
    assert "Längengrad" in errors["lon"]
    _, errors = validate({"callsign": "DL1ABC", "lat": "abc", "lon": "nan"})
    assert set(errors) == {"lat", "lon"}
    _, errors = validate({"callsign": "DL1ABC", "lat": "51.0", "lon": ""})
    assert set(errors) == {"lon"}
    _, errors = validate({"callsign": "DL1ABC", "lat": "", "lon": "8.2"})
    assert set(errors) == {"lat"}


def test_locator_from_lat_lon():
    assert _ok(lat="51.006100", lon="8.210641").locator == "JO41ca"
    assert _ok(lat="52.5200", lon="13.4050").locator == "JO62qm"
    # Randwerte erzeugen gültige Locator
    assert _ok(lat="90", lon="180").locator == "RR99xx"
    assert _ok(lat="-90", lon="-180").locator == "AA00aa"


def test_lat_lon_from_locator():
    cfg = _ok(locator="jo62QM")
    assert cfg.locator == "JO62qm"
    assert abs(float(cfg.lat) - 52.52) <= 0.05
    assert abs(float(cfg.lon) - 13.375) <= 0.05
    cfg = _ok(locator="jo62")
    assert cfg.locator == "JO62"
    assert (cfg.lat, cfg.lon) == ("52.500000", "13.000000")


def test_locator_and_lat_lon_both_kept():
    cfg = _ok(locator="JO62qm", lat="51.0", lon="8.0")
    assert (cfg.locator, cfg.lat, cfg.lon) == ("JO62qm", "51.000000", "8.000000")


def test_locator_invalid():
    for bad in ("JO6", "ZZ00", "JO62qz", "JO62q", "J062", "JO62qm12"):
        _, errors = validate({"callsign": "DL1ABC", "locator": bad})
        assert "locator" in errors, bad
        assert "Locator" in errors["locator"]


def test_merge_recomputes_derived_values():
    old = _ok(lat="52.52", lon="13.405")  # Locator berechnet
    assert old.locator == "JO62qm"
    cfg, errors = merge_form(old, {"lat": "51.0061", "lon": "8.210641", "locator": "JO62qm"})
    assert errors == {} and cfg.locator == "JO41ca"
    old = _ok(locator="JO62qm")  # Position berechnet
    cfg, errors = merge_form(old, {"locator": "JO41ca", "lat": old.lat, "lon": old.lon})
    assert errors == {} and cfg.locator == "JO41ca"
    assert abs(float(cfg.lat) - 51.02) < 0.05 and abs(float(cfg.lon) - 8.21) < 0.05
    # selbst eingegebene Werte bleiben stehen
    old = _ok(locator="JO62qm", lat="51.0", lon="8.0")
    cfg, errors = merge_form(old, {"lat": "50.0"})
    assert errors == {} and cfg.locator == "JO62qm" and cfg.lat == "50.000000"


def test_website_and_qth_limits():
    cfg = _ok(website=" dl1abc.de ", qth="Berlin", sysop="Hans")
    assert cfg.website == "dl1abc.de"
    _, errors = validate({"callsign": "DL1ABC", "website": "x" * 101})
    assert "website" in errors and "100" in errors["website"]


def test_aprs_validation_ok():
    cfg = _ok(aprs_enabled=True, locator="JO62qm", aprs_callsign="dl1abc-9",
              aprs_interval_min="10", aprs_comment="Hallo", aprs_symbol="\\r",
              aprs_server="euro.aprs2.net:14580")
    assert cfg.aprs_enabled is True
    assert cfg.aprs_callsign == "DL1ABC-9"
    assert cfg.aprs_interval_min == 10
    assert cfg.aprs_symbol == "\\r"
    assert _ok(aprs_enabled="on", locator="JO62").aprs_enabled is True
    assert _ok(aprs_enabled=False).aprs_enabled is False
    assert Config().sstv_auto_rx is False
    assert Config().sstv_auto_rx_closed is False
    assert _ok(sstv_auto_rx=False).sstv_auto_rx is False
    assert _ok(sstv_auto_rx_closed=False).sstv_auto_rx_closed is False
    assert _ok(sstv_auto_rx="on").sstv_auto_rx is True
    assert _ok().sstv_auto_rx is False
    assert _ok().sstv_auto_rx_closed is False
    assert _ok(aprs_symbol="Dr").aprs_symbol == "Dr"
    assert _ok(aprs_callsign="").aprs_callsign == ""


def test_aprs_validation_errors():
    _, errors = validate({"callsign": "DL1ABC", "aprs_callsign": "DL1ABC-16",
                          "aprs_interval_min": "9", "aprs_comment": "x" * 44,
                          "aprs_symbol": "r", "aprs_server": "kaputt"})
    assert set(errors) == {"aprs_callsign", "aprs_interval_min", "aprs_comment",
                           "aprs_symbol", "aprs_server"}
    _, errors = validate({"callsign": "DL1ABC", "aprs_interval_min": "121",
                          "aprs_symbol": "xr", "aprs_callsign": "DL1ABC-R"})
    assert set(errors) == {"aprs_interval_min", "aprs_symbol", "aprs_callsign"}
    _, errors = validate({"callsign": "DL1ABC", "aprs_server": "host:70000"})
    assert "aprs_server" in errors


def test_aprs_enabled_requires_position():
    _, errors = validate({"callsign": "DL1ABC", "aprs_enabled": True})
    assert errors == {"aprs_enabled": "Für APRS wird eine Position benötigt"}


def test_aprs_effective_callsign():
    from fmnetweb.config import aprs_callsign
    assert aprs_callsign(Config(callsign="DL1ABC-APP")) == "DL1ABC-10"
    assert aprs_callsign(Config(callsign="DL1ABC", aprs_callsign="DL1ABC-7")) == "DL1ABC-7"


def test_aprs_enabled_with_unusable_default_callsign():
    _, errors = validate({"callsign": "DL1ABCDE", "aprs_enabled": True, "locator": "JO62"})
    assert "aprs_callsign" in errors


def test_position_helper():
    from fmnetweb.config import position
    assert position(Config()) is None
    assert position(Config(lat="51.000000", lon="8.000000")) == (51.0, 8.0)
    lat, lon = position(Config(locator="JO62QM"))  # alte Datei ohne lat/lon
    assert abs(lat - 52.52) < 0.05 and abs(lon - 13.375) < 0.05


def test_public_dict_contains_new_fields():
    d = public_dict(Config(lat="1.000000", lon="2.000000", website="x.de",
                           aprs_enabled=True))
    for k in ("lat", "lon", "locator", "qth", "sysop", "website", "aprs_enabled",
              "aprs_callsign", "aprs_interval_min", "aprs_comment", "aprs_symbol",
              "aprs_server", "sstv_auto_rx", "sstv_auto_rx_closed", "idle_s",
              "api_enabled", "api_port", "api_require_password", "opus_bitrate"):
        assert k in d, k
    assert d["opus_bitrate"] == 20000
    assert d["aprs_enabled"] is True
    assert d["sstv_auto_rx"] is False
    assert d["sstv_auto_rx_closed"] is False
    assert d["idle_s"] == 120
    assert d["api_enabled"] is False
    assert d["api_port"] == 4242


# --- Rufzeichen-Schreibweise bleibt unverändert ---------------------------------

def test_callsign_case_kept_validate_and_merge():
    cfg = _ok(callsign="DF6AX-iOS")
    assert cfg.callsign == "DF6AX-iOS"
    cfg2, errors = merge_form(cfg, {"callsign": "  DF6AX-iOS  ", "default_tg": "262"})
    assert errors == {} and cfg2.callsign == "DF6AX-iOS"
    cfg3, errors = merge_form(cfg, {"default_tg": "91"})
    assert errors == {} and cfg3.callsign == "DF6AX-iOS"
    _, errors = validate({"callsign": "DF6AX-i0S!"})
    assert "callsign" in errors


def test_aprs_callsign_still_uppercase():
    from fmnetweb.config import aprs_callsign
    cfg = _ok(callsign="df6ax-iOS", aprs_enabled=True, locator="JO41")
    assert cfg.callsign == "df6ax-iOS"
    assert aprs_callsign(cfg) == "DF6AX-10"


# --- Laden: beschädigte/handbearbeitete Datei --------------------------------

import json as _json  # noqa: E402
import logging as _logging  # noqa: E402


def _write(tmp_path, text: str):
    p = tmp_path / "c.json"
    p.write_text(text, encoding="utf-8")
    return p


def test_load_converts_numeric_strings(tmp_path):
    p = _write(tmp_path, '{"callsign": "DL1ABC", "max_tx_s": "180", "scan_hold_s": " 30 "}')
    cfg = load(p)
    assert cfg.max_tx_s == 180 and isinstance(cfg.max_tx_s, int)
    assert cfg.scan_hold_s == 30


def test_load_invalid_fields_fall_back_to_defaults_with_warning(tmp_path, caplog):
    p = _write(tmp_path, '{"callsign": "DF6AX-iOS", "max_tx_s": "abc", "scan_hold_s": 0,'
                         ' "rx_buffer_ms": null, "aprs_interval_min": Infinity,'
                         ' "monitor_tgs": "x", "aprs_symbol": 5, "qth": "Berlin",'
                         ' "default_tg": 262}')
    with caplog.at_level(_logging.WARNING):
        cfg = load(p)
    d = Config()
    assert cfg.callsign == "DF6AX-iOS"
    assert cfg.max_tx_s == d.max_tx_s and cfg.scan_hold_s == d.scan_hold_s
    assert cfg.rx_buffer_ms == d.rx_buffer_ms
    assert cfg.aprs_interval_min == d.aprs_interval_min
    assert cfg.monitor_tgs == d.monitor_tgs and cfg.aprs_symbol == d.aprs_symbol
    assert cfg.qth == "Berlin" and cfg.default_tg == 262
    text = caplog.text
    for name in ("max_tx_s", "scan_hold_s", "rx_buffer_ms", "aprs_interval_min",
                 "monitor_tgs", "aprs_symbol"):
        assert name in text
    assert "Vorgabe" in text


def test_load_keeps_callsign_exactly_even_if_unusual(tmp_path):
    p = _write(tmp_path, '{"callsign": "dl1abc-App", "max_tx_s": "kaputt"}')
    assert load(p).callsign == "dl1abc-App"
    p = _write(tmp_path, '{"callsign": "x!", "port": 5308}')
    assert load(p).callsign == "x!"


@pytest.mark.parametrize("text", ["", "{kaputt", "[]", "null", "42", "\xff\xfe",
                                  "[" * 100000])
def test_load_damaged_file_never_crashes(tmp_path, caplog, text):
    p = tmp_path / "c.json"
    p.write_bytes(text.encode("latin-1"))
    with caplog.at_level(_logging.WARNING):
        cfg = load(p)
    assert cfg == Config()
    assert "Konfiguration" in caplog.text


def test_load_cross_field_errors_resolved(tmp_path):
    p = _write(tmp_path, _json.dumps({
        "callsign": "DL1ABC", "lat": "51.0", "web_port": 8080, "ca_port": 8080,
        "aprs_enabled": True}))
    cfg = load(p)
    assert cfg.lat == "" and cfg.lon == ""
    assert cfg.web_port != cfg.ca_port
    assert cfg.aprs_enabled is False


def test_load_keeps_password_hash(tmp_path):
    h = hash_password("geheim")
    p = _write(tmp_path, _json.dumps({"callsign": "DL1ABC", "web_password_hash": h,
                                      "max_tx_s": []}))
    cfg = load(p)
    assert cfg.web_password_hash == h and cfg.max_tx_s == 180


def test_validate_infinite_number_is_error_not_crash():
    cfg, errors = validate({"callsign": "DL1ABC", "max_tx_s": float("inf"),
                            "port": float("nan")})
    assert cfg is None and {"max_tx_s", "port"} <= set(errors)


def test_load_does_not_derive_and_keeps_aprs_with_locator_only(tmp_path):
    p = _write(tmp_path, '{"callsign": "DL1ABC", "locator": "JO62qm", "aprs_enabled": true}')
    cfg = load(p)
    assert cfg.locator == "JO62qm" and cfg.lat == "" and cfg.aprs_enabled is True


def test_server_addresses_defaults():
    cfg = Config()
    assert cfg.live_server == "mqtt.fm-funknetz.de:1883"   # offizielles MQTT
    assert cfg.dashboard_url == "https://dashboard.fm-funknetz.de"
    assert not hasattr(cfg, "status_urls")
    assert cfg.chat_url == "https://chat.fm-funknetz.de/"


def test_old_sstv_auto_rx_sets_closed_switch(tmp_path):
    p = tmp_path / "c.json"
    p.write_text('{"callsign": "DL1ABC", "sstv_auto_rx": false}', encoding="utf-8")
    cfg = load(p)
    assert cfg.sstv_auto_rx is False
    assert cfg.sstv_auto_rx_closed is False
    p.write_text('{"callsign": "DL1ABC", "sstv_auto_rx": true, "sstv_auto_rx_closed": false}',
                 encoding="utf-8")
    cfg = load(p)
    assert cfg.sstv_auto_rx is True
    assert cfg.sstv_auto_rx_closed is False


def test_old_live_server_migrated_on_load(tmp_path):
    p = _write(tmp_path, '{"callsign": "DL1ABC", "live_server": "status.thueringen.link:443", '
                         '"status_urls": ["http://1.reflector-network.eu:58091/status"]}')
    cfg = load(p)
    assert cfg.live_server == "mqtt.fm-funknetz.de:1883"


def test_server_addresses_validation_ok():
    cfg = _ok(live_server="mqtt.example.org:8883", dashboard_url=" https://dash.example.org/ ",
              chat_url="")
    assert cfg.live_server == "mqtt.example.org:8883"
    assert cfg.dashboard_url == "https://dash.example.org"   # ohne Schrägstrich am Ende
    assert cfg.chat_url == ""                                  # leer = kein Chat-Reiter


def test_server_addresses_validation_errors():
    _, errors = validate({"callsign": "DL1ABC", "live_server": "ohneport",
                          "dashboard_url": "ftp://x", "chat_url": "javascript:alert(1)"})
    assert set(errors) == {"live_server", "dashboard_url", "chat_url"}
    _, errors = validate({"callsign": "DL1ABC", "dashboard_url": ""})
    assert set(errors) == {"dashboard_url"}


def test_buddies_validation(tmp_path):
    assert Config().buddies == []
    cfg, errors = validate({"callsign": "DL1ABC", "buddies": "dl2xyz, DO7XY-app;DL2XYZ"})
    assert not errors
    assert cfg.buddies == ["DL2XYZ", "DO7XY-APP"]
    _, errors = validate({"callsign": "DL1ABC", "buddies": "DL2XYZ, ä!"})
    assert "buddies" in errors
    _, errors = validate({"callsign": "DL1ABC", "buddies": ",".join("DL%dAA" % i for i in range(51))})
    assert "buddies" in errors
    p = tmp_path / "c.json"
    save(cfg, p)
    assert load(p).buddies == ["DL2XYZ", "DO7XY-APP"]
    assert load(p).buddy_switch == []
    assert load(p).favorite_switch_tgs == []
    named, errors = validate({
        "callsign": "DL1ABC",
        "buddies": "DL2XYZ",
        "buddy_names": {"dl2xyz": "  Hans  ", "DO7XY": "Weg"},
    })
    assert not errors
    assert named.buddy_names == {"DL2XYZ": "Hans"}
    _, errors = validate({"callsign": "DL1ABC", "buddy_names": {"DL2XYZ": "x" * 41}})
    assert "buddy_names" in errors


def test_switch_lists_subset_and_old_file(tmp_path):
    cfg, errors = validate({
        "callsign": "DL1ABC",
        "buddies": "DL2XYZ, DO7XY",
        "buddy_switch": "DL2XYZ, DL9ZZZ",
        "favorite_tgs": [262, 91],
        "favorite_switch_tgs": [91, 20],
    })
    assert not errors
    assert cfg.buddy_switch == ["DL2XYZ"]
    assert cfg.favorite_switch_tgs == [91]
    p = tmp_path / "old.json"
    p.write_text('{"callsign": "DL1ABC", "buddies": ["DL2XYZ"], "favorite_tgs": [262]}',
                 encoding="utf-8")
    old = load(p)
    assert old.buddies == ["DL2XYZ"]
    assert old.buddy_switch == []
    assert old.favorite_tgs == [262]
    assert old.favorite_switch_tgs == []
    merged, errors = merge_form(old, {"buddies": "DO7XY"})
    assert not errors
    assert merged.buddies == ["DO7XY"]
    assert merged.buddy_switch == []

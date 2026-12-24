"""Serielle Sendetaste (fmnetweb/static/serial_ptt.js) – läuft per Node, sonst übersprungen."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SERIAL = ROOT / "fmnetweb/static/serial_ptt.js"
NODE = shutil.which("node")
if NODE and NODE.startswith("/mnt/"):
    NODE = None


def run_js(body: str):
    if not NODE:
        pytest.skip("node nicht installiert")
    script = "const s = require(%s);\n%s" % (json.dumps(str(SERIAL)), body)
    r = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_idle_ignores_unstable_lines():
    r = run_js(
        "const samples = ["
        "{clearToSend: true, dataSetReady: true, dataCarrierDetect: false},"
        "{clearToSend: true, dataSetReady: true, dataCarrierDetect: false},"
        "{clearToSend: true, dataSetReady: false, dataCarrierDetect: true},"
        "{clearToSend: true, dataSetReady: true, dataCarrierDetect: false},"
        "{clearToSend: true, dataSetReady: true, dataCarrierDetect: false},"
        "{clearToSend: true, dataSetReady: true, dataCarrierDetect: false},"
        "{clearToSend: true, dataSetReady: true, dataCarrierDetect: false}"
        "];"
        "console.log(JSON.stringify(s.stableIdle(samples)));"
    )
    assert r == {"clearToSend": True, "dataSetReady": True, "dataCarrierDetect": False}


def test_press_when_cts_or_dsr_leaves_idle():
    r = run_js(
        "const idle = {clearToSend: true, dataSetReady: true, dataCarrierDetect: true};"
        "const f = (cts, dsr, dcd) => s.pressedOf("
        "{clearToSend: cts, dataSetReady: dsr, dataCarrierDetect: dcd}, idle);"
        "console.log(JSON.stringify([f(true, true, true), f(false, true, true),"
        " f(true, false, true), f(true, true, false), f(true, true, true)]));"
    )
    assert r == [False, True, True, True, False]


def test_inverted_adapter_uses_idle_level():
    r = run_js(
        "const idle = {clearToSend: false, dataSetReady: false};"
        "console.log(JSON.stringify(["
        "s.pressedOf({clearToSend: false, dataSetReady: false}, idle),"
        "s.pressedOf({clearToSend: true, dataSetReady: false}, idle)]));"
    )
    assert r == [False, True]


def test_line_down_is_per_input():
    r = run_js(
        "const idle = {clearToSend: true, dataSetReady: true, dataCarrierDetect: true};"
        "const now = {clearToSend: false, dataSetReady: true, dataCarrierDetect: true};"
        "console.log(JSON.stringify(["
        "s.lineDown(now, idle, 'clearToSend'),"
        "s.lineDown(now, idle, 'dataSetReady'),"
        "s.lineDown(now, idle, 'dataCarrierDetect')]));"
    )
    assert r == [True, False, False]


def test_default_map_is_ptt_and_latch_only_for_ptt():
    r = run_js(
        "const d = s.defaultMap();"
        "const w = s.writeMap({"
        "clearToSend: {action: 'scan', latch: true},"
        "dataSetReady: {action: 'ptt', latch: true},"
        "dataCarrierDetect: {action: 'mute', latch: true}"
        "});"
        "console.log(JSON.stringify([d.clearToSend, d.dataSetReady, w.clearToSend, w.dataSetReady, w.dataCarrierDetect]));"
    )
    assert r[0] == {"action": "ptt", "latch": False}
    assert r[1] == {"action": "ptt", "latch": False}
    assert r[2] == {"action": "scan", "latch": False}
    assert r[3] == {"action": "ptt", "latch": True}
    assert r[4] == {"action": "mute", "latch": False}


def test_output_map_defaults_off_and_keeps_chosen_signal():
    r = run_js(
        "const d = s.defaultMap();"
        "const w = s.writeMap({"
        "clearToSend: {action: 'ptt', latch: false},"
        "outputs: {dataTerminalReady: 'buddy2', requestToSend: 'sstv', extra: 'nope'}"
        "});"
        "const bad = s.writeMap({outputs: {dataTerminalReady: 'ptt', requestToSend: 'monitor'}});"
        "console.log(JSON.stringify([d.outputs, w.outputs, w.clearToSend, bad.outputs]));"
    )
    assert r[0] == {"dataTerminalReady": "off", "requestToSend": "off"}
    assert r[1] == {"dataTerminalReady": "buddy2", "requestToSend": "sstv"}
    assert r[2] == {"action": "ptt", "latch": False}
    assert r[3] == {"dataTerminalReady": "off", "requestToSend": "monitor"}


def test_signal_on_matches_buddy_monitor_and_jump():
    r = run_js(
        "const info = {"
        "active: [{tg: 26262, call: 'DL1ABC-APP'}, {tg: 99, call: 'DK8DE'}],"
        "buddies: ['DL1ABC', 'DO7XY'],"
        "buddySwitch: ['DO7XY'],"
        "monitor: [26262],"
        "favoriteSwitch: [262],"
        "own: 'DK8DE'"
        "};"
        "const star = {active: [{tg: 5, call: 'DO7XY'}], buddies: ['DO7XY'], buddySwitch: ['DO7XY'],"
        " monitor: [5], favoriteSwitch: [5], own: 'DK8DE'};"
        "console.log(JSON.stringify(["
        "s.signalOn('buddy', info), s.signalOn('buddy2', info), s.signalOn('monitor', info), s.signalOn('jump', info),"
        "s.signalOn('buddy', star), s.signalOn('buddy2', star), s.signalOn('monitor', star), s.signalOn('jump', star),"
        "s.signalOn('off', star), s.signalOn('buddy', {active: [{tg: 1, call: 'DK8DE-L'}], buddies: ['DK8DE'], own: 'DK8DE'}),"
        "s.signalOn('sstv', {sstv: true}), s.signalOn('sstv', {sstv: false}), s.signalOn('sstv', star)"
        "]));"
    )
    assert r == [True, False, True, False, True, True, True, True, False, False, True, False, False]


def test_pages_load_serial_ptt():
    page = (ROOT / "fmnetweb/static/index.html").read_text(encoding="utf-8")
    settings = (ROOT / "fmnetweb/static/settings.html").read_text(encoding="utf-8")
    app = (ROOT / "fmnetweb/static/app.js").read_text(encoding="utf-8")
    devices = (ROOT / "fmnetweb/static/settings_devices.js").read_text(encoding="utf-8")
    assert page.index("/static/serial_ptt.js") < page.index("/static/app.js")
    assert settings.index("/static/serial_ptt.js") < settings.index("/static/settings_devices.js")
    assert 'id="serial-ptt"' in settings and 'id="serial-connect"' in settings
    assert 'id="serial-disconnect"' in settings
    assert 'id="serial-cts"' in settings and 'id="serial-dsr"' in settings and 'id="serial-dcd"' in settings
    assert 'id="serial-dtr"' in settings and 'id="serial-rts"' in settings
    assert 'id="serial-cts-latch"' in settings
    assert "Nächste aktive TG" in settings and "Audio stumm" in settings
    assert "Buddy spricht" in settings and "Sofort-Wechsel aktiv" in settings
    assert "SSTV aktiv" in settings
    assert "wantOutputs" in app and "serialApplyOutputs" in app
    assert "setSignals" in (ROOT / "fmnetweb/static/serial_ptt.js").read_text(encoding="utf-8")
    assert "HW-PTT über Serial" in settings
    assert "readMap" in devices and "writeMap" in devices
    assert "fmnw-serial-map" in (ROOT / "fmnetweb/static/serial_ptt.js").read_text(encoding="utf-8")
    assert "serialLine" in app and "serialNextTg" in app
    assert "muteRx('serial'" in app
    assert "SERIAL_RECENT_S = 10" in app
    assert "Serielle Sendetaste" not in settings
    assert "pttSource !== 'serial'" in app
    assert "pressPtt('serial')" in app
    assert "serialPtt.autoConnect()" in app
    assert 'id="k-scan"' in page
    assert 'id="sstv-dot"' in page

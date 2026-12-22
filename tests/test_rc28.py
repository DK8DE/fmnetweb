"""RC-28-Auswertung (fmnetweb/static/rc28.js) – läuft per Node, sonst übersprungen.

Die Meldungen stammen aus einer Aufnahme am echten Gerät (Icom RC-28, 31.10.2026).
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
RC28 = ROOT / "fmnetweb/static/rc28.js"
NODE = shutil.which("node")
if NODE and NODE.startswith("/mnt/"):
    NODE = None   # Windows-Node unter WSL kann /mnt-Pfade nicht laden


def run_js(body: str):
    if not NODE:
        pytest.skip("node nicht installiert")
    script = "const rc = require(%s);\n%s" % (json.dumps(str(RC28)), body)
    r = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def rep(hexstr: str) -> list[int]:
    data = [int(x, 16) for x in hexstr.split()]
    return data + [0] * (32 - len(data))


IDLE = rep("01 00 00 00 00 07 32 31 30")
RIGHT_1 = rep("01 01 00 01 00 07 32 31 30")
LEFT_5 = rep("01 05 00 02 00 07 32 31 30")
TX_DOWN = rep("01 00 00 00 00 06 32 31 30")
F1_DOWN = rep("01 00 00 00 00 05 32 31 30")
F2_DOWN = rep("01 00 00 00 00 03 32 31 30")
TURN_WHILE_TX = rep("01 03 00 01 00 06 32 31 30")


def parse(*reports):
    return run_js("console.log(JSON.stringify(%s.map((b) => rc.parseReport(b))));" % json.dumps(list(reports)))


def test_parse_rotation_direction_and_steps():
    r = parse(RIGHT_1, LEFT_5, IDLE)
    assert [x["steps"] for x in r] == [1, -5, 0]


def test_parse_buttons_active_low():
    r = parse(IDLE, TX_DOWN, F1_DOWN, F2_DOWN, TURN_WHILE_TX)
    assert r[0]["buttons"] == {"tx": False, "f1": False, "f2": False}
    assert r[1]["buttons"] == {"tx": True, "f1": False, "f2": False}
    assert r[2]["buttons"] == {"tx": False, "f1": True, "f2": False}
    assert r[3]["buttons"] == {"tx": False, "f1": False, "f2": True}
    assert r[4] == {"steps": 3, "buttons": {"tx": True, "f1": False, "f2": False}}


def test_parse_rejects_foreign_or_short_reports():
    r = parse([2, 1, 0, 1, 0, 7], [1, 1, 0])
    assert r == [None, None]


def test_led_report_bits_active_low():
    r = run_js(
        "const f = (l) => Array.from(rc.ledReport(l));"
        "console.log(JSON.stringify([f({}), f({tx: true}), f({f1: true}), f({f2: true}),"
        " f({link: true}), f({tx: true, f1: true, f2: true, link: true})]));"
    )
    assert all(len(x) == 32 and x[0] == 1 and not any(x[2:]) for x in r)
    # Am Gerät beobachtet: 0e = TX, 0d = F-1, 0b = F-2, 07 = LINK, 0f = alle aus
    assert [x[1] for x in r] == [0x0F, 0x0E, 0x0D, 0x0B, 0x07, 0x00]


def test_stepper_groups_fine_steps_and_resets_on_reverse():
    r = run_js(
        "const s = rc.makeStepper(30);"
        "const out = [];"
        "for (let i = 0; i < 29; i++) out.push(s(1));"      # 29 Schritte: noch nichts
        "out.push(s(1));"                                   # 30.: ein TG-Schritt
        "out.push(s(65));"                                  # schnell: zwei weitere, Rest 5
        "out.push(s(-29));"                                 # Umkehr verwirft den Rest
        "out.push(s(-1));"
        "console.log(JSON.stringify(out));"
    )
    assert sum(r[:29]) == 0
    assert r[29:] == [1, 2, 0, -1]


def test_device_handler_reports_button_edges_and_steps():
    r = run_js(
        "const ev = [];"
        "const d = new rc.Rc28({onStep: (n) => ev.push(['step', n]),"
        " onButton: (k, down) => ev.push([k, down])});"
        "d.setStepsPerTg(2);"
        "const send = (b) => d.onReport({data: new DataView(new Uint8Array(b).buffer)});"
        "send(%s); send(%s); send(%s); send(%s); send(%s);"
        "console.log(JSON.stringify(ev));"
        % (json.dumps(TX_DOWN), json.dumps(TX_DOWN), json.dumps(TURN_WHILE_TX),
           json.dumps(IDLE), json.dumps(LEFT_5))
    )
    assert r == [["tx", True], ["step", 1], ["tx", False], ["step", -1], ["step", -1]]


def test_device_lost_releases_held_buttons():
    r = run_js(
        "const ev = [];"
        "const d = new rc.Rc28({onButton: (k, down) => ev.push([k, down])});"
        "const dev = {opened: true, removeEventListener() {}};"
        "d.dev = dev;"
        "d.onReport({data: new DataView(new Uint8Array(%s).buffer)});"
        "d.lost(dev);"
        "console.log(JSON.stringify([ev, d.connected()]));" % json.dumps(TX_DOWN)
    )
    assert r == [[["tx", True], ["tx", False]], False]


def test_index_loads_rc28_before_app():
    page = (ROOT / "fmnetweb/static/index.html").read_text(encoding="utf-8")
    assert page.index("/static/rc28.js") < page.index("/static/app.js")
    # Bedienfeld für den RC-28 steht in den Einstellungen
    settings = (ROOT / "fmnetweb/static/settings.html").read_text(encoding="utf-8")
    assert settings.index("/static/rc28.js") < settings.index("/static/settings_devices.js")
    assert 'id="rc"' in settings and 'id="rc-connect"' in settings

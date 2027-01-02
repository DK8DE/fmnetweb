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
        "{clearToSend: true, dataSetReady: true, dataCarrierDetect: false, ringIndicator: false},"
        "{clearToSend: true, dataSetReady: true, dataCarrierDetect: false, ringIndicator: false},"
        "{clearToSend: true, dataSetReady: false, dataCarrierDetect: true, ringIndicator: true},"
        "{clearToSend: true, dataSetReady: true, dataCarrierDetect: false, ringIndicator: false},"
        "{clearToSend: true, dataSetReady: true, dataCarrierDetect: false, ringIndicator: false},"
        "{clearToSend: true, dataSetReady: true, dataCarrierDetect: false, ringIndicator: false},"
        "{clearToSend: true, dataSetReady: true, dataCarrierDetect: false, ringIndicator: false}"
        "];"
        "console.log(JSON.stringify(s.stableIdle(samples)));"
    )
    assert r == {"clearToSend": True, "dataSetReady": True, "dataCarrierDetect": False, "ringIndicator": False}


def test_press_when_cts_or_dsr_leaves_idle():
    r = run_js(
        "const idle = {clearToSend: true, dataSetReady: true, dataCarrierDetect: true, ringIndicator: true};"
        "const f = (cts, dsr, dcd, ri) => s.pressedOf("
        "{clearToSend: cts, dataSetReady: dsr, dataCarrierDetect: dcd, ringIndicator: ri}, idle);"
        "console.log(JSON.stringify([f(true, true, true, true), f(false, true, true, true),"
        " f(true, false, true, true), f(true, true, false, true), f(true, true, true, false),"
        " f(true, true, true, true)]));"
    )
    assert r == [False, True, True, True, True, False]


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
        "const idle = {clearToSend: true, dataSetReady: true, dataCarrierDetect: true, ringIndicator: true};"
        "const now = {clearToSend: false, dataSetReady: true, dataCarrierDetect: true, ringIndicator: false};"
        "console.log(JSON.stringify(["
        "s.lineDown(now, idle, 'clearToSend'),"
        "s.lineDown(now, idle, 'dataSetReady'),"
        "s.lineDown(now, idle, 'dataCarrierDetect'),"
        "s.lineDown(now, idle, 'ringIndicator')]));"
    )
    assert r == [True, False, False, True]


def test_default_map_is_ptt_and_latch_only_for_ptt():
    r = run_js(
        "const d = s.defaultMap();"
        "const w = s.writeMap({"
        "clearToSend: {action: 'scan', latch: true, double: 'mute'},"
        "dataSetReady: {action: 'ptt', latch: true, double: 'next'},"
        "dataCarrierDetect: {action: 'mute', latch: true, double: 'nope'},"
        "ringIndicator: {action: 'ptt', latch: true, double: 'scan'}"
        "});"
        "console.log(JSON.stringify([d.clearToSend, d.dataSetReady, d.ringIndicator, w.clearToSend, w.dataSetReady, w.dataCarrierDetect, w.ringIndicator]));"
    )
    assert r[0] == {"action": "ptt", "latch": False, "double": "off"}
    assert r[1] == {"action": "ptt", "latch": False, "double": "off"}
    assert r[2] == {"action": "off", "latch": False, "double": "off"}
    assert r[3] == {"action": "scan", "latch": False, "double": "mute"}
    assert r[4] == {"action": "ptt", "latch": True, "double": "next"}
    assert r[5] == {"action": "mute", "latch": False, "double": "off"}
    assert r[6] == {"action": "ptt", "latch": True, "double": "scan"}
    extra = run_js(
        "const w = s.writeMap({"
        "clearToSend: {action: 'micmute', latch: true, double: 'buddy2'},"
        "dataSetReady: {action: 'favactive', latch: false, double: 'home'},"
        "dataCarrierDetect: {action: 'volup', latch: false, double: 'voldown'},"
        "ringIndicator: {action: 'back', latch: false, double: 'sstvmute'}"
        "});"
        "console.log(JSON.stringify([w.clearToSend, w.dataSetReady, w.dataCarrierDetect, w.ringIndicator]));"
    )
    assert extra[0] == {"action": "micmute", "latch": False, "double": "buddy2"}
    assert extra[1] == {"action": "favactive", "latch": False, "double": "home"}
    assert extra[2] == {"action": "volup", "latch": False, "double": "voldown"}
    assert extra[3] == {"action": "back", "latch": False, "double": "sstvmute"}


def test_output_map_defaults_off_and_keeps_chosen_signal():
    r = run_js(
        "const d = s.defaultMap();"
        "const w = s.writeMap({"
        "clearToSend: {action: 'ptt', latch: false},"
        "outputs: {dataTerminalReady: 'buddy2', requestToSend: 'sstv', txd: 'ptt', extra: 'nope'},"
        "blinks: {dataTerminalReady: 'monitor', requestToSend: 'ptt', txd: 'jump', extra: 'nope'}"
        "});"
            "const bad = s.writeMap({outputs: {dataTerminalReady: 'nope', requestToSend: 'monitor', txd: 'nope'},"
            " blinks: {dataTerminalReady: 'nope', requestToSend: 'buddy', txd: 'nope'}});"
        "const kept = s.writeMap({outputs: {dataTerminalReady: 'buddy'}});"
        "console.log(JSON.stringify([d.outputs, d.blinks, w.outputs, w.blinks, w.clearToSend, bad.outputs, bad.blinks, kept.blinks]));"
    )
    assert r[0] == {"dataTerminalReady": "off", "requestToSend": "off", "txd": "off"}
    assert r[1] == {"dataTerminalReady": "off", "requestToSend": "off", "txd": "off"}
    assert r[2] == {"dataTerminalReady": "buddy2", "requestToSend": "sstv", "txd": "ptt"}
    assert r[3] == {"dataTerminalReady": "monitor", "requestToSend": "ptt", "txd": "jump"}
    assert r[4] == {"action": "ptt", "latch": False, "double": "off"}
    assert r[5] == {"dataTerminalReady": "off", "requestToSend": "monitor", "txd": "off"}
    assert r[6] == {"dataTerminalReady": "off", "requestToSend": "buddy", "txd": "off"}
    assert r[7] == {"dataTerminalReady": "off", "requestToSend": "off", "txd": "off"}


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
        "s.signalOn('sstv', {sstv: true}), s.signalOn('sstv', {sstv: false}), s.signalOn('sstv', star),"
        "s.signalOn('ptt', {ptt: true}), s.signalOn('ptt', {ptt: false}), s.signalOn('ptt', star),"
        "s.signalOn('mute', {mute: true}), s.signalOn('mute', {mute: false}), s.signalOn('mute', star),"
        "s.signalOn('buddyhold', {buddyhold: true}), s.signalOn('scanhold', {scanhold: true}),"
        "s.signalOn('sstvtx', {sstvtx: true}), s.signalOn('sstvmute', {sstvmute: true}),"
        "s.signalOn('micmute', {micmute: true}), s.signalOn('rx', {rx: true}),"
        "s.signalOn('link', {link: true}), s.signalOn('scan', {scan: true}),"
        "s.signalOn('scan', star)"
        "]));"
    )
    assert r == [True, False, True, False, True, True, True, True, False, False, True, False, False, True, False, False,
                 True, False, False, True, True, True, True, True, True, True, True, False]


def test_led_mode_priority():
    r = run_js(
        "const blink = {steady: false, blink: true, mode: 'blink'};"
        "const steady = {steady: true, blink: false, mode: 'steady'};"
        "console.log(JSON.stringify(["
        "s.ledMode(false, false).mode, s.ledMode(true, false).mode, s.ledMode(false, true).mode,"
        "s.ledMode(true, true).mode,"
        "s.ledMode(true, true, blink).mode, s.ledMode(true, true, steady).mode,"
        "s.ledMode(true, false, {steady: true, blink: true, mode: 'blink'}).mode,"
        "s.ledMode(false, true, {steady: true, blink: true, mode: 'steady'}).mode"
        "]));"
    )
    assert r == ["off", "steady", "blink", "steady", "steady", "blink", "steady", "blink"]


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
    assert 'id="serial-dsr-name"' in settings and '>RSD<' in settings
    assert 'id="serial-ri"' in settings
    assert 'id="serial-dtr"' in settings and 'id="serial-rts"' in settings and 'id="serial-txd"' in settings
    assert 'id="serial-dtr-blink"' in settings and 'id="serial-rts-blink"' in settings and 'id="serial-txd-blink"' in settings
    assert 'id="serial-dtr-test"' in settings and 'id="serial-rts-test"' in settings and 'id="serial-txd-test"' in settings
    assert 'id="serial-dtr-blink-test"' in settings and 'id="serial-rts-blink-test"' in settings and 'id="serial-txd-blink-test"' in settings
    assert "wantOutputs" in devices and "ledTest" in devices
    assert "DTR dauer leuchten" in settings and "DTR blinken" in settings
    serial_src = (ROOT / "fmnetweb/static/serial_ptt.js").read_text(encoding="utf-8")
    assert "break: !!level.txd" in serial_src
    assert "writer.write(chunk)" in serial_src
    assert "self.txdHeld()" in serial_src
    assert "api.ledMode(steady, blink, serialLedPrev[pin])" in app
    assert "<= 15" in app
    serial = (ROOT / "fmnetweb/static/serial_ptt.js").read_text(encoding="utf-8")
    assert "ringIndicator" in serial
    assert "out.ringIndicator" not in serial
    assert "k === 'ringIndicator'" in serial
    assert "RI" in devices
    assert 'id="serial-cts-latch"' in settings
    assert 'id="serial-cts-double"' in settings and 'id="serial-ri-double"' in settings
    assert settings.count('>Einfachklick<') == 4 and settings.count('>Doppelklick<') == 4
    assert 'id="serial-cts-name"' in settings and 'id="serial-ri-name"' in settings
    assert 'id="serial-lines"' not in settings
    assert "serial-on" in devices and "dev.down[key]" in devices
    assert "SERIAL_DBL_MS" in app
    assert "Nächste aktive TG" in settings and "Audio stumm" in settings
    assert "Mikrofon stumm" in settings and "Nächster aktiver Buddy" in settings
    assert "Nächste aktive Favoriten-TG" in settings and "Nächste Favoriten-TG" in settings
    assert "Vorherige Favoriten-TG" in settings and "Standard-TG" in settings
    assert "Vorherige TG" in settings and "Buddy mit zwei Sternen" in settings
    assert "Lautstärke lauter" in settings and "Lautstärke leiser" in settings
    assert "SSTV-Töne stumm" in settings
    assert settings.count('value="micmute"') == 14 and settings.count('value="favactive"') == 8
    assert "serialMicMute" in app and "serialHomeTg" in app and "serialBackTg" in app
    assert "Buddy spricht" in settings and "Sofort-Wechsel aktiv" in settings
    assert "Buddy-Nachlauf" in settings and "Suchlauf hält auf einer TG" in settings
    assert "Eigenes SSTV wird gesendet" in settings and "Funknetz verbunden" in settings
    assert "setupSerialTips" in devices and "serial-tip" in devices
    assert "SSTV aktiv" in settings and 'value="ptt">PTT' in settings
    assert settings.count('value="mute">Stummgeschaltet') == 6
    assert "mute: rxMutes.size > 0" in app
    assert "ptt: !pttRefused && (pttDown || pttLatched || serialLatchWant || serialHold.size > 0)" in app
    assert "serialApplyOutputs();" in app
    assert "fmnw-ptt-latch" in devices and "applyLatchChecks" in devices
    assert "wantOutputs" in app and "serialApplyOutputs" in app
    assert "setSignals" in (ROOT / "fmnetweb/static/serial_ptt.js").read_text(encoding="utf-8")
    assert "HW-PTT über Serial" in settings
    assert "readMap" in devices and "writeMap" in devices
    assert "fmnw-serial-map" in (ROOT / "fmnetweb/static/serial_ptt.js").read_text(encoding="utf-8")
    assert "serialLine" in app and "serialNextTg" in app
    assert "muteRx('serial'" in app
    assert "SERIAL_RECENT_S = 10" in app
    assert "Serielle Sendetaste" not in settings
    assert "pttSource === 'serial'" in app
    assert "pressPtt('serial')" in app
    assert "serialPtt.autoConnect()" in app
    assert 'id="k-scan"' in page
    assert 'id="sstv-dot"' in page

# Nachgebauter Anschluss: zählt Öffnen und Abfragen, Lesefehler und Hänger lassen sich auslösen.
FAKE = r"""
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const listeners = {};
globalThis.document = { visibilityState: 'visible', addEventListener(n, f) { listeners[n] = f; } };
function show(state) { document.visibilityState = state; listeners.visibilitychange(); }
function fakePort() {
  const p = { opens: 0, polls: 0, reads: 0, mode: 'ok', readable: null, writable: null, fail: null,
    sig: { clearToSend: true, dataSetReady: true, dataCarrierDetect: true, ringIndicator: true } };
  const stream = () => new ReadableStream({ start(c) {
    p.fail = () => { p.readable = stream(); c.error(new Error('Break')); };
  } });
  p.open = async () => {
    p.opens++; p.mode = 'ok'; p.readable = stream(); p.writable = {};
  };
  p.close = async () => { p.readable = null; p.writable = null; };
  p.setSignals = async () => {};
  p.getSignals = () => {
    p.polls++;
    if (p.mode === 'hang') return new Promise(() => {});
    if (p.mode === 'error') return Promise.reject(new Error('weg'));
    return Promise.resolve(Object.assign({}, p.sig));
  };
  return p;
}
const seen = [];
const make = () => new s.SerialPtt({ onLine: (k, on) => seen.push([k, on]) });
const end = (v) => { console.log(JSON.stringify(v)); process.exit(0); };
"""


def test_reads_again_after_read_error():
    r = run_js(FAKE + """(async () => {
  const p = fakePort(), d = make();
  await d.open(p);
  await wait(50);
  p.fail();
  await wait(250);
  end([p.readable.locked, p.opens]);
})();""")
    assert r == [True, 1]


def test_hanging_and_failing_poll_reopen_the_port():
    for mode in ("hang", "error"):
        r = run_js(FAKE + """(async () => {
  const p = fakePort(), d = make();
  await d.open(p);
  await wait(150);
  p.mode = '%s';
  await wait(2600);
  p.sig.clearToSend = false;
  await wait(100);
  p.sig.clearToSend = true;
  await wait(100);
  end([p.opens, d.connected(), seen]);
})();""" % mode)
        assert r == [2, True, [["clearToSend", True], ["clearToSend", False]]], mode


def test_worker_clock_polls_in_hidden_tab():
    # Der Browser bremst setTimeout im verdeckten Tab. Hier steht es dort ganz still.
    r = run_js(FAKE + """
const realTimeout = setTimeout, realInterval = setInterval;
globalThis.setTimeout = (f, ms) => realTimeout(() => { if (document.visibilityState !== 'hidden') f(); }, ms);
const pause = (ms) => new Promise((r) => realTimeout(r, ms));
let workers = 0;
globalThis.Worker = class {
  constructor() { workers++; this.t = realInterval(() => this.onmessage && this.onmessage({}), 20); }
  terminate() { workers--; clearInterval(this.t); }
};
(async () => {
  const p = fakePort(), d = make();
  await d.open(p);
  await pause(150);
  show('hidden');
  await pause(50);
  let late = false;
  d.after(100, () => { late = true; });
  p.polls = 0;
  p.sig.clearToSend = false;
  await pause(120);
  p.sig.clearToSend = true;
  await pause(200);
  const hidden = [p.polls >= 8, late, workers, seen.slice()];
  show('visible');
  await pause(100);
  end([hidden, workers, p.opens]);
})();""")
    assert r == [[True, True, 1, [["clearToSend", True], ["clearToSend", False]]], 0, 1]


def test_long_background_reopens_after_key_is_released():
    r = run_js(FAKE + """(async () => {
  const p = fakePort(), d = make();
  const back = (ms) => { show('hidden'); d.hiddenAt = Date.now() - ms; show('visible'); };
  await d.open(p);
  await wait(150);
  back(5000);
  await wait(100);
  const kurz = p.opens;
  p.sig.clearToSend = false;
  await wait(100);
  back(120000);
  await wait(150);
  const gedrueckt = [p.opens, d.down.clearToSend];
  p.sig.clearToSend = true;
  await wait(200);
  const los = p.opens;
  p.sig.clearToSend = false;
  await wait(100);
  end([kurz, gedrueckt, los, p.opens, seen]);
})();""")
    down, up = ["clearToSend", True], ["clearToSend", False]
    assert r == [1, [1, True], 2, 2, [down, up, down]]


def test_slow_adapter_is_reopened_once():
    # Antwortet der Adapter nur träge statt gar nicht, half bisher nur Neuladen.
    r = run_js(FAKE + """(async () => {
  const p = fakePort(), d = make();
  await d.open(p);
  await wait(150);
  const quick = p.getSignals;
  let slow = true;
  p.getSignals = async () => { if (slow) await wait(80); return quick(); };
  const open = p.open;
  p.open = async () => { slow = false; return open(); };
  await wait(2000);
  const st = await d.takeStats();
  end([p.opens, st.slow, d.connected()]);
})();""")
    assert r == [2, 1, True]


# Seite und eigener Thread: Der Thread läuft in einem zweiten Kontext mit eigenen Globalen.
REMOTE = r"""
const vm = require('vm'), fs = require('fs');
let ctx = null, stopped = 0, serialThere = true;
const port = fakePort();
globalThis.localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
globalThis.Worker = class {
  constructor() {
    const self = this;
    ctx = vm.createContext({ setTimeout, clearTimeout, setInterval, clearInterval, isSecureContext: true, console,
      navigator: serialThere ? { serial: { getPorts: async () => [port] } } : {},
      postMessage: (m) => setImmediate(() => self.onmessage && self.onmessage({ data: m })) });
    vm.runInContext(fs.readFileSync(%s, 'utf8'), ctx);
    setImmediate(() => ctx.FMNW_SERIAL.runWorker());
  }
  postMessage(m) { setTimeout(() => ctx.onmessage && ctx.onmessage({ data: m }), 1); }
  terminate() { stopped++; ctx.onmessage = null; this.onmessage = null; }
};
Object.defineProperty(globalThis, 'navigator', { value: { serial: { getPorts: async () => [port] } }, configurable: true });
globalThis.isSecureContext = true;
""" % json.dumps(str(SERIAL))


def test_thread_reports_keys_jobs_and_outputs():
    r = run_js(FAKE + REMOTE + """(async () => {
  let opened = 0, beats = 0;
  const sets = [];
  port.setSignals = async (v) => { sets.push(v.dataTerminalReady); };
  const d = s.createPtt({ onLine: (k, on) => seen.push([k, on]), onOpen: () => { opened++; }, onBeat: () => { beats++; } });
  const ok = await d.autoConnect();
  await wait(150);
  port.sig.clearToSend = false;
  await wait(60);
  port.sig.clearToSend = true;
  await wait(60);
  const ran = [];
  d.after(60, () => ran.push('a'));
  d.cancel(d.after(60, () => ran.push('b')));
  d.wantOutputs({ dataTerminalReady: 'steady' });
  await wait(500);
  const st = await d.takeStats();
  end([ok, opened, seen, ran, sets.slice(-1), beats >= 2, st.polls > 20, d.local === null]);
})();""")
    assert r == [True, 1, [["clearToSend", True], ["clearToSend", False]], ["a"], [True], True, True, True]


def test_thread_without_serial_falls_back_to_page():
    r = run_js(FAKE + REMOTE + """(async () => {
  serialThere = false;
  const d = s.createPtt({ onLine: (k, on) => seen.push([k, on]) });
  const ok = await d.autoConnect();
  await wait(150);
  port.sig.clearToSend = false;
  await wait(60);
  end([ok, stopped, seen, d.local !== null]);
})();""")
    assert r == [True, 1, [["clearToSend", True]], True]


def test_app_double_click_uses_unthrottled_clock():
    app = (ROOT / "fmnetweb/static/app.js").read_text(encoding="utf-8")
    assert "timer: serialPtt.after(SERIAL_DBL_MS" in app
    assert "onBeat: beat" in app
    assert "serialPtt = api.createPtt(" in app
    assert "serialPtt.autoConnect();" in app
    serial = (ROOT / "fmnetweb/static/serial_ptt.js").read_text(encoding="utf-8")
    assert "'funk', 'sstv', 'view'" in serial
    assert "action === 'funk' || action === 'sstv' || action === 'view'" in app
    assert "tab-funk" in app and "tab-sstv" in app


def test_txd_break_is_set_again_while_held():
    r = run_js(FAKE + """(async () => {
  const p = fakePort(), d = make();
  const breaks = [];
  p.setSignals = async (v) => { if (v && Object.prototype.hasOwnProperty.call(v, 'break')) breaks.push(!!v.break); };
  await d.open(p);
  d.wantOutputs({ txd: 'steady' });
  await wait(40);
  const first = breaks.filter(Boolean).length;
  await wait(400);
  end([first >= 1, breaks.filter(Boolean).length > first, breaks[breaks.length - 1]]);
})();""")
    assert r == [True, True, True]


def test_txd_sends_zeros_while_held_and_stops_when_off():
    r = run_js(FAKE + """
function attachWriter(p) {
  const writes = [];
  p.writable = { writes: writes, getWriter() {
    return { write: async (chunk) => { writes.push(Array.from(chunk)); }, releaseLock() {} };
  } };
  return writes;
}
(async () => {
  const p = fakePort(), d = make();
  const writes = attachWriter(p);
  await d.open(p);
  d.wantOutputs({ txd: 'steady' });
  await wait(40);
  const on = writes.length;
  const zeros = on > 0 && writes.every((c) => c.length === 8 && c.every((b) => b === 0));
  d.wantOutputs({ txd: 'off' });
  await wait(40);
  const stopped = writes.length;
  await wait(40);
  end([on >= 1, zeros, writes.length === stopped]);
})();""")
    assert r == [True, True, True]


def test_txd_blink_pauses_zeros_in_the_off_phase():
    r = run_js(FAKE + """
(async () => {
  const p = fakePort(), d = make();
  const writes = [];
  p.writable = { getWriter() {
    return { write: async (chunk) => { writes.push(chunk.length); }, releaseLock() {} };
  } };
  const breaks = [];
  p.setSignals = async (v) => { if (v && Object.prototype.hasOwnProperty.call(v, 'break')) breaks.push(!!v.break); };
  await d.open(p);
  d.wantOutputs({ txd: 'blink' });
  await wait(40);
  const first = writes.length;
  await wait(250);
  const turned = writes.length;
  await wait(80);
  const paused = writes.length;
  const offBreak = breaks[breaks.length - 1];
  await wait(250);
  const again = writes.length;
  end([first >= 1, paused - turned <= 1, offBreak === false, again > paused, breaks[breaks.length - 1] === true]);
})();""")
    assert r == [True, True, True, True, True]


def test_txd_break_returns_after_read_error():
    r = run_js(FAKE + """(async () => {
  const p = fakePort(), d = make();
  const breaks = [];
  p.setSignals = async (v) => { if (v && Object.prototype.hasOwnProperty.call(v, 'break')) breaks.push(!!v.break); };
  await d.open(p);
  d.wantOutputs({ txd: 'steady' });
  await wait(40);
  const before = breaks.length;
  p.fail();
  await wait(40);
  end([breaks.length > before, breaks[breaks.length - 1], p.opens]);
})();""")
    assert r == [True, True, 1]

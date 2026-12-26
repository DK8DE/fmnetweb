# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""HTTP-/WebSocket-Schicht: Login, Einstellungs-API, WebSocket, CA-Download."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import html
import json
import logging
import mimetypes
import os
import plistlib
import re
import secrets
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from aiohttp import WSMsgType, web

from . import __version__
from . import config as C
from . import network as N
from . import power as P
from .api_tcp import ApiTcpServer
from .app import put_bounded

log = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"
LICENSE_FILE = Path(__file__).resolve().parent.parent / "LICENSE"
SKIN_DEFAULT = "standard"
SKIN_ORDER = ("standard", "carbon", "carbongreen", "carbonred", "deepocean", "arctic", "emerald", "violet", "crimson")
SKIN_META = {
    "standard": {"id": "standard", "name": "Standard", "name_en": "Standard", "layout": False},
    "carbon": {"id": "carbon", "name": "Carbon Yellow", "name_en": "Carbon Yellow", "layout": True},
    "carbongreen": {"id": "carbongreen", "name": "Carbon Green", "name_en": "Carbon Green", "layout": True},
    "carbonred": {"id": "carbonred", "name": "Carbon Red", "name_en": "Carbon Red", "layout": True},
    "deepocean": {"id": "deepocean", "name": "Deep Ocean", "name_en": "Deep Ocean", "layout": True},
    "arctic": {"id": "arctic", "name": "Arctic Petrol", "name_en": "Arctic Petrol", "layout": True},
    "emerald": {"id": "emerald", "name": "Emerald", "name_en": "Emerald", "layout": True},
    "violet": {"id": "violet", "name": "Cyber Violet", "name_en": "Cyber Violet", "layout": True},
    "crimson": {"id": "crimson", "name": "Crimson", "name_en": "Crimson", "layout": True},
}
# Frühere Farbnamen auf das nächstliegende verbleibende Thema legen.
SKIN_ALIAS = {"gruen": "emerald", "blau": "deepocean", "orange": "carbon"}
CUSTOM_TG_NAME_MAX = 40
# Update (F7): update.sh (root) schreibt den Status; der Dienst legt nur
# Anforderungsdateien in sein Datenverzeichnis, die systemd-.path-Units auslösen.
UPDATE_STATUS_FILE = Path("/run/fmnetweb/update-status.json")
BUILD_FILE = Path(__file__).resolve().parent.parent / "BUILD"
UPDATE_REQ_CHECK = "update-request-check"
UPDATE_REQ_INSTALL = "update-request-install"
UPDATE_STATES = ("checking", "current", "available", "updating", "updated", "error")
UPDATE_STATUS_MAX = 4096
# Änderungsliste des neuen Pakets (von update.sh geladen), liegt neben dem Status
UPDATE_CHANGES_NAME = "update-changes.json"
UPDATE_CHANGES_MAX = 128 * 1024
# Nicht abgeholte Anforderung gilt danach als hängengeblieben (z. B. systemd hat
# die .path-Unit gestoppt): nicht mehr als "läuft" melden, Knopf wieder frei.
UPDATE_REQ_STALE_S = 180
COOKIE = "fmnw"
COOKIE_MAX_AGE = 30 * 24 * 3600
LOGIN_FREE_FAILS = 5
TEST_TIMEOUT_S = 10.0
WS_CLOSE_AUTH_CHANGED = 4001

TXT_WRONG_PASSWORD = "Falsches Passwort"

_UUID_NS = uuid.uuid5(uuid.NAMESPACE_DNS, "fmnetweb.df6ax.de")


# --- Sitzungs-Cookie ---------------------------------------------------------

def load_secret(data_dir: Path) -> bytes:
    """Liest den Cookie-Schlüssel aus data_dir/secret oder legt ihn neu an."""
    path = Path(data_dir) / "secret"
    try:
        data = path.read_bytes()
        if len(data) >= 32:
            return data
    except FileNotFoundError:
        pass
    data = secrets.token_bytes(32)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name("secret.tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    os.replace(str(tmp), str(path))
    return data


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def custom_tg_load(data_dir: Path) -> dict:
    data = _read_json(Path(data_dir) / "custom-tg-names.json")
    if not isinstance(data, dict):
        return {}
    out = {}
    for key, value in data.items():
        try:
            tg = int(key)
        except (TypeError, ValueError):
            continue
        name = str(value or "").strip()
        if 1 <= tg <= 99999999 and name:
            out[str(tg)] = name[:CUSTOM_TG_NAME_MAX]
    return out


def custom_tg_save(data_dir: Path, names: dict) -> None:
    _write_json(Path(data_dir) / "custom-tg-names.json", names)


AUDIO_FLAGS = ("echoCancellation", "noiseSuppression", "autoGainControl")
AUDIO_HP_DEFAULT = 80
AUDIO_LP_DEFAULT = 7000
AUDIO_HP_MIN, AUDIO_HP_MAX = 40, 400
AUDIO_LP_MIN, AUDIO_LP_MAX = 2500, 7500


def _audio_hz(value: Any, default: int, lo: int, hi: int) -> int:
    if isinstance(value, bool) or value is None:
        return default
    try:
        hz = int(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, hz))


def audio_prefs(data_dir: Path) -> Dict[str, Any]:
    """Mikrofonbearbeitung. Fehlt die Datei oder ein Wert, ist die Bearbeitung an."""
    out: Dict[str, Any] = {"shared": False}
    for name in AUDIO_FLAGS:
        out[name] = True
    out["highpassHz"] = AUDIO_HP_DEFAULT
    out["lowpassHz"] = AUDIO_LP_DEFAULT
    data = _read_json(Path(data_dir) / "audio.json")
    if not isinstance(data, dict):
        return out
    out["shared"] = data.get("shared") is True
    for name in AUDIO_FLAGS:
        if data.get(name) is False:
            out[name] = False
        elif data.get(name) is True:
            out[name] = True
    out["highpassHz"] = _audio_hz(data.get("highpassHz"), AUDIO_HP_DEFAULT,
                                  AUDIO_HP_MIN, AUDIO_HP_MAX)
    out["lowpassHz"] = _audio_hz(data.get("lowpassHz"), AUDIO_LP_DEFAULT,
                                 AUDIO_LP_MIN, AUDIO_LP_MAX)
    if out["highpassHz"] >= out["lowpassHz"]:
        out["highpassHz"] = AUDIO_HP_DEFAULT
        out["lowpassHz"] = AUDIO_LP_DEFAULT
    return out


def lang_active(data_dir: Path) -> str:
    data = _read_json(Path(data_dir) / "lang.json")
    chosen = str(data.get("lang") or "").strip().lower() if isinstance(data, dict) else ""
    return chosen if chosen in ("de", "en") else ""


def _with_lang(page: str, data_dir: Path) -> str:
    lang = lang_active(data_dir)
    if not lang:
        return page
    return page.replace('<html lang="de"',
                        '<html lang="%s" data-lang="%s"' % (lang, lang), 1)


def skin_active(data_dir: Path) -> str:
    data = _read_json(Path(data_dir) / "skin.json")
    chosen = str(data.get("id") or "") if isinstance(data, dict) else ""
    chosen = SKIN_ALIAS.get(chosen, chosen)
    return chosen if chosen in SKIN_META else SKIN_DEFAULT


def render_page(name: str, data_dir: Path) -> str:
    html = (STATIC_DIR / name).read_text(encoding="utf-8")
    skin = skin_active(data_dir)
    meta = SKIN_META[skin]
    html = html.replace('<html lang="de">', '<html lang="de" data-skin="%s">' % skin, 1)
    html = _with_lang(html, data_dir)
    extra_head = '<link rel="stylesheet" href="/static/skins/%s/skin.css">\n' % skin
    extra_body = ""
    if name == "index.html":
        extra_body = ('<script src="/static/layout.js"></script>\n' if meta["layout"]
                      else '<script src="/static/extras.js"></script>\n')
    elif name == "settings.html":
        extra_head += '<link rel="stylesheet" href="/static/settings_layout.css">\n'
        extra_body = ('<script src="/static/settings_skin.js"></script>\n'
                      '<script src="/static/settings_layout.js"></script>\n'
                      '<script src="/static/settings_system.js"></script>\n'
                      '<script src="/static/settings_network.js"></script>\n'
                      '<script src="/static/settings_sstv.js"></script>\n'
                      '<script src="/static/settings_power.js"></script>\n')
    if extra_head:
        html = html.replace("</head>", extra_head + "</head>", 1)
    if extra_body:
        html = html.replace("</body>", extra_body + "</body>", 1)
    return html


def _sig(secret: bytes, expiry: int, pw_hash: str) -> str:
    # Der Passwort-Hash fließt ein: neues Web-Passwort macht alte Cookies ungültig.
    msg = ("%d|%s" % (expiry, pw_hash)).encode("utf-8")
    return hmac.new(secret, msg, hashlib.sha256).hexdigest()


def make_token(secret: bytes, pw_hash: str, now: float) -> str:
    expiry = int(now) + COOKIE_MAX_AGE
    return "%d.%s" % (expiry, _sig(secret, expiry, pw_hash))


def check_token(secret: bytes, pw_hash: str, token: Optional[str], now: float) -> bool:
    if not token or not pw_hash:
        return False
    try:
        exp_s, sig = token.split(".", 1)
        expiry = int(exp_s)
    except ValueError:
        return False
    if expiry < now:
        return False
    return hmac.compare_digest(sig.encode("utf-8", "surrogateescape"),
                               _sig(secret, expiry, pw_hash).encode("ascii"))


def _default_restart() -> None:
    log.info("Neustart des Dienstes wegen Port-Wechsel")
    logging.shutdown()
    os.execv(sys.executable, [sys.executable, "-m", "fmnetweb"] + sys.argv[1:])


def _render_login(error: str, status: int = 200,
                  data_dir: Optional[Path] = None) -> web.Response:
    page = (STATIC_DIR / "login.html").read_text(encoding="utf-8")
    if data_dir is not None:
        page = _with_lang(page, data_dir)
    err = '<p class="error">%s</p>' % html.escape(error) if error else ""
    return web.Response(text=page.replace("{{error}}", err),
                        content_type="text/html", status=status)


# --- Update-Status -----------------------------------------------------------

def _read_build(path: Path) -> Optional[int]:
    try:
        text = Path(path).read_text(encoding="ascii").strip()
    except (OSError, ValueError):
        return None
    return int(text) if text.isdigit() and len(text) <= 9 else None


def _clean_str(v: Any, maxlen: int) -> str:
    return v[:maxlen] if isinstance(v, str) else ""


def _clean_build(v: Any) -> Optional[int]:
    if isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 10 ** 9:
        return v
    return None


def read_update_changes(path: Path, local_build: Optional[int],
                        remote_build: Optional[int]) -> list:
    """Änderungen aller Builds nach dem installierten bis zum angebotenen."""
    if local_build is None or remote_build is None:
        return []
    try:
        with open(str(path), "rb") as fh:
            data = fh.read(UPDATE_CHANGES_MAX + 1)
        raw = json.loads(data.decode("utf-8")) if len(data) <= UPDATE_CHANGES_MAX else []
    except (OSError, ValueError):
        return []
    out = []
    for entry in raw if isinstance(raw, list) else []:
        if not isinstance(entry, dict):
            continue
        build = _clean_build(entry.get("build"))
        if build is None or not local_build < build <= remote_build:
            continue
        item = {"build": build, "version": _clean_str(entry.get("version"), 32),
                "date": _clean_str(entry.get("date"), 10)}
        for lang in ("de", "en"):
            lines = entry.get(lang)
            item[lang] = [_clean_str(t, 300) for t in (lines if isinstance(lines, list) else [])
                          if isinstance(t, str) and t.strip()][:20]
        if item["de"] or item["en"]:
            out.append(item)
    out.sort(key=lambda e: e["build"], reverse=True)
    return out[:20]


def read_update_status(status_path: Path, build_file: Path, data_dir: Path,
                       send_callsign: bool) -> dict:
    """Status von update.sh, geprüft und gekürzt; fehlt er: state "unknown"."""
    raw: Any = None
    try:
        with open(str(status_path), "rb") as fh:
            data = fh.read(UPDATE_STATUS_MAX + 1)
        if len(data) <= UPDATE_STATUS_MAX:
            raw = json.loads(data.decode("utf-8"))
    except (OSError, ValueError):
        raw = None
    if not isinstance(raw, dict):
        raw = {}
    state = raw.get("state")
    st = {
        "state": state if state in UPDATE_STATES else "unknown",
        "msg": _clean_str(raw.get("msg"), 200),
        "local": _clean_str(raw.get("local"), 32),
        "local_build": _clean_build(raw.get("local_build")),
        "remote": _clean_str(raw.get("remote"), 32),
        "remote_build": _clean_build(raw.get("remote_build")),
        "time": _clean_str(raw.get("time"), 40),
        "send_callsign": bool(send_callsign),
    }
    # Maßgeblich ist, was läuft: Version des Programms und die BUILD-Datei. Weicht
    # die Statusdatei davon ab, stammt sie von vor einer Installation (z. B. per
    # lokalem Paket) – ihr Prüfergebnis gilt dann nicht mehr.
    file_build = _read_build(build_file)
    stale = bool(st["local"]) and st["local"] != __version__
    if file_build is not None:
        stale = stale or (st["local_build"] is not None and st["local_build"] != file_build)
        st["local_build"] = file_build
    st["local"] = __version__
    if stale and st["state"] in ("current", "available", "updated"):
        st["state"], st["msg"] = "unknown", ""
    # Noch nicht abgeholte (frische) Anforderung: so anzeigen, als liefe sie schon.
    if _pending(Path(data_dir) / UPDATE_REQ_INSTALL):
        st["state"], st["msg"] = "updating", "Installation angefordert"
    elif _pending(Path(data_dir) / UPDATE_REQ_CHECK) and st["state"] != "updating":
        st["state"], st["msg"] = "checking", "Prüfung angefordert"
    st["changes"] = read_update_changes(
        Path(status_path).with_name(UPDATE_CHANGES_NAME), st["local_build"],
        st["remote_build"]) if st["state"] == "available" else []
    return st


def _pending(path: Path) -> bool:
    try:
        age = time.time() - path.stat().st_mtime
    except OSError:
        return False
    return age < UPDATE_REQ_STALE_S


def write_update_request(data_dir: Path, name: str) -> None:
    """Legt die Anforderungsdatei an. Der Inhalt ist bedeutungslos – update.sh
    liest ihn nie (keine Parameter aus Dateien des Dienstbenutzers)."""
    path = Path(data_dir) / name
    tmp = path.with_name(name + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="ascii") as fh:
        fh.write("angefordert\n")
    os.replace(str(tmp), str(path))


# --- Haupt-App ---------------------------------------------------------------

def make_app(station: Any, cfg: C.Config, *,
             restart: Callable[[], None] = _default_restart,
             restart_delay: float = 1.0,
             login_delay: float = 1.0,
             clock: Callable[[], float] = time.time,
             update_status_path: Path = UPDATE_STATUS_FILE,
             build_file: Path = BUILD_FILE) -> web.Application:
    secret = load_secret(station.data_dir)
    running_ports = (cfg.web_port, cfg.ca_port)
    fails = [0]
    next_allowed = [0.0]
    login_lock = asyncio.Lock()
    sockets: "set[web.WebSocketResponse]" = set()

    def protected() -> bool:
        # Immer die aktuelle Konfiguration: Setzen/Entfernen wirkt sofort.
        return bool(station.cfg.web_password_hash)

    def authed(request: web.Request) -> bool:
        if not protected():
            return True
        return check_token(secret, station.cfg.web_password_hash,
                           request.cookies.get(COOKIE), clock())

    def same_origin(request: web.Request) -> bool:
        origin = request.headers.get("Origin")
        if not origin:
            return True
        return origin.split("://", 1)[-1].rstrip("/").lower() == request.host.lower()

    def set_cookie(resp: web.StreamResponse, pw_hash: str) -> None:
        resp.set_cookie(COOKIE, make_token(secret, pw_hash, clock()),
                        max_age=COOKIE_MAX_AGE, path="/", httponly=True,
                        secure=True, samesite="Strict")

    @web.middleware
    async def auth_mw(request: web.Request, handler: Any) -> web.StreamResponse:
        path = request.path
        # Ohne Passwort schützt kein Cookie vor fremden Seiten: Änderungen nur
        # vom eigenen Ursprung zulassen.
        if request.method == "POST" and path.startswith("/api/") and not same_origin(request):
            return web.json_response({"error": "Fremder Ursprung"}, status=403)
        if path == "/login" or path.startswith("/static/") or authed(request):
            return await handler(request)
        if path.startswith("/api/") or path == "/ws":
            return web.json_response({"error": "Nicht angemeldet"}, status=401)
        raise web.HTTPFound("/login")

    async def login_get(request: web.Request) -> web.Response:
        if not protected():
            raise web.HTTPFound("/")
        return _render_login("", data_dir=station.data_dir)

    async def login_post(request: web.Request) -> web.StreamResponse:
        form = await request.post()
        pw = str(form.get("password", ""))
        pw_hash = station.cfg.web_password_hash
        if not pw_hash:
            raise web.HTTPFound("/")
        loop = asyncio.get_running_loop()
        # Prüfungen nacheinander: höchstens eine PBKDF2-Rechnung gleichzeitig,
        # nach LOGIN_FREE_FAILS Fehlversuchen mindestens login_delay Abstand.
        async with login_lock:
            wait = next_allowed[0] - loop.time()
            if fails[0] >= LOGIN_FREE_FAILS and wait > 0:
                await asyncio.sleep(wait)
            ok = await loop.run_in_executor(None, C.check_password, pw, pw_hash)
            if not ok:
                fails[0] += 1
                if fails[0] >= LOGIN_FREE_FAILS:
                    next_allowed[0] = loop.time() + login_delay
            else:
                fails[0] = 0
                next_allowed[0] = 0.0
        if not ok:
            log.warning("Fehlgeschlagene Anmeldung von %s", request.remote)
            return _render_login(TXT_WRONG_PASSWORD, status=401,
                                 data_dir=station.data_dir)
        resp = web.HTTPFound("/")
        set_cookie(resp, pw_hash)
        raise resp

    def page(name: str) -> Callable[[web.Request], Any]:
        async def handler(request: web.Request) -> web.Response:
            return web.Response(text=render_page(name, station.data_dir),
                                content_type="text/html", charset="utf-8",
                                headers={"Cache-Control": "no-cache"})
        return handler

    async def settings_get(request: web.Request) -> web.Response:
        body = C.public_dict(station.cfg)
        body["aprs_status"] = station.aprs.status()
        body["version"] = __version__
        return web.json_response(body)

    cpu_prev = {"idle": 0, "total": 0, "at": 0.0}

    def cpu_times() -> tuple[int, int]:
        # /proc/stat gibt es auf jedem Linux-PC und auf dem Raspberry Pi.
        with open("/proc/stat", "r", encoding="ascii") as fh:
            parts = fh.readline().split()
        nums = [int(x) for x in parts[1:8]]
        idle = nums[3] + (nums[4] if len(nums) > 4 else 0)
        return idle, sum(nums)

    def mem_bytes() -> tuple[int, int]:
        info: dict[str, int] = {}
        with open("/proc/meminfo", "r", encoding="ascii") as fh:
            for line in fh:
                key, rest = line.split(":", 1)
                info[key] = int(rest.strip().split()[0]) * 1024
        total = info.get("MemTotal", 0)
        avail = info.get("MemAvailable")
        if avail is None:
            avail = info.get("MemFree", 0) + info.get("Buffers", 0) + info.get("Cached", 0)
        used = max(0, total - avail)
        return total, used

    def disk_bytes() -> tuple[int, int]:
        # Die Systemplatte, auf Linux-PC und Raspberry Pi ohne Zusatzpaket.
        st = os.statvfs("/")
        total = st.f_frsize * st.f_blocks
        used = st.f_frsize * max(0, st.f_blocks - st.f_bfree)
        return total, used

    def _milli_celsius(path: Path) -> Optional[float]:
        try:
            raw = int(path.read_text(encoding="ascii").strip())
        except (OSError, ValueError):
            return None
        # Die meisten Treiber liefern Milligrad, einzelne schon Grad.
        celsius = raw / 1000.0 if raw > 200 else float(raw)
        if celsius < -20.0 or celsius > 125.0:
            return None
        return round(celsius, 1)

    def cpu_temp() -> Optional[float]:
        # sysfs gibt es ohne Zusatzpaket auf Linux-PC und Raspberry Pi.
        zone_types = ("cpu-thermal", "cpu_thermal", "x86_pkg_temp", "soc-thermal")
        thermal = Path("/sys/class/thermal")
        if thermal.is_dir():
            for zone in sorted(thermal.glob("thermal_zone*")):
                try:
                    kind = (zone / "type").read_text(encoding="ascii").strip().lower()
                except OSError:
                    continue
                if kind in zone_types or "cpu" in kind or kind.endswith("pkg_temp"):
                    val = _milli_celsius(zone / "temp")
                    if val is not None:
                        return val
        hwmon_names = ("cpu_thermal", "coretemp", "k10temp", "zenpower")
        hwmon = Path("/sys/class/hwmon")
        if hwmon.is_dir():
            for chip in sorted(hwmon.glob("hwmon*")):
                try:
                    name = (chip / "name").read_text(encoding="ascii").strip().lower()
                except OSError:
                    continue
                if name not in hwmon_names:
                    continue
                chosen = None
                for inp in sorted(chip.glob("temp*_input")):
                    label = ""
                    try:
                        label = (chip / inp.name.replace("_input", "_label")).read_text(encoding="ascii").strip().lower()
                    except OSError:
                        pass
                    val = _milli_celsius(inp)
                    if val is None:
                        continue
                    if "package" in label or label in ("tctl", "tdie"):
                        return val
                    if chosen is None:
                        chosen = val
                if chosen is not None:
                    return chosen
        return None

    def cpu_percent(idle: int, total: int) -> float:
        prev_idle = cpu_prev["idle"]
        prev_total = cpu_prev["total"]
        cpu_prev["idle"] = idle
        cpu_prev["total"] = total
        cpu_prev["at"] = time.monotonic()
        dt = total - prev_total
        if prev_total <= 0 or dt <= 0:
            return 0.0
        busy = 1.0 - (idle - prev_idle) / dt
        return round(max(0.0, min(100.0, busy * 100.0)), 1)

    async def system_get(request: web.Request) -> web.Response:
        try:
            idle, total = cpu_times()
            # Erste Abfrage oder lange Pause: kurz zwei Messpunkte, sonst wäre der Wert ein alter Mittelwert.
            if cpu_prev["total"] <= 0 or time.monotonic() - cpu_prev["at"] > 8:
                cpu_prev["idle"] = idle
                cpu_prev["total"] = total
                await asyncio.sleep(0.12)
                idle, total = cpu_times()
            cpu = cpu_percent(idle, total)
            mem_total, mem_used = mem_bytes()
            disk_total, disk_used = disk_bytes()
        except (OSError, ValueError, IndexError):
            return web.json_response({"ok": False, "error": "Systemwerte nicht lesbar"}, status=503)
        mem_percent = round((100.0 * mem_used / mem_total), 1) if mem_total else 0.0
        disk_percent = round((100.0 * disk_used / disk_total), 1) if disk_total else 0.0
        temp = cpu_temp()
        body = {
            "ok": True,
            "cpu": cpu,
            "mem_total": mem_total,
            "mem_used": mem_used,
            "mem_percent": mem_percent,
            "disk_total": disk_total,
            "disk_used": disk_used,
            "disk_percent": disk_percent,
        }
        if temp is not None:
            body["cpu_temp"] = temp
        return web.json_response(body, headers={"Cache-Control": "no-store"})

    async def license_get(request: web.Request) -> web.Response:
        try:
            text = LICENSE_FILE.read_text(encoding="utf-8")
        except OSError:
            raise web.HTTPNotFound(text="Lizenztext nicht gefunden (LICENSE fehlt).")
        return web.Response(text=text, content_type="text/plain", charset="utf-8",
                            headers={"Cache-Control": "no-cache"})

    async def settings_post(request: web.Request) -> web.Response:
        try:
            data = await request.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            return web.json_response(
                {"ok": False, "errors": {"_": "Ungültige Anfrage"}}, status=400)
        old_hash = station.cfg.web_password_hash
        # merge_form rechnet ggf. PBKDF2 – nicht im Event-Loop
        new, errors = await asyncio.get_running_loop().run_in_executor(
            None, C.merge_form, station.cfg, data)
        if errors or new is None:
            return web.json_response({"ok": False, "errors": errors}, status=400)
        try:
            await station.apply_config(new)
        except OSError as exc:
            log.error("Konfiguration nicht speicherbar: %s", exc)
            return web.json_response(
                {"ok": False, "errors": {"_": "Speichern fehlgeschlagen: %s" % exc}},
                status=500)
        await api_tcp.sync()
        body: dict = {"ok": True}
        if new.web_port != running_ports[0]:
            host = request.url.host or "localhost"
            if ":" in host:
                host = "[%s]" % host
            body["redirect"] = "https://%s:%d/settings" % (host, new.web_port)
        if (new.web_port, new.ca_port) != running_ports:
            asyncio.get_running_loop().call_later(restart_delay, restart)
        resp = web.json_response(body)
        if new.web_password_hash and new.web_password_hash != old_hash:
            # Wer das Passwort setzt, bleibt angemeldet.
            set_cookie(resp, new.web_password_hash)
            # Alle offenen WebSockets trennen: beim Wiederverbinden gilt das neue
            # Passwort (der ändernde Browser hat sein Cookie schon).
            for ws in list(sockets):
                asyncio.get_running_loop().create_task(_close_ws(ws))
        return resp

    def update_status() -> dict:
        return read_update_status(update_status_path, build_file, station.data_dir,
                                  station.cfg.update_send_callsign)

    async def update_get(request: web.Request) -> web.Response:
        return web.json_response(update_status(),
                                 headers={"Cache-Control": "no-store"})

    def request_update(name: str) -> web.Response:
        try:
            write_update_request(station.data_dir, name)
        except OSError as exc:
            log.error("Update-Anforderung nicht schreibbar: %s", exc)
            return web.json_response(
                {"ok": False, "error": "Anforderung fehlgeschlagen: %s" % exc}, status=500)
        return web.json_response({"ok": True, "status": update_status()})

    async def update_check(request: web.Request) -> web.Response:
        log.info("Update-Prüfung über die Weboberfläche angefordert")
        return request_update(UPDATE_REQ_CHECK)

    async def update_install(request: web.Request) -> web.Response:
        if update_status()["state"] != "available":
            return web.json_response(
                {"ok": False, "error": "Kein Update verfügbar – bitte zuerst nach "
                                       "einem Update suchen."}, status=409)
        log.info("Update-Installation über die Weboberfläche angefordert")
        return request_update(UPDATE_REQ_INSTALL)

    async def api_test(request: web.Request) -> web.Response:
        return web.json_response(await station.test_connection(TEST_TIMEOUT_S))

    async def ws_handler(request: web.Request) -> web.WebSocketResponse:
        origin = request.headers.get("Origin")
        if origin:
            o_host = origin.split("://", 1)[-1].rstrip("/")
            if o_host.lower() != request.host.lower():
                raise web.HTTPForbidden(text="Fremder Ursprung")
        ws = web.WebSocketResponse(heartbeat=15.0, max_msg_size=64 * 1024)
        await ws.prepare(request)
        sockets.add(ws)
        client_id = uuid.uuid4().hex
        q: asyncio.Queue = asyncio.Queue()
        station.subscribe(q, client_id)

        async def writer() -> None:
            while True:
                item = await q.get()
                if isinstance(item, (bytes, bytearray)):
                    await ws.send_bytes(bytes(item))
                else:
                    await ws.send_str(json.dumps(item, ensure_ascii=False))

        wtask = asyncio.get_running_loop().create_task(writer())
        try:
            async for msg in ws:
                if msg.type == WSMsgType.BINARY:
                    station.mic_audio(client_id, msg.data)
                elif msg.type == WSMsgType.TEXT:
                    try:
                        data = json.loads(msg.data)
                    except ValueError:
                        data = None
                    if not isinstance(data, dict):
                        err: Optional[str] = "Ungültige Nachricht"
                    else:
                        err = station.command(client_id, data)
                    if err:
                        notice: dict = {"type": "notice", "text": err}
                        if isinstance(data, dict) and data.get("cmd") == "ptt"                                 and data.get("on"):
                            notice["ptt_refused"] = True  # Browser: zurück auf Empfang
                        # gleiche Obergrenze wie alle anderen Nachrichten (kein Wachstum)
                        put_bounded(q, notice)
        finally:
            station.unsubscribe(q)
            station.client_gone(client_id)
            sockets.discard(ws)
            wtask.cancel()
            try:
                await wtask
            except asyncio.CancelledError:
                pass
            except Exception as exc:  # Verbindung bereits weg
                log.debug("WebSocket-Sender beendet: %s", exc)
        return ws

    async def _close_ws(ws: web.WebSocketResponse) -> None:
        try:
            await ws.close(code=WS_CLOSE_AUTH_CHANGED, message=b"Passwort geaendert")
        except Exception as exc:  # Verbindung bereits weg
            log.debug("WebSocket nicht schließbar: %s", exc)

    async def on_shutdown(app: web.Application) -> None:
        for ws in list(sockets):
            await ws.close(message=b"Dienst wird beendet")

    api_tcp = ApiTcpServer(station)

    async def on_startup(app: web.Application) -> None:
        await api_tcp.sync()

    async def on_cleanup(app: web.Application) -> None:
        await api_tcp.stop()

    app = web.Application(middlewares=[auth_mw])
    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)
    app.router.add_get("/login", login_get)
    app.router.add_post("/login", login_post)
    app.router.add_get("/", page("index.html"))
    app.router.add_get("/settings", page("settings.html"))
    app.router.add_get("/license", license_get)
    app.router.add_get("/api/settings", settings_get)
    app.router.add_post("/api/settings", settings_post)
    app.router.add_get("/api/system", system_get)

    async def network_get(request: web.Request) -> web.Response:
        try:
            body = await asyncio.to_thread(N.read_network)
        except (OSError, TimeoutError):
            return web.json_response({"ok": False, "error": "Netzwerk nicht lesbar"}, status=503)
        return web.json_response(body, headers={"Cache-Control": "no-store"})

    async def network_action(request: web.Request, action: str, timeout: float) -> web.Response:
        if not N.nmcli_available():
            return web.json_response({"ok": False, "error": "NetworkManager fehlt"}, status=503)
        try:
            data = await request.json()
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            return web.json_response({"ok": False, "error": "Ungültige Anfrage"}, status=400)
        payload = dict(data)
        payload["action"] = action
        if action == "apply":
            error = N.validate_apply(payload)
            if error:
                return web.json_response({"ok": False, "error": error}, status=400)
        elif action == "wifi":
            error = N.validate_wifi(payload)
            if error:
                return web.json_response({"ok": False, "error": error}, status=400)
        request_id = uuid.uuid4().hex
        payload["id"] = request_id
        try:
            N.write_request(station.data_dir, payload)
        except OSError:
            return web.json_response({"ok": False, "error": "Netzwerkänderung nicht startbar"}, status=500)
        status = await asyncio.to_thread(N.wait_status, request_id, timeout)
        if status.get("state") != "done":
            return web.json_response(
                {"ok": False, "error": status.get("error") or "Netzwerkänderung fehlgeschlagen"},
                status=503)
        body = {"ok": True, "message": status.get("message") or ""}
        if "networks" in status:
            body["networks"] = status["networks"]
        try:
            body["network"] = await asyncio.to_thread(N.read_network)
        except (OSError, TimeoutError):
            pass
        return web.json_response(body)

    async def network_apply(request: web.Request) -> web.Response:
        log.info("Netzwerkeinstellung über die Weboberfläche angefordert")
        return await network_action(request, "apply", 50)

    async def network_scan(request: web.Request) -> web.Response:
        return await network_action(request, "scan", 30)

    async def network_wifi(request: web.Request) -> web.Response:
        log.info("WLAN-Verbindung über die Weboberfläche angefordert")
        return await network_action(request, "wifi", 55)

    app.router.add_get("/api/network", network_get)
    app.router.add_post("/api/network", network_apply)
    app.router.add_post("/api/network/scan", network_scan)
    app.router.add_post("/api/network/wifi", network_wifi)

    async def power_post(request: web.Request) -> web.Response:
        try:
            data = await request.json()
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            return web.json_response({"ok": False, "error": "Ungültige Anfrage"}, status=400)
        error = P.validate_power(data)
        if error:
            return web.json_response({"ok": False, "error": error}, status=400)
        request_id = uuid.uuid4().hex
        payload = {"id": request_id, "action": str(data.get("action"))}
        log.info("Herunterfahren oder Neustart über die Weboberfläche angefordert: %s", payload["action"])
        try:
            P.write_request(station.data_dir, payload)
        except OSError:
            return web.json_response({"ok": False, "error": "Aktion nicht startbar"}, status=500)
        status = await asyncio.to_thread(P.wait_status, request_id, 8)
        if status.get("state") != "done":
            return web.json_response(
                {"ok": False, "error": status.get("error") or "Aktion fehlgeschlagen"},
                status=503)
        return web.json_response({"ok": True, "message": status.get("message") or ""})

    app.router.add_post("/api/power", power_post)
    app.router.add_post("/api/test", api_test)
    app.router.add_get("/api/update", update_get)
    app.router.add_post("/api/update/check", update_check)
    app.router.add_post("/api/update/install", update_install)

    async def custom_tg_names_get(request: web.Request) -> web.Response:
        return web.json_response({"ok": True, "names": custom_tg_load(station.data_dir)})

    async def custom_tg_names_post(request: web.Request) -> web.Response:
        try:
            data = await request.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            return web.json_response({"ok": False, "error": "Ungültige Anfrage"}, status=400)
        try:
            tg = int(data.get("tg"))
        except (TypeError, ValueError):
            return web.json_response({"ok": False, "error": "TG fehlt"}, status=400)
        if not 1 <= tg <= 99999999:
            return web.json_response({"ok": False, "error": "TG ungültig"}, status=400)
        name = str(data.get("name") or "").strip()
        if len(name) > CUSTOM_TG_NAME_MAX or any(ord(ch) < 32 for ch in name):
            return web.json_response({"ok": False, "error": "Name ungültig"}, status=400)
        names = custom_tg_load(station.data_dir)
        if name:
            names[str(tg)] = name
        else:
            names.pop(str(tg), None)
        try:
            custom_tg_save(station.data_dir, names)
        except OSError:
            return web.json_response({"ok": False, "error": "Speichern fehlgeschlagen"}, status=500)
        return web.json_response({"ok": True, "names": names})

    async def skins_get(request: web.Request) -> web.Response:
        active = skin_active(station.data_dir)
        return web.json_response({
            "ok": True,
            "active": active,
            "applied": active,
            "skins": [SKIN_META[key] for key in SKIN_ORDER],
        }, headers={"Cache-Control": "no-store"})

    async def skins_post(request: web.Request) -> web.Response:
        try:
            data = await request.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            return web.json_response({"ok": False, "error": "Ungültige Anfrage"}, status=400)
        skin_id = str(data.get("id") or "").strip()
        if skin_id not in SKIN_META:
            return web.json_response({"ok": False, "error": "Unbekannte Skin"}, status=400)
        try:
            _write_json(station.data_dir / "skin.json", {"id": skin_id})
        except OSError:
            return web.json_response({"ok": False, "error": "Speichern fehlgeschlagen"}, status=500)
        return web.json_response({"ok": True, "active": skin_id, "applied": skin_id})

    async def lang_get(request: web.Request) -> web.Response:
        return web.json_response({"ok": True, "lang": lang_active(station.data_dir)},
                                 headers={"Cache-Control": "no-store"})

    async def lang_post(request: web.Request) -> web.Response:
        try:
            data = await request.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            return web.json_response({"ok": False, "error": "Ungültige Anfrage"}, status=400)
        lang = str(data.get("lang") or "").strip().lower()
        if lang not in ("de", "en"):
            return web.json_response({"ok": False, "error": "Unbekannte Sprache"}, status=400)
        try:
            _write_json(station.data_dir / "lang.json", {"lang": lang})
        except OSError:
            return web.json_response({"ok": False, "error": "Speichern fehlgeschlagen"}, status=500)
        return web.json_response({"ok": True, "lang": lang})

    async def audio_get(request: web.Request) -> web.Response:
        body = {"ok": True}
        body.update(audio_prefs(station.data_dir))
        return web.json_response(body, headers={"Cache-Control": "no-store"})

    async def audio_post(request: web.Request) -> web.Response:
        try:
            data = await request.json()
        except ValueError:
            data = None
        if not isinstance(data, dict) or not isinstance(data.get("shared"), bool):
            return web.json_response({"ok": False, "error": "Ungültige Anfrage"}, status=400)
        saved = {"shared": data["shared"]}
        for name in AUDIO_FLAGS:
            if not isinstance(data.get(name), bool):
                return web.json_response({"ok": False, "error": "Ungültige Anfrage"}, status=400)
            saved[name] = data[name]
        current = audio_prefs(station.data_dir)
        hp = data["highpassHz"] if "highpassHz" in data else current["highpassHz"]
        lp = data["lowpassHz"] if "lowpassHz" in data else current["lowpassHz"]
        if isinstance(hp, bool) or isinstance(lp, bool):
            return web.json_response({"ok": False, "error": "Ungültige Anfrage"}, status=400)
        try:
            hp = int(hp)
            lp = int(lp)
        except (TypeError, ValueError):
            return web.json_response({"ok": False, "error": "Ungültige Anfrage"}, status=400)
        if not (AUDIO_HP_MIN <= hp <= AUDIO_HP_MAX and AUDIO_LP_MIN <= lp <= AUDIO_LP_MAX
                and hp < lp):
            return web.json_response({"ok": False, "error": "Ungültige Anfrage"}, status=400)
        saved["highpassHz"] = hp
        saved["lowpassHz"] = lp
        try:
            _write_json(station.data_dir / "audio.json", saved)
        except OSError:
            return web.json_response({"ok": False, "error": "Speichern fehlgeschlagen"}, status=500)
        body = {"ok": True}
        body.update(saved)
        return web.json_response(body)

    app.router.add_get("/api/custom-tg-names", custom_tg_names_get)
    app.router.add_post("/api/custom-tg-names", custom_tg_names_post)
    app.router.add_get("/api/skins", skins_get)
    app.router.add_post("/api/skins", skins_post)
    app.router.add_get("/api/lang", lang_get)
    app.router.add_post("/api/lang", lang_post)
    app.router.add_get("/api/audio", audio_get)
    app.router.add_post("/api/audio", audio_post)

    async def sstv_images_get(request: web.Request) -> web.Response:
        items = []
        for item in station.sstv_store.list():
            items.append({k: item.get(k) for k in
                          ("id", "ts", "call", "mode", "tg", "partial", "sent",
                           "width", "height", "ext")})
        return web.json_response({"ok": True, "images": items},
                                 headers={"Cache-Control": "no-store"})

    async def sstv_image_get(request: web.Request) -> web.StreamResponse:
        item = station.sstv_store.get(request.match_info.get("image_id", ""))
        if item is None:
            raise web.HTTPNotFound(text="Bild nicht gefunden")
        ext = item.get("ext") or "png"
        ctype = "image/jpeg" if ext == "jpg" else "image/png"
        return web.FileResponse(item["path"], headers={
            "Content-Type": ctype, "Cache-Control": "no-store"})

    async def sstv_image_post(request: web.Request) -> web.Response:
        if request.content_length is not None and request.content_length > 3_000_000:
            return web.json_response({"ok": False, "error": "Bild zu groß"}, status=400)
        data = await request.read()
        if not data or len(data) > 3_000_000:
            return web.json_response({"ok": False, "error": "Bild fehlt"}, status=400)
        q = request.rel_url.query
        try:
            tg = int(q.get("tg") or 26599)
        except ValueError:
            tg = 26599
        # Umzug alter Bilder aus dem Browser: ursprüngliche Zeit behalten
        ts = None
        if q.get("ts"):
            try:
                ts = float(q["ts"])
            except ValueError:
                ts = -1.0
            if not 0 < ts <= time.time() + 86400:
                return web.json_response({"ok": False, "error": "Datum ungültig"}, status=400)
        ext = "jpg" if data[:3] == b"\xff\xd8\xff" else "png"
        if ext == "png" and data[:8] != b"\x89PNG\r\n\x1a\n":
            return web.json_response({"ok": False, "error": "Nur PNG oder JPEG"}, status=400)
        try:
            item = station.sstv_store.save(
                data, call=str(q.get("call") or ""), mode=str(q.get("mode") or "sstv"),
                tg=tg, partial=q.get("partial") == "1", sent=q.get("sent") == "1",
                ext=ext, ts=ts)
        except (OSError, ValueError):
            return web.json_response({"ok": False, "error": "Speichern fehlgeschlagen"}, status=500)
        station._broadcast_state()
        return web.json_response({"ok": True, "image": item})

    async def sstv_image_delete(request: web.Request) -> web.Response:
        try:
            data = await request.json()
        except ValueError:
            data = None
        image_id = str((data or {}).get("id") or "") if isinstance(data, dict) else ""
        if not station.sstv_store.delete(image_id):
            return web.json_response({"ok": False, "error": "Bild nicht gefunden"}, status=404)
        return web.json_response({"ok": True})

    async def sstv_images_delete_before(request: web.Request) -> web.Response:
        try:
            data = await request.json()
        except ValueError:
            data = None
        raw = (data or {}).get("before") if isinstance(data, dict) else None
        try:
            before = float(raw)
        except (TypeError, ValueError):
            return web.json_response({"ok": False, "error": "Datum fehlt"}, status=400)
        if before != before or before <= 0 or before > 4102444800:
            return web.json_response({"ok": False, "error": "Datum ungültig"}, status=400)
        deleted = station.sstv_store.delete_before(before)
        return web.json_response({"ok": True, "deleted": deleted})

    app.router.add_get("/api/sstv-images", sstv_images_get)
    app.router.add_post("/api/sstv-images", sstv_image_post)
    app.router.add_post("/api/sstv-images/delete", sstv_image_delete)
    app.router.add_post("/api/sstv-images/delete-before", sstv_images_delete_before)
    app.router.add_get("/api/sstv-images/{image_id}", sstv_image_get)

    async def recordings_get(request: web.Request) -> web.Response:
        return web.json_response({"ok": True, "items": station.recordings.list()})

    async def recording_get(request: web.Request) -> web.StreamResponse:
        name = request.match_info.get("name", "")
        path = station.recordings.path_of(name)
        if path is None:
            return web.json_response({"ok": False, "error": "Aufnahme nicht gefunden"}, status=404)
        kind = "audio/mpeg" if path.suffix == ".mp3" else "audio/wav"
        return web.FileResponse(path, headers={
            "Content-Type": kind,
            "Content-Disposition": 'attachment; filename="%s"' % path.name,
        })

    async def recording_delete(request: web.Request) -> web.Response:
        try:
            data = await request.json()
        except ValueError:
            data = None
        if not isinstance(data, dict) or data.get("confirm") is not True:
            return web.json_response({"ok": False, "error": "Löschen nicht bestätigt"}, status=400)
        name = data.get("name")
        if not isinstance(name, str) or not station.recordings.delete(name):
            return web.json_response({"ok": False, "error": "Aufnahme nicht gefunden"}, status=404)
        if station._rec_play_owner is not None and station._rec_play_name == name:
            station.txguard.stop(station._rec_play_owner, "Wiedergabe beendet")
        return web.json_response({"ok": True})

    app.router.add_get("/api/recordings", recordings_get)
    app.router.add_post("/api/recordings/delete", recording_delete)
    app.router.add_get("/api/recordings/{name}", recording_get)
    app.router.add_get("/ws", ws_handler)
    # Browser verlangen für instantiateStreaming application/wasm; nicht jedes System kennt .wasm
    mimetypes.add_type("application/wasm", ".wasm")
    app.router.add_static("/static/", STATIC_DIR)

    # Statische Dateien jedes Mal nachfragen lassen (ETag/Last-Modified → 304):
    # nach einem Update zeigt der Browser sofort die neue Oberfläche.
    async def no_cache_static(request: web.Request, response: web.StreamResponse) -> None:
        if request.path.startswith("/static/") and "Cache-Control" not in response.headers:
            response.headers["Cache-Control"] = "no-cache"
    app.on_response_prepare.append(no_cache_static)
    app.on_shutdown.append(on_shutdown)
    return app


# --- CA-Download (HTTP) ------------------------------------------------------

_PEM_RE = re.compile(rb"-----BEGIN CERTIFICATE-----(.+?)-----END CERTIFICATE-----",
                     re.S)

_CA_PAGE = """<!DOCTYPE html>
<html lang="de">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>FMNetWeb – Zertifikat</title></head>
<body style="font-family:sans-serif;max-width:40em;margin:2em auto;padding:0 1em">
<h1>FMNetWeb – Zertifikat</h1>
<p>Damit der Browser die Weboberfläche ohne Warnung öffnet, das Zertifikat der
lokalen Zertifizierungsstelle installieren:</p>
<ul>
<li><a href="/ca">Zertifikat herunterladen (Android, Windows, Linux, macOS)</a></li>
<li><a href="/ca.mobileconfig">Profil für iPhone/iPad installieren</a></li>
</ul>
</body>
</html>
"""


def pem_to_der(data: bytes) -> bytes:
    m = _PEM_RE.search(data)
    if m is None:
        return data  # bereits DER
    return base64.b64decode(b"".join(m.group(1).split()))


def mobileconfig(der: bytes) -> bytes:
    fp = hashlib.sha256(der).hexdigest()

    def uid(kind: str) -> str:
        return str(uuid.uuid5(_UUID_NS, fp + ":" + kind)).upper()

    profile = {
        "PayloadContent": [{
            "PayloadCertificateFileName": "fmnetweb-ca.crt",
            "PayloadContent": der,
            "PayloadDescription": "Zertifizierungsstelle der FMNetWeb-Weboberfläche",
            "PayloadDisplayName": "FMNetWeb CA",
            "PayloadIdentifier": "de.df6ax.fmnetweb.ca.root",
            "PayloadType": "com.apple.security.root",
            "PayloadUUID": uid("root"),
            "PayloadVersion": 1,
        }],
        "PayloadDescription": "Installiert das Zertifikat für die FMNetWeb-Weboberfläche.",
        "PayloadDisplayName": "FMNetWeb Zertifikat",
        "PayloadIdentifier": "de.df6ax.fmnetweb.ca",
        "PayloadOrganization": "FMNetWeb",
        "PayloadRemovalDisallowed": False,
        "PayloadType": "Configuration",
        "PayloadUUID": uid("profile"),
        "PayloadVersion": 1,
    }
    return plistlib.dumps(profile, fmt=plistlib.FMT_XML)


def make_ca_app(ca_path: Path) -> web.Application:
    ca_path = Path(ca_path)

    def read_ca() -> bytes:
        try:
            return ca_path.read_bytes()
        except OSError:
            raise web.HTTPNotFound(text="Zertifikat nicht gefunden")

    async def index(request: web.Request) -> web.Response:
        return web.Response(text=_CA_PAGE, content_type="text/html")

    async def ca(request: web.Request) -> web.Response:
        return web.Response(
            body=read_ca(), content_type="application/x-x509-ca-cert",
            headers={"Content-Disposition": 'attachment; filename="fmnetweb-ca.crt"'})

    async def ca_mobileconfig(request: web.Request) -> web.Response:
        try:
            der = pem_to_der(read_ca())
        except ValueError:
            raise web.HTTPInternalServerError(text="Zertifikat beschädigt")
        return web.Response(
            body=mobileconfig(der), content_type="application/x-apple-aspen-config",
            headers={"Content-Disposition":
                     'attachment; filename="fmnetweb-ca.mobileconfig"'})

    app = web.Application()
    app.router.add_get("/", index)
    app.router.add_get("/ca", ca)
    app.router.add_get("/ca.mobileconfig", ca_mobileconfig)
    return app

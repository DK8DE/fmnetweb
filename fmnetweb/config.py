# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Konfiguration von FMNetWeb: Laden, Speichern, Validieren, Passwort-Hashing."""
from __future__ import annotations

import dataclasses
import hashlib
import hmac
import json
import logging
import math
import os
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

log = logging.getLogger(__name__)

PBKDF2_ITERATIONS = 200_000
# Reflektor-Rufzeichen: Schreibweise bleibt exakt erhalten (Auth-Key gehört zum
# genauen Rufzeichen, z. B. "DL1ABC-iOS").
_CALLSIGN_RE = re.compile(r"^[A-Za-z0-9]{3,8}(-[A-Za-z0-9]{1,5})?$")
_TG_MAX = 99_999_999
_LOCATOR_RE = re.compile(r"^[A-R]{2}[0-9]{2}([A-X]{2})?$", re.IGNORECASE)
_APRS_CALL_RE = APRS_CALL_RE = re.compile(r"^[A-Z0-9]{3,6}(-([0-9]|1[0-5]))?$")
_APRS_SYMBOL_TABLE = APRS_SYMBOL_TABLE = re.compile(r"^[/\\A-Z0-9]$")
APRS_COMMENT_MAX = 43
LIVE_SERVER_DEFAULT = "mqtt.fm-funknetz.de:1883"
# Frühere Vorgabe (MQTT über WebSocket, kein offizieller Zugang): beim Laden umstellen
_LIVE_SERVER_OLD = ("status.thueringen.link:443",)
# Vorgabe des FM-Funknetzes: höchstens 30 Monitor-TGs je Station. FMNetWeb
# überwacht die SSTV-TGs immer mit, sie zählen zu den 30 dazu.
MONITOR_TGS_NET_MAX = 30
MONITOR_TGS_RESERVED = 2  # SSTV-TGs 26599 und 265990 (app.SSTV_TGS)
MONITOR_TGS_MAX = MONITOR_TGS_NET_MAX - MONITOR_TGS_RESERVED
TXT_APRS_NEEDS_POS = "Für APRS wird eine Position benötigt"


@dataclass
class Config:
    servers: List[str] = field(
        default_factory=lambda: ["1.reflector-network.eu", "2.reflector-network.eu"])
    port: int = 5308
    callsign: str = ""
    auth_key: str = ""
    # Neutrale Vorgaben: TG 262 (Deutschland), TG 20 (Test-TG des FM-Funknetzes)
    default_tg: int = 262
    monitor_tgs: List[int] = field(default_factory=lambda: [262])
    favorite_tgs: List[int] = field(default_factory=lambda: [262, 20])
    # Favoriten mit Haken „Sofort“: bei Aktivität selbst dorthin wechseln
    favorite_switch_tgs: List[int] = field(default_factory=list)
    buddies: List[str] = field(default_factory=list)  # Rufzeichen; Hinweis, wenn sie sprechen
    # Buddys mit zwei Sternen: bei Aktivität selbst auf deren TG wechseln
    buddy_switch: List[str] = field(default_factory=list)
    # Eigener Name hinter dem Buddy-Rufzeichen, z. B. der echte Name
    buddy_names: Dict[str, str] = field(default_factory=dict)
    scan_hold_s: int = 20
    scan_net: bool = False  # Suchlauf über das ganze Netz statt nur die Monitor-TGs
    sstv_capture: bool = False  # Rohmitschnitt des SSTV-Empfangs (nur per Konfigdatei)
    # Automatisch auf SSTV-TGs wechseln, solange die Funkseite in einem Browser offen ist
    sstv_auto_rx: bool = False
    # Dasselbe, wenn kein Browser verbunden ist und nur der Linux-PC läuft
    sstv_auto_rx_closed: bool = False
    # Pause nach eigener Sendung oder TG-Wechsel von Hand, bevor SSTV, Buddy oder Favorit umschalten
    idle_s: int = 120
    # Zweites, nur empfangendes Rufzeichen für SSTV im Hintergrund. Leer = aus.
    sstv_rx_callsign: str = ""
    sstv_rx_auth_key: str = ""
    max_tx_s: int = 180
    # Höchstzahl gespeicherter Gesprächsaufnahmen. Die älteste weicht der nächsten.
    recordings_max: int = 20
    rx_buffer_ms: int = 120
    # Sende-Bitrate von SvxLink in bit/s. 20000 ist die Vorgabe von SvxLink.
    opus_bitrate: int = 20000
    locator: str = ""
    lat: str = ""
    lon: str = ""
    qth: str = ""
    sysop: str = ""
    website: str = ""
    aprs_enabled: bool = False
    aprs_callsign: str = ""
    aprs_interval_min: int = 30
    aprs_comment: str = "FMNetWeb FM-Funknetz"
    aprs_symbol: str = "/r"
    aprs_server: str = "rotate.aprs2.net:14580"
    web_port: int = 443
    ca_port: int = 80
    web_password_hash: str = ""
    # TCP-Audio-API für andere Software im Netz. Vorgabe aus.
    api_enabled: bool = False
    api_port: int = 4242
    # Existiert ein Web-Passwort, verlangt die API dasselbe Passwort (abschaltbar)
    api_require_password: bool = True
    # Rufzeichen bei der Update-Prüfung an df6ax.de mitsenden (update.sh liest es)
    update_send_callsign: bool = True
    # Server des FM-Funknetzes (Experten)
    # Offizielles MQTT des FM-Funknetzes: Jetzt aktiv, Zuletzt gehört, Auge
    live_server: str = LIVE_SERVER_DEFAULT
    dashboard_url: str = "https://dashboard.fm-funknetz.de"  # nur TG-Namen (tgdb_list.txt)
    chat_url: str = "https://chat.fm-funknetz.de/"     # leer = kein Chat-Reiter


_FIELDS = [f.name for f in dataclasses.fields(Config)]


def load(path: Path) -> Config:
    """Lädt die Datei und prüft sie wie das Formular.

    Ungültige Felder fallen mit Warnung auf die Vorgabe zurück; eine beschädigte
    Datei ergibt die Vorgaben (kein Absturz). Das Rufzeichen bleibt exakt erhalten.
    """
    path = Path(path)
    if not path.exists():
        return Config()
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except (ValueError, RecursionError) as exc:  # JSON/UTF-8 kaputt, zu tief verschachtelt
        log.warning("Konfiguration %s ist beschädigt (%s) – verwende Vorgaben.",
                    path, str(exc)[:200])
        return Config()
    if not isinstance(raw, dict):
        log.warning("Konfiguration %s ist beschädigt (kein JSON-Objekt) – verwende Vorgaben.",
                    path)
        return Config()
    return _from_file(raw, path)


# Wenn ein Fehler an einem Feld hängt, das schon auf der Vorgabe steht, liegt die
# Ursache beim Partnerfeld (z. B. Breitengrad ohne Längengrad, gleiche Ports).
_LOAD_PARTNERS = {"lat": ("lat", "lon"), "lon": ("lat", "lon"),
                  "locator": ("locator", "lat", "lon"),
                  "web_port": ("web_port", "ca_port"),
                  "aprs_callsign": ("aprs_callsign", "aprs_enabled"),
                  "aprs_enabled": ("aprs_enabled",)}


def _from_file(raw: Dict[str, Any], path: Path) -> Config:
    callsign = raw.get("callsign", "")
    if not isinstance(callsign, str):
        log.warning("Konfiguration %s: Rufzeichen ist kein Text – bitte in den "
                    "Einstellungen eintragen.", path)
        callsign = ""
    pw_hash = raw.get("web_password_hash", "")
    if not isinstance(pw_hash, str):
        # Lieber gesperrt als offen: ein unbrauchbarer Hash bleibt ein (falscher) Hash.
        log.warning("Konfiguration %s: Web-Passwort-Hash ist ungültig – Anmeldung nicht "
                    "möglich, bitte Passwort mit dem Installer neu setzen.", path)
        pw_hash = str(pw_hash) if pw_hash else ""
    data = {k: v for k, v in raw.items()
            if k in _FIELDS and k not in ("callsign", "web_password_hash")}
    if data.get("live_server") in _LIVE_SERVER_OLD:
        log.info("Konfiguration %s: MQTT-Server auf %s umgestellt (offizieller Zugang).",
                 path, LIVE_SERVER_DEFAULT)
        data["live_server"] = LIVE_SERVER_DEFAULT
    mon = data.get("monitor_tgs")
    if isinstance(mon, list) and len(mon) > MONITOR_TGS_MAX:
        log.warning("Konfiguration %s: %d überwachte Talkgroups, erlaubt sind %d – "
                    "die ersten %d bleiben.", path, len(mon), MONITOR_TGS_MAX, MONITOR_TGS_MAX)
        data["monitor_tgs"] = mon[:MONITOR_TGS_MAX]
    # Alte Datei ohne den zweiten Schalter: die bisherige Wahl gilt für beide Fälle.
    if "sstv_auto_rx_closed" not in raw and "sstv_auto_rx" in raw:
        data["sstv_auto_rx_closed"] = raw["sstv_auto_rx"]
    defaults = Config()
    for _ in range(len(_FIELDS) + 1):
        try:
            cfg, errors = _build(dict(data, callsign=callsign), pw_hash, loading=True)
        except Exception:  # letzte Sicherung: Datei darf den Dienst nie stoppen
            log.exception("Konfiguration %s nicht prüfbar – verwende Vorgaben.", path)
            break
        if cfg is not None:
            return cfg
        progress = False
        for name, msg in errors.items():
            targets = (name,) if name in data else _LOAD_PARTNERS.get(name, ())
            for t in targets:
                if t in data:
                    log.warning("Konfiguration %s: Feld %s ungültig (%s) – verwende "
                                "Vorgabe %r.", path, t, msg, getattr(defaults, t))
                    del data[t]
                    progress = True
        if not progress:
            log.warning("Konfiguration %s: nicht behebbare Fehler (%s) – verwende Vorgaben.",
                        path, "; ".join(errors.values()))
            break
    return Config(callsign=callsign, web_password_hash=pw_hash)


def save(cfg: Config, path: Path) -> None:
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    data = json.dumps(dataclasses.asdict(cfg), indent=2, ensure_ascii=False)
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        try:
            os.chmod(str(tmp), 0o600)
        except OSError:
            pass
        os.replace(str(tmp), str(path))
    except BaseException:
        try:
            os.unlink(str(tmp))
        except OSError:
            pass
        raise


# --- Validierung -----------------------------------------------------------

def _to_int(value: Any, lo: int, hi: int, label: str) -> int:
    if isinstance(value, bool):
        raise ValueError("%s muss eine Zahl sein." % label)
    if isinstance(value, str):
        value = value.strip()
    try:
        n = int(value)
    except (TypeError, ValueError, OverflowError):  # auch NaN/Infinity aus JSON
        raise ValueError("%s muss eine ganze Zahl sein." % label)
    if not lo <= n <= hi:
        raise ValueError("%s muss zwischen %d und %d liegen." % (label, lo, hi))
    return n


OPUS_BITRATES = (20000, 32000, 48000, 64000)


def _to_opus_bitrate(value: Any) -> int:
    n = _to_int(value, 20000, 64000, "Sende-Bitrate")
    if n not in OPUS_BITRATES:
        raise ValueError("Sende-Bitrate muss 20000, 32000, 48000 oder 64000 sein.")
    return n


def _to_tg_list(value: Any, label: str) -> List[int]:
    if value is None:
        return []
    if isinstance(value, str):
        items = [p for p in re.split(r"[,\s;]+", value) if p]
    elif isinstance(value, (list, tuple)):
        items = list(value)
    else:
        raise ValueError("%s muss eine Liste von Talkgroups sein." % label)
    out: List[int] = []
    for it in items:
        n = _to_int(it, 1, _TG_MAX, "Talkgroup in " + label)
        if n not in out:
            out.append(n)
    return out


def _to_monitor_tgs(value: Any) -> List[int]:
    tgs = _to_tg_list(value, "Überwachte Talkgroups")
    if len(tgs) > MONITOR_TGS_MAX:
        raise ValueError("Höchstens %d überwachte Talkgroups (Vorgabe des FM-Funknetzes: "
                         "%d, davon %d für SSTV)." % (MONITOR_TGS_MAX, MONITOR_TGS_NET_MAX,
                                                      MONITOR_TGS_RESERVED))
    return tgs


def _to_servers(value: Any) -> List[str]:
    if isinstance(value, str):
        items = [p for p in re.split(r"[,\s;]+", value) if p]
    elif isinstance(value, (list, tuple)):
        items = [str(p).strip() for p in value if str(p).strip()]
    else:
        raise ValueError("Server muss eine Liste sein.")
    if not items:
        raise ValueError("Mindestens ein Server ist erforderlich.")
    return items


def _to_str(value: Any, maxlen: int, label: str, required: bool = False) -> str:
    s = "" if value is None else str(value).strip()
    if required and not s:
        raise ValueError("%s darf nicht leer sein." % label)
    if len(s) > maxlen:
        raise ValueError("%s darf höchstens %d Zeichen lang sein." % (label, maxlen))
    return s


def _to_coord(value: Any, limit: int, label: str) -> str:
    s = "" if value is None else str(value).strip().replace(",", ".")
    if s == "":
        return ""
    try:
        f = float(s)
    except ValueError:
        f = float("nan")
    if not math.isfinite(f) or not -limit <= f <= limit:
        raise ValueError("%s muss eine Zahl zwischen %d und %d sein (z. B. %s)."
                         % (label, -limit, limit, "51.0061" if limit == 90 else "8.2106"))
    return "%.6f" % f


def _to_locator(value: Any) -> str:
    s = "" if value is None else str(value).strip()
    if s == "":
        return ""
    if not _LOCATOR_RE.match(s):
        raise ValueError("Ungültiger Locator (4 oder 6 Stellen, z. B. JO62 oder JO62qm).")
    return s[:4].upper() + s[4:].lower()


def _to_aprs_call(value: Any) -> str:
    s = "" if value is None else str(value).strip().upper()
    if s and not _APRS_CALL_RE.match(s):
        raise ValueError("Ungültiges APRS-Rufzeichen (z. B. DL1ABC-10, SSID 0–15).")
    return s


def _to_symbol(value: Any) -> str:
    s = "" if value is None else str(value).strip()
    if (len(s) != 2 or not _APRS_SYMBOL_TABLE.match(s[0])
            or not 0x21 <= ord(s[1]) <= 0x7E):
        raise ValueError("Symbol: genau 2 Zeichen – Tabelle / oder \\ (bzw. Overlay "
                         "A–Z, 0–9), dann Symbolcode, z. B. /r.")
    return s


def _to_hostport(value: Any, label: str = "APRS-Server",
                 example: str = "rotate.aprs2.net:14580") -> str:
    s = "" if value is None else str(value).strip()
    host, sep, port = s.rpartition(":")
    ok = bool(sep and host and len(s) <= 128 and port.isdigit()
              and 1 <= int(port) <= 65535 and not re.search(r"\s", host))
    if not ok:
        raise ValueError("%s im Format host:port angeben, z. B. %s." % (label, example))
    return s


_URL_RE = re.compile(r"^https?://[^\s/?#:]+(:\d{1,5})?([/?#][^\s]*)?$", re.IGNORECASE)


def _to_url(value: Any, label: str, required: bool = True) -> str:
    s = "" if value is None else str(value).strip()
    if not s and not required:
        return ""
    if len(s) > 200 or not _URL_RE.match(s):
        raise ValueError("%s: Adresse mit http:// oder https:// angeben." % label)
    return s


BUDDIES_MAX = 50
BUDDY_NAME_MAX = 40


def to_buddy(value: Any) -> str:
    """Ein Buddy-Rufzeichen, großgeschrieben (z. B. DL1ABC oder DL1ABC-APP)."""
    s = value.strip().upper() if isinstance(value, str) else ""
    if not _CALLSIGN_RE.match(s):
        raise ValueError("Ungültiges Rufzeichen in Buddys: %s" % (str(value)[:20] or "(leer)"))
    return s


def to_buddy_name(value: Any) -> str:
    """Anzeigename hinter einem Buddy-Rufzeichen. Leer löscht den Namen."""
    s = "" if value is None else str(value).strip()
    if len(s) > BUDDY_NAME_MAX:
        raise ValueError("Der Buddy-Name darf höchstens %d Zeichen lang sein." % BUDDY_NAME_MAX)
    if any(ord(ch) < 32 for ch in s):
        raise ValueError("Der Buddy-Name enthält ungültige Zeichen.")
    return s


def _to_buddy_names(value: Any) -> Dict[str, str]:
    if value is None or value == "":
        return {}
    if not isinstance(value, dict):
        raise ValueError("Buddy-Namen müssen eine Zuordnung sein.")
    out: Dict[str, str] = {}
    for key, raw in value.items():
        call = to_buddy(key)
        name = to_buddy_name(raw)
        if name:
            out[call] = name
    return out


def _to_call_list(value: Any) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        items = [p for p in re.split(r"[,\s;]+", value) if p]
    elif isinstance(value, (list, tuple)):
        items = list(value)
    else:
        raise ValueError("Buddys müssen eine Liste von Rufzeichen sein.")
    out: List[str] = []
    for it in items:
        c = to_buddy(it)
        if c not in out:
            out.append(c)
    if len(out) > BUDDIES_MAX:
        raise ValueError("Höchstens %d Buddys." % BUDDIES_MAX)
    return out


# --- Position / Locator / APRS ---------------------------------------------

def latlon_to_locator(lat: float, lon: float) -> str:
    """Berechnet den 6-stelligen Maidenhead-Locator (Format AA00aa)."""
    lat = min(max(lat, -90.0), 90.0 - 1e-9) + 90.0
    lon = min(max(lon, -180.0), 180.0 - 1e-9) + 180.0
    return "%s%s%d%d%s%s" % (
        chr(65 + int(lon // 20)), chr(65 + int(lat // 10)),
        int((lon % 20) // 2), int(lat % 10),
        chr(97 + int((lon % 2) * 12)), chr(97 + int((lat % 1) * 24)))


def locator_to_latlon(loc: str) -> Tuple[float, float]:
    """Mittelpunkt des Locator-Feldes (4 oder 6 Stellen) als (Breite, Länge)."""
    loc = loc.strip()
    if not _LOCATOR_RE.match(loc):
        raise ValueError("Ungültiger Locator")
    u = loc.upper()
    lon = (ord(u[0]) - 65) * 20 + int(u[2]) * 2 - 180.0
    lat = (ord(u[1]) - 65) * 10 + int(u[3]) - 90.0
    if len(u) == 6:
        lon += (ord(u[4]) - 65 + 0.5) * (2.0 / 24)
        lat += (ord(u[5]) - 65 + 0.5) * (1.0 / 24)
    else:
        lon += 1.0
        lat += 0.5
    return lat, lon


def position(cfg: "Config") -> Optional[Tuple[float, float]]:
    """Wirksame Position: lat/lon, sonst Mittelpunkt des Locators, sonst None."""
    try:
        if cfg.lat and cfg.lon:
            return float(cfg.lat), float(cfg.lon)
        if cfg.locator:
            return locator_to_latlon(cfg.locator)
    except (TypeError, ValueError):
        pass
    return None


def effective_locator(cfg: "Config") -> str:
    if cfg.locator:
        return cfg.locator
    pos = position(cfg)
    return latlon_to_locator(*pos) if pos else ""


def aprs_callsign(cfg: "Config") -> str:
    """APRS-Rufzeichen: eingestellt, sonst Grundrufzeichen + "-10"."""
    if cfg.aprs_callsign:
        return cfg.aprs_callsign.upper()
    base = cfg.callsign.split("-")[0].upper()
    return base + "-10" if base else ""


def aprs_active(cfg: "Config") -> bool:
    """APRS-Meldung nur, wenn eingeschaltet und eine Position bekannt ist."""
    return bool(cfg.aprs_enabled) and position(cfg) is not None


def _derive_position(vals: Dict[str, Any]) -> None:
    lat, lon, loc = vals["lat"], vals["lon"], vals["locator"]
    if lat and lon and not loc:
        vals["locator"] = latlon_to_locator(float(lat), float(lon))
    elif loc and not lat and not lon:
        la, lo = locator_to_latlon(loc)
        vals["lat"], vals["lon"] = "%.6f" % la, "%.6f" % lo


def _build(data: Dict[str, Any], password_hash: str,
           loading: bool = False) -> Tuple[Optional[Config], Dict[str, str]]:
    """Prüft alle Felder. loading=True (Datei laden): Rufzeichen exakt übernehmen,
    Position nicht ableiten – nur prüfen, nichts ergänzen."""
    d = Config()
    errors: Dict[str, str] = {}
    vals: Dict[str, Any] = {}

    def get(name: str) -> Any:
        return data[name] if name in data else getattr(d, name)

    def run(name: str, fn) -> None:
        try:
            vals[name] = fn(get(name))
        except ValueError as exc:
            errors[name] = str(exc)

    run("servers", _to_servers)
    run("port", lambda v: _to_int(v, 1, 65535, "Port"))
    run("default_tg", lambda v: _to_int(v, 1, _TG_MAX, "Standard-Talkgroup"))
    run("monitor_tgs", _to_monitor_tgs)
    run("favorite_tgs", lambda v: _to_tg_list(v, "Favoriten"))
    run("favorite_switch_tgs", lambda v: _to_tg_list(v, "Sofort-Favoriten"))
    run("buddies", _to_call_list)
    run("buddy_switch", _to_call_list)
    run("buddy_names", _to_buddy_names)
    run("scan_hold_s", lambda v: _to_int(v, 3, 600, "Scan-Haltezeit"))
    run("scan_net", _truthy)
    run("sstv_capture", _truthy)
    run("sstv_auto_rx", _truthy)
    run("sstv_auto_rx_closed", _truthy)
    run("idle_s", lambda v: _to_int(v, 0, 3600, "Wartezeit"))
    run("sstv_rx_auth_key", lambda v: _to_str(v, 256, "SSTV-Auth-Key"))
    run("max_tx_s", lambda v: _to_int(v, 10, 600, "Maximale Sendedauer"))
    run("recordings_max", lambda v: _to_int(v, 1, 100, "Aufbewahrte Aufnahmen"))
    run("rx_buffer_ms", lambda v: _to_int(v, 40, 500, "Empfangspuffer"))
    run("opus_bitrate", _to_opus_bitrate)
    run("web_port", lambda v: _to_int(v, 1, 65535, "Web-Port"))
    run("ca_port", lambda v: _to_int(v, 1, 65535, "Zertifikats-Port"))
    run("api_enabled", _truthy)
    run("api_port", lambda v: _to_int(v, 1, 65535, "API-Port"))
    run("api_require_password", _truthy)
    run("auth_key", lambda v: _to_str(v, 256, "Auth-Key"))
    run("locator", _to_locator)
    run("lat", lambda v: _to_coord(v, 90, "Breitengrad"))
    run("lon", lambda v: _to_coord(v, 180, "Längengrad"))
    run("qth", lambda v: _to_str(v, 128, "Ort"))
    run("sysop", lambda v: _to_str(v, 128, "Sysop"))
    run("website", lambda v: _to_str(v, 100, "Webseite"))
    run("aprs_enabled", _truthy)
    run("aprs_callsign", _to_aprs_call)
    run("aprs_interval_min", lambda v: _to_int(v, 10, 120, "APRS-Intervall (Minuten)"))
    run("aprs_comment", lambda v: _to_str(v, APRS_COMMENT_MAX, "APRS-Kommentar"))
    run("aprs_symbol", _to_symbol)
    run("aprs_server", _to_hostport)
    run("update_send_callsign", _truthy)
    run("live_server", lambda v: _to_hostport(v, "MQTT-Server", LIVE_SERVER_DEFAULT))
    run("dashboard_url", lambda v: _to_url(v, "Dashboard").rstrip("/"))
    run("chat_url", lambda v: _to_url(v, "Chat", required=False))

    if loading:  # Laden: Rufzeichen exakt wie gespeichert übernehmen
        vals["callsign"] = get("callsign")
    else:
        try:
            cs = _to_str(get("callsign"), 64, "Rufzeichen", required=True)  # nur strip
            if not _CALLSIGN_RE.match(cs):
                raise ValueError("Ungültiges Rufzeichen (z. B. DL1ABC oder DL1ABC-R).")
            vals["callsign"] = cs
        except ValueError as exc:
            errors["callsign"] = str(exc)

    try:
        rx_cs = _to_str(get("sstv_rx_callsign"), 64, "SSTV-Rufzeichen")
        if rx_cs and not _CALLSIGN_RE.match(rx_cs):
            raise ValueError("Ungültiges SSTV-Rufzeichen (z. B. DL1ABC-S).")
        if rx_cs and vals.get("callsign") and rx_cs == vals.get("callsign"):
            raise ValueError("Das SSTV-Rufzeichen muss ein anderes sein als das Funk-Rufzeichen.")
        vals["sstv_rx_callsign"] = rx_cs
    except ValueError as exc:
        errors["sstv_rx_callsign"] = str(exc)
        vals["sstv_rx_callsign"] = ""

    pos_errors = {"lat", "lon", "locator"} & set(errors)
    if not pos_errors:
        if vals["lat"] and not vals["lon"]:
            errors["lon"] = "Längengrad fehlt (Breiten- und Längengrad gehören zusammen)."
        elif vals["lon"] and not vals["lat"]:
            errors["lat"] = "Breitengrad fehlt (Breiten- und Längengrad gehören zusammen)."
        elif not loading:
            _derive_position(vals)
    if vals.get("aprs_enabled"):
        if not pos_errors and not (vals["lat"] and vals["lon"]
                                   or loading and vals["locator"]):
            errors["aprs_enabled"] = TXT_APRS_NEEDS_POS
        if ("aprs_callsign" not in errors and "callsign" not in errors
                and not vals["aprs_callsign"]
                and not _APRS_CALL_RE.match(vals["callsign"].split("-")[0].upper() + "-10")):
            errors["aprs_callsign"] = ("Aus dem Rufzeichen ergibt sich kein gültiges "
                                       "APRS-Rufzeichen – bitte angeben (z. B. DL1ABC-10).")

    if ("web_port" not in errors and "ca_port" not in errors
            and vals["web_port"] == vals["ca_port"]):
        errors["web_port"] = "Web-Port und Zertifikats-Port müssen verschieden sein."
    if ("api_port" not in errors and "web_port" not in errors
            and vals["api_port"] == vals["web_port"]):
        errors["api_port"] = "API-Port und Web-Port müssen verschieden sein."
    if ("api_port" not in errors and "ca_port" not in errors
            and vals["api_port"] == vals["ca_port"]):
        errors["api_port"] = "API-Port und Zertifikats-Port müssen verschieden sein."

    if errors:
        return None, errors
    # Wechsel-Listen sind Teilmengen: entfernte Buddys und Favoriten fallen mit heraus.
    favs = set(vals["favorite_tgs"])
    vals["favorite_switch_tgs"] = [t for t in vals["favorite_switch_tgs"] if t in favs]
    buddies = set(vals["buddies"])
    vals["buddy_switch"] = [c for c in vals["buddy_switch"] if c in buddies]
    vals["buddy_names"] = {c: n for c, n in vals["buddy_names"].items() if c in buddies}
    vals["web_password_hash"] = password_hash
    return Config(**vals), {}


def validate(data: Dict[str, Any]) -> Tuple[Optional[Config], Dict[str, str]]:
    """Validiert ein komplettes Formular in eine neue Config (fehlende Felder = Vorgaben)."""
    return _build(data, "")


WEB_PASSWORD_MIN = 4
WEB_PASSWORD_MAX = 128


def _truthy(v: Any) -> bool:
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "on", "yes", "ja")
    return v is True or (isinstance(v, int) and not isinstance(v, bool) and v == 1)


def _same_coord(a: Any, b: Any) -> bool:
    try:
        return abs(float(str(a).replace(",", ".")) - float(str(b).replace(",", "."))) < 5e-7
    except (TypeError, ValueError):
        return False


def _drop_stale_derived(old: Config, merged: Dict[str, Any]) -> None:
    """Leert automatisch berechnete Werte, wenn sich nur ihre Quelle ändert.

    War der Locator aus lat/lon berechnet und ändert sich nur lat/lon, wird er
    neu berechnet; umgekehrt ebenso lat/lon aus dem Locator. Selbst
    eingegebene (nicht zueinander passende) Werte bleiben unverändert.
    """
    if not (old.lat and old.lon and old.locator):
        return
    try:
        loc_changed = str(merged.get("locator") or "").strip().lower() != old.locator.lower()
        pos_changed = not (_same_coord(merged.get("lat"), old.lat)
                           and _same_coord(merged.get("lon"), old.lon))
        if pos_changed and not loc_changed:
            if latlon_to_locator(float(old.lat), float(old.lon)) == old.locator:
                merged["locator"] = ""
        elif loc_changed and not pos_changed:
            la, lo = locator_to_latlon(old.locator)
            if _same_coord(la, old.lat) and _same_coord(lo, old.lon):
                merged["lat"] = merged["lon"] = ""
    except (TypeError, ValueError):
        pass


def merge_form(cfg: Config, data: Dict[str, Any]) -> Tuple[Optional[Config], Dict[str, str]]:
    """Überlagert das Formular auf cfg; leerer auth_key bleibt unverändert.

    Web-Passwort: ``web_password_clear`` (wahr) entfernt den Schutz,
    ein nicht leeres ``web_password`` setzt ein neues, leer = unverändert.
    """
    merged = dataclasses.asdict(cfg)
    for key, value in data.items():
        if key not in _FIELDS or key == "web_password_hash":
            continue
        if key in ("auth_key", "sstv_rx_auth_key") and (value is None or str(value).strip() == ""):
            continue
        merged[key] = value
    _drop_stale_derived(cfg, merged)

    pw_error = ""
    pw_new: Optional[str] = None
    if not _truthy(data.get("web_password_clear")):
        raw = data.get("web_password")
        pw = "" if raw is None else str(raw)
        if pw != "":
            if len(pw) < WEB_PASSWORD_MIN:
                pw_error = ("Das Web-Passwort muss mindestens %d Zeichen lang sein."
                            % WEB_PASSWORD_MIN)
            elif len(pw) > WEB_PASSWORD_MAX:
                pw_error = ("Das Web-Passwort darf höchstens %d Zeichen lang sein."
                            % WEB_PASSWORD_MAX)
            else:
                pw_new = pw

    new_cfg, errors = _build(merged, cfg.web_password_hash)
    if pw_error:
        errors = dict(errors)
        errors["web_password"] = pw_error
        return None, errors
    if new_cfg is None:
        return None, errors
    if _truthy(data.get("web_password_clear")):
        new_cfg.web_password_hash = ""
    elif pw_new is not None:
        new_cfg.web_password_hash = hash_password(pw_new)
    return new_cfg, errors


# --- Passwort --------------------------------------------------------------

def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, PBKDF2_ITERATIONS)
    return "pbkdf2$%d$%s$%s" % (PBKDF2_ITERATIONS, salt.hex(), h.hex())


def check_password(pw: str, h: str) -> bool:
    try:
        scheme, iters, salt_hex, hash_hex = h.split("$")
        if scheme != "pbkdf2":
            return False
        calc = hashlib.pbkdf2_hmac(
            "sha256", pw.encode("utf-8"), bytes.fromhex(salt_hex), int(iters))
        return hmac.compare_digest(calc, bytes.fromhex(hash_hex))
    except (ValueError, AttributeError):
        return False


def public_dict(cfg: Config) -> Dict[str, Any]:
    d = dataclasses.asdict(cfg)
    d.pop("auth_key", None)
    d.pop("sstv_rx_auth_key", None)
    d.pop("web_password_hash", None)
    d["auth_key_set"] = bool(cfg.auth_key)
    d["sstv_rx_auth_key_set"] = bool(cfg.sstv_rx_auth_key)
    d["web_password_set"] = bool(cfg.web_password_hash)
    return d

"""Konfiguration von FMNetWeb: Laden, Speichern, Validieren, Passwort-Hashing."""
from __future__ import annotations

import dataclasses
import hashlib
import hmac
import json
import os
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

PBKDF2_ITERATIONS = 200_000
_CALLSIGN_RE = re.compile(r"^[A-Z0-9]{3,8}(-[A-Z0-9]{1,5})?$")
_TG_MAX = 99_999_999


@dataclass
class Config:
    servers: List[str] = field(
        default_factory=lambda: ["1.reflector-network.eu", "2.reflector-network.eu"])
    port: int = 5308
    callsign: str = ""
    auth_key: str = ""
    default_tg: int = 31061
    monitor_tgs: List[int] = field(default_factory=lambda: [262, 31061])
    favorite_tgs: List[int] = field(default_factory=lambda: [31061, 262, 20, 9990])
    scan_hold_s: int = 20
    max_tx_s: int = 180
    rx_buffer_ms: int = 120
    locator: str = ""
    qth: str = ""
    sysop: str = ""
    web_port: int = 443
    ca_port: int = 80
    web_password_hash: str = ""
    sw: str = "SvxLink"
    sw_ver: str = "24.02"


_FIELDS = [f.name for f in dataclasses.fields(Config)]


def load(path: Path) -> Config:
    path = Path(path)
    if not path.exists():
        return Config()
    with open(path, "r", encoding="utf-8") as fh:
        raw = json.load(fh)
    if not isinstance(raw, dict):
        return Config()
    return Config(**{k: v for k, v in raw.items() if k in _FIELDS})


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
    except (TypeError, ValueError):
        raise ValueError("%s muss eine ganze Zahl sein." % label)
    if not lo <= n <= hi:
        raise ValueError("%s muss zwischen %d und %d liegen." % (label, lo, hi))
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


def _build(data: Dict[str, Any], password_hash: str) -> Tuple[Optional[Config], Dict[str, str]]:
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
    run("monitor_tgs", lambda v: _to_tg_list(v, "Überwachte Talkgroups"))
    run("favorite_tgs", lambda v: _to_tg_list(v, "Favoriten"))
    run("scan_hold_s", lambda v: _to_int(v, 3, 600, "Scan-Haltezeit"))
    run("max_tx_s", lambda v: _to_int(v, 10, 600, "Maximale Sendedauer"))
    run("rx_buffer_ms", lambda v: _to_int(v, 40, 500, "Empfangspuffer"))
    run("web_port", lambda v: _to_int(v, 1, 65535, "Web-Port"))
    run("ca_port", lambda v: _to_int(v, 1, 65535, "Zertifikats-Port"))
    run("auth_key", lambda v: _to_str(v, 256, "Auth-Key"))
    run("locator", lambda v: _to_str(v, 16, "Locator"))
    run("qth", lambda v: _to_str(v, 128, "QTH"))
    run("sysop", lambda v: _to_str(v, 128, "Sysop"))
    run("sw", lambda v: _to_str(v, 64, "Software-Name", required=True))
    run("sw_ver", lambda v: _to_str(v, 64, "Software-Version", required=True))

    try:
        cs = _to_str(get("callsign"), 64, "Rufzeichen", required=True).upper()
        if not _CALLSIGN_RE.match(cs):
            raise ValueError("Ungültiges Rufzeichen (z. B. DL1ABC oder DL1ABC-R).")
        vals["callsign"] = cs
    except ValueError as exc:
        errors["callsign"] = str(exc)

    if ("web_port" not in errors and "ca_port" not in errors
            and vals["web_port"] == vals["ca_port"]):
        errors["web_port"] = "Web-Port und Zertifikats-Port müssen verschieden sein."

    if errors:
        return None, errors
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


def merge_form(cfg: Config, data: Dict[str, Any]) -> Tuple[Optional[Config], Dict[str, str]]:
    """Überlagert das Formular auf cfg; leerer auth_key bleibt unverändert.

    Web-Passwort: ``web_password_clear`` (wahr) entfernt den Schutz,
    ein nicht leeres ``web_password`` setzt ein neues, leer = unverändert.
    """
    merged = dataclasses.asdict(cfg)
    for key, value in data.items():
        if key not in _FIELDS or key == "web_password_hash":
            continue
        if key == "auth_key" and (value is None or str(value).strip() == ""):
            continue
        merged[key] = value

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
    d.pop("web_password_hash", None)
    d["auth_key_set"] = bool(cfg.auth_key)
    d["web_password_set"] = bool(cfg.web_password_hash)
    return d

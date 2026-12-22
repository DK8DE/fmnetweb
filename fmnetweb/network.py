# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Netzwerk lesen und, über den Hilfsdienst, IPv4 und WLAN setzen."""
from __future__ import annotations

import ipaddress
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Optional

DATA_DIR = Path("/var/lib/fmnetweb")
REQUEST_FILE = DATA_DIR / "network-request.json"
STATUS_FILE = DATA_DIR / "network-status.json"
NETPLAN_DIR = Path("/etc/netplan")
IFACE_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,16}$")
SSID_MAX = 32


def nmcli_available() -> bool:
    return shutil.which("nmcli") is not None


def _run(args: list[str], timeout: float = 12.0) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["nmcli", *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _fields(text: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        key = key.split("[", 1)[0].strip()
        out.setdefault(key, []).append(value.strip())
    return out


def _first(fields: dict[str, list[str]], key: str) -> str:
    values = fields.get(key) or []
    value = values[0] if values else ""
    return "" if value in ("--", "") else value


def ipv4_ok(value: str) -> bool:
    try:
        ipaddress.IPv4Address(value)
    except ValueError:
        return False
    return True


def validate_apply(data: dict) -> Optional[str]:
    iface = str(data.get("iface") or "")
    if not IFACE_RE.match(iface):
        return "Schnittstelle ungültig"
    method = str(data.get("method") or "")
    if method not in ("auto", "manual"):
        return "Adressvergabe ungültig"
    if method == "auto":
        return None
    address = str(data.get("address") or "").strip()
    if not ipv4_ok(address):
        return "IP-Adresse ungültig"
    try:
        prefix = int(data.get("prefix"))
    except (TypeError, ValueError):
        return "Präfix ungültig"
    if prefix < 1 or prefix > 32:
        return "Präfix ungültig"
    gateway = str(data.get("gateway") or "").strip()
    if gateway and not ipv4_ok(gateway):
        return "Gateway ungültig"
    dns = data.get("dns") or []
    if not isinstance(dns, list) or len(dns) > 3:
        return "DNS ungültig"
    for item in dns:
        if not ipv4_ok(str(item).strip()):
            return "DNS ungültig"
    return None


def validate_wifi(data: dict) -> Optional[str]:
    ssid = str(data.get("ssid") or "")
    if not ssid or len(ssid) > SSID_MAX or any(ord(ch) < 32 for ch in ssid):
        return "WLAN-Name ungültig"
    password = str(data.get("password") or "")
    if password and (len(password) < 8 or len(password) > 63 or any(ord(ch) < 32 for ch in password)):
        return "WLAN-Passwort ungültig"
    return None


def read_network() -> dict[str, Any]:
    if not nmcli_available():
        return {"ok": True, "available": False, "interfaces": [], "wifi": False}
    dev = _run(["-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "dev"])
    if dev.returncode != 0:
        return {"ok": False, "available": False, "error": "Netzwerk nicht lesbar", "interfaces": [], "wifi": False}
    interfaces = []
    wifi = False
    for line in dev.stdout.splitlines():
        parts = line.split(":")
        if len(parts) < 4:
            continue
        name, kind, state, connection = parts[0], parts[1], parts[2], ":".join(parts[3:])
        if kind not in ("ethernet", "wifi"):
            continue
        if kind == "wifi":
            wifi = True
        info = _run(["-t", "-f", "GENERAL.CONNECTION,GENERAL.CON-UUID,IP4.ADDRESS,IP4.GATEWAY,IP4.DNS", "dev", "show", name])
        fields = _fields(info.stdout if info.returncode == 0 else "")
        address = _first(fields, "IP4.ADDRESS")
        prefix = 24
        ip = address
        if "/" in address:
            ip, prefix_text = address.split("/", 1)
            try:
                prefix = int(prefix_text)
            except ValueError:
                prefix = 24
        method = "auto"
        uuid = _first(fields, "GENERAL.CON-UUID")
        if uuid:
            mode = _run(["-g", "ipv4.method", "con", "show", "uuid", uuid])
            if mode.returncode == 0 and mode.stdout.strip() in ("auto", "manual"):
                method = mode.stdout.strip()
        dns = [item for item in fields.get("IP4.DNS", []) if item and item != "--"]
        ssid = ""
        if kind == "wifi" and uuid:
            shown = _run(["-g", "802-11-wireless.ssid", "con", "show", "uuid", uuid])
            if shown.returncode == 0:
                ssid = shown.stdout.strip()
        interfaces.append({
            "name": name,
            "type": kind,
            "state": state,
            "connection": connection if connection != "--" else "",
            "ssid": ssid,
            "method": method,
            "address": ip,
            "prefix": prefix,
            "gateway": _first(fields, "IP4.GATEWAY"),
            "dns": dns,
        })
    return {"ok": True, "available": True, "interfaces": interfaces, "wifi": wifi,
            "internet": internet_iface()}


def internet_iface() -> str:
    try:
        proc = subprocess.run(
            ["ip", "-4", "route", "show", "default"],
            capture_output=True, text=True, timeout=4, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    for line in proc.stdout.splitlines():
        parts = line.split()
        if "dev" in parts:
            index = parts.index("dev")
            if index + 1 < len(parts):
                return parts[index + 1]
    return ""


def wifi_key_mgmt(security: str, password: str) -> str:
    """Schlüsselverfahren für ein WLAN. Leer heißt offenes Netz."""
    text = (security or "").upper()
    secured = bool(text) and text not in ("--", "OPEN", "OFFEN")
    if not password and not secured:
        return ""
    if "WPA3" in text and "WPA2" not in text and "WPA1" not in text:
        return "sae"
    return "wpa-psk"


def _nm_fail(proc: subprocess.CompletedProcess, fallback: str) -> None:
    raise RuntimeError((proc.stderr or proc.stdout or fallback).strip())


def wifi_iface() -> str:
    wifi = next((item["name"] for item in read_network().get("interfaces", []) if item["type"] == "wifi"), "")
    if not wifi:
        raise RuntimeError("Kein WLAN erkannt")
    return wifi


def wifi_security(ssid: str, iface: str) -> str:
    listed = _run(["-t", "-f", "SSID,SECURITY", "dev", "wifi", "list", "ifname", iface, "--rescan", "no"])
    if listed.returncode != 0:
        return ""
    for line in listed.stdout.splitlines():
        name, _, security = line.partition(":")
        if name == ssid:
            return security
    return ""


def wifi_uuid(ssid: str) -> str:
    listed = _run(["-t", "-f", "UUID,TYPE", "con", "show"])
    if listed.returncode != 0:
        return ""
    for line in listed.stdout.splitlines():
        uuid, _, kind = line.partition(":")
        if kind not in ("802-11-wireless", "wifi") or not uuid:
            continue
        shown = _run(["-g", "802-11-wireless.ssid", "con", "show", "uuid", uuid])
        if shown.returncode == 0 and shown.stdout.strip() == ssid:
            return uuid
    return ""


def connection_filename(uuid: str) -> str:
    shown = _run(["-g", "FILENAME", "con", "show", "uuid", uuid])
    return shown.stdout.strip() if shown.returncode == 0 else ""


def connection_kind(uuid: str) -> str:
    shown = _run(["-g", "connection.type", "con", "show", "uuid", uuid])
    kind = shown.stdout.strip() if shown.returncode == 0 else ""
    return "wifi" if kind in ("802-11-wireless", "wifi") else "ethernet"


def ipv4_persist_fields(data: dict) -> dict[str, Any]:
    """Felder, die eine Adressvergabe nach dem Neustart behalten."""
    if data.get("method") == "auto":
        return {"dhcp4": True}
    fields: dict[str, Any] = {
        "dhcp4": False,
        "addresses": ["%s/%s" % (str(data["address"]).strip(), int(data["prefix"]))],
    }
    gateway = str(data.get("gateway") or "").strip()
    if gateway:
        fields["routes"] = [{"to": "default", "via": gateway}]
    dns = [str(item).strip() for item in (data.get("dns") or []) if str(item).strip()]
    if dns:
        fields["nameservers"] = {"addresses": dns}
    return fields


def apply_ipv4_to_section(section: dict, data: dict) -> None:
    fields = ipv4_persist_fields(data)
    section["dhcp4"] = fields["dhcp4"]
    for key in ("addresses", "routes", "gateway4", "nameservers"):
        section.pop(key, None)
    if data.get("method") == "auto":
        return
    section["addresses"] = fields["addresses"]
    if "routes" in fields:
        section["routes"] = fields["routes"]
    if "nameservers" in fields:
        section["nameservers"] = fields["nameservers"]


def _load_yaml(path: Path) -> dict:
    try:
        import yaml
    except ImportError as exc:
        raise RuntimeError("Netplan-Konfiguration nicht lesbar") from exc
    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as exc:
        raise RuntimeError("Netplan-Konfiguration nicht lesbar") from exc
    if not isinstance(loaded, dict):
        raise RuntimeError("Netplan-Konfiguration nicht lesbar")
    return loaded


def find_netplan_file(iface: str, uuid: str) -> Optional[Path]:
    if not NETPLAN_DIR.is_dir():
        return None
    matched: Optional[Path] = None
    for path in sorted(NETPLAN_DIR.glob("*.yaml")):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if uuid and uuid in text:
            return path
        if iface and re.search(r"(?m)^\s+%s:\s*$" % re.escape(iface), text) and matched is None:
            matched = path
    return matched


def write_netplan_ipv4(iface: str, uuid: str, data: dict) -> Path:
    try:
        import yaml
    except ImportError as exc:
        raise RuntimeError("Netplan-Konfiguration nicht schreibbar") from exc
    kind = connection_kind(uuid)
    group = "wifis" if kind == "wifi" else "ethernets"
    path = find_netplan_file(iface, uuid)
    if path is None:
        if kind == "wifi":
            raise RuntimeError("WLAN-Profil nicht dauerhaft gespeichert")
        path = NETPLAN_DIR / ("90-NM-%s.yaml" % uuid)
        doc: dict[str, Any] = {
            "network": {
                "version": 2,
                group: {
                    iface: {
                        "renderer": "NetworkManager",
                        "networkmanager": {"uuid": uuid, "name": "netplan-%s" % iface},
                    }
                },
            }
        }
    else:
        doc = _load_yaml(path)
    network = doc.setdefault("network", {})
    if not isinstance(network, dict):
        raise RuntimeError("Netplan-Eintrag ungültig")
    block = network.setdefault(group, {})
    if not isinstance(block, dict):
        raise RuntimeError("Netplan-Eintrag ungültig")
    section = block.setdefault(iface, {})
    if not isinstance(section, dict):
        raise RuntimeError("Netplan-Eintrag ungültig")
    apply_ipv4_to_section(section, data)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(path)
    os.chmod(path, 0o600)
    return path


def verify_netplan_ipv4(iface: str, uuid: str, data: dict) -> None:
    group = "wifis" if connection_kind(uuid) == "wifi" else "ethernets"
    proc = subprocess.run(
        ["netplan", "get", "%s.%s" % (group, iface)],
        capture_output=True, text=True, timeout=8, check=False,
    )
    text = proc.stdout or ""
    if data.get("method") == "auto":
        if "dhcp4: true" not in text:
            raise RuntimeError("DHCP wurde nicht dauerhaft gespeichert")
        return
    address = "%s/%s" % (str(data["address"]).strip(), int(data["prefix"]))
    if address not in text or "dhcp4: true" in text:
        raise RuntimeError("Feste Adresse wurde nicht dauerhaft gespeichert")


def persist_ipv4(iface: str, uuid: str, data: dict) -> None:
    """Schreibt die Adressvergabe so, dass sie den Neustart übersteht."""
    filename = connection_filename(uuid)
    runtime = filename.startswith("/run/")
    netplan_ready = NETPLAN_DIR.is_dir() and shutil.which("netplan") is not None
    existing = find_netplan_file(iface, uuid) if netplan_ready else None
    if not runtime and existing is None:
        return
    if not netplan_ready:
        if runtime:
            raise RuntimeError("Feste Adresse lässt sich nicht dauerhaft speichern")
        return
    write_netplan_ipv4(iface, uuid, data)
    generated = subprocess.run(
        ["netplan", "generate"], capture_output=True, text=True, timeout=15, check=False,
    )
    if generated.returncode != 0:
        raise RuntimeError((generated.stderr or generated.stdout or "Netplan nicht geschrieben").strip())
    verify_netplan_ipv4(iface, uuid, data)


def connect_wifi(data: dict) -> str:
    """WLAN verbinden und ein vorhandenes Profil mit gesetztem key-mgmt aktualisieren."""
    ssid = str(data.get("ssid") or "")
    password = str(data.get("password") or "")
    iface = wifi_iface()
    security = wifi_security(ssid, iface)
    uuid = wifi_uuid(ssid)
    if not uuid:
        if not password and wifi_key_mgmt(security, ""):
            raise RuntimeError("WLAN-Passwort fehlt")
        added = _run(["con", "add", "type", "wifi", "ifname", iface, "con-name", ssid, "ssid", ssid], timeout=20)
        if added.returncode != 0:
            _nm_fail(added, "WLAN-Profil nicht angelegt")
        uuid = wifi_uuid(ssid)
        if not uuid:
            raise RuntimeError("WLAN-Profil nicht angelegt")
    key_mgmt = wifi_key_mgmt(security, password)
    if password:
        changed = _run([
            "con", "mod", "uuid", uuid,
            "802-11-wireless-security.key-mgmt", key_mgmt,
            "802-11-wireless-security.psk", password,
        ], timeout=20)
        if changed.returncode != 0:
            _nm_fail(changed, "WLAN-Passwort nicht übernommen")
    up = _run(["con", "up", "uuid", uuid, "ifname", iface], timeout=45)
    if up.returncode != 0:
        _nm_fail(up, "WLAN-Verbindung fehlgeschlagen")
    return "WLAN verbunden."


def read_status() -> dict[str, Any]:
    try:
        data = json.loads(STATUS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_request(data_dir: Path, payload: dict) -> None:
    path = Path(data_dir) / "network-request.json"
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.chmod(0o600)
    tmp.replace(path)


def wait_status(request_id: str, timeout: float) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status = read_status()
        if status.get("id") == request_id and status.get("state") in ("done", "error"):
            return status
        time.sleep(0.25)
    return {"ok": False, "state": "error", "error": "Netzwerkänderung hat nicht geantwortet"}

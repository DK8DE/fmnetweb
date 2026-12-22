#!/usr/bin/python3
# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Setzt IPv4 und WLAN. Läuft als root, weil NetworkManager das vom Dienst verlangt."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP))

from fmnetweb.network import (  # noqa: E402
    REQUEST_FILE,
    STATUS_FILE,
    _run,
    connect_wifi,
    persist_ipv4,
    read_network,
    validate_apply,
    validate_wifi,
)


def write_status(data: dict) -> None:
    tmp = STATUS_FILE.with_name(STATUS_FILE.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o644)
    tmp.replace(STATUS_FILE)


def fail(request_id: str, message: str) -> None:
    write_status({"id": request_id, "ok": False, "state": "error", "error": message})


def connection_uuid(iface: str) -> str:
    shown = _run(["-g", "GENERAL.CON-UUID", "dev", "show", iface])
    uuid = shown.stdout.strip()
    return "" if uuid in ("", "--") else uuid


def apply_ipv4(data: dict) -> str:
    iface = str(data["iface"])
    uuid = connection_uuid(iface)
    if not uuid:
        raise RuntimeError("Keine aktive Verbindung auf " + iface)
    if data["method"] == "auto":
        args = ["con", "mod", "uuid", uuid, "ipv4.method", "auto",
                "ipv4.addresses", "", "ipv4.gateway", "", "ipv4.dns", ""]
    else:
        dns = " ".join(str(item).strip() for item in (data.get("dns") or []) if str(item).strip())
        args = ["con", "mod", "uuid", uuid, "ipv4.method", "manual",
                "ipv4.addresses", "%s/%s" % (data["address"], int(data["prefix"])),
                "ipv4.gateway", str(data.get("gateway") or ""),
                "ipv4.dns", dns]
    changed = _run(args, timeout=20)
    if changed.returncode != 0:
        raise RuntimeError((changed.stderr or changed.stdout or "Änderung fehlgeschlagen").strip())
    up = _run(["con", "up", "uuid", uuid], timeout=40)
    if up.returncode != 0:
        raise RuntimeError((up.stderr or up.stdout or "Verbindung nicht aktiv").strip())
    # netplan legt die Profile unter /run ab und baut sie beim Start neu.
    time.sleep(0.4)
    persist_ipv4(iface, uuid, data)
    return "Netzwerk übernommen. Die Adresse bleibt nach einem Neustart. Bei neuer Adresse die Seite unter der neuen IP öffnen."


def scan_wifi() -> list[dict]:
    wifi = next((item["name"] for item in read_network().get("interfaces", []) if item["type"] == "wifi"), "")
    if not wifi:
        raise RuntimeError("Kein WLAN erkannt")
    _run(["radio", "wifi", "on"], timeout=8)
    scanned = _run(["dev", "wifi", "rescan", "ifname", wifi], timeout=20)
    if scanned.returncode != 0 and "not allowed" not in (scanned.stderr or "").lower():
        # Ein zweiter Lauf kurz danach ist oft noch gesperrt; die Liste bleibt brauchbar.
        time.sleep(1)
    time.sleep(2)
    listed = _run(["-t", "-f", "SSID,SIGNAL,SECURITY", "dev", "wifi", "list", "ifname", wifi, "--rescan", "no"])
    if listed.returncode != 0:
        raise RuntimeError((listed.stderr or "WLAN-Suche fehlgeschlagen").strip())
    best: dict[str, dict] = {}
    for line in listed.stdout.splitlines():
        parts = line.split(":")
        if len(parts) < 3:
            continue
        ssid, signal, security = parts[0], parts[1], ":".join(parts[2:])
        if not ssid:
            continue
        try:
            strength = int(signal)
        except ValueError:
            strength = 0
        prev = best.get(ssid)
        if prev is None or strength > prev["signal"]:
            best[ssid] = {"ssid": ssid, "signal": strength, "security": security or "offen"}
    return sorted(best.values(), key=lambda item: (-item["signal"], item["ssid"].lower()))


def main() -> int:
    try:
        raw = REQUEST_FILE.read_text(encoding="utf-8")
    except OSError:
        return 0
    try:
        REQUEST_FILE.unlink()
    except OSError:
        pass
    try:
        data = json.loads(raw)
    except ValueError:
        fail("", "Anfrage ungültig")
        return 1
    if not isinstance(data, dict):
        fail("", "Anfrage ungültig")
        return 1
    request_id = str(data.get("id") or "")
    action = str(data.get("action") or "")
    write_status({"id": request_id, "ok": True, "state": "busy"})
    try:
        if action == "apply":
            error = validate_apply(data)
            if error:
                raise RuntimeError(error)
            message = apply_ipv4(data)
            write_status({"id": request_id, "ok": True, "state": "done", "message": message})
        elif action == "scan":
            networks = scan_wifi()
            write_status({"id": request_id, "ok": True, "state": "done", "networks": networks})
        elif action == "wifi":
            error = validate_wifi(data)
            if error:
                raise RuntimeError(error)
            message = connect_wifi(data)
            write_status({"id": request_id, "ok": True, "state": "done", "message": message})
        else:
            raise RuntimeError("Unbekannte Aktion")
    except Exception as exc:  # Hilfsdienst soll den Fehler an die Seite geben
        fail(request_id, str(exc))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

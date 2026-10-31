# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Konfiguration für install.sh schreiben: python -m fmnetweb.setup_cli …

Neue Konfiguration: --callsign und --auth-key sind Pflicht. --web-password ist
optional; ohne Passwort ist die Weboberfläche ohne Anmeldung erreichbar (ein
Passwort kann später in den Einstellungen gesetzt werden).
Vorhandene Konfiguration: nur die übergebenen Werte werden geändert
(der Installer übergibt bei einem Update nur die Ports).

Geheimnisse können statt als Argument (sichtbar in der Prozessliste) auch über
die Umgebungsvariablen FMNW_KEY und FMNW_WEBPW übergeben werden.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from .config import hash_password, load, merge_form, save


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="fmnetweb.setup_cli",
                                description="FMNetWeb-Konfiguration schreiben")
    p.add_argument("--config", default="/etc/fmnetweb/config.json")
    p.add_argument("--callsign")
    p.add_argument("--auth-key")
    p.add_argument("--web-password", help="optional; leer = kein Passwort")
    p.add_argument("--web-port", type=int)
    p.add_argument("--ca-port", type=int)
    p.add_argument("--servers", help="Reflektor-Server, durch Komma getrennt")
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = _parser().parse_args(argv)
    path = Path(args.config)
    exists = path.exists()
    auth_key = args.auth_key if args.auth_key is not None else os.environ.get("FMNW_KEY")
    web_pw = (args.web_password if args.web_password is not None
              else os.environ.get("FMNW_WEBPW"))

    if not exists:
        missing = []
        if not (args.callsign or "").strip():
            missing.append("Rufzeichen (--callsign)")
        if not (auth_key or "").strip():
            missing.append("Reflektor-Passwort (--auth-key)")
        if missing:
            print("Fehler: Für eine neue Konfiguration fehlt: " + ", ".join(missing),
                  file=sys.stderr)
            return 2

    cfg = load(path)
    form: Dict[str, Any] = {}
    if args.callsign is not None:
        form["callsign"] = args.callsign
    if auth_key is not None and (args.auth_key is not None or not exists):
        form["auth_key"] = auth_key
    if args.web_port is not None:
        form["web_port"] = args.web_port
    if args.ca_port is not None:
        form["ca_port"] = args.ca_port
    if args.servers is not None:
        form["servers"] = args.servers

    new, errors = merge_form(cfg, form)
    if new is None:
        for msg in errors.values():
            print("Fehler: " + msg, file=sys.stderr)
        return 1
    if web_pw and (args.web_password is not None or not exists):
        new.web_password_hash = hash_password(web_pw)

    path.parent.mkdir(parents=True, exist_ok=True)
    save(new, path)
    print("Konfiguration gespeichert: %s" % path)
    return 0


if __name__ == "__main__":
    sys.exit(main())

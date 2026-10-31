# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Einstiegspunkt: python -m fmnetweb --config … --data … --tls …"""
from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import ssl
import sys
from pathlib import Path
from typing import List, Optional

from aiohttp import web

from . import __version__
from .app import Station
from .web import make_app, make_ca_app

log = logging.getLogger("fmnetweb")


async def _serve(cfg_path: Path, data_dir: Path, tls_dir: Path) -> None:
    station = Station(cfg_path, data_dir)
    cfg = station.cfg
    ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    ctx.load_cert_chain(str(tls_dir / "server.crt"), str(tls_dir / "server.key"))

    runner = web.AppRunner(make_app(station, cfg))
    ca_runner = web.AppRunner(make_ca_app(tls_dir / "ca.crt"))
    await runner.setup()
    await ca_runner.setup()
    await station.start()
    try:
        await web.TCPSite(runner, "0.0.0.0", cfg.web_port, ssl_context=ctx).start()
        log.info("Weboberfläche: https://0.0.0.0:%d", cfg.web_port)
        try:
            await web.TCPSite(ca_runner, "0.0.0.0", cfg.ca_port).start()
            log.info("Zertifikats-Download: http://0.0.0.0:%d/ca", cfg.ca_port)
        except OSError as exc:
            log.warning("Zertifikats-Port %d nicht nutzbar (%s) – "
                        "CA-Download nicht verfügbar", cfg.ca_port, exc)

        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, stop.set)
            except (NotImplementedError, RuntimeError):
                pass
        await stop.wait()
    finally:
        await runner.cleanup()
        await ca_runner.cleanup()
        await station.stop()


def main(argv: Optional[List[str]] = None) -> None:
    p = argparse.ArgumentParser(prog="fmnetweb",
                                description="FM-Funknetz im Browser")
    p.add_argument("--config", default="/etc/fmnetweb/config.json")
    p.add_argument("--data", default="/var/lib/fmnetweb")
    p.add_argument("--tls", default="/etc/fmnetweb/tls")
    p.add_argument("--version", action="version",
                   version="FMNetWeb %s – Copyright (C) 2026 Frank, DF6AX – "
                           "GPL-2.0-or-later" % __version__)
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    tls = Path(args.tls)
    missing = [str(f) for f in (tls / "server.crt", tls / "server.key") if not f.exists()]
    if missing:
        log.error("TLS-Zertifikat fehlt: %s – bitte install.sh erneut ausführen.",
                  ", ".join(missing))
        sys.exit(1)
    try:
        asyncio.run(_serve(Path(args.config), Path(args.data), tls))
    except KeyboardInterrupt:
        pass
    except OSError as exc:
        log.error("Dienst konnte nicht starten: %s", exc)
        sys.exit(1)


if __name__ == "__main__":
    main()

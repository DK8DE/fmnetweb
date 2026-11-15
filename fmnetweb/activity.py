# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import aiohttp

log = logging.getLogger(__name__)

# Das Netz schickt nicht immer ein "stop" – ohne Meldung gilt eine Sendung
# nach dieser Zeit als beendet.
STALE_S = 300.0
LASTHEARD_MAX = 20
HTTP_TIMEOUT = aiohttp.ClientTimeout(total=10)


class TgNames:
    """Talkgroup-Namen aus tgdb.php mit lokalem Cache."""

    def __init__(self, cache_path: Path,
                 url: str = "https://dashboard.fm-funknetz.de/tgdb.php"):
        self.cache_path = Path(cache_path)
        self.url = url
        self._names: Dict[int, str] = {}
        self.load_cache()

    @staticmethod
    def _parse(data: Any) -> Dict[int, str]:
        out: Dict[int, str] = {}
        if isinstance(data, dict):
            pairs = list(data.items())
        elif isinstance(data, list):
            pairs = [(e.get("tg"), e.get("name")) for e in data
                     if isinstance(e, dict)]
        else:
            raise ValueError("unbekanntes TG-Format")
        for k, v in pairs:
            try:
                out[int(k)] = str(v if v is not None else "")
            except (TypeError, ValueError):
                continue
        return out

    def load_cache(self) -> None:
        try:
            data = json.loads(self.cache_path.read_text(encoding="utf-8"))
            self._names = self._parse(data)
        except (OSError, ValueError):
            pass

    def name(self, tg: int) -> str:
        return self._names.get(tg, "")

    def all(self) -> List[Tuple[int, str]]:
        """Alle bekannten TGs mit Namen, nach Nummer sortiert."""
        return sorted(self._names.items())

    async def refresh(self) -> bool:
        try:
            async with aiohttp.ClientSession(timeout=HTTP_TIMEOUT) as s:
                async with s.get(self.url) as r:
                    r.raise_for_status()
                    text = await r.text()
            names = self._parse(json.loads(text))
            if not names:
                raise ValueError("leere TG-Liste")
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError) as e:
            log.warning("TG-Namen nicht abrufbar: %s", e)
            return False
        self._names = names
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache_path.with_name(self.cache_path.name + ".tmp")
            tmp.write_text(json.dumps({str(k): v for k, v in names.items()},
                                      ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.cache_path)
        except OSError as e:
            log.warning("TG-Cache nicht schreibbar: %s", e)
        return True


def _default_mqtt_factory() -> Any:
    import paho.mqtt.client as mqtt
    return mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, transport="websockets")


class NetActivity:
    """Aktive Sprecher im Netz (MQTT, Fallback live.json) und Lastheard."""

    def __init__(self,
                 on_change: Callable[[List[dict]], None],
                 on_lastheard: Callable[[List[dict]], None],
                 clock: Callable[[], float] = time.time,
                 *,
                 mqtt_factory: Optional[Callable[[], Any]] = None,
                 mqtt_host: str = "status.thueringen.link",
                 mqtt_port: int = 443,
                 live_url: str = "https://dashboard.fm-funknetz.de/data/live.json",
                 lastheard_url: str = "https://dashboard.fm-funknetz.de/data/lastheard.json",
                 fallback_delay: float = 15.0,
                 poll_interval: float = 3.0,
                 reconnect_delay: float = 5.0):
        self._on_change = on_change
        self._on_lastheard = on_lastheard
        self._clock = clock
        self._mqtt_factory = mqtt_factory or _default_mqtt_factory
        self._host = mqtt_host
        self._port = mqtt_port
        self._live_url = live_url
        self._lh_url = lastheard_url
        self._fallback_delay = fallback_delay
        self._poll_interval = poll_interval
        self._reconnect_delay = reconnect_delay
        self._active: Dict[Tuple[int, str], float] = {}
        self._lastheard: List[dict] = []
        self._last_active_sig: List[dict] = []
        self._last_lh_sig: List[dict] = []
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._client: Any = None
        self._tasks: List["asyncio.Future[None]"] = []
        self._connected = False
        self._down_since = 0.0
        self._running = False

    def set_endpoints(self, mqtt_host: str, mqtt_port: int,
                      live_url: str, lastheard_url: str) -> bool:
        """Neue Serveradressen; True, wenn sich etwas geändert hat.

        Wirkt beim nächsten start() – der Aufrufer startet bei Bedarf neu."""
        new = (mqtt_host, mqtt_port, live_url, lastheard_url)
        if new == (self._host, self._port, self._live_url, self._lh_url):
            return False
        self._host, self._port, self._live_url, self._lh_url = new
        return True

    # ---- Zustand ---------------------------------------------------------
    def _purge(self) -> bool:
        now = self._clock()
        stale = [k for k, since in self._active.items() if now - since > STALE_S]
        for k in stale:
            del self._active[k]
        return bool(stale)

    def active(self) -> List[dict]:
        if self._purge():
            self._emit()
        return self._snapshot()

    def _snapshot(self) -> List[dict]:
        items = [{"tg": k[0], "call": k[1], "since": since}
                 for k, since in self._active.items()]
        items.sort(key=lambda e: e["since"], reverse=True)
        return items

    def lastheard(self) -> List[dict]:
        return [dict(e) for e in self._lastheard]

    def _emit(self) -> None:
        self._purge()
        a = self._snapshot()
        if a != self._last_active_sig:
            self._last_active_sig = [dict(e) for e in a]
            try:
                self._on_change(a)
            except Exception:
                log.exception("on_change-Callback fehlgeschlagen")

    def _emit_lh(self) -> None:
        lh = self.lastheard()
        if lh != self._last_lh_sig:
            self._last_lh_sig = lh
            try:
                self._on_lastheard(lh)
            except Exception:
                log.exception("on_lastheard-Callback fehlgeschlagen")

    # ---- Eingaenge -------------------------------------------------------
    def handle_mqtt(self, topic: str, payload: bytes) -> None:
        if not topic.endswith("statethr/1"):
            return
        try:
            d = json.loads(payload)
            call = str(d["call"])
            tg = int(d["tg"])
            talk = d["talk"]
        except (ValueError, KeyError, TypeError):
            return
        key = (tg, call)
        now = self._clock()
        if talk == "start":
            # Je TG spricht nur einer, und ein Rufzeichen nur auf einer TG: ein
            # neuer Start beendet Einträge, deren "stop" verloren ging.
            for k in [k for k in self._active
                      if k != key and (k[0] == tg or k[1] == call)]:
                self._end(k, now)
            self._active[key] = now
        elif talk == "stop":
            self._end(key, now)
        else:
            return
        self._emit()

    def _end(self, key: Tuple[int, str], now: float) -> None:
        since = self._active.pop(key, None)
        if since is None:
            return
        entry = {"tg": key[0], "call": key[1], "ts": now,
                 "duration": max(0.0, now - since)}
        self._lastheard.insert(0, entry)
        del self._lastheard[LASTHEARD_MAX:]
        self._emit_lh()

    def handle_live_json(self, items: List[dict]) -> None:
        new: Dict[Tuple[int, str], float] = {}
        for e in items:
            try:
                new[(int(e["tg"]), str(e["call"]))] = float(e["ts_start"])
            except (KeyError, TypeError, ValueError):
                continue
        self._active = new
        self._emit()

    def handle_lastheard_json(self, items: List[dict]) -> None:
        out: List[dict] = []
        for e in items:
            try:
                out.append({"tg": int(e["tg"]), "call": str(e["call"]),
                            "ts": float(e["ts"]),
                            "duration": float(e.get("duration", 0))})
            except (KeyError, TypeError, ValueError):
                continue
        out.sort(key=lambda e: e["ts"], reverse=True)
        self._lastheard = out[:LASTHEARD_MAX]
        self._emit_lh()

    # ---- Lebenszyklus ----------------------------------------------------
    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._loop = asyncio.get_running_loop()
        self._down_since = self._loop.time()
        self._tasks = [asyncio.ensure_future(self._mqtt_supervisor()),
                       asyncio.ensure_future(self._poll_loop())]

    async def stop(self) -> None:
        self._running = False
        for t in self._tasks:
            t.cancel()
        for t in self._tasks:
            try:
                await t
            except asyncio.CancelledError:
                pass
            except Exception:
                log.exception("Aktivitaets-Task mit Fehler beendet")
        self._tasks = []
        client, self._client = self._client, None
        if client is not None:
            def _close() -> None:
                try:
                    client.disconnect()
                except Exception:
                    pass
                try:
                    client.loop_stop()
                except Exception:
                    pass
            await asyncio.get_running_loop().run_in_executor(None, _close)

    # ---- MQTT (paho-Thread) ----------------------------------------------
    def _threadsafe(self, fn: Callable[..., None], *args: Any) -> None:
        loop = self._loop
        if loop is None or not self._running:
            return
        try:
            loop.call_soon_threadsafe(fn, *args)
        except RuntimeError:
            pass

    def _set_connected(self, up: bool) -> None:
        if not self._running:
            return
        if up != self._connected:
            self._connected = up
            if not up and self._loop is not None:
                self._down_since = self._loop.time()

    def _setup_client(self) -> Any:
        client = self._mqtt_factory()
        client.tls_set()
        client.ws_set_options(path="/mqtt")

        def on_connect(c: Any, userdata: Any, flags: Any, reason_code: Any,
                       properties: Any = None) -> None:
            if getattr(reason_code, "is_failure", False):
                return
            try:
                c.subscribe("/server/statethr/1")
                c.subscribe("/server/m2/statethr/1")
            except Exception:
                log.exception("MQTT-Subscribe fehlgeschlagen")
            self._threadsafe(self._set_connected, True)

        def on_disconnect(c: Any, userdata: Any, *args: Any) -> None:
            self._threadsafe(self._set_connected, False)

        def on_message(c: Any, userdata: Any, msg: Any) -> None:
            self._threadsafe(self.handle_mqtt, msg.topic, bytes(msg.payload))

        client.on_connect = on_connect
        client.on_disconnect = on_disconnect
        client.on_message = on_message
        return client

    async def _mqtt_supervisor(self) -> None:
        loop = asyncio.get_running_loop()
        try:
            self._client = self._setup_client()
        except Exception:
            log.exception("MQTT-Client nicht erzeugbar")
            return
        client = self._client
        while self._running:
            try:
                await loop.run_in_executor(
                    None, client.connect, self._host, self._port, 30)
                client.loop_start()
                return  # paho verbindet ab hier selbst neu
            except asyncio.CancelledError:
                raise
            except Exception as e:
                log.warning("MQTT-Verbindung fehlgeschlagen: %s", e)
                await asyncio.sleep(self._reconnect_delay)

    # ---- Fallback-Polling ------------------------------------------------
    async def _poll_loop(self) -> None:
        loop = asyncio.get_running_loop()
        async with aiohttp.ClientSession(timeout=HTTP_TIMEOUT) as session:
            while True:
                await asyncio.sleep(self._poll_interval)
                try:
                    self._emit()  # veraltete Eintraege melden
                    if self._connected:
                        continue
                    if loop.time() - self._down_since < self._fallback_delay:
                        continue
                    await self._poll_once(session)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    log.exception("Fehler im Fallback-Polling")

    async def _poll_once(self, session: aiohttp.ClientSession) -> None:
        for url, handler in ((self._live_url, self.handle_live_json),
                             (self._lh_url, self.handle_lastheard_json)):
            try:
                async with session.get(url) as r:
                    r.raise_for_status()
                    data = await r.json(content_type=None)
                if isinstance(data, list):
                    handler(data)
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as e:
                log.warning("Polling %s fehlgeschlagen: %s", url, e)

# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Stationsverzeichnis: Name, Ort und Position anderer Stationen.

Quelle ist ausschließlich das offizielle MQTT des FM-Funknetzes. Ergebnisse
werden in ``data_dir/stations.json`` zwischengespeichert, damit nach einem
Neustart sofort Daten vorhanden sind.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .config import locator_to_latlon

log = logging.getLogger(__name__)

NAME_MAX = 40
LOCATION_MAX = 40  # Texte aus dem Netz: in jeder WS-Nachricht, daher begrenzt
LOCATOR_MAX = 10
SW_MAX = 40
CACHE_SAVE_S = 300.0  # Cache seltener schreiben (SD-Karte schonen)
TG_MAX = 99_999_999
_PUBLIC = ("name", "location", "lat", "lon", "locator", "sw")
EARTH_RADIUS_KM = 6371.0

Entry = Dict[str, Any]


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Großkreis-Entfernung (Haversine) in km."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(a)))


def _text(v: Any) -> str:
    if isinstance(v, bool) or v is None:
        return ""
    if isinstance(v, (str, int, float)):
        return str(v).strip()
    return ""


def _coord(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        f = float(v)
    elif isinstance(v, str):
        s = v.strip().strip(",").strip().replace(",", ".")
        if not s:
            return None
        try:
            f = float(s)
        except ValueError:
            return None
    else:
        return None
    return f if math.isfinite(f) else None


def _position(node: Dict[str, Any], locator: str) -> Tuple[Optional[float], Optional[float]]:
    lat, lon = _coord(node.get("LAT")), _coord(node.get("LONG"))
    if (lat is not None and lon is not None and -90 <= lat <= 90
            and -180 <= lon <= 180 and not (lat == 0 and lon == 0)):
        return lat, lon
    if locator:
        try:
            return locator_to_latlon(locator)
        except ValueError:
            pass
    return None, None


def _tg(v: Any) -> int:
    """Aktuell eingestellte TG eines Nodes (0 = keine/ungültig)."""
    if isinstance(v, bool):
        return 0
    if isinstance(v, str) and v.strip().isdigit():
        v = int(v.strip())
    return v if isinstance(v, int) and 0 < v <= TG_MAX else 0


def parse_node(node: Any) -> Optional[Entry]:
    """Wandelt einen Node der Statusseite in einen Verzeichnis-Eintrag.

    ``tg`` ist die TG, auf der die Station gerade steht (nur intern; nicht im
    Cache und nicht in ``lookup``).
    """
    if not isinstance(node, dict):
        return None
    name = _text(node.get("SysOp")) or _text(node.get("Sysop"))
    location = _text(node.get("Location")) or _text(node.get("nodeLocation"))
    locator = _text(node.get("Locator"))
    lat, lon = _position(node, locator)
    # Software der Station, z. B. „SvxLink 1.9.99.36“ oder „JaYTrX-iOS 0.9.0 (21)“
    sw = " ".join(p for p in (_text(node.get("sw")), _text(node.get("swVer"))) if p)
    return {"name": name[:NAME_MAX], "location": location[:LOCATION_MAX],
            "lat": lat, "lon": lon, "locator": locator[:LOCATOR_MAX],
            "sw": sw[:SW_MAX], "tg": _tg(node.get("tg"))}


def _public(e: Entry) -> Entry:
    return {k: e.get(k) for k in _PUBLIC}



TOPIC_NODE = "/server/state/nodes/"
TOPIC_ACTIVE_TG = "/server/state/activeTG/"
NODE_TTL_S = 6 * 3600       # Stationsdaten so lange gültig, dann neu holen
PENDING_MAX = 40            # gleichzeitig offene Einzel-Abos
PENDING_TIMEOUT_S = 30.0    # keine (retained) Antwort: Station unbekannt
NOTIFY_DELAY_S = 1.0        # Änderungen bündeln


def parse_mqtt_node(data: Any) -> Optional[Entry]:
    """Wandelt ``/server/state/nodes/<Rufzeichen>`` (offizielles MQTT) um."""
    if isinstance(data, (bytes, bytearray)):
        data = json.loads(bytes(data).decode("utf-8", errors="replace"))
    if not isinstance(data, dict):
        return None
    return parse_node({"Sysop": data.get("sysop"), "Location": data.get("location"),
                       "Locator": data.get("locator"), "LAT": data.get("lat"),
                       "LONG": data.get("lon"), "sw": data.get("sw"),
                       "swVer": data.get("swVer"), "tg": data.get("tg")})


class StationDirectory:
    """Rufzeichen → Name, Ort, Position – aus dem offiziellen MQTT des Netzes.

    Statt alle Stationen zu abonnieren (über 50 Nachrichten pro Sekunde) holt
    das Verzeichnis gezielt, was die Oberfläche braucht:

    * ``/server/state/activeTG/<TG>`` der eingestellten TG: wer dort steht (Auge),
    * ``/server/state/nodes/<Rufzeichen>`` einmalig für Stationen, die angezeigt
      werden. Die Topics sind „retained“: Die Daten kommen sofort, danach wird
      das Abo wieder beendet. Ergebnisse landen im Zwischenspeicher.
    """

    def __init__(self, *, cache_path: Optional[Path] = None,
                 clock: Callable[[], float] = time.time,
                 on_update: Optional[Callable[[], None]] = None, **_kw: Any) -> None:
        self.cache_path = Path(cache_path) if cache_path is not None else None
        self._clock = clock
        self.on_update = on_update
        self._nodes: Dict[str, Entry] = {}
        self._lower: Dict[str, str] = {}
        self._fetched: Dict[str, float] = {}   # Rufzeichen → Zeitpunkt der Daten
        self._tg = 0
        self._tg_calls: List[str] = []
        self._hub: Any = None
        self._pending: Dict[str, float] = {}   # offene Einzel-Abos → Beginn
        self._queue: List[str] = []
        self._dirty = False
        self._notify: Optional[asyncio.TimerHandle] = None
        self._cache_saved: Optional[float] = None
        self._running = False

    # --- Anbindung ------------------------------------------------------
    def attach(self, hub: Any) -> None:
        """Hängt sich an die MQTT-Verbindung von NetActivity."""
        self._hub = hub
        hub.add_handler(TOPIC_NODE, self.handle_node)
        hub.add_handler(TOPIC_ACTIVE_TG, self.handle_active_tg)

    def set_tg(self, tg: Any) -> None:
        """Eingestellte TG: deren Stationsliste abonnieren."""
        tg = tg if isinstance(tg, int) and not isinstance(tg, bool) and tg > 0 else 0
        if tg == self._tg:
            return
        if self._hub is not None and self._tg:
            self._hub.unsubscribe(TOPIC_ACTIVE_TG + str(self._tg))
        self._tg, self._tg_calls = tg, []
        if self._hub is not None and tg:
            self._hub.subscribe(TOPIC_ACTIVE_TG + str(tg))

    def want(self, calls: Any) -> None:
        """Stationsdaten für diese Rufzeichen holen, falls nicht frisch vorhanden."""
        now = self._clock()
        for call in calls:
            if not isinstance(call, str) or not call or "/" in call or "#" in call \
                    or "+" in call:
                continue
            if call in self._pending or call in self._queue:
                continue
            ts = self._fetched.get(call)
            if ts is not None and now - ts < NODE_TTL_S:
                continue
            self._queue.append(call)
        self._pump()

    def _pump(self) -> None:
        if self._hub is None:
            return
        now = self._clock()
        for call, since in list(self._pending.items()):
            if now - since >= PENDING_TIMEOUT_S:
                self._done(call)
                self._fetched.setdefault(call, now)  # unbekannt: nicht sofort erneut
        while self._queue and len(self._pending) < PENDING_MAX:
            call = self._queue.pop(0)
            self._pending[call] = now
            self._hub.subscribe(TOPIC_NODE + call)

    def _done(self, call: str) -> None:
        if self._pending.pop(call, None) is not None and self._hub is not None:
            self._hub.unsubscribe(TOPIC_NODE + call)

    # --- Nachrichten ----------------------------------------------------
    def handle_node(self, topic: str, payload: bytes) -> None:
        call = topic[len(TOPIC_NODE):]
        if not call:
            return
        self._done(call)
        self._pump()
        try:
            e = parse_mqtt_node(payload) if payload else None
        except ValueError:
            e = None
        self._fetched[call] = self._clock()
        if e is None:
            return
        e.pop("tg", None)  # wer auf welcher TG steht, kommt aus activeTG
        if self._nodes.get(call) != e:
            self._nodes[call] = e
            self._lower.setdefault(call.lower(), call)
            self._changed()

    def handle_active_tg(self, topic: str, payload: bytes) -> None:
        try:
            tg = int(topic[len(TOPIC_ACTIVE_TG):])
            calls = json.loads(payload) if payload else []
        except ValueError:
            return
        if tg != self._tg or not isinstance(calls, list):
            return
        calls = sorted({c for c in calls if isinstance(c, str) and c})
        if calls != self._tg_calls:
            self._tg_calls = calls
            self.want(calls)
            self._changed()

    def _changed(self) -> None:
        self._dirty = True
        if self._notify is not None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self._flush()
            return
        self._notify = loop.call_later(NOTIFY_DELAY_S, self._flush)

    def _flush(self) -> None:
        self._notify = None
        if not self._dirty:
            return
        self._dirty = False
        now = self._clock()
        if self._cache_saved is None or now - self._cache_saved >= CACHE_SAVE_S:
            self._save_cache()
            self._cache_saved = now
        if self.on_update is not None:
            try:
                self.on_update()
            except Exception:
                log.exception("on_update des Stationsverzeichnisses fehlgeschlagen")

    # --- Nachschlagen ---------------------------------------------------
    def lookup(self, call: str) -> Optional[Entry]:
        if not isinstance(call, str) or not call:
            return None
        e = self._nodes.get(call)
        if e is None:
            key = self._lower.get(call.lower())
            e = self._nodes.get(key) if key is not None else None
        return _public(e) if e is not None else None

    def on_tg(self, tg: Any) -> List[str]:
        """Rufzeichen aller Stationen, die laut Netz gerade auf ``tg`` stehen."""
        if isinstance(tg, bool) or not isinstance(tg, int) or tg <= 0 or tg != self._tg:
            return []
        return list(self._tg_calls)

    def __len__(self) -> int:
        return len(self._nodes)

    # --- Zwischenspeicher -----------------------------------------------
    def load_cache(self) -> None:
        if self.cache_path is None:
            return
        try:
            data = json.loads(self.cache_path.read_text(encoding="utf-8"))
            raw = data.get("nodes") if isinstance(data, dict) else None
            if not isinstance(raw, dict):
                raise ValueError("Cache ohne nodes")
            fetched = data.get("fetched") if isinstance(data.get("fetched"), dict) else {}
        except FileNotFoundError:
            return
        except (OSError, ValueError, AttributeError) as e:
            log.warning("Stations-Cache unlesbar: %s", e)
            return
        for call, e in raw.items():
            if not isinstance(call, str) or not isinstance(e, dict):
                continue
            lat, lon = _coord(e.get("lat")), _coord(e.get("lon"))
            if lat is None or lon is None:
                lat = lon = None
            self._nodes[call] = {"name": _text(e.get("name"))[:NAME_MAX],
                                 "location": _text(e.get("location"))[:LOCATION_MAX],
                                 "lat": lat, "lon": lon,
                                 "locator": _text(e.get("locator"))[:LOCATOR_MAX],
                                 "sw": _text(e.get("sw"))[:SW_MAX]}
            ts = _coord(fetched.get(call))
            if ts is not None:
                self._fetched[call] = ts
        self._lower = {}
        for call in self._nodes:
            self._lower.setdefault(call.lower(), call)

    def _save_cache(self) -> None:
        if self.cache_path is None:
            return
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache_path.with_name(self.cache_path.name + ".tmp")
            public = {c: _public(e) for c, e in self._nodes.items()}
            fetched = {c: self._fetched[c] for c in public if c in self._fetched}
            tmp.write_text(json.dumps({"ts": self._clock(), "nodes": public,
                                       "fetched": fetched}, ensure_ascii=False),
                           encoding="utf-8")
            os.replace(tmp, self.cache_path)
        except OSError as e:
            log.warning("Stations-Cache nicht schreibbar: %s", e)

    # --- Lebenszyklus ---------------------------------------------------
    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        await asyncio.get_running_loop().run_in_executor(None, self.load_cache)

    async def stop(self) -> None:
        self._running = False
        if self._notify is not None:
            self._notify.cancel()
            self._notify = None
        if self._dirty:
            self._dirty = False
            self._save_cache()

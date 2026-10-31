"""Stationsverzeichnis: Name, Ort und Position anderer Stationen.

Quelle sind die Statusseiten der Reflektoren (JSON mit ``{"nodes": {...}}``).
Das Verzeichnis wird regelmäßig neu geladen und in ``data_dir/stations.json``
zwischengespeichert, damit nach einem Neustart sofort Daten vorhanden sind.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional, Tuple

import aiohttp

from .config import locator_to_latlon

log = logging.getLogger(__name__)

DEFAULT_URLS = ["http://1.reflector-network.eu:58091/status",
                "http://2.reflector-network.eu:58091/status"]
HTTP_TIMEOUT_S = 15.0
NAME_MAX = 40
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


def parse_node(node: Any) -> Optional[Entry]:
    """Wandelt einen Node der Statusseite in einen Verzeichnis-Eintrag."""
    if not isinstance(node, dict):
        return None
    name = _text(node.get("SysOp")) or _text(node.get("Sysop"))
    location = _text(node.get("Location")) or _text(node.get("nodeLocation"))
    locator = _text(node.get("Locator"))
    lat, lon = _position(node, locator)
    return {"name": name[:NAME_MAX], "location": location,
            "lat": lat, "lon": lon, "locator": locator}


def _score(e: Entry) -> int:
    return (2 if e["lat"] is not None else 0) + bool(e["name"]) + bool(e["location"])


def parse_status(data: Any) -> Dict[str, Entry]:
    """Alle Nodes einer Statusseite; ValueError bei unbekanntem Format."""
    if not isinstance(data, dict) or not isinstance(data.get("nodes"), dict):
        raise ValueError("Statusseite ohne nodes-Objekt")
    out: Dict[str, Entry] = {}
    for call, node in data["nodes"].items():
        e = parse_node(node)
        if e is not None and isinstance(call, str) and call:
            out[call] = e
    return out


async def _http_fetch(url: str) -> Any:
    timeout = aiohttp.ClientTimeout(total=HTTP_TIMEOUT_S)
    async with aiohttp.ClientSession(timeout=timeout) as s:
        async with s.get(url) as r:
            r.raise_for_status()
            return await r.json(content_type=None)


class StationDirectory:
    """Rufzeichen → Name, Ort, Position (aus den Reflektor-Statusseiten)."""

    def __init__(self, urls: Optional[List[str]] = None, *,
                 cache_path: Optional[Path] = None,
                 interval_s: float = 300.0,
                 fetch: Optional[Callable[[str], Awaitable[Any]]] = None,
                 clock: Callable[[], float] = time.time,
                 on_update: Optional[Callable[[], None]] = None) -> None:
        self.urls = list(DEFAULT_URLS if urls is None else urls)
        self.cache_path = Path(cache_path) if cache_path is not None else None
        self.interval_s = interval_s
        self._fetch = fetch or _http_fetch
        self._clock = clock
        self.on_update = on_update
        self.updated_ts: Optional[float] = None
        self._nodes: Dict[str, Entry] = {}
        self._lower: Dict[str, str] = {}
        self._task: Optional[asyncio.Task] = None

    # --- Nachschlagen ---------------------------------------------------
    def lookup(self, call: str) -> Optional[Entry]:
        if not isinstance(call, str) or not call:
            return None
        e = self._nodes.get(call)
        if e is None:
            key = self._lower.get(call.lower())
            e = self._nodes.get(key) if key is not None else None
        return dict(e) if e is not None else None

    def __len__(self) -> int:
        return len(self._nodes)

    def _set(self, nodes: Dict[str, Entry]) -> None:
        lower: Dict[str, str] = {}
        for call in nodes:
            lower.setdefault(call.lower(), call)
        self._nodes = nodes
        self._lower = lower

    # --- Laden ----------------------------------------------------------
    async def refresh(self) -> bool:
        """Lädt alle Statusseiten; ersetzt das Verzeichnis nur bei Erfolg."""
        merged: Dict[str, Entry] = {}
        for url in self.urls:
            try:
                nodes = parse_status(await self._fetch(url))
            except asyncio.CancelledError:
                raise
            except Exception as e:  # Netz, JSON, Format – alter Stand bleibt
                log.warning("Statusseite %s nicht abrufbar: %s", url, e)
                continue
            for call, e in nodes.items():
                old = merged.get(call)
                if old is None or _score(e) > _score(old):
                    merged[call] = e
        if not merged:
            return False
        self._set(merged)
        self.updated_ts = self._clock()
        self._save_cache()
        return True

    def load_cache(self) -> None:
        if self.cache_path is None:
            return
        try:
            data = json.loads(self.cache_path.read_text(encoding="utf-8"))
            raw = data.get("nodes") if isinstance(data, dict) else None
            if not isinstance(raw, dict):
                raise ValueError("Cache ohne nodes")
            nodes: Dict[str, Entry] = {}
            for call, e in raw.items():
                if not isinstance(call, str) or not isinstance(e, dict):
                    continue
                lat, lon = _coord(e.get("lat")), _coord(e.get("lon"))
                if lat is None or lon is None:
                    lat = lon = None
                nodes[call] = {"name": _text(e.get("name"))[:NAME_MAX],
                               "location": _text(e.get("location")),
                               "lat": lat, "lon": lon,
                               "locator": _text(e.get("locator"))}
        except FileNotFoundError:
            return
        except (OSError, ValueError, AttributeError) as e:
            log.warning("Stations-Cache unlesbar: %s", e)
            return
        if nodes:
            self._set(nodes)

    def _save_cache(self) -> None:
        if self.cache_path is None:
            return
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache_path.with_name(self.cache_path.name + ".tmp")
            tmp.write_text(json.dumps({"ts": self.updated_ts, "nodes": self._nodes},
                                      ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.cache_path)
        except OSError as e:
            log.warning("Stations-Cache nicht schreibbar: %s", e)

    # --- Lebenszyklus ---------------------------------------------------
    async def start(self) -> None:
        if self._task is not None:
            return
        self.load_cache()
        self._task = asyncio.get_running_loop().create_task(self._loop())

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task is None:
            return
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception:
            log.exception("Stationsverzeichnis-Task mit Fehler beendet")

    async def _loop(self) -> None:
        while True:
            try:
                if await self.refresh() and self.on_update is not None:
                    self.on_update()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Stationsverzeichnis konnte nicht aktualisiert werden")
            await asyncio.sleep(self.interval_s)

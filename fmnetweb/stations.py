# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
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
LOCATION_MAX = 40  # Texte aus dem Netz: in jeder WS-Nachricht, daher begrenzt
LOCATOR_MAX = 10
SW_MAX = 40
FETCH_MAX_BYTES = 5 * 1024 * 1024  # Statusseite heute ~83 KB
REFRESH_S = 60.0  # aktuelle TG je Station soll halbwegs frisch sein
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


def _score(e: Entry) -> int:
    return (2 if e["lat"] is not None else 0) + bool(e["name"]) + bool(e["location"])


def parse_status(data: Any) -> Dict[str, Entry]:
    """Alle Nodes einer Statusseite; ValueError bei unbekanntem Format.

    ``data`` darf bereits dekodiert sein oder als JSON-Text/-Bytes vorliegen.
    """
    if isinstance(data, (bytes, bytearray)):
        data = json.loads(bytes(data).decode("utf-8", errors="replace"))
    elif isinstance(data, str):
        data = json.loads(data)
    if not isinstance(data, dict) or not isinstance(data.get("nodes"), dict):
        raise ValueError("Statusseite ohne nodes-Objekt")
    out: Dict[str, Entry] = {}
    for call, node in data["nodes"].items():
        e = parse_node(node)
        if e is not None and isinstance(call, str) and call:
            out[call] = e
    # Twin-Betrieb (seit 11/2026): die Stationen des Partner-Reflektors stehen
    # als Liste unter twin.nodes, das Rufzeichen im Feld „callsign“.
    twin = data.get("twin")
    tnodes = twin.get("nodes") if isinstance(twin, dict) else None
    if isinstance(tnodes, list):
        for node in tnodes:
            if not isinstance(node, dict) or node.get("hidden") is True:
                continue
            call = node.get("callsign")
            if not isinstance(call, str) or not call or call in out:
                continue
            e = parse_node(node)
            if e is not None:
                out[call] = e
    return out


async def _http_fetch(url: str) -> Any:
    timeout = aiohttp.ClientTimeout(total=HTTP_TIMEOUT_S)
    async with aiohttp.ClientSession(timeout=timeout) as s:
        async with s.get(url) as r:
            r.raise_for_status()
            if r.content_length is not None and r.content_length > FETCH_MAX_BYTES:
                raise ValueError("Statusseite zu groß (%d Bytes)" % r.content_length)
            # nur die Rohdaten (begrenzt); JSON-Dekodierung läuft im Thread-Pool
            chunks: List[bytes] = []
            total = 0
            while True:
                chunk = await r.content.read(65536)
                if not chunk:
                    return b"".join(chunks)
                total += len(chunk)
                if total > FETCH_MAX_BYTES:
                    raise ValueError("Statusseite zu groß (über %d Bytes)" % FETCH_MAX_BYTES)
                chunks.append(chunk)


class StationDirectory:
    """Rufzeichen → Name, Ort, Position (aus den Reflektor-Statusseiten)."""

    def __init__(self, urls: Optional[List[str]] = None, *,
                 cache_path: Optional[Path] = None,
                 interval_s: float = REFRESH_S,
                 fetch: Optional[Callable[[str], Awaitable[Any]]] = None,
                 clock: Callable[[], float] = time.time,
                 on_update: Optional[Callable[[], None]] = None,
                 parse: Callable[[Any], Dict[str, Entry]] = parse_status) -> None:
        self.urls = list(DEFAULT_URLS if urls is None else urls)
        self.cache_path = Path(cache_path) if cache_path is not None else None
        self.interval_s = interval_s
        self._fetch = fetch or _http_fetch
        self._parse = parse
        self._clock = clock
        self.on_update = on_update
        self.updated_ts: Optional[float] = None
        self._nodes: Dict[str, Entry] = {}
        self._lower: Dict[str, str] = {}
        self._by_tg: Dict[int, List[str]] = {}
        self._cache_saved: Optional[float] = None
        self._task: Optional[asyncio.Task] = None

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
        """Rufzeichen aller Stationen, die laut Statusseite gerade auf ``tg`` stehen."""
        if isinstance(tg, bool) or not isinstance(tg, int) or tg <= 0:
            return []
        return list(self._by_tg.get(tg, ()))

    def __len__(self) -> int:
        return len(self._nodes)

    @staticmethod
    def _index(nodes: Dict[str, Entry]) -> Dict[str, str]:
        lower: Dict[str, str] = {}
        for call in nodes:
            lower.setdefault(call.lower(), call)
        return lower

    def _set(self, nodes: Dict[str, Entry], lower: Optional[Dict[str, str]] = None) -> None:
        self._nodes = nodes
        self._lower = lower if lower is not None else self._index(nodes)
        by_tg: Dict[int, List[str]] = {}
        for call in sorted(nodes):
            tg = nodes[call].get("tg") or 0
            if tg:
                by_tg.setdefault(tg, []).append(call)
        self._by_tg = by_tg

    # --- Laden ----------------------------------------------------------
    async def refresh(self) -> bool:
        """Lädt alle Statusseiten und aktualisiert das Verzeichnis.

        Nur der HTTP-Abruf läuft im Event-Loop; Dekodieren, Zusammenführen und
        Cache schreiben laufen im Thread-Pool, damit der Audiotakt nicht stockt.
        Fällt eine Seite aus, bleiben deren Einträge aus dem alten Stand erhalten;
        nur wenn alle Seiten geliefert haben, verschwinden veraltete Einträge.
        """
        raws: List[Tuple[str, Any]] = []
        for url in self.urls:
            try:
                raws.append((url, await self._fetch(url)))
            except asyncio.CancelledError:
                raise
            except Exception as e:  # Netz – alter Stand bleibt
                log.warning("Statusseite %s nicht abrufbar: %s", url, e)
        if not raws:
            return False
        loop = asyncio.get_running_loop()
        ts = self._clock()
        result = await loop.run_in_executor(None, self._build, raws, self._nodes, ts)
        if result is None:
            return False
        nodes, lower = result
        self._set(nodes, lower)
        self.updated_ts = ts
        return True

    def _build(self, raws: List[Tuple[str, Any]], old: Dict[str, Entry],
               ts: float) -> Optional[Tuple[Dict[str, Entry], Dict[str, str]]]:
        """Thread-Pool: dekodieren, zusammenführen, Cache schreiben."""
        merged: Dict[str, Entry] = {}
        ok = 0
        for url, raw in raws:
            try:
                nodes = self._parse(raw)
            except Exception as e:  # JSON, Format – Quelle gilt als ausgefallen
                log.warning("Statusseite %s unbrauchbar: %s", url, e)
                continue
            if not nodes:
                log.warning("Statusseite %s ohne Einträge", url)
                continue
            ok += 1
            for call, e in nodes.items():
                prev = merged.get(call)
                if prev is None or _score(e) > _score(prev):
                    if prev is not None and not e.get("tg") and prev.get("tg"):
                        e = dict(e, tg=prev["tg"])
                    merged[call] = e
                elif not prev.get("tg") and e.get("tg"):
                    merged[call] = dict(prev, tg=e["tg"])
        if not ok:
            return None
        if ok < len(self.urls):
            # Teilerfolg: Einträge der ausgefallenen Seite(n) behalten – für Name
            # und Ort, aber ohne TG (sonst zählte das Auge veraltete Stände)
            combined = {c: dict(e, tg=0) for c, e in old.items()}
            combined.update(merged)
            merged = combined
        if self._cache_saved is None or ts - self._cache_saved >= CACHE_SAVE_S:
            self._save_cache(merged, ts)
            self._cache_saved = ts
        return merged, self._index(merged)

    def load_cache(self) -> None:
        loaded = self._read_cache()
        if loaded:
            self._set(*loaded)

    def _read_cache(self) -> Optional[Tuple[Dict[str, Entry], Dict[str, str]]]:
        """Liest den Cache (auch im Thread-Pool aufrufbar, ändert nichts)."""
        if self.cache_path is None:
            return None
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
                               "location": _text(e.get("location"))[:LOCATION_MAX],
                               "lat": lat, "lon": lon,
                               "locator": _text(e.get("locator"))[:LOCATOR_MAX],
                               "sw": _text(e.get("sw"))[:SW_MAX]}
        except FileNotFoundError:
            return None
        except (OSError, ValueError, AttributeError) as e:
            log.warning("Stations-Cache unlesbar: %s", e)
            return None
        return (nodes, self._index(nodes)) if nodes else None

    def _save_cache(self, nodes: Dict[str, Entry], ts: Optional[float]) -> None:
        if self.cache_path is None:
            return
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache_path.with_name(self.cache_path.name + ".tmp")
            public = {c: _public(e) for c, e in nodes.items()}
            tmp.write_text(json.dumps({"ts": ts, "nodes": public},
                                      ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.cache_path)
        except OSError as e:
            log.warning("Stations-Cache nicht schreibbar: %s", e)

    # --- Lebenszyklus ---------------------------------------------------
    async def start(self) -> None:
        if self._task is not None:
            return
        loaded = await asyncio.get_running_loop().run_in_executor(None, self._read_cache)
        if loaded and not self._nodes:
            self._set(*loaded)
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

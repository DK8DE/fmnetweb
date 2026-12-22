# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""SSTV-Bilder auf dem Linux-PC: speichern, auflisten, löschen."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

MAX_IMAGES = 200
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")
_CALL_RE = re.compile(r"[^A-Za-z0-9-]")


class SstvStore:
    def __init__(self, directory: Path, max_images: int = MAX_IMAGES) -> None:
        self.dir = Path(directory)
        self.max_images = max_images
        self.dir.mkdir(parents=True, exist_ok=True)
        self._index = self.dir / "index.json"

    def list(self) -> List[Dict[str, Any]]:
        items = self._load()
        items.sort(key=lambda e: float(e.get("ts") or 0), reverse=True)
        return items

    def get(self, image_id: str) -> Optional[Dict[str, Any]]:
        if not _ID_RE.match(image_id or ""):
            return None
        for item in self._load():
            if item.get("id") == image_id:
                path = self._file(item)
                if path is None or not path.is_file():
                    return None
                out = dict(item)
                out["path"] = path
                return out
        return None

    def save(self, data: bytes, *, call: str = "", mode: str = "", tg: int = 26599,
             partial: bool = False, sent: bool = False, width: int = 0, height: int = 0,
             ext: str = "png", ts: Optional[float] = None) -> Dict[str, Any]:
        if not data:
            raise ValueError("leeres Bild")
        ext = "jpg" if ext in ("jpg", "jpeg") else "png"
        ts = time.time() if ts is None else float(ts)
        call = _CALL_RE.sub("", call or "")[:16]
        mode = re.sub(r"[^A-Za-z0-9_-]", "", mode or "")[:24] or "sstv"
        tg = int(tg) if tg else 26599
        image_id = "%d-%s" % (int(ts * 1000), mode)
        n = 1
        while (self.dir / ("%s.%s" % (image_id, ext))).exists():
            n += 1
            image_id = "%d-%s-%d" % (int(ts * 1000), mode, n)
        path = self.dir / ("%s.%s" % (image_id, ext))
        path.write_bytes(data)
        item = {
            "id": image_id, "ts": ts, "call": call, "mode": mode, "tg": tg,
            "partial": bool(partial), "sent": bool(sent),
            "width": int(width or 0), "height": int(height or 0),
            "ext": ext, "file": path.name,
        }
        items = [e for e in self._load() if e.get("id") != image_id]
        items.append(item)
        items.sort(key=lambda e: float(e.get("ts") or 0), reverse=True)
        while len(items) > self.max_images:
            old = items.pop()
            self._unlink(old)
        self._save(items)
        return item

    def delete_before(self, before: float) -> int:
        """Löscht Bilder mit Zeitstempel vor `before` (Unix-Sekunden)."""
        cutoff = float(before)
        items = self._load()
        keep = []
        deleted = 0
        for item in items:
            if float(item.get("ts") or 0) < cutoff:
                self._unlink(item)
                deleted += 1
            else:
                keep.append(item)
        if deleted:
            self._save(keep)
        return deleted

    def delete(self, image_id: str) -> bool:
        if not _ID_RE.match(image_id or ""):
            return False
        items = self._load()
        keep = []
        found = False
        for item in items:
            if item.get("id") == image_id:
                self._unlink(item)
                found = True
            else:
                keep.append(item)
        if found:
            self._save(keep)
        return found

    def _file(self, item: Dict[str, Any]) -> Optional[Path]:
        name = str(item.get("file") or "")
        if not name or "/" in name or "\\" in name or name.startswith("."):
            return None
        return self.dir / name

    def _unlink(self, item: Dict[str, Any]) -> None:
        path = self._file(item)
        if path is not None:
            try:
                path.unlink()
            except FileNotFoundError:
                pass

    def _load(self) -> List[Dict[str, Any]]:
        try:
            raw = json.loads(self._index.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(raw, list):
            return []
        return [e for e in raw if isinstance(e, dict) and e.get("id")]

    def _save(self, items: List[Dict[str, Any]]) -> None:
        tmp = self._index.with_suffix(".tmp")
        tmp.write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self._index)

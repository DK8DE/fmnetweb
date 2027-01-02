# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Station: verbindet Reflektor, Suchlauf, Sendeschutz und Netz-Aktivität."""
from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from . import config as C
from .activity import NetActivity, TgNames
from .aprs import AprsBeacon
from .buddy_log import BuddyLog
from .capture import SstvCapture
from .recordings import Recordings
from .sstv_bg import SstvBackground
from .sstv_store import SstvStore
from .scanner import Scanner
from .stations import StationDirectory, distance_km
from .svxlink import SvxLinkClient
from .txguard import TxGuard

log = logging.getLogger(__name__)

TICK_S = 0.2
ONLINE_CHECK_S = 2.0   # Anmeldung der Buddys höchstens so oft neu bestimmen
STATE_PERIOD_S = 1.0
QUEUE_MAX = 25
FRAME_BYTES = 640
NAMES_REFRESH_S = 24 * 3600
TG_MAX = 99_999_999
HISTORY_LEN = 6  # Durchgänge je TG unter dem Display
CONNECTED = "verbunden"
RELEASED = "losgelassen"
SSTV_TGS = (26599, 265990)  # SSTV-Bilder nur auf diesen TGs
assert len(SSTV_TGS) == C.MONITOR_TGS_RESERVED  # zählen zu den 30 Monitor-TGs
SSTV_AUTO_TAIL_S = 2.0    # nach dem Durchgang kurz auf der SSTV-TG bleiben
FOLLOW_TAIL_S = 2.0       # nach dem Durchgang kurz auf der Ziel-TG bleiben
TXT_SSTV_TG = "SSTV nur auf TG 26599 oder 265990"
TXT_SSTV_BUSY = "Senden nicht möglich: auf TG %d spricht gerade %s"

# Änderungen an diesen Feldern erfordern eine neue Reflektor-Anmeldung.
_REFLECTOR_FIELDS = ("servers", "port", "callsign", "auth_key", "default_tg",
                     "opus_bitrate")
# Stationsinfos: NodeInfo (SvxLink liest sie beim Start neu ein).
_INFO_FIELDS = ("locator", "lat", "lon", "qth", "sysop", "website")
# Eigene Position: Entfernungen in den Listen neu berechnen.
_POS_FIELDS = ("locator", "lat", "lon")
# Änderungen an diesen Feldern lassen die APRS-Bake neu bewerten und melden.
_APRS_FIELDS = ("aprs_enabled", "aprs_callsign", "aprs_interval_min", "aprs_comment",
                "aprs_symbol", "aprs_server", "callsign", "locator", "lat", "lon")


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


class Station:
    def __init__(self, cfg_path: Path, data_dir: Path,
                 reflector_factory: Callable[..., Any] = SvxLinkClient, *,
                 activity_factory: Callable[..., Any] = NetActivity,
                 tgnames_factory: Callable[[Path], Any] = TgNames,
                 aprs_factory: Callable[..., Any] = AprsBeacon,
                 stations_factory: Callable[..., Any] = StationDirectory,
                 clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time) -> None:
        self.cfg_path = Path(cfg_path)
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.cfg: C.Config = C.load(self.cfg_path)
        self._clock = clock
        self._wall = wall
        # Gehörte Durchgänge je TG (nur fest eingestellte TG, nicht im Suchlauf)
        self._history: Dict[int, deque] = {}
        self._rx_open: Dict[int, Dict[str, Any]] = {}
        self.tgnames = tgnames_factory(self.data_dir / "tgdb.json")
        # Rohmitschnitt des SSTV-Empfangs (aus; nur per Konfigdatei einschaltbar)
        self.capture: Optional[SstvCapture] = (
            SstvCapture(self.data_dir / "capture") if self.cfg.sstv_capture else None)
        self.recordings = Recordings(self.data_dir / "recordings",
                                     max_files=self.cfg.recordings_max, clock=wall)
        self.recordings.trim()
        self.recordings.compress_old()
        self.recordings.trim()
        self._rec_jobs: Set[asyncio.Task] = set()
        self._rec_play: Optional[asyncio.Task] = None
        self._rec_play_owner: Optional[str] = None
        self._rec_play_name = ""
        self.sstv_store = SstvStore(self.data_dir / "sstv-images")
        self.reflector = reflector_factory(self.cfg, self._on_reflector_event,
                                           work_dir=self.data_dir / "svxlink")
        self.reflector.set_monitor(self._refl_monitor(self.cfg))
        self.scanner = Scanner(self.cfg.monitor_tgs, self.cfg.scan_hold_s,
                               self._scan_select, clock, net=self.cfg.scan_net,
                               exclude=set(SSTV_TGS))
        self.txguard = TxGuard(self.cfg.max_tx_s, self._on_tx_stop, clock)
        self.buddy_log = BuddyLog(self.data_dir / "buddy-heard.json", clock)
        self.buddy_log.keep(self.cfg.buddies)
        self._buddy_seen: Dict[str, float] = {}  # Wanduhr: Buddy zuletzt beim Sprechen bemerkt
        self._buddy_live: Set[str] = set()       # Buddys, die gerade sprechen
        # Angemeldete Geräte je Buddy: Rufzeichen → (TG, Monitor-TGs)
        self._buddy_online: Dict[str, Dict[str, Tuple[int, List[int]]]] = {}
        self._online_known = False
        self._online_key: Any = None
        self._online_next = 0.0
        # Letzter Durchgang je Monitor-TG; seltener schreiben, dort ist viel Betrieb
        self.tg_log = BuddyLog(self.data_dir / "monitor-heard.json", clock,
                               max_items=1, save_delay_s=600.0)
        self.tg_log.keep(str(t) for t in self.cfg.monitor_tgs)
        self._tg_live: Dict[int, str] = {}       # Monitor-TGs mit laufendem Durchgang
        self.sstv_bg = SstvBackground(
            self.sstv_store, self.data_dir, on_image=self._broadcast_state,
            tg_getter=lambda: self.reflector.current_tg)
        self.activity = activity_factory(self._on_active, self._on_lastheard)
        self.aprs = aprs_factory(lambda: self.cfg, self._aprs_info)
        self.stations = stations_factory(cache_path=self.data_dir / "stations.json",
                                         on_update=self._on_stations_update)
        # Stationsdaten kommen über dieselbe MQTT-Verbindung (offizielles MQTT)
        self.stations.attach(self.activity)
        self._apply_endpoints(self.cfg)
        self._subs: Dict[asyncio.Queue, Optional[str]] = {}
        self._talkers: Dict[int, str] = {}
        self._talk_since: Dict[int, float] = {}  # Beginn des Durchgangs je TG (monoton)
        self._talk_end: Dict[int, float] = {}    # letztes Durchgangsende je TG (Wanduhr)
        self._tasks: List[asyncio.Task] = []
        self._state_waiters: List[asyncio.Future] = []
        self._last_key: Optional[str] = None
        self._last_periodic = 0.0
        # SSTV-Sitzung: Clients mit offener SSTV-Ansicht, gemerkte TG + Suchlauf
        self._sstv_clients: Set[str] = set()
        self._sstv_tg: int = SSTV_TGS[0]  # gewählte SSTV-TG (nur im Speicher)
        self._sstv_prev: Optional[Tuple[Optional[int], bool]] = None
        # Hintergrundempfang über dieselbe Anmeldung (nur wenn die Wartezeit abgelaufen ist)
        self._sstv_auto: Optional[Tuple[Optional[int], bool, int]] = None
        self._sstv_auto_task: Optional[asyncio.Task] = None
        self._last_own_tx: Optional[float] = None  # monotonic: Ende der letzten eigenen Sendung
        self._last_tg_change: Optional[float] = None  # monotonic: letzter TG-Wechsel von Hand
        self._idle_pending = False  # Wartezeit läuft, danach Buddys und Favoriten prüfen
        # Automatischer Wechsel zu Zwei-Sterne-Buddy oder Sofort-Favorit
        self._follow: Optional[Tuple[Optional[int], bool, int]] = None
        self._follow_task: Optional[asyncio.Task] = None
        # Reflektor-Verbindung (Ein/Aus-Knopf in der Kopfzeile, nur bis zum Neustart)
        self.link_enabled = True
        self._link_lock = asyncio.Lock()
        # TCP-Audio-API: Empfangszuhörer und gehaltene Streams (SSTV weicht dann)
        self._api_listeners: List[Callable[[bytes], None]] = []
        self._api_streams = 0

    # --- Lebenszyklus ---------------------------------------------------
    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        await self.reflector.start()
        await self.sstv_bg.start()
        await self.activity.start()
        await self.aprs.start()
        await self.stations.start()
        self._tasks = [loop.create_task(self._tick_loop()),
                       loop.create_task(self._names_loop())]

    async def stop(self) -> None:
        self._follow_keep()
        tasks, self._tasks = self._tasks, []
        for t in tasks:
            t.cancel()
        for t in tasks:
            try:
                await t
            except asyncio.CancelledError:
                pass
            except Exception:
                log.exception("Station-Task mit Fehler beendet")
        try:
            if self.txguard.owner is not None:
                self.txguard.stop(self.txguard.owner, "Dienst beendet")
            await self.aprs.stop()
            await self.stations.stop()
            await self.activity.stop()
            await self.reflector.stop()
            await self.sstv_bg.stop()
        finally:
            self.buddy_log.flush()
            self.tg_log.flush()
            if self.capture is not None:
                self.capture.close()  # WAV-Kopf auch dann nachtragen, wenn ein stop() oben wirft
            path = self.recordings.stop()
            if path is not None:
                await asyncio.to_thread(self.recordings.compress, path)
            if self._rec_jobs:
                await asyncio.gather(*self._rec_jobs, return_exceptions=True)
            self._rec_play_cancel()

    async def _tick_loop(self) -> None:
        while True:
            await asyncio.sleep(TICK_S)
            try:
                self.tick()
            except Exception:
                log.exception("Fehler im Station-Tick")

    def tick(self) -> None:
        self.txguard.tick()
        if self.recordings.due():
            self._rec_stop("Aufnahme nach 10 Minuten beendet")
        self.scanner.tick(self.reflector.current_tg)
        self.buddy_log.tick()
        self.tg_log.tick()
        if self._idle_pending and self._idle_ok():
            # Wartezeit vorbei: wer jetzt noch spricht, wird sofort berücksichtigt
            self._idle_pending = False
            self._follow_consider(self.activity.active())
        r = self.reflector
        scanning = self._scanning()
        self.stations.set_tg(r.current_tg,
                             self.cfg.callsign if r.state == CONNECTED else "")
        self.stations.tick(watching=bool(self._subs),
                           calm=not (scanning or self.txguard.active))
        self._online_tick()
        key = self._state_key()
        now = self._clock()
        busy = self.txguard.active or self.scanner.holding_tg is not None
        if key != self._last_key or (busy and now - self._last_periodic >= STATE_PERIOD_S):
            self._broadcast_state()

    async def _names_loop(self) -> None:
        self.tgnames.load_cache()
        while True:
            try:
                if await self.tgnames.refresh():
                    self._broadcast_state()
                    self._send_all(self._tglist())
                    self._on_active(self.activity.active())
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("TG-Namen konnten nicht aktualisiert werden")
            await asyncio.sleep(NAMES_REFRESH_S)

    # --- Zustand --------------------------------------------------------
    @staticmethod
    def _refl_monitor(cfg: C.Config) -> List[int]:
        """Monitor-TGs für den Reflektor: die eingestellten plus die SSTV-TG.

        Der Reflektor meldet Sprecher auf überwachten TGs, so zeigt der
        SSTV-Reiter Betrieb auf TG 26599 auch an, wenn man woanders ist. Der
        Suchlauf nutzt weiter nur cfg.monitor_tgs."""
        return list(dict.fromkeys(list(cfg.monitor_tgs) + list(SSTV_TGS)))

    def _sstv_busy(self, tg: Optional[int] = None) -> Optional[Dict[str, Any]]:
        """Wer gerade auf der (gewählten) SSTV-TG sendet (oder None)."""
        if tg is None:
            tg = self._sstv_tg
        if tg in self._talkers:
            return {"call": self._talkers[tg] or ""}
        act = self._active_on(tg)
        return {"call": act["call"]} if act is not None else None

    def _talker(self) -> Optional[Dict[str, Any]]:
        tg = self.reflector.current_tg
        t = self.reflector.talker
        act = self._active_on(tg)
        if t is not None and t.get("tg") == tg:
            call = t.get("callsign")
        elif tg in self._talkers:
            call = self._talkers[tg]
        elif act is not None:
            # Mitten in einen Durchgang gewechselt: der Reflektor meldet den
            # laufenden Sprecher nicht nach, „Jetzt aktiv“ kennt ihn samt Beginn.
            call = act["call"]
        else:
            return None
        since = self._talk_since.get(tg)
        if since is not None:
            elapsed: Optional[float] = max(0.0, self._clock() - since)
        elif act is not None and act["call"] == call and _is_num(act.get("since")):
            elapsed = max(0.0, self._wall() - act["since"])
        else:
            elapsed = None
        e = self.stations.lookup(call) if isinstance(call, str) else None
        d = dict({"call": call, "tg": tg}, **self._station_info(call))
        d["elapsed_s"] = round(elapsed, 1) if elapsed is not None else None
        d["sw"] = (e.get("sw") or "") if e else ""
        return d

    def _active_on(self, tg: Any) -> Optional[Dict[str, Any]]:
        """Neuester Eintrag aus „Jetzt aktiv“ für ``tg`` (oder None)."""
        if not tg:
            return None
        ended = self._talk_end.get(tg)
        best = None
        for it in self.activity.active():
            if not (isinstance(it, dict) and it.get("tg") == tg
                    and isinstance(it.get("call"), str) and it["call"]):
                continue
            since = it.get("since") if _is_num(it.get("since")) else 0.0
            if ended is not None and since <= ended:
                continue  # Reflektor hat das Ende schon gemeldet, Liste hängt nach
            if best is None or since > (best.get("since") or 0):
                best = it
        return best

    def _station_info(self, call: Any) -> Dict[str, Any]:
        """Name, Ort und Entfernung (km, ganzzahlig) aus dem Stationsverzeichnis."""
        e = self.stations.lookup(call) if isinstance(call, str) else None
        if not e:
            return {"name": "", "location": "", "distance_km": None}
        dist = None
        own = C.position(self.cfg)
        if own is not None and e.get("lat") is not None and e.get("lon") is not None:
            dist = int(round(distance_km(own[0], own[1], e["lat"], e["lon"])))
        return {"name": e.get("name") or "", "location": e.get("location") or "",
                "distance_km": dist}

    def _station_full(self, call: Any) -> Dict[str, Any]:
        """Wie _station_info, zusätzlich Locator."""
        d = self._station_info(call)
        e = self.stations.lookup(call) if isinstance(call, str) else None
        d["locator"] = (e.get("locator") or "") if e else ""
        return d

    def _is_own(self, call: Any) -> bool:
        return isinstance(call, str) and bool(call) and call == self.cfg.callsign

    def _history_items(self, tg: Any) -> List[Dict[str, Any]]:
        out = []
        live = self._rx_open.get(tg) if _is_int(tg) else None
        # Laufender Durchgang steht schon oben, damit man die Station sofort
        # in die Buddy-Liste übernehmen kann. Gespeichert wird er erst am Ende.
        if (live and tg == self.reflector.current_tg and not self._scanning()
                and isinstance(live.get("call"), str) and live["call"]):
            d = {
                "call": live["call"],
                "ts": live["ts"],
                "duration": round(max(0.0, self._clock() - live["start"]), 1),
                "talking": True,
                "own": self._is_own(live["call"]),
            }
            d.update(self._station_full(live["call"]))
            out.append(d)
        for h in reversed(self._history.get(tg, ())):
            d = dict(h, own=self._is_own(h["call"]))
            d.update(self._station_full(h["call"]))
            out.append(d)
        return out

    def _tg_calls(self, tg: Any) -> List[str]:
        return list(self.stations.on_tg(tg)) if tg else []

    def tg_stations(self, tg: Any) -> List[Dict[str, Any]]:
        """Alle Stationen auf ``tg``, nach Entfernung sortiert (ohne Angabe zuletzt)."""
        return self._station_items(self._tg_calls(tg))

    def tg_listeners(self, tg: Any) -> List[Dict[str, Any]]:
        """Stationen, die ``tg`` nur im Monitor mithören, ebenso sortiert."""
        return self._station_items(self.stations.listeners(tg) if tg else [])

    def _station_items(self, calls: List[str]) -> List[Dict[str, Any]]:
        items = []
        for call in calls:
            d = {"call": call, "own": self._is_own(call)}
            d.update(self._station_full(call))
            items.append(d)
        items.sort(key=lambda d: (d["distance_km"] is None,
                                  d["distance_km"] or 0, d["call"].lower()))
        return items

    def _scanning(self) -> bool:
        return self.scanner.enabled or self.scanner.holding_tg is not None

    def _history_start(self, tg: Any, call: Any) -> None:
        if (not _is_int(tg) or not tg or tg != self.reflector.current_tg
                or self._scanning() or not isinstance(call, str) or not call):
            return
        self._rx_open[tg] = {"call": call, "ts": self._wall(), "start": self._clock()}

    def _history_stop(self, tg: Any) -> None:
        o = self._rx_open.pop(tg, None)
        if o is None:
            return
        dur = max(0.0, self._clock() - o["start"])
        self._history.setdefault(tg, deque(maxlen=HISTORY_LEN)).append(
            {"call": o["call"], "ts": o["ts"], "duration": round(dur, 1)})

    def snapshot(self, client_id: Optional[str] = None) -> Dict[str, Any]:
        r = self.reflector
        tg = r.current_tg
        tx = self.txguard
        return {
            "state": r.state,
            "status_text": r.status_text,
            "server": r.server,
            "callsign": self.cfg.callsign,
            "tg": tg,
            "tg_name": self.tgnames.name(tg) if tg else "",
            "talker": self._talker(),
            "tx": {"active": tx.active,
                   "owner_is_me": tx.active and client_id is not None
                   and tx.owner == client_id,
                   "elapsed_s": round(tx.elapsed_s, 1),
                   "max_s": tx.max_tx_s},
            "scan": self.scanner.status(),
            "monitor": list(self.cfg.monitor_tgs),
            "favorites": list(self.cfg.favorite_tgs),
            "favorite_switch": list(self.cfg.favorite_switch_tgs),
            # Namen der Favoriten- und Monitor-TGs (Favoriten-Fenster, Monitor-Liste)
            "tg_names": {str(t): n for t in dict.fromkeys(
                list(self.cfg.favorite_tgs) + list(self.cfg.monitor_tgs))
                if (n := self.tgnames.name(t))},
            "buddies": list(self.cfg.buddies),
            "buddy_switch": list(self.cfg.buddy_switch),
            "buddy_names": dict(self.cfg.buddy_names),
            "rx_buffer_ms": self.cfg.rx_buffer_ms,
            "aprs": self.aprs.status(),
            # None: noch keine Daten vom Netz (das Auge zeigt dann keine Zahl)
            "tg_count": len(self._tg_calls(tg)) if tg and self.stations.known(tg) else None,
            "tg_listeners": len(self.stations.listeners(tg)) if tg else 0,
            "history": self._history_items(tg),
            "link": self.link_enabled,
            "chat_url": self.cfg.chat_url,
            "rec": dict(self.recordings.status(), play=self._rec_play_owner is not None,
                        play_name=self._rec_play_name),
            "sstv": {"tg": self._sstv_tg, "tgs": list(SSTV_TGS),
                     "session": bool(self._sstv_clients),
                     "in_session": client_id is not None
                     and client_id in self._sstv_clients,
                     "busy": self._sstv_busy(),
                     "activity": {str(t): self._sstv_busy(t) for t in SSTV_TGS},
                     "auto": self._sstv_auto is not None and not self._sstv_clients,
                     "bg": self.sstv_bg.status()},
        }

    def _aprs_info(self) -> Dict[str, Any]:
        """Aktuelle TG für den APRS-Kommentar (nur wenn verbunden)."""
        r = self.reflector
        return {"tg": r.current_tg if r.state == CONNECTED else None}

    def _state_key(self) -> str:
        s = self.snapshot()
        s["tx"].pop("elapsed_s")
        s["scan"].pop("remaining_s", None)
        if s["talker"]:
            s["talker"].pop("elapsed_s", None)
        for h in s.get("history") or []:
            if isinstance(h, dict) and h.get("talking"):
                h.pop("duration", None)
        s["owner"] = self.txguard.owner
        return json.dumps(s, sort_keys=True, default=str)

    # --- Verteilung -----------------------------------------------------
    def subscribe(self, q: asyncio.Queue, client_id: Optional[str] = None) -> None:
        first = not self._subs
        self._subs[q] = client_id
        if first:
            self._sstv_auto_recheck()
        put_bounded(q, dict(self.snapshot(client_id), type="state"))
        put_bounded(q, {"type": "active", "items": self._named(self.activity.active())})
        put_bounded(q, self._seen_msg())
        self._online_tick()
        put_bounded(q, self._online_msg())
        put_bounded(q, {"type": "lastheard", "items": self._named(self.activity.lastheard())})
        put_bounded(q, self._tglist())

    def unsubscribe(self, q: asyncio.Queue) -> None:
        cid = self._subs.pop(q, None)
        if cid is not None:
            self.client_gone(cid)

    def client_gone(self, client_id: str) -> None:
        self.txguard.owner_gone(client_id)
        owner = self._rec_play_owner
        if owner == "rec:" + client_id:
            self._rec_play_cancel()
            self.txguard.owner_gone(owner)
        self._sstv_leave(client_id)
        if not self._subs:
            self._sstv_auto_recheck()

    def _send_all(self, msg: Any) -> None:
        for q in list(self._subs):
            put_bounded(q, msg)

    def _broadcast_state(self) -> None:
        self._last_key = self._state_key()
        self._last_periodic = self._clock()
        for q, cid in list(self._subs.items()):
            put_bounded(q, dict(self.snapshot(cid), type="state"))

    def _send_to(self, client_id: str, msg: Any) -> None:
        for q, cid in list(self._subs.items()):
            if cid == client_id:
                put_bounded(q, msg)

    def notice(self, text: str, client_id: Optional[str] = None) -> None:
        msg = {"type": "notice", "text": text}
        for q, cid in list(self._subs.items()):
            if client_id is None or cid == client_id:
                put_bounded(q, msg)

    def _named(self, items: List[dict]) -> List[dict]:
        out = []
        for e in items:
            d = dict(e)
            d["tg_name"] = self.tgnames.name(d.get("tg")) if _is_int(d.get("tg")) else ""
            d.update(self._station_info(d.get("call")))
            out.append(d)
        return out

    def _on_active(self, items: List[dict]) -> None:
        self.stations.want(e.get("call") for e in items if isinstance(e, dict))
        self._send_all({"type": "active", "items": self._named(items)})
        tgs = [e["tg"] for e in items if isinstance(e, dict) and _is_int(e.get("tg"))]
        self.scanner.set_net_active(tgs, self.reflector.current_tg)
        self._buddy_note(items, self.cfg.buddies)
        self._seen_update(items)
        self._follow_consider(items)

    def _seen_update(self, items: List[dict]) -> None:
        """Letzte Aktivität von Buddys und Monitor-TGs festhalten und melden.

        Gezählt wird bis zum Ende des Durchgangs."""
        rows = [it for it in items if isinstance(it, dict) and _is_int(it.get("tg"))
                and isinstance(it.get("call"), str)]
        buddies = {b for it in rows for b in self.cfg.buddies if self._buddy_entry(it["call"], [b])}
        tgs = {it["tg"]: it["call"] for it in rows if it["tg"] in self.cfg.monitor_tgs}
        for it in rows:
            if self._buddy_entry(it["call"], self.cfg.buddies):
                self.stations.heard(it["call"], it["tg"])
        now = self._wall()
        for b in buddies | self._buddy_live:
            self._buddy_seen[b] = now
        for tg, call in {**self._tg_live, **tgs}.items():
            self.tg_log.note(str(tg), call, tg, now)
        changed = buddies != self._buddy_live or tgs.keys() != self._tg_live.keys()
        self._buddy_live, self._tg_live = buddies, tgs
        if changed:
            self._send_all(self._seen_msg())

    def _online_tick(self) -> None:
        """Anmeldung der Buddys neu bestimmen, wenn sich die Belegung geändert hat."""
        now = self._clock()
        known = self.stations.occ_age() is not None
        key = (self.stations.revision, known, tuple(self.cfg.buddies))
        if key == self._online_key or now < self._online_next:
            return
        self._online_key, self._online_next = key, now + ONLINE_CHECK_S
        found: Dict[str, Dict[str, Tuple[int, List[int]]]] = {}
        if self.cfg.buddies:
            for call, where in self.stations.online().items():
                for b in self.cfg.buddies:
                    if self._buddy_entry(call, [b]):
                        found.setdefault(b, {})[call] = where
        if (known, found) != (self._online_known, self._buddy_online):
            self._online_known, self._buddy_online = known, found
            self._send_all(self._online_msg())

    def _online_msg(self) -> Dict[str, Any]:
        return {"type": "buddy_online", "known": self._online_known,
                "calls": sorted(self._buddy_online)}

    def _buddy_stations(self, buddy: str) -> List[Dict[str, Any]]:
        """Angemeldete Geräte eines Buddys mit TG und Monitor-TGs."""
        out = []
        for call, (tg, monitor) in sorted(self._buddy_online.get(buddy, {}).items()):
            e = self.stations.lookup(call) or {}
            out.append(dict(self._station_info(call), call=call, tg=tg, monitor=monitor,
                            tg_name=self.tgnames.name(tg) if tg else "", sw=e.get("sw") or ""))
        return out

    def _seen_msg(self) -> Dict[str, Any]:
        """Sekunden seit der letzten Aktivität je Buddy und Monitor-TG.

        Danach richten sich die orange LED und die Reihenfolge der Listen. Alter
        statt Uhrzeit, damit eine falsch gehende Uhr am Browser nicht stört."""
        now = self._wall()

        def age(ts: float) -> float:
            return round(max(0.0, now - ts), 1)

        buddies = {}
        for b in self.cfg.buddies:
            # nach einem Neustart zählt der gespeicherte Verlauf
            last = max([self._buddy_seen.get(b, 0.0)] + [i["ts"] for i in self.buddy_log.items(b)[:1]])
            if last:
                buddies[b] = age(last)
        tgs = {str(tg): age(i["ts"]) for tg in self.cfg.monitor_tgs
               for i in self.tg_log.items(str(tg))[:1]}
        return {"type": "last_active", "buddies": buddies, "tgs": tgs}

    def _buddy_note(self, items: List[dict], buddies: List[str]) -> None:
        """Durchgänge von Buddys mit TG und Uhrzeit merken (für das Auge in der Liste)."""
        rows = [it for it in items if isinstance(it, dict) and _is_int(it.get("tg"))
                and isinstance(it.get("call"), str) and it["call"] and _is_num(it.get("since"))]
        for it in sorted(rows, key=lambda e: e["since"]):
            for b in buddies:
                if self._buddy_entry(it["call"], [b]):
                    self.buddy_log.note(b, it["call"], it["tg"], it["since"])

    def _buddies_changed(self, old: List[str]) -> None:
        """Verlauf entfernter Buddys löschen, neue aus „Zuletzt gehört“ füllen."""
        self.buddy_log.keep(self.cfg.buddies)
        new = [b for b in self.cfg.buddies if b not in old]
        if new:
            heard = [dict(it, since=it["ts"]) for it in self.activity.lastheard()
                     if isinstance(it, dict) and _is_num(it.get("ts"))]
            self._buddy_note(heard + self.activity.active(), new)
        for b in [b for b in self._buddy_seen if b not in self.cfg.buddies]:
            del self._buddy_seen[b]
        self._buddy_live.intersection_update(self.cfg.buddies)
        self._seen_update(self.activity.active())
        self._send_all(self._seen_msg())

    def _tglist(self) -> Dict[str, Any]:
        """Alle TGs mit Namen für das Band (Scanner-Anzeige)."""
        return {"type": "tglist", "items": [[tg, n] for tg, n in self.tgnames.all()]}

    def _on_lastheard(self, items: List[dict]) -> None:
        self.stations.want(e.get("call") for e in items if isinstance(e, dict))
        self._send_all({"type": "lastheard", "items": self._named(items)})

    def _resend_lists(self) -> None:
        self._on_active(self.activity.active())
        self._on_lastheard(self.activity.lastheard())

    def _on_stations_update(self) -> None:
        self._resend_lists()
        self._broadcast_state()

    # --- Reflektor-Ereignisse ------------------------------------------
    def _on_reflector_event(self, name: str, data: Dict[str, Any]) -> None:
        if name == "audio":
            if self.txguard.active:
                return  # Halbduplex: kein Empfangston während eigener Sendung
            pcm = data.get("pcm")
            if pcm:
                cap_tg = self.reflector.current_tg
                raw = bytes(pcm)
                if self.capture is not None:
                    if cap_tg in SSTV_TGS:
                        self.capture.audio(cap_tg, self._talkers.get(cap_tg, ""), raw)
                    else:
                        self.capture.close()
                if cap_tg in SSTV_TGS:
                    self.sstv_bg.feed(raw, cap_tg, self._talkers.get(cap_tg, ""))
                if self.recordings.active:
                    self.recordings.audio(cap_tg, self._rec_heard_call(cap_tg), raw)
                self._send_all(raw)
                for listen in list(self._api_listeners):
                    try:
                        listen(raw)
                    except Exception:
                        log.exception("Audio-API konnte Empfangston nicht annehmen")
            return
        if name == "talker_start":
            tg = data.get("tg")
            self._talkers[tg] = data.get("callsign", "")
            self.stations.want([data.get("callsign")])
            self._talk_since[tg] = self._clock()
            self._history_start(tg, data.get("callsign"))
            self.scanner.on_talker_start(tg, self.reflector.current_tg)
            if _is_int(tg):
                if tg in SSTV_TGS and self.reflector.current_tg == tg:
                    self.sstv_bg.talker_start(tg, data.get("callsign", ""))
                if self.recordings.active:
                    self.recordings.audio(tg, data.get("callsign", ""), b"")
                self._sstv_auto_begin(tg)
        elif name == "talker_stop":
            tg = data.get("tg")
            self._talkers.pop(tg, None)
            self._talk_since.pop(tg, None)
            if _is_int(tg):
                self._talk_end[tg] = self._wall()
            self._history_stop(tg)
            if self.capture is not None and _is_int(tg):
                self.capture.stop(tg)
            self.scanner.on_talker_stop(tg, self.reflector.current_tg)
            if _is_int(tg):
                if tg in SSTV_TGS and self.reflector.current_tg == tg:
                    self.sstv_bg.talker_stop(tg)
                self._sstv_auto_end(tg)
                if tg in SSTV_TGS:
                    self._sstv_auto_follow()
                self._follow_maybe_return(tg)
        elif name == "state":
            if data.get("state") != CONNECTED:
                self._rx_open.clear()  # Abbruch: kein talker_stop mehr zu erwarten
            if data.get("state") in (CONNECTED, "fehler"):
                waiters, self._state_waiters = self._state_waiters, []
                for f in waiters:
                    if not f.done():
                        f.set_result(None)
        elif name == "rx_flush":
            return
        self._broadcast_state()

    def _set_link(self, on: bool) -> None:
        """Reflektor-Verbindung ein- oder ausschalten; eine laufende Sendung endet."""
        if on == self.link_enabled:
            return
        self.link_enabled = on
        if not on and self.txguard.owner is not None:
            self.txguard.stop(self.txguard.owner, "Verbindung ausgeschaltet")
        asyncio.get_running_loop().create_task(self._apply_link())
        self._broadcast_state()

    async def _apply_link(self) -> None:
        # Lock: schnelles Ein/Aus/Ein läuft der Reihe nach, am Ende gilt der letzte Wunsch
        async with self._link_lock:
            try:
                if self.link_enabled:
                    await self.reflector.start()
                    await self.sstv_bg.start()
                else:
                    await self.reflector.stop()
                    await self.sstv_bg.stop()
            except Exception:
                log.exception("Reflektor-Verbindung umschalten fehlgeschlagen")
        self._broadcast_state()

    def _scan_select(self, tg: int) -> None:
        if self.capture is not None:
            self.capture.close()
        if self.recordings.active and tg != self.recordings.tg:
            self._rec_stop("Aufnahme beendet: TG gewechselt")
        self.reflector.select_tg(tg)

    def _on_tx_stop(self, reason: str) -> None:
        self._last_own_tx = self._clock()
        self._idle_pending = True
        self._follow_keep()  # selbst gesprochen: auf der Ziel-TG bleiben
        self.reflector.end_tx()
        self.reflector.set_tx_profile("voice")
        if self._rec_play_owner is not None:
            self._rec_play_cancel()
        if reason != RELEASED:
            self.notice("Sendung beendet: %s" % reason)
        self._broadcast_state()

    # --- Befehle --------------------------------------------------------
    def _select_manual(self, tg: int) -> None:
        """TG-Wechsel von Hand: startet die Wartezeit für das automatische Umschalten neu."""
        if tg != self.reflector.current_tg:
            self._last_tg_change = self._clock()
            self._idle_pending = True
        self._select(tg)

    def _select(self, tg: int, broadcast: bool = True, follow: bool = False) -> None:
        if self._sstv_auto is not None and tg != self._sstv_auto[2]:
            self._sstv_auto_cancel(reset_decoder=True)
        if (not follow and self._follow is not None
                and tg != self._follow[2]):
            self._follow_keep()  # von Hand gewechselt: nicht zurück
        old = self.reflector.current_tg
        tx = self.txguard
        if (tx.owner is not None and tg != old
                and getattr(self.reflector, "tx_profile", "voice") == "sstv"):
            tx.stop(tx.owner, "TG gewechselt")   # SSTV nie auf einer anderen TG
        self.scanner.on_manual_select()
        if old != tg and self.capture is not None:
            self.capture.close()
        if old != tg and self.recordings.active:
            self._rec_stop("Aufnahme beendet: TG gewechselt")
        if old != tg and self._rec_play_owner is not None:
            self.txguard.stop(self._rec_play_owner, "TG gewechselt")
        if old != tg and old in SSTV_TGS and tg not in SSTV_TGS:
            self.sstv_bg.reset()
        elif old != tg and tg in SSTV_TGS:
            self.sstv_bg.reset()
        self.reflector.select_tg(tg)
        if old != tg:
            self._rx_open.pop(old, None)  # nicht mehr fest eingestellt
            if old not in self.cfg.monitor_tgs and old not in SSTV_TGS:
                self._talkers.pop(old, None)  # für diese TG kommen keine Meldungen mehr
                self._talk_since.pop(old, None)
        if broadcast:
            self._broadcast_state()

    def command(self, client_id: str, msg: Dict[str, Any]) -> Optional[str]:
        cmd = msg.get("cmd")
        if cmd == "select_tg":
            tg = msg.get("tg")
            if not _is_int(tg) or not 0 <= tg <= TG_MAX:
                return "Ungültige Talkgroup"
            self._select_manual(tg)
            return None
        if cmd == "tg_step":
            d = msg.get("dir")
            if d not in (1, -1) or isinstance(d, bool):
                return "Ungültige Richtung"
            favs = list(self.cfg.favorite_tgs)
            if not favs:
                return "Keine Favoriten-TGs eingestellt"
            cur = self.reflector.current_tg
            if cur in favs:
                tg = favs[(favs.index(cur) + d) % len(favs)]
            else:
                tg = favs[0] if d == 1 else favs[-1]
            self._select_manual(tg)
            return None
        if cmd in ("buddy_add", "buddy_remove"):
            try:
                call = C.to_buddy(msg.get("call"))
            except ValueError as exc:
                return str(exc)
            buddies = [b for b in self.cfg.buddies if b != call]
            names = dict(self.cfg.buddy_names)
            if cmd == "buddy_add":
                if len(buddies) >= C.BUDDIES_MAX:
                    return "Höchstens %d Buddys." % C.BUDDIES_MAX
                buddies.append(call)
                if call not in names and isinstance(msg.get("name"), str) and msg.get("name").strip():
                    try:
                        names[call] = C.to_buddy_name(msg.get("name"))
                    except ValueError:
                        pass
            else:
                names.pop(call, None)
            switches = [b for b in self.cfg.buddy_switch if b in buddies]
            if (buddies != self.cfg.buddies or switches != self.cfg.buddy_switch
                    or names != self.cfg.buddy_names):
                new = dataclasses.replace(self.cfg, buddies=buddies, buddy_switch=switches,
                                          buddy_names=names)
                try:
                    C.save(new, self.cfg_path)
                except OSError as exc:
                    log.error("Buddy-Liste nicht speicherbar: %s", exc)
                    return "Speichern fehlgeschlagen"
                old_buddies, self.cfg = self.cfg.buddies, new
                self._buddies_changed(old_buddies)
                self._broadcast_state()
                self._follow_consider(self.activity.active())
            return None
        if cmd == "buddy_heard":
            try:
                call = C.to_buddy(msg.get("call"))
            except ValueError as exc:
                return str(exc)
            if call not in self.cfg.buddies:
                return "Rufzeichen ist kein Buddy"
            self.stations.refresh_soon()
            age = self.stations.occ_age()
            self._send_to(client_id, {"type": "buddy_heard", "call": call,
                                      "known": self._online_known,
                                      "age_s": None if age is None else round(age),
                                      "stations": self._buddy_stations(call),
                                      "items": self._named(self.buddy_log.items(call))})
            return None
        if cmd == "buddy_name":
            try:
                call = C.to_buddy(msg.get("call"))
                name = C.to_buddy_name(msg.get("name"))
            except ValueError as exc:
                return str(exc)
            if call not in self.cfg.buddies:
                return "Rufzeichen ist kein Buddy"
            names = dict(self.cfg.buddy_names)
            if name:
                names[call] = name
            else:
                names.pop(call, None)
            if names != self.cfg.buddy_names:
                new = dataclasses.replace(self.cfg, buddy_names=names)
                try:
                    C.save(new, self.cfg_path)
                except OSError as exc:
                    log.error("Buddy-Name nicht speicherbar: %s", exc)
                    return "Speichern fehlgeschlagen"
                self.cfg = new
                self._broadcast_state()
            return None
        if cmd == "buddy_switch":
            try:
                call = C.to_buddy(msg.get("call"))
            except ValueError as exc:
                return str(exc)
            on = msg.get("on")
            if not isinstance(on, bool):
                return "Ungültige Nachricht"
            if call not in self.cfg.buddies:
                return "Rufzeichen ist kein Buddy"
            switches = [b for b in self.cfg.buddy_switch if b != call]
            if on:
                switches.append(call)
            if switches != self.cfg.buddy_switch:
                new = dataclasses.replace(self.cfg, buddy_switch=switches)
                try:
                    C.save(new, self.cfg_path)
                except OSError as exc:
                    log.error("Buddy-Stufe nicht speicherbar: %s", exc)
                    return "Speichern fehlgeschlagen"
                self.cfg = new
                self._broadcast_state()
                self._follow_consider(self.activity.active())
            return None
        if cmd == "tg_stations":
            tg = self.reflector.current_tg
            self.stations.refresh_soon()
            self._send_to(client_id, {"type": "tg_stations", "tg": tg,
                                      "known": bool(tg) and self.stations.known(tg),
                                      "items": self.tg_stations(tg),
                                      "listeners": self.tg_listeners(tg)})
            return None
        if cmd == "scan":
            self.scanner.set_enabled(bool(msg.get("enabled")))
            self._broadcast_state()
            return None
        if cmd == "scan_net":
            on = msg.get("on")
            if not isinstance(on, bool):
                return "Ungültige Nachricht"
            if on != self.cfg.scan_net:
                new = dataclasses.replace(self.cfg, scan_net=on)
                try:
                    C.save(new, self.cfg_path)
                except OSError as exc:
                    log.error("Suchlauf-Einstellung nicht speicherbar: %s", exc)
                    return "Speichern fehlgeschlagen"
                self.cfg = new
            self.scanner.set_net(on)
            self.scanner.tick(self.reflector.current_tg)
            self._broadcast_state()
            return None
        if cmd == "link":
            on = msg.get("on")
            if not isinstance(on, bool):
                return "Ungültige Nachricht"
            self._set_link(on)
            return None
        if cmd == "sstv_view":
            on = msg.get("on")
            if not isinstance(on, bool):
                return "Ungültige Nachricht"
            if on:
                self._sstv_enter(client_id)
            else:
                self._sstv_leave(client_id)
            return None
        if cmd == "sstv_tg":
            tg = msg.get("tg")
            if type(tg) is not int or tg not in SSTV_TGS:
                return TXT_SSTV_TG
            if self._sstv_auto is not None:
                self._sstv_auto_cancel(reset_decoder=True)
            self._sstv_tg = tg
            if client_id in self._sstv_clients:
                self._select(tg)
            else:
                self._broadcast_state()
            return None
        if cmd == "rec":
            on = msg.get("on")
            if not isinstance(on, bool):
                return "Ungültige Nachricht"
            return self._rec_set(on)
        if cmd == "rec_play":
            if msg.get("confirm") is not True:
                return "Senden der Aufnahme nicht bestätigt"
            return self._rec_play_start(client_id, msg.get("name"))
        if cmd == "rec_play_stop":
            if self._rec_play_owner is None:
                return None
            self.txguard.stop(self._rec_play_owner, "Wiedergabe beendet")
            return None
        if cmd == "ptt":
            if msg.get("on"):
                return self._ptt_on(client_id, sstv=msg.get("mode") == "sstv")
            self.txguard.stop(client_id)
            self._broadcast_state()
            return None
        return "Unbekannter Befehl"

    # --- SSTV-Sitzung -------------------------------------------------
    def _sstv_enter(self, client_id: str) -> None:
        if client_id in self._sstv_clients:
            self._broadcast_state()
            return
        if not self._sstv_clients:
            if self._sstv_auto is not None:
                prev, scan, auto_tg = self._sstv_auto
                self._sstv_tg = auto_tg
                self._sstv_auto_cancel(reset_decoder=False)
                self._sstv_prev = (prev, scan)
            elif self._follow is not None:
                self._sstv_prev = self._follow[:2]
                self._follow_keep()
            else:
                self._sstv_prev = (self.reflector.current_tg, self._scanning())
            self._sstv_clients.add(client_id)
            self._select(self._sstv_tg)  # hält auch den Suchlauf an
            return
        self._sstv_clients.add(client_id)
        self._broadcast_state()

    def _sstv_leave(self, client_id: str) -> None:
        if client_id not in self._sstv_clients:
            return
        self._sstv_clients.discard(client_id)
        if self._sstv_clients:
            self._broadcast_state()
            return
        if self._sstv_auto is not None:
            self._sstv_auto_cancel(reset_decoder=False)
        prev, self._sstv_prev = self._sstv_prev, None
        if prev is not None and self.reflector.current_tg in SSTV_TGS:
            tg, scan = prev
            if tg is not None and tg != self.reflector.current_tg:
                self._select(tg, broadcast=False)  # ein state erst mit Suchlauf
            if scan:
                self.scanner.set_enabled(True)
        self._broadcast_state()

    def _sstv_auto_cancel(self, reset_decoder: bool = True) -> None:
        task, self._sstv_auto_task = self._sstv_auto_task, None
        self._sstv_auto = None
        if task is not None and not task.done():
            task.cancel()
        if reset_decoder:
            self.sstv_bg.reset()

    def _idle_s(self) -> float:
        return float(self.cfg.idle_s)

    def _idle_ok(self) -> bool:
        """True, wenn die Wartezeit für SSTV, Buddys und Favoriten abgelaufen ist.

        Sie beginnt nach jeder eigenen Sendung und jedem TG-Wechsel von Hand neu."""
        if self.txguard.active:
            return False
        last = [t for t in (self._last_own_tx, self._last_tg_change) if t is not None]
        return not last or self._clock() - max(last) >= self._idle_s()

    def _sstv_auto_allowed(self) -> bool:
        """Automatischer SSTV-Empfang je nachdem, ob gerade ein Browser verbunden ist."""
        if self._subs:
            return bool(self.cfg.sstv_auto_rx)
        # Ohne Browser dekodiert nur der Linux-PC; ohne Node.js wäre der Wechsel nutzlos.
        return bool(self.cfg.sstv_auto_rx_closed) and self.sstv_bg.available

    def _sstv_auto_recheck(self) -> None:
        """Laufenden Auto-Empfang beenden, wenn der Schalter für den aktuellen Fall aus ist."""
        if self._sstv_auto is None or self._sstv_auto_allowed():
            return
        auto = self._sstv_auto
        self._sstv_auto_cancel(reset_decoder=True)
        prev, scan, _tg = auto
        if prev is not None and prev != self.reflector.current_tg:
            self._select(prev, broadcast=False)
        if scan and not self._sstv_clients:
            self.scanner.set_enabled(True)
            self.scanner.tick(self.reflector.current_tg)
        self._broadcast_state()

    def _sstv_auto_begin(self, tg: int) -> None:
        """SSTV-Bild über dieselbe Anmeldung holen.

        Nur wenn die Wartezeit abgelaufen ist. Auch in der SSTV-Ansicht
        und zwischen TG 26599 und 265990. Nach dem Durchgang zurück zur
        vorherigen TG bzw. zum Suchlauf."""
        if (tg not in SSTV_TGS or not self._sstv_auto_allowed()
                or not self._idle_ok() or self._api_streams):
            return
        if self._sstv_auto is not None:
            if self._sstv_auto[2] == tg:
                task, self._sstv_auto_task = self._sstv_auto_task, None
                if task is not None and not task.done():
                    task.cancel()
            return
        cur = self.reflector.current_tg
        if cur == tg:
            return
        # Laufendes Bild oder QSO auf der aktuellen TG nicht abbrechen
        if cur in self._talkers:
            return
        scan = False if self._sstv_clients else self._scanning()
        if self._follow is not None:
            # Schon einem Buddy oder Favoriten gefolgt: zurück zur ursprünglichen TG
            cur, scan, _tg = self._follow
            self._follow_keep()
        self._sstv_auto = (cur, scan, tg)
        self.sstv_bg.reset()
        self._select(tg)
        self.sstv_bg.talker_start(tg, self._talkers.get(tg, ""))

    def _sstv_auto_follow(self) -> None:
        """Nach einem Durchgang auf die andere SSTV-TG, falls dort noch gesendet wird."""
        if self._sstv_auto is not None:
            return
        cur = self.reflector.current_tg
        if cur in self._talkers:
            return
        for other in SSTV_TGS:
            if other != cur and other in self._talkers:
                self._sstv_auto_begin(other)
                break

    def _sstv_auto_end(self, tg: int) -> None:
        if self._sstv_auto is None or self._sstv_auto[2] != tg:
            return
        if tg in self._talkers:
            return
        task, self._sstv_auto_task = self._sstv_auto_task, None
        if task is not None and not task.done():
            task.cancel()
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self._sstv_auto_restore()
            return
        self._sstv_auto_task = loop.create_task(self._sstv_auto_restore_later())

    async def _sstv_auto_restore_later(self) -> None:
        try:
            await asyncio.sleep(SSTV_AUTO_TAIL_S)
        except asyncio.CancelledError:
            return
        self._sstv_auto_restore()

    def _sstv_auto_restore(self) -> None:
        auto, self._sstv_auto = self._sstv_auto, None
        self._sstv_auto_task = None
        if auto is None:
            return
        prev, scan, tg = auto
        if tg in self._talkers:
            self._sstv_auto = auto
            return
        self.sstv_bg.talker_stop(tg)
        if self.reflector.current_tg == tg and prev is not None and prev != tg:
            self._select(prev, broadcast=False)
        if scan and not self._sstv_clients:
            self.scanner.set_enabled(True)
            self.scanner.tick(self.reflector.current_tg)
        self._broadcast_state()
        self._sstv_auto_follow()

    def _follow_keep(self) -> None:
        """Automatischen Rückweg aufgeben und auf der aktuellen TG bleiben."""
        task, self._follow_task = self._follow_task, None
        self._follow = None
        if task is not None and not task.done():
            task.cancel()

    def _follow_may_leave(self) -> bool:
        if self.txguard.active or not self.link_enabled:
            return False
        if self._sstv_auto is not None or self._sstv_clients:
            return False
        return self._idle_ok()

    @staticmethod
    def _buddy_entry(call: str, buddies: List[str]) -> str:
        c = call.upper()
        base = c.split("-", 1)[0]
        for b in buddies:
            if b == c or ("-" not in b and b == base):
                return b
        return ""

    def _follow_pick(self, items: List[dict]) -> Optional[Tuple[int, str, str]]:
        """Ziel-TG, Rufzeichen und Art ('buddy' oder 'fav'), sonst None."""
        cur = self.reflector.current_tg
        own = (self.cfg.callsign or "").upper().split("-", 1)[0]
        buddy_hits: List[Tuple[float, int, str]] = []
        fav_hits: List[Tuple[float, int, str]] = []
        switch_tgs = set(self.cfg.favorite_switch_tgs)
        for it in items:
            if not isinstance(it, dict):
                continue
            tg, call = it.get("tg"), it.get("call")
            if not _is_int(tg) or tg == cur or tg in SSTV_TGS:
                continue
            if not isinstance(call, str) or not call:
                continue
            if call.upper().split("-", 1)[0] == own:
                continue
            ended = self._talk_end.get(tg)
            since = it.get("since") if _is_num(it.get("since")) else 0.0
            if ended is not None and since <= ended:
                continue
            if self._buddy_entry(call, self.cfg.buddy_switch):
                buddy_hits.append((since, tg, call))
            elif tg in switch_tgs:
                fav_hits.append((since, tg, call))
        pool = buddy_hits or fav_hits
        if not pool:
            return None
        pool.sort(key=lambda h: h[0])
        since, tg, call = pool[0]
        kind = "buddy" if buddy_hits else "fav"
        return tg, call, kind

    def _follow_busy(self, tg: int) -> bool:
        if tg in self._talkers:
            return True
        return self._active_on(tg) is not None

    def _follow_consider(self, items: List[dict]) -> None:
        if self._follow is not None:
            if self._follow_busy(self._follow[2]):
                return
            self._follow_maybe_return(self._follow[2])
            return
        if not self._follow_may_leave():
            return
        pick = self._follow_pick(items)
        if pick is None:
            return
        tg, call, kind = pick
        prev = self.reflector.current_tg
        scan = self._scanning()
        self._follow = (prev, scan, tg)
        self._select(tg, follow=True)
        if kind == "buddy":
            self.notice("%s spricht auf TG %d – gewechselt" % (call, tg))
        else:
            self.notice("Auf TG %d spricht %s – gewechselt" % (tg, call))

    def _follow_maybe_return(self, tg: int) -> None:
        if self._follow is None or self._follow[2] != tg:
            return
        if self._follow_busy(tg):
            return
        task, self._follow_task = self._follow_task, None
        if task is not None and not task.done():
            task.cancel()
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self._follow_restore()
            return
        self._follow_task = loop.create_task(self._follow_restore_later())

    async def _follow_restore_later(self) -> None:
        try:
            await asyncio.sleep(FOLLOW_TAIL_S)
        except asyncio.CancelledError:
            return
        self._follow_restore()

    def _follow_restore(self) -> None:
        follow, self._follow = self._follow, None
        self._follow_task = None
        if follow is None:
            return
        prev, scan, tg = follow
        if self._follow_busy(tg):
            self._follow = follow
            return
        if self.reflector.current_tg == tg and prev is not None and prev != tg:
            self._select(prev, broadcast=False, follow=True)
        if scan:
            self.scanner.set_enabled(True)
            self.scanner.tick(self.reflector.current_tg)
        self._broadcast_state()
        self._follow_consider(self.activity.active())

    def _ptt_on(self, client_id: str, sstv: bool = False) -> Optional[str]:
        if self._follow is not None:
            self._follow_keep()
        if self._sstv_auto is not None:
            auto = self._sstv_auto
            self._sstv_auto_cancel(reset_decoder=True)
            if auto is not None and self.reflector.current_tg == auto[2]:
                prev, scan, _tg = auto
                if prev is not None and prev != self.reflector.current_tg:
                    self._select(prev, broadcast=False)
                if scan:
                    self.scanner.set_enabled(True)
                    self.scanner.tick(self.reflector.current_tg)
        r = self.reflector
        if (sstv and self.txguard.owner == client_id
                and getattr(r, "tx_profile", "voice") != "sstv"):
            return "Senden nicht möglich: Sprechtaste noch gedrückt"
        if self.txguard.owner == client_id:
            return None
        if r.state != CONNECTED:
            return "Senden nicht möglich: nicht verbunden"
        if not r.opus_available:
            return "Senden nicht möglich: libopus fehlt"
        if not r.current_tg:
            return "Senden nicht möglich: keine Talkgroup gewählt"
        if sstv:
            if r.current_tg not in SSTV_TGS:
                return TXT_SSTV_TG
            talker = self._talker()
            if talker is not None:
                return TXT_SSTV_BUSY % (r.current_tg, talker["call"])
        err = self.txguard.try_start(client_id)
        if err:
            return err
        if sstv:
            self.reflector.set_tx_profile("sstv")
        self.scanner.on_own_tx()
        talker = self._talker()
        if talker is not None:
            self.notice("Achtung: Auf TG %s spricht gerade %s"
                        % (talker["tg"], talker["call"]), client_id)
        self._broadcast_state()
        return None

    def _rec_heard_call(self, tg: int) -> str:
        """Rufzeichen für den Dateinamen, auch wenn der Durchgang schon lief."""
        call = self._talkers.get(tg) or ""
        if call:
            return call
        if tg != self.reflector.current_tg:
            return ""
        info = self._talker()
        return ((info or {}).get("call") or "")

    def _rec_set(self, on: bool) -> Optional[str]:
        if on:
            if self._rec_play_owner is not None:
                return "Aufnahme nicht möglich: Wiedergabe läuft"
            tg = self.reflector.current_tg
            err = self.recordings.start(tg if isinstance(tg, int) else 0)
            if err:
                return err
            self.notice("Aufnahme läuft")
            self._broadcast_state()
            return None
        return self._rec_stop("Aufnahme gespeichert")

    def _rec_stop(self, saved_text: str) -> Optional[str]:
        if not self.recordings.active:
            return None
        path = self.recordings.stop()
        if path is None:
            self.notice("Kein Empfangston aufgenommen")
        else:
            self._rec_later(path, saved_text)
        self._broadcast_state()
        return None

    def _rec_later(self, path: Path, saved_text: str) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            done = self.recordings.compress(path)
            self.notice(saved_text + ": " + done.name)
            return
        task = loop.create_task(self._rec_finish(path, saved_text))
        self._rec_jobs.add(task)
        task.add_done_callback(self._rec_jobs.discard)

    async def _rec_finish(self, path: Path, saved_text: str) -> None:
        done = await asyncio.to_thread(self.recordings.compress, path)
        self.notice(saved_text + ": " + done.name)
        self._broadcast_state()

    def _rec_play_start(self, client_id: str, name: Any) -> Optional[str]:
        if not isinstance(name, str) or self.recordings.path_of(name) is None:
            return "Aufnahme nicht gefunden"
        if self.recordings.active:
            return "Senden nicht möglich: Aufnahme läuft"
        if self._sstv_clients or (self.reflector.current_tg in SSTV_TGS):
            return "Senden der Aufnahme nicht auf einer SSTV-TG"
        if self._rec_play_owner is not None:
            return "Es wird schon eine Aufnahme gesendet"
        err = self._ptt_on("rec:" + client_id)
        if err:
            return err
        self._rec_play_owner = "rec:" + client_id
        self._rec_play_name = name
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self.txguard.stop(self._rec_play_owner, "Wiedergabe beendet")
            return "Senden der Aufnahme nicht möglich"
        self._rec_play = loop.create_task(self._rec_play_run(name))
        self._broadcast_state()
        return None

    def _rec_play_cancel(self) -> None:
        task, self._rec_play = self._rec_play, None
        self._rec_play_owner = None
        self._rec_play_name = ""
        if task is not None and not task.done():
            task.cancel()

    async def _rec_play_run(self, name: str) -> None:
        owner = self._rec_play_owner
        pcm = self.recordings.pcm(name) or b""
        try:
            for off in range(0, len(pcm), FRAME_BYTES):
                if owner is None or self.txguard.owner != owner:
                    return
                chunk = pcm[off:off + FRAME_BYTES]
                if len(chunk) < FRAME_BYTES:
                    chunk = chunk + b"\x00" * (FRAME_BYTES - len(chunk))
                self.txguard.audio(owner)
                self.reflector.send_audio(chunk)
                await asyncio.sleep(FRAME_BYTES / (16000 * 2))
            if owner is not None and self.txguard.owner == owner:
                self.txguard.stop(owner, "Wiedergabe beendet")
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Aufnahme konnte nicht gesendet werden")
            if owner is not None and self.txguard.owner == owner:
                self.txguard.stop(owner, "Wiedergabe fehlgeschlagen")

    def mic_audio(self, client_id: str, pcm: bytes) -> None:
        if len(pcm) != FRAME_BYTES or self.txguard.owner != client_id:
            return
        self.txguard.audio(client_id)
        self.reflector.send_audio(bytes(pcm))

    # --- TCP-Audio-API --------------------------------------------------
    def api_listen(self, callback: Callable[[bytes], None]) -> None:
        if callback not in self._api_listeners:
            self._api_listeners.append(callback)

    def api_unlisten(self, callback: Callable[[bytes], None]) -> None:
        if callback in self._api_listeners:
            self._api_listeners.remove(callback)

    def api_status(self) -> Dict[str, Any]:
        tg = self.reflector.current_tg
        talker = self._talker()
        return {
            "tg": tg,
            "tg_name": self.tgnames.name(tg) if tg else "",
            "talker": (talker or {}).get("call") or "",
            "state": self.reflector.state,
            "link": self.link_enabled,
        }

    def api_set_tg(self, tg: Any) -> Optional[str]:
        if not _is_int(tg) or not 0 <= tg <= TG_MAX:
            return "Ungültige Talkgroup"
        self._select_manual(tg)
        return None

    def api_stream(self, on: bool) -> None:
        """API-Stream halten: SSTV-Automatik weicht und schaltet nicht um."""
        if on:
            self._api_streams += 1
            self._api_interrupt_sstv()
        elif self._api_streams:
            self._api_streams -= 1

    def _api_interrupt_sstv(self) -> None:
        if self._sstv_auto is None:
            return
        auto = self._sstv_auto
        self._sstv_auto_cancel(reset_decoder=True)
        if auto is not None and self.reflector.current_tg == auto[2]:
            prev, scan, _tg = auto
            if prev is not None and prev != self.reflector.current_tg:
                self._select(prev, broadcast=False)
            if scan:
                self.scanner.set_enabled(True)
                self.scanner.tick(self.reflector.current_tg)
        self._broadcast_state()

    def api_ptt(self, owner: str, on: bool) -> Optional[str]:
        if on:
            return self._ptt_on(owner)
        self.txguard.stop(owner)
        self._broadcast_state()
        return None

    def api_audio(self, owner: str, pcm: bytes) -> None:
        self.mic_audio(owner, pcm)

    def api_drop(self, owner: str) -> None:
        self.txguard.owner_gone(owner)

    # --- Konfiguration --------------------------------------------------
    def _apply_endpoints(self, cfg: C.Config) -> bool:
        """Serveradressen an die Dienste; True, wenn NetActivity neu starten muss."""
        host, _, port = cfg.live_server.rpartition(":")
        self.tgnames.url = cfg.dashboard_url.rstrip("/") + "/tgdb_list.txt"
        return self.activity.set_endpoints(host, int(port))

    async def apply_config(self, cfg: C.Config) -> None:
        old = self.cfg
        C.save(cfg, self.cfg_path)
        self.cfg = cfg
        def changed(fields: Any) -> bool:
            return any(getattr(old, f) != getattr(cfg, f) for f in fields)

        update_info = getattr(self.reflector, "update_info", None)
        if changed(_REFLECTOR_FIELDS) or (changed(_INFO_FIELDS) and update_info is None):
            self.reflector.reconfigure(cfg)
            self.reflector.set_monitor(self._refl_monitor(cfg))
        else:
            if changed(_INFO_FIELDS):
                update_info(cfg)
            if old.monitor_tgs != cfg.monitor_tgs:
                self.reflector.set_monitor(self._refl_monitor(cfg))
        if changed(_APRS_FIELDS):
            self.aprs.trigger()
        self.scanner.set_monitor(cfg.monitor_tgs)
        self.scanner.set_hold(cfg.scan_hold_s)
        self.scanner.set_net(cfg.scan_net)
        self.txguard.max_tx_s = cfg.max_tx_s
        self.recordings.set_max_files(cfg.recordings_max)
        if changed(("buddies",)):
            self._buddies_changed(old.buddies)
        if changed(_POS_FIELDS):
            self._resend_lists()
        if self._apply_endpoints(cfg):
            await self.activity.stop()
            await self.activity.start()
        self._follow_consider(self.activity.active())
        if not self._sstv_auto_allowed() and self._sstv_auto is not None:
            auto = self._sstv_auto
            self._sstv_auto_cancel(reset_decoder=True)
            prev, scan, _tg = auto
            if prev is not None and prev != self.reflector.current_tg:
                self._select(prev, broadcast=False)
            if scan and not self._sstv_clients:
                self.scanner.set_enabled(True)
                self.scanner.tick(self.reflector.current_tg)
        self._broadcast_state()

    async def test_connection(self, timeout: float = 10.0) -> Dict[str, str]:
        r = self.reflector
        if not self.link_enabled:
            return {"state": r.state, "status_text": "Verbindung ist ausgeschaltet"}
        if r.state != CONNECTED:
            fut = asyncio.get_running_loop().create_future()
            self._state_waiters.append(fut)
            r.reconfigure(self.cfg)  # sofort neu anmelden statt Wartezeit abwarten
            try:
                await asyncio.wait_for(fut, timeout)
            except asyncio.TimeoutError:
                pass
            finally:
                if fut in self._state_waiters:
                    self._state_waiters.remove(fut)
        return {"state": r.state, "status_text": r.status_text}


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def put_bounded(q: asyncio.Queue, item: Any) -> None:
    """Legt item ab; bei vollem Puffer fällt der älteste Audiorahmen weg."""
    if q.qsize() >= QUEUE_MAX:
        items = []
        while not q.empty():
            items.append(q.get_nowait())
        idx = next((i for i, x in enumerate(items)
                    if isinstance(x, (bytes, bytearray))), 0)
        del items[idx]
        for x in items:
            q.put_nowait(x)
    q.put_nowait(item)

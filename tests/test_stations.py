from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path
from typing import Any, Dict, List

import pytest

from fmnetweb import config as C
from fmnetweb.stations import DEFAULT_URLS, StationDirectory, distance_km, parse_status

SAMPLE = Path(__file__).parent / "data" / "status.sample.json"


def sample() -> Dict[str, Any]:
    return json.loads(SAMPLE.read_text(encoding="utf-8"))


class FakeFetch:
    """Liefert je URL ein Ergebnis oder wirft – nie echtes Netz."""

    def __init__(self, results: Dict[str, Any]) -> None:
        self.results = results
        self.calls: List[str] = []

    async def __call__(self, url: str) -> Any:
        self.calls.append(url)
        r = self.results.get(url)
        if isinstance(r, Exception):
            raise r
        if r is None:
            raise OSError("keine Antwort")
        return r


def test_distance_lamspringe_berlin():
    d = distance_km(51.979167, 10.041667, 52.52, 13.405)
    assert abs(d - 236) <= 3


def test_distance_zero():
    assert distance_km(50.0, 8.0, 50.0, 8.0) == pytest.approx(0.0)


def test_default_urls_are_both_status_pages():
    assert DEFAULT_URLS == ["http://1.reflector-network.eu:58091/status",
                            "http://2.reflector-network.eu:58091/status"]


async def test_refresh_parses_sample(tmp_path):
    f = FakeFetch({"u1": sample(), "u2": {"nodes": {}}})
    d = StationDirectory(["u1", "u2"], cache_path=tmp_path / "stations.json", fetch=f)
    assert d.lookup("9V1QAA-L") is None
    assert await d.refresh() is True
    assert sorted(f.calls) == ["u1", "u2"]

    # SysOp hat Vorrang vor Sysop; Location vor nodeLocation
    e = d.lookup("9V1QAA-L")
    assert e["name"] == "Max 9V1QAA"
    assert e["location"] == "Singapur"
    assert e["lat"] == pytest.approx(1.30000) and e["lon"] == pytest.approx(103.80000)
    assert e["locator"] == "OJ11AA"

    # ohne LAT/LONG: Mittelpunkt des Locators
    e = d.lookup("DB0QAA-L")
    la, lo = C.locator_to_latlon("JN59AA")
    assert e["lat"] == pytest.approx(la) and e["lon"] == pytest.approx(lo)
    assert e["name"] == "Nico-DC6QAA"

    # Node ganz ohne Infos
    assert d.lookup("AG0QAA-L") == {"name": "", "location": "", "lat": None,
                                  "lon": None, "locator": "", "sw": "SvxLink 1.8.0"}

    # Software der Station (sw + swVer)
    assert d.lookup("DA6QAA-iOS")["sw"] == "JaYTrX-iOS 0.9.0 (21)"
    assert d.lookup("9V1QAA-L")["sw"] == "SvxLink 1.7.99.80"

    # Sysop (ohne SysOp), Leerzeichen am Rand entfernt
    e = d.lookup("DA6QAA-iOS")
    assert e["name"] == "Theo" and e["location"] == "Musterhausen"

    # Komma als Dezimaltrenner
    e = d.lookup("DG8QAA-BS2")
    assert e["lat"] == pytest.approx(52.10000) and e["lon"] == pytest.approx(9.8000)

    # angehängtes Komma toleriert
    e = d.lookup("DH3QAA-L")
    assert e["lat"] == pytest.approx(51.500000) and e["lon"] == pytest.approx(7.300000)

    # 0/0 und ungültiger Locator → keine Position
    e = d.lookup("DB3QAA-DJ")
    assert e["lat"] is None and e["lon"] is None
    assert e["name"] == "DB3QAA" and e["location"] == "Mobil/Portabel"

    assert d.lookup("XX0XX") is None


async def test_lookup_case_insensitive_but_exact_first(tmp_path):
    nodes = {"DF6AX-iOS": {"SysOp": "Frank klein"},
             "DF6AX-IOS": {"SysOp": "Frank gross"},
             "DA6QAA-iOS": {"SysOp": "Theo"}}
    d = StationDirectory(["u"], cache_path=None,
                         fetch=FakeFetch({"u": {"nodes": nodes}}))
    await d.refresh()
    assert d.lookup("DF6AX-iOS")["name"] == "Frank klein"
    assert d.lookup("DF6AX-IOS")["name"] == "Frank gross"
    assert d.lookup("da6de-ios")["name"] == "Theo"
    assert d.lookup("DA6QAA-IOS")["name"] == "Theo"
    assert d.lookup("") is None


async def test_name_truncated_and_location_fallback():
    nodes = {"DL1X": {"Sysop": "433.50000 Mhz @Max,9V1QAA und noch viel mehr Text dahinter",
                      "nodeLocation": "Singapore East", "LAT": "", "LONG": "",
                      "Locator": "jo51ax"},
             "DL2X": {"SysOp": None, "Sysop": 123, "Location": "  ",
                      "nodeLocation": "Ort B", "LAT": 51.5, "LONG": 7.25},
             "DL3X": "kein Objekt"}
    d = StationDirectory(["u"], fetch=FakeFetch({"u": {"nodes": nodes}}))
    await d.refresh()
    e = d.lookup("DL1X")
    assert e["name"] == "433.50000 Mhz @Max,9V1QAA und noch viel mehr Text dahinter"[:40]
    assert len(e["name"]) == 40
    assert e["location"] == "Singapore East"
    assert e["locator"] == "jo51ax"
    la, lo = C.locator_to_latlon("JO51AX")
    assert e["lat"] == pytest.approx(la) and e["lon"] == pytest.approx(lo)
    e = d.lookup("DL2X")
    assert e["name"] == "123" and e["location"] == "Ort B"
    assert e["lat"] == 51.5 and e["lon"] == 7.25
    assert d.lookup("DL3X") is None


async def test_merges_both_urls_and_tolerates_one_failure(tmp_path):
    f = FakeFetch({"u1": {"nodes": {"DL1A": {"SysOp": "A"}, "DL2B": {}}},
                   "u2": {"nodes": {"DL2B": {"SysOp": "B", "Location": "Bort"},
                                    "DL3C": {"SysOp": "C"}}}})
    d = StationDirectory(["u1", "u2"], fetch=f)
    assert await d.refresh() is True
    assert d.lookup("DL1A")["name"] == "A"
    assert d.lookup("DL2B")["name"] == "B"      # Eintrag mit Infos gewinnt
    assert d.lookup("DL3C")["name"] == "C"
    # u2 fällt aus: u1 wird aktualisiert, Einträge von u2 bleiben erhalten
    f.results["u1"] = {"nodes": {"DL1A": {"SysOp": "A neu"}}}
    f.results["u2"] = OSError("weg")
    assert await d.refresh() is True
    assert d.lookup("DL1A")["name"] == "A neu"
    assert d.lookup("DL3C")["name"] == "C"
    assert d.lookup("DL2B")["name"] == "B"
    # u2 liefert Unbrauchbares: zählt ebenfalls als Ausfall
    f.results["u2"] = {"nodes": "kaputt"}
    assert await d.refresh() is True
    assert d.lookup("DL3C")["name"] == "C"
    # beide erfolgreich: veraltete Einträge verschwinden
    f.results["u2"] = {"nodes": {"DL3C": {"SysOp": "C"}}}
    assert await d.refresh() is True
    assert d.lookup("DL2B") is None
    assert d.lookup("DL3C")["name"] == "C"


async def test_partial_failure_keeps_cache_complete(tmp_path):
    cache = tmp_path / "stations.json"
    f = FakeFetch({"u1": {"nodes": {"DL1A": {"SysOp": "A"}}},
                   "u2": {"nodes": {"DL3C": {"SysOp": "C"}}}})
    d = StationDirectory(["u1", "u2"], cache_path=cache, fetch=f)
    assert await d.refresh() is True
    f.results["u2"] = OSError("weg")
    assert await d.refresh() is True
    cached = json.loads(cache.read_text(encoding="utf-8"))["nodes"]
    assert set(cached) == {"DL1A", "DL3C"}


async def test_parse_and_cache_write_run_off_the_event_loop(tmp_path):
    loop_thread = threading.get_ident()
    seen: List[int] = []

    def parse(raw: Any) -> Dict[str, Any]:
        seen.append(threading.get_ident())
        return parse_status(raw)

    raw = json.dumps(sample()).encode("utf-8")     # wie vom HTTP-Abruf: Bytes
    d = StationDirectory(["u1", "u2"], cache_path=tmp_path / "stations.json",
                         fetch=FakeFetch({"u1": raw, "u2": raw.decode("utf-8")}),
                         parse=parse)
    import fmnetweb.stations as S
    writes: List[int] = []
    orig = S.os.replace

    def spy_replace(a: Any, b: Any) -> None:
        writes.append(threading.get_ident())
        orig(a, b)
    S.os.replace = spy_replace
    try:
        assert await d.refresh() is True
    finally:
        S.os.replace = orig
    assert len(seen) == 2 and all(t != loop_thread for t in seen)
    assert writes and all(t != loop_thread for t in writes)
    assert d.lookup("9V1QAA-L")["name"] == "Max 9V1QAA"


async def test_failure_keeps_old_state(tmp_path):
    f = FakeFetch({"u1": sample(), "u2": sample()})
    d = StationDirectory(["u1", "u2"], cache_path=tmp_path / "stations.json", fetch=f)
    assert await d.refresh() is True
    f.results = {"u1": OSError("timeout"), "u2": ValueError("kaputtes JSON")}
    assert await d.refresh() is False
    assert d.lookup("9V1QAA-L")["name"] == "Max 9V1QAA"
    f.results = {"u1": {"kein": "nodes"}, "u2": {"nodes": []}}
    assert await d.refresh() is False
    assert d.lookup("9V1QAA-L")["name"] == "Max 9V1QAA"
    f.results = {"u1": {"nodes": {}}, "u2": {"nodes": {}}}
    assert await d.refresh() is False            # leeres Verzeichnis ersetzt nichts
    assert d.lookup("9V1QAA-L") is not None


async def test_cache_written_and_loaded(tmp_path):
    cache = tmp_path / "sub" / "stations.json"
    d = StationDirectory(["u"], cache_path=cache,
                         fetch=FakeFetch({"u": sample()}))
    await d.refresh()
    assert cache.exists()
    assert not cache.with_name(cache.name + ".tmp").exists()
    d2 = StationDirectory(["u"], cache_path=cache,
                          fetch=FakeFetch({"u": OSError("offline")}))
    assert d2.lookup("DA6QAA-iOS") is None
    await d2.start()
    try:
        assert d2.lookup("DA6QAA-iOS")["name"] == "Theo"
        assert d2.lookup("DB0QAA-L")["lat"] is not None
    finally:
        await d2.stop()


async def test_broken_cache_ignored(tmp_path):
    cache = tmp_path / "stations.json"
    cache.write_text("{kaputt", encoding="utf-8")
    d = StationDirectory(["u"], cache_path=cache, fetch=FakeFetch({}))
    await d.start()
    await d.stop()
    assert d.lookup("DL1A") is None


async def test_loop_refreshes_periodically_and_survives_errors(tmp_path):
    calls: List[str] = []
    updates: List[int] = []

    async def fetch(url: str) -> Any:
        calls.append(url)
        if len(calls) == 1:
            raise RuntimeError("unerwartet")
        return {"nodes": {"DL1A": {"SysOp": "A%d" % len(calls)}}}

    d = StationDirectory(["u"], interval_s=0.02, fetch=fetch,
                         on_update=lambda: updates.append(1))
    await d.start()
    try:
        for _ in range(200):
            if len(updates) >= 2:
                break
            await asyncio.sleep(0.01)
    finally:
        await d.stop()
    assert len(calls) >= 3
    assert len(updates) >= 2
    assert d.lookup("DL1A")["name"].startswith("A")
    n = len(calls)
    await asyncio.sleep(0.05)
    assert len(calls) == n      # nach stop() keine Abrufe mehr


async def test_network_strings_capped_to_40():
    long = "Ort " + "x" * 500
    nodes = {"DL1X": {"Sysop": "N" * 300, "Location": long, "Locator": "L" * 300}}
    d = StationDirectory(["u"], fetch=FakeFetch({"u": {"nodes": nodes}}))
    await d.refresh()
    e = d.lookup("DL1X")
    assert e["name"] == "N" * 40
    assert e["location"] == long[:40]
    assert len(e["locator"]) <= 40


async def test_cache_strings_capped_to_40(tmp_path):
    cache = tmp_path / "stations.json"
    cache.write_text(json.dumps({"ts": 1, "nodes": {"DL1X": {
        "name": "N" * 300, "location": "O" * 300, "lat": None, "lon": None,
        "locator": "L" * 300}}}), encoding="utf-8")
    d = StationDirectory(["u"], cache_path=cache, fetch=FakeFetch({}))
    d.load_cache()
    e = d.lookup("DL1X")
    assert e["name"] == "N" * 40 and e["location"] == "O" * 40
    assert len(e["locator"]) <= 40


async def test_http_fetch_size_limit(monkeypatch):
    # Lokaler Testserver (kein echtes Netz): zu große Antwort wird abgelehnt.
    from aiohttp import web
    from aiohttp.test_utils import TestServer
    from fmnetweb import stations as S

    async def big(request):
        return web.Response(body=b"x" * 3000)

    async def small(request):
        return web.Response(body=b'{"nodes": {}}')

    async def chunked(request):
        resp = web.StreamResponse()
        resp.enable_chunked_encoding()
        await resp.prepare(request)
        for i in range(5):
            await resp.write(bytes([48 + i]) * 300)
            await asyncio.sleep(0.01)
        await resp.write_eof()
        return resp

    async def chunked_big(request):
        resp = web.StreamResponse()
        resp.enable_chunked_encoding()
        await resp.prepare(request)
        for _ in range(10):
            await resp.write(b"y" * 300)
            await asyncio.sleep(0.01)
        await resp.write_eof()
        return resp

    app = web.Application()
    app.router.add_get("/chunked", chunked)
    app.router.add_get("/chunked_big", chunked_big)
    app.router.add_get("/big", big)
    app.router.add_get("/small", small)
    server = TestServer(app, host="127.0.0.1")
    await server.start_server()
    try:
        monkeypatch.setattr(S, "FETCH_MAX_BYTES", 2000)
        assert await S._http_fetch(str(server.make_url("/small"))) == b'{"nodes": {}}'
        with pytest.raises(ValueError):
            await S._http_fetch(str(server.make_url("/big")))
        body = await S._http_fetch(str(server.make_url("/chunked")))
        assert body == b"".join(bytes([48 + i]) * 300 for i in range(5))
        with pytest.raises(ValueError):
            await S._http_fetch(str(server.make_url("/chunked_big")))
    finally:
        await server.close()


# --- Stationen je TG (Auge-Knopf) -------------------------------------------

def _status(**nodes: Any) -> Dict[str, Any]:
    return {"nodes": nodes}


async def test_on_tg_lists_only_stations_on_that_tg(tmp_path):
    f = FakeFetch({"u1": _status(
        DL1A={"tg": 262, "monitoredTGs": [91]},
        DL2B={"tg": 262},
        DL3C={"tg": 91, "monitoredTGs": [262]},   # hört 262 nur mit – zählt nicht
        DL4D={"tg": 0},
        DL5E={"tg": "262"},
        DL6F={"tg": True})})
    d = StationDirectory(["u1"], cache_path=tmp_path / "s.json", fetch=f)
    await d.refresh()
    assert d.on_tg(262) == ["DL1A", "DL2B", "DL5E"]
    assert d.on_tg(91) == ["DL3C"]
    assert d.on_tg(0) == [] and d.on_tg(None) == [] and d.on_tg(True) == []


async def test_on_tg_merges_both_pages(tmp_path):
    f = FakeFetch({"u1": _status(DL1A={"tg": 0, "SysOp": "Anna", "Locator": "JO51ax"}),
                   "u2": _status(DL1A={"tg": 262})})
    d = StationDirectory(["u1", "u2"], cache_path=tmp_path / "s.json", fetch=f)
    await d.refresh()
    assert d.on_tg(262) == ["DL1A"]
    assert d.lookup("DL1A")["name"] == "Anna"


async def test_tg_not_in_lookup_or_cache(tmp_path):
    cache = tmp_path / "s.json"
    f = FakeFetch({"u1": _status(DL1A={"tg": 262, "SysOp": "Anna"})})
    d = StationDirectory(["u1"], cache_path=cache, fetch=f)
    await d.refresh()
    assert "tg" not in d.lookup("DL1A")
    assert "tg" not in json.loads(cache.read_text(encoding="utf-8"))["nodes"]["DL1A"]
    # nach Neustart aus dem Cache: keine veraltete TG-Zuordnung
    d2 = StationDirectory(["u1"], cache_path=cache, fetch=f)
    d2.load_cache()
    assert d2.lookup("DL1A")["name"] == "Anna" and d2.on_tg(262) == []


async def test_refresh_every_minute_cache_every_five(tmp_path):
    cache = tmp_path / "s.json"
    now = [1000.0]
    f = FakeFetch({"u1": _status(DL1A={"tg": 262})})
    d = StationDirectory(["u1"], cache_path=cache, fetch=f, clock=lambda: now[0])
    assert d.interval_s == 60.0
    await d.refresh()
    assert json.loads(cache.read_text(encoding="utf-8"))["ts"] == 1000.0
    f.results["u1"] = _status(DL1A={"tg": 91})
    now[0] = 1060.0
    await d.refresh()
    assert d.on_tg(91) == ["DL1A"]  # Zuordnung frisch …
    assert json.loads(cache.read_text(encoding="utf-8"))["ts"] == 1000.0  # … Cache nicht
    now[0] = 1300.0
    await d.refresh()
    assert json.loads(cache.read_text(encoding="utf-8"))["ts"] == 1300.0



def test_twin_nodes_are_read():
    # Reflektor im Twin-Betrieb (2.reflector-network.eu, 12.11.2026): eigene Nodes
    # unter nodes, die des Partners als Liste unter twin.nodes
    data = {"nodes": {"DA6QAB-HS": {"Location": "Hessen", "tg": 262}},
            "twin": {"connected": True, "nodes": [
                {"callsign": "DB0QAE", "Location": "Musterau", "SysOp": "Horst, DD7QAA",
                 "LAT": "48.10000", "LONG": "12.60000", "tg": 2628},
                {"callsign": "DL0GEHEIM", "hidden": True, "tg": 262},
                {"callsign": "DA6QAB-HS", "Location": "anders", "tg": 91},
                {"tg": 262}, "kaputt"]}}
    out = parse_status(data)
    assert sorted(out) == ["DA6QAB-HS", "DB0QAE"]
    assert out["DB0QAE"]["tg"] == 2628 and out["DB0QAE"]["name"] == "Horst, DD7QAA"
    assert out["DA6QAB-HS"]["location"] == "Hessen"   # eigene Nodes gehen vor


async def test_station_of_failed_page_not_counted_on_old_tg(tmp_path):
    a, b = DEFAULT_URLS
    first = {"nodes": {"DL1AAA": {"Location": "Ort A", "tg": 262}}}
    second = {"nodes": {"DL2BBB": {"Location": "Ort B", "tg": 262}}}
    fetch = FakeFetch({a: first, b: second})
    sd = StationDirectory(cache_path=tmp_path / "s.json", fetch=fetch)
    await sd.refresh()
    assert sd.on_tg(262) == ["DL1AAA", "DL2BBB"]
    fetch.results[a] = OSError("weg")
    await sd.refresh()
    assert sd.on_tg(262) == ["DL2BBB"]               # alter Stand zählt nicht mehr
    assert sd.lookup("DL1AAA")["location"] == "Ort A"  # Name/Ort bleiben

from __future__ import annotations

from pathlib import Path

from fmnetweb.sstv_store import SstvStore


PNG = (b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)


def test_store_save_list_delete(tmp_path: Path):
    store = SstvStore(tmp_path / "img", max_images=2)
    a = store.save(PNG, call="DL1ABC", mode="martin1", tg=26599, ts=10)
    b = store.save(PNG, call="DL2XYZ", mode="scottie1", tg=265990, ts=20)
    ids = [e["id"] for e in store.list()]
    assert ids == [b["id"], a["id"]]
    got = store.get(a["id"])
    assert got is not None and got["path"].read_bytes() == PNG
    assert store.delete(a["id"]) is True
    assert store.get(a["id"]) is None
    assert store.delete("fehlt") is False
    store.save(PNG, call="A", mode="m", ts=30)
    store.save(PNG, call="B", mode="m", ts=40)
    assert len(store.list()) == 2
    assert all(e["call"] != "DL2XYZ" for e in store.list())


def test_store_delete_before(tmp_path: Path):
    store = SstvStore(tmp_path / "img", max_images=10)
    old = store.save(PNG, call="DL1OLD", mode="martin1", ts=100)
    same = store.save(PNG, call="DL1DAY", mode="martin1", ts=200)
    new = store.save(PNG, call="DL1NEW", mode="martin1", ts=300)
    assert store.delete_before(200) == 1
    ids = [e["id"] for e in store.list()]
    assert ids == [new["id"], same["id"]]
    assert store.get(old["id"]) is None
    assert store.get(same["id"]) is not None
    assert store.delete_before(200) == 0
    assert len(store.list()) == 2

"""Kopfzeilen der Dateien unter static/drm/: Vorlage, Empfänger nur als Spezifikation."""
from __future__ import annotations

import pytest

from tests.sstv_js import STATIC

RX_FILES = ["drm-acquire.js", "drm-track.js", "drm-chanest.js", "drm-frame.js"]
ALL = ["drm-tables.js", "drm-fft.js", "drm-resample.js", "drm-crc.js", "drm-conv.js",
       "drm-interleave.js", "drm-fac.js", "drm-mlc.js", "drm-ofdm-tx.js", "drm-rs.js",
       "drm-mot-tx.js", "drm-tx.js", "drm-acquire.js", "drm-track.js", "drm-chanest.js",
       "drm-frame.js", "drm-mot-rx.js", "drm-rx.js", "drm-image.js", "drm-rx-worker.js"]


def test_drm_dir_exists():
    assert (STATIC / "drm").is_dir()


@pytest.mark.parametrize("name", ALL)
def test_vorlage_in_header(name):
    f = STATIC / "drm" / name
    if not f.exists():
        pytest.skip("Datei gibt es noch nicht")
    head = "\n".join(f.read_text(encoding="utf-8").splitlines()[:10])
    assert "Vorlage:" in head
    if name in RX_FILES:
        assert "nur als Spezifikation" in head


def test_all_files_have_vorlage():
    files = sorted((STATIC / "drm").glob("*.js"))
    assert files
    for f in files:
        head = "\n".join(f.read_text(encoding="utf-8").splitlines()[:10])
        assert "Vorlage:" in head, f.name

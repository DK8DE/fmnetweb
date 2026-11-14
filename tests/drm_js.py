"""Hilfen für die EasyPal/HamDRM-Tests: DRM-Module per Node laden (über tests/sstv_js.py)."""
from __future__ import annotations

from typing import Any

from tests.sstv_js import run_js

# Ladereihenfolge der Schlüssel aus sstv_js.MODULES. Spätere Tasks hängen ihre Module an.
DRM_MODULES = ["drm_tables", "drm_fft", "drm_resample", "drm_crc", "drm_conv", "drm_interleave", "drm_fac", "drm_mlc", "drm_ofdm_tx", "drm_rs"]


def run_drm(body: str, timeout: float = 300) -> Any:
    """Wie sstv_js.run_js, mit allen bis dahin vorhandenen DRM-Modulen geladen."""
    return run_js(body, *DRM_MODULES, timeout=timeout)

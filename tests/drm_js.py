"""Hilfen für die EasyPal/HamDRM-Tests: DRM-Module per Node laden (über tests/sstv_js.py)."""
from __future__ import annotations

from typing import Any

from tests.sstv_js import ROOT, run_js

# Ladereihenfolge der Schlüssel aus sstv_js.MODULES. Spätere Tasks hängen ihre Module an.
DRM_MODULES = ["drm_tables", "drm_fft", "drm_resample", "drm_crc", "drm_conv", "drm_interleave", "drm_fac", "drm_mlc", "drm_ofdm_tx", "drm_rs", "drm_mot_tx", "drm_tx"]


# JS-Helfer für Sendetests: txPcm(bytes, opts) -> encodeFile-Ergebnis (Standardprofil, RS2, DF6AX).
TX_HELPERS_JS = """
function txPcm(bytes, opts) {
  const o = opts || {};
  return FMNW_DRM_TX.encodeFile(Uint8Array.from(bytes), o.name || 'T.jpg',
    { profile: o.profile || FMNW_DRM_TX.PROFILE_DEFAULT, rs: o.rs === undefined ? FMNW_DRM_TX.RS_DEFAULT : o.rs,
      callsign: o.callsign || 'DF6AX' });
}
"""


def run_drm(body: str, timeout: float = 300) -> Any:
    """Wie sstv_js.run_js, mit allen bis dahin vorhandenen DRM-Modulen geladen."""
    return run_js(TX_HELPERS_JS + body, *DRM_MODULES, timeout=timeout)


def _wav_tool():
    import importlib.util
    spec = importlib.util.spec_from_file_location("drm_wav_tool", ROOT / "tools" / "drm-wav.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def write_wav(path, pcm: bytes, rate: int = 16000) -> None:
    """Mono, 16 Bit. Bei 48000 wird das 16-kHz-Signal x3 hochgetastet (QSSTV "From file")."""
    _wav_tool().write_wav(path, pcm, rate)

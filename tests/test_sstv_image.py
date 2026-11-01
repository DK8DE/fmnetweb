"""SSTV-Bildaufbereitung und Sendetakt (sstv-image.js)."""
from __future__ import annotations

from tests.sstv_js import run_js

FILL = """
function solid(w, h, c) { const d = new Uint8ClampedArray(w * h * 4);
  for (let i = 0; i < w * h; i++) d.set(c, i * 4); return d; }
function paint(src, w, x0, y0, x1, y1, c) { for (let y = y0; y < y1; y++) for (let x = x0; x < x1; x++) src.set(c, (y * w + x) * 4); }
function hasColor(d, c, tol) { for (let i = 0; i < d.length; i += 4)
  if (Math.abs(d[i] - c[0]) <= tol && Math.abs(d[i+1] - c[1]) <= tol && Math.abs(d[i+2] - c[2]) <= tol) return true; return false; }
"""


def test_fit_landscape_crops_sides():
    r = run_js(FILL + """
      const w = 640, h = 240; const d = solid(w, h, [0, 128, 0, 255]);
      paint(d, w, 0, 0, 80, h, [255, 0, 0, 255]); paint(d, w, 560, 0, 640, h, [255, 0, 0, 255]);
      const o = FMNW_SSTV_IMG.fitImage({ width: w, height: h, data: d }, 320, 240);
      out({ len: o.length, red: hasColor(o, [255, 0, 0], 60), green: hasColor(o, [0, 128, 0], 2) });
    """, "img")
    assert r == {"len": 320 * 240 * 4, "red": False, "green": True}


def test_fit_portrait_crops_top_bottom():
    r = run_js(FILL + """
      const w = 240, h = 640; const d = solid(w, h, [0, 0, 200, 255]);
      paint(d, w, 0, 0, w, 100, [255, 0, 0, 255]); paint(d, w, 0, 540, w, 640, [255, 0, 0, 255]);
      const o = FMNW_SSTV_IMG.fitImage({ width: w, height: h, data: d }, 320, 256);
      out({ len: o.length, red: hasColor(o, [255, 0, 0], 60) });
    """, "img")
    assert r == {"len": 320 * 256 * 4, "red": False}


def test_fit_alpha_on_black():
    r = run_js(FILL + """
      const o = FMNW_SSTV_IMG.fitImage({ width: 50, height: 50, data: solid(50, 50, [255, 255, 255, 0]) }, 320, 240);
      let mx = 0; for (let i = 0; i < o.length; i += 4) mx = Math.max(mx, o[i], o[i+1], o[i+2]);
      let a = 255; for (let i = 3; i < o.length; i += 4) a = Math.min(a, o[i]);
      out([mx, a]);
    """, "img")
    assert r == [0, 255]


def test_fit_upscales_tiny_image():
    r = run_js(FILL + """
      const o = FMNW_SSTV_IMG.fitImage({ width: 4, height: 3, data: solid(4, 3, [10, 20, 30, 255]) }, 320, 240);
      out([o.length, o[0], o[1], o[2], o[o.length - 4]]);
    """, "img")
    assert r == [320 * 240 * 4, 10, 20, 30, 10]


def test_pacer_no_drift():
    r = run_js("""
      let t = 1000; const p = FMNW_SSTV_IMG.pacer(() => t);
      let sent = 0; while (t < 1000 + 120000) { t += 13; const due = p.due(sent); sent = Math.max(sent, due); }
      out(p.due(sent));
    """, "img")
    assert abs(r - (6000 + 3)) <= 1


def test_pacer_catches_up_after_stall():
    r = run_js("""
      let t = 0; const p = FMNW_SSTV_IMG.pacer(() => t);
      const a = p.due(0); t += 1000; const b = p.due(a);
      out([a, b]);
    """, "img")
    assert r[0] == 3
    assert r[1] - r[0] == 50

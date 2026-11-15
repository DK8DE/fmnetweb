"""Bildformate und JPEG-2000-Decoder (drm-image.js, vendor/openjpeg)."""
from __future__ import annotations

import base64
import hashlib
import json
import re

import pytest

from tests.sstv_js import ROOT, STATIC, run_js

DATA = ROOT / "tests/data/drm"
VENDOR = STATIC / "vendor/openjpeg"

# Fixtures (WSL-venv, Pillow>=10), Bild = sstv_js.test_image(320, 240):
#   im = Image.frombytes('RGBA', (320, 240), test_image(320, 240)).convert('RGB')
#   im.save('tests/data/drm/testbild-320x240.jp2', 'JPEG2000')                 # verlustfrei, JP2-Container
#   im.save('tests/data/drm/testbild-320x240.j2k', 'JPEG2000', no_jp2=True)    # nackter Codestream
JP2 = DATA / "testbild-320x240.jp2"
J2K = DATA / "testbild-320x240.j2k"
SIG = bytes([0, 0, 0, 0x0C, 0x6A, 0x50, 0x20, 0x20, 0x0D, 0x0A, 0x87, 0x0A])


def b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def js(body: str, **kw):
    pre = "const IM = FMNW_DRM_IMG; const B = (s) => Uint8Array.from(Buffer.from(s, 'base64'));\n"
    return run_js(pre + body, "drm_image", **kw)


def test_sniff():
    magics = {
        "jpeg": bytes([0xFF, 0xD8, 0xFF, 0xE0, 0, 0x10]),
        "jp2": bytes([0, 0, 0, 0x0C, 0x6A, 0x50, 0x20, 0x20, 0x0D, 0x0A]),
        "j2k": bytes([0xFF, 0x4F, 0xFF, 0x51, 0, 0x2F]),
        "png": bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]),
        "gif": b"GIF89a....",
        "bmp": b"BM\x36\x00\x00\x00",
    }
    m = json.dumps({k: b64(v) for k, v in magics.items()})
    got = js("const m = %s; const r = {}; for (const k in m) r[k] = IM.sniff(B(m[k]));"
             "r.rand = IM.sniff(Uint8Array.from([1, 2, 3, 4, 5, 6, 7, 8, 9]));"
             "r.empty = IM.sniff(new Uint8Array(0)); r.short = IM.sniff(Uint8Array.from([0xFF, 0xD8]));"
             "out(r);" % m)
    for k in magics:
        assert got[k] == k
    assert got["rand"] is None and got["empty"] is None and got["short"] is None


def test_sniff_real_fixtures():
    got = js("out([IM.sniff(B('%s')), IM.sniff(B('%s'))]);" % (b64(JP2.read_bytes()), b64(J2K.read_bytes())))
    assert got == ["jp2", "j2k"]


def test_jp2_codestream():
    got = js("const c = IM.jp2Codestream(B('%s')); out([c.length, Array.from(c.slice(0, 4)), Array.from(c.slice(-2))]);"
             % b64(JP2.read_bytes()))
    assert got[1] == [0xFF, 0x4F, 0xFF, 0x51]
    assert got[2] == [0xFF, 0xD9]
    assert got[0] == len(J2K.read_bytes())


def _box(t: bytes, payload: bytes, kind: str = "std") -> bytes:
    n = len(payload) + 8
    if kind == "std":
        return n.to_bytes(4, "big") + t + payload
    if kind == "xl":   # XLBox: LBox = 1, 64-Bit-Länge
        return (1).to_bytes(4, "big") + t + (n + 8).to_bytes(8, "big") + payload
    return (0).to_bytes(4, "big") + t + payload   # LBox = 0: bis Dateiende


@pytest.mark.parametrize("kind", ["std", "xl", "zero"])
def test_jp2_codestream_box_forms(kind):
    cs = J2K.read_bytes()
    f = SIG + _box(b"ftyp", b"jp2 \0\0\0\0jp2 ") + _box(b"jp2h", b"x" * 40) + _box(b"jp2c", cs, kind)
    got = js("const c = IM.jp2Codestream(B('%s')); out([c.length, Array.from(c.slice(0, 4))]);" % b64(f))
    assert got == [len(cs), [0xFF, 0x4F, 0xFF, 0x51]]


def test_jp2_codestream_rejects_bad():
    full = JP2.read_bytes()
    r = js("const o = {}; const t = (k, b) => { try { IM.jp2Codestream(b); o[k] = 'ok'; } catch (e) { o[k] = 'err'; } };"
           "const full = B('%s'); t('trunc', full.subarray(0, Math.floor(full.length * 0.6)));"
           "t('nobox', B('%s')); out(o);" % (b64(full), b64(SIG)))
    assert r == {"trunc": "err", "nobox": "err"}


DECODE_JS = """
const fix = {jp2: B('%s'), j2k: B('%s')};
const exp = testImage(320, 240);
const res = {};
for (const k of ['jp2', 'j2k']) {
  const r = await IM.decodeImage(fix[k], {});
  let d = 0; for (let i = 0; i < exp.length; i++) d += Math.abs(exp[i] - r.rgba[i]);
  res[k] = { w: r.width, h: r.height, n: r.rgba.length, diff: d, fmt: r.format, alpha: r.rgba[3] };
}
out(res);
"""


def test_decode_jp2_and_j2k():
    r = js(DECODE_JS % (b64(JP2.read_bytes()), b64(J2K.read_bytes())), timeout=180)
    for k in ("jp2", "j2k"):
        assert r[k]["w"] == 320 and r[k]["h"] == 240 and r[k]["n"] == 320 * 240 * 4
        assert r[k]["diff"] == 0   # verlustfrei: mean_abs_diff == 0
        assert r[k]["fmt"] == k and r[k]["alpha"] == 255


def test_decode_j2k_with_zero_padding():
    # EasyPal mit RS: Nullen hinter dem Codestream (JP2 hat die Länge in der Box)
    r = js("const x = B('%s'); const p = new Uint8Array(x.length + 700); p.set(x);"
           "const a = await IM.decodeImage(p, {}); const exp = testImage(320, 240);"
           "let d = 0; for (let i = 0; i < exp.length; i++) d += Math.abs(exp[i] - a.rgba[i]);"
           "out([a.width, a.height, d]);" % b64(J2K.read_bytes()), timeout=180)
    assert r == [320, 240, 0]


def test_decode_broken():
    r = js("const o = {}; for (const [k, s] of [['jp2', '%s'], ['j2k', '%s']]) { const full = B(s);"
           "  try { await IM.decodeImage(full.subarray(0, Math.floor(full.length * 0.6)), {}); o[k] = 'ok'; } catch (e) { o[k] = 'err'; } }"
           "try { await IM.decodeImage(Uint8Array.from([1, 2, 3, 4, 5, 6, 7, 8]), {}); o.unk = 'ok'; } catch (e) { o.unk = 'err'; }"
           "const z = B('%s').slice(0, 60); z.fill(0, 20);"
           "try { await IM.decodeImage(z, {}); o.zero = 'ok'; } catch (e) { o.zero = 'err'; }"
           "out(o);" % (b64(JP2.read_bytes()), b64(J2K.read_bytes()), b64(JP2.read_bytes())), timeout=180)
    assert r == {"jp2": "err", "j2k": "err", "unk": "err", "zero": "err"}


def test_strip_jpeg_padding_and_decode_other():
    # JPEG mit Nullauffüllung nach dem EOI; ein inneres FF D9 (Vorschaubild) darf nicht abschneiden
    jpeg = bytes([0xFF, 0xD8, 0xFF, 0xE0, 1, 2, 0xFF, 0xD9, 3, 4, 5, 0xFF, 0xD9])
    padded = jpeg + bytes(37)
    r = js("const seen = []; const dec = async (b, fmt) => { seen.push([Array.from(b), fmt]); return { width: 2, height: 1, rgba: new Uint8ClampedArray(8) }; };"
           "const a = await IM.decodeImage(B('%s'), { decodeOther: dec });"
           "const s = IM.stripJpegPadding(B('%s'));"
           "const nofi = IM.stripJpegPadding(B('%s'));"
           "out({ seen, fmt: a.format, bytes: Array.from(a.bytes), s: Array.from(s), nofi: Array.from(nofi) });"
           % (b64(padded), b64(padded), b64(bytes([0xFF, 0xD8, 0xFF, 1, 2]))))
    assert r["seen"] == [[list(jpeg), "jpeg"]]
    assert r["fmt"] == "jpeg" and r["bytes"] == list(jpeg) and r["s"] == list(jpeg)
    assert r["nofi"] == [0xFF, 0xD8, 0xFF, 1, 2]


def test_other_formats_and_errors():
    r = js("const o = {}; const dec = async (b, fmt) => ({ width: 1, height: 1, rgba: new Uint8ClampedArray(4), got: b.length, fmt });"
           "const noeoi = Uint8Array.from([0xFF, 0xD8, 0xFF, 1, 2, 3]);"
           "const j = await IM.decodeImage(noeoi, { decodeOther: dec }); o.jpeg = [j.bytes.length, j.format];"
           "try { await IM.decodeImage(noeoi, { decodeOther: async () => { throw new Error('x'); } }); o.jpegfail = 'ok'; } catch (e) { o.jpegfail = 'err'; }"
           "const png = Uint8Array.from([0x89, 0x50, 0x4E, 0x47, 0, 0, 0, 0, 0xFF, 0xD9, 0, 0]);"
           "const p = await IM.decodeImage(png, { decodeOther: dec }); o.png = [p.bytes.length, p.format];"
           "try { await IM.decodeImage(png, { decodeOther: async () => { throw new Error('x'); } }); o.fail = 'ok'; } catch (e) { o.fail = 'err'; }"
           "try { await IM.decodeImage(png, { decodeOther: async () => ({ width: 0, height: 0, rgba: new Uint8ClampedArray(0) }) }); o.empty = 'ok'; } catch (e) { o.empty = 'err'; }"
           "out(o);")
    assert r == {"jpeg": [6, "jpeg"], "jpegfail": "err", "png": [12, "png"], "fail": "err", "empty": "err"}


def _jpeg_sof(w: int, h: int, sof: int = 0xC0) -> bytes:
    # SOI, APP0 (JFIF, 16 Byte), SOFn mit w×h, 3 Komponenten; danach EOI (kein Bild, nur der Kopf zählt)
    app0 = bytes([0xFF, 0xE0, 0, 16]) + b"JFIF\0" + bytes(9)
    sofn = bytes([0xFF, sof, 0, 17, 8, h >> 8, h & 255, w >> 8, w & 255, 3]) + bytes(9)
    return bytes([0xFF, 0xD8]) + app0 + sofn + bytes([0xFF, 0xD9])


def _png(w: int, h: int) -> bytes:
    import struct
    return bytes([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]) + struct.pack(">I", 13) + b"IHDR"         + struct.pack(">II", w, h) + bytes([8, 6, 0, 0, 0]) + bytes(4) + bytes([0xFF, 0xD9])


def _patch_siz(cs: bytes, w: int, h: int, off: int = 0) -> bytes:
    import struct
    b = bytearray(cs)
    assert b[off:off + 4] == bytes([0xFF, 0x4F, 0xFF, 0x51])
    b[off + 8:off + 16] = struct.pack(">II", w, h)
    return bytes(b)


SIZE_JS = """
const o = {}; let calls = 0;
const dec = async (b, fmt) => { calls++; return { width: 2, height: 1, rgba: new Uint8ClampedArray(8) }; };
for (const [k, s] of Object.entries(%s)) {
  try { await IM.decodeImage(B(s), { decodeOther: dec }); o[k] = 'ok'; }
  catch (e) { o[k] = e.tooBig ? ['big', e.width, e.height, e.message] : 'err ' + e.message; }
}
o.calls = calls;
out(o);
"""


def test_size_limit_before_decode():
    # Zu große Bilder werden am Kopf erkannt und gar nicht erst dekodiert (Final-Review M3)
    j2k = J2K.read_bytes()
    jp2 = JP2.read_bytes()
    off = jp2.index(bytes([0xFF, 0x4F, 0xFF, 0x51]))
    cases = {
        "jpeg_big": _jpeg_sof(6000, 4000), "jpeg_prog_big": _jpeg_sof(3000, 100, 0xC2),
        "jpeg_ok": _jpeg_sof(640, 496), "png_big": _png(2049, 10), "png_px": _png(2048, 2048),
        "png_ok": _png(2000, 2000), "j2k_big": _patch_siz(j2k, 6000, 4000),
        "jp2_big": jp2[:off] + _patch_siz(jp2[off:], 4000, 3000),
    }
    r = js(SIZE_JS % json.dumps({k: b64(v) for k, v in cases.items()}), timeout=180)
    assert r["jpeg_big"] == ["big", 6000, 4000, "EasyPal-Bild zu groß (6000×4000)"]
    assert r["jpeg_prog_big"][:3] == ["big", 3000, 100]
    assert r["png_big"][:3] == ["big", 2049, 10]
    assert r["png_px"][:3] == ["big", 2048, 2048]      # 4,2 MPixel > 4 MPixel
    assert r["j2k_big"][:3] == ["big", 6000, 4000]
    assert r["jp2_big"][:3] == ["big", 4000, 3000]
    assert r["jpeg_ok"] == "ok" and r["png_ok"] == "ok"
    assert r["calls"] == 2                             # nur die beiden zulässigen Bilder erreichen den Decoder


def test_image_size_from_fixtures():
    r = js("out([IM.imageSize(B('%s'), 'j2k'), IM.imageSize(IM.jp2Codestream(B('%s')), 'j2k'),"
           " IM.imageSize(B('%s'), 'jpeg')]);"
           % (b64(J2K.read_bytes()), b64(JP2.read_bytes()), b64(_jpeg_sof(320, 240))))
    assert r == [{"width": 320, "height": 240}] * 3


def test_openjpeg_reloaded_after_error():
    # Ein kaputtes J2K darf das OpenJPEG-Modul nicht dauerhaft unbrauchbar lassen: das nächste Bild lädt es neu
    r = js("const x = B('%s'); const bad = x.slice(); bad.fill(0xFF, 100, bad.length - 2);"
           "const p1 = IM.loadOpenJpeg(); let err = '';"
           "try { await IM.decodeImage(bad, {}); } catch (e) { err = e.message; }"
           "const p2 = IM.loadOpenJpeg();"
           "const a = await IM.decodeImage(x, {}); const exp = testImage(320, 240);"
           "let d = 0; for (let i = 0; i < exp.length; i++) d += Math.abs(exp[i] - a.rgba[i]);"
           "out({ err: err, fresh: p1 !== p2, w: a.width, d: d });" % b64(J2K.read_bytes()), timeout=180)
    assert r["err"]
    assert r["fresh"]
    assert r["w"] == 320 and r["d"] == 0


def test_vendor_license_and_source():
    lic = (VENDOR / "LICENSE").read_text(encoding="utf-8")
    assert "MIT" in lic and "BSD" in lic
    src = (VENDOR / "SOURCE.txt").read_text(encoding="utf-8")
    sums = {m.group(2): m.group(1) for m in re.finditer(r"^([0-9a-f]{64})\s+\*?(\S+)$", src, re.M)}
    assert set(sums) == {"openjpegwasm_decode.js", "openjpegwasm_decode.wasm"}
    for name, h in sums.items():
        assert hashlib.sha256((VENDOR / name).read_bytes()).hexdigest() == h
    assert "@cornerstonejs/codec-openjpeg" in src and "1.3.6" in src
    assert "https://cdn.jsdelivr.net/npm/@cornerstonejs/codec-openjpeg@1.3.6/dist/" in src
    assert {p.name for p in VENDOR.iterdir()} == {
        "openjpegwasm_decode.js", "openjpegwasm_decode.wasm", "LICENSE", "SOURCE.txt"}


async def test_wasm_served(tmp_path):
    from tests.test_web import Env
    e = Env(tmp_path)
    await e.start()
    try:
        r = await e.client.get("/static/vendor/openjpeg/openjpegwasm_decode.wasm")
        assert r.status == 200
        assert r.headers["Content-Type"].split(";")[0] == "application/wasm"
        assert len(await r.read()) == 260334
    finally:
        await e.close()

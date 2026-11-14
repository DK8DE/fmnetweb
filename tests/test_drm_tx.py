"""MOT-/Paketschicht, Sender-Fassade und WAV-Export (drm-mot-tx, drm-tx, tools/drm-wav.py)."""
from __future__ import annotations

import subprocess
import sys
import wave

import pytest

from tests.drm_js import run_drm
from tests.sstv_js import NODE, ROOT


def test_tid():
    r = run_drm("""const M = FMNW_DRM_MOTTX;
out({ ab: M.transportId('AB'), bsr: M.transportId('bsr.bin') });""")
    assert r["ab"] == 33283
    print("TID bsr.bin =", r["bsr"])   # Kontrollwert für Task 13


def test_header_size():
    r = run_drm("""const M = FMNW_DRM_MOTTX;
const h = M.motHeader(123456, 'ABCDEFGHIJKLMNOPQRSTUVWXY');
out({ len: h.length, body: ((h[0] * 1048576) + (h[1] << 12) + (h[2] << 4) + (h[3] >> 4)),
      hs: ((h[3] & 15) << 9) | (h[4] << 1) | (h[5] >> 7), ct: (h[5] >> 1) & 63,
      st: ((h[5] & 1) << 8) | h[6], h: Array.from(h),
      long: M.motHeader(1, 'x'.repeat(200)).length });""")
    assert r["len"] == 42 and r["hs"] == 42
    assert r["ct"] == 2 and r["st"] == 1
    assert r["body"] == 123456
    h = r["h"]
    assert h[7] == (2 << 6 | 5) and h[12] == (1 << 6 | 6)   # TriggerTime, Version
    assert h[14] == (3 << 6 | 12) and h[16] == 0 and bytes(h[17:]).decode() == "ABCDEFGHIJKLMNOPQRSTUVWXY"
    assert h[15] == 1 + 25                                   # Länge (Zeichensatzbyte + Name)
    assert r["long"] == 7 + 5 + 2 + 3 + 80                   # Namen höchstens 80 Zeichen


def test_segment_size():
    r = run_drm("""const M = FMNW_DRM_MOTTX, T = FMNW_DRM_TABLES, C = FMNW_DRM_CRC;
const p = FMNW_DRM_TX.PROFILE_DEFAULT, fb = T.frameBytes(p);
const body = new Uint8Array(1000); for (let i = 0; i < body.length; i++) body[i] = (i * 7) & 255;
const name = 'DF6AX_20261115-120000.jpg.rs2';
const pk = M.buildPackets(body, name, p);
const res = { fb: fb, n: pk.length, lens: [], pcrc: true, dcrc: true, cont: [], tids: [], types: [], sizes: [] };
for (const x of pk) {
  res.lens.push(x.length);
  const c = C.crc16(x.subarray(0, x.length - 2));
  if (x[x.length - 2] !== (c >> 8) || x[x.length - 1] !== (c & 255)) res.pcrc = false;
  res.cont.push(x[0] & 7);
  let len = x.length - 3, off = 1;
  if (x[0] & 8) { len = x[1]; off = 2; }
  const dg = x.subarray(off, off + len);
  const d = C.crc16(dg.subarray(0, dg.length - 2));
  if (dg[dg.length - 2] !== (d >> 8) || dg[dg.length - 1] !== (d & 255)) res.dcrc = false;
  res.tids.push(dg[5] * 256 + dg[6]);
  res.types.push(dg[0] & 15);
  res.sizes.push(((dg[7] & 31) << 8) | dg[8]);
}
res.tid = M.transportId(name);
out(res);""")
    assert r["fb"] - 14 == 116
    assert set(r["lens"]) == {r["fb"]}
    assert r["pcrc"] and r["dcrc"]
    assert set(r["tids"]) == {r["tid"]}
    assert r["cont"][:10] == [i % 8 for i in range(10)]
    assert max(r["sizes"]) == 116 and set(r["types"]) == {3, 4}


@pytest.mark.parametrize("prot,last", [(0, 246), (1, 250), (1, 298), (0, 245)])
def test_ppi_long_packets(prot, last):
    """A/2,5/64-QAM (261 bzw. 313 Byte je Rahmen): kurzes letztes Segment mit Datengruppe von 256 bis 312 Byte."""
    r = run_drm("""const M = FMNW_DRM_MOTTX, T = FMNW_DRM_TABLES, C = FMNW_DRM_CRC;
const p = { mode: 'A', so: 1, qam: 64, prot: %d, longIl: true }, fb = T.frameBytes(p), seg = fb - 14;
const body = new Uint8Array(2 * seg + %d); for (let i = 0; i < body.length; i++) body[i] = (i * 13 + 5) & 255;
const pk = M.buildPackets(body, 'DF6AX_20261115-120000.jpg.rs2', p);
const got = new Map(), res = { fb: fb, seg: seg, ok: true, ppi: [], pad: 0, n: pk.length, lastDg: 0 };
for (const x of pk) {
  const c = C.crc16(x.subarray(0, x.length - 2));
  if (x.length !== fb || x[x.length - 2] !== (c >> 8) || x[x.length - 1] !== (c & 255)) res.ok = false;
  const ppi = (x[0] >> 3) & 1; res.ppi.push(ppi);
  let dg;
  if (ppi) { if (x[1] > 255 || 2 + x[1] > x.length - 2) res.ok = false; dg = x.subarray(2, 2 + x[1]);
    for (let i = 2 + x[1]; i < x.length - 2; i++) if (x[i] !== 0) res.ok = false; }
  else dg = x.subarray(1, x.length - 2);
  const d = C.crc16(dg.subarray(0, dg.length - 2));
  if (dg[dg.length - 2] !== (d >> 8) || dg[dg.length - 1] !== (d & 255)) res.ok = false;
  if ((dg[0] & 15) !== 4) continue;
  const no = ((dg[2] & 127) << 8) | dg[3], sz = ((dg[7] & 31) << 8) | dg[8];
  if (no === 2) res.lastDg = dg.length;
  if (dg.length !== 11 + sz) res.pad++;               // Füllung innerhalb der Datengruppe
  got.set(no, dg.slice(9, 9 + sz));
}
const rb = new Uint8Array(body.length); let off = 0;
for (let i = 0; i < 3; i++) { rb.set(got.get(i), off); off += got.get(i).length; }
res.same = off === body.length && rb.every((v, i) => v === body[i]);
out(res);""" % (prot, last))
    assert r["ok"] and r["same"]
    assert r["fb"] == (261 if prot == 0 else 313)
    # Datengruppe des letzten Segments liegt im Bereich 256..312; sie wird nie mit überlaufendem Längenbyte gesendet
    assert 256 <= 11 + last <= 312
    assert r["lastDg"] == r["fb"] - 3 and r["pad"] > 0


def test_name_truncation_keeps_rs_suffix():
    r = run_drm("""const M = FMNW_DRM_MOTTX, p = FMNW_DRM_TX.PROFILE_DEFAULT;
const pk = M.buildPackets(new Uint8Array(300), 'X'.repeat(120) + '.jpg.rs2', p);
const x = pk[0], dg = (x[0] & 8) ? x.subarray(2, 2 + x[1]) : x.subarray(1, x.length - 2);
const n = dg[9 + 15] - 1, nm = String.fromCharCode(...dg.subarray(9 + 17, 9 + 17 + n));
out([n, nm.slice(-8), dg[0] & 15]);""")
    assert r[0] == 80 and r[1].endswith(".rs2") and r[2] == 3


def test_carousel_counts():
    r = run_drm("""const M = FMNW_DRM_MOTTX, N = 173, c = M.carousel(N);
const s = (e) => e.kind === 'S', f = (e) => e.kind + (e.seg === undefined ? '' : e.seg);
let i = 0, cnt = 0; while (cnt < 24) { if (s(c[i])) cnt++; i++; }
const runIn = c.slice(0, i), rest = c.slice(i);
const extra = rest.slice(rest.length - 5), pre = rest.slice(0, rest.length - 5);
let j = pre.length, k = 0; while (k < 10) { j--; if (s(pre[j])) k++; }
const outStart = j - 1;   // der Run-out beginnt mit H, dann das letzte Segment (erster S-Eintrag von hinten: 10.)
const body = pre.slice(0, outStart), marks = [];
for (let q = 0; q < body.length; q++) if (body[q].kind === 'H') marks.push([q, body[q + 1].seg, body[q + 2].seg]);
out({ total: c.length, runIn: runIn.map(f), runInS: runIn.filter(s).length, extra: extra.map(f),
      outKinds: pre.slice(outStart).map(f), marks: marks, bodyLen: body.length });""")
    n = 173
    assert r["runInS"] == 24
    assert r["runIn"][:4] == ["H", f"S{n-1}", "S0", "S1"] and len(r["runIn"]) == 25
    assert [m[1] for m in r["marks"]] == [n - 1] * 4
    assert [m[2] for m in r["marks"]] == [0, 50, 100, 150]
    assert r["bodyLen"] == n + 2 * 4
    assert r["outKinds"][:3] == ["H", f"S{n-1}", "S0"] and len(r["outKinds"]) == 2 + 9
    assert r["extra"] == ["H", f"S{n-1}", "H", f"S{n-1}", "H"]
    assert r["total"] == 25 + n + 8 + 11 + 5


# 20 000 Byte, jeweils (ohne RS, RS2) laut Ref. §2.5; die Werte passen mit 20 000 Byte (nicht 20 480).
REF = [("A", 1, 64, 50, 62), ("A", 1, 16, 69, 87), ("B", 1, 16, 89, 113), ("B", 0, 16, 102, 131), ("B", 1, 4, 147, 191)]


@pytest.mark.parametrize("mode,so,qam,t0,t2", REF)
def test_duration_reference(mode, so, qam, t0, t2):
    r = run_drm("""const X = FMNW_DRM_TX, p = { mode: '%s', so: %d, qam: %d, prot: 0, longIl: true };
out([X.estimateDuration(20000, p, 0), X.estimateDuration(20000, p, 2)]);""" % (mode, so, qam))
    assert abs(r[0] - t0) <= 1, r
    assert abs(r[1] - t2) <= 1, r


def test_duration_formula():
    """Dauer = 0,4 s · (N + 25 + 2·⌈N/50⌉ + 11 + 5), N = ⌈Body/Segment⌉; Body mit RS aus rsSafeSize."""
    r = run_drm("""const X = FMNW_DRM_TX, T = FMNW_DRM_TABLES, R = FMNW_DRM_RSC, p = X.PROFILE_DEFAULT;
const seg = T.frameBytes(p) - 14, res = [];
for (const [n, rs] of [[10000, 0], [10000, 2], [20000, 3], [30000, 0], [137, 1], [5, 0]]) {
  let body = n; if (rs) { const k = { 1: 224, 2: 192, 3: 160, 4: 128 }[rs];
    body = Math.ceil((n + R.rsSafeSize(n, rs) + 7) / k) * 255; }
  const N = Math.ceil(body / seg), frames = N + 25 + 2 * Math.ceil(N / 50) + 11 + 5;
  res.push([X.estimateDuration(n, p, rs), frames * 0.4, FMNW_DRM_MOTTX.carousel(N).length * 0.4, N]);
}
out(res);""")
    for got, want, car, n_seg in r:
        assert got == pytest.approx(car, abs=1e-9)           # immer gleich der Länge des Karussells
        if n_seg >= 24:                                       # ohne Umlauf des Run-in gilt die geschlossene Formel
            assert got == pytest.approx(want, abs=1e-9)
        else:
            assert got > want                                 # kleine Dateien: Run-in läuft mehrfach um
    assert any(x[3] < 24 for x in r) and sum(x[3] >= 24 for x in r) >= 4


def test_encode_structure():
    r = run_drm("""const bytes = new Uint8Array(10000); for (let i = 0; i < bytes.length; i++) bytes[i] = (i * 31 + 7) & 255;
const e = FMNW_DRM_TX.encodeFile(bytes, 'DF6AX_20261115-120000.jpg', { callsign: 'DF6AX' });
let peak = 0, nz = 0; for (let i = 0; i < e.pcm.length; i++) { peak = Math.max(peak, Math.abs(e.pcm[i])); if (e.pcm[i]) nz++; }
out({ len: e.pcm.length, frames: e.frames, dur: e.durationS, est: FMNW_DRM_TX.estimateDuration(10000, FMNW_DRM_TX.PROFILE_DEFAULT, 2),
      name: e.name, peak: peak, nz: nz, isI16: e.pcm instanceof Int16Array });""")
    assert r["isI16"]
    assert 0 <= r["len"] - r["frames"] * 6400 <= 64
    assert r["dur"] == pytest.approx(r["est"]) and r["dur"] == pytest.approx(r["frames"] * 0.4)
    assert r["name"].endswith(".rs2")
    assert 0.2 * 32767 < r["peak"] <= 0.3 * 32767 + 1
    assert r["nz"] > 0.9 * r["len"]


def test_encode_no_rs_name():
    r = run_drm("""const e = txPcm(new Uint8Array(300), { rs: 0, name: 'a.jpg' }); out([e.name, e.frames]);""")
    assert r[0] == "a.jpg"


def test_fit_jpeg():
    r = run_drm("""const X = FMNW_DRM_TX, p = { mode: 'A', so: 1, qam: 64, prot: 0, longIl: true };
let calls = 0;
const enc = async (q) => { calls++; return new Uint8Array(Math.round(40000 * q)); };
const a = await X.fitJpeg(enc, { profile: p, rs: 0, targetS: 60, maxS: 120 });
const nCalls = calls;
let best = 0.3; for (let q = 0.3; q <= 0.92; q += 0.001) if (X.estimateDuration(Math.round(40000 * q), p, 0) <= 60) best = q;
const b = await X.fitJpeg(enc, { profile: X.PROFILE_DEFAULT, rs: 2, targetS: 60, maxS: 20 });
const c = await X.fitJpeg(async () => new Uint8Array(100), { profile: p, rs: 0, targetS: 60, maxS: 120 });
out({ a: { q: a.quality, d: a.durationS, tl: a.tooLong, n: a.bytes.length }, best: best, nCalls: nCalls,
      b: { q: b.quality, d: b.durationS, tl: b.tooLong }, c: { q: c.quality, tl: c.tooLong } });""")
    a = r["a"]
    assert a["d"] <= 60 and not a["tl"]
    assert abs(a["q"] - r["best"]) <= 0.02
    assert r["nCalls"] <= 7
    assert r["b"]["tl"] is True and r["b"]["q"] == pytest.approx(0.30) and r["b"]["d"] > 20
    assert r["c"]["tl"] is False and r["c"]["q"] >= 0.9


def test_file_name():
    r = run_drm("""const X = FMNW_DRM_TX;
out([X.fileName('DF6AX', Date.UTC(2026, 10, 15, 12, 0, 0)), X.fileName('df6ax/p', Date.UTC(2026, 0, 2, 3, 4, 5)),
     X.fileName('', Date.UTC(2026, 0, 2, 3, 4, 5))]);""")
    assert r[0] == "DF6AX_20261115-120000.jpg"
    assert r[1] == "DF6AXP_20260102-030405.jpg"
    assert r[2].endswith("_20260102-030405.jpg")


@pytest.mark.skipif(not NODE, reason="node nicht installiert")
def test_wav_export(tmp_path):
    from PIL import Image
    jpg = tmp_path / "t.jpg"
    Image.new("RGB", (64, 48), (40, 90, 160)).save(jpg, quality=60)
    n = jpg.stat().st_size
    est = run_drm("""const X = FMNW_DRM_TX; out(X.estimateDuration(%d, X.PROFILE_DEFAULT, 2));""" % n)
    durs = {}
    for rate in (16000, 48000):
        wav = tmp_path / ("o%d.wav" % rate)
        cmd = [sys.executable, str(ROOT / "tools/drm-wav.py"), "encode", str(jpg), str(wav), "--rate", str(rate)]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        assert r.returncode == 0, r.stderr
        with wave.open(str(wav)) as w:
            assert w.getnchannels() == 1 and w.getsampwidth() == 2 and w.getframerate() == rate
            durs[rate] = w.getnframes() / rate
    # RS2 füllt nach dem JPEG auf; die Länge folgt der Schätzung für die Datei (bis auf die Umtastverzögerung)
    assert durs[16000] == pytest.approx(est, abs=64 / 16000 + 1e-6)
    assert durs[48000] == pytest.approx(durs[16000], abs=1e-6)
    assert wave.open(str(tmp_path / "o48000.wav")).getnframes() == 3 * wave.open(str(tmp_path / "o16000.wav")).getnframes()


def test_wav_tool_cannot_send():
    src = (ROOT / "tools/drm-wav.py").read_text(encoding="utf-8")
    for bad in ("socket", "requests", "urllib", "aiohttp", "http.client", "paramiko", "websocket"):
        assert bad not in src

"""HamDRM-Loopback über die Empfänger-Fassade (drm-rx.js): drm-tx.js -> Kanal -> DrmRx -> Ereignisse.

„ok“ heißt genau ein 'file', bytegleich mit dem Gesendeten. Mit RS ist das Gesendete die Datei samt der Nullfüllung
nach dem JPEG-Ende, die der Sender nach rsSafeSize anhängt (INTEROP RS-SIZE); die Füllung wird mitgeprüft.
Längere Messreihen (3 Seeds je Kanal und Profil, Iterationen) stehen in tools/drm-loopback-measure.py,
Ergebnisse in docs/superpowers/specs/2026-11-15-easypal-messung.md.
"""
from __future__ import annotations

import functools
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

from tests import drm_js
from tests.drm_js import PROFILE_DEFAULT, files_of, payload, run_drm, rx_all, tx_pcm
from tests.sstv_js import ROOT

RATE = 16000
N_STD = 10000              # Standarddatei: zufällige 10 kB mit JPEG-Kopf


def _prof(mode, so, qam, long_il=True, prot=0):
    return {"mode": mode, "so": so, "qam": qam, "prot": prot, "longIl": long_il}


@functools.lru_cache(maxsize=None)
def sent_body(n: int, seed: int, rs: int) -> bytes:
    """Was der Sender als Datei überträgt: die Nutzdatei, mit RS dazu die Nullfüllung nach rsSafeSize."""
    pad = 0 if not rs else run_drm("out(FMNW_DRM_RSC.rsSafeSize(%d, %d));" % (n, rs))
    return payload(n, seed) + bytes(pad)


@functools.lru_cache(maxsize=None)
def std_tx(rs: int = 2, seed: int = 1, long_il: bool = True, name: str = "T.jpg") -> bytes:
    prof = dict(PROFILE_DEFAULT, longIl=long_il)
    return tx_pcm(payload(N_STD, seed), prof, rs, name)


def check_ok(res: dict, n: int = N_STD, seed: int = 1, rs: int = 2) -> dict:
    fl = files_of(res)
    assert len(fl) == 1, [e["type"] for e in res["evs"] if e["type"] != "segment"]
    assert fl[0]["bytes"] == sent_body(n, seed, rs)
    assert fl[0]["bytes"][:n] == payload(n, seed)
    return fl[0]


def seg_quote(res: dict) -> float:
    """Höchster gemeldeter Anteil got/total einer TID (bis zur Lieferung; danach zählen Segmente als Duplikat)."""
    q = 0.0
    for e in res["evs"]:
        if e["type"] == "segment" and e["total"]:
            q = max(q, e["got"] / e["total"])
        if e["type"] == "file" and not e["rs"]:
            q = 1.0
    return q


def kinds(res: dict, *types) -> list:
    return [e for e in res["evs"] if e["type"] in types]


def report(label: str, res: dict) -> None:
    print("%s: %d file, Segmentquote %.3f, lost %d, Akq. %d, facfail %d, %.1f s Audio, CPU %.0f ms (%.1f ms/s)" % (
        label, len(kinds(res, "file")), seg_quote(res), len(kinds(res, "lost")), res["diag"]["acquisitions"],
        res["diag"]["facfail"], res["seconds"], res["cpuMs"], res["cpuMs"] / max(res["seconds"], 1e-9)))


# --- Ideal: alle Modi/Spektren und QAM, ohne RS und mit RS2 (je Lauf TX + RX in einem Node-Prozess) ---

IDEAL_JS = r"""
const P = %s, RS = %d, data = Buffer.from(%s, 'hex');
const e = txPcm(data, { profile: P, rs: RS, name: 'M.jpg' });
const want = Buffer.concat([data, Buffer.alloc(RS ? FMNW_DRM_RSC.rsSafeSize(data.length, RS) : 0)]).toString('hex');
const res = rxAll(e.pcm), fl = res.evs.filter((x) => x.type === 'file');
out({ files: fl.length, ok: fl.length === 1 && fl[0].hex === want, name: fl[0] ? fl[0].name : null,
      profile: fl[0] ? fl[0].profile : null, lost: res.evs.filter((x) => x.type === 'lost').length,
      acq: res.diag.acquisitions, seconds: res.seconds, cpuMs: res.cpuMs });
"""


@pytest.mark.parametrize("mode,so", [("A", 0), ("A", 1), ("B", 0), ("B", 1), ("E", 0), ("E", 1)])
def test_ideal_matrix(mode, so):
    data = payload(3000, 5)
    jobs = [(_prof(mode, so, q), rs) for q in (4, 16, 64) for rs in (0, 2)]

    def one(job):
        p, rs = job
        return run_drm(IDEAL_JS % (json.dumps(p), rs, json.dumps(data.hex())), timeout=600)

    with ThreadPoolExecutor(max_workers=6) as ex:
        res = list(ex.map(one, jobs))
    for (p, rs), r in zip(jobs, res):
        print("%s%d/%d RS%d: files %d ok %s lost %d Akq. %d, %.0f s, %.1f ms/s" % (
            mode, so, p["qam"], rs, r["files"], r["ok"], r["lost"], r["acq"], r["seconds"], r["cpuMs"] / r["seconds"]))
    for (p, rs), r in zip(jobs, res):
        assert r["ok"], (p, rs, r)
        assert r["name"] == "M.jpg" and r["profile"] == p
        assert r["lost"] == 0


def test_interleaver_short():
    r = rx_all(std_tx(long_il=False))
    report("kurzer Interleaver", r)
    f = check_ok(r)
    assert f["profile"] == dict(PROFILE_DEFAULT, longIl=False)


def test_awgn():
    r = rx_all(drm_js.awgn(std_tx(), 15.0, seed=3))
    report("AWGN 15 dB", r)
    check_ok(r)


def test_opus_sstv():
    r = rx_all(drm_js.opus(std_tx(), "sstv"))
    report("Opus sstv", r)
    f = check_ok(r)
    assert f["name"] == "T.jpg" and f["ext"] == "jpg" and f["rs"] == 2 and f["callsign"] == "DF6AX"
    assert f["profile"] == PROFILE_DEFAULT
    syncs = kinds(r, "sync")
    assert len(syncs) == 1 and syncs[0]["profile"] == PROFILE_DEFAULT and syncs[0]["snrDb"] > 10
    assert r["activeSeen"] and not r["activeAfterEnd"]
    # 'fac' bei Änderung, sonst höchstens alle 1,2 s (Uhr = Samples, 20-ms-Raster)
    facs = kinds(r, "fac")
    assert facs and facs[-1]["callsign"] == "DF6AX"
    for a, b in zip(facs, facs[1:]):
        if a["profile"] == b["profile"] and a["callsign"] == b["callsign"]:
            assert b["at"] - a["at"] >= 1.2 * RATE - 320
    assert len(facs) <= r["seconds"] / 1.2 + 3


def test_opus_voice():
    """Nur Messung: Opus VOIP 20 kbit/s bricht 16-QAM (Task 12: FER 33 %). Segmentquote wird ausgegeben."""
    r = rx_all(drm_js.opus(std_tx(), "voice"))
    report("Opus voice B/2,5/16", r)
    fl = files_of(r)
    if len(fl) != 1 or fl[0]["bytes"] != sent_body(N_STD, 1, 2):
        pytest.xfail("nur Messung: Sprachprofil, Segmentquote %.3f" % seg_quote(r))
    check_ok(r)


def test_loss_2pct_plc():
    r = rx_all(drm_js.opus(std_tx(), "sstv", loss=0.02, seed=4))
    report("Opus sstv 2 % PLC", r)
    check_ok(r)


@pytest.mark.parametrize("ppm", [500, -500])
def test_ppm(ppm):
    r = rx_all(drm_js.ppm(std_tx(), ppm))
    report("%+d ppm" % ppm, r)
    check_ok(r)


def test_gap_mid():
    pcm = std_tx()
    r = rx_all(drm_js.gap(pcm, len(pcm) / 2 / RATE * 0.5, 2.0))
    report("Pause 2 s bei 50 %", r)
    check_ok(r)
    seq = [e["type"] for e in r["evs"] if e["type"] in ("sync", "lost")]
    assert seq == ["sync", "lost", "sync"], seq


def test_join_30pct():
    r2 = rx_all(drm_js.join(std_tx(rs=2), 0.3))
    report("Einstieg nach 30 % RS2", r2)
    check_ok(r2)
    r0 = rx_all(drm_js.join(std_tx(rs=0), 0.3))
    report("Einstieg nach 30 % ohne RS", r0)
    assert not kinds(r0, "file")
    inc = kinds(r0, "incomplete")
    assert len(inc) == 1 and inc[0]["total"] and 0 < inc[0]["got"] < inc[0]["total"], inc
    assert inc[0]["name"] == "T.jpg"


@pytest.mark.parametrize("pause", [1.0, 0.0])
def test_two_files_back_to_back(pause):
    """Review Focus 1: zwei Sendungen (zweite TID) in einem Durchgang ohne end() dazwischen."""
    a = tx_pcm(payload(N_STD, 11), PROFILE_DEFAULT, 2, "A.jpg")
    b = tx_pcm(payload(N_STD, 12), PROFILE_DEFAULT, 2, "B.jpg")
    r = rx_all(a + bytes(2 * int(pause * RATE)) + b)
    report("zwei Dateien, Pause %.0f s" % pause, r)
    fl = files_of(r)
    assert [f["name"] for f in fl] == ["A.jpg", "B.jpg"]
    assert fl[0]["bytes"] == sent_body(N_STD, 11, 2) and fl[1]["bytes"] == sent_body(N_STD, 12, 2)
    assert fl[0]["tid"] != fl[1]["tid"]
    assert not kinds(r, "incomplete")


def _seq(res):
    out = []
    for e in res["evs"]:
        if e["type"] == "segment":
            out.append(("segment", e["tid"], e["name"], e["got"], e["total"], e["rs"]))
        elif e["type"] == "file":
            out.append(("file", e["tid"], e["name"], e["hex"]))
    return out


@pytest.mark.parametrize("channel", ["ideal", "gap"])
def test_chunk_sizes(channel):
    """Review Focus 4: Zufallsbrocken 1 … 160 000 Samples (log-gleichverteilt, Seed fest) gegen 320er-Blöcke."""
    pcm = std_tx()
    if channel == "gap":
        pcm = drm_js.gap(pcm, len(pcm) / 2 / RATE * 0.5, 2.0)
    ref = rx_all(pcm)
    rnd = rx_all(pcm, chunk=160000, seed=7)
    print("%s: %d Brocken statt %d" % (channel, rnd["chunks"], ref["chunks"]))
    report("320er-Blöcke " + channel, ref)
    report("Zufallsbrocken " + channel, rnd)
    assert rnd["chunks"] > 20
    assert kinds(ref, "file")
    assert _seq(rnd) == _seq(ref)
    assert [e["type"] for e in kinds(rnd, "sync", "lost")] == [e["type"] for e in kinds(ref, "sync", "lost")]


def test_realtime_budget():
    """60 s Standardprofil: Node-Rechenzeit des Empfangs ≤ 15 s (Anti-Ziel „Browser hängt“). Dazu Suche (Rauschen)."""
    pcm = std_tx()[:2 * 60 * RATE]
    r = rx_all(pcm)
    noise = run_drm("const pcm = noise(60, -30, 9); out(rxAll(pcm));")
    print("Empfang 60 s Standardprofil: CPU %.0f ms (%.1f ms/s); Suche 60 s Rauschen: CPU %.0f ms (%.1f ms/s)" % (
        r["cpuMs"], r["cpuMs"] / 60, noise["cpuMs"], noise["cpuMs"] / 60))
    assert kinds(r, "sync")
    assert not kinds(noise, "sync")
    assert r["cpuMs"] <= 15000
    assert noise["cpuMs"] <= 15000


def test_reset_drops_partial():
    """reset() (TG-Wechsel) bei 50 %: Die zweite Hälfte allein ergibt kein 'file' (ohne RS fehlen Segmente)."""
    pcm = std_tx(rs=0)
    ref = rx_all(pcm)
    assert len(kinds(ref, "file")) == 1                      # Gegenprobe ohne reset
    r = rx_all(pcm, resetAt=len(pcm) // 4)
    report("reset bei 50 %", r)
    assert not kinds(r, "file")
    reset_at = next(e["at"] for e in r["evs"] if e["type"] == "reset")
    assert [e for e in r["evs"] if e["type"] == "segment" and e["at"] > reset_at]
    inc = kinds(r, "incomplete")
    assert len(inc) == 1 and inc[0]["got"] < inc[0]["total"]


def _marks(res):
    return [(e["type"], e.get("name")) for e in res["evs"] if e["type"] in ("incomplete", "end", "file")]


def test_incomplete_only_current_pass():
    """'incomplete' nur für einen Teilbestand des laufenden Durchgangs (seit dem letzten end()), nicht erneut nach einem
    Rausch-Durchgang und nicht nach einem gelieferten Bild einer anderen TID (Review-Fix I1)."""
    p = drm_js.join(tx_pcm(payload(N_STD, 31), PROFILE_DEFAULT, 0, "P.jpg"), 0.3)
    q = tx_pcm(payload(3000, 32), PROFILE_DEFAULT, 2, "Q.jpg")
    noise = drm_js.run_drm_bytes("outBytes(noise(8, -30, 5));")
    # P (Teilbestand), end, 8 s Rauschen, end, Q (vollständig), end am Schluss
    r = rx_all(p + noise + q, endsAt=[len(p) // 2, (len(p) + len(noise)) // 2])
    print(_marks(r))
    assert _marks(r) == [("incomplete", "P.jpg"), ("end", None), ("end", None), ("file", "Q.jpg")]
    inc = kinds(r, "incomplete")[0]
    assert 0 < inc["got"] < inc["total"]
    # P und Q im selben Durchgang (ohne end dazwischen): nach dem gelieferten Q kein 'incomplete' für P
    r2 = rx_all(p + q)
    print(_marks(r2))
    assert _marks(r2) == [("file", "Q.jpg")]


def test_reset_inside_on_event():
    """reset() aus onEvent heraus (mitten in push): aufgeschoben bis zur nächsten 320er-Grenze, danach keine
    Ereignisse aus dem alten Zustand, und der Empfang läuft weiter (zweite Sendung wird geliefert)."""
    a = tx_pcm(payload(3000, 41), PROFILE_DEFAULT, 2, "A.jpg")
    b = tx_pcm(payload(3000, 42), PROFILE_DEFAULT, 2, "B.jpg")
    import os
    import tempfile
    fd, path = tempfile.mkstemp(suffix=".pcm")
    with os.fdopen(fd, "wb") as f:
        f.write(a + bytes(2 * RATE) + b)
    try:
        r = run_drm("""const buf = require('fs').readFileSync(%s), pcm = new Int16Array(buf.buffer, buf.byteOffset, buf.length >> 1);
let pos = 0, didReset = false, resetAt = -1;
const evs = [];
const rx = new FMNW_DRM_RX.DrmRx({ now: () => pos / 16, onEvent: (e) => {
  evs.push({ type: e.type, name: e.name || null, at: pos });
  if (e.type === 'file' && !didReset) { didReset = true; resetAt = pos; rx.reset(); } } });
for (let i = 0; i < pcm.length; i += 4000) { const c = pcm.subarray(i, i + 4000); pos += c.length; rx.push(c); }
rx.end();
out({ evs: evs, resetAt: resetAt });""" % json.dumps(path))
    finally:
        os.unlink(path)
    evs = r["evs"]
    files = [e["name"] for e in evs if e["type"] == "file"]
    assert files[0] == "A.jpg" and "B.jpg" in files[1:]
    # Nach dem Aufruf im selben Brocken (bis pos = resetAt) kommt nichts mehr aus dem alten Zustand
    i = next(k for k, e in enumerate(evs) if e["type"] == "file")
    assert all(e["at"] > r["resetAt"] for e in evs[i + 1:])
    assert not [e for e in evs if e["type"] == "incomplete"]


def test_end_flushes_last_frame():
    """end() (talker_stop) direkt am Sendeende: Nachlauf und flush liefern auch das letzte Paket (Task-12-Review).
    Langer Interleaver: dekodierbar sind die Datenrahmen 0 … frames − 5 (der Sender leert seinen Interleaver nicht)."""
    pcm = std_tx()
    frames = round(len(pcm) / 2 / RATE / 0.4)
    with_end = rx_all(pcm)
    without = rx_all(pcm, end=False)
    print("Rahmen %d: Pakete mit end() %d, ohne %d" % (frames, with_end["diag"]["packets"], without["diag"]["packets"]))
    assert with_end["diag"]["packets"] == frames - 4
    assert without["diag"]["packets"] < frames - 4


def test_fac_watchdog():
    """OFDM mit gültigen Piloten, aber zufälligem FAC (CRC immer falsch): Einrasten ohne 'sync'; der FAC-Wächter
    sucht nach FAC_MISS Rahmen neu, ohne 'lost' zu melden (es war nie synchron)."""
    r = run_drm("const pcm = ofdmPcm('B', 1, null, undefined, 50, 3);"   # 20 s
                "const res = rxAll(pcm); res.facMiss = FMNW_DRM_RX.FAC_MISS; out(res);")
    print("Akquisitionen %d, facfail %d" % (r["diag"]["acquisitions"], r["diag"]["facfail"]))
    assert not kinds(r, "sync", "fac", "lost", "file")
    assert r["diag"]["acquisitions"] >= 3
    assert r["diag"]["facfail"] >= 3 * r["facMiss"]
    assert not r["activeSeen"]


def test_wav_roundtrip(tmp_path):
    data = payload(3000, 21)
    inp = tmp_path / "Bild.jpg"
    inp.write_bytes(data)
    wav, out = tmp_path / "Bild.wav", tmp_path / "aus"
    tool = str(ROOT / "tools" / "drm-wav.py")
    subprocess.run([sys.executable, tool, "encode", str(inp), str(wav)], check=True, timeout=600)
    r = subprocess.run([sys.executable, tool, "decode", str(wav), "--out", str(out)], check=True, timeout=600,
                       capture_output=True)
    print(r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace"))
    got = sorted(p.name for p in out.iterdir())
    assert got == ["Bild.jpg"]
    assert (out / "Bild.jpg").read_bytes() == sent_body(3000, 21, 2)


# --- Messung: Bitfehler vor RS und Segmentquote je QAM über Opus sstv bei 0/2/5 % Verlust ---

# Referenz der Sendung (Pakete je Rahmen, Segment je Paket) und Auswertung der empfangenen Pakete (vor der Paket-CRC):
# Bitfehler je Paket gegen das nächstgelegene gesendete Paket (Hamming), Segmentquote = verschiedene Body-Segmente mit
# mindestens einem fehlerfreien Paket / Segmentzahl.
MEASURE_JS = r"""
function txRef(data, profile, rs, name) {
  const MT = FMNW_DRM_MOTTX, R = FMNW_DRM_RSC;
  let body = data, nm = name;
  if (rs) { const p = new Uint8Array(data.length + R.rsSafeSize(data.length, rs)); p.set(data);
            body = R.rsEncodeFile(p, rs, 'jpg'); nm = name + '.rs' + rs; }
  const packets = MT.buildPackets(body, nm, profile), fb = FMNW_DRM_TABLES.frameBytes(profile);
  const nSeg = MT.segmentCount(body.length, fb), car = MT.carousel(nSeg);
  return { packets: packets, seg: car.map((c) => (c.kind === 'S' ? c.seg : -1)), nSeg: nSeg };
}
const POP = new Uint8Array(256); for (let i = 1; i < 256; i++) POP[i] = (i & 1) + POP[i >> 1];
function evalPackets(ref, got) {
  let bits = 0, errs = 0, bad = 0;
  const segs = new Set();
  for (const g of got) {
    let best = Infinity, bk = -1;
    for (let k = 0; k < ref.packets.length; k++) {
      const p = ref.packets[k]; let d = 0;
      for (let i = 0; i < p.length && d < best; i++) d += POP[p[i] ^ g[i]];
      if (d < best) { best = d; bk = k; }
    }
    bits += 8 * g.length; errs += best;
    if (best) bad++; else if (ref.seg[bk] >= 0) segs.add(ref.seg[bk]);
  }
  return { packets: got.length, ber: bits ? errs / bits : 0, per: got.length ? bad / got.length : 0,
           segQuote: segs.size / ref.nSeg };
}
"""


def measure_run(pcm: bytes, data: bytes, profile: dict, rs: int, name: str = "T.jpg", iterations: int = 2) -> dict:
    import os
    import tempfile
    fd, path = tempfile.mkstemp(suffix=".pcm")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(pcm)
        return run_drm(MEASURE_JS + """
const b = require('fs').readFileSync(%s), pcm = new Int16Array(b.buffer, b.byteOffset, b.length >> 1);
const data = Buffer.from(%s, 'hex'), P = %s, RS = %d, ref = txRef(data, P, RS, %s), got = [];
const res = rxAll(pcm, { iterations: %d, onPacket: (e) => got.push(e.bytes) });
const m = evalPackets(ref, got), fl = res.evs.filter((x) => x.type === 'file');
const want = Buffer.concat([data, Buffer.alloc(RS ? FMNW_DRM_RSC.rsSafeSize(data.length, RS) : 0)]).toString('hex');
m.files = fl.length; m.ok = fl.length === 1 && fl[0].hex === want;   // ok: bytegleich mit dem Gesendeten
m.lost = res.diag.lost; m.acq = res.diag.acquisitions; m.facfail = res.diag.facfail;
m.cpuMs = res.cpuMs; m.seconds = res.seconds;
out(m);""" % (json.dumps(path), json.dumps(data.hex()), json.dumps(profile), rs, json.dumps(name), iterations),
            timeout=900)
    finally:
        os.unlink(path)


def test_measure_curves():
    """Nur Messung (Seed 1): Bitfehler vor RS und Segmentquote je QAM (High) über Opus sstv bei 0/2/5 % Verlust."""
    data = payload(N_STD, 1)
    jobs = [(q, loss) for q in (4, 16, 64) for loss in (0.0, 0.02, 0.05)]
    tx = {q: tx_pcm(data, _prof("B", 1, q), 2) for q in (4, 16, 64)}

    def one(job):
        q, loss = job
        return measure_run(drm_js.opus(tx[q], "sstv", loss=loss, seed=1), data, _prof("B", 1, q), 2)

    with ThreadPoolExecutor(max_workers=5) as ex:
        res = list(ex.map(one, jobs))
    lines = ["| QAM | Verlust | Pakete | BER vor RS | Paketfehler | Segmentquote | Datei bytegleich | lost |",
             "|---|---|---|---|---|---|---|---|"]
    for (q, loss), m in zip(jobs, res):
        lines.append("| %d | %.0f %% | %d | %.2e | %.1f %% | %.1f %% | %d | %d |" % (
            q, 100 * loss, m["packets"], m["ber"], 100 * m["per"], 100 * m["segQuote"], int(m["ok"]), m["lost"]))
    print("\n" + "\n".join(lines))
    assert all(m["packets"] > 0 for m in res)

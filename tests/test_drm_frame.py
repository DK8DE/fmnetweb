"""DRM-Rahmenschicht (drm-frame.js): Rahmen- und Superrahmenlage, FAC, Zell-Entschachtelung, MSC-Dekodierung."""
from __future__ import annotations

import json
import os
import tempfile

import pytest

from tests import drm_js
from tests.drm_js import run_drm, run_drm_bytes

LEAD = 0.5                 # Sekunden Stille vor der Aussendung

# Sendekette ohne OFDM: zufällige Paketbytes je Rahmen -> mlcEncode -> CellInterleaver, FAC aus encodeFac.
# segs: [{profile, frames}], ein neues Profil beginnt mit einem neuen Zellinterleaver (wie eine neue Sendung).
# Die FAC-Kennung läuft über alle Segmente weiter (Rahmen t trägt Identity t mod 3).
FRAME_JS = r"""
function ftx(segs, seed, callsign) {
  const T = FMNW_DRM_TABLES, L = FMNW_DRM_MLC, IL = FMNW_DRM_IL, F = FMNW_DRM_FAC, r = rng(seed || 3);
  const out = { packets: [], frames: [] };
  let t = 0;
  for (const sg of segs) {
    const p = sg.profile, map = T.buildCellMap(p.mode, p.so), cfg = L.mscConfig(p), il = new IL.CellInterleaver(cfg.nMux, p.longIl);
    const fac = [0, 1, 2].map((i) => F.facToCells(F.encodeFac({ frameId: i, so: p.so, longIl: p.longIl, qam: p.qam,
      prot: p.prot, callsign: callsign === undefined ? 'DF6AX' : callsign })));
    for (let f = 0; f < sg.frames; f++, t++) {
      const b = new Uint8Array(cfg.bytes);
      for (let i = 0; i < b.length; i++) b[i] = (r() * 256) | 0;
      out.packets.push(b);
      out.frames.push({ map: map, msc: il.push(L.mlcEncode(b, cfg)), fac: Float32Array.from(fac[t % 3]) });
    }
  }
  return out;
}
// Ein Rahmen als EqSymbol-Folge (csi 1), wie sie der Kanalschätzer liefert
function eqSyms(fr, frame) {
  const map = fr.map, nCar = map.nCar, g = Float32Array.from(map.pilot), res = [];
  for (let j = 0; j < map.nMsc; j++) { g[2 * map.msc[j]] = fr.msc[2 * j]; g[2 * map.msc[j] + 1] = fr.msc[2 * j + 1]; }
  for (let j = 0; j < map.fac.length; j++) { g[2 * map.fac[j]] = fr.fac[2 * j]; g[2 * map.fac[j] + 1] = fr.fac[2 * j + 1]; }
  for (let s = 0; s < map.nSym; s++)
    res.push({ frame: frame, sym: s, cells: g.slice(2 * s * nCar, 2 * (s + 1) * nCar), csi: new Float32Array(nCar).fill(1),
               snrDb: 30, bad: false });
  return res;
}
const hex = (b) => Buffer.from(b.buffer, b.byteOffset, b.byteLength).toString('hex');
// Ereignisse kompakt; Pakete gegen die gesendeten (Rahmen frame + off) geprüft
function summarize(evs, tx, off, nFramesIn) {
  return evs.map((e) => {
    if (e.type === 'packet') {
      const want = tx.packets[e.frame + off];
      return { type: 'packet', frame: e.frame, at: e.at, ok: !!want && hex(want) === hex(e.bytes), len: e.bytes.length,
               erased: e.erased };
    }
    if (e.type === 'fac') return { type: 'fac', frame: e.frame, at: e.at, id: e.info.frameId, sfPos: e.sfPos, callsign: e.callsign,
                                   profile: e.profile, applied: e.applied, snrDb: e.snrDb };
    return { type: e.type, frame: e.frame, at: e.at, sfPos: e.sfPos };
  });
}
// Rahmen [from, to) der Sendung an einen FrameDecoder; at = Zahl der bis dahin vollständig übergebenen Rahmen
function feed(fd, tx, from, to, frameBase, hook) {
  const evs = [];
  for (let t = from; t < to; t++) {
    const syms = eqSyms(tx.frames[t], t - from + frameBase);
    if (hook) hook(t, syms);
    for (const s of syms) for (const e of fd.push(s)) { e.at = t - from + 1; evs.push(e); }
  }
  return evs;
}
"""

# Empfangskette mit Neuakquisition nach lost: Acquirer -> SymbolDemod -> ChannelEstimator -> FrameDecoder.
# Sendung: zufällige Pakete je Rahmen über ftx und OfdmTx/PcmOut (wie encodeFile). Pakete werden über ihren Inhalt
# den gesendeten Rahmen zugeordnet (Zufallsbytes, eindeutig). CPU je Stufe in ms.
CHAIN_JS = r"""
function ftxPcm(profile, frames, seed) {
  const tx = ftx([{ profile: profile, frames: frames }], seed), O = FMNW_DRM_OFDM_TX;
  const ot = new O.OfdmTx(profile.mode, profile.so), pc = new O.PcmOut(), parts = [];
  ot.reset(); pc.reset();
  for (const f of tx.frames) parts.push(pc.push(ot.frame(f.msc, f.fac)));
  parts.push(pc.flush());
  return concat(...parts);
}
function rxChain(c, o) {
  const T = FMNW_DRM_TABLES, blk = 2 * (o.block || 480), cpu = { acq: 0, track: 0, ce: 0, frame: 0 };
  const evs = [];
  let A = new FMNW_DRM_ACQ.Acquirer(), sd = null, ce = null, fd = null, seg = 0, nSyms = 0;
  const now = () => performance.now();
  const toFd = (eqs) => {
    for (const e of eqs) {
      const t1 = now(), r = fd.push(e); cpu.frame += now() - t1;
      for (const ev of r) { ev.seg = seg; evs.push(ev); }
    }
  };
  const toCe = (syms) => {
    nSyms += syms.length;
    for (const s of syms) { const t1 = now(), e = ce.push(s); cpu.ce += now() - t1; if (e) toFd([e]); }
  };
  function feedChunk(ch) {
    if (!sd) {
      let t1 = now();
      const r = A.push(ch);
      cpu.acq += now() - t1;
      if (!r) return;
      const map = T.buildCellMap(r.mode, r.so, Object.assign({}, T.TX_VARIANT, { eJump: r.eJump }));
      sd = new FMNW_DRM_TRACK.SymbolDemod(r, map); ce = new FMNW_DRM_CHANEST.ChannelEstimator(map);
      if (!fd || fd.mode !== r.mode) fd = new FMNW_DRM_FRAME.FrameDecoder({ mode: r.mode, iterations: o.iterations });
      else fd.reset();
      seg++;
      t1 = now(); const syms = sd.push(A.since(r.t0)); cpu.track += now() - t1;
      toCe(syms);
    } else {
      const t1 = now(), syms = sd.push(ch); cpu.track += now() - t1;
      toCe(syms);
    }
    if (sd.lost) {
      const t1 = now(), fl = ce.flush(); cpu.ce += now() - t1;
      toFd(fl);
      fd.reset();
      const rest = sd.rest();
      sd = null; ce = null; A = new FMNW_DRM_ACQ.Acquirer();
      feedChunk(rest);
    }
  }
  for (let i = 0; i < c.length; i += blk) feedChunk(c.subarray(i, i + blk));
  if (ce) toFd(ce.flush());
  return { evs: evs, cpu: cpu, segs: seg };
}
// Auswertung: richtige, falsche und fehlende Pakete gegen die dekodierbaren Rahmen 0 … frames − D
function chainEval(tx, res, D) {
  const idx = new Map();
  tx.packets.forEach((p, k) => idx.set(hex(p), k));
  const got = new Set();
  let wrong = 0, dup = 0, packets = 0, facs = 0, facfails = 0, calls = 0;
  for (const e of res.evs) {
    if (e.type === 'fac') { facs++; if (e.callsign === 'DF6AX') calls++; }
    if (e.type === 'facfail') facfails++;
    if (e.type !== 'packet') continue;
    packets++;
    const k = idx.get(hex(e.bytes));
    if (k === undefined) wrong++;
    else if (got.has(k)) dup++;
    else got.add(k);
  }
  const want = tx.packets.length - D + 1;
  return { want: want, correct: got.size, wrong: wrong, dup: dup, packets: packets, facs: facs, facfails: facfails, calls: calls,
           first: got.size ? Math.min(...got) : null, last: got.size ? Math.max(...got) : null, cpu: res.cpu, segs: res.segs };
}
"""

PROFILES = {
    "B1_16": {"mode": "B", "so": 1, "qam": 16, "prot": 0, "longIl": True},
    "A1_64": {"mode": "A", "so": 1, "qam": 64, "prot": 0, "longIl": True},
    "E0_4": {"mode": "E", "so": 0, "qam": 4, "prot": 0, "longIl": True},
}


def _prof(mode, so, qam, long_il=True, prot=0):
    return {"mode": mode, "so": so, "qam": qam, "prot": prot, "longIl": long_il}


def cells_run(body: str) -> dict:
    return run_drm(FRAME_JS + body)


@pytest.mark.parametrize("prof", [
    _prof("A", 0, 16), _prof("A", 1, 16), _prof("B", 0, 16), _prof("B", 1, 16), _prof("E", 0, 16), _prof("E", 1, 16),
    _prof("B", 1, 4), _prof("B", 1, 64), _prof("B", 1, 16, long_il=False), _prof("A", 1, 64, long_il=False, prot=1),
], ids=lambda p: "%s%d_%d_%s_p%d" % (p["mode"], p["so"], p["qam"], "lang" if p["longIl"] else "kurz", p["prot"]))
def test_packets_match(prof):
    n = 12
    r = cells_run("""const P = %s, tx = ftx([{ profile: P, frames: %d }], 11);
const fd = new FMNW_DRM_FRAME.FrameDecoder({ mode: P.mode });
out(summarize(feed(fd, tx, 0, %d, 0), tx, 0));""" % (json.dumps(prof), n, n))
    D = 5 if prof["longIl"] else 1
    pk = [e for e in r if e["type"] == "packet"]
    facs = [e for e in r if e["type"] == "fac"]
    assert len(facs) == n and not [e for e in r if e["type"] == "facfail"]
    assert facs[0]["profile"] == prof
    assert pk[0]["at"] == D and pk[0]["frame"] == 0
    assert [e["frame"] for e in pk] == list(range(n - D + 1))
    assert all(e["ok"] and e["erased"] == 0 for e in pk), pk
    assert all(e["applied"] for e in facs)


FAIL_SEEDS = [101, 102, 103, 104, 105, 106]


@pytest.mark.parametrize("prof", [
    _prof("B", 1, 16), _prof("B", 1, 16, prot=1), _prof("B", 1, 64), _prof("B", 1, 4), _prof("B", 1, 16, long_il=False),
], ids=lambda p: "%s%d_%d_%s_p%d" % (p["mode"], p["so"], p["qam"], "lang" if p["longIl"] else "kurz", p["prot"]))
def test_fac_fail_discards(prof):
    """Ein verfälschtes FAC (Rahmen 7): genau ein facfail; Pakete mit erased == 0 stimmen, nur Pakete mit erased > 0
    dürfen falsch sein (höchstens D je FAC-Fehler), danach wieder alles richtig. Kurz: das betroffene Paket fehlt."""
    n, bad = 16, 7
    r = cells_run("""const P = %s, res = [];
for (const seed of %s) {
  const tx = ftx([{ profile: P, frames: %d }], seed), r = rng(seed + 1000);
  for (let i = 0; i < tx.frames[%d].fac.length; i++) tx.frames[%d].fac[i] = (r() < 0.5 ? -1 : 1) * Math.SQRT1_2;
  res.push(summarize(feed(new FMNW_DRM_FRAME.FrameDecoder({ mode: P.mode }), tx, 0, %d, 0), tx, 0));
}
out(res);""" % (json.dumps(prof), json.dumps(FAIL_SEEDS), n, bad, bad, n))
    D = 5 if prof["longIl"] else 1
    wrong_total = 0
    for seed, evs in zip(FAIL_SEEDS, r):
        ff = [e for e in evs if e["type"] == "facfail"]
        assert [e["frame"] for e in ff] == [bad] and ff[0]["sfPos"] == bad % 3, seed
        pk = [e for e in evs if e["type"] == "packet"]
        assert all(e["ok"] for e in pk if e["erased"] == 0), seed                  # (a), damit auch (b)
        hit = [e for e in pk if e["erased"] > 0]
        assert len(hit) <= D and all(e["erased"] == 1 for e in hit), seed           # (d)
        assert all(bad - D + 1 <= e["frame"] <= bad for e in hit), seed             # nur Fenster mit Rahmen 7
        assert all(e["ok"] and e["erased"] == 0 for e in pk if e["frame"] > bad), seed   # (c)
        frames = [e["frame"] for e in pk]
        assert frames == sorted(frames) and frames[-1] == n - D and len(frames) >= n - D, seed
        if D == 1:
            assert bad not in frames and not hit, seed
        wrong_total += sum(1 for e in pk if not e["ok"])
    print("FACFAIL %s: falsche Pakete (alle mit erased > 0) über %d Seeds: %d" % (prof, len(FAIL_SEEDS), wrong_total))


def test_profile_change():
    n1, n2 = 12, 14
    p1, p2 = _prof("B", 1, 16), _prof("B", 1, 64)
    r = cells_run("""const tx = ftx([{ profile: %s, frames: %d }, { profile: %s, frames: %d }], 13);
const fd = new FMNW_DRM_FRAME.FrameDecoder({ mode: 'B' });
out(summarize(feed(fd, tx, 0, %d, 0), tx, 0));""" % (json.dumps(p1), n1, json.dumps(p2), n2, n1 + n2))
    pk = [e for e in r if e["type"] == "packet"]
    assert all(e["ok"] for e in pk), pk
    before = [e["frame"] for e in pk if e["frame"] < n1]
    after = [e["frame"] for e in pk if e["frame"] >= n1]
    assert before[:n1 - 4] == list(range(n1 - 4)) and len(before) <= n1 - 3   # Daten-Rahmen 8 kann noch durchkommen
    assert after == list(range(n1, n1 + n2 - 4))
    facs = [e for e in r if e["type"] == "fac"]
    assert facs[-1]["profile"]["qam"] == 64 and facs[0]["profile"]["qam"] == 16
    # applied: der erste 64-QAM-Rahmen ist ein unbestätigter Wechsel, ab dem zweiten gilt das neue Profil
    assert [e["applied"] for e in facs] == [True] * n1 + [False] + [True] * (n2 - 1)
    # Der unbestätigte Rahmen zählt im alten Entschachteler als gelöscht: Datenrahmen 8 höchstens mit erased 1
    assert all(e["erased"] == 0 for e in pk if e["frame"] != n1 - 4)


def test_callsign_event():
    prof = _prof("B", 1, 16)
    r = cells_run("""const P = %s, tx = ftx([{ profile: P, frames: 12 }], 14, 'df6ax');
const a = summarize(feed(new FMNW_DRM_FRAME.FrameDecoder({ mode: 'B' }), tx, 0, 12, 0), tx, 0);
const b = summarize(feed(new FMNW_DRM_FRAME.FrameDecoder({ mode: 'B' }), tx, 1, 12, 0), tx, 1);
out({ a: a, b: b });""" % json.dumps(prof))
    facs = [e for e in r["a"] if e["type"] == "fac"]
    assert [e["callsign"] for e in facs[:2]] == [None, None]
    assert facs[2]["id"] == 2 and all(e["callsign"] == "DF6AX" for e in facs[2:])
    assert [e["sfPos"] for e in facs] == [k % 3 for k in range(12)]
    # Einstieg mitten im Superrahmen (Identity 1 zuerst): Lage sofort aus der Identity, Rufzeichen nach 3 FAC bis Identity 2
    fb = [e for e in r["b"] if e["type"] == "fac"]
    assert [e["sfPos"] for e in fb] == [(k + 1) % 3 for k in range(11)]
    first = next(i for i, e in enumerate(fb) if e["callsign"])
    assert first == 4 and fb[first]["id"] == 2


def test_reset_gap_and_join():
    """Definierter Zustand: reset() mitten im Rahmen, Lücke in der Symbolfolge, Einstieg mitten im Rahmen."""
    prof = _prof("B", 1, 16)
    r = cells_run("""const P = %s, tx = ftx([{ profile: P, frames: 20 }], 15), tx2 = ftx([{ profile: P, frames: 12 }], 16);
const fd = new FMNW_DRM_FRAME.FrameDecoder({ mode: 'B' });
// 1) 7 Rahmen, dann ein halber, reset, dann eine andere Sendung ab Rahmen 0 (neue Rahmenzählung wie nach lost)
const e1 = summarize(feed(fd, tx, 0, 7, 0), tx, 0);
const half = eqSyms(tx.frames[7], 7).slice(0, 7);
let leak = 0; for (const s of half) leak += fd.push(s).length;
fd.reset();
const e2 = summarize(feed(fd, tx2, 0, 12, 0), tx2, 0);
// 2) Lücke: Symbol 4 von Rahmen 9 fehlt -> Teilrahmen verworfen, Entschachteler neu
const fd2 = new FMNW_DRM_FRAME.FrameDecoder({ mode: 'B' });
const e3 = summarize(feed(fd2, tx, 0, 20, 0, (t, syms) => { if (t === 9) syms.splice(4, 1); }), tx, 0);
// 3) Einstieg mitten im Rahmen 2 (Symbol 6): erster vollständiger Rahmen ist 3
const fd3 = new FMNW_DRM_FRAME.FrameDecoder({ mode: 'B' });
const e4 = summarize(feed(fd3, tx, 2, 14, 2, (t, syms) => { if (t === 2) syms.splice(0, 6); }), tx, 0);
out({ e1: e1, leak: leak, e2: e2, e3: e3, e4: e4 });""" % json.dumps(prof))
    assert r["leak"] == 0
    p2 = [e for e in r["e2"] if e["type"] == "packet"]
    assert [e["frame"] for e in p2] == list(range(8)) and all(e["ok"] for e in p2)
    f2 = [e for e in r["e2"] if e["type"] == "fac"]
    assert [e["callsign"] for e in f2[:2]] == [None, None]          # Rufzeichen-Folge zurückgesetzt
    p3 = [e for e in r["e3"] if e["type"] == "packet"]
    assert all(e["ok"] for e in p3), p3
    assert [e["frame"] for e in p3] == list(range(0, 5)) + list(range(10, 16))
    assert not [e for e in r["e3"] if e["type"] == "facfail"]
    p4 = [e for e in r["e4"] if e["type"] == "packet"]
    assert all(e["ok"] for e in p4), p4
    assert [e["frame"] for e in p4] == list(range(3, 10))


def test_iterations_option():
    prof = _prof("B", 1, 64)
    r = cells_run("""const P = %s, tx = ftx([{ profile: P, frames: 7 }], 17);
out([1, 2, 4].map((it) => summarize(feed(new FMNW_DRM_FRAME.FrameDecoder({ mode: 'B', iterations: it }), tx, 0, 7, 0), tx, 0)
  .filter((e) => e.type === 'packet').every((e) => e.ok)));""" % json.dumps(prof))
    assert r == [True, True, True]


def _chain(pcm: bytes, prof: dict, frames: int, seed: int, iterations: int = 2) -> dict:
    fd_, path = tempfile.mkstemp(suffix=".pcm")
    with os.fdopen(fd_, "wb") as f:
        f.write(pcm)
    try:
        return run_drm(FRAME_JS + CHAIN_JS + """const b = require('fs').readFileSync(%s);
const P = %s, tx = ftx([{ profile: P, frames: %d }], %d);
const res = rxChain(toCplx(new Int16Array(b.buffer, b.byteOffset, b.length >> 1)), { iterations: %d });
const r = chainEval(tx, res, P.longIl ? 5 : 1); r.audioS = b.length / 2 / 16000; out(r);"""
                       % (json.dumps(path), json.dumps(prof), frames, seed, iterations), timeout=900)
    finally:
        os.unlink(path)


def chain_tx(prof: dict, frames: int, seed: int) -> bytes:
    """Sendung mit LEAD s Stille davor und 1 s danach (der Empfänger läuft nach dem Sendeende weiter)."""
    return run_drm_bytes("%s%s outBytes(concat(new Int16Array(%d), ftxPcm(%s, %d, %d), new Int16Array(16000)));"
                         % (FRAME_JS, CHAIN_JS, round(LEAD * 16000), json.dumps(prof), frames, seed))


def report(tag: str, r: dict) -> None:
    c = r["cpu"]
    tot = sum(c.values())
    print("FRAME %s: erster %s letzter %s richtig %d/%d falsch %d doppelt %d FAC %d facfail %d Rufzeichen %d Akq %d CPU %.1f ms/s "
          "(acq %.1f track %.1f ce %.1f frame %.1f)"
          % (tag, r["first"], r["last"], r["correct"], r["want"], r["wrong"], r["dup"], r["facs"], r["facfails"], r["calls"], r["segs"],
             tot / r["audioS"], c["acq"] / r["audioS"], c["track"] / r["audioS"], c["ce"] / r["audioS"],
             c["frame"] / r["audioS"]))


def test_end_to_end_ideal():
    prof = PROFILES["B1_16"]
    n = 40
    r = _chain(chain_tx(prof, n, 21), prof, n, 21)
    report("ideal B1/16", r)
    assert r["segs"] == 1 and r["wrong"] == 0 and r["dup"] == 0
    assert r["first"] <= 1 and r["correct"] == r["want"] - r["first"]   # ab dem ersten Rahmen nach dem Einrasten alle
    assert r["facfails"] == 0 and r["calls"] > 0


@pytest.mark.parametrize("key", ["A1_64", "E0_4"])
def test_end_to_end_profiles(key):
    prof = PROFILES[key]
    n = 30
    r = _chain(chain_tx(prof, n, 22), prof, n, 22)
    report("ideal " + key, r)
    assert r["wrong"] == 0 and r["first"] <= 2 and r["correct"] == r["want"] - r["first"]


def test_end_to_end_opus_sstv():
    prof = PROFILES["B1_16"]
    n = 40
    r = _chain(drm_js.opus(chain_tx(prof, n, 23), "sstv"), prof, n, 23)
    report("opus sstv B1/16", r)
    assert r["wrong"] == 0 and r["first"] <= 2 and r["correct"] == r["want"] - r["first"]


def test_end_to_end_gap_realigns():
    """Pause 1 s mitten in der Sendung: lost, neue Akquisition, Rahmenschicht im definierten Zustand, danach wieder Pakete."""
    prof = PROFILES["B1_16"]
    n = 50
    r = _chain(drm_js.gap(chain_tx(prof, n, 24), LEAD + 8.0, 1.0), prof, n, 24)
    report("Lücke 1 s B1/16", r)
    assert r["segs"] >= 2 and r["dup"] == 0
    assert r["correct"] >= r["want"] - 15

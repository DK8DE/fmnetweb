"""MOT-Empfang (drm-mot-rx.js): Segmente je TID, Vervollständigung mit und ohne RS, echte TX-Kette (buildPackets)."""
from __future__ import annotations

import pytest

from tests.drm_js import run_drm

# Gemeinsame JS-Helfer: Pakete aus der echten Sendekette, Fake-Uhr, Einspeisen mit Ereignisliste.
H = r"""
const MR = FMNW_DRM_MOT_RX, MT = FMNW_DRM_MOTTX, RSC = FMNW_DRM_RSC, T = FMNW_DRM_TABLES;
const PB = FMNW_DRM_TX.PROFILE_DEFAULT, PA64 = { mode: 'A', so: 1, qam: 64, prot: 0, longIl: true };
function data(n, seed) { const r = rng(seed), b = new Uint8Array(n); for (let i = 0; i < n; i++) b[i] = (r() * 256) | 0; return b; }
// Wie drm-tx.encodeFile: Datei -> (RS-kodierter) Body und MOT-Name
function send(file, name, profile, rs) {
  if (!rs) return MT.buildPackets(file, name, profile || PB);
  const ext = (/\.([A-Za-z0-9]{1,3})$/.exec(name) || [, ''])[1];
  return MT.buildPackets(RSC.rsEncodeFile(file, rs, ext), name + '.rs' + rs, profile || PB);
}
function mkAsm() { const clk = { t: 1e6 }; const a = new MR.MotAssembler({ now: () => clk.t }); a.clk = clk; return a; }
// Pakete einspeisen, je Paket 400 ms; Ereignisse sammeln
function feed(a, pk, ev, info) { const out = ev || []; for (const p of pk) { a.clk.t += 400;
  for (const e of a.pushPacket(p, info)) out.push(e); } return out; }
const files = (ev) => ev.filter((e) => e.type === 'file');
const same = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);
// Body-Segment-Nummer und Typ eines Pakets (für gezielte Verluste)
function dgOf(p) { return (p[0] & 8) ? p.subarray(2, 2 + p[1]) : p.subarray(1, p.length - 2); }
function segOf(p) { const d = dgOf(p); return (d[0] & 15) === 4 ? (((d[2] & 127) << 8) | d[3]) : -1; }
function isLast(p) { const d = dgOf(p); return (d[0] & 15) === 4 && (d[2] & 128) !== 0; }
// TID umschreiben (beide CRCs neu)
function retid(p, tid) { const q = Uint8Array.from(p), off = (q[0] & 8) ? 2 : 1, len = (q[0] & 8) ? q[1] : q.length - 3;
  const d = q.subarray(off, off + len); d[5] = tid >> 8; d[6] = tid & 255;
  let c = FMNW_DRM_CRC.crc16(d.subarray(0, len - 2)); d[len - 2] = c >> 8; d[len - 1] = c & 255;
  c = FMNW_DRM_CRC.crc16(q.subarray(0, q.length - 2)); q[q.length - 2] = c >> 8; q[q.length - 1] = c & 255; return q; }
// Anteil frac der verschiedenen Body-Segmente (ohne das letzte) vollständig entfernen, alle Kopien
function dropSegs(pk, frac, seed) { let n = 0; for (const p of pk) n = Math.max(n, segOf(p) + 1);
  const idx = []; for (let i = 0; i < n - 1; i++) idx.push(i); const r = rng(seed);
  for (let i = idx.length - 1; i > 0; i--) { const j = Math.floor(r() * (i + 1)); [idx[i], idx[j]] = [idx[j], idx[i]]; }
  const gone = new Set(idx.slice(0, Math.round(frac * (n - 1))));
  return { pk: pk.filter((p) => !gone.has(segOf(p))), n: n, lost: gone.size }; }
"""


def js(body: str, timeout: float = 300):
    return run_drm(H + body, timeout=timeout)


def test_in_order():
    r = js(r"""
const f = data(6000, 1), pk = send(f, 'DF6AX_20261115-120000.jpg', PB, 0), a = mkAsm();
const ev = feed(a, pk, [], { callsign: 'DF6AX' }), fl = files(ev), seg = ev.filter((e) => e.type === 'segment');
let mono = true; for (let i = 1; i < seg.length; i++) {
  if (seg[i].got < seg[i - 1].got) mono = false;
  if (seg[i - 1].total !== null && (seg[i].total === null || seg[i].total < seg[i - 1].total)) mono = false; }
out({ n: fl.length, same: fl.length === 1 && same(fl[0].bytes, f), name: fl[0] && fl[0].name, ext: fl[0] && fl[0].ext,
      rs: fl[0] && fl[0].rs, cs: fl[0] && fl[0].callsign, mono: mono, segs: seg.length,
      lastSeg: seg[seg.length - 1], other: ev.filter((e) => e.type === 'ignored').length, inc: a.incomplete() });""")
    assert r["n"] == 1 and r["same"]
    assert r["name"] == "DF6AX_20261115-120000.jpg" and r["ext"] == "jpg" and r["rs"] == 0
    assert r["cs"] == "DF6AX"
    assert r["mono"] and r["segs"] > 10
    assert r["lastSeg"]["got"] == r["lastSeg"]["total"] == 52
    assert r["other"] == 0 and r["inc"] is None   # Karussell-Wiederholungen nach dem Bild: nichts doppelt


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_shuffled_with_repeats(seed):
    r = js(r"""
const f = data(4000, %d), pk = send(f, 'X_1.jpg', PB, 0), r = rng(%d), a = mkAsm();
const all = pk.concat(pk.filter(() => r() < 0.5));
for (let i = all.length - 1; i > 0; i--) { const j = Math.floor(r() * (i + 1)); [all[i], all[j]] = [all[j], all[i]]; }
const fl = files(feed(a, all));
out({ n: fl.length, same: fl.length === 1 && same(fl[0].bytes, f) });""" % (seed, seed + 10))
    assert r["n"] == 1 and r["same"]


def test_header_required():
    r = js(r"""
const f = data(3000, 4), pk = send(f, 'X_2.jpg', PB, 0).filter((p) => segOf(p) >= 0), a = mkAsm();
const ev = feed(a, pk), inc = a.incomplete();
out({ n: files(ev).length, inc: inc });""")
    assert r["n"] == 0
    assert r["inc"]["name"] is None and r["inc"]["got"] == r["inc"]["total"] == 26


def test_no_rs_one_missing():
    r = js(r"""
const f = data(6000, 5), pk = send(f, 'X_3.jpg', PB, 0).filter((p) => segOf(p) !== 30), a = mkAsm();
const ev = feed(a, pk);
out({ n: files(ev).length, inc: a.incomplete() });""")
    assert r["n"] == 0
    assert r["inc"]["got"] == 51 and r["inc"]["total"] == 52 and r["inc"]["name"] == "X_3.jpg"


# Gemessen: RS2 verkraftet etwa 20 % Segmentverlust (Controller-Hinweis Task 7), daher 0/2/5/20 % statt 25 %.
@pytest.mark.parametrize("frac", [0.0, 0.02, 0.05, 0.20])
@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_rs2_segment_loss(frac, seed):
    r = js(r"""
const f = data(20000, %d), d = dropSegs(send(f, 'DF6AX_20261115-120000.jpg', PB, 2), %r, %d), a = mkAsm();
const tries = []; const orig = RSC.rsDecodeFile;
RSC.rsDecodeFile = function (body, lvl, o) { const tot = Math.ceil(body.length / o.segSize);
  tries.push((tot - o.missing.length) / tot); return orig.apply(this, arguments); };
const ev = feed(a, d.pk); RSC.rsDecodeFile = orig;
const fl = files(ev);
out({ n: fl.length, same: fl.length === 1 && same(fl[0].bytes, f), name: fl[0] && fl[0].name, ext: fl[0] && fl[0].ext,
      rs: fl[0] && fl[0].rs, lost: d.lost, segs: d.n, first: tries.length ? Math.min(...tries) : null,
      tries: tries.length });""" % (seed, frac, seed))
    assert r["n"] == 1 and r["same"], r
    assert r["name"] == "DF6AX_20261115-120000.jpg" and r["ext"] == "jpg" and r["rs"] == 2
    assert r["first"] >= 0.63


def test_rs2_first_try_not_before_63pct():
    """Segmente in Reihenfolge, Header und letztes Segment zuerst: kein rsDecodeFile-Aufruf unter 63 %."""
    r = js(r"""
const f = data(8000, 9), pk = send(f, 'X_4.jpg', PB, 2), a = mkAsm();
const hdr = pk.filter((p) => segOf(p) < 0).slice(0, 1), last = pk.filter(isLast).slice(0, 1);
let n = 0; for (const p of pk) n = Math.max(n, segOf(p) + 1);
const body = []; for (let i = 0; i < n - 1; i++) body.push(pk.find((p) => segOf(p) === i));
const tries = []; const orig = RSC.rsDecodeFile; let got = 0;
RSC.rsDecodeFile = function () { tries.push(got); return orig.apply(this, arguments); };
const ev = feed(a, hdr.concat(last)); let doneAt = -1;
for (const p of body) { feed(a, [p], ev); got = ev.filter((e) => e.type === 'segment').pop().got;
  if (doneAt < 0 && files(ev).length) doneAt = got; }
RSC.rsDecodeFile = orig;
out({ n: n, tries: tries, doneAt: doneAt, files: files(ev).length });""")
    assert r["files"] == 1
    assert r["tries"] and r["tries"][0] * 100 >= 63 * r["n"] - 100   # tries[i] = got vor dem neuen Segment
    assert r["doneAt"] * 100 >= 63 * r["n"]


def test_rs2_25pct_measured():
    """25 % Segmentverlust mit RS2 liegt über der Grenze; nie ein falsches Bild, Erfolgsquote nur protokolliert."""
    r = js(r"""
let ok = 0, wrong = 0; const N = 6;
for (let s = 1; s <= N; s++) { const f = data(20000, 100 + s), d = dropSegs(send(f, 'X_5.jpg', PB, 2), 0.25, s);
  const fl = files(feed(mkAsm(), d.pk)); if (fl.length) { if (same(fl[0].bytes, f)) ok++; else wrong++; } }
out({ ok: ok, wrong: wrong, n: N });""")
    print("RS2 25 %% Segmentverlust: %d/%d gelesen" % (r["ok"], r["n"]))
    assert r["wrong"] == 0


@pytest.mark.parametrize("frac,expect", [(0.25, True), (0.35, False)])
def test_rs2_late_join(frac, expect):
    """Später Einstieg: erst ab Anteil frac der Pakete; RS2 liest bis etwa 20 % fehlender Segmente."""
    r = js(r"""
const f = data(20000, 7), pk = send(f, 'X_6.jpg', PB, 2), a = mkAsm();
const ev = feed(a, pk.slice(Math.floor(pk.length * %r))), fl = files(ev), seg = ev.filter((e) => e.type === 'segment');
out({ n: fl.length, same: fl.length === 1 && same(fl[0].bytes, f), inc: a.incomplete(), last: seg[seg.length - 1] });""" % frac)
    if expect:
        assert r["n"] == 1 and r["same"]
    else:
        assert r["n"] == 0 and r["inc"]["got"] < r["inc"]["total"]
    print(frac, r["last"])


def test_no_rs_late_join_after_runin():
    r = js(r"""
const f = data(8000, 8), pk = send(f, 'X_7.jpg', PB, 0), a = mkAsm();
const i0 = pk.findIndex((p) => segOf(p) === 40);
const ev = feed(a, pk.slice(i0));
out({ n: files(ev).length, inc: a.incomplete() });""")
    assert r["n"] == 0
    # Segmente 0..8 aus dem Run-out, 40..69 aus dem Body, dazu das letzte; 9..39 fehlen
    assert r["inc"]["total"] == 69 and r["inc"]["got"] == 69 - 31


def test_crc_error_drops_segment():
    r = js(r"""
const f = data(6000, 11), pk = send(f, 'X_8.jpg', PB, 0).map((p) => Uint8Array.from(p)), a = mkAsm();
const copies = pk.filter((p) => segOf(p) === 30); copies[0][40] ^= 4;
const ev = feed(a, pk);
out({ copies: copies.length, n: files(ev).length, inc: a.incomplete() });""")
    assert r["copies"] == 1 and r["n"] == 0
    assert r["inc"]["got"] == 51 and r["inc"]["total"] == 52


def test_corrupted_never_wrong():
    """Zufällig gekippte Bits in 30 % der Pakete: höchstens das richtige Bild, nie ein falsches."""
    r = js(r"""
const res = [];
for (let s = 1; s <= 4; s++) { const f = data(12000, 20 + s), r = rng(s), a = mkAsm();
  const pk = send(f, 'X_9_' + s + '.jpg', PB, s % 2 ? 2 : 0).map((p) => { const q = Uint8Array.from(p);
    if (r() < 0.3) q[Math.floor(r() * q.length)] ^= 1 << Math.floor(r() * 8); return q; });
  const fl = files(feed(a, pk)); res.push(fl.length === 0 ? 'none' : fl.length === 1 && same(fl[0].bytes, f) ? 'ok' : 'WRONG'); }
out(res);""")
    assert "WRONG" not in r


def test_bsr_ignored():
    r = js(r"""
const txt = new TextEncoder().encode('1234 H_OK 116 5\n5\n6\n-99\n');
const a = mkAsm(), ev = feed(a, send(txt, 'bsr.bin', PB, 0));
const a2 = mkAsm(), pk2 = send(data(500, 3), 'irgendwas.jpg', PB, 0).map((p) => retid(p, 1));
const ev2 = feed(a2, pk2);
out({ ev: ev.filter((e) => e.type !== 'segment'), ev2: ev2.filter((e) => e.type !== 'segment'),
      inc: a.incomplete(), inc2: a2.incomplete() });""")
    assert r["ev"] == [{"type": "ignored", "reason": "bsr", "name": "bsr.bin"}]
    assert len(r["ev2"]) == 1 and r["ev2"][0]["reason"] == "bsr"
    assert r["inc"] is None and r["inc2"] is None


def test_hybrid_reported():
    r = js(r"""
const a = mkAsm(), ev = feed(a, send(data(900, 3), 'de_DF6AX_123.jpg', PB, 0));
out({ ev: ev.filter((e) => e.type !== 'segment'), inc: a.incomplete() });""")
    assert r["ev"] == [{"type": "ignored", "reason": "hybrid", "name": "de_DF6AX_123.jpg"}]
    assert r["inc"] is None


def test_expiry():
    r = js(r"""
function run(pause) { const f = data(6000, 12), pk = send(f, 'X_10.jpg', PB, 0), a = mkAsm();
  // Schnitt so, dass das letzte Paket vorher und das erste danach neue Segmente sind (Ablauf zählt ab neuem Segment)
  const h = pk.findIndex((p) => segOf(p) === 30), ev = feed(a, pk.slice(0, h)), got = a.incomplete().got;
  a.clk.t += pause; a.expire(); const inc = a.incomplete();
  feed(a, pk.slice(h), ev); return { got: got, inc: inc, n: files(ev).length }; }
out({ keep: run(179000), gone: run(181000) });""")
    assert r["keep"]["inc"] and r["keep"]["inc"]["got"] == r["keep"]["got"] and r["keep"]["n"] == 1
    assert r["gone"]["inc"] is None and r["gone"]["n"] == 0


def test_reset_drops():
    r = js(r"""
const f = data(6000, 13), pk = send(f, 'X_11.jpg', PB, 0), a = mkAsm(), h = Math.floor(pk.length / 2);
const ev = feed(a, pk.slice(0, h)); a.reset(); const inc = a.incomplete(); feed(a, pk.slice(h), ev);
out({ inc: inc, n: files(ev).length });""")
    assert r["inc"] is None and r["n"] == 0


def test_duplicate():
    r = js(r"""
const f = data(5000, 14), pk = send(f, 'X_12.jpg', PB, 2), a = mkAsm();
const ev1 = feed(a, pk), d1 = ev1.filter((e) => e.type === 'ignored').length;
a.clk.t += 10000; const ev = feed(a, pk, ev1.slice());
out({ files: files(ev).length, dup: ev.filter((e) => e.reason === 'duplicate'), d1: d1,
      other: ev.filter((e) => e.type === 'ignored' && e.reason !== 'duplicate').length });""")
    assert r["files"] == 1 and r["d1"] == 0
    assert len(r["dup"]) == 1 and r["dup"][0]["name"] == "X_12.jpg" and r["other"] == 0


def test_two_files_back_to_back():
    """Review Focus 1: zwei Dateien direkt hintereinander (zweite TID), auch verschränkt: zwei Bilder, keins doppelt."""
    r = js(r"""
const f1 = data(5000, 15), f2 = data(7000, 16);
const p1 = send(f1, 'DF6AX_20261115-120000.jpg', PB, 2), p2 = send(f2, 'DF6AX_20261115-120130.jpg', PB, 2);
const a = mkAsm(), ev = feed(a, p1.concat(p2)), fl = files(ev);
const b = mkAsm(), mix = []; for (let i = 0; i < Math.max(p1.length, p2.length); i++) {
  if (i < p1.length) mix.push(p1[i]); if (i < p2.length) mix.push(p2[i]); }
const fm = files(feed(b, mix));
out({ n: fl.length, ok: fl.length === 2 && same(fl[0].bytes, f1) && same(fl[1].bytes, f2), names: fl.map((e) => e.name),
      tids: fl.map((e) => e.tid), nm: fm.length, okm: fm.length === 2 && new Set(fm.map((e) => e.name)).size === 2,
      dup: ev.filter((e) => e.type === 'ignored').length });""")
    assert r["n"] == 2 and r["ok"] and r["tids"][0] != r["tids"][1]
    assert r["nm"] == 2 and r["okm"] and r["dup"] == 0


@pytest.mark.parametrize("rs", [0, 2])
def test_same_tid_other_segsize(rs):
    """Review Focus 2: halbe Sendung mit 116-Byte-Segmenten, dann dieselbe Datei in A/2,5/64-QAM (PPI-freie, aufgefüllte
    Datengruppen): genau ein bytegleiches Bild, nie aus gemischten Segmenten."""
    r = js(r"""
const f = data(9000, 17), name = 'DF6AX_20261115-120000.jpg';
const pb = send(f, name, PB, %d), pa = send(f, name, PA64, %d), a = mkAsm();
const ev = feed(a, pb.slice(0, Math.floor(pb.length / 2))); const mid = a.incomplete();
const tries = []; const orig = RSC.rsDecodeFile;
RSC.rsDecodeFile = function (body, lvl, o) { tries.push(o.segSize); return orig.apply(this, arguments); };
feed(a, pa, ev); RSC.rsDecodeFile = orig;
const fl = files(ev);
out({ n: fl.length, same: fl.length === 1 && same(fl[0].bytes, f), mid: mid, segA: T.frameBytes(PA64) - 14,
      sizes: [...new Set(tries)], pad: pa.some((p) => !(p[0] & 8)) });""" % (rs, rs))
    assert r["mid"]["total"] and r["mid"]["got"] > 0
    assert r["n"] == 1 and r["same"]
    assert r["pad"]
    if rs:
        assert r["sizes"] == [r["segA"]]


def test_same_tid_other_segsize_last_first():
    """Kommt aus der zweiten Sendung zuerst nur das letzte Segment (andere Nummer), beginnt der Bestand ebenfalls neu."""
    r = js(r"""
const f = data(9000, 18), name = 'X_13.jpg', pb = send(f, name, PB, 0), pa = send(f, name, PA64, 0), a = mkAsm();
const ev = feed(a, pb.slice(0, Math.floor(pb.length / 2)));
const lastA = pa.filter(isLast).slice(0, 1); feed(a, lastA, ev); const inc = a.incomplete();
feed(a, pa, ev); const fl = files(ev);
out({ inc: inc, n: fl.length, same: fl.length === 1 && same(fl[0].bytes, f) });""")
    assert r["inc"]["got"] == 1
    assert r["n"] == 1 and r["same"]


def test_ppi_and_padded_forms_accepted():
    r = js(r"""
const res = [];
for (const prot of [0, 1]) for (const extra of [10, 246]) { const p = { mode: 'A', so: 1, qam: 64, prot: prot, longIl: true };
  const seg = T.frameBytes(p) - 14, f = data(2 * seg + extra, prot * 7 + extra), fl = files(feed(mkAsm(), send(f, 'P.jpg', p, 0)));
  res.push(fl.length === 1 && same(fl[0].bytes, f)); }
out(res);""")
    assert r == [True, True, True, True]


def test_continuity_multi_packet():
    """Datengruppe über zwei Pakete (First/Last): richtige Continuity wird zusammengesetzt, falsche verworfen."""
    r = js(r"""
const C = FMNW_DRM_CRC, f = data(60, 19), fb = 40;
function pkt(first, last, cont, chunk) { const o = new Uint8Array(fb); o[0] = (first ? 128 : 0) | (last ? 64 : 0) | (cont & 7);
  o.set(chunk, 1); const c = C.crc16(o.subarray(0, fb - 2)); o[fb - 2] = c >> 8; o[fb - 1] = c & 255; return o; }
function split(dg, c0) { const cap = fb - 3, out = []; for (let i = 0, k = 0; i < dg.length; i += cap, k++)
  out.push(pkt(i === 0, i + cap >= dg.length, c0 + k, dg.subarray(i, i + cap))); return out; }
const name = 'C.jpg', tid = MT.transportId(name), hdr = MT.motHeader(f.length, name);
// Datengruppen genau auf Vielfache von 37 Byte bringen (sonst bräuchte es PPI): Header 11+22=33 -> auffüllen
const H = MT.dataGroup({ type: 3, cont: 0, segNo: 0, last: true, tid: tid, payload: hdr, padTo: 2 * 37 - 11 });
const S = MT.dataGroup({ type: 4, cont: 0, segNo: 0, last: true, tid: tid, payload: f, padTo: 2 * 37 - 11 });
const good = split(H, 0).concat(split(S, 2));
const badS = split(S, 2); badS[1] = pkt(false, true, 5, S.subarray(37, 74));
const e1 = files(feed(mkAsm(), good)), e2 = files(feed(mkAsm(), split(H, 0).concat(badS)));
out({ ok: e1.length === 1 && same(e1[0].bytes, f), bad: e2.length });""")
    assert r["ok"] and r["bad"] == 0


# --- Härtung (Review-Minors) ---

def test_hold_capped():
    """Datengruppe über mehrere Pakete: bis 8 Pakete zusammengesetzt, ab 9 verworfen (Speichergrenze)."""
    r = js(r"""
const C = FMNW_DRM_CRC, fb = 12, cap = fb - 3;
function pkt(first, last, cont, chunk) { const o = new Uint8Array(fb); o[0] = (first ? 128 : 0) | (last ? 64 : 0) | (cont & 7);
  o.set(chunk, 1); const c = C.crc16(o.subarray(0, fb - 2)); o[fb - 2] = c >> 8; o[fb - 1] = c & 255; return o; }
function split(dg, c0) { const out = []; for (let i = 0, k = 0; i < dg.length; i += cap, k++)
  out.push(pkt(i === 0, i + cap >= dg.length, c0 + k, dg.subarray(i, i + cap))); return out; }
function run(nPk) { const f = data(40, 21), name = 'H.jpg', tid = MT.transportId(name);
  const H = MT.dataGroup({ type: 3, cont: 0, segNo: 0, last: true, tid: tid, payload: MT.motHeader(f.length, name), padTo: 4 * cap - 11 });
  const S = MT.dataGroup({ type: 4, cont: 0, segNo: 0, last: true, tid: tid, payload: f, padTo: nPk * cap - 11 });
  const fl = files(feed(mkAsm(), split(H, 0).concat(split(S, 4)))); return fl.length === 1 && same(fl[0].bytes, f); }
out({ ok8: run(8), ok9: run(9) });""")
    assert r["ok8"] is True and r["ok9"] is False


def test_body_size_limit():
    r = js(r"""
const fb = T.frameBytes(PB);
function hdrOnly(size) { const name = 'G.jpg', a = mkAsm();
  const dg = MT.dataGroup({ type: 3, cont: 0, segNo: 0, last: true, tid: MT.transportId(name), payload: MT.motHeader(size, name) });
  const ev = feed(a, [MT.packet(dg, fb, 0)]); return { ev: ev.length, inc: a.incomplete() }; }
out({ ok: hdrOnly(2 * 1024 * 1024), big: hdrOnly(2 * 1024 * 1024 + 1) });""")
    assert r["ok"]["ev"] == 1 and r["ok"]["inc"]["name"] == "G.jpg"
    assert r["big"]["ev"] == 0 and r["big"]["inc"] is None


def test_segment_number_limit():
    r = js(r"""
const fb = T.frameBytes(PB);
function seg(no) { const a = mkAsm();
  const dg = MT.dataGroup({ type: 4, cont: 0, segNo: no, last: false, tid: 4711, payload: data(116, no) });
  const ev = feed(a, [MT.packet(dg, fb, 0)]); return { ev: ev.length, inc: a.incomplete() }; }
out({ ok: seg(4095), big: seg(4096) });""")
    assert r["ok"]["ev"] == 1 and r["ok"]["inc"]["got"] == 1
    assert r["big"]["ev"] == 0 and r["big"]["inc"] is None


def test_expiry_counts_new_segments_only():
    """Wiederholte Header/Segmente verlängern den Bestand nicht; incomplete() lässt Abgelaufenes selbst fallen."""
    r = js(r"""
const pk = send(data(6000, 22), 'X_14.jpg', PB, 0), h = pk.findIndex((p) => segOf(p) === 30);
const a = mkAsm(); feed(a, pk.slice(0, h));
const rep = pk.slice(0, 2);                     // Header und letztes Segment: schon bekannt
for (let i = 0; i < 4; i++) { a.clk.t += 50000; feed(a, rep); }   // 200 s nur Wiederholungen
const gone = a.incomplete();                    // alter Bestand weg; nur die letzten Wiederholungen neu gesammelt
const b = mkAsm(); feed(b, pk.slice(0, h)); b.clk.t += 181000; const gone2 = b.incomplete();
const c = mkAsm(); feed(c, pk.slice(0, h)); c.clk.t += 179000; const kept = c.incomplete();
out({ gone: gone, gone2: gone2, kept: kept && kept.got });""")
    assert r["gone"]["got"] == 1 and r["gone2"] is None and r["kept"] > 1


def test_ignored_tid_released_by_normal_header():
    r = js(r"""
const tid = MT.transportId('bsr.bin'), a = mkAsm();
const ev = feed(a, send(new TextEncoder().encode('1 H_OK 116 0\n-99\n'), 'bsr.bin', PB, 0));
const f = data(3000, 23), ev2 = feed(a, send(f, 'Y.jpg', PB, 0).map((p) => retid(p, tid)));
const fl = files(ev2);
out({ bsr: ev.filter((e) => e.reason === 'bsr').length, n: fl.length, same: fl.length === 1 && same(fl[0].bytes, f),
      tid: fl[0] && fl[0].tid, want: tid });""")
    assert r["bsr"] == 1 and r["n"] == 1 and r["same"] and r["tid"] == r["want"]

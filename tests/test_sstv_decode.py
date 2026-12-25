"""SSTV-Decoder (sstv-decode.js): Rundlauf, Schräglage, fehlende Blöcke, Rauschen."""
from __future__ import annotations

import pytest

from tests.sstv_js import decode, edge_columns, info, mean_abs_diff, ref, run_js, size

OLD = ["robot36", "robot72", "martin1"]
NEW = ["robot24", "bw8", "bw12", "martin2", "scottie1", "scottie2", "scottiedx",
       "pd50", "pd90", "pd120", "pd160", "pd180", "pd240", "pd290",
       "p3", "p5", "p7", "mp73", "mp115", "mp140", "mp175"]
ALL = NEW + OLD
def edges_ok(rgba: bytes, mode: str, tol: int = 2) -> list:
    w, h = size(mode)
    return [abs(c - w // 2) <= tol for c in edge_columns(rgba, w, h)]


@pytest.mark.parametrize("mode", ALL)
def test_roundtrip_clean(mode):
    r = decode("out(decodeAll(enc(%r)));" % mode)
    assert r["starts"] == [mode]
    assert len(r["done"]) == 1
    d = r["done"][0]
    assert d["mode"] == mode and d["partial"] is False
    assert (d["width"], d["height"]) == size(mode)
    assert mean_abs_diff(d["rgba"], ref(mode)) <= 6
    assert all(edges_ok(d["rgba"], mode))


@pytest.mark.parametrize("mode", ALL)
@pytest.mark.parametrize("factor", [1.001, 0.999])
def test_slant_plus_minus_01_percent(mode, factor):
    r = decode("out(decodeAll(resample(enc(%r), %r)));" % (mode, factor))
    assert len(r["done"]) == 1
    d = r["done"][0]
    assert all(edges_ok(d["rgba"], mode))
    assert mean_abs_diff(d["rgba"], ref(mode)) <= 10
    # Sender 0,1 % schneller -> Zeilen kürzer -> negative Abweichung
    assert abs(d["slantPpm"] - (1 / factor - 1) * 1e6) <= 200


@pytest.mark.parametrize("mode", ALL)
def test_dropped_blocks(mode):
    # 16-Bit-VIS (MP): Bei Seed 1 fällt ein Block in die 8 zusätzlichen VIS-Bits; ohne
    # VIS kein Bild. Geprüft wird hier der Bildteil, deshalb bleibt der VIS dort heil.
    r = decode("""const p = enc(%r), M = FMNW_SSTV_MODES.MODES[%r];
                  const keep = M.visExt !== undefined ? FMNW_SSTV_MODES.visMs(M) * 16 : 0;
                  out(decodeAll(concat(p.subarray(0, keep), dropBlocks(p.subarray(keep), 0.02, 1))));"""
               % (mode, mode))
    assert len(r["done"]) == 1
    ok = edges_ok(r["done"][0]["rgba"], mode)
    assert sum(ok) >= 0.95 * len(ok)
    assert all(ok[-10:])   # kein dauerhafter Versatz


def test_noise_before_and_between():
    r = decode("""out(decodeAll(concat(noise(2, -20, 7), enc('robot36'), noise(1, -20, 8),
                                       enc('martin1'))));""")
    assert [d["mode"] for d in r["done"]] == ["robot36", "martin1"]
    for d in r["done"]:
        assert mean_abs_diff(d["rgba"], ref(d["mode"])) <= 8


def test_join_mid_image():
    r = decode("""const p = enc('martin1');
                  out(decodeAll(p.subarray(Math.floor(p.length * 0.4)), { finish: true }));""")
    assert all(d["mode"] == "martin1" for d in r["done"])


def _late(mode, frac, err_ms=0):
    """Einstieg nach frac der Sendung; liefert (Ergebnis, erste ganze Periode nach dem Schnitt)."""
    r = decode("""const p = enc(%r); const cut = Math.floor(p.length * %r);
                  const res = decodeAll(p.subarray(cut), { late: lateLineAt(cut / 16, %r) });
                  res.first = Math.ceil(FMNW_SSTV_MODES.periodAtTime(FMNW_SSTV_MODES.MODES[%r], cut / 16));
                  out(res);""" % (mode, frac, err_ms, mode))
    return r, r["first"]


@pytest.mark.parametrize("mode", ALL)
def test_late_join_decodes_rest_at_right_place(mode):
    r, first = _late(mode, 0.4)
    rows = info(mode)["rows"]
    assert len(r["done"]) == 1
    d = r["done"][0]
    assert d["mode"] == mode and d["partial"] is True
    y0 = d["firstLine"]
    assert y0 % rows == 0
    assert first <= y0 // rows <= first + 2          # erste ganze Periode nach dem Einstieg
    w, h = size(mode)
    lo = (y0 + 2 * rows) * w * 4
    assert mean_abs_diff(d["rgba"][lo:], ref(mode)[lo:]) <= 8
    assert all(edges_ok(d["rgba"], mode))    # unteres Viertel ohne Versatz
    assert all(v == 0 for i, v in enumerate(d["rgba"][:y0 * w * 4]) if i % 4 != 3)


@pytest.mark.parametrize("mode", OLD)
def test_late_join_tolerates_timing_error(mode):
    r, first = _late(mode, 0.6, err_ms=300)
    assert len(r["done"]) == 1
    d = r["done"][0]
    assert abs(d["firstLine"] - first) <= 4
    assert all(edges_ok(d["rgba"], mode))


def test_late_join_robot36_keeps_chroma_parity():
    # Zeitfehler von einer Zeile: die Parität kommt aus dem Signal, die Farben stimmen
    r, first = _late("robot36", 0.3, err_ms=150)
    d = r["done"][0]
    w, h = size("robot36")
    lo = (d["firstLine"] + 2) * w * 4
    hi = (h // 2 - 2) * w * 4                # Farbbalken
    assert mean_abs_diff(d["rgba"][lo:hi], ref("robot36")[lo:hi]) <= 8


def test_late_join_needs_lineat_and_ignores_noise():
    r = decode("""out(decodeAll(noise(5, -20, 9), { late: lateLineAt(10000, 0) }));""")
    assert r["starts"] == [] and r["done"] == []


def test_late_join_not_used_after_vis_start():
    r = decode("""out(decodeAll(enc('martin1'), { late: lateLineAt(0, 0) }));""")
    assert r["lines"] == [0] and r["done"][0]["partial"] is False


def test_finish_partial():
    r = decode("""const p = enc('robot36');
                  out(decodeAll(p.subarray(0, Math.floor(p.length * 0.5)),
                                { finish: true, then: concat(noise(0.5, -30, 3), enc('robot36')) }));""")
    assert len(r["done"]) == 2
    first, second = r["done"]
    assert first["partial"] is True and second["partial"] is False
    w, h = size("robot36")
    top = h // 2 - 4
    assert mean_abs_diff(first["rgba"][:top * w * 4], ref("robot36")[:top * w * 4]) <= 8
    assert mean_abs_diff(second["rgba"], ref("robot36")) <= 6


def test_finish_below_10_percent_no_result():
    r = decode("""const p = enc('martin1');
                  out(decodeAll(p.subarray(0, Math.floor(p.length * 0.05)), { finish: true }));""")
    assert r["starts"] == ["martin1"]
    assert r["done"] == []


def test_garbage_vis_ignored():
    # VIS 8 mit falscher Parität: Paritätsbit-Segment (Bit 7) auf 1300 Hz umschreiben
    r = decode("""const p = enc('robot36');
      const a = Math.round(0.88 * 16000), b = Math.round(0.91 * 16000);
      // Bereich bis Bildbeginn durch 1300-Hz-Paritätsbit + Stoppbit ersetzen
      let ph = 0; const pa = Math.round(0.85 * 16000);
      for (let i = pa; i < b; i++) { const f = i < a ? 1300 : 1200; ph += 2 * Math.PI * f / 16000;
        p[i] = Math.round(0.7 * 32767 * Math.sin(ph)); }
      out(decodeAll(p));""")
    assert r["starts"] == []
    assert r["done"] == []


def test_blocksize_independent():
    r = decode("""const p = enc('robot36');
      const a = decodeAll(p, { block: 1 }).done[0].rgba, b = decodeAll(p, { block: 320 }).done[0].rgba,
            c = decodeAll(p, { block: 4096 }).done[0].rgba;
      out({ starts: [], done: [], same: a === b && b === c });""")
    assert r["same"] is True


def test_robot36_right_edge_no_color_cast():
    # Letzte Chroma-Pixel vor dem nächsten Sync: keine Verfärbung (weiße Fläche unten rechts)
    r = decode("out(decodeAll(enc('robot36')));")
    d = r["done"][0]["rgba"]
    w, h = size("robot36")
    for y in range(h * 3 // 4 + 2, h - 2):
        for x in range(w - 6, w):
            i = (y * w + x) * 4
            assert max(d[i:i + 3]) - min(d[i:i + 3]) <= 20, (x, y, tuple(d[i:i + 3]))


def test_robot36_last_row_and_right_column_clean():
    # Stream endet wie im Betrieb mit talker_stop: letzte Zeile über finish(), ohne Nachlauf
    r = decode("const p = enc('robot36'); out(decodeAll(p.subarray(0, p.length - 16)));")
    d = r["done"][0]["rgba"]
    w, h = size("robot36")
    y = h - 1
    for x in range(w // 2 + 8, w):
        i = (y * w + x) * 4
        assert min(d[i:i + 3]) >= 200, ("letzte Zeile", x, tuple(d[i:i + 3]))
    for y in range(4, h // 2 - 4):
        for x in range(w - 12, w):
            i = (y * w + x) * 4
            assert max(d[i:i + 3]) <= 40, ("schwarzer Balken", x, y, tuple(d[i:i + 3]))


@pytest.mark.parametrize("mode", ALL)
def test_vis_with_long_start_bit(mode):
    # Gemessen an einer echten Sendung (DG2QAA-TRX, Martin 1, 2026-11-01): der Startton
    # nach dem Vorspann dauert 60 ms statt 30 ms, die Bits danach haben Normallänge.
    r = decode("""const p = enc(%r);
      const at = Math.round(0.610 * 16000), n = Math.round(0.030 * 16000);
      const ext = new Int16Array(n); let ph = 0;
      for (let i = 0; i < n; i++) { ph += 2 * Math.PI * 1200 / 16000; ext[i] = Math.round(0.3 * 32767 * Math.sin(ph)); }
      out(decodeAll(concat(p.subarray(0, at), ext, p.subarray(at))));""" % mode)
    assert r["starts"] == [mode]
    d = r["done"][0]
    assert d["partial"] is False
    assert mean_abs_diff(d["rgba"], ref(mode)) <= 6
    assert all(edges_ok(d["rgba"], mode))


# --- Wiedereinstieg und Moduswechsel im laufenden Durchgang ----------------------

def test_mode_switch_with_vis_mid_image():
    # Martin-Bild nach 40 % abgebrochen, sofort Robot36 mit VIS (kein talker_stop dazwischen)
    r = decode("""const m = enc('martin1');
                  out(decodeAll(concat(m.subarray(0, Math.floor(m.length * 0.4)), enc('robot36'))));""")
    assert r["starts"] == ["martin1", "robot36"]
    assert [d["mode"] for d in r["done"]] == ["martin1", "robot36"]
    assert r["done"][0]["partial"] is True
    d = r["done"][1]
    assert d["partial"] is False
    assert mean_abs_diff(d["rgba"], ref("robot36")) <= 6


def test_mode_switch_without_vis_mid_image():
    # Martin-Bild läuft, dann Robot36-Zeilen ohne VIS: Wechsel am Zeilentakt
    r = decode("""const m = enc('martin1'), p = enc('robot36'); const vis = 910 * 16;
                  out(decodeAll(concat(m.subarray(0, Math.floor(m.length * 0.3)),
                                       p.subarray(vis + 40 * 150 * 16)), { late: blindLineAt }));""")
    assert r["starts"] == ["martin1", "robot36"]
    d = r["done"][1]
    assert d["mode"] == "robot36" and d["blind"] is True
    w, h = size("robot36")
    lo = (d["firstLine"] + 2) * w * 4
    assert d["firstLine"] <= 42                     # letzte Zeile unten, also ab etwa Zeile 40
    assert mean_abs_diff(d["rgba"][lo:], ref("robot36")[lo:]) <= 8


def test_robot72_while_robot36_runs():
    # Robot36 hat doppelt so viele Syncs: der Robot72-Takt darin zählt nicht, echtes Robot72 schon
    r = decode("""const a = enc('robot36'), b = enc('robot72'); const vis = 910 * 16;
                  out(decodeAll(concat(a.subarray(0, Math.floor(a.length * 0.5)), b.subarray(vis)),
                                { late: blindLineAt }));""")
    assert r["starts"] == ["robot36", "robot72"]
    d = r["done"][1]
    assert d["mode"] == "robot72" and d["firstLine"] == 0 and d["partial"] is False
    assert mean_abs_diff(d["rgba"][4 * 320 * 4:], ref("robot72")[4 * 320 * 4:]) <= 8


def test_robot36_alone_never_switches_to_robot72():
    r = decode("out(decodeAll(enc('robot36'), { late: blindLineAt }));")
    assert r["starts"] == ["robot36"]


def test_second_image_in_same_transmission_without_vis():
    # Zweites Bild im selben Durchgang, VIS verpasst: Lage unbekannt, Rest unten ausgerichtet
    r = decode("""const p = enc('robot36'); const vis = 910 * 16;
                  out(decodeAll(concat(p, p.subarray(vis + 100 * 150 * 16)), { late: blindLineAt }));""")
    assert r["starts"] == ["robot36", "robot36"]
    d = r["done"][1]
    assert d["blind"] is True and abs(d["firstLine"] - 100) <= 2
    w, h = size("robot36")
    lo = (d["firstLine"] + 2) * w * 4
    assert mean_abs_diff(d["rgba"][lo:], ref("robot36")[lo:]) <= 8
    assert all(edges_ok(d["rgba"], "robot36"))


@pytest.mark.parametrize("mode", ["robot36", "martin1"])
def test_late_join_with_implausible_time_still_decodes(mode):
    # Zeitangabe weit hinter dem Bildende (z. B. lange Vorlaufzeit): früher kein Bild
    r = decode("""const p = enc(%r); const cut = Math.floor(p.length * 0.5);
                  out(decodeAll(p.subarray(cut), { late: lateLineAt(cut / 16, 600000) }));""" % mode)
    assert len(r["done"]) == 1
    d = r["done"][0]
    assert d["blind"] is True
    w, h = size(mode)
    lo = (d["firstLine"] + 2) * w * 4
    assert mean_abs_diff(d["rgba"][lo:], ref(mode)[lo:]) <= 8


def test_unknown_vis_reported():
    # Martin M3 (VIS 32) wird nicht unterstützt: Meldung statt Schweigen
    r = decode("""const segs = FMNW_SSTV_MODES.visSegments(32);
      const pcm = concat(tones(segs), tones([{ f: 1500, ms: 2000 }]));
      const seen = [];
      const d = new FMNW_SSTV_DEC.Decoder({ onUnknown: (u) => seen.push(u) });
      for (let i = 0; i < pcm.length; i += 320) d.push(pcm.subarray(i, i + 320));
      out({ starts: [], done: [], seen: seen });""")
    assert r["seen"] == [{"vis": 32, "name": "Martin M3"}]


def test_active_flag_for_muting():
    r = decode("""const p = enc('robot36'); const st = [];
      const d = new FMNW_SSTV_DEC.Decoder({});
      st.push(d.active); d.push(noise(1, -20, 3)); st.push(d.active);
      d.push(p.subarray(0, 16000 * 5)); st.push(d.active);
      d.finish(); st.push(d.active);
      out({ starts: [], done: [], st: st });""")
    assert r["st"] == [False, False, True, False]


def test_digital_silence_is_not_a_vis_leader():
    # Noise Gate des Senders: exakte Nullen zwischen Sprache. Sie ergaben rechnerisch
    # 1900 Hz, der Decoder meldete SSTV, und der Empfang war stumm geschaltet.
    r = run_js("""const d = new FMNW_SSTV_DEC.Decoder({}); let hits = 0;
      const voice = new Int16Array(16000);
      for (let i = 0; i < voice.length; i++)
        voice[i] = Math.round(8000 * (Math.sin(2 * Math.PI * 220 * i / 16000) + 0.5 * Math.sin(2 * Math.PI * 660 * i / 16000)));
      for (const part of [new Int16Array(32000), voice, new Int16Array(16000), voice])
        for (let i = 0; i < part.length; i += 320) { d.push(part.subarray(i, i + 320)); if (d.active) hits++; }
      out(hits);""", "modes", "dec")
    assert r == 0


# --- Weitere Modi (Abschnitt A) ------------------------------------------------

def _edge_col(row: bytes, ch: int, lo: int, hi: int) -> int:
    """Spalte des stärksten Abfalls 255 -> 0 im Kanal ch zwischen lo und hi."""
    return max(range(lo, hi), key=lambda x: row[(x - 1) * 4 + ch] - row[x * 4 + ch])


@pytest.mark.parametrize("mode", ["scottie1", "scottiedx"])
def test_scottie_first_rows(mode):
    # Scottie: G und B liegen vor dem Sync, vor Periode 0 steht ein zusätzlicher Sync.
    # Die ersten Zeilen dürfen nicht versetzt sein. Kanten der Farbbalken je Kanal:
    # B fällt bei w/8, R bei w/4, G bei w/2. Vergleich mit Zeile 120 (Mitte der Balken).
    r = decode("out(decodeAll(enc(%r)));" % mode)
    d = r["done"][0]["rgba"]
    w, h = size(mode)
    row = lambda y: d[y * w * 4:(y + 1) * w * 4]
    for ch, x in ((2, w // 8), (0, w // 4), (1, w // 2)):
        want = _edge_col(row(120), ch, x - 20, x + 20)
        assert abs(want - x) <= 2, (ch, want)
        for y in range(3):
            assert abs(_edge_col(row(y), ch, x - 20, x + 20) - want) <= 2, (ch, y)


@pytest.mark.parametrize("mode", ALL)
def test_single_start_per_mode(mode):
    # Ein Bild ergibt genau einen Start, auch wenn der Späteinstieg erlaubt ist
    r = decode("""out({ done: [], starts: decodeAll(enc(%r)).starts,
                        blind: decodeAll(enc(%r), { late: blindLineAt }).starts });""" % (mode, mode))
    assert r["starts"] == [mode]
    assert r["blind"] == [mode]


_no_wrong: dict = {}


def _late_blind(mode, frac):
    r = decode("""const p = enc(%r);
                  out(decodeAll(p.subarray(Math.floor(p.length * %r)), { late: blindLineAt }));"""
               % (mode, frac))
    return r


@pytest.mark.parametrize("mode", ALL)
def test_late_join_no_wrong_mode(mode):
    # Erste 25 % samt VIS fehlen, Lage unbekannt: richtiger Modus oder gar kein Einstieg
    r = _late_blind(mode, 0.25)
    _no_wrong[mode] = r["starts"]
    assert r["starts"] in ([mode], []), r["starts"]
    assert all(d["mode"] == mode for d in r["done"])


def test_late_join_no_wrong_mode_quota():
    for m in ALL:
        if m not in _no_wrong:
            _no_wrong[m] = _late_blind(m, 0.25)["starts"]
    assert all(_no_wrong[m] in ([m], []) for m in ALL), _no_wrong
    missing = [m for m in ALL if _no_wrong[m] == []]
    print("Späteinstieg ohne Ergebnis:", missing)
    assert len(ALL) - len(missing) >= 0.9 * len(ALL), missing


@pytest.mark.parametrize("mode", ["bw12", "bw8", "robot24", "robot36"])
def test_late_join_harmonics(mode):
    # Vielfache des Zeilentakts (Robot24 = 2 x B/W 12 = 3 x B/W 8, Robot72 = 2 x Robot36)
    r = _late_blind(mode, 0.5)
    for bad in ("robot72", "robot24"):
        if bad != mode:
            assert bad not in r["starts"], r["starts"]


def test_ext_vis_mp73():
    r = decode("out(decodeAll(enc('mp73')));")
    assert r["starts"] == ["mp73"]
    r = decode("""const pcm = concat(tones(FMNW_SSTV_MODES.visSegments(0x23, 0x45)),
                                     tones([{ f: 1500, ms: 2000 }]));
      const seen = [];
      const d = new FMNW_SSTV_DEC.Decoder({ onUnknown: (u) => seen.push(u),
                                            onStart: (i) => seen.push(i.mode.id) });
      for (let i = 0; i < pcm.length; i += 320) d.push(pcm.subarray(i, i + 320));
      out({ starts: [], done: [], seen: seen });""")
    assert r["seen"] == [{"vis": 0x23 | 0x45 << 8, "name": "MR73"}]


def test_pd_rows_paired():
    # PD: eine Periode trägt zwei Bildzeilen (y und y2) mit gemeinsamer Farbe
    r = decode("out(decodeAll(enc('pd120')));")
    d = r["done"][0]["rgba"]
    w, h = size("pd120")
    even = b"".join(d[y * w * 4:(y + 1) * w * 4] for y in range(2, h // 2 - 2, 2))
    odd = b"".join(d[y * w * 4:(y + 1) * w * 4] for y in range(3, h // 2 - 1, 2))
    assert mean_abs_diff(even, odd) <= 6


def test_onstart_y0_is_row():
    r, first = _late("pd120", 0.4)
    y0 = r["lines"][0]
    assert y0 % 2 == 0
    assert abs(y0 - 2 * first) <= 4


# --- Ersatz gestörter Pixel (fill) darf Funkstörungen nicht verschlimmern ----------

FILL_JS = r"""
// Bild mit senkrechtem Detail (schräge Streifen) in den oberen drei Vierteln:
// eine Kopie aus der Nachbarzeile ist dort sichtbar falsch.
function detailImage(w, h) { const d = testImage(w, h);
  for (let y = 0; y < h * 3 / 4; y++) for (let x = 0; x < w; x++) {
    const g = ((x + 6 * y) % 48) < 24 ? 230 : 25, i = (y * w + x) * 4;
    d[i] = g; d[i + 1] = 255 - g; d[i + 2] = g; }
  return d; }
function gain(p, f) { return p.map((v, i) => Math.max(-32768, Math.min(32767, Math.round(v * f(i / 16000))))); }
const DISTURB = {
  fade6: (p) => gain(p, (t) => Math.pow(10, 6 / 20 * Math.sin(2 * Math.PI * t / 0.4))),
  fade10fast: (p) => gain(p, (t) => Math.pow(10, 10 / 20 * Math.sin(2 * Math.PI * t / 0.1))),
  dip20: (p) => gain(p, (t) => (t % 1) < 0.05 ? 0.1 : 1),
  step20: (p) => gain(p, (t) => t > p.length / 32000 ? 0.1 : 1),
  snr3: (p) => { const r = rng(7); let s = 0; for (const v of p) s += v * v;
    const a = Math.sqrt(s / p.length) * 0.708;
    return p.map((v) => { let u = 0; for (let i = 0; i < 12; i++) u += r(); return Math.max(-32768, Math.min(32767, Math.round(v + a * (u - 6)))); }); },
};
function madRgb(a, b) { let s = 0, n = 0; for (let i = 0; i < a.length; i += 4) {
  s += Math.abs(a[i] - b[i]) + Math.abs(a[i + 1] - b[i + 1]) + Math.abs(a[i + 2] - b[i + 2]); n += 3; } return s / n; }
function madFill(mode, disturb, detail, fillOn) {
  const M = FMNW_SSTV_MODES.MODES[mode];
  const im = detail ? detailImage(M.width, M.height) : testImage(M.width, M.height);
  const P = FMNW_SSTV_DEC.Decoder.prototype, orig = P.fill;
  if (!fillOn) P.fill = function () {};
  try {
    const pcm = DISTURB[disturb](FMNW_SSTV_ENC.encode(mode, im));
    const res = []; const d = new FMNW_SSTV_DEC.Decoder({ onDone: (r) => res.push(r) });
    for (let i = 0; i < pcm.length; i += 320) d.push(pcm.subarray(i, i + 320));
    d.finish();
    return res.length === 1 ? madRgb(res[0].rgba, im) : null;
  } finally { P.fill = orig; }
}
"""


@pytest.mark.parametrize("mode", ["robot36", "martin1", "pd120"])
@pytest.mark.parametrize("disturb", ["fade6", "fade10fast", "dip20", "step20", "snr3"])
def test_fill_does_not_hurt_radio_disturbances(mode, disturb):
    # Schwund, Pegeleinbrüche und Rauschen aus dem Funkweg sind kein Rahmenersatz:
    # mit Ersatz höchstens wenig schlechter als ohne (Bild mit senkrechtem Detail).
    r = decode(FILL_JS + """out({ starts: [], done: [], on: madFill(%r, %r, true, true),
                                 off: madFill(%r, %r, true, false) });""" % (mode, disturb, mode, disturb))
    assert r["on"] is not None and r["off"] is not None
    assert r["on"] <= r["off"] + 0.75, (r["on"], r["off"])


# Erzwungene Markierungen (unabhängig von der Pegelerkennung): readLine wird im Test
# umhüllt und setzt vals.bad selbst. Das Signal ist sauber, jede Ersetzung ist also
# eine Kopie aus einer anderen Zeile. Muster je Sync-Periode p:
#  - Läufe: p % 25 < 10 im Band x = w/4 … 3w/4 (genau die Hälfte, wird ersetzt).
#    Die mittleren Perioden des Laufs (p % 25 = 4, 5) sind 5 Perioden von der nächsten
#    unmarkierten entfernt, also weiter als FILL_MAX = 4.
#  - mehr als die Hälfte: p % 25 = 17 auf x < 0,6 w (Kanal bleibt unverändert).
FORCED_JS = FILL_JS + r"""
function forcedFill(mode, fillOn) {
  const M = FMNW_SSTV_MODES.MODES[mode], w = M.width;
  const im = detailImage(M.width, M.height);
  const P = FMNW_SSTV_DEC.Decoder.prototype, origFill = P.fill, origRead = P.readLine;
  P.readLine = function (m, p, a, r) {
    const out = origRead.call(this, m, p, a, r);
    const k = p % 25;
    let lo = -1, hi = -1;
    if (k < 10) { lo = w >> 2; hi = (3 * w) >> 2; }
    else if (k === 17) { lo = 0; hi = Math.round(0.6 * w); }
    if (lo < 0) return out;
    out.bad = out.bad || {};
    for (const ch of Object.keys(out)) {
      if (ch === 'bad' || ch === 'filled') continue;
      const b = new Uint8Array(w); b.fill(1, lo, hi); out.bad[ch] = b;
    }
    return out;
  };
  if (!fillOn) P.fill = function () {};
  try {
    const pcm = FMNW_SSTV_ENC.encode(mode, im);
    const res = []; const d = new FMNW_SSTV_DEC.Decoder({ onDone: (x) => res.push(x) });
    for (let i = 0; i < pcm.length; i += 320) d.push(pcm.subarray(i, i + 320));
    d.finish();
    return { rgba: res[0].rgba, mad: madRgb(res[0].rgba, im) };
  } finally { P.fill = origFill; P.readLine = origRead; }
}
function rowsDiff(a, b, w, rows, pred) {   // Pixel mit Abweichung in Perioden mit pred(p)
  let n = 0; const H = a.length / 4 / w;
  for (let y = 0; y < H; y++) { if (!pred(Math.floor(y / rows))) continue;
    for (let x = 0; x < w; x++) { const i = (y * w + x) * 4;
      if (a[i] !== b[i] || a[i + 1] !== b[i + 1] || a[i + 2] !== b[i + 2]) n++; } }
  return n; }
function forcedCheck(mode) {
  const M = FMNW_SSTV_MODES.MODES[mode];
  const on = forcedFill(mode, true), off = forcedFill(mode, false);
  const d = (pred) => rowsDiff(on.rgba, off.rgba, M.width, M.rows, pred);
  return { on: on.mad, off: off.mad,
           far: d((p) => p % 25 === 4 || p % 25 === 5),   // weiter als FILL_MAX: unverändert
           half: d((p) => p % 25 === 17),                 // > 50 % markiert: unverändert
           first: d((p) => p % 25 === 0) };               // Laufanfang: ersetzt
}
"""


# Kosten der erzwungenen Ersetzung (mad mit minus ohne), gemessen 14,66 / 8,64;
# mit der alten Kette 15,75 / 13,42
MAX_FORCED_COST = {"martin1": 15.0, "pd120": 9.5}


@pytest.mark.parametrize("mode", ["martin1", "pd120"])
def test_fill_no_cascade(mode):
    # Früher löschte fill die Markierungen: ersetzte Pixel wurden Quelle der nächsten
    # Zeile, eine Kette über den ganzen Lauf (Robot36, ±10 dB/10 Hz: mad 80 statt 1,6).
    r = decode(FORCED_JS + "out(Object.assign({ starts: [], done: [] }, forcedCheck(%r)));" % mode)
    assert r["first"] > 0, r                      # die Markierungen wirken
    assert r["far"] == 0, r                       # keine Kette über FILL_MAX hinaus
    assert r["half"] == 0, r                      # Kanal mit > 50 % Markierung unverändert
    assert r["on"] <= r["off"] + MAX_FORCED_COST[mode], r



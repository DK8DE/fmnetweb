"""SSTV-Decoder (sstv-decode.js): Rundlauf, Schräglage, fehlende Blöcke, Rauschen."""
from __future__ import annotations

import pytest

from tests.sstv_js import decode, edge_columns, mean_abs_diff, test_image

SIZES = {"robot36": (320, 240), "robot72": (320, 240), "martin1": (320, 256)}
_ref: dict = {}


def ref(mode: str) -> bytes:
    if mode not in _ref:
        _ref[mode] = test_image(*SIZES[mode])
    return _ref[mode]


def edges_ok(rgba: bytes, mode: str, tol: int = 2) -> list:
    w, h = SIZES[mode]
    return [abs(c - w // 2) <= tol for c in edge_columns(rgba, w, h)]


@pytest.mark.parametrize("mode", ["robot36", "robot72", "martin1"])
def test_roundtrip_clean(mode):
    r = decode("out(decodeAll(enc(%r)));" % mode)
    assert r["starts"] == [mode]
    assert len(r["done"]) == 1
    d = r["done"][0]
    assert d["mode"] == mode and d["partial"] is False
    assert (d["width"], d["height"]) == SIZES[mode]
    assert mean_abs_diff(d["rgba"], ref(mode)) <= 6
    assert all(edges_ok(d["rgba"], mode))


@pytest.mark.parametrize("mode", ["robot36", "robot72", "martin1"])
@pytest.mark.parametrize("factor", [1.001, 0.999])
def test_slant_plus_minus_01_percent(mode, factor):
    r = decode("out(decodeAll(resample(enc(%r), %r)));" % (mode, factor))
    assert len(r["done"]) == 1
    d = r["done"][0]
    assert all(edges_ok(d["rgba"], mode))
    assert mean_abs_diff(d["rgba"], ref(mode)) <= 10
    # Sender 0,1 % schneller -> Zeilen kürzer -> negative Abweichung
    assert abs(d["slantPpm"] - (1 / factor - 1) * 1e6) <= 200


@pytest.mark.parametrize("mode", ["robot36", "robot72", "martin1"])
def test_dropped_blocks(mode):
    r = decode("out(decodeAll(dropBlocks(enc(%r), 0.02, 1)));" % mode)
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
    """Einstieg nach frac der Sendung; liefert (Ergebnis, erwartete erste Zeile)."""
    from math import ceil
    sig = "enc(%r)" % mode
    r = decode("""const p = %s; const cut = Math.floor(p.length * %r);
                  out(decodeAll(p.subarray(cut), { late: lateLineAt(cut / 16, %r) }));"""
               % (sig, frac, err_ms))
    w, h = SIZES[mode]
    line_ms = {"robot36": 150.0, "robot72": 300.0, "martin1": 446.446}[mode]
    total_ms = 910 + h * line_ms
    first = ceil((total_ms * frac - 910) / line_ms)
    return r, first


@pytest.mark.parametrize("mode", ["robot36", "robot72", "martin1"])
def test_late_join_decodes_rest_at_right_place(mode):
    r, first = _late(mode, 0.4)
    assert len(r["done"]) == 1
    d = r["done"][0]
    assert d["mode"] == mode and d["partial"] is True
    y0 = d["firstLine"]
    assert first <= y0 <= first + 2          # erste ganze Zeile nach dem Einstieg
    w, h = SIZES[mode]
    lo = (y0 + 2) * w * 4
    assert mean_abs_diff(d["rgba"][lo:], ref(mode)[lo:]) <= 8
    assert all(edges_ok(d["rgba"], mode))    # unteres Viertel ohne Versatz
    assert all(v == 0 for i, v in enumerate(d["rgba"][:y0 * w * 4]) if i % 4 != 3)


@pytest.mark.parametrize("mode", ["robot36", "robot72", "martin1"])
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
    w, h = SIZES["robot36"]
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
    w, h = SIZES["robot36"]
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
    w, h = SIZES["robot36"]
    for y in range(h * 3 // 4 + 2, h - 2):
        for x in range(w - 6, w):
            i = (y * w + x) * 4
            assert max(d[i:i + 3]) - min(d[i:i + 3]) <= 20, (x, y, tuple(d[i:i + 3]))


def test_robot36_last_row_and_right_column_clean():
    # Stream endet wie im Betrieb mit talker_stop: letzte Zeile über finish(), ohne Nachlauf
    r = decode("const p = enc('robot36'); out(decodeAll(p.subarray(0, p.length - 16)));")
    d = r["done"][0]["rgba"]
    w, h = SIZES["robot36"]
    y = h - 1
    for x in range(w // 2 + 8, w):
        i = (y * w + x) * 4
        assert min(d[i:i + 3]) >= 200, ("letzte Zeile", x, tuple(d[i:i + 3]))
    for y in range(4, h // 2 - 4):
        for x in range(w - 12, w):
            i = (y * w + x) * 4
            assert max(d[i:i + 3]) <= 40, ("schwarzer Balken", x, y, tuple(d[i:i + 3]))


@pytest.mark.parametrize("mode", ["robot36", "robot72", "martin1"])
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
    w, h = SIZES["robot36"]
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
    w, h = SIZES["robot36"]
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
    w, h = SIZES[mode]
    lo = (d["firstLine"] + 2) * w * 4
    assert mean_abs_diff(d["rgba"][lo:], ref(mode)[lo:]) <= 8


def test_unknown_vis_reported():
    # Scottie S1 (VIS 60) wird nicht unterstützt: Meldung statt Schweigen
    r = decode("""const segs = FMNW_SSTV_MODES.visSegments(60);
      const pcm = concat(tones(segs), tones([{ f: 1500, ms: 2000 }]));
      const seen = [];
      const d = new FMNW_SSTV_DEC.Decoder({ onUnknown: (u) => seen.push(u) });
      for (let i = 0; i < pcm.length; i += 320) d.push(pcm.subarray(i, i + 320));
      out({ starts: [], done: [], seen: seen });""")
    assert r["seen"] == [{"vis": 60, "name": "Scottie S1"}]


def test_active_flag_for_muting():
    r = decode("""const p = enc('robot36'); const st = [];
      const d = new FMNW_SSTV_DEC.Decoder({});
      st.push(d.active); d.push(noise(1, -20, 3)); st.push(d.active);
      d.push(p.subarray(0, 16000 * 5)); st.push(d.active);
      d.finish(); st.push(d.active);
      out({ starts: [], done: [], st: st });""")
    assert r["st"] == [False, False, True, False]

"""EasyPal senden: Profil, Einstellungen, Statuszeile und Sperren ohne DOM (sstv-drm-tx.js)."""
from __future__ import annotations

from tests.sstv_js import run_js

MODS = ("drm_tables", "drm_crc", "drm_rs", "drm_mot_tx", "drm_tx", "sstv_drm_tx")


def _js(body: str):
    return run_js("const V = FMNW_SSTV_DRMTX;\n" + body, *MODS)


def test_defaults_and_choices():
    r = _js("out({ d: V.DEFAULTS, c: V.CHOICES, s: V.SIZES, p: V.profile(V.DEFAULTS) });")
    # Controller: Zieldauer 90 s statt 60 s; 16-QAM bleibt Voreinstellung
    assert r["d"] == {"mode": "B", "qam": 16, "rs": 2, "size": "320x240", "target": 90}
    assert r["c"] == {"mode": ["A", "B", "E"], "qam": [4, 16], "rs": [0, 1, 2, 3, 4],
                      "size": ["320x240", "640x496"], "target": [60, 90, 120, 180]}
    assert r["s"] == {"320x240": {"width": 320, "height": 240}, "640x496": {"width": 640, "height": 496}}
    # Bandbreite 2,5 kHz, Schutz High, langer Interleaver fest
    assert r["p"] == {"mode": "B", "so": 1, "qam": 16, "prot": 0, "longIl": True}


def test_load_validates_and_dump_roundtrips():
    r = _js("""
const ok = { mode: 'E', qam: 4, rs: 0, size: '640x496', target: 120 };
out({
  none: V.load(null), junk: V.load('{kaputt'), arr: V.load('[1,2]'),
  bad: V.load(JSON.stringify({ mode: 'C', qam: 32, rs: 7, size: '1x1', target: 45 })),
  strs: V.load(JSON.stringify({ mode: 'A', qam: '4', rs: '3', size: '640x496', target: '180' })),
  old64: V.load(JSON.stringify({ mode: 'A', qam: 64, rs: 2, size: '320x240', target: 90 })),
  old30: V.load(JSON.stringify({ mode: 'B', qam: 16, rs: 2, size: '320x240', target: 30 })),
  round: V.load(V.dump(ok)),
});""")
    d = {"mode": "B", "qam": 16, "rs": 2, "size": "320x240", "target": 90}
    assert r["none"] == d and r["junk"] == d and r["arr"] == d and r["bad"] == d
    assert r["strs"] == {"mode": "A", "qam": 4, "rs": 3, "size": "640x496", "target": 180}
    assert r["old64"]["qam"] == 16   # früher wählbares 64-QAM fällt auf die Voreinstellung
    assert r["old30"]["target"] == 90   # früher wählbare 30 s fallen auf die Voreinstellung
    assert r["round"] == {"mode": "E", "qam": 4, "rs": 0, "size": "640x496", "target": 120}


def test_label_status_and_kb():
    r = _js("""
out({ l1: V.label(V.DEFAULTS), l2: V.label({ mode: 'E', qam: 4, rs: 0, size: '320x240', target: 90 }),
      kb: [V.kB(15234), V.kB(999), V.kB(100000)],
      st: V.status(V.DEFAULTS, { bytes: new Uint8Array(15234), durationS: 89.2, tooLong: false }),
      sum: V.summary(V.DEFAULTS, { bytes: new Uint8Array(15234), durationS: 89.2, tooLong: false }) });""")
    assert r["l1"] == "B · 16-QAM · RS2"
    assert r["l2"] == "E · 4-QAM · ohne RS"
    assert r["kb"] == ["15,2 kB", "1,0 kB", "100,0 kB"]
    assert r["st"] == "EasyPal · B · 16-QAM · RS2 · ~1:30 · 15,2 kB"
    assert r["sum"] == "B · 16-QAM · RS2 · ~1:30 · 15,2 kB"


def test_fit_options_use_target_and_max_tx_time():
    r = _js("""
out({ a: V.fitOptions(V.DEFAULTS, 300, 5), b: V.fitOptions({ mode: 'A', qam: 4, rs: 4, size: '320x240', target: 60 }, 50, 5),
      c: V.fitOptions(V.DEFAULTS, undefined, 5) });""")
    assert r["a"] == {"profile": {"mode": "B", "so": 1, "qam": 16, "prot": 0, "longIl": True}, "rs": 2,
                      "targetS": 90, "maxS": 295}
    assert r["b"]["rs"] == 4 and r["b"]["targetS"] == 60 and r["b"]["maxS"] == 45
    assert r["b"]["profile"]["mode"] == "A" and r["b"]["profile"]["qam"] == 4
    assert r["c"]["maxS"] is None   # unbekannt: JSON-null (Infinity), nur Zieldauer begrenzt


def test_problem_distinguishes_max_tx_time_and_target():
    r = _js("""
out({ ok: V.problem({ durationS: 80, tooLong: false }, 90, 295),
      tx: V.problem({ durationS: 140, tooLong: true }, 120, 115),
      target: V.problem({ durationS: 70, tooLong: true }, 30, 295),
      none: V.problem(null, 90, 295) });""")
    assert r["ok"] == ""
    assert r["tx"] == "Max. Sendezeit zu kurz für EasyPal"
    assert r["target"].startswith("Zieldauer zu kurz für EasyPal")
    assert r["none"] == ""


def test_fit_with_real_estimate_marks_too_long():
    # fitJpeg mit künstlichem JPEG-Encoder: Größe wächst mit der Qualität; 4-QAM/E braucht viel länger
    r = _js("""
const enc = (base) => async (q) => new Uint8Array(Math.round(base * (0.5 + q)));
const s1 = V.DEFAULTS, s2 = { mode: 'E', qam: 4, rs: 2, size: '640x496', target: 90 };
const f1 = await FMNW_DRM_TX.fitJpeg(enc(14000), V.fitOptions(s1, 300, 5));
const f2 = await FMNW_DRM_TX.fitJpeg(enc(12000), V.fitOptions(s2, 300, 5));
const f3 = await FMNW_DRM_TX.fitJpeg(enc(12000), V.fitOptions(s2, 60, 5));
out({ f1: [f1.tooLong, f1.durationS <= 90, V.problem(f1, 90, 295)],
      f2: [f2.tooLong, V.problem(f2, 90, 295)], f3: [f3.tooLong, V.problem(f3, 90, 55)] });""")
    assert r["f1"] == [False, True, ""]
    assert r["f2"][0] is True and r["f2"][1].startswith("Zieldauer zu kurz")
    assert r["f3"] == [True, "Max. Sendezeit zu kurz für EasyPal"]


def test_shape_frac_developer_option():
    r = _js("out([V.shapeFrac(null), V.shapeFrac(''), V.shapeFrac('0'), V.shapeFrac('0.25'), V.shapeFrac('1'),"
            " V.shapeFrac('2'), V.shapeFrac('-1'), V.shapeFrac('abc')]);")
    assert r == [None, None, 0, 0.25, 1, None, None, None]


def test_target_labels_clamped_to_max_tx_time():
    # Zieldauer über max_s − 5 bleibt wählbar, wirkt aber nur bis zur Grenze (fitJpeg nimmt das Minimum)
    r = _js("""
out({ a: V.targetLabel(90, 175), b: V.targetLabel(180, 175), c: V.targetLabel(180, Infinity), d: V.targetLabel(120, 100) });""")
    assert r == {"a": "90 s", "b": "180 s (max. 2:55)", "c": "180 s", "d": "120 s (max. 1:40)"}


def test_tx_check_after_encoding():
    # M2: tatsächliche Dauer nach dem Kodieren gegen die aktuelle max. Sendezeit
    r = _js("""
out([V.txCheck(170, 180, 5), V.txCheck(175, 180, 5), V.txCheck(175.4, 180, 5), V.txCheck(400, undefined, 5),
     V.txCheck(100, 60, 5)]);""")
    assert r[0] == "" and r[1] == "" and r[3] == ""
    assert r[2].startswith("Max. Sendezeit zu kurz für EasyPal")
    assert r[4].startswith("Max. Sendezeit zu kurz für EasyPal") and "1:40" in r[4]


def test_qam4_robust_fits_with_180_s():
    # M3: B/4-QAM/RS2/320×240 – das detailreiche Testbild ergab bei Qualität 0,30 rund 12,4 kB (~2:05);
    # mit 180 s Zieldauer (bei max_s 180 auf 175 s begrenzt) passt das, bei 120 s nicht
    r = _js("""
const enc = async (q) => new Uint8Array(Math.round(12400 * (q / 0.3)));
const s = { mode: 'B', qam: 4, rs: 2, size: '320x240', target: 180 };
const f180 = await FMNW_DRM_TX.fitJpeg(enc, V.fitOptions(s, 180, 5));
const f120 = await FMNW_DRM_TX.fitJpeg(enc, V.fitOptions(Object.assign({}, s, { target: 120 }), 180, 5));
out({ f180: [f180.tooLong, f180.durationS], f120: f120.tooLong,
      min: FMNW_DRM_TX.estimateDuration(12400, V.profile(s), 2) });""")
    assert r["min"] <= 175
    assert r["f180"][0] is False and r["f180"][1] <= 175
    assert r["f120"] is True

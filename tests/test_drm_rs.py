"""Reed-Solomon RS1-RS4 (drm-rs): Blockcode, Transposition, Präfix, Dateiebene.

Unabhängige Referenz: Die Festwerte BLOCK*/FILE_* stammen nicht aus unserem Encoder, sondern aus
Phil Karns rs.cpp (QSSTV utils/rs.cpp, unverändert kompiliert) und einer Transkription von
reedSolomonCoder::encode/distribute (tests/data/rs_ref.c). Neu erzeugen:
  g++ -x c++ -O1 -w -o ref tests/data/rs_ref.c <QSSTV>/src/utils/rs.cpp -I<QSSTV>/src/utils && ./ref
Eingaben: Block i = (i*37+11)&255; Datei i = ((i*7+3)^(i>>3))&255.
"""
from __future__ import annotations

import pytest

from tests.drm_js import run_drm

# --- Festwerte aus dem C-Referenzlauf ---------------------------------------------------------

BLOCK1 = (
    "09363d380387eba34f6f7c6d12360337133d949db6c2c77a0130b2a938ded0"
)

BLOCK2 = (
    "6d95396ea3ea6462408fa174bc90e3e2ba4bf3b5fe1ffc846d0b72b66f2ba9f4546156a120d7ba737bd95be9436012ea"
    "8999b1eb6c3fa780bcfccd1980fa44"
)

BLOCK3 = (
    "85bd7c592fcf5f4c24d22eeef04da150cab7ab774c502feac274ea77a3d2cc83f40246ba6752ded1205d043ab087b80a"
    "23c180dbecb9aed855fb3b994002a3fe0d858c3c3f95796fa1b0c6020b466fc3c4fe80e26ae46954d307b07c563f58"
)

BLOCK4 = (
    "58f572fa84b298c924e5e67068c4d089e7e49fffaa616f41f3df1a09d10560a6dd9f98f0ae90f66256a37f5314e9b092"
    "4690335c6dc164dd71f1e620719c1ae481c56fad35646a2d1e8a9bb624afdd6b426f7f0eeae974102181f16d82a5cf07"
    "bf9efc171f74e5cf72809f262be934beffb28208e0af79b7054e0940d70c90"
)

FILE_RS2_300 = (
    "5405020e00376a3070396722002b035b0a52114918401f47267e2d75346c3a62439b48905189568e5f8764bc6db571a9"
    "78a083db8ad28dd594cc9fc7a6fea8f0b1e9bae2c31bc41ccd15d60edf07e73fee36f52dfc24fb23025a095110481e46"
    "277f2c74356d326a3b6340984991558d5c8467bf6eb669b170a87ba382da8cd495cd9ec6a7ffa0f8a9f1b2eabbe3cb23"
    "c22ad931d038d73fee06e50dfc14f21a0b63006819711e76177f2c44254d395130584ba342aa45ad5cb457bf6e866088"
    "7991729a8be38ce485ed9ef697ffafc7a6cebdd5b4dcb3dbca22c129d830d63eef07e40cfd15fa00f300080001001d00"
    "14002f0026002100380033004a0044005d0056006f00680061007a00730093009a00810088008f00b600bd00a400aa00"
    "d300d800c100c600cf00f400fd00e100e80013001a001d0004000f003600380021002a00530054005d0046004f007700"
    "7e0065006c006b009200990080008e00b700bc00a500a200ab00d000d900c500cc00f700fe00f900e000eb0012001c00"
    "9aa5a2f65e1a697ff24910741a3e73a0ffa35da75bb2804dbc7f1a7996f6f6598b2f552b77a3f00b88110b4781b3a8ff"
    "0c6f9d64117587f0edb24f424200b46cec7b2c1f42442b55632f7e824b05ab43211a952c1b433e28a858f1770f432451"
    "55e2f95316f08284afb043805b5dfe36e594124140fedfe7dbed801faab7"
)

FILE_RS1_220 = (
    "04e902e2001b6a0070006700000003000a00110018001f0026002d0034003a0043004800510056005f0064006d007100"
    "780083008a008d0094009f00a600a800b100ba00c300c400cd00d600df00e700ee00f500fc00fb000200090010001e00"
    "27002c00350032003b004000490055005c0067006e00690070007b0082008c0095009e00a700a000a900b200bb00cb00"
    "c200d900d000d700ee00e500fc00f2000b00000019001e0017002c002500390030004b00420045005c0057006e006000"
    "790072008b008c0085009e009700af00a600bd00b400b300ca00c100d800d600ef00e400fd00fa00f300080001001d00"
    "14002f0026002100380033004a0044005d0056006f00680061007a00730093009a00810088008f00b600bd00a400aa00"
    "d300d800c100c600cf00f400fd00e100e80013001a001d0004000f003600380021002a00530054005d0046004f007700"
    "7e0065006c006b009200990080008e00b700bc00a500a200ab00d000d900c500cc00f700fe00f900e000eb0012001c00"
    "05000e0037003000390022002b005b0052004900400047007e0075006c0062009b00900089008e008700bc00b500a900"
    "a000db00d200d500cc00c700fe00f00002e9f01d1df31a04a00417a4a8a3b3e16821f1502c6db663ff22458631fbefab"
    "2ef59664820126a8a8a46b3612a569b150d494e107405f1bf133c55912ea"
)

FILE_RS4_400 = (
    "705dcd7d0456c676006fff4f7068f8486e61f141677aea5a0073e353039323b30a9a2aba118131a1188838a81f8f3faf"
    "26b606962dbd0d9d34a414843aaa1a8a43d363f348d868f851c171e156c676e65fcf7fef64f444d46dfd4ddd71e15100"
    "78e858008313a3008a1aaa008d1dad009404b4009f0fbf00a6368600a8388800b1219100ba2a9a00c353e300c454e400"
    "cd5ded00d646f600df4fff00e777c700ee7ece00f565d500fc6cdc00fb6bdb000292220009992900108030001e8e3e00"
    "27b707002cbc0c0035a5150032a212003bab1b0040d0600049d9690055c575005ccc7c0067f747006efe4e0069f94900"
    "70e050007beb5b008212a2008c1cac009505b5009e0ebe00a7378700a0308000a9398900b2229200bb2b9b00cb5beb00"
    "c252e200d949f900d040f000d747f700ee7ece00e575c500fc6cdc00f262d2000b9b2b0000902000198939001e8e3e00"
    "178737002cbc0c0025b5050039a9190030a010004bdb6b0042d2620045d565005ccc7c0057c777006efe4e0060f04000"
    "79e9590072e252008b1bab008c1cac008515a5009e0ebe009707b700af3f8f00a6368600bd2d9d00b4249400b3239300"
    "ca5aea00c151e100d848f800d646f600ef7fcf00e474c400fd6ddd00fa6ada00f363d30008982800019121001d8d3d00"
    "148434002fbf0f0026b6060021b1010038a8180033a313004ada6a0044d46400d66168644f9dd034f40d0869a2302b2b"
    "f9cd8c05f93d7a484bbc6e79cfe1dfa5e48bbc261e051a3dea0b4fb95b1d5468426d311199cf697ab1a133e62217ac65"
    "5db41adc2b78ba0baa78ed0790748133515e6cbbc5039575962104e29001febcaa3c6868d0f54166817c8679993736ec"
    "b02c7b1a283626b51271537b66ebad13e3fa408307446cefd905d159a4bfe9181a50cf72c7ed4d807933c180d0beb993"
    "13e0b6e6cf953c53b268a57ad0e13ea31082dc97bbe05bc30533c273cb645c31c65ef21b54eb5afecb0c9bb181cd65c9"
    "5e88998196a8f8c94397d7b72a5350986fbbac6233d40c4f5d26e52e6722f4614aef699223eb2f652dee7ae6f8768071"
    "9fd144437121d6dc8e2b4892a4ed863f6373e2040a50e1b9639efc3e357607d98e92dd542ef779d225b962a59cc3fa50"
    "f8d87e101cfe688159ea89d734713fbd0d75aa433729cd6be9c39059fa2f95b3082dd3841a7fdf83010e8ed20b41f5c3"
    "6e21a70d23a3e3ea8a9689a236fa46c48c4296950c78f3b88cdd1c443628f77923cc336778a6b84e6ed9a3baaf7b99df"
    "fae18ac14e7639b2c6a803ee09c22f1d1858417c51c9bab45b131055c94dc463b1bac962332afc8c143620a8b6ec5e28"
    "e76e2bc3ea20cd57c2030ae35bbd69232aa30e939fcc39496b514c4c4721db5e21c9f9e3da859555054c9daae92841fc"
    "92fd0c3b2c659a5366692cdc"
)

PRELUDE = """
const R = FMNW_DRM_RSC;
let seed = 123456789;
const u32 = () => { seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0; return seed; };
const rnd = (n) => { const b = new Uint8Array(n); for (let i = 0; i < n; i++) b[i] = u32() >>> 24; return b; };
const shuffle = (n) => { const a = Array.from({length: n}, (_, i) => i);
  for (let i = n - 1; i > 0; i--) { const j = u32() % (i + 1); const t = a[i]; a[i] = a[j]; a[j] = t; } return a; };
const fromHex = (h) => { const b = new Uint8Array(h.length / 2); for (let i = 0; i < b.length; i++) b[i] = parseInt(h.substr(2 * i, 2), 16); return b; };
const toHex = (b) => Array.from(b, (x) => (x < 16 ? '0' : '') + x.toString(16)).join('');
const eq = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);
"""


def test_constants():
    r = run_drm(PRELUDE + "out(R.RS_K);")
    assert r == {"1": 224, "2": 192, "3": 160, "4": 128}


def test_syndromes_zero():
    # Jedes Codewort hat an alpha^1 ... alpha^(255-k) den Wert 0 (Wurzeln B0=1, PRIM=1, GF 0x11D).
    r = run_drm(PRELUDE + """
    const exp = new Uint8Array(512), lg = new Uint8Array(256);
    for (let i = 0, x = 1; i < 255; i++) { exp[i] = x; lg[x] = i; x <<= 1; if (x & 256) x ^= 0x11D; }
    for (let i = 255; i < 512; i++) exp[i] = exp[i - 255];
    const res = [];
    for (const lvl of [1, 2, 3, 4]) {
      const k = R.RS_K[lvl], cw = R.rsEncodeBlock(rnd(k), k);
      let worst = 0;
      for (let s = 1; s <= 255 - k; s++) {
        // Karns Konvention: Feldindex j ist der Koeffizient von x^j (cw[0] niedrigster Grad)
        let acc = 0;
        for (let j = 0; j < 255; j++) if (cw[j]) acc ^= exp[(lg[cw[j]] + s * j) % 255];
        worst |= acc;
      }
      res.push([k, cw.length, worst]);
    }
    out(res);""")
    assert r == [[224, 255, 0], [192, 255, 0], [160, 255, 0], [128, 255, 0]]


def test_block_systematic():
    r = run_drm(PRELUDE + """
    const d = rnd(192), cw = R.rsEncodeBlock(d, 192);
    out(eq(cw.subarray(0, 192), d));""")
    assert r is True


@pytest.mark.parametrize("lvl,name", [(1, "BLOCK1"), (2, "BLOCK2"), (3, "BLOCK3"), (4, "BLOCK4")])
def test_known_answer_block(lvl, name):
    par = globals()[name]
    r = run_drm(PRELUDE + """
    const k = R.RS_K[%d], d = new Uint8Array(k);
    for (let i = 0; i < k; i++) d[i] = (i * 37 + 11) & 255;
    out(toHex(R.rsEncodeBlock(d, k).subarray(k)));""" % lvl)
    assert r == par


def test_known_answer_block_decode():
    # Aus Karns Encoder stammendes Codewort, 63 Erasures (RS2) -> Daten zurück.
    r = run_drm(PRELUDE + """
    const k = 192, d = new Uint8Array(k);
    for (let i = 0; i < k; i++) d[i] = (i * 37 + 11) & 255;
    const cw = new Uint8Array(255); cw.set(d); cw.set(fromHex('%s'), k);
    const pos = shuffle(255).slice(0, 63); for (const p of pos) cw[p] = 0;
    const res = R.rsDecodeBlock(cw, k, pos);
    out([res.ok, eq(res.data, d)]);""" % BLOCK2)
    assert r == [True, True]


@pytest.mark.parametrize("lvl,name,size,ext", [
    (2, "FILE_RS2_300", 300, "jpg"), (1, "FILE_RS1_220", 220, "jpg"), (4, "FILE_RS4_400", 400, "png")])
def test_known_answer_file(lvl, name, size, ext):
    fixture = globals()[name]
    r = run_drm(PRELUDE + """
    const src = new Uint8Array(%d);
    for (let i = 0; i < src.length; i++) src[i] = ((i * 7 + 3) ^ (i >> 3)) & 255;
    const enc = R.rsEncodeFile(src, %d, '%s');
    const ref = fromHex('%s');
    // Dekodieren der C-Datei: erstes Segment (20 Byte) fehlt
    const body = ref.slice(); body.fill(0, 0, 20);
    const dec = R.rsDecodeFile(body, %d, {segSize: 20, missing: [0]});
    out([toHex(enc) === '%s', dec.ok, dec.ok && eq(dec.bytes, src), dec.ok && dec.ext]);"""
                % (size, lvl, ext, fixture, lvl, fixture))
    assert r == [True, True, True, ext]


def test_erasure_limit():
    r = run_drm(PRELUDE + """
    const res = {};
    for (const lvl of [1, 2, 3, 4]) {
      const k = R.RS_K[lvl], par = 255 - k, d = rnd(k), cw0 = R.rsEncodeBlock(d, k);
      for (const n of [par, par + 1]) {
        const cw = cw0.slice(), pos = shuffle(255).slice(0, n);
        for (const p of pos) cw[p] = u32() >>> 24;
        const x = R.rsDecodeBlock(cw, k, pos);
        res[lvl + ':' + n] = [x.ok, x.ok ? eq(x.data, d) : null];
      }
    }
    out(res);""")
    assert r == {"1:31": [True, True], "1:32": [False, None], "2:63": [True, True], "2:64": [False, None],
                 "3:95": [True, True], "3:96": [False, None], "4:127": [True, True], "4:128": [False, None]}


def test_prefix():
    r = run_drm(PRELUDE + """
    const enc = R.rsEncodeFile(rnd(1000), 2, 'jpg');
    const bep = 6; // ceil(1007/192)
    // Byte p = j*bep + i ist Byte j von Codewort i, das Präfix sind die Bytes 0..6 von Codewort 0
    const pre = []; for (let j = 0; j < 7; j++) pre.push(enc[j * bep]);
    out([enc.length, pre]);""")
    assert r == [6 * 255, [152, 6, 0, 0x6A, 0x70, 0x67, 0]]


def test_file_loss():
    # 20000 Byte, RS2 -> bep = 105 Codewörter; Segmente zu 116 Byte (> bep) treffen je Codewort 1-2 Byte,
    # tolerierbar sind daher etwa 22 % (63 Erasures / 1,1 Byte je Segment / 255), nicht 25 %.
    # Gemessen über 200 Zufallsziehungen: 20 % immer gut, 22 % 199 von 200, 25 % nie.
    r = run_drm(PRELUDE + """
    const src = rnd(20000), enc = R.rsEncodeFile(src, 2, 'jpg'), seg = 116;
    const nSeg = Math.ceil(enc.length / seg);
    const lose = (frac, sd) => {
      seed = sd; const miss = shuffle(nSeg).slice(0, Math.floor(nSeg * frac));
      const body = enc.slice(); for (const s of miss) body.fill(0, s * seg, Math.min(enc.length, (s + 1) * seg));
      return R.rsDecodeFile(body, 2, {segSize: seg, missing: miss});
    };
    const good = [1, 2, 3, 4, 5].map((sd) => { const a = lose(0.20, sd); return a.ok && eq(a.bytes, src) && a.ext === 'jpg'; });
    out([nSeg, good, lose(0.30, 1).ok, lose(0.30, 2).ok]);""")
    assert r == [231, [True] * 5, False, False]


def test_file_loss_quarter_large():
    # Bei Segmenten <= bep trifft jedes Segment höchstens 1 Byte je Codewort; dann gilt die Parität/255-Grenze.
    # Gleichmäßig jedes 5. Segment (20 %) ist sicher, jedes 3. (33 %) nicht.
    r = run_drm(PRELUDE + """
    const src = rnd(40000), enc = R.rsEncodeFile(src, 2, 'jpg'), seg = 116;   // bep = 209 > 116
    const nSeg = Math.ceil(enc.length / seg);
    const lose = (step) => { const miss = []; for (let s = 0; s < nSeg; s += step) miss.push(s);
      const body = enc.slice(); for (const s of miss) body.fill(0, s * seg, Math.min(enc.length, (s + 1) * seg));
      return R.rsDecodeFile(body, 2, {segSize: seg, missing: miss}); };
    const a = lose(5), b = lose(3);
    out([a.ok && eq(a.bytes, src), b.ok]);""")
    assert r == [True, False]


def test_boundary_sizes():
    # Review Focus 3: size mod k nahe k-7. Nach rsSafeSize aufgefüllt kommt die Datei verlustfrei zurück.
    r = run_drm(PRELUDE + """
    const bad = [];
    for (const lvl of [1, 2, 3, 4]) {
      const k = R.RS_K[lvl];
      for (const rr of [0, 1, k - 8, k - 7, k - 6, k - 1]) {
        const size = 3 * k + rr, src = rnd(size), pad = R.rsSafeSize(size, lvl);
        const padded = new Uint8Array(size + pad); padded.set(src);
        for (let i = size; i < padded.length; i++) padded[i] = 0xAA;
        const enc = R.rsEncodeFile(padded, lvl, 'jpg');
        const dec = R.rsDecodeFile(enc, lvl, {segSize: 116, missing: []});
        const m = padded.length % k;
        const ok = dec.ok && eq(dec.bytes, padded) && eq(dec.bytes.subarray(0, size), src) && m >= k - 127 && m <= k - 7;
        if (!ok) bad.push([lvl, rr, pad, dec.ok, dec.ok && dec.bytes.length]);
      }
    }
    out(bad);""")
    assert r == []


def test_safe_size_values():
    # RS2 (k = 192): Fenster r' in [65, 185]
    r = run_drm(PRELUDE + """
    out([R.rsSafeSize(3 * 192, 2), R.rsSafeSize(3 * 192 + 1, 2), R.rsSafeSize(3 * 192 + 64, 2),
         R.rsSafeSize(3 * 192 + 65, 2), R.rsSafeSize(3 * 192 + 185, 2), R.rsSafeSize(3 * 192 + 186, 2),
         R.rsSafeSize(3 * 192 + 191, 2), R.rsSafeSize(0, 4)]);""")
    assert r == [65, 64, 1, 0, 0, 71, 66, 1]


def test_safe_size_window_minimal():
    # Für jede Größe 0..3k und alle Stufen: size' >= size, 7 <= k - size' mod k <= 127, size' minimal.
    r = run_drm(PRELUDE + """
    const bad = [];
    for (const lvl of [1, 2, 3, 4]) {
      const k = R.RS_K[lvl];
      for (let size = 0; size <= 3 * k; size++) {
        const pad = R.rsSafeSize(size, lvl), s2 = size + pad;
        const win = (n) => { const b0 = k - (n % k); return b0 >= 7 && b0 <= 127; };
        let minimal = true;
        for (let n = size; n < s2; n++) if (win(n)) { minimal = false; break; }
        if (!(pad >= 0 && win(s2) && minimal)) bad.push([lvl, size, pad]);
      }
    }
    out(bad);""")
    assert r == []


def _qsstv_size(byte0, bep, k, signed_char):
    """QSSTV reedsolomoncoder.cpp:158-169 mit expliziter char-Semantik (Python-Transkription, kein C-Lauf)."""
    b = byte0 - 256 if signed_char and byte0 >= 128 else byte0
    coded = bep * k - b                      # Z. 158
    return min(coded, bep * k - 7)           # right(len-7).left(coded) (Z. 168-169)


def test_qsstv_reads_padded_size_exactly():
    # Mit rsSafeSize aufgefüllte Dateien liest QSSTV auf x86 (signed char) und ARM (unsigned char) exakt.
    # Gegenprobe: ohne Auffüllung liefert QSSTV bei size mod k > k-7 und auf x86 bei Byte0 >= 128 Nullbytes zu viel.
    r = run_drm(PRELUDE + """
    const res = [];
    for (const lvl of [1, 2, 3, 4]) {
      const k = R.RS_K[lvl];
      for (let size = 0; size <= 3 * k; size++) {
        const p = R.rsSafeSize(size, lvl), s2 = size + p;
        const enc = R.rsEncodeFile(new Uint8Array(s2), lvl, 'jpg');
        const bep = Math.ceil(enc.length / 255);
        // Präfix: Byte j von Codewort 0 steht an Position j*bep
        res.push([lvl, size, p, enc[0], enc[bep] + 256 * enc[2 * bep], bep, enc.length]);
      }
    }
    out(res);""")
    assert r
    for lvl, size, pad, byte0, bep_p, bep, enclen in r:
        k = {1: 224, 2: 192, 3: 160, 4: 128}[lvl]
        s2 = size + pad
        assert bep_p == bep and enclen == bep * 255
        for signed in (True, False):
            assert _qsstv_size(byte0, bep, k, signed) == s2, (lvl, size, s2, signed)
    # Gegenprobe: unser Auffüllen ist nötig (Größe k*3 ohne Auffüllen wird auf x86 falsch gelesen)
    k = 192
    assert _qsstv_size(192, 4, k, True) != 3 * k
    assert _qsstv_size(192, 4, k, False) == 3 * k


def test_encode_refuses_oversize():
    r = run_drm(PRELUDE + """
    let msg = null;
    try { R.rsEncodeFile(new Uint8Array(0xFFFF * 128 + 1), 4, 'jpg'); } catch (e) { msg = e.name; }
    out(msg);""")
    assert r == "RangeError"


def test_unpadded_sizes_exact():
    # Unser Decoder liest auch Dateien von Sendern ohne Auffüllung exakt (Größe aus Byte 0 und bep).
    r = run_drm(PRELUDE + """
    const bad = [];
    for (const lvl of [1, 2, 3, 4]) {
      const k = R.RS_K[lvl];
      for (let rr = 0; rr < k; rr++) {
        const size = 2 * k + rr, src = rnd(size);
        const dec = R.rsDecodeFile(R.rsEncodeFile(src, lvl, 'jp2'), lvl, {segSize: 100, missing: []});
        if (!(dec.ok && eq(dec.bytes, src) && dec.ext === 'jp2')) bad.push([lvl, size]);
      }
    }
    for (const size of [0, 1, 50]) {
      const src = rnd(size), dec = R.rsDecodeFile(R.rsEncodeFile(src, 2, 'png'), 2, {segSize: 100, missing: []});
      if (!(dec.ok && eq(dec.bytes, src))) bad.push([2, size]);
    }
    out(bad);""")
    assert r == []


def test_corrupt_prefix_rejected():
    r = run_drm(PRELUDE + """
    const enc = R.rsEncodeFile(rnd(1000), 2, 'jpg');
    const longer = new Uint8Array(enc.length + 255); longer.set(enc);
    out([R.rsDecodeFile(longer, 2, {segSize: 100, missing: []}).ok,
         R.rsDecodeFile(new Uint8Array(0), 2, {segSize: 100, missing: []}).ok]);""")
    assert r == [False, False]


def test_decode_speed_30k():
    r = run_drm(PRELUDE + """
    const src = rnd(30000), enc = R.rsEncodeFile(src, 2, 'jpg'), seg = 116;
    const nSeg = Math.ceil(enc.length / seg);
    seed = 7; const miss = shuffle(nSeg).slice(0, Math.floor(nSeg * 0.2));
    const body = enc.slice(); for (const s of miss) body.fill(0, s * seg, Math.min(enc.length, (s + 1) * seg));
    const t0 = Date.now(), dec = R.rsDecodeFile(body, 2, {segSize: seg, missing: miss}), ms = Date.now() - t0;
    out([dec.ok, dec.ok && eq(dec.bytes, src), ms]);""")
    assert r[0] and r[1]
    assert r[2] < 1000, r[2]
    print("30 kB Decodierung mit 20 %% Verlust: %d ms" % r[2])

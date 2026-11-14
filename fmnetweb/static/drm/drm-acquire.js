/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – EasyPal/HamDRM: Akquisition (Modus, Symboltakt, Abtastratenabweichung, Frequenzablage, Bandbreite, Rahmen).
 * Vorlage: neu nach van de Beek/Sandell/Börjesson 1997 (ML-Schätzer über die Schutzlücke) und ETSI ES 201 980 §8 (Piloten);
 *   QSSTV drmrx/getmode.cpp, getfoffsint.cpp, getsymbolidx.cpp, demodulator.cpp nur als Spezifikation gelesen
 *   (Ablauf, Fensterlänge 20 Symbole, Musterdurchlauf über alle Bins). Kein QSSTV-Code übernommen.
 * Eingang: komplexes 12-kHz-Signal (CArray) in beliebigen Brocken. Versuche liegen auf festen absoluten Positionen
 * (alle HOP Samples), das Ergebnis hängt deshalb nicht von der Brockengröße ab. */
(function (root) {
  'use strict';

  const T = () => root.FMNW_DRM_TABLES, FFT = () => root.FMNW_DRM_FFT;

  const FS = 12000;
  const NS = 20;                 // Symbole je Versuch (Schritt 1, wie QSSTV getmode)
  const HOP = 1000;              // Abstand der Versuche in Samples; kein Vielfaches von Ts, die Lage wandert mit
  const MODE_IDS = ['A', 'B', 'E'];

  // Schwellen. Gemessen (tools/drm-acq-measure.py) über alle 6 Modus/SO und die Kanäle ideal, AWGN 0–10 dB,
  // Opus sstv/voice, PLC 2/10 %, ±1000 ppm (kleinste Werte der 864 erfolgreichen Versuche) gegen alle 24 analogen
  // SSTV-Modi (sauber, AWGN 20 dB, Opus voice), 60 s Rauschen, synthetische Sprache und Pilottöne (größte Werte):
  //   Schutzlücke κ (1):           Signal ab 0,51; Rauschen bis 0,20, Sprache 0,24, SSTV bis 0,76 (mp115, pd180)
  //   Struktur je Symbol q30 (1b): Signal ab 0,27; SSTV bis 0,23 bei kleinem κ, bis 0,03 bei κ ≥ 0,30 (sauber,
  //                                AWGN 20 dB, Opus voice ohne Verlust); Rauschen bis 0,18
  //   Frequenzpiloten ab 0,59 · Flachheit ab 0,88 · Zeitreferenz ab 0,62 · quality ab 0,94 (Signal).
  // SSTV trennen κ und q30 nur gemeinsam (keines allein). Engste gemessene Ecken (Opus voice mit 2–5 % PLC):
  // pd160 κ 0,293 / q30 0,101 (Review), pd180 κ 0,239 / q30 0,165 bzw. κ 0,239 / q30 0,100 – je 80–98 % einer
  // Schwelle bei Abstand zur anderen. TH_SYM liegt deshalb bei 0,16, etwa geometrisch zwischen dieser Ecke (0,10)
  // und dem Signal (0,27). Rauschen trennt κ. Die Pilotstufen dahinter sind zweite Linie: Ohne Stufe 1 und mit
  // quality-Schwelle 0,60 ließen sie auf 60 s Rauschen bis zu 4 Ergebnisse durch; mit Flachheit und 0,85 keines,
  // aber Rauschen erreicht quality 0,70.
  const TH_GUARD = 0.30;         // Kontrast der gefalteten Schutzlücken-Korrelation (Spitze minus Boden)
  const TH_GUARD_RATIO = 1.5;    // bester Modus gegen zweitbesten
  const TH_SYM = 0.16;           // Kontrast je Symbol (Schritt 1b), erreicht von mindestens NS_MIN Symbolen
  const NS_MIN = 14;             // Symbole mit Struktur, die ein Versuch mindestens braucht
  const TH_FREQ = 0.55;          // Kohärenz jedes der drei Frequenzpiloten über die Symbole
  const TH_FLAT = 0.35;          // Median/Mittel der Bin-Leistungen im Nutzband (Schritt 4)
  const TH_TREF = 0.55;          // Korrelation mit der Zeitreferenz (Symbol 0)
  const TH_TREF_GAP = 0.15;      // Abstand zum zweitbesten Symbolindex
  const TH_QUAL = 0.85;          // Kohärenz aller Piloten nach Feinzeit (quality)

  const LOCK_KEEP = 5 * FS;      // nach release(): mindestens so viele jüngste Samples puffern
  const LOCK_MAX = 60 * FS;      // nach einem Ergebnis höchstens so viele Samples puffern
  const TH_TREF_VAR = 0.05;      // Abstand der Varianten 944/950, ab dem timeRef gemeldet wird
  const spanOf = (M) => (NS + 1) * M.Ts + M.Tu;
  let WIN = 0;                   // längstes Fenster aller Modi (beim ersten Aufruf gesetzt)

  // Pilotzellen je Modus/SO/Variante und Symbol: alle Piloten (k, re, im), davon Zeit- (tk…) und Frequenzpiloten (fk…)
  const pilotCache = new Map();
  function pilots(mode, so, variant) {
    const key = mode + so + (variant.eJump ? 'j' : 'n') + variant.bTimeLast;
    let p = pilotCache.get(key);
    if (p) return p;
    const t = T(), map = t.buildCellMap(mode, so, variant), C = t.CELL, rows = [];
    for (let s = 0; s < map.nSym; s++) {
      const k = [], re = [], im = [], tk = [], tre = [], tim = [], fk = [], fre = [], fim = [];
      for (let kk = map.kmin; kk <= map.kmax; kk++) {
        const i = s * map.nCar + (kk - map.kmin), ty = map.type[i];
        if (ty !== C.GAIN && ty !== C.TIME && ty !== C.FREQ) continue;
        k.push(kk); re.push(map.pilot[2 * i]); im.push(map.pilot[2 * i + 1]);
        if (ty === C.TIME) { tk.push(kk); tre.push(map.pilot[2 * i]); tim.push(map.pilot[2 * i + 1]); }
        if (ty === C.FREQ) { fk.push(kk); fre.push(map.pilot[2 * i]); fim.push(map.pilot[2 * i + 1]); }
      }
      rows.push({ k: k, re: re, im: im, tk: tk, tre: tre, tim: tim, fk: fk, fre: fre, fim: fim });
    }
    p = { rows: rows, nSym: map.nSym };
    pilotCache.set(key, p);
    return p;
  }

  // Gewichtete kleinste Quadrate y = a + b·x (Gewichte ws, sonst 1) mit einer Runde Ausreißerentfernung (|Rest| > lim).
  function linfit(xs, ys, lim, ws) {
    const use = xs.map(() => true), w = (i) => (ws ? ws[i] : 1);
    let a = 0, b = 0;
    for (let round = 0; round < 2; round++) {
      let n = 0, sw = 0, sx = 0, sy = 0, sxx = 0, sxy = 0;
      for (let i = 0; i < xs.length; i++) {
        if (!use[i]) continue;
        const v = w(i);
        n++; sw += v; sx += v * xs[i]; sy += v * ys[i]; sxx += v * xs[i] * xs[i]; sxy += v * xs[i] * ys[i];
      }
      const d = sw * sxx - sx * sx;
      if (n < 3 || !(d > 0)) return null;
      b = (sw * sxy - sx * sy) / d; a = (sy - b * sx) / sw;
      if (round === 0) {
        let kept = 0;
        for (let i = 0; i < xs.length; i++) { use[i] = Math.abs(ys[i] - a - b * xs[i]) <= lim; if (use[i]) kept++; }
        if (kept < Math.max(3, xs.length * 0.6)) return null;
      }
    }
    return { a: a, b: b };
  }

  // Parabel durch drei Punkte: Lage des Extremums relativ zum mittleren Punkt (−0,5 … 0,5)
  function parab(ym, y0, yp) {
    const d = ym - 2 * y0 + yp;
    if (d >= 0) return 0;
    return Math.max(-0.5, Math.min(0.5, 0.5 * (ym - yp) / d));
  }

  // Schritt 1b, Struktur je Symbol. Kennzeichen von OFDM mit zyklischer Schutzlücke: In jedem einzelnen Symbol ist
  // r(n) mit r(n+Tu) innerhalb der Schutzlücke korreliert und außerhalb unkorreliert, und zwar auf dem gemeinsamen
  // Symbolraster. Kontrast c_s = Spitze von |γ|/Φ (±Tg/4 um das Raster) minus Mittel über den Bereich "aus"
  // (Fensteranfänge, deren Tg-Fenster die Korrelationsdichte [gs, gs+Tg+Tg/4] nicht berührt, Rand 2).
  // SSTV und Sprache haben lange Abschnitte mit stetiger Frequenz: Dort ist |γ|/Φ überall hoch, c_s ≈ 0.
  function structure(M, fb, gr, gi, ph) {
    const Ts = M.Ts, Tg = M.Tg, R = Tg >> 2, nTh = NS * Ts;
    const hw = Math.floor((Ts - 2 * Tg - R) / 2) - 2, mid = Math.round(Ts / 2 + R / 2);
    const lr = (t) => Math.hypot(gr[t], gi[t]) / (ph[t] + 1e-30);
    const cs = [];
    for (let s = 0; s < NS; s++) {
      const c = fb + s * Ts;
      let pk = 0;
      for (let t = Math.max(0, c - (Tg >> 2)); t <= Math.min(nTh - 1, c + (Tg >> 2)); t++) pk = Math.max(pk, lr(t));
      // "aus"-Bereich nach der Spitze, am Fensterende der davor liegende
      let base = c + mid;
      if (base + hw > nTh - 1) base = c - Ts + mid;
      let o = 0, n = 0;
      for (let d = -hw; d <= hw; d++) { const t = base + d; if (t >= 0 && t < nTh) { o += lr(t); n++; } }
      cs.push(pk - (n ? o / n : 0));
    }
    const srt = cs.slice().sort((p, q) => p - q);
    return { cs: cs, q30: srt[NS - NS_MIN], cMed: srt[NS >> 1] };   // q30: 14.-größter Kontrast
  }

  /* Acquirer({maxPpm = 1000}): .push(cplx) -> AcqResult | null, .reset(), .since(idx) -> CArray, .release(idx),
   * .bufferStart().
   * AcqResult: {mode, so, t0, ppm, dcHz, timeRef, quality, eJump}
   *   t0      absoluter Index (12 kHz, Float, gezählt ab dem ersten Sample nach reset) des Beginns der Schutzlücke von
   *           Symbol 0 eines Rahmens (des ersten im Suchfenster; es liegt höchstens 0,6 s vor dem Ende des Brockens)
   *   ppm     Sendertakt schneller als unserer (positiv: Symbole kürzer); |ppm| > maxPpm ergibt kein Ergebnis
   *   dcHz    Lage des DC-Trägers (Soll 350 Hz); timeRef 944|950 nur in Modus B bei klarem Abstand der Varianten,
   *           sonst null (praktisch immer null, die Varianten unterscheiden sich um 2° an einem Träger)
   *   quality Kohärenz aller Piloten nach Feinzeit (0…1), eJump: Phasensprung der Frequenzpiloten (nur Modus E gemessen)
   * Nach einem Ergebnis sucht der Acquirer nicht mehr (push gibt null) bis reset(), puffert aber weiter; Vertrag
   * bei since()/release() weiter unten. */
  function Acquirer(opts) {
    const o = opts || {};
    this.maxPpm = o.maxPpm === undefined ? 1000 : o.maxPpm;
    if (!WIN) { const t = T(); for (const m of MODE_IDS) WIN = Math.max(WIN, spanOf(t.MODES[m])); }
    this.reset();
  }

  Acquirer.prototype.reset = function () {
    this._buf = new Float32Array(2 * 4 * WIN);
    this._base = 0;          // absoluter Index von _buf[0]
    this._total = 0;         // empfangene Samples (absolut)
    this._next = WIN;        // absolutes Ende des nächsten Versuchs
    this._locked = null;
    this._pin = Infinity;    // nach einem Ergebnis: floor(t0), bis release()
    this._first = false;
    this._scr = {};
    this.diag = null;        // Messwerte des letzten Versuchs (für Tests und Messungen)
  };

  // Puffer: [base, total). Ohne Ergebnis wird verworfen, was das nächste Fenster nicht braucht. Nach einem Ergebnis
  // ("gesperrt") bleibt alles ab _pin (= floor(t0), bis release()) und mindestens die jüngsten LOCK_KEEP Samples;
  // ab _pin aber nur die jüngsten LOCK_MAX (ältere fallen dann trotz _pin heraus). Kompaktiert wird erst, wenn der
  // verwerfbare Teil mindestens LOCK_KEEP groß ist (amortisiert, kein Kopieren von 5 s je kleinem Brocken); der
  // Puffer kann deshalb vorübergehend bis LOCK_MAX + LOCK_KEEP Samples halten.
  Acquirer.prototype._append = function (c, off, n) {
    if (n <= 0) return;
    const used = this._total - this._base, end = this._total + n;
    let keepFrom;
    if (this._locked) {
      keepFrom = Math.min(this._pin, end - LOCK_KEEP);
      if (!this._first) keepFrom = Math.max(keepFrom, end - LOCK_MAX);  // der sperrende Brocken bleibt ganz
      keepFrom = Math.max(this._base, keepFrom);
      if (keepFrom - this._base < LOCK_KEEP && 2 * (used + n) <= this._buf.length) keepFrom = this._base;
    } else {
      keepFrom = 2 * (used + n) > this._buf.length ? Math.max(this._base, Math.min(this._total, this._next - WIN))
        : this._base;
    }
    const dropOld = Math.min(keepFrom, this._total) - this._base;      // aus dem Puffer
    const skipNew = Math.max(0, keepFrom - this._total);               // vom Anfang des neuen Brockens
    const nu = used - dropOld + n - skipNew;
    if (dropOld > 0 || 2 * nu > this._buf.length) {
      let buf = this._buf;
      if (2 * nu > buf.length) buf = new Float32Array(2 * Math.max(2 * nu, 4 * WIN));
      if (buf === this._buf) buf.copyWithin(0, 2 * dropOld, 2 * used);
      else buf.set(this._buf.subarray(2 * dropOld, 2 * used), 0);
      this._buf = buf; this._base = keepFrom;
    }
    this._buf.set(c.subarray(2 * (off + skipNew), 2 * (off + n)), 2 * (used - dropOld));
    this._total = end;
  };

  // Absoluter Index des ältesten gepufferten Samples (since() liefert nie Älteres).
  Acquirer.prototype.bufferStart = function () { return this._base; };

  // Vertrag nach einem Ergebnis r (push gibt danach null bis reset()):
  //  - Der sperrende Brocken wird ganz gepuffert; since(r.t0) liefert alle Samples ab floor(r.t0) bis zum Ende des
  //    letzten Brockens, gleich wie lang der Brocken war.
  //  - Weitere Brocken werden angehängt. Samples ab floor(r.t0) bleiben erhalten, bis release() gerufen wird oder
  //    seit floor(r.t0) mehr als LOCK_MAX (60 s) angekommen sind; dann gehen die ältesten verloren, mindestens die
  //    jüngsten LOCK_MAX bleiben (bufferStart() zeigt, ab wo).
  //  - release(idx): Samples vor idx werden nicht mehr gebraucht; behalten werden dann mindestens die jüngsten
  //    LOCK_KEEP (5 s).
  Acquirer.prototype.release = function (idx) {
    this._pin = idx === undefined ? Infinity : Math.max(this._pin, Math.floor(idx));
  };

  Acquirer.prototype.since = function (idx) {
    const from = Math.max(this._base, Math.min(this._total, Math.floor(idx)));
    return this._buf.slice(2 * (from - this._base), 2 * (this._total - this._base));
  };

  Acquirer.prototype.push = function (c) {
    if (this._locked) { this._append(c, 0, c.length >> 1); return null; }
    const n = c.length >> 1;
    let off = 0;
    while (off < n) {
      const take = Math.min(n - off, this._next - this._total);
      this._append(c, off, take); off += take;
      if (this._total === this._next) {
        const r = this._attempt(this._next);
        // Bei einem Ergebnis: ab floor(t0) festhalten und den ganzen Rest des Brockens anhängen
        if (r) {
          this._locked = r; this._pin = Math.floor(r.t0); this._first = true;
          this._append(c, off, n - off);
          this._first = false;
          return r;
        }
        this._next += HOP;
      }
    }
    return null;
  };

  // Schritt 1: Schutzlücken-Korrelation eines Modus über NS Symbole am Fensterende e.
  Acquirer.prototype._guard = function (mode, e) {
    const M = T().MODES[mode], Tu = M.Tu, Tg = M.Tg, Ts = M.Ts, span = spanOf(M);
    const off = e - span - this._base, x = this._buf;
    const L = span - Tu, nTh = NS * Ts;
    let sc = this._scr[mode];            // Arbeitsfelder je Modus wiederverwenden (kein Müll je Versuch)
    if (!sc) {
      sc = this._scr[mode] = { cr: new Float64Array(L + 1), ci: new Float64Array(L + 1), pp: new Float64Array(L + 1),
                               gr: new Float64Array(nTh), gi: new Float64Array(nTh), ph: new Float64Array(nTh) };
    }
    const cr = sc.cr, ci = sc.ci, pp = sc.pp;
    for (let n = 0; n < L; n++) {
      const i = 2 * (off + n), j = 2 * (off + n + Tu);
      const ar = x[i], ai = x[i + 1], br = x[j], bi = x[j + 1];
      cr[n + 1] = cr[n] + ar * br + ai * bi;            // r(n)·r*(n+Tu)
      ci[n + 1] = ci[n] + ai * br - ar * bi;
      pp[n + 1] = pp[n] + 0.5 * (ar * ar + ai * ai + br * br + bi * bi);
    }
    // Symbolenergien (alle NS Symbole müssen Signal tragen)
    const es = new Float64Array(NS + 1);
    for (let s = 0; s <= NS; s++) {
      let a = 0;
      for (let n = s * Ts; n < (s + 1) * Ts; n++) { const i = 2 * (off + n); a += x[i] * x[i] + x[i + 1] * x[i + 1]; }
      es[s] = a / Ts;
    }
    const sorted = Array.from(es).sort((p, q) => p - q), med = sorted[NS >> 1];
    if (!(med > 1e-9) || sorted[0] < 0.15 * med) return { mode: mode, kappa: 0, silent: true };
    const gr = sc.gr, gi = sc.gi, ph = sc.ph;
    for (let t = 0; t < nTh; t++) {
      gr[t] = cr[t + Tg] - cr[t]; gi[t] = ci[t + Tg] - ci[t]; ph[t] = pp[t + Tg] - pp[t];
    }
    const lam = new Float64Array(Ts), Gr = new Float64Array(Ts), Gi = new Float64Array(Ts);
    for (let f = 0; f < Ts; f++) {
      let a = 0, b = 0, p = 0;
      for (let s = 0; s < NS; s++) { const t = f + s * Ts; a += gr[t]; b += gi[t]; p += ph[t]; }
      Gr[f] = a; Gi[f] = b; lam[f] = Math.sqrt(a * a + b * b) / (p + 1e-30);
    }
    const ls = Array.from(lam).sort((p, q) => p - q), nf = Math.max(1, Math.floor(0.15 * Ts));
    let floor = 0;
    for (let i = 0; i < nf; i++) floor += ls[i];
    floor /= nf;
    let fb = 0;
    for (let f = 1; f < Ts; f++) if (lam[f] > lam[fb]) fb = f;
    const st = structure(M, fb, gr, gi, ph);
    return { mode: mode, kappa: lam[fb] - floor, peak: lam[fb], phi: fb, G: [Gr[fb], Gi[fb]],
             gr: gr, gi: gi, ph: ph, off: off, start: e - span, st: st };
  };

  Acquirer.prototype._attempt = function (e) {
    const t = T(), fft = FFT().fft;
    const g = MODE_IDS.map((m) => this._guard(m, e)).sort((p, q) => q.kappa - p.kappa);
    const best = g[0], diag = { e: e, guard: g.map((x) => [x.mode, +x.kappa.toFixed(3)]) };
    this.diag = diag;
    if (best.st) diag.st = { q30: +best.st.q30.toFixed(3), cMed: +best.st.cMed.toFixed(3) };
    if (best.kappa < TH_GUARD || best.kappa < TH_GUARD_RATIO * g[1].kappa) return null;
    // Mindestens NS_MIN Symbole müssen einzeln die Struktur zeigen. Nur diese gehen in die weiteren Stufen;
    // gestörte (PLC) oder fremde Symbole (Wechsel von Modus oder Sender im Fenster) fallen heraus.
    if (best.st.q30 < TH_SYM) return null;
    const lim = Math.max(TH_SYM, 0.4 * best.st.cMed), good = best.st.cs.map((c) => c >= lim);
    diag.nGood = good.filter(Boolean).length;
    if (diag.nGood < NS_MIN) return null;
    diag.stage = 1;

    const mode = best.mode, M = t.MODES[mode], Tu = M.Tu, Tg = M.Tg, Ts = M.Ts, nTh = NS * Ts;
    // Schritt 2a: Symbolstarts einzeln (van-de-Beek-Metrik |γ| − ρΦ), Regression -> grobe Lage und Steigung
    const rho = Math.min(0.95, Math.max(0.3, best.peak));
    const met = (th) => Math.hypot(best.gr[th], best.gi[th]) - rho * best.ph[th];
    const xs = [], ys = [];
    for (let s = 0; s < NS; s++) {
      if (!good[s]) continue;
      const c = best.phi + s * Ts;
      let bt = -1, bv = -Infinity;
      for (let th = Math.max(1, c - (Tg >> 1)); th <= Math.min(nTh - 2, c + (Tg >> 1)); th++) {
        const v = met(th);
        if (v > bv) { bv = v; bt = th; }
      }
      if (bt < 0) continue;
      xs.push(s); ys.push(bt + parab(met(bt - 1), bv, met(bt + 1)));
    }
    const cf = linfit(xs, ys, Math.max(2, Tg / 8));
    if (!cf) return null;
    let slope = cf.b;
    const ppmCoarse = (Ts / slope - 1) * 1e6;
    diag.ppmCoarse = Math.round(ppmCoarse);
    if (Math.abs(ppmCoarse) > this.maxPpm + 1500) return null;

    // Schritt 2b: FFT-Fenster in der Mitte des ISI-freien Bereichs (Mitte des Korrelationsfensters),
    // Bruchteil der Frequenzablage aus der Phase der gefalteten Korrelation, dann FFT je Symbol.
    const eps = -Math.atan2(best.G[1], best.G[0]) / (2 * Math.PI);    // in Bins, (−0,5; 0,5]
    const W = [], Y = [], x = this._buf;
    const re = new Float64Array(Tu), im = new Float64Array(Tu);
    for (let s = 0; s < NS; s++) {
      if (!good[s]) continue;
      const w = Math.round(cf.a + s * slope + Tg / 2);                   // relativ zum Fensterbeginn
      if (w < 0 || w + Tu > spanOf(M)) continue;
      const wa = best.start + w;                                         // absolut
      for (let n = 0; n < Tu; n++) {
        const i = 2 * (best.off + w + n);
        let fr = (eps * (wa + n) / Tu) % 1;
        const a = -2 * Math.PI * fr, cs = Math.cos(a), sn = Math.sin(a);
        re[n] = x[i] * cs - x[i + 1] * sn; im[n] = x[i] * sn + x[i + 1] * cs;
      }
      fft(re, im, false);
      const y = new Float64Array(2 * Tu);
      for (let k = 0; k < Tu; k++) { y[2 * k] = re[k]; y[2 * k + 1] = im[k]; }
      W.push({ s: s, w: wa }); Y.push(y);
    }
    if (Y.length < NS_MIN) return null;
    const ns = Y.length;

    // Schritt 3: ganzzahlige Ablage. Kohärenz je Bin über Symbolpaare (s, s−2), das hebt auch den Sprung in E auf.
    const coh = new Float64Array(Tu);
    for (let k = 0; k < Tu; k++) {
      let a = 0, b = 0, p = 0;
      for (let i = 2; i < ns; i++) {
        if (W[i].s - W[i - 2].s !== 2) continue;
        const ur = Y[i][2 * k], ui = Y[i][2 * k + 1], vr = Y[i - 2][2 * k], vi = Y[i - 2][2 * k + 1];
        a += ur * vr + ui * vi; b += ui * vr - ur * vi; p += Math.hypot(ur, ui) * Math.hypot(vr, vi);
      }
      coh[k] = Math.hypot(a, b) / (p + 1e-30);
    }
    const fp = pilots(mode, 0, t.TX_VARIANT).rows[0].fk;               // Träger der Frequenzpiloten
    let mBest = 0, sBest = -1;
    for (let m = 0; m < Tu; m++) {
      let sc = 0;
      for (const k of fp) sc += coh[(m + k) % Tu];
      if (sc > sBest) { sBest = sc; mBest = m; }
    }
    const cmin = Math.min.apply(null, fp.map((k) => coh[(mBest + k) % Tu]));
    diag.freqCoh = +cmin.toFixed(3);
    if (cmin < TH_FREQ) return null;
    diag.stage = 3;
    const m = mBest;
    let dcBins = m + eps;
    if (dcBins > Tu / 2) dcBins -= Tu;

    // Basisband: Träger k auf Bin k (Yb_s(k) = Y_s[m+k] · e^{−j2π m w/Tu})
    const Yb = (i, k) => {
      const y = Y[i], b = ((m + k) % Tu + Tu) % Tu, ph = -2 * Math.PI * ((m * W[i].w) % Tu) / Tu;
      const c = Math.cos(ph), sn = Math.sin(ph);
      return [y[2 * b] * c - y[2 * b + 1] * sn, y[2 * b] * sn + y[2 * b + 1] * c];
    };

    // Schritt 4: Bandbreite über die Energie an der oberen Bandkante
    const kr = t.KRANGE[mode], kmin = kr[0][0], k0 = kr[0][1], k1 = kr[1][1];
    const pw = (k) => { let a = 0; for (let i = 0; i < ns; i++) { const v = Yb(i, k); a += v[0] * v[0] + v[1] * v[1]; } return a / ns; };
    const mean = (lo, hi) => { let a = 0; for (let k = lo; k <= hi; k++) a += pw(k); return a / (hi - lo + 1); };
    const eIn = mean(kmin, k0), eEdge = mean(k0 + 1, k1), eOut = mean(k1 + 2, k1 + 5);
    // Flachheit des Nutzbands (Median/Mittel der Bin-Leistungen): OFDM ist flach, Dauertöne und deren
    // Leckage (SSTV, Pilottöne) sind es nicht, obwohl ihre Bins über die Symbole kohärent sind.
    const band = [];
    for (let k = kmin; k <= k0; k++) band.push(pw(k));
    band.sort((p, q) => p - q);
    const flat = band[band.length >> 1] / (eIn + 1e-30);
    diag.flat = +flat.toFixed(3);
    if (flat < TH_FLAT) return null;
    // SO 1, wenn die Kante näher am Nutzband als am Rauschboden liegt (geometrische Mitte). Der Boden ist auf
    // 5 % des Nutzbands begrenzt, damit PLC-Reste oder Leckage bei sehr leisem Rauschen nicht als Träger zählen.
    const so = eEdge * eEdge > eIn * Math.max(eOut, 0.05 * eIn) ? 1 : 0;
    diag.so = [eIn, eEdge, eOut].map((v) => +(v / eIn).toFixed(4));

    // Basisbandzellen aller Symbole einmal ausrechnen
    const kmax = kr[so][1], B = [];
    for (let i = 0; i < ns; i++) {
      const row = new Float64Array(2 * (kmax + 1));
      for (let k = 1; k <= kmax; k++) { const v = Yb(i, k); row[2 * k] = v[0]; row[2 * k + 1] = v[1]; }
      B.push(row);
    }
    const rot = (row, k, a) => {           // Zelle k mit e^{+j2πka/Tu} (Fenster liegt a Samples vor dem Nutzteil)
      const ph = 2 * Math.PI * k * a / Tu, c = Math.cos(ph), sn = Math.sin(ph);
      return [row[2 * k] * c - row[2 * k + 1] * sn, row[2 * k] * sn + row[2 * k + 1] * c];
    };

    // Schritt 2c: grober Abstand Fenster -> Nutzteil (a*) aus den Frequenzpiloten. Eindeutig über 32 Samples
    // (ggT der Trägerabstände); in E ist ein Versatz um 16 gleichwertig zum Phasensprung, daher dort ±7,5.
    const prow = pilots(mode, so, t.TX_VARIANT).rows[0];
    const aC = 7 * Tg / 16, aR = mode === 'E' ? 7.5 : 12;
    const hyps = mode === 'E' ? [0, 1, 2] : [0];    // kein Sprung / Sprung in ungeraden / in geraden Fenstersymbolen
    let aStar = aC, jBest = -1;
    for (const h of hyps) {
      for (let a = aC - aR; a <= aC + aR + 1e-9; a += 0.25) {
        let J = 0;
        for (let i = 0; i < ns; i++) {
          const par = W[i].s & 1, flip = (h === 1 && par === 1) || (h === 2 && par === 0);
          let sr = 0, si = 0;
          for (let j = 0; j < prow.fk.length; j++) {
            const k = prow.fk[j], v = rot(B[i], k, a), sg = flip && j < prow.fk.length - 1 ? -1 : 1;
            sr += sg * (v[0] * prow.fre[j] + v[1] * prow.fim[j]); si += sg * (v[1] * prow.fre[j] - v[0] * prow.fim[j]);
          }
          J += Math.hypot(sr, si);
        }
        if (J > jBest) { jBest = J; aStar = a; }
      }
    }
    diag.aStar = aStar;

    // Schritt 5: Rahmensync über die Zeitreferenz (Modus B: beide Varianten 944/950)
    const nSym = M.nSym, vars = [];
    if (mode === 'B') for (const last of [944, 950]) vars.push(Object.assign({}, t.TX_VARIANT, { bTimeLast: last }));
    else vars.push(t.TX_VARIANT);
    let tr = null;
    const vScore = [];
    for (const v of vars) {
      const r0 = pilots(mode, so, v).rows[0], S = new Float64Array(nSym), N = new Float64Array(nSym);
      let pe = 0;
      for (let j = 0; j < r0.tk.length; j++) pe += r0.tre[j] * r0.tre[j] + r0.tim[j] * r0.tim[j];
      for (let i = 0; i < ns; i++) {
        let sr = 0, si = 0, ye = 0;
        for (let j = 0; j < r0.tk.length; j++) {
          const vv = rot(B[i], r0.tk[j], aStar);
          sr += vv[0] * r0.tre[j] + vv[1] * r0.tim[j]; si += vv[1] * r0.tre[j] - vv[0] * r0.tim[j];
          ye += vv[0] * vv[0] + vv[1] * vv[1];
        }
        const ph = W[i].s % nSym;
        S[ph] += Math.hypot(sr, si) / Math.sqrt(ye * pe + 1e-30); N[ph]++;
      }
      let b1 = -1, v1 = -1, v2 = -1;
      for (let p = 0; p < nSym; p++) {
        if (!N[p]) continue;
        const v = S[p] / N[p];
        if (v > v1) { v2 = v1; v1 = v; b1 = p; } else if (v > v2) v2 = v;
      }
      vScore.push(v1);
      if (!tr || v1 > tr.v1) tr = { v: v, ph: b1, v1: v1, v2: v2 };
    }
    diag.tref = [+tr.v1.toFixed(3), +tr.v2.toFixed(3)];
    if (tr.v1 < TH_TREF || tr.v1 - tr.v2 < TH_TREF_GAP) return null;
    diag.stage = 5;

    // Feinzeit je Symbol aus allen Piloten (bekannter Symbolindex), Modus E mit und ohne Phasensprung
    const ejs = mode === 'E' ? [true, false] : [t.TX_VARIANT.eJump];
    let fine = null;
    for (const ej of ejs) {
      const pv = pilots(mode, so, Object.assign({}, tr.v, { eJump: ej }));
      const as = [], us = [], fs = [], ws = [];
      let num = 0, den = 0;
      for (let i = 0; i < ns; i++) {
        const row = pv.rows[((W[i].s - tr.ph) % nSym + nSym) % nSym];
        const zr = [], zi = [];
        for (let j = 0; j < row.k.length; j++) {
          const k = row.k[j], v = [B[i][2 * k], B[i][2 * k + 1]];
          zr.push(v[0] * row.re[j] + v[1] * row.im[j]); zi.push(v[1] * row.re[j] - v[0] * row.im[j]);
          den += Math.hypot(zr[j], zi[j]);
        }
        const F = (a) => {
          let sr = 0, si = 0;
          for (let j = 0; j < row.k.length; j++) {
            const ph = 2 * Math.PI * row.k[j] * a / Tu, c = Math.cos(ph), sn = Math.sin(ph);
            sr += zr[j] * c - zi[j] * sn; si += zr[j] * sn + zi[j] * c;
          }
          return Math.hypot(sr, si);
        };
        let ba = aStar, bv = -1;
        for (let a = aStar - 4; a <= aStar + 4 + 1e-9; a += 0.25) { const v = F(a); if (v > bv) { bv = v; ba = a; } }
        const a = ba + 0.25 * parab(F(ba - 0.25), bv, F(ba + 0.25));
        const fv = F(a);
        let zs = 0;
        for (let j = 0; j < zr.length; j++) zs += Math.hypot(zr[j], zi[j]);
        const rc = Math.min(0.999, fv / (zs + 1e-30));                     // Kohärenz dieses Symbols
        num += fv; as.push(a); us.push(W[i].w + a); fs.push(W[i].s); ws.push(rc * rc / (1 - rc * rc));

      }
      const q = num / (den + 1e-30);
      if (!fine || q > fine.q) fine = { q: q, ej: ej, as: as, us: us, fs: fs, ws: ws, pv: pv };
    }
    diag.quality = +fine.q.toFixed(3);
    if (fine.q < TH_QUAL) return null;

    // Regression der Nutzteilanfänge -> Feinzeit und Abtastrate
    const lf = linfit(fine.fs, fine.us, 1.5, fine.ws);       // Gewicht ~ SNR des Symbols (Kohärenz der Piloten)
    if (!lf) return null;
    const TsR = lf.b, ppm = (Ts / TsR - 1) * 1e6;
    diag.ppm = ppm;
    if (Math.abs(ppm) > this.maxPpm) return null;
    const s0 = tr.ph;                                                    // erstes Symbol 0 im Fenster (Index < nSym)
    const t0 = lf.a + s0 * TsR - Tg * TsR / Ts;

    // Feine Frequenz aus der Drehung der Frequenzpiloten zwischen s und s−2 (Sprung in E hebt sich auf)
    let zr = 0, zi = 0;
    const fk = fine.pv.rows[0].fk;
    for (let i = 2; i < ns; i++) {
      if (W[i].s - W[i - 2].s !== 2) continue;
      for (const k of fk) {
        const u = rot(B[i], k, fine.as[i]), v = rot(B[i - 2], k, fine.as[i - 2]);
        zr += u[0] * v[0] + u[1] * v[1]; zi += u[1] * v[0] - u[0] * v[1];
      }
    }
    const dcHz = dcBins * FS / Tu + Math.atan2(zi, zr) * FS / (2 * Math.PI * 2 * TsR);

    // timeRef nur in Modus B und nur, wenn eine Variante klar besser passt (944/950 unterscheiden sich um 2° an
    // einem von 15 Trägern; praktisch bleibt es null)
    // (siehe PILOT-B-TIMEREF in docs/EASYPAL-PRUEFUNG.md)
    const timeRef = vScore.length === 2 && Math.abs(vScore[0] - vScore[1]) >= TH_TREF_VAR ? tr.v.bTimeLast : null;
    return { mode: mode, so: so, t0: t0, ppm: ppm, dcHz: dcHz, timeRef: timeRef, quality: fine.q,
             eJump: mode === 'E' ? fine.ej : t.TX_VARIANT.eJump };
  };

  const api = { Acquirer: Acquirer, NS: NS, HOP: HOP };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_DRM_ACQ = api;
})(typeof window !== 'undefined' ? window : globalThis);

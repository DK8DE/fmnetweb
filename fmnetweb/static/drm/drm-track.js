/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – EasyPal/HamDRM: Nachführung von Zeit, Frequenz und Abtastrate, Symbol-Demodulation (FFT je Symbol).
 * Vorlage: neu nach Speth/Fechtel/Fock/Meyr 1999 (Synchronisation in OFDM, Teil I/II: Pilotphasen-Regler für
 *   Zeit, Frequenz und Abtastrate), Farrow-Interpolator (kubisch, Lagrange) und ETSI ES 201 980 §8 (Piloten);
 *   QSSTV drmrx/getofdm.cpp, getofdmsync.cpp nur als Spezifikation gelesen (PI-Regler je Symbol). Kein QSSTV-Code.
 * Übergabe: Der Tracker übernimmt nach dem Einrasten den Samplestrom. Erster push() = acquirer.since(acq.t0)
 * (beginnt bei floor(acq.t0)), danach die rohen Brocken direkt; der Acquirer wird nicht mehr gefüttert (release()
 * und bufferStart() werden damit nicht gebraucht). Nach lost: rest() an einen neuen Acquirer, dann wieder roh.
 * Schnittstelle über die Brief-Fassung hinaus: Symbol.t, Symbol.coh, Symbol.fPhase, .lostAt, .lostReason, .rest(),
 * .slips (Zähler des Rutschschutzes), opts.start, opts.timing ('pilot' | 'guard', nur für Messvergleiche), .diag. */
(function (root) {
  'use strict';

  const T = () => root.FMNW_DRM_TABLES, FFT = () => root.FMNW_DRM_FFT;
  const FS = 12000, TWO_PI = 2 * Math.PI;

  // Fenster: Das FFT-Fenster beginnt BACKOFF·Tg vor dem Nutzteil, also in der Mitte des ISI-freien Bereichs der
  // Schutzlücke (der Sender formt deren erstes Viertel). Die Phase e^{-j2πka/Tu} dieser Vorverlegung wird je Träger
  // zurückgedreht, sodass die Piloten ihre Tabellenphase zeigen.
  const BACKOFF = 3 / 8;
  // Regler. Zeit: PI auf den Zeitfehler je Symbol (Proportional: Fensterlage, Integral: Abtastrate). Frequenz: PI auf
  // die Drehung der Frequenzpiloten zwischen Symbol s und s−2. Stufen: schnell nach dem Einrasten (erste Ankunft der
  // Akquisition hat bis ±2 Samples und bis ±185 ppm Fehler), danach langsam und rauscharm.
  const GEARS = [                 // ab Symbol n: Zeit kp, ki; Frequenz kp, ki
    { n: 0, kp: 0.35, ki: 0.03, fkp: 0.3, fki: 0.3 },
    { n: 30, kp: 0.2, ki: 0.008, fkp: 0.2, fki: 0.12 },
    { n: 90, kp: 0.1, ki: 0.002, fkp: 0.1, fki: 0.05 },
  ];
  const LEAK = 0.6;               // Gedächtnis der aufsummierten Schutzlücken-Korrelation (je Symbol)
  const RHO = 0.9;                // Energiegewicht der ML-Metrik (entspricht etwa 10 dB SNR)
  const P_LOST = 0.25, N_LOST = 4;    // Pilotleistung unter 25 % des gleitenden Mittels, 4 Symbole in Folge
  const P_ALPHA = 1 / 32;         // gleitendes Mittel der Pilotleistung
  const JUMP_MIN = 2.5;           // Zeitfehler (Samples) ab dem ein Sprung vermutet wird
  const JUMP_AGREE = 1.5;         // zwei aufeinanderfolgende Schätzungen müssen so nah beieinander liegen
  const GUARD_JUMP_N = 3;         // Symbole in Folge, in denen die Schutzlücke weit daneben liegt
  const GUARD_CONTRAST = 1.5;     // ihr Maximum gegen das Maximum am erwarteten Ort
  const ALIAS_MARGIN = 1.15;      // ein anderer Kandidat (±D) muss die Pilotsumme um so viel übertreffen
  const SLIP_LEARN = 30;          // Symbole, über die der Versatz der Schutzlücken-Phase gelernt wird
  const SLIP_ALPHA = 0.05;        // Glättung der Frequenzprüfung über die Schutzlücken-Phase
  const BIAS_N = 16;              // Symbole, über deren Median der Versatz Schutzlücke -> Pilotzeit gelernt wird
  const BIAS_COH = 0.8;           // nur Symbole mit so kohärenten Piloten zählen dafür
  const GUARD_AGREE = 4;          // große Sprünge: die verschobene Schutzlücke muss so genau liegen bleiben (Samples)
  const COH_STEP = 0.5;           // Mindestkohärenz der Piloten für einen Verlust über einen großen Pilotschritt

  // Farrow-Struktur der kubischen Lagrange-Interpolation (Stützstellen −1, 0, 1, 2), Auswertung bei mu ∈ [0, 1)
  function farrow(xm, x0, x1, x2, mu) {
    const c1 = -xm / 3 - x0 / 2 + x1 - x2 / 6, c2 = (xm + x1) / 2 - x0, c3 = (x2 - xm) / 6 + (x0 - x1) / 2;
    return ((c3 * mu + c2) * mu + c1) * mu + x0;
  }

  function parab(ym, y0, yp) {
    const d = ym - 2 * y0 + yp;
    if (d >= 0) return 0;
    return Math.max(-0.5, Math.min(0.5, 0.5 * (ym - yp) / d));
  }

  /* SymbolDemod(acq, cellMap, opts): .push(cplx) -> Symbol[], .lost, .lostAt, .lostReason, .ppm, .dcHz, .rest(),
   *   .slips, .diag
   *   acq      AcqResult (mode, so, t0, ppm, dcHz); cellMap = buildCellMap(acq.mode, acq.so, Variante mit acq.eJump)
   *   opts     {start: absoluter Index des ersten Samples des ersten push (Voreinstellung floor(acq.t0)),
   *             timing: 'pilot' (Voreinstellung) | 'guard' (Zeitfehler nur aus der Schutzlücke, für Messvergleiche)}
   *   Symbol   {frame, sym, bins: CArray(nCar), power, t, coh, fPhase}:
   *            bins[k − kmin] = FFT-Wert von Träger k nach Mischung mit dem nachgeführten Oszillator (Frequenzablage
   *            und Phase), Abtastratenkorrektur (Farrow) und Rückdrehung der Fenstervorverlegung; Piloten ≈
   *            Tabellenwert · Kanal. power = mittlere Leistung der bins. t = absoluter Index (12 kHz, Float) des
   *            Beginns der Schutzlücke. frame zählt ab dem Rahmen bei acq.t0.
   *            coh = Kohärenz aller Piloten des Symbols nach Abzug der geschätzten Zeitsteigung (0…1; ungestört
   *            nahe 1, PLC-Ersatz und Rauschen deutlich darunter): Gewicht für Kanalschätzung und Demapping.
   *            fPhase = gemeinsame Phase der Frequenzpiloten gegen ihre Tabellenwerte (rad), enthält die Kanalphase
   *            an diesen Trägern und die Restdrehung des Frequenzreglers.
   *   ppm/dcHz wie in AcqResult (Empfängertakt), laufend nachgeführt. slips = Zahl der Korrekturen des Rutschschutzes.
   *   lost     wird wahr bei Pilotleistung 4 Symbole in Folge unter 25 % ihres gleitenden Mittels oder bei einem
   *            Zeitsprung > (Ts − Tu)/2. Danach liefert push nichts mehr und puffert nicht weiter; rest() gibt die
   *            Samples ab floor(lostAt) bis zum Ende des letzten Brockens zurück (für einen neuen Acquirer).
   *            lostAt = Schutzlückenbeginn des ersten verdächtigen Symbols. lostReason: 'power' | 'jump'.
   *   diag     Messwerte des letzten Symbols (nur Tests und Messungen, keine feste Schnittstelle). */
  function SymbolDemod(acq, cellMap, opts) {
    const t = T(), o = opts || {};
    if (cellMap.mode !== acq.mode || cellMap.so !== acq.so) throw new Error('SymbolDemod: Zellkarte passt nicht zum Modus');
    const M = t.MODES[acq.mode];
    this.mode = acq.mode; this.so = acq.so; this.map = cellMap;
    this._M = M;
    this._a = BACKOFF * M.Tg;                       // Vorverlegung in Sendersamples
    this._H = M.Ts >> 1;                            // Suchbereich der Schutzlücke ±Ts/2
    this._d = M.x * M.y;                            // Abstand der Gain-Piloten in einem Symbol
    this._D = M.Tu / this._d;                       // Mehrdeutigkeit der Pilotsteigung (Samples)
    this._mR = Math.ceil(M.Tg / 2 / this._D);       // Kandidaten ±mR·D decken ±(Ts − Tu)/2 ab
    this._kc = Math.round((cellMap.kmin + cellMap.kmax) / 2);    // Bandmitte: Farrow arbeitet um 0 Hz
    this.timing = o.timing || 'pilot';              // 'guard': nur Schutzlücke (Messvergleich)

    // Piloten je Symbol aus der Zellkarte
    const C = t.CELL, nCar = cellMap.nCar;
    this._sy = [];
    for (let s = 0; s < cellMap.nSym; s++) {
      const g = [], gre = [], gim = [], pc = [], pre = [], pim = [], f = [], fre = [], fim = [];
      for (let j = 0; j < nCar; j++) {
        const i = s * nCar + j, ty = cellMap.type[i];
        if (ty === C.GAIN) { g.push(j); gre.push(cellMap.pilot[2 * i]); gim.push(cellMap.pilot[2 * i + 1]); }
        if (ty === C.GAIN || ty === C.TIME || ty === C.FREQ) { pc.push(j); pre.push(cellMap.pilot[2 * i]); pim.push(cellMap.pilot[2 * i + 1]); }
        if (ty === C.FREQ) { f.push(j); fre.push(cellMap.pilot[2 * i]); fim.push(cellMap.pilot[2 * i + 1]); }
      }
      const pairs = [];
      for (let q = 0; q + 1 < g.length; q++) if (g[q + 1] - g[q] === this._d) pairs.push(q);
      this._sy.push({ g: g, gre: gre, gim: gim, pc: pc, pre: pre, pim: pim, f: f, fre: fre, fim: fim, pairs: pairs });
    }
    // Rückdrehung der Vorverlegung je Träger
    this._rc = new Float64Array(nCar); this._rs = new Float64Array(nCar);
    for (let j = 0; j < nCar; j++) {
      const ph = TWO_PI * (cellMap.kmin + j) * this._a / M.Tu;
      this._rc[j] = Math.cos(ph); this._rs[j] = Math.sin(ph);
    }
    this._re = new Float64Array(M.Tu); this._im = new Float64Array(M.Tu);
    this._zr = new Float64Array(nCar); this._zi = new Float64Array(nCar);
    this._mr = new Float64Array(M.Tu + 8); this._mi = new Float64Array(M.Tu + 8);
    const np = 2 * this._H + M.Tg + 1;
    this._pr = new Float64Array(np + 1); this._pi = new Float64Array(np + 1); this._pe = new Float64Array(np + 1);
    const W = 2 * this._H + 1;
    this._Ar = new Float64Array(W); this._Ai = new Float64Array(W); this._Ae = new Float64Array(W); this._met = new Float64Array(W);

    // Zustand
    const start = o.start === undefined ? Math.floor(acq.t0) : o.start;
    this._buf = new Float32Array(2 * 8 * M.Ts * 4);
    this._base = start; this._total = start;
    this._n = 0;
    this._tau = acq.t0;                                  // Beginn der Schutzlücke von Symbol _n
    this._r = 1 / (1 + acq.ppm * 1e-6);                  // Empfangssamples je Sendersample
    this._fI = acq.dcHz; this._fdc = acq.dcHz;           // Lage des DC-Trägers (Hz, Empfängertakt)
    this._theta = 0; this._anchor = acq.t0;              // Oszillatorphase am Anker
    this._hist = [];                                     // Frequenzpiloten der letzten zwei Symbole
    this._pmean = 0; this._low = 0; this._lowFrom = 0;
    this._gjump = 0; this._gjFrom = 0; this._gjLast = 0;
    this._bias = 0; this._biasV = [];
    this._ePrev = null; this._ePrevAt = 0;
    this._slipN = 0; this._slipBias = 0; this._slipS = 0; this.slips = 0;
    this.lost = false; this.lostAt = null; this.lostReason = null;
    this.diag = null;                                    // Messwerte des letzten Symbols (Tests/Messungen)
  }

  Object.defineProperty(SymbolDemod.prototype, 'ppm', { get: function () { return (1 / this._r - 1) * 1e6; } });
  Object.defineProperty(SymbolDemod.prototype, 'dcHz', { get: function () { return this._fdc; } });

  SymbolDemod.prototype._append = function (c) {
    const n = c.length >> 1;
    if (!n) return;
    // Behalten: ab dem frühesten Sample, das das nächste Symbol braucht (Schutzlückensuche ab tau − H), und ab dem
    // Beginn eines laufenden Verdachts (Pilotleistung, Sprung), damit rest() nach einem Verlust ab lostAt liefern kann
    const keep = Math.max(this._base, Math.min(this._total, Math.floor(this._pending()) - this._H - 4));
    const used = this._total - this._base, drop = keep - this._base, nu = used - drop + n;
    const minLen = 2 * 8 * this._M.Ts * 4;
    const tooBig = this._buf.length > minLen && this._buf.length > 8 * nu;   // nach einem großen Brocken verkleinern
    if (2 * nu > this._buf.length || drop > 4 * this._M.Ts || tooBig) {
      const buf = 2 * nu > this._buf.length ? new Float32Array(2 * Math.max(2 * nu, this._buf.length))
        : tooBig ? new Float32Array(Math.max(minLen, 4 * nu)) : this._buf;
      if (buf === this._buf) buf.copyWithin(0, 2 * drop, 2 * used);
      else buf.set(this._buf.subarray(2 * drop, 2 * used), 0);
      this._buf = buf; this._base = keep;
    }
    this._buf.set(c, 2 * (this._total - this._base));
    this._total += n;
  };

  // Frühester Symbolbeginn, an dem ein noch offener Verdacht begann (sonst tau)
  SymbolDemod.prototype._pending = function () {
    let t = this._tau;
    if (this._low > 0) t = Math.min(t, this._lowFrom);
    if (this._gjump > 0) t = Math.min(t, this._gjFrom);
    if (this._ePrev !== null) t = Math.min(t, this._ePrevAt);
    return t;
  };

  SymbolDemod.prototype.rest = function () {
    const from = Math.max(this._base, Math.min(this._total, Math.floor(this.lostAt === null ? this._tau : this.lostAt)));
    return this._buf.slice(2 * (from - this._base), 2 * (this._total - this._base));
  };

  SymbolDemod.prototype.push = function (c) {
    if (this.lost) return [];
    this._append(c);
    const out = [], M = this._M;
    for (;;) {
      const need = Math.floor(this._tau) + this._H + M.Tg + Math.round(M.Tu * this._r) + 4;
      if (need > this._total) break;
      const s = this._symbol();
      if (this.lost) break;
      out.push(s);
    }
    return out;
  };

  SymbolDemod.prototype._loseAt = function (reason, at) {
    this.lost = true; this.lostReason = reason; this.lostAt = at;
  };

  // Schutzlücken-Korrelation γ(θ) = Σ_{m<Tg} x(θ+m)·x*(θ+m+Tu) und Energie Φ(θ) für θ = round(tau) − H … + H,
  // aufsummiert mit LEAK. Lage aus dem Maximum der ML-Metrik |γ| − ρΦ (van de Beek), die schärfer ist als |γ| allein.
  // Ergebnis: Lage relativ zu tau (positiv: Signal später als erwartet), Betrag |γ| dort und am erwarteten Ort.
  SymbolDemod.prototype._guard = function () {
    const M = this._M, H = this._H, Tg = M.Tg, Tu = Math.round(M.Tu * this._r);
    const c0 = Math.round(this._tau) - H, x = this._buf, base = this._base, pr = this._pr, pi = this._pi, pe = this._pe;
    const np = 2 * H + Tg;
    pr[0] = 0; pi[0] = 0; pe[0] = 0;
    for (let q = 0; q < np; q++) {
      const i = c0 + q;
      let a = 0, b = 0, e = 0;
      if (i >= base) {
        const u = 2 * (i - base), v = 2 * (i + Tu - base);
        a = x[u] * x[v] + x[u + 1] * x[v + 1]; b = x[u + 1] * x[v] - x[u] * x[v + 1];
        e = 0.5 * (x[u] * x[u] + x[u + 1] * x[u + 1] + x[v] * x[v] + x[v + 1] * x[v + 1]);
      }
      pr[q + 1] = pr[q] + a; pi[q + 1] = pi[q] + b; pe[q + 1] = pe[q] + e;
    }
    const Ar = this._Ar, Ai = this._Ai, Ae = this._Ae, W = 2 * H + 1, met = this._met;
    let jb = 0, vb = -Infinity;
    for (let j = 0; j < W; j++) {
      Ar[j] = LEAK * Ar[j] + pr[j + Tg] - pr[j]; Ai[j] = LEAK * Ai[j] + pi[j + Tg] - pi[j];
      Ae[j] = LEAK * Ae[j] + pe[j + Tg] - pe[j];
      met[j] = Math.hypot(Ar[j], Ai[j]) - RHO * Ae[j];
      if (met[j] > vb) { vb = met[j]; jb = j; }
    }
    const fr = jb > 0 && jb < W - 1 ? parab(met[jb - 1], met[jb], met[jb + 1]) : 0;
    let near = 0;
    for (let j = H - (Tg >> 2); j <= H + (Tg >> 2); j++) near = Math.max(near, Math.hypot(Ar[j], Ai[j]));
    return { e: c0 + jb + fr - this._tau, peak: Math.hypot(Ar[jb], Ai[jb]), near: near, ph: Math.atan2(Ai[jb], Ar[jb]), lag: Tu };
  };

  // Verschiebt die aufsummierte Korrelation nach einem Zeitsprung um ganze Samples (Inhalt bleibt am Signal).
  SymbolDemod.prototype._shiftGuard = function (k) {
    if (!k) return;
    const Ar = this._Ar, Ai = this._Ai, W = Ar.length;
    const nr = new Float64Array(W), ni = new Float64Array(W), ne = new Float64Array(W);
    for (let j = 0; j < W; j++) { const q = j + k; if (q >= 0 && q < W) { nr[j] = Ar[q]; ni[j] = Ai[q]; ne[j] = this._Ae[q]; } }
    this._Ar = nr; this._Ai = ni; this._Ae = ne;
  };

  SymbolDemod.prototype._symbol = function () {
    const M = this._M, Tu = M.Tu, Tg = M.Tg, map = this.map, nCar = map.nCar, r = this._r;
    const n = this._n, s = n % map.nSym, sy = this._sy[s];
    let gear = GEARS[0];
    for (const gg of GEARS) if (n >= gg.n) gear = gg;

    // 1. Schutzlücke (grob, Sprünge)
    const gd = this._guard();

    // 2. Fenster: Mischung (Oszillator auf Bandmitte), Farrow mit Schritt r, FFT
    const iws = this._tau + (Tg - this._a) * r;
    const thWs = this._theta + TWO_PI * this._fdc * (iws - this._anchor) / FS;
    const fmix = this._fdc + this._kc * FS / (Tu * r);
    const i0 = Math.floor(iws) - 1, i1 = Math.floor(iws + (Tu - 1) * r) + 2, L = i1 - i0 + 1;
    if (this._mr.length < L) { this._mr = new Float64Array(L + 8); this._mi = new Float64Array(L + 8); }
    const mr = this._mr, mi = this._mi, x = this._buf, base = this._base;
    const ph0 = thWs + TWO_PI * fmix * (i0 - iws) / FS, dph = TWO_PI * fmix / FS;
    let cr = Math.cos(ph0), ci = -Math.sin(ph0);
    const wr = Math.cos(dph), wi = -Math.sin(dph);
    for (let j = 0; j < L; j++) {
      const i = i0 + j;
      let xr = 0, xi = 0;
      if (i >= base) { xr = x[2 * (i - base)]; xi = x[2 * (i - base) + 1]; }
      mr[j] = xr * cr - xi * ci; mi[j] = xr * ci + xi * cr;
      const t = cr * wr - ci * wi; ci = cr * wi + ci * wr; cr = t;
    }
    const re = this._re, im = this._im;
    for (let m = 0; m < Tu; m++) {
      const p = iws + m * r - i0, ii = Math.floor(p), mu = p - ii;
      re[m] = farrow(mr[ii - 1], mr[ii], mr[ii + 1], mr[ii + 2], mu);
      im[m] = farrow(mi[ii - 1], mi[ii], mi[ii + 1], mi[ii + 2], mu);
    }
    FFT().fft(re, im, false);
    this._theta = thWs % TWO_PI; this._anchor = iws;

    const bins = new Float32Array(2 * nCar);
    let pw = 0;
    for (let j = 0; j < nCar; j++) {
      const b = ((map.kmin + j - this._kc) % Tu + Tu) % Tu;
      const yr = re[b] * this._rc[j] - im[b] * this._rs[j], yi = re[b] * this._rs[j] + im[b] * this._rc[j];
      bins[2 * j] = yr; bins[2 * j + 1] = yi; pw += yr * yr + yi * yi;
    }
    pw /= nCar;

    // 3. Pilotleistung -> Verlust
    let pp = 0;
    for (const j of sy.pc) pp += bins[2 * j] * bins[2 * j] + bins[2 * j + 1] * bins[2 * j + 1];
    pp /= sy.pc.length;
    if (n === 0) this._pmean = pp;
    if (pp < P_LOST * this._pmean) { if (this._low++ === 0) this._lowFrom = this._tau; } else this._low = 0;
    this._pmean += Math.max(P_ALPHA, 1 / (n + 1)) * (pp - this._pmean);
    if (this._low >= N_LOST) { this._loseAt('power', this._lowFrom); return null; }

    // 4. Zeitfehler fein aus der Steigung der Gain-Piloten (Paare im Abstand d): Fenster um e zu früh
    //    -> Träger k gedreht um e^{-j2πke/Tu}. Mehrdeutig um D = Tu/d; aufgelöst über die kohärente Summe aller
    //    Piloten (Frequenz- und Zeitpiloten liegen nicht auf dem Gain-Raster und unterscheiden die Kandidaten).
    let Cr = 0, Ci = 0, Cn = 0;
    for (const q of sy.pairs) {
      const ja = sy.g[q], jb = sy.g[q + 1];
      const ar = bins[2 * ja] * sy.gre[q] + bins[2 * ja + 1] * sy.gim[q];
      const ai = bins[2 * ja + 1] * sy.gre[q] - bins[2 * ja] * sy.gim[q];
      const br = bins[2 * jb] * sy.gre[q + 1] + bins[2 * jb + 1] * sy.gim[q + 1];
      const bi = bins[2 * jb + 1] * sy.gre[q + 1] - bins[2 * jb] * sy.gim[q + 1];
      Cr += br * ar + bi * ai; Ci += bi * ar - br * ai; Cn += Math.hypot(ar, ai) * Math.hypot(br, bi);
    }
    const ept = -Tu / (TWO_PI * this._d) * Math.atan2(Ci, Cr);         // in Sendersamples
    const qual = Cn > 0 ? Math.hypot(Cr, Ci) / Cn : 0;
    let zs = 0, sBest = -1, s0 = 0, mBest = 0;
    const np = sy.pc.length, zr = this._zr, zi = this._zi;
    for (let q = 0; q < np; q++) {
      const j = sy.pc[q], yr = bins[2 * j], yi = bins[2 * j + 1];
      zr[q] = yr * sy.pre[q] + yi * sy.pim[q]; zi[q] = yi * sy.pre[q] - yr * sy.pim[q]; zs += Math.hypot(zr[q], zi[q]);
    }
    for (let m = -this._mR; m <= this._mR; m++) {
      const et = ept + m * this._D;
      let sr = 0, si = 0;
      for (let q = 0; q < np; q++) {
        const ph = TWO_PI * (map.kmin + sy.pc[q]) * et / Tu, c = Math.cos(ph), sn = Math.sin(ph);
        sr += zr[q] * c - zi[q] * sn; si += zr[q] * sn + zi[q] * c;
      }
      const v = Math.hypot(sr, si);
      if (m === 0) s0 = v;
      if (v > sBest) { sBest = v; mBest = m; }
    }
    if (sBest < ALIAS_MARGIN * s0) { mBest = 0; sBest = s0; }
    const coh0 = zs > 0 ? s0 / zs : 0;
    const ep = ept * r;                                                 // in Empfangssamples
    // Versatz Schutzlückenmaximum -> Pilotzeit (Formung der Schutzlücke, Kanallaufzeit): Median über die ersten
    // BIAS_N Symbole mit kohärenten Piloten (Ausreißer durch PLC oder Rauschen fallen heraus)
    const biasReady = this._biasV.length >= BIAS_N;
    if (!biasReady && coh0 >= BIAS_COH) {
      this._biasV.push(gd.e - ep);
      const v = this._biasV.slice().sort((a, b) => a - b);
      this._bias = v[v.length >> 1];
    }
    const cg = gd.e - this._bias;                                        // grober Zeitfehler aus der Schutzlücke
    // Ein anderer Kandidat als m = 0 gilt nur, wenn die Schutzlücke ihn bestätigt (näher als D/2)
    if (mBest !== 0 && (!biasReady || Math.abs((ept + mBest * this._D) * r - cg) > this._D * r / 2)) { mBest = 0; sBest = s0; }
    const coh = zs > 0 ? sBest / zs : 0;                               // Kohärenz der Piloten (0…1)
    let e = (ept + mBest * this._D) * r;
    if (this.timing === 'guard') e = cg;

    // 5. Zeitsprünge.
    //    Groß: Die Schutzlücke liegt GUARD_JUMP_N Symbole in Folge mehr als Tg/2 daneben, dort deutlich stärker als
    //    am erwarteten Ort, und jedes Mal an derselben Stelle (±GUARD_AGREE). PLC-Ersatz wiederholt Grundperioden und
    //    korreliert bei Abstand Tu an wechselnden Stellen; ein echter Sprung bleibt liegen.
    //    Klein: zwei aufeinanderfolgende Zeitfehler über JUMP_MIN stimmen überein und die Schutzlücke bestätigt sie
    //    (näher als D/2); dann wird der Sprung ganz übernommen, ohne Anteil an der Abtastrate. Ein Schritt über Tg/2
    //    führt zu lost, wenn die Piloten dabei kohärent sind (sonst entscheidet der Weg über die Schutzlücke).
    const far = biasReady && Math.abs(cg) > Tg / 2 && gd.peak > GUARD_CONTRAST * gd.near;
    if (far && this._gjump > 0 && Math.abs(cg - this._gjLast) < GUARD_AGREE) this._gjump++;
    else if (far) { this._gjump = 1; this._gjFrom = this._tau; }       // neue Stelle: von vorn zählen
    else this._gjump = 0;
    if (far) this._gjLast = cg;
    if (this._gjump >= GUARD_JUMP_N) { this._loseAt('jump', this._gjFrom); return null; }
    let step = 0, feed = e;
    if (Math.abs(e) > JUMP_MIN && biasReady) {
      feed = 0;
      if (this._ePrev !== null && Math.abs(e - this._ePrev) < JUMP_AGREE && Math.abs(e - cg) < this._D * r / 2) {
        if (Math.abs(e) > Tg / 2) {
          if (coh >= COH_STEP) { this._loseAt('jump', this._ePrevAt); return null; }
          this._ePrev = null;                     // inkohärent: kein Schritt, kein Verlust
        } else {
          step = e;                               // das jüngere Symbol liegt sicher ganz hinter dem Sprung
          this._ePrev = null;
        }
      } else { this._ePrev = e; this._ePrevAt = this._tau; }
    } else this._ePrev = null;

    // 6. Frequenzfehler: Drehung der Frequenzpiloten zwischen s und s−2 (gleiche Parität, Modus-E-Sprung hebt sich
    //    auf), gewichtet mit ihrer Kohärenz (PLC-Ersatz und Störungen zählen kaum).
    const fp = new Float64Array(2 * sy.f.length);
    for (let q = 0; q < sy.f.length; q++) { fp[2 * q] = bins[2 * sy.f[q]]; fp[2 * q + 1] = bins[2 * sy.f[q] + 1]; }
    let ef = 0, cf = 0;
    if (this._hist.length === 2) {
      const old = this._hist[0];
      let zr2 = 0, zi2 = 0, zn = 0;
      for (let q = 0; q < sy.f.length; q++) {
        zr2 += fp[2 * q] * old[2 * q] + fp[2 * q + 1] * old[2 * q + 1];
        zi2 += fp[2 * q + 1] * old[2 * q] - fp[2 * q] * old[2 * q + 1];
        zn += Math.hypot(fp[2 * q], fp[2 * q + 1]) * Math.hypot(old[2 * q], old[2 * q + 1]);
      }
      ef = Math.atan2(zi2, zr2) * FS / (TWO_PI * 2 * M.Ts * r);
      cf = zn > 0 ? Math.hypot(zr2, zi2) / zn : 0;
    }
    // Bei vermutetem oder erkanntem Sprung ruht der Frequenzregler, und der Vergleich über s−2 beginnt neu
    // (die Symbole um den Sprung tragen eine Phasendrehung, die keine Frequenzablage ist).
    const suspect = Math.abs(e) > JUMP_MIN && biasReady;
    if (suspect || step) { this._hist = []; ef = 0; }
    else { this._hist.push(fp); if (this._hist.length > 2) this._hist.shift(); }
    const wf = cf * cf;
    this._fI += gear.fki * wf * ef;
    this._fdc = this._fI + gear.fkp * wf * ef;

    // 6b. Schutz gegen Rutschen des Frequenzreglers um seine Mehrdeutigkeit FS/(2·Ts) (s/s−2 sieht dann 2π):
    //     Die Phase der Schutzlücken-Korrelation misst die Ablage eindeutig in ±FS/(2·Tu) (alle Träger liegen im
    //     Abstand FS/Tu, die Kanalphase hebt sich auf). Versatz in den ersten Symbolen lernen, dann geglättet prüfen.
    const amb = FS / (2 * M.Ts * r);
    let dg = gd.ph + TWO_PI * this._fdc * gd.lag / FS;
    dg -= TWO_PI * Math.round(dg / TWO_PI);
    const fg = -dg * FS / (TWO_PI * gd.lag);
    if (this._slipN < SLIP_LEARN) this._slipBias += (fg - this._slipBias) / (++this._slipN);
    else {
      this._slipS += SLIP_ALPHA * (fg - this._slipBias - this._slipS);
      if (Math.abs(this._slipS) > amb / 2) {
        const k = Math.round(this._slipS / amb) * amb;
        this._fI += k; this._fdc += k; this._slipS -= k; this._hist = [];
        this.slips++;
      }
    }

    // Gemeinsame Phase der Frequenzpiloten gegen ihre Tabellenwerte (rad)
    let fr = 0, fi = 0;
    for (let q = 0; q < sy.f.length; q++) {
      const j = sy.f[q];
      fr += bins[2 * j] * sy.fre[q] + bins[2 * j + 1] * sy.fim[q]; fi += bins[2 * j + 1] * sy.fre[q] - bins[2 * j] * sy.fim[q];
    }
    const sym = { frame: Math.floor(n / map.nSym), sym: s, bins: bins, power: pw, t: this._tau,
                  coh: coh, fPhase: Math.atan2(fi, fr) };
    this.diag = { e: e, ep: ep, eg: cg, q: qual, coh: coh, ef: ef, cf: cf, fg: fg - this._slipBias, slipS: this._slipS, pp: pp, step: step };

    // 7. Zeit-PI: Fensterlage (proportional) und Abtastrate (integral); Sprünge ganz, ohne Ratenanteil
    const w = Math.min(1, qual * 1.5);
    this._r += gear.ki * w * feed / M.Ts;
    this._tau += M.Ts * this._r + gear.kp * w * feed + step;
    if (step) {
      // Ein Sprung verschiebt nur den Samplestrom (Jitter-Puffer), nicht die Sendezeit: Der Oszillator folgt dem
      // Signal mit, sonst sprängen alle Zellen um 2π·fdc·step/FS (63° bei 6 Samples und 350 Hz).
      this._theta -= TWO_PI * this._fdc * step / FS;
      this._shiftGuard(Math.round(step));
    }
    this._n++;
    return sym;
  };

  const api = { SymbolDemod: SymbolDemod };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_DRM_TRACK = api;
})(typeof window !== 'undefined' ? window : globalThis);

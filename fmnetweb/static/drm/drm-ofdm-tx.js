/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – EasyPal/HamDRM: OFDM-Sender (Zellen und Piloten, IFFT, Schutzlücke, Mischung auf 350 Hz)
 * und PCM-Ausgang (Pegel, weiche Begrenzung, 12 -> 16 kHz).
 * Vorlage: QSSTV drmtx/common/ofdmcellmapping/OFDMCellMapping.cpp, drmtx/common/OFDM.cpp, drmtx/common/DRMSignalIO.cpp
 *   (Dream, TU Darmstadt, V. Fischer; HamDRM-Anpassung PA0MBO; GPL-2-or-later), nach JavaScript portiert und
 *   von 48 kHz auf die interne Rate von 12 kHz umgerechnet (Tu = 288/256/160 statt 1152/1024/640). */
(function (root) {
  'use strict';

  const T = () => root.FMNW_DRM_TABLES, FFT = () => root.FMNW_DRM_FFT, RS = () => root.FMNW_DRM_RESAMPLE;

  // Mischer: 350 Hz bei 12 kHz = 7/240 Zyklen je Sample. Die Tabelle ist exakt periodisch, die Phase bleibt
  // über Symbole und Rahmen stetig, und ein Rahmen von 4800 Samples enthält ganze 140 Zyklen.
  const MIX_N = 240;
  const mixC = new Float64Array(MIX_N), mixS = new Float64Array(MIX_N);
  for (let i = 0; i < MIX_N; i++) { mixC[i] = Math.cos(2 * Math.PI * 7 * i / MIX_N); mixS[i] = Math.sin(2 * Math.PI * 7 * i / MIX_N); }

  // opts.shapeFrac: Länge der Übergangsformung als Anteil von Tg (Voreinstellung 0,25, ganze Samples gerundet);
  // 0 = Rechteckübergänge, reine zyklische Schutzlücke wie Dream/QSSTV.
  function OfdmTx(mode, so, variant, opts) {
    const t = T();
    this.mode = mode; this.so = so;
    this.map = t.buildCellMap(mode, so, variant || t.TX_VARIANT);
    this._M = t.MODES[mode];
    const map = this.map;
    // Zellenergie je Symbol im Mittel: Piloten nach Tabelle, Nutzzellen 1 (QAM auf Einheitsenergie).
    let e = 0;
    for (let i = 0; i < map.type.length; i++) {
      const ty = map.type[i];
      e += (ty === t.CELL.MSC || ty === t.CELL.FAC) ? 1 : map.pilot[2 * i] * map.pilot[2 * i] + map.pilot[2 * i + 1] * map.pilot[2 * i + 1];
    }
    e /= map.nSym;
    // Normierung: mittlere Leistung der komplexen Abtastwerte = 1 (der Realteil hat dann 1/2).
    this._scale = 1 / Math.sqrt(e);          // ungewichtete IFFT: mittlere Leistung = Σ|c|²
    // Verstärkung Zelle -> Wert der Vorwärts-FFT über den Nutzteil (für Tests)
    this.cellGain = this._scale * this._M.Tu;
    const frac = opts && opts.shapeFrac !== undefined ? opts.shapeFrac : 0.25;
    this.shapeSamples = Math.min(this._M.Tg, Math.max(0, Math.round(this._M.Tg * frac)));
    this._n = 0; this._tail = null;
    this._re = new Float64Array(this._M.Tu); this._im = new Float64Array(this._M.Tu);
  }

  // Beginnt eine neue Aussendung: Mischerphase und Rest des letzten Symbols werden verworfen.
  OfdmTx.prototype.reset = function () { this._n = 0; this._tail = null; };

  // Ein Rahmen als komplexes Basisband (CArray, 4800 Abtastwerte), noch ohne Mischung.
  OfdmTx.prototype.frameComplex = function (msc, fac) {
    const t = T(), fft = FFT().fft, map = this.map, M = this._M, nCar = map.nCar;
    if (msc.length !== 2 * map.nMsc) throw new Error('OfdmTx: ' + map.nMsc + ' MSC-Zellen erwartet');
    if (fac.length !== 2 * map.fac.length) throw new Error('OfdmTx: ' + map.fac.length + ' FAC-Zellen erwartet');
    const grid = new Float32Array(2 * map.type.length);
    for (let i = 0; i < map.type.length; i++) {
      const ty = map.type[i];
      if (ty !== t.CELL.MSC && ty !== t.CELL.FAC) { grid[2 * i] = map.pilot[2 * i]; grid[2 * i + 1] = map.pilot[2 * i + 1]; }
    }
    for (let j = 0; j < map.msc.length; j++) { grid[2 * map.msc[j]] = msc[2 * j]; grid[2 * map.msc[j] + 1] = msc[2 * j + 1]; }
    for (let j = 0; j < map.fac.length; j++) { grid[2 * map.fac[j]] = fac[2 * j]; grid[2 * map.fac[j] + 1] = fac[2 * j + 1]; }

    const out = new Float32Array(2 * M.nSym * M.Ts), re = this._re, im = this._im, sc = this._scale;
    for (let s = 0; s < M.nSym; s++) {
      re.fill(0); im.fill(0);
      for (let k = map.kmin; k <= map.kmax; k++) {          // Träger k liegt auf Bin k (positive Frequenz)
        const i = s * nCar + (k - map.kmin);
        re[k] = grid[2 * i]; im[k] = grid[2 * i + 1];
      }
      fft(re, im, true);
      const o = s * M.Ts;
      for (let m = 0; m < M.Tu; m++) {
        out[2 * (o + M.Tg + m)] = re[m] * sc; out[2 * (o + M.Tg + m) + 1] = im[m] * sc;
      }
      for (let m = 0; m < M.Tg; m++) {                      // Schutzlücke = Ende des Nutzteils
        out[2 * (o + m)] = out[2 * (o + M.Tu + m)]; out[2 * (o + m) + 1] = out[2 * (o + M.Tu + m) + 1];
      }
    }
    return out;
  };

  // Spektrale Formung der Symbolübergänge: Die ersten R = shapeSamples (Tg/4) Abtastwerte der Schutzlücke steigen mit sin²
  // an, und die zyklische Fortsetzung des vorigen Symbols (sein Nutzteilanfang) fällt mit cos² ab. Beides
  // wird addiert (Überlappung wie bei gefenstertem OFDM). Der Nutzteil bleibt unberührt, die FFT-Fenster des
  // Empfängers sehen nichts davon. Die Fortsetzung des letzten Symbols geht als Rest in den nächsten Rahmen.
  // INTEROP: OFDM-SHAPING – Dream/QSSTV senden mit Rechteckübergängen; wir formen die ersten shapeSamples
  // (Tg/4) der Schutzlücke. Ob QSSTV und EasyPal damit gleich gut synchronisieren und decodieren, ist nur
  // gegen Fremdsoftware prüfbar (shapeFrac: 0 schaltet die Formung ab).
  OfdmTx.prototype._shape = function (z) {
    const M = this._M, R = this.shapeSamples;
    if (R === 0) return z;
    const out = Float32Array.from(z);
    if (!this._tail) this._tail = new Float32Array(2 * R);
    const up = (i) => { const a = Math.sin(Math.PI / 2 * (i + 0.5) / R); return a * a; };
    for (let s = 0; s < M.nSym; s++) {
      const o = s * M.Ts;
      for (let i = 0; i < R; i++) {
        const u = up(i), d = 1 - u;
        let pr, pi;
        if (s === 0) { pr = this._tail[2 * i]; pi = this._tail[2 * i + 1]; }
        else { const q = 2 * ((s - 1) * M.Ts + M.Tg + i); pr = d * z[q]; pi = d * z[q + 1]; }
        out[2 * (o + i)] = u * z[2 * (o + i)] + pr;
        out[2 * (o + i) + 1] = u * z[2 * (o + i) + 1] + pi;
      }
    }
    const o = (M.nSym - 1) * M.Ts + M.Tg;
    for (let i = 0; i < R; i++) {
      const d = 1 - up(i);
      this._tail[2 * i] = d * z[2 * (o + i)]; this._tail[2 * i + 1] = d * z[2 * (o + i) + 1];
    }
    return out;
  };

  // Ein Rahmen als reelles Signal bei 12 kHz (Float32Array, 4800 Werte).
  OfdmTx.prototype.frame = function (msc, fac) {
    const z = this._shape(this.frameComplex(msc, fac)), n = z.length / 2, y = new Float32Array(n);
    let p = this._n;
    for (let i = 0; i < n; i++) {
      // INTEROP: OFDM-SIDEBAND – Seitenband (Träger k bei 350 Hz + k·Δf, ohne Spiegelung), Phasenlage der Träger
      // gegenüber dem Mischer (Bezug Nutzteilbeginn) und Normierung des Realteils nur gegen Fremdsoftware prüfbar
      y[i] = z[2 * i] * mixC[p] - z[2 * i + 1] * mixS[p];
      if (++p === MIX_N) p = 0;
    }
    this._n = p;
    return y;
  };

  // PCM-Ausgang: 12 kHz reell -> 16 kHz Int16, Pegel und weiche Begrenzung (nach dem Umtasten).
  // INTEROP: OFDM-LEVEL – Pegel und Crest-Faktor gegenüber App-Sendungen (Opus-Pfad, offene Frage 9) nur gegen
  // Fremdsendungen prüfbar; hier RMS -21 dBFS, Knie 0,25 FS, Spitze höchstens 0,3 FS
  const RMS_DBFS = -21, KNEE = 0.25;
  function PcmOut(peak) {
    this._peak = peak || 0.3;
    // Der Sender liefert Realteile mit RMS 1/√2 (komplexe Leistung 1)
    this._gain = Math.pow(10, RMS_DBFS / 20) * Math.SQRT2;
    this._rs = new (RS().Resampler)(12000, 16000);
    this._skip = Math.round(this._rs.delay);   // Filterverzögerung am Anfang verwerfen
    this._in = 0; this._out = 0;
  }
  // Neue Aussendung: Umtaster, Zähler und Anfangsverzögerung zurücksetzen.
  PcmOut.prototype.reset = function () {
    this._rs = new (RS().Resampler)(12000, 16000);
    this._skip = Math.round(this._rs.delay); this._in = 0; this._out = 0;
  };
  PcmOut.prototype._limit = function (v) {
    const a = Math.abs(v), k = KNEE, p = this._peak;
    if (a <= k) return v;
    const r = k + (p - k) * Math.tanh((a - k) / (p - k));
    return v < 0 ? -r : r;
  };
  PcmOut.prototype._conv = function (y) {
    const o = new Int16Array(y.length), g = this._gain, p = this._peak;
    for (let i = 0; i < y.length; i++) o[i] = Math.round(Math.max(-p, Math.min(p, this._limit(y[i] * g))) * 32767);
    return o;
  };
  PcmOut.prototype._trim = function (y) {
    if (this._skip > 0) { const d = Math.min(this._skip, y.length); y = y.subarray(d); this._skip -= d; }
    return y;
  };
  PcmOut.prototype.push = function (real12k) {
    this._in += real12k.length;
    const y = this._trim(this._rs.push(real12k));
    this._out += y.length;
    return this._conv(y);
  };
  PcmOut.prototype.flush = function () {
    let y = this._trim(this._rs.push(new Float32Array(64)));
    const want = Math.round(this._in * 4 / 3) - this._out;
    if (want < y.length) y = y.subarray(0, Math.max(0, want));
    this._out += y.length;
    return this._conv(y);
  };

  const api = { OfdmTx: OfdmTx, PcmOut: PcmOut };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_DRM_OFDM_TX = api;
})(typeof window !== 'undefined' ? window : globalThis);

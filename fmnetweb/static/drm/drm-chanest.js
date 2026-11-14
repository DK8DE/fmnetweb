/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – EasyPal/HamDRM: Kanalschätzung über die Piloten, Entzerrung und Zuverlässigkeit (CSI) je Zelle.
 * Vorlage: neu nach ETSI ES 201 980 §8.4 (Gain-Referenzen) und Hoeher/Kaiser/Robertson 1997 (pilotgestützte
 *   2D-Kanalschätzung, hier lineare Interpolation erst über die Zeit je Träger, dann über die Frequenz), Rauschen
 *   aus Leave-one-out-Residuen der Piloten; QSSTV drmrx/demodulator.cpp:524ff nur als Spezifikation gelesen
 *   (Verzögerung y Symbole). Kein QSSTV-Code, kein Wiener-Filter.
 * Kette: SymbolDemod (drm-track.js) -> ChannelEstimator.push(Symbol) -> EqSymbol, verzögert um y Symbole
 * (A 5, B 3, E 4), in Eingangsreihenfolge. Die gemeinsame Phase je Symbol korrigiert der Tracker nicht; ihre
 * langsame Drift steckt in den Piloten und wird mit der Zeitinterpolation nachgezogen. */
(function (root) {
  'use strict';

  const T = () => root.FMNW_DRM_TABLES;

  const HIST = 45;               // Symbole (3 Rahmen A/B) für die laufenden Mediane
  const BAD_TH = 4;              // Symbol gestört: Pilotabstand zur letzten guten Beobachtung > 4 × üblicher Abstand
  const OWN_TH = 3;              // eigene Rauschschätzung eines Symbols gilt erst ab dem 3-Fachen der laufenden
  const ERASE = 1e3;             // gestörtes Symbol ohne eigene Schätzung: Rauschen = 1000 × laufendes
  const SNR_MAX = 1e6;           // Obergrenze |H|²/σ² für snrDb (60 dB), schützt vor σ² = 0 im idealen Kanal
  const CSI_SNR_MAX = 1e3;       // Rauschboden für Störungsentscheidungen und CSI (30 dB): darüber ist jede Zelle sicher,
                                 // und kleine Modellfehler im fast rauschfreien Kanal sollen kein Symbol abwerten
  const BOOST_SPLIT = Math.sqrt(2 * Math.SQRT2);   // geometrische Mitte zwischen √2 und 2
  const BOOST_HYST = Math.pow(10, 0.25 / 20);      // ±0,25 dB Hysterese um BOOST_SPLIT (Abstand der Varianten 3 dB)

  function median(a) {
    const v = Float64Array.from(a).sort();
    return v[v.length >> 1];
  }
  function remember(h, v) { h.push(v); if (h.length > HIST) h.shift(); }

  /* ChannelEstimator(cellMap): .push(Symbol) -> EqSymbol | null, .flush() -> EqSymbol[], .aBoost (4 | 6 | null),
   *   .delay (y)
   *   cellMap  Zellkarte des Empfängers (buildCellMap mit der Variante des Trackers)
   *   Symbol   aus SymbolDemod: {frame, sym, bins, t, …}; frame·nSym + sym muss lückenlos um 1 steigen, sonst wirft
   *            push. Nach lost: flush() für die letzten y Symbole, dann einen neuen ChannelEstimator anlegen (Task 13).
   *   EqSymbol {frame, sym, cells: CArray(nCar) = bins / H, csi: Float32Array(nCar), snrDb, h: CArray(nCar) = H,
   *            t, bad}. csi = |H|²/σ² (Max-Log-Gewicht für msdDecode), geteilt durch den laufenden Median, sodass
   *            ungestörte Zellen um 1 liegen; gestörte Symbole (PLC, Lücken) liegen weit darunter. σ² wird dafür
   *            nicht unter |H|²/1000 (30 dB) angesetzt. snrDb = mittleres |H|²/σ² des Symbols (bis 60 dB).
   *            bad: Piloten des Symbols wurden als gestört verworfen.
   *            h, t und bad gehen über die Brief-Fassung hinaus (Tests, Messungen, Rahmenschicht).
   * Verfahren je Symbol m (ausgegeben, wenn m + y angekommen ist):
   *   1. Pilotbeobachtung z = Y / P an allen Pilotzellen (Gain, Zeit, Frequenz); P aus der Zellkarte, in Modus A/SO 0
   *      mit der erkannten Amplitude des Randpiloten an Träger 6.
   *   2. Bei Ankunft: relativer Abstand der Piloten zur letzten guten Beobachtung desselben Trägers; über BAD_TH ×
   *      max(Median, 1/1000) gilt das Symbol als gestört, seine Piloten gehen nicht in die Schätzung ein.
   *   3. Zeit: je Träger mit Gain- oder Frequenzpiloten linear zwischen der letzten guten Beobachtung ≤ m (höchstens
   *      2y zurück) und der nächsten > m (höchstens y voraus); fehlt eine Seite, wird gehalten. Zeitreferenzen
   *      außerhalb dieses Rasters zählen nur in ihrem eigenen Symbol.
   *   4. Frequenz: linear zwischen den Trägern mit Wert aus 3, an den Rändern gehalten.
   *   5. Rauschen: Residuum jeder Pilotzelle gegen die Interpolation ohne sie selbst, auf die Rauschverstärkung der
   *      Interpolation normiert. σ² des Symbols = laufender Median über gute Symbole, außer das Symbol liegt selbst
   *      über OWN_TH × diesem Wert (dann sein eigener; das Symbol gilt danach als gestört und stützt keine späteren
   *      Symbole mehr). Ohne Mehrwege und mit langsamer Phasendrift (Messung Task 11) bleibt die Lücke zur
   *      Genie-Schranke das Rauschen der Piloten, das die lineare Interpolation weiterreicht. */
  function ChannelEstimator(cellMap) {
    const t = T(), C = t.CELL, M = t.MODES[cellMap.mode];
    const nCar = cellMap.nCar, nSym = cellMap.nSym;
    this.map = cellMap; this.delay = M.y;
    this._y = M.y; this._nCar = nCar; this._nSym = nSym;
    this._pil = Float32Array.from(cellMap.pilot);
    this._pc = [];                                   // Pilotträger je Symbol
    this._grid = new Uint8Array(nCar);               // Träger mit Gain- oder Frequenzpiloten (Zeitraster)
    for (let s = 0; s < nSym; s++) {
      const pc = [];
      for (let j = 0; j < nCar; j++) {
        const ty = cellMap.type[s * nCar + j];
        if (ty === C.GAIN || ty === C.TIME || ty === C.FREQ) pc.push(j);
        if (ty === C.GAIN || ty === C.FREQ) this._grid[j] = 1;
      }
      this._pc.push(Int32Array.from(pc));
    }
    this._ring = [];                                 // Symbole n − 3y … n
    this._lastB = new Float32Array(2 * nCar);        // letzte gute Pilotbeobachtung je Träger (bins, Zellindex, n)
    this._lastC = new Int32Array(nCar);
    this._lastN = new Float64Array(nCar).fill(-Infinity);
    this._eH = []; this._sH = []; this._cH = [];
    this._first = null; this._last = null; this._done = false; this._ver = 0;

    // INTEROP: PILOT-A-BOOST – Randpilot Modus A, SO 0: Amplitude an Träger 6 (√2 QSSTV-TX, 2 QSSTV-RX) wird erkannt
    // Träger 4 trägt in keiner Variante einen Piloten. Es entscheidet die Amplitude der Gain-Zellen an Träger 6 gegen
    // das geometrische Mittel der Gain-Zellen an 2 und 10 (symmetrisch um 6: eine Neigung des Kanals in dB hebt sich
    // auf; Tabellenamplitude herausgerechnet). Je Rahmen und Träger werden die Zellen kohärent gemittelt (weniger
    // Rauschanhebung des Betrags), die Beträge laufen über alle Rahmen auf. Entschieden wird nach jedem Symbol mit
    // Hysterese; ein Wechsel rechnet die gespeicherten Beobachtungen über den Versionszähler neu.
    this.aBoost = null;
    this._ab = null;
    if (cellMap.mode === 'A' && cellMap.so === 0) {
      const j6 = 6 - cellMap.kmin, cells = [];
      for (let s = 0; s < nSym; s++) if (cellMap.type[s * nCar + j6] === C.GAIN) cells.push(s * nCar + j6);
      const p = cellMap.pilot;
      this._ab = { car: [j6, 2 - cellMap.kmin, 10 - cellMap.kmin], cells: cells, C: C, frame: null,
                   cur: new Float64Array(9),    // laufender Rahmen je Träger: Re, Im, Anzahl
                   tot: new Float64Array(6),    // je Träger: Summe der Beträge der Rahmenmittel, Zahl der Rahmen
                   amp0: Math.hypot(p[2 * cells[0]], p[2 * cells[0] + 1]), amp: 0 };
      this._ab.amp = this._ab.amp0;
    }
  }

  // Pilotbeobachtung z = Y / P von Träger j in Ring-Eintrag R (P mit dem aktuellen Randpiloten)
  ChannelEstimator.prototype._z = function (R) {
    if (R.ver === this._ver) return R.z;
    const nCar = this._nCar, pil = this._pil, b = R.b, z = R.z;
    for (const j of this._pc[R.s]) {
      const i = 2 * (R.s * nCar + j), pr = pil[i], pi = pil[i + 1], p2 = pr * pr + pi * pi;
      z[2 * j] = (b[2 * j] * pr + b[2 * j + 1] * pi) / p2;
      z[2 * j + 1] = (b[2 * j + 1] * pr - b[2 * j] * pi) / p2;
    }
    R.ver = this._ver;
    return z;
  };

  ChannelEstimator.prototype._boost = function (frame, s, b) {
    const ab = this._ab, nCar = this._nCar, ty = this.map.type, P = this.map.pilot, cur = ab.cur, tot = ab.tot;
    if (ab.frame !== null && frame !== ab.frame) {       // Rahmen abschließen: Betrag des kohärenten Mittels
      for (let q = 0; q < 3; q++) {
        if (!cur[3 * q + 2]) continue;
        tot[2 * q] += Math.hypot(cur[3 * q], cur[3 * q + 1]) / cur[3 * q + 2]; tot[2 * q + 1]++;
      }
      cur.fill(0);
    }
    ab.frame = frame;
    for (let q = 0; q < 3; q++) {
      const j = ab.car[q], i = s * nCar + j;
      if (ty[i] !== ab.C.GAIN) continue;
      const pr = P[2 * i], pi = P[2 * i + 1], p2 = pr * pr + pi * pi;      // z mit der Tabellenamplitude
      cur[3 * q] += (b[2 * j] * pr + b[2 * j + 1] * pi) / p2;
      cur[3 * q + 1] += (b[2 * j + 1] * pr - b[2 * j] * pi) / p2;
      cur[3 * q + 2]++;
    }
    // laufender Stand: abgeschlossene Rahmen und der angefangene
    const m = [0, 0, 0];
    for (let q = 0; q < 3; q++) {
      let sum = tot[2 * q], cnt = tot[2 * q + 1];
      if (cur[3 * q + 2]) { sum += Math.hypot(cur[3 * q], cur[3 * q + 1]) / cur[3 * q + 2]; cnt++; }
      if (!cnt) return;
      m[q] = sum / cnt;
    }
    if (!(m[1] > 0 && m[2] > 0)) return;
    const a = ab.amp0 * m[0] / Math.sqrt(m[1] * m[2]);
    if (this.aBoost === null) this.aBoost = a > BOOST_SPLIT ? 6 : 4;
    else if (this.aBoost === 4 && a > BOOST_SPLIT * BOOST_HYST) this.aBoost = 6;
    else if (this.aBoost === 6 && a < BOOST_SPLIT / BOOST_HYST) this.aBoost = 4;
    const amp = this.aBoost === 6 ? 2 : Math.SQRT2;
    if (Math.abs(amp - ab.amp) < 1e-6) return;
    const f = amp / ab.amp;
    for (const i of ab.cells) { this._pil[2 * i] *= f; this._pil[2 * i + 1] *= f; }
    ab.amp = amp; this._ver++;
  };

  ChannelEstimator.prototype.push = function (S) {
    const nCar = this._nCar, y = this._y, s = S.sym, n = S.frame * this._nSym + s, b = S.bins, pil = this._pil;
    if (this._done) throw new Error('ChannelEstimator: push nach flush');
    if (this._first === null) this._first = n;
    else if (n !== this._last + 1) throw new Error('ChannelEstimator: Symbolfolge nicht lückenlos (' + this._last + ' -> ' + n + ')');
    this._last = n;
    if (this._ab) this._boost(S.frame, s, b);
    const R = { n: n, s: s, frame: S.frame, t: S.t, b: b, z: new Float32Array(2 * nCar), ver: -1, good: true };
    const z = this._z(R), pc = this._pc[s];

    // Gestört? Abstand zur letzten guten Beobachtung je Träger (Rauschen beider Seiten, Drift über ≤ 2y Symbole)
    let e = 0, ne = 0, ep = 0;
    for (const j of pc) {
      if (this._lastN[j] < n - 2 * y) continue;
      const ci = this._lastC[j], pr = pil[2 * ci], pi = pil[2 * ci + 1], p2 = pr * pr + pi * pi;
      const lb = this._lastB, lr = (lb[2 * j] * pr + lb[2 * j + 1] * pi) / p2, li = (lb[2 * j + 1] * pr - lb[2 * j] * pi) / p2;
      const i = 2 * (s * nCar + j), q2 = pil[i] * pil[i] + pil[i + 1] * pil[i + 1];
      e += ((z[2 * j] - lr) ** 2 + (z[2 * j + 1] - li) ** 2) * q2; ep += (lr * lr + li * li) * q2; ne++;
    }
    if (ne && ep > 0) {
      e /= ep;                                       // relativ: etwa 1/SNR je Zelle
      if (this._eH.length >= y && e > BAD_TH * Math.max(median(this._eH), 1 / CSI_SNR_MAX)) R.good = false;
      else remember(this._eH, e);
    }
    if (R.good) {
      R.prev = [];                                   // alte Werte, falls _eq das Symbol später verwirft
      for (const j of pc) {
        R.prev.push(j, this._lastB[2 * j], this._lastB[2 * j + 1], this._lastC[j], this._lastN[j]);
        this._lastB[2 * j] = b[2 * j]; this._lastB[2 * j + 1] = b[2 * j + 1]; this._lastC[j] = s * nCar + j; this._lastN[j] = n;
      }
    }

    this._ring.push(R);
    while (this._ring[0].n < n - 3 * y) this._ring.shift();
    if (n - this._first < y) return null;
    const E = this._ring.find((r) => r.n === n - y);
    return E ? this._eq(E) : null;
  };

  /* flush() -> EqSymbol[]: gibt die noch nicht ausgegebenen Symbole (bis zu y) aus, am Ende einer Sendung oder bei
   * lost. Ohne spätere Beobachtungen hält die Zeitinterpolation je Träger die letzte Schätzung. Danach ist der
   * Schätzer verbraucht (push wirft); nach lost legt der Aufrufer (Rahmenschicht, Task 13) einen neuen an. */
  ChannelEstimator.prototype.flush = function () {
    const done = this._done;
    this._done = true;
    if (done || this._first === null) return [];
    const from = Math.max(this._first, this._last - this._y + 1), out = [];
    for (const R of this._ring.slice()) if (R.n >= from) out.push(this._eq(R));
    return out;
  };

  // Symbol nachträglich verwerfen: keine Stütze mehr, und seine Pilotwerte als Vergleich der Störungserkennung
  // zurücknehmen, wo noch kein späteres gutes Symbol sie ersetzt hat
  ChannelEstimator.prototype._drop = function (E) {
    E.good = false;
    const v = E.prev;
    E.prev = null;
    if (!v) return;
    for (let q = 0; q < v.length; q += 5) {
      const j = v[q];
      if (this._lastN[j] !== E.n) continue;
      this._lastB[2 * j] = v[q + 1]; this._lastB[2 * j + 1] = v[q + 2]; this._lastC[j] = v[q + 3]; this._lastN[j] = v[q + 4];
    }
  };

  ChannelEstimator.prototype._eq = function (E) {
    const nCar = this._nCar, y = this._y, m = E.n, pil = this._pil, grid = this._grid;
    // Nächste gute Beobachtung je Träger vor m (≥ m − 2y) und nach m
    const pR = new Array(nCar).fill(null), qR = new Array(nCar).fill(null);
    for (const R of this._ring) {
      if (!R.good || R === E || R.n < m - 2 * y) continue;
      const pc = this._pc[R.s];
      if (R.n < m) for (const j of pc) pR[j] = R;
      else for (const j of pc) if (!qR[j]) qR[j] = R;
    }
    const zE = this._z(E), own = new Uint8Array(nCar);
    for (const j of this._pc[E.s]) own[j] = 1;

    // Zeit: Wert je Träger ohne die eigene Beobachtung (lr, li, Rauschverstärkung g) -> Rauschen; mit -> Kanal
    const hr = new Float64Array(nCar), hi = new Float64Array(nCar), has = new Uint8Array(nCar);
    let sOwn = 0, nOwn = 0;
    for (let j = 0; j < nCar; j++) {
      const p = pR[j], q = qR[j];
      let lr = 0, li = 0, g = 0, ok = false;
      if (p && q) {
        const zp = this._z(p), zq = this._z(q), a = (q.n - m) / (q.n - p.n), c = 1 - a;
        lr = a * zp[2 * j] + c * zq[2 * j]; li = a * zp[2 * j + 1] + c * zq[2 * j + 1]; g = a * a + c * c; ok = true;
      } else if (p || q) {
        const zz = this._z(p || q);
        lr = zz[2 * j]; li = zz[2 * j + 1]; g = 1; ok = true;
      }
      if (own[j] && ok) {
        const i = 2 * (E.s * nCar + j), p2 = pil[i] * pil[i] + pil[i + 1] * pil[i + 1];
        sOwn += ((zE[2 * j] - lr) ** 2 + (zE[2 * j + 1] - li) ** 2) * p2 / (1 + g); nOwn++;
      }
      if (own[j] && E.good) { hr[j] = zE[2 * j]; hi[j] = zE[2 * j + 1]; has[j] = 1; }
      else if (ok && grid[j]) { hr[j] = lr; hi[j] = li; has[j] = 1; }
    }

    // Frequenz: linear zwischen den Trägern mit Wert, an den Rändern gehalten
    const lo = new Int32Array(nCar);
    let last = -1;
    for (let j = 0; j < nCar; j++) { if (has[j]) last = j; lo[j] = last; }
    let next = -1;
    for (let j = nCar - 1; j >= 0; j--) {
      if (has[j]) { next = j; continue; }
      const a = lo[j], c = next;
      if (a >= 0 && c >= 0) {
        const w = (j - a) / (c - a);
        hr[j] = (1 - w) * hr[a] + w * hr[c]; hi[j] = (1 - w) * hi[a] + w * hi[c];
      } else if (a >= 0 || c >= 0) { const k = a >= 0 ? a : c; hr[j] = hr[k]; hi[j] = hi[k]; }
    }

    // Rauschen und CSI
    const h2 = new Float64Array(nCar);
    let mH2 = 0;
    for (let j = 0; j < nCar; j++) { h2[j] = hr[j] * hr[j] + hi[j] * hi[j]; mH2 += h2[j]; }
    mH2 /= nCar;
    const own2 = nOwn ? sOwn / nOwn : NaN;
    const sg = this._sH.length ? median(this._sH) : NaN;
    let sig;
    if (!(sg > 0)) sig = own2 > 0 ? own2 : 0.01 * mH2;
    else if (own2 > OWN_TH * Math.max(sg, mH2 / CSI_SNR_MAX)) { sig = own2; this._drop(E); }   // auch nicht mehr als Stütze
    else if (!E.good && !(own2 >= 0)) sig = ERASE * sg;
    else sig = sg;
    sig = Math.max(sig, mH2 / SNR_MAX);
    const snrDb = 10 * Math.log10(mH2 / sig);
    sig = Math.max(sig, mH2 / CSI_SNR_MAX);
    if (E.good && nOwn >= 2) remember(this._sH, own2);
    const medC = median(h2) / sig;
    if (E.good) remember(this._cH, medC);
    const norm = this._cH.length ? median(this._cH) : medC;

    const cells = new Float32Array(2 * nCar), csi = new Float32Array(nCar), h = new Float32Array(2 * nCar), b = E.b;
    for (let j = 0; j < nCar; j++) {
      h[2 * j] = hr[j]; h[2 * j + 1] = hi[j];
      if (!(h2[j] > 0)) continue;
      cells[2 * j] = (b[2 * j] * hr[j] + b[2 * j + 1] * hi[j]) / h2[j];
      cells[2 * j + 1] = (b[2 * j + 1] * hr[j] - b[2 * j] * hi[j]) / h2[j];
      csi[j] = h2[j] / sig / norm;
    }
    return { frame: E.frame, sym: E.s, cells: cells, csi: csi, snrDb: snrDb, h: h, t: E.t, bad: !E.good };
  };

  const api = { ChannelEstimator: ChannelEstimator };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_DRM_CHANEST = api;
})(typeof window !== 'undefined' ? window : globalThis);

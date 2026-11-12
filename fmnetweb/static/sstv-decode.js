/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – SSTV-Decoder (Streaming): PCM Int16 16 kHz -> Bild.
 *
 *  1. Frequenzspur: Mischung auf 1900 Hz, I/Q-Tiefpass (FIR), Momentan-
 *     frequenz aus der Phasendifferenz. fr[k] gehört zu Eingangssample k.
 *  2. VIS: Vorspann 1900 Hz, Übergang auf 1200 Hz (Startbit), Bits über
 *     Fenstermittel, Stoppbit und Parität geprüft, Code muss bekannt sein.
 *  3. Zeilen: Jede Zeile wird am Ende ihres Sync-Impulses verankert
 *     (Suche ± 30 ms um die Vorhersage). So bleiben Sprünge durch fehlende
 *     Blöcke ohne Folgen für die nächsten Zeilen.
 *  4. Schräglage: mittlere Zeilenlänge aus aufeinanderfolgenden Ankern
 *     (Ausreißer verworfen). Am Ende werden die Anker geglättet
 *     (Median der Abweichungen über 9 Zeilen, erhält Sprünge) und das Bild
 *     neu berechnet.
 *  5. Später Einstieg (nur mit opts.lineAt): Ohne VIS erkennt der Decoder
 *     den Modus an vier gleichmäßigen Sync-Impulsen im Zeilenabstand. Die
 *     Zeilennummer liefert lineAt(mode, ageMs) aus der Zeit seit Beginn der
 *     Sendung (ageMs: wie lange der erste dieser Impulse her ist). Zeilen
 *     davor bleiben schwarz. lineAt liefert null (kein Einstieg erlaubt),
 *     eine Zahl oder NaN (Lage unbekannt). Bei unbekannter oder unplausibler
 *     Lage wird das Bild am Ende so verschoben, dass die letzte empfangene
 *     Zeile unten steht.
 *  6. Wiedereinstieg im laufenden Bild: Auch während eines Bildes sucht der
 *     Decoder nach einem VIS und nach dem Zeilentakt eines anderen Modus.
 *     Wechselt der Sender, endet das alte Bild und das neue beginnt. */
'use strict';
(function (root) {
  const M = (typeof module !== 'undefined' && module.exports)
    ? (root.FMNW_SSTV_MODES || require('./sstv-modes.js')) : root.FMNW_SSTV_MODES;

  const F_CENTER = 1900;
  const LP_TAPS = 33;
  const LP_CUT = 1100;
  const SYNC_THRESH = 1350;
  const SEARCH_MS = 30;
  const MAX_MISSED = 10;      // so viele Zeilen ohne Sync: Sendung zu Ende
  const SMOOTH_MS = 5;        // Glättung für die VIS-Erkennung
  const MIN_LEADER_MS = 100;
  const VIS_START_EXTRA_MS = 40;  // so viel länger darf der VIS-Startton sein
  const TRAIN_LINES = 4;      // später Einstieg: so viele Syncs im Zeilenabstand
  const TRAIN_TOL_MS = 2;     // erlaubte Abweichung je Zeilenabstand
  const TRAIN_KEEP_MS = 2500; // so viel Frequenzspur bleibt für die Suche erhalten
  const TRAIN_LINES_RX = 6;   // Moduswechsel mitten im Bild: strengere Prüfung
  const VIS_LEAD_MS = 610;    // Vorspann + Pause + Vorspann vor dem VIS-Startbit

  function lowpassTaps(n, fc, rate) {
    const h = new Float64Array(n);
    const m = (n - 1) / 2;
    let sum = 0;
    for (let i = 0; i < n; i++) {
      const x = i - m;
      const sinc = x === 0 ? 2 * fc / rate : Math.sin(2 * Math.PI * fc * x / rate) / (Math.PI * x);
      const win = 0.54 - 0.46 * Math.cos(2 * Math.PI * i / (n - 1));
      h[i] = sinc * win;
      sum += h[i];
    }
    for (let i = 0; i < n; i++) h[i] /= sum;
    return h;
  }

  function median(a) {
    const s = a.slice().sort((x, y) => x - y);
    const k = s.length >> 1;
    return s.length & 1 ? s[k] : (s[k - 1] + s[k]) / 2;
  }

  class Decoder {
    constructor(opts) {
      const o = opts || {};
      this.rate = o.rate || 16000;
      this.onStart = o.onStart || (() => {});
      this.onLine = o.onLine || (() => {});
      this.onDone = o.onDone || (() => {});
      this.onUnknown = o.onUnknown || (() => {});
      this.lineAt = o.lineAt || null;
      this.taps = lowpassTaps(LP_TAPS, LP_CUT, this.rate);
      this.reset();
    }

    reset() {
      this.n = 0;                                   // nächstes Eingangssample (absolut)
      this.ri = new Float64Array(LP_TAPS);
      this.rq = new Float64Array(LP_TAPS);
      this.rp = 0;
      this.osc = 0;
      this.pi = 0; this.pq = 0;
      this.fr = new Float32Array(1 << 16);
      this.off = 0;                                 // absoluter Index von fr[0]
      this.len = 0;                                 // absolutes Ende der Frequenzspur
      this.state = 'idle';
      this.scan = 0;                                // VIS-Suche: nächste Position
      this.leaderRun = 0;
      this.sinceLeader = 1e9;
      this.prevSm = 0;
      this.cand = null;
      this.img = null;
      this.ts = 0;                                  // Sync-Suche (später Einstieg)
      this.tRun = 0;                                // Länge des laufenden Sync-Tons
      this.pulses = [];                             // [{end, len}] gefundene Sync-Impulse
    }

    // --- Frequenzspur ------------------------------------------------------
    push(pcm) {
      if (!pcm || !pcm.length) return;
      const D = (LP_TAPS - 1) >> 1;
      const w = 2 * Math.PI * F_CENTER / this.rate;
      const k2f = this.rate / (2 * Math.PI);
      this.ensure(this.len + pcm.length + 1);
      const h = this.taps;
      for (let j = 0; j < pcm.length; j++) {
        const x = pcm[j] / 32768;
        this.ri[this.rp] = x * Math.cos(this.osc);
        this.rq[this.rp] = -x * Math.sin(this.osc);
        this.osc += w;
        if (this.osc > 2 * Math.PI) this.osc -= 2 * Math.PI;
        this.rp = (this.rp + 1) % LP_TAPS;
        let i = 0, q = 0;
        for (let t = 0, p = this.rp; t < LP_TAPS; t++) {
          i += h[t] * this.ri[p];
          q += h[t] * this.rq[p];
          if (++p === LP_TAPS) p = 0;
        }
        const re = i * this.pi + q * this.pq;
        const im = q * this.pi - i * this.pq;
        this.pi = i; this.pq = q;
        this.n++;
        const k = this.n - 1 - D;                 // Index, zu dem dieser Wert gehört
        if (k < 0) continue;
        this.fr[k - this.off] = F_CENTER + Math.atan2(im, re) * k2f;
        this.len = k + 1;
      }
      this.work();
    }

    ensure(absEnd) {
      const need = absEnd - this.off;
      if (need <= this.fr.length) return;
      let cap = this.fr.length;
      while (cap < need) cap *= 2;
      const a = new Float32Array(cap);
      a.set(this.fr.subarray(0, this.len - this.off));
      this.fr = a;
    }

    // Ältere Daten verwerfen (nur im Leerlauf), Puffer bleibt klein
    compact(keepFrom) {
      const drop = Math.min(keepFrom, this.len) - this.off;
      if (drop < this.rate * 2) return;
      this.fr.copyWithin(0, drop, this.len - this.off);
      this.off += drop;
    }

    f(k) { return this.fr[k - this.off]; }

    mean(a, b) {
      a = Math.max(Math.floor(a), this.off);
      b = Math.min(Math.ceil(b), this.len);
      if (b <= a) return 0;
      let s = 0;
      for (let k = a; k < b; k++) s += this.fr[k - this.off];
      return s / (b - a);
    }

    ms(v) { return v * this.rate / 1000; }

    // SSTV-Signal erkannt (Bild läuft oder VIS-Vorspann): für die Stummschaltung
    get active() {
      return this.state === 'rx' || this.cand !== null || this.leaderRun >= MIN_LEADER_MS;
    }

    work() {
      for (;;) {
        if (this.state === 'idle') {
          if (this.findVis()) continue;
          if (!this.lineAt || !this.findTrain()) return;
        } else {
          if (this.nextLine(false)) continue;
          // Bild läuft: neuer VIS oder Zeilentakt eines anderen Modus?
          if (this.findVis()) continue;
          if (this.lineAt && this.findTrain()) continue;
          return;
        }
      }
    }

    // --- VIS ---------------------------------------------------------------
    findVis() {
      const step = Math.round(this.ms(1));
      const half = Math.round(this.ms(SMOOTH_MS) / 2);
      for (;;) {
        if (this.cand !== null) {
          const c = this.cand;
          if (this.len < c + this.ms(300 + VIS_START_EXTRA_MS) + half) return false;
          this.cand = null;
          const vis = this.checkVis(c);
          if (vis && this.state === 'rx') this.endImageAt(c - this.ms(VIS_LEAD_MS));
          if (vis && vis.mode) {
            this.startImage(vis.mode, c + this.ms(300 + vis.offset));
            return true;
          }
          if (vis) this.onUnknown({ vis: vis.code, name: M.visName(vis.code) });
          this.scan = Math.round(c + step);
          this.leaderRun = 0;
          this.sinceLeader = 1e9;
          continue;
        }
        if (this.scan < this.off + half) this.scan = this.off + half;
        if (this.scan + half >= this.len) {
          let keep = this.scan - this.ms(1000);
          if (this.lineAt) keep = Math.min(keep, this.ts - this.ms(TRAIN_KEEP_MS));
          if (this.state === 'idle') this.compact(keep);   // laufendes Bild braucht alle Daten
          return false;
        }
        const sm = this.mean(this.scan - half, this.scan + half);
        if (Math.abs(sm - 1900) < 100) {
          this.leaderRun += 1;
          this.sinceLeader = 0;
        } else {
          if (this.sinceLeader === 0 && this.leaderRun < MIN_LEADER_MS) this.leaderRun = 0;
          this.sinceLeader += 1;
          if (this.sinceLeader > 15) this.leaderRun = 0;
          if (this.leaderRun >= MIN_LEADER_MS && sm < 1550 && this.prevSm >= 1550) {
            // Übergang linear zwischen den beiden Stützstellen
            const frac = (this.prevSm - 1550) / (this.prevSm - sm);
            this.cand = this.scan - step + frac * step;
          }
        }
        this.prevSm = sm;
        this.scan += step;
      }
    }

    // Startton 30 ms laut Standard; manche Sender (gemessen: 60 ms) verlängern ihn.
    // Gesucht wird die erste Bitlage, bei der alle Bits eindeutig sind und
    // Stoppbit, Parität und Moduscode stimmen. Gültiger VIS eines unbekannten
    // Modus: {mode: null, code}.
    checkVis(c) {
      let unknown = null;
      for (let o = 0; o <= VIS_START_EXTRA_MS; o += 5) {
        const code = this.checkVisAt(c, o);
        if (code < 0) continue;
        const mode = M.byVis(code);
        if (mode) return { mode: mode, offset: o, code: code };
        if (unknown === null) unknown = code;
      }
      return unknown === null ? null : { mode: null, code: unknown };
    }

    checkVisAt(c, o) {
      const m = (a, b) => this.mean(c + this.ms(o + a), c + this.ms(o + b));
      const isSync = (v) => v > 1150 && v < 1250;
      if (!isSync(this.mean(c + this.ms(5), c + this.ms(25)))) return -1;
      let code = 0, ones = 0;
      for (let i = 0; i < 8; i++) {
        const v = m(30 * (i + 1) + 5, 30 * (i + 1) + 25);
        let bit;
        if (Math.abs(v - 1100) < 70) bit = 1;
        else if (Math.abs(v - 1300) < 70) bit = 0;
        else return -1;                        // kein eindeutiges Bit (z. B. noch Startton)
        ones += bit;
        if (i < 7) code |= bit << i;
      }
      if (ones & 1) return -1;
      if (!isSync(m(275, 295))) return -1;
      return code;
    }

    // --- Später Einstieg: Sync-Impulse im Zeilenabstand -----------------------
    findTrain() {
      if (this.ts < this.off) this.ts = this.off;
      if (this.ts < this.scan - this.ms(TRAIN_KEEP_MS)) this.ts = Math.round(this.scan - this.ms(TRAIN_KEEP_MS));
      for (; this.ts < this.len; this.ts++) {
        if (this.f(this.ts) < SYNC_THRESH) { this.tRun++; continue; }
        if (this.tRun > 0) {
          const p = { end: this.ts, len: this.tRun };
          this.tRun = 0;
          const old = this.ts - this.ms(TRAIN_KEEP_MS);
          while (this.pulses.length && this.pulses[0].end < old) this.pulses.shift();
          this.pulses.push(p);
          if (this.checkTrain(p)) { this.ts++; return true; }
        }
      }
      return false;
    }

    // Passt der neue Impuls p mit drei Vorgängern im Zeilenabstand zu einem Modus?
    // Während eines Bildes zählen nur andere Modi, mit strengerer Prüfung.
    checkTrain(p) {
      const tol = this.ms(TRAIN_TOL_MS);
      const cur = this.state === 'rx' ? this.img.mode : null;
      const need = cur ? TRAIN_LINES_RX : TRAIN_LINES;
      for (const mode of Object.values(M.MODES)) {
        if (mode === cur) continue;
        const L = this.ms(mode.syncMs);
        const fits = (q) => q.len >= 0.5 * L && q.len <= 1.8 * L;
        if (!fits(p)) continue;
        const P = this.ms(mode.lineMs);
        let first = p, ok = true;
        for (let i = 1; i < need && ok; i++) {
          const want = p.end - i * P;
          const q = this.pulses.find((e) => Math.abs(e.end - want) <= tol && fits(e));
          if (q) first = q; else ok = false;
        }
        if (!ok) continue;
        // Keine weiteren Impulse dazwischen (Robot36 hat doppelt so viele wie Robot72)
        const between = this.pulses.filter((e) => fits(e) && e.end > first.end + tol
                                            && e.end < p.end - tol).length;
        if (between > need - 2) continue;
        const a = first.end - L;                     // Beginn des ersten Syncs
        let y0 = this.lineAt(mode, (this.len - a) * 1000 / this.rate);
        if (y0 === null || y0 === undefined) { this.pulses = []; return false; }
        // Lage unbekannt oder unplausibel (z. B. zweites Bild im selben Durchgang)
        const blind = typeof y0 !== 'number' || !isFinite(y0) || y0 < -need
          || y0 > mode.height * 0.9 - need;
        y0 = blind ? 0 : Math.max(0, Math.min(mode.height - need, Math.round(y0)));
        if (mode.color === 'yuv420') {
          // Trenner nach Y: 1500 Hz in geraden, 2300 Hz in ungeraden Zeilen
          const sep = this.mean(a + this.ms(100.5), a + this.ms(104));
          const par = sep < 1900 ? 0 : 1;
          if ((y0 & 1) !== par) y0 += y0 + 1 < mode.height ? 1 : -1;
        }
        if (cur) this.endImageAt(a);
        this.pulses = [];
        this.startImage(mode, a, y0, blind);
        return true;
      }
      return false;
    }

    // --- Bild --------------------------------------------------------------
    // t0: Beginn des Syncs von Zeile y0 (0 nach VIS, sonst später Einstieg)
    // blind: Lage unbekannt, am Ende unten ausrichten
    startImage(mode, t0, y0, blind) {
      const P0 = this.ms(mode.lineMs);
      y0 = y0 || 0;
      if (this.ts < t0) { this.ts = Math.floor(t0); this.tRun = 0; this.pulses = []; }
      this.img = {
        mode: mode, t0: t0 - y0 * P0, P0: P0, rate: 1, y: y0, y0: y0, blind: !!blind,
        anchor: new Float64Array(mode.height), found: new Uint8Array(mode.height),
        vals: new Array(mode.height), missed: 0, diffs: [],
        rgba: new Uint8ClampedArray(mode.width * mode.height * 4),
      };
      for (let i = 3; i < this.img.rgba.length; i += 4) this.img.rgba[i] = 255;
      this.state = 'rx';
      this.onStart({ mode: mode, y0: y0, blind: !!blind });
    }

    // Zeile y verarbeiten, sobald genug Daten da sind. force: mit dem, was da ist.
    nextLine(force) {
      const im = this.img;
      const mode = im.mode;
      if (im.y >= mode.height) { this.finalize(); return true; }
      const y = im.y;
      const P = im.P0 * im.rate;
      const pred = y === im.y0 ? im.t0 + y * im.P0 : im.anchor[y - 1] + P;
      // Fenster wächst nach verfehlten Zeilen (mehrere Blockverluste hintereinander)
      const W = Math.min(this.ms(SEARCH_MS) * (1 + im.missed), P * 0.45);
      const L = this.ms(mode.syncMs);
      // Suche braucht Daten bis Sync-Ende + W, das Lesen die ganze Zeile
      if (this.len < pred + L + W + L / 2 + 1) {
        if (!force) return false;
        if (this.len < pred + L + P * 0.5) { this.finalize(); return true; }
      }
      let a = this.findSync(pred, W, L);
      const lineEnd = (a !== null ? a : pred) + P + 1;  // ganze Zeile; Signalende: finish()
      if (this.len < lineEnd) {
        if (!force) return false;
        if (this.len < (a !== null ? a : pred) + P * 0.5) { this.finalize(); return true; }
      }
      if (a !== null) {
        im.anchor[y] = a; im.found[y] = 1; im.missed = 0;
        if (y > 0 && im.found[y - 1]) {
          const d = a - im.anchor[y - 1];
          if (Math.abs(d - im.P0) < im.P0 * 0.01) {
            im.diffs.push(d);
            if (im.diffs.length >= 4) {
              let s = 0;
              for (const v of im.diffs) s += v;
              im.rate = s / im.diffs.length / im.P0;
            }
          }
        }
      } else {
        im.anchor[y] = pred; im.found[y] = 0; im.missed += 1;
      }
      im.vals[y] = this.readLine(mode, y, im.anchor[y], im.rate);
      im.y = y + 1;
      // Zeilen davor sind jetzt prüfbar (Abstand zum Sync dieser Zeile)
      if (im.found[y]) {
        for (let j = y - 1; j >= 0; j--) {
          if (im.found[j]) {
            if (this.damaged(j)) { this.repair(j); this.paint(j, true); }
            break;
          }
        }
      }
      if (!im.found[y]) this.repair(y);
      this.paint(y, true);
      if (im.missed >= MAX_MISSED) { this.finalize(); return true; }
      if (im.y >= mode.height) { this.finalize(); return true; }
      return true;
    }

    // Zeile unbrauchbar: kein Sync, oder zu kurz (fehlender Block mitten in der Zeile)
    damaged(y) {
      const im = this.img;
      if (!im.found[y]) return true;
      let j = y + 1;                       // nächster gefundener Sync
      while (j < im.y && !im.found[j]) j++;
      if (j >= im.y) return false;
      return im.anchor[j] - im.anchor[y] < (j - y) * im.P0 * im.rate - this.ms(5);
    }

    // Kanalwerte aus der nächsten brauchbaren Zeile (Robot36: Chroma gleicher Parität)
    repair(y) {
      const im = this.img;
      const ok = (j) => j >= 0 && j < im.y && im.vals[j] && !this.damaged(j);
      const near = (step0) => {
        for (let d = step0; d < im.y; d += step0) {
          if (ok(y - d)) return y - d;
        }
        for (let d = step0; d < im.y; d += step0) {
          if (ok(y + d)) return y + d;
        }
        return -1;
      };
      const src = near(1);
      if (src < 0) return;
      if (im.mode.color === 'yuv420') {
        const ch = (y & 1) ? 'u' : 'v';
        const cs = near(2);
        const v = { y: im.vals[src].y };
        v[ch] = cs >= 0 ? im.vals[cs][ch] : im.vals[y][ch];
        im.vals[y] = v;
      } else {
        im.vals[y] = im.vals[src];
      }
    }

    // Ende des Sync-Impulses suchen; liefert den Beginn (Ende - L) oder null
    findSync(pred, W, L) {
      const a0 = Math.max(this.off, Math.floor(pred + L - W - L));
      const a1 = Math.min(this.len, Math.ceil(pred + L + W + L / 2));
      const n = a1 - a0;
      if (n <= L) return null;
      const cs = new Int32Array(n + 1);
      for (let k = 0; k < n; k++) cs[k + 1] = cs[k] + (this.fr[a0 + k - this.off] < SYNC_THRESH ? 1 : 0);
      const Li = Math.round(L);
      const Hi = Math.round(L / 2);
      const lo = Math.max(Li, Math.round(pred + L - W) - a0);
      const hi = Math.min(n - Hi, Math.round(pred + L + W) - a0);
      let best = -1e9, bestK = -1;
      const target = pred + L - a0;
      for (let k = lo; k <= hi; k++) {
        const inside = cs[k] - cs[k - Li];
        const after = cs[k + Hi] - cs[k];
        const sc = inside - 2 * after;
        if (sc > best || (sc === best && Math.abs(k - target) < Math.abs(bestK - target))) {
          best = sc; bestK = k;
        }
      }
      if (bestK < 0) return null;
      const inside = cs[bestK] - cs[bestK - Li];
      const after = cs[bestK + Hi] - cs[bestK];
      if (inside < 0.6 * Li || after > 0.2 * Hi) return null;
      return a0 + bestK - L;
    }

    readLine(mode, y, anchor, rate) {
      const out = {};
      const w = mode.width;
      const lineMs = mode.line(y).reduce((t, s) => t + s.ms, 0);
      const guard = (LP_TAPS - 1) / 2;   // Filter verschmiert den folgenden Sync
      for (const c of M.channels(mode, y)) {
        const start = anchor + this.ms(c.startMs) * rate;
        const pw = this.ms(c.ms) * rate / w;
        // Kanal am Zeilenende: Lesefenster nicht in den nächsten Sync ragen lassen.
        const last = Math.abs(c.startMs + c.ms - lineMs) < 1e-6;
        // ... und nicht über das Datenende hinaus (letzte Zeile über finish())
        // Folgeton (Trenner/Sync) wird vom Filter ins Kanalende verschmiert
        const stop = Math.min(start + this.ms(c.ms) * rate - (last ? guard : guard / 2), this.len);
        const v = new Float32Array(w);
        let prev = null;
        for (let x = 0; x < w; x++) {
          const a = start + x * pw;
          const b = Math.min(a + pw, stop);
          // Ohne volles Sample im Fenster: Wert des Pixels davor übernehmen
          const f = b - a >= 1 ? this.mean(a, b) : 0;
          if (f === 0 && prev !== null) v[x] = prev;
          else v[x] = f === 0 ? 0 : M.valueForFreq(f);
          prev = v[x];
        }
        out[c.ch] = v;
      }
      return out;
    }

    // RGB der Zeile y aus den Kanalwerten; Robot36 braucht das Zeilenpaar
    paint(y, live) {
      const im = this.img;
      const mode = im.mode;
      const rows = mode.color === 'yuv420' && (y & 1) ? [y - 1, y] : [y];
      for (const r of rows) {
        this.paintRow(r);
        if (live) {
          const w = mode.width;
          this.onLine(r, im.rgba.subarray(r * w * 4, (r + 1) * w * 4), im.y / mode.height);
        }
      }
    }

    paintRow(y) {
      const im = this.img;
      const mode = im.mode;
      const w = mode.width;
      const v = im.vals[y];
      if (!v) return;
      const o = im.rgba;
      const base = y * w * 4;
      if (mode.color === 'yuv420' || mode.color === 'yuv') {
        const e = mode.color === 'yuv' ? v : im.vals[y & ~1];
        const d = mode.color === 'yuv' ? v : im.vals[y | 1];
        const V = e && e.v, U = d && d.u;
        for (let x = 0; x < w; x++) {
          const c = M.yuvToRgb(v.y[x], U ? U[x] : 128, V ? V[x] : 128);
          o[base + x * 4] = c[0]; o[base + x * 4 + 1] = c[1]; o[base + x * 4 + 2] = c[2];
        }
      } else {
        for (let x = 0; x < w; x++) {
          o[base + x * 4] = v.r[x]; o[base + x * 4 + 1] = v.g[x]; o[base + x * 4 + 2] = v.b[x];
        }
      }
    }

    // Bild endet bei pos (Beginn des neuen Signals): Zeilen danach verwerfen
    endImageAt(pos) {
      const im = this.img;
      if (!im) return;
      while (im.y > im.y0 && im.anchor[im.y - 1] + im.P0 * im.rate > pos + this.ms(SEARCH_MS)) im.y--;
      this.finalize();
    }

    // Lage unbekannt: Zeilen so verschieben, dass die letzte unten steht
    alignBottom() {
      const im = this.img;
      const H = im.mode.height;
      let s = H - im.y;
      if (im.mode.color === 'yuv420') s &= ~1;     // Chroma-Parität bleibt
      if (s <= 0) return;
      im.anchor.copyWithin(s, 0, im.y);
      im.found.copyWithin(s, 0, im.y);
      im.found.fill(0, 0, s);
      im.vals = new Array(s).concat(im.vals.slice(0, im.y));
      im.vals.length = H;
      im.t0 -= s * im.P0 * im.rate;
      im.y0 += s;
      im.y += s;
      im.rgba.fill(0);
      for (let i = 3; i < im.rgba.length; i += 4) im.rgba[i] = 255;
    }

    // Anker glätten, Bild neu berechnen, melden; danach wieder VIS-Suche
    finalize() {
      const im = this.img;
      const mode = im.mode;
      const end = im.y > im.y0 ? im.anchor[im.y - 1] + im.P0 * im.rate : im.t0 + im.y0 * im.P0;
      if (im.blind && im.y - im.y0 >= mode.height * 0.1) this.alignBottom();
      const Y = im.y;
      const Y0 = im.y0;
      if (Y - Y0 >= mode.height * 0.1) {
        const P = im.P0 * im.rate;
        const res = new Float64Array(Y);
        for (let y = Y0; y < Y; y++) res[y] = im.anchor[y] - (im.t0 + y * P);
        const tol = this.ms(2);
        let lastRes = null;
        for (let y = Y0; y < Y; y++) {
          // Glätten nur innerhalb desselben Abschnitts (Sprünge bleiben erhalten)
          let a;
          if (im.found[y]) {
            const near = [];
            for (let j = Math.max(Y0, y - 4); j <= Math.min(Y - 1, y + 4); j++) {
              if (im.found[j] && Math.abs(res[j] - res[y]) <= tol) near.push(res[j]);
            }
            lastRes = median(near);
            a = im.t0 + y * P + lastRes;
          } else {
            a = lastRes !== null ? im.t0 + y * P + lastRes : im.anchor[y];
          }
          im.vals[y] = this.readLine(mode, y, a, im.rate);
        }
        for (let y = Y0; y < Y; y++) if (this.damaged(y)) this.repair(y);
        for (let y = Y0; y < Y; y++) this.paintRow(y);
        this.onDone({
          mode: mode, width: mode.width, height: mode.height, rgba: im.rgba,
          partial: Y < mode.height || Y0 > 0, firstLine: Y0, blind: im.blind,
          slantPpm: Math.round((im.rate - 1) * 1e6),
        });
      }
      this.img = null;
      this.state = 'idle';
      // Die Suche lief während des Bildes mit; nur zurückgebliebene Zeiger vorziehen
      if (this.scan < end) {
        this.scan = Math.round(end);
        this.leaderRun = 0;
        this.sinceLeader = 1e9;
        this.prevSm = 0;
        this.cand = null;
      }
      if (this.ts < end) { this.ts = Math.round(end); this.tRun = 0; }
      this.pulses = this.pulses.filter((q) => q.end > end);   // eigene Syncs vergessen
    }

    // Sender hat aufgehört: Teilbild abschließen
    finish() {
      if (this.state === 'rx') {
        while (this.state === 'rx') this.nextLine(true);
      }
      this.reset();
    }
  }

  const api = { Decoder: Decoder };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_SSTV_DEC = api;
})(typeof window !== 'undefined' ? window : globalThis);

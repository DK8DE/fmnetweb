/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – SSTV-Decoder (Streaming): PCM Int16 16 kHz -> Bild.
 *
 *  1. Frequenzspur: Mischung auf 1900 Hz, I/Q-Tiefpass (FIR), Momentan-
 *     frequenz aus der Phasendifferenz. fr[k] gehört zu Eingangssample k.
 *  2. VIS: Vorspann 1900 Hz, Übergang auf 1200 Hz (Startbit), Bits über
 *     Fenstermittel, Stoppbit und Parität geprüft, Code muss bekannt sein.
 *     Daten 0x23 mit Paritätsbit 0: 16-Bit-VIS, es folgen 8 weitere Bits.
 *  3. Perioden: Jede Sync-Periode wird am Ende ihres Sync-Impulses verankert
 *     (Suche ± 30 ms, bei langen Perioden 6,5 %, um die Vorhersage; bei
 *     Misserfolg einmal davor). So bleiben Sprünge durch fehlende
 *     Blöcke ohne Folgen für die nächsten Perioden. Eine Periode trägt
 *     mode.rows Bildzeilen (PD, MP: zwei); der Sync liegt mode.syncAt nach
 *     Periodenbeginn (Scottie: vor dem Rotkanal), die Kanäle davor werden
 *     rückwärts vom Sync gelesen. Anker, Kanalwerte usw. gelten je Periode.
 *  4. Schräglage: mittlere Zeilenlänge aus aufeinanderfolgenden Ankern
 *     (Ausreißer verworfen). Am Ende werden die Anker geglättet
 *     (Median der Abweichungen über 9 Perioden, erhält Sprünge) und das Bild
 *     neu berechnet.
 *  5. Später Einstieg (nur mit opts.lineAt): Ohne VIS erkennt der Decoder
 *     den Modus an vier gleichmäßigen Sync-Impulsen im Periodenabstand. Passen
 *     mehrere Modi, gewinnt die längste Periode; bei gleicher Periode kein
 *     Einstieg (falscher Modus ist schlimmer als keiner). Die Periode liefert
 *     lineAt(mode, ageMs) aus der Zeit seit Beginn der Sendung (ageMs: wie
 *     lange der erste dieser Impulse her ist). Zeilen davor bleiben schwarz.
 *     lineAt liefert null (kein Einstieg erlaubt), eine Zahl oder NaN (Lage
 *     unbekannt). Bei unbekannter oder unplausibler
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
  // Sprachprofil (SILK): Nach einem weißen Zeilenende liegt im Sync noch 2300 Hz,
  // die Momentanfrequenz schwankt dann zwischen 950 und 1950 Hz (Schwebung), ihr
  // Mittel bleibt bei 1200 Hz. Findet die Suche keinen Sync, sucht sie ein zweites
  // Mal auf der über SYNC_SMOOTH_MS gemittelten Spur, dann mit strengerer Annahme.
  const SYNC_SMOOTH_MS = 1;
  const SYNC_SMOOTH_INSIDE = 0.85;
  // Lange Perioden (bis 1,4 s) verlieren öfter mehrere 20-ms-Blöcke in einer Periode:
  // Suchfenster mindestens dieser Anteil der Periode (alte Modi bleiben bei 30 ms)
  const SEARCH_FRAC = 0.065;
  const MAX_MISSED = 10;      // so viele Zeilen ohne Sync: Sendung zu Ende
  const SMOOTH_MS = 5;        // Glättung für die VIS-Erkennung
  const MIN_LEADER_MS = 100;
  const VIS_START_EXTRA_MS = 40;  // so viel länger darf der VIS-Startton sein
  const TRAIN_LINES = 4;      // später Einstieg: so viele Syncs im Zeilenabstand
  const TRAIN_TOL_MS = 2;     // erlaubte Abweichung je Zeilenabstand
  const TRAIN_LINES_RX = 6;   // Moduswechsel mitten im Bild: strengere Prüfung
  // So viel Frequenzspur bleibt für die Suche erhalten: die Impulskette des
  // längsten Modus plus eine Periode (Kanäle vor dem ersten Sync)
  const TRAIN_KEEP_MS = Math.max(2500, (TRAIN_LINES_RX + 1)
    * Math.max(...Object.values(M.MODES).map((m) => m.lineMs)));
  const VIS_EXT_EXTRA_MS = 240;  // 16-Bit-VIS: 8 Bits mehr
  // Pegel: SSTV ist ein Ton konstanter Amplitude. Rahmenersatz (PLC) nach einem
  // verlorenen Opus-Paket und der Rahmen danach brechen im Pegel ein oder schießen
  // über (gemessen 0 … 3,6 × Pegel, saubere Rahmen 0,37 … 1,28); dort ist die
  // Frequenz unbrauchbar (Ausreißer bis 3 kHz). Solche Pixel werden ersetzt.
  const LVL_TC = 1600;         // Zeitkonstante des laufenden Pegels (Samples, 100 ms)
  const LVL_LO = 0.3;          // gültig: Betrag zwischen LVL_LO und LVL_HI × Pegel
  const LVL_HI = 1.6;
  const LVL_DEEP = 0.08;       // so tief geht der Ersatzrahmen, Schwund nicht
  const LVL_RUN_MS = 30;       // Pegelloch bis zu dieser Länge: Rahmenersatz
  const LVL_BACK_MS = 24;      // ein Opus-Rahmen (20 ms) plus Filter vor dem Einschwingen
  const LVL_FWD_MS = 4;
  const LVL_MIN_N = 4;         // ab so vielen Samples außerhalb des Pegels
  // Der Betrag relativ zum Pegel wird nur mit LVL_DEEP, LVL_LO und LVL_HI verglichen:
  // gespeichert wird deshalb nur die Klasse (1 Byte statt 4 je Sample)
  const AM_SILENT = 0;         // Betrag unter SILENT_MAG: Stille, Frequenz ohne Aussage
  const AM_DEEP = 1;           // < LVL_DEEP
  const AM_LOW = 2;            // LVL_DEEP … < LVL_LO
  const AM_OK = 3;             // LVL_LO … LVL_HI
  const AM_HIGH = 4;           // > LVL_HI
  // Betrag nach dem Tiefpass (Ton mit Amplitude A: A/2), 5e-4 entspricht rund -60 dBFS.
  // Bei digitaler Stille (Noise Gate des Senders) ergibt die Phasendifferenz genau
  // 0 und damit 1900 Hz; ohne diese Grenze gilt jede Sprechpause als VIS-Vorton.
  const SILENT_MAG = 5e-4;
  function amClass(r) {
    const v = Math.fround(r);  // wie früher als Float32 gespeichert und verglichen
    return v < LVL_DEEP ? AM_DEEP : v < LVL_LO ? AM_LOW : v > LVL_HI ? AM_HIGH : AM_OK;
  }
  const BUF_MIN = 1 << 16;     // Mindestgröße der Frequenzspur (Samples)
  const RESERVE_FRAC = 0.02;   // Bildbeginn: Platz für das ganze Bild plus Takt-Reserve
  const RESERVE_MS = 2000;     // ... und Nachlauf
  // Frequenzausreißer: weit außerhalb aller SSTV-Töne (Sync 1200, Weiß 2300 Hz) und
  // des Überschwingens an Tonsprüngen; gemessen im Ersatzrahmen −4900 … 9900 Hz
  const PIX_MIN = 600;
  const PIX_MAX = 3000;
  const FILL_MAX_SHARE = 0.5;  // mehr markiert: Kanal unverändert lassen
  const FILL_MAX = 4;          // so viele Perioden weit wird ein Ersatzpixel gesucht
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
      this.fr = new Float32Array(BUF_MIN);
      this.am = new Uint8Array(BUF_MIN);            // Pegelklasse (amClass)
      this.lvl = 0;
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
        const mag = Math.sqrt(i * i + q * q);
        if (this.lvl === 0) this.lvl = mag;
        this.am[k - this.off] = mag < SILENT_MAG ? AM_SILENT : amClass(this.lvl > 0 ? mag / this.lvl : 1);
        // Pegel langsam nachführen, Ausreißer nur begrenzt
        this.lvl += (Math.min(Math.max(mag, 0.5 * this.lvl), 2 * this.lvl) - this.lvl) / LVL_TC;
        this.len = k + 1;
      }
      this.work();
    }

    ensure(absEnd) {
      const need = absEnd - this.off;
      if (need <= this.fr.length) return;
      let cap = this.fr.length;
      while (cap < need) cap *= 2;
      this.resize(cap);
    }

    // Puffer auf cap Samples umlegen (Inhalt bis len bleibt)
    resize(cap) {
      const used = this.len - this.off;
      const a = new Float32Array(cap);
      a.set(this.fr.subarray(0, used));
      this.fr = a;
      const b = new Uint8Array(cap);
      b.set(this.am.subarray(0, used));
      this.am = b;
    }

    // Bildbeginn: Platz bis absEnd einmal anlegen, ohne Verdoppeln während des Bildes
    reserve(absEnd) {
      const need = Math.ceil(absEnd - this.off);
      if (need > this.fr.length) this.resize(need);
    }

    // Ältere Daten verwerfen (nur im Leerlauf), Puffer bleibt klein
    compact(keepFrom) {
      const drop = Math.min(keepFrom, this.len) - this.off;
      if (drop < this.rate * 2) return;
      this.fr.copyWithin(0, drop, this.len - this.off);
      this.am.copyWithin(0, drop, this.len - this.off);
      this.off += drop;
      // Nach einem langen Bild wieder verkleinern
      const used = this.len - this.off;
      if (this.fr.length > BUF_MIN && used < this.fr.length / 4) {
        let cap = BUF_MIN;
        while (cap < 2 * used) cap *= 2;
        if (cap < this.fr.length) this.resize(cap);
      }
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

    // Pegelfehler im Kanal [start, stop): null, wenn keiner; sonst eine Funktion, die
    // für ein Pixelfenster [a, b) sagt, ob es betroffen ist. Fehlerhaft ist ein Sample
    //  (a) in einem Pegelloch unter LVL_LO, das höchstens LVL_RUN_MS lang ist und
    //      tiefer als LVL_DEEP reicht, oder das einen Frequenzausreißer enthält
    //      (Ersatzrahmen: etwa ein Rahmen bis fast 0, bei zwei verlorenen Rahmen
    //      länger, dann mit Phasensprüngen; Schwund, Pegelstufen und Einbrüche im
    //      Funkweg sind länger, gehen nicht so tief oder bleiben ein sauberer Ton), oder
    //  (b) außerhalb LVL_LO … LVL_HI und zugleich mit einer Frequenz außerhalb aller
    //      SSTV-Töne (Phasensprung bei Pegeleinbruch).
    // Der Ersatzrahmen selbst setzt oft den vorigen Ton mit richtigem Pegel fort,
    // auffällig ist erst das Einschwingen danach: deshalb zählt ein Fehler bis
    // LVL_BACK_MS nach dem Pixel (und LVL_FWD_MS davor). Ab LVL_MIN_N Samples.
    levelSpan(start, stop) {
      const back = this.ms(LVL_BACK_MS), fwd = this.ms(LVL_FWD_MS);
      const s0 = Math.max(this.off, Math.floor(start - fwd));
      const s1 = Math.min(this.len, Math.ceil(stop + back));
      if (s1 <= s0) return null;
      const run = Math.round(this.ms(LVL_RUN_MS));
      const e0 = Math.max(this.off, s0 - run - 1);
      const e1 = Math.min(this.len, s1 + run + 1);
      const fault = new Uint8Array(e1 - e0);
      for (let k = e0; k < e1; k++) {
        const c = this.am[k - this.off];
        const f = this.fr[k - this.off];
        if (c !== AM_OK && (f < PIX_MIN || f > PIX_MAX)) fault[k - e0] = 1;
      }
      for (let k = e0; k < e1;) {             // Pegellöcher
        if (this.am[k - this.off] > AM_LOW) { k++; continue; }
        let m = k, spike = false, deep = false;
        for (; m < e1 && this.am[m - this.off] <= AM_LOW; m++) {
          const f = this.fr[m - this.off];
          if (f < PIX_MIN || f > PIX_MAX) spike = true;
          if (this.am[m - this.off] <= AM_DEEP) deep = true;
        }
        if ((m - k <= run && deep) || spike) fault.fill(1, k - e0, m - e0);
        k = m;
      }
      const n = s1 - s0;
      const cs = new Int32Array(n + 1);
      for (let k = s0; k < s1; k++) cs[k - s0 + 1] = cs[k - s0] + fault[k - e0];
      if (cs[n] < LVL_MIN_N) return null;
      return (a, b) => {
        const lo = Math.min(n, Math.max(0, Math.floor(a - fwd) - s0));
        const hi = Math.min(n, Math.max(0, Math.ceil(b + back) - s0));
        return cs[hi] - cs[lo] >= LVL_MIN_N;
      };
    }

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
          const vis = this.checkVis(c);
          if (vis === 'wait') return false;        // 16-Bit-VIS: weitere Bits abwarten
          this.cand = null;
          if (vis && this.state === 'rx') this.endImageAt(c - this.ms(VIS_LEAD_MS));
          if (vis && vis.mode) {
            const m = vis.mode;
            const ext = vis.ext !== undefined ? VIS_EXT_EXTRA_MS : 0;
            const visEnd = c + this.ms(300 + vis.offset + ext);
            this.startImage(m, visEnd + this.ms(M.syncTimeMs(m, 0) - M.visMs(m)));
            return true;
          }
          if (vis) this.onUnknown({ vis: vis.code, name: vis.name });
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
        const silent = this.am[Math.round(this.scan) - this.off] === AM_SILENT;
        if (!silent && Math.abs(sm - 1900) < 100) {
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
    // Modus: {mode: null, code, name}. 'wait': 16-Bit-VIS, Daten fehlen noch.
    checkVis(c) {
      let unknown = null;
      for (let o = 0; o <= VIS_START_EXTRA_MS; o += 5) {
        const r = this.checkVisAt(c, o);
        if (r === 'wait') return 'wait';
        if (r === null) continue;
        const ext = r.ext;
        const mode = ext !== undefined ? M.byVisExt(ext) : M.byVis(r.code);
        if (mode) return { mode: mode, offset: o, code: r.code, ext: ext };
        if (unknown === null) {
          unknown = { mode: null, code: r.code,
                      name: ext !== undefined ? M.visName(0x23, ext) : M.visName(r.code) };
        }
      }
      return unknown;
    }

    // Bits ab Startbit c (Startton um o ms verlängert): {code}, bei 16-Bit-VIS
    // {code: 0x23 | ext << 8, ext}; null wenn ungültig.
    checkVisAt(c, o) {
      const m = (a, b) => this.mean(c + this.ms(o + a), c + this.ms(o + b));
      const isSync = (v) => v > 1150 && v < 1250;
      const bit = (i) => {
        const v = m(30 * (i + 1) + 5, 30 * (i + 1) + 25);
        if (Math.abs(v - 1100) < 70) return 1;
        if (Math.abs(v - 1300) < 70) return 0;
        return -1;                             // kein eindeutiges Bit (z. B. noch Startton)
      };
      if (!isSync(this.mean(c + this.ms(5), c + this.ms(25)))) return null;
      let code = 0, ones = 0, b = 0;
      for (let i = 0; i < 8; i++) {
        b = bit(i);
        if (b < 0) return null;
        ones += b;
        if (i < 7) code |= b << i;
      }
      if (code === 0x23 && b === 0) {
        // 16-Bit-VIS: 8 weitere Bits mit gleicher Bitzeit, danach das Stoppbit
        if (this.len < c + this.ms(o + 300 + VIS_EXT_EXTRA_MS)) return 'wait';
        let ext = 0;
        for (let i = 8; i < 16; i++) {
          const e = bit(i);
          if (e < 0) return null;
          ext |= e << (i - 8);
        }
        if (!isSync(m(515, 535))) return null;
        return { code: 0x23 | (ext << 8), ext: ext };
      }
      if (ones & 1) return null;
      if (!isSync(m(275, 295))) return null;
      return { code: code };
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

    // Passt der neue Impuls p mit drei Vorgängern im Periodenabstand zu einem Modus?
    // Während eines Bildes zählen nur andere Modi, mit strengerer Prüfung.
    checkTrain(p) {
      const tol = this.ms(TRAIN_TOL_MS);
      const cur = this.state === 'rx' ? this.img.mode : null;
      const need = cur ? TRAIN_LINES_RX : TRAIN_LINES;
      const cands = [];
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
        cands.push({ mode: mode, first: first });
      }
      if (!cands.length) return false;
      // Mehrere Modi: die längste vollständige Periode gewinnt; zwei mit gleicher
      // Periode sind nicht zu unterscheiden, dann lieber kein Einstieg.
      cands.sort((x, y) => y.mode.lineMs - x.mode.lineMs);
      const mode = cands[0].mode;
      if (cands.length > 1 && this.ms(mode.lineMs - cands[1].mode.lineMs) <= tol) return false;
      const a = cands[0].first.end - this.ms(mode.syncMs);   // Beginn des ersten Syncs
      let p0 = this.lineAt(mode, (this.len - a) * 1000 / this.rate);
      if (p0 === null || p0 === undefined) { this.pulses = []; return false; }
      // Lage unbekannt oder unplausibel (z. B. zweites Bild im selben Durchgang)
      const blind = typeof p0 !== 'number' || !isFinite(p0) || p0 < -need
        || p0 > mode.lines * 0.9 - need;
      p0 = blind ? 0 : Math.max(0, Math.min(mode.lines - need, Math.round(p0)));
      if (mode.color === 'yuv420') {
        // Trenner nach Y: 1500 Hz in geraden, 2300 Hz in ungeraden Zeilen
        const sep = this.mean(a + this.ms(100.5), a + this.ms(104));
        const par = sep < 1900 ? 0 : 1;
        if ((p0 & 1) !== par) p0 += p0 + 1 < mode.lines ? 1 : -1;
      }
      if (cur) this.endImageAt(a);
      this.pulses = [];
      this.startImage(mode, a, p0, blind);
      return true;
    }

    // --- Bild --------------------------------------------------------------
    // Alles hier zählt in Sync-Perioden p (Bildzeilen: p·rows bis p·rows + rows − 1).
    // t0: Beginn des Syncs von Periode p0 (0 nach VIS, sonst später Einstieg)
    // blind: Lage unbekannt, am Ende unten ausrichten
    startImage(mode, t0, p0, blind) {
      const P0 = this.ms(mode.lineMs);
      p0 = p0 || 0;
      if (this.ts < t0) { this.ts = Math.floor(t0); this.tRun = 0; this.pulses = []; }
      this.img = {
        mode: mode, t0: t0 - p0 * P0, P0: P0, rate: 1, p: p0, p0: p0, blind: !!blind,
        anchor: new Float64Array(mode.lines), found: new Uint8Array(mode.lines),
        vals: new Array(mode.lines), missed: 0, diffs: [],
        rgba: new Uint8ClampedArray(mode.width * mode.height * 4),
      };
      for (let i = 3; i < this.img.rgba.length; i += 4) this.img.rgba[i] = 255;
      this.reserve(this.img.t0 + mode.lines * P0 * (1 + RESERVE_FRAC) + this.ms(RESERVE_MS));
      this.state = 'rx';
      this.onStart({ mode: mode, y0: p0 * mode.rows, blind: !!blind });
    }

    // Vom Sync-Beginn (Anker) bis zum Periodenende, mit Schräglage
    tail(im) { return (im.P0 - this.ms(im.mode.syncAt)) * im.rate; }

    // Periode p verarbeiten, sobald genug Daten da sind. force: mit dem, was da ist.
    nextLine(force) {
      const im = this.img;
      const mode = im.mode;
      if (im.p >= mode.lines) { this.finalize(); return true; }
      const p = im.p;
      const P = im.P0 * im.rate;
      const pred = p === im.p0 ? im.t0 + p * im.P0 : im.anchor[p - 1] + P;
      // Fenster wächst nach verfehlten Perioden (mehrere Blockverluste hintereinander)
      const W0 = Math.max(this.ms(SEARCH_MS), im.P0 * SEARCH_FRAC);
      const W = Math.min(W0 * (1 + im.missed), P * 0.45);
      const L = this.ms(mode.syncMs);
      // Suche braucht Daten bis Sync-Ende + W, das Lesen die ganze Periode
      if (this.len < pred + L + W + L / 2 + 1) {
        if (!force) return false;
        // weniger als eine halbe Periode übrig
        if (this.len < pred + L + this.tail(im) - P * 0.5) { this.finalize(); return true; }
      }
      let a = this.findSync(pred, W, L);
      // Mehrere fehlende Blöcke in der Periode davor: Sync liegt früher als das
      // Fenster (Verluste machen ihn nur früher). Zweite Suche davor, solange sie
      // nicht bis zum Sync der Vorperiode reicht.
      if (a === null && im.missed === 0 && 3 * W < 0.5 * P) a = this.findSync(pred - 2 * W, W, L);
      // Sync durch den Sprachcodec verzerrt: gemittelte Spur
      if (a === null) a = this.findSync(pred, W, L, true);
      const base = a !== null ? a : pred;
      const end = base + this.tail(im) + 1;          // ganze Periode; Signalende: finish()
      if (this.len < end) {
        if (!force) return false;
        if (this.len < base + this.tail(im) - P * 0.5) { this.finalize(); return true; }
      }
      if (a !== null) {
        im.anchor[p] = a; im.found[p] = 1; im.missed = 0;
        if (p > 0 && im.found[p - 1]) {
          const d = a - im.anchor[p - 1];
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
        im.anchor[p] = pred; im.found[p] = 0; im.missed += 1;
      }
      im.vals[p] = this.readLine(mode, p, im.anchor[p], im.rate);
      im.p = p + 1;
      // Perioden davor sind jetzt prüfbar (Abstand zum Sync dieser Periode)
      if (im.found[p]) {
        for (let j = p - 1; j >= 0; j--) {
          if (im.found[j]) {
            if (this.damaged(j)) { this.repair(j); this.fill(j); this.paint(j, true); }
            break;
          }
        }
      }
      if (this.damaged(p)) this.repair(p);
      this.fill(p);
      this.paint(p, true);
      if (im.missed >= MAX_MISSED) { this.finalize(); return true; }
      if (im.p >= mode.lines) { this.finalize(); return true; }
      return true;
    }

    // Periode unbrauchbar: kein Sync, oder zu kurz (fehlender Block mitten in der Periode).
    // Liegt der Sync mitten in der Periode (Scottie), werden die Kanäle davor vom
    // eigenen Sync rückwärts gelesen: ein Verlust vor dem Sync zeigt sich dann als
    // zu kurzer Abstand zum vorigen Sync.
    damaged(p) {
      const im = this.img;
      if (!im.found[p]) return true;
      if (this.short(p)) return true;
      if (im.mode.syncAt > 0) {
        let j = p - 1;                     // voriger gefundener Sync
        while (j >= im.p0 && !im.found[j]) j--;
        if (j >= im.p0 && this.short(j)) return true;
      }
      return false;
    }

    // Abstand vom Sync der Periode p zum nächsten gefundenen zu kurz? Die letzte
    // Periode vergleicht mit dem Datenende (Sender fertig, Rest über finish()).
    short(p) {
      const im = this.img;
      let j = p + 1;                       // nächster gefundener Sync
      while (j < im.p && !im.found[j]) j++;
      if (j >= im.p) return this.len < im.anchor[p] + this.tail(im) - this.ms(5);
      return im.anchor[j] - im.anchor[p] < (j - p) * im.P0 * im.rate - this.ms(5);
    }

    // Kanalwerte aus der nächsten brauchbaren Periode (Robot36: Chroma gleicher Parität)
    repair(p) {
      const im = this.img;
      const ok = (j) => j >= 0 && j < im.p && im.vals[j] && !this.damaged(j);
      // nächste brauchbare Periode, bei gleichem Abstand die frühere
      const near = (step0) => {
        for (let d = step0; d < im.p; d += step0) {
          if (ok(p - d)) return p - d;
          if (ok(p + d)) return p + d;
        }
        return -1;
      };
      const src = near(1);
      if (src < 0) return;
      if (im.mode.color === 'yuv420') {
        const ch = (p & 1) ? 'u' : 'v';
        const cs = near(2);
        const v = { y: im.vals[src].y };
        v[ch] = cs >= 0 ? im.vals[cs][ch] : im.vals[p][ch];
        im.vals[p] = v;
      } else {
        im.vals[p] = im.vals[src];
      }
    }

    // Pixel mit Pegelfehler (readLine: vals.bad) aus der nächsten Bildzeile mit
    // gültigem Wert ersetzen: bei PD/MP aus der Partnerzeile derselben Periode
    // (y <-> y2, 280 ms und mehr entfernt), sonst aus der nächsten Periode mit
    // demselben Kanal (Robot36-Chroma also aus der übernächsten). Gültig heißt:
    // in readLine nicht markiert. Die Markierungen bleiben erhalten, ersetzte
    // Pixel sind also nie Quelle (keine Kette über viele Zeilen); ohne Quelle
    // bleibt das Pixel, wie es war. Ist der Großteil eines Kanals markiert, ist
    // der Pegel insgesamt unruhig und kein Rahmenersatz: dann nichts ersetzen.
    fill(p) {
      const im = this.img;
      const v = im.vals[p];
      if (!v || !v.bad || v.filled) return;
      const okAt = (u, ch, x) => u && u[ch] && !(u.bad && u.bad[ch] && u.bad[ch][x]);
      const nv = Object.assign({}, v);
      nv.filled = true;
      for (const ch of Object.keys(v.bad)) {
        const bad = v.bad[ch];
        let nb = 0;
        for (let x = 0; x < bad.length; x++) nb += bad[x];
        if (nb > FILL_MAX_SHARE * bad.length) continue;
        const out = new Float32Array(v[ch]);
        const partner = im.mode.color === 'pd' && (ch === 'y' || ch === 'y2')
          ? (ch === 'y' ? 'y2' : 'y') : null;
        for (let x = 0; x < bad.length; x++) {
          if (!bad[x]) continue;
          if (partner && okAt(v, partner, x)) { out[x] = v[partner][x]; continue; }
          for (let d = 1; d <= FILL_MAX; d++) {
            const q = [p - d, p + d].find((j) => j >= im.p0 && j < im.p && okAt(im.vals[j], ch, x));
            if (q !== undefined) { out[x] = im.vals[q][ch][x]; break; }
          }
        }
        nv[ch] = out;
      }
      im.vals[p] = nv;
    }

    // Ende des Sync-Impulses suchen; liefert den Beginn (Ende - L) oder null.
    // sm: auf der gemittelten Frequenzspur (Ausreißer auf 0 … PIX_MAX begrenzt)
    findSync(pred, W, L, sm) {
      const a0 = Math.max(this.off, Math.floor(pred + L - W - L));
      const a1 = Math.min(this.len, Math.ceil(pred + L + W + L / 2));
      const n = a1 - a0;
      if (n <= L) return null;
      const cs = new Int32Array(n + 1);
      if (!sm) {
        for (let k = 0; k < n; k++) cs[k + 1] = cs[k] + (this.fr[a0 + k - this.off] < SYNC_THRESH ? 1 : 0);
      } else {
        const h = Math.round(this.ms(SYNC_SMOOTH_MS) / 2);
        const b0 = Math.max(this.off, a0 - h), b1 = Math.min(this.len, a1 + h);
        const ps = new Float64Array(b1 - b0 + 1);
        for (let k = b0; k < b1; k++) {
          ps[k - b0 + 1] = ps[k - b0] + Math.min(PIX_MAX, Math.max(0, this.fr[k - this.off]));
        }
        for (let k = 0; k < n; k++) {
          const lo = Math.max(b0, a0 + k - h), hi = Math.min(b1, a0 + k + h + 1);
          const f = (ps[hi - b0] - ps[lo - b0]) / (hi - lo);
          cs[k + 1] = cs[k] + (f < SYNC_THRESH ? 1 : 0);
        }
      }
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
      if (inside < (sm ? SYNC_SMOOTH_INSIDE : 0.6) * Li || after > 0.2 * Hi) return null;
      // Am unteren Fensterrand nur teilweise im Fenster: das echte Sync-Ende liegt
      // davor (Anker wäre zu spät). Lieber nicht gefunden, dann wird repariert.
      if (bestK === lo && inside < 0.9 * Li) return null;
      return a0 + bestK - L;
    }

    // Kanäle der Periode p; anchor ist der Sync-Beginn, Kanal c liegt bei
    // anchor + (c.startMs − syncAt), bei Scottie also G und B vor dem Sync.
    readLine(mode, p, anchor, rate) {
      const out = {};
      const w = mode.width;
      const guard = (LP_TAPS - 1) / 2;   // Filter verschmiert den folgenden Ton
      const segs = mode.line(p);
      let t = 0;
      for (let i = 0; i < segs.length; i++) {
        const c = segs[i];
        const startMs = t;
        t += c.ms;
        if (!c.ch) continue;
        const start = anchor + this.ms(startMs - mode.syncAt) * rate;
        const pw = this.ms(c.ms) * rate / w;
        // Folgt ein Sync oder endet die Periode: Lesefenster nicht in den Sync ragen
        // lassen; sonst (Trenner, Nachbarkanal) die halbe Schutzlücke.
        const next = segs[i + 1];
        const full = !next || next.f === M.F_SYNC;
        // ... und nicht über das Datenende hinaus (letzte Periode über finish())
        const stop = Math.min(start + this.ms(c.ms) * rate - (full ? guard : guard / 2), this.len);
        const v = new Float32Array(w);
        const lv = this.levelSpan(start, stop);
        let bad = null;
        let prev = null;
        for (let x = 0; x < w; x++) {
          const a = start + x * pw;
          const b = Math.min(a + pw, stop);
          // Ohne volles Sample im Fenster: Wert des Pixels davor übernehmen
          const f = b - a >= 1 ? this.mean(a, b) : 0;
          if (f === 0 && prev !== null) v[x] = prev;
          else v[x] = f === 0 ? 0 : M.valueForFreq(f);
          prev = v[x];
          if (lv && lv(a, b)) {
            if (!bad) bad = new Uint8Array(w);
            bad[x] = 1;
          }
        }
        out[c.ch] = v;
        if (bad) (out.bad || (out.bad = {}))[c.ch] = bad;
      }
      return out;
    }

    // RGB der Periode p aus den Kanalwerten; Robot36 braucht das Zeilenpaar.
    // onLine meldet Bildzeilen (bei rows = 2 zwei je Periode).
    paint(p, live) {
      const im = this.img;
      const mode = im.mode;
      const ps = mode.color === 'yuv420' && (p & 1) ? [p - 1, p] : [p];
      const w = mode.width;
      for (const q of ps) {
        this.paintRow(q);
        if (!live) continue;
        for (let k = 0; k < mode.rows; k++) {
          const r = q * mode.rows + k;
          this.onLine(r, im.rgba.subarray(r * w * 4, (r + 1) * w * 4), im.p / mode.lines);
        }
      }
    }

    paintRow(p) {
      const im = this.img;
      const mode = im.mode;
      const w = mode.width;
      const v = im.vals[p];
      if (!v) return;
      const o = im.rgba;
      const base = p * mode.rows * w * 4;
      const put = (i, c) => { o[i] = c[0]; o[i + 1] = c[1]; o[i + 2] = c[2]; };
      if (mode.color === 'yuv420' || mode.color === 'yuv') {
        const e = mode.color === 'yuv' ? v : im.vals[p & ~1];
        const d = mode.color === 'yuv' ? v : im.vals[p | 1];
        const V = e && e.v, U = d && d.u;
        for (let x = 0; x < w; x++) put(base + x * 4, M.yuvToRgb(v.y[x], U ? U[x] : 128, V ? V[x] : 128));
      } else if (mode.color === 'pd') {
        // Zeile 2p aus y, Zeile 2p+1 aus y2, Farbe gemeinsam
        for (let x = 0; x < w; x++) {
          put(base + x * 4, M.yuvToRgb(v.y[x], v.u[x], v.v[x]));
          put(base + (w + x) * 4, M.yuvToRgb(v.y2[x], v.u[x], v.v[x]));
        }
      } else if (mode.color === 'mono') {
        for (let x = 0; x < w; x++) o[base + x * 4] = o[base + x * 4 + 1] = o[base + x * 4 + 2] = v.l[x];
      } else {
        for (let x = 0; x < w; x++) put(base + x * 4, [v.r[x], v.g[x], v.b[x]]);
      }
    }

    // Bild endet bei pos (Beginn des neuen Signals): Perioden danach verwerfen
    endImageAt(pos) {
      const im = this.img;
      if (!im) return;
      while (im.p > im.p0 && im.anchor[im.p - 1] + this.tail(im) > pos + this.ms(SEARCH_MS)) im.p--;
      this.finalize();
    }

    // Lage unbekannt: Perioden so verschieben, dass die letzte unten steht
    alignBottom() {
      const im = this.img;
      const H = im.mode.lines;
      let s = H - im.p;
      if (im.mode.color === 'yuv420') s &= ~1;     // Chroma-Parität bleibt
      if (s <= 0) return;
      im.anchor.copyWithin(s, 0, im.p);
      im.found.copyWithin(s, 0, im.p);
      im.found.fill(0, 0, s);
      im.vals = new Array(s).concat(im.vals.slice(0, im.p));
      im.vals.length = H;
      im.t0 -= s * im.P0 * im.rate;
      im.p0 += s;
      im.p += s;
      im.rgba.fill(0);
      for (let i = 3; i < im.rgba.length; i += 4) im.rgba[i] = 255;
    }

    // Anker glätten, Bild neu berechnen, melden; danach wieder VIS-Suche
    finalize() {
      const im = this.img;
      const mode = im.mode;
      const end = im.p > im.p0 ? im.anchor[im.p - 1] + this.tail(im) : im.t0 + im.p0 * im.P0;
      if (im.blind && im.p - im.p0 >= mode.lines * 0.1) this.alignBottom();
      const Y = im.p;
      const Y0 = im.p0;
      if (Y - Y0 >= mode.lines * 0.1) {
        const P = im.P0 * im.rate;
        const res = new Float64Array(Y);
        for (let y = Y0; y < Y; y++) res[y] = im.anchor[y] - (im.t0 + y * P);
        const tol = this.ms(2);
        let lastRes = null;
        for (let y = Y0; y < Y; y++) {
          // Glätten nur innerhalb desselben Abschnitts (Sprünge bleiben erhalten).
          // Ein Anker, zu dem kein gefundener Nachbar passt, während der nächste
          // gefundene davor und der danach zueinander passen, ist ein Ausreißer
          // (Sprachcodec: Schwarz nach dem Sync bis 4 ms lang unter 1350 Hz, der Sync
          // scheint später zu enden) und zählt wie nicht gefunden. Ein echter Sprung
          // (fehlende Blöcke machen Syncs nur früher) trennt davor und danach.
          let a;
          const near = [];
          let before = -1, after = -1;
          if (im.found[y]) {
            for (let j = Math.max(Y0, y - 4); j <= Math.min(Y - 1, y + 4); j++) {
              if (!im.found[j]) continue;
              if (j < y) before = j;
              else if (j > y && after < 0) after = j;
              if (Math.abs(res[j] - res[y]) <= tol) near.push(res[j]);
            }
          }
          const outlier = near.length === 1 && before >= 0 && after >= 0
            && Math.abs(res[after] - res[before]) <= tol;
          if (im.found[y] && !outlier) {
            lastRes = median(near);
            a = im.t0 + y * P + lastRes;
          } else {
            a = lastRes !== null ? im.t0 + y * P + lastRes : im.anchor[y];
          }
          im.vals[y] = this.readLine(mode, y, a, im.rate);
        }
        for (let y = Y0; y < Y; y++) if (this.damaged(y)) this.repair(y);
        for (let y = Y0; y < Y; y++) this.fill(y);
        for (let y = Y0; y < Y; y++) this.paintRow(y);
        this.onDone({
          mode: mode, width: mode.width, height: mode.height, rgba: im.rgba,
          partial: Y < mode.lines || Y0 > 0, firstLine: Y0 * mode.rows, blind: im.blind,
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

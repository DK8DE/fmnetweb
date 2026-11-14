/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – EasyPal/HamDRM: Rahmen- und Superrahmenaufbau, FAC- und MSC-Dekodierung je 400-ms-Rahmen.
 * Vorlage: neu nach ETSI ES 201 980 §7 (Rahmenaufbau, FAC, Zellinterleaver, MLC) und Ref. §1.5–1.7; QSSTV
 *   drmrx/channeldecode.cpp nur als Spezifikation gelesen (FAC zuerst, Rahmen bei CRC-Fehler verwerfen, Zahl der
 *   Rahmen bis zur ersten Dekodierung). Kein QSSTV-Code.
 * Kette: ChannelEstimator (drm-chanest.js) -> FrameDecoder.push(EqSymbol) -> FrameEvent[] -> Paketschicht (Task 13).
 * Die Rahmenlage (Symbol 0 = Zeitreferenz) kommt vom Tracker (EqSymbol.frame/.sym), die Superrahmenlage aus der
 * FAC-Identity.
 * Ausgabevertrag: Ereignisse in Reihenfolge; packet.frame ist der Datenrahmen (langer Interleaver: 4 Rahmen vor dem
 * Rahmen, mit dem das Paket kommt); Profil und Rufzeichen eines Pakets gelten aus den vorangehenden 'fac'-Ereignissen
 * (das zuletzt mit applied = true gemeldete Profil). packet.erased = Zahl der beteiligten Eingangsrahmen (von D), die
 * verworfen waren; erased > 0 heißt: Bytes können falsch sein, erst die Paket-CRC entscheidet. */
(function (root) {
  'use strict';

  const D = () => ({ T: root.FMNW_DRM_TABLES, F: root.FMNW_DRM_FAC, IL: root.FMNW_DRM_IL, L: root.FMNW_DRM_MLC });

  // Anteil gelöschter Eingangsrahmen (FAC-Fehler), bis zu dem ein entschachtelter Rahmen noch dekodiert wird:
  // lang (D = 5) höchstens einer, kurz (D = 1) keiner.
  const MAX_ERASED_SHARE = 0.2;

  function sameProfile(a, b) {
    return !!a && !!b && a.mode === b.mode && a.so === b.so && a.qam === b.qam && a.prot === b.prot && a.longIl === b.longIl;
  }

  /* FrameDecoder({mode, so, iterations = 2}): .push(EqSymbol) -> FrameEvent[], .reset(), .mode, .profile, .callsign
   *   mode        Robustheitsmodus der Akquisition ('A' | 'B' | 'E')
   *   so          Spektrum 0 | 1; ohne Angabe aus der Länge von EqSymbol.cells (nCar unterscheidet beide)
   *   iterations  MSD-Iterationen für msdDecode (Voreinstellung 2)
   *   EqSymbol    aus ChannelEstimator.push/flush: {frame, sym, cells: CArray(nCar), csi: Float32Array(nCar), snrDb}
   *               (frame·nSym + sym steigt um 1). Eine Lücke, ein Rücksprung oder eine andere nCar wirkt wie reset();
   *               nach lost ruft der Aufrufer reset() (neue Rahmenzählung des Trackers).
   *   FrameEvent  je vollständigem Rahmen (Symbol 0 … nSym−1) genau ein 'fac' oder 'facfail', danach höchstens ein
   *               'packet':
   *     {type: 'fac', frame, info: FacInfo, profile, applied, callsign: string|null, snrDb, sfPos}
   *         profile = {mode, so, qam, prot, longIl} laut FAC; applied: dieses Profil ist nach dem Rahmen das der MSC
   *         (false bei einem noch unbestätigten Profilwechsel); callsign: freigegebenes Rufzeichen (CallsignAssembler),
   *         bleibt bis reset() stehen; snrDb = Mittel der Symbole des Rahmens; sfPos = Lage im Superrahmen (Identity).
   *     {type: 'facfail', frame, sfPos}
   *         FAC-CRC falsch, unzulässige Kombination oder Spektrum passt nicht zur Zellkarte. Der Rahmen ist verworfen:
   *         seine MSC-Zellen gehen mit csi = 0 in den Entschachteler. sfPos = aus dem letzten FAC weitergezählt
   *         (null, wenn noch keines gültig war).
   *     {type: 'packet', frame, bytes: Uint8Array(frameBytes), erased}
   *         MSC-Nutzlast des Datenrahmens frame (Rahmenzählung des Trackers; bei langem Interleaver 4 Rahmen vor dem
   *         Rahmen, mit dem es kommt). Ungeprüft: die Paket-CRC prüft die Paketschicht. erased = Zahl der D beteiligten
   *         Eingangsrahmen, die verworfen (FAC-Fehler) oder als unbestätigter Profilwechsel gelöscht waren; mit
   *         erased > 0 dekodiert ein Paket oft falsch (Qualitätshinweis), ausgegeben wird es trotzdem, weil die
   *         Paket-CRC und RS das besser entscheiden als eine pauschale Sperre.
   * Regeln: Das erste gültige FAC konfiguriert die MSC (mscConfig, CellDeinterleaver). Ein anderes Profil gilt erst,
   * wenn zwei gültige FAC in Folge es melden (ein zufällig gültiges FAC bei 8-Bit-CRC soll den Entschachteler nicht
   * leeren); der erste Rahmen des neuen Profils wird dafür aufgehoben und nach der Neukonfiguration nachgereicht.
   * Pakete gibt es erst, wenn der Entschachteler ready meldet, und nur, wenn höchstens MAX_ERASED_SHARE der
   * beteiligten Eingangsrahmen verworfen waren. */
  function FrameDecoder(opts) {
    const o = opts || {};
    if (!D().T.MODES[o.mode]) throw new Error('FrameDecoder: Modus ' + o.mode + ' unbekannt');
    this.mode = o.mode;
    this.iterations = o.iterations == null ? 2 : Math.max(1, o.iterations | 0);
    this._soOpt = o.so === 0 || o.so === 1 ? o.so : null;
    this._lay = null;
    this.reset();
  }

  // Zellkarte und Lage der MSC- und FAC-Zellen je Symbol (Träger j -> Index in Sendereihenfolge)
  FrameDecoder.prototype._layout = function (nCar) {
    if (this._lay && this._lay.nCar === nCar) return this._lay;
    const T = D().T;
    let map = null;
    for (const so of this._soOpt === null ? [0, 1] : [this._soOpt]) {
      const m = T.buildCellMap(this.mode, so);
      if (m.nCar === nCar) { map = m; break; }
    }
    if (!map) throw new Error('FrameDecoder: ' + nCar + ' Träger passen zu keinem Spektrum von Modus ' + this.mode);
    const per = (list) => {
      const out = [];
      for (let s = 0; s < map.nSym; s++) out.push({ j: [], p: [] });
      for (let p = 0; p < list.length; p++) {
        const s = Math.floor(list[p] / nCar);
        out[s].j.push(list[p] - s * nCar); out[s].p.push(p);
      }
      return out.map((x) => ({ j: Int32Array.from(x.j), p: Int32Array.from(x.p) }));
    };
    this._lay = { nCar: nCar, map: map, so: map.so, nSym: map.nSym, nMsc: map.nMsc, nFac: map.fac.length,
                  msc: per(map.msc), fac: per(map.fac) };
    return this._lay;
  };

  FrameDecoder.prototype.reset = function () {
    this.profile = null;          // gültige MSC-Konfiguration
    this.callsign = null;
    this._cfg = null; this._il = null; this._erased = [];
    this._pending = null;         // erster Rahmen eines neuen Profils: {profile, cells, csi}
    this._next = null;            // erwartetes frame·nSym + sym
    this._cur = null;             // laufender Rahmen
    this._lastId = null;
    this._call = new (D().F.CallsignAssembler)();
  };

  FrameDecoder.prototype.push = function (E) {
    const nCar = E.cells.length >> 1;
    if (this._lay && this._lay.nCar !== nCar) this.reset();
    const lay = this._layout(nCar), n = E.frame * lay.nSym + E.sym;
    if (this._next !== null && n !== this._next) this.reset();   // Lücke/Rücksprung: nichts Altes mischen
    this._next = n + 1;
    if (E.sym === 0) {
      this._cur = { frame: E.frame, got: 0, snr: 0, msc: new Float32Array(2 * lay.nMsc), mq: new Float32Array(lay.nMsc),
                    fac: new Float32Array(2 * lay.nFac), fq: new Float32Array(lay.nFac) };
    }
    const F = this._cur;
    if (!F || F.frame !== E.frame || F.got !== E.sym) return [];    // Einstieg mitten im Rahmen: bis Symbol 0 warten
    const c = E.cells, q = E.csi;
    const put = (L, cells, csi) => {
      const js = L.j, ps = L.p;
      for (let k = 0; k < js.length; k++) {
        const j = js[k], p = ps[k];
        cells[2 * p] = c[2 * j]; cells[2 * p + 1] = c[2 * j + 1]; csi[p] = q ? q[j] : 1;
      }
    };
    put(lay.msc[E.sym], F.msc, F.mq);
    put(lay.fac[E.sym], F.fac, F.fq);
    F.snr += E.snrDb === undefined ? 0 : E.snrDb;
    F.got++;
    if (F.got < lay.nSym) return [];
    this._cur = null;
    return this._endFrame(F, lay);
  };

  FrameDecoder.prototype._endFrame = function (F, lay) {
    const ev = this._frameEvents(F, lay), f = ev[0];
    if (f.type === 'fac') f.applied = sameProfile(f.profile, this.profile);
    return ev;
  };

  FrameDecoder.prototype._frameEvents = function (F, lay) {
    const M = D(), ev = [];
    const info = M.F.decodeFac(F.fac, F.fq);
    const ok = info.crcOk && info.so === lay.so;
    let profile = null;
    if (ok) {
      profile = { mode: this.mode, so: info.so, qam: info.qam, prot: info.prot, longIl: info.longIl };
      this._lastId = info.frameId;
      const cs = this._call.push(info);
      if (cs !== null) this.callsign = cs;
      ev.push({ type: 'fac', frame: F.frame, info: info, profile: profile, applied: false, callsign: this.callsign,
                snrDb: F.snr / lay.nSym, sfPos: info.frameId });
    } else {
      this._call.push(null);
      this._lastId = this._lastId === null ? null : (this._lastId + 1) % 3;
      ev.push({ type: 'facfail', frame: F.frame, sfPos: this._lastId });
    }

    if (ok && !sameProfile(profile, this.profile)) {
      const pend = this._pending;
      if (!this.profile || (pend && sameProfile(pend.profile, profile))) {
        this._configure(profile);
        if (pend && sameProfile(pend.profile, profile)) this._mscPush(pend.frame, pend.cells, pend.csi, false, ev);
        this._pending = null;
        this._mscPush(F.frame, F.msc, F.mq, false, ev);
      } else {
        // Profilwechsel unbestätigt: aufheben, im alten Entschachteler als gelöscht zählen
        this._pending = { profile: profile, frame: F.frame, cells: F.msc, csi: F.mq };
        this._mscPush(F.frame, F.msc, new Float32Array(lay.nMsc), true, ev);
      }
      return ev;
    }
    this._pending = null;
    if (!this._il) return ev;
    if (ok) this._mscPush(F.frame, F.msc, F.mq, false, ev);
    else this._mscPush(F.frame, F.msc, new Float32Array(lay.nMsc), true, ev);
    return ev;
  };

  FrameDecoder.prototype._configure = function (profile) {
    const M = D();
    this.profile = profile;
    this._cfg = M.L.mscConfig(profile);
    this._il = new M.IL.CellDeinterleaver(this._cfg.nMux, profile.longIl);
    this._erased = [];
  };

  // Ein Rahmen in den Entschachteler (cells/csi sind frisch je Rahmen: der Entschachteler behält sie ohne Kopie)
  FrameDecoder.prototype._mscPush = function (frame, cells, csi, erased, ev) {
    const il = this._il, Dl = il.D;
    const r = il.push(cells, csi);
    this._erased.unshift(erased);
    if (this._erased.length > Dl) this._erased.pop();
    if (!r.ready) return;
    let ne = 0;
    for (const e of this._erased) if (e) ne++;
    if (ne > MAX_ERASED_SHARE * Dl) return;
    const bytes = D().L.msdDecode(r.cells, r.csi, this._cfg, this.iterations);
    ev.push({ type: 'packet', frame: frame - (Dl - 1), bytes: bytes, erased: ne });
  };

  const api = { FrameDecoder: FrameDecoder };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_DRM_FRAME = api;
})(typeof window !== 'undefined' ? window : globalThis);

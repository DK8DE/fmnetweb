/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – Icom RC-28 (USB-Drehgeber) per WebHID: Drehknopf, TRANSMIT, F-1, F-2, LEDs. */
'use strict';
(function (root) {
  const VENDOR_ID = 0x0C26;
  const PRODUCT_ID = 0x001E;
  const REPORT_LEN = 32;          // Ein- und Ausgabe: 32 Byte, ohne Report-ID

  // Eingabe (Byte 0 = 0x01): Byte 1 = Schritte seit der letzten Meldung,
  // Byte 3 = Richtung (1 = rechts, 2 = links), Byte 5 = Tasten (Bit gelöscht = gedrückt).
  const BTN = { tx: 0x01, f1: 0x02, f2: 0x04 };
  // Ausgabe (Byte 0 = 0x01): Byte 1 = LEDs (Bit gelöscht = LED an).
  const LED = { tx: 0x01, f1: 0x02, f2: 0x04, link: 0x08 };
  const LED_ALL_OFF = 0x0F;

  // Eine Eingabe-Meldung auswerten: {steps: ±n, buttons: {tx, f1, f2}} oder null.
  function parseReport(bytes) {
    if (!bytes || bytes.length < 6 || bytes[0] !== 0x01) return null;
    const n = bytes[1];
    const steps = bytes[3] === 1 ? n : (bytes[3] === 2 ? -n : 0);
    const b = bytes[5];
    return {
      steps: steps,
      buttons: { tx: !(b & BTN.tx), f1: !(b & BTN.f1), f2: !(b & BTN.f2) },
    };
  }

  // Ausgabe-Meldung für die LEDs ({tx, f1, f2, link}: true = an).
  function ledReport(leds) {
    const out = new Uint8Array(REPORT_LEN);
    let v = LED_ALL_OFF;
    for (const k of Object.keys(LED)) {
      if (leds && leds[k]) v &= ~LED[k];
    }
    out[0] = 0x01;
    out[1] = v;
    return out;
  }

  // Der Knopf hat keine Rasten und liefert sehr feine Schritte (gut 25 je
  // gefühlter Raste). Je stepsPerTg Schritte gibt es einen TG-Schritt; ein
  // Richtungswechsel verwirft den angefangenen Rest.
  function makeStepper(stepsPerTg) {
    let acc = 0;
    const per = Math.max(1, Math.floor(stepsPerTg) || 1);
    return function (steps) {
      if (!steps) return 0;
      if ((acc > 0 && steps < 0) || (acc < 0 && steps > 0)) acc = 0;
      acc += steps;
      const out = acc > 0 ? Math.floor(acc / per) : -Math.floor(-acc / per);
      acc -= out * per;
      return out;
    };
  }

  // Verbindung zum Gerät. handlers: onStep(±1), onButton(name, down), onChange().
  function Rc28(handlers) {
    this.h = handlers || {};
    this.dev = null;
    this.prev = { tx: false, f1: false, f2: false };
    this.ledVal = -1;
    this.stepper = makeStepper(30);
    this.onReport = this.onReport.bind(this);
  }
  Rc28.supported = function () {
    return !!(root.navigator && root.navigator.hid && root.isSecureContext !== false);
  };
  Rc28.prototype.setStepsPerTg = function (n) {
    this.stepper = makeStepper(n);
  };
  Rc28.prototype.connected = function () {
    return !!(this.dev && this.dev.opened);
  };
  // Bereits freigegebenes Gerät ohne Rückfrage öffnen (beim Laden und beim Einstecken).
  Rc28.prototype.autoConnect = async function () {
    if (!Rc28.supported() || this.connected()) return false;
    let list = [];
    try { list = await root.navigator.hid.getDevices(); } catch (e) { return false; }
    const dev = list.find((d) => d.vendorId === VENDOR_ID && d.productId === PRODUCT_ID);
    return dev ? this.open(dev) : false;
  };
  // Auswahldialog des Browsers (nur aus einer Nutzeraktion heraus).
  Rc28.prototype.request = async function () {
    if (!Rc28.supported()) return false;
    let list = [];
    try {
      list = await root.navigator.hid.requestDevice({
        filters: [{ vendorId: VENDOR_ID, productId: PRODUCT_ID }],
      });
    } catch (e) { return false; }
    return list.length ? this.open(list[0]) : false;
  };
  Rc28.prototype.open = async function (dev) {
    try {
      if (!dev.opened) await dev.open();
    } catch (e) {
      return false;   // z. B. von einem anderen Programm belegt
    }
    this.dev = dev;
    this.prev = { tx: false, f1: false, f2: false };
    this.ledVal = -1;
    dev.addEventListener('inputreport', this.onReport);
    if (this.h.onChange) this.h.onChange();
    return true;
  };
  // Gerät abgezogen: gedrückte Tasten gelten als losgelassen.
  Rc28.prototype.lost = function (dev) {
    if (!this.dev || (dev && dev !== this.dev)) return;
    this.dev.removeEventListener('inputreport', this.onReport);
    this.dev = null;
    for (const k of Object.keys(this.prev)) {
      if (this.prev[k] && this.h.onButton) this.h.onButton(k, false);
      this.prev[k] = false;
    }
    if (this.h.onChange) this.h.onChange();
  };
  Rc28.prototype.onReport = function (ev) {
    const d = ev.data;
    const bytes = new Uint8Array(d.buffer, d.byteOffset, d.byteLength);
    const r = parseReport(bytes);
    if (!r) return;
    for (const k of Object.keys(this.prev)) {
      if (r.buttons[k] !== this.prev[k]) {
        this.prev[k] = r.buttons[k];
        if (this.h.onButton) this.h.onButton(k, r.buttons[k]);
      }
    }
    let n = this.stepper(r.steps);
    while (n !== 0 && this.h.onStep) {
      this.h.onStep(n > 0 ? 1 : -1);
      n += n > 0 ? -1 : 1;
    }
  };
  // LEDs setzen; gesendet wird nur bei Änderung.
  Rc28.prototype.setLeds = function (leds) {
    if (!this.connected()) return;
    const rep = ledReport(leds);
    if (rep[1] === this.ledVal) return;
    this.ledVal = rep[1];
    this.dev.sendReport(0, rep).catch(() => { this.ledVal = -1; });
  };

  const api = {
    Rc28: Rc28, parseReport: parseReport, ledReport: ledReport, makeStepper: makeStepper,
    VENDOR_ID: VENDOR_ID, PRODUCT_ID: PRODUCT_ID,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_RC28 = api;
})(typeof window !== 'undefined' ? window : globalThis);

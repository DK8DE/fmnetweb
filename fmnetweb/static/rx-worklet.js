/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* Empfang: PCM 16 kHz/16 bit aus dem WebSocket in einen Ringpuffer (2 s),
 * linear auf die Abtastrate des AudioContext hochgerechnet.
 * Wiedergabe startet erst bei Zielfüllstand (rx_buffer_ms); bei Unterlauf
 * Stille und erneutes Vorpuffern; über Ziel + 200 ms werden die ältesten
 * Samples bis auf den Zielstand verworfen. */
'use strict';

const IN_RATE = 16000;
const CAPACITY = IN_RATE * 2;          // 2 s
const OVERFLOW_MARGIN = IN_RATE * 0.2; // 200 ms

class RxPlayer extends AudioWorkletProcessor {
  constructor() {
    super();
    this.buf = new Float32Array(CAPACITY);
    this.w = 0;          // Anzahl geschriebener Samples (gesamt)
    this.r = 0;          // Leseposition (gesamt, mit Nachkommaanteil)
    this.step = IN_RATE / sampleRate;
    this.target = Math.round(IN_RATE * 0.12);
    this.playing = false;
    this.port.onmessage = (ev) => this.onMessage(ev.data);
  }

  onMessage(d) {
    if (d instanceof ArrayBuffer) {
      this.push(new Int16Array(d, 0, d.byteLength >> 1));
    } else if (d && d.type === 'config') {
      const ms = Math.max(20, Math.min(1500, Number(d.bufferMs) || 120));
      this.target = Math.round(IN_RATE * ms / 1000);
    } else if (d && d.type === 'flush') {
      this.r = this.w;
      this.playing = false;
    }
  }

  push(pcm) {
    const n = pcm.length;
    for (let i = 0; i < n; i++) {
      this.buf[(this.w + i) % CAPACITY] = pcm[i] / 32768;
    }
    this.w += n;
    // Puffer voll: Älteste Samples überschreiben bedeutet Leseposition nachziehen.
    if (this.w - this.r > CAPACITY - 1) this.r = this.w - (CAPACITY - 1);
    // Zu viel Verzögerung: auf Zielstand kürzen.
    if (this.w - this.r > this.target + OVERFLOW_MARGIN) this.r = this.w - this.target;
  }

  process(inputs, outputs) {
    const out = outputs[0];
    const ch0 = out[0];
    if (!ch0) return true;
    const n = ch0.length;
    const buf = this.buf;
    for (let i = 0; i < n; i++) {
      if (!this.playing) {
        if (this.w - this.r >= this.target) {
          this.playing = true;
        } else {
          ch0[i] = 0;
          continue;
        }
      }
      const i0 = Math.floor(this.r);
      if (i0 + 1 >= this.w) {
        // Unterlauf: Stille und erneut vorpuffern
        this.playing = false;
        this.r = Math.max(this.r, this.w - 1);
        ch0[i] = 0;
        continue;
      }
      const f = this.r - i0;
      const a = buf[i0 % CAPACITY];
      const b = buf[(i0 + 1) % CAPACITY];
      ch0[i] = a + (b - a) * f;
      this.r += this.step;
    }
    for (let c = 1; c < out.length; c++) out[c].set(ch0);
    return true;
  }
}

registerProcessor('rx-player', RxPlayer);

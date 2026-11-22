/* SPDX-License-Identifier: GPL-2.0-or-later */
/* Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) */
/* FMNetWeb – EasyPal/HamDRM senden: Profilfeld, gemerkte Einstellungen, Statuszeile und Sperrgrund ohne DOM
 * (in Node testbar). Die Ansicht (Senden-Teil von sstv.js) liest und schreibt nur die Felder.
 * Vorlage: Senden-Teil von sstv.js (Statuszeile, Sperren) und Spec §6.3.
 *
 * Einstellungen {mode: 'A'|'B'|'E', qam: 4|16, rs: 0..4, size: '320x240'|'640x496', target: 60|90|120|180},
 *   als JSON unter localStorage 'fmnw-sstv-drm'. Bandbreite 2,5 kHz, Schutz High und langer Interleaver sind fest.
 * load(str) -> Einstellungen (Unbekanntes fällt auf DEFAULTS), dump(s) -> str, profile(s) -> DRM-Profil,
 * label(s) -> 'B · 16-QAM · RS2', kB(n) -> '15,2 kB', summary(s, fit) -> '<Profil> · ~m:ss · xx,x kB',
 * status(s, fit) -> 'EasyPal · <Profil> · ~m:ss · xx,x kB',
 * fitOptions(s, txMaxS, marginS) -> Optionen für FMNW_DRM_TX.fitJpeg, problem(fit, targetS, maxS) -> Sperrgrund,
 * targetLabel(t, maxS) -> '180 s (max. 2:55)' (Zieldauer über der Grenze wirkt nur bis maxS),
 * txCheck(durationS, txMaxS, marginS) -> Sperrgrund nach dem Kodieren ('' = passt),
 * shapeFrac(str) -> Entwickleroption 'fmnw-drm-shape' (0..1) oder undefined. */
(function (root) {
  'use strict';

  // Controller: Zieldauer 90 s statt 60 s (60 s reichen im Standardprofil mit RS2 nur für etwa 10 kB JPEG)
  const DEFAULTS = { mode: 'B', qam: 16, rs: 2, size: '320x240', target: 90 };
  // 64-QAM wird nicht mehr angeboten (kommt über den Opus-Kanal nicht zuverlässig an); empfangen wird es weiterhin
  const CHOICES = { mode: ['A', 'B', 'E'], qam: [4, 16], rs: [0, 1, 2, 3, 4], size: ['320x240', '640x496'],
                    target: [60, 90, 120, 180] };
  const SIZES = { '320x240': { width: 320, height: 240 }, '640x496': { width: 640, height: 496 } };

  function pick(key, v) {
    const c = CHOICES[key];
    const x = typeof c[0] === 'number' ? (typeof v === 'string' && v.trim() !== '' ? Number(v) : v) : v;
    return c.indexOf(x) >= 0 ? x : DEFAULTS[key];
  }

  function load(str) {
    let o = null;
    try { o = str ? JSON.parse(str) : null; } catch (e) { o = null; }
    if (!o || typeof o !== 'object' || Array.isArray(o)) o = {};
    const s = {};
    for (const k of Object.keys(DEFAULTS)) s[k] = pick(k, o[k]);
    return s;
  }

  function dump(s) { return JSON.stringify(load(JSON.stringify(s || {}))); }

  function profile(s) { return { mode: s.mode, so: 1, qam: s.qam, prot: 0, longIl: true }; }

  function label(s) { return s.mode + ' · ' + s.qam + '-QAM · ' + (s.rs ? 'RS' + s.rs : 'ohne RS'); }

  function kB(n) { return (n / 1000).toFixed(1).replace('.', ',') + ' kB'; }

  function fmt(sec) {
    sec = Math.max(0, Math.ceil(sec));
    return Math.floor(sec / 60) + ':' + String(sec % 60).padStart(2, '0');
  }

  function summary(s, fit) { return label(s) + ' · ~' + fmt(fit.durationS) + ' · ' + kB(fit.bytes.length); }

  function status(s, fit) { return 'EasyPal · ' + summary(s, fit); }

  // maxS: maximale Sendezeit der Station abzüglich Reserve (unbekannt: nur die Zieldauer begrenzt)
  function fitOptions(s, txMaxS, marginS) {
    const maxS = typeof txMaxS === 'number' && isFinite(txMaxS) ? txMaxS - (marginS || 0) : Infinity;
    return { profile: profile(s), rs: s.rs, targetS: s.target, maxS: maxS };
  }

  // Passt selbst die kleinste JPEG-Qualität nicht (fitJpeg: tooLong), wird das Senden gesperrt
  function problem(fit, targetS, maxS) {
    if (!fit || !fit.tooLong) return '';
    if (fit.durationS > maxS) return 'Max. Sendezeit zu kurz für EasyPal';
    return 'Zieldauer zu kurz für EasyPal – längere Zieldauer, kleineres Bild oder anderes Profil wählen';
  }

  // Auswahl der Zieldauer: Werte über maxS (= max_s − Reserve) bleiben wählbar, fitJpeg begrenzt auf maxS
  function targetLabel(t, maxS) {
    return t + ' s' + (t > maxS ? ' (max. ' + fmt(Math.floor(maxS)) + ')' : '');
  }

  // Nach dem Kodieren: tatsächliche Dauer gegen die dann gültige max. Sendezeit (sie kann sich geändert haben)
  function txCheck(durationS, txMaxS, marginS) {
    if (typeof txMaxS !== 'number' || !isFinite(txMaxS)) return '';
    return durationS > txMaxS - (marginS || 0) ? 'Max. Sendezeit zu kurz für EasyPal (~' + fmt(durationS) + ')' : '';
  }

  // Entwickleroption (nur über localStorage 'fmnw-drm-shape'): Formung der OFDM-Übergänge, 0 = Rechteck wie Dream.
  // Für den A/B-Vergleich der Interop-Prüfung (docs/EASYPAL-PRUEFUNG.md, OFDM-SHAPING).
  function shapeFrac(str) {
    if (str === null || str === undefined || String(str).trim() === '') return undefined;
    const x = Number(str);
    return isFinite(x) && x >= 0 && x <= 1 ? x : undefined;
  }

  const api = { DEFAULTS: DEFAULTS, CHOICES: CHOICES, SIZES: SIZES, load: load, dump: dump, profile: profile,
                label: label, kB: kB, summary: summary, status: status, fitOptions: fitOptions, problem: problem,
                targetLabel: targetLabel, txCheck: txCheck, shapeFrac: shapeFrac };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.FMNW_SSTV_DRMTX = api;
})(typeof window !== 'undefined' ? window : globalThis);

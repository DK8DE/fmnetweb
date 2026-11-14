# SPDX-License-Identifier: GPL-2.0-or-later
# Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
"""Loopback-Messreihe des HamDRM-Empfängers (drm-rx.js) über Kanäle, Profile und Seeds; nicht ausgeliefert.

Je Lauf: zufällige 10 kB mit JPEG-Kopf -> drm-tx.js (RS2) -> Kanal -> DrmRx. Gemessen werden die Pakete der
Rahmenschicht vor der Paket-CRC gegen die gesendeten (Hamming zum nächstgelegenen Paket, siehe
tests/test_drm_loopback.py MEASURE_JS):
  - BER vor RS: Bitfehler der ausgegebenen Pakete nach MSD/Viterbi
  - Paketfehler: Anteil der ausgegebenen Pakete mit mindestens einem Bitfehler (die Paket-CRC verwirft sie)
  - Segmentquote: verschiedene Body-Segmente mit mindestens einem fehlerfreien Paket / Segmentzahl
  - Datei: 1 = genau ein 'file' (mit RS2 entscheidet die RS-Dekodierung), lost / Akquisitionen, CPU ms je s Audio
Abschnitte:
  matrix  9 Kanäle × 3 Profile (B/2,5/16 Standard, A/2,5/64, E/2,2/4) × 3 Seeds
  iter    MSD-Iterationen 2 gegen 4 über Opus voice (B/2,5/16, dazu A/2,5/64 und E/2,2/4), 3 Seeds
  curves  BER und Segmentquote je QAM (B/2,5, High) über Opus sstv bei 0/2/5 % Verlust, 3 Seeds
  cpu     Rechenzeit der ganzen Fassade, einzeln (ohne parallele Läufe): Empfang je Profil, Suche auf Rauschen
Ausgabe: eine JSON-Zeile je Lauf, danach Markdown-Tabellen (Mittel bzw. Minimum über die Seeds).

Aufruf in der Test-venv (WSL), aus dem Projektverzeichnis:
    python tools/drm-loopback-measure.py [matrix] [iter] [curves] [cpu]      # Standard: alle
Es wird nichts gesendet; alles läuft lokal über Node.js und libopus.
"""
from __future__ import annotations

import functools
import json
import os
import sys
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests import drm_js  # noqa: E402
from tests.drm_js import payload, run_drm, tx_pcm  # noqa: E402
from tests.test_drm_loopback import measure_run  # noqa: E402

RATE = 16000
N = 10000
SEEDS = [1, 2, 3]          # Datei-Seed s, Kanal-Seed s + 10
PROFILES = {
    "B/2,5/16": {"mode": "B", "so": 1, "qam": 16, "prot": 0, "longIl": True},
    "A/2,5/64": {"mode": "A", "so": 1, "qam": 64, "prot": 0, "longIl": True},
    "E/2,2/4": {"mode": "E", "so": 0, "qam": 4, "prot": 0, "longIl": True},
}


def _mid(p: bytes, frac: float) -> float:
    return len(p) / 2 / RATE * frac


CHANNELS = {
    "ideal": lambda p, s: p,
    "AWGN 15 dB": lambda p, s: drm_js.awgn(p, 15.0, seed=s),
    "Opus sstv": lambda p, s: drm_js.opus(p, "sstv"),
    "Opus voice": lambda p, s: drm_js.opus(p, "voice"),
    "Opus sstv 2 % PLC": lambda p, s: drm_js.opus(p, "sstv", loss=0.02, seed=s),
    "+500 ppm": lambda p, s: drm_js.ppm(p, 500),
    "−500 ppm": lambda p, s: drm_js.ppm(p, -500),
    "Pause 2 s bei 50 %": lambda p, s: drm_js.gap(p, _mid(p, 0.5), 2.0),
    "Einstieg nach 30 %": lambda p, s: drm_js.join(p, 0.3),
}


@functools.lru_cache(maxsize=None)
def _tx(prof_key: str, seed: int, prof_json: str = "") -> bytes:
    prof = json.loads(prof_json) if prof_json else PROFILES[prof_key]
    return tx_pcm(payload(N, seed), prof, 2)


def run(job: dict) -> dict:
    prof = job.get("profile") or PROFILES[job["pkey"]]
    pcm = _tx(job["pkey"], job["seed"], json.dumps(prof) if job.get("profile") else "")
    ch = job["channel"]
    if ch == "Opus sstv loss":
        rx = drm_js.opus(pcm, "sstv", loss=job["loss"], seed=job["seed"] + 10)
    else:
        rx = CHANNELS[ch](pcm, job["seed"] + 10)
    m = measure_run(rx, payload(N, job["seed"]), prof, 2, iterations=job.get("iterations", 2))
    m.update(job)
    m.pop("profile", None)
    print(json.dumps(m, ensure_ascii=False), flush=True)
    return m


def _pct(x: float) -> str:
    return ("%.1f" % (100 * x)).replace(".", ",")


def _f(x: float, nd: int = 1) -> str:
    return ("%.*f" % (nd, x)).replace(".", ",")


def table_matrix(res: list) -> str:
    lines = ["| Kanal | Profil | Datei (Seeds) | Segmentquote min | Paketfehler Mittel | BER vor RS Mittel | lost | Akq. | CPU ms/s |",
             "|---|---|---|---|---|---|---|---|---|"]
    for ch in CHANNELS:
        for pk in PROFILES:
            rs = [r for r in res if r["channel"] == ch and r["pkey"] == pk]
            if not rs:
                continue
            lines.append("| %s | %s | %d/%d | %s %% | %s %% | %.1e | %s | %s | %s |" % (
                ch, pk, sum(1 for r in rs if r["files"] == 1), len(rs), _pct(min(r["segQuote"] for r in rs)),
                _pct(sum(r["per"] for r in rs) / len(rs)), sum(r["ber"] for r in rs) / len(rs),
                ",".join(str(r["lost"]) for r in rs), ",".join(str(r["acq"]) for r in rs),
                _f(sum(r["cpuMs"] / r["seconds"] for r in rs) / len(rs))))
    return "\n".join(lines)


def table_iter(res: list) -> str:
    lines = ["| Profil | Iterationen | Datei (Seeds) | Segmentquote je Seed | Paketfehler Mittel | BER vor RS Mittel | CPU ms/s |",
             "|---|---|---|---|---|---|---|"]
    for pk in PROFILES:
        for it in (2, 4):
            rs = [r for r in res if r["pkey"] == pk and r["iterations"] == it]
            if not rs:
                continue
            lines.append("| %s | %d | %d/%d | %s | %s %% | %.1e | %s |" % (
                pk, it, sum(1 for r in rs if r["files"] == 1), len(rs), " / ".join(_pct(r["segQuote"]) + " %" for r in rs),
                _pct(sum(r["per"] for r in rs) / len(rs)), sum(r["ber"] for r in rs) / len(rs),
                _f(sum(r["cpuMs"] / r["seconds"] for r in rs) / len(rs))))
    return "\n".join(lines)


def table_curves(res: list) -> str:
    lines = ["| QAM | Verlust | Pakete | BER vor RS Mittel (max) | Paketfehler Mittel | Segmentquote min | Datei (Seeds) |",
             "|---|---|---|---|---|---|---|"]
    for q in (4, 16, 64):
        for loss in (0.0, 0.02, 0.05):
            rs = [r for r in res if r["qam"] == q and r["loss"] == loss]
            if not rs:
                continue
            lines.append("| %d | %d %% | %d | %.1e (%.1e) | %s %% | %s %% | %d/%d |" % (
                q, round(100 * loss), sum(r["packets"] for r in rs) // len(rs), sum(r["ber"] for r in rs) / len(rs),
                max(r["ber"] for r in rs), _pct(sum(r["per"] for r in rs) / len(rs)),
                _pct(min(r["segQuote"] for r in rs)), sum(1 for r in rs if r["files"] == 1), len(rs)))
    return "\n".join(lines)


CPU_JS = r"""
const b = require('fs').readFileSync(%s), pcm = new Int16Array(b.buffer, b.byteOffset, b.length >> 1);
const res = rxAll(pcm, { iterations: %d });
out({ cpuMs: res.cpuMs, seconds: res.seconds, files: res.evs.filter((x) => x.type === 'file').length });
"""


def cpu_section() -> str:
    import tempfile
    rows = ["| Lauf | Audio | CPU | ms je s Audio |", "|---|---|---|---|"]

    def one(label, pcm, it=2):
        fd, path = tempfile.mkstemp(suffix=".pcm")
        with os.fdopen(fd, "wb") as f:
            f.write(pcm)
        try:
            best = None
            for _ in range(3):                         # bester von 3 (Rauschen der Maschine)
                r = run_drm(CPU_JS % (json.dumps(path), it), timeout=900)
                best = r if best is None or r["cpuMs"] < best["cpuMs"] else best
        finally:
            os.unlink(path)
        rows.append("| %s | %s s | %s ms | %s |" % (label, _f(best["seconds"]), _f(best["cpuMs"], 0),
                                                   _f(best["cpuMs"] / best["seconds"])))
        print(rows[-1], flush=True)

    for pk in PROFILES:
        one("Empfang %s, Opus sstv" % pk, drm_js.opus(_tx(pk, 1), "sstv"))
    one("Empfang A/2,5/64, Opus sstv, 4 Iterationen", drm_js.opus(_tx("A/2,5/64", 1), "sstv"), 4)
    one("Empfang B/2,5/16, Opus voice, 4 Iterationen", drm_js.opus(_tx("B/2,5/16", 1), "voice"), 4)
    noise = drm_js.run_drm_bytes("outBytes(noise(60, -30, 9));")
    one("Suche: 60 s Rauschen −30 dBFS", noise)
    one("Suche: 60 s Stille", bytes(2 * 60 * RATE))
    return "\n".join(rows)


def main(argv: list) -> int:
    parts = argv or ["matrix", "iter", "curves", "cpu"]
    out = []
    with Pool(6) as pool:
        if "matrix" in parts:
            jobs = [{"pkey": pk, "seed": s, "channel": ch} for ch in CHANNELS for pk in PROFILES for s in SEEDS]
            out.append("## Loopback-Matrix\n\n" + table_matrix(pool.map(run, jobs, chunksize=1)))
        if "iter" in parts:
            jobs = [{"pkey": pk, "seed": s, "channel": "Opus voice", "iterations": it}
                    for pk in PROFILES for it in (2, 4) for s in SEEDS]
            out.append("## MSD-Iterationen über Opus voice\n\n" + table_iter(pool.map(run, jobs, chunksize=1)))
        if "curves" in parts:
            jobs = [{"pkey": "B/2,5/%d" % q, "profile": {"mode": "B", "so": 1, "qam": q, "prot": 0, "longIl": True},
                     "qam": q, "seed": s, "channel": "Opus sstv loss", "loss": loss}
                    for q in (4, 16, 64) for loss in (0.0, 0.02, 0.05) for s in SEEDS]
            out.append("## Kurven über Opus sstv\n\n" + table_curves(pool.map(run, jobs, chunksize=1)))
    if "cpu" in parts:
        out.append("## Rechenzeit\n\n" + cpu_section())
    print("\n\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

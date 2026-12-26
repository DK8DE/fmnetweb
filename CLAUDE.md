# FMNetWeb – Hinweise für Claude Code

Vor jeder Änderung `docs/ENTWICKLUNG.md` lesen und einhalten. Besonders:

- **Audio-Worklets** (`fmnetweb/static/rx-worklet.js`, `tx-worklet.js`): in
  `process()` keine Filtergewichte, kein `sin`/Bessel/`sqrt` pro Sample, alles im
  Konstruktor als Tabelle vorberechnen. Build 34 war deswegen auf dem
  Raspberry Pi 3 stumm. `node tests/test_resample.js` prüft das und darf nicht
  abgeschwächt werden.
- Das gilt auch für Pull Requests von GitHub: beim Übernehmen die Worklets auf
  Rechenaufwand prüfen und vor dem Veröffentlichen auf dem Test-Pi
  (Raspberry Pi 3B im Heimnetz) testen.
- Veröffentlichen (`tools/publish.py`, `tools/publish-github.py`) nur nach
  ausdrücklichem OK; Abläufe in `docs/VEROEFFENTLICHEN.md`.

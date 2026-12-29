# FMNetWeb weiterentwickeln

Regeln für alle, die am Code arbeiten, auch für Beiträge über GitHub und für
KI-Assistenten. Sie stammen aus Fehlern, die schon einmal ausgeliefert wurden.

## Ton-Thread: Raspberry Pi 3 ist der Maßstab

Die Audio-Worklets `fmnetweb/static/rx-worklet.js` (Empfang),
`fmnetweb/static/tx-worklet.js` (Senden) und `fmnetweb/static/tx-dyn-worklet.js`
(Mikrofontest in den Einstellungen) laufen im Ton-Thread des Browsers.
Viele Nutzer öffnen die Oberfläche in Chromium direkt auf dem Raspberry Pi,
auch auf einem Pi 3 oder Pi 4. Ist `process()` zu langsam, gibt der Browser
keinen oder nur zerhackten Ton aus. Eine Fehlermeldung gibt es dabei nicht.

**Regel:** In `process()` und allem, was es pro Sample aufruft, nur Tabellen
lesen, multiplizieren und addieren. Filtergewichte, `sin`/`cos`, Bessel-Reihen,
`sqrt`, `exp` usw. **einmal im Konstruktor** (oder beim Ändern einer
Einstellung) berechnen und als Tabelle ablegen. Einmal pro Block (z. B. Pegel
mit `sqrt`) ist erlaubt. Was sich mit dem Signal ändern muss, etwa die
Verstärkung eines Kompressors, wird mit **Steuerrate** neu gerechnet (alle 32
Samples) und dazwischen nur geglättet. `log10`/`pow` für jedes Sample sind
verboten. Der Kompressor steht dreimal im Code (`tx-worklet.js`,
`tx-dyn-worklet.js`, `tx_dyn.js`); Änderungen in allen drei gleich machen.

**Was passiert ist:** Build 34 (2.2.0) hat für die gebrochene Umrechnung der
Abtastrate die Gewichte des Kaiser-FIR (64 Taps) für jedes Ausgabesample neu
berechnet, etwa 130 `sin`/Bessel-Aufrufe pro Sample. Rechenzeit je Sekunde Ton:

| Gerät | Build 33 (linear) | Build 34 | Build 35 (Tabelle) |
|---|---|---|---|
| Windows-PC | 0,001 | 0,37 | 0,02 |
| Raspberry Pi 3B | 0,01 | **5,7** (kein Ton) | 0,15 |

Auf dem Mac und einem schnellen Pi fiel das nicht auf. Gemeldet wurde es als
„läuft nicht unter Bookworm“, das Betriebssystem war aber unschuldig. Build 35
nutzt eine vorberechnete Tabelle mit 256 Phasen, zwischen denen linear gemischt
wird. Der Klang weicht um weniger als −100 dB von Build 34 ab.

**Prüfung:** `node tests/test_resample.js` (auch über `pytest
tests/test_resample.py`) zählt die teuren `Math`-Aufrufe in `process()` und
misst grob die Rechenzeit. Das Senden wird dabei auch mit eingeschaltetem
EQ, Noise Gate und Kompressor geprüft. Der Test schlägt fehl, sobald wieder pro Sample
gerechnet wird. Nicht abschwächen, sondern den Code ändern.

**Bei Änderungen an der Tonverarbeitung im Browser zusätzlich auf dem Test-Pi
(Raspberry Pi 3B) messen**, bevor ein Build veröffentlicht wird. Ein einfacher
Weg: die Worklet-Datei mit Node auf dem Pi laufen lassen, eine Sekunde Ton
erzeugen und die Zeit nehmen. Der Wert muss deutlich unter 0,5 bleiben, denn
Browser, Oberfläche und SvxLink brauchen den Rest.

## Weitere Regeln

- Testdaten: keine echten Rufzeichen anderer Funkamateure, Rufzeichen mit
  Q-Suffix verwenden (z. B. `DL2QAA`).
- Jede Änderung, die Nutzer bemerken, bekommt einen Eintrag in
  `fmnetweb/static/changes.json`, auf Deutsch und Englisch.

## Dateien über TLS ohne sendfile ausliefern

`fmnetweb/__init__.py` setzt `AIOHTTP_NOSENDFILE=1`, bevor aiohttp geladen wird.
Das muss so bleiben.

**Was passiert ist:** Beim Aufruf der Seite fehlten manchmal die Farben des
Skins. aiohttp liefert Dateien sonst mit `loop.sendfile()` aus. Über TLS brach
asyncio dabei gelegentlich die Verbindung ab, und der Browser gab `skin.css` mit
`ERR_TOO_MANY_RETRIES` auf. Gemessen am Raspberry Pi 3 mit leerem Zwischenspeicher:
9 von 28 Aufrufen ohne Skin, ohne sendfile 0 von 52.

**Prüfung:** `test_static_files_do_not_use_sendfile` in `tests/test_web.py`.

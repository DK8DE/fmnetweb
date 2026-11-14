# EasyPal / HamDRM – Interop-Prüfliste

Einige Stellen des Modems lassen sich nur gegen Fremdsoftware (QSSTV, EasyPal) oder
echte Aufnahmen prüfen. Jede solche Stelle trägt im Code den Kommentar
`// INTEROP: <ID> – <was offen ist>` und hat hier einen Abschnitt `### <ID>`.
`tests/test_drm_interop.py` achtet darauf, dass beides zusammenpasst.

Nichts davon wird im Netz gesendet. Geprüft wird per WAV-Datei (QSSTV „From file“) und mit
Referenzaufnahmen.

## Prüfpunkte

1. Pilot-Varianten (Phasensprung Modus E, Zeitreferenz Modus B, Randpilot Modus A)
2. FAC-Belegung und Rufzeichen
3. Reed-Solomon-Konvention (RS1–RS4)
4. Karussell und Segmentreihenfolge
5. Bildformate (JP2, J2K, JPEG)

## Code-Stellen

### PILOT-E-JUMP

Frage: Haben in Modus E die Frequenzpiloten in ungeraden Symbolen einen Phasensprung von 512?
Der QSSTV-Sender setzt ihn (`CellMappingTable.cpp`, Regel aus Mode D), der QSSTV-Empfänger
nur für Mode D (`demodulator.cpp:670`).
Prüfung: Aufnahme eines QSSTV- und eines EasyPal-Senders in Modus E gegen beide Varianten
korrelieren (`RX_VARIANTS`). Stelle: `TX_VARIANT.eJump` in `drm/drm-tables.js`.

### PILOT-B-TIMEREF

Frage: Ist die letzte Zeitreferenz in Modus B 944 (QSSTV-Sender, `TableCarMap.h`) oder 950
(QSSTV-Empfänger, `drm.cpp:39`)?
Prüfung: wie oben. Stelle: `TX_VARIANT.bTimeLast` in `drm/drm-tables.js`.

### PILOT-A-BOOST

Frage: Ist in Modus A, SO 0, der zweite Randpilot bei Träger 4 (QSSTV-Sender) oder 6
(QSSTV-Empfänger)? Träger 4 ist kein Platz eines verstreuten Piloten, die Senderangabe wirkt
also nicht. Bei SO 1 steht in beiden Tabellen 6.
Prüfung: wie oben. Stelle: `TX_VARIANT.aBoost` in `drm/drm-tables.js`.

### CRC-BYTEORDER

Frage: In welcher Byte-Reihenfolge steht die CRC-16 hinter Paket und MOT-Datengruppe (High-Byte zuerst)?
Die Prüfsumme selbst ist gegen den Standardwert geprüft (`"123456789"` ergibt 0xD64E), die Reihenfolge
im Datenstrom nicht.
Prüfung: WAV-Datei von QSSTV und EasyPal empfangen und umgekehrt. Stelle: `crc16` in `drm/drm-crc.js`.

### CONV-ORDER

Frage: Stimmen die Reihenfolge der vier Ausgänge je Schritt (B0..B3, Generatoren 133/171/145/133), die Lage
der Punktierungsmaske (Bit j = B_j) und die Tail-Muster (ab idx = nCoded − nInfo·RY/RX − 12; beim FAC läuft
das Hauptmuster durch den Tail) mit QSSTV und EasyPal überein? Intern sind Encoder und Viterbi
selbstkonsistent und gegen die Generator-Impulsantwort geprüft, die Reihenfolge im Strom nicht.
Prüfung: WAV-Datei von QSSTV und EasyPal empfangen und umgekehrt (FAC-CRC und MSC-CRC müssen stimmen).
Stelle: `GEN` und `makePuncture` in `drm/drm-conv.js`.

### FAC-BITORDER

Frage: Stimmen die Bitfolge des FAC (Identity 11/01/10 für Rahmen 0/1/2, Spektrum, Interleaver-Bit, MSC-Modus
über Bit 4 und Bit 9, Schutz, Daten, Packet-ID), die Zeichenbits (7 Bit je Zeichen, MSB zuerst), die CRC-8 über
Bit 0–39, die Reihenfolge Verwürfelung → Faltungscode R 3/5 → Bitinterleaver (t0 = 21) → 4-QAM und die Zuordnung
der Bitpaare zu den Zellen (Bit 2k → I, Bit 2k+1 → Q) mit QSSTV und EasyPal überein? Intern sind Sender und
Empfänger selbstkonsistent und gegen die Beschreibung in der Referenz (§1.5) geprüft, die Lage im Strom nicht.
Prüfung: WAV-Datei von QSSTV und EasyPal empfangen und umgekehrt (FAC-CRC muss stimmen, Rufzeichen und Profil
müssen angezeigt werden). Stelle: `encodeFac`, `facToCells` und `decodeFac` in `drm/drm-fac.js`.

### FAC-CALLPAD

Frage: Wie füllen QSSTV und EasyPal Rufzeichen auf, die kürzer als 9 Zeichen sind (NUL 0x00 wie bei uns, oder
Leerzeichen), und wie behandeln sie Zeichen jenseits der 9? Wir senden NUL und entfernen beim Empfang alle
NUL und Leerzeichen; längere Rufzeichen werden auf 9 Zeichen gekürzt.
Prüfung: wie oben, mit Rufzeichen unterschiedlicher Länge (z. B. `DF6AX`, `DL1ABCD-12`). Stelle: `encodeFac` und
`CallsignAssembler` in `drm/drm-fac.js`.

### MLC-MAPPING

Frage: Stimmen die Multilevel-Codierung des MSC und das SM-Mapping mit QSSTV und EasyPal überein? Offen sind
die Aufteilung des verwürfelten Bitstroms auf die Ebenen (Ebene 0 zuerst, je M_j Bit, nur Teil B), die Füllbits
hinter den Nutzbytes (bei uns 0, verwürfelt wird über alle Summe-M-Bits), die Richtung des Bitinterleavers
(aus[k] = ein[Π(k)], t0 = 21 bzw. 13/21 bzw. ohne/13/21), die Lage der Ebenen im Konstellationsindex
(Ebene 0 = höchstwertiges Indexbit, `QAM_MAP`-Zeile = Index) und die Zuordnung zu I und Q (Bit 2i → I, Bit 2i+1 → Q).
Intern sind Encoder und Multistage-Decoder selbstkonsistent und gegen eine unabhängige Nachrechnung der Kette
im Test geprüft, die Lage im Strom nicht.
Prüfung: WAV-Datei von QSSTV und EasyPal in allen drei QAM-Stufen empfangen und umgekehrt (MSC-CRC der Pakete
muss stimmen). Stelle: `bytesToBits` und `mlcEncode` in `drm/drm-mlc.js`.

### OFDM-SIDEBAND

Frage: Stimmen die Lage der Träger im Audioband (Träger k bei 350 Hz + k·Δf, ohne Spiegelung), die Phasenlage der
Träger gegenüber dem Mischer (Bezug: Beginn des Nutzteils, Mischer stetig über Symbole und Rahmen, Phase 0 am
Rahmenanfang) und die Normierung des Realteils mit QSSTV und EasyPal überein? Ein gespiegeltes Signal (unteres statt
oberes Seitenband) würde dort nicht synchronisieren. Intern ist der Sender gegen eine eigene Rückgewinnung der Zellen
(Pilotbetrag ±1 %, Phase ±1°) und das Spektrum (Piloten bei 725, 1475 und 1850 Hz) geprüft, die Lage zu Fremdsoftware nicht.
Prüfung: WAV-Datei von QSSTV und EasyPal empfangen und umgekehrt (Synchronisation und FAC-CRC müssen stimmen).
Stelle: `OfdmTx#frame` in `drm/drm-ofdm-tx.js`.

### OFDM-LEVEL

Frage: Passen Pegel (RMS −21 dBFS, Knie 0,25 FS, Spitze höchstens 0,3 FS) und Crest-Faktor zu den Sendungen der App
und zum Opus-Pfad des Netzes (offene Frage 9)? Zu laut übersteuert Opus, zu leise kostet Abstand zum Rauschen.
Prüfung: Aufnahmen von App-Sendungen und eigene Sendungen im Dashboard vergleichen (Pegel, Decodierquote je QAM-Stufe).
Stelle: `PcmOut` in `drm/drm-ofdm-tx.js`.

### OFDM-SHAPING

Frage: Dream und QSSTV senden mit Rechteckübergängen zwischen den OFDM-Symbolen. Unser Sender formt die ersten
Tg/4 Samples jeder Schutzlücke (sin²-Anstieg, überlappt mit der cos²-abfallenden zyklischen Fortsetzung des
Vorgängersymbols), damit das Spektrum außerhalb des Nutzbands um 1 bis 12 dB niedriger liegt (Außerband bei 16 kHz
gemessen: -31 bis -43 dB statt -28 bis -32 dB). Der Nutzteil bleibt unberührt, die Schutzlücken-Korrelation sinkt auf
etwa 0,9. Offen ist, ob Empfänger mit Schutzlückenkorrelation (QSSTV, EasyPal) dadurch schlechter synchronisieren.
Prüfung: QSSTV und EasyPal synchronisieren und decodieren mit und ohne Formung (`shapeFrac: 0`) gleich gut.
Stelle: `OfdmTx#_shape` in `drm/drm-ofdm-tx.js`.

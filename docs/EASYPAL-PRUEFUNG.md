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
Empfänger: Die Akquisition (`drm/drm-acquire.js`) nimmt beide Varianten an. Die ganzzahlige
Frequenzsuche vergleicht Symbol s mit s−2, dort hebt sich der Sprung auf; die Feinzeit prüft
beide Varianten und meldet die passende als `eJump` (im Test bei allen 8 `RX_VARIANTS` richtig).

### PILOT-B-TIMEREF

Frage: Ist die letzte Zeitreferenz in Modus B 944 (QSSTV-Sender, `TableCarMap.h`) oder 950
(QSSTV-Empfänger, `drm.cpp:39`)?
Prüfung: wie oben. Stelle: `TX_VARIANT.bTimeLast` in `drm/drm-tables.js`.
Empfänger: Die Rahmensynchronisation korreliert mit beiden Varianten. Die Werte unterscheiden sich
nur um 6/1024 (2°) an einem von 15 Trägern; erkannt wird das Signal mit beiden. `timeRef` meldet
eine Variante nur bei klarem Abstand der Korrelationen (≥ 0,05), sonst `null` – mit eigenen
Aufnahmen also praktisch immer `null`. Entscheiden lässt sich die Frage nur mit einer Fremdaufnahme
und dem über viele Rahmen gemittelten Phasenvergleich dieser einen Zelle, nicht über die Akquisition.

### PILOT-A-BOOST

Frage: Ist in Modus A, SO 0, der zweite Randpilot bei Träger 4 (QSSTV-Sender) oder 6
(QSSTV-Empfänger)? Träger 4 ist kein Platz eines verstreuten Piloten, die Senderangabe wirkt
also nicht. Bei SO 1 steht in beiden Tabellen 6.
Prüfung: wie oben. Stelle: `TX_VARIANT.aBoost` in `drm/drm-tables.js`.
Empfänger: Für die Akquisition ohne Belang, sie wertet nur Pilotphasen aus (der Randpilot
unterscheidet sich nur in der Amplitude).
Kanalschätzung (`drm/drm-chanest.js`): erkennt die Amplitude an Träger 6 laufend mit Hysterese
(`ChannelEstimator.aBoost`, 4 oder 6) und rechnet danach mit ihr; beide Varianten werden angenommen.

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
A/B-Vergleich im Browser (versteckte Entwickleroption, nicht in der Oberfläche): In der Browser-Konsole
`localStorage.setItem('fmnw-drm-shape', '0')` setzt Rechteckübergänge wie Dream, `'0.25'` die Voreinstellung,
`localStorage.removeItem('fmnw-drm-shape')` schaltet zurück. Erlaubt sind Werte von 0 bis 1, anderes wird ignoriert.
Der Wert wird bei jedem Senden gelesen (`sstv.js` → `sstv-tx-worker.js` → `encodeFile` → `OfdmTx`).

### RS-PARITY

Frage: Stimmen die Konventionen der Reed-Solomon-Schicht mit QSSTV und EasyPal überein? Dazu gehören
die Paritätsreihenfolge (Parität `bb[0..]` direkt hinter den Daten, Karns `encode_rs` mit `data[k-1]` zuerst
geschoben), die erste Wurzel B0 = 1 mit PRIM = 1 über GF(2^8)/0x11D, die Lage des 7-Byte-Präfixes
(`[k − size mod k, bep & 0xFF, bep >> 8, ext0, ext1, ext2, 0]` vor den Dateidaten) und die Transposition
(Byte p = j·bep + i ist Byte j von Codewort i, Richtung „ENCODE“ von `distribute`).
Gegen Karns `rs.cpp` und eine Transkription von `reedSolomonCoder::encode` ist das bytegenau geprüft
(Festwerte in `tests/test_drm_rs.py`, Quelle `tests/data/rs_ref.c`); offen bleibt, ob ein echter EasyPal-Sender
dieselben Dateien erzeugt (offene Frage 6). Der QSSTV-Encoder ist bei Dateien kleiner als k−7 Byte selbst
fehlerhaft (Puffer kürzer als ein Codewort); wir füllen dort mit Nullen auf.
Prüfung: Dieselbe Datei mit QSSTV und mit uns als `.rsN` kodieren und bytegleich vergleichen. Ein EasyPal-`.rs2`
in unserem Empfänger und ein von uns erzeugtes `.rsN` in QSSTV und EasyPal öffnen.
Stelle: `encodeRs`, `rsEncodeFile` und `transpose` in `drm/drm-rs.js`.

### RS-SIZE

Frage: Wie bestimmen QSSTV und EasyPal die Dateigröße beim Dekodieren? QSSTV rechnet `bep·k − Byte0`
(`reedsolomoncoder.cpp:158`) und schneidet mit `left(coded_file_size)` (Z. 169). Das ist für `size mod k == 0` und
`size mod k ≤ k−7` richtig. Für `size mod k > k−7` ist `bep` um eins größer, und die Rechnung überschreitet die
Dateigröße um `k−6` bis `k−1` Byte; `left()` begrenzt auf `bep·k − 7`, es entstehen angehängte Nullbytes.
Zusätzlich ist `(int)tr_buf[0]` (Z. 158) bei vorzeichenbehaftetem `char` für `Byte0 ≥ 128` negativ; dann ist die
Größe um 256 zu hoch und wird ebenfalls auf `bep·k − 7` begrenzt (ein Nullbyte-Schwanz fast jeder Datei auf x86).
Bei JPEG stören angehängte Nullen nach dem EOI-Marker nicht, bytegleich sind die Dateien so aber nicht.
Unser Sender füllt deshalb (`rsSafeSize`) nach dem JPEG-EOI so auf, dass für die gefüllte Größe `s'` gilt:
`7 ≤ k − (s' mod k) ≤ 127`, also `s' mod k` im Fenster `[k−127, k−7]`, und `s'` die kleinste Größe ≥ Dateigröße ist.
Damit löst weder der `r > k−7`-Fehler noch der Vorzeichenfehler (`Byte0 ≥ 128`) aus. Ein Auffüllen auf ein Vielfaches
von k würde nicht reichen, denn dann ist `Byte0 = k ≥ 128` und QSSTV hängt auf x86 wieder `k−7` Nullbytes an.
Ziel ist, dass QSSTV die Größe sowohl auf x86 (vorzeichenbehaftetes `char`) als auch auf ARM (vorzeichenloses `char`)
exakt liest; der Test rechnet QSSTVs Formel mit beiden `char`-Semantiken nach (Python-Transkription von Z. 158-169,
kein C-Lauf). Unser Decoder rechnet exakt (`bep·k − 7 − ((Byte0 − 7) mod k)`) und liest deshalb auch Dateien von
Sendern ohne Auffüllung.
Offen: wie EasyPal selbst die Größe bestimmt und ob unsere Auffüllung dort stört.
Prüfung: JPEGs mit `size mod k` in {k−6 … k−1}, 0 und 1 (vor dem Auffüllen) als `.rs2` an QSSTV und EasyPal senden (WAV) und die
empfangene Dateigröße vergleichen. Stelle: `rsSafeSize` und `rsDecodeFile` in `drm/drm-rs.js`.

### MOT-TID

Frage: Berechnen QSSTV und EasyPal die Transport-ID genauso wie wir? Unser Hash: für jedes Zeichen `c` mit Index `k`
gilt `xor ^= c; add = (add + c) & 0xFF; add ^= k`, `TID = 256·add + xor`, bei `TID ≤ 2` wird die Namenslänge addiert
(Ref. §2.3, `DABMOT.cpp:113-123`). Offen ist der 8-Bit-Überlauf von `add` (QSSTV rechnet mit einem Byte-Typ, wir
maskieren ausdrücklich). Fremde Empfänger brauchen die TID nur, um Segmente einer Datei zusammenzuhalten und Wiederholungen
zu erkennen; ein abweichender Wert stört also nur, wenn die Fremdsoftware die TID aus dem Namen nachrechnet und prüft.
Der Dateiname enthält einen UTC-Zeitstempel (`fileName`), damit zwei Bilder verschiedene TIDs haben.
Prüfung: Eine Sendung als WAV in QSSTV („From file“) und EasyPal laden; Bild und „already received“-Verhalten bei zwei
aufeinanderfolgenden Dateien prüfen. Stelle: `transportId` in `drm/drm-mot-tx.js`.

### MOT-HEADER

Frage: Stimmt die Bitbelegung des MOT-Headers mit QSSTV und EasyPal überein? Kern 7 Byte (BodySize 28 Bit, HeaderSize
13 Bit, ContentType 6 Bit = 2, ContentSubType 9 Bit = 1), dann TriggerTime (PLI 2, ID 5, 4 Byte 0), VersionNumber (PLI 1,
ID 6, 1 Byte 0) und ContentName (PLI 3, ID 12, Länge in 7 Bit, Zeichensatzbyte 0, Name höchstens 80 Zeichen).
Das ist nach Ref. §2.4 aus `DABMOT.cpp:182-286` gelesen und nur gegen unsere eigene Auslegung getestet.
Bei Segmentgrößen unter 97 Byte (z. B. 4-QAM) passt ein 80 Zeichen langer Name nicht in ein Header-Segment; `buildPackets`
kürzt ihn dann auf Segmentgröße − 17 Zeichen und lässt dabei das Suffix `.rsN` stehen (der Empfänger liest daran die
RS-Stufe). Der Standardname (29 Zeichen) passt in jedes Profil.
Prüfung: WAV in QSSTV und EasyPal laden: Dateiname und Größe müssen erscheinen. Stelle: `motHeader` in `drm/drm-mot-tx.js`.

### MOT-SEGMENT

Frage: Passen Aufbau der MSC-Datengruppe (Flags 0/1/1/1, Typ 3 Header oder 4 Body, Continuity je Typ mod 16,
Repetition 0, Last-Flag und Segmentnummer, TransportID-Feld mit Längenindikator 2, Segmentkopf mit 13 Bit Größe, CRC-16
High-Byte zuerst) und des Datenpakets (Header First=Last=1, ID 0, PPI, Continuity mod 8; kürzere Inhalte mit PPI = 1,
Längenbyte und Nullfüllung) zu QSSTV und EasyPal? Das Overhead von 14 Byte je Rahmen ist mit der Referenz
(Segment = Bytes je Rahmen − 14) abgeglichen, die Feldfolge nicht.
Prüfung: wie MOT-HEADER; zusätzlich ein Bild mit kurzem letztem Segment (PPI-Pfad). Stelle: `dataGroup` und `packet` in
`drm/drm-mot-tx.js`.

### MOT-CAROUSEL

Frage: Stimmt die Sendereihenfolge mit QSSTV und EasyPal überein, und stört unsere Abweichung nicht? Wir senden den
Run-in als „Header, letztes Segment, Segment 0, 1, …“ bis 24 Segmenteinträge (das letzte Segment zählt, der Header
nicht), dann alle Segmente mit Header und letztem Segment vor jedem 50. Segment (auch vor Segment 0), dann den Run-out
mit 10 Segmenteinträgen und zuletzt 5 Zusatzrahmen im Wechsel Header / letztes Segment (H, L, H, L, H), die den
Zellinterleaver leeren. Die Zählweise passt in allen fünf Beispielen der Ref. §2.5 auf ±1 s (20 000 Byte, mit und ohne
RS2), einen Bit-Vergleich gibt es nicht (offene Frage 7). Bei weniger als 24 Segmenten läuft der Run-in mehrfach um. Der Inhalt der 5 Zusatzrahmen (Wechsel H / L) ist durch
den QSSTV-Quelltext nicht belegt (dort steht nur `extraBlocks = 5`); er ist unsere Wahl.
Hinweis: `transportId('bsr.bin') = 46376` ist unser Hash, nicht die TID, die QSSTV für seinen BSR verwendet (0…2).
Prüfung: Dauer und Reihenfolge einer QSSTV-Aufnahme (WAV) mit unserer vergleichen; ein Empfänger, der erst nach dem
Run-in einsteigt, muss das Bild mit RS2 vollständig lesen. Stelle: `carousel` in `drm/drm-mot-tx.js`.

### IMG-JPEG

Frage: Lesen EasyPal, QSSTV, die FM-Funknetz-App und das Dashboard unsere JPEG-Dateien (Name
`<RUFZEICHEN>_<JJJJMMTT-HHMMSS>.jpg`, ContentSubType 1, Endung `.jpg`, mit RS `.jpg.rsN`, Auffüllung mit Nullen nach
dem EOI-Marker), und gilt das auch für den vom Browser erzeugten JPEG-Strom (Baseline, YCbCr 4:2:0)? Offene Fragen 2
und 3 der Referenz.
Empfang: Hinter dem letzten EOI-Marker wird abgeschnitten; enthält die Datei gar keinen EOI, geht sie unverändert an den Browser
(gilt als gelungen nur, wenn der Browser sie wirklich dekodiert).
Prüfung: WAV mit `tools/drm-wav.py encode` erzeugen und in QSSTV („From file“) und EasyPal öffnen; in einer Test-TG ohne Funk
nur lokal mit dem Fake-Reflektor das Dashboard prüfen. Stelle: `fileName` in `drm/drm-tx.js`.

### MOT-PPI

Frage: Wie füllt ein Sender ein Datenpaket, dessen Datengruppe kürzer ist als die Paketnutzlast (letztes Segment, Header),
wenn das Paket länger als 258 Byte ist? QSSTV (`DataDecoder.cpp:98-111`) setzt PPI = 1 und schreibt die Zahl der Nutzbytes
(`iRemainSize / 8`) in ein 8-Bit-Feld; der Empfänger (`sourcedecoder.cpp:133-137`) liest `buffer[1]` als Länge. Das letzte
Segment wird nicht aufgefüllt (`DABMOT.cpp:298-352`). Ab einer Datengruppe von 256 Byte läuft das Längenbyte über; das betrifft
A/2,5/64-QAM (261 Byte High, 313 Byte Low), also erzeugt QSSTV dort selbst ein unlesbares kurzes Paket. Unser Sender
verwendet PPI nur bis 255 Byte (sonst Ausnahme in `packet`). Kurze Segmente, deren Datengruppe 256 Byte oder mehr hätte,
füllen wir innerhalb der Datengruppe mit Nullen auf die volle Größe auf (kein PPI); das Segmentgrößenfeld trägt die wahre Größe,
die CRC-16 steht am Ende der aufgefüllten Gruppe. Offen ist, ob QSSTV und EasyPal solche Gruppen verwenden (Nullen hinter den
`SegmentSize` Bytes) oder an der CRC-Lage scheitern.
Prüfung: Bild in A/2,5/64-QAM mit kurzem letztem Segment (Datengruppe 256-312 Byte) als WAV in QSSTV und EasyPal laden; das
letzte Segment muss ankommen. Stelle: `packet` und `padTo` in `drm/drm-mot-tx.js`.

### MOT-RS63

Frage: Dekodieren QSSTV und EasyPal eine `.rsN`-Datei zum selben Zeitpunkt und mit denselben Erasures wie wir? Unser
Empfänger folgt `sourcedecoder.cpp:459-503`: Er versucht `rsDecodeFile` erst, wenn der Header (Dateiname mit `.rsN`), das
letzte Segment (Gesamtzahl) und mindestens 63 % der Segmente (ganzzahlig, `got·100 ≥ 63·total`) da sind, danach bei jedem
neuen Segment. Fehlende Segmente werden mit Nullen gefüllt und als Segmentindizes (Erasure-Liste wie
`[totalSegments, segmentSize, Indizes…]`) übergeben. Zusätzlich zählen wir vorab die Erasures je Codewort und rufen den
Decoder nicht auf, solange ein Codewort mehr als 255 − k hat (er würde ohnehin scheitern). Gemessen: RS2 liest bei 20 %
fehlenden Segmenten (4 Seeds) und bei spätem Einstieg nach 25 % der Sendung (≈ 15 % fehlend); bei 25 % fehlenden Segmenten
in 0 von 6 Fällen. Offen ist, ob EasyPal schon unter 63 % dekodiert, Segmente mit Fehlern anders löscht oder ein Bild
aus einer Sendung mit FIX-Segmenten anderer Segmentgröße zusammensetzt (wir beginnen dann neu).
Prüfung: Eine EasyPal-Aufnahme mit RS2 ab verschiedenen Einstiegspunkten in QSSTV und unserem Empfänger abspielen und
vergleichen, ab welchem Anteil das Bild erscheint. Stelle: `_complete` in `drm/drm-mot-rx.js`.

### MOT-HYBRID

Frage: Woran erkennen QSSTV und EasyPal eine Hybrid-Übertragung, und erkennen wir sie genauso? Bei Hybrid sendet die
Station per DRM nur eine verschlüsselte FTP-Zugangsinfo, das Bild liegt auf einem Server (Ref. §2.9). QSSTV erkennt das
nur am Dateinamen: `fileName.left(3) == ".de"` oder `"de_"` (`sourcedecoder.cpp`, `saveImage`). Wir übernehmen dieses
Präfix (`isHybrid` in `drm/drm-mot-rx.js`), melden `ignored/hybrid` und verarbeiten die Segmente nicht.
Risiko: Eine normale Bilddatei, deren Name zufällig mit `de_` oder `.de` beginnt, würde ebenfalls verworfen. Unsere
eigenen Namen beginnen mit dem Rufzeichen. Offen ist, ob EasyPal weitere Hybrid-Kennungen verwendet, etwa den
ContentType oder andere Präfixe.
Prüfung: Eine Hybrid-Sendung aus EasyPal oder QSSTV als WAV aufnehmen (nur lokal, nichts senden) und prüfen, dass unser
Empfänger `hybrid` meldet. Eine normale Datei mit dem Namen `de_test.jpg` in QSSTV senden (WAV) und vergleichen, ob QSSTV
sie ebenfalls als Hybrid behandelt. Stelle: `isHybrid` in `drm/drm-mot-rx.js`.

### IMG-JP2

Frage: Welchen Container verwenden EasyPal, QSSTV und die FM-Funknetz-App für JPEG 2000: JP2 mit Boxen (Signatur, `ftyp`,
`jp2h`, `jp2c`) oder einen nackten J2K-Codestream (`FF 4F FF 51`), und mit welcher Endung? Offene Frage 2 der Referenz.
Unser Empfang nimmt beides an: Der Typ wird an den ersten Bytes erkannt (nicht an der Endung), bei JP2 wird die Nutzlast der
`jp2c`-Box (auch mit XLBox und Boxlänge 0) an den Decoder gegeben. Eine abgeschnittene Box oder ein Codestream ohne
Endmarker (FF D9) wird als unvollständig abgelehnt und kommt nicht in die Galerie. Dekodiert werden 1, 3 oder 4 Komponenten
mit 8 Bit; andere Bittiefen (z. B. 12 Bit) lehnt der Empfang ab. Bei RS-Dateien liegt hinter einem nackten Codestream
Nullauffüllung, die vor dem Decoder abgeschnitten wird.
Prüfung: `.jp2`- und `.jpg`-Aufnahmen von EasyPal und QSSTV als WAV durch den Empfang schicken (`tools/drm-wav.py`) und das
Bild mit dem Original vergleichen; auffällig sind Bilder mit anderer Bittiefe oder Farbraum (YCC, Palette).
Stelle: `jp2Codestream` in `drm/drm-image.js`.

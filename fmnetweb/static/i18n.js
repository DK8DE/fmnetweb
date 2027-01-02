// SPDX-License-Identifier: GPL-2.0-or-later
// Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)
//
// Zweisprachige Oberfläche (Deutsch/Englisch).
//
// Die Oberfläche ist auf Deutsch geschrieben. Ist Englisch gewählt, übersetzt
// diese Datei alle sichtbaren Texte der Seite – auch solche, die später per
// JavaScript oder als Meldung vom Dienst erscheinen – über ein Wörterbuch:
//  1. ganzer Text bekannt → Übersetzung,
//  2. Muster mit Platzhaltern (%s, %d, {}) → Übersetzung mit eingesetzten Werten,
//  3. sonst werden bekannte Teilstücke ersetzt (zusammengesetzte Texte).
// Rufzeichen, TG-Nummern und Namen aus dem Netz bleiben unverändert.
// Die Wahl steht auf dem Linux-PC (data-lang) und gilt für jeden Browser.
// Ohne gespeicherte Wahl gilt localStorage "fmnw-lang", sonst die Browsersprache
// (de* → Deutsch, sonst Englisch).
(function () {
  'use strict';
  const LS = 'fmnw-lang';

  function storedLang() {
    const v = document.documentElement.getAttribute('data-lang');
    return v === 'de' || v === 'en' ? v : '';
  }

  function localLang() {
    try {
      const v = localStorage.getItem(LS);
      if (v === 'de' || v === 'en') return v;
    } catch (e) { /* ohne Speicher */ }
    return '';
  }

  function pick() {
    const saved = storedLang();
    if (saved) return saved;
    const local = localLang();
    if (local) return local;
    const nav = (navigator.languages && navigator.languages[0]) || navigator.language || 'de';
    return /^de\b/i.test(nav) ? 'de' : 'en';
  }

  function saveLang(l) {
    return fetch('/api/lang', {
      method: 'POST',
      credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ lang: l }),
    }).then((r) => r.json().then((d) => ({ r: r, d: d }))).then((res) => {
      if (!res.r.ok || !res.d || !res.d.ok) throw new Error('lang');
      return res.d;
    });
  }

  const LANG = pick();
  document.documentElement.lang = LANG;
  window.FMNW_LANG = LANG;

  // --- Wörterbuch Deutsch → Englisch -------------------------------------
  const D = {
    // Kopfzeile, Reiter, allgemein
    'Verbinde …': 'Connecting …',
    'Ton startet beim ersten Klick': 'Audio starts on first click',
    'FMNetWeb-Version': 'FMNetWeb version',
    'FMNetWeb Version': 'FMNetWeb version',
    'Verbindung zum Funknetz ausschalten': 'Disconnect from the network',
    'Verbindung zum Funknetz einschalten': 'Connect to the network',
    'Einstellungen': 'Settings',
    'Systemüberwachung': 'System monitor',
    'CPU-Belastung': 'CPU load',
    'CPU-Belastung als Verlauf': 'CPU load over time',
    'CPU-Temperatur': 'CPU temperature',
    'nicht verfügbar': 'unavailable',
    'RAM-Auslastung': 'RAM usage',
    'Arbeitsspeicher wird gelesen …': 'Reading memory …',
    'Festplatten-Füllstand': 'Disk usage',
    'Festplatte wird gelesen …': 'Reading disk …',
    'Systemwerte gerade nicht verfügbar.': 'System values are unavailable right now.',
    'Tablet-Ansicht': 'Tablet view',
    'Normale Ansicht': 'Normal view',
    'Einstellungen – Update verfügbar': 'Settings – update available',
    'Ansicht': 'View',
    '📻 Funk': '📻 Radio',
    '📷 SSTV': '📷 SSTV',
    'Deutsch': 'Deutsch',
    'Sprache': 'Language',
    'Die Sprache gilt für alle Browser dieser Station.': 'The language applies to every browser of this station.',
    'Die Sprache konnte nicht gespeichert werden.': 'The language could not be saved.',
    'Schließen': 'Close',
    'Abbrechen': 'Cancel',
    'Speichern': 'Save',
    'Wechseln': 'Switch',
    'wechseln ›': 'switch ›',
    'Umschalten': 'Switch',
    'keine': 'none',
    'Standard': 'Default',
    'Test': 'Test',
    'ok': 'ok',

    // Display und Funkbetrieb
    'SPRECHGRUPPE': 'TALKGROUP',
    'Stationen auf dieser TG anzeigen': 'Show stations on this TG',
    'Stationen auf der TG': 'Stations on the TG',
    'Stationen auf TG': 'Stations on TG',
    'Gerade keine Station auf dieser TG.': 'No station on this TG right now.',
    'Stationen werden abgefragt …': 'Fetching stations …',
    'Auf dieser TG eingestellt: %d': 'Tuned to this TG: %d',
    'Hören im Monitor mit: %d': 'Listening via monitor: %d',
    'Station': 'Station',
    'Gegenstation sendet mit': 'Other station transmits with',
    'Zuletzt auf dieser TG gehört': 'Last heard on this TG',
    'Zuletzt auf dieser TG': 'Last on this TG',
    'Zuletzt auf TG': 'Last on TG',
    'Zuletzt gehört': 'Last heard',
    'Buddy-Liste': 'Buddy list',
    'Liste verschieben': 'Move list',
    'Listenhöhe ändern': 'Resize list',
    'In Tablet-Ansicht zeigen': 'Show in tablet view',
    'Noch nichts gehört.': 'Nothing heard yet.',
    'Noch keine Einträge.': 'No entries yet.',
    'Noch keine Buddys.': 'No buddies yet.',
    'in die Buddy-Liste übernehmen': 'add to buddy list',
    'aus der Buddy-Liste entfernen': 'remove from buddy list',
    'sofort folgen, wenn er spricht': 'follow immediately when talking',
    'nur melden, nicht selbst wechseln': 'notify only, do not switch',
    'Sofort': 'Auto',
    'Bei Aktivität selbst auf diese TG wechseln': 'Switch to this TG when it becomes active',
    '%s aus der Buddy-Liste entfernen': 'remove %s from buddy list',
    'Buddy entfernen': 'Remove buddy',
    '%s: Anmeldung und letzte Durchgänge anzeigen': '%s: show login and last transmissions',
    'Zuletzt gesprochen': 'Last talked',
    'Angemeldet': 'Logged in',
    'Gerade nicht am Netz angemeldet': 'Not logged in to the network right now',
    'Anmeldung wird abgefragt …': 'Checking login …',
    'Stand %s': 'As of %s',
    'keine TG gewählt': 'no TG selected',
    'Du bist auf dieser TG': 'You are on this TG',
    'Bisher nicht gehört.': 'Not heard so far.',
    '%s aus der Buddy-Liste löschen?': 'Remove %s from the buddy list?',
    'Hinweis ausblenden': 'Hide notice',
    'Vorherige Favoriten-TG': 'Previous favourite TG',
    'Nächste Favoriten-TG': 'Next favourite TG',
    '★ Favoriten': '★ Favourites',
    'Favoriten-TG direkt wählen': 'Choose favourite TG directly',
    'TG Speicher': 'Save TG',
    'TG gespeichert': 'TG saved',
    'Keine TG gewählt': 'No TG selected',
    'Favorit konnte nicht gespeichert werden.': 'Could not save favourite.',
    'Entfernen': 'Remove',
    'kein Name': 'no name',
    'Name': 'Name',
    'Ändern': 'Change',
    'Speichern fehlgeschlagen': 'Save failed',
    'Name konnte nicht gespeichert werden.': 'Could not save name.',
    'Oberfläche': 'Appearance',
    'Skin': 'Skin',
    'Standard ist die ursprüngliche Oberfläche. Die anderen Skins haben ein eigenes Layout.': 'Standard is the original interface. The other skins have their own layout.',
    'Skin wird umgeschaltet …': 'Switching skin …',
    'Skin konnte nicht umgeschaltet werden.': 'Could not switch skin.',
    'Skins konnten nicht geladen werden.': 'Could not load skins.',
    'FM-Funknetz · Band': 'FM network · band',
    'läuft': 'running',
    'aus': 'off',
    'Gerade spricht niemand': 'Nobody is talking right now',
    'Funk': 'Radio',
    'Höchstens 28 Monitor-TGs erlaubt.': 'At most 28 monitor TGs allowed.',
    'TG ist kein Favorit.': 'TG is not a favourite.',
    'Als Monitor-TG überwachen (Sprecher am Reflektor, Suchlauf „Monitor-TGs“)': 'Monitor this TG (talkers on the reflector, scan “Monitor TGs”)',
    'Aus Favoriten entfernen; Monitor-TG wird ggf. mit entfernt': 'Remove from favourites; also removes the monitor TG if set',
    'Suchlauf nur für TGs mit Monitor-Häkchen in der Favoritenliste': 'Scan only TGs with the monitor checkbox in the favourite list',
    'Suchlauf springt auf alle gerade aktiven TGs im FM-Netz (MQTT)': 'Scan jumps to every currently active TG in the FM network (MQTT)',
    'Suchlauf aktiv – springt auf aktive TGs im ganzen Netz.': 'Scan active – jumps to active TGs across the whole network.',
    'Suchlauf aktiv – nur Monitor-TGs (Häkchen in ★ Favoriten), nicht nur „Gemerkt“.': 'Scan active – monitor TGs only (checkbox in ★ Favourites), not only saved ones.',
    'Ansicht Funk oder SSTV': 'Radio or SSTV view',
    'Favoriten (◀ TG ▶):': 'Favourites (◀ TG ▶):',
    'Keine Favoriten eingestellt.': 'No favourites set.',
    'Keine Favoriten eingestellt – unter ⚙ Einstellungen festlegen.': 'No favourites set – choose them under ⚙ Settings.',
    'Keine Favoriten-TGs eingestellt (Einstellungen).': 'No favourite TGs set (settings).',
    'Keine Favoriten-TGs eingestellt': 'No favourite TGs set',
    'TG eingeben': 'Enter TG',
    'Talkgroup-Nummer': 'Talkgroup number',
    'Bitte eine Zahl mit höchstens 8 Ziffern eingeben.': 'Please enter a number with at most 8 digits.',
    'Suchlauf': 'Scan',
    'Suchlauf an': 'Scan on',
    'Suchlauf starten': 'Start scan',
    'Suchlauf stoppen': 'Stop scan',
    'Suchlauf über': 'Scan over',
    'SUCHLAUF AN · hält TG': 'SCAN ON · holding TG',
    'SUCHLAUF AN · Haltezeit': 'SCAN ON · hold time',
    'SUCHLAUF AN · TG': 'SCAN ON · TG',
    'SUCHLAUF AUS': 'SCAN OFF',
    'Ganzes Netz': 'Whole network',
    'SENDEN': 'TRANSMIT',
    'SENDET': 'ON AIR',
    '▶ SENDE ·': '▶ TRANSMITTING ·',
    '▶ SENDET · anderes Gerät': '▶ TRANSMITTING · other device',
    '… warte auf Sendefreigabe': '… waiting for transmit clearance',
    'gedrückt halten · am PC: Leertaste': 'hold down · on a PC: space bar',
    'antippen zum Senden · nochmal antippen beendet': 'tap to transmit · tap again to stop',
    'Tasten': 'Hold',
    'Rasten': 'Latch',
    'Zwischen Tasten und Rasten umschalten': 'Switch between hold and latch',
    'Tasten: gedrückt halten zum Senden': 'Hold: hold down to transmit',
    'Rasten: antippen sendet, nochmal antippen beendet': 'Latch: tap to transmit, tap again to stop',
    'Mikrofonpegel ·': 'Microphone level ·',
    'Fremdsendung ·': 'Other transmission ·',
    '· noch': '· remaining',
    'noch': 'remaining',
    '· weiter in': '· next in',
    '· verbunden': '· connected',
    '· Build': '· build',
    'Auf TG': 'On TG',
    'auf TG': 'on TG',
    'Echotest: TG': 'Echo test: TG',
    '– kurz sprechen, danach hörst du dich selbst.': '– speak briefly, then you will hear yourself.',
    'Jetzt aktiv': 'Active now',
    'Gerade kein Betrieb': 'No activity right now',
    'Gerade kein Betrieb ·': 'No activity right now ·',
    'Antippen = wechseln': 'Tap = switch',
    'Monitor': 'Monitor',
    'Monitor:': 'Monitor:',
    'Monitor: –': 'Monitor: –',
    'Monitor-TGs': 'Monitor TGs',
    'Empfang auf diese TG stellen': 'Listen on this TG',
    'Auf TG %d wird gesprochen, Empfang auf diese TG stellen': 'TG %d is active, listen on this TG',
    'nicht verbunden': 'not connected',
    'Nicht verbunden': 'Not connected',
    'Verbindung ausgeschaltet': 'Connection switched off',
    'Keine Verbindung zum Dienst – neuer Versuch …': 'No connection to the service – retrying …',
    'Bitte einmal in die Seite klicken – erst dann sind Ton und Mikrofon frei.': 'Please click once into the page – only then are audio and microphone enabled.',
    'AudioWorklet fehlt – Seite über https:// öffnen': 'AudioWorklet missing – open the page via https://',
    'Ton konnte nicht gestartet werden:': 'Audio could not be started:',

    // Scanner / Band
    '📶 Scanner': '📶 Scanner',
    'Scanner': 'Scanner',
    'Band wird geladen …': 'Loading band …',
    'Band vergrößern': 'Zoom in',
    'Band verkleinern': 'Zoom out',
    'Alles': 'All',
    '(Linie antippen = dort hören)': '(tap a line = listen there)',
    'TG aktiv': 'TG active',
    'TGs aktiv': 'TGs active',
    'TGs im Band': 'TGs in the band',
    'im Band': 'in the band',
    '· eben noch aktiv': '· active a moment ago',

    // Ton
    'Ton': 'Audio',
    'Sende-Bitrate': 'Transmit bitrate',
    'Vorgabe 20 kbit/s. Mehr klingt voller, belastet aber auch das Funknetz stärker. Die Bitrate gilt nur für das eigene Senden, auch für den Echotest. Die Abtastrate bleibt 16 kHz. Andere Stationen hörst du in der Bitrate, mit der sie senden.': 'Default 20 kbit/s. More sounds fuller but also puts more load on the FM-Funknetz. The bitrate applies only to your own transmission, including the echo test. The sample rate stays 16 kHz. Other stations are heard at the bitrate they transmit.',
    'Lautstärke': 'Volume',
    'Empfangspegel': 'Receive level',
    'Mikrofonpegel': 'Microphone level',
    'Ausgabe-Lautstärke': 'Output volume',
    'Mikrofon-Lautstärke': 'Microphone volume',
    'Ausgabe-Lautstärke in Prozent': 'Output volume in percent',
    'Mikrofon-Lautstärke in Prozent': 'Microphone volume in percent',
    'EQ gesamt aktiv': 'EQ on',
    '5-Band-EQ für das Senden': '5-band EQ for transmit',
    'Der EQ wirkt auf das Mikrofon, bevor der Ton gesendet wird. Den Punkt hoch oder runter ziehen ändert die Anhebung, nach links oder rechts die Frequenz. Die Balken links und rechts stellen die Bandbreite ein. Doppelklick setzt das Band auf 0 dB. Sobald ein Band nicht auf 0 dB steht, ist der EQ eingeschaltet. Mit dem Häkchen lässt er sich wieder ausschalten. Dieser Browser merkt sich die Einstellung im Cookie.': 'The EQ acts on the microphone before the audio is sent. Drag a point up or down to change the boost, left or right to change the frequency. The bars on the left and right set the bandwidth. Double-click sets the band back to 0 dB. As soon as a band is not at 0 dB, the EQ is on. The checkbox turns it off again. This browser remembers the setting in a cookie.',
    'Echounterdrückung': 'Echo cancellation',
    'Rauschunterdrückung': 'Noise suppression',
    'Automatische Aussteuerung': 'Automatic gain control',
    'Falls der Ton zu schmal wirkt, können die Audiobearbeitungen deaktiviert werden.': 'If the audio sounds too thin, the audio processing can be switched off.',
    'Hochpass (Hz)': 'High-pass (Hz)',
    'Tiefpass (Hz)': 'Low-pass (Hz)',
    'Hochpass in Hertz': 'High-pass in hertz',
    'Tiefpass in Hertz': 'Low-pass in hertz',
    'Schneidet tiefe Anteile unter dieser Frequenz. Vorgabe 80 Hz, damit die Stimme ihre Tiefen behält und Rumpeln wegbleibt.': 'Cuts low parts below this frequency. Default 80 Hz, so the voice keeps its bass and rumble stays out.',
    'Schneidet hohe Anteile über dieser Frequenz. Vorgabe 7000 Hz. Die Abtastrate bleibt 16 kHz.': 'Cuts high parts above this frequency. Default 7000 Hz. The sample rate stays 16 kHz.',
    'Noise Gate': 'Noise gate',
    'Nur beim Senden. Unter der Schwelle geht der Mikrofonton gegen Stille. Dieser Browser merkt sich die Einstellung im Cookie.': 'Transmit only. Below the threshold the microphone audio goes toward silence. This browser remembers the setting in a cookie.',
    'Gate-Schwelle (dB)': 'Gate threshold (dB)',
    'Gate-Schwelle in Dezibel': 'Gate threshold in decibels',
    'Gate-Attack (ms)': 'Gate attack (ms)',
    'Gate-Attack in Millisekunden': 'Gate attack in milliseconds',
    'Wie schnell das Noise Gate aufmacht. Kleinere Werte öffnen schneller. Vorgabe 2 ms.': 'How quickly the noise gate opens. Smaller values open faster. Default 2 ms.',
    'Kompressor': 'Compressor',
    'Nur beim Senden. Über der Schwelle wird der Pegel gedrückt und danach um den Ausgangspegel angehoben. Dieser Browser merkt sich die Einstellung im Cookie.': 'Transmit only. Above the threshold the level is reduced and then raised by the output level. This browser remembers the setting in a cookie.',
    'Kompressor-Schwelle (dB)': 'Compressor threshold (dB)',
    'Kompressor-Schwelle in Dezibel': 'Compressor threshold in decibels',
    'Kompressor-Verhältnis': 'Compressor ratio',
    'Kompressor-Ausgangspegel (dB)': 'Compressor output level (dB)',
    'Kompressor-Ausgangspegel in Dezibel': 'Compressor output level in decibels',
    'Für alle Browser dieser Station': 'For every browser of this station',
    'Gilt für die drei Bearbeitungen und die beiden Filter. Lautstärke, Mikrofon und Lautsprecher bleiben bei diesem Browser.': 'Applies to the three processes and the two filters. Volume, microphone and speaker stay with this browser.',
    'Die Stationswerte konnten nicht gelesen werden.': 'The station settings could not be read.',
    'Die Audioeinstellung konnte nicht gespeichert werden.': 'The audio setting could not be saved.',
    '🔊 Ton (Lautstärke, Mikrofon, Lautsprecher)': '🔊 Audio (volume, microphone, speaker)',
    'Lautstärke in Prozent': 'Volume in percent',
    'Mikrofon': 'Microphone',
    'Lautsprecher': 'Speaker',
    'Geräte anzeigen (Mikrofon erlauben)': 'Show devices (allow microphone)',
    'Mikrofon-Test: Pegel ohne Senden': 'Microphone test: level without transmitting',
    'Mikrofon nicht freigegeben – Seite über https:// öffnen und Mikrofon erlauben (siehe Anleitung).': 'Microphone not allowed – open the page via https:// and allow the microphone (see manual).',
    'Gespeichertes Mikrofon nicht gefunden – Standard wird verwendet.': 'Saved microphone not found – using the default.',
    'Gespeicherter Lautsprecher nicht gefunden – Standard wird verwendet.': 'Saved speaker not found – using the default.',
    'Lautsprecher nicht verfügbar – Standard wird verwendet.': 'Speaker not available – using the default.',
    'Lautsprecher-Auswahl wird von diesem Browser nicht unterstützt – Ausgabe über das Systemgerät.': 'This browser does not support choosing the speaker – using the system device.',

    // RC-28
    'RC-28': 'RC-28',
    '🎛 RC-28 Drehgeber': '🎛 RC-28 rotary encoder',
    'RC-28 verbinden': 'Connect RC-28',
    'Drehknopf': 'Rotary knob',
    'fein (15 Schritte je TG)': 'fine (15 steps per TG)',
    'mittel (30 Schritte je TG)': 'medium (30 steps per TG)',
    'grob (60 Schritte je TG)': 'coarse (60 steps per TG)',
    'TRANSMIT = senden · Knopf = Favoriten-TG wählen · F-1 = wechseln · F-2 = Suchlauf': 'TRANSMIT = transmit · knob = choose favourite TG · F-1 = switch · F-2 = scan',
    'F-1 = wechseln': 'F-1 = switch',
    'nicht verbunden – Knopf drücken und „Icom RC-28“ auswählen': 'not connected – press the button and choose “Icom RC-28”',
    'RC-28 nicht verbunden – ist er eingesteckt und von keinem anderen Programm belegt?': 'RC-28 not connected – is it plugged in and not in use by another program?',

    // HW-PTT über Serial
    'HW-PTT über Serial': 'HW-PTT via serial',
    'Info': 'Info',
    'Verbinden': 'Connect',
    'Verbindung trennen': 'Disconnect',
    'PTT rasten': 'Latch PTT',
    'Aus': 'Off',
    'Nächste aktive TG': 'Next active TG',
    'Nächste Favoriten-TG': 'Next favourite TG',
    'Vorherige Favoriten-TG': 'Previous favourite TG',
    'Nächste aktive Favoriten-TG': 'Next active favourite TG',
    'Nächster aktiver Buddy': 'Next active buddy',
    'Buddy mit zwei Sternen': 'Two-star buddy',
    'Standard-TG': 'Default TG',
    'Vorherige TG': 'Previous TG',
    'Audio stumm': 'Mute audio',
    'Mikrofon stumm': 'Mute microphone',
    'Lautstärke lauter': 'Volume up',
    'Lautstärke leiser': 'Volume down',
    'Funk und SSTV wechseln': 'Switch radio and SSTV',
    'Öffnet Funk.': 'Opens Radio.',
    'Öffnet SSTV.': 'Opens SSTV.',
    'Wechselt zwischen Funk und SSTV.': 'Switches between Radio and SSTV.',
    'Einfachklick': 'Single click',
    'Doppelklick': 'Double click',
    'Einrasten': 'Latch',
    'Einrasten gilt nur bei PTT. Ein Druck schaltet dann zwischen Dauersenden und Aus hin und her.': 'Latch applies only to PTT. One press then toggles continuous transmit on and off.',
    'Einrasten gilt nur bei PTT und gilt gemeinsam für SENDEN, die Leertaste und die Hardware-Tasten. Ein Druck schaltet dann zwischen Dauersenden und Aus hin und her. Der Schalter oben rechts auf SENDEN stellt dieselbe Wahl ein. RI ist ohne Einstellung aus. Der Doppelklick ist der zweite Druck innerhalb von etwa 0,4 Sekunden. Solange dafür eine Funktion gewählt ist, führt ein einzelner Druck seine Funktion erst nach dieser kurzen Wartezeit aus. PTT ohne Einrasten sendet dann nur, wenn die Taste danach noch gedrückt ist. PTT als Doppelklick schaltet zwischen Dauersenden und Aus.': 'Latch applies only to PTT and is shared by TRANSMIT, the space bar and the hardware keys. One press then toggles continuous transmit on and off. The switch at the top right of TRANSMIT sets the same choice. RI is off until you choose a function. A double click is a second press within about 0.4 seconds. While a double-click function is chosen, a single press runs its function only after that short wait. PTT without latch then transmits only if the key is still held. PTT as a double click toggles continuous transmit on and off.',
    'Ein Druck auf den HW-Schalter schaltet zwischen Dauersenden und Aus hin und her.': 'One press of the hardware switch toggles continuous transmit on and off.',
    'USB-Seriell-Adapter am PC anschließen. CTS, RSD, DCD oder RI mit 10 kΩ auf 3,3 V legen und gegen Masse (GND) brücken. Für jeden Eingang die Funktion wählen. RI ist ohne Einstellung aus. Bei PTT wird gesendet, solange gebrückt ist. Suchlauf und die Stummschaltungen schalten mit jedem Druck um. Die Sprungfunktionen wechseln die TG. Bist du im Reiter SSTV und drückst eine Hardware-Taste, die die TG wechselt, einem Buddy folgt oder den Suchlauf schaltet, wechselt FMNetWeb auf den Reiter Funk und führt den Befehl aus. Die Sprungfunktionen wechseln die TG: nächste und vorherige Favoriten-TG wie die Tasten ◀ TG und TG ▶, nächste aktive Favoriten-TG und die Buddy-Sprünge nur zu TGs, auf denen gerade jemand spricht oder vor weniger als 10 Sekunden gesprochen hat. Standard-TG wählt die eingestellte Standard-Talkgroup, vorherige TG die zuletzt gewählte TG. Lautstärke lauter und leiser ändern die Empfangslautstärke um 5 Prozent. Aufnahme startet den Mitschnitt des Empfangs auf der aktuellen TG, der nächste Druck beendet ihn. Funk öffnet die Funkansicht, SSTV die SSTV-Ansicht. Funk und SSTV wechseln schaltet zwischen beiden um. Nur in Chrome, Edge, Opera und Vivaldi. Die seriellen Tasten werden in einem eigenen Thread abgefragt und reagieren auch, wenn der Tab im Hintergrund liegt.': 'Connect the USB serial adapter to the PC. Pull CTS, RSD, DCD or RI to 3.3 V through 10 kΩ and bridge it to ground (GND). Choose the function of each input. RI is off until you choose a function. With PTT, transmission lasts while the line is bridged. Scan and the mute functions toggle on each press. The jump functions change the TG. If you are on the SSTV tab and press a hardware key that changes the TG, follows a buddy or toggles scan, FMNetWeb switches to the Radio tab and runs the command. The jump functions change the TG: next and previous favourite TG work like the ◀ TG and TG ▶ buttons, and next active favourite TG and the buddy jumps go only to TGs where someone is talking now or talked less than 10 seconds ago. Default TG selects the configured default talkgroup, and previous TG selects the TG chosen last. Volume up and volume down change the receive volume by 5 percent. Record starts recording receive audio on the current TG, and the next press stops it. Radio opens the radio view, SSTV opens the SSTV view. Switch radio and SSTV toggles between the two. Only in Chrome, Edge, Opera and Vivaldi. The serial keys are polled in their own thread and also respond when the tab is in the background.',
    'DTR LED testen': 'Test DTR LED',
    'DTR LED blinken testen': 'Test DTR LED blink',
    'RTS LED testen': 'Test RTS LED',
    'RTS LED blinken testen': 'Test RTS LED blink',
    'TXD LED testen': 'Test TXD LED',
    'TXD LED blinken testen': 'Test TXD LED blink',
    'Der Lampenknopf neben jeder Auswahl schaltet die LED zum Prüfen ein oder aus, unabhängig von der gewählten Meldung. Beim Verlassen der Seite geht der Test wieder aus.': 'The lamp button beside each choice switches the LED on or off for checking, regardless of the chosen signal. Leaving the page turns the test off again.',
    'DTR dauer leuchten': 'DTR steady',
    'DTR blinken': 'DTR blink',
    'RTS dauer leuchten': 'RTS steady',
    'RTS blinken': 'RTS blink',
    'TXD dauer leuchten': 'TXD steady',
    'TXD blinken': 'TXD blink',
    'PTT': 'PTT',
    'Buddy spricht': 'Buddy talking',
    'Buddy mit zwei Sternen spricht': 'Two-star buddy talking',
    'Monitor-TG aktiv': 'Monitor TG active',
    'Sofort-Wechsel aktiv': 'Immediate switch active',
    'SSTV aktiv': 'SSTV active',
    'Stummgeschaltet': 'Muted',
    'Buddy-Nachlauf': 'Buddy afterglow',
    'Suchlauf hält auf einer TG': 'Scan holding on a TG',
    'Eigenes SSTV wird gesendet': 'Own SSTV is transmitting',
    'Empfang auf der aktuellen TG': 'Receiving on the current TG',
    'Funknetz verbunden': 'Radio network connected',
    'Diese Taste löst nichts aus.': 'This key does nothing.',
    'Sendet, solange die Taste gedrückt ist. Mit Einrasten schaltet ein Druck zwischen Dauersenden und Aus.': 'Transmits while the key is held. With latch, one press toggles continuous transmit on and off.',
    'Schaltet den Suchlauf ein oder aus.': 'Turns scan on or off.',
    'Wechselt auf die nächste TG, auf der gerade jemand spricht oder vor weniger als 10 Sekunden gesprochen hat.': 'Switches to the next TG where someone is talking now or talked less than 10 seconds ago.',
    'Geht zur nächsten Favoriten-TG, wie die Taste TG ▶.': 'Goes to the next favourite TG, like the TG ▶ button.',
    'Geht zur vorherigen Favoriten-TG, wie die Taste ◀ TG.': 'Goes to the previous favourite TG, like the ◀ TG button.',
    'Geht zur nächsten Favoriten-TG, auf der gerade jemand spricht oder vor weniger als 10 Sekunden gesprochen hat.': 'Goes to the next favourite TG where someone is talking now or talked less than 10 seconds ago.',
    'Wechselt auf die TG, auf der ein Buddy aus der Liste spricht oder vor weniger als 10 Sekunden gesprochen hat.': 'Switches to the TG where a buddy from the list is talking or talked less than 10 seconds ago.',
    'Wie der nächste aktive Buddy, aber nur Buddies mit zwei Sternen.': 'Like the next active buddy, but only buddies with two stars.',
    'Wechselt auf die eingestellte Standard-Talkgroup.': 'Switches to the configured default talkgroup.',
    'Wechselt auf die TG, die zuletzt gewählt war.': 'Switches to the TG that was selected last.',
    'Schaltet den Empfang stumm oder wieder an.': 'Mutes receive or turns it back on.',
    'Schaltet nur das eigene Mikrofon stumm. Der Empfang bleibt an.': 'Mutes only the local microphone. Receive stays on.',
    'Schaltet nur die SSTV-Töne stumm. Sprache bleibt hörbar.': 'Mutes only the SSTV tones. Speech stays audible.',
    'Erhöht die Empfangslautstärke um 5 Prozent.': 'Raises the receive volume by 5 percent.',
    'Verringert die Empfangslautstärke um 5 Prozent.': 'Lowers the receive volume by 5 percent.',
    'Startet die Aufnahme des Empfangs auf der aktuellen TG. Der nächste Druck beendet sie.': 'Starts recording receive audio on the current TG. The next press stops it.',
    'Aufnahme': 'Record',
    'Aufnahme an': 'Recording',
    'Aufnahmen': 'Recordings',
    'Gespräch auf der aktuellen TG aufnehmen': 'Record the conversation on the current TG',
    'Aufnahmen ansehen, herunterladen, löschen oder senden': 'View, download, delete or send recordings',
    'Aufnahmen ansehen, herunterladen oder senden': 'View, download or send recordings',
    'Noch keine Aufnahme.': 'No recording yet.',
    'Gespeicherte Aufnahmen': 'Saved recordings',
    'Herunterladen': 'Download',
    'Anhören': 'Listen',
    'Stopp': 'Stop',
    'Ja, senden': 'Yes, send',
    'Wiedergabe beenden': 'Stop playback',
    'Aufnahme läuft': 'Recording',
    'Kein Empfangston aufgenommen': 'No receive audio recorded',
    'Aufnahme gespeichert': 'Recording saved',
    'Aufnahme nach 10 Minuten beendet': 'Recording stopped after 10 minutes',
    'Aufnahme beendet: TG gewechselt': 'Recording stopped: TG changed',
    'Aufnahme läuft schon': 'Recording is already running',
    'Aufnahme ist abgeschaltet': 'Recording is switched off',
    'Aufnahme konnte nicht gestartet werden': 'Recording could not be started',
    'Aufnahme nicht möglich: Wiedergabe läuft': 'Cannot record: playback is running',
    'Aufnahme nicht gefunden': 'Recording not found',
    'Löschen nicht bestätigt': 'Delete not confirmed',
    '%s löschen?': 'Delete %s?',
    'Aufbewahrte Aufnahmen': 'Recordings kept',
    'Vorgabe 20, möglich sind 1 bis 100. Ist die Zahl erreicht, wird vor der nächsten Aufnahme die älteste gelöscht. Eine kleinere Zahl löscht die ältesten Aufnahmen sofort.': 'Default 20, allowed range 1 to 100. When the number is reached, the oldest recording is deleted before the next one. A smaller number deletes the oldest recordings immediately.',
    'Senden nicht möglich: Aufnahme läuft': 'Cannot send: recording is running',
    'Senden der Aufnahme nicht auf einer SSTV-TG': 'Recordings cannot be sent on an SSTV TG',
    'Es wird schon eine Aufnahme gesendet': 'A recording is already being sent',
    'Senden der Aufnahme nicht bestätigt': 'Sending the recording was not confirmed',
    'Senden der Aufnahme nicht möglich': 'The recording cannot be sent',
    'Wiedergabe beendet': 'Playback ended',
    'Wiedergabe fehlgeschlagen': 'Playback failed',
    'Diese LED bleibt aus.': 'This LED stays off.',
    'Leuchtet, solange du sendest oder die Sendetaste eingerastet ist. Beim Dauerlicht blinkt sie in den letzten 15 Sekunden der Sendezeit.': 'Lights while you transmit or the transmit key is latched. With steady light it blinks in the last 15 seconds of the transmit time.',
    'Leuchtet, solange ein Rufzeichen aus der Buddy-Liste spricht.': 'Lights while a callsign from the buddy list is talking.',
    'Leuchtet, solange ein Buddy mit zwei Sternen spricht.': 'Lights while a two-star buddy is talking.',
    'Leuchtet, solange auf einer Monitor-TG jemand spricht.': 'Lights while someone is talking on a monitor TG.',
    'Leuchtet, solange auf einer Favoriten-TG mit Sofort jemand spricht.': 'Lights while someone is talking on a favourite TG with Auto.',
    'Leuchtet, solange auf TG 26599 oder 265990 jemand anderes sendet.': 'Lights while someone else is transmitting on TG 26599 or 265990.',
    'Leuchtet, solange der Empfang stumm ist.': 'Lights while receive is muted.',
    'Leuchtet, solange ein Buddy spricht, und danach noch etwa 5 Sekunden.': 'Lights while a buddy is talking, and for about 5 seconds afterwards.',
    'Leuchtet, solange der Suchlauf auf einer gefundenen TG stehen bleibt.': 'Lights while scan stays on a TG it has found.',
    'Leuchtet, solange diese Seite ein SSTV-Bild sendet.': 'Lights while this page is transmitting an SSTV picture.',
    'Leuchtet, solange die SSTV-Töne stumm sind.': 'Lights while the SSTV tones are muted.',
    'Leuchtet, solange das eigene Mikrofon stumm ist.': 'Lights while the local microphone is muted.',
    'Leuchtet, solange auf der eingestellten TG jemand anderes spricht.': 'Lights while someone else is talking on the selected TG.',
    'Leuchtet, solange die Verbindung zum Funknetz steht.': 'Lights while the connection to the radio network is up.',
    'Leuchtet, solange der Suchlauf eingeschaltet ist.': 'Lights while scan is on.',
    'LED über 1 kΩ an 3,3 V, Kathode an DTR, RTS oder TXD. Ohne Meldung liegt der Ausgang auf HIGH, die LED ist aus. Dauerleuchten zieht den Ausgang auf LOW, die LED leuchtet. Blinken wechselt etwa zweimal pro Sekunde zwischen LOW und HIGH. Ist die LED aus, gilt das Ereignis, das zuerst eintrifft. Kommt danach das andere Ereignis dazu, überschreibt es den aktuellen Zustand. Beginnen beide im selben Moment, gewinnt das Dauerleuchten. Endet eines von beiden, zeigt die LED wieder das Ereignis, das noch ansteht. PTT leuchtet, solange du sendest, auch wenn du SENDEN in der Oberfläche drückst, und bleibt an, solange die Sendetaste eingerastet ist. Sind bei Dauerleuchten noch höchstens 15 Sekunden der maximalen Sendezeit übrig, blinkt die PTT-LED statt zu leuchten. Sofort-Wechsel ist das Häkchen Sofort in den Favoriten. SSTV aktiv heißt: auf TG 26599 oder 265990 sendet jemand anderes. Stummgeschaltet heißt: der Empfang ist stumm. Buddy-Nachlauf bleibt nach dem Ende einer Buddy-Sendung noch etwa 5 Sekunden an. Suchlauf hält auf einer TG, solange der Suchlauf dort stehen bleibt. Eigenes SSTV wird gesendet, solange diese Seite ein Bild überträgt. SSTV-Töne stumm und Mikrofon stumm gelten nur für diese beiden Stummschaltungen. Empfang auf der aktuellen TG leuchtet, solange dort jemand anderes spricht. Funknetz verbunden leuchtet, solange die Verbindung steht. Suchlauf an leuchtet, solange der Suchlauf eingeschaltet ist.': 'LED through 1 kΩ to 3.3 V, cathode on DTR, RTS or TXD. With no signal the output is HIGH and the LED is off. Steady light pulls the output LOW and the LED lights. Blink switches between LOW and HIGH about twice a second. If the LED is off, the event that arrives first takes effect. If the other event arrives later, it overrides the current state. If both start at the same moment, steady light wins. If one of them ends, the LED shows the event that is still pending. PTT lights while you transmit, including when you press TRANSMIT in the page, and stays on while the transmit key is latched. If steady PTT has 15 seconds or less of the maximum transmit time left, the PTT LED blinks instead of lighting. Immediate switch is the Auto checkbox in the favourites. SSTV active means someone else is transmitting on TG 26599 or 265990. Muted means receive is muted. Buddy afterglow stays on for about 5 seconds after a buddy transmission ends. Scan holding on a TG lights while scan stays on that TG. Own SSTV is transmitting while this page sends a picture. Mute SSTV tones and mute microphone apply only to those two mutes. Receiving on the current TG lights while someone else is talking there. Radio network connected lights while the connection is up. Scan on lights while scan is switched on.',
    'Keine aktive TG in den letzten 10 Sekunden': 'No active TG in the last 10 seconds',
    'Keine aktive Favoriten-TG in den letzten 10 Sekunden': 'No active favourite TG in the last 10 seconds',
    'Kein aktiver Buddy in den letzten 10 Sekunden': 'No active buddy in the last 10 seconds',
    'Kein Buddy mit zwei Sternen in den letzten 10 Sekunden': 'No two-star buddy in the last 10 seconds',
    'Standard-TG ist noch nicht bekannt': 'Default TG is not known yet',
    'Schon auf der Standard-TG %d.': 'Already on the default TG %d.',
    'Keine vorherige TG': 'No previous TG',
    'Empfang stumm': 'Receive muted',
    'Empfang wieder an': 'Receive on again',
    'Mikrofon wieder an': 'Microphone on again',
    'SSTV-Töne wieder an': 'SSTV tones on again',
    'SSTV-Töne nicht verfügbar': 'SSTV tones not available',
    'Lautstärke %d %.': 'Volume %d %.',
    'nicht verbunden – Knopf drücken und den USB-Seriell-Adapter auswählen': 'not connected – press the button and choose the USB serial adapter',
    'verbunden · Taste gedrückt': 'connected · key pressed',
    'verbunden · warte auf ruhige Leitungen': 'connected · waiting for steady lines',
    // Chat
    'Im Chat mit deinem Rufzeichen anmelden': 'Log in to the chat with your callsign',
    'Chat des FM-Funknetzes': 'FM-Funknetz chat',

    // SSTV
    'Empfang': 'Receive',
    'Senden': 'Transmit',
    'Galerie': 'Gallery',
    'Noch keine Bilder.': 'No pictures yet.',
    'Löschen': 'Delete',
    'Bild löschen?': 'Delete picture?',
    'Vorheriges Bild': 'Previous picture',
    'Nächstes Bild': 'Next picture',
    'Warte auf Bild …': 'Waiting for picture …',
    'SSTV-TG': 'SSTV TG',
    'SSTV-Töne stumm': 'Mute SSTV tones',
    'Nur die SSTV-Töne, Sprache auf der SSTV-TG bleibt hörbar. Der Empfang läuft weiter.': 'Only the SSTV tones; speech on the SSTV TG stays audible. Reception continues.',
    'Bild': 'Picture',
    'Bild wählen': 'Choose picture',
    'Kamera': 'Camera',
    'Auslösen': 'Capture',
    'Modus': 'Mode',
    'SSTV-Modus': 'SSTV mode',
    'Rufzeichen ins Bild': 'Callsign in picture',
    'Text unten im Bild': 'Text at the bottom of the picture',
    'Text unten im Bild (optional)': 'Text at the bottom of the picture (optional)',
    'EasyPal-Empfang': 'EasyPal reception',
    'EasyPal-Profil': 'EasyPal profile',
    'Fehlerschutz': 'Error protection',
    'Zieldauer': 'Target duration',
    'fest: 2,5 kHz · Schutz High · langer Interleaver': 'fixed: 2.5 kHz · protection High · long interleaver',
    'ohne RS': 'no RS',
    'Segmente 0/?': 'Segments 0/?',
    'Segmente': 'Segments',
    '· Segmente': '· segments',
    'Segmente)': 'segments)',
    'Signalgüte': 'Signal quality',
    'Schwarzweiß': 'Black & white',
    'Empfang läuft': 'Receiving',
    'Empfangen: EasyPal ·': 'Received: EasyPal ·',
    'EasyPal: Signal verloren, suche …': 'EasyPal: signal lost, searching …',
    '· Signal gefunden': '· signal found',
    'EasyPal-Bild': 'EasyPal picture',
    'SSTV-Bild': 'SSTV picture',
    'EasyPal-Bild nicht lesbar (': 'EasyPal picture not readable (',
    'EasyPal-Bild unvollständig (': 'EasyPal picture incomplete (',
    'EasyPal-Bild zu groß (': 'EasyPal picture too large (',
    'EasyPal-Hybrid wird nicht unterstützt': 'EasyPal hybrid is not supported',
    '· Bild schon empfangen': '· picture already received',
    'EasyPal-Empfang ausgefallen': 'EasyPal reception failed',
    'EasyPal-Empfang neu gestartet': 'EasyPal reception restarted',
    'EasyPal-Kodierung hängt – abgebrochen': 'EasyPal encoding stuck – aborted',
    'EasyPal: Bildgröße wird berechnet …': 'EasyPal: calculating picture size …',
    'Kodiere EasyPal (': 'Encoding EasyPal (',
    'Max. Sendezeit zu kurz für EasyPal': 'Max. transmit time too short for EasyPal',
    'Max. Sendezeit zu kurz für EasyPal (~': 'Max. transmit time too short for EasyPal (~',
    'Max. Sendezeit zu kurz für': 'Max. transmit time too short for',
    '(max. Sendezeit zu kurz)': '(max. transmit time too short)',
    'Zieldauer zu kurz für EasyPal – längere Zieldauer, kleineres Bild oder anderes Profil wählen': 'Target duration too short for EasyPal – choose a longer duration, a smaller picture or another profile',
    'Bildgröße passt nicht zum Modus': 'Picture size does not match the mode',
    'Unbekannter SSTV-Modus:': 'Unknown SSTV mode:',
    'Modus nicht unterstützt:': 'Mode not supported:',
    'Bild konnte nicht gelesen werden': 'Picture could not be read',
    'Bild konnte nicht kodiert werden': 'Picture could not be encoded',
    'Bildformate nicht geladen': 'Picture formats not loaded',
    'Erst die Sprechtaste loslassen': 'Release the transmit button first',
    'Erst ein Bild wählen': 'Choose a picture first',
    'Es sendet bereits ein anderes Gerät': 'Another device is already transmitting',
    'Kamera nicht freigegeben': 'Camera not allowed',
    'Kamera nicht verfügbar': 'Camera not available',
    'Keine Kamera gefunden': 'No camera found',
    'Kein Bild': 'No picture',
    'SSTV nur auf TG': 'SSTV only on TG',
    'SSTV – Betrieb auf': 'SSTV – activity on',
    'Betrieb auf': 'Activity on',
    '📷 Auf TG': '📷 On TG',
    'Gerade spricht': 'Talking now',
    'kommt an – antippen zum Ansehen': 'arriving – tap to view',
    'spricht': 'is talking',
    'verbunden': 'connected',
    'getrennt': 'disconnected',
    'unbekannt': 'unknown',
    'Sende': 'Transmitting',
    'Senden nicht bestätigt': 'Transmission not confirmed',
    'Sendung abgebrochen (Fehler)': 'Transmission aborted (error)',
    'Sendung vom Dienst beendet': 'Transmission ended by the service',
    'TG gewechselt – SSTV nur auf TG': 'TG changed – SSTV only on TG',
    'TG gewechselt – Sendung abgebrochen': 'TG changed – transmission aborted',
    'Unvollständig:': 'Incomplete:',
    'Empfangen:': 'Received:',
    'unvollständig': 'incomplete',
    '· unvollständig': '· incomplete',
    'Verbindung zu langsam – Sendung abgebrochen': 'Connection too slow – transmission aborted',
    'Warte auf Freigabe …': 'Waiting for clearance …',
    'gesendet': 'sent',
    '· gesendet': '· sent',
    'kein Worker': 'no worker',
    'von': 'from',
    '· Einstieg mitten im Bild': '· joined mid-picture',
    '· ab Zeile': '· from line',

    // Einstellungen – Seite
    'FMNetWeb – Einstellungen': 'FMNetWeb – Settings',
    '◀ Zurück zum Funkgerät': '◀ Back to the radio',
    '◀ Zurück': '◀ Back',
    'Zurück zum Funkgerät': 'Back to the radio',
    'Herunterfahren': 'Shut down',
    'Linux-PC': 'Linux PC',
    'Herunterfahren oder neu starten?': 'Shut down or restart?',
    'Neustarten': 'Restart',
    'Linux-PC wird heruntergefahren …': 'Linux PC is shutting down …',
    'Linux-PC startet neu …': 'Linux PC is restarting …',
    'Linux-PC wird heruntergefahren.': 'Linux PC is shutting down.',
    'Linux-PC startet neu.': 'Linux PC is restarting.',
    'Reflektor': 'Reflector',
    'Server 1': 'Server 1',
    'Server 2': 'Server 2',
    'Port': 'Port',
    'Rufzeichen (inkl. Zusatz)': 'Callsign (incl. suffix)',
    'Genau so schreiben, wie es im FM-Funknetz registriert ist (Groß-/Kleinschreibung zählt, z. B. DL1ABC-iOS).': 'Write it exactly as registered with the FM-Funknetz (case matters, e.g. DL1ABC-iOS).',
    'Reflektor-Passwort (AUTH_KEY)': 'Reflector password (AUTH_KEY)',
    'Wird nie angezeigt. Leer lassen, um es nicht zu ändern.': 'Never shown. Leave empty to keep it unchanged.',
    'unverändert': 'unchanged',
    'Pflichtfeld: das Passwort für den Reflektor eintragen.': 'Required: enter the reflector password.',
    'Sprechgruppen': 'Talkgroups',
    'Standard-TG': 'Default TG',
    'Mit Komma trennen. Diese TGs erscheinen im Suchlauf. Höchstens 28 – das FM-Funknetz erlaubt 30 Monitor-TGs, zwei davon belegen die SSTV-TGs.': 'Separate with commas. These TGs are included in the scan. At most 28 – the FM-Funknetz allows 30 monitor TGs, two of them are used for the SSTV TGs.',
    'Favoriten-TGs (Blättern)': 'Favourite TGs (stepping)',
    'Reihenfolge für die Tasten ◀ TG und TG ▶.': 'Order for the ◀ TG and TG ▶ buttons.',
    'Buddys (Rufzeichen)': 'Buddies (callsigns)',
    'Mit Komma trennen. Spricht ein Buddy auf einer anderen TG, erscheint unter SENDEN im Steuerungsabschnitt ein Hinweis zum Wechseln. Ohne Zusatz (DL1ABC) gilt jede Station dieses Rufzeichens, also auch DL1ABC-APP oder DL1ABC-L. Auf der Hauptseite lassen sich Stationen mit ☆ in der Liste unter dem Display übernehmen.': 'Separate with commas. If a buddy talks on another TG, a notice to switch appears below SEND in the control section. Without a suffix (DL1ABC) every station of this callsign counts, i.e. DL1ABC-APP or DL1ABC-L too. On the main page you can add stations with ☆ in the list below the display.',
    'Betrieb': 'Operation',
    'Suchlauf-Haltezeit (s)': 'Scan hold time (s)',
    'Max. Sendezeit (s)': 'Max. transmit time (s)',
    'Empfangspuffer (ms)': 'Receive buffer (ms)',
    'Mehr Puffer = weniger Aussetzer, aber mehr Verzögerung.': 'More buffer = fewer dropouts, but more delay.',
    'Automatischer SSTV-Empfang bei offener Seite': 'Automatic SSTV reception while the page is open',
    'Gilt, solange die Funkseite in einem Browser offen ist. Nach der Wartezeit ohne eigene Sendung wechselt FMNetWeb selbst auf eine SSTV-TG, holt das Bild und kehrt danach zurück. Ausgeschaltet bleibt die Station auf der gewählten TG; der SSTV-Reiter und der Hinweis zum Umschalten bleiben.': 'Applies while the radio page is open in a browser. After the wait time without your own transmission, FMNetWeb switches to an SSTV TG, receives the picture and then returns. When off, the station stays on the selected TG; the SSTV tab and the switch notice remain.',
    'Automatischer SSTV-Empfang bei geschlossener Seite': 'Automatic SSTV reception while the page is closed',
    'Gilt, wenn kein Browser verbunden ist und nur der Linux-PC läuft. Dann holt der Linux-PC das Bild und legt es in die Galerie. Dafür braucht er Node.js, der Installer richtet es ein. Ausgeschaltet bleibt die Station auf der gewählten TG.': 'Applies when no browser is connected and only the Linux PC is running. The Linux PC then receives the picture and stores it in the gallery. This needs Node.js, which the installer sets up. When off, the station stays on the selected TG.',
    'Wartezeit nach Sendung oder TG-Wechsel (s)': 'Wait after transmission or TG change (s)',
    'Vorgabe 120, also 2 Minuten. So lange bleibt FMNetWeb nach der eigenen letzten Sendung oder einem TG-Wechsel von Hand auf der gewählten TG. Danach dürfen automatischer SSTV-Empfang sowie Buddy- und Favoritenwechsel umschalten. 0 schaltet sofort um.': 'Default 120, that is 2 minutes. For this long after your last transmission or a manual TG change FMNetWeb stays on the selected TG. After that, automatic SSTV reception and buddy or favourite switching may change TG. 0 switches immediately.',
    'Wartezeit': 'Wait time',
    'Station (Anzeige im Dashboard)': 'Station (shown on the dashboard)',
    'Breitengrad': 'Latitude',
    'Längengrad': 'Longitude',
    'Locator': 'Locator',
    'Wird aus den Koordinaten berechnet, wenn leer. Ohne Koordinaten gilt die Mitte des Locator-Feldes.': 'Calculated from the coordinates if empty. Without coordinates the centre of the locator square is used.',
    'Position vom Gerät übernehmen': 'Use this device’s position',
    'Ort': 'Location',
    'Sysop': 'Sysop',
    'Vorname': 'First name',
    'Webseite': 'Website',
    'z. B. Erndtebrück': 'e.g. Springfield',
    'APRS': 'APRS',
    'APRS-Positionsmeldung aktivieren': 'Enable APRS position reports',
    'Meldet die Station regelmäßig an APRS-IS (z. B. sichtbar auf aprs.fi).': 'Reports the station regularly to APRS-IS (visible e.g. on aprs.fi).',
    'APRS-Rufzeichen': 'APRS callsign',
    'Leer lassen = Grundrufzeichen mit SSID -10.': 'Leave empty = base callsign with SSID -10.',
    'Intervall (Minuten)': 'Interval (minutes)',
    'Kommentar': 'Comment',
    'Höchstens 43 Zeichen; die aktuelle TG wird angehängt, soweit Platz ist.': 'At most 43 characters; the current TG is appended if there is room.',
    'Symbol': 'Symbol',
    'APRS-Positionsmeldung ist aus.': 'APRS position reports are off.',
    'Weboberfläche': 'Web interface',
    'Web-Port (HTTPS)': 'Web port (HTTPS)',
    'Audio-API': 'Audio API',
    'TCP-Schnittstelle für andere Software einschalten': 'Enable the TCP interface for other software',
    'Andere Programme im Netz können dann die TG abfragen und setzen und Ton empfangen oder senden. Beschreibung: docs/AUDIO-API.md.': 'Other programs on the network can then read and set the TG and receive or transmit audio. See docs/AUDIO-API.md.',
    'API-Port (TCP)': 'API port (TCP)',
    'Vorgabe 4242. Die Änderung gilt ohne Neustart der Weboberfläche.': 'Default 4242. The change applies without restarting the web interface.',
    'API mit dem Web-Passwort schützen': 'Protect the API with the web password',
    'Vorgabe an. Wirkt nur, wenn ein Web-Passwort gesetzt ist. Dann muss die TCP-Verbindung dasselbe Passwort schicken.': 'On by default. Only applies when a web password is set. The TCP connection must then send the same password.',
    'API-Port': 'API port',
    'API-Port und Web-Port müssen verschieden sein.': 'API port and web port must be different.',
    'API-Port und Zertifikats-Port müssen verschieden sein.': 'API port and certificate port must be different.',
    'Nach einer Änderung startet der Dienst neu und die Seite lädt unter dem neuen Port.': 'After a change the service restarts and the page reloads on the new port.',
    'Web-Passwort (optional)': 'Web password (optional)',
    'Leer lassen = unverändert. Ohne Passwort ist die Seite im Netz für alle offen.': 'Leave empty = unchanged. Without a password the page is open to everyone on the network.',
    'Passwort-Schutz entfernen': 'Remove password protection',
    'Kein Passwort gesetzt: Jeder im Netz kann die Seite öffnen. Mindestens 4 Zeichen.': 'No password set: anyone on the network can open the page. At least 4 characters.',
    'Passwort-Schutz ist aktiv. Leer lassen = unverändert.': 'Password protection is active. Leave empty = unchanged.',
    'kein Passwort – Seite offen': 'no password – page open',
    'Experten': 'Experts',
    'Netzwerk': 'Network',
    'IP, Gateway und DNS gelten für den Linux-PC. Eine Änderung kann die Verbindung zu dieser Seite trennen.': 'IP, gateway and DNS apply to the Linux PC. A change can disconnect this page.',
    'Schnittstelle': 'Interface',
    'Adressvergabe': 'Address assignment',
    'Feste Adresse': 'Static address',
    'IP-Adresse': 'IP address',
    'Präfix': 'Prefix',
    'Gateway': 'Gateway',
    'DNS 1': 'DNS 1',
    'DNS 2': 'DNS 2',
    'Netzwerk übernehmen': 'Apply network',
    'WLAN': 'Wi-Fi',
    'Gefundene Netze. Zum Verbinden ein Netz wählen und das Passwort eingeben.': 'Networks found. Choose a network and enter the password to connect.',
    'WLAN suchen': 'Scan for Wi-Fi',
    'WLAN-Name': 'Wi-Fi name',
    'WLAN-Passwort': 'Wi-Fi password',
    'WLAN verbinden': 'Connect Wi-Fi',
    'NetworkManager wurde nicht gefunden.': 'NetworkManager was not found.',
    'Netzwerk gerade nicht lesbar.': 'Network is unavailable right now.',
    'Netzwerk wird übernommen …': 'Applying network …',
    'Netzwerk übernommen.': 'Network applied.',
    'WLAN wird gesucht …': 'Scanning for Wi-Fi …',
    'Kein WLAN gefunden.': 'No Wi-Fi network found.',
    'WLAN wird verbunden …': 'Connecting Wi-Fi …',
    'WLAN verbunden.': 'Wi-Fi connected.',
    'WLAN verbunden mit ': 'Wi-Fi connected to ',
    'WLAN nicht verbunden': 'Wi-Fi not connected',
    'Internet über WLAN': 'Internet via Wi-Fi',
    'Internet über LAN': 'Internet via LAN',
    '  verbunden': '  connected',
    'Netzwerk übernommen. Bei neuer Adresse die Seite unter der neuen IP öffnen.': 'Network applied. If the address changed, open the page at the new IP.',
    'SSTV-Galerie': 'SSTV gallery',
    'Löscht Bilder auf dem Linux-PC, die vor dem gewählten Datum empfangen oder gesendet wurden. Bilder von diesem Tag bleiben.': 'Deletes pictures on the Linux PC that were received or sent before the chosen date. Pictures from that day stay.',
    'Älter als': 'Older than',
    'Ältere Bilder löschen': 'Delete older pictures',
    'Bitte ein Datum wählen.': 'Please choose a date.',
    'Bilder werden geprüft …': 'Checking pictures …',
    'Keine Bilder vor diesem Datum.': 'No pictures before this date.',
    'Bilder werden gelöscht …': 'Deleting pictures …',
    '1 Bild gelöscht.': '1 picture deleted.',
    'Löschen fehlgeschlagen.': 'Delete failed.',
    '1 Bild vor dem %s löschen?': 'Delete 1 picture from before %s?',
    '%d Bilder vor dem %s löschen?': 'Delete %d pictures from before %s?',
    '%d Bilder gelöscht.': '%d pictures deleted.',
    'Zertifikats-Port (HTTP)': 'Certificate port (HTTP)',
    'APRS-Server (host:port)': 'APRS server (host:port)',
    'MQTT-Server (host:port)': 'MQTT server (host:port)',
    'Offizielles MQTT des FM-Funknetzes für „Jetzt aktiv“, „Zuletzt gehört“ und das Auge. Vorgabe: mqtt.fm-funknetz.de:1883': 'Official MQTT of the FM-Funknetz for “Active now”, “Last heard” and the eye. Default: mqtt.fm-funknetz.de:1883',
    'Dashboard': 'Dashboard',
    'Liefert nur die TG-Namen (einmal täglich). Vorgabe: https://dashboard.fm-funknetz.de': 'Provides only the TG names (once a day). Default: https://dashboard.fm-funknetz.de',
    'Verbindung testen': 'Test connection',
    'Echotest (TG 9990)': 'Echo test (TG 9990)',
    'Gedrückt halten zum Senden auf TG 9990': 'Hold to transmit on TG 9990',
    'Echotest: TG 9990 wird vorbereitet …': 'Echo test: preparing TG 9990 …',
    'TG 9990 wird eingestellt …': 'Selecting TG 9990 …',
    'Sprechen, danach loslassen. Das Echo kommt hier.': 'Speak, then release. The echo plays here.',
    'Echo …': 'Echo …',
    'Echotest nicht möglich: Verbindung zum Funkgerät fehlt.': 'Echo test not possible: no connection to the radio.',
    'Echotest nicht möglich: nicht verbunden.': 'Echo test not possible: not connected.',
    'Echotest nicht möglich: TG 9990 nicht erreicht.': 'Echo test not possible: TG 9990 was not reached.',
    'Echotest abgebrochen: TG ist nicht 9990.': 'Echo test cancelled: TG is not 9990.',
    'Echotest abgebrochen: Verbindung getrennt.': 'Echo test cancelled: connection lost.',
    'Mikrofon nicht verfügbar.': 'Microphone unavailable.',
    'Über FMNetWeb': 'About FMNetWeb',
    'Version': 'Version',
    'Autoren': 'Authors',
    'Jörg, DK8DE (Farb-Skins, Favoriten, eigene TG-Namen)': 'Jörg, DK8DE (colour skins, favourites, custom TG names)',
    'Lizenz': 'Licence',
    'Lizenztext': 'Licence text',
    'Download': 'Download',
    'Installieren': 'Install',
    'Update installieren': 'Install update',
    'Das ist neu': 'What is new',
    'Was ist neu?': 'What is new?',
    'Nach Update suchen': 'Check for update',
    'Update: Status wird abgefragt …': 'Update: querying status …',
    'Geprüft wird beim Start und täglich; installiert wird nur auf Knopfdruck.': 'Checked at start-up and daily; installed only when you press the button.',
    'Rufzeichen bei der Update-Prüfung mitsenden': 'Send callsign with the update check',
    'Bei der Update-Prüfung übermittelt FMNetWeb an df6ax.de die Softwareversion, eine anonyme Geräte-ID und – sofern nicht abgeschaltet – das Rufzeichen. Das dient nur der Übersicht, wie viele Installationen welche Version nutzen.': 'During the update check FMNetWeb sends the software version, an anonymous device ID and – unless switched off – the callsign to df6ax.de. This is only used to see how many installations use which version.',
    'Amateurfunk-Hinweis:': 'Amateur radio note:',
    'Senden über das FM-Funknetz ist nur mit gültiger Amateurfunk-Zulassung und eigenem Zugang erlaubt.': 'Transmitting via the FM-Funknetz is only permitted with a valid amateur radio licence and your own access.',
    'FMNetWeb ist freie Software. Sie darf frei kopiert, weitergegeben und verändert werden – nach den Bedingungen der GNU General Public License Version 2 oder (nach Wahl) einer späteren Version. Wer eine veränderte Fassung weitergibt, muss sie ebenfalls unter dieser Lizenz und mit Quelltext weitergeben. Die Software wird ohne jede Gewährleistung bereitgestellt.': 'FMNetWeb is free software. It may be freely copied, distributed and modified under the terms of the GNU General Public License version 2 or (at your option) any later version. Anyone distributing a modified version must also do so under this licence and with source code. The software is provided without any warranty.',
    'Copyright (C) 2026 Frank, DF6AX (https://df6ax.de). Die Verbindung zum FM-Funknetz hält SvxLink (GPL).': 'Copyright (C) 2026 Frank, DF6AX (https://df6ax.de). The connection to the FM-Funknetz is maintained by SvxLink (GPL).',
    'z. B. DL1ABC-W': 'e.g. DL1ABC-W',
    'z. B. DL1ABC-10': 'e.g. DL1ABC-10',
    'z. B. JO41ca': 'e.g. JO41ca',
    'z. B. 51.0061': 'e.g. 51.0061',
    'z. B. 8.2106': 'e.g. 8.2106',
    'z. B. dl1abc.de': 'e.g. dl1abc.de',

    // Einstellungen – Meldungen (settings.js)
    'Bitte die markierten Felder prüfen.': 'Please check the highlighted fields.',
    'Einstellungen konnten nicht geladen werden:': 'Settings could not be loaded:',
    'Gespeichert.': 'Saved.',
    'Gespeichert – Stationsinfos übertragen': 'Saved – station info sent',
    'Gespeichert. Die Verbindung wird mit den neuen Werten aufgebaut.': 'Saved. The connection is being set up with the new values.',
    'Gespeichert. Der Dienst startet neu – weiter in 3 s …': 'Saved. The service is restarting – continuing in 3 s …',
    'Gespeichert: Das Rufzeichen wird bei der Update-Prüfung mitgesendet.': 'Saved: the callsign is sent with the update check.',
    'Gespeichert: Das Rufzeichen wird nicht mehr mitgesendet.': 'Saved: the callsign is no longer sent.',
    'Speichern fehlgeschlagen': 'Saving failed',
    'Speichern fehlgeschlagen:': 'Saving failed:',
    'Speichern fehlgeschlagen (HTTP': 'Saving failed (HTTP',
    'Keine Verbindung:': 'No connection:',
    'Teste Verbindung …': 'Testing connection …',
    'Verbindung erfolgreich:': 'Connection successful:',
    'Test fehlgeschlagen:': 'Test failed:',
    'Keine Daten': 'No data',
    'keine Antwort': 'no answer',
    'Nicht angemeldet': 'Not logged in',
    'Letzte Meldung:': 'Last message:',
    'Standort wird ermittelt …': 'Determining location …',
    'Standort konnte nicht ermittelt werden': 'Location could not be determined',
    'Standort nur über eine sichere Verbindung (HTTPS) verfügbar.': 'Location is only available over a secure connection (HTTPS).',
    'Der Standort ist nicht verfügbar.': 'The location is not available.',
    'Zeitüberschreitung bei der Standortbestimmung.': 'Timeout while determining the location.',
    'Zugriff auf den Standort wurde verweigert. Bitte in den Browser-Einstellungen erlauben.': 'Access to the location was denied. Please allow it in the browser settings.',
    'Update: aktuell': 'Update: up to date',
    'Update: noch nicht geprüft': 'Update: not checked yet',
    'installiert:': 'installed:',
    'Update: wird geprüft …': 'Update: checking …',
    'Update: wird installiert …': 'Update: installing …',
    'Update: installiert – Seite lädt neu': 'Update: installed – page reloads',
    'Update: Status nicht abrufbar': 'Update: status unavailable',
    'Update: Keine Rückmeldung vom Update-Dienst – bitte später erneut „Nach Update suchen“': 'Update: no response from the update service – please “Check for update” again later',
    'Update verfügbar:': 'Update available:',
    'Update – Fehler:': 'Update – error:',
    '/ Fehler:': '/ error:',
    'Update auf': 'Update to',
    'die neue Version': 'the new version',
    'installieren? Der Dienst startet dabei neu, laufende Verbindungen werden kurz getrennt.': 'install? The service restarts, connections are briefly interrupted.',
    '(Details: /var/log/fmnetweb-update.log).': '(details: /var/log/fmnetweb-update.log).',
    'noch keine': 'none yet',
    'noch nicht gesetzt': 'not set yet',
    'wird geprüft/installiert': 'checking/installing',

    // Anmeldung
    'FMNetWeb – Anmeldung': 'FMNetWeb – Login',
    'FM-Funknetz im Browser. Bitte mit dem Passwort der Weboberfläche anmelden.': 'FM-Funknetz in the browser. Please log in with the web interface password.',
    'Passwort': 'Password',
    'Anmelden': 'Log in',
    'Falsches Passwort': 'Wrong password',

    // Meldungen vom Dienst (Python, mit Platzhaltern)
    'Getrennt': 'Disconnected',
    'Starte SvxLink …': 'Starting SvxLink …',
    'Anmeldung bei %s …': 'Logging in to %s …',
    'Verbunden mit %s': 'Connected to %s',
    'Verbindung zu %s getrennt (%s)': 'Connection to %s lost (%s)',
    'Verbindung zu %s getrennt': 'Connection to %s lost',
    'Anmeldung abgelehnt: %s': 'Login rejected: %s',
    'Rufzeichen ist bereits angemeldet – eigenes Rufzeichen mit Zusatz (z. B. -App) verwenden.': 'Callsign is already logged in – use your own callsign with a suffix (e.g. -App).',
    'Rufzeichen, Auth-Key und Server in den Einstellungen eintragen': 'Enter callsign, auth key and server in the settings',
    'Server bietet kein Opus an': 'Server does not offer Opus',
    'SvxLink ist nicht installiert – bitte install.sh erneut ausführen': 'SvxLink is not installed – please run install.sh again',
    'SvxLink startet nicht: %s': 'SvxLink does not start: %s',
    'SvxLink beendet (Code %s) – starte neu': 'SvxLink exited (code %s) – restarting',
    'SvxLink-Konfiguration nicht schreibbar: %s': 'SvxLink configuration not writable: %s',
    'Tonverbindung zu SvxLink nicht möglich (UDP %d): %s': 'Audio connection to SvxLink not possible (UDP %d): %s',
    'Verbindung ist ausgeschaltet': 'Connection is switched off',
    'Achtung: Auf TG %s spricht gerade %s': 'Attention: %s is talking on TG %s',
    '%s spricht auf TG %d – gewechselt': '%s is talking on TG %d – switched',
    '%s spricht auf TG %d, antippen zum Wechseln': '%s is talking on TG %d, tap to switch',
    'Name eintragen': 'Enter name',
    'Name ändern': 'Change name',
    'Name für %s': 'Name for %s',
    'Name eintragen für %s': 'Enter name for %s',
    'Name ändern für %s': 'Change name for %s',
    'Der Buddy-Name darf höchstens %d Zeichen lang sein.': 'The buddy name may be at most %d characters.',
    'Der Buddy-Name enthält ungültige Zeichen.': 'The buddy name contains invalid characters.',
    'Rufzeichen ist kein Buddy': 'Callsign is not a buddy',
    'Auf TG %d spricht %s – gewechselt': '%s is talking on TG %d – switched',
    'Sendung beendet: %s': 'Transmission ended: %s',
    '📷 %s von %s kommt an – antippen zum Ansehen': '📷 %s from %s arriving – tap to view',
    'Kodiere EasyPal (%s) …': 'Encoding EasyPal (%s) …',
    'Empfang %s · %s · %d %': 'Receiving %s · %s · %d %',
    'max. Sendezeit erreicht': 'max. transmit time reached',
    'noch %s Sendezeit': '%s of transmit time left',
    'kein Ton (1 s)': 'no audio (1 s)',
    'Verbindung getrennt': 'connection lost',
    'TG gewechselt': 'TG changed',
    'Dienst beendet': 'service stopped',
    'Senden nicht möglich: nicht verbunden': 'Cannot transmit: not connected',
    'Senden nicht möglich: libopus fehlt': 'Cannot transmit: libopus missing',
    'Senden nicht möglich: keine Talkgroup gewählt': 'Cannot transmit: no talkgroup selected',
    'Senden nicht möglich: Sprechtaste noch gedrückt': 'Cannot transmit: transmit button still pressed',
    'Senden nicht möglich: auf TG %d spricht gerade %s': 'Cannot transmit: %s is talking on TG %d',
    'SSTV nur auf TG 26599 oder 265990': 'SSTV only on TG 26599 or 265990',
    'Ungültige Talkgroup': 'Invalid talkgroup',
    'Ungültige Richtung': 'Invalid direction',
    'Ungültige Nachricht': 'Invalid message',
    'Ungültige Anfrage': 'Invalid request',
    'Unbekannter Befehl': 'Unknown command',
    'Höchstens %d Buddys.': 'At most %d buddies.',
    'Prüfung angefordert': 'Check requested',
    'Kein Update verfügbar – bitte zuerst nach einem Update suchen.': 'No update available – please check for an update first.',
    'Lizenztext nicht gefunden (LICENSE fehlt).': 'Licence text not found (LICENSE missing).',
    'Speichern fehlgeschlagen: %s': 'Saving failed: %s',
    'APRS-Server hat die Verbindung getrennt': 'APRS server closed the connection',
    'Anmeldung nicht bestätigt (Passcode?)': 'Login not confirmed (passcode?)',
    'Keine Position eingestellt – keine Meldung.': 'No position set – no report.',
    'Ungültiges APRS-Rufzeichen in der Konfiguration – keine Meldung.': 'Invalid APRS callsign in the configuration – no report.',
    'Ungültiges APRS-Symbol in der Konfiguration – keine Meldung.': 'Invalid APRS symbol in the configuration – no report.',
    'Zeitüberschreitung bei %s': 'Timeout at %s',

    // Prüfung der Einstellungen (config.py)
    '%s muss eine Zahl sein.': '%s must be a number.',
    '%s muss eine ganze Zahl sein.': '%s must be a whole number.',
    '%s muss zwischen %d und %d liegen.': '%s must be between %d and %d.',
    '%s muss eine Liste von Talkgroups sein.': '%s must be a list of talkgroups.',
    '%s darf nicht leer sein.': '%s must not be empty.',
    '%s darf höchstens %d Zeichen lang sein.': '%s may be at most %d characters long.',
    '%s muss eine Zahl zwischen %d und %d sein (z. B. %s).': '%s must be a number between %d and %d (e.g. %s).',
    '%s im Format host:port angeben, z. B. %s.': 'Enter %s as host:port, e.g. %s.',
    '%s: Adresse mit http:// oder https:// angeben.': '%s: enter an address starting with http:// or https://.',
    'Höchstens %d überwachte Talkgroups (Vorgabe des FM-Funknetzes: %d, davon %d für SSTV).': 'At most %d monitored talkgroups (FM-Funknetz rule: %d, %d of them for SSTV).',
    'Server muss eine Liste sein.': 'Server must be a list.',
    'Mindestens ein Server ist erforderlich.': 'At least one server is required.',
    'Ungültiger Locator': 'Invalid locator',
    'Ungültiger Locator (4 oder 6 Stellen, z. B. JO62 oder JO62qm).': 'Invalid locator (4 or 6 characters, e.g. JO62 or JO62qm).',
    'Ungültiges APRS-Rufzeichen (z. B. DL1ABC-10, SSID 0–15).': 'Invalid APRS callsign (e.g. DL1ABC-10, SSID 0–15).',
    'Ungültiges Rufzeichen (z. B. DL1ABC oder DL1ABC-R).': 'Invalid callsign (e.g. DL1ABC or DL1ABC-R).',
    'Ungültiges Rufzeichen in Buddys: %s': 'Invalid callsign in buddies: %s',
    'Buddys müssen eine Liste von Rufzeichen sein.': 'Buddies must be a list of callsigns.',
    'Breitengrad fehlt (Breiten- und Längengrad gehören zusammen).': 'Latitude missing (latitude and longitude belong together).',
    'Längengrad fehlt (Breiten- und Längengrad gehören zusammen).': 'Longitude missing (latitude and longitude belong together).',
    'Für APRS wird eine Position benötigt': 'APRS needs a position',
    'APRS-Rufzeichen – bitte angeben (z. B. DL1ABC-10).': 'APRS callsign – please enter one (e.g. DL1ABC-10).',
    'TG %d speichern': 'Save TG %d',
    'TG %d ist schon gespeichert': 'TG %d is already saved',
    'TG %d ist schon in den Favoriten.': 'TG %d is already a favourite.',
    'TG %d ist jetzt ein Favorit.': 'TG %d is now a favourite.',
    'TG %d ist jetzt eine Monitor-TG.': 'TG %d is now a monitor TG.',
    'TG %d wurde aus den Monitor-TGs entfernt.': 'TG %d was removed from the monitor TGs.',
    'TG %d aus Favoriten entfernt.': 'TG %d removed from favourites.',
    'TG %d aus Favoriten und Monitor entfernt.': 'TG %d removed from favourites and monitor.',
    'Name für TG %d': 'Name for TG %d',
    'Name für TG %d gespeichert.': 'Name for TG %d saved.',
    'Eigener Name für TG %d entfernt.': 'Custom name for TG %d removed.',
    'Namen für TG %d eintragen': 'Enter a name for TG %d',
    'Monitor-TG für TG %d': 'Monitor TG for TG %d',
    '%d Sprechgruppen · %d aktiv': '%d talkgroups · %d active',
    'Das Web-Passwort muss mindestens %d Zeichen lang sein.': 'The web password must be at least %d characters long.',
    'Das Web-Passwort darf höchstens %d Zeichen lang sein.': 'The web password may be at most %d characters long.',
    'Web-Port und Zertifikats-Port müssen verschieden sein.': 'Web port and certificate port must be different.',
    'Überwachte Talkgroups': 'Monitored talkgroups',
    'Standard-Talkgroup': 'Default talkgroup',
    'Talkgroup in': 'Talkgroup in',
    'Favoriten': 'Favourites',
    'Scan-Haltezeit': 'Scan hold time',
    'Maximale Sendedauer': 'Maximum transmit time',
    'Empfangspuffer': 'Receive buffer',
    'Web-Port': 'Web port',
    'Zertifikats-Port': 'Certificate port',
    'Auth-Key': 'Auth key',
    'APRS-Intervall (Minuten)': 'APRS interval (minutes)',
    'APRS-Kommentar': 'APRS comment',
    'Rufzeichen': 'Callsign',
    'Chat': 'Chat',
  };

  // --- Übersetzer ------------------------------------------------------
  const EXACT = new Map();
  const PATTERNS = [];
  const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  Object.keys(D).forEach((de) => {
    if (/%[sdr]|\{\}/.test(de)) {
      // Platzhalter → Gruppen; die englische Fassung bekommt sie in derselben Reihenfolge
      const parts = de.split(/(%[sdr]|\{\})/);
      let rx = '^';
      parts.forEach((p) => { rx += /^(%[sdr]|\{\})$/.test(p) ? (p === '%d' ? '(\\d+)' : '(.+?)') : esc(p); });
      PATTERNS.push([new RegExp(rx + '$'), D[de], de]);
    } else {
      EXACT.set(de, D[de]);
    }
  });
  // Muster mit vertauschter Reihenfolge der Werte
  const SWAP = {
    'Achtung: Auf TG %s spricht gerade %s': [2, 1],
    'Senden nicht möglich: auf TG %d spricht gerade %s': [2, 1],
    'Auf TG %d spricht %s – gewechselt': [2, 1],
  };
  // Teilstücke für zusammengesetzte Texte: nur längere, eindeutige Stücke
  const frags = [...EXACT.keys()].filter((k) => k.length >= 5 && /[A-Za-zÄÖÜäöüß]/.test(k))
    .sort((a, b) => b.length - a.length);
  const FRAG_RE = frags.length
    ? new RegExp('(^|[^\\p{L}\\p{N}])(' + frags.map(esc).join('|') + ')(?=[^\\p{L}\\p{N}]|$)', 'gu') : null;

  function fill(en, groups, order) {
    let i = 0;
    return en.replace(/%[sdr]|\{\}/g, () => {
      const idx = order ? order[i] - 1 : i;
      i += 1;
      return translateCore(groups[idx] === undefined ? '' : groups[idx]);
    });
  }

  function translateCore(t) {
    if (!t) return t;
    const ex = EXACT.get(t);
    if (ex !== undefined) return ex;
    for (const [rx, en, de] of PATTERNS) {
      const m = t.match(rx);
      if (m) return fill(en, m.slice(1), SWAP[de]);
    }
    // Zusammengesetzt: „Teil. Teil.“ oder bekannte Stücke ersetzen
    if (FRAG_RE) {
      FRAG_RE.lastIndex = 0;
      return t.replace(FRAG_RE, (all, pre, frag) => pre + EXACT.get(frag));
    }
    return t;
  }

  function tr(s) {
    if (LANG === 'de' || typeof s !== 'string') return s;
    const t = s.trim();
    if (!t || !/[A-Za-zÄÖÜäöüß]/.test(t)) return s;
    const out = translateCore(t);
    return out === t ? s : s.replace(t, out);
  }
  window.FMNW_T = tr;
  if (LANG !== 'de') {
    // Browser-Dialoge (prompt/confirm/alert) laufen nicht über die Seite
    ['alert', 'confirm', 'prompt'].forEach((fn) => {
      const orig = window[fn];
      if (typeof orig === 'function') {
        window[fn] = function (msg) {
          const args = Array.prototype.slice.call(arguments);
          if (typeof msg === 'string') args[0] = tr(msg);
          return orig.apply(window, args);
        };
      }
    });
  }

  // --- Seite übersetzen (auch spätere Änderungen) ------------------------
  const ATTRS = ['placeholder', 'title', 'aria-label', 'alt', 'label'];
  const SKIP = new Set(['SCRIPT', 'STYLE', 'TEXTAREA', 'CODE', 'PRE']);
  const done = new WeakMap();   // Textknoten → zuletzt gesetzter Text

  function skipNode(el) {
    for (let e = el; e && e.nodeType === 1; e = e.parentElement) {
      if (SKIP.has(e.tagName) || e.getAttribute('translate') === 'no') return true;
    }
    return false;
  }

  function doText(n) {
    const v = n.nodeValue;
    if (!v || done.get(n) === v || skipNode(n.parentElement)) return;
    const t = tr(v);
    done.set(n, t);
    if (t !== v) n.nodeValue = t;
  }

  function doEl(el) {
    if (skipNode(el)) return;
    ATTRS.forEach((a) => {
      const v = el.getAttribute(a);
      if (v) {
        const t = tr(v);
        if (t !== v) el.setAttribute(a, t);
      }
    });
    if (el.tagName === 'INPUT' && /^(button|submit|reset)$/i.test(el.type) && el.value) {
      const t = tr(el.value);
      if (t !== el.value) el.value = t;
    }
  }

  function walk(root) {
    if (root.nodeType === 3) { doText(root); return; }
    if (root.nodeType !== 1 && root.nodeType !== 9) return;
    if (root.nodeType === 1) doEl(root);
    const it = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
    let n = it.nextNode();
    while (n) {
      if (n.nodeType === 3) doText(n); else doEl(n);
      n = it.nextNode();
    }
  }

  // --- Sprache in den Einstellungen ---------------------------------------
  const LANGS = [['de', 'German'], ['en', 'English']];

  function flagSvg(lang, uid) {
    if (lang === 'de') {
      return '<svg viewBox="0 0 5 3" preserveAspectRatio="none" aria-hidden="true"><path fill="#000" d="M0 0h5v1H0z"/><path fill="#d00" d="M0 1h5v1H0z"/><path fill="#ffce00" d="M0 2h5v1H0z"/></svg>';
    }
    const id = 'fmnw-gb-' + uid;
    return '<svg viewBox="0 0 60 30" preserveAspectRatio="none" aria-hidden="true"><clipPath id="' + id + '"><path d="M0 0v30h60V0z"/></clipPath><g clip-path="url(#' + id + ')"><path d="M0 0v30h60V0z" fill="#012169"/><path d="M0 0l60 30m0-30L0 30" stroke="#fff" stroke-width="6"/><path d="M0 0l60 30m0-30L0 30" stroke="#C8102E" stroke-width="4"/><path d="M30 0v30M0 15h60" stroke="#fff" stroke-width="10"/><path d="M30 0v30M0 15h60" stroke="#C8102E" stroke-width="6"/></g></svg>';
  }

  function langName(lang) {
    return lang === 'en' ? 'English' : 'German';
  }

  function setLang(l) {
    const help = document.getElementById('lang_help');
    saveLang(l).then(() => {
      try { localStorage.setItem(LS, l); } catch (e) { /* egal */ }
      location.reload();
    }).catch(() => {
      if (help) {
        help.textContent = LANG === 'en'
          ? 'The language could not be saved.'
          : 'Die Sprache konnte nicht gespeichert werden.';
      }
    });
  }

  function rememberLang() {
    if (storedLang()) return;
    const local = localLang();
    if (!local) return;
    saveLang(local).catch(() => {});
  }

  function langPick() {
    const box = document.getElementById('lang-pick');
    if (!box) return;
    box.setAttribute('translate', 'no');
    box.innerHTML = '';
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.id = 'lang_btn';
    btn.className = 'lang-pick-btn';
    btn.setAttribute('aria-haspopup', 'listbox');
    btn.setAttribute('aria-expanded', 'false');
    btn.setAttribute('aria-label', langName(LANG));
    const flag = document.createElement('span');
    flag.className = 'lang-pick-flag';
    flag.innerHTML = flagSvg(LANG, 'btn');
    const name = document.createElement('span');
    name.className = 'lang-pick-name';
    name.textContent = langName(LANG);
    btn.append(flag, name);
    const menu = document.createElement('div');
    menu.className = 'lang-pick-menu';
    menu.setAttribute('role', 'listbox');
    menu.hidden = true;
    LANGS.forEach(([l, label], i) => {
      const opt = document.createElement('button');
      opt.type = 'button';
      opt.className = 'lang-pick-opt';
      opt.setAttribute('role', 'option');
      opt.setAttribute('aria-selected', l === LANG ? 'true' : 'false');
      opt.lang = l;
      const optFlag = document.createElement('span');
      optFlag.className = 'lang-pick-flag';
      optFlag.innerHTML = flagSvg(l, 'opt' + i);
      const optName = document.createElement('span');
      optName.textContent = label;
      opt.append(optFlag, optName);
      opt.addEventListener('click', () => { if (l !== LANG) setLang(l); else close(); });
      menu.appendChild(opt);
    });
    function close() {
      menu.hidden = true;
      btn.setAttribute('aria-expanded', 'false');
    }
    function open() {
      menu.hidden = false;
      btn.setAttribute('aria-expanded', 'true');
    }
    btn.addEventListener('click', (ev) => {
      ev.preventDefault();
      if (menu.hidden) open(); else close();
    });
    document.addEventListener('click', (ev) => {
      if (!box.contains(ev.target)) close();
    });
    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape') close();
    });
    box.append(btn, menu);
  }

  function start() {
    rememberLang();
    langPick();
    if (LANG === 'de') return;
    document.title = tr(document.title);
    walk(document.body);
    new MutationObserver((list) => {
      for (const m of list) {
        if (m.type === 'characterData') doText(m.target);
        else if (m.type === 'attributes') doEl(m.target);
        else m.addedNodes.forEach(walk);
      }
    }).observe(document.body, { subtree: true, childList: true, characterData: true,
      attributes: true, attributeFilter: ATTRS });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();

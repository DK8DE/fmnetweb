# FMNetWeb – Anleitung

Version 2.4.0 · Frank, DF6AX (Lamspringe) · Jörg, DK8DE  
Webseite: https://df6ax.de · Projekt-Download: https://df6ax.de/fmnetweb/  
Copyright (C) 2026 Frank, DF6AX (https://df6ax.de) · Lizenz: GPL-2.0-or-later

## 1. Was ist FMNetWeb?

FMNetWeb ist ein kleiner Dienst für einen Linux-PC (auch Raspberry Pi) oder ein NAS, der über SvxLink am FM-Funknetz angemeldet ist. Über eine Weboberfläche im Browser kannst du dann am Handy oder PC mithören, die Sprechgruppe (TG) wählen und selbst senden. Es ist keine App und kein Hotspot nötig: Mikrofon und Lautsprecher deines Geräts werden direkt im Browser benutzt.

Die Weboberfläche läuft in deinem eigenen Netz (WLAN/LAN).

**Eine Installation, mehrere Geräte:** Du installierst FMNetWeb nur einmal. Danach öffnen Handy, Tablet und PC in deinem Netz dieselbe Adresse und können gleichzeitig verbunden sein. Alle Geräte teilen sich eine Station mit einem Rufzeichen; Sprechgruppe, Favoriten und Suchlauf gelten gemeinsam. Senden kann immer nur ein Gerät, die anderen zeigen so lange „SENDET · anderes Gerät“. Die Station bleibt auch angemeldet, wenn kein Browser offen ist.

![Zwei Geräte an derselben Station: links sendet das Handy, rechts zeigt der PC zur selben Zeit „SENDET · anderes Gerät“](docs/img/fmnetweb-mehrere-geraete.png)  
*Zwei Geräte, eine Station: Das Handy sendet, der PC zeigt es im selben Moment an (Beispieldaten).*

**So arbeitet FMNetWeb:** Die Verbindung zum FM-Funknetz hält SvxLink (Version 24.02). Für den Ton vom Browser sind die festen Filter bei 300 Hz und um 5 kHz entfernt; Hochpass und Tiefpass stellt der Browser ein. FMNetWeb startet SvxLink selbst und ist die Bedienoberfläche dazu. Im Netz erscheint deine Station deshalb ehrlich als „SvxLink“; FMNetWeb nennt sich in den Stationsinfos nur zusätzlich als Oberfläche. Gesendet wird mit SENDEN, nicht per VOX. Oben rechts auf SENDEN schaltest du zwischen Tasten und Rasten um. Während du sendest, steht die restliche Sendezeit im Knopf unter SENDEN. „Jetzt aktiv“, „Zuletzt gehört“ und das Auge kommen vom offiziellen MQTT des FM-Funknetzes.

## 2. Voraussetzungen

- Ein Linux-PC mit Debian oder Ubuntu, auch Raspberry Pi 3, 4 oder 5, oder ein NAS (mit Internetzugang und systemd). Auf der SD-Karte oder Festplatte sollten etwa 2 GB frei sein (SvxLink wird bei der Installation gebaut).
- **NAS:** Direkt geht es nur auf einem NAS mit Debian als Unterbau, zum Beispiel OpenMediaVault. Auf Geräten mit eigenem Herstellersystem, etwa von Synology oder QNAP, richtest du eine virtuelle Maschine mit Debian ein, sofern das Modell das unterstützt. Ist Port 443 schon durch die NAS-Oberfläche belegt, siehe „Port belegt“ in Kapitel 8.
- Zugang zum FM-Funknetz: Das Reflektor-Passwort (AUTH_KEY) bekommst du über ein Ticket unter ticket.fm-funknetz.de.
- Ein eigenes Rufzeichen mit Zusatz, zum Beispiel DL1ABC-App. Dieses Rufzeichen darf nicht gleichzeitig von einem Hotspot oder einem anderen Gerät benutzt werden, sonst wird die Anmeldung abgelehnt.
- **Rufzeichen genau so eingeben, wie es beim FM-Funknetz registriert ist – inklusive Zusatz und Groß-/Kleinschreibung (z. B. DF6AX-iOS ist nicht dasselbe wie DF6AX-IOS).**
- Ein Handy, Tablet oder PC mit aktuellem Browser (Chrome, Edge, Firefox, Safari) im selben Netz.

## 3. Raspberry Pi OS in Kurzform

1. Den Raspberry Pi Imager vom Hersteller herunterladen und starten.
2. Als Betriebssystem "Raspberry Pi OS Lite (64 Bit)" wählen, als Speicher die SD-Karte.
3. In den Einstellungen (Zahnrad) Rechnername, Benutzer und Passwort, dein WLAN und "SSH aktivieren" einstellen.
4. SD-Karte beschreiben, in den Raspberry Pi stecken und starten. Nach etwa zwei Minuten per SSH anmelden, zum Beispiel `ssh pi@raspberrypi.local`.

Auf einem normalen Linux-PC mit Debian oder Ubuntu per SSH anmelden und mit Abschnitt 4 weitermachen.

## 4. Installation

Auf dem Linux-PC (per SSH) zwei Befehle ausführen:

```
wget https://df6ax.de/fmnetweb/install.sh
sudo bash install.sh
```

Der Installer fragt nur zwei Dinge:

- "Rufzeichen mit Zusatz, genau wie beim FM-Funknetz registriert – Groß-/Kleinschreibung beachten (z. B. DL1ABC-App):"
- "Reflektor-Passwort (Auth-Key) für das FM-Funknetz:" (die Eingabe bleibt unsichtbar)

**Rufzeichen genau so eingeben, wie es beim FM-Funknetz registriert ist – inklusive Zusatz und Groß-/Kleinschreibung (z. B. DF6AX-iOS ist nicht dasselbe wie DF6AX-IOS).**

Danach installiert er alle nötigen Pakete, baut SvxLink 24.02 aus dem Quellcode (github.com/sm0svx/svxlink) und entfernt dabei die festen Sprachfilter, richtet den Dienst ein und startet ihn. Auch Node.js kommt dabei mit auf das Gerät; FMNetWeb braucht es nur für SSTV-Bilder bei geschlossenem Browser, du musst nichts einstellen. SvxLink wird gebaut, weil die Paketquellen oft nur eine zu alte Version ohne Talkgroups enthalten. Die erste Installation dauert deshalb auf einem Linux-PC oder einem Raspberry Pi 3, 4 oder 5 etwa 20 bis 40 Minuten. Auf einem kleinen Pi mit wenig Arbeitsspeicher kann der Bau mehrere Stunden dauern. Das Protokoll steht in `/var/log/fmnetweb-svxlink-build.log`. Am Ende zeigt er die Adresse an, unter der du die Oberfläche öffnest. Ein Web-Passwort wird nicht abgefragt: Die Oberfläche öffnet ohne Anmeldung. Ohne Web-Passwort kann jeder in deinem Heimnetz, der die Seite öffnen kann, unter deinem Rufzeichen senden und die Einstellungen ändern. Nutzen auch andere Personen dein Netz (z. B. ein nicht getrenntes Gäste-WLAN), setze in den Einstellungen ein Passwort.

## 5. Erster Aufruf

Öffne die vom Installer genannte Adresse, zum Beispiel `https://linux-pc.local` oder `https://192.168.1.50`. Wenn der Dienst nicht auf dem Standard-Port 443 läuft, steht der Port dabei (zum Beispiel `https://linux-pc.local:8443`).

Die Verbindung ist verschlüsselt, das Zertifikat hat sich der Linux-PC aber selbst ausgestellt. Das ist nötig, weil Browser das Mikrofon nur bei verschlüsselten Seiten freigeben. Beim ersten Aufruf kommt deshalb eine Zertifikatswarnung.

**Chrome, Edge, Firefox, Android:** Warnung bestätigen ("Erweitert" und dann "Weiter zu ..." bzw. "Risiko akzeptieren und fortfahren"). Das ist nur einmal nötig.

**iPhone und iPad:** Das Zertifikat muss als Profil geladen, installiert und freigegeben werden.

1. In Safari die Adresse öffnen, die der Installer am Ende nennt (`http://<IP-des-Linux-PCs>:80/ca.mobileconfig`; bei belegtem Port 80 steht dort ein anderer Port) und "Zulassen" wählen.
2. Einstellungen, Allgemein, VPN und Geräteverwaltung: das geladene Profil auswählen und installieren.
3. Einstellungen, Allgemein, Info, Zertifikatsvertrauenseinstellungen: das FMNetWeb-Zertifikat aktivieren.
4. Die https-Adresse des Linux-PCs in Safari öffnen.

**Ton im Browser:** Der Ton startet beim Laden der Seite oder bei der ersten Berührung bzw. Taste. Bis dahin zeigt die Kopfzeile 🔇. Tipp für Chrome und Edge: In den Website-Einstellungen für die Adresse "Ton" auf "Zulassen" stellen, dann startet der Ton sofort.

**Nach dem Einrichten:** Öffne die Einstellungen (Zahnrad oben) und prüfe Rufzeichen und Passwort. Mit "Verbindung testen" siehst du, ob die Anmeldung klappt.

## 6. Einstellungen

Die Einstellungen erreichst du über das Zahnrad in der Kopfzeile. Jeder Bereich hat in der Kopfzeile ein kleines Symbol, eingefärbt wie die Symbole der Listen auf der Funkseite. Ein Feld wird übernommen, sobald es den Fokus verliert, und noch einmal beim Klick auf „Zurück zum Funkgerät“. Ändern sich Reflektor, Rufzeichen, Monitor-TGs oder Stationsangaben, startet FMNetWeb SvxLink dabei kurz neu (etwa eine Sekunde ohne Verbindung). Ungültige Eingaben bleiben im Feld stehen und werden nicht übernommen. Das Netzwerk behält den eigenen Knopf „Netzwerk übernehmen“.

Oben auf der Seite zeigt die Systemüberwachung die CPU-Belastung, die CPU-Temperatur, die RAM-Auslastung und den Festplatten-Füllstand des Linux-PCs. Links steht die CPU als Balken und als Verlauf der letzten zwei Minuten. Rechts stehen Temperatur, Arbeitsspeicher und Festplatte als Balken. Der Temperatur-Balken geht von 0 bis 100 Grad. Arbeitsspeicher und Festplatte zeigen den belegten und den gesamten Platz. Der CPU-Verlauf ist so hoch wie die rechte Seite. Die Werte kommen sparsam aus dem System und belasten einen normalen Linux-PC und einen Raspberry Pi kaum. Fehlt der Temperatursensor, bleibt die Temperatur leer.

**Reflektor**

- Server 1, Server 2 und Port: Adressen der Reflektoren. Fällt Server 1 aus, wird Server 2 benutzt. Normalerweise nichts ändern.
- Rufzeichen (inkl. Zusatz): dein Rufzeichen mit Zusatz, zum Beispiel DL1ABC-App. **Rufzeichen genau so eingeben, wie es beim FM-Funknetz registriert ist – inklusive Zusatz und Groß-/Kleinschreibung (z. B. DF6AX-iOS ist nicht dasselbe wie DF6AX-IOS).**
- Reflektor-Passwort (AUTH_KEY): das Passwort aus dem Ticket.

**Sprechgruppen**

- Standard-TG: die TG, die nach dem Start gewählt ist (Vorgabe 262).
- Monitor-TGs: TGs, die du zusätzlich mithörst (Vorgabe 262). Höchstens 28: Das FM-Funknetz erlaubt 30 Monitor-TGs je Station, zwei davon belegt FMNetWeb für die SSTV-TGs 26599 und 265990.
- Favoriten-TGs (Blättern): die TGs, durch die die Tasten ◀ TG und TG ▶ blättern (Vorgabe 262 und 20).
- Buddys (Rufzeichen): Stationen, über die du Bescheid wissen willst, mit Komma getrennt. Ein Stern (★) meldet nur, wenn der Buddy spricht. Zwei Sterne (★★) folgen ihm selbst auf seine TG. Die Sterne setzt du auf der Funkseite; in den Einstellungen stehen die Rufzeichen. Spricht ein Buddy auf einer anderen TG, erscheint unter SENDEN im Steuerungsabschnitt ein Hinweis mit Link zum Wechseln. Auf Wunsch wechselt FMNetWeb auch selbst dorthin, siehe „Von selbst wechseln“ im Kapitel Bedienung. Ein Rufzeichen ohne Zusatz (DL1ABC) gilt für alle Stationen dieses Rufzeichens, also auch DL1ABC-APP oder DL1ABC-L.

**Betrieb**

- Suchlauf-Haltezeit (s): wie lange der Suchlauf auf einer TG mit Aktivität bleibt.
- Max. Sendezeit (s): danach wird eine Sendung automatisch beendet.
- Empfangspuffer (ms): größer = stabilerer Ton, aber mehr Verzögerung.
- Automatischer SSTV-Empfang bei offener Seite: standardmäßig aus. Gilt, solange die Funkseite in einem Browser offen ist. Nach der Wartezeit ohne eigene Sendung wechselt FMNetWeb selbst auf die SSTV-TG, auf der gerade ein Bild kommt, holt es und kehrt danach zurück. Ausgeschaltet bleibt die Station auf der gewählten TG; der SSTV-Reiter und der Hinweis zum Umschalten bleiben.
- Automatischer SSTV-Empfang bei geschlossener Seite: standardmäßig aus. Gilt, wenn kein Browser verbunden ist und nur der Linux-PC läuft. Dann holt der Linux-PC das Bild und legt es in die Galerie. Dafür braucht er Node.js; der Installer richtet es ein. Fehlt es, bleibt die Station auf ihrer TG. Ausgeschaltet bleibt die Station auf der gewählten TG.
- Wartezeit nach Sendung oder TG-Wechsel (s): Vorgabe 120, also 2 Minuten. So lange bleibt FMNetWeb nach der eigenen letzten Sendung oder einem TG-Wechsel von Hand auf der gewählten TG. Danach dürfen der automatische SSTV-Empfang und das Folgen von Buddys und Favoriten-TGs umschalten. 0 schaltet sofort um. Jede eigene Sendung und jeder TG-Wechsel von Hand startet die Wartezeit neu.

**Ton**

- Sende-Bitrate: 20, 32, 48 oder 64 kbit/s, Vorgabe 20. Mehr klingt voller, belastet aber auch das Funknetz stärker. Die Bitrate gilt nur für das eigene Senden, auch für den Echotest. Die Abtastrate bleibt 16 kHz. Andere Stationen hörst du in der Bitrate, mit der sie senden. Die Wahl gilt, sobald das Feld verlassen wird, und startet die Verbindung kurz neu.
- Mikrofon: Auswahl des Geräts und Mikrofon-Lautstärke. Erst nach "Geräte anzeigen (Mikrofon erlauben)" erscheinen die Gerätenamen. Der Balken „Test“ zeigt den Mikrofonpegel, gesendet wird dabei nichts. Zwei Drittel des Balkens sind grün. Vom übrigen Drittel sind wieder zwei Drittel gelb und der Rest rot. Die Farben gehen an den Grenzen weich ineinander über. Rot heißt, der Spitzenpegel ist nahe an der Übersteuerung. Der Balken schwächt etwas verzögert ab. Ein Streifen im Balken hält den höchsten Pegel und geht nur langsam zurück. Der Streifen behält die Farbe der Zone, die er beim letzten Anstieg erreicht hat: grün, gelb oder rot. Ist das Mikrofon schon erlaubt, ist es zum Test aktiv, solange die Einstellungsseite offen ist.
- Lautsprecher und Lautstärke: stehen direkt unter der Mikrofon-Lautstärke. Lautstärke ist die Lautstärke des Empfangs. Die Wahl des Lautsprechers geht nicht in jedem Browser (nicht auf iPhone und in Firefox).
- Echounterdrückung, Rauschunterdrückung und automatische Aussteuerung: Vorgabe ist an. Falls der Ton zu schmal wirkt, können die Audiobearbeitungen deaktiviert werden.
- Hochpass und Tiefpass: Vorgabe 80 Hz und 7000 Hz. Der Hochpass lässt die Tiefen der Stimme durch und hält Rumpeln zurück. Der Tiefpass begrenzt die Höhen. Beide gelten für Senden und Empfang und wirken sofort.
- 5-Band-EQ: nur beim Senden, unter Lautsprecher und Lautstärke. Ausgeschaltet in der Vorgabe. Nach einem Update sind EQ, Noise Gate und Kompressor wieder aus; die EQ-Kurve und die Reglerwerte bleiben erhalten. „EQ gesamt aktiv“ schaltet ihn ein. Den Punkt eines Bandes hoch oder runter ziehen ändert die Anhebung von −15 dB bis +15 dB, nach links oder rechts die Frequenz. Die Balken links und rechts stellen die Bandbreite ein. Doppelklick setzt das Band auf 0 dB. Der EQ merkt sich die Einstellung in einem Cookie dieses Browsers und wirkt sofort.
- Noise Gate: nur beim Senden. Ausgeschaltet in der Vorgabe. Eingeschaltet geht der Mikrofonton unter der Gate-Schwelle gegen Stille. Die Schwelle liegt zwischen −60 dB und −20 dB, Vorgabe −45 dB. Die Attack-Zeit stellt ein, wie schnell das Gate aufmacht: 1 ms bis 50 ms, Vorgabe 2 ms. Kleinere Werte öffnen schneller. Das Gate schaut 20 ms voraus und bleibt nach dem Sprechen noch 200 ms offen, damit die nächste Silbe nach einer Pause nicht fehlt.
- Kompressor: nur beim Senden. Ausgeschaltet in der Vorgabe. Eingeschaltet wird der Pegel über der Kompressor-Schwelle mit dem gewählten Verhältnis gedrückt und danach um den Ausgangspegel angehoben. Schwelle −40 dB bis 0 dB, Vorgabe −18 dB. Verhältnis 1:1 bis 8:1, Vorgabe 3:1. Ausgangspegel −12 dB bis +12 dB, Vorgabe 0 dB.
- Noise Gate und Kompressor merkt sich jeder Browser in einem Cookie. Sie gelten nur in dem Browser, in dem du sie einstellst, und bleiben nach dem Schließen erhalten. Der Mikrofon-Test zeigt den Pegel nach diesen Bearbeitungen, gesendet wird dabei nichts.
- „Für alle Browser dieser Station“: eingeschaltet gelten die drei Bearbeitungen und die beiden Filter für jeden Browser. Ausgeschaltet gelten sie nur in dem Browser, in dem du sie einstellst. Lautstärke, Mikrofon und Lautsprecher bleiben immer bei diesem Browser. Noise Gate, Kompressor und der EQ bleiben immer bei diesem Browser.
- Lautstärke, Mikrofon, Lautsprecher, die drei Bearbeitungen, die beiden Filter, der EQ, Noise Gate und Kompressor wirken sofort. Die Sende-Bitrate gilt, sobald die Auswahl verlassen wird.

**RC-28:** nur in Chrome, Edge, Opera und Vivaldi am PC, siehe „Icom RC-28“ im Kapitel Bedienung.

**HW-PTT über Serial:** nur in Chrome, Edge, Opera und Vivaldi am PC, siehe „HW-PTT über Serial“ im Kapitel Bedienung.

**Station (Anzeige im Dashboard)**

- Breitengrad und Längengrad: deine Position in Dezimalgrad.
- Locator: wird aus den Koordinaten automatisch berechnet.
- Position vom Gerät übernehmen: trägt die Position deines Handys oder PCs ein (der Browser fragt nach Erlaubnis).
- Ort, Sysop, Webseite: freie Angaben, die im Dashboard des Funknetzes erscheinen.

**Weboberfläche**

- Web-Port (HTTPS): Port der Oberfläche (Vorgabe 443).
- Web-Passwort (optional): leer = Oberfläche ohne Anmeldung. Mit Passwort fragt die Oberfläche danach. Ohne Web-Passwort kann jeder in deinem Heimnetz, der die Seite öffnen kann, unter deinem Rufzeichen senden und die Einstellungen ändern. Nutzen auch andere Personen dein Netz (z. B. ein nicht getrenntes Gäste-WLAN), setze in den Einstellungen ein Passwort.
- Skin: Eine neue Installation startet mit „Standard“, der ursprünglichen Oberfläche. Dazu gibt es acht Farb-Skins: Carbon Yellow, Carbon Green, Carbon Red, Deep Ocean, Arctic Petrol, Emerald, Cyber Violet und Crimson. Sie haben ein eigenes Layout: Wasserfall mit Spektrum über die ganze Breite, darunter Display, Tasten und SENDEN. Die Wahl wirkt sofort und gilt für alle Geräte, die diese FMNetWeb-Installation benutzen. Eine schon gewählte Oberfläche bleibt beim Update erhalten; aus den früheren Skins „Grün“, „Blau“ und „Orange“ wird der passende neue.
- Sprache: Deutsch oder Englisch. Die Wahl wirkt sofort und gilt für alle Browser dieser Station.

![Funkseite am PC mit dem Skin Carbon Yellow](docs/img/fmnetweb-pc-skin-carbon.png)  
*Funkseite mit dem Skin „Carbon Yellow“ von Jörg, DK8DE.*

**APRS**

- APRS aktivieren: Standardmäßig aus. Wenn eingeschaltet, meldet FMNetWeb deine Position regelmäßig an APRS-IS.
- APRS-Rufzeichen: Vorgabe ist dein Rufzeichen ohne Zusatz mit -10. App-Zusätze wie -iOS sind keine gültigen APRS-SSIDs.
- Intervall (Minuten), Kommentar und Symbol: wie oft und mit welchem Text und Symbol gemeldet wird.
- Der APRS-Passcode wird automatisch berechnet.

**Audio-API**

- TCP-Schnittstelle: standardmäßig aus. Eingeschaltet können andere Programme im Netz die aktuelle TG abfragen und setzen und Ton empfangen oder senden. API und Oberfläche teilen dieselbe Anmeldung und dieselbe TG.
- API-Port: Vorgabe 4242. Die Änderung gilt ohne Neustart der Weboberfläche.
- Passwort: Ist ein Web-Passwort gesetzt, verlangt die API dasselbe Passwort. Das lässt sich abschalten. Ohne Passwort kann jeder im Heimnetz über die eingeschaltete API unter deinem Rufzeichen senden.
- Protokoll und Beispiele: [docs/AUDIO-API.md](docs/AUDIO-API.md) im Quelltext des Projekts.

**Netzwerk** steht unter den übrigen Einstellungen. Dort stellst du für eine Schnittstelle DHCP oder eine feste IP-Adresse mit Präfix, Gateway und DNS ein. „Netzwerk übernehmen“ schreibt das auf den Linux-PC. Die feste Adresse bleibt nach einem Neustart erhalten. Eine neue Adresse trennt die Seite; danach die neue IP öffnen. Ist ein WLAN vorhanden, steht dort, mit welchem Netz die Verbindung besteht. „WLAN suchen“ zeigt die Netze, und mit Name und Passwort verbindet „WLAN verbinden“. Das braucht NetworkManager. LAN und WLAN können gleichzeitig aktiv sein: die Seite bleibt über das LAN erreichbar, das Internet kann über ein anderes WLAN-Netz laufen.

**SSTV-Galerie:** Unter dem Netzwerk wählst du ein Datum und drückst „Ältere Bilder löschen“. FMNetWeb löscht dann auf dem Linux-PC alle SSTV-Bilder, die vor diesem Tag empfangen oder gesendet wurden. Bilder vom gewählten Tag bleiben. Vor dem Löschen fragt die Seite nach und nennt die Anzahl.

**Experten** steht unter der SSTV-Galerie und ist normalerweise nicht zu ändern: Zertifikats-Port, APRS-Server und die Server des FM-Funknetzes: MQTT-Server (offizielles MQTT des FM-Funknetzes für „Jetzt aktiv“, „Zuletzt gehört“ und das Auge, Vorgabe mqtt.fm-funknetz.de:1883) und Dashboard (nur TG-Namen, Vorgabe https://dashboard.fm-funknetz.de). Änderungen wirken, sobald das Feld verlassen wird.

Oben in der Titelleiste der Einstellungen sitzt der Knopf zum Herunterfahren. Er fragt, ob der Linux-PC heruntergefahren oder neu gestartet werden soll, oder ob der Vorgang abgebrochen wird. Beides betrifft das ganze Gerät, also auch andere Programme, die darauf laufen. Ohne Web-Passwort kann das jeder in deinem Heimnetz auslösen.

Unten auf der Seite, mittig: "Verbindung testen" und "Echotest (TG 9990)". Den Echotest hältst du gedrückt, sprichst und lässt los. Die Seite bleibt in den Einstellungen, stellt TG 9990 ein und spielt das Echo zurück. Audio- und Equalizer-Einstellungen gelten sofort.

![Einstellungsseite mit Systemüberwachung, Reflektor-Servern, Rufzeichen und Stationsangaben](docs/img/fmnetweb-einstellungen.png)  
*Einstellungen (Ausschnitt). Das Reflektor-Passwort wird nie angezeigt.*

## 7. Bedienung

![Hauptseite auf dem Handy: Display mit RX-Laufzeit, TG 262, Sprecher und seinem Programm, eingeklappte Historie, TG-Tasten mit Favoriten und Lautstärke, SENDEN und Scanner](docs/img/fmnetweb-handy-funk.png)  
*Hauptseite auf dem Handy.*

**Tablet-Ansicht:** In der Kopfzeile schaltet der Knopf mit den Pfeilen nach außen die Tablet-Ansicht ein. Die Seite nutzt dann die volle Breite. In der Funkansicht sind die Tabellen zunächst ausgeblendet, der Wasserfall wird nach unten länger und füllt die freie Höhe. Mit dem Stern rechts in der Kopfzeile einer Liste blendest du sie in der Tablet-Ansicht ein. Höchstens vier Listen. Die ersten beiden stehen rechts neben dem Wasserfall, weitere links. Mit dem Griff ziehst du eine Liste an der Maus auf eine andere, dann tauschen die beiden den Platz. Der Stern und die Plätze gelten nur in diesem Browser. Wird die Mitte schmaler und passen die Tastenbeschriftungen nicht mehr ganz in eine Zeile, stehen die Tasten wie auf dem Handy in zwei Zeilen. Die untere Reihe steht mittig, der Lautsprecher direkt neben Ganzes Netz. Die Listen links und rechts bleiben aufgeklappt und mit Inhalt sichtbar, solange die Mitte dafür noch breit genug ist. Ein Klick auf die Kopfzeile klappt sie dort nicht zu. Passt der Inhalt einer Liste nicht in die Höhe, scrollt die Liste innen. Erst wenn auch die zwei Zeilen nicht mehr passen, blendet FMNetWeb die Listen aus. Die Sterne bleiben, und die Listen erscheinen wieder, sobald wieder Platz ist. In der SSTV-Ansicht bleiben nur Empfang, Senden und Galerie; die Bandanzeige entfällt, die Umschaltung der beiden SSTV-TGs bleibt. Empfang und Senden sind gleich hoch, die Galerie steht darunter über die volle Breite in einer Zeile. Wie viele Bilder dort stehen, hängt von der Breite ab. Funk und SSTV schaltest du in der Kopfzeile um. Der Knopf zeigt dann Pfeile nach innen und schaltet zurück.

**Auf dem Handy**, von oben nach unten:

1. Display mit Status, aktueller TG und dem, der gerade spricht. Oben rechts im Display steht ein Auge mit der Zahl der Stationen, die gerade auf deiner TG eingestellt sind. Oben links steht beim Empfang „RX“ und beim Senden „TX“, jeweils mit der Laufzeit des Durchgangs. Unten links steht beim Empfang, mit welchem Programm die Gegenstation sendet (z. B. SvxLink oder eine App), sofern sie das im Netz angibt. Die Versionsnummer von FMNetWeb steht oben in der Kopfzeile und in der Fußzeile, jeweils mit Build-Nummer (z. B. „2.4.0 · Build 37“), und unten rechts im Display. Auf sehr schmalen Handys entfällt sie oben in der Leiste.
2. Historie: die letzten 6 Durchgänge auf deiner TG mit Uhrzeit, Rufzeichen, Name, Ort, Entfernung, Locator und Dauer. Wer gerade spricht, steht schon während des Durchgangs oben in der Liste. Rufzeichen und Name sind dann grün, bis das Gespräch endet. Steht das Rufzeichen in der Buddy-Liste und hast du dort einen Namen eingetragen, erscheint dieser Name hinter dem Rufzeichen. Mit ☆ übernimmst du eine Station in die Buddy-Liste, auch schon während sie spricht. Auf dem Handy zuerst eingeklappt, antippen zum Aufklappen.
3. TG-Tasten: ◀ TG, ★ Favoriten, TG Speicher, TG eingeben, Suchlauf, TG ▶.
4. SENDEN.
5. "📶 Scanner": ein Wasserfall über alle Talkgroups des FM-Funknetzes, von links nach rechts nach Nummer sortiert. Jede Sekunde kommt oben eine Zeile dazu, so siehst du die letzte Minute. Wo gerade gesprochen wird, läuft eine helle Linie; endet die Sendung, reißt die Linie ab. Die Spalte deiner eingestellten TG ist leicht hell hinterlegt. Antippen wechselt auf die TG; es zählt die nächste Linie in Fingerbreite, du musst also nicht genau treffen. Mit der Maus zeigt die Zeile darunter TG, Name und Sprecher. "−", "Alles" und "+" zoomen den Wasserfall; vergrößert lässt er sich seitlich schieben. Der Verlauf beginnt beim Öffnen der Seite. Darunter: "Suchlauf starten/stoppen" und die Wahl, worüber der Suchlauf läuft: "Monitor-TGs" oder "Ganzes Netz" (jede TG, auf der gerade jemand spricht, außer TG 26599). Die Wahl bleibt gespeichert.
6. "Jetzt aktiv": wer aktuell auf welcher TG spricht. Die Liste hat dieselbe Höhe wie „Zuletzt gehört“ und scrollt. Antippen wechselt auf diese TG. Auf dem Handy zuerst eingeklappt, antippen zum Aufklappen.
7. "Ton (Lautstärke, Mikrofon, Lautsprecher)": eingeklappt. Hier stellst du die Lautstärke ein und wählst Mikrofon und Lautsprecher. Erst nach "Geräte anzeigen (Mikrofon erlauben)" erscheinen die Gerätenamen. Die Wahl des Lautsprechers geht nicht in jedem Browser (nicht auf iPhone und in Firefox).
8. "RC-28 Drehgeber": nur am PC in Chrome, Edge, Opera und Vivaldi (siehe unten).
9. Buddy-Hinweis: erscheint unter SENDEN im Steuerungsabschnitt, nur wenn ein Buddy auf einer anderen TG spricht.
10. Zuletzt gehört: eingeklappt, antippen zum Aufklappen.
11. Monitor: eingeklappt, antippen zum Aufklappen. Vor jeder Monitor-TG sitzt eine rote LED. Sie leuchtet, solange auf dieser TG jemand spricht. Eine Monitor-TG, auf der gerade gesprochen wird, steht oben in der Liste. Darunter folgen die übrigen TGs, die zuletzt aktive zuerst. TGs ohne Aktivität stehen unten in der eingestellten Reihenfolge. Die Liste lässt sich dabei weiter scrollen, sie springt nicht nach oben.
12. Buddy-Liste: ganz unten, zeigt die markierten Rufzeichen. Die rote LED sitzt direkt bei Stern und Rufzeichen. Spricht ein Buddy, leuchtet sie und bleibt danach noch etwa 5 Sekunden an. Danach leuchtet sie orange, bis seit seinem letzten Durchgang 5 Minuten vergangen sind, dann geht sie aus. Ist der Buddy am Netz angemeldet, bleibt die LED dunkelgrün statt dunkelrot. So siehst du, wer gerade noch da war. Solange die LED rot leuchtet, steht der Buddy oben in der Liste. Darunter folgen die übrigen Buddys, der zuletzt gehörte zuerst. Wer noch nicht gehört wurde, steht unten. Die Liste lässt sich dabei weiter scrollen, sie springt nicht nach oben. Der Stern schaltet zwischen ★ (nur melden) und ★★ (selbst folgen) um. Spricht ein Buddy, wechselt ein Antippen der Zeile auf die TG, auf der er spricht, wie in der Monitor-Tabelle. Das gilt auch für den Namen und die TG-Nummer. Den Namen änderst du dann mit „Name“. Hinter dem Rufzeichen kann ein Name stehen. Ist die Buddy-Liste schmal, stehen die rote LED, das Rufzeichen, ✕ und „Name“ in der ersten Zeile. Der Stern bleibt in der Mitte. Der Name steht darunter, eingerückt unter dem Rufzeichen. Beim Merken wird der mitgeschickte Name übernommen; mit „Name“ lässt er sich ändern. In der Spalte danach stehen der TG-Name und die TG-Nummer, solange der Buddy spricht und noch etwa 5 Sekunden danach. In der schmalen Liste steht die TG-Nummer beim Namen, der Name bleibt sichtbar. Solange du einen Namen änderst, bleibt das Eingabefeld offen und die Buddy-Liste wartet mit der Aktualisierung, bis du fertig bist. Hast du die TG in den Favoriten umbenannt, steht dort dieser Name. Mit ✕ entfernst du einen Buddy. Vorher fragt FMNetWeb mit Löschen und Abbrechen. Auf dem Handy zuerst eingeklappt, antippen zum Aufklappen.

Am PC stehen dieselben Elemente in zwei Spalten. Ziehst du eine Liste am Griff in der Überschrift, folgt sie der Maus. Legst du sie auf eine andere, tauschen die beiden den Platz. Die unterste Liste geht immer über beide Spalten. Am unteren Rand lässt sich eine Liste in der Höhe ziehen; die Liste in derselben Zeile wird dabei gleich hoch. Die unterste Liste kann ihre eigene Höhe haben. Plätze und Höhen gelten nur in diesem Browser.

![Hauptseite am PC in zwei Spalten: links Display, Historie und Tasten, rechts Scanner, Jetzt aktiv und Zuletzt gehört](docs/img/fmnetweb-pc-funk.png)  
*Am PC: links das Funkgerät, rechts der Scanner, „Jetzt aktiv“ und „Zuletzt gehört“.*

**Tasten und Funktionen**

- Ein/Aus-Knopf (⏻) oben rechts neben dem Zahnrad: trennt die Verbindung zum Funknetz und stellt sie wieder her. Grün heißt verbunden, rot heißt ausgeschaltet; die Statuszeile zeigt dann „Verbindung ausgeschaltet“. Eine laufende Sendung endet dabei. Der Schalter gilt für alle geöffneten Browser. Nach einem Neustart des Dienstes oder des Linux-PCs verbindet sich FMNetWeb wieder von selbst.
- ◀ TG und TG ▶ blättern durch die Favoriten.
- ★ Favoriten: zeigt deine Favoriten-TGs mit Namen; Antippen schaltet direkt um. Das Häkchen „Monitor“ nimmt die TG in die Monitor-TGs auf oder heraus. Das Häkchen „Sofort“ schaltet bei Aktivität selbst auf diese Favoriten-TG. Nach der eigenen letzten Sendung oder einem TG-Wechsel von Hand bleibt FMNetWeb die eingestellte Wartezeit auf der gewählten TG; danach darf der Sofort-Wechsel umschalten. „Ändern“ gibt der TG einen eigenen Namen (bis 40 Zeichen, leer = wieder der offizielle Name). „Entfernen“ löscht die TG aus den Favoriten und, falls gesetzt, auch aus den Monitor-TGs. Favoriten, Monitor-TGs, Sofort-Wechsel und eigene Namen gelten für alle Geräte, die diese FMNetWeb-Installation benutzen.
- Buddys: In der Historie unter dem Display und in „Zuletzt gehört“ steht neben jeder fremden Station ein ☆. Das erste Antippen übernimmt das Rufzeichen in die Buddy-Liste (★) und meldet nur, wenn der Buddy spricht. Das zweite Antippen setzt zwei Sterne (★★): dann folgt FMNetWeb dem Buddy selbst auf seine TG, sobald er spricht. Das dritte Antippen entfernt ihn. In der Buddy-Liste schaltet der Stern zwischen ★ und ★★ um. Ganz unten zeigt die Buddy-Liste alle markierten Rufzeichen; mit ✕ entfernst du einen Eintrag. Ein fett gedrucktes Rufzeichen heißt: Der Buddy ist gerade mit mindestens einem Gerät am Netz angemeldet. Spricht er gerade nicht, ist die LED daneben dann dunkelgrün. Das Auge links neben dem ✕ zeigt oben jedes angemeldete Gerät mit seiner TG, den Monitor-TGs, Ort und Software, darunter, auf welchen TGs und zu welcher Uhrzeit der Buddy zuletzt gesprochen hat: mit der Maus darüberfahren oder antippen. Ein Klick auf eine TG wechselt dorthin. Die Anmeldung wird etwa alle 3 Minuten abgefragt, solange die Seite offen ist; während des Suchlaufs und beim Senden pausiert das. „Stand“ nennt die Uhrzeit der letzten Abfrage. Angemeldet heißt nicht, dass jemand zuhört. Gemerkt werden die letzten 10 Einträge je Buddy, auch über einen Neustart hinweg; mehrere Durchgänge auf derselben TG mit höchstens 10 Minuten Pause zählen als ein Eintrag. Spricht ein Buddy mit ★ oder ★★ irgendwo im Netz, erscheint unter SENDEN im Steuerungsabschnitt der Hinweis „★ DL1ABC spricht auf TG … wechseln ›“; Antippen wechselt auf diese TG, ✕ blendet den Hinweis für diesen Durchgang aus. Spricht jemand auf einer Favoriten-TG mit Sofort und du stehst nicht auf dieser TG, erscheint derselbe Hinweis mit der TG. In „Jetzt aktiv“ und in „Zuletzt gehört“ sind Buddys mit ★ oder ★★ markiert. Das Folgen gilt nach derselben Wartezeit wie der Sofort-Wechsel der Favoriten.
- Von selbst wechseln: Spricht ein Buddy mit zwei Sternen oder jemand auf einer Favoriten-TG mit „Sofort“, wechselt FMNetWeb dorthin und meldet es kurz. Buddys gehen vor. Zwei Sekunden nach dem Ende des Durchgangs geht es zurück zur vorherigen TG, und ein vorher laufender Suchlauf läuft weiter. Hast du gerade selbst gesendet oder die TG von Hand gewechselt, wartet FMNetWeb damit die eingestellte „Wartezeit nach Sendung oder TG-Wechsel“ ab (Vorgabe 2 Minuten). Spricht danach noch jemand, wechselt es dann. Während du sendest, wird nie gewechselt. Ohne „Sofort“ und zweiten Stern bleibt alles wie gewohnt.
- TG Speicher: übernimmt die gerade eingestellte TG in die Favoriten. Ist sie schon gespeichert, steht dort „TG gespeichert“.
- TG eingeben: eine beliebige TG-Nummer direkt wählen.
- Auge (👁) im Display: zeigt alle Stationen, die gerade auf deiner TG eingestellt sind, mit Name, Ort, Locator und Entfernung, die nächste zuerst. Am PC reicht es, mit der Maus auf das Auge zu zeigen. Darunter stehen unter „Hören im Monitor mit“ die Stationen, die deine TG nur als Monitor-TG mithören; die Zahl am Auge zählt sie nicht mit. Die Daten kommen vom offiziellen MQTT des FM-Funknetzes. Solange die Oberfläche offen ist, fragt FMNetWeb sie alle 3 Minuten ab, während eines Gesprächs auf deiner TG kommen Änderungen sofort. Direkt nach dem Start steht am Auge kurz „–“, bis die ersten Daten da sind.
- Historie unter dem Display: zählt nur Durchgänge, die du auf deiner eingestellten TG gehört hast, nicht im Suchlauf. Der laufende Durchgang steht schon während des Gesprächs oben, Rufzeichen und Name sind dann grün. Jede TG hat ihre eigene Historie; nach einem Neustart des Dienstes ist sie leer.
- Suchlauf: wechselt über die Monitor-TGs oder, mit "Ganzes Netz" im Scanner, über alle aktiven TGs. Auf jeder TG bleibt er die eingestellte Haltezeit, gezählt ab dem Wechsel; danach geht es zur nächsten aktiven TG, sobald auf der aktuellen gerade niemand spricht. Ein laufendes QSO verlängert die Haltezeit nicht.
- Lautstärke: der Lautsprecher-Knopf neben Ganzes Netz öffnet die Regler für Empfang und Mikrofon. Darunter zeigen zwei Balken den Empfangspegel und den Mikrofonpegel. Zwei Drittel jedes Balkens sind grün. Vom übrigen Drittel sind wieder zwei Drittel gelb und der Rest rot. Die Farben gehen an den Grenzen weich ineinander über. Rot heißt, der Spitzenpegel ist nahe an der Übersteuerung. Beide Balken schwächen etwas verzögert ab. Der Mikrofonbalken zeigt den Pegel nach EQ, Noise Gate und Kompressor und folgt dem Sprechbeginn ohne die Vorausschau des Gates. Ist das Noise Gate zu, bleibt der Balken bei Null. Ein Streifen im Mikrofonbalken hält den höchsten Pegel und geht nur langsam zurück. Der Streifen behält die Farbe der Zone, die er beim letzten Anstieg erreicht hat: grün, gelb oder rot. Darunter stehen EQ, Noise Gate und Kompressor, dieselben Werte wie in den Einstellungen. Ist das Häkchen bei EQ, Noise Gate oder Kompressor aus, sind die zugehörige Kurve und die zugehörigen Regler ausgeblendet und das Fenster wird kleiner. Ganz unten wählst du Mikrofon und Lautsprecher. Das Mikrofon wird dafür nur gemessen, gesendet wird nichts. Favoriten, das Auge, TG eingeben und die Lautstärke öffnen ein Fenster mit derselben Kopfzeile wie die Tabellen.
- Aufnahme: neben dem Lautsprecher ist die Taste ein roter Punkt, die Taste daneben ein Play-Zeichen in der Highlight-Farbe in einem hellen Pfeilkreis. Im Farbschema Carbon Green ist das Play-Zeichen grün. Der erste Druck auf den Punkt startet die Aufnahme des Empfangs auf der aktuellen TG, der zweite Druck beendet sie. Mehrere Durchgänge dazwischen landen in einer Datei. Der Dateiname ist Rufzeichen, TG und Uhrzeit; ohne Rufzeichen nur TG und Uhrzeit. Gespeichert wird als MP3 mit 32 kbit/s mono. Beim lokalen Anhören ist der Empfang der aktuellen TG stumm, es läuft nur die Aufnahme. Wie viele Aufnahmen gespeichert bleiben, steht in den Einstellungen unter Aufbewahrte Aufnahmen und in der Konfiguration. Vorgabe sind 20, möglich sind 1 bis 100. Ist die Zahl erreicht, wird vor der nächsten Aufnahme die älteste gelöscht. Eine kleinere Zahl löscht die ältesten Aufnahmen sofort. Eine Aufnahme endet auch nach 10 Minuten oder wenn die TG gewechselt wird. Aufnahmen öffnet die Liste. Sie sieht aus wie die anderen Tabellen und scrollt, wenn die Aufnahmen nicht in das Fenster passen. Vorn stehen Rufzeichen und TG, darunter Uhrzeit und Datum. Dahinter stehen ein Pfeil zum lokalen Anhören, ein Pfeil zum Herunterladen, ein fettes X zum Löschen und ein Sendesymbol. Die Tasten haben dieselbe Farbe wie die übrigen Tasten. Während des Anhörens wird der Abspielpfeil zum Stopp-Rechteck. Löschen fragt in derselben Zeile nach, mit Löschen oder Abbrechen. Anhören, Download, X und Senden sind in dieser Zeile dann ausgeblendet. Senden fragt zuerst nach und nennt die Aufnahme, die aktuelle TG und die Dauer. Auf einer SSTV-TG wird nicht gesendet. Dieselbe Aufnahme lässt sich auch auf eine Hardware-Taste legen.
- SENDEN: Im Modus Tasten gedrückt halten und sprechen, loslassen beendet die Sendung. Im Modus Rasten startet ein Antippen die Sendung, das nächste Antippen beendet sie. Oben rechts auf dem Knopf schaltest du zwischen Tasten und Rasten um. Dieselbe Wahl gilt für die Leertaste und für die Hardware-Sendetasten. Eine eingerastete Sendung beendest du mit SENDEN, der Leertaste oder der Hardware-Taste. Die Wahl gilt nur in diesem Browser. Beim ersten Mal fragt der Browser nach dem Mikrofon.
- Am PC: Im Modus Tasten die Leertaste gedrückt halten wie SENDEN. Im Modus Rasten schaltet die Leertaste die Sendung ein und aus. Nicht, solange du in ein Textfeld tippst.
- Am PC gelten außerdem diese Tasten, solange kein Fenster offen ist und du nicht in ein Textfeld tippst: M übernimmt die aktuelle TG in die Favoriten, wie TG Speicher. S schaltet den Suchlauf ein oder aus. T öffnet TG eingeben. F öffnet die Favoriten. L öffnet die Lautstärke. Die Pfeiltaste nach links springt zur vorherigen TG, auf der gerade jemand spricht oder vor weniger als 10 Sekunden gesprochen hat. Die Pfeiltaste nach rechts springt zur nächsten solchen TG.

![Stationsfenster des Auges: oben die auf TG 262 eingestellten Stationen, darunter abgesetzt die Mithörer im Monitor](docs/img/fmnetweb-handy-stationen.png)  
*Das Auge zeigt, wer auf deiner TG eingestellt ist, und darunter, wer sie im Monitor mithört.*

**Icom RC-28 (USB-Drehgeber)**

Am PC kannst du den Icom RC-28 als Bedienteil anschließen. Das geht in Chrome, Edge, Opera und Vivaldi. Firefox, Safari und das iPhone unterstützen das nicht. Der RC-28 steckt am PC, an dem du sitzt, nicht am Linux-PC, auf dem FMNetWeb läuft.

1. RC-28 per USB einstecken und FMNetWeb im Browser öffnen.
2. Einmal in die Seite klicken (Ton und Mikrofon freigeben).
3. In den Einstellungen unter "RC-28" den Knopf "RC-28 verbinden" drücken, "Icom RC-28" auswählen und zur Funkseite zurückkehren. Das ist nur einmal pro Browser nötig, danach verbindet er sich beim Einstecken selbst.

- TRANSMIT: gedrückt halten heißt senden, wie SENDEN.
- Drehknopf: blättert durch die Favoriten-TGs. Die gewählte TG blinkt im Display.
- F-1: wechselt auf die blinkende TG. Ohne F-1 springt die Anzeige nach 4 Sekunden zurück.
- F-2: Suchlauf ein/aus.
- LEDs: TX leuchtet beim Senden, F-1 bei einer vorgewählten TG, F-2 bei aktivem Suchlauf, LINK solange die Verbindung zum Reflektor steht.

In den Einstellungen stellst du unter "Drehknopf" ein, wie weit du für eine TG drehen musst (fein, mittel, grob). Ist der RC-28 von einem anderen Programm belegt (zum Beispiel RS-BA1), dieses vorher beenden. Findet der Browser den RC-28 nicht, den RC-28 direkt am PC statt an einem USB-Hub einstecken; manche Hubs melden ihn nicht richtig an.

Linux-PC: Chrome darf den RC-28 erst nach einer Rechte-Regel benutzen. Einmalig einrichten, danach den RC-28 neu einstecken:

```
echo 'SUBSYSTEM=="hidraw", ATTRS{idVendor}=="0c26", ATTRS{idProduct}=="001e", TAG+="uaccess"' | sudo tee /etc/udev/rules.d/70-icom-rc28.rules
sudo udevadm control --reload-rules
```

**HW-PTT über Serial (USB-Seriell-Adapter)**

Am PC kannst du eine Sendetaste über einen USB-Seriell-Adapter anschließen. Das geht in Chrome, Edge, Opera und Vivaldi. Der Adapter steckt am PC, an dem du sitzt, nicht am Linux-PC, auf dem FMNetWeb läuft.

**Beschaltung.** Nimm einen Adapter mit 3,3-V-Pegeln, zum Beispiel eine TTL-Platine mit den Aufdrucken CTS, RSD, DCD, RI, DTR, RTS, TXD und GND. Ein Adapter mit DE-9-Stecker und echten RS-232-Pegeln ist dafür nicht vorgesehen.

Jeder benutzte Eingang (CTS, RSD, DCD oder RI) liegt über 10 kΩ an 3,3 V. Die Taste schließt genau diesen Eingang gegen Masse (GND). Ohne Taste zieht der Widerstand den Eingang auf 3,3 V. Mehrere Tasten brauchen je einen eigenen Eingang und einen eigenen Widerstand von 10 kΩ. RI ist ohne Einstellung aus. RXD bleibt frei. Hat die Platine einen Anschluss 3,3 V, nimm diesen. 5 V gehört nicht an die Eingänge.

Bei einem DE-9-Stecker eines solchen Adapters liegen die Leitungen üblicherweise so: DCD Pin 1, TXD Pin 3, DTR Pin 4, GND Pin 5, DSR Pin 6, RTS Pin 7, CTS Pin 8, RI Pin 9. Platinen ohne Stecker haben die Namen direkt aufgedruckt. Auf vielen TTL-Platinen steht für diese Leitung RSD, und so heißt sie auch in den Einstellungen.

USB-Seriell-Adapter am PC anschließen und die Taste wie beschrieben verdrahten. In den Einstellungen stehen die langen Hinweise zu Einrasten, LEDs und Verdrahtung unter Info. In den Einstellungen wählst du für jeden Eingang die Funktion: Aus, PTT, Suchlauf, nächste aktive TG, nächste oder vorherige Favoriten-TG, nächste gerade aktive Favoriten-TG, nächster aktiver Buddy, Buddy mit zwei Sternen, Standard-TG, vorherige TG, Audio stumm, Mikrofon stumm, SSTV-Töne stumm, Lautstärke lauter, Lautstärke leiser, Aufnahme, Funk, SSTV oder Funk und SSTV wechseln. RI ist ohne Einstellung aus. Bei PTT wird gesendet, solange die Taste den Eingang gegen Masse schließt. Mit „Einrasten“ schaltet ein Druck zwischen Dauersenden und Aus hin und her. Einrasten ist dieselbe Wahl wie der Schalter Tasten und Rasten auf SENDEN: änderst du eines, folgt das andere, und SENDEN, die Leertaste und die Hardware-Tasten verhalten sich gleich. Suchlauf und die Stummschaltungen schalten mit jedem Druck um. Die Sprungfunktionen wechseln die TG. Bist du im Reiter SSTV und drückst eine Hardware-Taste, die die TG wechselt, einem Buddy folgt oder den Suchlauf schaltet, wechselt FMNetWeb auf den Reiter Funk und führt den Befehl aus. Nächste und vorherige Favoriten-TG gehen die Favoriten der Reihe nach durch, wie die Tasten ◀ TG und TG ▶. Nächste aktive Favoriten-TG und die Buddy-Sprünge nehmen nur TGs, auf denen gerade jemand spricht oder auf denen vor weniger als 10 Sekunden jemand gesprochen hat. Ein aktiver Buddy ist ein Rufzeichen aus der Buddy-Liste. Buddy mit zwei Sternen meint nur die Buddies mit dem Häkchen Sofort. Standard-TG ist die eingestellte Standard-Talkgroup. Vorherige TG ist die TG, die zuletzt gewählt war. Mikrofon stumm schaltet nur das eigene Mikrofon stumm, der Empfang bleibt. Lautstärke lauter und leiser ändern die Empfangslautstärke um 5 Prozent. Aufnahme startet den Mitschnitt des Empfangs auf der aktuellen TG, der nächste Druck beendet ihn. Funk öffnet die Funkansicht, SSTV die SSTV-Ansicht. Funk und SSTV wechseln schaltet zwischen beiden um. Für jeden Eingang gibt es außerdem einen Doppelklick: der zweite Druck innerhalb von etwa 0,4 Sekunden. Solange dafür eine Funktion gewählt ist, führt ein einzelner Druck seine Funktion erst nach dieser kurzen Wartezeit aus. PTT ohne Einrasten sendet dann nur, wenn die Taste danach noch gedrückt ist. PTT als Doppelklick schaltet zwischen Dauersenden und Aus. Die nächste aktive TG ist eine TG, auf der gerade jemand spricht oder auf der vor weniger als 10 Sekunden jemand gesprochen hat. Drückst du in den Einstellungen eine Taste, leuchtet der Name des Eingangs: CTS, DSR, DCD oder RI. Beim Verbinden die Taste nicht drücken, damit der Ruhepegel erkannt wird. Die Polarität des Adapters spielt keine Rolle: gewertet wird die Abweichung vom Ruhepegel. Die Funkverbindung muss eingeschaltet sein.

In einem verdeckten Tab oder bei minimiertem Fenster bremsen Browser ihre Zeitgeber stark. FMNetWeb fragt die seriellen Tasten deshalb in einem eigenen Thread ab. Der läuft auch dort im vollen Takt weiter, ebenso, wenn die Seite gerade stark beschäftigt ist. War die Seite länger als eine Minute verdeckt, öffnet sie den Adapter bei der Rückkehr kurz neu. Das dauert meist weniger als eine halbe Sekunde, die LEDs können dabei kurz ausgehen. Antwortet der Adapter nicht mehr oder nur noch träge, öffnet FMNetWeb ihn von selbst neu. Neu laden ist dafür nicht nötig. TXD bleibt auf LOW, solange die LED leuchten soll. FMNetWeb hält den Break und sendet dazu laufend Nullbytes, damit der Pegel auch dann LOW bleibt, wenn der Adapter den Break wieder loslässt. Beim Blinken geht TXD in der Pause wieder auf HIGH. Ist der Adapter von der Einstellungsseite oder einer anderen Seite belegt, verbindet sich die Funkseite wieder, sobald er frei ist. Neu einstecken ist dafür nicht nötig.

DTR, RTS und TXD können eine LED schalten. Die Anode der LED hängt über 1 kΩ an 3,3 V, die Kathode an DTR, RTS oder TXD. Ohne Meldung liegt der Ausgang auf HIGH, die LED ist aus. Für jeden Ausgang gibt es zwei Auswahlen: Dauerleuchten und Blinken, jeweils Aus, PTT, Buddy spricht, Buddy mit zwei Sternen spricht, Monitor-TG aktiv, Sofort-Wechsel aktiv, SSTV aktiv, Stummgeschaltet, Buddy-Nachlauf, Suchlauf hält auf einer TG, Eigenes SSTV wird gesendet, SSTV-Töne stumm, Mikrofon stumm, Empfang auf der aktuellen TG, Funknetz verbunden oder Suchlauf an. Dauerleuchten zieht den Ausgang auf LOW, die LED leuchtet. Blinken wechselt etwa zweimal pro Sekunde zwischen LOW und HIGH. Ist die LED aus, gilt das Ereignis, das zuerst eintrifft. Kommt danach das andere Ereignis dazu, überschreibt es den aktuellen Zustand: Blinken wird zu Dauerlicht, Dauerlicht wird zu Blinken. Beginnen beide im selben Moment, gewinnt das Dauerleuchten. Endet eines von beiden, zeigt die LED wieder das Ereignis, das noch ansteht. PTT leuchtet, solange du sendest, also solange du SENDEN, die Leertaste oder die Hardware-Taste hältst oder antippst, und bleibt an, solange die Sendetaste eingerastet ist, bis du wieder entrastest. Sind bei Dauerleuchten noch höchstens 15 Sekunden der maximalen Sendezeit übrig, blinkt die PTT-LED statt zu leuchten. Ist die maximale Sendezeit 15 Sekunden oder kürzer, blinkt die PTT-LED während der ganzen eigenen Sendung. Nach dem Loslassen oder Entrasten ist sie wieder aus. Sofort-Wechsel ist das Häkchen Sofort in den Favoriten. SSTV aktiv heißt: auf TG 26599 oder 265990 sendet jemand anderes. Stummgeschaltet heißt: der Empfang ist stumm. Buddy-Nachlauf bleibt nach dem Ende einer Buddy-Sendung noch etwa 5 Sekunden an. Suchlauf hält auf einer TG, solange der Suchlauf dort stehen bleibt. Eigenes SSTV wird gesendet, solange diese Seite ein Bild überträgt. SSTV-Töne stumm und Mikrofon stumm gelten nur für diese beiden Stummschaltungen. Empfang auf der aktuellen TG leuchtet, solange dort jemand anderes spricht. Funknetz verbunden leuchtet, solange die Verbindung steht. Suchlauf an leuchtet, solange der Suchlauf eingeschaltet ist. Öffnest du eine Auswahl der Tasten oder LEDs und fährst mit der Maus über einen Eintrag, erklärt ein schmaler mehrzeiliger Hinweis, was diese Wahl genau tut. Die bisher gespeicherte Auswahl bleibt das Dauerleuchten. Fehlt die Blink-Auswahl, gilt sie als Aus. Der Lampenknopf neben jeder Auswahl schaltet die LED zum Prüfen ein oder aus, unabhängig von der gewählten Meldung. Beim Verlassen der Einstellungsseite geht der Test wieder aus.

1. Adapter per USB einstecken und FMNetWeb im Browser öffnen.
2. Einmal in die Seite klicken (Ton und Mikrofon freigeben).
3. In den Einstellungen unter „HW-PTT über Serial“ den Knopf „Verbinden“ drücken, den Adapter auswählen und zur Funkseite zurückkehren. Das ist nur einmal pro Browser nötig, danach verbindet er sich beim Einstecken selbst. „Verbindung trennen“ gibt den Adapter wieder frei.

In den Einstellungen zeigt der Status CTS, RSD, DCD und RI und ob die Taste gedrückt ist. Gesendet wird dort nichts. Ändert sich die angezeigte CTS-Zahl beim Brücken nach Masse nicht, meldet der Adapter diese Leitung nicht; dann RSD, DCD oder RI verwenden. Ist der Adapter von einem anderen Programm belegt, dieses vorher beenden.

**SSTV-Bilder senden und empfangen**

Oben gibt es zwei Reiter: "📻 Funk" und "📷 SSTV". SSTV läuft auf den beiden SSTV-TGs 26599 und 265990.

- Beim Öffnen von "📷 SSTV" wechselt FMNetWeb auf die gewählte SSTV-TG (beim ersten Mal 26599) und hält den Suchlauf an. Gehst du zurück auf "📻 Funk", kehrt es zur vorherigen TG zurück, und ein vorher laufender Suchlauf startet wieder. Das gilt auch, wenn du die Seite schließt.
- Zwei TGs: Oben in der Empfangskarte schaltest du zwischen TG 26599 und TG 265990 um. Die gewählte TG gilt für Empfang und Senden. Ist der automatische SSTV-Empfang eingeschaltet (Einstellungen, Vorgabe aus) und du hast länger als die eingestellte Wartezeit nicht selbst gesendet, wechselt FMNetWeb selbst auf die andere SSTV-TG, holt das Bild und kehrt danach zur gewählten TG zurück. Das gilt auch, wenn du gerade nicht in der SSTV-Ansicht bist. Hast du kürzlich selbst gesendet oder ist der automatische Empfang ausgeschaltet, erscheint stattdessen ein Hinweis mit einem Knopf zum Umschalten.
- Wird der Reiter "📷 SSTV" rot, dann heißt das, dass gerade jemand auf einer der beiden SSTV-TGs sendet, auch wenn du auf einer anderen TG bist. Fährst du mit der Maus darüber, steht dort das Rufzeichen.
- Empfang: Sendet jemand auf der gewählten TG ein Bild, baut es sich links (am Handy oben) Zeile für Zeile auf. Bist du gerade in der Funk-Ansicht auf einer SSTV-TG, erscheint ein Hinweis; antippen öffnet die SSTV-Ansicht. Den Modus erkennt FMNetWeb selbst am VIS-Vorspann (bei MP mit 16-Bit-VIS), du musst nichts einstellen. Zum Antworten stellt sich die Modusauswahl beim Senden automatisch auf den empfangenen Modus um (nicht während du selbst sendest und nicht, wenn der Modus für deine maximale Sendezeit zu lang ist). Schaltest du mitten in ein Bild hinein, wird der Rest trotzdem an der richtigen Stelle aufgebaut; der verpasste obere Teil bleibt schwarz. Das klappt für alle Modi, auch beim zweiten Bild im selben Durchgang und wenn der Sender mitten im Bild den Modus wechselt; ist die Lage unbekannt, wird der Rest am Ende unten ins Bild gesetzt. Gehen durch Paketverlust einzelne Zeilen verloren, werden die Lücken im Bild ausgebessert. Sendet jemand einen Modus, den FMNetWeb nicht kann, steht unter dem Bild z. B. "Modus nicht unterstützt: Martin M3 (VIS 32)".
- "SSTV-Töne stumm" (unter dem Empfangsbild): schaltet den Lautsprecher nur ab, solange ein SSTV-Signal läuft, vom VIS-Vorspann bis zum Bildende. Das gilt auch, wenn die SSTV-TGs gerade nur mitgehört werden, weil eine andere TG gewählt ist. Sprache auf den SSTV-TGs bleibt hörbar, das Bild wird trotzdem empfangen. Die Einstellung gilt für dieses Gerät und bleibt gespeichert.
- Senden: "Bild wählen", Modus wählen und "Senden" drücken. Die Modusliste ist nach Familie gruppiert (Tabelle unten) und die Wahl bleibt auf diesem Gerät gespeichert; voreingestellt ist Martin M1 mit knapp 2 Minuten, Robot36 dauert 37 Sekunden. Die Vorschau zeigt genau das Bild, das gesendet wird: auf das richtige Format zugeschnitten und, wenn eingeschaltet, mit deinem Rufzeichen oben links. Im Textfeld darunter kannst du zusätzlich einen kurzen Text eingeben (bis 40 Zeichen, z. B. "73 de DL1ABC · JO51"); er erscheint unten mittig im Bild und bleibt für die nächste Sendung gespeichert. Gesendet wird nur, wenn gerade niemand auf der gewählten TG spricht. "Abbrechen" beendet die Sendung sofort.
- Kamera: Neben "Bild wählen" gibt es "Kamera". Sie zeigt ein Live-Bild in der Sendevorschau; "Auslösen" hält es an, danach geht es weiter wie bei einem gewählten Bild (Rufzeichen, Text). Hat das Gerät mehrere Kameras, kannst du eine auswählen; die Wahl bleibt gespeichert. Es ist die Kamera des Geräts, auf dem der Browser läuft, und der Browser fragt dich vorher nach der Erlaubnis. Die Kamera wird nach "Auslösen", "Abbrechen", beim Verlassen der Ansicht und beim Sendestart wieder freigegeben. "Abbrechen" beendet die Live-Vorschau, ohne ein Bild aufzunehmen. Mögliche Meldungen: "Kamera nicht freigegeben" (Erlaubnis fehlt), "Keine Kamera gefunden", "Kamera nicht verfügbar" (z. B. von einem anderen Programm belegt).
- Lass den Bildschirm während des Sendens an und die Seite geöffnet.
- Galerie: Alle Geräte sehen dieselbe Galerie, denn die Bilder liegen auf dem Linux-PC, höchstens 200; danach fällt das älteste heraus. Bilder aus der früheren Galerie im Browser übernimmt FMNetWeb beim ersten Öffnen einmalig. Im Galerieblock stehen auf dem Handy die letzten 6 Bilder. Am Desktop und in der Tablet-Ansicht steht die Galerie in einer Zeile über die volle Breite, die Anzahl der Bilder richtet sich nach der Breite. Empfang und Senden sind dabei gleich hoch. Empfangene und eigene ("gesendet") sind dabei. Jedes Bild trägt die TG, auf der es kam, auch im Dateinamen. Antippen öffnet die Großansicht. Dort blätterst du mit den Knöpfen am Bildrand, den Pfeiltasten oder durch Wischen durch alle gespeicherten Bilder. Beim Wischen blendet das große Bild weich aus und das nächste ein. Unter dem Bild stehen die Kleinansichten. Geladen werden zuerst die Bilder um das aktuelle Bild, höchstens zehn auf einmal. Schiebst du die Leiste weiter, kommen die nächsten nach und nach dazu; weit entfernte Kleinansichten werden wieder entladen, damit der Browser auch bei vielen Bildern flüssig bleibt. Mit dem Finger schiebst du die Leiste hin und her. Das gerade große Bild ist umrahmt, ein Tipp darauf springt dorthin. Hat das Bild mehr Pixel als in die Großansicht passen, vergrößert ein Tipp darauf die Ansicht; dann kannst du das Bild verschieben und mit einem weiteren Tipp wieder verkleinern. In der kleinen Großansicht greifen Blättern und Wischen wieder. "Speichern" lädt das Bild herunter, "Löschen" entfernt es vom Linux-PC.
- Ist die maximale Sendezeit in den Einstellungen kürzer als ein Bild, ist dieser Modus gesperrt. Die Dauern in der Tabelle gelten mit VIS-Vorspann.
- EasyPal (digitale Bildübertragung): siehe „EasyPal (HamDRM)“ weiter unten.

**Unterstützte Modi** (Empfang und Senden, analog; EasyPal siehe unten):

| Familie | Modus | Auflösung | Dauer |
|---|---|---|---|
| Robot | Robot36 | 320×240 | 37 s |
| Robot | Robot72 | 320×240 | 1 min 13 s |
| Robot | Robot24 | 160×120 | 25 s |
| Schwarzweiß | B/W 8 | 160×120 | 9 s |
| Schwarzweiß | B/W 12 | 160×120 | 13 s |
| Martin | Martin M1 | 320×256 | 1 min 55 s |
| Martin | Martin M2 | 320×256 | 59 s |
| Scottie | Scottie S1 | 320×256 | 1 min 51 s |
| Scottie | Scottie S2 | 320×256 | 1 min 12 s |
| Scottie | Scottie DX | 320×256 | 4 min 30 s |
| PD | PD50 | 320×256 | 51 s |
| PD | PD90 | 320×256 | 1 min 31 s |
| PD | PD120 | 640×496 | 2 min 07 s |
| PD | PD160 | 512×400 | 2 min 42 s |
| PD | PD180 | 640×496 | 3 min 08 s |
| PD | PD240 | 640×496 | 4 min 09 s |
| PD | PD290 | 800×616 | 4 min 50 s |
| Pasokon | Pasokon P3 | 640×496 | 3 min 24 s |
| Pasokon | Pasokon P5 | 640×496 | 5 min 05 s |
| Pasokon | Pasokon P7 | 640×496 | 6 min 47 s |
| MP | MP73 | 320×256 | 1 min 14 s |
| MP | MP115 | 320×256 | 1 min 57 s |
| MP | MP140 | 320×256 | 2 min 21 s |
| MP | MP175 | 320×256 | 2 min 57 s |

![SSTV-Ansicht am PC: links Empfang mit TG-Umschalter, rechts Senden mit Vorschau, Kamera und Modusliste, darunter die Galerie](docs/img/fmnetweb-pc-sstv.png)  
*SSTV-Ansicht: links der Empfang mit TG-Umschalter, ein Bild baut sich gerade auf; rechts das Senden mit Vorschau, "Bild wählen", "Kamera" und Modusliste.*

**EasyPal (HamDRM)**

EasyPal überträgt ein Bild nicht als Ton-Zeilen, sondern als Datei in einem digitalen Signal (HamDRM). FMNetWeb empfängt und sendet es nur auf den SSTV-TGs 26599 und 265990, genau wie die analogen Modi; auf anderen TGs wird EasyPal weder gesendet noch empfangen. Es soll mit EasyPal, QSSTV und der FM-Funknetz-App zusammenarbeiten (Prüfung steht noch aus, siehe „Bekannte Grenzen“).

- Empfang: läuft automatisch, du musst nichts einstellen. Erkennt FMNetWeb ein EasyPal-Signal, erscheint statt des analogen Bildes die Karte „EasyPal“. Sie zeigt das Rufzeichen, das Profil der Gegenstation (z. B. „B · 2,5 kHz · 16-QAM“), die Signalgüte in dB und den Fortschritt als „Segmente x/N“. Das fertige Bild landet in der Galerie. Zum Antworten stellt sich das Senden automatisch auf EasyPal mit Modus und QAM der Gegenstation um; den Fehlerschutz (RS) überträgt das Signal nicht, er bleibt wie eingestellt. Bist du in der Funk-Ansicht auf einer SSTV-TG, wird das Bild ebenfalls empfangen und ein Hinweis „EasyPal-Bild von … kommt an“ erscheint; antippen öffnet die SSTV-Ansicht.
- Späteinstieg: Schaltest du mitten in eine Sendung hinein, sammelt FMNetWeb die Segmente ab da. Hat die Gegenstation mit Fehlerschutz (RS1 bis RS4) gesendet, wird das Bild trotzdem vollständig, solange nicht zu viel fehlt (bei RS2 bis etwa ein Fünftel der Segmente). Ohne Fehlerschutz braucht es alle Segmente. Reicht es nicht, steht in der Statuszeile „EasyPal-Bild unvollständig (x/N Segmente)“; ein Teilbild wird nicht gezeigt und es gibt keinen Galerie-Eintrag. Ein Bild, das schon empfangen wurde, meldet die Statuszeile mit „Bild schon empfangen“.
- Bildformate beim Empfang: JPEG und JPEG 2000 (JP2 und J2K).
- Senden: In der Modusliste steht unter der Gruppe „Digital“ der Eintrag „EasyPal“. Darunter erscheint ein kleines Profilfeld:
  - Modus (A, B, E), QAM („4-QAM (robust)“, 16-QAM) und Fehlerschutz (keine, RS1 bis RS4). Voreinstellung: B · 2,5 kHz · 16-QAM · High · lang · RS2. Bandbreite 2,5 kHz, Schutz High und langer Interleaver sind fest.
  - Bild: 320×240 (Voreinstellung) oder 640×496.
  - Zieldauer: 60, 90, 120 oder 180 s, voreingestellt 90 s. FMNetWeb wählt die JPEG-Qualität so, dass die Sendung nicht länger dauert. Die Zieldauer wirkt höchstens bis zur maximalen Sendezeit der Station minus 5 Sekunden.
  - Die Statuszeile zeigt Profil, Dauer und Dateigröße, z. B. „EasyPal · B · 16-QAM · RS2 · ~1:30 · 15,3 kB“. Passt das Bild nicht in die Zieldauer, steht dort der Grund, und „Senden“ bleibt gesperrt.
  - Nach „Senden“ kodiert FMNetWeb zuerst das Bild („Kodiere EasyPal …“), erst danach geht die Sendung los.
  - Die Wahl bleibt auf diesem Gerät gespeichert. Rufzeichen, Text und Kamera funktionieren wie bei den analogen Modi.
  - Tipp: Bei schwachen Wegen 4-QAM (robust) mit 180 s Zieldauer wählen. Den Ton kodiert SvxLink mit seinen Standardeinstellungen; ob 16-QAM darüber zuverlässig durchkommt, wird noch geprüft; 64-QAM kam nicht zuverlässig an und wird deshalb nicht mehr angeboten. Im Zweifel 4-QAM wählen.
- „SSTV-Töne stumm“ gilt auch für EasyPal, solange ein EasyPal-Signal empfangen wird.

**Bekannte Grenzen von EasyPal**

- Kein BSR (Nachfrage nach fehlenden Segmenten) und kein „FIX“-Nachsenden.
- Kein Hybrid-Modus (Bild über einen Internet-Server). Solche Sendungen meldet die Statuszeile mit „EasyPal-Hybrid wird nicht unterstützt“.
- Kein Teilbild, wenn zu wenige Segmente angekommen sind.
- Ob echtes EasyPal und QSSTV unsere Sendungen lesen und umgekehrt, ist noch nicht bestätigt. Die gemeinsame Prüfung steht noch aus (Prüfliste `docs/EASYPAL-PRUEFUNG.md` im Quelltext des Projekts).
- Auf langsamen Handys kann das Kodieren vor dem Senden einige Sekunden dauern.

**Für Experten: Rohmitschnitt (`sstv_capture`)**

Für die Fehlersuche kann die Station alles, was sie auf den SSTV-TGs empfängt, als WAV-Datei mitschneiden (16 kHz, mono). Einen Schalter in der Oberfläche gibt es dafür nicht. In `/etc/fmnetweb/config.json` `"sstv_capture": true` eintragen und den Dienst neu starten (`sudo systemctl restart fmnetweb`); der Wert wird nur beim Start gelesen. Die Dateien liegen in `/var/lib/fmnetweb/capture/`, eine je Durchgang, höchstens 20 Dateien und 200 MB; die älteste wird zuerst gelöscht. Mitgeschnitten wird nur der Empfang, nichts wird gesendet. Zum Abschalten wieder `false` eintragen und neu starten.

**Echotest:** Teste immer auf TG 9990 (Echotest) oder TG 20 (Test Area), niemals auf TG 262. Auf TG 9990 sprichst du kurz und bekommst deine Sendung zurückgespielt. In den Einstellungen hältst du dafür den Knopf "Echotest (TG 9990)" gedrückt. Die Seite bleibt offen, sendet auf TG 9990 und spielt das Echo zurück. So kannst du Lautstärke, Filter und Equalizer direkt hören.

Bitte beachte beim Senden die Regeln des Funknetzes und deine Amateurfunk-Lizenz.

## 8. Fehlerbehebung

**"Verbindung ausgeschaltet"**
Jemand hat die Verbindung mit dem Ein/Aus-Knopf (⏻) neben dem Zahnrad getrennt. Den Knopf einmal antippen, dann meldet sich FMNetWeb wieder an.

**"Anmeldung abgelehnt"**
Rufzeichen oder Reflektor-Passwort (AUTH_KEY) stimmen nicht. In den Einstellungen prüfen, Groß- und Kleinschreibung beachten und das Rufzeichen mit Zusatz eintragen.

**"SvxLink ist nicht installiert"**
SvxLink fehlt oder der Bau ist fehlgeschlagen. Den Installer noch einmal ausführen (`sudo bash install.sh`) und bei Fehlern `/var/log/fmnetweb-svxlink-build.log` ansehen.

**"bereits angemeldet"**
Das Rufzeichen wird gerade von einem anderen Gerät oder Hotspot benutzt. Ein eigenes Rufzeichen mit Zusatz verwenden (zum Beispiel -App), das sonst nirgends läuft. Nach dem Trennen des anderen Geräts dauert es manchmal eine Minute, bis es wieder frei ist.

**Mikrofon gesperrt**
Der Browser hat das Mikrofon verweigert. Auf das Schloss in der Adressleiste tippen, Mikrofon auf "Zulassen" stellen und die Seite neu laden. Auf dem iPhone: Einstellungen, Safari, Mikrofon. Das Mikrofon geht nur über https.

**Kein Ton**
Ist in der Kopfzeile 🔇 zu sehen, einmal in die Seite tippen. In Chrome oder Edge hilft die Website-Einstellung "Ton: Zulassen". Lautstärke in den Einstellungen unter "Ton" und am Gerät prüfen, Stumm-Schalter am iPhone beachten.

**Ton hakt**
Den Empfangspuffer in den Einstellungen erhöhen (zum Beispiel auf 300 bis 500 ms). Das WLAN prüfen: Der Linux-PC sollte guten Empfang haben, besser per LAN-Kabel angeschlossen sein.

**Port belegt**
Läuft auf Port 443 schon ein anderes Programm, weicht der Installer auf 8443 aus oder fragt nach. Einen bestimmten Port wählst du so:

```
sudo bash install.sh --port 8443
```

**APRS-Anmeldung klappt nicht**
Als APRS-Rufzeichen eines mit gültiger SSID (-1 bis -15) verwenden, nicht den App-Zusatz.

**Logs ansehen**

```
journalctl -u fmnetweb -f
```

Die Meldungen von SvxLink stehen dort ebenfalls, mit „svxlink:“ davor.

Dienst neu starten: `sudo systemctl restart fmnetweb`

## 9. Update und Deinstallation

**Update-Prüfung:** FMNetWeb fragt beim Start des Geräts und danach einmal täglich bei df6ax.de nach, ob es eine neue Version gibt. Installiert wird dabei nichts.

**Update installieren:** Ist eine neue Version da, zeigt die Hauptseite einen kleinen Punkt am Zahnrad. Unter **Einstellungen → Über FMNetWeb** steht dann „Update verfügbar: …“. Ein Klick auf **Update installieren** zeigt zuerst, was neu ist. Nach der Bestätigung wird das Paket geladen, seine Prüfsumme geprüft und das Update installiert. Der Dienst startet dabei neu, laufende Verbindungen werden kurz getrennt; danach lädt die Seite von selbst neu. Die Änderungen der installierten Version stehen jederzeit unter **Was ist neu?** (klappt nach einem Update einmal von selbst auf). Mit **Nach Update suchen** lässt sich jederzeit sofort prüfen.

Beim ersten Update auf Version 2 wird SvxLink einmal gebaut. Das dauert auf einem Linux-PC oder einem Raspberry Pi 3, 4 oder 5 etwa 20 bis 40 Minuten, auf einem kleinen Pi mit wenig Arbeitsspeicher auch mehrere Stunden. So lange läuft die alte Version weiter. Enthält das installierte SvxLink noch die alten Sprachfilter bei 300 Hz und um 5 kHz, baut das Update SvxLink neu und ersetzt die bisherige Programmdatei. Ein vorhandener Baustand bleibt dabei erhalten, deshalb werden nur die geänderten Dateien neu übersetzt. Auf einem Raspberry Pi 3 dauert das etwa eine Minute; nur wenn der Baustand fehlt, wird alles neu gebaut. Ist die Fassung ohne diese Filter schon vorhanden, entfällt der Bau. Programm und Server-Zertifikat werden erneuert, deine Einstellungen und das Zertifikat der Zertifikats-Stelle bleiben erhalten (iPhones müssen das Profil nicht neu laden). Schlägt ein Update fehl (z. B. falsche Prüfsumme), läuft die alte Version weiter und die Seite zeigt den Fehler. Der Neubau kann auf kleinen Geräten Stunden dauern. Bitte so lange nicht ausschalten, auch wenn die Seite „Keine Rückmeldung vom Update-Dienst“ meldet. Einzelheiten stehen in `/var/log/fmnetweb-update.log`.

**Was übertragen wird:** Bei der Update-Prüfung übermittelt FMNetWeb an df6ax.de die Softwareversion, eine anonyme Geräte-ID (ein Prüfwert, aus dem sich das Gerät nicht ablesen lässt) und – sofern nicht abgeschaltet – das Rufzeichen. Das dient nur der Übersicht, wie viele Installationen welche Version nutzen. Das Rufzeichen lässt sich unter **Einstellungen → Über FMNetWeb** mit „Rufzeichen bei der Update-Prüfung mitsenden“ abschalten.

**Update von Hand:** Alternativ den Installer noch einmal ausführen – er holt ebenfalls die neueste Version:

```
wget https://df6ax.de/fmnetweb/install.sh
sudo bash install.sh
```

**Deinstallation:** Entfernt Dienst, Update-Prüfung, Programm, Einstellungen und Zertifikate:

```
sudo bash install.sh --uninstall
```

Installierte Systempakete bleiben erhalten.

## 10. Lizenz und Autor

Autoren von FMNetWeb sind Frank, DF6AX (Lamspringe) und Jörg, DK8DE. Webseite: https://df6ax.de, Projekt-Download: https://df6ax.de/fmnetweb/

Von Jan stammen die Farb-Skins, die Favoritenverwaltung mit „TG Speicher“, die eigenen TG-Namen, der automatische Wechsel zu Buddys und Favoriten, die Tonfilter, die gemeinsame SSTV-Galerie mit Empfang ohne Browser, die Tablet-Ansicht, die Audio-API, Systemüberwachung, Netzwerk und Herunterfahren in den Einstellungen sowie EQ, Noise Gate und Kompressor, die Hardware-Tasten über USB-Seriell, die Tastenkürzel, die Gesprächsaufnahmen und das Auge in der Buddy-Liste. Vielen Dank!

Copyright (C) 2026 Frank, DF6AX (https://df6ax.de)

FMNetWeb ist freie Software. Sie darf frei kopiert, weitergegeben und verändert werden – nach den Bedingungen der GNU General Public License Version 2 oder (nach Wahl) einer späteren Version. Wer eine veränderte Fassung weitergibt, muss sie ebenfalls unter dieser Lizenz und mit Quelltext weitergeben. Die Software wird ohne jede Gewährleistung bereitgestellt.

Den vollständigen Lizenztext enthalten die Datei LICENSE im Programmpaket und die Seite „Lizenztext“ in den Einstellungen der Weboberfläche.

**Amateurfunk-Hinweis:** Senden über das FM-Funknetz ist nur mit gültiger Amateurfunk-Zulassung und eigenem Zugang erlaubt.

Die Verbindung zum FM-Funknetz hält SvxLink von Tobias Blomberg, SM0SVX (https://github.com/sm0svx/svxlink, GPL). FMNetWeb startet es als eigenen Prozess. Für den Browser-Ton sind die festen Sprachfilter entfernt.

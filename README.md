# FMNetWeb – FM-Funknetz im Browser

FMNetWeb bringt das [FM-Funknetz](https://fm-funknetz.de) in den Browser: Am Handy, Tablet oder PC mithören, die Sprechgruppe (TG) wählen und selbst senden. Es läuft als kleiner Dienst auf einem Raspberry Pi, Linux-PC oder NAS im eigenen Netz. Eine App oder ein Hotspot ist nicht nötig.

**Einmal installieren, mit allen Geräten nutzen:** Eine einzige Installation genügt. Handy, Tablet und PC öffnen im Heimnetz dieselbe Adresse und sind gleichzeitig verbunden.

Die Verbindung zum Funknetz hält [SvxLink](https://github.com/sm0svx/svxlink) 24.02. Für den Browser-Ton sind die festen Sprachfilter entfernt. FMNetWeb startet es und ist die Bedienoberfläche dazu.

![Hauptseite am PC: links Display mit TG 262, Historie, TG-Tasten und SENDEN, rechts Scanner, „Jetzt aktiv“ und „Zuletzt gehört“](docs/img/fmnetweb-pc-funk.png)

## Eine Installation, mehrere Geräte

![Zwei Geräte an derselben Station: links sendet das Handy, rechts zeigt der PC zur selben Zeit „SENDET · anderes Gerät“](docs/img/fmnetweb-mehrere-geraete.png)

- **Eine Station:** Im FM-Funknetz erscheint nur ein Rufzeichen, egal wie viele Geräte verbunden sind
- **Gemeinsamer Stand:** Sprechgruppe, Favoriten und Suchlauf gelten für alle Geräte
- **Senden:** Es sendet immer nur ein Gerät, die anderen zeigen so lange „SENDET · anderes Gerät“
- **Immer bereit:** Die Station bleibt angemeldet, auch wenn kein Browser offen ist

## Funktionen

- **Hören und Senden** direkt im Browser, gesendet wird nur bei gedrückter Taste (kein VOX)
- **Live-Übersicht:** „Jetzt aktiv“, „Zuletzt gehört“ und die Stationen, die gerade auf der eigenen TG eingestellt sind
- **Suchlauf und Scanner:** Wasserfall über alle Talkgroups des Netzes
- **Favoriten und Buddys** mit Hinweis, wenn ein Buddy auf einer anderen TG spricht, auf Wunsch mit automatischem Wechsel
- **SSTV** senden und empfangen: Robot, Martin, Scottie, PD, Pasokon, MP und Schwarzweiß, auf Wunsch mit Kamera und mit gemeinsamer Galerie für alle Geräte
- **EasyPal (HamDRM):** digitale Bildübertragung. Das Zusammenspiel mit EasyPal und QSSTV ist noch nicht bestätigt
- **Icom RC-28** als Bedienteil am PC (Chrome, Edge, Opera, Vivaldi)
- **Hardware-Tasten** über USB-Seriell-Adapter am PC: PTT, Suchlauf, TG-Sprünge, Stummschalten, Lautstärke, Aufnahme (Chrome, Edge, Opera, Vivaldi)
- **Gesprächsaufnahmen** der aktuellen TG als MP3: anhören, herunterladen, senden
- **Sendeton:** Hochpass, Tiefpass, 5-Band-EQ, Noise Gate und Kompressor, Bitrate wählbar
- **APRS-Positionsmeldung**, standardmäßig aus
- **Audio-API** (TCP) für andere Programme, standardmäßig aus
- **Acht Farb-Skins** und Tablet-Ansicht
- Oberfläche auf **Deutsch und Englisch**

| Am Handy | SSTV |
|:---:|:---:|
| <img src="docs/img/fmnetweb-handy-funk.png" alt="Hauptseite auf dem Handy" width="260"> | <img src="docs/img/fmnetweb-pc-sstv.png" alt="SSTV-Ansicht: links Empfang, rechts Senden mit Vorschau" width="520"> |

*Die Rufzeichen in den Funk-Ansichten sind Beispieldaten.*

## Voraussetzungen

- Raspberry Pi 3, 4 oder 5, ein Linux-PC oder ein NAS mit Debian oder Ubuntu und systemd, etwa 2 GB freier Speicher
- NAS: direkt nur mit Debian als Unterbau, z. B. OpenMediaVault. Auf Geräten mit eigenem Herstellersystem (z. B. Synology, QNAP) in einer virtuellen Maschine mit Debian, sofern das Modell das unterstützt
- Amateurfunk-Zulassung und ein eigenes Rufzeichen mit Zusatz, z. B. `DL1ABC-App`
- Reflektor-Passwort (AUTH_KEY) für das FM-Funknetz, erhältlich über ein Ticket unter ticket.fm-funknetz.de

## Installation

```bash
wget https://df6ax.de/fmnetweb/install.sh
sudo bash install.sh
```

Der Installer fragt nach Rufzeichen und Reflektor-Passwort, baut SvxLink aus dem Originalcode und richtet den Dienst ein. Auf einem Raspberry Pi 3, 4 oder 5 dauert das beim ersten Mal etwa 20 bis 40 Minuten, auf einem kleinen Pi mit wenig Arbeitsspeicher auch mehrere Stunden. Am Ende zeigt er die Adresse der Oberfläche an.

> **Wichtig:** Die Oberfläche ist zunächst ohne Passwort erreichbar. Wer sie in deinem Netz öffnen kann, kann unter deinem Rufzeichen senden. Nutzen auch andere dein Netz, setze in den Einstellungen ein Web-Passwort.

Zum Testen bitte TG 9990 (Echotest) oder TG 20 (Test Area) benutzen, nicht TG 262.

## Anleitung

Einrichtung, Bedienung, Fehlerbehebung und Updates stehen in der **[Anleitung](ANLEITUNG.md)** ([PDF](docs/anleitung.pdf)). Die TCP-Schnittstelle für TG und Audiostream ist in **[docs/AUDIO-API.md](docs/AUDIO-API.md)** beschrieben.

**Datenschutz:** Bei der täglichen Update-Prüfung überträgt FMNetWeb die Softwareversion, eine anonyme Geräte-ID und das Rufzeichen an df6ax.de. Das Rufzeichen lässt sich in den Einstellungen abschalten.

## Entwicklung

Python-Dienst mit aiohttp, Oberfläche in JavaScript ohne Framework. Der Entwicklungsserver simuliert das Funknetz, es wird nichts gesendet:

```bash
pip install -r requirements-dev.txt
python tools/devserver.py    # https://127.0.0.1:8443, Passwort: test
python -m pytest
```

Vor Änderungen bitte [`docs/ENTWICKLUNG.md`](docs/ENTWICKLUNG.md) lesen. Wichtigste Regel: Die Tonverarbeitung im Browser muss auf einem Raspberry Pi 3 in Echtzeit laufen.

| Ordner | Inhalt |
|---|---|
| `fmnetweb/` | Dienst und Weboberfläche |
| `install/` | Installer, Update und systemd-Units |
| `tests/`, `tools/` | Tests und Werkzeuge |

## Autoren

- Frank, DF6AX ([df6ax.de](https://df6ax.de))
- Jörg, DK8DE: Farb-Skins, Favoritenverwaltung und eigene TG-Namen, Tonfilter, EQ und Dynamik, Hardware-Tasten, Gesprächsaufnahmen, SSTV-Galerie, Audio-API

## Lizenz

Copyright (C) 2026 Frank, DF6AX ([df6ax.de](https://df6ax.de))

FMNetWeb ist freie Software unter der [GPL-2.0-or-later](LICENSE), ohne jede Gewährleistung. Hinweise zu enthaltenem Fremdcode stehen in [COPYRIGHT](COPYRIGHT).

Senden über das FM-Funknetz ist nur mit gültiger Amateurfunk-Zulassung und eigenem Zugang erlaubt.

# FMNetWeb – FM-Funknetz im Browser

FMNetWeb bringt das [FM-Funknetz](https://fm-funknetz.de) in den Browser: Am Handy, Tablet oder PC mithören, die Sprechgruppe (TG) wählen und selbst senden. Es läuft als kleiner Dienst auf einem Raspberry Pi oder Linux-PC im eigenen Netz. Eine App oder ein Hotspot ist nicht nötig.

Die Verbindung zum Funknetz hält das unveränderte [SvxLink](https://github.com/sm0svx/svxlink) 24.02. FMNetWeb startet es und ist die Bedienoberfläche dazu.

![Hauptseite am PC: links Display mit TG 262, Historie, TG-Tasten und SENDEN, rechts „Jetzt aktiv“, Buddy-Hinweis und „Zuletzt gehört“](docs/img/fmnetweb-pc-funk.png)

## Funktionen

- **Hören und Senden** direkt im Browser, gesendet wird nur bei gedrückter Taste (kein VOX)
- **Live-Übersicht:** „Jetzt aktiv“, „Zuletzt gehört“ und die Stationen, die gerade auf der eigenen TG eingestellt sind
- **Suchlauf und Scanner:** Wasserfall über alle Talkgroups des Netzes
- **Favoriten und Buddys** mit Hinweis, wenn ein Buddy auf einer anderen TG spricht
- **SSTV** senden und empfangen: Robot, Martin, Scottie, PD, Pasokon, MP und Schwarzweiß, auf Wunsch mit Kamera
- **EasyPal (HamDRM):** digitale Bildübertragung. Das Zusammenspiel mit EasyPal und QSSTV ist noch nicht bestätigt
- **Icom RC-28** als Bedienteil am PC (Chrome, Edge, Opera, Vivaldi)
- **APRS-Positionsmeldung**, standardmäßig aus
- Oberfläche auf **Deutsch und Englisch**

| Am Handy | SSTV |
|:---:|:---:|
| <img src="docs/img/fmnetweb-handy-funk.png" alt="Hauptseite auf dem Handy" width="260"> | <img src="docs/img/fmnetweb-pc-sstv.png" alt="SSTV-Ansicht: links Empfang, rechts Senden mit Vorschau" width="520"> |

*Die Rufzeichen in den Funk-Ansichten sind Beispieldaten. Die aktuelle Version kann etwas anders aussehen.*

## Voraussetzungen

- Raspberry Pi 3, 4 oder 5 oder ein Linux-PC mit Debian oder Ubuntu, etwa 2 GB freier Speicher
- Amateurfunk-Zulassung und ein eigenes Rufzeichen mit Zusatz, z. B. `DL1ABC-App`
- Reflektor-Passwort (AUTH_KEY) für das FM-Funknetz, erhältlich über ein Ticket unter ticket.fm-funknetz.de

## Installation

```bash
wget https://df6ax.de/fmnetweb/install.sh
sudo bash install.sh
```

Der Installer fragt nach Rufzeichen und Reflektor-Passwort, baut SvxLink aus dem Originalcode und richtet den Dienst ein. Auf einem Raspberry Pi dauert das beim ersten Mal etwa 20 bis 40 Minuten. Am Ende zeigt er die Adresse der Oberfläche an.

> **Wichtig:** Die Oberfläche ist zunächst ohne Passwort erreichbar. Wer sie in deinem Netz öffnen kann, kann unter deinem Rufzeichen senden. Nutzen auch andere dein Netz, setze in den Einstellungen ein Web-Passwort.

Zum Testen bitte TG 9990 (Echotest) oder TG 20 (Test Area) benutzen, nicht TG 262.

## Anleitung

Einrichtung, Bedienung, Fehlerbehebung und Updates stehen in der **[Anleitung](ANLEITUNG.md)** ([PDF](docs/anleitung.pdf)). Welche Server und Ports benutzt werden, beschreibt [Server und Protokolle](docs/SERVER-UND-PROTOKOLLE.md).

**Datenschutz:** Bei der täglichen Update-Prüfung überträgt FMNetWeb die Softwareversion, eine anonyme Geräte-ID und das Rufzeichen an df6ax.de. Das Rufzeichen lässt sich in den Einstellungen abschalten.

## Entwicklung

Python-Dienst mit aiohttp, Oberfläche in JavaScript ohne Framework. Der Entwicklungsserver simuliert das Funknetz, es wird nichts gesendet:

```bash
pip install -r requirements-dev.txt
python tools/devserver.py    # https://127.0.0.1:8443, Passwort: test
python -m pytest
```

| Ordner | Inhalt |
|---|---|
| `fmnetweb/` | Dienst und Weboberfläche |
| `install/` | Installer, Update und systemd-Units |
| `server/` | Status-Server für einen eigenen Reflektor |
| `tests/`, `tools/` | Tests und Werkzeuge |

## Lizenz

Copyright (C) 2026 Frank, DF6AX ([df6ax.de](https://df6ax.de))

FMNetWeb ist freie Software unter der [GPL-2.0-or-later](LICENSE), ohne jede Gewährleistung. Hinweise zu enthaltenem Fremdcode stehen in [COPYRIGHT](COPYRIGHT).

Senden über das FM-Funknetz ist nur mit gültiger Amateurfunk-Zulassung und eigenem Zugang erlaubt.

# Audio-API

FMNetWeb kann eine TCP-Schnittstelle öffnen. Darüber fragt andere Software im Netz die aktuelle Talkgroup ab, setzt sie und holt den Empfangston. Senden geht, solange die Schnittstelle die Sendetaste hält.

FMNetWeb meldet sich mit einem Rufzeichen am Reflektor an. Gehört wird nur die gerade gewählte Talkgroup. Monitor-Talkgroups melden, wer spricht, liefern aber keinen Ton. Zwei Talkgroups gleichzeitig hören würde eine zweite Anmeldung mit zweitem Rufzeichen brauchen.

Deshalb teilen die lokale Oberfläche und die API dieselbe Anmeldung und dieselbe Talkgroup. Setzt die API die Talkgroup, wechselt auch die Oberfläche, und umgekehrt.

## Einschalten

Die Schnittstelle ist zunächst aus, damit bestehende Installationen keinen neuen Port öffnen.

In den Einstellungen, Abschnitt **Audio-API**:

- **TCP-Schnittstelle für andere Software einschalten**
- **API-Port (TCP)**, Vorgabe 4242
- **API mit dem Web-Passwort schützen** (Vorgabe an)

Die Portänderung startet nur den TCP-Listener neu, nicht die Weboberfläche.

Ist ein Web-Passwort gesetzt, muss die Verbindung dasselbe Passwort schicken. Nach drei falschen Passwörtern trennt FMNetWeb die Verbindung. Wer das nicht möchte, schaltet die Option aus. **Ohne Web-Passwort oder mit ausgeschalteter Option kann jeder im lokalen Netz unter deinem Rufzeichen senden.** Gleichzeitig sind höchstens acht Verbindungen möglich.

## Rahmen

Jede Nachricht hat einen 5-Byte-Kopf und danach die Nutzdaten:

| Bytes | Inhalt |
| --- | --- |
| 1 | Typ: `1` JSON in UTF-8, `2` Audio |
| 4 | Länge der Nutzdaten, 32 Bit, big-endian |

JSON-Nachrichten sind Befehle und Antworten. Audioblöcke sind 20 ms lang.

Nach dem Verbinden schickt FMNetWeb eine JSON-Nachricht `hello` mit Talkgroup, Sprecher, Codec und ob ein Passwort nötig ist.

## Befehle

Befehle sind JSON-Objekte mit `cmd`. Antworten haben `type` `ok`, `error` oder `hello`.

| Befehl | Wirkung |
| --- | --- |
| `{"cmd":"auth","password":"..."}` | Passwort prüfen, falls verlangt |
| `{"cmd":"get_tg"}` | aktuelle Talkgroup lesen |
| `{"cmd":"set_tg","tg":262}` | Talkgroup setzen |
| `{"cmd":"codec","codec":"pcm"}` | Tonformat, `pcm` oder `opus` |
| `{"cmd":"rx","on":true}` | Empfangsstrom ein- oder ausschalten |
| `{"cmd":"ptt","on":true}` | Sendetaste halten oder loslassen |

Solange ein Passwort verlangt wird und noch nicht bestätigt ist, nimmt FMNetWeb nur `auth` an.

`get_tg` und `set_tg` antworten mit Talkgroup, Name, Sprecher und Verbindungszustand.

## Ton

Vorgabe ist PCM: 16 kHz, 16 Bit, mono, little-endian. Ein Block sind 20 ms, also 640 Bytes. Das ist dasselbe Format wie intern in FMNetWeb.

Mit `codec` und `opus` schaltet die Verbindung auf Opus um. Jeder Audioblock ist dann ein Opus-Paket für 20 ms. Fehlt libopus, lehnt FMNetWeb die Umschaltung ab.

Empfang: Nach `rx` mit `on` true schickt FMNetWeb Typ-2-Blöcke, sobald auf der gewählten Talkgroup gesprochen wird. Während der eigenen Sendung kommt kein Empfangston.

Senden: `ptt` mit `on` true, dann Typ-2-Blöcke im gewählten Codec, danach `ptt` mit `on` false. Ohne weiteren Ton endet die Sendung über den bestehenden Sendeschutz, nach einer Sekunde ohne Audio oder nach der eingestellten maximalen Sendezeit.

Senden setzt eine Amateurfunkzulassung voraus und darf nur auf einer Talkgroup erfolgen, auf der du senden darfst.

## SSTV und zweiter Sender

Läuft gerade der automatische SSTV-Empfang, bricht ein eingeschalteter API-Empfang oder eine API-Sendung diesen Wechsel ab und stellt die vorherige Talkgroup wieder her. Solange der API-Stream aktiv ist, schaltet SSTV nicht selbst um.

Es sendet weiter nur einer zugleich. Hält die lokale Sendetaste oder eine andere API-Verbindung, wird die zweite Sendung abgelehnt.

## Beispiele

Die Beispiele verbinden, lesen und setzen die Talkgroup und schreiben den Empfangston. Eine Sendung steht nur als Ablauf da.

```python
import json
import socket
import struct

HEAD = struct.Struct("!BI")

def send_json(sock, msg):
    raw = json.dumps(msg).encode("utf-8")
    sock.sendall(HEAD.pack(1, len(raw)) + raw)

def read_frame(sock):
    head = sock.recv(5)
    while len(head) < 5:
        head += sock.recv(5 - len(head))
    kind, size = HEAD.unpack(head)
    data = b""
    while len(data) < size:
        data += sock.recv(size - len(data))
    return kind, data

sock = socket.create_connection(("192.168.0.40", 4242))
kind, data = read_frame(sock)
print(json.loads(data))  # hello mit aktueller TG

# Nur wenn die API das Web-Passwort verlangt:
# send_json(sock, {"cmd": "auth", "password": "geheim"})
# print(json.loads(read_frame(sock)[1]))

send_json(sock, {"cmd": "get_tg"})
print(json.loads(read_frame(sock)[1]))

send_json(sock, {"cmd": "set_tg", "tg": 20})
print(json.loads(read_frame(sock)[1]))

send_json(sock, {"cmd": "rx", "on": True})
print(json.loads(read_frame(sock)[1]))

with open("empfang.pcm", "wb") as out:
    for _ in range(50):  # etwa eine Sekunde, sobald gesprochen wird
        kind, data = read_frame(sock)
        if kind == 2:
            out.write(data)  # 640 Bytes PCM, 16 kHz, 16 Bit, mono
```

`empfang.pcm` lässt sich später mit einem Abspielprogramm öffnen, das rohes PCM liest, zum Beispiel:

```bash
ffplay -f s16le -ar 16000 -ac 1 empfang.pcm
```

Ablauf einer Sendung, nur mit Amateurfunkzulassung:

1. Verbinden und, falls nötig, `auth` schicken.
2. `set_tg` auf die gewünschte Talkgroup.
3. Optional `codec` auf `opus`.
4. `{"cmd":"ptt","on":true}` schicken und die Antwort abwarten.
5. Alle 20 ms einen Audioblock als Typ 2 schicken: 640 Bytes PCM oder ein Opus-Paket.
6. `{"cmd":"ptt","on":false}` schicken.

Ohne Blöcke beendet der Sendeschutz die Sendung von selbst.

# BLE Reverse Engineering — DJI Osmo Mobile 6

**Datum:** 2026-12-15
**Plattform:** Windows 11 Home 10.0.26300, Python 3.13.14, bleak 3.1.0
**Zweck:** Interoperabilität — eigene App soll Zoomrad und Tasten des eigenen Gimbals auswerten.
**Status:** Alle Bedienelemente dekodiert. Joystick, M-Taste und Trigger über DUML; Zoomrad und Shutter über HID. Ziel erreicht.

---

*English version: [findings.en.md](findings.en.md)*

> **Kein fertiges Projekt.** Das hier war ein Test, bewusst nicht zu Ende
> gebracht — an einem einzigen Gerät gemessen, mit offenen Punkten in
> Abschnitt 10. Fragen gern [auf Discord](https://discord.com/invite/sW4CYXz8QA).


## 0. Kurzfassung

**Gerät:** `OM6-XXXXXX` · BLE-Adresse `AA:BB:CC:DD:EE:FF` · Hersteller `DJI`

Die Bedienelemente verteilen sich auf **zwei getrennte Transportwege**:

| Bedienelement | Transport | Kennung | Werte |
|---|---|---|---|
| Joystick horizontal | DUML `FFF4` | `0x04`/`0x57`, Byte 0–1 | int16 LE, −660 (links) … +660 (rechts) |
| Joystick vertikal | DUML `FFF4` | `0x04`/`0x57`, Byte 2–3 | int16 LE, −660 (unten) … +660 (oben) |
| M-Taste | DUML `FFF4` | `0x04`/`0x57`, Byte 4 Bit 1 | Flanke, `0x03` |
| Trigger (hinten) | DUML `FFF4` | `0x04`/`0x57`, Byte 4 Bit 4 | Flanke, `0x11` |
| Zoomrad hoch | HID col02 | Report `02 40`, Bit 6 | AC Zoom In, Dauersignal ~67/s (siehe Korrektur in Abschnitt 8) |
| Zoomrad runter | HID col02 | Report `02 80`, Bit 7 | AC Zoom Out, Dauersignal ~67/s |
| Zoomrad drücken | DUML `FFF4` | `0x04`/`0x69` | Burst von 3 Frames, entprellen |
| Ausrichtung | DUML `FFF4` | `0x04`/`0x27`, Byte 2 | `0x00` quer, `0x10` hoch |
| Shutter (rote Taste) | HID col02 | Report `02 20`, Bit 5 | Volume Increment |
| Akku | DUML `FFF4` | `0x05`/`0x06` | `payload[0]` = Prozent, `payload[39]` = lädt |

### DUML-Zugang (kein Pairing nötig)

```
Service  0000fff0-0000-1000-8000-00805f9b34fb
  FFF4   notify                            <- hier kommen die Events
  FFF5   write, write-without-response
  FFF3   write, notify                     <- bisher stumm
```

Eingabe-Frame `0x04`/`0x57`, 22 Hz, 8 Byte Payload:

```
Offset  0  1        2  3        4       5  6  7
        A (int16 LE)  B (int16 LE)  Flags  00 00 00
Ruhe:   00 00        00 00        01     00 00 00
```

Das Flag-Byte meldet eine **Flanke**, keinen Haltezustand — auf den Wechsel
triggern, nicht auf den Pegel. Bit 0 ist dauerhaft gesetzt und gehört zu keiner
Taste.

### HID-Zugang (Pairing nötig)

Windows beansprucht `0x1812` für seinen HID-Stack, über GATT kommt man nicht
heran. Zugriff stattdessen über SetupAPI und `hid.dll`:

```
\\?\hid#{00001812-0000-1000-8000-00805f9b34fb}_aabbccddeeff&col02#...
Consumer Control, Input-Report 2 Byte: [ReportID][Bitmaske]
```

**Achtung:** Solange gekoppelt, reagiert Windows selbst auf diese Tasten —
Zoomrad zoomt die Vordergrund-App, rote Taste verstellt die Lautstärke.
Rückgängig mit `python pair.py AA:BB:CC:DD:EE:FF --unpair`.

### Schnellstart

```powershell
python bleutil.py                 # Gerät suchen (ohne Adresse)
python om6.py                     # alles zusammen, Event-Strom
python gui.py                     # dasselbe mit Oberfläche und Steuerung
python control.py                 # Prüfsummen nachrechnen, nichts senden
```

Die Adresse ist überall optional — ohne sie wird gesucht. Die
Einzelwerkzeuge aus der Analyse:

```powershell
python scan.py 15                 # roher Scan
python connect.py                 # GATT ansehen
python listen.py '' 120           # DUML mitschneiden
python guided.py '' 10            # geführt zuordnen
python pair.py <Adresse>          # koppeln für HID (Adresse nötig)
python hidwin.py                  # HID-Struktur ansehen
python hidlisten.py               # HID-Reports mitlesen
```

---

## 1. Umgebung

| Punkt | Ergebnis |
|---|---|
| Python | 3.13.14 (`C:\Users\<benutzer>\AppData\Local\Microsoft\WindowsApps\python.exe`, Store-Version) |
| bleak | 3.1.0 — frisch installiert |
| Abhängigkeiten | winrt-runtime 4.2.1 + winrt-windows-devices-bluetooth* (WinRT-Backend) |
| BLE-Adapter | funktioniert, aktiver Scan liefert Scan Responses |

Stolperstein: Gerätenamen in der Umgebung enthalten Emojis. Die Windows-Konsole (cp1252)
wirft dabei `UnicodeEncodeError`. Beide Skripte setzen deshalb `sys.stdout.reconfigure(encoding="utf-8")`.

---

## 2. Scan-Ergebnis (15 s, aktiver Scan)

19 Geräte gesehen. Zwei davon gehören zum Gimbal:

### 2.1 Hauptgerät — der Gimbal

```
Adresse      : AA:BB:CC:DD:EE:FF
Name         : OM6-XXXXXX
RSSI         : -76 dBm  (nur 2 Advertisements in 15 s)
TX Power     : n/a
Hersteller-Daten:
  CompanyID 0x08AA
    9 Byte: 60 00 00 AA BB CC DD EE FF
Service-UUIDs (Advertisement):
  00001812-0000-1000-8000-00805f9b34fb   <- HID over GATT (HOGP)
  0000fff0-0000-1000-8000-00805f9b34fb   <- Vendor-Service (DUML-Transport)
Service-Daten:
  0000fdee-...: 01 01 01 11 F8 12 32 41 42 42
```

Beobachtungen:

- **`OM6-XXXXXX`** — passt zum Osmo Mobile 6. Das Suffix (hier durch `XXXXXX`
  ersetzt) ist vermutlich ein Modell-/Chargenkürzel. Ob es geräte- oder
  modellspezifisch ist, wurde nicht geklärt — eine App sollte deshalb nur auf
  das Präfix `OM6` filtern, nicht auf das Suffix.
- **Hersteller-Daten `0x08AA`**: Die Bytes 3–8 (`AA BB CC DD EE FF`) sind exakt
  die BLE-Adresse in derselben Reihenfolge. Die ersten drei Bytes (`60 00 00`)
  sind noch unklar — Kandidaten: Gerätetyp, Status-Flags, Protokollversion.
  Diese Company ID ist **nicht** DJIs bekannte `0x05A1`.
- **`0x1812` (HID over GATT)** ist der interessanteste Fund für dieses Projekt.
  Osmo Mobile 6 kann als Bluetooth-Fernauslöser/HID-Gerät arbeiten. Falls
  Zoomrad und Tasten als HID-Reports ankommen, wäre das ein deutlich
  einfacherer Weg als DUML — HID ist standardisiert und per Report Map
  (Characteristic `0x2A4B`) selbst-beschreibend.
- **`0xFFF0`** entspricht genau dem Vendor-Service aus dem Referenzprojekt
  `alkersan/om-research` (siehe Abschnitt 4). Das ist der DUML-Transport.
- **Service-Daten unter `0xFDEE`**: 10 Byte, Inhalt noch nicht gedeutet.

### 2.2 Nebengerät — iBeacon-Advertisement

```
Adresse      : <zufaellige Adresse, rotiert>
Name         : OM6-XXXXXX-IBC
RSSI         : -78 dBm  (6 Advertisements)
Hersteller-Daten:
  CompanyID 0x004C (Apple)
    23 Byte: 02 15 <16 Byte Proximity-UUID> 00 01 00 01 C5
```

`-IBC` = iBeacon. Das Präfix `02 15` ist das klassische Apple-iBeacon-Format
(Typ 0x02, Länge 0x15), gefolgt von 16 Byte Proximity-UUID (hier entfernt,
da möglicherweise gerätespezifisch), Major `00 01`,
Minor `00 01`, TX Power `0xC5` (= −59 dBm). Das dient dem Auffinden durch die
DJI-Mimo-App, **nicht** der Datenübertragung. Für das Projekt irrelevant.

---

## 3. GATT-Enumeration — erfolgreich

Verbunden am 2026-12-15 im dritten Anlauf, nachdem der Gimbal aufgeklappt und
wach war. **MTU = 247.** 5 Services.

### 3.1 Vollständige Service-Tabelle

| Service | Characteristic | Handle | Properties | Bedeutung |
|---|---|---|---|---|
| `1800` Generic Access | `2A00` | 0x0002 | read | Device Name → `"OM6-XXXXXX"` |
| | `2A01` | 0x0004 | read | Appearance |
| | `2AA6` | 0x0006 | read | Central Address Resolution |
| | `2AC9` | 0x0008 | read | Resolvable Private Address Only |
| `1801` Generic Attribute | `2A05` | 0x000B | indicate | Service Changed (+ CCCD 0x000D) |
| `180A` Device Information | `2A29` | 0x000F | read | Manufacturer → `"DJI"` |
| **`FFF0` Vendor** | **`FFF4`** | **0x0021** | **notify** | + CCCD 0x0023 |
| | **`FFF5`** | **0x0024** | **write, write-without-response** | |
| | **`FFF3`** | **0x0026** | **notify, write** | + CCCD 0x0028 |
| `FF60` Vendor | — | — | — | **keine Characteristics** |

### 3.2 Die wichtigen Befunde

**`0xFFF0` ist beim OM6 identisch zum Referenzprojekt.** `FFF4` = notify,
`FFF5` = write — exakt wie bei OM2/OM3/OM4. Die DUML-Erkenntnisse aus
`om-research` sind damit direkt übertragbar. `write-without-response` auf `FFF5`
erlaubt zudem schnelles Senden ohne Round-Trip.

**`0xFFF3` ist neu** und kommt im Referenzprojekt nicht vor (dort werden
FFF1–FFF3 nirgends angefasst). Mit `notify` **und** `write` ist es ein zweiter,
bidirektionaler Kanal. Das ist der interessanteste unbekannte Fund. Denkbar:
separater Kanal für Eingabe-Events, Status-Push oder Firmware/DFU.

**Das HID-Profil `0x1812` fehlt in der GATT-Tabelle** — obwohl es im
Advertisement beworben wird (siehe 2.1). Das ist kein Widerspruch, sondern
HOGP-Standardverhalten: Die HID-Characteristics verlangen eine verschlüsselte,
gebondete Verbindung. Ohne Pairing blendet der Peripheral sie aus. Dasselbe gilt
vermutlich für `0xFF60`, das zwar als Service auftaucht, aber keine einzige
Characteristic zeigt.

**Kein Battery Service `0x180F`.** Passt zur Referenz: Der Ladestand kommt über
DUML als Notification mit `cmd_set=0x05, cmd=0x06`, nicht über das
Standardprofil.

**Device Information ist minimal** — nur Manufacturer Name String. Keine
Modellnummer, keine Firmware-Revision, keine Seriennummer.

### 3.3 Kanal-Kandidaten für Zoomrad und Tasten

Eingehend (notify/indicate):

| UUID | Service | Properties |
|---|---|---|
| `FFF4` | `FFF0` | notify |
| `FFF3` | `FFF0` | notify, write |
| `2A05` | `1801` | indicate (nur Service Changed, irrelevant) |

Ausgehend (write):

| UUID | Service | Properties |
|---|---|---|
| `FFF5` | `FFF0` | write, write-without-response |
| `FFF3` | `FFF0` | notify, write |

### 3.4 Verbindungshistorie

| Versuch | Ergebnis |
|---|---|
| 1 | Gerät nicht gefunden — Gimbal hatte nur 2 Advertisements bei −76 dBm gesendet und schlief dann |
| 2 | `scan.py 15`: 18 Geräte, kein OM6. Gefilterter 45-s-Scan: null Treffer. Adapter einwandfrei, Gimbal sendete nichts |
| 3 | **Erfolg** — nach Aufklappen gefunden und verbunden, ohne Pairing |

Lehre daraus: Der OM6 schaltet sich beim Zusammenklappen aus und advertised nur
zeitlich begrenzt. Vor jedem Versuch aufklappen und direkt `connect.py` starten,
statt erst zu scannen — sonst ist das Advertising-Fenster schon zu.

Bemerkenswert: **Für `0xFFF0` war kein Pairing nötig.** Die Verbindung kam
unverschlüsselt zustande und die Vendor-Characteristics waren sofort sichtbar.
Nur HID bleibt ohne Bonding verborgen.

## 4. Referenz: `alkersan/om-research` (getestet auf OM2/OM3/OM4)

Ausgewertet wurden `gimbal.py` und `duml.py` des Projekts. Die README selbst
enthält keine Protokolldetails.

### 4.1 UUIDs

| Rolle | UUID |
|---|---|
| Service | `0000fff0-0000-1000-8000-00805f9b34fb` |
| Notify (Gimbal → App) | `0000fff4-0000-1000-8000-00805f9b34fb` |
| Write (App → Gimbal) | `0000fff5-0000-1000-8000-00805f9b34fb` |

**`0xFFF0` ist durch unseren Scan für den OM6 bestätigt.** Ob `FFF4`/`FFF5` auch
beim OM6 die richtigen Characteristics sind, muss die GATT-Enumeration zeigen.
Schreibvorgänge werden dort in Blöcke von `mtu_size - 3` zerlegt.

### 4.2 DUML-Frame-Aufbau

| Offset | Inhalt |
|---|---|
| 0 | Magic `0x55` |
| 1–2 | Länge, little-endian; effektiv `raw & 0x3FF`. Bedeutung der oberen Bits ungeklärt |
| 3 | CRC-8 über Bytes 0–2 (erschlossen aus einem reveng-Kommentar, nicht im Code verifiziert) |
| 4 | `sender_idx = b & 0x7`, `sender = b >> 3` |
| 5 | `receiver_idx = b & 0x7`, `receiver = b >> 3` |
| 6–7 | Sequenznummer, little-endian |
| 8 | unbekannt (im Rotate-Frame `0x00`) |
| 9 | `cmd_set` |
| 10 | `cmd` |
| 11 … len−2 | Payload |
| letzte 2 | CRC-16, little-endian |

CRC-8: `poly=0x31, init=0xEE, refin/refout=true, xorout=0x00`.
CRC-16: `poly=0x1021, refin/refout=true, xorout=0x0000`; der Code übergibt
`init=0xdf0c` für den Rotate-Frame, während der Kommentar `init=0x30fb` nennt —
das widerspricht sich und ist ungeklärt. Der Parser **prüft keine der beiden CRCs**.

### 4.3 Bekannte Kommandos

| Richtung | cmd_set | cmd | Bedeutung |
|---|---|---|---|
| App → Gimbal | `0x04` | `0x0C` | Rotate, Modus SPEED |
| App → Gimbal | `0x04` | `0x14` | Rotate, sonstige Modi |
| Gimbal → App | `0x05` | `0x06` | Akku: `payload[0]` = Ladestand, `payload[-1] == 1` = lädt |

Rotate-Payload: `yaw(int16 LE) + roll(int16 LE) + pitch(int16 LE) + mode(1) + time(1)`.

### 4.4 Wichtigste Lücke für dieses Projekt

**Das Referenzprojekt dokumentiert keine Tasten-, Zoomrad- oder Trigger-Events.**
Die einzige dort dekodierte eingehende Nachricht ist die Akku-Meldung. Ein
Handshake oder Auth-Schritt ist nicht nötig: verbinden, `FFF4` abonnieren,
schreiben auf `FFF5`.

Das heißt: der eigentlich gesuchte Teil — Zoomrad und Tasten — ist dort **nicht**
vorgelöst und muss selbst gefunden werden. Zwei Wege:

1. **HID (`0x1812`)** — Report Map lesen, dann Input Reports beobachten.
   Wahrscheinlich der schnellere Weg, falls der OM6 Zoomrad/Tasten als HID meldet.
2. **DUML (`0xFFF0`/`FFF4`)** — `FFF4` abonnieren und beim Drehen/Drücken
   mitschneiden, dann `cmd_set`/`cmd` der eintreffenden Frames zuordnen.

---

## 5. Mitschnitt der Notifications (120 s)

`listen.py` hat `FFF4` und `FFF3` abonniert und 120 s mitgeschnitten.

| Kanal | Frames |
|---|---|
| `FFF4` | **3990** |
| `FFF3` | **0** |

**`FFF3` bleibt stumm.** Der zweite Kanal sendet von sich aus nichts — er
braucht offenbar erst ein Kommando, oder er dient einem anderen Zweck
(DFU/Konfiguration). Für eingehende Events ist `FFF4` zuständig.

Die 3990 Notifications enthielten zehn verschiedene `cmd_set`/`cmd`-Typen:

| cmd_set/cmd | Frames | Rate | Payload | Einstufung |
|---|---|---|---|---|
| `0x04`/`0x57` | 2400 | 22 Hz | 8 B | **Eingaben: Joystick + Tasten** |
| `0x04`/`0x05` | 126 | 1 Hz | 49 B | Telemetrie, viele Zähler |
| `0x04`/`0x6F` | 480 | 4 Hz | 21 B | Status, fast konstant |
| `0x04`/`0x1C` | 300 | 2 Hz | 1 B | Heartbeat, konstant `47` |
| `0x05`/`0x06` | 240 | 2 Hz | 40 B | **Akku** (Referenz bestätigt) |
| `0x04`/`0x38` | 120 | 1 Hz | 5 B | konstant `00 00 64 64 00` |
| `0x00`/`0xF1` | 120 | 1 Hz | 4 B | konstant `00 00 00 00` |
| `0x04`/`0x27` | 120 | 1 Hz | 5 B | `28 00 10 00 00`, Byte 2 wechselte einmal |
| `0x00`/`0x00` | 80 | 0,7 Hz | 1 B | konstant `11` |
| `0x04`/`0x50` | **4** | — | 5 B | **Toggle-Event** |

### 5.1 `0x04`/`0x57` — der Eingabe-Kanal

Das ist der wichtigste Fund. 22 Hz, 8 Byte Payload, Aufbau:

```
Offset  0  1   2  3   4      5  6  7
        A (int16 LE)  B (int16 LE)  Flags  00 00 00
```

Ruhewert: `00 00 00 00 01 00 00 00` — beide Achsen 0, Flags `0x01`.

**Achsen A und B**: vorzeichenbehaftete int16, sättigen bei **±660**. In den
Mitschnitten traten vier klar getrennte Blöcke auf, je einer pro Richtung:

| Zeit | Achse A | Achse B |
|---|---|---|
| 26,91–27,86 s | 0 | +43 … **+660** |
| 29,66–30,53 s | 0 | −45 … **−660** |
| 32,21–33,06 s | −192 … **−660** | 0 |
| 34,67–35,76 s | +246 … **+660** | 0 |

Zwei Achsen, beide Richtungen, sauber getrennt — das ist der Joystick. Die
Werte laufen innerhalb von ~100 ms von 0 auf den Sättigungswert und bleiben
dort, solange gehalten wird. Ein fünfter Block bei 10,46–10,95 s zeigte
ebenfalls Achse B positiv.

**Flag-Byte (Offset 4)**: Bitmaske für Tasten. Beobachtet wurden:

| Wert | gesetzte Bits über `0x01` hinaus | Zeitpunkt | Dauer |
|---|---|---|---|
| `0x01` | — (Ruhezustand) | durchgehend | — |
| `0x03` | Bit 1 | 24,752 s | 1 Frame |
| `0x11` | Bit 4 | 21,062 s | 1 Frame |
| `0x61` | Bit 5 + Bit 6 | 39,167 s | 1 Frame |
| `0x71` | Bit 4 + Bit 5 + Bit 6 | 43,322 s | 1 Frame |

Bit 0 ist in **allen** beobachteten Werten gesetzt — vermutlich ein
Dauer-Flag (Gimbal aktiv), kein Tastenbit.

**Wichtige Einschränkung:** Jeder dieser Tastenwerte erschien in **genau einem**
Frame. Bei 22 Hz ist ein Abtastabstand von ~45 ms gegeben — kurze Tastendrücke
werden also nur einmal erfasst oder bei noch kürzerem Druck ganz verpasst. Die
Zuordnung Bit → Taste ist damit **nicht gesichert**. Dafür braucht es einen
Mitschnitt mit gehaltenen Tasten (siehe `guided.py`).

### 5.2 `0x04`/`0x50` — Toggle-Event

Nur 4 Frames, Payload `00 01 04 01 XX` mit `XX` ∈ {`00`, `01`}:

| Zeit | XX |
|---|---|
| 20,642 s | `00` |
| 24,753 s | `01` |
| 43,322 s | `00` |
| 43,336 s | `01` |

Ein Zustand, der zweimal aus- und wieder eingeschaltet wurde. Beim zweiten Mal
nur 14 ms dazwischen, beim ersten Mal 4,1 s. Auffällig: 24,753 s und 43,322 s
fallen mit den Flag-Werten `0x03` bzw. `0x71` auf `0x04`/`0x57` zusammen. Deutung
noch offen — Kandidat: Moduswechsel durch die M-Taste.

### 5.3 `0x05`/`0x06` — Akku, Referenz bestätigt

Ruhewert:
`60 31 22 00 … F7 10 62 11 … A5 0B 00 00 00 00 00 01`

- `payload[0]` = `0x60` = **96** → Ladestand in Prozent, wie in `om-research`
  beschrieben. Schwankte über den Mitschnitt zwischen 94 und 96.
- `payload[39]` = `0x01` → **lädt**, ebenfalls wie dort beschrieben
  (`payload[-1] == 1`). Der Gimbal hing also am Strom.
- Bytes 16–19 sind zwei langsam steigende 16-Bit-Zähler (`0x10F7` → …,
  `0x1162` → …). Kandidaten: Betriebszeit oder mAh.
- Byte 1 wechselt schnell über 40 verschiedene Werte — Kandidat: Stromstärke.

### 5.4 Aktivität bei ~5 s

Zwei Typen änderten sich kurz um die 5-Sekunden-Marke: `0x04`/`0x27` (Byte 2
von `0x10` auf `0x00`, 2 Frames ab 4,817 s) und `0x04`/`0x6F` (Bytes 8, 9, 20
ab 5,013 s, 6 Frames). Ursache unklar — möglicherweise ein Statuswechsel beim
Aufnehmen oder Ausrichten des Geräts.

---

## 6. Geführter Mitschnitt — Zuordnung geklärt

`guided.py`, 16 Schritte à 10 s Messfenster, jeder Schritt per ENTER gestartet,
mit Ruhephasen als Referenz dazwischen. 10 100 Frames, davon ~200 `0x04`/`0x57`
pro Messfenster. Verbindung hielt durchgehend.

### 6.1 Joystick — vollständig dekodiert

| Schritt | Achse A | Achse B |
|---|---|---|
| JOY-HOCH | 0 | 0 … **+660** |
| JOY-RUNTER | 0 | **−660** … 0 |
| JOY-LINKS | **−660** … 0 | 0 |
| JOY-RECHTS | **+660** | 0 |

Damit ist der Aufbau von `0x04`/`0x57` gesichert:

```
Offset  0  1        2  3        4       5  6  7
        A (int16 LE)  B (int16 LE)  Flags  00 00 00

A = horizontal (Pan):   negativ = links,  positiv = rechts
B = vertikal (Tilt):    negativ = unten,  positiv = oben
Sättigung bei ±660, Ruhewert 0 / 0 / Flags 0x01
```

### 6.2 Tasten — zwei von drei gefunden

| Taste | Flag-Byte | gesetztes Bit | Ereignisse im Messfenster |
|---|---|---|---|
| **M-Taste** | `0x03` | Bit 1 | 4 (= 4 Antipper) |
| **Trigger** (hinten) | `0x11` | Bit 4 | 5 (= 5 Antipper) |
| **Shutter** (rote Taste) | — | — | **0** |

Jeder Antipper erzeugt genau einen Frame mit gesetztem Bit, danach sofort
wieder `0x01`. Das Flag-Byte meldet also eine **Flanke**, keinen Haltezustand.
Bit 0 ist durchgehend gesetzt und gehört zu keiner Taste.

Die früher einmalig gesehenen Werte `0x61` und `0x71` traten hier nicht auf.
`0x71` = Bit 4 + Bit 5 + Bit 6 enthält das Trigger-Bit — vermutlich eine
Kombination aus Trigger plus etwas anderem (Doppeltipp?).

### 6.3 Zwei Negativbefunde

**Der Shutter meldet nichts über `FFF4`.** Im Messfenster gab es keinen
einzigen abweichenden Frame — kein Flag, kein neuer Frame-Typ. Der eine
zusätzliche `0x04`/`0x27`-Frame hatte denselben Payload wie im Ruhezustand,
also reines Timing-Jitter.

**Das Zoomrad meldet ebenfalls nichts.** Beide Zoom-Schritte sind von den
Ruhephasen nicht zu unterscheiden: keine Achsenbewegung, kein Flag, kein neuer
Frame-Typ. Gegenprobe: Der Vergleich zweier *Ruhephasen* untereinander zeigt
exakt dasselbe Restrauschen (`0x04`/`0x05` und `0x05`/`0x06`, deren Zähler
ohnehin ständig hochlaufen). Es gibt also kein verstecktes Zoom-Signal.

**Arbeitshypothese:** Shutter und Zoomrad sind *Kamerafunktionen des Telefons*,
nicht Gimbal-Funktionen. DJI dürfte sie als **HID** (`0x1812`) ausgeben — wie
eine Bluetooth-Fernauslöser-Fernbedienung — damit die Kamera-App des Telefons
direkt darauf reagiert. Joystick, M-Taste und Trigger steuern dagegen den
Gimbal selbst und laufen über DUML.

Das passt zusammen: `0x1812` wird im Advertisement beworben, ist aber ohne
Bonding unsichtbar (siehe 3.2). Beide fehlenden Eingaben wären genau dort.

### 6.4 Was die M-Taste und der Trigger sonst noch auslösen

**M-Taste**, 4 Antipper, jeweils begleitet von einem Moduswechsel:

| Zeit | Begleitframe | Payload |
|---|---|---|
| 177,696 s | `0x04`/`0x50` | `00 01 04 01 01` |
| 178,894 s | `0x04`/`0x10` | `00 22 01 00` |
| 180,544 s | `0x04`/`0x10` | `00 22 01 28` |
| 182,137 s | `0x04`/`0x50` | `00 01 04 01 00` |

`0x04`/`0x10` ist ein **neuer, bisher nie gesehener Frame-Typ** — er trat
ausschließlich bei der M-Taste auf. Zusammen mit `0x04`/`0x50` meldet der
Gimbal offenbar den durchgeschalteten Modus. Byte 3 von `0x04`/`0x10`
unterscheidet die beiden Zustände (`0x00` vs. `0x28`).

**Trigger**, 5 Antipper: jedes Mal `0x04`/`0x50` mit `00 01 04 01 00`.
Zusätzlich verdoppelte sich die Rate von `0x04`/`0x05` (10 → 20 Frames), und
dessen Bytes 0–1 liefen durch (`00 07` → `01 07` → `FE 06` → `FD 06`). Der
Gimbal hat sich also bewegt — passt zum Recentering, das der Trigger auslöst.

`0x04`/`0x05` ist damit als **Lagetelemetrie** einzuordnen, deren Rate steigt,
sobald sich etwas bewegt.

---

## 7. HID — Zoomrad und Shutter gelöst

Die Hypothese aus 6.3 hat gestimmt. Nach dem Pairing meldet der Gimbal
Zoomrad und Shutter als **Consumer-Control-Tasten**, völlig getrennt von DUML.

### 7.1 Pairing und der Windows-Umweg

`pair.py` koppelt über `BleakClient.pair()` — die Windows-Einstellungen braucht
man dafür nicht. Das Pairing lief durch, **aber `0x1812` blieb für bleak
trotzdem unsichtbar**, auch nach Trennen und Neuverbinden. `0xFF60` zeigt
weiterhin keine Characteristics.

Der Grund steht in der Windows-Geräteliste:

```
BTHLE\DEV_AABBCCDDEEFF                                          Status OK
BTHLEDEVICE\{00001812-0000-1000-8000-00805F9B34FB}_AABBCCDDEEFF Status OK
  "Energiearmes Bluetooth-GATT-kompatibles HID-Gerät"
```

Das HID-Profil **existiert** — Windows' HID-Klassentreiber hat es beansprucht
und reicht es nicht über die WinRT-GATT-API durch. Das ist eine
Plattformeigenschaft, kein Gerätefehler: HOGP gehört unter Windows dem
HID-Stack.

Der Weg führt deshalb nicht über GATT, sondern über die **Windows-HID-API**:
SetupAPI zum Enumerieren, `hid.dll` für die Reportstruktur. `hidwin.py` macht
das mit reinem `ctypes`, ohne Zusatzpakete.

### 7.2 Zwei Collections

```
\\?\hid#{00001812-...}_aabbccddeeff&col01#...   ReportID 1
\\?\hid#{00001812-...}_aabbccddeeff&col02#...   ReportID 2
```

Beide: Top-Level `Consumer / Consumer Control`, Input-Report **2 Byte**,
identischer Tastensatz. Windows hatte die Report Map bereits geparst, die
Bitbelegung stand also fest, bevor überhaupt eine Taste gedrückt wurde:

| Bit | Maske | Usage |
|---|---|---|
| 0 | `0x01` | Play/Pause (`0xCD`) |
| 1 | `0x02` | `0xB200` |
| 2 | `0x04` | `0x00A0` |
| 3 | `0x08` | `0x0082` |
| 4 | `0x10` | Volume Decrement (`0xEA`) |
| 5 | `0x20` | **Volume Increment** (`0xE9`) |
| 6 | `0x40` | **AC Zoom In** (`0x22D`) |
| 7 | `0x80` | **AC Zoom Out** (`0x22E`) |

`0xB200` ist auffällig: Bei den anderen Werten stimmt die Zuordnung, nur
dieser liegt außerhalb der Consumer-Usages. Vermutlich hat DJI im Descriptor
`0x0A B2 00` statt `0x0A 00 B2` geschrieben und meinte **Record** (`0x00B2`) —
also eine vertauschte Byte-Reihenfolge im Descriptor selbst.

### 7.3 Gemessene Zuordnung

`hidlisten.py`, 35 Reports, **alle auf col02 (ReportID 2)**:

| Bedienelement | Report | Bit |
|---|---|---|
| **Zoomrad nach oben** | `02 40` | Bit 6 — AC Zoom In |
| **Zoomrad nach unten** | `02 80` | Bit 7 — AC Zoom Out |
| **Rote Taste (Shutter)** | `02 20` | Bit 5 — Volume Increment |
| losgelassen | `02 00` | — |

Der Shutter liegt also tatsächlich auf **Volume Increment** — der übliche Trick
von Bluetooth-Fernauslösern, weil Kamera-Apps auf die Lautstärketasten
reagieren.

**Trigger und M-Taste erzeugen keinen HID-Report.** Das ist kein Verbindungs-
abbruch, sondern genau die erwartete Aufteilung: die beiden laufen über DUML
(siehe 6.2). Damit ist die Trennung sauber belegt:

| Bedienelement | Transport | Kennung |
|---|---|---|
| Joystick (2 Achsen) | DUML `FFF4` | `0x04`/`0x57`, int16 ±660 |
| M-Taste | DUML `FFF4` | `0x04`/`0x57`, Flag Bit 1 |
| Trigger | DUML `FFF4` | `0x04`/`0x57`, Flag Bit 4 |
| Zoomrad hoch | HID col02 | Bit 6 |
| Zoomrad runter | HID col02 | Bit 7 |
| Shutter | HID col02 | Bit 5 |

**col01 (ReportID 1) blieb stumm.** Beide Collections haben denselben
Tastensatz; offenbar ist nur eine davon aktiv — vermutlich moduswechselabhängig
(Foto/Video oder Hoch-/Querformat).

### 7.4 Das Zoomrad ist nicht analog

Zwölf Zoom-Impulse, Abstände zwischen 0,31 s und 1,98 s, abhängig davon, wie
schnell gedreht wurde. Jeder Impuls ist ein vollständiger Zyklus
`02 00` → `02 40` → `02 00`.

Das Rad verhält sich also wie ein **Rastgeber**: pro Raste ein diskreter
Impuls, keine Auslenkungsstärke. Eine analoge Zoom-Geschwindigkeit gibt es
weder über HID noch über DUML — wer eine proportionale Reaktion will, muss die
Impulsrate selbst messen.

### 7.5 Nebenwirkung des Pairings

Solange der Gimbal mit Windows gekoppelt ist, verarbeitet Windows diese Tasten
selbst: das Zoomrad kann die Vordergrund-App zoomen, die rote Taste verstellt
die Systemlautstärke. Das ist die Folge des Bondings als Fernbedienung, nicht
der Skripte.

Rückgängig: `python pair.py AA:BB:CC:DD:EE:FF --unpair` oder
Windows-Einstellungen → Bluetooth → Gerät entfernen. Danach ist HID wieder
unsichtbar, `0xFFF0` bleibt unverändert nutzbar.

### 7.6 Was das für die eigene App heißt

Die App braucht **zwei Eingangskanäle**:

1. **DUML über BLE** (`bleak`, Service `0xFFF0`, Notify `0xFFF4`) für Joystick,
   M-Taste und Trigger. Kein Pairing nötig.
2. **Windows-HID** (`ctypes` + SetupAPI/`hid.dll`, oder RawInput) für Zoomrad
   und Shutter. Pairing nötig, und Windows reagiert mit.

Beides parallel geht: Die GATT-Verbindung zu `0xFFF0` funktioniert auch
während das Gerät gekoppelt ist — der Pairing-Lauf hat `FFF4`/`FFF5`/`FFF3`
unverändert gezeigt.

---

## 8. Referenzimplementierung `om6.py`

Führt beide Transportwege in einem Prozess zusammen und liefert einen
gemeinsamen Event-Strom. Das ist die Grundlage für die eigene App.

### Als Bibliothek

```python
from om6 import OM6

gimbal = OM6("AA:BB:CC:DD:EE:FF")
async for ev in gimbal.events():
    if ev.kind == "button" and ev.name == "shutter":
        ...
    elif ev.kind == "zoom":
        ...                      # ev.name = "in" oder "out"
    elif ev.kind == "joystick":
        x, y = ev.value          # jeweils -1.0 .. +1.0
```

### Event-Typen

| `kind` | `name` | `value` | Quelle |
|---|---|---|---|
| `joystick` | `xy` | `(x, y)`, je −1.0 … +1.0 | duml |
| `button` | `m`, `trigger` | — | duml |
| `button` | `shutter` | — | hid |
| `zoom` | `in`, `out` | — | hid |
| `battery` | `level` | `(prozent, laedt)` | duml |
| `status` | `found`, `ready`, `hid`, `disconnected`, `not_found` | Klartext | — |

Tasten und Zoom melden **Flanken** (einmal pro Betätigung), der Joystick nur
**Änderungen**. Wer stattdessen pollen will — Spiel-Loop, Kamerafahrt —, liest
`gimbal.axes` und `gimbal.battery`.

### Eigenschaften

- **Achsen normalisiert** auf −1.0 … +1.0 (Rohwert ÷ 660), mit Totzone 12,
  damit ein leicht verzogener Stick keine Dauerevents erzeugt.
- **HID ist optional.** Ist der Gimbal nicht gekoppelt, meldet das Skript das
  als `status`-Event und läuft mit DUML weiter — dann fehlen nur Zoomrad und
  Shutter.
- **HID-Flankenerkennung** über `mask & ~prev`, damit ein gehaltener Zustand
  nicht wiederholt feuert.
- **Disconnect** wird erkannt und beendet den Event-Strom sauber.
- Der HID-Thread schiebt seine Events über `loop.call_soon_threadsafe` in
  dieselbe `asyncio.Queue` wie DUML.

### HID erst nach dem Verbinden suchen

Ein Fehler, der beim ersten Livelauf aufflog: `om6.py` hat die HID-Collections
beim **Programmstart** gesucht — da war der Gimbal aber noch nicht verbunden,
und `SetupDiGetClassDevs` mit `DIGCF_PRESENT` listet nur *anwesende* Geräte.
Ergebnis: „HID: keine Collection gefunden", obwohl das Pairing längst stand.

Windows meldet die HID-Schnittstelle erst als anwesend, **wenn der Gimbal
tatsächlich verbunden ist**, und das dauert nach dem GATT-Connect noch einen
Moment. Die Suche läuft deshalb jetzt erst nach dem Verbindungsaufbau und
pollt alle 2 s nach, bis sie etwas findet; nach 15 s ohne Treffer kommt der
Hinweis aufs Pairing.

### Gekoppelte Geräte advertisen nicht

Der zweitwichtigste Fund nach dem HID-Profil selbst, und er kostete mehrere
Fehlversuche.

Nach dem Pairing verbindet **Windows sich von selbst** mit dem Gimbal, sobald
er eingeschaltet wird. Ein verbundenes BLE-Peripheriegerät sendet aber keine
Advertisements mehr. Ein Scan findet es deshalb **nie** — obwohl es präsent und
voll ansprechbar ist.

Das sah von außen aus wie „Gimbal schläft":

```
18 s Scan: 475 Advertisements von anderen Geräten, vom OM6 null
```

Dass er trotzdem da war, verriet die Windows-Geräteliste: die beiden
HID-Collections waren **anwesend**, und die gibt es nur bei bestehender
Verbindung.

`BleakClient("F3:30:...")` mit einer Adress-Zeichenkette hilft nicht — bleak
sucht intern ebenfalls per Scan und scheitert mit `BleakDeviceNotFoundError`.

**Die Lösung** steht in `BleakClientWinRT.__init__`: Bekommt der Konstruktor
ein `BLEDevice` statt einer Zeichenkette, nimmt er daraus nur die Adresse
(`_address_to_int`) und verbindet **ohne jeden Scan**:

```python
from bleak.backends.device import BLEDevice
device = BLEDevice("AA:BB:CC:DD:EE:FF", None, None)
async with BleakClient(device, timeout=30.0) as client:   # klappt
    ...
```

`bleutil.resolve()` macht beides nacheinander: erst scannen (liefert den
echten Namen, funktioniert bei ungekoppelten Geräten), sonst das konstruierte
`BLEDevice`. Damit arbeiten die Skripte in beiden Zuständen.

Gemessen im gekoppelten Zustand: Verbindung in 0,08 s nach dem fehlgeschlagenen
Scan, MTU 247, 134 Notifications in 4 s, beide HID-Collections offen.

### Ausrichtung Hoch-/Querformat: `0x04/0x27`

Auf Hinweis des Nutzers gesucht, denn am Gimbal gibt es eine Taste, die
zwischen Hoch- und Querformat umschaltet (Doppeldruck nötig).

Die Spur lag schon in `guided_raw.tsv`: ein Frametyp `0x04/0x10` war beim
M-Tasten-Schritt mit zwei Werten aufgetaucht. Der erwies sich als Sackgasse —
in zwei neuen Mitschnitten kam er kein einziges Mal vor.

Gefunden wurde stattdessen **`0x04/0x27`, Byte 2 des Payloads**:

| Wert | Bedeutung |
|---|---|
| `0x00` | Querformat (horizontal) |
| `0x10` | Hochformat (vertikal) |

```
Payload:  28 00 00 00 00     bzw.     28 00 10 00 00
                ^^                           ^^
```

**Es ist ein bleibender Zustand, kein Tastenereignis.** Das war zuerst nicht
klar: Der Wert kippt beim Umschalten und bleibt dann 3–6 s stehen, was wie ein
flüchtiges „dreht gerade"-Signal aussah. Widerlegt hat das der zweite
Mitschnitt — dort stand Byte 2 bereits **in der Wartephase vor dem ersten
Tastendruck** auf `0x10`, übernommen aus dem Lauf davor. Eine spätere
Einzelmessung bestätigte es: Minuten später, ohne jede Bedienung, immer noch
`0x10`. Der Zustand überlebt also sogar einen Programmneustart.

Gegengeprüft gegen `orient_raw.tsv`: **9 saubere Wechsel**, lückenlos
abwechselnd, Endzustand `vertikal`.

Die Zuordnung Wert → Lage ist **am Gerät bestätigt**: Die Messung sagte
Hochformat voraus, der Nutzer hat den Gimbal angesehen und Hochformat
bestätigt. `0x10` = vertikal steht damit fest, `0x00` = horizontal folgt
daraus.

Nebenbei: `0x04/0x6F` (21 Byte, vorher unbekannt) wird während der Drehung auf
lauter Nullen gesetzt und danach wieder gefüllt — offenbar Lagedaten, die
während der Bewegung als ungültig markiert werden. Byte 9 wandert in Ruhe
langsam zwischen `0x10` und `0x13`.

### Die Umschalttaste meldet sich auf keinem der beiden Kanäle

Nachgemessen mit funktionierendem HID-Mitschnitt, beide Kanäle gleichzeitig:

```
=== HID-Reports mit gesetzten Bits ===
    19.829  0220  Bits [5]      <- rote Taste
    21.734  0220  Bits [5]
    22.723  0220  Bits [5]
    24.088  0220  Bits [5]

=== DUML-Tastenflanken ===
    (Flags blieben die ganze Zeit 0x01)

=== Ausrichtungswechsel ===
    29.805  Byte2 0x00
    35.792  Byte2 0x10
    41.791  Byte2 0x00
    48.793  Byte2 0x10
```

Die vier Ausrichtungswechsel liegen **alle nach der letzten HID-Aktivität**
(24,1 s), und dazwischen kam **kein einziger Tastendruck** an — weder HID noch
DUML-Flag. Die Taste, die Hoch- und Querformat umschaltet, ist auf beiden
Kanälen unsichtbar. Sichtbar ist nur ihre *Wirkung*.

Für eine App ist das kein Hindernis: Man liest den Zustand, nicht die Taste.

Nebenbei bestätigt: **Shutter live belegt**, 4 Drucke als `02 20` (Bit 5) auf
`col02`, dazu je ein Loslass-Report `02 00` — 8 HID-Reports insgesamt.

### Pro Lage, nicht pro Tastendruck

Kurz offen war, ob Byte 2 die Lage meldet oder nur jeden Tastendruck mitzählt:
Der Nutzer schaltet per Doppeldruck um, und gemessen wurden vier Wechsel.

Entschieden haben es die **Zeitabstände**: 6,0 / 6,0 / 7,0 s, auffällig
gleichmäßig. Die zwei Drucke eines Doppeldrucks liegen Bruchteile einer
Sekunde auseinander — kippte der Wert pro Druck, müssten die Wechsel als eng
beieinanderliegende Paare auftreten. Sie sind stattdessen gleichmäßig verteilt,
also **ein Wechsel pro Umschaltvorgang**.

Dazu zwei unabhängige Bestätigungen am Gerät, zu verschiedenen Zeitpunkten:
beide Male sagte die Messung Hochformat voraus (`0x10`), beide Male hat der
Nutzer Hochformat am Gimbal gesehen.

**Damit ist `0x04/0x27` Byte 2 als Lagezustand belegt.**

### KORREKTUR: Das Zoomrad ist kein Rastgeber

Oben in Abschnitt 7 steht, das Zoomrad liefere „12 diskrete Impulse" und sei
ein „Rastgeber ohne Auslenkungsstärke". **Das war falsch.** Auf den Hinweis des
Nutzers hin nachgemessen (das Rad lässt sich endlos in beide Richtungen drehen
und zusätzlich eindrücken):

```
599 Reports in einem Durchgang, Abstand durchgehend ~15 ms (~67 /s)
laengster Block am Stueck: 4,5 s
```

Das Rad verhält sich wie eine **gehaltene Taste mit Auto-Repeat**: Solange man
dreht, kommt alle ~15 ms derselbe Report erneut. Die Information steckt in
**Richtung und Dauer**, nicht in einer Impulszahl.

Warum der Fehler entstand: `hidlisten.py` und die erste GUI-Fassung haben nur
*Flanken* gezählt (`mask & ~prev`). Damit fällt ein 4,5-Sekunden-Block aus rund
300 Reports auf **einen einzigen Impuls** zusammen — genau das, was der Nutzer
als „nur ein Impuls wie ein einfacher Tastendruck" beschrieben hat. Die
Messung war also nicht falsch abgelesen, sondern die Auswertung hat die
Information weggeworfen.

Richtig ist: Richtung aus dem *aktuellen* Maskenstand ablesen, nicht aus der
Flanke, und ein Ereignis nur bei Richtungs**wechsel** melden.

`om6.py` meldet jetzt `zoom in` / `zoom out` beim Beginn und `zoom stop` mit
der Drehdauer in Sekunden; die Eigenschaft `zoom` liefert `(Richtung, Dauer)`
zum Pollen. Gegengeprüft an den 638 aufgezeichneten Reports: **48 Zoom-Events
statt 599 Einzelimpulsen**, 8,94 s Drehzeit in 24 Bewegungen.

### Zoomrad reindrücken: `0x04/0x69`

Das Rad lässt sich auch eindrücken. Diese Taste meldet sich **nicht** über HID
— kein unbenutztes Bit feuerte —, sondern über einen vorher nie gesehenen
DUML-Frametyp:

```
0x04/0x69   Payload: 0F 04 01 01 00 00 11 03 01 00 00
```

Immer derselbe Inhalt, also ein reines Ereignis ohne Nutzlast. Er kommt als
**Burst von drei identischen Frames** innerhalb von ~30 ms, deshalb entprellt
`om6.py` mit 350 ms. Drei Drucke des Nutzers ergaben drei Bursts bei 49,47 /
50,65 / 51,89 s — sauber getrennt.

### Gerätetyp: `0x04/0x1C`

Payload-Byte 0 dieses Frames ist die Modellkennung. Gemessen am OM6:

| Wert | Modell |
|---|---|
| `0x47` | **Osmo Mobile 6** (760 Frames im geführten Mitschnitt) |
| `0x6A` | Osmo Mobile 7 (laut `lochan28/om7-tracker`, fremde Quelle) |

Relevant, weil die Eingaben je nach Modell **anders verdrahtet** sind: Beim
OM 7 kommt das Zoomrad über DUML `0x04/0x57` (Payload-Byte 4 und 5), beim OM 6
nicht. Nachgeprüft an `guided_raw.tsv`: In 6077 Frames von `0x04/0x57` sind die
Payload-Bytes 5, 6 und 7 **durchgehend konstant**, und während der Zoom-Schritte
bleibt Byte 4 auf `0x01`. Dieser Mitschnitt entstand vor dem Pairing — es liegt
also nicht daran, dass Windows das HID-Profil beansprucht.

Damit ist bestätigt: Beim OM 6 laufen Zoomrad und Shutter ausschließlich über
HID. Details und die Folgen für eine Handy-App: `handy-app.md`.

### Prüfsummen geklärt: crc8 0x77, crc16 0x3692

In Abschnitt 10 stand als offener Punkt, dass sich die crc16-Initialisierung
widerspricht (`0xdf0c` im Code von `om-research` gegen `0x30fb` im Kommentar).
Geklärt, risikofrei, durch Nachrechnen an **empfangenen** Frames:

| | Polynom | Startwert | Bereich |
|---|---|---|---|
| CRC-8 | `0x8C` reflektiert | `0x77` | Byte 0–2, Ergebnis in Byte 3 |
| CRC-16 | `0x8408` reflektiert | `0x3692` | alles außer den letzten 2 Byte, LE |

**10100 von 10100 Frames gültig**, beide Prüfsummen. Die Werte aus
`lochan28/om7-tracker` stimmen also, `0xdf0c` aus `om-research` nicht.

Das war Voraussetzung fürs Senden: Ein falsches CRC bedeutet, dass der Gimbal
jeden Befehl verwirft — und zwar stillschweigend.

Gegenprobe in die andere Richtung: Der von `control.py` **berechnete** Header
`55 15 04 A9` stimmt mit dem überein, den `om-research` fest einprogrammiert
hat.

### Adressen im DUML-Rahmen

Aus den Mitschnitten, Byte 4 (Absender) und Byte 5 (Empfänger):

| Adresse | Rolle | Sendet bei uns |
|---|---|---|
| `0x02` | die App, also wir | — (Empfänger aller Frames) |
| `0x04` | Gimbal-Platine | Akku, Lage (3263 Frames) |
| `0x27` | der Griff | Joystick, Tasten (6837 Frames) |

Flags-Byte 8: `0x40` bei 6989 Frames (Antwort), `0x00` bei 2909, `0x20` bei 202.
Rotationsbefehle gehen folglich an `0x04`, mit Absender `0x02` und Flags `0x00`.

### Gerätesuche statt fester Adresse

Die Skripte hatten `AA:BB:CC:DD:EE:FF` als Vorgabewert. Das ist für eine
eigene App unbrauchbar — jedes Gerät hat eine andere Adresse. `bleutil.py`
sucht jetzt selbst, `python bleutil.py` zeigt das Ergebnis.

**Erkennung am Advertisement** (Punktesystem, ab 3 Punkten gilt es als OM 6):

| Merkmal | Punkte |
|---|---|
| Name beginnt mit `OM6` | 3 |
| Service-UUID `0xFFF0` | 3 |
| Company ID `0x08AA` in den Herstellerdaten | 2 |
| Adresse steht in den Herstellerdaten (Byte 3–8) | 2 |
| Service-UUID `0x1812` | 1 |

Mehrere Merkmale statt nur des Namens, weil der OM 6 zusätzlich ein
iBeacon-ähnliches Advertisement **ohne** Namen sendet. Je Gerät wird das
höchstbewertete Advertisement behalten.

**Das eigentliche Problem ist aber ein gekoppeltes Gerät.** Es sendet keine
Advertisements, solange es verbunden ist — ein Scan findet es nie. Deshalb
greift die Auflösung in drei Stufen:

1. Scan auf die obigen Merkmale.
2. **Windows' Kopplungsliste.** Über SetupAPI mit dem Enumerator `BTHLE`
   werden gekoppelte BLE-Geräte gelesen; die Adresse steckt in der
   Instanz-ID `BTHLE\DEV_AABBCCDDEEFF\...`. Gefiltert wird über den
   Anzeigenamen (`OM6…`). Am eigenen Rechner bestätigt: findet
   `AA:BB:CC:DD:EE:FF  OM6-XXXXXX` ohne jeden Scan.
3. `known_devices.json` — jedes einmal gefundene Gerät wird gemerkt.

Nur wenn alle drei leer bleiben, meldet `resolve()` `(None, Grund)`. Die
aufrufenden Skripte brechen dann sauber ab, statt mit einer Ausnahme
abzustürzen.

Verifiziert: Bei ausgeschaltetem Gimbal läuft die Kette durch bis
„Verbindung nicht moeglich (TimeoutError) — Gimbal an und aufgeklappt?".

### Senden funktioniert: 0x04/0x0C dreht den OM 6

Nach ausdrücklicher Freigabe durch den Nutzer wurde erstmals an `FFF5`
geschrieben — das Geschwindigkeitskommando `0x04/0x0C` aus
`lochan28/om7-tracker`, 22 Kommandos à 30 °/s yaw über 1 s, danach dasselbe
mit umgekehrtem Vorzeichen.

```
55 15 04 A9 02 04 01 00 00 04 0C 2C 01 00 00 00 00 80 02 23 DE
```

**Der Gimbal hat sich gedreht und ist zurückgefahren.** Vom Nutzer am Gerät
beobachtet: „Es hat sich nach links gedreht und wieder zurück in die mitte."

Das Kommando ist damit auch für den OM 6 belegt, nicht nur für den OM 7. Die
verifizierten Prüfsummen (crc8 `0x77`, crc16 `0x3692`), die Adressierung
(Absender `0x02`, Empfänger `0x04`), Flags `0x00` und die
Wiederholrate 25 Hz funktionieren so wie gebaut.

#### Vorzeichen: positives yaw dreht nach LINKS

Gesendet wurde `yaw = +300` (also +30 °/s), der Gimbal drehte **nach links**.
Das Vorzeichen ist gegenüber der naheliegenden Erwartung umgekehrt:

| Wert im Paket | Bewegung |
|---|---|
| `yaw` positiv | nach links (gegen den Uhrzeigersinn von oben) |
| `yaw` negativ | nach rechts |

`pitch` und `roll` sind im Vorzeichen **nicht** geprüft — getestet wurde nur
yaw.

#### Der Gimbal meldet seine Lage nicht zurück

Wichtig für eigene Apps: Obwohl sich der Gimbal nachweislich bewegt hat,
**meldet kein Frame auf `FFF4` diese Bewegung**.

- `0x04/0x6F` ist durchgehend `02 13 00 00 ...` — 19 Nullbytes, auch mitten in
  der Drehung. Die frühere Vermutung „Lagedaten" trifft nicht zu.
- Kein `int16`-Feld in irgendeinem Frametyp wandert bei den beiden
  Drehrichtungen gegenläufig.
- `0x04/0x05` (49 Byte) ändert sich zwar viel, aber als Kontrollprobe zeigt:
  0 Bytes ändern sich nur bei Befehl, 30 ändern sich auch ohne. Die
  befehlsfreien Phasen streuen sogar stärker (117 verschiedene Bytewerte)
  als die Befehlsphasen (70). Das ist Eigenrauschen.

Eine eigene App kann den Gimbal also **steuern, aber den Winkel nicht
auslesen** — jedenfalls nicht aus dem Benachrichtigungsstrom von `FFF4`, so
wie er ohne weitere Anforderung läuft. Wer eine Lagerückmeldung braucht, muss
sie gezielt abfragen (vermutlich über `FFF3`, dort kam bisher nie etwas an).

#### Anmerkung zur ersten Auswertung

Mein erster Auswertungslauf meldete „18 Bytes reagieren" und damit Erfolg —
das war zufällig richtig in der Schlussfolgerung, aber falsch begründet. Als
Ruhephase diente nur die Zeit *vor* dem ersten Befehl; gegen die
befehlsfreien Phasen *danach* geprüft, blieb von dem Signal nichts übrig.
Der Beweis kommt allein aus der Beobachtung am Gerät.

### Die GUI

`gui.py` setzt auf `om6.py` auf und zeigt alles live: Joystick-Stellung als
Punkt im Fadenkreuz, Tasten leuchten bei Druck auf und zählen mit,
Zoom-Impulse getrennt nach Richtung samt Impulsrate, Akkustand als Balken,
dazu ein Ereignisprotokoll. Reines Tkinter, nichts zu installieren.

Die GUI verbindet bei Verbindungsverlust von selbst neu — praktisch, weil der
OM6 beim Zusammenklappen abschaltet: Fenster offen lassen, Gimbal aufklappen,
die Verbindung kommt binnen Sekunden zurück.

### Livetest bestanden (15.12.2026)

Der vollständige Lauf gegen das echte Gerät, im gekoppelten Zustand, Gimbal
eingeschaltet und per USB versorgt:

```
* Kein Advertisement - versuche Direktverbindung
* direkt ueber die Adresse
* DUML verbunden, MTU 247
* HID: 2 Collection(s) offen (Zoomrad, Shutter)
[  10.401] duml battery 100 %
```

Belegt durch das Laufzeitprotokoll der Oberfläche und den Direktlauf von
`om6.py`:

| Element | Quelle | Livetest |
|---|---|---|
| Joystick, beide Achsen bis ±1,0 | DUML `0x04/0x57` | belegt (Direktlauf) |
| M-Taste | DUML Flag Bit 1 | belegt (Direktlauf) |
| Trigger | DUML Flag Bit 4 | belegt (frühere Läufe) |
| Zoomrad hoch/runter | HID Bit 6 / Bit 7 | belegt, 32 Impulse |
| Shutter (rote Taste) | HID Bit 5 | **im Livelauf noch nicht aufgetreten** |
| Ausrichtung hoch/quer | DUML `0x04/0x27` Byte 2 | belegt, 9 Wechsel, Zuordnung am Gerät bestätigt |

Zoomrad: 17 × `in`, 15 × `out`. Der Shutter erschien in diesem Lauf nicht im
Protokoll, obwohl er in `hidlisten.py` früher sauber als `02 20` gemessen
wurde — offen, ob er schlicht nicht gedrückt wurde.

Auffällig im Zoom-Mitschnitt: `in` und `out` wechseln sich fast durchgehend ab,
im schnellen Abschnitt mit sehr gleichmäßigen 0,24–0,27 s Abstand. Das kann
Bedienung in beide Richtungen sein — oder das Rad meldet beim Halten in einer
Richtung abwechselnd beide Bits. Noch nicht geklärt.

### Offline gegengeprüft

Der Decoder wurde gegen die 10 100 aufgezeichneten Frames aus
`guided_raw.tsv` laufen gelassen, ohne Gerät. Ergebnis deckt sich exakt mit
dem geführten Mitschnitt:

```
23 Events
  joystick/xy      13     x: -1.000 .. +1.000   y: -1.000 .. +1.000
  button/trigger    5
  button/m          4
  battery/level     1     (100 %, nicht ladend)
```

4 M-Antipper, 5 Trigger-Antipper, alle vier Joystick-Richtungen bis Anschlag —
genau das, was gemessen wurde. Der Akku stand inzwischen bei 100 % und lud
nicht mehr (während des ersten Mitschnitts waren es 94–96 % und ladend).

---

## 9. Dateien

> **Hinweis zur Veröffentlichung:** Das Repository enthält nicht alle Dateien,
> die bei der Analyse entstanden sind.
>
> *Aus Datenschutzgründen entfernt:* die Laufzeitprotokolle und die
> Scan-Ausgaben. Sie führten Geräteadressen, Rechnerpfade und — im Fall der
> Scans — fremde Geräte aus der Nachbarschaft samt Adressen und Signalstärke.
> Alle Adressen in den verbleibenden Dateien sind Platzhalter.
>
> *Der Übersicht halber entfernt:* die großen Rohmitschnitte
> (`capture.log`, `orient_raw.tsv`, `sendtest_raw.tsv`) und die daraus
> erzeugten Auswertungen (`analysis.txt`, `timeline.txt`,
> `connect_output.txt`) samt der Skripte, die nur diese auswerten
> (`analyze.py`, `timeline.py`). Die Ergebnisse stehen alle in diesem
> Dokument. Erhalten blieb `guided_raw.tsv`, weil `control.py` damit die
> Prüfsummen nachrechnet, und `hid_caps.txt` als Quelle der Usage-Tabelle.


### BLE / DUML

| Datei | Zweck |
|---|---|
| `scan.py` | 15-s-Scan, sammelt Advertisements, markiert DJI-Kandidaten. Rein passiv. |
| `connect.py` | Verbindet und listet Services/Characteristics/Descriptors. Nur lesend. |
| `listen.py` | Abonniert `FFF4` + `FFF3`, protokolliert Frames mit DUML-Deutung. |
| `guided.py` | Geführter Mitschnitt, 16 Schritte per ENTER. Schreibt sofort nach `guided_raw.tsv`. Auswertung auch nachträglich: `--analyze`. |
| `analyze.py` | Periodizität und Payload-Varianz je `cmd_set`/`cmd`. |
| `timeline.py` | Zeitachse aller Abweichungen vom Ruhewert. |
| **`om6.py`** | **Referenzimplementierung: beide Kanäle vereint, gemeinsamer Event-Strom. Bibliothek und Demo.** |
| **`handy-app.md`** | **Was auf Android/iOS übertragbar ist und was nicht — Zusammenfassung für eine eigene Handy-App.** |
| **`rawinput.py`** | **RawInput mit `RIDEV_NOLEGACY`, soll Windows' Eigenbedienung unterdrücken. Geschrieben, noch nicht getestet.** |
| **`control.py`** | **Baut Steuerbefehle samt beider Prüfsummen. `python control.py` rechnet die Prüfsummen gegen 10100 empfangene Frames nach und zeigt einen Beispielbefehl, ohne zu senden.** |
| **`sendtest.py`** | **Der erste Sendeversuch: dreht 1 s in die eine, dann 1 s in die andere Richtung und wertet aus, was sich dabei meldet. SCHREIBT an den Gimbal.** |
| **`sendtest_raw.tsv`** | **Rohdaten dieses Versuchs (Zeit, Phase, Frame).** |
| **`known_devices.json`** | **Merkt sich gefundene Geräte, damit ein gekoppelter Gimbal auch ohne Advertisement erreichbar bleibt. Wird automatisch angelegt.** |
| **`bleutil.py`** | **Findet das Gerät auch ohne Advertisement — nötig, sobald es gekoppelt ist.** |
| **`orient.py`** | **Gezielter Mitschnitt beider Kanäle, findet Zustandsänderungen durch Vergleich mit einer Ruhephase.** |
| **`gui.py`** | **Kleine Tkinter-GUI: Joystick als Punkt im Kreuz, Tasten leuchten auf, Zoom-Impulse, Akku, Ereignisprotokoll.** |

### HID / Windows

| Datei | Zweck |
|---|---|
| `pair.py` | Koppelt per `BleakClient.pair()`, prüft danach auf `0x1812`. `--check` nur prüfen, `--unpair` rückgängig. |
| `hidwin.py` | Enumeriert HID-Geräte über SetupAPI und liest die Reportstruktur aus `hid.dll`. Reines `ctypes`. |
| `hidparse.py` | Parser für rohe HID Report Descriptors (falls man doch mal an `0x2A4B` kommt). Auch einzeln nutzbar. |
| `hidlisten.py` | Liest die HID-Input-Reports mit, löst die Bitmaske in Usage-Namen auf. Läuft bis ENTER. |

### Daten

| Datei | Inhalt |
|---|---|
| `guided_raw.tsv` | Geführter DUML-Mitschnitt, 10 100 Frames, `zeit⇥schritt⇥hex` |
| `hid_caps.txt` | HID-Capabilities beider Collections |
| `capture.log` | Freier DUML-Mitschnitt, 3990 Frames — *nicht im Repository* |
| `orient_raw.tsv`, `sendtest_raw.tsv` | Rohdaten weiterer Messungen — *nicht im Repository* |
| `analysis.txt`, `timeline.txt`, `connect_output.txt` | Auswertungen — *nicht im Repository* |
| `guided.log`, `hid_capture.log`, `pair.log` | Laufzeitprotokolle — *nicht veröffentlicht* |
| `scan_output*.txt` | Rohausgabe der Scans — *nicht veröffentlicht*, enthielt fremde Geräte |

Nur `sendtest.py` sendet Kommandos an den Gimbal, und `control.py` baut sie,
ohne zu senden. Alle übrigen Skripte lesen ausschließlich mit; geschrieben
wird dort nur in die CCCD-Descriptors beim Abonnieren und beim Pairing selbst.
HID-Geräte werden zum Abfragen der Struktur mit `dwDesiredAccess=0` geöffnet,
also ohne Lese- oder Schreibzugriff.

### Gelernt beim Bauen

- **Frames sofort auf Platte schreiben.** Der erste geführte Lauf hielt alles im
  Arbeitsspeicher und wertete am Ende aus. Als sich der Gimbal abschaltete,
  warf `stop_notify` `BleakError: Not connected` — und riss die komplette
  Auswertung mit. Alle 16 Schritte gelaufen, sämtliche Frames weg.
- **Teardown absichern**, Auswertung in ein `finally`, Disconnect-Callback
  registrieren und abbrechen statt ins Leere messen.
- **Die M-Taste nicht halten** — gehalten schaltet sie den Gimbal aus.
- **`ctypes` braucht `restype` und `argtypes`.** Ohne sie kürzt ctypes
  64-Bit-Handles auf `int`: `SetupDiGetClassDevsW` lieferte einen kaputten
  Handle und die Enumeration fand null Geräte, dann `OverflowError: int too
  long to convert`. Erst mit vollständigen Signaturen kamen 21 Geräte.
- **Flankenerkennung wirft Dauersignale weg.** `mask & ~prev` ist richtig für
  Tasten, aber falsch für ein Eingabegerät, das seinen Zustand laufend
  wiederholt. Ein 4,5-Sekunden-Block aus 300 Reports wurde so zu einem
  einzigen Impuls. Bei jedem neuen Eingabekanal erst die *Reportrate*
  ansehen, dann die Auswertung wählen.
- **`ReadFile` auf ein HID-Gerät muss GENAU die Report-Länge anfordern.** Ich
  habe 8 Bytes für einen 2-Byte-Report angefordert; der Aufruf scheitert dann
  sofort mit Fehler 1784, und weil der Lese-Thread stumm abbrach, sah es aus,
  als meldete die gesuchte Taste nichts. `hidwin.input_report_length()` holt
  die Länge jetzt vom Treiber.
- **Dauerzustand von Vorgangssignal unterscheiden: über Programmläufe hinweg
  prüfen.** Ein Wert, der nach dem Umschalten stehen bleibt, sieht genauso aus
  wie ein flüchtiges Flag, solange man nur einen Mitschnitt betrachtet. Erst
  der Startwert des *nächsten* Laufs beweist, dass der Zustand bleibt.
- **Ein gekoppeltes, verbundenes BLE-Gerät advertised nicht.** Nach dem Pairing
  verbindet Windows sich selbst, der Scan findet nichts mehr und es sieht aus
  wie „Gerät schläft". Abhilfe: `BLEDevice` selbst bauen und direkt verbinden.
- **Statusmeldungen nicht generisch überschreiben.** Die GUI meldete
  „Verbindung verloren", obwohl die Ursache „nicht gefunden" war — die
  Retry-Meldung hat die präzise Ursache überschrieben und zu einer falschen
  Fehlersuche geführt.
- **`DIGCF_PRESENT` listet nur anwesende Geräte.** Die HID-Schnittstelle eines
  BLE-Geräts existiert erst, wenn es verbunden ist — beim Programmstart danach
  zu suchen geht ins Leere. Erst verbinden, dann suchen, und nachpollen.
- **Gerätenamen können Emojis enthalten** — `sys.stdout.reconfigure(encoding="utf-8")`
  gegen `UnicodeEncodeError` auf der cp1252-Konsole.
- **Nicht in `head` pipen**, solange das Skript noch schreibt: SIGPIPE schneidet
  die Ausgabe mitten im Lauf ab.
- **Ein ENTER vom Kommandostart rutscht durch** und löst die erste Eingabe-
  abfrage sofort aus. Die ersten Sekunden ignorieren.

---

## 10. Offene Punkte

**Das Projektziel ist erreicht:** Zoomrad und alle Tasten sind dekodiert und
reproduzierbar auslesbar. Was bleibt, ist Feinarbeit.

### Für die eigene App

- [ ] Beide Kanäle in einem Prozess zusammenführen: `bleak` für DUML,
      `ctypes`/RawInput für HID
- [ ] Klären, wann `col01` statt `col02` aktiv wird (Modus? Format?)
- [ ] Entscheiden, wie aus den diskreten Zoom-Impulsen eine Geschwindigkeit
      wird (Impulsrate messen)
- [ ] Prüfen, ob sich die Windows-Nebenwirkung unterdrücken lässt
      (RawInput mit `RIDEV_NOLEGACY`?), damit Zoomrad und Shutter nicht
      nebenbei Lautstärke und Vordergrund-App verstellen

### DUML-Restarbeiten

- [ ] `0x04`/`0x10` (`00 22 01 00` / `00 22 01 28`) — Moduswechsel der M-Taste
      vollständig durchschalten und die Zustände benennen
- [ ] `0x04`/`0x50` deuten: trat bei M-Taste *und* Trigger auf
- [ ] Flag-Kombinationen `0x61` und `0x71` reproduzieren (Doppeltipp?)
- [ ] `0x04`/`0x05` (49 B) aufschlüsseln — Lagetelemetrie, Bytes 0–1 sind
      bestätigt bewegungsabhängig
- [ ] `0x05`/`0x06` Bytes 1 und 16–19 deuten (Strom, Betriebszeit?)
- [ ] CRC-16 verifizieren, widersprüchliche `init` klären
      (`0xdf0c` im Code vs. `0x30fb` im Kommentar von `om-research`)

### Kleinkram

- [ ] `FFF3` — bisher stumm. **Erst nach ausdrücklicher Freigabe testen,
      da Schreiben nötig wäre.**
- [ ] `0xFF60` zeigt auch nach dem Bonding keine Characteristics
- [ ] Hersteller-Daten `60 00 00` und Service-Daten `0xFDEE` deuten
- [ ] `0xB200` im HID-Descriptor gegenprüfen — Byte-Dreher für Record (`0x00B2`)?

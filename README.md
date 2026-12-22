<div align="center">

# DJI Osmo Mobile 6 — BLE Protocol

**Das Bluetooth-Protokoll des Osmo Mobile 6, am eigenen Gerät ermittelt** — Joystick, Tasten, Zoomrad und Bewegungssteuerung

**[Deutsch](#deutsch)** · [English](#english)

**Lizenz: [MIT](LICENSE)**

[![Fragen? Komm auf Discord](https://img.shields.io/badge/Discord-Fragen%20und%20Austausch-5865F2?style=for-the-badge&logo=discord&logoColor=white)](https://discord.com/invite/sW4CYXz8QA)

</div>

---

> ### ⚠️ Kein fertiges Projekt
>
> Das hier war **ein Test** — ein Versuch, wie weit man dem Gimbal ohne
> Herstellerunterlagen auf die Finger schauen kann. Es ist bewusst **nicht zu
> Ende gebracht**: Vieles ist nur an einem einzigen Gerät gemessen, einige
> Frames sind unentschlüsselt, die Windows-Nebenwirkung des Pairings ist
> ungelöst, und ob irgendetwas davon auf einem zweiten OM 6 genauso aussieht,
> ist ungeprüft.
>
> Was belegt ist, steht als belegt da; was vermutet ist, steht als Vermutung
> da. Abschnitt 10 in `findings.md` listet, was offen blieb. Wer darauf
> aufbaut, sollte selbst nachmessen.
>
> *This was **a test**, not a finished project — deliberately left incomplete.
> Measured on a single device, several frames are undecoded, the Windows side
> effect of bonding is unsolved, and nothing here was verified against a second
> OM 6. Claims are marked as measured or as
> assumed; section 10 of `findings.en.md` lists what stayed open.*

---

<a name="deutsch"></a>

## Deutsch

Dokumentation des Bluetooth-LE-Protokolls des DJI Osmo Mobile 6, erarbeitet
durch Mitschnitt und Analyse am eigenen Gerät. Ziel ist Interoperabilität:
eigene Anwendungen sollen Joystick, Tasten und Zoomrad auswerten und den
Gimbal bewegen können.

### Was dabei herauskam

Der OM 6 benutzt **zwei Kanäle gleichzeitig**. Das ist der zentrale Befund:
Wer nur einen auswertet, bekommt nie alle Bedienelemente.

| Bedienelement | Kanal | Kodierung |
|---|---|---|
| Joystick, beide Achsen | DUML `0x04/0x57`, Byte 0–3 | int16, ±660 = Vollausschlag |
| M-Taste | DUML, Flag-Bit 1 | Flanke |
| Trigger (hinten) | DUML, Flag-Bit 4 | Flanke |
| Zoomrad reindrücken | DUML `0x04/0x69` | Burst, entprellen |
| Ausrichtung hoch/quer | DUML `0x04/0x27`, Byte 2 | `0x00` quer, `0x10` hoch |
| Akku | DUML `0x05/0x06` | Prozent + Ladezustand |
| **Auslöser (rote Taste)** | **HID**, Bit 5 | Usage `0x00E9` |
| **Zoomrad drehen** | **HID**, Bit 6/7 | Usage `0x022D` / `0x022E` |

Auslöser und Zoomrad kommen **nicht** über DUML, sondern als HID-over-GATT
(`0x1812`). Das setzt eine Kopplung voraus.

**Steuern:** Bewegung über `0x04/0x0C` an `FFF5`, am eigenen OM 6 verifiziert —
der Gimbal dreht sich. Vorzeichen: **positives yaw dreht nach links.**

**Prüfsummen:** Ohne korrekte Prüfsummen verwirft der Gimbal jeden Befehl,
stillschweigend. Beide gegen 10100 empfangene Frames geprüft, alle gültig:

| | Polynom | Startwert | Bereich |
|---|---|---|---|
| CRC-8 | `0x8C` reflektiert | `0x77` | Byte 0–2, Ergebnis in Byte 3 |
| CRC-16 | `0x8408` reflektiert | `0x3692` | alles außer den letzten 2 Byte, LE |

**Was der Gimbal nicht tut:** Er meldet seine Lage nicht zurück. Obwohl er sich
auf Befehl nachweislich dreht, ändert sich auf `FFF4` kein Winkelfeld. Eine App
kann steuern, aber nicht auslesen, wo der Gimbal steht.

### Loslegen

```
pip install bleak
python bleutil.py      # Gimbal suchen, nichts weiter
python om6.py          # Ereignisse im Klartext
python gui.py          # Oberflaeche mit Live-Anzeige und Steuerung
```

Keine Adresse nötig — die Gerätesuche erkennt den Gimbal an Name, Service-UUID
`0xFFF0` und Hersteller-Kennung `0x08AA`, und findet ihn auch dann, wenn er
gekoppelt ist und deshalb keine Advertisements sendet.

**Ohne Gimbal reinschauen:**

```
python gui.py --demo
```

Spielt einen echten Mitschnitt ab, rund 55 Sekunden: Akku, Ausrichtung,
Zoomrad, Auslöser, M-Taste, Trigger und zum Schluss der Joystick in alle vier
Richtungen. Die Schrittnamen der damaligen Messung stehen dabei in der
Kopfzeile.

Was dabei echt ist: der **DUML-Teil** kommt Frame für Frame aus
`guided_raw.tsv` und läuft durch denselben Dekoder wie am Gerät. Die
**Zoomrad- und Auslöser-Ereignisse sind nachgestellt** — sie stehen nicht in
der Datei, denn genau das ist der Kernbefund: Auf `FFF4` kommen sie nicht an.
Die Demo sagt das an der betreffenden Stelle im Protokoll auch an.

### Unterlagen

- **[findings.md](findings.md)** — die vollständige Analyse: Scan, GATT,
  Mitschnitte, Dekodierung, Messprotokolle, offene Punkte
- **[mobile-app.md](mobile-app.md)** — Leitfaden für eine eigene App:
  Gerätesuche, Tastencodes für Android, Rahmenbau, Prüfsummen, Fallstricke

`guided_raw.tsv` liegt bei, damit sich die Dekodierung nachrechnen lässt:
`python control.py` prüft die Prüfsummen gegen diese 10100 Frames. Die übrigen
Rohmitschnitte sind nicht enthalten, ihre Ergebnisse stehen in `findings.md`.

### Voraussetzungen

```
pip install -r requirements.txt     # nur bleak
```

Entwickelt und gemessen unter **Windows 11** mit Python 3.13. Was auf anderen
Systemen davon funktioniert:

| | Windows | Linux / macOS |
|---|---|---|
| DUML über `FFF4` — Joystick, M, Trigger, Raddruck, Ausrichtung, Akku | ja | **ja** |
| Steuern über `FFF5` | ja | **ja** |
| HID — Zoomrad drehen, rote Taste | ja | **nein** |
| Koppeln mit `pair.py` | ja | nein |

Der DUML-Teil ist reines [bleak](https://github.com/hbldh/bleak) und damit
plattformunabhängig. Der HID-Teil nicht: `hidwin.py` greift über SetupAPI und
`hid.dll` auf Windows-Interna zu. `om6.py` meldet dann „HID nicht verfügbar"
und macht mit dem DUML-Teil weiter — es stürzt nicht ab.

`gui.py` braucht zusätzlich Tkinter (unter Linux oft `python3-tk`).

### Die Dateien

| Datei | Wofür |
|---|---|
| `om6.py` | die Bibliothek — vereint beide Kanäle zu einem Ereignisstrom |
| `bleutil.py` | Gerätesuche und Verbindungsauflösung |
| `hidwin.py` | HID-Zugriff über SetupAPI und `hid.dll` |
| `control.py` | baut Befehle, rechnet die Prüfsummen nach |
| `gui.py` | Oberfläche mit Live-Anzeige und Steuerung |
| `demo.py` | spielt den Mitschnitt ab, für `gui.py --demo` |
| `pair.py` | koppeln und entkoppeln — nötig fürs Zoomrad |
| `hidparse.py` | Report-Deskriptor dekodieren, von `pair.py` gebraucht |
| `connect.py` | GATT ansehen — erster Schritt bei einem anderen Modell |
| `listen.py` | eigenen Rohmitschnitt aufzeichnen |
| `sendtest.py` | prüfen, ob Senden am eigenen Gerät wirkt — **schreibt** |
| `requirements.txt` | die eine Abhängigkeit |
| `guided_raw.tsv` | 10100 Frames, Beleg für die Prüfsummen |
| `hid_caps.txt` | HID-Deskriptor beider Collections |

Die Mess- und Einmalwerkzeuge aus der Analyse sind nicht dabei; was sie
ergeben haben, steht in `findings.md`.

### Grundlage

- [`alkersan/om-research`](https://github.com/alkersan/om-research) — DUML über
  BLE, getestet auf OM 2–4. Lieferte Rahmenformat und Vendor-Service.
- [`lochan28/om7-tracker`](https://github.com/lochan28/om7-tracker) (MIT) —
  Osmo Mobile 7 unter Android. Lieferte das Geschwindigkeitskommando und die
  Prüfsummen-Startwerte, die sich hier bestätigt haben.

Abweichungen zu beiden sind in `findings.md` vermerkt — unter anderem stimmt
die von `om-research` genannte CRC-16-Initialisierung `0xdf0c` nicht.

### Hinweise

Alle Geräteadressen in diesem Repository sind Platzhalter
(`AA:BB:CC:DD:EE:FF`), ebenso das Namenssuffix (`OM6-XXXXXX`). Mitschnitte
fremder Geräte sind nicht enthalten.

Diese Arbeit entstand am eigenen Gerät zu Interoperabilitätszwecken. Keine
Verbindung zu DJI, keine Billigung durch DJI. Benutzung auf eigene Gefahr:
Befehle an `FFF5` bewegen echte Hardware.

Fragen, oder willst du eine Beobachtung beisteuern? [Komm auf Discord](https://discord.com/invite/sW4CYXz8QA).

---

<a name="english"></a>

## English

Documentation of the Bluetooth LE protocol of the DJI Osmo Mobile 6, worked out
by capturing and analysing traffic from my own device. The goal is
interoperability: letting your own applications read the joystick, buttons and
zoom wheel, and move the gimbal.

### What came out of it

The OM 6 uses **two channels at the same time**. That is the central finding:
read only one and you will never get all the controls.

| Control | Channel | Encoding |
|---|---|---|
| Joystick, both axes | DUML `0x04/0x57`, bytes 0–3 | int16, ±660 = full deflection |
| M button | DUML, flag bit 1 | edge |
| Trigger (rear) | DUML, flag bit 4 | edge |
| Zoom wheel press | DUML `0x04/0x69` | burst, needs debouncing |
| Orientation portrait/landscape | DUML `0x04/0x27`, byte 2 | `0x00` landscape, `0x10` portrait |
| Battery | DUML `0x05/0x06` | percent + charging |
| **Shutter (red button)** | **HID**, bit 5 | usage `0x00E9` |
| **Zoom wheel rotation** | **HID**, bits 6/7 | usage `0x022D` / `0x022E` |

Shutter and zoom wheel do **not** arrive over DUML but as HID-over-GATT
(`0x1812`). That requires bonding.

**Control:** motion via `0x04/0x0C` written to `FFF5`, verified on my own
OM 6 — the gimbal moves. Sign convention: **positive yaw turns left.**

**Checksums:** without correct checksums the gimbal discards every command,
silently. Both verified against 10100 received frames, all valid:

| | Polynomial | Init | Range |
|---|---|---|---|
| CRC-8 | `0x8C` reflected | `0x77` | bytes 0–2, result in byte 3 |
| CRC-16 | `0x8408` reflected | `0x3692` | everything but the last 2 bytes, LE |

**What the gimbal does not do:** it does not report its attitude. Although it
demonstrably rotates on command, no angle field on `FFF4` changes. An app can
steer it but cannot read back where it is pointing.

### Getting started

```
pip install bleak
python bleutil.py      # find the gimbal, nothing else
python om6.py          # decoded events as plain text
python gui.py          # window with live readout and control
```

No address needed — discovery recognises the gimbal by name, service UUID
`0xFFF0` and manufacturer ID `0x08AA`, and still finds it when it is bonded and
therefore not advertising.

**Take a look without a gimbal:**

```
python gui.py --demo
```

Replays a real capture, about 55 seconds: battery, orientation, zoom wheel,
shutter, M button, trigger, and finally the joystick in all four directions.
The step labels of the original measurement appear in the header.

What is real: the **DUML half** comes frame by frame from `guided_raw.tsv` and
runs through the same decoder as on the device. The **zoom wheel and shutter
events are reconstructed** — they are not in that file, because that is exactly
the central finding: they never arrive on `FFF4`. The demo says so in its log
at the point where it matters.

### Documents

- **[findings.en.md](findings.en.md)** — the full analysis: scan, GATT,
  captures, decoding, measurement logs, open questions
- **[mobile-app.en.md](mobile-app.en.md)** — guide for building your own app:
  device discovery, Android key codes, frame construction, checksums, pitfalls

`guided_raw.tsv` is included so the decoding can be checked:
`python control.py` verifies the checksums against those 10100 frames. The
other raw captures are not included; their results are in `findings.en.md`.

### Requirements

```
pip install -r requirements.txt     # just bleak
```

Developed and measured on **Windows 11** with Python 3.13. What works
elsewhere:

| | Windows | Linux / macOS |
|---|---|---|
| DUML over `FFF4` — joystick, M, trigger, wheel press, orientation, battery | yes | **yes** |
| Control over `FFF5` | yes | **yes** |
| HID — zoom wheel rotation, red button | yes | **no** |
| Bonding via `pair.py` | yes | no |

The DUML half is plain [bleak](https://github.com/hbldh/bleak) and therefore
platform-independent. The HID half is not: `hidwin.py` reaches into Windows
internals through SetupAPI and `hid.dll`. `om6.py` then reports "HID not
available" and carries on with the DUML half — it does not crash.

`gui.py` additionally needs Tkinter (often `python3-tk` on Linux).

### The files

| File | Purpose |
|---|---|
| `om6.py` | the library — merges both channels into one event stream |
| `bleutil.py` | device discovery and connection resolution |
| `hidwin.py` | HID access via SetupAPI and `hid.dll` |
| `control.py` | builds commands, recalculates the checksums |
| `gui.py` | window with live readout and control |
| `demo.py` | replays the capture, for `gui.py --demo` |
| `pair.py` | bond and unbond — required for the zoom wheel |
| `hidparse.py` | decodes the report descriptor, used by `pair.py` |
| `connect.py` | inspect GATT — first step on a different model |
| `listen.py` | record your own raw capture |
| `sendtest.py` | check whether sending works on your unit — **writes** |
| `requirements.txt` | the single dependency |
| `guided_raw.tsv` | 10100 frames, the evidence for the checksums |
| `hid_caps.txt` | HID descriptor of both collections |

The measurement and one-off tools from the analysis are not included; what
they produced is in `findings.en.md`.

### Built on

- [`alkersan/om-research`](https://github.com/alkersan/om-research) — DUML over
  BLE, tested on OM 2–4. Supplied the frame format and the vendor service.
- [`lochan28/om7-tracker`](https://github.com/lochan28/om7-tracker) (MIT) —
  Osmo Mobile 7 on Android. Supplied the speed command and the checksum init
  values, which are confirmed here.

Divergences from both are noted in `findings.en.md` — among them that the
CRC-16 initialisation `0xdf0c` given by `om-research` does not hold.

### Notes

Every device address in this repository is a placeholder
(`AA:BB:CC:DD:EE:FF`), as is the name suffix (`OM6-XXXXXX`). No captures of
third-party devices are included.

This work was done on my own device for interoperability purposes. Not
affiliated with or endorsed by DJI. Use at your own risk: commands written to
`FFF5` move real hardware.

Questions or want to compare notes? [Join the Discord](https://discord.com/invite/sW4CYXz8QA).

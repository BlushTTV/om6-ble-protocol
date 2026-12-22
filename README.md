# DJI Osmo Mobile 6 — BLE-Protokoll

Dokumentation des Bluetooth-LE-Protokolls des DJI Osmo Mobile 6, erarbeitet
durch Mitschnitt und Analyse am eigenen Gerät. Ziel ist Interoperabilität:
eigene Anwendungen sollen Joystick, Tasten und Zoomrad auswerten und den
Gimbal bewegen können.

*English summary: Reverse-engineered BLE protocol of the DJI Osmo Mobile 6
gimbal — joystick, buttons, zoom wheel, orientation, battery, and verified
motion control over DUML. Documentation is in German; the code and the
protocol tables are self-explanatory. See `mobile-app.md` for an
implementation guide.*

## Was dabei herauskam

Der OM 6 benutzt **zwei** Kanäle gleichzeitig. Das ist der zentrale Befund:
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

### Steuern

Bewegung über `0x04/0x0C` an `FFF5`, am eigenen OM 6 verifiziert — der Gimbal
dreht sich. Vorzeichen: **positives yaw dreht nach links.**

### Prüfsummen

Ohne korrekte Prüfsummen verwirft der Gimbal jeden Befehl, stillschweigend.
Beide gegen 10100 empfangene Frames geprüft, alle gültig:

| | Polynom | Startwert | Bereich |
|---|---|---|---|
| CRC-8 | `0x8C` reflektiert | `0x77` | Byte 0–2, Ergebnis in Byte 3 |
| CRC-16 | `0x8408` reflektiert | `0x3692` | alles außer den letzten 2 Byte, LE |

### Was der Gimbal nicht tut

Er **meldet seine Lage nicht zurück**. Obwohl er sich auf Befehl nachweislich
dreht, ändert sich auf `FFF4` kein Winkelfeld. Eine App kann steuern, aber
nicht auslesen, wo der Gimbal steht.

## Loslegen

```
pip install bleak
python bleutil.py      # Gimbal suchen, nichts weiter
python om6.py          # Ereignisse im Klartext
python gui.py          # Oberflaeche mit Live-Anzeige und Steuerung
```

Keine Adresse nötig — die Geräte­suche erkennt den Gimbal an Name, Service-UUID
`0xFFF0` und Hersteller-Kennung `0x08AA`, und findet ihn auch dann, wenn er
gekoppelt ist und deshalb keine Advertisements sendet.

## Unterlagen

- **[findings.md](findings.md)** — die vollständige Analyse: Scan, GATT,
  Mitschnitte, Dekodierung, Messprotokolle, offene Punkte
- **[mobile-app.md](mobile-app.md)** — Leitfaden für eine eigene App:
  Gerätesuche, Tastencodes für Android, Rahmenbau, Prüfsummen, Fallstricke

Die Rohdaten (`*.tsv`, `capture.log`) liegen bei, damit sich die Dekodierung
nachrechnen lässt. `python control.py` prüft die Prüfsummen gegen
`guided_raw.tsv`.

## Grundlage

- [`alkersan/om-research`](https://github.com/alkersan/om-research) — DUML über
  BLE, getestet auf OM 2–4. Lieferte Rahmenformat und Vendor-Service.
- [`lochan28/om7-tracker`](https://github.com/lochan28/om7-tracker) (MIT) —
  Osmo Mobile 7 unter Android. Lieferte das Geschwindigkeitskommando und die
  Prüfsummen-Startwerte, die sich hier bestätigt haben.

Abweichungen zu beiden sind in `findings.md` vermerkt — unter anderem stimmt
die von `om-research` genannte CRC-16-Initialisierung `0xdf0c` nicht.

## Hinweise

Alle Geräteadressen in diesem Repository sind Platzhalter
(`AA:BB:CC:DD:EE:FF`), ebenso das Namenssuffix (`OM6-XXXXXX`). Mitschnitte
fremder Geräte sind nicht enthalten.

Diese Arbeit entstand am eigenen Gerät zu Interoperabilitätszwecken. Keine
Verbindung zu DJI, keine Billigung durch DJI. Benutzung auf eigene Gefahr:
Befehle an `FFF5` bewegen echte Hardware.

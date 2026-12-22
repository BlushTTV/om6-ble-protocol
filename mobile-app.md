# OM6 auf dem Handy — was übertragbar ist und was nicht

Kurzfassung für eine eigene Android- oder iOS-App. Die Protokolldetails stehen
vollständig in `findings.md`; hier steht nur, was beim Wechsel auf ein Handy
anders wird.


> **Kein fertiges Projekt.** Das hier war ein Test, bewusst nicht zu Ende
> gebracht — an einem einzigen Gerät gemessen, mit offenen Punkten in
> Abschnitt 10. Fragen gern [auf Discord](https://discord.com/invite/sW4CYXz8QA).

*English version: [mobile-app.en.md](mobile-app.en.md)*

## Das Gerät

```
Name     OM6-XXXXXX
Adresse  AA:BB:CC:DD:EE:FF        (auf iOS nicht sichtbar, siehe unten)
Service  0000FFF0-0000-1000-8000-00805F9B34FB
  FFF4   Notify  -> hier kommt alles rein
  FFF5   Write   -> Kommandos (Bewegung hier verifiziert)
  FFF3   Notify + Write, meldet sich nie von selbst
```

## Was 1:1 funktioniert: der DUML-Kanal

Alles über `FFF4` ist plattformunabhängig — reines BLE-GATT, kein
Windows-Spezifikum. Auf Android (`BluetoothGatt`) und iOS (`CoreBluetooth`)
identisch nutzbar.

| Eingabe | Frame | Dekodierung |
|---|---|---|
| Joystick X | `0x04/0x57` | `int16 LE` Payload-Byte 0–1, ±660 = Vollausschlag |
| Joystick Y | `0x04/0x57` | `int16 LE` Payload-Byte 2–3, ±660 |
| M-Taste | `0x04/0x57` | Payload-Byte 4, Bit 1, **Flanke** |
| Trigger | `0x04/0x57` | Payload-Byte 4, Bit 4, **Flanke** |
| Zoomrad drücken | `0x04/0x69` | Ereignis, Burst von 3 Frames, entprellen |
| Hoch-/Querformat | `0x04/0x27` | Payload-Byte 2: `0x00` quer, `0x10` hoch |
| Akku | `0x05/0x06` | Payload-Byte 0 = Prozent, Byte 39 = lädt |

Bit 0 des Flag-Bytes ist immer gesetzt und gehört zu keiner Taste.

Rahmenformat, Prüfsummen und alles Weitere: `findings.md`, Abschnitt 5.
Die Python-Dekodierung in `om6.py` ist bewusst kurz gehalten und lässt sich
direkt nach Kotlin oder Swift übertragen — `_on_duml()` ist die ganze Logik.

## Was nicht übertragbar ist: der HID-Kanal

**Zoomrad (drehen) und Shutter (rote Taste) kommen NICHT über `FFF4`.**
Sie laufen über HID-over-GATT (Service `0x1812`), und das ist der Knackpunkt:

- Unter Windows übernimmt die HID-Klassentreiber das Profil nach dem Pairing
  und gibt es über die GATT-API **nicht mehr heraus**. Deshalb der Umweg über
  SetupAPI und `hid.dll` in `hidwin.py`.
- **Android und iOS machen dasselbe.** Ein gebondetes HOGP-Gerät wird vom
  Betriebssystem beansprucht; `0x1812` ist für normale Apps gesperrt. Android
  liefert für diesen Service keine Characteristics, iOS blendet ihn komplett
  aus (CoreBluetooth gibt HID-Services grundsätzlich nicht an Apps weiter).

Das heißt für eine Handy-App konkret:

> Zoomrad und rote Taste sind auf Android und iOS **voraussichtlich nicht
> erreichbar**, solange man beim normalen BLE-API bleibt. Das ist aus den
> Windows-Messungen abgeleitet und auf dem Handy **nicht nachgeprüft** —
> es sollte früh getestet werden, weil es die App-Idee stark beeinflusst.

Mögliche Auswege:

- **Android, KeyEvents**: Die Tasten erscheinen dem System als
  Multimedia-Fernbedienung. Eine App im Vordergrund kann die KeyEvents
  abfangen (`KEYCODE_ZOOM_IN`/`ZOOM_OUT`, `VOLUME_UP`/`VOLUME_DOWN`,
  `MEDIA_PLAY_PAUSE`). Das ist kein BLE-Zugriff, sondern das Abgreifen
  dessen, was Android aus dem HID-Report macht. **Praktisch bestätigt**:
  `om7-tracker` (siehe unten) führt für genau diesen Fall ein `keyCode`-Feld
  und ein `onKey(keyCode)` — mit dem Kommentar, dass der Auslöser bei manchen
  Gimbals als Lautstärketaste ankommt. Das ist also ein real benutzter Weg,
  kein theoretischer.
- **iOS**: Dort gibt es diese Möglichkeit nicht. Realistisch bleibt nur,
  auf Zoomrad und Shutter zu verzichten.
- **Nicht koppeln**: Ohne Bonding ist `0x1812` unsichtbar, `FFF0` funktioniert
  trotzdem. Dann hat man den DUML-Teil ohne Nebenwirkungen — und ohne Zoomrad.

## Beim OM 7 ist das anders — und warum das für den OM 6 nicht hilft

Fremde Quelle, nicht selbst nachgemessen: Das Android-Projekt
[`lochan28/om7-tracker`](https://github.com/lochan28/om7-tracker) (MIT) liest
beim **Osmo Mobile 7** das Zoomrad **über DUML** aus, im selben Frame wie den
Joystick:

```kotlin
// ButtonLogic.kt, Payload-Offsets wie bei uns
val b4 = p[4].toInt() and 0xFF
val b5 = p[5].toInt() and 0xFF
val upHold    = b5 and 0x03 != 0     // Halten begonnen
val upEvent   = b4 and 0x80 != 0     // Halten beendet / kurzer Druck
val downHold  = b5 and 0x18 != 0
val downEvent = b5 and 0x04 != 0
```

Deren Joystick-Dekodierung (`int16 LE` Byte 0–1 und 2–3, geteilt durch **660**)
ist identisch zu unserer — die Byte-Offsets sind also vergleichbar.

**Beim OM 6 ist dort nichts.** Nachgeprüft an unserem geführten Mitschnitt:
In **6077** Frames von `0x04/0x57` sind die Payload-Bytes 5, 6 und 7
durchgehend konstant; während der Zoom-Schritte bleibt Byte 4 auf `0x01`.
Dieser Mitschnitt entstand **vor dem Pairing**, es liegt also nicht daran, dass
Windows HID beansprucht.

Der Unterschied ist am Gerätetyp ablesbar — Frame `0x04/0x1C`, Payload-Byte 0:

| Wert | Modell |
|---|---|
| `0x47` | **Osmo Mobile 6** (hier gemessen, 760 Frames) |
| `0x6A` | Osmo Mobile 7 (laut `om7-tracker`) |

Für eine App, die beide Modelle unterstützen soll, ist das der Schalter:
Beim OM 7 kommt Zoom über DUML, beim OM 6 über HID.

## Was `om7-tracker` sonst für deine App belegt

Nützlich, weil es eine echte Android-App ist, die genau diesen Weg geht:

- **Kein Handshake, kein Heartbeat, keine Aktivierung.** Nach dem Verbinden
  nur `requestMtu(247)`, `discoverServices()` und das Einschalten der
  Notifications. Danach sendet die App nichts mehr, außer sie will den Gimbal
  bewegen. Das bestätigt unsere Beobachtung: Der Gimbal schickt von selbst.
- **Es abonniert `FFF4` und `FFF5`** (falls notify-fähig), `FFF3` nur optional.
  Unsere Messung passt dazu: `FFF3` meldet sich nie von selbst.
- **`0x1812` wird bewusst nicht verwendet.**
- **Bewegungsbefehle**: `0x04/0x0C`, 8 Byte — yaw/roll/pitch als `int16 LE` in
  0,1 °/s, dann `0x80`, dann Dauer in 0,1 s; an `FFF5` ohne Antwort, 25× pro
  Sekunde wiederholt.
- **Praktische Hürde**: Nur **eine** App kann den Gimbal gleichzeitig steuern.
  DJI Mimo muss zwangsbeendet werden, sonst teilt es die Verbindung im
  Hintergrund.
- **CRC**: Dieses Projekt nennt crc8 mit Startwert `0x77` (Polynom `0x8C`) und
  crc16 mit Startwert `0x3692` (Polynom `0x8408`). `om-research` nennt für
  crc16 `0xdf0c`. **Geklärt:** Die Werte aus `om7-tracker` stimmen, geprüft an
  10100 empfangenen Frames (alle gültig); `0xdf0c` passt nicht.

## Den Gimbal finden — niemals die Adresse einprogrammieren

Alles in diesem Dokument gilt modellweit, nicht nur für ein Exemplar.
Gerätespezifisch sind nur die **Adresse** und die **Kopplung**. Die App muss
also suchen. Drei Merkmale stehen im Advertisement:

| Merkmal | Wert |
|---|---|
| Name | beginnt mit `OM6` |
| Service-UUID | `0000fff0-0000-1000-8000-00805f9b34fb` |
| Company ID | `0x08AA` (**nicht** DJIs bekannte `0x05A1`) |

Nicht allein auf den Namen filtern: Der OM 6 sendet zusätzlich ein
iBeacon-ähnliches Advertisement **ohne** Namen. Am robustesten ist der Filter
auf die Service-UUID `0xFFF0`, denn den braucht die App ohnehin.

Praktisch: Byte 3–8 der Herstellerdaten *sind* die BLE-Adresse, in derselben
Reihenfolge. Unter iOS gibt es überhaupt keine MAC-Adresse, dort geht es
ohnehin nur über Name und Service-UUID.

**Falle:** Ein gekoppeltes, verbundenes Gerät sendet keine Advertisements. Ein
reiner Scan findet es dann nie. Android: `BluetoothAdapter.getBondedDevices()`
bzw. `getRemoteDevice(mac)`. iOS: `retrieveConnectedPeripherals(withServices:)`
oder `retrievePeripherals(withIdentifiers:)`.

**Modell absichern:** Die Firmware lässt sich nicht abfragen — der Device
Information Service liefert nur `"DJI"`, keine Modellnummer, keine Revision,
keine Seriennummer. Der einzige Modellkennzeichner ist `0x04/0x1C`, Byte 0:
OM 6 meldet `0x47`, OM 7 laut `om7-tracker` `0x6A`. Danach sollte die App nach
dem Verbinden prüfen, bevor sie Befehle sendet.

Nicht filtern sollte die App auf das Namenssuffix (`OM6-XXXXXX`) — ob das ein
Modell-/Chargenkürzel oder gerätespezifisch ist, ist ungeklärt.

## Den Gimbal steuern — am OM 6 verifiziert

Nicht nur lesen: Der Gimbal lässt sich bewegen. Am eigenen Gerät nachgewiesen.

**Schreiben an** `0000fff5-0000-1000-8000-00805f9b34fb`, ohne Antwort
(`WRITE_TYPE_NO_RESPONSE` bzw. `writeValueWithoutResponse`).

Rahmen für „drehen mit Geschwindigkeit":

```
55 15 04 A9 02 04 <seq lo hi> 00 04 0C <yaw i16> <roll i16> <pitch i16> 80 <dauer> <crc16 lo hi>
```

| Feld | Wert |
|---|---|
| Absender | `0x02` (die App) |
| Empfänger | `0x04` (Gimbal-Platine) |
| Flags | `0x00` (keine Antwort erwartet) |
| cmd_set / cmd | `0x04` / `0x0C` |
| yaw, roll, pitch | `int16` little-endian, Einheit 0,1 °/s |
| Modus | `0x80` (Geschwindigkeit) |
| Dauer | 1 Byte, Einheit 0,1 s — `0x02` = 0,2 s |

Das Kommando alle 40 ms wiederholen (25 Hz), solange der Nutzer zieht, und
beim Loslassen **einmal mit allen Achsen auf 0** senden. Die Dauer `0x02` ist
etwas länger als das Sendeintervall, dadurch läuft die Bewegung rund.

**Vorzeichen, am Gerät gemessen:** positives `yaw` dreht nach **links**
(gegen den Uhrzeigersinn von oben). Wer „nach rechts ziehen = nach rechts
schwenken" will, muss das Vorzeichen umdrehen. Für `pitch` und `roll` ist das
Vorzeichen ungeprüft.

### Prüfsummen

Ohne korrekte Prüfsummen verwirft der Gimbal jeden Befehl, und zwar
stillschweigend. Beide an 10100 empfangenen Frames verifiziert:

| | Polynom | Startwert | Bereich |
|---|---|---|---|
| CRC-8 | `0x8C` reflektiert | `0x77` | Byte 0–2, Ergebnis in Byte 3 |
| CRC-16 | `0x8408` reflektiert | `0x3692` | alles außer den letzten 2 Byte, LE |

```kotlin
fun crc8(data: ByteArray, init: Int = 0x77): Int {
    var c = init
    for (b in data) {
        c = c xor (b.toInt() and 0xFF)
        repeat(8) { c = if (c and 1 != 0) (c shr 1) xor 0x8C else c shr 1 }
    }
    return c and 0xFF
}

fun crc16(data: ByteArray, init: Int = 0x3692): Int {
    var c = init
    for (b in data) {
        c = c xor (b.toInt() and 0xFF)
        repeat(8) { c = if (c and 1 != 0) (c shr 1) xor 0x8408 else c shr 1 }
    }
    return c and 0xFFFF
}
```

Der Wert `0xdf0c` aus `alkersan/om-research` passt **nicht**.

### Was der Gimbal NICHT zurückmeldet

Er bewegt sich, meldet die Bewegung aber nicht. Auf `FFF4` ändert sich beim
Drehen kein Lagefeld — `0x04/0x6F` bleibt durchgehend null, und kein `int16`
irgendeines Frames wandert bei Links- und Rechtsdrehung gegenläufig. Eine App
kann also steuern, aber nicht nachlesen, wo der Gimbal gerade steht. Wer das
braucht, muss es über `FFF3` gezielt anfragen — dort kam bisher nie etwas an.

## Die Android-Tastencodes — belegte Kette

Vollständig nachgeprüft, Stufe für Stufe:

| OM 6 sendet (HID Consumer Usage) | Linux-Keycode | Generic.kl | Android |
|---|---|---|---|
| `0x022D` AC Zoom In — **Zoomrad hoch** | `KEY_ZOOMIN` 418 | `key 418 ZOOM_IN` | `KEYCODE_ZOOM_IN` |
| `0x022E` AC Zoom Out — **Zoomrad runter** | `KEY_ZOOMOUT` 419 | `key 419 ZOOM_OUT` | `KEYCODE_ZOOM_OUT` |
| `0x00E9` Volume Increment — **rote Taste** | `KEY_VOLUMEUP` 115 | `key 115 VOLUME_UP` | `KEYCODE_VOLUME_UP` |

Die Usages stammen aus dem Report-Deskriptor des Geräts selbst (beide
Collections, `hidwin.py`). Die Linux-Zuordnung `0x22D → KEY_ZOOMIN` steht in
`drivers/hid/hid-input.c`. Die Generic.kl-Zeilen sind wörtlich aus AOSP.

Unabhängige Gegenprobe: Windows **tut** genau das, was diese Usages ansagen —
die rote Taste verstellt die Lautstärke, das Zoomrad zoomt die
Vordergrundanwendung. Die gemessene Wirkung passt also zur deklarierten Usage.

Nicht gemessene Bits des Deskriptors: `0x00CD` Play/Pause (Bit 0), `0xB200`
(Bit 1, vermutlich vertauschtes `0x00B2` Record), `0x00A0` (Bit 2), `0x0082`
(Bit 3), `0x00EA` Volume Decrement (Bit 4). Diese fünf hat keine der
gemessenen Bedienungen ausgelöst.

Im Code sollte man die Konstanten `KeyEvent.KEYCODE_ZOOM_IN` usw. verwenden,
nicht die Zahlenwerte — letztere stammen aus der Doku und wurden nicht im
Quelltext gegengelesen.

**Wichtige Einschränkung:** `KEYCODE_VOLUME_UP` wird vom System selbst
verwendet. Eine App im Vordergrund kann es in `onKeyDown` abfangen und mit
`return true` verbrauchen, aber nur im Vordergrund. `ZOOM_IN`/`ZOOM_OUT`
belegt das System nicht, die sind unkritischer.

## Das Zoomrad richtig auswerten

Der Fehler, der mich hier am meisten Zeit gekostet hat, und der sich auf jeder
Plattform wiederholen würde:

Das Rad ist **kein Rastgeber mit Einzelimpulsen**. Es sendet, solange man
dreht, alle ~15 ms (~67/s) denselben Report erneut. Wer nur Flanken auswertet
(`mask & ~prev`), macht aus 4,5 Sekunden Drehen mit 300 Reports **einen
einzigen Impuls**.

Richtig: Richtung aus dem *aktuellen* Stand ablesen, Ereignis nur bei
Richtungs**wechsel**, Dauer über die verstrichene Zeit messen. Eine Position
oder Schrittzahl liefert das Rad nicht — trotz endloser Mechanik.

## Verbinden

- **Android**: Adresse direkt nutzbar, wie unter Windows.
- **iOS**: CoreBluetooth gibt **keine MAC-Adresse** heraus, nur eine
  app-spezifische UUID. Das Gerät muss also über Namen (`OM6-…`) oder über
  die beworbenen Service-UUIDs (`0xFFF0`) gesucht werden. Die hier notierte
  Adresse ist auf iOS wertlos.
- **Gekoppelte Geräte advertisen nicht**, solange sie verbunden sind. Unter
  Windows brauchte es dafür einen Direktverbindungs-Umweg (`bleutil.py`);
  auf Android gibt es dafür `getRemoteDevice(address)`, auf iOS
  `retrievePeripherals(withIdentifiers:)` bzw. `retrieveConnectedPeripherals`.
  **Ohne diesen Weg findet die App ein eingeschaltetes Gerät nie.**

## Wie das Protokoll erarbeitet wurde

Die Dekodierung entstand durch reines **Mitlesen** — über die gesamte Analyse
wurde nichts an den Gimbal gesendet. Erst nachdem Rahmenbau und beide
Prüfsummen an 10100 empfangenen Frames nachgerechnet waren, wurde der erste
Schreibzugriff auf `FFF5` gewagt. Das ist die empfehlenswerte Reihenfolge:
Ein falsches CRC verwirft der Gimbal stillschweigend, und man sucht den Fehler
dann an der falschen Stelle.

Was noch fehlt: Modus wechseln, Nachführmodi, Lageabfrage. Das
Referenzprojekt `alkersan/om-research` hat weitere Kommandos für OM 2–4,
deren Gültigkeit für den OM 6 ungeprüft ist.

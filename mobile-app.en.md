# OM 6 on a phone — what carries over and what does not

A condensed guide for building your own Android or iOS app. The full protocol
details are in `findings.en.md`; this document only covers what changes when
you move from a PC to a phone.

*Deutsche Fassung: [mobile-app.md](mobile-app.md)*

> **Not a finished project.** This was a test, deliberately left incomplete —
> measured on a single device, with open questions in section 10. Questions
> welcome [on Discord](https://discord.com/invite/sW4CYXz8QA).


## The device

```
Name     OM6-XXXXXX
Address  AA:BB:CC:DD:EE:FF        (not visible on iOS, see below)
Service  0000FFF0-0000-1000-8000-00805F9B34FB
  FFF4   Notify  -> everything arrives here
  FFF5   Write   -> commands (motion verified here)
  FFF3   Notify + Write, never sends anything on its own
```

## What works unchanged: the DUML channel

Everything on `FFF4` is platform-independent — plain BLE GATT, nothing
Windows-specific. Usable identically from Android (`BluetoothGatt`) and iOS
(`CoreBluetooth`).

| Input | Frame | Decoding |
|---|---|---|
| Joystick X | `0x04/0x57` | `int16 LE` payload bytes 0–1, ±660 = full deflection |
| Joystick Y | `0x04/0x57` | `int16 LE` payload bytes 2–3, ±660 |
| M button | `0x04/0x57` | payload byte 4, bit 1, **edge** |
| Trigger | `0x04/0x57` | payload byte 4, bit 4, **edge** |
| Zoom wheel press | `0x04/0x69` | event, burst of 3 frames, needs debouncing |
| Portrait/landscape | `0x04/0x27` | payload byte 2: `0x00` landscape, `0x10` portrait |
| Battery | `0x05/0x06` | payload byte 0 = percent, byte 39 = charging |

Bit 0 of the flag byte is always set and belongs to no button.

Frame format, checksums and the rest: `findings.en.md`, section 5. The Python
decoder in `om6.py` is deliberately short and ports directly to Kotlin or
Swift — `_on_duml()` is the entire logic.

## What does not carry over: the HID channel

**The zoom wheel (rotation) and the shutter (red button) do NOT arrive on
`FFF4`.** They travel over HID-over-GATT (service `0x1812`), and that is the
sticking point:

- On Windows the HID class driver claims the profile after bonding and does
  **not** hand it back through the GATT API. Hence the detour via SetupAPI and
  `hid.dll` in `hidwin.py`.
- **Android and iOS do the same thing.** A bonded HOGP device is claimed by the
  operating system; `0x1812` is off limits to ordinary apps. Android returns no
  characteristics for that service, and iOS hides it entirely (CoreBluetooth
  does not expose HID services to apps at all).

What that means in practice for a phone app:

> The zoom wheel and the red button are **probably unreachable** on Android and
> iOS as long as you stay with the normal BLE API. That is inferred from the
> Windows measurements and has **not been verified on a phone** — test it
> early, because it strongly affects what the app can be.

Possible ways around it:

- **Android, KeyEvents**: the buttons appear to the system as a multimedia
  remote. A foreground app can intercept the key events
  (`KEYCODE_ZOOM_IN`/`ZOOM_OUT`, `VOLUME_UP`/`VOLUME_DOWN`,
  `MEDIA_PLAY_PAUSE`). That is not BLE access but picking up what Android makes
  of the HID report. **Confirmed in practice**: `om7-tracker` (see below)
  carries a `keyCode` field and an `onKey(keyCode)` for exactly this case, with
  a comment that on some gimbals the shutter arrives as a volume key. So this
  is a route people actually use, not a theoretical one.
- **iOS**: no such option. Realistically you have to do without the zoom wheel
  and the shutter.
- **Do not bond**: without bonding `0x1812` is invisible while `FFF0` still
  works. You get the DUML half with no side effects — and no zoom wheel.

## The OM 7 does this differently — and why that does not help for the OM 6

Third-party source, not measured here: the Android project
[`lochan28/om7-tracker`](https://github.com/lochan28/om7-tracker) (MIT) reads
the zoom wheel of the **Osmo Mobile 7** over **DUML**, in the same frame as the
joystick:

```kotlin
// ButtonLogic.kt, same payload offsets as here
val b4 = p[4].toInt() and 0xFF
val b5 = p[5].toInt() and 0xFF
val upHold    = b5 and 0x03 != 0     // hold started
val upEvent   = b4 and 0x80 != 0     // hold ended / short press
val downHold  = b5 and 0x18 != 0
val downEvent = b5 and 0x04 != 0
```

Their joystick decoding (`int16 LE` bytes 0–1 and 2–3, divided by **660**) is
identical to the one here, so the byte offsets are comparable.

**On the OM 6 there is nothing there.** Checked against the guided capture: in
**6077** frames of `0x04/0x57` payload bytes 5, 6 and 7 are constant
throughout, and byte 4 stays at `0x01` during both zoom steps. That capture
predates bonding, so it is not a case of Windows claiming HID.

The difference is readable from the device type — frame `0x04/0x1C`, payload
byte 0:

| Value | Model |
|---|---|
| `0x47` | **Osmo Mobile 6** (measured here, 760 frames) |
| `0x6A` | Osmo Mobile 7 (per `om7-tracker`) |

For an app meant to support both models, that is the switch: on the OM 7 zoom
comes over DUML, on the OM 6 over HID.

## What else `om7-tracker` establishes for your app

Useful because it is a real Android app taking exactly this route:

- **No handshake, no heartbeat, no activation.** After connecting it only does
  `requestMtu(247)`, `discoverServices()` and enables notifications. After that
  the app sends nothing unless it wants to move the gimbal. This matches the
  observation here: the gimbal pushes on its own.
- **It subscribes to `FFF4` and `FFF5`** (if notify-capable), `FFF3` only
  optionally. Our measurement agrees: `FFF3` never sends anything by itself.
- **`0x1812` is deliberately not used.**
- **Motion commands**: `0x04/0x0C`, 8 bytes — yaw/roll/pitch as `int16 LE` in
  0.1 °/s, then `0x80`, then duration in 0.1 s; written to `FFF5` without
  response, repeated 25 times a second.
- **Practical obstacle**: only **one** app can control the gimbal at a time.
  DJI Mimo has to be force-stopped, otherwise it shares the connection in the
  background.
- **CRC**: that project gives crc8 with init `0x77` (polynomial `0x8C`) and
  crc16 with init `0x3692` (polynomial `0x8408`). `om-research` gives `0xdf0c`
  for crc16. **Resolved:** the values from `om7-tracker` are correct, verified
  against 10100 received frames (all valid); `0xdf0c` does not hold.

## Finding the gimbal — never hard-code the address

Everything in this document holds for the model, not just one unit. Only the
**address** and the **bonding** are device-specific, so the app has to search.
Three features are available in the advertisement:

| Feature | Value |
|---|---|
| Name | starts with `OM6` |
| Service UUID | `0000fff0-0000-1000-8000-00805f9b34fb` |
| Company ID | `0x08AA` (**not** DJI's well-known `0x05A1`) |

Do not filter on the name alone: the OM 6 also sends an iBeacon-like
advertisement **without** a name. The most robust filter is the service UUID
`0xFFF0`, which the app needs anyway.

Handy: bytes 3–8 of the manufacturer data *are* the BLE address, in the same
order. On iOS there is no MAC address at all, so there you have to go by name
and service UUID regardless.

**Pitfall:** a bonded, connected device sends no advertisements. A plain scan
will never find it. Android: `BluetoothAdapter.getBondedDevices()` or
`getRemoteDevice(mac)`. iOS: `retrieveConnectedPeripherals(withServices:)` or
`retrievePeripherals(withIdentifiers:)`.

**Confirm the model:** the firmware cannot be queried — the Device Information
Service only returns `"DJI"`, no model number, no revision, no serial. The only
model identifier is `0x04/0x1C`, byte 0: the OM 6 reports `0x47`, the OM 7
reports `0x6A` per `om7-tracker`. Check that after connecting, before sending
commands.

The app should not filter on the name suffix (`OM6-XXXXXX`) — whether that is a
model/batch code or device-specific was never settled.

## Controlling the gimbal — verified on the OM 6

Not just reading: the gimbal can be moved. Demonstrated on the actual device.

**Write to** `0000fff5-0000-1000-8000-00805f9b34fb`, without response
(`WRITE_TYPE_NO_RESPONSE` or `writeValueWithoutResponse`).

Frame for "rotate at a given speed":

```
55 15 04 A9 02 04 <seq lo hi> 00 04 0C <yaw i16> <roll i16> <pitch i16> 80 <dur> <crc16 lo hi>
```

| Field | Value |
|---|---|
| Sender | `0x02` (the app) |
| Receiver | `0x04` (gimbal board) |
| Flags | `0x00` (no response expected) |
| cmd_set / cmd | `0x04` / `0x0C` |
| yaw, roll, pitch | `int16` little-endian, unit 0.1 °/s |
| Mode | `0x80` (speed) |
| Duration | 1 byte, unit 0.1 s — `0x02` = 0.2 s |

Repeat the command every 40 ms (25 Hz) for as long as the user is dragging, and
send it **once with all axes at 0** on release. The duration `0x02` is slightly
longer than the send interval, which keeps the motion smooth.

**Sign convention, measured on the device:** positive `yaw` turns **left**
(counter-clockwise seen from above). If you want "drag right = pan right" you
have to invert it. The sign for `pitch` and `roll` is untested.

### Checksums

Without correct checksums the gimbal discards every command, silently. Both
verified against 10100 received frames:

| | Polynomial | Init | Range |
|---|---|---|---|
| CRC-8 | `0x8C` reflected | `0x77` | bytes 0–2, result in byte 3 |
| CRC-16 | `0x8408` reflected | `0x3692` | everything but the last 2 bytes, LE |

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

The value `0xdf0c` from `alkersan/om-research` does **not** work.

### What the gimbal does NOT report back

It moves, but it does not report the movement. Nothing on `FFF4` changes to
reflect attitude while rotating — `0x04/0x6F` stays all zeros, and no `int16`
in any frame moves in opposite directions for left and right rotation. So an
app can steer the gimbal but cannot read where it currently points. If you need
that, you have to request it specifically over `FFF3` — which has never sent
anything so far.

## The Android key codes — established chain

Verified stage by stage:

| OM 6 sends (HID consumer usage) | Linux keycode | Generic.kl | Android |
|---|---|---|---|
| `0x022D` AC Zoom In — **zoom wheel up** | `KEY_ZOOMIN` 418 | `key 418 ZOOM_IN` | `KEYCODE_ZOOM_IN` |
| `0x022E` AC Zoom Out — **zoom wheel down** | `KEY_ZOOMOUT` 419 | `key 419 ZOOM_OUT` | `KEYCODE_ZOOM_OUT` |
| `0x00E9` Volume Increment — **red button** | `KEY_VOLUMEUP` 115 | `key 115 VOLUME_UP` | `KEYCODE_VOLUME_UP` |

The usages come from the device's own report descriptor (both collections, via
`hidwin.py`). The Linux mapping `0x22D → KEY_ZOOMIN` is in
`drivers/hid/hid-input.c`. The Generic.kl lines are quoted verbatim from AOSP.

Independent cross-check: Windows **does** exactly what these usages announce —
the red button changes the volume, the zoom wheel zooms the foreground
application. The measured effect matches the declared usage.

Descriptor bits never observed firing: `0x00CD` Play/Pause (bit 0), `0xB200`
(bit 1, probably a byte-swapped `0x00B2` Record), `0x00A0` (bit 2), `0x0082`
(bit 3), `0x00EA` Volume Decrement (bit 4). None of the measured controls
triggered these five.

Use the constants (`KeyEvent.KEYCODE_ZOOM_IN` and so on) in code rather than
the numeric values — the numbers come from the documentation and were not
cross-read against the source.

**Important limitation:** `KEYCODE_VOLUME_UP` is used by the system itself. A
foreground app can intercept it in `onKeyDown` and consume it with
`return true`, but only in the foreground. `ZOOM_IN`/`ZOOM_OUT` are not claimed
by the system and are less fraught.

## Reading the zoom wheel correctly

The mistake that cost the most time here, and that would repeat on every
platform:

The wheel is **not a detented encoder sending single pulses**. While you turn
it, it resends the same report every ~15 ms (~67/s). If you only look at edges
(`mask & ~prev`), 4.5 seconds of turning with 300 reports collapses into **one
single pulse**.

Correct approach: read the direction from the *current* state, emit an event
only on a direction **change**, and measure duration from elapsed time. The
wheel reports no position and no step count, despite its endless mechanism.

## Connecting

- **Android**: the address is usable directly, as on Windows.
- **iOS**: CoreBluetooth exposes **no MAC address**, only an app-specific UUID.
  The device therefore has to be found by name (`OM6-…`) or by the advertised
  service UUIDs (`0xFFF0`). Any address noted here is worthless on iOS.
- **Bonded devices do not advertise** while they are connected. On Windows this
  needed a direct-connection detour (`bleutil.py`); on Android there is
  `getRemoteDevice(address)`, on iOS `retrievePeripherals(withIdentifiers:)` or
  `retrieveConnectedPeripherals`. **Without that route the app will never find
  a device that is switched on.**

## How this protocol was worked out

The decoding came from pure **listening** — nothing was sent to the gimbal
during the entire analysis. Only after the frame construction and both
checksums had been recalculated against 10100 received frames was the first
write to `FFF5` attempted. That is the order to recommend: a wrong CRC is
discarded silently, and you end up looking for the fault in the wrong place.

Still missing: switching modes, tracking modes, querying attitude. The
reference project `alkersan/om-research` has further commands for OM 2–4 whose
validity for the OM 6 is untested.

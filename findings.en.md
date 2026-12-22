# DJI Osmo Mobile 6 — BLE protocol analysis

English version. The German [findings.md](findings.md) is the original and
remains the fullest record, in particular for the step-by-step measurement
logs. Every finding, number and table is reproduced here.


> **Not a finished project.** This was a test, deliberately left incomplete —
> measured on a single device, with open questions in section 10. Questions
> welcome [on Discord](https://discord.com/invite/sW4CYXz8QA).

**Device:** `OM6-XXXXXX` · BLE address `AA:BB:CC:DD:EE:FF` · manufacturer `DJI`

---

## 0. Summary

The controls are split across **two separate transports**:

| Control | Transport | Identifier | Values |
|---|---|---|---|
| Joystick horizontal | DUML `FFF4` | `0x04`/`0x57`, bytes 0–1 | int16 LE, −660 (left) … +660 (right) |
| Joystick vertical | DUML `FFF4` | `0x04`/`0x57`, bytes 2–3 | int16 LE, −660 (down) … +660 (up) |
| M button | DUML `FFF4` | `0x04`/`0x57`, byte 4 bit 1 | edge, `0x03` |
| Trigger (rear) | DUML `FFF4` | `0x04`/`0x57`, byte 4 bit 4 | edge, `0x11` |
| Zoom wheel press | DUML `FFF4` | `0x04`/`0x69` | burst of 3 frames, debounce |
| Orientation | DUML `FFF4` | `0x04`/`0x27`, byte 2 | `0x00` landscape, `0x10` portrait |
| Battery | DUML `FFF4` | `0x05`/`0x06` | `payload[0]` = percent, `payload[39]` = charging |
| Zoom wheel up | HID col02 | report `02 40`, bit 6 | AC Zoom In, continuous ~67/s |
| Zoom wheel down | HID col02 | report `02 80`, bit 7 | AC Zoom Out, continuous ~67/s |
| Shutter (red button) | HID col02 | report `02 20`, bit 5 | Volume Increment |

### DUML access (no bonding required)

```
Service  0000fff0-0000-1000-8000-00805f9b34fb
  FFF4   notify                            <- the events arrive here
  FFF5   write, write-without-response     <- commands
  FFF3   write, notify                     <- silent so far
```

Input frame `0x04`/`0x57`, 22 Hz, 8-byte payload:

```
Offset  0  1        2  3        4       5  6  7
        A (int16 LE)  B (int16 LE)  flags  00 00 00
Idle:   00 00        00 00        01     00 00 00
```

The flag byte reports an **edge**, not a held state — trigger on the change,
not on the level. Bit 0 is permanently set and belongs to no button.

### HID access (bonding required)

Windows claims `0x1812` for its HID stack; it is unreachable over GATT. Access
instead through SetupAPI and `hid.dll`:

```
\\?\hid#{00001812-0000-1000-8000-00805f9b34fb}_aabbccddeeff&col02#...
Consumer Control, 2-byte input report: [ReportID][bitmask]
```

**Caution:** while bonded, Windows acts on these keys itself — the wheel zooms
the foreground app, the red button changes the system volume. Reversible with
`python pair.py <address> --unpair`.

### Quick start

```powershell
python bleutil.py                 # find the gimbal (no address needed)
python om6.py                     # everything together, event stream
python gui.py                     # the same with a window and control
python control.py                 # recalculate checksums, send nothing
```

---

## 1. Environment

| Item | Result |
|---|---|
| Python | 3.13.14 (Microsoft Store build) |
| bleak | 3.1.0 |
| Dependencies | winrt-runtime 4.2.1 + winrt-windows-devices-bluetooth* (WinRT backend) |
| BLE adapter | works, active scan returns scan responses |

Pitfall: device names in the vicinity contain emoji. The Windows console
(cp1252) then raises `UnicodeEncodeError`. Every script therefore sets
`sys.stdout.reconfigure(encoding="utf-8")`.

---

## 2. Scan result (15 s, active scan)

The gimbal advertises:

```
Name         : OM6-XXXXXX
Manufacturer data:
  CompanyID 0x08AA
    9 bytes: 60 00 00 AA BB CC DD EE FF
Service UUIDs (advertisement):
  00001812-...   <- HID over GATT (HOGP)
  0000fff0-...   <- vendor service (DUML transport)
Service data:
  0000fdee-...: 01 01 01 11 F8 12 32 41 42 42
```

- The name suffix (replaced by `XXXXXX` here) is probably a model or batch
  code. Whether it is device- or model-specific was never settled — an app
  should filter only on the `OM6` prefix.
- **Manufacturer data `0x08AA`**: bytes 3–8 are exactly the BLE address, in the
  same order. The leading three bytes (`60 00 00`) are unexplained. This
  company ID is **not** DJI's well-known `0x05A1`.
- The gimbal also sends a second, iBeacon-style advertisement under a rotating
  random address, named `OM6-XXXXXX-IBC`, with Apple's company ID `0x004C`.
  That serves discovery by the DJI Mimo app, not data transfer.
- **Service data `0xFDEE`**: 10 bytes, meaning unknown.

---

## 3. GATT enumeration

Connected without bonding. MTU 247, five services.

| Service | Characteristic | Properties | Note |
|---|---|---|---|
| `1800` Generic Access | `2A00`, `2A01` | read | name, appearance |
| `1801` Generic Attribute | `2A05` | indicate | service changed |
| `180A` Device Information | `2A29` | read | manufacturer → `"DJI"` |
| `FFF0` vendor | `FFF4` | notify | **the event channel** |
| | `FFF5` | write, write-without-response | commands |
| | `FFF3` | write, notify | never sends by itself |
| `FF60` | — | — | present, zero characteristics |

Key findings:

- **`0x1812` is advertised but absent from the GATT table** while unbonded.
  HOGP only becomes visible after bonding — and then Windows claims it.
- **Device Information is minimal**: manufacturer name only. No model number,
  no firmware revision, no serial number. An app cannot version-gate.
- **No Battery Service** (`0x180F`). Battery arrives over DUML instead.
- `FF60` with no characteristics is likely reserved or firmware-update related.

---

## 4. Reference: `alkersan/om-research` (tested on OM 2/3/4)

Supplied the frame format and the vendor service. Its documented commands cover
battery (`0x05/0x06`) and rotation (`0x04/0x14`, `0x04/0x0C`), written to
`FFF5`.

DUML frame layout:

```
byte 0      0x55  magic
byte 1–2    length, u16 LE & 0x3FF
byte 3      CRC-8 over bytes 0–2
byte 4      sender
byte 5      receiver
byte 6–7    sequence
byte 8      flags
byte 9      cmd_set
byte 10     cmd
byte 11..   payload
last 2      CRC-16 over everything before, LE
```

**The gap that mattered here:** `om-research` documents **no** zoom wheel and
no handshake. It gave no answer for the control this project cared about most.

---

## 5. Notification capture (120 s)

3990 DUML frames on `FFF4`, **0 on `FFF3`**.

| Frame | Rate | Meaning |
|---|---|---|
| `0x04`/`0x57` | 22 Hz | **the input channel** |
| `0x05`/`0x06` | ~1 Hz | battery, confirms the reference |
| `0x04`/`0x50` | rare | toggle event |
| `0x04`/`0x1C` | periodic | device type |
| `0x04`/`0x6F`, `0x04`/`0x38`, `0x00`/`0xF1`, `0x04`/`0x05`, `0x04`/`0x10` | — | undecoded |

`0x05`/`0x06`: `payload[0]` is the percentage, `payload[39]` the charging flag.

---

## 6. Guided capture — mapping resolved

10100 frames across 16 guided steps, each started by pressing ENTER.

**Joystick fully decoded:** axis A horizontal, axis B vertical, both `int16 LE`,
saturating at ±660.

**Buttons, two of three:** M → flag bit 1 (`0x03`), trigger → flag bit 4
(`0x11`). The flags are edges; bit 0 is always set.

**Two negative findings** that turned out to be the important ones: the shutter
and the zoom wheel produced **nothing at all** on `FFF4`. That is what pointed
to the second transport.

Flag combinations also seen: `0x61` (bits 5+6) and `0x71` (bits 4+5+6), one
frame each — undecoded.

---

## 7. HID — zoom wheel and shutter solved

### Bonding and the Windows detour

Bonding succeeded, but `0x1812` stayed invisible to bleak: once bonded, the
Windows HID class driver claims the profile and does not expose it through the
WinRT GATT API. `Get-PnpDevice` showed it as
`BTHLEDEVICE\{00001812-...}_aabbccddeeff`.

Access therefore runs through SetupAPI (`SetupDiGetClassDevsW`,
`SetupDiEnumDeviceInterfaces`, `SetupDiGetDeviceInterfaceDetailW`) and
`hid.dll` (`HidD_GetPreparsedData`, `HidP_GetCaps`, `HidP_GetButtonCaps`).

### Two collections

| Collection | ReportID | Top level | Input report |
|---|---|---|---|
| `col01` | 1 | Consumer / Consumer Control | 2 bytes |
| `col02` | 2 | Consumer / Consumer Control | 2 bytes |

Eight button caps each, identical usages:

| Bit | Usage | Measured |
|---|---|---|
| 0 | `0x00CD` Play/Pause | never seen |
| 1 | `0xB200` | never seen |
| 2 | `0x00A0` | never seen |
| 3 | `0x0082` | never seen |
| 4 | `0x00EA` Volume Decrement | never seen |
| 5 | `0x00E9` Volume Increment | **shutter (red button)** |
| 6 | `0x022D` AC Zoom In | **zoom wheel up** |
| 7 | `0x022E` AC Zoom Out | **zoom wheel down** |

Independent cross-check: Windows does exactly what these usages announce — the
red button changes the volume, the wheel zooms the foreground application.

### Side effect of bonding

While bonded, Windows acts on these keys itself. Reversible with
`pair.py --unpair`, which also removes the zoom wheel and shutter again.

### What this means for your own app

Bonding is the price of the zoom wheel. Without it, `FFF0` still works fully —
you get joystick, buttons, orientation and battery with no side effects, and no
wheel.

---

## 8. Reference implementation `om6.py`

Unifies both transports into one event stream.

| `kind` | `name` | `value` | Source |
|---|---|---|---|
| `joystick` | `xy` | `(x, y)`, each −1.0 … +1.0 | duml |
| `button` | `m`, `trigger`, `wheel_push` | — | duml |
| `button` | `shutter` | — | hid |
| `zoom` | `in`, `out`, `stop` | seconds held, on `stop` | hid |
| `orientation` | `horizontal`, `vertikal` | raw byte | duml |
| `battery` | `level` | `(percent, charging)` | duml |
| `status` | `found`, `ready`, `hid`, `disconnected`, `not_found` | plain text | — |

### Search for HID only after connecting

`SetupDiGetClassDevs` with `DIGCF_PRESENT` lists only *present* devices, and
the HID interface exists only while the gimbal is connected. Searching before
the BLE connection reports "no collection found" even though bonding is intact.
The reader therefore polls every 2 s after connecting.

### Bonded devices do not advertise

A bonded, connected BLE peripheral stops advertising, so scanning never finds
it. `BleakClient("AA:BB:...")` does not help either, because bleak scans
internally. The fix is to construct a `BLEDevice` by hand — the WinRT backend
needs only the address from it and connects without a scan.

### Orientation portrait/landscape: `0x04/0x27`

`payload[2]` is `0x00` for landscape and `0x10` for portrait. This is a
**persistent state**, not a keypress: re-reading minutes later with no input
still showed `0x10`. Verified by replay over recorded data (9 alternating
events) and confirmed twice by the user at the device.

**One change per switch, not per press.** The user reported having to press the
button twice. The timing argues otherwise: the changes are 6.0 / 6.0 / 7.0 s
apart — far longer than a double press. The second press is part of the
device's own handling, not a second event.

**The orientation button reports on neither channel.** A combined HID+DUML
capture shows four shutter presses (`0220`, bit 5) and orientation changes at
29.8 / 35.8 / 41.8 / 48.8 s **with no button press in either channel**. Only
the resulting state is visible, never the press.

### CORRECTION: the zoom wheel is not a detented encoder

An earlier section of the German document claimed the wheel delivers "12
discrete pulses". That was wrong, and the correction matters for anyone
implementing this:

Re-measured: **599 reports, roughly 15 ms apart** (~67/s), in blocks of up to
4.5 s. The wheel resends the same report continuously while being turned. Edge
detection (`mask & ~prev`) therefore turns 4.5 seconds of turning into a single
pulse.

Correct handling: read the direction from the *current* state, emit an event
only on a direction **change**, and measure duration from elapsed time. Replay
of the reworked model produced **48 zoom events instead of 599 pulses** — 8.94 s
of turning across 24 movements. The wheel reports no position and no step
count, despite its endless mechanism.

### Zoom wheel press: `0x04/0x69`

Pressing the wheel in sends a burst of three identical frames. Debounced at
0.35 s. Verified: three bursts of three at 49.47 / 50.65 / 51.89 s, and three
`wheel_push` events at exactly those times after decoding.

### Device type: `0x04/0x1C`

`payload[0]` is `0x47` on this OM 6 (760 frames). `om7-tracker` reports `0x6A`
for the Osmo Mobile 7. This is the switch for an app supporting both models.

### Checksums resolved: crc8 `0x77`, crc16 `0x3692`

The two reference projects contradicted each other on the crc16 init.
Resolved at no risk by recalculating against **received** frames:

| | Polynomial | Init | Range |
|---|---|---|---|
| CRC-8 | `0x8C` reflected | `0x77` | bytes 0–2, result in byte 3 |
| CRC-16 | `0x8408` reflected | `0x3692` | everything but the last 2 bytes, LE |

**10100 of 10100 frames valid**, both checksums. The values from
`lochan28/om7-tracker` are correct; `0xdf0c` from `om-research` is not.

This was a precondition for sending: a wrong CRC makes the gimbal discard every
command, silently. Cross-check in the other direction: the header `55 15 04 A9`
*computed* by `control.py` matches the one `om-research` hard-codes.

### Addresses in the DUML frame

| Address | Role | Sends here |
|---|---|---|
| `0x02` | the app, i.e. us | — (receiver of all frames) |
| `0x04` | gimbal board | battery, attitude (3263 frames) |
| `0x27` | the handle | joystick, buttons (6837 frames) |

Flags byte 8: `0x40` on 6989 frames (response), `0x00` on 2909, `0x20` on 202.
Rotation commands therefore go to `0x04`, from `0x02`, with flags `0x00`.

### Device discovery instead of a fixed address

Recognition from the advertisement, scored — 3 points or more counts as an
OM 6:

| Feature | Points |
|---|---|
| Name starts with `OM6` | 3 |
| Service UUID `0xFFF0` | 3 |
| Company ID `0x08AA` in the manufacturer data | 2 |
| Address present in the manufacturer data (bytes 3–8) | 2 |
| Service UUID `0x1812` | 1 |

Several features rather than the name alone, because the OM 6 also sends an
iBeacon-style advertisement **without** a name.

**The real problem is a bonded device**, which sends no advertisements while
connected. Resolution therefore proceeds in three stages:

1. Scan for the features above.
2. **Windows' bonding list.** Bonded BLE devices are read through SetupAPI with
   the `BTHLE` enumerator; the address sits in the instance ID
   `BTHLE\DEV_<MAC>\...`, filtered by display name (`OM6…`). Confirmed: finds
   the device with no scan at all.
3. `known_devices.json` — every device found once is remembered.

Only if all three come up empty does `resolve()` return `(None, reason)`. The
calling scripts then abort cleanly instead of raising.

### Sending works: `0x04/0x0C` rotates the OM 6

After explicit authorisation by the user, `FFF5` was written for the first
time — the speed command from `om7-tracker`, 22 commands at 30 °/s yaw over
1 s, then the same with the sign reversed.

```
55 15 04 A9 02 04 01 00 00 04 0C 2C 01 00 00 00 00 80 02 23 DE
```

**The gimbal rotated and returned.** Observed at the device by the user.

The command is therefore established for the OM 6 as well, not only the OM 7.
The verified checksums, the addressing, flags `0x00` and the 25 Hz repeat rate
all work as built.

#### Sign: positive yaw turns LEFT

`yaw = +300` was sent and the gimbal turned **left**. The sign is inverted
relative to the obvious expectation:

| Value in the packet | Motion |
|---|---|
| `yaw` positive | left (counter-clockwise from above) |
| `yaw` negative | right |

The sign for `pitch` and `roll` is **not** verified — only yaw was tested.

#### The gimbal does not report its attitude

Important for your own app: although the gimbal demonstrably moved, **no frame
on `FFF4` reports that movement**.

- `0x04/0x6F` is `02 13 00 00 ...` throughout — 19 zero bytes, even mid-
  rotation. The earlier guess that this was attitude data does not hold.
- No `int16` field in any frame type moves in opposite directions for the two
  rotation directions.
- `0x04/0x05` (49 bytes) changes a great deal, but a control test shows 0 bytes
  change only under command while 30 change without one. The command-free
  phases scatter *more* (117 distinct byte values) than the command phases (70).
  That is self-noise.

An app can therefore **steer the gimbal but not read its angle** — at least not
from the `FFF4` notification stream as it runs without further request.

#### Note on the first analysis

The first analysis pass reported "18 bytes respond" and hence success. The
conclusion happened to be right but the reasoning was wrong: only the time
*before* the first command served as the idle baseline. Checked against the
command-free phases *after* each command, nothing of that signal survived. The
proof comes from the observation at the device alone.

---

## 9. Files

> **Publication note:** the repository does not contain every file produced
> during the analysis.
>
> *Removed for privacy:* the runtime logs and the scan outputs. They carried
> device addresses, machine paths and — for the scans — third-party devices
> from the vicinity along with their addresses and signal strength. Every
> address in the remaining files is a placeholder.
>
> *Removed to keep things tidy:* the measurement and one-off tools
> `scan.py` (superseded by `bleutil.py`), `guided.py` and `orient.py`
> (click-through measurement runs), `hidlisten.py` (superseded by `om6.py`)
> and `rawinput.py`, which was never executed. Where those scripts are
> mentioned in the text below, they describe **how** something was measured —
> the record stays followable without the tools themselves.
>
> Also removed: the large raw captures (`capture.log`,
> `orient_raw.tsv`, `sendtest_raw.tsv`), the evaluations derived from them
> (`analysis.txt`, `timeline.txt`, `connect_output.txt`) and the scripts that
> only process those (`analyze.py`, `timeline.py`). All the results are in this
> document. `guided_raw.tsv` was kept because `control.py` recalculates the
> checksums against it, and `hid_caps.txt` as the source of the usage table.

### BLE / DUML

| File | Purpose |
|---|---|
| `connect.py` | GATT enumeration, read-only |
| `listen.py` | capture DUML notifications |
| `bleutil.py` | device discovery and connection resolution |
| `control.py` | build commands, verify checksums |
| `sendtest.py` | the first send attempt (writes to the gimbal) |
| `om6.py` | reference implementation, both transports unified |
| `demo.py` | replays `guided_raw.tsv` so the window shows something without a gimbal. DUML real, HID reconstructed. |
| `gui.py` | window with live readout and control |

### HID / Windows

| File | Purpose |
|---|---|
| `pair.py` | bond, check, unbond |
| `hidwin.py` | HID structure via SetupAPI and `hid.dll` |
| `hidparse.py` | parse the report descriptor |

### Data

| File | Content |
|---|---|
| `capture.log` | 120 s free capture, 3990 frames — *not in the repository* |
| `guided_raw.tsv` | guided capture, 10100 frames |
| `orient_raw.tsv` | orientation capture — *not in the repository* |
| `sendtest_raw.tsv` | the send attempt — *not in the repository* |
| `analysis.txt`, `timeline.txt` | evaluations — *not in the repository* |
| `connect_output.txt` | raw GATT enumeration — *not in the repository* |
| `hid_caps.txt` | HID descriptor of both collections |

### Lessons from building this

- **Write raw data immediately.** An early guided run completed all 16 steps,
  then `stop_notify` raised `BleakError: Not connected`; the unguarded
  exception skipped the analysis and every in-memory frame was lost.
- **`ReadFile` on a HID device must request exactly the report length.** Ask
  for more and the call fails with error 1784 and the reader thread dies
  silently — making it look as though the button reports nothing.
- **Set full `restype`/`argtypes` on SetupAPI calls.** Without them ctypes
  truncates the 64-bit handle and the next call fails.
- **Guided measurements must wait for a keypress**, not a countdown. The user
  needs time to reach the device.
- **Short taps, not held buttons.** Holding M powers the gimbal off.

---

## 10. Open questions

- Suppressing the Windows side effect while bonded. An attempt using
  RawInput with `RIDEV_NOLEGACY` was written but never run, and is not
  included.
- Undecoded frames: `0x04/0x1C` beyond byte 0, `0x04/0x38`, `0x00/0xF1`,
  `0x04/0x05` (49 bytes), `0x04/0x6F`, `0x04/0x10`, `0x04/0x50`.
- Flag combinations `0x61` and `0x71`, one frame each.
- Manufacturer data `60 00 00` and service data `0xFDEE` are unexplained.
- `0xB200` in the HID descriptor — probably a byte-swapped `0x00B2` Record.
- `FFF3` has never sent anything. Probing it with a write was deliberately left
  undone.
- Sign convention for `pitch` and `roll`.
- Querying attitude, switching modes, tracking modes.
- Whether any of this holds on a second OM 6 — only one device was ever tested.
